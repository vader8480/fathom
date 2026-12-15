"""Device swap / re-template (Knox "Swap device…"): give an existing device another library
template while it keeps its identity, its metadata and its wiring.

``swap_plan(doc, device_id, template)`` maps every old port onto a port of the new template
(same id, else same name, else same group and number, else same medium and direction), checks
each mapped connection (direction, medium, channels, connector), and lists the cabled ports it
could not map as **unresolved**: the caller must map them by hand, keep the old port on the
device, or drop the port and its cables. Nothing is lost silently: unmapped labels, notes,
interface and switch links, console channel links and explicit routing pairs are reported.
The plan carries the ops (one ``put`` of the device, the re-pointed or deleted cables, the
switch links of other devices and the scene snapshots); it is ``applicable`` only when no
cabled port is unresolved and no mapping has an error. Pure: never writes.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from . import racks, scenes, schema
from .library import expand_port_groups, get_template
from .vocab import kind_discipline, medium_carries

Doc = Dict[str, Any]

KEEP = "keep"
DROP = "drop"
AUTO = "auto"
MATCHES = ("id", "name", "group", "type")

# Device fields the swap carries over unchanged (shown as "Kept" in the preview).
KEPT_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("name", "name"), ("room", "room"), ("system", "system"), ("location", "location"), ("status", "status"),
    ("tags", "tags"), ("note", "notes"), ("code", "label code"), ("short_code", "short code"),
    ("inventory", "inventory"), ("interfaces", "interfaces"), ("rack", "rack placement"), ("patch", "patch position"),
    ("flow", "map placement"), ("container", "container"), ("count", "quantity"), ("weight_kg", "weight override"),
    ("power_w", "power override"), ("channels", "console channels"), ("dante_name", "Dante name"),
    ("merged_from", "merge history"), ("aliases", "aliases"), ("clock", "clock"), ("network_tier", "network tier"),
    ("redundancy", "redundancy"), ("poe", "PoE"), ("video", "video settings"),
)
CHANGED_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("template", "Template"), ("kind", "Kind"), ("discipline", "Discipline"), ("manufacturer", "Manufacturer"),
    ("model", "Model"), ("brand", "Brand"), ("name", "Name"), ("dante", "Dante"), ("dmx", "DMX"),
    ("routing", "Routing"), ("rack", "Rack"), ("led_wall", "LED wall"),
)


class SwapError(ValueError):
    def __init__(self, message: str, code: str = "bad_request") -> None:
        super().__init__(message)
        self.code = code


def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _slug(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")


def _int(v: Any) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _ports(dev: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [p for p in dev.get("ports") or [] if isinstance(p, dict) and p.get("id")]


def _port_title(p: Optional[Dict[str, Any]]) -> str:
    if not p:
        return ""
    name = str(p.get("name") or p.get("id") or "")
    return f"{name} \u201c{p['label']}\u201d" if p.get("label") else name


def _device_map(doc: Doc) -> Dict[str, Dict[str, Any]]:
    return {d["id"]: d for d in doc.get("devices") or [] if isinstance(d, dict) and d.get("id")}


def _routing_of(value: Any) -> Optional[Dict[str, Any]]:
    if isinstance(value, str) and value:
        return {"mode": value}
    if isinstance(value, dict) and value.get("mode"):
        return copy.deepcopy(value)
    return None


# ------------------------------------------------------------------ cables touching the device

def _cable_ends(cables: List[Any], device_id: str) -> List[Tuple[Dict[str, Any], str]]:
    out = []
    for c in cables or []:
        if not isinstance(c, dict):
            continue
        for end in ("from", "to"):
            ep = c.get(end)
            if isinstance(ep, dict) and ep.get("device") == device_id and ep.get("port"):
                out.append((c, end))
    return out


def _scene_entries(doc: Doc) -> List[Dict[str, Any]]:
    return [s for s in scenes.scenes(doc) if isinstance(s.get("data"), dict)]


def _usage(doc: Doc, device_id: str) -> Dict[str, Dict[str, Any]]:
    """Per old port id: the live cables (with the end this device is on) and scene-only cables."""
    use: Dict[str, Dict[str, Any]] = {}
    live_ids: Set[str] = set()
    for c, end in _cable_ends(doc.get("cables") or [], device_id):
        live_ids.add(str(c.get("id")))
        use.setdefault(str(c[end]["port"]), {"cables": [], "scene": []})["cables"].append((c, end))
    active = scenes.active_id(doc)
    for s in _scene_entries(doc):
        if s.get("id") == active and not s.get("base"):
            continue  # the live doc is the active scene
        for c, end in _cable_ends(s["data"].get("cables") or [], device_id):
            if str(c.get("id")) in live_ids:
                continue
            slot = use.setdefault(str(c[end]["port"]), {"cables": [], "scene": []})
            if not any(x["cable"] == c.get("id") for x in slot["scene"]):
                slot["scene"].append({"cable": c.get("id"), "scene": s.get("id"), "scene_name": s.get("name") or s.get("id"), "end": end})
    return use


def _needs(entries: List[Tuple[Dict[str, Any], str]], scene_entries: List[Dict[str, Any]]) -> Set[str]:
    """Directions the port must support: ``out`` when a cable starts there, ``in`` when one ends there."""
    need = set()
    for _, end in entries:
        need.add("out" if end == "from" else "in")
    for s in scene_entries:
        need.add("out" if s["end"] == "from" else "in")
    return need


def _dir_ok(new_dir: str, need: Set[str], old_dir: str) -> bool:
    nd = new_dir or "io"
    if need:
        return all(nd in ("io", n) for n in need)
    od = old_dir or "io"
    return nd == od or "io" in (nd, od)


# ------------------------------------------------------------------ matching

def _auto_match(old: List[Dict[str, Any]], new: List[Dict[str, Any]], claimed: Set[str], fixed: Dict[str, Any],
                need: Dict[str, Set[str]], busy: Set[str]) -> Dict[str, Tuple[str, str]]:
    """old port id -> (new port id, match) for ports without an explicit choice, pass by pass."""
    out: Dict[str, Tuple[str, str]] = {}
    free = [p for p in new if p["id"] not in claimed]
    todo = [p for p in old if p["id"] not in fixed]

    def take(o: Dict[str, Any], n: Dict[str, Any], how: str) -> None:
        out[o["id"]] = (n["id"], how)
        claimed.add(n["id"])

    def run(how: str, test, tier: Optional[int] = None) -> None:
        for o in todo:
            if o["id"] in out or (tier is not None and _tier(o) != tier):
                continue
            for n in free:
                if n["id"] in claimed:
                    continue
                if test(o, n):
                    take(o, n, how)
                    break

    run("id", lambda o, n: o["id"] == n["id"])
    run("name", lambda o, n: bool(_norm(o.get("name"))) and _norm(o.get("name")) == _norm(n.get("name"))
        and _dir_ok(n.get("dir"), need.get(o["id"], set()), o.get("dir")))
    run("group", lambda o, n: bool(o.get("group")) and _slug(o.get("group")) == _slug(n.get("group"))
        and _int(o.get("index")) == _int(n.get("index")) and _dir_ok(n.get("dir"), need.get(o["id"], set()), o.get("dir")))

    def same_type(o: Dict[str, Any], n: Dict[str, Any]) -> bool:
        return (o.get("medium") or "") == (n.get("medium") or "") and (o.get("dir") or "io") == (n.get("dir") or "io") \
            and _dir_ok(n.get("dir"), need.get(o["id"], set()), o.get("dir"))

    def _tier(o: Dict[str, Any]) -> int:
        return 0 if o["id"] in need else (1 if o["id"] in busy else 2)

    # same medium + direction: keep the number when that port is free, else the first free one;
    # cabled ports first, then labelled ones, so a spare port never takes a connected port's match
    for tier in (0, 1, 2):
        run("type", lambda o, n: same_type(o, n) and _int(o.get("index")) is not None and _int(o.get("index")) == _int(n.get("index")), tier)
        run("type", same_type, tier)
    return out


def _issues(old: Dict[str, Any], new: Dict[str, Any], entries: List[Tuple[Dict[str, Any], str]], scene_entries: List[Dict[str, Any]],
            devices: Dict[str, Dict[str, Any]], device_id: str) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    nd, nm = new.get("dir") or "io", new.get("medium") or ""
    om = old.get("medium") or ""
    cabled = bool(entries or scene_entries)
    for c, end in entries:
        tag = c.get("tag") or c.get("id")
        if end == "from" and nd == "in":
            out.append({"level": "error", "code": "bad_direction", "text": f"cable {tag} would start at an input"})
        if end == "to" and nd == "out":
            out.append({"level": "error", "code": "bad_direction", "text": f"cable {tag} would end at an output"})
        other = c.get("to" if end == "from" else "from") or {}
        far = None
        if isinstance(other, dict) and other.get("port") and other.get("device") != device_id:
            far = next((p for p in _ports(devices.get(other.get("device"), {})) if p["id"] == other.get("port")), None)
        fm = (far or {}).get("medium") or ""
        if far is not None and nm and fm and nm != fm and nm != om:
            shared = set(medium_carries(nm)) & set(medium_carries(fm))
            out.append({"level": "warn", "code": "medium_mismatch" if shared else "medium_incompatible",
                        "text": f"cable {tag}: {fm} \u2192 {nm}" + (" (needs a converter?)" if shared else " (incompatible media)")})
        need_ch = _int(c.get("channels")) or 1
        have_ch = _int(new.get("channels")) or 1
        if need_ch > have_ch:
            out.append({"level": "warn", "code": "channels_reduced", "text": f"cable {tag} carries {need_ch} channels, the new port has {have_ch}"})
    for s in scene_entries:
        if (s["end"] == "from" and nd == "in") or (s["end"] == "to" and nd == "out"):
            out.append({"level": "error", "code": "bad_direction", "text": f"cable {s['cable']} in scene {s['scene_name']} has the wrong direction for this port"})
    if not cabled:
        od = old.get("dir") or "io"
        if od != nd and "io" not in (od, nd):
            out.append({"level": "info", "code": "direction_changed", "text": f"direction {od} \u2192 {nd}"})
    if om and nm and om != nm and not any(i["code"].startswith("medium_") for i in out):
        out.append({"level": "info", "code": "medium_changed", "text": f"medium {om} \u2192 {nm}"})
    oc, nc = old.get("connector"), new.get("connector")
    if cabled and oc and nc and oc != nc:
        out.append({"level": "info", "code": "connector_changed", "text": f"connector {oc} \u2192 {nc} (adapter?)"})
    oc_ch, nc_ch = _int(old.get("channels")) or 1, _int(new.get("channels")) or 1
    if cabled and nc_ch < oc_ch and not any(i["code"] == "channels_reduced" for i in out):
        out.append({"level": "warn", "code": "channels_reduced", "text": f"{oc_ch} \u2192 {nc_ch} channels"})
    return out


def _status(issues: List[Dict[str, str]]) -> str:
    levels = {i["level"] for i in issues}
    return "error" if "error" in levels else ("warn" if "warn" in levels else "ok")


# ------------------------------------------------------------------ the plan

def _template_summary(t: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("id", "name", "manufacturer", "model", "kind", "source", "ru")
    out = {k: t.get(k) for k in keys if t.get(k) not in (None, "")}
    out["ports"] = len(expand_port_groups(copy.deepcopy(t.get("ports") or [])))
    return out


def _derived(dev: Dict[str, Any], old_t: Optional[Dict[str, Any]], key: str, tkey: Optional[str] = None) -> bool:
    """True when the device's value for ``key`` came from its old template (so the swap may replace it)."""
    if old_t is None:
        return False
    return dev.get(key) == old_t.get(tkey or key)


