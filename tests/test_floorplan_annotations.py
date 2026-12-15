"""Plan annotations (FR-PLAN-18, SPEC §4.3.11, §5.7): validation, plan_svg and the HTTP routes.

The numbers shared with js/floorplan-core.js come from tests/fixtures/annotation_contract.json
(tests/js/floorplan-annotations.test.mjs reads the same file).
"""
from __future__ import annotations

import json
import re
import unittest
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
            self.assertEqual(self.codes(with_annotations(doc, GOOD)), [])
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
            doc["floorplans"][idx]["annotations"] = {"a": 1}
            self.assertIn(("error", "bad_type", "floorplans/fp-main-floor/annotations"), self.codes(doc))


class PlanSvg(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
