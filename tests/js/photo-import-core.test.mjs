// Inventory photo import, pure helpers (docs/SPEC.md §6.7.4) against js/photo-import-core.js.
// planUnits is data-driven from tests/fixtures/photo_import_contract.json, shared with tests/test_photo_import.py.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  planUnits, planText, planTotals, parseIds, quantityOf, destinationText, consentLabel, consentFor, itemErrors, cleanItems,
  fitSize, showEntry, unavailableText,
} from '../../fathom/static/js/photo-import-core.js';

const CONTRACT = JSON.parse(readFileSync(fileURLToPath(new URL('../fixtures/photo_import_contract.json', import.meta.url)), 'utf8'));

for (const c of CONTRACT.plan_units) {
  test('planUnits: ' + c.name, () => {
    assert.deepEqual(planUnits(c.item), c.units);
  });
}

test('planText says what Apply creates', () => {
  assert.equal(planText({ quantity: 1 }), '1 device');
  assert.equal(planText({ quantity: 4 }), '1 device \u00d74');
  assert.equal(planText({ quantity: 6, serials: 'A\nB' }), '2 devices with their own serials or tags + 1 device \u00d74');
  assert.equal(planText({ quantity: 1, asset_tags: ['T1'] }), '1 device with its own serial or tag');
});

test('planTotals counts devices and units', () => {
  assert.deepEqual(planTotals([{ quantity: 6, serials: ['A', 'B'] }, { quantity: 2 }, { quantity: 1 }]), { devices: 5, units: 9 });
});

test('parseIds and quantityOf mirror the server', () => {
  assert.deepEqual(parseIds('A, B;\nA\n\n C '), ['A', 'B', 'C']);
  assert.deepEqual(parseIds(null), []);
  assert.equal(quantityOf('3'), 3);
  assert.equal(quantityOf(''), 1);
  assert.equal(quantityOf(2.9), 2);
  assert.equal(quantityOf(1e9), 500);
});

test('destination text names provider, host and model, and says local vs internet', () => {
  const cloud = { provider: 'openai', label: 'OpenAI', model: 'gpt-4o', host: 'api.openai.com', local: false };
  const local = { provider: 'openai_compat', label: 'Local server', model: 'llava', host: 'localhost:11434', local: true };
  assert.match(destinationText(cloud), /over the internet to OpenAI \(api\.openai\.com\), model gpt-4o/);
  assert.match(destinationText(local), /Local server \(localhost:11434\), model llava on your own network/);
  assert.equal(destinationText(null), 'No language model is set up.');
  assert.equal(consentLabel(cloud, 2), 'Send 2 photos to OpenAI (api.openai.com) in one request');
  assert.equal(consentLabel(cloud, 1), 'Send this photo to OpenAI (api.openai.com) in one request');
  assert.deepEqual(consentFor(cloud), { accepted: true, provider: 'openai', model: 'gpt-4o', host: 'api.openai.com' });
  assert.equal(consentFor(cloud, true).plain_text, true, 'a plain-text re-send says so in its consent');
  assert.equal('plain_text' in consentFor(cloud), false);
});

test('entry visibility and disabled text', () => {
  assert.equal(showEntry(null), false);
  assert.equal(showEntry({ reason: 'not_configured' }), false);
  assert.equal(showEntry({ reason: 'disabled' }), false);
  assert.equal(showEntry({ reason: 'role', message: 'Only admins can import from photos on this server.' }), true);
  assert.equal(showEntry({ available: true, reason: null }), true);
  assert.equal(unavailableText({ available: false, message: 'Only admins can import from photos on this server.' }), 'Only admins can import from photos on this server.');
  assert.equal(unavailableText({ available: true }), '');
});

test('itemErrors', () => {
  assert.deepEqual(itemErrors({ name: 'SM58', quantity: '2' }), {});
  const e = itemErrors({ name: ' ', quantity: '0', unit_cost: '-1', purchase_date: '30/11/2026', currency: 'dollars' });
  assert.deepEqual(Object.keys(e).sort(), ['currency', 'name', 'purchase_date', 'quantity', 'unit_cost']);
  assert.ok(itemErrors({ name: 'x', quantity: '1.5' }).quantity);
  assert.ok(itemErrors({ name: 'x', quantity: '501' }).quantity);
});

test('cleanItems keeps checked rows in the apply shape', () => {
  const out = cleanItems([
    { keep: true, name: ' Shure  SM58 ', quantity: '6', serials: 'A\nB', asset_tags: '', unit_cost: '99', currency: 'usd', confidence: 'low', added: true },
    { keep: false, name: 'Dropped', quantity: 1 },
  ]);
  assert.equal(out.length, 1);
  assert.deepEqual(out[0], { name: 'Shure SM58', manufacturer: '', model: '', kind: '', quantity: 6, serials: ['A', 'B'], asset_tags: [], vendor: '',
    unit_cost: 99, currency: 'USD', purchase_date: '', po: '', notes: '', condition: '' });
  assert.equal(cleanItems([{ keep: true, name: 'x', unit_cost: '' }])[0].unit_cost, null);
});

test('fitSize caps the long edge', () => {
  assert.deepEqual(fitSize(4000, 3000), { w: 2000, h: 1500 });
  assert.deepEqual(fitSize(1000, 3000, 1500), { w: 500, h: 1500 });
  assert.deepEqual(fitSize(800, 600), { w: 800, h: 600 });
});

test('consentFor carries the one-time nonce and plain_text', () => {
  const dest = { provider: 'openai', model: 'gpt-4o', host: 'api.openai.com' };
  assert.deepEqual(consentFor(dest, false, 'abcDEF123_-xyz'), { accepted: true, provider: 'openai', model: 'gpt-4o', host: 'api.openai.com', nonce: 'abcDEF123_-xyz' });
  assert.equal(consentFor(dest, true).plain_text, true);
  assert.equal('nonce' in consentFor(dest), false);
});
