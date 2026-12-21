// Email notifications (SPEC FR-AIM-110..113, §6.18): pure helpers shared by the account menu
// (app.js) and the asset inventory (assets-notify.js). Imports in Node.

function str(v) { return v === undefined || v === null ? '' : String(v); }

export const DAMAGE_TO = ['managers', 'technicians', 'none'];
export const DAMAGE_TO_LABELS = { managers: 'Managers and admins', technicians: 'Technicians and up', none: 'Nobody' };
export const NOTIFY_PREFS = [
  { key: 'overdue', label: 'Overdue loans', hint: 'Everyone\'s overdue check-outs (managers).' },
  { key: 'low_stock', label: 'Low stock', hint: 'Consumables at or below their reorder point.' },
  { key: 'expiring', label: 'Contracts and licences ending', hint: 'At 90, 60 and 30 days before the end date.' },
  { key: 'damage', label: 'Damage reports', hint: 'Right away, when someone reports damage (managers).' },
];

// PATCH body for /api/v2/me/notify from the Notifications form; {error, field} when the address is bad.
export function notifyPatch(cur, form) {
  const c = cur || {};
  const f = form || {};
  const body = {};
  const email = str(f.email).trim();
  if (email && !/^[^@\s]{1,64}@[^@\s]{1,190}$/.test(email)) return { error: 'Enter an email address such as ada@example.org.', field: 'email' };
  if (email !== str(c.email)) body.email = email;
  const allowed = c.allowed || {};
  const prefs = {};
  NOTIFY_PREFS.forEach(function (p) {
    if (!allowed[p.key] || f[p.key] === undefined) return;
    if (!!f[p.key] !== !!(c.notify || {})[p.key]) prefs[p.key] = !!f[p.key];
  });
  if (Object.keys(prefs).length) body.notify = prefs;
  return { body: body };
}

// Outbox rows for the Settings table: {at, kind, to, subject, result}.
export function outboxRows(entries) {
  return (entries || []).map(function (e, i) {
    return { id: String(i), at: str(e.at).replace('T', ' ').replace('Z', ' UTC'), kind: str(e.kind), to: (e.to || []).join(', '),
      subject: str(e.subject), result: e.ok ? 'Sent' : ('Failed' + (e.error ? ': ' + e.error : '')) };
  });
}
