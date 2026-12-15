"""HOME gallery (SPEC §6.13.7a, FR-GAL-01..06) in the app: folders, Move to, Make signed-in only, Who has access, Undo / Redo
and the trash on the home project cards, with login off (everyone is admin, Make signed-in only explained as unavailable) and
with login on (per-project roles decide each menu item; Make signed-in only revokes the share links, Undo brings them back)."""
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
        pg.js("[].forEach.call(document.querySelectorAll('.app-toast'), function (t) { t.remove(); }); 1")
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
                                 ["open", "move", "duplicate", "private", "members", "access", "trash"])
                why = pg.js("(document.querySelector('.hm-gal-why[data-why=private]') || {}).textContent || ''")
                self.assertIn("Sign-in is off", why, "Make signed-in only explains why it is unavailable")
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

    def hist(self, pg, d: str) -> None:
        pg.wait_for("(function (b) { return b && !b.disabled; })(document.querySelector('.hm-gal-hist[data-history=%s]'))" % d)
        pg.click(".hm-gal-hist[data-history=%s]" % d)

    def server_folder(self, project: str):
        rows = {p["name"]: p for p in api(self.base, "GET", "/api/v2/projects")["projects"]}
        return rows[project]["folder"] if project in rows else None

    def test_undo_redo_and_trash(self):
        for size in ("d", "m"):
            with self.subTest(size=size), self.open(HOME, size) as pg:
                self.home(pg)
                self.assertTrue(pg.js("document.querySelector('.hm-gal-hist[data-history=undo]').disabled"), "nothing to undo yet")
                # Move to… a new folder: one undo step covers both
                name = "Undo me " + size
                self.menu(pg, "sunday-demo")
                pg.click(".hm-gal-menu button[data-action=move]")
                pg.wait_for("!!document.querySelector('#hm-move-to')")
                pg.js("var s = document.querySelector('#hm-move-to'); s.value = '__new__'; s.dispatchEvent(new Event('change')); "
                      "document.querySelector('#hm-move-new').value = %s; 1" % q(name))
                self.dialog_ok(pg)
                pg.wait_for("(function (el) { return el && el.closest('.hm-folder').dataset.folder !== 'none'; })(document.querySelector('.hm-gal-card[data-project=sunday-demo]'))")
                fid = self.folder_of(pg, "sunday-demo")
                self.assertIn(name, pg.js("document.querySelector('.hm-gal-hist[data-history=undo]').title"))
                self.hist(pg, "undo")
                pg.wait_for("!document.querySelector('.hm-folder[data-folder=%s]')" % fid)
                self.assertEqual(self.server_folder("sunday-demo"), "", fr_text("undo moves it back and removes the new folder"))
                self.assertEqual([f for f in api(self.base, "GET", "/api/v2/folders")["folders"] if f["id"] == fid], [])
                self.hist(pg, "redo")
                pg.wait_for("!!document.querySelector('.hm-folder[data-folder=%s] .hm-gal-card[data-project=sunday-demo]')" % fid)
                self.assertEqual(self.server_folder("sunday-demo"), fid, "redo recreates the folder under the same id")
                # keyboard: Ctrl+Z / Ctrl+Shift+Z on Home
                pg.js("document.activeElement && document.activeElement.blur(); 1")
                pg.press("Control+z")
                pg.wait_for("!document.querySelector('.hm-folder[data-folder=%s]')" % fid)
                pg.press("Control+Shift+z")
                pg.wait_for("!!document.querySelector('.hm-folder[data-folder=%s]')" % fid)
                # someone else changes it: undo is refused, nothing is overwritten
                api(self.base, "PUT", "/api/v2/projects/sunday-demo/folder", {"folder": ""})
                self.hist(pg, "undo")
                pg.wait_for("[].some.call(document.querySelectorAll('.app-toast'), function (t) { return t.textContent.indexOf('Could not undo') === 0; })")
                self.assertEqual(self.server_folder("sunday-demo"), "", "the other change stands")
                api(self.base, "DELETE", "/api/v2/folders/" + fid)
                # Move to trash (typed name), Restore from the Trash section, Undo / Redo of both
                pg.goto("/" + HOME)
                self.home(pg)
                self.menu(pg, "sunday-demo")
                pg.click(".hm-gal-menu button[data-action=trash]")
                pg.wait_for("!!document.querySelector('.app-dialog input')")
                self.assertIn("restore it", pg.js("document.querySelector('.app-dialog .body').textContent"))
                pg.js("document.querySelector('.app-dialog input').value = 'sunday-demo'; 1")
                self.dialog_ok(pg)
                pg.wait_for("!document.querySelector('.hm-gal-card[data-project=sunday-demo]')")
                self.assertIsNone(self.server_folder("sunday-demo"))
                pg.wait_for("!!document.querySelector('.hm-trash .hm-trash-card')")
                pg.js("document.querySelector('.hm-trash').open = true; 1")
                self.assertIn("Deleted for good in 30 days", pg.js("document.querySelector('.hm-trash').textContent"))
                self.assertTrue(pg.js("!!document.querySelector('.hm-trash a[data-link=settings-trash]')"))
                pg.shot("gallery-trash-" + size)
                self.assertLessEqual(pg.page_hscroll(), 0)
                self.hist(pg, "undo")
                pg.wait_for("!!document.querySelector('.hm-gal-card[data-project=sunday-demo]')")
                self.assertEqual(self.server_folder("sunday-demo"), "", "undo restores it")
                self.hist(pg, "redo")
                pg.wait_for("!document.querySelector('.hm-gal-card[data-project=sunday-demo]')")
                pg.js("document.querySelector('.hm-trash').open = true; 1")
                pg.js("[].forEach.call(document.querySelectorAll('.app-toast'), function (t) { t.remove(); }); 1")
                pg.click(".hm-trash-card .hm-trash-restore")
                pg.wait_for("!!document.querySelector('.hm-gal-card[data-project=sunday-demo]')")
                self.assertEqual(self.server_folder("sunday-demo"), "")
                self.assertFalse(pg.js("!!document.querySelector('.hm-trash-card')"), "trash empty again")
                self.assertEqual(pg.js("window.__fathomErrors || []"), [])


