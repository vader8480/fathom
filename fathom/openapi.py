"""OpenAPI 3.1 description built from the server's route table (§5.14), and a
plain HTML reference page for ``/api/docs`` (no third-party JS)."""

from __future__ import annotations

import html
from typing import Any, Dict, Iterable, List, Tuple

_ERRORS = {
    "400": "Bad request", "401": "Authentication required", "403": "Forbidden (role or CSRF)", "404": "Not found",
    "405": "Method not allowed", "409": "Conflict (revision conflict, exists, v2_required, in_use)", "413": "Body too large",
    "415": "Unsupported format", "422": "Invalid (details.problems) or pdf_unsupported", "428": "Precondition required (If-Match / base_revision)",
    "429": "Throttled", "500": "Internal error (body has an error id only)",
}
_NOT_AVAILABLE = "Not available (code not_available): the engine module behind this route is not installed"

# Per-operation detail, keyed by handler name (routes carry only a body / response schema name).
_STR, _INT, _BOOL = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
_SHARE_Q = ("share", _STR, "share token of this project, carried on links / encoded in the QR")
_QR_Q = [("ecl", {"type": "string", "enum": ["L", "M", "Q", "H"], "default": "M"}, "error correction level"),
         ("scale", {"type": "integer", "minimum": 1, "maximum": 40, "default": 4}, "pixels per module")]
_ANNOTATIONS = ["name", "model", "ip", "serial", "asset_tag", "code", "power", "weight", "status"]
_QUERY: Dict[str, List[Tuple[str, Dict[str, Any], str]]] = {
    "r_view_rack": [_SHARE_Q],
    "r_rack_svg": [("face", {"type": "string", "enum": ["front", "rear", "both"], "default": "front"}, "both = front and rear side by side"),
                   ("images", {"type": "string", "enum": ["1"]}, "1 embeds device images (data: URIs)"),
                   ("annotate", {"type": "string", "enum": _ANNOTATIONS}, "adds a label column with this field per device")],
    "r_qr_rack": [_SHARE_Q] + _QR_Q,
    "r_library": [("q", _STR, "search text"), ("discipline", _STR, ""), ("kind", _STR, ""), ("project", _STR, "include this project's templates"),
                  ("source", {"type": "string", "enum": ["catalog", "all"]}, "catalog = only the Rackula catalog; all = every tier (default excludes the catalog)"),
                  ("ids", _STR, "comma-separated template ids: exactly those, in order, from any tier"),
                  ("rack", {"type": "string", "enum": ["1", "0"]}, "1 keeps rack-mountable templates (ru >= 1)")],
    "r_library_netbox": [("project", _STR, "resolve project templates of this project")],
}
_OK_TYPES = {"r_view_rack": "text/html", "r_rack_svg": "image/svg+xml", "r_qr_rack": "image/svg+xml", "r_library_netbox": "application/yaml"}
_OK_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "r_rack_totals": {"$ref": "#/components/schemas/RackTotals"},
    "r_rack_import": {"oneOf": [{"$ref": "#/components/schemas/RackImportPreview"}, {"$ref": "#/components/schemas/RackImportApplied"}]},
    "r_rack_templates": {"type": "object", "properties": {"templates": {"type": "array", "items": {"$ref": "#/components/schemas/RackTemplate"}}}},
}
_CREATED = {"r_rack_from_template": "RackCreated", "r_library_import_netbox": "Template"}
_ENGINE_ROUTES = {"r_view_rack", "r_rack_svg", "r_rack_totals", "r_rack_import", "r_rack_templates", "r_rack_from_template",
                  "r_library_import_netbox", "r_library_netbox"}


def _group_end(p: str, i: int) -> int:
    """Index just past the ``)`` that closes the group opened at ``p[i] == "("``."""
    depth = 0
    j = i
    in_class = False
    while j < len(p):
        c = p[j]
        if c == "\\":
            j += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
        elif c == "[":
            in_class = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(p)


def _convert(p: str) -> Tuple[str, List[str]]:
    out: List[str] = []
    names: List[str] = []
    i = 0
    while i < len(p):
        c = p[i]
        if p.startswith("(?P<", i):
            end_name = p.index(">", i)
            name = p[i + 4:end_name]
            end = _group_end(p, i)
            names.append(name)
            out.append("{" + name + "}")
            i = end
            if i < len(p) and p[i] in "?*+":
                i += 1
            continue
        if p.startswith("(?:", i):
            end = _group_end(p, i)
            inner, inner_names = _convert(p[i + 3:end - 1])
            out.append(inner)
            names.extend(inner_names)
            i = end
            if i < len(p) and p[i] in "?*+":
                i += 1
            continue
        if c == "\\" and i + 1 < len(p):
            out.append(p[i + 1])
            i += 2
            continue
        if c in "^$":
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out), names


def path_of(pattern: str) -> str:
    """``/api/v2/projects/(?P<name>[^/]+)/history/(?P<rev>\\d+)`` → ``/api/v2/projects/{name}/history/{rev}``."""
    return _convert(pattern)[0]


def path_params(pattern: str) -> List[str]:
    return _convert(pattern)[1]


def _ref(name: str) -> Dict[str, Any]:
    return {"$ref": f"#/components/schemas/{name}"}


_INV_ROLE = {"type": ["string", "null"], "enum": ["none", "volunteer", "read_only", "technician", "manager", "admin", None],
             "description": "inventory role (FR-AIM-05); absent or null = the default from the global role"}
_NOTIFY = {"type": "object", "properties": {k: {"type": "boolean"} for k in ("overdue", "low_stock", "expiring", "damage")},
           "description": "email preferences (FR-AIM-111); a preference the inventory role cannot use stays off"}


