// Asset inventory page (/assets, SPEC §6.18): dashboard, the server-paged asset
// list, an asset's page, people and the catalog. Org-wide, so it needs no project
// and works for inventory-only accounts (global role none). Routes, query mapping
// and labels live in assets-core.js.
import { h, on } from './dom.js';
import { createApi } from './api.js';
import { createTable } from './datatable.js';
import {
  VIEWS, assetTabs, kitBlockedText, parseHash, buildHash, itemsQuery, tiles, statusOptions, labelMap, statusOf, money,
  formFields, formPatch, eventLine, itemActions, isOverdue, FILE_KINDS, FILE_ACCEPT, uploadKinds, fileSize, isImage,
  RECENT_PEOPLE_KEY, addRecent, checkoutBody, addDays, FIELD_TYPES, categoryBody, modelChoices,
  PICKLIST_NAMES, picklistBody, settingsPatch, MFA_ROLES, tagPreview, coverageRows, CONTRACT_STATUS, rackLabel, RACK_U_DEFAULT,
} from './assets-core.js';
import { viewStock, viewStockItem } from './assets-stock.js';
import { viewScan, labelsDialog } from './assets-scan.js';
import { exportButton, viewImport } from './assets-io.js';
import { maintenanceTab, logRepair } from './assets-maint.js';
import { viewKits, contentsTab, kitReturnDialog } from './assets-kits.js';
import { viewAudits } from './assets-audit.js';
import { viewContracts } from './assets-contracts.js';
import { viewLocations, moveDialog } from './assets-locations.js';
import { emailCard, notificationsDialog } from './assets-notify.js';
import { DAMAGE_TO, DAMAGE_TO_LABELS } from './notify-core.js';
import { sessionState } from './mfa-core.js';

const THEME_KEY = 'fathom.ui.theme';
const NOUN = { one: 'asset', many: 'assets' };
const S = {
  api: null, session: null, dash: null, catalog: null, route: null, caps: [], view: null, offs: [],
  labels: { category: {}, lifecycle: {}, condition: {}, department: {}, location: {}, disposal: {} },
};

function $(id) { return document.getElementById(id); }
function errMsg(e) { return (e && (e.message || String(e))) || 'Something went wrong'; }
function can(cap) { return S.caps.indexOf(cap) >= 0; }
function list(v) { return Array.isArray(v) ? v : []; }

function appRoot() {
  return location.pathname.replace(/assets\/?$/, '');
}

function smokeParam() {
  try { return new URLSearchParams(location.search).get('smoke') === '1'; } catch (e) { return false; }
}

let rendered = false;
function markRendered() {
  if (rendered || !smokeParam()) return;
  rendered = true;
  setTimeout(function () {
    document.documentElement.setAttribute('data-smoke', JSON.stringify({ ready: true, errors: window.__fathomErrors || [] }));
  }, 300);
}

function installErrorCapture() {
  if (window.__fathomErrors) return;
  window.__fathomErrors = [];
  function push(m) { window.__fathomErrors.push(String(m).slice(0, 500)); }
  window.addEventListener('error', function (e) { push((e && e.message) || 'error'); });
  window.addEventListener('unhandledrejection', function (e) { push('unhandled: ' + errMsg(e && e.reason)); });
}

function applyTheme() {
  let t = 'dark';
  try { t = window.localStorage.getItem(THEME_KEY) || 'dark'; } catch (e) { /* private mode */ }
  document.documentElement.setAttribute('data-theme', ['dark', 'light', 'system'].indexOf(t) >= 0 ? t : 'dark');
}

function toast(message, level) {
  const host = $('app-toasts');
  if (!host) return;
  const lv = level || 'info';
  const el = h('div', { class: 'app-toast ' + lv, role: lv === 'err' ? 'alert' : 'status' }, String(message));
  el.addEventListener('click', function () { el.remove(); });
  host.appendChild(el);
  setTimeout(function () { el.remove(); }, lv === 'err' ? 7000 : 4000);
}

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

// Modal with the shell's dialog classes. Each button: {label, primary, danger,
// run}; run() may return a promise, and a rejected one keeps the dialog open
// with the error shown above the buttons.
function dialog(o) {
  const opener = document.activeElement;
  const host = $('app-dialog');
  const titleId = 'as-dlg-' + Math.random().toString(36).slice(2, 8);
  const err = h('p', { class: 'as-dlg-err', role: 'alert', hidden: true });
  const footer = h('footer');
  const box = h('div', { class: 'app-dialog' + (o.wide ? ' wide' : ''), role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': titleId, id: o.id || null }, [
    h('header', null, [h('h2', { id: titleId }, o.title || ''), h('button', { class: 'icon ghost', type: 'button', 'aria-label': 'Close', onclick: function () { close(); } }, '\u00d7')]),
    h('div', { class: 'body' }, [o.body || null, err]),
    footer,
  ]);
  const back = h('div', { class: 'app-dialog-backdrop' }, box);
  function close() {
    document.removeEventListener('keydown', onKey, true);
    back.remove();
    if (opener && opener.focus) { try { opener.focus(); } catch (e) { /* gone */ } }
  }
  function onKey(e) {
    if (host.lastElementChild !== back) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key === 'Tab') {
      const f = Array.prototype.filter.call(box.querySelectorAll(FOCUSABLE), function (x) { return x.offsetParent !== null; });
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    }
  }
  (o.buttons || [{ label: 'Close' }]).forEach(function (b) {
    const btn = h('button', { type: 'button', class: (b.primary ? 'primary' : '') + (b.danger ? ' danger' : ''), 'data-act': b.act || null }, b.label);
    btn.addEventListener('click', function () {
      if (!b.run) { close(); return; }
      err.hidden = true;
      btn.disabled = true;
      Promise.resolve().then(b.run).then(function (keep) {
        btn.disabled = false;
        if (keep !== true) close();
      }, function (e) {
        btn.disabled = false;
        err.textContent = errMsg(e);
        err.hidden = false;
      });
    });
    footer.appendChild(btn);
  });
  back.addEventListener('pointerdown', function (e) { if (e.target === back) close(); });
  document.addEventListener('keydown', onKey, true);
  host.appendChild(back);
  setTimeout(function () {
    const auto = box.querySelector('[autofocus]') || box.querySelector('.body input,.body select,.body textarea') || box.querySelector('footer button.primary');
    if (auto) auto.focus();
  }, 20);
  return { close: close, box: box };
}

function field(label, control, hint) {
  return h('label', { class: 'as-field' }, [h('span', { class: 'as-field-l' }, label), control, hint ? h('span', { class: 'as-field-hint' }, hint) : null]);
}

function select(options, value, attrs) {
  const el = h('select', attrs || null, options.map(function (o) { return h('option', { value: o.value }, o.label); }));
  el.value = value == null ? '' : String(value);
  return el;
}

function blank(label) { return [{ value: '', label: label || '\u2014' }]; }

// ------------------------------------------------------------ catalog lookups

function categoryOptions() {
  return list(S.dash && S.catalog && S.catalog.categories).filter(function (c) { return !c.retired; })
    .map(function (c) { return { value: c.id, label: c.path || c.label }; })
    .sort(function (a, b) { return a.label.localeCompare(b.label); });
}

function locationOptions() {
  return list(S.dash && S.dash.locations).map(function (l) { return { value: l.id, label: S.labels.location[l.id] || l.name }; })
    .sort(function (a, b) { return a.label.localeCompare(b.label); });
}

function picklist(name) {
  const p = S.catalog && S.catalog.picklists && S.catalog.picklists[name];
  return list(p && p.values).filter(function (v) { return !v.retired; }).map(function (v) { return { value: v.id, label: v.label }; });
}

function recordOptions(kind) {
  return list(S.catalog && S.catalog[kind]).filter(function (r) { return !r.archived; }).map(function (r) { return { value: r.id, label: r.name }; });
}

function locationPaths(locs) {
  const byId = {};
  locs.forEach(function (l) { byId[l.id] = l; });
  const out = {};
  locs.forEach(function (l) {
    const names = [];
    let cur = l;
    const seen = {};
    while (cur && !seen[cur.id]) { seen[cur.id] = true; names.unshift(cur.name); cur = byId[cur.parent]; }
    out[l.id] = names.join(' \u203A ');
  });
  return out;
}

function refreshLabels() {
  const cat = S.catalog || {};
  S.labels.category = labelMap(cat.categories, 'id', 'path');
  S.labels.lifecycle = labelMap(cat.picklists && cat.picklists.lifecycle && cat.picklists.lifecycle.values);
  S.labels.condition = labelMap(cat.picklists && cat.picklists.condition && cat.picklists.condition.values);
  S.labels.disposal = labelMap(cat.picklists && cat.picklists.disposal_method && cat.picklists.disposal_method.values);
  S.labels.department = labelMap(cat.departments, 'id', 'name');
  S.labels.location = locationPaths(list(S.dash && S.dash.locations));
}

function loadShared() {
  return Promise.all([S.api.shelfDashboard(), S.api.shelfCatalog()]).then(function (res) {
    S.dash = res[0];
    S.catalog = res[1];
    S.caps = list(S.dash.inventory_caps);
    refreshLabels();
  });
}

// ------------------------------------------------------------ shell

function navigate(route, replace) {
  const hash = buildHash(route);
  if (replace) { history.replaceState(null, '', hash); onHash(); } else location.hash = hash;
}

function renderNav() {
  const nav = $('as-nav');
  nav.innerHTML = '';
  VIEWS.forEach(function (v) {
    if (v.cap && !can(v.cap)) return;
    const cur = S.route && S.route.view === v.key;
    nav.appendChild(h('a', { href: buildHash({ view: v.key }), class: 'as-nav-a' + (cur ? ' on' : ''), 'aria-current': cur ? 'page' : null, 'data-view': v.key }, v.label));
  });
  $('as-projects').hidden = !(S.dash && S.dash.projects);
  $('as-projects').setAttribute('href', appRoot());
  const who = $('as-who');
  who.textContent = S.dash ? (S.dash.username ? S.dash.username + ' \u00B7 ' : '') + (S.dash.inventory_role_label || S.dash.inventory_role) : '';
  $('as-signout').hidden = !(S.session && S.session.auth_enabled && S.session.user);
}

