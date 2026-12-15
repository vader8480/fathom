// Equipment shelf pure helpers (SPEC §6.17, FR-SHELF): status, availability text, redacted
// placement lines, placement checks (live vs draft), location trees, form payloads.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as core from '../../fathom/static/js/shelf-core.js';

const pool = (alloc) => ({ id: 'it-aaaaaaaa', name: 'SM58', quantity: 10, allocation: Object.assign({ quantity: 10, allocated: 0, available: 10, draft: 0, hidden: 0, conflict: '', deployments: [] }, alloc || {}) });
const unit = (alloc) => ({ id: 'it-bbbbbbbb', name: 'CL5', serial: 'CL-1', quantity: 1, allocation: Object.assign({ quantity: 1, allocated: 0, available: 1, draft: 0, hidden: 0, conflict: '', deployments: [] }, alloc || {}) });

test('status and availability text', () => {
  assert.equal(core.shelfStatus(pool()), 'free');
  assert.equal(core.shelfStatus(pool({ allocated: 4, available: 6 })), 'in-use');
  assert.equal(core.shelfStatus(pool({ allocated: 12, available: -2, conflict: 'over_allocated' })), 'over');
  assert.equal(core.shelfStatus(unit({ allocated: 2, available: -1, conflict: 'double_booked' })), 'double');
  assert.equal(core.shelfStatus(Object.assign(pool(), { archived: true })), 'archived');
  assert.equal(core.availabilityText(pool({ allocated: 7, available: 3 })), '3 of 10 free');
  assert.equal(core.availabilityText(pool({ allocated: 10, available: 0 })), 'None free');
  assert.equal(core.availabilityText(pool({ allocated: 12, available: -2 })), 'None free (2 over)');
  assert.equal(core.availabilityText(unit()), 'Free');
  assert.equal(core.availabilityText(unit({ allocated: 1, available: 0 })), 'Reserved', 'a planned or spare placement reserves the unit');
  assert.equal(core.availabilityText(unit({ allocated: 1, installed: 1, available: 0 })), 'Installed');
  assert.equal(core.STATUS_LABELS['in-use'], 'Assigned');
  assert.equal(core.placementState('installed'), 'installed');
  assert.equal(core.placementState(''), 'installed', 'absent status is installed');
  assert.equal(core.placementState('spare'), 'reserved');
  assert.equal(core.placementState('planned'), 'reserved');
  assert.equal(core.availabilityText(unit({ allocated: 2, available: -1, conflict: 'double_booked' })), 'Double-booked on 2 placements');
});

test('deployment lines never name hidden projects', () => {
  const it = pool({
    allocated: 7, available: 3, hidden: 3, draft: 2,
    deployments: [
      { project: 'campus', title: 'Campus', device: 'mics', name: 'Mics', room: 'main', count: 4, mode: 'live', status: 'installed' },
      { project: 'rehearsal', title: '', device: 'm', name: 'M', room: '', count: 2, mode: 'draft', status: 'planned' },
    ],
  });
  const lines = core.deploymentLines(it);
  assert.deepEqual(lines.map((l) => l.text), ['4 \u00d7 Mics \u2014 Campus \u00b7 main \u00b7 installed', '2 \u00d7 M \u2014 rehearsal (draft, not counted)', '3 units in projects you can\u2019t see']);
  assert.deepEqual(lines.map((l) => l.state), ['installed', 'draft', undefined]);
  const spare = core.deploymentLines(pool({ deployments: [{ project: 'p', title: 'P', device: 'd', name: 'D', room: '', count: 1, mode: 'live', status: 'spare' }] }));
  assert.equal(spare[0].text, 'D \u2014 P \u00b7 reserved (spare)');
  assert.equal(spare[0].state, 'reserved');
  assert.equal(lines[2].project, '');
  assert.deepEqual(core.placedIn(it), ['Campus', '3 elsewhere'], 'drafts are not "placed in" for availability');
  const rows = core.shelfRows([it]);
  assert.equal(rows[0].placed, 'Campus, 3 elsewhere');
  assert.equal(rows[0].status_text, 'Assigned');
});

