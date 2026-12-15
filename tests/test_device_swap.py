"""Device swap / re-template (fathom.swap, FR-LIB-09): port mapping by id / name / group / type,
compatibility checks, unresolved connections, identity and wiring kept, references re-pointed,
scenes, racks, and the HTTP endpoints (preview, apply, 409, lock, undo)."""

from __future__ import annotations

import copy
import json
import unittest

try:
    from _helpers import call, get_app, install_campus, install_project, jbody, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import call, get_app, install_campus, install_project, jbody, temp_data_dir

from fathom import history, project, schema
from fathom.library import expand_port_groups
from fathom.swap import SwapError, swap_plan

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}

TPL_A = {"id": "acme-mx8", "manufacturer": "Acme", "model": "MX8", "name": "Acme MX8", "kind": "console", "ru": 1, "dante": True,
         "ports": [{"group": "Mic In", "dir": "in", "medium": "analog", "connector": "XLR3F", "count": 4},
                   {"group": "Line Out", "dir": "out", "medium": "analog", "connector": "XLR3M", "count": 2},
                   {"group": "Dante", "dir": "io", "medium": "dante", "channels": 64},
                   {"group": "Ethernet", "dir": "io", "medium": "network"}]}
TPL_B = {"id": "acme-mx16", "manufacturer": "Acme", "model": "MX16", "name": "Acme MX16", "kind": "console", "ru": 2,
         "ports": [{"group": "Mic In", "dir": "in", "medium": "analog", "connector": "XLR3F", "count": 8},
                   {"group": "Main Out", "dir": "out", "medium": "analog", "connector": "XLR3M", "names": ["L", "R"]},
                   {"group": "Network", "dir": "io", "medium": "network"},
                   {"group": "HDMI Out", "dir": "out", "medium": "hdmi"},
                   {"group": "SDI In", "dir": "in", "medium": "sdi"}]}


def _doc() -> dict:
    d = schema.new_doc("Swap")
    d["settings"]["short_codes"] = False
    d["venues"] = [{"id": "v", "name": "Venue"}]
    d["rooms"] = [{"id": "main", "name": "Main", "venue": "v"}]
    d["racks"] = [{"id": "rk", "name": "Rack", "units": 6}]
    d["templates"] = [dict(TPL_A, source="project"), dict(TPL_B, source="project")]
    ports = expand_port_groups(copy.deepcopy(TPL_A["ports"]))
    for p in ports:
        if p["id"] == "mic-in-1":
            p["label"] = "Kick"
        if p["id"] == "line-out-2":
            p["note"] = "spare to the lobby"
        if p["id"] == "mic-in-4":
            p["label"] = "Spare"
    d["devices"] = [
        {"id": "mx", "name": "FOH desk", "kind": "console", "room": "main", "template": "acme-mx8", "manufacturer": "Acme", "model": "MX8",
         "dante": True, "status": "installed", "tags": ["foh"], "note": "Keep me.", "short_code": "ABCD2345",
         "inventory": {"serial": "SN-1", "asset_tag": "A-1"}, "patch": {"x": 40, "y": 80},
         "rack": {"id": "rk", "u": 1, "height": 1, "face": "front"}, "weight_kg": 9.5,
         "interfaces": [{"id": "primary", "port": "ethernet", "ip": "10.0.0.5", "switch": "sw", "switch_port": "p2"}],
         "channels": [{"id": "in-1", "kind": "input", "index": 1, "name": "CH 1"}],
         "channel_links": [{"from": {"port": "dante", "ch": 1}, "to": {"channel": "in-1"}, "kind": "input_patch"}],
         "ports": ports},
        {"id": "mic", "name": "Mic", "kind": "mic", "room": "main", "ports": [{"id": "out", "name": "Out", "dir": "out", "medium": "analog"}]},
        {"id": "spk", "name": "Speaker", "kind": "speaker", "room": "main", "ports": [{"id": "in", "name": "In", "dir": "in", "medium": "analog"}]},
        {"id": "sw", "name": "Switch", "kind": "switch", "room": "main", "ports": [
            {"id": "p1", "name": "Port 1", "dir": "io", "medium": "dante"}, {"id": "p2", "name": "Port 2", "dir": "io", "medium": "network"}]},
        {"id": "dsp", "name": "DSP", "kind": "processor", "room": "main", "ports": [],
         "interfaces": [{"id": "ctl", "ip": "10.0.0.9", "switch": "mx", "switch_port": "ethernet"}]},
        {"id": "amp", "name": "Amp", "kind": "amp", "room": "main", "rack": {"id": "rk", "u": 2, "height": 1, "face": "front"}, "ports": []},
    ]
    d["cables"] = [
        {"id": "c1", "tag": "A-001", "from": {"device": "mic", "port": "out"}, "to": {"device": "mx", "port": "mic-in-1"}, "medium": "analog"},
        {"id": "c2", "tag": "A-002", "from": {"device": "mx", "port": "line-out-1"}, "to": {"device": "spk", "port": "in"}, "medium": "analog", "length_m": 15},
        {"id": "c3", "tag": "D-001", "from": {"device": "mx", "port": "dante"}, "to": {"device": "sw", "port": "p1"}, "medium": "dante"},
        {"id": "c4", "tag": "N-001", "from": {"device": "mx", "port": "ethernet"}, "to": {"device": "sw", "port": "p2"}, "medium": "network"},
    ]
    return schema.normalize(d)