function unmount() {
  if (S.view && typeof S.view.destroy === 'function') { try { S.view.destroy(); } catch (e) { console.error(e); } }
  S.view = null;
  S.offs.forEach(function (f) { f(); });
  S.offs = [];
}

function onHash() {
  S.route = parseHash(location.hash);
  renderNav();
  unmount();
  const main = $('as-main');
  main.innerHTML = '';
  const r = S.route;
  let p;
  if (r.view === 'assets' && r.id) p = viewAsset(main, r);
  else if (r.view === 'assets') p = viewAssets(main, r);
  else if (r.view === 'kits') p = viewKits(main, stockUi());
  else if (r.view === 'audits') p = viewAudits(main, r, stockUi());
  else if (r.view === 'contracts') p = viewContracts(main, r, stockUi());
  else if (r.view === 'locations') p = viewLocations(main, r, stockUi());
  else if (r.view === 'stock' && r.id) p = viewStockItem(main, r, stockUi());
  else if (r.view === 'stock') p = viewStock(main, r, stockUi());
  else if (r.view === 'people') p = viewPeople(main);
  else if (r.view === 'me') p = viewMine(main);
  else if (r.view === 'catalog') p = viewCatalog(main, r);
  else if (r.view === 'scan') p = viewScan(main, r, scanUi());
  else if (r.view === 'import') p = can('edit') ? viewImport(main, r, stockUi()) : Promise.resolve(main.appendChild(errorCard({ message: 'Importing needs edit access to the inventory.' })));
  else p = viewDashboard(main);
  Promise.resolve(p).then(markRendered, function (e) {
    main.innerHTML = '';
    main.appendChild(errorCard(e, onHash));
    markRendered();
  });
}

function recordLabel(kind, id) {
  const rec = list(S.catalog && S.catalog[kind]).filter(function (x) { return x.id === id; })[0];
  return rec ? rec.name : (id || '');
}

function stockUi() {
  return {
    S: S, can: can, head: head, navigate: navigate, onHash: onHash, toast: toast, errMsg: errMsg, dl: dl, dialog: dialog, field: field,
    select: select, blank: blank, locationOptions: locationOptions, picklist: picklist, recordOptions: recordOptions, money: money, recordLabel: recordLabel,
    filesPanel: filesPanel, refreshLabels: refreshLabels, appRoot: appRoot,
    labels: function (items, stock) { labelsDialog(items, stock, stockUi()); },
    exportButton: function (entity, noun, getQuery) { return exportButton(entity, noun, getQuery, stockUi()); },
  };
}

function scanUi() {
  const ui = stockUi();
  ui.checkoutDialog = checkoutDialog;
  ui.checkinDialog = checkinDialog;
  ui.damageDialog = damageDialog;
  return ui;
}

function errorCard(e, retry) {
  return h('div', { class: 'as-card as-error', role: 'alert' }, [
    h('p', null, errMsg(e)),
    retry ? h('button', { type: 'button', onclick: retry }, 'Retry') : null,
  ]);
}

function head(title, sub, actions) {
  return h('div', { class: 'as-head' }, [
    h('div', { class: 'as-head-text' }, [h('h1', { class: 'as-title' }, title), sub ? h('p', { class: 'as-sub' }, sub) : null]),
    actions && actions.length ? h('div', { class: 'as-head-actions' }, actions) : null,
  ]);
}

// ------------------------------------------------------------ dashboard

function viewDashboard(main) {
  return S.api.shelfDashboard().then(function (d) {
    S.dash = d;
    refreshLabels();
    renderNav();
    const grid = h('div', { class: 'as-tiles', id: 'as-tiles' }, tiles(d).map(function (t) {
      return h('a', { class: 'as-tile' + (t.warn ? ' warn' : ''), href: t.href, 'data-k': t.key }, [
        h('span', { class: 'as-tile-n' }, String(t.n)), h('span', { class: 'as-tile-l' }, t.label),
        t.sub ? h('span', { class: 'as-tile-s' }, t.sub) : null,
      ]);
    }));
    const actions = [];
    if (can('edit')) actions.push(h('button', { type: 'button', class: 'primary', id: 'as-new', onclick: function () { newAsset(); } }, 'New asset'));
    main.appendChild(head('Inventory', d.counts.units + ' units across ' + d.counts.assets + ' assets', actions));
    main.appendChild(grid);
    main.appendChild(h('h2', { class: 'as-h2' }, 'Overdue'));
    const host = h('div', { class: 'as-tablehost' });
    main.appendChild(host);
    S.view = createTable(host, {
      key: 'as-overdue', scope: 'org', caption: 'Overdue check-outs', persist: false, search: false, csv: false, pageSizes: [10, 25],
      pageSize: 10, noun: { one: 'loan', many: 'loans' }, ids: { table: 'as-overdue' },
      empty: 'Nothing is overdue.',
      rows: d.overdue,
      columns: [
        { key: 'asset_tag', header: 'Tag' }, { key: 'name', header: 'Asset' }, { key: 'to', header: 'Borrower' }, { key: 'due', header: 'Due' },
      ],
      onRow: function (r) { navigate({ view: 'assets', id: r.id }); },
    });
  });
}

// ------------------------------------------------------------ asset list

function assetColumns() {
  const today = S.dash && (S.dash.overdue_before || S.dash.today);
  const cols = [
    { key: 'asset_tag', header: 'Tag', width: 110 },
    { key: 'name', header: 'Name', cell: function (r) { return h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: r.id }) }, r.name || '(unnamed)'); }, value: function (r) { return r.name; } },
    { key: 'category', header: 'Category', filterable: true, options: categoryOptions(), value: function (r) { return S.labels.category[r.category] || r.category; } },
    { key: 'manufacturer', header: 'Manufacturer', hideOnMobile: true },
    { key: 'model', header: 'Model', hideOnMobile: true },
    { key: 'serial', header: 'Serial', hideOnMobile: true, hidden: true },
    { key: 'location', header: 'Location', filterable: true, options: locationOptions(), value: function (r) { return r.location_path || ''; } },
    { key: 'status', header: 'Status', filterable: true, options: statusOptions(S.catalog && S.catalog.picklists && S.catalog.picklists.lifecycle && S.catalog.picklists.lifecycle.values),
      cell: function (r) { const st = statusOf(r, S.labels.lifecycle, today); return h('span', { class: 'as-chip ' + st.tone }, st.text); },
      value: function (r) { return statusOf(r, S.labels.lifecycle, today).text; } },
    { key: 'condition', header: 'Condition', filterable: true, options: picklist('condition'), hideOnMobile: true,
      value: function (r) { return S.labels.condition[r.condition] || r.condition || ''; } },
    { key: 'department', header: 'Department', filterable: true, options: recordOptions('departments'), sortable: false, hidden: true,
      value: function (r) { return S.labels.department[r.department] || r.department || ''; } },
    { key: 'warranty_until', header: 'Warranty until', hidden: true },
    { key: 'updated', header: 'Updated', hidden: true, value: function (r) { return String(r.updated || '').slice(0, 10); } },
  ];
  if (can('financial')) cols.push({ key: 'cost', header: 'Cost', align: 'right', hidden: true, value: function (r) { return money(r.cost, S.dash && S.dash.currency); } });
  return cols;
}

function viewAssets(main, r) {
  const archived = h('input', { type: 'checkbox', id: 'as-archived' });
  archived.checked = r.query.archived === '1';
  const actions = [h('label', { class: 'as-toggle' }, [archived, h('span', null, 'Archived too')])];
  if (can('edit')) actions.unshift(h('button', { type: 'button', class: 'primary', id: 'as-new', onclick: function () { newAsset(); } }, 'New asset'));
  actions.push(exportButton('assets', 'assets', function () { return itemsQuery(table.getState(), { archived: archived.checked ? '1' : '' }); }, stockUi()));
  main.appendChild(head('Assets', null, null));
  const host = h('div', { class: 'as-tablehost' });
  main.appendChild(host);
  let table = null;
  const bulk = can('edit') ? [
    { label: 'Move to\u2026', run: function (rows) { return batchMove(rows, function () { table.reload(); }); } },
    { label: 'Print labels', run: function (rows) { labelsDialog(rows.map(function (x) { return x.id; }), [], stockUi()); } },
    { label: 'Archive', danger: true, run: function (rows) {
      return S.api.batchShelfItems({ ids: rows.map(function (x) { return x.id; }), set: { archived: true } }).then(function (res) {
        toast('Archived ' + res.updated + ' ' + (res.updated === 1 ? 'asset' : 'assets'), 'ok');
        table.clearSelection();
        table.reload();
      }, function (e) { toast(errMsg(e), 'err'); });
    } },
  ] : [];
  table = createTable(host, {
    key: 'as-assets', scope: 'org', caption: 'Assets', columns: assetColumns(), noun: NOUN, cards: true,
    selectable: can('edit'), bulkActions: bulk, actions: actions,
    ids: { table: 'as-table', search: 'as-search', selectAll: 'as-select-all' },
    searchPlaceholder: 'Search tag, serial, name, model, borrower\u2026',
    rowAttrs: function (row) { return { 'data-item': row.id }; },
    url: {
      get: function () { return S.route.query; },
      set: function (patch) {
        const q = Object.assign({}, S.route.query);
        Object.keys(patch).forEach(function (k) { if (patch[k] === null || patch[k] === undefined || patch[k] === '') delete q[k]; else q[k] = patch[k]; });
        S.route.query = q;
        history.replaceState(null, '', buildHash(S.route));
      },
    },
    urlFilters: 'authoritative',
    remote: function (state) {
      return S.api.shelfItems(itemsQuery(state, { archived: archived.checked ? '1' : '' })).then(function (res) {
        return { rows: res.items, total: res.total, all: res.all };
      });
    },
    empty: function (st, info) {
      if (info.total === 0) return h('div', { class: 'as-empty' }, [h('p', null, 'No assets yet.'), can('edit') ? h('button', { type: 'button', class: 'primary', onclick: function () { newAsset(); } }, 'New asset') : null]);
      return h('p', null, 'No assets match. Clear the search or filters.');
    },
    onRow: function (row) { navigate({ view: 'assets', id: row.id }); },
  });
  S.view = table;
  S.offs.push(on(archived, 'change', function () {
    S.route.query = Object.assign({}, S.route.query, { archived: archived.checked ? '1' : '' });
    history.replaceState(null, '', buildHash(S.route));
    table.reload();
  }));
}

