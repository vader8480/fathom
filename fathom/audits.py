"""Audit sessions (SPEC FR-AIM-60..63, §4.23): walk a location with a scanner and reconcile what is there.

``<data>/inventory/audits/<au-id>.json`` holds one session. Starting it snapshots ``expected``: the live,
non-archived single assets whose location is the scope (and its children when ``include_children``), leaving
out kit children (their kit stands for them) and pools. Scans are kept in order; each resolves like
``/shelf/resolve`` to ``found`` (expected), ``unexpected`` (an asset from elsewhere), ``in_kit`` (a child of an
expected kit), ``stock`` (a stock item), ``unknown`` (no match) or ``duplicate`` (that asset was already
scanned). Completing stamps ``audited {at, by, session}`` on every asset seen and, in the same write, moves
the unexpected assets the caller lists to the scope and marks the listed expected-but-not-found assets
``lost`` (checked-out assets are "out", never missing). One open session per location at a time.
"""

from __future__ import annotations

import copy
import os
import re
import secrets
from typing import Any, Dict, List, Tuple

from . import asset_types, shelf
from .asset_labels import resolve
from .inventory_store import InventoryError, lock, log_event, now, read_cached, shelf_dir
from .project import _atomic_write_json

AU_RE = re.compile(r"^au-[a-z0-9]{8}$")
MAX_SCANS = 5000
STATES = ("open", "completed", "cancelled")


def audits_dir():
    return shelf_dir() / "audits"


def _path(au_id: str):
    return audits_dir() / f"{au_id}.json"


def _load(au_id: str) -> Dict[str, Any]:
    if not AU_RE.match(str(au_id or "")):
        raise InventoryError(404, "no such audit", "not_found")
    data = read_cached(_path(au_id))
    if not isinstance(data, dict) or data.get("id") != au_id:
        raise InventoryError(404, "no such audit", "not_found")
    return copy.deepcopy(data)


def _all() -> List[Dict[str, Any]]:
    try:
        names = sorted(os.listdir(audits_dir()))
    except OSError:
        return []
    out = []
    for n in names:
        if n.endswith(".json") and AU_RE.match(n[:-5]):
            data = read_cached(audits_dir() / n)
            if isinstance(data, dict) and data.get("id") == n[:-5]:
                out.append(data)
    return out


def _scope(locations: List[Dict[str, Any]], root: str, children: bool) -> set:
    if not children:
        return {root}
    by_id = {loc["id"]: loc for loc in locations}
    return shelf._descendants(by_id, root, lambda n: str(n.get("parent") or ""))


def _expected(data: Dict[str, Any], scope: set) -> List[str]:
    return [it["id"] for it in data["items"]
            if not it.get("archived") and not it.get("kit") and int(it.get("quantity") or 1) == 1 and str(it.get("location") or "") in scope]


def _counts(au: Dict[str, Any]) -> Dict[str, int]:
    by = {it["id"]: it for it in shelf.snapshot()["items"]}
    found = {s["item"] for s in au["scans"] if s["result"] == "found"}
    out = sum(1 for i in au["expected"] if i not in found and (by.get(i) or {}).get("assignment"))
    return {"expected": len(au["expected"]), "found": len(found), "out": out,
            "not_found": len(au["expected"]) - len(found) - out,
            "unexpected": len({s["item"] for s in au["scans"] if s["result"] == "unexpected"}),
            "unknown": sum(1 for s in au["scans"] if s["result"] in ("unknown", "stock")), "scans": len(au["scans"])}


def _summary(au: Dict[str, Any], labels: Dict[str, str]) -> Dict[str, Any]:
    keep = ("id", "location", "include_children", "state", "started", "started_by", "completed", "completed_by")
    out = {k: au.get(k) for k in keep}
    out["location_name"] = labels.get(au["location"], au["location"])
    out["counts"] = _counts(au)
    return out


def listing() -> List[Dict[str, Any]]:
    """Every session, open ones first, then newest first."""
    labels = {loc["id"]: loc.get("name") or loc["id"] for loc in shelf.snapshot()["locations"]}
    rows = [_summary(a, labels) for a in _all()]
    rows.sort(key=lambda r: str(r.get("started") or ""), reverse=True)
    rows.sort(key=lambda r: r["state"] != "open")
    return rows


