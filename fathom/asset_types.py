"""Asset categories, lifecycle states and the typed, category-specific spec fields of equipment shelf
items (SPEC §4.14, FR-SHELF-09..12, FR-AIM-01..03). This module is the built-in seed of the category
tree and the one validator of spec values; ``fathom.inventory_catalog`` layers the admin's edits on
top and passes the resulting tree (``build_tree``) to the functions here. Without a tree every
function uses the seed, so callers that never touch the catalog behave as before.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any, Dict, List, Optional, Tuple

from .network import normalize_mac
from .vocab import KINDS

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SPEC_TEXT_MAX = 200
MAX_MULTI = 32

LIFECYCLES: Tuple[Tuple[str, str], ...] = (
    ("on_order", "On order"), ("in_stock", "In stock"), ("in_use", "In use"), ("in_repair", "In repair"),
    ("lost", "Lost / stolen"), ("retired", "Retired"), ("disposed", "Disposed"),
)
LIFECYCLE_IDS = tuple(k for k, _ in LIFECYCLES)
DEFAULT_LIFECYCLE = "in_stock"
NOT_DEPLOYABLE = ("lost", "retired", "disposed")
NOT_READY = ("on_order", "in_repair")

FIELD_TYPES = ("text", "int", "number", "bool", "date", "select", "multi_select", "ip", "mac", "link")
TRACKING = ("serialized", "stock")
# link field target → id pattern of the record it points at
LINK_TARGETS: Dict[str, "re.Pattern[str]"] = {
    "stock": re.compile(r"^sk-[a-z0-9]{8}$"), "asset": re.compile(r"^it-[a-z0-9]{8}$"),
    "person": re.compile(r"^pe-[a-z0-9]{8}$"), "license": re.compile(r"^li-[a-z0-9]{8}$"),
}


def _f(key: str, label: str, typ: str = "text", options: Tuple[str, ...] = (), unit: str = "", link: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {"key": key, "label": label, "type": typ}
    if options:
        out["options"] = list(options)
    if unit:
        out["unit"] = unit
    if link:
        out["link"] = link
    return out


# (id, label, default kind, own spec fields). The nine Phase-1 shelf ids keep their fields and meaning.
CATEGORIES: Tuple[Tuple[str, str, str, Tuple[Dict[str, Any], ...]], ...] = (
    ("it", "IT", "computer", ()),
    ("computer", "Computer", "computer", (
        _f("form_factor", "Form factor", "select", ("laptop", "desktop", "workstation", "server", "all_in_one", "mini", "thin_client", "virtual")),
        _f("os", "Operating system"), _f("os_version", "OS version"), _f("cpu", "CPU"),
        _f("ram_gb", "Memory", "number", unit="GB"), _f("storage_gb", "Storage", "number", unit="GB"),
        _f("encrypted", "Disk encrypted", "bool"), _f("primary_user", "Primary user"),
        _f("mdm_enrolled", "MDM enrolled", "bool"), _f("edr_installed", "EDR installed", "bool"))),
    ("server", "Server", "computer", (
        _f("cpu", "CPU"), _f("ram_gb", "Memory", "number", unit="GB"), _f("storage_summary", "Storage"),
        _f("os_or_hypervisor", "OS / hypervisor"), _f("oob_ip", "Out-of-band IP (iDRAC / iLO)", "ip"),
        _f("criticality", "Criticality", "select", ("low", "med", "high", "critical")), _f("backup_covered", "Backed up", "bool"),
        _f("power_w", "Power draw", "number", unit="W"), _f("ups_pdu_port", "UPS / PDU port"))),
    ("mobile", "Phone / tablet", "other", (
        _f("device_type", "Type", "select", ("phone", "tablet", "hotspot", "radio", "wearable", "other")),
        _f("os", "Operating system"), _f("os_version", "OS version"), _f("imei", "IMEI"), _f("phone_number", "Phone number"),
        _f("carrier", "Carrier"), _f("storage_gb", "Storage", "number", unit="GB"))),
    ("peripheral", "Peripheral", "other", (
        _f("peripheral_type", "Type", "select", ("monitor", "printer", "dock", "keyboard_mouse", "headset", "webcam", "scanner", "other")),
        _f("screen_in", "Screen size", "number", unit="in"), _f("connection", "Connection"))),
    ("nw", "Network and infrastructure", "network", ()),
    ("network", "Network", "network", (
        _f("device_role", "Role", "select", ("switch", "router", "firewall", "access_point", "controller", "gateway", "other")),
        _f("firmware", "Firmware"), _f("port_count", "Ports", "int"), _f("poe_budget_w", "PoE budget", "number", unit="W"),
        _f("management_vlan", "Management VLAN", "int"), _f("power_w", "Power draw", "number", unit="W"),
        _f("pdu_port", "PDU port"), _f("uplink_to", "Uplink to"))),
    ("infrastructure", "Power / infrastructure", "power", (
        _f("infra_type", "Type", "select", ("ups", "pdu", "rack", "battery", "generator", "hvac", "other")),
        _f("capacity_va", "Capacity", "number", unit="VA"), _f("battery_installed", "Battery installed", "date"))),
    ("av", "Audio / video", "other", (
        _f("firmware", "Firmware"), _f("power_w", "Power", "number", unit="W"))),
    ("audio", "Audio", "other", (
        _f("channel_count", "Channels", "int"),
        _f("connector_types", "Connectors", "multi_select", ("XLR", "TRS", "TS", "RCA", "speakON", "RJ45", "etherCON", "BNC", "fiber", "USB")),
        _f("phantom_required", "Needs phantom power", "bool"), _f("rf_band", "RF band"),
        _f("assigned_frequency_mhz", "Assigned frequency", "number", unit="MHz"), _f("dante_device_name", "Dante device name"),
        _f("dante_ip", "Dante IP", "ip"))),
    ("video", "Video", "other", (
        _f("max_resolution", "Max resolution"), _f("frame_rates", "Frame rates"),
        _f("io_types", "I/O", "multi_select", ("SDI", "HDMI", "NDI", "SMPTE fiber", "USB", "DisplayPort", "HDBaseT")),
        _f("lens_mount", "Lens mount"))),
    ("broadcast", "Broadcast / streaming", "stream", (
        _f("encoder_profile", "Encoder profile"), _f("stream_destination", "Stream destination"),
        _f("intercom_channel", "Intercom channel"), _f("linked_license_id", "Licence", "link", link="license"))),
    ("lighting", "Lighting", "fixture", (
        _f("firmware", "Firmware"), _f("dmx_footprint", "DMX footprint", "int", unit="ch"), _f("lamp_hours", "Lamp / source hours", "int", unit="h"),
        _f("fixture_type", "Fixture type"), _f("wattage", "Wattage", "number", unit="W"), _f("dmx_universe", "DMX universe", "int"),
        _f("dmx_address", "DMX address", "int"), _f("dmx_mode", "DMX mode"), _f("lamp_type", "Lamp", "link", link="stock"),
        _f("lamp_hours_rated", "Rated lamp hours", "int", unit="h"), _f("color_temp_k", "Colour temperature", "int", unit="K"),
        _f("cri", "CRI", "int"), _f("rigging_position", "Rigging position"), _f("safety_cable", "Safety cable", "bool"))),
    ("cable", "Cable", "other", (
        _f("cable_type", "Cable type"), _f("length_ft", "Length", "number", unit="ft"), _f("connector_a", "Connector A"),
        _f("connector_b", "Connector B"), _f("gauge", "Gauge"), _f("color_band_id", "Colour band"),
        _f("last_continuity_test_date", "Last continuity test", "date"))),
    ("tool", "Tool / test gear", "other", (
        _f("calibration_due", "Calibration due", "date"),)),
    ("kit", "Kits and cases", "container", ()),
    ("other", "Other", "other", ()),
    ("consumable", "Consumables", "other", ()),
    ("cable_bulk", "Bulk cable", "other", ()),
    ("lamp", "Lamps", "other", ()),
    ("battery", "Batteries", "other", ()),
    ("tape", "Tape", "other", ()),
    ("connector", "Connectors", "other", ()),
)
CATEGORY_IDS = tuple(c[0] for c in CATEGORIES)

# id → (parent, tracking, tag prefix); "" = top level / inherited / none
_SEED_PLACE: Dict[str, Tuple[str, str, str]] = {
    "it": ("", "serialized", "IT"), "computer": ("it", "", ""), "server": ("it", "", ""), "mobile": ("it", "", ""), "peripheral": ("it", "", ""),
    "nw": ("", "serialized", "NW"), "network": ("nw", "", ""), "infrastructure": ("nw", "", ""),
    "av": ("", "serialized", "AV"), "audio": ("av", "", ""), "video": ("av", "", ""), "broadcast": ("av", "", ""),
    "lighting": ("", "serialized", "LX"), "cable": ("", "serialized", "CB"), "tool": ("", "serialized", "TL"), "kit": ("", "serialized", "KT"), "other": ("", "serialized", "GN"),
    "consumable": ("", "stock", ""), "cable_bulk": ("consumable", "", ""), "lamp": ("consumable", "", ""), "battery": ("consumable", "", ""),
    "tape": ("consumable", "", ""), "connector": ("consumable", "", ""),
}

_DISCIPLINE_CATEGORY = {"audio": "av", "video": "av", "control": "av", "lighting": "lighting", "network": "network", "power": "infrastructure"}
_KIND_CATEGORY = {"computer": "computer", "container": "other", "patch_panel": "other", "other": "other", "stream": "av"}

Tree = Dict[str, Dict[str, Any]]


class SpecError(ValueError):
    def __init__(self, key: str, message: str) -> None:
        super().__init__(message)
        self.key = key


def seed_nodes() -> List[Dict[str, Any]]:
    """The built-in category nodes (own fields only), in display order."""
    out = []
    for cid, label, kind, fields in CATEGORIES:
        parent, tracking, prefix = _SEED_PLACE[cid]
        node: Dict[str, Any] = {"id": cid, "label": label, "parent": parent, "default_kind": kind, "fields": [dict(f) for f in fields], "builtin": True}
        if tracking:
            node["tracking"] = tracking
        if prefix:
            node["tag_prefix"] = prefix
        out.append(node)
    return out


def build_tree(nodes: List[Dict[str, Any]]) -> Tree:
    """id → node with the effective values a caller needs: ``top``, ``path`` (``IT › Server``), ``tracking`` and
    ``tag_prefix`` (inherited from the nearest ancestor that sets them), ``retired`` (self or an ancestor) and
    ``all_fields`` (ancestors' fields first, then the node's own); the node's own values stay as ``tracking_own``,
    ``tag_prefix_own`` and ``retired_own``. Keeps the input order; ignores cycles."""
    by_id = {n["id"]: n for n in nodes}
    out: Tree = {}
    for n in nodes:
        chain, cur, seen = [], n, set()
        while cur is not None and cur["id"] not in seen:
            seen.add(cur["id"])
            chain.append(cur)
            cur = by_id.get(cur.get("parent") or "")
        chain.reverse()
        fields: List[Dict[str, Any]] = []
        keys = set()
        for c in chain:
            for f in c.get("fields") or []:
                if f["key"] not in keys:
                    keys.add(f["key"])
                    fields.append(dict(f, owner=c["id"]))
        tracking = next((c["tracking"] for c in reversed(chain) if c.get("tracking")), "serialized")
        prefix = next((c["tag_prefix"] for c in reversed(chain) if c.get("tag_prefix")), "")
        out[n["id"]] = dict(n, top=chain[0]["id"], path=" \u203a ".join(str(c.get("label") or c["id"]) for c in chain),
                            depth=len(chain) - 1, tracking=tracking, tag_prefix=prefix,
                            retired=any(c.get("retired") for c in chain), all_fields=fields,
                            tracking_own=str(n.get("tracking") or ""), tag_prefix_own=str(n.get("tag_prefix") or ""),
                            retired_own=bool(n.get("retired")))
    return out


SEED_TREE: Tree = build_tree(seed_nodes())


def _tree(tree: Optional[Tree]) -> Tree:
    return SEED_TREE if tree is None else tree


def category_for_kind(kind: str) -> str:
    """The category an item without one belongs to, from its device kind."""
    k = str(kind or "other")
    if k in _KIND_CATEGORY:
        return _KIND_CATEGORY[k]
    meta = KINDS.get(k) if isinstance(KINDS, dict) else None
    disc = str((meta or {}).get("discipline") or "")
    return _DISCIPLINE_CATEGORY.get(disc, "other")


def effective_category(item: Dict[str, Any], tree: Optional[Tree] = None) -> str:
    c = str(item.get("category") or "")
    return c if c in _tree(tree) else category_for_kind(str(item.get("kind") or "other"))


def default_kind(category: str, tree: Optional[Tree] = None) -> str:
    c = _tree(tree).get(category)
    return str(c.get("default_kind") or "other") if c else "other"


def spec_fields(category: str, tree: Optional[Tree] = None) -> Tuple[Dict[str, Any], ...]:
    """Every field of ``category`` including inherited ones; retired fields carry ``retired: true``."""
    c = _tree(tree).get(category)
    return tuple(c["all_fields"]) if c else ()


def clean_field_value(field: Dict[str, Any], v: Any) -> Any:
    """The stored value for one spec field, ``None`` to clear; SpecError on a bad value."""
    key, typ = field["key"], field["type"]
    if v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, list) and not v):
        return None
    if typ == "bool":
        if isinstance(v, bool):
            return v
        if str(v).strip().lower() in ("true", "yes", "1"):
            return True
        if str(v).strip().lower() in ("false", "no", "0"):
            return False
        raise SpecError(key, f"{field['label']} must be yes or no")
    if typ == "multi_select":
        vals = v if isinstance(v, list) else re.split(r"\s*,\s*", str(v)) if isinstance(v, str) else None
        if vals is None or len(vals) > MAX_MULTI:
            raise SpecError(key, f"{field['label']} must be a list")
        opts = list(field.get("options") or [])
        picked = set()
        for x in vals:
            s = str(x).strip() if isinstance(x, (str, int, float)) and not isinstance(x, bool) else None
            if s is None or s not in opts:
                raise SpecError(key, f"{field['label']} must be among {', '.join(opts)}")
            picked.add(s)
        return [o for o in opts if o in picked] or None
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise SpecError(key, f"{field['label']} has a bad value")
    if typ in ("int", "number"):
        try:
            n = float(str(v).strip())
        except ValueError:
            raise SpecError(key, f"{field['label']} must be a number")
        if n != n or n < 0 or n > 1e12:
            raise SpecError(key, f"{field['label']} must be a number ≥ 0")
        if typ == "int":
            if n != int(n):
                raise SpecError(key, f"{field['label']} must be a whole number")
            return int(n)
        return int(n) if n == int(n) else n
    s = str(v).strip()
    if typ == "date":
        if not DATE_RE.match(s):
            raise SpecError(key, f"{field['label']} must be YYYY-MM-DD")
        return s
    if typ == "select":
        if s not in field.get("options", []):
            raise SpecError(key, f"{field['label']} must be one of {', '.join(field.get('options', []))}")
        return s
    if typ == "ip":
        try:
            return str(ipaddress.ip_address(s))
        except ValueError:
            raise SpecError(key, f"{field['label']} must be an IP address")
    if typ == "mac":
        m = normalize_mac(s)
        if not m:
            raise SpecError(key, f"{field['label']} must be a MAC address")
        return m
    if typ == "link":
        pat = LINK_TARGETS.get(str(field.get("link") or ""))
        if pat is None or not pat.match(s):
            raise SpecError(key, f"{field['label']} must be the id of a {field.get('link') or 'record'}")
        return s
    return s[:SPEC_TEXT_MAX]


def clean_specs(category: str, raw: Any, base: Optional[Dict[str, Any]] = None, tree: Optional[Tree] = None) -> Dict[str, Any]:
    """``base`` specs patched with ``raw`` and kept to ``category``'s fields (others are dropped). A retired field
    keeps its stored value and accepts only that value or a clear. SpecError for an unknown key in ``raw``, a bad
    value or a new value for a retired field."""
    if raw is not None and not isinstance(raw, dict):
        raise SpecError("", "specs must be an object")
    fields = {f["key"]: f for f in spec_fields(category, tree)}
    out = {k: v for k, v in (base or {}).items() if k in fields}
    for k, v in (raw or {}).items():
        if k not in fields:
            raise SpecError(str(k), f"'{k}' is not a field of the {category} category")
        val = clean_field_value(fields[k], v)
        if fields[k].get("retired") and val is not None and val != out.get(k):
            raise SpecError(str(k), f"{fields[k]['label']} is retired; it keeps its old value only")
        if val is None:
            out.pop(k, None)
        else:
            out[k] = val
    return {f: out[f] for f in fields if f in out}


def as_dict(tree: Optional[Tree] = None, lifecycles: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """``{categories: [{id, label, path, parent, top, default_kind, tracking, tag_prefix, retired, fields}], lifecycles}``
    for the client; ``fields`` are the effective fields (inherited first)."""
    cats: List[Dict[str, Any]] = []
    for n in _tree(tree).values():
        cats.append({"id": n["id"], "label": n.get("label") or n["id"], "path": n["path"], "parent": n.get("parent") or "",
                     "top": n["top"], "default_kind": n.get("default_kind") or "other", "tracking": n["tracking"], "tag_prefix": n["tag_prefix"],
                     "retired": n["retired"], "fields": [{k: v for k, v in f.items() if k != "owner"} for f in n["all_fields"]]})
    lcs = lifecycles if lifecycles is not None else [{"id": k, "label": v} for k, v in LIFECYCLES]
    return {"categories": cats, "lifecycles": lcs}
