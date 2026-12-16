"""Equipment shelf: the organisation-wide inventory that lives outside every project
(SPEC §4.14, §5.19, FR-SHELF).

Layout::

    <data>/inventory/shelf.json   {"version": 1, "items": [Item], "locations": [Location]}
    <data>/inventory/.lock        writer lock (``project.project_lock`` on the folder)

An item is one physical unit (``serial`` or ``asset_tag`` set, ``quantity`` 1) or a pool of
identical units (``quantity`` n). Projects never hold a copy of the shelf: a device placed from
the shelf carries ``inventory.item = <item id>`` and its own ``count`` (absent = 1), and every
allocation figure is computed live from the projects. Projects in ``settings.inventory_mode:
"draft"`` and retired devices (``status: "retired"``, archived) never count.

Allocations of projects the caller cannot see are folded into one anonymous ``hidden`` number:
no project name, title, device or room of such a project leaves this module. "Can see" is decided
by the caller's ``role_for(project)`` (the server passes ``Request.role_for``, which applies
members-only access) at the viewer threshold; this module never looks up roles itself.
"""

from __future__ import annotations

import copy
import ipaddress
import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import asset_types, library
from .access import members_only
from .network import normalize_mac
from .project import _atomic_write_json, data_root, find_project_file, list_projects, load_dict, project_lock, projects_root
from .schema import normalize_custom_fields
from .users import role_at_least

RoleFor = Callable[[str], str]
from .vocab import CONDITIONS, KINDS

VERSION = 1
ID_RE = re.compile(r"^it-[a-z0-9]{8}$")
LOCATION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_ITEMS = 20000
MAX_LOCATIONS = 500
MAX_QUANTITY = 100000
TEXT_FIELDS = {"name": 120, "manufacturer": 120, "model": 120, "template": 128, "serial": 120, "asset_tag": 120,
               "vendor": 120, "currency": 8, "notes": 4000, "owner": 120, "po": 120}
DATE_FIELDS = ("purchase_date", "warranty_until")
HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
MAX_MACS = 8
READ_ONLY = ("id", "created", "updated", "by", "assignment")
MAX_HISTORY = 500
LOCATION_KINDS = ("site", "building", "room", "storage", "rack", "case", "vehicle", "other")


class ShelfError(Exception):
    def __init__(self, status: int, message: str, code: str = "bad_request", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.details = details


def shelf_dir() -> Path:
    return data_root() / "inventory"


def shelf_path() -> Path:
    return shelf_dir() / "shelf.json"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _empty() -> Dict[str, Any]:
    return {"version": VERSION, "items": [], "locations": []}


def load() -> Dict[str, Any]:
    p = shelf_path()
    if not p.is_file():
        return _empty()
    data = load_dict(p)
    if not isinstance(data, dict):
        return _empty()
    data.setdefault("version", VERSION)
    data["items"] = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("id")]
    data["locations"] = [loc for loc in data.get("locations") or [] if isinstance(loc, dict) and loc.get("id")]
    return data


def _save(data: Dict[str, Any]) -> None:
    _atomic_write_json(shelf_path(), data)


def events_path() -> Path:
    return shelf_dir() / "events.jsonl"


def lock() -> Any:
    """Exclusive shelf writer lock (threads and processes). Take it before any project lock."""
    return project_lock(shelf_dir())


# ------------------------------------------------------------------ validation


def is_serialized(item: Dict[str, Any]) -> bool:
    """One identifiable unit: a serial, asset tag, hostname or MAC address."""
    return bool(str(item.get("serial") or "").strip() or str(item.get("asset_tag") or "").strip()
                or str(item.get("hostname") or "").strip() or item.get("macs"))


