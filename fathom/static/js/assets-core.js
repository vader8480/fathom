// Pure core of the asset inventory page (/assets, SPEC §6.18): hash routes,
// DataTable state → GET /api/v2/shelf/items parameters, dashboard tiles, labels
// and the edit form's patch. No DOM; imports in Node.
//
//   #/<view>[/<id>[/<tab>]][?<query>]    view: dashboard | assets | kits | audits | contracts | locations | stock | people | catalog | me | scan | import

import { fits as rackCoreFits } from './rack-core.js';

export const VIEWS = [
  { key: 'dashboard', label: 'Dashboard' },
  { key: 'assets', label: 'Assets' },
  { key: 'kits', label: 'Kits' },
  { key: 'audits', label: 'Audits' },
  { key: 'contracts', label: 'Contracts' },
  { key: 'locations', label: 'Locations' },
  { key: 'stock', label: 'Stock' },
  { key: 'people', label: 'People' },
  { key: 'catalog', label: 'Catalog' },
  { key: 'me', label: 'My items' },
  { key: 'scan', label: 'Scan' },
  { key: 'import', label: 'Import', cap: 'edit' },
];
export const DEFAULT_VIEW = 'dashboard';
export const ASSET_TABS = [{ key: 'overview', label: 'Overview' }, { key: 'contents', label: 'Contents', kit: true },
  { key: 'maintenance', label: 'Maintenance' }, { key: 'files', label: 'Files' }, { key: 'history', label: 'History' }];

// The asset page's tabs for this item (Contents only on kits).
export function assetTabs(item) {
  const kit = !!(item && item.is_kit);
  return ASSET_TABS.filter(function (t) { return !t.kit || kit; });
}

function own(o, k) { return !!o && Object.prototype.hasOwnProperty.call(o, k); }
function str(v) { return v === undefined || v === null ? '' : String(v); }
function list(v) { return Array.isArray(v) ? v : []; }
function dec(p) { try { return decodeURIComponent(p); } catch (e) { return p; } }

export function parseHash(hash) {
  let s = str(hash).replace(/^#?\/?/, '');
  let qs = '';
  const qi = s.indexOf('?');
  if (qi >= 0) { qs = s.slice(qi + 1); s = s.slice(0, qi); }
  const parts = s ? s.split('/').map(dec) : [];
  let view = parts[0] || DEFAULT_VIEW;
  if (!VIEWS.some(function (v) { return v.key === view; })) view = DEFAULT_VIEW;
  const route = { view: view, id: '', tab: '', query: {} };
  if (view === 'assets') {
    route.id = /^it-[a-z0-9]{8}$/.test(parts[1] || '') ? parts[1] : '';
    if (route.id) route.tab = ASSET_TABS.some(function (t) { return t.key === parts[2]; }) ? parts[2] : 'overview';
  }
  if (view === 'stock') route.id = /^sk-[a-z0-9]{8}$/.test(parts[1] || '') ? parts[1] : '';
  if (view === 'audits') route.id = /^au-[a-z0-9]{8}$/.test(parts[1] || '') ? parts[1] : '';
  if (view === 'contracts') route.id = /^(ct|li)-[a-z0-9]{8}$/.test(parts[1] || '') ? parts[1] : '';
  if (view === 'locations') route.id = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(parts[1] || '') ? parts[1] : '';
  if (view === 'scan') route.id = /^(it|sk)-[a-z0-9]{8}$/.test(parts[1] || '') ? parts[1] : '';
  if (qs) {
    new URLSearchParams(qs).forEach(function (v, k) {
      if (k !== '__proto__' && !own(route.query, k)) route.query[k] = v;
    });
  }
  return route;
}

export function buildHash(route) {
  const r = route || {};
  const segs = [encodeURIComponent(str(r.view) || DEFAULT_VIEW)];
  if (r.view === 'assets' && r.id) {
    segs.push(encodeURIComponent(r.id));
    if (r.tab && r.tab !== 'overview') segs.push(encodeURIComponent(r.tab));
  }
  if ((r.view === 'stock' || r.view === 'scan' || r.view === 'audits' || r.view === 'contracts' || r.view === 'locations') && r.id) segs.push(encodeURIComponent(r.id));
  let s = '#/' + segs.join('/');
  const q = [];
  Object.keys(r.query || {}).forEach(function (k) {
    const v = r.query[k];
    if (v === undefined || v === null || v === '') return;
    q.push(encodeURIComponent(k) + '=' + encodeURIComponent(String(v)).replace(/%7C/g, '|'));
  });
  if (q.length) s += '?' + q.join('&');
  return s;
}

// Column key → server sort key; columns not listed here are not sortable.
export const SORTS = {
  asset_tag: 'asset_tag', name: 'name', category: 'category', manufacturer: 'manufacturer', model: 'model', serial: 'serial',
  location: 'location', status: 'status', condition: 'condition', cost: 'cost', updated: 'updated', warranty_until: 'warranty_until',
};
export const FILTERS = ['category', 'location', 'status', 'condition', 'department', 'manufacturer'];

// DataTable state → query parameters of GET /api/v2/shelf/items.
export function itemsQuery(state, extra) {
  const s = state || {};
  const out = {};
  const q = str(s.q).trim();
  if (q) out.q = q;
  if (s.sort && own(SORTS, s.sort.col)) out.sort = (s.sort.dir < 0 ? '-' : '') + SORTS[s.sort.col];
  Object.keys(s.filters || {}).forEach(function (k) {
    const vals = (s.filters[k] || []).filter(function (v) { return v !== ''; });
    if (FILTERS.indexOf(k) >= 0 && vals.length) out['f.' + k] = vals.join('|');
  });
  out.page = Math.max(1, parseInt(s.page, 10) || 1);
  out.size = Math.max(1, parseInt(s.pageSize, 10) || 50);
  Object.keys(extra || {}).forEach(function (k) { if (extra[k] !== '' && extra[k] != null) out[k] = String(extra[k]); });
  return out;
}

// Dashboard tiles: count key, label, the asset list filter it opens, and whether
// a non-zero count needs attention.
export const TILES = [
  { key: 'assets', label: 'Assets', query: {} },
  { key: 'checked_out', label: 'Checked out', query: { 'f.status': 'checked_out' } },
  { key: 'overdue', label: 'Overdue', query: { 'f.status': 'overdue' }, warn: true },
  { key: 'in_repair', label: 'In repair', query: { 'f.status': 'in_repair' }, lifecycle: true },
  { key: 'damaged', label: 'Damaged', query: { 'f.condition': 'broken' }, warn: true },
  { key: 'lost', label: 'Missing', query: { 'f.status': 'lost' }, lifecycle: true, warn: true },
  { key: 'disposal_requested', label: 'Disposal requests', query: { 'f.status': 'disposal_requested' }, warn: true },
  { key: 'warranty_expiring', label: 'Warranty ends in 90 days', query: { 'f.status': 'warranty_expiring', sort: 'warranty_until' } },
  { key: 'low_stock', label: 'Low stock', view: 'stock', query: { low: '1' }, warn: true },
  { key: 'not_audited', label: 'Not audited recently', query: { 'f.status': 'not_audited' } },
  { key: 'eol_soon', label: 'End of life in 12 months', query: { 'f.status': 'eol_soon' } },
  { key: 'contracts_expiring', label: 'Contracts ending in 90 days', view: 'contracts', query: { within: '90' }, windows: 'contracts' },
  { key: 'licenses_expiring', label: 'Licences ending in 90 days', view: 'contracts', query: { kind: 'licenses', within: '90' }, windows: 'licenses' },
];

// "1 in 30 days · 2 in 60" under a 90-day expiry tile, from the dashboard's ``expiring`` windows.
export function windowsLine(w) {
  if (!w) return '';
  return (Number(w['30']) || 0) + ' in 30 days \u00B7 ' + (Number(w['60']) || 0) + ' in 60';
}

export function tiles(dash) {
  const d = dash || {};
  const counts = d.counts || {};
  const lcs = d.lifecycles || {};
  return TILES.map(function (t) {
    const n = Number(t.lifecycle ? lcs[t.key] : counts[t.key]) || 0;
    const out = { key: t.key, label: t.label, n: n, warn: !!t.warn && n > 0, href: buildHash({ view: t.view || 'assets', query: t.query }) };
    if (t.windows) out.sub = windowsLine((d.expiring || {})[t.windows]);
    return out;
  });
}

export const STATUS_EXTRA = [
  { id: 'checked_out', label: 'Checked out' },
  { id: 'overdue', label: 'Overdue' },
  { id: 'disposal_requested', label: 'Disposal requested' },
  { id: 'warranty_expiring', label: 'Warranty ending' },
  { id: 'not_audited', label: 'Not audited recently' },
  { id: 'eol_soon', label: 'End of life soon' },
];

// Status filter choices: check-out states first, then the lifecycle picklist.
export function statusOptions(lifecycles) {
  return STATUS_EXTRA.concat((lifecycles || []).filter(function (l) { return !l.retired; }))
    .map(function (l) { return { value: l.id, label: l.label }; });
}

export function labelMap(list, idKey, labelKey) {
  const m = {};
  (list || []).forEach(function (x) { if (x && x[idKey || 'id'] != null) m[x[idKey || 'id']] = str(x[labelKey || 'label'] || x[idKey || 'id']); });
  return m;
}

export function isOverdue(item, today) {
  const due = str(item && item.assignment && item.assignment.due);
  return !!due && due < str(today);
}

// {text, tone} for the status chip: tone is out | warn | ok | muted | ''.
export function statusOf(item, lifecycleLabels, today) {
  const it = item || {};
  if (it.assignment) {
    const late = isOverdue(it, today);
    return { text: (late ? 'Overdue: ' : 'Out: ') + str(it.assignment.to), tone: late ? 'warn' : 'out' };
  }
  if (it.disposal && it.disposal.state === 'requested') return { text: 'Disposal requested', tone: 'warn' };
  const lc = str(it.lifecycle) || 'in_stock';
  const text = (lifecycleLabels && lifecycleLabels[lc]) || lc;
  if (lc === 'in_stock') return { text: text, tone: 'ok' };
  if (lc === 'in_repair' || lc === 'lost') return { text: text, tone: 'warn' };
  if (lc === 'retired' || lc === 'disposed') return { text: text, tone: 'muted' };
  return { text: text, tone: '' };
}

export function money(v, currency) {
  if (typeof v !== 'number' || !isFinite(v)) return '';
  try {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency: currency || 'USD' }).format(v);
  } catch (e) {
    return v.toFixed(2) + ' ' + str(currency);
  }
}

