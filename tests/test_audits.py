"""Audit sessions (SPEC FR-AIM-60..63, §4.23, §5.27): the expected snapshot for a location tree, scan results,
completion (audited stamp, move here, mark missing), cancelling, one open audit per location, and the
not-audited and end-of-life statuses, tiles and setting."""

from __future__ import annotations

import unittest

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Audits(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self.data = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val")}
        self.req("PUT", "/api/v2/shelf/locations", {"locations": [
            {"id": "church", "name": "Church"}, {"id": "sanctuary", "name": "Sanctuary", "parent": "church"},
            {"id": "booth", "name": "Booth", "parent": "sanctuary"}, {"id": "office", "name": "Office"}]})
        self.mics = self.req("POST", "/api/v2/shelf/items/bulk", {"item": {"name": "SM58", "category": "audio", "location": "sanctuary"},
                                                                  "count": 3})[2]["items"]
        self.booth = self.new({"name": "Booth mic", "category": "audio", "location": "booth"})
        self.laptop = self.new({"name": "Laptop", "category": "audio", "location": "office"})
        self.kit = self.new({"name": "Wireless kit", "category": "kit", "location": "sanctuary"})
        self.child = self.new({"name": "Beltpack", "category": "audio", "location": "office"})
        self.assertEqual(self.req("PUT", "/api/v2/shelf/items/%s/kit" % self.kit["id"], {"assets": [self.child["id"]]})[0], 200)
        self.pool = self.new({"name": "Mic clips", "category": "audio", "location": "sanctuary", "quantity": 5})
        self.sku = self.req("POST", "/api/v2/shelf/stock", {"sku": "AA-BATT", "description": "AA battery"})[2]["sku"]

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def new(self, body):
        st, _, b = self.req("POST", "/api/v2/shelf/items", body)
        self.assertEqual(st, 201, b)
        return b

    def item(self, iid):
        return self.req("GET", "/api/v2/shelf/items/" + iid)[2]

    def start(self, loc="sanctuary", children=True):
        st, _, b = self.req("POST", "/api/v2/shelf/audits", {"location": loc, "include_children": children})
        self.assertEqual(st, 201, b)
        return b

    def scan(self, au, code):
        st, _, b = self.req("POST", "/api/v2/shelf/audits/%s/scan" % au, {"code": code})
        self.assertEqual(st, 200, b)
        return b["scan"]["result"]

    def test_start_snapshots_the_location_tree(self):
        v = self.start()
        ids = {r["id"] for r in v["expected"]}
        self.assertEqual(ids, {m["id"] for m in self.mics} | {self.booth["id"], self.kit["id"]}, "kit children and pools are left out")
        self.assertEqual(v["audit"]["counts"]["expected"], 5)
        st, _, b = self.req("POST", "/api/v2/shelf/audits", {"location": "sanctuary"})
        self.assertEqual((st, b["code"], b["details"]["audit"]), (409, "audit_open", v["audit"]["id"]))
        flat = self.start("booth", children=False)
        self.assertEqual([r["id"] for r in flat["expected"]], [self.booth["id"]])
        self.assertEqual(self.req("POST", "/api/v2/shelf/audits", {"location": "nowhere"})[0], 400)
        self.assertEqual(self.req("POST", "/api/v2/shelf/audits", {"location": "office"}, "val")[0], 403)
        rows = self.req("GET", "/api/v2/shelf/audits", user="val")[2]["audits"]
        self.assertEqual({r["location_name"] for r in rows}, {"Sanctuary", "Booth"})
        self.assertEqual(self.req("GET", "/api/v2/shelf/audits/au-00000000")[0], 404)

    def test_scan_results(self):
        self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.mics[2]["id"], {"to": "Sam"})
        au = self.start()["audit"]["id"]
        self.assertEqual(self.scan(au, self.mics[0]["asset_tag"].lower()), "found")
        self.assertEqual(self.scan(au, self.mics[0]["id"]), "duplicate")
        self.assertEqual(self.scan(au, "https://fathom.example/t/" + self.laptop["asset_tag"]), "unexpected")
        self.assertEqual(self.scan(au, self.child["asset_tag"]), "in_kit")
        self.assertEqual(self.scan(au, self.sku), "stock")
        self.assertEqual(self.scan(au, "NOPE-1"), "unknown")
        v = self.req("GET", "/api/v2/shelf/audits/" + au)[2]
        self.assertEqual(v["audit"]["counts"], {"expected": 5, "found": 1, "out": 1, "not_found": 3, "unexpected": 1, "unknown": 2, "scans": 6})
        status = {r["id"]: r["status"] for r in v["expected"]}
        self.assertEqual((status[self.mics[0]["id"]], status[self.mics[2]["id"]], status[self.mics[1]["id"]]), ("found", "out", "not_found"))
        self.assertEqual([r["id"] for r in v["unexpected"]], [self.laptop["id"]])
        self.assertEqual([u["code"] for u in v["unknown"]], [self.sku, "NOPE-1"])
        self.assertEqual(v["scans"][0]["code"], "NOPE-1", "newest first")
        self.assertEqual(self.req("POST", "/api/v2/shelf/audits/%s/scan" % au, {"code": ""})[0], 400)
        self.assertEqual(self.req("POST", "/api/v2/shelf/audits/%s/scan" % au, {"code": "x"}, "val")[0], 403)

    def test_complete_stamps_moves_and_marks_missing(self):
        self.req("POST", "/api/v2/shelf/items/%s/checkout" % self.mics[2]["id"], {"to": "Sam"})
        au = self.start()["audit"]["id"]
        for code in (self.mics[0]["asset_tag"], self.kit["asset_tag"], self.laptop["asset_tag"]):
            self.scan(au, code)
        url = "/api/v2/shelf/audits/%s/complete" % au
        self.assertEqual(self.req("POST", url, {"mark_missing": [self.mics[0]["id"]]})[2]["code"], "bad_ref", "found is not missing")
        self.assertEqual(self.req("POST", url, {"move": [self.booth["id"]]})[2]["code"], "bad_ref", "only unexpected items move")
        st, _, b = self.req("POST", url, {"mark_missing": [self.mics[2]["id"]]})
        self.assertEqual((st, b["code"]), (409, "checked_out"))
        st, _, v = self.req("POST", url, {"move": [self.laptop["id"]], "mark_missing": [self.mics[1]["id"]]})
        self.assertEqual(st, 200, v)
        self.assertEqual(v["audit"]["state"], "completed")
        for iid in (self.mics[0]["id"], self.kit["id"], self.laptop["id"]):
            self.assertEqual(self.item(iid)["audited"]["session"], au)
        self.assertNotIn("audited", self.item(self.booth["id"]))
        self.assertEqual(self.item(self.laptop["id"])["location"], "sanctuary")
        self.assertEqual(self.item(self.mics[1]["id"])["lifecycle"], "lost")
        self.assertEqual({r["id"]: r["status"] for r in v["expected"]}[self.mics[1]["id"]], "marked_missing")
        self.assertTrue(v["unexpected"][0]["moved"])
        hist = self.req("GET", "/api/v2/shelf/items/%s/history" % self.laptop["id"])[2]["events"]
        self.assertEqual((hist[0]["action"], hist[0]["audit"], hist[0]["changes"]["location"]), ("audited", au, ["office", "sanctuary"]))
        hist = self.req("GET", "/api/v2/shelf/items/%s/history" % self.mics[1]["id"])[2]["events"]
        self.assertEqual(hist[0]["action"], "marked_missing")
        self.assertEqual(self.req("POST", "/api/v2/shelf/audits/%s/scan" % au, {"code": "x"})[2]["code"], "audit_closed")
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/items/" + self.booth["id"], {"audited": {"at": "2030-01-01"}})[0], 200)
        self.assertNotIn("audited", self.item(self.booth["id"]), "audited is read-only")
        again = self.start()["audit"]["id"]
        st, _, b = self.req("POST", "/api/v2/shelf/audits/%s/cancel" % again)
        self.assertEqual((st, b["audit"]["state"]), (200, "cancelled"))
        self.assertEqual(self.req("POST", "/api/v2/shelf/audits/%s/cancel" % again)[0], 409)
        clone = self.req("POST", "/api/v2/shelf/items/%s/clone" % self.mics[0]["id"], {"count": 1})[2]
        self.assertNotIn("audited", (clone.get("items") or [clone])[0])

    def test_not_audited_and_end_of_life(self):
        counts = self.req("GET", "/api/v2/shelf/dashboard")[2]["counts"]
        self.assertEqual(counts["not_audited"], 6, "every single asset not in a kit; the pool and the kit child are left out")
        au = self.start()["audit"]["id"]
        self.scan(au, self.mics[0]["asset_tag"])
        self.req("POST", "/api/v2/shelf/audits/%s/complete" % au, {})
        self.assertEqual(self.req("GET", "/api/v2/shelf/dashboard")[2]["counts"]["not_audited"], 5)
        rows = self.req("GET", "/api/v2/shelf/items?f.status=not_audited&size=50")[2]["items"]
        self.assertNotIn(self.mics[0]["id"], {r["id"] for r in rows})
        self.req("PATCH", "/api/v2/shelf/items/" + self.booth["id"], {"eol_date": "2000-01-01"})
        self.req("PATCH", "/api/v2/shelf/items/" + self.laptop["id"], {"in_service_date": "2020-01-31",
                                                                         "depreciation": {"method": "straight_line", "life_months": 1}})
        self.req("PATCH", "/api/v2/shelf/items/" + self.mics[1]["id"], {"eol_date": "2999-01-01"})
        self.req("PATCH", "/api/v2/shelf/items/" + self.mics[2]["id"], {"eol_date": "2000-01-01", "lifecycle": "retired"})
        rows = self.req("GET", "/api/v2/shelf/items?f.status=eol_soon")[2]["items"]
        self.assertEqual({r["id"] for r in rows}, {self.booth["id"], self.laptop["id"]})
        self.assertEqual(self.req("GET", "/api/v2/shelf/dashboard")[2]["counts"]["eol_soon"], 2)
        st, _, b = self.req("PATCH", "/api/v2/shelf/settings", {"audit_days": 10})
        self.assertEqual((st, b["details"]["field"]), (400, "audit_days"))
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/settings", {"audit_days": 365})[0], 200)


class EndOfLife(unittest.TestCase):
    def test_computed_dates(self):
        from fathom.shelf import end_of_life
        self.assertEqual(end_of_life({"eol_date": "2030-05-01", "in_service_date": "2020-01-01"}), "2030-05-01")
        self.assertEqual(end_of_life({"in_service_date": "2020-01-31", "depreciation": {"life_months": 1}}), "2020-02-29")
        self.assertEqual(end_of_life({"purchase_date": "2021-11-15", "depreciation": {"life_months": 14}}), "2023-01-15")
        self.assertEqual(end_of_life({"purchase_date": "2021-11-15"}), "")
        self.assertEqual(end_of_life({"in_service_date": "2021-11-15", "depreciation": {"life_months": True}}), "")


if __name__ == "__main__":
    unittest.main()
