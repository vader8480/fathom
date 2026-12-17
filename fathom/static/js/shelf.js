// Equipment shelf view (SPEC §6.17, FR-SHELF): the organisation-wide inventory and asset source of
// truth shared by every project, in the shared DataTable with live "installed / reserved / free" counts,
// conflict chips, categories, lifecycle and check-outs, archived items, an item dialog (where it is placed,
// who has it, history, Copy link, Place in this project, Check out / in, Edit, Archive, Delete for good)
// and a location tree editor. Shelf edits need the server-wide editor role;
// placing needs editor on the current project. Route: #/<project>/<room>/shelf[/<item>].
import {h, on} from './dom.js';
import {createTable} from './datatable.js';
import {emptyState, inlineError, skeleton} from './feedback.js';
import {
  availabilityText, deploymentLines, deviceHash, FIELD_LIMITS, fieldsFromRows, historyLines, isSerialized, itemPayload, rowsFromFields, labelOf, lifecycleOf, LIFECYCLES,
  locationOptions, macsFromText, roleAtLeast, shelfRows, shelfTotals, slugId, specLines, specPayload, STATE_HELP, STATUS_LABELS,
} from './shelf-core.js';
import {inventoryMode, openPlaceDialog, unassign} from './shelf-place.js';
import {shelfFieldsFromTemplate} from './model-lookup-core.js';

const ITEM_NOUN = {one: 'item', many: 'items'};
const FILTER_IDS = {category: 'shf-fl-category', kind: 'shf-f-kind', location: 'shf-f-location', condition: 'shf-f-condition', lifecycle: 'shf-fl-lifecycle', status: 'shf-f-status'};
const MOBILE_COLUMNS = ['name', 'available', 'status'];
const CONDITIONS = ['new', 'good', 'fair', 'poor', 'broken'];
const DEFAULT_HIDDEN = ['vendor', 'cost', 'id', 'asset_tag', 'hostname', 'macs', 'ip', 'owner', 'warranty', 'po'];
const LOCATION_KINDS = ['site', 'building', 'room', 'storage', 'rack', 'case', 'vehicle', 'other'];

function errMsg(e) { return (e && (e.message || String(e))) || 'Something went wrong'; }
function list(v) { return Array.isArray(v) ? v : []; }
function today() { return new Date().toISOString().slice(0, 10); }

