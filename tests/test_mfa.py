"""Two-step sign-in with TOTP (SPEC FR-USER-20..24, §4.27, §5.31): RFC 6238 codes, enrolment and recovery
codes, the two-step login with its ticket, reuse and throttling, the role requirement and its enrolment
gate, Basic auth refusal, turning it off, and admin recovery (users PATCH, CLI, the server-wide switch)."""

from __future__ import annotations

import io
import json
import time
import unittest
from contextlib import redirect_stdout

from fathom import mfa

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir, temp_env
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir, temp_env

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # b"12345678901234567890", the RFC 6238 SHA-1 seed


class Totp(unittest.TestCase):
    def test_rfc6238_vectors(self):
        for t, want in ((59, "94287082"), (1111111109, "07081804"), (1234567890, "89005924"), (2000000000, "69279037")):
            self.assertEqual(mfa.code_at(RFC_SECRET, t // 30), want[-6:])

    def test_window_and_reuse(self):
        now = 1_700_000_000.0
        step = mfa.step_now(now)
        for d in (-1, 0, 1):
            self.assertEqual(mfa.match_step(RFC_SECRET, mfa.code_at(RFC_SECRET, step + d), now=now), step + d)
        self.assertIsNone(mfa.match_step(RFC_SECRET, mfa.code_at(RFC_SECRET, step - 2), now=now))
        self.assertIsNone(mfa.match_step(RFC_SECRET, mfa.code_at(RFC_SECRET, step), last_step=step, now=now), "a used step is refused")
        self.assertEqual(mfa.match_step(RFC_SECRET, " %s %s " % (mfa.code_at(RFC_SECRET, step)[:3], mfa.code_at(RFC_SECRET, step)[3:]), now=now), step)
        self.assertIsNone(mfa.match_step(RFC_SECRET, "12345", now=now))
        s = mfa.new_secret()
        self.assertEqual(len(s), 32)
        u = mfa.uri(s, "ada@example.org")
        self.assertTrue(u.startswith("otpauth://totp/Fathom:ada@example.org?secret=" + s), u)
        codes = mfa.new_recovery_codes()
        self.assertEqual((len(codes), len(set(codes))), (10, 10))
        self.assertRegex(codes[0], r"^[a-z2-9]{5}-[a-z2-9]{5}$")


class Mfa(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self.users = requires("users")
        self._tmp = temp_data_dir(FATHOM_MFA_REQUIRED=None)
        self.data = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.users.add_user("ada", "ada-password-1", role="admin")
        self.users.add_user("tom", "tom-password-1", role="editor")
        self.users.add_user("mia", "mia-password-1", role="viewer", inventory_role="manager")
        self.ip = 0

    # ------------------------------------------------------------------ helpers

    def req(self, method, path, body=None, cookie=None, headers=None, ip=None):
        h = dict(JSON_H)
        if cookie:
            h["Cookie"] = "fathom_session=" + cookie
        h["__remote_addr__"] = ip or "10.0.0.1"
        h.update(headers or {})
        st, hd, raw = call(self.app, method, path, body, h)
        return st, hd, (jbody(raw) if raw else None)

    def login(self, user, ip=None):
        st, hd, b = self.req("POST", "/api/v2/session", {"username": user, "password": user + "-password-1"}, ip=ip)
        self.assertEqual(st, 200, b)
        return b, self.cookie(hd)

    @staticmethod
    def cookie(hd):
        for v in hd.all("set-cookie"):
            if v.startswith("fathom_session=") and not v.startswith("fathom_session=;"):
                return v.split(";", 1)[0].split("=", 1)[1]
        return None

    def secret(self, user):
        return self.users.mfa_record(user)["secret"]

    def code(self, user, offset=0):
        return mfa.code_at(self.secret(user), mfa.step_now() + offset)

    def enrol(self, user, cookie):
        st, _, b = self.req("POST", "/api/v2/me/mfa", {}, cookie)
        self.assertEqual(st, 200, b)
        self.assertIn("<svg", b["qr_svg"])
        st, _, b = self.req("POST", "/api/v2/me/mfa/confirm", {"code": self.code(user)}, cookie)
        self.assertEqual(st, 200, b)
        return b["recovery_codes"]

    # ------------------------------------------------------------------ tests

    def test_enrol_and_two_step_login(self):
        b, ck = self.login("tom")
        self.assertFalse(b["mfa_enrol"], "an editor (technician) is not required to enrol")
        st, _, s = self.req("GET", "/api/v2/me/mfa", None, ck)
        self.assertEqual((s["enabled"], s["required"], s["pending"]), (False, False, False))
        st, _, b = self.req("POST", "/api/v2/me/mfa", {}, ck)
        self.assertTrue(b["uri"].startswith("otpauth://totp/Fathom:tom?secret="))
        self.assertTrue(self.req("GET", "/api/v2/me/mfa", None, ck)[2]["pending"])
        self.assertEqual(self.req("POST", "/api/v2/me/mfa/confirm", {"code": "000000"}, ck)[2]["code"], "bad_code")
        st, _, b = self.req("POST", "/api/v2/me/mfa/confirm", {"code": self.code("tom")}, ck)
        self.assertEqual((st, len(b["recovery_codes"])), (200, 10))
        codes = b["recovery_codes"]
        self.assertEqual(self.req("POST", "/api/v2/me/mfa", {}, ck)[2]["code"], "mfa_on")
        raw = (self.data / "users.json").read_text()
        for c in codes:
            self.assertNotIn(c, raw, "recovery codes are stored hashed")
        listed = json.dumps(self.users.list_users())
        self.assertNotIn(self.secret("tom"), listed, "the secret never leaves users.json")
        self.assertTrue(self.users.get_user("tom")["mfa"])
        # Password alone now answers with a ticket, no cookie.
        st, hd, b = self.req("POST", "/api/v2/session", {"username": "tom", "password": "tom-password-1"})
        self.assertEqual((st, b["mfa_required"], self.cookie(hd)), (200, True, None))
        self.assertIsNone(self.users.read_session(b["ticket"]), "a ticket is never a session cookie")
        ticket = b["ticket"]
        st, _, e = self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": "123456"})
        self.assertEqual((st, e["code"]), (401, "bad_code"))
        good = self.code("tom", 1)
        st, hd, b = self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": good})
        self.assertEqual((st, b["via"], b["user"]["username"]), (200, "totp", "tom"))
        ck2 = self.cookie(hd)
        self.assertEqual(self.req("GET", "/api/v2/session", None, ck2)[2]["mfa"], {"enabled": True, "required": False, "enrol": False})
        self.assertEqual(self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": good})[2]["code"], "bad_code", "a code works once")
        # A recovery code works once.
        st, _, b = self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": codes[0].upper()})
        self.assertEqual((st, b["via"], b["recovery_left"]), (200, "recovery", 9))
        self.assertEqual(self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": codes[0]})[0], 401)
        # Tickets: forged, expired, or stale after a password change.
        self.assertEqual(self.req("POST", "/api/v2/session/mfa", {"ticket": ticket + "x", "code": good})[2]["code"], "bad_ticket")
        self.assertIsNone(mfa.read_ticket(ticket, now=time.time() + mfa.TICKET_SECONDS + 1))
        self.users.set_password("tom", "tom-password-1")
        self.assertEqual(self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": codes[1]})[2]["code"], "bad_ticket")

    def test_basic_auth_refused_and_throttle(self):
        _, ck = self.login("tom")
        self.enrol("tom", ck)
        st, _, b = self.req("GET", "/api/v2/me/mfa", headers=basic("tom", "tom-password-1"))
        self.assertEqual((st, b["code"]), (401, "mfa_required"))
        self.assertEqual(self.req("GET", "/api/v2/me/mfa", headers=basic("tom", "wrong-password"))[2]["code"], "auth_required")
        ticket = self.req("POST", "/api/v2/session", {"username": "tom", "password": "tom-password-1"}, ip="10.9.9.9")[2]["ticket"]
        for _ in range(5):
            self.assertEqual(self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": "000000"}, ip="10.9.9.9")[0], 401)
        st, _, b = self.req("POST", "/api/v2/session/mfa", {"ticket": ticket, "code": self.code("tom")}, ip="10.9.9.9")
        self.assertEqual((st, b["code"]), (429, "throttled"), "wrong codes count toward the login lockout")

    def test_required_roles_gate_and_enrolment(self):
        b, ck = self.login("ada")
        self.assertTrue(b["mfa_enrol"])
        st, _, b = self.req("GET", "/api/v2/projects", None, ck)
        self.assertEqual((st, b["code"]), (403, "mfa_enrol_required"))
        st, hd, _ = self.req("GET", "/assets", None, ck, headers={"Accept": "text/html"})
        self.assertEqual(st, 302)
        self.assertIn("/login?enrol=1&next=", hd["Location"])
        self.assertEqual(self.req("GET", "/api/v2/session", None, ck)[2]["mfa"], {"enabled": False, "required": True, "enrol": True})
        self.assertEqual(self.req("GET", "/api/v2/me/mfa", None, ck)[0], 200)
        self.assertEqual(self.req("GET", "/healthz")[0], 200)
        _, mck = self.login("mia")
        self.assertEqual(self.req("GET", "/api/v2/shelf/dashboard", None, mck)[2]["code"], "mfa_enrol_required", "inventory managers too")
        _, tck = self.login("tom")
        self.assertEqual(self.req("GET", "/api/v2/projects", None, tck)[0], 200)
        self.assertEqual(self.req("GET", "/api/v2/projects", headers=basic("ada", "ada-password-1"))[2]["code"], "mfa_enrol_required")
        codes = self.enrol("ada", ck)
        self.assertEqual(self.req("GET", "/api/v2/projects", None, ck)[0], 200, "the same session works once enrolled")
        st, _, b = self.req("DELETE", "/api/v2/me/mfa", {"code": codes[0]}, ck)
        self.assertEqual((st, b["code"]), (409, "mfa_required_by_role"))
        # The setting decides who must enrol; env accounts and the server-wide switch are exempt.
        st, _, s = self.req("PATCH", "/api/v2/shelf/settings", {"mfa": {"required_roles": ["admin"]}}, ck)
        self.assertEqual((st, s["mfa"]), (200, {"required_roles": ["admin"]}))
        self.assertEqual(self.req("GET", "/api/v2/shelf/dashboard", None, mck)[0], 200)
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/settings", {"mfa": {"required_roles": ["owner"]}}, ck)[0], 400)
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/settings", {"mfa": {"required_roles": "admin"}}, ck)[0], 400)
        self.assertEqual(mfa.required_roles(), ["admin"])
        with temp_env(FATHOM_MFA_REQUIRED="0"):
            self.assertEqual(mfa.required_roles(), [])
        with temp_env(FATHOM_AUTH="root:root-password-1"):
            self.assertEqual(self.req("GET", "/api/v2/projects", headers=basic("root", "root-password-1"))[0], 200, "FATHOM_AUTH is break-glass")

    def test_turn_off_new_codes_and_admin_reset(self):
        _, ck = self.login("tom")
        codes = self.enrol("tom", ck)
        st, _, b = self.req("POST", "/api/v2/me/mfa/recovery", {"code": codes[0]}, ck)
        self.assertEqual((st, len(b["recovery_codes"])), (200, 10))
        new = b["recovery_codes"]
        self.assertEqual(self.req("DELETE", "/api/v2/me/mfa", {"code": codes[1]}, ck)[0], 401, "the old codes are gone")
        st, _, b = self.req("DELETE", "/api/v2/me/mfa", {"code": new[0]}, ck)
        self.assertEqual((st, b["enabled"]), (200, False))
        self.assertIsNone(self.users.mfa_record("tom"))
        # Admin reset through the users PATCH: MFA off and every session signed out.
        self.enrol("tom", ck)
        self.users.update_mfa("ada", lambda m: None)
        with temp_env(FATHOM_MFA_REQUIRED="0"):
            _, ack = self.login("ada")
            self.assertEqual(self.req("PATCH", "/api/v2/users/tom", {"mfa": True}, ack)[0], 400)
            st, _, b = self.req("PATCH", "/api/v2/users/tom", {"mfa": False}, ack)
        self.assertEqual((st, b["user"]["mfa"]), (200, False))
        self.assertEqual(self.req("GET", "/api/v2/me/mfa", None, ck)[0], 401, "tom's sessions are signed out")
        b, _ = self.login("tom")
        self.assertNotIn("mfa_required", b)

    def test_cli_reset(self):
        _, ck = self.login("tom")
        self.enrol("tom", ck)
        cli = requires("cli")
        with redirect_stdout(io.StringIO()) as buf:
            cli.main(["user", "list"])
            cli.main(["user", "mfa-reset", "tom"])
            cli.main(["user", "mfa-reset", "tom"])
        out = buf.getvalue()
        self.assertRegex(out, r"tom\teditor mfa")
        self.assertIn("ok: two-step sign-in turned off for tom", out)
        self.assertIn("ok: two-step sign-in was not on for tom", out)
        self.assertEqual(self.req("GET", "/api/v2/me/mfa", None, ck)[0], 401)
        with self.assertRaises(SystemExit):
            with redirect_stdout(io.StringIO()):
                cli.main(["user", "mfa-reset", "nobody"])

    def test_login_off_and_env_accounts(self):
        with temp_data_dir(FATHOM_MFA_REQUIRED=None):
            st, _, b = self.req("GET", "/api/v2/session")
            self.assertNotIn("mfa", b)
            self.assertEqual(self.req("GET", "/api/v2/projects")[0], 200, "login off: nothing changes")
        with temp_data_dir(FATHOM_MFA_REQUIRED=None, FATHOM_AUTH="root:root-password-1"):
            st, _, b = self.req("POST", "/api/v2/me/mfa", {}, headers=basic("root", "root-password-1"))
            self.assertEqual((st, b["code"]), (403, "no_account"))


if __name__ == "__main__":
    unittest.main()
