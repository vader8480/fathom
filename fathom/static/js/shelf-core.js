// Pure helpers for the equipment shelf (SPEC §6.17, FR-SHELF): table rows, availability text,
// placement checks, location trees and item form payloads. No DOM; imports in Node.

export const SHELF_STATUSES = ['free', 'in-use', 'out', 'over', 'double', 'archived'];
const RANK = { viewer: 0, editor: 1, admin: 2 };
const TEXT_KEYS = ['name', 'category', 'kind', 'manufacturer', 'model', 'template', 'serial', 'asset_tag', 'hostname', 'ip', 'lifecycle', 'condition', 'location',
  'owner', 'vendor', 'currency', 'purchase_date', 'warranty_until', 'po', 'notes'];
export const LIFECYCLES = [
  { id: 'on_order', label: 'On order' }, { id: 'in_stock', label: 'In stock' }, { id: 'in_use', label: 'In use' }, { id: 'in_repair', label: 'In repair' },
  { id: 'lost', label: 'Lost / stolen' }, { id: 'retired', label: 'Retired' }, { id: 'disposed', label: 'Disposed' },
];
const NOT_DEPLOYABLE = ['lost', 'retired', 'disposed'];
const NOT_READY = ['on_order', 'in_repair'];

function str(v) { return v === undefined || v === null ? '' : String(v); }
function list(v) { return Array.isArray(v) ? v : []; }
function int(v, d) { const n = parseInt(v, 10); return isFinite(n) ? n : d; }

export function roleAtLeast(role, need) {
  return (RANK[role] !== undefined ? RANK[role] : -1) >= RANK[need];
}

// One identifiable unit: a serial, asset tag, hostname or MAC address (mirrors shelf.is_serialized).
export function isSerialized(item) {
  return !!(str(item && item.serial).trim() || str(item && item.asset_tag).trim() || str(item && item.hostname).trim() || list(item && item.macs).length);
}

export function lifecycleOf(item) { return str(item && item.lifecycle) || 'in_stock'; }

export function labelOf(entries, id) {
  const e = list(entries).filter(function (x) { return x && x.id === id; })[0];
  return e ? str(e.label) : str(id);
}

export function assigneeOf(item) {
  const a = item && item.assignment;
  return a && typeof a === 'object' ? str(a.to) : '';
}

// Checked out with a due date before `today` (YYYY-MM-DD).
export function isOverdue(item, today) {
  const a = item && item.assignment;
  const due = a && typeof a === 'object' ? str(a.due) : '';
  return !!due && !!today && due < today;
}

function alloc(item) {
  const a = (item && item.allocation) || {};
  const qty = int(a.quantity !== undefined ? a.quantity : item && item.quantity, 1);
  const allocated = int(a.allocated, 0);
  const installed = int(a.installed, 0);
  return {
    quantity: qty, allocated: allocated, installed: installed, reserved: a.reserved !== undefined ? int(a.reserved, 0) : allocated - installed, available: a.available !== undefined ? int(a.available, qty - allocated) : qty - allocated,
    draft: int(a.draft, 0), hidden: int(a.hidden, 0), conflict: str(a.conflict), deployments: list(a.deployments),
    checkedOut: a.checked_out !== undefined ? int(a.checked_out, 0) : (item && item.assignment ? 1 : 0),
  };
}

// 'archived' | 'double' | 'over' | 'in-use' | 'out' | 'free'
export function shelfStatus(item) {
  if (item && item.archived) return 'archived';
  const a = alloc(item);
  if (a.conflict === 'double_booked') return 'double';
  if (a.conflict === 'over_allocated') return 'over';
  if (a.allocated > 0) return 'in-use';
  return a.checkedOut > 0 ? 'out' : 'free';
}

export const STATUS_LABELS = { free: 'Free', 'in-use': 'Assigned', out: 'Checked out', over: '\u26A0 Over-allocated', double: '\u26A0 Double-booked', archived: 'Archived' };

// "3 of 10 free", "None free (2 over)", "Free", "Installed", "Reserved".
export function availabilityText(item) {
  const a = alloc(item);
  if (a.checkedOut && !a.allocated) return 'Checked out to ' + assigneeOf(item);
  if (isSerialized(item) && a.quantity === 1) {
    if (a.conflict === 'double_booked') return a.checkedOut ? 'Double-booked: checked out to ' + assigneeOf(item) + ' and placed' : 'Double-booked on ' + a.allocated + ' placements';
    if (!a.allocated) return 'Free';
    return a.installed > 0 ? 'Installed' : 'Reserved';
  }
  if (a.available < 0) return 'None free (' + (-a.available) + ' over)';
  if (a.available === 0) return 'None free';
  return a.available + ' of ' + a.quantity + ' free';
}

