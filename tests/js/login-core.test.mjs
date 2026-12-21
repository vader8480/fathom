// Login page helpers (login-core.js; SPEC FR-USER-25..29, §6.20).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ssoErrorText, ssoHref } from '../../fathom/static/js/login-core.js';

test('the provider button keeps the return path', () => {
  const sso = { label: 'Sign in with Microsoft', url: '/fathom/auth/oidc/login' };
  assert.equal(ssoHref(sso, '/fathom/assets#/me'), '/fathom/auth/oidc/login?next=%2Ffathom%2Fassets%23%2Fme');
  assert.equal(ssoHref(sso, ''), '/fathom/auth/oidc/login');
  assert.equal(ssoHref(null, '/x'), '');
});

test('every refusal code reads as a sentence; unknown codes fall back', () => {
  ['no_account', 'conflict', 'disabled', 'state', 'provider', 'token'].forEach(function (c) {
    assert.match(ssoErrorText(c), /\.$/);
  });
  assert.match(ssoErrorText('no_account'), /administrator/);
  assert.equal(ssoErrorText('weird'), ssoErrorText('provider'));
  assert.equal(ssoErrorText(''), '');
});
