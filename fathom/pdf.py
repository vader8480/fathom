"""A small PDF writer for labels and reports, standard library only (SPEC §4.19).

Pages are sized in millimetres with the origin at the top-left corner (``y`` grows downwards, as in
SVG); the writer flips it into PDF space. It draws filled rectangles (QR and Code 128 modules) and
text in the base-14 Helvetica / Helvetica-Bold fonts with WinAnsi encoding, so no font is embedded
and characters outside Windows-1252 print as ``?``. Content streams are zlib-compressed.

    doc = Pdf(title="Labels")
    page = doc.page(66.675, 25.4)
    page.rect(2, 2, 10, 10)
    page.text(14, 8, "AV-00012", 9, bold=True)
    data = doc.bytes()
"""

from __future__ import annotations

import zlib
from typing import List, Optional, Tuple

PT_PER_MM = 72.0 / 25.4

# Helvetica advance widths (1/1000 em) for ASCII 32..126, from the Adobe AFM; bold is approximated.
_HELV = (278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
         556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
         1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
         667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
         333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
         556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584)
_BOLD_FACTOR = 1.06


def text_width(text: str, size_pt: float, bold: bool = False) -> float:
    """Width of ``text`` in points at ``size_pt`` (non-ASCII counts as an average letter)."""
    total = 0
    for ch in text:
        o = ord(ch)
        total += _HELV[o - 32] if 32 <= o <= 126 else 556
    return total * size_pt / 1000.0 * (_BOLD_FACTOR if bold else 1.0)


def fit_text(text: str, width_mm: float, size_pt: float, bold: bool = False, min_pt: float = 4.0) -> Tuple[str, float]:
    """``(text, size)`` that fits ``width_mm``: shrink down to ``min_pt``, then cut with an ellipsis."""
    width = width_mm * PT_PER_MM
    size = size_pt
    while size > min_pt and text_width(text, size, bold) > width:
        size = max(min_pt, size - 0.25)
    if text_width(text, size, bold) <= width:
        return text, size
    cut = text
    while cut and text_width(cut + "\u2026", size, bold) > width:
        cut = cut[:-1]
    return (cut.rstrip() + "\u2026") if cut else "", size


def _num(v: float) -> str:
    s = ("%.3f" % v).rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _pdf_string(text: str) -> bytes:
    raw = text.encode("cp1252", "replace")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"").replace(b"\n", b" ") + b")"


class Page:
    def __init__(self, width_mm: float, height_mm: float):
        self.width_mm = width_mm
        self.height_mm = height_mm
        self._ops: List[bytes] = []
        self._gray: Optional[float] = None

    def _y(self, y_mm: float) -> float:
        return (self.height_mm - y_mm) * PT_PER_MM

    def _fill(self, gray: float) -> None:
        if gray != self._gray:
            self._ops.append(("%s g" % _num(gray)).encode())
            self._gray = gray

    def rect(self, x: float, y: float, w: float, h: float, gray: float = 0.0) -> None:
        """A filled rectangle; ``(x, y)`` is its top-left corner in mm."""
        self._fill(gray)
        self._ops.append(("%s %s %s %s re f" % (_num(x * PT_PER_MM), _num(self._y(y + h)), _num(w * PT_PER_MM), _num(h * PT_PER_MM))).encode())

    def frame(self, x: float, y: float, w: float, h: float, line_mm: float = 0.2, gray: float = 0.6) -> None:
        """A stroked rectangle outline (layout guides)."""
        self._ops.append(("%s G %s w %s %s %s %s re S" % (_num(gray), _num(line_mm * PT_PER_MM), _num(x * PT_PER_MM), _num(self._y(y + h)),
                                                          _num(w * PT_PER_MM), _num(h * PT_PER_MM))).encode())

    def text(self, x: float, y: float, text: str, size_pt: float, bold: bool = False, gray: float = 0.0, anchor: str = "start") -> None:
        """Text with its baseline at ``y`` mm; ``anchor`` start | middle | end."""
        if not text:
            return
        self._fill(gray)
        dx = 0.0
        if anchor in ("middle", "end"):
            w = text_width(text, size_pt, bold)
            dx = -w / 2 if anchor == "middle" else -w
        self._ops.append(b"BT /" + (b"F2 " if bold else b"F1 ") + _num(size_pt).encode() + b" Tf " +
                         ("%s %s Td " % (_num(x * PT_PER_MM + dx), _num(self._y(y)))).encode() + _pdf_string(text) + b" Tj ET")

    def content(self) -> bytes:
        return b"\n".join(self._ops)


class Pdf:
    def __init__(self, title: str = "", author: str = "Fathom"):
        self.title = title
        self.author = author
        self.pages: List[Page] = []

    def page(self, width_mm: float, height_mm: float) -> Page:
        p = Page(width_mm, height_mm)
        self.pages.append(p)
        return p

    def bytes(self) -> bytes:
        if not self.pages:
            self.page(210, 297)
        objs: List[bytes] = []

        def add(body: bytes) -> int:
            objs.append(body)
            return len(objs)

        catalog = add(b"")
        pages_id = add(b"")
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        kids = []
        for p in self.pages:
            data = zlib.compress(p.content(), 9)
            stream = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
            box = "0 0 %s %s" % (_num(p.width_mm * PT_PER_MM), _num(p.height_mm * PT_PER_MM))
            kids.append(add(("<< /Type /Page /Parent %d 0 R /MediaBox [%s] /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>"
                             % (pages_id, box, f1, f2, stream)).encode()))
        objs[catalog - 1] = ("<< /Type /Catalog /Pages %d 0 R /ViewerPreferences << /PrintScaling /None >> >>" % pages_id).encode()
        objs[pages_id - 1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), len(kids))).encode()
        info = add(b"<< /Producer (Fathom) /Title " + _pdf_string(self.title) + b" /Author " + _pdf_string(self.author) + b" >>")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for n, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, info, xref)
        return bytes(out)
