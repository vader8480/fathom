"""Racks on the patch canvas and group frames for the SVG export (SPEC FR-PV-19, FR-PV-20, §6.9.10).

Mirrors ``static/js/patch-frames-core.js`` (``rackLayout`` / ``decorateScene``): a collapsed rack
(``racks[].patch.collapsed``) is drawn as one rack card listing its U slots in place of its member
cards, and wires to a member end on the member's slot; a wire with both ends in one collapsed rack
is left out. An expanded rack with members on the canvas, and a map group marked ``frame: true``
(``rooms[].flow.groups``, members by ``devices[].flow.group``), are drawn as frames round their cards.
"""

from __future__ import annotations

import math

from typing import Any, Dict, List, Optional, Sequence

from . import racks as R
from .render_svg import esc

Doc = Dict[str, Any]

RACK_PREFIX = "rack:"
#: Must equal ``COMPRESS_OVER_U``, ``GUTTER`` and ``FRAME`` in ``patch-frames-core.js``.
COMPRESS_OVER_U = 16
GUTTER = 42
FRAME = {"rackPad": 12, "groupPad": 20, "labelH": 26}

PANEL, TEXT, MUTED, ACCENT = "#111828", "#e6eaf4", "#8e97ab", "#8ea2ff"


def js_round(v: float) -> int:
    """``Math.round``: halves go up (Python's ``round`` goes to even and drifts the layout off the canvas)."""
    return int(math.floor(v + 0.5))


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def rack_collapsed(rack: Any) -> bool:
    return isinstance(rack, dict) and isinstance(rack.get("patch"), dict) and bool(rack["patch"].get("collapsed"))