def fr_text(s: str) -> str:
    return "FR-GAL-06: " + s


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
        self.assertFalse(pg.js("!!document.querySelector('.hm-gal-hist, .hm-trash')"), "nor gets Undo / Redo or the admin-only trash")
        self.assertIsNone(pg.js("document.querySelector('.hm-gal-card[data-project=sunday-demo] .hm-gal-badge')"), "no share count for a viewer")
        self.menu(pg, "sunday-demo")
        st = pg.js("""(function () { var o = {}; [].forEach.call(document.querySelectorAll('.hm-gal-menu button'), function (b) { o[b.dataset.action] = b.disabled; }); return o; })()""")
        self.assertEqual(st, {"open": False, "move": True, "duplicate": True, "private": True, "members": True, "access": True, "trash": True})
        self.assertIn("Only admins", pg.js("document.querySelector('.hm-gal-why[data-why=trash]').textContent"))
        self.assertIn("Your access: Viewer", pg.js("document.querySelector('.hm-gal-why[data-why=access]').textContent"))
        pg.press("Escape")
        self.menu(pg, "campus-demo")
        self.assertFalse(pg.js("document.querySelector('.hm-gal-menu button[data-action=move]').disabled"), "editor override: Move to allowed")
        links = api(self.base, "GET", "/api/v2/projects/campus-demo/shares", auth=("ada", "ada-password-1"))["shares"]
        if links:
            self.assertFalse(pg.js("document.querySelector('.hm-gal-menu button[data-action=private]').disabled"), "editor override + links: Make signed-in only")
        else:
            self.assertIn("Already signed-in only", pg.js("document.querySelector('.hm-gal-why[data-why=private]').textContent"))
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
                # Make signed-in only…
                self.menu(pg, "campus-demo")
                pg.click(".hm-gal-menu button[data-action=private]")
                pg.wait_for("!!document.querySelector('.app-dialog .hm-gal-access')")
                body = pg.js("document.querySelector('.app-dialog .body').textContent")
                for part in ("does not hide it", "every enabled account can still view it", "Revoke 2 share links", "Lobby screen", "Rack QR (SOPs only)", "QR labels", "admins keep full access"):
                    self.assertIn(part, body)
                pg.shot("gallery-private-confirm-" + size)
                self.dialog_ok(pg)
                pg.wait_for("(document.querySelector('.hm-gal-card[data-project=campus-demo] .hm-gal-badge') || {}).textContent === 'Signed-in only'")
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


