"""Shared plumbing of the organisation inventory (SPEC §4.14, §4.15): the folder, its writer lock, the
append-only event log and the error type every inventory module raises.

Layout::

    <data>/inventory/.lock          writer lock (take it before any project lock)
    <data>/inventory/events.jsonl   one JSON event per line, append-only
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .project import data_root, load_dict, project_lock


class InventoryError(Exception):
    """A refused inventory request: HTTP ``status``, ``code`` and optional ``details`` for the error body."""

    def __init__(self, status: int, message: str, code: str = "bad_request", details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.details = details


def text_value(raw: Dict[str, Any], key: str, cap: int, required: bool = False, field: str = "") -> str:
    """``raw[key]`` as a stripped string of at most ``cap`` characters; InventoryError 400 otherwise."""
    v = raw.get(key)
    if v is None:
        v = ""
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        raise InventoryError(400, f"{key} must be a string", "bad_type", {"field": field or key})
    s = str(v).strip()
    if len(s) > cap:
        raise InventoryError(400, f"{key} is longer than {cap} characters", "bad_value", {"field": field or key})
    if required and not s:
        raise InventoryError(400, f"{key} is required", "bad_value", {"field": field or key})
    return s


def shelf_dir() -> Path:
    return data_root() / "inventory"


def events_path() -> Path:
    return shelf_dir() / "events.jsonl"


def lock() -> Any:
    """Exclusive inventory writer lock (threads and processes). Take it before any project lock."""
    return project_lock(shelf_dir())


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log_event(item_id: str, action: str, author: str = "", **extra: Any) -> Dict[str, Any]:
    """Append one event to ``events.jsonl`` (caller holds ``lock()``; empty extras are left out). Events about
    anything other than a shelf item carry ``entity``."""
    ev: Dict[str, Any] = {"at": now(), "item": item_id, "action": action}
    if author:
        ev["by"] = author
    ev.update({k: v for k, v in extra.items() if v not in (None, "", {}, [])})
    path = events_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(ev, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    return ev


_DIFF_SKIP = ("updated", "by", "created", "assignment")


def _short(v: Any) -> Any:
    if isinstance(v, str) and len(v) > 200:
        return v[:199] + "\u2026"
    return v


def diff(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, List[Any]]:
    """``{field: [old, new]}`` for every changed field (``None`` = absent); specs and fields by key."""
    out: Dict[str, List[Any]] = {}
    for k in sorted(set(old) | set(new)):
        if k in _DIFF_SKIP:
            continue
        a, b = old.get(k), new.get(k)
        if k in ("specs", "fields") and (isinstance(a, dict) or isinstance(b, dict)):
            a, b = a or {}, b or {}
            for sk in sorted(set(a) | set(b)):
                if a.get(sk) != b.get(sk):
                    out[f"{k}.{sk}"] = [_short(a.get(sk)), _short(b.get(sk))]
            continue
        if a != b:
            out[k] = [_short(a), _short(b)]
    return out


_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Tuple[Tuple[int, int, int], Any]] = {}


def read_cached(path: Path) -> Any:
    """The parsed JSON of ``path`` (``None`` when missing or unreadable), parsed again only when its inode, mtime
    or size changed (atomic writes replace the inode). Callers must not mutate the result."""
    try:
        st = path.stat()
    except OSError:
        return None
    stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
    key = str(path)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    try:
        data = load_dict(path)
    except Exception:
        return None
    with _CACHE_LOCK:
        _CACHE[key] = (stamp, data)
    return data
