"""Documents and photos on inventory records (SPEC FR-AIM-15, §4.17): assets, people and library models.

``<data>/inventory/files/<att-id>/<safe-name>`` holds the bytes; ``<data>/inventory/files.json`` =
``{"files": [{id, entity, owner, name, file, mime, size, sha256, kind, at, by}]}`` is the index.
``entity`` is ``item`` (owner ``it-…``), ``person`` (``pe-…``), ``model`` (a library template id), ``contract``
(``ct-…``) or ``license`` (``li-…``).
An asset's header photo is its ``photo`` field (set with :func:`set_photo`; the first photo uploaded to an
asset without one becomes it). Every add and delete is logged in ``events.jsonl`` against the owner.
"""

from __future__ import annotations

import copy
import hashlib
import mimetypes
import os
import re
import secrets
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import contracts, people, shelf
from .inventory_store import InventoryError, lock, log_event, now, read_cached, shelf_dir
from .library import get_template
from .project import _atomic_write_json, safe_filename

ATT_RE = re.compile(r"^att-[0-9a-f]{12}$")
ENTITIES = ("item", "person", "model", "contract", "license")
KINDS = ("photo", "manual", "invoice", "receipt", "warranty", "damage", "document", "other")
EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".pdf", ".txt", ".csv", ".md", ".xlsx", ".xls", ".docx", ".doc",
              ".pptx", ".zip"}
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
MAX_PER_OWNER = 50
MAX_FILES = 100000


def index_path() -> Path:
    return shelf_dir() / "files.json"


def files_root() -> Path:
    return shelf_dir() / "files"


def _load() -> List[Dict[str, Any]]:
    data = read_cached(index_path())
    rows = data.get("files") if isinstance(data, dict) else None
    return [f for f in rows or [] if isinstance(f, dict) and ATT_RE.match(str(f.get("id") or ""))]


def _save(rows: List[Dict[str, Any]]) -> None:
    _atomic_write_json(index_path(), {"files": rows})


def check_owner(entity: str, owner: str) -> None:
    if entity == "item":
        if shelf.get_item(owner) is None:
            raise InventoryError(404, "no such shelf item", "not_found")
    elif entity == "person":
        if people.get_person(owner) is None:
            raise InventoryError(404, "no such person", "not_found")
    elif entity == "model":
        if get_template(owner) is None:
            raise InventoryError(404, "no such model", "not_found")
    elif entity in ("contract", "license"):
        contracts.get(entity + "s", owner)
    else:
        raise InventoryError(400, "unknown record type", "bad_enum")


def list_for(entity: str, owner: str) -> List[Dict[str, Any]]:
    """Files on one record, newest first."""
    rows = [copy.deepcopy(f) for f in _load() if f.get("entity") == entity and f.get("owner") == owner]
    return sorted(rows, key=lambda f: (str(f.get("at") or ""), f["id"]), reverse=True)


def get(att_id: str) -> Optional[Dict[str, Any]]:
    return next((copy.deepcopy(f) for f in _load() if f["id"] == att_id), None)


def path_of(att: Dict[str, Any]) -> Path:
    """The stored file of ``att``; InventoryError 404 when it is missing or outside the files folder."""
    root = files_root().resolve()
    target = (shelf_dir() / str(att.get("file") or "")).resolve()
    if not str(att.get("file") or "").startswith("files/") or root not in target.parents or not target.is_file():
        raise InventoryError(404, "file not found", "not_found")
    return target


def kind_for(mime: str, requested: str) -> str:
    k = str(requested or "").strip() or ("photo" if mime.startswith("image/") else "document")
    if k not in KINDS:
        raise InventoryError(400, "kind must be one of " + ", ".join(KINDS), "bad_enum", {"field": "kind"})
    return k