def _refs(dev: Dict[str, Any], doc: Doc) -> Dict[str, List[Dict[str, str]]]:
    """Non-cable references to this device's ports: own interfaces, switch links, channel links, routing."""
    refs: Dict[str, List[Dict[str, str]]] = {}
    for it in dev.get("interfaces") or []:
        if isinstance(it, dict) and it.get("port"):
            refs.setdefault(str(it["port"]), []).append({"kind": "interface", "text": f"interface {it.get('id')}"})
    for other in doc.get("devices") or []:
        if not isinstance(other, dict) or other.get("id") == dev["id"]:
            continue
        for it in other.get("interfaces") or []:
            if isinstance(it, dict) and it.get("switch") == dev["id"] and it.get("switch_port"):
                refs.setdefault(str(it["switch_port"]), []).append(
                    {"kind": "switch_link", "text": f"switch link from {other.get('name') or other['id']} ({it.get('id')})"})
    for ln in dev.get("channel_links") or []:
        if not isinstance(ln, dict):
            continue
        for end in ("from", "to"):
            ep = ln.get(end)
            if isinstance(ep, dict) and ep.get("port"):
                refs.setdefault(str(ep["port"]), []).append({"kind": "channel_link", "text": "console channel link"})
    routing = dev.get("routing") if isinstance(dev.get("routing"), dict) else {}
    if routing.get("mode") == "explicit":
        for pair in routing.get("map") or []:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                for pid in pair:
                    refs.setdefault(str(pid), []).append({"kind": "routing", "text": "routing pair"})
    return refs


