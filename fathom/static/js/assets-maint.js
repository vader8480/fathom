// Maintenance records on an asset (SPEC §6.18, FR-AIM-46, FR-AIM-50..52): the Maintenance tab, the
// log / correct dialog (lamp change issues the linked lamp and resets lamp hours) and Log repair after
// a damage report. `ui` is assets-app's shared helper bag (stockUi()).
import { h, on } from './dom.js';
import { createTable } from './datatable.js';
import { buildHash, maintenanceBody, maintenanceSummary } from './assets-core.js';

function list(v) { return Array.isArray(v) ? v : []; }
function today() { return new Date().toISOString().slice(0, 10); }

function typeLabels(ui) {
  const out = {};
  ui.picklist('maintenance_type').forEach(function (o) { out[o.value] = o.label; });
  const p = ui.S.catalog && ui.S.catalog.picklists && ui.S.catalog.picklists.maintenance_type;
  list(p && p.values).forEach(function (v) { out[v.id] = v.label; });
  return out;
}

function needsRepair(it) { return it.lifecycle === 'in_repair' || it.condition === 'broken'; }

export function maintenanceTab(body, it, ui) {
  const S = ui.S;
  const cur = S.dash && S.dash.currency;
  const fin = ui.can('financial');
  const edit = ui.can('edit') && !it.archived;
  const labels = typeLabels(ui);
  const reload = function () { ui.onHash(); };
  return S.api.shelfMaintenance(it.id).then(function (res) {
    const t = res.totals || {};
    const last = t.last || {};
    const actions = [];
    if (edit) actions.push(h('button', { type: 'button', class: 'primary', id: 'as-mt-new', onclick: function () { logDialog(it, ui, null, res, reload); } }, 'Log maintenance'));
    const lamp = res.lamp || {};
    body.appendChild(h('section', { class: 'as-card as-mt-card', id: 'as-mt-summary' }, [
      h('div', { class: 'as-mt-sum' }, [
        h('div', null, [h('h2', { class: 'as-h2' }, 'Maintenance'), h('p', { class: 'as-muted', id: 'as-mt-totals' }, maintenanceSummary(fin ? t : { count: t.count, downtime_days: t.downtime_days }, cur))]),
        actions.length ? h('div', { class: 'as-head-actions' }, actions) : null,
      ]),
      ui.dl([
        ['Last repair', last.repair], ['Last inspection', last.inspection], ['Last lamp change', last.lamp_change],
        ['Lamp hours', lamp.stock ? String(lamp.hours === undefined || lamp.hours === null ? '\u2014' : lamp.hours) : ''],
      ]),
      lamp.stock ? h('p', { class: 'as-muted' }, ['Lamp: ', h('a', { href: buildHash({ view: 'stock', id: lamp.stock }), id: 'as-mt-lamp' }, lamp.sku || 'stock item'),
        '. Logging a lamp change takes one from stock and resets the hours.']) : null,
    ]));
    if (res.damage && res.damage.at) {
      body.appendChild(h('section', { class: 'as-card as-mt-damage', id: 'as-mt-damage', role: 'status' }, [
        h('p', null, [h('strong', null, 'Damage reported '), String(res.damage.at).slice(0, 10), res.damage.note ? ': \u201C' + res.damage.note + '\u201D' : '']),
        edit ? h('button', { type: 'button', id: 'as-mt-repair', onclick: function () { logDialog(it, ui, null, res, reload, 'repair'); } }, 'Log repair') : null,
      ]));
    }
    const cols = [
      { key: 'date', header: 'Date', width: 110, value: function (r) { return r.date || ''; } },
      { key: 'type', header: 'Type', filterable: true, value: function (r) { return labels[r.type] || r.type || ''; } },
      { key: 'description', header: 'What was done', value: function (r) { return r.description || ''; },
        cell: function (r) { return h('span', null, [r.description || '', r.versions > 1 ? h('span', { class: 'as-chip muted', title: 'Corrected' }, 'edited') : null]); } },
      { key: 'who', header: 'By', value: function (r) { return (r.performed_by && r.performed_by.text) || r.by || ''; } },
      { key: 'downtime_days', header: 'Downtime', align: 'right', value: function (r) { return r.downtime_days || 0; },
        cell: function (r) { return r.downtime_days ? r.downtime_days + ' d' : ''; } },
    ];
    if (fin) {
      cols.push({ key: 'cost', header: 'Cost', align: 'right', value: function (r) { return typeof r.cost === 'number' ? r.cost : 0; },
        cell: function (r) { return ui.money(r.cost, cur); } });
      cols.push({ key: 'vendor', header: 'Vendor', hidden: true, value: function (r) { return ui.recordLabel('vendors', r.vendor_id) || r.vendor || ''; } });
    }
    if (edit) {
      cols.push({ key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (r) {
        return h('span', { class: 'as-row-acts' }, [
          h('button', { type: 'button', class: 'ghost', 'data-act': 'edit', onclick: function (e) { e.stopPropagation(); logDialog(it, ui, r, res, reload); } }, 'Edit'),
          h('button', { type: 'button', class: 'ghost danger', 'data-act': 'void', onclick: function (e) { e.stopPropagation(); voidDialog(it, ui, r, reload); } }, 'Void'),
        ]);
      } });
    }
    const host = h('div');
    body.appendChild(host);
    ui.S.view = createTable(host, {
      key: 'as-maint', scope: 'org', caption: 'Maintenance records', persist: false, csv: true, rows: list(res.records),
      noun: { one: 'record', many: 'records' }, ids: { table: 'as-maint' }, rowAttrs: function (r) { return { 'data-mt': r.id }; },
      empty: 'No maintenance logged yet.', columns: cols,
    });
  });
}