// Fields of the asset form, in order. `cap` hides the field without that
// inventory capability; `kind` picks the control.
export const FORM_FIELDS = [
  { key: 'name', label: 'Name', kind: 'text', required: true },
  { key: 'category', label: 'Category', kind: 'category' },
  { key: 'manufacturer', label: 'Manufacturer', kind: 'text' },
  { key: 'model', label: 'Model', kind: 'text' },
  { key: 'serial', label: 'Serial number', kind: 'text' },
  { key: 'asset_tag', label: 'Asset tag', kind: 'text', hint: 'Left empty, a single unit gets the next tag for its category.' },
  { key: 'quantity', label: 'Quantity', kind: 'int' },
  { key: 'location', label: 'Location', kind: 'location' },
  { key: 'department', label: 'Department', kind: 'department' },
  { key: 'condition', label: 'Condition', kind: 'condition' },
  { key: 'lifecycle', label: 'Lifecycle', kind: 'lifecycle' },
  { key: 'owner', label: 'Owner', kind: 'text' },
  { key: 'purchase_date', label: 'Purchase date', kind: 'date' },
  { key: 'in_service_date', label: 'In service', kind: 'date' },
  { key: 'warranty_until', label: 'Warranty until', kind: 'date' },
  { key: 'eol_date', label: 'End of life', kind: 'date' },
  { key: 'cost', label: 'Cost', kind: 'money', cap: 'financial' },
  { key: 'replacement_cost', label: 'Replacement cost', kind: 'money', cap: 'financial' },
  { key: 'vendor', label: 'Vendor', kind: 'text', cap: 'financial' },
  { key: 'po', label: 'PO', kind: 'text', cap: 'financial' },
  { key: 'invoice', label: 'Invoice', kind: 'text', cap: 'financial' },
  { key: 'notes', label: 'Notes', kind: 'textarea' },
];

export function formFields(caps) {
  const c = caps || [];
  return FORM_FIELDS.filter(function (f) { return !f.cap || c.indexOf(f.cap) >= 0; });
}

// Form values (strings) → the value the API takes: '' clears to null, numbers parse.
export function fieldValue(field, raw) {
  const s = str(raw).trim();
  if (field.kind === 'int' || field.kind === 'money') {
    if (s === '') return null;
    const n = Number(s.replace(/[$,\s]/g, ''));
    if (!isFinite(n)) return undefined;
    return field.kind === 'int' ? Math.round(n) : n;
  }
  return s === '' ? null : s;
}

// Values changed against `item` as a PATCH body (null clears a field); for a new
// asset (no item) only the filled-in fields. {error: field} when a value is invalid.
export function formPatch(fields, values, item) {
  const out = {};
  for (let i = 0; i < fields.length; i++) {
    const f = fields[i];
    if (!own(values, f.key)) continue;
    const v = fieldValue(f, values[f.key]);
    if (v === undefined) return { error: f.key };
    if (f.required && v === null) return { error: f.key };
    const before = item && own(item, f.key) ? item[f.key] : null;
    if (!item) { if (v !== null) out[f.key] = v; continue; }
    if (f.kind === 'category' && v === null) continue;
    if (f.kind === 'lifecycle' && v === 'in_stock' && !before) continue;
    if ((before === null || before === undefined || before === '') && v === null) continue;
    if (String(before) !== String(v)) out[f.key] = v;
  }
  return { patch: out };
}

