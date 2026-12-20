// Contracts and licences (SPEC §6.18, FR-AIM-70..72): the two lists with expiry filters, the record page
// (details, covered assets, documents, history) and the add / edit form. `ui` is assets-app's helper bag.
import { h, on } from './dom.js';
import { createTable } from './datatable.js';
import {
  buildHash, codeFromScan, eventLine, contractBody, contractsQuery, recordKind, CONTRACT_KINDS, CONTRACT_STATUS, CONTRACT_FILTERS,
} from './assets-core.js';

function list(v) { return Array.isArray(v) ? v : []; }
function kindLabel(k) { const m = CONTRACT_KINDS.filter(function (x) { return x.value === k; })[0]; return m ? m.label : (k || ''); }
function chip(status) {
  const st = CONTRACT_STATUS[status] || { text: status || '', tone: 'muted' };
  return h('span', { class: 'as-chip ' + st.tone, 'data-status': status || null }, st.text);
}
function leftText(r) {
  if (r.days_left === null || r.days_left === undefined) return '';
  if (r.days_left < 0) return 'ended ' + (-r.days_left) + (r.days_left === -1 ? ' day ago' : ' days ago');
  return r.days_left === 0 ? 'ends today' : r.days_left + (r.days_left === 1 ? ' day' : ' days');
}
function vendorName(r, ui) {
  const id = r.provider_id || r.vendor_id;
  return (id && ui.recordLabel('vendors', id)) || r.provider || r.vendor || '';
}

export function viewContracts(main, r, ui) {
  if (r.id) return record(main, recordKind(r.id), r.id, ui);
  const S = ui.S;
  const kind = r.query.kind === 'licenses' ? 'licenses' : 'contracts';
  const within = CONTRACT_FILTERS.some(function (f) { return f.value === r.query.within; }) ? r.query.within || '' : '';
  const actions = [];
  if (ui.can('edit')) {
    actions.push(h('button', { type: 'button', class: 'primary', id: 'as-ct-new', onclick: function () { formDialog(kind, null, ui); } },
      kind === 'licenses' ? 'New licence' : 'New contract'));
  }
  main.appendChild(ui.head('Contracts and licences', 'Warranties, support, service and leases, and the software the assets run.', actions));
  main.appendChild(h('nav', { class: 'as-tabs', 'aria-label': 'Record type' }, [['contracts', 'Contracts'], ['licenses', 'Licences']].map(function (t) {
    const cur = t[0] === kind;
    return h('a', { href: buildHash({ view: 'contracts', query: { kind: t[0] === 'licenses' ? 'licenses' : '', within: within } }),
      class: 'as-tab' + (cur ? ' on' : ''), 'aria-current': cur ? 'page' : null, 'data-tab': t[0] }, t[1]);
  })));
  const filter = ui.select(CONTRACT_FILTERS, within, { id: 'as-ct-within', 'aria-label': 'Show' });
  S.offs.push(on(filter, 'change', function () {
    ui.navigate({ view: 'contracts', query: { kind: kind === 'licenses' ? 'licenses' : '', within: filter.value } }, true);
  }));
  return S.api.shelfRecords(kind, contractsQuery(r.query)).then(function (res) {
    const host = h('div', { class: 'as-tablehost' });
    main.appendChild(host);
    const cur = S.dash && S.dash.currency;
    const lic = kind === 'licenses';
    const cols = [
      { key: 'name', header: 'Name', value: function (x) { return x.name; },
        cell: function (x) { return h('a', { class: 'as-name', href: buildHash({ view: 'contracts', id: x.id }) }, x.name); } },
    ];
    if (!lic) cols.push({ key: 'kind', header: 'Kind', filterable: true, value: function (x) { return kindLabel(x.kind); } });
    cols.push({ key: 'vendor', header: lic ? 'Vendor' : 'Provider', value: function (x) { return vendorName(x, ui); } });
    if (lic) {
      cols.push({ key: 'product', header: 'Product', hideOnMobile: true });
      cols.push({ key: 'seats', header: 'Seats', value: function (x) { return x.seats === undefined ? String(x.seats_used) : x.seats_used + ' of ' + x.seats; },
        cell: function (x) { const t = x.seats === undefined ? String(x.seats_used) : x.seats_used + ' of ' + x.seats; return x.over_seats ? h('span', { class: 'as-chip warn' }, t) : t; } });
    }
    cols.push({ key: 'ends', header: lic ? 'Expires' : 'Ends', value: function (x) { return lic ? x.expires || '' : x.end || ''; } });
    cols.push({ key: 'left', header: 'Time left', hideOnMobile: true, value: function (x) { return x.days_left === undefined || x.days_left === null ? 99999 : x.days_left; },
      cell: function (x) { return leftText(x); } });
    cols.push({ key: 'status', header: 'Status', filterable: true, value: function (x) { return (CONTRACT_STATUS[x.status] || {}).text || x.status; },
      cell: function (x) { return chip(x.status); } });
    cols.push({ key: 'assets', header: 'Assets', align: 'right', value: function (x) { return list(x.assets).length; } });
    if (ui.can('financial')) {
      const mk = lic ? 'renewal_cost' : 'cost';
      cols.push({ key: mk, header: lic ? 'Renewal cost' : 'Cost', align: 'right', hidden: true, value: function (x) { return ui.money(x[mk], cur); } });
    }
    S.view = createTable(host, {
      key: 'as-ct-' + kind, scope: 'org', caption: lic ? 'Licences' : 'Contracts', persist: false, rows: list(res[kind]),
      noun: lic ? { one: 'licence', many: 'licences' } : { one: 'contract', many: 'contracts' }, ids: { table: 'as-ct-table' }, actions: [filter],
      rowAttrs: function (x) { return { 'data-rec': x.id, 'data-status': x.status }; },
      empty: within ? 'Nothing matches this filter.' : lic ? 'No licences yet.' : 'No contracts yet.',
      columns: cols,
      onRow: function (x) { ui.navigate({ view: 'contracts', id: x.id }); },
    });
  });
}

