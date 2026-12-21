// Email notifications in the asset inventory (SPEC §6.18, FR-AIM-110..113): the Notifications dialog
// (My items) and, for inventory admins, the Email card under Catalog › Settings (relay status, test
// email, digest preview and run, outbox). `ui` is assets-app's helper bag.
import { h } from './dom.js';
import { createTable } from './datatable.js';
import { notifyPatch, outboxRows } from './notify-core.js';
import { prefsForm } from './notify-prefs.js';

export function notificationsDialog(ui) {
  return ui.S.api.myNotify().then(function (me) {
    if (!me.account) {
      ui.dialog({ title: 'Notifications', id: 'as-nt-dlg', body: h('p', { id: 'nt-no-account' },
        'Only accounts in the user list can receive email. Ask an administrator to add you.') });
      return;
    }
    const form = prefsForm(me);
    ui.dialog({
      title: 'Notifications', id: 'as-nt-dlg', body: form.el,
      buttons: [{ label: 'Cancel' }, { label: 'Save', primary: true, act: 'save', run: function () {
        const res = notifyPatch(me, form.values());
        if (res.error) throw new Error(res.error);
        if (!Object.keys(res.body).length) return undefined;
        return ui.S.api.updateMyNotify(res.body).then(function () { ui.toast('Notifications saved', 'ok'); });
      } }],
    });
  }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
}

export function emailCard(main, ui) {
  const S = ui.S;
  const card = h('section', { class: 'as-card', id: 'as-email' }, [h('h2', { class: 'as-h2' }, 'Email'), h('p', { class: 'as-muted' }, 'Loading\u2026')]);
  main.appendChild(card);
  return S.api.notifyOutbox().then(function (res) { fill(card, res, ui); }, function (e) {
    card.lastChild.textContent = ui.errMsg(e);
  });
}

function fill(card, res, ui) {
  const S = ui.S;
  const c = res.config || {};
  while (card.childNodes.length > 1) card.removeChild(card.lastChild);
  const status = c.enabled
    ? h('p', { id: 'as-email-status' }, ['Sending through ', h('code', null, c.host + ':' + c.port), ' (' + (c.tls === 'none' ? 'no TLS' : c.tls.toUpperCase()) + ')',
      ' from ', h('code', null, c.from || '\u2014'), '. ',
      res.last_digest ? 'Last digest: ' + res.last_digest + '.' : 'No digest sent yet.'])
    : h('p', { id: 'as-email-status', class: 'as-chip warn' }, 'Email is off: set FATHOM_SMTP_HOST (and the other FATHOM_SMTP_* settings) on the server.');
  const to = h('input', { type: 'email', id: 'as-email-to', placeholder: 'Your own email', autocomplete: 'email' });
  function reload() { return S.api.notifyOutbox().then(function (r) { fill(card, r, ui); }); }
  const test = h('button', { type: 'button', id: 'as-email-test', disabled: !c.enabled, onclick: function () {
    test.disabled = true;
    S.api.notifyTest(to.value.trim()).then(function (r) {
      ui.toast(r.ok ? 'Test email sent' : 'Test email failed: ' + (r.error || ''), r.ok ? 'ok' : 'err');
      return reload();
    }, function (e) { ui.toast(ui.errMsg(e), 'err'); test.disabled = false; });
  } }, 'Send test email');
  const preview = h('button', { type: 'button', id: 'as-email-preview', onclick: function () {
    S.api.notifyRun(true).then(function (r) { previewDialog(r, ui); }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
  } }, 'Preview digest');
  const run = h('button', { type: 'button', id: 'as-email-run', disabled: !c.enabled, onclick: function () {
    run.disabled = true;
    S.api.notifyRun(false).then(function (r) {
      ui.toast(r.messages.length ? r.sent + ' sent, ' + r.failed + ' failed' : 'Nobody has anything to read today', r.failed ? 'err' : 'ok');
      return reload();
    }, function (e) { ui.toast(ui.errMsg(e), 'err'); run.disabled = false; });
  } }, 'Send digest now');
  card.appendChild(status);
  card.appendChild(h('div', { class: 'as-form' }, [ui.field('Test address', to, 'Empty sends to your own address.')]));
  card.appendChild(h('div', { class: 'as-imp-actions' }, [test, preview, run]));
  const host = h('div', { class: 'as-tablehost' });
  card.appendChild(h('h3', { class: 'as-h3' }, 'Outbox'));
  card.appendChild(host);
  createTable(host, {
    key: 'as-email-outbox', scope: 'org', caption: 'Outbox', persist: false, csv: false, noun: { one: 'email', many: 'emails' },
    ids: { table: 'as-email-outbox' }, rows: outboxRows(res.entries), empty: 'Nothing sent yet.',
    rowAttrs: function (r) { return { 'data-kind': r.kind }; },
    columns: [{ key: 'at', header: 'When', width: 170 }, { key: 'kind', header: 'Kind', width: 90 }, { key: 'to', header: 'To' },
      { key: 'subject', header: 'Subject', hideOnMobile: true }, { key: 'result', header: 'Result' }],
  });
}

function previewDialog(r, ui) {
  const msgs = r.messages || [];
  const body = msgs.length ? h('div', { class: 'as-email-preview' }, msgs.map(function (m) {
    return h('details', { class: 'as-email-msg' }, [h('summary', null, m.to.join(', ') + ' \u2014 ' + m.subject), h('pre', null, m.body || '')]);
  })) : h('p', { class: 'as-muted' }, 'Nobody would get a digest today.');
  ui.dialog({ title: 'Digest preview (' + r.day + ')', id: 'as-email-preview-dlg', wide: true, body: body });
}
