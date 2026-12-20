"""Kits (SPEC FR-AIM-20..23, §4.22): a kit is an asset in the built-in ``kit`` category (tag prefix KT) that
holds other assets and expected stock quantities, and goes out and comes back as one.

The kit stores ``kit_contents {assets: [item ids], stock: [{item: sk id, qty}]}``; each child asset stores
``kit: <kit id>``. A child belongs to one kit, kits do not nest, and pools or checked-out units cannot be
added. Children move with the kit (``shelf.kit_follow``).

Checking a kit out checks out every ready child in the same write (child ``assignment.kit``); a child that
is not ready refuses the whole request (409 ``kit_not_ready``) unless ``leave_behind`` names it. Checking a
kit in returns its children: ``missing`` ones become Missing (``mark_missing``, default) or stay out with the
borrower; ``damaged_items`` come back Damaged and In repair; stock lines report what came back and a
shortfall is issued from ``restock_location`` (ledger ``ref.kit``) or only noted.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple

from . import asset_types, inventory_catalog, shelf, stock
from .shelf import is_kit
from .inventory_store import InventoryError, lock, log_event

MAX_ASSETS = 200
MAX_STOCK_LINES = 100
MAX_QTY = 10000

Event = Tuple[str, str, Dict[str, Any]]


def contents(item: Dict[str, Any]) -> Dict[str, List[Any]]:
    c = item.get("kit_contents") if isinstance(item.get("kit_contents"), dict) else {}
    return {"assets": list(c.get("assets") or []), "stock": [dict(x) for x in c.get("stock") or []]}


def readiness(child: Dict[str, Any], kit_id: str) -> str:
    """Why a child cannot go out with its kit, or ``""``."""
    if child.get("archived"):
        return "archived"
    asg = child.get("assignment") or {}
    if asg and asg.get("kit") != kit_id:
        return "checked out to " + str(asg.get("to") or "someone")
    lc = str(child.get("lifecycle") or "")
    if lc in asset_types.NOT_DEPLOYABLE or lc in asset_types.NOT_READY:
        labels = {v["id"]: v["label"] for v in inventory_catalog.lifecycle_values()}
        return labels.get(lc, lc.replace("_", " "))
    return ""


def _kit(data: Dict[str, Any], kit_id: str) -> Dict[str, Any]:
    kit = next((x for x in data["items"] if x.get("id") == kit_id), None)
    if kit is None:
        raise InventoryError(404, "no such shelf item", "not_found")
    if not is_kit(kit):
        raise InventoryError(409, "this item is not a kit; put it in the Kits and cases category first", "not_a_kit")
    return kit


def _child_row(c: Dict[str, Any], kit_id: str) -> Dict[str, Any]:
    asg = c.get("assignment") or {}
    return {"id": c["id"], "name": c.get("name") or "", "asset_tag": c.get("asset_tag") or "", "category": c.get("category") or "",
            "lifecycle": c.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE, "condition": c.get("condition") or "",
            "location": c.get("location") or "", "out": bool(asg), "with_kit": asg.get("kit") == kit_id,
            "to": str(asg.get("to") or ""), "ready": readiness(c, kit_id) == "", "reason": readiness(c, kit_id)}


def view(kit_id: str) -> Dict[str, Any]:
    """``{kit, assets: [child rows], stock: [{item, qty, sku, description, uom, on_hand}], ready, not_ready, left_behind}``."""
    data = shelf.snapshot()
    kit = _kit(data, kit_id)
    by_id = {it["id"]: it for it in data["items"]}
    c = contents(kit)
    rows = [_child_row(by_id[i], kit_id) for i in c["assets"] if i in by_id]
    lv = stock.levels()
    lines = []
    for line in c["stock"]:
        sk = stock.get_item(line["item"]) or {}
        lines.append({"item": line["item"], "qty": line["qty"], "sku": sk.get("sku", ""), "description": sk.get("description", ""),
                      "uom": sk.get("uom", "each"), "on_hand": round(sum(float(v) for v in lv.get(line["item"], {}).values()), 3)})
    asg = kit.get("assignment") or {}
    return {"kit": kit_id, "assets": rows, "stock": lines, "out": bool(asg), "ready": all(r["ready"] or r["with_kit"] for r in rows),
            "not_ready": [r["id"] for r in rows if not r["ready"] and not r["with_kit"]], "left_behind": list(asg.get("left_behind") or [])}


def listing() -> List[Dict[str, Any]]:
    """Every live kit: ``{id, name, asset_tag, location, out, to, due, assets, stock, ready}``."""
    data = shelf.snapshot()
    tree = inventory_catalog.tree()
    by_id = {it["id"]: it for it in data["items"]}
    out = []
    for kit in data["items"]:
        if kit.get("archived") or not is_kit(kit, tree):
            continue
        c = contents(kit)
        kids = [by_id[i] for i in c["assets"] if i in by_id]
        asg = kit.get("assignment") or {}
        out.append({"id": kit["id"], "name": kit.get("name") or "", "asset_tag": kit.get("asset_tag") or "", "location": kit.get("location") or "",
                    "out": bool(asg), "to": str(asg.get("to") or ""), "due": str(asg.get("due") or ""), "assets": len(kids),
                    "stock": len(c["stock"]), "missing": sum(1 for k in kids if k.get("lifecycle") == "lost"),
                    "ready": all(readiness(k, kit["id"]) == "" or (k.get("assignment") or {}).get("kit") == kit["id"] for k in kids)})
    return sorted(out, key=lambda r: (r["asset_tag"] or "~", r["name"].lower()))


# ------------------------------------------------------------------ contents


def _ids(raw: Any, field: str, cap: int) -> List[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > cap or not all(isinstance(x, str) for x in raw):
        raise InventoryError(400, f"{field} must be a list of at most {cap} item ids", "bad_value", {"field": field})
    return list(dict.fromkeys(raw))


def _stock_lines(raw: Any) -> List[Dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_STOCK_LINES:
        raise InventoryError(400, f"stock must be a list of at most {MAX_STOCK_LINES} lines", "bad_value", {"field": "stock"})
    out: List[Dict[str, Any]] = []
    for line in raw:
        if not isinstance(line, dict):
            raise InventoryError(400, "each stock line is {item, qty}", "bad_type", {"field": "stock"})
        sid = str(line.get("item") or "")
        sk = stock.get_item(sid)
        if sk is None:
            raise InventoryError(400, f"unknown stock item '{sid}'", "bad_ref", {"field": "stock"})
        if any(x["item"] == sid for x in out):
            raise InventoryError(400, f"{sk.get('sku', sid)} is listed twice", "bad_value", {"field": "stock"})
        q = line.get("qty")
        if isinstance(q, bool) or not isinstance(q, (int, float)) or not 0 < q <= MAX_QTY:
            raise InventoryError(400, f"qty for {sk.get('sku', sid)} must be 1–{MAX_QTY}", "bad_value", {"field": "stock"})
        out.append({"item": sid, "qty": int(q) if q == int(q) else round(float(q), 3)})
    return out


def set_contents(kit_id: str, raw: Any, author: str = "") -> Dict[str, Any]:
    """Replace the kit's contents with ``{assets, stock}`` (either may be left out to keep it). Added children
    move to the kit's location; removed ones keep theirs."""
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected {assets, stock}")
    with lock():
        data = shelf.load()
        kit = _kit(data, kit_id)
        if kit.get("archived"):
            raise InventoryError(409, "this kit is archived; restore it first", "archived")
        if kit.get("assignment"):
            raise InventoryError(409, "check the kit in before changing what is in it", "checked_out")
        tree = inventory_catalog.tree()
        by_id = {it["id"]: it for it in data["items"]}
        cur = contents(kit)
        assets = _ids(raw["assets"], "assets", MAX_ASSETS) if "assets" in raw else cur["assets"]
        lines = _stock_lines(raw["stock"]) if "stock" in raw else cur["stock"]
        unknown = [i for i in assets if i not in by_id]
        if unknown:
            raise InventoryError(400, "unknown items", "bad_ref", {"items": unknown[:50]})
        for cid in assets:
            c = by_id[cid]
            label = c.get("asset_tag") or c.get("name") or cid
            if cid == kit_id:
                raise InventoryError(400, "a kit cannot contain itself", "bad_value", {"item": cid})
            if is_kit(c, tree):
                raise InventoryError(409, f"{label} is a kit; kits do not nest", "nested_kit", {"item": cid})
            if c.get("kit") and c["kit"] != kit_id:
                other = by_id.get(c["kit"]) or {}
                raise InventoryError(409, f"{label} is already in kit {other.get('asset_tag') or other.get('name') or c['kit']}", "in_kit",
                                     {"item": cid, "kit": c["kit"]})
            if int(c.get("quantity") or 1) != 1:
                raise InventoryError(409, f"{label} is a pool; give each unit its own item to put it in a kit", "pool", {"item": cid})
            if c.get("archived"):
                raise InventoryError(409, f"{label} is archived", "archived", {"item": cid})
            if c.get("assignment") and cid not in cur["assets"]:
                raise InventoryError(409, f"{label} is checked out; check it in first", "checked_out", {"item": cid})
        stamp = shelf._now()
        events: List[Event] = []
        removed = [i for i in cur["assets"] if i not in assets]
        added = [i for i in assets if i not in cur["assets"]]
        for cid in removed:
            c = by_id.get(cid)
            if c is not None and c.get("kit") == kit_id:
                c.pop("kit", None)
                c["updated"] = stamp
                events.append((cid, "updated", {"changes": {"kit": [kit_id, None]}}))
        for cid in added:
            c = by_id[cid]
            c["kit"] = kit_id
            c["updated"] = stamp
            ch: Dict[str, Any] = {"kit": [None, kit_id]}
            if (c.get("location") or "") != (kit.get("location") or ""):
                ch["location"] = [c.get("location"), kit.get("location")]
                if kit.get("location"):
                    c["location"] = kit["location"]
                else:
                    c.pop("location", None)
            events.append((cid, "updated", {"changes": ch}))
        new = {"assets": assets, "stock": lines}
        if new == cur:
            return view(kit_id)
        if assets or lines:
            kit["kit_contents"] = {k: v for k, v in new.items() if v}
        else:
            kit.pop("kit_contents", None)
        kit["updated"] = stamp
        if author:
            kit["by"] = author
        for n, it in enumerate(data["items"]):
            data["items"][n] = shelf._ordered(it)
        shelf._save(data)
        log_event(kit_id, "kit_changed", author, added=added, removed=removed,
                  changes={"kit_contents.stock": [cur["stock"], lines]} if cur["stock"] != lines else None)
        for iid, action, extra in events:
            log_event(iid, action, author, kit=kit_id, **extra)
        return view(kit_id)


