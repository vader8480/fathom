// Stock views of the asset inventory page (SPEC §6.18 Stock, FR-AIM-40..45): the
// stock list with low-stock state, the reorder report, one stock item with its
// levels per location and its ledger, and the transaction dialogs. The page's
// shared pieces (state, dialog, form helpers) come in as `ui` from assets-app.js.
import { h, on } from './dom.js';
import { createTable } from './datatable.js';
import { buildHash, TX_TYPES, qty, txLine, lowOnly } from './assets-core.js';

function list(v) { return Array.isArray(v) ? v : []; }

function stockCategories(ui) {
  return list(ui.S.catalog && ui.S.catalog.categories).filter(function (c) { return !c.retired && c.tracking === 'stock'; })
    .map(function (c) { return { value: c.id, label: c.path || c.label }; })
    .sort(function (a, b) { return a.label.localeCompare(b.label); });
}

function lowChip(s) {
  return s.low ? h('span', { class: 'as-chip warn' }, 'Low') : h('span', { class: 'as-chip ok' }, 'OK');
}

export function viewStock(main, r, ui) {
  if (r.query.t === 'reorder') return viewReorder(main, ui);
  const low = h('input', { type: 'checkbox', id: 'as-stock-low', checked: r.query.low === '1' });
  const archived = h('input', { type: 'checkbox', id: 'as-stock-archived' });
  const actions = [h('label', { class: 'as-toggle' }, [low, h('span', null, 'Low only')]), h('label', { class: 'as-toggle' }, [archived, h('span', null, 'Archived too')]),
    ui.exportButton('stock', 'stock items', function () { return { archived: archived.checked ? '1' : '' }; })];
  if (ui.can('edit')) actions.unshift(h('button', { type: 'button', class: 'primary', id: 'as-new-stock', onclick: function () { stockDialog(null, ui, function (s) { ui.navigate({ view: 'stock', id: s.id }); }); } }, 'New stock item'));
  const headActs = ui.can('financial') ? [h('a', { class: 'as-btn', id: 'as-reorder', href: buildHash({ view: 'stock', query: { t: 'reorder' } }) }, 'Reorder report')] : [];
  main.appendChild(ui.head('Stock', 'Consumables and bulk goods counted by quantity. Levels come from the ledger of receipts, issues, transfers and counts.', headActs));
  const host = h('div', { class: 'as-tablehost' });
  main.appendChild(host);
  let rows = [];
  const table = createTable(host, {
    key: 'as-stock', scope: 'org', caption: 'Stock', noun: { one: 'stock item', many: 'stock items' }, actions: actions, rows: [],
    selectable: ui.can('edit'),
    bulkActions: ui.can('edit') ? [{ label: 'Print bin labels', run: function (picked) { ui.labels([], picked.map(function (x) { return x.id; })); } }] : [],
    ids: { table: 'as-stock' }, rowAttrs: function (s) { return { 'data-stock': s.id }; },
    columns: [
      { key: 'sku', header: 'SKU', width: 120, cell: function (s) { return h('a', { class: 'as-name', href: buildHash({ view: 'stock', id: s.id }) }, s.sku); }, value: function (s) { return s.sku; } },
      { key: 'description', header: 'Description' },
      { key: 'category', header: 'Category', filterable: true, value: function (s) { return ui.S.labels.category[s.category] || s.category || ''; } },
      { key: 'on_hand', header: 'On hand', align: 'right', value: function (s) { return Number(s.on_hand) || 0; }, cell: function (s) { return qty(s.on_hand, s.uom); } },
      { key: 'point', header: 'Reorder at', align: 'right', hideOnMobile: true, value: function (s) { return s.reorder && s.reorder.point != null ? s.reorder.point : ''; } },
      { key: 'low', header: 'Status', filterable: true, value: function (s) { return s.low ? 'Low' : 'OK'; }, cell: lowChip },
      { key: 'default_location', header: 'Usually at', hideOnMobile: true, value: function (s) { return ui.S.labels.location[s.default_location] || ''; } },
      { key: 'archived', header: 'Archived', hidden: true, value: function (s) { return s.archived ? 'Archived' : ''; } },
    ],
    empty: 'No stock items yet.',
    onRow: function (s) { ui.navigate({ view: 'stock', id: s.id }); },
  });
  ui.S.view = table;
  function show() { table.setRows(lowOnly(rows, low.checked)); }
  function load() {
    table.setLoading(true);
    return ui.S.api.stock({ archived: archived.checked }).then(function (res) { rows = list(res.items); show(); }, function (e) { table.setError(e, load); });
  }
  ui.S.offs.push(on(low, 'change', function () {
    history.replaceState(null, '', buildHash({ view: 'stock', query: low.checked ? { low: '1' } : {} }));
    show();
  }));
  ui.S.offs.push(on(archived, 'change', load));
  return load();
}

