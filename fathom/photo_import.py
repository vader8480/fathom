"""Inventory import from receipt and equipment photos (FR-INV-14..16, SPEC §5.10.2).

Opt-in at two levels: an admin turns it on under Settings › Assistant
(``llm.json`` ``photo_import``, off by default, with a minimum role), and the
user ticks a consent box naming the destination (provider, model, host) before
any image leaves the browser. The server checks that consent against the
destination it would actually use, so a provider change between "show" and
"send" is refused (409 ``destination_changed``).

Images are decoded into memory, sent in exactly one request per user confirmation to the configured provider through
the ``fathom.llm`` adapter and dropped: nothing is written to disk, logged,
cached or echoed back. The model returns *proposals*; nothing is written until
the user reviews them and calls ``apply``, which goes through the normal
``/changes`` commit path (one revision, history source ``photo-import``).

Quantity (owner decision 2026-12-15): ``device.count`` is the grouped quantity.
Units with distinct serials or asset tags become separate devices; only the
identical remainder is grouped into one device with ``count`` (absent when 1).
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import assistant_tools
from . import vocab
from .llm import LLMError, config as llm_config
from .llm.base import ImagePart, Message, ToolSpec
from .llm.providers import PROVIDERS, make

MAX_IMAGES = 4
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BYTES = 10 * 1024 * 1024
MAX_HINT = 2000
MAX_ITEMS = 60
MAX_QUANTITY = 500
MAX_DEVICES = 500
MIN_MAX_TOKENS = 2000
MIN_TIMEOUT = 60.0
ROLE_RANK = {"viewer": 0, "editor": 1, "admin": 2}
CONFIDENCE = ("high", "medium", "low")
SOURCES = ("receipt", "nameplate", "label", "other")
LIMITS = {"max_images": MAX_IMAGES, "max_image_mb": MAX_IMAGE_BYTES // (1024 * 1024), "max_total_mb": MAX_TOTAL_BYTES // (1024 * 1024),
          "max_items": MAX_ITEMS, "max_quantity": MAX_QUANTITY, "mimes": ["image/jpeg", "image/png", "image/webp", "image/gif"]}

_STR = {"type": "string"}
_STRS = {"type": "array", "items": {"type": "string"}}
ITEM_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "short human name, e.g. 'Shure SM58 microphone'"},
        "manufacturer": _STR, "model": _STR,
        "kind": {"type": "string", "enum": sorted(vocab.KINDS)},
        "quantity": {"type": "integer", "minimum": 1, "description": "units of this exact item"},
        "serials": dict(_STRS, description="serial numbers read from the image, one per unit"),
        "asset_tags": dict(_STRS, description="asset tags / inventory ids read from the image, one per unit"),
        "vendor": _STR, "unit_cost": {"type": "number", "description": "price of ONE unit"}, "currency": _STR,
        "purchase_date": {"type": "string", "description": "YYYY-MM-DD"}, "po": _STR, "notes": _STR,
        "condition": {"type": "string", "enum": list(vocab.CONDITIONS)},
        "confidence": {"type": "string", "enum": list(CONFIDENCE)},
        "source": {"type": "string", "enum": list(SOURCES)},
    },
    "required": ["name", "quantity"],
}
TOOL = ToolSpec(
    name="propose_inventory_items",
    description="Report the equipment found in the images. The user reviews every item before anything is saved.",
    parameters={"type": "object", "properties": {
        "items": {"type": "array", "items": ITEM_SCHEMA},
        "document": {"type": "object", "description": "receipt / invoice header when the image is one",
                     "properties": {"vendor": _STR, "date": _STR, "po": _STR, "currency": _STR}},
        "note": {"type": "string", "description": "anything the user should check (unreadable parts, guesses)"},
    }, "required": ["items"]},
)
SYSTEM_PROMPT = (
    "You read photos of receipts, invoices, packing slips, equipment nameplates and serial-number stickers for an "
    "audio/video/lighting inventory. Call propose_inventory_items once with every distinct item you can read. "
    "Rules: one item per distinct product; quantity = units of that product; list each readable serial number and "
    "asset tag (never invent one); unit_cost is the price of ONE unit (divide line totals by quantity); dates as "
    "YYYY-MM-DD; leave fields empty when unsure and set confidence low; skip taxes, shipping, fees and discounts. "
    "Do not describe people or anything that is not equipment. If you cannot call the tool, reply with only the "
    "same JSON object."
)
_IMAGE_REJECTION = re.compile(r"image|vision|multimodal|multi-modal|image_url|input_image|content type|modalit", re.I)
_TOOL_REJECTION = re.compile(r"tool|function", re.I)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


class PhotoImportError(Exception):
    def __init__(self, status: int, message: str, code: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


# ----------------------------------------------------------------------------- destination and availability

def _host(url: str) -> Tuple[str, str]:
    """``(hostname, display host[:port])`` of a base URL."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return "", ""
    if not parts.hostname:
        return "", ""
    shown = "[%s]" % parts.hostname if ":" in parts.hostname else parts.hostname
    return parts.hostname, shown + (":%d" % port if port else "")


