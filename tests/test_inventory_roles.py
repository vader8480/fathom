"""Inventory roles and people (SPEC FR-AIM-05..07, §4.16, §5.21): capabilities per inventory role, defaults
from the global role, the global role ``none``, financial redaction, and the people register."""

from __future__ import annotations

import unittest

try:
    from _helpers import basic, call, get_app, install_sunday, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, install_sunday, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Capabilities(unittest.TestCase):
    def setUp(self):
        self.A = requires("inventory_access")

    def test_defaults_from_global_role(self):
        A = self.A
        self.assertEqual([A.role_of({"role": r}) for r in ("admin", "editor", "viewer", "none")],
                         ["admin", "technician", "read_only", "none"])
        self.assertEqual(A.role_of({"role": "viewer", "inventory_role": "manager"}), "manager", "explicit role wins")
        self.assertEqual(A.role_of({"role": "admin", "inventory_role": "volunteer"}), "admin", "global admins are always admin")
        self.assertEqual(A.role_of(None), "none")

    def test_capability_table(self):
        A = self.A
        self.assertTrue(A.can("volunteer", "circulate"))
        self.assertFalse(A.can("volunteer", "financial"))
        self.assertFalse(A.can("volunteer", "edit"))
        self.assertTrue(A.can("read_only", "financial"))
        self.assertFalse(A.can("read_only", "circulate"))
        self.assertTrue(A.can("technician", "edit"))
        self.assertFalse(A.can("technician", "manage"))
        self.assertTrue(A.can("manager", "manage"))
        self.assertFalse(A.can("manager", "configure"))
        self.assertEqual(A.caps("none"), frozenset())

    def test_redaction(self):
        A = self.A
        item = {"id": "it-00000000", "name": "Mixer", "cost": 1200, "currency": "USD", "po": "PO-1", "specs": {"unit_cost": 3, "ch": 16}}
        self.assertEqual(A.redact_item(item), {"id": "it-00000000", "name": "Mixer", "specs": {"ch": 16}})
        ev = {"action": "updated", "changes": {"cost": [1, 2], "name": ["a", "b"], "specs.unit_cost": [1, 2]}}
        self.assertEqual(A.redact_event(ev)["changes"], {"name": ["a", "b"]})


class Users(unittest.TestCase):
    def test_role_none_and_inventory_role(self):
        users = requires("users")
        with temp_data_dir():
            users.add_user("ada", "ada-password-1", role="admin")
            u = users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            self.assertEqual((u["role"], u["inventory_role"]), ("none", "volunteer"))
            users.set_inventory_role("val", None)
            self.assertNotIn("inventory_role", users.get_user("val"))
            with self.assertRaises(users.UserError):
                users.set_inventory_role("val", "boss")
            inv = users.create_invite("none", inventory_role="volunteer")
            self.assertEqual(users.redeem_invite(inv["token"], "vic", "vic-password-1")["inventory_role"], "volunteer")
            self.assertEqual(users.effective_role(users.get_user("vic"), "proj"), "none")


