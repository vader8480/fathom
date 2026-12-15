"""Plan annotations (FR-PLAN-18, SPEC §4.3.11, §5.7): validation, plan_svg and the HTTP routes.

The numbers shared with js/floorplan-core.js come from tests/fixtures/annotation_contract.json
(tests/js/floorplan-annotations.test.mjs reads the same file).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

try:
    from _helpers import FIXTURES, call, get_app, install_campus, jbody, png_bytes, requires, temp_data_dir, upload
except ImportError:  # pragma: no cover
    from tests._helpers import FIXTURES, call, get_app, install_campus, jbody, png_bytes, requires, temp_data_dir, upload

CONTRACT = json.loads((FIXTURES / "annotation_contract.json").read_text(encoding="utf-8"))
NS = {"s": "http://www.w3.org/2000/svg"}
CSRF = {"X-Fathom": "1"}

GOOD = [
    {"id": "an-00000001", "type": "text", "x": 0.1, "y": 0.1, "w": 0.3, "text": "FOH <riser> & co", "size": "l", "color": "#1b1f2a"},
    {"id": "an-00000002", "type": "note", "x": 0.5, "y": 0.1, "w": 0.2, "h": 0.1, "text": "Check the snake before Sunday please", "size": "m", "color": "#f7d154"},
    {"id": "an-00000003", "type": "box", "x": 0.2, "y": 0.5, "w": 0.2, "h": 0.2, "color": "#e5484d", "stroke": "thick", "fill": True},
    {"id": "an-00000004", "type": "circle", "x": 0.6, "y": 0.6, "w": 0.1, "h": 0.1, "color": "#3e8ef7", "stroke": "thin"},
    {"id": "an-00000005", "type": "draw", "points": [[0.1, 0.9], [0.2, 0.8], [0.3, 0.85]], "color": "#30a46c", "stroke": "medium"},
]
SHAPES = [
    {"id": "an-00000011", "type": "triangle", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.25, "color": "#e5484d", "stroke": "medium", "rotation": 90, "fill": True},
    {"id": "an-00000012", "type": "halfcircle", "x": 0.5, "y": 0.2, "w": 0.2, "h": 0.1, "color": "#3e8ef7", "stroke": "thin"},
    {"id": "an-00000013", "type": "polygon", "points": [[0.1, 0.1], [0.5, 0.125], [0.333, 0.6]], "color": "#30a46c", "stroke": "thick"},
]


def campus_doc(tmp):
    pdir = install_campus(tmp)
    return json.loads((pdir / "project.json").read_text(encoding="utf-8")), pdir


def with_annotations(doc, anns, fp_id="fp-main-floor"):
    for f in doc["floorplans"]:
        if f["id"] == fp_id:
            f["annotations"] = anns
    return doc


class Contract(unittest.TestCase):
    def test_python_constants_match_the_fixture(self):
        schema = requires("schema")
        self.assertEqual(list(schema.ANNOTATION_TYPES), CONTRACT["types"])
        self.assertEqual(schema.ANNOTATION_TEXT_SIZES, CONTRACT["text_sizes"])
        self.assertEqual(schema.ANNOTATION_STROKES, CONTRACT["strokes"])
        self.assertEqual(schema.ANNOTATION_NOTE_COLOR, CONTRACT["note_color"])
        self.assertEqual(schema.ANNOTATION_MARK_COLOR, CONTRACT["mark_color"])
        for c in CONTRACT["colors"]:
            self.assertRegex(c, r"^#[0-9a-f]{6}$")
        self.assertEqual(list(schema.ANNOTATION_ROTATIONS), CONTRACT["rotations"])
        self.assertEqual([schema.GRID_MIN, schema.GRID_MAX], CONTRACT["grid_bounds"])

    def test_shape_paths_match_the_fixture(self):
        floorplan = requires("floorplan")
        w, h = CONTRACT["shape_paths"]["plan"]
        for c in CONTRACT["shape_paths"]["cases"]:
            self.assertEqual(floorplan.shape_path(c["annotation"], w, h), c["d"], c["annotation"])

    def test_json_schema_lists_annotations(self):
        schema = requires("schema")
        fp = schema.JSON_SCHEMA["properties"]["floorplans"]["items"]["properties"]
        ann = fp["annotations"]["items"]
        self.assertEqual(ann["properties"]["type"]["enum"], CONTRACT["types"])
        self.assertEqual(sorted(ann["required"]), ["id", "type"])


class Validation(unittest.TestCase):
    def codes(self, doc):
        schema = requires("schema")
        return [(p["level"], p["code"], p["path"]) for p in schema.validate_doc(doc) if "/annotations" in p.get("path", "")]

    def test_good_annotations_are_clean(self):
        with temp_data_dir() as tmp:
            doc, _ = campus_doc(tmp)
            self.assertEqual(self.codes(with_annotations(doc, GOOD + SHAPES)), [])
            del doc["floorplans"][0]["annotations"]
            self.assertEqual(self.codes(doc), [], "no annotations key is fine")

    def test_bad_annotations(self):
        bad = [
            {"id": "an-1", "type": "arrow"},
            {"id": "an-1", "type": "note", "x": "a"},
            {"type": "text", "text": "no id"},
            {"id": "an-2", "type": "draw", "points": [[0.1, 0.1]]},
            {"id": "an-3", "type": "box", "x": 1.4, "y": 0, "w": 0.1, "h": 0.1, "color": "red", "fill": "yes", "stroke": "huge"},
            {"id": "an-4", "type": "image", "x": 0, "y": 0, "w": 0.1, "h": 0.1},
            {"id": "an-5", "type": "image", "x": 0, "y": 0, "w": 0.1, "h": 0.1, "attachment": "att-nope"},
            {"id": "an-6", "type": "text", "x": 0, "y": 0, "size": "huge", "text": 3},
            "nope",
            {"id": "an-7", "type": "polygon", "points": [[0.1, 0.1], [0.2, 0.2]]},
            {"id": "an-8", "type": "triangle", "x": 0, "y": 0, "w": 0.1, "h": 0.1, "rotation": 45},
        ]
        with temp_data_dir() as tmp:
            doc, _ = campus_doc(tmp)
            got = self.codes(with_annotations(doc, bad))
            idx = [i for i, f in enumerate(doc["floorplans"]) if f["id"] == "fp-main-floor"][0]
            base = "floorplans/fp-main-floor/annotations/"

            def has(level, code, tail):
                self.assertIn((level, code, base + tail), got, "%s %s at %s in %s" % (level, code, tail, got))
            has("error", "bad_enum", "0/type")
            has("error", "bad_type", "1/x")
            has("error", "duplicate_id", "1/id")
            has("error", "missing_field", "2/id")
            has("error", "annotation_bad_points", "3/points")
            has("warning", "annotation_out_of_bounds", "4/x")
            has("error", "bad_type", "4/color")
            has("error", "bad_type", "4/fill")
            has("error", "bad_enum", "4/stroke")
            has("error", "missing_field", "5/attachment")
            has("warning", "dangling_ref", "6/attachment")
            has("error", "bad_enum", "7/size")
            has("error", "bad_type", "7/text")
            has("error", "bad_type", "8")
            has("error", "annotation_bad_points", "9/points")
            has("error", "bad_enum", "10/rotation")
            doc["floorplans"][idx]["annotations"] = {"a": 1}
            self.assertIn(("error", "bad_type", "floorplans/fp-main-floor/annotations"), self.codes(doc))


class Grid(unittest.TestCase):
    def codes(self, doc):
        schema = requires("schema")
        return [(p["level"], p["code"], p["path"]) for p in schema.validate_doc(doc) if "/grid" in p.get("path", "")]

    def test_grid_validation(self):
        with temp_data_dir() as tmp:
            doc, _ = campus_doc(tmp)
            fp = doc["floorplans"][0]
            for good in (None, {"size": 1, "unit": "ft"}, {"size": 0.5, "unit": "m"}):
                fp["grid"] = good
                self.assertEqual(self.codes(doc), [], good)
            base = "floorplans/%s/grid" % fp["id"]
            fp["grid"] = {"size": 0, "unit": "yd"}
            got = self.codes(doc)
            self.assertIn(("error", "bad_enum", base + "/unit"), got)
            self.assertIn(("error", "bad_type", base + "/size"), got)
            fp["grid"] = "1ft"
            self.assertIn(("error", "bad_type", base), self.codes(doc))

    def test_plan_svg_draws_the_grid_through_the_calibration(self):
        floorplan = requires("floorplan")
        with temp_data_dir() as tmp:
            doc, pdir = campus_doc(tmp)
            fp = [f for f in doc["floorplans"] if f["id"] == "fp-main-floor"][0]
            self.assertNotIn('class="grid"', floorplan.plan_svg(doc, "fp-main-floor", pdir))
            fp["grid"] = {"size": 1, "unit": "ft"}
            root = ET.fromstring(floorplan.plan_svg(doc, "fp-main-floor", pdir))
            grid = root.find("s:g[@class='grid']", NS)
            self.assertIsNotNone(grid)
            self.assertEqual(grid.get("data-grid"), "1 ft")
            kids = list(root)
            self.assertLess(kids.index(grid), kids.index(root.find("s:g[@class='markers']", NS)), "the grid sits under the markers")
            # 10 m between x = 0.0192 and 0.3397 of 2080 px -> 66.66 px/m -> 1 ft = 20.32 px
            pat = grid.find("s:defs/s:pattern", NS)
            w = float(fp["image"]["width"])
            px_per_m = (0.3397 - 0.0192) * w / 10.0
            self.assertAlmostEqual(float(pat.get("width")), 0.3048 * px_per_m, places=1)
            self.assertAlmostEqual(float(pat.get("x")), (0.0192 * w) % (0.3048 * px_per_m), places=1)
            legend = root.find(".//s:text[@class='grid-legend']", NS)
            self.assertEqual(legend.text, "Grid: 1 ft")
            self.assertNotIn('class="grid"', floorplan.plan_svg(doc, "fp-main-floor", pdir, grid=False))
            fp["grid"] = {"size": 1, "unit": "m"}
            pat = ET.fromstring(floorplan.plan_svg(doc, "fp-main-floor", pdir)).find(".//s:pattern", NS)
            self.assertAlmostEqual(float(pat.get("width")), px_per_m, places=1)
            fp["calibration"] = None
            self.assertNotIn('class="grid"', floorplan.plan_svg(doc, "fp-main-floor", pdir), "no calibration, no grid")


class PlanSvg(unittest.TestCase):
    def test_triangle_half_circle_and_polygon_paths(self):
        floorplan = requires("floorplan")
        with temp_data_dir() as tmp:
            doc, pdir = campus_doc(tmp)
            fp = [f for f in doc["floorplans"] if f["id"] == "fp-main-floor"][0]
            w, h = float(fp["image"]["width"]), float(fp["image"]["height"])
            root = ET.fromstring(floorplan.plan_svg(with_annotations(doc, SHAPES), "fp-main-floor", pdir))
            g = {x.get("data-annotation"): x for x in root.findall("s:g[@class='annotations']/s:g", NS)}
            for a in SHAPES:
                path = g[a["id"]].find("s:path", NS)
                self.assertEqual(path.get("d"), floorplan.shape_path(a, w, h))
                self.assertEqual(path.get("stroke"), a["color"])
            self.assertEqual(g["an-00000011"].find("s:path", NS).get("fill"), "#e5484d", "filled triangle")
            self.assertEqual(g["an-00000012"].find("s:path", NS).get("fill"), "none")
            self.assertIn(" A ", g["an-00000012"].find("s:path", NS).get("d"))

    def test_layer_order_shapes_text_and_toggle(self):
        floorplan = requires("floorplan")
        with temp_data_dir() as tmp:
            doc, pdir = campus_doc(tmp)
            fp = [f for f in doc["floorplans"] if f["id"] == "fp-main-floor"][0]
            w, h = float(fp["image"]["width"]), float(fp["image"]["height"])
            anns = GOOD + [{"id": "an-00000006", "type": "image", "x": 0.4, "y": 0.4, "w": 0.1, "h": 0.1, "attachment": "att-missing"}]
            svg = floorplan.plan_svg(with_annotations(doc, anns), "fp-main-floor", pdir)
            root = ET.fromstring(svg)
            layer = root.find("s:g[@class='annotations']", NS)
            self.assertIsNotNone(layer)
            kids = list(root)
            self.assertLess(kids.index(layer), kids.index(root.find("s:g[@class='markers']", NS)), "annotations sit under the markers")
            order = [g.get("data-type") for g in layer.findall("s:g", NS)]
            self.assertEqual(order, ["image", "box", "circle", "draw", "text", "note"], "images, then shapes, then text")
            g = {x.get("data-annotation"): x for x in layer.findall("s:g", NS)}
            base = min(w, h)
            rect = g["an-00000003"].find("s:rect", NS)
            self.assertAlmostEqual(float(rect.get("x")), 0.2 * w, places=1)
            self.assertAlmostEqual(float(rect.get("stroke-width")), CONTRACT["strokes"]["thick"] * base, places=1)
            self.assertEqual(rect.get("fill"), "#e5484d")
            self.assertEqual(g["an-00000004"].find("s:ellipse", NS).get("fill"), "none")
            self.assertEqual(len(g["an-00000005"].find("s:polyline", NS).get("points").split()), 3)
            text = g["an-00000001"].find("s:text", NS)
            self.assertEqual("".join(text.itertext()), "FOH <riser> & co", "text is escaped")
            self.assertAlmostEqual(float(text.get("font-size")), CONTRACT["text_sizes"]["l"] * base, places=1)
            self.assertEqual(text.get("stroke"), "#ffffff", "dark text gets a light halo")
            note = g["an-00000002"]
            self.assertEqual(note.find("s:rect", NS).get("fill"), "#f7d154")
            self.assertEqual(note.find("s:text", NS).get("fill"), "#1b1f2a", "dark ink on a yellow note")
            self.assertGreater(len(note.findall("s:text/s:tspan", NS)), 1, "long notes wrap")
            self.assertEqual(g["an-00000006"].find("s:rect", NS).get("stroke-dasharray") is not None, True, "missing image: dashed placeholder")
            bare = floorplan.plan_svg(doc, "fp-main-floor", pdir, annotations=False)
            self.assertNotIn('class="annotations"', bare)
            del fp["annotations"]
            self.assertNotIn('class="annotations"', floorplan.plan_svg(doc, "fp-main-floor", pdir))


class Routes(unittest.TestCase):
    def test_changes_export_and_file_in_use(self):
        with temp_data_dir() as tmp:
            install_campus(tmp, "campus")
            app = get_app()
            st, _, body = upload(app, "/api/v2/projects/campus/files?kind=photo", [("photo.png", png_bytes(8, 4), "image/png")])
            self.assertEqual(st, 201, body)
            att = jbody(body)["attachments"][0]
            st, _, body = call(app, "GET", "/api/v2/projects/campus")
            rev = jbody(body)["revision"]
            anns = GOOD + [{"id": "an-00000006", "type": "image", "x": 0.4, "y": 0.4, "w": 0.2, "h": 0.1, "attachment": att["id"]}]
            ops = [{"op": "merge", "coll": "floorplans", "id": "fp-main-floor", "value": {"annotations": anns}}]
            st, _, body = call(app, "POST", "/api/v2/projects/campus/changes", {"base_revision": rev, "ops": ops, "summary": "Annotated"}, CSRF)
            self.assertEqual(st, 200, body)
            st, _, body = call(app, "GET", "/api/v2/projects/campus")
            saved = [f for f in jbody(body)["doc"]["floorplans"] if f["id"] == "fp-main-floor"][0]
            self.assertEqual(saved["annotations"], anns, "the merge op stores the list as sent")
            st, _, body = call(app, "GET", "/api/v2/projects/campus/floorplans/fp-main-floor.svg")
            self.assertEqual(st, 200)
            svg = body.decode("utf-8")
            self.assertIn('class="annotations"', svg)
            self.assertIn("data:image/png;base64,", svg)
            self.assertEqual(len(re.findall(r"data-annotation=", svg)), 6)
            for off in ("0", "false"):
                st, _, body = call(app, "GET", "/api/v2/projects/campus/floorplans/fp-main-floor.svg?annotations=" + off)
                self.assertNotIn('class="annotations"', body.decode("utf-8"))
            st, _, body = call(app, "DELETE", "/api/v2/projects/campus/files/" + att["id"], None, CSRF)
            self.assertEqual(st, 409, body)
            self.assertIn("in_use", body.decode("utf-8"))

    def test_grid_change_and_export_toggle(self):
        with temp_data_dir() as tmp:
            install_campus(tmp, "campus")
            app = get_app()
            st, _, body = call(app, "GET", "/api/v2/projects/campus")
            rev = jbody(body)["revision"]
            ops = [{"op": "merge", "coll": "floorplans", "id": "fp-main-floor", "value": {"grid": {"size": 1, "unit": "ft"}}}]
            st, _, body = call(app, "POST", "/api/v2/projects/campus/changes", {"base_revision": rev, "ops": ops, "summary": "Grid"}, CSRF)
            self.assertEqual(st, 200, body)
            st, _, body = call(app, "GET", "/api/v2/projects/campus/floorplans/fp-main-floor.svg")
            self.assertIn('data-grid="1 ft"', body.decode("utf-8"))
            st, _, body = call(app, "GET", "/api/v2/projects/campus/floorplans/fp-main-floor.svg?grid=0")
            self.assertNotIn('class="grid"', body.decode("utf-8"))
            rev = jbody(call(app, "GET", "/api/v2/projects/campus")[2])["revision"]
            ops = [{"op": "merge", "coll": "floorplans", "id": "fp-main-floor", "value": {"grid": None}}]
            st, _, body = call(app, "POST", "/api/v2/projects/campus/changes", {"base_revision": rev, "ops": ops, "summary": "No grid"}, CSRF)
            self.assertEqual(st, 200, body)
            st, _, body = call(app, "GET", "/api/v2/projects/campus/floorplans/fp-main-floor.svg")
            self.assertNotIn('class="grid"', body.decode("utf-8"))


class SchedulePdf(unittest.TestCase):
    def test_bad_requests_and_labels(self):
        with temp_data_dir() as tmp:
            install_campus(tmp, "campus")
            app = get_app()
            st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/cables?format=docx")
            self.assertEqual(st, 400)
            self.assertIn("pdf", body.decode("utf-8"))
            st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/labels?format=pdf")
            self.assertEqual(st, 400, body)

    def test_without_chrome_get_and_head_answer_chrome_missing(self):
        raster = requires("raster")
        with temp_data_dir() as tmp, mock.patch.object(raster, "available", return_value=False):
            install_campus(tmp, "campus")
            app = get_app()
            for kind in ("cables", "inventory", "bom"):
                st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/%s?format=pdf" % kind)
                self.assertEqual((st, json.loads(body)["code"]), (400, "chrome_missing"), kind)
                st, _, _ = call(app, "HEAD", "/api/v2/projects/campus/schedules/%s?format=pdf" % kind)
                self.assertEqual(st, 400, "the HEAD probe sees the same answer: " + kind)
                st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/%s?format=csv" % kind)
                self.assertEqual(st, 200, "CSV still works without Chrome")

    def test_inventory_schedule_pdf_has_quantities(self):
        raster = requires("raster")
        if not raster.available():
            raise unittest.SkipTest("Chrome not available for PDF rendering")
        pdftotext = shutil.which("pdftotext")
        if not pdftotext:
            raise unittest.SkipTest("pdftotext not installed")
        with temp_data_dir() as tmp:
            install_campus(tmp, "campus")
            st, h, body = call(get_app(), "GET", "/api/v2/projects/campus/schedules/inventory?format=pdf")
            self.assertEqual(st, 200, body[:200])
            self.assertIn("campus-inventory.pdf", h.get("content-disposition", ""))
            text = subprocess.run([pdftotext, "-layout", "-", "-"], input=body, capture_output=True, check=True).stdout.decode("utf-8")
            header = next(line for line in text.splitlines() if line.split()[:2] == ["id", "name"])
            self.assertEqual(header.split()[-1], "qty", "26 columns fit the page: the last (device.count) is not cut off")
            self.assertIn("short_c", text)

    def test_cable_schedule_pdf_carries_lengths(self):
        raster = requires("raster")
        if not raster.available():
            raise unittest.SkipTest("Chrome not available for PDF rendering")
        with temp_data_dir() as tmp:
            install_campus(tmp, "campus")
            app = get_app()
            st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/cables?format=pdf&paper=letter")
            self.assertEqual(st, 200, body[:200])
            self.assertTrue(body.startswith(b"%PDF"))
            st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/cables?format=pdf&paper=B5")
            self.assertEqual(st, 400)
            st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/cables?format=pdf&orientation=sideways")
            self.assertEqual(st, 400)
            pdftotext = shutil.which("pdftotext")
            if pdftotext:
                st, _, body = call(app, "GET", "/api/v2/projects/campus/schedules/cables?format=pdf")
                text = subprocess.run([pdftotext, "-layout", "-", "-"], input=body, capture_output=True, check=True).stdout.decode("utf-8")
                self.assertIn("Length", text)
                self.assertIn("Est.", text)


if __name__ == "__main__":
    unittest.main()