def is_local_host(hostname: str) -> bool:
    """Loopback, private, link-local or ``*.local`` / ``localhost``: the image stays on this network."""
    name = (hostname or "").strip("[]").lower()
    if not name:
        return False
    if name == "localhost" or name.endswith(".localhost") or name.endswith(".local") or name.endswith(".lan"):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def destination(cfg: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """``{provider, label, model, host, local, supports_images}`` the images would go to; ``None`` without a provider."""
    cfg = cfg if cfg is not None else llm_config.effective()
    cls = PROVIDERS.get(str(cfg.get("provider") or ""))
    if cls is None:
        return None
    hostname, host = _host(llm_config.resolved_base_url(cfg))
    return {"provider": cls.id, "label": cls.label, "model": str(cfg.get("vision_model") or cfg.get("model") or ""), "host": host,
            "local": is_local_host(hostname), "supports_images": bool(cls.supports_images)}


def _project_llm_on(doc: Dict[str, Any]) -> bool:
    return bool(((doc.get("settings") or {}).get("assistant") or {}).get("llm", True))


def status(doc: Dict[str, Any], role: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What the inventory view needs before offering the import (``GET …/inventory/photo-import``).

    ``reason`` is the first blocker: ``not_configured`` (no usable provider), ``disabled`` (admin has not opted
    in), ``project_off`` (the project turned the model off), ``images_unsupported`` (the provider's API takes no
    images), ``role`` (below ``role_required``), ``locked`` (project editing lock), else ``None``.
    """
    cfg = cfg if cfg is not None else llm_config.effective()
    dest = destination(cfg)
    need = str(cfg.get("photo_import_role") or "editor")
    reason, message = None, "Ready."
    if dest is None or not llm_config.configured(dict(cfg, model=dest["model"] or cfg.get("model"))):
        reason, message = "not_configured", "No language model is set up. An admin can add one under Settings \u203a Assistant."
    elif not cfg.get("photo_import"):
        reason, message = "disabled", "Photo import is off. An admin can turn it on under Settings \u203a Assistant."
    elif not _project_llm_on(doc):
        reason, message = "project_off", "This project has the language model turned off."
    elif not dest["supports_images"]:
        reason, message = "images_unsupported", "%s cannot receive images." % dest["label"]
    elif ROLE_RANK.get(role, 0) < ROLE_RANK.get(need, 1):
        reason, message = "role", "Only %ss can import from photos on this server." % need
    elif (doc.get("settings") or {}).get("locked") is True:
        reason, message = "locked", "The project is locked for editing."
    return {"available": reason is None, "reason": reason, "message": message, "destination": dest, "role_required": need,
            "limits": dict(LIMITS)}


# ----------------------------------------------------------------------------- images

def sniff(data: bytes) -> str:
    """Image MIME type from the magic bytes; ``""`` when the bytes are not a supported image."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return ""


def decode_images(items: Any) -> List[ImagePart]:
    """``[{name?, data: base64 or data: URL}]`` → ``ImagePart`` list (type from the bytes, not the client's claim)."""
    if not isinstance(items, list) or not items:
        raise PhotoImportError(400, "add at least one photo", "no_images")
    if len(items) > MAX_IMAGES:
        raise PhotoImportError(400, "at most %d photos at a time" % MAX_IMAGES, "too_many_images")
    out: List[ImagePart] = []
    total = 0
    for i, item in enumerate(items):
        raw = item.get("data") if isinstance(item, dict) else None
        if not isinstance(raw, str) or not raw:
            raise PhotoImportError(400, "photo %d has no data" % (i + 1), "bad_image")
        if raw.startswith("data:"):
            raw = raw.partition(",")[2]
        if len(raw) > (MAX_IMAGE_BYTES * 4) // 3 + 8:
            raise PhotoImportError(413, "photo %d is larger than %d MB" % (i + 1, MAX_IMAGE_BYTES // (1024 * 1024)), "too_large")
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise PhotoImportError(400, "photo %d is not valid base64" % (i + 1), "bad_image") from None
        if len(data) > MAX_IMAGE_BYTES:
            raise PhotoImportError(413, "photo %d is larger than %d MB" % (i + 1, MAX_IMAGE_BYTES // (1024 * 1024)), "too_large")
        mime = sniff(data)
        if not mime:
            raise PhotoImportError(415, "photo %d is not a JPEG, PNG, WebP or GIF image" % (i + 1), "unsupported_format")
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise PhotoImportError(413, "photos together are larger than %d MB" % (MAX_TOTAL_BYTES // (1024 * 1024)), "too_large")
        out.append(ImagePart(mime=mime, data=data))
    return out


# ----------------------------------------------------------------------------- normalising proposals

def _s(v: Any, limit: int = 200) -> str:
    if v is None or isinstance(v, (dict, list)):
        return ""
    return re.sub(r"\s+", " ", str(v)).strip()[:limit]


def _ids(v: Any) -> List[str]:
    if isinstance(v, str):
        v = re.split(r"[,;\n]+", v)
    if not isinstance(v, list):
        return []
    out: List[str] = []
    for x in v:
        s = _s(x, 80)
        if s and s not in out:
            out.append(s)
    return out[:MAX_QUANTITY]


def _cost(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None or v == "":
        return None
    if isinstance(v, str):
        v = re.sub(r"[^0-9.\-]", "", v.replace(",", ""))
    try:
        n = round(float(v), 2)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _quantity(v: Any) -> int:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return 1
    return max(1, min(MAX_QUANTITY, n))


def normalize_item(raw: Any, document: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """One proposal row in the shape the review step edits; ``None`` when it names nothing.

    Receipt header values (``document.vendor/date/po/currency``) fill rows that lack them. Quantity is at least
    the number of serials or asset tags.
    """
    if not isinstance(raw, dict):
        return None
    doc = document if isinstance(document, dict) else {}
    manufacturer, model = _s(raw.get("manufacturer"), 120), _s(raw.get("model"), 120)
    name = _s(raw.get("name"), 120) or " ".join(x for x in (manufacturer, model) if x)
    if not name:
        return None
    kind = _s(raw.get("kind"), 40)
    serials, tags = _ids(raw.get("serials")), _ids(raw.get("asset_tags"))
    currency = _s(raw.get("currency") or doc.get("currency"), 3).upper()
    date = _s(raw.get("purchase_date") or doc.get("date"), 10)
    cond = _s(raw.get("condition"), 20)
    conf = _s(raw.get("confidence"), 10)
    src = _s(raw.get("source"), 20)
    return {
        "name": name, "manufacturer": manufacturer, "model": model,
        "kind": kind if kind in vocab.KINDS else "other",
        "quantity": max(_quantity(raw.get("quantity")), len(serials), len(tags)),
        "serials": serials, "asset_tags": tags,
        "vendor": _s(raw.get("vendor") or doc.get("vendor"), 120),
        "unit_cost": _cost(raw.get("unit_cost")),
        "currency": currency if _CURRENCY_RE.match(currency) else "",
        "purchase_date": date if _DATE_RE.match(date) else "",
        "po": _s(raw.get("po") or doc.get("po"), 60),
        "notes": _s(raw.get("notes"), 500),
        "condition": cond if cond in vocab.CONDITIONS else "",
        "confidence": conf if conf in CONFIDENCE else "medium",
        "source": src if src in SOURCES else "other",
    }


def _parse_payload(text: str) -> Optional[Dict[str, Any]]:
    """The JSON object in a text reply (a bare object or one inside a ``` fence)."""
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(t[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def proposals_from(payload: Dict[str, Any]) -> Dict[str, Any]:
    """``{"items", "document", "note"}`` from the tool arguments (or the parsed text reply)."""
    document = payload.get("document") if isinstance(payload.get("document"), dict) else {}
    items = []
    for raw in (payload.get("items") if isinstance(payload.get("items"), list) else [])[:MAX_ITEMS]:
        item = normalize_item(raw, document)
        if item is not None:
            items.append(item)
    doc_out = {k: _s(document.get(k), 120) for k in ("vendor", "date", "po", "currency") if _s(document.get(k), 120)}
    return {"items": items, "document": doc_out, "note": _s(payload.get("note"), 500)}


# ----------------------------------------------------------------------------- extraction

def check_consent(consent: Any, dest: Dict[str, Any]) -> None:
    """The user's consent must be explicit and name the destination the server would use now."""
    if not isinstance(consent, dict) or consent.get("accepted") is not True:
        raise PhotoImportError(400, "confirm that the photos may be sent to %s first" % dest["label"], "consent_required")
    seen = {k: str(consent.get(k) or "") for k in ("provider", "model", "host")}
    want = {k: str(dest.get(k) or "") for k in ("provider", "model", "host")}
    if seen != want:
        raise PhotoImportError(409, "the assistant settings changed since you confirmed; check the destination and confirm again",
                               "destination_changed", {"destination": dest})


def _user_text(hint: str, room_name: str) -> str:
    lines = ["Read the attached photo(s) and report the equipment with propose_inventory_items."]
    if room_name:
        lines.append("The equipment is for: %s." % room_name)
    if hint:
        lines.append("Note from the user: %s" % hint)
    return "\n".join(lines)


def _chat(provider: Any, messages: List[Message], tools: Sequence[ToolSpec], model: str, cfg: Dict[str, Any]) -> Any:
    return provider.chat(messages, list(tools), model=model, temperature=0.0, max_tokens=max(int(cfg.get("max_tokens") or 0), MIN_MAX_TOKENS),
                         tool_choice=TOOL.name if tools else "auto", timeout=max(float(cfg.get("timeout") or 0), MIN_TIMEOUT))


def _upstream_error(exc: LLMError, dest: Dict[str, Any]) -> PhotoImportError:
    msg = str(exc)
    if exc.status in (400, 404, 415, 422) and _IMAGE_REJECTION.search(msg):
        return PhotoImportError(422, "%s (model %s) did not accept images. Choose a vision-capable model under Settings \u203a Assistant."
                                % (dest["label"], dest["model"] or "?"), "images_unsupported", {"detail": msg[:300]})
    if exc.code == "timeout":
        return PhotoImportError(504, "the model took too long to read the photos; try fewer or smaller photos", "timeout")
    return PhotoImportError(502, msg[:500] or "the model could not be reached", "upstream", {"status": exc.status})


def extract(doc: Dict[str, Any], images: List[ImagePart], *, role: str, consent: Any, hint: str = "", room_name: str = "",
            cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Send the photos once and return proposals ``{"items", "document", "note", "destination", "usage"}``.

    The caller has already decoded the images; this function keeps no reference to them after it returns.
    """
    cfg = cfg if cfg is not None else llm_config.effective()
    st = status(doc, role, cfg)
    dest = st["destination"]
    if not st["available"]:
        code_status = {"not_configured": 400, "disabled": 403, "project_off": 403, "images_unsupported": 422, "role": 403, "locked": 423}
        raise PhotoImportError(code_status.get(st["reason"] or "", 400), st["message"],
                               "forbidden" if st["reason"] == "role" else str(st["reason"]))
    check_consent(consent, dest)
    hint = _s(hint, MAX_HINT)
    if not assistant_tools.reserve_request(cfg.get("daily_cap")):
        raise PhotoImportError(429, "the daily model request cap for this server is reached", "cap")
    provider = make(cfg)
    messages = [Message("system", SYSTEM_PROMPT), Message("user", _user_text(hint, room_name), images=list(images))]
    # Exactly one provider request per call: a model that refuses tools is reported (422 tools_unsupported),
    # never retried here; the user may then send again with consent.plain_text (no tools, JSON in the text).
    tools = [] if consent.get("plain_text") is True else [TOOL]
    try:
        try:
            reply = _chat(provider, messages, tools, dest["model"], cfg)
        except LLMError as exc:
            if tools and exc.status in (400, 422) and _TOOL_REJECTION.search(str(exc)) and not _IMAGE_REJECTION.search(str(exc)):
                raise PhotoImportError(422, "%s (model %s) does not accept tool calls, so nothing was read. Send the photos again asking for "
                                       "a plain-text list instead." % (dest["label"], dest["model"] or "?"), "tools_unsupported") from None
            raise
    except LLMError as exc:
        raise _upstream_error(exc, dest) from None
    finally:
        messages[1].images = []
    payload: Optional[Dict[str, Any]] = None
    for call in reply.tool_calls:
        if call.name == TOOL.name and isinstance(call.arguments, dict) and "_raw" not in call.arguments:
            payload = call.arguments
            break
    if payload is None:
        payload = _parse_payload(reply.text)
    if payload is None:
        raise PhotoImportError(502, "the model did not return a list of items; try again or use a different model", "bad_response")
    out = proposals_from(payload)
    out["destination"] = dest
    out["usage"] = dict(reply.usage or {})
    return out


# ----------------------------------------------------------------------------- reviewed items → devices

def plan_units(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Devices one reviewed item becomes: one per serial / asset tag, then one device for the identical rest.

    Each entry is ``{"serial", "asset_tag", "count"}``; ``count`` is 1 for an identified unit and the remaining
    quantity for the grouped device. Pinned for Python and JS by ``tests/fixtures/photo_import_contract.json``.
    """
    serials, tags = _ids(item.get("serials")), _ids(item.get("asset_tags"))
    identified = max(len(serials), len(tags))
    quantity = max(_quantity(item.get("quantity")), identified)
    units = [{"serial": serials[i] if i < len(serials) else "", "asset_tag": tags[i] if i < len(tags) else "", "count": 1}
             for i in range(identified)]
    if quantity > identified:
        units.append({"serial": "", "asset_tag": "", "count": quantity - identified})
    return units


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")[:40] or "device"


def build_ops(doc: Dict[str, Any], items: Any, room: str = "", dev_status: str = "") -> Dict[str, Any]:
    """Reviewed items → ``{"ops", "summary", "devices", "units"}`` (``put`` ops on ``devices``, ports empty)."""
    if not isinstance(items, list) or not items:
        raise PhotoImportError(400, "nothing to add: keep at least one item", "no_items")
    if dev_status and dev_status not in vocab.STATUSES:
        raise PhotoImportError(400, "status must be one of " + ", ".join(vocab.STATUSES), "bad_enum")
    taken = {str(d.get("id")) for d in doc.get("devices") or [] if isinstance(d, dict)}
    rows: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
    total_devices = 0
    for raw in items:
        item = normalize_item(raw)
        if item is None:
            raise PhotoImportError(400, "every item needs a name", "missing_name")
        units = plan_units(item)
        total_devices += len(units)
        rows.append((item, units))
    if total_devices > MAX_DEVICES:
        raise PhotoImportError(400, "at most %d devices at a time (this would add %d)" % (MAX_DEVICES, total_devices), "too_many")
    ops: List[Dict[str, Any]] = []
    summary: List[str] = []
    units_total = 0
    for item, units in rows:
        for n, unit in enumerate(units, 1):
            identified = bool(unit["serial"] or unit["asset_tag"])
            name = "%s %d" % (item["name"], n) if identified and len(units) > 1 else item["name"]
            base = _slug(name)
            did, i = base, 2
            while did in taken:
                did, i = "%s-%d" % (base, i), i + 1
            taken.add(did)
            dev: Dict[str, Any] = {"id": did, "name": name, "kind": item["kind"], "ports": []}
            for k in ("manufacturer", "model"):
                if item[k]:
                    dev[k] = item[k]
            if room:
                dev["room"] = room
            if dev_status:
                dev["status"] = dev_status
            if unit["count"] > 1:
                dev["count"] = unit["count"]
            inv: Dict[str, Any] = {}
            for k in ("serial", "asset_tag"):
                if unit[k]:
                    inv[k] = unit[k]
            for k in ("vendor", "currency", "purchase_date", "po", "notes", "condition"):
                if item[k]:
                    inv[k] = item[k]
            if item["unit_cost"] is not None:
                inv["cost"] = item["unit_cost"]
            if inv:
                dev["inventory"] = inv
            ops.append({"op": "put", "coll": "devices", "id": did, "value": dev})
            units_total += unit["count"]
            ident = ", ".join(x for x in (("serial " + unit["serial"]) if unit["serial"] else "",
                                          ("asset " + unit["asset_tag"]) if unit["asset_tag"] else "") if x)
            summary.append("Add **%s**%s%s" % (name, " \u00d7%d" % unit["count"] if unit["count"] > 1 else "", " (%s)" % ident if ident else ""))
    return {"ops": ops, "summary": summary, "devices": len(ops), "units": units_total}


__all__ = ["LIMITS", "MAX_IMAGES", "PhotoImportError", "SYSTEM_PROMPT", "TOOL", "build_ops", "check_consent", "decode_images", "destination",
           "extract", "is_local_host", "normalize_item", "plan_units", "proposals_from", "sniff", "status"]
