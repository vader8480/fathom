"""Gallery folders, Move to, the access summary, Make signed-in only and Undo / trash (SPEC FR-GAL-01..06, §3.29a, §5.17): folder
storage and membership, trash/restore/purge interplay, role checks on every route, the access summary built from
the existing roles, and Make signed-in only revoking share links (kept for Undo) only where it can mean anything."""

from __future__ import annotations

import contextlib
import json
import unittest

try:
    from _helpers import basic, call, fr, get_app, install_sunday, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, fr, get_app, install_sunday, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
ADMIN = ("ada", "ada-password-1")
EDITOR = ("eve", "eve-password-1")
VIEWER = ("val", "val-password-1")


def _h(user=None):
    h = dict(JSON_H)
    if user:
        h.update(basic(*user))
    return h


class GalleryModule(unittest.TestCase):
    def setUp(self):
        self.g = requires("gallery")
        self.project = requires("project")

    def test_create_rename_clash_delete(self):
        G = self.g
        with temp_data_dir() as data:
            install_sunday(data, "a")
            install_sunday(data, "b")
            f = G.create_folder("  Main   campus ", by="ada")
            self.assertRegex(f["id"], r"^f-[0-9a-f]{8}$")
            self.assertEqual(f["name"], "Main campus", "whitespace collapsed")
            self.assertTrue((data / "gallery.json").is_file(), fr("FR-GAL-01", "3.29a", "folders in <data>/gallery.json"))
            with self.assertRaises(G.GalleryError) as cm:
                G.create_folder("main CAMPUS")
            self.assertEqual(cm.exception.code, "exists", "names are unique case-insensitively")
            with self.assertRaises(G.GalleryError):
                G.create_folder("   ")
            with self.assertRaises(G.GalleryError):
                G.create_folder("x" * 61)
            other = G.create_folder("Youth")
            with self.assertRaises(G.GalleryError):
                G.rename_folder(other["id"], "Main Campus")
            self.assertEqual(G.rename_folder(other["id"], "Youth wing")["name"], "Youth wing")
            G.set_folder("a", f["id"])
            G.set_folder("b", f["id"])
            self.assertTrue((data / "projects" / "a" / "folder.json").is_file(), "membership lives with the project")
            rows = {r["name"]: r["count"] for r in G.list_folders(["a", "b"])}
            self.assertEqual(rows, {"Main campus": 2, "Youth wing": 0})
            moved = G.delete_folder(f["id"], ["a", "b"])
            self.assertEqual(moved, ["a", "b"], fr("FR-GAL-01", "3.29a", "deleting a folder returns its projects to No folder"))
            self.assertTrue((data / "projects" / "a").is_dir() and (data / "projects" / "b").is_dir(), "projects are never deleted with a folder")
            self.assertEqual(G.folder_map(["a", "b"]), {"a": "", "b": ""})
            with self.assertRaises(G.GalleryError) as cm:
                G.set_folder("a", f["id"])
            self.assertEqual(cm.exception.code, "not_found")

    def test_trash_restore_keeps_folder_purge_forgets_it(self):
        G, P = self.g, self.project
        with temp_data_dir() as data:
            install_sunday(data, "a")
            f = G.create_folder("Archive")
            G.set_folder("a", f["id"])
            P.trash_project("a")
            self.assertEqual(G.folder_map([]), {})
            P.restore_project("a")
            self.assertEqual(G.folder_of("a"), f["id"], fr("FR-GAL-02", "3.29a", "Restore puts the project back in its folder"))
            P.trash_project("a")
            P.purge_project("a")
            install_sunday(data, "a")
            self.assertEqual(G.folder_of("a"), "", "a new project reusing a purged name starts in No folder")

    def test_recreate_deleted_folder_under_its_id(self):
        G = self.g
        with temp_data_dir() as data:
            install_sunday(data, "a")
            f = G.create_folder("Archive")
            G.set_folder("a", f["id"])
            G.delete_folder(f["id"], ["a"])
            again = G.create_folder("Archive", fid=f["id"])
            self.assertEqual(again["id"], f["id"], fr("FR-GAL-06", "3.29a", "Undo of Delete folder brings the folder back under its id"))
            with self.assertRaises(G.GalleryError) as cm:
                G.create_folder("Other", fid=f["id"])
            self.assertEqual(cm.exception.code, "exists")
            for bad in ("x", "f-XYZ", 5, "f-0000000g"):
                with self.assertRaises(G.GalleryError) as cm:
                    G.create_folder("Bad " + str(bad), fid=bad)
                self.assertEqual(cm.exception.code, "bad_request")

    def test_unknown_folder_reads_as_no_folder(self):
        G = self.g
        with temp_data_dir() as data:
            install_sunday(data, "a")
            (data / "projects" / "a" / "folder.json").write_text(json.dumps({"folder": "f-deadbeef"}))
            self.assertEqual(G.folder_of("a"), "")
            (data / "gallery.json").write_text("not json")
            self.assertEqual(G.list_folders(["a"]), [], "a broken gallery.json reads as no folders")