def row(plan, port):
    return next(r for r in plan["rows"] if r["port"] == port)


def apply(doc, plan):
    return schema.apply_ops(doc, plan["ops"])[0]


def dev(doc, did):
    return next(d for d in doc["devices"] if d["id"] == did)


def cable(doc, cid):
    return next((c for c in doc["cables"] if c["id"] == cid), None)


class Matching(unittest.TestCase):
    def test_auto_mapping_by_id_name_group_type(self):
        plan = swap_plan(_doc(), "mx", "acme-mx16")
        self.assertEqual((row(plan, "mic-in-1")["to"], row(plan, "mic-in-1")["match"]), ("mic-in-1", "id"))
        self.assertEqual((row(plan, "line-out-1")["to"], row(plan, "line-out-1")["match"]), ("main-out-l", "type"))
        self.assertEqual((row(plan, "line-out-2")["to"], row(plan, "line-out-2")["match"]), ("main-out-r", "type"))
        self.assertEqual((row(plan, "ethernet")["to"], row(plan, "ethernet")["match"]), ("network", "type"))
        self.assertEqual(row(plan, "dante")["status"], "unresolved")
        self.assertEqual(plan["unresolved"], ["dante"])
        self.assertFalse(plan["applicable"])
        self.assertEqual(plan["ops"], [], "no ops while a connection waits for a decision")

    def test_swapping_an_led_wall_keeps_the_panel_count_and_drops_the_wall(self):
        doc = _doc()
        doc["templates"].append({"id": "tv", "manufacturer": "Acme", "model": "TV65", "kind": "display", "source": "project",
                                 "ports": [{"group": "HDMI In", "dir": "in", "medium": "hdmi"}]})
        doc["devices"].append({"id": "wall", "name": "Wall", "kind": "display", "room": "main", "count": 72, "manufacturer": "Acme",
                               "model": "P2.6", "ports": [],
                               "led_wall": {"columns": 12, "rows": 6, "panel": {"model": "P2.6", "px_w": 128, "px_h": 128}}})
        doc = schema.normalize(doc)
        plan = swap_plan(doc, "wall", "tv")
        self.assertTrue(plan["applicable"])
        self.assertIn("the LED wall settings are removed; the quantity (72) is kept", plan["warnings"])
        after = dev(apply(doc, plan), "wall")
        self.assertEqual((after["count"], after["model"]), (72, "TV65"))
        self.assertNotIn("led_wall", after)
        self.assertFalse([p for p in schema.validate_doc(apply(doc, plan)) if p.get("code") == "led_wall_count_mismatch"])

    def test_name_and_group_passes(self):
        doc = _doc()
        t = copy.deepcopy(TPL_B)
        t["id"] = "named"
        t["ports"] = [{"group": "Mic", "dir": "in", "medium": "analog", "names": ["In 1", "X"]},
                      {"group": "Line Out", "dir": "out", "medium": "analog", "names": ["A", "B"]}]
        doc["templates"].append(dict(t, source="project"))
        # rename the old port ids so the id pass cannot match
        mx = dev(doc, "mx")
        for p in mx["ports"]:
            p["id"] = "old-" + p["id"]
        for c in doc["cables"]:
            for end in ("from", "to"):
                if c[end]["device"] == "mx":
                    c[end]["port"] = "old-" + c[end]["port"]
        mx["interfaces"][0]["port"] = "old-ethernet"
        plan = swap_plan(doc, "mx", "named", {"old-dante": "drop", "old-ethernet": "drop"})
        self.assertEqual((row(plan, "old-mic-in-1")["to"], row(plan, "old-mic-in-1")["match"]), ("mic-in-1", "name"))
        self.assertEqual((row(plan, "old-line-out-1")["to"], row(plan, "old-line-out-1")["match"]), ("line-out-a", "group"))

    def test_type_pass_keeps_the_number(self):
        doc = _doc()
        doc["cables"].append({"id": "c5", "from": {"device": "mic", "port": "out"}, "to": {"device": "mx", "port": "mic-in-3"}, "medium": "analog"})
        t = copy.deepcopy(TPL_B)
        t["id"] = "renamed-ins"
        t["ports"][0] = {"group": "Input", "dir": "in", "medium": "analog", "count": 8}
        doc["templates"].append(dict(t, source="project"))
        plan = swap_plan(doc, "mx", "renamed-ins", {"dante": "keep"})
        self.assertEqual(row(plan, "mic-in-3")["to"], "input-3")
        self.assertEqual(row(plan, "mic-in-1")["to"], "input-1")

    def test_cabled_ports_win_the_loose_passes(self):
        doc = _doc()
        t = copy.deepcopy(TPL_B)
        t["id"] = "one-out"
        t["ports"][1] = {"group": "Out", "dir": "out", "medium": "analog", "start": 2, "count": 1}
        doc["templates"].append(dict(t, source="project"))
        plan = swap_plan(doc, "mx", "one-out", {"dante": "keep"})
        self.assertEqual(row(plan, "line-out-1")["to"], "out-2", "the cabled line out 1 gets the only output, not the spare line out 2")
        self.assertEqual(row(plan, "line-out-2")["status"], "dropped")


