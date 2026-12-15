// LED wall utility UI (SPEC §6.13.12): the panel + grid form with a live grid / resolution preview,
// used by the Add gear dialog's "LED wall" tab and by the device page's "LED wall" tab, and the
// pixel map export (SVG always, PNG when the raster fits a browser canvas). CSS: ledwall.css (lw-).
//
//   mountWallForm(el, {doc, units, wall, name, showName, readOnly, onChange}) -> {root, result, focus, destroy}
//   mountWallEditor(el, ctx, device, {readOnly, commit, toast}) -> {root, destroy}
//   exportPixelMap(device, fmt) -> Promise

import { h, on } from './dom.js';
import * as core from './ledwall-core.js';

export { wallTemplate } from './ledwall-core.js';

let seq = 0;

function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = h('a', { href: url, download: filename, class: 'lw-dl', hidden: true });
  document.body.appendChild(a);
  a.click();
  setTimeout(function () { a.remove(); URL.revokeObjectURL(url); }, 4000);
}

function svgToPng(svg, width, height) {
  return new Promise(function (resolve, reject) {
    const img = new Image();
    img.onload = function () {
      try {
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        canvas.getContext('2d').drawImage(img, 0, 0, width, height);
        canvas.toBlob(function (b) { if (b) resolve(b); else reject(new Error('The PNG could not be created')); }, 'image/png');
      } catch (e) {
        reject(e);
      }
    };
    img.onerror = function () { reject(new Error('The pixel map could not be rendered')); };
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
  });
}

// Downloads the device's pixel map at 1 file pixel = 1 output pixel.
export function exportPixelMap(device, fmt) {
  const wall = device && device.led_wall;
  if (!wall) return Promise.reject(new Error('This device has no LED wall'));
  const svg = core.pixelMapSvg(wall, { title: device.name || device.id });
  if (fmt === 'png') {
    if (!core.pngAllowed(wall)) return Promise.reject(new Error('Too large for PNG (over ' + core.MAX_PNG_SIDE + ' px a side or 16.7 megapixels); export SVG instead'));
    const size = core.mapSize(wall);
    return svgToPng(svg, size.width, size.height).then(function (b) { download(b, core.mapFilename(device, 'png')); });
  }
  download(new Blob([svg], { type: 'image/svg+xml' }), core.mapFilename(device, 'svg'));
  return Promise.resolve();
}

function renderPreview(host, wall, units, title) {
  host.textContent = '';
  if (!wall) {
    host.appendChild(h('p', { class: 'lw-empty' }, 'Enter the panel model, its pixels and the columns \u00d7 rows to see the wall.'));
    return;
  }
  const art = h('div', { class: 'lw-art', role: 'img', 'aria-label': 'Pixel map preview' });
  art.innerHTML = core.pixelMapSvg(wall, { title: title });
  const svg = art.firstChild;
  if (svg) { svg.removeAttribute('width'); svg.removeAttribute('height'); svg.setAttribute('preserveAspectRatio', 'xMidYMid meet'); }
  host.appendChild(art);
  host.appendChild(h('dl', { class: 'lw-stats' }, core.summaryRows(wall, units).map(function (r) {
    return h('div', { class: 'lw-stat' + (r.level ? ' lw-' + r.level : ''), 'data-stat': r.key }, [h('dt', null, r.label), h('dd', null, r.value)]);
  })));
}

