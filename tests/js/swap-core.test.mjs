// Device swap dialog helpers (js/swap-core.js, FR-LIB-09): select options, summary chips,
// row order and the reason the Swap button is disabled, on a plan shaped like fathom/swap.py's.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadModule } from './fixtures/helpers.mjs';

const loaded = await loadModule('js/swap-core.js', 'FR-LIB-09');
if (loaded.error) throw loaded.error;
const S = loaded.mod;

function plan() {
  return {
    applicable: false,
    counts: { mapped: 2, cables: 3, cables_removed: 0, unresolved: 1, errors: 0, warnings: 1, kept: 0, dropped: 1, new_unused: 4 },
    new_ports: [
      { id: 'mic-in-1', name: 'Mic In 1', group: 'Mic In', medium: 'analog', dir: 'in' },
      { id: 'main-out-l', name: 'Main Out L', group: 'Main Out', medium: 'analog', dir: 'out' },
    ],
    rows: [
      { port: 'spare', name: 'Spare', status: 'dropped', action: 'drop', choice: 'auto', cables: [], scene_cables: [], refs: [] },
      { port: 'line-out-1', name: 'Line Out 1', status: 'warn', action: 'map', to: 'main-out-l', to_name: 'Main Out L', match: 'type', choice: 'auto',
        cables: [{ id: 'c2', tag: 'A-002', end: 'from', other: { device_name: 'Speaker', port_name: 'In' } }], scene_cables: [], refs: [] },
      { port: 'mic-in-1', name: 'Mic In 1', label: 'Kick', status: 'ok', action: 'map', to: 'mic-in-1', to_name: 'Mic In 1', match: 'id', choice: 'auto',
        cables: [{ id: 'c1', end: 'to', other: { device_name: 'Mic', port_name: 'Out' } }], scene_cables: [], refs: [] },
      { port: 'dante', name: 'Dante', status: 'unresolved', action: null, to: null, match: 'none', choice: 'auto',
        cables: [{ id: 'c3', end: 'from', other: { device_name: 'Switch' } }], scene_cables: [{ cable: 'c9', scene_name: 'Youth' }], refs: [] },
    ],
  };
}

test('optionsFor: automatic names its pick, new ports are grouped, taken ports are marked, drop counts cables', () => {
  const p = plan();
  const opts = S.optionsFor(p, p.rows[3]);
  assert.equal(opts[0].value, S.AUTO);
  assert.equal(opts[0].label, 'Automatic: no match');
  const mic = opts.find((o) => o.value === 'mic-in-1');
  assert.equal(mic.group, 'Mic In');
  assert.ok(mic.taken);
  assert.match(mic.label, /from Mic In 1/);
  assert.equal(opts.at(-2).value, S.KEEP);
  assert.equal(opts.at(-1).value, S.DROP);
  assert.equal(opts.at(-1).label, 'Drop the port and delete 2 cables');
  const own = S.optionsFor(p, p.rows[2]);
  assert.equal(own[0].label, 'Automatic: Mic In 1');
  assert.ok(!own.find((o) => o.value === 'mic-in-1').taken, 'a row does not block its own target');
});

test('needsAttention and orderedRows: decisions first, spare uncabled ports hidden', () => {
  const p = plan();
  assert.deepEqual(S.orderedRows(p, true).map((r) => r.port), ['dante', 'line-out-1', 'mic-in-1']);
  assert.deepEqual(S.orderedRows(p, false).map((r) => r.port), ['dante', 'line-out-1', 'spare', 'mic-in-1']);
  assert.equal(S.needsAttention(Object.assign({}, p.rows[0], { choice: 'keep' })), true, 'a port the user decided stays visible');
});

test('summaryChips and blocker', () => {
  const p = plan();
  const chips = S.summaryChips(p);
  assert.deepEqual(chips.map((c) => c.key), ['mapped', 'cables', 'unresolved', 'warnings', 'dropped', 'new']);
  assert.equal(chips.find((c) => c.key === 'unresolved').text, '1 needs a decision');
  assert.equal(chips.find((c) => c.key === 'unresolved').tone, 'err');
  assert.match(S.blocker(p), /^Decide 1 connected port without a match/);
  assert.equal(S.blocker(Object.assign(p, { applicable: true })), '');
  assert.match(S.blocker(null), /Preparing/);
});

test('rowChoice, endpointText, formatValue', () => {
  assert.equal(S.rowChoice({ choice: 'auto' }), '');
  assert.equal(S.rowChoice({ choice: 'keep' }), 'keep');
  assert.equal(S.endpointText({ end: 'from', tag: 'A-1', other: { device_name: 'Spk', port_name: 'In' } }), '\u2192 Spk \u00b7 In (A-1)');
  assert.equal(S.endpointText({ end: 'to', other: { device: 'mic' } }), '\u2190 mic');
  assert.equal(S.formatValue(null), '\u2014');
  assert.equal(S.formatValue({ mode: 'indexed' }), 'mode indexed');
  assert.equal(S.formatValue(true), 'yes');
  assert.equal(S.MATCH_LABELS.group, 'same group');
});
