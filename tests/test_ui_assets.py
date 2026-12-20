"""ASSETS: the org-wide asset inventory page (``/assets``, SPEC §6.18).

Drives the real page on a ``tests/_ui.py`` server: dashboard tiles open the filtered, server-paged asset
list; search and filters ask the server again; New asset creates a tagged asset and opens its page; the
asset page checks out and in, reports damage, requests and approves disposal and shows history; bulk Move
to moves selected rows; People and Catalog add records; a volunteer (dashboard answered with the view and
circulate capabilities) sees no edit controls, and at m the page has no horizontal scroll. The Files tab
uploads photos (the first becomes the header photo), switches the header photo and deletes a file; a
volunteer may only add damage photos. Stock: receive 50, issue 12 and transfer 10 through the dialogs leave
28 and 10, the ledger lists them and a reversal undoes one; the low-stock tile opens the low list. Scan: a
label link (/t/<tag>) opens the quick actions, Check out → To me is two taps, a typed miss says so and a
scanned stock URL opens the stock card; Print label builds the labels URL with the saved settings. Import:
a CSV upload suggests the column mapping, Preview counts new rows and problems without saving, Import saves
the good rows and links the problem rows' CSV; Export downloads the filtered list as XLSX. Skips without
Chrome (set ``FATHOM_CHROME``).
"""
from __future__ import annotations

import json
import os
import tempfile
import urllib.error
import urllib.request

try:
    from _helpers import png_bytes
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._helpers import png_bytes
    from tests._ui import UiCase

ROWS = "#as-table tbody tr.dt-row"


class AssetsUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AssetsUi, cls).setUpClass()
        cls._api("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "hq", "name": "HQ"}, {"id": "store", "name": "AV store", "parent": "hq"},
                                                                   {"id": "van", "name": "Van"}]})
        cls.mics = cls._api("POST", "/api/v2/shelf/items/bulk", {"item": {"name": "Beta 58", "category": "audio", "location": "store"}, "count": 3})["items"]
        cls.lap = cls._api("POST", "/api/v2/shelf/items", {"name": "Edit laptop", "category": "computer", "location": "hq"})
        cls._api("POST", "/api/v2/shelf/items/%s/checkout" % cls.lap["id"], {"to": "Jordan", "due": "2020-01-01"})

    @classmethod
    def _api(cls, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def _ok(self, pg) -> None:
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)

    def _rows(self, pg):
        return pg.js("Array.prototype.map.call(document.querySelectorAll(%s), function (tr) { return tr.getAttribute('data-item'); })" % json.dumps(ROWS))

    def test_dashboard_tiles_open_the_filtered_list(self):
        with self.open("/assets", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.querySelector('#as-tiles [data-k=overdue]')")
            self.assertGreaterEqual(int(pg.js("document.querySelector('#as-tiles [data-k=overdue] .as-tile-n').textContent")), 1)
            self.assertTrue(pg.js("document.querySelector('#as-tiles [data-k=overdue]').classList.contains('warn')"))
            self.assertIn("Edit laptop", pg.js("document.getElementById('as-overdue').textContent"))
            pg.click("#as-tiles [data-k=overdue]")
            pg.wait_for("location.hash.indexOf('f.status=overdue') >= 0 && document.querySelectorAll(%s).length === 1" % json.dumps(ROWS))
            self.assertEqual(self._rows(pg), [self.lap["id"]])
            self.assertIn("Overdue: Jordan", pg.js("document.querySelector('%s td[data-col=status]').textContent" % ROWS))
            pg.shot("assets-overdue-d")

            pg.goto("#/assets")
            pg.wait_for("document.querySelectorAll(%s).length >= 4" % json.dumps(ROWS))
            pg.click("#as-search")
            pg.js("(function (s) { s.value = 'beta'; s.dispatchEvent(new Event('input', {bubbles: true})); })(document.getElementById('as-search'))")
            pg.wait_for("location.hash.indexOf('q=beta') >= 0 && document.querySelectorAll(%s).length === 3" % json.dumps(ROWS))
            tags = pg.js("Array.prototype.map.call(document.querySelectorAll('%s td[data-col=asset_tag]'), function (td) { return td.textContent; })" % ROWS)
            self.assertEqual(tags, sorted(tags), "same names fall back to tag order")
            pg.shot("assets-list-d")

    def test_new_asset_and_its_page(self):
        with self.open("/assets#/assets", "d") as pg:
            self._ok(pg)
            pg.wait_for("document.querySelectorAll(%s).length >= 1" % json.dumps(ROWS))
            pg.click("#as-new")
            pg.wait_for("!!document.getElementById('as-new-dlg')")
            pg.js("document.getElementById('as-f-name').value = 'Spare DI box'; document.getElementById('as-f-category').value = 'audio';"
                  "document.getElementById('as-f-location').value = 'van'")
            pg.click("#as-new-dlg [data-act=add]")
            pg.wait_for("!!document.getElementById('as-asset')")
            self.assertTrue(pg.js("document.querySelector('#as-asset .as-tag').textContent").startswith("AV-"))
            self.assertEqual(pg.js("document.querySelector('.as-dl dd[data-k=location]').textContent"), "Van")
            self.assertEqual(pg.js("document.getElementById('as-status').textContent"), "Available")
            pg.shot("assets-page-d")

            pg.click("#as-checkout")
            pg.wait_for("!!document.getElementById('as-co-dlg')")
            self.assertTrue(pg.js("/^\\d{4}-\\d{2}-\\d{2}$/.test(document.getElementById('as-co-due').value)"), "a default due date")
            pg.js("document.getElementById('as-co-to').value = 'Ann'")
            pg.click("#as-co-dlg [data-act=checkout]")
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'Out: Ann'")
            pg.click("#as-checkin")
            pg.wait_for("!!document.getElementById('as-ci-dlg')")
            pg.click("#as-ci-dlg [data-act=checkin]")
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'Available'")

            pg.click("#as-damage")
            pg.wait_for("!!document.getElementById('as-dmg-dlg')")
            pg.js("document.getElementById('as-dmg-note').value = 'dropped'")
            pg.click("#as-dmg-dlg [data-act=damage]")
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'In repair'")
            self.assertFalse(pg.js("!!document.getElementById('as-damage')"), "already damaged")

            pg.click("#as-dispose")
            pg.wait_for("!!document.getElementById('as-dsp-dlg')")
            pg.click("#as-dsp-dlg [data-act=dispose]")
            pg.wait_for("!document.querySelector('#as-dsp-dlg .as-dlg-err[hidden]')")
            self.assertTrue(pg.js("document.querySelector('#as-dsp-dlg .as-dlg-err').textContent.length > 0"), "a method is required")
            pg.js("document.getElementById('as-dsp-method').value = 'recycled'")
            pg.click("#as-dsp-dlg [data-act=dispose]")
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'Disposal requested'")
            pg.click("#as-decide")
            pg.wait_for("!!document.getElementById('as-dec-dlg')")
            pg.click("#as-dec-dlg [data-act=approve]")
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'Disposed'")
            self.assertFalse(pg.js("!!document.getElementById('as-checkout')"))

            pg.click("a[data-tab=history]")
            pg.wait_for("document.querySelectorAll('#as-history tr.dt-row').length >= 6")
            text = pg.js("document.getElementById('as-history').textContent")
            for want in ("Added", "Checked out", "Checked in", "Damage reported", "Disposal requested", "Disposal approved", "\u201Cdropped\u201D"):
                self.assertIn(want, text)

    def test_bulk_move(self):
        with self.open("/assets#/assets?q=beta", "d") as pg:
            self._ok(pg)
            pg.wait_for("document.querySelectorAll(%s).length === 3" % json.dumps(ROWS))
            for iid in [m["id"] for m in self.mics[:2]]:
                pg.click("#as-table tr[data-item=%s] .dt-row-check" % iid)
            pg.wait_for("!document.querySelector('#as-assets .dt-bulk, .dt-bulk').hidden")
            pg.click(".dt-bulk-act")
            pg.wait_for("!!document.getElementById('as-move-loc')")
            pg.js("document.getElementById('as-move-loc').value = 'van'")
            pg.click("[data-act=move]")
            pg.wait_for("document.querySelectorAll('#as-table td[data-col=location]').length === 3 && "
                        "Array.prototype.filter.call(document.querySelectorAll('#as-table td[data-col=location]'), function (td) { return td.textContent === 'Van'; }).length === 2")
            self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + self.mics[0]["id"])["location"], "van")

    def test_people_and_catalog(self):
        with self.open("/assets#/people", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-add-person')")
            pg.click("#as-add-person")
            pg.wait_for("!!document.getElementById('as-person-dlg')")
            pg.js("document.getElementById('as-p-name').value = 'Robin Volunteer'; document.getElementById('as-p-email').value = 'robin@example.org';"
                  "document.getElementById('as-p-user').value = 'robin'")
            pg.click("#as-person-dlg [data-act=save]")
            pg.wait_for("document.getElementById('as-people').textContent.indexOf('Robin Volunteer') >= 0")
            robin = [p for p in self._api("GET", "/api/v2/shelf/people")["people"] if p["name"] == "Robin Volunteer"][0]
            self.assertEqual(robin["username"], "robin", "the Login field links the person to a login")
            pg.goto("#/catalog?t=departments")
            pg.wait_for("!!document.getElementById('as-add-record')")
            pg.click("#as-add-record")
            pg.wait_for("!!document.getElementById('as-rec-dlg')")
            pg.js("document.getElementById('as-rec-name').value = 'Youth'")
            pg.click("#as-rec-dlg [data-act=add]")
            pg.wait_for("document.getElementById('as-records') && document.getElementById('as-records').textContent.indexOf('Youth') >= 0")
            pg.goto("#/catalog")
            pg.wait_for("document.querySelectorAll('#as-categories tr.dt-row').length > 5")

    def test_files_tab_uploads_and_sets_the_photo(self):
        proj = self._api("POST", "/api/v2/shelf/items", {"name": "Projector", "category": "video", "location": "hq"})
        tmp = tempfile.mkdtemp(prefix="assets-files-")
        paths = []
        for name, size in (("front.png", (8, 6)), ("back.png", (6, 8))):
            paths.append(os.path.join(tmp, name))
            with open(paths[-1], "wb") as fh:
                fh.write(png_bytes(*size))
        with self.open("/assets#/assets/%s/files" % proj["id"], "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-file-input') && !!document.getElementById('as-files')")
            self.assertFalse(pg.js("!!document.getElementById('as-photo')"))
            doc = pg.command("DOM.getDocument", {"depth": 1})
            node = pg.command("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": "#as-file-input"})["nodeId"]
            pg.command("DOM.setFileInputFiles", {"nodeId": node, "files": paths})
            pg.wait_for("document.querySelectorAll('#as-files tr.dt-row').length === 2 && !!document.getElementById('as-photo')")
            pg.wait_for("document.getElementById('as-photo').complete && document.getElementById('as-photo').naturalWidth > 0")
            first = self._api("GET", "/api/v2/shelf/items/" + proj["id"])["photo"]
            self.assertEqual(pg.js("document.querySelectorAll('#as-files [data-act=photo]').length"), 1, "the header photo has no Use as photo")
            pg.shot("assets-files-d")
            pg.click("#as-files [data-act=photo]")
            pg.wait_for("fetch('/api/v2/shelf/items/%s', {headers: {Accept: 'application/json'}}).then(function (r) { return r.json(); })"
                        ".then(function (it) { return it.photo && it.photo !== %s; })" % (proj["id"], json.dumps(first)))
            pg.wait_for("!!document.querySelector('#as-files tr[data-att=%s] [data-act=photo]')" % first)
            pg.click("#as-files tr[data-att=%s] [data-act=delete]" % first)
            pg.wait_for("!!document.getElementById('as-file-del-dlg')")
            pg.click("#as-file-del-dlg [data-act=delete]")
            pg.wait_for("document.querySelectorAll('#as-files tr.dt-row').length === 1")
            self.assertTrue(pg.js("!!document.getElementById('as-photo')"), "the other photo stays the header photo")

    def test_checkout_to_a_person_my_items_and_damaged_return(self):
        sam = self._api("POST", "/api/v2/shelf/people", {"name": "Sam Borrower"})["person"]
        self._api("POST", "/api/v2/shelf/people", {"name": "Local Me", "username": "local"})
        a, b = self._api("POST", "/api/v2/shelf/items/bulk", {"item": {"name": "Shure ULXD", "category": "audio", "location": "store"}, "count": 2})["items"]
        with self.open("/assets#/assets/" + a["id"], "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-checkout')")
            pg.click("#as-checkout")
            pg.wait_for("!!document.getElementById('as-co-dlg') && !!document.querySelector('#as-co-people option')")
            pg.js("document.getElementById('as-co-to').value = 'sam borrower'")
            pg.click("#as-co-dlg [data-act=checkout]")
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'Out: Sam Borrower'")
            self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + a["id"])["assignment"]["person"], sam["id"])

            pg.goto("#/assets/" + b["id"])
            pg.wait_for("!!document.getElementById('as-checkout') && document.querySelector('#as-asset') && document.querySelector('#as-asset').getAttribute('data-item') === %s" % json.dumps(b["id"]))
            pg.click("#as-checkout")
            pg.wait_for("!!document.getElementById('as-co-me')")
            self.assertTrue(pg.js("!!document.querySelector('#as-co-recent [data-person=%s]')" % sam["id"]), "Sam is a recent borrower")
            pg.click("#as-co-me")
            pg.click("#as-co-dlg [data-act=checkout]")
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'Out: Local Me'")

            pg.goto("#/me")
            pg.wait_for("!!document.querySelector('#as-mine tr[data-item=%s]')" % b["id"])
            self.assertFalse(pg.js("!!document.querySelector('#as-mine tr[data-item=%s]')" % a["id"]), "Sam's loan is not mine")
            pg.shot("assets-mine-d")
            pg.click("#as-mine tr[data-item=%s] [data-act=checkin]" % b["id"])
            pg.wait_for("!!document.getElementById('as-ci-dlg')")
            pg.click("#as-ci-damaged")
            self.assertEqual(pg.js("document.querySelector('#as-ci-dlg .as-field-l:last-of-type') && Array.prototype.map.call(document.querySelectorAll('#as-ci-dlg .as-field-l'), function (x) { return x.textContent; }).pop()"),
                             "What is damaged *")
            pg.js("document.getElementById('as-ci-note').value = 'Antenna snapped'")
            pg.click("#as-ci-dlg [data-act=checkin]")
            pg.wait_for("!document.getElementById('as-ci-dlg') && !document.querySelector('#as-mine tr[data-item=%s]')" % b["id"])
            it = self._api("GET", "/api/v2/shelf/items/" + b["id"])
            self.assertEqual((it["lifecycle"], it["condition"]), ("in_repair", "broken"))
            pg.goto("#/assets/" + b["id"])
            pg.wait_for("document.getElementById('as-status') && document.getElementById('as-status').textContent === 'In repair'")
            self.assertFalse(pg.js("!!document.getElementById('as-checkout')"), "no check-out while in repair")

    def test_scan_label_link_quick_checkout_and_labels(self):
        try:
            self._api("POST", "/api/v2/shelf/people", {"name": "Local Me", "username": "local"})
        except urllib.error.HTTPError:
            pass  # the check-out test made it first
        it = self._api("POST", "/api/v2/shelf/items", {"name": "Wireless pack", "category": "audio", "location": "store"})
        sk = self._api("POST", "/api/v2/shelf/stock", {"sku": "AA-CELL", "description": "AA battery"})
        with self.open("/t/" + it["asset_tag"].lower(), "m", ready=False) as pg:
            pg.wait_for("location.hash === %s && !!document.getElementById('as-qa-checkout')" % json.dumps("#/scan/" + it["id"]))
            pg.shot("assets-scan-item-m")
            pg.click("#as-qa-checkout")
            pg.click("#as-qa-me")
            pg.wait_for("document.getElementById('as-qa-status') && document.getElementById('as-qa-status').textContent === 'Out: Local Me'")
            self.assertTrue(pg.js("!!document.getElementById('as-qa-checkin')"))
            self.assertEqual(self._api("GET", "/api/v2/shelf/items/" + it["id"])["assignment"]["to"], "Local Me")

            pg.click("#as-scan-next")
            pg.wait_for("document.activeElement && document.activeElement.id === 'as-scan-input'")
            pg.js("document.getElementById('as-scan-input').value = 'NOPE-404'")
            pg.press("Enter")
            pg.wait_for("/^Nothing has the code .NOPE-404/.test(document.getElementById('as-scan-msg').textContent)")
            pg.js("document.getElementById('as-scan-input').value = %s" % json.dumps(self.base + "/t/aa-cell"))
            pg.press("Enter")
            pg.wait_for("!!document.querySelector('#as-qa[data-stock=%s]')" % sk["id"])
            self.assertFalse(pg.js("!!document.getElementById('as-scan-camera')"), "no camera button without BarcodeDetector")

            pg.goto("#/assets/" + it["id"])
            pg.wait_for("!!document.getElementById('as-label')")
            pg.click("#as-label")
            pg.wait_for("!!document.querySelector('#as-lbl-preset option[value=\"dymo-30334\"]')")
            self.assertTrue(pg.js("document.getElementById('as-lbl-skip').closest('label').hidden"), "no skip for a roll")
            pg.js("var p = document.getElementById('as-lbl-preset'); p.value = 'avery-5160'; p.dispatchEvent(new Event('change'))")
            self.assertFalse(pg.js("document.getElementById('as-lbl-skip').closest('label').hidden"), "skip on a sheet")
            pg.js("document.getElementById('as-lbl-skip').value = '4'; document.getElementById('as-lbl-code128').checked = true;"
                  "HTMLAnchorElement.prototype.click = function () { window.__lbl = this.getAttribute('href'); }")
            pg.click("#as-lbl-dlg [data-act=labels]")
            href = pg.js("window.__lbl")
            self.assertEqual(href, "/api/v2/shelf/labels?items=%s&preset=avery-5160&code128=1&skip=4" % it["id"])
            raw = urllib.request.urlopen(self.base + href, timeout=15).read()
            self.assertTrue(raw.startswith(b"%PDF-"))
            self.assertEqual(json.loads(pg.js("localStorage.getItem('fathom.ui.assets.labels')"))["preset"], "avery-5160")

    def _tx(self, pg, act, values):
        pg.click("#as-stk-" + act)
        pg.wait_for("!!document.getElementById('as-tx-dlg')")
        pg.js(";".join("document.getElementById(%s).value = %s" % (json.dumps(k), json.dumps(v)) for k, v in values.items()))
        pg.click("#as-tx-dlg [data-act=tx]")
        pg.wait_for("!document.getElementById('as-tx-dlg')")

    def test_stock_receive_issue_transfer(self):
        sk = self._api("POST", "/api/v2/shelf/stock", {"sku": "XLR-25", "description": "XLR cable 25 ft", "category": "cable_bulk",
                                                       "default_location": "store", "reorder": {"point": 40, "qty": 50}})
        with self.open("/assets#/stock", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.querySelector('#as-stock tr[data-stock=%s]')" % sk["id"])
            pg.click("#as-stock tr[data-stock=%s] a" % sk["id"])
            pg.wait_for("!!document.getElementById('as-stock-item')")
            self._tx(pg, "receive", {"as-tx-qty": "50", "as-tx-po": "PO-7"})
            pg.wait_for("document.getElementById('as-stk-onhand') && document.getElementById('as-stk-onhand').textContent.indexOf('50 on hand') === 0")
            self._tx(pg, "issue", {"as-tx-qty": "12", "as-tx-who": "Youth night"})
            pg.wait_for("document.getElementById('as-stk-onhand') && document.getElementById('as-stk-onhand').textContent.indexOf('38 on hand') === 0")
            self._tx(pg, "transfer", {"as-tx-qty": "10", "as-tx-to": "van"})
            pg.wait_for("document.querySelectorAll('#as-ledger tr.dt-row').length === 3")
            levels = pg.js("Array.prototype.map.call(document.querySelectorAll('#as-levels dd'), function (d) { return d.getAttribute('data-k') + '=' + d.textContent; })")
            self.assertEqual(sorted(levels), ["store=28", "van=10"])
            self.assertIn("low", pg.js("document.getElementById('as-stk-onhand').textContent"), "38 on hand is at or below 40")
            pg.shot("assets-stock-d")
            issue = pg.js("document.querySelectorAll('#as-ledger tr.dt-row')[1].getAttribute('data-tx')")
            pg.click("#as-ledger tr[data-tx=%s] [data-act=reverse]" % issue)
            pg.wait_for("!!document.getElementById('as-rev-dlg')")
            pg.click("#as-rev-dlg [data-act=reverse]")
            pg.wait_for("document.querySelectorAll('#as-ledger tr.dt-row').length === 4")
            self.assertEqual(self._api("GET", "/api/v2/shelf/stock/" + sk["id"])["levels"], {"store": 40, "van": 10})
            self.assertNotIn("low", pg.js("document.getElementById('as-stk-onhand').textContent"))
            self._api("POST", "/api/v2/shelf/stock/%s/tx" % sk["id"], {"type": "write_off", "qty": 15, "from": "store", "reason": "test"})
            pg.goto("#/dashboard")
            pg.wait_for("!!document.querySelector('#as-tiles [data-k=low_stock]')")
            pg.click("#as-tiles [data-k=low_stock]")
            pg.wait_for("location.hash === '#/stock?low=1' && document.querySelectorAll('#as-stock tr.dt-row').length === 1")
            self.assertTrue(pg.js("document.getElementById('as-stock-low').checked"))

    def test_import_csv_and_export(self):
        tmp = tempfile.mkdtemp(prefix="assets-import-")
        path = os.path.join(tmp, "gear.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("Asset Tag,Name,Category,Location,Purchase date,Notes\n"
                     "IMP-001,Stage box,Audio,HQ,3/14/2024,\n"
                     "IMP-002,DI box,Audio,Van,2024-05-01,spare\n"
                     "IMP-003,Bad date,Audio,HQ,someday,\n")
        with self.open("/assets#/import", "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-imp-file')")
            self.assertTrue(pg.js("!!document.querySelector('#as-nav a[data-view=import]')"))
            doc = pg.command("DOM.getDocument", {"depth": 1})
            node = pg.command("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": "#as-imp-file"})["nodeId"]
            pg.command("DOM.setFileInputFiles", {"nodeId": node, "files": [path]})
            pg.wait_for("!document.getElementById('as-imp-setup').hidden")
            picks = pg.js("Array.prototype.map.call(document.querySelectorAll('#as-imp-map select[data-col]'), function (s) { return s.value; })")
            self.assertEqual(picks, ["asset_tag", "name", "category", "location", "purchase_date", "notes"])
            self.assertEqual(pg.js("document.getElementById('as-imp-entity').value"), "assets")
            pg.click("#as-imp-preview")
            pg.wait_for("document.querySelectorAll('#as-imp-rows tbody tr.dt-row').length === 3")
            self.assertEqual(pg.js("document.getElementById('as-imp-counts').textContent"), "Preview: 2 new \u00B7 1 problem. Rows with problems are left out.")
            self.assertIn("Purchase date", pg.js("document.querySelector('#as-imp-rows tr[data-row=\"4\"]').textContent"))
            self.assertEqual(self._api("GET", "/api/v2/shelf/items?q=IMP-")["total"], 0, "preview saves nothing")
            self.assertEqual(pg.js("document.getElementById('as-imp-apply').textContent"), "Import 2 rows")
            pg.shot("assets-import-d")
            pg.js("document.getElementById('as-imp-preview-card').scrollIntoView()")
            pg.shot("assets-import-preview-d")
            pg.click("#as-imp-apply")
            pg.wait_for("!document.getElementById('as-imp-done').hidden")
            self.assertTrue(pg.js("document.getElementById('as-imp-apply').disabled"))
            href = pg.js("document.getElementById('as-imp-errors').getAttribute('href')")
            errs = urllib.request.urlopen(self.base + href, timeout=15).read().decode("utf-8-sig")
            self.assertIn("IMP-003", errs)
            got = self._api("GET", "/api/v2/shelf/items?q=IMP-&sort=asset_tag")["items"]
            self.assertEqual([(i["asset_tag"], i["location"], i.get("purchase_date")) for i in got],
                             [("IMP-001", "hq", "2024-03-14"), ("IMP-002", "van", "2024-05-01")])

            pg.goto("#/assets?q=IMP-")
            pg.wait_for("document.querySelectorAll(%s).length === 2" % json.dumps(ROWS))
            pg.click("#as-export-assets")
            pg.wait_for("!!document.getElementById('as-exp-dlg')")
            pg.js("HTMLAnchorElement.prototype.click = function () { window.__exp = this.getAttribute('href'); }")
            pg.click("#as-exp-dlg [data-act=export]")
            href = pg.js("window.__exp")
            self.assertEqual(href, "/api/v2/shelf/export/assets.xlsx?q=IMP-")
            raw = urllib.request.urlopen(self.base + href, timeout=15).read()
            self.assertTrue(raw.startswith(b"PK"))

    def test_volunteer_sees_no_edit_controls(self):
        dash = self._api("GET", "/api/v2/shelf/dashboard")
        dash.update(inventory_role="volunteer", inventory_role_label="Volunteer", inventory_caps=["circulate", "view"], projects=False)
        with self.open("/assets#/assets", "m", intercepts=[("/api/v2/shelf/dashboard", 200, dash)]) as pg:
            self._ok(pg)
            pg.wait_for("document.querySelectorAll(%s).length >= 1" % json.dumps(ROWS))
            self.assertFalse(pg.js("!!document.getElementById('as-new')"))
            self.assertFalse(pg.js("!!document.querySelector('#as-table .dt-row-check')"))
            self.assertFalse(pg.js("!!document.querySelector('#as-nav a[data-view=import]')"))
            self.assertTrue(pg.js("document.getElementById('as-projects').hidden"))
            self.assertLessEqual(pg.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            pg.goto("#/assets/" + self.mics[2]["id"])
            pg.wait_for("!!document.getElementById('as-asset')")
            for present in ("as-checkout", "as-damage", "as-copy-link"):
                self.assertTrue(pg.js("!!document.getElementById('%s')" % present), present)
            for absent in ("as-edit", "as-dispose", "as-clone", "as-archive"):
                self.assertFalse(pg.js("!!document.getElementById('%s')" % absent), absent)
            self.assertLessEqual(pg.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            pg.shot("assets-page-m")
            pg.click("a[data-tab=files]")
            pg.wait_for("!!document.getElementById('as-file-kind')")
            self.assertEqual(pg.js("Array.prototype.map.call(document.getElementById('as-file-kind').options, function (o) { return o.value; })"), ["damage"])
            self.assertFalse(pg.js("!!document.querySelector('#as-files [data-act=delete]')"))
            pg.goto("#/catalog?t=settings")
            pg.wait_for("!!document.getElementById('as-settings')")
            self.assertTrue(pg.js("document.getElementById('as-set-checkout').disabled"))
            self.assertFalse(pg.js("!!document.getElementById('as-set-save')"))
            pg.goto("#/catalog?t=picklists")
            pg.wait_for("!!document.getElementById('as-pick-values')")
            self.assertFalse(pg.js("!!document.getElementById('as-pick-save') || !!document.getElementById('as-pick-add')"))

    def test_picklists_and_settings(self):
        with self.open("/assets#/catalog?t=picklists&p=funding_source", "d") as pg:
            self._ok(pg)
            pg.wait_for("document.querySelectorAll('#as-pick-values .as-pick-row').length >= 4")
            self.assertEqual(pg.js("document.getElementById('as-pick-name').value"), "funding_source")
            pg.click("#as-pick-add")
            pg.js("var rows = document.querySelectorAll('#as-pick-values .as-pick-row'); rows[rows.length - 1].querySelector('[data-f=label]').value = 'Capital campaign';"
                  "document.querySelector('#as-pick-values [data-id=grant] [data-f=retired]').checked = true")
            pg.click("#as-pick-save")
            pg.wait_for("!!document.querySelector('#as-pick-values [data-id=capital_campaign]')")
            vals = {v["id"]: v for v in self._api("GET", "/api/v2/shelf/catalog")["picklists"]["funding_source"]["values"]}
            self.assertEqual(vals["capital_campaign"]["label"], "Capital campaign")
            self.assertTrue(vals["grant"].get("retired"))
            pg.shot("assets-picklists-d")
            pg.js("var s = document.getElementById('as-pick-name'); s.value = 'lifecycle'; s.dispatchEvent(new Event('change'))")
            pg.wait_for("!!document.querySelector('#as-pick-values [data-id=in_stock]')")
            self.assertFalse(pg.js("!!document.getElementById('as-pick-add')"), "lifecycle has fixed values")
            self.assertFalse(pg.js("!!document.querySelector('#as-pick-values [data-id=in_stock] [data-f=retired]')"), "system values cannot be retired")
            pg.js("document.querySelector('#as-pick-values [data-id=in_stock] [data-f=label]').value = 'On the shelf'")
            pg.click("#as-pick-save")
            pg.wait_for("document.querySelector('#as-pick-values [data-id=in_stock] [data-f=label]').value === 'On the shelf'")
            pg.goto("#/catalog?t=settings")
            pg.wait_for("!!document.getElementById('as-set-save')")
            self.assertIn("AV-00042", pg.js("document.getElementById('as-set-preview').textContent"))
            pg.js("document.getElementById('as-set-checkout').value = '0'")
            pg.click("#as-set-save")
            pg.wait_for("/1 to 365/.test(document.getElementById('as-set-msg').textContent)")
            pg.js("document.getElementById('as-set-checkout').value = '14'; var p = document.getElementById('as-set-pad'); p.value = '6';"
                  "p.dispatchEvent(new Event('input'))")
            self.assertIn("AV-000042", pg.js("document.getElementById('as-set-preview').textContent"))
            pg.shot("assets-settings-d")
            pg.click("#as-set-save")
            pg.wait_for("document.getElementById('as-set-checkout') && document.getElementById('as-set-checkout').value === '14' && !document.getElementById('as-set-msg').textContent")
            st = self._api("GET", "/api/v2/shelf/catalog")["settings"]
            self.assertEqual((st["checkout_days"], st["tags"]["pad"]), (14, 6))
            self._api("PATCH", "/api/v2/shelf/settings", {"checkout_days": 7, "tags": {"pad": 5}})
            life = self._api("GET", "/api/v2/shelf/catalog")["picklists"]["lifecycle"]["values"]
            self._api("PUT", "/api/v2/shelf/picklists/lifecycle", {"values": [dict(v, label="Available") if v["id"] == "in_stock" else v for v in life]})


if __name__ == "__main__":
    import unittest

    unittest.main()
