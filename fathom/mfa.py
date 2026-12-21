"""Two-step sign-in with TOTP (SPEC FR-USER-20..24, §4.27, §5.31).

RFC 6238 time-based codes (HMAC-SHA1, 6 digits, 30 s steps, one step of clock drift either way) over
a 160-bit secret, plus 10 single-use recovery codes stored as SHA-256 hashes. The ``mfa`` block in
``users.json`` is ``{secret, enabled, since, recovery: [sha256 hex], last_step}``; the secret is written
like the password hash (file mode 0600) and no route returns it after enrolment is confirmed.
``last_step`` refuses a code that was already used.

Sign-in with MFA on is two requests: the password answers ``{mfa_required, ticket}`` (a signed
5-minute ticket bound to the user and their session epoch, under a key derived from the server
secret so it is never a valid session cookie) and ``POST /api/v2/session/mfa {ticket, code}`` sets
the cookie. Accounts whose inventory role is in ``settings.mfa.required_roles`` (global admins count
as inventory admins) must enrol before reaching anything else. ``FATHOM_AUTH`` accounts are exempt:
they are the documented break-glass login, next to ``fathom user mfa-reset``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from . import inventory_access, inventory_catalog, qr, users

DIGITS = 6
PERIOD = 30
DRIFT = 1
RECOVERY_COUNT = 10
TICKET_SECONDS = 300
ISSUER = "Fathom"
REQUIRABLE = ("admin", "manager", "technician", "volunteer", "read_only")


class MfaError(Exception):
    def __init__(self, status: int, message: str, code: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


# ------------------------------------------------------------------ TOTP


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret: str) -> bytes:
    s = secret.strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def code_at(secret: str, step: int) -> str:
    """The RFC 4226 code for counter ``step``."""
    mac = hmac.new(_key(secret), struct.pack(">Q", int(step)), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    n = struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF
    return str(n % 10 ** DIGITS).zfill(DIGITS)


def step_now(now: Optional[float] = None) -> int:
    return int((time.time() if now is None else now) // PERIOD)


def match_step(secret: str, code: str, last_step: int = -1, now: Optional[float] = None) -> Optional[int]:
    """The step ``code`` belongs to (within the drift window and after ``last_step``), else None."""
    c = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(c) != DIGITS:
        return None
    base = step_now(now)
    for step in range(base - DRIFT, base + DRIFT + 1):
        if step > last_step and hmac.compare_digest(code_at(secret, step), c):
            return step
    return None


def uri(secret: str, username: str) -> str:
    label = quote(f"{ISSUER}:{username}", safe=":@")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"


# ------------------------------------------------------------------ recovery codes


def _norm_recovery(code: str) -> str:
    return "".join(ch for ch in str(code or "").lower() if ch.isalnum())


def _hash_recovery(code: str) -> str:
    return hashlib.sha256(_norm_recovery(code).encode("ascii")).hexdigest()


def new_recovery_codes() -> List[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    out = []
    for _ in range(RECOVERY_COUNT):
        raw = "".join(secrets.choice(alphabet) for _ in range(10))
        out.append(f"{raw[:5]}-{raw[5:]}")
    return out


def _is_recovery_shape(code: str) -> bool:
    return len(_norm_recovery(code)) == 10 and not _norm_recovery(code).isdigit()


# ------------------------------------------------------------------ policy


def required_roles() -> List[str]:
    """``settings.mfa.required_roles``, or none at all with ``FATHOM_MFA_REQUIRED=0`` (the operator's
    server-wide off switch; MFA that users turned on stays on)."""
    if (os.environ.get("FATHOM_MFA_REQUIRED") or "").strip().lower() in ("0", "false", "off", "no"):
        return []
    raw = (inventory_catalog.settings().get("mfa") or {}).get("required_roles")
    return [r for r in (raw if isinstance(raw, list) else []) if r in REQUIRABLE]


def enabled_for(user: Optional[Dict[str, Any]]) -> bool:
    return bool(user and user.get("source") == "users" and user.get("mfa"))


def required_for(user: Optional[Dict[str, Any]]) -> bool:
    """MFA is required for this signed-in account (users.json only; env accounts are break-glass)."""
    if not user or user.get("source") != "users":
        return False
    return inventory_access.role_of(user) in required_roles()


def must_enrol(user: Optional[Dict[str, Any]]) -> bool:
    """Required and not on; never for an OIDC sign-in, whose second factor is the provider's job."""
    if user and user.get("auth_method") == "oidc":
        return False
    return required_for(user) and not enabled_for(user)


# ------------------------------------------------------------------ tickets