def _components() -> Dict[str, Any]:
    obj = {"type": "object", "additionalProperties": True}
    doc_file = {"type": "object", "required": ["name", "data"], "properties": {
        "name": {"type": "string"}, "data": {"type": "string", "description": "base64 or data: URL; ≤ 12 MB each, 14 MB together"},
        "pages": {"type": "array", "items": {"type": "integer", "minimum": 1}, "description": "PDF pages to read (1 = first; default all)"},
        "sheets": {"type": "array", "items": {"type": "string"}, "description": "XLSX sheets to read (default all)"}}}
    problem = {"type": "object", "required": ["level", "code", "ref", "path", "message"], "properties": {
        "level": {"type": "string", "enum": ["error", "warning"]}, "code": {"type": "string"}, "ref": {"type": "string"},
        "path": {"type": "string"}, "message": {"type": "string"}}}
    schemas: Dict[str, Any] = {
        "Doc": {"$ref": "v2/schema.json"},
        "Op": {"type": "object", "required": ["op"], "properties": {
            "op": {"type": "string", "enum": ["put", "merge", "del", "root", "move"]}, "coll": {"type": "string"}, "id": {"type": "string"},
            "key": {"type": "string", "enum": ["meta", "settings", "media"]}, "value": {}, "replace": {"type": "boolean"},
            "before": {"type": ["string", "null"]}}},
        "Problem": problem,
        "Hit": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["device", "port", "cable", "interface", "room", "rack", "floorplan", "attachment", "page"]},
            "id": {"type": "string"}, "device": {"type": ["string", "null"]}, "port": {"type": ["string", "null"]}, "title": {"type": "string"},
            "subtitle": {"type": "string"}, "room": {"type": "string"}, "score": {"type": "number"}, "match": {"type": "string"}}},
        "Answer": {"type": "object", "properties": {
            "question": {"type": "string"}, "intent": obj, "summary": {"type": "string"}, "paths": {"type": "array", "items": obj},
            "branch": obj, "suspects": {"type": "array", "items": obj}, "checks": {"type": "array", "items": obj},
            "notes": {"type": "array", "items": {"type": "string"}}, "suggestion": {"type": ["object", "null"]},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]}, "unresolved": {"type": "array"},
            "llm": {"type": "object", "description": "used, provider, model, text, reason (cap|unconfigured|error), tools: [{name, args_summary}]"},
            "proposal": {"type": ["object", "null"], "description": "Phase 4 confirm-before-edit: {id, note, summary: [lines], ops, applicable, problems, expires, base_revision}; apply with POST …/assistant/apply"},
            "draft": {"type": "object", "description": "mode=draft only: {recognised: [{text, template|preset|kind, count, label}], unknown: [mentions], note}"}}},
        "ProposalApply": {"type": "object", "properties": {"id": {"type": "string", "description": "cached proposal id (pp-…)"},
                                                           "proposal": {"type": "object", "description": "the proposal as returned by the assistant (stateless clients)"},
                                                           "base_revision": {"type": "integer"}}},
        "PhotoImport": {"type": "object", "required": ["images", "consent"], "properties": {
            "images": {"type": "array", "maxItems": 4, "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "data": {"type": "string", "description": "base64 or data: URL; JPEG, PNG, WebP or GIF, ≤ 4 MB"}}}},
            "consent": {"type": "object", "description": "the destination the user confirmed (from GET …/inventory/photo-import)",
                        "properties": {"accepted": {"type": "boolean"}, "provider": {"type": "string"}, "model": {"type": "string"},
                                       "host": {"type": "string"},
                                       "plain_text": {"type": "boolean", "description": "the user chose to send again without tool calls after 422 tools_unsupported"}}},
            "hint": {"type": "string"}, "room": {"type": "string"}}},
        "ModelLookup": {"type": "object", "required": ["manufacturer", "model"], "properties": {
            "manufacturer": {"type": "string", "maxLength": 120}, "model": {"type": "string", "maxLength": 120},
            "note": {"type": "string", "maxLength": 500, "description": "optional hint sent with the names, e.g. 'the S7000 surface, not the MixRack'"},
            "force": {"type": "boolean", "description": "ask even when the library already has a matching model (409 exists_in_library otherwise)"},
            "plain_text": {"type": "boolean", "description": "ask without tool calls after 422 tools_unsupported"}}},
        "PhotoImportApply": {"type": "object", "required": ["items"], "properties": {
            "items": {"type": "array", "items": obj, "description": "reviewed items as returned (name, quantity, serials, asset_tags, …)"},
            "room": {"type": "string"}, "status": {"type": "string"}, "base_revision": {"type": "integer"}}},
        "DocImportFiles": {"type": "object", "required": ["files"], "properties": {
            "files": {"type": "array", "maxItems": 8, "items": doc_file}, "thumbs": {"type": "boolean", "description": "PDF page thumbnails (default true)"}}},
        "DocImportRead": {"type": "object", "required": ["files"], "properties": {
            "files": {"type": "array", "maxItems": 8, "items": doc_file},
            "mode": {"type": "string", "enum": ["local", "assistant"], "description": "local = on this server, no model (default)"},
            "consent": {"type": "object", "description": "assistant only: one-time consent naming the destination (from GET …/doc-import) and the exact scope",
                        "properties": {"accepted": {"type": "boolean"}, "provider": {"type": "string"}, "model": {"type": "string"},
                                       "host": {"type": "string"}, "nonce": {"type": "string", "description": "8–80 of [A-Za-z0-9_-]; one provider request per nonce"},
                                       "scope": {"type": "object", "description": "{files: [{name, bytes, pages?, sheets?}], room, hint}"}}},
            "hint": {"type": "string"}, "room": {"type": "string"}}},
        "DocImportApply": {"type": "object", "properties": {
            "devices": {"type": "array", "items": obj, "description": "selected device candidates {name, kind, manufacturer, model, template, count, room, existing}"},
            "connections": {"type": "array", "items": obj, "description": "selected connections {from: {device, port}, to: {device, port}, medium, tag, label, type}"},
            "room": {"type": "string"}, "status": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}},
            "base_revision": {"type": "integer"}}},
        "Error": {"type": "object", "required": ["error"], "properties": {
            "error": {"type": "string"}, "code": {"type": "string"}, "details": obj, "id": {"type": "string"}}},
        "Floorplan": obj, "Attachment": obj, "Import": obj,
        "User": {"type": "object", "properties": {
            "username": {"type": "string"}, "role": {"type": "string", "enum": ["none", "viewer", "editor", "admin"]}, "disabled": {"type": "boolean"},
            "created": {"type": "string"}, "projects": obj, "password": {"type": "string", "writeOnly": True},
            "inventory_role": _INV_ROLE, "email": {"type": "string", "description": "notification email; empty clears it"},
            "mfa": {"type": "boolean", "description": "false resets two-step sign-in (and signs the user out); read: on or off"},
            "oidc_sub": {"type": ["string", "null"], "description": "null unlinks the OIDC sign-in (read as oidc: linked or not)"}}},
        "Login": {"type": "object", "required": ["username", "password"], "properties": {"username": {"type": "string"}, "password": {"type": "string", "writeOnly": True}}},
        "Scene": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string", "maxLength": 80}, "note": {"type": "string"},
                                                                     "copy_from": {"type": "string", "description": "scene id (or base) whose data seeds the new scene; default = current state"},
                                                                     "activate": {"type": "boolean", "default": False}}},
        "ScenePatch": {"type": "object", "properties": {"name": {"type": "string", "maxLength": 80}, "note": {"type": "string"}}},
        "Starter": {"type": "object", "required": ["starter"], "properties": {"starter": {"type": "string", "description": "starter id from GET /api/v2/starters"},
                                                                          "name": {"type": "string", "description": "room name; defaults to the starter's room name"}}},
        "ShelfItem": {"type": "object", "properties": {
            "name": {"type": "string", "maxLength": 120}, "kind": {"type": "string"}, "manufacturer": {"type": "string"}, "model": {"type": "string"},
            "template": {"type": "string", "description": "library / catalog template id used when the item is placed"},
            "quantity": {"type": "integer", "minimum": 1, "description": "units in a pool; 1 when serial or asset_tag is set"},
            "serial": {"type": "string"}, "asset_tag": {"type": "string"}, "condition": {"type": "string"},
            "location": {"type": "string", "description": "shelf location id"},
            "rack_u": {"type": ["object", "null"], "description": "at a rack location: lowest unit (from the bottom), face, optional height",
                       "properties": {"u": {"type": "integer", "minimum": 1, "maximum": 60}, "face": {"type": "string", "enum": ["front", "rear"]},
                                      "height": {"type": "integer", "minimum": 1, "maximum": 60}}},
            "vendor": {"type": "string"}, "cost": {"type": "number", "minimum": 0},
            "currency": {"type": "string"}, "purchase_date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"}, "fields": obj,
            "notes": {"type": "string"}, "archived": {"type": "boolean"},
            "category": {"type": "string", "description": "asset category id (GET /api/v2/shelf `categories`); inferred from kind when absent"},
            "specs": {"type": "object", "description": "typed fields of the item's category; keys of other categories are dropped"},
            "hostname": {"type": "string"}, "macs": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
            "ip": {"type": "string"}, "lifecycle": {"type": "string", "enum": ["on_order", "in_stock", "in_use", "in_repair", "lost", "retired", "disposed"]},
            "owner": {"type": "string", "description": "owning department or team"}, "po": {"type": "string"},
            "warranty_until": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
            "in_service_date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"}, "eol_date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
            "assigned_person": {"type": "string", "description": "long-term owner (pe-…)"}, "department": {"type": "string", "description": "dp-…"},
            "vendor_id": {"type": "string", "description": "vn-…"}, "invoice": {"type": "string"}, "funding_source": {"type": "string"},
            "replacement_cost": {"type": "number", "minimum": 0},
            "depreciation": {"type": "object", "properties": {"method": {"type": "string", "enum": ["straight_line", "none"]},
                                                              "life_months": {"type": "integer", "minimum": 1, "maximum": 600}}},
            "auto_tag": {"type": "boolean", "default": True, "description": "create only: false keeps a single unit untagged"}}},
        "ShelfBulk": {"type": "object", "required": ["item"], "properties": {
            "item": {"$ref": "#/components/schemas/ShelfItem"}, "count": {"type": "integer", "minimum": 1, "maximum": 500},
            "serials": {"type": "array", "items": {"type": "string"}, "maxItems": 500, "description": "one unit per serial (instead of count)"}}},
        "ShelfBatch": {"type": "object", "required": ["ids"], "properties": {
            "ids": {"type": "array", "items": {"type": "string"}, "maxItems": 5000},
            "set": {"type": "object", "description": "any of location, department, assigned_person, lifecycle, condition, owner, archived"},
            "assign_tags": {"type": "boolean", "description": "give untagged single units the next tag of their prefix"}}},
        "ShelfDispose": {"type": "object", "required": ["method"], "properties": {
            "method": {"type": "string", "description": "disposal_method picklist id"}, "reason": {"type": "string", "maxLength": 500}}},
        "ShelfDisposeDecision": {"type": "object", "required": ["approve"], "properties": {
            "approve": {"type": "boolean"}, "note": {"type": "string", "maxLength": 500}, "date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"}}},
        "ShelfCheckout": {"type": "object", "description": "give person or to", "properties": {
            "person": {"type": "string", "description": "a person record id, or \"me\" for the caller's own record"},
            "to": {"type": "string", "maxLength": 120, "description": "person (or team) holding the unit, as free text"},
            "user": {"type": "string", "description": "their Fathom username, when they have one"}, "location": {"type": "string"},
            "due": {"type": "string", "description": "YYYY-MM-DD; absent = today + checkout_days, empty = no due date"},
            "note": {"type": "string", "maxLength": 500},
            "force": {"type": "boolean", "default": False, "description": "check out a unit that is placed in a live project (double-books it)"},
            "leave_behind": {"type": "array", "items": {"type": "string"}, "description": "kit: children that stay behind for this loan"}}},
        "ShelfCheckin": {"type": "object", "properties": {
            "location": {"type": "string"}, "condition": {"type": "string"}, "note": {"type": "string", "maxLength": 500},
            "damaged": {"type": "boolean", "description": "return it Damaged and In repair; needs a note"},
            "missing": {"type": "array", "items": {"type": "string"}, "description": "kit: children that did not come back"},
            "mark_missing": {"type": "boolean", "default": True, "description": "kit: missing children become Missing (else they stay out)"},
            "damaged_items": {"type": "array", "items": {"type": "object", "required": ["item", "note"], "properties": {
                "item": {"type": "string"}, "note": {"type": "string", "maxLength": 500}}}},
            "stock": {"type": "array", "description": "kit: what came back of each stock line", "items": {"type": "object", "required": ["item", "returned"],
                "properties": {"item": {"type": "string"}, "returned": {"type": "number", "minimum": 0}}}},
            "restock_location": {"type": "string", "description": "kit: issue each stock shortfall from here (else it is only noted)"}}},
        "Contract": {"type": "object", "description": "kind and name are required on create; cost needs financial", "properties": {
            "kind": {"type": "string", "enum": ["warranty", "support", "service", "lease"]}, "name": {"type": "string", "maxLength": 120},
            "provider_id": {"type": "string", "description": "a vendor id (vn-…)"}, "provider": {"type": "string", "maxLength": 120},
            "number": {"type": "string", "maxLength": 80}, "start": {"type": "string", "format": "date"}, "end": {"type": "string", "format": "date"},
            "cost": {"type": "number", "minimum": 0}, "renewal": {"type": "string", "enum": ["", "manual", "auto"]},
            "contact": {"type": "string", "maxLength": 200}, "notes": {"type": "string", "maxLength": 4000},
            "assets": {"type": "array", "maxItems": 1000, "items": {"type": "string"}}, "archived": {"type": "boolean"}}},
        "License": {"type": "object", "description": "name is required on create; key is shown only with edit", "properties": {
            "name": {"type": "string", "maxLength": 120}, "vendor_id": {"type": "string"}, "vendor": {"type": "string", "maxLength": 120},
            "product": {"type": "string", "maxLength": 120}, "seats": {"type": ["integer", "null"], "minimum": 0},
            "expires": {"type": "string", "format": "date"}, "renewal_cost": {"type": "number", "minimum": 0},
            "key": {"type": "string", "maxLength": 2000}, "notes": {"type": "string", "maxLength": 4000},
            "assets": {"type": "array", "maxItems": 1000, "items": {"type": "string"}}, "archived": {"type": "boolean"}}},
        "AuditStart": {"type": "object", "required": ["location"], "properties": {
            "location": {"type": "string", "description": "a location id; one open audit per location"},
            "include_children": {"type": "boolean", "description": "default true: the location and every location under it"}}},
        "AuditScan": {"type": "object", "required": ["code"], "properties": {
            "code": {"type": "string", "maxLength": 300, "description": "an asset tag, serial, id or /t/ URL"}}},
        "AuditComplete": {"type": "object", "properties": {
            "move": {"type": "array", "items": {"type": "string"}, "description": "unexpected assets to move to the audited location"},
            "mark_missing": {"type": "array", "items": {"type": "string"}, "description": "expected assets not found to mark lost"}}},
        "KitContents": {"type": "object", "properties": {
            "assets": {"type": "array", "maxItems": 200, "items": {"type": "string"}, "description": "child asset ids (single units, not kits)"},
            "stock": {"type": "array", "maxItems": 100, "items": {"type": "object", "required": ["item", "qty"], "properties": {
                "item": {"type": "string"}, "qty": {"type": "number", "exclusiveMinimum": 0, "maximum": 10000}}}}}},
        "MaintenanceRecord": {"type": "object", "description": "a new record needs type and description; a correction sends supersedes and the changed keys", "properties": {
            "date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$", "description": "default today"},
            "type": {"type": "string", "description": "maintenance_type picklist id"}, "description": {"type": "string", "maxLength": 2000},
            "vendor_id": {"type": "string"}, "vendor": {"type": "string", "maxLength": 120}, "cost": {"type": "number", "minimum": 0},
            "downtime_days": {"type": "integer", "minimum": 0, "maximum": 3650},
            "performed_by": {"type": "object", "properties": {"person": {"type": "string"}, "text": {"type": "string", "maxLength": 120}}},
            "supersedes": {"type": "string", "description": "the record version this one corrects or voids"},
            "void": {"type": "boolean", "description": "with supersedes: void the record (a lamp issue is reversed)"},
            "reason": {"type": "string", "maxLength": 500},
            "issue_lamp": {"type": "boolean", "default": True, "description": "lamp_change: issue the linked lamp stock item"},
            "reset_hours": {"type": "boolean", "default": True, "description": "lamp_change: set specs.lamp_hours to 0"},
            "lamp": {"type": "object", "properties": {"location": {"type": "string"}, "qty": {"type": "integer", "minimum": 1, "maximum": 100}}},
            "back_in_service": {"type": "boolean", "description": "an asset in repair goes back to In stock; a damaged one to condition (default good)"},
            "condition": {"type": "string"}}},
        "ShelfLocations": {"type": "object", "required": ["locations"], "properties": {"locations": {"type": "array", "items": {
            "type": "object", "required": ["id", "name"], "properties": {
                "id": {"type": "string"}, "name": {"type": "string"}, "parent": {"type": "string"}, "kind": {"type": "string"},
                "temporary": {"type": "boolean"}, "due": {"type": "string"}, "notes": {"type": "string"},
                "u_height": {"type": "integer", "minimum": 1, "maximum": 60, "description": "kind rack only; default 42"},
                "numbering": {"type": "string", "enum": ["bottom", "top"], "description": "kind rack only"},
                "project_rack": {"type": "object", "properties": {"project": {"type": "string"}, "rack": {"type": "string"}},
                                 "description": "kind rack only: link to a project's rack"}}}}}},
        "Category": {"type": "object", "properties": {
            "id": {"type": "string", "pattern": "^[a-z][a-z0-9_]{1,31}$", "description": "create only; fixed afterwards"},
            "label": {"type": "string", "maxLength": 60}, "parent": {"type": "string", "description": "parent category id; empty = top level"},
            "tracking": {"type": "string", "enum": ["serialized", "stock"], "description": "top level sets it; children inherit when empty"},
            "tag_prefix": {"type": "string", "pattern": "^[A-Z]{2,4}$", "description": "top level only; asset tags <prefix>-<n>"},
            "default_kind": {"type": "string"}, "retired": {"type": "boolean"},
            "fields": {"type": "array", "maxItems": 60, "description": "the category's own fields (inherited ones come from ancestors)", "items": {
                "type": "object", "required": ["key", "type"], "properties": {
                    "key": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,39}$"}, "label": {"type": "string", "maxLength": 60},
                    "type": {"type": "string", "enum": ["text", "int", "number", "bool", "date", "select", "multi_select", "ip", "mac", "link"]},
                    "options": {"type": "array", "items": {"type": "string"}}, "unit": {"type": "string", "maxLength": 12},
                    "link": {"type": "string", "enum": ["stock", "asset", "person", "license"]}, "retired": {"type": "boolean"}}}}}},
        "Picklist": {"type": "object", "required": ["values"], "properties": {"values": {"type": "array", "items": {
            "type": "object", "required": ["id"], "properties": {"id": {"type": "string"}, "label": {"type": "string", "maxLength": 60},
                                                                "retired": {"type": "boolean"}}}}}},
        "InventorySettings": {"type": "object", "properties": {
            "tags": {"type": "object", "properties": {"pad": {"type": "integer", "minimum": 3, "maximum": 8},
                                                      "separator": {"type": "string", "enum": ["-", ".", ""]}, "auto": {"type": "boolean"}}},
            "serialize_threshold": {"type": "number", "minimum": 0}, "currency": {"type": "string", "pattern": "^[A-Z]{3}$"},
            "checkout_days": {"type": "integer", "minimum": 1, "maximum": 365},
            "overdue_grace_days": {"type": "integer", "minimum": 0, "maximum": 90},
            "audit_days": {"type": "integer", "minimum": 30, "maximum": 3650},
            "notify": {"type": "object", "properties": {"hour": {"type": "integer", "minimum": 0, "maximum": 23},
                                                        "borrower_reminders": {"type": "boolean"},
                                                        "damage_to": {"type": "string", "enum": ["managers", "technicians", "none"]}}},
            "mfa": {"type": "object", "properties": {"required_roles": {"type": "array", "items": {
                "type": "string", "enum": ["admin", "manager", "technician", "volunteer", "read_only"]},
                "description": "inventory roles that must use two-step sign-in (global admins count as admin)"}}}}},
        "MfaCode": {"type": "object", "required": ["code"], "properties": {"code": {"type": "string", "description": "6-digit code or a recovery code"}}},
        "MfaLogin": {"type": "object", "required": ["ticket", "code"], "properties": {
            "ticket": {"type": "string", "description": "from POST /api/v2/session"}, "code": {"type": "string"}}},
        "NotifyPrefs": {"type": "object", "properties": {
            "email": {"type": "string", "description": "where notification email goes; empty clears it"},
            "notify": _NOTIFY}},
        "NotifyTest": {"type": "object", "properties": {"to": {"type": "string", "description": "default: your own email"}}},
        "NotifyRun": {"type": "object", "properties": {"dry_run": {"type": "boolean", "description": "compose without sending or recording"}}},
        "Person": {"type": "object", "properties": {
            "name": {"type": "string", "maxLength": 120}, "email": {"type": "string"}, "phone": {"type": "string", "maxLength": 40},
            "department": {"type": "string", "description": "department id (dp-…)"},
            "username": {"type": "string", "description": "the login this person uses, if any (one person per login)"},
            "notes": {"type": "string", "maxLength": 2000}, "archived": {"type": "boolean"}}},
        "CatalogRecord": {"type": "object", "properties": {
            "id": {"type": "string", "description": "manufacturers only: slug (default from name)"}, "name": {"type": "string", "maxLength": 120},
            "website": {"type": "string"}, "support": {"type": "object"}, "aliases": {"type": "array", "items": {"type": "string"}},
            "account": {"type": "string"}, "contacts": {"type": "array", "items": {"type": "object"}}, "notes": {"type": "string"},
            "parent": {"type": "string", "description": "departments: parent department id"}, "cost_center": {"type": "string"}}},
        "StockItem": {"type": "object", "properties": {
            "sku": {"type": "string", "maxLength": 64}, "description": {"type": "string", "maxLength": 200},
            "manufacturer": {"type": "string"}, "mfr_part_number": {"type": "string"}, "category": {"type": "string", "description": "a stock-tracked category"},
            "uom": {"type": "string", "description": "unit_of_measure picklist id (default each)"}, "default_location": {"type": "string"},
            "reorder": {"type": "object", "description": "{point, qty, locations: {location: {point, qty}}}"},
            "vendor_id": {"type": "string"}, "last_unit_cost": {"type": "number"}, "lead_time_days": {"type": "integer"},
            "compatible_models": {"type": "array", "items": {"type": "string"}}, "notes": {"type": "string"}, "archived": {"type": "boolean"}}},
        "StockTransaction": {"type": "object", "properties": {
            "type": {"type": "string", "enum": ["receive", "issue", "transfer", "write_off", "adjust"]}, "qty": {"type": "number", "exclusiveMinimum": 0},
            "from": {"type": "string"}, "to": {"type": "string"}, "location": {"type": "string", "description": "adjust only"},
            "delta": {"type": "number", "description": "adjust: signed change"}, "counted": {"type": "number", "description": "adjust: counted quantity"},
            "reason": {"type": "string", "maxLength": 500}, "ref": {"type": "object", "description": "{po, event}"},
            "issued_to": {"type": "object", "description": "{person, text}"}, "unit_cost": {"type": "number", "description": "receive; needs financial"},
            "reverses": {"type": "string", "description": "a transaction id to undo (then nothing else but reason)"}}},
        "ImportUpload": {"type": "object", "required": ["name", "data"], "properties": {
            "name": {"type": "string", "description": "file name (.csv, .tsv, .txt or .xlsx)"},
            "data": {"type": "string", "description": "the file as base64 or a data: URL (≤ 12 MB)"}}},
        "ImportRun": {"type": "object", "required": ["id", "entity", "mapping"], "properties": {
            "id": {"type": "string", "pattern": "^im-[a-z0-9]{10}$"}, "entity": {"type": "string", "enum": ["assets", "stock", "locations", "models"]},
            "sheet": {"type": "string"}, "header_row": {"type": "integer", "minimum": 0, "description": "0-based row of the column names (default: detected)"},
            "mapping": {"type": "object", "description": "{column index: field key}, keys from the inspect reply's fields"},
            "mode": {"type": "string", "enum": ["upsert", "create", "update"], "default": "upsert"},
            "date_order": {"type": "string", "enum": ["mdy", "dmy"], "default": "mdy"}}},
        "ShelfPlace": {"type": "object", "required": ["item"], "properties": {
            "item": {"type": "string", "pattern": "^it-[a-z0-9]{8}$"}, "count": {"type": "integer", "minimum": 1, "default": 1},
            "room": {"type": "string"}, "name": {"type": "string"},
            "status": {"type": "string", "enum": ["planned", "spare", "installed"], "default": "planned",
                       "description": "planned / spare = reserved, installed = installed; all count in a live project"},
            "force": {"type": "boolean", "default": False, "description": "place even when the units are not free (the shelf then shows a conflict)"}}},
        "ShelfUnassign": {"type": "object", "required": ["device"], "properties": {
            "device": {"type": "string"},
            "mode": {"type": "string", "enum": ["unlink", "remove"], "default": "unlink",
                     "description": "unlink keeps the device, cables and placement; remove deletes the device only when nothing refers to it"}}},
        "StarterSave": {"type": "object", "required": ["label"], "properties": {
            "label": {"type": "string", "maxLength": 80, "description": "starter label; the id is user-<slug(label)>"},
            "blurb": {"type": "string", "maxLength": 500}, "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
            "replace": {"type": "boolean", "default": False, "description": "overwrite an existing user starter with the same id (409 exists otherwise)"},
            "id": {"type": "string", "pattern": "^user-[a-z0-9][a-z0-9-]{0,79}$", "description": "explicit user starter id (409 bundled for a bundled id)"}}},
        "StarterInfo": {"type": "object", "required": ["starter"], "properties": {
            "starter": {"type": "object", "required": ["id", "label", "room", "source"], "properties": {
                "id": {"type": "string"}, "label": {"type": "string"}, "blurb": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}},
                "room": {"type": "string"}, "source": {"type": "string", "enum": ["bundled", "user"]}, "room_name": {"type": "string"}, "room_kind": {"type": "string"},
                "devices": {"type": "integer"}, "cables": {"type": "integer"}, "racks": {"type": "integer"}, "pages": {"type": "integer"},
                "description": {"type": "string"}, "created": {"type": "string"}, "created_by": {"type": "string"},
                "source_project": {"type": "string"}, "source_room": {"type": "string"}}},
            "dropped_cables": {"type": "integer", "description": "save-starter only: cables with one end outside the room"},
            "dropped_files": {"type": "integer", "description": "save-starter only: attachments (floor plan files, photos, page files) left behind"}}},
        "Invite": {"type": "object", "properties": {"role": {"type": "string", "enum": ["none", "viewer", "editor", "admin"], "default": "editor"},
                                                  "inventory_role": _INV_ROLE,
                                                  "projects": {"type": "object", "additionalProperties": {"type": "string", "enum": ["viewer", "editor"]}, "description": "per-project role overrides"},
                                                  "ttl_hours": {"type": "integer", "minimum": 1, "maximum": 720, "default": 72}, "note": {"type": "string"}}},
        "PasswordChange": {"type": "object", "required": ["old", "new"], "properties": {"old": {"type": "string"}, "new": {"type": "string"}}},
        "ProjectDuplicate": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string", "description": "name of the new project"}, "title": {"type": "string", "description": "meta.title of the copy"}}},
        "CrossInventory": {"type": "object", "required": ["projects", "conflicts"], "properties": {
            "projects": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "mode": {"type": "string", "enum": ["live", "draft"]},
                                                                                    "summary": {"type": "object"}}}},
            "conflicts": {"type": "array", "items": {"type": "object", "properties": {
                "match": {"type": "string", "enum": ["asset", "serial", "item"]}, "value": {"type": "string"},
                "kind": {"type": "string", "enum": ["double_booked", "listed_twice", "pooled"]},
                "pool": {"type": ["integer", "null"], "description": "item matches: units owned, when the shelf catalog knows"},
                "in_use": {"type": "integer", "description": "item matches: device.count installed across live projects"},
                "entries": {"type": "array", "items": {"type": "object"}}}}}}},
        "ProjectCreate": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}, "template": {"type": "string", "description": "blank, a sample name, or a saved starter id (user-<slug>)"}, "org": {"type": "string"}}},
        "DocPut": {"type": "object", "required": ["doc"], "properties": {"doc": _ref("Doc"), "summary": {"type": "string"}, "base_revision": {"type": "integer"}}},
        "Changes": {"type": "object", "required": ["base_revision", "ops"], "properties": {
            "base_revision": {"type": "integer"}, "ops": {"type": "array", "items": _ref("Op"), "maxItems": 2000}, "summary": {"type": "string"}}},
        "Restore": {"type": "object", "required": ["base_revision"], "properties": {"base_revision": {"type": "integer"}}},
        "Folder": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string", "maxLength": 60, "description": "unique (case-insensitive)"},
                                                     "id": {"type": "string", "description": "create only: recreate a deleted folder under this id (f-xxxxxxxx)"}}},
        "ProjectFolder": {"type": "object", "properties": {"folder": {"type": "string", "description": "folder id (f-xxxxxxxx); '' = No folder"}}},
        "MembersOnlySet": {"type": "object", "required": ["enabled", "confirm"], "properties": {
            "enabled": {"type": "boolean"}, "confirm": {"type": "string", "description": "the project name"}}},
        "MembersOnly": {"type": "object", "required": ["project", "members_only", "supported", "blockers", "members"], "properties": {
            "project": {"type": "string"}, "members_only": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"},
            "supported": {"type": "boolean", "description": "true when nothing blocks turning it on"},
            "blockers": {"type": "array", "items": {"type": "object", "description": "{code: auth_off | active_links, reason}"}},
            "members": {"type": "array", "items": {"type": "object", "description": "{username, role (viewer | editor), disabled}: explicit per-project roles"}},
            "admins": {"type": "object", "description": "{count, names}: always full access"},
            "non_members": {"type": "integer", "description": "enabled non-admin accounts without a role on this project (no access while on)"},
            "active_links": {"type": "array", "items": {"type": "object"}}, "auth_enabled": {"type": "boolean"}, "public_view": {"type": "boolean"},
            "offline_note": {"type": "string"}}},
        "Access": {"type": "object", "required": ["project", "auth_enabled", "public_view", "private", "make_private"], "properties": {
            "project": {"type": "string"}, "auth_enabled": {"type": "boolean"}, "public_view": {"type": "boolean"},
            "private": {"type": "boolean", "description": "sign-in on, public viewer off and no active share link"},
            "admin": {"type": "object", "description": "{count, names?}: always full access; names only for admins"},
            "editor": {"type": "object"}, "viewer": {"type": "object"}, "disabled": {"type": "integer"}, "overrides": {"type": "integer"},
            "share_links": {"type": "array", "items": {"type": "object"}}, "active_links": {"type": "integer"},
            "make_private": {"type": "object", "description": "{supported, code (auth_off | public_view), reason}"},
            "revoked": {"type": "object", "description": "{count, at, by}: links Make signed-in only revoked that Undo can bring back"}}},
        "Share": {"type": "object", "properties": {"label": {"type": "string"}, "expires": {"type": "string"},
                                                  "scope": {"type": "string", "enum": ["all", "sop"], "default": "all",
                                                            "description": "all: whole viewer tree; sop: only /sop/… pages and the files they embed"}}},
        "Reconvert": {"type": "object", "properties": {"page": {"type": "integer"}, "hidden_layers": {"type": "array", "items": {"type": "string"}}}},
        "BuildOptions": {"type": "object", "properties": {"pdf": {"type": "boolean"}, "png": {"type": "boolean"},
                                                          "state": {"type": "string", "enum": ["all", "planned", "as_built", "everything"]},
                                                          "rooms": {"type": ["array", "null"], "items": {"type": "string"}},
                                                          "discovery": {"type": "boolean", "default": True, "description": "Include the Discovered connections report section (latest completed discovery run and promoted discovered cables)"}}},
        "Question": {"type": "object", "required": ["question"], "properties": {"question": {"type": "string"},
                                                                              "room": {"type": "string", "description": "room id or name; required in draft mode (400 room_required)"},
                                                                              "mode": {"type": "string", "enum": ["ask", "draft"], "default": "ask", "description": "draft: the question is a room description → one add_device + connect proposal"},
                                                                              "use_llm": {"type": "boolean"}, "history": {"type": "array", "description": "[{role, text, attachments?: [attachment ids]}]"},
                                                                              "attachments": {"type": "array", "items": {"type": "string"}, "description": "attachment ids the assistant may read with attachment_text"},
                                                                              "manual_text": {"type": "string", "maxLength": 20000, "description": "pasted reference text"}}},
        "LlmSettings": {"type": "object", "description": "server-wide language-model settings; the API key is never returned (api_key_set says whether one is stored)",
                        "properties": {"provider": {"type": "string", "enum": ["openai", "anthropic", "xai", "openai_compat"]}, "base_url": {"type": "string"},
                                       "model": {"type": "string"}, "api": {"type": "string", "enum": ["chat", "responses"], "description": "openai only"},
                                       "temperature": {"type": "number", "minimum": 0, "maximum": 2}, "max_tokens": {"type": "integer"},
                                       "web_lookup": {"type": "boolean"}, "daily_cap": {"type": "integer"},
                                       "api_key": {"type": "string", "writeOnly": True, "description": "send only when typed; empty leaves the stored key"},
                                       "clear_api_key": {"type": "boolean", "writeOnly": True},
                                       "api_key_set": {"type": "boolean", "readOnly": True}, "configured": {"type": "boolean", "readOnly": True},
                                       "source": {"type": "object", "readOnly": True, "additionalProperties": {"type": "string", "enum": ["env", "file", "default"]}}}},
        "LlmProbe": {"type": "object", "description": "unsaved form values for Fetch models / Test connection; omitted fields fall back to the stored settings",
                     "properties": {"provider": {"type": "string"}, "base_url": {"type": "string"}, "api_key": {"type": "string", "writeOnly": True},
                                    "model": {"type": "string"}, "api": {"type": "string"}, "timeout": {"type": "number", "minimum": 1, "maximum": 120}}},
        "BackupCreate": {"type": "object", "properties": {"include_builds": {"type": "boolean"}, "label": {"type": "string"}}},
        "BackupRestore": {"type": "object", "required": ["confirm"], "properties": {"confirm": {"type": "string", "description": "the backup name"}}},
        "MergeRequest": {"type": "object", "required": ["survivor", "duplicates"], "properties": {
            "survivor": {"type": "string", "description": "id of the device that is kept"},
            "duplicates": {"type": "array", "items": {"type": "string"}, "maxItems": 20, "description": "ids merged into the survivor"},
            "choices": {"type": "object", "additionalProperties": {"type": "string"},
                        "description": "field key → device id whose value wins (or 'union' for list / text fields)"},
            "base_revision": {"type": "integer", "description": "merge only; defaults to the current revision"}}},
        "SwapRequest": {"type": "object", "required": ["template"], "properties": {
            "template": {"type": "string", "description": "library template id the device becomes"},
            "ports": {"type": "object", "additionalProperties": {"type": ["string", "null"]},
                      "description": "old port id → new port id, 'keep' (keep the old port), 'drop' (remove it and its cables) or 'auto'"},
            "rename": {"type": "boolean", "description": "also give the device the template's name"},
            "base_revision": {"type": "integer", "description": "swap only; defaults to the current revision"}}},
        "Template": obj, "V1Project": obj,
        "Page": {"type": "object", "required": ["title"], "properties": {
            "slug": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,79}$"}, "title": {"type": "string"}, "parent": {"type": ["string", "null"]},
            "order": {"type": "integer"}, "kind": {"type": "string", "enum": ["sop", "troubleshooting", "checklist", "reference"]},
            "body": {"type": "string", "description": "Markdown (see fathom/markdown.py)"}, "summary": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}}, "rooms": {"type": "array", "items": {"type": "string"}},
            "devices": {"type": "array", "items": {"type": "string"}}, "attachments": {"type": "array", "items": {"type": "string"}},
            "status": {"type": "string", "enum": ["draft", "published", "archived"]}, "owner": {"type": "string"},
            "review_due": {"type": "string"}, "base_revision": {"type": "integer"}}},
        "PagePreview": {"type": "object", "required": ["body"], "properties": {"body": {"type": "string"}}},
        "PageMove": {"type": "object", "properties": {"parent": {"type": ["string", "null"]}, "before": {"type": ["string", "null"]}, "order": {"type": "integer"}}},
        "ProblemReport": {"type": "object", "required": ["text"], "description": "JSON, or multipart/form-data with the same fields plus one image part (photo)",
                          "properties": {"text": {"type": "string", "maxLength": 2000}, "device": {"type": "string"}, "page": {"type": "string", "description": "page slug"},
                                         "name": {"type": "string", "description": "reporter name for anonymous reports"},
                                         "kind": {"type": "string", "enum": ["problem", "suggestion"], "default": "problem"},
                                         "device_status": {"type": "string", "enum": ["installed", "planned", "spare", "retired"], "description": "editor+: also set the device status"}}},
        "ProblemPatch": {"type": "object", "properties": {"status": {"type": "string", "enum": ["open", "resolved"]}, "note": {"type": "string"}}},
        "DiscoveryRun": {"type": "object", "properties": {
            "window": {"type": "integer", "minimum": 10, "maximum": 300, "description": "listen window in seconds (default from settings, 60)"},
            "probes": {"type": "array", "items": {"type": "string", "enum": ["unifi", "mdns", "lldp", "arp", "snmp", "yamaha", "videohub", "qsys", "ddm"]}, "description": "subset of the enabled probes"}}},
        "DiscoveryPromote": {"type": "object", "properties": {
            "entities": {"type": "array", "items": {"type": "string"}, "description": "entity ids to create as new devices"},
            "merge": {"type": "object", "additionalProperties": {"type": "string"}, "description": "entity id -> existing device id"},
            "templates": {"type": "object", "additionalProperties": {"type": "string"},
                          "description": "entity id -> library template id (an accepted model suggestion): new devices are set up from it like Add gear; merged devices get it when they have none"},
            "connections": {"type": "array", "items": {"type": "string"}, "description": "connection ids to add as cables"},
            "networks": {"type": "array", "items": {"type": "string"}},
            "ignore": {"type": "object", "properties": {"entities": {"type": "array", "items": {"type": "string"}}, "connections": {"type": "array", "items": {"type": "string"}},
                                                        "networks": {"type": "array", "items": {"type": "string"}}}},
            "unignore": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "string"}}},
            "room": {"type": "string"}}},
        "DiscoverySettings": {"type": "object", "properties": {
            "window": {"type": "integer"}, "room": {"type": "string"},
            "probes": {"type": "object", "additionalProperties": {"type": "object", "additionalProperties": True,
                                                                  "description": "per-probe fields (enabled, text / check / select values; list fields such as hosts as a string or array); "
                                                                                 "secrets: string sets, empty string clears, null keeps"}}}},
        "DiscoveryTest": {"type": "object", "required": ["probe"], "properties": {"probe": {"type": "string", "enum": ["unifi", "mdns", "lldp", "arp", "snmp", "yamaha", "videohub", "qsys", "ddm"]}, "settings": obj}},
        "RackImport": {"type": "object", "description": "One of text, zip_b64 or url is required",
                       "properties": {"text": {"type": "string", "description": "Rackula layout YAML or JSON"},
                                      "zip_b64": {"type": "string", "description": "a .Rackula.zip, base64"},
                                      "url": {"type": "string", "description": "a count.racku.la share link or its encoded string"},
                                      "room": {"type": "string", "description": "room id for the new racks and devices (404 if unknown); default: settings.default_room, else the first room"},
                                      "apply": {"type": "boolean", "default": False, "description": "commit the ops (needs base_revision)"},
                                      "base_revision": {"type": "integer"}}},
        "RackImportPreview": {"type": "object", "properties": {
            "racks": {"type": "array", "items": obj}, "devices": {"type": "array", "items": obj}, "items": {"type": "array", "items": obj},
            "warnings": {"type": "array", "items": {"type": "string"}}, "ops": {"type": "array", "items": _ref("Op")}}},
        "RackImportApplied": {"type": "object", "required": ["revision", "applied", "warnings"], "properties": {
            "revision": {"type": "integer"}, "applied": {"type": "integer", "description": "number of ops committed"},
            "warnings": {"type": "array", "items": {"type": "string"}}}},
        "RackFromTemplate": {"type": "object", "required": ["template", "base_revision"], "properties": {
            "template": {"type": "string", "description": "id from GET /api/v2/rack-templates"}, "name": {"type": "string"},
            "room": {"type": "string", "description": "room id (404 if unknown)"}, "location": {"type": "string"}, "base_revision": {"type": "integer"}}},
        "RackCreated": {"type": "object", "required": ["revision", "rack"], "properties": {"revision": {"type": "integer"}, "rack": {"type": "string", "description": "new rack id"}}},
        "RackTemplate": {"type": "object", "properties": {
            "id": {"type": "string"}, "name": {"type": "string"}, "description": {"type": "string"}, "units": {"type": "integer"},
            "width_in": {"type": "integer", "enum": [10, 19, 21, 23]},
            "form_factor": {"type": "string", "enum": ["cabinet", "open_frame", "two_post", "four_post", "wall_mount", "road_case"]}}},
        "RackTotals": {"type": "object", "properties": {
            "units": {"type": "integer"}, "used_u": {"type": "integer"}, "free_u": {"type": "integer"}, "weight_kg": {"type": "number"},
            "max_load_kg": {"type": ["number", "null"]}, "power_w": {"type": "number"}, "power_limit_w": {"type": ["number", "null"]},
            "devices": {"type": "integer"}, "items": {"type": "integer"}}},
        "NetboxImport": {"type": "object", "required": ["text"], "properties": {
            "text": {"type": "string", "description": "NetBox device-type YAML"},
            "override": {"type": "boolean", "default": False, "description": "shadow a built-in template with the same id"}}},
    }
    return schemas