function record(main, kind, id, ui) {
  const S = ui.S;
  const lic = kind === 'licenses';
  return S.api.shelfRecord(kind, id).then(function (rec) {
    const cur = S.dash && S.dash.currency;
    main.appendChild(h('a', { class: 'as-back', href: buildHash({ view: 'contracts', query: { kind: lic ? 'licenses' : '' } }) },
      lic ? '\u2039 Licences' : '\u2039 Contracts'));
    const actions = [];
    if (ui.can('edit')) {
      actions.push(h('button', { type: 'button', id: 'as-ct-edit', onclick: function () { formDialog(kind, rec, ui); } }, 'Edit'));
      actions.push(h('button', { type: 'button', id: 'as-ct-archive', class: 'ghost', onclick: function () {
        S.api.updateShelfRecord(kind, id, { archived: !rec.archived }).then(function () {
          ui.toast(rec.archived ? 'Restored' : 'Archived', 'ok');
          ui.onHash();
        }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
      } }, rec.archived ? 'Restore' : 'Archive'));
    }
    main.appendChild(ui.head(rec.name, lic ? 'Licence' : kindLabel(rec.kind) + ' contract', actions));
    main.appendChild(h('p', { class: 'as-sub', id: 'as-ct-state' }, [chip(rec.status), ' ', leftText(rec),
      rec.archived ? h('span', { class: 'as-chip muted' }, 'Archived') : null]));
    const rows = lic ? [
      ['Vendor', vendorName(rec, ui), 'vendor'], ['Product', rec.product, 'product'],
      ['Seats', rec.seats === undefined ? '' : rec.seats_used + ' used of ' + rec.seats + (rec.over_seats ? ' (over)' : ''), 'seats'],
      ['Expires', rec.expires, 'expires'], ['Renewal cost', ui.money(rec.renewal_cost, cur), 'renewal_cost'],
      ['Key', rec.key ? keyCell(rec.key) : rec.has_key ? 'Stored; needs edit access to see' : '', 'key'], ['Notes', rec.notes, 'notes'],
    ] : [
      ['Provider', vendorName(rec, ui), 'provider'], ['Contract number', rec.number, 'number'], ['Starts', rec.start, 'start'], ['Ends', rec.end, 'end'],
      ['Renewal', rec.renewal === 'auto' ? 'Renews automatically' : rec.renewal === 'manual' ? 'Renew by hand' : '', 'renewal'],
      ['Cost', ui.money(rec.cost, cur), 'cost'], ['Contact', rec.contact, 'contact'], ['Notes', rec.notes, 'notes'],
    ];
    main.appendChild(h('section', { class: 'as-card', id: 'as-ct-details' }, [h('h2', { class: 'as-h2' }, 'Details'), ui.dl(rows)]));
    const tables = [];
    S.view = { destroy: function () { tables.forEach(function (t) { if (t && t.destroy) t.destroy(); }); } };
    assetsCard(main, kind, rec, ui, tables);
    const files = h('section', { class: 'as-card' });
    main.appendChild(files);
    ui.filesPanel(files, kind, id, { title: 'Documents', hint: 'Terms, quotes, invoices, certificates.' });
    const hist = h('section', { class: 'as-card' }, [h('h2', { class: 'as-h2' }, 'History')]);
    main.appendChild(hist);
    tables.push(createTable(hist, {
      key: 'as-ct-history', scope: 'org', caption: 'History', persist: false, csv: false, noun: { one: 'event', many: 'events' }, ids: { table: 'as-ct-history' },
      rows: list(rec.history).map(function (ev, i) { const l = eventLine(ev); l.id = 'ev' + i; return l; }), empty: 'No history yet.',
      columns: [{ key: 'when', header: 'When', width: 150 }, { key: 'title', header: 'What' }, { key: 'detail', header: 'Details', sortable: false }],
    }));
  });
}

function keyCell(key) {
  const shown = h('code', { id: 'as-ct-key', hidden: true }, key);
  const btn = h('button', { type: 'button', class: 'ghost', id: 'as-ct-key-show' }, 'Show');
  const dots = h('span', { class: 'as-muted' }, '\u2022\u2022\u2022\u2022\u2022\u2022');
  btn.addEventListener('click', function () { shown.hidden = !shown.hidden; dots.hidden = !shown.hidden; btn.textContent = shown.hidden ? 'Show' : 'Hide'; });
  return h('span', null, [dots, shown, ' ', btn]);
}

function assetsCard(main, kind, rec, ui, tables) {
  const S = ui.S;
  const ids = list(rec.assets);
  const editable = ui.can('edit') && !rec.archived;
  const card = h('section', { class: 'as-card', id: 'as-ct-assets' }, [h('h2', { class: 'as-h2' }, 'Covered assets')]);
  main.appendChild(card);
  function save(next, msg) {
    return S.api.updateShelfRecord(kind, rec.id, { assets: next }).then(function () { ui.toast(msg, 'ok'); ui.onHash(); });
  }
  if (editable) {
    const code = h('input', { type: 'text', id: 'as-ct-code', autocomplete: 'off', placeholder: 'Asset tag or scan', enterkeyhint: 'done' });
    const add = h('button', { type: 'button', id: 'as-ct-add', class: 'primary' }, 'Add asset');
    function addCode() {
      const c = codeFromScan(code.value);
      if (!c) return;
      add.disabled = true;
      S.api.resolveCode(c).then(function (r) {
        if (r.type !== 'item') throw new Error('That is a stock item, not an asset.');
        if (ids.indexOf(r.id) >= 0) throw new Error('That asset is already listed.');
        return save(ids.concat([r.id]), 'Asset added');
      }).catch(function (e) { ui.toast(e && e.status === 404 ? 'Nothing has the code \u201C' + c + '\u201D.' : ui.errMsg(e), 'err'); }).then(function () { add.disabled = false; });
    }
    S.offs.push(on(add, 'click', addCode), on(code, 'keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); addCode(); } }));
    card.appendChild(h('div', { class: 'as-kit-addrow as-ct-addrow' }, [ui.field('Add an asset', code), add]));
  }
  const host = h('div');
  card.appendChild(host);
  const cols = [
    { key: 'asset_tag', header: 'Tag', width: 110 },
    { key: 'name', header: 'Name', value: function (x) { return x.name; },
      cell: function (x) { return h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: x.id }) }, x.name || '(unnamed)'); } },
    { key: 'location', header: 'Location', hideOnMobile: true, value: function (x) { return (ui.S.labels.location || {})[x.location] || x.location; } },
  ];
  if (editable) {
    cols.push({ key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (x) {
      return h('button', { type: 'button', class: 'ghost danger', 'data-act': 'remove', onclick: function () {
        save(ids.filter(function (a) { return a !== x.id; }), 'Asset removed').catch(function (e) { ui.toast(ui.errMsg(e), 'err'); });
      } }, 'Remove');
    } });
  }
  tables.push(createTable(host, {
    key: 'as-ct-assets', scope: 'org', caption: 'Covered assets', persist: false, csv: false, rows: list(rec.asset_rows),
    noun: { one: 'asset', many: 'assets' }, ids: { table: 'as-ct-assets-table' }, rowAttrs: function (x) { return { 'data-item': x.id }; },
    empty: kind === 'licenses' ? 'No assets use this licence yet.' : 'No assets are covered yet.', columns: cols,
  }));
}