const ACTIONS = {
  created: 'Added', updated: 'Edited', moved: 'Moved', archived: 'Archived', restored: 'Restored', checked_out: 'Checked out',
  checked_in: 'Checked in', placed: 'Placed in a project', removed: 'Removed from a project', disposal_requested: 'Disposal requested',
  disposal_approved: 'Disposal approved', disposal_rejected: 'Disposal rejected', damage_reported: 'Damage reported', purged: 'Deleted',
  audited: 'Audited', marked_missing: 'Marked missing in an audit',
  kit_changed: 'Kit contents changed', kit_returned: 'Kit returned with gaps',
  maintenance_logged: 'Maintenance logged', maintenance_corrected: 'Maintenance corrected', maintenance_voided: 'Maintenance voided',
};

// One history line: {when, title, detail}.
export function eventLine(ev, labels) {
  const e = ev || {};
  const parts = [];
  if (e.via === 'import') parts.push('imported');
  if (e.to) parts.push('to ' + e.to);
  if (e.due) parts.push('due ' + e.due);
  if (e.project) parts.push(e.project);
  if (e.method) parts.push(e.method);
  if (e.changes && typeof e.changes === 'object') {
    Object.keys(e.changes).forEach(function (k) {
      const pair = e.changes[k] || [];
      const name = (labels && labels[k]) || k.replace(/_/g, ' ');
      parts.push(name + ': ' + (pair[0] == null || pair[0] === '' ? '\u2014' : str(pair[0])) + ' \u2192 ' + (pair[1] == null || pair[1] === '' ? '\u2014' : str(pair[1])));
    });
  }
  if (e.key_changed) parts.push('licence key changed');
  if (e.note) parts.push('\u201C' + e.note + '\u201D');
  return {
    when: str(e.at).replace('T', ' ').slice(0, 16),
    title: (ACTIONS[e.action] || str(e.action).replace(/_/g, ' ')) + (e.by ? ' by ' + e.by : ''),
    detail: parts.join(' \u00B7 '),
  };
}

// Which item actions the caller may take, by inventory capability and state.
export function itemActions(item, caps) {
  const it = item || {};
  const c = caps || [];
  const has = function (k) { return c.indexOf(k) >= 0; };
  const single = (Number(it.quantity) || 1) === 1;
  const live = !it.archived;
  const lc = str(it.lifecycle) || 'in_stock';
  const pending = !!(it.disposal && it.disposal.state === 'requested');
  const gone = lc === 'disposed' || lc === 'retired' || lc === 'lost';
  const withKit = !!(it.kit_of && it.kit_of.out && (!it.assignment || it.assignment.kit));
  return {
    edit: has('edit') && live,
    move: has('edit') && live && !it.kit,
    checkout: has('circulate') && live && single && !it.assignment && !gone && lc !== 'in_repair' && lc !== 'on_order' && !withKit,
    checkin: has('circulate') && !!it.assignment && !withKit,
    damage: has('circulate') && live && it.condition !== 'broken',
    repair: has('edit') && live && (lc === 'in_repair' || it.condition === 'broken'),
    dispose: has('edit') && live && !pending && lc !== 'disposed' && !it.assignment,
    decide: has('manage') && pending,
    clone: has('edit') && live,
    archive: has('edit') && live && !it.assignment,
    restore: has('edit') && !!it.archived,
  };
}

// Documents and photos (FR-AIM-15). Invoices and receipts need the financial
// permission; anyone who may circulate may add a damage photo to an asset.
export const FILE_KINDS = [
  { value: 'photo', label: 'Photo' }, { value: 'manual', label: 'Manual' }, { value: 'invoice', label: 'Invoice' },
  { value: 'receipt', label: 'Receipt' }, { value: 'warranty', label: 'Warranty' }, { value: 'damage', label: 'Damage photo' },
  { value: 'document', label: 'Document' }, { value: 'other', label: 'Other' },
];
export const FILE_ACCEPT = '.png,.jpg,.jpeg,.gif,.webp,.heic,.pdf,.txt,.csv,.md,.xlsx,.xls,.docx,.doc,.pptx,.zip';
const FINANCIAL_KINDS = ['invoice', 'receipt'];
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];

export function uploadKinds(caps, entity) {
  const c = caps || [];
  const has = function (k) { return c.indexOf(k) >= 0; };
  return FILE_KINDS.filter(function (k) {
    if (k.value === 'damage') return entity === 'items' && (has('circulate') || has('edit'));
    if (!has('edit')) return false;
    return FINANCIAL_KINDS.indexOf(k.value) < 0 || has('financial');
  });
}

export function fileSize(n) {
  const b = Number(n) || 0;
  if (b < 1024) return b + ' B';
  if (b < 1024 * 1024) return Math.round(b / 102.4) / 10 + ' KB';
  return Math.round(b / (1024 * 102.4)) / 10 + ' MB';
}

export function isImage(file) { return !!file && IMAGE_TYPES.indexOf(file.mime) >= 0; }

// Stock (FR-AIM-40..45). Transaction types in the order the stock page offers them.
export const TX_TYPES = [
  { value: 'receive', label: 'Receive', verb: 'Received' },
  { value: 'issue', label: 'Issue', verb: 'Issued' },
  { value: 'transfer', label: 'Transfer', verb: 'Transferred' },
  { value: 'adjust', label: 'Count / adjust', verb: 'Adjusted' },
  { value: 'write_off', label: 'Write off', verb: 'Written off' },
];

export function qty(n, uom) {
  const v = Number(n) || 0;
  const t = String(Math.round(v * 1000) / 1000);
  return uom && uom !== 'each' ? t + ' ' + uom : t;
}

// Signed change per location of one ledger line (a reversal flips the signs).
export function txEffects(tx) {
  const t = tx || {};
  const q = Number(t.qty) || 0;
  let out;
  if (t.type === 'receive') out = [[t.to, q]];
  else if (t.type === 'issue' || t.type === 'write_off') out = [[t.from, -q]];
  else if (t.type === 'transfer') out = [[t.from, -q], [t.to, q]];
  else out = [[t.location, Number(t.delta) || 0]];
  return t.reverses ? out.map(function (e) { return [e[0], -e[1]]; }) : out;
}

