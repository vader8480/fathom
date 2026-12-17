// Import and export screens of the asset inventory page (SPEC §6.18 Import and
// export, FR-AIM-82, 83). Import is upload → map columns → preview → apply; the
// server keeps the upload for a day and nothing is written before Apply. The
// page's shared pieces come in as `ui` from assets-app.js.
import { h } from './dom.js';
import { createTable } from './datatable.js';
import { buildHash, exportUrl, importDetail, importMapping, importSummary, IMPORT_ENTITIES, IMPORT_MODES, IMPORT_RESULTS } from './assets-core.js';

function list(v) { return Array.isArray(v) ? v : []; }

function readFile(file) {
  return new Promise(function (resolve, reject) {
    const fr = new FileReader();
    fr.onload = function () { resolve(String(fr.result || '')); };
    fr.onerror = function () { reject(new Error('Could not read ' + file.name)); };
    fr.readAsDataURL(file);
  });
}

function download(href) {
  const link = h('a', { href: href, target: '_blank', rel: 'noopener' });
  document.body.appendChild(link);
  link.click();
  setTimeout(function () { link.remove(); }, 1000);
}

// Download a list as CSV or Excel; `query` is the list's current filters.
export function exportDialog(entity, noun, query, ui) {
  const format = ui.select([{ value: 'xlsx', label: 'Excel workbook (.xlsx)' }, { value: 'csv', label: 'CSV (UTF-8)' }], 'xlsx', { id: 'as-exp-format' });
  const filtered = Object.keys(query || {}).some(function (k) { return k !== 'page' && k !== 'size' && query[k]; });
  ui.dialog({
    title: 'Export ' + noun, id: 'as-exp-dlg',
    body: h('div', { class: 'as-form' }, [
      ui.field('Format', format),
      h('p', { class: 'as-sub' }, filtered ? 'Exports the rows that match the current search and filters.' : 'Exports every row.'),
    ]),
    buttons: [{ label: 'Cancel' }, { label: 'Download', primary: true, act: 'export', run: function () {
      download(ui.S.api.rawUrl(exportUrl(entity, format.value, query)));
      return null;
    } }],
  });
}

export function exportButton(entity, noun, getQuery, ui) {
  return h('button', { type: 'button', id: 'as-export-' + entity, onclick: function () { exportDialog(entity, noun, getQuery ? getQuery() : {}, ui); } }, 'Export');
}

