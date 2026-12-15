"""LED wall utility (SPEC §6.13.12): the Add gear "LED wall" tab, the device page "LED wall" tab and
the pixel map export, at desktop (d) and phone (m) sizes.

Each size creates its own wall in its own project (d: campus-demo, m: sunday-demo) so the runs do
not share state. Skips without Chrome. ``FATHOM_UI_SHOTS=<dir>`` writes create/edit screenshots.
"""
from __future__ import annotations

import json

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

FORM = {"model": "Test Panel 500", "manufacturer": "Acme", "px_w": "128", "px_h": "128", "width_mm": "500", "height_mm": "500",
        "power_max_w": "150", "columns": "12", "rows": "6"}

SET = """(function (sel, vals) {
  var root = document.querySelector(sel);
  Object.keys(vals).forEach(function (k) {
    var el = root.querySelector('input[name="' + k + '"]');
    el.value = vals[k];
    el.dispatchEvent(new Event('input', {bubbles: true}));
  });
  return true;
})(%s, %s)"""

CAPTURE = """(function () {
  window.__lwBlobs = [];
  var orig = URL.createObjectURL;
  URL.createObjectURL = function (b) { window.__lwBlobs.push(b); return orig.call(URL, b); };
  return true;
})()"""


def stat(pg, key, root=".lw-preview"):
    return pg.js("(function () { var e = document.querySelector('%s [data-stat=%s] dd'); return e ? e.textContent : null; })()" % (root, key))