function batchMove(rows, done) {
  const loc = select(blank('Choose a location').concat(locationOptions()), '', { id: 'as-move-loc' });
  dialog({
    title: 'Move ' + rows.length + ' ' + (rows.length === 1 ? 'asset' : 'assets'),
    body: field('Location', loc),
    buttons: [{ label: 'Cancel' }, { label: 'Move', primary: true, act: 'move', run: function () {
      if (!loc.value) return Promise.reject(new Error('Choose a location'));
      return S.api.batchShelfItems({ ids: rows.map(function (x) { return x.id; }), set: { location: loc.value } }).then(function (res) {
        toast('Moved ' + res.updated + ' ' + (res.updated === 1 ? 'asset' : 'assets'), 'ok');
        done();
      });
    } }],
  });
}

// ------------------------------------------------------------ asset form

function control(f, value) {
  const attrs = { name: f.key, 'data-field': f.key, id: 'as-f-' + f.key };
  if (f.kind === 'category') return select(blank('From the model or kind').concat(categoryOptions()), value, attrs);
  if (f.kind === 'location') return select(blank().concat(locationOptions()), value, attrs);
  if (f.kind === 'department') return select(blank().concat(recordOptions('departments')), value, attrs);
  if (f.kind === 'condition') return select(blank().concat(picklist('condition')), value, attrs);
  if (f.kind === 'lifecycle') {
    const opts = picklist('lifecycle').filter(function (o) { return o.value !== 'disposed' || can('manage') || value === 'disposed'; });
    return select(opts, value || 'in_stock', attrs);
  }
  if (f.kind === 'textarea') { const t = h('textarea', Object.assign({ rows: 3 }, attrs)); t.value = value == null ? '' : String(value); return t; }
  const input = h('input', Object.assign({
    type: f.kind === 'date' ? 'date' : 'text', inputmode: f.kind === 'int' ? 'numeric' : f.kind === 'money' ? 'decimal' : null,
    autocomplete: 'off', required: f.required || null,
  }, attrs));
  input.value = value == null ? '' : String(value);
  return input;
}

function readForm(box, fields) {
  const out = {};
  fields.forEach(function (f) {
    const el = box.querySelector('[data-field="' + f.key + '"]');
    if (el) out[f.key] = el.value;
  });
  return out;
}

function assetForm(item) {
  const fields = formFields(S.caps);
  const grid = h('div', { class: 'as-form' }, fields.map(function (f) {
    const wrap = field(f.label + (f.required ? ' *' : ''), control(f, item ? item[f.key] : (f.key === 'quantity' ? 1 : null)), f.hint);
    if (f.kind === 'textarea') wrap.classList.add('as-wide');
    return wrap;
  }));
  return { fields: fields, node: grid };
}

function newAsset() {
  const form = assetForm(null);
  const count = h('input', { type: 'text', inputmode: 'numeric', id: 'as-f-count', value: '1', autocomplete: 'off' });
  const models = h('datalist', { id: 'as-f-template-list' });
  const model = h('input', { type: 'text', id: 'as-f-template', list: 'as-f-template-list', autocomplete: 'off', placeholder: 'Search the equipment library' });
  let choices = [];
  function chosen() {
    const v = model.value.trim();
    return choices.filter(function (c) { return c.label === v || c.id === v; })[0] || null;
  }
  model.addEventListener('change', function () {
    const c = chosen();
    const name = form.node.querySelector('[data-field="name"]');
    if (c && name && !name.value.trim()) name.value = c.label.replace(/ \([^)]*\)$/, '');
  });
  S.api.library({ source: 'all' }).then(function (res) {
    choices = modelChoices(res.templates);
    choices.forEach(function (c) { models.appendChild(h('option', { value: c.label })); });
  }, function () { model.disabled = true; model.placeholder = 'The library needs a project role'; });
  const pick = h('div', { class: 'as-form' }, [field('From a model', h('span', null, [model, models]),
    'Manufacturer, model, category and specs come from the library model; values you enter win.')]);
  const extra = h('div', { class: 'as-form' }, [field('How many units', count, 'More than one adds that many units, each with its own tag.')]);
  const d = dialog({
    title: 'New asset', wide: true, id: 'as-new-dlg', body: h('div', null, [pick, form.node, extra]),
    buttons: [{ label: 'Cancel' }, { label: 'Add', primary: true, act: 'add', run: function () {
      const res = formPatch(form.fields, readForm(d.box, form.fields), null);
      if (res.error) return Promise.reject(new Error('Check ' + res.error.replace(/_/g, ' ')));
      if (model.value.trim()) {
        const c = chosen();
        if (!c) return Promise.reject(new Error('Pick a model from the list, or clear the model.'));
        res.patch.template = c.id;
      }
      const n = parseInt(count.value, 10) || 1;
      const call = n > 1 ? S.api.bulkShelfItems({ item: res.patch, count: n }) : S.api.createShelfItem(res.patch);
      return call.then(function (out) {
        const first = Array.isArray(out.items) ? out.items[0] : out;
        toast(n > 1 ? 'Added ' + n + ' assets' : 'Added ' + (first.asset_tag || first.name), 'ok');
        navigate({ view: 'assets', id: first.id });
      });
    } }],
  });
}

function editAsset(item, done) {
  const form = assetForm(item);
  const d = dialog({
    title: 'Edit ' + (item.asset_tag || item.name), wide: true, id: 'as-edit-dlg', body: form.node,
    buttons: [{ label: 'Cancel' }, { label: 'Save', primary: true, act: 'save', run: function () {
      const res = formPatch(form.fields, readForm(d.box, form.fields), item);
      if (res.error) return Promise.reject(new Error('Check ' + res.error.replace(/_/g, ' ')));
      if (!Object.keys(res.patch).length) return null;
      return S.api.updateShelfItem(item.id, res.patch).then(function () { toast('Saved', 'ok'); done(); });
    } }],
  });
}

// ------------------------------------------------------------ one asset

function dl(rows) {
  const out = h('dl', { class: 'as-dl' });
  rows.forEach(function (r) {
    if (r[1] === '' || r[1] === null || r[1] === undefined) return;
    out.appendChild(h('dt', null, r[0]));
    out.appendChild(h('dd', { 'data-k': r[2] || null }, r[1]));
  });
  return out;
}

function viewAsset(main, r) {
  return S.api.shelfItem(r.id).then(function (it) {
    const acts = itemActions(it, S.caps);
    const today = S.dash && (S.dash.overdue_before || S.dash.today);
    const st = statusOf(it, S.labels.lifecycle, today);
    const reload = function () { onHash(); };
    const buttons = [];
    function btn(id, label, fn, cls) { buttons.push(h('button', { type: 'button', id: id, class: cls || '', onclick: fn }, label)); }
    if (acts.checkout) btn('as-checkout', 'Check out', function () { checkoutDialog(it, reload); }, 'primary');
    if (acts.checkin) btn('as-checkin', 'Check in', function () { checkinDialog(it, reload); }, 'primary');
    if (acts.edit) btn('as-edit', 'Edit', function () { editAsset(it, reload); });
    if (acts.move) btn('as-move', 'Move', function () { moveDialog(it, stockUi(), reload); });
    if (acts.damage) btn('as-damage', 'Report damage', function () { damageDialog(it, reload); });
    if (acts.repair) btn('as-log-repair', 'Log repair', function () { logRepair(it, stockUi(), reload); });
    if (acts.decide) btn('as-decide', 'Decide disposal', function () { decideDialog(it, reload); });
    if (acts.dispose) btn('as-dispose', 'Request disposal', function () { disposeDialog(it, reload); });
    if (acts.clone) btn('as-clone', 'Duplicate', function () { cloneDialog(it); });
    if (acts.archive) btn('as-archive', 'Archive', function () { S.api.updateShelfItem(it.id, { archived: true }).then(reload, function (e) { toast(errMsg(e), 'err'); }); });
    if (acts.restore) btn('as-restore', 'Restore', function () { S.api.updateShelfItem(it.id, { archived: false }).then(reload, function (e) { toast(errMsg(e), 'err'); }); });
    btn('as-label', 'Print label', function () { labelsDialog([it.id], [], stockUi()); });
    btn('as-copy-link', 'Copy link', function () {
      const link = S.api.shelfLink(it.id);
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(link).then(function () { toast('Link copied', 'ok'); }, function () { toast(link); });
      else toast(link);
    });

    main.appendChild(h('a', { class: 'as-back', href: buildHash({ view: 'assets' }) }, '\u2039 Assets'));
    const title = h('div', { class: 'as-asset-head', id: 'as-asset', 'data-item': it.id }, [
      it.photo ? h('a', { class: 'as-photo-link', href: buildHash({ view: 'assets', id: it.id, tab: 'files' }), 'aria-label': 'Photos and files' },
        h('img', { class: 'as-photo', id: 'as-photo', src: S.api.inventoryFileUrl(it.photo, 'photo'), alt: '' })) : null,
      h('div', { class: 'as-head-text' }, [
        h('h1', { class: 'as-title' }, [it.asset_tag ? h('span', { class: 'as-tag' }, it.asset_tag) : null, it.name || '(unnamed)']),
        h('p', { class: 'as-sub' }, [h('span', { class: 'as-chip ' + st.tone, id: 'as-status' }, st.text), it.archived ? h('span', { class: 'as-chip muted' }, 'Archived') : null,
          ' ', [it.manufacturer, it.model].filter(Boolean).join(' ')]),
        it.kit_of ? h('p', { class: 'as-sub', id: 'as-kit-of' }, ['Part of kit ', h('a', { href: buildHash({ view: 'assets', id: it.kit_of.id, tab: 'contents' }) },
          [it.kit_of.asset_tag, it.kit_of.name].filter(Boolean).join(' ')), it.kit_of.out ? ' \u00B7 out with the kit' : '']) : null,
      ]),
      h('div', { class: 'as-head-actions' }, buttons),
    ]);
    main.appendChild(title);
    const tabs = h('nav', { class: 'as-tabs', 'aria-label': 'Asset sections' }, assetTabs(it).map(function (t) {
      const cur = r.tab === t.key;
      return h('a', { href: buildHash({ view: 'assets', id: it.id, tab: t.key }), class: 'as-tab' + (cur ? ' on' : ''), 'aria-current': cur ? 'page' : null, 'data-tab': t.key }, t.label);
    }));
    main.appendChild(tabs);
    const body = h('div', { class: 'as-tabbody' });
    main.appendChild(body);
    if (r.tab === 'history') return historyTab(body, it);
    if (r.tab === 'maintenance') return maintenanceTab(body, it, stockUi());
    if (r.tab === 'contents' && it.is_kit) return contentsTab(body, it, stockUi());
    if (r.tab === 'files') {
      const own = filesPanel(body, 'items', it.id, { photo: it.photo || '', changed: reload });
      if (!it.template) return own;
      return Promise.all([own, filesPanel(body, 'models', it.template, {
        title: 'Model documents', hint: 'Shared by every ' + ([it.manufacturer, it.model].filter(Boolean).join(' ') || it.template) + ': manuals, spec sheets.',
      })]);
    }
    overviewTab(body, it);
    return null;
  }, function (e) {
    if (e && e.status === 404) {
      main.appendChild(h('div', { class: 'as-card' }, [h('h1', { class: 'as-title' }, 'No such asset'), h('p', null, 'It may have been deleted.'),
        h('a', { href: buildHash({ view: 'assets' }) }, 'Back to assets')]));
      return null;
    }
    throw e;
  });
}

