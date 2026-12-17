"""Look up a new equipment model with the configured language model (FR-LIB-11, SPEC §4.5.2, §5.10.4).

The user types a manufacturer and model the library does not have; the server sends exactly those
strings (plus an optional note) once to the configured provider through the ``fathom.llm`` adapter and
asks for one ``propose_model`` tool call: kind, asset category and typed specs (§4.14), port groups
(§4.4.3), rack units and dimensions. The reply is untrusted: every field is coerced to the template
schema (``library.validate_template``) or dropped with a warning, and nothing is saved. The user edits the
draft and saves it with :func:`prepare_save`, which stamps ``ai_suggested`` provenance and the
``ai-suggested`` tag so the model stays marked "AI-suggested, verify" wherever it is listed.

Only the configured destination is ever contacted: no request field can change the provider, base URL or
model, and no URL in the reply is fetched (``source_url`` is kept as text). The transport refuses
redirects and link-local / metadata hosts (``fathom.llm.http.check_url``). Each lookup is one request,
counted against the server's daily cap.
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Any, Dict, List, Optional, Tuple

from . import asset_types, assistant_tools, library, vocab
from .library.suggest import suggest_models
from .llm import LLMError, config as llm_config
from .llm.base import Message, ToolSpec
from .llm.images import SendError, host_of, is_local_host, json_payload
from .llm.providers import PROVIDERS, make

MAX_MANUFACTURER = 120
MAX_MODEL = 120
MAX_NOTE = 500
MAX_GROUPS = 40
MAX_NOTES = 1000
MIN_MAX_TOKENS = 1800
MIN_TIMEOUT = 60.0
ROLE_REQUIRED = "editor"
ROLE_RANK = {"none": -1, "viewer": 0, "editor": 1, "admin": 2}
CONFIDENCE = ("high", "medium", "low")
TAG = "ai-suggested"
LIMITS = {"ru": 60, "depth_mm": 3000, "weight_kg": 2000, "power_w": 100000, "count": 512, "channels": 1024, "dmx_footprint": 512}
EXISTING_SCORE = 0.85

_DIR_ALIASES = {"in": "in", "input": "in", "inputs": "in", "out": "out", "output": "out", "outputs": "out", "io": "io", "i/o": "io",
                "bi": "io", "bidirectional": "io", "inout": "io", "in/out": "io"}
_MEDIUM_ALIASES = {"ethernet": "network", "rj45": "network", "lan": "network", "xlr": "analog", "mic": "analog", "line": "analog",
                   "aes": "aes3", "aes/ebu": "aes3", "fibre": "fiber", "optical": "fiber", "speakon": "speaker", "iec": "power",
                   "ac": "power", "dc": "power_dc", "serial": "rs232", "word clock": "sync", "wordclock": "sync", "ltc": "timecode"}
_STR = {"type": "string"}
_NUM = {"type": "number", "minimum": 0}
PORT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "group": {"type": "string", "description": "port group name as printed on the panel, e.g. 'Mic/Line In'"},
        "dir": {"type": "string", "enum": list(vocab.PORT_DIRS)},
        "medium": {"type": "string", "enum": sorted(vocab.MEDIA)},
        "connector": {"type": "string", "description": "e.g. XLR3F, etherCON, BNC, SFP"},
        "count": {"type": "integer", "minimum": 1, "maximum": LIMITS["count"], "description": "number of physical connectors"},
        "channels": {"type": "integer", "minimum": 1, "description": "audio channels carried by ONE connector (network / MADI / snake)"},
    },
    "required": ["group", "dir", "medium"],
}
TOOL = ToolSpec(
    name="propose_model",
    description="Describe one equipment model for an AV inventory. The user reviews and edits every field before anything is saved.",
    parameters={"type": "object", "properties": {
        "recognised": {"type": "boolean", "description": "false when you do not know this exact model; then leave the other fields empty"},
        "manufacturer": _STR, "model": _STR, "name": {"type": "string", "description": "short display name"},
        "kind": {"type": "string", "enum": sorted(vocab.KINDS)},
        "category": {"type": "string", "enum": list(asset_types.CATEGORY_IDS)},
        "specs": {"type": "object", "description": "category-specific fields (keys listed in the system prompt)"},
        "ports": {"type": "array", "items": PORT_SCHEMA},
        "ru": {"type": "integer", "minimum": 1, "maximum": LIMITS["ru"], "description": "rack units when rack-mountable"},
        "width": {"type": "string", "enum": ["full", "half"]},
        "depth_mm": _NUM, "weight_kg": _NUM, "power_w": dict(_NUM, description="maximum power draw in watts"),
        "dante": {"type": "boolean"}, "dmx_footprint": {"type": "integer", "minimum": 1, "maximum": LIMITS["dmx_footprint"]},
        "part_number": _STR, "source_url": {"type": "string", "description": "the manufacturer's product or datasheet page, if known"},
        "notes": _STR, "confidence": {"type": "string", "enum": list(CONFIDENCE)},
    }, "required": ["recognised"]},
)


def _spec_lines() -> str:
    out = []
    for cid, _label, _kind, fields in asset_types.CATEGORIES:
        if fields:
            out.append("%s: %s" % (cid, ", ".join(f["key"] + ("" if f["type"] == "text" else " (%s%s)" % (
                f["type"] if f["type"] != "select" else "/".join(f.get("options", [])), " " + f["unit"] if f.get("unit") else ""))
                for f in fields)))
    return "; ".join(out)


SYSTEM_PROMPT = (
    "You describe audio, video, lighting and IT equipment for an inventory catalog. Call propose_model once. "
    "Use the manufacturer's published specifications for the exact model named; if you do not know that exact model, "
    "set recognised to false and leave everything else empty rather than describing a similar product. "
    "ports: one entry per group of identical physical connectors on the device itself (not optional cards unless fitted as standard), "
    "with count = connectors and channels = audio channels per connector for network or multichannel links. "
    "ru only for rack-mountable units; dimensions in millimetres, weight in kilograms, power as maximum draw in watts. "
    "Leave a field out when you are not sure and set confidence low. specs keys per category: " + _spec_lines() + ". "
    "If you cannot call the tool, reply with only the same JSON object."
)
_TOOL_REJECTION = re.compile(r"tool|function", re.I)


# ----------------------------------------------------------------------------- availability

def destination(cfg: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """``{provider, label, model, host, local}`` the lookup would go to; ``None`` without a provider."""
    cfg = cfg if cfg is not None else llm_config.effective()
    cls = PROVIDERS.get(str(cfg.get("provider") or ""))
    if cls is None:
        return None
    hostname, host = host_of(llm_config.resolved_base_url(cfg))
    return {"provider": cls.id, "label": cls.label, "model": str(cfg.get("model") or ""), "host": host, "local": is_local_host(hostname)}


def status(role: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What the lookup entry needs before it is offered (``GET /api/v2/library/lookup``).

    ``reason``: ``not_configured`` (no usable provider, model or key), ``role`` (below editor), else ``None``.
    """
    cfg = cfg if cfg is not None else llm_config.effective()
    dest = destination(cfg)
    reason, message = None, "Ready."
    if dest is None or not llm_config.configured(cfg):
        reason, message = "not_configured", ("No language model is set up, so models cannot be looked up. An admin can add one under "
                                             "Settings \u203a Assistant; until then, add the model by hand.")
    elif ROLE_RANK.get(role, -1) < ROLE_RANK[ROLE_REQUIRED]:
        reason, message = "role", "Only editors and admins can add models to the library."
    return {"available": reason is None, "reason": reason, "message": message, "destination": dest if reason != "not_configured" else None,
            "role_required": ROLE_REQUIRED, "sends": ["manufacturer", "model", "note"],
            "limits": dict(LIMITS, manufacturer=MAX_MANUFACTURER, model=MAX_MODEL, note=MAX_NOTE, groups=MAX_GROUPS),
            "categories": asset_types.as_dict()["categories"]}


