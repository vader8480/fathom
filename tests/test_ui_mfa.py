"""Two-step sign-in in the UI (SPEC FR-USER-20..24, §6.19).

Login on, role requirement on (admins and managers). An admin without MFA signs in and lands on the
enrolment step (QR, key, first code, recovery codes that must be acknowledged) before reaching the app;
a second sign-in asks for the code, refusing a wrong one. A required admin opening /assets is sent to
enrolment. An editor turns it on from the account menu; an admin resets it under Settings › Users,
which signs the editor out. Catalog › Settings lists the required roles. Skips without Chrome.
"""
from __future__ import annotations

import json
import os

from fathom import mfa

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase


def _set(pg, el_id: str, value: str) -> None:
    pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event('input', {bubbles: true})); })(document.getElementById(%s))"
          % (json.dumps(value), json.dumps(el_id)))


def _code(user: str, offset: int = 0) -> str:
    from fathom import users

    return mfa.code_at(users.mfa_record(user)["secret"], mfa.step_now() + offset)


class MfaUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(MfaUi, cls).setUpClass()
        from fathom import users

        cls._req = os.environ.get("FATHOM_MFA_REQUIRED")
        os.environ["FATHOM_MFA_REQUIRED"] = "1"
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("bob", "bob-password-1", role="admin")
        users.add_user("root", "root-password-1", role="admin")
        users.add_user("tom", "tom-password-1", role="editor")
        root = users.get_user("root")
        mfa.begin(root)
        mfa.confirm(root, _code("root"))

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._req is None:
            os.environ.pop("FATHOM_MFA_REQUIRED", None)
        else:
            os.environ["FATHOM_MFA_REQUIRED"] = cls._req
        super(MfaUi, cls).tearDownClass()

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

    def sign_in(self, pg, user: str) -> None:
        pg.wait_for("!!document.getElementById('login-user') && !document.getElementById('login-submit').disabled")
        _set(pg, "login-user", user)
        _set(pg, "login-pass", user + "-password-1")
        pg.click("#login-submit")

    def test_admin_enrols_then_second_login_asks_for_code(self):
        pg = self.page("/login")
        self.sign_in(pg, "ada")
        pg.wait_for("!!document.querySelector('#mfa-qr') && document.querySelector('#mfa-qr').naturalWidth > 0", timeout=10)
        self.assertTrue(pg.js("document.getElementById('login-form').hidden"))
        self.assertRegex(pg.js("document.getElementById('mfa-secret').textContent"), r"^[A-Z2-7]{4}( [A-Z2-7]{4}){7}$")
        pg.shot("mfa-enrol")
        _set(pg, "mfa-code", "000000")
        pg.click("#mfa-confirm")
        pg.wait_for("document.getElementById('mfa-error').textContent.indexOf('did not work') >= 0")
        _set(pg, "mfa-code", _code("ada"))
        pg.click("#mfa-confirm")
        pg.wait_for("document.querySelectorAll('#mfa-codes li').length === 10")
        self.assertTrue(pg.js("document.getElementById('mfa-done').disabled"), "Continue waits for the saved check")
        pg.shot("mfa-recovery")
        pg.click("#mfa-saved")
        pg.click("#mfa-done")
        pg.wait_for("location.pathname === '/' && !!document.getElementById('app-user')", timeout=10)
        # Second sign-in: password, then the code.
        pg.command("Network.clearBrowserCookies")
        pg.goto("/login", ready=False)
        self.sign_in(pg, "ada")
        pg.wait_for("!!document.getElementById('mfa-login-code')")
        pg.shot("mfa-login-code")
        _set(pg, "mfa-login-code", "12")
        pg.click("#mfa-login-submit")
        pg.wait_for("document.getElementById('mfa-login-error').textContent.indexOf('6-digit') >= 0")
        _set(pg, "mfa-login-code", _code("ada", 1))
        pg.click("#mfa-login-submit")
        pg.wait_for("location.pathname === '/' && !!document.getElementById('app-user')", timeout=10)

    def test_required_admin_is_sent_to_enrolment(self):
        for size in ("d", "m"):
            with self.subTest(size=size):
                pg = self.page("/assets", size, user="bob")
                pg.wait_for("location.pathname === '/login' && location.search.indexOf('enrol=1') >= 0 && !!document.getElementById('mfa-qr')", timeout=10)
                self.assertIn("Your role requires", pg.js("document.getElementById('mfa-step').textContent"))
                self.assertLessEqual(pg.page_hscroll(), 0)
                if size == "m":
                    pg.shot("mfa-enrol-m")

    def test_account_menu_and_admin_reset(self):
        from fathom import users

        pg = self.page("/#/campus-demo/main/patch", user="tom")
        pg.wait_for("!!document.getElementById('app-user')", timeout=10)
        pg.click("#app-user")
        pg.click("#app-menu-mfa")
        pg.wait_for("!!document.getElementById('mfa-status')")
        self.assertIn("Off.", pg.js("document.getElementById('mfa-status').textContent"))
        pg.click("#mfa-on")
        pg.wait_for("!!document.getElementById('mfa-code')")
        _set(pg, "mfa-code", _code("tom"))
        pg.click("#mfa-confirm")
        pg.wait_for("document.querySelectorAll('#mfa-codes li').length === 10")
        pg.click("#mfa-saved")
        pg.click("#mfa-done")
        pg.wait_for("!!document.getElementById('mfa-status') && document.getElementById('mfa-status').getAttribute('data-enabled') === '1'")
        self.assertIn("10 recovery codes left", pg.js("document.getElementById('mfa-status').textContent"))
        pg.shot("mfa-account")
        self.assertTrue(users.get_user("tom")["mfa"])
        # An admin resets it from Settings › Users.
        adm = self.page("/#/campus-demo/main/settings/users", user="root")
        adm.wait_for("!!document.querySelector('.adm-panel tr.dt-row[data-user=tom] td[data-col=mfa] [data-mfa=on]')", timeout=10)
        self.assertEqual(adm.js("document.querySelector('.adm-panel tr.dt-row[data-user=ada] td[data-col=mfa]').textContent"), "Off")
        acts = adm.js("Array.prototype.map.call(document.querySelectorAll('.adm-panel tr.dt-row[data-user=tom] .adm-acts button'), function (b) { return b.textContent; })")
        self.assertEqual(acts, ["Access", "Email", "Reset MFA", "Reset password", "Remove"])
        adm.click(".adm-panel tr.dt-row[data-user=tom] button[data-act=mfa-reset]")
        adm.wait_for("!!document.querySelector('.app-dialog footer button.danger')")
        adm.shot("mfa-reset-confirm")
        adm.click(".app-dialog footer button.danger")
        adm.wait_for("!!document.querySelector('.adm-panel tr.dt-row[data-user=tom] td[data-col=mfa] [data-mfa=off]')", timeout=10)
        self.assertFalse(users.get_user("tom")["mfa"])
        self.assertFalse(pg.eval("fetch('/api/v2/session').then(function (r) { return r.json(); }).then(function (s) { return s.authenticated; })"),
                         "the reset signs tom out")

    def test_settings_lists_required_roles(self):
        pg = self.page("/assets#/catalog?t=settings", user="root")
        pg.wait_for("!!document.getElementById('as-set-mfa-admin')", timeout=10)
        got = pg.js("Array.prototype.filter.call(document.querySelectorAll('#as-set-mfa input'), function (b) { return b.checked; }).map(function (b) { return b.getAttribute('data-mfa-role'); })")
        self.assertEqual(got, ["admin", "manager"])