# ------------------------------------------------------------------ check-out / check-in cascade


def _cascade_out(data: Dict[str, Any], kit: Dict[str, Any], raw: Dict[str, Any]) -> List[Event]:
    kit_id = kit["id"]
    by_id = {it["id"]: it for it in data["items"]}
    c = contents(kit)
    leave = _ids(raw.get("leave_behind"), "leave_behind", MAX_ASSETS)
    stray = [i for i in leave if i not in c["assets"]]
    if stray:
        raise InventoryError(400, "leave_behind names items that are not in this kit", "bad_ref", {"items": stray})
    blocked = []
    for cid in c["assets"]:
        child = by_id.get(cid)
        if child is None or cid in leave:
            continue
        why = readiness(child, kit_id)
        if why:
            blocked.append({"id": cid, "name": child.get("name") or "", "asset_tag": child.get("asset_tag") or "", "reason": why})
    if blocked:
        names = ", ".join((b["asset_tag"] or b["name"]) + " (" + b["reason"] + ")" for b in blocked[:5])
        raise InventoryError(409, f"not everything in the kit is ready: {names}; leave them behind or fix them first", "kit_not_ready",
                             {"items": blocked})
    asg = kit["assignment"]
    stamp = asg.get("since") or shelf._now()
    events: List[Event] = []
    for cid in c["assets"]:
        child = by_id.get(cid)
        if child is None or cid in leave:
            continue
        child["assignment"] = dict({k: v for k, v in asg.items() if k in ("to", "person", "user", "since", "due")}, kit=kit_id)
        if not child.get("lifecycle"):
            child["lifecycle"] = "in_use"
        child["updated"] = stamp
        events.append((cid, "checked_out", {"to": asg.get("to", ""), "due": asg.get("due", ""), "person": asg.get("person", ""), "kit": kit_id}))
    if leave:
        asg["left_behind"] = leave
    return events


