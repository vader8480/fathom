// Asset inventory page core (assets-core.js) and the DataTable remote helpers (SPEC §6.18, §6.13).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  parseHash, buildHash, itemsQuery, tiles, statusOf, statusOptions, formFields, formPatch, fieldValue, eventLine, itemActions, money,
  uploadKinds, fileSize, isImage, txEffects, txLine, lowOnly, qty,
  addRecent, matchPerson, checkoutBody, addDays, RECENT_PEOPLE_MAX,
  codeFromScan, labelsUrl, quickActions,
  importMapping, importSummary, importDetail, exportUrl, VIEWS,
  slugKey, categoryBody, modelChoices, picklistBody, settingsPatch, tagPreview, PICKLIST_NAMES,
  maintenanceBody, maintenanceSummary, ASSET_TABS,
  assetTabs, kitBlockedText, kitReturnBody, kitReturnSummary, auditProgress, auditCompleteBody, AUDIT_RESULTS, tiles as tilesOf,
  contractBody, contractsQuery, coverageRows, recordKind, CONTRACT_FILTERS,
  rackFit, locationTree, locationId, locationEdit, rackLabel, elevationRows,
} from '../../fathom/static/js/assets-core.js';
import { remoteView, remoteKey } from '../../fathom/static/js/datatable-core.js';

test('hash routes round-trip and fall back to the dashboard', () => {
  assert.deepEqual(parseHash(''), { view: 'dashboard', id: '', tab: '', query: {} });
  assert.deepEqual(parseHash('#/nope'), { view: 'dashboard', id: '', tab: '', query: {} });
  assert.deepEqual(parseHash('#/assets/it-abcd1234'), { view: 'assets', id: 'it-abcd1234', tab: 'overview', query: {} });
  assert.deepEqual(parseHash('#/assets/it-abcd1234/history'), { view: 'assets', id: 'it-abcd1234', tab: 'history', query: {} });
  assert.equal(parseHash('#/assets/it-abcd1234/files').tab, 'files');
  assert.equal(parseHash('#/assets/it-abcd1234/bogus').tab, 'overview');
  assert.equal(parseHash('#/assets/../x').id, '');
  const r = parseHash('#/assets?f.status=overdue|checked_out&q=sm58');
  assert.deepEqual(r.query, { 'f.status': 'overdue|checked_out', q: 'sm58' });
  assert.equal(buildHash(r), '#/assets?f.status=overdue|checked_out&q=sm58');
  assert.equal(buildHash({ view: 'assets', id: 'it-abcd1234', tab: 'overview' }), '#/assets/it-abcd1234');
  assert.equal(buildHash({ view: 'assets', id: 'it-abcd1234', tab: 'history' }), '#/assets/it-abcd1234/history');
  assert.equal(buildHash({ view: 'people', id: 'it-abcd1234' }), '#/people');
});

test('table state maps to the items query: sort keys, | filters, paging', () => {
  const q = itemsQuery({ q: ' sm58 ', sort: { col: 'location', dir: -1 }, filters: { status: ['overdue', 'in_repair'], bogus: ['x'], category: [] }, page: 3, pageSize: 25 },
    { archived: '1', empty: '' });
  assert.deepEqual(q, { q: 'sm58', sort: '-location', 'f.status': 'overdue|in_repair', page: 3, size: 25, archived: '1' });
  assert.deepEqual(itemsQuery({ sort: { col: 'department', dir: 1 } }), { page: 1, size: 50 }, 'unsortable columns send no sort');
});

test('dashboard tiles carry counts, warnings and list links', () => {
  const t = tiles({ counts: { assets: 12, overdue: 2, checked_out: 3, damaged: 0 }, lifecycles: { in_repair: 1 } });
  const by = {};
  t.forEach((x) => { by[x.key] = x; });
  assert.equal(by.assets.n, 12);
  assert.equal(by.assets.href, '#/assets');
  assert.equal(by.overdue.warn, true);
  assert.equal(by.damaged.warn, false);
  assert.equal(by.in_repair.n, 1);
  assert.equal(by.overdue.href, '#/assets?f.status=overdue');
  assert.equal(by.damaged.href, '#/assets?f.condition=broken');
  assert.equal(by.lost.n, 0);
  assert.equal(by.assets.sub, undefined);
});

test('contract and licence tiles carry the 30 and 60-day counts', () => {
  const t = tiles({ counts: { contracts_expiring: 2, licenses_expiring: 1 },
    expiring: { contracts: { 30: 1, 60: 1, 90: 2 }, licenses: { 30: 1, 60: 1, 90: 1 } } });
  const by = {};
  t.forEach((x) => { by[x.key] = x; });
  assert.equal(by.contracts_expiring.sub, '1 in 30 days \u00B7 1 in 60');
  assert.equal(by.licenses_expiring.sub, '1 in 30 days \u00B7 1 in 60');
  assert.equal(tiles({ counts: {} }).filter((x) => x.key === 'contracts_expiring')[0].sub, '');
});

