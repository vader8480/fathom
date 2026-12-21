// The Notifications form (SPEC FR-AIM-111, §6.18): the account's email and which inventory emails it
// receives. Shared by the account menu (app.js) and My items (assets-app.js); `me` is GET /api/v2/me/notify.
import { h } from './dom.js';
import { NOTIFY_PREFS } from './notify-core.js';

export function prefsForm(me) {
  const m = me || {};
  const email = h('input', { type: 'email', id: 'nt-email', autocomplete: 'email', value: m.email || '', placeholder: 'you@example.org', maxlength: 254 });
  const boxes = {};
  const rows = NOTIFY_PREFS.map(function (p) {
    const ok = !!(m.allowed || {})[p.key];
    const box = h('input', { type: 'checkbox', id: 'nt-' + p.key, 'data-pref': p.key, disabled: !ok });
    box.checked = ok && !!(m.notify || {})[p.key];
    boxes[p.key] = box;
    return h('label', { class: 'nt-pref' + (ok ? '' : ' nt-off'), for: 'nt-' + p.key }, [
      box, h('span', null, [h('strong', null, p.label), h('small', null, ok ? p.hint : 'Not available for your inventory role.')]),
    ]);
  });
  const notes = [];
  if (!m.email_enabled) notes.push(h('p', { class: 'nt-note', id: 'nt-off' }, 'Email is off on this server, so nothing is sent yet. An administrator turns it on with the FATHOM_SMTP_* settings.'));
  const el = h('div', { class: 'nt-form', id: 'nt-form' }, notes.concat([
    h('div', { class: 'field' }, [h('label', { for: 'nt-email' }, 'Email address'), email,
      h('small', null, 'Leave empty to receive nothing.')]),
    h('fieldset', { class: 'nt-prefs' }, [h('legend', null, 'Send me')].concat(rows)),
  ]));
  function values() {
    const out = { email: email.value };
    Object.keys(boxes).forEach(function (k) { if (!boxes[k].disabled) out[k] = boxes[k].checked; });
    return out;
  }
  return { el: el, values: values, focus: function () { email.focus(); } };
}
