"""Inventory roles (SPEC FR-AIM-05..07): who may see, circulate, edit, manage and configure the organisation
inventory, and which fields count as financial.

The inventory role is separate from the project role. A user without an explicit ``inventory_role`` gets one
from the global role (admin → admin, editor → technician, viewer → read_only, none → none), so existing users keep
what they could do before inventory roles existed.

==========  ====  ==========  =========  ====  ======  =========
role        view  financial   circulate  edit  manage  configure
==========  ====  ==========  =========  ====  ======  =========
admin       yes   yes         yes        yes   yes     yes
manager     yes   yes         yes        yes   yes     no
technician  yes   yes         yes        yes   no      no
volunteer   yes   no          yes        no    no      no
read_only   yes   yes         no         no    no      no
none        no    no          no         no    no      no
==========  ====  ==========  =========  ====  ======  =========
"""

from __future__ import annotations

from typing import Any, Dict, FrozenSet, Iterable, Tuple

INV_ROLES: Tuple[str, ...] = ("none", "volunteer", "read_only", "technician", "manager", "admin")
INV_ROLE_LABELS = {"none": "No access", "volunteer": "Volunteer", "read_only": "Read-only", "technician": "Technician",
                   "manager": "Manager", "admin": "Admin"}
CAPS: Tuple[str, ...] = ("view", "financial", "circulate", "edit", "manage", "configure")
_CAPS: Dict[str, FrozenSet[str]] = {
    "admin": frozenset(CAPS),
    "manager": frozenset(("view", "financial", "circulate", "edit", "manage")),
    "technician": frozenset(("view", "financial", "circulate", "edit")),
    "volunteer": frozenset(("view", "circulate")),
    "read_only": frozenset(("view", "financial")),
    "none": frozenset(),
}
_FROM_GLOBAL = {"admin": "admin", "editor": "technician", "viewer": "read_only", "none": "none"}
# The lowest global role whose default inventory role holds the capability (route tables, OpenAPI).
CAP_DEFAULT_ROLE = {"view": "viewer", "financial": "viewer", "circulate": "editor", "edit": "editor", "manage": "admin", "configure": "admin"}

FINANCIAL: Tuple[str, ...] = ("cost", "currency", "po", "invoice", "vendor", "vendor_id", "funding_source", "replacement_cost",
                              "depreciation", "purchase_price", "residual_value", "unit_cost", "last_unit_cost", "msrp",
                              "renewal_cost")


def check_role(role: Any) -> str:
    """``role`` when it is an inventory role; ValueError otherwise."""
    if role not in INV_ROLES:
        raise ValueError(f"inventory_role must be one of {', '.join(INV_ROLES)}")
    return str(role)


def role_of(user: Any) -> str:
    """The caller's inventory role: global admins are always admin, then the explicit role, then the default."""
    if not isinstance(user, dict):
        return "none"
    role = str(user.get("role") or "viewer")
    if role == "admin":
        return "admin"
    explicit = user.get("inventory_role")
    if explicit in INV_ROLES:
        return str(explicit)
    return _FROM_GLOBAL.get(role, "read_only")


def caps(role: str) -> FrozenSet[str]:
    return _CAPS.get(role, frozenset())


def can(role: str, cap: str) -> bool:
    return cap in _CAPS.get(role, frozenset())


def _strip(d: Dict[str, Any], keys: Iterable[str]) -> Dict[str, Any]:
    drop = set(keys)
    return {k: v for k, v in d.items() if k not in drop}


def redact_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """``item`` without its financial fields (and without financial specs / custom fields)."""
    out = _strip(item, FINANCIAL)
    for k in ("specs", "fields"):
        if isinstance(out.get(k), dict):
            out[k] = _strip(out[k], FINANCIAL)
    return out


FINANCIAL_FILE_KINDS: Tuple[str, ...] = ("invoice", "receipt")


def redact_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    """A history event without financial changes or values (an invoice or receipt upload keeps no file name)."""
    out = _strip(ev, FINANCIAL)
    if out.get("kind") in FINANCIAL_FILE_KINDS:
        out.pop("name", None)
        out.pop("att", None)
    ch = out.get("changes")
    if isinstance(ch, dict):
        out["changes"] = {k: v for k, v in ch.items() if k.split(".")[-1] not in FINANCIAL}
    return out
