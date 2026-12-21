"""OIDC sign-in in the UI (SPEC FR-USER-25..29, §6.20) against the local fake provider.

The login page shows the provider button; an existing user signs in with it (the provider redirects
straight back) and lands where they were going, linked; an unknown user comes back to the login page
with an explanation. Settings › Users shows the SSO column and unlinks. Skips without Chrome.
"""
from __future__ import annotations

import os

from fathom import oidc

try:
    import _fake_idp as fake
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests import _fake_idp as fake
    from tests._ui import UiCase


class OidcUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(OidcUi, cls).setUpClass()
        from fathom import users

        cls.idp = fake.FakeIdp().__enter__()
        cls._env = {k: os.environ.get(k) for k in cls.idp.env()}
        os.environ.update(cls.idp.env())
        oidc.clear_cache()
        users.add_user("ada@example.org", "ada-password-1", role="admin")
        users.add_user("root", "root-password-1", role="admin")

    @classmethod
    def tearDownClass(cls) -> None:
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls.idp.__exit__()
        oidc.clear_cache()
        super(OidcUi, cls).tearDownClass()

    def page(self, path: str, size: str = "d", user: str = ""):
        from fathom import users

        cm = self.open("/login", size, ready=False)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        if user:
            pg.command("Network.enable")
            pg.command("Network.setCookie", {"name": "fathom_session", "value": users.make_session(users.get_user(user)),
                                             "url": self.base + "/", "httpOnly": True, "sameSite": "Lax"})
        pg.goto(path, ready=False)
        return pg

    def test_sign_in_with_provider_and_unknown_user(self):
        from fathom import users

        for size in ("d", "m"):
            with self.subTest(size=size):
                self.idp.claims = {"sub": "sub-nobody", "preferred_username": "nobody@example.org"}
                pg = self.page("/login?next=%2Fassets", size)
                pg.wait_for("!!document.getElementById('login-sso')")
                self.assertEqual(pg.js("document.getElementById('login-sso').textContent"), "Sign in with Test IdP")
                self.assertLessEqual(pg.page_hscroll(), 0)
                if size == "d":
                    pg.shot("oidc-login")
                pg.click("#login-sso")
                pg.wait_for("location.search.indexOf('sso_error=no_account') >= 0 && document.getElementById('login-error').textContent.length > 0", timeout=10)
                self.assertIn("not set up in Fathom", pg.js("document.getElementById('login-error').textContent"))
                if size == "d":
                    pg.shot("oidc-unknown")
                self.idp.claims = {"sub": "sub-ada-" + size, "preferred_username": "ADA@example.org"}
                users.unlink_oidc("ada@example.org")
                pg.goto("/login?next=%2Fassets", ready=False)
                pg.wait_for("!!document.getElementById('login-sso')")
                pg.click("#login-sso")
                pg.wait_for("location.pathname === '/assets' && !!document.getElementById('as-signout')", timeout=10)
                self.assertTrue(pg.js("fetch('/api/v2/session').then(function (r) { return r.json(); }).then(function (s) { return s.signed_in_with === 'oidc' && s.user.username === 'ada@example.org'; })"))
                self.assertTrue(users.get_user("ada@example.org")["oidc"])

    def test_users_table_unlinks(self):
        from fathom import users

        if not users.get_user("ada@example.org")["oidc"]:
            users.link_oidc("sub-ada-table", "ada@example.org")
        pg = self.page("/#/campus-demo/main/settings/users", user="root")
        pg.wait_for("!!document.querySelector('.adm-panel tr.dt-row[data-user=\"ada@example.org\"] [data-sso=linked]')", timeout=10)
        self.assertEqual(pg.js("document.querySelector('.adm-panel tr.dt-row[data-user=root] td[data-col=sso]').textContent"), "\u2014")
        pg.click(".adm-panel tr.dt-row[data-user=\"ada@example.org\"] button[data-act=sso-unlink]")
        pg.wait_for("!!document.querySelector('.app-dialog footer button.primary')")
        pg.shot("oidc-unlink")
        pg.click(".app-dialog footer button.primary")
        pg.wait_for("!!document.querySelector('.adm-panel tr.dt-row[data-user=\"ada@example.org\"] [data-sso=no]')", timeout=10)
        self.assertFalse(users.get_user("ada@example.org")["oidc"])