def _row(it: Dict[str, Any], labels: Dict[str, str]) -> Dict[str, Any]:
    a = it.get("assignment") or {}
    return {"id": it["id"], "name": it.get("name") or "", "asset_tag": it.get("asset_tag") or "", "location": it.get("location") or "",
            "location_name": labels.get(str(it.get("location") or ""), ""), "lifecycle": it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE,
            "to": a.get("to") or "", "is_kit": shelf.is_kit(it), "audited": (it.get("audited") or {}).get("at", "")}


def view(au_id: str) -> Dict[str, Any]:
    """``{audit, expected [row + status found | out | not_found], unexpected [row], unknown [{code, at, result}],
    scans [last 20, newest first]}``."""
    au = _load(au_id)
    snap = shelf.snapshot()
    labels = {loc["id"]: loc.get("name") or loc["id"] for loc in snap["locations"]}
    by = {it["id"]: it for it in snap["items"]}
    found = {s["item"] for s in au["scans"] if s["result"] == "found"}
    expected = []
    for iid in au["expected"]:
        it = by.get(iid)
        if it is None:
            continue
        row = _row(it, labels)
        row["status"] = "found" if iid in found else "out" if it.get("assignment") else "not_found"
        if au["state"] == "completed" and iid in au["actions"].get("marked_missing", []):
            row["status"] = "marked_missing"
        expected.append(row)
    unexpected, seen = [], set()
    for s in au["scans"]:
        if s["result"] == "unexpected" and s["item"] not in seen and s["item"] in by:
            seen.add(s["item"])
            row = _row(by[s["item"]], labels)
            row["moved"] = s["item"] in au["actions"].get("moved", [])
            unexpected.append(row)
    unknown = [{"code": s["code"], "at": s["at"], "result": s["result"]} for s in au["scans"] if s["result"] in ("unknown", "stock")]
    recent = []
    for s in reversed(au["scans"][-20:]):
        it = by.get(s.get("item") or "") or {}
        recent.append({"code": s["code"], "result": s["result"], "at": s["at"], "item": s.get("item") or "",
                       "name": it.get("name") or "", "asset_tag": it.get("asset_tag") or ""})
    return {"audit": _summary(au, labels), "expected": expected, "unexpected": unexpected, "unknown": unknown, "scans": recent}


def start(raw: Any, author: str = "") -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected {location, include_children}")
    loc = str(raw.get("location") or "")
    children = raw.get("include_children") is not False
    with lock():
        data = shelf.snapshot()
        if loc not in {x["id"] for x in data["locations"]}:
            raise InventoryError(400, f"unknown location '{loc}'", "bad_ref", {"field": "location"})
        for a in _all():
            if a.get("state") == "open" and a.get("location") == loc:
                raise InventoryError(409, "an audit of this location is already open", "audit_open", {"audit": a["id"]})
        au = {"id": "au-" + secrets.token_hex(4), "location": loc, "include_children": children, "state": "open",
              "started": now(), "started_by": author, "completed": None, "completed_by": None,
              "expected": _expected(data, _scope(data["locations"], loc, children)), "scans": [],
              "actions": {"moved": [], "marked_missing": []}}
        audits_dir().mkdir(parents=True, exist_ok=True)
        _atomic_write_json(_path(au["id"]), au)
    return view(au["id"])


def _open(au_id: str) -> Dict[str, Any]:
    au = _load(au_id)
    if au["state"] != "open":
        raise InventoryError(409, f"this audit is {au['state']}", "audit_closed")
    return au


