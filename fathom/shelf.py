"""Equipment shelf: the organisation-wide inventory that lives outside every project
(SPEC §4.14, §5.19, FR-SHELF).

Layout::

    <data>/inventory/shelf.json   {"version": 1, "items": [Item], "locations": [Location], "sequences": {prefix: n}}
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
import calendar
import json
import os
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import asset_types, inventory_catalog, inventory_racks, library, people
from .access import members_only
from .inventory_access import FINANCIAL
from .inventory_store import InventoryError, diff as _diff, events_path, lock, log_event, now as _now, read_cached, shelf_dir
from .network import normalize_mac
from .project import _atomic_write_json, find_project_file, list_projects, load_dict, projects_root
from .schema import normalize_custom_fields
from .users import role_at_least

RoleFor = Callable[[str], str]
from .vocab import CONDITIONS, KINDS

VERSION = 1
ID_RE = re.compile(r"^it-[a-z0-9]{8}$")
LOCATION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_ITEMS = 50000
MAX_BULK = 500
MAX_BATCH = 5000
MAX_PAGE = 500
MAX_LOCATIONS = 500
MAX_QUANTITY = 100000
TEXT_FIELDS = {"name": 120, "manufacturer": 120, "model": 120, "template": 128, "serial": 120, "asset_tag": 120,
               "vendor": 120, "currency": 8, "notes": 4000, "owner": 120, "po": 120, "invoice": 120}
DATE_FIELDS = ("purchase_date", "warranty_until", "in_service_date", "eol_date")
MONEY_FIELDS = ("cost", "replacement_cost")
DEPRECIATION_METHODS = ("straight_line", "none")
# Cleared on clone: what makes a unit this unit, plus its circulation and disposal state.
IDENTITY_FIELDS = ("serial", "asset_tag", "hostname", "macs", "ip", "assignment", "disposal", "assigned_person", "kit", "kit_contents", "audited", "rack_u")
HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
MAX_MACS = 8
READ_ONLY = ("id", "created", "updated", "by", "assignment", "disposal", "photo", "kit", "kit_contents", "audited")
MAX_HISTORY = 500
LOCATION_KINDS = ("site", "building", "room", "storage", "rack", "case", "vehicle", "other")


class ShelfError(InventoryError):
    pass


def shelf_path() -> Path:
    return shelf_dir() / "shelf.json"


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


def snapshot() -> Dict[str, Any]:
    """The shelf for reading: parsed once per change and shared, so callers must not mutate it (writers use
    ``load()`` under the lock)."""
    data = read_cached(shelf_path())
    if not isinstance(data, dict):
        return _empty()
    return {"items": [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("id")],
            "locations": [loc for loc in data.get("locations") or [] if isinstance(loc, dict) and loc.get("id")],
            "sequences": data.get("sequences") if isinstance(data.get("sequences"), dict) else {}}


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
    tree = inventory_catalog.tree()
    if "category" in raw:
        cat = str(raw.get("category") or "")
        node = tree.get(cat)
        if cat and node is None:
            raise ShelfError(400, f"unknown category '{cat}'", "bad_enum", {"field": "category"})
        if node is not None and node["tracking"] == "stock":
            raise ShelfError(400, f"{node['path']} is tracked as stock, not as assets", "stock_category", {"field": "category"})
        if node is not None and node["retired"] and cat != out.get("category"):
            raise ShelfError(400, f"{node['path']} is retired", "retired_category", {"field": "category"})
        out["category"] = cat
    if "kind" in raw:
        k = str(raw.get("kind") or "other")
        if k not in KINDS:
            raise ShelfError(400, f"unknown kind '{k}'", "bad_enum", {"field": "kind"})
        out["kind"] = k
    elif not out.get("kind") and out.get("category"):
        out["kind"] = asset_types.default_kind(out["category"], tree)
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
        if loc != (base or {}).get("location", "") and "rack_u" not in raw:
            out.pop("rack_u", None)
        out["location"] = loc
    if "rack_u" in raw:
        ru = inventory_racks.clean_rack_u(raw.get("rack_u"))
        if ru:
            out["rack_u"] = ru
        else:
            out.pop("rack_u", None)
    for key in DATE_FIELDS:
        if key in raw:
            d = str(raw.get(key) or "")
            if d and not DATE_RE.match(d):
                raise ShelfError(400, f"{key} must be YYYY-MM-DD", "bad_date", {"field": key})
            out[key] = d
    for key in MONEY_FIELDS:
        if key not in raw:
            continue
        c = raw.get(key)
        if c in (None, ""):
            out.pop(key, None)
            continue
        try:
            n = float(c)
        except (TypeError, ValueError):
            raise ShelfError(400, f"{key} must be a number", "bad_type", {"field": key})
        if n < 0 or n != n or n == float("inf"):
            raise ShelfError(400, f"{key} must be ≥ 0", "bad_value", {"field": key})
        out[key] = n
    _clean_refs(raw, out, base or {})
    if "depreciation" in raw:
        dep = raw.get("depreciation")
        if dep in (None, "", {}):
            out.pop("depreciation", None)
        else:
            if not isinstance(dep, dict) or dep.get("method", "straight_line") not in DEPRECIATION_METHODS:
                raise ShelfError(400, "depreciation must be {method: straight_line | none, life_months}", "bad_value", {"field": "depreciation"})
            ent: Dict[str, Any] = {"method": dep.get("method", "straight_line")}
            if dep.get("life_months") not in (None, ""):
                life = dep.get("life_months")
                if isinstance(life, bool) or not isinstance(life, int) or not 1 <= life <= 600:
                    raise ShelfError(400, "depreciation.life_months must be 1–600", "bad_value", {"field": "depreciation"})
                ent["life_months"] = life
            out["depreciation"] = ent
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
        if out["archived"]:
            out.pop("rack_u", None)
    out.setdefault("kind", "other")
    if "specs" in raw or "category" in raw or "kind" in raw:
        try:
            specs = asset_types.clean_specs(asset_types.effective_category(out, tree), raw.get("specs"), out.get("specs"), tree)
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


def _clean_refs(raw: Dict[str, Any], out: Dict[str, Any], base: Dict[str, Any]) -> None:
    """Links to people, departments, vendors and the funding-source picklist: an id that exists (an archived
    person or retired value only when it is already the stored one)."""
    checks = (
        ("assigned_person", lambda: {p["id"] for p in people.list_people(include_archived=False)}),
        ("department", lambda: {d["id"] for d in inventory_catalog.records("departments")}),
        ("vendor_id", lambda: {v["id"] for v in inventory_catalog.records("vendors")}),
        ("funding_source", lambda: {v["id"] for v in inventory_catalog.picklist("funding_source") if not v.get("retired")}),
    )
    for key, valid in checks:
        if key not in raw:
            continue
        v = raw.get(key)
        v = "" if v is None else str(v).strip()
        if v and v != base.get(key) and v not in valid():
            raise ShelfError(400, f"unknown {key.replace('_', ' ')} '{v}'", "bad_ref", {"field": key})
        out[key] = v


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
        inventory_racks.clean_rack_fields(loc, ent)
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
    for it in snapshot()["items"]:
        if it.get("id") == item_id:
            return copy.deepcopy(it)
    return None


# ------------------------------------------------------------------ asset tags (FR-AIM-08)


def _tag_settings() -> Tuple[int, str, bool]:
    t = inventory_catalog.settings().get("tags") or {}
    return int(t.get("pad") or 5), str(t.get("separator") if t.get("separator") is not None else "-"), t.get("auto") is not False


def _prefix_of(item: Dict[str, Any], tree: Dict[str, Dict[str, Any]]) -> str:
    node = tree.get(asset_types.effective_category(item, tree))
    return str(node.get("tag_prefix") or "") if node else ""


def _bump_sequences(data: Dict[str, Any], tag: str, tree: Dict[str, Dict[str, Any]]) -> None:
    """A tag typed in a prefix's pattern (``AV-00042``) moves that prefix's sequence past it, so the next
    generated tag never repeats a hand-made one."""
    if not tag:
        return
    _, sep, _ = _tag_settings()
    seq = data.setdefault("sequences", {})
    for prefix in {str(n.get("tag_prefix")) for n in tree.values() if n.get("tag_prefix")}:
        m = re.match("^" + re.escape(prefix) + re.escape(sep) + r"(\d{1,9})$", tag, re.I)
        if m:
            seq[prefix] = max(int(seq.get(prefix) or 0), int(m.group(1)))


def _next_tag(data: Dict[str, Any], item: Dict[str, Any], tree: Dict[str, Dict[str, Any]], taken: set) -> str:
    """The next ``<prefix><sep><n>`` for the item's top-level category ('' without a prefix). Sequences only
    grow, so a tag is never handed out twice, also after archive or purge."""
    prefix = _prefix_of(item, tree)
    if not prefix:
        return ""
    pad, sep, _ = _tag_settings()
    seq = data.setdefault("sequences", {})
    n = int(seq.get(prefix) or 0)
    while True:
        n += 1
        tag = f"{prefix}{sep}{str(n).zfill(pad)}"
        if tag.lower() not in taken:
            seq[prefix] = n
            taken.add(tag.lower())
            return tag


def _taken_tags(items: Iterable[Dict[str, Any]]) -> set:
    return {str(i.get("asset_tag") or "").strip().lower() for i in items if i.get("asset_tag")}


def _wants_tag(raw: Dict[str, Any], item: Dict[str, Any]) -> bool:
    """Auto-tag a new single unit (quantity 1, no tag) unless ``auto_tag: false`` or tags are off; pools of
    several stay untagged."""
    return (_tag_settings()[2] and raw.get("auto_tag") is not False and not item.get("asset_tag")
            and int(item.get("quantity") or 1) == 1)


# ------------------------------------------------------------------ CRUD


def _from_template(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Create from a model: manufacturer, model, kind, category and specs the request leaves out come from the
    library template named by ``template`` (the request's own values win; specs merge key by key)."""
    tid = str(raw.get("template") or "").strip()
    t = library.get_template(tid) if tid else None
    if not t:
        return raw
    out = dict(raw)
    for k in ("manufacturer", "model", "kind", "category"):
        if out.get(k) in (None, "") and t.get(k):
            out[k] = t[k]
    if isinstance(t.get("specs"), dict) and t["specs"]:
        out["specs"] = dict(t["specs"], **(raw.get("specs") if isinstance(raw.get("specs"), dict) else {}))
    return out