def clean_item(raw: Dict[str, Any], base: Optional[Dict[str, Any]] = None, locations: Iterable[str] = ()) -> Dict[str, Any]:
    """``base`` (a stored item or {}) patched with ``raw``; ShelfError 400 on a bad value."""
    if not isinstance(raw, dict):
        raise ShelfError(400, "expected an item object")
    out = copy.deepcopy(base or {})
    for key, cap in TEXT_FIELDS.items():
        if key in raw:
            v = raw.get(key)
            if v is None:
                v = ""
            if not isinstance(v, (str, int, float)) or isinstance(v, bool):
                raise ShelfError(400, f"{key} must be a string", "bad_type", {"field": key})
            out[key] = str(v).strip()[:cap]
    if "category" in raw:
        cat = str(raw.get("category") or "")
        if cat and cat not in asset_types.CATEGORY_IDS:
            raise ShelfError(400, f"unknown category '{cat}'", "bad_enum", {"field": "category"})
        out["category"] = cat
    if "kind" in raw:
        k = str(raw.get("kind") or "other")
        if k not in KINDS:
            raise ShelfError(400, f"unknown kind '{k}'", "bad_enum", {"field": "kind"})
        out["kind"] = k
    elif not out.get("kind") and out.get("category"):
        out["kind"] = asset_types.default_kind(out["category"])
    if "lifecycle" in raw:
        lc = str(raw.get("lifecycle") or "")
        if lc and lc not in asset_types.LIFECYCLE_IDS:
            raise ShelfError(400, f"unknown lifecycle state '{lc}'", "bad_enum", {"field": "lifecycle"})
        out["lifecycle"] = "" if lc == asset_types.DEFAULT_LIFECYCLE else lc
    if "hostname" in raw:
        hn = raw.get("hostname")
        hn = "" if hn is None else str(hn).strip()
        if hn and not HOSTNAME_RE.match(hn):
            raise ShelfError(400, "hostname must be letters, digits, hyphens and dots", "bad_value", {"field": "hostname"})
        out["hostname"] = hn
    if "macs" in raw:
        vals = raw.get("macs")
        if isinstance(vals, str):
            vals = [v for v in re.split(r"[\s,;]+", vals) if v]
        if vals is None:
            vals = []
        if not isinstance(vals, list) or len(vals) > MAX_MACS:
            raise ShelfError(400, f"macs must be a list of at most {MAX_MACS} MAC addresses", "bad_value", {"field": "macs"})
        macs: List[str] = []
        for v in vals:
            m = normalize_mac(str(v)) if isinstance(v, str) else None
            if not m:
                raise ShelfError(400, f"'{v}' is not a MAC address", "bad_value", {"field": "macs"})
            if m not in macs:
                macs.append(m)
        out["macs"] = macs
    if "ip" in raw:
        ip = raw.get("ip")
        ip = "" if ip is None else str(ip).strip()
        if ip:
            try:
                ip = str(ipaddress.ip_address(ip))
            except ValueError:
                raise ShelfError(400, f"'{ip}' is not an IP address", "bad_value", {"field": "ip"})
        out["ip"] = ip
    if "condition" in raw:
        c = str(raw.get("condition") or "")
        if c and c not in CONDITIONS:
            raise ShelfError(400, f"unknown condition '{c}'", "bad_enum", {"field": "condition"})
        out["condition"] = c
    if "location" in raw:
        loc = str(raw.get("location") or "")
        if loc and loc not in set(locations):
            raise ShelfError(400, f"unknown location '{loc}'", "bad_ref", {"field": "location"})
        out["location"] = loc
    for key in DATE_FIELDS:
        if key in raw:
            d = str(raw.get(key) or "")
            if d and not DATE_RE.match(d):
                raise ShelfError(400, f"{key} must be YYYY-MM-DD", "bad_date", {"field": key})
            out[key] = d
    if "cost" in raw:
        c = raw.get("cost")
        if c in (None, ""):
            out.pop("cost", None)
        else:
            try:
                n = float(c)
            except (TypeError, ValueError):
                raise ShelfError(400, "cost must be a number", "bad_type", {"field": "cost"})
            if n < 0 or n != n:
                raise ShelfError(400, "cost must be ≥ 0", "bad_value", {"field": "cost"})
            out["cost"] = n
    if "quantity" in raw:
        q = raw.get("quantity")
        if isinstance(q, bool) or not isinstance(q, (int, float, str)):
            raise ShelfError(400, "quantity must be a whole number", "bad_type", {"field": "quantity"})
        try:
            qn = int(str(q).strip())
        except ValueError:
            raise ShelfError(400, "quantity must be a whole number", "bad_type", {"field": "quantity"})
        if qn < 1 or qn > MAX_QUANTITY:
            raise ShelfError(400, f"quantity must be 1–{MAX_QUANTITY}", "bad_value", {"field": "quantity"})
        out["quantity"] = qn
    if "fields" in raw:
        f = normalize_custom_fields(raw.get("fields"))
        if f:
            out["fields"] = f
        else:
            out.pop("fields", None)
    if "archived" in raw:
        out["archived"] = raw.get("archived") is True
    out.setdefault("kind", "other")
    if "specs" in raw or "category" in raw or "kind" in raw:
        try:
            specs = asset_types.clean_specs(asset_types.effective_category(out), raw.get("specs"), out.get("specs"))
        except asset_types.SpecError as e:
            raise ShelfError(400, str(e), "bad_spec", {"field": "specs", "key": e.key})
        if specs:
            out["specs"] = specs
        else:
            out.pop("specs", None)
    out.setdefault("quantity", 1)
    if not out.get("name"):
        out["name"] = " ".join(x for x in (out.get("manufacturer"), out.get("model")) if x).strip()[:120]
    if not out.get("name"):
        raise ShelfError(400, "name is required (or a manufacturer and model)", "bad_value", {"field": "name"})
    if is_serialized(out) and int(out.get("quantity") or 1) != 1:
        raise ShelfError(400, "an item with a serial, asset tag, hostname or MAC is one unit (quantity 1); add a pool without them for several",
                         "serialized_quantity", {"field": "quantity"})
    for k in [k for k, v in out.items() if (v in ("", None) or v == []) and k not in ("id",)]:
        out.pop(k, None)
    out.setdefault("quantity", 1)
    return out