function overviewTab(body, it) {
  const a = it.assignment || {};
  const disp = it.disposal || {};
  const today = S.dash && (S.dash.overdue_before || S.dash.today);
  const cur = S.dash && S.dash.currency;
  body.appendChild(h('div', { class: 'as-cols' }, [
    h('section', { class: 'as-card' }, [h('h2', { class: 'as-h2' }, 'Details'), dl([
      ['Category', S.labels.category[it.category] || it.category, 'category'],
      ['Serial', it.serial, 'serial'], ['Quantity', (Number(it.quantity) || 1) > 1 ? String(it.quantity) : '', 'quantity'],
      ['Location', it.location_path, 'location'], ['Rack position', rackPosition(it), 'rack_u'], ['Department', S.labels.department[it.department] || it.department, 'department'],
      ['Condition', S.labels.condition[it.condition] || it.condition, 'condition'], ['Owner', it.owner, 'owner'],
      ['Hostname', it.hostname], ['IP', it.ip], ['MAC', list(it.macs).join(', ')],
      ['Notes', it.notes, 'notes'],
    ])]),
    h('section', { class: 'as-card' }, [h('h2', { class: 'as-h2' }, 'Dates and money'), dl([
      ['Purchased', it.purchase_date], ['In service', it.in_service_date], ['Warranty until', it.warranty_until, 'warranty_until'], ['End of life', it.eol_date],
      ['Cost', money(it.cost, cur), 'cost'], ['Replacement cost', money(it.replacement_cost, cur), 'replacement_cost'],
      ['Vendor', it.vendor], ['PO', it.po], ['Invoice', it.invoice],
    ])]),
  ]));
  if (it.assignment) {
    body.appendChild(h('section', { class: 'as-card', id: 'as-loan' }, [h('h2', { class: 'as-h2' }, 'Checked out'), dl([
      ['To', a.to], ['Since', String(a.since || '').slice(0, 10)], ['Due', a.due ? a.due + (isOverdue(it, today) ? ' (overdue)' : '') : ''], ['Note', a.note],
    ])]));
  }
  if (disp.state) {
    body.appendChild(h('section', { class: 'as-card', id: 'as-disposal' }, [h('h2', { class: 'as-h2' }, 'Disposal'), dl([
      ['State', disp.state === 'requested' ? 'Waiting for a manager' : disp.state === 'approved' ? 'Approved' : 'Rejected'],
      ['Method', S.labels.disposal[disp.method] || disp.method], ['Reason', disp.reason], ['Requested by', disp.requested_by],
      ['Decided by', disp.decided_by], ['Date', disp.date], ['Note', disp.note],
    ])]));
  }
  const specs = it.specs || {};
  const keys = Object.keys(specs);
  if (keys.length) {
    const cat = list(S.catalog && S.catalog.categories).filter(function (c) { return c.id === it.category; })[0];
    const labels = labelMap(cat && cat.fields, 'key', 'label');
    body.appendChild(h('section', { class: 'as-card' }, [h('h2', { class: 'as-h2' }, 'Specifications'), dl(keys.map(function (k) {
      const v = specs[k];
      return [labels[k] || k.replace(/_/g, ' '), Array.isArray(v) ? v.join(', ') : typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v)];
    }))]));
  }
  const deps = list(it.allocation && it.allocation.deployments);
  if (deps.length || (it.allocation && it.allocation.hidden)) {
    body.appendChild(h('section', { class: 'as-card' }, [h('h2', { class: 'as-h2' }, 'In projects'), h('ul', { class: 'as-deps' }, deps.map(function (d) {
      return h('li', null, d.count + ' \u00D7 ' + (d.title || d.project) + (d.status ? ' (' + d.status + ')' : ''));
    }).concat(it.allocation.hidden ? [h('li', { class: 'as-muted' }, it.allocation.hidden + ' in projects you cannot see')] : []))]));
  }
  coverageCard(body, it);
}

function rackPosition(it) {
  const ru = it.rack_u;
  if (!ru) return '';
  const loc = list(S.dash && S.dash.locations).filter(function (l) { return l.id === it.location; })[0] || {};
  const units = loc.u_height || RACK_U_DEFAULT;
  return 'U' + rackLabel(units, loc.numbering, ru.u) + (ru.face === 'rear' ? ', rear' : ', front');
}

// Contracts and licences naming this asset (FR-AIM-71); hidden when there are none.
function coverageCard(body, it) {
  const card = h('section', { class: 'as-card', id: 'as-coverage', hidden: true }, [h('h2', { class: 'as-h2' }, 'Coverage')]);
  body.appendChild(card);
  S.api.shelfCoverage(it.id).then(function (cov) {
    const rows = coverageRows(cov);
    if (!rows.length) return;
    card.appendChild(h('ul', { class: 'as-cov' }, rows.map(function (r) {
      const st = CONTRACT_STATUS[r.status] || { text: r.status, tone: 'muted' };
      return h('li', { 'data-rec': r.id }, [
        h('a', { class: 'as-name', href: buildHash({ view: 'contracts', id: r.id }) }, r.name), ' ',
        h('span', { class: 'as-muted' }, r.what + (r.ends ? ' \u00B7 until ' + r.ends : '')), ' ',
        h('span', { class: 'as-chip ' + st.tone }, st.text),
      ]);
    })));
    card.hidden = false;
  }, function () { /* coverage is extra; the page stands without it */ });
}

function historyTab(body, it) {
  return S.api.shelfHistory(it.id).then(function (res) {
    const labels = {};
    formFields(S.caps).forEach(function (f) { labels[f.key] = f.label; });
    const rows = list(res.events).map(function (ev, i) { const l = eventLine(ev, labels); l.id = 'ev' + i; return l; });
    S.view = createTable(body, {
      key: 'as-history', scope: 'org', caption: 'History', persist: false, csv: false, rows: rows, noun: { one: 'event', many: 'events' },
      ids: { table: 'as-history' }, empty: 'No history yet.',
      columns: [{ key: 'when', header: 'When', width: 150 }, { key: 'title', header: 'What' }, { key: 'detail', header: 'Details', sortable: false }],
    });
  });
}

