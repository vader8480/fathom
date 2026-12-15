"""FP annotations: headless-Chrome tests of plan annotations and pasting a plan (SPEC FR-PLAN-18, §6.7).

Covers the ``#fp-annotate`` bar (Text, Note, Image, Box, Circle, Triangle, Half circle, Polygon, Draw)
with mouse at d and touch at m, rotating triangles and half circles, closing polygons (first corner,
Enter, Finish), the plan grid under Layers (``#fp-grid``, 1 ft) on screen and in the export, the
schedule PDF link (``#sch-pdf-all``),
selecting, moving (drag and arrow keys), resizing by the handle, the ``#fp-annopanel`` editor (text,
size, colour, line, fill, delete), the Layers "Annotations" toggle (``fathom.ui.plan.annotations``) and
the export ``annotations=0`` link, image annotations uploaded to the real server and kept after a
reload, the SVG export, pasting an image / SVG / text (new plan or image on the plan), and read-only.
Skips without Chrome.
"""
from __future__ import annotations

import base64
import json
import os
import struct
import tempfile
import time
import urllib.request
import zlib

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

HARNESS = "/static/dev/floorplan.html"
APP = "#/campus-demo/main/plan/fp-main-floor"
READY = "document.querySelector('.fp-root') && document.querySelector('.fp-viewport') && document.querySelector('#fp-select').value"
HARNESS_PLAN = "window.__w4.store.doc.floorplans.filter(function(f){return f.id==='fp-main-floor'})[0]"
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300" viewBox="0 0 400 300">'
       '<rect width="400" height="300" fill="#fff"/><rect x="20" y="20" width="360" height="260" fill="none" stroke="#000"/></svg>')


def q(s):
    return json.dumps(s)


def png_bytes(w=40, h=20, rgb=(200, 40, 40)):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def visible(pg, sel):
    return pg.js("(function(){var e=document.querySelector(%s);if(!e)return false;var r=e.getBoundingClientRect();"
                 "return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=='hidden';})()" % q(sel))


def mouse_click(pg, x, y, count=1):
    pg.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    for i in range(count):
        pg.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": i + 1})
        pg.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 0, "clickCount": i + 1})


def mouse_drag(pg, x0, y0, x1, y1, steps=8):
    pg.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x0, "y": y0})
    pg.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x0, "y": y0, "button": "left", "buttons": 1, "clickCount": 1})
    for i in range(1, steps + 1):
        pg.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x0 + (x1 - x0) * i / steps,
                                                "y": y0 + (y1 - y0) * i / steps, "button": "left", "buttons": 1})
    pg.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x1, "y": y1, "button": "left", "buttons": 0, "clickCount": 1})