def add(entity: str, owner: str, filename: str, data: bytes, *, mime: str = "", kind: str = "", author: str = "") -> Dict[str, Any]:
    """Store one upload on a record and return its index entry. Refuses file types outside ``EXTENSIONS``,
    empty files and more than ``MAX_PER_OWNER`` files on one record."""
    name = safe_filename(filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in EXTENSIONS:
        raise InventoryError(400, f"'{ext or name}' files are not accepted here; use " + ", ".join(sorted(EXTENSIONS)), "bad_type", {"field": "file"})
    if not data:
        raise InventoryError(400, "the file is empty", "bad_value", {"field": "file"})
    mime = mimetypes.guess_type(name)[0] or mime or "application/octet-stream"
    if ext == ".heic":
        mime = "image/heic"
    kind = kind_for(mime, kind)
    with lock():
        check_owner(entity, owner)
        rows = [copy.deepcopy(f) for f in _load()]
        if sum(1 for f in rows if f.get("entity") == entity and f.get("owner") == owner) >= MAX_PER_OWNER:
            raise InventoryError(409, f"at most {MAX_PER_OWNER} files on one record", "too_many")
        if len(rows) >= MAX_FILES:
            raise InventoryError(409, f"at most {MAX_FILES} inventory files", "too_many")
        taken = {f["id"] for f in rows}
        att_id = "att-" + secrets.token_hex(6)
        while att_id in taken:
            att_id = "att-" + secrets.token_hex(6)
        target = files_root() / att_id / name
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{name}.tmp")
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
        ent: Dict[str, Any] = {"id": att_id, "entity": entity, "owner": owner, "name": str(filename)[:255] or name, "file": f"files/{att_id}/{name}",
                               "mime": mime, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "kind": kind, "at": now()}
        if author:
            ent["by"] = author
        rows.append(ent)
        _save(rows)
        extra = {} if entity == "item" else {"entity": entity}
        log_event(owner, "file_added", author, name=ent["name"], kind=kind, att=att_id, **extra)
        if entity == "item" and kind == "photo" and mime in IMAGE_TYPES and not (shelf.get_item(owner) or {}).get("photo"):
            shelf.set_photo(owner, att_id, author)
        return copy.deepcopy(ent)


def delete(att_id: str, author: str = "") -> Dict[str, Any]:
    """Remove one file and its index entry; an asset whose photo it was loses the photo."""
    with lock():
        rows = [copy.deepcopy(f) for f in _load()]
        ent = next((f for f in rows if f["id"] == att_id), None)
        if ent is None:
            raise InventoryError(404, "file not found", "not_found")
        rows = [f for f in rows if f["id"] != att_id]
        _save(rows)
        folder = files_root() / att_id
        if folder.is_dir() and files_root().resolve() in folder.resolve().parents:
            shutil.rmtree(folder, ignore_errors=True)
        extra = {} if ent["entity"] == "item" else {"entity": ent["entity"]}
        log_event(ent["owner"], "file_removed", author, name=ent.get("name"), kind=ent.get("kind"), att=att_id, **extra)
        if ent["entity"] == "item" and (shelf.get_item(ent["owner"]) or {}).get("photo") == att_id:
            shelf.set_photo(ent["owner"], None, author)
        return ent


def drop_owner(entity: str, owner: str) -> int:
    """Delete every file of a record that is gone for good (a purged asset); returns how many."""
    with lock():
        rows = [copy.deepcopy(f) for f in _load()]
        gone = [f for f in rows if f.get("entity") == entity and f.get("owner") == owner]
        if not gone:
            return 0
        _save([f for f in rows if f not in gone])
        for f in gone:
            folder = files_root() / f["id"]
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
        return len(gone)


def set_photo(item_id: str, att_id: Optional[str], author: str = "") -> Dict[str, Any]:
    """Make one of the asset's image files its header photo (``None`` clears it)."""
    if att_id is not None:
        ent = get(att_id)
        if ent is None or ent.get("entity") != "item" or ent.get("owner") != item_id:
            raise InventoryError(400, "that file is not on this asset", "bad_ref", {"field": "photo"})
        if ent.get("mime") not in IMAGE_TYPES:
            raise InventoryError(400, "the photo must be a PNG, JPEG, GIF or WebP image", "bad_type", {"field": "photo"})
    return shelf.set_photo(item_id, att_id, author)
