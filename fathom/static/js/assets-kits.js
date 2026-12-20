// Kits (SPEC §6.18, FR-AIM-20..23): the Kits view, a kit's Contents tab and the return checklist.
// `ui` is assets-app's shared helper bag (stockUi()).
import { h, on } from './dom.js';
import { createTable } from './datatable.js';
import { buildHash, statusOf, codeFromScan, kitReturnBody, kitReturnSummary } from './assets-core.js';

function list(v) { return Array.isArray(v) ? v : []; }

function kitStatus(k) {
  if (k.out) return { text: 'Out: ' + (k.to || 'someone'), tone: 'out' };
  if (k.missing) return { text: k.missing + ' missing', tone: 'warn' };
  return k.ready ? { text: 'Ready', tone: 'ok' } : { text: 'Not ready', tone: 'warn' };
}

export function viewKits(main, ui) {
  main.appendChild(ui.head('Kits', 'Cases and kits that go out and come back as one. Add one as a New asset in Kits and cases.', null));
  return ui.S.api.shelfKits().then(function (res) {
    const host = h('div');
    main.appendChild(host);
    ui.S.view = createTable(host, {
      key: 'as-kits', scope: 'org', caption: 'Kits', rows: list(res.kits), noun: { one: 'kit', many: 'kits' }, ids: { table: 'as-kits' },
      rowAttrs: function (k) { return { 'data-item': k.id }; },
      empty: 'No kits yet. Create an asset in the Kits and cases category, then add what goes in it on its Contents tab.',
      columns: [
        { key: 'asset_tag', header: 'Tag', width: 110, value: function (k) { return k.asset_tag; } },
        { key: 'name', header: 'Name', value: function (k) { return k.name; },
          cell: function (k) { return h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: k.id, tab: 'contents' }) }, k.name || '(unnamed)'); } },
        { key: 'assets', header: 'Items', align: 'right', value: function (k) { return k.assets; } },
        { key: 'stock', header: 'Stock lines', align: 'right', value: function (k) { return k.stock; } },
        { key: 'status', header: 'Status', filterable: true, value: function (k) { return kitStatus(k).text; },
          cell: function (k) { const st = kitStatus(k); return h('span', { class: 'as-chip ' + st.tone }, st.text); } },
        { key: 'due', header: 'Due', value: function (k) { return k.due; } },
        { key: 'location', header: 'Location', value: function (k) { return ui.S.labels.location[k.location] || k.location; } },
      ],
      onRow: function (k) { ui.navigate({ view: 'assets', id: k.id, tab: 'contents' }); },
    });
  });
}