def build_spec(routes: Iterable[Any], version: str) -> Dict[str, Any]:
    """OpenAPI 3.1 dict with one ``paths`` entry per registered route."""
    schemas = _components()
    paths: Dict[str, Dict[str, Any]] = {}
    for rt in routes:
        method = str(getattr(rt, "method", "GET")).lower()
        pattern = str(getattr(rt, "pattern", ""))
        p, params = _convert(pattern)
        role = str(getattr(rt, "role", "viewer"))
        op: Dict[str, Any] = {
            "summary": getattr(rt, "summary", "") or "",
            "operationId": f"{method}_{getattr(getattr(rt, 'handler', None), '__name__', p.strip('/').replace('/', '_'))}",
            "tags": list(getattr(rt, "tags", []) or ["misc"]),
            "x-fathom-role": role,
        }
        handler = str(getattr(getattr(rt, "handler", None), "__name__", ""))
        if params:
            op["parameters"] = [{"name": n, "in": "path", "required": True, "schema": {"type": "string"}} for n in params]
        if handler in _QUERY:
            op.setdefault("parameters", []).extend({"name": n, "in": "query", "required": False, "schema": s, "description": d}
                                                   for n, s, d in _QUERY[handler])
        body = getattr(rt, "body", None)
        if body:
            if body == "Multipart":
                op["requestBody"] = {"required": True, "content": {"multipart/form-data": {"schema": {
                    "type": "object", "properties": {"file": {"type": "array", "items": {"type": "string", "format": "binary"}}}}}}}
            elif body == "BackupZip":
                op["requestBody"] = {"required": True, "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}
            else:
                op["requestBody"] = {"required": True, "content": {"application/json": {"schema": _ref(body) if body in schemas else {"type": "object"}}}}
        resp_name = getattr(rt, "response", None)
        ok_schema = _ref(resp_name) if resp_name and resp_name in schemas else _OK_SCHEMAS.get(handler, {"type": "object"})
        ok_type = _OK_TYPES.get(handler, "application/json")
        ok_body = {"schema": ok_schema} if ok_type == "application/json" else {"schema": {"type": "string"}}
        responses: Dict[str, Any] = {"200": {"description": "OK", "content": {ok_type: ok_body}}}
        if handler in _CREATED:
            responses = {"201": {"description": "Created", "content": {"application/json": {"schema": _ref(_CREATED[handler])}}}}
        elif method == "post":
            responses["201"] = {"description": "Created"}
        if method == "delete":
            responses["204"] = {"description": "No content"}
        for code, desc in _ERRORS.items():
            responses[code] = {"description": desc, "content": {"application/json": {"schema": _ref("Error")}}}
        if handler in _ENGINE_ROUTES:
            responses["501"] = {"description": _NOT_AVAILABLE, "content": {"application/json": {"schema": _ref("Error")}}}
        op["responses"] = responses
        if role != "public":
            op["security"] = [{"basic": []}, {"session": []}]
        paths.setdefault(p, {})[method] = op
    return {
        "openapi": "3.1.0",
        "info": {"title": "Fathom API", "version": version,
                 "description": "AVL documentation API. Mutating requests send X-Fathom: 1 (required for multipart / form / text bodies)."},
        "servers": [{"url": "./"}],
        "components": {
            "securitySchemes": {"basic": {"type": "http", "scheme": "basic"},
                                "session": {"type": "apiKey", "in": "cookie", "name": "fathom_session"}},
            "schemas": schemas,
        },
        "paths": paths,
    }


def render_docs(spec: Dict[str, Any]) -> str:
    """Endpoint table (method, path, role, summary) grouped by tag."""
    e = html.escape
    groups: Dict[str, List[Tuple[str, str, str, str]]] = {}
    for path, ops in spec.get("paths", {}).items():
        for method, op in ops.items():
            tag = (op.get("tags") or ["misc"])[0]
            groups.setdefault(tag, []).append((method.upper(), path, str(op.get("x-fathom-role", "")), str(op.get("summary", ""))))
    sections = []
    for tag in sorted(groups):
        rows = "".join(f"<tr><td><code>{e(m)}</code></td><td><code>{e(p)}</code></td><td>{e(r)}</td><td>{e(s)}</td></tr>"
                       for m, p, r, s in sorted(groups[tag], key=lambda t: (t[1], t[0])))
        sections.append(f'<h2 id="{e(tag)}">{e(tag)}</h2><table><thead><tr><th scope="col">Method</th><th scope="col">Path</th>'
                        f'<th scope="col">Role</th><th scope="col">Summary</th></tr></thead><tbody>{rows}</tbody></table>')
    info = spec.get("info", {})
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{e(info.get('title', 'API'))} {e(info.get('version', ''))}</title>"
            "<style>body{font:14px/1.45 system-ui,sans-serif;margin:24px;background:#0b1020;color:#e6eaf4}"
            "a{color:#8ea2ff}table{border-collapse:collapse;width:100%;margin-bottom:24px}"
            "td,th{border-bottom:1px solid rgba(255,255,255,.09);padding:4px 8px;text-align:left;vertical-align:top}"
            "th{color:#8e97ab;font-weight:600}code{font-size:13px}</style></head><body>"
            f"<h1>{e(info.get('title', 'API'))} <small>{e(info.get('version', ''))}</small></h1>"
            "<p>Machine-readable: <a href=\"openapi.json\">openapi.json</a> · doc schema: <a href=\"v2/schema.json\">v2/schema.json</a></p>"
            + "".join(sections) + "</body></html>")
