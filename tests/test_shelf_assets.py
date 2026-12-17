"""Equipment shelf as the asset source of truth (SPEC FR-SHELF-09..13, §4.14, §5.19): categories with
typed spec fields, network identifiers and their uniqueness, lifecycle, ownership, check-out / check-in,
the append-only per-item history and how lifecycle and check-out interact with project placement."""

from __future__ import annotations

import contextlib
import json
import unittest
from unittest import mock

try:
    from _helpers import basic, call, get_app, install_project, install_sunday, jbody, requires, sunday_doc, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, install_project, install_sunday, jbody, requires, sunday_doc, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
PW = {"ada": "ada-password-1", "eve": "eve-password-1", "vic": "vic-password-1"}


def _h(user=None):
    h = dict(JSON_H)
    if user:
        h.update(basic(user, PW[user]))
    return h


class AssetTypes(unittest.TestCase):
    def setUp(self):
        self.A = requires("asset_types")

    def test_categories_lifecycles_and_inference(self):
        A = self.A
        d = A.as_dict()
        ids = [c["id"] for c in d["categories"]]
        for c in ("av", "lighting", "computer", "network", "mobile", "peripheral", "infrastructure", "tool", "other"):
            self.assertIn(c, ids)
        self.assertEqual([x["id"] for x in d["lifecycles"]], list(A.LIFECYCLE_IDS))
        comp = next(c for c in d["categories"] if c["id"] == "computer")
        self.assertIn("ram_gb", [f["key"] for f in comp["fields"]])
        self.assertEqual((A.category_for_kind("mic"), A.category_for_kind("fixture"), A.category_for_kind("switch"),
                          A.category_for_kind("computer"), A.category_for_kind("power"), A.category_for_kind("container")),
                         ("av", "lighting", "network", "computer", "infrastructure", "other"))

    def test_clean_specs_types(self):
        A = self.A
        out = A.clean_specs("computer", {"form_factor": "laptop", "ram_gb": "16", "storage_gb": 512.5, "encrypted": "yes", "os": " macOS "})
        self.assertEqual(out, {"form_factor": "laptop", "os": "macOS", "ram_gb": 16, "storage_gb": 512.5, "encrypted": True})
        self.assertEqual(A.clean_specs("computer", {"ram_gb": ""}, out).get("ram_gb"), None, "blank clears")
        self.assertEqual(A.clean_specs("mobile", None, out), {"os": "macOS", "storage_gb": 512.5}, "keys outside the category are dropped")
        for cat, bad in (("computer", {"form_factor": "toaster"}), ("computer", {"ram_gb": "-1"}), ("network", {"port_count": 2.5}),
                         ("tool", {"calibration_due": "soon"}), ("computer", {"nope": 1}), ("computer", {"encrypted": "maybe"}), ("av", [])):
            with self.subTest(bad=bad), self.assertRaises(A.SpecError):
                A.clean_specs(cat, bad)


