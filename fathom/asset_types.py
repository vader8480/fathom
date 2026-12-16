"""Asset categories, lifecycle states and the typed, category-specific spec fields of equipment shelf
items (SPEC §4.14, FR-SHELF-09..12). The browser renders the item form from ``as_dict()`` (served by
``GET /api/v2/shelf``), so this module is the one definition of both.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .vocab import KINDS

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SPEC_TEXT_MAX = 200

LIFECYCLES: Tuple[Tuple[str, str], ...] = (
    ("on_order", "On order"), ("in_stock", "In stock"), ("in_use", "In use"), ("in_repair", "In repair"),
    ("lost", "Lost / stolen"), ("retired", "Retired"), ("disposed", "Disposed"),
)
LIFECYCLE_IDS = tuple(k for k, _ in LIFECYCLES)
DEFAULT_LIFECYCLE = "in_stock"
NOT_DEPLOYABLE = ("lost", "retired", "disposed")
NOT_READY = ("on_order", "in_repair")


def _f(key: str, label: str, typ: str = "text", options: Tuple[str, ...] = (), unit: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {"key": key, "label": label, "type": typ}
    if options:
        out["options"] = list(options)
    if unit:
        out["unit"] = unit
    return out


# (id, label, default kind, spec fields)
CATEGORIES: Tuple[Tuple[str, str, str, Tuple[Dict[str, Any], ...]], ...] = (
    ("av", "Audio / video", "other", (
        _f("firmware", "Firmware"), _f("power_w", "Power", "number", unit="W"))),
    ("lighting", "Lighting", "fixture", (
        _f("firmware", "Firmware"), _f("dmx_footprint", "DMX footprint", "int", unit="ch"), _f("lamp_hours", "Lamp / source hours", "int", unit="h"))),
    ("computer", "Computer", "computer", (
        _f("form_factor", "Form factor", "select", ("laptop", "desktop", "workstation", "server", "all_in_one", "mini", "thin_client", "virtual")),
        _f("os", "Operating system"), _f("os_version", "OS version"), _f("cpu", "CPU"),
        _f("ram_gb", "Memory", "number", unit="GB"), _f("storage_gb", "Storage", "number", unit="GB"),
        _f("encrypted", "Disk encrypted", "bool"), _f("primary_user", "Primary user"))),
    ("network", "Network", "network", (
        _f("device_role", "Role", "select", ("switch", "router", "firewall", "access_point", "controller", "gateway", "other")),
        _f("firmware", "Firmware"), _f("port_count", "Ports", "int"), _f("poe_budget_w", "PoE budget", "number", unit="W"),
        _f("management_vlan", "Management VLAN", "int"))),
    ("mobile", "Phone / tablet", "other", (
        _f("device_type", "Type", "select", ("phone", "tablet", "hotspot", "radio", "wearable", "other")),
        _f("os", "Operating system"), _f("os_version", "OS version"), _f("imei", "IMEI"), _f("phone_number", "Phone number"),
        _f("carrier", "Carrier"), _f("storage_gb", "Storage", "number", unit="GB"))),
    ("peripheral", "Peripheral", "other", (
        _f("peripheral_type", "Type", "select", ("monitor", "printer", "dock", "keyboard_mouse", "headset", "webcam", "scanner", "other")),
        _f("screen_in", "Screen size", "number", unit="in"), _f("connection", "Connection"))),
    ("infrastructure", "Power / infrastructure", "power", (
        _f("infra_type", "Type", "select", ("ups", "pdu", "rack", "battery", "generator", "hvac", "other")),
        _f("capacity_va", "Capacity", "number", unit="VA"), _f("battery_installed", "Battery installed", "date"))),
    ("tool", "Tool / test gear", "other", (
        _f("calibration_due", "Calibration due", "date"),)),
    ("other", "Other", "other", ()),
)
CATEGORY_IDS = tuple(c[0] for c in CATEGORIES)
_BY_ID = {c[0]: c for c in CATEGORIES}

_DISCIPLINE_CATEGORY = {"audio": "av", "video": "av", "control": "av", "lighting": "lighting", "network": "network", "power": "infrastructure"}
_KIND_CATEGORY = {"computer": "computer", "container": "other", "patch_panel": "other", "other": "other", "stream": "av"}


class SpecError(ValueError):
    def __init__(self, key: str, message: str) -> None:
        super().__init__(message)
        self.key = key


def category_for_kind(kind: str) -> str:
    """The category an item without one belongs to, from its device kind."""
    k = str(kind or "other")
    if k in _KIND_CATEGORY:
        return _KIND_CATEGORY[k]
    meta = KINDS.get(k) if isinstance(KINDS, dict) else None
    disc = str((meta or {}).get("discipline") or "")
    return _DISCIPLINE_CATEGORY.get(disc, "other")


def effective_category(item: Dict[str, Any]) -> str:
    c = str(item.get("category") or "")
    return c if c in _BY_ID else category_for_kind(str(item.get("kind") or "other"))


def default_kind(category: str) -> str:
    c = _BY_ID.get(category)
    return c[2] if c else "other"


def spec_fields(category: str) -> Tuple[Dict[str, Any], ...]:
    c = _BY_ID.get(category)
    return c[3] if c else ()


def _clean_value(field: Dict[str, Any], v: Any) -> Any:
    """The stored value for one spec field, ``None`` to clear; SpecError on a bad value."""
    key, typ = field["key"], field["type"]
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if typ == "bool":
        if isinstance(v, bool):
            return v
        if str(v).strip().lower() in ("true", "yes", "1"):
            return True
        if str(v).strip().lower() in ("false", "no", "0"):
            return False
        raise SpecError(key, f"{field['label']} must be yes or no")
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
    return s[:SPEC_TEXT_MAX]


def clean_specs(category: str, raw: Any, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``base`` specs patched with ``raw`` and kept to ``category``'s fields (others are dropped).
    SpecError for an unknown key in ``raw`` or a bad value."""
    if raw is not None and not isinstance(raw, dict):
        raise SpecError("", "specs must be an object")
    fields = {f["key"]: f for f in spec_fields(category)}
    out = {k: v for k, v in (base or {}).items() if k in fields}
    for k, v in (raw or {}).items():
        if k not in fields:
            raise SpecError(str(k), f"'{k}' is not a field of the {category} category")
        val = _clean_value(fields[k], v)
        if val is None:
            out.pop(k, None)
        else:
            out[k] = val
    return {f: out[f] for f in fields if f in out}


def as_dict() -> Dict[str, Any]:
    """``{categories: [{id, label, default_kind, fields}], lifecycles: [{id, label}]}`` for the client."""
    cats: List[Dict[str, Any]] = [{"id": c[0], "label": c[1], "default_kind": c[2], "fields": [dict(f) for f in c[3]]} for c in CATEGORIES]
    return {"categories": cats, "lifecycles": [{"id": k, "label": v} for k, v in LIFECYCLES]}