def touch_tap(pg, x, y):
    pg.command("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    pg.command("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def touch_drag(pg, x0, y0, x1, y1, steps=8):
    pg.command("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y0}]})
    for i in range(1, steps + 1):
        pg.command("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + (x1 - x0) * i / steps,
                                                                                    "y": y0 + (y1 - y0) * i / steps}]})
    pg.command("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def click_tool(pg, sel):
    """Click a toolbar tool, opening the ⋯ menu first when the tools have collapsed into it."""
    if not visible(pg, sel) and visible(pg, ".fp-menu-more"):
        pg.click(".fp-menu-more")
        pg.wait_for("!document.querySelector('#fp-menu').hidden")
    pg.click(sel)


def at(pg, fx, fy, sel=".fp-viewport"):
    r = pg.rect(sel)
    return r["left"] + r["width"] * fx, r["top"] + r["height"] * fy


def center(pg, sel):
    r = pg.rect(sel)
    assert r is not None, "no element %s" % sel
    return r["left"] + r["width"] / 2, r["top"] + r["height"] / 2


def hit_point(pg, sel):
    """A point inside `sel` that is not covered by a marker or label (markers sit above annotations)."""
    pt = pg.js("(function(el){var r=el.getBoundingClientRect();for(var j=1;j<8;j++)for(var i=1;i<8;i++){"
               "var x=r.left+r.width*i/8,y=r.top+r.height*j/8,h=document.elementFromPoint(x,y);"
               "if(h&&(h===el||el.contains(h)))return [x,y];}return null})(document.querySelector(%s))" % q(sel))
    assert pt, "%s is covered" % sel
    return pt[0], pt[1]


def annos(pg, plan=HARNESS_PLAN):
    return pg.js("(%s.annotations || [])" % plan)


def by_type(pg, t, plan=HARNESS_PLAN):
    return [a for a in annos(pg, plan) if a["type"] == t]


def set_field(pg, sel, value, events=("input", "change")):
    pg.js("(function(e){e.value=%s;%s return 1})(document.querySelector(%s))"
          % (q(value), "".join("e.dispatchEvent(new Event('%s',{bubbles:true}));" % ev for ev in events), q(sel)))


def paste(pg, files=None, text=None, svg_type=None, target="document.querySelector('.fp-viewport')"):
    """Dispatch a real ClipboardEvent ('paste') carrying a DataTransfer with files and/or text."""
    parts = ["var dt=new DataTransfer();"]
    for name, mime, b64 in files or []:
        parts.append("(function(){var s=atob(%s),a=new Uint8Array(s.length);for(var i=0;i<s.length;i++)a[i]=s.charCodeAt(i);"
                     "dt.items.add(new File([a],%s,{type:%s}));})();" % (q(b64), q(name), q(mime)))
    if text is not None:
        parts.append("dt.setData('text/plain',%s);" % q(text))
    if svg_type is not None:
        parts.append("dt.setData('image/svg+xml',%s);" % q(svg_type))
    parts.append("var t=%s;t.focus();t.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}));return 1;" % target)
    pg.js("(function(){%s})()" % "".join(parts))


class AnnotationHarnessUi(UiCase):
    """Drawing and editing annotations in dev/floorplan.html (ctx.commit only, no server)."""

    def test_desktop_draw_edit_move_resize_delete(self) -> None:
        with self.open(HARNESS, "d") as pg:
            pg.wait_for(READY)
            self.assertEqual(pg.smoke["errors"], [])
            self.assertLessEqual(pg.rect(".fp-toolbar")["height"], 56, "toolbar stays one row")
            self.assertLessEqual(pg.page_hscroll(), 0)
            click_tool(pg, "#fp-annotate")
            pg.wait_for("!document.querySelector('#fp-anbar').hidden")
            self.assertEqual(pg.js("document.querySelector('#fp-annotate').getAttribute('aria-pressed')"), "true")
            self.assertEqual(pg.js("Array.prototype.map.call(document.querySelectorAll('#fp-anbar .fp-antool'), function(b){return b.getAttribute('data-tool')})"),
                             ["an-text", "an-note", "an-image", "an-box", "an-circle", "an-triangle", "an-halfcircle", "an-polygon", "an-draw"])

            # Text: tap places it, the panel opens with the text selected for typing
            pg.click("#fp-anbar [data-tool=an-text]")
            x, y = at(pg, 0.3, 0.3)
            mouse_click(pg, x, y)
            pg.wait_for("!document.querySelector('#fp-annopanel').hidden")
            self.assertEqual(pg.js("document.activeElement && document.activeElement.id"), "fp-anno-text", "text field focused")
            set_field(pg, "#fp-anno-text", "FOH riser")
            pg.wait_for("(%s.annotations||[]).some(function(a){return a.type==='text'&&a.text==='FOH riser'})" % HARNESS_PLAN)
            self.assertEqual(pg.js("document.querySelector('.fp-an-text').textContent"), "FOH riser")
            self.assertEqual(pg.js("document.querySelector('#fp-anbar [data-tool=an-text]').getAttribute('aria-pressed')"), "false", "Text is one-shot")
            set_field(pg, "#fp-anno-size", "l", ("change",))
            pg.wait_for("%s.annotations[0].size === 'l'" % HARNESS_PLAN)
            text = by_type(pg, "text")[0]
            self.assertRegex(text["id"], r"^an-[0-9a-f]{8}$")

            # Note
            pg.click("#fp-anbar [data-tool=an-note]")
            mouse_click(pg, *at(pg, 0.6, 0.25))
            pg.wait_for("document.querySelectorAll('.fp-an-note').length === 1")
            set_field(pg, "#fp-anno-text", "Check the\nsnake")
            pg.wait_for("(%s.annotations||[]).some(function(a){return a.type==='note'&&a.text==='Check the\\nsnake'})" % HARNESS_PLAN)
            note = by_type(pg, "note")[0]
            self.assertEqual(note["color"], "#f7d154", "notes default to yellow")
            self.assertGreater(note["h"], 0)

            # Box by dragging, circle by a tap (default size)
            pg.click("#fp-anbar [data-tool=an-box]")
            x0, y0 = at(pg, 0.2, 0.55)
            x1, y1 = at(pg, 0.4, 0.75)
            mouse_drag(pg, x0, y0, x1, y1)
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=box]').length === 1")
            box = by_type(pg, "box")[0]
            self.assertGreater(box["w"], 0.1)
            self.assertGreater(box["h"], 0.1)
            self.assertEqual(box["color"], "#e5484d")
            self.assertEqual(pg.js("document.querySelector('#fp-anbar [data-tool=an-box]').getAttribute('aria-pressed')"), "false")
            pg.click("#fp-anbar [data-tool=an-circle]")
            mouse_click(pg, *at(pg, 0.75, 0.6))
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=circle]').length === 1")

            # Draw stays on for a second stroke; Esc ends it
            pg.click("#fp-anbar [data-tool=an-draw]")
            mouse_drag(pg, *(at(pg, 0.5, 0.5) + at(pg, 0.6, 0.6)), steps=12)
            mouse_drag(pg, *(at(pg, 0.5, 0.65) + at(pg, 0.65, 0.7)), steps=12)
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=draw]').length === 2")
            self.assertEqual(pg.js("document.querySelector('#fp-anbar [data-tool=an-draw]').getAttribute('aria-pressed')"), "true", "Draw is sticky")
            draw = by_type(pg, "draw")[0]
            self.assertGreaterEqual(len(draw["points"]), 2)
            pg.press("Escape")
            pg.wait_for("document.querySelector('#fp-anbar [data-tool=an-draw]').getAttribute('aria-pressed') === 'false'")
            self.assertEqual(len(annos(pg)), 6)
            pg.shot("plan-annotations-d")

            # select the box, restyle it in the panel
            box_id = box["id"]
            bx = pg.rect(".fp-an-shape[data-anno=%s]" % q(box_id))
            mouse_click(pg, bx["left"] + 2, bx["top"] + bx["height"] / 2)
            pg.wait_for("!document.querySelector('#fp-annopanel').hidden && !!document.querySelector('#fp-anno-stroke')")
            self.assertTrue(pg.js("!!document.querySelector('.fp-anbox') && !!document.querySelector('.fp-anhandle')"), "selection frame and handle")
            pg.click("#fp-annopanel .fp-swatch[data-color='#3e8ef7']")
            pg.wait_for("%s.annotations.filter(function(a){return a.id===%s})[0].color === '#3e8ef7'" % (HARNESS_PLAN, q(box_id)))
            set_field(pg, "#fp-anno-stroke", "thick", ("change",))
            pg.click("#fp-anno-fill")
            pg.wait_for("(function(a){return a.stroke==='thick'&&a.fill===true})(%s.annotations.filter(function(a){return a.id===%s})[0])" % (HARNESS_PLAN, q(box_id)))
            self.assertEqual(pg.js("document.querySelector('#fp-annopanel .fp-swatch[aria-checked=true]').getAttribute('data-color')"), "#3e8ef7")

            # move by dragging, resize by the handle
            before = [a for a in annos(pg) if a["id"] == box_id][0]
            bx = pg.rect(".fp-an-shape[data-anno=%s]" % q(box_id))
            cx, cy = bx["left"] + bx["width"] / 2, bx["top"] + bx["height"] / 2
            mouse_drag(pg, cx, cy, cx + 60, cy - 30)
            pg.wait_for("%s.annotations.filter(function(a){return a.id===%s})[0].x > %f" % (HARNESS_PLAN, q(box_id), before["x"] + 0.01))
            moved = [a for a in annos(pg) if a["id"] == box_id][0]
            self.assertLess(moved["y"], before["y"])
            self.assertAlmostEqual(moved["w"], before["w"], places=4)
            hx, hy = center(pg, ".fp-anhandle")
            mouse_drag(pg, hx, hy, hx + 50, hy + 40)
            pg.wait_for("%s.annotations.filter(function(a){return a.id===%s})[0].w > %f" % (HARNESS_PLAN, q(box_id), moved["w"] + 0.01))

            # keyboard: arrows nudge, Delete removes
            pg.js("document.querySelector('[data-anno=%s]').focus()" % box_id)
            x_before = [a for a in annos(pg) if a["id"] == box_id][0]["x"]
            pg.press("ArrowRight")
            pg.wait_for("Math.abs(%s.annotations.filter(function(a){return a.id===%s})[0].x - %f - 0.005) < 1e-6" % (HARNESS_PLAN, q(box_id), x_before))
            pg.press("Delete")
            pg.wait_for("!%s.annotations.some(function(a){return a.id===%s})" % (HARNESS_PLAN, q(box_id)))
            self.assertTrue(pg.js("document.querySelector('#fp-annopanel').hidden"))

            # clearing a text removes it; the panel's Delete removes the note
            mouse_click(pg, *hit_point(pg, ".fp-an-text"))
            pg.wait_for("!!document.querySelector('#fp-anno-text')")
            set_field(pg, "#fp-anno-text", "  ")
            pg.wait_for("!(%s.annotations||[]).some(function(a){return a.type==='text'})" % HARNESS_PLAN)
            mouse_click(pg, *hit_point(pg, ".fp-an-note"))
            pg.wait_for("!!document.querySelector('#fp-anno-delete')")
            pg.click("#fp-anno-delete")
            pg.wait_for("!(%s.annotations||[]).some(function(a){return a.type==='note'})" % HARNESS_PLAN)

            # Layers: hide annotations (remembered per browser), shapes stay in the data
            click_tool(pg, "#fp-layers")
            pg.wait_for("!!document.querySelector('#fp-layer-annos')")
            self.assertIn("Annotations (3)", pg.js("document.querySelector('label[for=fp-layer-annos]').textContent"))
            pg.click("#fp-layer-annos")
            pg.wait_for("document.querySelector('.fp-annos').hidden")
            self.assertEqual(pg.js("localStorage.getItem('fathom.ui.plan.annotations')"), "0")
            self.assertEqual(len(annos(pg)), 3)
            pg.reload()
            pg.wait_for(READY)
            self.assertTrue(pg.js("document.querySelector('.fp-annos').hidden"), "the preference survives a reload")
            pg.js("localStorage.removeItem('fathom.ui.plan.annotations')")
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_triangle_half_circle_rotate_and_polygon(self) -> None:
        with self.open(HARNESS, "d") as pg:
            pg.wait_for(READY)
            click_tool(pg, "#fp-annotate")
            pg.wait_for("!document.querySelector('#fp-anbar').hidden")
            # triangle by dragging; rotate a quarter turn from the panel
            pg.click("#fp-anbar [data-tool=an-triangle]")
            mouse_drag(pg, *(at(pg, 0.2, 0.2) + at(pg, 0.35, 0.4)))
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=triangle]').length === 1")
            tri = by_type(pg, "triangle")[0]
            self.assertNotIn("rotation", tri)
            d0 = pg.js("document.querySelector('.fp-an-shape[data-type=triangle] path.fp-an-ink').getAttribute('d')")
            self.assertRegex(d0, r"^M [\d.]+ [\d.]+ L [\d.]+ [\d.]+ L [\d.]+ [\d.]+ Z$")
            pg.wait_for("!document.querySelector('#fp-annopanel').hidden && !!document.querySelector('#fp-anno-rotate')")
            self.assertTrue(pg.js("!!document.querySelector('#fp-anno-fill') && !!document.querySelector('#fp-anno-stroke')"))
            pg.click("#fp-anno-rotate")
            pg.wait_for("%s.annotations.filter(function(a){return a.type==='triangle'})[0].rotation === 90" % HARNESS_PLAN)
            self.assertNotEqual(pg.js("document.querySelector('.fp-an-shape[data-type=triangle] path.fp-an-ink').getAttribute('d')"), d0)
            self.assertEqual(pg.js("document.activeElement && document.activeElement.id"), "fp-anno-rotate", "focus stays on Rotate")
            for want in (180, 270):
                pg.click("#fp-anno-rotate")
                pg.wait_for("%s.annotations.filter(function(a){return a.type==='triangle'})[0].rotation === %d" % (HARNESS_PLAN, want))
            pg.click("#fp-anno-rotate")
            pg.wait_for("!('rotation' in %s.annotations.filter(function(a){return a.type==='triangle'})[0])" % HARNESS_PLAN)
            pg.click("#fp-annopanel [data-act=anno-close]")

            # half circle by a tap (default size), drawn as an arc
            pg.click("#fp-anbar [data-tool=an-halfcircle]")
            mouse_click(pg, *at(pg, 0.7, 0.25))
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=halfcircle]').length === 1")
            self.assertIn(" A ", pg.js("document.querySelector('.fp-an-shape[data-type=halfcircle] path.fp-an-ink').getAttribute('d')"))
            pg.click("#fp-annopanel [data-act=anno-close]")

            # polygon: three corners, then a click on the first corner closes it
            pg.click("#fp-anbar [data-tool=an-polygon]")
            corners = [at(pg, 0.3, 0.55), at(pg, 0.5, 0.55), at(pg, 0.42, 0.75)]
            for i, (x, y) in enumerate(corners):
                mouse_click(pg, x, y)
                pg.wait_for("document.querySelectorAll('.fp-overlay .fp-pathdraft-pt').length === %d" % (i + 1))
            self.assertIn("Polygon", pg.js("document.querySelector('.fp-readout').textContent"))
            self.assertTrue(visible(pg, "#fp-anno-finish"), "Finish shows from the third corner")
            mouse_click(pg, *corners[0])
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=polygon]').length === 1")
            poly = by_type(pg, "polygon")[0]
            self.assertEqual(len(poly["points"]), 3)
            self.assertEqual(pg.js("document.querySelector('#fp-anbar [data-tool=an-polygon]').getAttribute('aria-pressed')"), "false")
            self.assertFalse(visible(pg, "#fp-anno-finish"))
            self.assertTrue(pg.js("!!document.querySelector('#fp-anno-fill') && !document.querySelector('#fp-anno-rotate')"), "polygons fill but do not rotate")
            pg.click("#fp-annopanel [data-act=anno-close]")

            # a second polygon closed with Enter; Esc mid-way draws nothing
            pg.click("#fp-anbar [data-tool=an-polygon]")
            for x, y in (at(pg, 0.6, 0.55), at(pg, 0.8, 0.55), at(pg, 0.8, 0.75), at(pg, 0.6, 0.75)):
                mouse_click(pg, x, y)
            pg.wait_for("document.querySelectorAll('.fp-overlay .fp-pathdraft-pt').length === 4")
            pg.press("Enter")
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=polygon]').length === 2")
            self.assertEqual(sorted(len(a["points"]) for a in by_type(pg, "polygon")), [3, 4])
            pg.click("#fp-annopanel [data-act=anno-close]")
            pg.click("#fp-anbar [data-tool=an-polygon]")
            mouse_click(pg, *at(pg, 0.1, 0.8))
            mouse_click(pg, *at(pg, 0.2, 0.8))
            pg.press("Escape")
            pg.wait_for("document.querySelectorAll('.fp-overlay .fp-pathdraft-pt').length === 0")
            self.assertEqual(len(by_type(pg, "polygon")), 2)

            # moving a polygon shifts its corners
            before = by_type(pg, "polygon")[0]["points"]
            pid = by_type(pg, "polygon")[0]["id"]
            cx, cy = hit_point(pg, ".fp-an-shape[data-anno=%s]" % q(pid))
            mouse_drag(pg, cx, cy, cx + 40, cy + 20)
            pg.wait_for("%s.annotations.filter(function(a){return a.id===%s})[0].points[0][0] > %f" % (HARNESS_PLAN, q(pid), before[0][0] + 0.005))
            self.assertEqual(pg.js("window.__fathomErrors"), [])
            pg.shot("plan-shapes-d")

    def test_phone_polygon_with_finish(self) -> None:
        with self.open(HARNESS, "m") as pg:
            pg.wait_for(READY)
            click_tool(pg, "#fp-annotate")
            pg.wait_for("!document.querySelector('#fp-anbar').hidden")
            self.assertEqual(pg.offscreen("#fp-anbar"), 0)
            self.assertLessEqual(pg.rect("#fp-anbar")["height"], 70, "one scrolling row on phones")
            pg.js("document.querySelector('#fp-anbar [data-tool=an-polygon]').scrollIntoView({inline:'center'})")
            pg.click("#fp-anbar [data-tool=an-polygon]")
            for x, y in (at(pg, 0.3, 0.3), at(pg, 0.6, 0.3), at(pg, 0.45, 0.5)):
                touch_tap(pg, x, y)
            pg.wait_for("!document.querySelector('#fp-anno-finish').hidden")
            pg.js("document.querySelector('#fp-anno-finish').scrollIntoView({inline:'center'})")
            r = pg.rect("#fp-anno-finish")
            self.assertGreaterEqual(min(r["width"], r["height"]), 44, "Finish is a 44px target")
            pg.click("#fp-anno-finish")
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=polygon]').length === 1")
            self.assertEqual(len(by_type(pg, "polygon")[0]["points"]), 3)
            self.assertLessEqual(pg.page_hscroll(), 0)
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_phone_touch_tools_and_targets(self) -> None:
        with self.open(HARNESS, "m") as pg:
            pg.wait_for(READY)
            click_tool(pg, "#fp-annotate")
            pg.wait_for("!document.querySelector('#fp-anbar').hidden")
            bar = pg.rect("#fp-anbar")
            vp = pg.rect(".fp-viewport")
            self.assertGreater(bar["top"], vp["top"] + vp["height"] / 2, "the annotation bar sits at the bottom on phones")
            for sel in pg.js("Array.prototype.map.call(document.querySelectorAll('#fp-anbar .fp-antool, #fp-anbar [data-act]'), function(b){return '[data-tool=' + b.getAttribute('data-tool') + ']'})")[:6]:
                r = pg.rect("#fp-anbar " + sel)
                self.assertGreaterEqual(min(r["width"], r["height"]), 44, "%s is a 44px target" % sel)
            self.assertEqual(pg.offscreen("#fp-anbar"), 0)
            # tap a note, type, then a drawn stroke with one finger
            pg.click("#fp-anbar [data-tool=an-note]")
            touch_tap(pg, *at(pg, 0.4, 0.3))
            pg.wait_for("document.querySelectorAll('.fp-an-note').length === 1 && !document.querySelector('#fp-annopanel').hidden")
            panel = pg.rect("#fp-annopanel")
            self.assertAlmostEqual(panel["left"], vp["left"], delta=1, msg="the editor is a bottom sheet on phones")
            for sel in ("#fp-anno-delete", "#fp-annopanel .fp-swatch"):
                r = pg.rect(sel)
                self.assertGreaterEqual(min(r["width"], r["height"]), 44, "%s is a 44px target" % sel)
            set_field(pg, "#fp-anno-text", "Patch here")
            pg.wait_for("(%s.annotations||[]).some(function(a){return a.text==='Patch here'})" % HARNESS_PLAN)
            pg.click("#fp-annopanel [data-act=anno-close]")
            pg.wait_for("document.querySelector('#fp-annopanel').hidden")
            pg.click("#fp-anbar [data-tool=an-draw]")
            touch_drag(pg, *(at(pg, 0.3, 0.45) + at(pg, 0.6, 0.5)), steps=10)
            pg.wait_for("document.querySelectorAll('.fp-an-shape[data-type=draw]').length === 1")
            # a one-finger drag on an annotation moves it (no tool)
            pg.click("#fp-anbar [data-act=close-anbar]")
            pg.wait_for("document.querySelector('#fp-anbar').hidden")
            note = by_type(pg, "note")[0]
            cx, cy = hit_point(pg, ".fp-an-note")
            touch_drag(pg, cx, cy, cx + 40, cy + 30)
            pg.wait_for("%s.annotations.filter(function(a){return a.type==='note'})[0].x > %f" % (HARNESS_PLAN, note["x"] + 0.01))
            self.assertLessEqual(pg.page_hscroll(), 0)
            self.assertEqual(pg.js("window.__fathomErrors"), [])
            pg.shot("plan-annotations-m")

    def test_paste_in_harness_and_read_only(self) -> None:
        with self.open(HARNESS, "d") as pg:
            pg.wait_for(READY)
            n_plans = pg.js("window.__w4.store.doc.floorplans.length")
            # an image onto an open plan asks: new plan, or image on this plan
            png = base64.b64encode(png_bytes()).decode("ascii")
            paste(pg, files=[("image.png", "image/png", png)])
            pg.wait_for("!document.querySelector('.fp-pastepop').hidden")
            pg.click("#fp-paste-place")
            pg.wait_for("(%s.annotations||[]).some(function(a){return a.type==='image'})" % HARNESS_PLAN)
            img = by_type(pg, "image")[0]
            self.assertAlmostEqual(img["w"] / img["h"] * (2080 / 1546.67), 2.0, delta=0.05, msg="keeps the image's aspect ratio")
            pg.wait_for("!!document.querySelector('img.fp-an-img') && document.querySelector('img.fp-an-img').complete")
            # SVG markup as text: a new plan
            paste(pg, text=SVG)
            pg.wait_for("!document.querySelector('.fp-pastepop').hidden")
            pg.click("#fp-paste-plan")
            pg.wait_for("window.__w4.store.doc.floorplans.length === %d" % (n_plans + 1))
            self.assertEqual(pg.js("document.querySelector('#fp-select').selectedOptions[0].textContent").strip()[:11], "Pasted plan")
            # plain text with the plan focused: a text annotation
            paste(pg, text="Rigging point A")
            pg.wait_for("document.querySelectorAll('.fp-an-text').length === 1")
            self.assertEqual(pg.js("document.querySelector('.fp-an-text').textContent"), "Rigging point A")
            # pasting into a text field is left alone
            n = pg.js("document.querySelectorAll('.fp-anno').length")
            click_tool(pg, "#fp-annotate")
            pg.click("#fp-anbar [data-tool=an-note]")
            mouse_click(pg, *at(pg, 0.5, 0.5))
            pg.wait_for("!!document.querySelector('#fp-anno-text')")
            paste(pg, text="ignored", target="document.querySelector('#fp-anno-text')")
            self.assertEqual(pg.js("document.querySelectorAll('.fp-an-text').length"), 1)
            self.assertEqual(pg.js("document.querySelectorAll('.fp-anno').length"), n + 1)
            self.assertEqual(pg.js("window.__fathomErrors"), [])
        with self.open(HARNESS + "?readonly=1", "d") as pg:
            pg.wait_for(READY)
            pg.js("window.__w4.store.applyRemote([{op:'merge',coll:'floorplans',id:'fp-main-floor',value:{annotations:["
                  "{id:'an-00000001',type:'note',x:.1,y:.1,w:.1,h:.1,text:'Read me',size:'m',color:'#f7d154'}]}}],'remote')")
            pg.wait_for("document.querySelectorAll('.fp-an-note').length === 1")
            self.assertFalse(visible(pg, "#fp-annotate"), "no Annotate for read-only")
            self.assertIsNone(pg.js("document.querySelector('.fp-an-note').getAttribute('tabindex')"))
            mouse_click(pg, *hit_point(pg, ".fp-an-note"))
            self.assertTrue(pg.js("document.querySelector('#fp-annopanel').hidden"), "no editor for read-only")
            self.assertFalse(pg.js("!!document.querySelector('.fp-anhandle')"))
            paste(pg, text="nope")
            self.assertEqual(pg.js("document.querySelectorAll('.fp-anno').length"), 1, "paste does nothing read-only")
            self.assertTrue(pg.js("document.querySelector('.fp-pastepop').hidden"))
            click_tool(pg, "#fp-layers")
            pg.wait_for("!!document.querySelector('#fp-layer-annos')")
            self.assertFalse(pg.js("document.querySelector('#fp-layer-annos').disabled"), "viewers can hide annotations")