test('status chip and filter choices', () => {
  const labels = { in_stock: 'Available', in_repair: 'In repair', disposed: 'Disposed' };
  assert.deepEqual(statusOf({ assignment: { to: 'Ann', due: '2026-01-01' } }, labels, '2026-02-01'), { text: 'Overdue: Ann', tone: 'warn' });
  assert.deepEqual(statusOf({ assignment: { to: 'Ann', due: '2026-03-01' } }, labels, '2026-02-01'), { text: 'Out: Ann', tone: 'out' });
  assert.deepEqual(statusOf({}, labels), { text: 'Available', tone: 'ok' });
  assert.deepEqual(statusOf({ lifecycle: 'in_repair' }, labels), { text: 'In repair', tone: 'warn' });
  assert.deepEqual(statusOf({ lifecycle: 'disposed' }, labels), { text: 'Disposed', tone: 'muted' });
  assert.deepEqual(statusOf({ disposal: { state: 'requested' } }, labels), { text: 'Disposal requested', tone: 'warn' });
  const opts = statusOptions([{ id: 'in_stock', label: 'Available' }, { id: 'old', label: 'Old', retired: true }]);
  assert.deepEqual(opts.map((o) => o.value), ['checked_out', 'overdue', 'disposal_requested', 'warranty_expiring', 'not_audited', 'eol_soon', 'in_stock']);
});

test('the form hides financial fields without the capability and patches only changes', () => {
  assert.ok(!formFields(['view', 'edit']).some((f) => f.key === 'cost'));
  assert.ok(formFields(['view', 'edit', 'financial']).some((f) => f.key === 'cost'));
  const fields = formFields(['financial']);
  assert.equal(fieldValue({ kind: 'money' }, '$1,250.50'), 1250.5);
  assert.equal(fieldValue({ kind: 'int' }, 'x'), undefined);
  assert.deepEqual(formPatch(fields, { name: 'Mic', serial: '', cost: '12' }, null), { patch: { name: 'Mic', cost: 12 } });
  assert.deepEqual(formPatch(fields, { name: '' }, null), { error: 'name' });
  assert.deepEqual(formPatch(fields, { quantity: 'many' }, null), { error: 'quantity' });
  const item = { name: 'Mic', serial: 'A1', cost: 12, category: 'audio' };
  assert.deepEqual(formPatch(fields, { name: 'Mic', serial: '', cost: '12', notes: '', category: '' }, item), { patch: { serial: null } });
  assert.deepEqual(formPatch(fields, { name: 'Mic 2', cost: '15' }, item), { patch: { name: 'Mic 2', cost: 15 } });
});

test('history lines name the action, the changes and the note', () => {
  const l = eventLine({ at: '2026-12-01T10:20:30Z', action: 'moved', by: 'ann', changes: { location: ['a', 'b'] }, note: 'shelf 2' }, { location: 'Location' });
  assert.equal(l.when, '2026-12-01 10:20');
  assert.equal(l.title, 'Moved by ann');
  assert.equal(l.detail, 'Location: a \u2192 b \u00B7 \u201Cshelf 2\u201D');
  assert.equal(eventLine({ action: 'checked_out', to: 'Bo', due: '2026-12-08' }).detail, 'to Bo \u00B7 due 2026-12-08');
  assert.equal(eventLine({ action: 'something_new' }).title, 'something new');
});

test('item actions follow capabilities and state', () => {
  const vol = ['view', 'circulate'];
  const tech = ['view', 'financial', 'circulate', 'edit'];
  const mgr = tech.concat(['manage']);
  assert.deepEqual(Object.keys(itemActions({}, vol)).filter((k) => itemActions({}, vol)[k]), ['checkout', 'damage']);
  assert.equal(itemActions({ quantity: 4 }, tech).checkout, false, 'pools are not checked out');
  assert.equal(itemActions({ assignment: { to: 'x' } }, vol).checkin, true);
  assert.equal(itemActions({ assignment: { to: 'x' } }, tech).dispose, false);
  assert.equal(itemActions({ disposal: { state: 'requested' } }, tech).decide, false);
  assert.equal(itemActions({ disposal: { state: 'requested' } }, mgr).decide, true);
  assert.equal(itemActions({ lifecycle: 'disposed' }, tech).checkout, false);
  assert.equal(itemActions({ archived: true }, tech).restore, true);
  assert.equal(itemActions({ archived: true }, tech).edit, false);
  assert.equal(itemActions({ lifecycle: 'in_repair' }, tech).repair, true);
  assert.equal(itemActions({ condition: 'broken' }, vol).repair, false, 'logging a repair needs edit');
  assert.equal(itemActions({}, tech).repair, false);
});

test('money formats numbers only', () => {
  assert.equal(money(1234.5, 'USD'), '$1,234.50');
  assert.equal(money(null, 'USD'), '');
  assert.equal(money('12', 'USD'), '');
});

test('DataTable remote view clamps the page to the server total', () => {
  const v = remoteView({ rows: [{ id: 1 }, { id: 2 }], total: 52, all: 60 }, { page: 2, pageSize: 50 });
  assert.deepEqual([v.total, v.filtered, v.pages, v.page, v.start, v.pageRows.length], [60, 52, 2, 2, 50, 2]);
  const e = remoteView(null, { page: 4, pageSize: 25 });
  assert.deepEqual([e.total, e.filtered, e.pages, e.page, e.rows.length], [0, 0, 1, 1, 0]);
  assert.equal(remoteView({ rows: [], total: 5 }, { pageSize: 50 }).total, 5, 'without all, total is the match count');
});

