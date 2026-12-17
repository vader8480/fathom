"""Allen & Heath dLive built-in templates (SPEC Appendix E dLive additions, FR-LIB-01).

Surfaces, MixRacks, DX / GX / DT expanders, DX32 modules and I/O option cards. Each carries the Allen & Heath source
it was checked against, no "not verified" note, only the I/O that source lists, and works through the real library
paths: list / search / rack filter / suggest / the draft resolver / instantiate / rack placement / shelf placement /
indexed trace and the ``/api/v2/library`` routes.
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

#: id → (kind, ru)
DLIVE = {
    "allen-heath-dlive-s3000": ("console", None), "allen-heath-dlive-s5000": ("console", None),
    "allen-heath-dlive-s7000": ("console", None), "allen-heath-dlive-c1500": ("console", None),
    "allen-heath-dlive-cti-1500": ("console", None), "allen-heath-dlive-c2500": ("console", None),
    "allen-heath-dlive-c3500": ("console", None),
    "allen-heath-dlive-dm0": ("console", 4), "allen-heath-dlive-dm32": ("console", 7),
    "allen-heath-dlive-dm48": ("console", 8), "allen-heath-dlive-dm64": ("console", 10),
    "allen-heath-dlive-cdm32": ("console", 5), "allen-heath-dlive-cdm48": ("console", 7),
    "allen-heath-dlive-cdm64": ("console", 8),
    "allen-heath-dx168": ("stage_io", None), "allen-heath-dx168-r": ("stage_io", 2),
    "allen-heath-dx164-w": ("stage_io", None), "allen-heath-dx84": ("stage_io", 1),
    "allen-heath-dx88-p": ("stage_io", None), "allen-heath-dx012": ("stage_io", 1),
    "allen-heath-dx32": ("stage_io", 4), "allen-heath-dx-hub": ("stage_io", None),
    "allen-heath-gx4816": ("stage_io", 5), "allen-heath-gx2412": ("stage_io", 3),
    "allen-heath-dt168": ("stage_io", None), "allen-heath-dt164-w": ("stage_io", None),
    "allen-heath-dx32-m-ain": ("converter", None), "allen-heath-dx32-m-aout": ("converter", None),
    "allen-heath-dx32-m-din": ("converter", None), "allen-heath-dx32-m-dout": ("converter", None),
    "allen-heath-dx32-prime-in": ("converter", None), "allen-heath-dx32-prime-out": ("converter", None),
    "allen-heath-m-dl-dant64": ("converter", None), "allen-heath-m-dl-dant128": ("converter", None),
    "allen-heath-m-dl-gace": ("converter", None), "allen-heath-m-dl-gopt": ("converter", None),
    "allen-heath-m-dl-smadi": ("converter", None), "allen-heath-m-dl-waves3": ("converter", None),
    "allen-heath-m-dl-aes10o": ("converter", None), "allen-heath-m-dl-aes2i8o": ("converter", None),
    "allen-heath-m-dl-aes4i6o": ("converter", None), "allen-heath-m-dl-aes6i4o": ("converter", None),
    "allen-heath-m-dl-dxlink": ("converter", None),
}
CARDS = [tid for tid in DLIVE if tid.startswith("allen-heath-m-dl-")]
MODULES = [tid for tid in DLIVE if tid.startswith("allen-heath-dx32-")]


def raw(tid):
    return json.loads((TEMPLATES / (tid + ".json")).read_text(encoding="utf-8"))


def group(t, name):
    return [g for g in t["ports"] if g["group"] == name][0]


def n_ports(g):
    return len(g["names"]) if g.get("names") else int(g.get("count") or 1)


def n_audio(t, medium, direction):
    return sum(n_ports(g) * int(g.get("channels") or 1) for g in t["ports"] if g["medium"] == medium and g["dir"] == direction)


class Files(unittest.TestCase):
    def setUp(self):
        self.L = requires("library")

    def test_valid_sourced_and_verified(self):
        for tid, (kind, ru) in DLIVE.items():
            with self.subTest(template=tid):
                t = raw(tid)
                self.assertEqual(t["id"], tid)
                self.assertEqual(self.L.validate_template(t), [], fr("FR-LIB-01", "App. E"))
                self.assertEqual((t["kind"], t.get("ru")), (kind, ru))
                self.assertEqual((t["manufacturer"], t.get("discipline", "audio")), ("Allen & Heath", "audio"))
                host = urlparse(t["source_url"]).hostname or ""
                self.assertTrue(t["source_url"].startswith("https://") and host.endswith("allen-heath.com"),
                                "manufacturer source: %s" % t["source_url"])
                self.assertNotIn(UNVERIFIED, t.get("notes") or "", "checked against the source, not a guess")
                self.assertIn("dlive", t["tags"])
                self.assertTrue(t["ports"], "has I/O")

    def test_ids_do_not_collide_with_the_rackula_catalog(self):
        cat = {t["id"] for t in self.L.catalog_templates()}
        self.assertEqual([tid for tid in DLIVE if tid in cat], [])

    def test_mixracks_match_the_datasheets(self):
        for n, ru, depth, weight in ((32, 7, 313, 15), (48, 8, 313, 17.5), (64, 10, 313, 21)):
            t = raw("allen-heath-dlive-dm%d" % n)
            self.assertEqual((t["model"], t["name"]), ("DM%d" % n, "dLive DM%d MixRack" % n))
            self.assertEqual((n_ports(group(t, "Mic In")), n_ports(group(t, "Line Out"))), (n, n // 2))
            self.assertEqual((n_ports(group(t, "I/O Port")), group(t, "I/O Port")["channels"]), (3, 128))
            self.assertEqual(group(t, "gigaACE")["names"], ["A", "B"], "redundant Surface link")
            self.assertEqual((group(t, "DX")["names"], group(t, "DX")["channels"]), (["1", "2", "3", "4"], 32))
            self.assertEqual((t["depth_mm"], t["weight_kg"], t["power_w"]), (depth, weight, 300))
            self.assertIn("128 input", t["notes"])
        dm0 = raw("allen-heath-dlive-dm0")
        self.assertFalse([g for g in dm0["ports"] if g["medium"] == "analog" and g["group"] != "Phones"], "DM0 has no local I/O")
        for n, ru in ((32, 5), (48, 7), (64, 8)):
            t = raw("allen-heath-dlive-cdm%d" % n)
            self.assertEqual((n_ports(group(t, "Mic In")), n_ports(group(t, "Line Out")), n_ports(group(t, "I/O Port"))), (n, n // 2, 1))
            self.assertEqual((n_ports(group(t, "gigaACE")), group(t, "DX")["names"]), (1, ["1", "3"]), "CDM: no redundant links")

    def test_surfaces_match_the_guides(self):
        for model in ("S3000", "S5000", "S7000"):
            t = raw("allen-heath-dlive-" + model.lower())
            self.assertEqual((n_ports(group(t, "Mic In")), n_ports(group(t, "Line Out"))), (8, 8), model)
            self.assertEqual((n_audio(t, "aes3", "in"), n_audio(t, "aes3", "out")), (4, 6), model)
            self.assertEqual((n_ports(group(t, "I/O Port")), group(t, "gigaACE")["names"]), (2, ["A", "B"]), model)
        for model in ("C1500", "CTi-1500", "C2500", "C3500"):
            t = raw("allen-heath-dlive-" + model.lower())
            self.assertEqual((n_ports(group(t, "Mic In")), n_ports(group(t, "Line Out"))), (6, 6), model)
            self.assertEqual((n_audio(t, "aes3", "in"), n_audio(t, "aes3", "out")), (2, 2), model)
            self.assertEqual((n_ports(group(t, "I/O Port")), n_ports(group(t, "gigaACE"))), (1, 1), model)

    def test_expanders(self):
        for tid, mic, out in (("allen-heath-dx168", 16, 8), ("allen-heath-dx168-r", 16, 8), ("allen-heath-dx164-w", 16, 4),
                              ("allen-heath-dx84", 8, 4), ("allen-heath-dx88-p", 8, 8), ("allen-heath-gx4816", 48, 16),
                              ("allen-heath-gx2412", 24, 12), ("allen-heath-dt168", 16, 8), ("allen-heath-dt164-w", 16, 4)):
            t = raw(tid)
            self.assertEqual((n_ports(group(t, "Mic In")), n_ports(group(t, "Line Out")), t["routing"]), (mic, out, "indexed"), tid)
        self.assertEqual(n_ports(group(raw("allen-heath-dx012"), "Line Out")), 12)
        self.assertEqual(group(raw("allen-heath-dx88-p"), "Mic In")["connector"], "Phoenix")
        self.assertEqual((group(raw("allen-heath-gx4816"), "GX")["channels"], raw("allen-heath-gx4816")["ports"][0]["group"]), (128, "GX"),
                         "the 128-channel gigaACE link is the indexed stream")
        dt = raw("allen-heath-dt168")
        self.assertTrue(dt["dante"])
        self.assertEqual((group(dt, "Dante")["names"], dt["dante_channels"]), (["Primary", "Secondary"], {"tx": 16, "rx": 8}))
        dx32 = raw("allen-heath-dx32")
        self.assertEqual((n_ports(group(dx32, "Module Slot")), group(dx32, "Module Slot")["channels"]), (4, 8))
        hub = raw("allen-heath-dx-hub")
        self.assertEqual((group(hub, "gigaACE")["channels"], group(hub, "DX")["names"]), (128, ["1", "2", "3", "4"]))

    def test_cards_and_modules_plug_into_a_host(self):
        for tid in CARDS:
            t = raw(tid)
            self.assertIn("option-card", t["tags"], tid)
            self.assertEqual(t["model"], t["part_number"], "cards are known by their part number")
            self.assertEqual((group(t, "Host I/O Port")["medium"], group(t, "Host I/O Port")["dir"]), ("other", "io"), tid)
        for tid in MODULES:
            t = raw(tid)
            self.assertTrue(t["model"].startswith("DX32 "), "a bare module code would match device names such as \"Main L\"")
            self.assertEqual(group(t, "Host DX32 Slot")["channels"], 8, tid)
        self.assertEqual(raw("allen-heath-m-dl-dant64")["dante_channels"], {"tx": 64, "rx": 64})
        self.assertEqual(raw("allen-heath-m-dl-dant128")["dante_channels"], {"tx": 128, "rx": 128})
        for tid, ins, outs in (("allen-heath-m-dl-aes10o", 0, 10), ("allen-heath-m-dl-aes2i8o", 2, 8),
                               ("allen-heath-m-dl-aes4i6o", 4, 6), ("allen-heath-m-dl-aes6i4o", 6, 4)):
            t = raw(tid)
            self.assertEqual((n_audio(t, "aes3", "in"), n_audio(t, "aes3", "out")), (ins, outs), tid)
        self.assertEqual((n_ports(group(raw("allen-heath-m-dl-dxlink"), "DX Link")), group(raw("allen-heath-m-dl-dxlink"), "DX Link")["channels"]), (4, 32))
        self.assertEqual(n_ports(group(raw("allen-heath-m-dl-waves3"), "SoundGrid")), 3)


class Integration(unittest.TestCase):
    def setUp(self):
        self.L = requires("library")
        self.L.load_library(refresh=True)

    def test_builtin_tier_search_and_rack_filter(self):
        builtin = {s["id"]: s for s in self.L.list_templates(source="builtin")}
        for tid in DLIVE:
            self.assertEqual(builtin[tid]["source"], "builtin", tid)
        self.assertEqual(set(DLIVE) - {s["id"] for s in self.L.list_templates(q="dlive")}, set(), "every model is found by \"dLive\"")
        self.assertIn("allen-heath-dlive-s5000", [s["id"] for s in self.L.list_templates(q="s5000", kind="console")])
        rack = {s["id"] for s in self.L.list_templates(rack=True)}
        self.assertTrue({tid for tid, (_, ru) in DLIVE.items() if ru} <= rack, fr("FR-LIB-01", "App. E", "rack units show in the rack library"))
        self.assertFalse({"allen-heath-dlive-s5000", "allen-heath-dx168", "allen-heath-dt168", "allen-heath-m-dl-dant64"} & rack, "no invented RU")

    def test_suggest_resolves_the_model(self):
        sug = requires("library.suggest")
        for kw, tid in (({"text": "Allen & Heath dLive DM32"}, "allen-heath-dlive-dm32"), ({"text": "dLive S5000"}, "allen-heath-dlive-s5000"),
                        ({"model": "S7000"}, "allen-heath-dlive-s7000"), ({"manufacturer": "Allen & Heath", "model": "C1500"}, "allen-heath-dlive-c1500"),
                        ({"text": "CDM48"}, "allen-heath-dlive-cdm48"), ({"model": "DM0"}, "allen-heath-dlive-dm0"),
                        ({"text": "DX168"}, "allen-heath-dx168"), ({"model": "DX32"}, "allen-heath-dx32"), ({"text": "GX4816"}, "allen-heath-gx4816"),
                        ({"manufacturer": "Allen & Heath", "model": "DT168"}, "allen-heath-dt168"),
                        ({"manufacturer": "Allen & Heath", "model": "M-DL-DANT128"}, "allen-heath-m-dl-dant128"),
                        ({"text": "A&H dLive C3500"}, "allen-heath-dlive-c3500"), ({"text": "CTi-1500"}, "allen-heath-dlive-cti-1500")):
            out = sug.suggest_models(limit=3, **kw)
            self.assertTrue(out, kw)
            self.assertEqual(out[0]["template"], tid, kw)
        self.assertFalse([s for s in sug.suggest_models(text="Main L") if s["template"] in DLIVE])

    def test_draft_resolver_and_links(self):
        D = requires("assistant_draft")
        for text, tid in (("DM64 MixRack", "allen-heath-dlive-dm64"), ("S3000", "allen-heath-dlive-s3000"), ("C2500", "allen-heath-dlive-c2500"),
                          ("DX168", "allen-heath-dx168"), ("DX Hub", "allen-heath-dx-hub"), ("Dante 64x64 card", "allen-heath-m-dl-dant64"),
                          ("superMADI", "allen-heath-m-dl-smadi")):
            self.assertEqual(D.resolve_item(None, {"text": text}).get("template"), tid, text)
        r = D.draft(None, "DM64 MixRack, DX168, DX32, S5000", "main")
        links = {(c["from"]["device"], c["to"]["device"], c["medium"]) for c in r["changes"] if c["action"] == "connect"}
        self.assertIn(("DX168", "dLive DM64 MixRack", "snake"), links, "expander → MixRack over its DX link")
        self.assertIn(("DX32", "dLive DM64 MixRack", "snake"), links)
        r = D.draft(None, "AR84, SQ-5", "main")
        self.assertIn(("AR84", "SQ-5", "snake"), {(c["from"]["device"], c["to"]["device"], c["medium"]) for c in r["changes"] if c["action"] == "connect"})

    def test_instantiate_and_rack_placement(self):
        racks = requires("racks")
        for tid in ("allen-heath-dlive-dm64", "allen-heath-dlive-cdm32", "allen-heath-dx32", "allen-heath-gx4816", "allen-heath-dx012"):
            t = self.L.get_template(tid)
            dev = self.L.instantiate(t, device_id="d1", room="main")
            self.assertEqual(dev["template"], tid)
            self.assertEqual(len(dev["ports"]), sum(n_ports(g) for g in t["ports"]))
            self.assertEqual(len({p["id"] for p in dev["ports"]}), len(dev["ports"]))
            dev["rack"] = {"id": "r1", "u": 10}
            doc = {"devices": [dev], "racks": [{"id": "r1", "name": "Rack", "units": 42}], "templates": []}
            self.assertEqual(racks.placement(doc, dev)["height"], t["ru"], "%s takes its RU from the template" % tid)

    def test_shelf_places_a_dlive_item(self):
        shelf = requires("shelf")
        dev = shelf.device_for({"id": "it1", "name": "FOH MixRack", "template": "allen-heath-dlive-dm48"}, {"devices": []}, room="main")
        self.assertEqual((dev["template"], dev["kind"], dev["inventory"]["item"]), ("allen-heath-dlive-dm48", "console", "it1"))
        self.assertEqual(sum(1 for p in dev["ports"] if p["group"] == "Mic In"), 48)

    def test_expander_inputs_are_indexed_onto_the_dx_link(self):
        trace = requires("trace")
        for tid, port, link in (("allen-heath-dx168", "mic-in-5", "dx-a"), ("allen-heath-gx4816", "mic-in-40", "gx")):
            dev = self.L.instantiate(self.L.get_template(tid), device_id="x", room="main")
            g = trace.port_graph({"devices": [dev], "cables": []})
            hops = [h for p in trace.downstream_paths(g, trace.node_ref("x", port)) for h in p["hops"]]
            n = int(port.rsplit("-", 1)[1])
            self.assertIn((link, n), [(h.get("port"), h.get("ch")) for h in hops], "%s %s rides channel %d of its link" % (tid, port, n))


class Routes(unittest.TestCase):
    def setUp(self):
        requires("library")
        self.app = get_app()

    def test_library_routes(self):
        st, _, b = call(self.app, "GET", "/api/v2/library?q=s7000", None, {})
        self.assertEqual(st, 200, b[:200])
        self.assertEqual([t["id"] for t in jbody(b)["templates"]], ["allen-heath-dlive-s7000"])
        st, _, b = call(self.app, "GET", "/api/v2/library?rack=1&q=dlive", None, {})
        ids = [t["id"] for t in jbody(b)["templates"]]
        self.assertIn("allen-heath-dlive-dm64", ids)
        self.assertNotIn("allen-heath-dlive-s7000", ids)
        st, _, b = call(self.app, "GET", "/api/v2/library/allen-heath-m-dl-dant64", None, {})
        self.assertEqual(st, 200)
        self.assertEqual(jbody(b)["part_number"], "M-DL-DANT64")
        st, _, b = call(self.app, "GET", "/api/v2/library/suggest?text=dLive%20DM64", None, {})
        self.assertEqual(jbody(b)["suggestions"][0]["template"], "allen-heath-dlive-dm64")


if __name__ == "__main__":
    unittest.main()
