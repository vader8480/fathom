"""OpenID Connect sign-in (SPEC FR-USER-25..29, §4.28): authorization code flow with PKCE against one
provider (Microsoft Entra ID first), stdlib only.

Discovery and JWKS come over HTTPS (plain HTTP only for a loopback issuer, for tests) with timeouts,
no redirects and a cache. The id_token must be RS256 and is checked with the JWK modulus (``pow``,
PKCS#1 v1.5 with SHA-256, compared in constant time) plus ``iss``, ``aud`` / ``azp``, ``exp``, ``iat``
and ``nonce``. Accounts are never created: a sign-in links to the user whose ``oidc_sub`` is the
token's ``sub``, else to the one user whose username or email equals the username claim
(case-insensitive), which then stores ``oidc_sub``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple

from . import users

STATE_COOKIE = "fathom_oidc"
STATE_SECONDS = 600
CACHE_SECONDS = 3600
JWKS_REFRESH_SECONDS = 60
LEEWAY = 120
TIMEOUT = 10
MAX_BYTES = 1_000_000
MIN_RSA_BITS = 2048
# DER prefix of DigestInfo for SHA-256 (RFC 8017 §9.2, note 1).
_SHA256_INFO = bytes.fromhex("3031300d060960864801650304020105000420")

_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_CACHE_LOCK = threading.Lock()


class OidcError(Exception):
    """``code``: off | provider | state | token | no_account | conflict | disabled."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- configuration

def config() -> Optional[Dict[str, str]]:
    """The provider settings from ``FATHOM_OIDC_*`` (read per call), or None when not configured."""
    issuer = (os.environ.get("FATHOM_OIDC_ISSUER") or "").strip().rstrip("/")
    client_id = (os.environ.get("FATHOM_OIDC_CLIENT_ID") or "").strip()
    if not issuer or not client_id:
        return None
    return {
        "issuer": issuer, "client_id": client_id,
        "client_secret": os.environ.get("FATHOM_OIDC_CLIENT_SECRET") or "",
        "scopes": (os.environ.get("FATHOM_OIDC_SCOPES") or "openid profile email").strip(),
        "username_claim": (os.environ.get("FATHOM_OIDC_USERNAME_CLAIM") or "preferred_username").strip(),
        "label": (os.environ.get("FATHOM_OIDC_LABEL") or "Sign in with Microsoft").strip(),
    }


def public_config() -> Optional[Dict[str, str]]:
    c = config()
    return {"label": c["label"]} if c else None


def redirect_uri(root_url: str) -> str:
    base = (os.environ.get("FATHOM_PUBLIC_URL") or root_url or "").strip().rstrip("/")
    return base + "/auth/oidc/callback"


# --------------------------------------------------------------------------- HTTP