test('DataTable remote key ignores order of filter values and empty filters', () => {
  const a = remoteKey({ q: 'x ', sort: { col: 'name', dir: 1 }, filters: { s: ['b', 'a'], e: [] }, page: 1, pageSize: 50 });
  const b = remoteKey({ q: 'x', sort: { col: 'name', dir: 1 }, filters: { s: ['a', 'b'] }, page: 1, pageSize: 50 });
  assert.equal(a, b);
  assert.notEqual(a, remoteKey({ q: 'x', sort: { col: 'name', dir: 1 }, filters: { s: ['a', 'b'] }, page: 2, pageSize: 50 }));
});

test('upload kinds follow the inventory permissions', () => {
  const kinds = (caps, entity) => uploadKinds(caps, entity).map((k) => k.value);
  assert.deepEqual(kinds(['view', 'circulate'], 'items'), ['damage'], 'volunteers add damage photos only');
  assert.deepEqual(kinds(['view', 'circulate'], 'people'), []);
  assert.deepEqual(kinds(['view', 'circulate', 'edit'], 'items'), ['photo', 'manual', 'warranty', 'damage', 'document', 'other']);
  assert.deepEqual(kinds(['view', 'circulate', 'edit', 'financial'], 'models'), ['photo', 'manual', 'invoice', 'receipt', 'warranty', 'document', 'other']);
  assert.deepEqual(kinds(['view', 'financial'], 'items'), []);
});

test('file sizes and image detection', () => {
  assert.equal(fileSize(900), '900 B');
  assert.equal(fileSize(2048), '2 KB');
  assert.equal(fileSize(5 * 1024 * 1024 + 300000), '5.3 MB');
  assert.equal(isImage({ mime: 'image/png' }), true);
  assert.equal(isImage({ mime: 'image/heic' }), false, 'HEIC downloads; browsers cannot show it inline');
  assert.equal(isImage(null), false);
});

test('stock routes, the low-stock tile and the ledger lines', () => {
  assert.deepEqual(parseHash('#/stock/sk-abcd1234'), { view: 'stock', id: 'sk-abcd1234', tab: '', query: {} });
  assert.equal(parseHash('#/stock/it-abcd1234').id, '');
  assert.equal(buildHash({ view: 'stock', id: 'sk-abcd1234' }), '#/stock/sk-abcd1234');
  const low = tiles({ counts: { low_stock: 2 } }).filter((t) => t.key === 'low_stock')[0];
  assert.deepEqual([low.n, low.warn, low.href], [2, true, '#/stock?low=1']);
  assert.deepEqual(txEffects({ type: 'transfer', qty: 10, from: 'a', to: 'b' }), [['a', -10], ['b', 10]]);
  assert.deepEqual(txEffects({ type: 'write_off', qty: 3, from: 'a', reverses: 'tx-1' }), [['a', 3]]);
  assert.deepEqual(txEffects({ type: 'adjust', location: 'a', delta: -2.5 }), [['a', -2.5]]);
  const labels = { a: 'Store A', b: 'Store B' };
  const tr = txLine({ id: 'tx-1', at: '2026-12-17T18:00:00Z', by: 'tom', type: 'transfer', qty: 10, from: 'a', to: 'b' }, labels, 'each');
  assert.deepEqual([tr.what, tr.change, tr.where, tr.reversible], ['Transferred by tom', '10', 'Store A \u2192 Store B', true]);
  const iss = txLine({ id: 'tx-2', type: 'issue', qty: 12, from: 'a', issued_to: { text: 'Youth' }, reversed_by: 'tx-3' }, labels, 'ft');
  assert.deepEqual([iss.change, iss.detail, iss.reversible], ['-12 ft', 'to Youth \u00B7 reversed', false]);
  const rev = txLine({ id: 'tx-3', type: 'issue', qty: 12, from: 'a', reverses: 'tx-2' }, labels, 'each');
  assert.deepEqual([rev.what, rev.change, rev.reversible], ['Reversed: Issued', '+12', false]);
  assert.equal(txLine({ type: 'adjust', location: 'a', delta: -10.5, counted: 990, reason: 'count' }, labels, 'ft').detail, 'counted 990 ft \u00B7 \u201Ccount\u201D');
  assert.deepEqual(lowOnly([{ low: true, id: 1 }, { low: false, id: 2 }], true).map((x) => x.id), [1]);
  assert.equal(qty(1000.5, 'each'), '1000.5');
});

test('check-out helpers: recent people, person match, body, due dates', () => {
  let r = [];
  for (let i = 0; i < 8; i++) r = addRecent(r, { id: 'pe-' + i, name: 'P' + i });
  assert.equal(r.length, RECENT_PEOPLE_MAX);
  assert.equal(r[0].id, 'pe-7');
  r = addRecent(r, { id: 'pe-4', name: 'P4' });
  assert.deepEqual(r.slice(0, 2).map((p) => p.id), ['pe-4', 'pe-7']);
  assert.equal(r.filter((p) => p.id === 'pe-4').length, 1);
  assert.deepEqual(addRecent(r, {}), r);
  const people = [{ id: 'pe-a', name: 'Sam Borrower' }, { id: 'pe-b', name: 'Old Name', archived: true }];
  assert.equal(matchPerson(people, '  sam borrower ').id, 'pe-a');
  assert.equal(matchPerson(people, 'Old Name'), null);
  assert.deepEqual(checkoutBody(people, 'Sam Borrower', '2027-01-08', ''), { person: 'pe-a', due: '2027-01-08' });
  assert.deepEqual(checkoutBody(people, 'Front desk', '', ' spare '), { to: 'Front desk', due: '', note: 'spare' });
  assert.equal(addDays('2026-12-28', 7), '2027-01-04');
  assert.equal(addDays('nope', 1), '');
  assert.equal(parseHash('#/me').view, 'me');
});

