// Audits (SPEC §6.18, FR-AIM-60..63): the audit list with Start, and the session screen (scan, progress,
// expected / unexpected / unknown, Complete). `ui` is assets-app's shared helper bag (stockUi()).
import { h, on } from './dom.js';
import { createTable } from './datatable.js';
import { buildHash, codeFromScan, auditProgress, auditCompleteBody, AUDIT_RESULTS } from './assets-core.js';
import { cameraReader } from './assets-scan.js';

function list(v) { return Array.isArray(v) ? v : []; }
function day(iso) { return String(iso || '').slice(0, 10); }

const STATES = { open: { text: 'Open', tone: 'out' }, completed: { text: 'Completed', tone: 'ok' }, cancelled: { text: 'Cancelled', tone: 'muted' } };
const ROW_STATUS = {
  found: { text: 'Found', tone: 'ok' }, out: { text: 'Out', tone: 'out' }, not_found: { text: 'Not found yet', tone: 'warn' },
  marked_missing: { text: 'Marked missing', tone: 'warn' },
};

export function viewAudits(main, r, ui) {
  if (r.id) return session(main, r.id, ui);
  const S = ui.S;
  main.appendChild(ui.head('Audits', 'Walk a location with a scanner and check what is really there.', null));
  if (ui.can('edit')) {
    const loc = ui.select(ui.blank('Choose a location').concat(ui.locationOptions()), '', { id: 'as-au-loc' });
    const kids = h('input', { type: 'checkbox', id: 'as-au-children', checked: true });
    const go = h('button', { type: 'button', id: 'as-au-start', class: 'primary' }, 'Start audit');
    S.offs.push(on(go, 'click', function () {
      if (!loc.value) { ui.toast('Choose the location to audit', 'err'); return; }
      go.disabled = true;
      S.api.startAudit({ location: loc.value, include_children: kids.checked }).then(function (v) {
        ui.navigate({ view: 'audits', id: v.audit.id });
      }, function (e) {
        go.disabled = false;
        if (e && e.code === 'audit_open' && e.details && e.details.audit) { ui.toast('That location already has an open audit', 'err'); ui.navigate({ view: 'audits', id: e.details.audit }); return; }
        ui.toast(ui.errMsg(e), 'err');
      });
    }));
    main.appendChild(h('section', { class: 'as-card', id: 'as-au-new' }, [
      h('h2', { class: 'as-h2' }, 'Start an audit'),
      h('div', { class: 'as-kit-addrow' }, [ui.field('Location', loc), h('label', { class: 'as-toggle' }, [kids, h('span', null, 'Include the locations inside it')]), go]),
    ]));
  }
  return S.api.audits().then(function (res) {
    const host = h('div');
    main.appendChild(host);
    S.view = createTable(host, {
      key: 'as-audits', scope: 'org', caption: 'Audits', rows: list(res.audits), noun: { one: 'audit', many: 'audits' }, ids: { table: 'as-audits' },
      rowAttrs: function (a) { return { 'data-audit': a.id }; }, empty: 'No audits yet.',
      columns: [
        { key: 'location', header: 'Location', value: function (a) { return a.location_name; },
          cell: function (a) { return h('a', { class: 'as-name', href: buildHash({ view: 'audits', id: a.id }) }, a.location_name + (a.include_children ? '' : ' (this location only)')); } },
        { key: 'state', header: 'State', filterable: true, value: function (a) { return (STATES[a.state] || {}).text || a.state; },
          cell: function (a) { const st = STATES[a.state] || { text: a.state, tone: 'muted' }; return h('span', { class: 'as-chip ' + st.tone }, st.text); } },
        { key: 'progress', header: 'Progress', value: function (a) { return auditProgress(a.counts); } },
        { key: 'started', header: 'Started', value: function (a) { return day(a.started); } },
        { key: 'started_by', header: 'By', value: function (a) { return a.started_by; } },
        { key: 'completed', header: 'Closed', value: function (a) { return day(a.completed); } },
      ],
      onRow: function (a) { ui.navigate({ view: 'audits', id: a.id }); },
    });
  });
}

