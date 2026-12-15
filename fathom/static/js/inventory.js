// Inventory view: the device list as a shared DataTable (docs/ui-audit.md B.3 INV) with
// configurable columns, sort, column filters, quick filters, group by location, bulk
// status/room/location, CSV of the filtered rows, the server export, bulk add, and a
// per-device inventory form (serial, asset tag, location / rack / RU, IP, firmware,
// dates, vendor, cost, status, photos, notes). A row opens the device drawer at the
// inventory section. mount(el, ctx) (§6.4, §6.7).
import {fits, rackUnits} from './rack-core.js';
import {fetchDuplicates, openDuplicatesDialog, openMergeDialog} from './merge-ui.js';
import {h, on} from './dom.js';
import {createTable} from './datatable.js';
import {confirmScope, emptyState, reviewBadge, skeleton} from './feedback.js';
import {bulkAdd} from './wizard.js';
import {conditionsOf, containerDevices, isAccessory} from './model-core.js';
import {formatShortCode, parseShortCode} from './search-core.js';
import {openPhotoImport} from './photo-import.js';
import {showEntry, unavailableText} from './photo-import-core.js';

const STATUSES = ['installed', 'planned', 'spare', 'retired'];

export const INV_COLUMNS = [
  ['name', 'Name'], ['qty', 'Qty'], ['room', 'Room'], ['location', 'Location'], ['system', 'System'], ['kind', 'Kind'], ['discipline', 'Discipline'],
  ['manufacturer', 'Manufacturer'], ['model', 'Model'], ['status', 'Status'], ['condition', 'Condition'], ['container', 'Container'],
  ['code', 'Code'], ['serial', 'Serial'], ['asset_tag', 'Asset tag'],
  ['firmware', 'Firmware'], ['purchase_date', 'Purchased'], ['warranty_until', 'Warranty until'], ['vendor', 'Vendor'],
  ['cost', 'Cost'], ['currency', 'Currency'], ['po', 'PO'], ['rack', 'Rack'], ['ru', 'RU'], ['ips', 'IPs'], ['notes', 'Notes'], ['id', 'Id'],
];
const DEFAULT_VISIBLE = ['name', 'qty', 'room', 'location', 'kind', 'model', 'status', 'condition', 'container', 'code', 'serial', 'asset_tag', 'warranty_until', 'cost', 'rack', 'ru', 'ips'];
const CSV_KEYS = ['id', 'name', 'room', 'location', 'kind', 'discipline', 'manufacturer', 'model', 'status', 'condition', 'container', 'code', 'serial', 'asset_tag', 'firmware',
  'purchase_date', 'warranty_until', 'vendor', 'cost', 'currency', 'po', 'rack', 'ru', 'ips', 'notes', 'qty'];
const MOBILE_COLUMNS = ['name', 'kind', 'status', 'condition', 'container', 'code'];
const FILTER_IDS = {room: 'inv-room', status: 'inv-status', condition: 'inv-condition', container: 'inv-container', location: 'inv-location', kind: 'inv-kind', system: 'inv-system'};
const QUICK = ['warranty', 'serial', 'accessories', 'contained', 'containers', 'untracked', 'tracked', 'elsewhere'];
const QUICK_LABELS = {warranty: 'Warranty < 90 days', serial: 'Missing serial', accessories: 'Accessories', contained: 'In containers', containers: 'Containers',
  untracked: 'Not inventoried', tracked: 'Inventoried',
  elsewhere: 'Also in other projects'};
// Custom fields (FR-INV-11) become `field:<key>` columns; only the first few show by default.
const FIELD_PREFIX = 'field:';
const FIELD_VISIBLE_DEFAULT = 3;
const NO_LOCATION = 'No location';
const NO_CONTAINER = 'None';
const DEVICE_NOUN = {one: 'device', many: 'devices'};
// Condition chips reuse the status-pill geometry (.inv-status in plan.css) with their own colours.
const CONDITION_CLASS = {new: 'inv-cond-new', good: 'inv-cond-good', fair: 'inv-cond-fair', poor: 'inv-cond-poor', broken: 'inv-cond-broken'};

function list(v) { return Array.isArray(v) ? v : []; }

function byId(arr) {
  const m = {};
  list(arr).forEach(function (e) { if (e && e.id != null) m[e.id] = e; });
  return m;
}

function plural(n, noun) { return n + ' ' + (n === 1 ? noun.one : noun.many); }

function disciplineOf(dev, vocab) {
  if (dev.discipline) return dev.discipline;
  const k = vocab && vocab.kinds && vocab.kinds[dev.kind];
  return (k && k.discipline) || 'other';
}

// `device.count` is the one quantity (BOM, grouped imports): absent or 1 means one unit.
export function qtyOf(dev) {
  const n = dev && dev.count;
  return typeof n === 'number' && n > 1 && Math.floor(n) === n ? n : 1;
}

function deployed(d) { return (d.status || 'installed') === 'installed' && !!d.room; }
function freeToUse(d) { return d.status === 'spare' || ((d.status || 'installed') === 'installed' && !d.room); }

// Local mirror of the server's inventory summary (fathom/bom.py inventory_summary) for when no
// server answers: gear value here counts only inventory costs, the server adds template prices.
export function inventorySummary(doc, room) {
  const r = room == null ? '*' : room;
  const out = {units: 0, value: {}, in_use: 0, free: 0, planned: 0, retired: 0, locations: []};
  const locs = byId(doc && doc.locations);
  const per = {};
  const cur = (doc && doc.settings && doc.settings.currency) || 'USD';
  list(doc && doc.devices).forEach(function (d) {
    if (!d || d.auto || d.kind === 'cable') return;
    if (r !== '*' && (d.room || '') !== r) return;
    const n = qtyOf(d);
    const st = d.status || 'installed';
    if (st === 'retired') { out.retired += n; return; }
    out.units += n;
    const inv = d.inventory || {};
    if (typeof inv.cost === 'number') {
      const c = inv.currency || cur;
      out.value[c] = Math.round(((out.value[c] || 0) + inv.cost * n) * 100) / 100;
    }
    if (st === 'planned') out.planned += n;
    else if (deployed(d)) out.in_use += n;
    if (freeToUse(d)) out.free += n;
    const lid = d.location || '';
    per[lid] = (per[lid] || 0) + n;
  });
  Object.keys(per).forEach(function (lid) {
    const l = locs[lid] || {};
    out.locations.push({id: lid, name: locs[lid] ? locationPath(locs, lid) : lid, units: per[lid], temporary: !!l.temporary, due: l.due || '', parent: l.parent || ''});
  });
  out.locations.sort(function (a, b) {
    if ((a.id === '') !== (b.id === '')) return a.id === '' ? 1 : -1;
    return String(a.name).toLowerCase().localeCompare(String(b.name).toLowerCase());
  });
  return out;
}

// Units of this project also listed in other projects (GET /api/v2/inventory conflicts):
// {deviceId: [{project, name, room, deployed, kind}]}.
export function elsewhereMap(cross, project) {
  const out = {};
  list(cross && cross.conflicts).forEach(function (c) {
    const mine = list(c.entries).filter(function (e) { return e.project === project; });
    const others = list(c.entries).filter(function (e) { return e.project !== project; });
    const pool = c.match === 'item' && c.kind === 'double_booked';
    if (!others.length && !pool) return;
    mine.forEach(function (e) {
      const arr = out[e.device] || (out[e.device] = []);
      if (pool && !arr.some(function (x) { return x.pool; })) arr.push({pool: true, kind: c.kind, text: poolText(c)});
      others.forEach(function (o) {
        if (!arr.some(function (x) { return x.project === o.project && x.device === o.device; })) {
          arr.push({project: o.project, device: o.device, name: o.name, room: o.room, deployed: !!o.deployed, kind: c.kind});
        }
      });
    });
  });
  return out;
}

// One shelf rule (FR-SHELF-03): assigned = installed + reserved (planned or spare) in live projects.
export function poolText(c) {
  const parts = [(c.installed || 0) + ' installed', (c.reserved || 0) + ' reserved'];
  if (c.hidden) parts.push(c.hidden + ' in projects you cannot open');
  return 'Shelf item: ' + (c.in_use || 0) + ' assigned' + (typeof c.pool === 'number' ? ' of ' + c.pool + ' owned' : '') + ' (' + parts.join(', ') + ')';
}

