"""Swap device (FR-LIB-09) in the real app: inspector → template picker → mapping preview with an
unresolved connection that blocks the Swap button until it is decided → one undoable step; the device
page overflow menu on a phone (bottom sheet, card rows, 44 px targets, no sideways scroll); the patch
canvas context menu. Skips without Chrome; set ``FATHOM_CHROME=/usr/bin/google-chrome-stable``. With
``FATHOM_UI_SHOTS`` set it writes ``swap-unresolved-d``, ``swap-ready-d`` and ``swap-m``.
"""
from __future__ import annotations

import json
import time
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

CHAPEL = "#/campus-demo/chapel/"
DIALOG = ".app-dialog.sw-dialog"


def q(s: str) -> str:
    return json.dumps(s)


class SwapUi(UiCase):
    def api_doc(self):
        with urllib.request.urlopen(self.base + "/api/v2/projects/campus-demo", timeout=10) as r:
            return json.loads(r.read().decode())["doc"]

    def wait_doc(self, test, timeout=15.0):
        end = time.time() + timeout
        while time.time() < end:
            doc = self.api_doc()
            if test(doc):
                return doc
            time.sleep(0.25)
        self.fail("server doc never reached the expected state")

    def device(self, doc, did):
        return next(d for d in doc["devices"] if d["id"] == did)

    def pick_template(self, pg, query, tid):
        pg.wait_for("!!document.querySelector('.pf-root')")
        pg.wait_for("document.querySelector('.app-dialog h2').textContent.indexOf('to\u2026') > 0")
        tabs = pg.js("Array.prototype.map.call(document.querySelectorAll('.pf-tab'), function (b) { return b.textContent; })")
        self.assertFalse({"Equipment shelf", "LED wall"} & set(tabs), "a swap only picks a template; it never adds a device")
        if pg.js("!!document.querySelector('.pf-tabs')"):
            pg.js("Array.prototype.filter.call(document.querySelectorAll('.pf-tab'), function (b) { return b.textContent === 'Library'; })[0].click()")
        pg.js("(function (i) { i.value = %s; i.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('.pf-panel input.search-input'))" % q(query))
        sel = "li[data-pick=%s]" % q(tid)
        pg.wait_for("!!document.querySelector(%s)" % q(sel))
        pg.click(sel)

    def test_inspector_swap_needs_a_decision_and_undoes(self):
        with self.open(CHAPEL + "patch?sel=device:ch-mixer", "d") as pg:
            pg.wait_for("!!document.querySelector('#app-inspector [data-action=swap]')")
            pg.click("#app-inspector [data-action=swap]")
            self.pick_template(pg, "x32", "behringer-x32")
            unresolved = DIALOG + " tr[data-port='ny64-d-primary'][data-status=unresolved]"
            pg.wait_for("!!document.querySelector(%s)" % q(unresolved))
            self.assertTrue(pg.js("document.querySelector(%s).disabled" % q(DIALOG + " [data-action=swap]")), "Swap is blocked while a connection is undecided")
            self.assertFalse(pg.js("document.querySelector('.sw-callout').hidden"))
            self.assertIn("1 needs a decision", pg.js("document.querySelector('[data-chip=unresolved]').textContent"))
            self.assertIn("Decide 1 connected port", pg.js("document.querySelector('.sw-status').textContent"))
            self.assertEqual(pg.js("document.querySelector(%s + ' tbody tr').getAttribute('data-port')" % q(DIALOG)), "ny64-d-primary", "decisions are listed first")
            row9 = DIALOG + " select.sw-pick[data-port='omni-out-9']"
            self.assertEqual(pg.js("document.querySelector(%s).value" % q(row9)), "")
            self.assertEqual(pg.js("document.querySelector(%s).selectedOptions[0].textContent" % q(row9)), "Automatic: XLR Out 9")
            self.assertIn("Behringer X32", pg.js("document.querySelector('.sw-to').textContent"))
            self.assertIn("inventory", pg.js("document.querySelector('.sw-kept').textContent"))
            self.assertLessEqual(pg.page_hscroll(), 0)
            pg.shot("swap-unresolved-d")
            # map Omni Out 9 by hand, then keep the Dante card port
            pg.js("(function (s) { s.value = 'xlr-out-12'; s.dispatchEvent(new Event('change', {bubbles: true})); })(document.querySelector(%s))" % q(row9))
            pg.wait_for("(function () { var r = document.querySelector(%s); return r && r.closest('tr').querySelector('.sw-match').textContent.indexOf('your choice') >= 0; })()" % q(row9))
            pg.click(unresolved + " [data-quick=keep]")
            pg.wait_for("!!document.querySelector(%s)" % q(DIALOG + " tr[data-port='ny64-d-primary'][data-status=kept]"))
            pg.wait_for("!document.querySelector(%s).disabled" % q(DIALOG + " [data-action=swap]"))
            pg.shot("swap-ready-d")
            pg.click(DIALOG + " [data-action=swap]")
            pg.wait_for("!document.querySelector(%s)" % q(DIALOG))
            doc = self.wait_doc(lambda d: self.device(d, "ch-mixer").get("template") == "behringer-x32")
            mx = self.device(doc, "ch-mixer")
            self.assertEqual(mx["name"], "Chapel mixer")
            self.assertIn("ny64-d-primary", [p["id"] for p in mx["ports"]])
            ends = {c["id"]: c for c in doc["cables"]}
            self.assertTrue(any(c["from"] == {"device": "ch-mixer", "port": "xlr-out-12"} for c in ends.values()))
            self.assertFalse(any(c[e].get("device") == "ch-mixer" and c[e].get("port", "").startswith("omni-out") for c in ends.values() for e in ("from", "to")))
            self.assertEqual(pg.js("window.__fathomErrors"), [])
            pg.click("#app-undo")
            self.wait_doc(lambda d: self.device(d, "ch-mixer").get("template") == "yamaha-tf-rack")

    def test_device_page_on_a_phone(self):
        with self.open(CHAPEL + "devices/ch-atem", "m") as pg:
            pg.wait_for("!!document.querySelector('.eh-more')")
            pg.click(".eh-more")
            pg.wait_for("!document.querySelector('.eh-menu').hidden")
            pg.click(".eh-menu [data-action=swap]")
            self.pick_template(pg, "atem mini pro iso", "blackmagic-atem-mini-pro-iso")
            pg.wait_for("!!document.querySelector(%s + ' tbody tr[data-status=ok]')" % q(DIALOG))
            pg.wait_for("!document.querySelector(%s).disabled" % q(DIALOG + " [data-action=swap]"))
            self.assertTrue(pg.js("document.querySelector('.sw-callout').hidden"))
            self.assertLessEqual(pg.page_hscroll(), 0)
            self.assertEqual(pg.js("getComputedStyle(document.querySelector('.sw-table thead')).display"), "none", "rows become cards on a phone")
            r = pg.rect(DIALOG + " select.sw-pick")
            self.assertGreaterEqual(r["height"], 44)
            box = pg.rect(DIALOG)
            self.assertGreaterEqual(box["y"] + box["height"], pg.js("innerHeight") - 2, "bottom sheet")
            pg.shot("swap-m")
            pg.click(DIALOG + " [data-action=swap]")
            pg.wait_for("!document.querySelector(%s)" % q(DIALOG))
            doc = self.wait_doc(lambda d: self.device(d, "ch-atem").get("template") == "blackmagic-atem-mini-pro-iso")
            self.assertEqual(self.device(doc, "ch-atem")["model"], "ATEM Mini Pro ISO")
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_patch_canvas_menu_offers_swap(self):
        with self.open(CHAPEL + "patch", "d") as pg:
            card = ".pv-card[data-device=ch-cam] .pv-title"
            pg.wait_for("!!document.querySelector(%s)" % q(card))
            r = pg.rect(card)
            x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
            pg.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "right", "buttons": 2, "clickCount": 1})
            pg.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "right", "buttons": 0, "clickCount": 1})
            items = pg.wait_for("(function () { var m = document.querySelector('.pv-menu'); return m && !m.hidden && Array.prototype.map.call(m.querySelectorAll('.pv-mi'), function (b) { return b.textContent; }); })()", 5)
            self.assertIn("Swap device\u2026", items)
            pg.js("Array.prototype.filter.call(document.querySelectorAll('.pv-menu .pv-mi'), function (b) { return b.textContent === 'Swap device\u2026'; })[0].click()")
            pg.wait_for("!!document.querySelector('.pf-root')")
            self.assertIn("Swap Chapel camera to\u2026", pg.js("document.querySelector('.app-dialog h2').textContent"))
            pg.press("Escape")
            pg.wait_for("!document.querySelector('.pf-root')")
            self.assertEqual(pg.js("window.__fathomErrors"), [])
