"""SHELF: the equipment shelf view (``#/<project>/<room>/shelf[/<item>]``) and the Add gear shelf tab.

Drives the real app on a ``tests/_ui.py`` server with a seeded shelf: the table and summary tiles show
live allocation (a pool partly in use, a serialized console double-booked across two projects, a draft
placement that does not count); the item dialog lists placements with links and a stable link; Add item
creates a shelf item; Place in this project adds a linked device (``inventory.item``, ``count``) with its
own short code; the Add gear dialog's Equipment shelf tab places through the same dialog and warns before
over-allocating; at m the shelf is cards with 44 px targets and no horizontal page scroll. Skips without
Chrome (set ``FATHOM_CHROME``).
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


class ShelfUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(ShelfUi, cls).setUpClass()
        cls.mics = cls._api("POST", "/api/v2/shelf/items", {"name": "SM58 pool", "manufacturer": "Shure", "model": "SM58", "kind": "mic", "quantity": 10})
        cls.desk = cls._api("POST", "/api/v2/shelf/items", {"name": "CL5 console", "manufacturer": "Yamaha", "model": "CL5", "serial": "CL5-0001"})
        cls._api("POST", "/api/v2/projects/campus-demo/shelf/place", {"item": cls.mics["id"], "count": 4})
        cls._api("POST", "/api/v2/projects/campus-demo/shelf/place", {"item": cls.desk["id"]})
        cls._api("POST", "/api/v2/projects/sunday-demo/shelf/place", {"item": cls.desk["id"], "force": True})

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

    def _tile(self, pg, key: str) -> int:
        return int(pg.js("document.querySelector('#shf-summary [data-k=%s] .shf-tile-n').textContent" % key))

    def _campus_devices(self):
        return self._api("GET", "/api/v2/projects/campus-demo")["doc"]["devices"]

    def test_list_summary_conflicts_and_item_dialog(self) -> None:
        with self.open(SHELF, "d") as pg:
            self._ready(pg, 2)
            mics = self._row(pg, self.mics["id"])
            self.assertEqual(mics["allocated"], "4")
            self.assertEqual(mics["available"], "6")
            self.assertEqual(mics["status"], "Assigned")
            self.assertEqual((mics["reserved"], mics["installed"]), ("4", "0"), "a fresh placement is reserved, not installed")
            self.assertGreaterEqual(self._tile(pg, "reserved"), 4)
            self.assertIn("reserved while the device is planned or spare", pg.js("document.getElementById('shf-help').textContent"))
            title = self._api("GET", "/api/v2/projects/campus-demo")["doc"]["meta"]["title"]
            self.assertIn(title, mics["placed"])
            desk = self._row(pg, self.desk["id"])
            self.assertEqual(desk["status"], "\u26a0 Double-booked")
            self.assertTrue(pg.js("!!document.querySelector('#shf-table tr[data-item=%s] .shf-chip-double')" % self.desk["id"]))
            self.assertGreaterEqual(self._tile(pg, "conflicts"), 1)
            self.assertTrue(pg.js("document.querySelector('#shf-summary [data-k=conflicts]').classList.contains('shf-tile-warn')"))
            cols = pg.js("Array.prototype.map.call(document.querySelectorAll('#shf-table thead th[data-col]'), function (th) { return th.getAttribute('data-col'); })")
            for hidden in ("vendor", "cost", "id", "asset_tag"):
                self.assertNotIn(hidden, cols, "hidden by default")
            pg.shot("shelf-d")

            pg.click("#shf-table tr[data-item=%s] .shf-name" % self.mics["id"])
            pg.wait_for("!!document.getElementById('shf-deployments')")
            self.assertIn("/shelf/" + self.mics["id"], pg.js("location.hash"))
            lines = pg.js("Array.prototype.map.call(document.querySelectorAll('#shf-deployments li'), function (li) { return li.textContent; })")
            self.assertEqual(len(lines), 1, lines)
            self.assertIn("4 \u00d7", lines[0])
            self.assertIn("reserved (planned)", lines[0])
            self.assertTrue(pg.js("!!document.querySelector('#shf-deployments .shf-chip-reserved')"))
            href = pg.js("document.querySelector('#shf-deployments a.shf-dep-link').getAttribute('href')")
            self.assertTrue(href.startswith("#/campus-demo//devices/"), href)
            self.assertEqual(pg.js("document.querySelector('.shf-detail .shf-avail').textContent"), "6 of 10 free")
            for b in ("shf-place", "shf-copy", "shf-edit", "shf-archive-one"):
                self.assertTrue(pg.js("!!document.getElementById(%s)" % _q(b)), b)
            self.assertFalse(pg.js("!!document.getElementById('shf-purge')"), "no purge while units are placed")
            pg.shot("shelf-item-d")
            pg.press("Escape")
            pg.wait_for("!document.getElementById('shf-deployments')")
            pg.wait_for("location.hash.indexOf('/shelf/') < 0")

            # the stable link opens the same dialog after a reload
            pg.goto(SHELF + "/" + self.desk["id"])
            pg.wait_for("!!document.getElementById('shf-deployments')")
            text = pg.js("document.querySelector('.shf-detail .shf-avail').textContent")
            self.assertEqual(text, "Double-booked on 2 placements")
            self.assertEqual(pg.js("document.querySelectorAll('#shf-deployments li').length"), 2)

    def test_add_item_then_place_in_project(self) -> None:
        before = {d["id"] for d in self._campus_devices()}
        with self.open(SHELF, "d") as pg:
            self._ready(pg, 2)
            pg.click("#shf-add")
            pg.wait_for("!!document.getElementById('shf-f-name')")
            pg.js("(function () { var set = function (id, v) { var el = document.getElementById(id); el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); };"
                  " set('shf-f-name', 'QLXD kit'); set('shf-f-manufacturer', 'Shure'); set('shf-f-quantity', '6'); })()")
            pg.shot("shelf-add-d")
            pg.click(".app-dialog footer button.primary")
            pg.wait_for("Array.prototype.some.call(document.querySelectorAll('#shf-table .shf-name'), function (b) { return b.textContent === 'QLXD kit'; })")
            item = [i for i in self._api("GET", "/api/v2/shelf")["items"] if i["name"] == "QLXD kit"][0]
            self.assertEqual(item["quantity"], 6)

            pg.click("#shf-table tr[data-item=%s] .shf-name" % item["id"])
            pg.click("#shf-place")
            pg.wait_for("!!document.getElementById('shf-place-count')")
            pg.js("(function () { var c = document.getElementById('shf-place-count'); c.value = '7'; c.dispatchEvent(new Event('input', {bubbles: true})); })()")
            self.assertIn("shf-check-warn", pg.js("document.getElementById('shf-place-check').className"))
            self.assertFalse(pg.js("document.querySelector('.shf-force').hidden"), "over-allocating asks for Place anyway")
            pg.js("(function () { var c = document.getElementById('shf-place-count'); c.value = '2'; c.dispatchEvent(new Event('input', {bubbles: true})); })()")
            self.assertIn("shf-check-ok", pg.js("document.getElementById('shf-place-check').className"))
            pg.click(".app-dialog footer button.primary")
            pg.wait_for("(document.querySelector('#shf-table tr[data-item=%s] td[data-col=allocated]') || {}).textContent === '2'" % item["id"])
            added = [d for d in self._campus_devices() if d["id"] not in before]
            self.assertEqual(len(added), 1, added)
            dev = added[0]
            self.assertEqual(dev["inventory"]["item"], item["id"])
            self.assertEqual(dev["count"], 2)
            self.assertTrue(dev.get("short_code"))
            codes = [d.get("short_code") for d in self._campus_devices() if d.get("short_code")]
            self.assertEqual(len(codes), len(set(codes)), "short codes stay unique")

            # Undo in the toast removes the mistaken device (one revision; nothing else changes)
            pg.wait_for("!!document.getElementById('shf-undo')")
            pg.shot("shelf-undo-d")
            pg.click("#shf-undo")
            pg.wait_for("(document.querySelector('#shf-table tr[data-item=%s] td[data-col=allocated]') || {}).textContent === '0'" % item["id"])
            self.assertNotIn(dev["id"], [d["id"] for d in self._campus_devices()])
            self.assertEqual({d["id"] for d in self._campus_devices()}, before)

            # Unassign from the item dialog keeps the device and its cables
            placed = self._api("POST", "/api/v2/projects/campus-demo/shelf/place", {"item": item["id"], "count": 1})
            pg.reload()
            self._ready(pg, 3)
            pg.click("#shf-table tr[data-item=%s] .shf-name" % item["id"])
            pg.wait_for("!!document.querySelector('#shf-deployments .shf-unassign[data-device=%s]')" % placed["device"])
            pg.click("#shf-deployments .shf-unassign[data-device=%s]" % placed["device"])
            pg.wait_for("Array.prototype.some.call(document.querySelectorAll('.app-dialog footer button'), function (b) { return b.textContent === 'Unassign'; })")
            pg.js("Array.prototype.filter.call(document.querySelectorAll('.app-dialog footer button'), function (b) { return b.textContent === 'Unassign'; })[0].click()")
            pg.wait_for("(document.querySelector('#shf-table tr[data-item=%s] td[data-col=allocated]') || {}).textContent === '0'" % item["id"])
            kept = [d for d in self._campus_devices() if d["id"] == placed["device"]]
            self.assertEqual(len(kept), 1, "the device stays")
            self.assertNotIn("item", kept[0].get("inventory") or {})

    def test_add_gear_shelf_tab_places_and_warns(self) -> None:
        with self.open("#/campus-demo/main/patch", "d") as pg:
            self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)
            pg.wait_for("!!document.getElementById('pv-add')")
            pg.click("#pv-add")
            pg.wait_for("Array.prototype.some.call(document.querySelectorAll('.pf-tab'), function (b) { return b.textContent === 'Equipment shelf'; })")
            pg.js("Array.prototype.filter.call(document.querySelectorAll('.pf-tab'), function (b) { return b.textContent === 'Equipment shelf'; })[0].click()")
            pg.wait_for("document.querySelectorAll('#shf-pick-list li[data-pick]').length >= 2")
            self.assertEqual(pg.js("localStorage.getItem('fathom.addgear.tab')"), "shelf")
            self.assertTrue(pg.js("!!document.querySelector('#shf-pick-list li[data-pick=%s] .sub.warn')" % self.desk["id"]), "double-booked items are flagged")
            pg.shot("shelf-addgear-d")
            pg.click("#shf-pick-list li[data-pick=%s]" % self.desk["id"])
            pg.wait_for("!!document.getElementById('shf-place-check')")
            self.assertTrue(pg.js("document.getElementById('shf-place-count').disabled"), "serialized: one unit")
            self.assertIn("double-books", pg.js("document.getElementById('shf-place-check').textContent"))
            pg.click(".app-dialog footer button.primary")
            self.assertTrue(pg.js("!!document.getElementById('shf-place-check')"), "refuses without Place anyway")
            pg.press("Escape")
            pg.wait_for("!document.getElementById('shf-place-check')")
        pg_devices = [d for d in self._campus_devices() if (d.get("inventory") or {}).get("item") == self.desk["id"]]
        self.assertEqual(len(pg_devices), 1, "nothing placed when cancelled")

    def test_edit_existing_custom_fields(self) -> None:
        it = self._api("POST", "/api/v2/shelf/items", {"name": "Rental DI box", "quantity": 4, "fields": {"po": "PO-1", "bin": "B3"}})
        for size in ("d", "m"):
            with self.open(SHELF, size) as pg:
                self._ready(pg, 2)
                pg.click("#shf-table tr[data-item=%s] .shf-name" % it["id"])
                pg.click("#shf-edit")
                pg.wait_for("document.querySelectorAll('#shf-cf-list .shf-cf').length === %d" % len(self._api("GET", "/api/v2/shelf/items/" + it["id"]).get("fields") or {}))
                if size == "d":
                    self.assertEqual(pg.js("Array.prototype.map.call(document.querySelectorAll('#shf-cf-list .shf-cf-key'), function (i) { return i.value; })"), ["bin", "po"])
                    pg.js("(function () { var v = document.querySelector('#shf-cf-list .shf-cf[data-key=bin] .shf-cf-val'); v.value = 'B9'; v.dispatchEvent(new Event('input', {bubbles: true})); })()")
                    pg.click("#shf-cf-list .shf-cf[data-key=po] .shf-cf-del")
                    pg.click("#shf-cf-add")
                    pg.js("(function () { var r = document.querySelectorAll('#shf-cf-list .shf-cf'); var last = r[r.length - 1];"
                          " var set = function (el, v) { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); };"
                          " set(last.querySelector('.shf-cf-key'), 'owner'); set(last.querySelector('.shf-cf-val'), 'AV team'); })()")
                    pg.shot("shelf-fields-d")
                    pg.click(".app-dialog footer button.primary")
                    pg.wait_for("fetch('/api/v2/shelf/items/%s', {headers: {Accept: 'application/json'}}).then(function (r) { return r.json(); })"
                                ".then(function (i) { return !!i.fields && i.fields.owner === 'AV team'; })" % it["id"])
                    self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + it["id"])["fields"], {"bin": "B9", "owner": "AV team"})
                else:
                    self.assertEqual(pg.page_hscroll(), 0)
                    small = pg.js("Array.prototype.filter.call(document.querySelectorAll('#shf-cf-list input, #shf-cf-list button, #shf-cf-add'), function (b) {"
                                  " return b.getBoundingClientRect().height < 44; }).length")
                    self.assertEqual(small, 0, "44 px field editor targets on touch")
                    pg.shot("shelf-fields-m")

    def test_mobile_cards_targets_and_no_hscroll(self) -> None:
        with self.open(SHELF, "m") as pg:
            self._ready(pg, 2)
            self.assertEqual(pg.page_hscroll(), 0)
            small = pg.js("Array.prototype.filter.call(document.querySelectorAll('.shf-root button, .shf-root select, .shf-root input[type=search]'), function (b) {"
                          " var r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.height < 44; }).map(function (b) { return b.id || b.className; })")
            self.assertEqual(small, [], "44 px targets on touch")
            self.assertEqual(pg.offscreen(".shf-summary", "x"), 0)
            pg.shot("shelf-m")
            pg.click("#shf-table tr[data-item=%s] .shf-name" % self.mics["id"])
            pg.wait_for("!!document.getElementById('shf-deployments')")
            self.assertEqual(pg.page_hscroll(), 0)
            self.assertGreaterEqual(pg.rect("#shf-place")["height"], 44)
            pg.shot("shelf-item-m")