def swap_plan(doc: Doc, device_id: str, template: Any, ports: Optional[Dict[str, Any]] = None, *, rename: bool = False) -> Dict[str, Any]:
    """Plan swapping ``device_id`` to ``template`` (an id or a template dict).

    ``ports`` maps old port ids to a new port id, ``"keep"`` (keep the old port on the device),
    ``"drop"`` (remove the port and delete its cables) or ``"auto"`` / ``""`` (automatic match).
    ``rename`` also gives the device the template's name. Raises ``SwapError`` (codes
    ``not_found``, ``template_not_found``, ``bad_mapping``)."""
    devices = _device_map(doc)
    dev = devices.get(device_id)
    if dev is None:
        raise SwapError(f"device '{device_id}' not found", "not_found")
    t = get_template(template, doc) if isinstance(template, str) else template
    if not isinstance(t, dict) or not t.get("id"):
        raise SwapError(f"template '{template}' not found", "template_not_found")
    t = copy.deepcopy(t)
    old_t = get_template(str(dev["template"]), doc) if dev.get("template") else None
    choices = {str(k): ("" if v is None else str(v)) for k, v in (ports or {}).items()}

    old_ports = _ports(dev)
    old_by_id = {p["id"]: p for p in old_ports}
    new_ports = expand_port_groups(copy.deepcopy(t.get("ports") or []))
    new_by_id = {p["id"]: p for p in new_ports}
    for k, v in choices.items():
        if k not in old_by_id:
            raise SwapError(f"'{k}' is not a port of {dev.get('name') or device_id}", "bad_mapping")
        if v not in ("", AUTO, KEEP, DROP) and v not in new_by_id:
            raise SwapError(f"'{v}' is not a port of template {t['id']}", "bad_mapping")

    usage = _usage(doc, device_id)
    refs = _refs(dev, doc)
    need = {pid: _needs(u["cables"], u["scene"]) for pid, u in usage.items()}
    busy = {p["id"] for p in old_ports if p["id"] in usage or p.get("label") or p.get("note") or p.get("fields") or p["id"] in refs}

    # explicit choices first, then the automatic passes for the rest
    fixed: Dict[str, Any] = {}
    claimed: Set[str] = set()
    dup_targets: Set[str] = set()
    for p in old_ports:
        v = choices.get(p["id"], "")
        if v in ("", AUTO):
            continue
        if v in new_by_id:
            if v in claimed:
                dup_targets.add(p["id"])
            claimed.add(v)
        fixed[p["id"]] = v
    auto = _auto_match(old_ports, new_ports, claimed, fixed, need, busy)

    rows: List[Dict[str, Any]] = []
    port_map: Dict[str, Optional[str]] = {}
    kept_ports: List[Dict[str, Any]] = []
    new_from: Dict[str, str] = {}
    taken_ids = set(new_by_id)
    for p in old_ports:
        u = usage.get(p["id"], {"cables": [], "scene": []})
        cables = [{"id": c.get("id"), "tag": c.get("tag") or "", "end": end,
                   "other": _endpoint_view(c.get("to" if end == "from" else "from"), devices)} for c, end in u["cables"]]
        row: Dict[str, Any] = {
            "port": p["id"], "name": p.get("name") or p["id"], "label": p.get("label") or "", "note": p.get("note") or "",
            "dir": p.get("dir") or "io", "medium": p.get("medium") or "", "group": p.get("group") or "",
            "cables": cables, "scene_cables": u["scene"], "refs": refs.get(p["id"], []),
            "choice": fixed.get(p["id"], AUTO), "action": None, "to": None, "match": None, "status": "", "issues": [],
        }
        cabled = bool(u["cables"] or u["scene"])
        v = fixed.get(p["id"])
        if v is None and p["id"] in auto:
            v_new, how = auto[p["id"]]
            row.update({"action": "map", "to": v_new, "match": how})
        elif v in new_by_id:
            row.update({"action": "map", "to": v, "match": "manual"})
        elif v == KEEP:
            row.update({"action": KEEP, "match": KEEP})
        elif v == DROP:
            row.update({"action": DROP, "match": DROP})
        else:
            row.update({"action": None, "match": "none"})

        if row["action"] == "map":
            n = new_by_id[row["to"]]
            row["issues"] = _issues(p, n, u["cables"], u["scene"], devices, device_id)
            if p["id"] in dup_targets:
                row["issues"].insert(0, {"level": "error", "code": "duplicate_target", "text": f"{n.get('name')} is already mapped from another port"})
            row["status"] = _status(row["issues"])
            row["to_name"] = n.get("name") or n["id"]
            port_map[p["id"]] = n["id"]
            new_from.setdefault(n["id"], p["id"])
        elif row["action"] == KEEP:
            kid = p["id"]
            k = 1
            while kid in taken_ids:
                kid = f"{p['id']}-old" + (f"-{k}" if k > 1 else "")
                k += 1
            taken_ids.add(kid)
            kp = copy.deepcopy(p)
            kp["id"] = kid
            kp["origin"] = "user"
            kept_ports.append(kp)
            port_map[p["id"]] = kid
            row["status"] = "kept"
            row["to"] = kid
            if kid != p["id"]:
                row["issues"].append({"level": "info", "code": "renamed", "text": f"kept as {kid} (the new template uses {p['id']})"})
        elif row["action"] == DROP:
            port_map[p["id"]] = None
            row["status"] = "removed" if cabled else "dropped"
            if cabled:
                n_c = len(u["cables"]) + len(u["scene"])
                row["issues"].append({"level": "warn", "code": "cables_deleted", "text": f"{n_c} cable{'s' if n_c != 1 else ''} will be deleted"})
        else:
            if cabled:
                row["status"] = "unresolved"
                row["issues"].append({"level": "error", "code": "unresolved", "text": "no matching port: map it, keep the old port, or drop it and its cables"})
            else:
                port_map[p["id"]] = None
                row["action"] = DROP
                row["status"] = "dropped"
        if row["action"] == DROP or row["status"] == "unresolved":
            lost = []
            if p.get("label"):
                lost.append(f"label \u201c{p['label']}\u201d")
            if p.get("note"):
                lost.append("note")
            if p.get("fields"):
                lost.append("patch-table column values")
            lost += [r["text"] for r in refs.get(p["id"], [])]
            if lost:
                row["issues"].append({"level": "warn", "code": "lost", "text": "drops " + ", ".join(dict.fromkeys(lost))})
        rows.append(row)

    unresolved = [r["port"] for r in rows if r["status"] == "unresolved"]
    errors = [r["port"] for r in rows if r["status"] == "error"]

    # ---- the new device
    new = copy.deepcopy(dev)
    new["kind"] = t.get("kind") or dev.get("kind") or "other"
    if t.get("discipline") and t["discipline"] != kind_discipline(new["kind"]):
        new["discipline"] = t["discipline"]
    else:
        new.pop("discipline", None)
    for k in ("manufacturer", "model", "brand"):
        if t.get(k):
            new[k] = t[k]
        elif _derived(dev, old_t, k):
            new.pop(k, None)
    new["template"] = t["id"]
    # The wall's panel spec describes the old model; the quantity (count) stays, the wall editor does not.
    dropped_wall = bool(new.pop("led_wall", None))
    if rename:
        new["name"] = t.get("name") or t.get("model") or new.get("name")
    if t.get("dante"):
        new["dante"] = True
    elif dev.get("dante") and old_t and old_t.get("dante"):
        new.pop("dante", None)
    dmx = dict(new.get("dmx") or {})
    if t.get("dmx_footprint"):
        dmx["footprint"] = t["dmx_footprint"]
    elif old_t and dmx.get("footprint") is not None and dmx.get("footprint") == old_t.get("dmx_footprint"):
        dmx.pop("footprint", None)
    if dmx:
        new["dmx"] = dmx
    else:
        new.pop("dmx", None)

    warnings: List[str] = []
    old_routing = _routing_of(dev.get("routing"))
    if old_routing is None or (old_t is not None and old_routing == _routing_of(old_t.get("routing"))):
        tr = _routing_of(t.get("routing"))
        if tr:
            new["routing"] = tr
        else:
            new.pop("routing", None)
    elif old_routing.get("mode") == "explicit":
        pairs, lost_pairs = [], 0
        for pair in old_routing.get("map") or []:
            if isinstance(pair, (list, tuple)) and len(pair) == 2 and port_map.get(str(pair[0])) and port_map.get(str(pair[1])):
                pairs.append([port_map[str(pair[0])], port_map[str(pair[1])]])
            else:
                lost_pairs += 1
        new["routing"] = dict(old_routing, map=pairs)
        if lost_pairs:
            warnings.append(f"{lost_pairs} explicit routing pair{'s' if lost_pairs != 1 else ''} dropped with unmapped ports")

    ports_out = []
    for n in new_ports:
        src = old_by_id.get(new_from.get(n["id"], ""))
        if src is not None:
            for k in ("label", "note", "fields"):
                if src.get(k):
                    n[k] = copy.deepcopy(src[k])
        ports_out.append(n)
    new["ports"] = ports_out + kept_ports

    if isinstance(new.get("interfaces"), list):
        itfs = []
        for it in new["interfaces"]:
            if isinstance(it, dict) and it.get("port") and str(it["port"]) in port_map:
                it = dict(it)
                if port_map[str(it["port"])]:
                    it["port"] = port_map[str(it["port"])]
                else:
                    it.pop("port")
            itfs.append(it)
        new["interfaces"] = itfs
    if isinstance(new.get("channel_links"), list):
        links = []
        for ln in new["channel_links"]:
            if isinstance(ln, dict):
                ln = copy.deepcopy(ln)
                for end in ("from", "to"):
                    ep = ln.get(end)
                    if isinstance(ep, dict) and ep.get("port") and str(ep["port"]) in port_map:
                        target = port_map[str(ep["port"])]
                        if target:
                            ep["port"] = target
                        else:
                            ln[end] = {"text": str(old_by_id[str(ep["port"])].get("name") or ep["port"])}
            links.append(ln)
        new["channel_links"] = links

    rk = new.get("rack") if isinstance(new.get("rack"), dict) else None
    old_ru, new_ru = _int((old_t or {}).get("ru")), _int(t.get("ru"))
    if rk and rk.get("id") and new_ru and new_ru != old_ru:
        if rk.get("height") is None or (old_ru and _int(rk.get("height")) == old_ru):
            rk = dict(rk, height=new_ru)
            new["rack"] = rk

    # ---- ops
    ops: List[Dict[str, Any]] = [{"op": "put", "coll": "devices", "id": device_id, "value": new}]
    moved = removed = 0
    for c in doc.get("cables") or []:
        if not isinstance(c, dict):
            continue
        res = _remap_cable(c, device_id, port_map)
        if res is None:
            continue
        if res is False:
            ops.append({"op": "del", "coll": "cables", "id": c["id"]})
            removed += 1
        else:
            ops.append({"op": "put", "coll": "cables", "id": c["id"], "value": res})
            moved += 1
    for other in doc.get("devices") or []:
        if not isinstance(other, dict) or other.get("id") == device_id or not isinstance(other.get("interfaces"), list):
            continue
        changed = False
        itfs = []
        for it in other["interfaces"]:
            if isinstance(it, dict) and it.get("switch") == device_id and str(it.get("switch_port") or "") in port_map:
                sp = str(it["switch_port"])
                target = port_map[sp]
                it = dict(it, switch_port=target or str(old_by_id[sp].get("name") or sp))
                changed = changed or it["switch_port"] != sp
            itfs.append(it)
        if changed:
            ops.append({"op": "merge", "coll": "devices", "id": other["id"], "value": {"interfaces": itfs}})
    scene_removed = 0
    for s in _scene_entries(doc):
        data = s["data"]
        cables_out, hit = [], False
        for c in data.get("cables") or []:
            res = _remap_cable(c, device_id, port_map) if isinstance(c, dict) else None
            if res is None:
                cables_out.append(c)
                continue
            hit = True
            if res is False:
                scene_removed += 1
            else:
                cables_out.append(res)
        if hit:
            ops.append({"op": "put", "coll": "scenes", "id": s["id"], "value": dict(s, data=dict(data, cables=cables_out))})

    applicable = not unresolved and not errors
    if applicable and rk and rk.get("id"):
        def overlaps(d: Doc) -> Set[Tuple[str, str]]:
            return {(x["a"], x["b"]) for x in racks.collisions(d, str(rk["id"])) if device_id in (x["a"], x["b"])}
        if overlaps(schema.apply_ops(doc, ops)[0]) - overlaps(doc):
            warnings.append(f"{dev.get('name') or device_id} now overlaps other gear in rack {rk['id']} ({new_ru}U); move it after the swap")
    if not applicable:
        ops = []  # never hand out ops that would delete the cables still waiting for a decision
    if dropped_wall:
        warnings.append(f"the LED wall settings are removed; the quantity ({dev.get('count', 1)}) is kept")
    for k in ("weight_kg", "power_w"):
        if dev.get(k) is not None:
            warnings.append(f"the device's own {k.replace('_', ' ')} override ({dev[k]}) is kept over the template value")

    changes = []
    for key, label in CHANGED_FIELDS:
        if dev.get(key) != new.get(key):
            changes.append({"field": key, "label": label, "from": dev.get(key), "to": new.get(key)})
    def kept_field(key: str) -> bool:
        if dev.get(key) in (None, "", [], {}):
            return False
        if key == "rack":
            a, b = dev.get("rack") or {}, new.get("rack") or {}
            return isinstance(a, dict) and isinstance(b, dict) and all(a.get(k) == b.get(k) for k in ("id", "u", "face", "side"))
        return key != "name" or dev.get(key) == new.get(key)
    kept = [label for key, label in KEPT_FIELDS if kept_field(key)]

    labels_carried = sum(1 for r in rows if r["action"] == "map" and (r["label"] or r["note"]))
    counts = {
        "ports_old": len(old_ports), "ports_new": len(new_ports), "mapped": sum(1 for r in rows if r["action"] == "map"),
        "kept": len(kept_ports), "dropped": sum(1 for r in rows if r["action"] == DROP), "unresolved": len(unresolved),
        "errors": len(errors), "warnings": sum(1 for r in rows if r["status"] == "warn"),
        "cables": sum(len(r["cables"]) for r in rows), "cables_moved": moved, "cables_removed": removed,
        "scene_cables_removed": scene_removed, "labels_carried": labels_carried,
        "new_unused": sum(1 for n in new_ports if n["id"] not in new_from),
    }
    old_name = " ".join(x for x in (dev.get("manufacturer"), dev.get("model")) if x) or dev.get("template") or dev.get("kind") or "device"
    new_name = " ".join(x for x in (t.get("manufacturer"), t.get("model")) if x) or t["id"]
    return {
        "device": {"id": device_id, "name": dev.get("name") or device_id, "template": dev.get("template") or "",
                   "kind": dev.get("kind") or "", "manufacturer": dev.get("manufacturer") or "", "model": dev.get("model") or ""},
        "template": _template_summary(t),
        "old_template": _template_summary(old_t) if old_t else None,
        "same_template": dev.get("template") == t["id"],
        "rename": bool(rename),
        "rows": rows,
        "new_ports": [{"id": n["id"], "name": n.get("name") or n["id"], "dir": n.get("dir") or "io", "medium": n.get("medium") or "",
                       "group": n.get("group") or "", "channels": _int(n.get("channels")) or 1, "from": new_from.get(n["id"])} for n in new_ports],
        "unresolved": unresolved,
        "errors": errors,
        "changes": changes,
        "kept": kept,
        "warnings": warnings,
        "counts": counts,
        "applicable": applicable,
        "summary": f"Swap {dev.get('name') or device_id}: {old_name} \u2192 {new_name}",
        "ops": ops,
    }


