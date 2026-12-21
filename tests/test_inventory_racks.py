"""Rack locations (SPEC FR-AIM-11..13, §4.25, §5.29): rack settings on locations, ``rack_u`` validation (rack
only, in range, no overlap on a face), clearing on move and archive, the rack view, location changes that would
strand racked assets, and the shared fit fixture."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from fathom import inventory_racks

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
FIXTURE = Path(__file__).parent / "fixtures" / "inventory_rack_contract.json"
LOCS = [{"id": "booth", "name": "Booth", "kind": "room"},
        {"id": "rk-a", "name": "Rack A", "kind": "rack", "parent": "booth", "u_height": 12},
        {"id": "rk-b", "name": "Rack B", "kind": "rack", "parent": "booth", "numbering": "top", "project_rack": {"project": "campus", "rack": "rk-foh"}}]


class FitContract(unittest.TestCase):
    def test_fixture(self):
        for c in json.loads(FIXTURE.read_text())["cases"]:
            with self.subTest(c["name"]):
                self.assertEqual(inventory_racks.fit(c["units"], c["placed"], c["cand"]), (c["ok"], c["reason"], c["conflicts"]))


class RackLocations(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val")}
        st, _, b = self.req("PUT", "/api/v2/shelf/locations", {"locations": LOCS})
        self.assertEqual(st, 200, b)

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def new(self, body):
        st, _, b = self.req("POST", "/api/v2/shelf/items", dict({"category": "audio"}, **body))
        self.assertEqual(st, 201, b)
        return b

    def patch(self, iid, body):
        return self.req("PATCH", "/api/v2/shelf/items/" + iid, body)

    def test_location_rack_fields(self):
        locs = {x["id"]: x for x in self.req("GET", "/api/v2/shelf/dashboard")[2]["locations"]}
        self.assertEqual(locs["rk-a"]["u_height"], 12)
        self.assertNotIn("numbering", locs["rk-a"])
        self.assertEqual((locs["rk-b"]["numbering"], locs["rk-b"]["project_rack"]["rack"]), ("top", "rk-foh"))
        self.assertNotIn("u_height", locs["booth"])
        for bad in ({"u_height": 61}, {"u_height": "x"}, {"numbering": "middle"}, {"project_rack": {"project": "p"}}):
            body = [dict(LOCS[0]), dict(LOCS[1], **bad), LOCS[2]]
            self.assertEqual(self.req("PUT", "/api/v2/shelf/locations", {"locations": body})[0], 400, bad)
        ignored = [dict(LOCS[0], u_height=10), LOCS[1], LOCS[2]]
        st, _, b = self.req("PUT", "/api/v2/shelf/locations", {"locations": ignored})
        self.assertNotIn("u_height", b["locations"][0], "rack fields only on racks")

    def test_place_validate_and_overlap(self):
        amp = self.new({"name": "Amp", "location": "rk-a", "rack_u": {"u": 1, "height": 2}})
        self.assertEqual(amp["rack_u"], {"u": 1, "face": "front", "height": 2})
        st, _, b = self.req("POST", "/api/v2/shelf/items", {"name": "DSP", "category": "audio", "location": "rk-a", "rack_u": {"u": 2}})
        self.assertEqual((st, b["code"], b["details"]["items"]), (409, "rack_overlap", [amp["id"]]))
        dsp = self.new({"name": "DSP", "location": "rk-a", "rack_u": {"u": 2, "face": "rear"}})
        self.assertEqual(dsp["rack_u"]["face"], "rear")
        sw = self.new({"name": "Switch", "location": "rk-a"})
        cases = [({"rack_u": {"u": 12, "height": 2}}, 400, "out_of_range"), ({"rack_u": {"u": 0}}, 400, "bad_value"),
                 ({"rack_u": {"u": 3, "face": "side"}}, 400, "bad_enum"), ({"rack_u": "3"}, 400, "bad_value"),
                 ({"rack_u": {"u": 2}}, 409, "rack_overlap")]
        for body, st, code in cases:
            s, _, b = self.patch(sw["id"], body)
            self.assertEqual((s, b["code"]), (st, code), body)
        self.assertEqual(self.patch(sw["id"], {"rack_u": {"u": 3}})[0], 200)
        mic = self.new({"name": "Mic", "location": "booth"})
        self.assertEqual(self.patch(mic["id"], {"rack_u": {"u": 5}})[2]["code"], "not_a_rack")
        pool = self.new({"name": "Blanks", "location": "rk-a", "quantity": 4})
        self.assertEqual(self.patch(pool["id"], {"rack_u": {"u": 8}})[0], 400)
        self.assertEqual(self.patch(sw["id"], {"rack_u": {"u": 3, "height": 2}})[0], 200, "growing in place skips itself")
        self.assertEqual(self.req("PATCH", "/api/v2/shelf/items/" + sw["id"], {"rack_u": {"u": 6}}, "val")[0], 403)

    def test_move_archive_clone_and_batch_clear_the_slot(self):
        a = self.new({"name": "Amp", "location": "rk-a", "rack_u": {"u": 1}})
        moved = self.patch(a["id"], {"location": "rk-b"})[2]
        self.assertNotIn("rack_u", moved)
        self.assertEqual(self.patch(a["id"], {"location": "rk-a", "rack_u": {"u": 1}})[0], 200, "move and place in one write")
        clone = self.req("POST", "/api/v2/shelf/items/%s/clone" % a["id"], {})[2]["items"][0]
        self.assertNotIn("rack_u", clone)
        self.assertNotIn("rack_u", self.patch(a["id"], {"archived": True})[2])
        self.patch(a["id"], {"archived": False, "rack_u": {"u": 1}})
        self.req("POST", "/api/v2/shelf/items/batch", {"ids": [a["id"]], "set": {"location": "booth"}})
        self.assertNotIn("rack_u", self.req("GET", "/api/v2/shelf/items/" + a["id"])[2])

    def test_rack_view_and_location_guard(self):
        a = self.new({"name": "Amp", "location": "rk-a", "rack_u": {"u": 10, "height": 3}})
        self.new({"name": "Patch panel", "location": "rk-a", "rack_u": {"u": 1}})
        loose = self.new({"name": "Spare amp", "location": "rk-a"})
        v = self.req("GET", "/api/v2/shelf/locations/rk-a/rack", user="val")[2]
        self.assertEqual((v["u_height"], v["numbering"]), (12, "bottom"))
        self.assertEqual([(u["name"], u["u"], u["height"]) for u in v["units"]], [("Amp", 10, 3), ("Patch panel", 1, 1)])
        self.assertEqual([u["id"] for u in v["unplaced"]], [loose["id"]])
        self.assertEqual(self.req("GET", "/api/v2/shelf/locations/rk-b/rack")[2]["u_height"], 42)
        self.assertEqual(self.req("GET", "/api/v2/shelf/locations/booth/rack")[2]["code"], "not_a_rack")
        self.assertEqual(self.req("GET", "/api/v2/shelf/locations/nowhere/rack")[0], 404)
        shrink = [LOCS[0], dict(LOCS[1], u_height=8), LOCS[2]]
        st, _, b = self.req("PUT", "/api/v2/shelf/locations", {"locations": shrink})
        self.assertEqual((st, b["code"], b["details"]["items"]), (409, "rack_in_use", [a["id"]]))
        unrack = [LOCS[0], dict(LOCS[1], kind="storage"), LOCS[2]]
        self.assertEqual(self.req("PUT", "/api/v2/shelf/locations", {"locations": unrack})[0], 409)
        self.patch(a["id"], {"rack_u": None})
        self.assertEqual(self.req("PUT", "/api/v2/shelf/locations", {"locations": shrink})[0], 200)


if __name__ == "__main__":
    unittest.main()