export function mountWallForm(el, opts) {
  opts = opts || {};
  const uid = 'lw' + (++seq);
  const offs = [];
  const form = core.wallForm(opts.wall);
  let name = opts.name || 'LED wall';
  const inputs = {};
  const errs = {};
  const ro = !!opts.readOnly;
  const root = h('div', { class: 'lw-form' });
  const preview = h('div', { class: 'lw-preview', 'aria-live': 'polite' });
  let state = core.readWall(form);

  function fieldEl(fd) {
    const id = uid + '-' + fd.key;
    const input = h('input', {
      id: id, name: fd.key, value: form[fd.key], disabled: ro || null, autocomplete: 'off',
      type: fd.type === 'text' ? 'text' : 'number', inputmode: fd.type === 'int' ? 'numeric' : (fd.type === 'num' ? 'decimal' : null),
      step: fd.type === 'int' ? 1 : (fd.type === 'num' ? 'any' : null), min: fd.type === 'text' ? null : (fd.min !== undefined ? fd.min : (fd.type === 'int' ? 1 : 0)),
      max: fd.max !== undefined ? fd.max : null, required: fd.required || null, placeholder: fd.required ? 'required' : (fd.group === 'canvas' ? '' : 'unknown'),
      'aria-describedby': id + '-err',
    });
    inputs[fd.key] = input;
    errs[fd.key] = h('span', { class: 'lw-err', id: id + '-err' });
    offs.push(on(input, 'input', function () { form[fd.key] = input.value; update(); }));
    return h('div', { class: 'lw-field', 'data-field': fd.key }, [h('label', { for: id }, fd.label + (fd.required ? ' *' : '')), input, errs[fd.key]]);
  }

  const panels = core.projectPanels(opts.doc);
  let picker = null;
  if (!ro && panels.length) {
    const mine = opts.wall && opts.wall.panel ? core.panelKey(opts.wall.panel) : null;
    picker = h('select', { id: uid + '-pick', class: 'lw-pick' }, [h('option', { value: '' }, 'New panel (enter specs below)')].concat(panels.map(function (p, i) {
      return h('option', { value: String(i), title: 'Used by ' + p.used.join(', '), selected: p.key === mine || null }, p.label);
    })));
    offs.push(on(picker, 'change', function () {
      const p = panels[parseInt(picker.value, 10)];
      if (!p) return;
      core.PANEL_FIELDS.forEach(function (fd) {
        form[fd.key] = p.panel[fd.key] === undefined ? '' : String(p.panel[fd.key]);
        inputs[fd.key].value = form[fd.key];
      });
      update();
    }));
  }

  const nameInput = opts.showName ? h('input', { id: uid + '-name', type: 'text', value: name, autocomplete: 'off', class: 'lw-name' }) : null;
  if (nameInput) offs.push(on(nameInput, 'input', function () { name = nameInput.value; update(); }));

  const panelFields = core.PANEL_FIELDS.map(fieldEl);
  const grid = core.WALL_FIELDS.filter(function (fd) { return fd.group !== 'canvas'; }).map(fieldEl);
  const canvas = core.WALL_FIELDS.filter(function (fd) { return fd.group === 'canvas'; }).map(fieldEl);
  const hasCanvas = !!(opts.wall && opts.wall.canvas);

  root.appendChild(h('div', { class: 'lw-inputs' }, [
    nameInput ? h('div', { class: 'lw-field lw-wide' }, [h('label', { for: uid + '-name' }, 'Device name'), nameInput]) : null,
    h('section', { class: 'lw-sec' }, [
      h('h4', null, 'Panel'),
      picker ? h('div', { class: 'lw-field lw-wide' }, [h('label', { for: uid + '-pick' }, 'Pick a panel used in this project'), picker]) : null,
      h('p', { class: 'lw-note' }, 'Fathom has no panel catalogue: copy the specs from the manufacturer\u2019s data sheet. Blank specs stay unknown.'),
      h('div', { class: 'lw-grid' }, panelFields),
    ]),
    h('section', { class: 'lw-sec' }, [h('h4', null, 'Wall'), h('div', { class: 'lw-grid' }, grid)]),
    h('details', { class: 'lw-sec lw-canvas', open: hasCanvas || null }, [
      h('summary', null, 'Processor canvas (optional)'),
      h('p', { class: 'lw-note' }, 'The output raster the wall sits in and the wall\u2019s top-left pixel; the pixel map uses them.'),
      h('div', { class: 'lw-grid' }, canvas),
    ]),
  ]));
  root.appendChild(preview);
  el.appendChild(root);

  function update() {
    state = core.readWall(form);
    core.PANEL_FIELDS.concat(core.WALL_FIELDS).forEach(function (fd) {
      const msg = core.readField(fd, form[fd.key]).error || (state.errors[fd.key] || '');
      const shown = msg && !(fd.required && !String(form[fd.key]).trim() && !inputs[fd.key].dataset.touched) ? msg : '';
      errs[fd.key].textContent = shown;
      inputs[fd.key].setAttribute('aria-invalid', shown ? 'true' : 'false');
    });
    renderPreview(preview, state.wall, opts.units, name);
    if (typeof opts.onChange === 'function') opts.onChange(state);
  }
  Object.keys(inputs).forEach(function (k) { offs.push(on(inputs[k], 'blur', function () { inputs[k].dataset.touched = '1'; update(); })); });
  update();

  return {
    root: root,
    // {name, wall} when valid; otherwise marks every field touched, shows the errors and returns null.
    result: function () {
      if (!state.wall) {
        Object.keys(inputs).forEach(function (k) { inputs[k].dataset.touched = '1'; });
        update();
        const bad = Object.keys(state.errors)[0];
        if (bad && inputs[bad]) inputs[bad].focus();
        return null;
      }
      return { name: (name || '').trim() || 'LED wall', wall: state.wall };
    },
    focus: function () { const t = nameInput || picker || inputs.model; if (t) setTimeout(function () { t.focus(); }, 20); },
    destroy: function () { offs.forEach(function (off) { off(); }); root.remove(); },
  };
}

