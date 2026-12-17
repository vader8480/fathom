"""Stock (SPEC FR-AIM-40..45, §4.18, §5.22): stock items, the append-only ledger, levels per location,
reversals, low stock, the reorder report, permissions and financial redaction."""

from __future__ import annotations

import unittest

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Stock(unittest.TestCase):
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
        st, _, b = self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "a", "name": "Store A"}, {"id": "b", "name": "Store B"}]})
        self.assertEqual(st, 200, b)
        st, _, b = self.req("POST", "/api/v2/shelf/vendors", {"name": "Full Compass"})
        self.vendor = b["id"]

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def make(self, **kw):
        body = dict({"sku": "XLR-25", "description": "XLR cable 25 ft", "category": "cable_bulk", "default_location": "a"}, **kw)
        st, _, b = self.req("POST", "/api/v2/shelf/stock", body, "tom")
        self.assertEqual(st, 201, b)
        return b

    def tx(self, sid, body, user="tom", want=201):
        st, _, b = self.req("POST", "/api/v2/shelf/stock/%s/tx" % sid, body, user)
        self.assertEqual(st, want, b)
        return b

    def test_receive_issue_transfer(self):
        sk = self.make()
        self.assertEqual((sk["on_hand"], sk["levels"], sk["uom"]), (0, {}, "each"))
        self.tx(sk["id"], {"type": "receive", "qty": 50, "to": "a", "ref": {"po": "PO-7"}})
        self.tx(sk["id"], {"type": "issue", "qty": 12, "issued_to": {"text": "Youth night"}})
        out = self.tx(sk["id"], {"type": "transfer", "qty": 10, "from": "a", "to": "b"})
        self.assertEqual(out["levels"], {"a": 28, "b": 10})
        _, _, item = self.req("GET", "/api/v2/shelf/stock/" + sk["id"])
        self.assertEqual((item["on_hand"], item["levels"]), (38, {"a": 28, "b": 10}))
        _, _, led = self.req("GET", "/api/v2/shelf/stock/%s/ledger" % sk["id"])
        self.assertEqual([t["type"] for t in led["transactions"]], ["transfer", "issue", "receive"])
        self.assertEqual(led["transactions"][1]["issued_to"], {"text": "Youth night"})
        self.assertEqual(led["transactions"][2]["ref"], {"po": "PO-7"})
        lines = (self.data / "inventory" / "stock-ledger.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 3, "one line per transaction, levels are never stored")
        self.assertNotIn("levels", (self.data / "inventory" / "stock.json").read_text())

    def test_refusals(self):
        sk = self.make()
        sid = sk["id"]
        self.tx(sid, {"type": "receive", "qty": 5, "to": "a"})
        err = self.tx(sid, {"type": "issue", "qty": 6, "from": "a"}, want=409)
        self.assertEqual((err["code"], err["details"]["on_hand"]), ("insufficient_stock", 5))
        self.assertEqual(self.tx(sid, {"type": "transfer", "qty": 1, "from": "a", "to": "a"}, want=400)["code"], "bad_value")
        self.assertEqual(self.tx(sid, {"type": "write_off", "qty": 1, "from": "a"}, want=400)["details"]["field"], "reason")
        self.tx(sid, {"type": "issue", "qty": 0, "from": "a"}, want=400)
        self.tx(sid, {"type": "issue", "qty": -2, "from": "a"}, want=400)
        self.tx(sid, {"type": "receive", "qty": 1, "to": "nowhere"}, want=400)
        self.tx(sid, {"type": "steal", "qty": 1}, want=400)
        self.tx(sid, {"type": "issue", "qty": 1, "from": "a"}, user="val", want=403)
        self.assertEqual(self.req("POST", "/api/v2/shelf/stock", {"sku": "xlr-25", "description": "dup"}, "tom")[0], 409, "SKUs are unique")
        self.assertEqual(self.req("POST", "/api/v2/shelf/stock", {"sku": "MIC", "description": "x", "category": "audio"}, "tom")[2]["code"],
                         "asset_category")
        self.assertEqual(self.req("POST", "/api/v2/shelf/stock", {"sku": "X1", "description": "x", "uom": "bushel"}, "tom")[0], 400)
        self.assertEqual(self.req("POST", "/api/v2/shelf/stock", {"sku": "X1", "description": "x"}, "val")[0], 403)
        self.assertEqual(self.req("DELETE", "/api/v2/shelf/stock/" + sid)[2]["code"], "in_use", "archive instead once there is a ledger")
        empty = self.make(sku="TAPE", description="Gaff tape")
        self.assertEqual(self.req("DELETE", "/api/v2/shelf/stock/" + empty["id"])[0], 204)
        self.req("PATCH", "/api/v2/shelf/stock/" + sid, {"archived": True}, "tom")
        self.assertEqual(self.tx(sid, {"type": "receive", "qty": 1}, want=409)["code"], "archived")

    def test_adjust_write_off_and_reverse(self):
        sid = self.make(uom="ft", sku="CAT6", description="Cat6 bulk")["id"]
        self.tx(sid, {"type": "receive", "qty": 1000.5, "to": "a"})
        out = self.tx(sid, {"type": "adjust", "location": "a", "counted": 990, "reason": "cycle count"})
        self.assertEqual((out["tx"]["delta"], out["tx"]["counted"], out["levels"]), (-10.5, 990, {"a": 990}))
        self.assertEqual(self.tx(sid, {"type": "adjust", "location": "a", "counted": 990, "reason": "x"}, want=409)["code"], "no_change")
        self.tx(sid, {"type": "adjust", "location": "a", "delta": 5, "counted": 3, "reason": "x"}, want=400)
        wo = self.tx(sid, {"type": "write_off", "qty": 90, "from": "a", "reason": "crushed"})
        self.assertEqual(wo["levels"], {"a": 900})
        back = self.tx(sid, {"reverses": wo["tx"]["id"], "reason": "wrong reel"})
        self.assertEqual((back["tx"]["reverses"], back["tx"]["type"], back["levels"]), (wo["tx"]["id"], "write_off", {"a": 990}))
        self.assertEqual(self.tx(sid, {"reverses": wo["tx"]["id"]}, want=409)["code"], "already_reversed")
        self.tx(sid, {"reverses": back["tx"]["id"]}, want=409)
        self.tx(sid, {"reverses": "tx-0000000000"}, want=404)
        _, _, led = self.req("GET", "/api/v2/shelf/stock/%s/ledger" % sid)
        undone = next(t for t in led["transactions"] if t["id"] == wo["tx"]["id"])
        self.assertEqual(undone["reversed_by"], back["tx"]["id"])
        rcv = next(t for t in led["transactions"] if t["type"] == "receive")
        self.tx(sid, {"type": "issue", "qty": 980, "from": "a"})
        self.assertEqual(self.tx(sid, {"reverses": rcv["id"]}, want=409)["code"], "insufficient_stock", "a reversal cannot go below zero")

    def test_low_stock_reorder_and_dashboard(self):
        xlr = self.make(reorder={"point": 10, "qty": 50}, vendor_id=self.vendor, last_unit_cost=18.5)
        aa = self.make(sku="AA", description="AA battery", category="battery", reorder={"locations": {"b": {"point": 4, "qty": 24}}})
        self.make(sku="9V", description="9V battery", category="battery")
        self.tx(xlr["id"], {"type": "receive", "qty": 12, "to": "a"})
        self.tx(aa["id"], {"type": "receive", "qty": 30, "to": "a"})
        _, _, rows = self.req("GET", "/api/v2/shelf/stock", None, "val")
        low = {s["sku"]: s["low"] for s in rows["items"]}
        self.assertEqual(low, {"9V": False, "AA": True, "XLR-25": False}, "AA is low at B (0 <= 4) though A has 30")
        self.tx(xlr["id"], {"type": "issue", "qty": 2, "from": "a"})
        _, _, dash = self.req("GET", "/api/v2/shelf/dashboard", None, "val")
        self.assertEqual(dash["counts"]["low_stock"], 2)
        st, _, rep = self.req("GET", "/api/v2/shelf/stock/reorder", None, "tom")
        self.assertEqual(st, 200)
        self.assertEqual([(g["vendor"], [i["sku"] for i in g["items"]]) for g in rep["vendors"]], [("Full Compass", ["XLR-25"]), ("", ["AA"])])
        self.assertEqual((rep["vendors"][0]["items"][0]["order_qty"], rep["vendors"][1]["items"][0]["order_qty"]), (50, 24))
        self.assertEqual(self.req("GET", "/api/v2/shelf/stock/reorder", None, "val")[0], 403, "the reorder report is financial")

    def test_financial_redaction(self):
        sid = self.make(vendor_id=self.vendor, last_unit_cost=18.5)["id"]
        self.tx(sid, {"type": "receive", "qty": 10, "to": "a", "unit_cost": 17.25}, user="ada")
        _, _, item = self.req("GET", "/api/v2/shelf/stock/" + sid, None, "tom")
        self.assertEqual(item["last_unit_cost"], 17.25, "a costed receipt updates the last unit cost")
        users = requires("users")
        users.set_inventory_role("tom", "technician")
        self.h["vic"] = dict(JSON_H, **basic("vic", "vic-password-1"))
        users.add_user("vic", "vic-password-1", role="none", inventory_role="volunteer")
        _, _, item = self.req("GET", "/api/v2/shelf/stock/" + sid, None, "vic")
        self.assertNotIn("last_unit_cost", item)
        self.assertNotIn("vendor_id", item)
        _, _, led = self.req("GET", "/api/v2/shelf/stock/%s/ledger" % sid, None, "vic")
        self.assertNotIn("unit_cost", led["transactions"][0])

    def test_locations_and_vendors_in_use(self):
        sid = self.make(vendor_id=self.vendor)["id"]
        self.tx(sid, {"type": "receive", "qty": 3, "to": "b"})
        st, _, err = self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "a", "name": "Store A"}]})
        self.assertEqual((st, err["code"], err["details"]["locations"]), (409, "in_use", ["b"]))
        self.assertEqual(self.req("DELETE", "/api/v2/shelf/vendors/" + self.vendor)[0], 409)
        self.tx(sid, {"type": "transfer", "qty": 3, "from": "b", "to": "a"})
        self.assertEqual(self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "a", "name": "Store A"}]})[0], 200)


if __name__ == "__main__":
    unittest.main()