def _cascade_in(data: Dict[str, Any], kit: Dict[str, Any], raw: Dict[str, Any], asg: Dict[str, Any]) -> List[Event]:
    kit_id = kit["id"]
    out_with = [it for it in data["items"] if (it.get("assignment") or {}).get("kit") == kit_id]
    ids = {it["id"] for it in out_with}
    missing = _ids(raw.get("missing"), "missing", MAX_ASSETS)
    stray = [i for i in missing if i not in ids]
    if stray:
        raise InventoryError(400, "missing names items that did not go out with this kit", "bad_ref", {"items": stray})
    damaged: Dict[str, str] = {}
    for d in raw.get("damaged_items") or []:
        if not isinstance(d, dict) or str(d.get("item") or "") not in ids:
            raise InventoryError(400, "damaged_items must be [{item, note}] for items that went out with this kit", "bad_value",
                                 {"field": "damaged_items"})
        note = str(d.get("note") or "").strip()[:500]
        if not note:
            raise InventoryError(400, "say what is damaged", "bad_value", {"field": "damaged_items", "item": d["item"]})
        damaged[str(d["item"])] = note
    mark = raw.get("mark_missing") is not False
    stamp = shelf._now()
    events: List[Event] = []
    for child in out_with:
        cid = child["id"]
        to = str(child["assignment"].get("to") or "")
        child["updated"] = stamp
        if cid in missing:
            if mark:
                child.pop("assignment", None)
                old = child.get("lifecycle")
                child["lifecycle"] = "lost"
                events.append((cid, "checked_in", {"to": to, "kit": kit_id, "note": "missing when the kit came back"}))
                events.append((cid, "updated", {"changes": {"lifecycle": [old, "lost"]}, "kit": kit_id}))
            else:
                child["assignment"].pop("kit", None)
                events.append((cid, "updated", {"note": "still out after the kit came back", "kit": kit_id}))
            continue
        child.pop("assignment", None)
        if child.get("lifecycle") == "in_use":
            child.pop("lifecycle")
        old_loc = child.get("location")
        if kit.get("location"):
            child["location"] = kit["location"]
        events.append((cid, "checked_in", {"to": to, "kit": kit_id,
                                           "changes": {"location": [old_loc, kit.get("location")]} if old_loc != kit.get("location") else None}))
        if cid in damaged:
            before = copy.deepcopy(child)
            child["condition"] = "broken"
            if child.get("lifecycle") not in ("retired", "disposed"):
                child["lifecycle"] = "in_repair"
            events.append((cid, "damage_reported", {"note": damaged[cid], "kit": kit_id, "changes": shelf._diff(before, child) or None}))
    return events


