"""A small XLSX (SpreadsheetML) writer: stdlib only (SPEC §4.20, FR-AIM-83).

One or more sheets of rows; strings are written inline (no shared-string table), numbers as numbers,
booleans as booleans and ``None`` as an empty cell. The header row is bold, frozen and filtered, and
column widths follow the longest value (capped). Values are data, never formulas.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any, Dict, List, Sequence
from xml.sax.saxutils import escape

MAX_SHEET_NAME = 31
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_BAD_SHEET = re.compile(r"[\[\]:*?/\\]")


def col_name(n: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    out = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _text(v: Any) -> str:
    return escape(_BAD_XML.sub("", str(v)))


def _cell(ref: str, v: Any, style: int) -> str:
    s = ' s="%d"' % style if style else ""
    if v is None or v == "":
        return '<c r="%s"%s/>' % (ref, s) if style else ""
    if isinstance(v, bool):
        return '<c r="%s"%s t="b"><v>%d</v></c>' % (ref, s, 1 if v else 0)
    if isinstance(v, (int, float)) and v == v and v not in (float("inf"), float("-inf")):
        return '<c r="%s"%s><v>%s</v></c>' % (ref, s, repr(v) if isinstance(v, float) else str(v))
    return '<c r="%s"%s t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, s, _text(v))


def _sheet_xml(header: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    ncols = max([len(header)] + [len(r) for r in rows]) if (header or rows) else 1
    widths = [len(str(h)) for h in header] + [0] * (ncols - len(header))
    for r in rows[:2000]:
        for i, v in enumerate(r):
            widths[i] = max(widths[i], len(str(v)) if v is not None else 0)
    cols = "".join('<col min="%d" max="%d" width="%d" customWidth="1"/>' % (i + 1, i + 1, max(8, min(60, w + 2))) for i, w in enumerate(widths))
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
    if header:
        out.append('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>')
    out.append("<cols>%s</cols><sheetData>" % cols)
    n = 0
    if header:
        n = 1
        out.append('<row r="1">%s</row>' % "".join(_cell(col_name(i) + "1", h, 1) for i, h in enumerate(header)))
    for r in rows:
        n += 1
        out.append('<row r="%d">%s</row>' % (n, "".join(_cell("%s%d" % (col_name(i), n), v, 0) for i, v in enumerate(r))))
    out.append("</sheetData>")
    if header and n > 1:
        out.append('<autoFilter ref="A1:%s%d"/>' % (col_name(ncols - 1), n))
    out.append("</worksheet>")
    return "".join(out)


def sheet_name(name: str, taken: Sequence[str] = ()) -> str:
    base = _BAD_SHEET.sub(" ", str(name or "Sheet")).strip().strip("'")[:MAX_SHEET_NAME] or "Sheet"
    out, n = base, 2
    while out.lower() in {t.lower() for t in taken}:
        suffix = " (%d)" % n
        out, n = base[:MAX_SHEET_NAME - len(suffix)] + suffix, n + 1
    return out


def workbook(sheets: List[Dict[str, Any]]) -> bytes:
    """``[{name, header: [..], rows: [[..]]}]`` → the .xlsx bytes."""
    sheets = sheets or [{"name": "Sheet", "header": [], "rows": []}]
    names: List[str] = []
    for sh in sheets:
        names.append(sheet_name(sh.get("name") or "Sheet", names))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1)
                             for i in range(len(sheets)))
                   + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(n, {'"': "&quot;"}), i + 1, i + 1) for i, n in enumerate(names))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1)
                             for i in range(len(sheets)))
                   + '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' % (len(sheets) + 1)
                   + "</Relationships>")
        z.writestr("xl/styles.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                   '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                   '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                   '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
                   '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
                   '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
                   "</styleSheet>")
        for i, sh in enumerate(sheets):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), _sheet_xml(list(sh.get("header") or []), list(sh.get("rows") or [])))
    return buf.getvalue()
