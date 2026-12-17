"""SHELF assets: the equipment shelf as an asset source of truth (SPEC §6.17, FR-SHELF-09..13).

Drives the real app on a ``tests/_ui.py`` server: category, lifecycle and checked-out columns with an
overdue marker and summary tile; the add form switches its type details with the category (a laptop gets
memory and OS fields, the kind follows) and saves hostname, MACs and specs; the item dialog checks a unit
out to a person and back in, and its History section lists both; at m the same flow fits the phone with
44 px targets and no horizontal page scroll. Skips without Chrome (set ``FATHOM_CHROME``).
"""
from __future__ import annotations

import json
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

SHELF = "#/campus-demo/main/shelf"
ROWS = "#shf-table tbody tr.dt-row"


def _q(s: str) -> str:
    return json.dumps(s)


class ShelfAssetsUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(ShelfAssetsUi, cls).setUpClass()
        cls.laptop = cls._api("POST", "/api/v2/shelf/items", {
            "name": "MacBook Pro 14", "category": "computer", "manufacturer": "Apple", "asset_tag": "IT-0001", "hostname": "mbp-ada",
            "specs": {"form_factor": "laptop", "ram_gb": 32, "os": "macOS"}, "warranty_until": "2028-01-31"})
        cls._api("POST", "/api/v2/shelf/items/%s/checkout" % cls.laptop["id"], {"to": "Ada Lovelace", "due": "2020-01-31"})
        cls.switch = cls._api("POST", "/api/v2/shelf/items", {
            "name": "Core switch", "category": "network", "serial": "SW-1", "macs": ["00:11:22:33:44:55"], "lifecycle": "in_use",
            "specs": {"device_role": "switch", "port_count": 48}})
        cls.ipad = cls._api("POST", "/api/v2/shelf/items", {"name": "Stage iPad", "category": "mobile", "serial": "IPAD-7"})

    @classmethod
    def _api(cls, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def _ready(self, pg, rows: int = 1) -> None:
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)
        pg.wait_for("document.querySelectorAll(%s).length >= %d" % (_q(ROWS), rows))

    def _row(self, pg, item_id: str):
        return pg.js("(function () { var o = {}; document.querySelectorAll('#shf-table tr[data-item=%s] td[data-col]').forEach(function (td) {"
                     " o[td.getAttribute('data-col')] = td.textContent; }); return o; })()" % item_id)

    def _set(self, pg, sel: str, value: str, event: str = "input") -> None:
        pg.js("(function () { var el = document.querySelector(%s); el.value = %s; el.dispatchEvent(new Event(%s, {bubbles: true})); })()"
              % (_q(sel), _q(value), _q(event)))

    def _button(self, pg, text: str) -> None:
        pg.wait_for("Array.prototype.some.call(document.querySelectorAll('.app-dialog footer button'), function (b) { return b.textContent === %s; })" % _q(text))
        pg.js("Array.prototype.filter.call(document.querySelectorAll('.app-dialog footer button'), function (b) { return b.textContent === %s; })[0].click()" % _q(text))

    def test_columns_overdue_and_summary(self) -> None:
        with self.open(SHELF, "d") as pg:
            self._ready(pg, 3)
            lap = self._row(pg, self.laptop["id"])
            self.assertEqual(lap["category"], "Computer")
            self.assertEqual(lap["lifecycle"], "In service", "picklist labels (FR-AIM-03)")
            self.assertIn("Ada Lovelace", lap["assigned_to"])
            self.assertIn("overdue", lap["assigned_to"])
            self.assertEqual(lap["status"], "Checked out")
            self.assertTrue(pg.js("!!document.querySelector('#shf-table tr[data-item=%s] .shf-overdue')" % self.laptop["id"]))
            sw = self._row(pg, self.switch["id"])
            self.assertEqual((sw["category"], sw["lifecycle"]), ("Network", "In service"))
            tile = pg.js("document.querySelector('#shf-summary [data-k=checked_out]').textContent")
            self.assertIn("1 overdue", tile)
            self.assertTrue(pg.js("document.querySelector('#shf-summary [data-k=checked_out]').classList.contains('shf-tile-warn')"))
            cols = pg.js("Array.prototype.map.call(document.querySelectorAll('#shf-table thead th[data-col]'), function (th) { return th.getAttribute('data-col'); })")
            for hidden in ("hostname", "macs", "ip", "owner", "warranty", "po"):
                self.assertNotIn(hidden, cols, "hidden by default")
            for shown in ("category", "lifecycle", "assigned_to"):
                self.assertIn(shown, cols)
            self.assertTrue(pg.js("!!document.getElementById('shf-fl-category') && !!document.getElementById('shf-fl-lifecycle')"))
            pg.shot("shelf-assets-d")

            pg.click("#shf-table tr[data-item=%s] .shf-name" % self.laptop["id"])
            pg.wait_for("!!document.getElementById('shf-assignment')")
            self.assertIn("Ada Lovelace", pg.js("document.getElementById('shf-assignment').textContent"))
            dl = pg.js("document.querySelector('.shf-dl').textContent")
            for text in ("mbp-ada", "32 GB", "laptop", "2028-01-31", "Computer"):
                self.assertIn(text, dl)
            self.assertTrue(pg.js("!!document.getElementById('shf-checkin')"))
            self.assertFalse(pg.js("!!document.getElementById('shf-checkout')"))

    def test_add_form_follows_category(self) -> None:
        with self.open(SHELF, "d") as pg:
            self._ready(pg, 3)
            pg.click("#shf-add")
            pg.wait_for("!!document.querySelector('.app-dialog #shf-f-category')")
            self.assertFalse(pg.js("!!document.getElementById('shf-spec-ram_gb')"))
            self._set(pg, ".app-dialog #shf-f-category", "computer", "change")
            pg.wait_for("!!document.getElementById('shf-spec-ram_gb')")
            self.assertEqual(pg.js("document.querySelector('.app-dialog #shf-f-kind').value"), "computer", "the kind follows the category")
            self._set(pg, "#shf-f-name", "ThinkPad X1")
            self._set(pg, "#shf-f-hostname", "x1-lab-01")
            self._set(pg, "#shf-f-macs", "AA-BB-CC-DD-EE-01, aabb.ccdd.ee02")
            self._set(pg, "#shf-spec-ram_gb", "16")
            self._set(pg, "#shf-spec-form_factor", "laptop", "change")
            self._set(pg, "#shf-spec-encrypted", "true", "change")
            self.assertTrue(pg.js("document.getElementById('shf-f-quantity').disabled"), "a hostname makes it one unit")
            pg.shot("shelf-assets-add-d")
            self._set(pg, ".app-dialog #shf-f-category", "mobile", "change")
            pg.wait_for("!!document.getElementById('shf-spec-imei') && !document.getElementById('shf-spec-ram_gb')")
            self._set(pg, ".app-dialog #shf-f-category", "computer", "change")
            pg.wait_for("document.getElementById('shf-spec-ram_gb').value === '16'", 5)
            pg.click(".app-dialog footer button.primary")
            pg.wait_for("Array.prototype.some.call(document.querySelectorAll('#shf-table .shf-name'), function (b) { return b.textContent === 'ThinkPad X1'; })")
        item = [i for i in self._api("GET", "/api/v2/shelf")["items"] if i["name"] == "ThinkPad X1"][0]
        self.assertEqual((item["category"], item["kind"], item["hostname"]), ("computer", "computer", "x1-lab-01"))
        self.assertEqual(item["macs"], ["aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"])
        self.assertEqual(item["specs"], {"form_factor": "laptop", "ram_gb": 16, "encrypted": True})

    def _checkout_flow(self, pg, size: str) -> None:
        pg.click("#shf-table tr[data-item=%s] .shf-name" % self.ipad["id"])
        pg.click("#shf-checkout")
        pg.wait_for("!!document.getElementById('shf-co-to')")
        self._set(pg, "#shf-co-to", "Grace Hopper")
        self._set(pg, "#shf-co-due", "2099-12-31")
        self._set(pg, "#shf-co-note", "Sunday stage")
        if size == "m":
            self.assertEqual(pg.page_hscroll(), 0)
            small = pg.js("Array.prototype.filter.call(document.querySelectorAll('.app-dialog input, .app-dialog select, .app-dialog footer button'), function (b) {"
                          " var r = b.getBoundingClientRect(); return r.width > 0 && r.height < 44; }).map(function (b) { return b.id || b.className; })")
            self.assertEqual(small, [], "44 px targets in the check-out dialog")
        pg.shot("shelf-checkout-" + size)
        self._button(pg, "Check out")
        pg.wait_for("(document.querySelector('#shf-table tr[data-item=%s] td[data-col=status]') || {}).textContent === 'Checked out'" % self.ipad["id"])
        it = self._api("GET", "/api/v2/shelf/items/" + self.ipad["id"])
        self.assertEqual((it["assignment"]["to"], it["assignment"]["due"], it["lifecycle"]), ("Grace Hopper", "2099-12-31", "in_use"))

        pg.click("#shf-table tr[data-item=%s] .shf-name" % self.ipad["id"])
        pg.click("#shf-checkin")
        pg.wait_for("!!document.getElementById('shf-ci-condition')")
        cond = "fair" if size == "d" else "poor"
        self._set(pg, "#shf-ci-condition", cond, "change")
        self._button(pg, "Check in")
        pg.wait_for("(document.querySelector('#shf-table tr[data-item=%s] td[data-col=status]') || {}).textContent === 'Free'" % self.ipad["id"])
        it = self._api("GET", "/api/v2/shelf/items/" + self.ipad["id"])
        self.assertNotIn("assignment", it)
        self.assertEqual(it["condition"], cond)

        pg.click("#shf-table tr[data-item=%s] .shf-name" % self.ipad["id"])
        pg.wait_for("!!document.getElementById('shf-history-box')")
        if size == "m":
            pg.wait_for("!document.querySelector('.app-toast')", 15)
        pg.click("#shf-history-box > summary")
        pg.wait_for("document.querySelectorAll('#shf-history li.shf-ev').length >= 3")
        texts = pg.js("Array.prototype.map.call(document.querySelectorAll('#shf-history .shf-ev-text'), function (e) { return e.textContent; })")
        self.assertEqual(texts[:2], ["Checked in from Grace Hopper", "Checked out to Grace Hopper, due 2099-12-31"])
        self.assertIn("condition: ", pg.js("document.querySelector('#shf-history li.shf-ev[data-action=checked_in] .shf-ev-detail').textContent"))
        if size == "m":
            self.assertEqual(pg.page_hscroll(), 0)
            self.assertGreaterEqual(pg.rect("#shf-history-box > summary")["height"], 44)
        pg.shot("shelf-history-" + size)
        pg.press("Escape")
        pg.wait_for("!document.getElementById('shf-history-box')")

    def test_checkout_checkin_history_desktop(self) -> None:
        with self.open(SHELF, "d") as pg:
            self._ready(pg, 3)
            self._checkout_flow(pg, "d")

    def test_checkout_checkin_history_phone(self) -> None:
        with self.open(SHELF, "m") as pg:
            self._ready(pg, 3)
            self.assertEqual(pg.page_hscroll(), 0)
            self._checkout_flow(pg, "m")

    def test_phone_form_type_details(self) -> None:
        with self.open(SHELF, "m") as pg:
            self._ready(pg, 3)
            pg.click("#shf-table tr[data-item=%s] .shf-name" % self.switch["id"])
            pg.click("#shf-edit")
            pg.wait_for("!!document.getElementById('shf-spec-port_count')")
            self.assertEqual(pg.js("document.getElementById('shf-spec-port_count').value"), "48")
            self.assertEqual(pg.js("document.getElementById('shf-f-macs').value"), "00:11:22:33:44:55")
            self.assertEqual(pg.page_hscroll(), 0)
            small = pg.js("Array.prototype.filter.call(document.querySelectorAll('#shf-specs input, #shf-specs select, .app-dialog #shf-f-category, #shf-f-lifecycle'),"
                          " function (b) { return b.getBoundingClientRect().height < 44; }).length")
            self.assertEqual(small, 0, "44 px form targets on touch")
            pg.shot("shelf-assets-edit-m")
