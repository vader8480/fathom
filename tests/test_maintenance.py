"""Maintenance records (SPEC FR-AIM-46, FR-AIM-50..52, §4.19): append-only records with corrections and voids,
the lamp-change automation (issue the linked lamp, reset lamp hours), repair after damage, totals, permissions
and financial redaction."""

from __future__ import annotations

import json
import unittest

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Maintenance(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self.data = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("tom", "tom-password-1", role="viewer", inventory_role="technician")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "tom", "val")}
        st, _, b = self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "store", "name": "Store"}, {"id": "stage", "name": "Stage"}]})
        self.assertEqual(st, 200, b)
        st, _, b = self.req("POST", "/api/v2/shelf/stock", {"sku": "HPL-575", "description": "HPL 575 W lamp", "category": "lamp",
                                                            "default_location": "store"}, "tom")
        self.assertEqual(st, 201, b)
        self.lamp = b["id"]
        self.req("POST", "/api/v2/shelf/stock/%s/tx" % self.lamp, {"type": "receive", "qty": 3, "to": "store"}, "tom")
        st, _, b = self.req("POST", "/api/v2/shelf/items", {"name": "Source Four", "category": "lighting", "serial": "S4-1", "location": "stage",
                                                            "specs": {"lamp_type": self.lamp, "lamp_hours": 1840}}, "tom")
        self.assertEqual(st, 201, b)
        self.fixture = b["id"]

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def log(self, body, item=None, user="tom", want=201):
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/maintenance" % (item or self.fixture), body, user)
        self.assertEqual(st, want, b)
        return b

    def on_hand(self):
        return self.req("GET", "/api/v2/shelf/stock/" + self.lamp)[2]["levels"].get("store", 0)

    def test_lamp_change_issues_the_lamp_and_resets_hours(self):
        out = self.log({"type": "lamp_change", "description": "Replaced HPL 575", "date": "2026-12-01"})
        rec = out["record"]
        self.assertEqual((rec["lamp"]["stock"], rec["lamp"]["location"], rec["lamp"]["qty"], rec["lamp"]["hours_before"]),
                         (self.lamp, "store", 1, 1840))
        self.assertEqual(self.on_hand(), 2)
        led = self.req("GET", "/api/v2/shelf/stock/%s/ledger" % self.lamp)[2]["transactions"]
        self.assertEqual((led[0]["type"], led[0]["ref"], led[0]["id"]), ("issue", {"maintenance": rec["id"]}, rec["lamp"]["tx"]))
        it = self.req("GET", "/api/v2/shelf/items/" + self.fixture)[2]
        self.assertEqual(it["specs"]["lamp_hours"], 0)
        hist = [e["action"] for e in self.req("GET", "/api/v2/shelf/items/%s/history" % self.fixture)[2]["events"]]
        self.assertEqual(hist[:2], ["maintenance_logged", "updated"])
        self.assertEqual(out["lamp"], {"field": "lamp_type", "stock": self.lamp, "hours": 0, "sku": "HPL-575"})

        voided = self.log({"supersedes": rec["id"], "void": True, "reason": "Logged on the wrong fixture"})
        self.assertEqual(voided["records"], [])
        self.assertEqual(self.on_hand(), 3, "voiding reverses the ledger line")
        self.assertEqual(self.req("GET", "/api/v2/shelf/items/" + self.fixture)[2]["specs"]["lamp_hours"], 0, "hours stay reset")

    def test_lamp_change_options_and_refusals(self):
        err = self.log({"type": "lamp_change", "description": "x", "lamp": {"qty": 4}}, want=409)
        self.assertEqual(err["code"], "insufficient_stock")
        self.assertEqual(self.on_hand(), 3)
        self.assertFalse((self.data / "inventory" / "maintenance.jsonl").exists(), "nothing written on a refusal")
        self.assertEqual(self.req("GET", "/api/v2/shelf/items/" + self.fixture)[2]["specs"]["lamp_hours"], 1840)
        out = self.log({"type": "lamp_change", "description": "Lamp from the bench spares", "issue_lamp": False})
        self.assertNotIn("tx", out["record"]["lamp"])
        self.assertEqual(self.on_hand(), 3)
        self.assertEqual(self.req("GET", "/api/v2/shelf/items/" + self.fixture)[2]["specs"]["lamp_hours"], 0)
        self.log({"type": "lamp_change", "description": "two lamps", "lamp": {"qty": 2, "location": "store"}, "reset_hours": False})
        self.assertEqual(self.on_hand(), 1)
        st, _, b = self.req("POST", "/api/v2/shelf/items", {"name": "LED par", "category": "lighting"}, "tom")
        out = self.log({"type": "lamp_change", "description": "No lamp linked"}, item=b["id"])
        self.assertNotIn("lamp", out["record"], "no link and no hours: a plain record")

    def test_corrections_and_voids_are_appended(self):
        a = self.log({"type": "repair", "description": "Fan noisy", "cost": 40, "downtime_days": 3, "date": "2026-11-02",
                      "vendor_id": "", "vendor": "Bench", "performed_by": {"text": "Tom"}})["record"]
        b = self.log({"supersedes": a["id"], "cost": 45, "description": "Fan replaced"})
        self.assertEqual(len(b["records"]), 1)
        cur = b["records"][0]
        self.assertEqual((cur["cost"], cur["description"], cur["downtime_days"], cur["vendor"], cur["versions"], cur["first"]),
                         (45, "Fan replaced", 3, "Bench", 2, a["id"]))
        err = self.log({"supersedes": a["id"], "cost": 50}, want=409)
        self.assertEqual(err["code"], "stale")
        self.log({"supersedes": "mt-00000000", "cost": 1}, want=404)
        self.log({"type": "inspection", "description": "Annual check", "date": "2026-12-05"})
        out = self.log({"supersedes": cur["id"], "void": True})
        self.assertEqual([r["type"] for r in out["records"]], ["inspection"])
        lines = (self.data / "inventory" / "maintenance.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 4, "every save is a new line")
        self.assertTrue(json.loads(lines[-1])["void"])

    def test_validation(self):
        self.assertEqual(self.log({"type": "repair"}, want=400)["details"]["field"], "description")
        self.assertEqual(self.log({"type": "oil_change", "description": "x"}, want=400)["code"], "bad_enum")
        self.assertEqual(self.log({"type": "repair", "description": "x", "date": "12/01/2026"}, want=400)["code"], "bad_date")
        self.assertEqual(self.log({"type": "repair", "description": "x", "cost": -1}, want=400)["details"]["field"], "cost")
        self.assertEqual(self.log({"type": "repair", "description": "x", "downtime_days": 1.5}, want=400)["details"]["field"], "downtime_days")
        self.assertEqual(self.log({"type": "repair", "description": "x", "vendor_id": "vn-nope"}, want=400)["code"], "bad_ref")
        self.assertEqual(self.log({"type": "repair", "description": "x", "performed_by": {"person": "pe-00000000"}}, want=400)["code"], "bad_ref")
        self.assertEqual(self.log({"type": "repair", "description": "x", "condition": "shiny"}, want=400)["code"], "bad_enum")
        self.assertEqual(self.log({"void": True}, want=400)["details"]["field"], "supersedes")
        self.log({"type": "repair", "description": "x"}, item="it-00000000", want=404)

    def test_repair_after_damage(self):
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.fixture, {"to": "Youth"}, "val")
        self.assertEqual(st, 200, b)
        st, _, b = self.req("POST", "/api/v2/shelf/items/%s/checkin" % self.fixture, {"damaged": True, "note": "Yoke bent"}, "val")
        self.assertEqual((st, b["lifecycle"], b["condition"]), (200, "in_repair", "broken"))
        view = self.req("GET", "/api/v2/shelf/items/%s/maintenance" % self.fixture, user="val")[2]
        self.assertEqual(view["damage"]["note"], "Yoke bent")
        out = self.log({"type": "repair", "description": "Yoke straightened", "back_in_service": True})
        self.assertEqual(out["damage"], {}, "a repair record answers the damage report")
        it = self.req("GET", "/api/v2/shelf/items/" + self.fixture)[2]
        self.assertEqual((it.get("lifecycle", "in_stock"), it["condition"]), ("in_stock", "good"))
        self.req("POST", "/api/v2/shelf/items/%s/damage" % self.fixture, {"note": "Lens cracked"}, "val")
        self.assertEqual(self.req("GET", "/api/v2/shelf/items/%s/maintenance" % self.fixture)[2]["damage"]["note"], "Lens cracked")

    def test_totals_permissions_and_redaction(self):
        self.log({"type": "repair", "description": "Fan", "cost": 40.5, "downtime_days": 3, "date": "2026-10-01", "vendor": "Bench"})
        self.log({"type": "repair", "description": "Board", "cost": 100, "downtime_days": 10, "date": "2026-11-01"})
        self.log({"type": "inspection", "description": "Annual", "date": "2026-12-01"})
        tot = self.req("GET", "/api/v2/shelf/items/%s/maintenance" % self.fixture, user="tom")[2]["totals"]
        self.assertEqual(tot, {"count": 3, "cost": 140.5, "downtime_days": 13, "last": {"repair": "2026-11-01", "inspection": "2026-12-01"}})
        vol = self.req("GET", "/api/v2/shelf/items/%s/maintenance" % self.fixture, user="val")[2]
        self.assertNotIn("cost", vol["totals"])
        self.assertFalse(any("cost" in r or "vendor" in r for r in vol["records"]))
        self.assertEqual([r["date"] for r in vol["records"]], ["2026-12-01", "2026-11-01", "2026-10-01"])
        self.log({"type": "repair", "description": "x"}, user="val", want=403)
        self.req("PATCH", "/api/v2/shelf/items/" + self.fixture, {"archived": True}, "tom")
        self.assertEqual(self.log({"type": "repair", "description": "x"}, want=409)["code"], "archived")


if __name__ == "__main__":
    unittest.main()