class Resolution(unittest.TestCase):
    def test_keep_old_port(self):
        doc = _doc()
        plan = swap_plan(doc, "mx", "acme-mx16", {"dante": "keep"})
        self.assertTrue(plan["applicable"])
        new = apply(doc, plan)
        mx = dev(new, "mx")
        dante = next(p for p in mx["ports"] if p["id"] == "dante")
        self.assertEqual(dante["origin"], "user")
        self.assertEqual(cable(new, "c3")["from"], {"device": "mx", "port": "dante"})
        self.assertEqual(mx["channel_links"][0]["from"], {"port": "dante", "ch": 1})
        self.assertEqual(plan["counts"]["kept"], 1)

    def test_drop_deletes_cables_explicitly(self):
        doc = _doc()
        plan = swap_plan(doc, "mx", "acme-mx16", {"dante": "drop"})
        self.assertTrue(plan["applicable"])
        self.assertEqual(row(plan, "dante")["status"], "removed")
        self.assertIn("cables_deleted", [i["code"] for i in row(plan, "dante")["issues"]])
        self.assertIn({"op": "del", "coll": "cables", "id": "c3"}, plan["ops"])
        self.assertEqual(plan["counts"]["cables_removed"], 1)
        new = apply(doc, plan)
        self.assertIsNone(cable(new, "c3"))
        self.assertEqual(dev(new, "mx")["channel_links"][0]["from"], {"text": "Dante"}, "a channel link on a dropped port keeps the port name as text")

    def test_manual_mapping_and_duplicate_target(self):
        doc = _doc()
        plan = swap_plan(doc, "mx", "acme-mx16", {"dante": "network", "ethernet": "keep"})
        self.assertEqual((row(plan, "dante")["to"], row(plan, "dante")["match"]), ("network", "manual"))
        self.assertTrue({"medium_mismatch", "medium_incompatible"} & {i["code"] for i in row(plan, "dante")["issues"]})
        plan = swap_plan(doc, "mx", "acme-mx16", {"dante": "network", "ethernet": "network"})
        self.assertFalse(plan["applicable"])
        self.assertIn("duplicate_target", [i["code"] for i in row(plan, "ethernet")["issues"]])

    def test_bad_direction_blocks(self):
        doc = _doc()
        plan = swap_plan(doc, "mx", "acme-mx16", {"line-out-1": "sdi-in", "dante": "keep"})
        r = row(plan, "line-out-1")
        self.assertEqual(r["status"], "error")
        self.assertIn("bad_direction", [i["code"] for i in r["issues"]])
        self.assertFalse(plan["applicable"])
        self.assertEqual(plan["errors"], ["line-out-1"])

    def test_medium_check_against_the_far_end(self):
        doc = _doc()
        plan = swap_plan(doc, "mx", "acme-mx16", {"line-out-1": "hdmi-out", "dante": "keep"})
        r = row(plan, "line-out-1")
        self.assertEqual(r["status"], "warn")
        self.assertIn("medium_mismatch", [i["code"] for i in r["issues"]], "analog and HDMI share audio: a converter, not a break")
        self.assertTrue(plan["applicable"], "a medium warning does not block")
        doc["templates"][1]["ports"].append({"group": "DMX Out", "dir": "out", "medium": "dmx"})
        plan = swap_plan(doc, "mx", "acme-mx16", {"line-out-1": "dmx-out", "dante": "keep"})
        self.assertIn("medium_incompatible", [i["code"] for i in row(plan, "line-out-1")["issues"]])

    def test_bad_mapping_values(self):
        with self.assertRaises(SwapError) as e:
            swap_plan(_doc(), "mx", "acme-mx16", {"nope": "keep"})
        self.assertEqual(e.exception.code, "bad_mapping")
        with self.assertRaises(SwapError) as e:
            swap_plan(_doc(), "mx", "acme-mx16", {"dante": "not-a-port"})
        self.assertEqual(e.exception.code, "bad_mapping")
        with self.assertRaises(SwapError) as e:
            swap_plan(_doc(), "nope", "acme-mx16")
        self.assertEqual(e.exception.code, "not_found")
        with self.assertRaises(SwapError) as e:
            swap_plan(_doc(), "mx", "no-such-template")
        self.assertEqual(e.exception.code, "template_not_found")