class LedWallUi(UiCase):
    def no_errors(self, pg) -> None:
        self.assertEqual(pg.js("window.__fathomErrors || []"), [])

    def open_wall_tab(self, pg):
        pg.click(".pd-landing .pd-add")
        pg.wait_for("!!document.querySelector('.app-dialog .pf-tabs') && document.getAnimations().length === 0")
        # the phone bottom sheet grows (and its tabs move) once the preset list has loaded
        pg.wait_for("document.querySelector('.pf-tab.on').textContent !== 'Presets' || document.querySelectorAll('.pf-list li[data-pick]').length > 0")
        pg.wait_for("Array.prototype.some.call(document.querySelectorAll('.pf-tab'), function (b) { return b.textContent === 'LED wall'; })")
        pg.js("Array.prototype.filter.call(document.querySelectorAll('.pf-tab'), function (b) { return b.textContent === 'LED wall'; })[0].setAttribute('data-lw-tab', '1')")
        pg.click(".pf-tab[data-lw-tab]")
        pg.wait_for("document.querySelector('.pf-tab.on').textContent === 'LED wall'")
        pg.wait_for("!!document.querySelector('.app-dialog .lw-form input[name=model]')")

    def create_and_edit(self, size, project):
        land = "#/%s/main/devices" % project
        with self.open(land, size) as pg:
            self.assertEqual(pg.smoke["errors"], [])
            pg.wait_for("document.querySelectorAll('.pd-landing tr.dt-row').length > 0")
            self.open_wall_tab(pg)
            self.assertTrue(pg.js("!!document.querySelector('.lw-preview .lw-empty')"), "empty preview before specs")
            self.assertFalse(pg.js("document.querySelector('.app-dialog footer button.primary').hidden"), "Create device is offered")
            pg.click(".app-dialog footer button.primary")
            self.assertTrue(pg.js("!!document.querySelector('.app-dialog')"), "an incomplete wall does not close the dialog")
            self.assertIn("required", pg.js("document.querySelector('[data-field=model] .lw-err').textContent"))
            pg.js(SET % (json.dumps(".app-dialog .lw-form"), json.dumps(dict(FORM, **{"canvas_w": "1920", "canvas_h": "1080"}))))
            self.assertTrue(pg.js("!!document.querySelector('.app-dialog .lw-name')"))
            pg.js("""(function () { var n = document.querySelector('.app-dialog .lw-name'); n.value = 'Main LED wall';
              n.dispatchEvent(new Event('input', {bubbles: true})); })()""")
            pg.wait_for("document.querySelectorAll('.app-dialog .lw-art .lw-cell').length === 72")
            self.assertEqual(stat(pg, "panels"), "72 (12 \u00d7 6)")
            self.assertEqual(stat(pg, "resolution"), "1,536 \u00d7 768 px (1.18 MP)")
            self.assertEqual(stat(pg, "aspect"), "2:1 (2.00:1)")
            self.assertEqual(stat(pg, "pitch"), "3.906 mm")
            self.assertEqual(stat(pg, "weight"), "not entered", "no spec is guessed")
            self.assertIn("Fits 1920 \u00d7 1080", stat(pg, "canvas"))
            self.assertLessEqual(pg.page_hscroll(), 0)
            pg.shot("ledwall-create-" + size)
            pg.click(".app-dialog footer button.primary")
            pg.wait_for("location.hash.indexOf('/devices/main-led-wall') > 0")
            pg.wait_for("!!document.querySelector('.eh-tab[data-tab=ledwall]')")
            dev = pg.wait_for("(%s)" % self.saved_device_expr(project, "main-led-wall"), timeout=20)
            self.assertEqual(dev["count"], 72)
            self.assertEqual((dev["kind"], dev["manufacturer"], dev["model"]), ("display", "Acme", "Test Panel 500"))
            self.assertEqual(dev["led_wall"], {"panel": {"model": "Test Panel 500", "manufacturer": "Acme", "px_w": 128, "px_h": 128,
                                                         "width_mm": 500, "height_mm": 500, "power_max_w": 150},
                                               "columns": 12, "rows": 6, "canvas": {"width": 1920, "height": 1080}})
            self.assertEqual(dev["ports"], [])

            pg.click(".eh-tab[data-tab=ledwall]")
            pg.wait_for("location.hash.indexOf('/devices/main-led-wall/ledwall') > 0")
            pg.wait_for("document.querySelectorAll('.lw-editor .lw-art .lw-cell').length === 72")
            self.assertTrue(pg.js("document.querySelector('.lw-save').disabled"), "nothing to save yet")
            self.assertEqual(pg.js("document.querySelector('.lw-editor input[name=columns]').value"), "12")
            pg.js(SET % (json.dumps(".lw-editor"), json.dumps({"columns": "16", "rows": "9", "weight_kg": "7.5"})))
            pg.wait_for("document.querySelectorAll('.lw-editor .lw-art .lw-cell').length === 144")
            self.assertEqual(stat(pg, "resolution", ".lw-editor"), "2,048 \u00d7 1,152 px (2.36 MP)")
            self.assertEqual(stat(pg, "aspect", ".lw-editor"), "16:9 (1.78:1)")
            self.assertIn("Spills over by 128 px wide and 72 px high", stat(pg, "canvas", ".lw-editor"))
            self.assertEqual(stat(pg, "weight", ".lw-editor"), "1080 kg")
            self.assertLessEqual(pg.page_hscroll(), 0)
            pg.shot("ledwall-edit-" + size)
            pg.click(".lw-save")
            dev = pg.wait_for("(%s).then(function (d) { return d && d.count === 144 ? d : null; })" % self.saved_device_expr(project, "main-led-wall"), timeout=20)
            self.assertEqual((dev["led_wall"]["columns"], dev["led_wall"]["rows"], dev["led_wall"]["panel"]["weight_kg"]), (16, 9, 7.5))

            pg.wait_for("document.querySelectorAll('.lw-editor .lw-art .lw-cell').length === 144")
            pg.js(CAPTURE)
            pg.click(".lw-export[data-fmt=svg]")
            svg = pg.wait_for("window.__lwBlobs.length ? window.__lwBlobs[0].text() : null")
            self.assertIn('width="2048" height="1152"', svg)
            self.assertEqual(svg.count('class="lw-cell"'), 144)
            self.assertIn('data-panel="P9"', svg)
            pg.click(".lw-export[data-fmt=png]")
            png_type = pg.wait_for("window.__lwBlobs.length > 1 ? window.__lwBlobs[1].type : null", timeout=20)
            self.assertEqual(png_type, "image/png")
            size_px = pg.js("""createImageBitmap(window.__lwBlobs[1]).then(function (b) { return [b.width, b.height]; })""")
            self.assertEqual(size_px, [2048, 1152], "the PNG is one file pixel per output pixel")
            self.no_errors(pg)

            pg.goto(land)
            pg.wait_for("document.querySelectorAll('.pd-landing tr.dt-row').length > 0")
            self.open_wall_tab(pg)
            pg.wait_for("!!document.querySelector('.app-dialog .lw-pick')")
            self.assertIn("Acme Test Panel 500 \u00b7 128 \u00d7 128 px", pg.js("document.querySelector('.lw-pick').textContent"))
            pg.js("""(function () { var s = document.querySelector('.lw-pick'); s.value = '0'; s.dispatchEvent(new Event('change', {bubbles: true})); })()""")
            self.assertEqual(pg.js("document.querySelector('.app-dialog input[name=px_w]').value"), "128")
            self.assertEqual(pg.js("document.querySelector('.app-dialog input[name=weight_kg]').value"), "7.5")
            pg.press("Escape")
            pg.wait_for("!document.querySelector('.app-dialog')")
            self.no_errors(pg)

    def saved_device_expr(self, project, dev_id):
        return """fetch('/api/v2/projects/%s').then(function (r) { return r.json(); }).then(function (j) {
          return (j.doc.devices || []).filter(function (d) { return d.id === %s; })[0] || null; })""" % (project, json.dumps(dev_id))

    def test_desktop(self):
        self.create_and_edit("d", "campus-demo")

    def test_phone(self):
        self.create_and_edit("m", "sunday-demo")

    def test_bom_lists_panels(self):
        with self.open("#/campus-demo/main/devices", "d") as pg:
            pg.wait_for("document.querySelectorAll('.pd-landing tr.dt-row').length > 0")
            rev = pg.js("fetch('/api/v2/projects/campus-demo').then(function (r) { return r.json(); }).then(function (j) { return j.revision; })")
            dev = {"id": "bom-wall", "name": "BOM wall", "kind": "display", "room": "main", "model": "BOM Panel", "count": 20, "ports": [],
                   "led_wall": {"panel": {"model": "BOM Panel", "px_w": 64, "px_h": 64}, "columns": 5, "rows": 4}}
            st = pg.js("""fetch('/api/v2/projects/campus-demo/changes', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Fathom': '1'},
              body: JSON.stringify({base_revision: %s, ops: [{op: 'put', coll: 'devices', id: 'bom-wall', value: %s}]})}).then(function (r) { return r.status; })"""
                       % (json.dumps(rev), json.dumps(dev)))
            self.assertEqual(st, 200)
            qty = pg.js("""fetch('/api/v2/projects/campus-demo/schedules/bom').then(function (r) { return r.json(); }).then(function (j) {
              return j.rows.filter(function (r) { return r.model === 'BOM Panel'; }).map(function (r) { return r.qty; }); })""")
            self.assertEqual(qty, [20])

    def test_count_mismatch_is_fixed_by_saving(self):
        with self.open("#/campus-demo/main/devices", "d") as pg:
            pg.wait_for("document.querySelectorAll('.pd-landing tr.dt-row').length > 0")
            rev = pg.js("fetch('/api/v2/projects/campus-demo').then(function (r) { return r.json(); }).then(function (j) { return j.revision; })")
            dev = {"id": "ro-wall", "name": "RO wall", "kind": "display", "room": "main", "model": "RO Panel", "count": 5, "ports": [],
                   "led_wall": {"panel": {"model": "RO Panel", "px_w": 64, "px_h": 64}, "columns": 2, "rows": 2}}
            pg.js("""fetch('/api/v2/projects/campus-demo/changes', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Fathom': '1'},
              body: JSON.stringify({base_revision: %s, ops: [{op: 'put', coll: 'devices', id: 'ro-wall', value: %s}]})}).then(function (r) { return r.status; })"""
                  % (json.dumps(rev), json.dumps(dev)))
            pg.goto("#/campus-demo/main/devices/ro-wall/ledwall")
            pg.reload()
            pg.wait_for("document.querySelectorAll('.lw-editor .lw-art .lw-cell').length === 4")
            self.assertIn("Count is 5 but the grid has 4 panels", pg.js("document.querySelector('.lw-warn-box').textContent"))
            self.assertFalse(pg.js("document.querySelector('.lw-save').disabled"), "a mismatched count can be fixed by saving")
            pg.click(".lw-save")
            dev = pg.wait_for("(%s).then(function (d) { return d && d.count === 4 ? d : null; })" % self.saved_device_expr("campus-demo", "ro-wall"), timeout=20)
            self.assertEqual(dev["count"], 4)
            self.no_errors(pg)
