// Two-step sign-in screens (SPEC FR-USER-20..24, §6.19; mfa- styles in app.css): the enrolment panel
// (QR, secret, first code, recovery codes) used by the login page and the account menu, the sign-in code
// step, and the account panel (status, turn on, new recovery codes, turn off).
import { h } from './dom.js';
import { codeProblem, errorText, groupSecret, normCode, recoveryText, statusText } from './mfa-core.js';

function codeField(id, label, recovery) {
  const input = h('input', { id: id, name: 'code', autocomplete: 'one-time-code', autocapitalize: 'none', autocorrect: 'off',
    spellcheck: 'false', inputmode: recovery ? 'text' : 'numeric', maxlength: 16, placeholder: recovery ? '123456 or xxxxx-xxxxx' : '123456' });
  return { input: input, el: h('div', { class: 'field mfa-field' }, [h('label', { for: id }, label), input]) };
}

function errLine(id) {
  return h('div', { class: 'mfa-err', id: id, role: 'alert', 'aria-live': 'assertive' });
}

function copy(text) {
  if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
  return Promise.reject(new Error('Copy is not available here; select the codes instead.'));
}

function download(name, text) {
  const a = h('a', { href: URL.createObjectURL(new Blob([text], { type: 'text/plain' })), download: name });
  document.body.appendChild(a);
  a.click();
  setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
}

// The codes shown once, with Copy, Download and an "I saved them" check before Continue.
export function recoveryView(codes, opts) {
  const o = opts || {};
  const text = recoveryText(codes, o.who, new Date().toISOString().slice(0, 10));
  const note = h('span', { class: 'mfa-note', id: 'mfa-copied', 'aria-live': 'polite' });
  const saved = h('input', { type: 'checkbox', id: 'mfa-saved' });
  const done = h('button', { type: 'button', class: 'primary', id: 'mfa-done', disabled: true }, o.doneLabel || 'Continue');
  saved.addEventListener('change', function () { done.disabled = !saved.checked; });
  done.addEventListener('click', function () { if (o.onDone) o.onDone(); });
  return h('div', { class: 'mfa-recovery', id: 'mfa-recovery' }, [
    h('h3', null, 'Save your recovery codes'),
    h('p', null, 'Each code signs you in once if you lose your phone. They are shown only now.'),
    h('ol', { class: 'mfa-codes', id: 'mfa-codes' }, codes.map(function (c) { return h('li', null, h('code', null, c)); })),
    h('div', { class: 'mfa-row' }, [
      h('button', { type: 'button', id: 'mfa-copy', onclick: function () {
        copy(text).then(function () { note.textContent = 'Copied.'; }, function (e) { note.textContent = errorText(e); });
      } }, 'Copy'),
      h('button', { type: 'button', id: 'mfa-download', onclick: function () { download('fathom-recovery-codes.txt', text); } }, 'Download'),
      note,
    ]),
    h('label', { class: 'mfa-check', for: 'mfa-saved' }, [saved, ' I saved these codes somewhere safe']),
    done,
  ]);
}

// Enrolment: starts on mount. opts: {who, intro, onDone(codes), doneLabel}.
export function enrolPanel(api, opts) {
  const o = opts || {};
  const el = h('div', { class: 'mfa-enrol', id: 'mfa-enrol' }, h('p', { class: 'mfa-note' }, 'Preparing\u2026'));
  const err = errLine('mfa-error');
  const f = codeField('mfa-code', 'Code from the app', false);
  const btn = h('button', { type: 'submit', class: 'primary', id: 'mfa-confirm' }, 'Turn on');
  function start() {
    return api.mfaBegin().then(function (r) {
      el.innerHTML = '';
      const form = h('form', { class: 'mfa-form', id: 'mfa-enrol-form', novalidate: true }, [
        o.intro ? h('p', { class: 'mfa-intro' }, o.intro) : null,
        h('ol', { class: 'mfa-steps' }, [
          h('li', null, 'Open an authenticator app on your phone (Microsoft Authenticator, Google Authenticator, 1Password or similar).'),
          h('li', null, 'Scan this code, or type the key below.'),
        ]),
        h('img', { class: 'mfa-qr', id: 'mfa-qr', alt: 'QR code for your authenticator app', src: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(r.qr_svg) }),
        h('details', { class: 'mfa-key' }, [h('summary', null, 'Can\u2019t scan? Type this key'),
          h('code', { id: 'mfa-secret' }, groupSecret(r.secret)), h('p', { class: 'mfa-note' }, 'Time-based, 6 digits, every 30 seconds.')]),
        h('ol', { class: 'mfa-steps', start: 3 }, [h('li', null, 'Enter the 6-digit code the app shows.')]),
        f.el, btn, err,
      ]);
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        const problem = codeProblem(f.input.value, false);
        if (problem) { err.textContent = problem; f.input.focus(); return; }
        err.textContent = '';
        btn.disabled = true;
        api.mfaConfirm(normCode(f.input.value)).then(function (res) {
          el.innerHTML = '';
          el.appendChild(recoveryView(res.recovery_codes, { who: o.who, doneLabel: o.doneLabel, onDone: function () { if (o.onDone) o.onDone(res.recovery_codes); } }));
        }, function (ex) {
          btn.disabled = false;
          err.textContent = errorText(ex);
          f.input.select();
        });
      });
      el.appendChild(form);
      f.input.focus();
    }, function (ex) {
      el.innerHTML = '';
      el.appendChild(h('p', { class: 'mfa-err', id: 'mfa-error' }, errorText(ex)));
    });
  }
  const ready = start();
  return { el: el, ready: ready };
}