// A placement is *installed* when its device status is installed and *reserved* while it is planned
// or spare (or any other non-retired status); both count against the shelf in a live project.
export function placementState(status) {
  const s = str(status) || 'installed';
  return s === 'installed' ? 'installed' : 'reserved';
}

export const STATE_HELP = 'Placed units count as assigned in live projects: reserved while the device is planned or spare, installed once its status is installed. Draft projects never count.';

// Short lines describing where the units are, without naming projects the caller cannot see.
export function deploymentLines(item) {
  const a = alloc(item);
  const out = a.deployments.map(function (d) {
    const where = (str(d.title) || str(d.project)) + (d.room ? ' \u00b7 ' + d.room : '');
    const state = placementState(d.status);
    const tag = d.mode === 'draft' ? ' (draft, not counted)' : state === 'installed' ? ' \u00b7 installed' : ' \u00b7 reserved (' + (str(d.status) || 'planned') + ')';
    return {
      project: str(d.project), device: str(d.device), draft: d.mode === 'draft', state: d.mode === 'draft' ? 'draft' : state, status: str(d.status),
      text: (d.count > 1 ? d.count + ' \u00d7 ' : '') + (str(d.name) || str(d.device)) + ' \u2014 ' + where + tag,
    };
  });
  if (a.hidden > 0) out.push({ project: '', device: '', draft: false, hidden: true, text: a.hidden + (a.hidden === 1 ? ' unit' : ' units') + ' in projects you can\u2019t see' });
  return out;
}

// Project names (visible, live) that hold the item, for the table's "Placed in" column.
export function placedIn(item) {
  const a = alloc(item);
  const names = [];
  a.deployments.forEach(function (d) {
    if (d.mode === 'draft') return;
    const n = str(d.title) || str(d.project);
    if (names.indexOf(n) < 0) names.push(n);
  });
  if (a.hidden > 0) names.push(a.hidden + ' elsewhere');
  return names;
}

// `meta` = the GET /api/v2/shelf response (for category and lifecycle labels); `today` = YYYY-MM-DD.
export function shelfRows(items, meta, today) {
  const cats = list(meta && meta.categories);
  const lcs = list(meta && meta.lifecycles).length ? meta.lifecycles : LIFECYCLES;
  return list(items).map(function (it) {
    const a = alloc(it);
    const st = shelfStatus(it);
    const asg = it.assignment && typeof it.assignment === 'object' ? it.assignment : null;
    return {
      id: str(it.id), name: str(it.name) || str(it.id), kind: str(it.kind) || 'other',
      category: labelOf(cats, str(it.category) || 'other'), lifecycle: labelOf(lcs, lifecycleOf(it)), lifecycle_id: lifecycleOf(it),
      assigned_to: asg ? str(asg.to) + (asg.due ? ' (due ' + str(asg.due) + ')' : '') : '', overdue: isOverdue(it, today),
      hostname: str(it.hostname), macs: list(it.macs).join(', '), ip: str(it.ip), owner: str(it.owner), warranty: str(it.warranty_until), po: str(it.po),
      make: [str(it.manufacturer), str(it.model)].filter(Boolean).join(' '), manufacturer: str(it.manufacturer), model: str(it.model),
      location: str(it.location_path) || '', condition: str(it.condition), serial: str(it.serial), asset_tag: str(it.asset_tag),
      quantity: a.quantity, allocated: a.allocated, installed: a.installed, reserved: a.reserved, available: a.available, draft: a.draft, status: st, status_text: STATUS_LABELS[st],
      placed: placedIn(it).join(', '), vendor: str(it.vendor), cost: it.cost === undefined ? '' : it.cost, currency: str(it.currency),
      notes: str(it.notes), archived: !!it.archived, serialized: isSerialized(it), item: it,
    };
  });
}

export function shelfTotals(items) {
  const t = { items: 0, units: 0, allocated: 0, installed: 0, reserved: 0, available: 0, conflicts: 0 };
  list(items).forEach(function (it) {
    if (it.archived) return;
    const a = alloc(it);
    t.items += 1;
    t.units += a.quantity;
    t.allocated += a.allocated;
    t.installed += a.installed;
    t.reserved += a.reserved;
    t.available += Math.max(0, a.available);
    if (a.conflict) t.conflicts += 1;
  });
  return t;
}

// Search for the Add gear picker: name, make, model, serial, asset tag, location, id.
export function filterShelf(items, q) {
  const words = str(q).toLowerCase().split(/\s+/).filter(Boolean);
  return list(items).filter(function (it) {
    if (it.archived) return false;
    const hay = [it.id, it.name, it.manufacturer, it.model, it.serial, it.asset_tag, it.hostname, list(it.macs).join(' '), it.ip, it.location_path, it.kind,
      it.category, assigneeOf(it)].map(str).join(' ').toLowerCase();
    return words.every(function (w) { return hay.indexOf(w) >= 0; });
  });
}

