"""Documents and photos on inventory records (SPEC FR-AIM-15, §4.17, §5.19): upload, list, download, delete,
the header photo, the type allowlist, permissions (damage photos with circulate, invoices with financial)
and purge."""

from __future__ import annotations

import unittest

try:
    from _helpers import basic, call, get_app, jbody, png_bytes, requires, temp_data_dir, upload
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, png_bytes, requires, temp_data_dir, upload

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Files(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self.users = requires("users")
        self._tmp = temp_data_dir()
        self.data = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.users.add_user("ada", "ada-password-1", role="admin")
        self.users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        self.users.add_user("tom", "tom-password-1", role="viewer", inventory_role="technician")
        self.users.add_user("rex", "rex-password-1", role="none", inventory_role="read_only")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val", "tom", "rex")}
        st, _, b = call(self.app, "POST", "/api/v2/shelf/items", {"name": "Mixer", "category": "audio"}, self.h["ada"])
        self.assertEqual(st, 201)
        self.iid = jbody(b)["id"]

    def up(self, who, path, files, kind=""):
        return upload(self.app, path + (("?kind=" + kind) if kind else ""), files, {"Authorization": self.h[who]["Authorization"]})

    def test_upload_list_download_delete(self):
        base = "/api/v2/shelf/items/" + self.iid
        st, _, b = self.up("tom", base + "/files", [("front.png", png_bytes(), "image/png"), ("manual.pdf", b"%PDF-1.4 x", "application/pdf")])
        self.assertEqual(st, 201, b)
        files = jbody(b)["files"]
        self.assertEqual([(f["kind"], f["mime"]) for f in files], [("photo", "image/png"), ("document", "application/pdf")])
        self.assertTrue((self.data / "inventory" / files[0]["file"]).is_file())
        item = jbody(call(self.app, "GET", base, None, self.h["tom"])[2])
        self.assertEqual(item.get("photo"), files[0]["id"], "the first photo becomes the header photo")
        st, _, b = call(self.app, "GET", base + "/files", None, self.h["val"])
        self.assertEqual((st, len(jbody(b)["files"])), (200, 2))
        st, h, b = call(self.app, "GET", "/api/v2/shelf/files/%s/front.png" % files[0]["id"], None, self.h["val"])
        self.assertEqual((st, h.get("Content-Type"), b), (200, "image/png", png_bytes()))
        self.assertIn("sandbox", h.get("Content-Security-Policy") or "")
        st, h, _ = call(self.app, "GET", "/api/v2/shelf/files/%s/manual.pdf" % files[1]["id"], None, self.h["val"])
        self.assertIn("attachment", h.get("Content-Disposition") or "", "documents download, never render inline")
        st, _, _ = call(self.app, "DELETE", "/api/v2/shelf/files/" + files[0]["id"], None, self.h["val"])
        self.assertEqual(st, 403, "volunteers cannot delete files")
        st, _, _ = call(self.app, "DELETE", "/api/v2/shelf/files/" + files[0]["id"], None, self.h["tom"])
        self.assertEqual(st, 204)
        self.assertFalse((self.data / "inventory" / "files" / files[0]["id"]).exists())
        self.assertNotIn("photo", jbody(call(self.app, "GET", base, None, self.h["tom"])[2]), "deleting the photo clears it")
        hist = jbody(call(self.app, "GET", base + "/history", None, self.h["tom"])[2])["events"]
        self.assertEqual([e["action"] for e in hist if e["action"].startswith("file_")].count("file_added"), 2)
        self.assertIn("file_removed", [e["action"] for e in hist])

    def test_set_photo(self):
        base = "/api/v2/shelf/items/" + self.iid
        a, b2 = (jbody(self.up("tom", base + "/files", [(n, png_bytes(), "image/png")])[2])["files"][0]["id"] for n in ("a.png", "b.png"))
        st, _, b = call(self.app, "PUT", base + "/photo", {"att": b2}, self.h["tom"])
        self.assertEqual((st, jbody(b)["photo"]), (200, b2))
        pdf = jbody(self.up("tom", base + "/files", [("x.pdf", b"%PDF", "application/pdf")])[2])["files"][0]["id"]
        self.assertEqual(call(self.app, "PUT", base + "/photo", {"att": pdf}, self.h["tom"])[0], 400)
        st, _, b = call(self.app, "POST", "/api/v2/shelf/items", {"name": "Other", "category": "audio"}, self.h["ada"])
        other = jbody(b)["id"]
        self.assertEqual(call(self.app, "PUT", "/api/v2/shelf/items/%s/photo" % other, {"att": a}, self.h["tom"])[0], 400, "not its file")
        st, _, b = call(self.app, "PUT", base + "/photo", {"att": None}, self.h["tom"])
        self.assertNotIn("photo", jbody(b))
        st, _, b = call(self.app, "PATCH", base, {"photo": a}, self.h["tom"])
        self.assertNotIn("photo", jbody(b), "photo is not set through a plain edit")
        st, _, b = call(self.app, "POST", base + "/clone", {"count": 1}, self.h["tom"])
        self.assertEqual(st, 201, b)

    def test_type_allowlist_and_permissions(self):
        base = "/api/v2/shelf/items/" + self.iid + "/files"
        self.assertEqual(self.up("tom", base, [("evil.html", b"<script>", "text/html")])[0], 400)
        self.assertEqual(self.up("tom", base, [("logo.svg", b"<svg/>", "image/svg+xml")])[0], 400)
        self.assertEqual(self.up("tom", base, [("empty.png", b"", "image/png")])[0], 400)
        self.assertEqual(self.up("tom", base, [("a.png", png_bytes(), "image/png")], kind="bogus")[0], 400)
        self.assertEqual(self.up("val", base, [("a.png", png_bytes(), "image/png")])[0], 403, "volunteers upload damage photos only")
        st, _, b = self.up("val", base, [("dent.jpg", b"\xff\xd8\xff", "image/jpeg")], kind="damage")
        self.assertEqual((st, jbody(b)["files"][0]["kind"]), (201, "damage"))
        self.assertEqual(self.up("rex", base, [("dent.jpg", b"\xff\xd8\xff", "image/jpeg")], kind="damage")[0], 403)
        self.assertEqual(self.up("tom", "/api/v2/shelf/items/it-00000000/files", [("a.png", png_bytes(), "image/png")])[0], 404)

    def test_invoices_are_financial(self):
        base = "/api/v2/shelf/items/" + self.iid
        self.users.set_inventory_role("tom", "technician")
        st, _, b = self.up("ada", base + "/files", [("inv.pdf", b"%PDF", "application/pdf")], kind="invoice")
        self.assertEqual(st, 201)
        att = jbody(b)["files"][0]["id"]
        self.assertEqual(self.up("val", base + "/files", [("inv.pdf", b"%PDF", "application/pdf")], kind="invoice")[0], 403)
        self.assertEqual(jbody(call(self.app, "GET", base + "/files", None, self.h["val"])[2])["files"], [], "hidden without financial")
        self.assertEqual(call(self.app, "GET", "/api/v2/shelf/files/%s/inv.pdf" % att, None, self.h["val"])[0], 404)
        self.assertEqual(len(jbody(call(self.app, "GET", base + "/files", None, self.h["rex"])[2])["files"]), 1, "read-only sees financials")
        hist = jbody(call(self.app, "GET", base + "/history", None, self.h["val"])[2])["events"]
        ev = next(e for e in hist if e["action"] == "file_added")
        self.assertNotIn("name", ev)

    def test_people_and_models(self):
        lib = requires("library")
        tid = sorted(lib.load_library())[0]
        st, _, b = call(self.app, "POST", "/api/v2/shelf/people", {"name": "Pat"}, self.h["ada"])
        pid = jbody(b)["person"]["id"]
        st, _, b = self.up("tom", "/api/v2/shelf/people/%s/files" % pid, [("waiver.pdf", b"%PDF", "application/pdf")])
        self.assertEqual(st, 201, b)
        self.assertEqual(self.up("val", "/api/v2/shelf/people/%s/files" % pid, [("w.pdf", b"%PDF", "application/pdf")], kind="damage")[0], 403)
        self.assertEqual(len(jbody(call(self.app, "GET", "/api/v2/shelf/people/%s/files" % pid, None, self.h["val"])[2])["files"]), 1)
        st, _, b = self.up("tom", "/api/v2/shelf/models/%s/files" % tid, [("manual.pdf", b"%PDF", "application/pdf")], kind="manual")
        self.assertEqual(st, 201, b)
        self.assertEqual(jbody(call(self.app, "GET", "/api/v2/shelf/models/%s/files" % tid, None, self.h["val"])[2])["files"][0]["kind"], "manual")
        self.assertEqual(self.up("tom", "/api/v2/shelf/models/no-such-model/files", [("m.pdf", b"%PDF", "application/pdf")])[0], 404)

    def test_purge_drops_files_and_cap(self):
        f = requires("inventory_files")
        base = "/api/v2/shelf/items/" + self.iid
        att = jbody(self.up("tom", base + "/files", [("a.png", png_bytes(), "image/png")])[2])["files"][0]["id"]
        st, _, _ = call(self.app, "DELETE", base, None, self.h["ada"])
        self.assertEqual(st, 204)
        self.assertIsNone(f.get(att))
        self.assertFalse((self.data / "inventory" / "files" / att).exists())
        st, _, b = call(self.app, "POST", "/api/v2/shelf/items", {"name": "Cap", "category": "audio"}, self.h["ada"])
        iid = jbody(b)["id"]
        old = f.MAX_PER_OWNER
        f.MAX_PER_OWNER = 1
        try:
            self.assertEqual(self.up("tom", "/api/v2/shelf/items/%s/files" % iid, [("a.png", png_bytes(), "image/png")])[0], 201)
            self.assertEqual(self.up("tom", "/api/v2/shelf/items/%s/files" % iid, [("b.png", png_bytes(), "image/png")])[0], 409)
        finally:
            f.MAX_PER_OWNER = old


if __name__ == "__main__":
    unittest.main()
