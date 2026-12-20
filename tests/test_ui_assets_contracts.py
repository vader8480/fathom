"""ASSETS › Contracts: the contracts and licences lists, the record page and the asset Coverage card
(SPEC §6.18, FR-AIM-70..72).

An editor adds a support contract ending in 20 days from the form, lands on its page (Ending soon), adds an
asset by tag, finds it under "Ending in 30 days", sees it on the asset's Coverage card and follows the
dashboard tile; a licence over its seat count shows the warning, keeps its key behind Show, and at m the
record page has no horizontal scroll; a volunteer (dashboard answered with the view and circulate
capabilities) gets no New, Edit or Add asset. Skips without Chrome (set ``FATHOM_CHROME``).
"""
from __future__ import annotations

import json
import urllib.request
from datetime import date, timedelta

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


class AssetContractsUi(UiCase):

    @classmethod
    def _api(cls, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def _new(self, name: str):
        return self._api("POST", "/api/v2/shelf/items", {"name": name, "category": "audio"})

    def _ok(self, pg) -> None:
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)

    def _set(self, pg, el_id: str, value: str) -> None:
        pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); })"
              "(document.getElementById(%s))" % (json.dumps(value), json.dumps(el_id)))

    def test_add_contract_link_asset_and_coverage(self):
        desk = self._new("FOH console")
        with self.open("/assets#/contracts", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-ct-new') && !!document.getElementById('as-ct-table')")
            pg.click("#as-ct-new")
            pg.wait_for("!!document.getElementById('as-ct-dlg')")
            pg.click("#as-ct-dlg [data-act=save]")
            pg.wait_for("!document.querySelector('#as-ct-dlg .as-dlg-err').hidden")
            self.assertIn("name", pg.js("document.querySelector('#as-ct-dlg .as-dlg-err').textContent"))
            self._set(pg, "as-ct-f-name", "Console support")
            self._set(pg, "as-ct-f-kind", "support")
            self._set(pg, "as-ct-f-end", day(20))
            self._set(pg, "as-ct-f-cost", "1200")
            pg.click("#as-ct-dlg [data-act=save]")
            pg.wait_for("!document.getElementById('as-ct-dlg') && !!document.getElementById('as-ct-state')")
            self.assertIn("Ending soon", pg.js("document.getElementById('as-ct-state').textContent"))
            self._set(pg, "as-ct-code", desk["asset_tag"].lower())
            pg.click("#as-ct-add")
            pg.wait_for("!!document.querySelector('#as-ct-assets-table tr[data-item=%s]')" % desk["id"])
            pg.shot("assets-contract-d")
            pg.goto("#/contracts?within=30")
            pg.wait_for("document.querySelectorAll('#as-ct-table tr[data-rec]').length === 1")
            self.assertEqual(pg.js("document.getElementById('as-ct-within').value"), "30")
            pg.goto("#/assets/" + desk["id"])
            pg.wait_for("!!document.getElementById('as-coverage') && !document.getElementById('as-coverage').hidden")
            self.assertIn("Console support", pg.js("document.getElementById('as-coverage').textContent"))
            pg.goto("#/dashboard")
            pg.wait_for("!!document.querySelector('#as-tiles a.as-tile[data-k=contracts_expiring]')")
            self.assertGreaterEqual(int(pg.js("document.querySelector('#as-tiles a[data-k=contracts_expiring] .as-tile-n').textContent")), 1)
            pg.click("#as-tiles a[data-k=contracts_expiring]")
            pg.wait_for("location.hash === '#/contracts?within=90' && !!document.querySelector('#as-ct-table tr[data-rec]')")

    def test_license_seats_and_key_on_phone(self):
        a, b = self._new("Playback PC 1"), self._new("Playback PC 2")
        li = self._api("POST", "/api/v2/shelf/licenses", {"name": "Show control", "seats": 1, "key": "SECRET-KEY-42", "expires": day(300),
                                                           "assets": [a["id"], b["id"]]})
        with self.open("/assets#/contracts/" + li["id"], "m") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-ct-key')")
            self.assertTrue(pg.js("document.getElementById('as-ct-key').hidden"))
            pg.click("#as-ct-key-show")
            self.assertFalse(pg.js("document.getElementById('as-ct-key').hidden"))
            self.assertIn("(over)", pg.js("document.getElementById('as-ct-details').textContent"))
            self.assertLessEqual(pg.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            pg.shot("assets-licence-m")
            pg.goto("#/contracts?kind=licenses")
            pg.wait_for("!!document.querySelector('#as-ct-table tr[data-rec=%s]')" % li["id"])
            self.assertIn("2 of 1", pg.js("document.querySelector('#as-ct-table tr[data-rec=%s]').textContent" % li["id"]))

    def test_volunteer_reads_only(self):
        c = self._api("POST", "/api/v2/shelf/contracts", {"kind": "lease", "name": "Projector lease", "end": day(400)})
        dash = self._api("GET", "/api/v2/shelf/dashboard")
        dash.update(inventory_role="volunteer", inventory_role_label="Volunteer", inventory_caps=["circulate", "view"], projects=False)
        with self.open("/assets#/contracts", "d", intercepts=[("/api/v2/shelf/dashboard", 200, dash)]) as pg:
            self._ok(pg)
            pg.wait_for("!!document.querySelector('#as-ct-table tr[data-rec=%s]')" % c["id"])
            self.assertFalse(pg.js("!!document.getElementById('as-ct-new')"))
            pg.goto("#/contracts/" + c["id"])
            pg.wait_for("!!document.getElementById('as-ct-details')")
            self.assertFalse(pg.js("!!document.getElementById('as-ct-edit') || !!document.getElementById('as-ct-code')"))


if __name__ == "__main__":
    import unittest
    unittest.main()