class GalleryDuplicate(GalleryUi):
    """FR-GAL-07 on its own server: Duplicate from the card menu (createGallery extraItems)."""

    def hist(self, pg, d: str) -> None:
        GalleryLoginOff.hist(self, pg, d)

    def server_folder(self, project: str):
        return GalleryLoginOff.server_folder(self, project)

    def test_duplicate_lands_in_the_folder_and_leaves_undo_alone(self):
        fid = api(self.base, "POST", "/api/v2/folders", {"name": "Dup wing"})["folder"]["id"]
        with self.open(HOME, "d") as pg:
            self.home(pg)
            self.menu(pg, "sunday-demo")
            pg.click(".hm-gal-menu button[data-action=move]")
            pg.wait_for("!!document.querySelector('#hm-move-to')")
            pg.js("(function (s) { s.value = %s; s.dispatchEvent(new Event('change')); })(document.querySelector('#hm-move-to')); 1" % q(fid))
            self.dialog_ok(pg)
            pg.wait_for("(function (el) { return el && el.closest('.hm-folder').dataset.folder === %s; })(document.querySelector('.hm-gal-card[data-project=sunday-demo]'))" % q(fid))
            self.menu(pg, "sunday-demo")
            self.assertFalse(pg.js("document.querySelector('.hm-gal-menu button[data-action=duplicate]').disabled"))
            pg.click(".hm-gal-menu button[data-action=duplicate]")
            pg.wait_for("!!document.querySelector('.app-dialog input')")
            body = pg.js("document.querySelector('.app-dialog').textContent")
            self.assertIn("draft inventory", body)
            self.assertIn("share links and per-project access settings stay with the original", body)
            self.assertNotIn("private", body.lower())
            self.assertEqual(pg.js("document.querySelector('.app-dialog input').value"), "sunday-demo-copy")
            self.dialog_ok(pg)
            pg.wait_for("!!document.querySelector('.hm-gal-card[data-project=sunday-demo-copy]')", 10)
            self.assertEqual(self.folder_of(pg, "sunday-demo-copy"), fid, "the copy sits next to the source")
            self.assertEqual(self.server_folder("sunday-demo-copy"), fid)
            pg.shot("gallery-duplicate-d")
            # Undo steps back through the move only; the copy is not an undo step
            self.hist(pg, "undo")
            pg.wait_for("(function (el) { return el && el.closest('.hm-folder').dataset.folder === 'none'; })(document.querySelector('.hm-gal-card[data-project=sunday-demo]'))")
            self.assertEqual(self.server_folder("sunday-demo-copy"), fid, "Undo leaves the copy alone")
            self.assertTrue(pg.js("!!document.querySelector('.hm-gal-card[data-project=sunday-demo-copy]')"))
            self.hist(pg, "redo")
            pg.wait_for("(function (el) { return el && el.closest('.hm-folder').dataset.folder === %s; })(document.querySelector('.hm-gal-card[data-project=sunday-demo]'))" % q(fid))
            self.assertEqual(pg.js("window.__fathomErrors || []"), [])


