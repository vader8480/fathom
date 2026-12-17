"""Inventory import and export (SPEC FR-AIM-82, 83, §4.20).

Import is three steps over one uploaded CSV / TSV / XLSX file kept for a day under
``<data>/inventory/.imports/<im-id>/``: **inspect** (sheets, header row, columns, a suggested column → field
mapping for each entity), **preview** (every row validated and matched exactly as apply would, nothing
written) and **apply** (the valid rows in one write; rows with problems are left out and listed in
``errors.csv``). Entities: ``assets`` (shelf items, matched by Fathom id or asset tag), ``stock`` (by Fathom id or SKU),
``locations`` (by id or name) and ``models`` (library templates, by id or manufacturer + model).

Cells are text; this module turns them into the API's values (dates in several spellings and Excel serials,
money with symbols and separators, names or paths for categories, locations, departments, people, vendors and
picklist values) and then validates through the same functions the API uses (``shelf.clean_item``,
``stock.clean_item``, ``shelf.clean_locations``, ``library.validate_template``). Empty cells leave a value
alone.

Export turns the asset list (with its filters), stock, people and locations into CSV or XLSX rows, with
column labels the importer maps back; without the financial permission the financial columns are left out.
"""

from __future__ import annotations

import copy
import csv
import io
import json
import re
import secrets
import shutil
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import asset_types, doc_import, inventory_catalog, library, model_lookup, people, shelf, stock
from .inventory_access import FINANCIAL
from .inventory_store import InventoryError, diff, lock, log_event, now, shelf_dir
from .llm import images as llm_images
from .project import _atomic_write_json
from .vocab import KINDS

IMPORT_RE = re.compile(r"^im-[a-z0-9]{10}$")
ENTITIES = ("assets", "stock", "locations", "models")
EXPORTS = ("assets", "stock", "people", "locations")
MODES = ("upsert", "create", "update")
MAX_ROWS = 10000
MAX_COLS = 200
MAX_BYTES = 12 * 1024 * 1024
TTL_SECONDS = 24 * 3600


class IoError(InventoryError):
    pass


class CellError(ValueError):
    pass


# ------------------------------------------------------------------ fields

def _f(key: str, label: str, kind: str = "text", aliases: Tuple[str, ...] = (), financial: bool = False) -> Dict[str, Any]:
    return {"key": key, "label": label, "kind": kind, "aliases": aliases, "financial": financial or key in FINANCIAL}


ASSET_FIELDS = (
    _f("id", "Fathom id", "id", ("fathom id", "item id")),
    _f("asset_tag", "Asset tag", "text", ("tag", "asset number", "asset no", "asset id", "tag number", "property tag", "inventory number")),
    _f("name", "Name", "text", ("friendly name", "friendly_name", "item", "item name", "asset name", "description", "title")),
    _f("manufacturer", "Manufacturer", "text", ("make", "brand", "mfr", "mfg", "vendor brand")),
    _f("model", "Model", "text", ("model number", "model no", "model name")),
    _f("template", "Library model", "template", ("model id", "model_id", "template", "library template")),
    _f("serial", "Serial", "text", ("serial number", "serial_number", "serial no", "s n", "sn")),
    _f("category", "Category", "category", ("type", "asset type", "class", "group")),
    _f("lifecycle", "Status", "lifecycle", ("lifecycle", "state", "asset status")),
    _f("condition", "Condition", "condition", ()),
    _f("location", "Location", "location", ("location id", "location_id", "room", "where", "storage location", "site")),
    _f("department", "Department", "department", ("dept", "ministry", "team")),
    _f("assigned_person", "Assigned to", "person", ("assigned person", "assignee", "user", "staff")),
    _f("owner", "Owner", "text", ()),
    _f("hostname", "Hostname", "text", ("host name", "computer name", "device name")),
    _f("ip", "IP address", "text", ("ip", "ip addr")),
    _f("macs", "MAC addresses", "text", ("mac", "mac address", "macs")),
    _f("purchase_date", "Purchase date", "date", ("purchased", "date purchased", "bought", "acquired")),
    _f("warranty_until", "Warranty until", "date", ("warranty", "warranty end", "warranty end date", "warranty_end_date", "warranty expires", "warranty expiration")),
    _f("in_service_date", "In service", "date", ("in service date", "in-service date", "deployed", "install date")),
    _f("eol_date", "End of life", "date", ("eol", "eol date", "end of life date", "replace by")),
    _f("cost", "Cost", "money", ("purchase cost", "purchase_cost", "price", "purchase price", "unit cost", "value")),
    _f("replacement_cost", "Replacement cost", "money", ("replacement value",)),
    _f("currency", "Currency", "text", ()),
    _f("vendor_id", "Vendor", "vendor", ("supplier", "seller", "vendor name")),
    _f("po", "PO", "text", ("po number", "po_number", "purchase order", "p o")),
    _f("invoice", "Invoice", "text", ("invoice number", "invoice no")),
    _f("funding_source", "Funding source", "funding", ("funding", "fund", "paid from")),
    _f("quantity", "Quantity", "int", ("qty", "count", "units")),
    _f("notes", "Notes", "text", ("note", "comments", "comment", "remarks")),
)

STOCK_FIELDS = (
    _f("id", "Fathom id", "id", ("fathom id", "stock id")),
    _f("sku", "SKU", "text", ("item code", "stock code", "code", "part code")),
    _f("description", "Description", "text", ("name", "item", "item name", "product")),
    _f("manufacturer", "Manufacturer", "text", ("make", "brand", "mfr")),
    _f("mfr_part_number", "Manufacturer part number", "text", ("part number", "mpn", "mfr part number", "part no")),
    _f("category", "Category", "stock_category", ("type", "class")),
    _f("uom", "Unit", "uom", ("uom", "unit of measure", "units")),
    _f("default_location", "Usually at", "location", ("location", "default location", "bin", "storage location")),
    _f("reorder_point", "Reorder at", "number", ("reorder point", "minimum", "min", "min qty", "par")),
    _f("reorder_qty", "Reorder quantity", "number", ("order quantity", "order qty", "reorder qty")),
    _f("vendor_id", "Vendor", "vendor", ("supplier", "preferred vendor")),
    _f("last_unit_cost", "Last unit cost", "money", ("unit cost", "cost", "price"), financial=True),
    _f("lead_time_days", "Lead time (days)", "int", ("lead time", "lead time days")),
    _f("notes", "Notes", "text", ("note", "comments")),
    _f("on_hand", "On hand", "number", ("quantity", "qty", "count", "in stock", "on hand qty", "stock")),
)

LOCATION_FIELDS = (
    _f("id", "Location id", "text", ("id", "code")),
    _f("name", "Name", "text", ("location", "location name", "room")),
    _f("parent", "Parent", "text", ("inside", "parent location", "in", "building")),
    _f("kind", "Kind", "location_kind", ("type",)),
    _f("notes", "Notes", "text", ("note", "comments")),
)