// One ledger row for the table: {when, what, change, where, detail}.
export function txLine(tx, locLabels, uom) {
  const t = tx || {};
  const L = function (id) { return (locLabels && locLabels[id]) || str(id); };
  const type = TX_TYPES.filter(function (x) { return x.value === t.type; })[0];
  const eff = txEffects(t);
  const net = eff.reduce(function (a, e) { return a + e[1]; }, 0);
  const where = t.type === 'transfer' ? L(t.from) + ' \u2192 ' + L(t.to) : L(eff[0] && eff[0][0]);
  const parts = [];
  if (t.issued_to && (t.issued_to.text || t.issued_to.person)) parts.push('to ' + (t.issued_to.text || t.issued_to.person));
  if (t.counted != null) parts.push('counted ' + qty(t.counted, uom));
  if (t.ref && t.ref.po) parts.push('PO ' + t.ref.po);
  if (t.ref && t.ref.event) parts.push(t.ref.event);
  if (t.unit_cost != null) parts.push('@ ' + t.unit_cost);
  if (t.reason) parts.push('\u201C' + t.reason + '\u201D');
  if (t.reversed_by) parts.push('reversed');
  const sign = t.type === 'transfer' && !t.reverses ? '' : net > 0 ? '+' : '';
  return {
    id: t.id,
    when: str(t.at).replace('T', ' ').slice(0, 16),
    what: (t.reverses ? 'Reversed: ' : '') + (type ? type.verb : str(t.type)) + (t.by ? ' by ' + t.by : ''),
    change: t.type === 'transfer' ? qty(Number(t.qty) || 0, uom) : sign + qty(net, uom),
    where: where,
    detail: parts.join(' \u00B7 '),
    reversible: !t.reverses && !t.reversed_by,
  };
}

// Stock rows → the low filter of the stock list (?low=1).
export function lowOnly(rows, on) {
  return on ? (rows || []).filter(function (s) { return s && s.low; }) : (rows || []);
}

// Check-out (FR-AIM-30..33). The recent-people list (fathom.ui.assets.recent-people) keeps the
// last six borrowers picked, newest first, as {id, name}.
export const RECENT_PEOPLE_KEY = 'fathom.ui.assets.recent-people';
export const RECENT_PEOPLE_MAX = 6;

export function addRecent(recent, person) {
  const p = person || {};
  if (!p.id) return (recent || []).slice(0, RECENT_PEOPLE_MAX);
  const rest = (recent || []).filter(function (r) { return r && r.id && r.id !== p.id; });
  return [{ id: p.id, name: str(p.name) }].concat(rest).slice(0, RECENT_PEOPLE_MAX);
}

// The live person whose name is exactly `name` (case-insensitive), else null.
export function matchPerson(people, name) {
  const n = str(name).trim().toLowerCase();
  if (!n) return null;
  return (people || []).filter(function (p) { return p && !p.archived && str(p.name).toLowerCase() === n; })[0] || null;
}

// The check-out body for what the borrower field holds: a matching person record, else free text.
export function checkoutBody(people, name, due, note) {
  const p = matchPerson(people, name);
  const body = p ? { person: p.id } : { to: str(name).trim() };
  body.due = str(due);
  if (str(note).trim()) body.note = str(note).trim();
  return body;
}

export function addDays(day, n) {
  const d = new Date(str(day) + 'T00:00:00Z');
  if (isNaN(d.getTime())) return '';
  d.setUTCDate(d.getUTCDate() + (Number(n) || 0));
  return d.toISOString().slice(0, 10);
}

// Labels and scanning (FR-AIM-90, 91). A scan is whatever a handheld scanner
// typed, a camera read or a person entered: a tag, serial, SKU, id or a full
// …/t/<code> label URL.
export function codeFromScan(text) {
  let t = str(text).trim();
  const i = t.lastIndexOf('/t/');
  if (i >= 0) {
    t = t.slice(i + 3).split(/[?#]/)[0];
    try { t = decodeURIComponent(t); } catch (e) { /* keep it raw */ }
  }
  return t.trim().slice(0, 128);
}

export const LABEL_PREFS_KEY = 'fathom.ui.assets.labels';

// The labels download URL (relative to the app root) for item and stock ids.
export function labelsUrl(o) {
  const x = o || {};
  const q = [];
  if ((x.items || []).length) q.push('items=' + x.items.map(encodeURIComponent).join(','));
  if ((x.stock || []).length) q.push('stock=' + x.stock.map(encodeURIComponent).join(','));
  if (x.preset) q.push('preset=' + encodeURIComponent(x.preset));
  if (x.format && x.format !== 'pdf') q.push('format=' + encodeURIComponent(x.format));
  if (x.code128) q.push('code128=1');
  if (Number(x.skip) > 0) q.push('skip=' + Math.floor(Number(x.skip)));
  if (str(x.extra).trim()) q.push('extra=' + encodeURIComponent(str(x.extra).trim().slice(0, 60)));
  return 'api/v2/shelf/labels?' + q.join('&');
}

// Which quick actions the scan screen offers for an item, biggest first.
export function quickActions(item, caps) {
  const a = itemActions(item, caps);
  const out = [];
  if (a.checkout) out.push('checkout');
  if (a.checkin) out.push('checkin');
  if (a.damage) out.push('damage');
  return out;
}

// Import and export (FR-AIM-82, 83).
export const IMPORT_ENTITIES = [
  { value: 'assets', label: 'Assets' }, { value: 'stock', label: 'Stock items' },
  { value: 'locations', label: 'Locations' }, { value: 'models', label: 'Library models' },
];
export const IMPORT_MODES = [
  { value: 'upsert', label: 'Update it (add the rest)' },
  { value: 'create', label: 'Skip it (only add new)' },
  { value: 'update', label: 'Update it (add nothing)' },
];
export const IMPORT_RESULTS = { create: 'New', update: 'Update', skip: 'Unchanged', error: 'Problem' };

// The column → field mapping to send: unmapped columns and duplicate fields are
// dropped (the first column naming a field keeps it).
export function importMapping(picks) {
  const out = {};
  const used = {};
  Object.keys(picks || {}).sort(function (a, b) { return Number(a) - Number(b); }).forEach(function (col) {
    const key = picks[col];
    if (!key || used[key]) return;
    used[key] = true;
    out[col] = key;
  });
  return out;
}

// One line about a preview or apply: "12 new · 3 updates · 40 unchanged · 2 problems".
export function importSummary(counts) {
  const c = counts || {};
  const part = function (n, one, many) { return n ? n + ' ' + (n === 1 ? one : many) : ''; };
  return [part(c.create, 'new', 'new'), part(c.update, 'update', 'updates'), part(c.skip, 'unchanged', 'unchanged'),
    part(c.error, 'problem', 'problems')].filter(Boolean).join(' \u00B7 ') || 'No rows';
}

export function importDetail(row) {
  const r = row || {};
  const msgs = (r.messages || []).map(function (m) { return m.field ? m.field + ': ' + m.message : m.message; });
  if (msgs.length) return msgs.join('; ');
  return (r.changes || []).length ? 'Changes ' + r.changes.join(', ').replace(/_/g, ' ') : '';
}

// The export download path (relative to the app root) for a list's query; paging is dropped.
export function exportUrl(entity, ext, query) {
  const q = Object.assign({}, query || {});
  delete q.page;
  delete q.size;
  const keys = Object.keys(q).filter(function (k) { return q[k] !== '' && q[k] != null; }).sort();
  return 'api/v2/shelf/export/' + entity + '.' + ext + (keys.length ? '?' + keys.map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(q[k]); }).join('&') : '');
}

