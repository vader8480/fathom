"""Asset register (SPEC FR-AIM-08, FR-AIM-09, FR-AIM-80): asset tags from never-reused prefix sequences, create
from a model, bulk create, clone, batch changes, links to people / departments / vendors, disposal requests,
damage reports and the server-side item query."""

from __future__ import annotations

import gzip
import json
import unittest
from datetime import datetime, timedelta, timezone

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Tags(unittest.TestCase):
    def setUp(self):
        self.S = requires("shelf")
        self.C = requires("inventory_catalog")

    def test_sequences_prefixes_and_bumps(self):
        S = self.S
        with temp_data_dir():
            a = S.create_item({"name": "Mixer", "category": "audio"})
            b = S.create_item({"name": "Desk", "category": "lighting"})
            c = S.create_item({"name": "Laptop", "category": "computer"})
            self.assertEqual((a["asset_tag"], b["asset_tag"], c["asset_tag"]), ("AV-00001", "LX-00001", "IT-00001"))
            S.create_item({"name": "Old amp", "category": "audio", "asset_tag": "av-00041"})
            self.assertEqual(S.create_item({"name": "Amp", "category": "audio"})["asset_tag"], "AV-00042", "a typed tag moves the sequence")
            S.purge_item(a["id"])
            self.assertEqual(S.create_item({"name": "Amp 2", "category": "audio"})["asset_tag"], "AV-00043", "tags are never reused")
            pool = S.create_item({"name": "SM58", "category": "audio", "quantity": 12})
            self.assertNotIn("asset_tag", pool, "pools stay untagged")
            self.assertNotIn("asset_tag", S.create_item({"name": "Spare", "category": "audio", "auto_tag": False}))
            self.C.update_settings({"tags": {"pad": 3, "separator": "", "auto": True}})
            self.assertEqual(S.create_item({"name": "Amp 3", "category": "audio"})["asset_tag"], "AV044")
            self.C.update_settings({"tags": {"auto": False}})
            self.assertNotIn("asset_tag", S.create_item({"name": "Amp 4", "category": "audio"}))

    def test_create_from_model(self):
        S = self.S
        with temp_data_dir():
            it = S.create_item({"template": "shure-ulxd4d", "serial": "U-9"})
            self.assertEqual((it["manufacturer"], it["kind"], requires("asset_types").effective_category(it)), ("Shure", "wireless_rx", "av"))
            self.assertTrue(it["name"])
            own = S.create_item({"template": "shure-ulxd4d", "manufacturer": "Shure Inc", "category": "broadcast", "serial": "U-10"})
            self.assertEqual((own["manufacturer"], own["category"]), ("Shure Inc", "broadcast"), "the request's values win")
            self.assertEqual(own["asset_tag"], "AV-00002")


