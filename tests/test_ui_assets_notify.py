"""Email notifications in the UI (SPEC §6.18, FR-AIM-110..113).

Login on, mail to a localhost SMTP sink. An inventory admin sets the digest hour and who gets damage
reports under Catalog › Settings, sends a test email (it reaches the sink and shows in the outbox) and
previews the digest; a technician sets an email and turns low stock off from My items › Notifications
(overdue and damage stay unavailable for the role); the account menu of the project app opens the same
form. Skips without Chrome (set ``FATHOM_CHROME``).
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request

try:
    from _smtp_sink import SmtpSink
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._smtp_sink import SmtpSink
    from tests._ui import UiCase


class AssetNotifyUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AssetNotifyUi, cls).setUpClass()
        from fathom import users

        cls.sink = SmtpSink().__enter__()
        cls._env = {k: os.environ.get(k) for k in cls.sink.env()}
        os.environ.update(cls.sink.env())
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("tom", "tom-password-1", role="viewer", inventory_role="technician")
        users.set_email("ada", "ada@example.org")
        cls._api("POST", "/api/v2/shelf/stock", {"sku": "AA", "description": "AA battery", "category": "battery", "reorder": {"point": 10, "qty": 48}})

    @classmethod
    def tearDownClass(cls) -> None:
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls.sink.__exit__(None, None, None)
        super(AssetNotifyUi, cls).tearDownClass()

    @classmethod
    def _api(cls, method: str, path: str, body=None, user: str = "ada"):
        data = json.dumps(body).encode() if body is not None else None
        auth = base64.b64encode(("%s:%s-password-1" % (user, user)).encode()).decode()
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json",
                                              "Authorization": "Basic " + auth})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def signed_in(self, username: str, path: str, size: str = "d"):
        from fathom import users

        cookie = users.make_session(users.get_user(username))
        cm = self.open("/login", size, ready=False)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.command("Network.enable")
        pg.command("Network.setCookie", {"name": "fathom_session", "value": cookie, "url": self.base + "/", "httpOnly": True, "sameSite": "Lax"})
        pg.goto(path)
        return pg

    def _set(self, pg, el_id: str, value: str) -> None:
        pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); })"
              "(document.getElementById(%s))" % (json.dumps(value), json.dumps(el_id)))

    def test_settings_test_email_and_preview(self):
        pg = self.signed_in("ada", "/assets#/catalog?t=settings")
        pg.wait_for("!!document.getElementById('as-set-hour') && !!document.querySelector('#as-email-outbox')")
        self.assertIn("127.0.0.1", pg.js("document.getElementById('as-email-status').textContent"))
        self.assertEqual(pg.js("document.getElementById('as-set-hour').value"), "7")
        self._set(pg, "as-set-hour", "6")
        self._set(pg, "as-set-damage-to", "technicians")
        pg.js("document.getElementById('as-set-reminders').click(); 1")
        pg.click("#as-set-save")
        pg.wait_for("!!document.getElementById('as-set-hour') && document.getElementById('as-set-hour').value === '6'")
        nt = self._api("GET", "/api/v2/shelf/catalog")["settings"]["notify"]
        self.assertEqual(nt, {"hour": 6, "borrower_reminders": True, "damage_to": "technicians"})
        pg.wait_for("!!document.getElementById('as-email-test') && !document.getElementById('as-email-test').disabled")
        pg.click("#as-email-test")
        pg.wait_for("!!document.querySelector('#as-email-outbox tr[data-kind=test]')")
        self.assertIn("Sent", pg.js("document.querySelector('#as-email-outbox tr[data-kind=test]').textContent"))
        self.assertEqual([m["to"] for m in self.sink.messages if m["subject"] == "Fathom test email"], [["ada@example.org"]])
        pg.click("#as-email-preview")
        pg.wait_for("!!document.getElementById('as-email-preview-dlg')")
        self.assertIn("ada@example.org", pg.js("document.getElementById('as-email-preview-dlg').textContent"))
        self.assertIn("Low stock", pg.js("document.querySelector('#as-email-preview-dlg pre').textContent"))
        pg.shot("assets-email-settings-d")
        self.assertEqual(pg.js("window.__fathomErrors || []"), [])
        self._api("PATCH", "/api/v2/shelf/settings", {"notify": {"hour": 7, "borrower_reminders": False, "damage_to": "managers"}})

    def test_my_notifications_as_technician(self):
        pg = self.signed_in("tom", "/assets#/me", "m")
        pg.wait_for("!!document.getElementById('as-mine-notify')")
        pg.click("#as-mine-notify")
        pg.wait_for("!!document.getElementById('nt-form')")
        self.assertTrue(pg.js("document.getElementById('nt-overdue').disabled && document.getElementById('nt-damage').disabled"))
        self.assertTrue(pg.js("document.getElementById('nt-low_stock').checked"))
        self._set(pg, "nt-email", "nope")
        pg.click("#as-nt-dlg [data-act=save]")
        pg.wait_for("!document.querySelector('#as-nt-dlg .as-dlg-err').hidden")
        self._set(pg, "nt-email", "tom@example.org")
        pg.js("document.getElementById('nt-low_stock').click(); 1")
        pg.shot("assets-notify-dialog-m")
        pg.click("#as-nt-dlg [data-act=save]")
        pg.wait_for("!document.getElementById('as-nt-dlg')")
        me = self._api("GET", "/api/v2/me/notify", user="tom")
        self.assertEqual((me["email"], me["notify"]["low_stock"], me["notify"]["expiring"]), ("tom@example.org", False, True))
        self.assertEqual(pg.js("window.__fathomErrors || []"), [])

    def test_account_menu_opens_notifications(self):
        pg = self.signed_in("ada", "/")
        pg.wait_for("!!document.getElementById('app-user')")
        pg.click("#app-user")
        pg.wait_for("!!document.getElementById('app-menu-notify')")
        pg.click("#app-menu-notify")
        pg.wait_for("!!document.getElementById('nt-form')")
        self.assertEqual(pg.js("document.getElementById('nt-email').value"), "ada@example.org")
        self.assertFalse(pg.js("document.getElementById('nt-damage').disabled"))
        self.assertFalse(pg.js("!!document.getElementById('nt-off')"), "email is on")
        pg.shot("app-notify-dialog-d")