// Before placing `count` units in a project whose inventory mode is `mode` ('live' | 'draft').
// level: 'ok' | 'warn' (allowed with force) | 'error' (refused).
export function placeCheck(item, count, mode) {
  const n = int(count, 0);
  if (item && item.archived) return { level: 'error', force: false, text: 'This item is archived. Restore it on the shelf first.' };
  if (!(n >= 1)) return { level: 'error', force: false, text: 'Place at least one unit.' };
  if (isSerialized(item) && n !== 1) return { level: 'error', force: false, text: 'A serialized item is one unit.' };
  const lc = lifecycleOf(item);
  if (NOT_DEPLOYABLE.indexOf(lc) >= 0) return { level: 'error', force: false, text: 'This item is ' + labelOf(LIFECYCLES, lc).toLowerCase() + ' and cannot be placed.' };
  if (NOT_READY.indexOf(lc) >= 0) return { level: 'warn', force: true, text: 'This item is ' + labelOf(LIFECYCLES, lc).toLowerCase() + '. Place it anyway to plan with it.' };
  if (mode === 'draft') return { level: 'ok', force: false, text: 'This project is a draft: nothing placed here counts against the shelf.' };
  const a = alloc(item);
  if (n > a.available) {
    const free = Math.max(0, a.available);
    const text = a.checkedOut
      ? 'This unit is checked out to ' + assigneeOf(item) + '. Placing it here double-books it.'
      : isSerialized(item)
      ? 'This unit is already on a live project. Placing it here double-books it.'
      : 'Only ' + free + ' of ' + a.quantity + ' free. Placing ' + n + ' over-allocates the shelf.';
    return { level: 'warn', force: true, text: text };
  }
  return { level: 'ok', force: false, text: n + ' of ' + Math.max(0, a.available) + ' free will be assigned (reserved until the device is installed).' };
}

// Depth-first location options: [{id, label, path, depth, temporary, due}].
export function locationOptions(locations) {
  const locs = list(locations);
  const ids = {};
  locs.forEach(function (l) { ids[l.id] = l; });
  const kids = {};
  locs.forEach(function (l) {
    const p = l.parent && ids[l.parent] ? l.parent : '';
    (kids[p] = kids[p] || []).push(l);
  });
  Object.keys(kids).forEach(function (k) { kids[k].sort(function (a, b) { return str(a.name).localeCompare(str(b.name), undefined, { numeric: true }); }); });
  const out = [];
  const seen = {};
  function walk(parent, depth, prefix) {
    (kids[parent] || []).forEach(function (l) {
      if (seen[l.id]) return;
      seen[l.id] = true;
      const path = prefix ? prefix + ' \u203a ' + (l.name || l.id) : (l.name || l.id);
      out.push({ id: l.id, label: l.name || l.id, path: path, depth: depth, temporary: !!l.temporary, due: str(l.due) });
      walk(l.id, depth + 1, path);
    });
  }
  walk('', 0, '');
  return out;
}

export function slugId(text, taken) {
  const base = str(text).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48) || 'location';
  const used = {};
  list(taken).forEach(function (t) { used[t] = true; });
  if (!used[base]) return base;
  let n = 2;
  while (used[base + '-' + n]) n += 1;
  return base + '-' + n;
}

// Form values → PATCH/POST body. Blank strings clear a field on edit; quantity is forced to 1
// for serialized units; cost is a number or null.
export function itemPayload(form) {
  const f = form || {};
  const out = {};
  TEXT_KEYS.forEach(function (k) { if (f[k] !== undefined) out[k] = str(f[k]).trim(); });
  if (f.quantity !== undefined) out.quantity = Math.max(1, int(f.quantity, 1));
  if (isSerialized(out)) out.quantity = 1;
  if (f.cost !== undefined) {
    const c = str(f.cost).trim();
    out.cost = c === '' ? null : Number(c);
  }
  if (f.fields !== undefined) out.fields = f.fields;
  if (f.macs !== undefined) out.macs = macsFromText(f.macs);
  if (f.specs !== undefined) out.specs = f.specs;
  if (out.lifecycle === 'in_stock') out.lifecycle = '';
  return out;
}

// "AA-BB-…, aabb.cc…" or a list → trimmed entries (the server normalises and validates them).
export function macsFromText(v) {
  const parts = Array.isArray(v) ? v : str(v).split(/[\s,;]+/);
  const out = [];
  parts.forEach(function (p) { const t = str(p).trim(); if (t && out.indexOf(t) < 0) out.push(t); });
  return out;
}