MODEL_FIELDS = (
    _f("id", "Library model", "text", ("model id", "template", "template id")),
    _f("manufacturer", "Manufacturer", "text", ("make", "brand", "mfr")),
    _f("model", "Model", "text", ("model number", "model name")),
    _f("name", "Name", "text", ("display name",)),
    _f("category", "Category", "category", ("type", "class")),
    _f("part_number", "Part number", "text", ("mpn", "sku")),
    _f("ru", "Rack units", "int", ("ru", "rack u", "height u")),
    _f("power_w", "Power (W)", "number", ("power", "watts", "power w")),
    _f("weight_kg", "Weight (kg)", "number", ("weight", "weight kg")),
    _f("cost", "Cost", "money", ("price", "list price")),
    _f("currency", "Currency", "text", ()),
    _f("source_url", "Product page", "text", ("url", "link", "source url")),
    _f("notes", "Notes", "text", ("note", "comments")),
)

_BASE = {"assets": ASSET_FIELDS, "stock": STOCK_FIELDS, "locations": LOCATION_FIELDS, "models": MODEL_FIELDS}


def _spec_fields(tree: Dict[str, Any]) -> List[Dict[str, Any]]:
    seen: Dict[str, Dict[str, Any]] = {}
    for node in tree.values():
        for fld in node.get("all_fields") or []:
            if fld.get("retired") or fld["key"] in seen:
                continue
            seen[fld["key"]] = _f("specs." + fld["key"], fld["label"], "spec", (fld["key"].replace("_", " "),), financial=fld["key"] in FINANCIAL)
    return list(seen.values())


