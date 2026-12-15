"""Patch table: sort modes, collapse all, custom input/output columns and inline cable type.

Runs against the real app on a ``tests/_ui.py`` server (``campus-demo`` sample). Skips without
Chrome; set ``FATHOM_CHROME=/usr/bin/google-chrome-stable``. With ``FATHOM_UI_SHOTS`` set it writes
``pt-knox-<d|t|m>.png`` and ``pt-knox-collapsed-d.png``.
"""
from __future__ import annotations

import json
import time
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

TABLE = "#/campus-demo/main/table"
SORTED = """(function (mode) {
  var bs = document.querySelectorAll('.pt-block');
  if (document.getElementById('pt-sort').value !== mode || bs.length < 2) return false;
  var v = Array.prototype.map.call(bs, function (b) {
    return mode === 'name' ? b.getAttribute('aria-label').toLowerCase() : -parseInt(b.querySelector('.pt-stats').textContent.split('\\u00b7')[1], 10);
  });
  for (var i = 1; i < v.length; i++) {
    if (mode === 'name' ? v[i - 1].localeCompare(v[i], undefined, {numeric: true}) > 0 : v[i - 1] > v[i]) return false;
  }
  return true;
})(%s)"""


def server_doc(base: str) -> dict:
    with urllib.request.urlopen(base + "/api/v2/projects/campus-demo", timeout=30) as r:
        return json.loads(r.read().decode())["doc"]


def blocks_ready(pg, timeout: float = 20.0) -> None:
    pg.wait_for("!!document.querySelector('.pt-root[data-mode=blocks] .pt-block')", timeout)


def block_names(pg) -> list:
    return pg.js("Array.prototype.map.call(document.querySelectorAll('.pt-block'), function (b) { return b.getAttribute('data-device'); })")


def set_value(pg, selector: str, value: str, event: str = "change") -> None:
    pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event(%s, {bubbles: true})); })(document.querySelector(%s))"
          % (json.dumps(value), json.dumps(event), json.dumps(selector)))


