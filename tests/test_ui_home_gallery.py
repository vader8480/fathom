"""HOME gallery (SPEC §6.13.7a, FR-GAL-01..04) in the app: folders, Move to, Make private and Who has access on the
home project cards, with login off (everyone is admin, Make private explained as unavailable) and with login on
(per-project roles decide each menu item; Make private revokes the share links, Undo brings them back)."""
from __future__ import annotations

import base64
import json
import unittest
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

HOME = "#/campus-demo/main/home"


def q(s: str) -> str:
    return json.dumps(s)


def api(base, method, path, body=None, auth=None):
    hd = {"X-Fathom": "1", "Content-Type": "application/json"}
    if auth:
        hd["Authorization"] = "Basic " + base64.b64encode(("%s:%s" % auth).encode()).decode()
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=hd)
    with urllib.request.urlopen(req, timeout=10) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


class GalleryUi(UiCase):
    def home(self, pg) -> None:
        pg.wait_for("!!document.querySelector('#app-main .hm-title')")
        pg.wait_for("!!document.querySelector('section.hm-projects .hm-gal-card')")

    def menu(self, pg, project: str) -> None:
        pg.click(".hm-gal-card[data-project=%s] .hm-gal-more" % project)
        pg.wait_for("!!document.querySelector('.hm-gal-menu')")

    def dialog_ok(self, pg) -> None:
        pg.click(".app-dialog footer button.primary")
        pg.wait_for("!document.querySelector('.app-dialog')")

    def folder_of(self, pg, project: str) -> str:
        return pg.js("(function (el) { return el ? el.closest('.hm-folder').dataset.folder : null; })(document.querySelector('.hm-gal-card[data-project=%s]'))" % project)


class GalleryLoginOff(GalleryUi):
    def test_new_folder_move_and_delete(self):
        for size in ("d", "m"):
            with self.subTest(size=size), self.open(HOME, size) as pg:
                self.home(pg)
                self.assertEqual(pg.smoke["errors"], [])
                self.assertFalse(pg.js("!!document.querySelector('.hm-folder-head')"), "no folder headings until a folder exists")
                # New folder…
                pg.click(".hm-gal-new")
                pg.wait_for("!!document.querySelector('.app-dialog input')")
                pg.js("document.querySelector('.app-dialog input').value = 'Main campus ' + %s; 1" % q(size))
                self.dialog_ok(pg)
                name = "Main campus " + size
                pg.wait_for("[].some.call(document.querySelectorAll('.hm-folder-name'), function (e) { return e.textContent.indexOf(%s) === 0; })" % q(name))
                self.assertTrue(pg.js("!!document.querySelector('.hm-folder[data-folder=none] .hm-folder-head')"), "No folder heading once folders exist")
                # Move to…
                self.menu(pg, "sunday-demo")
                self.assertEqual(pg.js("[].map.call(document.querySelectorAll('.hm-gal-menu button'), function (b) { return b.dataset.action; })"),
                                 ["open", "move", "private", "access"])
                why = pg.js("(document.querySelector('.hm-gal-why[data-why=private]') || {}).textContent || ''")
                self.assertIn("Sign-in is off", why, "Make private explains why it is unavailable")
                self.assertTrue(pg.js("document.querySelector('.hm-gal-menu button[data-action=private]').disabled"))
                pg.click(".hm-gal-menu button[data-action=move]")
                pg.wait_for("!!document.querySelector('#hm-move-to')")
                pg.js("""(function (s, n) { for (var i = 0; i < s.options.length; i++) if (s.options[i].text === n) s.value = s.options[i].value;
                  s.dispatchEvent(new Event('change')); })(document.querySelector('#hm-move-to'), %s); 1""" % q(name))
                pg.shot("gallery-move-" + size)
                self.dialog_ok(pg)
                pg.wait_for("(function (el) { return el && el.closest('.hm-folder').dataset.folder !== 'none'; })(document.querySelector('.hm-gal-card[data-project=sunday-demo]'))")
                fid = self.folder_of(pg, "sunday-demo")
                rows = {p["name"]: p for p in api(self.base, "GET", "/api/v2/projects")["projects"]}
                self.assertEqual(rows["sunday-demo"]["folder"], fid, "the server has the move")
                self.assertEqual(pg.js("document.querySelector('.hm-gal-card[data-project=sunday-demo] .hm-gal-badge').dataset.badge"), "open")
                self.assertLessEqual(pg.page_hscroll(), 0)
                pg.shot("gallery-folders-" + size)
                # Delete folder… returns the project to No folder; the project stays
                pg.click(".hm-folder[data-folder=%s] .hm-folder-head .hm-gal-more" % fid)
                pg.click(".hm-gal-menu button[data-action=delete]")
                pg.wait_for("!!document.querySelector('.app-dialog')")
                self.assertIn("No project is deleted", pg.js("document.querySelector('.app-dialog .body').textContent"))
                pg.click(".app-dialog footer button.danger")
                pg.wait_for("!document.querySelector('.hm-folder[data-folder=%s]')" % fid)
                pg.wait_for("!!document.querySelector('.hm-gal-card[data-project=sunday-demo]')")
                self.assertEqual(self.folder_of(pg, "sunday-demo"), "none")
                self.assertEqual(pg.js("window.__fathomErrors || []"), [])


