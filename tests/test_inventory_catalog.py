"""Inventory catalog (SPEC FR-AIM-01..04, §4.15, §5.20): the category tree with inherited fieldsets and the new
field types, picklists, settings, manufacturer / vendor / department records, their events and how the shelf
uses the edited tree."""

from __future__ import annotations

import json
import unittest

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


class SeedTree(unittest.TestCase):
    def setUp(self):
        self.A = requires("asset_types")

    def test_seed_tree_inheritance_prefixes_and_tracking(self):
        t = self.A.SEED_TREE
        self.assertEqual((t["audio"]["top"], t["audio"]["tag_prefix"], t["audio"]["tracking"]), ("av", "AV", "serialized"))
        self.assertEqual(t["audio"]["path"], "Audio / video \u203a Audio")
        keys = [f["key"] for f in t["audio"]["all_fields"]]
        self.assertEqual(keys[:2], ["firmware", "power_w"], "inherited fields come first")
        self.assertIn("dante_ip", keys)
        self.assertEqual({t[c]["tag_prefix"] for c in ("it", "nw", "av", "lighting", "cable", "tool", "other")},
                         {"IT", "NW", "AV", "LX", "CB", "TL", "GN"})
        self.assertEqual((t["lamp"]["tracking"], t["lamp"]["tag_prefix"]), ("stock", ""))
        for legacy in ("av", "lighting", "computer", "network", "mobile", "peripheral", "infrastructure", "tool", "other"):
            self.assertIn(legacy, t, "Phase-1 shelf category ids stay valid")
        self.assertIn("ram_gb", [f["key"] for f in t["computer"]["all_fields"]])

    def test_new_field_types(self):
        A = self.A
        out = A.clean_specs("audio", {"connector_types": "RJ45, XLR", "dante_ip": "10.0.0.5"})
        self.assertEqual(out, {"connector_types": ["XLR", "RJ45"], "dante_ip": "10.0.0.5"}, "multi-select keeps option order")
        self.assertEqual(A.clean_specs("lighting", {"lamp_type": "sk-0a1b2c3d"})["lamp_type"], "sk-0a1b2c3d")
        self.assertEqual(A.clean_specs("server", {"oob_ip": "fe80::1"})["oob_ip"], "fe80::1")
        for cat, bad in (("audio", {"connector_types": ["XLR", "toaster"]}), ("audio", {"dante_ip": "10.0.0.300"}),
                         ("lighting", {"lamp_type": "it-0a1b2c3d"}), ("server", {"criticality": "meh"})):
            with self.subTest(bad=bad), self.assertRaises(A.SpecError):
                A.clean_specs(cat, bad)
        mac_field = {"key": "m", "label": "M", "type": "mac"}
        self.assertEqual(A.clean_field_value(mac_field, "AABB.CCDD.EEFF"), "aa:bb:cc:dd:ee:ff")
        with self.assertRaises(A.SpecError):
            A.clean_field_value(mac_field, "nope")