// The sign-in code step. opts: {onSubmit(code) -> Promise, onBack}.
export function codeStep(opts) {
  const o = opts || {};
  const f = codeField('mfa-login-code', 'Code from your authenticator app', true);
  const err = errLine('mfa-login-error');
  const btn = h('button', { type: 'submit', class: 'primary', id: 'mfa-login-submit' }, 'Verify');
  const form = h('form', { id: 'mfa-login-form', class: 'mfa-form', novalidate: true }, [
    h('h1', null, 'Fathom'),
    h('p', null, 'Two-step sign-in: enter the 6-digit code from your app. Lost your phone? Use one of your recovery codes.'),
    f.el, btn, err,
    h('button', { type: 'button', class: 'ghost', id: 'mfa-login-back', onclick: function () { if (o.onBack) o.onBack(); } }, 'Use another account'),
  ]);
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    const problem = codeProblem(f.input.value, true);
    if (problem) { err.textContent = problem; f.input.focus(); return; }
    err.textContent = '';
    btn.disabled = true;
    Promise.resolve(o.onSubmit(normCode(f.input.value))).catch(function (ex) {
      btn.disabled = false;
      err.textContent = errorText(ex);
      f.input.select();
    });
  });
  return { el: form, focus: function () { f.input.focus(); }, error: function (m) { err.textContent = m; } };
}

// The account menu panel ("Two-step sign-in"): re-renders itself as the state changes.
export function accountPanel(api, opts) {
  const o = opts || {};
  const el = h('div', { class: 'mfa-account', id: 'mfa-account' });
  function codeAction(label, id, run) {
    el.innerHTML = '';
    const f = codeField('mfa-act-code', 'Code from the app, or a recovery code', true);
    const err = errLine('mfa-act-error');
    const form = h('form', { class: 'mfa-form', novalidate: true }, [f.el,
      h('div', { class: 'mfa-row' }, [h('button', { type: 'button', onclick: render }, 'Back'), h('button', { type: 'submit', class: 'primary', id: id }, label)]), err]);
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      const problem = codeProblem(f.input.value, true);
      if (problem) { err.textContent = problem; return; }
      run(normCode(f.input.value)).catch(function (ex) { err.textContent = errorText(ex); f.input.select(); });
    });
    el.appendChild(form);
    f.input.focus();
  }
  function render() {
    return api.mfaStatus().then(function (st) {
      el.innerHTML = '';
      el.appendChild(h('p', { class: 'mfa-status', id: 'mfa-status', 'data-enabled': st.enabled ? '1' : '0' }, statusText(st)));
      if (!st.account) return;
      const row = h('div', { class: 'mfa-row' });
      if (!st.enabled) {
        row.appendChild(h('button', { type: 'button', class: 'primary', id: 'mfa-on', onclick: function () {
          el.innerHTML = '';
          el.appendChild(enrolPanel(api, { who: o.who, doneLabel: 'Done', onDone: function () { if (o.onChange) o.onChange(true); render(); } }).el);
        } }, 'Turn on'));
      } else {
        row.appendChild(h('button', { type: 'button', id: 'mfa-new-codes', onclick: function () {
          codeAction('Make new codes', 'mfa-new-codes-go', function (code) {
            return api.mfaRecovery(code).then(function (r) {
              el.innerHTML = '';
              el.appendChild(recoveryView(r.recovery_codes, { who: o.who, doneLabel: 'Done', onDone: render }));
            });
          });
        } }, 'New recovery codes'));
        if (!st.required) {
          row.appendChild(h('button', { type: 'button', class: 'danger', id: 'mfa-off', onclick: function () {
            codeAction('Turn off', 'mfa-off-go', function (code) {
              return api.mfaOff(code).then(function () { if (o.onChange) o.onChange(false); return render(); });
            });
          } }, 'Turn off'));
        }
      }
      el.appendChild(row);
    }, function (ex) {
      el.innerHTML = '';
      el.appendChild(h('p', { class: 'mfa-err' }, errorText(ex)));
    });
  }
  return { el: el, ready: render() };
}
