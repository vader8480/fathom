"""Shared consent and image helpers for features that send user files to the configured provider.

Used by inventory photo import (``fathom.photo_import``) and documentation import
(``fathom.doc_import``). Both show the destination before anything is chosen, ask
for an explicit consent that names it, and refuse when the server would now send
somewhere else (409 ``destination_changed``). Images are decoded in memory only;
the type comes from the magic bytes, never from the client's claim.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..project import data_root
from . import config as llm_config
from .base import ImagePart, LLMError
from .providers import PROVIDERS

MAX_IMAGES = 4
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BYTES = 10 * 1024 * 1024
IMAGE_MIMES = ("image/jpeg", "image/png", "image/webp", "image/gif")
IMAGE_REJECTION = re.compile(r"image|vision|multimodal|multi-modal|image_url|input_image|content type|modalit", re.I)


class SendError(Exception):
    """A refusal with an HTTP status, a stable ``code`` and optional ``details``; routes turn it into an API error."""

    def __init__(self, status: int, message: str, code: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


def host_of(url: str) -> Tuple[str, str]:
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
    """Loopback, private, link-local or ``*.local`` / ``localhost``: the data stays on this network."""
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
    """``{provider, label, model, host, local, supports_images}`` the data would go to; ``None`` without a provider.

    ``model`` is ``vision_model`` when set, else the main model.
    """
    cfg = cfg if cfg is not None else llm_config.effective()
    cls = PROVIDERS.get(str(cfg.get("provider") or ""))
    if cls is None:
        return None
    hostname, host = host_of(llm_config.resolved_base_url(cfg))
    return {"provider": cls.id, "label": cls.label, "model": str(cfg.get("vision_model") or cfg.get("model") or ""), "host": host,
            "local": is_local_host(hostname), "supports_images": bool(cls.supports_images)}


def check_consent(consent: Any, dest: Dict[str, Any], what: str = "the photos", scope: Any = None) -> None:
    """The user's consent must be explicit and name the destination the server would use now.

    With ``scope`` (what exactly is sent: files, pages, sheets) the consent must name the same scope (409 ``scope_changed``).
    """
    if not isinstance(consent, dict) or consent.get("accepted") is not True:
        raise SendError(400, "confirm that %s may be sent to %s first" % (what, dest["label"]), "consent_required")
    seen = {k: str(consent.get(k) or "") for k in ("provider", "model", "host")}
    want = {k: str(dest.get(k) or "") for k in ("provider", "model", "host")}
    if seen != want:
        raise SendError(409, "the assistant settings changed since you confirmed; check the destination and confirm again",
                        "destination_changed", {"destination": dest})
    if scope is not None and consent.get("scope") != scope:
        raise SendError(409, "what would be sent changed since you confirmed; check the list and confirm again", "scope_changed",
                         {"scope": scope})


CONSENT_TTL = 6 * 3600.0


def _consent_dir() -> Path:
    return data_root() / "tmp" / "consents"


def claim_consent(consent: Any) -> None:
    """One provider request per consent: the consent carries a one-time ``nonce``; a reused one is 409 ``consent_used``.

    Claimed by creating ``<FATHOM_DATA>/tmp/consents/<sha256>`` exclusively, so every worker process sees it; markers
    older than ``CONSENT_TTL`` are swept on the next claim.
    """
    nonce = consent.get("nonce") if isinstance(consent, dict) else None
    if not isinstance(nonce, str) or not re.match(r"^[A-Za-z0-9_-]{8,80}$", nonce):
        raise SendError(400, "the consent has no one-time id; confirm again", "consent_required")
    root = _consent_dir()
    root.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for old in root.iterdir():
        try:
            if now - old.stat().st_mtime > CONSENT_TTL:
                old.unlink()
        except OSError:
            pass
    try:
        fd = os.open(str(root / hashlib.sha256(nonce.encode("ascii")).hexdigest()), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise SendError(409, "this consent was already used for one request; confirm again to send again", "consent_used") from None
    os.close(fd)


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


def b64_bytes(raw: Any, limit: int, label: str) -> bytes:
    """Bytes of a base64 string or ``data:`` URL; 400 ``bad_image`` / 413 ``too_large``."""
    if not isinstance(raw, str) or not raw:
        raise SendError(400, "%s has no data" % label, "bad_image")
    if raw.startswith("data:"):
        raw = raw.partition(",")[2]
    mb = limit // (1024 * 1024)
    if len(raw) > (limit * 4) // 3 + 8:
        raise SendError(413, "%s is larger than %d MB" % (label, mb), "too_large")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise SendError(400, "%s is not valid base64" % label, "bad_image") from None
    if len(data) > limit:
        raise SendError(413, "%s is larger than %d MB" % (label, mb), "too_large")
    return data


def decode_images(items: Any, *, max_images: int = MAX_IMAGES, max_image_bytes: int = MAX_IMAGE_BYTES,
                  max_total_bytes: int = MAX_TOTAL_BYTES, noun: str = "photo") -> List[ImagePart]:
    """``[{name?, data: base64 or data: URL}]`` → ``ImagePart`` list (type from the bytes, not the client's claim)."""
    plural = noun + "s"
    if not isinstance(items, list) or not items:
        raise SendError(400, "add at least one %s" % noun, "no_images")
    if len(items) > max_images:
        raise SendError(400, "at most %d %s at a time" % (max_images, plural), "too_many_images")
    out: List[ImagePart] = []
    total = 0
    for i, item in enumerate(items):
        label = "%s %d" % (noun, i + 1)
        data = b64_bytes(item.get("data") if isinstance(item, dict) else None, max_image_bytes, label)
        mime = sniff(data)
        if not mime:
            raise SendError(415, "%s is not a JPEG, PNG, WebP or GIF image" % label, "unsupported_format")
        total += len(data)
        if total > max_total_bytes:
            raise SendError(413, "%s together are larger than %d MB" % (plural, max_total_bytes // (1024 * 1024)), "too_large")
        out.append(ImagePart(mime=mime, data=data))
    return out


def json_payload(text: str) -> Optional[Dict[str, Any]]:
    """The JSON object in a text reply (a bare object or one inside a ``` fence); for models that answer instead of calling the tool."""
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


def upstream_error(exc: LLMError, dest: Dict[str, Any], what: str = "the photos") -> SendError:
    """A provider failure as a ``SendError``: 422 ``images_unsupported`` when the model refused images, 504, else 502."""
    msg = str(exc)
    if exc.status in (400, 404, 415, 422) and IMAGE_REJECTION.search(msg):
        return SendError(422, "%s (model %s) did not accept images. Choose a vision-capable model under Settings \u203a Assistant."
                         % (dest["label"], dest["model"] or "?"), "images_unsupported", {"detail": msg[:300]})
    if exc.code == "timeout":
        return SendError(504, "the model took too long to read %s; try fewer or smaller files" % what, "timeout")
    return SendError(502, msg[:500] or "the model could not be reached", "upstream", {"status": exc.status})


__all__ = ["json_payload", "IMAGE_REJECTION", "claim_consent", "upstream_error", "IMAGE_MIMES", "MAX_IMAGES", "MAX_IMAGE_BYTES", "MAX_TOTAL_BYTES", "SendError", "b64_bytes", "check_consent", "decode_images",
           "destination", "host_of", "is_local_host", "sniff"]