class Preservation(unittest.TestCase):
    def setUp(self):
        self.doc = _doc()
        self.plan = swap_plan(self.doc, "mx", "acme-mx16", {"dante": "keep"})
        self.new = apply(self.doc, self.plan)
        self.mx = dev(self.new, "mx")

    def test_identity_and_metadata_kept(self):
        old = dev(self.doc, "mx")
        for k in ("id", "name", "room", "status", "tags", "note", "short_code", "inventory", "patch", "channels"):
            self.assertEqual(self.mx.get(k), old.get(k), k)
        self.assertEqual(self.mx["weight_kg"], 9.5)
        self.assertEqual((self.mx["template"], self.mx["model"]), ("acme-mx16", "MX16"))
        self.assertNotIn("dante", self.mx, "the Dante flag came from the old template")
        for label in ("name", "inventory", "short code", "notes", "interfaces", "rack placement"):
            self.assertIn(label, self.plan["kept"])
        fields = {c["field"] for c in self.plan["changes"]}
        self.assertTrue({"template", "model", "dante"} <= fields)
        self.assertTrue(any("weight" in w for w in self.plan["warnings"]))

    def test_ports_labels_and_cables_follow(self):
        ports = {p["id"]: p for p in self.mx["ports"]}
        self.assertEqual(ports["mic-in-1"]["label"], "Kick")
        self.assertEqual(ports["main-out-r"]["note"], "spare to the lobby")
        self.assertEqual(ports["mic-in-4"]["label"], "Spare")
        self.assertEqual(len([p for p in self.mx["ports"] if p.get("origin") == "template"]), 13)
        self.assertEqual(cable(self.new, "c1")["to"], {"device": "mx", "port": "mic-in-1"})
        c2 = cable(self.new, "c2")
        self.assertEqual(c2["from"], {"device": "mx", "port": "main-out-l"})
        self.assertEqual((c2["tag"], c2["length_m"]), ("A-002", 15), "cable metadata kept")
        self.assertEqual(cable(self.new, "c4")["from"], {"device": "mx", "port": "network"})
        self.assertEqual(self.plan["counts"]["cables_moved"], 2)

    def test_references_re_pointed(self):
        self.assertEqual(self.mx["interfaces"][0]["port"], "network")
        self.assertEqual(self.mx["interfaces"][0]["switch_port"], "p2", "the far switch port is not ours")
        self.assertEqual(dev(self.new, "dsp")["interfaces"][0]["switch_port"], "network")

    def test_no_new_validation_errors(self):
        before = {(p["code"], p["ref"]) for p in schema.validate_doc(self.doc) if p["level"] == "error"}
        after = {(p["code"], p["ref"]) for p in schema.validate_doc(self.new) if p["level"] == "error"}
        self.assertEqual(after - before, set())
        warn_after = {(p["code"], p["ref"]) for p in schema.validate_doc(self.new) if p["code"] in ("dangling_port", "bad_direction")}
        self.assertEqual(warn_after, set())

    def test_rack_height_follows_the_template_and_warns_on_overlap(self):
        self.assertEqual(self.mx["rack"]["height"], 2)
        self.assertEqual(self.mx["rack"]["u"], 1)
        self.assertTrue(any("overlaps" in w for w in self.plan["warnings"]))

    def test_lost_labels_are_reported(self):
        doc = _doc()
        t = copy.deepcopy(TPL_B)
        t["id"] = "small"
        t["ports"][0]["count"] = 2
        doc["templates"].append(dict(t, source="project"))
        plan = swap_plan(doc, "mx", "small", {"dante": "keep"})
        r = row(plan, "mic-in-4")
        self.assertEqual(r["status"], "dropped")
        self.assertIn("lost", [i["code"] for i in r["issues"]])
        self.assertIn("Spare", " ".join(i["text"] for i in r["issues"]))

    def test_explicit_routing_is_remapped(self):
        doc = _doc()
        dev(doc, "mx")["routing"] = {"mode": "explicit", "map": [["mic-in-1", "line-out-1"], ["mic-in-2", "dante"]]}
        plan = swap_plan(doc, "mx", "acme-mx16", {"dante": "drop"})
        self.assertEqual(dev(apply(doc, plan), "mx")["routing"], {"mode": "explicit", "map": [["mic-in-1", "main-out-l"]]})
        self.assertTrue(any("routing pair" in w for w in plan["warnings"]))

    def test_rename_option(self):
        plan = swap_plan(_doc(), "mx", "acme-mx16", {"dante": "keep"}, rename=True)
        self.assertEqual(dev(apply(_doc(), plan), "mx")["name"], "Acme MX16")