function viewReorder(main, ui) {
  main.appendChild(h('a', { class: 'as-back', href: buildHash({ view: 'stock' }) }, '\u2039 Stock'));
  main.appendChild(ui.head('Reorder report', 'Low stock items grouped by preferred vendor, with the quantity to order.', null));
  const host = h('div', { class: 'as-tablehost' });
  main.appendChild(host);
  const cur = ui.S.dash && ui.S.dash.currency;
  const table = createTable(host, {
    key: 'as-reorder', scope: 'org', caption: 'Reorder report', noun: { one: 'item', many: 'items' }, rows: [], persist: false,
    ids: { table: 'as-reorder-table' }, rowAttrs: function (x) { return { 'data-stock': x.id }; },
    columns: [
      { key: 'vendor', header: 'Vendor', filterable: true, value: function (x) { return x.vendor || 'No vendor'; } },
      { key: 'sku', header: 'SKU', cell: function (x) { return h('a', { href: buildHash({ view: 'stock', id: x.id }) }, x.sku); }, value: function (x) { return x.sku; } },
      { key: 'description', header: 'Description' },
      { key: 'on_hand', header: 'On hand', align: 'right', value: function (x) { return qty(x.on_hand, x.uom); } },
      { key: 'point', header: 'Reorder at', align: 'right', value: function (x) { return x.point == null ? '' : x.point; } },
      { key: 'order_qty', header: 'Order', align: 'right', value: function (x) { return x.order_qty == null ? '' : qty(x.order_qty, x.uom); } },
      { key: 'last_unit_cost', header: 'Last cost', align: 'right', hideOnMobile: true, value: function (x) { return x.last_unit_cost == null ? '' : ui.money(x.last_unit_cost, cur); } },
      { key: 'lead_time_days', header: 'Lead time', align: 'right', hideOnMobile: true, value: function (x) { return x.lead_time_days == null ? '' : x.lead_time_days + ' d'; } },
    ],
    empty: 'Nothing is low.',
    onRow: function (x) { ui.navigate({ view: 'stock', id: x.id }); },
  });
  ui.S.view = table;
  table.setLoading(true);
  return ui.S.api.stockReorder().then(function (res) {
    const rows = [];
    list(res.vendors).forEach(function (g) { list(g.items).forEach(function (x) { rows.push(Object.assign({ vendor: g.vendor }, x)); }); });
    table.setRows(rows);
  });
}

