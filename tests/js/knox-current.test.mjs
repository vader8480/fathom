// Knox parity, second pass: right-angle wires, patch-table sort / stats / custom columns /
// cable type, and the inventory quantity, summary and cross-project flags.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadFixtureDoc, loadVocab, clone } from './fixtures/helpers.mjs';
import { wirePath, wireCorners, wireDistance } from '../../fathom/static/js/patchview-core.js';
import {
  buildPatchTable, customColumns, addColumnOps, renameColumnOps, removeColumnOps, portFieldOps, cableMediumOps,
  sortBlocks, blockStats, patchTableCsv, sidesForDir,
} from '../../fathom/static/js/patchtable-core.js';
import { applyOps } from '../../fathom/static/js/model-core.js';
import { qtyOf, inventoryRows, inventorySummary, elsewhereMap, formatMoney } from '../../fathom/static/js/inventory.js';

const vocab = loadVocab();
const fx = () => clone(loadFixtureDoc());

function apply(doc, ops) { return applyOps(doc, ops).doc; }

test('right-angle wires are orthogonal polylines', () => {
  const a = { x: 0, y: 0, side: 'right' };
  const b = { x: 100, y: 60, side: 'left' };
  const p = wirePath(a, b, 'angles');
  assert.ok(!/C/.test(p), p);
  assert.match(p, /^M/);
  const pts = wireCorners(a, b);
  for (let i = 1; i < pts.length; i++) {
    assert.ok(pts[i].x === pts[i - 1].x || pts[i].y === pts[i - 1].y, 'each leg is horizontal or vertical: ' + JSON.stringify(pts));
  }
  assert.deepEqual([pts[0].x, pts[0].y], [0, 0]);
  assert.deepEqual([pts[pts.length - 1].x, pts[pts.length - 1].y], [100, 60]);
  assert.match(wirePath(a, b), /C/, 'curves stay the default');
  assert.ok(wireDistance({ a: a, b: b }, { x: 50, y: 30 }, 'angles') >= 0);
});

test('sortBlocks: map order, name, category, most patched (stable)', () => {
  const doc = fx();
  const blocks = buildPatchTable(doc, null, vocab, { room: '*' });
  assert.deepEqual(sortBlocks(blocks, 'map', vocab).map((b) => b.device), blocks.map((b) => b.device));
  const names = sortBlocks(blocks, 'name', vocab).map((b) => String(b.name).toLowerCase());
  assert.deepEqual(names, names.slice().sort((x, y) => x.localeCompare(y, undefined, { numeric: true })));
  const patched = sortBlocks(blocks, 'patched', vocab).map((b) => blockStats(b).patched);
  assert.deepEqual(patched, patched.slice().sort((x, y) => y - x));
  assert.equal(sortBlocks(blocks, 'category', vocab).length, blocks.length);
  assert.equal(blocks.length, buildPatchTable(doc, null, vocab, { room: '*' }).length, 'input untouched');
  const st = blockStats(blocks[0]);
  assert.ok(st.ports >= st.patched);
});

test('custom columns: add, fill, CSV, rename, remove', () => {
  let doc = fx();
  const r = addColumnOps(doc, 'in', 'Mic');
  assert.equal(r.id, 'mic');
  doc = apply(doc, r.ops);
  assert.deepEqual(customColumns(doc), { in: [{ id: 'mic', label: 'Mic' }], out: [] });
  const again = addColumnOps(doc, 'out', 'Mic');
  assert.notEqual(again.id, 'mic', 'ids stay unique across sides');
  assert.deepEqual(addColumnOps(doc, 'in', '  ').ops, []);
  const dev = doc.devices.find((d) => (d.ports || []).some((p) => p.dir === 'in'));
  const port = dev.ports.find((p) => p.dir === 'in');
  doc = apply(doc, portFieldOps(doc, dev.id, port.id, 'mic', 'SM58'));
  assert.equal(doc.devices.find((d) => d.id === dev.id).ports.find((p) => p.id === port.id).fields.mic, 'SM58');
  assert.deepEqual(portFieldOps(doc, dev.id, port.id, 'mic', 'SM58'), [], 'no-op when unchanged');
  const blocks = buildPatchTable(doc, null, vocab, { room: '*' });
  const csv = patchTableCsv(blocks, customColumns(doc));
  assert.ok(csv.split('\r\n')[0].endsWith(',Mic (in)'), csv.split('\r\n')[0]);
  assert.equal(csv.split('\r\n').filter((l) => l.endsWith(',SM58')).length, 1);
  assert.equal(patchTableCsv(blocks).split('\r\n')[0].indexOf('Mic'), -1, 'no columns argument, no extra columns');
  doc = apply(doc, renameColumnOps(doc, 'in', 'mic', 'Microphone'));
  assert.equal(customColumns(doc).in[0].label, 'Microphone');
  doc = apply(doc, removeColumnOps(doc, 'in', 'mic'));
  assert.deepEqual(customColumns(doc).in, []);
  assert.ok(!doc.devices.find((d) => d.id === dev.id).ports.find((p) => p.id === port.id).fields, 'values cleared with the column');
  assert.deepEqual(sidesForDir('in'), ['in']);
  assert.deepEqual(sidesForDir('io'), ['in', 'out']);
});

test('cableMediumOps changes one cable', () => {
  const doc = fx();
  const c = doc.cables[0];
  const ops = cableMediumOps(doc, c.id, 'optocore');
  const next = apply(doc, ops);
  assert.equal(next.cables.find((x) => x.id === c.id).medium, 'optocore');
  assert.deepEqual(cableMediumOps(next, c.id, 'optocore'), []);
  assert.deepEqual(cableMediumOps(doc, 'nope', 'analog'), []);
});

test('inventory: device.count is the quantity in rows and the summary', () => {
  const doc = fx();
  const d = doc.devices.find((x) => !x.auto && x.room && !x.count && (x.status || 'installed') === 'installed');
  assert.equal(qtyOf(d), 1);
  const before = inventorySummary(doc, '*');
  d.count = 3;
  d.inventory = Object.assign({}, d.inventory, { cost: 10 });
  assert.equal(qtyOf(d), 3);
  assert.equal(qtyOf({ count: 2.5 }), 1);
  assert.equal(inventoryRows(doc, vocab).find((r) => r.id === d.id).qty, 3);
  const after = inventorySummary(doc, '*');
  assert.equal(after.units, before.units + 2);
  assert.equal(after.in_use, before.in_use + 2);
  const cur = (doc.settings && doc.settings.currency) || 'USD';
  assert.ok(after.value[cur] >= 30, JSON.stringify(after.value));
  assert.equal(formatMoney({ USD: 120402 }), '$120,402');
  assert.equal(formatMoney({}), '\u2014');
});

test('elsewhereMap flags this project\'s units listed in other projects', () => {
  const cross = { conflicts: [
    { match: 'asset', value: 'AV-1', kind: 'double_booked', entries: [
      { project: 'a', device: 'd1', name: 'Amp', room: 'main', deployed: true },
      { project: 'b', device: 'x9', name: 'Amp (loan)', room: 'hall', deployed: true }] },
    { match: 'serial', value: 'S', kind: 'listed_twice', entries: [
      { project: 'b', device: 'y', name: 'Mic', deployed: false },
      { project: 'c', device: 'z', name: 'Mic', deployed: false }] },
  ] };
  const m = elsewhereMap(cross, 'a');
  assert.deepEqual(Object.keys(m), ['d1']);
  assert.equal(m.d1[0].project, 'b');
  assert.equal(m.d1[0].kind, 'double_booked');
  assert.deepEqual(elsewhereMap(null, 'a'), {});
});