function formDialog(kind, cur, ui) {
  const lic = kind === 'licenses';
  const c = cur || {};
  const fin = ui.can('financial');
  function input(key, attrs) {
    return h('input', Object.assign({ type: 'text', id: 'as-ct-f-' + key, value: c[key] === undefined || c[key] === null ? '' : String(c[key]) }, attrs || {}));
  }
  const vendors = ui.blank('Not in the vendor list').concat(ui.recordOptions('vendors'));
  const ctl = {};
  const parts = [];
  function add(key, label, el, hint) { ctl[key] = el; parts.push(ui.field(label, el, hint)); }
  add('name', 'Name', input('name', { maxlength: '120', autofocus: true }));
  if (lic) {
    add('vendor_id', 'Vendor', ui.select(vendors, c.vendor_id || '', { id: 'as-ct-f-vendor_id' }));
    add('vendor', 'Vendor (if not listed)', input('vendor', { maxlength: '120' }));
    add('product', 'Product', input('product', { maxlength: '120' }));
    add('seats', 'Seats', input('seats', { inputmode: 'numeric' }), 'Leave empty when the licence has no seat limit.');
    add('expires', 'Expires', input('expires', { type: 'date' }));
    if (fin) add('renewal_cost', 'Renewal cost', input('renewal_cost', { inputmode: 'decimal' }));
    add('key', 'Licence key', h('textarea', { id: 'as-ct-f-key', rows: '2', maxlength: '2000', autocomplete: 'off', spellcheck: 'false' }, c.key || ''),
      'Shown only to people who can edit the inventory; never written to the history.');
  } else {
    add('kind', 'Kind', ui.select(ui.blank('Choose\u2026').concat(CONTRACT_KINDS), c.kind || '', { id: 'as-ct-f-kind' }));
    add('provider_id', 'Provider', ui.select(vendors, c.provider_id || '', { id: 'as-ct-f-provider_id' }));
    add('provider', 'Provider (if not listed)', input('provider', { maxlength: '120' }));
    add('number', 'Contract number', input('number', { maxlength: '80' }));
    add('start', 'Starts', input('start', { type: 'date' }));
    add('end', 'Ends', input('end', { type: 'date' }));
    add('renewal', 'Renewal', ui.select([{ value: '', label: '\u2014' }, { value: 'manual', label: 'Renew by hand' }, { value: 'auto', label: 'Renews automatically' }],
      c.renewal || '', { id: 'as-ct-f-renewal' }));
    if (fin) add('cost', 'Cost', input('cost', { inputmode: 'decimal' }));
    add('contact', 'Contact', input('contact', { maxlength: '200' }));
  }
  add('notes', 'Notes', h('textarea', { id: 'as-ct-f-notes', rows: '3', maxlength: '4000' }, c.notes || ''));
  ui.dialog({
    title: cur ? 'Edit ' + c.name : lic ? 'New licence' : 'New contract', id: 'as-ct-dlg', wide: true,
    body: h('div', { class: 'as-form' }, parts),
    buttons: [{ label: 'Cancel' }, { label: cur ? 'Save' : 'Add', primary: true, act: 'save', run: function () {
      const form = {};
      Object.keys(ctl).forEach(function (k) { form[k] = ctl[k].value; });
      const res = contractBody(kind, form, cur);
      if (res.error) {
        if (ctl[res.field]) ctl[res.field].focus();
        throw new Error(res.error);
      }
      if (cur && !Object.keys(res.body).length) return undefined;
      const p = cur ? ui.S.api.updateShelfRecord(kind, cur.id, res.body) : ui.S.api.createShelfRecord(kind, res.body);
      return p.then(function (rec) {
        ui.toast(cur ? 'Saved' : (lic ? 'Licence' : 'Contract') + ' added', 'ok');
        if (cur) ui.onHash(); else ui.navigate({ view: 'contracts', id: rec.id });
      });
    } }],
  });
}