export function formatMoney(value) {
  const keys = Object.keys(value || {});
  if (!keys.length) return '\u2014';
  return keys.sort().map(function (c) {
    const n = Math.round(value[c]);
    return (c === 'USD' ? '$' : c + ' ') + String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  }).join(' \u00b7 ');
}

function daysUntil(dateStr, today) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateStr || '');
  if (!m) return null;
  const t = Date.UTC(+m[1], +m[2] - 1, +m[3]);
  return Math.round((t - today) / 86400000);
}

// "Auditorium › Production Booth" from locations[].parent (stops at loops and unknown parents), as bom.location_path.
export function locationPath(locs, id) {
  const names = [];
  const seen = {};
  let cur = id;
  while (cur && locs[cur] && !seen[cur]) {
    seen[cur] = true;
    names.push(locs[cur].name || cur);
    cur = locs[cur].parent;
  }
  return names.reverse().join(' \u203a ');
}

// A unit counts as inventoried once it has a shelf item, an asset tag or a serial.
export function isTracked(d) {
  const inv = (d && d.inventory) || {};
  return !!(inv.item || inv.asset_tag || inv.serial);
}

export function inventoryModeOf(doc) {
  return doc && doc.settings && doc.settings.inventory_mode === 'draft' ? 'draft' : 'live';
}

// Custom field keys of a document, in first-seen order (FR-INV-11).
export function fieldKeys(doc) {
  const out = [];
  list(doc && doc.devices).forEach(function (d) {
    const f = d && !d.auto && d.inventory && d.inventory.fields;
    if (!f || typeof f !== 'object') return;
    Object.keys(f).forEach(function (k) { if (k && out.indexOf(k) < 0) out.push(k); });
  });
  return out;
}

// One flattened row per device (also the local CSV, FR-INV-04).
export function inventoryRows(doc, vocab) {
  const rooms = byId(doc.rooms);
  const locs = byId(doc.locations);
  const racks = byId(doc.racks);
  const systems = byId(doc.systems);
  const devs = byId(doc.devices);
  const cur = (doc.settings && doc.settings.currency) || 'USD';
  return list(doc.devices).filter(function (d) { return !d.auto; }).map(function (d) {
    const inv = d.inventory || {};
    const rk = d.rack && d.rack.id ? racks[d.rack.id] : null;
    const box = d.container ? devs[d.container] : null;
    const row = {
      id: d.id, name: d.name, qty: qtyOf(d), room: d.room ? (rooms[d.room] ? rooms[d.room].name : d.room) : 'Shared', room_id: d.room || '',
      location: d.location ? (locs[d.location] ? locationPath(locs, d.location) : d.location) : '', location_id: d.location || '',
      system: d.system ? (systems[d.system] ? systems[d.system].name : d.system) : '', system_id: d.system || '',
      kind: d.kind, discipline: disciplineOf(d, vocab), manufacturer: d.manufacturer || '', model: d.model || '',
      status: d.status || 'installed', condition: inv.condition || '',
      container: d.container ? (box ? box.name || box.id : d.container) : '', container_id: d.container || '',
      code: d.short_code ? formatShortCode(d.short_code) : '', is_container: d.kind === 'container', accessory: isAccessory(d),
      serial: inv.serial || '', asset_tag: inv.asset_tag || '', firmware: inv.firmware || '',
      purchase_date: inv.purchase_date || '', warranty_until: inv.warranty_until || '', vendor: inv.vendor || '',
      cost: inv.cost == null ? '' : inv.cost, currency: inv.cost == null ? '' : (inv.currency || cur), po: inv.po || '',
      rack: d.rack && d.rack.id ? (rk ? rk.name : d.rack.id) : '', rack_id: d.rack && d.rack.id ? d.rack.id : '', ru: d.rack && d.rack.u ? d.rack.u : '',
      ips: list(d.interfaces).map(function (i) { return i.ip; }).filter(Boolean).join(';'), notes: inv.notes || '',
      item: inv.item || '', tracked: isTracked(d),
    };
    const f = inv.fields && typeof inv.fields === 'object' ? inv.fields : {};
    Object.keys(f).forEach(function (k) { row[FIELD_PREFIX + k] = f[k] == null ? '' : String(f[k]); });
    return row;
  });
}