test('scan routes: #/scan, #/scan/<item or stock id>, ?code= for a miss', () => {
  assert.deepEqual(parseHash('#/scan'), { view: 'scan', id: '', tab: '', query: {} });
  assert.equal(parseHash('#/scan/it-ab12cd34').id, 'it-ab12cd34');
  assert.equal(parseHash('#/scan/sk-ab12cd34').id, 'sk-ab12cd34');
  assert.equal(parseHash('#/scan/nope').id, '');
  assert.equal(parseHash('#/scan?code=PJJ%2F1').query.code, 'PJJ/1');
  assert.equal(buildHash({ view: 'scan', id: 'sk-ab12cd34' }), '#/scan/sk-ab12cd34');
  assert.equal(buildHash({ view: 'scan', query: { code: 'X 1' } }), '#/scan?code=X%201');
});

test('codeFromScan takes the code out of a label URL or trims a typed one', () => {
  assert.equal(codeFromScan('  PJJ-0042 \n'), 'PJJ-0042');
  assert.equal(codeFromScan('https://fathom.example/t/PJJ-0042'), 'PJJ-0042');
  assert.equal(codeFromScan('http://10.6.9.239:8080/fathom/t/A%2FB?x=1#y'), 'A/B');
  assert.equal(codeFromScan('/t/%E0%A4%A'), '%E0%A4%A');
  assert.equal(codeFromScan(null), '');
  assert.equal(codeFromScan('x'.repeat(300)).length, 128);
});

test('labelsUrl builds the download query and drops defaults', () => {
  assert.equal(labelsUrl({ items: ['it-1', 'it-2'], preset: 'brady-m511-1x05' }), 'api/v2/shelf/labels?items=it-1,it-2&preset=brady-m511-1x05');
  assert.equal(labelsUrl({ stock: ['sk-1'], format: 'zip', code128: true, skip: 3.7, extra: ' Property of CCC ' }),
    'api/v2/shelf/labels?stock=sk-1&format=zip&code128=1&skip=3&extra=Property%20of%20CCC');
  assert.equal(labelsUrl({ items: ['a'], format: 'pdf', skip: 0, extra: '  ' }), 'api/v2/shelf/labels?items=a');
});

test('quickActions follows itemActions: check out, check in, report damage', () => {
  const caps = ['view', 'circulate', 'edit'];
  assert.deepEqual(quickActions({ id: 'it-1', lifecycle: 'in_service' }, caps), ['checkout', 'damage']);
  assert.deepEqual(quickActions({ id: 'it-1', lifecycle: 'in_service', assignment: { to: 'A' } }, caps), ['checkin', 'damage']);
  assert.deepEqual(quickActions({ id: 'it-1', lifecycle: 'in_service' }, ['view']), []);
});

test('import: mapping drops skipped columns and keeps the first column per field', () => {
  assert.deepEqual(importMapping({ 2: 'name', 0: 'asset_tag', 1: '', 3: 'name', 10: 'serial' }), { 0: 'asset_tag', 2: 'name', 10: 'serial' });
  assert.deepEqual(importMapping(null), {});
});

test('import: summary and row detail lines', () => {
  assert.equal(importSummary({ create: 495, update: 1, skip: 0, error: 5 }), '495 new \u00B7 1 update \u00B7 5 problems');
  assert.equal(importSummary({ skip: 3, error: 1 }), '3 unchanged \u00B7 1 problem');
  assert.equal(importSummary({}), 'No rows');
  assert.equal(importDetail({ messages: [{ field: 'Purchased', message: 'not a date' }, { field: '', message: 'tag is taken' }] }), 'Purchased: not a date; tag is taken');
  assert.equal(importDetail({ changes: ['purchase_date', 'name'] }), 'Changes purchase date, name');
  assert.equal(importDetail({}), '');
});

test('export: URL keeps filters, drops paging, and import is an edit-only view', () => {
  assert.equal(exportUrl('assets', 'xlsx', { q: 'shure mic', 'f.status': 'checked_out', page: 3, size: 50, archived: '' }),
    'api/v2/shelf/export/assets.xlsx?f.status=checked_out&q=shure%20mic');
  assert.equal(exportUrl('people', 'csv', {}), 'api/v2/shelf/export/people.csv');
  assert.equal(VIEWS.filter((v) => v.key === 'import')[0].cap, 'edit');
  assert.equal(parseHash('#/import').view, 'import');
  assert.equal(eventLine({ action: 'created', via: 'import', by: 'pat' }).detail, 'imported');
});

test('catalog: keys from labels', () => {
  assert.equal(slugKey('Lamp hours (rated)'), 'lamp_hours_rated');
  assert.equal(slugKey('4K input'), 'f_4k_input');
  assert.equal(slugKey('  '), '');
  assert.equal(slugKey('Projectors and screens', 12), 'projectors_a');
});