class Api(unittest.TestCase):
    def test_no_inventory_access_learns_nothing(self):
        app = get_app()
        users = requires("users")
        with temp_data_dir():
            users.add_user("ada", "ada-password-1", role="admin")
            users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            users.add_user("nia", "nia-password-1", role="viewer", inventory_role="none")
            ada, val, nia = (dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val", "nia"))
            st, _, b = call(app, "POST", "/api/v2/shelf/vendors", {"name": "Full Compass"}, ada)
            self.assertEqual(st, 201, b)
            vid = jbody(b)["id"]
            st, _, b = call(app, "POST", "/api/v2/shelf/items", {"name": "Mixer", "category": "audio", "vendor_id": vid}, ada)
            iid = jbody(b)["id"]
            call(app, "POST", "/api/v2/shelf/items", {"name": "Cable", "category": "audio"}, ada)
            self.assertEqual(call(app, "GET", "/shelf/" + iid, None, nia)[0], 403, "an existing id")
            self.assertEqual(call(app, "GET", "/shelf/it-00000000", None, nia)[0], 403, "a missing id answers the same")
            self.assertEqual(call(app, "GET", "/shelf/" + iid, None, val)[0], 302, "volunteers still open tag links")
            q = "/api/v2/shelf/items?f.vendor_id=" + vid
            self.assertEqual(jbody(call(app, "GET", q, None, ada)[2])["total"], 1)
            self.assertEqual(jbody(call(app, "GET", q, None, val)[2])["total"], 2, "the vendor filter is ignored without financial")
    def test_capabilities_over_http(self):
        app = get_app()
        users = requires("users")
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            users.add_user("ada", "ada-password-1", role="admin")
            users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            users.add_user("rex", "rex-password-1", role="viewer")
            users.add_user("tom", "tom-password-1", role="viewer", inventory_role="technician")
            ada, val, rex, tom = (dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val", "rex", "tom"))

            st, _, b = call(app, "POST", "/api/v2/shelf/items", {"name": "Mixer", "category": "audio", "cost": 1200, "currency": "USD"}, tom)
            self.assertEqual(st, 201, "an explicit technician role lets a project viewer edit the shelf")
            iid = jbody(b)["id"]
            st, _, _ = call(app, "PATCH", "/api/v2/shelf/items/" + iid, {"cost": 1100}, ada)
            self.assertEqual(st, 200)

            st, _, b = call(app, "GET", "/api/v2/shelf", headers=val)
            self.assertEqual(st, 200)
            row = jbody(b)["items"][0]
            self.assertNotIn("cost", row, "volunteers see no financial fields")
            self.assertEqual(jbody(b)["inventory_role"], "volunteer")
            st, _, b = call(app, "GET", "/api/v2/shelf/items/" + iid + "/history", headers=val)
            self.assertTrue(all("cost" not in (e.get("changes") or {}) for e in jbody(b)["events"]))
            st, _, b = call(app, "GET", "/api/v2/shelf/items/" + iid, headers=rex)
            self.assertEqual((st, jbody(b)["cost"]), (200, 1100), "read-only users see financial fields")

            st, _, _ = call(app, "POST", "/api/v2/shelf/items", {"name": "Cable"}, val)
            self.assertEqual(st, 403, "volunteers do not add assets")
            st, _, _ = call(app, "POST", "/api/v2/shelf/items/" + iid + "/checkout", {"to": "Sam"}, rex)
            self.assertEqual(st, 403, "read-only users do not check out")
            st, _, b = call(app, "POST", "/api/v2/shelf/items/" + iid + "/checkout", {"to": "Sam"}, val)
            self.assertEqual(st, 200, b)
            self.assertNotIn("cost", jbody(b))
            st, _, _ = call(app, "POST", "/api/v2/shelf/items/" + iid + "/checkin", {}, val)
            self.assertEqual(st, 200)

            st, _, _ = call(app, "GET", "/api/v2/projects/proj", headers=val)
            self.assertEqual(st, 404, "role none sees no project")
            st, _, b = call(app, "GET", "/api/v2/projects", headers=val)
            self.assertEqual(st, 403)
            st, h, _ = call(app, "GET", "/", headers=dict(val, Accept="text/html"))
            self.assertEqual((st, h["location"]), (302, "/assets"), "an inventory-only account lands on the asset inventory")
            st, _, b = call(app, "GET", "/assets", headers=dict(val, Accept="text/html"))
            self.assertEqual(st, 200)
            self.assertIn(b"assets-app.js", b)
            st, _, b = call(app, "GET", "/api/v2/shelf/dashboard", headers=val)
            self.assertEqual((st, jbody(b)["projects"], jbody(b)["inventory_caps"]), (200, False, ["circulate", "view"]))
            st, _, b = call(app, "GET", "/api/v2/session", headers=val)
            self.assertEqual(jbody(b)["inventory"], {"role": "volunteer", "caps": ["circulate", "view"]})
            self.assertEqual(jbody(b)["user"], {"username": "val", "role": "none"})

            st, _, b = call(app, "PATCH", "/api/v2/users/rex", {"inventory_role": "manager"}, ada)
            self.assertEqual((st, jbody(b)["user"]["inventory_role"]), (200, "manager"))
            st, _, b = call(app, "PATCH", "/api/v2/users/rex", {"inventory_role": "chief"}, ada)
            self.assertEqual(st, 400)
            st, _, b = call(app, "PATCH", "/api/v2/users/rex", {"inventory_role": None}, ada)
            self.assertNotIn("inventory_role", jbody(b)["user"])


class People(unittest.TestCase):
    def test_people_register(self):
        P = requires("people")
        catalog = requires("inventory_catalog")
        with temp_data_dir():
            dep = catalog.create_record("departments", {"name": "Youth"})
            sam = P.create_person({"name": "Sam Lee", "email": "sam@example.org", "department": dep["id"]}, author="ada")
            self.assertRegex(sam["id"], r"^pe-[0-9a-f]{8}$")
            with self.assertRaises(P.InventoryError) as cm:
                P.create_person({"name": "X", "email": "nope"})
            self.assertEqual(cm.exception.code, "bad_value")
            with self.assertRaises(P.InventoryError):
                P.create_person({"name": "X", "department": "dp-missing"})
            P.update_person(sam["id"], {"username": "sam"})
            self.assertEqual(P.person_for_username("sam")["id"], sam["id"])
            with self.assertRaises(P.InventoryError) as cm:
                P.create_person({"name": "Other Sam", "username": "sam"})
            self.assertEqual(cm.exception.status, 409, "one person per login")
            P.update_person(sam["id"], {"archived": True})
            self.assertEqual(P.list_people(), [])
            self.assertEqual(len(P.list_people(include_archived=True)), 1)
            with self.assertRaises(P.InventoryError) as cm:
                catalog.delete_record("departments", dep["id"])
            self.assertEqual(cm.exception.code, "in_use", "a department a person belongs to stays")
            with self.assertRaises(P.InventoryError) as cm:
                P.update_person("pe-00000000", {"name": "Y"})
            self.assertEqual(cm.exception.status, 404)

    def test_people_routes(self):
        app = get_app()
        users = requires("users")
        with temp_data_dir():
            users.add_user("ada", "ada-password-1", role="admin")
            users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            ada, val = (dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val"))
            st, _, b = call(app, "POST", "/api/v2/shelf/people", {"name": "Walk-up borrower", "phone": "555-0100"}, val)
            self.assertEqual(st, 201, "volunteers record borrowers at the desk")
            pid = jbody(b)["person"]["id"]
            st, _, _ = call(app, "PATCH", "/api/v2/shelf/people/" + pid, {"name": "Pat"}, val)
            self.assertEqual(st, 403)
            st, _, b = call(app, "PATCH", "/api/v2/shelf/people/" + pid, {"name": "Pat"}, ada)
            self.assertEqual((st, jbody(b)["person"]["name"]), (200, "Pat"))
            st, _, b = call(app, "GET", "/api/v2/shelf/people", headers=val)
            self.assertEqual([p["name"] for p in jbody(b)["people"]], ["Pat"])


if __name__ == "__main__":
    unittest.main()