# ----------------------------------------------------------------------------- coercing the reply

def _s(v: Any, limit: int) -> str:
    if v is None or isinstance(v, (dict, list, bool)):
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(v))).strip()[:limit]


def _num(v: Any, cap: float) -> Optional[float]:
    if isinstance(v, bool) or v is None or v == "":
        return None
    if isinstance(v, str):
        v = re.sub(r"[^0-9.\-]", "", v.replace(",", ""))
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    if n != n or n <= 0 or n > cap:
        return None
    n = round(n, 2)
    return int(n) if n == int(n) else n


def _int(v: Any, lo: int, hi: int) -> Optional[int]:
    n = _num(v, hi)
    if n is None:
        return None
    n = int(round(n))
    return n if lo <= n <= hi else None


def _ports(raw: Any, warnings: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: Dict[str, int] = {}
    groups = raw if isinstance(raw, list) else []
    if len(groups) > MAX_GROUPS:
        warnings.append("Only the first %d port groups were kept." % MAX_GROUPS)
    for g in groups[:MAX_GROUPS]:
        if not isinstance(g, dict):
            continue
        name = _s(g.get("group") or g.get("name"), 60)
        if not name:
            warnings.append("Dropped a port group without a name.")
            continue
        key = library._slug(name)
        if key in seen:
            seen[key] += 1
            name = "%s %d" % (name, seen[key])
        else:
            seen[key] = 1
        d = _DIR_ALIASES.get(_s(g.get("dir") or g.get("direction"), 20).lower())
        if d is None:
            d = "io"
            warnings.append("%s: direction unclear, set to in/out." % name)
        medium = _s(g.get("medium"), 30).lower().replace("-", "_")
        medium = medium if medium in vocab.MEDIA else _MEDIUM_ALIASES.get(medium.replace("_", " "), "")
        if not medium:
            medium = "other"
            warnings.append("%s: signal type unknown, set to other." % name)
        grp: Dict[str, Any] = {"group": name, "dir": d, "medium": medium}
        connector = _s(g.get("connector"), 40)
        if connector:
            grp["connector"] = connector
        count = _int(g.get("count"), 1, LIMITS["count"])
        if g.get("count") not in (None, "") and count is None:
            warnings.append("%s: count out of range, set to 1." % name)
        if count and count > 1:
            grp["count"] = count
        channels = _int(g.get("channels"), 1, LIMITS["channels"])
        if channels and channels > 1:
            grp["channels"] = channels
        out.append(grp)
    return out


def _specs(category: str, raw: Any, warnings: List[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    types = {f["key"]: f["type"] for f in asset_types.spec_fields(category)}
    for k, v in raw.items():
        if types.get(k) in ("int", "number") and isinstance(v, str):
            v = re.sub(r"[^0-9.]", "", v.replace(",", ""))
        try:
            out.update(asset_types.clean_specs(category, {str(k): v}))
        except asset_types.SpecError as exc:
            warnings.append("Dropped spec %s: %s." % (_s(k, 40), str(exc).rstrip(".")))
    return asset_types.clean_specs(category, out)


def _url(v: Any) -> str:
    s = _s(v, 500)
    return s if re.match(r"^https?://[^\s]+$", s) else ""


def template_id(manufacturer: str, model: str, taken: Any = ()) -> str:
    """A free template id from the names (``allen-heath-dlive-s7000``; ``-2``, ``-3`` … when taken)."""
    base = re.sub(r"[^a-z0-9]+", "-", ("%s %s" % (manufacturer, model)).lower()).strip("-")[:72].strip("-") or "model"
    if len(base) < 2:
        base = "model-" + base
    tid, n = base, 2
    while tid in taken:
        tid, n = "%s-%d" % (base, n), n + 1
    return tid


def _taken() -> set:
    return set(library.load_library()) | {t["id"] for t in library.catalog_templates()}


def normalize(payload: Dict[str, Any], manufacturer: str, model: str, taken: Any = ()) -> Tuple[Dict[str, Any], List[str], bool, str]:
    """``(draft template, warnings, recognised, confidence)`` from the tool arguments; the typed names win over the model's."""
    warnings: List[str] = []
    recognised = payload.get("recognised") is not False
    if not recognised:
        warnings.append("The language model did not recognise this exact model. Fill in the details from the datasheet.")
        payload = {}
    kind = _s(payload.get("kind"), 40)
    if kind and kind not in vocab.KINDS:
        warnings.append("Unknown kind %r, set to other." % kind)
    kind = kind if kind in vocab.KINDS else "other"
    category = _s(payload.get("category"), 40)
    category = category if category in asset_types.CATEGORY_IDS else asset_types.category_for_kind(kind)
    manufacturer = manufacturer or _s(payload.get("manufacturer"), MAX_MANUFACTURER)
    model = model or _s(payload.get("model"), MAX_MODEL)
    t: Dict[str, Any] = {"id": template_id(manufacturer, model, taken), "manufacturer": manufacturer, "model": model,
                         "name": _s(payload.get("name"), 120) or ("%s %s" % (manufacturer, model)).strip(), "kind": kind, "category": category}
    specs = _specs(category, payload.get("specs"), warnings)
    if specs:
        t["specs"] = specs
    t["ports"] = _ports(payload.get("ports"), warnings)
    ru = _int(payload.get("ru"), 1, LIMITS["ru"])
    if ru:
        t["ru"] = ru
    if payload.get("width") in ("full", "half"):
        t["width"] = payload["width"]
    for k in ("depth_mm", "weight_kg", "power_w"):
        n = _num(payload.get(k), LIMITS[k])
        if n is not None:
            t[k] = n
        elif payload.get(k) not in (None, "", 0):
            warnings.append("Dropped %s: not a plausible number." % k)
    if payload.get("dante") is True:
        t["dante"] = True
    dmx = _int(payload.get("dmx_footprint"), 1, LIMITS["dmx_footprint"])
    if dmx:
        t["dmx_footprint"] = dmx
    part = _s(payload.get("part_number"), 80)
    if part:
        t["part_number"] = part
    url = _url(payload.get("source_url"))
    if url:
        t["source_url"] = url
    elif payload.get("source_url"):
        warnings.append("Dropped the source link: not an http(s) URL.")
    notes = _s(payload.get("notes"), MAX_NOTES)
    if notes:
        t["notes"] = notes
    t["tags"] = [TAG]
    conf = _s(payload.get("confidence"), 10)
    return t, warnings, recognised, conf if conf in CONFIDENCE else ("low" if not recognised else "medium")


# ----------------------------------------------------------------------------- lookup

def existing(manufacturer: str, model: str) -> List[Dict[str, Any]]:
    """Library models that already match the typed names well (no request is made when there is one)."""
    hits = suggest_models(manufacturer, model, "", limit=3)
    return [{k: s.get(k) for k in ("template", "manufacturer", "model", "name", "kind", "source", "score")}
            for s in hits if float(s.get("score") or 0) >= EXISTING_SCORE]


def _user_text(manufacturer: str, model: str, note: str) -> str:
    lines = ["Manufacturer: %s" % manufacturer, "Model: %s" % model]
    if note:
        lines.append("Note from the user: %s" % note)
    return "\n".join(lines)


def lookup(manufacturer: Any, model: Any, *, role: str, note: Any = "", force: bool = False, plain_text: bool = False,
           cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One provider request → ``{draft, warnings, problems, recognised, confidence, destination, ai_suggested, usage}``.

    Raises ``SendError``: 400 ``missing``, 400 ``not_configured``, 403 ``forbidden``, 409 ``exists_in_library`` (with
    ``matches``; pass ``force`` to ask anyway), 429 ``cap``, 422 ``tools_unsupported``, 502 upstream / ``bad_response``.
    """
    cfg = cfg if cfg is not None else llm_config.effective()
    manufacturer, model, note = _s(manufacturer, MAX_MANUFACTURER), _s(model, MAX_MODEL), _s(note, MAX_NOTE)
    if not manufacturer or not model:
        raise SendError(400, "enter both the manufacturer and the model", "missing")
    st = status(role, cfg)
    if not st["available"]:
        raise SendError(403 if st["reason"] == "role" else 400, st["message"], "forbidden" if st["reason"] == "role" else str(st["reason"]))
    dest = st["destination"]
    if not force:
        matches = existing(manufacturer, model)
        if matches:
            raise SendError(409, "the library already has a matching model", "exists_in_library", {"matches": matches})
    if not assistant_tools.reserve_request(cfg.get("daily_cap")):
        raise SendError(429, "the daily model request cap for this server is reached", "cap")
    provider = make(cfg)
    messages = [Message("system", SYSTEM_PROMPT), Message("user", _user_text(manufacturer, model, note))]
    tools = [] if plain_text else [TOOL]
    try:
        # No sampling parameters: reasoning models reject them, and the forced tool schema already constrains the answer.
        reply = provider.chat(messages, tools, model=dest["model"], temperature=None,
                              max_tokens=max(int(cfg.get("max_tokens") or 0), MIN_MAX_TOKENS),
                              tool_choice=TOOL.name if tools else "auto", timeout=max(float(cfg.get("timeout") or 0), MIN_TIMEOUT))
    except LLMError as exc:
        if tools and exc.status in (400, 422) and _TOOL_REJECTION.search(str(exc)):
            raise SendError(422, "%s (model %s) does not accept tool calls, so nothing was looked up. Ask again for a plain-text answer."
                            % (dest["label"], dest["model"] or "?"), "tools_unsupported") from None
        raise SendError(502, "%s could not answer: %s" % (dest["label"], exc), exc.code or "upstream", {"destination": dest}) from None
    payload: Optional[Dict[str, Any]] = None
    for call in reply.tool_calls:
        if call.name == TOOL.name and isinstance(call.arguments, dict) and "_raw" not in call.arguments:
            payload = call.arguments
            break
    if payload is None:
        payload = json_payload(reply.text)
    if payload is None:
        raise SendError(502, "the language model did not describe the model; try again or add it by hand", "bad_response")
    draft, warnings, recognised, confidence = normalize(payload, manufacturer, model, _taken())
    today = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    return {"draft": draft, "warnings": warnings, "problems": library.validate_template(draft), "recognised": recognised,
            "confidence": confidence, "destination": dest, "usage": dict(reply.usage or {}),
            "ai_suggested": {"provider": dest["provider"], "model": dest["model"][:200], "host": dest["host"][:260], "at": today}}


# ----------------------------------------------------------------------------- save

def prepare_save(raw: Any, by: str = "") -> Dict[str, Any]:
    """The reviewed draft as a custom template with ``ai_suggested`` provenance and the ``ai-suggested`` tag.

    ``SendError`` 400 ``bad_request`` / 422 ``invalid`` (``problems``) / 409 ``exists`` (``suggested_id``).
    """
    if not isinstance(raw, dict):
        raise SendError(400, "expected the reviewed model as a JSON object", "bad_request")
    t = {k: raw[k] for k in library._TEMPLATE_KEYS if k in raw}
    t.pop("image_front", None)
    t.pop("image_rear", None)
    ai = raw.get("ai_suggested") if isinstance(raw.get("ai_suggested"), dict) else {}
    stamp = {k: _s(ai.get(k), n) for k, n in library.AI_SUGGESTED_KEYS.items() if k != "by" and _s(ai.get(k), n)}
    if not stamp.get("at") or not re.match(r"^\d{4}-\d{2}-\d{2}$", stamp["at"]):
        stamp["at"] = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    if by:
        stamp["by"] = by[:120]
    t["ai_suggested"] = stamp
    tags = [x for x in (t.get("tags") if isinstance(t.get("tags"), list) else []) if isinstance(x, str) and x != TAG][:20]
    t["tags"] = [TAG] + tags
    if isinstance(t.get("specs"), dict) and not t["specs"]:
        del t["specs"]
    problems = library.validate_template(t)
    if problems:
        raise SendError(422, "the model is not valid yet", "invalid", {"problems": problems})
    taken = _taken()
    if t["id"] in taken:
        raise SendError(409, "the library already has a model with the id %s" % t["id"], "exists",
                        {"suggested_id": template_id(t["manufacturer"], t["model"], taken)})
    return t


__all__ = ["LIMITS", "PORT_SCHEMA", "SYSTEM_PROMPT", "TAG", "TOOL", "destination", "existing", "lookup", "normalize", "prepare_save",
           "status", "template_id"]
