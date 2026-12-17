"""People (SPEC FR-AIM-07, §4.16): borrowers and assignees of inventory, with or without a login.

``<data>/inventory/people.json`` = ``{"people": [{id, name, email, phone, department, username, notes,
archived, created, updated, by}]}``. Ids are ``pe-`` + 8 hex digits and never change; a person is archived,
never deleted, so check-out history keeps naming them. ``username`` links the record to a login (at most one
person per login); ``department`` is a department id from the catalog (``dp-…``).
"""

from __future__ import annotations

import copy
import re
import secrets
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import inventory_catalog
from .inventory_store import InventoryError, diff, lock, log_event, now, read_cached, shelf_dir, text_value
from .project import _atomic_write_json

PERSON_RE = re.compile(r"^pe-[a-z0-9]{8}$")
EMAIL_RE = inventory_catalog.EMAIL_RE
USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$")
MAX_PEOPLE = 20000


def people_path() -> Path:
    return shelf_dir() / "people.json"


def _load() -> List[Dict[str, Any]]:
    data = read_cached(people_path())
    rows = data.get("people") if isinstance(data, dict) else None
    return [p for p in rows or [] if isinstance(p, dict) and PERSON_RE.match(str(p.get("id") or ""))]


def list_people(include_archived: bool = False) -> List[Dict[str, Any]]:
    rows = [copy.deepcopy(p) for p in _load() if include_archived or not p.get("archived")]
    return sorted(rows, key=lambda p: (str(p.get("name") or "").lower(), p["id"]))


def get_person(person_id: str) -> Optional[Dict[str, Any]]:
    return next((copy.deepcopy(p) for p in _load() if p["id"] == person_id), None)


def person_for_username(username: str) -> Optional[Dict[str, Any]]:
    return next((copy.deepcopy(p) for p in _load() if username and p.get("username") == username and not p.get("archived")), None)


def _clean(raw: Any, cur: Optional[Dict[str, Any]], others: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise InventoryError(400, "expected an object")
    out = copy.deepcopy(cur) if cur else {}
    if cur is None or "name" in raw:
        out["name"] = text_value(raw, "name", 120, required=True)
    if "email" in raw:
        email = text_value(raw, "email", 254)
        if email and not EMAIL_RE.match(email):
            raise InventoryError(400, f"'{email}' is not an email address", "bad_value", {"field": "email"})
        out["email"] = email
    if "phone" in raw:
        out["phone"] = text_value(raw, "phone", 40)
    if "notes" in raw:
        out["notes"] = text_value(raw, "notes", 2000)
    if "department" in raw:
        dep = text_value(raw, "department", 64)
        if dep and dep not in {d["id"] for d in inventory_catalog.records("departments")}:
            raise InventoryError(400, f"no department '{dep}'", "bad_value", {"field": "department"})
        out["department"] = dep
    if "username" in raw:
        user = text_value(raw, "username", 64)
        if user and not USERNAME_RE.match(user):
            raise InventoryError(400, "username must be letters, digits, . _ @ -", "bad_value", {"field": "username"})
        clash = next((o for o in others if user and o.get("username") == user and o["id"] != out.get("id") and not o.get("archived")), None)
        if clash:
            raise InventoryError(409, f"login '{user}' already belongs to {clash.get('name')}", "exists", {"field": "username", "id": clash["id"]})
        out["username"] = user
    if "archived" in raw:
        out["archived"] = bool(raw.get("archived"))
    return {k: v for k, v in out.items() if v not in ("", None, False)}


def _save(rows: List[Dict[str, Any]]) -> None:
    _atomic_write_json(people_path(), {"people": rows})


def create_person(raw: Any, author: str = "") -> Dict[str, Any]:
    with lock():
        rows = [copy.deepcopy(p) for p in _load()]
        if len(rows) >= MAX_PEOPLE:
            raise InventoryError(409, f"at most {MAX_PEOPLE} people", "too_many")
        person = _clean(raw, None, rows)
        taken = {p["id"] for p in rows}
        pid = "pe-" + secrets.token_hex(4)
        while pid in taken:
            pid = "pe-" + secrets.token_hex(4)
        stamp = now()
        person = dict({"id": pid}, **person, created=stamp, updated=stamp)
        if author:
            person["by"] = author
        rows.append(person)
        _save(rows)
        log_event(pid, "created", author, entity="person")
        return copy.deepcopy(person)


def update_person(person_id: str, raw: Any, author: str = "") -> Dict[str, Any]:
    with lock():
        rows = [copy.deepcopy(p) for p in _load()]
        idx = next((i for i, p in enumerate(rows) if p["id"] == person_id), -1)
        if idx < 0:
            raise InventoryError(404, "no such person", "not_found")
        cur = rows[idx]
        new = _clean(raw, cur, rows)
        new.update(id=cur["id"], created=cur.get("created", ""))
        changes = diff(cur, new)
        if not changes:
            return cur
        new["updated"] = now()
        if author:
            new["by"] = author
        rows[idx] = new
        _save(rows)
        log_event(person_id, "updated", author, entity="person", changes=changes)
        return copy.deepcopy(new)
