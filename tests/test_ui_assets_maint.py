"""ASSETS › Maintenance: the asset page's Maintenance tab (SPEC §6.18, FR-AIM-46, FR-AIM-50..52).

Logging a lamp change on a moving light through the dialog takes one lamp from the linked stock item (the
ledger line names the record) and resets the lamp hours; a damaged check-in shows **Log repair** in the
asset header, prefilled with the damage note, and "Back in service" returns the asset to In stock; a record
is corrected (the earlier version stays in the file) and voided; a volunteer (dashboard answered with the
view and circulate capabilities) sees the records without costs or edit controls, and at m the tab has no
horizontal scroll. Skips without Chrome (set ``FATHOM_CHROME``).
"""
from __future__ import annotations

import json
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

MT_ROWS = "#as-maint tbody tr.dt-row"


class AssetMaintenanceUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AssetMaintenanceUi, cls).setUpClass()
        cls._api("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "store", "name": "AV store"}, {"id": "stage", "name": "Stage"}]})
        cls.lamp = cls._api("POST", "/api/v2/shelf/stock", {"sku": "HPL-575", "description": "HPL 575 W lamp", "category": "lamp",
                                                            "default_location": "store"})
        cls._api("POST", "/api/v2/shelf/stock/%s/tx" % cls.lamp["id"], {"type": "receive", "qty": 4, "to": "store"})

    @classmethod
    def _api(cls, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def _fixture(self, name: str, hours: int = 900):
        return self._api("POST", "/api/v2/shelf/items", {"name": name, "category": "lighting", "location": "stage",
                                                         "specs": {"lamp_type": self.lamp["id"], "lamp_hours": hours}})

    def _ok(self, pg) -> None:
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)

    def _set(self, pg, sel: str, value: str) -> None:
        pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event('change', {bubbles: true})); })(document.querySelector(%s))"
              % (json.dumps(value), json.dumps(sel)))

    def _on_hand(self) -> float:
        return self._api("GET", "/api/v2/shelf/stock/" + self.lamp["id"])["levels"].get("store", 0)

    def test_lamp_change_takes_a_lamp_and_resets_hours(self):
        fx = self._fixture("Moving light 1", 1840)
        before = self._on_hand()
        with self.open("/assets#/assets/%s/maintenance" % fx["id"], "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-mt-new') && !!document.getElementById('as-maint')")
            self.assertIn("1840", pg.js("document.getElementById('as-mt-summary').textContent"))
            pg.click("#as-mt-new")
            pg.wait_for("!!document.getElementById('as-mt-dlg')")
            self.assertTrue(pg.js("document.getElementById('as-mt-lampbox').hidden"), "lamp options only for a lamp change")
            self._set(pg, "#as-mt-type", "lamp_change")
            self.assertFalse(pg.js("document.getElementById('as-mt-lampbox').hidden"))
            self.assertTrue(pg.js("document.getElementById('as-mt-issue').checked && document.getElementById('as-mt-reset').checked"))
            pg.js("document.getElementById('as-mt-desc').value = 'Replaced HPL 575'; document.getElementById('as-mt-cost').value = '24.00'")
            pg.shot("assets-maint-lamp-d")
            pg.click("#as-mt-dlg [data-act=save]")
            pg.wait_for("!document.getElementById('as-mt-dlg') && document.querySelectorAll(%s).length === 1" % json.dumps(MT_ROWS))
            self.assertEqual(self._on_hand(), before - 1)
            self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + fx["id"])["specs"]["lamp_hours"], 0)
            led = self._api("GET", "/api/v2/shelf/stock/%s/ledger" % self.lamp["id"])["transactions"][0]
            rec = self._api("GET", "/api/v2/shelf/items/%s/maintenance" % fx["id"])["records"][0]
            self.assertEqual(led["ref"], {"maintenance": rec["id"]})
            self.assertIn("$24.00", pg.js("document.getElementById('as-mt-totals').textContent"))
            pg.shot("assets-maint-d")

    def test_log_repair_after_damage_then_correct_and_void(self):
        fx = self._fixture("Moving light 2")
        self._api("POST", "/api/v2/shelf/items/%s/checkout" % fx["id"], {"to": "Youth"})
        self._api("POST", "/api/v2/shelf/items/%s/checkin" % fx["id"], {"damaged": True, "note": "Yoke bent"})
        with self.open("/assets#/assets/" + fx["id"], "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-log-repair')")
            pg.click("#as-log-repair")
            pg.wait_for("!!document.getElementById('as-mt-dlg')")
            self.assertEqual(pg.js("document.getElementById('as-mt-type').value"), "repair")
            self.assertEqual(pg.js("document.getElementById('as-mt-desc').value"), "Repaired: Yoke bent")
            self.assertTrue(pg.js("document.getElementById('as-mt-back').checked"))
            pg.js("document.getElementById('as-mt-down').value = '1.5'")
            pg.click("#as-mt-dlg [data-act=save]")
            pg.wait_for("document.querySelector('#as-mt-dlg .err') && !document.querySelector('#as-mt-dlg .err').hidden"
                        " || /whole number/.test(document.getElementById('as-mt-dlg').textContent)")
            pg.js("document.getElementById('as-mt-down').value = '2'")
            pg.click("#as-mt-dlg [data-act=save]")
            pg.wait_for("!document.getElementById('as-mt-dlg') && !document.getElementById('as-log-repair')")
            it = self._api("GET", "/api/v2/shelf/items/" + fx["id"])
            self.assertEqual((it.get("lifecycle", "in_stock"), it["condition"]), ("in_stock", "good"))

            pg.goto("#/assets/%s/maintenance" % fx["id"])
            pg.wait_for("document.querySelectorAll(%s).length === 1" % json.dumps(MT_ROWS))
            self.assertFalse(pg.js("!!document.getElementById('as-mt-damage')"), "the repair answers the damage report")
            pg.click("%s [data-act=edit]" % MT_ROWS)
            pg.wait_for("!!document.getElementById('as-mt-dlg')")
            pg.js("document.getElementById('as-mt-desc').value = 'Yoke replaced'")
            pg.click("#as-mt-dlg [data-act=save]")
            pg.wait_for("!document.getElementById('as-mt-dlg') && /Yoke replaced/.test(document.getElementById('as-maint').textContent)")
            self.assertIn("edited", pg.js("document.querySelector('%s td[data-col=description]').textContent" % MT_ROWS))
            pg.click("%s [data-act=void]" % MT_ROWS)
            pg.wait_for("!!document.getElementById('as-mt-void-dlg')")
            pg.js("document.getElementById('as-mt-void-reason').value = 'Wrong fixture'")
            pg.click("#as-mt-void-dlg [data-act=void]")
            pg.wait_for("!document.getElementById('as-mt-void-dlg') && document.querySelectorAll(%s).length === 0" % json.dumps(MT_ROWS))
            pg.goto("#/assets/%s/history" % fx["id"])
            pg.wait_for("/Maintenance voided/.test((document.getElementById('as-history') || {}).textContent || '')")

    def test_volunteer_sees_records_without_costs(self):
        fx = self._fixture("Moving light 3")
        self._api("POST", "/api/v2/shelf/items/%s/maintenance" % fx["id"], {"type": "inspection", "description": "Annual check", "cost": 80})
        dash = self._api("GET", "/api/v2/shelf/dashboard")
        dash.update(inventory_role="volunteer", inventory_role_label="Volunteer", inventory_caps=["circulate", "view"], projects=False)
        with self.open("/assets#/assets/%s/maintenance" % fx["id"], "m", intercepts=[("/api/v2/shelf/dashboard", 200, dash)]) as pg:
            self._ok(pg)
            pg.wait_for("document.querySelectorAll(%s).length === 1" % json.dumps(MT_ROWS))
            self.assertFalse(pg.js("!!document.getElementById('as-mt-new') || !!document.querySelector('#as-maint [data-act=edit]')"))
            self.assertFalse(pg.js("!!document.querySelector('#as-maint th[data-col=cost]')"))
            self.assertNotIn("$", pg.js("document.getElementById('as-mt-summary').textContent"))
            self.assertLessEqual(pg.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            pg.shot("assets-maint-m")


if __name__ == "__main__":
    import unittest
    unittest.main()