// Documents and photos on an asset, person or model (FR-AIM-15). opts.photo is
// the asset's header photo id; opts.changed runs after an upload or delete.
function filesPanel(host, entity, id, opts) {
  const o = opts || {};
  const kinds = uploadKinds(S.caps, entity);
  const kindLabels = labelMap(FILE_KINDS, 'value', 'label');
  const pre = entity === 'items' ? 'as-file' : 'as-' + entity + '-file';
  const wrap = h('div', { class: 'as-files', id: pre + 's-panel' });
  if (o.title) wrap.appendChild(h('h2', { class: 'as-h2' }, o.title));
  if (o.hint) wrap.appendChild(h('p', { class: 'as-muted' }, o.hint));
  host.appendChild(wrap);
  const actions = [];
  if (kinds.length) {
    const only = kinds.length === 1;
    const kind = select(only ? kinds : blank('Detect type').concat(kinds), only ? kinds[0].value : '', { id: pre + '-kind', 'aria-label': 'File type' });
    const input = h('input', { type: 'file', id: pre + '-input', multiple: true, accept: FILE_ACCEPT, hidden: true });
    const pick = h('button', { type: 'button', class: 'primary', id: pre + '-upload', onclick: function () { input.click(); } }, 'Upload');
    S.offs.push(on(input, 'change', function () {
      if (!input.files || !input.files.length) return;
      const files = Array.prototype.slice.call(input.files);
      input.value = '';
      pick.disabled = true;
      S.api.uploadInventoryFiles(entity, id, files, kind.value).then(function (res) {
        const n = list(res.files).length;
        toast('Uploaded ' + n + ' file' + (n === 1 ? '' : 's'), 'ok');
        if (o.changed) o.changed(); else load();
      }, function (e) { toast(errMsg(e), 'err'); }).then(function () { pick.disabled = false; });
    }));
    actions.push(kind, input, pick);
  }
  function remove(f) {
    dialog({
      title: 'Delete ' + f.name + '?', id: 'as-file-del-dlg',
      body: h('p', null, 'The file is removed for good. The history keeps a line saying it was deleted.'),
      buttons: [{ label: 'Cancel' }, { label: 'Delete', danger: true, primary: true, act: 'delete', run: function () {
        return S.api.deleteInventoryFile(f.id).then(function () { toast('Deleted', 'ok'); if (o.changed) o.changed(); else load(); });
      } }],
    });
  }
  function makePhoto(f) {
    S.api.setShelfPhoto(id, f.id).then(function () { toast('Header photo set', 'ok'); if (o.changed) o.changed(); }, function (e) { toast(errMsg(e), 'err'); });
  }
  const table = createTable(wrap, {
    key: 'as-files', scope: 'org', caption: o.title || 'Files', persist: false, csv: false, rows: [], noun: { one: 'file', many: 'files' },
    ids: { table: pre + 's' }, actions: actions, empty: kinds.length ? 'No files yet. Upload photos, manuals, invoices or warranties.' : 'No files yet.',
    rowAttrs: function (f) { return { 'data-att': f.id }; },
    columns: [
      { key: 'name', header: 'Name', value: function (f) { return f.name; }, cell: function (f) {
        const link = h('a', { href: S.api.inventoryFileUrl(f.id, f.name), target: '_blank', rel: 'noopener', class: 'as-file-name' }, [
          isImage(f) ? h('img', { class: 'as-thumb', src: S.api.inventoryFileUrl(f.id, f.name), alt: '', loading: 'lazy' }) : null, f.name]);
        return f.id === o.photo ? h('span', { class: 'as-file-cell' }, [link, h('span', { class: 'as-chip ok' }, 'Header photo')]) : link;
      } },
      { key: 'kind', header: 'Type', filterable: true, value: function (f) { return kindLabels[f.kind] || f.kind; } },
      { key: 'size', header: 'Size', align: 'right', value: function (f) { return f.size; }, cell: function (f) { return fileSize(f.size); } },
      { key: 'at', header: 'Added', width: 150, value: function (f) { return String(f.at || '').replace('T', ' ').slice(0, 16); } },
      { key: 'by', header: 'By', hideOnMobile: true },
      { key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (f) {
        const out = [];
        if (entity === 'items' && can('edit') && isImage(f) && f.id !== o.photo) out.push(h('button', { type: 'button', class: 'ghost', 'data-act': 'photo', onclick: function () { makePhoto(f); } }, 'Use as photo'));
        if (can('edit')) out.push(h('button', { type: 'button', class: 'ghost danger', 'data-act': 'delete', onclick: function () { remove(f); } }, 'Delete'));
        return h('span', { class: 'as-file-acts' }, out);
      } },
    ],
  });
  if (entity === 'items') S.view = table;
  function load() {
    table.setLoading(true);
    return S.api.inventoryFiles(entity, id).then(function (res) { table.setRows(list(res.files)); }, function (e) { table.setError(e, load); });
  }
  return load();
}

