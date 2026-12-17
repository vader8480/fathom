"""Labels for inventory assets and stock items (SPEC FR-AIM-90, §4.19), standard library only.

Each label carries a QR code of ``<base>/t/<code>`` (the asset tag, else the item id; the SKU for
stock), the code in bold, the name, an optional extra line (e.g. "Property of …") and, where the
label is wide enough, a Code 128 barcode of the code for handheld scanners. Output:

- ``pdf``: one page per label for roll and cartridge printers (Brady M511, Dymo, Brother) at the
  label's exact size, or Letter pages laid out on the sheet grid (Avery 5160), printed at 100 %.
- ``zip``: one SVG per label (exact size in mm) for the Brady apps, plus ``labels.csv``.
- ``csv``: code, name, extra line and URL per label for Brady Workstation / Dymo Connect data import.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote, unquote

from . import code128, labels, qr, shelf, stock
from .pdf import PT_PER_MM, Pdf, fit_text, text_width

MAX_LABELS = 1000
CODE128_MIN_MODULE_MM = 0.19  # 7.5 mil: the narrowest bar common handheld scanners read

_ROLL_ROWS = (
    ("dymo-30334", "Dymo 30334, 2¼″ × 1¼″", 57.15, 31.75, ("30334",)),
    ("brother-dk1201", "Brother DK-1201, 3½″ × 1⅛″ (90 × 29 mm)", 90.3, 29.0, ("DK-1201",)),
)


def _presets() -> Dict[str, Dict[str, Any]]:
    out = {k: dict(v) for k, v in labels.PRESETS.items()}
    for pid, label, w, h, parts in _ROLL_ROWS:
        out[pid] = {"id": pid, "label": label, "width_mm": w, "height_mm": h, "parts": list(parts), "continuous": False,
                    "printer": pid.split("-")[0], "margin_mm": labels.MARGIN_MM, "sheet": None}
    return out


PRESETS = _presets()
DEFAULT_PRESET = labels.DEFAULT_PRESET


def presets() -> List[Dict[str, Any]]:
    return [dict(p, label=("Brady M511, " + p["label"]) if p.get("printer") == "brady-m511" else p["label"],
                 parts=list(p["parts"]), sheet=dict(p["sheet"]) if p["sheet"] else None) for p in PRESETS.values()]


class LabelError(ValueError):
    pass


def check_preset(preset: str) -> Dict[str, Any]:
    p = PRESETS.get(preset or DEFAULT_PRESET)
    if p is None:
        raise LabelError("unknown label preset '%s'" % preset)
    return p


def resolve(code: str) -> Optional[Dict[str, str]]:
    """What a scanned code names: ``{type: "item" | "stock", id}`` for a shelf item id, asset tag or serial
    (live items before archived ones; case-insensitive), or a stock id or SKU; ``None`` when nothing matches.
    A full ``…/t/<code>`` URL is accepted too."""
    raw = str(code or "").strip()
    if "/t/" in raw:
        raw = raw.rsplit("/t/", 1)[1].split("?", 1)[0].split("#", 1)[0]
        raw = unquote(raw)
    raw = raw.strip()
    if not raw or len(raw) > 128:
        return None
    low = raw.lower()
    items = sorted(shelf.snapshot()["items"], key=lambda it: bool(it.get("archived")))
    for key in ("id", "asset_tag", "serial"):
        hit = next((it for it in items if str(it.get(key) or "").lower() == low), None)
        if hit is not None:
            return {"type": "item", "id": hit["id"]}
    for sk in stock.list_items(include_archived=True):
        if sk["id"] == raw or str(sk.get("sku") or "").lower() == low:
            return {"type": "stock", "id": sk["id"]}
    return None


def tag_url(base: str, code: str) -> str:
    return "%s/t/%s" % (base.rstrip("/"), quote(code, safe=""))


def item_label(item: Dict[str, Any], base: str, extra: str = "") -> Dict[str, str]:
    code = str(item.get("asset_tag") or item.get("id") or "")
    return {"code": code, "name": str(item.get("name") or ""), "extra": extra, "url": tag_url(base, code), "id": str(item.get("id") or "")}


def stock_label(item: Dict[str, Any], base: str, extra: str = "") -> Dict[str, str]:
    code = str(item.get("sku") or item.get("id") or "")
    return {"code": code, "name": str(item.get("description") or ""), "extra": extra, "url": tag_url(base, code), "id": str(item.get("id") or "")}


# ------------------------------------------------------------------ drawing


class _Svg:
    def __init__(self, w: float, h: float):
        self.w, self.h = w, h
        self.parts: List[str] = []

    def rect(self, x: float, y: float, w: float, h: float) -> None:
        self.parts.append('<rect x="%.3f" y="%.3f" width="%.3f" height="%.3f"/>' % (x, y, w, h))

    def text(self, x: float, y: float, text: str, size_pt: float, bold: bool = False, anchor: str = "start") -> None:
        if not text:
            return
        esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.parts.append('<text x="%.3f" y="%.3f" font-size="%.3f" font-weight="%s" text-anchor="%s">%s</text>'
                          % (x, y, size_pt / PT_PER_MM, "bold" if bold else "normal", anchor, esc))

    def svg(self, title: str) -> str:
        t = title.replace("&", "&amp;").replace("<", "&lt;")
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="%.3fmm" height="%.3fmm" viewBox="0 0 %.3f %.3f">'
                '<title>%s</title><rect width="100%%" height="100%%" fill="#fff"/>'
                '<g fill="#000" font-family="Helvetica, Arial, sans-serif" shape-rendering="crispEdges">%s</g></svg>'
                % (self.w, self.h, self.w, self.h, t, "".join(self.parts)))


class _Offset:
    """Draws onto ``target`` shifted by (dx, dy) mm (one label slot on a sheet page)."""

    def __init__(self, target: Any, dx: float, dy: float):
        self.t, self.dx, self.dy = target, dx, dy

    def rect(self, x: float, y: float, w: float, h: float) -> None:
        self.t.rect(x + self.dx, y + self.dy, w, h)

    def text(self, x: float, y: float, text: str, size_pt: float, bold: bool = False, anchor: str = "start") -> None:
        self.t.text(x + self.dx, y + self.dy, text, size_pt, bold=bold, anchor=anchor)


def _qr(c: Any, text: str, x: float, y: float, side: float) -> None:
    try:
        m = qr.encode(text, ecl="M")
    except ValueError:
        m = qr.encode(text[:200], ecl="L")
    n = len(m)
    border = 2
    s = side / (n + 2 * border)
    for r, row in enumerate(m):
        col = 0
        while col < n:
            if row[col]:
                start = col
                while col < n and row[col]:
                    col += 1
                c.rect(x + (border + start) * s, y + (border + r) * s, (col - start) * s, s)
            else:
                col += 1


def code128_width_mm(code: str) -> float:
    """The narrowest width that keeps the Code 128 symbol (with quiet zones) printable; 0 if it cannot encode."""
    try:
        return (code128.width(code) + 2 * code128.QUIET) * CODE128_MIN_MODULE_MM
    except ValueError:
        return 0.0


def code128_fits(code: str, width_mm: float) -> bool:
    need = code128_width_mm(code)
    return bool(need) and width_mm >= need - 1e-9


def _barcode(c: Any, code: str, x: float, y: float, w: float, h: float) -> None:
    runs = code128.modules(code)
    total = sum(n for _, n in runs) + 2 * code128.QUIET
    mod = w / total
    cx = x + code128.QUIET * mod
    for bar, n in runs:
        if bar:
            c.rect(cx, y, n * mod, h)
        cx += n * mod


def _wrap(text: str, width_mm: float, size: float, max_lines: int) -> List[str]:
    """Greedy word wrap at ``size``; the last line is cut to fit with an ellipsis."""
    width = width_mm * PT_PER_MM
    words, out, cur = text.split(), [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        while text_width(wd, size) > width and text_width(trial, size) > width:
            # a word longer than a line is broken where the line is full
            cut = len(wd) - 1
            while cut > 1 and text_width((cur + " " + wd[:cut]).strip(), size) > width:
                cut -= 1
            if cur and text_width((cur + " " + wd[:cut]).strip(), size) > width:
                out.append(cur)
                cur, trial = "", wd
                continue
            out.append((cur + " " + wd[:cut]).strip())
            cur, wd = "", wd[cut:]
            trial = wd
        if cur and text_width(trial, size) > width:
            out.append(cur)
            cur = wd
        else:
            cur = trial
    if cur:
        out.append(cur)
    if len(out) > max_lines:
        out = out[:max_lines - 1] + [" ".join(out[max_lines - 1:])]
    return [fit_text(ln, width_mm, size, min_pt=size)[0] for ln in out]


def _text_block(c: Any, lab: Dict[str, str], ax: float, tx: float, tw: float, ty: float, th: float, anchor: str, centre: bool) -> None:
    """Code (bold), name (up to two lines) and the extra line, as large as fits ``tw`` × ``th`` mm."""
    lead = 1.18
    size = min(th * PT_PER_MM * 0.42, 18.0)
    while True:
        code, cs = fit_text(lab["code"], tw, size, bold=True, min_pt=3.5)
        ns = cs * 0.62
        name = _wrap(lab["name"], tw, ns, 2 if ns >= 4.5 else 1) if lab["name"] else []
        es = cs * 0.55
        extra = fit_text(lab.get("extra") or "", tw, es, min_pt=3.5)[0] if lab.get("extra") else ""
        rows = [(code, cs, True)] + [(ln, ns, False) for ln in name] + ([(extra, es, False)] if extra else [])
        total = sum(sz for _, sz, _ in rows) * lead / PT_PER_MM
        if total <= th or size <= 3.6:
            break
        size *= 0.92
    y = ty + (max(0.0, th - total) / 2 if centre else 0.0)
    for text, sz, bold in rows:
        y += sz * lead / PT_PER_MM
        c.text(ax, y - sz * (lead - 1.0) / PT_PER_MM - sz * 0.05 / PT_PER_MM, text, sz, bold=bold, anchor=anchor)


def draw(c: Any, lab: Dict[str, str], w: float, h: float, margin: float, with_code128: bool) -> bool:
    """Draws one label into a ``w`` × ``h`` mm box; returns whether the Code 128 barcode was drawn."""
    iw, ih = w - 2 * margin, h - 2 * margin
    gap = 1.0
    drew_bar = False
    if w >= h * 1.2:
        side = min(ih, iw * 0.5)
        if with_code128 and ih >= 9 and not code128_fits(lab["code"], iw - side - gap):
            need = code128_width_mm(lab["code"])
            if need and iw - need - gap >= ih * 0.7:
                side = min(side, iw - need - gap)
        _qr(c, lab["url"], margin, margin + (ih - side) / 2, side)
        tx, tw, ty, th = margin + side + gap, iw - side - gap, margin, ih
        if with_code128 and th >= 9 and code128_fits(lab["code"], tw):
            bh = max(3.0, th * 0.3)
            _barcode(c, lab["code"], tx, ty + th - bh, tw, bh)
            th -= bh + 0.6
            drew_bar = True
        anchor, ax = "start", tx
    else:
        bar_h = 0.0
        if with_code128 and code128_fits(lab["code"], iw) and ih >= iw * 1.6:
            bar_h = max(3.0, ih * 0.14)
        text_h = min(ih * 0.4, max(4.0, iw * 0.5))
        side = max(0.0, min(iw, ih - text_h - gap - (bar_h + 0.6 if bar_h else 0)))
        _qr(c, lab["url"], margin + (iw - side) / 2, margin, side)
        tx, tw, ty, th = margin, iw, margin + side + gap, ih - side - gap
        if bar_h:
            _barcode(c, lab["code"], tx, margin + ih - bar_h, tw, bar_h)
            th -= bar_h + 0.6
            drew_bar = True
        anchor, ax = "middle", margin + iw / 2
    _text_block(c, lab, ax, tx, tw, ty, th, anchor, centre=anchor == "start")
    return drew_bar


# ------------------------------------------------------------------ outputs


def check_skip(preset: Dict[str, Any], skip: Any) -> int:
    try:
        n = int(skip or 0)
    except (TypeError, ValueError):
        raise LabelError("skip must be a whole number")
    per = (preset.get("sheet") or {}).get("per_page") or 0
    if n < 0 or (per and n >= per) or (not per and n):
        raise LabelError("skip must be 0–%d on this sheet" % (per - 1) if per else "skip only applies to sheet presets")
    return n


def pdf_bytes(labs: Sequence[Dict[str, str]], preset_id: str, with_code128: bool = False, skip: int = 0, title: str = "Labels") -> bytes:
    p = check_preset(preset_id)
    w, h, margin = float(p["width_mm"]), float(p["height_mm"]), float(p.get("margin_mm") or labels.MARGIN_MM)
    doc = Pdf(title=title)
    sheet = p.get("sheet")
    if not sheet:
        for lab in labs:
            draw(doc.page(w, h), lab, w, h, margin, with_code128)
        return doc.bytes()
    slots = labels.sheet_slots(p["id"])
    per = len(slots)
    queue: List[Optional[Dict[str, str]]] = [None] * skip + list(labs)
    for start in range(0, max(1, len(queue)), per):
        page = doc.page(float(sheet["page_width_mm"]), float(sheet["page_height_mm"]))
        for slot, lab in zip(slots, queue[start:start + per]):
            if lab is not None:
                draw(_Offset(page, slot["x"], slot["y"]), lab, w, h, margin, with_code128)
    return doc.bytes()


def label_svg(lab: Dict[str, str], preset_id: str, with_code128: bool = False) -> str:
    p = check_preset(preset_id)
    w, h = float(p["width_mm"]), float(p["height_mm"])
    c = _Svg(w, h)
    draw(c, lab, w, h, float(p.get("margin_mm") or labels.MARGIN_MM), with_code128)
    return c.svg("%s %s" % (lab["code"], lab["name"]))


CSV_COLUMNS = ("code", "name", "extra", "url", "id")


def csv_text(labs: Sequence[Dict[str, str]]) -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\r\n")
    wr.writerow(CSV_COLUMNS)
    for lab in labs:
        wr.writerow([lab.get(k, "") for k in CSV_COLUMNS])
    return buf.getvalue()


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "label"


def zip_bytes(labs: Sequence[Dict[str, str]], preset_id: str, with_code128: bool = False) -> bytes:
    buf = io.BytesIO()
    used = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for lab in labs:
            base = _safe(lab["code"])
            name, n = base, 2
            while name in used:
                name, n = "%s-%d" % (base, n), n + 1
            used.add(name)
            z.writestr(name + ".svg", label_svg(lab, preset_id, with_code128))
        z.writestr("labels.csv", csv_text(labs))
    return buf.getvalue()