// The Contents tab of a kit: its assets with readiness, its stock lines, and (edit, kit in) add / remove.
export function contentsTab(body, it, ui) {
  const S = ui.S;
  const reload = function () { ui.onHash(); };
  return S.api.shelfKit(it.id).then(function (kit) {
    const editable = ui.can('edit') && !it.archived && !kit.out;
    const assets = list(kit.assets);
    const stock = list(kit.stock);
    function save(body) {
      return S.api.setKitContents(it.id, body).then(function () { ui.toast('Kit updated', 'ok'); reload(); }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
    }
    const ids = assets.map(function (a) { return a.id; });
    const lines = stock.map(function (s) { return { item: s.item, qty: s.qty }; });
    const notReady = assets.filter(function (a) { return !a.ready && !a.with_kit; });
    body.appendChild(h('section', { class: 'as-card', id: 'as-kit' }, [
      h('h2', { class: 'as-h2' }, 'In this kit'),
      h('p', { id: 'as-kit-sum', class: notReady.length ? 'as-warn-text' : 'as-muted' },
        assets.length + (assets.length === 1 ? ' item' : ' items') + ' \u00B7 ' + stock.length + (stock.length === 1 ? ' stock line' : ' stock lines') +
        (kit.out ? ' \u00B7 out' : notReady.length ? ' \u00B7 not ready: ' + notReady.map(function (a) { return (a.asset_tag || a.name) + ' (' + a.reason + ')'; }).join(', ') : ' \u00B7 ready')),
      kit.out ? h('p', { class: 'as-muted' }, 'The kit is checked out; check it in to change what is in it.') : null,
    ]));
    if (editable) {
      const code = h('input', { type: 'text', id: 'as-kit-code', autocomplete: 'off', placeholder: 'Asset tag or scan', enterkeyhint: 'done' });
      const add = h('button', { type: 'button', id: 'as-kit-add', class: 'primary' }, 'Add item');
      function addCode() {
        const c = codeFromScan(code.value);
        if (!c) return;
        add.disabled = true;
        S.api.resolveCode(c).then(function (r) {
          if (r.type !== 'item') throw new Error('That is a stock item; add it with a quantity below.');
          if (ids.indexOf(r.id) >= 0) throw new Error('That is already in the kit.');
          return save({ assets: ids.concat([r.id]) });
        }).catch(function (e) { ui.toast(e && e.status === 404 ? 'Nothing has the code \u201C' + c + '\u201D.' : ui.errMsg(e), 'err'); }).then(function () { add.disabled = false; });
      }
      S.offs.push(on(add, 'click', addCode), on(code, 'keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); addCode(); } }));
      const sku = h('select', { id: 'as-kit-sku' }, [h('option', { value: '' }, 'Stock item\u2026')]);
      const qty = h('input', { type: 'number', id: 'as-kit-qty', min: '1', step: '1', value: '1', inputmode: 'numeric' });
      const addStock = h('button', { type: 'button', id: 'as-kit-add-stock' }, 'Add stock');
      S.api.stock().then(function (res) {
        list(res.items).forEach(function (s) { sku.appendChild(h('option', { value: s.id }, s.sku + ' \u2014 ' + s.description)); });
      }, function () { sku.disabled = true; });
      S.offs.push(on(addStock, 'click', function () {
        const n = Number(qty.value);
        if (!sku.value || !(n > 0)) { ui.toast('Choose a stock item and a quantity', 'err'); return; }
        save({ stock: lines.filter(function (l) { return l.item !== sku.value; }).concat([{ item: sku.value, qty: n }]) });
      }));
      body.appendChild(h('section', { class: 'as-card as-kit-add' }, [
        h('div', { class: 'as-kit-addrow' }, [ui.field('Add an asset', code), add]),
        h('div', { class: 'as-kit-addrow' }, [ui.field('Add stock', sku), ui.field('Quantity', qty), addStock]),
      ]));
    }
    const today = S.dash && (S.dash.overdue_before || S.dash.today);
    const ah = h('div');
    body.appendChild(ah);
    const cols = [
      { key: 'asset_tag', header: 'Tag', width: 110, value: function (a) { return a.asset_tag; } },
      { key: 'name', header: 'Name', value: function (a) { return a.name; },
        cell: function (a) { return h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: a.id }) }, a.name || '(unnamed)'); } },
      { key: 'status', header: 'Status', value: function (a) { return a.with_kit ? 'Out with the kit' : a.ready ? 'Ready' : a.reason; },
        cell: function (a) {
          if (a.with_kit) return h('span', { class: 'as-chip out' }, 'Out with the kit');
          const st = a.ready ? { text: 'Ready', tone: 'ok' } : { text: a.reason, tone: 'warn' };
          if (a.ready && a.lifecycle !== 'in_stock') st.text = statusOf(a, S.labels.lifecycle, today).text;
          return h('span', { class: 'as-chip ' + st.tone }, st.text);
        } },
    ];
    if (editable) {
      cols.push({ key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (a) {
        return h('button', { type: 'button', class: 'ghost danger', 'data-act': 'remove', onclick: function (e) {
          e.stopPropagation(); save({ assets: ids.filter(function (x) { return x !== a.id; }) });
        } }, 'Remove');
      } });
    }
    createTable(ah, {
      key: 'as-kit-assets', scope: 'org', caption: 'Assets in the kit', persist: false, rows: assets, noun: { one: 'item', many: 'items' },
      ids: { table: 'as-kit-assets' }, rowAttrs: function (a) { return { 'data-item': a.id }; }, empty: 'No assets in this kit yet.', columns: cols,
    });
    const sh = h('div');
    body.appendChild(sh);
    const scols = [
      { key: 'sku', header: 'SKU', width: 120, value: function (s) { return s.sku; },
        cell: function (s) { return h('a', { href: buildHash({ view: 'stock', id: s.item }) }, s.sku || s.item); } },
      { key: 'description', header: 'Description', value: function (s) { return s.description; } },
      { key: 'qty', header: 'In the kit', align: 'right', value: function (s) { return s.qty; }, cell: function (s) { return s.qty + ' ' + (s.uom || ''); } },
      { key: 'on_hand', header: 'On the shelf', align: 'right', value: function (s) { return s.on_hand; } },
    ];
    if (editable) {
      scols.push({ key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (s) {
        return h('button', { type: 'button', class: 'ghost danger', 'data-act': 'remove', onclick: function (e) {
          e.stopPropagation(); save({ stock: lines.filter(function (l) { return l.item !== s.item; }) });
        } }, 'Remove');
      } });
    }
    createTable(sh, {
      key: 'as-kit-stock', scope: 'org', caption: 'Stock in the kit', persist: false, rows: stock, noun: { one: 'line', many: 'lines' },
      ids: { table: 'as-kit-stock' }, rowAttrs: function (s) { return { 'data-stock': s.item }; }, empty: 'No stock in this kit.', columns: scols,
    });
  });
}

