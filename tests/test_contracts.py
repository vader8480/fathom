"""Contracts and licences (SPEC FR-AIM-70..72, §4.24, §5.28): records, validation, asset links and coverage,
expiry windows and dashboard counts, seat use, redaction of cost and licence keys, history, and documents."""

from __future__ import annotations

import unittest
from datetime import date, timedelta

from fathom import inventory_catalog

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir, upload
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir, upload

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


class Contracts(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self.data = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        users.add_user("rory", "rory-password-1", role="none", inventory_role="read_only")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val", "rory")}
        self.desk = self.new({"name": "Console", "category": "audio"})
        self.pc = self.new({"name": "Playback PC", "category": "audio", "warranty_until": day(200)})

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def new(self, body):
        st, _, b = self.req("POST", "/api/v2/shelf/items", body)
        self.assertEqual(st, 201, b)
        return b

    def contract(self, **kw):
        body = dict({"kind": "support", "name": "Console support"}, **kw)
        st, _, b = self.req("POST", "/api/v2/shelf/contracts", body)
        self.assertEqual(st, 201, b)
        return b

    def license(self, **kw):
        body = dict({"name": "Show control"}, **kw)
        st, _, b = self.req("POST", "/api/v2/shelf/licenses", body)
        self.assertEqual(st, 201, b)
        return b

    def test_contract_create_validate_and_update(self):
        c = self.contract(start=day(-10), end=day(20), cost=1200, renewal="auto", assets=[self.desk["id"], self.desk["id"]],
                          number="SC-1", contact="support@example.com")
        self.assertRegex(c["id"], r"^ct-[a-z0-9]{8}$")
        self.assertEqual((c["status"], c["days_left"], c["assets"]), ("expiring", 20, [self.desk["id"]]))
        self.assertEqual([r["name"] for r in c["asset_rows"]], ["Console"])
        bad = [({"kind": "loan", "name": "x"}, "bad_enum"), ({"kind": "support"}, None),
               ({"kind": "lease", "name": "x", "end": "2026-13-01"}, "bad_date"),
               ({"kind": "lease", "name": "x", "start": "2026-05-01", "end": "2026-04-01"}, "bad_value"),
               ({"kind": "lease", "name": "x", "cost": -1}, "bad_value"),
               ({"kind": "lease", "name": "x", "renewal": "sometimes"}, "bad_enum"),
               ({"kind": "lease", "name": "x", "assets": ["it-00000000"]}, "bad_ref"),
               ({"kind": "lease", "name": "x", "provider_id": "vn-00000000"}, "bad_ref")]
        for body, code in bad:
            st, _, b = self.req("POST", "/api/v2/shelf/contracts", body)
            self.assertEqual(st, 400, body)
            if code:
                self.assertEqual(b["code"], code, body)
        st, _, u = self.req("PATCH", "/api/v2/shelf/contracts/" + c["id"], {"end": day(400), "assets": []})
        self.assertEqual((st, u["status"], u.get("assets")), (200, "active", None))
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/contracts/" + c["id"], {"name": "x"}, "val")[0], 403)
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/contracts/ct-00000000", {"name": "x"})[0], 404)
        self.assertEqual(self.req("GET", "/api/v2/shelf/contracts/li-00000000")[0], 404)
        self.req("PATCH", "/api/v2/shelf/contracts/" + c["id"], {"archived": True})
        self.assertEqual(self.req("GET", "/api/v2/shelf/contracts")[2]["contracts"], [])
        self.assertEqual(len(self.req("GET", "/api/v2/shelf/contracts?archived=only")[2]["contracts"]), 1)
        hist = self.req("GET", "/api/v2/shelf/contracts/" + c["id"])[2]["history"]
        self.assertEqual([e["action"] for e in hist][-1:] + [e["action"] for e in hist][:1], ["created", "updated"])

    def test_windows_filters_and_dashboard(self):
        self.contract(name="A", end=day(10))
        self.contract(name="B", end=day(45))
        self.contract(name="C", end=day(80), kind="warranty")
        self.contract(name="D", end=day(-3))
        self.contract(name="E")
        self.license(expires=day(50))
        names = lambda q: [r["name"] for r in self.req("GET", "/api/v2/shelf/contracts" + q)[2]["contracts"]]
        self.assertEqual(names(""), ["D", "A", "B", "C", "E"], "by end date, open-ended last")
        self.assertEqual(names("?within=30"), ["A"])
        self.assertEqual(names("?within=60"), ["A", "B"])
        self.assertEqual(names("?expired=1"), ["D"])
        self.assertEqual(self.req("GET", "/api/v2/shelf/contracts?within=45")[0], 400)
        rows = self.req("GET", "/api/v2/shelf/contracts")[2]["contracts"]
        self.assertEqual([r["status"] for r in rows], ["expired", "expiring", "expiring", "expiring", "open"])
        dash = self.req("GET", "/api/v2/shelf/dashboard")[2]
        self.assertEqual((dash["counts"]["contracts_expiring"], dash["counts"]["licenses_expiring"]), (3, 1))
        self.assertEqual(dash["expiring"], {"contracts": {"30": 1, "60": 2, "90": 3}, "licenses": {"30": 0, "60": 1, "90": 1}})

    def test_license_seats_key_and_redaction(self):
        li = self.license(seats=1, key="ABCD-1234", renewal_cost=99.5, expires=day(300), assets=[self.desk["id"], self.pc["id"]])
        self.assertRegex(li["id"], r"^li-[a-z0-9]{8}$")
        self.assertEqual((li["seats_used"], li["over_seats"], li["key"]), (2, True, "ABCD-1234"))
        self.assertEqual(self.req("POST", "/api/v2/shelf/licenses", {"name": "x", "seats": -1})[0], 400)
        self.assertEqual(self.req("POST", "/api/v2/shelf/licenses", {"name": "x", "seats": 1.5})[0], 400)
        self.assertEqual(self.req("POST", "/api/v2/shelf/licenses", {"name": "x"}, "val")[0], 403)
        v = self.req("GET", "/api/v2/shelf/licenses/" + li["id"], user="val")[2]
        self.assertNotIn("renewal_cost", v)
        self.assertNotIn("key", v)
        self.assertTrue(v["has_key"])
        r = self.req("GET", "/api/v2/shelf/licenses/" + li["id"], user="rory")[2]
        self.assertEqual((r["renewal_cost"], "key" in r), (99.5, False), "read-only sees money, not the key")
        self.req("PATCH", "/api/v2/shelf/licenses/" + li["id"], {"key": "NEW-KEY", "seats": 5})
        hist = self.req("GET", "/api/v2/shelf/licenses/" + li["id"])[2]["history"]
        self.assertTrue(all("ABCD" not in str(e) and "NEW-KEY" not in str(e) for e in hist), hist)
        self.assertTrue(hist[0]["key_changed"])
        c = self.contract(cost=500)
        self.assertNotIn("cost", self.req("GET", "/api/v2/shelf/contracts/" + c["id"], user="val")[2])
        self.assertNotIn("cost", self.req("GET", "/api/v2/shelf/contracts", user="val")[2]["contracts"][0])

    def test_coverage(self):
        self.contract(name="Extended warranty", kind="warranty", end=day(500), assets=[self.pc["id"]], cost=10)
        self.contract(name="Other", assets=[self.desk["id"]])
        self.license(name="OS", assets=[self.pc["id"]], key="K")
        cov = self.req("GET", "/api/v2/shelf/items/%s/coverage" % self.pc["id"], user="val")[2]
        self.assertEqual(cov["warranty_until"], day(200))
        self.assertEqual([r["name"] for r in cov["contracts"]], ["Extended warranty"])
        self.assertEqual([r["name"] for r in cov["licenses"]], ["OS"])
        self.assertNotIn("cost", cov["contracts"][0])
        self.assertNotIn("key", cov["licenses"][0])
        self.assertEqual(self.req("GET", "/api/v2/shelf/items/it-00000000/coverage")[0], 404)

    def test_provider_vendor_and_files(self):
        ven = inventory_catalog.create_record("vendors", {"name": "Full Compass"})
        c = self.contract(provider_id=ven["id"])
        self.assertEqual(c["provider_id"], ven["id"])
        st, _, raw = upload(self.app, "/api/v2/shelf/contracts/%s/files?kind=document" % c["id"],
                            [("terms.pdf", b"%PDF-1.4 terms", "application/pdf")], basic("ada", "ada-password-1"))
        self.assertEqual(st, 201, raw)
        files = self.req("GET", "/api/v2/shelf/contracts/%s/files" % c["id"], user="val")[2]["files"]
        self.assertEqual([f["name"] for f in files], ["terms.pdf"])
        li = self.license()
        st, _, _ = upload(self.app, "/api/v2/shelf/licenses/%s/files?kind=document" % li["id"],
                          [("cert.pdf", b"%PDF-1.4 cert", "application/pdf")], basic("val", "val-password-1"))
        self.assertEqual(st, 403)
        self.assertEqual(self.req("GET", "/api/v2/shelf/licenses/li-00000000/files")[0], 404)


if __name__ == "__main__":
    unittest.main()