class AnnotationServerUi(UiCase):
    """The real server: image upload, persistence, export, pasting a new plan."""

    def setUp(self) -> None:
        fd, self.png_path = tempfile.mkstemp(suffix=".png")
        with os.fdopen(fd, "wb") as f:
            f.write(png_bytes(60, 30, (30, 120, 220)))

    def tearDown(self) -> None:
        os.unlink(self.png_path)

    def saved(self):
        return json.loads(urllib.request.urlopen(self.base + "/api/v2/projects/campus-demo", timeout=10).read().decode())["doc"]

    def wait_saved(self, cond, timeout=20.0):
        end = time.time() + timeout
        while True:
            doc = self.saved()
            if cond(doc):
                return doc
            if time.time() > end:
                self.fail("server never reached the expected state")
            time.sleep(0.25)

    def test_image_upload_persists_and_exports(self) -> None:
        def main_floor(doc):
            return [f for f in doc["floorplans"] if f["id"] == "fp-main-floor"][0]

        with self.open(APP, "d") as pg:
            pg.wait_for(READY)
            pg.js("localStorage.removeItem('fathom.ui.plan.annotations')")
            self.assertEqual(pg.smoke["errors"], [])
            self.assertTrue(pg.js("document.querySelector('.fp-root').classList.contains('fp-tools-inline')"), "tools stay inline at lg")
            self.assertTrue(visible(pg, "#fp-annotate") and visible(pg, "#fp-paste"), "Annotate and Paste plan inline at lg")
            self.assertLessEqual(pg.rect(".fp-toolbar")["height"], 56)
            pg.click("#fp-annotate")
            pg.wait_for("!document.querySelector('#fp-anbar').hidden")
            doc = pg.command("DOM.getDocument", {})
            node = pg.command("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": "#fp-anno-file"})
            pg.command("DOM.setFileInputFiles", {"nodeId": node["nodeId"], "files": [self.png_path]})
            pg.wait_for("!!document.querySelector('img.fp-an-img') && document.querySelector('img.fp-an-img').naturalWidth === 60", timeout=20)
            self.assertIn("/files/", pg.js("document.querySelector('img.fp-an-img').getAttribute('src')"))
            self.assertFalse(pg.js("document.querySelector('#fp-annopanel').hidden"), "the new image is selected")
            # a text too, then the autosave and a reload
            pg.click("#fp-anbar [data-tool=an-text]")
            mouse_click(pg, *at(pg, 0.25, 0.3))
            pg.wait_for("!!document.querySelector('#fp-anno-text')")
            set_field(pg, "#fp-anno-text", "Amp rack")
            pg.wait_for("!!document.querySelector('.fp-an-text') && document.querySelector('.fp-an-text').textContent === 'Amp rack'")
            saved = self.wait_saved(lambda d: len(main_floor(d).get("annotations") or []) == 2)
            img = [a for a in main_floor(saved)["annotations"] if a["type"] == "image"][0]
            att = [a for a in saved["attachments"] if a["id"] == img["attachment"]][0]
            self.assertEqual(att["kind"], "photo")
            pg.reload()
            pg.wait_for(READY)
            pg.wait_for("document.querySelectorAll('.fp-anno').length === 2")
            # SVG export carries the annotations; hiding them adds annotations=0 to the links
            svg = pg.js("fetch('/api/v2/projects/campus-demo/floorplans/fp-main-floor.svg').then(function(r){return r.text()})")
            self.assertIn('class="annotations"', svg)
            self.assertIn("Amp rack", svg)
            self.assertIn("data:image/png;base64,", svg)
            pg.click("#fp-export")
            pg.wait_for("!!document.querySelector('.fp-export-item[data-fmt=svg]')")
            self.assertNotIn("annotations=0", pg.js("document.querySelector('.fp-export-item[data-fmt=svg]').getAttribute('href')"))
            self.assertIn("Includes the annotations", pg.js("document.querySelector('#fp-export-annos').textContent"))
            pg.click("#fp-export")
            pg.click("#fp-layers")
            pg.wait_for("!!document.querySelector('#fp-layer-annos')")
            pg.click("#fp-layer-annos")
            pg.wait_for("document.querySelector('.fp-annos').hidden")
            pg.click("#fp-export")
            pg.wait_for("!!document.querySelector('.fp-export-item[data-fmt=svg]')")
            href = pg.js("document.querySelector('.fp-export-item[data-fmt=svg]').getAttribute('href')")
            self.assertIn("annotations=0", href)
            bare = pg.js("fetch(%s).then(function(r){return r.text()})" % q(href))
            self.assertNotIn("Amp rack", bare)
            pg.js("localStorage.removeItem('fathom.ui.plan.annotations')")
            self.assertEqual(pg.js("window.__fathomErrors"), [])
            # the attachment is in use while the image annotation exists
            status = pg.js("fetch('/api/v2/projects/campus-demo/files/%s',{method:'DELETE',headers:{'X-Fathom':'1'}}).then(function(r){return r.status})" % img["attachment"])
            self.assertEqual(status, 409)

    def test_grid_one_foot_persists_and_exports(self) -> None:
        def plan(doc, fid):
            return [f for f in doc["floorplans"] if f["id"] == fid][0]

        with self.open("#/campus-demo/chapel/plan/fp-chapel", "d") as pg:
            pg.wait_for(READY)
            self.assertFalse(pg.js("!!document.querySelector('.fp-grid rect')"), "no grid until one is chosen")
            pg.click("#fp-layers")
            pg.wait_for("!!document.querySelector('#fp-grid')")
            self.assertFalse(pg.js("document.querySelector('#fp-grid').disabled"), "calibrated: the grid can be set")
            opts = pg.js("Array.prototype.map.call(document.querySelectorAll('#fp-grid option'), function(o){return o.textContent})")
            self.assertEqual(opts, ["Off", "1 ft", "2 ft", "5 ft", "10 ft", "0.5 m", "1 m", "2 m", "5 m"])
            set_field(pg, "#fp-grid", "1 ft", ("change",))
            pg.wait_for("document.querySelector('.fp-grid').getAttribute('data-grid') === '1 ft'")
            saved = self.wait_saved(lambda d: plan(d, "fp-chapel").get("grid") == {"size": 1, "unit": "ft"})
            cal = plan(saved, "fp-chapel")["calibration"]
            # 18 m across 94 % of 1000 px -> one foot in plan px
            step = 0.3048 * (0.94 * 1000) / 18
            self.assertAlmostEqual(float(pg.js("document.querySelector('.fp-grid pattern').getAttribute('width')")), step, places=2)
            self.assertEqual(cal["unit"], "m")
            self.assertEqual(pg.js("document.activeElement && document.activeElement.id"), "fp-grid", "focus stays on the grid control")
            pg.wait_for("getComputedStyle(document.querySelector('.fp-grid')).display !== 'none'")
            pg.shot("plan-grid-1ft-d")
            # zoomed far out, cells under 4 px are hidden on screen (not in the data)
            for _ in range(12):
                pg.click("#fp-zoom-out")
            pg.wait_for("getComputedStyle(document.querySelector('.fp-grid')).display === 'none'")
            pg.click("#fp-fit")
            pg.wait_for("getComputedStyle(document.querySelector('.fp-grid')).display !== 'none'")
            # the export draws it and says so
            pg.click("#fp-export")
            pg.wait_for("!!document.querySelector('#fp-export-grid')")
            self.assertIn("1 ft grid", pg.js("document.querySelector('#fp-export-grid').textContent"))
            svg = pg.js("fetch('/api/v2/projects/campus-demo/floorplans/fp-chapel.svg').then(function(r){return r.text()})")
            self.assertIn('data-grid="1 ft"', svg)
            self.assertIn("Grid: 1 ft", svg)
            pg.click("#fp-export")
            pg.reload()
            pg.wait_for(READY)
            pg.wait_for("document.querySelector('.fp-grid').getAttribute('data-grid') === '1 ft'")
            pg.click("#fp-layers")
            pg.wait_for("!!document.querySelector('#fp-grid')")
            set_field(pg, "#fp-grid", "", ("change",))
            self.wait_saved(lambda d: not plan(d, "fp-chapel").get("grid"))
            self.assertEqual(pg.js("document.querySelector('.fp-grid').getAttribute('data-grid')"), "")
            self.assertEqual(pg.js("window.__fathomErrors"), [])
        with self.open("#/campus-demo/main/plan/fp-main-stage", "d") as pg:
            pg.wait_for(READY)
            pg.click("#fp-layers")
            pg.wait_for("!!document.querySelector('#fp-grid')")
            self.assertTrue(pg.js("document.querySelector('#fp-grid').disabled"), "uncalibrated: no grid")
            self.assertIn("Calibrate", pg.js("document.querySelector('#fp-grid-hint').textContent"))

    def test_cable_schedule_pdf_link(self) -> None:
        with self.open("#/campus-demo/main/schedules/cables", "d") as pg:
            pg.wait_for("!!document.querySelector('#sch-pdf-all') && !!document.querySelector('#sch-pdf-all').getAttribute('href')")
            href = pg.js("document.querySelector('#sch-pdf-all').getAttribute('href')")
            self.assertIn("/schedules/cables", href)
            self.assertIn("format=pdf", href)
            self.assertTrue(visible(pg, "#sch-pdf-all"))
            res = pg.js("fetch(%s).then(function(r){return r.arrayBuffer().then(function(b){"
                        "return [r.status, r.headers.get('content-type'), String.fromCharCode.apply(null, new Uint8Array(b.slice(0, 5)))]})})" % q(href))
            if res[0] == 400:
                self.assertEqual(pg.js("document.querySelector('#sch-pdf-all').getAttribute('aria-disabled')"), "true", "no Chrome: the link is disabled")
            else:
                self.assertEqual(res, [200, "application/pdf", "%PDF-"])
                self.assertIsNone(pg.js("document.querySelector('#sch-pdf-all').getAttribute('aria-disabled')"))
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_schedule_pdf_without_chrome_and_on_a_phone(self) -> None:
        with self.open("#/campus-demo/main/schedules/bom", "m") as pg:
            rule = pg.intercept("/api/v2/projects/*/schedules/*format=pdf*", 400,
                                {"error": "chrome_missing", "code": "chrome_missing", "message": "no Chrome"}, method="HEAD")
            pg.reload()
            pg.wait_for("!!document.querySelector('#sch-pdf-all') && document.querySelector('#sch-pdf-all').getAttribute('aria-disabled') === 'true'")
            self.assertGreaterEqual(rule["hits"], 1)
            self.assertIn("/schedules/bom", pg.js("document.querySelector('#sch-pdf-all').getAttribute('href') || ''"))
            self.assertRegex(pg.js("document.querySelector('#sch-pdf-all').title"), "(?i)chrome")
            self.assertTrue(visible(pg, "#sch-print"), "Print stays available as the fallback")
            self.assertTrue(visible(pg, "#sch-csv-all"))
            self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_paste_new_plan_to_server(self) -> None:
        with self.open(APP, "d") as pg:
            pg.wait_for(READY)
            before = len(self.saved()["floorplans"])
            png = base64.b64encode(png_bytes(80, 50)).decode("ascii")
            paste(pg, files=[("image.png", "image/png", png)])
            pg.wait_for("!document.querySelector('.fp-pastepop').hidden")
            pg.click("#fp-paste-plan")
            doc = self.wait_saved(lambda d: len(d["floorplans"]) == before + 1)
            fp = [f for f in doc["floorplans"] if f["name"] == "Pasted plan"][0]
            pg.wait_for("document.querySelector('#fp-select').value === %s" % q(fp["id"]), timeout=20)
            pg.wait_for("location.hash.indexOf('/plan/' + %s) >= 0" % q(fp["id"]))
            pg.wait_for("document.querySelector('.fp-img').naturalWidth > 0")
            self.assertEqual(pg.js("window.__fathomErrors"), [])
