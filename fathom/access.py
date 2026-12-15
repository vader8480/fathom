"""Members only: an opt-in, admin-managed per-project restriction (SPEC FR-ACC-01..06, §5.18).

``projects/<n>/access.json`` = ``{"members_only": true, "at", "by"}``. Without the file a project behaves as
before. On a members-only project only admins and users with an explicit per-project role
(``users.json`` ``projects[<n>]``) have access; ``users.effective_role`` returns ``"none"`` for everyone else.
The file lives with the project, so trash, restore and backups keep it and a purge removes it.

Writes that could open the project to outsiders (enabling the restriction, creating share links, bringing
revoked links back) run under the same ``project_lock``, so a link cannot slip in while the restriction is set.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from .history import utc_now
from .project import _atomic_write_json, project_lock, projects_root, safe_name

ACCESS_FILE = "access.json"

_CACHE: Dict[str, Tuple[int, bool]] = {}
_LOCK = threading.Lock()


class AccessError(Exception):
    def __init__(self, message: str, code: str = "bad_request", status: int = 409, extra: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.extra = extra or {}


def access_path(project: str) -> Optional[Path]:
    if not safe_name(project or ""):
        return None
    return projects_root() / project / ACCESS_FILE


def read_access(project: str) -> Dict[str, Any]:
    p = access_path(project)
    if p is None:
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def members_only(project: str) -> bool:
    """True when ``project`` is restricted to its members. Cached by the file's mtime (called per request).

    An unreadable or malformed ``access.json`` counts as restricted: the file only exists because an admin
    turned the restriction on, so failing closed never opens a project by accident."""
    p = access_path(project)
    if p is None:
        return False
    try:
        mtime = os.stat(p).st_mtime_ns
    except OSError:
        return False
    key = str(p)
    with _LOCK:
        hit = _CACHE.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    data = read_access(project)
    on = data.get("members_only") is not False
    with _LOCK:
        _CACHE[key] = (mtime, on)
    return on


def guard_open(project: str) -> None:
    """Raise ``AccessError(members_only)`` when the project is restricted. Call under ``project_lock``."""
    if members_only(project):
        raise AccessError("this project is members only: share links cannot be created or brought back until an admin turns that off",
                          "members_only", 409)


def set_members_only(project: str, enabled: bool, by: str = "", precheck: Optional[Callable[[Path], None]] = None) -> Dict[str, Any]:
    """Write (or remove) ``access.json`` under ``project_lock``; ``precheck(project_dir)`` runs inside the lock
    first and raises ``AccessError`` to refuse (e.g. while share links are active)."""
    p = access_path(project)
    if p is None or not p.parent.is_dir():
        raise AccessError("project not found", "not_found", 404)
    with project_lock(p.parent):
        if precheck is not None:
            precheck(p.parent)
        if enabled:
            _atomic_write_json(p, {"members_only": True, "at": utc_now(), "by": by or ""})
        else:
            try:
                p.unlink()
            except FileNotFoundError:
                pass
        with _LOCK:
            _CACHE.pop(str(p), None)
    return read_access(project)
