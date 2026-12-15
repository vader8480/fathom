// Pure helpers for the equipment shelf (SPEC §6.17, FR-SHELF): table rows, availability text,
// placement checks, location trees and item form payloads. No DOM; imports in Node.

export const SHELF_STATUSES = ['free', 'in-use', 'over', 'double', 'archived'];
const RANK = { viewer: 0, editor: 1, admin: 2 };
const TEXT_KEYS = ['name', 'kind', 'manufacturer', 'model', 'template', 'serial', 'asset_tag', 'condition', 'location', 'vendor', 'currency', 'purchase_date', 'notes'];

function str(v) { return v === undefined || v === null ? '' : String(v); }
function list(v) { return Array.isArray(v) ? v : []; }
function int(v, d) { const n = parseInt(v, 10); return isFinite(n) ? n : d; }

export function roleAtLeast(role, need) {
  return (RANK[role] !== undefined ? RANK[role] : -1) >= RANK[need];
}

export function isSerialized(item) {
  return !!(str(item && item.serial).trim() || str(item && item.asset_tag).trim());
}

function alloc(item) {
  const a = (item && item.allocation) || {};
  const qty = int(a.quantity !== undefined ? a.quantity : item && item.quantity, 1);
  const allocated = int(a.allocated, 0);
  const installed = int(a.installed, 0);
  return {
    quantity: qty, allocated: allocated, installed: installed, reserved: a.reserved !== undefined ? int(a.reserved, 0) : allocated - installed, available: a.available !== undefined ? int(a.available, qty - allocated) : qty - allocated,
    draft: int(a.draft, 0), hidden: int(a.hidden, 0), conflict: str(a.conflict), deployments: list(a.deployments),
  };
}

// 'archived' | 'double' | 'over' | 'in-use' | 'free'
export function shelfStatus(item) {
  if (item && item.archived) return 'archived';
  const a = alloc(item);
  if (a.conflict === 'double_booked') return 'double';
  if (a.conflict === 'over_allocated') return 'over';
  return a.allocated > 0 ? 'in-use' : 'free';
}

export const STATUS_LABELS = { free: 'Free', 'in-use': 'Assigned', over: '\u26A0 Over-allocated', double: '\u26A0 Double-booked', archived: 'Archived' };

// "3 of 10 free", "None free (2 over)", "Free", "Installed", "Reserved".
export function availabilityText(item) {
  const a = alloc(item);
  if (isSerialized(item) && a.quantity === 1) {
    if (a.conflict === 'double_booked') return 'Double-booked on ' + a.allocated + ' placements';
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

export function shelfRows(items) {
  return list(items).map(function (it) {
    const a = alloc(it);
    const st = shelfStatus(it);
    return {
      id: str(it.id), name: str(it.name) || str(it.id), kind: str(it.kind) || 'other',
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
    const hay = [it.id, it.name, it.manufacturer, it.model, it.serial, it.asset_tag, it.location_path, it.kind].map(str).join(' ').toLowerCase();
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
  if (mode === 'draft') return { level: 'ok', force: false, text: 'This project is a draft: nothing placed here counts against the shelf.' };
  const a = alloc(item);
  if (n > a.available) {
    const free = Math.max(0, a.available);
    const text = isSerialized(item)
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
  return out;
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
