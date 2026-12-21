"""OIDC sign-in (SPEC FR-USER-25..29, §4.28, §5.32) against a local fake provider with a fixed test RSA
key: RS256 checks, the code flow with PKCE and state, account linking (by subject, then username or
email; never created), refusals, the MFA exemption, unlinking, the CLI and the session hints."""

from __future__ import annotations

import http.client
import io
import time
import unittest
import urllib.parse
from contextlib import redirect_stdout

from fathom import oidc

try:
    import _fake_idp as fake
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir, temp_env
except ImportError:  # pragma: no cover
    from tests import _fake_idp as fake
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir, temp_env

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Tokens(unittest.TestCase):
    def setUp(self):
        self.key = fake.jwk()
        self.now = time.time()

    def claims(self, **kw):
        c = {"iss": "https://idp.example.org/v2.0", "aud": fake.CLIENT_ID, "iat": int(self.now), "exp": int(self.now) + 600,
             "nonce": "n-1", "sub": "s-1"}
        c.update(kw)
        return c

    def verify(self, token):
        return oidc.verify_id_token(token, lambda kid: self.key if kid == fake.KID else (_ for _ in ()).throw(oidc.OidcError("token", "kid")),
                                    "https://idp.example.org/v2.0", fake.CLIENT_ID, "n-1", self.now)

    def refused(self, token, msg):
        with self.assertRaises(oidc.OidcError) as cm:
            self.verify(token)
        self.assertEqual(cm.exception.code, "token")
        self.assertIn(msg, cm.exception.message)

    def test_good_token_and_every_check(self):
        h = {"alg": "RS256", "kid": fake.KID}
        self.assertEqual(self.verify(fake.jwt(h, self.claims()))["sub"], "s-1")
        self.assertEqual(self.verify(fake.jwt(h, self.claims(aud=[fake.CLIENT_ID, "x"], azp=fake.CLIENT_ID)))["sub"], "s-1")
        self.refused(fake.jwt(h, self.claims(aud=[fake.CLIENT_ID, "x"])), "another application")
        self.refused(fake.jwt({"alg": "none", "kid": fake.KID}, self.claims()), "RS256 only")
        self.refused(fake.jwt({"alg": "HS256", "kid": fake.KID}, self.claims()), "RS256 only")
        self.refused(fake.jwt(h, self.claims(), sign=False), "signature")
        good = fake.jwt(h, self.claims())
        head, body, sig = good.split(".")
        forged = fake.jwt(h, self.claims(sub="admin")).split(".")[1]
        self.refused(".".join([head, forged, sig]), "signature")
        self.refused(fake.jwt(h, self.claims(aud="other")), "another application")
        self.refused(fake.jwt(h, self.claims(iss="https://evil.example.org")), "another issuer")
        self.refused(fake.jwt(h, self.claims(exp=int(self.now) - 600)), "expired")
        self.refused(fake.jwt(h, self.claims(iat=int(self.now) + 3600)), "not valid yet")
        self.refused(fake.jwt(h, self.claims(nonce="other")), "nonce")
        self.refused(fake.jwt(h, self.claims(sub="")), "subject")
        self.refused("abc", "not a JWT")
        self.assertFalse(oidc.rs256_verify(65537 * 3, 65537, b"x", b"\0" * 1), "short keys are refused")

    def test_urls_must_be_https_except_loopback(self):
        for url in ("https://login.microsoftonline.com/x", "http://127.0.0.1:9/x", "http://localhost/x"):
            oidc._check_url(url)
        for url in ("http://idp.example.org/x", "ftp://idp/x", "file:///etc/passwd"):
            with self.assertRaises(oidc.OidcError):
                oidc._check_url(url)