def _new_items(data: Dict[str, Any], bodies: List[Dict[str, Any]], author: str) -> List[Dict[str, Any]]:
    """Validate, tag and append ``bodies`` to ``data`` (caller holds the lock and saves); events are logged by
    the caller after the save."""
    if len(data["items"]) + len(bodies) > MAX_ITEMS:
        raise ShelfError(400, f"the shelf holds at most {MAX_ITEMS} items")
    tree = inventory_catalog.tree()
    locs = [loc["id"] for loc in data["locations"]]
    taken = _taken_tags(data["items"])
    ids = {i["id"] for i in data["items"]}
    stamp = _now()
    made: List[Dict[str, Any]] = []
    for raw in bodies:
        body = _from_template({k: v for k, v in raw.items() if k not in READ_ONLY and k != "auto_tag"})
        item = clean_item(body, {}, locs)
        if _wants_tag(raw, item):
            item["asset_tag"] = _next_tag(data, item, tree, taken)
        else:
            _bump_sequences(data, str(item.get("asset_tag") or ""), tree)
            if item.get("asset_tag"):
                taken.add(str(item["asset_tag"]).lower())
        item["id"] = new_item_id(ids)
        ids.add(item["id"])
        inventory_racks.check_item(data["items"] + made, data["locations"], item)
        clash = _identity_clash(data["items"] + made, item)
        if clash:
            clash = dict(clash, index=len(made))
            raise ShelfError(409, _clash_message(clash), "duplicate_unit", clash)
        item["created"] = item["updated"] = stamp
        if author:
            item["by"] = author
        made.append(_ordered(item))
    data["items"].extend(made)
    return made


