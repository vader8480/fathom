// Scan screen, quick actions and the labels dialog of the asset inventory page
// (SPEC §6.18 Scan and labels, FR-AIM-90, 91). Phones scan the QR label with
// their camera app, which opens /t/<code> → #/scan/<id>; in the app a code
// comes from a handheld scanner (it types the code and Enter), from the camera
// where the browser has BarcodeDetector, or from the keyboard. The page's
// shared pieces come in as `ui` from assets-app.js.
import { h, on } from './dom.js';
import {
  buildHash, codeFromScan, labelsUrl, quickActions, statusOf, LABEL_PREFS_KEY, RECENT_PEOPLE_KEY, addRecent, qty,
} from './assets-core.js';

function list(v) { return Array.isArray(v) ? v : []; }

function readJson(key, fallback) {
  try { const v = JSON.parse(window.localStorage.getItem(key) || 'null'); return v == null ? fallback : v; } catch (e) { return fallback; }
}

function writeJson(key, v) {
  try { window.localStorage.setItem(key, JSON.stringify(v)); } catch (e) { /* private mode */ }
}

// A "Use the camera" button and its video where the browser has BarcodeDetector (else button and video are
// null). o: {id, onCode(rawText), busy(), onError(text), errMsg}. The same code is ignored for 2 s so a
// label held in view is read once.
export function cameraReader(o) {
  const has = typeof window.BarcodeDetector === 'function' && !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  if (!has) return { button: null, video: null, stop: function () {} };
  const video = h('video', { class: 'as-scan-video', id: o.id + '-video', muted: true, playsinline: true, hidden: true });
  let stream = null;
  let timer = 0;
  let last = '';
  let lastAt = 0;
  function stop() {
    if (timer) { clearInterval(timer); timer = 0; }
    if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }
    video.hidden = true;
  }
  const button = h('button', { type: 'button', id: o.id + '-camera', class: 'as-big', onclick: function () {
    if (stream) { stop(); return; }
    let detector;
    try { detector = new window.BarcodeDetector({ formats: ['qr_code', 'code_128'] }); } catch (e) { o.onError('This browser cannot read barcodes.'); return; }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false }).then(function (s) {
      stream = s;
      video.srcObject = s;
      video.hidden = false;
      return video.play();
    }).then(function () {
      timer = setInterval(function () {
        if (o.busy() || !stream) return;
        detector.detect(video).then(function (codes) {
          if (!codes || !codes.length) return;
          const text = codes[0].rawValue;
          if (text === last && Date.now() - lastAt < 2000) return;
          last = text;
          lastAt = Date.now();
          o.onCode(text);
        }, function () { /* next frame */ });
      }, 300);
    }, function (e) { stop(); o.onError('The camera did not start: ' + o.errMsg(e)); });
  } }, 'Use the camera');
  return { button: button, video: video, stop: stop };
}

