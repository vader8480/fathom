"""Check-out / check-in v2 (SPEC FR-AIM-30..33): person records and "me", the default due date, damaged
returns to repair with a note, the overdue grace setting and My items."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


def day(n):
    return (datetime.now(timezone.utc) + timedelta(days=n)).strftime("%Y-%m-%d")


class CheckoutV2(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        users.add_user("ro", "ro-password-1", role="none", inventory_role="read_only")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val", "ro")}
        self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "store", "name": "Store"}]})
        self.val_person = self.req("POST", "/api/v2/shelf/people", {"name": "Val Volunteer", "username": "val"})[2]["person"]
        self.sam = self.req("POST", "/api/v2/shelf/people", {"name": "Sam Borrower"})[2]["person"]
        self.items = [self.req("POST", "/api/v2/shelf/items", {"name": "Wireless mic %d" % n, "category": "audio", "location": "store"})[2]["id"]
                      for n in range(3)]

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def checkout(self, item, body, user="ada", want=200):
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkout" % item, body, user)
        self.assertEqual(st, want, b)
        return b

    def test_person_record_and_default_due(self):
        out = self.checkout(self.items[0], {"person": self.sam["id"]})
        a = out["assignment"]
        self.assertEqual((a["to"], a["person"], a["due"]), ("Sam Borrower", self.sam["id"], day(7)), "due defaults to today + checkout_days")
        self.req("PATCH", "/api/v2/shelf/settings", {"checkout_days": 3})
        a = self.checkout(self.items[1], {"to": "Front desk", "due": ""})["assignment"]
        self.assertNotIn("due", a, "an empty due means no due date")
        a = self.checkout(self.items[2], {"person": "me"}, user="val")["assignment"]
        self.assertEqual((a["person"], a["user"], a["due"]), (self.val_person["id"], "val", day(3)))
        self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.items[2], {})
        self.assertEqual(self.checkout(self.items[2], {"person": "me"}, user="ada", want=400)["code"], "no_person")
        self.assertEqual(self.checkout(self.items[2], {"person": "pe-00000000"}, want=400)["code"], "bad_ref")
        self.req("PATCH", "/api/v2/shelf/people/" + self.sam["id"], {"archived": True})
        self.assertEqual(self.checkout(self.items[2], {"person": self.sam["id"]}, want=409)["code"], "archived")
        self.checkout(self.items[2], {"person": self.val_person["id"]}, user="ro", want=403)
        _, _, hist = self.req("GET", "/api/v2/shelf/items/%s/history" % self.items[0])
        self.assertEqual(hist["events"][0]["person"], self.sam["id"])

    def test_damaged_return_goes_to_repair_with_a_note(self):
        iid = self.items[0]
        self.checkout(iid, {"person": self.sam["id"]})
        st, _, err = self.req("POST", "/api/v2/shelf/items/%s/checkin" % iid, {"damaged": True}, "val")
        self.assertEqual((st, err["details"]["field"]), (400, "note"))
        st, _, it = self.req("POST", "/api/v2/shelf/items/%s/checkin" % iid, {"damaged": True, "note": "Capsule rattles"}, "val")
        self.assertEqual(st, 200, it)
        self.assertEqual((it["condition"], it["lifecycle"], it.get("assignment")), ("broken", "in_repair", None))
        _, _, hist = self.req("GET", "/api/v2/shelf/items/%s/history" % iid)
        self.assertEqual([e["action"] for e in hist["events"][:2]], ["damage_reported", "checked_in"])
        self.assertEqual(hist["events"][0]["note"], "Capsule rattles")
        self.assertEqual(hist["events"][0]["changes"]["lifecycle"][1], "in_repair")
        other = self.items[1]
        self.checkout(other, {"to": "Sam"})
        st, _, it = self.req("POST", "/api/v2/shelf/items/%s/checkin" % other, {"condition": "broken", "note": "Cracked"})
        self.assertEqual((it["condition"], it["lifecycle"]), ("broken", "in_repair"), "condition Damaged is the same as damaged")
        self.assertEqual(self.req("POST", "/api/v2/shelf/items/%s/checkout" % other, {"to": "Sam"})[2]["code"], "not_ready")

    def test_overdue_grace_and_my_items(self):
        self.checkout(self.items[0], {"person": self.val_person["id"], "due": day(-2)})
        self.checkout(self.items[1], {"to": "Val", "user": "val", "due": day(5)})
        self.checkout(self.items[2], {"person": self.sam["id"], "due": day(-1)})
        st, _, me = self.req("GET", "/api/v2/shelf/me", None, "val")
        self.assertEqual(st, 200)
        self.assertEqual(me["person"], {"id": self.val_person["id"], "name": "Val Volunteer"})
        self.assertEqual([(r["id"], r["overdue"]) for r in me["items"]], [(self.items[0], True), (self.items[1], False)], "overdue first; not Sam's")
        _, _, dash = self.req("GET", "/api/v2/shelf/dashboard", None, "val")
        self.assertEqual((dash["counts"]["overdue"], dash["me"]["id"], dash["overdue_before"]), (2, self.val_person["id"], dash["today"]))
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/settings", {"overdue_grace_days": 91})[0], 400)
        self.req("PATCH", "/api/v2/shelf/settings", {"overdue_grace_days": 1})
        _, _, dash = self.req("GET", "/api/v2/shelf/dashboard", None, "val")
        self.assertEqual((dash["counts"]["overdue"], dash["overdue_before"]), (1, day(-1)), "one day late is within the grace")
        _, _, rows = self.req("GET", "/api/v2/shelf/items?f.status=overdue", None, "ada")
        self.assertEqual([r["id"] for r in rows["items"]], [self.items[0]])
        self.assertEqual(self.req("GET", "/api/v2/shelf/me", None, "ada")[2], {"person": None, "items": [], "username": "ada"})


if __name__ == "__main__":
    unittest.main()