// Catalog administration and create-from-model (FR-AIM-01, 08).
export const FIELD_TYPES = [
  { value: 'text', label: 'Text' }, { value: 'int', label: 'Whole number' }, { value: 'number', label: 'Number' },
  { value: 'bool', label: 'Yes / no' }, { value: 'date', label: 'Date' }, { value: 'select', label: 'One of a list' },
  { value: 'multi_select', label: 'Several of a list' }, { value: 'ip', label: 'IP address' }, { value: 'mac', label: 'MAC address' },
];

// A key the catalog accepts (lower-case letters, digits, _; starts with a letter) from a label.
export function slugKey(label, max) {
  let s = str(label).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  if (s && !/^[a-z]/.test(s)) s = 'f_' + s;
  return s.slice(0, max || 40).replace(/_+$/, '');
}

// The POST / PATCH body for a category form; {error} names what to fix. `cur` is the category being
// edited (its id, parent and existing field keys stay).
export function categoryBody(values, cur) {
  const v = values || {};
  const label = str(v.label).trim();
  if (!label) return { error: 'Give the category a name.' };
  const prefix = str(v.tag_prefix).trim().toUpperCase();
  if (prefix && !/^[A-Z]{2,4}$/.test(prefix)) return { error: 'A tag prefix is 2 to 4 letters.' };
  const fields = [];
  const keys = {};
  const rows = v.fields || [];
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i] || {};
    const flabel = str(r.label).trim();
    if (!flabel && !r.key) continue;
    const key = r.key || slugKey(flabel, 40);
    if (!key) return { error: 'Field ' + (i + 1) + ' needs a name with letters or digits.' };
    if (keys[key]) return { error: 'Two fields are called \u201C' + flabel + '\u201D.' };
    keys[key] = true;
    const f = { key: key, label: flabel || key, type: r.type || 'text' };
    if (f.type === 'select' || f.type === 'multi_select') {
      const opts = str(r.options).split(',').map(function (o) { return o.trim(); }).filter(Boolean);
      if (!opts.length) return { error: '\u201C' + f.label + '\u201D needs its choices, separated by commas.' };
      f.options = opts;
    }
    const unit = str(r.unit).trim();
    if (unit) f.unit = unit;
    if (r.retired) f.retired = true;
    fields.push(f);
  }
  const body = { label: label, tag_prefix: prefix, fields: fields };
  if (v.tracking !== undefined) body.tracking = v.tracking || '';
  if (!cur) {
    body.id = slugKey(v.id || label, 32);
    if (body.id.length < 2) return { error: 'Give the category a longer name.' };
    body.parent = str(v.parent);
  }
  return { body: body };
}

// Library templates as picker choices: "Manufacturer Model", made unique with the id when two read alike.
export function modelChoices(templates) {
  const rows = (templates || []).filter(function (t) { return t && t.id; }).map(function (t) {
    return { id: t.id, label: [t.manufacturer, t.model].filter(Boolean).join(' ') || t.name || t.id };
  });
  const seen = {};
  rows.forEach(function (r) { seen[r.label] = (seen[r.label] || 0) + 1; });
  rows.forEach(function (r) { if (seen[r.label] > 1) r.label += ' (' + r.id + ')'; });
  return rows.sort(function (a, b) { return a.label.localeCompare(b.label); });
}

export const PICKLIST_NAMES = [
  { key: 'lifecycle', label: 'Status (lifecycle)' }, { key: 'condition', label: 'Condition' },
  { key: 'funding_source', label: 'Funding source' }, { key: 'disposal_method', label: 'Disposal method' },
  { key: 'maintenance_type', label: 'Maintenance type' }, { key: 'unit_of_measure', label: 'Unit of measure' },
];

// The PUT body for a picklist editor. `cur` is the stored list ({values, extensible}); `rows` are the
// editor's rows ({id, label, retired}, id empty for a new value). Stored ids are kept (values are
// retired, never removed); a new value's id comes from its label.
export function picklistBody(cur, rows) {
  const stored = (cur && cur.values) || [];
  const out = [];
  const ids = {};
  stored.forEach(function (v) { ids[v.id] = true; });
  for (let i = 0; i < (rows || []).length; i++) {
    const r = rows[i] || {};
    const label = str(r.label).trim();
    let id = str(r.id);
    if (!id) {
      if (!label) continue;
      if (!(cur && cur.extensible)) return { error: 'This list has fixed values; you can only rename them.' };
      id = slugKey(label, 32).replace(/^f_/, 'v_');
      if (!id) return { error: '\u201C' + label + '\u201D needs letters or digits.' };
      if (ids[id]) return { error: 'There is already a value like \u201C' + label + '\u201D.' };
      ids[id] = true;
    } else if (!label) {
      return { error: 'Every value needs a label.' };
    }
    const ent = { id: id, label: label };
    if (r.retired) ent.retired = true;
    out.push(ent);
  }
  const kept = {};
  out.forEach(function (v) { kept[v.id] = true; });
  const lost = stored.filter(function (v) { return !kept[v.id]; });
  if (lost.length) return { error: 'Values cannot be removed; retire them instead.' };
  if (!out.some(function (v) { return !v.retired; })) return { error: 'Keep at least one value in use.' };
  return { body: { values: out } };
}

function intIn(v, lo, hi) {
  const s = str(v).trim();
  if (!/^\d+$/.test(s)) return null;
  const n = Number(s);
  return n >= lo && n <= hi ? n : null;
}

