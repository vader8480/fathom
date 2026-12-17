"""Documentation import (Knox "Import documentation" parity; FR-IMP-14..18, SPEC §5.10.3).

Turns the documents a church or venue already has (spreadsheets, text patch
sheets, PDF drawing sets, photos of drawings) into *candidate* devices and
connections that the user reviews and selects before anything is written.

Two ways to read, chosen per request:

- ``local`` (always available to editors, no model, nothing leaves the server):
  CSV / TSV, XLSX (read with ``zipfile`` + ``xml.etree``), text patch sheets and
  the text layer of PDFs (``pdftotext`` when poppler-utils is installed). Tables
  are recognised by their headers (input lists, connection lists, equipment
  lists); loose text goes through the Draft-a-room tokenizer and only keeps
  mentions the equipment library or vocabulary recognises. Photos and scanned
  pages have no text here: the UI says so.
- ``assistant`` (opt-in): the configured Helper reads the same text plus the
  photos and the chosen PDF pages as images. An admin turns it on under
  Settings › Assistant (``llm.json`` ``doc_import``, off by default, with a
  minimum role); every send needs an explicit consent naming the destination
  *and* the exact scope (files, pages, sheets, note), carries a one-time nonce
  (one provider request per consent, no retries without a fresh consent) and
  reserves one request against the daily cap. Nothing is written to disk,
  logged, cached or echoed back.

Vectorworks ``.vwx`` is a proprietary binary without a public specification; it
is recognised and refused with the export path (worksheets as CSV / XLSX,
sheet layers as PDF). Applying goes through the normal ``/changes`` commit path
(one revision, history source ``import``).
"""

from __future__ import annotations

import base64
import csv
import io
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from . import assistant_draft as D
from . import assistant_tools
from . import library
from . import presets
from . import vocab
from .floorplan import UnsupportedPlan, pdf_to_png, rasterizer
from .llm import LLMError, config as llm_config
from .llm import images as llm_images
from .llm.base import ImagePart, Message, ToolSpec
from .llm.providers import make
from .model import slug

MAX_FILES = 8
MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_TOTAL_BYTES = 14 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLS = 40
MAX_PDF_PAGES = 200
MAX_THUMBS = 24
MAX_AI_PAGES = 8
MAX_AI_IMAGES = 8
MAX_AI_TEXT = 60000
MAX_DEVICES = 300
MAX_CONNECTIONS = 600
MAX_HINT = 2000
MAX_XLSX_PART = 40 * 1024 * 1024
MIN_MAX_TOKENS = 4000
MIN_TIMEOUT = 90.0
ROLE_RANK = {"viewer": 0, "editor": 1, "admin": 2}
CONFIDENCE = ("high", "medium", "low")
LIMITS = {"max_files": MAX_FILES, "max_file_mb": MAX_FILE_BYTES // (1024 * 1024), "max_total_mb": MAX_TOTAL_BYTES // (1024 * 1024),
          "max_rows": MAX_ROWS, "max_pdf_pages": MAX_PDF_PAGES, "max_ai_pages": MAX_AI_PAGES, "max_ai_images": MAX_AI_IMAGES,
          "max_devices": MAX_DEVICES, "max_connections": MAX_CONNECTIONS}

FORMATS = [
    {"kind": "csv", "label": "CSV / TSV spreadsheet", "ext": [".csv", ".tsv"], "local": True, "assistant": True},
    {"kind": "xlsx", "label": "Excel workbook (.xlsx)", "ext": [".xlsx", ".xlsm"], "local": True, "assistant": True},
    {"kind": "text", "label": "Text patch sheet", "ext": [".txt", ".md", ".text"], "local": True, "assistant": True},
    {"kind": "pdf", "label": "PDF (drawing sets, multi-page)", "ext": [".pdf"], "local": True, "assistant": True},
    {"kind": "image", "label": "Photo of a drawing or patch sheet", "ext": [".jpg", ".jpeg", ".png", ".webp", ".gif"], "local": False, "assistant": True},
    {"kind": "vwx", "label": "Vectorworks (.vwx) \u2014 export first", "ext": [".vwx", ".vwxp", ".vwxw", ".sta"], "local": False, "assistant": False},
]

VWX_HELP = [
    "Worksheets and reports (equipment lists, Spotlight instrument summaries, ConnectCAD cable or circuit schedules): "
    "right-click the worksheet \u203a Export\u2026 (or File \u203a Export \u203a Export Worksheet\u2026) as Excel (.xlsx) or CSV, then import that file here.",
    "Drawings and sheet layers: File \u203a Export \u203a Export PDF\u2026 with every sheet layer, then import the PDF and pick the pages.",
    "Lighting patch: Spotlight's Lightwright / instrument data export as CSV or text also works here, or through Imports \u203a Eos / Lightwright.",
]
UNSUPPORTED = {
    "vwx": ("Vectorworks .vwx files are a proprietary binary format with no public specification; Fathom cannot read them reliably. "
            "Export from Vectorworks instead:", VWX_HELP),
    "xls": ("Old Excel .xls files (BIFF binary) are not read here.", ["Open the file and save it as Excel Workbook (.xlsx) or CSV."]),
    "ods": ("OpenDocument spreadsheets are not read here.", ["Save as Excel Workbook (.xlsx) or CSV."]),
    "numbers": ("Apple Numbers files are not read here.", ["In Numbers: File \u203a Export To \u203a Excel or CSV."]),
    "dwg": ("CAD drawings (DWG / DXF) go in as floor plans, not documentation.", ["Use Floor plans \u203a Add plan, or export the drawing as PDF and import it here."]),
    "unknown": ("This file type is not recognised.", ["Use CSV, XLSX, text, PDF or a photo (JPEG, PNG, WebP, GIF)."]),
}

DocImportError = llm_images.SendError


# ============================================================================ files

def _ext(name: str) -> str:
    return os.path.splitext(str(name or "").lower())[1]


def file_kind(name: str, data: bytes) -> str:
    """``pdf``, ``xlsx``, ``csv``, ``text``, ``image`` or an unsupported kind (``vwx``, ``xls``, ``ods``, ``numbers``, ``dwg``, ``unknown``)."""
    ext = _ext(name)
    if ext in (".vwx", ".vwxp", ".vwxw", ".sta", ".mcd"):
        return "vwx"
    if data.startswith(b"%PDF-"):
        return "pdf"
    if llm_images.sniff(data):
        return "image"
    if data.startswith(b"PK\x03\x04"):
        if ext in (".ods",):
            return "ods"
        if ext in (".numbers",):
            return "numbers"
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except (zipfile.BadZipFile, OSError, ValueError):
            return "unknown"
        return "xlsx" if "xl/workbook.xml" in names else ("ods" if "content.xml" in names else "unknown")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        return "xls"
    if ext in (".dwg", ".dxf"):
        return "dwg"
    if ext in (".csv", ".tsv"):
        return "csv"
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "unknown"
    return "text"


