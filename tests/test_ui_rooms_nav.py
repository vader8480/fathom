"""ROOMS-NAV: Locations and Systems as Rooms sub-tabs, and the inspector pickers that point at them.

The Rooms section's sub-tabs are Rooms, Locations, Systems, Racks, Plan; the old ``settings/locations``
and ``settings/systems`` URLs redirect (replace) to the new views keeping room and query. The device
inspector's Room, System and Location rows carry a "Manage" link to where the items are made, System and
Location offer an inline "New …" entry, and an empty list says so. Skips without Chrome.
"""
from __future__ import annotations

import json
import time
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

CAMPUS = "#/campus-demo/main/"
SUNDAY = "#/sunday-demo/main/"
SUBTABS = "Array.prototype.map.call(document.querySelectorAll('#app-subnav a.app-subtab'), function (a) { return a.getAttribute('data-view'); })"
INS = "#app-inspector .ins"


def api(base: str, method: str, path: str, body=None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json", "X-Fathom": "1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode() or "{}")


def q(s: str) -> str:
    return json.dumps(s)


class RoomsNavUi(UiCase):
    def doc(self, project: str) -> dict:
        return api(self.base, "GET", "/api/v2/projects/" + project)

    def wait_server(self, fn, what: str, timeout: float = 15.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            got = fn()
            if got:
                return got
            time.sleep(0.2)
        self.fail("timed out waiting for the server: " + what)

    def rows(self, pg, coll: str):
        return pg.js("Array.prototype.map.call(document.querySelectorAll('.adm-crud[data-coll=%s] tr.dt-row'), function (r) { return r.getAttribute('data-id'); })" % coll)

    def pick(self, pg, key: str, value: str) -> None:
        pg.js("""(function (s, v) { s.focus(); s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); })(
          document.querySelector(%s), %s)""" % (q(INS + " [data-pick=%s] select" % key), q(value)))

    # ------------------------------------------------------------------ the section

    def test_rooms_section_subtabs_in_order(self):
        for size in ("d", "t"):
            with self.subTest(size=size), self.open(CAMPUS + "rooms", size) as pg:
                pg.wait_for("!!document.querySelector('#app-subnav a.app-subtab')")
                self.assertEqual(pg.js(SUBTABS), ["rooms", "locations", "systems", "racks", "plan"])
                self.assertEqual(pg.js("document.querySelector('#app-subnav [aria-current=page]').getAttribute('data-view')"), "rooms")

    def test_locations_and_systems_views_list_the_collections(self):
        doc = self.doc("campus-demo")["doc"]
        for view, coll in (("locations", "locations"), ("systems", "systems")):
            with self.subTest(view=view), self.open(CAMPUS + view, "d") as pg:
                pg.wait_for("document.querySelectorAll('.adm-crud[data-coll=%s] tr.dt-row').length > 0" % coll)
                self.assertEqual(pg.js("document.querySelector('#app-subnav [aria-current=page]').getAttribute('data-view')"), view)
                self.assertEqual(sorted(self.rows(pg, coll)), sorted(x["id"] for x in doc[coll]))
                self.assertTrue(pg.js("!!document.querySelector('.adm-coll-lede')"))
                self.assertEqual(pg.js("document.querySelectorAll('#app-main table:not(.dt-table)').length"), 0)
                self.assertEqual(pg.smoke["errors"], [])

    def test_old_settings_urls_redirect(self):
        for tab in ("locations", "systems"):
            with self.subTest(tab=tab), self.open(CAMPUS + "settings/" + tab + "?hl=main-audio", "d") as pg:
                pg.wait_for("location.hash.split('?')[0] === %s" % q(CAMPUS + tab))
                self.assertIn("hl=main-audio", pg.js("location.hash"))
                pg.wait_for("!!document.querySelector('.adm-crud[data-coll=%s] tr.dt-row')" % tab)
                self.assertFalse(pg.js("!!document.querySelector('.adm-settings')"))
                if tab == "systems":
                    pg.wait_for("!!document.querySelector('tr.dt-hl[data-id=main-audio]')")
                pg.js("history.back(); 1")
                time.sleep(0.3)
                self.assertNotIn("/settings/" + tab, pg.js("location.hash"), "the redirect replaced the old entry")

    def test_settings_points_at_the_moved_tabs(self):
        with self.open(CAMPUS + "settings/rooms", "d") as pg:
            pg.wait_for("!!document.querySelector('.adm-panel[data-tab=rooms] .adm-moved')")
            tabs = pg.js("Array.prototype.map.call(document.querySelectorAll('.adm-tab'), function (t) { return t.getAttribute('data-tab'); })")
            self.assertNotIn("systems", tabs)
            self.assertNotIn("locations", tabs)
            self.assertEqual(pg.js("document.querySelector('.adm-moved a[data-moved=systems]').getAttribute('href')"), CAMPUS + "systems")
            pg.click(".adm-moved a[data-moved=locations]")
            pg.wait_for("location.hash === %s" % q(CAMPUS + "locations"))
            pg.wait_for("!!document.querySelector('.adm-crud[data-coll=locations] tr.dt-row')")

    def test_add_system_lands_in_the_current_room(self):
        with self.open("#/campus-demo/chapel/systems", "d") as pg:
            pg.wait_for("!!document.querySelector('.adm-crud[data-coll=systems] .adm-addrow input')")
            pg.js("(function (i) { i.value = 'Chapel lighting'; })(document.querySelector('.adm-crud[data-coll=systems] .adm-addrow input'))")
            pg.click(".adm-crud[data-coll=systems] .adm-addrow button")
            pg.wait_for("!!document.querySelector('.adm-crud[data-coll=systems] tr.dt-row[data-id=chapel-lighting]')")
            got = self.wait_server(lambda: next((s for s in self.doc("campus-demo")["doc"]["systems"] if s["id"] == "chapel-lighting"), None), "system saved")
        self.assertEqual(got["room"], "chapel")

    # ------------------------------------------------------------------ inspector

    def test_inspector_manage_links(self):
        with self.open(CAMPUS + "rooms/main/overview?sel=device:vox-1", "d") as pg:
            pg.wait_for("!!document.querySelector(%s)" % q(INS + " [data-pick=location] .ins-manage"))
            hrefs = pg.js("""(function () { var o = {}; Array.prototype.forEach.call(document.querySelectorAll(%s), function (a) {
              o[a.getAttribute('data-manage')] = a.getAttribute('href'); }); return o; })()""" % q(INS + " .ins-manage"))
            self.assertEqual(hrefs, {"room": CAMPUS + "settings/rooms?hl=main", "system": CAMPUS + "systems?hl=main-audio", "location": CAMPUS + "locations?hl=stage-left"})
            self.assertEqual(pg.js("document.querySelector(%s).getAttribute('aria-label')" % q(INS + " [data-manage=system]")), "Manage systems in Rooms \u203a Systems")
            pg.click(INS + " [data-manage=location]")
            pg.wait_for("location.hash.split('?')[0] === %s" % q(CAMPUS + "locations"))
            pg.wait_for("!!document.querySelector('tr.dt-hl[data-id=stage-left]')")

    def test_inspector_new_location_creates_and_assigns(self):
        with self.open(CAMPUS + "rooms/main/overview?sel=device:vox-2", "d") as pg:
            sel = INS + " [data-pick=location] select"
            pg.wait_for("!!document.querySelector(%s)" % q(sel))
            self.assertEqual(pg.js("document.querySelector(%s).lastElementChild.textContent" % q(sel)), "New location\u2026")
            self.pick(pg, "location", "__new__")
            pg.wait_for("!!document.querySelector('.app-dialog input')")
            self.assertEqual(pg.js("document.querySelector(%s).value" % q(sel)), "stage-left", "the select keeps the current value")
            pg.js("(function (i) { i.value = 'Pulpit riser'; i.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('.app-dialog input'))")
            pg.click(".app-dialog button.primary")
            pg.wait_for("document.querySelector(%s).value === 'pulpit-riser'" % q(sel))
            doc = self.wait_server(lambda: (lambda d: d if any(l["id"] == "pulpit-riser" for l in d["locations"]) else None)(self.doc("campus-demo")["doc"]), "location saved")
        loc = next(l for l in doc["locations"] if l["id"] == "pulpit-riser")
        self.assertEqual((loc["name"], loc["kind"], loc.get("room")), ("Pulpit riser", "other", "main"))
        self.assertEqual(next(d for d in doc["devices"] if d["id"] == "vox-2").get("location"), "pulpit-riser")

    def test_inspector_new_system_creates_in_the_device_room(self):
        with self.open("#/campus-demo/chapel/patch?sel=device:vox-3", "d") as pg:
            sel = INS + " [data-pick=system] select"
            pg.wait_for("!!document.querySelector(%s)" % q(sel))
            self.pick(pg, "system", "__new__")
            pg.wait_for("!!document.querySelector('.app-dialog input')")
            self.assertIn("in Main Auditorium", pg.js("document.querySelector('.app-dialog').textContent"))
            pg.js("(function (i) { i.value = 'Monitors'; i.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('.app-dialog input'))")
            pg.click(".app-dialog button.primary")
            pg.wait_for("document.querySelector(%s).value === 'main-monitors'" % q(sel))
            doc = self.wait_server(lambda: (lambda d: d if any(s["id"] == "main-monitors" for s in d["systems"]) else None)(self.doc("campus-demo")["doc"]), "system saved")
        sysm = next(s for s in doc["systems"] if s["id"] == "main-monitors")
        self.assertEqual((sysm["name"], sysm["room"], sysm["discipline"]), ("Monitors", "main", "audio"))
        self.assertEqual(next(d for d in doc["devices"] if d["id"] == "vox-3").get("system"), "main-monitors")

    def test_inspector_cancelled_new_changes_nothing(self):
        before = self.doc("campus-demo")["revision"]
        with self.open(CAMPUS + "rooms/main/overview?sel=device:vox-4", "d") as pg:
            pg.wait_for("!!document.querySelector(%s)" % q(INS + " [data-pick=system] select"))
            self.pick(pg, "system", "__new__")
            pg.wait_for("!!document.querySelector('.app-dialog input')")
            pg.press("Escape")
            pg.wait_for("!document.querySelector('.app-dialog input')")
            self.assertEqual(pg.js("document.querySelector(%s).value" % q(INS + " [data-pick=system] select")), "main-audio")
            time.sleep(0.5)
        self.assertEqual(self.doc("campus-demo")["revision"], before)

    def test_inspector_empty_lists_say_so(self):
        cur = self.doc("sunday-demo")
        ops = [{"op": "merge", "coll": "devices", "id": d["id"], "value": {"system": None}} for d in cur["doc"]["devices"] if d.get("system")]
        ops += [{"op": "merge", "coll": "devices", "id": d["id"], "value": {"location": None}} for d in cur["doc"]["devices"] if d.get("location")]
        ops += [{"op": "merge", "coll": "racks", "id": r["id"], "value": {"location": None}} for r in cur["doc"].get("racks", []) if r.get("location")]
        ops += [{"op": "del", "coll": "systems", "id": s["id"]} for s in cur["doc"]["systems"]]
        ops += [{"op": "del", "coll": "locations", "id": l["id"]} for l in cur["doc"]["locations"]]
        api(self.base, "POST", "/api/v2/projects/sunday-demo/changes", {"base_revision": cur["revision"], "summary": "empty", "ops": ops})
        with self.open(SUNDAY + "patch?sel=device:sound-board", "d") as pg:
            pg.wait_for("!!document.querySelector(%s)" % q(INS + " [data-hint=location]"))
            for key, noun in (("system", "systems"), ("location", "locations")):
                sel = INS + " [data-pick=%s] select" % key
                self.assertEqual(pg.js("document.querySelector(%s).options[0].textContent" % q(sel)), "No %s yet" % noun)
                self.assertIn("New %s\u2026" % key, pg.js("document.querySelector(%s).textContent" % q(INS + " [data-hint=%s]" % key)))
            self.assertFalse(pg.js("!!document.querySelector(%s)" % q(INS + " [data-hint=room]")))
            pg.shot("rooms-nav-empty-pickers")
        with self.open(SUNDAY + "systems", "d") as pg:
            pg.wait_for("!!document.querySelector('.adm-crud[data-coll=systems] .dt-empty, .adm-crud[data-coll=systems] [data-empty]') || /No systems yet/.test(document.querySelector('.adm-crud[data-coll=systems]').textContent)")
