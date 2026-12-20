"""ASSETS › Kits: the Kits view, a kit's Contents tab, kit check-out and the return checklist (SPEC §6.18,
FR-AIM-20..23).

An editor adds an asset to a kit by its tag and a stock line with a quantity, then removes the asset; checking
out a kit with an item in repair names it in the dialog and the second press leaves it behind, the children
show "Part of kit" and cannot be checked in alone, and the Kits view lists the kit as out; the return
checklist ticks a scanned item, leaves another unticked (it becomes Missing), and refills the short stock line
from the store; at m the checklist has no horizontal scroll. Skips without Chrome (set ``FATHOM_CHROME``).
"""
from __future__ import annotations

import json
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase


class AssetKitsUi(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AssetKitsUi, cls).setUpClass()
        cls._api("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "store", "name": "AV store"}, {"id": "stage", "name": "Stage"}]})
        cls.xlr = cls._api("POST", "/api/v2/shelf/stock", {"sku": "XLR-10", "description": "XLR cable 10 m",
                                                           "default_location": "store"})
        cls._api("POST", "/api/v2/shelf/stock/%s/tx" % cls.xlr["id"], {"type": "receive", "qty": 20, "to": "store"})

    @classmethod
    def _api(cls, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(cls.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode()
        return json.loads(raw) if raw else None

    def _kit(self, name: str, children=(), stock=()):
        kit = self._api("POST", "/api/v2/shelf/items", {"name": name, "category": "kit", "location": "store"})
        kids = [self._api("POST", "/api/v2/shelf/items", {"name": c, "category": "audio", "location": "stage"}) for c in children]
        if kids or stock:
            self._api("PUT", "/api/v2/shelf/items/%s/kit" % kit["id"],
                      {"assets": [k["id"] for k in kids], "stock": [{"item": self.xlr["id"], "qty": q} for q in stock]})
        return kit, kids

    def _item(self, item_id: str):
        return self._api("GET", "/api/v2/shelf/items/" + item_id)

    def _ok(self, pg) -> None:
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)

    def _set(self, pg, sel: str, value: str) -> None:
        pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event('change', {bubbles: true})); el.dispatchEvent(new Event('input', {bubbles: true})); })"
              "(document.querySelector(%s))" % (json.dumps(value), json.dumps(sel)))

    def _enter(self, pg, sel: str) -> None:
        pg.js("document.querySelector(%s).dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))" % json.dumps(sel))

    def test_contents_add_by_tag_stock_and_remove(self):
        kit, _ = self._kit("Speech kit A")
        mic = self._api("POST", "/api/v2/shelf/items", {"name": "Handheld mic", "category": "audio", "location": "stage"})
        tag = mic.get("asset_tag") or mic["id"]
        with self.open("/assets#/assets/%s/contents" % kit["id"], "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-kit-code') && !!document.getElementById('as-kit-assets')")
            self.assertTrue(pg.js("!!document.querySelector('.as-tab[data-tab=contents]')"))
            self._set(pg, "#as-kit-code", tag)
            self._enter(pg, "#as-kit-code")
            pg.wait_for("!!document.querySelector('#as-kit-assets tr[data-item=%s]')" % mic["id"])
            pg.wait_for("document.querySelectorAll('#as-kit-sku option').length > 1")
            self._set(pg, "#as-kit-sku", self.xlr["id"])
            self._set(pg, "#as-kit-qty", "6")
            pg.click("#as-kit-add-stock")
            pg.wait_for("!!document.querySelector('#as-kit-stock tr[data-stock=%s]')" % self.xlr["id"])
            got = self._api("GET", "/api/v2/shelf/items/%s/kit" % kit["id"])
            self.assertEqual([a["id"] for a in got["assets"]], [mic["id"]])
            self.assertEqual([(s["item"], s["qty"]) for s in got["stock"]], [(self.xlr["id"], 6)])
            self.assertEqual(self._item(mic["id"])["location"], "store", "an added item moves to the kit's location")
            pg.shot("assets-kit-contents-d")
            pg.click("#as-kit-assets tr[data-item=%s] [data-act=remove]" % mic["id"])
            pg.wait_for("!document.querySelector('#as-kit-assets tr[data-item=%s]')" % mic["id"])
            self.assertNotIn("kit", self._item(mic["id"]))
        plain = self._api("POST", "/api/v2/shelf/items", {"name": "Lonely stand", "category": "audio"})
        with self.open("/assets#/assets/" + plain["id"], "d") as pg:
            pg.wait_for("!!document.getElementById('as-asset')")
            self.assertFalse(pg.js("!!document.querySelector('.as-tab[data-tab=contents]')"), "only kits have a Contents tab")

    def test_checkout_leaves_a_not_ready_item_behind(self):
        kit, kids = self._kit("Speech kit B", ["Mic B1", "Mic B2"])
        self._api("PATCH", "/api/v2/shelf/items/" + kids[1]["id"], {"lifecycle": "in_repair"})
        with self.open("/assets#/assets/" + kit["id"], "d") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-checkout')")
            pg.click("#as-checkout")
            pg.wait_for("!!document.getElementById('as-co-dlg')")
            pg.js("document.getElementById('as-co-to').value = 'Youth group'")
            pg.click("#as-co-dlg [data-act=checkout]")
            pg.wait_for("!document.getElementById('as-co-kit').hidden")
            self.assertIn(kids[1].get("asset_tag") or "Mic B2", pg.js("document.getElementById('as-co-kit').textContent"))
            self.assertNotIn("assignment", self._item(kit["id"]), "nothing goes out on the first press")
            pg.shot("assets-kit-checkout-d")
            pg.click("#as-co-dlg [data-act=checkout]")
            pg.wait_for("!document.getElementById('as-co-dlg')")
            self.assertEqual(self._item(kit["id"])["assignment"]["left_behind"], [kids[1]["id"]])
            self.assertEqual(self._item(kids[0]["id"])["assignment"]["kit"], kit["id"])
            self.assertNotIn("assignment", self._item(kids[1]["id"]))
            pg.goto("#/assets/" + kids[0]["id"])
            pg.wait_for("!!document.getElementById('as-kit-of')")
            self.assertIn("out with the kit", pg.js("document.getElementById('as-kit-of').textContent"))
            self.assertFalse(pg.js("!!document.getElementById('as-checkin') || !!document.getElementById('as-checkout')"))
            pg.goto("#/kits")
            pg.wait_for("!!document.querySelector('#as-kits tr[data-item=%s]')" % kit["id"])
            self.assertIn("Out: Youth group", pg.js("document.querySelector('#as-kits tr[data-item=%s]').textContent" % kit["id"]))

    def test_return_checklist_marks_missing_and_restocks(self):
        kit, kids = self._kit("Speech kit C", ["Mic C1", "Mic C2", "Mic C3"], [4])
        self._api("POST", "/api/v2/shelf/items/%s/checkout" % kit["id"], {"to": "Drama"})
        store_before = self._api("GET", "/api/v2/shelf/stock/" + self.xlr["id"])["levels"]["store"]
        with self.open("/assets#/assets/" + kit["id"], "m") as pg:
            self._ok(pg)
            pg.wait_for("!!document.getElementById('as-checkin')")
            pg.click("#as-checkin")
            pg.wait_for("!!document.getElementById('as-kit-ret-dlg') && document.querySelectorAll('.as-kit-row').length === 3")
            self.assertIn("0 of 3 back", pg.js("document.getElementById('as-kit-count').textContent"))
            self._set(pg, "#as-kit-scan", kids[0].get("asset_tag") or kids[0]["id"])
            self._enter(pg, "#as-kit-scan")
            pg.js("document.querySelector('.as-kit-row[data-item=%s] [data-f=back]').click()" % kids[1]["id"])
            pg.js("document.querySelector('.as-kit-row[data-item=%s] [data-f=damaged]').click()" % kids[1]["id"])
            self._set(pg, ".as-kit-row[data-item=%s] [data-f=note]" % kids[1]["id"], "Grille dented")
            self._set(pg, ".as-kit-srow [data-f=returned]", "3")
            self._set(pg, "#as-kit-restock", "store")
            self.assertEqual(pg.js("document.getElementById('as-kit-count').textContent"), "2 of 3 back \u00B7 1 XLR-10 short")
            self.assertLessEqual(pg.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
            pg.shot("assets-kit-return-m")
            pg.click("#as-kit-ret-dlg [data-act=checkin]")
            pg.wait_for("!document.getElementById('as-kit-ret-dlg')")
        self.assertNotIn("assignment", self._item(kit["id"]))
        self.assertEqual(self._item(kids[2]["id"])["lifecycle"], "lost")
        self.assertEqual(self._item(kids[1]["id"])["condition"], "broken")
        self.assertNotIn("assignment", self._item(kids[0]["id"]))
        self.assertEqual(self._api("GET", "/api/v2/shelf/stock/" + self.xlr["id"])["levels"]["store"], store_before - 1)


if __name__ == "__main__":
    import unittest
    unittest.main()
