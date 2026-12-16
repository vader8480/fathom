// Device swap UI (Swap device…, SPEC FR-LIB-09): pick a new template for an existing device,
// review how every port maps (id, name, group, type), see the compatibility checks, and decide
// each connected port without a match before anything changes. The server computes the plan
// (/devices/<id>/swap/preview, fathom/swap.py); the ops go through ctx.commit, so the swap is
// one undoable step locally and one revision on the server. Opened from the inspector, the
// device page and the patch canvas menu.

import { h } from './dom.js';
import { KEEP, DROP, MATCH_LABELS, blocker, endpointText, formatValue, optionsFor, orderedRows, rowChoice, summaryChips } from './swap-core.js';

function errMsg(e) {
  if (!e) return 'unknown error';
  if (typeof e === 'string') return e;
  return e.message || (e.data && e.data.error) || String(e);
}

let cssAdded = false;
function ensureStyles() {
  if (cssAdded || typeof document === 'undefined') return;
  cssAdded = true;
  const app = document.querySelector('link[rel="stylesheet"][href*="css/app.css"]');
  const href = app ? app.getAttribute('href').replace(/app\.css.*$/, 'swap.css') : 'static/css/swap.css';
  if (document.querySelector('link[href="' + href + '"]')) return;
  document.head.appendChild(h('link', { rel: 'stylesheet', href: href }));
}

function findDevice(ctx, id) {
  const list = (ctx.store && ctx.store.doc && ctx.store.doc.devices) || [];
  for (let i = 0; i < list.length; i++) if (list[i] && list[i].id === id) return list[i];
  return null;
}

function issueList(issues) {
  if (!issues || !issues.length) return null;
  return h('ul', { class: 'sw-issues' }, issues.map(function (i) { return h('li', { class: 'sw-' + i.level, 'data-code': i.code }, i.text); }));
}

const STATUS_TEXT = { ok: 'OK', warn: 'Check', error: 'Breaks a cable', unresolved: 'Needs a decision', kept: 'Kept', removed: 'Cables deleted', dropped: 'Dropped' };

// Opens the template picker (unless opts.template is given) and then the swap preview.
// Resolves with {device, template} after a swap, false when cancelled.
export function openSwapDialog(ctx, deviceId, opts) {
  opts = opts || {};
  const dev = findDevice(ctx, deviceId);
  if (!dev) { ctx.toast('Only devices saved in the project can be swapped.', 'info'); return Promise.resolve(false); }
  if (!ctx.api) { ctx.toast('Swapping needs a server connection.', 'warn'); return Promise.resolve(false); }
  if (ctx.store && ctx.store.readOnly) { ctx.toast('Read-only: devices cannot be swapped.', 'warn'); return Promise.resolve(false); }
  ensureStyles();
  const pick = function () {
    if (typeof ctx.pickTemplate !== 'function') return Promise.resolve(null);
    return Promise.resolve(ctx.pickTemplate({ discipline: opts.discipline || '', title: 'Swap ' + dev.name + ' to\u2026', ok: 'Use this preset' }));
  };
  const first = opts.template ? Promise.resolve({ id: opts.template }) : pick();
  return first.then(function (t) {
    if (!t) return false;
    if (!t.id) { ctx.toast('Swap to a library template or an unedited preset; an edited preset has no template to keep in sync.', 'info'); return false; }
    return previewDialog(ctx, dev, t.id, pick);
  });
}

