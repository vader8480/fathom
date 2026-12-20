"""ASSETS › Audits: the Audits view and the audit session screen (SPEC §6.18, FR-AIM-60..63).

An editor starts an audit of a location from the Audits view, records scans (found, not expected here, no
match) with the scan box and sees the progress line and lists update, then completes it moving the unexpected
asset and marking the one not found as Missing; at m the session screen has no horizontal scroll and the
dashboard shows the Not audited tile; a volunteer (dashboard answered with the view and circulate
capabilities) can open an audit but gets no Start, scan box or Complete. Skips without Chrome (set
``FATHOM_CHROME``).
"""
from __future__ import annotations

import json
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase


class AssetAuditUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AssetAuditUi, cls).setUpClass()
        cls._api("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "hall", "name": "Fellowship hall"}, {"id": "stage", "name": "Stage", "parent": "hall"},
                                                                  {"id": "office", "name": "Office"}, {"id": "loft", "name": "Loft"}]})

    @classmethod
    def _api(cls, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def _new(self, name: str, loc: str):
        return self._api("POST", "/api/v2/shelf/items", {"name": name, "category": "audio", "location": loc})

    def _ok(self, pg) -> None:
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)

    def _record(self, pg, code: str, result: str) -> None:
        pg.js("(function (el) { el.value = %s; el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); })"
              "(document.getElementById('as-au-scan'))" % json.dumps(code))
        pg.wait_for("(document.getElementById('as-au-last') || {}).getAttribute && document.getElementById('as-au-last').getAttribute('data-result') === %s"
                    " && document.getElementById('as-au-scan').value === ''" % json.dumps(result))

    def test_start_scan_and_complete(self):
        a = self._new("Hall speaker L", "hall")
        b = self._new("Hall speaker R", "stage")
        lost = self._new("Hall DI box", "stage")
        stray = self._new("Office mic", "office")
        with self.open("/assets#/audits", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-au-start') && document.querySelectorAll('#as-au-loc option').length > 1")
            pg.js("(function (el) { el.value = 'hall'; el.dispatchEvent(new Event('change', {bubbles: true})); })(document.getElementById('as-au-loc'))")
            pg.click("#as-au-start")
            pg.wait_for("!!document.getElementById('as-au-scan') && !!document.getElementById('as-au-expected')")
            self.assertIn("0 of 3 found", pg.js("document.getElementById('as-au-progress').textContent"))
            self._record(pg, a["asset_tag"], "found")
            self._record(pg, b["asset_tag"].lower(), "found")
            self._record(pg, stray["asset_tag"], "unexpected")
            self._record(pg, "NOT-A-TAG", "unknown")
            self._record(pg, a["asset_tag"], "duplicate")
            self.assertEqual(pg.js("document.getElementById('as-au-progress').textContent"), "2 of 3 found \u00B7 1 not found \u00B7 1 unexpected \u00B7 1 unknown")
            self.assertEqual(pg.js("document.querySelector('#as-au-expected tr[data-item=%s]').getAttribute('data-status')" % lost["id"]), "not_found")
            self.assertTrue(pg.js("!!document.querySelector('#as-au-unexpected tr[data-item=%s]')" % stray["id"]))
            self.assertIn("NOT-A-TAG", pg.js("document.getElementById('as-au-unknown').textContent"))
            pg.shot("assets-audit-d")
            pg.click("#as-au-complete")
            pg.wait_for("!!document.getElementById('as-au-done-dlg')")
            self.assertTrue(pg.js("document.getElementById('as-au-move').checked"))
            self.assertFalse(pg.js("document.getElementById('as-au-missing').checked"), "marking missing is opt-in")
            pg.js("document.getElementById('as-au-missing').click()")
            pg.click("#as-au-done-dlg [data-act=complete]")
            pg.wait_for("!document.getElementById('as-au-done-dlg') && /Completed/.test((document.getElementById('as-au-state') || {}).textContent || '')")
            self.assertFalse(pg.js("!!document.getElementById('as-au-scan')"))
        self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + stray["id"])["location"], "hall")
        self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + lost["id"])["lifecycle"], "lost")
        self.assertIn("audited", self._api("GET", "/api/v2/shelf/items/" + a["id"]))

    def test_phone_session_and_dashboard_tile(self):
        self._new("Loft light 1", "loft")
        light = self._new("Loft light 2", "loft")
        au = self._api("POST", "/api/v2/shelf/audits", {"location": "loft"})["audit"]["id"]
        with self.open("/assets#/audits/" + au, "m") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-au-scan')")
            self._record(pg, light["asset_tag"], "found")
            self.assertIn("1 of 2 found", pg.js("document.getElementById('as-au-progress').textContent"))
            self.assertLessEqual(pg.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            pg.shot("assets-audit-m")
            pg.goto("#/dashboard")
            pg.wait_for("!!document.querySelector('#as-tiles a.as-tile[data-k=not_audited]')")
            self.assertIn("f.status=not_audited", pg.js("document.querySelector('#as-tiles a.as-tile[data-k=not_audited]').getAttribute('href')"))

    def test_volunteer_sees_the_audit_read_only(self):
        self._new("Office phone", "office")
        au = self._api("POST", "/api/v2/shelf/audits", {"location": "office"})["audit"]["id"]
        dash = self._api("GET", "/api/v2/shelf/dashboard")
        dash.update(inventory_role="volunteer", inventory_role_label="Volunteer", inventory_caps=["circulate", "view"], projects=False)
        with self.open("/assets#/audits", "d", intercepts=[("/api/v2/shelf/dashboard", 200, dash)]) as pg:
            self._ok(pg)
            pg.wait_for("!!document.querySelector('#as-audits tr[data-audit=%s]')" % au)
            self.assertFalse(pg.js("!!document.getElementById('as-au-start')"))
            pg.goto("#/audits/" + au)
            pg.wait_for("!!document.getElementById('as-au-expected')")
            self.assertFalse(pg.js("!!document.getElementById('as-au-scan') || !!document.getElementById('as-au-complete')"))
        self._api("POST", "/api/v2/shelf/audits/%s/cancel" % au)


if __name__ == "__main__":
    import unittest
    unittest.main()
