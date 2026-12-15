"""Bill of materials (FR-PLN-03) and inventory schedule (FR-INV-04)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .vocab import MEDIA, kind_discipline

Doc = Dict[str, Any]

BOM_COLUMNS: List[Tuple[str, str]] = [
    ("category", "Category"), ("manufacturer", "Manufacturer"), ("model", "Model"), ("template", "Template"), ("qty", "Qty"),
    ("unit_cost", "Unit cost"), ("extended", "Extended"), ("currency", "Currency"), ("planned", "Planned"),
    ("installed", "Installed"), ("spare", "Spare"), ("retired", "Retired"), ("length_total_m", "Total length (m)"),
]
INVENTORY_KEYS = (
    "id", "name", "room", "location", "kind", "discipline", "manufacturer", "model", "status", "serial", "asset_tag", "firmware",
    "purchase_date", "warranty_until", "vendor", "cost", "currency", "po", "rack", "ru", "ips", "notes",
    "condition", "container", "short_code", "qty",
)
#: custom-field columns (FR-INV-07) follow ``INVENTORY_KEYS`` as ``field:<key>``, one per distinct key, sorted
FIELD_COLUMN_PREFIX = "field:"
_STATUSES = ("planned", "installed", "spare", "retired")


def _included(status: str, state: str) -> bool:
    status = status or "installed"
    if status == "spare":
        return True  # spares always count in BOM / inventory
    if state == "everything":
        return True
    if status == "retired":
        return False
    if state == "as_built":
        return status == "installed"
    return True


def _template_cost(tid: str, doc: Doc) -> Optional[float]:
    if not tid:
        return None
    try:
        from .library import get_template

        t = get_template(tid, doc)
    except Exception:
        t = None
    c = (t or {}).get("cost")
    return float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else None


def _room_ok(dev_room: str, room: str) -> bool:
    return room in ("*", None) or (dev_room or "") == room


def bom(doc: Doc, state: str = "all", room: str = "*") -> Dict[str, Any]:
    currency0 = str((doc.get("settings") or {}).get("currency") or "USD")
    groups: Dict[Tuple[str, str], Dict[str, Any]] = {}
    order: List[Tuple[str, str]] = []
    tcost_cache: Dict[str, Optional[float]] = {}
    kept: set = set()
    for d in doc.get("devices") or []:
        if not isinstance(d, dict) or d.get("auto"):
            continue
        status = d.get("status") or "installed"
        if not _included(status, state) or not _room_ok(d.get("room", ""), room):
            continue
        kept.add(d.get("id"))
        n = int(d.get("count") or 1)
        inv = d.get("inventory") or {}
        tid = d.get("template") or ""
        if isinstance(inv.get("cost"), (int, float)) and not isinstance(inv.get("cost"), bool):
            unit = float(inv["cost"])
        else:
            if tid not in tcost_cache:
                tcost_cache[tid] = _template_cost(tid, doc)
            unit = tcost_cache[tid] or 0.0
        cur = str(inv.get("currency") or currency0)
        if tid:
            key = ("t:" + tid, cur)
        elif d.get("manufacturer") or d.get("model"):
            key = ("m:" + f"{d.get('manufacturer', '')}\x1f{d.get('model', '')}".lower(), cur)
        else:
            key = ("k:" + str(d.get("kind", "other")), cur)
        g = groups.get(key)
        if g is None:
            g = {
                "category": d.get("discipline") or kind_discipline(d.get("kind", "")),
                "manufacturer": d.get("manufacturer", ""), "model": d.get("model", "") or ("" if tid or d.get("manufacturer") else d.get("kind", "")),
                "template": tid, "qty": 0, "unit_cost": None, "extended": 0.0, "currency": cur,
                "planned": 0, "installed": 0, "spare": 0, "retired": 0, "length_total_m": "", "devices": [], "_units": set(),
            }
            groups[key] = g
            order.append(key)
        g["qty"] += n
        g["extended"] += unit * n
        g["_units"].add(round(unit, 6))
        g[status if status in _STATUSES else "installed"] += n
        g["devices"].append(d.get("id"))
    rows: List[Dict[str, Any]] = []
    for key in order:
        g = groups[key]
        units = g.pop("_units")
        g["extended"] = round(g["extended"], 2)
        g["unit_cost"] = round(g["extended"] / g["qty"], 2) if len(units) == 1 and g["qty"] else None
        rows.append(g)
    rows.sort(key=lambda r: (str(r["category"]), str(r["manufacturer"]).lower(), str(r["model"]).lower(), str(r["template"])))
    cab: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for c in doc.get("cables") or []:
        if not isinstance(c, dict) or c.get("auto"):
            continue
        st = c.get("status") or "installed"
        if not _included(st, state) or st == "spare" and state not in ("all", "everything"):
            continue
        a, b = (c.get("from") or {}).get("device"), (c.get("to") or {}).get("device")
        if a not in kept and b not in kept:
            continue
        medium = c.get("medium") or "other"
        typ = c.get("type") or ""
        k = (medium, typ)
        line = cab.get(k)
        if line is None:
            label = (MEDIA.get(medium) or {}).get("label", medium)
            line = {
                "category": "cable", "manufacturer": "", "model": f"{label} · {typ}" if typ else label, "template": "",
                "qty": 0, "unit_cost": None, "extended": 0.0, "currency": currency0,
                "planned": 0, "installed": 0, "spare": 0, "retired": 0, "length_total_m": 0.0, "medium": medium, "type": typ,
            }
            cab[k] = line
        line["qty"] += 1
        line[st if st in _STATUSES else "installed"] += 1
        if isinstance(c.get("length_m"), (int, float)):
            line["length_total_m"] = round(line["length_total_m"] + float(c["length_m"]), 2)
    rows += [cab[k] for k in sorted(cab)]
    totals: Dict[str, float] = {}
    for r in rows:
        if r["category"] != "cable":
            totals[r["currency"]] = round(totals.get(r["currency"], 0.0) + r["extended"], 2)
    if not totals:
        totals[currency0] = 0.0
    return {"kind": "bom", "columns": [{"key": k, "label": lab} for k, lab in BOM_COLUMNS], "rows": rows, "totals": totals, "problems": []}


def inventory_schedule(doc: Doc, room: str = "*") -> Dict[str, Any]:
    rooms = {r.get("id"): r for r in doc.get("rooms") or [] if isinstance(r, dict)}
    locs = {r.get("id"): r for r in doc.get("locations") or [] if isinstance(r, dict)}
    racks = {r.get("id"): r for r in doc.get("racks") or [] if isinstance(r, dict)}
    cur0 = str((doc.get("settings") or {}).get("currency") or "USD")
    names = {d.get("id"): d.get("name") or d.get("id") for d in doc.get("devices") or [] if isinstance(d, dict)}
    field_keys: List[str] = []
    rows = []
    for d in doc.get("devices") or []:
        if not isinstance(d, dict) or d.get("auto") or not _room_ok(d.get("room", ""), room):
            continue
        inv = d.get("inventory") or {}
        rk = d.get("rack") or {}
        ips = [str(i.get("ip")) for i in d.get("interfaces") or [] if isinstance(i, dict) and i.get("ip")]
        custom = inv.get("fields") if isinstance(inv.get("fields"), dict) else {}
        for k in custom:
            if k not in field_keys:
                field_keys.append(str(k))
        rows.append({
            "id": d.get("id", ""), "name": d.get("name", ""),
            "room": (rooms.get(d.get("room")) or {}).get("name", d.get("room", "")), "room_id": d.get("room", ""),
            "location": location_path(locs, d.get("location")) if d.get("location") in locs else d.get("location", ""), "location_id": d.get("location", ""),
            "kind": d.get("kind", ""), "discipline": d.get("discipline") or kind_discipline(d.get("kind", "")),
            "manufacturer": d.get("manufacturer", ""), "model": d.get("model", ""), "status": d.get("status", "installed"),
            "serial": inv.get("serial", ""), "asset_tag": inv.get("asset_tag", ""), "firmware": inv.get("firmware", ""),
            "purchase_date": inv.get("purchase_date", ""), "warranty_until": inv.get("warranty_until", ""),
            "vendor": inv.get("vendor", ""), "cost": inv.get("cost", ""), "currency": inv.get("currency") or (cur0 if inv.get("cost") is not None else ""),
            "po": inv.get("po", ""), "rack": (racks.get(rk.get("id")) or {}).get("name", rk.get("id", "")), "rack_id": rk.get("id", ""),
            "ru": rk.get("u", ""), "ips": ";".join(ips), "notes": inv.get("notes", "") or d.get("note", ""),
            "condition": inv.get("condition", ""),
            "container": str(names.get(d.get("container")) or "") if d.get("container") else "",
            "short_code": _format_code(d.get("short_code")),
            "qty": _qty(d),
            **{FIELD_COLUMN_PREFIX + str(k): str(v) for k, v in custom.items()},
        })
    field_keys.sort()
    for r in rows:
        for k in field_keys:
            r.setdefault(FIELD_COLUMN_PREFIX + k, "")
    columns = [{"key": k, "label": k} for k in INVENTORY_KEYS] + [{"key": FIELD_COLUMN_PREFIX + k, "label": FIELD_COLUMN_PREFIX + k} for k in field_keys]
    return {"kind": "inventory", "columns": columns, "rows": rows, "summary": inventory_summary(doc, room), "problems": []}


def _qty(d: Dict[str, Any]) -> int:
    """``device.count`` is the one quantity (identical units on one record); absent or < 1 means 1."""
    n = d.get("count")
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 1 else 1


def _deployed(d: Dict[str, Any]) -> bool:
    return (d.get("status") or "installed") == "installed" and bool(d.get("room"))


def _free(d: Dict[str, Any]) -> bool:
    st = d.get("status") or "installed"
    return st == "spare" or (st == "installed" and not d.get("room"))


def inventory_summary(doc: Doc, room: str = "*") -> Dict[str, Any]:
    """Inventory tiles. ``units`` and ``value`` are the BOM's own device totals for the default
    state (retired left out, spares and planned gear in), so the two views always agree."""
    b = bom(doc, state="all", room=room)
    units = sum(int(r["qty"]) for r in b["rows"] if r["category"] != "cable")
    out = {"units": units, "value": dict(b["totals"]), "in_use": 0, "free": 0, "planned": 0, "retired": 0, "locations": []}
    locs = {r.get("id"): r for r in doc.get("locations") or [] if isinstance(r, dict)}
    per_loc: Dict[str, int] = {}
    for d in doc.get("devices") or []:
        if not isinstance(d, dict) or d.get("auto") or not _room_ok(d.get("room", ""), room):
            continue
        n = _qty(d)
        st = d.get("status") or "installed"
        if st == "retired":
            out["retired"] += n
            continue
        if st == "planned":
            out["planned"] += n
        elif _deployed(d):
            out["in_use"] += n
        if _free(d):
            out["free"] += n
        per_loc[d.get("location") or ""] = per_loc.get(d.get("location") or "", 0) + n
    for lid, n in per_loc.items():
        loc = locs.get(lid) or {}
        out["locations"].append({"id": lid, "name": location_path(locs, lid) if loc else lid, "units": n, "temporary": bool(loc.get("temporary")),
                                 "due": str(loc.get("due") or ""), "parent": str(loc.get("parent") or "")})
    out["locations"].sort(key=lambda e: (e["id"] == "", str(e["name"]).lower()))
    return out


def location_path(locs: Dict[Any, Dict[str, Any]], lid: Any) -> str:
    """``"Auditorium › Production Booth"`` from ``locations[].parent`` (loops and unknown parents stop the walk)."""
    names: List[str] = []
    seen: set = set()
    cur = lid
    while cur in locs and cur not in seen:
        seen.add(cur)
        names.append(str(locs[cur].get("name") or cur))
        cur = locs[cur].get("parent")
    return " \u203a ".join(reversed(names))


def inventory_mode(doc: Doc) -> str:
    """``settings.inventory_mode``: ``draft`` projects never count against cross-project inventory."""
    return "draft" if (doc.get("settings") or {}).get("inventory_mode") == "draft" else "live"


def _booking_keys(d: Dict[str, Any]) -> List[str]:
    inv = d.get("inventory") or {}
    keys = []
    tag = str(inv.get("asset_tag") or "").strip().upper()
    if tag:
        keys.append("asset:" + tag)
    serial = str(inv.get("serial") or "").strip().upper()
    if serial:
        keys.append("serial:" + str(d.get("manufacturer") or "").strip().lower() + "\x1f" + serial)
    return keys


def cross_project_inventory(docs: List[Tuple[str, Doc]], pools: Optional[Dict[str, int]] = None,
                            allocations: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Physical units listed in more than one project, from the projects the caller may read only.

    A unit is matched by asset tag or by manufacturer + serial: ``double_booked`` when two or more LIVE
    projects have it installed in a room, else ``listed_twice``. Records pointing at the same shelf item
    (``inventory.item``) share a pool and follow the shelf's one rule (FR-SHELF-03): every non-retired
    device in a live project is *assigned* (``in_use``), split into ``installed`` and ``reserved``
    (planned or spare) until it is unlinked. ``allocations`` (item id → ``shelf.allocation``) supplies the
    authoritative numbers, including units in projects the caller cannot see (``hidden``, a count only);
    otherwise ``pools`` (item id → units owned) and the visible records are used. The item is
    ``double_booked`` when the shelf reports a conflict or more units are assigned than the pool owns,
    else ``pooled``; with no known pool size it is ``pooled`` with ``pool: null``.
    Draft projects (``settings.inventory_mode``) are listed with ``mode: draft`` and never count."""
    pools = pools or {}
    allocations = allocations or {}
    seen: Dict[str, List[Dict[str, Any]]] = {}
    projects = []
    for name, doc in docs:
        mode = inventory_mode(doc)
        projects.append({"name": name, "mode": mode, "summary": inventory_summary(doc)})
        if mode == "draft":
            continue
        rooms = {r.get("id"): r.get("name") or r.get("id") for r in doc.get("rooms") or [] if isinstance(r, dict)}
        for d in doc.get("devices") or []:
            if not isinstance(d, dict) or d.get("auto") or (d.get("status") or "installed") == "retired":
                continue
            entry = {"project": name, "device": d.get("id", ""), "name": d.get("name") or d.get("id", ""),
                     "room": rooms.get(d.get("room"), d.get("room") or ""), "status": d.get("status") or "installed",
                     "deployed": _deployed(d), "short_code": _format_code(d.get("short_code")), "qty": _qty(d)}
            for k in _booking_keys(d):
                seen.setdefault(k, []).append(entry)
            item = str((d.get("inventory") or {}).get("item") or "").strip()
            if item:
                seen.setdefault("item:" + item, []).append(entry)
    conflicts = []
    done: set = set()
    for key in sorted(seen):
        entries = seen[key]
        kind, _, value = key.partition(":")
        if kind == "item":
            a = allocations.get(value)
            if a is not None:
                pool: Optional[int] = int(a.get("quantity") or 0)
                in_use, installed, hidden = int(a.get("allocated") or 0), int(a.get("installed") or 0), int(a.get("hidden") or 0)
                over = bool(a.get("conflict"))
            else:
                p = pools.get(value)
                pool = p if isinstance(p, int) else None
                in_use = sum(e["qty"] for e in entries)
                installed = sum(e["qty"] for e in entries if e["status"] == "installed")
                hidden = 0
                over = pool is not None and in_use > pool
            if len(entries) < 2 and not over:
                continue
            conflicts.append({"match": "item", "value": value, "kind": "double_booked" if over else "pooled", "pool": pool,
                              "in_use": in_use, "installed": installed, "reserved": in_use - installed, "hidden": hidden,
                              "entries": entries})
            continue
        if len({e["project"] for e in entries}) < 2:
            continue
        sig = tuple(sorted((e["project"], e["device"]) for e in entries))
        if sig in done:
            continue
        done.add(sig)
        live = {e["project"] for e in entries if e["deployed"]}
        conflicts.append({"match": kind, "value": value.split("\x1f")[-1], "kind": "double_booked" if len(live) >= 2 else "listed_twice",
                          "entries": entries})
    return {"projects": projects, "conflicts": conflicts}


def _format_code(code: Any) -> str:
    try:
        from .schema import format_short_code, parse_short_code
    except ImportError:  # pragma: no cover
        return str(code or "")
    return format_short_code(code) if parse_short_code(code) else ""


__all__ = ["bom", "inventory_schedule", "inventory_summary", "cross_project_inventory", "inventory_mode", "location_path", "BOM_COLUMNS", "INVENTORY_KEYS", "FIELD_COLUMN_PREFIX"]
