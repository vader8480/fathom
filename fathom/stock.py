"""Stock: quantity-tracked consumables and bulk goods (SPEC FR-AIM-40..45, §4.18).

``<data>/inventory/stock.json`` = ``{"items": [StockItem]}`` holds the definitions (SKU, unit, reorder
rules, vendor); ``<data>/inventory/stock-ledger.jsonl`` is the append-only ledger, one transaction per
line. Levels per location are never stored: they are the ledger replayed. A mistake is undone by a
reversing transaction (``reverses``), never by editing a line.

Transaction types and their effect on a location's on-hand quantity (``qty`` is always positive):
``receive`` +to, ``issue`` -from, ``transfer`` -from +to, ``write_off`` -from, ``adjust`` +delta at
``location`` (signed; a count is stored as the difference). A reversal repeats the original's fields
with ``reverses`` set and applies the opposite sign.
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import threading
from typing import Any, Dict, List, Optional, Tuple

from . import inventory_catalog, people, shelf
from .inventory_store import InventoryError, diff, lock, log_event, now, read_cached, shelf_dir, text_value
from .project import _atomic_write_json

STOCK_RE = re.compile(r"^sk-[a-z0-9]{8}$")
TX_RE = re.compile(r"^tx-[a-z0-9]{10}$")
TX_TYPES = ("receive", "issue", "transfer", "write_off", "adjust")
MAX_STOCK = 20000
MAX_QTY = 10 ** 9
TEXT = {"sku": 64, "description": 200, "manufacturer": 120, "mfr_part_number": 120, "notes": 2000}
REQUIRED = ("sku", "description")
READ_ONLY = ("id", "created", "updated", "by")
_ORDER = ("id", "sku", "description", "manufacturer", "mfr_part_number", "category", "uom", "default_location", "reorder",
          "vendor_id", "last_unit_cost", "lead_time_days", "compatible_models", "notes", "archived", "created", "updated", "by")


def stock_path():
    return shelf_dir() / "stock.json"


def ledger_path():
    return shelf_dir() / "stock-ledger.jsonl"


# ------------------------------------------------------------------ numbers


def _num(v: Any, field: str, allow_zero: bool = False, signed: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise InventoryError(400, f"{field} must be a number", "bad_type", {"field": field})
    try:
        x = round(float(v), 3)
    except ValueError:
        raise InventoryError(400, f"{field} must be a number", "bad_type", {"field": field})
    if x != x or abs(x) > MAX_QTY:
        raise InventoryError(400, f"{field} is out of range", "bad_value", {"field": field})
    if (x < 0 and not signed) or (x == 0 and not allow_zero):
        raise InventoryError(400, f"{field} must be {'non-zero' if signed else 'more than 0' if not allow_zero else '0 or more'}",
                             "bad_value", {"field": field})
    return x


def _tidy(x: float) -> Any:
    x = round(x, 3)
    return int(x) if x == int(x) else x


# ------------------------------------------------------------------ items


def _load() -> List[Dict[str, Any]]:
    data = read_cached(stock_path())
    rows = data.get("items") if isinstance(data, dict) else None
    return [s for s in rows or [] if isinstance(s, dict) and STOCK_RE.match(str(s.get("id") or ""))]


def _save(rows: List[Dict[str, Any]]) -> None:
    _atomic_write_json(stock_path(), {"version": 1, "items": rows})


def _location_ids() -> List[str]:
    return [loc["id"] for loc in shelf.snapshot()["locations"]]


def _clean_reorder(raw: Any, locs: List[str]) -> Dict[str, Any]:
    if raw in (None, "", {}):
        return {}
    if not isinstance(raw, dict):
        raise InventoryError(400, "reorder must be an object", "bad_type", {"field": "reorder"})
    out: Dict[str, Any] = {}
    for k in ("point", "qty"):
        if raw.get(k) not in (None, ""):
            out[k] = _tidy(_num(raw[k], "reorder." + k, allow_zero=True))
    per = raw.get("locations")
    if per not in (None, {}):
        if not isinstance(per, dict):
            raise InventoryError(400, "reorder.locations must be an object", "bad_type", {"field": "reorder.locations"})
        rows = {}
        for loc, v in per.items():
            if loc not in locs:
                raise InventoryError(400, f"unknown location '{loc}'", "bad_ref", {"field": "reorder.locations"})
            if not isinstance(v, dict):
                raise InventoryError(400, "each location rule must be an object", "bad_type", {"field": "reorder.locations"})
            rule = {k: _tidy(_num(v[k], "reorder.locations." + k, allow_zero=True)) for k in ("point", "qty") if v.get(k) not in (None, "")}
            if rule:
                rows[loc] = rule
        if rows:
            out["locations"] = rows
    return out


def clean_item(raw: Any, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``base`` (a stored stock item or {}) patched with ``raw``; InventoryError 400 on a bad value."""
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected a stock item object")
    out = copy.deepcopy(base or {})
    for key, cap in TEXT.items():
        if key in raw:
            out[key] = text_value(raw, key, cap, required=key in REQUIRED)
    locs = _location_ids()
    if "category" in raw:
        cat = str(raw.get("category") or "")
        node = inventory_catalog.tree().get(cat)
        if cat and node is None:
            raise InventoryError(400, f"unknown category '{cat}'", "bad_enum", {"field": "category"})
        if node is not None and node["tracking"] != "stock":
            raise InventoryError(400, f"{node['path']} is tracked as assets, not as stock", "asset_category", {"field": "category"})
        out["category"] = cat
    if "uom" in raw:
        uom = str(raw.get("uom") or "each")
        live = {v["id"] for v in inventory_catalog.picklist("unit_of_measure") if not v.get("retired")}
        if uom not in live and uom != (base or {}).get("uom"):
            raise InventoryError(400, f"unknown unit '{uom}'", "bad_enum", {"field": "uom"})
        out["uom"] = uom
    if "default_location" in raw:
        loc = str(raw.get("default_location") or "")
        if loc and loc not in locs:
            raise InventoryError(400, f"unknown location '{loc}'", "bad_ref", {"field": "default_location"})
        out["default_location"] = loc
    if "vendor_id" in raw:
        vid = str(raw.get("vendor_id") or "")
        if vid and vid not in {v["id"] for v in inventory_catalog.records("vendors")}:
            raise InventoryError(400, f"unknown vendor '{vid}'", "bad_ref", {"field": "vendor_id"})
        out["vendor_id"] = vid
    if "reorder" in raw:
        out["reorder"] = _clean_reorder(raw.get("reorder"), locs)
    if "last_unit_cost" in raw:
        v = raw.get("last_unit_cost")
        out["last_unit_cost"] = None if v in (None, "") else _tidy(_num(v, "last_unit_cost", allow_zero=True))
    if "lead_time_days" in raw:
        v = raw.get("lead_time_days")
        out["lead_time_days"] = None if v in (None, "") else int(_num(v, "lead_time_days", allow_zero=True))
    if "compatible_models" in raw:
        v = raw.get("compatible_models") or []
        if not isinstance(v, list) or not all(isinstance(x, str) and 0 < len(x) <= 128 for x in v):
            raise InventoryError(400, "compatible_models must be a list of model ids", "bad_type", {"field": "compatible_models"})
        out["compatible_models"] = sorted(set(v))[:200]
    if "archived" in raw:
        out["archived"] = bool(raw.get("archived"))
    for k in REQUIRED:
        if not out.get(k):
            raise InventoryError(400, f"{k} is required", "bad_value", {"field": k})
    out.setdefault("uom", "each")
    rank = {k: n for n, k in enumerate(_ORDER)}
    return {k: out[k] for k in sorted(out, key=lambda k: (rank.get(k, len(rank)), k)) if not _empty(out[k])}