class PatchTableKnoxUi(UiCase):
    def wait_server(self, fn, what: str, timeout: float = 15.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if fn():
                return
            time.sleep(0.2)
        self.fail("timed out waiting for the server: " + what)

    def test_sort_modes_reorder_and_persist(self):
        with self.open(TABLE + "?mode=blocks", "d") as pg:
            blocks_ready(pg)
            base = block_names(pg)
            self.assertGreater(len(base), 5)
            set_value(pg, "#pt-sort", "name")
            pg.wait_for(SORTED % '"name"')
            self.assertEqual(pg.js("localStorage.getItem('fathom.ui.patchtable.sort')"), "name")
            set_value(pg, "#pt-sort", "patched")
            pg.wait_for(SORTED % '"patched"')
            pg.reload()
            blocks_ready(pg)
            pg.wait_for(SORTED % '"patched"')
            set_value(pg, "#pt-sort", "map")
            pg.wait_for("(function (b) { return b && b.getAttribute('data-device') === %s; })(document.querySelector('.pt-block'))" % json.dumps(base[0]))
            self.assertEqual(pg.js("(window.__fathomErrors || []).length"), 0)

    def test_collapse_all_button_and_shortcut(self):
        with self.open(TABLE + "?mode=blocks", "d") as pg:
            blocks_ready(pg)
            pg.click("#pt-collapse")
            pg.wait_for("document.querySelectorAll('.pt-block:not(.pt-folded)').length === 0")
            self.assertEqual(pg.js("document.getElementById('pt-collapse').textContent"), "Expand all")
            self.assertEqual(pg.js("document.querySelectorAll('.pt-cols:not([hidden])').length"), 0)
            self.assertTrue(pg.js("document.querySelector('.pt-block .pt-stats').textContent.indexOf('patched') > 0"))
            pg.shot("pt-knox-collapsed-d")
            pg.js("document.activeElement && document.activeElement.blur()")
            pg.press("c")
            pg.wait_for("document.querySelectorAll('.pt-block.pt-folded').length === 0")
            first = pg.js("document.querySelector('.pt-block').getAttribute('data-device')")
            pg.click(".pt-block[data-device=%s] .pt-fold" % json.dumps(first))
            pg.wait_for("document.querySelector('.pt-block[data-device=%s]').classList.contains('pt-folded')" % first)
            self.assertEqual(pg.js("document.querySelector('.pt-block[data-device=%s] .pt-fold').getAttribute('aria-expanded')" % first), "false")
            self.assertEqual(pg.js("document.querySelectorAll('.pt-block.pt-folded').length"), 1)
            self.assertEqual(pg.js("document.getElementById('pt-collapse').textContent"), "Collapse all")

    def test_custom_column_and_inline_cable_type(self):
        with self.open(TABLE + "?mode=blocks", "d") as pg:
            blocks_ready(pg)
            pg.click(".pt-addcol[data-side=in]")
            pg.wait_for("!!document.querySelector('.app-dialog input')")
            set_value(pg, ".app-dialog input", "Mic", "input")
            pg.click(".app-dialog button.primary")
            pg.wait_for("document.querySelectorAll('.pt-table th.pt-custom[data-col=mic]').length > 0")
            self.assertEqual(pg.js("document.querySelectorAll('.pt-addcol[data-side=out]').length > 0"), True)
            sel = ".pt-field[data-col=mic]"
            key = pg.js("document.querySelector(%s).getAttribute('data-key')" % json.dumps(sel))
            set_value(pg, ".pt-field[data-key=%s]" % json.dumps(key), "SM58")
            dev, port = key.split(":")[:2]
            self.wait_server(lambda: any(((p.get("fields") or {}).get("mic") == "SM58") for d in server_doc(self.base)["devices"] if d["id"] == dev
                                         for p in d.get("ports") or [] if p["id"] == port), "field saved")
            pg.reload()
            blocks_ready(pg)
            self.assertEqual(pg.js("document.querySelector('.pt-field[data-key=%s]').value" % json.dumps(key)), "SM58", "value saved to the port")

            btn = pg.js("(function (b) { return [b.getAttribute('data-cable'), b.closest('tr').getAttribute('data-cable')]; })(document.querySelector('.pt-medium'))")
            self.assertEqual(btn[0], btn[1])
            pg.click(".pt-medium[data-cable=%s]" % json.dumps(btn[0]))
            pg.wait_for("!!document.querySelector('.pt-medium-sel')")
            set_value(pg, ".pt-medium-sel", "optocore")
            pg.wait_for("(function (b) { return b && b.getAttribute('title').indexOf('OptoCore') >= 0; })(document.querySelector('.pt-medium[data-cable=%s]'))" % json.dumps(btn[0]))
            self.wait_server(lambda: any(c.get("medium") == "optocore" for c in server_doc(self.base)["cables"] if c["id"] == btn[0]), "cable type saved")

            pg.goto(TABLE + "?mode=rows")
            pg.wait_for("!!document.querySelector('.pt-rows th[data-col=\"field:in:mic\"]')")
            self.assertIn("SM58", pg.js("document.querySelector('.pt-rows tbody').textContent"))
            self.assertEqual(pg.js("(window.__fathomErrors || []).length"), 0)

            pg.goto(TABLE + "?mode=blocks")
            blocks_ready(pg)
            pg.click(".pt-table th.pt-custom[data-col=mic] .pt-colhead")
            pg.wait_for("!!document.querySelector('.app-dialog input')")
            set_value(pg, ".app-dialog input", "", "input")
            pg.click(".app-dialog button.primary")
            pg.wait_for("!!document.querySelector('.app-dialog footer button')")
            pg.js("(function (bs) { bs[bs.length - 1].click(); })(document.querySelectorAll('.app-dialog footer button'))")
            pg.wait_for("document.querySelectorAll('.pt-table th.pt-custom').length === 0")

    def test_controls_fit_at_three_sizes(self):
        for size in ("d", "t", "m"):
            with self.subTest(size=size), self.open(TABLE + "?mode=blocks", size) as pg:
                blocks_ready(pg)
                self.assertEqual(pg.smoke["errors"], [])
                for sel in ("#pt-sort", "#pt-collapse", ".pt-block .pt-fold", ".pt-addcol[data-side=in]"):
                    r = pg.js("(function (e) { var r = e.getBoundingClientRect(); return [r.width, r.height]; })(document.querySelector(%s))" % json.dumps(sel))
                    self.assertGreater(min(r), 0, "%s visible at %s" % (sel, size))
                    if size != "d" and sel != "#pt-sort":
                        self.assertGreaterEqual(min(r), 44, "%s is a 44px target at %s" % (sel, size))
                self.assertLessEqual(pg.page_hscroll(), 0)
                pg.shot("pt-knox-" + size)