def _shortfalls(kit: Dict[str, Any], raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """``[{item, sku, expected, returned, short}]`` for the stock lines ``raw.stock`` reports short."""
    lines = {x["item"]: x for x in contents(kit)["stock"]}
    rep = raw.get("stock")
    if rep is None:
        return []
    if not isinstance(rep, list):
        raise InventoryError(400, "stock must be [{item, returned}]", "bad_type", {"field": "stock"})
    out = []
    seen = set()
    for r in rep:
        if not isinstance(r, dict) or str(r.get("item") or "") not in lines:
            raise InventoryError(400, "stock names an item that is not in this kit", "bad_ref", {"field": "stock"})
        if r["item"] in seen:
            raise InventoryError(400, "each stock line is reported once", "bad_value", {"field": "stock", "item": r["item"]})
        seen.add(r["item"])
        got = r.get("returned")
        if isinstance(got, bool) or not isinstance(got, (int, float)) or got < 0:
            raise InventoryError(400, "returned must be a number ≥ 0", "bad_value", {"field": "stock", "item": r["item"]})
        exp = float(lines[r["item"]]["qty"])
        short = round(exp - float(got), 3)
        if short > 0:
            sk = stock.get_item(r["item"]) or {}
            out.append({"item": r["item"], "sku": sk.get("sku", ""), "expected": lines[r["item"]]["qty"],
                        "returned": int(got) if got == int(got) else got, "short": int(short) if short == int(short) else short})
    return out


def checkout(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """``shelf.checkout`` that cascades to a kit's children."""
    with lock():
        it = shelf.get_item(item_id)
        if it is not None and is_kit(it):
            return shelf.checkout(item_id, raw, author, cascade=_cascade_out)
        return shelf.checkout(item_id, raw, author)


def checkin(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """``shelf.checkin`` with the kit return checklist (``missing``, ``mark_missing``, ``damaged_items``, ``stock``,
    ``restock_location``)."""
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected an object")
    with lock():
        it = shelf.get_item(item_id)
        if it is None or not is_kit(it):
            return shelf.checkin(item_id, raw, author)
        short = _shortfalls(it, raw)
        loc = str(raw.get("restock_location") or "")
        if loc and short:
            if loc not in {x["id"] for x in shelf.snapshot()["locations"]}:
                raise InventoryError(400, f"unknown location '{loc}'", "bad_ref", {"field": "restock_location"})
            # Lines are unique and the lock is held, so each issue below succeeds once these pass.
            for s in short:
                sk = stock.get_item(s["item"])
                if sk is None or sk.get("archived"):
                    raise InventoryError(409, f"{s['sku'] or s['item']} is archived; return it without restocking", "archived",
                                         {"item": s["item"]})
                have = float(stock.levels(s["item"]).get(s["item"], {}).get(loc, 0))
                if have < float(s["short"]):
                    raise InventoryError(409, f"only {stock._tidy(have)} {s['sku']} at {loc} to restock the kit", "insufficient_stock",
                                         {"item": s["item"], "location": loc, "on_hand": stock._tidy(have)})
        out = shelf.checkin(item_id, raw, author, cascade=_cascade_in)
        for s in short:
            if loc:
                res = stock.record(s["item"], {"type": "issue", "qty": s["short"], "from": loc, "ref": {"kit": item_id},
                                               "reason": "Kit restock"}, author)
                s["restocked"] = res["tx"]["id"]
        missing = _ids(raw.get("missing"), "missing", MAX_ASSETS)
        if missing or short:
            log_event(item_id, "kit_returned", author, missing=missing, shortfall=short, mark_missing=raw.get("mark_missing") is not False if missing else None)
        return out