def _empty(v: Any) -> bool:
    return v is None or v is False or (isinstance(v, (str, list, dict)) and not v)


def _sku_clash(rows: List[Dict[str, Any]], item: Dict[str, Any]) -> None:
    sku = str(item.get("sku") or "").lower()
    other = next((r for r in rows if r["id"] != item.get("id") and str(r.get("sku") or "").lower() == sku), None)
    if other is not None:
        raise InventoryError(409, f"SKU {item['sku']} is already {other.get('description') or other['id']}", "exists", {"id": other["id"]})


def get_item(stock_id: str) -> Optional[Dict[str, Any]]:
    return next((copy.deepcopy(s) for s in _load() if s["id"] == stock_id), None)


def _find(rows: List[Dict[str, Any]], stock_id: str) -> int:
    for n, s in enumerate(rows):
        if s["id"] == stock_id:
            return n
    raise InventoryError(404, "no such stock item", "not_found")


def create_item(raw: Any, author: str = "") -> Dict[str, Any]:
    with lock():
        rows = [copy.deepcopy(s) for s in _load()]
        if len(rows) >= MAX_STOCK:
            raise InventoryError(409, f"at most {MAX_STOCK} stock items", "too_many")
        body = {k: v for k, v in (raw or {}).items() if k not in READ_ONLY} if isinstance(raw, dict) else raw
        item = clean_item(body, {})
        taken = {s["id"] for s in rows}
        sid = "sk-" + secrets.token_hex(4)
        while sid in taken:
            sid = "sk-" + secrets.token_hex(4)
        item = dict({"id": sid}, **item)
        _sku_clash(rows, item)
        item["created"] = item["updated"] = now()
        if author:
            item["by"] = author
        rows.append(item)
        _save(rows)
        log_event(sid, "created", author, entity="stock", note=item["sku"])
        return copy.deepcopy(item)