class Bulk(unittest.TestCase):
    def setUp(self):
        self.S = requires("shelf")

    def test_bulk_clone_and_batch(self):
        S = self.S
        with temp_data_dir():
            S.set_locations([{"id": "store", "name": "Store"}, {"id": "stage", "name": "Stage"}])
            made = S.bulk_create({"item": {"name": "Moving head", "category": "lighting", "location": "store"}, "count": 3})
            self.assertEqual([m["asset_tag"] for m in made], ["LX-00001", "LX-00002", "LX-00003"])
            ser = S.bulk_create({"item": {"name": "Beltpack", "manufacturer": "Clear-Com", "category": "audio"}, "serials": ["B1", "B2"]})
            self.assertEqual([m["serial"] for m in ser], ["B1", "B2"])
            with self.assertRaises(S.ShelfError) as cm:
                S.bulk_create({"item": {"name": "Beltpack", "manufacturer": "Clear-Com", "category": "audio"}, "serials": ["B3", "B2"]})
            self.assertEqual((cm.exception.code, cm.exception.details["index"]), ("duplicate_unit", 1))
            self.assertEqual(len(S.load()["items"]), 5, "a refused bulk create saves nothing")
            with self.assertRaises(S.ShelfError):
                S.bulk_create({"item": {"name": "X"}, "count": 501})

            twins = S.clone_item(ser[0]["id"], {"count": 2})
            self.assertEqual([t.get("serial") for t in twins], [None, None])
            self.assertEqual([t["asset_tag"] for t in twins], ["AV-00003", "AV-00004"])
            self.assertEqual(twins[0]["manufacturer"], "Clear-Com")

            spare = S.create_item({"name": "Spare head", "category": "lighting", "auto_tag": False})
            out = S.batch_update({"ids": [m["id"] for m in made] + [spare["id"]], "set": {"location": "stage"}, "assign_tags": True})
            self.assertEqual(out["updated"], 4)
            self.assertEqual(S.get_item(spare["id"])["asset_tag"], "LX-00004")
            self.assertEqual({S.get_item(m["id"])["location"] for m in made}, {"stage"})
            moved = [e for e in S.item_history(made[0]["id"], None) if e["action"] == "moved"]
            self.assertEqual(moved[0]["changes"], {"location": ["store", "stage"]})
            with self.assertRaises(S.ShelfError) as cm:
                S.batch_update({"ids": ["it-00000000"], "set": {"location": "stage"}})
            self.assertEqual(cm.exception.code, "bad_ref")
            with self.assertRaises(S.ShelfError):
                S.batch_update({"ids": [spare["id"]], "set": {"serial": "X"}})

    def test_links_to_records(self):
        S = self.S
        P = requires("people")
        C = requires("inventory_catalog")
        with temp_data_dir():
            dep = C.create_record("departments", {"name": "Media"})
            ven = C.create_record("vendors", {"name": "Full Compass"})
            sam = P.create_person({"name": "Sam"})
            it = S.create_item({"name": "Laptop", "category": "computer", "department": dep["id"], "assigned_person": sam["id"],
                                "vendor_id": ven["id"], "funding_source": "grant", "replacement_cost": 1500,
                                "depreciation": {"method": "straight_line", "life_months": 48}, "in_service_date": "2026-01-05"})
            self.assertEqual((it["department"], it["assigned_person"], it["funding_source"]), (dep["id"], sam["id"], "grant"))
            for bad in ({"department": "dp-nope"}, {"assigned_person": "pe-00000000"}, {"vendor_id": "vn-x"}, {"funding_source": "lottery"},
                        {"depreciation": {"method": "magic"}}, {"replacement_cost": -1}, {"eol_date": "soon"}):
                with self.assertRaises(S.ShelfError, msg=str(bad)):
                    S.update_item(it["id"], bad)
            P.update_person(sam["id"], {"archived": True})
            S.update_item(it["id"], {"notes": "still owned by an archived person"})
            with self.assertRaises(S.ShelfError):
                S.create_item({"name": "Laptop 2", "category": "computer", "assigned_person": sam["id"]})


