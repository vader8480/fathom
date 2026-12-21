// Login page helpers (SPEC FR-USER-25..29, §6.20): the provider button's link and the messages for a
// refused provider sign-in (`login?sso_error=<code>` from /auth/oidc/callback).

// sso: GET /api/v2/session `sso` ({label, url}); next: the safe local path to return to.
export function ssoHref(sso, next) {
  if (!sso || !sso.url) return '';
  return sso.url + (next ? '?next=' + encodeURIComponent(next) : '');
}

const SSO_ERRORS = {
  no_account: 'Your account is not set up in Fathom yet. Ask an administrator to add you with your work email or username.',
  conflict: 'That Fathom login is linked to a different account. Ask an administrator to unlink it under Settings \u203a Users.',
  disabled: 'This Fathom login is disabled. Ask an administrator.',
  state: 'The sign-in took too long or was started in another window. Try again.',
  provider: 'The sign-in service did not complete the sign-in. Try again, or use your password.',
  token: 'The sign-in could not be verified. Try again; if it keeps happening, ask an administrator to check the sign-in settings.',
};

export function ssoErrorText(code) {
  if (!code) return '';
  return SSO_ERRORS[code] || SSO_ERRORS.provider;
}