class KnoxParityFields(unittest.TestCase):
    """Fields added in the Knox current-parity pass survive a swap."""

    def test_count_clock_tier_and_port_fields_follow(self):
        doc = _doc()
        mx = dev(doc, "mx")
        mx.update({"count": 2, "clock": {"role": "leader", "source": "internal", "sample_rate": 48000}, "network_tier": "access"})
        for p in mx["ports"]:
            if p["id"] == "mic-in-2":
                p["fields"] = {"mic": "SM58"}
            if p["id"] == "mic-in-3":
                p["fields"] = {"stand": "tall"}
        doc["settings"]["patch_columns"] = {"in": [{"id": "mic", "label": "Mic"}, {"id": "stand", "label": "Stand"}], "out": []}
        plan = swap_plan(doc, "mx", "acme-mx16", {"dante": "keep"})
        self.assertTrue(plan["applicable"], plan["unresolved"])
        for label in ("quantity", "clock", "network tier"):
            self.assertIn(label, plan["kept"])
        new = dev(apply(doc, plan), "mx")
        self.assertEqual((new["count"], new["clock"]["role"], new["network_tier"]), (2, "leader", "access"))
        ports = {p["id"]: p for p in new["ports"]}
        self.assertEqual(ports["mic-in-2"]["fields"], {"mic": "SM58"})
        self.assertEqual(ports["mic-in-3"]["fields"], {"stand": "tall"})
        self.assertEqual([p for p in schema.validate_doc(apply(doc, plan)) if p["level"] == "error"], [])

    def test_lost_port_fields_are_reported(self):
        doc = _doc()
        t = copy.deepcopy(TPL_B)
        t["id"] = "small"
        t["ports"][0]["count"] = 2
        doc["templates"].append(dict(t, source="project"))
        for p in dev(doc, "mx")["ports"]:
            if p["id"] == "mic-in-3":
                p["fields"] = {"mic": "Beta 91"}
        r = row(swap_plan(doc, "mx", "small", {"dante": "keep"}), "mic-in-3")
        self.assertEqual(r["status"], "dropped")
        self.assertIn("patch-table column values", " ".join(i["text"] for i in r["issues"] if i["code"] == "lost"))

    def test_new_media_map_and_check(self):
        doc = _doc()
        old = {"id": "opto-a", "manufacturer": "Acme", "model": "O1", "name": "Acme O1", "kind": "stage_io",
               "ports": [{"group": "Opto", "dir": "io", "medium": "optocore"}, {"group": "Ultranet", "dir": "out", "medium": "ultranet"}]}
        new_t = {"id": "opto-b", "manufacturer": "Acme", "model": "O2", "name": "Acme O2", "kind": "stage_io",
                 "ports": [{"group": "Opto", "dir": "io", "medium": "optocore"}, {"group": "P16", "dir": "out", "medium": "ultranet"}]}
        doc["templates"] += [dict(old, source="project"), dict(new_t, source="project")]
        doc["devices"].append({"id": "box", "name": "Box", "kind": "stage_io", "room": "main", "template": "opto-a",
                               "ports": expand_port_groups(copy.deepcopy(old["ports"]))})
        doc["devices"].append({"id": "pm", "name": "Personal mixer", "kind": "other", "room": "main",
                               "ports": [{"id": "in", "name": "In", "dir": "in", "medium": "ultranet"}]})
        out_id = next(p["id"] for p in dev(doc, "box")["ports"] if p["medium"] == "ultranet")
        doc["cables"].append({"id": "u1", "from": {"device": "box", "port": out_id}, "to": {"device": "pm", "port": "in"}, "medium": "ultranet"})
        doc = schema.normalize(doc)
        plan = swap_plan(doc, "box", "opto-b")
        self.assertTrue(plan["applicable"], plan["rows"])
        r = row(plan, out_id)
        self.assertEqual(r["action"], "map")
        self.assertEqual(r["medium"], "ultranet")
        self.assertNotIn("error", [i["level"] for i in r["issues"]])
        moved = cable(apply(doc, plan), "u1")
        self.assertEqual(moved["from"]["device"], "box")
        self.assertEqual(moved["medium"], "ultranet")


