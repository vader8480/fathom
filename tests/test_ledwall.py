"""LED wall devices (SPEC §4.3.8): ``led_wall`` validation, BOM quantities from ``device.count`` and
persistence through ``POST …/changes``. The editor maths is covered by ``tests/js/ledwall-core.test.mjs``."""

from __future__ import annotations

import copy
import unittest

try:
    from _helpers import call, get_app, install_sunday, jbody, sunday_doc, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import call, get_app, install_sunday, jbody, sunday_doc, temp_data_dir

from fathom import bom, ledwall, schema

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
PANEL = {"model": "Test Panel 500", "manufacturer": "Acme", "px_w": 128, "px_h": 128, "width_mm": 500, "height_mm": 500}


def wall_device(dev_id, columns, rows, count=None, **extra):
    d = {"id": dev_id, "name": dev_id, "kind": "display", "room": "main", "manufacturer": "Acme", "model": "Test Panel 500",
         "count": columns * rows if count is None else count, "ports": [],
         "led_wall": {"panel": dict(PANEL), "columns": columns, "rows": rows}}
    d.update(extra)
    return d


def problems(dev):
    return [p for p in ledwall.led_wall_problems(dev, "devices/" + dev["id"])]


class Validation(unittest.TestCase):
    def test_valid_wall_has_no_problems(self):
        dev = wall_device("w", 12, 6)
        dev["led_wall"]["canvas"] = {"width": 3840, "height": 2160, "x": 0, "y": 64}
        self.assertEqual(problems(dev), [])
        self.assertEqual(problems({"id": "x"}), [])

    def test_bad_types_are_errors(self):
        dev = wall_device("w", 3, 2)
        dev["led_wall"].update({"columns": 0, "rows": 2.5, "canvas": {"x": -1, "width": "wide"}})
        dev["led_wall"]["panel"].update({"px_w": 5000, "width_mm": -1, "model": 7})
        del dev["led_wall"]["panel"]["px_h"]
        got = {(p["level"], p["code"], p["path"]) for p in problems(dev)}
        base = "devices/w/led_wall"
        self.assertEqual(got, {("error", "bad_type", base + "/columns"), ("error", "bad_type", base + "/rows"),
                               ("error", "bad_type", base + "/panel/px_w"), ("error", "bad_type", base + "/panel/px_h"),
                               ("error", "bad_type", base + "/panel/width_mm"), ("error", "bad_type", base + "/panel/model"),
                               ("error", "bad_type", base + "/canvas/x"), ("error", "bad_type", base + "/canvas/width")})
        self.assertEqual([p["code"] for p in problems({"id": "w", "led_wall": [1]})], ["bad_type"])

    def test_count_mismatch_warns(self):
        p = problems(wall_device("w", 4, 3, count=10))
        self.assertEqual([(x["level"], x["code"], x["path"]) for x in p], [("warning", "led_wall_count_mismatch", "devices/w/count")])
        self.assertIn("grid has 12 panels", p[0]["message"])
        no_count = wall_device("w", 2, 1)
        del no_count["count"]
        self.assertEqual([x["code"] for x in problems(no_count)], ["led_wall_count_mismatch"], "a missing count means 1")

    def test_validate_doc_reports_led_wall_problems(self):
        doc = sunday_doc()
        doc["devices"].append(wall_device("main-wall", 4, 3, count=10))
        codes = {(p["code"], p["ref"]) for p in schema.validate_doc(doc)}
        self.assertIn(("led_wall_count_mismatch", "devices/main-wall"), codes)

    def test_limits_match_js(self):
        self.assertEqual((ledwall.MAX_SIDE, ledwall.MAX_PANEL_PX, ledwall.MAX_CANVAS_PX), (200, 4096, 65535))
        self.assertEqual(ledwall.panel_count({"columns": 3, "rows": 4}), 12)
        self.assertIsNone(ledwall.panel_count({"columns": 3, "rows": 201}))


class BomQuantities(unittest.TestCase):
    def doc(self, *devices):
        d = sunday_doc()
        d["devices"] = list(devices)
        d["cables"] = []
        return d

    def line(self, result, model="Test Panel 500"):
        rows = [r for r in result["rows"] if r["model"] == model]
        self.assertEqual(len(rows), 1, result["rows"])
        return rows[0]

    def test_panels_counted_from_device_count(self):
        r = bom.bom(self.doc(wall_device("main-wall", 12, 6)))
        line = self.line(r)
        self.assertEqual((line["qty"], line["installed"], line["manufacturer"]), (72, 72, "Acme"))
        self.assertEqual(line["devices"], ["main-wall"])

    def test_walls_with_one_panel_type_sum_and_cost_is_per_panel(self):
        a = wall_device("main-wall", 12, 6, inventory={"cost": 1000})
        b = wall_device("side-wall", 2, 4, status="planned", inventory={"cost": 1000})
        line = self.line(bom.bom(self.doc(a, b)))
        self.assertEqual((line["qty"], line["installed"], line["planned"]), (80, 72, 8))
        self.assertEqual((line["unit_cost"], line["extended"]), (1000.0, 80000.0))
        self.assertEqual(self.line(bom.bom(self.doc(a, b), state="as_built"))["qty"], 72)


class Persistence(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self._ctx = temp_data_dir()
        self.data = self._ctx.__enter__()
        self.addCleanup(self._ctx.__exit__, None, None, None)
        install_sunday(self.data, "sunday-demo")

    def req(self, method, path, body=None):
        return call(self.app, method, path, body, dict(JSON_H) if body is not None else {"X-Fathom": "1"})

    def get(self):
        st, _, b = self.req("GET", "/api/v2/projects/sunday-demo")
        self.assertEqual(st, 200)
        return jbody(b)

    def test_wall_round_trips_and_feeds_the_bom(self):
        j = self.get()
        dev = wall_device("main-wall", 12, 6)
        dev["led_wall"]["canvas"] = {"width": 3840, "height": 2160, "y": 64}
        st, _, b = self.req("POST", "/api/v2/projects/sunday-demo/changes",
                            {"base_revision": j["revision"], "ops": [{"op": "put", "coll": "devices", "id": dev["id"], "value": dev}]})
        self.assertEqual(st, 200, b[:400])
        saved = [d for d in self.get()["doc"]["devices"] if d["id"] == "main-wall"][0]
        self.assertEqual(saved["led_wall"], dev["led_wall"])
        self.assertEqual(saved["count"], 72)
        st, _, b = self.req("GET", "/api/v2/projects/sunday-demo/schedules/bom")
        self.assertEqual(st, 200)
        rows = [r for r in jbody(b)["rows"] if r["model"] == "Test Panel 500"]
        self.assertEqual([r["qty"] for r in rows], [72])

    def test_malformed_wall_is_rejected(self):
        j = self.get()
        dev = wall_device("bad-wall", 2, 2)
        dev["led_wall"] = copy.deepcopy(dev["led_wall"])
        dev["led_wall"]["columns"] = "two"
        st, _, b = self.req("POST", "/api/v2/projects/sunday-demo/changes",
                            {"base_revision": j["revision"], "ops": [{"op": "put", "coll": "devices", "id": dev["id"], "value": dev}]})
        self.assertEqual(st, 422, b[:400])


if __name__ == "__main__":
    unittest.main()
