"""A tiny OpenID Connect provider on localhost for tests: discovery, JWKS, an authorize endpoint that
redirects straight back (no login screen) and a token endpoint that checks the PKCE verifier and the
client secret, signing id_tokens RS256 with a fixed 2048-bit test key (never use it for anything else).

``FakeIdp().__enter__()`` starts it; set ``claims`` (merged into every id_token), or ``deny`` to answer
the authorize request with ``error=access_denied``; ``tamper`` names one fault to inject into the next
id_token (``alg``, ``aud``, ``iss``, ``nonce``, ``exp``, ``sig``, ``kid``). ``env()`` gives the
``FATHOM_OIDC_*`` settings."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

N = int(
    "ed905e138e1dcac388211c1f60b681d1f7ecfed85c26ac4e27bd9afa0b7033af7003986f8ee41dce116bb5dffa1b18fb"
    "ae5d3d6ac2a818a73868ae336f491c15a84749b46371bc44e017d2a2123c57af55639714a74e05abd7815b6fc0857e16"
    "af880712bae75d5b6a401d3412df3143252337b06549747b489084db100731123f0ba0a2c298ac936f3070d8e080e37f"
    "5127bba74368c9eeb0bd062ebb3675832af0395dd800dc2a1d3d74ecd44c015548636cc2697b8d631b598d27f2b6971c"
    "a6117c37b4082468b1b61468c4e544ae2ac1541dc05e90261a9192fa935f1f0ade320d14dfe1fc9e74367282233962f6"
    "efcd532575b2116f48a36373d6962213", 16)
D = int(
    "4c9bb79abac3a4b5755aa804fe5d1c74276d47a961de1ec67d4e4981c4da83f05940ef915a14f9ff8fe29a1e063b62cd"
    "16a77ebcc4d50c4e3084a15878d4acb7d73255f453f5436f3a8cb4220b9b65f366a7dcfa8e113d06f35205b87def0e80"
    "264ec96922d8a5646b590d91d35c2238b2eb2e7435d580389967f14feb55465f2ae3ca59ab802f8e756c65e8e2a84f10"
    "3f082d7132ebccaf4015cdeba8ac0bd3b5bfe812f3f1a5a6d7eae4061344ab29bcbc485200cab2d04b2a9c0269168336"
    "e50b4cc965bcbe358a3d739efcd5e1f5378a416649bf542f81070f46e5c0816cabf257ce08d90714013ac2557ca0e558"
    "0c62fd972909e57c44762d8c07cbd9a1", 16)
E = 65537
KID = "test-key-1"
CLIENT_ID = "fathom-test-client"
CLIENT_SECRET = "fathom-test-secret"
_SHA256_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def sign_rs256(data: bytes, n: int = N, d: int = D) -> bytes:
    k = (n.bit_length() + 7) // 8
    t = _SHA256_INFO + hashlib.sha256(data).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")


def jwt(header: Dict[str, Any], claims: Dict[str, Any], sign: bool = True) -> str:
    head = b64(json.dumps(header).encode()) + "." + b64(json.dumps(claims).encode())
    return head + "." + (b64(sign_rs256(head.encode("ascii"))) if sign else b64(b"x" * 256))


def jwk() -> Dict[str, Any]:
    return {"kty": "RSA", "use": "sig", "kid": KID, "alg": "RS256",
            "n": b64(N.to_bytes(256, "big")), "e": b64(E.to_bytes(3, "big"))}


class FakeIdp:
    def __init__(self) -> None:
        self.claims: Dict[str, Any] = {"sub": "sub-ada", "preferred_username": "ada@example.org"}
        self.deny = False
        self.tamper = ""
        self.codes: Dict[str, Dict[str, Any]] = {}
        self.token_requests = 0
        idp = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def send_json(self, obj: Any, status: int = 200) -> None:
                raw = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                u = urllib.parse.urlsplit(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                if u.path == "/.well-known/openid-configuration":
                    return self.send_json({"issuer": idp.issuer, "authorization_endpoint": idp.issuer + "/authorize",
                                           "token_endpoint": idp.issuer + "/token", "jwks_uri": idp.issuer + "/jwks",
                                           "id_token_signing_alg_values_supported": ["RS256"]})
                if u.path == "/jwks":
                    return self.send_json({"keys": [jwk()]})
                if u.path == "/authorize":
                    back = q.get("redirect_uri", "")
                    if idp.deny:
                        extra = {"error": "access_denied", "error_description": "The user said no", "state": q.get("state", "")}
                    else:
                        code = secrets.token_urlsafe(16)
                        idp.codes[code] = dict(q)
                        extra = {"code": code, "state": q.get("state", "")}
                    self.send_response(302)
                    self.send_header("Location", back + ("&" if "?" in back else "?") + urllib.parse.urlencode(extra))
                    self.end_headers()
                    return None
                return self.send_json({"error": "not_found"}, 404)

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode()).items()}
                if self.path != "/token":
                    return self.send_json({"error": "not_found"}, 404)
                idp.token_requests += 1
                req = idp.codes.pop(form.get("code", ""), None)
                if req is None:
                    return self.send_json({"error": "invalid_grant", "error_description": "unknown or used code"}, 400)
                if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
                    return self.send_json({"error": "invalid_client"}, 401)
                if form.get("redirect_uri") != req.get("redirect_uri"):
                    return self.send_json({"error": "invalid_grant", "error_description": "redirect_uri"}, 400)
                challenge = b64(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
                if req.get("code_challenge_method") != "S256" or challenge != req.get("code_challenge"):
                    return self.send_json({"error": "invalid_grant", "error_description": "PKCE"}, 400)
                return self.send_json({"access_token": "at", "token_type": "Bearer", "id_token": idp.id_token(req.get("nonce", ""))})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = "http://127.0.0.1:%d" % self._server.server_address[1]
        self._thread: Optional[threading.Thread] = None

    def id_token(self, nonce: str) -> str:
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": CLIENT_ID, "iat": now, "exp": now + 600, "nonce": nonce}
        claims.update(self.claims)
        header = {"alg": "RS256", "kid": KID, "typ": "JWT"}
        fault, self.tamper = self.tamper, ""
        if fault == "alg":
            header["alg"] = "none"
        elif fault == "kid":
            header["kid"] = "other-key"
        elif fault == "aud":
            claims["aud"] = "someone-else"
        elif fault == "iss":
            claims["iss"] = "https://evil.example.org"
        elif fault == "nonce":
            claims["nonce"] = "replayed"
        elif fault == "exp":
            claims["exp"] = now - 3600
        return jwt(header, claims, sign=fault != "sig")

    def env(self) -> Dict[str, str]:
        return {"FATHOM_OIDC_ISSUER": self.issuer, "FATHOM_OIDC_CLIENT_ID": CLIENT_ID, "FATHOM_OIDC_CLIENT_SECRET": CLIENT_SECRET,
                "FATHOM_OIDC_LABEL": "Sign in with Test IdP"}

    def __enter__(self) -> "FakeIdp":
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