def fields(entity: str, tree: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    base = list(_BASE[entity])
    if entity in ("assets", "models"):
        labels = {norm(f["label"]) for f in base}
        for sf in _spec_fields(tree if tree is not None else inventory_catalog.tree()):
            if norm(sf["label"]) in labels:
                sf = dict(sf, label=sf["label"] + " (spec)")
            base.append(sf)
    return base


def public_fields(entity: str, tree: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    return [{"key": f["key"], "label": f["label"], "kind": f["kind"]} for f in fields(entity, tree)]


def norm(text: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def suggest(entity: str, headers: List[str], tree: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """``{column index: field key}`` for headers that name a field (label, key or alias), each field once."""
    names: Dict[str, str] = {}
    for f in fields(entity, tree):
        for n in (f["label"], f["key"], f["key"].replace("specs.", "")) + tuple(f["aliases"]):
            names.setdefault(norm(n), f["key"])
    out: Dict[str, str] = {}
    used = set()
    for i, h in enumerate(headers):
        key = names.get(norm(h))
        if key and key not in used:
            out[str(i)] = key
            used.add(key)
    return out


# ------------------------------------------------------------------ cell values

def parse_date(text: str, order: str = "mdy") -> str:
    s = re.sub(r"[ T]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?\s*(am|pm|z)?$", "", text.strip(), flags=re.I)
    try:
        if re.fullmatch(r"\d{5}(\.\d+)?", s) and 20000 <= float(s) <= 80000:
            return (date(1899, 12, 30) + timedelta(days=int(float(s)))).isoformat()
        m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", s)
        if m:
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if y < 100:
                y += 2000 if y < 70 else 1900
            mo, d = (b, a) if order == "dmy" else (a, b)
            return date(y, mo, d).isoformat()
    except ValueError:
        pass
    raise CellError("'%s' is not a date (use YYYY-MM-DD)" % text)


def parse_number(text: str, money: bool = False) -> float:
    s = text.strip().replace("\u00a0", "").replace(" ", "")
    if money:
        s = re.sub(r"^[^\d\-.(]+|[^\d.)]+$", "", s).replace(",", "")
    else:
        s = s.replace(",", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        n = float(s)
    except ValueError:
        raise CellError("'%s' is not a number" % text) from None
    if n != n or n in (float("inf"), float("-inf")):
        raise CellError("'%s' is not a number" % text)
    if money and n < 0:
        raise CellError("'%s' must not be negative" % text)
    return n


def _path_key(text: str) -> str:
    return " > ".join(norm(p) for p in re.split(r"\s*(?:\u203a|>|/|\\|\|)\s*", text) if norm(p))


class Lookups:
    """Name → id indexes, built once per run. An ambiguous name maps to ``None``."""

    LIFECYCLE_WORDS = {"available": "in_stock", "in stock": "in_stock", "spare": "in_stock", "in use": "in_use", "deployed": "in_use",
                       "active": "in_use", "repair": "in_repair", "broken": "in_repair", "missing": "lost", "stolen": "lost",
                       "ordered": "on_order", "retired": "retired", "disposed": "disposed", "sold": "disposed"}
    CONDITION_WORDS = {"damaged": "broken", "excellent": "new", "ok": "good", "bad": "poor"}

    def __init__(self, tree: Dict[str, Any], locations: List[Dict[str, Any]]) -> None:
        self.tree = tree
        self.locations = locations
        self.cat = self._index([(n["id"], n["id"]) for n in tree.values()] + [(n["id"], n["label"]) for n in tree.values()]
                               + [(n["id"], n["path"]) for n in tree.values()], path=True)
        self.loc = self._loc_index(locations)
        self.dep = self._index([(r["id"], r["id"]) for r in inventory_catalog.records("departments")]
                               + [(r["id"], r["name"]) for r in inventory_catalog.records("departments")])
        self.ven = self._index([(r["id"], r["id"]) for r in inventory_catalog.records("vendors")]
                               + [(r["id"], r["name"]) for r in inventory_catalog.records("vendors")])
        ppl = people.list_people()
        self.person = self._index([(p["id"], p["id"]) for p in ppl] + [(p["id"], p.get("name", "")) for p in ppl]
                                  + [(p["id"], p.get("email", "")) for p in ppl if p.get("email")]
                                  + [(p["id"], p.get("username", "")) for p in ppl if p.get("username")])
        self.fund = self._picklist("funding_source")
        self.uom = self._picklist("unit_of_measure")
        life = self._picklist("lifecycle")
        for w, v in self.LIFECYCLE_WORDS.items():
            life.setdefault(norm(w), v)
        self.life = life
        cond = self._picklist("condition")
        for w, v in self.CONDITION_WORDS.items():
            cond.setdefault(norm(w), v)
        self.cond = cond
        lib = library.load_library()
        self.tpl = self._index([(tid, tid) for tid in lib] + [(tid, "%s %s" % (t.get("manufacturer", ""), t.get("model", ""))) for tid, t in lib.items()])

    @staticmethod
    def _index(pairs: List[Tuple[str, str]], path: bool = False) -> Dict[str, Optional[str]]:
        out: Dict[str, Optional[str]] = {}
        for rid, name in pairs:
            k = _path_key(name) if path else norm(name)
            if not k:
                continue
            if k in out and out[k] != rid:
                out[k] = None
            else:
                out[k] = rid
        return out

    def _loc_index(self, locations: List[Dict[str, Any]]) -> Dict[str, Optional[str]]:
        pairs = [(loc["id"], loc["id"]) for loc in locations] + [(loc["id"], loc.get("name", "")) for loc in locations]
        pairs += [(loc["id"], shelf.location_path(locations, loc["id"])) for loc in locations]
        return self._index(pairs, path=True)

    @staticmethod
    def _picklist(name: str) -> Dict[str, Optional[str]]:
        out: Dict[str, Optional[str]] = {}
        for v in inventory_catalog.picklist(name):
            if v.get("retired"):
                continue
            out[norm(v["id"])] = v["id"]
            out.setdefault(norm(v.get("label", "")), v["id"])
        return out

    @staticmethod
    def _find(index: Dict[str, Optional[str]], text: str, what: str, path: bool = False) -> str:
        k = _path_key(text) if path else norm(text)
        if k not in index:
            raise CellError("unknown %s '%s'" % (what, text))
        if index[k] is None:
            raise CellError("more than one %s is called '%s'; use its id" % (what, text))
        return str(index[k])

    def value(self, f: Dict[str, Any], text: str, order: str) -> Any:
        kind = f["kind"]
        if kind in ("text", "id"):
            return text
        if kind == "date":
            return parse_date(text, order)
        if kind == "money":
            return parse_number(text, money=True)
        if kind == "number":
            return parse_number(text)
        if kind == "int":
            n = parse_number(text)
            if n != int(n):
                raise CellError("'%s' is not a whole number" % text)
            return int(n)
        if kind in ("category", "stock_category"):
            return self._find(self.cat, text, "category", path=True)
        if kind == "location":
            return self._find(self.loc, text, "location", path=True)
        if kind == "department":
            return self._find(self.dep, text, "department")
        if kind == "vendor":
            return self._find(self.ven, text, "vendor")
        if kind == "person":
            return self._find(self.person, text, "person")
        if kind == "funding":
            return self._find(self.fund, text, "funding source")
        if kind == "uom":
            return self._find(self.uom, text, "unit")
        if kind == "lifecycle":
            return self._find(self.life, text, "status")
        if kind == "condition":
            return self._find(self.cond, text, "condition")
        if kind == "template":
            return self._find(self.tpl, text, "library model")
        if kind == "location_kind":
            k = norm(text)
            if k not in shelf.LOCATION_KINDS:
                raise CellError("kind must be one of " + ", ".join(shelf.LOCATION_KINDS))
            return k
        if kind == "spec":
            return text
        raise CellError("cannot import %s" % f["label"])


# ------------------------------------------------------------------ uploads

def imports_dir() -> Path:
    return shelf_dir() / ".imports"


def _purge_old() -> None:
    root = imports_dir()
    if not root.is_dir():
        return
    cutoff = time.time() - TTL_SECONDS
    for d in root.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _read(kind: str, data: bytes) -> List[Dict[str, Any]]:
    try:
        if kind == "xlsx":
            return doc_import.read_xlsx(data, MAX_ROWS + 20, MAX_COLS)
        return [{"name": "Sheet 1", "rows": doc_import.read_csv(data, MAX_ROWS + 20, MAX_COLS)}]
    except llm_images.SendError as exc:
        raise IoError(exc.status, str(exc), exc.code) from None


def _kind(name: str, data: bytes) -> str:
    if data[:4] == b"PK\x03\x04":
        return "xlsx"
    if name.lower().endswith((".xls", ".numbers", ".ods")):
        raise IoError(415, "save the sheet as .xlsx or .csv first", "bad_file")
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise IoError(415, "not a CSV or XLSX file", "bad_file")
    return "csv"


def header_row(rows: List[List[str]], tree: Dict[str, Any]) -> int:
    best, at = 1, 0
    for i, row in enumerate(rows[:10]):
        score = max(len(suggest(e, row, tree)) for e in ENTITIES)
        if score > best:
            best, at = score, i
    return at


def _sheet_info(sheet: Dict[str, Any], tree: Dict[str, Any]) -> Dict[str, Any]:
    rows = sheet["rows"]
    hr = header_row(rows, tree)
    head = rows[hr] if rows else []
    body = rows[hr + 1:]
    ncols = max([len(head)] + [len(r) for r in body[:200]]) if rows else 0
    cols = []
    for i in range(ncols):
        samples = [r[i] for r in body[:50] if i < len(r) and r[i]][:3]
        cols.append({"index": i, "header": head[i] if i < len(head) else "", "samples": samples})
    sug = {e: suggest(e, head, tree) for e in ENTITIES}
    guess = max(ENTITIES, key=lambda e: (len(sug[e]), e == "assets"))
    return {"name": sheet["name"], "rows": len(body), "header_row": hr, "columns": cols, "suggest": sug, "entity": guess}


def inspect(raw: Any, author: str = "") -> Dict[str, Any]:
    """``{name, data}`` (base64) → the stored upload's id, sheets and suggested mappings."""
    if not isinstance(raw, dict):
        raise IoError(400, "expected {name, data}")
    name = re.sub(r"[\x00-\x1f/\\]+", "_", str(raw.get("name") or "import.csv"))[:120]
    try:
        data = llm_images.b64_bytes(raw.get("data"), MAX_BYTES, name)
    except llm_images.SendError as exc:
        raise IoError(exc.status, str(exc), "bad_file") from None
    kind = _kind(name, data)
    sheets = _read(kind, data)
    if not any(s["rows"] for s in sheets):
        raise IoError(422, "the file has no rows", "empty")
    tree = inventory_catalog.tree()
    infos = [_sheet_info(s, tree) for s in sheets]
    if any(i["rows"] > MAX_ROWS for i in infos):
        raise IoError(413, "at most %d rows per import; split the file" % MAX_ROWS, "too_many")
    _purge_old()
    iid = "im-" + secrets.token_hex(5)
    d = imports_dir() / iid
    d.mkdir(parents=True, exist_ok=True)
    (d / ("upload." + kind)).write_bytes(data)
    meta = {"id": iid, "name": name, "kind": kind, "by": author, "created": now()}
    _atomic_write_json(d / "meta.json", meta)
    return dict(meta, sheets=infos, fields={e: public_fields(e, tree) for e in ENTITIES}, modes=list(MODES))


def _load_upload(iid: str, author: str, admin: bool) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    if not IMPORT_RE.match(iid or ""):
        raise IoError(400, "id must be an im-… import id", "bad_value", {"field": "id"})
    d = imports_dir() / iid
    try:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        data = (d / ("upload." + meta["kind"])).read_bytes()
    except (OSError, ValueError, KeyError):
        raise IoError(404, "this import has expired; upload the file again", "not_found") from None
    if meta.get("by", "") != author and not admin:
        raise IoError(404, "this import has expired; upload the file again", "not_found")
    return meta, _read(meta["kind"], data)


# ------------------------------------------------------------------ runs

class Run:
    def __init__(self, entity: str, sheet: Dict[str, Any], hr: int, mapping: Dict[int, Dict[str, Any]], mode: str, order: str,
                 lk: Lookups, manage: bool = False) -> None:
        self.entity, self.mapping, self.mode, self.order, self.lk = entity, mapping, mode, order, lk
        self.manage = manage
        self.header = sheet["rows"][hr] if sheet["rows"] else []
        self.body = [(hr + 2 + n, r) for n, r in enumerate(sheet["rows"][hr + 1:])]
        self.results: List[Dict[str, Any]] = []

    def no_dispose(self, item: Dict[str, Any]) -> None:
        """Like the item routes: only a manager sets lifecycle ``disposed`` directly."""
        if item.get("lifecycle") == "disposed" and not self.manage:
            raise IoError(403, "disposing of an item needs a manager: send a disposal request", "forbidden")

    def column(self, i: int) -> str:
        """The sheet's own header for column ``i`` (else the field's label)."""
        h = self.header[i].strip() if i < len(self.header) else ""
        return h or self.mapping[i]["label"]

    def cells(self, row: List[str]) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
        vals: Dict[str, Any] = {}
        errs: List[Dict[str, str]] = []
        for i, f in self.mapping.items():
            text = row[i].strip() if i < len(row) else ""
            if not text:
                continue
            try:
                vals[f["key"]] = self.lk.value(f, text, self.order)
            except CellError as exc:
                errs.append({"field": self.column(i), "message": str(exc)})
        return vals, errs

    def add(self, n: int, row: List[str], action: str, label: str = "", rid: str = "", messages: Any = (), changes: Any = ()) -> None:
        ent: Dict[str, Any] = {"row": n, "action": action, "label": label}
        if rid:
            ent["id"] = rid
        if messages:
            ent["messages"] = list(messages)
        if changes:
            ent["changes"] = sorted(changes)
        ent["_cells"] = row
        self.results.append(ent)

    def error(self, n: int, row: List[str], label: str, exc: Exception) -> None:
        det = getattr(exc, "details", None) or {}
        fld = det.get("field") if isinstance(det, dict) else ""
        label_of = {f["key"]: self.column(i) for i, f in self.mapping.items()}
        self.add(n, row, "error", label, messages=[{"field": label_of.get(fld or "", fld or ""), "message": str(exc)}])


def _specs(vals: Dict[str, Any]) -> Dict[str, Any]:
    return {k[6:]: vals.pop(k) for k in [k for k in vals if k.startswith("specs.")]}


class _Identity:
    """Live items' asset tags, manufacturer + serial, hostnames and MACs → item id (shelf._identity_clash, indexed)."""

    def __init__(self, items: List[Dict[str, Any]]) -> None:
        self.keys: Dict[Tuple[str, str], str] = {}
        self.of: Dict[str, List[Tuple[str, str]]] = {}
        for it in items:
            if not it.get("archived"):
                self.put(it)

    @staticmethod
    def _keys(it: Dict[str, Any]) -> List[Tuple[str, str]]:
        out = []
        tag = str(it.get("asset_tag") or "").strip().lower()
        if tag:
            out.append(("asset_tag", tag))
        serial = str(it.get("serial") or "").strip().lower()
        if serial:
            out.append(("serial", str(it.get("manufacturer") or "").strip().lower() + "\x00" + serial))
        host = str(it.get("hostname") or "").strip().lower()
        if host:
            out.append(("hostname", host))
        out.extend(("macs", m) for m in it.get("macs") or [])
        return out

    def clash(self, it: Dict[str, Any]) -> Optional[Tuple[str, str]]:
        for k in self._keys(it):
            other = self.keys.get(k)
            if other and other != it.get("id"):
                return k[0], other
        return None

    def drop(self, iid: str) -> None:
        for k in self.of.pop(iid, []):
            if self.keys.get(k) == iid:
                del self.keys[k]

    def put(self, it: Dict[str, Any]) -> None:
        self.drop(it["id"])
        ks = self._keys(it)
        self.of[it["id"]] = ks
        for k in ks:
            self.keys.setdefault(k, it["id"])


_CLASH_WORDS = {"asset_tag": "asset tag", "serial": "serial", "hostname": "hostname", "macs": "MAC address"}


def _run_assets(run: Run, author: str, apply: bool, batch: str) -> None:
    with lock():
        data = copy.deepcopy(shelf.load())
        tree = run.lk.tree
        locs = [loc["id"] for loc in data["locations"]]
        by_id = {it["id"]: n for n, it in enumerate(data["items"])}
        by_tag = {str(it.get("asset_tag")).lower(): n for n, it in enumerate(data["items"]) if it.get("asset_tag") and not it.get("archived")}
        ident = _Identity(data["items"])
        taken = shelf._taken_tags(data["items"])
        ids = set(by_id)
        stamp = now()
        created: List[str] = []
        updated: List[Tuple[str, Dict[str, Any]]] = []
        for n, row in run.body:
            vals, errs = run.cells(row)
            label = str(vals.get("asset_tag") or vals.get("name") or vals.get("serial") or "")
            if errs:
                run.add(n, row, "error", label, messages=errs)
                continue
            if not vals:
                continue
            specs = _specs(vals)
            if specs:
                vals["specs"] = specs
            rid = vals.pop("id", "")
            at = by_id.get(rid) if rid else by_tag.get(str(vals.get("asset_tag") or "").lower())
            if rid and at is None:
                run.add(n, row, "error", label, messages=[{"field": "Fathom id", "message": "no asset has the id '%s'" % rid}])
                continue
            try:
                if at is not None:
                    cur = data["items"][at]
                    label = cur.get("asset_tag") or cur.get("name") or cur["id"]
                    if run.mode == "create":
                        run.add(n, row, "skip", label, cur["id"], [{"field": "", "message": "already in the inventory"}])
                        continue
                    item = shelf.clean_item({k: v for k, v in vals.items() if k not in shelf.READ_ONLY}, cur, locs)
                    item["id"] = cur["id"]
                    if cur.get("lifecycle") != "disposed":
                        run.no_dispose(item)
                    if cur.get("assignment") and int(item.get("quantity") or 1) != 1:
                        raise IoError(409, "check the unit in before turning it into a pool", "checked_out")
                    hit = ident.clash(item)
                    if hit:
                        raise IoError(409, "another item (%s) already has this %s" % (hit[1], _CLASH_WORDS[hit[0]]), "duplicate_unit", {"field": hit[0]})
                    changes = diff(cur, item)
                    if not changes:
                        run.add(n, row, "skip", label, cur["id"], [{"field": "", "message": "no change"}])
                        continue
                    item["updated"] = stamp
                    if author:
                        item["by"] = author
                    data["items"][at] = shelf._ordered(item)
                    ident.put(item)
                    if item.get("asset_tag"):
                        by_tag[str(item["asset_tag"]).lower()] = at
                    updated.append((item["id"], changes))
                    run.add(n, row, "update", label, item["id"], changes=changes)
                else:
                    if run.mode == "update":
                        run.add(n, row, "error", label, messages=[{"field": "Asset tag", "message": "no asset has this tag or id"}])
                        continue
                    body = shelf._from_template({k: v for k, v in vals.items() if k not in shelf.READ_ONLY})
                    item = shelf.clean_item(body, {}, locs)
                    run.no_dispose(item)
                    hit = ident.clash(dict(item, id=""))
                    if hit:
                        raise IoError(409, "another item (%s) already has this %s" % (hit[1], _CLASH_WORDS[hit[0]]), "duplicate_unit", {"field": hit[0]})
                    if shelf._wants_tag(vals, item):
                        item["asset_tag"] = shelf._next_tag(data, item, tree, taken)
                    else:
                        shelf._bump_sequences(data, str(item.get("asset_tag") or ""), tree)
                        if item.get("asset_tag"):
                            taken.add(str(item["asset_tag"]).lower())
                    item["id"] = shelf.new_item_id(ids)
                    ids.add(item["id"])
                    item["created"] = item["updated"] = stamp
                    if author:
                        item["by"] = author
                    if len(data["items"]) >= shelf.MAX_ITEMS:
                        raise IoError(409, "the shelf holds at most %d items" % shelf.MAX_ITEMS, "too_many")
                    data["items"].append(shelf._ordered(item))
                    at = len(data["items"]) - 1
                    by_id[item["id"]] = at
                    if item.get("asset_tag"):
                        by_tag[str(item["asset_tag"]).lower()] = at
                    ident.put(item)
                    created.append(item["id"])
                    run.add(n, row, "create", item.get("asset_tag") or item.get("name") or "", item["id"])
            except InventoryError as exc:
                run.error(n, row, label, exc)
        if apply and (created or updated):
            shelf._save(data)
            for iid in created:
                log_event(iid, "created", author, batch=batch, via="import")
            for iid, changes in updated:
                log_event(iid, "updated", author, changes=changes, batch=batch, via="import")


def _run_stock(run: Run, author: str, apply: bool, batch: str) -> None:
    with lock():
        rows = [copy.deepcopy(s) for s in stock._load()]
        by_id = {s["id"]: n for n, s in enumerate(rows)}
        by_sku = {str(s.get("sku")).lower(): n for n, s in enumerate(rows)}
        locs = [loc["id"] for loc in run.lk.locations]
        levels = stock.levels()
        stamp = now()
        created: List[str] = []
        updated: List[Tuple[str, Dict[str, Any]]] = []
        counts: List[Tuple[str, float, str, bool]] = []
        for n, row in run.body:
            vals, errs = run.cells(row)
            label = str(vals.get("sku") or vals.get("description") or "")
            if errs:
                run.add(n, row, "error", label, messages=errs)
                continue
            if not vals:
                continue
            rid = vals.pop("id", "")
            on_hand = vals.pop("on_hand", None)
            point, qty = vals.pop("reorder_point", None), vals.pop("reorder_qty", None)
            at = by_id.get(rid) if rid else by_sku.get(str(vals.get("sku") or "").lower())
            if rid and at is None:
                run.add(n, row, "error", label, messages=[{"field": "Fathom id", "message": "no stock item has the id '%s'" % rid}])
                continue
            try:
                base = rows[at] if at is not None else {}
                if point is not None or qty is not None:
                    rule = dict(base.get("reorder") or {})
                    if point is not None:
                        rule["point"] = point
                    if qty is not None:
                        rule["qty"] = qty
                    vals["reorder"] = rule
                if at is not None and run.mode == "create":
                    run.add(n, row, "skip", base.get("sku", ""), base["id"], [{"field": "", "message": "already in stock"}])
                    continue
                if at is None and run.mode == "update":
                    run.add(n, row, "error", label, messages=[{"field": "SKU", "message": "no stock item has this SKU or id"}])
                    continue
                item = stock.clean_item(vals, {k: v for k, v in base.items() if k not in ("updated", "by")})
                sid = base.get("id") or ""
                other = by_sku.get(str(item.get("sku") or "").lower())
                if other is not None and other != at:
                    raise IoError(409, "SKU %s is already %s" % (item["sku"], rows[other].get("description") or rows[other]["id"]), "exists", {"field": "sku"})
                loc = ""
                if on_hand is not None:
                    if on_hand < 0:
                        raise IoError(400, "on hand must not be negative", "bad_value", {"field": "on_hand"})
                    loc = str(item.get("default_location") or "")
                    if loc not in locs:
                        raise IoError(400, "on hand needs a location (Usually at)", "bad_value", {"field": "on_hand"})
                    if base.get("archived") or item.get("archived"):
                        raise IoError(409, "the stock item is archived", "archived", {"field": "on_hand"})
                if at is None:
                    if len(rows) >= stock.MAX_STOCK:
                        raise IoError(409, "at most %d stock items" % stock.MAX_STOCK, "too_many")
                    taken = set(by_id)
                    sid = "sk-" + secrets.token_hex(4)
                    while sid in taken:
                        sid = "sk-" + secrets.token_hex(4)
                    item = dict({"id": sid}, **item)
                    item["created"] = item["updated"] = stamp
                    if author:
                        item["by"] = author
                    rows.append(item)
                    at = len(rows) - 1
                    by_id[sid] = at
                    by_sku[str(item["sku"]).lower()] = at
                    created.append(sid)
                    action, changes = "create", {}
                else:
                    item = dict({"id": sid}, **{k: v for k, v in item.items() if k != "id"})
                    changes = diff(base, item)
                    if changes:
                        item["created"] = base.get("created")
                        item["updated"] = stamp
                        if author:
                            item["by"] = author
                        del by_sku[str(base.get("sku")).lower()]
                        by_sku[str(item["sku"]).lower()] = at
                        rows[at] = item
                        updated.append((sid, changes))
                    action = "update" if changes else "skip"
                if on_hand is not None:
                    have = float((levels.get(sid) or {}).get(loc, 0))
                    if round(on_hand - have, 3) != 0:
                        counts.append((sid, on_hand, loc, action == "create"))
                        changes = dict(changes, on_hand=[have, on_hand])
                        action = "update" if action == "skip" else action
                msgs = [{"field": "", "message": "no change"}] if action == "skip" else []
                run.add(n, row, action, item.get("sku", ""), sid, msgs, changes)
            except InventoryError as exc:
                run.error(n, row, label, exc)
        if apply and (created or updated or counts):
            stock._save(rows)
            for sid in created:
                log_event(sid, "created", author, entity="stock", note=rows[by_id[sid]]["sku"], batch=batch, via="import")
            for sid, changes in updated:
                log_event(sid, "updated", author, entity="stock", changes=changes, batch=batch, via="import")
            for sid, qty_, loc, new in counts:
                body: Dict[str, Any] = ({"type": "receive", "qty": qty_, "to": loc, "reason": "Imported"} if new and qty_ > 0
                                        else {"type": "adjust", "counted": qty_, "location": loc, "reason": "Imported count"})
                if new and qty_ <= 0:
                    continue
                stock.record(sid, body, author)


def _slug_id(name: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:56] or "location"
    lid, n = base, 2
    while lid in taken:
        lid, n = "%s-%d" % (base, n), n + 1
    return lid


def _run_locations(run: Run, author: str, apply: bool, batch: str) -> None:
    with lock():
        data = copy.deepcopy(shelf.load())
        out = data["locations"]
        by_id = {loc["id"]: loc for loc in out}
        by_name: Dict[str, Optional[str]] = {}
        for loc in out:
            k = norm(loc.get("name"))
            by_name[k] = None if k in by_name else loc["id"]
        pending: List[Tuple[int, List[str], Dict[str, Any], str]] = []
        for n, row in run.body:
            vals, errs = run.cells(row)
            label = str(vals.get("name") or vals.get("id") or "")
            if errs:
                run.add(n, row, "error", label, messages=errs)
                continue
            if not vals:
                continue
            lid = str(vals.get("id") or "")
            if lid and not shelf.LOCATION_ID_RE.match(lid):
                run.add(n, row, "error", label, messages=[{"field": "Location id", "message": "an id is letters, digits, dot, dash or underscore"}])
                continue
            hit = lid if lid in by_id else (by_name.get(norm(vals.get("name"))) if not lid and vals.get("name") else None)
            if hit is not None and run.mode == "create":
                run.add(n, row, "skip", label, hit, [{"field": "", "message": "already a location"}])
                continue
            if hit is None and run.mode == "update":
                run.add(n, row, "error", label, messages=[{"field": "Location id", "message": "no location has this id or name"}])
                continue
            if hit is None:
                if not vals.get("name") and not lid:
                    run.add(n, row, "error", label, messages=[{"field": "Name", "message": "a location needs a name"}])
                    continue
                lid = lid or _slug_id(str(vals["name"]), set(by_id))
                ent = {"id": lid, "name": str(vals.get("name") or lid)[:120]}
                out.append(ent)
                by_id[lid] = ent
                by_name.setdefault(norm(ent["name"]), lid)
                action, before = "create", {}
            else:
                ent = by_id[hit]
                before = dict(ent)
                if vals.get("name"):
                    ent["name"] = str(vals["name"])[:120]
                action = "update"
            for k in ("kind", "notes"):
                if vals.get(k):
                    ent[k] = vals[k]
            pending.append((n, row, dict(vals, _before=before, _action=action), ent["id"]))
        for n, row, vals, lid in pending:
            ent = by_id[lid]
            if vals.get("parent"):
                p = str(vals["parent"])
                pid = p if p in by_id else by_name.get(norm(p))
                if pid is None:
                    pid = Lookups._index([(x["id"], shelf.location_path(out, x["id"])) for x in out], path=True).get(_path_key(p))
                if not pid or pid == lid:
                    run.add(n, row, "error", ent.get("name", lid), lid, [{"field": "Parent", "message": "unknown parent '%s'" % p}])
                    if vals["_action"] == "create":
                        out.remove(ent)
                        del by_id[lid]
                    else:
                        ent.clear()
                        ent.update(vals["_before"])
                    continue
                ent["parent"] = pid
            changes = diff(vals["_before"], ent) if vals["_action"] == "update" else {}
            if vals["_action"] == "update" and not changes:
                run.add(n, row, "skip", ent.get("name", lid), lid, [{"field": "", "message": "no change"}])
            else:
                run.add(n, row, vals["_action"], ent.get("name", lid), lid, changes=changes)
        try:
            clean = shelf.clean_locations(out, data["items"])
        except InventoryError as exc:
            for r in run.results:
                if r["action"] in ("create", "update"):
                    r["action"] = "error"
                    r["messages"] = [{"field": "", "message": str(exc)}]
            return
        if apply and any(r["action"] in ("create", "update") for r in run.results):
            data["locations"] = clean
            shelf._save(data)
            log_event("locations", "updated", author, entity="locations", batch=batch, via="import",
                      note="%d locations imported" % sum(1 for r in run.results if r["action"] in ("create", "update")))


def _run_models(run: Run, author: str, apply: bool, batch: str) -> None:
    lib = library.load_library(refresh=True)
    taken = set(lib) | {t["id"] for t in library.catalog_templates()}
    by_name = {norm("%s %s" % (t.get("manufacturer", ""), t.get("model", ""))): tid for tid, t in lib.items()}
    tree = run.lk.tree
    saves: List[Dict[str, Any]] = []
    for n, row in run.body:
        vals, errs = run.cells(row)
        label = " ".join(str(vals.get(k) or "") for k in ("manufacturer", "model")).strip() or str(vals.get("id") or "")
        if errs:
            run.add(n, row, "error", label, messages=errs)
            continue
        if not vals:
            continue
        specs = _specs(vals)
        tid = str(vals.pop("id", "") or "")
        hit = tid if tid in lib else by_name.get(norm("%s %s" % (vals.get("manufacturer", ""), vals.get("model", ""))))
        if hit is not None and (lib[hit].get("source") or "builtin") != "custom":
            run.add(n, row, "skip", label, hit, [{"field": "", "message": "a built-in library model; not changed"}])
            continue
        if hit is not None and run.mode == "create":
            run.add(n, row, "skip", label, hit, [{"field": "", "message": "already in the library"}])
            continue
        if hit is None and run.mode == "update":
            run.add(n, row, "error", label, messages=[{"field": "Library model", "message": "no custom model has this id or name"}])
            continue
        cur = copy.deepcopy(lib[hit]) if hit else {}
        t = {k: v for k, v in cur.items() if k in library._TEMPLATE_KEYS}
        t.update({k: v for k, v in vals.items()})
        if not hit:
            if not t.get("manufacturer") or not t.get("model"):
                run.add(n, row, "error", label, messages=[{"field": "Model", "message": "a model needs a manufacturer and a model"}])
                continue
            t["id"] = tid or model_lookup.template_id(str(t["manufacturer"]), str(t["model"]), taken)
            if tid and not library.ID_RE.match(tid):
                run.add(n, row, "error", label, messages=[{"field": "Library model", "message": "'%s' is not a valid id" % tid}])
                continue
        t.setdefault("ports", [])
        if not t.get("kind") or "category" in vals:
            t["kind"] = asset_types.default_kind(str(t.get("category") or ""), tree) if t.get("category") else (t.get("kind") or "other")
        if t["kind"] not in KINDS:
            t["kind"] = "other"
        if specs:
            try:
                t["specs"] = asset_types.clean_specs(str(t.get("category") or asset_types.category_for_kind(t["kind"])), specs, t.get("specs"), tree)
            except asset_types.SpecError as exc:
                run.add(n, row, "error", label, messages=[{"field": exc.key, "message": str(exc)}])
                continue
        problems = library.validate_template(t)
        if problems:
            run.add(n, row, "error", label, messages=[{"field": "", "message": p} for p in problems[:3]])
            continue
        changes = diff({k: v for k, v in cur.items() if k in library._TEMPLATE_KEYS}, t) if hit else {}
        if hit and not changes:
            run.add(n, row, "skip", label, hit, [{"field": "", "message": "no change"}])
            continue
        taken.add(t["id"])
        lib[t["id"]] = dict(t, source="custom")
        by_name[norm("%s %s" % (t["manufacturer"], t["model"]))] = t["id"]
        saves.append(t)
        run.add(n, row, "update" if hit else "create", label, t["id"], changes=changes)
    if apply:
        for t in saves:
            library.save_custom_template(t)


_RUNNERS: Dict[str, Callable[[Run, str, bool, str], None]] = {
    "assets": _run_assets, "stock": _run_stock, "locations": _run_locations, "models": _run_models,
}


def _mapping(entity: str, raw: Any, tree: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    if not isinstance(raw, dict) or not raw:
        raise IoError(400, "map at least one column to a field", "bad_value", {"field": "mapping"})
    by_key = {f["key"]: f for f in fields(entity, tree)}
    out: Dict[int, Dict[str, Any]] = {}
    seen = set()
    for col, key in raw.items():
        if key in (None, ""):
            continue
        try:
            i = int(col)
        except (TypeError, ValueError):
            raise IoError(400, "mapping keys are column numbers (0 = first)", "bad_value", {"field": "mapping"}) from None
        if not 0 <= i < MAX_COLS or key not in by_key:
            raise IoError(400, "unknown field '%s' for %s" % (key, entity), "bad_value", {"field": "mapping"})
        if key in seen:
            raise IoError(400, "%s is mapped to two columns" % by_key[key]["label"], "bad_value", {"field": "mapping"})
        seen.add(key)
        out[i] = by_key[key]
    if not out:
        raise IoError(400, "map at least one column to a field", "bad_value", {"field": "mapping"})
    return out


def _errors_csv(run: Run) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Row", "Problem"] + list(run.header))
    for r in run.results:
        if r["action"] != "error":
            continue
        problem = "; ".join(("%s: %s" % (m["field"], m["message"])) if m.get("field") else m["message"] for m in r.get("messages") or [])
        w.writerow([r["row"], problem] + [csv_safe(c) for c in r["_cells"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def run(raw: Any, author: str = "", admin: bool = False, apply: bool = False, can_models: bool = False,
        manage: bool = False) -> Dict[str, Any]:
    """Preview (``apply`` False) or apply ``{id, entity, sheet?, header_row?, mapping, mode?, date_order?}``."""
    if not isinstance(raw, dict):
        raise IoError(400, "expected an object")
    entity = str(raw.get("entity") or "")
    if entity not in ENTITIES:
        raise IoError(400, "entity must be one of " + ", ".join(ENTITIES), "bad_value", {"field": "entity"})
    if entity == "models" and not can_models:
        raise IoError(403, "importing library models needs the editor role", "forbidden")
    mode = str(raw.get("mode") or "upsert")
    if mode not in MODES:
        raise IoError(400, "mode must be one of " + ", ".join(MODES), "bad_value", {"field": "mode"})
    order = str(raw.get("date_order") or "mdy")
    if order not in ("mdy", "dmy"):
        raise IoError(400, "date_order must be mdy or dmy", "bad_value", {"field": "date_order"})
    meta, sheets = _load_upload(str(raw.get("id") or ""), author, admin)
    name = str(raw.get("sheet") or sheets[0]["name"])
    sheet = next((s for s in sheets if s["name"] == name), None)
    if sheet is None:
        raise IoError(400, "no sheet called '%s'" % name, "bad_value", {"field": "sheet"})
    tree = inventory_catalog.tree()
    hr = raw.get("header_row")
    hr = header_row(sheet["rows"], tree) if hr in (None, "") else hr
    if isinstance(hr, bool) or not isinstance(hr, int) or not 0 <= hr < max(1, len(sheet["rows"])):
        raise IoError(400, "header_row is the 0-based row of the column names", "bad_value", {"field": "header_row"})
    mapping = _mapping(entity, raw.get("mapping"), tree)
    r = Run(entity, sheet, hr, mapping, mode, order, Lookups(tree, shelf.snapshot()["locations"]), manage)
    batch = "im-" + meta["id"][3:]
    _RUNNERS[entity](r, author, apply, batch)
    counts = {a: sum(1 for x in r.results if x["action"] == a) for a in ("create", "update", "skip", "error")}
    d = imports_dir() / meta["id"]
    if d.is_dir():
        (d / "errors.csv").write_bytes(_errors_csv(r))
    rows = [{k: v for k, v in x.items() if k != "_cells"} for x in r.results]
    return {"id": meta["id"], "entity": entity, "sheet": name, "header_row": hr, "mode": mode, "applied": apply,
            "counts": counts, "rows": rows, "errors_csv": counts["error"] > 0}


def errors_csv(iid: str, author: str, admin: bool) -> bytes:
    _load_upload(iid, author, admin)
    try:
        return (imports_dir() / iid / "errors.csv").read_bytes()
    except OSError:
        raise IoError(404, "preview or apply the import first", "not_found") from None


# ------------------------------------------------------------------ export

def csv_safe(v: Any) -> str:
    """A cell that spreadsheet programs will not run as a formula."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not re.fullmatch(r"-?\d+(\.\d+)?", s) else s


def _money(v: Any) -> Any:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else ""


def export_assets(params: Dict[str, str], financial: bool) -> Tuple[List[str], List[List[Any]]]:
    data = shelf.snapshot()
    tree = inventory_catalog.tree()
    locs = data["locations"]
    items = shelf.query_rows(params, financial)
    deps = {r["id"]: r["name"] for r in inventory_catalog.records("departments")}
    vens = {r["id"]: r["name"] for r in inventory_catalog.records("vendors")}
    ppl = {p["id"]: p.get("name", "") for p in people.list_people(include_archived=True)}
    life = {v["id"]: v.get("label", v["id"]) for v in inventory_catalog.picklist("lifecycle")}
    cond = {v["id"]: v.get("label", v["id"]) for v in inventory_catalog.picklist("condition")}
    fund = {v["id"]: v.get("label", v["id"]) for v in inventory_catalog.picklist("funding_source")}
    cols: List[Tuple[str, Callable[[Dict[str, Any]], Any]]] = [
        ("Fathom id", lambda it: it["id"]),
        ("Asset tag", lambda it: it.get("asset_tag", "")),
        ("Name", lambda it: it.get("name", "")),
        ("Category", lambda it: (tree.get(asset_types.effective_category(it, tree)) or {}).get("path", "")),
        ("Manufacturer", lambda it: it.get("manufacturer", "")),
        ("Model", lambda it: it.get("model", "")),
        ("Library model", lambda it: it.get("template", "")),
        ("Serial", lambda it: it.get("serial", "")),
        ("Status", lambda it: life.get(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE, it.get("lifecycle", ""))),
        ("Condition", lambda it: cond.get(it.get("condition", ""), it.get("condition", ""))),
        ("Location", lambda it: shelf.location_path(locs, it.get("location", "")) or it.get("location", "")),
        ("Department", lambda it: deps.get(it.get("department", ""), it.get("department", ""))),
        ("Assigned to", lambda it: ppl.get(it.get("assigned_person", ""), it.get("assigned_person", ""))),
        ("Owner", lambda it: it.get("owner", "")),
        ("Checked out to", lambda it: (it.get("assignment") or {}).get("to", "")),
        ("Due", lambda it: (it.get("assignment") or {}).get("due", "")),
        ("Hostname", lambda it: it.get("hostname", "")),
        ("IP address", lambda it: it.get("ip", "")),
        ("MAC addresses", lambda it: " ".join(it.get("macs") or [])),
        ("Purchase date", lambda it: it.get("purchase_date", "")),
        ("Warranty until", lambda it: it.get("warranty_until", "")),
        ("In service", lambda it: it.get("in_service_date", "")),
        ("End of life", lambda it: it.get("eol_date", "")),
    ]
    if financial:
        cols += [
            ("Cost", lambda it: _money(it.get("cost"))),
            ("Replacement cost", lambda it: _money(it.get("replacement_cost"))),
            ("Currency", lambda it: it.get("currency", "")),
            ("Vendor", lambda it: vens.get(it.get("vendor_id", ""), it.get("vendor_id", "") or it.get("vendor", ""))),
            ("PO", lambda it: it.get("po", "")),
            ("Invoice", lambda it: it.get("invoice", "")),
            ("Funding source", lambda it: fund.get(it.get("funding_source", ""), it.get("funding_source", ""))),
        ]
    cols += [("Quantity", lambda it: int(it.get("quantity") or 1)), ("Notes", lambda it: it.get("notes", ""))]
    spec_keys: List[str] = []
    for it in items:
        for k in it.get("specs") or {}:
            if k not in spec_keys and (financial or k not in FINANCIAL):
                spec_keys.append(k)
    labels = {f["key"][6:]: f["label"] for f in fields("assets", tree) if f["key"].startswith("specs.")}
    header = [c[0] for c in cols] + [labels.get(k, k) for k in spec_keys]
    rows = []
    for it in items:
        sp = it.get("specs") or {}
        rows.append([fn(it) for _, fn in cols] + [", ".join(map(str, sp[k])) if isinstance(sp.get(k), list) else sp.get(k, "") for k in spec_keys])
    return header, rows


def export_stock(financial: bool, archived: bool) -> Tuple[List[str], List[List[Any]]]:
    locs = shelf.snapshot()["locations"]
    tree = inventory_catalog.tree()
    vens = {r["id"]: r["name"] for r in inventory_catalog.records("vendors")}
    lv = stock.levels()
    header = ["Fathom id", "SKU", "Description", "Manufacturer", "Manufacturer part number", "Category", "Unit", "On hand", "Low",
              "Usually at", "Reorder at", "Reorder quantity"] + (["Vendor", "Last unit cost"] if financial else []) + ["Lead time (days)", "Notes"]
    rows = []
    for s in sorted(stock._load(), key=lambda x: str(x.get("sku") or "").lower()):
        if s.get("archived") and not archived:
            continue
        v = stock.item_view(s, lv.get(s["id"], {}))
        r = v.get("reorder") or {}
        row = [s["id"], s.get("sku", ""), s.get("description", ""), s.get("manufacturer", ""), s.get("mfr_part_number", ""),
               (tree.get(s.get("category", "")) or {}).get("path", ""), s.get("uom", "each"), v.get("on_hand", 0), "Low" if v.get("low") else "",
               shelf.location_path(locs, s.get("default_location", "")) or s.get("default_location", ""),
               r.get("point", ""), r.get("qty", "")]
        if financial:
            row += [vens.get(s.get("vendor_id", ""), s.get("vendor_id", "")), _money(s.get("last_unit_cost"))]
        row += [s.get("lead_time_days", "") if s.get("lead_time_days") is not None else "", s.get("notes", "")]
        rows.append(row)
    return header, rows


def export_people(archived: bool) -> Tuple[List[str], List[List[Any]]]:
    deps = {r["id"]: r["name"] for r in inventory_catalog.records("departments")}
    header = ["Fathom id", "Name", "Email", "Phone", "Department", "Login", "Notes", "Archived"]
    rows = [[p["id"], p.get("name", ""), p.get("email", ""), p.get("phone", ""), deps.get(p.get("department", ""), p.get("department", "")),
             p.get("username", ""), p.get("notes", ""), "yes" if p.get("archived") else ""] for p in people.list_people(include_archived=archived)]
    return header, rows


def export_locations() -> Tuple[List[str], List[List[Any]]]:
    locs = shelf.snapshot()["locations"]
    names = {loc["id"]: loc.get("name", "") for loc in locs}
    header = ["Location id", "Name", "Parent", "Kind", "Path", "Notes"]
    rows = [[loc["id"], loc.get("name", ""), names.get(loc.get("parent", ""), ""), loc.get("kind", ""), shelf.location_path(locs, loc["id"]),
             loc.get("notes", "")] for loc in locs]
    return header, rows


def export(entity: str, params: Dict[str, str], financial: bool) -> Tuple[List[str], List[List[Any]]]:
    archived = str(params.get("archived") or "") in ("1", "true")
    if entity == "assets":
        return export_assets(params, financial)
    if entity == "stock":
        return export_stock(financial, archived)
    if entity == "people":
        return export_people(archived)
    if entity == "locations":
        return export_locations()
    raise IoError(404, "nothing to export called '%s'" % entity, "not_found")


def csv_bytes(header: List[str], rows: List[List[Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([csv_safe(c) for c in r])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