class CatalogModule(unittest.TestCase):
    def setUp(self):
        self.C = requires("inventory_catalog")
        self.E = requires("inventory_store").InventoryError

    def _err(self, fn, *a, **kw):
        with self.assertRaises(self.E) as cm:
            fn(*a, **kw)
        return cm.exception

    def test_missing_file_is_the_seed(self):
        with temp_data_dir() as data:
            v = self.C.view()
            self.assertFalse((data / "inventory" / "catalog.json").exists())
            ids = [c["id"] for c in v["categories"]]
            self.assertLess(ids.index("it"), ids.index("computer"), "tree order: parent before child")
            self.assertEqual([x["label"] for x in v["picklists"]["lifecycle"]["values"]][:3], ["On order", "Available", "In service"])
            self.assertEqual(v["settings"]["tags"], {"pad": 5, "separator": "-", "auto": True})
            self.assertEqual(v["settings"]["checkout_days"], 7)

    def test_custom_category_fieldset_and_inheritance(self):
        C = self.C
        with temp_data_dir() as data:
            c = C.create_category({"id": "wireless", "label": "Wireless", "parent": "audio",
                                   "fields": [{"key": "tx_power_mw", "label": "TX power", "type": "number", "unit": "mW"},
                                              {"key": "band_plan", "label": "Band plan", "type": "select", "options": ["G50", "H50"]}]}, author="ada")
            self.assertEqual((c["path"], c["tag_prefix"], c["tracking"]), ("Audio / video \u203a Audio \u203a Wireless", "AV", "serialized"))
            self.assertEqual([f["key"] for f in c["all_fields"]][:2], ["firmware", "power_w"])
            self.assertIn("rf_band", [f["key"] for f in c["all_fields"]])
            stored = json.loads((data / "inventory" / "catalog.json").read_text())
            self.assertEqual([n["id"] for n in stored["categories"]], ["wireless"], "only changed / custom nodes are stored")
            e = self._err(C.create_category, {"id": "wireless", "label": "Again"})
            self.assertEqual((e.status, e.code), (409, "exists"))
            e = self._err(C.create_category, {"id": "x_dup", "label": "Dup", "parent": "audio", "fields": [{"key": "rf_band", "type": "text"}]})
            self.assertEqual(e.code, "field_taken", "a key defined by an ancestor cannot be redefined")
            e = self._err(C.update_category, "av", {"fields": [{"key": "firmware", "type": "text"}, {"key": "power_w", "type": "number"},
                                                               {"key": "tx_power_mw", "type": "text"}]})
            self.assertEqual(e.code, "field_taken", "a key a descendant defines cannot be added above it")
            e = self._err(C.create_category, {"id": "loop", "label": "Loop", "parent": "nope"})
            self.assertEqual(e.code, "bad_ref")
            e = self._err(C.update_category, "it", {"parent": "computer"})
            self.assertEqual(e.code, "bad_ref", "no cycles")

    def test_fields_retire_never_remove_and_types_are_fixed(self):
        C = self.C
        with temp_data_dir():
            base = [f for f in C.tree()["audio"]["fields"]]
            e = self._err(C.update_category, "audio", {"fields": base[1:]})
            self.assertEqual(e.code, "field_removed")
            changed = [dict(f) for f in base]
            changed[0]["type"] = "text" if changed[0]["type"] != "text" else "int"
            e = self._err(C.update_category, "audio", {"fields": changed})
            self.assertEqual(e.code, "field_type_change")
            retired = [dict(f, retired=True) if f["key"] == "phantom_required" else dict(f) for f in base]
            retired.append({"key": "wireless_id", "label": "Wireless ID", "type": "text"})
            c = C.update_category("audio", {"label": "Audio gear", "fields": retired}, author="ada")
            self.assertEqual(c["label"], "Audio gear")
            self.assertTrue(next(f for f in c["fields"] if f["key"] == "phantom_required").get("retired"))
            self.assertEqual(c["fields"][-1]["key"], "wireless_id")
            A = requires("asset_types")
            t = C.tree()
            kept = A.clean_specs("audio", {"rf_band": "G50"}, {"phantom_required": True}, t)
            self.assertEqual(kept["phantom_required"], True, "a retired field keeps its stored value")
            with self.assertRaises(A.SpecError):
                A.clean_specs("audio", {"phantom_required": False}, {"phantom_required": True}, t)
            self.assertNotIn("phantom_required", A.clean_specs("audio", {"phantom_required": None}, {"phantom_required": True}, t), "clearing is allowed")
            ev = [json.loads(line) for line in (C.shelf_dir() / "events.jsonl").read_text().splitlines()]
            self.assertTrue(any(x["entity"] == "category" and x["item"] == "audio" and "label" in x.get("changes", {}) for x in ev))

    def test_prefixes_and_tracking_rules(self):
        C, S = self.C, requires("shelf")
        with temp_data_dir():
            e = self._err(C.update_category, "audio", {"tag_prefix": "AU"})
            self.assertEqual(e.code, "bad_value", "children inherit the top-level prefix")
            e = self._err(C.update_category, "it", {"tag_prefix": "AV"})
            self.assertEqual(e.code, "prefix_taken")
            self.assertEqual(C.update_category("it", {"tag_prefix": "ITX"})["tag_prefix"], "ITX")
            self.assertEqual(C.tree()["server"]["tag_prefix"], "ITX")
            S.create_item({"name": "FOH desk", "category": "audio"})
            e = self._err(C.update_category, "av", {"tracking": "stock"})
            self.assertEqual((e.status, e.code), (409, "category_in_use"))
            with self.assertRaises(S.ShelfError) as cm:
                S.create_item({"name": "Gaff", "category": "tape"})
            self.assertEqual(cm.exception.code, "stock_category")
            C.update_category("tool", {"retired": True})
            with self.assertRaises(S.ShelfError) as cm:
                S.create_item({"name": "Meter", "category": "tool"})
            self.assertEqual(cm.exception.code, "retired_category")

    def test_shelf_uses_edited_fieldsets(self):
        C, S = self.C, requires("shelf")
        with temp_data_dir():
            fields = [dict(f) for f in C.tree()["video"]["fields"]] + [{"key": "sensor", "label": "Sensor", "type": "select", "options": ["1in", "s35"]}]
            C.update_category("video", {"fields": fields})
            it = S.create_item({"name": "PTZ 1", "category": "video", "specs": {"sensor": "1in", "io_types": ["NDI", "SDI"]}})
            self.assertEqual(it["specs"], {"io_types": ["SDI", "NDI"], "sensor": "1in"})
            with self.assertRaises(S.ShelfError) as cm:
                S.create_item({"name": "PTZ 2", "category": "video", "specs": {"sensor": "4/3"}})
            self.assertEqual(cm.exception.code, "bad_spec")

    def test_picklists(self):
        C = self.C
        with temp_data_dir():
            vals = C.picklist("funding_source") + [{"id": "capital_campaign", "label": "Capital campaign"}]
            out = C.set_picklist("funding_source", {"values": vals}, author="ada")
            self.assertEqual(out[-1], {"id": "capital_campaign", "label": "Capital campaign"})
            e = self._err(C.set_picklist, "funding_source", {"values": vals[1:]})
            self.assertEqual(e.code, "value_removed")
            out = C.set_picklist("funding_source", {"values": [dict(v, retired=True) if v["id"] == "grant" else v for v in vals]})
            self.assertTrue(next(v for v in out if v["id"] == "grant")["retired"])
            lc = [dict(v, label="Ready") if v["id"] == "in_stock" else v for v in C.picklist("lifecycle")]
            C.set_picklist("lifecycle", {"values": lc})
            self.assertEqual(C.lifecycle_values()[1], {"id": "in_stock", "label": "Ready"})
            e = self._err(C.set_picklist, "lifecycle", {"values": lc + [{"id": "borrowed", "label": "Borrowed"}]})
            self.assertEqual(e.code, "fixed_list")
            e = self._err(C.set_picklist, "condition", {"values": [dict(v, retired=True) for v in C.picklist("condition")]})
            self.assertEqual(e.code, "system_value")
            e = self._err(C.set_picklist, "colour", {"values": [{"id": "x"}]})
            self.assertEqual(e.status, 404)

    def test_settings(self):
        C = self.C
        with temp_data_dir():
            s = C.update_settings({"tags": {"pad": 6}, "checkout_days": 14, "currency": "cad"}, author="ada")
            self.assertEqual((s["tags"], s["checkout_days"], s["currency"]), ({"pad": 6, "separator": "-", "auto": True}, 14, "CAD"))
            for bad in ({"tags": {"pad": 2}}, {"tags": {"separator": "/"}}, {"checkout_days": 0}, {"currency": "dollars"}, {"serialize_threshold": -1}):
                with self.subTest(bad=bad):
                    self.assertEqual(self._err(C.update_settings, bad).status, 400)

    def test_records(self):
        C, S = self.C, requires("shelf")
        with temp_data_dir():
            m = C.create_record("manufacturers", {"name": "Shure", "website": "https://shure.com", "aliases": ["Shure Inc"]})
            self.assertEqual(m["id"], "shure")
            self.assertEqual(self._err(C.create_record, "manufacturers", {"name": "shure inc"}).code, "exists")
            v = C.create_record("vendors", {"name": "Full Compass", "contacts": [{"name": "Kim", "email": "kim@fc.example"}]})
            self.assertRegex(v["id"], r"^vn-[0-9a-f]{8}$")
            self.assertEqual(self._err(C.create_record, "vendors", {"name": "X", "contacts": [{"email": "nope"}]}).status, 400)
            d1 = C.create_record("departments", {"name": "Production"})
            d2 = C.create_record("departments", {"name": "Audio", "parent": d1["id"]})
            self.assertEqual(self._err(C.update_record, "departments", d1["id"], {"parent": d2["id"]}).code, "bad_ref")
            self.assertEqual(self._err(C.delete_record, "departments", d1["id"]).code, "in_use", "a child department refers to it")
            S.create_item({"name": "SM58", "manufacturer": "Shure Inc"})
            self.assertEqual(self._err(C.delete_record, "manufacturers", "shure").code, "in_use")
            C.update_record("vendors", v["id"], {"account": "C-1001"})
            C.delete_record("vendors", v["id"])
            self.assertEqual(C.records("vendors"), [])
            self.assertEqual(self._err(C.create_record, "planets", {"name": "Mars"}).status, 404)