function session(main, id, ui) {
  const S = ui.S;
  return S.api.audit(id).then(function (first) {
    let v = first;
    const open = v.audit.state === 'open';
    const scanning = open && ui.can('edit');
    main.appendChild(h('a', { class: 'as-back', href: buildHash({ view: 'audits' }) }, '\u2039 Audits'));
    const st = STATES[v.audit.state] || { text: v.audit.state, tone: 'muted' };
    main.appendChild(ui.head('Audit: ' + v.audit.location_name, null, null));
    const progress = h('p', { class: 'as-au-progress', id: 'as-au-progress', 'aria-live': 'polite' });
    main.appendChild(h('p', { class: 'as-sub' }, [h('span', { class: 'as-chip ' + st.tone, id: 'as-au-state' }, st.text), ' ',
      'Started ' + day(v.audit.started) + (v.audit.started_by ? ' by ' + v.audit.started_by : '') +
      (v.audit.completed ? ' \u00B7 ' + st.text.toLowerCase() + ' ' + day(v.audit.completed) : '')]));
    main.appendChild(progress);
    const body = h('div', { class: 'as-au-body' });
    let busy = false;
    let stopCam = function () {};
    if (scanning) {
      const input = h('input', { type: 'text', id: 'as-au-scan', class: 'as-scan-input', autocomplete: 'off', autocapitalize: 'characters',
        spellcheck: 'false', enterkeyhint: 'go', placeholder: 'Scan or type a tag', 'aria-label': 'Asset tag' });
      const last = h('p', { class: 'as-scan-msg', id: 'as-au-last', role: 'status', 'aria-live': 'assertive' });
      function go(text) {
        const code = codeFromScan(text);
        if (!code || busy) return;
        busy = true;
        S.api.auditScan(id, code).then(function (res) {
          busy = false;
          v = res;
          const r = AUDIT_RESULTS[res.scan.result] || { text: res.scan.result, tone: 'muted' };
          const what = res.scans[0] && res.scans[0].name ? (res.scans[0].asset_tag || '') + ' ' + res.scans[0].name : code;
          last.textContent = r.text + ': ' + what.trim();
          last.className = 'as-scan-msg as-au-' + r.tone;
          last.setAttribute('data-result', res.scan.result);
          input.value = '';
          render();
        }, function (e) { busy = false; last.textContent = ui.errMsg(e); last.className = 'as-scan-msg err'; input.select(); });
      }
      S.offs.push(on(input, 'keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); go(input.value); } }));
      const cam = cameraReader({ id: 'as-au', onCode: go, busy: function () { return busy; }, errMsg: ui.errMsg,
        onError: function (t) { last.textContent = t; last.className = 'as-scan-msg err'; } });
      stopCam = cam.stop;
      main.appendChild(h('section', { class: 'as-card as-scan', id: 'as-au-scanner' }, [
        input, h('button', { type: 'button', id: 'as-au-go', class: 'as-big primary', onclick: function () { go(input.value); } }, 'Record'),
        cam.button, cam.video, last,
      ]));
      setTimeout(function () { input.focus(); }, 30);
    }
    main.appendChild(body);
    if (scanning) {
      main.appendChild(h('div', { class: 'as-imp-actions as-au-actions' }, [
        h('button', { type: 'button', id: 'as-au-complete', class: 'primary', onclick: function () { completeDialog(id, v, ui); } }, 'Complete audit'),
        h('button', { type: 'button', id: 'as-au-cancel', class: 'ghost danger', onclick: function () {
          if (!window.confirm('Cancel this audit? Nothing is changed; the scans are kept.')) return;
          S.api.cancelAudit(id).then(function () { ui.toast('Audit cancelled', 'ok'); ui.onHash(); }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
        } }, 'Cancel audit'),
      ]));
    }
    const tables = [];
    S.view = { destroy: function () { stopCam(); tables.forEach(function (t) { if (t && t.destroy) t.destroy(); }); } };
    function render() {
      progress.textContent = auditProgress(v.audit.counts);
      tables.splice(0).forEach(function (t) { if (t && t.destroy) t.destroy(); });
      body.innerHTML = '';
      const eh = h('div');
      body.appendChild(h('h2', { class: 'as-h2' }, 'Expected here'));
      body.appendChild(eh);
      tables.push(createTable(eh, {
        key: 'as-au-expected', scope: 'org', caption: 'Expected', persist: false, rows: v.expected, noun: { one: 'asset', many: 'assets' },
        ids: { table: 'as-au-expected' }, rowAttrs: function (x) { return { 'data-item': x.id, 'data-status': x.status }; },
        empty: 'Nothing was expected at this location.',
        columns: [
          { key: 'asset_tag', header: 'Tag', width: 110, value: function (x) { return x.asset_tag; } },
          { key: 'name', header: 'Name', value: function (x) { return x.name; },
            cell: function (x) { return h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: x.id }) }, x.name || '(unnamed)'); } },
          { key: 'status', header: 'Status', filterable: true, value: function (x) { return (ROW_STATUS[x.status] || {}).text || x.status; },
            cell: function (x) { const s = ROW_STATUS[x.status] || { text: x.status, tone: 'muted' }; return h('span', { class: 'as-chip ' + s.tone }, s.text + (x.status === 'out' && x.to ? ': ' + x.to : '')); } },
          { key: 'location', header: 'Location', value: function (x) { return x.location_name; } },
          { key: 'audited', header: 'Last audited', hidden: true, value: function (x) { return day(x.audited); } },
        ],
      }));
      if (v.unexpected.length) {
        const uh = h('div');
        body.appendChild(h('h2', { class: 'as-h2' }, 'Found here but not expected'));
        body.appendChild(uh);
        tables.push(createTable(uh, {
          key: 'as-au-unexpected', scope: 'org', caption: 'Unexpected', persist: false, rows: v.unexpected, noun: { one: 'asset', many: 'assets' },
          ids: { table: 'as-au-unexpected' }, rowAttrs: function (x) { return { 'data-item': x.id }; },
          columns: [
            { key: 'asset_tag', header: 'Tag', width: 110, value: function (x) { return x.asset_tag; } },
            { key: 'name', header: 'Name', value: function (x) { return x.name; },
              cell: function (x) { return h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: x.id }) }, x.name || '(unnamed)'); } },
            { key: 'location', header: 'Recorded at', value: function (x) { return x.location_name + (x.moved ? ' (moved here)' : ''); } },
          ],
        }));
      }
      if (v.unknown.length) {
        body.appendChild(h('h2', { class: 'as-h2' }, 'Codes that matched no asset'));
        body.appendChild(h('ul', { class: 'as-au-unknown', id: 'as-au-unknown' }, v.unknown.map(function (u) {
          return h('li', null, [h('code', null, u.code), ' ', h('span', { class: 'as-muted' }, (AUDIT_RESULTS[u.result] || {}).text || '')]);
        })));
      }
    }
    render();
  });
}