class ShelfAssetModule(unittest.TestCase):
    def setUp(self):
        self.S = requires("shelf")

    def test_category_kind_specs_and_identifiers(self):
        S = self.S
        with temp_data_dir():
            lap = S.create_item({"name": "MacBook Pro 14", "category": "computer", "asset_tag": "IT-0001", "hostname": "mbp-ada",
                                 "macs": "AA-BB-CC-00-11-22, aabb.cc00.1133", "ip": "10.0.0.5", "owner": "IT", "po": "PO-77",
                                 "warranty_until": "2028-01-31", "lifecycle": "in_stock",
                                 "specs": {"form_factor": "laptop", "ram_gb": 32}})
            self.assertEqual((lap["category"], lap["kind"]), ("computer", "computer"), "the category's default kind")
            self.assertEqual(lap["macs"], ["aa:bb:cc:00:11:22", "aa:bb:cc:00:11:33"])
            self.assertEqual(lap["specs"], {"form_factor": "laptop", "ram_gb": 32})
            self.assertNotIn("lifecycle", lap, "in_stock is the default and not stored")
            view = S.item_view(lap["id"], lambda p: "viewer")
            self.assertEqual((view["category"], view["lifecycle"]), ("computer", "in_stock"))
            legacy = S.create_item({"name": "SM58", "kind": "mic", "quantity": 4})
            self.assertNotIn("category", legacy)
            self.assertEqual(S.item_view(legacy["id"], None)["category"], "av", "legacy items infer a category")
            for bad in ({"name": "x", "category": "spaceship"}, {"name": "x", "lifecycle": "melted"}, {"name": "x", "hostname": "bad host"},
                        {"name": "x", "macs": ["zz"]}, {"name": "x", "ip": "300.1.1.1"}, {"name": "x", "warranty_until": "soon"},
                        {"name": "x", "category": "computer", "specs": {"imei": "1"}}, {"name": "x", "macs": ["00:00:00:00:00:%02x" % i for i in range(9)]}):
                with self.subTest(bad=bad), self.assertRaises(S.ShelfError):
                    S.create_item(bad)
            with self.assertRaises(S.ShelfError) as cm:
                S.create_item({"name": "Two laptops", "hostname": "lab-1", "quantity": 2})
            self.assertEqual(cm.exception.code, "serialized_quantity", "a hostname makes it one unit")
            moved = S.update_item(lap["id"], {"category": "mobile"})
            self.assertNotIn("specs", moved, "computer specs drop when the category changes")

    def test_identifier_uniqueness(self):
        S = self.S
        with temp_data_dir():
            a = S.create_item({"name": "Switch A", "category": "network", "hostname": "core-sw1", "macs": ["00:11:22:33:44:55"]})
            for clash, field in (({"name": "B", "hostname": "CORE-SW1"}, "hostname"), ({"name": "C", "macs": ["0011.2233.4455"]}, "macs")):
                with self.subTest(field=field), self.assertRaises(S.ShelfError) as cm:
                    S.create_item(clash)
                self.assertEqual((cm.exception.status, cm.exception.code, cm.exception.details["field"], cm.exception.details["item"]),
                                 (409, "duplicate_unit", field, a["id"]))
            S.update_item(a["id"], {"archived": True})
            S.create_item({"name": "Replacement", "hostname": "core-sw1", "macs": ["00:11:22:33:44:55"]})

    def test_checkout_checkin_and_history(self):
        S = self.S
        with temp_data_dir() as data:
            S.set_locations([{"id": "it-store", "name": "IT store"}, {"id": "office", "name": "Office"}])
            lap = S.create_item({"name": "Laptop", "category": "computer", "asset_tag": "IT-9"}, author="eve")
            out = S.checkout(lap["id"], {"to": "Ada Lovelace", "user": "ada", "due": "2027-01-15", "location": "office", "note": "travel"}, author="eve")
            self.assertEqual((out["assignment"]["to"], out["assignment"]["user"], out["assignment"]["due"], out["lifecycle"], out["location"]),
                             ("Ada Lovelace", "ada", "2027-01-15", "in_use", "office"))
            a = S.item_view(lap["id"], None)["allocation"]
            self.assertEqual((a["checked_out"], a["available"], a["conflict"]), (1, 0, ""))
            with self.assertRaises(S.ShelfError) as cm:
                S.checkout(lap["id"], {"to": "Bob"})
            self.assertEqual(cm.exception.code, "checked_out")
            up = S.update_item(lap["id"], {"assignment": None, "notes": "dent"})
            self.assertEqual(up["assignment"]["to"], "Ada Lovelace", "PATCH cannot rewrite the assignment")
            back = S.checkin(lap["id"], {"location": "it-store", "condition": "fair", "note": "returned"}, author="vic")
            self.assertNotIn("assignment", back)
            self.assertNotIn("lifecycle", back, "in_use returns to in_stock")
            self.assertEqual((back["location"], back["condition"]), ("it-store", "fair"))
            with self.assertRaises(S.ShelfError) as cm:
                S.checkin(lap["id"], {})
            self.assertEqual(cm.exception.code, "not_checked_out")
            pool = S.create_item({"name": "HDMI cables", "quantity": 20})
            with self.assertRaises(S.ShelfError) as cm:
                S.checkout(pool["id"], {"to": "Ada"})
            self.assertEqual(cm.exception.code, "pool_checkout")
            with self.assertRaises(S.ShelfError) as cm:
                S.checkout(lap["id"], {})
            self.assertEqual(cm.exception.code, "bad_value", "who it goes to is required")
            gone = S.create_item({"name": "Old phone", "category": "mobile", "lifecycle": "lost", "serial": "P-1"})
            with self.assertRaises(S.ShelfError) as cm:
                S.checkout(gone["id"], {"to": "Ada"})
            self.assertEqual(cm.exception.code, "not_deployable")

            hist = S.item_history(lap["id"], None)
            self.assertEqual([e["action"] for e in hist], ["checked_in", "updated", "checked_out", "created"], "newest first")
            self.assertEqual(hist[0]["changes"], {"condition": [None, "fair"], "location": ["office", "it-store"]})
            self.assertEqual((hist[0]["by"], hist[0]["to"], hist[0]["note"]), ("vic", "Ada Lovelace", "returned"))
            self.assertEqual(hist[1]["changes"], {"notes": [None, "dent"]})
            lines = (data / "inventory" / "events.jsonl").read_text().splitlines()
            self.assertTrue(all(json.loads(x)["at"].endswith("Z") for x in lines))
            S.update_item(lap["id"], {"notes": "dent"})
            self.assertEqual(len(S.item_history(lap["id"], None)), 4, "a no-op edit logs nothing")
            S.update_item(lap["id"], {"archived": True, "specs": {"ram_gb": 8}})
            acts = [e["action"] for e in S.item_history(lap["id"], None)[:2]]
            self.assertEqual(acts, ["archived", "updated"])
            self.assertEqual(S.item_history(lap["id"], None)[1]["changes"], {"specs.ram_gb": [None, 8]})

    def test_placement_respects_lifecycle_and_checkout(self):
        S = self.S
        with temp_data_dir():
            lost = S.create_item({"name": "Lost cam", "kind": "camera", "lifecycle": "lost"})
            repair = S.create_item({"name": "Repair desk", "kind": "console", "lifecycle": "in_repair"})
            with self.assertRaises(S.ShelfError) as cm:
                S.check_placement(lost, 1, force=True)
            self.assertEqual(cm.exception.code, "not_deployable", "force never places a lost unit")
            with self.assertRaises(S.ShelfError) as cm:
                S.check_placement(repair, 1)
            self.assertEqual(cm.exception.code, "not_ready")
            S.check_placement(repair, 1, force=True)
            lap = S.create_item({"name": "Laptop", "asset_tag": "L-1"})
            lap = S.checkout(lap["id"], {"to": "Ada"})
            with self.assertRaises(S.ShelfError) as cm:
                S.check_placement(lap, 1)
            self.assertEqual(cm.exception.code, "double_booked")
            dev = S.device_for(S.create_item({"name": "Desk", "serial": "D-1", "warranty_until": "2029-01-01", "po": "PO-1"}), sunday_doc())
            self.assertEqual((dev["inventory"]["warranty_until"], dev["inventory"]["po"]), ("2029-01-01", "PO-1"))


