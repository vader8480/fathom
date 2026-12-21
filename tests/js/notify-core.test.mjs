// Email notification helpers (notify-core.js; SPEC FR-AIM-110..113, §6.18).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { notifyPatch, outboxRows, NOTIFY_PREFS, DAMAGE_TO, DAMAGE_TO_LABELS } from '../../fathom/static/js/notify-core.js';

const me = {
  email: 'tom@example.org', notify: { overdue: false, low_stock: true, expiring: true, damage: false },
  allowed: { overdue: false, low_stock: true, expiring: true, damage: false },
};

test('the preference list matches the server keys', () => {
  assert.deepEqual(NOTIFY_PREFS.map(function (p) { return p.key; }), ['overdue', 'low_stock', 'expiring', 'damage']);
  assert.deepEqual(DAMAGE_TO, ['managers', 'technicians', 'none']);
  DAMAGE_TO.forEach(function (k) { assert.ok(DAMAGE_TO_LABELS[k]); });
});

test('notifyPatch sends only changes and never a preference the role cannot use', () => {
  assert.deepEqual(notifyPatch(me, { email: 'tom@example.org', low_stock: true, expiring: true }), { body: {} });
  assert.deepEqual(notifyPatch(me, { email: ' tom.t@example.org ', low_stock: false, expiring: true, overdue: true }),
    { body: { email: 'tom.t@example.org', notify: { low_stock: false } } });
  assert.deepEqual(notifyPatch(me, { email: '' }), { body: { email: '' } });
  assert.equal(notifyPatch(me, { email: 'nope' }).field, 'email');
  assert.equal(notifyPatch(me, { email: 'a b@example.org' }).field, 'email');
});

test('outboxRows shapes the log for the table', () => {
  const rows = outboxRows([
    { at: '2026-12-20T13:00:00Z', kind: 'digest', to: ['a@example.org', 'b@example.org'], subject: 'Fathom digest: 1 overdue', ok: true },
    { at: '2026-12-20T13:01:00Z', kind: 'damage', to: ['a@example.org'], subject: 'Damage reported: Mic', ok: false, error: 'authentication failed (535)' },
  ]);
  assert.deepEqual(rows.map(function (r) { return [r.id, r.at, r.to, r.result]; }), [
    ['0', '2026-12-20 13:00:00 UTC', 'a@example.org, b@example.org', 'Sent'],
    ['1', '2026-12-20 13:01:00 UTC', 'a@example.org', 'Failed: authentication failed (535)'],
  ]);
  assert.deepEqual(outboxRows(null), []);
});
