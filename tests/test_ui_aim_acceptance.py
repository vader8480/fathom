"""AIM: Phase 1 acceptance of the asset and inventory management requirements (doc §10, SPEC FR-AIM).

One test per MVP acceptance criterion, against the real ``/assets`` page on a ``tests/_ui.py`` server
with login on and the demo inventory (``fathom inventory seed --demo``): ada is an admin, tom a technician
whose login is linked to a person record and vic a volunteer with no project access.

1. An admin adds a category with a fieldset and a tag prefix, saves a model of it, and adds 10 assets
   from the model in one bulk action; they get consecutive prefixed tags and the model's specs.
2. Print label gives a PDF whose QR code (decoded with ``zbarimg`` when installed) carries the tag link.
3. A phone opening the label link lands on the quick actions; Check out → To me is two taps.
4. Check in damaged sends the unit to repair and keeps the note in its history.
5. Receive 50, issue 12 and transfer 10 leave 28 and 10 and three ledger lines.
6. The dashboard's low-stock tile counts the stock at or below its reorder point and opens it.
7. Editing an asset shows each change (old → new) with who and when on its History tab.
8. A 500-row CSV with 5 bad rows previews as 495 new and 5 problems and imports the 495.
9. A volunteer sees no edit controls and no financial fields, in the page, the API and exports.

Skips without Chrome; set ``FATHOM_CHROME=/usr/bin/google-chrome-stable``. With ``FATHOM_UI_SHOTS`` set it
writes ``aim-<n>-<size>`` screenshots.
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
import zlib

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

PASSWORDS = {"ada": "ada-password-1", "tom": "tom-password-1", "vic": "vic-password-1"}


class AimAcceptance(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AimAcceptance, cls).setUpClass()
        from fathom import inventory_seed, people, users

        users.add_user("ada", PASSWORDS["ada"], role="admin")
        users.add_user("tom", PASSWORDS["tom"], role="viewer", inventory_role="technician")
        users.add_user("vic", PASSWORDS["vic"], role="none", inventory_role="volunteer")
        cls.seeded = inventory_seed.seed_demo()
        cls.tom = people.create_person({"name": "Tom Tech", "username": "tom"}, "ada")

    @classmethod
    def api(cls, method: str, path: str, body=None, user: str = "ada", raw: bool = False):
        token = base64.b64encode(("%s:%s" % (user, PASSWORDS[user])).encode()).decode()
        req = urllib.request.Request(cls.base + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json",
                                              "Authorization": "Basic " + token})
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read()
        return data if raw else (json.loads(data.decode()) if data else None)

    def signed_in(self, user: str, path: str, size: str = "d", ready: bool = True):
        from fathom import users

        cookie = users.make_session(users.get_user(user))
        cm = self.open("/login", size, ready=False)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.command("Network.enable")
        pg.command("Network.setCookie", {"name": "fathom_session", "value": cookie, "url": self.base + "/", "httpOnly": True, "sameSite": "Lax"})
        pg.goto(path, ready=ready)
        if ready:
            self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)
        return pg

    def item(self, item_id: str):
        return self.api("GET", "/api/v2/shelf/items/" + item_id)

    def find(self, **query):
        return self.api("GET", "/api/v2/shelf/items?" + "&".join("%s=%s" % kv for kv in query.items()))["items"]

    def set_value(self, pg, selector: str, value: str) -> None:
        pg.js("(function (el, v) { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); })"
              "(document.querySelector(%s), %s)" % (json.dumps(selector), json.dumps(value)))

    def test_1_category_fieldset_model_and_ten_assets(self):
        pg = self.signed_in("ada", "/assets#/catalog?t=categories")
        pg.wait_for("!!document.getElementById('as-add-cat')")
        pg.click("#as-add-cat")
        pg.wait_for("!!document.getElementById('as-cat-dlg')")
        self.set_value(pg, "#as-cat-label", "Projectors")
        self.set_value(pg, "#as-cat-parent", "video")
        self.assertTrue(pg.js("document.getElementById('as-cat-prefix').disabled"), "only top-level categories have a prefix")
        self.set_value(pg, "#as-cat-parent", "")
        self.set_value(pg, "#as-cat-prefix", "PJ")
        self.set_value(pg, "#as-cat-fields .as-cat-field:nth-child(1) [data-f=label]", "Lamp hours")
        self.set_value(pg, "#as-cat-fields .as-cat-field:nth-child(1) [data-f=type]", "int")
        pg.click("#as-cat-addf")
        self.set_value(pg, "#as-cat-fields .as-cat-field:nth-child(2) [data-f=label]", "Mount")
        self.set_value(pg, "#as-cat-fields .as-cat-field:nth-child(2) [data-f=type]", "select")
        self.set_value(pg, "#as-cat-fields .as-cat-field:nth-child(2) [data-f=options]", "ceiling, floor, portable")
        pg.shot("aim-1-category-d")
        pg.click("#as-cat-dlg [data-act=save]")
        pg.wait_for("!document.getElementById('as-cat-dlg') && !!document.querySelector('#as-categories tr[data-cat=projectors]')")
        cat = [c for c in self.api("GET", "/api/v2/shelf/catalog")["categories"] if c["id"] == "projectors"][0]
        self.assertEqual((cat["path"], cat["tag_prefix"], cat["tracking"]), ("Projectors", "PJ", "serialized"))
        self.assertEqual([(f["key"], f["type"]) for f in cat["fields"]], [("lamp_hours", "int"), ("mount", "select")])

        self.api("POST", "/api/v2/library", {"id": "acme-pj-500", "name": "Acme PJ-500", "manufacturer": "Acme", "model": "PJ-500",
                                             "kind": "projector", "category": "projectors", "ports": [],
                                             "specs": {"lamp_hours": 0, "mount": "ceiling"}})
        pg.goto("#/assets")
        pg.wait_for("!!document.getElementById('as-new')")
        pg.click("#as-new")
        pg.wait_for("!!document.querySelector('#as-f-template-list option[value=\"Acme PJ-500\"]')")
        self.set_value(pg, "#as-f-template", "Acme PJ-500")
        self.assertEqual(pg.js("document.getElementById('as-f-name').value"), "Acme PJ-500", "the model names the asset")
        self.set_value(pg, "#as-f-location", "av-store")
        self.set_value(pg, "#as-f-count", "10")
        pg.click("#as-new-dlg [data-act=add]")
        pg.wait_for("!!document.getElementById('as-asset')")
        made = sorted(self.find(**{"f.category": "projectors", "size": "50"}), key=lambda i: i["asset_tag"])
        self.assertEqual([i["asset_tag"] for i in made], ["PJ-%05d" % n for n in range(1, 11)])
        for it in made:
            self.assertEqual((it["manufacturer"], it["model"], it["template"], it["location"]), ("Acme", "PJ-500", "acme-pj-500", "av-store"))
            self.assertEqual(it["specs"]["mount"], "ceiling")
        batches = {self.api("GET", "/api/v2/shelf/items/%s/history" % it["id"])["events"][-1].get("batch") for it in made}
        self.assertEqual(len(batches), 1, "one bulk action")
        self.assertTrue(batches.pop())

    def test_2_labels_pdf_with_qr_and_tag(self):
        it = self.find(q="ULXD4Q")[0]
        pg = self.signed_in("ada", "/assets#/assets/" + it["id"])
        pg.wait_for("!!document.getElementById('as-label')")
        pg.click("#as-label")
        pg.wait_for("!!document.querySelector('#as-lbl-preset option[value=\"avery-5160\"]')")
        self.set_value(pg, "#as-lbl-preset", "avery-5160")
        pg.js("HTMLAnchorElement.prototype.click = function () { window.__lbl = this.getAttribute('href'); }")
        pg.click("#as-lbl-dlg [data-act=labels]")
        href = pg.wait_for("window.__lbl")
        pdf = self.api("GET", href, raw=True)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        start = pdf.index(b"stream\n") + 7
        page = zlib.decompress(pdf[start:pdf.index(b"\nendstream", start)]).decode("latin-1")
        self.assertIn("(%s)" % it["asset_tag"], page, "the tag is printed as text")
        if not (shutil.which("zbarimg") and shutil.which("pdftoppm")):
            self.skipTest("QR decode needs zbarimg and pdftoppm (apt install zbar-tools poppler-utils)")
        tmp = tempfile.mkdtemp(prefix="aim-labels-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "l.pdf"), "wb") as fh:
            fh.write(pdf)
        subprocess.run(["pdftoppm", "-r", "600", "-png", os.path.join(tmp, "l.pdf"), os.path.join(tmp, "l")], check=True)
        found = set()
        for name in os.listdir(tmp):
            if name.endswith(".png"):
                found |= set(subprocess.run(["zbarimg", "-q", "--raw", os.path.join(tmp, name)], capture_output=True, text=True).stdout.split())
        self.assertIn(self.base + "/t/" + it["asset_tag"], found)

    def test_3_and_4_scan_checkout_two_taps_then_damaged_checkin(self):
        it = [i for i in self.find(q="SM58", size="50") if i.get("template") == "shure-sm58"][0]
        pg = self.signed_in("tom", "/t/" + it["asset_tag"], "m", ready=False)
        pg.wait_for("!!document.getElementById('as-qa') && !!document.getElementById('as-qa-checkout')")
        self.assertEqual(pg.hash, "#/scan/" + it["id"])
        pg.click("#as-qa-checkout")
        pg.click("#as-qa-me")
        pg.wait_for("!!document.getElementById('as-qa-checkin')")
        loan = self.item(it["id"])["assignment"]
        self.assertEqual((loan["person"], loan["to"]), (self.tom["id"], "Tom Tech"))
        self.assertTrue(loan.get("due"), "the default due date")
        pg.shot("aim-3-m")

        pg.click("#as-qa-checkin-damaged")
        pg.wait_for("!!document.getElementById('as-ci-dlg')")
        pg.click("#as-ci-damaged")
        self.set_value(pg, "#as-ci-note", "Grille dented, capsule rattles")
        pg.click("#as-ci-dlg [data-act=checkin]")
        pg.wait_for("!document.getElementById('as-ci-dlg') && !!document.getElementById('as-qa') && !document.getElementById('as-qa-checkin')")
        self.assertIn('repair', pg.js("document.getElementById('as-qa-status').textContent").lower())
        after = self.item(it["id"])
        self.assertNotIn("assignment", after)
        self.assertEqual((after["lifecycle"], after["condition"]), ("in_repair", "broken"))
        events = self.api("GET", "/api/v2/shelf/items/%s/history" % it["id"])["events"]
        self.assertTrue(any(e.get("note") == "Grille dented, capsule rattles" for e in events), events)
        pg.goto("#/assets/%s/history" % it["id"])
        pg.wait_for("document.querySelectorAll('#as-history tr.dt-row').length >= 3")
        self.assertIn("Grille dented", pg.js("document.getElementById('as-history').textContent"))

    def test_5_receive_issue_transfer(self):
        sk = self.api("POST", "/api/v2/shelf/stock", {"sku": "DMX-5P-25", "description": "DMX cable 5-pin 25 ft", "category": "connector",
                                                      "default_location": "av-store"}, "tom")
        pg = self.signed_in("tom", "/assets#/stock/" + sk["id"])
        pg.wait_for("!!document.getElementById('as-stock-item')")
        for act, values, text in (("receive", {"as-tx-qty": "50"}, "50 on hand"), ("issue", {"as-tx-qty": "12", "as-tx-who": "Easter set"}, "38 on hand"),
                                  ("transfer", {"as-tx-qty": "10", "as-tx-to": "van"}, "38 on hand")):
            pg.click("#as-stk-" + act)
            pg.wait_for("!!document.getElementById('as-tx-dlg')")
            for k, v in values.items():
                self.set_value(pg, "#" + k, v)
            pg.click("#as-tx-dlg [data-act=tx]")
            pg.wait_for("!document.getElementById('as-tx-dlg') && document.getElementById('as-stk-onhand').textContent.indexOf(%s) === 0" % json.dumps(text))
        pg.wait_for("document.querySelectorAll('#as-ledger tr.dt-row').length === 3")
        self.assertEqual(self.api("GET", "/api/v2/shelf/stock/" + sk["id"])["levels"], {"av-store": 28, "van": 10})
        levels = pg.js("Array.prototype.map.call(document.querySelectorAll('#as-levels dd'), function (d) { return d.getAttribute('data-k') + '=' + d.textContent; })")
        self.assertEqual(sorted(levels), ["av-store=28", "van=10"])
        pg.shot("aim-5-d")

    def test_6_low_stock_tile(self):
        low = [s["sku"] for s in self.api("GET", "/api/v2/shelf/stock")["items"] if s["low"]]
        self.assertIn("BAT-AA", low)
        pg = self.signed_in("ada", "/assets#/dashboard")
        pg.wait_for("!!document.querySelector('#as-tiles [data-k=low_stock]')")
        self.assertEqual(pg.js("document.querySelector('#as-tiles [data-k=low_stock] .as-tile-n').textContent"), str(len(low)))
        pg.click("#as-tiles [data-k=low_stock]")
        pg.wait_for("location.hash === '#/stock?low=1' && document.querySelectorAll('#as-stock tr.dt-row').length === %d" % len(low))
        self.assertIn("BAT-AA", pg.js("document.getElementById('as-stock').textContent"))

    def test_7_field_edits_in_history(self):
        it = self.find(q="Latitude")[1]
        pg = self.signed_in("ada", "/assets#/assets/" + it["id"])
        pg.wait_for("!!document.getElementById('as-edit')")
        pg.click("#as-edit")
        pg.wait_for("!!document.getElementById('as-edit-dlg')")
        self.set_value(pg, "#as-f-name", "Front desk laptop")
        self.set_value(pg, "#as-f-location", "booth")
        pg.click("#as-edit-dlg [data-act=save]")
        pg.wait_for("!document.getElementById('as-edit-dlg')")
        pg.goto("#/assets/%s/history" % it["id"])
        pg.wait_for("document.querySelectorAll('#as-history tr.dt-row').length >= 2")
        first = pg.js("document.querySelector('#as-history tr.dt-row').textContent")
        self.assertIn("Edited by ada", first)
        self.assertIn("Name: Latitude laptop \u2192 Front desk laptop", first)
        self.assertRegex(first, r"\d{4}-\d\d-\d\d \d\d:\d\d")
        ev = self.api("GET", "/api/v2/shelf/items/%s/history" % it["id"])["events"][0]
        self.assertEqual((ev["by"], ev["changes"]["name"], ev["changes"]["location"]), ("ada", ["Latitude laptop", "Front desk laptop"], ["office", "booth"]))

    def test_8_import_500_assets_with_preview_and_partial_apply(self):
        before = self.api("GET", "/api/v2/shelf/items?size=1")["total"]
        tmp = tempfile.mkdtemp(prefix="aim-import-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "donated-gear.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("Name,Category,Manufacturer,Model,Serial,Location,Purchase date,Cost\n")
            for n in range(1, 501):
                when = "not a date" if n % 100 == 0 else "%d/%d/2023" % (n % 12 + 1, n % 28 + 1)
                fh.write("Wireless pack %d,Audio,Shure,ULXD1,DON%05d,AV store,%s,\"$1,099.00\"\n" % (n, n, when))
        pg = self.signed_in("ada", "/assets#/import")
        pg.wait_for("!!document.getElementById('as-imp-file')")
        doc = pg.command("DOM.getDocument", {"depth": 1})
        node = pg.command("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": "#as-imp-file"})["nodeId"]
        pg.command("DOM.setFileInputFiles", {"nodeId": node, "files": [path]})
        pg.wait_for("!document.getElementById('as-imp-setup').hidden")
        pg.click("#as-imp-preview")
        pg.wait_for("document.getElementById('as-imp-counts').textContent.indexOf('Preview:') === 0", 60)
        self.assertEqual(pg.js("document.getElementById('as-imp-counts').textContent"), "Preview: 495 new \u00B7 5 problems. Rows with problems are left out.")
        self.assertEqual(self.api("GET", "/api/v2/shelf/items?size=1")["total"], before, "preview saves nothing")
        pg.shot("aim-8-d")
        pg.click("#as-imp-apply")
        pg.wait_for("!document.getElementById('as-imp-done').hidden", 60)
        self.assertEqual(self.api("GET", "/api/v2/shelf/items?size=1")["total"], before + 495)
        errs = self.api("GET", pg.js("document.getElementById('as-imp-errors').getAttribute('href')"), raw=True).decode("utf-8-sig")
        self.assertEqual(len(errs.strip().splitlines()), 6, "a header and the 5 problem rows")
        got = self.find(q="DON00001")[0]
        self.assertEqual((got["cost"], got["purchase_date"], got["location"], got["asset_tag"][:3]), (1099, "2023-02-02", "av-store", "AV-"))

    def test_9_volunteer_cannot_edit_or_see_money(self):
        it = self.find(q="Maverick")[0]
        self.assertIn("cost", self.item(it["id"]))
        pg = self.signed_in("vic", "/assets#/assets/" + it["id"], "m")
        pg.wait_for("!!document.getElementById('as-asset') && !!document.getElementById('as-checkout')")
        for absent in ("as-edit", "as-clone", "as-archive", "as-dispose"):
            self.assertFalse(pg.js("!!document.getElementById(%s)" % json.dumps(absent)), absent)
        page = pg.js("document.getElementById('as-asset').textContent")
        self.assertNotIn("Cost", page)
        self.assertNotIn("4,499", page)
        self.assertFalse(pg.js("!!document.querySelector('#as-nav a[data-view=import]')"))
        self.assertTrue(pg.js("document.getElementById('as-projects').hidden"), "no project access")
        pg.shot("aim-9-m")
        pg.goto("#/assets")
        pg.wait_for("document.querySelectorAll('#as-table tbody tr.dt-row').length > 0")
        self.assertFalse(pg.js("!!document.getElementById('as-new') || !!document.querySelector('#as-table .dt-row-check')"))

        mine = self.api("GET", "/api/v2/shelf/items/" + it["id"], user="vic")
        for key in ("cost", "vendor_id", "replacement_cost", "invoice", "funding_source"):
            self.assertNotIn(key, mine)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.api("PATCH", "/api/v2/shelf/items/" + it["id"], {"name": "Renamed"}, user="vic")
        self.assertEqual(ctx.exception.code, 403)
        book = zipfile.ZipFile(io.BytesIO(self.api("GET", "/api/v2/shelf/export/assets.xlsx", user="vic", raw=True)))
        header = book.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("Asset tag", header)
        self.assertNotIn("Cost", header)
        csv_text = self.api("GET", "/api/v2/shelf/export/assets.csv", user="vic", raw=True).decode("utf-8-sig")
        self.assertNotIn("Cost", csv_text.splitlines()[0])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.api("GET", "/api/v2/projects", user="vic")
        self.assertIn(ctx.exception.code, (403, 404))


if __name__ == "__main__":
    import unittest

    unittest.main()