export function mount(el, ctx) {
  const S = {data: null, error: null, archived: false, destroyed: false, openId: ''};
  const offs = [];
  let table = null;
  let builtKey = '';

  function invCan(cap) { return !!ctx.api && list(S.data && S.data.inventory_caps).indexOf(cap) >= 0; }
  function canEdit() { return invCan('edit'); }
  function canCirculate() { return invCan('circulate'); }
  function isAdmin() { return invCan('configure'); }
  function canPlace() { return !!ctx.api && !!ctx.store && !ctx.store.readOnly && roleAtLeast(ctx.role || 'none', 'editor'); }
  function route() { return ctx.route && typeof ctx.route === 'object' ? ctx.route : null; }
  function routed() { const r = route(); return !!r && r.view === 'shelf' && typeof ctx.setParams === 'function'; }
  function query() { const r = route(); return (r && r.query) || {}; }
  function items() { return list(S.data && S.data.items); }
  function itemById(id) { return items().filter(function (i) { return i.id === id; })[0] || null; }
  function conditions() { return list(S.data && S.data.conditions).length ? S.data.conditions : CONDITIONS; }
  function locKinds() { return list(S.data && S.data.location_kinds).length ? S.data.location_kinds : LOCATION_KINDS; }
  function categories() { return list(S.data && S.data.categories); }
  function lifecycles() { return list(S.data && S.data.lifecycles).length ? S.data.lifecycles : LIFECYCLES; }
  function catFields(id) { const c = categories().filter(function (x) { return x.id === id; })[0]; return c ? list(c.fields) : []; }
  function rows() { return shelfRows(items(), S.data, today()); }

  el.innerHTML = '';
  const summary = h('div', {id: 'shf-summary', class: 'shf-summary', 'aria-live': 'polite'});
  const tableHost = h('div', {class: 'shf-tablehost'});
  const root = h('div', {class: 'shf-root'}, [
    h('div', {class: 'shf-head'}, [
      h('h1', {class: 'shf-title'}, 'Equipment shelf'),
      h('p', {class: 'shf-sub', id: 'shf-help'}, 'Gear the whole organisation shares, outside any one project. ' + STATE_HELP),
      h('a', {class: 'shf-assets-link', id: 'shf-assets', href: 'assets'}, 'Open the asset inventory \u203A'),
    ]),
    summary, tableHost,
  ]);
  el.appendChild(root);

  const addBtn = h('button', {id: 'shf-add', type: 'button', class: 'shf-btn shf-primary', text: 'Add item\u2026'});
  const locBtn = h('button', {id: 'shf-locations', type: 'button', class: 'shf-btn', text: 'Locations\u2026'});
  const archBox = h('input', {type: 'checkbox', id: 'shf-archived'});
  const archLabel = h('label', {class: 'shf-toggle', for: 'shf-archived'}, [archBox, ' Show archived']);
  const archiveBtn = h('button', {id: 'shf-archive', type: 'button', class: 'shf-btn', text: 'Archive'});
  const restoreBtn = h('button', {id: 'shf-restore', type: 'button', class: 'shf-btn', text: 'Restore'});

  // ------------------------------------------------------------ data

  function load() {
    if (!ctx.api || !ctx.api.shelf) {
      S.error = new Error('The equipment shelf needs a connection to the server.');
      render();
      return Promise.resolve(null);
    }
    return ctx.api.shelf({archived: S.archived}).then(function (d) {
      if (S.destroyed) return null;
      S.data = d || {items: [], locations: []};
      S.error = null;
      render();
      return S.data;
    }, function (e) {
      if (S.destroyed) return null;
      S.error = e;
      render();
      return null;
    });
  }

  // ------------------------------------------------------------ summary + table

  function renderSummary() {
    const t = S.data && S.data.totals ? S.data.totals : shelfTotals(items());
    summary.innerHTML = '';
    [['items', 'Items', t.items], ['units', 'Units tracked', t.units], ['installed', 'Installed', t.installed],
      ['reserved', 'Reserved', t.reserved], ['checked_out', t.overdue ? 'Checked out (' + t.overdue + ' overdue)' : 'Checked out', t.checked_out],
      ['available', 'Free to use', t.available], ['conflicts', 'Conflicts', t.conflicts]].forEach(function (x) {
      const warn = (x[0] === 'conflicts' && x[2]) || (x[0] === 'checked_out' && t.overdue);
      summary.appendChild(h('div', {class: 'shf-tile' + (warn ? ' shf-tile-warn' : ''), 'data-k': x[0]}, [
        h('div', {class: 'shf-tile-n', text: String(x[2] || 0)}), h('div', {class: 'shf-tile-l', text: x[1]}),
      ]));
    });
  }

  const columns = [
    {key: 'name', header: 'Name', sticky: true, cell: function (r) {
      return h('button', {type: 'button', class: 'shf-name', 'data-item': r.id, text: r.name, onclick: function (e) { e.stopPropagation(); openItem(r.id); }});
    }},
    {key: 'category', header: 'Category', filterable: true},
    {key: 'kind', header: 'Kind', filterable: true},
    {key: 'make', header: 'Make / model'},
    {key: 'location', header: 'Location', filterable: true},
    {key: 'assigned_to', header: 'Checked out to', cell: function (r) {
      return r.assigned_to ? h('span', {class: r.overdue ? 'shf-overdue' : '', text: r.assigned_to + (r.overdue ? ' \u00b7 overdue' : '')}) : '';
    }},
    {key: 'lifecycle', header: 'Lifecycle', filterable: true},
    {key: 'condition', header: 'Condition', filterable: true},
    {key: 'serial', header: 'Serial'},
    {key: 'asset_tag', header: 'Asset tag'},
    {key: 'hostname', header: 'Hostname'},
    {key: 'macs', header: 'MAC'},
    {key: 'ip', header: 'IP'},
    {key: 'owner', header: 'Owner'},
    {key: 'warranty', header: 'Warranty until'},
    {key: 'po', header: 'PO'},
    {key: 'quantity', header: 'Qty', align: 'right', value: function (r) { return r.quantity; }},
    {key: 'allocated', header: 'Assigned', align: 'right', value: function (r) { return r.allocated; }},
    {key: 'installed', header: 'Installed', align: 'right', value: function (r) { return r.installed; }},
    {key: 'reserved', header: 'Reserved', align: 'right', value: function (r) { return r.reserved; }},
    {key: 'available', header: 'Free', align: 'right', value: function (r) { return r.available; },
      cell: function (r) { return h('span', {class: 'shf-free' + (r.available < 0 ? ' shf-neg' : ''), text: r.serialized ? availabilityText(r.item) : String(r.available)}); },
      csv: function (r) { return r.available; }},
    {key: 'status', header: 'Status', filterable: true, value: function (r) { return r.status_text; },
      cell: function (r) { return h('span', {class: 'shf-chip shf-chip-' + r.status, text: r.status_text}); }, csv: function (r) { return r.status_text; }},
    {key: 'placed', header: 'Placed in'},
    {key: 'vendor', header: 'Vendor'},
    {key: 'cost', header: 'Cost', align: 'right'},
    {key: 'id', header: 'Id'},
  ].map(function (c) {
    c.hideOnMobile = MOBILE_COLUMNS.indexOf(c.key) < 0;
    if (DEFAULT_HIDDEN.indexOf(c.key) >= 0) c.hidden = true;
    return c;
  });

  function emptyNode(state, info) {
    if (info && info.total > 0) {
      return h('div', {class: 'shf-empty'}, [
        h('p', {class: 'dt-empty-text', text: 'No items match these filters.'}),
        h('button', {type: 'button', class: 'dt-clear', onclick: function () { if (table) table.setState({q: '', filters: {}}); }}, 'Clear filters'),
      ]);
    }
    return emptyState({
      title: 'The shelf is empty.',
      text: canEdit() ? 'Add the gear your organisation owns once; any project can then place it and the shelf keeps count.' : 'Gear added to the shelf by an editor shows up here.',
      action: canEdit() ? {label: 'Add item\u2026', run: function () { openForm(null); }} : null,
    });
  }

  function urlBinding() {
    if (!routed()) return null;
    return {get: function () { return query(); }, set: function (patch) { ctx.setParams(patch, {replace: true}); }};
  }

  function build() {
    if (table) table.destroy();
    const edit = canEdit();
    builtKey = edit ? 'edit' : 'ro';
    table = createTable(tableHost, {
      key: 'shelf',
      scope: 'org',
      caption: 'Equipment shelf',
      columns: columns,
      rows: rows(),
      rowAttrs: function (r) { return {'data-item': r.id, 'data-status': r.status}; },
      selectable: edit,
      cards: true,
      noun: ITEM_NOUN,
      bulkActions: edit ? [archiveBtn, restoreBtn] : [],
      actions: (edit ? [addBtn, locBtn] : []).concat([archLabel]),
      ids: {table: 'shf-table', columns: 'shf-columns', csv: 'shf-csv', search: 'shf-filter', selectAll: 'shf-select-all', filters: FILTER_IDS},
      url: urlBinding(),
      csvName: 'equipment-shelf.csv',
      searchPlaceholder: 'Search the shelf',
      empty: emptyNode,
      onRow: function (r) { openItem(r.id); },
    });
  }

  let errorNode = null;
  let loadingNode = null;
  function render() {
    if (S.destroyed) return;
    if (errorNode) { errorNode.remove(); errorNode = null; }
    if (S.error && !S.data) {
      if (loadingNode) { loadingNode.remove(); loadingNode = null; }
      errorNode = inlineError(S.error, function () { S.error = null; load(); });
      tableHost.appendChild(errorNode);
      return;
    }
    if (!S.data) {
      if (!loadingNode) { loadingNode = skeleton('table'); tableHost.appendChild(loadingNode); }
      return;
    }
    if (loadingNode) { loadingNode.remove(); loadingNode = null; }
    renderSummary();
    if (!table || builtKey !== (canEdit() ? 'edit' : 'ro')) build();
    else table.setRows(rows());
    const want = (route() && route().view === 'shelf' && route().id) || '';
    if (want && want !== S.openId) openItem(want, {fromRoute: true});
  }

  // ------------------------------------------------------------ item dialog

  function setRouteId(id) {
    if (typeof ctx.navigateRoute === 'function' && routed()) ctx.navigateRoute({view: 'shelf', id: id || '', tab: '', sub: ''}, {replace: true});
  }

  function copyLink(item) {
    const link = ctx.api.shelfLink ? ctx.api.shelfLink(item.id) : item.id;
    const done = function () { ctx.toast('Copied ' + link, 'ok'); };
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(link).then(done, function () { ctx.toast(link, 'info'); });
    } else ctx.toast(link, 'info');
  }

  function openItem(id, opts) {
    const item = itemById(id);
    if (!item) {
      if (opts && opts.fromRoute && ctx.api && ctx.api.shelfItem) {
        S.openId = id;
        ctx.api.shelfItem(id).then(function (it) { if (!S.destroyed) showItem(it); }, function (e) { ctx.toast(errMsg(e), 'err'); setRouteId(''); S.openId = ''; });
      }
      return;
    }
    showItem(item);
  }

  function showItem(item) {
    S.openId = item.id;
    setRouteId(item.id);
    const mode = inventoryMode(ctx.store && ctx.store.doc);
    const rows = [];
    const add = function (k, v) { if (v !== undefined && v !== null && v !== '') rows.push(h('dt', null, k), h('dd', null, String(v))); };
    const cat = item.category || 'other';
    add('Category', labelOf(categories(), cat));
    add('Kind', item.kind);
    add('Lifecycle', labelOf(lifecycles(), lifecycleOf(item)));
    add('Make / model', [item.manufacturer, item.model].filter(Boolean).join(' '));
    add('Catalog template', item.template);
    add('Quantity', isSerialized(item) ? '1 (serialized)' : item.quantity);
    add('Serial', item.serial);
    add('Asset tag', item.asset_tag);
    add('Hostname', item.hostname);
    add('MAC', list(item.macs).join(', '));
    add('IP', item.ip);
    add('Condition', item.condition);
    add('Location', item.location_path);
    add('Owner', item.owner);
    specLines(catFields(cat), item.specs).forEach(function (l) { add(l.label, l.text); });
    add('Vendor', item.vendor);
    add('Cost', item.cost !== undefined ? item.cost + (item.currency ? ' ' + item.currency : '') : '');
    add('Purchased', item.purchase_date);
    add('PO', item.po);
    add('Warranty until', item.warranty_until);
    add('Notes', item.notes);
    Object.keys(item.fields || {}).forEach(function (k) { add(k, item.fields[k]); });
    add('Id', item.id);
    const st = item.archived ? 'archived' : (item.allocation && item.allocation.conflict === 'double_booked' ? 'double' : item.allocation && item.allocation.conflict ? 'over' : '');
    const lines = deploymentLines(item);
    const deps = h('ul', {id: 'shf-deployments', class: 'shf-deps'}, lines.length ? lines.map(function (l) {
      const label = h('span', null, [l.state === 'installed' || l.state === 'reserved' ? h('span', {class: 'shf-chip shf-chip-' + l.state, text: l.state === 'installed' ? 'Installed' : 'Reserved'}) : null, ' ', l.text]);
      if (l.project && l.device) {
        const link = h('a', {href: deviceHash(l.project, l.device), class: 'shf-dep-link'}, label);
        const mine = l.project === ctx.project && canPlace();
        return h('li', {class: l.draft ? 'shf-dep-draft' : ''}, [link, mine ? h('button', {
          type: 'button', class: 'shf-btn shf-unassign', 'data-device': l.device, 'aria-label': 'Unassign ' + l.text,
          onclick: function () {
            ctx.confirm('Unassign this device from the shelf? Its units go back on the shelf; the device, its cables and its place in the project stay.', {ok: 'Unassign'}).then(function (yes) {
              if (!yes) return;
              if (dlg) dlg.close(null);
              unassign(ctx, l.device, 'unlink').then(function (r) { if (r) load(); });
            });
          },
        }, 'Unassign') : null]);
      }
      return h('li', {class: l.hidden ? 'shf-dep-hidden' : ''}, label);
    }) : [h('li', {class: 'shf-muted'}, 'Not placed in any project.')]);
    let dlg = null;
    const act = function (id, label, fn, cls) {
      return h('button', {id: id, type: 'button', class: 'shf-btn' + (cls ? ' ' + cls : ''), onclick: function () { fn(); }}, label);
    };
    const actions = [act('shf-copy', 'Copy link', function () { copyLink(item); })];
    if (canPlace() && !item.archived) {
      actions.unshift(act('shf-place', 'Place in this project\u2026', function () {
        if (dlg) dlg.close(null);
        openPlaceDialog(ctx, item, {room: ctx.store && ctx.store.room, onUndo: load}).then(function (dev) { if (dev) load(); });
      }, 'shf-primary'));
    }
    const asg = item.assignment && typeof item.assignment === 'object' ? item.assignment : null;
    if (canCirculate() && !item.archived && asg) {
      actions.push(act('shf-checkin', 'Check in\u2026', function () { if (dlg) dlg.close(null); openCheckin(item); }, 'shf-primary'));
    } else if (canCirculate() && !item.archived && Number(item.quantity || 1) === 1) {
      actions.push(act('shf-checkout', 'Check out\u2026', function () { if (dlg) dlg.close(null); openCheckout(item); }));
    }
    if (canEdit()) {
      actions.push(act('shf-edit', 'Edit\u2026', function () { if (dlg) dlg.close(null); openForm(item); }));
      actions.push(act(item.archived ? 'shf-unarchive' : 'shf-archive-one', item.archived ? 'Restore' : 'Archive', function () {
        if (dlg) dlg.close(null);
        setArchived([item.id], !item.archived);
      }));
    }
    const placed = item.allocation ? item.allocation.allocated + item.allocation.draft + item.allocation.hidden : 0;
    if (isAdmin() && !placed) {
      actions.push(act('shf-purge', 'Delete for good', function () {
        ctx.confirm('Delete ' + item.name + ' from the shelf for good? This cannot be undone. Archive it instead to keep its history.', {danger: true, ok: 'Delete'}).then(function (yes) {
          if (!yes) return;
          if (dlg) dlg.close(null);
          ctx.api.purgeShelfItem(item.id).then(function () { ctx.toast('Deleted ' + item.name, 'ok'); load(); }, function (e) { ctx.toast(errMsg(e), 'err'); });
        });
      }, 'shf-danger'));
    }
    const overdue = asg && asg.due && asg.due < today();
    const assignment = asg ? h('p', {id: 'shf-assignment', class: 'shf-assignment' + (overdue ? ' shf-overdue' : '')}, [
      'Checked out to ', h('strong', null, asg.to || ''), asg.user ? ' (' + asg.user + ')' : '',
      asg.since ? ' since ' + String(asg.since).slice(0, 10) : '', asg.due ? ', due ' + asg.due + (overdue ? ' \u00b7 overdue' : '') : '',
      asg.note ? ' \u2014 ' + asg.note : '',
    ]) : null;
    const hist = h('ul', {id: 'shf-history', class: 'shf-history'}, [h('li', {class: 'shf-muted'}, 'Loading history\u2026')]);
    const histBox = h('details', {id: 'shf-history-box', class: 'shf-history-box'}, [h('summary', {class: 'shf-h'}, 'History'), hist]);
    let histLoaded = false;
    histBox.addEventListener('toggle', function () {
      if (histBox.open && !histLoaded) { histLoaded = true; loadHistory(item.id, hist); }
    });
    const body = h('div', {class: 'shf-detail', 'data-item': item.id}, [
      h('div', {class: 'shf-detail-top'}, [
        h('span', {class: 'shf-avail', text: availabilityText(item)}),
        st ? h('span', {class: 'shf-chip shf-chip-' + st, text: STATUS_LABELS[st]}) : null,
        mode === 'draft' ? h('span', {class: 'shf-chip shf-chip-draft', text: 'This project is a draft'}) : null,
      ]),
      assignment,
      h('h3', {class: 'shf-h'}, 'Placed in'),
      deps,
      h('dl', {class: 'shf-dl'}, rows),
      h('div', {class: 'shf-actions'}, actions),
      histBox,
    ]);
    ctx.openDialog({
      title: item.name || item.id,
      body: body,
      onOpen: function (d) { dlg = d; },
      onClose: function () { S.openId = ''; setRouteId(''); },
      buttons: [{label: 'Close', value: null}],
    });
  }

  function loadHistory(id, host) {
    if (!ctx.api || !ctx.api.shelfHistory) { host.innerHTML = ''; return; }
    ctx.api.shelfHistory(id).then(function (r) {
      if (S.destroyed) return;
      const lines = historyLines(r && r.events);
      host.innerHTML = '';
      if (!lines.length) host.appendChild(h('li', {class: 'shf-muted'}, 'No history yet.'));
      lines.forEach(function (l) {
        host.appendChild(h('li', {class: 'shf-ev', 'data-action': l.action}, [
          h('div', {class: 'shf-ev-head'}, [h('span', {class: 'shf-ev-text', text: l.text}),
            h('span', {class: 'shf-muted', text: ' \u00b7 ' + l.at.replace('T', ' ').replace('Z', ' UTC') + (l.by ? ' \u00b7 ' + l.by : '')})]),
          l.detail ? h('div', {class: 'shf-ev-detail', text: l.detail}) : null,
        ]));
      });
    }, function (e) { host.innerHTML = ''; host.appendChild(h('li', {class: 'shf-muted'}, errMsg(e))); });
  }

  // ------------------------------------------------------------ check out / check in

  function openCheckout(item, draft) {
    const f = Object.assign({to: '', user: '', due: '', location: '', note: ''}, draft || {});
    const input = function (key, attrs) {
      const el = h('input', Object.assign({id: 'shf-co-' + key, value: f[key], autocomplete: 'off'}, attrs || {}));
      el.addEventListener('input', function () { f[key] = el.value; });
      return el;
    };
    const locSel = h('select', {id: 'shf-co-location'}, [h('option', {value: ''}, 'Keep current location')].concat(locationOptions(S.data && S.data.locations).map(function (o) {
      return h('option', {value: o.id, selected: f.location === o.id}, o.path);
    })));
    locSel.addEventListener('change', function () { f.location = locSel.value; });
    const field = function (id, label, el) { return h('div', {class: 'shf-field'}, [h('label', {for: id}, label), el]); };
    const body = h('div', {class: 'shf-form'}, [
      h('p', {class: 'shf-hint'}, 'A checked-out unit is not free for projects until it is checked in.'),
      h('div', {class: 'shf-fields'}, [
        field('shf-co-to', 'Checked out to', input('to', {maxlength: 120, placeholder: 'Person or team', required: true})),
        field('shf-co-user', 'Fathom username (optional)', input('user', {maxlength: 64})),
        field('shf-co-due', 'Due back', input('due', {type: 'date'})),
        field('shf-co-location', 'Location', locSel),
      ]),
      field('shf-co-note', 'Note', input('note', {maxlength: 500})),
    ]);
    ctx.openDialog({
      title: 'Check out ' + (item.name || item.id), body: body,
      onOpen: function () { setTimeout(function () { const n = body.querySelector('#shf-co-to'); if (n) n.focus(); }, 20); },
      buttons: [{label: 'Cancel', value: null}, {label: 'Check out', primary: true, value: 'save'}],
    }).then(function (v) {
      if (v !== 'save') return;
      if (!f.to.trim()) { ctx.toast('Say who has the unit.', 'err'); openCheckout(item, f); return; }
      const send = function (force) {
        const payload = {to: f.to.trim()};
        ['user', 'due', 'location', 'note'].forEach(function (k) { if (String(f[k] || '').trim()) payload[k] = String(f[k]).trim(); });
        if (force) payload.force = true;
        return ctx.api.checkoutShelfItem(item.id, payload).then(function () {
          ctx.toast('Checked out to ' + payload.to, 'ok');
          load();
        }, function (e) {
          if (e && e.code === 'double_booked' && !force) {
            return ctx.confirm('This unit is placed in a live project. Check it out anyway? The shelf then shows it as double-booked.', {ok: 'Check out anyway'}).then(function (yes) {
              if (yes) return send(true);
              return null;
            });
          }
          ctx.toast(errMsg(e), 'err');
          openCheckout(item, f);
          return null;
        });
      };
      send(false);
    });
  }

  function openCheckin(item) {
    const f = {location: '', condition: '', note: ''};
    const locSel = h('select', {id: 'shf-ci-location'}, [h('option', {value: ''}, 'Keep current location')].concat(locationOptions(S.data && S.data.locations).map(function (o) {
      return h('option', {value: o.id}, o.path);
    })));
    locSel.addEventListener('change', function () { f.location = locSel.value; });
    const cond = h('select', {id: 'shf-ci-condition'}, [h('option', {value: ''}, 'Unchanged')].concat(conditions().map(function (c) { return h('option', {value: c}, c); })));
    cond.addEventListener('change', function () { f.condition = cond.value; });
    const note = h('input', {id: 'shf-ci-note', maxlength: 500, autocomplete: 'off'});
    note.addEventListener('input', function () { f.note = note.value; });
    const field = function (id, label, el) { return h('div', {class: 'shf-field'}, [h('label', {for: id}, label), el]); };
    const to = item.assignment && item.assignment.to ? item.assignment.to : '';
    ctx.openDialog({
      title: 'Check in ' + (item.name || item.id),
      body: h('div', {class: 'shf-form'}, [
        h('p', {class: 'shf-hint'}, 'Back from ' + to + '.'),
        h('div', {class: 'shf-fields'}, [field('shf-ci-location', 'Location', locSel), field('shf-ci-condition', 'Condition', cond)]),
        field('shf-ci-note', 'Note', note),
      ]),
      buttons: [{label: 'Cancel', value: null}, {label: 'Check in', primary: true, value: 'save'}],
    }).then(function (v) {
      if (v !== 'save') return;
      const payload = {};
      ['location', 'condition', 'note'].forEach(function (k) { if (String(f[k] || '').trim()) payload[k] = String(f[k]).trim(); });
      ctx.api.checkinShelfItem(item.id, payload).then(function () { ctx.toast('Checked in ' + (item.name || item.id), 'ok'); load(); },
        function (e) { ctx.toast(errMsg(e), 'err'); });
    });
  }

  // ------------------------------------------------------------ add / edit

  function openForm(item, draft) {
    const f = Object.assign({quantity: 1, kind: 'other', category: ''}, item || {}, draft || {});
    if (!f.fieldRows) f.fieldRows = rowsFromFields(f.fields);
    if (f.macsText === undefined) f.macsText = list(f.macs).join(', ');
    if (!f.specVals) f.specVals = Object.assign({}, f.specs || {});
    if (!f.lifecycle) f.lifecycle = 'in_stock';
    const vocab = ctx.vocab || {};
    const kinds = Object.keys(vocab.kinds || {}).sort();
    if (kinds.indexOf(f.kind) < 0) kinds.unshift(f.kind);
    const kindLabel = function (k) { const m = (vocab.kinds || {})[k]; return m ? m.label : k; };
    const input = function (key, attrs) {
      const el = h('input', Object.assign({id: 'shf-f-' + key, value: f[key] === undefined || f[key] === null ? '' : String(f[key]), autocomplete: 'off'}, attrs || {}));
      el.addEventListener('input', function () { f[key] = el.value; sync(); });
      return el;
    };
    const select = function (key, opts) {
      const el = h('select', {id: 'shf-f-' + key}, opts.map(function (o) { return h('option', {value: o[0], selected: String(f[key] || '') === o[0]}, o[1]); }));
      el.addEventListener('change', function () { f[key] = el.value; });
      return el;
    };
    const qty = input('quantity', {type: 'number', min: 1, step: 1, inputmode: 'numeric'});
    const qtyHint = h('div', {class: 'shf-hint', id: 'shf-qty-hint'});
    function sync() {
      const ser = isSerialized(Object.assign({}, f, {macs: macsFromText(f.macsText)}));
      qty.disabled = ser;
      if (ser) qty.value = '1';
      qtyHint.textContent = ser ? 'One identifiable unit. Add a pool without serial, asset tag, hostname or MAC for several identical units.' : 'Identical units in this pool.';
    }
    const kindSel = select('kind', kinds.map(function (k) { return [k, kindLabel(k)]; }));
    const catDefault = function (id) { const c = categories().filter(function (x) { return x.id === id; })[0]; return c ? c.default_kind : ''; };
    const catOpts = (item ? [] : [['', 'From kind']]).concat(categories().filter(function (c) {
      return c.tracking !== 'stock' && (!c.retired || c.id === f.category);
    }).map(function (c) { return [c.id, c.path || c.label]; }));
    const catSel = select('category', catOpts);
    const specHost = h('div', {class: 'shf-fields shf-specs', id: 'shf-specs'});
    function renderSpecs() {
      specHost.innerHTML = '';
      catFields(f.category).filter(function (sf) { return !sf.retired; }).forEach(function (sf) {
        const id = 'shf-spec-' + sf.key;
        const cur = f.specVals[sf.key];
        let el;
        if (sf.type === 'select') {
          el = h('select', {id: id}, [h('option', {value: ''}, '\u2014')].concat(list(sf.options).map(function (o) {
            return h('option', {value: o, selected: cur === o}, o.replace(/_/g, ' '));
          })));
          el.addEventListener('change', function () { f.specVals[sf.key] = el.value; });
        } else if (sf.type === 'bool') {
          el = h('select', {id: id}, [['', '\u2014'], ['true', 'Yes'], ['false', 'No']].map(function (o) {
            return h('option', {value: o[0], selected: String(cur === undefined || cur === null ? '' : cur) === o[0]}, o[1]);
          }));
          el.addEventListener('change', function () { f.specVals[sf.key] = el.value === '' ? null : el.value === 'true'; });
        } else {
          const t = sf.type === 'date' ? {type: 'date'} : (sf.type === 'int' || sf.type === 'number')
            ? {type: 'number', min: 0, step: sf.type === 'int' ? 1 : 'any', inputmode: sf.type === 'int' ? 'numeric' : 'decimal'} : {maxlength: 200};
          if (sf.type === 'multi_select') t.placeholder = list(sf.options).join(', ');
          el = h('input', Object.assign({id: id, value: cur === undefined || cur === null ? '' : (Array.isArray(cur) ? cur.join(', ') : String(cur)), autocomplete: 'off'}, t));
          el.addEventListener('input', function () { f.specVals[sf.key] = el.value; });
        }
        specHost.appendChild(h('div', {class: 'shf-field', 'data-spec': sf.key}, [h('label', {for: id}, sf.label + (sf.unit ? ' (' + sf.unit + ')' : '')), el]));
      });
      specWrap.hidden = !specHost.childNodes.length;
    }
    const specWrap = h('div', {class: 'shf-field'}, [h('span', {class: 'shf-label'}, 'Type details'), specHost]);
    catSel.addEventListener('change', function () {
      const prev = catDefault(f.category);
      f.category = catSel.value;
      const next = catDefault(f.category);
      if (next && (f.kind === 'other' || f.kind === prev)) {
        f.kind = next;
        if (!Array.prototype.some.call(kindSel.options, function (o) { return o.value === next; })) kindSel.appendChild(h('option', {value: next}, kindLabel(next)));
        kindSel.value = next;
      }
      renderSpecs();
    });
    const macs = h('input', {id: 'shf-f-macs', value: f.macsText, autocomplete: 'off', placeholder: 'aa:bb:cc:dd:ee:ff, \u2026'});
    macs.addEventListener('input', function () { f.macsText = macs.value; sync(); });
    const tpl = h('span', {class: 'shf-tpl', id: 'shf-f-template', text: f.template || 'None'});
    const pickBtn = h('button', {type: 'button', class: 'shf-btn', id: 'shf-f-pick', text: 'From catalog\u2026'});
    const lookupBtn = h('button', {type: 'button', class: 'shf-btn', id: 'shf-f-lookup', text: 'Look up with AI\u2026',
      title: 'Not in the catalog? Ask the language model to describe it; you check the answer before it is saved.'});
    const field = function (id, label, el, hint) { return h('div', {class: 'shf-field'}, [h('label', {for: id}, label), el, hint || null]); };
    const locOpts = [['', '\u2014']].concat(locationOptions(S.data && S.data.locations).map(function (o) { return [o.id, o.path]; }));
    const cfList = h('div', {class: 'shf-cfs', id: 'shf-cf-list'});
    function renderFields() {
      cfList.innerHTML = '';
      if (!f.fieldRows.length) cfList.appendChild(h('p', {class: 'shf-hint'}, 'No custom fields. Add one for a PO number, a bin or anything else you track.'));
      f.fieldRows.forEach(function (row, i) {
        const k = h('input', {type: 'text', class: 'shf-cf-key', value: row[0], maxlength: FIELD_LIMITS.key, placeholder: 'Field', 'aria-label': 'Field name ' + (i + 1)});
        const v = h('input', {type: 'text', class: 'shf-cf-val', value: row[1], maxlength: FIELD_LIMITS.value, placeholder: 'Value', 'aria-label': 'Field value ' + (i + 1)});
        k.addEventListener('input', function () { row[0] = k.value; });
        v.addEventListener('input', function () { row[1] = v.value; });
        const del = h('button', {type: 'button', class: 'shf-btn shf-danger shf-cf-del', 'aria-label': 'Remove field ' + (row[0] || i + 1), text: '\u00d7'});
        del.addEventListener('click', function () { f.fieldRows.splice(i, 1); renderFields(); });
        cfList.appendChild(h('div', {class: 'shf-cf', 'data-key': row[0]}, [k, v, del]));
      });
      cfAdd.disabled = f.fieldRows.length >= FIELD_LIMITS.keys;
    }
    const cfAdd = h('button', {type: 'button', class: 'shf-btn', id: 'shf-cf-add', text: 'Add field'});
    cfAdd.addEventListener('click', function () {
      f.fieldRows.push(['', '']);
      renderFields();
      const keys = cfList.querySelectorAll('.shf-cf-key');
      if (keys.length) keys[keys.length - 1].focus();
    });
    renderFields();
    const body = h('div', {class: 'shf-form'}, [
      h('div', {class: 'shf-fields'}, [
        field('shf-f-name', 'Name', input('name', {maxlength: 120})),
        field('shf-f-category', 'Category', catSel),
        field('shf-f-kind', 'Kind (when placed in a project)', kindSel),
        field('shf-f-lifecycle', 'Lifecycle', select('lifecycle', lifecycles().map(function (l) { return [l.id, l.label]; }))),
        field('shf-f-manufacturer', 'Manufacturer', input('manufacturer', {maxlength: 120})),
        field('shf-f-model', 'Model', input('model', {maxlength: 120})),
        h('div', {class: 'shf-field'}, [h('span', {class: 'shf-label'}, 'Catalog template'), h('div', {class: 'shf-row'}, [tpl, pickBtn, lookupBtn])]),
        field('shf-f-quantity', 'Quantity', qty, qtyHint),
        field('shf-f-serial', 'Serial', input('serial', {maxlength: 120})),
        field('shf-f-asset_tag', 'Asset tag', input('asset_tag', {maxlength: 120})),
        field('shf-f-hostname', 'Hostname', input('hostname', {maxlength: 253, autocapitalize: 'off', spellcheck: 'false'})),
        field('shf-f-macs', 'MAC addresses', macs),
        field('shf-f-ip', 'IP address', input('ip', {maxlength: 45, inputmode: 'decimal'})),
        field('shf-f-condition', 'Condition', select('condition', [['', '\u2014']].concat(conditions().map(function (c) { return [c, c]; })))),
        field('shf-f-location', 'Location', select('location', locOpts)),
        field('shf-f-owner', 'Owner (department or team)', input('owner', {maxlength: 120})),
        field('shf-f-vendor', 'Vendor', input('vendor', {maxlength: 120})),
        field('shf-f-cost', 'Cost (per unit)', input('cost', {type: 'number', min: 0, step: 'any', inputmode: 'decimal'})),
        field('shf-f-currency', 'Currency', input('currency', {maxlength: 8, placeholder: 'USD'})),
        field('shf-f-purchase_date', 'Purchased', input('purchase_date', {type: 'date'})),
        field('shf-f-po', 'PO number', input('po', {maxlength: 120})),
        field('shf-f-warranty_until', 'Warranty until', input('warranty_until', {type: 'date'})),
      ]),
      specWrap,
      field('shf-f-notes', 'Notes', (function () {
        const t = h('textarea', {id: 'shf-f-notes', rows: 3}, f.notes || '');
        t.addEventListener('input', function () { f.notes = t.value; });
        return t;
      })()),
      h('div', {class: 'shf-field'}, [h('span', {class: 'shf-label'}, 'Custom fields'), cfList, h('div', {class: 'shf-row'}, [cfAdd])]),
    ]);
    sync();
    renderSpecs();
    let dlg = null;
    pickBtn.addEventListener('click', function () {
      if (dlg) dlg.close('pick');
    });
    lookupBtn.addEventListener('click', function () {
      if (dlg) dlg.close('lookup');
    });
    ctx.openDialog({
      title: item ? 'Edit ' + (item.name || item.id) : 'Add to the shelf',
      wide: true,
      body: body,
      onOpen: function (d) { dlg = d; setTimeout(function () { const n = body.querySelector('#shf-f-name'); if (n) n.focus({preventScroll: true}); }, 20); },
      buttons: [{label: 'Cancel', value: null}, {label: item ? 'Save' : 'Add item', primary: true, value: 'save'}],
    }).then(function (v) {
      if (v === 'pick' || v === 'lookup') {
        let chosen;
        if (v === 'lookup') {
          chosen = import('./model-lookup.js').then(function (m) { return m.openModelLookup(ctx, {manufacturer: f.manufacturer || '', model: f.model || ''}); });
        } else if (typeof ctx.pickTemplate === 'function') {
          chosen = Promise.resolve(ctx.pickTemplate({shelf: false}));
        } else {
          chosen = Promise.resolve(null);
        }
        chosen.then(function (t) {
          openForm(item, t && t.id ? shelfFieldsFromTemplate(f, t) : f);
        }, function (e) { ctx.toast(errMsg(e), 'err'); openForm(item, f); });
        return;
      }
      if (v !== 'save') return;
      const keys = ['name', 'category', 'kind', 'manufacturer', 'model', 'template', 'quantity', 'serial', 'asset_tag', 'hostname', 'ip', 'lifecycle', 'condition',
        'location', 'owner', 'vendor', 'cost', 'currency', 'purchase_date', 'po', 'warranty_until', 'notes'];
      const form = {};
      keys.forEach(function (k) { form[k] = f[k] === undefined || f[k] === null ? '' : f[k]; });
      form.fields = fieldsFromRows(f.fieldRows);
      form.macs = f.macsText;
      const live = catFields(f.category).filter(function (sf) { return !sf.retired; });
      if (live.length) form.specs = specPayload(live, f.specVals);
      const payload = itemPayload(form);
      const p = item ? ctx.api.updateShelfItem(item.id, payload) : ctx.api.createShelfItem(payload);
      p.then(function (saved) {
        ctx.toast((item ? 'Saved ' : 'Added ') + ((saved && saved.name) || payload.name), 'ok');
        load();
      }, function (e) {
        ctx.toast(errMsg(e), 'err');
        openForm(item, f);
      });
    });
  }

  // ------------------------------------------------------------ archive

  function setArchived(ids, archived) {
    if (!ids.length) { ctx.toast('Select items first.', 'info'); return; }
    let done = 0;
    const failed = [];
    const next = function (i) {
      if (i >= ids.length) {
        if (done) ctx.toast((archived ? 'Archived ' : 'Restored ') + done + ' item' + (done === 1 ? '' : 's'), 'ok');
        if (failed.length) ctx.toast(failed.join('; '), 'err');
        if (table) table.clearSelection();
        return load();
      }
      return ctx.api.updateShelfItem(ids[i], {archived: archived}).then(function () { done++; }, function (e) { failed.push(errMsg(e)); })
        .then(function () { return next(i + 1); });
    };
    return next(0);
  }

  // ------------------------------------------------------------ locations

  function openLocations() {
    const locs = list(S.data && S.data.locations).map(function (l) { return Object.assign({}, l); });
    const grid = h('div', {class: 'shf-locs', id: 'shf-locs'});
    function render() {
      grid.innerHTML = '';
      if (!locs.length) grid.appendChild(h('p', {class: 'shf-muted'}, 'No locations yet. Add a building, a storage room or a case.'));
      const order = locationOptions(locs);
      order.forEach(function (o) {
        const l = locs.filter(function (x) { return x.id === o.id; })[0];
        const name = h('input', {type: 'text', value: l.name || '', 'aria-label': 'Location name', maxlength: 120});
        name.addEventListener('input', function () { l.name = name.value; });
        const parent = h('select', {'aria-label': 'Inside'}, [h('option', {value: ''}, 'Top level')].concat(order.filter(function (p) {
          return p.id !== l.id && p.path.indexOf(o.path + ' \u203a ') !== 0;
        }).map(function (p) { return h('option', {value: p.id, selected: l.parent === p.id}, p.path); })));
        parent.addEventListener('change', function () { l.parent = parent.value; render(); });
        const kind = h('select', {'aria-label': 'Kind'}, [h('option', {value: ''}, '\u2014')].concat(locKinds().map(function (k) { return h('option', {value: k, selected: l.kind === k}, k); })));
        kind.addEventListener('change', function () { l.kind = kind.value; });
        const temp = h('input', {type: 'checkbox', checked: !!l.temporary, 'aria-label': 'Temporary'});
        const due = h('input', {type: 'date', value: l.due || '', 'aria-label': 'Due back', disabled: !l.temporary});
        temp.addEventListener('change', function () { l.temporary = temp.checked; due.disabled = !temp.checked; if (!temp.checked) { l.due = ''; due.value = ''; } });
        due.addEventListener('input', function () { l.due = due.value; });
        const del = h('button', {type: 'button', class: 'shf-btn shf-danger', 'aria-label': 'Remove ' + (l.name || l.id), text: '\u00d7'});
        del.addEventListener('click', function () {
          locs.forEach(function (x) { if (x.parent === l.id) x.parent = l.parent || ''; });
          locs.splice(locs.indexOf(l), 1);
          render();
        });
        grid.appendChild(h('div', {class: 'shf-loc', 'data-loc': l.id, style: {paddingLeft: (o.depth * 14) + 'px'}}, [
          name, parent, kind, h('label', {class: 'shf-toggle'}, [temp, ' Temporary']), due, del,
        ]));
      });
    }
    const addName = h('input', {type: 'text', id: 'shf-loc-new', placeholder: 'New location name', maxlength: 120});
    const addBtn2 = h('button', {type: 'button', class: 'shf-btn', id: 'shf-loc-add', text: 'Add'});
    function addLoc() {
      const n = addName.value.trim();
      if (!n) return;
      locs.push({id: slugId(n, locs.map(function (l) { return l.id; })), name: n});
      addName.value = '';
      render();
    }
    addBtn2.addEventListener('click', addLoc);
    addName.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); addLoc(); } });
    render();
    ctx.openDialog({
      title: 'Shelf locations', wide: true,
      body: h('div', {class: 'shf-locs-root'}, [grid, h('div', {class: 'shf-row shf-loc-addrow'}, [addName, addBtn2])]),
      buttons: [{label: 'Cancel', value: null}, {label: 'Save locations', primary: true, value: 'save'}],
    }).then(function (v) {
      if (v !== 'save') return;
      const clean = locs.map(function (l) {
        const o = {id: l.id, name: (l.name || '').trim() || l.id};
        ['parent', 'kind', 'due', 'notes'].forEach(function (k) { if (l[k]) o[k] = l[k]; });
        if (l.temporary) o.temporary = true;
        return o;
      });
      ctx.api.setShelfLocations(clean).then(function () { ctx.toast('Saved locations', 'ok'); load(); }, function (e) { ctx.toast(errMsg(e), 'err'); });
    });
  }

  offs.push(on(addBtn, 'click', function () { openForm(null); }));
  offs.push(on(locBtn, 'click', openLocations));
  offs.push(on(archBox, 'change', function () { S.archived = archBox.checked; load(); }));
  offs.push(on(archiveBtn, 'click', function () { if (table) setArchived(table.getSelection(), true); }));
  offs.push(on(restoreBtn, 'click', function () { if (table) setArchived(table.getSelection(), false); }));
  if (ctx.store && ctx.store.addEventListener) {
    const onMode = function () { if (S.data) render(); };
    ctx.store.addEventListener('mode', onMode);
    offs.push(function () { ctx.store.removeEventListener('mode', onMode); });
  }

  render();
  load();

  return {
    destroy: function () {
      S.destroyed = true;
      offs.forEach(function (f) { f(); });
      if (table) { table.destroy(); table = null; }
      el.innerHTML = '';
    },
    route: function (r) {
      if (!r || r.view !== 'shelf') return;
      if (table) table.readUrl();
      if (r.id && r.id !== S.openId && S.data) openItem(r.id, {fromRoute: true});
    },
    reload: load,
    _table: function () { return table; },
  };
}