class Scenes(unittest.TestCase):
    def _with_scene(self, extra_cable=None):
        doc = _doc()
        data = {"cables": copy.deepcopy(doc["cables"]), "bundles": [], "markers": {}, "devices": {}}
        if extra_cable:
            data["cables"].append(extra_cable)
        doc["scenes"] = [{"id": "sc-0000aaaa", "name": "Youth night", "data": data}]
        return doc

    def test_scene_cables_are_re_pointed(self):
        doc = self._with_scene()
        plan = swap_plan(doc, "mx", "acme-mx16", {"dante": "keep"})
        new = apply(doc, plan)
        sc = new["scenes"][0]["data"]["cables"]
        self.assertEqual(next(c for c in sc if c["id"] == "c2")["from"]["port"], "main-out-l")

    def test_scene_only_cable_needs_a_decision(self):
        doc = self._with_scene({"id": "c9", "from": {"device": "mx", "port": "line-out-2"}, "to": {"device": "spk", "port": "in"}, "medium": "analog"})
        t = copy.deepcopy(TPL_B)
        t["id"] = "one-out"
        t["ports"][1] = {"group": "Out", "dir": "out", "medium": "analog", "count": 1}
        doc["templates"].append(dict(t, source="project"))
        plan = swap_plan(doc, "mx", "one-out", {"dante": "keep"})
        r = row(plan, "line-out-2")
        self.assertEqual(r["status"], "unresolved")
        self.assertEqual(r["scene_cables"][0]["scene_name"], "Youth night")
        plan = swap_plan(doc, "mx", "one-out", {"dante": "keep", "line-out-2": "drop"})
        self.assertEqual(plan["counts"]["scene_cables_removed"], 1)
        new = apply(doc, plan)
        self.assertNotIn("c9", [c["id"] for c in new["scenes"][0]["data"]["cables"]])


class Campus(unittest.TestCase):
    def setUp(self):
        self._ctx = temp_data_dir()
        self.data = self._ctx.__enter__()
        self.addCleanup(self._ctx.__exit__, None, None, None)
        self.pdir = install_campus(self.data)
        self.doc, _ = project.read_doc(self.pdir)

    def test_atem_upgrade_is_lossless(self):
        plan = swap_plan(self.doc, "ch-atem", "blackmagic-atem-mini-pro-iso")
        self.assertTrue(plan["applicable"])
        self.assertTrue(all(r["match"] == "id" for r in plan["rows"]))
        self.assertEqual(plan["counts"]["cables_moved"], 0)
        self.assertEqual([o["coll"] for o in plan["ops"]], ["devices"])

    def test_console_change_flags_the_dante_card(self):
        plan = swap_plan(self.doc, "ch-mixer", "behringer-x32")
        self.assertEqual(plan["unresolved"], ["ny64-d-primary"])
        self.assertEqual(row(plan, "omni-out-9")["to"], "xlr-out-9")
        self.assertEqual(row(plan, "analog-in-1")["to"], "mic-in-1")