class Lifecycle(unittest.TestCase):
    def test_disposal_and_damage_over_http(self):
        app = get_app()
        users = requires("users")
        with temp_data_dir():
            users.add_user("ada", "ada-password-1", role="admin")
            users.add_user("tom", "tom-password-1", role="editor")
            users.add_user("meg", "meg-password-1", role="editor", inventory_role="manager")
            users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            tom, meg, val = (dict(JSON_H, **basic(u, u + "-password-1")) for u in ("tom", "meg", "val"))
            st, _, b = call(app, "POST", "/api/v2/shelf/items", {"name": "Projector", "category": "video", "cost": 900}, tom)
            iid = jbody(b)["id"]
            st, _, b = call(app, "POST", "/api/v2/shelf/items/%s/dispose" % iid, {"method": "melted"}, tom)
            self.assertEqual((st, jbody(b)["code"]), (400, "bad_enum"))
            st, _, b = call(app, "POST", "/api/v2/shelf/items/%s/dispose" % iid, {"method": "recycled", "reason": "dead lamp board"}, tom)
            self.assertEqual((st, jbody(b)["disposal"]["state"]), (200, "requested"))
            st, _, b = call(app, "POST", "/api/v2/shelf/items/%s/dispose" % iid, {"method": "recycled"}, tom)
            self.assertEqual((st, jbody(b)["code"]), (409, "disposal_pending"))
            st, _, _ = call(app, "POST", "/api/v2/shelf/items/%s/dispose/decision" % iid, {"approve": True}, tom)
            self.assertEqual(st, 403, "technicians do not approve disposals")
            st, _, b = call(app, "PATCH", "/api/v2/shelf/items/" + iid, {"lifecycle": "disposed"}, tom)
            self.assertEqual(st, 403)
            st, _, b = call(app, "POST", "/api/v2/shelf/items/%s/dispose/decision" % iid, {"approve": True, "date": "2026-12-01"}, meg)
            self.assertEqual(st, 200, b)
            self.assertEqual((jbody(b)["lifecycle"], jbody(b)["disposal"]["state"], jbody(b)["disposal"]["date"]), ("disposed", "approved", "2026-12-01"))
            st, _, b = call(app, "GET", "/api/v2/shelf/items/%s/history" % iid, headers=meg)
            self.assertEqual([e["action"] for e in jbody(b)["events"]][:2], ["disposal_approved", "disposal_requested"])

            st, _, b = call(app, "POST", "/api/v2/shelf/items", {"name": "Mic", "category": "audio"}, tom)
            mic = jbody(b)["id"]
            call(app, "POST", "/api/v2/shelf/items/%s/dispose" % mic, {"method": "sold"}, tom)
            st, _, b = call(app, "POST", "/api/v2/shelf/items/%s/dispose/decision" % mic, {"approve": False, "note": "still works"}, meg)
            self.assertEqual((jbody(b)["disposal"]["state"], jbody(b)["lifecycle"]), ("rejected", "in_stock"))
            st, _, b = call(app, "POST", "/api/v2/shelf/items/%s/damage" % mic, {"note": "grille dented"}, val)
            self.assertEqual(st, 200, b)
            self.assertEqual((jbody(b)["condition"], jbody(b)["lifecycle"]), ("broken", "in_repair"))
            st, _, b = call(app, "GET", "/api/v2/shelf/items/%s/history" % mic, headers=meg)
            ev = jbody(b)["events"][0]
            self.assertEqual((ev["action"], ev["note"], ev["by"]), ("damage_reported", "grille dented", "val"))


