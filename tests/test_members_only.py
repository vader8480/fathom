"""Members only (SPEC FR-ACC-01..06, §3.29b, §5.18): an opt-in, admin-managed per-project restriction. Default
unchanged; only admins and explicit per-project roles get in; links must be revoked first and cannot be created or
brought back while it is on; listings, codes, shares, viewer pages, builds, exports, schedules (inventory),
search, the library and caches all follow it; reused names never inherit grants."""

from __future__ import annotations

import contextlib
import json
import threading
import time
import unittest

try:
    from _helpers import basic, call, fr, get_app, install_sunday, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, fr, get_app, install_sunday, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
ADMIN = ("ada", "ada-password-1")
EDITOR = ("eve", "eve-password-1")      # server-wide editor, no role on a: not a member
MEMBER = ("val", "val-password-1")      # server-wide viewer, editor on a: a member
WATCHER = ("wes", "wes-password-1")     # server-wide editor, viewer on a: a member who only views


def _h(user=None):
    h = dict(JSON_H)
    if user:
        h.update(basic(*user))
    return h


class MembersOnly(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self.users = requires("users")
        self.access = requires("access")

    @contextlib.contextmanager
    def _server(self, **env):
        with temp_data_dir(**env) as data:
            install_sunday(data, "a")
            install_sunday(data, "b")
            U = self.users
            U.add_user(*ADMIN, role="admin")
            U.add_user(*EDITOR, role="editor")
            U.add_user(*MEMBER, role="viewer", projects={"a": "editor"})
            U.add_user(*WATCHER, role="editor", projects={"a": "viewer"})
            yield data

    def _set(self, enabled, user=ADMIN, confirm="a"):
        return call(self.app, "PUT", "/api/v2/projects/a/members-only", {"enabled": enabled, "confirm": confirm}, _h(user))

    def _names(self, user):
        st, _, b = call(self.app, "GET", "/api/v2/projects", headers=basic(*user))
        self.assertEqual(st, 200)
        return {p["name"]: p for p in jbody(b)["projects"]}

    def _code(self, project):
        st, _, b = call(self.app, "GET", f"/api/v2/projects/{project}", headers=basic(*ADMIN))
        body = jbody(b)
        st, _, b = call(self.app, "PUT", f"/api/v2/projects/{project}", {"doc": body["doc"], "base_revision": body["revision"]}, _h(ADMIN))
        self.assertEqual(st, 200, b[:200])
        st, _, b = call(self.app, "GET", f"/api/v2/projects/{project}", headers=basic(*ADMIN))
        return next(d["short_code"] for d in jbody(b)["doc"]["devices"] if d.get("short_code"))

    def test_default_unchanged_and_requirements(self):
        with self._server() as data:
            self.assertEqual(self._names(EDITOR)["a"]["members_only"], False, fr("FR-ACC-01", "3.29b", "off by default"))
            self.assertEqual(self._names(EDITOR)["a"]["role"], "editor", "default roles unchanged")
            self.assertFalse((data / "projects" / "a" / "access.json").exists(), "no file until an admin turns it on")
            st, _, b = self._set(True, user=MEMBER)
            self.assertEqual(st, 403, fr("FR-ACC-01", "5.18", "only admins manage it (a project editor cannot)"))
            st, _, b = self._set(True, confirm="b")
            self.assertEqual((st, jbody(b)["code"]), (400, "confirm"), "confirmation is the project name")
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/members-only", {"enabled": "yes", "confirm": "a"}, _h(ADMIN))
            self.assertEqual(st, 400)
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "Lobby"}, _h(ADMIN))
            self.assertEqual(st, 201)
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "Old", "expires": "2001-01-01T00:00:00Z"}, _h(ADMIN))
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/members-only", headers=basic(*ADMIN))
            state = jbody(b)
            self.assertEqual(([x["code"] for x in state["blockers"]], len(state["active_links"])), (["active_links"], 1), "expired links do not block")
            self.assertEqual([(m["username"], m["role"]) for m in state["members"]], [("val", "editor"), ("wes", "viewer")])
            self.assertIn("cannot be recalled", state["offline_note"])
            st, _, b = self._set(True)
            self.assertEqual((st, jbody(b)["code"]), (409, "active_links"), fr("FR-ACC-03", "5.18", "links must be revoked first"))
            self.assertEqual(len(jbody(b)["details"]["active_links"]), 1)
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private", {}, _h(ADMIN))
            self.assertEqual(st, 200)
            st, _, b = self._set(True)
            self.assertEqual((st, jbody(b)["members_only"]), (200, True), b[:300])
            self.assertEqual(json.loads((data / "projects" / "a" / "access.json").read_text())["by"], "ada")

    def test_sign_in_required(self):
        with temp_data_dir() as data:
            install_sunday(data, "a")
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/members-only", {"enabled": True, "confirm": "a"}, JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (409, "auth_off"), fr("FR-ACC-01", "5.18", "needs sign-in"))

    def test_enforced_everywhere(self):
        with self._server() as data:
            code = self._code("a")
            rev = jbody(call(self.app, "GET", "/api/v2/projects/a", headers=basic(*ADMIN))[2])["revision"]
            st, _, b = self._set(True)
            self.assertEqual(st, 200, b[:300])
            # listings
            self.assertNotIn("a", self._names(EDITOR), fr("FR-ACC-02", "5.18", "non-members do not see it listed"))
            self.assertIn("b", self._names(EDITOR))
            st, _, b = call(self.app, "GET", "/api/projects", headers=basic(*EDITOR))
            self.assertNotIn("a", [p["name"] for p in jbody(b)["projects"]], "v1 list too")
            rows = self._names(MEMBER)
            self.assertEqual((rows["a"]["role"], rows["a"]["members_only"]), ("editor", True), "members keep their explicit role")
            self.assertEqual(self._names(WATCHER)["a"]["role"], "viewer", "a viewer grant lowers a server-wide editor")
            self.assertEqual(self._names(ADMIN)["a"]["role"], "admin", fr("FR-ACC-02", "5.18", "admins always keep access"))
            # every project route answers 404 to a non-member
            for path in ("/api/v2/projects/a", "/api/v2/projects/a/schedules/inventory", "/api/v2/projects/a/schedules/patch",
                         "/api/v2/projects/a/search?q=mic", "/api/v2/projects/a/doc.json", "/api/v2/projects/a/history",
                         "/api/projects/a", "/p/a", "/p/a/rooms", "/builds/a/x/index.html", "/api/v2/projects/a/access"):
                st, _, b = call(self.app, "GET", path, headers=basic(*EDITOR))
                self.assertEqual(st, 404, fr("FR-ACC-02", "5.18", f"{path} hidden from non-members") + " " + b[:120].decode("utf-8", "replace"))
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/changes", {"base_revision": rev, "ops": []}, _h(EDITOR))
            self.assertEqual(st, 404, "writes too")
            st, h, b = call(self.app, "GET", "/api/v2/projects/a", headers=basic(*MEMBER))
            self.assertEqual(st, 200)
            self.assertEqual((h.get("cache-control"), h.get("x-fathom-restricted")), ("private, no-store", "1"),
                             fr("FR-ACC-05", "5.18", "never cached by browsers or the service worker"))
            st, h, b = call(self.app, "GET", "/api/v2/projects/b", headers=basic(*MEMBER))
            self.assertNotEqual(h.get("x-fathom-restricted"), "1")
            st, _, b = call(self.app, "GET", "/api/v2/inventory", headers=basic(*EDITOR))
            self.assertEqual(st, 200)
            self.assertNotIn('"a"', b.decode("utf-8"), fr("FR-ACC-02", "5.18", "cross-project inventory leaves hidden projects out"))
            st, _, b = call(self.app, "GET", "/api/v2/inventory", headers=basic(*MEMBER))
            self.assertIn("a", [p.get("project") or p.get("name") for p in jbody(b)["projects"]])
            # codes, library, folders
            st, _, b = call(self.app, "GET", "/api/v2/codes/" + code, headers=basic(*EDITOR))
            self.assertEqual(st, 404, fr("FR-ACC-02", "5.18", "device codes do not resolve for non-members"))
            st, _, b = call(self.app, "GET", "/api/v2/codes/" + code, headers=basic(*MEMBER))
            self.assertEqual((st, jbody(b)["project"]), (200, "a"))
            st, h, b = call(self.app, "GET", "/c/" + code, headers=basic(*EDITOR))
            self.assertNotEqual(st, 302, "/c/ does not redirect a non-member")
            st, _, b = call(self.app, "GET", "/api/v2/library?project=a", headers=basic(*EDITOR))
            self.assertEqual(st, 404)
            st, _, b = call(self.app, "POST", "/api/v2/folders", {"name": "F"}, _h(ADMIN))
            fid = jbody(b)["folder"]["id"]
            call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": fid}, _h(ADMIN))
            st, _, b = call(self.app, "GET", "/api/v2/folders", headers=basic(*EDITOR))
            self.assertEqual(jbody(b)["folders"][0]["count"], 0, "folder counts leave hidden projects out")
            st, _, b = call(self.app, "DELETE", "/api/v2/folders/" + fid, headers=_h(EDITOR))
            self.assertEqual(st, 403, "a non-member cannot unfile a hidden project")
            # access summary
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/access", headers=basic(*ADMIN))
            a = jbody(b)
            self.assertEqual((a["members_only"], a["editor"]["names"], a["viewer"]["names"], a["no_access"]), (True, ["val"], ["wes"], 1))
            # turning it off restores the default; the project itself never changed
            st, _, b = self._set(False)
            self.assertEqual((st, jbody(b)["members_only"]), (200, False))
            self.assertEqual(self._names(EDITOR)["a"]["role"], "editor", fr("FR-ACC-01", "5.18", "off again: back to the default"))
            self.assertEqual(jbody(call(self.app, "GET", "/api/v2/projects/a", headers=basic(*ADMIN))[2])["revision"], rev, "no revision")

    def test_links_blocked_while_restricted(self):
        with self._server() as data:
            call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "Lobby"}, _h(ADMIN))
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private", {}, _h(ADMIN))
            token = jbody(b)["revoked"][0]["token"]
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "Old", "expires": "2001-01-01T00:00:00Z"}, _h(ADMIN))
            old = jbody(b)["share"]["token"]
            self.assertEqual(self._set(True)[0], 200)
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "New"}, _h(MEMBER))
            self.assertEqual((st, jbody(b)["code"]), (409, "members_only"), fr("FR-ACC-04", "5.18", "no new links while members only"))
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "New"}, _h(ADMIN))
            self.assertEqual(st, 409, "not even for admins")
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private/undo", {}, _h(ADMIN))
            self.assertEqual((st, jbody(b)["code"]), (409, "members_only"), fr("FR-ACC-04", "5.18", "revoked links cannot come back"))
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/rooms/main/save-starter", {"label": "X"}, _h(MEMBER))
            self.assertEqual(st, 409, "a room cannot be published as a server-wide starter")
            for t in (token, old):
                st, _, b = call(self.app, "GET", "/s/" + t + "/")
                self.assertEqual(st, 404)
            self.assertEqual(self._set(False)[0], 200)
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private/undo", {}, _h(ADMIN))
            self.assertEqual(st, 200, "after turning it off, Undo works again")

    def test_link_and_enable_share_the_project_lock(self):
        P = requires("project")
        with self._server() as data:
            pdir = data / "projects" / "a"
            out = {}

            def create():
                out["st"] = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "Race"}, _h(ADMIN))[0]

            with P.project_lock(pdir):
                t = threading.Thread(target=create)
                t.start()
                time.sleep(0.4)
                self.assertTrue(t.is_alive(), "share creation waits for the project lock")
                self.access.set_members_only("a", True, by="ada")
            t.join(10)
            self.assertEqual(out.get("st"), 409, fr("FR-ACC-04", "5.18", "the link check runs under the same lock as enabling"))
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/shares", headers=basic(*ADMIN))
            self.assertEqual(jbody(b)["shares"], [])

    def test_public_viewer_excludes_restricted(self):
        with self._server(FATHOM_PUBLIC_VIEW="1") as data:
            self.assertEqual(self._set(True)[0], 200)
            st, _, b = call(self.app, "GET", "/p/b")
            self.assertEqual(st, 200, "the public viewer is unchanged for other projects")
            st, _, b = call(self.app, "GET", "/p/a", headers={"Accept": "application/json"})
            self.assertEqual(st, 401, fr("FR-ACC-02", "5.18", "anonymous visitors cannot open a members-only project"))
            st, _, b = call(self.app, "GET", "/p/a/rooms", headers={"Accept": "application/json"})
            self.assertEqual(st, 401)

    def test_trash_restore_and_name_reuse(self):
        P = requires("project")
        with self._server() as data:
            self.assertEqual(self._set(True)[0], 200)
            P.trash_project("a")
            P.restore_project("a")
            self.assertTrue(self.access.members_only("a"), fr("FR-ACC-06", "3.29b", "trash and restore keep Members only"))
            self.assertNotIn("a", self._names(EDITOR))
            self.assertEqual(self._names(MEMBER)["a"]["role"], "editor", "and the grants")
            st, _, b = call(self.app, "DELETE", "/api/v2/projects/a?confirm=a&purge=1", headers=_h(ADMIN))
            self.assertEqual(st, 200)
            self.users.add_user("zed", "zed-password-1", role="viewer", projects={"a": "editor"})
            inv = self.users.create_invite(role="viewer", projects={"a": "editor"})
            st, _, b = call(self.app, "POST", "/api/v2/projects", {"name": "a", "template": "blank"}, _h(ADMIN))
            self.assertEqual(st, 201, b[:200])
            self.assertFalse(self.access.members_only("a"), "a new project under a reused name starts open")
            self.assertEqual(self.users.get_user("val")["projects"], {}, fr("FR-ACC-06", "3.29b", "reused names drop stale grants"))
            self.assertEqual(self.users.get_user("zed")["projects"], {})
            self.assertEqual(self.users.get_invite(inv["token"]).get("projects") or {}, {}, "open invites too")

    def test_malformed_file_fails_closed(self):
        with self._server() as data:
            (data / "projects" / "a" / "access.json").write_text("{not json")
            self.assertNotIn("a", self._names(EDITOR), "an unreadable access.json keeps the project restricted")


if __name__ == "__main__":
    unittest.main()