function readRecent() {
  try { const v = JSON.parse(window.localStorage.getItem(RECENT_PEOPLE_KEY) || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; }
}

function saveRecent(person) {
  try { window.localStorage.setItem(RECENT_PEOPLE_KEY, JSON.stringify(addRecent(readRecent(), person))); } catch (e) { /* private mode */ }
}

function checkoutDialog(it, done) {
  const days = Number(S.catalog && S.catalog.settings && S.catalog.settings.checkout_days) || 7;
  const today = (S.dash && S.dash.today) || new Date().toISOString().slice(0, 10);
  const to = h('input', { type: 'text', id: 'as-co-to', autocomplete: 'off', list: 'as-co-people', required: true, placeholder: 'Name' });
  const people = h('datalist', { id: 'as-co-people' });
  const dueIn = h('input', { type: 'date', id: 'as-co-due', value: addDays(today, days), min: today });
  const note = h('input', { type: 'text', id: 'as-co-note', autocomplete: 'off' });
  let rows = [];
  let picked = null;
  let leave = null;
  const kitNote = h('p', { class: 'as-warn-text', id: 'as-co-kit', hidden: true });
  const quick = h('div', { class: 'as-quick', id: 'as-co-recent' });
  function pick(p) { return function () { picked = p; to.value = p.name; to.focus(); }; }
  const me = S.dash && S.dash.me;
  if (me) quick.appendChild(h('button', { type: 'button', id: 'as-co-me', class: 'as-pill', onclick: pick(me) }, 'Me'));
  readRecent().forEach(function (p) {
    if (me && p.id === me.id) return;
    quick.appendChild(h('button', { type: 'button', class: 'as-pill', 'data-person': p.id, onclick: pick(p) }, p.name));
  });
  const loaded = S.api.people().then(function (res) {
    rows = list(res.people);
    rows.forEach(function (p) { people.appendChild(h('option', { value: p.name })); });
  }, function () { /* free text still works */ });
  dialog({
    title: 'Check out ' + (it.asset_tag || it.name), id: 'as-co-dlg',
    body: h('div', null, [quick.childNodes.length ? quick : null, h('div', { class: 'as-form' }, [field('To', to, 'A person on the People list, or any name.'), people, field('Due back', dueIn, 'Clear it for no due date.'), field('Note', note)]), kitNote]),
    buttons: [{ label: 'Cancel' }, { label: 'Check out', primary: true, act: 'checkout', run: function () {
      if (!to.value.trim()) return Promise.reject(new Error('Say who it is checked out to'));
      let body;
      return loaded.then(function () {
        const known = picked && to.value.trim() === picked.name ? rows.concat([picked]) : rows;
        body = checkoutBody(known, to.value, dueIn.value, note.value);
        if (leave) body.leave_behind = leave;
        return S.api.checkoutShelfItem(it.id, body);
      }).catch(function (e) {
        if (e && e.code === 'kit_not_ready') {
          leave = (e.details.items || []).map(function (b) { return b.id; });
          kitNote.textContent = 'Not ready: ' + kitBlockedText(e.details) + '. Press Check out again to leave them behind.';
          kitNote.hidden = false;
          throw new Error('Part of the kit is not ready');
        }
        if (e && e.code === 'double_booked' && window.confirm(errMsg(e) + '\n\nCheck it out anyway?')) return S.api.checkoutShelfItem(it.id, Object.assign(body, { force: true }));
        throw e;
      }).then(function (out) {
        const a = (out && out.assignment) || {};
        if (a.person) saveRecent({ id: a.person, name: a.to });
        toast('Checked out to ' + (a.to || body.to), 'ok');
        done();
      });
    } }],
  });
}

function checkinDialog(it, done) {
  if (it.is_kit) return kitReturnDialog(it, stockUi(), done);
  const loc = select(blank('Where it was').concat(locationOptions()), '', { id: 'as-ci-loc' });
  const cond = select(blank('Unchanged').concat(picklist('condition')), '', { id: 'as-ci-cond' });
  const damaged = h('input', { type: 'checkbox', id: 'as-ci-damaged' });
  const note = h('input', { type: 'text', id: 'as-ci-note', autocomplete: 'off' });
  const noteLabel = h('span', { class: 'as-field-l' }, 'Note');
  function sync() {
    const bad = damaged.checked || cond.value === 'broken';
    noteLabel.textContent = bad ? 'What is damaged *' : 'Note';
    cond.disabled = damaged.checked;
  }
  S.offs.push(on(damaged, 'change', sync), on(cond, 'change', sync));
  dialog({
    title: 'Check in ' + (it.asset_tag || it.name), id: 'as-ci-dlg',
    body: h('div', null, [
      h('label', { class: 'as-toggle as-ci-bad' }, [damaged, h('span', null, 'Came back damaged (goes to repair)')]),
      h('div', { class: 'as-form' }, [field('Location', loc), field('Condition', cond), h('label', { class: 'as-field' }, [noteLabel, note])]),
    ]),
    buttons: [{ label: 'Cancel' }, { label: 'Check in', primary: true, act: 'checkin', run: function () {
      const body = { location: loc.value, condition: damaged.checked ? '' : cond.value, note: note.value.trim() };
      if (damaged.checked) body.damaged = true;
      return S.api.checkinShelfItem(it.id, body).then(function () { toast(damaged.checked ? 'Checked in and sent to repair' : 'Checked in', 'ok'); done(); });
    } }],
  });
}

function damageDialog(it, done) {
  const note = h('textarea', { id: 'as-dmg-note', rows: 3 });
  const photos = h('input', { type: 'file', id: 'as-dmg-photo', multiple: true, accept: 'image/*' });
  dialog({
    title: 'Report damage', id: 'as-dmg-dlg',
    body: h('div', null, [h('p', { class: 'as-muted' }, 'Marks it Damaged and In repair.'), field('What happened', note), field('Photos', photos, 'Optional. Taken now or from the library.')]),
    buttons: [{ label: 'Cancel' }, { label: 'Report', primary: true, act: 'damage', run: function () {
      const files = Array.prototype.slice.call(photos.files || []);
      return S.api.reportDamage(it.id, { note: note.value.trim() }).then(function () {
        if (!files.length) return null;
        return S.api.uploadInventoryFiles('items', it.id, files, 'damage').catch(function (e) { toast('The photos did not upload: ' + errMsg(e), 'err'); });
      }).then(function () { toast('Damage reported', 'ok'); done(); });
    } }],
  });
}

function disposeDialog(it, done) {
  const method = select(blank('Choose').concat(picklist('disposal_method')), '', { id: 'as-dsp-method' });
  const reason = h('textarea', { id: 'as-dsp-reason', rows: 3 });
  dialog({
    title: 'Request disposal', id: 'as-dsp-dlg',
    body: h('div', null, [h('p', { class: 'as-muted' }, 'A manager approves or rejects the request.'), field('Method', method), field('Reason', reason)]),
    buttons: [{ label: 'Cancel' }, { label: 'Request', primary: true, act: 'dispose', run: function () {
      return S.api.disposeShelfItem(it.id, { method: method.value, reason: reason.value.trim() }).then(function () { toast('Disposal requested', 'ok'); done(); });
    } }],
  });
}

function decideDialog(it, done) {
  const disp = it.disposal || {};
  const note = h('input', { type: 'text', id: 'as-dec-note', autocomplete: 'off' });
  function decide(approve) {
    return function () {
      return S.api.decideDisposal(it.id, { approve: approve, note: note.value.trim() }).then(function () { toast(approve ? 'Disposal approved' : 'Disposal rejected', 'ok'); done(); });
    };
  }
  dialog({
    title: 'Disposal request', id: 'as-dec-dlg',
    body: h('div', null, [dl([['Method', S.labels.disposal[disp.method] || disp.method], ['Reason', disp.reason], ['Requested by', disp.requested_by]]), field('Note', note)]),
    buttons: [{ label: 'Cancel' }, { label: 'Reject', act: 'reject', run: decide(false) }, { label: 'Approve', primary: true, act: 'approve', run: decide(true) }],
  });
}

function cloneDialog(it) {
  const count = h('input', { type: 'text', inputmode: 'numeric', id: 'as-cl-count', value: '1', autocomplete: 'off' });
  dialog({
    title: 'Duplicate ' + (it.asset_tag || it.name), id: 'as-cl-dlg',
    body: h('div', null, [h('p', { class: 'as-muted' }, 'Copies the model, category, location and specs; serial, tag and check-out stay behind.'), field('Copies', count)]),
    buttons: [{ label: 'Cancel' }, { label: 'Duplicate', primary: true, act: 'clone', run: function () {
      return S.api.cloneShelfItem(it.id, { count: parseInt(count.value, 10) || 1 }).then(function (res) {
        const items = list(res.items);
        toast('Added ' + items.length + ' ' + (items.length === 1 ? 'copy' : 'copies'), 'ok');
        if (items[0]) navigate({ view: 'assets', id: items[0].id });
      });
    } }],
  });
}

// ------------------------------------------------------------ people

function personDialog(p, done) {
  const name = h('input', { type: 'text', id: 'as-p-name', autocomplete: 'off', required: true });
  const email = h('input', { type: 'email', id: 'as-p-email', autocomplete: 'off' });
  const phone = h('input', { type: 'tel', id: 'as-p-phone', autocomplete: 'off' });
  const dept = select(blank().concat(recordOptions('departments')), p ? p.department : '', { id: 'as-p-dept' });
  const notes = h('textarea', { id: 'as-p-notes', rows: 2 });
  const login = can('edit') ? h('input', { type: 'text', id: 'as-p-user', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', placeholder: 'Fathom username' }) : null;
  if (login) login.value = (p && p.username) || '';
  name.value = (p && p.name) || '';
  email.value = (p && p.email) || '';
  phone.value = (p && p.phone) || '';
  notes.value = (p && p.notes) || '';
  const buttons = [{ label: 'Cancel' }];
  if (p && can('edit')) {
    buttons.push({ label: p.archived ? 'Restore' : 'Archive', act: 'archive', run: function () {
      return S.api.updatePerson(p.id, { archived: !p.archived }).then(done);
    } });
  }
  buttons.push({ label: p ? 'Save' : 'Add', primary: true, act: 'save', run: function () {
    const body = { name: name.value.trim(), email: email.value.trim(), phone: phone.value.trim(), department: dept.value, notes: notes.value.trim() };
    if (login) body.username = login.value.trim();
    return (p ? S.api.updatePerson(p.id, body) : S.api.createPerson(body)).then(function () { toast('Saved', 'ok'); done(); });
  } });
  const files = p ? h('div', { class: 'as-person-files' }) : null;
  dialog({
    title: p ? p.name : 'Add a person', id: 'as-person-dlg', wide: !!p,
    body: h('div', null, [h('div', { class: 'as-form' }, [field('Name *', name), field('Email', email), field('Phone', phone), field('Department', dept),
      login ? field('Login', login, 'Their Fathom login, so Check out \u2192 To me and My items work for them.') : null, field('Notes', notes)]), files]),
    buttons: buttons,
  });
  if (files) filesPanel(files, 'people', p.id, { title: 'Files', hint: 'Signed agreements, waivers, training records.' });
}

function viewMine(main) {
  return S.api.shelfMe().then(function (res) {
    const who = res.person ? res.person.name : (res.username || '');
    const prefs = h('button', { type: 'button', id: 'as-mine-notify', onclick: function () { notificationsDialog(stockUi()); } }, 'Notifications');
    main.appendChild(head('My items', who ? 'Checked out to ' + who + '.' : null, S.session && S.session.auth_enabled && S.session.user ? [prefs] : null));
    if (!res.person) {
      main.appendChild(h('p', { class: 'as-muted', id: 'as-mine-unlinked' }, 'Your login is not linked to a person on the People list, so only loans that name your login show here. ' +
        (can('edit') ? 'Link it on the People page.' : 'Ask an inventory manager to link it.')));
    }
    const host = h('div', { class: 'as-tablehost' });
    main.appendChild(host);
    const cols = [
      { key: 'asset_tag', header: 'Tag', width: 110, cell: function (r) { return h('a', { href: buildHash({ view: 'assets', id: r.id }) }, r.asset_tag || '\u2014'); }, value: function (r) { return r.asset_tag; } },
      { key: 'name', header: 'Name' },
      { key: 'category', header: 'Category', hideOnMobile: true, value: function (r) { return S.labels.category[r.category] || r.category || ''; } },
      { key: 'since', header: 'Since', hideOnMobile: true, value: function (r) { return String(r.since || '').slice(0, 10); } },
      { key: 'due', header: 'Due', value: function (r) { return r.due || ''; }, cell: function (r) {
        return r.overdue ? h('span', { class: 'as-chip warn' }, r.due + ' \u00B7 overdue') : (r.due || '\u2014');
      } },
    ];
    if (can('circulate')) {
      cols.push({ key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (r) {
        return h('button', { type: 'button', 'data-act': 'checkin', onclick: function (ev) {
          ev.stopPropagation();
          S.api.shelfItem(r.id).then(function (it) { checkinDialog(it, onHash); }, function (e) { toast(errMsg(e), 'err'); });
        } }, 'Check in');
      } });
    }
    S.view = createTable(host, {
      key: 'as-mine', scope: 'org', caption: 'My items', persist: false, rows: list(res.items), noun: { one: 'item', many: 'items' },
      ids: { table: 'as-mine' }, rowAttrs: function (r) { return { 'data-item': r.id }; }, rowClass: function (r) { return r.overdue ? 'as-late' : ''; },
      empty: 'Nothing checked out to you.', columns: cols,
      onRow: function (r) { navigate({ view: 'assets', id: r.id }); },
    });
  });
}

function viewPeople(main) {
  const archived = h('input', { type: 'checkbox', id: 'as-people-archived' });
  const actions = [h('label', { class: 'as-toggle' }, [archived, h('span', null, 'Archived too')])];
  if (can('circulate')) actions.unshift(h('button', { type: 'button', class: 'primary', id: 'as-add-person', onclick: function () { personDialog(null, load); } }, 'Add a person'));
  actions.push(exportButton('people', 'people', function () { return { archived: archived.checked ? '1' : '' }; }, stockUi()));
  main.appendChild(head('People', 'Borrowers and assignees. A person may have a Fathom login or not.', null));
  const host = h('div', { class: 'as-tablehost' });
  main.appendChild(host);
  const table = createTable(host, {
    key: 'as-people', scope: 'org', caption: 'People', noun: { one: 'person', many: 'people' }, actions: actions, rows: [],
    ids: { table: 'as-people' }, rowAttrs: function (p) { return { 'data-person': p.id }; },
    columns: [
      { key: 'name', header: 'Name' }, { key: 'email', header: 'Email' }, { key: 'phone', header: 'Phone', hideOnMobile: true },
      { key: 'department', header: 'Department', filterable: true, value: function (p) { return S.labels.department[p.department] || p.department || ''; } },
      { key: 'username', header: 'Login', hideOnMobile: true },
      { key: 'archived', header: 'Archived', hidden: true, value: function (p) { return p.archived ? 'Archived' : ''; } },
    ],
    empty: 'No people yet.',
    onRow: can('edit') ? function (p) { personDialog(p, load); } : null,
  });
  S.view = table;
  function load() {
    table.setLoading(true);
    return S.api.people({ archived: archived.checked }).then(function (res) { table.setRows(list(res.people)); }, function (e) { table.setError(e, load); });
  }
  S.offs.push(on(archived, 'change', load));
  return load();
}

// ------------------------------------------------------------ catalog

const CATALOG_TABS = [
  { key: 'categories', label: 'Categories' }, { key: 'departments', label: 'Departments' },
  { key: 'vendors', label: 'Vendors' }, { key: 'manufacturers', label: 'Manufacturers' },
  { key: 'picklists', label: 'Picklists' }, { key: 'settings', label: 'Settings' },
];

function viewCatalog(main, r) {
  const tab = CATALOG_TABS.some(function (t) { return t.key === r.query.t; }) ? r.query.t : 'categories';
  return S.api.shelfCatalog().then(function (cat) {
    S.catalog = cat;
    refreshLabels();
    main.appendChild(head('Catalog', 'Categories, records, picklists and settings used by the asset register.', null));
    main.appendChild(h('nav', { class: 'as-tabs', 'aria-label': 'Catalog sections' }, CATALOG_TABS.map(function (t) {
      return h('a', { href: buildHash({ view: 'catalog', query: { t: t.key } }), class: 'as-tab' + (t.key === tab ? ' on' : ''), 'aria-current': t.key === tab ? 'page' : null, 'data-tab': t.key }, t.label);
    })));
    if (tab === 'picklists') { picklistEditor(main, cat, r.query.p); return; }
    if (tab === 'settings') { settingsForm(main, cat); return; }
    const host = h('div', { class: 'as-tablehost' });
    main.appendChild(host);
    if (tab === 'categories') {
      const admin = can('configure');
      S.view = createTable(host, {
        key: 'as-categories', scope: 'org', caption: 'Categories', rows: list(cat.categories), noun: { one: 'category', many: 'categories' },
        ids: { table: 'as-categories' }, pageSize: 100,
        actions: admin ? [h('button', { type: 'button', class: 'primary', id: 'as-add-cat', onclick: function () { categoryDialog(null); } }, 'Add category')] : [],
        rowAttrs: function (c) { return { 'data-cat': c.id }; },
        onRow: admin ? function (c) { categoryDialog(c); } : null,
        columns: [
          { key: 'path', header: 'Category' }, { key: 'tag_prefix', header: 'Tag prefix' }, { key: 'tracking', header: 'Tracking', filterable: true },
          { key: 'fields', header: 'Own fields', align: 'right', value: function (c) { return list(c.fields).length; } },
          { key: 'retired', header: 'Retired', value: function (c) { return c.retired ? 'Retired' : ''; } },
        ],
      });
      return;
    }
    const addBtn = can('edit') ? h('button', { type: 'button', class: 'primary', id: 'as-add-record', onclick: function () { recordDialog(tab); } }, 'Add') : null;
    S.view = createTable(host, {
      key: 'as-' + tab, scope: 'org', caption: CATALOG_TABS.filter(function (t) { return t.key === tab; })[0].label, rows: list(cat[tab]),
      ids: { table: 'as-records' }, actions: addBtn ? [addBtn] : [],
      columns: [
        { key: 'name', header: 'Name' }, { key: 'id', header: 'Id', hideOnMobile: true },
        { key: 'contact', header: 'Contact', hideOnMobile: true, value: function (x) { return [x.email, x.phone, x.website].filter(Boolean).join(' \u00B7 '); } },
        { key: 'archived', header: 'Archived', value: function (x) { return x.archived ? 'Archived' : ''; } },
      ],
      empty: 'None yet.',
    });
  });
}

// Picklist values: relabel, add (extensible lists) and retire; system values carry behaviour and stay.
function picklistEditor(main, cat, wanted) {
  const name = PICKLIST_NAMES.some(function (p) { return p.key === wanted; }) ? wanted : PICKLIST_NAMES[0].key;
  const cur = (cat.picklists || {})[name] || { values: [] };
  const admin = can('configure');
  const pick = select(PICKLIST_NAMES.map(function (p) { return { value: p.key, label: p.label }; }), name, { id: 'as-pick-name' });
  S.offs.push(on(pick, 'change', function () { navigate({ view: 'catalog', query: { t: 'picklists', p: pick.value } }, true); }));
  const rowsEl = h('div', { class: 'as-pick-rows', id: 'as-pick-values', role: 'list' });
  const msg = h('p', { class: 'as-muted', id: 'as-pick-msg', role: 'status' });
  function addRow(v) {
    const label = h('input', { type: 'text', 'data-f': 'label', maxlength: 60, value: v ? v.label : '', disabled: !admin, 'aria-label': 'Label' });
    const retired = h('input', { type: 'checkbox', 'data-f': 'retired', disabled: !admin || !!(v && v.system) });
    retired.checked = !!(v && v.retired);
    const row = h('div', { class: 'as-pick-row', role: 'listitem', 'data-id': v ? v.id : '' }, [
      label,
      h('span', { class: 'as-pick-id as-muted' }, v ? v.id : 'new'),
      v && v.system ? h('span', { class: 'as-chip', title: 'Fathom relies on this value; it can be renamed but not retired.' }, 'Built in')
        : h('label', { class: 'as-toggle' }, [retired, h('span', null, 'Retired')]),
    ]);
    rowsEl.appendChild(row);
    return label;
  }
  list(cur.values).forEach(addRow);
  const buttons = [];
  if (admin && cur.extensible) {
    buttons.push(h('button', { type: 'button', id: 'as-pick-add', onclick: function () { addRow(null).focus(); } }, 'Add value'));
  }
  if (admin) {
    buttons.push(h('button', { type: 'button', class: 'primary', id: 'as-pick-save', onclick: function (ev) {
      const rows = Array.prototype.map.call(rowsEl.querySelectorAll('.as-pick-row'), function (row) {
        return { id: row.getAttribute('data-id'), label: row.querySelector('[data-f=label]').value,
          retired: !!(row.querySelector('[data-f=retired]') && row.querySelector('[data-f=retired]').checked) };
      });
      const res = picklistBody(cur, rows);
      if (res.error) { msg.textContent = res.error; return; }
      const btn = ev.currentTarget;
      btn.disabled = true;
      S.api.setPicklist(name, res.body).then(function () {
        toast('Saved', 'ok');
        return loadShared().then(onHash);
      }, function (e) { msg.textContent = (e && e.message) || 'Could not save.'; btn.disabled = false; });
    } }, 'Save'));
  }
  main.appendChild(h('section', { class: 'as-card as-pick', id: 'as-picklists' }, [
    field('List', pick),
    h('p', { class: 'as-muted' }, cur.extensible ? 'Rename values, add new ones or retire those you no longer use. Retired values stay on existing records.'
      : 'This list has fixed values that Fathom relies on; you can rename them.'),
    rowsEl, msg, h('div', { class: 'as-imp-actions' }, buttons),
  ]));
}

function settingsForm(main, cat) {
  const cur = cat.settings || {};
  const tags = cur.tags || {};
  const admin = can('configure');
  function num(id, value, min, max) { return h('input', { type: 'number', id: id, min: min, max: max, step: 1, value: value, disabled: !admin, inputmode: 'numeric' }); }
  const pad = num('as-set-pad', tags.pad, 3, 8);
  const sep = select([{ value: '-', label: 'Dash (AV-00001)' }, { value: '.', label: 'Dot (AV.00001)' }, { value: '', label: 'None (AV00001)' }],
    tags.separator === undefined ? '-' : tags.separator, { id: 'as-set-sep', disabled: !admin });
  const auto = h('input', { type: 'checkbox', id: 'as-set-auto', disabled: !admin });
  auto.checked = tags.auto !== false;
  const threshold = h('input', { type: 'number', id: 'as-set-threshold', min: 0, step: 'any', value: cur.serialize_threshold, disabled: !admin, inputmode: 'decimal' });
  const currency = h('input', { type: 'text', id: 'as-set-currency', maxlength: 3, value: cur.currency || 'USD', disabled: !admin, autocomplete: 'off', style: 'text-transform: uppercase' });
  const checkout = num('as-set-checkout', cur.checkout_days, 1, 365);
  const grace = num('as-set-grace', cur.overdue_grace_days, 0, 90);
  const audit = num('as-set-audit', cur.audit_days || 180, 30, 3650);
  const nt = cur.notify || {};
  const hours = [];
  for (let i = 0; i < 24; i++) hours.push({ value: String(i), label: (i < 10 ? '0' : '') + i + ':00' });
  const hour = select(hours, nt.hour === undefined ? 7 : nt.hour, { id: 'as-set-hour', disabled: !admin });
  const reminders = h('input', { type: 'checkbox', id: 'as-set-reminders', disabled: !admin });
  reminders.checked = !!nt.borrower_reminders;
  const damageTo = select(DAMAGE_TO.map(function (k) { return { value: k, label: DAMAGE_TO_LABELS[k] }; }), nt.damage_to || 'managers', { id: 'as-set-damage-to', disabled: !admin });
  const mfaHad = (cur.mfa || {}).required_roles || [];
  const mfaBoxes = MFA_ROLES.map(function (r) {
    const box = h('input', { type: 'checkbox', id: 'as-set-mfa-' + r.value, 'data-mfa-role': r.value, disabled: !admin });
    box.checked = mfaHad.indexOf(r.value) >= 0;
    return h('label', { class: 'as-toggle' }, [box, h('span', null, r.label)]);
  });
  const preview = h('span', { class: 'as-muted', id: 'as-set-preview' });
  const msg = h('p', { class: 'as-muted', id: 'as-set-msg', role: 'status' });
  function values() {
    return { pad: pad.value, separator: sep.value, auto: auto.checked, serialize_threshold: threshold.value, currency: currency.value,
      checkout_days: checkout.value, overdue_grace_days: grace.value, audit_days: audit.value,
      notify_hour: hour.value, borrower_reminders: reminders.checked, damage_to: damageTo.value,
      mfa_roles: mfaBoxes.map(function (l) { return l.firstChild; }).filter(function (b) { return b.checked; }).map(function (b) { return b.getAttribute('data-mfa-role'); }) };
  }
  function showPreview() { preview.textContent = 'Next tag looks like ' + tagPreview({ pad: Number(pad.value) || tags.pad, separator: sep.value }, 'AV', 42); }
  [pad, sep].forEach(function (el) { S.offs.push(on(el, 'input', showPreview)); S.offs.push(on(el, 'change', showPreview)); });
  showPreview();
  const save = admin ? h('button', { type: 'button', class: 'primary', id: 'as-set-save', onclick: function (ev) {
    const res = settingsPatch(cur, values());
    if (res.error) { msg.textContent = res.error; return; }
    if (!Object.keys(res.patch).length) { msg.textContent = 'Nothing changed.'; return; }
    const btn = ev.currentTarget;
    btn.disabled = true;
    S.api.updateInventorySettings(res.patch).then(function () {
      toast('Settings saved', 'ok');
      return loadShared().then(onHash);
    }, function (e) { msg.textContent = (e && e.message) || 'Could not save.'; btn.disabled = false; });
  } }, 'Save settings') : null;
  main.appendChild(h('section', { class: 'as-card', id: 'as-settings' }, [
    h('h2', { class: 'as-h2' }, 'Asset tags'),
    h('div', { class: 'as-form' }, [
      field('Digits', pad, 'Zero-padded sequence length, 3 to 8.'), field('Separator', sep),
      h('label', { class: 'as-toggle as-wide' }, [auto, h('span', null, 'New assets get the next tag automatically')]), preview,
    ]),
    h('h2', { class: 'as-h2' }, 'Check-out and audits'),
    h('div', { class: 'as-form' }, [
      field('Default loan (days)', checkout, 'The due date offered when checking an item out.'),
      field('Overdue grace (days)', grace, 'Days after the due date before a loan counts as overdue.'),
      field('Audit every (days)', audit, 'Assets not audited for this long count as Not audited.'),
    ]),
    h('h2', { class: 'as-h2' }, 'Money'),
    h('div', { class: 'as-form' }, [
      field('Currency', currency, 'A 3-letter code such as USD.'),
      field('Track individually from', threshold, 'Guidance shown when adding models: items costing at least this much are usually tracked as assets rather than stock.'),
    ]),
    h('h2', { class: 'as-h2' }, 'Notifications'),
    h('div', { class: 'as-form' }, [
      field('Daily digest at', hour, 'Server time. Overdue loans, low stock and contracts or licences ending, to each person who asked for them.'),
      field('Damage reports go to', damageTo, 'Sent right away to those who have not turned them off.'),
      h('label', { class: 'as-toggle as-wide' }, [reminders, h('span', null, 'Remind borrowers by email once a day while a loan is overdue')]),
    ]),
    h('h2', { class: 'as-h2' }, 'Two-step sign-in'),
    h('p', { class: 'as-muted' }, 'These roles must use an authenticator app when signing in; they set it up at their next sign-in. Accounts from FATHOM_AUTH are exempt. Reset a lost phone under Settings \u203a Users or with fathom user mfa-reset.'),
    h('div', { class: 'as-form', id: 'as-set-mfa' }, mfaBoxes),
    msg, save ? h('div', { class: 'as-imp-actions' }, [save]) : h('p', { class: 'as-muted' }, 'Only inventory admins can change these settings.'),
  ]));
  if (admin) emailCard(main, stockUi());
}

function recordDialog(kind) {
  const name = h('input', { type: 'text', id: 'as-rec-name', autocomplete: 'off', required: true });
  dialog({
    title: 'Add to ' + kind, id: 'as-rec-dlg', body: field('Name', name),
    buttons: [{ label: 'Cancel' }, { label: 'Add', primary: true, act: 'add', run: function () {
      return S.api.createCatalogRecord(kind, { name: name.value.trim() }).then(function () { toast('Added', 'ok'); onHash(); });
    } }],
  });
}

// A category and its fieldset (inventory admin). Existing fields keep their key and type; they are
// retired, never removed, so stored values stay readable.
function categoryDialog(cat) {
  const label = h('input', { type: 'text', id: 'as-cat-label', autocomplete: 'off', required: true, value: cat ? cat.label : '' });
  const parent = select(blank('Top level').concat(list(S.catalog && S.catalog.categories).filter(function (c) { return !c.retired; })
    .map(function (c) { return { value: c.id, label: c.path }; })), cat ? cat.parent : '', { id: 'as-cat-parent', disabled: cat ? true : null });
  const tracking = select([{ value: '', label: 'Like its parent' }, { value: 'serialized', label: 'Assets (each unit tagged)' },
    { value: 'stock', label: 'Stock (counted)' }], cat ? cat.tracking_own || '' : '', { id: 'as-cat-tracking' });
  const prefix = h('input', { type: 'text', id: 'as-cat-prefix', autocomplete: 'off', maxlength: 4, value: cat ? cat.tag_prefix_own || '' : '',
    placeholder: cat && cat.tag_prefix ? cat.tag_prefix + ' (inherited)' : 'e.g. PJ' });
  const prefixHint = h('span');
  const syncPrefix = function () {
    const top = cat ? !cat.parent : !parent.value;
    prefix.disabled = !top;
    tracking.options[0].textContent = top ? 'Assets (the default)' : 'Like its parent';
    prefixHint.textContent = top ? 'New assets get tags like ' + (prefix.value.trim().toUpperCase() || (cat && cat.tag_prefix) || 'PJ') + '-00001.'
      : 'Sub-categories use the tag prefix of their top-level category.';
  };
  parent.addEventListener('change', syncPrefix);
  prefix.addEventListener('input', syncPrefix);
  syncPrefix();
  const rows = h('div', { class: 'as-cat-fields', id: 'as-cat-fields' });
  function fieldRow(f) {
    const old = !!(f && f.key);
    const r = h('div', { class: 'as-cat-field', 'data-key': old ? f.key : null }, [
      h('input', { type: 'text', 'data-f': 'label', 'aria-label': 'Field name', placeholder: 'Field name', autocomplete: 'off', value: old ? f.label : '' }),
      select(FIELD_TYPES, old ? f.type : 'text', { 'data-f': 'type', 'aria-label': 'Field type', disabled: old ? true : null }),
      h('input', { type: 'text', 'data-f': 'options', 'aria-label': 'Choices', placeholder: 'Choices, separated by commas', autocomplete: 'off',
        value: old && f.options ? f.options.join(', ') : '' }),
      h('input', { type: 'text', 'data-f': 'unit', 'aria-label': 'Unit', placeholder: 'Unit', autocomplete: 'off', maxlength: 12, value: old && f.unit ? f.unit : '' }),
      old ? h('label', { class: 'as-toggle' }, [h('input', { type: 'checkbox', 'data-f': 'retired', checked: !!f.retired }), h('span', null, 'Retired')]) : h('span'),
    ]);
    const type = r.querySelector('[data-f=type]');
    const opts = r.querySelector('[data-f=options]');
    const sync = function () { opts.hidden = !/select/.test(type.value); };
    type.addEventListener('change', sync);
    sync();
    rows.appendChild(r);
    return r;
  }
  list(cat && cat.fields).forEach(fieldRow);
  if (!cat) fieldRow(null);
  const inherited = cat ? list(cat.all_fields).filter(function (f) { return !list(cat.fields).some(function (o) { return o.key === f.key; }); }) : [];
  const add = h('button', { type: 'button', id: 'as-cat-addf', onclick: function () { fieldRow(null).querySelector('input').focus(); } }, 'Add a field');
  dialog({
    title: cat ? 'Edit ' + cat.path : 'Add a category', wide: true, id: 'as-cat-dlg',
    body: h('div', null, [
      h('div', { class: 'as-form' }, [field('Name', label), field('Inside', parent), field('Tracked as', tracking),
        field('Tag prefix', prefix, prefixHint)]),
      h('h3', { class: 'as-h2' }, 'Fields'),
      inherited.length ? h('p', { class: 'as-sub' }, 'Also has, from above: ' + inherited.map(function (f) { return f.label; }).join(', ') + '.') : null,
      rows, add,
    ]),
    buttons: [{ label: 'Cancel' }, { label: cat ? 'Save' : 'Add', primary: true, act: 'save', run: function () {
      const fields = Array.prototype.map.call(rows.children, function (r) {
        const get = function (k) { const el = r.querySelector('[data-f=' + k + ']'); return el ? (el.type === 'checkbox' ? el.checked : el.value) : ''; };
        return { key: r.getAttribute('data-key') || '', label: get('label'), type: get('type'), options: get('options'), unit: get('unit'), retired: get('retired') };
      });
      const res = categoryBody({ label: label.value, parent: parent.value, tracking: tracking.value, tag_prefix: prefix.disabled ? '' : prefix.value, fields: fields }, cat);
      if (res.error) return Promise.reject(new Error(res.error));
      const call = cat ? S.api.updateCategory(cat.id, res.body) : S.api.createCategory(res.body);
      return call.then(function () { toast(cat ? 'Saved' : 'Added ' + res.body.label, 'ok'); onHash(); });
    } }],
  });
}

// ------------------------------------------------------------ boot

function noAccess(main, e) {
  main.innerHTML = '';
  main.appendChild(h('div', { class: 'as-card as-noaccess', id: 'as-noaccess' }, [
    h('h1', { class: 'as-title' }, 'No inventory access'),
    h('p', null, e && e.status === 403 ? 'Your account has no inventory role. Ask an administrator to give you one.' : errMsg(e)),
  ]));
}

export function bootAssets() {
  installErrorCapture();
  applyTheme();
  S.api = createApi({ base: appRoot() });
  $('as-signout').addEventListener('click', function () {
    S.api.logout().then(function () { location.href = appRoot() + 'login'; }, function () { location.href = appRoot() + 'login'; });
  });
  return S.api.session().then(function (s) {
    S.session = s;
    if ((s.auth_enabled && !s.authenticated) || sessionState(s) === 'enrol') {
      location.href = appRoot() + 'login?' + (sessionState(s) === 'enrol' ? 'enrol=1&' : '') + 'next=' + encodeURIComponent(location.pathname + location.hash);
      return null;
    }
    return loadShared().then(function () {
      window.addEventListener('hashchange', onHash);
      onHash();
    });
  }).catch(function (e) {
    renderNav();
    noAccess($('as-main'), e);
    markRendered();
  });
}

if (typeof document !== 'undefined' && document.body && document.body.hasAttribute('data-fathom-assets')) bootAssets();