class ShelfAssetApi(unittest.TestCase):
    def setUp(self):
        requires("shelf")
        self.users = requires("users")
        self.app = get_app()

    @contextlib.contextmanager
    def env(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            install_project(data, "secret", sunday_doc())
            self.users.add_user("ada", PW["ada"], role="admin")
            self.users.add_user("eve", PW["eve"], role="editor")
            self.users.add_user("vic", PW["vic"], role="viewer")
            yield data

    def req(self, method, path, body=None, user="eve"):
        st, h, b = call(self.app, method, path, body, _h(user))
        return st, h, (jbody(b) if b and h.get("content-type", "").startswith("application/json") else b)

    def test_listing_carries_schema_and_new_fields(self):
        with self.env():
            st, _, it = self.req("POST", "/api/v2/shelf/items", {"name": "AP-1", "category": "network", "hostname": "ap-lobby",
                                                                 "specs": {"device_role": "access_point", "port_count": 1}})
            self.assertEqual(st, 201, it)
            _, _, out = self.req("GET", "/api/v2/shelf", user="vic")
            self.assertIn("network", [c["id"] for c in out["categories"]])
            self.assertIn("in_repair", [x["id"] for x in out["lifecycles"]])
            row = next(i for i in out["items"] if i["id"] == it["id"])
            self.assertEqual((row["category"], row["lifecycle"], row["specs"]["device_role"], row["allocation"]["checked_out"]),
                             ("network", "in_stock", "access_point", 0))
            self.assertEqual((out["totals"]["checked_out"], out["totals"]["overdue"]), (0, 0))
            st, _, err = self.req("POST", "/api/v2/shelf/items", {"name": "x", "category": "network", "specs": {"ram_gb": 4}})
            self.assertEqual((st, err["code"], err["details"]["key"]), (400, "bad_spec", "ram_gb"))
            st, _, err = self.req("POST", "/api/v2/shelf/items", {"name": "Dup", "hostname": "AP-LOBBY"})
            self.assertEqual((st, err["code"], err["details"]["field"]), (409, "duplicate_unit", "hostname"))

    def test_checkout_routes_roles_and_overdue(self):
        with self.env():
            _, _, it = self.req("POST", "/api/v2/shelf/items", {"name": "iPad", "category": "mobile", "serial": "IPAD-1"})
            path = "/api/v2/shelf/items/" + it["id"]
            self.assertEqual(self.req("POST", path + "/checkout", {"to": "Vic"}, user="vic")[0], 403)
            st, _, out = self.req("POST", path + "/checkout", {"to": "Vic", "due": "2020-01-01"})
            self.assertEqual((st, out["assignment"]["to"], out["allocation"]["available"]), (200, "Vic", 0))
            _, _, shelf = self.req("GET", "/api/v2/shelf", user="vic")
            self.assertEqual((shelf["totals"]["checked_out"], shelf["totals"]["overdue"]), (1, 1))
            st, _, err = self.req("POST", "/api/v2/projects/proj/shelf/place", {"item": it["id"]})
            self.assertEqual((st, err["code"]), (409, "double_booked"), "a checked-out unit is not free for a project")
            self.assertEqual(self.req("POST", path + "/checkin", {}, user="vic")[0], 403)
            st, _, out = self.req("POST", path + "/checkin", {"note": "back"})
            self.assertEqual((st, "assignment" in out), (200, False))
            st, _, err = self.req("POST", path + "/checkin", {})
            self.assertEqual((st, err["code"]), (409, "not_checked_out"))
            st, _, h = self.req("GET", path + "/history", user="vic")
            self.assertEqual([e["action"] for e in h["events"]], ["checked_in", "checked_out", "created"])
            self.assertEqual(h["events"][-1]["by"], "eve")

    def test_place_and_unassign_are_logged_and_redacted(self):
        with self.env():
            _, _, it = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "kind": "mic", "quantity": 6})
            path = "/api/v2/shelf/items/" + it["id"]
            st, _, r = self.req("POST", "/api/v2/projects/secret/shelf/place", {"item": it["id"], "count": 2})
            self.assertEqual(st, 201, r)
            self.req("POST", "/api/v2/projects/secret/shelf/unassign", {"device": r["device"]})
            _, _, h = self.req("GET", path + "/history", user="eve")
            self.assertEqual([(e["action"], e.get("project"), e.get("count")) for e in h["events"][:2]],
                             [("unassigned", "secret", 2), ("placed", "secret", 2)])

            def role_for(self_, project=""):
                return "none" if project == "secret" else "editor"
            with mock.patch("fathom.server.Request.role_for", role_for):
                _, _, h = self.req("GET", path + "/history", user="eve")
            self.assertNotIn("secret", json.dumps(h))
            self.assertTrue(all(e.get("hidden") for e in h["events"][:2]))
            self.assertEqual(h["events"][0]["count"], 2)

    def test_restricted_project_stays_hidden_after_trash_and_name_reuse(self):
        access = requires("access")
        with self.env() as data:
            access.set_members_only("secret", True, by="ada")
            self.users.set_projects("vic", {"secret": "viewer"})
            _, _, it = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "kind": "mic", "quantity": 6}, user="ada")
            st, _, r = self.req("POST", "/api/v2/projects/secret/shelf/place", {"item": it["id"], "count": 1}, user="ada")
            self.assertEqual(st, 201, r)
            path = "/api/v2/shelf/items/" + it["id"] + "/history"

            def names(user):
                _, _, h = self.req("GET", path, user=user)
                return [e.get("project") for e in h["events"] if e["action"] == "placed"], json.dumps(h)

            self.assertEqual(names("ada")[0], ["secret"])
            self.assertEqual(names("vic")[0], ["secret"], "a member sees it")
            self.assertNotIn("secret", names("eve")[1], "a non-member never sees it")
            access.set_members_only("secret", False, by="ada")
            access.set_members_only("secret", True, by="ada")
            self.assertEqual(names("vic")[0], ["secret"], "turning members only off and on keeps the project's id")
            self.assertEqual(self.req("DELETE", "/api/v2/projects/secret?confirm=secret", user="ada")[0], 200)
            self.assertNotIn("secret", names("eve")[1], "trashing the project removes access.json; the name stays hidden")
            self.assertNotIn("secret", names("vic")[1])
            self.assertEqual(names("ada")[0], ["secret"], "admins still see it")
            install_project(data, "secret", sunday_doc())
            self.assertNotIn("secret", names("eve")[1], "a public project with the reused name does not reveal the old one")
            access.set_members_only("secret", True, by="ada")
            self.users.set_projects("eve", {"secret": "editor"})
            self.assertNotIn("secret", names("eve")[1], "nor does a members-only one, even to its members")
            self.req("POST", "/api/v2/projects/proj/shelf/place", {"item": it["id"], "count": 1})
            self.assertEqual(names("vic")[0][0], "proj", "unrestricted projects stay visible")

    def test_purge_keeps_history_and_lost_items_refuse_placement(self):
        with self.env():
            st, _, _ = self.req("POST", "/api/v2/shelf/items", {"name": "Old projector", "kind": "projector", "lifecycle": "disposed"})
            self.assertEqual(st, 403, "only managers set disposed directly; technicians send a disposal request")
            _, _, it = self.req("POST", "/api/v2/shelf/items", {"name": "Old projector", "kind": "projector", "lifecycle": "disposed"}, user="ada")
            st, _, err = self.req("POST", "/api/v2/projects/proj/shelf/place", {"item": it["id"], "force": True})
            self.assertEqual((st, err["code"]), (409, "not_deployable"))
            path = "/api/v2/shelf/items/" + it["id"]
            self.assertEqual(self.req("DELETE", path, user="ada")[0], 204)
            _, _, h = self.req("GET", path + "/history", user="vic")
            self.assertEqual([e["action"] for e in h["events"]], ["purged", "created"])
            self.assertEqual(h["events"][0]["by"], "ada")
            self.assertEqual(self.req("GET", path + "/history?limit=x", user="vic")[0], 400)


if __name__ == "__main__":
    unittest.main()