def scan(au_id: str, raw: Any, author: str = "") -> Dict[str, Any]:
    """Record one scan; returns the view plus ``scan`` (the recorded line)."""
    code = str((raw or {}).get("code") or "").strip() if isinstance(raw, dict) else ""
    if not code or len(code) > 300:
        raise InventoryError(400, "code is required", "bad_value", {"field": "code"})
    with lock():
        au = _open(au_id)
        if len(au["scans"]) >= MAX_SCANS:
            raise InventoryError(409, f"an audit holds at most {MAX_SCANS} scans", "too_many")
        hit = resolve(code)
        line: Dict[str, Any] = {"code": code[:128], "at": now(), "by": author}
        if hit is None:
            line["result"] = "unknown"
        elif hit["type"] == "stock":
            line.update(item=hit["id"], result="stock")
        else:
            iid = hit["id"]
            line["item"] = iid
            it = next((x for x in shelf.snapshot()["items"] if x["id"] == iid), {})
            if any(s.get("item") == iid and s["result"] in ("found", "unexpected", "in_kit") for s in au["scans"]):
                line["result"] = "duplicate"
            elif iid in au["expected"]:
                line["result"] = "found"
            elif it.get("kit") and it["kit"] in au["expected"]:
                line["result"] = "in_kit"
            else:
                line["result"] = "unexpected"
        au["scans"].append(line)
        _atomic_write_json(_path(au_id), au)
    out = view(au_id)
    out["scan"] = line
    return out


def complete(au_id: str, raw: Any, author: str = "") -> Dict[str, Any]:
    """``{move: [ids], mark_missing: [ids]}``: stamp, move and mark in one shelf write, then close the session."""
    raw = raw if isinstance(raw, dict) else {}
    move = raw.get("move") or []
    missing = raw.get("mark_missing") or []
    for name, v in (("move", move), ("mark_missing", missing)):
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise InventoryError(400, f"{name} must be a list of item ids", "bad_value", {"field": name})
    with lock():
        au = _open(au_id)
        data = shelf.load()
        index = {it["id"]: n for n, it in enumerate(data["items"])}
        seen = [s["item"] for s in au["scans"] if s["result"] in ("found", "unexpected", "in_kit") and s.get("item") in index]
        unexpected = {s["item"] for s in au["scans"] if s["result"] == "unexpected"}
        found = {s["item"] for s in au["scans"] if s["result"] == "found"}
        stray = [i for i in move if i not in unexpected]
        if stray:
            raise InventoryError(400, "move names items that were not scanned as unexpected", "bad_ref", {"items": stray[:50]})
        stray = [i for i in missing if i not in au["expected"] or i in found or i not in index]
        if stray:
            raise InventoryError(400, "mark_missing names items that were found or not expected", "bad_ref", {"items": stray[:50]})
        out = [i for i in missing if data["items"][index[i]].get("assignment")]
        if out:
            raise InventoryError(409, "checked-out items are out, not missing", "checked_out", {"items": out[:50]})
        stamp = now()
        mark = {"at": stamp, "by": author, "session": au_id}
        events: List[Tuple[str, str, Dict[str, Any]]] = []
        moved: List[str] = []
        for iid in dict.fromkeys(seen):
            it = data["items"][index[iid]]
            before = copy.deepcopy(it)
            it["audited"] = dict(mark)
            if iid in move and it.get("location") != au["location"] and not it.get("archived"):
                it["location"] = au["location"]
                moved.append(iid)
            it["updated"] = stamp
            changes = shelf._diff(before, it)
            changes.pop("audited", None)
            events.append((iid, "audited", {"audit": au_id, "changes": changes or None}))
        for iid in dict.fromkeys(missing):
            it = data["items"][index[iid]]
            before = copy.deepcopy(it)
            it["lifecycle"] = "lost"
            it["updated"] = stamp
            events.append((iid, "marked_missing", {"audit": au_id, "changes": shelf._diff(before, it) or None}))
        for iid in set(seen) | set(missing):
            data["items"][index[iid]] = shelf._ordered(data["items"][index[iid]])
        follow = shelf.kit_follow(data, moved, stamp, author)
        shelf._save(data)
        au.update(state="completed", completed=stamp, completed_by=author, actions={"moved": moved, "marked_missing": list(dict.fromkeys(missing))})
        _atomic_write_json(_path(au_id), au)
        for iid, action, extra in events:
            log_event(iid, action, author, **{k: v for k, v in extra.items() if v is not None})
        for iid, action, extra in follow:
            log_event(iid, action, author, **extra)
    return view(au_id)


def cancel(au_id: str, author: str = "") -> Dict[str, Any]:
    with lock():
        au = _open(au_id)
        au.update(state="cancelled", completed=now(), completed_by=author)
        _atomic_write_json(_path(au_id), au)
    return view(au_id)
