"""Patch view racks, group frames, system tabs and I/O folding (SPEC FR-PV-19..22) in headless Chrome.

On the campus sample (main room, racks ``rk-foh`` 12U and ``rk-amp`` 24U): system tabs filter the canvas
and keep ``?system=`` in the URL and the export link; a rack frame collapses into a rack card with its U
slots and expands back to the cards; real mouse drags drop a card onto a rack slot and move a group frame
with its members; "Expand / Collapse all I/O" fold every card at d, t and m. Saved docs are read back
through the API. With ``FATHOM_UI_SHOTS`` set it saves ``pv-frames-*.png``.

Run alone: ``FATHOM_CHROME=/usr/bin/google-chrome-stable .venv/bin/python -m unittest discover -s tests -p test_ui_pv_frames.py``.
Skips without Chrome.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

CAMPUS = "#/campus-demo/main/patch"
CARDS_JS = "document.querySelectorAll('.pv-card').length > 0"
RACK_CARD = ".pv-card[data-device='rack:%s']"
COUNT = "document.querySelectorAll(%s).length"


def q(s):
    return json.dumps(s)


class _Base(UiCase):
    def doc(self):
        return json.loads(urllib.request.urlopen(self.base + "/api/v2/projects/campus-demo", timeout=10).read().decode())["doc"]

    def wait_doc(self, pred, timeout=8.0):
        end = time.time() + timeout
        last = None
        while time.time() < end:
            last = self.doc()
            if pred(last):
                return last
            time.sleep(0.15)
        self.fail("saved doc never matched (last revision %s)" % (last or {}).get("revision"))

    def rack(self, doc, rid):
        return next(r for r in doc["racks"] if r["id"] == rid)

    def device(self, doc, did):
        return next(d for d in doc["devices"] if d["id"] == did)

    def mouse(self, pg, kind, x, y, buttons=1):
        typ = {"down": "mousePressed", "move": "mouseMoved", "up": "mouseReleased"}[kind]
        p = {"type": typ, "x": x, "y": y, "button": "left", "buttons": 0 if kind == "up" else buttons}
        if kind != "move":
            p["clickCount"] = 1
        pg.command("Input.dispatchMouseEvent", p)

    def drag(self, pg, x0, y0, x1, y1, steps=10):
        pg.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x0, "y": y0})
        self.mouse(pg, "down", x0, y0)
        for i in range(1, steps + 1):
            self.mouse(pg, "move", x0 + (x1 - x0) * i / float(steps), y0 + (y1 - y0) * i / float(steps))
            time.sleep(0.02)
        time.sleep(0.05)
        self.mouse(pg, "up", x1, y1)

    def collapse(self, pg, rid):
        if pg.js("!!document.querySelector(%s)" % q(RACK_CARD % rid)):
            return
        pg.js("document.querySelector('[data-frame=\"frame:rack:%s\"] .pv-frame-btn').click(); 1" % rid)
        pg.wait_for("!!document.querySelector(%s)" % q(RACK_CARD % rid), 5)


class SystemTabs(_Base):
    def test_tabs_filter_url_export_and_edit(self):
        with self.open(CAMPUS, "d") as pg:
            pg.wait_for(CARDS_JS)
            self.assertEqual(pg.js("document.querySelector('.pv-tabs').getAttribute('role')"), "tablist")
            names = pg.js("Array.prototype.map.call(document.querySelectorAll('.pv-tab[data-system]'), function (t) { return t.getAttribute('data-system'); })")
            want = [s["id"] for s in self.doc()["systems"] if s["room"] == "main"]
            self.assertEqual(names, [""] + want, "an All tab, then the room's systems")
            self.assertEqual(pg.js("document.querySelector('.pv-tab[aria-selected=true]').getAttribute('data-system')"), "")
            all_n = pg.js(COUNT % q(".pv-card[data-device]"))
            pg.click(".pv-tab[data-system='main-video']")
            pg.wait_for("location.hash.indexOf('system=main-video') > 0", 5)
            pg.wait_for("document.querySelector('.pv-tab[data-system=main-video]').getAttribute('aria-selected') === 'true'", 5)
            video = {d["id"] for d in self.doc()["devices"] if d.get("system") == "main-video"}
            shown = set(pg.js("Array.prototype.map.call(document.querySelectorAll('.pv-card[data-device]:not(.pv-ext)'), function (c) { return c.getAttribute('data-device'); })"))
            self.assertLess(len(shown), all_n)
            self.assertTrue(shown <= video | {c for c in shown if c.startswith("rack:")}, "only the system's own cards (+ cross-room ends)")
            pg.click(".pv-menu-more")
            href = pg.js("document.getElementById('pv-export-svg').getAttribute('href')")
            self.assertIn("system=main-video", href, "the export follows the tab")
            pg.press("Escape")
            url = href if href.startswith("http") else self.base + "/" + href.lstrip("/")
            svg = urllib.request.urlopen(url, timeout=10).read().decode()
            self.assertIn("System: Main video", svg)
            # keyboard: arrows move focus between tabs (roving tabindex), Enter selects
            pg.js("document.querySelector('.pv-tab[aria-selected=true]').focus(); 1")
            pg.press("ArrowRight")
            self.assertEqual(pg.js("document.activeElement.getAttribute('data-system')"), "main-lighting")
            pg.press("Enter")
            pg.wait_for("location.hash.indexOf('system=main-lighting') > 0", 5)
            pg.wait_for("document.activeElement && document.activeElement.getAttribute('data-system') === 'main-lighting'", 5)
            pg.press("Home")
            pg.press("Enter")
            pg.wait_for("location.hash.indexOf('system=') < 0", 5)
            pg.reload()
            pg.wait_for(CARDS_JS)
            # new system from "+": type a name, Enter -> saved, selected
            pg.click(".pv-tab-add")
            pg.wait_for("document.activeElement && document.activeElement.classList.contains('pv-tab-input')", 5)
            pg.command("Input.insertText", {"text": "Playback"})
            pg.press("Enter")
            doc = self.wait_doc(lambda d: any(s["name"] == "Playback" and s["room"] == "main" for s in d["systems"]))
            sid = next(s["id"] for s in doc["systems"] if s["name"] == "Playback")
            pg.wait_for("location.hash.indexOf('system=%s') > 0" % sid, 5)
            pg.click(".pv-tab[data-system='main-video']")
            pg.wait_for("location.hash.indexOf('system=main-video') > 0", 5)
            # double-click renames
            r = pg.rect(".pv-tab[data-system='%s']" % sid)
            x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
            for n in (1, 2):
                pg.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": n})
                pg.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 0, "clickCount": n})
            pg.wait_for("document.activeElement && document.activeElement.classList.contains('pv-tab-input')", 5)
            pg.js("document.activeElement.select(); 1")
            pg.command("Input.insertText", {"text": "Playback rig"})
            pg.press("Enter")
            self.wait_doc(lambda d: any(s["id"] == sid and s["name"] == "Playback rig" for s in d["systems"]))
            pg.shot("pv-frames-tabs-d")
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_tabs_at_phone_width(self):
        with self.open(CAMPUS, "m") as pg:
            pg.wait_for(CARDS_JS)
            self.assertLessEqual(pg.page_hscroll(), 0, "the tab strip scrolls inside itself")
            r = pg.rect(".pv-tab[data-system='']")
            self.assertGreaterEqual(r["height"], 43.5, "44 px tab targets on touch")
            self.assertEqual(pg.offscreen(".pv-tab[aria-selected=true]"), 0)
            pg.shot("pv-frames-tabs-m")
            self.assertEqual(pg.js("window.__fathomErrors"), [])


class RackCards(_Base):
    def test_collapse_expand_and_slots(self):
        with self.open(CAMPUS, "d") as pg:
            pg.wait_for(CARDS_JS)
            members = sorted(d["id"] for d in self.doc()["devices"] if (d.get("rack") or {}).get("id") == "rk-foh")
            self.assertEqual(pg.js(COUNT % q("[data-frame='frame:rack:rk-foh']")), 1, "expanded rack = frame round its cards")
            for m in members:
                self.assertEqual(pg.js(COUNT % q(".pv-card[data-device='%s']" % m)), 1)
            self.collapse(pg, "rk-foh")
            doc = self.wait_doc(lambda d: (self.rack(d, "rk-foh").get("patch") or {}).get("collapsed") is True)
            self.assertIn("x", self.rack(doc, "rk-foh")["patch"], "the rack card's spot is stored")
            card = RACK_CARD % "rk-foh"
            self.assertEqual(pg.js(COUNT % q(card + " .pv-rk-row")), 12, "one row per U on a 12U rack")
            self.assertEqual(sorted(pg.js("Array.prototype.map.call(document.querySelectorAll(%s), function (b) { return b.getAttribute('data-member'); })" % q(card + " [data-member]"))), members)
            for m in members:
                self.assertEqual(pg.js(COUNT % q(".pv-card[data-device='%s']" % m)), 0, "member cards give way to the rack card")
            self.assertEqual(pg.js(COUNT % q("[data-frame='frame:rack:rk-foh']")), 0)
            self.assertIn("12U", pg.js("document.querySelector(%s).textContent" % q(card + " .pv-model")))
            # tapping a member block selects that device
            pg.click(card + " [data-member='%s']" % members[0])
            pg.wait_for("location.hash.indexOf('sel=device:%s') > 0" % members[0], 5)
            pg.shot("pv-frames-rack-card")
            # expand back from the card button
            pg.click(card + " .pv-rack-toggle", force=True)
            pg.wait_for("!document.querySelector(%s)" % q(card), 5)
            self.wait_doc(lambda d: not (self.rack(d, "rk-foh").get("patch") or {}).get("collapsed"))
            for m in members:
                pg.wait_for("!!document.querySelector(%s)" % q(".pv-card[data-device='%s']" % m), 5)
            self.assertEqual(pg.js(COUNT % q("[data-frame='frame:rack:rk-foh']")), 1)
            # undo / redo cover the toggle
            pg.click("#pv-undo")
            pg.wait_for("!!document.querySelector(%s)" % q(card), 5)
            pg.click("#pv-undo")
            pg.wait_for("!document.querySelector(%s)" % q(card), 5)
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_drop_card_on_rack_slot(self):
        with self.open(CAMPUS, "d") as pg:
            pg.wait_for(CARDS_JS)
            self.collapse(pg, "rk-foh")
            card = RACK_CARD % "rk-foh"
            doc = self.doc()
            racked = {d["id"] for d in doc["devices"] if d.get("rack")}
            # an unracked, ported device of this room whose card is near enough to drag
            cand = pg.js("""(function (racked) {
              var cs = Array.prototype.filter.call(document.querySelectorAll('.pv-card[data-device]:not(.pv-rack):not(.pv-ext)'), function (c) {
                return racked.indexOf(c.getAttribute('data-device')) < 0; });
              var r = document.querySelector(%s).getBoundingClientRect();
              cs.sort(function (a, b) { var ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
                return Math.hypot(ra.x - r.x, ra.y - r.y) - Math.hypot(rb.x - r.x, rb.y - r.y); });
              return cs.length ? cs[0].getAttribute('data-device') : null; })(%s)""" % (q(card), q(sorted(racked))))
            self.assertTrue(cand, "an unracked card to drop")
            # at the fitted zoom both cards are on screen; a U row is a few px tall, enough for a real pointer
            src = pg.rect(".pv-card[data-device='%s'] .pv-title" % cand)
            free = pg.js("""(function (sel) {
              var card = document.querySelector(sel), rows = card.querySelectorAll('.pv-rk-row'), blocks = card.querySelectorAll('.pv-rk-block');
              for (var i = 0; i < rows.length; i++) {
                var r = rows[i].getBoundingClientRect(), y = r.y + r.height / 2, hit = false;
                for (var j = 0; j < blocks.length; j++) { var b = blocks[j].getBoundingClientRect(); if (y >= b.y && y <= b.y + b.height) hit = true; }
                if (!hit && r.y > 0 && r.y + r.height < innerHeight) return {u: +rows[i].getAttribute('data-u'), x: r.x + r.width / 2, y: y};
              }
              return null; })(%s)""" % q(card))
            vp = pg.rect(".pv-viewport")
            self.assertTrue(free, "a free U row on screen")
            self.assertTrue(src and src["y"] > vp["y"], "the card to drop is on screen")
            self.drag(pg, src["x"] + 4, src["y"] + src["height"] / 2, free["x"], free["y"], steps=16)
            doc = self.wait_doc(lambda d: (self.device(d, cand).get("rack") or {}).get("id") == "rk-foh")
            self.assertEqual(self.device(doc, cand)["rack"]["u"] + self.device(doc, cand)["rack"]["height"] - 1, free["u"],
                             "the dropped slot is the device's top U")
            pg.wait_for("!!document.querySelector(%s)" % q(card + " [data-member='%s']" % cand), 5)
            self.assertEqual(pg.js(COUNT % q(".pv-card[data-device='%s']" % cand)), 0, "the card joined the rack card")
            pg.shot("pv-frames-rack-drop")
            # remove from rack via the member block's context menu
            r = pg.rect(card + " [data-member='%s']" % cand)
            x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
            pg.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "right", "buttons": 2, "clickCount": 1})
            pg.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "right", "buttons": 0, "clickCount": 1})
            items = pg.wait_for("(function () { var m = document.querySelector('.pv-menu'); return m && !m.hidden && Array.prototype.map.call(m.querySelectorAll('.pv-mi'), function (b) { return b.textContent; }); })()", 5)
            self.assertIn("Remove from rack", items)
            pg.js("Array.prototype.filter.call(document.querySelectorAll('.pv-menu .pv-mi'), function (b) { return b.textContent === 'Remove from rack'; })[0].click(); 1")
            self.wait_doc(lambda d: not self.device(d, cand).get("rack"))
            pg.wait_for("!!document.querySelector(%s)" % q(".pv-card[data-device='%s']" % cand), 5)
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_collapsed_rack_at_tablet_and_phone(self):
        for size in ("t", "m"):
            with self.subTest(size=size), self.open(CAMPUS, size) as pg:
                pg.wait_for(CARDS_JS)
                card = RACK_CARD % "rk-amp"
                self.collapse(pg, "rk-amp")
                self.assertGreater(pg.js(COUNT % q(card + " .pv-rk-gap")), 0, "a 24U rack folds runs of empty U")
                self.assertLessEqual(pg.page_hscroll(), 0)
                pg.shot("pv-frames-rack-" + size)
                self.assertEqual(pg.js("window.__fathomErrors"), [])


class GroupFrames(_Base):
    def test_group_rename_drag_and_ungroup(self):
        with self.open(CAMPUS, "d") as pg:
            pg.wait_for(CARDS_JS)
            doc = self.doc()
            ids = [d["id"] for d in doc["devices"] if d.get("room") == "main" and not d.get("rack")][:2]
            pg.js("document.querySelector(%s).focus(); 1" % q(".pv-card[data-device='%s']" % ids[0]))
            time.sleep(0.2)
            for n, i in enumerate(ids):
                r = pg.rect(".pv-card[data-device='%s'] .pv-title" % i)
                x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
                mods = 8 if n else 0
                pg.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1, "modifiers": mods})
                pg.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 0, "clickCount": 1, "modifiers": mods})
                time.sleep(0.25)
            pg.click(".pv-menu-arrange")
            pg.wait_for("!document.getElementById('pv-group').hidden", 5)
            pg.click("#pv-group")
            pg.wait_for("document.activeElement && document.activeElement.classList.contains('pv-rename')", 5)
            pg.command("Input.insertText", {"text": "Stage left"})
            pg.press("Enter")
            doc = self.wait_doc(lambda d: any(g.get("label") == "Stage left" and g.get("frame")
                                              for g in (self.room(d).get("flow") or {}).get("groups") or []))
            gid = next(g["id"] for g in self.room(doc)["flow"]["groups"] if g.get("label") == "Stage left")
            for i in ids:
                self.assertEqual(self.device(doc, i)["flow"]["group"], gid)
            fsel = "[data-frame='frame:group:main:%s']" % gid
            pg.wait_for("!!document.querySelector(%s)" % q(fsel), 5)
            self.assertIn("Stage left", pg.js("document.querySelector(%s).textContent" % q(fsel)))
            # drag the frame label: both members move by the same amount
            before = {i: pg.rect(".pv-card[data-device='%s']" % i) for i in ids}
            lab = pg.rect(fsel + " .pv-frame-label")
            x0, y0 = lab["x"] + 6, lab["y"] + lab["height"] / 2
            self.drag(pg, x0, y0, x0 + 60, y0 + 40)
            doc = self.wait_doc(lambda d: all(isinstance(self.device(d, i).get("patch"), dict) for i in ids))
            after = {i: pg.rect(".pv-card[data-device='%s']" % i) for i in ids}
            dx = [after[i]["x"] - before[i]["x"] for i in ids]
            dy = [after[i]["y"] - before[i]["y"] for i in ids]
            self.assertAlmostEqual(dx[0], dx[1], delta=1)
            self.assertAlmostEqual(dy[0], dy[1], delta=1)
            self.assertGreater(dx[0], 20, "the frame drag moved its cards")
            pg.shot("pv-frames-group")
            # View > Frames hides group frames (not rack frames)
            pg.click(".pv-menu-view")
            pg.click("#pv-frames")
            pg.wait_for("!document.querySelector(%s)" % q(fsel), 5)
            pg.click("#pv-frames")
            pg.wait_for("!!document.querySelector(%s)" % q(fsel), 5)
            pg.press("Escape")
            # the label is focusable; Shift+F10 opens its menu, where Ungroup clears the group and its members
            pg.js("document.querySelector(%s).focus(); 1" % q(fsel + " .pv-frame-label"))
            for typ in ("rawKeyDown", "keyUp"):
                pg.command("Input.dispatchKeyEvent", {"type": typ, "key": "F10", "code": "F10", "modifiers": 8,
                                                      "windowsVirtualKeyCode": 121, "nativeVirtualKeyCode": 121})
            items = pg.wait_for("(function () { var m = document.querySelector('.pv-menu'); return m && !m.hidden && Array.prototype.map.call(m.querySelectorAll('.pv-mi'), function (b) { return b.textContent; }); })()", 5)
            self.assertIn("Rename group", items)
            self.assertIn("Ungroup", items)
            pg.js("Array.prototype.filter.call(document.querySelectorAll('.pv-menu .pv-mi'), function (b) { return b.textContent === 'Ungroup'; })[0].click(); 1")
            doc = self.wait_doc(lambda d: not any(g["id"] == gid for g in (self.room(d).get("flow") or {}).get("groups") or []))
            for i in ids:
                self.assertFalse((self.device(doc, i).get("flow") or {}).get("group"))
            pg.wait_for("!document.querySelector(%s)" % q(fsel), 5)
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def room(self, doc):
        return next(r for r in doc["rooms"] if r["id"] == "main")


class IoFolding(_Base):
    def test_expand_collapse_all_io(self):
        for size in ("d", "t", "m"):
            with self.subTest(size=size), self.open(CAMPUS, size) as pg:
                pg.wait_for(CARDS_JS)
                rows = "document.querySelectorAll('.pv-card:not(.pv-rack) .pv-port').length"
                more = "document.querySelectorAll('.pv-card .pv-more').length"
                normal = pg.js(rows)
                self.assertGreater(normal, 0)
                trigger = ".pv-menu-more" if size == "m" else ".pv-menu-view"
                pg.click(trigger)
                pg.click("#pv-io-collapse")
                pg.wait_for("%s === 0" % rows, 5)
                self.assertEqual(pg.js("document.getElementById('pv-io-collapse').getAttribute('aria-pressed')"), "true")
                pg.press("Escape")
                # one card shows its ports again from its own toggle
                cid = pg.js("document.querySelector('.pv-card:not(.pv-rack):not(.pv-ext) .pv-io-toggle').closest('.pv-card').getAttribute('data-device')")
                pg.click(".pv-card[data-device='%s'] .pv-io-toggle" % cid, force=True)
                pg.wait_for("document.querySelectorAll(\".pv-card[data-device='%s'] .pv-port\").length > 0" % cid, 5)
                self.assertEqual(pg.js("document.querySelectorAll('.pv-card:not(.pv-rack) .pv-port').length"),
                                 pg.js("document.querySelectorAll(\".pv-card[data-device='%s'] .pv-port\").length" % cid))
                pg.shot("pv-frames-io-" + size)
                pg.click(trigger)
                pg.click("#pv-io-expand")
                pg.wait_for("%s > %d" % (rows, normal), 5)
                self.assertEqual(pg.js(more), 0, "Expand all I/O lifts the +N more caps")
                pg.press("Escape")
                # keyboard: E folds the focused card
                pg.js("document.querySelector(%s).focus(); 1" % q(".pv-card[data-device='%s']" % cid))
                pg.press("e")
                pg.wait_for("document.querySelectorAll(\".pv-card[data-device='%s'] .pv-port\").length === 0" % cid, 5)
                self.assertLessEqual(pg.page_hscroll(), 0)
                self.assertEqual(pg.js("window.__fathomErrors"), [])


LABELS_OVERLAP_JS = """(function () {
  var r = Array.prototype.map.call(document.querySelectorAll('.pv-frame-label'), function (e) { return e.getBoundingClientRect(); })
    .filter(function (b) { return b.width > 0; });
  var hits = 0;
  for (var i = 0; i < r.length; i++) for (var j = i + 1; j < r.length; j++) {
    if (r[i].left < r[j].right && r[j].left < r[i].right && r[i].top < r[j].bottom && r[j].top < r[i].bottom) hits++;
  }
  return [r.length, hits];
})()"""

# Wire ends that land on the rack card's left / right edge inside its body (slot rows), in screen px.
SLOT_ENDS_JS = """(function (sel) {
  var card = document.querySelector(sel).getBoundingClientRect();
  var n = 0, curves = 0, total = 0;
  Array.prototype.forEach.call(document.querySelectorAll('path[data-cable]'), function (p) {
    total++;
    if (/ C /.test(p.getAttribute('d'))) curves++;
    var m = p.getScreenCTM(), len = p.getTotalLength();
    [0, len].forEach(function (l) {
      var q = p.getPointAtLength(l), x = m.a * q.x + m.c * q.y + m.e, y = m.b * q.x + m.d * q.y + m.f;
      var edge = Math.abs(x - card.left) < 2 || Math.abs(x - card.right) < 2;
      if (edge && y > card.top + 30 && y < card.bottom) n++;
    });
  });
  return [total, curves, n];
})(%s)"""


class AnglesSystemRack(_Base):
    """FR-PV-23 with FR-PV-19..21: a system-filtered collapsed rack inside a framed group, right-angle wires."""

    def change(self, ops):
        rev = self.doc()["revision"]
        body = json.dumps({"base_revision": rev, "summary": "test", "ops": ops}).encode()
        req = urllib.request.Request(self.base + "/api/v2/projects/campus-demo/changes", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-Fathom": "1"})
        urllib.request.urlopen(req, timeout=10).read()

    def test_angles_on_a_filtered_rack_card_ui_and_export(self):
        doc = self.doc()
        main = next(r for r in doc["rooms"] if r["id"] == "main")
        flow = dict(main.get("flow") or {})
        flow["groups"] = list(flow.get("groups") or []) + [{"id": "Z", "label": "Stage rack", "side": "left", "frame": True}]
        members = [d["id"] for d in doc["devices"] if (d.get("rack") or {}).get("id") == "rk-amp"]
        self.change([{"op": "merge", "coll": "rooms", "id": "main", "value": {"flow": flow}}] +
                    [{"op": "merge", "coll": "devices", "id": m, "value": {"flow": {"group": "Z"}}} for m in members])
        card = RACK_CARD % "rk-amp"
        with self.open(CAMPUS, "d") as pg:
            pg.wait_for(CARDS_JS)
            pg.click(".pv-tab[data-system='main-audio']")
            pg.wait_for("location.hash.indexOf('system=main-audio') > 0", 5)
            pg.wait_for("!!document.querySelector(\"[data-frame='frame:group:main:Z']\")", 5)
            n, hits = pg.js(LABELS_OVERLAP_JS)
            self.assertGreaterEqual(n, 2)
            self.assertEqual(hits, 0, "the group label lifts above the rack frame's label")
            self.collapse(pg, "rk-amp")
            self.wait_doc(lambda d: (self.rack(d, "rk-amp").get("patch") or {}).get("collapsed") is True)
            pg.js("document.getElementById('pv-angles').click(); 1")
            pg.wait_for("document.getElementById('pv-angles').getAttribute('aria-pressed') === 'true'", 5)
            pg.wait_for("!Array.prototype.some.call(document.querySelectorAll('path[data-cable]'), function (p) { return / C /.test(p.getAttribute('d')); })", 5)
            total, curves, ends = pg.js(SLOT_ENDS_JS % q(card))
            self.assertGreater(total, 0)
            self.assertEqual(curves, 0, "every wire is drawn with right angles")
            self.assertGreater(ends, 0, "wires to racked gear end on the rack card's slot rows")
            self.assertEqual(pg.js(LABELS_OVERLAP_JS)[1], 0)
            pg.shot("pv-frames-angles-system-d")
            pg.click(".pv-menu-more")
            href = pg.js("document.getElementById('pv-export-svg').getAttribute('href')")
            pg.press("Escape")
            self.assertIn("system=main-audio", href)
            self.assertIn("wires=angles", href, "the export follows the wire style and the tab together")
            url = href if href.startswith("http") else self.base + "/" + href.lstrip("/")
            svg = urllib.request.urlopen(url, timeout=10).read().decode()
            self.assertIn('data-device="rack:rk-amp"', svg)
            self.assertIn("frame:group:main:Z", svg)
            self.assertIn("System: Main audio", svg)
            self.assertNotIn(" C ", " ".join(re.findall(r'<path data-cable="[^"]+" d="([^"]+)"', svg)))
            self.assertEqual(pg.js("window.__fathomErrors"), [])
        with self.open(CAMPUS + "?system=main-audio", "m") as pg:
            pg.wait_for("!!document.querySelector(%s)" % q(card), 8)
            if pg.js("document.getElementById('pv-angles').getAttribute('aria-pressed')") != "true":
                pg.js("document.getElementById('pv-angles').click(); 1")
            pg.wait_for("document.getElementById('pv-angles').getAttribute('aria-pressed') === 'true'", 5)
            total, curves, _ = pg.js(SLOT_ENDS_JS % q(card))
            self.assertGreater(total, 0)
            self.assertEqual(curves, 0)
            self.assertEqual(pg.js(LABELS_OVERLAP_JS)[1], 0)
            self.assertLessEqual(pg.page_hscroll(), 0)
            pg.shot("pv-frames-angles-system-m")
            self.assertEqual(pg.js("window.__fathomErrors"), [])