// The return checklist (FR-AIM-23): tick each item as it comes back (scan or tap), say what is damaged,
// count the stock lines; what is not ticked is missing.
export function kitReturnDialog(it, ui, done) {
  const S = ui.S;
  return S.api.shelfKit(it.id).then(function (kit) {
    const rows = list(kit.assets).filter(function (a) { return a.with_kit; }).map(function (a) {
      return { id: a.id, tag: a.asset_tag, label: a.asset_tag || a.name, name: a.name, back: false, damaged: false, note: '' };
    });
    const stock = list(kit.stock).map(function (s) { return { item: s.item, label: s.sku || s.item, expected: s.qty, returned: String(s.qty), uom: s.uom }; });
    const count = h('p', { id: 'as-kit-count', class: 'as-kit-count', 'aria-live': 'polite' });
    function sync() { count.textContent = kitReturnSummary(rows, stock); }
    const rowEls = rows.map(function (r) {
      const back = h('input', { type: 'checkbox', 'data-f': 'back' });
      const dmg = h('input', { type: 'checkbox', 'data-f': 'damaged' });
      const note = h('input', { type: 'text', 'data-f': 'note', placeholder: 'What is damaged', autocomplete: 'off', hidden: true });
      const el = h('div', { class: 'as-kit-row', 'data-item': r.id }, [
        h('label', { class: 'as-kit-back' }, [back, h('span', null, [h('strong', null, r.tag || ''), ' ', r.name])]),
        h('label', { class: 'as-toggle' }, [dmg, h('span', null, 'Damaged')]), note,
      ]);
      S.offs.push(on(back, 'change', function () { r.back = back.checked; el.classList.toggle('on', back.checked); sync(); }),
        on(dmg, 'change', function () { r.damaged = dmg.checked; note.hidden = !dmg.checked; if (dmg.checked) { back.checked = true; r.back = true; el.classList.add('on'); note.focus(); } sync(); }),
        on(note, 'input', function () { r.note = note.value; }));
      r.tick = function () { back.checked = true; r.back = true; el.classList.add('on'); sync(); };
      return el;
    });
    const stockEls = stock.map(function (s) {
      const inp = h('input', { type: 'number', min: '0', step: '1', 'data-f': 'returned', value: s.returned, inputmode: 'numeric' });
      S.offs.push(on(inp, 'input', function () { s.returned = inp.value; sync(); }));
      return h('div', { class: 'as-kit-srow', 'data-stock': s.item }, [h('span', null, s.label + ' (' + s.expected + ' ' + (s.uom || '') + ' expected)'), inp]);
    });
    const scan = h('input', { type: 'text', id: 'as-kit-scan', autocomplete: 'off', placeholder: 'Scan or type a tag', enterkeyhint: 'done' });
    S.offs.push(on(scan, 'keydown', function (e) {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const c = codeFromScan(scan.value).toLowerCase();
      const hit = rows.filter(function (r) { return r.id === c || String(r.tag || '').toLowerCase() === c; })[0];
      scan.value = '';
      if (hit) hit.tick(); else ui.toast('That is not in this kit', 'err');
    }));
    const all = h('button', { type: 'button', id: 'as-kit-all' }, 'Everything is back');
    S.offs.push(on(all, 'click', function () { rows.forEach(function (r) { r.tick(); }); }));
    const mark = h('input', { type: 'checkbox', id: 'as-kit-mark', checked: true });
    const restock = ui.select(ui.blank('Only note it').concat(ui.locationOptions()), '', { id: 'as-kit-restock' });
    sync();
    ui.dialog({
      title: 'Check in ' + (it.asset_tag || it.name), id: 'as-kit-ret-dlg',
      body: h('div', { class: 'as-kit-ret' }, [
        h('div', { class: 'as-kit-scanrow' }, [scan, all]), count,
        rows.length ? h('div', { class: 'as-kit-rows', id: 'as-kit-ret' }, rowEls) : h('p', { class: 'as-muted' }, 'No assets went out with this kit.'),
        stock.length ? h('div', { class: 'as-kit-rows', id: 'as-kit-ret-stock' }, [h('h3', { class: 'as-h2' }, 'Stock')].concat(stockEls)) : null,
        rows.length ? h('label', { class: 'as-toggle' }, [mark, h('span', null, 'Mark items that are not back as Missing')]) : null,
        stock.length ? ui.field('Refill short stock from', restock, 'Takes the shortfall from this location; leave it to only note it.') : null,
      ]),
      buttons: [{ label: 'Cancel' }, { label: 'Check in', primary: true, act: 'checkin', run: function () {
        const res = kitReturnBody(rows, stock, { mark: mark.checked, restock: restock.value });
        if (res.error) throw new Error(res.error);
        return S.api.checkinShelfItem(it.id, res.body).then(function () {
          const miss = (res.body.missing || []).length;
          ui.toast(miss ? 'Checked in; ' + miss + (miss === 1 ? ' item is' : ' items are') + (res.body.mark_missing ? ' now Missing' : ' still out') : 'Kit checked in', 'ok');
          done();
        });
      } }],
    });
    setTimeout(function () { scan.focus(); }, 40);
  }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
}
