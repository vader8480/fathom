"""ASSETS › Locations: the location tree, the location page with its rack elevation, and Move (SPEC §6.18,
FR-AIM-11..13).

An editor adds a 12U rack inside a room from the form, lands on its page with a front and rear elevation,
places an asset by clicking a free unit and takes it out again; Move on an asset page puts it in the rack at a
chosen unit and its Overview shows the rack position; at m the rack page has no horizontal scroll; a
volunteer (dashboard answered with the view and circulate capabilities) gets no New, Edit or placing.
Skips without Chrome (set ``FATHOM_CHROME``).
"""
from __future__ import annotations

import json
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase


class AssetLocationsUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AssetLocationsUi, cls).setUpClass()
        cls._api("PUT", "/api/v2/shelf/locations", {"locations": [
            {"id": "church", "name": "Church", "kind": "building"}, {"id": "booth", "name": "Booth", "kind": "room", "parent": "church"},
            {"id": "rk-main", "name": "Main rack", "kind": "rack", "parent": "booth", "u_height": 8}]})

    @classmethod
    def _api(cls, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def _ok(self, pg) -> None:
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)

    def _set(self, pg, el_id: str, value: str) -> None:
        pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); })"
              "(document.getElementById(%s))" % (json.dumps(value), json.dumps(el_id)))

    def test_add_rack_place_and_unrack(self):
        amp = self._api("POST", "/api/v2/shelf/items", {"name": "Amp", "category": "audio", "location": "booth"})
        with self.open("/assets#/locations", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.querySelector('#as-loc-table tr[data-loc=booth]') && !!document.getElementById('as-loc-new')")
            pg.click("#as-loc-new")
            pg.wait_for("!!document.getElementById('as-loc-dlg')")
            self.assertTrue(pg.js("document.getElementById('as-loc-f-rackbox').hidden"))
            self._set(pg, "as-loc-f-name", "Side rack")
            self._set(pg, "as-loc-f-parent", "booth")
            self._set(pg, "as-loc-f-kind", "rack")
            self.assertFalse(pg.js("document.getElementById('as-loc-f-rackbox').hidden"))
            self._set(pg, "as-loc-f-u_height", "12")
            pg.click("#as-loc-dlg [data-act=save]")
            pg.wait_for("location.hash === '#/locations/side-rack' && !!document.getElementById('as-rack-front')")
            self.assertEqual(pg.js("document.querySelectorAll('#as-rack-front .as-rack-free').length"), 12)
            self.assertEqual(pg.js("document.querySelectorAll('#as-rack-rear .as-rack-free').length"), 12)
        self._api("PATCH", "/api/v2/shelf/items/" + amp["id"], {"location": "side-rack"})
        with self.open("/assets#/locations/side-rack", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.querySelector('#as-rack-unplaced tr[data-item=%s]')" % amp["id"])
            pg.click("#as-rack-front .as-rack-free[data-u='5']")
            pg.wait_for("!!document.getElementById('as-rk-dlg')")
            self._set(pg, "as-rk-item", amp["id"])
            self.assertEqual(pg.js("document.getElementById('as-rk-u').value"), "5")
            pg.click("#as-rk-dlg [data-act=place]")
            pg.wait_for("!!document.querySelector('#as-rack-front .as-rack-unit[data-item=%s]')" % amp["id"])
            self.assertEqual(pg.js("document.querySelector('#as-rack-front .as-rack-unit').getAttribute('data-u')"), "5")
            self.assertEqual(pg.js("document.querySelectorAll('#as-rack-front .as-rack-free').length"), 11)
            pg.shot("assets-rack-d")
            pg.click("#as-rack-front .as-rack-unit [data-act=unrack]")
            pg.wait_for("!document.querySelector('#as-rack-front .as-rack-unit') && !!document.querySelector('#as-rack-unplaced tr[data-item=%s]')" % amp["id"])
        self.assertNotIn("rack_u", self._api("GET", "/api/v2/shelf/items/" + amp["id"]))

    def test_move_into_the_rack_on_phone(self):
        dsp = self._api("POST", "/api/v2/shelf/items", {"name": "DSP", "category": "audio", "location": "booth"})
        with self.open("/assets#/assets/" + dsp["id"], "m") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-move')")
            pg.click("#as-move")
            pg.wait_for("!!document.getElementById('as-move-dlg')")
            self._set(pg, "as-move-loc", "rk-main")
            pg.wait_for("!document.getElementById('as-move-rack').hidden && document.querySelectorAll('#as-move-u option').length > 1")
            self._set(pg, "as-move-u", "3")
            pg.click("#as-move-dlg [data-act=move]")
            pg.wait_for("!document.getElementById('as-move-dlg') && /U3, front/.test((document.querySelector('dd[data-k=rack_u]') || {}).textContent || '')")
            pg.goto("#/locations/rk-main")
            pg.wait_for("!!document.querySelector('#as-rack-front .as-rack-unit[data-item=%s]')" % dsp["id"])
            self.assertLessEqual(pg.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            pg.shot("assets-rack-m")
        self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + dsp["id"])["rack_u"], {"u": 3, "face": "front"})

    def test_volunteer_reads_only(self):
        dash = self._api("GET", "/api/v2/shelf/dashboard")
        dash.update(inventory_role="volunteer", inventory_role_label="Volunteer", inventory_caps=["circulate", "view"], projects=False)
        with self.open("/assets#/locations/rk-main", "d", intercepts=[("/api/v2/shelf/dashboard", 200, dash)]) as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-rack-front')")
            self.assertFalse(pg.js("!!document.querySelector('.as-rack-free') || !!document.getElementById('as-loc-edit')"))
            self.assertTrue(pg.js("!!document.querySelector('#as-rack-front .as-rack-empty')"))
            pg.goto("#/locations")
            pg.wait_for("!!document.querySelector('#as-loc-table tr[data-loc=rk-main]')")
            self.assertFalse(pg.js("!!document.getElementById('as-loc-new')"))


if __name__ == "__main__":
    import unittest
    unittest.main()