def _bounds(boxes: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    if not boxes:
        return {"x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0}
    x0, y0 = min(c["x"] for c in boxes), min(c["y"] for c in boxes)
    x1, y1 = max(c["x"] + c["w"] for c in boxes), max(c["y"] + c["h"] for c in boxes)
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


def _entries(doc: Doc, rack: Dict[str, Any]) -> List[Dict[str, Any]]:
    by_id = {d["id"]: d for d in doc.get("devices") or [] if isinstance(d, dict) and d.get("id")}
    items = R.rack_items(doc, rack["id"])
    item_by = {it["item"]: it for it in items}
    shelves_used = set()
    out: List[Dict[str, Any]] = []
    for p in R.rack_devices(doc, rack["id"]):
        u, h = p["u"] or 0, p["height"]
        if p["shelf"]:
            it = item_by.get(p["shelf"])
            if it is None:
                continue
            u, h = it["u"] or 0, it["height"]
            shelves_used.add(it["item"])
        d = by_id.get(p["device"]) or {}
        out.append({"kind": "device", "id": p["device"], "label": str(d.get("name") or p["device"]), "u": u, "height": h,
                    "side": p["side"], "face": p["face"]})
    for it in items:
        if it["item"] in shelves_used:
            continue
        out.append({"kind": "item", "id": it["id"], "label": it["label"] or it["type"].capitalize(), "u": it["u"] or 0,
                    "height": it["height"], "side": "full", "face": it["face"]})
    return out


def rack_layout(doc: Doc, rack: Dict[str, Any], g: Dict[str, Any]) -> Dict[str, Any]:
    """Port of ``rackLayout``: ``{w, h, rows, blocks, slotRows, units, totals}`` with card-local y values."""
    units = R._units(rack)
    entries = _entries(doc, rack)
    occ = [0] * (units + 2)
    for e in entries:
        for u in range(e["u"], e["u"] + e["height"]):
            if 1 <= u <= units:
                occ[u] += 1
    compress = units > COMPRESS_OVER_U
    rows: List[Dict[str, Any]] = []
    y_of: Dict[int, float] = {}
    y = g["headerH"] + g["pad"]
    u = units
    while u >= 1:
        if occ[u]:
            rows.append({"kind": "slot", "hi": u, "lo": u, "y": y, "label": R.ru_label(rack, u)})
            y_of[u] = y
            y += g["rowH"]
            u -= 1
            continue
        lo = u
        while lo - 1 >= 1 and not occ[lo - 1]:
            lo -= 1
        if compress and u - lo + 1 >= 3:
            rows.append({"kind": "gap", "hi": u, "lo": lo, "y": y, "label": R.ru_label(rack, lo) + "\u2013" + R.ru_label(rack, u)})
            for k in range(lo, u + 1):
                y_of[k] = y
            y += g["rowH"]
        else:
            for k in range(u, lo - 1, -1):
                rows.append({"kind": "slot", "hi": k, "lo": k, "y": y, "label": R.ru_label(rack, k)})
                y_of[k] = y
                y += g["rowH"]
        u = lo - 1
    h = y + g["pad"]
    placed = [e for e in entries if e["u"] + e["height"] - 1 >= 1 and e["u"] <= units]
    placed.sort(key=lambda e: (-(e["u"] + e["height"]), 1 if e["side"] == "right" else 0))

    def overlap(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
        return a["u"] <= b["u"] + b["height"] - 1 and b["u"] <= a["u"] + a["height"] - 1

    for i, e in enumerate(placed):
        taken = {placed[j]["lane"] for j in range(i) if overlap(placed[j], e)}
        lane = 0
        while lane in taken:
            lane += 1
        e["lane"] = lane
    inner_x = GUTTER + 4
    inner_w = g["cardW"] - inner_x - 10
    blocks: List[Dict[str, Any]] = []
    slot_rows: Dict[str, Dict[str, Any]] = {}
    for e in placed:
        lanes = max([e["lane"] + 1] + [o["lane"] + 1 for o in placed if o is not e and overlap(o, e)])
        hi, lo = min(units, e["u"] + e["height"] - 1), max(1, e["u"])
        top, bottom = y_of[hi], y_of[lo] + g["rowH"]
        bw = inner_w / lanes
        rng = R.ru_label(rack, lo) + "\u2013" + R.ru_label(rack, hi) if e["height"] > 1 else R.ru_label(rack, lo)
        blocks.append({"kind": e["kind"], "id": e["id"], "label": e["label"], "face": e["face"], "range": rng,
                       "x": js_round(inner_x + e["lane"] * bw), "y": top + 1, "w": js_round(bw) - 2, "h": bottom - top - 2})
        if e["kind"] == "device":
            slot_rows[e["id"]] = {"side": "both", "y": (top + bottom) / 2 - g["rowH"] / 2, "member": e["id"], "port": None}
    return {"w": g["cardW"], "h": h, "rows": rows, "blocks": blocks, "slotRows": slot_rows, "units": units,
            "totals": R.rack_totals(doc, rack["id"])}


def slot_row(card: Dict[str, Any], device_id: str) -> Optional[Dict[str, Any]]:
    """The row a wire to ``device_id`` lands on when ``card`` is a rack card."""
    return card["layout"]["slotRows"].get(device_id)


def decorate(doc: Doc, room_id: str, cards: List[Dict[str, Any]], g: Dict[str, Any]) -> Dict[str, Any]:
    """Port of ``decorateScene`` for the export. Returns ``{cards, card_of, member_of, frames}``: ``card_of``
    maps every device id (members of collapsed racks included) to the card it is drawn on."""
    by_card = {c["id"]: c for c in cards}
    member_of: Dict[str, str] = {}
    frames: List[Dict[str, Any]] = []
    removed = set()
    new_cards: List[Dict[str, Any]] = []
    for rack in doc.get("racks") or []:
        if not isinstance(rack, dict) or not rack.get("id"):
            continue
        members = [p["device"] for p in R.rack_devices(doc, rack["id"])]
        vis = [m for m in members if m in by_card and not by_card[m]["external"] and not by_card[m]["auto"]]
        here = room_id == "*" or (rack.get("room") or "") == room_id or bool(vis)
        if rack_collapsed(rack):
            if not here:
                continue
            L = rack_layout(doc, rack, g)
            p = rack["patch"] if _num(rack["patch"].get("x")) and _num(rack["patch"].get("y")) else None
            if p:
                x, y = p["x"], p["y"]
            elif vis:
                b = _bounds([by_card[m] for m in vis])
                x, y = b["x"], b["y"]
            else:
                x = y = 0.0
            cid = RACK_PREFIX + rack["id"]
            new_cards.append({"id": cid, "kind": "rack", "rack": rack, "device": None, "x": x, "y": y, "w": L["w"], "h": L["h"],
                              "layout": L, "external": False, "auto": False, "discipline": "other", "status": "installed",
                              "title": str(rack.get("name") or rack["id"]), "placed": bool(p) or bool(vis), "members": vis})
            for m in vis:
                removed.add(m)
                member_of[m] = cid
        elif vis:
            frames.append({"kind": "rack", "id": "frame:" + RACK_PREFIX + rack["id"], "label": str(rack.get("name") or rack["id"]),
                           "units": R._units(rack), "members": vis})
    out = [c for c in cards if c["id"] not in removed]
    unplaced = [c for c in new_cards if not c["placed"]]
    if unplaced:
        b = _bounds(out + [c for c in new_cards if c["placed"]])
        x = b["x"] if out else 40.0
        y0 = b["y"] + b["h"] + 80 if out else 40.0
        for c in unplaced:
            c["x"], c["y"] = js_round(x / g["grid"]) * g["grid"], js_round(y0 / g["grid"]) * g["grid"]
            x += c["w"] + 48
    card_of = {c["id"]: c for c in out}
    for c in new_cards:
        out.append(c)
        card_of[c["id"]] = c
        for m in c["members"]:
            card_of[m] = c
    frames += _group_frames(doc, room_id, out)
    frames.sort(key=lambda f: 0 if f["kind"] == "group" else 1)
    for f in frames:
        pad = FRAME["groupPad"] if f["kind"] == "group" else FRAME["rackPad"]
        b = _bounds([card_of[m] for m in f["members"] if m in card_of])
        f.update({"x": b["x"] - pad, "y": b["y"] - pad - FRAME["labelH"], "w": b["w"] + 2 * pad, "h": b["h"] + 2 * pad + FRAME["labelH"], "lift": 0})
    lift_labels(frames)
    return {"cards": out, "card_of": card_of, "member_of": member_of, "frames": frames}


def lift_labels(frames: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Port of ``liftLabels``: when two frames' label bands collide the larger one grows upwards above the smaller."""
    gap, lh = 4, FRAME["labelH"]
    order = sorted((f for f in frames if f["w"] > 0), key=lambda f: (f["w"] * f["h"], f["id"]))
    for _ in range(3):
        moved = False
        for i, small in enumerate(order):
            for big in order[i + 1:]:
                if not (small["x"] < big["x"] + big["w"] and big["x"] < small["x"] + small["w"]):
                    continue
                if not (small["y"] < big["y"] + lh + gap and big["y"] < small["y"] + lh + gap):
                    continue
                top = small["y"] - lh - gap
                if top >= big["y"]:
                    continue
                big["h"] += big["y"] - top
                big["lift"] = big.get("lift", 0) + big["y"] - top
                big["y"] = top
                moved = True
        if not moved:
            break
    return frames


def _group_frames(doc: Doc, room_id: str, cards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_id = {d["id"]: d for d in doc.get("devices") or [] if isinstance(d, dict) and d.get("id")}

    def in_group(d: Any, rid: str, gid: str) -> bool:
        return isinstance(d, dict) and (d.get("room") or "") == rid and isinstance(d.get("flow"), dict) and d["flow"].get("group") == gid

    out: List[Dict[str, Any]] = []
    for r in doc.get("rooms") or []:
        if not isinstance(r, dict) or not (room_id == "*" or r.get("id") == room_id):
            continue
        flow = r.get("flow") if isinstance(r.get("flow"), dict) else {}
        for gr in flow.get("groups") or []:
            if not isinstance(gr, dict) or not gr.get("id") or not gr.get("frame"):
                continue
            members = []
            for c in cards:
                if c.get("kind") == "rack":
                    if any(in_group(by_id.get(m), r["id"], gr["id"]) for m in c["members"]):
                        members.append(c["id"])
                elif not c["external"] and not c["auto"] and in_group(c["device"], r["id"], gr["id"]):
                    members.append(c["id"])
            if members:
                out.append({"kind": "group", "id": f"frame:group:{r['id']}:{gr['id']}", "label": str(gr.get("label") or gr["id"]),
                            "members": members})
    return out


def _fit(text: str, width: float, px: float) -> str:
    n = max(1, int(width / (px * 0.56)))
    return text if len(text) <= n else text[: max(1, n - 1)] + "\u2026"


def frame_svg(f: Dict[str, Any]) -> str:
    rack = f["kind"] == "rack"
    stroke = 'stroke="rgba(255,255,255,0.16)"' if rack else 'stroke="rgba(142,162,255,0.45)" stroke-dasharray="6 4"'
    fill = "rgba(255,255,255,0.025)" if rack else "rgba(142,162,255,0.045)"
    kicker = f"RACK \u00b7 {f['units']}U" if rack else "GROUP"
    kw = len(kicker) * 6.2 + 8
    label = _fit(f["label"], max(40.0, f["w"] - kw - 40), 11.5)
    lw = min(f["w"] - 20, kw + len(label) * 6.6 + 20)
    return (f'<g class="frame frame-{f["kind"]}" data-frame="{esc(f["id"])}">'
            f'<rect x="{f["x"]:.1f}" y="{f["y"]:.1f}" width="{f["w"]:.1f}" height="{f["h"]:.1f}" rx="{12 if rack else 16}" fill="{fill}" {stroke} stroke-width="1.5"/>'
            f'<rect x="{f["x"] + 10:.1f}" y="{f["y"] + 4:.1f}" width="{lw:.1f}" height="20" rx="6" fill="rgba(17,24,40,0.9)" stroke="rgba(255,255,255,0.09)"/>'
            f'<text x="{f["x"] + 18:.1f}" y="{f["y"] + 18:.1f}" font-size="11.5" fill="{TEXT}">'
            f'<tspan font-size="9.5" font-weight="700" letter-spacing=".07em" fill="{MUTED if rack else ACCENT}">{esc(kicker)}</tspan> {esc(label)}</text></g>')


def rack_card_svg(card: Dict[str, Any], wired: Sequence[str], internal: int, g: Dict[str, Any]) -> str:
    L, t = card["layout"], card["layout"]["totals"]
    stats = f"{t['units']}U \u00b7 {t['used_u']}U used \u00b7 {t['free_u']}U free" + (f" \u00b7 {internal} inside" if internal else "")
    o = [f'<g class="card rack" data-rack="{esc(card["rack"]["id"])}" data-device="{esc(card["id"])}" transform="translate({card["x"]:.1f} {card["y"]:.1f})">',
         f'<rect width="{g["cardW"]}" height="{card["h"]:.1f}" rx="12" fill="{PANEL}" stroke="rgba(255,255,255,0.2)"/>',
         '<rect x="12" y="8" width="42" height="15" rx="5" fill="rgba(199,206,222,0.08)" stroke="rgba(199,206,222,0.4)"/>'
         '<text x="33" y="19" font-size="9.5" font-weight="700" letter-spacing=".07em" text-anchor="middle" fill="#c7cede">RACK</text>',
         f'<text x="12" y="41" font-size="13.5" font-weight="650" fill="{TEXT}">{esc(_fit(card["title"], g["cardW"] - 24, 13.5))}</text>',
         f'<text x="12" y="54" font-size="11.5" fill="{MUTED}">{esc(_fit(stats, g["cardW"] - 24, 11.5))}</text>',
         f'<rect x="8" y="{g["headerH"]}" width="{g["cardW"] - 16}" height="{card["h"] - g["headerH"] - g["pad"] / 2:.1f}" rx="9" '
         'fill="rgba(255,255,255,0.018)" stroke="rgba(255,255,255,0.06)"/>']
    for r in L["rows"]:
        ty = r["y"] + g["rowH"] / 2 + 3.5
        o.append(f'<line x1="10" x2="{g["cardW"] - 10}" y1="{r["y"] + g["rowH"]:.1f}" y2="{r["y"] + g["rowH"]:.1f}" stroke="rgba(255,255,255,0.06)" stroke-dasharray="3 3"/>'
                 f'<text x="{GUTTER - 4}" y="{ty:.1f}" font-size="10.5" text-anchor="end" fill="{MUTED}">{esc(r["label"])}</text>')
        if r["kind"] == "gap":
            o.append(f'<text x="{GUTTER + 8}" y="{ty:.1f}" font-size="10.5" font-style="italic" fill="{MUTED}">{r["hi"] - r["lo"] + 1}U free</text>')
    for b in L["blocks"]:
        dev = b["kind"] == "device"
        fill, stroke = ("rgba(142,162,255,0.14)", "rgba(142,162,255,0.4)") if dev else ("rgba(255,255,255,0.04)", "rgba(255,255,255,0.1)")
        ty = b["y"] + min(b["h"], g["rowH"]) / 2 + 3.5 if b["h"] < 2 * g["rowH"] else b["y"] + b["h"] / 2 + 3.5
        o.append(f'<g{" data-member=" + chr(34) + esc(b["id"]) + chr(34) if dev else ""}>'
                 f'<rect x="{b["x"]}" y="{b["y"]:.1f}" width="{b["w"]}" height="{b["h"]:.1f}" rx="5" fill="{fill}" stroke="{stroke}"/>'
                 f'<text x="{b["x"] + 7}" y="{ty:.1f}" font-size="11" fill="{TEXT if dev else MUTED}">{esc(_fit(b["label"], b["w"] - 50, 11))}</text>'
                 f'<text x="{b["x"] + b["w"] - 7}" y="{ty:.1f}" font-size="10" text-anchor="end" fill="{MUTED}">U{esc(b["range"])}</text></g>')
        if dev and b["id"] in wired:
            cy = L["slotRows"][b["id"]]["y"] + g["rowH"] / 2
            for cx in (0, g["cardW"]):
                o.append(f'<circle cx="{cx}" cy="{cy:.1f}" r="{g["dotR"] - 1}" fill="{ACCENT}" stroke="#0b1020" stroke-width="2"/>')
    o.append("</g>")
    return "".join(o)


__all__ = ["rack_layout", "decorate", "lift_labels", "slot_row", "frame_svg", "rack_card_svg", "rack_collapsed"]
