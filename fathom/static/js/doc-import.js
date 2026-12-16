// Imports › Import documentation (FR-IMP-14..18, SPEC §6.8.1): a wizard over openWizard.
//
// 1 Files — spreadsheets (XLSX, CSV), text patch sheets, PDF drawings and photos; how to read them: here on the
//   server (no model) or with the Helper, whose destination (provider, model, host) is shown before any file is chosen.
// 2 Pages — POST …/doc-import/inspect (no model): PDF pages with thumbnails and sheets to pick; Vectorworks and other
//   unreadable files get the export path. For the Helper the exact scope (every file, page and sheet) is listed and an
//   explicit, single-use consent naming the destination gates Next. Any change to files, pages, sheets, room, note or
//   mode clears it, and so does every send.
// 3 Read — POST …/doc-import/read: one request per consent, never retried by itself; a retry goes back for a new consent.
// 4 Select — every candidate device and connection is ticked, edited or dropped; nothing is saved before Apply.
// Review + Apply — POST …/doc-import/apply: one revision; Undo in the toast.
// Files live only in this dialog's memory and are dropped when it closes.
import { h } from './dom.js';
import { openWizard } from './wizard.js';
import { invertOps } from './model-core.js';
import { b64Bytes, destinationName } from './image-consent-core.js';
import { destinationBanner, nonce, readFile, readPhoto } from './image-consent.js';
import {
  ACCEPT, MAX_FILES, MAX_AI_PAGES, clientKind, safeName, scopeOf, scopeLines, consentLabel, scopeErrors,
  connectionKeep, connectionProblem, renameEnds, readLine, SHAPE_NAMES, selection, selectionText, applyBody,
} from './doc-import-core.js';

const STATUS_OPTIONS = [['', 'Installed'], ['planned', 'Planned']];

function kindsOf(ctx) {
  const v = ctx.vocab || (ctx.store && ctx.store.vocab) || (ctx.meta && ctx.meta.vocab) || {};
  const k = Array.isArray(v.kinds) ? v.kinds.slice() : Object.keys(v.kinds || {});
  return k.length ? k.sort() : ['other'];
}

function roomsOf(ctx) {
  return ((ctx.store && ctx.store.doc && ctx.store.doc.rooms) || []).filter(function (r) { return r && r.id; });
}

function roomLabel(ctx, id) {
  const r = roomsOf(ctx).filter(function (x) { return x.id === id; })[0];
  return r ? (r.name || r.id) : (id || 'the project');
}

function existingNames(ctx) {
  const out = [];
  ((ctx.store && ctx.store.doc && ctx.store.doc.devices) || []).forEach(function (d) {
    if (!d) return;
    [d.id, d.name].concat(d.aliases || []).forEach(function (n) { if (n) out.push(String(n).trim().toLowerCase()); });
  });
  return out;
}

function fld(label, control, cls) {
  return h('label', { class: 'di-field' + (cls ? ' ' + cls : '') }, [h('span', { class: 'di-label' }, label), control]);
}