test('catalog: category body for a new category and an edit', () => {
  const made = categoryBody({ label: 'Projectors', parent: 'video', tracking: '', tag_prefix: 'pj', fields: [
    { label: 'Lamp hours', type: 'int', unit: 'h' }, { label: '', type: 'text' }, { label: 'Mount', type: 'select', options: 'ceiling, floor ,  ' },
  ] });
  assert.deepEqual(made.body, { label: 'Projectors', tag_prefix: 'PJ', tracking: '', id: 'projectors', parent: 'video', fields: [
    { key: 'lamp_hours', label: 'Lamp hours', type: 'int', unit: 'h' }, { key: 'mount', label: 'Mount', type: 'select', options: ['ceiling', 'floor'] },
  ] });
  assert.match(categoryBody({ label: 'X1', tag_prefix: 'P' }).error, /2 to 4 letters/);
  assert.match(categoryBody({ label: 'Q', fields: [{ label: 'Mount', type: 'select', options: '' }] }).error, /choices/);
  assert.match(categoryBody({ label: 'Q', fields: [{ label: 'A b' }, { label: 'a-b' }] }).error, /Two fields/);
  assert.match(categoryBody({ label: '' }).error, /name/);
  const edit = categoryBody({ label: 'Projectors', tag_prefix: '', fields: [{ key: 'lamp_hours', label: 'Lamp life', type: 'int', retired: true }] }, { id: 'projectors' });
  assert.deepEqual(edit.body, { label: 'Projectors', tag_prefix: '', fields: [{ key: 'lamp_hours', label: 'Lamp life', type: 'int', retired: true }] });
});

test('catalog: model choices read "Manufacturer Model" and stay unique', () => {
  const out = modelChoices([{ id: 'b', manufacturer: 'Shure', model: 'SM58' }, { id: 'a', manufacturer: 'Shure', model: 'SM58' },
    { id: 'c', name: 'Projector' }, { id: 'd', manufacturer: 'Epson', model: 'EB-PU2010' }, null]);
  assert.deepEqual(out.map((c) => c.label), ['Epson EB-PU2010', 'Projector', 'Shure SM58 (a)', 'Shure SM58 (b)']);
});

test('picklistBody keeps stored ids, adds new values from labels and refuses removals', () => {
  const cur = { extensible: true, values: [{ id: 'budget', label: 'Budget' }, { id: 'grant', label: 'Grant' }] };
  const ok = picklistBody(cur, [{ id: 'budget', label: 'Operating budget' }, { id: 'grant', label: 'Grant', retired: true }, { id: '', label: 'Capital campaign' }, { id: '', label: '  ' }]);
  assert.deepEqual(ok.body.values, [{ id: 'budget', label: 'Operating budget' }, { id: 'grant', label: 'Grant', retired: true }, { id: 'capital_campaign', label: 'Capital campaign' }]);
  assert.match(picklistBody(cur, [{ id: 'budget', label: 'Budget' }]).error, /retire/);
  assert.match(picklistBody(cur, [{ id: 'budget', label: '' }, { id: 'grant', label: 'Grant' }]).error, /label/);
  assert.match(picklistBody(cur, [{ id: 'budget', label: 'B' }, { id: 'grant', label: 'G' }, { id: '', label: 'Budget' }]).error, /already/);
  assert.match(picklistBody(cur, [{ id: 'budget', label: 'B', retired: true }, { id: 'grant', label: 'G', retired: true }]).error, /at least one/);
  const fixed = { extensible: false, values: [{ id: 'new', label: 'New' }] };
  assert.match(picklistBody(fixed, [{ id: 'new', label: 'New' }, { id: '', label: 'Mint' }]).error, /fixed/);
  assert.equal(picklistBody({ extensible: true, values: [] }, [{ id: '', label: '1st class' }]).body.values[0].id, 'v_1st_class');
  assert.equal(PICKLIST_NAMES.length, 6);
});

test('settingsPatch sends only what changed and names the bad field', () => {
  const cur = { tags: { pad: 5, separator: '-', auto: true }, serialize_threshold: 250, currency: 'USD', checkout_days: 7, overdue_grace_days: 0 };
  const same = { pad: '5', separator: '-', auto: true, serialize_threshold: '250', currency: 'usd', checkout_days: '7', overdue_grace_days: '0' };
  assert.deepEqual(settingsPatch(cur, same), { patch: {} });
  assert.deepEqual(settingsPatch(cur, Object.assign({}, same, { pad: '6', auto: false, currency: 'cad', checkout_days: '14' })).patch,
    { tags: { pad: 6, auto: false }, currency: 'CAD', checkout_days: 14 });
  assert.equal(settingsPatch(cur, Object.assign({}, same, { pad: '9' })).field, 'pad');
  assert.equal(settingsPatch(cur, Object.assign({}, same, { currency: 'US' })).field, 'currency');
  assert.equal(settingsPatch(cur, Object.assign({}, same, { checkout_days: '0' })).field, 'checkout_days');
  assert.equal(settingsPatch(cur, Object.assign({}, same, { overdue_grace_days: '1.5' })).field, 'overdue_grace_days');
  assert.equal(settingsPatch(cur, Object.assign({}, same, { serialize_threshold: '-1' })).field, 'serialize_threshold');
  assert.equal(settingsPatch(cur, Object.assign({}, same, { separator: '/' })).field, 'separator');
  const withNt = Object.assign({}, cur, { notify: { hour: 7, borrower_reminders: false, damage_to: 'managers' } });
  const nt = Object.assign({}, same, { notify_hour: '7', borrower_reminders: false, damage_to: 'managers' });
  assert.deepEqual(settingsPatch(withNt, nt), { patch: {} });
  assert.deepEqual(settingsPatch(withNt, Object.assign({}, nt, { notify_hour: '6', borrower_reminders: true, damage_to: 'none' })).patch,
    { notify: { hour: 6, borrower_reminders: true, damage_to: 'none' } });
  assert.equal(settingsPatch(withNt, Object.assign({}, nt, { notify_hour: '24' })).field, 'notify_hour');
  assert.equal(settingsPatch(withNt, Object.assign({}, nt, { damage_to: 'all' })).field, 'damage_to');
});