def _check_url(url: str) -> None:
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower()
    if p.scheme == "https" and host:
        return
    loopback = host == "localhost"
    try:
        loopback = loopback or ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if p.scheme == "http" and loopback:
        return
    raise OidcError("provider", f"the provider URL must use https: {url[:120]}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _fetch(url: str, form: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """GET (or POST ``form``) and parse a JSON object. Errors become OidcError ``provider``."""
    _check_url(url)
    data = urllib.parse.urlencode(form).encode("ascii") if form is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with _OPENER.open(req, timeout=TIMEOUT) as resp:
            raw = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = json.loads(exc.read(4096).decode("utf-8", "replace"))
            detail = str(body.get("error_description") or body.get("error") or "")[:200]
        except Exception:  # noqa: BLE001 - any unreadable error body
            pass
        raise OidcError("provider", f"{urllib.parse.urlsplit(url).netloc} answered {exc.code}" + (f": {detail}" if detail else ""))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise OidcError("provider", f"cannot reach {urllib.parse.urlsplit(url).netloc}: {getattr(exc, 'reason', exc)}")
    if len(raw) > MAX_BYTES:
        raise OidcError("provider", "the provider answer is too large")
    try:
        out = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise OidcError("provider", "the provider did not answer with JSON")
    if not isinstance(out, dict):
        raise OidcError("provider", "the provider did not answer with a JSON object")
    return out


def _cached(url: str, max_age: float = CACHE_SECONDS) -> Dict[str, Any]:
    now = time.time()
    with _CACHE_LOCK:
        hit = _CACHE.get(url)
    if hit and now - hit[0] < max_age:
        return hit[1]
    doc = _fetch(url)
    with _CACHE_LOCK:
        _CACHE[url] = (now, doc)
    return doc


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def discovery(issuer: str) -> Dict[str, Any]:
    doc = _cached(issuer + "/.well-known/openid-configuration")
    if str(doc.get("issuer") or "").rstrip("/") != issuer:
        raise OidcError("provider", f"the discovery document names issuer {str(doc.get('issuer'))[:120]!r}, not {issuer!r}")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(doc.get(key), str) or not doc[key]:
            raise OidcError("provider", f"the discovery document has no {key}")
        _check_url(doc[key])
    return doc


def _jwk(jwks_uri: str, kid: str) -> Dict[str, Any]:
    for attempt in (0, 1):
        keys = _cached(jwks_uri, CACHE_SECONDS if attempt == 0 else JWKS_REFRESH_SECONDS).get("keys") or []
        for k in keys:
            if isinstance(k, dict) and k.get("kid") == kid and k.get("kty") == "RSA" and k.get("use", "sig") == "sig":
                return k
    raise OidcError("token", "the token was signed with an unknown key")


# --------------------------------------------------------------------------- JWT

def _unb64(s: str) -> bytes:
    s = str(s)
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _int(s: str) -> int:
    return int.from_bytes(_unb64(s), "big")


def rs256_verify(n: int, e: int, signed: bytes, sig: bytes) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256 (RFC 8017 §8.2.2), rebuilding the expected encoding."""
    k = (n.bit_length() + 7) // 8
    if n.bit_length() < MIN_RSA_BITS or len(sig) != k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = _SHA256_INFO + hashlib.sha256(signed).digest()
    want = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, want)


def verify_id_token(token: str, key_for: Callable[[str], Dict[str, Any]], issuer: str, client_id: str, nonce: str,
                    now: Optional[float] = None) -> Dict[str, Any]:
    """The checked claims of an id_token; raises OidcError ``token``."""
    now = time.time() if now is None else now
    parts = str(token or "").split(".")
    if len(parts) != 3:
        raise OidcError("token", "the id_token is not a JWT")
    try:
        header = json.loads(_unb64(parts[0]))
        claims = json.loads(_unb64(parts[1]))
        sig = _unb64(parts[2])
    except (ValueError, json.JSONDecodeError):
        raise OidcError("token", "the id_token cannot be read")
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise OidcError("token", "the id_token cannot be read")
    if header.get("alg") != "RS256":
        raise OidcError("token", f"id_token algorithm {str(header.get('alg'))[:20]!r} is not allowed (RS256 only)")
    key = key_for(str(header.get("kid") or ""))
    try:
        n, e = _int(key["n"]), _int(key["e"])
    except (KeyError, ValueError, TypeError):
        raise OidcError("token", "the signing key cannot be read")
    if not rs256_verify(n, e, (parts[0] + "." + parts[1]).encode("ascii"), sig):
        raise OidcError("token", "the id_token signature does not verify")
    if str(claims.get("iss") or "").rstrip("/") != issuer:
        raise OidcError("token", "the id_token is from another issuer")
    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    if client_id not in auds or (len(auds) > 1 and claims.get("azp") != client_id):
        raise OidcError("token", "the id_token is for another application")
    try:
        exp, iat = float(claims["exp"]), float(claims["iat"])
    except (KeyError, TypeError, ValueError):
        raise OidcError("token", "the id_token has no exp / iat")
    if exp < now - LEEWAY or iat > now + LEEWAY:
        raise OidcError("token", "the id_token has expired or is not valid yet")
    if not hmac.compare_digest(str(claims.get("nonce") or "").encode("utf-8"), nonce.encode("utf-8")):
        raise OidcError("token", "the id_token nonce does not match this sign-in")
    if not str(claims.get("sub") or ""):
        raise OidcError("token", "the id_token has no subject")
    return claims