class CatalogApi(unittest.TestCase):
    def test_routes_and_roles(self):
        app = get_app()
        users = requires("users")
        with temp_data_dir():
            users.add_user("ada", "ada-password-1", role="admin")
            users.add_user("eve", "eve-password-1", role="editor")
            ada = dict(JSON_H, **basic("ada", "ada-password-1"))
            eve = dict(JSON_H, **basic("eve", "eve-password-1"))
            st, _, b = call(app, "GET", "/api/v2/shelf/catalog", headers=eve)
            self.assertEqual(st, 200)
            self.assertIn("multi_select", jbody(b)["field_types"])
            st, _, b = call(app, "POST", "/api/v2/shelf/categories", {"id": "drones", "label": "Drones", "tag_prefix": "DR"}, eve)
            self.assertEqual(st, 403, "categories are admin only")
            st, _, b = call(app, "POST", "/api/v2/shelf/categories", {"id": "drones", "label": "Drones", "tag_prefix": "DR"}, ada)
            self.assertEqual((st, jbody(b)["tracking"], jbody(b)["tag_prefix"]), (201, "serialized", "DR"))
            st, _, b = call(app, "PATCH", "/api/v2/shelf/categories/drones", {"fields": [{"key": "flight_hours", "type": "int"}]}, ada)
            self.assertEqual((st, jbody(b)["fields"][0]["label"]), (200, "flight_hours"))
            st, _, b = call(app, "PATCH", "/api/v2/shelf/categories/nope", {"label": "X"}, ada)
            self.assertEqual(st, 404)
            st, _, b = call(app, "PUT", "/api/v2/shelf/picklists/unit_of_measure",
                            {"values": [{"id": "each", "label": "Each"}, {"id": "box"}, {"id": "roll"}, {"id": "ft"}, {"id": "pack"}, {"id": "m", "label": "Metres"}]}, ada)
            self.assertEqual((st, jbody(b)["values"][-1]["id"]), (200, "m"))
            st, _, b = call(app, "PATCH", "/api/v2/shelf/settings", {"checkout_days": 3}, ada)
            self.assertEqual((st, jbody(b)["checkout_days"]), (200, 3))
            st, _, b = call(app, "POST", "/api/v2/shelf/vendors", {"name": "B&H"}, eve)
            self.assertEqual(st, 201)
            vid = jbody(b)["id"]
            st, _, b = call(app, "PATCH", "/api/v2/shelf/vendors/" + vid, {"website": "ftp://x"}, eve)
            self.assertEqual((st, jbody(b)["code"]), (400, "bad_value"))
            st, _, _ = call(app, "DELETE", "/api/v2/shelf/vendors/" + vid, headers=eve)
            self.assertEqual(st, 204)
            st, _, b = call(app, "GET", "/api/v2/shelf", headers=eve)
            j = jbody(b)
            self.assertIn("drones", [c["id"] for c in j["categories"]])
            self.assertEqual(next(c for c in j["categories"] if c["id"] == "drones")["fields"][0]["key"], "flight_hours")
            self.assertEqual(j["lifecycles"][1]["label"], "Available")
            self.assertEqual(j["condition_labels"]["broken"], "Damaged")


if __name__ == "__main__":
    unittest.main()