class GallerySignedIn(GalleryUi):
    """Login on: val is a viewer with an editor override on campus-demo; eve an editor with a viewer override on sunday-demo."""

    @classmethod
    def setUpClass(cls) -> None:
        super(GallerySignedIn, cls).setUpClass()
        from fathom import users

        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("eve", "eve-password-1", role="editor", projects={"sunday-demo": "viewer"})
        users.add_user("val", "val-password-1", role="viewer", projects={"campus-demo": "editor"})

    def signed_in(self, username: str, size: str):
        from fathom import users

        cookie = users.make_session(users.get_user(username))
        cm = self.open("/login", size, ready=False)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.command("Network.enable")
        pg.command("Network.setCookie", {"name": "fathom_session", "value": cookie, "url": self.base + "/", "httpOnly": True, "sameSite": "Lax"})
        pg.goto("/" + HOME)
        return pg

    def test_menu_follows_project_roles(self):
        pg = self.signed_in("val", "d")
        self.home(pg)
        self.assertFalse(pg.js("!!document.querySelector('.hm-gal-new')"), "a server-wide viewer cannot create folders")
        self.assertIsNone(pg.js("document.querySelector('.hm-gal-card[data-project=sunday-demo] .hm-gal-badge')"), "no share count for a viewer")
        self.menu(pg, "sunday-demo")
        st = pg.js("""(function () { var o = {}; [].forEach.call(document.querySelectorAll('.hm-gal-menu button'), function (b) { o[b.dataset.action] = b.disabled; }); return o; })()""")
        self.assertEqual(st, {"open": False, "move": True, "private": True, "access": True})
        self.assertIn("Your access: Viewer", pg.js("document.querySelector('.hm-gal-why[data-why=access]').textContent"))
        pg.press("Escape")
        self.menu(pg, "campus-demo")
        self.assertFalse(pg.js("document.querySelector('.hm-gal-menu button[data-action=move]').disabled"), "editor override: Move to allowed")
        links = api(self.base, "GET", "/api/v2/projects/campus-demo/shares", auth=("ada", "ada-password-1"))["shares"]
        if links:
            self.assertFalse(pg.js("document.querySelector('.hm-gal-menu button[data-action=private]').disabled"), "editor override + links: Make private")
        else:
            self.assertIn("Already private", pg.js("document.querySelector('.hm-gal-why[data-why=private]').textContent"))
        pg.press("Escape")

    def test_make_private_access_and_undo(self):
        auth = ("ada", "ada-password-1")
        for label, scope in (("Lobby screen", "all"), ("Rack QR", "sop")):
            api(self.base, "POST", "/api/v2/projects/campus-demo/shares", {"label": label, "scope": scope}, auth)
        for size in ("d", "m"):
            with self.subTest(size=size):
                pg = self.signed_in("val", size)
                self.home(pg)
                self.assertEqual(pg.js("document.querySelector('.hm-gal-card[data-project=campus-demo] .hm-gal-badge').textContent"), "2 share links")
                # Who has access…
                self.menu(pg, "campus-demo")
                pg.click(".hm-gal-menu button[data-action=access]")
                pg.wait_for("!!document.querySelector('.hm-gal-access')")
                text = pg.js("document.querySelector('.hm-gal-access').textContent")
                self.assertIn("Full access, always: 1 person", text, "names only for admins")
                self.assertIn("Can edit: 2 people", text)
                self.assertIn("2 share links", text)
                pg.shot("gallery-access-" + size)
                pg.press("Escape")
                pg.wait_for("!document.querySelector('.app-dialog')")
                # Make private…
                self.menu(pg, "campus-demo")
                pg.click(".hm-gal-menu button[data-action=private]")
                pg.wait_for("!!document.querySelector('.app-dialog .hm-gal-access')")
                body = pg.js("document.querySelector('.app-dialog .body').textContent")
                for part in ("Revoke 2 share links", "Lobby screen", "Rack QR (SOPs only)", "QR labels", "admins keep full access"):
                    self.assertIn(part, body)
                pg.shot("gallery-private-confirm-" + size)
                self.dialog_ok(pg)
                pg.wait_for("(document.querySelector('.hm-gal-card[data-project=campus-demo] .hm-gal-badge') || {}).textContent === 'Private'")
                self.assertTrue(pg.js("!!document.querySelector('.app-toast .hm-gal-undo')"), "the toast offers Undo")
                self.assertEqual(api(self.base, "GET", "/api/v2/projects/campus-demo/shares", auth=auth)["shares"], [])
                self.assertEqual(api(self.base, "GET", "/api/v2/projects/campus-demo", auth=auth)["role"], "admin", "admin access untouched")
                # Bring back links from Who has access…
                self.menu(pg, "campus-demo")
                pg.click(".hm-gal-menu button[data-action=access]")
                pg.wait_for("!!document.querySelector('.app-dialog [data-line=revoked]')")
                pg.js("[].filter.call(document.querySelectorAll('.app-dialog footer button'), function (b) { return b.textContent === 'Bring back links'; })[0].click(); 1")
                pg.wait_for("(document.querySelector('.hm-gal-card[data-project=campus-demo] .hm-gal-badge') || {}).textContent === '2 share links'")
                self.assertEqual(len(api(self.base, "GET", "/api/v2/projects/campus-demo/shares", auth=auth)["shares"]), 2)
                self.assertEqual(pg.js("window.__fathomErrors || []"), [])


if __name__ == "__main__":
    unittest.main()
