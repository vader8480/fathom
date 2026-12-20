"""Contracts and licences (SPEC FR-AIM-70..72, §4.24): warranty, support, service and lease contracts, and
software licences or subscriptions, each linked to the assets it covers.

``<data>/inventory/contracts.json`` = ``{"contracts": [...], "licenses": [...]}``. Contract ids are ``ct-`` + 8
hex, licence ids ``li-`` + 8 hex (the category link type ``license`` points at them). Records are archived,
never deleted. ``cost`` and ``renewal_cost`` are financial (``inventory_access.FINANCIAL``); a licence ``key``
is shown only to callers with ``edit`` and never enters history (a change logs ``key_changed``).
"""

from __future__ import annotations

import copy
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import inventory_catalog, shelf
from .inventory_store import InventoryError, diff, lock, log_event, now, read_cached, shelf_dir, text_value
from .project import _atomic_write_json

KINDS = ("contracts", "licenses")
ID_RE = {"contracts": re.compile(r"^ct-[a-z0-9]{8}$"), "licenses": re.compile(r"^li-[a-z0-9]{8}$")}
PREFIX = {"contracts": "ct-", "licenses": "li-"}
ENTITY = {"contracts": "contract", "licenses": "license"}
CONTRACT_KINDS = ("warranty", "support", "service", "lease")
RENEWALS = ("manual", "auto")
WINDOWS = (30, 60, 90)
MAX_RECORDS = 5000
MAX_ASSETS = 1000
MAX_MONEY = 10 ** 9
_ORDER = ("id", "kind", "name", "provider_id", "provider", "vendor_id", "vendor", "product", "number", "seats", "start", "end", "expires",
          "cost", "renewal_cost", "renewal", "contact", "key", "assets", "notes", "archived", "created", "updated", "by")


def path() -> Path:
    return shelf_dir() / "contracts.json"


def _check(kind: str) -> None:
    if kind not in KINDS:
        raise InventoryError(404, "unknown record type", "not_found")


def _load(kind: str) -> List[Dict[str, Any]]:
    data = read_cached(path())
    rows = data.get(kind) if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict) and ID_RE[kind].match(str(r.get("id") or ""))]


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def ends(kind: str, rec: Dict[str, Any]) -> str:
    return str(rec.get("end" if kind == "contracts" else "expires") or "")


def _days_left(day: str, today: str) -> Optional[int]:
    if not day:
        return None
    return (datetime.strptime(day, "%Y-%m-%d") - datetime.strptime(today, "%Y-%m-%d")).days


def decorate(kind: str, rec: Dict[str, Any], today: Optional[str] = None, live: Optional[set] = None) -> Dict[str, Any]:
    """A stored record plus ``days_left``, ``status`` (``active`` | ``expiring`` (≤ 90 days) | ``expired`` | ``open``
    without an end date), and for licences ``seats_used`` (linked live assets) and ``over_seats``."""
    out = copy.deepcopy(rec)
    left = _days_left(ends(kind, rec), today or _today())
    out["days_left"] = left
    out["status"] = "open" if left is None else "expired" if left < 0 else "expiring" if left <= WINDOWS[-1] else "active"
    if kind == "licenses":
        ids = live if live is not None else {it["id"] for it in shelf.snapshot()["items"] if not it.get("archived")}
        used = sum(1 for a in rec.get("assets") or [] if a in ids)
        out["seats_used"] = used
        out["over_seats"] = isinstance(rec.get("seats"), int) and used > rec["seats"]
    return out