class Query(unittest.TestCase):
    def test_query_filters_sort_paging_and_redaction(self):
        app = get_app()
        users = requires("users")
        S = requires("shelf")
        with temp_data_dir():
            users.add_user("ada", "ada-password-1", role="admin")
            users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            ada, val = (dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val"))
            S.set_locations([{"id": "hq", "name": "HQ"}, {"id": "booth", "name": "Booth", "parent": "hq"}, {"id": "van", "name": "Van"}])
            S.create_item({"name": "FOH console", "category": "audio", "manufacturer": "Yamaha", "location": "booth", "cost": 30000,
                           "specs": {"dante_ip": "10.1.1.20"}})
            S.create_item({"name": "Monitor console", "category": "audio", "manufacturer": "Allen & Heath", "location": "van", "cost": 9000})
            S.create_item({"name": "Wash light", "category": "lighting", "location": "hq", "cost": 400})
            lap = S.create_item({"name": "Laptop", "category": "computer", "hostname": "foh-mac"})
            S.checkout(lap["id"], {"to": "Jordan", "due": "2020-01-01"})
            S.update_item(S.create_item({"name": "Gone", "category": "audio"})["id"], {"archived": True})

            def q(qs, who=ada):
                st, h, b = call(app, "GET", "/api/v2/shelf/items?" + qs, headers=who)
                self.assertEqual(st, 200, b)
                return jbody(b)

            self.assertEqual(q("")["total"], 4)
            self.assertEqual([i["name"] for i in q("q=console")["items"]], ["FOH console", "Monitor console"])
            self.assertEqual([i["name"] for i in q("q=10.1.1.20")["items"]], ["FOH console"], "spec values are searchable")
            self.assertEqual([i["name"] for i in q("q=jordan")["items"]], ["Laptop"], "so is the borrower")
            self.assertEqual(q("f.category=av")["total"], 2, "a category includes its children")
            self.assertEqual([i["name"] for i in q("f.location=hq")["items"]], ["FOH console", "Wash light"], "a location includes its children")
            self.assertEqual([i["name"] for i in q("f.status=overdue")["items"]], ["Laptop"])
            self.assertEqual(q("f.status=checked_out")["items"][0]["status"], "checked_out")
            self.assertEqual(q("archived=only")["total"], 1)
            self.assertEqual(q("archived=1")["total"], 5)
            self.assertEqual([i["name"] for i in q("sort=-cost")["items"]][:3], ["FOH console", "Monitor console", "Wash light"])
            page = q("sort=name&size=2&page=2")
            self.assertEqual((page["total"], page["pages"], [i["name"] for i in page["items"]]), (4, 2, ["Monitor console", "Wash light"]))
            vol = q("sort=-cost", val)
            self.assertEqual(vol["sort"], "name", "volunteers cannot sort by cost")
            self.assertTrue(all("cost" not in i for i in vol["items"]))
            self.assertEqual(q("q=30000", val)["total"], 0, "search never matches financial fields")
            st, h, b = call(app, "GET", "/api/v2/shelf/items?size=500", headers=dict(ada, **{"Accept-Encoding": "gzip"}))
            if len(b) > 0 and h.get("content-encoding") == "gzip":
                self.assertEqual(json.loads(gzip.decompress(b))["total"], 4)
            st, _, b = call(app, "GET", "/api/v2/shelf/items?page=x", headers=ada)
            self.assertEqual(st, 400)
            both = q("f.location=booth|van")
            self.assertEqual(([i["name"] for i in both["items"]], both["all"]), (["FOH console", "Monitor console"], 4), "a|b matches either")
            self.assertEqual(q("f.status=overdue|in_stock")["total"], 4)

    def test_dashboard_counts(self):
        app = get_app()
        users = requires("users")
        S = requires("shelf")
        with temp_data_dir():
            users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            val = dict(JSON_H, **basic("val", "val-password-1"))
            S.set_locations([{"id": "hq", "name": "HQ"}])
            soon = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d")
            S.create_item({"name": "Projector", "category": "video", "warranty_until": soon})
            S.create_item({"name": "Old projector", "category": "video", "warranty_until": "2001-01-01"})
            S.create_item({"name": "Cable pool", "category": "cable", "quantity": 40})
            lap = S.create_item({"name": "Laptop", "category": "computer"})
            S.checkout(lap["id"], {"to": "Jordan", "due": "2020-01-01"})
            mic = S.create_item({"name": "Mic", "category": "audio"})
            S.report_damage(mic["id"], {})
            S.request_disposal(S.create_item({"name": "Dead amp", "category": "audio"})["id"], {"method": "recycled"})
            S.update_item(S.create_item({"name": "Gone", "category": "audio"})["id"], {"archived": True})
            st, _, b = call(app, "GET", "/api/v2/shelf/dashboard", headers=val)
            self.assertEqual(st, 200, b)
            d = jbody(b)
            self.assertEqual(d["counts"], {"assets": 6, "units": 45, "checked_out": 1, "overdue": 1, "disposal_requested": 1, "warranty_expiring": 1,
                                           "not_audited": 5, "eol_soon": 0, "damaged": 1, "archived": 1, "low_stock": 0,
                                           "contracts_expiring": 0, "licenses_expiring": 0})
            self.assertEqual(d["lifecycles"].get("in_repair"), 1)
            self.assertEqual([(o["name"], o["to"], o["due"]) for o in d["overdue"]], [("Laptop", "Jordan", "2020-01-01")])
            self.assertEqual((d["inventory_role"], d["projects"], [x["id"] for x in d["locations"]]), ("volunteer", False, ["hq"]))
            st, _, b = call(app, "GET", "/api/v2/shelf/items?f.status=warranty_expiring", headers=val)
            self.assertEqual([i["name"] for i in jbody(b)["items"]], ["Projector"])
            users.add_user("nobody", "nobody-password-1", role="none")
            st, _, _ = call(app, "GET", "/api/v2/shelf/dashboard", headers=dict(JSON_H, **basic("nobody", "nobody-password-1")))
            self.assertEqual(st, 403)

    def test_stable_link_opens_the_asset_page(self):
        app = get_app()
        users = requires("users")
        S = requires("shelf")
        with temp_data_dir():
            users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
            it = S.create_item({"name": "Mic", "category": "audio"})
            st, h, _ = call(app, "GET", "/shelf/" + it["id"], headers=dict(basic("val", "val-password-1"), Accept="text/html"))
            self.assertEqual((st, h["location"]), (302, "/assets#/assets/" + it["id"]))


if __name__ == "__main__":
    unittest.main()