export function viewStockItem(main, r, ui) {
  return ui.S.api.stockItem(r.id).then(function (s) {
    const reload = function () { ui.onHash(); };
    const live = !s.archived;
    const buttons = [];
    if (ui.can('edit') && live) {
      TX_TYPES.forEach(function (t) {
        buttons.push(h('button', { type: 'button', id: 'as-stk-' + t.value, class: t.value === 'receive' || t.value === 'issue' ? 'primary' : '', onclick: function () { txDialog(s, t.value, ui, reload); } }, t.label));
      });
    }
    if (ui.can('edit')) {
      if (live) buttons.push(h('button', { type: 'button', id: 'as-stk-edit', onclick: function () { stockDialog(s, ui, reload); } }, 'Edit'));
      buttons.push(h('button', { type: 'button', id: 'as-stk-archive', onclick: function () {
        ui.S.api.updateStock(s.id, { archived: !s.archived }).then(reload, function (e) { ui.toast(ui.errMsg(e), 'err'); });
      } }, s.archived ? 'Restore' : 'Archive'));
    }
    buttons.push(h('button', { type: 'button', id: 'as-stk-label', onclick: function () { ui.labels([], [s.id]); } }, 'Print label'));
    main.appendChild(h('a', { class: 'as-back', href: buildHash({ view: 'stock' }) }, '\u2039 Stock'));
    main.appendChild(h('div', { class: 'as-asset-head', id: 'as-stock-item', 'data-stock': s.id }, [
      h('div', { class: 'as-head-text' }, [
        h('h1', { class: 'as-title' }, [h('span', { class: 'as-tag' }, s.sku), s.description]),
        h('p', { class: 'as-sub' }, [h('span', { id: 'as-stk-onhand', class: 'as-chip ' + (s.low ? 'warn' : 'ok') }, qty(s.on_hand, s.uom) + ' on hand' + (s.low ? ' \u00B7 low' : '')),
          s.archived ? h('span', { class: 'as-chip muted' }, 'Archived') : null]),
      ]),
      h('div', { class: 'as-head-actions' }, buttons),
    ]));
    const levelRows = Object.keys(s.levels || {}).sort().map(function (loc) {
      const lowHere = list(s.low_at).some(function (x) { return x.location === loc; });
      return [(ui.S.labels.location[loc] || loc) + (lowHere ? ' (low)' : ''), qty(s.levels[loc], s.uom), loc];
    });
    list(s.low_at).forEach(function (x) { if (!(x.location in (s.levels || {}))) levelRows.push([(ui.S.labels.location[x.location] || x.location) + ' (low)', qty(0, s.uom), x.location]); });
    const rule = s.reorder || {};
    const cur = ui.S.dash && ui.S.dash.currency;
    main.appendChild(h('div', { class: 'as-cols' }, [
      h('section', { class: 'as-card', id: 'as-levels' }, [h('h2', { class: 'as-h2' }, 'On hand by location'),
        levelRows.length ? ui.dl(levelRows) : h('p', { class: 'as-muted' }, 'None on hand.')]),
      h('section', { class: 'as-card' }, [h('h2', { class: 'as-h2' }, 'Details'), ui.dl([
        ['Category', ui.S.labels.category[s.category] || s.category, 'category'], ['Unit', s.uom, 'uom'],
        ['Usually at', ui.S.labels.location[s.default_location] || s.default_location, 'default_location'],
        ['Manufacturer', s.manufacturer], ['Part number', s.mfr_part_number],
        ['Reorder at', rule.point == null ? '' : qty(rule.point, s.uom), 'point'], ['Reorder quantity', rule.qty == null ? '' : qty(rule.qty, s.uom)],
        ['Vendor', ui.recordLabel('vendors', s.vendor_id)], ['Last unit cost', s.last_unit_cost == null ? '' : ui.money(s.last_unit_cost, cur)],
        ['Lead time', s.lead_time_days == null ? '' : s.lead_time_days + ' days'], ['Notes', s.notes],
      ])]),
    ]));
    const host = h('div', { class: 'as-tablehost' });
    main.appendChild(h('h2', { class: 'as-h2 as-section' }, 'Ledger'));
    main.appendChild(host);
    return ui.S.api.stockLedger(s.id).then(function (res) {
      const rows = list(res.transactions).map(function (t) { return txLine(t, ui.S.labels.location, s.uom); });
      const cols = [
        { key: 'when', header: 'When', width: 150 }, { key: 'what', header: 'What' }, { key: 'change', header: 'Change', align: 'right' },
        { key: 'where', header: 'Where' }, { key: 'detail', header: 'Details', sortable: false },
      ];
      if (ui.can('edit') && live) {
        cols.push({ key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (x) {
          return x.reversible ? h('button', { type: 'button', class: 'ghost', 'data-act': 'reverse', onclick: function () { reverseDialog(s, x, ui, reload); } }, 'Reverse') : '';
        } });
      }
      ui.S.view = createTable(host, {
        key: 'as-ledger', scope: 'org', caption: 'Ledger', persist: false, csv: true, rows: rows, noun: { one: 'transaction', many: 'transactions' },
        ids: { table: 'as-ledger' }, rowAttrs: function (x) { return { 'data-tx': x.id }; }, empty: 'No transactions yet. Receive some to start.', columns: cols,
      });
    });
  }, function (e) {
    if (e && e.status === 404) {
      main.appendChild(h('div', { class: 'as-card' }, [h('h1', { class: 'as-title' }, 'No such stock item'), h('a', { href: buildHash({ view: 'stock' }) }, 'Back to stock')]));
      return null;
    }
    throw e;
  });
}

function numInput(id, value) {
  return h('input', { type: 'text', inputmode: 'decimal', id: id, autocomplete: 'off', value: value == null ? '' : String(value) });
}