// PATCH body with only the changed settings; {error} names the field to fix.
export function settingsPatch(cur, form) {
  const c = cur || {};
  const ct = c.tags || {};
  const f = form || {};
  const patch = {};
  const tags = {};
  const pad = intIn(f.pad, 3, 8);
  if (pad === null) return { error: 'Tag digits must be 3 to 8.', field: 'pad' };
  if (pad !== ct.pad) tags.pad = pad;
  const sep = str(f.separator);
  if (['-', '.', ''].indexOf(sep) < 0) return { error: 'Pick a tag separator.', field: 'separator' };
  if (sep !== ct.separator) tags.separator = sep;
  if (!!f.auto !== !!ct.auto) tags.auto = !!f.auto;
  if (Object.keys(tags).length) patch.tags = tags;
  const th = str(f.serialize_threshold).trim();
  if (!/^\d+(\.\d+)?$/.test(th)) return { error: 'The tracking threshold is an amount of 0 or more.', field: 'serialize_threshold' };
  if (Number(th) !== c.serialize_threshold) patch.serialize_threshold = Number(th);
  const cur3 = str(f.currency).trim().toUpperCase();
  if (!/^[A-Z]{3}$/.test(cur3)) return { error: 'The currency is a 3-letter code such as USD.', field: 'currency' };
  if (cur3 !== c.currency) patch.currency = cur3;
  const days = intIn(f.checkout_days, 1, 365);
  if (days === null) return { error: 'Check-out days must be 1 to 365.', field: 'checkout_days' };
  if (days !== c.checkout_days) patch.checkout_days = days;
  const grace = intIn(f.overdue_grace_days, 0, 90);
  if (grace === null) return { error: 'Grace days must be 0 to 90.', field: 'overdue_grace_days' };
  if (grace !== c.overdue_grace_days) patch.overdue_grace_days = grace;
  if (f.audit_days !== undefined) {
    const audit = intIn(f.audit_days, 30, 3650);
    if (audit === null) return { error: 'Audit days must be 30 to 3650.', field: 'audit_days' };
    if (audit !== c.audit_days) patch.audit_days = audit;
  }
  if (f.notify_hour !== undefined) {
    const cn = c.notify || {};
    const nt = {};
    const hour = intIn(f.notify_hour, 0, 23);
    if (hour === null) return { error: 'The digest hour must be 0 to 23.', field: 'notify_hour' };
    if (hour !== cn.hour) nt.hour = hour;
    if (!!f.borrower_reminders !== !!cn.borrower_reminders) nt.borrower_reminders = !!f.borrower_reminders;
    if (['managers', 'technicians', 'none'].indexOf(f.damage_to) < 0) return { error: 'Pick who gets damage reports.', field: 'damage_to' };
    if (f.damage_to !== cn.damage_to) nt.damage_to = f.damage_to;
    if (Object.keys(nt).length) patch.notify = nt;
  }
  if (f.mfa_roles !== undefined) {
    const want = MFA_ROLES.map(function (r) { return r.value; }).filter(function (r) { return (f.mfa_roles || []).indexOf(r) >= 0; });
    const had = ((c.mfa || {}).required_roles || []).slice();
    if (want.join(',') !== MFA_ROLES.map(function (r) { return r.value; }).filter(function (r) { return had.indexOf(r) >= 0; }).join(',')) patch.mfa = { required_roles: want };
  }
  return { patch: patch };
}

// Inventory roles that can be made to use two-step sign-in (settings.mfa.required_roles; fathom/mfa.py
// REQUIRABLE). "admin" covers server admins too.
export const MFA_ROLES = [
  { value: 'admin', label: 'Admins (server and inventory)' }, { value: 'manager', label: 'Managers' },
  { value: 'technician', label: 'Technicians' }, { value: 'volunteer', label: 'Volunteers' }, { value: 'read_only', label: 'Read-only' },
];

export function tagPreview(tags, prefix, n) {
  const t = tags || {};
  const pad = Number(t.pad) || 5;
  let num = String(n || 1);
  while (num.length < pad) num = '0' + num;
  return (prefix || 'AV') + (t.separator === undefined ? '-' : t.separator) + num;
}

// Maintenance records (FR-AIM-50). The POST body from the log / correct form: a new record sends every
// filled key; a correction (`prev` = the record shown) sends supersedes and only what changed.
// {error, field} names what to fix.
const MAINT_KEYS = ['date', 'type', 'description', 'vendor_id', 'vendor', 'cost', 'downtime_days'];

export function maintenanceBody(form, prev) {
  const f = form || {};
  const out = {};
  const date = str(f.date).trim();
  if (date && !/^\d{4}-\d{2}-\d{2}$/.test(date)) return { error: 'Use a date like 2026-12-20.', field: 'date' };
  if (!str(f.type)) return { error: 'Choose a type.', field: 'type' };
  if (!str(f.description).trim()) return { error: 'Say what was done.', field: 'description' };
  const nums = {};
  const cost = str(f.cost).trim();
  if (cost) {
    if (!/^\d+(\.\d{1,2})?$/.test(cost)) return { error: 'Cost must be an amount like 42.50.', field: 'cost' };
    nums.cost = Number(cost);
  }
  const down = str(f.downtime_days).trim();
  if (down) {
    const n = intIn(down, 0, 3650);
    if (n === null) return { error: 'Downtime is a whole number of days.', field: 'downtime_days' };
    nums.downtime_days = n;
  }
  const vals = { date: date, type: str(f.type), description: str(f.description).trim(), vendor_id: str(f.vendor_id), vendor: str(f.vendor).trim() };
  Object.keys(nums).forEach(function (k) { vals[k] = nums[k]; });
  const who = str(f.performed_by).trim();
  const p = prev || null;
  MAINT_KEYS.forEach(function (k) {
    const v = own(vals, k) ? vals[k] : '';
    if (p) {
      const old = own(p, k) ? p[k] : '';
      if (String(old) !== String(v)) out[k] = v === '' && (k === 'cost' || k === 'downtime_days') ? null : v;
    } else if (v !== '') {
      out[k] = v;
    }
  });
  const oldWho = p && p.performed_by ? str(p.performed_by.text) : '';
  if (who !== oldWho && (p || who)) out.performed_by = who ? { text: who } : null;
  if (p) {
    if (!Object.keys(out).length) return { error: 'Nothing changed.', field: '' };
    out.supersedes = p.id;
  }
  return { body: out };
}

// "3 records · 13 days down · $140.50" (cost only when the caller sees it).
export function maintenanceSummary(totals, currency) {
  const t = totals || {};
  const n = Number(t.count) || 0;
  const parts = [n + (n === 1 ? ' record' : ' records')];
  if (Number(t.downtime_days)) parts.push(t.downtime_days + (t.downtime_days === 1 ? ' day' : ' days') + ' down');
  if (typeof t.cost === 'number' && t.cost) parts.push(money(t.cost, currency));
  return parts.join(' \u00B7 ');
}

// Kits (FR-AIM-20..23). "AV-00012 (In repair), AV-00013 (checked out to Sam)" from a 409 kit_not_ready.
export function kitBlockedText(details) {
  return list(details && details.items).map(function (b) { return (b.asset_tag || b.name || b.id) + ' (' + b.reason + ')'; }).join(', ');
}