test('tagPreview pads and joins like the server', () => {
  assert.equal(tagPreview({ pad: 5, separator: '-' }, 'AV', 42), 'AV-00042');
  assert.equal(tagPreview({ pad: 3, separator: '' }, 'LX', 7), 'LX007');
  assert.equal(tagPreview({}, 'IT'), 'IT-00001');
});

test('maintenance form body: new records, corrections and validation', () => {
  const form = { date: '2026-12-01', type: 'repair', description: ' Fan replaced ', performed_by: 'Bench', downtime_days: '3', cost: '42.50', vendor_id: '' };
  assert.deepEqual(maintenanceBody(form, null).body,
    { date: '2026-12-01', type: 'repair', description: 'Fan replaced', downtime_days: 3, cost: 42.5, performed_by: { text: 'Bench' } });
  assert.equal(maintenanceBody(Object.assign({}, form, { type: '' })).field, 'type');
  assert.equal(maintenanceBody(Object.assign({}, form, { description: ' ' })).field, 'description');
  assert.equal(maintenanceBody(Object.assign({}, form, { cost: '4,2' })).field, 'cost');
  assert.equal(maintenanceBody(Object.assign({}, form, { downtime_days: '1.5' })).field, 'downtime_days');
  assert.equal(maintenanceBody(Object.assign({}, form, { date: '12/01/2026' })).field, 'date');
  const prev = { id: 'mt-aaaaaaaa', date: '2026-12-01', type: 'repair', description: 'Fan replaced', downtime_days: 3, cost: 42.5, vendor: 'Bench Co',
    performed_by: { text: 'Bench' } };
  const same = Object.assign({}, form, { vendor: 'Bench Co' });
  assert.equal(maintenanceBody(same, prev).error, 'Nothing changed.');
  assert.deepEqual(maintenanceBody(Object.assign({}, same, { cost: '', performed_by: '' }), prev).body,
    { cost: null, performed_by: null, supersedes: 'mt-aaaaaaaa' });
  assert.deepEqual(maintenanceBody(Object.assign({}, same, { description: 'Fan and filter' }), prev).body,
    { description: 'Fan and filter', supersedes: 'mt-aaaaaaaa' });
});

test('maintenance summary and the Maintenance tab route', () => {
  assert.equal(maintenanceSummary({ count: 3, downtime_days: 13, cost: 140.5 }, 'USD'), '3 records \u00B7 13 days down \u00B7 $140.50');
  assert.equal(maintenanceSummary({ count: 1, downtime_days: 0 }, ''), '1 record');
  assert.equal(maintenanceSummary(null), '0 records');
  assert.ok(ASSET_TABS.some((t) => t.key === 'maintenance'));
  assert.equal(parseHash('#/assets/it-abcdefgh/maintenance').tab, 'maintenance');
  assert.equal(buildHash({ view: 'assets', id: 'it-abcdefgh', tab: 'maintenance' }), '#/assets/it-abcdefgh/maintenance');
});

test('kits: tabs, nav, actions and the blocked text', () => {
  assert.deepEqual(assetTabs({ is_kit: false }).map((t) => t.key), ['overview', 'maintenance', 'files', 'history']);
  assert.equal(assetTabs({ is_kit: true })[1].key, 'contents');
  assert.equal(parseHash('#/assets/it-0000abcd/contents').tab, 'contents');
  assert.ok(VIEWS.some((v) => v.key === 'kits'));
  const caps = ['circulate', 'edit'];
  const child = { id: 'a', lifecycle: 'in_use', assignment: { to: 'Sam', kit: 'k' }, kit_of: { id: 'k', out: true } };
  assert.equal(itemActions(child, caps).checkin, false);
  assert.equal(itemActions({ id: 'b', lifecycle: 'in_stock', kit_of: { id: 'k', out: true } }, caps).checkout, false);
  assert.equal(itemActions({ id: 'b', lifecycle: 'in_stock', kit_of: { id: 'k', out: false } }, caps).checkout, true);
  // Left behind when the kit went out: the child has its own assignment without `kit`.
  assert.equal(itemActions({ id: 'c', lifecycle: 'in_use', assignment: { to: 'Ann' }, kit_of: { id: 'k', out: true } }, caps).checkin, true);
  assert.deepEqual(quickActions(child, caps), ['damage']);
  assert.equal(kitBlockedText({ items: [{ id: 'x', asset_tag: 'AV-1', reason: 'In repair' }, { id: 'y', name: 'Mic', reason: 'checked out to Sam' }] }),
    'AV-1 (In repair), Mic (checked out to Sam)');
  assert.equal(kitBlockedText(null), '');
});