function numOrNull(el, label) {
  const v = el.value.trim();
  if (!v) return null;
  const n = Number(v);
  if (!isFinite(n)) throw new Error(label + ' must be a number');
  return n;
}

function txDialog(s, type, ui, done) {
  const t = TX_TYPES.filter(function (x) { return x.value === type; })[0];
  const locs = ui.locationOptions();
  const def = s.default_location || '';
  const fromDefault = def || Object.keys(s.levels || {})[0] || '';
  const amount = numInput('as-tx-qty', '');
  const from = ui.select(ui.blank('Choose').concat(locs), fromDefault, { id: 'as-tx-from' });
  const to = ui.select(ui.blank('Choose').concat(locs), type === 'receive' ? def : '', { id: 'as-tx-to' });
  const at = ui.select(ui.blank('Choose').concat(locs), fromDefault, { id: 'as-tx-loc' });
  const counted = numInput('as-tx-counted', '');
  const delta = numInput('as-tx-delta', '');
  const reason = h('input', { type: 'text', id: 'as-tx-reason', autocomplete: 'off' });
  const who = h('input', { type: 'text', id: 'as-tx-who', autocomplete: 'off', list: 'as-tx-people' });
  const people = h('datalist', { id: 'as-tx-people' });
  const po = h('input', { type: 'text', id: 'as-tx-po', autocomplete: 'off' });
  const cost = numInput('as-tx-cost', '');
  let peopleRows = [];
  const fields = [];
  const unit = s.uom && s.uom !== 'each' ? ' (' + s.uom + ')' : '';
  if (type === 'adjust') {
    fields.push(ui.field('Location', at), ui.field('Counted' + unit, counted, 'What is there now; the ledger records the difference.'),
      ui.field('Or change by' + unit, delta, 'Signed, e.g. -3. Leave empty when you counted.'), ui.field('Reason *', reason));
  } else {
    fields.push(ui.field('Quantity' + unit + ' *', amount));
    if (type !== 'receive') fields.push(ui.field('From', from));
    if (type === 'receive' || type === 'transfer') fields.push(ui.field('To', to));
    if (type === 'issue') {
      fields.push(ui.field('Issued to', who), people);
      ui.S.api.people().then(function (res) {
        peopleRows = list(res.people);
        peopleRows.forEach(function (p) { people.appendChild(h('option', { value: p.name })); });
      }, function () { /* free text still works */ });
    }
    if (type === 'receive') {
      fields.push(ui.field('PO', po));
      if (ui.can('financial')) fields.push(ui.field('Unit cost', cost));
    }
    fields.push(ui.field(type === 'write_off' ? 'Reason *' : 'Note', reason));
  }
  ui.dialog({
    title: t.label + ' ' + s.sku, id: 'as-tx-dlg',
    body: h('div', { class: 'as-form' }, fields),
    buttons: [{ label: 'Cancel' }, { label: t.label, primary: true, act: 'tx', run: function () {
      const body = { type: type, reason: reason.value.trim() };
      if (type === 'adjust') {
        body.location = at.value;
        const c = numOrNull(counted, 'Counted');
        const d = numOrNull(delta, 'Change');
        if (c !== null) body.counted = c; else if (d !== null) body.delta = d;
      } else {
        body.qty = numOrNull(amount, 'Quantity');
        if (type !== 'receive') body.from = from.value;
        if (type === 'receive' || type === 'transfer') body.to = to.value;
      }
      if (type === 'issue' && who.value.trim()) {
        const name = who.value.trim();
        const p = peopleRows.filter(function (x) { return x.name.toLowerCase() === name.toLowerCase(); })[0];
        body.issued_to = p ? { person: p.id, text: p.name } : { text: name };
      }
      if (type === 'receive') {
        if (po.value.trim()) body.ref = { po: po.value.trim() };
        const c = numOrNull(cost, 'Unit cost');
        if (c !== null) body.unit_cost = c;
      }
      return ui.S.api.stockTx(s.id, body).then(function () { ui.toast(t.verb, 'ok'); done(); });
    } }],
  });
}

