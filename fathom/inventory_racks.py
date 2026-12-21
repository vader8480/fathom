"""Rack locations (SPEC FR-AIM-11..13, §4.25): a shelf location of kind ``rack`` has ``u_height`` (1–60, default
42), ``numbering`` (``bottom`` default, ``top``) and an optional ``project_rack {project, rack}`` link. An asset
there may hold ``rack_u {u, face, height?}``: ``u`` is the lowest unit counted from the bottom whatever the
numbering, ``face`` is ``front`` (default) or ``rear`` and the two faces are independent, and the height is
``rack_u.height``, else the item's library model ``ru``, else 1.

The fit rule (``fit``) mirrors ``assets-core.rackFit`` (which runs ``rack-core.fits`` on a synthetic doc of
half-depth placements); ``tests/fixtures/inventory_rack_contract.json`` pins both.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import library
from .inventory_store import InventoryError

U_DEFAULT = 42
U_MAX = 60
FACES = ("front", "rear")
NUMBERING = ("bottom", "top")


def _int(v: Any) -> Optional[int]:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        n = int(str(v).strip())
    except ValueError:
        return None
    return n


def clean_rack_fields(loc: Dict[str, Any], ent: Dict[str, Any]) -> None:
    """Copy the rack settings of a location body onto ``ent`` (only for kind ``rack``)."""
    if ent.get("kind") != "rack":
        return
    lid = ent["id"]
    if loc.get("u_height") not in (None, ""):
        n = _int(loc.get("u_height"))
        if n is None or not 1 <= n <= U_MAX:
            raise InventoryError(400, f"u_height must be 1–{U_MAX}", "bad_value", {"location": lid, "field": "u_height"})
        ent["u_height"] = n
    num = str(loc.get("numbering") or "")
    if num:
        if num not in NUMBERING:
            raise InventoryError(400, "numbering must be bottom or top", "bad_enum", {"location": lid, "field": "numbering"})
        if num != "bottom":
            ent["numbering"] = num
    link = loc.get("project_rack")
    if link not in (None, "", {}):
        if not isinstance(link, dict) or not str(link.get("project") or "").strip() or not str(link.get("rack") or "").strip():
            raise InventoryError(400, "project_rack must be {project, rack}", "bad_value", {"location": lid, "field": "project_rack"})
        ent["project_rack"] = {"project": str(link["project"]).strip()[:120], "rack": str(link["rack"]).strip()[:120]}


def u_height(loc: Optional[Dict[str, Any]]) -> int:
    n = (loc or {}).get("u_height")
    return n if isinstance(n, int) and 1 <= n <= U_MAX else U_DEFAULT


def clean_rack_u(v: Any) -> Optional[Dict[str, Any]]:
    """A ``rack_u`` body value → ``{u, face, height?}`` or None (clear); 400 on a bad shape."""
    if v in (None, "", {}):
        return None
    if not isinstance(v, dict):
        raise InventoryError(400, "rack_u must be {u, face, height?}", "bad_value", {"field": "rack_u"})
    u = _int(v.get("u"))
    if u is None or not 1 <= u <= U_MAX:
        raise InventoryError(400, f"rack_u.u must be 1–{U_MAX}", "bad_value", {"field": "rack_u"})
    face = str(v.get("face") or "front")
    if face not in FACES:
        raise InventoryError(400, "rack_u.face must be front or rear", "bad_enum", {"field": "rack_u"})
    out: Dict[str, Any] = {"u": u, "face": face}
    if v.get("height") not in (None, ""):
        h = _int(v.get("height"))
        if h is None or not 1 <= h <= U_MAX:
            raise InventoryError(400, f"rack_u.height must be 1–{U_MAX}", "bad_value", {"field": "rack_u"})
        out["height"] = h
    return out


def height_of(item: Dict[str, Any]) -> int:
    ru = item.get("rack_u") or {}
    if isinstance(ru.get("height"), int) and ru["height"] >= 1:
        return ru["height"]
    tid = item.get("template")
    if tid:
        t = library.get_template(str(tid)) or {}
        n = _int(t.get("ru"))
        if n and n >= 1:
            return min(n, U_MAX)
    return 1


def fit(units: int, placed: Iterable[Dict[str, Any]], cand: Dict[str, Any]) -> Tuple[bool, str, List[str]]:
    """``(ok, reason, conflicts)``; reason ∈ ``""``, ``out_of_range``, ``occupied``. Placements are
    ``{id, u, height, face}``; only the same face can collide."""
    u, h = int(cand["u"]), int(cand["height"])
    if u < 1 or u + h - 1 > units:
        return False, "out_of_range", []
    clash = [p["id"] for p in placed if p["id"] != cand.get("id") and p["face"] == cand["face"]
             and max(u, p["u"]) <= min(u + h - 1, p["u"] + p["height"] - 1)]
    return (False, "occupied", clash) if clash else (True, "", [])


def _placement(item: Dict[str, Any]) -> Dict[str, Any]:
    ru = item["rack_u"]
    return {"id": item["id"], "u": ru["u"], "height": height_of(item), "face": ru.get("face", "front")}


def placed_at(items: Iterable[Dict[str, Any]], loc_id: str, skip: str = "") -> List[Dict[str, Any]]:
    return [_placement(i) for i in items if i.get("rack_u") and not i.get("archived") and i.get("location") == loc_id and i.get("id") != skip]


def check_item(items: List[Dict[str, Any]], locations: List[Dict[str, Any]], item: Dict[str, Any]) -> None:
    """Refuse a ``rack_u`` at a non-rack location (400 ``not_a_rack``), on a pool (400), outside the rack
    (400 ``out_of_range``) or over another unit on that face (409 ``rack_overlap`` with ``details.items``)."""
    if not item.get("rack_u"):
        return
    loc = next((x for x in locations if x.get("id") == item.get("location")), None)
    if loc is None or loc.get("kind") != "rack":
        raise InventoryError(400, "only an asset at a rack location has a rack position", "not_a_rack", {"field": "rack_u"})
    if int(item.get("quantity") or 1) != 1:
        raise InventoryError(400, "a pool cannot have a rack position", "bad_value", {"field": "rack_u"})
    ok, reason, clash = fit(u_height(loc), placed_at(items, loc["id"], item.get("id", "")), _placement(item))
    if reason == "out_of_range":
        raise InventoryError(400, f"that does not fit in a {u_height(loc)}U rack", "out_of_range", {"field": "rack_u"})
    if not ok:
        raise InventoryError(409, "another unit is in that space", "rack_overlap", {"field": "rack_u", "items": clash})


def check_locations(locations: List[Dict[str, Any]], items: List[Dict[str, Any]]) -> None:
    """After a location-tree change every racked asset must still be at a rack that holds it (409 ``rack_in_use``)."""
    by_id = {x["id"]: x for x in locations}
    bad = []
    for it in items:
        if not it.get("rack_u") or it.get("archived"):
            continue
        loc = by_id.get(it.get("location"))
        if loc is None or loc.get("kind") != "rack" or fit(u_height(loc), [], _placement(it))[1] == "out_of_range":
            bad.append(it["id"])
    if bad:
        raise InventoryError(409, "racked assets would no longer fit; unrack or move them first", "rack_in_use", {"items": bad[:50]})


def view(locations: List[Dict[str, Any]], items: List[Dict[str, Any]], loc_id: str) -> Dict[str, Any]:
    """``{location, u_height, numbering, project_rack, units [{id, name, asset_tag, u, face, height}], unplaced
    [{id, name, asset_tag}]}`` for a rack location; 404 for an unknown one, 400 ``not_a_rack``."""
    loc = next((x for x in locations if x.get("id") == loc_id), None)
    if loc is None:
        raise InventoryError(404, "no such location", "not_found")
    if loc.get("kind") != "rack":
        raise InventoryError(400, "that location is not a rack", "not_a_rack")
    here = [i for i in items if i.get("location") == loc_id and not i.get("archived")]
    units = []
    for i in here:
        if i.get("rack_u"):
            p = _placement(i)
            units.append({"id": i["id"], "name": i.get("name") or "", "asset_tag": i.get("asset_tag") or "", "u": p["u"], "face": p["face"],
                          "height": p["height"]})
    unplaced = [{"id": i["id"], "name": i.get("name") or "", "asset_tag": i.get("asset_tag") or "", "height": height_of(i)}
                for i in here if not i.get("rack_u") and int(i.get("quantity") or 1) == 1]
    units.sort(key=lambda r: (-r["u"], r["face"]))
    unplaced.sort(key=lambda r: (r["asset_tag"] or "~", r["name"].lower()))
    return {"location": loc, "u_height": u_height(loc), "numbering": loc.get("numbering") or "bottom", "project_rack": loc.get("project_rack"),
            "units": units, "unplaced": unplaced}