def decode_files(items: Any) -> List[Dict[str, Any]]:
    """``[{name, data, pages?, sheets?}]`` (base64 or data URL) → ``[{name, data: bytes, kind, pages, sheets}]``."""
    if not isinstance(items, list) or not items:
        raise DocImportError(400, "add at least one file", "no_files")
    if len(items) > MAX_FILES:
        raise DocImportError(400, "at most %d files at a time" % MAX_FILES, "too_many_files")
    out: List[Dict[str, Any]] = []
    total = 0
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise DocImportError(400, "file %d has no data" % (i + 1), "bad_file")
        name = re.sub(r"[\x00-\x1f/\\]+", "_", str(item.get("name") or "file %d" % (i + 1)))[:120]
        try:
            data = llm_images.b64_bytes(item.get("data"), MAX_FILE_BYTES, name)
        except DocImportError as exc:
            raise DocImportError(exc.status, str(exc), "bad_file" if exc.code == "bad_image" else exc.code) from None
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise DocImportError(413, "files together are larger than %d MB" % (MAX_TOTAL_BYTES // (1024 * 1024)), "too_large")
        pages = item.get("pages")
        if pages is not None:
            if not isinstance(pages, list) or not all(isinstance(p, int) and not isinstance(p, bool) and p >= 1 for p in pages):
                raise DocImportError(400, "%s: pages must be a list of page numbers (1 = first)" % name, "bad_pages")
            pages = sorted(set(pages))
        sheets = item.get("sheets")
        if sheets is not None and (not isinstance(sheets, list) or not all(isinstance(s, str) for s in sheets)):
            raise DocImportError(400, "%s: sheets must be a list of sheet names" % name, "bad_sheets")
        out.append({"name": name, "data": data, "kind": file_kind(name, data), "pages": pages, "sheets": sheets})
    return out


def scope_of(files: List[Dict[str, Any]], room: str, hint: str) -> Dict[str, Any]:
    """Exactly what an assistant read sends; the consent must name the same scope (mirrored by ``doc-import-core.scopeOf``)."""
    out = []
    for f in files:
        ent: Dict[str, Any] = {"name": f["name"], "bytes": len(f["data"])}
        if f.get("pages") is not None:
            ent["pages"] = list(f["pages"])
        if f.get("sheets") is not None:
            ent["sheets"] = list(f["sheets"])
        out.append(ent)
    return {"files": out, "room": room or "", "hint": hint or ""}


# ============================================================================ readers

def decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def read_csv(data: bytes, max_rows: int = MAX_ROWS, max_cols: int = MAX_COLS) -> List[List[str]]:
    text = decode_text(data)
    head = "\n".join(text.splitlines()[:8])
    delim = max(("\t", ",", ";", "|"), key=lambda d: head.count(d))
    if not head.count(delim):
        delim = ","
    rows: List[List[str]] = []
    for row in csv.reader(io.StringIO(text), delimiter=delim):
        cells = [" ".join(str(c).split()) for c in row[:max_cols]]
        if any(cells):
            rows.append(cells)
        if len(rows) >= max_rows:
            break
    return rows


_M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _xml(zf: zipfile.ZipFile, name: str) -> Optional[ET.Element]:
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XLSX_PART:
        raise DocImportError(413, "a part of the workbook is too large to read", "too_large")
    raw = zf.read(info)
    if b"<!DOCTYPE" in raw[:2048] or b"<!ENTITY" in raw[:4096]:
        raise DocImportError(422, "the workbook contains XML declarations Fathom does not read", "bad_file")
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        raise DocImportError(422, "the workbook could not be read (damaged XML)", "bad_file") from None


def _col(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + (ord(ch.upper()) - 64)
    return max(0, n - 1)


def _cell_text(c: ET.Element, shared: List[str]) -> str:
    t = c.get("t") or ""
    if t == "inlineStr":
        return "".join(x.text or "" for x in c.iter(_M + "t"))
    v = c.find(_M + "v")
    raw = v.text if v is not None and v.text is not None else ""
    if t == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return ""
    if t == "b":
        return "TRUE" if raw == "1" else "FALSE"
    if t in ("", "n") and re.match(r"^-?\d+\.0+$", raw):
        return raw.split(".")[0]
    return raw


def read_xlsx(data: bytes, max_rows: int = MAX_ROWS, max_cols: int = MAX_COLS) -> List[Dict[str, Any]]:
    """Sheets of an XLSX workbook: ``[{name, rows}]`` (values as shown; formulas as their cached value)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError):
        raise DocImportError(422, "the workbook could not be opened", "bad_file") from None
    if sum(i.file_size for i in zf.infolist()) > 5 * MAX_XLSX_PART:
        raise DocImportError(413, "the workbook is too large to read", "too_large")
    shared: List[str] = []
    sst = _xml(zf, "xl/sharedStrings.xml")
    if sst is not None:
        shared = ["".join(t.text or "" for t in si.iter(_M + "t")) for si in sst.iter(_M + "si")]
    wb = _xml(zf, "xl/workbook.xml")
    if wb is None:
        raise DocImportError(422, "not an Excel workbook", "bad_file")
    rels: Dict[str, str] = {}
    rr = _xml(zf, "xl/_rels/workbook.xml.rels")
    if rr is not None:
        rels = {str(r.get("Id")): str(r.get("Target") or "") for r in rr.iter(_REL + "Relationship")}
    out: List[Dict[str, Any]] = []
    for sh in wb.iter(_M + "sheet"):
        target = rels.get(str(sh.get(_R + "id")), "")
        path = target.lstrip("/") if target.startswith("/") else "xl/" + target
        root = _xml(zf, path) if target else None
        rows: List[List[str]] = []
        if root is not None:
            for row in root.iter(_M + "row"):
                cells: Dict[int, str] = {}
                for i, c in enumerate(row.iter(_M + "c")):
                    idx = _col(c.get("r") or "") if c.get("r") else i
                    if idx < max_cols:
                        cells[idx] = " ".join(_cell_text(c, shared).split())
                if any(cells.values()):
                    rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
                if len(rows) >= max_rows:
                    break
        out.append({"name": str(sh.get("name") or "Sheet %d" % (len(out) + 1)), "rows": rows})
    return out


def _with_pdf(data: bytes, fn: Any) -> Any:
    with tempfile.TemporaryDirectory(prefix="fathom-docimp-") as tmp:
        src = Path(tmp) / "in.pdf"
        src.write_bytes(data)
        return fn(src, Path(tmp))


def pdf_page_count(data: bytes) -> int:
    tool = shutil.which("pdfinfo")
    if tool:
        def run(src: Path, _tmp: Path) -> int:
            try:
                res = subprocess.run([tool, str(src)], capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                return 0
            m = re.search(r"^Pages:\s+(\d+)", res.stdout.decode("utf-8", "replace"), re.M)
            return int(m.group(1)) if m else 0
        n = _with_pdf(data, run)
        if n:
            return n
    return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", data))


def pdf_text_pages(data: bytes, last: int) -> Optional[List[str]]:
    """Text of pages 1..``last`` (``pdftotext -layout``); ``None`` when poppler-utils is missing or fails."""
    tool = shutil.which("pdftotext")
    if not tool:
        return None

    def run(src: Path, _tmp: Path) -> Optional[List[str]]:
        try:
            res = subprocess.run([tool, "-layout", "-f", "1", "-l", str(max(1, last)), str(src), "-"], capture_output=True, timeout=90)
        except (OSError, subprocess.SubprocessError):
            return None
        if res.returncode != 0:
            return None
        pages = res.stdout.decode("utf-8", "replace").replace("\x00", "").split("\f")
        return pages[:last]
    return _with_pdf(data, run)


def pdf_page_png(data: bytes, page: int, dpi: int) -> Optional[bytes]:
    """One page (1-based) as PNG through the floor-plan rasterizer; ``None`` when none is installed."""
    if not rasterizer():
        return None
    try:
        return _with_pdf(data, lambda src, _t: pdf_to_png(src, page - 1, dpi))
    except UnsupportedPlan:
        return None


def pdf_thumbs(data: bytes, last: int, dpi: int = 24) -> Dict[int, bytes]:
    """Small PNGs of pages 1..``last`` in one ``pdftoppm`` run (else page by page for the first few)."""
    tool = shutil.which("pdftoppm")
    if not tool:
        out = {}
        for p in range(1, min(last, 6) + 1):
            png = pdf_page_png(data, p, max(36, dpi))
            if png:
                out[p] = png
        return out

    def run(src: Path, tmp: Path) -> Dict[int, bytes]:
        try:
            subprocess.run([tool, "-png", "-r", str(dpi), "-f", "1", "-l", str(last), str(src), str(tmp / "t")], capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            return {}
        res = {}
        for f in tmp.glob("t-*.png"):
            m = re.search(r"-(\d+)\.png$", f.name)
            if m:
                res[int(m.group(1))] = f.read_bytes()
        return res
    return _with_pdf(data, run)


def has_pdf_text() -> bool:
    return bool(shutil.which("pdftotext"))


def has_rasterizer() -> bool:
    return bool(rasterizer())


# ============================================================================ inspect

def _snippet(text: str, limit: int = 220) -> str:
    return " ".join(str(text or "").split())[:limit]


def inspect(files: List[Dict[str, Any]], thumbs: bool = True) -> Dict[str, Any]:
    """What each file holds before reading: kind, pages (with text size and a thumbnail), sheets, problems. No model, no write."""
    out = []
    for f in files:
        kind, data = f["kind"], f["data"]
        ent: Dict[str, Any] = {"name": f["name"], "kind": kind, "bytes": len(data), "local": False, "assistant": False, "notes": []}
        if kind in UNSUPPORTED:
            msg, help_ = UNSUPPORTED[kind]
            ent["problem"] = {"code": kind, "message": msg, "help": list(help_)}
        elif kind == "pdf":
            n = pdf_page_count(data)
            texts = pdf_text_pages(data, min(n or MAX_PDF_PAGES, MAX_PDF_PAGES)) if n else None
            pngs = pdf_thumbs(data, min(n, MAX_THUMBS)) if thumbs and n else {}
            ent["page_count"] = n
            pages = []
            for p in range(1, min(n, MAX_PDF_PAGES) + 1):
                t = texts[p - 1] if texts and p - 1 < len(texts) else ""
                pg: Dict[str, Any] = {"n": p, "chars": len(t.strip()), "snippet": _snippet(t)}
                if p in pngs:
                    pg["thumb"] = "data:image/png;base64," + base64.b64encode(pngs[p]).decode("ascii")
                pages.append(pg)
            ent["pages"] = pages
            ent["local"] = texts is not None and any(pg["chars"] for pg in pages)
            ent["assistant"] = True
            if texts is None:
                ent["notes"].append("PDF text cannot be read on this server (install poppler-utils for pdftotext); the Helper can read the pages as images.")
            elif not ent["local"]:
                ent["notes"].append("No page has a text layer (scans or outlined drawings): reading needs the Helper.")
            if n > MAX_PDF_PAGES:
                ent["notes"].append("Only the first %d of %d pages can be read at a time." % (MAX_PDF_PAGES, n))
        elif kind == "xlsx":
            sheets = read_xlsx(data)
            ent["sheets"] = [dict(_table_info(s["rows"]), name=s["name"]) for s in sheets]
            ent["local"] = ent["assistant"] = True
        elif kind == "csv":
            ent.update(_table_info(read_csv(data)))
            ent["local"] = ent["assistant"] = True
        elif kind == "text":
            text = decode_text(data)
            ent["lines"] = len([ln for ln in text.splitlines() if ln.strip()])
            ent["preview"] = "\n".join(text.splitlines()[:6])[:600]
            ent["local"] = ent["assistant"] = True
        elif kind == "image":
            ent["assistant"] = True
            ent["notes"].append("Photos have no text Fathom can read on the server; reading them needs the Helper.")
        out.append(ent)
    return {"files": out}


def _table_info(rows: List[List[str]]) -> Dict[str, Any]:
    hdr, roles = find_header(rows)
    shape = table_shape(set(roles.values())) if roles else ""
    return {"rows": len(rows) - (hdr + 1 if hdr is not None else 0), "cols": max((len(r) for r in rows), default=0),
            "header": rows[hdr] if hdr is not None else [], "shape": shape}


# ============================================================================ table recognition

HEADER_ALIASES: Dict[str, Tuple[str, ...]] = {
    "channel": ("ch", "chan", "channel", "ch no", "ch #", "channel no", "channel number", "input", "input no", "input number", "inp", "in",
                "no", "num", "number", "line", "mic line"),
    "source": ("source", "instrument", "name", "description", "desc", "label", "signal", "input name", "channel name", "what", "function",
               "use", "purpose", "musician", "position", "player"),
    "model": ("mic", "mics", "microphone", "mic di", "di", "model", "device", "equipment", "item", "product", "gear", "part", "unit",
              "model no", "model number", "device model", "mic model", "mic type", "di mic"),
    "manufacturer": ("manufacturer", "make", "brand", "mfr", "mfg", "manuf"),
    "kind": ("kind", "category", "type", "class", "device type", "equipment type"),
    "qty": ("qty", "quantity", "count", "units", "pcs", "amount"),
    "room": ("room", "location", "area", "space", "zone", "venue"),
    "from": ("from", "from device", "source device", "origin", "start", "a end", "end a", "from equipment", "src"),
    "from_port": ("from port", "source port", "output", "out", "from connector", "a port", "from output", "src port"),
    "to": ("to", "to device", "destination", "dest", "target", "b end", "end b", "to equipment", "stage box", "stagebox", "sb", "stage rack",
           "patch", "patch point", "rio", "io", "i o", "snake", "box", "dst", "stage input", "to stage box"),
    "to_port": ("to port", "dest port", "destination port", "input port", "b port", "to input", "dst port", "stage box input", "sb input",
                "patch input", "snake ch", "box input", "sb ch", "stage box ch"),
    "tag": ("cable", "cable id", "cable tag", "tag", "cable no", "cable number", "cable #", "circuit", "circuit id"),
    "medium": ("medium", "signal type", "cable type", "connector", "format", "media"),
    "notes": ("notes", "note", "comments", "comment", "remarks", "stand", "stands", "phantom", "48v", "insert", "inserts"),
}
_ALIAS = {a: role for role, names in HEADER_ALIASES.items() for a in names}
_STAGEBOXY = ("stage box", "stagebox", "sb", "stage rack", "snake", "rio", "box", "io", "i o", "stage input", "to stage box")
MEDIUM_WORDS = (
    (r"\bdante\b", "dante"), (r"\baes ?50\b|\bsupermac\b", "aes50"), (r"\bmadi\b", "madi"), (r"\bsdi\b|\bbnc\b", "sdi"), (r"\bhdmi\b", "hdmi"),
    (r"\bhdbase-?t\b", "hdbaset"), (r"\bdmx\b|\b5-?pin\b", "dmx"), (r"\bspeakon\b|\bnl[248]\b|\bspeaker\b|\bspk\b", "speaker"),
    (r"\bfib(?:er|re)\b|\bopticalcon\b|\bsfp\b", "fiber"), (r"\bcat ?[56]e?a?\b|\bethernet\b|\brj-?45\b|\bnetwork\b|\bethercon\b", "network"),
    (r"\busb\b", "usb"), (r"\baes ?3\b|\baes/ebu\b", "aes3"), (r"\bxlr\b|\banalog(?:ue)?\b|\bmic\b|\bline\b|\btrs\b|\bjack\b", "analog"),
)


def norm_header(text: str) -> str:
    t = str(text or "").strip().lower()
    if t in ("#", "no.", "nr", "nr."):
        return "no"
    return " ".join(re.sub(r"[^a-z0-9#]+", " ", t).split())


def header_roles(row: List[str]) -> Dict[int, str]:
    """Column index → role for one candidate header row (exact alias first, then a leading alias word)."""
    out: Dict[int, str] = {}
    used = set()
    for i, cell in enumerate(row):
        h = norm_header(cell)
        role = _ALIAS.get(h)
        if role is None and h:
            for n in (3, 2, 1):
                head = " ".join(h.split()[:n])
                if len(h.split()) > n and head in _ALIAS:
                    role = _ALIAS[head]
                    break
        if role and (role not in used or role == "notes"):
            out[i] = role
            used.add(role)
    return out


def _fix_roles(roles: Dict[int, str]) -> Dict[int, str]:
    vals = set(roles.values())
    out = dict(roles)
    if "to" in vals and "from" not in vals and "channel" not in vals:
        for i, r in roles.items():
            if r == "source":
                out[i] = "from"
                break
    vals = set(out.values())
    if "from" in vals and "to" in vals:
        for i, r in list(out.items()):
            if r == "channel" and "to_port" not in vals:
                out[i] = "to_port"
            elif r == "kind" and "medium" not in vals:
                out[i] = "medium"
    return out


def find_header(rows: List[List[str]]) -> Tuple[Optional[int], Dict[int, str]]:
    best: Tuple[Optional[int], Dict[int, str]] = (None, {})
    for i, row in enumerate(rows[:12]):
        roles = header_roles(row)
        if len(set(roles.values())) >= 2 and len(set(roles.values())) > len(set(best[1].values())):
            best = (i, roles)
    if best[0] is None:
        return None, {}
    return best[0], _fix_roles(best[1])


def table_shape(roles: set) -> str:
    if "from" in roles and "to" in roles:
        return "connections"
    if "channel" in roles and ("source" in roles or "model" in roles):
        return "inputs"
    if "model" in roles or "source" in roles:
        return "equipment"
    return ""


def medium_of(text: str) -> str:
    t = str(text or "").strip().lower()
    if t in vocab.MEDIA:
        return t
    for rx, m in MEDIUM_WORDS:
        if re.search(rx, t):
            return m
    return ""


_EP_SEP = re.compile(r"\s+\u00b7\s+|\s*:\s+|\s+/\s+|\s+-\s+")
_EP_NUM = re.compile(r"^(?P<dev>.*?[A-Za-z].*?)[\s:/#_-]+(?P<port>(?:(?:ch|in|input|out|output|port|ip|op)\.?\s*)?\d{1,3})$", re.IGNORECASE)


def split_endpoint(text: str, known: Optional[Callable[[str], bool]] = None) -> Tuple[str, str]:
    """``"SB1-03"`` → ``("SB1", "03")``; ``"Console · Out 1"`` → ``("Console", "Out 1")``; ``"12"`` → ``("", "12")``.

    ``known(name)`` keeps a whole device name that contains a separator (``"Main Speakers - L/R"``) unsplit.
    """
    t = " ".join(str(text or "").split())
    if not t:
        return "", ""
    if known is not None and known(t):
        return t, ""
    if re.match(r"^\d{1,3}$", t):
        return "", t
    parts = _EP_SEP.split(t, maxsplit=1)
    if len(parts) == 2 and parts[0] and parts[1]:
        return parts[0].strip(), parts[1].strip()
    m = _EP_NUM.match(t)
    if m:
        return m.group("dev").strip(" -#:/"), m.group("port").strip()
    return t, ""


def _port_key(port: str) -> str:
    return re.sub(r"(?<!\d)0+(?=\d)", "", port.casefold())


def _title(text: str) -> str:
    t = str(text or "").strip()
    return t[:1].upper() + t[1:] if t else t


# ============================================================================ candidates

class Collector:
    """Candidate devices (merged by name) and connections (deduped by ends) with their source locations."""

    def __init__(self, doc: Dict[str, Any], room: str) -> None:
        self.doc = doc
        self.room = room
        self.devices: Dict[str, Dict[str, Any]] = {}
        self.connections: List[Dict[str, Any]] = []
        self._ends: set = set()
        self.notes: List[str] = []
        self.unknown: List[str] = []
        self._console: Optional[str] = None
        self._names: Optional[set] = None

    def device(self, name: str, *, source: str, confidence: str = "medium", accumulate: bool = False, **fields: Any) -> Optional[str]:
        name = " ".join(str(name or "").split())[:120]
        if not name:
            return None
        key = name.casefold()
        cur = self.devices.get(key)
        if cur is None:
            if len(self.devices) >= MAX_DEVICES:
                return None
            cur = {"key": "d%d" % (len(self.devices) + 1), "name": name, "kind": "", "manufacturer": "", "model": "", "count": 1, "room": "",
                   "note": "", "sources": [], "confidence": confidence}
            if fields.get("count"):
                cur["count"] = max(1, min(500, int(fields["count"])))
            self.devices[key] = cur
        elif accumulate:
            cur["count"] = min(500, int(cur.get("count") or 1) + int(fields.get("count") or 1))
        for k, v in fields.items():
            if k == "count":
                if not accumulate and v and int(v) > int(cur.get("count") or 1):
                    cur["count"] = min(500, int(v))
                continue
            if v and not cur.get(k):
                cur[k] = str(v)[:500]
        if source and source not in cur["sources"] and len(cur["sources"]) < 6:
            cur["sources"].append(source)
        if CONFIDENCE.index(confidence) > CONFIDENCE.index(cur["confidence"]):
            cur["confidence"] = confidence
        return cur["name"]

    def connect(self, a: str, a_port: str, b: str, b_port: str, *, source: str, confidence: str = "medium", medium: str = "",
                tag: str = "", label: str = "", type_: str = "", assumed: str = "") -> None:
        """``assumed``: why an end is not stated in the document (e.g. an input list with no destination column);
        such a connection is low confidence and the review leaves it unticked."""
        if not a or not b or (a.casefold() == b.casefold() and a_port == b_port) or len(self.connections) >= MAX_CONNECTIONS:
            return
        end = (a.casefold(), _port_key(a_port), b.casefold(), _port_key(b_port))
        if end in self._ends:
            return
        self._ends.add(end)
        self.connections.append({"key": "c%d" % (len(self.connections) + 1), "from": {"device": a, "port": a_port[:60]},
                                 "to": {"device": b, "port": b_port[:60]}, "medium": medium, "tag": tag[:40], "label": label[:120],
                                 "type": type_[:60], "source": source, "confidence": "low" if assumed else confidence,
                                 **({"assumed": assumed[:200]} if assumed else {})})

    def known(self, name: str) -> bool:
        """A device already in the project (name, id or alias) or already a candidate."""
        key = name.casefold()
        if key in self.devices:
            return True
        if self._names is None:
            self._names = set()
            for d in self.doc.get("devices") or []:
                if isinstance(d, dict):
                    for n in [d.get("id"), d.get("name")] + list(d.get("aliases") or []):
                        if n:
                            self._names.add(str(n).casefold())
        return key in self._names

    def console(self) -> str:
        """The default destination of an input list: the project's only console (in the room first), else a new "Console"."""
        if self._console is None:
            devs = [d for d in self.doc.get("devices") or [] if isinstance(d, dict) and d.get("kind") == "console"]
            in_room = [d for d in devs if d.get("room") == self.room]
            pick = in_room if len(in_room) == 1 else (devs if len(devs) == 1 else [])
            self._console = str(pick[0].get("name") or pick[0].get("id")) if pick else "Console"
            if not pick:
                self.device("Console", source="", confidence="low", kind="console", note="Default destination of the input list")
        return self._console

    def result(self) -> Dict[str, Any]:
        return {"devices": list(self.devices.values()), "connections": list(self.connections), "notes": self.notes[:40],
                "unknown": self.unknown[:30]}


def _cells(row: List[str], roles: Dict[int, str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for i, role in roles.items():
        v = row[i].strip() if i < len(row) else ""
        if not v:
            continue
        out[role] = (out[role] + "; " + v) if role in out else v
    return out


def _qty(text: str) -> int:
    m = re.search(r"\d+", str(text or ""))
    return max(1, min(500, int(m.group(0)))) if m else 1


def table_candidates(rows: List[List[str]], label: str, col: Collector, header: Optional[List[str]] = None) -> str:
    """Recognise one table and add its candidates; returns its shape ("" when nothing was recognised)."""
    hdr, roles = find_header(rows)
    first = (hdr + 1) if hdr is not None else 0
    if hdr is None and len(rows) >= 2:
        width = max(len(r) for r in rows)
        numeric = sum(1 for r in rows if r and re.match(r"^\d{1,3}$", r[0].strip()))
        if width >= 2 and numeric >= max(2, int(0.7 * len(rows))):
            roles = {i: r for i, r in enumerate(("channel", "source", "model", "to", "notes")) if i < width}
    if not roles:
        return ""
    shape = table_shape(set(roles.values()))
    if not shape:
        col.notes.append("%s: no recognisable columns (header: %s)." % (label, ", ".join(c for c in (rows[hdr] if hdr is not None else []) if c)[:200]))
        return ""
    headers = rows[hdr] if hdr is not None else []
    to_header = next((norm_header(headers[i]) for i, r in roles.items() if r == "to" and i < len(headers)), "")
    notes_heads = {i: headers[i] for i, r in roles.items() if r == "notes" and i < len(headers)}
    for n, row in enumerate(rows[first:], start=first + 1):
        c = _cells(row, roles)
        src = "%s row %d" % (label, n)
        note = "; ".join("%s: %s" % (notes_heads[i], row[i]) if notes_heads.get(i) and norm_header(notes_heads[i]) not in ("notes", "note", "comments", "comment", "remarks") else row[i]
                         for i in notes_heads if i < len(row) and row[i].strip())
        if shape == "connections":
            a, ap = c.get("from", ""), c.get("from_port", "")
            b, bp = c.get("to", ""), c.get("to_port", "")
            if not ap:
                a, ap = split_endpoint(a, col.known) if a else ("", "")
            if not bp:
                b, bp = split_endpoint(b, col.known) if b else ("", "")
            a = col.device(a, source=src) or ""
            b = col.device(b, source=src) or ""
            med = c.get("medium", "")
            col.connect(a, ap, b, bp, source=src, medium=medium_of(med), tag=c.get("tag", ""), label=c.get("source", ""),
                        type_=med if med and med.lower() not in vocab.MEDIA else "")
        elif shape == "inputs":
            ch = c.get("channel", "")
            name = c.get("source", "") or c.get("model", "")
            if not name:
                continue
            model = c.get("model", "") if c.get("source") else ""
            dev = col.device(name, source=src, model=model, manufacturer=c.get("manufacturer", ""), kind_hint=("converter" if re.match(r"^d\.?i\.?(?: box)?$", model, re.I) else "mic") if model else "source", note=note)
            to = c.get("to", "")
            assumed = ""
            if to:
                b, bp = split_endpoint(to, col.known)
                if not b:
                    if to_header in _STAGEBOXY:
                        b = _title(to_header)
                    else:
                        b = col.console()
                        assumed = "the list gives %s but no device; %s is assumed" % (to, b)
                    bp = bp or to
                b = col.device(b, source=src, kind="stage_io" if to_header in _STAGEBOXY else "") or b
            else:
                b, bp = col.console(), ch
                assumed = "the list names no destination; %s channel %s is assumed" % (b, ch) if ch else "the list names no destination; %s is assumed" % b
            if c.get("to_port"):
                bp = c["to_port"]
            if dev and b:
                col.connect(dev, "", b, bp, source=src, medium=medium_of(c.get("medium", "")) or "analog", label=("Ch %s %s" % (ch, name)).strip() if ch else name,
                            tag=c.get("tag", ""), assumed=assumed)
        else:
            manu, model, name = c.get("manufacturer", ""), c.get("model", ""), c.get("source", "")
            title = name or " ".join(x for x in (manu, model) if x)
            col.device(title, source=src, accumulate=True, count=_qty(c.get("qty", "1")), manufacturer=manu, model=model, kind=c.get("kind", ""),
                       room=c.get("room", ""), note=note, confidence="high" if model else "medium")
    return shape


# ---------------------------------------------------------------------------- text

_ARROW = re.compile(r"\s*(?:-{1,2}>|=>|\u2192|\u27f6|\u21d2)\s*")


def _row_cells(line: str) -> List[str]:
    s = line.strip()
    if "\t" in s:
        return [c.strip() for c in s.split("\t")]
    if s.count("|") >= 2 or (s.count("|") == 1 and not s.startswith("|")):
        return [c.strip() for c in s.strip("|").split("|")]
    if re.search(r"\S\s{2,}\S", s):
        return [c.strip() for c in re.split(r"\s{2,}", s)]
    if s.count(",") >= 2 and not re.search(r"\b(?:and|with)\b", s):
        return [c.strip() for c in next(csv.reader([s]))]
    return [s]


def text_candidates(text: str, label: str, col: Collector, strict: bool = False, line_word: str = "line") -> None:
    """Tables, arrow lines (``A → B``) and loose equipment mentions in plain text (patch sheets, PDF text layers).

    ``strict`` (PDF drawings): loose text only keeps mentions that resolve to a library template, never bare kinds.
    """
    lines = [ln.rstrip() for ln in str(text or "").replace("\r\n", "\n").split("\n")]
    block: List[Tuple[int, List[str]]] = []
    loose: List[Tuple[int, str]] = []

    def flush() -> None:
        if len(block) >= 2:
            if not table_candidates([r for _, r in block], "%s %s %d" % (label, line_word, block[0][0]), col):
                loose.extend((n, " ".join(r)) for n, r in block)
        else:
            loose.extend((n, " ".join(r)) for n, r in block)
        block.clear()

    for n, ln in enumerate(lines, 1):
        s = ln.strip()
        if not s or re.match(r"^\|?\s*:?-{3,}", s):
            if not s:
                flush()
            continue
        if _ARROW.search(s) and len(_ARROW.split(s)) >= 2 and len(s) < 200:
            flush()
            parts = [p for p in _ARROW.split(s) if p.strip()]
            prev: Optional[Tuple[str, str]] = None
            for p in parts:
                d, port = split_endpoint(p.strip(" -*\u2022"), col.known)
                d = col.device(d, source="%s %s %d" % (label, line_word, n), confidence="medium") or ""
                if prev and d:
                    col.connect(prev[0], prev[1], d, port, source="%s %s %d" % (label, line_word, n), medium="")
                prev = (d, port) if d else prev
            continue
        cells = _row_cells(s)
        if len(cells) >= 2:
            block.append((n, cells))
        else:
            flush()
            loose.append((n, s))
    flush()
    for n, s in loose:
        for m in D.tokenize(s):
            r = D.resolve_item(col.doc, m)
            src = "%s %s %d" % (label, line_word, n)
            if r.get("unknown"):
                if not strict and r["unknown"] not in col.unknown and len(r["unknown"]) <= 60:
                    col.unknown.append(r["unknown"])
                continue
            if strict and not r.get("template"):
                continue
            col.device(r["name"] if not r.get("template") else r.get("label") or r["name"], source=src, accumulate=True, count=r["count"],
                       kind=r["kind"], template=r.get("template") or r.get("preset") or "", confidence="low" if strict else "medium")


# ---------------------------------------------------------------------------- enrichment

def _device_index(doc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    idx: Dict[str, Dict[str, Any]] = {}
    for d in doc.get("devices") or []:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        for k in [d.get("id"), d.get("name")] + list(d.get("aliases") or []):
            if k and str(k).casefold() not in idx:
                idx[str(k).casefold()] = d
    return idx


def enrich(doc: Dict[str, Any], devices: List[Dict[str, Any]]) -> None:
    """Link candidates to existing devices (name, id, alias) and resolve the rest to a library template, preset or kind."""
    idx = _device_index(doc)
    for c in devices:
        ex = idx.get(str(c.get("name") or "").casefold())
        if ex is not None:
            c.pop("kind_hint", None)
            c["existing"] = str(ex["id"])
            c["kind"] = str(ex.get("kind") or c.get("kind") or "other")
            c["confidence"] = "high"
            continue
        c.pop("existing", None)
        kind = c.get("kind") if c.get("kind") in vocab.KINDS else ""
        if not c.get("template"):
            text = " ".join(x for x in (c.get("manufacturer"), c.get("model")) if x) or str(c.get("name") or "")
            r = D.resolve_item(doc, {"text": text, "model": c.get("model") or "", "kind": kind or str(c.get("kind") or "")})
            if not r.get("unknown"):
                if r.get("template") or r.get("preset"):
                    c["template"] = str(r.get("template") or r.get("preset"))
                    c["template_label"] = str(r.get("label") or "")
                kind = kind or str(r.get("kind") or "")
        kind = kind or str(c.get("kind_hint") or "")
        c["kind"] = kind if kind in vocab.KINDS else "other"
        c.pop("kind_hint", None)


# ============================================================================ local read

def _label(f: Dict[str, Any]) -> str:
    return f["name"]


def read_local(doc: Dict[str, Any], files: List[Dict[str, Any]], room: str) -> Dict[str, Any]:
    """Read the files on this server (no model) into ``{"devices", "connections", "notes", "unknown", "read"}``."""
    col = Collector(doc, room)
    read: List[Dict[str, Any]] = []
    for f in files:
        kind, data, label = f["kind"], f["data"], _label(f)
        info: Dict[str, Any] = {"name": label, "kind": kind}
        if kind in UNSUPPORTED:
            col.notes.append("%s: %s" % (label, UNSUPPORTED[kind][0]))
            info["skipped"] = kind
        elif kind == "image":
            col.notes.append("%s: photos are only read by the Helper (no text recognition runs on this server)." % label)
            info["skipped"] = "image"
        elif kind == "csv":
            shape = table_candidates(read_csv(data), label, col)
            info["shape"] = shape
            if not shape:
                col.notes.append("%s: no input list, connection list or equipment list columns found." % label)
        elif kind == "xlsx":
            sheets = read_xlsx(data)
            want = f.get("sheets")
            info["sheets"] = []
            for s in sheets:
                if want is not None and s["name"] not in want:
                    continue
                shape = table_candidates(s["rows"], "%s \u203a %s" % (label, s["name"]), col)
                info["sheets"].append({"name": s["name"], "shape": shape})
                if not shape and s["rows"]:
                    col.notes.append("%s \u203a %s: no recognisable columns." % (label, s["name"]))
        elif kind == "text":
            text_candidates(decode_text(data), label, col)
        elif kind == "pdf":
            n = pdf_page_count(data)
            want = f.get("pages")
            pages = [p for p in (range(1, min(n, MAX_PDF_PAGES) + 1) if want is None else want) if 1 <= p <= min(n, MAX_PDF_PAGES)]
            texts = pdf_text_pages(data, max(pages)) if pages else []
            info["pages"] = pages
            if texts is None:
                col.notes.append("%s: PDF text cannot be read on this server (pdftotext is not installed)." % label)
            else:
                empty = []
                for p in pages:
                    t = texts[p - 1] if p - 1 < len(texts) else ""
                    if not t.strip():
                        empty.append(p)
                        continue
                    text_candidates(t, "%s p.%d" % (label, p), col, strict=True)
                if empty:
                    col.notes.append("%s: page%s %s %s no text layer (scan or outlined drawing); the Helper can read %s as an image." % (
                        label, "s" if len(empty) > 1 else "", ", ".join(map(str, empty[:12])), "have" if len(empty) > 1 else "has",
                        "them" if len(empty) > 1 else "it"))
        read.append(info)
    out = col.result()
    enrich(doc, out["devices"])
    out["read"] = read
    out["mode"] = "local"
    return out


# ============================================================================ assistant read

def _project_llm_on(doc: Dict[str, Any]) -> bool:
    return bool(((doc.get("settings") or {}).get("assistant") or {}).get("llm", True))


def status(doc: Dict[str, Any], role: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``GET …/doc-import``: local reading (editors) and the Helper (opt-in), with the destination shown before any send.

    ``assistant.reason`` is the first blocker: ``not_configured``, ``disabled`` (admin has not opted in), ``project_off``,
    ``role`` (below ``role_required``), ``locked``, else ``None``. A text-only provider is not a blocker: photos and page
    images are then not sent (``destination.supports_images`` false).
    """
    cfg = cfg if cfg is not None else llm_config.effective()
    locked = (doc.get("settings") or {}).get("locked") is True
    local_reason = "role" if ROLE_RANK.get(role, 0) < 1 else ("locked" if locked else None)
    dest = llm_images.destination(cfg)
    need = str(cfg.get("doc_import_role") or "editor")
    reason, message = None, "Ready."
    if dest is None or not llm_config.configured(dict(cfg, model=dest["model"] or cfg.get("model"))):
        reason, message = "not_configured", "No language model is set up. An admin can add one under Settings \u203a Assistant."
    elif not cfg.get("doc_import"):
        reason, message = "disabled", "Reading documents with the Helper is off. An admin can turn it on under Settings \u203a Assistant."
    elif not _project_llm_on(doc):
        reason, message = "project_off", "This project has the language model turned off."
    elif ROLE_RANK.get(role, 0) < ROLE_RANK.get(need, 1):
        reason, message = "role", "Only %ss can send documents to the Helper on this server." % need
    elif locked:
        reason, message = "locked", "The project is locked for editing."
    return {
        "local": {"available": local_reason is None, "reason": local_reason,
                  "message": {"role": "Only editors can import documentation.", "locked": "The project is locked for editing."}.get(local_reason or "", "Ready.")},
        "assistant": {"available": reason is None, "reason": reason, "message": message, "destination": dest, "role_required": need},
        "capabilities": {"pdf_text": has_pdf_text(), "pdf_pages": has_rasterizer()},
        "formats": FORMATS, "limits": dict(LIMITS),
    }


_DEV_SCHEMA = {"type": "object", "properties": {
    "name": {"type": "string", "description": "the label used in the document"}, "manufacturer": {"type": "string"}, "model": {"type": "string"},
    "kind": {"type": "string", "enum": sorted(vocab.KINDS)}, "count": {"type": "integer", "minimum": 1}, "room": {"type": "string"},
    "notes": {"type": "string"}, "confidence": {"type": "string", "enum": list(CONFIDENCE)},
    "source": {"type": "string", "description": "file and page / row where it is shown"}}, "required": ["name"]}
_CONN_SCHEMA = {"type": "object", "properties": {
    "from": {"type": "string", "description": "device name as in devices"}, "from_port": {"type": "string"},
    "to": {"type": "string", "description": "device name as in devices"}, "to_port": {"type": "string"},
    "medium": {"type": "string", "enum": sorted(vocab.MEDIA)}, "label": {"type": "string", "description": "signal / channel name"},
    "tag": {"type": "string", "description": "cable number when shown"}, "confidence": {"type": "string", "enum": list(CONFIDENCE)},
    "source": {"type": "string"}}, "required": ["from", "to"]}
TOOL = ToolSpec(
    name="propose_documentation",
    description="Report the equipment and the signal connections shown in the documents. The user reviews and selects every item before anything is saved.",
    parameters={"type": "object", "properties": {"devices": {"type": "array", "items": _DEV_SCHEMA},
                                                 "connections": {"type": "array", "items": _CONN_SCHEMA},
                                                 "note": {"type": "string", "description": "what the user should check (unreadable parts, guesses)"}},
                "required": ["devices"]},
)
SYSTEM_PROMPT = (
    "You read AV / lighting documentation (drawing sets, rack and signal-flow drawings, patch sheets, input lists, equipment "
    "spreadsheets, photos of whiteboards) for a documentation app. Call propose_documentation once with every piece of equipment "
    "and every signal connection the documents show. Rules: name devices as the documents label them; one entry per physical "
    "device unless identical units are only counted (then count); connections only when the documents show them (lines, patch "
    "rows, arrows), from the sending device to the receiving one, with port or channel labels when shown; never invent "
    "equipment, models or connections; leave fields empty and set confidence low when unsure; ignore title blocks, revision "
    "tables and people. If you cannot call the tool, reply with only the same JSON object."
)


def _sheet_text(rows: List[List[str]]) -> str:
    return "\n".join("\t".join(r) for r in rows)


def _gather(files: List[Dict[str, Any]], dest: Dict[str, Any]) -> Tuple[List[str], List[ImagePart], List[str], List[Dict[str, Any]]]:
    """Text sections, images and notes for one assistant request; also what was actually included per file."""
    texts: List[str] = []
    images: List[ImagePart] = []
    notes: List[str] = []
    read: List[Dict[str, Any]] = []
    can_images = bool(dest.get("supports_images"))
    for f in files:
        kind, data, label = f["kind"], f["data"], _label(f)
        info: Dict[str, Any] = {"name": label, "kind": kind}
        if kind in UNSUPPORTED:
            notes.append("%s: %s" % (label, UNSUPPORTED[kind][0]))
            info["skipped"] = kind
        elif kind == "image":
            if not can_images:
                notes.append("%s: not sent (%s takes no images)." % (label, dest["label"]))
                info["skipped"] = "images_unsupported"
            elif len(data) > llm_images.MAX_IMAGE_BYTES:
                raise DocImportError(413, "%s is larger than %d MB; use a smaller photo" % (label, llm_images.MAX_IMAGE_BYTES // (1024 * 1024)), "too_large")
            else:
                images.append(ImagePart(mime=llm_images.sniff(data), data=data))
                texts.append("=== %s (photo %d) ===" % (label, len(images)))
                info["images"] = 1
        elif kind == "csv":
            texts.append("=== %s (spreadsheet) ===\n%s" % (label, _sheet_text(read_csv(data))))
        elif kind == "xlsx":
            want = f.get("sheets")
            for s in read_xlsx(data):
                if want is None or s["name"] in want:
                    texts.append("=== %s \u203a %s (spreadsheet) ===\n%s" % (label, s["name"], _sheet_text(s["rows"])))
        elif kind == "text":
            texts.append("=== %s (text) ===\n%s" % (label, decode_text(data)))
        elif kind == "pdf":
            n = min(pdf_page_count(data), MAX_PDF_PAGES)
            pages = [p for p in (range(1, n + 1) if f.get("pages") is None else f["pages"]) if 1 <= p <= n]
            if len(pages) > MAX_AI_PAGES:
                raise DocImportError(400, "%s: choose at most %d pages for the Helper (%d chosen)" % (label, MAX_AI_PAGES, len(pages)), "too_many_pages")
            tx = pdf_text_pages(data, max(pages)) if pages else []
            sent_img = []
            for p in pages:
                t = (tx[p - 1] if tx and p - 1 < len(tx) else "").strip()
                png = None
                if can_images and len(images) < MAX_AI_IMAGES:
                    png = pdf_page_png(data, p, 100)
                    if png and len(png) > llm_images.MAX_IMAGE_BYTES:
                        png = pdf_page_png(data, p, 60)
                    if png and len(png) > llm_images.MAX_IMAGE_BYTES:
                        png = None
                if png:
                    images.append(ImagePart(mime="image/png", data=png))
                    sent_img.append(p)
                texts.append("=== %s page %d%s ===\n%s" % (label, p, " (image %d)" % len(images) if png else "", t or "(no text layer)"))
            info["pages"] = pages
            info["page_images"] = sent_img
            if can_images and len(sent_img) < len(pages):
                notes.append("%s: page%s %s sent as text only (no rasterizer, too large, or over %d images)." % (
                    label, "s" if len(pages) - len(sent_img) > 1 else "", ", ".join(str(p) for p in pages if p not in sent_img), MAX_AI_IMAGES))
        read.append(info)
    return texts, images, notes, read


def _clip(s: Any, n: int = 120) -> str:
    return " ".join(str(s or "").split())[:n] if not isinstance(s, (dict, list)) else ""


def candidates_from(payload: Dict[str, Any], doc: Dict[str, Any], room: str) -> Dict[str, Any]:
    """The model's ``propose_documentation`` arguments as review candidates (same shape as a local read)."""
    col = Collector(doc, room)
    for d in (payload.get("devices") if isinstance(payload.get("devices"), list) else [])[:MAX_DEVICES]:
        if not isinstance(d, dict):
            continue
        conf = _clip(d.get("confidence"), 10)
        try:
            count = max(1, min(500, int(d.get("count") or 1)))
        except (TypeError, ValueError):
            count = 1
        kind = _clip(d.get("kind"), 40)
        col.device(_clip(d.get("name")) or " ".join(x for x in (_clip(d.get("manufacturer")), _clip(d.get("model"))) if x),
                   source="Helper: " + _clip(d.get("source"), 80) if d.get("source") else "Helper", confidence=conf if conf in CONFIDENCE else "medium",
                   count=count, manufacturer=_clip(d.get("manufacturer")), model=_clip(d.get("model")), kind=kind if kind in vocab.KINDS else "",
                   room=_clip(d.get("room")), note=_clip(d.get("notes"), 500))
    for c in (payload.get("connections") if isinstance(payload.get("connections"), list) else [])[:MAX_CONNECTIONS]:
        if not isinstance(c, dict):
            continue
        a = col.device(_clip(c.get("from")), source="Helper", confidence="low") or ""
        b = col.device(_clip(c.get("to")), source="Helper", confidence="low") or ""
        conf = _clip(c.get("confidence"), 10)
        med = _clip(c.get("medium"), 20)
        col.connect(a, _clip(c.get("from_port"), 60), b, _clip(c.get("to_port"), 60), source="Helper: " + _clip(c.get("source"), 80) if c.get("source") else "Helper",
                    confidence=conf if conf in CONFIDENCE else "medium", medium=med if med in vocab.MEDIA else medium_of(med),
                    tag=_clip(c.get("tag"), 40), label=_clip(c.get("label")))
    out = col.result()
    note = _clip(payload.get("note"), 500)
    if note:
        out["notes"].insert(0, note)
    enrich(doc, out["devices"])
    return out


def read_assistant(doc: Dict[str, Any], files: List[Dict[str, Any]], *, role: str, consent: Any, hint: str = "", room: str = "",
                   room_name: str = "", cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One provider request for an explicit, single-use consent naming the destination and the exact scope.

    No retry is made here (also not when a server refuses tools): a failure is returned and a new send needs a new consent.
    The caller's file bytes and the images built here are dropped when this returns.
    """
    cfg = cfg if cfg is not None else llm_config.effective()
    st = status(doc, role, cfg)["assistant"]
    if not st["available"]:
        code_status = {"not_configured": 400, "disabled": 403, "project_off": 403, "role": 403, "locked": 423}
        raise DocImportError(code_status.get(st["reason"] or "", 400), st["message"], "forbidden" if st["reason"] == "role" else str(st["reason"]))
    dest = st["destination"]
    hint = _clip(hint, MAX_HINT)
    llm_images.check_consent(consent, dest, "these documents", scope_of(files, room, hint))
    texts, images, notes, read = _gather(files, dest)
    if not images and not any(t.partition("\n")[2].strip() for t in texts):
        raise DocImportError(422, "nothing readable to send: %s" % (" ".join(notes) or "the files have no text"), "nothing_to_send")
    llm_images.claim_consent(consent)
    if not assistant_tools.reserve_request(cfg.get("daily_cap")):
        raise DocImportError(429, "the daily model request cap for this server is reached", "cap")
    body = "\n\n".join(texts)
    if len(body) > MAX_AI_TEXT:
        body = body[:MAX_AI_TEXT] + "\n(\u2026 cut at %d characters)" % MAX_AI_TEXT
        notes.append("The text was cut at %d characters; import long spreadsheets locally instead." % MAX_AI_TEXT)
    lines = ["Read these documents and report the equipment and connections with propose_documentation."]
    if room_name:
        lines.append("They document the room: %s." % room_name)
    if hint:
        lines.append("Note from the user: %s" % hint)
    if images:
        lines.append("%d image%s attached, in the order numbered below." % (len(images), "s" if len(images) != 1 else ""))
    messages = [Message("system", SYSTEM_PROMPT), Message("user", "\n".join(lines) + "\n\n" + body, images=list(images))]
    provider = make(cfg)
    provider.retry_without_temperature = False
    try:
        reply = provider.chat(messages, [TOOL], model=dest["model"], temperature=0.0, max_tokens=max(int(cfg.get("max_tokens") or 0), MIN_MAX_TOKENS),
                              tool_choice=TOOL.name, timeout=max(float(cfg.get("timeout") or 0), MIN_TIMEOUT))
    except LLMError as exc:
        raise llm_images.upstream_error(exc, dest, "the documents") from None
    finally:
        messages[1].images = []
        images.clear()
    payload: Optional[Dict[str, Any]] = None
    for call in reply.tool_calls:
        if call.name == TOOL.name and isinstance(call.arguments, dict) and "_raw" not in call.arguments:
            payload = call.arguments
            break
    if payload is None:
        payload = llm_images.json_payload(reply.text)
    if payload is None:
        raise DocImportError(502, "the model did not return devices and connections; confirm again to retry, or read locally", "bad_response")
    out = candidates_from(payload, doc, room)
    out["notes"] = notes + out["notes"]
    out["read"] = read
    out["mode"] = "assistant"
    out["destination"] = dest
    out["usage"] = dict(reply.usage or {})
    return out


# ============================================================================ apply

def _new_id() -> str:
    return "c-" + "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(8))


def _template(doc: Dict[str, Any], tid: str) -> Optional[Dict[str, Any]]:
    if not tid:
        return None
    t = library.get_template(tid, doc)
    if t is not None and (t.get("source") or "builtin") != "preset":
        return t
    p = presets.get_preset(tid)
    return presets.as_template(p) if p else t


def port_for(dev: Dict[str, Any], text: str, side: str) -> Optional[str]:
    """Port id for a label / name / id, else the n-th port facing ``side`` (``"in"`` / ``"out"``) for a trailing number."""
    t = " ".join(str(text or "").split())
    if not t:
        return None
    ports = [p for p in dev.get("ports") or [] if isinstance(p, dict) and p.get("id")]
    low = t.casefold()
    for p in ports:
        if low in (str(p.get("id")).casefold(), str(p.get("label") or "").casefold(), str(p.get("name") or "").casefold()):
            return str(p["id"])
    m = re.search(r"(\d{1,3})\s*$", t)
    if not m:
        return None
    n = int(m.group(1))
    facing = [p for p in ports if str(p.get("dir") or "io") in (side, "io") and p.get("medium") not in ("power", "power_dc", "rf")]
    return str(facing[n - 1]["id"]) if 1 <= n <= len(facing) else None


def build_ops(doc: Dict[str, Any], devices: Any, connections: Any, room: str = "", dev_status: str = "", source_note: str = "") -> Dict[str, Any]:
    """Selected candidates → ``{"ops", "summary", "devices", "cables", "skipped"}`` (device and cable ``put`` ops)."""
    devices = devices if isinstance(devices, list) else []
    connections = connections if isinstance(connections, list) else []
    if not devices and not connections:
        raise DocImportError(400, "nothing selected", "no_items")
    if len(devices) > MAX_DEVICES or len(connections) > MAX_CONNECTIONS:
        raise DocImportError(400, "at most %d devices and %d connections at a time" % (MAX_DEVICES, MAX_CONNECTIONS), "too_many")
    if dev_status and dev_status not in vocab.STATUSES:
        raise DocImportError(400, "status must be one of " + ", ".join(vocab.STATUSES), "bad_enum")
    rooms = {str(r.get("id")) for r in doc.get("rooms") or [] if isinstance(r, dict)}
    idx = _device_index(doc)
    taken = {str(d.get("id")) for d in doc.get("devices") or [] if isinstance(d, dict)}
    by_name: Dict[str, Dict[str, Any]] = {}
    ops: List[Dict[str, Any]] = []
    summary: List[str] = []
    skipped: List[str] = []
    new_ids: List[str] = []
    for raw in devices:
        if not isinstance(raw, dict):
            continue
        name = _clip(raw.get("name"))
        if not name:
            raise DocImportError(400, "every device needs a name", "missing_name")
        ex = idx.get(str(raw.get("existing") or "").casefold()) if raw.get("existing") else None
        if ex is not None:
            by_name[name.casefold()] = ex
            continue
        if name.casefold() in by_name:
            continue
        droom = D.resolve_room(doc, raw.get("room")) if raw.get("room") else None
        droom = droom if droom in rooms else room
        base = slug(name)
        did, i = base, 2
        while did in taken:
            did, i = "%s-%d" % (base, i), i + 1
        taken.add(did)
        t = _template(doc, _clip(raw.get("template"), 80))
        try:
            count = max(1, min(500, int(raw.get("count") or 1)))
        except (TypeError, ValueError):
            count = 1
        if t is not None:
            dev = library.instantiate(t, device_id=did, name=name, room=droom, count=count)
        else:
            kind = _clip(raw.get("kind"), 40)
            dev = {"id": did, "name": name, "kind": kind if kind in vocab.KINDS else "other", "room": droom, "ports": []}
            if count > 1:
                dev["count"] = count
        for k in ("manufacturer", "model"):
            if raw.get(k) and not dev.get(k):
                dev[k] = _clip(raw.get(k))
        note = "; ".join(x for x in (_clip(raw.get("note"), 400), source_note) if x)
        if note:
            dev["note"] = note
        if dev_status:
            dev["status"] = dev_status
        if not dev.get("room"):
            dev.pop("room", None)
        ops.append({"op": "put", "coll": "devices", "id": did, "value": dev})
        new_ids.append(did)
        by_name[name.casefold()] = dev
        what = " ".join(x for x in (dev.get("manufacturer"), dev.get("model")) if x) or dev["kind"].replace("_", " ")
        summary.append("Add **%s** (%s)%s" % (name, what, " \u00d7%d" % count if count > 1 else ""))
    existing_ends = {((c.get("from") or {}).get("device"), (c.get("from") or {}).get("port"), (c.get("to") or {}).get("device"), (c.get("to") or {}).get("port"))
                     for c in doc.get("cables") or [] if isinstance(c, dict)}
    cable_ids: List[str] = []
    taken_cables = {str(c.get("id")) for c in doc.get("cables") or [] if isinstance(c, dict)}
    for raw in connections:
        if not isinstance(raw, dict):
            continue
        ends = []
        for key in ("from", "to"):
            ep = raw.get(key) if isinstance(raw.get(key), dict) else {"device": raw.get(key)}
            nm = _clip(ep.get("device"))
            dev = by_name.get(nm.casefold()) or idx.get(nm.casefold())
            ends.append((nm, dev, _clip(ep.get("port"), 60)))
        missing = [e[0] or "?" for e in ends if e[1] is None]
        if missing:
            skipped.append("%s \u2192 %s: %s %s not in the project or the selection" % (ends[0][0], ends[1][0], " and ".join(missing),
                                                                                       "is" if len(missing) == 1 else "are"))
            continue
        (fn, fdev, fpt), (tn, tdev, tpt) = ends
        fp, tp = port_for(fdev, fpt, "out"), port_for(tdev, tpt, "in")
        key = (fdev["id"], fp, tdev["id"], tp)
        if key in existing_ends:
            skipped.append("%s \u2192 %s: already patched" % (fn, tn))
            continue
        existing_ends.add(key)
        med = _clip(raw.get("medium"), 20)
        if med not in vocab.MEDIA:
            med = ""
        if not med:
            for d, p in ((fdev, fp), (tdev, tp)):
                pm = next((str(x.get("medium") or "") for x in d.get("ports") or [] if isinstance(x, dict) and x.get("id") == p), "")
                if pm:
                    med = pm
                    break
        cid = _new_id()
        while cid in taken_cables:
            cid = _new_id()
        taken_cables.add(cid)
        cable: Dict[str, Any] = {"id": cid, "from": {"device": fdev["id"]}, "to": {"device": tdev["id"]}, "medium": med or "other"}
        if fp:
            cable["from"]["port"] = fp
        elif fpt:
            cable["from_text"] = fpt
        if tp:
            cable["to"]["port"] = tp
        elif tpt:
            cable["to_text"] = tpt
        for k, n in (("tag", 40), ("label", 120), ("type", 60)):
            if _clip(raw.get(k), n):
                cable[k] = _clip(raw.get(k), n)
        if dev_status:
            cable["status"] = dev_status
        ops.append({"op": "put", "coll": "cables", "id": cid, "value": cable})
        cable_ids.append(cid)
        summary.append("Connect **%s%s** \u2192 **%s%s**" % (fn, " \u00b7 " + fpt if fpt else "", tn, " \u00b7 " + tpt if tpt else ""))
    if not ops:
        raise DocImportError(400, "nothing to add: " + ("; ".join(skipped[:5]) or "every selected device already exists"), "no_items")
    return {"ops": ops, "summary": summary, "devices": new_ids, "cables": cable_ids, "skipped": skipped}


__all__ = ["DocImportError", "FORMATS", "LIMITS", "SYSTEM_PROMPT", "TOOL", "UNSUPPORTED", "VWX_HELP", "build_ops", "candidates_from",
           "decode_files", "enrich", "file_kind", "find_header", "inspect", "port_for", "read_assistant", "read_csv", "read_local",
           "read_xlsx", "scope_of", "split_endpoint", "status", "table_candidates", "text_candidates"]
