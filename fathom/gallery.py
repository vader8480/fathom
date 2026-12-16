"""Project gallery folders and the per-project access summary (§3.29a, §5.17).

``<data>/gallery.json`` = ``{"folders": [{id, name, created, by}]}`` defines the folders;
``<data>/projects/<name>/folder.json`` = ``{folder, at, by}`` files a project in one. Membership
lives with the project, so it travels to the trash and back and disappears with a purge; an id
that no longer names a folder reads as "No folder". Folders only organise the gallery: they hold
no data and grant no access, and deleting one returns its projects to "No folder".
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

from .history import utc_now
from .project import _FileLock, data_root, project_lock, projects_root, safe_name

FOLDER_ID_RE = re.compile(r"^f-[0-9a-f]{8}$")
NAME_MAX = 60
MAX_FOLDERS = 200
MEMBER_FILE = "folder.json"
REVOKED_FILE = "shares-revoked.json"

_LOCK = threading.RLock()


class GalleryError(ValueError):
    """Bad folder operation. ``code``: bad_request | exists | not_found | too_many."""

    def __init__(self, message: str, code: str = "bad_request") -> None:
        super().__init__(message)
        self.code = code


def gallery_path() -> Path:
    return data_root() / "gallery.json"


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    with _LOCK:
        fl = _FileLock(data_root() / ".gallery.lock")
        fl.acquire()
        try:
            yield
        finally:
            fl.release()


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _folders() -> List[Dict[str, Any]]:
    out = []
    for f in _read_json(gallery_path()).get("folders") or []:
        if isinstance(f, dict) and FOLDER_ID_RE.match(str(f.get("id") or "")) and str(f.get("name") or "").strip():
            out.append({"id": f["id"], "name": str(f["name"]), "created": str(f.get("created") or ""), "by": str(f.get("by") or "")})
    return out


def _save_folders(folders: List[Dict[str, Any]]) -> None:
    _write_json(gallery_path(), {"folders": folders})


def clean_name(name: Any) -> str:
    text = " ".join(str(name or "").split())
    if not text:
        raise GalleryError("folder name is required")
    if len(text) > NAME_MAX:
        raise GalleryError(f"folder name must be at most {NAME_MAX} characters")
    return text


def _clash(folders: List[Dict[str, Any]], name: str, skip: str = "") -> None:
    low = name.casefold()
    for f in folders:
        if f["id"] != skip and f["name"].casefold() == low:
            raise GalleryError(f"a folder named '{f['name']}' already exists", "exists")


def get_folder(fid: str) -> Optional[Dict[str, Any]]:
    return next((f for f in _folders() if f["id"] == fid), None)


def folder_of(project: str) -> str:
    """The folder id a live project is filed in ('' for No folder or an unknown id)."""
    if not safe_name(project):
        return ""
    fid = str(_read_json(projects_root() / project / MEMBER_FILE).get("folder") or "")
    return fid if fid and get_folder(fid) is not None else ""


def folder_map(projects: Iterable[str]) -> Dict[str, str]:
    known = {f["id"] for f in _folders()}
    out = {}
    for n in projects:
        fid = str(_read_json(projects_root() / n / MEMBER_FILE).get("folder") or "") if safe_name(n) else ""
        out[n] = fid if fid in known else ""
    return out


def list_folders(projects: Iterable[str]) -> List[Dict[str, Any]]:
    """Folders sorted by name, each with ``count`` = live projects filed in it."""
    fmap = folder_map(projects)
    rows = [dict(f, count=sum(1 for v in fmap.values() if v == f["id"])) for f in _folders()]
    rows.sort(key=lambda f: (f["name"].casefold(), f["id"]))
    return rows


def create_folder(name: Any, by: str = "", fid: Optional[str] = None) -> Dict[str, Any]:
    """New folder; ``fid`` recreates a deleted one under its old id (gallery Undo)."""
    text = clean_name(name)
    if fid is not None and (not isinstance(fid, str) or not FOLDER_ID_RE.match(fid)):
        raise GalleryError("folder id must look like f-0123abcd", "bad_request")
    with _locked():
        folders = _folders()
        _clash(folders, text)
        if len(folders) >= MAX_FOLDERS:
            raise GalleryError(f"at most {MAX_FOLDERS} folders", "too_many")
        ids = {f["id"] for f in folders}
        if fid is not None and fid in ids:
            raise GalleryError("a folder with that id already exists", "exists")
        while fid is None or fid in ids:
            fid = "f-" + secrets.token_hex(4)
        folder = {"id": fid, "name": text, "created": utc_now(), "by": by or ""}
        folders.append(folder)
        _save_folders(folders)
    return folder


def rename_folder(fid: str, name: Any) -> Dict[str, Any]:
    text = clean_name(name)
    with _locked():
        folders = _folders()
        folder = next((f for f in folders if f["id"] == fid), None)
        if folder is None:
            raise GalleryError("folder not found", "not_found")
        _clash(folders, text, skip=fid)
        folder["name"] = text
        _save_folders(folders)
    return folder


def members(fid: str, projects: Iterable[str]) -> List[str]:
    return sorted(n for n, v in folder_map(projects).items() if v == fid)


def delete_folder(fid: str, projects: Iterable[str]) -> List[str]:
    """Remove a folder; its live projects go back to No folder (returned). Projects are never deleted."""
    with _locked():
        folders = _folders()
        if not any(f["id"] == fid for f in folders):
            raise GalleryError("folder not found", "not_found")
        moved = members(fid, projects)
        for n in moved:
            set_folder(n, "")
        _save_folders([f for f in folders if f["id"] != fid])
    return moved


def set_folder(project: str, fid: str, by: str = "") -> str:
    """File a live project in ``fid`` ('' = No folder). Returns the folder id now in effect."""
    if not safe_name(project):
        raise GalleryError("bad project name")
    pdir = projects_root() / project
    if not pdir.is_dir():
        raise GalleryError(f"project '{project}' not found", "not_found")
    if fid and get_folder(fid) is None:
        raise GalleryError("folder not found", "not_found")
    path = pdir / MEMBER_FILE
    with project_lock(pdir):
        if fid:
            _write_json(path, {"folder": fid, "at": utc_now(), "by": by or ""})
        else:
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
    return fid


# ------------------------------------------------------------ Make signed-in only: revoked share links kept for Undo


def read_revoked(pdir: Path) -> Dict[str, Any]:
    data = _read_json(pdir / REVOKED_FILE)
    shares = data.get("shares")
    return {"at": str(data.get("at") or ""), "by": str(data.get("by") or ""),
            "shares": shares if isinstance(shares, dict) else {}}


def write_revoked(pdir: Path, shares: Dict[str, Dict[str, Any]], by: str = "") -> None:
    _write_json(pdir / REVOKED_FILE, {"at": utc_now(), "by": by or "", "shares": shares})


def clear_revoked(pdir: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        (pdir / REVOKED_FILE).unlink()


# ------------------------------------------------------------ access summary


def make_private_support(auth_enabled: bool, public_view: bool) -> Dict[str, Any]:
    """Whether "Make signed-in only" can mean anything on this server, and why not."""
    if not auth_enabled:
        return {"supported": False, "code": "auth_off",
                "reason": "Sign-in is off on this server, so anyone who can reach it has full access to every project. "
                          "Add a user (Settings \u203a Users or `fathom user add`) to turn sign-in on."}
    if public_view:
        return {"supported": False, "code": "public_view",
                "reason": "This server's public viewer (FATHOM_PUBLIC_VIEW=1) shows every project read-only at /p/<project> "
                          "to anyone, so no project can be limited to signed-in accounts. Only the server operator can change that."}
    return {"supported": True, "code": "", "reason": ""}


def access_summary(project: str, *, users: List[Dict[str, Any]], env_admins: List[str], auth_enabled: bool, public_view: bool,
                   shares: Dict[str, Dict[str, Any]], revoked: Dict[str, Any], now: str, show_names: bool,
                   effective_role: Any) -> Dict[str, Any]:
    """Who can open ``project`` right now, from the existing role model (no new access rules)."""
    groups: Dict[str, List[str]] = {"admin": [], "editor": [], "viewer": [], "none": []}
    disabled = 0
    for u in users:
        if u.get("disabled"):
            disabled += 1
            continue
        groups[effective_role(u, project)].append(str(u.get("username") or ""))
    groups["admin"].extend(env_admins)
    overrides = sum(1 for u in users if not u.get("disabled") and u.get("role") != "admin" and project in (u.get("projects") or {}))

    def group(role: str) -> Dict[str, Any]:
        names = sorted(groups[role], key=str.casefold)
        out: Dict[str, Any] = {"count": len(names)}
        if show_names:
            out["names"] = names
        return out

    links = []
    for token, s in sorted(shares.items()):
        exp = str(s.get("expires") or "")
        links.append({"token": token, "label": str(s.get("label") or ""), "scope": str(s.get("scope") or "all"), "expires": exp,
                      "created": str(s.get("created") or ""), "by": str(s.get("by") or ""), "active": not (exp and exp < now)})
    active = [x for x in links if x["active"]]
    support = make_private_support(auth_enabled, public_view)
    private = auth_enabled and not public_view and not active
    return {
        "project": project, "auth_enabled": auth_enabled, "public_view": public_view, "private": private,
        "admin": group("admin"), "editor": group("editor"), "viewer": group("viewer"), "no_access": len(groups["none"]),
        "disabled": disabled, "overrides": overrides,
        "share_links": links, "active_links": len(active),
        "make_private": support,
        "revoked": {"count": len(revoked.get("shares") or {}), "at": revoked.get("at") or "", "by": revoked.get("by") or ""},
    }