class SwapApi(unittest.TestCase):
    def setUp(self):
        self._ctx = temp_data_dir()
        self.data = self._ctx.__enter__()
        self.addCleanup(self._ctx.__exit__, None, None, None)
        self.pdir = install_project(self.data, "swap-t", _doc())
        self.app = get_app()

    def req(self, method, path, body=None, status=200):
        st, hdr, raw = call(self.app, method, "/api/v2/projects/swap-t" + path, body, headers=JSON_H if body is not None else None)
        self.assertEqual(st, status, raw[:400])
        return jbody(raw), hdr

    def test_preview_does_not_write(self):
        rev0 = project.current_revision(self.pdir)
        j, _ = self.req("POST", "/devices/mx/swap/preview", {"template": "acme-mx16"})
        self.assertEqual(j["revision"], rev0)
        self.assertEqual(j["unresolved"], ["dante"])
        self.assertEqual(project.current_revision(self.pdir), rev0)
        self.req("POST", "/devices/mx/swap/preview", {}, status=400)
        self.req("POST", "/devices/mx/swap/preview", {"template": "acme-mx16", "ports": {"dante": 3}}, status=400)
        self.req("POST", "/devices/mx/swap/preview", {"template": "acme-mx16", "ports": {"dante": "nope"}}, status=400)
        self.req("POST", "/devices/nope/swap/preview", {"template": "acme-mx16"}, status=404)
        j, _ = self.req("POST", "/devices/mx/swap/preview", {"template": "nope"}, status=404)
        self.assertEqual(j["code"], "template_not_found")

    def test_unresolved_is_409_and_writes_nothing(self):
        rev0 = project.current_revision(self.pdir)
        j, _ = self.req("POST", "/devices/mx/swap", {"template": "acme-mx16"}, status=409)
        self.assertEqual(j["code"], "unresolved")
        self.assertEqual(j["details"]["unresolved"], ["dante"])
        self.assertEqual(project.current_revision(self.pdir), rev0)

    def test_swap_is_one_undoable_revision(self):
        rev0 = self.req("POST", "/changes", {"base_revision": project.current_revision(self.pdir),
                                              "ops": [{"op": "merge", "coll": "devices", "id": "mic", "value": {"note": "pre"}}]})[0]["revision"]
        before, _ = project.read_doc(self.pdir)
        j, hdr = self.req("POST", "/devices/mx/swap", {"template": "acme-mx16", "ports": {"dante": "keep"}})
        self.assertEqual(j["revision"], rev0 + 1)
        self.assertEqual(hdr.get("ETag"), '"r%d"' % (rev0 + 1))
        self.assertEqual(j["template"], "acme-mx16")
        doc, _ = project.read_doc(self.pdir)
        self.assertEqual(dev(doc, "mx")["template"], "acme-mx16")
        self.assertEqual(cable(doc, "c2")["from"]["port"], "main-out-l")
        revs = history.list_revisions(self.pdir, limit=1)
        top = revs[0] if isinstance(revs, list) else revs["revisions"][0]
        self.assertEqual(top["source"], "swap")
        self.assertEqual(top["summary"], "Swap FOH desk: Acme MX8 \u2192 Acme MX16")
        self.req("POST", "/history/%d/restore" % rev0, {"base_revision": rev0 + 1})
        after, _ = project.read_doc(self.pdir)
        for d in (before, after):
            d.pop("revision", None)
        self.assertEqual(json.dumps(after, sort_keys=True), json.dumps(before, sort_keys=True))

    def test_locked_project_refuses(self):
        rev = project.current_revision(self.pdir)
        self.req("POST", "/changes", {"base_revision": rev, "ops": [{"op": "root", "key": "settings", "value": {"locked": True}}]})
        j, _ = self.req("POST", "/devices/mx/swap", {"template": "acme-mx16", "ports": {"dante": "keep"}}, status=423)
        self.assertEqual(j["code"], "locked")


if __name__ == "__main__":
    unittest.main()