def _ticket_key() -> bytes:
    return hmac.new(users.secret_key(), b"fathom-mfa-ticket", hashlib.sha256).digest()


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def make_ticket(user: Dict[str, Any], now: Optional[float] = None) -> str:
    t = time.time() if now is None else now
    payload = {"u": user["username"], "ep": int(user.get("epoch") or 0), "exp": int(t) + TICKET_SECONDS}
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64url(hmac.new(_ticket_key(), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_ticket(ticket: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The users.json account the ticket names, if it is genuine, unexpired and the epoch still matches."""
    try:
        body, sig = str(ticket or "").split(".", 1)
        want = _b64url(hmac.new(_ticket_key(), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(want.encode("ascii"), sig.encode("ascii")):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if int(payload.get("exp") or 0) <= (time.time() if now is None else now):
            return None
        user = users.get_user(str(payload.get("u") or ""))
        if user is None or user.get("disabled") or user.get("source") != "users":
            return None
        if int(payload.get("ep") or 0) != int(user.get("epoch") or 0):
            return None
        return user
    except Exception:
        return None


# ------------------------------------------------------------------ checking a code


def check(username: str, code: str, now: Optional[float] = None) -> str:
    """Accept a current TOTP code (recording its step) or an unused recovery code (spending it).
    Returns ``"totp"`` or ``"recovery"``; raises MfaError 401 ``bad_code``."""
    result: Dict[str, str] = {}

    def fn(m: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not m or not m.get("enabled"):
            raise MfaError(409, "two-step sign-in is not on for this account", "mfa_off")
        step = match_step(str(m.get("secret") or ""), code, int(m.get("last_step") or -1), now)
        if step is not None:
            m["last_step"] = step
            result["via"] = "totp"
            return m
        if _is_recovery_shape(code):
            h = _hash_recovery(code)
            left = [x for x in m.get("recovery") or [] if not hmac.compare_digest(x, h)]
            if len(left) < len(m.get("recovery") or []):
                m["recovery"] = left
                result["via"] = "recovery"
                return m
        raise MfaError(401, "that code is not right; use the current code from your app or a recovery code", "bad_code")

    users.update_mfa(username, fn)
    return result["via"]


# ------------------------------------------------------------------ enrolment


def status(user: Dict[str, Any]) -> Dict[str, Any]:
    m = users.mfa_record(user["username"]) if user.get("source") == "users" else None
    m = m or {}
    return {"account": user.get("source") == "users", "enabled": bool(m.get("enabled")), "since": m.get("since") or "",
            "pending": bool(m) and not m.get("enabled"), "recovery_left": len(m.get("recovery") or []) if m.get("enabled") else 0,
            "required": required_for(user)}


def begin(user: Dict[str, Any]) -> Dict[str, Any]:
    """Start (or restart) enrolment: a fresh secret held as pending until a code confirms it."""
    if user.get("source") != "users":
        raise MfaError(403, "only accounts in the user list can turn on two-step sign-in", "no_account")
    secret = new_secret()

    def fn(m: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if m and m.get("enabled"):
            raise MfaError(409, "two-step sign-in is already on; turn it off first", "mfa_on")
        return {"secret": secret, "enabled": False}

    users.update_mfa(user["username"], fn)
    link = uri(secret, user["username"])
    return {"secret": secret, "uri": link, "qr_svg": qr.svg(link, ecl="M", scale=4, border=4)}


def confirm(user: Dict[str, Any], code: str, now: Optional[float] = None) -> Dict[str, Any]:
    """Turn MFA on with a first code from the app; returns the recovery codes (shown once)."""
    codes = new_recovery_codes()

    def fn(m: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not m or not m.get("secret"):
            raise MfaError(409, "start enrolment first", "no_enrolment")
        if m.get("enabled"):
            raise MfaError(409, "two-step sign-in is already on", "mfa_on")
        step = match_step(str(m["secret"]), code, -1, now)
        if step is None:
            raise MfaError(400, "that code is not right; check the time on your phone and try the next code", "bad_code")
        return {"secret": m["secret"], "enabled": True, "since": users.utc_now(), "recovery": [_hash_recovery(c) for c in codes],
                "last_step": step}

    users.update_mfa(user["username"], fn)
    return {"enabled": True, "recovery_codes": codes}


def new_codes(user: Dict[str, Any], code: str, now: Optional[float] = None) -> List[str]:
    """Replace the recovery codes after checking a current code."""
    check(user["username"], code, now)
    codes = new_recovery_codes()

    def fn(m: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        m = dict(m or {})
        m["recovery"] = [_hash_recovery(c) for c in codes]
        return m

    users.update_mfa(user["username"], fn)
    return codes


def turn_off(user: Dict[str, Any], code: str, now: Optional[float] = None) -> None:
    """The account holder turns MFA off with a current or recovery code (refused while required)."""
    if required_for(user):
        raise MfaError(409, "two-step sign-in is required for your role; an administrator can reset it", "mfa_required_by_role")
    check(user["username"], code, now)
    users.update_mfa(user["username"], lambda m: None)


def reset(username: str) -> Dict[str, Any]:
    """Admin recovery: remove the user's MFA and sign out all their sessions (they enrol again if required)."""
    return users.update_mfa(username, lambda m: None, sign_out=True)