# --------------------------------------------------------------------------- state cookie

def _state_key() -> bytes:
    return hmac.new(users.secret_key(), b"fathom-oidc-state", hashlib.sha256).digest()


def _sign(payload: Dict[str, Any]) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return body + "." + _b64(hmac.new(_state_key(), body.encode("ascii"), hashlib.sha256).digest())


def _unsign(value: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    try:
        body, sig = str(value or "").split(".", 1)
        want = _b64(hmac.new(_state_key(), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(want.encode("ascii"), sig.encode("ascii")):
            return None
        payload = json.loads(_unb64(body))
        if float(payload.get("exp") or 0) <= (time.time() if now is None else now):
            return None
        return payload
    except Exception:  # noqa: BLE001 - any malformed cookie
        return None


# --------------------------------------------------------------------------- flow

def begin(root_url: str, next_path: str) -> Tuple[str, str]:
    """The provider's authorization URL and the signed state cookie value for this sign-in."""
    c = config()
    if not c:
        raise OidcError("off", "OIDC sign-in is not configured")
    d = discovery(c["issuer"])
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
    params = {"response_type": "code", "client_id": c["client_id"], "redirect_uri": redirect_uri(root_url),
              "scope": c["scopes"], "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    endpoint = d["authorization_endpoint"]
    url = endpoint + ("&" if "?" in endpoint else "?") + urllib.parse.urlencode(params)
    cookie = _sign({"s": state, "n": nonce, "v": verifier, "x": next_path, "exp": int(time.time()) + STATE_SECONDS})
    return url, cookie


def finish(root_url: str, params: Dict[str, str], cookie: str, now: Optional[float] = None) -> Tuple[Dict[str, Any], str]:
    """Complete the callback: check the state, swap the code, verify the id_token, link the account.
    Returns ``(user, next_path)``."""
    c = config()
    if not c:
        raise OidcError("off", "OIDC sign-in is not configured")
    st = _unsign(cookie, now)
    if st is None:
        raise OidcError("state", "this sign-in expired or was started in another browser")
    if params.get("error"):
        raise OidcError("provider", f"the provider refused the sign-in: {str(params.get('error_description') or params['error'])[:200]}")
    if not hmac.compare_digest(str(params.get("state") or "").encode("utf-8"), str(st.get("s") or "").encode("utf-8")):
        raise OidcError("state", "the sign-in state does not match")
    code = str(params.get("code") or "")
    if not code:
        raise OidcError("provider", "the provider sent no code")
    d = discovery(c["issuer"])
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(root_url),
            "client_id": c["client_id"], "code_verifier": str(st.get("v") or "")}
    if c["client_secret"]:
        form["client_secret"] = c["client_secret"]
    tok = _fetch(d["token_endpoint"], form)
    if not isinstance(tok.get("id_token"), str):
        raise OidcError("token", "the provider sent no id_token")
    claims = verify_id_token(tok["id_token"], lambda kid: _jwk(d["jwks_uri"], kid), c["issuer"], c["client_id"], str(st.get("n") or ""), now)
    user = link(claims, c["username_claim"])
    return user, str(st.get("x") or "")


def link(claims: Dict[str, Any], username_claim: str = "preferred_username") -> Dict[str, Any]:
    """The account for these claims (see the module doc); raises ``no_account``, ``conflict`` or ``disabled``."""
    sub = str(claims.get("sub") or "")
    name = str(claims.get(username_claim) or "").strip()
    try:
        username = users.link_oidc(sub, name)
    except users.UserError as exc:
        raise OidcError(exc.code if exc.code in ("conflict", "disabled") else "no_account", str(exc))
    user = users.get_user(username)
    if user is None:
        raise OidcError("no_account", "the linked account is gone")
    return user