export function viewImport(main, r, ui) {
  const S = ui.S;
  main.appendChild(ui.head('Import', 'Add or update assets, stock, locations or library models from a CSV or Excel sheet. Nothing is saved until you press Import.', null));
  const file = h('input', { type: 'file', id: 'as-imp-file', accept: '.csv,.tsv,.txt,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  const upMsg = h('p', { class: 'as-sub', id: 'as-imp-msg', role: 'status', 'aria-live': 'polite' });
  main.appendChild(h('section', { class: 'as-card as-imp-step' }, [
    h('h2', { class: 'as-h2' }, '1. Choose a file'),
    h('p', { class: 'as-sub' }, 'CSV, TSV or .xlsx, up to 10,000 rows. Tip: export a list first to get a sheet with the right columns.'),
    file, upMsg,
  ]));
  const mapHost = h('section', { class: 'as-card as-imp-step', id: 'as-imp-setup', hidden: true });
  const prevHost = h('section', { class: 'as-card as-imp-step', id: 'as-imp-preview-card', hidden: true });
  main.appendChild(mapHost);
  main.appendChild(prevHost);

  let up = null;
  let picks = {};
  let table = null;
  const libraryEdit = !!(S.dash && S.dash.library_edit);
  const entities = IMPORT_ENTITIES.filter(function (e) { return e.value !== 'models' || libraryEdit; });
  const entity = ui.select(entities, 'assets', { id: 'as-imp-entity' });
  const sheet = h('select', { id: 'as-imp-sheet' });
  const sheetField = ui.field('Sheet', sheet);
  const mode = ui.select(IMPORT_MODES, 'upsert', { id: 'as-imp-mode' });
  const dates = ui.select([{ value: 'mdy', label: 'Month first (3/14/2025)' }, { value: 'dmy', label: 'Day first (14/3/2025)' }], 'mdy', { id: 'as-imp-dates' });
  const grid = h('div', { class: 'as-imp-map', id: 'as-imp-map' });
  const previewBtn = h('button', { type: 'button', class: 'primary', id: 'as-imp-preview' }, 'Preview');
  const counts = h('p', { class: 'as-imp-counts', id: 'as-imp-counts', role: 'status', 'aria-live': 'polite' });
  const rowsHost = h('div', { class: 'as-imp-rows' });
  const applyBtn = h('button', { type: 'button', class: 'primary', id: 'as-imp-apply', disabled: true }, 'Import');
  const done = h('div', { class: 'as-imp-done', id: 'as-imp-done', role: 'status', hidden: true });

  mapHost.appendChild(h('h2', { class: 'as-h2' }, '2. Match the columns'));
  mapHost.appendChild(h('div', { class: 'as-form as-imp-opts' }, [ui.field('What the rows are', entity), sheetField,
    ui.field('When a row matches an existing one', mode), ui.field('Dates in the file', dates)]));
  mapHost.appendChild(h('p', { class: 'as-sub' }, 'Assets match by Fathom id or asset tag, stock by id or SKU, locations by id or name, models by manufacturer and model. Leave a column on "Skip" to ignore it.'));
  mapHost.appendChild(grid);
  mapHost.appendChild(h('div', { class: 'as-imp-actions' }, [previewBtn]));
  prevHost.appendChild(h('h2', { class: 'as-h2' }, '3. Check and import'));
  prevHost.appendChild(counts);
  prevHost.appendChild(rowsHost);
  prevHost.appendChild(h('div', { class: 'as-imp-actions' }, [applyBtn]));
  prevHost.appendChild(done);

  function curSheet() {
    return list(up && up.sheets).filter(function (s) { return s.name === sheet.value; })[0] || list(up && up.sheets)[0];
  }
  function stale() {
    applyBtn.disabled = true;
    if (!prevHost.hidden) counts.textContent = 'The settings changed. Preview again before importing.';
  }
  function drawGrid() {
    const sh = curSheet();
    const fields = list(up.fields[entity.value]);
    picks = Object.assign({}, (sh && sh.suggest && sh.suggest[entity.value]) || {});
    grid.innerHTML = '';
    if (!sh || !list(sh.columns).length) { grid.appendChild(h('p', { class: 'as-sub' }, 'This sheet has no columns.')); return; }
    const opts = [{ value: '', label: 'Skip' }].concat(fields.map(function (f) { return { value: f.key, label: f.label }; }));
    grid.appendChild(h('div', { class: 'as-imp-map-row as-imp-map-head', 'aria-hidden': 'true' }, [h('span', null, 'Column in the file'), h('span', null, 'Examples'), h('span', null, 'Fathom field')]));
    list(sh.columns).forEach(function (c) {
      const label = c.header || 'Column ' + (c.index + 1);
      const sel = ui.select(opts, picks[c.index] || '', { 'data-col': c.index, 'aria-label': 'Field for ' + label });
      sel.addEventListener('change', function () { picks[c.index] = sel.value; stale(); });
      grid.appendChild(h('div', { class: 'as-imp-map-row' + (picks[c.index] ? ' on' : '') }, [
        h('span', { class: 'as-imp-col' }, label),
        h('span', { class: 'as-imp-samples' }, list(c.samples).join(' \u00B7 ') || '\u2014'),
        sel,
      ]));
    });
  }
  function body() {
    return { id: up.id, entity: entity.value, sheet: sheet.value, mapping: importMapping(picks), mode: mode.value, date_order: dates.value };
  }
  function showRows(res) {
    const rows = list(res.rows).map(function (x) { return Object.assign({ detail: importDetail(x) }, x); });
    const opts = {
      key: 'as-import', scope: 'org', caption: 'Import rows', noun: { one: 'row', many: 'rows' }, rows: rows,
      ids: { table: 'as-imp-rows' },
      columns: [
        { key: 'row', header: 'Row', width: 70, align: 'right' },
        { key: 'action', header: 'Result', filterable: true,
          cell: function (x) { return h('span', { class: 'as-chip as-imp-act ' + x.action }, IMPORT_RESULTS[x.action] || x.action); },
          value: function (x) { return IMPORT_RESULTS[x.action] || x.action; } },
        { key: 'label', header: 'Item' },
        { key: 'detail', header: 'Details' },
      ],
      rowAttrs: function (row) { return { 'data-row': row.row }; },
    };
    if (table) table.setRows(rows); else table = createTable(rowsHost, opts);
  }
  function run(apply) {
    const btn = apply ? applyBtn : previewBtn;
    btn.disabled = true;
    done.hidden = true;
    return S.api[apply ? 'shelfImportApply' : 'shelfImportPreview'](body()).then(function (res) {
      prevHost.hidden = false;
      counts.textContent = (apply ? 'Imported: ' : 'Preview: ') + importSummary(res.counts);
      showRows(res);
      previewBtn.disabled = false;
      const n = (res.counts.create || 0) + (res.counts.update || 0);
      if (apply) {
        applyBtn.disabled = true;
        done.innerHTML = '';
        done.appendChild(h('p', null, 'Done. ' + importSummary(res.counts) + '.'));
        if (res.counts.error) {
          done.appendChild(h('p', null, [h('a', { href: S.api.shelfImportErrorsUrl(res.id), id: 'as-imp-errors', download: '' }, 'Download the rows with problems (CSV)'),
            ' \u2014 fix them in the file and import it again.']));
        }
        const view = entity.value === 'models' ? null : entity.value === 'locations' ? 'dashboard' : entity.value;
        if (view) done.appendChild(h('p', null, h('a', { href: buildHash({ view: view }) }, 'Open ' + (view === 'dashboard' ? 'the dashboard' : view))));
        done.hidden = false;
        ui.toast('Import finished: ' + importSummary(res.counts));
      } else {
        applyBtn.disabled = !n;
        applyBtn.textContent = n ? 'Import ' + n + ' ' + (n === 1 ? 'row' : 'rows') : 'Nothing to import';
        if (res.counts.error) counts.textContent += '. Rows with problems are left out.';
      }
    }, function (e) {
      btn.disabled = false;
      if (apply) applyBtn.disabled = true;
      ui.toast(ui.errMsg(e), 'err');
    });
  }

  file.addEventListener('change', function () {
    const f = file.files && file.files[0];
    if (!f) return;
    upMsg.textContent = 'Reading ' + f.name + '\u2026';
    mapHost.hidden = true;
    prevHost.hidden = true;
    readFile(f).then(function (data) {
      return S.api.shelfImportInspect({ name: f.name, data: data });
    }).then(function (res) {
      up = res;
      sheet.innerHTML = '';
      list(res.sheets).forEach(function (s) { sheet.appendChild(h('option', { value: s.name }, s.name + ' (' + s.rows + ' rows)')); });
      sheetField.hidden = list(res.sheets).length < 2;
      const first = list(res.sheets)[0];
      if (first && first.entity && entities.some(function (e) { return e.value === first.entity; })) entity.value = first.entity;
      upMsg.textContent = f.name + ': ' + list(res.sheets).map(function (s) { return s.rows + ' rows'; }).join(', ') + '.';
      drawGrid();
      mapHost.hidden = false;
    }, function (e) {
      upMsg.textContent = ui.errMsg(e);
    });
  });
  entity.addEventListener('change', function () { drawGrid(); stale(); });
  sheet.addEventListener('change', function () { drawGrid(); stale(); });
  mode.addEventListener('change', stale);
  dates.addEventListener('change', stale);
  previewBtn.addEventListener('click', function () { run(false); });
  applyBtn.addEventListener('click', function () { run(true); });
  return Promise.resolve();
}