// The check-in body from the return checklist. rows: [{id, back, damaged, note}]; stock: [{item, expected,
// returned}]; opts {mark, restock}. Rows not back are missing; {error} when a damaged row has no note or a
// returned count is not a number.
export function kitReturnBody(rows, stock, opts) {
  const o = opts || {};
  const out = { missing: [], damaged_items: [] };
  for (let i = 0; i < list(rows).length; i++) {
    const r = rows[i];
    if (!r.back) { out.missing.push(r.id); continue; }
    if (r.damaged) {
      if (!str(r.note).trim()) return { error: 'Say what is damaged on ' + (r.label || r.id) + '.', item: r.id };
      out.damaged_items.push({ item: r.id, note: str(r.note).trim() });
    }
  }
  const lines = [];
  for (let j = 0; j < list(stock).length; j++) {
    const s = stock[j];
    const v = str(s.returned).trim();
    if (!/^\d+(\.\d+)?$/.test(v)) return { error: 'Say how many ' + (s.label || s.item) + ' came back.', item: s.item };
    lines.push({ item: s.item, returned: Number(v) });
  }
  const body = {};
  if (out.missing.length) { body.missing = out.missing; body.mark_missing = o.mark !== false; }
  if (out.damaged_items.length) body.damaged_items = out.damaged_items;
  if (lines.length) body.stock = lines;
  const short = list(stock).some(function (s) { return Number(str(s.returned).trim()) < Number(s.expected); });
  if (o.restock && short) body.restock_location = o.restock;
  return { body: body };
}

// "3 of 4 back · 1 XLR short"
export function kitReturnSummary(rows, stock) {
  const r = list(rows);
  const back = r.filter(function (x) { return x.back; }).length;
  const parts = [back + ' of ' + r.length + ' back'];
  list(stock).forEach(function (s) {
    const n = Number(s.expected) - Number(str(s.returned).trim() || 0);
    if (n > 0) parts.push(n + ' ' + (s.label || s.item) + ' short');
  });
  return parts.join(' \u00B7 ');
}

// Audits (FR-AIM-60..63).
export const AUDIT_RESULTS = {
  found: { text: 'Found', tone: 'ok' },
  unexpected: { text: 'Not expected here', tone: 'warn' },
  in_kit: { text: 'In a kit on the list', tone: 'muted' },
  duplicate: { text: 'Already scanned', tone: 'muted' },
  stock: { text: 'A stock item, not an asset', tone: 'muted' },
  unknown: { text: 'Nothing has this code', tone: 'warn' },
};

// "12 of 30 found · 2 out · 3 not found · 1 unexpected"
export function auditProgress(counts) {
  const c = counts || {};
  const parts = [(Number(c.found) || 0) + ' of ' + (Number(c.expected) || 0) + ' found'];
  if (c.out) parts.push(c.out + ' out');
  if (c.not_found) parts.push(c.not_found + ' not found');
  if (c.unexpected) parts.push(c.unexpected + ' unexpected');
  if (c.unknown) parts.push(c.unknown + ' unknown');
  return parts.join(' \u00B7 ');
}

// The complete body: move every unexpected asset not already at the location and/or mark every expected
// asset that is still not found (never ones that are out).
export function auditCompleteBody(view, opts) {
  const v = view || {};
  const o = opts || {};
  const loc = v.audit && v.audit.location;
  const body = {};
  if (o.move) body.move = list(v.unexpected).filter(function (r) { return r.location !== loc; }).map(function (r) { return r.id; });
  if (o.missing) body.mark_missing = list(v.expected).filter(function (r) { return r.status === 'not_found'; }).map(function (r) { return r.id; });
  return body;
}

// ------------------------------------------------------------ contracts and licences (FR-AIM-70..72)

export const CONTRACT_KINDS = [
  { value: 'warranty', label: 'Warranty' }, { value: 'support', label: 'Support' },
  { value: 'service', label: 'Service' }, { value: 'lease', label: 'Lease' },
];
export const CONTRACT_STATUS = {
  active: { text: 'Active', tone: 'ok' }, expiring: { text: 'Ending soon', tone: 'out' },
  expired: { text: 'Expired', tone: 'warn' }, open: { text: 'No end date', tone: 'muted' },
};
// The list filter (`within` in the hash) and what each choice asks the server for.
export const CONTRACT_FILTERS = [
  { value: '', label: 'Current' }, { value: '30', label: 'Ending in 30 days' }, { value: '60', label: 'Ending in 60 days' },
  { value: '90', label: 'Ending in 90 days' }, { value: 'expired', label: 'Expired' }, { value: 'archived', label: 'Archived' },
];

export function recordKind(id) {
  return /^li-/.test(str(id)) ? 'licenses' : 'contracts';
}

export function contractsQuery(query) {
  const w = str(query && query.within);
  if (w === '30' || w === '60' || w === '90') return { within: w };
  if (w === 'expired') return { expired: '1' };
  if (w === 'archived') return { archived: 'only' };
  return {};
}

const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;

function validDay(v) {
  if (!DAY_RE.test(v)) return false;
  const d = new Date(v + 'T00:00:00Z');
  return !isNaN(d.getTime()) && d.toISOString().slice(0, 10) === v;
}

// Form values (strings) → the POST / PATCH body. With `cur`, only changed fields
// are sent. Returns {body} or {error, field}.
export function contractBody(kind, form, cur) {
  const f = form || {};
  const c = cur || null;
  const out = {};
  const lic = kind === 'licenses';
  const text = lic ? ['name', 'vendor_id', 'vendor', 'product', 'key', 'notes'] : ['kind', 'name', 'provider_id', 'provider', 'number', 'renewal', 'contact', 'notes'];
  const days = lic ? ['expires'] : ['start', 'end'];
  const money = lic ? ['renewal_cost'] : ['cost'];
  for (let i = 0; i < text.length; i++) {
    const k = text[i];
    if (own(f, k)) out[k] = str(f[k]).trim();
  }
  if (!out.name && (!c || own(out, 'name'))) return { error: 'Give it a name.', field: 'name' };
  if (!lic && !c && !out.kind) return { error: 'Choose the kind of contract.', field: 'kind' };
  for (let i = 0; i < days.length; i++) {
    const k = days[i];
    if (!own(f, k)) continue;
    out[k] = str(f[k]).trim();
    if (out[k] && !validDay(out[k])) return { error: 'Dates are YYYY-MM-DD.', field: k };
  }
  if (!lic) {
    const start = own(out, 'start') ? out.start : str(c && c.start);
    const end = own(out, 'end') ? out.end : str(c && c.end);
    if (start && end && end < start) return { error: 'The end date is before the start date.', field: 'end' };
  }
  for (let i = 0; i < money.length; i++) {
    const k = money[i];
    if (!own(f, k)) continue;
    const t = str(f[k]).trim();
    if (!t) { out[k] = null; continue; }
    const n = Number(t);
    if (!isFinite(n) || n < 0) return { error: 'Amounts are numbers of 0 or more.', field: k };
    out[k] = n;
  }
  if (lic && own(f, 'seats')) {
    const t = str(f.seats).trim();
    if (!t) out.seats = null;
    else if (!/^\d+$/.test(t)) return { error: 'Seats is a whole number.', field: 'seats' };
    else out.seats = parseInt(t, 10);
  }
  if (!c) {
    Object.keys(out).forEach(function (k) { if (out[k] === '' || out[k] === null) delete out[k]; });
    return { body: out };
  }
  const patch = {};
  Object.keys(out).forEach(function (k) {
    const was = c[k] === undefined || c[k] === null ? '' : c[k];
    const now = out[k] === null ? '' : out[k];
    if (String(was) !== String(now)) patch[k] = out[k];
  });
  return { body: patch };
}