test('kits: the return checklist body and summary', () => {
  const rows = [{ id: 'a', back: true }, { id: 'b', back: false }, { id: 'c', back: true, damaged: true, note: ' cracked ' }];
  const stock = [{ item: 's1', label: 'XLR', expected: 4, returned: '3' }];
  assert.deepEqual(kitReturnBody(rows, stock, { mark: true, restock: 'loc-1' }).body, {
    missing: ['b'], mark_missing: true, damaged_items: [{ item: 'c', note: 'cracked' }], stock: [{ item: 's1', returned: 3 }], restock_location: 'loc-1',
  });
  assert.deepEqual(kitReturnBody(rows, stock, { mark: false }).body.mark_missing, false);
  assert.deepEqual(kitReturnBody([{ id: 'a', back: true }], [{ item: 's1', expected: 2, returned: '2' }], { restock: 'loc-1' }).body,
    { stock: [{ item: 's1', returned: 2 }] });
  assert.match(kitReturnBody([{ id: 'a', label: 'AV-1', back: true, damaged: true, note: '' }], []).error, /AV-1/);
  assert.match(kitReturnBody([], [{ item: 's1', label: 'XLR', expected: 2, returned: '' }]).error, /XLR/);
  assert.deepEqual(kitReturnBody([], []).body, {});
  assert.equal(kitReturnSummary(rows, stock), '2 of 3 back \u00B7 1 XLR short');
});

test('audits: routes, progress, the complete body and tiles', () => {
  assert.deepEqual([parseHash('#/audits/au-0000abcd').view, parseHash('#/audits/au-0000abcd').id], ['audits', 'au-0000abcd']);
  assert.equal(parseHash('#/audits/it-0000abcd').id, '');
  assert.equal(buildHash({ view: 'audits', id: 'au-0000abcd' }), '#/audits/au-0000abcd');
  assert.equal(auditProgress({ expected: 30, found: 12, out: 2, not_found: 16, unexpected: 3, unknown: 0 }),
    '12 of 30 found \u00B7 2 out \u00B7 16 not found \u00B7 3 unexpected');
  assert.equal(auditProgress(null), '0 of 0 found');
  const v = {
    audit: { location: 'sanctuary' },
    expected: [{ id: 'a', status: 'found' }, { id: 'b', status: 'not_found' }, { id: 'c', status: 'out' }],
    unexpected: [{ id: 'x', location: 'office' }, { id: 'y', location: 'sanctuary' }],
  };
  assert.deepEqual(auditCompleteBody(v, { move: true, missing: true }), { move: ['x'], mark_missing: ['b'] });
  assert.deepEqual(auditCompleteBody(v, {}), {});
  assert.ok(AUDIT_RESULTS.found && AUDIT_RESULTS.unexpected && AUDIT_RESULTS.unknown);
  const t = tilesOf({ counts: { not_audited: 4, eol_soon: 1 } });
  assert.equal(t.filter((x) => x.key === 'not_audited')[0].href, '#/assets?f.status=not_audited');
  assert.equal(t.filter((x) => x.key === 'eol_soon')[0].n, 1);
});

test('contracts: routes, tiles, list query and record kind', () => {
  assert.deepEqual(parseHash('#/contracts/ct-ab12cd34'), { view: 'contracts', id: 'ct-ab12cd34', tab: '', query: {} });
  assert.equal(parseHash('#/contracts/li-ab12cd34').id, 'li-ab12cd34');
  assert.equal(parseHash('#/contracts/xx-ab12cd34').id, '');
  assert.equal(buildHash({ view: 'contracts', id: 'li-ab12cd34' }), '#/contracts/li-ab12cd34');
  assert.equal(buildHash({ view: 'contracts', query: { kind: 'licenses', within: '30' } }), '#/contracts?kind=licenses&within=30');
  assert.equal(recordKind('li-ab12cd34'), 'licenses');
  assert.equal(recordKind('ct-ab12cd34'), 'contracts');
  assert.deepEqual(contractsQuery({ within: '60' }), { within: '60' });
  assert.deepEqual(contractsQuery({ within: 'expired' }), { expired: '1' });
  assert.deepEqual(contractsQuery({ within: 'archived' }), { archived: 'only' });
  assert.deepEqual(contractsQuery({ within: '45' }), {});
  assert.ok(CONTRACT_FILTERS.some((f) => f.value === '90'));
  const t = tilesOf({ counts: { contracts_expiring: 2, licenses_expiring: 1 } });
  assert.equal(t.filter((x) => x.key === 'contracts_expiring')[0].href, '#/contracts?within=90');
  assert.equal(t.filter((x) => x.key === 'licenses_expiring')[0].href, '#/contracts?kind=licenses&within=90');
});

