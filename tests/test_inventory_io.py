"""Inventory import and export (SPEC FR-AIM-82, 83, §4.20, §5.24): cell parsing, header suggestions, the
stdlib XLSX writer, the inspect → preview → apply flow for assets (500 rows with partial apply), stock (with
on-hand counts), locations and library models, the errors CSV, and role-redacted CSV / XLSX exports."""

from __future__ import annotations

import base64
import csv
import io
import unittest

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

from fathom import doc_import, inventory_io as io_, xlsx

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


def csv_text(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8")


class Cells(unittest.TestCase):
    def test_dates(self):
        for text, want in (("2024-03-05", "2024-03-05"), ("2024/3/5", "2024-03-05"), ("3/5/2024", "2024-03-05"), ("03-05-24", "2024-03-05"),
                           ("45356", "2024-03-05"), ("2024-03-05 00:00:00", "2024-03-05"), ("3/5/2024 9:15 AM", "2024-03-05")):
            self.assertEqual(io_.parse_date(text), want, text)
        self.assertEqual(io_.parse_date("5/3/2024", "dmy"), "2024-03-05")
        for bad in ("2024-13-01", "soon", "31/31/2024"):
            with self.assertRaises(io_.CellError):
                io_.parse_date(bad)

    def test_numbers_and_money(self):
        self.assertEqual(io_.parse_number("$1,299.50", money=True), 1299.5)
        self.assertEqual(io_.parse_number("1 299,00 kr", money=True), 129900.0)
        self.assertEqual(io_.parse_number("12"), 12.0)
        self.assertEqual(io_.parse_number("(5)"), -5.0)
        for bad in ("abc", "(5)"):
            with self.assertRaises(io_.CellError):
                io_.parse_number(bad, money=True)

    def test_suggestions_take_labels_keys_and_aliases(self):
        got = io_.suggest("assets", ["Asset Tag", "Friendly_Name", "Serial Number", "Purchase Cost", "Warranty End Date", "Location ID", "Mystery", "Channels"])
        self.assertEqual(got, {"0": "asset_tag", "1": "name", "2": "serial", "3": "cost", "4": "warranty_until", "5": "location", "7": "specs.channel_count"})
        self.assertEqual(io_.suggest("stock", ["SKU", "Item", "Qty", "Bin"]), {"0": "sku", "1": "description", "2": "on_hand", "3": "default_location"})

    def test_csv_safe_and_xlsx_round_trip(self):
        self.assertEqual(io_.csv_safe("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(io_.csv_safe("-12.5"), "-12.5")
        self.assertEqual(io_.csv_safe("@sum"), "'@sum")
        data = xlsx.workbook([{"name": "A:B", "header": ["Tag", "Cost", "Ok"], "rows": [["AV-1", 12.5, True], ["x<&>y", None, False]]}])
        sheets = doc_import.read_xlsx(data)
        self.assertEqual(sheets[0]["name"], "A B")
        self.assertEqual(sheets[0]["rows"], [["Tag", "Cost", "Ok"], ["AV-1", "12.5", "TRUE"], ["x<&>y", "", "FALSE"]])
        self.assertEqual(xlsx.col_name(0) + xlsx.col_name(25) + xlsx.col_name(26) + xlsx.col_name(701), "AZAAZZ")


class Flow(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("tec", "tec-password-1", role="viewer", inventory_role="technician")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "tec", "val")}
        self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "hq", "name": "HQ"}, {"id": "store", "name": "AV store", "parent": "hq"}]})
        self.dep = self.req("POST", "/api/v2/shelf/departments", {"name": "Worship"})[1]

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        pairs = h.items() if isinstance(h, dict) else h
        ctype = {str(k).lower(): v for k, v in pairs}.get("content-type", "")
        return st, (jbody(raw) if raw and "json" in ctype else raw)

    def upload(self, data: bytes, name="import.csv", user="ada"):
        st, out = self.req("POST", "/api/v2/shelf/import/inspect", {"name": name, "data": base64.b64encode(data).decode()}, user)
        self.assertEqual(st, 201, out)
        return out

    def test_500_assets_preview_then_partial_apply_and_errors_csv(self):
        rows = [["Asset Tag", "Name", "Category", "Location", "Serial Number", "Purchase Date", "Purchase Cost", "Status", "Department"]]
        for n in range(500):
            rows.append(["MIC-%04d" % n, "Beta 58 #%d" % n, "Audio / video > Audio", "HQ › AV store", "SN%05d" % n, "3/%d/2024" % (n % 28 + 1),
                         "$%d.00" % (100 + n), "Available", "Worship"])
        rows[10][3] = "Basement"
        rows[20][5] = "someday"
        rows[30][4] = "SN00001"
        rows[40][6] = "free"
        rows[50][2] = "Spaceships"
        up = self.upload(csv_text(rows))
        sheet = up["sheets"][0]
        self.assertEqual((sheet["rows"], sheet["header_row"], sheet["entity"]), (500, 0, "assets"))
        mapping = sheet["suggest"]["assets"]
        self.assertEqual(len(mapping), 9, mapping)
        body = {"id": up["id"], "entity": "assets", "mapping": mapping}
        st, pv = self.req("POST", "/api/v2/shelf/import/preview", body)
        self.assertEqual(st, 200, pv)
        self.assertEqual(pv["counts"], {"create": 495, "update": 0, "skip": 0, "error": 5})
        self.assertEqual(self.req("GET", "/api/v2/shelf/items?size=1")[1]["total"], 0, "preview writes nothing")
        bad = {r["row"]: r["messages"][0] for r in pv["rows"] if r["action"] == "error"}
        self.assertEqual(sorted(bad), [11, 21, 31, 41, 51])
        self.assertIn("unknown location 'Basement'", bad[11]["message"])
        self.assertEqual(bad[21]["field"], "Purchase Date")
        self.assertIn("serial", bad[31]["message"])
        self.assertIn("unknown category", bad[51]["message"])
        st, res = self.req("POST", "/api/v2/shelf/import/apply", body, user="tec")
        self.assertEqual(st, 404, "another user's upload is not theirs")
        st, res = self.req("POST", "/api/v2/shelf/import/apply", body)
        self.assertEqual((res["applied"], res["counts"]["create"]), (True, 495))
        items = self.req("GET", "/api/v2/shelf/items?size=500&q=MIC-0002")[1]["items"]
        it = next(x for x in items if x["asset_tag"] == "MIC-0002")
        self.assertEqual((it["location"], it["purchase_date"], it["cost"], it["category"], it["department"]),
                         ("store", "2024-03-03", 102.0, "audio", self.dep["id"]))
        st, errs = self.req("GET", "/api/v2/shelf/import/%s/errors.csv" % up["id"])
        lines = list(csv.reader(io.StringIO(errs.decode("utf-8-sig"))))
        self.assertEqual(lines[0][:3], ["Row", "Problem", "Asset Tag"])
        self.assertEqual([x[0] for x in lines[1:]], ["11", "21", "31", "41", "51"])
        st, again = self.req("POST", "/api/v2/shelf/import/apply", body)
        self.assertEqual(again["counts"], {"create": 0, "update": 0, "skip": 495, "error": 5}, "re-importing changes nothing")
        events = self.req("GET", "/api/v2/shelf/items/%s/history" % it["id"])[1]["events"]
        self.assertEqual([(e["action"], e.get("via")) for e in events], [("created", "import")])

    def test_export_round_trip_updates_one_asset(self):
        a = self.req("POST", "/api/v2/shelf/items", {"name": "=cmd()", "category": "audio", "location": "hq", "cost": 50})[1]
        b = self.req("POST", "/api/v2/shelf/items", {"name": "Laptop", "category": "computer", "location": "hq", "specs": {"ram_gb": 16}})[1]
        st, raw = self.req("GET", "/api/v2/shelf/export/assets.csv")
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        head = rows[0]
        self.assertIn("Cost", head)
        by_tag = {r[head.index("Asset tag")]: r for r in rows[1:]}
        self.assertEqual(by_tag[a["asset_tag"]][head.index("Name")], "'=cmd()")
        by_tag[a["asset_tag"]][head.index("Name")] = "=cmd()"
        by_tag[b["asset_tag"]][head.index("Location")] = "HQ › AV store"
        up = self.upload(csv_text([head] + list(by_tag.values())))
        mapping = up["sheets"][0]["suggest"]["assets"]
        self.assertNotIn("Checked out to", [up["sheets"][0]["columns"][int(i)]["header"] for i in mapping])
        res = self.req("POST", "/api/v2/shelf/import/apply", {"id": up["id"], "entity": "assets", "mapping": mapping})[1]
        self.assertEqual(res["counts"], {"create": 0, "update": 1, "skip": 1, "error": 0}, res["rows"])
        self.assertEqual(self.req("GET", "/api/v2/shelf/items/" + b["id"])[1]["location"], "store")
        _, x = self.req("GET", "/api/v2/shelf/export/assets.xlsx?q=laptop", user="val")
        sheet = doc_import.read_xlsx(x)[0]["rows"]
        self.assertEqual(len(sheet), 2)
        self.assertNotIn("Cost", sheet[0], "volunteers get no financial columns")
        self.assertIn("Memory", sheet[0], "spec columns carry their labels")

    def test_stock_with_counts_and_modes(self):
        up = self.upload(csv_text([["SKU", "Description", "Unit", "Bin", "Qty", "Reorder at"],
                                   ["XLR-25", "XLR cable 25 ft", "each", "store", "40", "10"],
                                   ["AA", "AA battery", "Box", "AV store", "12", ""],
                                   ["TAPE", "Gaff tape", "roll", "", "5", ""]]))
        m = up["sheets"][0]["suggest"]["stock"]
        res = self.req("POST", "/api/v2/shelf/import/apply", {"id": up["id"], "entity": "stock", "mapping": m})[1]
        self.assertEqual(res["counts"], {"create": 2, "update": 0, "skip": 0, "error": 1})
        self.assertIn("location", res["rows"][2]["messages"][0]["message"])
        items = {s["sku"]: s for s in self.req("GET", "/api/v2/shelf/stock")[1]["items"]}
        self.assertEqual((items["XLR-25"]["on_hand"], items["XLR-25"]["reorder"]["point"], items["AA"]["uom"]), (40, 10, "box"))
        up = self.upload(csv_text([["SKU", "Qty", "Bin"], ["xlr-25", "35", "store"], ["NEW-1", "3", "store"]]))
        m = up["sheets"][0]["suggest"]["stock"]
        res = self.req("POST", "/api/v2/shelf/import/apply", {"id": up["id"], "entity": "stock", "mapping": m, "mode": "update"})[1]
        self.assertEqual(res["counts"], {"create": 0, "update": 1, "skip": 0, "error": 1})
        sid = items["XLR-25"]["id"]
        self.assertEqual(self.req("GET", "/api/v2/shelf/stock/" + sid)[1]["on_hand"], 35)
        ledger = self.req("GET", "/api/v2/shelf/stock/%s/ledger" % sid)[1]["transactions"]
        self.assertEqual([t["type"] for t in ledger], ["adjust", "receive"])
        _, raw = self.req("GET", "/api/v2/shelf/export/stock.csv", user="val")
        head = raw.decode("utf-8-sig").splitlines()[0]
        self.assertIn("On hand", head)
        self.assertNotIn("Last unit cost", head)

    def test_locations_with_parents_by_name_in_any_order(self):
        up = self.upload(csv_text([["Name", "Parent", "Kind"], ["Closet A", "Chapel", "storage"], ["Chapel", "HQ", "room"],
                                   ["Loft", "Nowhere", ""], ["AV store", "", "storage"]]))
        m = up["sheets"][0]["suggest"]["locations"]
        pv = self.req("POST", "/api/v2/shelf/import/preview", {"id": up["id"], "entity": "locations", "mapping": m})[1]
        self.assertEqual(pv["counts"], {"create": 2, "update": 1, "skip": 0, "error": 1}, pv["rows"])
        self.req("POST", "/api/v2/shelf/import/apply", {"id": up["id"], "entity": "locations", "mapping": m})
        locs = {loc["id"]: loc for loc in self.req("GET", "/api/v2/shelf/dashboard")[1]["locations"]}
        self.assertEqual((locs["closet-a"]["parent"], locs["chapel"]["parent"], locs["store"]["kind"]), ("chapel", "hq", "storage"))
        self.assertNotIn("loft", locs)
        _, raw = self.req("GET", "/api/v2/shelf/export/locations.csv")
        self.assertIn("HQ \u203a Chapel \u203a Closet A", raw.decode("utf-8-sig"))

    def test_models_need_the_editor_role(self):
        sheet = [["Manufacturer", "Model", "Category", "Rack units", "Channels"], ["Acme", "Mixer 9000", "audio", "1", "4"],
                 ["Acme", "", "audio", "", ""], ["Shure", "ULXD4Q", "audio", "1", "4"]]
        up = self.upload(csv_text(sheet), user="tec")
        m = up["sheets"][0]["suggest"]["models"]
        body = {"id": up["id"], "entity": "models", "mapping": m}
        self.assertEqual(self.req("POST", "/api/v2/shelf/import/apply", body, user="tec")[0], 403)
        body["id"] = self.upload(csv_text(sheet))["id"]
        res = self.req("POST", "/api/v2/shelf/import/apply", body)[1]
        self.assertEqual(res["counts"], {"create": 1, "update": 0, "skip": 1, "error": 1}, res["rows"])
        self.assertIn("built-in", res["rows"][2]["messages"][0]["message"])
        t = self.req("GET", "/api/v2/library/acme-mixer-9000")[1]
        self.assertEqual((t["ru"], t["category"], t["specs"]["channel_count"]), (1, "audio", 4))

    def test_disposing_needs_a_manager(self):
        kept = self.req("POST", "/api/v2/shelf/items", {"name": "Old amp", "category": "audio", "location": "hq"})[1]
        sheet = [["Asset tag", "Name", "Category", "Location", "Status"],
                 [kept["asset_tag"], "Old amp", "audio", "hq", "Disposed"], ["", "Sold mic", "audio", "hq", "sold"], ["", "New mic", "audio", "hq", "Available"]]
        up = self.upload(csv_text(sheet), user="tec")
        body = {"id": up["id"], "entity": "assets", "mapping": up["sheets"][0]["suggest"]["assets"]}
        res = self.req("POST", "/api/v2/shelf/import/apply", body, user="tec")[1]
        self.assertEqual(res["counts"], {"create": 1, "update": 0, "skip": 0, "error": 2}, res["rows"])
        self.assertIn("needs a manager", res["rows"][0]["messages"][0]["message"])
        self.assertNotEqual(self.req("GET", "/api/v2/shelf/items/" + kept["id"])[1].get("lifecycle"), "disposed")
        body["id"] = self.upload(csv_text(sheet))["id"]
        res = self.req("POST", "/api/v2/shelf/import/apply", body)[1]
        self.assertEqual(res["counts"], {"create": 2, "update": 1, "skip": 0, "error": 0}, res["rows"])

    def test_financial_specs_stay_out_of_a_volunteer_export(self):
        st, cat = self.req("POST", "/api/v2/shelf/categories", {"id": "gear", "label": "Gear", "tag_prefix": "GR",
                                                                "fields": [{"key": "msrp", "label": "MSRP", "type": "number"},
                                                                           {"key": "colour", "label": "Colour", "type": "text"}]})
        self.assertEqual(st, 201, cat)
        self.req("POST", "/api/v2/shelf/items", {"name": "Case", "category": "gear", "location": "hq", "specs": {"msrp": 999, "colour": "black"}})
        head = self.req("GET", "/api/v2/shelf/export/assets.csv", user="val")[1].decode("utf-8-sig").splitlines()[0]
        self.assertIn("Colour", head)
        self.assertNotIn("MSRP", head)
        self.assertIn("MSRP", self.req("GET", "/api/v2/shelf/export/assets.csv")[1].decode("utf-8-sig").splitlines()[0])

    def test_refusals(self):
        self.assertEqual(self.req("POST", "/api/v2/shelf/import/inspect", {"name": "a.csv", "data": "eA=="}, user="val")[0], 403)
        st, err = self.req("POST", "/api/v2/shelf/import/inspect", {"name": "a.xls", "data": base64.b64encode(b"\xd0\xcf\x11\xe0junk").decode()})
        self.assertEqual((st, err["code"]), (415, "bad_file"))
        up = self.upload(b"Name\nX\n")
        for body, code in (({"id": up["id"], "entity": "people", "mapping": {"0": "name"}}, "bad_value"),
                           ({"id": up["id"], "entity": "assets", "mapping": {"0": "nope"}}, "bad_value"),
                           ({"id": up["id"], "entity": "assets", "mapping": {"0": "name", "1": "name"}}, "bad_value"),
                           ({"id": "im-0000000000", "entity": "assets", "mapping": {"0": "name"}}, "not_found")):
            st, err = self.req("POST", "/api/v2/shelf/import/preview", body)
            self.assertEqual(err["code"], code, body)
        self.assertEqual(self.req("GET", "/api/v2/shelf/import/im-0000000000/errors.csv")[0], 404)


if __name__ == "__main__":
    unittest.main()