export function openDocImport(ctx, opts) {
  opts = opts || {};
  if (ctx.ensureCss) ctx.ensureCss('doc-import.css');
  const store = ctx.store;
  const status = opts.status || {};
  const st = { assistant: status.assistant || {}, capabilities: status.capabilities || {} };
  const offered = st.assistant.reason !== 'not_configured' && st.assistant.reason !== 'disabled';
  const defRoom = store && store.room && store.room !== '*' ? store.room
    : ((store && store.doc && store.doc.settings && store.doc.settings.default_room) || ((roomsOf(ctx)[0] || {}).id || ''));
  const data = { files: [], room: defRoom, hint: '', mode: 'local', inspectKey: '', inspecting: false, inspectError: null,
    consent: false, nonce: '', resend: false, sentKey: '', reading: false, readError: null, result: null, devices: [], connections: [],
    status: '', applied: null, notice: '' };
  let gen = 0;

  function dest() { return st.assistant.destination || null; }
  function images() { const d = dest(); return !d || d.supports_images !== false; }
  function filesKey() { return data.files.map(function (f) { return f.name + ':' + f.bytes; }).join('|'); }
  function info(f) { return f.info || {}; }

  // Files that are sent for the current mode, with exactly the pages / sheets picked.
  function sendable() {
    return data.files.filter(function (f) {
      const i = info(f);
      if (i.problem || f.kind === 'vwx') return false;
      if ((f.kind === 'pdf' && info(f).pages && !f.pages.length) || (f.kind === 'xlsx' && info(f).sheets && !f.sheets.length)) return false;
      if (data.mode === 'local') return f.kind !== 'image' && i.local !== false;
      return f.kind !== 'image' || images();
    });
  }
  function scopeFiles() {
    return sendable().map(function (f) {
      const e = { name: f.name, bytes: f.bytes, kind: f.kind, pageCount: info(f).page_count || 0 };
      if (f.kind === 'pdf') e.pages = f.pages.slice();
      if (f.kind === 'xlsx') e.sheets = f.sheets.slice();
      return e;
    });
  }
  function scopeNow() { return scopeOf(scopeFiles(), data.room, data.mode === 'assistant' ? data.hint : ''); }
  function readKey() { return data.mode + '\u0000' + JSON.stringify(scopeNow()); }
  function resetConsent() {
    data.consent = false;
    data.nonce = '';
    data.resend = false;
  }

  // ------------------------------------------------------------ step 1: files

  const files = {
    key: 'files',
    label: 'Files',
    render: function (body, d, w) {
      if (offered) {
        body.appendChild(destinationBanner(dest(), { prefix: 'di', what: 'Documents',
          keep: 'Only when you choose the Helper and confirm the exact pages on the next step. Fathom does not keep the files; nothing is saved until you select what to add.' }));
      }
      const modes = h('div', { class: 'di-modes', role: 'radiogroup', 'aria-label': 'How to read' });
      function radio(value, label, help, disabled) {
        const r = h('input', { type: 'radio', name: 'di-mode', id: 'di-mode-' + value, value: value });
        r.checked = d.mode === value;
        r.disabled = !!disabled;
        r.addEventListener('change', function () {
          if (!r.checked) return;
          d.mode = value;
          resetConsent();
          w.markDirty();
          w.rerender();
        });
        return h('label', { class: 'di-mode' + (disabled ? ' di-off' : ''), for: 'di-mode-' + value }, [r, ' ', h('strong', null, label), h('span', { class: 'di-mode-help muted' }, help)]);
      }
      modes.appendChild(radio('local', 'Read here', 'CSV, XLSX, text patch sheets and PDF text, on this server. No language model; nothing leaves it.'));
      if (offered) {
        modes.appendChild(radio('assistant', 'Read with the Helper',
          st.assistant.available ? 'Also photos, scans and drawings without text. Sent to ' + destinationName(dest()) + ' after you confirm.' : (st.assistant.message || 'Not available.'),
          !st.assistant.available));
      } else {
        modes.appendChild(h('p', { class: 'di-mode-off muted', id: 'di-assistant-off' }, 'Reading photos and scans with the Helper is off on this server.'));
      }
      body.appendChild(modes);

      const file = h('input', { id: 'di-files', type: 'file', name: 'files', accept: ACCEPT, multiple: true });
      const list = h('ul', { class: 'di-files', 'aria-label': 'Chosen files' });
      const msg = h('p', { class: 'di-file-msg', 'aria-live': 'polite' });
      function draw() {
        list.innerHTML = '';
        d.files.forEach(function (f, i) {
          list.appendChild(h('li', { class: 'di-file', 'data-kind': f.kind }, [
            h('span', { class: 'di-file-kind' }, f.kind === 'vwx' ? 'VWX' : f.kind.toUpperCase()),
            h('span', { class: 'di-file-name' }, f.name),
            h('span', { class: 'di-file-size muted' }, Math.max(1, Math.round(f.bytes / 1024)) + ' KB'),
            h('button', { type: 'button', class: 'small ghost di-file-remove', 'aria-label': 'Remove ' + f.name, onclick: function () {
              d.files.splice(i, 1);
              resetConsent();
              draw();
              w.markDirty();
              w.revalidate();
            } }, '\u00d7'),
          ]));
        });
        file.disabled = d.files.length >= MAX_FILES;
      }
      file.addEventListener('change', function () {
        const picked = Array.prototype.slice.call(file.files || [], 0, Math.max(0, MAX_FILES - d.files.length));
        const skipped = (file.files ? file.files.length : 0) - picked.length;
        file.value = '';
        if (!picked.length) { if (skipped) msg.textContent = 'At most ' + MAX_FILES + ' files at a time.'; return; }
        msg.textContent = 'Preparing ' + picked.length + (picked.length === 1 ? ' file' : ' files') + '\u2026';
        d.preparing = true;
        w.revalidate();
        Promise.all(picked.map(function (f) {
          const kind = clientKind(f.name);
          const p = kind === 'image' ? readPhoto(f).then(function (r) { return r.dataUrl; }) : readFile(f);
          return p.then(function (url) {
            return { name: safeName(f.name, d.files.length), kind: kind, data: url, bytes: b64Bytes(url), pages: [], sheets: [], info: null };
          }, function (e) { return { error: e.message || String(e) }; });
        })).then(function (res) {
          d.preparing = false;
          res.filter(function (r) { return !r.error; }).forEach(function (r) { d.files.push(r); });
          resetConsent();
          msg.textContent = res.filter(function (r) { return r.error; }).map(function (r) { return r.error; }).join(' ') +
            (skipped ? ' At most ' + MAX_FILES + ' files at a time.' : '');
          draw();
          w.markDirty();
          w.revalidate();
        });
      });
      body.appendChild(fld('Drawings, patch sheets, input lists, equipment spreadsheets or photos (up to ' + MAX_FILES + ')', file, 'di-wide'));
      body.appendChild(list);
      body.appendChild(msg);
      body.appendChild(h('p', { class: 'di-vwx-tip muted' }, 'Vectorworks (.vwx): export worksheets as XLSX or CSV and sheet layers as PDF, then add those.'));
      const room = h('select', { id: 'di-room', name: 'room' });
      roomsOf(ctx).forEach(function (r) { room.appendChild(h('option', { value: r.id }, r.name || r.id)); });
      room.value = d.room;
      room.addEventListener('change', function () { d.room = room.value; resetConsent(); });
      body.appendChild(fld('Add to room', room));
      if (d.mode === 'assistant') {
        const hint = h('textarea', { id: 'di-hint', name: 'hint', rows: '2', maxlength: '2000', placeholder: 'Optional: e.g. “Sheet A-3 is the sanctuary; ignore the lighting pages”' });
        hint.value = d.hint;
        hint.addEventListener('input', function () { d.hint = hint.value; resetConsent(); });
        body.appendChild(fld('Note for the Helper (sent with the files)', hint, 'di-wide'));
      }
      draw();
    },
    validate: function (d) {
      if (d.preparing) return { files: 'Preparing the files\u2026' };
      if (!d.files.length) return { files: 'Choose at least one file' };
      return {};
    },
  };

  // ------------------------------------------------------------ step 2: pages and consent

  function inspect(w) {
    const my = ++gen;
    const key = filesKey();
    data.inspecting = true;
    data.inspectError = null;
    ctx.api.docImportInspect(ctx.project, { files: data.files.map(function (f) { return { name: f.name, data: f.data }; }) }).then(function (res) {
      if (my !== gen) return;
      data.inspecting = false;
      data.inspectKey = key;
      ((res && res.files) || []).forEach(function (fi, i) {
        const f = data.files[i];
        if (!f) return;
        f.info = fi;
        f.kind = fi.kind === 'unknown' ? f.kind : fi.kind;
        const pages = (fi.pages || []).map(function (p) { return p.n; });
        f.pages = data.mode === 'assistant' ? pages.slice(0, MAX_AI_PAGES) : pages;
        f.sheets = (fi.sheets || []).filter(function (s) { return s.rows > 0; }).map(function (s) { return s.name; });
      });
      resetConsent();
      w.rerender();
    }, function (e) {
      if (my !== gen) return;
      data.inspecting = false;
      data.inspectError = e || new Error('Could not open the files');
      w.rerender();
    });
  }

  function fileCard(f, d, w, changed) {
    const i = info(f);
    const kids = [h('h4', { class: 'di-card-title' }, [h('span', { class: 'di-file-kind' }, f.kind === 'vwx' ? 'VWX' : f.kind.toUpperCase()), ' ', f.name])];
    if (i.problem) {
      kids.push(h('p', { class: 'di-problem', role: 'note', 'data-code': i.problem.code }, i.problem.message));
      if ((i.problem.help || []).length) kids.push(h('ul', { class: 'di-help' }, i.problem.help.map(function (t) { return h('li', null, t); })));
    } else if (f.kind === 'pdf') {
      const grid = h('div', { class: 'di-pages', role: 'group', 'aria-label': 'Pages of ' + f.name });
      (i.pages || []).forEach(function (p) {
        const cb = h('input', { type: 'checkbox', name: 'di-page', 'data-file': f.name, value: String(p.n) });
        cb.checked = f.pages.indexOf(p.n) >= 0;
        cb.addEventListener('change', function () {
          f.pages = f.pages.filter(function (n) { return n !== p.n; });
          if (cb.checked) f.pages.push(p.n);
          f.pages.sort(function (a, b) { return a - b; });
          changed();
        });
        grid.appendChild(h('label', { class: 'di-page' + (p.chars ? '' : ' di-page-scan'), title: p.snippet || (p.chars ? '' : 'No text layer') }, [
          p.thumb ? h('img', { src: p.thumb, alt: 'Page ' + p.n, loading: 'lazy' }) : h('span', { class: 'di-page-blank', 'aria-hidden': 'true' }),
          h('span', { class: 'di-page-n' }, [cb, ' ' + p.n]),
          h('span', { class: 'di-page-text muted' }, p.chars ? p.chars + ' chars' : 'no text'),
        ]));
      });
      const bulk = h('div', { class: 'di-bulk' }, [
        h('span', { class: 'muted' }, (i.page_count || 0) + (i.page_count === 1 ? ' page' : ' pages')),
        h('button', { type: 'button', class: 'small ghost', 'data-act': 'all', onclick: function () {
          f.pages = (i.pages || []).map(function (p) { return p.n; });
          if (d.mode === 'assistant') f.pages = f.pages.slice(0, MAX_AI_PAGES);
          changed(true);
        } }, d.mode === 'assistant' ? 'First ' + MAX_AI_PAGES : 'All'),
        h('button', { type: 'button', class: 'small ghost', 'data-act': 'none', onclick: function () { f.pages = []; changed(true); } }, 'None'),
      ]);
      kids.push(bulk, grid);
    } else if (f.kind === 'xlsx') {
      kids.push(h('div', { class: 'di-sheets', role: 'group', 'aria-label': 'Sheets of ' + f.name }, (i.sheets || []).map(function (s) {
        const cb = h('input', { type: 'checkbox', name: 'di-sheet', 'data-file': f.name, value: s.name });
        cb.checked = f.sheets.indexOf(s.name) >= 0;
        cb.addEventListener('change', function () {
          f.sheets = (i.sheets || []).map(function (x) { return x.name; }).filter(function (n) { return n === s.name ? cb.checked : f.sheets.indexOf(n) >= 0; });
          changed();
        });
        return h('label', { class: 'di-sheet' }, [cb, ' ', h('strong', null, s.name), h('span', { class: 'muted' },
          ' \u2014 ' + s.rows + (s.rows === 1 ? ' row' : ' rows') + (s.shape ? ', looks like an ' + SHAPE_NAMES[s.shape] : ''))]);
      })));
    } else if (f.kind === 'csv') {
      kids.push(h('p', { class: 'muted' }, (i.rows || 0) + ' rows' + (i.shape ? ', looks like an ' + SHAPE_NAMES[i.shape] : '') +
        ((i.header || []).length ? ' (columns: ' + i.header.join(', ') + ')' : '')));
    } else if (f.kind === 'text') {
      kids.push(h('pre', { class: 'di-preview' }, i.preview || ''));
    } else if (f.kind === 'image') {
      kids.push(h('img', { class: 'di-photo', src: f.data, alt: f.name }));
    }
    (i.notes || []).forEach(function (n) { kids.push(h('p', { class: 'di-note muted' }, n)); });
    if (d.mode === 'local' && !i.problem && i.local === false) kids.push(h('p', { class: 'di-skip' }, 'Not read here: choose \u201cRead with the Helper\u201d on the first step to read it.'));
    return h('section', { class: 'di-card', 'data-file': f.name, 'data-kind': f.kind }, kids);
  }

  const pages = {
    key: 'pages',
    label: 'Pages',
    render: function (body, d, w) {
      if (!d.inspecting && !d.inspectError && d.inspectKey !== filesKey()) inspect(w);
      if (d.inspecting) {
        body.appendChild(h('div', { class: 'di-busy', role: 'status', 'data-field': 'inspect' }, [h('span', { class: 'di-spin', 'aria-hidden': 'true' }), ' Opening the files\u2026']));
        return;
      }
      if (d.inspectError) {
        body.appendChild(h('div', { class: 'di-error', role: 'alert', 'data-field': 'inspect' }, [
          h('p', null, 'Could not open the files: ' + (d.inspectError.message || 'unknown error')),
          h('button', { type: 'button', id: 'di-inspect-retry', onclick: function () { d.inspectError = null; w.rerender(); } }, 'Try again'),
        ]));
        return;
      }
      if (d.notice) body.appendChild(h('p', { class: 'di-notice', role: 'alert' }, d.notice));
      const scopeBox = h('div', { class: 'di-scope' });
      const consent = h('input', { id: 'di-consent', type: 'checkbox', name: 'consent' });
      function drawScope() {
        scopeBox.innerHTML = '';
        if (d.mode !== 'assistant') return;
        const sf = scopeFiles();
        const lines = scopeLines(data.files.map(function (f) {
          const s = sf.filter(function (x) { return x.name === f.name; })[0];
          return s || { name: f.name, kind: f.kind === 'image' ? 'image' : 'vwx', problem: true };
        }), { images: images() });
        scopeBox.appendChild(destinationBanner(dest(), { prefix: 'di', what: 'Documents' }));
        scopeBox.appendChild(h('p', { class: 'di-scope-title' }, [h('strong', null, 'Exactly this is sent, once:')]));
        scopeBox.appendChild(h('ul', { class: 'di-scope-list', id: 'di-scope' }, lines.map(function (t) { return h('li', null, t); }).concat(
          d.hint.trim() ? [h('li', null, 'Your note: \u201c' + scopeNow().hint + '\u201d')] : [],
          [h('li', null, 'Room: ' + roomLabel(ctx, d.room))])));
        consent.checked = d.consent;
        scopeBox.appendChild(h('div', { class: 'di-consent' }, h('label', { for: 'di-consent' }, [consent, ' ', consentLabel(dest(), sf)])));
        if (d.result && d.sentKey === readKey() && !d.consent) {
          scopeBox.appendChild(h('p', { class: 'muted di-sent' }, 'Already read. Next shows the results; tick the box only to send again (one more request).'));
        }
      }
      function changed(redraw) {
        resetConsent();
        d.notice = '';
        if (redraw) { w.rerender(); return; }
        drawScope();
        w.markDirty();
        w.revalidate();
      }
      consent.addEventListener('change', function () {
        d.consent = consent.checked;
        d.nonce = consent.checked ? nonce() : '';
        d.resend = consent.checked && !!d.result && d.sentKey === readKey();
        d.notice = '';
        w.revalidate();
      });
      body.appendChild(h('div', { class: 'di-cards' }, d.files.map(function (f) { return fileCard(f, d, w, changed); })));
      body.appendChild(scopeBox);
      drawScope();
    },
    validate: function (d) {
      if (d.inspecting || d.inspectKey !== filesKey()) return { inspect: 'Opening the files\u2026' };
      if (d.inspectError) return { inspect: 'The files could not be opened' };
      const sf = scopeFiles();
      if (!sf.length) return { _: d.mode === 'local' ? 'Nothing here can be read without the Helper' : 'Nothing here can be sent' };
      const noPick = sf.filter(function (f) { return (f.kind === 'pdf' && !f.pages.length) || (f.kind === 'xlsx' && !f.sheets.length); });
      if (d.mode === 'local' && noPick.length === sf.length) return { _: 'Choose at least one page or sheet' };
      if (d.mode !== 'assistant') return {};
      const errs = scopeErrors(sf);
      if (errs.length) return { _: errs[0] };
      if (!d.consent && !(d.result && d.sentKey === readKey())) return { consent: 'Confirm exactly what is sent and where' };
      return {};
    },
  };

  // ------------------------------------------------------------ step 3: read

  function send(w) {
    const my = ++gen;
    const key = readKey();
    const body = {
      mode: data.mode, room: data.room,
      files: sendable().map(function (f) {
        const e = { name: f.name, data: f.data };
        if (f.kind === 'pdf') e.pages = f.pages.slice();
        if (f.kind === 'xlsx') e.sheets = f.sheets.slice();
        return e;
      }),
    };
    if (data.mode === 'assistant') {
      const dst = dest() || {};
      body.hint = data.hint;
      body.consent = { accepted: true, provider: dst.provider || '', model: dst.model || '', host: dst.host || '', nonce: data.nonce, scope: scopeNow() };
      resetConsent();
    }
    data.reading = true;
    data.readError = null;
    data.result = null;
    ctx.api.docImportRead(ctx.project, body).then(function (res) {
      if (my !== gen) return;
      res = res || {};
      data.reading = false;
      data.sentKey = key;
      data.result = res;
      data.devices = (res.devices || []).map(function (c) { return Object.assign({}, c, { keep: true, original: c.name }); });
      data.connections = (res.connections || []).map(function (c) { return Object.assign({}, c, { keep: connectionKeep(c), from: Object.assign({}, c.from), to: Object.assign({}, c.to) }); });
      w.rerender();
    }, function (e) {
      if (my !== gen) return;
      data.reading = false;
      data.sentKey = '';
      data.readError = e || new Error('Could not read the documents');
      const code = data.readError.code;
      if (code === 'destination_changed' || code === 'scope_changed' || code === 'disabled' || code === 'not_configured') {
        if (ctx.api.docImportStatus) {
          ctx.api.docImportStatus(ctx.project).then(function (s) {
            if (my !== gen || !s) return;
            st.assistant = s.assistant || st.assistant;
            st.capabilities = s.capabilities || st.capabilities;
            w.rerender();
          }, function () { return null; });
        }
      }
      w.rerender();
    });
  }

  const read = {
    key: 'read',
    label: 'Read',
    render: function (body, d, w) {
      const fresh = d.sentKey !== readKey() || d.resend;
      if (!d.reading && !d.readError && (d.result === null || fresh) && (d.mode === 'local' || d.consent)) send(w);
      if (d.reading) {
        body.appendChild(h('div', { class: 'di-busy', role: 'status', 'data-field': 'read' }, [
          h('span', { class: 'di-spin', 'aria-hidden': 'true' }),
          d.mode === 'assistant' ? ' Reading with ' + destinationName(dest()) + ' (one request)\u2026' : ' Reading the documents\u2026',
        ]));
        return;
      }
      if (d.readError) {
        const e = d.readError;
        const again = d.mode === 'assistant';
        body.appendChild(h('div', { class: 'di-error', role: 'alert', 'data-code': e.code || '', 'data-field': 'read' }, [
          h('p', null, 'Could not read the documents: ' + (e.message || 'unknown error')),
          again ? h('p', { class: 'muted' }, 'Nothing was retried. Sending again is a new request to ' + destinationName(dest()) + ' and needs a new confirmation.') : null,
          h('button', { type: 'button', id: 'di-retry', onclick: function () {
            d.readError = null;
            if (again) { d.notice = 'Confirm again to send another request.'; w.back(); } else { send(w); w.rerender(); }
          } }, again ? 'Confirm again\u2026' : 'Try again'),
        ]));
        return;
      }
      if (!d.result) {
        body.appendChild(h('p', { class: 'di-error', role: 'alert', 'data-field': 'read' }, 'Go back and confirm what is sent.'));
        return;
      }
      const r = d.result;
      const nd = d.devices.length;
      const nc = d.connections.length;
      body.appendChild(h('p', { class: 'di-read-ok', role: 'status', 'data-field': 'read' }, nd || nc
        ? 'Found ' + nd + (nd === 1 ? ' device' : ' devices') + ' and ' + nc + (nc === 1 ? ' connection' : ' connections') + '. Select what to add on the next step; nothing is saved yet.'
        : 'No equipment or connections were recognised.'));
      if ((r.read || []).length) body.appendChild(h('ul', { class: 'di-read muted' }, r.read.map(function (t) { return h('li', null, readLine(t)); })));
      (r.notes || []).forEach(function (n) { body.appendChild(h('p', { class: 'di-note' }, n)); });
      if ((r.unknown || []).length) body.appendChild(h('p', { class: 'di-note muted' }, 'Not recognised: ' + r.unknown.join(', ')));
    },
    validate: function (d) {
      if (d.reading) return { read: 'Reading\u2026' };
      if (d.readError) return { read: 'The documents could not be read' };
      if (!d.result) return { read: 'Nothing read yet' };
      if (!d.devices.length && !d.connections.length) return { read: 'Nothing to select; go back and pick other pages or files' };
      return {};
    },
  };

  // ------------------------------------------------------------ step 4: select

  const select = {
    key: 'select',
    label: 'Select',
    render: function (body, d, w) {
      const kinds = kindsOf(ctx);
      const ex = existingNames(ctx);
      const stSel = h('select', { id: 'di-status', name: 'status' }, STATUS_OPTIONS.map(function (o) { return h('option', { value: o[0] }, o[1]); }));
      stSel.value = d.status;
      stSel.addEventListener('change', function () { d.status = stSel.value; });
      const summary = h('p', { class: 'di-sel-sum', 'aria-live': 'polite' });
      body.appendChild(h('div', { class: 'di-sel-head' }, [
        h('p', { class: 'muted' }, 'Tick what to add and fix names. Devices that already exist are linked, not added again. Connections need both ends selected or already in the project; ones marked assumed or check start unticked.'),
        fld('Status for new items', stSel), summary,
      ]));
      const devBox = h('div', { class: 'di-grid', id: 'di-devices', role: 'group', 'aria-label': 'Devices' });
      const connBox = h('div', { class: 'di-grid', id: 'di-connections', role: 'group', 'aria-label': 'Connections' });
      function refresh() {
        summary.textContent = selectionText(selection(d.devices, d.connections, ex));
        Array.prototype.forEach.call(connBox.querySelectorAll('.di-conn'), function (row) {
          const c = d.connections[Number(row.getAttribute('data-index'))];
          const p = connectionProblem(c, d.devices, ex);
          const warn = row.querySelector('.di-warn');
          warn.textContent = c.keep === false ? '' : p;
          row.classList.toggle('di-bad', !!p && c.keep !== false);
          row.querySelector('.di-ends').textContent = endText(c);
        });
        w.revalidate();
      }
      function endText(c) {
        return c.from.device + (c.from.port ? ' \u00b7 ' + c.from.port : '') + ' \u2192 ' + c.to.device + (c.to.port ? ' \u00b7 ' + c.to.port : '');
      }
      function bulk(list, box, on) {
        list.forEach(function (x) { x.keep = on; });
        Array.prototype.forEach.call(box.querySelectorAll('input.di-keep'), function (cb) { cb.checked = on; });
        refresh();
      }
      d.devices.forEach(function (c, i) {
        const keep = h('input', { type: 'checkbox', class: 'di-keep', name: 'di-dev-' + i, 'aria-label': 'Add ' + c.name });
        keep.checked = c.keep !== false;
        keep.addEventListener('change', function () { c.keep = keep.checked; refresh(); });
        const name = h('input', { name: 'di-dev-' + i + '-name', value: c.name, required: true, 'aria-label': 'Name' });
        name.addEventListener('input', function () {
          const prev = c.name;
          c.name = name.value;
          renameEnds(d.connections, prev, name.value);
          refresh();
        });
        const kind = h('select', { name: 'di-dev-' + i + '-kind', 'aria-label': 'Kind', disabled: c.existing ? true : null }, kinds.map(function (k) { return h('option', { value: k }, k.replace(/_/g, ' ')); }));
        kind.value = kinds.indexOf(c.kind) >= 0 ? c.kind : 'other';
        kind.addEventListener('change', function () { c.kind = kind.value; });
        const model = h('input', { name: 'di-dev-' + i + '-model', value: [c.manufacturer, c.model].filter(Boolean).join(' '), 'aria-label': 'Model', disabled: c.existing ? true : null });
        model.addEventListener('input', function () { c.manufacturer = ''; c.model = model.value; });
        const count = h('input', { name: 'di-dev-' + i + '-count', type: 'number', min: '1', max: '500', step: '1', value: String(c.count || 1), 'aria-label': 'Count', disabled: c.existing ? true : null });
        count.addEventListener('input', function () { c.count = count.value; });
        const tags = [];
        if (c.existing) tags.push(h('span', { class: 'di-tag di-linked' }, 'links to existing'));
        else if (c.template) tags.push(h('span', { class: 'di-tag', title: c.template }, 'from ' + (c.template_label || c.template)));
        if (c.confidence === 'low') tags.push(h('span', { class: 'di-tag di-low', title: 'Unsure: check it' }, 'check'));
        devBox.appendChild(h('div', { class: 'di-row di-dev' + (c.confidence === 'low' ? ' di-low-row' : ''), 'data-index': String(i) }, [
          keep, name, kind, model, count,
          h('span', { class: 'di-meta' }, tags.concat([h('span', { class: 'muted di-src' }, (c.sources || []).join('; '))])),
        ]));
      });
      d.connections.forEach(function (c, i) {
        const keep = h('input', { type: 'checkbox', class: 'di-keep', name: 'di-conn-' + i, 'aria-label': 'Add connection ' + (i + 1) });
        keep.checked = c.keep !== false;
        keep.addEventListener('change', function () { c.keep = keep.checked; refresh(); });
        connBox.appendChild(h('div', { class: 'di-row di-conn', 'data-index': String(i) }, [
          keep,
          h('span', { class: 'di-ends' }, endText(c)),
          h('span', { class: 'muted' }, [c.medium || '', c.label ? ' ' + c.label : '', c.tag ? ' #' + c.tag : ''].join('')),
          h('span', { class: 'di-warn', 'aria-live': 'polite' }),
          h('span', { class: 'muted di-src' }, [
            c.assumed ? h('span', { class: 'di-tag di-low', title: c.assumed }, 'assumed') : (c.confidence === 'low' ? h('span', { class: 'di-tag di-low', title: 'Unsure: check it' }, 'check') : null),
            c.assumed || c.confidence === 'low' ? ' ' : null, c.source || '']),
        ]));
      });
      body.appendChild(h('div', { class: 'di-sec-head' }, [h('h4', null, 'Devices (' + d.devices.length + ')'),
        h('button', { type: 'button', class: 'small ghost', id: 'di-dev-all', onclick: function () { bulk(d.devices, devBox, true); } }, 'All'),
        h('button', { type: 'button', class: 'small ghost', id: 'di-dev-none', onclick: function () { bulk(d.devices, devBox, false); } }, 'None')]));
      body.appendChild(d.devices.length ? h('div', { class: 'di-grid-head', 'aria-hidden': 'true' }, ['', 'Name', 'Kind', 'Model', 'Count', ''].map(function (t) { return h('span', null, t); })) : null);
      body.appendChild(devBox);
      if (d.connections.length) {
        body.appendChild(h('div', { class: 'di-sec-head' }, [h('h4', null, 'Connections (' + d.connections.length + ')'),
          h('button', { type: 'button', class: 'small ghost', id: 'di-conn-all', onclick: function () { bulk(d.connections, connBox, true); } }, 'All'),
          h('button', { type: 'button', class: 'small ghost', id: 'di-conn-none', onclick: function () { bulk(d.connections, connBox, false); } }, 'None')]));
        body.appendChild(connBox);
      }
      refresh();
    },
    validate: function (d) {
      const e = {};
      d.devices.forEach(function (c, i) { if (c.keep !== false && !String(c.name || '').trim()) e['di-dev-' + i + '-name'] = 'Give it a name'; });
      const sel = selection(d.devices, d.connections, existingNames(ctx));
      if (!sel.add.length && !sel.connections.length) e._ = 'Select at least one new device or connection';
      return e;
    },
  };

  return openWizard(ctx, {
    key: 'doc-import',
    title: 'Import documentation',
    data: data,
    steps: [files, pages, read, select],
    reviewLabel: 'Review',
    discardText: 'Discard the files and what was read from them?',
    submitLabel: function (d) { return selectionText(selection(d.devices, d.connections, existingNames(ctx))).replace(/^Adds/, 'Add'); },
    busyLabel: 'Adding\u2026',
    review: function (d) {
      const ex = existingNames(ctx);
      const sel = selection(d.devices, d.connections, ex);
      const dropped = d.connections.filter(function (c) { return c.keep !== false && connectionProblem(c, d.devices, ex); });
      return h('div', { class: 'di-review' }, [
        h('p', null, selectionText(sel) + ' to ' + roomLabel(ctx, d.room) + (d.status ? ' as planned' : '') + '. One undo step.'),
        h('ul', { class: 'di-review-list' }, sel.add.map(function (c) {
          return h('li', null, [h('strong', null, c.name), ' \u2014 ' + ([c.manufacturer, c.model].filter(Boolean).join(' ') || c.kind) + (Number(c.count) > 1 ? ' \u00d7' + c.count : '')]);
        }).concat(sel.connections.map(function (c) {
          return h('li', null, c.from.device + (c.from.port ? ' \u00b7 ' + c.from.port : '') + ' \u2192 ' + c.to.device + (c.to.port ? ' \u00b7 ' + c.to.port : ''));
        }))),
        dropped.length ? h('p', { class: 'di-warn' }, dropped.length + (dropped.length === 1 ? ' connection is' : ' connections are') + ' left out: an end is not selected.') : null,
      ]);
    },
    submit: function (d) {
      const sel = selection(d.devices, d.connections, existingNames(ctx));
      const body = applyBody(sel);
      body.room = d.room;
      body.status = d.status;
      body.files = d.files.map(function (f) { return f.name; });
      const flush = ctx.flush ? Promise.resolve(ctx.flush()).catch(function () { return null; }) : Promise.resolve(null);
      return flush.then(function () {
        body.base_revision = store.revision;
        return ctx.api.docImportApply(ctx.project, body);
      }).then(function (res) {
        res = res || {};
        const ops = res.ops || [];
        let inverse = null;
        try { inverse = ops.length ? invertOps(store.doc, ops) : null; } catch (e) { inverse = null; }
        try { if (ops.length) store.applyRemote(ops, 'remote'); } catch (e) { /* the reload below brings the server doc */ }
        if (typeof res.revision === 'number' && store.setRevision) store.setRevision(res.revision);
        if (ctx.reload) Promise.resolve(ctx.reload()).catch(function () { return null; });
        const nd = (res.devices || []).length;
        const nc = (res.cables || []).length;
        const t = ctx.toast ? ctx.toast('Imported ' + nd + (nd === 1 ? ' device' : ' devices') + ' and ' + nc + (nc === 1 ? ' connection' : ' connections'), 'ok') : null;
        if (t && t.appendChild && inverse && inverse.length) {
          t.appendChild(h('button', { type: 'button', class: 'small di-undo', onclick: function (ev) {
            ev.stopPropagation();
            t.remove();
            if (ctx.commit(inverse, 'Undo: documentation import')) ctx.toast('Undone', 'ok');
          } }, 'Undo'));
        }
        d.applied = res;
        return res;
      }, function (e) {
        if (e && (e.status === 423 || e.code === 'locked')) throw new Error('Editing is locked; unlock the project in Settings first.');
        throw e;
      });
    },
    result: function (res) {
      const nd = res && res.devices ? res.devices.length : 0;
      const nc = res && res.cables ? res.cables.length : 0;
      const skipped = (res && res.skipped) || [];
      return { text: 'Added ' + nd + (nd === 1 ? ' device' : ' devices') + ' and ' + nc + (nc === 1 ? ' connection' : ' connections') + '.' +
        (skipped.length ? ' Left out: ' + skipped.slice(0, 5).join('; ') + (skipped.length > 5 ? '\u2026' : '') : '') };
    },
    onClose: function () {
      gen += 1;
      data.files = [];
      data.result = null;
    },
  }).then(function (v) {
    if (opts.onDone && v) opts.onDone(v);
    return v;
  });
}
