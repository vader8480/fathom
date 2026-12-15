"""Knox parity, second pass: duplicate project, cross-project inventory, inventory summary vs BOM,
right-angle patch wires, custom patch-table columns, clock / network tier and the new media."""
from __future__ import annotations

import copy
import json
import unittest

from _helpers import call, get_app, install_campus, install_project, jbody, sunday_doc, temp_data_dir

from fathom import assistant_draft, cables, patch, schema, vocab
from fathom.library import instantiate, load_library, validate_template
from fathom.swap import swap_plan

H = {"Content-Type": "application/json", "X-Fathom": "1"}


class Case(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self._ctx = temp_data_dir()
        self.data = self._ctx.__enter__()
        self.addCleanup(self._ctx.__exit__, None, None, None)
        install_campus(self.data, "campus")

    def req(self, method, path, body=None):
        return call(self.app, method, path, body, dict(H) if body is not None else {"X-Fathom": "1"})

    def ok(self, method, path, body=None, status=200):
        st, h, b = self.req(method, path, body)
        self.assertEqual(st, status, "%s %s -> %s %s" % (method, path, st, b[:300]))
        return jbody(b) if h.get("content-type", "").startswith("application/json") else b

    def doc(self, name="campus"):
        return self.ok("GET", "/api/v2/projects/" + name)

    def change(self, name, ops):
        rev = self.doc(name)["revision"]
        return self.ok("POST", "/api/v2/projects/%s/changes" % name, {"base_revision": rev, "ops": ops, "summary": "t"})


class DuplicateProject(Case):
    def test_copy_gets_new_codes_and_keeps_the_source(self):
        src = self.doc()["doc"]
        self.change("campus", [{"op": "root", "key": "settings", "value": {"locked": True, "locked_by": "x"}}])
        r = self.ok("POST", "/api/v2/projects/campus/duplicate", {"name": "campus-copy", "title": "Campus copy"}, status=201)
        self.assertEqual((r["name"], r["source"]), ("campus-copy", "campus"))
        copy_doc = self.doc("campus-copy")["doc"]
        self.assertEqual(copy_doc["meta"]["title"], "Campus copy")
        self.assertEqual([d["id"] for d in copy_doc["devices"]], [d["id"] for d in src["devices"]])
        self.assertEqual(len(copy_doc["cables"]), len(src["cables"]))
        self.assertFalse((copy_doc.get("settings") or {}).get("locked"), "the editing lock stays with the source")
        a = {d["id"]: d.get("short_code") for d in self.doc()["doc"]["devices"]}
        b = {d["id"]: d.get("short_code") for d in copy_doc["devices"]}
        shared = [k for k in a if a[k] and a[k] == b.get(k)]
        self.assertEqual(shared, [], "label codes are unique across projects")
        self.assertTrue(all(b.values()), "every copied device has a code")
        self.assertEqual(self.doc("campus")["doc"]["meta"].get("title"), src["meta"].get("title"))

    def test_conflict_and_bad_name(self):
        self.ok("POST", "/api/v2/projects/campus/duplicate", {"name": "campus"}, status=409)
        self.ok("POST", "/api/v2/projects/campus/duplicate", {"name": "../evil"}, status=400)
        self.ok("POST", "/api/v2/projects/nope/duplicate", {"name": "x1"}, status=404)


class CrossProjectInventory(Case):
    def test_double_booked_and_listed_twice(self):
        doc = self.doc()["doc"]
        dev = next(d for d in doc["devices"] if d.get("room") and (d.get("status") or "installed") == "installed" and not d.get("auto"))
        spare = next(d for d in doc["devices"] if d.get("status") == "spare")
        self.change("campus", [
            {"op": "merge", "coll": "devices", "id": dev["id"], "value": {"inventory": {"asset_tag": "AV-0042"}}},
            {"op": "merge", "coll": "devices", "id": spare["id"], "value": {"manufacturer": "Shure", "inventory": {"serial": "sn-9"}}},
        ])
        other = sunday_doc()
        other["devices"].append({"id": "loan", "name": "Loaned unit", "kind": "speaker", "room": other["rooms"][0]["id"], "inventory": {"asset_tag": "av-0042"}})
        other["devices"].append({"id": "loan2", "name": "Mic in store", "kind": "mic", "room": "", "status": "spare", "manufacturer": "shure", "inventory": {"serial": "SN-9"}})
        install_project(self.data, "sunday", other)
        res = self.ok("GET", "/api/v2/inventory")
        self.assertEqual(sorted(p["name"] for p in res["projects"]), ["campus", "sunday"])
        by = {c["value"]: c for c in res["conflicts"]}
        self.assertEqual(by["AV-0042"]["kind"], "double_booked")
        self.assertEqual(sorted(e["project"] for e in by["AV-0042"]["entries"]), ["campus", "sunday"])
        self.assertTrue(all(e["deployed"] for e in by["AV-0042"]["entries"]))
        sn = next(c for c in res["conflicts"] if c["match"] == "serial")
        self.assertEqual(sn["kind"], "listed_twice", "a spare listed in two projects is not double-booked")

    def test_summary_matches_bom(self):
        bom = self.ok("GET", "/api/v2/projects/campus/schedules/bom?room=*")
        inv = self.ok("GET", "/api/v2/projects/campus/schedules/inventory?room=*")
        units = sum(int(r["qty"]) for r in bom["rows"] if r["category"] != "cable")
        self.assertEqual(inv["summary"]["units"], units)
        self.assertEqual(inv["summary"]["value"], bom["totals"])
        doc = self.doc()["doc"]
        dev = next(d for d in doc["devices"] if d.get("room") and not d.get("auto") and (d.get("status") or "installed") == "installed")
        self.change("campus", [{"op": "merge", "coll": "devices", "id": dev["id"], "value": {"count": 4}}])
        bom2 = self.ok("GET", "/api/v2/projects/campus/schedules/bom?room=*")
        inv2 = self.ok("GET", "/api/v2/projects/campus/schedules/inventory?room=*")
        self.assertEqual(inv2["summary"]["units"], inv["summary"]["units"] + 3, "device.count is the quantity")
        self.assertEqual(inv2["summary"]["value"], bom2["totals"])
        self.assertEqual(inv2["summary"]["in_use"], inv["summary"]["in_use"] + 3)
        row = next(r for r in inv2["rows"] if r["id"] == dev["id"])
        self.assertEqual(row["qty"], 4)

    def test_temporary_location_in_summary(self):
        doc = self.doc()["doc"]
        loc = doc["locations"][0]["id"]
        self.change("campus", [{"op": "merge", "coll": "locations", "id": loc, "value": {"temporary": True, "due": "2026-12-04"}}])
        inv = self.ok("GET", "/api/v2/projects/campus/schedules/inventory?room=*")
        entry = next(e for e in inv["summary"]["locations"] if e["id"] == loc)
        self.assertEqual((entry["temporary"], entry["due"]), (True, "2026-12-04"))


class PatchExtras(Case):
    def test_patch_svg_right_angle_wires(self):
        curves = self.ok("GET", "/api/v2/projects/campus/rooms/main/patch.svg").decode()
        angles = self.ok("GET", "/api/v2/projects/campus/rooms/main/patch.svg?wires=angles").decode()
        self.assertIn(" C ", curves)
        self.assertNotIn(" C ", angles)
        self.ok("GET", "/api/v2/projects/campus/rooms/main/patch.svg?wires=zigzag", status=400)

    def test_custom_columns_in_patch_csv(self):
        doc = self.doc()["doc"]
        base = self.ok("GET", "/api/v2/projects/campus/schedules/patch?format=csv&room=main").decode()
        dev = next(d for d in doc["devices"] if any(p.get("dir") == "in" for p in d.get("ports") or []))
        port = next(p for p in dev["ports"] if p.get("dir") == "in")
        ports = copy.deepcopy(dev["ports"])
        for p in ports:
            if p["id"] == port["id"]:
                p["fields"] = {"mic": "SM58"}
        self.change("campus", [
            {"op": "root", "key": "settings", "value": {"patch_columns": {"in": [{"id": "mic", "label": "Mic"}], "out": [{"id": "stand", "label": "Stand"}]}}},
            {"op": "merge", "coll": "devices", "id": dev["id"], "value": {"ports": ports}},
        ])
        text = self.ok("GET", "/api/v2/projects/campus/schedules/patch?format=csv&room=*").decode()
        head = text.split("\r\n")[0]
        self.assertTrue(head.endswith(",Source,Mic (in),Stand (out)"), head)
        hit = [ln for ln in text.split("\r\n") if ln.endswith(",SM58,")]
        self.assertEqual(len(hit), 1, "the value shows once, in the input column")
        self.assertNotIn("Mic (in)", base, "no custom columns, no change")
        doc2 = self.doc()["doc"]
        cols = patch.custom_columns(doc2)
        self.assertEqual(cols["in"], [{"id": "mic", "label": "Mic"}])
        sched = self.ok("GET", "/api/v2/projects/campus/schedules/patch?room=*")
        self.assertFalse(any(k.startswith("_") for r in sched["rows"] for k in r), "private keys stay out of the JSON schedule")


class ModelFields(Case):
    def test_clock_tier_and_media_validate(self):
        self.assertIn("optocore", vocab.MEDIA)
        self.assertIn("ultranet", vocab.MEDIA)
        doc = self.doc()["doc"]
        dev = doc["devices"][0]["id"]
        self.change("campus", [{"op": "merge", "coll": "devices", "id": dev, "value": {
            "clock": {"role": "leader", "source": "internal", "sample_rate": 48000}, "network_tier": "core"}}])
        d = next(x for x in self.doc()["doc"]["devices"] if x["id"] == dev)
        self.assertEqual(d["clock"]["role"], "leader")
        self.assertEqual(d["network_tier"], "core")
        rev = self.doc()["revision"]
        st, _, b = self.req("POST", "/api/v2/projects/campus/changes", {"base_revision": rev, "summary": "t", "ops": [
            {"op": "merge", "coll": "devices", "id": dev, "value": {"network_tier": ["edge"]}}]})
        self.assertIn(st, (400, 409, 422), b[:300])
        self.assertIn(b"network_tier", b)
        self.assertIn("clock_roles", vocab.as_dict())


class UltranetTemplates(unittest.TestCase):
    """The Behringer ULTRANET ports use the ultranet medium everywhere: library, swap, cable tags, drafting."""
    IDS = ("behringer-s16", "behringer-x32-rack", "behringer-x32-compact")

    def test_library_templates_use_the_medium(self):
        lib = load_library(refresh=True)
        for tid in self.IDS:
            with self.subTest(tid=tid):
                t = lib[tid]
                self.assertEqual(validate_template(t), [])
                g = [p for p in t["ports"] if p.get("group") == "ULTRANET"]
                self.assertEqual([(p["medium"], p["connector"], p["dir"]) for p in g], [("ultranet", vocab.MEDIA["ultranet"]["connector"], "out")])
                self.assertNotIn("is 'other'", t.get("notes", ""))
                dev = instantiate(t, device_id="d1")
                self.assertTrue([p for p in dev["ports"] if p["medium"] == "ultranet"])

    def _doc(self):
        lib = load_library()
        doc = schema.new_doc("U")
        doc["settings"]["short_codes"] = False
        doc["venues"] = [{"id": "v", "name": "V"}]
        doc["rooms"] = [{"id": "main", "name": "Main", "venue": "v"}]
        x32 = instantiate(lib["behringer-x32-rack"], device_id="x32", name="X32", room="main")
        pm = {"id": "p16", "name": "P16-M", "kind": "other", "room": "main", "ports": [{"id": "in", "name": "ULTRANET In", "dir": "in", "medium": "ultranet"}]}
        out = next(p["id"] for p in x32["ports"] if p["medium"] == "ultranet")
        doc["devices"] = [x32, pm]
        doc["cables"] = [{"id": "u1", "from": {"device": "x32", "port": out}, "to": {"device": "p16", "port": "in"}, "medium": "ultranet"}]
        return schema.normalize(doc), out

    def test_swap_keeps_the_ultranet_run(self):
        doc, out = self._doc()
        self.assertEqual([p for p in schema.validate_doc(doc) if p["level"] == "error"], [])
        plan = swap_plan(doc, "x32", "behringer-x32-compact")
        self.assertTrue(plan["applicable"], plan["rows"])
        r = next(x for x in plan["rows"] if x.get("old") == out or x.get("port") == out or x.get("id") == out)
        self.assertEqual((r["action"], r["medium"]), ("map", "ultranet"))
        after = schema.apply_ops(doc, plan["ops"])[0]
        cab = next(c for c in after["cables"] if c["id"] == "u1")
        port = next(p for p in next(d for d in after["devices"] if d["id"] == "x32")["ports"] if p["id"] == cab["from"]["port"])
        self.assertEqual((cab["medium"], port["medium"]), ("ultranet", "ultranet"))

    def test_cable_tag_and_label_short(self):
        doc, _ = self._doc()
        self.assertEqual(cables.render_tag("{M}-{n:03}", doc["cables"][0], doc, 1), "ULTRA-001")

    def test_draft_never_links_ultranet_to_another_medium(self):
        lib = load_library()
        doc, _ = self._doc()
        r = assistant_draft.draft(doc, "X32 Rack with an S16 stage box", "main")
        adds = {c["name"]: c for c in r["changes"] if c["action"] == "add_device"}
        s16 = next(c for c in adds.values() if c.get("template") == "behringer-s16")
        self.assertTrue([p for p in lib["behringer-s16"]["ports"] if p["medium"] == "ultranet"])
        self.assertTrue(s16)
        links = [c for c in r["changes"] if c["action"] == "connect"]
        self.assertIn(("S16", "aes50"), [(c["from"]["device"], c["medium"]) for c in links])
        self.assertFalse([c for c in links if c["medium"] in ("ultranet", "other")], "both ULTRANET ports are outputs: never linked to each other")


if __name__ == "__main__":
    unittest.main()