class GalleryApi(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self.users = requires("users")

    @contextlib.contextmanager
    def _server(self, **env):
        with temp_data_dir(**env) as data:
            install_sunday(data, "a")
            install_sunday(data, "b")
            U = self.users
            U.add_user(*ADMIN, role="admin")
            U.add_user(*EDITOR, role="editor", projects={"b": "viewer"})
            U.add_user(*VIEWER, role="viewer", projects={"a": "editor"})
            yield data

    def _folder(self, name, user=ADMIN):
        st, _, b = call(self.app, "POST", "/api/v2/folders", {"name": name}, _h(user))
        self.assertEqual(st, 201, b[:300])
        return jbody(b)["folder"]["id"]

    def test_folders_and_move_roles(self):
        with self._server() as data:
            st, _, b = call(self.app, "POST", "/api/v2/folders", {"name": "Main"}, _h(VIEWER))
            self.assertEqual(st, 403, fr("FR-GAL-01", "5.17", "creating folders needs the server-wide editor role"))
            fid = self._folder("Main", EDITOR)
            st, _, b = call(self.app, "POST", "/api/v2/folders", {"name": "main"}, _h(EDITOR))
            self.assertEqual((st, jbody(b)["code"]), (409, "exists"))
            st, _, b = call(self.app, "GET", "/api/v2/folders", headers=basic(*VIEWER))
            self.assertEqual((st, [f["name"] for f in jbody(b)["folders"]]), (200, ["Main"]), "viewers see the folders")
            # Move to follows the per-project role
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": fid}, _h(VIEWER))
            self.assertEqual(st, 200, fr("FR-GAL-02", "5.17", "a viewer with an editor override may move that project") + " " + b[:200].decode())
            st, _, b = call(self.app, "PUT", "/api/v2/projects/b/folder", {"folder": fid}, _h(VIEWER))
            self.assertEqual(st, 403, "but not a project they only view")
            st, _, b = call(self.app, "PUT", "/api/v2/projects/b/folder", {"folder": fid}, _h(EDITOR))
            self.assertEqual(st, 403, "an editor with a viewer override on b cannot move b")
            st, _, b = call(self.app, "PUT", "/api/v2/projects/b/folder", {"folder": fid}, _h(ADMIN))
            self.assertEqual(st, 200, "admins can always move")
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": "f-00000000"}, _h(ADMIN))
            self.assertEqual((st, jbody(b)["code"]), (404, "not_found"))
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": 7}, _h(ADMIN))
            self.assertEqual(st, 400)
            # the list carries the folder; share counts only for editors
            st, _, b = call(self.app, "GET", "/api/v2/projects", headers=basic(*VIEWER))
            rows = {p["name"]: p for p in jbody(b)["projects"]}
            self.assertEqual((rows["a"]["folder"], rows["b"]["folder"]), (fid, fid), fr("FR-GAL-02", "5.17", "folder in the project list"))
            self.assertIn("share_links", rows["a"])
            self.assertNotIn("share_links", rows["b"], "viewers do not get share counts")
            # moving is not a model edit: no revision, and it works on a locked project
            st, _, b = call(self.app, "GET", "/api/v2/projects/a", headers=basic(*ADMIN))
            rev = jbody(b)["revision"]
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/changes",
                            {"base_revision": rev, "ops": [{"op": "root", "key": "settings", "value": {"locked": True}}]}, _h(ADMIN))
            self.assertEqual(st, 200, b[:200])
            rev = jbody(b)["revision"]
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": ""}, _h(VIEWER))
            self.assertEqual(st, 200, "Move to works while editing is locked")
            st, _, b = call(self.app, "GET", "/api/v2/projects/a", headers=basic(*ADMIN))
            self.assertEqual(jbody(b)["revision"], rev, "no revision for a move")
            self.assertNotIn("folder", json.dumps(jbody(b)["doc"].get("settings") or {}))
            # rename / delete
            st, _, b = call(self.app, "PATCH", "/api/v2/folders/" + fid, {"name": "Main campus"}, _h(EDITOR))
            self.assertEqual((st, jbody(b)["folder"]["name"]), (200, "Main campus"))
            st, _, b = call(self.app, "PATCH", "/api/v2/folders/" + fid, {"name": "x"}, _h(VIEWER))
            self.assertEqual(st, 403)
            st, _, b = call(self.app, "DELETE", "/api/v2/folders/" + fid, headers=_h(EDITOR))
            self.assertEqual(st, 403, fr("FR-GAL-01", "5.17", "deleting a folder needs editor on each project inside"))
            self.assertIn("b", jbody(b)["error"])
            st, _, b = call(self.app, "DELETE", "/api/v2/folders/" + fid, headers=_h(ADMIN))
            self.assertEqual((st, jbody(b)["unfiled"]), (200, ["b"]))
            self.assertTrue((data / "projects" / "b").is_dir(), "the project stays")
            st, _, b = call(self.app, "DELETE", "/api/v2/folders/" + fid, headers=_h(ADMIN))
            self.assertEqual(st, 404)

    def test_undo_support_and_trash_roles(self):
        with self._server() as data:
            fid = self._folder("Gone")
            call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": fid}, _h(ADMIN))
            st, _, b = call(self.app, "DELETE", "/api/v2/folders/" + fid, headers=_h(ADMIN))
            self.assertEqual(st, 200)
            st, _, b = call(self.app, "POST", "/api/v2/folders", {"name": "Gone", "id": fid}, _h(EDITOR))
            self.assertEqual((st, jbody(b)["folder"]["id"]), (201, fid), fr("FR-GAL-06", "5.17", "POST /folders {id} recreates a deleted folder"))
            st, _, b = call(self.app, "POST", "/api/v2/folders", {"name": "Twin", "id": fid}, _h(EDITOR))
            self.assertEqual((st, jbody(b)["code"]), (409, "exists"))
            st, _, b = call(self.app, "POST", "/api/v2/folders", {"name": "Bad", "id": "nope"}, _h(EDITOR))
            self.assertEqual(st, 400)
            call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": fid}, _h(ADMIN))
            # trash stays admin-only, as before
            st, _, b = call(self.app, "DELETE", "/api/v2/projects/a?confirm=a", headers=_h(EDITOR))
            self.assertEqual(st, 403, fr("FR-GAL-06", "5.17", "only admins move projects to the trash"))
            st, _, b = call(self.app, "DELETE", "/api/v2/projects/a?confirm=a", headers=_h(ADMIN))
            self.assertEqual((st, jbody(b)["trash"]), (200, "a"), fr("FR-GAL-06", "5.17", "the trash entry is returned so Undo can restore it"))
            st, _, b = call(self.app, "GET", "/api/v2/trash", headers=basic(*EDITOR))
            self.assertEqual(st, 403, "editors do not see the trash")
            st, _, b = call(self.app, "POST", "/api/v2/trash/a/restore", {}, _h(EDITOR))
            self.assertEqual(st, 403, "nor restore from it")
            st, _, b = call(self.app, "POST", "/api/v2/trash/a/restore", {}, _h(ADMIN))
            self.assertEqual(st, 200)
            st, _, b = call(self.app, "GET", "/api/v2/projects", headers=basic(*ADMIN))
            self.assertEqual({p["name"]: p["folder"] for p in jbody(b)["projects"]}["a"], fid, fr("FR-GAL-06", "5.17", "restored into its folder"))
            # a second trash of the same name while one is in the trash gets its own entry
            call(self.app, "DELETE", "/api/v2/projects/a?confirm=a", headers=_h(ADMIN))
            install_sunday(data, "a")
            st, _, b = call(self.app, "DELETE", "/api/v2/projects/a?confirm=a", headers=_h(ADMIN))
            self.assertNotEqual(jbody(b)["trash"], "a")
            st, _, b = call(self.app, "DELETE", "/api/v2/projects/b?confirm=b&purge=1", headers=_h(ADMIN))
            self.assertEqual((st, "trash" in jbody(b)), (200, False), "purge has no trash entry")

    def test_access_summary(self):
        with self._server(FATHOM_AUTH="ops:ops-password-1"):
            self.users.add_user("dis", "dis-password-1", role="editor")
            self.users.set_disabled("dis", True)
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/access", headers=basic(*VIEWER))
            self.assertEqual(st, 200, "a viewer with an editor override may read the access of that project")
            a = jbody(b)
            self.assertEqual((a["admin"]["count"], a["editor"]["count"], a["viewer"]["count"]), (2, 2, 0),
                             fr("FR-GAL-03", "5.17", "ada + env admin ops; eve and val edit a"))
            self.assertNotIn("names", a["admin"], "names only for admins")
            self.assertEqual((a["disabled"], a["overrides"]), (1, 1))
            self.assertEqual((a["auth_enabled"], a["public_view"], a["private"]), (True, False, True))
            self.assertTrue(a["make_private"]["supported"])
            st, _, b = call(self.app, "GET", "/api/v2/projects/b/access", headers=basic(*ADMIN))
            a = jbody(b)
            self.assertEqual(a["admin"]["names"], ["ada", "ops"])
            self.assertEqual((a["editor"]["names"], a["viewer"]["names"]), ([], ["eve", "val"]))
            st, _, b = call(self.app, "GET", "/api/v2/projects/b/access", headers=basic(*VIEWER))
            self.assertEqual(st, 403)

    def test_make_private_revokes_links_and_undo(self):
        with self._server() as data:
            tokens = []
            for scope in ("all", "sop"):
                st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": scope, "scope": scope}, _h(ADMIN))
                tokens.append(jbody(b)["share"]["token"])
            st, _, b = call(self.app, "GET", "/s/%s/" % tokens[0])
            self.assertEqual(st, 200, "control: the link works")
            users_before = (data / "users.json").read_text()
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/access", headers=basic(*ADMIN))
            self.assertEqual((jbody(b)["private"], jbody(b)["active_links"]), (False, 2))
            st, _, b = call(self.app, "POST", "/api/v2/projects/b/make-private", {}, _h(EDITOR))
            self.assertEqual(st, 403, "Make signed-in only needs editor on the project")
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private", {}, _h(VIEWER))
            self.assertEqual(st, 200, b[:300])
            r = jbody(b)
            self.assertEqual(sorted(x["token"] for x in r["revoked"]), sorted(tokens), fr("FR-GAL-04", "5.17", "every share link revoked"))
            self.assertTrue(r["access"]["private"])
            self.assertEqual(r["access"]["revoked"]["count"], 2, "kept for Undo")
            for t in tokens:
                st, _, _ = call(self.app, "GET", "/s/%s/" % t)
                self.assertEqual(st, 404, "revoked links stop working")
            self.assertEqual((data / "users.json").read_text(), users_before, "users and roles are never touched")
            st, _, b = call(self.app, "GET", "/api/v2/projects/a", headers=basic(*ADMIN))
            self.assertEqual(st, 200, fr("FR-GAL-04", "5.17", "admins keep full access"))
            st, _, b = call(self.app, "GET", "/api/v2/projects/a", headers=basic(*EDITOR))
            self.assertEqual(st, 200, "signed-in roles are unchanged")
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private", {}, _h(ADMIN))
            self.assertEqual((st, jbody(b)["revoked"]), (200, []), "idempotent")
            self.assertEqual(jbody(b)["access"]["revoked"]["count"], 2, "a second run keeps the earlier batch")
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private/undo", {}, _h(VIEWER))
            self.assertEqual(st, 200, b[:300])
            self.assertEqual(sorted(jbody(b)["restored"]), sorted(tokens), fr("FR-GAL-04", "5.17", "Undo brings the links back"))
            st, _, b = call(self.app, "GET", "/s/%s/" % tokens[1])
            self.assertNotEqual(st, 404, "the restored link works again")
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private/undo", {}, _h(ADMIN))
            self.assertEqual((st, jbody(b)["code"]), (409, "nothing_to_undo"))

    def test_make_private_unsupported(self):
        with self._server(FATHOM_PUBLIC_VIEW="1"):
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private", {}, _h(ADMIN))
            self.assertEqual((st, jbody(b)["code"]), (409, "public_view"), fr("FR-GAL-04", "5.17", "no private projects with the public viewer on"))
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/access", headers=basic(*ADMIN))
            self.assertEqual((jbody(b)["private"], jbody(b)["make_private"]["code"]), (False, "public_view"))
        with temp_data_dir() as data:
            install_sunday(data, "a")
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private", {}, JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (409, "auth_off"), "sign-in off: everyone is admin")
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/access")
            a = jbody(b)
            self.assertEqual((a["auth_enabled"], a["private"], a["make_private"]["supported"]), (False, False, False))


