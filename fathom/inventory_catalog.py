"""Inventory catalog (SPEC §3.31 FR-AIM-01..04, §4.15): the category tree with per-category fieldsets,
picklists, inventory settings and the manufacturer, vendor and department records.

Layout::

    <data>/inventory/catalog.json  {"version": 1, "categories": [Node], "picklists": {name: [Value]},
                                    "settings": {…}, "manufacturers": [], "vendors": [], "departments": []}

Only what the admin changed is stored: a missing file is the built-in seed (``asset_types.seed_nodes``,
``PICKLISTS``, ``DEFAULT_SETTINGS``). A stored built-in node replaces its seed node but still receives seed
fields it does not have yet, so a later release can add fields without a migration. Field keys and types
are immutable and nothing is deleted: fields, categories and picklist values are retired instead, so every
stored value keeps its meaning. Writes take the inventory lock and log an event with ``entity``.
"""

from __future__ import annotations

import copy
import re
import secrets
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from . import asset_types
from .inventory_store import InventoryError, diff, lock, log_event, read_cached, shelf_dir, text_value
from .project import _atomic_write_json, load_dict
from .vocab import KINDS

VERSION = 1
CATEGORY_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
FIELD_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
VALUE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,31}$")
PREFIX_RE = re.compile(r"^[A-Z]{2,4}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
URL_RE = re.compile(r"^https?://\S{1,300}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}$")
MAX_CATEGORIES = 300
MAX_FIELDS = 60
MAX_OPTIONS = 64
MAX_VALUES = 64
MAX_RECORDS = 2000
LABEL_MAX = 60

# name → (seed values [(id, label)], system ids (behaviour; never retired), extensible)
PICKLISTS: Dict[str, Any] = {
    "lifecycle": ([("on_order", "On order"), ("in_stock", "Available"), ("in_use", "In service"), ("in_repair", "In repair"),
                   ("lost", "Missing"), ("retired", "Retired"), ("disposed", "Disposed")], asset_types.LIFECYCLE_IDS, False),
    "condition": ([("new", "New"), ("good", "Good"), ("fair", "Fair"), ("poor", "Poor"), ("broken", "Damaged")],
                  ("new", "good", "fair", "poor", "broken"), False),
    "funding_source": ([("budget", "Budget"), ("donation", "Donation"), ("grant", "Grant"), ("other", "Other")], (), True),
    "disposal_method": ([("sold", "Sold"), ("recycled", "Recycled"), ("donated", "Donated"), ("trashed", "Thrown away"),
                         ("returned", "Returned to vendor"), ("other", "Other")], (), True),
    "maintenance_type": ([("repair", "Repair"), ("preventive", "Preventive"), ("inspection", "Inspection"), ("lamp_change", "Lamp change"),
                          ("firmware_update", "Firmware update"), ("calibration", "Calibration")],
                         ("repair", "preventive", "inspection", "lamp_change", "firmware_update", "calibration"), True),
    "unit_of_measure": ([("each", "Each"), ("box", "Box"), ("roll", "Roll"), ("ft", "Feet"), ("pack", "Pack")], ("each",), True),
}
DEFAULT_SETTINGS: Dict[str, Any] = {"tags": {"pad": 5, "separator": "-", "auto": True}, "serialize_threshold": 250,
                                    "currency": "USD", "checkout_days": 7, "overdue_grace_days": 0, "audit_days": 180,
                                    "notify": {"hour": 7, "borrower_reminders": False, "damage_to": "managers"},
                                    "mfa": {"required_roles": ["admin", "manager"]}}
RECORD_KINDS = ("manufacturers", "vendors", "departments")
_RECORD_PREFIX = {"vendors": "vn-", "departments": "dp-"}
_RECORD_ENTITY = {"manufacturers": "manufacturer", "vendors": "vendor", "departments": "department"}


def catalog_path() -> Path:
    return shelf_dir() / "catalog.json"


def _raw() -> Dict[str, Any]:
    data = read_cached(catalog_path())
    return data if isinstance(data, dict) else {}


def _load_for_write() -> Dict[str, Any]:
    p = catalog_path()
    data = load_dict(p) if p.is_file() else {}
    data = data if isinstance(data, dict) else {}
    data.setdefault("version", VERSION)
    return data


def _save(data: Dict[str, Any]) -> None:
    _atomic_write_json(catalog_path(), data)


# ------------------------------------------------------------------ categories


def _merge_nodes(stored: Iterable[Any]) -> List[Dict[str, Any]]:
    """Seed nodes overridden by stored ones (missing seed fields appended), custom nodes after, in tree order."""
    seed = asset_types.seed_nodes()
    by_stored = {n["id"]: n for n in stored if isinstance(n, dict) and isinstance(n.get("id"), str)}
    nodes: List[Dict[str, Any]] = []
    for s in seed:
        n = copy.deepcopy(by_stored.pop(s["id"], s))
        n["builtin"] = True
        have = {f.get("key") for f in n.get("fields") or []}
        n["fields"] = list(n.get("fields") or []) + [dict(f) for f in s["fields"] if f["key"] not in have]
        nodes.append(n)
    for n in by_stored.values():
        n = copy.deepcopy(n)
        n["builtin"] = False
        nodes.append(n)
    by_id = {n["id"]: n for n in nodes}
    kids: Dict[str, List[Dict[str, Any]]] = {}
    for n in nodes:
        parent = n.get("parent") or ""
        kids.setdefault(parent if parent in by_id else "", []).append(n)
    ordered: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    def walk(pid: str) -> None:
        for n in kids.get(pid, []):
            if n["id"] not in seen:
                seen.add(n["id"])
                ordered.append(n)
                walk(n["id"])

    walk("")
    ordered.extend(n for n in nodes if n["id"] not in seen)
    return ordered


_TREE_MEMO: List[Any] = [None, None]


def nodes() -> List[Dict[str, Any]]:
    return _merge_nodes(_raw().get("categories") or [])


def tree() -> asset_types.Tree:
    """The effective category tree (``asset_types.build_tree`` of the merged nodes), memoised per catalog read."""
    raw = _raw()
    if _TREE_MEMO[0] is raw and _TREE_MEMO[1] is not None:
        return _TREE_MEMO[1]
    t = asset_types.build_tree(_merge_nodes(raw.get("categories") or []))
    _TREE_MEMO[0], _TREE_MEMO[1] = raw, t
    return t


def _clean_field(raw: Any, n: int) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise InventoryError(400, "a field must be an object", "bad_field", {"index": n})
    key = str(raw.get("key") or "").strip()
    if not FIELD_KEY_RE.match(key):
        raise InventoryError(400, f"field key '{key}' must be lower-case letters, digits and _", "bad_field", {"index": n, "key": key})
    typ = str(raw.get("type") or "text")
    if typ not in asset_types.FIELD_TYPES:
        raise InventoryError(400, f"unknown field type '{typ}'", "bad_field", {"index": n, "key": key})
    out: Dict[str, Any] = {"key": key, "label": text_value(raw, "label", LABEL_MAX, field=key) or key, "type": typ}
    if typ in ("select", "multi_select"):
        opts = raw.get("options")
        if not isinstance(opts, list) or not opts or len(opts) > MAX_OPTIONS:
            raise InventoryError(400, f"{key}: a select needs 1–{MAX_OPTIONS} options", "bad_field", {"index": n, "key": key})
        clean: List[str] = []
        for o in opts:
            s = str(o).strip() if isinstance(o, (str, int, float)) and not isinstance(o, bool) else ""
            if not s or len(s) > LABEL_MAX or s in clean or "," in s:
                raise InventoryError(400, f"{key}: options must be distinct, without commas, 1–{LABEL_MAX} characters", "bad_field",
                                     {"index": n, "key": key})
            clean.append(s)
        out["options"] = clean
    unit = text_value(raw, "unit", 12, field=key)
    if unit:
        out["unit"] = unit
    if typ == "link":
        link = str(raw.get("link") or "")
        if link not in asset_types.LINK_TARGETS:
            raise InventoryError(400, f"{key}: link must be one of {', '.join(asset_types.LINK_TARGETS)}", "bad_field", {"index": n, "key": key})
        out["link"] = link
    if raw.get("retired") is True:
        out["retired"] = True
    return out


def _clean_node(raw: Any, cur: Optional[Dict[str, Any]], all_nodes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """A category node from ``raw`` (patched over ``cur`` when editing); checks that only need the node."""
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected a category object")
    out = copy.deepcopy(cur) if cur else {}
    out.pop("builtin", None)
    if cur is None:
        cid = str(raw.get("id") or "").strip()
        if not CATEGORY_ID_RE.match(cid):
            raise InventoryError(400, "id must be 2–32 lower-case letters, digits and _ starting with a letter", "bad_value", {"field": "id"})
        if any(n["id"] == cid for n in all_nodes):
            raise InventoryError(409, f"category '{cid}' already exists", "exists", {"field": "id"})
        out["id"] = cid
    if cur is None or "label" in raw:
        out["label"] = text_value(raw, "label", LABEL_MAX, required=True)
    if "parent" in raw or cur is None:
        out["parent"] = text_value(raw, "parent", 32)
    if "tracking" in raw:
        tr = str(raw.get("tracking") or "")
        if tr and tr not in asset_types.TRACKING:
            raise InventoryError(400, "tracking must be serialized or stock", "bad_enum", {"field": "tracking"})
        out["tracking"] = tr
    if "tag_prefix" in raw:
        tp = str(raw.get("tag_prefix") or "").strip().upper()
        if tp and not PREFIX_RE.match(tp):
            raise InventoryError(400, "tag_prefix must be 2–4 letters", "bad_value", {"field": "tag_prefix"})
        out["tag_prefix"] = tp
    if "default_kind" in raw:
        k = str(raw.get("default_kind") or "other")
        if k not in KINDS:
            raise InventoryError(400, f"unknown kind '{k}'", "bad_enum", {"field": "default_kind"})
        out["default_kind"] = k
    out.setdefault("default_kind", "other")
    if "retired" in raw:
        out["retired"] = raw.get("retired") is True
    if "fields" in raw:
        fl = raw.get("fields")
        if not isinstance(fl, list) or len(fl) > MAX_FIELDS:
            raise InventoryError(400, f"fields must be a list of at most {MAX_FIELDS}", "bad_value", {"field": "fields"})
        fields = [_clean_field(f, i) for i, f in enumerate(fl)]
        keys = [f["key"] for f in fields]
        dup = next((k for k in keys if keys.count(k) > 1), None)
        if dup:
            raise InventoryError(400, f"field '{dup}' appears twice", "bad_field", {"key": dup})
        old = {f["key"]: f for f in (cur or {}).get("fields") or []}
        for k, f in old.items():
            if k not in keys:
                raise InventoryError(400, f"field '{k}' cannot be removed; retire it instead", "field_removed", {"key": k})
            new = fields[keys.index(k)]
            if new["type"] != f.get("type") or new.get("link") != f.get("link"):
                raise InventoryError(400, f"field '{k}' cannot change its type", "field_type_change", {"key": k})
        out["fields"] = fields
    out.setdefault("fields", [])
    for k in [k for k, v in out.items() if v in ("", None) and k not in ("parent",)]:
        out.pop(k, None)
    return out


def _check_tree(candidate: List[Dict[str, Any]], changed: str) -> asset_types.Tree:
    """Whole-tree rules after one node changed: parents exist, no cycles, depth ≤ 6, a top level has a tracking mode,
    prefixes only on top levels and unique, each key once along every chain, no live shelf item left in a stock category."""
    by_id = {n["id"]: n for n in candidate}
    if len(candidate) > MAX_CATEGORIES:
        raise InventoryError(400, f"at most {MAX_CATEGORIES} categories")
    for n in candidate:
        hops, cur = 0, n.get("parent") or ""
        while cur:
            if cur not in by_id:
                raise InventoryError(400, f"category '{n['id']}' has an unknown parent '{cur}'", "bad_ref", {"field": "parent"})
            if cur == n["id"] or hops > 6:
                raise InventoryError(400, f"category '{n['id']}' cannot be its own ancestor (or nest deeper than 6)", "bad_ref", {"field": "parent"})
            cur = by_id[cur].get("parent") or ""
            hops += 1
    t = asset_types.build_tree(candidate)
    prefixes: Dict[str, str] = {}
    for n in candidate:
        if n.get("parent") and n.get("tag_prefix"):
            raise InventoryError(400, "only a top-level category has a tag prefix", "bad_value", {"field": "tag_prefix", "category": n["id"]})
        if not n.get("parent") and n.get("tag_prefix"):
            if n["tag_prefix"] in prefixes:
                raise InventoryError(409, f"tag prefix {n['tag_prefix']} is already used by {prefixes[n['tag_prefix']]}", "prefix_taken",
                                     {"field": "tag_prefix"})
            prefixes[n["tag_prefix"]] = n["id"]
        own_keys = [f["key"] for f in t[n["id"]]["all_fields"]]
        chain_keys: List[str] = []
        cur_id: str = n["id"]
        while cur_id:
            chain_keys += [f["key"] for f in by_id[cur_id].get("fields") or []]
            cur_id = by_id[cur_id].get("parent") or ""
        if len(chain_keys) != len(own_keys):
            dup = next(k for k in chain_keys if chain_keys.count(k) > 1)
            raise InventoryError(409, f"field '{dup}' is already defined higher or lower in the tree", "field_taken", {"key": dup, "category": n["id"]})
    in_stock = sorted({str(it.get("category")) for it in _live_shelf_items() if t.get(str(it.get("category") or ""), {}).get("tracking") == "stock"})
    if in_stock:
        raise InventoryError(409, "shelf items use these categories; a stock category cannot hold serialized assets", "category_in_use",
                             {"categories": in_stock, "category": changed})
    return t


def _live_shelf_items() -> List[Dict[str, Any]]:
    data = read_cached(shelf_dir() / "shelf.json")
    items = data.get("items") if isinstance(data, dict) else None
    return [i for i in items or [] if isinstance(i, dict) and not i.get("archived")]


def _store_nodes(data: Dict[str, Any], merged: List[Dict[str, Any]]) -> None:
    """Keep only nodes that differ from the seed (built-in) or are custom."""
    seed = {n["id"]: n for n in asset_types.seed_nodes()}
    out = []
    for n in merged:
        clean = {k: v for k, v in n.items() if k != "builtin"}
        s = seed.get(n["id"])
        if s is not None and clean == {k: v for k, v in s.items() if k != "builtin"}:
            continue
        out.append(clean)
    data["categories"] = out


def create_category(raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    with lock():
        data = _load_for_write()
        merged = _merge_nodes(data.get("categories") or [])
        node = _clean_node(raw, None, merged)
        if not node.get("parent") and not node.get("tracking"):
            node["tracking"] = "serialized"
        merged.append(node)
        t = _check_tree(merged, node["id"])
        _store_nodes(data, merged)
        _save(data)
        log_event(node["id"], "created", author, entity="category")
        return category_view(t, node["id"])


def update_category(cid: str, raw: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    with lock():
        data = _load_for_write()
        merged = _merge_nodes(data.get("categories") or [])
        idx = next((i for i, n in enumerate(merged) if n["id"] == cid), None)
        if idx is None:
            raise InventoryError(404, "no such category", "not_found")
        cur = merged[idx]
        node = _clean_node(raw, cur, merged)
        if not node.get("parent") and not node.get("tracking"):
            node["tracking"] = "serialized"
        merged[idx] = dict(node, builtin=cur.get("builtin", False))
        t = _check_tree(merged, cid)
        changes = diff({k: v for k, v in cur.items() if k != "builtin"}, node)
        if changes:
            _store_nodes(data, merged)
            _save(data)
            log_event(cid, "updated", author, entity="category", changes=changes)
        return category_view(t, cid)


def category_view(t: asset_types.Tree, cid: str) -> Dict[str, Any]:
    """One category for the client: effective values plus the node's own (``*_own``) and its own and all fields."""
    n = t[cid]
    return {"id": cid, "label": n.get("label") or cid, "path": n["path"], "parent": n.get("parent") or "", "top": n["top"],
            "depth": n["depth"], "tracking": n["tracking"], "tracking_own": n["tracking_own"], "tag_prefix": n["tag_prefix"],
            "tag_prefix_own": n["tag_prefix_own"], "default_kind": n.get("default_kind") or "other", "builtin": bool(n.get("builtin")),
            "retired": n["retired"], "retired_own": n["retired_own"], "fields": [dict(f) for f in n.get("fields") or []],
            "all_fields": [dict(f) for f in n["all_fields"]]}


# ------------------------------------------------------------------ picklists and settings


def picklist(name: str) -> List[Dict[str, Any]]:
    """Values of one picklist: ``[{id, label, system?, retired?}]``."""
    seed, system, _ext = PICKLISTS[name]
    stored = (_raw().get("picklists") or {}).get(name)
    vals = stored if isinstance(stored, list) else [{"id": i, "label": lbl} for i, lbl in seed]
    out = []
    for v in vals:
        ent = dict(v)
        if ent["id"] in system:
            ent["system"] = True
        out.append(ent)
    return out


def lifecycle_values() -> List[Dict[str, str]]:
    return [{"id": v["id"], "label": v["label"]} for v in picklist("lifecycle")]


def set_picklist(name: str, raw: Any, author: str = "") -> List[Dict[str, Any]]:
    """Replace a picklist. Every existing id stays (retire instead of removing); system values cannot be retired;
    a list that is not extensible keeps exactly its seed ids (labels only)."""
    if name not in PICKLISTS:
        raise InventoryError(404, "no such picklist", "not_found")
    vals = raw.get("values") if isinstance(raw, dict) else None
    if not isinstance(vals, list) or not vals or len(vals) > MAX_VALUES:
        raise InventoryError(400, f"values must be a list of 1–{MAX_VALUES} entries", "bad_value", {"field": "values"})
    seed, system, extensible = PICKLISTS[name]
    with lock():
        data = _load_for_write()
        cur = picklist(name)
        out: List[Dict[str, Any]] = []
        for v in vals:
            if not isinstance(v, dict):
                raise InventoryError(400, "a value must be an object", "bad_value")
            vid = str(v.get("id") or "").strip()
            if not VALUE_ID_RE.match(vid) or any(o["id"] == vid for o in out):
                raise InventoryError(400, f"bad or duplicate value id '{vid}'", "bad_value", {"id": vid})
            ent: Dict[str, Any] = {"id": vid, "label": text_value(v, "label", LABEL_MAX, field=vid) or vid}
            if v.get("retired") is True:
                if vid in system:
                    raise InventoryError(400, f"'{vid}' is a system value and cannot be retired", "system_value", {"id": vid})
                ent["retired"] = True
            out.append(ent)
        ids = [o["id"] for o in out]
        missing = [c["id"] for c in cur if c["id"] not in ids]
        if missing:
            raise InventoryError(400, "values cannot be removed; retire them instead", "value_removed", {"ids": missing})
        if not extensible and sorted(ids) != sorted(i for i, _ in seed):
            raise InventoryError(400, f"the {name} list has fixed values; only labels change", "fixed_list")
        before = {c["id"]: {k: c.get(k) for k in ("label", "retired")} for c in cur}
        after = {o["id"]: {k: o.get(k) for k in ("label", "retired")} for o in out}
        changes = {k: [before.get(k), after.get(k)] for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)}
        data.setdefault("picklists", {})[name] = out
        _save(data)
        if changes:
            log_event(name, "updated", author, entity="picklist", changes=changes)
    return picklist(name)


def settings() -> Dict[str, Any]:
    out = copy.deepcopy(DEFAULT_SETTINGS)
    stored = _raw().get("settings")
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k in ("tags", "notify", "mfa") and isinstance(v, dict):
                out[k].update(v)
            elif k in out:
                out[k] = v
    return out


def update_settings(raw: Any, author: str = "") -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected an object")
    with lock():
        data = _load_for_write()
        cur = settings()
        new = copy.deepcopy(cur)
        if "tags" in raw:
            t = raw.get("tags")
            if not isinstance(t, dict):
                raise InventoryError(400, "tags must be an object", "bad_type", {"field": "tags"})
            if "pad" in t:
                p = t.get("pad")
                if isinstance(p, bool) or not isinstance(p, int) or not 3 <= p <= 8:
                    raise InventoryError(400, "tags.pad must be 3–8", "bad_value", {"field": "tags.pad"})
                new["tags"]["pad"] = p
            if "separator" in t:
                s = t.get("separator")
                if s not in ("-", "", "."):
                    raise InventoryError(400, "tags.separator must be '-', '.' or empty", "bad_value", {"field": "tags.separator"})
                new["tags"]["separator"] = s
            if "auto" in t:
                new["tags"]["auto"] = t.get("auto") is True
        if "serialize_threshold" in raw:
            v = raw.get("serialize_threshold")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > 1e9:
                raise InventoryError(400, "serialize_threshold must be a number ≥ 0", "bad_value", {"field": "serialize_threshold"})
            new["serialize_threshold"] = v
        if "currency" in raw:
            c = str(raw.get("currency") or "").strip().upper()
            if not re.match(r"^[A-Z]{3}$", c):
                raise InventoryError(400, "currency must be a 3-letter code", "bad_value", {"field": "currency"})
            new["currency"] = c
        if "checkout_days" in raw:
            d = raw.get("checkout_days")
            if isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= 365:
                raise InventoryError(400, "checkout_days must be 1–365", "bad_value", {"field": "checkout_days"})
            new["checkout_days"] = d
        if "overdue_grace_days" in raw:
            d = raw.get("overdue_grace_days")
            if isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 90:
                raise InventoryError(400, "overdue_grace_days must be 0–90", "bad_value", {"field": "overdue_grace_days"})
            new["overdue_grace_days"] = d
        if "audit_days" in raw:
            d = raw.get("audit_days")
            if isinstance(d, bool) or not isinstance(d, int) or not 30 <= d <= 3650:
                raise InventoryError(400, "audit_days must be 30–3650", "bad_value", {"field": "audit_days"})
            new["audit_days"] = d
        if "notify" in raw:
            nt = raw.get("notify")
            if not isinstance(nt, dict):
                raise InventoryError(400, "notify must be an object", "bad_type", {"field": "notify"})
            if "hour" in nt:
                h = nt.get("hour")
                if isinstance(h, bool) or not isinstance(h, int) or not 0 <= h <= 23:
                    raise InventoryError(400, "notify.hour must be 0–23", "bad_value", {"field": "notify.hour"})
                new["notify"]["hour"] = h
            if "borrower_reminders" in nt:
                new["notify"]["borrower_reminders"] = nt.get("borrower_reminders") is True
            if "damage_to" in nt:
                to = nt.get("damage_to")
                if to not in ("managers", "technicians", "none"):
                    raise InventoryError(400, "notify.damage_to must be managers, technicians or none", "bad_value", {"field": "notify.damage_to"})
                new["notify"]["damage_to"] = to
        if "mfa" in raw:
            m = raw.get("mfa")
            if not isinstance(m, dict):
                raise InventoryError(400, "mfa must be an object", "bad_type", {"field": "mfa"})
            if "required_roles" in m:
                rr = m.get("required_roles")
                allowed = ("admin", "manager", "technician", "volunteer", "read_only")
                if not isinstance(rr, list) or any(x not in allowed for x in rr):
                    raise InventoryError(400, "mfa.required_roles must list inventory roles: " + ", ".join(allowed), "bad_value",
                                         {"field": "mfa.required_roles"})
                new["mfa"]["required_roles"] = [x for x in allowed if x in rr]
        changes = diff(_flat(cur), _flat(new))
        if changes:
            data["settings"] = new
            _save(data)
            log_event("settings", "updated", author, entity="settings", changes=changes)
        return new


def _flat(s: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in s.items() if k not in ("tags", "notify", "mfa")}
    for group in ("tags", "notify", "mfa"):
        out.update({f"{group}.{k}": v for k, v in (s.get(group) or {}).items()})
    return out


# ------------------------------------------------------------------ manufacturers, vendors, departments


def records(kind: str) -> List[Dict[str, Any]]:
    vals = _raw().get(kind)
    return [dict(r) for r in vals if isinstance(r, dict)] if isinstance(vals, list) else []


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:64].strip("-")


def _contacts(raw: Any, field: str) -> List[Dict[str, str]]:
    if raw in (None, ""):
        return []
    if not isinstance(raw, list) or len(raw) > 10:
        raise InventoryError(400, f"{field} must be a list of at most 10 contacts", "bad_value", {"field": field})
    out = []
    for c in raw:
        if not isinstance(c, dict):
            raise InventoryError(400, f"{field}: a contact must be an object", "bad_value", {"field": field})
        ent = {k: text_value(c, k, 120, field=field) for k in ("name", "email", "phone")}
        if ent["email"] and not EMAIL_RE.match(ent["email"]):
            raise InventoryError(400, f"'{ent['email']}' is not an email address", "bad_value", {"field": field})
        ent = {k: v for k, v in ent.items() if v}
        if ent:
            out.append(ent)
    return out


def _clean_record(kind: str, raw: Any, cur: Optional[Dict[str, Any]], others: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected an object")
    out = copy.deepcopy(cur) if cur else {}
    if cur is None or "name" in raw:
        out["name"] = text_value(raw, "name", 120, required=True)
    low = out["name"].lower()
    for o in others:
        if o.get("id") != out.get("id") and (str(o.get("name") or "").lower() == low or low in [a.lower() for a in o.get("aliases") or []]):
            raise InventoryError(409, f"'{out['name']}' already exists", "exists", {"field": "name", "id": o.get("id")})
    if "website" in raw:
        w = text_value(raw, "website", 300)
        if w and not URL_RE.match(w):
            raise InventoryError(400, "website must be an http(s) URL", "bad_value", {"field": "website"})
        out["website"] = w
    if kind == "manufacturers":
        if cur is None:
            mid = str(raw.get("id") or "").strip() or _slug(out["name"])
            if not SLUG_RE.match(mid):
                raise InventoryError(400, "id must be a lower-case slug", "bad_value", {"field": "id"})
            if any(o.get("id") == mid for o in others):
                raise InventoryError(409, f"manufacturer '{mid}' already exists", "exists", {"field": "id"})
            out["id"] = mid
        if "support" in raw:
            s = raw.get("support") or {}
            if not isinstance(s, dict):
                raise InventoryError(400, "support must be an object", "bad_type", {"field": "support"})
            sup = {k: text_value(s, k, 300, field="support") for k in ("phone", "email", "url")}
            if sup["url"] and not URL_RE.match(sup["url"]):
                raise InventoryError(400, "support.url must be an http(s) URL", "bad_value", {"field": "support"})
            out["support"] = {k: v for k, v in sup.items() if v}
        if "aliases" in raw:
            al = raw.get("aliases") or []
            if not isinstance(al, list) or len(al) > 10:
                raise InventoryError(400, "aliases must be a list of at most 10 names", "bad_value", {"field": "aliases"})
            out["aliases"] = [s for s in (str(a).strip()[:120] for a in al if isinstance(a, str)) if s]
    if kind == "vendors":
        for k, cap in (("account", 120), ("notes", 2000)):
            if k in raw:
                out[k] = text_value(raw, k, cap)
        if "contacts" in raw:
            out["contacts"] = _contacts(raw.get("contacts"), "contacts")
    if kind == "departments":
        if "cost_center" in raw:
            out["cost_center"] = text_value(raw, "cost_center", 60)
        if "parent" in raw:
            p = text_value(raw, "parent", 64)
            by_id = {o["id"]: o for o in others}
            hops, walk = 0, p
            while walk:
                if walk not in by_id or walk == out.get("id") or hops > 20:
                    raise InventoryError(400, "parent must be another department (no cycles)", "bad_ref", {"field": "parent"})
                walk = str(by_id[walk].get("parent") or "")
                hops += 1
            out["parent"] = p
    if cur is None and kind in _RECORD_PREFIX:
        taken = {o.get("id") for o in others}
        while True:
            rid = _RECORD_PREFIX[kind] + secrets.token_hex(4)
            if rid not in taken:
                break
        out["id"] = rid
    return {k: v for k, v in out.items() if v not in ("", None, [], {})}


def _record_users(kind: str, rec: Dict[str, Any]) -> int:
    """How many live shelf items, people or departments still refer to ``rec``."""
    n = 0
    if kind == "manufacturers":
        names = {str(rec.get("name") or "").lower()} | {a.lower() for a in rec.get("aliases") or []}
        n += sum(1 for it in _live_shelf_items() if str(it.get("manufacturer") or "").strip().lower() in names)
    elif kind == "vendors":
        n += sum(1 for it in _live_shelf_items() if it.get("vendor_id") == rec["id"])
        stock = read_cached(shelf_dir() / "stock.json")
        n += sum(1 for sk in (stock or {}).get("items") or [] if isinstance(sk, dict) and not sk.get("archived") and sk.get("vendor_id") == rec["id"])
    elif kind == "departments":
        n += sum(1 for it in _live_shelf_items() if it.get("department") == rec["id"])
        n += sum(1 for d in records("departments") if d.get("parent") == rec["id"])
        people = read_cached(shelf_dir() / "people.json")
        n += sum(1 for p in (people or {}).get("people") or [] if isinstance(p, dict) and p.get("department") == rec["id"])
    return n


def _check_kind(kind: str) -> None:
    if kind not in RECORD_KINDS:
        raise InventoryError(404, "no such record type", "not_found")


def create_record(kind: str, raw: Any, author: str = "") -> Dict[str, Any]:
    _check_kind(kind)
    with lock():
        data = _load_for_write()
        others = [r for r in data.get(kind) or [] if isinstance(r, dict)]
        if len(others) >= MAX_RECORDS:
            raise InventoryError(400, f"at most {MAX_RECORDS} {kind}")
        rec = _clean_record(kind, raw, None, others)
        data[kind] = others + [rec]
        _save(data)
        log_event(rec["id"], "created", author, entity=_RECORD_ENTITY[kind])
        return rec


def update_record(kind: str, rid: str, raw: Any, author: str = "") -> Dict[str, Any]:
    _check_kind(kind)
    with lock():
        data = _load_for_write()
        others = [r for r in data.get(kind) or [] if isinstance(r, dict)]
        idx = next((i for i, r in enumerate(others) if r.get("id") == rid), None)
        if idx is None:
            raise InventoryError(404, "no such record", "not_found")
        rec = _clean_record(kind, raw, others[idx], others)
        changes = diff(others[idx], rec)
        if changes:
            others[idx] = rec
            data[kind] = others
            _save(data)
            log_event(rid, "updated", author, entity=_RECORD_ENTITY[kind], changes=changes)
        return rec


def delete_record(kind: str, rid: str, author: str = "") -> None:
    _check_kind(kind)
    with lock():
        data = _load_for_write()
        others = [r for r in data.get(kind) or [] if isinstance(r, dict)]
        rec = next((r for r in others if r.get("id") == rid), None)
        if rec is None:
            raise InventoryError(404, "no such record", "not_found")
        used = _record_users(kind, rec)
        if used:
            raise InventoryError(409, f"{used} records still refer to it", "in_use", {"count": used})
        data[kind] = [r for r in others if r.get("id") != rid]
        _save(data)
        log_event(rid, "deleted", author, entity=_RECORD_ENTITY[kind], note=str(rec.get("name") or ""))


# ------------------------------------------------------------------ the whole catalog


def view() -> Dict[str, Any]:
    t = tree()
    return {
        "categories": [category_view(t, cid) for cid in t],
        "picklists": {name: {"values": picklist(name), "extensible": PICKLISTS[name][2]} for name in PICKLISTS},
        "settings": settings(),
        "manufacturers": records("manufacturers"), "vendors": records("vendors"), "departments": records("departments"),
        "field_types": list(asset_types.FIELD_TYPES), "link_targets": list(asset_types.LINK_TARGETS), "tracking": list(asset_types.TRACKING),
    }