def _endpoint_view(ep: Any, devices: Dict[str, Dict[str, Any]]) -> Dict[str, str]:
    if not isinstance(ep, dict):
        return {"device": "", "device_name": "", "port": "", "port_name": ""}
    d = devices.get(str(ep.get("device") or ""), {})
    p = next((x for x in _ports(d) if x["id"] == ep.get("port")), None) if ep.get("port") else None
    return {"device": str(ep.get("device") or ""), "device_name": str(d.get("name") or ep.get("device") or ""),
            "port": str(ep.get("port") or ""), "port_name": _port_title(p) if p else str(ep.get("port") or "")}


def _remap_cable(c: Dict[str, Any], device_id: str, port_map: Dict[str, Optional[str]]) -> Any:
    """None = untouched; False = delete (an end is on a dropped port); else the re-pointed copy."""
    out = None
    for end in ("from", "to"):
        ep = c.get(end)
        if not (isinstance(ep, dict) and ep.get("device") == device_id and ep.get("port")):
            continue
        pid = str(ep["port"])
        if pid not in port_map:
            continue
        target = port_map[pid]
        if target is None:
            return False
        if target != pid:
            out = out or copy.deepcopy(c)
            out[end] = dict(out[end], port=target)
    return out


__all__ = ["AUTO", "DROP", "KEEP", "SwapError", "swap_plan"]
