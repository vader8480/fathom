"""Church-common built-in templates (Knox parity row 12; SPEC Appendix E additions, FR-LIB-01).

Each template carries the manufacturer source it was checked against, no "not verified" note, only the I/O that
source lists, and works through the real library paths: list / search / rack filter / suggest / instantiate / rack
placement / the draft resolver and the ``/api/v2/library`` routes.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from urllib.parse import urlparse

try:
    from _helpers import call, fr, get_app, jbody, requires
except ImportError:  # pragma: no cover
    from tests._helpers import call, fr, get_app, jbody, requires

TEMPLATES = Path(__file__).resolve().parents[1] / "fathom" / "library" / "templates"
UNVERIFIED = "Port counts not verified against the datasheet; please check."

#: id → (manufacturer domain, kind, ru, width)
CHURCH = {
    "behringer-s16": ("behringer.com", "stage_io", 2, None),
    "behringer-x32-rack": ("behringer.com", "console", 3, None),
    "behringer-x32-compact": ("behringer.com", "console", None, None),
    "behringer-wing-rack": ("behringer.com", "console", None, None),
    "allen-heath-sq-6": ("allen-heath.com", "console", None, None),
    "allen-heath-sq-7": ("allen-heath.com", "console", None, None),
    "shure-qlxd4": ("shure.com", "wireless_rx", 1, "half"),
    "shure-slxd4": ("shure.com", "wireless_rx", 1, "half"),
    "chamsys-quickq-10": ("chamsyslighting.com", "lighting_console", None, None),
    "chamsys-quickq-20": ("chamsyslighting.com", "lighting_console", None, None),
    "chamsys-quickq-30": ("chamsyslighting.com", "lighting_console", None, None),
    "qsc-k8-2": ("qscaudio.com", "speaker", None, None),
    "qsc-k10-2": ("qscaudio.com", "speaker", None, None),
    "qsc-k12-2": ("qscaudio.com", "speaker", None, None),
    "ptzoptics-move-4k": ("ptzoptics.com", "camera", None, None),
}


def raw(tid):
    return json.loads((TEMPLATES / (tid + ".json")).read_text(encoding="utf-8"))


def group(t, name):
    return [g for g in t["ports"] if g["group"] == name][0]


def n_ports(g):
    return len(g["names"]) if g.get("names") else int(g.get("count") or 1)


class Files(unittest.TestCase):
    def setUp(self):
        self.L = requires("library")

    def test_valid_sourced_and_verified(self):
        for tid, (domain, kind, ru, width) in CHURCH.items():
            with self.subTest(template=tid):
                t = raw(tid)
                self.assertEqual(t["id"], tid)
                self.assertEqual(self.L.validate_template(t), [], fr("FR-LIB-01", "App. E"))
                self.assertEqual(t["kind"], kind)
                self.assertEqual(t.get("ru"), ru)
                self.assertEqual(t.get("width"), width)
                host = urlparse(t["source_url"]).hostname or ""
                self.assertTrue(t["source_url"].startswith("https://") and (host == domain or host.endswith("." + domain)),
                                "manufacturer source: %s" % t["source_url"])
                self.assertNotIn(UNVERIFIED, t.get("notes") or "", "checked against the source, not a guess")
                self.assertTrue(t["ports"], "has I/O")

    def test_ids_do_not_collide_with_the_rackula_catalog(self):
        cat = {t["id"] for t in self.L.catalog_templates()}
        self.assertEqual([tid for tid in CHURCH if tid in cat], [])

    def test_key_counts_match_the_sources(self):
        s16 = raw("behringer-s16")
        self.assertEqual((n_ports(group(s16, "Mic In")), n_ports(group(s16, "XLR Out")), n_ports(group(s16, "AES50"))), (16, 8, 2))
        self.assertEqual((group(s16, "ADAT Out")["count"], group(s16, "ADAT Out")["channels"]), (2, 8))
        self.assertEqual(group(s16, "ULTRANET")["medium"], "other", "no ULTRANET medium in the vocabulary")
        xr = raw("behringer-x32-rack")
        self.assertEqual((n_ports(group(xr, "Mic In")), n_ports(group(xr, "XLR Out")), n_ports(group(xr, "Aux In")), n_ports(group(xr, "Aux Out"))), (16, 8, 6, 6))
        self.assertFalse([g for g in xr["ports"] if g["medium"] == "aes3"], "the X32 Rack lists no AES/EBU output")
        xc = raw("behringer-x32-compact")
        self.assertEqual((n_ports(group(xc, "Phones")), group(xc, "AES Out")["medium"]), (2, "aes3"))
        wing = raw("behringer-wing-rack")
        self.assertEqual((n_ports(group(wing, "Mic In")), n_ports(group(wing, "AES50")), n_ports(group(wing, "Phones"))), (24, 3, 5))
        self.assertIn("no RU", wing["notes"])
        for tid, mic, out in (("allen-heath-sq-6", 24, 14), ("allen-heath-sq-7", 32, 16)):
            t = raw(tid)
            self.assertEqual((n_ports(group(t, "Mic In")), n_ports(group(t, "XLR Out")), group(t, "SLink")["channels"]), (mic, out, 128), tid)
        for tid in ("shure-qlxd4", "shure-slxd4"):
            t = raw(tid)
            self.assertEqual((group(t, "Antenna")["names"], group(t, "Antenna")["connector"]), (["A", "B"], "BNC"), tid)
            self.assertFalse([g for g in t["ports"] if g["medium"] == "dante"], "%s has no Dante" % tid)
        for tid, dmx in (("chamsys-quickq-10", 1), ("chamsys-quickq-20", 2), ("chamsys-quickq-30", 3)):
            t = raw(tid)
            self.assertEqual(n_ports(group(t, "DMX Out")), dmx, tid)
            self.assertFalse([g for g in t["ports"] if g["medium"] == "midi"], "QuickQ consoles list no MIDI")
        self.assertFalse([g for g in raw("chamsys-quickq-20")["ports"] if g["group"] == "Audio Out"], "footnoted on the page: not listed")
        for tid in ("qsc-k8-2", "qsc-k10-2", "qsc-k12-2"):
            t = raw(tid)
            self.assertEqual((n_ports(group(t, "Input")), n_ports(group(t, "Thru")), n_ports(group(t, "Mix Out"))), (2, 2, 1), tid)
        ids = [p["id"] for p in self.L.expand_port_groups(raw("qsc-k12-2")["ports"])]
        self.assertEqual(ids[:2], ["input-1", "input-2"], "existing K12.2 cables keep their input port ids")
        cam = raw("ptzoptics-move-4k")
        self.assertEqual({g["medium"] for g in cam["ports"]} >= {"hdmi", "sdi", "ndi", "rs232", "rs422"}, True)


class Integration(unittest.TestCase):
    def setUp(self):
        self.L = requires("library")
        self.L.load_library(refresh=True)

    def test_builtin_tier_search_and_rack_filter(self):
        builtin = {s["id"]: s for s in self.L.list_templates(source="builtin")}
        for tid in CHURCH:
            self.assertEqual(builtin[tid]["source"], "builtin", tid)
        self.assertEqual([s["id"] for s in self.L.list_templates(q="s16")], ["behringer-s16"])
        self.assertIn("chamsys-quickq-10", [s["id"] for s in self.L.list_templates(q="quickq", kind="lighting_console")])
        self.assertIn("allen-heath-sq-6", [s["id"] for s in self.L.list_templates(discipline="audio", q="sq-6")])
        rack = {s["id"] for s in self.L.list_templates(rack=True)}
        self.assertTrue({"behringer-s16", "behringer-x32-rack", "shure-qlxd4", "shure-slxd4"} <= rack, fr("FR-LIB-01", "App. E", "rack units show in the rack library"))
        self.assertFalse({"behringer-wing-rack", "chamsys-quickq-10", "qsc-k12-2"} & rack, "no invented RU")

    def test_suggest_resolves_the_model(self):
        sug = requires("library.suggest")
        for text, tid in (("Behringer S16", "behringer-s16"), ("ChamSys QuickQ 20", "chamsys-quickq-20"), ("Shure QLXD4", "shure-qlxd4"),
                          ("SLXD4", "shure-slxd4"), ("Allen & Heath SQ-7", "allen-heath-sq-7"), ("QSC K10.2", "qsc-k10-2"),
                          ("PTZOptics Move 4K", "ptzoptics-move-4k"), ("X32 Compact", "behringer-x32-compact")):
            out = sug.suggest_models(text=text, limit=3)
            self.assertTrue(out, text)
            self.assertEqual(out[0]["template"], tid, text)

    def test_draft_resolver_uses_the_models(self):
        D = requires("assistant_draft")
        for text, tid in (("S16", "behringer-s16"), ("QuickQ 10", "chamsys-quickq-10"), ("X32 Rack", "behringer-x32-rack"),
                          ("WING Rack", "behringer-wing-rack"), ("SQ-6", "allen-heath-sq-6"), ("QLXD4", "shure-qlxd4"),
                          ("K8.2", "qsc-k8-2"), ("Move 4K", "ptzoptics-move-4k"), ("X32", "behringer-x32")):
            self.assertEqual(D.resolve_item(None, {"text": text}).get("template"), tid, text)
        r = D.draft(None, "S16 stage box, X32 Rack, QuickQ 10, DMX node", "main")
        links = {(c["from"]["device"], c["to"]["device"], c["medium"]) for c in r["changes"] if c["action"] == "connect"}
        self.assertIn(("S16", "X32 Rack", "aes50"), links, "stage box → console over AES50")
        self.assertIn(("QuickQ 10", "DMX node", "sacn"), links, "lighting console → node over sACN")

    def test_instantiate_and_rack_placement(self):
        racks = requires("racks")
        for tid in ("behringer-s16", "shure-qlxd4", "behringer-x32-rack"):
            t = self.L.get_template(tid)
            dev = self.L.instantiate(t, device_id="d1", room="main")
            self.assertEqual(dev["template"], tid)
            self.assertEqual(len(dev["ports"]), sum(n_ports(g) for g in t["ports"]))
            self.assertEqual(len({p["id"] for p in dev["ports"]}), len(dev["ports"]))
            dev["rack"] = {"id": "r1", "u": 10}
            doc = {"devices": [dev], "racks": [{"id": "r1", "name": "Rack", "units": 42}], "templates": []}
            self.assertEqual(racks.placement(doc, dev)["height"], t["ru"], "%s takes its RU from the template" % tid)


class StageBoxes(unittest.TestCase):
    """Stage box generation: the transport presets, sizing from the description and the draft links (FR-AST-15, FR-PRE-01)."""

    def setUp(self):
        self.P = requires("presets")
        self.D = requires("assistant_draft")
        self.E = requires("assistant_edits")
        self.L = requires("library")

    def test_transport_presets(self):
        aes = self.P.get_preset("generic-aes50-stagebox")
        self.assertEqual((aes["kind"], aes["ru"]), ("stage_io", 2))
        self.assertEqual([g for g in aes["ports"] if g["medium"] == "aes50"][0]["names"], ["A", "B"])
        snake = self.P.as_template(self.P.get_preset("generic-analog-snake"))
        self.assertEqual(snake["routing"], "passthrough")
        self.assertIn("snake", {g["medium"] for g in self.P.as_template(self.P.get_preset("generic-digital-snake"))["ports"]})
        trace = requires("trace")
        dev = self.L.instantiate(snake, device_id="sn", room="main")
        pairs = trace.internal_pairs(dev)
        self.assertEqual(len(pairs), 20, "16 channels + 4 returns pass straight through")
        self.assertIn(("channel-in-7", "channel-out-7"), pairs)
        self.assertIn(("return-in-4", "return-out-4"), pairs)

    def test_phrases_pick_the_transport(self):
        for text, pid in (("AES50 stage box", "generic-aes50-stagebox"), ("analog snake", "generic-analog-snake"),
                          ("a multicore", "generic-analog-snake"), ("digital snake", "generic-digital-snake"),
                          ("stage box", "generic-stagebox"), ("Dante interface", "generic-dante-interface")):
            self.assertEqual(self.D.resolve_item(None, {"text": text}).get("preset"), pid, text)

    def test_size_from_the_description(self):
        for text, counts in (("32x16 AES50 stage box", {"Analog In": 32, "Analog Out": 16}),
                             ("a 16 in / 4 out stage box", {"Analog In": 16, "Analog Out": 4}),
                             ("24-channel analog snake", {"Channel In": 24, "Channel Out": 24}),
                             ("24x8 snake box", {"Channel In": 24, "Channel Out": 24, "Return In": 8, "Return Out": 8})):
            self.assertEqual(self.D.resolve_item(None, {"text": text}).get("port_counts"), counts, text)
        self.assertEqual(self.D.resolve_item(None, {"text": "stage box", "inputs": 8, "outputs": 0}).get("port_counts"),
                         {"Analog In": 8, "Analog Out": 0}, "the LLM's inputs / outputs hints")
        self.assertNotIn("port_counts", self.D.resolve_item(None, {"text": "S16"}), "a real model keeps its I/O")
        self.assertEqual(self.D.resolve_item(None, {"text": "2 analog snakes"})["count"], 2)

    def test_sized_box_applies_free_standing_with_its_rack_height(self):
        doc = {"rooms": [{"id": "main", "name": "Main"}], "devices": [], "cables": []}
        r = self.D.draft(doc, "X32 Rack, 48x16 AES50 stage box, 24-channel analog snake, a stage box", "main")
        res = self.E.to_ops(doc, r["changes"])
        self.assertEqual(res["problems"], [])
        devs = {o["value"]["name"]: o["value"] for o in res["ops"] if o["coll"] == "devices"}
        box = devs["AES50 stage box"]
        self.assertNotIn("template", box, "resized: no longer the preset")
        self.assertEqual(box["rack"], {"height": 2})
        self.assertEqual(sum(1 for p in box["ports"] if p["medium"] == "analog" and p["dir"] == "in"), 48)
        self.assertEqual(sum(1 for p in box["ports"] if p["medium"] == "analog" and p["dir"] == "out"), 16)
        self.assertEqual(devs["Stage box"]["template"], "generic-stagebox", "unsized: keeps the preset")
        racks = requires("racks")
        box["rack"].update(id="r1", u=10)
        self.assertEqual(racks.placement({"devices": [box], "racks": [{"id": "r1", "units": 42}]}, box)["height"], 2)
        cables = {(o["value"]["from"]["device"], o["value"]["to"]["device"]) for o in res["ops"] if o["coll"] == "cables"}
        self.assertIn(("aes50-stage-box", "x32-rack"), cables)
        self.assertIn(("analog-snake", "x32-rack"), cables, "an analog snake patches straight into the console")
        self.assertIn("Stage box \u2192 X32 Rack", r["note"], "a generic Dante box has no X32 port; its returns are not patched to mic inputs")

    def test_with_port_counts(self):
        t = self.P.as_template(self.P.get_preset("generic-stagebox"))
        self.assertIs(self.L.with_port_counts(t, None), t)
        out = self.L.with_port_counts(t, {"Analog Out": 0, "Analog In": 1, "Nope": 4, "Dante": True})
        self.assertNotIn("Analog Out", [g["group"] for g in out["ports"]])
        self.assertNotIn("count", [g for g in out["ports"] if g["group"] == "Analog In"][0])
        self.assertEqual(len(t["ports"]), len(out["ports"]) + 1, "the original is not changed")


class Routes(unittest.TestCase):
    def setUp(self):
        requires("library")
        self.app = get_app()

    def test_library_routes(self):
        st, _, b = call(self.app, "GET", "/api/v2/library?q=qlxd4", None, {})
        self.assertEqual(st, 200, b[:200])
        self.assertEqual([t["id"] for t in jbody(b)["templates"]], ["shure-qlxd4"])
        st, _, b = call(self.app, "GET", "/api/v2/library?rack=1&q=behringer", None, {})
        ids = [t["id"] for t in jbody(b)["templates"]]
        self.assertIn("behringer-s16", ids)
        self.assertNotIn("behringer-x32-compact", ids)
        st, _, b = call(self.app, "GET", "/api/v2/library/chamsys-quickq-10", None, {})
        self.assertEqual(st, 200)
        t = jbody(b)
        self.assertEqual(t["source_url"], "https://chamsyslighting.com/product/quickq-10/")
        st, _, b = call(self.app, "GET", "/api/v2/library/suggest?text=Behringer%20S16", None, {})
        self.assertEqual(jbody(b)["suggestions"][0]["template"], "behringer-s16")


if __name__ == "__main__":
    unittest.main()