export function viewScan(main, r, ui) {
  if (r.id) return r.id.indexOf('sk-') === 0 ? stockCard(main, r.id, ui) : itemCard(main, r.id, ui);
  const input = h('input', {
    type: 'text', id: 'as-scan-input', class: 'as-scan-input', autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false',
    enterkeyhint: 'go', placeholder: 'Scan or type a tag, serial or SKU', 'aria-label': 'Tag, serial or SKU',
  });
  const msg = h('p', { class: 'as-scan-msg', id: 'as-scan-msg', role: 'status', 'aria-live': 'polite' });
  let busy = false;
  const cam = cameraReader({
    id: 'as-scan', onCode: function (text) { go(text); },
    busy: function () { return busy; },
    onError: function (text) { msg.textContent = text; msg.className = 'as-scan-msg err'; },
    errMsg: ui.errMsg,
  });
  const camera = cam.button;
  const video = cam.video;
  const stop = cam.stop;
  ui.S.view = { destroy: stop };
  function go(text) {
    const code = codeFromScan(text);
    if (!code || busy) return;
    busy = true;
    msg.textContent = 'Looking up ' + code + '\u2026';
    msg.className = 'as-scan-msg';
    ui.S.api.resolveCode(code).then(function (hit) {
      stop();
      ui.navigate({ view: 'scan', id: hit.id });
    }, function (e) {
      busy = false;
      msg.textContent = e && e.status === 404 ? 'Nothing has the code \u201C' + code + '\u201D.' : ui.errMsg(e);
      msg.className = 'as-scan-msg err';
      input.select();
    });
  }
  ui.S.offs.push(on(input, 'keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); go(input.value); } }));
  main.appendChild(ui.head('Scan', null, null));
  main.appendChild(h('section', { class: 'as-card as-scan' }, [
    input,
    h('button', { type: 'button', id: 'as-scan-go', class: 'as-big primary', onclick: function () { go(input.value); } }, 'Find'),
    camera, video, msg,
    h('p', { class: 'as-muted as-scan-hint' }, camera
      ? 'Point the camera at a QR or Code 128 label, use a handheld scanner, or type the code.'
      : 'On a phone, scan the QR label with the Camera app: it opens the item here. A handheld scanner or the keyboard works too.'),
  ]));
  if (r.query.code) {
    input.value = r.query.code;
    msg.textContent = 'Nothing has the code \u201C' + r.query.code + '\u201D.';
    msg.className = 'as-scan-msg err';
  }
  setTimeout(function () { input.focus(); }, 30);
  return null;
}

function scanAgain() {
  return h('a', { class: 'as-btn as-big', id: 'as-scan-next', href: buildHash({ view: 'scan' }) }, 'Scan another');
}

function itemCard(main, id, ui) {
  return ui.S.api.shelfItem(id).then(function (it) {
    const today = ui.S.dash && (ui.S.dash.overdue_before || ui.S.dash.today);
    const st = statusOf(it, ui.S.labels.lifecycle, today);
    const reload = function () { ui.onHash(); };
    const acts = quickActions(it, ui.S.caps);
    const sheet = h('div', { class: 'as-qa-sheet', id: 'as-qa-people', hidden: true });
    const buttons = h('div', { class: 'as-qa' });
    function checkoutTo(person) {
      return ui.S.api.checkoutShelfItem(it.id, { person: person.id }).catch(function (e) {
        if (e && e.code === 'double_booked' && window.confirm(ui.errMsg(e) + '\n\nCheck it out anyway?')) return ui.S.api.checkoutShelfItem(it.id, { person: person.id, force: true });
        throw e;
      }).then(function (out) {
        writeJson(RECENT_PEOPLE_KEY, addRecent(readJson(RECENT_PEOPLE_KEY, []), person));
        const a = (out && out.assignment) || {};
        ui.toast('Checked out to ' + (a.to || person.name) + (a.due ? ', due ' + a.due : ''), 'ok');
        reload();
      }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
    }
    if (acts.indexOf('checkout') >= 0) {
      buttons.appendChild(h('button', { type: 'button', class: 'as-big primary', id: 'as-qa-checkout', onclick: function () {
        sheet.hidden = !sheet.hidden;
        if (!sheet.hidden) { const f = sheet.querySelector('button'); if (f) f.focus(); }
      } }, 'Check out'));
      const me = ui.S.dash && ui.S.dash.me;
      if (me) sheet.appendChild(h('button', { type: 'button', class: 'as-big', id: 'as-qa-me', onclick: function () { checkoutTo(me); } }, 'To me (' + me.name + ')'));
      list(readJson(RECENT_PEOPLE_KEY, [])).forEach(function (p) {
        if (!p || !p.id || (me && p.id === me.id)) return;
        sheet.appendChild(h('button', { type: 'button', class: 'as-big', 'data-person': p.id, onclick: function () { checkoutTo(p); } }, p.name));
      });
      sheet.appendChild(h('button', { type: 'button', class: 'as-big ghost', id: 'as-qa-other', onclick: function () { ui.checkoutDialog(it, reload); } }, 'Someone else\u2026'));
      buttons.appendChild(sheet);
    }
    if (acts.indexOf('checkin') >= 0 && it.is_kit) {
      buttons.appendChild(h('button', { type: 'button', class: 'as-big primary', id: 'as-qa-checkin', onclick: function () { ui.checkinDialog(it, reload); } }, 'Check in the kit\u2026'));
    } else if (acts.indexOf('checkin') >= 0) {
      buttons.appendChild(h('button', { type: 'button', class: 'as-big primary', id: 'as-qa-checkin', onclick: function () {
        ui.S.api.checkinShelfItem(it.id, {}).then(function () { ui.toast('Checked in', 'ok'); reload(); }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
      } }, 'Check in'));
      if (!it.is_kit) buttons.appendChild(h('button', { type: 'button', class: 'as-big', id: 'as-qa-checkin-damaged', onclick: function () { ui.checkinDialog(it, reload); } }, 'Check in damaged\u2026'));
    }
    if (acts.indexOf('damage') >= 0) buttons.appendChild(h('button', { type: 'button', class: 'as-big', id: 'as-qa-damage', onclick: function () { ui.damageDialog(it, reload); } }, 'Report damage'));
    const photo = it.photo ? h('img', { class: 'as-qa-photo', alt: '', src: ui.S.api.inventoryFileUrl(it.photo, 'photo') }) : null;
    const a = it.assignment || {};
    main.appendChild(h('section', { class: 'as-card as-qa-card', id: 'as-qa', 'data-item': it.id }, [
      photo,
      h('div', { class: 'as-qa-text' }, [
        h('div', { class: 'as-tag' }, it.asset_tag || it.id),
        h('h1', { class: 'as-title' }, it.name || ''),
        h('p', null, [h('span', { class: 'as-chip ' + st.tone, id: 'as-qa-status' }, st.text)]),
        a.to ? h('p', { class: 'as-muted' }, 'With ' + a.to + (a.due ? ', due ' + a.due : '')) : null,
        it.location ? h('p', { class: 'as-muted' }, ui.S.labels.location[it.location] || it.location) : null,
        it.kit_of ? h('p', { class: 'as-muted', id: 'as-qa-kit' }, ['Part of kit ', h('a', { href: buildHash({ view: 'assets', id: it.kit_of.id, tab: 'contents' }) },
          it.kit_of.asset_tag || it.kit_of.name), it.kit_of.out ? ' (out with the kit)' : '']) : null,
      ]),
    ]));
    main.appendChild(buttons);
    if (!acts.length) main.appendChild(h('p', { class: 'as-muted' }, ui.can('circulate') ? 'Nothing to do with this asset right now.' : 'You can look this asset up but not check it out.'));
    main.appendChild(h('div', { class: 'as-qa-foot' }, [scanAgain(), h('a', { class: 'as-btn as-big', id: 'as-qa-open', href: buildHash({ view: 'assets', id: it.id }) }, 'Open the asset')]));
  }, function (e) { return notFound(main, e); });
}

function stockCard(main, id, ui) {
  return ui.S.api.stockItem(id).then(function (s) {
    main.appendChild(h('section', { class: 'as-card as-qa-card', id: 'as-qa', 'data-stock': s.id }, [h('div', { class: 'as-qa-text' }, [
      h('div', { class: 'as-tag' }, s.sku),
      h('h1', { class: 'as-title' }, s.description),
      h('p', null, h('span', { class: 'as-chip ' + (s.low ? 'warn' : 'ok'), id: 'as-qa-status' }, qty(s.on_hand, s.uom) + ' on hand' + (s.low ? ' \u00B7 low' : ''))),
    ])]));
    main.appendChild(h('div', { class: 'as-qa-foot' }, [
      h('a', { class: 'as-btn as-big primary', id: 'as-qa-open', href: buildHash({ view: 'stock', id: s.id }) }, ui.can('edit') ? 'Receive, issue or count' : 'Open the stock item'),
      scanAgain(),
    ]));
  }, function (e) { return notFound(main, e); });
}

function notFound(main, e) {
  if (!(e && e.status === 404)) throw e;
  main.appendChild(h('div', { class: 'as-card' }, [h('h1', { class: 'as-title' }, 'Not found'), h('p', null, 'It may have been deleted.'), scanAgain()]));
  return null;
}

// Labels for assets (`items`) and stock items (`stock`): preset, Code 128, an
// extra line and, on sheets, how many positions to skip. Settings persist in
// fathom.ui.assets.labels.
export function labelsDialog(items, stock, ui) {
  const prefs = readJson(LABEL_PREFS_KEY, {}) || {};
  const preset = h('select', { id: 'as-lbl-preset' });
  const bars = h('input', { type: 'checkbox', id: 'as-lbl-code128', checked: !!prefs.code128 });
  const extra = h('input', { type: 'text', id: 'as-lbl-extra', autocomplete: 'off', maxlength: 60, value: prefs.extra || '', placeholder: 'e.g. Property of …' });
  const skip = h('input', { type: 'number', id: 'as-lbl-skip', min: 0, value: 0, inputmode: 'numeric' });
  const skipField = ui.field('Skip positions', skip, 'Used labels at the start of the first sheet.');
  const format = ui.select([{ value: 'pdf', label: 'PDF (print at 100 %)' }, { value: 'zip', label: 'SVG files for the Brady app (ZIP)' }, { value: 'csv', label: 'CSV for label software' }],
    prefs.format || 'pdf', { id: 'as-lbl-format' });
  let presets = [];
  function sync() {
    const p = presets.filter(function (x) { return x.id === preset.value; })[0];
    skipField.hidden = !(p && p.sheet) || format.value !== 'pdf';
  }
  ui.S.api.shelfLabelPresets().then(function (res) {
    presets = list(res.presets);
    presets.forEach(function (p) { preset.appendChild(h('option', { value: p.id }, p.label)); });
    preset.value = presets.some(function (p) { return p.id === prefs.preset; }) ? prefs.preset : res.default;
    sync();
  }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
  preset.addEventListener('change', sync);
  format.addEventListener('change', sync);
  const n = items.length + stock.length;
  ui.dialog({
    title: 'Print ' + n + ' ' + (n === 1 ? 'label' : 'labels'), id: 'as-lbl-dlg',
    body: h('div', { class: 'as-form' }, [ui.field('Label stock', preset), ui.field('Format', format), ui.field('Extra line', extra),
      skipField, h('label', { class: 'as-toggle' }, [bars, h('span', null, 'Add a Code 128 barcode where it fits (for handheld scanners)')])]),
    buttons: [{ label: 'Cancel' }, { label: 'Download', primary: true, act: 'labels', run: function () {
      const o = { items: items, stock: stock, preset: preset.value, format: format.value, code128: bars.checked, extra: extra.value, skip: skipField.hidden ? 0 : skip.value };
      writeJson(LABEL_PREFS_KEY, { preset: o.preset, format: o.format, code128: o.code128, extra: o.extra });
      const href = ui.S.api.rawUrl(labelsUrl(o));
      const link = h('a', { href: href, target: '_blank', rel: 'noopener', id: 'as-lbl-link' });
      document.body.appendChild(link);
      link.click();
      setTimeout(function () { link.remove(); }, 1000);
      return null;
    } }],
  });
}
