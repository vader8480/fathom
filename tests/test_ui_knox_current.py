"""Knox parity, second pass, in the app: inventory tiles / location chips / qty, Settings › Project
*Duplicate project*, Settings › Locations temporary and due, the inspector *Clock & network*
section and right-angle patch wires.

Runs against the real app on a ``tests/_ui.py`` server (``campus-demo`` sample). Skips without
Chrome; set ``FATHOM_CHROME=/usr/bin/google-chrome-stable``. With ``FATHOM_UI_SHOTS`` set it writes
``knox-inv-<d|t|m>.png``, ``knox-pv-angles-d.png`` and ``knox-clock-d.png``.
"""
from __future__ import annotations

import json
import time
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

P = "#/campus-demo/main/"


def api(base: str, method: str, path: str, body=None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json", "X-Fathom": "1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode() or "{}")


class KnoxCurrentUi(UiCase):
    def wait_server(self, fn, what: str, timeout: float = 15.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if fn():
                return
            time.sleep(0.2)
        self.fail("timed out waiting for the server: " + what)

    def test_inventory_tiles_locations_and_qty(self):
        summary = api(self.base, "GET", "/api/v2/projects/campus-demo/schedules/inventory?room=*")["summary"]
        for size in ("d", "t", "m"):
            with self.subTest(size=size), self.open(P + "inventory", size) as pg:
                pg.wait_for("!!document.querySelector('#inv-table tbody tr.dt-row') && !!document.querySelector('#inv-summary .inv-tile')")
                self.assertEqual(pg.smoke["errors"], [])
                tiles = pg.js("""Array.prototype.map.call(document.querySelectorAll('#inv-summary .inv-tile'), function (t) {
                  return [t.getAttribute('data-tile'), t.querySelector('.inv-tile-v').textContent]; })""")
                self.assertEqual([t[0] for t in tiles], ["units", "value", "in_use", "free"])
                self.assertLessEqual(pg.page_hscroll(), 0)
                if size == "d":
                    pg.click("#inv-scope")
                    pg.js("(function (s) { s.value = '*'; s.dispatchEvent(new Event('change', {bubbles: true})); })(document.getElementById('inv-scope'))")
                    pg.wait_for("document.querySelector('#inv-summary [data-tile=units] .inv-tile-v').textContent === %s" % json.dumps(str(summary["units"])))
                    self.assertTrue(pg.js("!!document.querySelector('#inv-table thead th[data-col=qty]')"))
                    loc = next(e for e in summary["locations"] if e["id"])
                    pg.click("#inv-summary .inv-loc[data-location=%s]" % json.dumps(loc["id"]))
                    pg.wait_for("document.querySelector('#inv-summary .inv-loc[data-location=%s]').getAttribute('aria-pressed') === 'true'" % json.dumps(loc["id"]))
                    n = pg.js("document.querySelectorAll('#inv-table tbody tr.dt-row').length")
                    self.assertGreater(n, 0)
                    cells = pg.js("Array.prototype.map.call(document.querySelectorAll('#inv-table tbody tr.dt-row td[data-col=location]'), function (c) { return c.textContent; })")
                    self.assertTrue(all(c == loc["name"] for c in cells), cells)
                    pg.click("#inv-summary .inv-loc[data-location=%s]" % json.dumps(loc["id"]))
                    pg.wait_for("document.querySelector('#inv-summary .inv-loc[data-location=%s]').getAttribute('aria-pressed') === 'false'" % json.dumps(loc["id"]))
                    self.assertTrue(pg.js("document.getElementById('inv-q-elsewhere').hidden"), "no other projects share units")
                pg.shot("knox-inv-" + size)

    def test_temporary_location_due_chip(self):
        doc = api(self.base, "GET", "/api/v2/projects/campus-demo")
        loc = doc["doc"]["locations"][0]["id"]
        with self.open(P + "settings/locations", "d") as pg:
            pg.wait_for("!!document.querySelector('.adm-crud[data-coll=locations] tr.dt-row')")
            pg.js("""(function (tr) { var c = tr.querySelector('td[data-col=temporary] input'); c.checked = true; c.dispatchEvent(new Event('change', {bubbles: true})); })(
              document.querySelector('.adm-crud[data-coll=locations] tr.dt-row[data-id=%s]') || document.querySelectorAll('.adm-crud[data-coll=locations] tr.dt-row')[0])""" % json.dumps(loc))
            self.wait_server(lambda: any(l.get("temporary") for l in api(self.base, "GET", "/api/v2/projects/campus-demo")["doc"]["locations"]), "temporary saved")
            self.assertEqual(pg.js("document.querySelector('.adm-crud[data-coll=locations] td[data-col=due] input').type"), "date")
        temp = next(l for l in api(self.base, "GET", "/api/v2/projects/campus-demo")["doc"]["locations"] if l.get("temporary"))
        rev = api(self.base, "GET", "/api/v2/projects/campus-demo")["revision"]
        api(self.base, "POST", "/api/v2/projects/campus-demo/changes", {"base_revision": rev, "summary": "due", "ops": [
            {"op": "merge", "coll": "locations", "id": temp["id"], "value": {"due": "2020-01-01"}}]})
        with self.open(P + "inventory", "d") as pg:
            pg.wait_for("!!document.getElementById('inv-scope') && !!document.querySelector('#inv-summary .inv-tile')")
            pg.js("(function (s) { s.value = '*'; s.dispatchEvent(new Event('change', {bubbles: true})); })(document.getElementById('inv-scope'))")
            sel = "#inv-summary .inv-loc[data-location=%s]" % json.dumps(temp["id"])
            got = pg.wait_for("(function (b) { return b ? b.className + '|' + b.textContent : ''; })(document.querySelector(%s))" % json.dumps(sel))
            self.assertIn("inv-loc-temp", got)
            self.assertIn("inv-loc-overdue", got)
            self.assertIn("overdue 2020-01-01", got)

    def test_duplicate_project_from_settings(self):
        with self.open(P + "settings/project", "d") as pg:
            pg.wait_for("!!document.querySelector('[data-card=duplicate] [data-act=duplicate-project]')")
            pg.click("[data-card=duplicate] [data-act=duplicate-project]")
            pg.wait_for("!!document.querySelector('.app-dialog input')")
            self.assertEqual(pg.js("document.querySelector('.app-dialog input').value"), "campus-demo-copy")
            pg.click(".app-dialog button.primary")
            pg.wait_for("location.hash.indexOf('#/campus-demo-copy') === 0", 20)
            names = [p["name"] for p in api(self.base, "GET", "/api/v2/projects")["projects"]]
            self.assertIn("campus-demo-copy", names)
            self.assertEqual(pg.js("(window.__fathomErrors || []).length"), 0)
        api(self.base, "DELETE", "/api/v2/projects/campus-demo-copy?confirm=campus-demo-copy&purge=1")

    def test_clock_section_in_the_inspector(self):
        with self.open(P + "patch?sel=device:foh-cl5", "d") as pg:
            pg.wait_for("!!document.querySelector('#app-inspector details[data-section=clock]')")
            pg.js("document.querySelector('#app-inspector details[data-section=clock]').open = true")
            sel = pg.wait_for("(function (d) { var s = d.querySelector('select'); return s ? 1 : 0; })(document.querySelector('#app-inspector details[data-section=clock]'))")
            self.assertEqual(sel, 1)
            pg.js("""(function (d) { var s = d.querySelector('select'); s.value = 'leader'; s.dispatchEvent(new Event('change', {bubbles: true})); })(
              document.querySelector('#app-inspector details[data-section=clock]'))""")
            self.wait_server(lambda: next(d for d in api(self.base, "GET", "/api/v2/projects/campus-demo")["doc"]["devices"] if d["id"] == "foh-cl5").get("clock", {}).get("role") == "leader",
                             "clock role saved")
            pg.shot("knox-clock-d")

    def test_right_angle_wires_toggle(self):
        with self.open(P + "patch", "d") as pg:
            pg.wait_for("document.querySelectorAll('.pv-viewport path[data-cable]').length > 5")
            self.assertTrue(pg.js("Array.prototype.some.call(document.querySelectorAll('.pv-viewport path[data-cable]'), function (p) { return / C /.test(' ' + p.getAttribute('d') + ' ') || /C/.test(p.getAttribute('d')); })"))
            pg.js("document.getElementById('pv-angles').click()")
            pg.wait_for("document.getElementById('pv-angles').getAttribute('aria-pressed') === 'true'")
            pg.wait_for("!Array.prototype.some.call(document.querySelectorAll('.pv-viewport path[data-cable]'), function (p) { return /C/.test(p.getAttribute('d') || ''); })")
            self.assertEqual(pg.js("localStorage.getItem('fathom.ui.patch.wires')"), "angles")
            pg.shot("knox-pv-angles-d")
            pg.js("document.getElementById('pv-angles').click()")
            pg.wait_for("localStorage.getItem('fathom.ui.patch.wires') === 'curves'")