def update_item(stock_id: str, raw: Any, author: str = "") -> Dict[str, Any]:
    with lock():
        rows = [copy.deepcopy(s) for s in _load()]
        n = _find(rows, stock_id)
        cur = rows[n]
        body = {k: v for k, v in (raw or {}).items() if k not in READ_ONLY} if isinstance(raw, dict) else raw
        item = clean_item(body, {k: v for k, v in cur.items() if k not in ("updated", "by")})
        item = dict({"id": stock_id}, **{k: v for k, v in item.items() if k != "id"})
        _sku_clash(rows, item)
        changes = diff(cur, item)
        if not changes:
            return cur
        item["created"] = cur.get("created")
        item["updated"] = now()
        if author:
            item["by"] = author
        rows[n] = item
        _save(rows)
        log_event(stock_id, "updated", author, entity="stock", changes=changes)
        return copy.deepcopy(item)


def delete_item(stock_id: str, author: str = "") -> None:
    """Delete for good; 409 ``in_use`` once it has any ledger line (archive it instead)."""
    with lock():
        rows = [copy.deepcopy(s) for s in _load()]
        n = _find(rows, stock_id)
        if any(tx.get("item") == stock_id for tx in ledger()):
            raise InventoryError(409, "this stock item has transactions; archive it instead", "in_use")
        sku = rows[n].get("sku", "")
        del rows[n]
        _save(rows)
        log_event(stock_id, "purged", author, entity="stock", note=sku)


# ------------------------------------------------------------------ ledger

_LEDGER_LOCK = threading.Lock()
_LEDGER_CACHE: Dict[str, Tuple[Tuple[int, int, int], List[Dict[str, Any]]]] = {}


def ledger() -> List[Dict[str, Any]]:
    """Every transaction, oldest first (cached on the file's inode, mtime and size; do not mutate)."""
    path = ledger_path()
    try:
        st = path.stat()
    except OSError:
        return []
    stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
    with _LEDGER_LOCK:
        hit = _LEDGER_CACHE.get(str(path))
    if hit is not None and hit[0] == stamp:
        return hit[1]
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                tx = json.loads(line)
            except ValueError:
                continue
            if isinstance(tx, dict) and TX_RE.match(str(tx.get("id") or "")) and tx.get("type") in TX_TYPES:
                rows.append(tx)
    with _LEDGER_LOCK:
        _LEDGER_CACHE[str(path)] = (stamp, rows)
    return rows