test('placement checks', () => {
  assert.equal(core.placeCheck(pool({ allocated: 7, available: 3 }), 3, 'live').level, 'ok');
  const over = core.placeCheck(pool({ allocated: 7, available: 3 }), 4, 'live');
  assert.equal(over.level, 'warn');
  assert.equal(over.force, true);
  assert.match(over.text, /Only 3 of 10 free/);
  assert.equal(core.placeCheck(pool({ allocated: 10, available: 0 }), 4, 'draft').level, 'ok', 'drafts never count');
  assert.equal(core.placeCheck(unit({ allocated: 1, available: 0 }), 1, 'live').level, 'warn');
  assert.match(core.placeCheck(unit({ allocated: 1, available: 0 }), 1, 'live').text, /double-books/);
  assert.equal(core.placeCheck(unit(), 2, 'live').level, 'error');
  assert.equal(core.placeCheck(pool(), 0, 'live').level, 'error');
  assert.equal(core.placeCheck(Object.assign(pool(), { archived: true }), 1, 'live').level, 'error');
});

test('totals skip archived items', () => {
  const t = core.shelfTotals([pool({ allocated: 4, available: 6 }), unit({ allocated: 2, available: -1, conflict: 'double_booked' }), Object.assign(pool(), { archived: true })]);
  assert.deepEqual(t, { items: 2, units: 11, allocated: 6, installed: 0, reserved: 6, available: 6, conflicts: 1 });
  const t2 = core.shelfTotals([pool({ allocated: 4, installed: 3, reserved: 1, available: 6 })]);
  assert.deepEqual([t2.installed, t2.reserved], [3, 1]);
});

test('search for the Add gear picker', () => {
  const items = [Object.assign(pool(), { manufacturer: 'Shure', location_path: 'Shop \u203a Bin 3' }), unit(), Object.assign(unit(), { id: 'it-cccccccc', archived: true })];
  assert.deepEqual(core.filterShelf(items, '').map((i) => i.id), ['it-aaaaaaaa', 'it-bbbbbbbb']);
  assert.deepEqual(core.filterShelf(items, 'shure bin').map((i) => i.id), ['it-aaaaaaaa']);
  assert.deepEqual(core.filterShelf(items, 'cl-1').map((i) => i.id), ['it-bbbbbbbb']);
});

test('location tree options and ids', () => {
  const opts = core.locationOptions([
    { id: 'booth', name: 'Booth', parent: 'aud' }, { id: 'aud', name: 'Auditorium' }, { id: 'rent', name: 'Rental', temporary: true, due: '2026-12-04' },
    { id: 'orphan', name: 'Orphan', parent: 'gone' },
  ]);
  assert.deepEqual(opts.map((o) => [o.id, o.path, o.depth]), [['aud', 'Auditorium', 0], ['booth', 'Auditorium \u203a Booth', 1], ['orphan', 'Orphan', 0], ['rent', 'Rental', 0]]);
  assert.equal(opts[3].temporary, true);
  assert.equal(core.slugId('Main Shop', ['main-shop']), 'main-shop-2');
  assert.equal(core.slugId('!!', []), 'location');
});

test('custom field rows', () => {
  assert.deepEqual(core.rowsFromFields({ po: 'PO-7', bin: 'B3' }), [['bin', 'B3'], ['po', 'PO-7']]);
  assert.deepEqual(core.fieldsFromRows([[' bin ', 'B4'], ['', 'lost'], ['po', 'PO-7'], ['bin', 'B5']]), { bin: 'B5', po: 'PO-7' });
  assert.deepEqual(core.fieldsFromRows([]), {}, 'an empty editor clears the fields');
  const many = [];
  for (let i = 0; i < 40; i++) many.push(['k' + i, 'v']);
  assert.equal(Object.keys(core.fieldsFromRows(many)).length, 32);
  assert.equal(Object.keys(core.fieldsFromRows([['x'.repeat(60), 'y'.repeat(600)]]))[0].length, 40);
  assert.equal(core.itemPayload({ name: 'x', fields: { po: '1' } }).fields.po, '1');
});

test('item payloads', () => {
  assert.deepEqual(core.itemPayload({ name: ' SM58 ', quantity: '12', cost: '', serial: '' }), { name: 'SM58', serial: '', quantity: 12, cost: null });
  assert.equal(core.itemPayload({ name: 'CL5', quantity: '4', serial: 'X' }).quantity, 1, 'serialized units are one unit');
  assert.equal(core.itemPayload({ name: 'x', cost: '99.5' }).cost, 99.5);
  assert.equal(core.shelfHash('my show', 'it-aaaaaaaa'), '#/my%20show/*/shelf/it-aaaaaaaa');
  assert.equal(core.deviceHash('p', 'd 1'), '#/p//devices/d%201');
  assert.equal(core.roleAtLeast('editor', 'editor'), true);
  assert.equal(core.roleAtLeast('viewer', 'editor'), false);
  assert.equal(core.roleAtLeast('', 'viewer'), false);
  assert.equal(core.roleAtLeast('none', 'viewer'), false, 'members-only non-members');
});