class Flow(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self.users = requires("users")
        self.idp = fake.FakeIdp().__enter__()
        self.addCleanup(self.idp.__exit__)
        self._tmp = temp_data_dir(FATHOM_MFA_REQUIRED=None, **self.idp.env())
        self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        oidc.clear_cache()
        self.addCleanup(oidc.clear_cache)
        self.users.add_user("ada@example.org", "ada-password-1", role="admin")
        self.users.add_user("tom", "tom-password-1", role="editor")
        self.users.set_email("tom", "Tom.Smith@Example.org")

    def req(self, method, path, body=None, cookie=None, headers=None):
        h = dict(JSON_H)
        if cookie:
            h["Cookie"] = cookie
        h.update(headers or {})
        st, hd, raw = call(self.app, method, path, body, h)
        try:
            return st, hd, (jbody(raw) if raw else None)
        except ValueError:
            return st, hd, raw

    @staticmethod
    def cookie(hd, name):
        for v in hd.all("set-cookie"):
            if v.startswith(name + "="):
                return v.split(";", 1)[0].split("=", 1)[1], v
        return None, None

    def authorize(self, url):
        u = urllib.parse.urlsplit(url)
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
        conn.request("GET", u.path + "?" + u.query)
        resp = conn.getresponse()
        loc = resp.getheader("Location")
        conn.close()
        self.assertEqual(resp.status, 302)
        return loc

    def sign_in(self, next_path="/assets", state_cookie=None, edit_query=None):
        st, hd, _ = self.req("GET", "/auth/oidc/login?next=" + urllib.parse.quote(next_path))
        self.assertEqual(st, 302)
        state, raw = self.cookie(hd, "fathom_oidc")
        self.assertIn("HttpOnly", raw)
        self.assertIn("Path=/auth/oidc/", raw)
        back = self.authorize(hd["Location"])
        self.assertTrue(back.startswith("http://127.0.0.1/auth/oidc/callback?"), back)
        query = urllib.parse.urlsplit(back).query
        if edit_query:
            query = edit_query(query)
        jar = "fathom_oidc=" + (state if state_cookie is None else state_cookie)
        return self.req("GET", "/auth/oidc/callback?" + query, cookie=jar)

    def refused(self, code, **kw):
        st, hd, _ = self.sign_in(**kw)
        self.assertEqual((st, hd["Location"]), (302, "/login?sso_error=" + code))
        self.assertIsNone(self.cookie(hd, "fathom_session")[0])
        self.assertIn("Max-Age=0", self.cookie(hd, "fathom_oidc")[1])

    def test_authorize_request(self):
        st, hd, _ = self.req("GET", "/auth/oidc/login?next=/assets")
        u = urllib.parse.urlsplit(hd["Location"])
        q = dict(urllib.parse.parse_qsl(u.query))
        self.assertEqual(u.path, "/authorize")
        self.assertEqual((q["response_type"], q["client_id"], q["scope"], q["code_challenge_method"]), ("code", fake.CLIENT_ID, "openid profile email", "S256"))
        self.assertEqual(q["redirect_uri"], "http://127.0.0.1/auth/oidc/callback")
        self.assertTrue(q["state"] and q["nonce"] and len(q["code_challenge"]) == 43)
        self.assertNotIn(fake.CLIENT_SECRET, hd["Location"])
        with temp_env(FATHOM_PUBLIC_URL="https://fathom.example.org/"):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.req("GET", "/auth/oidc/login")[1]["Location"]).query))
            self.assertEqual(q["redirect_uri"], "https://fathom.example.org/auth/oidc/callback")

    def test_existing_user_signs_in_and_is_linked(self):
        st, hd, _ = self.sign_in("/assets")
        self.assertEqual((st, hd["Location"]), (302, "/assets"))
        sess, raw = self.cookie(hd, "fathom_session")
        self.assertIn("HttpOnly", raw)
        self.assertIn("Max-Age=0", self.cookie(hd, "fathom_oidc")[1])
        s = self.req("GET", "/api/v2/session", cookie="fathom_session=" + sess)[2]
        self.assertEqual((s["authenticated"], s["user"]["username"], s["signed_in_with"]), (True, "ada@example.org", "oidc"))
        self.assertEqual(s["mfa"]["enrol"], False, "an admin signed in with the provider is not asked to enrol locally")
        self.assertEqual(self.req("GET", "/api/v2/projects", cookie="fathom_session=" + sess)[0], 200)
        self.assertEqual(self.req("GET", "/api/v2/projects", headers=basic("ada@example.org", "ada-password-1"))[2]["code"], "mfa_enrol_required",
                         "the password path still requires local MFA")
        self.assertTrue(self.users.get_user("ada@example.org")["oidc"])
        # Later sign-ins match the subject even when the username claim changes.
        self.idp.claims = {"sub": "sub-ada", "preferred_username": "ada.renamed@example.org"}
        st, hd, _ = self.sign_in("/")
        self.assertEqual((st, hd["Location"]), (302, "/"))
        # Email match is case-insensitive and links tom.
        self.idp.claims = {"sub": "sub-tom", "preferred_username": "tom.smith@example.ORG"}
        st, hd, _ = self.sign_in("//evil.example.org/x")
        self.assertEqual((st, hd["Location"]), (302, "/"), "next stays on this server")
        self.assertTrue(self.users.get_user("tom")["oidc"])

    def test_refusals(self):
        self.idp.claims = {"sub": "sub-nobody", "preferred_username": "nobody@example.org"}
        self.refused("no_account")
        self.assertEqual([u["username"] for u in self.users.list_users() if u.get("oidc")], [], "no account is created")
        self.idp.claims = {"sub": "sub-ada", "preferred_username": "ada@example.org"}
        self.refused("state", state_cookie="")
        self.refused("state", state_cookie="garbage.sig")
        self.refused("state", edit_query=lambda q: q.replace("state=", "state=x"))
        for fault in ("alg", "aud", "iss", "nonce", "exp", "sig", "kid"):
            self.idp.tamper = fault
            self.refused("token")
        self.idp.deny = True
        self.refused("provider")
        self.idp.deny = False
        self.refused("provider", edit_query=lambda q: q.replace("code=", "code=x"))
        # Linked to another subject: a different identity with the same name is refused.
        self.assertEqual(self.sign_in()[0], 302)
        self.idp.claims = {"sub": "sub-impostor", "preferred_username": "ada@example.org"}
        self.refused("conflict")
        self.idp.claims = {"sub": "sub-tom", "preferred_username": "tom"}
        self.users.set_disabled("tom", True)
        self.refused("disabled")

    def test_unlink_cli_and_off(self):
        self.sign_in()
        with temp_env(FATHOM_MFA_REQUIRED="0"):
            self.assertEqual(self.req("PATCH", "/api/v2/users/ada@example.org", {"oidc_sub": "x"}, headers=basic("ada@example.org", "ada-password-1"))[0], 400)
            st, _, b = self.req("PATCH", "/api/v2/users/ada@example.org", {"oidc_sub": None}, headers=basic("ada@example.org", "ada-password-1"))
        self.assertEqual((st, b["user"]["oidc"]), (200, False))
        cli = requires("cli")
        self.sign_in()
        with redirect_stdout(io.StringIO()) as buf:
            cli.main(["user", "list"])
            cli.main(["oidc", "check"])
            cli.main(["user", "oidc-unlink", "ada@example.org"])
        out = buf.getvalue()
        self.assertRegex(out, r"ada@example.org\tadmin.* sso")
        self.assertIn("issuer: " + self.idp.issuer, out)
        self.assertIn("redirect URI: <FATHOM_PUBLIC_URL>/auth/oidc/callback", out)
        self.assertIn("ok: discovery and keys", out)
        self.assertIn("ok: ada@example.org is no longer linked", out)
        self.assertNotIn(fake.CLIENT_SECRET, out)
        self.assertFalse(self.users.get_user("ada@example.org")["oidc"])
        s = self.req("GET", "/api/v2/session")[2]
        self.assertEqual(s["sso"], {"label": "Sign in with Test IdP", "url": "/auth/oidc/login"})
        with temp_env(FATHOM_OIDC_ISSUER=None):
            self.assertNotIn("sso", self.req("GET", "/api/v2/session")[2])
            self.assertEqual(self.req("GET", "/auth/oidc/login")[0], 404)
            self.assertEqual(self.req("GET", "/auth/oidc/callback?code=x&state=y")[0], 404)
        with temp_env(FATHOM_OIDC_ISSUER="http://idp.example.org"):
            st, hd, _ = self.req("GET", "/auth/oidc/login")
            self.assertEqual((st, hd["Location"]), (302, "/login?sso_error=provider"), "plain http is refused before any request")


if __name__ == "__main__":
    unittest.main()