// Log a new record (prev null; `type` preselects one) or correct `prev`. `info` is the GET response
// (lamp link, open damage report).
export function logDialog(it, ui, prev, info, done, type) {
  const S = ui.S;
  const p = prev || null;
  const lamp = (info && info.lamp) || {};
  const damage = (info && info.damage) || {};
  const date = h('input', { type: 'date', id: 'as-mt-date', value: p ? p.date : today() });
  const kind = ui.select(ui.blank('Choose').concat(ui.picklist('maintenance_type')), p ? p.type : (type || ''), { id: 'as-mt-type' });
  const desc = h('textarea', { id: 'as-mt-desc', rows: 3 });
  desc.value = p ? (p.description || '') : (type === 'repair' && damage.note ? 'Repaired: ' + damage.note : '');
  const who = h('input', { type: 'text', id: 'as-mt-who', autocomplete: 'off', value: p && p.performed_by ? p.performed_by.text || '' : '' });
  const down = h('input', { type: 'number', id: 'as-mt-down', min: '0', step: '1', inputmode: 'numeric', value: p && p.downtime_days ? String(p.downtime_days) : '' });
  const fin = ui.can('financial');
  const cost = h('input', { type: 'text', id: 'as-mt-cost', inputmode: 'decimal', autocomplete: 'off', value: p && typeof p.cost === 'number' ? String(p.cost) : '' });
  const vendor = ui.select(ui.blank('None').concat(ui.recordOptions('vendors')), p ? p.vendor_id || '' : '', { id: 'as-mt-vendor' });
  const issue = h('input', { type: 'checkbox', id: 'as-mt-issue', checked: !!lamp.stock });
  const lampLoc = ui.select(ui.blank('Its usual location').concat(ui.locationOptions()), '', { id: 'as-mt-lamp-loc' });
  const reset = h('input', { type: 'checkbox', id: 'as-mt-reset', checked: true });
  const back = h('input', { type: 'checkbox', id: 'as-mt-back', checked: type === 'repair' });
  const lampBox = h('div', { class: 'as-mt-lamp', id: 'as-mt-lampbox', hidden: true }, [
    lamp.stock ? h('label', { class: 'as-toggle' }, [issue, h('span', null, 'Take a lamp from stock')]) : h('p', { class: 'as-muted' }, 'No lamp stock item is linked to this asset; edit its Lamp field to take one from stock.'),
    lamp.stock ? ui.field('From', lampLoc) : null,
    h('label', { class: 'as-toggle' }, [reset, h('span', null, 'Reset lamp hours to 0')]),
  ]);
  function sync() { lampBox.hidden = !!p || kind.value !== 'lamp_change'; }
  S.offs.push(on(kind, 'change', sync));
  sync();
  const descField = ui.field('What was done', desc);
  descField.classList.add('as-wide');
  const rows = [ui.field('Date', date), ui.field('Type', kind), descField, ui.field('Done by', who, 'Person or company'),
    ui.field('Downtime (days)', down)];
  if (fin) rows.push(ui.field('Cost', cost), ui.field('Vendor', vendor));
  ui.dialog({
    title: p ? 'Correct maintenance record' : (type === 'repair' ? 'Log repair' : 'Log maintenance'), id: 'as-mt-dlg',
    body: h('div', null, [
      h('div', { class: 'as-form' }, rows), lampBox,
      !p && needsRepair(it) ? h('label', { class: 'as-toggle' }, [back, h('span', null, 'Back in service (In stock, condition Good)')]) : null,
      p ? h('p', { class: 'as-muted' }, 'The earlier version stays in the record\u2019s history.') : null,
    ]),
    buttons: [{ label: 'Cancel' }, { label: p ? 'Save correction' : 'Log', primary: true, act: 'save', run: function () {
      const res = maintenanceBody({
        date: date.value, type: kind.value, description: desc.value, performed_by: who.value, downtime_days: down.value,
        cost: fin ? cost.value : (p && typeof p.cost === 'number' ? String(p.cost) : ''), vendor_id: fin ? vendor.value : (p ? p.vendor_id || '' : ''),
        vendor: p ? p.vendor || '' : '',
      }, p);
      if (res.error) throw new Error(res.error);
      const out = res.body;
      if (!p && kind.value === 'lamp_change') {
        if (lamp.stock && !issue.checked) out.issue_lamp = false;
        if (lamp.stock && issue.checked && lampLoc.value) out.lamp = { location: lampLoc.value };
        if (!reset.checked) out.reset_hours = false;
      }
      if (!p && needsRepair(it) && back.checked) out.back_in_service = true;
      return S.api.logMaintenance(it.id, out).then(function (r) {
        const tx = r.record && r.record.lamp && r.record.lamp.tx;
        ui.toast(p ? 'Record corrected' : tx ? 'Logged; one lamp taken from stock' : 'Logged', 'ok');
        done();
      });
    } }],
  });
}

function voidDialog(it, ui, rec, done) {
  const reason = h('input', { type: 'text', id: 'as-mt-void-reason', autocomplete: 'off' });
  const tx = rec.lamp && rec.lamp.tx;
  ui.dialog({
    title: 'Void this record?', id: 'as-mt-void-dlg',
    body: h('div', null, [
      h('p', null, (rec.date || '') + ' \u00B7 ' + (rec.description || '')),
      tx ? h('p', { class: 'as-muted' }, 'The lamp it took from stock goes back on the shelf. Lamp hours stay as they are.') : null,
      ui.field('Reason', reason),
    ]),
    buttons: [{ label: 'Cancel' }, { label: 'Void', primary: true, danger: true, act: 'void', run: function () {
      return ui.S.api.logMaintenance(it.id, { supersedes: rec.id, void: true, reason: reason.value.trim() }).then(function () { ui.toast('Record voided', 'ok'); done(); });
    } }],
  });
}

// The asset header's Log repair (after a damaged check-in or damage report).
export function logRepair(it, ui, done) {
  return ui.S.api.shelfMaintenance(it.id).then(function (info) { logDialog(it, ui, null, info, done, 'repair'); },
    function (e) { ui.toast(ui.errMsg(e), 'err'); });
}