// Spec form values {key: string|bool} for one category's `fields` → the `specs` patch: numbers for
// int / number, booleans for bool, null for a blank value (clears it on the server).
export function specPayload(fields, values) {
  const v = values || {};
  const out = {};
  list(fields).forEach(function (f) {
    if (!f || !f.key) return;
    const raw = v[f.key];
    if (f.type === 'bool') { out[f.key] = raw === true || raw === 'true' ? true : (raw === false || raw === 'false' ? false : null); return; }
    const t = str(raw).trim();
    if (!t) { out[f.key] = null; return; }
    if (f.type === 'int' || f.type === 'number') { const n = Number(t); out[f.key] = isFinite(n) ? n : t; return; }
    out[f.key] = t;
  });
  return out;
}

// Spec values for display: [{label, text}] in field order, units appended, yes / no for bool.
export function specLines(fields, specs) {
  const s = specs && typeof specs === 'object' ? specs : {};
  return list(fields).filter(function (f) { return f && s[f.key] !== undefined && s[f.key] !== null && s[f.key] !== ''; }).map(function (f) {
    const v = s[f.key];
    const text = f.type === 'bool' ? (v ? 'Yes' : 'No') : (f.type === 'select' ? str(v).replace(/_/g, ' ')
      : Array.isArray(v) ? v.join(', ') : str(v)) + (f.unit ? ' ' + f.unit : '');
    return { key: f.key, label: str(f.label) || f.key, text: text };
  });
}

const ACTION_TEXT = {
  created: 'Added to the shelf', updated: 'Edited', archived: 'Archived', restored: 'Restored', purged: 'Deleted for good',
  checked_out: 'Checked out', checked_in: 'Checked in', placed: 'Placed in a project', unassigned: 'Unassigned from a project', removed: 'Removed from a project',
};

function fmtVal(v) {
  if (v === null || v === undefined || v === '') return '\u2014';
  if (Array.isArray(v)) return v.join(', ');
  if (typeof v === 'object') return JSON.stringify(v);
  return str(v);
}

// History events (newest first, GET …/history) → [{at, by, action, text, detail}] for the item dialog.
export function historyLines(events) {
  return list(events).map(function (e) {
    let text = ACTION_TEXT[e.action] || str(e.action);
    if (e.action === 'checked_out') text += ' to ' + str(e.to) + (e.due ? ', due ' + str(e.due) : '');
    else if (e.action === 'checked_in' && e.to) text += ' from ' + str(e.to);
    else if (e.action === 'placed' || e.action === 'unassigned' || e.action === 'removed') {
      const where = e.hidden ? 'a project you can\u2019t see' : (str(e.project) + (e.device ? ' \u00b7 ' + str(e.device) : ''));
      text = (e.action === 'placed' ? 'Placed' : e.action === 'removed' ? 'Removed' : 'Unassigned') + (e.count > 1 ? ' ' + e.count + ' units' : '') + (e.action === 'placed' ? ' in ' : ' from ') + where;
    }
    const changes = e.changes && typeof e.changes === 'object' ? e.changes : {};
    const detail = Object.keys(changes).sort().map(function (k) {
      const c = Array.isArray(changes[k]) ? changes[k] : [null, changes[k]];
      return k.replace(/^(specs|fields)\./, '') + ': ' + fmtVal(c[0]) + ' \u2192 ' + fmtVal(c[1]);
    });
    if (e.note) detail.push('Note: ' + str(e.note));
    return { at: str(e.at), by: str(e.by), action: str(e.action), text: text, detail: detail.join('; '), hidden: !!e.hidden };
  });
}

// Custom-field editor rows [[key, value]] → the `fields` object the server stores (same rules as
// device.inventory.fields: keys trimmed to 40 chars, values to 500, empty keys dropped, ≤ 32 keys;
// a repeated key keeps the last value). {} clears every field.
export const FIELD_LIMITS = { keys: 32, key: 40, value: 500 };
export function fieldsFromRows(rows) {
  const out = {};
  let n = 0;
  list(rows).forEach(function (r) {
    const k = str(r && r[0]).trim().slice(0, FIELD_LIMITS.key);
    if (!k) return;
    if (!Object.prototype.hasOwnProperty.call(out, k)) {
      if (n >= FIELD_LIMITS.keys) return;
      n += 1;
    }
    out[k] = str(r[1]).slice(0, FIELD_LIMITS.value);
  });
  return out;
}

export function rowsFromFields(fields) {
  const f = fields && typeof fields === 'object' ? fields : {};
  return Object.keys(f).sort().map(function (k) { return [k, str(f[k])]; });
}

export function shelfHash(project, itemId) {
  return '#/' + encodeURIComponent(project || '') + '/*/shelf' + (itemId ? '/' + encodeURIComponent(itemId) : '');
}

export function deviceHash(project, deviceId) {
  return '#/' + encodeURIComponent(project || '') + '//devices/' + encodeURIComponent(deviceId || '');
}