def _effects(tx: Dict[str, Any]) -> List[Tuple[str, float]]:
    t, q = tx["type"], float(tx.get("qty") or 0)
    if t == "receive":
        out = [(tx["to"], q)]
    elif t in ("issue", "write_off"):
        out = [(tx["from"], -q)]
    elif t == "transfer":
        out = [(tx["from"], -q), (tx["to"], q)]
    else:
        out = [(tx["location"], float(tx.get("delta") or 0))]
    return [(loc, -d) for loc, d in out] if tx.get("reverses") else out


def levels(stock_id: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """``{stock id: {location: on-hand}}`` from the ledger (locations at zero are left out)."""
    acc: Dict[str, Dict[str, float]] = {}
    for tx in ledger():
        if stock_id is not None and tx.get("item") != stock_id:
            continue
        per = acc.setdefault(tx["item"], {})
        for loc, d in _effects(tx):
            per[loc] = per.get(loc, 0.0) + d
    return {sid: {loc: _tidy(q) for loc, q in per.items() if round(q, 3) != 0} for sid, per in acc.items()}


def _append(tx: Dict[str, Any]) -> None:
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(tx, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def _loc(raw: Dict[str, Any], key: str, locs: List[str], default: str = "") -> str:
    v = str(raw.get(key) or default or "")
    if not v:
        raise InventoryError(400, f"{key} is required", "bad_value", {"field": key})
    if v not in locs:
        raise InventoryError(400, f"unknown location '{v}'", "bad_ref", {"field": key})
    return v


def _ref(raw: Dict[str, Any]) -> Dict[str, str]:
    r = raw.get("ref")
    if r in (None, ""):
        return {}
    if not isinstance(r, dict):
        raise InventoryError(400, "ref must be an object", "bad_type", {"field": "ref"})
    return {k: text_value(r, k, 120, field="ref." + k) for k in ("po", "event", "maintenance", "kit") if text_value(r, k, 120, field="ref." + k)}


def _issued_to(raw: Dict[str, Any]) -> Dict[str, str]:
    r = raw.get("issued_to")
    if r in (None, ""):
        return {}
    if isinstance(r, str):
        r = {"text": r}
    if not isinstance(r, dict):
        raise InventoryError(400, "issued_to must be an object", "bad_type", {"field": "issued_to"})
    out = {}
    pid = str(r.get("person") or "")
    if pid:
        p = people.get_person(pid)
        if p is None:
            raise InventoryError(400, f"unknown person '{pid}'", "bad_ref", {"field": "issued_to.person"})
        out["person"] = pid
        out["text"] = text_value(r, "text", 120, field="issued_to.text") or p.get("name", "")
    else:
        text = text_value(r, "text", 120, field="issued_to.text")
        if text:
            out["text"] = text
    return out


def _build(item: Dict[str, Any], raw: Dict[str, Any], locs: List[str], financial: bool) -> Dict[str, Any]:
    t = raw.get("type")
    if t not in TX_TYPES:
        raise InventoryError(400, "type must be one of " + ", ".join(TX_TYPES), "bad_enum", {"field": "type"})
    tx: Dict[str, Any] = {"type": t}
    reason = text_value(raw, "reason", 500)
    if t == "adjust":
        tx["location"] = _loc(raw, "location", locs, item.get("default_location", ""))
        has_delta, has_count = raw.get("delta") not in (None, ""), raw.get("counted") not in (None, "")
        if has_delta == has_count:
            raise InventoryError(400, "give either delta or counted", "bad_value", {"field": "delta"})
        if has_count:
            counted = _num(raw["counted"], "counted", allow_zero=True)
            delta = round(counted - float(levels(item["id"]).get(item["id"], {}).get(tx["location"], 0)), 3)
            if delta == 0:
                raise InventoryError(409, "the count matches what is on hand", "no_change")
            tx["counted"] = _tidy(counted)
        else:
            delta = _num(raw["delta"], "delta", signed=True)
        tx["delta"] = _tidy(delta)
    else:
        tx["qty"] = _tidy(_num(raw.get("qty"), "qty"))
        if t in ("issue", "transfer", "write_off"):
            tx["from"] = _loc(raw, "from", locs, item.get("default_location", ""))
        if t in ("receive", "transfer"):
            tx["to"] = _loc(raw, "to", locs, item.get("default_location", "") if t == "receive" else "")
        if t == "transfer" and tx["from"] == tx["to"]:
            raise InventoryError(400, "from and to must differ", "bad_value", {"field": "to"})
    if t in ("write_off", "adjust") and not reason:
        raise InventoryError(400, "a reason is required", "bad_value", {"field": "reason"})
    if reason:
        tx["reason"] = reason
    ref = _ref(raw)
    if ref:
        tx["ref"] = ref
    if t == "issue":
        who = _issued_to(raw)
        if who:
            tx["issued_to"] = who
    if t == "receive" and raw.get("unit_cost") not in (None, ""):
        if not financial:
            raise InventoryError(403, "needs the inventory financial permission to record a cost", "forbidden")
        tx["unit_cost"] = _tidy(_num(raw["unit_cost"], "unit_cost", allow_zero=True))
    return tx


def _new_tx_id() -> str:
    return "tx-" + secrets.token_hex(5)


def record(stock_id: str, raw: Any, author: str = "", financial: bool = False) -> Dict[str, Any]:
    """Append one transaction (or, with ``reverses``, the reversal of an earlier one) and return it with the
    item's new levels. 409 ``insufficient_stock`` when a location would go below zero."""
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected a transaction object")
    with lock():
        rows = _load()
        item = next((s for s in rows if s["id"] == stock_id), None)
        if item is None:
            raise InventoryError(404, "no such stock item", "not_found")
        if item.get("archived"):
            raise InventoryError(409, "the stock item is archived", "archived")
        rev = str(raw.get("reverses") or "")
        if rev:
            orig = next((t for t in ledger() if t["id"] == rev and t.get("item") == stock_id), None)
            if orig is None:
                raise InventoryError(404, "no such transaction on this item", "not_found")
            if orig.get("reverses"):
                raise InventoryError(409, "a reversal cannot be reversed; record a new transaction", "bad_value")
            if any(t.get("reverses") == rev for t in ledger()):
                raise InventoryError(409, "that transaction is already reversed", "already_reversed")
            tx = {k: copy.deepcopy(v) for k, v in orig.items() if k in ("type", "qty", "from", "to", "location", "delta")}
            tx["reverses"] = rev
            reason = text_value(raw, "reason", 500)
            if reason:
                tx["reason"] = reason
        else:
            tx = _build(item, raw, _location_ids(), financial)
        cur = levels(stock_id).get(stock_id, {})
        for loc, d in _effects(dict(tx, item=stock_id)):
            after = round(float(cur.get(loc, 0)) + d, 3)
            if after < 0:
                raise InventoryError(409, f"only {_tidy(float(cur.get(loc, 0)))} {item.get('uom', 'each')} on hand at {loc}",
                                     "insufficient_stock", {"location": loc, "on_hand": _tidy(float(cur.get(loc, 0)))})
            cur = dict(cur, **{loc: after})
        taken = {t["id"] for t in ledger()}
        tid = _new_tx_id()
        while tid in taken:
            tid = _new_tx_id()
        tx = dict({"id": tid, "at": now(), "item": stock_id}, **tx)
        if author:
            tx["by"] = author
        _append(tx)
        if tx["type"] == "receive" and "unit_cost" in tx and not rev:
            update_item(stock_id, {"last_unit_cost": tx["unit_cost"]}, author)
        return {"tx": tx, "levels": levels(stock_id).get(stock_id, {})}


def item_ledger(stock_id: str, limit: int = 500) -> List[Dict[str, Any]]:
    """The item's transactions, newest first; ``reversed_by`` marks the ones a later line undid."""
    rows = [t for t in ledger() if t.get("item") == stock_id]
    undone = {t["reverses"]: t["id"] for t in rows if t.get("reverses")}
    out = []
    for t in reversed(rows[-limit:] if limit else rows):
        ent = copy.deepcopy(t)
        if t["id"] in undone:
            ent["reversed_by"] = undone[t["id"]]
        out.append(ent)
    return out


# ------------------------------------------------------------------ views


def _reorder_rule(item: Dict[str, Any], loc: Optional[str] = None) -> Dict[str, Any]:
    r = item.get("reorder") or {}
    if loc is None:
        return {k: r[k] for k in ("point", "qty") if k in r}
    per = (r.get("locations") or {}).get(loc) or {}
    return {k: per[k] for k in ("point", "qty") if k in per}


def status(item: Dict[str, Any], lv: Dict[str, Any]) -> Dict[str, Any]:
    """``{on_hand, low, low_at: [{location, on_hand, point, qty}]}``: low when total on hand is at or below the
    reorder point, or a location with its own point is at or below it."""
    total = round(sum(float(v) for v in lv.values()), 3)
    rule = _reorder_rule(item)
    low_at = []
    for loc in sorted((item.get("reorder") or {}).get("locations") or {}):
        r = _reorder_rule(item, loc)
        if "point" in r and float(lv.get(loc, 0)) <= float(r["point"]):
            low_at.append({"location": loc, "on_hand": _tidy(float(lv.get(loc, 0))), "point": r["point"], "qty": r.get("qty")})
    low_total = "point" in rule and total <= float(rule["point"])
    return {"on_hand": _tidy(total), "low": bool(low_total or low_at), "low_total": low_total, "low_at": low_at}


def item_view(item: Dict[str, Any], lv: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if lv is None:
        lv = levels(item["id"]).get(item["id"], {})
    out = copy.deepcopy(item)
    out["levels"] = dict(lv)
    out.update(status(item, lv))
    return out


def list_items(include_archived: bool = False) -> List[Dict[str, Any]]:
    lv = levels()
    rows = [item_view(s, lv.get(s["id"], {})) for s in _load() if include_archived or not s.get("archived")]
    return sorted(rows, key=lambda s: (str(s.get("sku") or "").lower(), s["id"]))


def low_count() -> int:
    return sum(1 for s in list_items() if s["low"])


def reorder_report() -> Dict[str, Any]:
    """Low items grouped by vendor: ``{vendors: [{vendor_id, vendor, items: [{id, sku, description, uom,
    on_hand, point, order_qty, last_unit_cost, lead_time_days, low_at}]}]}`` (no vendor last)."""
    names = {v["id"]: v.get("name", "") for v in inventory_catalog.records("vendors")}
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for s in list_items():
        if not s["low"]:
            continue
        rule = _reorder_rule(s)
        need = rule.get("qty")
        if need is None:
            need = sum(float(r.get("qty") or 0) for r in s["low_at"]) or None
        row = {"id": s["id"], "sku": s["sku"], "description": s["description"], "uom": s.get("uom", "each"), "on_hand": s["on_hand"],
               "point": rule.get("point"), "order_qty": _tidy(float(need)) if need is not None else None,
               "last_unit_cost": s.get("last_unit_cost"), "lead_time_days": s.get("lead_time_days"), "low_at": s["low_at"]}
        groups.setdefault(s.get("vendor_id") or "", []).append(row)
    order = sorted(groups, key=lambda v: (v == "", names.get(v, v).lower()))
    return {"vendors": [{"vendor_id": v, "vendor": names.get(v, ""), "items": groups[v]} for v in order]}


def locations_holding(location_ids: List[str]) -> Dict[str, Any]:
    """``{location: [sku, …]}`` for the given locations that still hold stock."""
    want = set(location_ids)
    skus = {s["id"]: s.get("sku", s["id"]) for s in _load()}
    out: Dict[str, List[str]] = {}
    for sid, per in levels().items():
        for loc in per:
            if loc in want:
                out.setdefault(loc, []).append(skus.get(sid, sid))
    return out