def _identity_clash(items: List[Dict[str, Any]], item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Another live item with the same asset tag, or the same manufacturer + serial (case-insensitive)."""
    tag = str(item.get("asset_tag") or "").strip().lower()
    serial = str(item.get("serial") or "").strip().lower()
    manu = str(item.get("manufacturer") or "").strip().lower()
    host = str(item.get("hostname") or "").strip().lower()
    macs = set(item.get("macs") or [])
    for other in items:
        if other.get("id") == item.get("id") or other.get("archived"):
            continue
        if tag and str(other.get("asset_tag") or "").strip().lower() == tag:
            return {"field": "asset_tag", "item": other["id"], "name": other.get("name", "")}
        if serial and str(other.get("serial") or "").strip().lower() == serial and str(other.get("manufacturer") or "").strip().lower() == manu:
            return {"field": "serial", "item": other["id"], "name": other.get("name", "")}
        if host and str(other.get("hostname") or "").strip().lower() == host:
            return {"field": "hostname", "item": other["id"], "name": other.get("name", "")}
        shared = macs.intersection(other.get("macs") or [])
        if shared:
            return {"field": "macs", "item": other["id"], "name": other.get("name", ""), "mac": sorted(shared)[0]}
    return None


def _clash_message(clash: Dict[str, Any]) -> str:
    what = {"asset_tag": "asset tag", "serial": "serial", "hostname": "hostname", "macs": "MAC address"}.get(clash["field"], clash["field"])
    return f"another item ({clash.get('name') or clash['item']}) already has this {what}"


def clean_locations(raw: Any, items: Iterable[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
    """Validate a whole location list (ShelfError 400 / 409 ``location_in_use``)."""
    if not isinstance(raw, list):
        raise ShelfError(400, "locations must be a list")
    if len(raw) > MAX_LOCATIONS:
        raise ShelfError(400, f"at most {MAX_LOCATIONS} locations")
    out: List[Dict[str, Any]] = []
    seen = set()
    for loc in raw:
        if not isinstance(loc, dict):
            raise ShelfError(400, "a location must be an object")
        lid = str(loc.get("id") or "").strip()
        if not LOCATION_ID_RE.match(lid) or lid in seen:
            raise ShelfError(400, f"bad or duplicate location id '{lid}'", "bad_value", {"location": lid})
        seen.add(lid)
        name = str(loc.get("name") or "").strip()[:120] or lid
        ent: Dict[str, Any] = {"id": lid, "name": name}
        parent = str(loc.get("parent") or "").strip()
        if parent:
            ent["parent"] = parent
        kind = str(loc.get("kind") or "").strip()
        if kind:
            if kind not in LOCATION_KINDS:
                raise ShelfError(400, f"unknown location kind '{kind}'", "bad_enum", {"location": lid})
            ent["kind"] = kind
        if loc.get("temporary") is True:
            ent["temporary"] = True
        due = str(loc.get("due") or "").strip()
        if due:
            if not DATE_RE.match(due):
                raise ShelfError(400, "due must be YYYY-MM-DD", "bad_date", {"location": lid})
            ent["due"] = due
        notes = str(loc.get("notes") or "").strip()[:2000]
        if notes:
            ent["notes"] = notes
        out.append(ent)
    by_id = {loc["id"]: loc for loc in out}
    for loc in out:
        hops, cur = 0, loc.get("parent")
        while cur:
            if cur not in by_id:
                raise ShelfError(400, f"location '{loc['id']}' has an unknown parent '{cur}'", "bad_ref", {"location": loc["id"]})
            if cur == loc["id"] or hops > MAX_LOCATIONS:
                raise ShelfError(400, f"location '{loc['id']}' is its own ancestor", "bad_ref", {"location": loc["id"]})
            cur = by_id[cur].get("parent")
            hops += 1
    used = sorted({str(i.get("location")) for i in items if i.get("location") and i.get("location") not in by_id})
    if used:
        raise ShelfError(409, "items still use these locations; move them first", "location_in_use", {"locations": used})
    return out


def location_path(locations: List[Dict[str, Any]], lid: str) -> str:
    """``Building › Room › Shelf`` for a location id ('' when unknown)."""
    by_id = {loc.get("id"): loc for loc in locations}
    parts: List[str] = []
    cur, hops = lid, 0
    while cur and cur in by_id and hops <= MAX_LOCATIONS:
        parts.append(str(by_id[cur].get("name") or cur))
        cur = by_id[cur].get("parent")
        hops += 1
    return " \u203a ".join(reversed(parts))


def new_item_id(taken: Iterable[str]) -> str:
    used = set(taken)
    while True:
        iid = "it-" + secrets.token_hex(4)
        if iid not in used:
            return iid


# ------------------------------------------------------------------ CRUD


def get_item(item_id: str) -> Optional[Dict[str, Any]]:
    for it in load()["items"]:
        if it.get("id") == item_id:
            return it
    return None


def create_item(raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    with lock():
        data = load()
        if len(data["items"]) >= MAX_ITEMS:
            raise ShelfError(400, f"the shelf holds at most {MAX_ITEMS} items")
        body = {k: v for k, v in raw.items() if k not in READ_ONLY}
        item = clean_item(body, {}, [loc["id"] for loc in data["locations"]])
        item["id"] = new_item_id(i["id"] for i in data["items"])
        clash = _identity_clash(data["items"], item)
        if clash:
            raise ShelfError(409, _clash_message(clash), "duplicate_unit", clash)
        item["created"] = item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"].append(_ordered(item))
        _save(data)
        log_event(item["id"], "created", author)
        return item


def _find(data: Dict[str, Any], item_id: str) -> int:
    for n, cur in enumerate(data["items"]):
        if cur.get("id") == item_id:
            return n
    raise ShelfError(404, "no such shelf item", "not_found")


def update_item(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        body = {k: v for k, v in raw.items() if k not in READ_ONLY}
        item = clean_item(body, cur, [loc["id"] for loc in data["locations"]])
        item["id"] = item_id
        clash = _identity_clash(data["items"], item)
        if clash:
            raise ShelfError(409, _clash_message(clash), "duplicate_unit", clash)
        if cur.get("assignment") and int(item.get("quantity") or 1) != 1:
            raise ShelfError(409, "check the unit in before turning it into a pool", "checked_out")
        changes = _diff(cur, item)
        if not changes:
            return cur
        item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"][n] = _ordered(item)
        _save(data)
        archived = changes.pop("archived", None)
        if changes:
            log_event(item_id, "updated", author, changes=changes)
        if archived is not None:
            log_event(item_id, "archived" if item.get("archived") else "restored", author)
        return item


def purge_item(item_id: str, author: str = "") -> None:
    """Delete for good; 409 ``in_use`` while any project (live or draft) still places it. Its history stays."""
    with lock():
        data = load()
        n = _find(data, item_id)
        units = sum(r["count"] for r in _placements().get(item_id, []))
        if units:
            raise ShelfError(409, "projects still place this item; remove those devices or archive the item", "in_use", {"units": units})
        name = data["items"][n].get("name", "")
        del data["items"][n]
        _save(data)
        log_event(item_id, "purged", author, note=name)


# ------------------------------------------------------------------ check-out / check-in


def checkout(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """Assign one unit to a person (``to``, optional Fathom ``user``, ``location``, ``due``, ``note``).
    A unit placed on a live project is refused unless ``force`` (it then shows as double-booked)."""
    if not isinstance(raw, dict):
        raise ShelfError(400, "expected an object")
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        if cur.get("archived"):
            raise ShelfError(409, "this item is archived; restore it first", "archived")
        if int(cur.get("quantity") or 1) != 1:
            raise ShelfError(409, "check out a single unit: give the unit its own item (serial or asset tag)", "pool_checkout")
        if cur.get("assignment"):
            raise ShelfError(409, f"already checked out to {cur['assignment'].get('to', '')}", "checked_out", {"to": cur["assignment"].get("to", "")})
        if cur.get("lifecycle") in asset_types.NOT_DEPLOYABLE:
            raise ShelfError(409, f"this item is {cur['lifecycle']}; change its lifecycle first", "not_deployable", {"lifecycle": cur["lifecycle"]})
        placed_live = _live_units(item_id)
        if placed_live and raw.get("force") is not True:
            raise ShelfError(409, "this unit is placed in a live project; check it out anyway to double-book it", "double_booked",
                             {"quantity": 1, "allocated": placed_live, "available": 0, "requested": 1})
        to = str(raw.get("to") or "").strip()[:120]
        if not to:
            raise ShelfError(400, "say who the unit is checked out to", "bad_value", {"field": "to"})
        asg: Dict[str, Any] = {"to": to, "since": _now()}
        user = str(raw.get("user") or "").strip()[:64]
        if user:
            asg["user"] = user
        due = str(raw.get("due") or "").strip()
        if due:
            if not DATE_RE.match(due):
                raise ShelfError(400, "due must be YYYY-MM-DD", "bad_date", {"field": "due"})
            asg["due"] = due
        note = str(raw.get("note") or "").strip()[:500]
        if note:
            asg["note"] = note
        patch: Dict[str, Any] = {}
        if raw.get("location") not in (None, ""):
            patch["location"] = raw.get("location")
        item = clean_item(patch, cur, [loc["id"] for loc in data["locations"]])
        item["assignment"] = asg
        if not item.get("lifecycle"):
            item["lifecycle"] = "in_use"
        item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"][n] = _ordered(item)
        _save(data)
        log_event(item_id, "checked_out", author, to=to, due=due, note=note)
        return item


def checkin(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """Return a checked-out unit; optional ``location``, ``condition``, ``note``."""
    if not isinstance(raw, dict):
        raise ShelfError(400, "expected an object")
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        asg = cur.get("assignment")
        if not asg:
            raise ShelfError(409, "this unit is not checked out", "not_checked_out")
        patch = {k: raw[k] for k in ("location", "condition") if raw.get(k) not in (None, "")}
        item = clean_item(patch, cur, [loc["id"] for loc in data["locations"]])
        item.pop("assignment", None)
        if item.get("lifecycle") == "in_use":
            item.pop("lifecycle")
        item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"][n] = _ordered(item)
        _save(data)
        note = str(raw.get("note") or "").strip()[:500]
        log_event(item_id, "checked_in", author, to=str(asg.get("to") or ""), note=note,
                  changes=_diff({k: cur.get(k) for k in patch}, {k: item.get(k) for k in patch}) or None)
        return item


# ------------------------------------------------------------------ history


_DIFF_SKIP = ("updated", "by", "created", "assignment")


def _short(v: Any) -> Any:
    if isinstance(v, str) and len(v) > 200:
        return v[:199] + "\u2026"
    return v


def _diff(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, List[Any]]:
    """``{field: [old, new]}`` for every changed field (``None`` = absent); specs and fields by key."""
    out: Dict[str, List[Any]] = {}
    for k in sorted(set(old) | set(new)):
        if k in _DIFF_SKIP:
            continue
        a, b = old.get(k), new.get(k)
        if k in ("specs", "fields") and (isinstance(a, dict) or isinstance(b, dict)):
            a, b = a or {}, b or {}
            for sk in sorted(set(a) | set(b)):
                if a.get(sk) != b.get(sk):
                    out[f"{k}.{sk}"] = [_short(a.get(sk)), _short(b.get(sk))]
            continue
        if a != b:
            out[k] = [_short(a), _short(b)]
    return out


def log_event(item_id: str, action: str, author: str = "", **extra: Any) -> Dict[str, Any]:
    """Append one event to ``events.jsonl`` (caller holds ``lock()``; empty extras are left out)."""
    ev: Dict[str, Any] = {"at": _now(), "item": item_id, "action": action}
    if author:
        ev["by"] = author
    ev.update({k: v for k, v in extra.items() if v not in (None, "", {}, [])})
    path = events_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(ev, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    return ev


def _read_events(item_id: str) -> List[Dict[str, Any]]:
    path = events_path()
    if not path.is_file():
        return []
    out: List[Dict[str, Any]] = []
    needle = '"item": "%s"' % item_id
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if needle not in line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("item") == item_id:
                out.append(ev)
    return out


PROJECT_ID_FILE = "project-id"


def project_id(name: str, create: bool = False) -> str:
    """A random id kept in the project folder: it moves with the folder through trash and restore and is in
    backups, while a new project under a reused name (or a duplicate) has none or another. ``create`` writes
    one when missing; call it under the shelf lock."""
    if not name or "/" in name or name.startswith("."):
        return ""
    pdir = projects_root() / name
    path = pdir / PROJECT_ID_FILE
    try:
        pid = path.read_text(encoding="utf-8").strip()
    except OSError:
        pid = ""
    if pid or not create or not pdir.is_dir():
        return pid
    pid = secrets.token_hex(8)
    tmp = pdir / (PROJECT_ID_FILE + ".tmp")
    tmp.write_text(pid + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return pid


def restricted_tag(name: str) -> Optional[str]:
    """For the ``restricted`` field of a placement event: the project's id while it is members only."""
    return (project_id(name, create=True) or None) if members_only(name) else None


def _event_visible(ev: Dict[str, Any], role_for: Optional[RoleFor]) -> bool:
    """Whether the caller may see the project of a placement event. An event logged while its project was
    members only carries that project's id (``restricted``) and shows the project to admins, and to callers
    who can view it only while that same project folder is still members only: a trashed or purged project
    leaves no ``access.json`` and a reused name is another project, so neither may reveal a private name."""
    name = str(ev.get("project") or "")
    tag = ev.get("restricted")
    if tag:
        if role_for is not None and role_at_least(str(role_for("") or ""), "admin"):
            return True
        return (isinstance(tag, str) and members_only(name) and project_id(name) == tag
                and can_view(role_for, name))
    return can_view(role_for, name)


def item_history(item_id: str, role_for: Optional[RoleFor], limit: int = MAX_HISTORY) -> List[Dict[str, Any]]:
    """Newest first. Events about a project the caller cannot see keep their action and count only."""
    out: List[Dict[str, Any]] = []
    for ev in reversed(_read_events(item_id)):
        if ev.get("project") and not _event_visible(ev, role_for):
            ev = {k: v for k, v in ev.items() if k not in ("project", "title", "device", "name", "room", "restricted")}
            ev["hidden"] = True
        out.append(ev)
        if len(out) >= max(1, limit):
            break
    return out


def set_locations(raw: Any) -> List[Dict[str, Any]]:
    with lock():
        data = load()
        data["locations"] = clean_locations(raw, data["items"])
        _save(data)
        return data["locations"]


_ORDER = ("id", "name", "category", "kind", "manufacturer", "model", "template", "quantity", "serial", "asset_tag", "hostname", "macs", "ip",
          "lifecycle", "condition", "location", "owner", "assignment", "vendor", "cost", "currency", "purchase_date", "warranty_until", "po",
          "specs", "fields", "notes", "archived", "created", "updated", "by")


def _ordered(item: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: item[k] for k in _ORDER if k in item}
    out.update({k: v for k, v in item.items() if k not in out})
    return out


# ------------------------------------------------------------------ allocations

_SCAN_LOCK = threading.Lock()
_SCAN_CACHE: Dict[str, Tuple[Tuple[int, int], Dict[str, Any]]] = {}


def _scan_project(name: str) -> Optional[Dict[str, Any]]:
    """{title, mode, rows: [{item, count, device, name, room, status}]} for one project, cached on mtime."""
    pf = find_project_file(projects_root() / name)
    if pf is None:
        return None
    try:
        st = pf.stat()
    except OSError:
        return None
    key = str(pf)
    stamp = (st.st_mtime_ns, st.st_size)
    with _SCAN_LOCK:
        hit = _SCAN_CACHE.get(key)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    try:
        raw = load_dict(pf)
    except Exception:
        return None
    settings = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    rows: List[Dict[str, Any]] = []
    for d in raw.get("devices") or [] if raw.get("fathom") == 2 else []:
        if not isinstance(d, dict) or d.get("auto") is True:
            continue
        inv = d.get("inventory") if isinstance(d.get("inventory"), dict) else {}
        iid = inv.get("item")
        if not isinstance(iid, str) or not iid:
            continue
        rows.append({"item": iid, "count": device_count(d), "device": str(d.get("id") or ""), "name": str(d.get("name") or ""),
                     "room": str(d.get("room") or ""), "status": str(d.get("status") or "installed")})
    out = {"title": str((raw.get("meta") or {}).get("title") or "") if isinstance(raw.get("meta"), dict) else "",
           "mode": "draft" if settings.get("inventory_mode") == "draft" else "live", "rows": rows}
    with _SCAN_LOCK:
        if len(_SCAN_CACHE) > 512:
            _SCAN_CACHE.clear()
        _SCAN_CACHE[key] = (stamp, out)
    return out


def device_count(dev: Dict[str, Any]) -> int:
    """``device.count`` (absent or bad = 1)."""
    c = dev.get("count")
    if isinstance(c, bool):
        return 1
    try:
        n = int(c)
    except (TypeError, ValueError):
        return 1
    return n if n >= 1 else 1


def _placements(names: Optional[List[str]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """item id → every placement in every project: rows plus ``project``, ``title``, ``mode``."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for name in names if names is not None else list_projects():
        scan = _scan_project(name)
        if scan is None:
            continue
        for r in scan["rows"]:
            ent = dict(r, project=name, title=scan["title"], mode=scan["mode"])
            out.setdefault(r["item"], []).append(ent)
    return out


def can_view(role_for: Optional[RoleFor], project: str) -> bool:
    """Whether the caller may see ``project``: ``role_for(project)`` at viewer or above (``"none"``,
    ``""`` or any unknown role is below it). No ``role_for`` sees nothing."""
    if role_for is None:
        return False
    return role_at_least(str(role_for(project) or ""), "viewer")


def visible_projects(role_for: Optional[RoleFor]) -> List[str]:
    out = []
    for name in list_projects():
        scan = _scan_project(name)
        if scan is not None and can_view(role_for, name):
            out.append(name)
    return out


def allocation(item: Dict[str, Any], placements: List[Dict[str, Any]], role_for: Optional[RoleFor]) -> Dict[str, Any]:
    """Live allocation of one item as the caller (``role_for``) may see it."""
    qty = int(item.get("quantity") or 1)
    live = [p for p in placements if p["mode"] == "live" and p["status"] != "retired"]
    allocated = sum(p["count"] for p in live)
    installed = sum(p["count"] for p in live if p["status"] == "installed")
    deployments: List[Dict[str, Any]] = []
    hidden = 0
    draft = 0
    for p in placements:
        if p["status"] == "retired":
            continue
        if not can_view(role_for, p["project"]):
            if p["mode"] == "live":
                hidden += p["count"]
            continue
        if p["mode"] == "draft":
            draft += p["count"]
        deployments.append({k: p[k] for k in ("project", "title", "device", "name", "room", "count", "status", "mode")})
    deployments.sort(key=lambda d: (d["mode"] != "live", d["project"], d["name"].lower(), d["device"]))
    out_units = 1 if item.get("assignment") else 0
    conflict = ""
    if (is_serialized(item) and (len(live) > 1 or allocated > 1)) or (out_units and allocated):
        conflict = "double_booked"
    elif allocated > qty:
        conflict = "over_allocated"
    return {"quantity": qty, "allocated": allocated, "installed": installed, "reserved": allocated - installed, "checked_out": out_units,
            "available": qty - allocated - out_units, "draft": draft, "hidden": hidden, "conflict": conflict, "deployments": deployments}


def _live_units(item_id: str) -> int:
    return sum(p["count"] for p in _placements().get(item_id, []) if p["mode"] == "live" and p["status"] != "retired")


def _view(it: Dict[str, Any], locations: List[Dict[str, Any]], placements: List[Dict[str, Any]], role_for: Optional[RoleFor]) -> Dict[str, Any]:
    return dict(it, allocation=allocation(it, placements, role_for), location_path=location_path(locations, str(it.get("location") or "")),
                serialized=is_serialized(it), category=asset_types.effective_category(it),
                lifecycle=str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE))


def listing(role_for: Optional[RoleFor], include_archived: bool = False) -> Dict[str, Any]:
    """The shelf as the caller (``role_for``) sees it: items with live allocations, locations, totals."""
    data = load()
    place = _placements()
    items = []
    totals = {"items": 0, "units": 0, "allocated": 0, "installed": 0, "reserved": 0, "available": 0, "conflicts": 0, "archived": 0,
              "checked_out": 0, "overdue": 0}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for it in data["items"]:
        if it.get("archived"):
            totals["archived"] += 1
            if not include_archived:
                continue
        row = _view(it, data["locations"], place.get(it["id"], []), role_for)
        a = row["allocation"]
        items.append(row)
        if not it.get("archived"):
            totals["items"] += 1
            totals["units"] += a["quantity"]
            totals["allocated"] += a["allocated"]
            totals["installed"] += a["installed"]
            totals["reserved"] += a["reserved"]
            totals["available"] += max(0, a["available"])
            totals["conflicts"] += 1 if a["conflict"] else 0
            totals["checked_out"] += a["checked_out"]
            due = str((it.get("assignment") or {}).get("due") or "")
            totals["overdue"] += 1 if due and due < today else 0
    return {"items": items, "locations": data["locations"], "totals": totals}


def item_view(item_id: str, role_for: Optional[RoleFor]) -> Dict[str, Any]:
    data = load()
    for it in data["items"]:
        if it.get("id") == item_id:
            return _view(it, data["locations"], _placements().get(item_id, []), role_for)
    raise ShelfError(404, "no such shelf item", "not_found")


# ------------------------------------------------------------------ placing an item in a project


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return (s or "device")[:48].strip("-") or "device"


def _free_id(doc: Dict[str, Any], base: str) -> str:
    taken = {str(d.get("id")) for d in doc.get("devices") or [] if isinstance(d, dict)}
    taken |= {str(c.get("id")) for c in doc.get("extra_cards") or [] if isinstance(c, dict)}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


PLACE_STATUSES = ("planned", "spare", "installed")


def device_for(item: Dict[str, Any], doc: Dict[str, Any], *, count: int = 1, room: str = "", name: str = "",
               status: str = "planned") -> Dict[str, Any]:
    """The device a placement adds: the item's library template when it has one, else a bare device;
    ``inventory.item`` links it back. ``status`` starts ``planned`` (reserved) unless the caller says
    ``spare`` or ``installed``. Never carries a ``short_code`` (the project assigns its own)."""
    label = (name or item.get("name") or "Device").strip()[:120]
    dev_id = _free_id(doc, _slug(label))
    t = library.get_template(str(item.get("template") or ""), doc) if item.get("template") else None
    if t:
        dev = library.instantiate(t, device_id=dev_id, name=label, room=room, count=count)
    else:
        dev = {"id": dev_id, "name": label, "kind": str(item.get("kind") or "other"), "room": room, "ports": []}
        for k in ("manufacturer", "model"):
            if item.get(k):
                dev[k] = item[k]
        if count > 1:
            dev["count"] = int(count)
    inv: Dict[str, Any] = {"item": item["id"]}
    if is_serialized(item):
        for k in ("serial", "asset_tag"):
            if item.get(k):
                inv[k] = item[k]
    for k in ("condition", "vendor", "cost", "currency", "purchase_date", "warranty_until", "po"):
        if item.get(k) not in (None, ""):
            inv[k] = item[k]
    dev["inventory"] = inv
    dev["status"] = status if status in PLACE_STATUSES else "planned"
    dev.pop("short_code", None)
    return dev


def check_placement(item: Dict[str, Any], count: int, force: bool = False, draft: bool = False) -> Dict[str, Any]:
    """ShelfError when ``count`` more units of ``item`` cannot go live; returns the global numbers.
    A placement in a draft project (``draft``) never counts, so it is never refused for availability."""
    if item.get("archived"):
        raise ShelfError(409, "this item is archived; restore it on the shelf first", "archived")
    if count < 1 or count > MAX_QUANTITY:
        raise ShelfError(400, "count must be a whole number ≥ 1", "bad_value", {"field": "count"})
    if is_serialized(item) and count != 1:
        raise ShelfError(400, "a serialized item is one unit; place it with count 1", "serialized_quantity", {"field": "count"})
    lc = str(item.get("lifecycle") or "")
    if lc in asset_types.NOT_DEPLOYABLE:
        raise ShelfError(409, f"this item is {lc}; it cannot be placed", "not_deployable", {"lifecycle": lc})
    if lc in asset_types.NOT_READY and not force:
        raise ShelfError(409, f"this item is {lc.replace('_', ' ')}; place it anyway to plan with it", "not_ready", {"lifecycle": lc})
    allocated = _live_units(item["id"])
    out_units = 1 if item.get("assignment") else 0
    qty = int(item.get("quantity") or 1)
    available = qty - allocated - out_units
    if not force and not draft and count > available:
        code = "double_booked" if is_serialized(item) or out_units else "over_allocated"
        raise ShelfError(409, f"only {max(0, available)} of {qty} free on the shelf", code,
                         {"quantity": qty, "allocated": allocated, "available": max(0, available), "requested": count})
    return {"quantity": qty, "allocated": allocated, "available": available}