class GalleryMembersOnly(GalleryUi):
    """FR-ACC-03 / FR-ACC-05 on its own server, next to Duplicate: an admin turns on Members only from the card menu
    (blocked while share links are active, typed-name confirmation); a non-member's browser drops the project, its
    storage keys and its cached pages on the next project list, and everything on sign-out."""

    @classmethod
    def setUpClass(cls) -> None:
        super(GalleryMembersOnly, cls).setUpClass()
        from fathom import users

        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("eve", "eve-password-1", role="editor")
        users.add_user("mia", "mia-password-1", role="viewer", projects={"sunday-demo": "viewer"})

    def signed_in(self, username: str, size: str):
        return GallerySignedIn.signed_in(self, username, size)

    def test_members_only_dialog_and_cache_purge(self):
        auth = ("ada", "ada-password-1")
        api(self.base, "POST", "/api/v2/projects/sunday-demo/shares", {"label": "Lobby", "scope": "all"}, auth)
        eve = self.signed_in("eve", "d")
        self.home(eve)
        eve.js("""localStorage.setItem('fathom.ui.recent.sunday-demo', '["x"]'); localStorage.setItem('fathom.ui.recent.campus-demo', '["y"]');
                  caches.open('fathom-pages-test').then(function (c) { return Promise.all([c.put(location.origin + '/p/sunday-demo', new Response('s')),
                  c.put(location.origin + '/p/campus-demo', new Response('c'))]); }).then(function () { window.__seeded = true; }); 1""")
        eve.wait_for("window.__seeded === true")
        self.menu(eve, "sunday-demo")
        self.assertTrue(eve.js("document.querySelector('.hm-gal-menu button[data-action=members]').disabled"), "editors cannot")
        self.assertIn("Only admins", eve.js("document.querySelector('.hm-gal-why[data-why=members]').textContent"))
        eve.press("Escape")

        pg = self.signed_in("ada", "d")
        self.home(pg)
        self.menu(pg, "sunday-demo")
        self.assertFalse(pg.js("document.querySelector('.hm-gal-menu button[data-action=duplicate]').disabled"), "Duplicate stays in the menu")
        pg.click(".hm-gal-menu button[data-action=members]")
        pg.wait_for("!!document.querySelector('.app-dialog .hm-members')")
        body = pg.js("document.querySelector('.app-dialog .body').textContent")
        for part in ("Admins, always: ada", "mia \u2014 can view", "share link", "cannot be recalled"):
            self.assertIn(part, body)
        self.assertFalse(pg.js("!!document.querySelector('.app-dialog footer button.primary')"), "no apply button while links are active")
        pg.shot("gallery-members-blocked-d")
        # Revoke links… runs Make signed-in only, then the dialog comes back without the blocker
        pg.js("[].filter.call(document.querySelectorAll('.app-dialog footer button'), function (b) { return b.textContent === 'Revoke links\u2026'; })[0].click(); 1")
        pg.wait_for("!!document.querySelector('.app-dialog .hm-gal-revoke')")
        self.dialog_ok(pg)
        pg.wait_for("!!document.querySelector('.app-dialog .hm-members input')", 10)
        self.assertFalse(pg.js("!!document.querySelector('.app-dialog [data-blocker]')"))
        pg.js("document.querySelector('.app-dialog .hm-members input').value = 'wrong'; 1")
        pg.click(".app-dialog footer button.primary")
        pg.wait_for("/exactly/.test(document.querySelector('.app-dialog .hm-gal-err').textContent)")
        self.assertFalse(api(self.base, "GET", "/api/v2/projects/sunday-demo/members-only", auth=auth)["members_only"], "a wrong name changes nothing")
        pg.js("document.querySelector('.app-dialog .hm-members input').value = 'sunday-demo'; 1")
        pg.shot("gallery-members-confirm-d")
        self.dialog_ok(pg)
        pg.wait_for("(document.querySelector('.hm-gal-card[data-project=sunday-demo] .hm-gal-badge') || {}).textContent === 'Members only'")
        self.assertTrue(api(self.base, "GET", "/api/v2/projects/sunday-demo/members-only", auth=auth)["members_only"])
        self.menu(pg, "sunday-demo")
        self.assertEqual(pg.js("document.querySelector('.hm-gal-menu button[data-action=members]').textContent"), "Members only: on\u2026")
        pg.click(".hm-gal-menu button[data-action=access]")
        pg.wait_for("!!document.querySelector('.app-dialog [data-line=members_only]')")
        self.assertIn("not found", pg.js("document.querySelector('.app-dialog [data-line=members_only]').textContent"))
        pg.press("Escape")

        # eve (no role on it) loses the card, its storage key and cached page on the next list; campus-demo stays
        eve.reload()
        eve.wait_for("!!document.querySelector('#app-main .hm-title')")
        self.assertFalse(eve.js("!!document.querySelector('.hm-gal-card[data-project=sunday-demo]')"))
        self.assertEqual([p["name"] for p in api(self.base, "GET", "/api/v2/projects", auth=("eve", "eve-password-1"))["projects"]], ["campus-demo"])
        eve.wait_for("localStorage.getItem('fathom.ui.recent.sunday-demo') === null")
        self.assertEqual(eve.js("localStorage.getItem('fathom.ui.recent.campus-demo')"), '["y"]')
        eve.js("caches.open('fathom-pages-test').then(function (c) { return c.keys(); }).then(function (k) { window.__left = k.map(function (r) { return new URL(r.url).pathname; }); }); 1")
        eve.wait_for("!!window.__left")
        self.assertEqual(eve.js("window.__left"), ["/p/campus-demo"])
        # sign-out drops the rest
        eve.click("#app-user")
        eve.wait_for("!!document.querySelector('.app-menu')")
        eve.js("[].filter.call(document.querySelectorAll('.app-menu button'), function (b) { return b.textContent === 'Log out'; })[0].click(); 1")
        eve.wait_for("/\\/login/.test(location.pathname)", 10)
        self.assertIsNone(eve.js("localStorage.getItem('fathom.ui.recent.campus-demo')"))
        eve.js("caches.open('fathom-pages-test').then(function (c) { return c.keys(); }).then(function (k) { window.__after = k.length; }); 1")
        eve.wait_for("window.__after !== undefined")
        self.assertEqual(eve.js("window.__after"), 0)
        self.assertEqual(pg.js("window.__fathomErrors || []"), [])