function completeDialog(id, v, ui) {
  const body0 = auditCompleteBody(v, { move: true, missing: true });
  const nMove = list(body0.move).length;
  const nMiss = list(body0.mark_missing).length;
  const move = h('input', { type: 'checkbox', id: 'as-au-move', checked: nMove > 0, disabled: !nMove });
  const miss = h('input', { type: 'checkbox', id: 'as-au-missing' });
  miss.disabled = !nMiss;
  const c = v.audit.counts || {};
  ui.dialog({
    title: 'Complete the audit of ' + v.audit.location_name, id: 'as-au-done-dlg',
    body: h('div', { class: 'as-au-done' }, [
      h('p', null, auditProgress(c) + '. Everything scanned is stamped as audited today.'),
      h('label', { class: 'as-toggle' }, [move, h('span', null, nMove ? 'Move the ' + nMove + ' unexpected ' + (nMove === 1 ? 'asset' : 'assets') + ' to ' + v.audit.location_name : 'No unexpected assets to move')]),
      h('label', { class: 'as-toggle' }, [miss, h('span', null, nMiss ? 'Mark the ' + nMiss + ' not found as Missing' : 'Nothing is missing')]),
      c.out ? h('p', { class: 'as-muted' }, c.out + (c.out === 1 ? ' asset is' : ' assets are') + ' checked out; ' + (c.out === 1 ? 'it is' : 'they are') + ' not missing.') : null,
    ]),
    buttons: [{ label: 'Keep scanning' }, { label: 'Complete', primary: true, act: 'complete', run: function () {
      return ui.S.api.completeAudit(id, auditCompleteBody(v, { move: move.checked, missing: miss.checked })).then(function () {
        ui.toast('Audit completed', 'ok');
        ui.onHash();
      });
    } }],
  });
}