// The device page's "LED wall" tab: the form in edit mode, Save, and the pixel map exports.
export function mountWallEditor(el, ctx, device, opts) {
  opts = opts || {};
  const offs = [];
  const toast = typeof opts.toast === 'function' ? opts.toast : function () {};
  const root = h('div', { class: 'lw-editor' });
  const units = ctx && ctx.store && ctx.store.doc && ctx.store.doc.settings ? ctx.store.doc.settings.units : 'metric';
  const head = h('div', { class: 'lw-actions' });
  if (core.countMismatch(device)) {
    root.appendChild(h('p', { class: 'lw-warn-box', role: 'status' }, 'Count is ' + (device.count || 1) + ' but the grid has ' + device.led_wall.columns * device.led_wall.rows +
      ' panels. ' + (opts.readOnly ? '' : 'Save to set the count from the grid.')));
  }
  root.appendChild(head);
  el.appendChild(root);
  let edited = false;
  const save = opts.readOnly ? null : h('button', { type: 'button', class: 'primary lw-save', disabled: true }, 'Save wall');
  const form = mountWallForm(root, {
    doc: ctx && ctx.store ? ctx.store.doc : null, units: units, wall: device.led_wall, name: device.name || device.id, readOnly: opts.readOnly,
    onChange: function (st) { if (save) save.disabled = !st.wall || !edited; },
  });
  edited = true;
  if (save) {
    if (core.countMismatch(device)) save.disabled = false;
    offs.push(on(save, 'click', function () {
      const r = form.result();
      if (!r) return;
      if (typeof opts.commit === 'function' && opts.commit(core.wallOps(device, r.wall), 'Edit LED wall ' + (device.name || device.id))) {
        toast('LED wall saved \u00b7 ' + r.wall.columns * r.wall.rows + ' panels', 'ok');
      }
    }));
    head.appendChild(save);
  }
  const png = core.pngAllowed(device.led_wall);
  const svgBtn = h('button', { type: 'button', class: 'lw-export', 'data-fmt': 'svg' }, 'Pixel map SVG');
  const pngBtn = h('button', { type: 'button', class: 'lw-export', 'data-fmt': 'png', disabled: png ? null : true,
    title: png ? null : 'Over ' + core.MAX_PNG_SIDE + ' px a side or 16.7 megapixels; use SVG' }, 'Pixel map PNG');
  [svgBtn, pngBtn].forEach(function (b) {
    offs.push(on(b, 'click', function () {
      exportPixelMap(device, b.getAttribute('data-fmt')).catch(function (e) { toast((e && e.message) || 'Export failed', 'err'); });
    }));
    head.appendChild(b);
  });
  head.appendChild(h('span', { class: 'lw-hint' }, 'Exports use the saved wall.'));
  return { root: root, form: form, destroy: function () { offs.forEach(function (off) { off(); }); form.destroy(); root.remove(); } };
}