if __name__ == "__main__":
    unittest.main()


class DuplicateFromGallery(GalleryApi):
    """FR-GAL-07: Duplicate files the copy next to the source and never carries access with it: no share links
    (active or revoked), no history, no per-project overrides (stale ones for a reused name are dropped); a
    members-only source gives a members-only copy (flag only), which only an admin may make."""

    def _dup(self, src, name, user=ADMIN):
        return call(self.app, "POST", "/api/v2/projects/%s/duplicate" % src, {"name": name}, _h(user))

    def test_folder_links_history_and_reused_name(self):
        with self._server() as data:
            fid = self._folder("Youth")
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/folder", {"folder": fid}, _h(ADMIN))
            self.assertEqual(st, 200, b[:300])
            for scope in ("all", "sop"):
                st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": scope, "scope": scope}, _h(ADMIN))
                self.assertIn(st, (200, 201), b[:200])
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "kept", "scope": "all"}, _h(ADMIN))
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/make-private", {}, _h(ADMIN))
            self.assertEqual(st, 200, b[:300])
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "new", "scope": "all"}, _h(ADMIN))
            self.assertIn(st, (200, 201))
            # a stale override for the name the copy will take (an earlier, purged project "c")
            self.users.set_projects(EDITOR[0], {"b": "viewer", "c": "editor"})
            self.users.set_projects(VIEWER[0], {"a": "editor", "c": "editor"})
            st, _, b = self._dup("a", "c", VIEWER)
            self.assertEqual(st, 403, "the server-wide viewer may not create projects")
            st, _, b = self._dup("a", "c", ADMIN)
            self.assertEqual(st, 201, b[:300])
            self.assertEqual(jbody(b)["folder"], fid, fr("FR-GAL-07", "3.29a", "the copy lands in the source's folder"))
            c = data / "projects" / "c"
            for f in ("shares.json", "shares-revoked.json", "history", "access.json"):
                self.assertFalse((c / f).exists(), "%s is not copied" % f)
            users = {u["username"]: u for u in json.loads((data / "users.json").read_text())["users"]}
            self.assertNotIn("c", users[EDITOR[0]].get("projects") or {}, "a stale grant for the reused name is dropped")
            self.assertNotIn("c", users[VIEWER[0]].get("projects") or {})
            self.assertEqual(users[VIEWER[0]]["projects"], {"a": "editor"}, "the source's overrides stay on the source")
            st, _, b = call(self.app, "GET", "/api/v2/projects/c/access", headers=basic(*ADMIN))
            a = jbody(b)
            self.assertEqual((a["active_links"], a["revoked"]["count"], a["overrides"]), (0, 0, 0))
            self.assertTrue(a["private"], "no links: signed-in only")
            st, _, b = call(self.app, "POST", "/api/v2/projects/c/make-private/undo", {}, _h(ADMIN))
            self.assertEqual((st, jbody(b)["code"]), (409, "nothing_to_undo"), "Undo on the copy cannot bring back the source's links")
            st, _, b = call(self.app, "GET", "/api/v2/projects/c", headers=basic(*VIEWER))
            self.assertEqual((st, jbody(b)["role"]), (200, "viewer"), "the viewer's old editor grant on 'c' is gone")
            st, _, b = call(self.app, "GET", "/api/v2/projects/c", headers=basic(*EDITOR))
            self.assertEqual(jbody(b)["role"], "editor", "server-wide role only")
            st, _, b = call(self.app, "GET", "/api/v2/projects", headers=basic(*ADMIN))
            rows = {r["name"]: r for r in jbody(b)["projects"]}
            self.assertEqual((rows["c"]["folder"], rows["c"]["share_links"]), (fid, 0))
            self.assertEqual(rows["a"]["share_links"], 1, "the source keeps its live link")

    def test_trash_and_restore_never_revive_revoked_links(self):
        with self._server() as data:
            st, _, b = call(self.app, "POST", "/api/v2/projects/a/shares", {"label": "x", "scope": "all"}, _h(ADMIN))
            tok = jbody(b)["share"]["token"]
            call(self.app, "POST", "/api/v2/projects/a/make-private", {}, _h(ADMIN))
            st, _, b = call(self.app, "DELETE", "/api/v2/projects/a?confirm=a", headers=_h(ADMIN))
            self.assertEqual(st, 200, b[:300])
            st, _, b = call(self.app, "POST", "/api/v2/trash/%s/restore" % jbody(b)["trash"], {}, _h(ADMIN))
            self.assertEqual(st, 200, b[:300])
            st, _, _ = call(self.app, "GET", "/s/%s/" % tok)
            self.assertEqual(st, 404, "a restored project keeps its revoked links revoked")
            st, _, b = call(self.app, "GET", "/api/v2/projects/a/access", headers=basic(*ADMIN))
            self.assertEqual((jbody(b)["active_links"], jbody(b)["revoked"]["count"]), (0, 1), "Undo stays an explicit choice")

    def test_members_only_copy_is_admin_only_and_keeps_the_flag(self):
        with self._server() as data:
            self.users.set_projects(EDITOR[0], {"b": "viewer", "a": "editor", "c": "editor"})
            st, _, b = call(self.app, "PUT", "/api/v2/projects/a/members-only", {"enabled": True, "confirm": "a"}, _h(ADMIN))
            self.assertEqual(st, 200, b[:300])
            st, _, b = self._dup("a", "c", EDITOR)
            self.assertEqual((st, jbody(b)["code"]), (403, "members_only"), fr("FR-GAL-07", "3.29a", "only admins duplicate a members-only project"))
            self.assertFalse((data / "projects" / "c").exists(), "nothing is created")
            st, _, b = self._dup("a", "c", ADMIN)
            self.assertEqual(st, 201, b[:300])
            self.assertEqual(json.loads((data / "projects" / "c" / "access.json").read_text()), {"members_only": True},
                             "the flag alone, written before the copy appears")
            self.assertTrue(self.project.members_only(data / "projects" / "c"))
            # real roles on the copy: members are stored per name, so the source's member (who also held a
            # stale grant on "c") does not open the copy; only admins do until they add members
            st, _, b = call(self.app, "GET", "/api/v2/projects/a", headers=basic(*EDITOR))
            self.assertEqual((st, jbody(b)["role"]), (200, "editor"), "control: a member of the source")
            st, _, b = call(self.app, "GET", "/api/v2/projects/c", headers=basic(*EDITOR))
            self.assertIn(st, (403, 404))
            st, _, b = call(self.app, "GET", "/api/v2/projects", headers=basic(*EDITOR))
            self.assertNotIn("c", [r["name"] for r in jbody(b)["projects"]], "the copy stays out of a non-member's list")
            st, _, b = call(self.app, "GET", "/api/v2/projects/c", headers=basic(*ADMIN))
            self.assertEqual(jbody(b)["role"], "admin")
            self.users.set_projects(EDITOR[0], None)
            st, _, b = self._dup("b", "d", EDITOR)
            self.assertEqual(st, 201, "an ordinary project still copies for editors")
            self.assertFalse((data / "projects" / "d" / "access.json").exists())

    def setUp(self):
        super().setUp()
        self.project = requires("project")