function csvString(keys, rows) {
  function q(v) {
    const s = v == null ? '' : String(v);
    return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  return [keys.join(',')].concat(rows.map(function (r) { return keys.map(function (k) { return q(r[k]); }).join(','); })).join('\r\n') + '\r\n';
}

function parseQuick(v) {
  const out = [];
  String(v || '').split('|').forEach(function (k) { if (QUICK.indexOf(k) >= 0 && out.indexOf(k) < 0) out.push(k); });
  return out;
}

function quickString(arr) {
  return QUICK.filter(function (k) { return arr.indexOf(k) >= 0; }).join('|');
}

function cssEsc(s) { return String(s).replace(/["\\]/g, '\\$&'); }

// opts: {fields: [key], codeLink(code) -> url, onCopy(url, row), onContainer(id)}; all optional.
export function invColumns(vocab, opts) {
  const o = opts || {};
  const today = Date.now();
  const cols = INV_COLUMNS.map(function (c) {
    const key = c[0];
    const col = {key: key, header: c[1], hidden: DEFAULT_VISIBLE.indexOf(key) < 0, hideOnMobile: MOBILE_COLUMNS.indexOf(key) < 0};
    if (FILTER_IDS[key]) col.filterable = true;
    if (key === 'name') {
      col.sticky = true;
      col.cell = function (r) {
        const d = vocab && vocab.disciplines && vocab.disciplines[r.discipline];
        const also = typeof o.elsewhere === 'function' ? o.elsewhere(r.id) : null;
        return h('span', {class: 'inv-name'}, [
          h('span', {class: 'inv-dot', style: {background: (d && d.color) || '#9aa3b5'}, 'aria-hidden': 'true'}), r.name || r.id,
          also && also.length ? h('span', {
            class: 'inv-elsewhere' + (also.some(function (x) { return x.kind === 'double_booked'; }) ? ' inv-double' : ''),
            'data-elsewhere': also.filter(function (x) { return !x.pool; }).map(function (x) { return x.project; }).join(' '),
            title: also.map(function (x) { return x.pool ? x.text : 'Also in ' + x.project + ': ' + (x.name || x.device) + (x.deployed ? ' (deployed' + (x.room ? ' in ' + x.room : '') + ')' : ''); }).join('\n'),
            text: '\u26A0 ' + (also.some(function (x) { return x.kind === 'double_booked'; }) ? (also.some(function (x) { return x.pool; }) ? 'Over-assigned' : 'Double-booked')
              : 'Also in ' + also[0].project + (also.length > 1 ? ' +' + (also.length - 1) : '')),
          }) : null,
        ]);
      };
    } else if (key === 'status') {
      col.cell = function (r) { return h('span', {class: 'inv-status inv-' + r.status, text: r.status}); };
    } else if (key === 'condition') {
      col.cell = function (r) {
        if (!r.condition) return '';
        return h('span', {class: 'inv-status inv-cond ' + (CONDITION_CLASS[r.condition] || 'inv-cond-other'), 'data-condition': r.condition, text: r.condition});
      };
    } else if (key === 'container') {
      col.cell = function (r) {
        if (!r.container_id) return '';
        return h('button', {
          type: 'button', class: 'inv-link inv-container-link', 'data-container': r.container_id, text: r.container,
          title: 'Select ' + r.container,
          onclick: function (e) { e.stopPropagation(); if (typeof o.onContainer === 'function') o.onContainer(r.container_id); },
        });
      };
    } else if (key === 'code') {
      col.cell = function (r) {
        if (!r.code) return h('span', {class: 'inv-muted', 'aria-label': 'No code yet', text: '\u2014'});
        const url = typeof o.codeLink === 'function' ? o.codeLink(r.code) : '';
        return h('span', {class: 'inv-code'}, [
          h('code', {class: 'inv-code-text', text: r.code}),
          url ? h('button', {
            type: 'button', class: 'inv-btn inv-copy', 'data-copy': url, 'aria-label': 'Copy link for ' + (r.name || r.id), title: url, text: 'Copy link',
            onclick: function (e) { e.stopPropagation(); if (typeof o.onCopy === 'function') o.onCopy(url, r); },
          }) : null,
        ]);
      };
    } else if (key === 'warranty_until') {
      col.cell = function (r) {
        if (!r.warranty_until) return '';
        const dd = daysUntil(r.warranty_until, today);
        return h('span', {class: dd != null && dd < 90 ? 'inv-warn' : null, text: r.warranty_until + (dd != null && dd < 0 ? ' (expired)' : '')});
      };
    } else if (key === 'cost') {
      col.align = 'right';
      col.cell = function (r) { return r.cost === '' ? '' : Number(r.cost).toFixed(2); };
    } else if (key === 'ru' || key === 'qty') {
      col.align = 'right';
    }
    return col;
  });
  list(o.fields).forEach(function (k, i) {
    cols.push({key: FIELD_PREFIX + k, header: k, hidden: i >= FIELD_VISIBLE_DEFAULT, hideOnMobile: true, filterable: false});
  });
  return cols;
}

export function mount(el, ctx) {
  const store = ctx.store;
  const vocab = ctx.vocab || store.vocab || {};
  const S = {scope: 'current', group: false, archived: false, quick: [], csvAllUrl: '', editing: null, destroyed: false, fieldSig: '', summary: null, summaryKey: '', elsewhere: {}};
  const offs = [];
  let table = null;
  let tableOpts = null;
  let builtReadOnly = null;

  function readOnly() { return !!store.readOnly || ctx.role === 'viewer'; }
  function doc() { return store.doc; }
  function docReady() { return !!store.doc && typeof store.doc === 'object'; }
  function route() { return ctx.route && typeof ctx.route === 'object' ? ctx.route : null; }
  function routed() { const r = route(); return !!r && r.view === 'inventory' && typeof ctx.setParams === 'function'; }
  function query() { const r = route(); return (r && r.query) || {}; }
  function room() {
    if (S.scope === '*') return '*';
    return store.room && store.room !== '*' ? store.room : '*';
  }
  function roomName(id) {
    const r = byId(doc().rooms)[id];
    return r ? r.name : (id || 'shared inventory');
  }
  function scopeName() {
    if (S.scope === '__shared') return 'shared inventory';
    const r = room();
    return r === '*' ? '' : roomName(r);
  }
  function commit(ops, label) {
    if (!ops.length) return;
    if (readOnly()) { ctx.toast('Read-only: changes are not allowed here.', 'warn'); return; }
    ctx.commit(ops, label);
  }

  // ------------------------------------------------------------ chrome

  el.innerHTML = '';
  const root = h('div', {class: 'inv-root'});
  const tableHost = h('div', {class: 'inv-tablehost'});
  const formHost = h('div', {class: 'inv-formhost'});
  const summaryHost = h('section', {id: 'inv-summary', class: 'inv-summary', 'aria-label': 'Inventory summary'});
  root.appendChild(summaryHost);
  root.appendChild(tableHost);
  root.appendChild(formHost);
  el.appendChild(root);

  const scopeSel = h('select', {id: 'inv-scope', class: 'inv-scope', 'aria-label': 'Rooms shown'});
  const quickBtns = QUICK.map(function (k) {
    return h('button', {id: 'inv-q-' + k, type: 'button', class: 'inv-btn inv-chip', 'data-quick': k, 'aria-pressed': 'false', text: QUICK_LABELS[k], hidden: k === 'elsewhere' ? true : null});
  });
  const groupCb = h('input', {id: 'inv-group', type: 'checkbox'});
  const groupBox = h('span', {class: 'inv-check inv-chip'}, [groupCb, h('label', {for: 'inv-group', text: 'Group by location'})]);
  const archivedCb = h('input', {id: 'inv-archived', type: 'checkbox'});
  const archivedBox = h('span', {class: 'inv-check inv-chip', title: 'Show retired gear'}, [archivedCb, h('label', {for: 'inv-archived', text: 'Archived'})]);
  const modeBtn = h('button', {id: 'inv-mode', type: 'button', class: 'inv-btn inv-chip inv-mode'});
  const codeInput = h('input', {id: 'inv-code', type: 'search', class: 'inv-code-input', placeholder: 'XXXX-XXXX', 'aria-label': 'Find by code', autocomplete: 'off', spellcheck: 'false', maxlength: '12'});
  const findForm = h('form', {id: 'inv-find', class: 'inv-find', role: 'search'}, [codeInput, h('button', {type: 'submit', class: 'inv-btn', text: 'Go'})]);
  const bulkAddBtn = h('button', {id: 'inv-bulk-add', type: 'button', class: 'inv-btn inv-primary', text: 'Bulk add\u2026', title: 'Add many devices from pasted spreadsheet rows'});
  // Import from photos (FR-INV-16): hidden until an admin set up a model and opted in; shown greyed (aria-disabled,
  // the reason as a toast on click) when this user, project or provider cannot use it.
  const photoBtn = ctx.api && ctx.api.photoImportStatus ? h('button', {id: 'inv-photo-import', type: 'button', class: 'inv-btn', text: 'From photos\u2026', hidden: true,
    title: 'Read receipts or equipment labels into inventory items you review first'}) : null;
  const dupsBtn = ctx.api ? h('button', {id: 'inv-dups', type: 'button', class: 'inv-btn', text: 'Duplicates', title: 'Find devices that are probably the same unit'}) : null;
  const dupsReview = dupsBtn && ctx.api.duplicates ? h('span', {class: 'inv-review', hidden: true}) : null;
  const csvAll = h('a', {id: 'inv-csv-all', class: 'inv-menu-item', role: 'menuitem', href: '#', text: 'Export all (import format)'});
  const more = h('details', {class: 'inv-more'}, [
    h('summary', {class: 'inv-btn inv-more-btn', 'aria-label': 'More inventory actions', title: 'More'}, [h('span', {'aria-hidden': 'true', text: '\u22EF'})]),
    h('div', {class: 'inv-menu', role: 'menu'}, [csvAll]),
  ]);
  const quickBar = h('div', {class: 'inv-quick', role: 'group', 'aria-label': 'Quick filters'}, [scopeSel].concat(quickBtns, [groupBox, archivedBox]));

  const bulkStatus = h('select', {id: 'inv-bulk-status', 'aria-label': 'Set status of selected devices'});
  const bulkCondition = h('select', {id: 'inv-bulk-condition', 'aria-label': 'Set condition of selected devices'});
  const bulkContainer = h('select', {id: 'inv-bulk-container', 'aria-label': 'Put selected devices in a container'});
  const bulkRoom = h('select', {id: 'inv-bulk-room', 'aria-label': 'Move selected devices to room'});
  const bulkLoc = h('select', {id: 'inv-bulk-location', 'aria-label': 'Set location of selected devices'});
  const markInstalled = h('button', {id: 'inv-mark-installed', type: 'button', class: 'inv-btn', text: 'Mark installed'});
  const mergeSel = h('button', {id: 'inv-merge', type: 'button', class: 'inv-btn', text: 'Merge\u2026', title: 'Merge the selected devices into one', hidden: true});
  const exportSel = h('button', {id: 'inv-export-sel', type: 'button', class: 'inv-btn', text: 'Export CSV', title: 'Download the selected devices as CSV'});

  function fillSelect(sel, items, current, placeholder) {
    sel.innerHTML = '';
    if (placeholder != null) sel.appendChild(h('option', {value: '', text: placeholder}));
    items.forEach(function (it) { sel.appendChild(h('option', {value: it[0], text: it[1], selected: it[0] === current})); });
    sel.value = current == null ? '' : current;
  }

  function renderControls() {
    const d = doc();
    const curRoom = store.room && store.room !== '*' ? (byId(d.rooms)[store.room] || {}).name || store.room : '';
    fillSelect(scopeSel, [['current', curRoom ? 'Room: ' + curRoom : 'Current room'], ['*', 'All rooms'], ['__shared', 'Shared inventory']], S.scope, null);
    quickBtns.forEach(function (b) { b.setAttribute('aria-pressed', S.quick.indexOf(b.getAttribute('data-quick')) >= 0 ? 'true' : 'false'); });
    groupCb.checked = S.group;
    archivedCb.checked = S.archived;
    const mode = inventoryModeOf(d);
    modeBtn.setAttribute('data-mode', mode);
    modeBtn.setAttribute('aria-pressed', mode === 'draft' ? 'true' : 'false');
    modeBtn.textContent = mode === 'draft' ? 'Draft \u00b7 not counted' : 'Live inventory';
    modeBtn.title = mode === 'draft'
      ? 'Draft: this project does not reserve gear in cross-project inventory. Click to go live.'
      : 'Live: this project\u2019s installed gear counts in cross-project inventory. Click to make it a draft.';
    modeBtn.disabled = readOnly();
    fillSelect(bulkStatus, STATUSES.map(function (s) { return [s, s]; }), '', 'Set status\u2026');
    fillSelect(bulkCondition, conditionsOf(vocab, ctx.meta).map(function (s) { return [s, s]; }).concat([['__none', 'No condition']]), '', 'Set condition\u2026');
    fillSelect(bulkContainer, [['__none', NO_CONTAINER]].concat(containerDevices(d).map(function (c) { return [c.id, c.name || c.id]; })), '', 'Put in container\u2026');
    fillSelect(bulkRoom, [['__shared', 'Shared inventory']].concat(list(d.rooms).map(function (r) { return [r.id, r.name]; })), '', 'Move to room\u2026');
    const locs = byId(d.locations);
    fillSelect(bulkLoc, [['__none', NO_LOCATION]].concat(list(d.locations).map(function (l) { return [l.id, locationPath(locs, l.id)]; })
      .sort(function (a, b) { return a[1].localeCompare(b[1], undefined, {numeric: true}); })), '', 'Set location\u2026');
    bulkAddBtn.hidden = readOnly();
    renderCsvAll();
  }

  // ------------------------------------------------------------ rows

  function scopedRows() {
    const r = room();
    return inventoryRows(doc(), vocab).filter(function (row) {
      if (S.scope === '__shared') return row.room_id === '';
      return r === '*' || row.room_id === r;
    }).sort(function (a, b) { return String(a.name).localeCompare(String(b.name), undefined, {numeric: true}); });
  }

  function rows() {
    const today = Date.now();
    return scopedRows().filter(function (row) {
      if (!S.archived && row.status === 'retired') return false;
      if (S.quick.indexOf('untracked') >= 0 && row.tracked) return false;
      if (S.quick.indexOf('tracked') >= 0 && !row.tracked) return false;
      if (S.quick.indexOf('serial') >= 0 && row.serial) return false;
      if (S.quick.indexOf('warranty') >= 0) {
        const dd = daysUntil(row.warranty_until, today);
        if (dd == null || dd >= 90) return false;
      }
      if (S.quick.indexOf('accessories') >= 0 && !row.accessory) return false;
      if (S.quick.indexOf('contained') >= 0 && !row.container_id) return false;
      if (S.quick.indexOf('containers') >= 0 && !row.is_container) return false;
      if (S.quick.indexOf('elsewhere') >= 0 && !S.elsewhere[row.id]) return false;
      return true;
    });
  }

  function fieldSig() { return fieldKeys(doc()).join('\u0000'); }

  // ------------------------------------------------------------ summary tiles and locations

  function summaryRoom() { return S.scope === '__shared' ? '' : room(); }

  function renderSummary() {
    const r = summaryRoom();
    const sum = S.summary && S.summaryKey === r ? S.summary : inventorySummary(doc(), r);
    const today = new Date().toISOString().slice(0, 10);
    const filt = table ? (table.getState().filters || {}).location || [] : [];
    function tile(key, label, value, hint) {
      return h('div', {class: 'inv-tile', 'data-tile': key, title: hint}, [h('span', {class: 'inv-tile-v', text: String(value)}), h('span', {class: 'inv-tile-l', text: label})]);
    }
    summaryHost.innerHTML = '';
    summaryHost.appendChild(h('div', {class: 'inv-tiles'}, [
      tile('units', 'Units tracked', sum.units, 'Every unit except retired gear (device quantities counted), as in the BOM'),
      tile('value', 'Gear value', formatMoney(sum.value), 'Unit cost \u00d7 quantity, as in the BOM'),
      tile('in_use', 'Installed', sum.in_use, 'Installed in a room in this project'),
      tile('free', 'Spare here', sum.free, 'Spare in this project, or installed but not in a room. Shelf-linked spares still count as reserved on the shelf'),
    ]));
    const chips = list(sum.locations).filter(function (l) { return l.id; }).map(function (l) {
      const overdue = l.temporary && l.due && l.due < today;
      const on = filt.indexOf(l.name) >= 0;
      return h('button', {
        type: 'button', class: 'inv-btn inv-chip inv-loc' + (l.temporary ? ' inv-loc-temp' : '') + (overdue ? ' inv-loc-overdue' : ''), 'data-location': l.id,
        'aria-pressed': on ? 'true' : 'false', title: (l.temporary ? 'Temporary' + (l.due ? ', due ' + l.due + (overdue ? ' (overdue)' : '') : '') + ' \u00b7 ' : '') + 'Show only ' + l.name,
        onclick: function () { toggleLocation(l.name); },
      }, [l.name + ' ', h('span', {class: 'inv-loc-n', text: String(l.units)}), l.temporary && l.due ? h('span', {class: 'inv-loc-due', text: (overdue ? ' overdue ' : ' due ') + l.due}) : null]);
    });
    if (chips.length) summaryHost.appendChild(h('div', {class: 'inv-locs', role: 'group', 'aria-label': 'Locations'}, chips));
  }

  function toggleLocation(name) {
    if (!table) return;
    const f = Object.assign({}, table.getState().filters || {});
    const cur = f.location || [];
    if (cur.length === 1 && cur[0] === name) delete f.location; else f.location = [name];
    table.setState({filters: f});
    renderSummary();
  }

  let sumTimer = null;
  let sumSeq = 0;
  function fetchSummary() {
    if (!ctx.api || typeof ctx.api.schedule !== 'function' || S.destroyed) return;
    const r = summaryRoom();
    const seq = ++sumSeq;
    Promise.resolve(ctx.api.schedule(ctx.project, 'inventory', {room: r})).then(function (res) {
      if (S.destroyed || seq !== sumSeq || !res || !res.summary) return;
      S.summary = res.summary;
      S.summaryKey = r;
      renderSummary();
    }, function () { /* keep the local summary */ });
  }
  function fetchSummarySoon() {
    if (sumTimer) clearTimeout(sumTimer);
    sumTimer = setTimeout(function () { sumTimer = null; fetchSummary(); }, 600);
  }

  let crossSeq = 0;
  function fetchElsewhere() {
    if (!ctx.api || typeof ctx.api.crossInventory !== 'function' || S.destroyed) return;
    const seq = ++crossSeq;
    Promise.resolve(ctx.api.crossInventory()).then(function (res) {
      if (S.destroyed || seq !== crossSeq) return;
      S.elsewhere = elsewhereMap(res, ctx.project);
      quickBtns.forEach(function (b) { if (b.getAttribute('data-quick') === 'elsewhere') b.hidden = !Object.keys(S.elsewhere).length && S.quick.indexOf('elsewhere') < 0; });
      if (table) table.setRows(rows());
    }, function () { /* single-project view */ });
  }

  function refreshRows() {
    renderControls();
    renderSummary();
    if (!table) return;
    // A new custom-field key means a new column: rebuild the table (its state is persisted).
    if (fieldSig() !== S.fieldSig) { build(); return; }
    table.setRows(rows());
  }

  function copyLink(url) {
    const done = function () { ctx.toast('Link copied: ' + url, 'ok'); };
    const fail = function () { ctx.toast('Could not copy. The link is ' + url, 'warn'); };
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(done, fail);
        return;
      }
    } catch (e) { /* fall through */ }
    fail();
  }

  function selectContainer(id) {
    const sel = {type: 'device', id: id};
    if (typeof ctx.select === 'function') ctx.select(sel);
    if (typeof ctx.openDrawer === 'function') ctx.openDrawer(sel, {section: 'inventory'});
  }

  function renderCsvAll() {
    if (S.csvAllUrl && typeof URL !== 'undefined' && URL.revokeObjectURL) { URL.revokeObjectURL(S.csvAllUrl); S.csvAllUrl = ''; }
    csvAll.setAttribute('download', (ctx.project || 'project') + '-inventory-all.csv');
    if (ctx.api && ctx.api.scheduleUrl) {
      const r = S.scope === '__shared' ? '' : room();
      csvAll.setAttribute('href', ctx.api.scheduleUrl(ctx.project, 'inventory', {room: r, format: 'csv'}));
      return;
    }
    if (typeof Blob === 'undefined' || typeof URL === 'undefined' || !URL.createObjectURL) return;
    S.csvAllUrl = URL.createObjectURL(new Blob([csvString(CSV_KEYS, scopedRows())], {type: 'text/csv;charset=utf-8'}));
    csvAll.setAttribute('href', S.csvAllUrl);
  }

  function groupLabel(r) { return r.location || NO_LOCATION; }
  function groupOrder(a, b) {
    if (a === NO_LOCATION || b === NO_LOCATION) return a === b ? 0 : (a === NO_LOCATION ? 1 : -1);
    return a.localeCompare(b, undefined, {numeric: true});
  }

  function emptyNode(state, info) {
    if (info && info.total > 0) {
      return h('div', {class: 'inv-empty'}, [
        h('p', {class: 'dt-empty-text', text: 'No devices match these filters.'}),
        h('button', {type: 'button', class: 'dt-clear', onclick: function () { clearFilters(); }}, 'Clear filters'),
      ]);
    }
    const where = scopeName();
    if (S.quick.length > 0) {
      return emptyState({title: 'No devices match the quick filters.', action: {label: 'Clear filters', run: clearFilters}});
    }
    const ro = readOnly();
    return emptyState({
      title: where ? 'No devices in ' + where + '.' : 'No devices yet.',
      text: 'Add gear in Patch' + (ro ? '.' : ' or bulk add from a spreadsheet.'),
      action: ro ? patchAction() : {label: 'Bulk add\u2026', run: startBulkAdd},
      secondary: ro ? null : patchAction(),
    });
  }

  function patchAction() {
    if (typeof ctx.routeHref === 'function') {
      try {
        const href = ctx.routeHref({view: 'patch'});
        if (href) return {label: 'Open patch', href: href};
      } catch (e) { /* fall back to navigate */ }
    }
    if (typeof ctx.navigate !== 'function') return null;
    return {label: 'Open patch', run: function () { ctx.navigate('patch'); }};
  }

  function clearFilters() {
    if (S.quick.length) setQuick([]);
    if (table) table.setState({q: '', filters: {}});
    const s = table && table.root.querySelector('.dt-search');
    if (s) { s.value = ''; s.focus(); }
  }

  // ------------------------------------------------------------ table

  function urlBinding() {
    if (!routed()) return null;
    return {
      get: function () { return query(); },
      set: function (patch) { ctx.setParams(patch, {replace: true}); },
    };
  }

  function build() {
    if (table) table.destroy();
    const ro = readOnly();
    builtReadOnly = ro;
    const q = query();
    S.fieldSig = fieldSig();
    const colOpts = {
      fields: fieldKeys(doc()),
      codeLink: ctx.api && ctx.api.codeLink ? function (code) { return ctx.api.codeLink(code); } : null,
      onCopy: copyLink,
      onContainer: selectContainer,
      elsewhere: function (id) { return S.elsewhere[id] || null; },
    };
    tableOpts = {
      key: 'inventory',
      scope: ctx.project || '',
      caption: 'Inventory',
      columns: invColumns(vocab, colOpts).concat([editCol]),
      rows: [],
      rowAttrs: function (r) { return {'data-device': r.id}; },
      rowClass: function (r) { return r.status === 'planned' ? 'inv-planned' : ''; },
      groupBy: null,
      groupOrder: groupOrder,
      selectable: !ro,
      cards: true,
      noun: DEVICE_NOUN,
      bulkActions: ro ? [] : [bulkStatus, bulkCondition, bulkContainer, bulkRoom, bulkLoc, markInstalled, mergeSel, exportSel],
      actions: [quickBar, modeBtn, findForm, bulkAddBtn, photoBtn, dupsBtn, dupsReview, more].filter(Boolean),
      ids: {table: 'inv-table', columns: 'inv-columns', csv: 'inv-csv', search: 'inv-filter', selectAll: 'inv-select-all', filters: FILTER_IDS},
      url: urlBinding(),
      csvName: (ctx.project || 'project') + '-inventory.csv',
      searchPlaceholder: 'Search devices',
      highlight: q.hl || null,
      empty: emptyNode,
      onRow: function (row) { openRow(row.id); },
    };
    table = createTable(tableHost, tableOpts);
    table.root.addEventListener('dt:select', onSelect);
    table.root.addEventListener('dt:state', renderSummary);
    const extra = table.getState().extra || {};
    if (extra.scope === '*' || extra.scope === '__shared' || extra.scope === 'current') S.scope = extra.scope;
    S.group = !!extra.group;
    S.archived = !!extra.archived;
    tableOpts.groupBy = S.group ? groupLabel : null;
    refreshRows();
    onSelect();
  }

  function setExtra() {
    tableOpts.groupBy = S.group ? groupLabel : null;
    table.setState({extra: {scope: S.scope, group: S.group, archived: S.archived}});
    table.refresh();
  }

  function setQuick(next) {
    S.quick = next;
    if (routed()) ctx.setParams({quick: quickString(next) || null}, {replace: true});
    refreshRows();
  }

  function onSelect() {
    const n = table ? table.getSelection().length : 0;
    mergeSel.hidden = n < 2 || readOnly() || !ctx.api;
  }

  function openRow(id) {
    const sel = {type: 'device', id: id};
    if (typeof ctx.openDrawer === 'function') ctx.openDrawer(sel, {section: 'inventory'});
    else if (typeof ctx.openInspector === 'function') ctx.openInspector(sel);
    else ctx.select(sel);
  }

  // ------------------------------------------------------------ duplicates review

  let dupsTimer = null;
  let dupsSeq = 0;
  function checkDuplicates() {
    if (!dupsReview || S.destroyed) return;
    const seq = ++dupsSeq;
    fetchDuplicates(ctx, {limit: 100}).then(function (found) {
      if (S.destroyed || seq !== dupsSeq) return;
      const n = list(found).length;
      dupsReview.innerHTML = '';
      const badge = reviewBadge({
        count: n, label: n === 1 ? 'duplicate to review' : 'duplicates to review',
        title: plural(n, {one: 'possible duplicate pair', many: 'possible duplicate pairs'}) + ' in this project',
        onClick: function () { openDuplicatesDialog(ctx); },
      });
      if (badge) dupsReview.appendChild(badge);
      dupsReview.hidden = !badge;
    }, function () {
      if (S.destroyed || seq !== dupsSeq) return;
      dupsReview.innerHTML = '';
      dupsReview.hidden = true;
    });
  }
  function checkDuplicatesSoon() {
    if (!dupsReview) return;
    if (dupsTimer) clearTimeout(dupsTimer);
    dupsTimer = setTimeout(function () { dupsTimer = null; checkDuplicates(); }, 600);
  }

  // ------------------------------------------------------------ find by code, export selection

  function findByCode(raw) {
    const code = String(raw || '').trim();
    if (!code) return;
    const parsed = parseShortCode(code);
    const local = parsed ? list(doc().devices).filter(function (d) { return !d.auto && parseShortCode(d.short_code) === parsed; })[0] : null;
    if (local) { showDevice(local); return; }
    if (!ctx.api || typeof ctx.api.lookupCode !== 'function') { ctx.toast('No device with code ' + code + ' here.', 'warn'); return; }
    Promise.resolve(ctx.api.lookupCode(code)).then(function (res) {
      if (S.destroyed) return;
      if (res && res.project && res.project !== ctx.project && ctx.api.codeLink) {
        window.location.assign(ctx.api.codeLink(parsed || code));
        return;
      }
      ctx.toast('No device with code ' + code + '.', 'warn');
    }, function () { if (!S.destroyed) ctx.toast('No device with code ' + code + '.', 'warn'); });
  }

  function showDevice(d) {
    if ((d.status || 'installed') === 'retired' && !S.archived) { S.archived = true; setExtra(); }
    const inScope = S.scope === '*' || (S.scope === '__shared' ? !d.room : (room() === '*' || d.room === room()));
    if (!inScope) { S.scope = '*'; setExtra(); }
    if (S.quick.length) setQuick([]); else refreshRows();
    codeInput.value = '';
    openRow(d.id);
  }

  function exportSelected() {
    const ids = selectedIds();
    if (!ids.length || typeof Blob === 'undefined' || typeof URL === 'undefined' || !URL.createObjectURL) return;
    const want = {};
    ids.forEach(function (id) { want[id] = true; });
    const sel = inventoryRows(doc(), vocab).filter(function (r) { return want[r.id]; });
    const url = URL.createObjectURL(new Blob([csvString(CSV_KEYS, sel)], {type: 'text/csv;charset=utf-8'}));
    const a = h('a', {href: url, download: (ctx.project || 'project') + '-inventory-selected.csv', hidden: true});
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    ctx.toast('Exported ' + plural(sel.length, {one: 'device', many: 'devices'}) + '.', 'ok');
  }

  // ------------------------------------------------------------ bulk

  function selectedIds() { return table ? table.getSelection() : []; }

  function bulkApply(field, value) {
    const ids = selectedIds();
    if (!ids.length || value === '') return Promise.resolve(false);
    const d = doc();
    const devs = byId(d.devices);
    let ops = [];
    let label = '';
    let verb = '';
    let detail = '';
    if (field === 'status') {
      ops = ids.filter(function (id) { return devs[id] && (devs[id].status || 'installed') !== value; })
        .map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {status: value === 'installed' ? null : value}}; });
      label = 'Set ' + plural(ops.length, DEVICE_NOUN) + ' to ' + value;
      verb = 'Set status of';
      detail = 'New status: ' + value + '.';
    } else if (field === 'room') {
      const r = value === '__shared' ? '' : value;
      ops = ids.filter(function (id) { return devs[id] && (devs[id].room || '') !== r; })
        .map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {room: r}}; });
      const rn = r ? roomName(r) : 'shared inventory';
      label = 'Moved ' + plural(ops.length, DEVICE_NOUN) + ' to ' + rn;
      verb = 'Move';
      detail = 'They move to ' + rn + '.';
    } else if (field === 'location') {
      const l = value === '__none' ? null : value;
      ops = ids.filter(function (id) { return devs[id] && (devs[id].location || null) !== l; })
        .map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {location: l}}; });
      label = 'Set location of ' + plural(ops.length, DEVICE_NOUN);
      verb = 'Set location of';
      detail = 'New location: ' + (l ? (byId(d.locations)[l] || {}).name || l : NO_LOCATION) + '.';
    } else if (field === 'condition') {
      const c = value === '__none' ? null : value;
      ops = ids.filter(function (id) { return devs[id] && ((devs[id].inventory || {}).condition || null) !== c; })
        .map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {inventory: {condition: c}}}; });
      label = 'Set condition of ' + plural(ops.length, DEVICE_NOUN) + (c ? ' to ' + c : '');
      verb = 'Set condition of';
      detail = c ? 'New condition: ' + c + '.' : 'The condition is cleared.';
    } else if (field === 'container') {
      const box = value === '__none' ? null : value;
      ops = ids.filter(function (id) { return devs[id] && id !== box && (devs[id].container || null) !== box; })
        .map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {container: box}}; });
      const bn = box ? (devs[box] || {}).name || box : null;
      label = box ? 'Put ' + plural(ops.length, DEVICE_NOUN) + ' in ' + bn : 'Took ' + plural(ops.length, DEVICE_NOUN) + ' out of their containers';
      verb = box ? 'Put in ' + bn + ':' : 'Take out of container:';
      detail = box ? 'They are stored in ' + bn + '.' : 'They are no longer stored in a container.';
    }
    if (!ops.length) { ctx.toast('Nothing to change.', 'info'); return Promise.resolve(false); }
    return confirmBulk(ids.length, verb, ops.length, detail).then(function (ok) {
      if (ok) commit(ops, label);
      return ok;
    });
  }

  function confirmBulk(selected, verb, count, detail) {
    if (selected <= 1) return Promise.resolve(true);
    return confirmScope(ctx, {verb: verb, count: count, noun: DEVICE_NOUN, scope: scopeName(), detail: detail});
  }

  function markAllInstalled() {
    const devs = byId(doc().devices);
    const sel = selectedIds();
    const ids = sel.filter(function (id) { return devs[id] && devs[id].status === 'planned'; });
    if (!ids.length) { ctx.toast('No planned devices selected.', 'info'); return; }
    confirmBulk(sel.length, 'Mark installed:', ids.length, 'Only planned devices change.').then(function (ok) {
      if (!ok) return;
      commit(ids.map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {status: 'installed'}}; }),
        'Marked ' + plural(ids.length, DEVICE_NOUN) + ' installed');
    });
  }

  function startBulkAdd() {
    if (readOnly()) return;
    bulkAdd(ctx, {kind: 'devices', room: S.scope === '__shared' ? '' : store.room});
  }

  // ------------------------------------------------------------ form
  function openForm(id, opener) {
    const d = doc();
    const dev = byId(d.devices)[id];
    if (!dev) return;
    S.editing = id;
    const ro = readOnly();
    const inv = dev.inventory || {};
    const iface = list(dev.interfaces).filter(function (i) { return i.id === 'primary'; })[0] || list(dev.interfaces)[0] || null;
    const form = h('form', {class: 'inv-form', 'aria-labelledby': 'inv-form-title'});
    function field(key, label, input, help) {
      input.id = 'inv-f-' + key;
      input.setAttribute('data-field', key);
      if (ro) input.disabled = true;
      return h('div', {class: 'inv-field'}, [h('label', {for: input.id, text: label}), input, help ? h('span', {class: 'inv-hint', id: input.id + '-help', text: help}) : null]);
    }
    function text(v, attrs) { return h('input', Object.assign({type: 'text', value: v == null ? '' : String(v)}, attrs || {})); }
    function sel(items, cur) { return h('select', null, items.map(function (it) { return h('option', {value: it[0], text: it[1], selected: it[0] === (cur == null ? '' : cur)}); })); }
    const roomItems = [['', 'Shared inventory']].concat(list(d.rooms).map(function (r) { return [r.id, r.name]; }));
    const locById = byId(d.locations);
    const locItems = [['', '\u2014']].concat(list(d.locations).map(function (l) { return [l.id, locationPath(locById, l.id)]; }));
    const rackItems = [['', 'Not racked']].concat(list(d.racks).map(function (r) { return [r.id, r.name + ' (' + rackUnits(r) + 'U)']; }));
    const r = dev.rack || {};
    form.appendChild(h('h3', {id: 'inv-form-title', text: (ro ? '' : 'Edit ') + dev.name}));
    form.appendChild(h('p', {class: 'inv-hint', text: ((dev.manufacturer || '') + ' ' + (dev.model || '')).trim() || dev.kind}));
    const grid = h('div', {class: 'inv-grid'});
    grid.appendChild(field('status', 'Status', sel(STATUSES.map(function (s) { return [s, s]; }), dev.status || 'installed')));
    grid.appendChild(field('condition', 'Condition', sel([['', '\u2014']].concat(conditionsOf(vocab, ctx.meta).map(function (c) { return [c, c]; })), inv.condition || '')));
    grid.appendChild(field('room', 'Room', sel(roomItems, dev.room || '')));
    grid.appendChild(field('location', 'Location', sel(locItems, dev.location || '')));
    if (dev.kind !== 'container') {
      const boxItems = [['', NO_CONTAINER]].concat(containerDevices(d).map(function (c) { return [c.id, c.name || c.id]; }));
      grid.appendChild(field('container', 'Stored in', sel(boxItems, dev.container || '')));
    }
    grid.appendChild(field('serial', 'Serial', text(inv.serial)));
    grid.appendChild(field('asset_tag', 'Asset tag', text(inv.asset_tag)));
    grid.appendChild(field('firmware', 'Firmware', text(inv.firmware)));
    grid.appendChild(field('purchase_date', 'Purchase date', h('input', {type: 'date', value: inv.purchase_date || ''})));
    grid.appendChild(field('warranty_until', 'Warranty until', h('input', {type: 'date', value: inv.warranty_until || ''})));
    grid.appendChild(field('vendor', 'Vendor', text(inv.vendor)));
    grid.appendChild(field('cost', 'Cost', text(inv.cost, {inputmode: 'decimal'})));
    grid.appendChild(field('currency', 'Currency', text(inv.currency || '', {placeholder: (d.settings && d.settings.currency) || 'USD', maxlength: '3'})));
    grid.appendChild(field('po', 'PO', text(inv.po)));
    grid.appendChild(field('rack', 'Rack', sel(rackItems, r.id || '')));
    grid.appendChild(field('ru', 'RU (lowest)', text(r.u || '', {inputmode: 'numeric'})));
    grid.appendChild(field('face', 'Face', sel([['front', 'front'], ['rear', 'rear']], r.face || 'front')));
    grid.appendChild(field('ip', 'IP (' + (iface ? iface.id : 'primary') + ')', text(iface ? iface.ip : '', {inputmode: 'decimal'})));
    form.appendChild(grid);
    form.appendChild(field('notes', 'Notes', h('textarea', {rows: '3'}, [inv.notes || ''])));
    const err = h('p', {class: 'inv-error', id: 'inv-form-error', role: 'alert'});
    form.appendChild(err);
    // photos / documents
    const atts = list(d.attachments).filter(function (a) { return a.device === id; });
    const photos = h('div', {class: 'inv-photos'});
    photos.appendChild(h('h4', {text: 'Photos & documents'}));
    const ul = h('ul', {class: 'inv-attlist'});
    atts.forEach(function (a) {
      const url = ctx.api && ctx.api.fileUrl ? ctx.api.fileUrl(ctx.project, a) : a.file;
      ul.appendChild(h('li', null, [h('a', {href: url, target: '_blank', rel: 'noopener', text: a.name}), h('span', {class: 'inv-hint', text: ' ' + (a.kind || '')})]));
    });
    if (!atts.length) ul.appendChild(h('li', {class: 'inv-hint', text: 'None yet.'}));
    photos.appendChild(ul);
    if (!ro) {
      if (ctx.api && ctx.api.upload) {
        photos.appendChild(h('div', {class: 'inv-uploadrow'}, [
          h('input', {type: 'file', id: 'inv-f-photo', class: 'inv-file', accept: 'image/*,application/pdf', multiple: true, 'data-upload': 'file'}),
          h('label', {for: 'inv-f-photo', class: 'inv-btn', text: 'Add photo or PDF\u2026'}),
          h('input', {type: 'file', id: 'inv-f-camera', class: 'inv-file', accept: 'image/*', capture: 'environment', 'data-upload': 'camera'}),
          h('label', {for: 'inv-f-camera', class: 'inv-btn', text: 'Take photo'}),
        ]));
      } else {
        photos.appendChild(h('p', {class: 'inv-hint', text: 'Uploading photos needs the server.'}));
      }
    }
    form.appendChild(photos);
    form.appendChild(h('div', {class: 'inv-formrow'}, [
      ro ? null : h('button', {type: 'submit', class: 'inv-btn inv-primary', text: 'Save'}),
      h('button', {type: 'button', class: 'inv-btn', 'data-act': 'close', text: ro ? 'Close' : 'Cancel'}),
    ]));

    formHost.innerHTML = '';
    let dlg = null;
    const useDialog = typeof HTMLDialogElement !== 'undefined' && typeof document.createElement('dialog').showModal === 'function';
    if (useDialog) {
      dlg = h('dialog', {class: 'inv-dialog', 'aria-labelledby': 'inv-form-title'}, [form]);
      formHost.appendChild(dlg);
      dlg.addEventListener('close', function () { finish(); });
      dlg.addEventListener('cancel', function () { /* Esc closes */ });
      dlg.showModal();
    } else {
      formHost.appendChild(h('div', {class: 'inv-panel', role: 'dialog', 'aria-labelledby': 'inv-form-title'}, [form]));
      form.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    }
    const first = form.querySelector('select,input,textarea');
    if (first) first.focus();

    function finish() {
      formHost.innerHTML = '';
      S.editing = null;
      if (opener && opener.isConnected) opener.focus();
      else {
        const b = tableHost.querySelector('.inv-edit[data-device="' + cssEsc(id) + '"]');
        if (b) b.focus();
      }
    }
    function close() { if (dlg && dlg.open) dlg.close(); else finish(); }

    form.addEventListener('click', function (e) { if (e.target.closest('[data-act="close"]')) close(); });
    form.addEventListener('change', function (e) {
      const up = e.target.closest('[data-upload]');
      if (!up || !up.files || !up.files.length) return;
      const files = Array.prototype.slice.call(up.files);
      up.value = '';
      err.textContent = 'Uploading\u2026';
      Promise.resolve(ctx.api.upload(ctx.project, 'files', files, {device: id, kind: 'photo'})).then(function (res) {
        const added = list(res && res.attachments);
        if (added.length && store.applyRemote) {
          store.applyRemote(added.filter(function (a) { return !byId(doc().attachments)[a.id]; }).map(function (a) {
            return {op: 'put', coll: 'attachments', id: a.id, value: a};
          }), 'remote');
        }
        if (res && res.revision && store.setRevision && !(store.revision >= res.revision)) store.setRevision(res.revision);
        err.textContent = '';
        ctx.toast('Uploaded ' + added.length + ' file' + (added.length === 1 ? '' : 's'), 'ok');
        close();
        openForm(id, opener);
      }, function (er) { err.textContent = (er && er.message) || 'Upload failed.'; });
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      const v = function (k) { const n = form.querySelector('[data-field="' + k + '"]'); return n ? String(n.value).trim() : ''; };
      const fresh = byId(doc().devices)[id];
      if (!fresh) { close(); return; }
      const value = {};
      const invPatch = {};
      let changed = false;
      ['serial', 'asset_tag', 'firmware', 'purchase_date', 'warranty_until', 'vendor', 'po', 'notes', 'currency'].forEach(function (k) {
        const nv = k === 'currency' ? v(k).toUpperCase() : v(k);
        const ov = (fresh.inventory || {})[k] || '';
        if (nv !== ov) { invPatch[k] = nv === '' ? null : nv; changed = true; }
      });
      const costTxt = v('cost').replace(',', '.');
      const oldCost = fresh.inventory && fresh.inventory.cost != null ? fresh.inventory.cost : null;
      if (costTxt === '') { if (oldCost != null) { invPatch.cost = null; changed = true; } }
      else {
        const c = parseFloat(costTxt);
        if (!(c >= 0)) { err.textContent = 'Cost must be a number.'; form.querySelector('[data-field="cost"]').setAttribute('aria-describedby', 'inv-form-error'); return; }
        if (c !== oldCost) { invPatch.cost = c; changed = true; }
      }
      const cond = v('condition');
      if (cond !== ((fresh.inventory || {}).condition || '')) { invPatch.condition = cond || null; changed = true; }
      if (Object.keys(invPatch).length) value.inventory = invPatch;
      const st = v('status');
      if (st !== (fresh.status || 'installed')) { value.status = st; changed = true; }
      if (v('room') !== (fresh.room || '')) { value.room = v('room'); changed = true; }
      if (v('location') !== (fresh.location || '')) { value.location = v('location') || null; changed = true; }
      if (form.querySelector('[data-field="container"]') && v('container') !== (fresh.container || '')) { value.container = v('container') || null; changed = true; }
      const rk = v('rack');
      const fr = fresh.rack || {};
      if (!rk) { if (fr.id) { value.rack = null; changed = true; } }
      else {
        const u = parseInt(v('ru'), 10);
        if (!(u >= 1)) { err.textContent = 'Enter the lowest RU (1 = bottom) for the rack position.'; form.querySelector('[data-field="ru"]').setAttribute('aria-describedby', 'inv-form-error'); return; }
        const face = v('face') || 'front';
        if (rk !== fr.id || u !== fr.u || face !== (fr.face || 'front')) {
          const f = fits(doc(), rk, id, u, {face: face});
          if (!f.ok && f.reason === 'out_of_range') { err.textContent = 'That RU is outside the rack.'; return; }
          if (!f.ok) ctx.toast('Rack position overlaps ' + f.conflicts.join(', ') + ' (collision warning).', 'warn');
          value.rack = {id: rk, u: u, face: face};
          if (!fr.height) value.rack.height = 1;
          changed = true;
        }
      }
      const ip = v('ip');
      const oldIp = iface ? (iface.ip || '') : '';
      if (ip !== oldIp) {
        if (ip && !/^(\d{1,3}\.){3}\d{1,3}$|:/.test(ip)) { err.textContent = 'IP does not look like an IPv4 or IPv6 address.'; return; }
        const ifs = list(fresh.interfaces).map(function (i) { return Object.assign({}, i); });
        const it = iface ? ifs.filter(function (i) { return i.id === iface.id; })[0] : null;
        if (it) { if (ip) it.ip = ip; else delete it.ip; }
        else if (ip) ifs.push({id: 'primary', role: 'primary', ip: ip});
        value.interfaces = ifs;
        changed = true;
      }
      if (changed) commit([{op: 'merge', coll: 'devices', id: id, value: value}], 'Edited inventory of ' + fresh.name);
      close();
    });
  }

  // Row action column: appended after the data columns so it stays last and visible at sm.
  const editCol = {
    key: 'edit', header: 'Edit', sortable: false, searchable: false, csv: false, filterable: false,
    value: function () { return ''; },
    cell: function (r) {
      return h('button', {type: 'button', class: 'inv-btn inv-edit', 'data-device': r.id, 'aria-label': (readOnly() ? 'View' : 'Edit') + ' inventory for ' + r.name, text: readOnly() ? 'View' : 'Edit'});
    },
  };
  // ------------------------------------------------------------ events
  offs.push(on(scopeSel, 'change', function () { S.scope = scopeSel.value || 'current'; setExtra(); refreshRows(); fetchSummary(); scopeSel.focus(); }));
  quickBtns.forEach(function (b) {
    offs.push(on(b, 'click', function () { toggleQuick(b.getAttribute('data-quick')); b.focus(); }));
  });
  offs.push(on(groupCb, 'change', function () { S.group = groupCb.checked; setExtra(); groupCb.focus(); }));
  offs.push(on(archivedCb, 'change', function () { S.archived = archivedCb.checked; setExtra(); if (table) table.setRows(rows()); archivedCb.focus(); }));
  offs.push(on(modeBtn, 'click', function () {
    const draft = inventoryModeOf(doc()) === 'draft';
    commit([{op: 'root', key: 'settings', value: {inventory_mode: draft ? null : 'draft'}}], draft ? 'Inventory: go live' : 'Inventory: make draft');
  }));
  offs.push(on(findForm, 'submit', function (e) {
    e.preventDefault();
    findByCode(codeInput.value);
  }));
  offs.push(on(exportSel, 'click', exportSelected));
  offs.push(on(bulkAddBtn, 'click', startBulkAdd));
  if (photoBtn) {
    offs.push(on(photoBtn, 'click', function () {
      const st = S.photo;
      if (!st || !st.available) { ctx.toast(unavailableText(st) || 'Photo import is not available.', 'warn'); return; }
      openPhotoImport(ctx, {status: st});
    }));
  }
  if (dupsBtn) offs.push(on(dupsBtn, 'click', function () { openDuplicatesDialog(ctx); }));
  offs.push(on(csvAll, 'click', function () { more.open = false; }));
  offs.push(on(more, 'keydown', function (e) {
    if (e.key === 'Escape' && more.open) { e.preventDefault(); e.stopPropagation(); more.open = false; more.querySelector('summary').focus(); }
  }));
  offs.push(on(document, 'pointerdown', function (e) { if (more.open && !more.contains(e.target)) more.open = false; }, true));
  [[bulkStatus, 'status'], [bulkCondition, 'condition'], [bulkContainer, 'container'], [bulkRoom, 'room'], [bulkLoc, 'location']].forEach(function (b) {
    offs.push(on(b[0], 'change', function () {
      const v = b[0].value;
      bulkApply(b[1], v).then(function () { b[0].value = ''; });
    }));
  });
  offs.push(on(markInstalled, 'click', markAllInstalled));
  offs.push(on(mergeSel, 'click', function () {
    const ids = selectedIds();
    if (ids.length > 21) { ctx.toast('Merge at most 21 devices at a time.', 'warn'); return; }
    openMergeDialog(ctx, ids).then(function (done) { if (done && table) table.clearSelection(); });
  }));
  offs.push(on(tableHost, 'click', function (e) {
    const ed = e.target.closest('.inv-edit[data-device]');
    if (ed) openForm(ed.getAttribute('data-device'), ed);
  }));

  function toggleQuick(k) {
    const next = S.quick.slice();
    const i = next.indexOf(k);
    if (i >= 0) next.splice(i, 1); else next.push(k);
    setQuick(next);
  }

  // The table waits for the project document; until then a table-shaped skeleton holds its place.
  let loadingNode = null;
  function start() {
    if (table || S.destroyed) return;
    if (!docReady()) {
      if (!loadingNode) { loadingNode = skeleton('table'); tableHost.appendChild(loadingNode); }
      return;
    }
    if (loadingNode) { loadingNode.remove(); loadingNode = null; }
    build();
    checkDuplicates();
    fetchSummary();
    fetchElsewhere();
  }

  function checkPhotoImport() {
    if (!photoBtn || !ctx.project) return;
    ctx.api.photoImportStatus(ctx.project).then(function (st) {
      if (S.destroyed) return;
      S.photo = st || null;
      photoBtn.hidden = !showEntry(st) || readOnly();
      if (st && st.available) photoBtn.removeAttribute('aria-disabled'); else photoBtn.setAttribute('aria-disabled', 'true');
      photoBtn.setAttribute('data-reason', (st && st.reason) || '');
    }, function () { if (!S.destroyed) { S.photo = null; photoBtn.hidden = true; } });
  }

  function onDoc() { if (!table) start(); else { refreshRows(); fetchSummarySoon(); } }
  function onRevision() { checkDuplicatesSoon(); fetchSummarySoon(); }
  function onMode() { checkPhotoImport(); if (!table) start(); else if (readOnly() !== builtReadOnly) build(); else refreshRows(); }
  store.addEventListener('doc', onDoc);
  store.addEventListener('room', onDoc);
  store.addEventListener('mode', onMode);
  store.addEventListener('revision', onRevision);
  offs.push(function () {
    store.removeEventListener('doc', onDoc);
    store.removeEventListener('room', onDoc);
    store.removeEventListener('mode', onMode);
    store.removeEventListener('revision', onRevision);
    if (dupsTimer) clearTimeout(dupsTimer);
    if (sumTimer) clearTimeout(sumTimer);
  });

  S.quick = parseQuick(query().quick);
  start();
  checkPhotoImport();

  return {
    destroy: function () {
      S.destroyed = true;
      offs.forEach(function (f) { f(); });
      if (table) { table.root.removeEventListener('dt:select', onSelect); table.destroy(); table = null; }
      if (S.csvAllUrl && typeof URL !== 'undefined' && URL.revokeObjectURL) URL.revokeObjectURL(S.csvAllUrl);
      el.innerHTML = '';
    },
    route: function (r) {
      if (!table || !r || r.view !== 'inventory') return;
      const qq = r.query || {};
      table.readUrl();
      const nq = parseQuick(qq.quick);
      if (quickString(nq) !== quickString(S.quick)) { S.quick = nq; refreshRows(); }
      table.setHighlight(qq.hl || null);
    },
    focus: function (sel) {
      const id = sel && (sel.device || sel.id);
      if (!id || !table) return;
      const row = tableHost.querySelector('tr[data-device="' + cssEsc(id) + '"]');
      if (row && row.scrollIntoView) row.scrollIntoView({block: 'center'});
    },
    getState: function () { return {room: S.scope, group: S.group}; },
    setState: function (s) {
      if (!s || !table) return;
      if (s.room === 'current' || s.room === '*' || s.room === '__shared') S.scope = s.room;
      S.group = !!s.group;
      setExtra();
      refreshRows();
    },
    _state: S,
    _table: function () { return table; },
    _openForm: openForm,
  };
}