def create_item(raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise ShelfError(400, "expected an item object")
    with lock():
        data = load()
        item = _new_items(data, [raw], author)[0]
        _save(data)
        log_event(item["id"], "created", author)
        return item


def bulk_create(raw: Dict[str, Any], author: str = "") -> List[Dict[str, Any]]:
    """``{item: {…}, count}`` or ``{item, serials: [...]}``: that many units in one write, each with its own tag
    (and serial). 409 ``duplicate_unit`` names the first clashing unit (``details.index``); nothing is saved."""
    if not isinstance(raw, dict) or not isinstance(raw.get("item"), dict):
        raise ShelfError(400, "expected {item: {…}, count | serials}")
    base = raw["item"]
    serials = raw.get("serials")
    if serials is not None:
        if not isinstance(serials, list) or not serials or len(serials) > MAX_BULK:
            raise ShelfError(400, f"serials must be a list of 1–{MAX_BULK} serial numbers", "bad_value", {"field": "serials"})
        clean = [str(x).strip() for x in serials if str(x).strip()]
        if len({x.lower() for x in clean}) != len(clean) or len(clean) != len(serials):
            raise ShelfError(400, "serials must be distinct and not empty", "bad_value", {"field": "serials"})
        bodies = [dict(base, serial=x, quantity=1) for x in clean]
    else:
        count = raw.get("count")
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_BULK:
            raise ShelfError(400, f"count must be 1–{MAX_BULK}", "bad_value", {"field": "count"})
        if count > 1 and base.get("asset_tag"):
            raise ShelfError(400, "leave asset_tag empty to tag several units", "bad_value", {"field": "asset_tag"})
        bodies = [dict(base, quantity=1) for _ in range(count)]
    batch = "bk-" + secrets.token_hex(4)
    with lock():
        data = load()
        made = _new_items(data, bodies, author)
        _save(data)
        for item in made:
            log_event(item["id"], "created", author, batch=batch)
        return made


def clone_item(item_id: str, raw: Dict[str, Any], author: str = "") -> List[Dict[str, Any]]:
    """``count`` (1) copies of an item without its identifiers, check-out, disposal or long-term owner."""
    raw = raw if isinstance(raw, dict) else {}
    count = raw.get("count", 1)
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_BULK:
        raise ShelfError(400, f"count must be 1–{MAX_BULK}", "bad_value", {"field": "count"})
    with lock():
        data = load()
        cur = data["items"][_find(data, item_id)]
        base = {k: copy.deepcopy(v) for k, v in cur.items() if k not in IDENTITY_FIELDS and k not in READ_ONLY and k != "archived"}
        if base.get("lifecycle") in ("in_use", "disposed"):
            base.pop("lifecycle")
        made = _new_items(data, [dict(base) for _ in range(count)], author)
        _save(data)
        for item in made:
            log_event(item["id"], "created", author, source=item_id)
        return made


BATCH_FIELDS = ("location", "department", "assigned_person", "lifecycle", "condition", "owner", "archived")


def batch_update(raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """``{ids, set: {location | department | assigned_person | lifecycle | condition | owner | archived},
    assign_tags?}`` in one write; every id must exist (400 ``bad_ref`` lists the unknown ones)."""
    if not isinstance(raw, dict):
        raise ShelfError(400, "expected an object")
    ids = raw.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > MAX_BATCH or not all(isinstance(i, str) for i in ids):
        raise ShelfError(400, f"ids must be a list of 1–{MAX_BATCH} item ids", "bad_value", {"field": "ids"})
    patch = raw.get("set") or {}
    if not isinstance(patch, dict) or any(k not in BATCH_FIELDS for k in patch):
        raise ShelfError(400, "set may change " + ", ".join(BATCH_FIELDS), "bad_value", {"field": "set"})
    assign = raw.get("assign_tags") is True
    if not patch and not assign:
        raise ShelfError(400, "nothing to change", "bad_value")
    with lock():
        data = load()
        index = {it["id"]: n for n, it in enumerate(data["items"])}
        missing = [i for i in ids if i not in index]
        if missing:
            raise ShelfError(400, "unknown items", "bad_ref", {"items": missing[:50]})
        tree = inventory_catalog.tree()
        locs = [loc["id"] for loc in data["locations"]]
        taken = _taken_tags(data["items"])
        stamp = _now()
        logged: List[Tuple[str, Dict[str, Any]]] = []
        for iid in dict.fromkeys(ids):
            n = index[iid]
            cur = data["items"][n]
            if patch.get("archived") is True and cur.get("assignment") and cur.get("kit_contents"):
                raise ShelfError(409, "check the kit in before archiving it", "checked_out", {"item": iid})
            item = clean_item(patch, cur, locs)
            item["id"] = iid
            if assign and not item.get("asset_tag") and int(item.get("quantity") or 1) == 1 and not item.get("archived"):
                item["asset_tag"] = _next_tag(data, item, tree, taken)
            if cur.get("assignment") and int(item.get("quantity") or 1) != 1:
                raise ShelfError(409, "check the unit in before turning it into a pool", "checked_out", {"item": iid})
            inventory_racks.check_item(data["items"], data["locations"], item)
            changes = _diff(cur, item)
            if not changes:
                continue
            item["updated"] = stamp
            if author:
                item["by"] = author
            data["items"][n] = _ordered(item)
            logged.append((iid, changes))
        follow = kit_follow(data, [iid for iid, _ in logged], stamp, author)
        if logged:
            _save(data)
        for iid, changes in logged:
            log_event(iid, "moved" if set(changes) == {"location"} else "updated", author, changes=changes)
        for iid, action, extra in follow:
            log_event(iid, action, author, **extra)
        return {"updated": len(logged), "items": [iid for iid, _ in logged]}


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
        if item.get("asset_tag") != cur.get("asset_tag"):
            _bump_sequences(data, str(item.get("asset_tag") or ""), inventory_catalog.tree())
        clash = _identity_clash(data["items"], item)
        if clash:
            raise ShelfError(409, _clash_message(clash), "duplicate_unit", clash)
        if cur.get("assignment") and int(item.get("quantity") or 1) != 1:
            raise ShelfError(409, "check the unit in before turning it into a pool", "checked_out")
        inventory_racks.check_item(data["items"], data["locations"], item)
        changes = _diff(cur, item)
        if not changes:
            return cur
        if item.get("archived") and not cur.get("archived") and cur.get("assignment") and cur.get("kit_contents"):
            raise ShelfError(409, "check the kit in before archiving it", "checked_out")
        item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"][n] = _ordered(item)
        follow = kit_follow(data, [item_id], item["updated"], author)
        _save(data)
        archived = changes.pop("archived", None)
        if changes:
            log_event(item_id, "updated", author, changes=changes)
        if archived is not None:
            log_event(item_id, "archived" if item.get("archived") else "restored", author)
        for iid, action, extra in follow:
            log_event(iid, action, author, **extra)
        return data["items"][n]


def set_photo(item_id: str, att_id: Optional[str], author: str = "") -> Dict[str, Any]:
    """Set or clear the asset's header photo (an ``att-…`` id from ``inventory_files``, which checks it)."""
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        if (cur.get("photo") or None) == att_id:
            return copy.deepcopy(cur)
        item = copy.deepcopy(cur)
        if att_id:
            item["photo"] = att_id
        else:
            item.pop("photo", None)
        item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"][n] = _ordered(item)
        _save(data)
        log_event(item_id, "updated", author, changes={"photo": [cur.get("photo"), att_id]})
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
        if data["items"][n].get("assignment") and data["items"][n].get("kit_contents"):
            raise ShelfError(409, "check the kit in before deleting it", "checked_out")
        data["items"][n]["archived"] = True
        follow = kit_follow(data, [item_id], _now(), author)
        del data["items"][_find(data, item_id)]
        _save(data)
        log_event(item_id, "purged", author, note=name)
        for iid, action, extra in follow:
            if iid != item_id:
                log_event(iid, action, author, **extra)


# ------------------------------------------------------------------ kits (FR-AIM-20..23)


KIT_CATEGORY = "kit"


def is_kit(item: Dict[str, Any], tree: Optional[asset_types.Tree] = None) -> bool:
    """An asset in the built-in Kits and cases category (or one that still holds kit contents)."""
    if isinstance(item.get("kit_contents"), dict):
        return True
    t = tree if tree is not None else inventory_catalog.tree()
    node = t.get(asset_types.effective_category(item, t))
    return bool(node) and node.get("top") == KIT_CATEGORY


def kit_follow(data: Dict[str, Any], changed: Iterable[str], stamp: str, author: str = "") -> List[Tuple[str, str, Dict[str, Any]]]:
    """Keep kits and their children consistent after ``changed`` items were edited in ``data`` (caller holds the
    lock and saves): a kit's children move with it; an archived kit is emptied; an archived child leaves its kit.
    Returns the events to log after the save as ``(item id, action, extras)``."""
    by_id = {it["id"]: it for it in data["items"]}
    out: List[Tuple[str, str, Dict[str, Any]]] = []

    def touch(it: Dict[str, Any]) -> None:
        it["updated"] = stamp
        if author:
            it["by"] = author

    for iid in dict.fromkeys(changed):
        it = by_id.get(iid)
        if it is None:
            continue
        contents = it.get("kit_contents")
        if isinstance(contents, dict):
            kids = [by_id[c] for c in contents.get("assets") or [] if c in by_id]
            if it.get("archived"):
                for c in kids:
                    c.pop("kit", None)
                    touch(c)
                    out.append((c["id"], "updated", {"changes": {"kit": [iid, None]}, "note": "kit archived"}))
                it.pop("kit_contents", None)
                continue
            for c in kids:
                if (c.get("location") or "") != (it.get("location") or ""):
                    old = c.get("location")
                    c.pop("rack_u", None)
                    if it.get("location"):
                        c["location"] = it["location"]
                    else:
                        c.pop("location", None)
                    touch(c)
                    out.append((c["id"], "moved", {"changes": {"location": [old, it.get("location")]}, "kit": iid}))
        kid = it.get("kit")
        if kid and it.get("archived"):
            kit = by_id.get(kid)
            it.pop("kit", None)
            if kit is not None and isinstance(kit.get("kit_contents"), dict):
                kit["kit_contents"]["assets"] = [c for c in kit["kit_contents"].get("assets") or [] if c != iid]
                touch(kit)
                out.append((kid, "updated", {"changes": {"kit_contents.assets": [iid, None]}}))
    return out


# ------------------------------------------------------------------ check-out / check-in


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def overdue_before(today: Optional[str] = None) -> str:
    """Loans due before this day are overdue: today less the ``overdue_grace_days`` setting."""
    grace = int(inventory_catalog.settings().get("overdue_grace_days") or 0)
    return _days_after(today or _today(), -grace)


def _borrower(raw: Dict[str, Any], author: str) -> Dict[str, Any]:
    """``{to, person?, user?}`` from ``person`` (a person id, or ``"me"`` for the caller's own record) or
    free text ``to`` (with an optional Fathom ``user``)."""
    pid = str(raw.get("person") or "").strip()
    if pid:
        p = people.person_for_username(author) if pid == "me" else people.get_person(pid)
        if p is None:
            if pid == "me":
                raise ShelfError(400, "your login is not linked to a person record", "no_person", {"field": "person"})
            raise ShelfError(400, f"unknown person '{pid}'", "bad_ref", {"field": "person"})
        if p.get("archived"):
            raise ShelfError(409, f"{p.get('name', pid)} is archived", "archived", {"field": "person"})
        out = {"to": str(p.get("name") or p["id"])[:120], "person": p["id"]}
        if p.get("username"):
            out["user"] = p["username"]
        return out
    to = str(raw.get("to") or "").strip()[:120]
    if not to:
        raise ShelfError(400, "say who the unit is checked out to", "bad_value", {"field": "to"})
    out = {"to": to}
    user = str(raw.get("user") or "").strip()[:64]
    if user:
        out["user"] = user
    return out


Cascade = Callable[..., List[Tuple[str, str, Dict[str, Any]]]]


def _kit_guard(data: Dict[str, Any], cur: Dict[str, Any], cascade: Optional[Cascade]) -> None:
    """A unit whose kit is checked out moves only with the kit; a kit moves only with its children."""
    kid = cur.get("kit")
    if kid:
        kit = next((x for x in data["items"] if x.get("id") == kid), None)
        if kit is not None and kit.get("assignment"):
            raise ShelfError(409, f"this unit belongs to kit {kit.get('asset_tag') or kit.get('name') or kid}, which is checked out; "
                                  "check the kit in", "in_kit", {"kit": kid})
    if isinstance(cur.get("kit_contents"), dict) and cascade is None:
        raise ShelfError(409, "this is a kit; check it out and in as a kit", "is_kit")


def checkout(item_id: str, raw: Dict[str, Any], author: str = "", cascade: Optional[Cascade] = None) -> Dict[str, Any]:
    """Assign one unit to a person: ``person`` (a person record id or ``"me"``) or free text ``to`` (optional
    Fathom ``user``), plus ``location``, ``due`` and ``note``. Without ``due`` the loan is due after the
    ``checkout_days`` setting; ``due: ""`` means no due date. A unit placed on a live project is refused
    unless ``force`` (it then shows as double-booked)."""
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
        _kit_guard(data, cur, cascade)
        if cur.get("lifecycle") in asset_types.NOT_DEPLOYABLE:
            raise ShelfError(409, f"this item is {cur['lifecycle']}; change its lifecycle first", "not_deployable", {"lifecycle": cur["lifecycle"]})
        if cur.get("lifecycle") in asset_types.NOT_READY:
            raise ShelfError(409, f"this item is {cur['lifecycle'].replace('_', ' ')}; mark it available first", "not_ready", {"lifecycle": cur["lifecycle"]})
        placed_live = _live_units(item_id)
        if placed_live and raw.get("force") is not True:
            raise ShelfError(409, "this unit is placed in a live project; check it out anyway to double-book it", "double_booked",
                             {"quantity": 1, "allocated": placed_live, "available": 0, "requested": 1})
        who = _borrower(raw, author)
        to = who["to"]
        asg: Dict[str, Any] = dict(who, since=_now())
        if "due" in raw:
            due = str(raw.get("due") or "").strip()
        else:
            due = _days_after(_today(), int(inventory_catalog.settings().get("checkout_days") or 7))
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
        follow = cascade(data, data["items"][n], raw) if cascade else []
        _save(data)
        log_event(item_id, "checked_out", author, to=to, due=due, note=note, person=who.get("person", ""))
        for iid, action, extra in follow:
            log_event(iid, action, author, **extra)
        return data["items"][n]


def checkin(item_id: str, raw: Dict[str, Any], author: str = "", cascade: Optional[Cascade] = None) -> Dict[str, Any]:
    """Return a checked-out unit; optional ``location``, ``condition``, ``note``. ``damaged: true`` (or
    condition ``broken``) returns it Damaged and In repair and needs a ``note`` saying what is wrong, which
    is logged as a ``damage_reported`` event after the check-in."""
    if not isinstance(raw, dict):
        raise ShelfError(400, "expected an object")
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        asg = cur.get("assignment")
        if not asg:
            raise ShelfError(409, "this unit is not checked out", "not_checked_out")
        if asg.get("kit") or isinstance(cur.get("kit_contents"), dict):
            _kit_guard(data, cur, cascade)
        patch = {k: raw[k] for k in ("location", "condition") if raw.get(k) not in (None, "")}
        damaged = raw.get("damaged") is True or patch.get("condition") == "broken"
        note = str(raw.get("note") or "").strip()[:500]
        if damaged:
            if not note:
                raise ShelfError(400, "say what is damaged", "bad_value", {"field": "note"})
            patch["condition"] = "broken"
        item = clean_item(patch, cur, [loc["id"] for loc in data["locations"]])
        item.pop("assignment", None)
        if item.get("lifecycle") == "in_use":
            item.pop("lifecycle")
        if damaged and item.get("lifecycle") not in ("retired", "disposed"):
            item["lifecycle"] = "in_repair"
        item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"][n] = _ordered(item)
        follow = cascade(data, data["items"][n], raw, asg) if cascade else []
        _save(data)
        if damaged:
            log_event(item_id, "checked_in", author, to=str(asg.get("to") or ""))
            log_event(item_id, "damage_reported", author, note=note, changes=_diff(cur, {k: v for k, v in item.items() if k != "assignment"}) or None)
        else:
            log_event(item_id, "checked_in", author, to=str(asg.get("to") or ""), note=note,
                      changes=_diff({k: cur.get(k) for k in patch}, {k: item.get(k) for k in patch}) or None)
        for iid, action, extra in follow:
            log_event(iid, action, author, **extra)
        return data["items"][n]


def my_items(username: str) -> Dict[str, Any]:
    """What ``username`` has checked out: loans whose person record is linked to the login, or that name
    the login as ``user``. ``{person, items: [{id, name, asset_tag, category, photo, since, due, overdue}]}``."""
    me = people.person_for_username(username) if username else None
    cutoff = overdue_before()
    rows = []
    tree = inventory_catalog.tree()
    for it in snapshot()["items"]:
        a = it.get("assignment") or {}
        if not a or it.get("archived") or a.get("kit"):
            continue
        if not ((me and a.get("person") == me["id"]) or (username and a.get("user") == username)):
            continue
        due = str(a.get("due") or "")
        rows.append({"id": it["id"], "name": it.get("name") or "", "asset_tag": it.get("asset_tag") or "", "category": it.get("category") or "",
                     "photo": it.get("photo") or "", "since": a.get("since") or "", "due": due, "overdue": bool(due) and due < cutoff,
                     "is_kit": is_kit(it, tree)})
    rows.sort(key=lambda r: (not r["overdue"], r["due"] or "9999", r["name"].lower()))
    return {"person": {"id": me["id"], "name": me.get("name", "")} if me else None, "items": rows}


# ------------------------------------------------------------------ disposal and damage (FR-AIM-09)


def request_disposal(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """Ask to dispose of an item: ``{method (disposal_method picklist), reason?}``; a manager decides."""
    if not isinstance(raw, dict):
        raise ShelfError(400, "expected an object")
    method = str(raw.get("method") or "").strip()
    if method not in {v["id"] for v in inventory_catalog.picklist("disposal_method") if not v.get("retired")}:
        raise ShelfError(400, f"unknown disposal method '{method}'", "bad_enum", {"field": "method"})
    reason = str(raw.get("reason") or "").strip()[:500]
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        if cur.get("archived") or cur.get("lifecycle") == "disposed":
            raise ShelfError(409, "this item is already archived or disposed", "archived")
        if (cur.get("disposal") or {}).get("state") == "requested":
            raise ShelfError(409, "a disposal request is already waiting for a decision", "disposal_pending")
        if cur.get("assignment"):
            raise ShelfError(409, "check the unit in first", "checked_out")
        item = copy.deepcopy(cur)
        item["disposal"] = {k: v for k, v in {"state": "requested", "method": method, "reason": reason, "requested_by": author,
                                              "requested_at": _now()}.items() if v}
        item["updated"] = _now()
        data["items"][n] = _ordered(item)
        _save(data)
        log_event(item_id, "disposal_requested", author, method=method, note=reason)
        return item


def decide_disposal(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """``{approve: bool, note?, date?}`` on a requested disposal. Approving sets lifecycle ``disposed`` and the
    disposal date; it is refused while a live project still places the item (409 ``in_use``)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("approve"), bool):
        raise ShelfError(400, "expected {approve: true | false}", "bad_value", {"field": "approve"})
    note = str(raw.get("note") or "").strip()[:500]
    date = str(raw.get("date") or "").strip() or _now()[:10]
    if not DATE_RE.match(date):
        raise ShelfError(400, "date must be YYYY-MM-DD", "bad_date", {"field": "date"})
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        disp = dict(cur.get("disposal") or {})
        if disp.get("state") != "requested":
            raise ShelfError(409, "there is no disposal request to decide", "no_disposal_request")
        item = copy.deepcopy(cur)
        if raw["approve"]:
            units = _live_units(item_id)
            if units:
                raise ShelfError(409, "a live project still places this item; remove it there first", "in_use", {"units": units})
            disp.update(state="approved", date=date)
            item["lifecycle"] = "disposed"
        else:
            disp["state"] = "rejected"
        disp.update({k: v for k, v in {"decided_by": author, "decided_at": _now(), "note": note}.items() if v})
        item["disposal"] = disp
        item["updated"] = _now()
        data["items"][n] = _ordered(item)
        _save(data)
        log_event(item_id, "disposal_approved" if raw["approve"] else "disposal_rejected", author, note=note,
                  changes=_diff({"lifecycle": cur.get("lifecycle")}, {"lifecycle": item.get("lifecycle")}) or None)
        return item


def report_damage(item_id: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    """Condition ``broken`` (Damaged) and lifecycle ``in_repair`` (a retired or disposed item keeps its
    lifecycle), with an optional ``note``. A check-out stays as it is."""
    raw = raw if isinstance(raw, dict) else {}
    note = str(raw.get("note") or "").strip()[:500]
    with lock():
        data = load()
        n = _find(data, item_id)
        cur = data["items"][n]
        if cur.get("archived"):
            raise ShelfError(409, "this item is archived; restore it first", "archived")
        item = copy.deepcopy(cur)
        item["condition"] = "broken"
        if item.get("lifecycle") not in ("retired", "disposed"):
            item["lifecycle"] = "in_repair"
        item["updated"] = _now()
        if author:
            item["by"] = author
        data["items"][n] = _ordered(item)
        _save(data)
        log_event(item_id, "damage_reported", author, note=note, changes=_diff(cur, item) or None)
        return item


# ------------------------------------------------------------------ history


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
        inventory_racks.check_locations(data["locations"], data["items"])
        _save(data)
        return data["locations"]


_ORDER = ("id", "name", "category", "kind", "manufacturer", "model", "template", "quantity", "serial", "asset_tag", "hostname", "macs", "ip",
          "lifecycle", "condition", "location", "rack_u", "owner", "assignment", "kit", "kit_contents", "vendor", "cost", "currency", "purchase_date", "warranty_until", "po",
          "specs", "fields", "notes", "audited", "archived", "created", "updated", "by")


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
    lifecycle = str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE)
    return dict(it, allocation=allocation(it, placements, role_for), location_path=location_path(locations, str(it.get("location") or "")),
                serialized=is_serialized(it), category=asset_types.effective_category(it, inventory_catalog.tree()),
                lifecycle=lifecycle, status="checked_out" if it.get("assignment") else lifecycle)


def listing(role_for: Optional[RoleFor], include_archived: bool = False) -> Dict[str, Any]:
    """The shelf as the caller (``role_for``) sees it: items with live allocations, locations, totals."""
    data = snapshot()
    place = _placements()
    items = []
    totals = {"items": 0, "units": 0, "allocated": 0, "installed": 0, "reserved": 0, "available": 0, "conflicts": 0, "archived": 0,
              "checked_out": 0, "overdue": 0}
    cutoff = overdue_before()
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
            totals["overdue"] += 1 if due and due < cutoff else 0
    return {"items": items, "locations": data["locations"], "totals": totals}


def item_view(item_id: str, role_for: Optional[RoleFor]) -> Dict[str, Any]:
    data = snapshot()
    for it in data["items"]:
        if it.get("id") == item_id:
            out = _view(it, data["locations"], _placements().get(item_id, []), role_for)
            out["is_kit"] = is_kit(it)
            kit = next((x for x in data["items"] if x.get("id") == it.get("kit")), None) if it.get("kit") else None
            if kit is not None:
                out["kit_of"] = {"id": kit["id"], "name": kit.get("name") or "", "asset_tag": kit.get("asset_tag") or "", "out": bool(kit.get("assignment"))}
            return out
    raise ShelfError(404, "no such shelf item", "not_found")


# ------------------------------------------------------------------ server-side list (FR-AIM-80, NFR-2)

SORT_KEYS = ("name", "asset_tag", "category", "lifecycle", "status", "location", "manufacturer", "model", "serial", "condition",
             "updated", "created", "purchase_date", "warranty_until", "in_service_date", "cost")
FILTER_KEYS = ("category", "lifecycle", "status", "condition", "location", "department", "assigned_person", "manufacturer", "vendor_id")
_HAY_LOCK = threading.Lock()
_HAY: List[Any] = [None, {}]


def _haystacks(items: List[Dict[str, Any]]) -> Dict[str, str]:
    """Lower-case search text per item id, rebuilt only when the shelf file changed (``items`` is the shared
    snapshot list). Financial fields are left out so a search never reveals them."""
    with _HAY_LOCK:
        if _HAY[0] is items:
            return _HAY[1]
    hay: Dict[str, str] = {}
    for it in items:
        parts = [str(it.get(k) or "") for k in ("asset_tag", "serial", "name", "manufacturer", "model", "hostname", "ip", "owner", "notes", "template")]
        parts.extend(it.get("macs") or [])
        parts.extend(str(v) for v in (it.get("specs") or {}).values() if not isinstance(v, (dict, list)))
        parts.extend(str(x) for v in (it.get("specs") or {}).values() if isinstance(v, list) for x in v)
        parts.append(str((it.get("assignment") or {}).get("to") or ""))
        hay[it["id"]] = " ".join(p for p in parts if p).lower()
    with _HAY_LOCK:
        _HAY[0], _HAY[1] = items, hay
    return hay


def _descendants(nodes: Dict[str, Any], root: str, parent_of: Callable[[Any], str]) -> set:
    out = {root}
    grew = True
    while grew:
        grew = False
        for nid, node in nodes.items():
            if nid not in out and parent_of(node) in out:
                out.add(nid)
                grew = True
    return out


def _sort_value(it: Dict[str, Any], key: str, tree: Dict[str, Any], locations: Dict[str, Any]) -> Tuple[int, Any]:
    """``(missing, value)``: items without a value sort last in either direction."""
    if key == "category":
        node = tree.get(asset_types.effective_category(it, tree)) or {}
        v: Any = str(node.get("path") or "")
    elif key == "lifecycle":
        v = str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE)
    elif key == "status":
        v = "checked_out" if it.get("assignment") else str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE)
    elif key == "location":
        v = str((locations.get(it.get("location")) or {}).get("name") or "")
    elif key == "cost":
        v = it.get("cost")
        return (0, float(v)) if isinstance(v, (int, float)) else (1, 0.0)
    else:
        v = str(it.get(key) or "")
    return (0 if v else 1, v.lower() if isinstance(v, str) else v)


WARRANTY_SOON_DAYS = 90


EOL_SOON_DAYS = 365
GONE = ("retired", "disposed")


def audit_before(today: Optional[str] = None) -> str:
    """Assets last audited before this day (or never) are not audited: today less the ``audit_days`` setting."""
    return _days_after(today or _today(), -int(inventory_catalog.settings().get("audit_days") or 180))


def end_of_life(it: Dict[str, Any]) -> str:
    """``eol_date``, else the in-service (or purchase) date plus the depreciation life; ``""`` when neither."""
    if it.get("eol_date"):
        return str(it["eol_date"])
    start = str(it.get("in_service_date") or it.get("purchase_date") or "")
    months = (it.get("depreciation") or {}).get("life_months") if isinstance(it.get("depreciation"), dict) else None
    if not start or not isinstance(months, int) or isinstance(months, bool) or months <= 0:
        return ""
    try:
        d = datetime.strptime(start, "%Y-%m-%d")
    except ValueError:
        return ""
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return "%04d-%02d-%02d" % (year, month, day)


def _statuses(it: Dict[str, Any], today: str, cutoff: str, audit_cut: str = "") -> set:
    """Every ``f.status`` value the item matches: ``checked_out`` (and ``overdue``) or its lifecycle,
    plus ``disposal_requested``, ``warranty_expiring`` (ends within 90 days, not yet ended), ``not_audited``
    (a single asset not in a kit, not lost, retired or disposed, last audited before ``audit_cut`` or never)
    and ``eol_soon`` (``end_of_life`` within 12 months or past, not retired or disposed)."""
    out = set()
    a = it.get("assignment") or {}
    if a:
        out.add("checked_out")
        if str(a.get("due") or "9999") < cutoff:
            out.add("overdue")
    else:
        out.add(str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE))
    if (it.get("disposal") or {}).get("state") == "requested":
        out.add("disposal_requested")
    w = str(it.get("warranty_until") or "")
    if w and today <= w <= _days_after(today, WARRANTY_SOON_DAYS):
        out.add("warranty_expiring")
    lc = str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE)
    if audit_cut and lc not in GONE and lc != "lost" and not it.get("kit") and int(it.get("quantity") or 1) == 1 \
            and str((it.get("audited") or {}).get("at") or "")[:10] < audit_cut:
        out.add("not_audited")
    eol = end_of_life(it)
    if eol and lc not in GONE and eol <= _days_after(today, EOL_SOON_DAYS):
        out.add("eol_soon")
    return out


def _days_after(day: str, n: int) -> str:
    return (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=n)).strftime("%Y-%m-%d")


def dashboard(limit: int = 10) -> Dict[str, Any]:
    """Counts for the inventory dashboard over live (not archived) items, and the most overdue loans."""
    data = snapshot()
    today = _today()
    cutoff = overdue_before(today)
    audit_cut = audit_before(today)
    counts = {"assets": 0, "units": 0, "checked_out": 0, "overdue": 0, "disposal_requested": 0, "warranty_expiring": 0,
              "not_audited": 0, "eol_soon": 0, "damaged": 0, "archived": 0}
    lifecycles: Dict[str, int] = {}
    overdue: List[Dict[str, Any]] = []
    for it in data["items"]:
        if it.get("archived"):
            counts["archived"] += 1
            continue
        counts["assets"] += 1
        counts["units"] += max(1, int(it.get("quantity") or 1))
        st = _statuses(it, today, cutoff, audit_cut)
        for k in ("checked_out", "overdue", "disposal_requested", "warranty_expiring", "not_audited", "eol_soon"):
            counts[k] += 1 if k in st else 0
        counts["damaged"] += 1 if it.get("condition") == "broken" else 0
        lc = str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE)
        lifecycles[lc] = lifecycles.get(lc, 0) + 1
        if "overdue" in st and not it["assignment"].get("kit"):
            a = it["assignment"]
            overdue.append({"id": it["id"], "name": it.get("name") or "", "asset_tag": it.get("asset_tag") or "",
                            "to": a.get("to") or "", "due": a.get("due") or ""})
    overdue.sort(key=lambda r: (r["due"], r["name"].lower()))
    return {"counts": counts, "lifecycles": lifecycles, "overdue": overdue[:limit], "today": today, "overdue_before": cutoff}


def query(params: Dict[str, str], role_for: Optional[RoleFor], financial: bool = True) -> Dict[str, Any]:
    """One page of items for the asset list: ``q`` (every word must match the tag, serial, name, model,
    hostname, IP, MAC, spec values, owner, borrower or notes), ``f.<key>`` filters (``a|b`` matches either;
    category and location include their descendants; ``status`` is ``checked_out``, ``overdue``,
    ``disposal_requested``, ``warranty_expiring``, ``not_audited``, ``eol_soon`` or a lifecycle), ``archived``
    (``0`` default, ``1`` all, ``only``), ``sort`` (``-key`` descending), ``page`` (1-based), ``size`` (≤ 500).
    Without ``financial`` the cost sort and filters on financial keys (``vendor_id``) are ignored."""
    data = snapshot()
    rows, every, sort = _query(data, params, financial)
    try:
        size = max(1, min(MAX_PAGE, int(params.get("size") or 50)))
        page = max(1, int(params.get("page") or 1))
    except ValueError:
        raise ShelfError(400, "page and size must be whole numbers", "bad_value")
    total = len(rows)
    pages = max(1, (total + size - 1) // size)
    chunk = rows[(page - 1) * size:page * size]
    place = _placements() if chunk else {}
    return {"items": [_view(it, data["locations"], place.get(it["id"], []), role_for) for it in chunk],
            "total": total, "all": every, "page": page, "size": size, "pages": pages, "sort": sort}


def query_rows(params: Dict[str, str], financial: bool = True) -> List[Dict[str, Any]]:
    """Every stored item ``query`` would list for ``params``, in its order (exports)."""
    return _query(snapshot(), params, financial)[0]


def _query(data: Dict[str, Any], params: Dict[str, str], financial: bool) -> Tuple[List[Dict[str, Any]], int, str]:
    items = data["items"]
    tree = inventory_catalog.tree()
    by_loc = {loc["id"]: loc for loc in data["locations"]}
    arch = str(params.get("archived") or "0")
    rows = [it for it in items if (arch == "1") or (arch == "only" and it.get("archived")) or (arch not in ("1", "only") and not it.get("archived"))]
    every = len(rows)
    filters = {k[2:]: [x for x in str(v).split("|") if x][:50] for k, v in params.items()
               if k.startswith("f.") and k[2:] in FILTER_KEYS and str(v) != "" and (financial or k[2:] not in FINANCIAL)}
    if "category" in filters:
        cats = set().union(*(_descendants(tree, c, lambda n: str(n.get("parent") or "")) for c in filters["category"]))
        rows = [it for it in rows if asset_types.effective_category(it, tree) in cats]
    if "location" in filters:
        locs = set().union(*(_descendants(by_loc, x, lambda n: str(n.get("parent") or "")) for x in filters["location"]))
        rows = [it for it in rows if it.get("location") in locs]
    if "status" in filters:
        wants = set(filters["status"])
        today = _today()
        cutoff = overdue_before(today)
        audit_cut = audit_before(today)
        rows = [it for it in rows if wants & _statuses(it, today, cutoff, audit_cut)]
    if "lifecycle" in filters:
        rows = [it for it in rows if str(it.get("lifecycle") or asset_types.DEFAULT_LIFECYCLE) in filters["lifecycle"]]
    for key in ("condition", "department", "assigned_person", "vendor_id"):
        if key in filters:
            rows = [it for it in rows if str(it.get(key) or "") in filters[key]]
    if "manufacturer" in filters:
        ms = {m.lower() for m in filters["manufacturer"]}
        rows = [it for it in rows if str(it.get("manufacturer") or "").lower() in ms]
    words = [w for w in str(params.get("q") or "").lower().split() if w][:10]
    if words:
        hay = _haystacks(items)
        rows = [it for it in rows if all(w in hay.get(it["id"], "") for w in words)]
    sort = str(params.get("sort") or "name")
    desc = sort.startswith("-")
    key = sort.lstrip("-")
    if key not in SORT_KEYS or (key == "cost" and not financial):
        key, desc = "name", False
    keyed = sorted(((_sort_value(it, key, tree, by_loc), it) for it in rows), key=lambda p: (str(p[1].get("name") or "").lower(), str(p[1].get("asset_tag") or ""), p[1]["id"]))
    keyed.sort(key=lambda p: p[0][1], reverse=desc)
    keyed.sort(key=lambda p: p[0][0])
    return [it for _, it in keyed], every, ("-" if desc else "") + key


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