function previewDialog(ctx, dev, templateId, pick) {
  const state = { template: templateId, choices: {}, rename: false, plan: null, only: true, busy: false, seq: 0 };
  const body = h('div', { class: 'sw' });
  const head = h('div', { class: 'sw-head' });
  const status = h('div', { class: 'sw-status muted', role: 'status', 'aria-live': 'polite' }, 'Preparing the preview\u2026');
  const callout = h('div', { class: 'sw-callout', role: 'alert', hidden: true });
  const chips = h('div', { class: 'sw-chips' });
  const tableWrap = h('div', { class: 'sw-table-wrap' });
  const tail = h('div', { class: 'sw-tail' });
  [head, status, callout, chips, tableWrap, tail].forEach(function (x) { body.appendChild(x); });
  let dlg = null;
  let swapBtn = null;

  function setBusy(on, text) {
    state.busy = on;
    status.hidden = !text;
    status.textContent = text || '';
    if (swapBtn) swapBtn.disabled = on || !(state.plan && state.plan.applicable);
  }

  function preview() {
    const seq = ++state.seq;
    setBusy(true, state.plan ? 'Updating the preview\u2026' : 'Preparing the preview\u2026');
    const flush = ctx.flush ? ctx.flush() : Promise.resolve();
    return Promise.resolve(flush).catch(function () { return null; }).then(function () {
      return ctx.api.swapPreview(ctx.project, dev.id, { template: state.template, ports: state.choices, rename: state.rename });
    }).then(function (plan) {
      if (seq !== state.seq) return null;
      state.plan = plan;
      render();
      setBusy(false, blocker(plan));
      return plan;
    }, function (e) {
      if (seq !== state.seq) return null;
      setBusy(false, 'Preview failed: ' + errMsg(e));
      return null;
    });
  }

  function choose(port, value) {
    if (value) state.choices[port] = value; else delete state.choices[port];
    preview();
  }

  function renderHead(plan) {
    head.textContent = '';
    const oldT = plan && plan.old_template;
    const newT = plan ? plan.template : { id: state.template };
    const oldText = oldT ? ((oldT.manufacturer ? oldT.manufacturer + ' ' : '') + (oldT.model || oldT.name || oldT.id)) : ((dev.manufacturer ? dev.manufacturer + ' ' : '') + (dev.model || dev.kind || 'no template'));
    const newText = (newT.manufacturer ? newT.manufacturer + ' ' : '') + (newT.model || newT.name || newT.id);
    head.appendChild(h('div', { class: 'sw-route' }, [
      h('div', { class: 'sw-side' }, [h('span', { class: 'sw-lbl' }, 'From'), h('b', { class: 'sw-from' }, oldText), h('span', { class: 'muted sw-sub' }, oldT ? oldT.ports + ' ports' : (dev.ports || []).length + ' ports')]),
      h('span', { class: 'sw-arrow', 'aria-hidden': 'true' }, '\u2192'),
      h('div', { class: 'sw-side' }, [h('span', { class: 'sw-lbl' }, 'To'), h('b', { class: 'sw-to' }, newText), h('span', { class: 'muted sw-sub' }, newT.ports !== undefined ? newT.ports + ' ports' : '')]),
      h('button', { type: 'button', class: 'small sw-change', onclick: function () {
        pick().then(function (t) {
          if (!t) return;
          if (!t.id) { ctx.toast('Pick a library template or an unedited preset.', 'info'); return; }
          state.template = t.id;
          state.choices = {};
          state.plan = null;
          render();
          preview();
        });
      } }, 'Change template\u2026'),
    ]));
    const tName = plan && (plan.template.name || plan.template.model);
    if (tName && tName !== dev.name) {
      const id = 'sw-rename';
      head.appendChild(h('label', { class: 'chip sw-rename' + (state.rename ? ' on' : ''), for: id }, [
        h('input', { type: 'checkbox', id: id, checked: state.rename, onchange: function (e) { state.rename = e.target.checked; preview(); } }),
        'Rename to \u201c' + tName + '\u201d',
      ]));
    }
    head.appendChild(h('p', { class: 'muted sw-explain' }, dev.name + ' keeps its id, name, room, rack spot, inventory, short code, notes and network settings. Each port moves to the new port with the same id, else the same name, else the same group and number, else the same signal type; labels and cables follow it.'));
  }

  function select(plan, row) {
    const sel = h('select', { class: 'sw-pick', 'aria-label': 'New port for ' + row.name, 'data-port': row.port });
    const groups = {};
    optionsFor(plan, row).forEach(function (o) {
      const opt = h('option', { value: o.value, selected: o.value === rowChoice(row) ? true : null }, o.label);
      if (!o.group) { sel.appendChild(opt); return; }
      if (!groups[o.group]) { groups[o.group] = h('optgroup', { label: o.group }); sel.appendChild(groups[o.group]); }
      groups[o.group].appendChild(opt);
    });
    sel.value = rowChoice(row);
    sel.addEventListener('change', function () { choose(row.port, sel.value); });
    return sel;
  }

  function quick(row) {
    if (row.status !== 'unresolved' && row.status !== 'error') return null;
    return h('div', { class: 'sw-quick' }, [
      h('button', { type: 'button', class: 'small', 'data-quick': 'keep', onclick: function () { choose(row.port, KEEP); } }, 'Keep old port'),
      h('button', { type: 'button', class: 'small danger', 'data-quick': 'drop', onclick: function () { choose(row.port, DROP); } }, 'Drop with cables'),
    ]);
  }

  function renderTable(plan) {
    tableWrap.textContent = '';
    const rows = orderedRows(plan, state.only);
    const table = h('table', { class: 'sw-table' });
    table.appendChild(h('thead', null, h('tr', null, ['Current port', 'Connections', 'New port', 'Check'].map(function (t) { return h('th', { scope: 'col' }, t); }))));
    const tbody = h('tbody');
    if (!rows.length) tbody.appendChild(h('tr', null, h('td', { colspan: 4, class: 'muted sw-none' }, 'No port has cables, labels or notes; show all ports to review the mapping.')));
    rows.forEach(function (r) {
      const conns = (r.cables || []).map(function (c) { return h('li', null, endpointText(c)); })
        .concat((r.scene_cables || []).map(function (s) { return h('li', { class: 'muted' }, 'scene ' + s.scene_name + ': ' + s.cable); }))
        .concat((r.refs || []).map(function (x) { return h('li', { class: 'muted' }, x.text); }));
      tbody.appendChild(h('tr', { class: 'sw-row sw-st-' + r.status, 'data-port': r.port, 'data-status': r.status }, [
        h('th', { scope: 'row', class: 'sw-old', 'data-label': 'Current port' }, [
          h('div', { class: 'sw-pname' }, r.name),
          r.label ? h('div', { class: 'sw-plabel' }, '\u201c' + r.label + '\u201d') : null,
          h('div', { class: 'muted sw-pmeta' }, [r.medium, r.dir].filter(Boolean).join(' \u00b7 ')),
        ]),
        h('td', { class: 'sw-conns', 'data-label': 'Connections' }, conns.length ? h('ul', null, conns) : h('span', { class: 'muted' }, '\u2014')),
        h('td', { class: 'sw-new', 'data-label': 'New port' }, [select(plan, r), quick(r)]),
        h('td', { class: 'sw-check', 'data-label': 'Check' }, [
          h('span', { class: 'pill sw-pill sw-pill-' + r.status }, STATUS_TEXT[r.status] || r.status),
          r.match && r.action === 'map' ? h('span', { class: 'muted sw-match' }, ' ' + (MATCH_LABELS[r.match] || r.match)) : null,
          issueList(r.issues),
        ]),
      ]));
    });
    table.appendChild(tbody);
    tableWrap.appendChild(table);
  }

  function renderTail(plan) {
    tail.textContent = '';
    const changes = (plan.changes || []).map(function (c) { return h('li', null, [h('b', null, c.label + ': '), formatValue(c.from) + ' \u2192 ' + formatValue(c.to)]); });
    tail.appendChild(h('div', { class: 'sw-cols' }, [
      h('div', { class: 'sw-col' }, [h('h3', null, 'Changes'), changes.length ? h('ul', { class: 'sw-changes' }, changes) : h('p', { class: 'muted' }, 'Only the ports are re-applied.')]),
      h('div', { class: 'sw-col' }, [h('h3', null, 'Kept'), h('p', { class: 'sw-kept' }, (plan.kept || []).join(', ') || 'nothing to keep')]),
    ]));
    if ((plan.warnings || []).length) tail.appendChild(h('ul', { class: 'sw-warnings' }, plan.warnings.map(function (w) { return h('li', null, w); })));
    if (Object.keys(state.choices).length) tail.appendChild(h('button', { type: 'button', class: 'small ghost sw-reset', onclick: function () { state.choices = {}; preview(); } }, 'Reset my choices'));
  }

  function render() {
    const plan = state.plan;
    renderHead(plan);
    chips.textContent = '';
    tableWrap.textContent = '';
    tail.textContent = '';
    callout.hidden = true;
    if (!plan) return;
    const c = plan.counts || {};
    if (c.unresolved || c.errors) {
      callout.hidden = false;
      callout.textContent = '';
      callout.appendChild(h('b', null, 'Connections need a decision. '));
      callout.appendChild(document.createTextNode('Nothing is removed unless you choose it: pick a new port, keep the old port on the device, or drop the port and its cables.'));
    }
    const row = h('div', { class: 'row sw-chip-row' }, summaryChips(plan).map(function (x) { return h('span', { class: 'chip sw-chip' + (x.tone ? ' sw-tone-' + x.tone : ''), 'data-chip': x.key }, x.text); }));
    const all = (plan.rows || []).length;
    row.appendChild(h('span', { class: 'grow' }));
    row.appendChild(h('label', { class: 'chip sw-toggle' + (state.only ? ' on' : '') }, [
      h('input', { type: 'checkbox', checked: state.only, onchange: function (e) { state.only = e.target.checked; render(); } }),
      'Only connected or labelled ports (' + orderedRows(plan, true).length + ' of ' + all + ')',
    ]));
    chips.appendChild(row);
    renderTable(plan);
    renderTail(plan);
  }

  function apply() {
    if (state.busy || !state.plan || !state.plan.applicable) return;
    let p = Promise.resolve(state.plan);
    if (ctx.store && ctx.store.revision && state.plan.revision && ctx.store.revision !== state.plan.revision) p = preview();
    p.then(function (fresh) {
      if (!fresh || !fresh.applicable) return;
      const label = fresh.summary;
      if (!ctx.commit(fresh.ops, label)) return;
      ctx.toast(label + '. Undo with Cmd/Ctrl+Z.', 'ok');
      if (dlg) dlg.close({ device: dev.id, template: fresh.template.id });
      if (ctx.select) ctx.select({ type: 'device', id: dev.id, device: dev.id });
    });
  }

  renderHead(null);
  return ctx.openDialog({
    title: 'Swap ' + dev.name,
    wide: true,
    body: body,
    buttons: [{ label: 'Cancel', value: null }, { label: 'Swap device', value: 'swap', primary: true }],
    onOpen: function (d) {
      dlg = d;
      d.box.classList.add('sw-dialog');
      const btns = d.box.querySelectorAll('footer button');
      swapBtn = btns[btns.length - 1];
      if (swapBtn) {
        const clone = swapBtn.cloneNode(true);
        swapBtn.replaceWith(clone);
        swapBtn = clone;
        swapBtn.disabled = true;
        swapBtn.setAttribute('data-action', 'swap');
        swapBtn.addEventListener('click', apply);
      }
      preview();
    },
  }).then(function (v) { return v && typeof v === 'object' ? v : false; });
}
