"""Maintenance records (SPEC FR-AIM-46, FR-AIM-50..52, §4.21): repairs, inspections, lamp changes and the
like, logged against a serialized asset.

``<data>/inventory/maintenance.jsonl`` is append-only, one record per line. A correction appends a new
version with ``supersedes`` naming the version it replaces; voiding appends ``{supersedes, void: true}``.
Views show the latest version of each chain and leave voided chains out.

A lamp change (type ``lamp_change``) on an asset whose category has a stock link field (``lamp_type``)
issues the lamp from stock in the same write (ledger ``ref.maintenance``) and resets ``specs.lamp_hours``
to 0. Voiding that record reverses the ledger line; the hours stay as they are.
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import asset_types, inventory_catalog, people, shelf, stock
from .inventory_store import InventoryError, lock, log_event, now, shelf_dir, text_value

MT_RE = re.compile(r"^mt-[a-z0-9]{8}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_COST = 10 ** 9
MAX_DOWNTIME = 3650
LAMP_FIELD = "lamp_type"
HOURS_FIELD = "lamp_hours"
# What a correction may change; the item, the lamp issue and the author stay with the chain.
EDITABLE = ("date", "type", "description", "vendor_id", "vendor", "cost", "downtime_days", "performed_by")
FINANCIAL_KEYS = ("cost", "vendor", "vendor_id")
_ORDER = ("id", "item", "date", "type", "description", "vendor_id", "vendor", "cost", "downtime_days", "performed_by", "lamp",
          "supersedes", "void", "reason", "at", "by")


def path():
    return shelf_dir() / "maintenance.jsonl"


_LOCK = threading.Lock()
_CACHE: Dict[str, Tuple[Tuple[int, int, int], List[Dict[str, Any]]]] = {}


def _all() -> List[Dict[str, Any]]:
    """Every stored version, oldest first (cached on the file's inode, mtime and size; do not mutate)."""
    p = path()
    try:
        st = p.stat()
    except OSError:
        return []
    stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
    with _LOCK:
        hit = _CACHE.get(str(p))
    if hit is not None and hit[0] == stamp:
        return hit[1]
    rows = []
    with open(p, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and MT_RE.match(str(rec.get("id") or "")):
                rows.append(rec)
    with _LOCK:
        _CACHE[str(p)] = (stamp, rows)
    return rows


def _append(rec: Dict[str, Any]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(str(p), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def _ordered(rec: Dict[str, Any]) -> Dict[str, Any]:
    rank = {k: n for n, k in enumerate(_ORDER)}
    return {k: rec[k] for k in sorted(rec, key=lambda k: (rank.get(k, len(rank)), k))}


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ------------------------------------------------------------------ reading


def current(item_id: str) -> List[Dict[str, Any]]:
    """The asset's live records (latest version of each chain, voided chains left out), newest date first.
    Each carries ``versions`` (how many times it was saved) and ``first`` (the id the chain started with)."""
    rows = [r for r in _all() if r.get("item") == item_id]
    replaced = {str(r.get("supersedes")) for r in rows if r.get("supersedes")}
    by_id = {r["id"]: r for r in rows}
    out = []
    for r in rows:
        if r["id"] in replaced or r.get("void"):
            continue
        first, n, cur = r["id"], 1, r
        while cur.get("supersedes") and cur["supersedes"] in by_id:
            cur = by_id[cur["supersedes"]]
            first, n = cur["id"], n + 1
        out.append(dict(copy.deepcopy(r), versions=n, first=first))
    out.sort(key=lambda r: (str(r.get("date") or ""), str(r.get("at") or "")), reverse=True)
    return out


def totals(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """``{count, cost, downtime_days, last: {type: date}}`` over live records (FR-AIM-52)."""
    cost = round(sum(float(r.get("cost") or 0) for r in rows), 2)
    last: Dict[str, str] = {}
    for r in rows:
        t, d = str(r.get("type") or ""), str(r.get("date") or "")
        if t and d > last.get(t, ""):
            last[t] = d
    return {"count": len(rows), "cost": int(cost) if cost == int(cost) else cost,
            "downtime_days": sum(int(r.get("downtime_days") or 0) for r in rows), "last": last}


def damage_note(item_id: str, rows: List[Dict[str, Any]]) -> Dict[str, str]:
    """The newest damage report not yet followed by a repair record while the asset is still in repair or
    damaged: ``{note, at}`` for prefilling **Log repair** (FR-AIM-31), else ``{}``."""
    it = shelf.get_item(item_id)
    if it is None or not (it.get("lifecycle") == "in_repair" or it.get("condition") == "broken"):
        return {}
    live = {r["id"] for r in rows if r.get("type") == "repair"}
    for ev in shelf.item_history(item_id, None):
        if ev.get("action") == "damage_reported":
            return {"note": str(ev.get("note") or ""), "at": str(ev.get("at") or "")}
        if ev.get("action") in ("maintenance_logged", "maintenance_corrected") and ev.get("maintenance") in live:
            return {}
    return {}


def view(item_id: str) -> Dict[str, Any]:
    if shelf.get_item(item_id) is None:
        raise InventoryError(404, "no such shelf item", "not_found")
    rows = current(item_id)
    lamp = lamp_link(shelf.get_item(item_id) or {})
    if lamp:
        sk = stock.get_item(lamp["stock"]) or {}
        lamp["sku"] = str(sk.get("sku") or "")
    return {"item": item_id, "records": rows, "totals": totals(rows), "damage": damage_note(item_id, rows), "lamp": lamp}


# ------------------------------------------------------------------ writing


def _number(raw: Dict[str, Any], key: str, cap: float, whole: bool = False) -> Optional[float]:
    v = raw.get(key)
    if v in (None, ""):
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise InventoryError(400, f"{key} must be a number", "bad_type", {"field": key})
    try:
        x = float(v)
    except ValueError:
        raise InventoryError(400, f"{key} must be a number", "bad_type", {"field": key})
    if x != x or x < 0 or x > cap or (whole and x != int(x)):
        raise InventoryError(400, f"{key} must be {'a whole number' if whole else 'a number'} from 0 to {int(cap)}", "bad_value", {"field": key})
    x = round(x, 2)
    return int(x) if x == int(x) else x


def _performed_by(raw: Any) -> Dict[str, str]:
    if raw in (None, ""):
        return {}
    if isinstance(raw, str):
        raw = {"text": raw}
    if not isinstance(raw, dict):
        raise InventoryError(400, "performed_by must be an object", "bad_type", {"field": "performed_by"})
    pid = str(raw.get("person") or "")
    text = text_value(raw, "text", 120, field="performed_by.text")
    if pid:
        p = people.get_person(pid)
        if p is None:
            raise InventoryError(400, f"unknown person '{pid}'", "bad_ref", {"field": "performed_by.person"})
        return {"person": pid, "text": text or str(p.get("name") or "")}
    return {"text": text} if text else {}


def _clean(raw: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    """``base`` (a stored version or {}) patched with ``raw``'s editable keys; InventoryError 400 on a bad value."""
    out = {k: copy.deepcopy(v) for k, v in base.items() if k in EDITABLE}
    if "date" in raw or "date" not in out:
        d = str(raw.get("date") or "").strip() or _today()
        if not DATE_RE.match(d):
            raise InventoryError(400, "date must be YYYY-MM-DD", "bad_date", {"field": "date"})
        out["date"] = d
    if "type" in raw or "type" not in out:
        t = str(raw.get("type") or "").strip()
        live = {v["id"] for v in inventory_catalog.picklist("maintenance_type") if not v.get("retired")}
        if t not in live and not (t and t == base.get("type")):
            raise InventoryError(400, f"unknown maintenance type '{t}'", "bad_enum", {"field": "type"})
        out["type"] = t
    if "description" in raw:
        out["description"] = text_value(raw, "description", 2000)
    if not out.get("description"):
        raise InventoryError(400, "say what was done", "bad_value", {"field": "description"})
    if "vendor_id" in raw:
        vid = str(raw.get("vendor_id") or "")
        if vid and vid not in {v["id"] for v in inventory_catalog.records("vendors")}:
            raise InventoryError(400, f"unknown vendor '{vid}'", "bad_ref", {"field": "vendor_id"})
        out["vendor_id"] = vid
    if "vendor" in raw:
        out["vendor"] = text_value(raw, "vendor", 120)
    if "cost" in raw:
        out["cost"] = _number(raw, "cost", MAX_COST)
    if "downtime_days" in raw:
        out["downtime_days"] = _number(raw, "downtime_days", MAX_DOWNTIME, whole=True)
    if "performed_by" in raw:
        out["performed_by"] = _performed_by(raw.get("performed_by"))
    return {k: v for k, v in out.items() if v not in (None, "", {})}


def lamp_link(item: Dict[str, Any]) -> Dict[str, Any]:
    """``{field, stock, hours}`` for an asset whose category links a lamp stock item (``lamp_type`` first, then any
    other stock link field with a value); ``{}`` when it has none."""
    tree = inventory_catalog.tree()
    fields = [f for f in asset_types.spec_fields(asset_types.effective_category(item, tree), tree)
              if f.get("type") == "link" and f.get("link") == "stock" and not f.get("retired")]
    specs = item.get("specs") or {}
    fields.sort(key=lambda f: f["key"] != LAMP_FIELD)
    for f in fields:
        if specs.get(f["key"]):
            return {"field": f["key"], "stock": str(specs[f["key"]]), "hours": specs.get(HOURS_FIELD)}
    return {}


def _has_hours(item: Dict[str, Any]) -> bool:
    tree = inventory_catalog.tree()
    return any(f["key"] == HOURS_FIELD and not f.get("retired")
               for f in asset_types.spec_fields(asset_types.effective_category(item, tree), tree))


def _new_id() -> str:
    taken = {r["id"] for r in _all()}
    rid = "mt-" + secrets.token_hex(4)
    while rid in taken:
        rid = "mt-" + secrets.token_hex(4)
    return rid


def _lamp_change(item: Dict[str, Any], rid: str, raw: Dict[str, Any], author: str) -> Dict[str, Any]:
    """Issue the linked lamp (unless ``issue_lamp`` is false) and reset the hours (unless ``reset_hours`` is false).
    Returns the record's ``lamp`` block. 409 ``insufficient_stock`` leaves nothing written."""
    link = lamp_link(item)
    opts = raw.get("lamp") if isinstance(raw.get("lamp"), dict) else {}
    out: Dict[str, Any] = {}
    if link and raw.get("issue_lamp") is not False:
        sk = stock.get_item(link["stock"])
        if sk is None:
            raise InventoryError(409, f"the linked lamp stock item {link['stock']} no longer exists; edit the asset's lamp",
                                 "bad_ref", {"field": "lamp"})
        loc = str(opts.get("location") or sk.get("default_location") or "")
        if not loc:
            raise InventoryError(400, f"say which location the {sk.get('sku', 'lamp')} comes from", "bad_value", {"field": "lamp.location"})
        qty = _number(opts, "qty", 100, whole=True) if opts.get("qty") not in (None, "") else 1
        if not qty:
            raise InventoryError(400, "qty must be at least 1", "bad_value", {"field": "lamp.qty"})
        res = stock.record(link["stock"], {"type": "issue", "qty": qty, "from": loc, "ref": {"maintenance": rid},
                                           "reason": "Lamp change"}, author)
        out = {"stock": link["stock"], "location": loc, "qty": qty, "tx": res["tx"]["id"]}
    if raw.get("reset_hours") is not False and _has_hours(item):
        before = (item.get("specs") or {}).get(HOURS_FIELD)
        if before is not None:
            out["hours_before"] = before
        if before not in (None, 0):
            shelf.update_item(item["id"], {"specs": {HOURS_FIELD: 0}}, author)
    return out


def _back_in_service(item: Dict[str, Any], raw: Dict[str, Any], author: str) -> None:
    """``back_in_service: true`` on a record: an asset in repair goes back to In stock and a damaged one to
    ``condition`` (default good)."""
    patch: Dict[str, Any] = {}
    if item.get("lifecycle") == "in_repair":
        patch["lifecycle"] = asset_types.DEFAULT_LIFECYCLE
    cond = str(raw.get("condition") or "").strip()
    if cond:
        patch["condition"] = cond
    elif item.get("condition") == "broken":
        patch["condition"] = "good"
    if patch:
        shelf.update_item(item["id"], patch, author)


def add(item_id: str, raw: Any, author: str = "") -> Dict[str, Any]:
    """Log a record, correct one (``supersedes``) or void one (``supersedes`` + ``void: true``). Returns the
    stored version."""
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected a maintenance record object")
    cond = str(raw.get("condition") or "").strip()
    if cond and cond not in {v["id"] for v in inventory_catalog.picklist("condition") if not v.get("retired")}:
        raise InventoryError(400, f"unknown condition '{cond}'", "bad_enum", {"field": "condition"})
    with lock():
        item = shelf.get_item(item_id)
        if item is None:
            raise InventoryError(404, "no such shelf item", "not_found")
        sup = str(raw.get("supersedes") or "")
        prev: Dict[str, Any] = {}
        if sup:
            prev = next((r for r in current(item_id) if r["id"] == sup), {})
            if not prev:
                if any(r["id"] == sup and r.get("item") == item_id for r in _all()):
                    raise InventoryError(409, "that record was already corrected or voided; reload and edit the latest version", "stale")
                raise InventoryError(404, "no such maintenance record on this item", "not_found")
        elif item.get("archived"):
            raise InventoryError(409, "this item is archived; restore it first", "archived")
        rid = _new_id()
        rec: Dict[str, Any] = {"id": rid, "item": item_id}
        if raw.get("void") is True:
            if not prev:
                raise InventoryError(400, "say which record to void (supersedes)", "bad_value", {"field": "supersedes"})
            reason = text_value(raw, "reason", 500)
            rec.update({k: prev[k] for k in ("date", "type") if k in prev})
            rec.update(supersedes=sup, void=True)
            if reason:
                rec["reason"] = reason
            tx = (prev.get("lamp") or {}).get("tx")
            if tx and not any(t.get("reverses") == tx for t in stock.ledger()):
                stock.record(prev["lamp"]["stock"], {"reverses": tx, "reason": "Maintenance record voided"}, author)
            action = "maintenance_voided"
        else:
            body = _clean(raw, {k: v for k, v in prev.items() if k in EDITABLE})
            if prev.get("lamp") and body["type"] != prev.get("type"):
                raise InventoryError(409, "this lamp change issued stock; void it and log a new record instead", "lamp_issued", {"field": "type"})
            rec.update(body)
            if prev:
                rec["supersedes"] = sup
                if prev.get("lamp"):
                    rec["lamp"] = copy.deepcopy(prev["lamp"])
                action = "maintenance_corrected"
            else:
                if body["type"] == "lamp_change":
                    lamp = _lamp_change(item, rid, raw, author)
                    if lamp:
                        rec["lamp"] = lamp
                action = "maintenance_logged"
            if raw.get("back_in_service") is True:
                _back_in_service(shelf.get_item(item_id) or item, raw, author)
        rec["at"] = now()
        if author:
            rec["by"] = author
        rec = _ordered(rec)
        _append(rec)
        log_event(item_id, action, author, maintenance=rid, maintenance_type=rec.get("type", ""),
                  note=str(rec.get("description") or rec.get("reason") or "")[:200])
        return copy.deepcopy(rec)
