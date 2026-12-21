// Two-step sign-in helpers (mfa-core.js; SPEC FR-USER-20..24, §6.19) and the required-roles settings patch.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { codeKind, codeProblem, errorText, groupSecret, normCode, recoveryText, sessionState, statusText } from '../../fathom/static/js/mfa-core.js';
import { MFA_ROLES, settingsPatch } from '../../fathom/static/js/assets-core.js';

test('codes are tidied and classified like the server reads them', () => {
  assert.equal(normCode(' 123 456 '), '123456');
  assert.equal(normCode('ABCDE-FGHJK'), 'abcde-fghjk');
  assert.equal(normCode('abcdefghjk'), 'abcde-fghjk');
  assert.equal(codeKind('123456'), 'totp');
  assert.equal(codeKind('12345'), '');
  assert.equal(codeKind('1234567'), '');
  assert.equal(codeKind('abcde-fghjk'), 'recovery');
  assert.equal(codeKind(''), '');
  assert.equal(codeProblem('', true), 'Enter the code.');
  assert.equal(codeProblem('123456', false), '');
  assert.match(codeProblem('abcde-fghjk', false), /6-digit/, 'enrolment needs the app, not a recovery code');
  assert.equal(codeProblem('abcde-fghjk', true), '');
});

test('the secret is grouped for typing and recovery codes export as text', () => {
  assert.equal(groupSecret('jbswy3dpehpk3pxp'), 'JBSW Y3DP EHPK 3PXP');
  assert.equal(groupSecret(''), '');
  const t = recoveryText(['aaaaa-bbbbb', 'ccccc-ddddd'], 'tom', '2026-12-20');
  assert.match(t, /^Fathom recovery codes for tom\nCreated 2026-12-20\n/);
  assert.match(t, /\n {2}aaaaa-bbbbb\n {2}ccccc-ddddd\n$/);
});

test('session state and status text', () => {
  assert.equal(sessionState({ auth_enabled: false }), 'none');
  assert.equal(sessionState({ mfa: { enabled: false, required: true, enrol: true } }), 'enrol');
  assert.equal(sessionState({ mfa: { enabled: true, required: true, enrol: false } }), 'on');
  assert.equal(sessionState({ mfa: { enabled: false, required: false, enrol: false } }), 'off');
  assert.match(statusText({ account: false }), /managed by the server/);
  assert.match(statusText({ account: true, enabled: false }), /^Off\./);
  assert.match(statusText({ account: true, enabled: false, required: true }), /requires/);
  assert.equal(statusText({ account: true, enabled: true, since: '2026-12-20T10:00:00Z', recovery_left: 1 }), 'On since 2026-12-20. 1 recovery code left.');
  assert.match(statusText({ account: true, enabled: true, required: true, recovery_left: 10 }), /only an administrator can turn it off/);
});

test('errors read as sentences', () => {
  assert.match(errorText({ code: 'bad_code' }), /did not work/);
  assert.match(errorText({ code: 'bad_ticket' }), /password again/);
  assert.match(errorText({ status: 429 }), /Too many attempts/);
  assert.equal(errorText({ message: 'boom' }), 'boom');
});

test('settingsPatch sends required roles only when they change, in server order', () => {
  const cur = { tags: { pad: 5, separator: '-', auto: true }, serialize_threshold: 500, currency: 'USD', checkout_days: 7, overdue_grace_days: 0,
    mfa: { required_roles: ['admin', 'manager'] } };
  const base = { pad: 5, separator: '-', auto: true, serialize_threshold: '500', currency: 'USD', checkout_days: 7, overdue_grace_days: 0 };
  assert.deepEqual(MFA_ROLES.map(function (r) { return r.value; }), ['admin', 'manager', 'technician', 'volunteer', 'read_only']);
  assert.deepEqual(settingsPatch(cur, Object.assign({}, base, { mfa_roles: ['manager', 'admin'] })).patch, {});
  assert.deepEqual(settingsPatch(cur, Object.assign({}, base, { mfa_roles: ['technician', 'admin'] })).patch, { mfa: { required_roles: ['admin', 'technician'] } });
  assert.deepEqual(settingsPatch(cur, Object.assign({}, base, { mfa_roles: [] })).patch, { mfa: { required_roles: [] } });
  assert.deepEqual(settingsPatch(cur, base).patch, {}, 'forms without the boxes leave it alone');
});
