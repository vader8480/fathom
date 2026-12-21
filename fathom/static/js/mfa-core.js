// Two-step sign-in (SPEC FR-USER-20..24, §6.19): pure helpers shared by the login page, the account
// menu dialog and the users table. Mirrors fathom/mfa.py: 6-digit TOTP codes or xxxxx-xxxxx recovery codes.

export const CODE_DIGITS = 6;
export const RECOVERY_RE = /^[a-z0-9]{5}-?[a-z0-9]{5}$/;

// What the user typed, tidied: a TOTP code loses spaces; a recovery code is lowercased with its dash.
export function normCode(s) {
  const raw = String(s == null ? '' : s).trim().toLowerCase().replace(/\s+/g, '');
  if (/^\d+$/.test(raw)) return raw;
  if (RECOVERY_RE.test(raw)) return raw.replace('-', '').replace(/^(.{5})/, '$1-');
  return raw;
}

export function codeKind(s) {
  const c = normCode(s);
  if (c.length === CODE_DIGITS && /^\d+$/.test(c)) return 'totp';
  if (RECOVERY_RE.test(c)) return 'recovery';
  return '';
}

// recovery: whether a recovery code is accepted here (sign-in, new codes, turning off); enrolment needs the app.
export function codeProblem(s, recovery) {
  const kind = codeKind(s);
  if (!normCode(s)) return 'Enter the code.';
  if (kind === 'totp' || (recovery && kind === 'recovery')) return '';
  return recovery ? 'Enter the 6-digit code from your app, or a recovery code (xxxxx-xxxxx).' : 'Enter the 6-digit code from your app.';
}

// The secret in groups of four for typing into an app by hand.
export function groupSecret(secret) {
  return String(secret || '').replace(/\s+/g, '').toUpperCase().replace(/(.{4})(?=.)/g, '$1 ');
}

export function recoveryText(codes, who, when) {
  const lines = ['Fathom recovery codes' + (who ? ' for ' + who : ''), when ? 'Created ' + when : '', '',
    'Each code signs you in once when you do not have your phone. Keep them somewhere safe.', ''];
  return lines.filter(function (l, i) { return l || i > 1; }).concat((codes || []).map(function (c) { return '  ' + c; })).join('\n') + '\n';
}

// session: GET /api/v2/session. 'none' (login off or env account), 'enrol', 'on' or 'off'.
export function sessionState(session) {
  const m = session && session.mfa;
  if (!m) return 'none';
  if (m.enrol) return 'enrol';
  return m.enabled ? 'on' : 'off';
}

// st: GET /api/v2/me/mfa.
export function statusText(st) {
  const s = st || {};
  if (!s.account) return 'Two-step sign-in is for accounts in the user list. This account is managed by the server.';
  if (s.enabled) {
    const left = typeof s.recovery_left === 'number' ? s.recovery_left : 0;
    return 'On' + (s.since ? ' since ' + String(s.since).slice(0, 10) : '') + '. ' + left + ' recovery code' + (left === 1 ? '' : 's') + ' left.'
      + (s.required ? ' Your role requires it, so only an administrator can turn it off.' : '');
  }
  return s.required ? 'Your role requires two-step sign-in. Set it up to continue.' : 'Off. Turn it on to ask for a code from an authenticator app after your password.';
}

const ERRORS = {
  bad_code: 'That code did not work. Check the time on your phone and try the newest code.',
  bad_ticket: 'This sign-in took too long. Enter your password again.',
  throttled: 'Too many attempts. Wait a few minutes and try again.',
  mfa_required_by_role: 'Your role requires two-step sign-in, so only an administrator can turn it off.',
  no_enrolment: 'Start again: the setup was not found.',
  mfa_on: 'Two-step sign-in is already on.',
  no_account: 'Only accounts in the user list can use two-step sign-in.',
};

export function errorText(e) {
  const code = e && e.code;
  if (code && ERRORS[code]) return ERRORS[code];
  if (e && e.status === 429) return ERRORS.throttled;
  return (e && e.message) || String(e || 'Something went wrong');
}