// An asset's coverage (GET …/items/<id>/coverage) as rows for its Overview card.
export function coverageRows(cov) {
  const c = cov || {};
  const kinds = labelMapOf(CONTRACT_KINDS);
  const rows = [];
  list(c.contracts).forEach(function (r) {
    rows.push({ id: r.id, name: str(r.name), what: kinds[r.kind] || str(r.kind), ends: str(r.end), status: str(r.status) });
  });
  list(c.licenses).forEach(function (r) {
    rows.push({ id: r.id, name: str(r.name), what: 'Licence', ends: str(r.expires), status: str(r.status) });
  });
  return rows;
}

function labelMapOf(opts) {
  const out = {};
  list(opts).forEach(function (o) { out[o.value] = o.label; });
  return out;
}

// ------------------------------------------------------------ locations and racks (FR-AIM-11..13)

export const LOCATION_KINDS = [
  { value: 'site', label: 'Site' }, { value: 'building', label: 'Building' }, { value: 'room', label: 'Room' },
  { value: 'storage', label: 'Storage' }, { value: 'rack', label: 'Rack' }, { value: 'case', label: 'Case' },
  { value: 'vehicle', label: 'Vehicle' }, { value: 'other', label: 'Other' },
];
export const RACK_U_DEFAULT = 42;

// The fit rule of fathom/inventory_racks.fit, on rack-core's: placements {id, u, height, face}, faces
// independent (half depth). -> {ok, reason ('' | out_of_range | occupied), conflicts}.
export function rackFit(units, placed, cand) {
  const doc = {
    racks: [{ id: 'loc', units: units }],
    devices: list(placed).map(function (p) { return { id: p.id, rack: { id: 'loc', u: p.u, height: p.height, face: p.face, depth: 'half' } }; }),
  };
  return rackCoreFits(doc, 'loc', cand.id, cand.u, { height: cand.height, face: cand.face, depth: 'half' });
}

// The location list as a tree in display order: [{loc, depth, path}] (children under their parent, by name).
export function locationTree(locations) {
  const locs = list(locations);
  const ids = {};
  locs.forEach(function (l) { ids[l.id] = true; });
  const kids = {};
  locs.forEach(function (l) {
    const p = l.parent && ids[l.parent] ? l.parent : '';
    (kids[p] = kids[p] || []).push(l);
  });
  Object.keys(kids).forEach(function (k) { kids[k].sort(function (a, b) { return str(a.name).localeCompare(str(b.name)); }); });
  const out = [];
  const seen = {};
  function walk(p, depth, prefix) {
    list(kids[p]).forEach(function (l) {
      if (seen[l.id]) return;
      seen[l.id] = true;
      const path = prefix ? prefix + ' \u203A ' + l.name : str(l.name);
      out.push({ loc: l, depth: depth, path: path });
      walk(l.id, depth + 1, path);
    });
  }
  walk('', 0, '');
  return out;
}

// A location id from a name, unique among `taken`.
export function locationId(name, taken) {
  const used = {};
  list(taken).forEach(function (t) { used[String(t).toLowerCase()] = true; });
  let base = str(name).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48) || 'location';
  if (!/^[a-z0-9]/.test(base)) base = 'loc-' + base;
  let id = base;
  for (let n = 2; used[id]; n++) id = base + '-' + n;
  return id;
}

// Form values → the whole new location list (`cur` = the location being edited, or null to add).
// Returns {locations} or {error, field}.
export function locationEdit(locations, form, cur) {
  const f = form || {};
  const locs = list(locations);
  const name = str(f.name).trim();
  if (!name) return { error: 'Give the location a name.', field: 'name' };
  const kind = str(f.kind) || 'other';
  const ent = cur ? Object.assign({}, cur) : { id: locationId(name, locs.map(function (l) { return l.id; })) };
  ent.name = name;
  ent.kind = kind;
  const parent = str(f.parent);
  if (parent) {
    let p = parent;
    for (let hops = 0; p && hops <= locs.length; hops++) {
      if (p === ent.id) return { error: 'A location cannot sit inside itself.', field: 'parent' };
      const pl = locs.filter(function (l) { return l.id === p; })[0];
      p = pl ? pl.parent : '';
    }
    ent.parent = parent;
  } else delete ent.parent;
  ['u_height', 'numbering', 'project_rack'].forEach(function (k) { delete ent[k]; });
  if (kind === 'rack') {
    const t = str(f.u_height).trim();
    if (t) {
      if (!/^\d+$/.test(t) || +t < 1 || +t > 60) return { error: 'Rack height is 1 to 60 U.', field: 'u_height' };
      ent.u_height = parseInt(t, 10);
    }
    if (f.numbering === 'top') ent.numbering = 'top';
  }
  const notes = str(f.notes).trim();
  if (notes) ent.notes = notes; else delete ent.notes;
  const out = cur ? locs.map(function (l) { return l.id === cur.id ? ent : l; }) : locs.concat([ent]);
  return { locations: out, id: ent.id };
}

// The label of unit `u` (counted from the bottom) under the rack's numbering.
export function rackLabel(units, numbering, u) {
  return numbering === 'top' ? units - u + 1 : u;
}

// Rows top to bottom for one face of the elevation: [{u, label, unit?, span, free}] where a unit fills
// `span` rows starting at its top unit and the rows it covers below are skipped.
export function elevationRows(view, face) {
  const v = view || {};
  const units = Number(v.u_height) || RACK_U_DEFAULT;
  const at = {};
  list(v.units).filter(function (x) { return x.face === face; }).forEach(function (x) {
    const top = x.u + x.height - 1;
    if (!at[top]) at[top] = x;
  });
  const rows = [];
  let skip = 0;
  for (let u = units; u >= 1; u--) {
    if (skip > 0) { skip--; continue; }
    const x = at[u];
    if (x) {
      const span = Math.min(x.height, u);
      rows.push({ u: u, label: rackLabel(units, v.numbering, u), unit: x, span: span, free: false });
      skip = span - 1;
    } else rows.push({ u: u, label: rackLabel(units, v.numbering, u), span: 1, free: true });
  }
  return rows;
}