function reverseDialog(s, row, ui, done) {
  const reason = h('input', { type: 'text', id: 'as-rev-reason', autocomplete: 'off' });
  ui.dialog({
    title: 'Reverse this transaction?', id: 'as-rev-dlg',
    body: h('div', null, [h('p', null, row.what + ' \u00B7 ' + row.change + ' \u00B7 ' + row.where), h('p', { class: 'as-muted' }, 'Adds a line that undoes it; the original stays in the ledger.'), ui.field('Why', reason)]),
    buttons: [{ label: 'Cancel' }, { label: 'Reverse', primary: true, act: 'reverse', run: function () {
      return ui.S.api.stockTx(s.id, { reverses: row.id, reason: reason.value.trim() }).then(function () { ui.toast('Reversed', 'ok'); done(); });
    } }],
  });
}

function stockDialog(s, ui, done) {
  const v = s || {};
  const rule = v.reorder || {};
  const inputs = {
    sku: h('input', { type: 'text', id: 'as-s-sku', autocomplete: 'off', value: v.sku || '' }),
    description: h('input', { type: 'text', id: 'as-s-description', autocomplete: 'off', value: v.description || '' }),
    category: ui.select(ui.blank().concat(stockCategories(ui)), v.category || '', { id: 'as-s-category' }),
    uom: ui.select(ui.picklist('unit_of_measure'), v.uom || 'each', { id: 'as-s-uom' }),
    default_location: ui.select(ui.blank().concat(ui.locationOptions()), v.default_location || '', { id: 'as-s-default_location' }),
    manufacturer: h('input', { type: 'text', id: 'as-s-manufacturer', autocomplete: 'off', value: v.manufacturer || '' }),
    mfr_part_number: h('input', { type: 'text', id: 'as-s-mfr_part_number', autocomplete: 'off', value: v.mfr_part_number || '' }),
    point: numInput('as-s-point', rule.point),
    rqty: numInput('as-s-qty', rule.qty),
    lead_time_days: numInput('as-s-lead_time_days', v.lead_time_days),
    notes: h('textarea', { id: 'as-s-notes', rows: 2 }),
  };
  inputs.notes.value = v.notes || '';
  const fin = ui.can('financial');
  if (fin) {
    inputs.vendor_id = ui.select(ui.blank().concat(ui.recordOptions('vendors')), v.vendor_id || '', { id: 'as-s-vendor_id' });
    inputs.last_unit_cost = numInput('as-s-last_unit_cost', v.last_unit_cost);
  }
  const rows = [ui.field('SKU *', inputs.sku), ui.field('Description *', inputs.description), ui.field('Category', inputs.category), ui.field('Unit', inputs.uom),
    ui.field('Usually at', inputs.default_location), ui.field('Manufacturer', inputs.manufacturer), ui.field('Part number', inputs.mfr_part_number),
    ui.field('Reorder at', inputs.point, 'Low when the total on hand is at or below this.'), ui.field('Reorder quantity', inputs.rqty),
    ui.field('Lead time (days)', inputs.lead_time_days)];
  if (fin) rows.push(ui.field('Vendor', inputs.vendor_id), ui.field('Last unit cost', inputs.last_unit_cost));
  rows.push(ui.field('Notes', inputs.notes));
  ui.dialog({
    title: s ? 'Edit ' + v.sku : 'New stock item', id: 'as-stock-dlg', wide: true,
    body: h('div', { class: 'as-form' }, rows),
    buttons: [{ label: 'Cancel' }, { label: s ? 'Save' : 'Add', primary: true, act: 'save', run: function () {
      const reorder = Object.assign({}, rule);
      const p = numOrNull(inputs.point, 'Reorder at');
      const q = numOrNull(inputs.rqty, 'Reorder quantity');
      if (p === null) delete reorder.point; else reorder.point = p;
      if (q === null) delete reorder.qty; else reorder.qty = q;
      const body = {
        sku: inputs.sku.value.trim(), description: inputs.description.value.trim(), category: inputs.category.value, uom: inputs.uom.value,
        default_location: inputs.default_location.value, manufacturer: inputs.manufacturer.value.trim(), mfr_part_number: inputs.mfr_part_number.value.trim(),
        reorder: reorder, lead_time_days: numOrNull(inputs.lead_time_days, 'Lead time'), notes: inputs.notes.value.trim(),
      };
      if (fin) {
        body.vendor_id = inputs.vendor_id.value;
        body.last_unit_cost = numOrNull(inputs.last_unit_cost, 'Last unit cost');
      }
      return (s ? ui.S.api.updateStock(s.id, body) : ui.S.api.createStock(body)).then(function (res) { ui.toast('Saved', 'ok'); done(res); });
    } }],
  });
}
