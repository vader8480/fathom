// Equipment shelf as an asset source of truth (SPEC §6.17, FR-SHELF-09..13): identifiers, lifecycle,
// check-out status, spec payloads and history lines in shelf-core.js.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as core from '../../fathom/static/js/shelf-core.js';

const base = (extra, alloc) => Object.assign({ id: 'it-cccccccc', name: 'Laptop', quantity: 1,
  allocation: Object.assign({ quantity: 1, allocated: 0, available: 1, checked_out: 0, draft: 0, hidden: 0, conflict: '', deployments: [] }, alloc || {}) }, extra || {});
const META = { categories: [{ id: 'computer', label: 'Computer', fields: [] }], lifecycles: core.LIFECYCLES };

test('hostname or MAC makes one unit', () => {
  assert.equal(core.isSerialized({ hostname: 'mbp-ada' }), true);
  assert.equal(core.isSerialized({ macs: ['aa:bb:cc:dd:ee:ff'] }), true);
  assert.equal(core.isSerialized({ macs: [] }), false);
  assert.equal(core.itemPayload({ name: 'x', hostname: 'h', quantity: 4 }).quantity, 1);
});

test('checked-out status, availability and placement checks', () => {
  const out = base({ asset_tag: 'L-1', assignment: { to: 'Ada', due: '2026-01-01' } }, { checked_out: 1, available: 0 });
  assert.equal(core.shelfStatus(out), 'out');
  assert.equal(core.STATUS_LABELS.out, 'Checked out');
  assert.equal(core.availabilityText(out), 'Checked out to Ada');
  assert.equal(core.isOverdue(out, '2026-02-01'), true);
  assert.equal(core.isOverdue(out, '2025-12-01'), false);
  const chk = core.placeCheck(out, 1, 'live');
  assert.equal(chk.level, 'warn');
  assert.match(chk.text, /checked out to Ada/);
  const both = base({ asset_tag: 'L-1', assignment: { to: 'Ada' } }, { allocated: 1, checked_out: 1, available: -1, conflict: 'double_booked' });
  assert.equal(core.shelfStatus(both), 'double');
  assert.match(core.availabilityText(both), /checked out to Ada and placed/);
  assert.equal(core.placeCheck(base({ lifecycle: 'lost' }), 1, 'live').level, 'error');
  assert.equal(core.placeCheck(base({ lifecycle: 'disposed' }), 1, 'draft').level, 'error', 'a disposed unit cannot be placed even in a draft');
  const rep = core.placeCheck(base({ lifecycle: 'in_repair' }), 1, 'live');
  assert.deepEqual([rep.level, rep.force], ['warn', true]);
});

test('rows carry category, lifecycle, assignee and identifiers', () => {
  const it = base({ category: 'computer', lifecycle: 'in_use', hostname: 'mbp-ada', macs: ['aa:bb:cc:dd:ee:01', 'aa:bb:cc:dd:ee:02'], ip: '10.0.0.5',
    owner: 'IT', warranty_until: '2028-01-31', assignment: { to: 'Ada', due: '2026-01-01' } });
  const r = core.shelfRows([it], META, '2026-06-01')[0];
  assert.equal(r.category, 'Computer');
  assert.equal(r.lifecycle, 'In use');
  assert.equal(r.assigned_to, 'Ada (due 2026-01-01)');
  assert.equal(r.overdue, true);
  assert.equal(r.macs, 'aa:bb:cc:dd:ee:01, aa:bb:cc:dd:ee:02');
  assert.deepEqual([r.hostname, r.ip, r.owner, r.warranty], ['mbp-ada', '10.0.0.5', 'IT', '2028-01-31']);
  assert.equal(core.shelfRows([base()], META)[0].lifecycle, 'In stock', 'absent lifecycle is in stock');
  assert.equal(core.filterShelf([it], 'ee:02').length, 1, 'the picker finds a MAC');
  assert.equal(core.filterShelf([it], 'ada').length, 1, 'and the assignee');
});

test('payloads: MACs, specs and the default lifecycle', () => {
  assert.deepEqual(core.macsFromText('AA-BB-CC-DD-EE-FF, aabb.ccdd.eeff\naabb.ccdd.eeff'), ['AA-BB-CC-DD-EE-FF', 'aabb.ccdd.eeff']);
  const p = core.itemPayload({ name: 'x', macs: 'a b', lifecycle: 'in_stock', specs: { ram_gb: 16 } });
  assert.deepEqual([p.macs, p.lifecycle, p.specs], [['a', 'b'], '', { ram_gb: 16 }]);
  const fields = [{ key: 'ram_gb', type: 'number' }, { key: 'encrypted', type: 'bool' }, { key: 'os', type: 'text' }, { key: 'ports', type: 'int' }];
  assert.deepEqual(core.specPayload(fields, { ram_gb: '16', encrypted: true, os: ' ', ports: '' }), { ram_gb: 16, encrypted: true, os: null, ports: null });
  const lines = core.specLines([{ key: 'form_factor', label: 'Form factor', type: 'select' }, { key: 'ram_gb', label: 'Memory', type: 'number', unit: 'GB' },
    { key: 'encrypted', label: 'Disk encrypted', type: 'bool' }], { form_factor: 'all_in_one', ram_gb: 32, encrypted: false });
  assert.deepEqual(lines.map((l) => l.text), ['all in one', '32 GB', 'No']);
  const multi = core.specLines([{ key: 'io_types', label: 'I/O', type: 'multi_select' }], { io_types: ['SDI', 'NDI'] });
  assert.equal(multi[0].text, 'SDI, NDI', 'multi-select values are listed');
});

test('history lines redact hidden projects and show diffs', () => {
  const lines = core.historyLines([
    { at: '2026-12-16T10:00:00Z', by: 'eve', action: 'checked_in', to: 'Ada', changes: { location: ['office', 'store'] }, note: 'ok' },
    { at: '2026-12-15T10:00:00Z', action: 'placed', hidden: true, count: 2 },
    { at: '2026-12-14T10:00:00Z', action: 'placed', project: 'sunday', device: 'mic-1', count: 1 },
    { at: '2026-12-13T10:00:00Z', action: 'checked_out', to: 'Ada', due: '2027-01-01' },
    { at: '2026-12-12T10:00:00Z', action: 'updated', changes: { 'specs.ram_gb': [null, 16] } },
  ]);
  assert.equal(lines[0].text, 'Checked in from Ada');
  assert.equal(lines[0].detail, 'location: office \u2192 store; Note: ok');
  assert.equal(lines[1].text, 'Placed 2 units in a project you can\u2019t see');
  assert.equal(lines[2].text, 'Placed in sunday \u00b7 mic-1');
  assert.equal(lines[3].text, 'Checked out to Ada, due 2027-01-01');
  assert.equal(lines[4].detail, 'ram_gb: \u2014 \u2192 16');
});