test('contracts: form body validation and patches', () => {
  assert.equal(contractBody('contracts', { name: '', kind: 'support' }).field, 'name');
  assert.equal(contractBody('contracts', { name: 'A', kind: '' }).field, 'kind');
  assert.equal(contractBody('contracts', { name: 'A', kind: 'lease', end: '2026-02-30' }).field, 'end');
  assert.equal(contractBody('contracts', { name: 'A', kind: 'lease', start: '2026-05-01', end: '2026-04-01' }).field, 'end');
  assert.equal(contractBody('contracts', { name: 'A', kind: 'lease', cost: '-3' }).field, 'cost');
  assert.deepEqual(contractBody('contracts', { name: ' A ', kind: 'lease', cost: '12.5', end: '2027-01-31', provider_id: '', notes: '' }).body,
    { name: 'A', kind: 'lease', cost: 12.5, end: '2027-01-31' });
  assert.equal(contractBody('licenses', { name: 'OS', seats: '2.5' }).field, 'seats');
  assert.deepEqual(contractBody('licenses', { name: 'OS', seats: '10', key: 'K-1' }).body, { name: 'OS', seats: 10, key: 'K-1' });
  const cur = { name: 'OS', seats: 10, expires: '2027-01-01', key: 'K-1' };
  assert.deepEqual(contractBody('licenses', { name: 'OS', seats: '', expires: '2027-01-01', key: 'K-1', notes: '' }, cur).body, { seats: null });
  assert.equal(contractBody('contracts', { end: '2026-01-01' }, { name: 'A', kind: 'lease', start: '2026-06-01' }).field, 'end');
});

test('contracts: coverage rows', () => {
  const rows = coverageRows({ contracts: [{ id: 'ct-1', name: 'Care', kind: 'warranty', end: '2027-01-01', status: 'active' }],
    licenses: [{ id: 'li-1', name: 'OS', expires: '', status: 'open' }] });
  assert.deepEqual(rows.map((r) => [r.id, r.what, r.ends, r.status]), [['ct-1', 'Warranty', '2027-01-01', 'active'], ['li-1', 'Licence', '', 'open']]);
  assert.deepEqual(coverageRows(null), []);
  assert.equal(eventLine({ action: 'updated', key_changed: true }).detail, 'licence key changed');
});

test('racks: the fit rule matches the shared fixture', () => {
  const fx = JSON.parse(readFileSync(new URL('../fixtures/inventory_rack_contract.json', import.meta.url), 'utf8'));
  fx.cases.forEach((c) => {
    const r = rackFit(c.units, c.placed, c.cand);
    assert.deepEqual([r.ok, r.reason, r.conflicts], [c.ok, c.reason, c.conflicts], c.name);
  });
});

test('locations: tree, ids, edits and routes', () => {
  const locs = [{ id: 'b', name: 'Booth', parent: 'church' }, { id: 'church', name: 'Church' }, { id: 'a', name: 'Annex' },
    { id: 'orphan', name: 'Orphan', parent: 'gone' }];
  assert.deepEqual(locationTree(locs).map((r) => [r.loc.id, r.depth, r.path]),
    [['a', 0, 'Annex'], ['church', 0, 'Church'], ['b', 1, 'Church \u203A Booth'], ['orphan', 0, 'Orphan']]);
  assert.equal(locationId('Rack A', ['rack-a']), 'rack-a-2');
  assert.equal(locationId('!!!', []), 'location');
  const add = locationEdit(locs, { name: 'Rack A', kind: 'rack', parent: 'b', u_height: '24', numbering: 'top' }, null);
  assert.deepEqual(add.locations[4], { id: 'rack-a', name: 'Rack A', kind: 'rack', parent: 'b', u_height: 24, numbering: 'top' });
  assert.equal(add.id, 'rack-a');
  assert.equal(locationEdit(locs, { name: 'X', kind: 'rack', u_height: '61' }, null).field, 'u_height');
  assert.equal(locationEdit(locs, { name: '' }, null).field, 'name');
  assert.equal(locationEdit(locs, { name: 'Church', parent: 'b' }, locs[1]).field, 'parent', 'not inside its own child');
  const edit = locationEdit(add.locations, { name: 'Rack A', kind: 'storage', parent: 'b', u_height: '24' }, add.locations[4]);
  assert.equal(edit.locations[4].u_height, undefined, 'rack fields go with the kind');
  assert.deepEqual(parseHash('#/locations/rack-a'), { view: 'locations', id: 'rack-a', tab: '', query: {} });
  assert.equal(buildHash({ view: 'locations', id: 'rack-a' }), '#/locations/rack-a');
});

test('racks: labels and elevation rows', () => {
  assert.equal(rackLabel(42, 'bottom', 1), 1);
  assert.equal(rackLabel(42, 'top', 1), 42);
  const v = { u_height: 6, units: [{ id: 'a', u: 4, height: 2, face: 'front' }, { id: 'b', u: 1, height: 1, face: 'rear' }] };
  assert.deepEqual(elevationRows(v, 'front').map((r) => [r.u, r.span, r.free]), [[6, 1, true], [5, 2, false], [3, 1, true], [2, 1, true], [1, 1, true]]);
  assert.deepEqual(elevationRows(v, 'rear').map((r) => r.free), [true, true, true, true, true, false]);
  assert.equal(elevationRows(Object.assign({ numbering: 'top' }, v), 'front')[0].label, 1);
});