def listing(kind: str, params: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """Records by end date (open-ended last); ``archived`` (``1`` all, ``only``), ``within`` (30 | 60 | 90: ends
    within that many days, not yet ended), ``expired=1``, ``asset`` (records naming that asset)."""
    _check(kind)
    p = params or {}
    arch = str(p.get("archived") or "0")
    rows = _load(kind)
    rows = [r for r in rows if (arch == "1") or (arch == "only" and r.get("archived")) or (arch not in ("1", "only") and not r.get("archived"))]
    if p.get("asset"):
        rows = [r for r in rows if p["asset"] in (r.get("assets") or [])]
    today = _today()
    live = {it["id"] for it in shelf.snapshot()["items"] if not it.get("archived")}
    out = [decorate(kind, r, today, live) for r in rows]
    within = str(p.get("within") or "")
    if within:
        if not within.isdigit() or int(within) not in WINDOWS:
            raise InventoryError(400, "within must be 30, 60 or 90", "bad_value", {"field": "within"})
        out = [r for r in out if r["days_left"] is not None and 0 <= r["days_left"] <= int(within)]
    if str(p.get("expired") or "") in ("1", "true"):
        out = [r for r in out if r["status"] == "expired"]
    out.sort(key=lambda r: (ends(kind, r) or "9999-99-99", str(r.get("name") or "").lower()))
    return out


def get(kind: str, rec_id: str) -> Dict[str, Any]:
    _check(kind)
    rec = next((r for r in _load(kind) if r["id"] == rec_id), None)
    if rec is None:
        raise InventoryError(404, f"no such {ENTITY[kind]}", "not_found")
    return decorate(kind, rec)


def view(kind: str, rec_id: str) -> Dict[str, Any]:
    """The record plus ``asset_rows`` (id, name, tag, location, archived) for its linked assets."""
    out = get(kind, rec_id)
    by = {it["id"]: it for it in shelf.snapshot()["items"]}
    out["asset_rows"] = [{"id": a, "name": by[a].get("name") or "", "asset_tag": by[a].get("asset_tag") or "",
                          "location": by[a].get("location") or "", "archived": bool(by[a].get("archived"))}
                         for a in out.get("assets") or [] if a in by]
    return out


def _date(raw: Dict[str, Any], key: str) -> str:
    v = text_value(raw, key, 10)
    if v:
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            raise InventoryError(400, f"{key} must be a date (YYYY-MM-DD)", "bad_date", {"field": key})
    return v


def _money(raw: Dict[str, Any], key: str) -> Any:
    v = raw.get(key)
    if v in (None, ""):
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > MAX_MONEY:
        raise InventoryError(400, f"{key} must be an amount ≥ 0", "bad_value", {"field": key})
    return v


def _assets(raw: Any) -> List[str]:
    if not isinstance(raw, list) or len(raw) > MAX_ASSETS or not all(isinstance(a, str) for a in raw):
        raise InventoryError(400, f"assets must be a list of at most {MAX_ASSETS} asset ids", "bad_value", {"field": "assets"})
    ids = {it["id"] for it in shelf.snapshot()["items"]}
    unknown = [a for a in raw if a not in ids]
    if unknown:
        raise InventoryError(400, "unknown assets", "bad_ref", {"field": "assets", "items": unknown[:50]})
    return list(dict.fromkeys(raw))


def _clean(kind: str, raw: Any, cur: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected an object")
    out = copy.deepcopy(cur) if cur else {}
    if cur is None or "name" in raw:
        out["name"] = text_value(raw, "name", 120, required=True)
    field = "provider_id" if kind == "contracts" else "vendor_id"
    if field in raw:
        v = text_value(raw, field, 64)
        if v and v not in {r["id"] for r in inventory_catalog.records("vendors")}:
            raise InventoryError(400, f"no vendor '{v}'", "bad_ref", {"field": field})
        out[field] = v
    texts = (("provider", 120), ("number", 80), ("contact", 200)) if kind == "contracts" else (("vendor", 120), ("product", 120), ("key", 2000))
    for key, cap in texts + (("notes", 4000),):
        if key in raw:
            out[key] = text_value(raw, key, cap)
    if kind == "contracts":
        if cur is None or "kind" in raw:
            k = str(raw.get("kind") or "")
            if k not in CONTRACT_KINDS:
                raise InventoryError(400, "kind must be " + ", ".join(CONTRACT_KINDS), "bad_enum", {"field": "kind"})
            out["kind"] = k
        if "renewal" in raw:
            r = str(raw.get("renewal") or "")
            if r and r not in RENEWALS:
                raise InventoryError(400, "renewal must be manual or auto", "bad_enum", {"field": "renewal"})
            out["renewal"] = r
        for key in ("start", "end"):
            if key in raw:
                out[key] = _date(raw, key)
        if out.get("start") and out.get("end") and out["end"] < out["start"]:
            raise InventoryError(400, "the end date is before the start date", "bad_value", {"field": "end"})
        if "cost" in raw:
            out["cost"] = _money(raw, "cost")
    else:
        if "seats" in raw:
            s = raw.get("seats")
            if s in (None, ""):
                out["seats"] = None
            elif isinstance(s, bool) or not isinstance(s, int) or not 0 <= s <= 1000000:
                raise InventoryError(400, "seats must be a whole number ≥ 0", "bad_value", {"field": "seats"})
            else:
                out["seats"] = s
        if "expires" in raw:
            out["expires"] = _date(raw, "expires")
        if "renewal_cost" in raw:
            out["renewal_cost"] = _money(raw, "renewal_cost")
    if "assets" in raw:
        out["assets"] = _assets(raw.get("assets"))
    if "archived" in raw:
        out["archived"] = bool(raw.get("archived"))
    return {k: v for k, v in out.items() if v not in ("", None, False, [])}


def _ordered(rec: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: rec[k] for k in _ORDER if k in rec}
    out.update({k: v for k, v in rec.items() if k not in out})
    return out


def _save(kind: str, rows: List[Dict[str, Any]]) -> None:
    data = read_cached(path())
    whole = {k: list((data or {}).get(k) or []) for k in KINDS} if isinstance(data, dict) else {k: [] for k in KINDS}
    whole[kind] = rows
    _atomic_write_json(path(), whole)


def _log(kind: str, rec_id: str, action: str, author: str, changes: Optional[Dict[str, Any]] = None) -> None:
    extra: Dict[str, Any] = {"entity": ENTITY[kind]}
    if changes:
        if changes.pop("key", None) is not None:
            extra["key_changed"] = True
        if changes:
            extra["changes"] = changes
    log_event(rec_id, action, author, **extra)


def create(kind: str, raw: Any, author: str = "") -> Dict[str, Any]:
    _check(kind)
    with lock():
        rows = [copy.deepcopy(r) for r in _load(kind)]
        if len(rows) >= MAX_RECORDS:
            raise InventoryError(409, f"at most {MAX_RECORDS} {kind}", "too_many")
        rec = _clean(kind, raw, None)
        taken = {r["id"] for r in rows}
        rid = PREFIX[kind] + secrets.token_hex(4)
        while rid in taken:
            rid = PREFIX[kind] + secrets.token_hex(4)
        stamp = now()
        rec = _ordered(dict(rec, id=rid, created=stamp, updated=stamp, **({"by": author} if author else {})))
        rows.append(rec)
        _save(kind, rows)
        _log(kind, rid, "created", author, {"key": 1} if rec.get("key") else None)
    return view(kind, rid)


def update(kind: str, rec_id: str, raw: Any, author: str = "") -> Dict[str, Any]:
    _check(kind)
    with lock():
        rows = [copy.deepcopy(r) for r in _load(kind)]
        idx = next((i for i, r in enumerate(rows) if r["id"] == rec_id), -1)
        if idx < 0:
            raise InventoryError(404, f"no such {ENTITY[kind]}", "not_found")
        cur = rows[idx]
        body = {k: v for k, v in (raw or {}).items() if k not in ("id", "created", "updated", "by")} if isinstance(raw, dict) else raw
        new = _clean(kind, body, cur)
        new.update(id=cur["id"], created=cur.get("created", ""))
        new.pop("updated", None)
        new.pop("by", None)
        base = {k: v for k, v in cur.items() if k not in ("updated", "by")}
        changes = diff(base, new)
        if not changes:
            return view(kind, rec_id)
        new["updated"] = now()
        if author:
            new["by"] = author
        rows[idx] = _ordered(new)
        _save(kind, rows)
        _log(kind, rec_id, "updated", author, changes)
    return view(kind, rec_id)


def coverage(item_id: str) -> Dict[str, Any]:
    """``{warranty_until, contracts, licenses}`` for an asset: live records naming it, by end date."""
    it = shelf.get_item(item_id)
    if it is None:
        raise InventoryError(404, "no such shelf item", "not_found")
    return {"warranty_until": it.get("warranty_until") or "", "contracts": listing("contracts", {"asset": item_id}),
            "licenses": listing("licenses", {"asset": item_id})}


def expiring() -> Dict[str, Dict[str, int]]:
    """``{contracts: {"30", "60", "90"}, licenses: {…}}``: live records ending within each window (not yet ended)."""
    today = _today()
    out: Dict[str, Dict[str, int]] = {}
    for kind in KINDS:
        lefts = [_days_left(ends(kind, r), today) for r in _load(kind) if not r.get("archived")]
        out[kind] = {str(w): sum(1 for d in lefts if d is not None and 0 <= d <= w) for w in WINDOWS}
    return out


def soon(days: int = 90, today: Optional[str] = None) -> List[Dict[str, Any]]:
    """Live contracts and licences ending within ``days`` (not yet ended), soonest first (the email digest)."""
    t = today or _today()
    limit = (datetime.strptime(t, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")
    out = []
    for kind in KINDS:
        for r in _load(kind):
            end = ends(kind, r)
            if not r.get("archived") and end and t <= end <= limit:
                out.append({"kind": kind, "id": r["id"], "name": r.get("name") or "", "ends": end})
    return sorted(out, key=lambda r: (r["ends"], r["name"].lower()))
