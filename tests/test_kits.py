"""Kits (SPEC FR-AIM-20..23, §4.22, §5.26): contents, the check-out cascade, leave-behind, the return checklist
(missing children, damaged children, stock shortfalls and restock), moving and archiving kits, and the
guards on children of a checked-out kit."""

from __future__ import annotations

import unittest

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Kits(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self.data = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val")}
        self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "store", "name": "Store"}, {"id": "van", "name": "Van"}]})
        st, _, b = self.req("POST", "/api/v2/shelf/items", {"name": "Wireless kit A", "category": "kit", "location": "store"})
        self.assertEqual(st, 201, b)
        self.kit = b
        self.mics = self.req("POST", "/api/v2/shelf/items/bulk", {"item": {"name": "Beta 58", "category": "audio", "location": "van"}, "count": 4})[2]["items"]
        self.xlr = self.req("POST", "/api/v2/shelf/stock", {"sku": "XLR-25", "description": "XLR 25 ft", "category": "cable_bulk",
                                                            "default_location": "store"})[2]["id"]
        self.req("POST", "/api/v2/shelf/stock/%s/tx" % self.xlr, {"type": "receive", "qty": 20, "to": "store"})

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def item(self, iid):
        return self.req("GET", "/api/v2/shelf/items/" + iid)[2]

    def fill(self):
        st, _, b = self.req("PUT", "/api/v2/shelf/items/%s/kit" % self.kit["id"],
                            {"assets": [m["id"] for m in self.mics], "stock": [{"item": self.xlr, "qty": 6}]})
        self.assertEqual(st, 200, b)
        return b

    def test_kit_category_and_contents(self):
        self.assertTrue(self.kit["asset_tag"].startswith("KT-"), self.kit)
        view = self.fill()
        self.assertEqual(len(view["assets"]), 4)
        self.assertEqual(view["stock"][0]["sku"], "XLR-25")
        self.assertTrue(view["ready"])
        mic = self.item(self.mics[0]["id"])
        self.assertEqual((mic["kit"], mic["location"], mic["kit_of"]["asset_tag"]), (self.kit["id"], "store", self.kit["asset_tag"]))
        self.assertTrue(self.item(self.kit["id"])["is_kit"])
        hist = self.req("GET", "/api/v2/shelf/items/%s/history" % self.kit["id"])[2]["events"]
        self.assertEqual(hist[0]["action"], "kit_changed")

        other = self.req("POST", "/api/v2/shelf/items", {"name": "Kit B", "category": "kit"})[2]
        st, _, b = self.req("PUT", "/api/v2/shelf/items/%s/kit" % other["id"], {"assets": [self.mics[0]["id"]]})
        self.assertEqual((st, b["code"]), (409, "in_kit"))
        self.assertEqual(self.req("PUT", "/api/v2/shelf/items/%s/kit" % other["id"], {"assets": [self.kit["id"]]})[2]["code"], "nested_kit")
        pool = self.req("POST", "/api/v2/shelf/items", {"name": "Gaff", "category": "audio", "quantity": 5})[2]
        self.assertEqual(self.req("PUT", "/api/v2/shelf/items/%s/kit" % other["id"], {"assets": [pool["id"]]})[2]["code"], "pool")
        self.assertEqual(self.req("PUT", "/api/v2/shelf/items/%s/kit" % other["id"], {"stock": [{"item": self.xlr, "qty": 0}]})[0], 400)
        self.assertEqual(self.req("PUT", "/api/v2/shelf/items/%s/kit" % self.mics[1]["id"], {"assets": []})[2]["code"], "not_a_kit")
        self.assertEqual(self.req("PUT", "/api/v2/shelf/items/%s/kit" % other["id"], {"assets": []}, user="val")[0], 403)

        view = self.req("PUT", "/api/v2/shelf/items/%s/kit" % self.kit["id"], {"assets": [m["id"] for m in self.mics[1:]]})[2]
        self.assertEqual(len(view["assets"]), 3)
        self.assertNotIn("kit", self.item(self.mics[0]["id"]))
        kits = self.req("GET", "/api/v2/shelf/kits", user="val")[2]["kits"]
        self.assertEqual([(k["id"], k["assets"], k["stock"]) for k in kits], [(self.kit["id"], 3, 1), (other["id"], 0, 0)])

    def test_checkout_cascade_and_guards(self):
        self.fill()
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.kit["id"], {"to": "Youth band", "due": "2027-01-10"}, "val")
        self.assertEqual(st, 200, b)
        for m in self.mics:
            a = self.item(m["id"])["assignment"]
            self.assertEqual((a["to"], a["due"], a["kit"]), ("Youth band", "2027-01-10", self.kit["id"]))
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.mics[0]["id"], {}, "val")
        self.assertEqual((st, b["code"]), (409, "in_kit"))
        self.assertEqual(self.req("PUT", "/api/v2/shelf/items/%s/kit" % self.kit["id"], {"assets": []})[2]["code"], "checked_out")
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/items/" + self.kit["id"], {"archived": True})[2]["code"], "checked_out")
        hist = [e["action"] for e in self.req("GET", "/api/v2/shelf/items/%s/history" % self.mics[0]["id"])[2]["events"]]
        self.assertEqual(hist[0], "checked_out")

        self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.kit["id"], {}, "val")
        for m in self.mics:
            self.assertNotIn("assignment", self.item(m["id"]))
        self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.mics[0]["id"], {"to": "Pastor"}, "val")
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.kit["id"], {"to": "Youth band"}, "val")
        self.assertEqual((st, b["code"], [x["id"] for x in b["details"]["items"]]), (409, "kit_not_ready", [self.mics[0]["id"]]))
        self.assertNotIn("assignment", self.item(self.kit["id"]), "nothing written")
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.kit["id"], {"to": "Youth band", "leave_behind": [self.mics[0]["id"]]}, "val")
        self.assertEqual((st, b["assignment"]["left_behind"]), (200, [self.mics[0]["id"]]))
        self.assertEqual(self.item(self.mics[0]["id"])["assignment"]["to"], "Pastor")
        self.assertEqual(self.item(self.mics[1]["id"])["assignment"]["kit"], self.kit["id"])

    def test_return_checklist(self):
        self.fill()
        self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.kit["id"], {"to": "Youth band"}, "val")
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.kit["id"], {
            "missing": [self.mics[3]["id"]], "damaged_items": [{"item": self.mics[2]["id"], "note": "Grille dented"}],
            "stock": [{"item": self.xlr, "returned": 5}], "restock_location": "store"}, "val")
        self.assertEqual(st, 200, b)
        lost = self.item(self.mics[3]["id"])
        self.assertEqual((lost["lifecycle"], lost.get("assignment"), lost["kit"]), ("lost", None, self.kit["id"]), "missing stays in the kit")
        dmg = self.item(self.mics[2]["id"])
        self.assertEqual((dmg["lifecycle"], dmg["condition"]), ("in_repair", "broken"))
        self.assertNotIn("assignment", self.item(self.mics[0]["id"]))
        self.assertEqual(self.req("GET", "/api/v2/shelf/stock/" + self.xlr)[2]["levels"], {"store": 19})
        led = self.req("GET", "/api/v2/shelf/stock/%s/ledger" % self.xlr)[2]["transactions"][0]
        self.assertEqual((led["type"], led["qty"], led["ref"]), ("issue", 1, {"kit": self.kit["id"]}))
        ev = self.req("GET", "/api/v2/shelf/items/%s/history" % self.kit["id"])[2]["events"][0]
        self.assertEqual((ev["action"], ev["missing"], ev["shortfall"][0]["short"]), ("kit_returned", [self.mics[3]["id"]], 1))
        view = self.req("GET", "/api/v2/shelf/items/%s/kit" % self.kit["id"])[2]
        self.assertFalse(view["ready"])
        self.assertEqual(sorted(view["not_ready"]), sorted([self.mics[2]["id"], self.mics[3]["id"]]))

    def test_return_without_marking_or_restock(self):
        self.fill()
        self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.kit["id"], {"to": "Youth band"}, "val")
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.kit["id"], {
            "missing": [self.mics[0]["id"]], "mark_missing": False, "stock": [{"item": self.xlr, "returned": 4}]}, "val")
        self.assertEqual(st, 200, b)
        a = self.item(self.mics[0]["id"])["assignment"]
        self.assertEqual((a["to"], a.get("kit")), ("Youth band", None), "still out, now on its own")
        self.assertEqual(self.req("GET", "/api/v2/shelf/stock/" + self.xlr)[2]["on_hand"], 20, "shortfall only noted")
        self.assertEqual(self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.mics[0]["id"], {}, "val")[0], 200)

        self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.kit["id"], {"to": "Youth band"}, "val")
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.kit["id"], {
            "stock": [{"item": self.xlr, "returned": 0}], "restock_location": "van"}, "val")
        self.assertEqual((st, b["code"]), (409, "insufficient_stock"))
        self.assertIn("assignment", self.item(self.kit["id"]), "nothing written")
        self.assertEqual(self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.kit["id"], {"missing": ["it-00000000"]}, "val")[0], 400)
        twice = [{"item": self.xlr, "returned": 0}, {"item": self.xlr, "returned": 0}]
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.kit["id"], {"stock": twice, "restock_location": "store"}, "val")
        self.assertEqual((st, b["code"]), (400, "bad_value"), "a stock line is reported once, so its shortfall is issued once")
        self.assertIn("assignment", self.item(self.kit["id"]))
        self.assertEqual(self.req("GET", "/api/v2/shelf/stock/" + self.xlr)[2]["on_hand"], 20)

    def test_move_archive_clone_and_my_items(self):
        self.fill()
        st, _, b = self.req("PATCH", "/api/v2/shelf/items/" + self.kit["id"], {"location": "van"})
        self.assertEqual(st, 200, b)
        self.assertEqual({self.item(m["id"])["location"] for m in self.mics}, {"van"})
        self.req("POST", "/api/v2/shelf/items/batch", {"ids": [self.kit["id"]], "set": {"location": "store"}})
        self.assertEqual({self.item(m["id"])["location"] for m in self.mics}, {"store"})
        clone = self.req("POST", "/api/v2/shelf/items/%s/clone" % self.mics[0]["id"], {"count": 1})[2]
        self.assertNotIn("kit", clone["items"][0])
        self.req("PATCH", "/api/v2/shelf/items/" + self.mics[1]["id"], {"archived": True})
        self.assertEqual(len(self.req("GET", "/api/v2/shelf/items/%s/kit" % self.kit["id"])[2]["assets"]), 3)
        self.assertNotIn("kit", self.item(self.mics[1]["id"]))

        users = requires("users")
        users.add_user("sam", "sam-password-1", role="none", inventory_role="volunteer")
        self.h["sam"] = dict(JSON_H, **basic("sam", "sam-password-1"))
        self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.kit["id"], {"to": "Sam", "user": "sam"}, "val")
        mine = self.req("GET", "/api/v2/shelf/me", user="sam")[2]["items"]
        self.assertEqual([(r["id"], r["is_kit"]) for r in mine], [(self.kit["id"], True)], "children ride with the kit")
        self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.kit["id"], {}, "val")

        self.req("PATCH", "/api/v2/shelf/items/" + self.kit["id"], {"archived": True})
        self.assertNotIn("kit", self.item(self.mics[0]["id"]))
        self.assertNotIn("kit_contents", self.item(self.kit["id"]))


if __name__ == "__main__":
    unittest.main()
