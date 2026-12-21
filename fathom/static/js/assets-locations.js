// Locations and racks (SPEC §6.18, FR-AIM-11..13): the location tree with add / edit / delete, the location
// page, the rack elevation (front and rear, place by clicking a free unit) and the asset Move dialog.
// `ui` is assets-app's helper bag (stockUi()).
import { h } from './dom.js';
import { createTable } from './datatable.js';
import {
  buildHash, codeFromScan, locationTree, locationEdit, rackFit, rackLabel, elevationRows, LOCATION_KINDS, RACK_U_DEFAULT,
} from './assets-core.js';

function list(v) { return Array.isArray(v) ? v : []; }
function kindLabel(k) { const m = LOCATION_KINDS.filter(function (x) { return x.value === k; })[0]; return m ? m.label : (k || ''); }
function locs(ui) { return list(ui.S.dash && ui.S.dash.locations); }
function findLoc(ui, id) { return locs(ui).filter(function (l) { return l.id === id; })[0] || null; }

function saveLocations(ui, next) {
  return ui.S.api.setShelfLocations(next).then(function (res) {
    ui.S.dash.locations = list(res.locations);
    ui.refreshLabels();
    return res;
  });
}

export function viewLocations(main, r, ui) {
  const S = ui.S;
  return S.api.shelfDashboard().then(function (d) {
    S.dash = d;
    ui.refreshLabels();
    if (r.id) return locationPage(main, r.id, ui);
    const actions = [];
    if (ui.can('edit')) actions.push(h('button', { type: 'button', class: 'primary', id: 'as-loc-new', onclick: function () { locationDialog(null, ui); } }, 'New location'));
    main.appendChild(ui.head('Locations', 'Sites, rooms, storage and racks. Assets and stock sit at a location.', actions));
    const host = h('div', { class: 'as-tablehost' });
    main.appendChild(host);
    const rows = locationTree(locs(ui)).map(function (t) { return { id: t.loc.id, loc: t.loc, depth: t.depth, path: t.path }; });
    S.view = createTable(host, {
      key: 'as-locations', scope: 'org', caption: 'Locations', persist: false, rows: rows, noun: { one: 'location', many: 'locations' },
      ids: { table: 'as-loc-table' }, rowAttrs: function (x) { return { 'data-loc': x.id, 'data-kind': x.loc.kind || 'other' }; },
      empty: 'No locations yet.',
      columns: [
        { key: 'name', header: 'Name', sortable: false, value: function (x) { return x.path; },
          cell: function (x) { return h('a', { class: 'as-name as-loc-name', style: 'padding-left:' + (x.depth * 18) + 'px', href: buildHash({ view: 'locations', id: x.id }) }, x.loc.name); } },
        { key: 'kind', header: 'Kind', filterable: true, sortable: false, value: function (x) { return kindLabel(x.loc.kind || 'other'); } },
        { key: 'rack', header: 'Rack', sortable: false, value: function (x) { return x.loc.kind === 'rack' ? (x.loc.u_height || RACK_U_DEFAULT) + 'U' : ''; } },
        { key: 'path', header: 'Path', hidden: true, sortable: false, value: function (x) { return x.path; } },
        { key: 'assets', header: '', sortable: false, value: function () { return ''; },
          cell: function (x) { return h('a', { href: buildHash({ view: 'assets', query: { 'f.location': x.id } }) }, 'Assets'); } },
      ],
      onRow: function (x) { ui.navigate({ view: 'locations', id: x.id }); },
    });
  });
}

function locationPage(main, id, ui) {
  const S = ui.S;
  const loc = findLoc(ui, id);
  main.appendChild(h('a', { class: 'as-back', href: buildHash({ view: 'locations' }) }, '\u2039 Locations'));
  if (!loc) {
    main.appendChild(h('div', { class: 'as-card as-error', role: 'alert' }, 'No such location.'));
    return null;
  }
  const kids = locs(ui).filter(function (l) { return l.parent === id; });
  const actions = [h('button', { type: 'button', id: 'as-loc-assets', onclick: function () { ui.navigate({ view: 'assets', query: { 'f.location': id } }); } }, 'Assets here')];
  if (ui.can('edit')) {
    actions.push(h('button', { type: 'button', id: 'as-loc-edit', onclick: function () { locationDialog(loc, ui); } }, 'Edit'));
    actions.push(h('button', { type: 'button', id: 'as-loc-delete', class: 'ghost danger', onclick: function () {
      if (kids.length) { ui.toast('Move or delete the locations inside it first', 'err'); return; }
      if (!window.confirm('Delete ' + loc.name + '? Assets and stock must be moved out first.')) return;
      saveLocations(ui, locs(ui).filter(function (l) { return l.id !== id; })).then(function () {
        ui.toast('Location deleted', 'ok');
        ui.navigate({ view: 'locations' });
      }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
    } }, 'Delete'));
  }
  const parent = loc.parent ? findLoc(ui, loc.parent) : null;
  main.appendChild(ui.head(loc.name, kindLabel(loc.kind || 'other') + (parent ? ' in ' + (S.labels.location[parent.id] || parent.name) : ''), actions));
  const link = loc.project_rack;
  main.appendChild(h('section', { class: 'as-card', id: 'as-loc-details' }, [h('h2', { class: 'as-h2' }, 'Details'), ui.dl([
    ['Path', S.labels.location[id] || loc.name, 'path'],
    ['Inside it', kids.map(function (k) { return k.name; }).join(', '), 'children'],
    ['Rack height', loc.kind === 'rack' ? (loc.u_height || RACK_U_DEFAULT) + 'U, numbered from the ' + (loc.numbering === 'top' ? 'top' : 'bottom') : '', 'u_height'],
    ['Project rack', link ? h('a', { href: ui.appRoot() + '#/' + encodeURIComponent(link.project) }, link.project + ' \u203A ' + link.rack) : '', 'project_rack'],
    ['Notes', loc.notes, 'notes'],
  ])]));
  if (loc.kind !== 'rack') return null;
  return S.api.shelfRack(id).then(function (v) { elevation(main, v, ui); });
}

function elevation(main, v, ui) {
  const S = ui.S;
  const editable = ui.can('edit');
  const id = v.location.id;
  const reload = function () { ui.onHash(); };
  const faces = h('div', { class: 'as-rack-faces' });
  ['front', 'rear'].forEach(function (face) {
    const grid = h('div', { class: 'as-rack', id: 'as-rack-' + face, role: 'list', 'aria-label': (face === 'front' ? 'Front' : 'Rear') + ' of ' + v.location.name });
    elevationRows(v, face).forEach(function (row) {
      const label = h('span', { class: 'as-rack-u', 'aria-hidden': 'true' }, String(row.label));
      let cell;
      if (row.unit) {
        const x = row.unit;
        cell = h('div', { class: 'as-rack-unit', 'data-item': x.id, 'data-u': String(x.u) }, [
          h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: x.id }) }, [x.asset_tag ? h('span', { class: 'as-tag' }, x.asset_tag) : null, x.name || '(unnamed)']),
          h('span', { class: 'as-muted' }, x.height + 'U'),
          editable ? h('button', { type: 'button', class: 'ghost', 'data-act': 'unrack', 'aria-label': 'Take ' + (x.name || 'it') + ' out of the rack', onclick: function () {
            S.api.updateShelfItem(x.id, { rack_u: null }).then(function () { ui.toast('Taken out of the rack', 'ok'); reload(); }, function (e) { ui.toast(ui.errMsg(e), 'err'); });
          } }, 'Unrack') : null,
        ]);
      } else if (editable) {
        cell = h('button', { type: 'button', class: 'as-rack-free', 'data-u': String(row.u), 'data-face': face, 'aria-label': 'Place at U' + row.label + ' ' + face,
          onclick: function () { placeDialog(v, { u: row.u, face: face }, ui); } }, '');
      } else {
        cell = h('div', { class: 'as-rack-empty', 'data-u': String(row.u) });
      }
      grid.appendChild(h('div', { class: 'as-rack-row', role: 'listitem', style: 'grid-row: span ' + row.span }, [label, cell]));
    });
    faces.appendChild(h('section', { class: 'as-card as-rack-face' }, [h('h2', { class: 'as-h2' }, face === 'front' ? 'Front' : 'Rear'), grid]));
  });
  main.appendChild(h('h2', { class: 'as-h2', id: 'as-rack-title' }, 'Rack elevation \u00B7 ' + v.u_height + 'U'));
  main.appendChild(faces);
  const host = h('section', { class: 'as-card' }, [h('h2', { class: 'as-h2' }, 'Here but not placed')]);
  main.appendChild(host);
  const cols = [
    { key: 'asset_tag', header: 'Tag', width: 110 },
    { key: 'name', header: 'Name', value: function (x) { return x.name; },
      cell: function (x) { return h('a', { class: 'as-name', href: buildHash({ view: 'assets', id: x.id }) }, x.name || '(unnamed)'); } },
    { key: 'height', header: 'Height', value: function (x) { return x.height + 'U'; } },
  ];
  if (editable) {
    cols.push({ key: 'act', header: '', sortable: false, value: function () { return ''; }, cell: function (x) {
      return h('button', { type: 'button', class: 'ghost', 'data-act': 'place', onclick: function () { placeDialog(v, { item: x.id }, ui); } }, 'Place');
    } });
  }
  S.view = createTable(host, {
    key: 'as-rack-unplaced', scope: 'org', caption: 'Not placed', persist: false, csv: false, rows: list(v.unplaced), noun: { one: 'asset', many: 'assets' },
    ids: { table: 'as-rack-unplaced' }, rowAttrs: function (x) { return { 'data-item': x.id }; },
    empty: 'Everything here has a place in the rack. Move assets to this location to rack them.', columns: cols,
  });
}

// Every lowest unit where an asset of `height` fits on `face`.
function freeSpots(v, height, face, self) {
  const placed = list(v.units).map(function (x) { return { id: x.id, u: x.u, height: x.height, face: x.face }; });
  const out = [];
  for (let u = v.u_height; u >= 1; u--) {
    if (rackFit(v.u_height, placed, { id: self || 'new', u: u, height: height, face: face }).ok) out.push(u);
  }
  return out;
}

function placeDialog(v, pre, ui) {
  const S = ui.S;
  const items = list(v.unplaced);
  const units = v.u_height;
  const item = ui.select([{ value: '', label: 'Choose an asset here\u2026' }].concat(items.map(function (x) {
    return { value: x.id, label: [x.asset_tag, x.name].filter(Boolean).join(' ') + ' (' + x.height + 'U)' };
  })), pre.item || '', { id: 'as-rk-item' });
  const code = h('input', { type: 'text', id: 'as-rk-code', autocomplete: 'off', placeholder: 'Or scan a tag from elsewhere' });
  const face = ui.select([{ value: 'front', label: 'Front' }, { value: 'rear', label: 'Rear' }], pre.face || 'front', { id: 'as-rk-face' });
  const spot = h('select', { id: 'as-rk-u' });
  const note = h('p', { class: 'as-muted', id: 'as-rk-note' });
  function heightOf(id) { const x = items.filter(function (i) { return i.id === id; })[0]; return x ? x.height : 1; }
  function refill() {
    const hgt = heightOf(item.value);
    const spots = freeSpots(v, hgt, face.value, item.value);
    spot.innerHTML = '';
    spots.forEach(function (u) {
      spot.appendChild(h('option', { value: String(u) }, 'U' + rackLabel(units, v.numbering, u) + (hgt > 1 ? '\u2013' + rackLabel(units, v.numbering, u + hgt - 1) : '')));
    });
    let want = pre.u && spots.indexOf(pre.u) >= 0 ? pre.u : pre.u && spots.indexOf(pre.u - hgt + 1) >= 0 ? pre.u - hgt + 1 : spots[0];
    if (want) spot.value = String(want);
    note.textContent = spots.length ? '' : 'No ' + hgt + 'U space is free on the ' + face.value + '.';
  }
  item.addEventListener('change', refill);
  face.addEventListener('change', refill);
  refill();
  ui.dialog({
    title: 'Place in ' + v.location.name, id: 'as-rk-dlg',
    body: h('div', { class: 'as-form' }, [ui.field('Asset', item), ui.field('Asset from elsewhere', code, 'Moves it to this rack.'), ui.field('Face', face),
      ui.field('Position', spot, 'The lowest unit it fills.'), note]),
    buttons: [{ label: 'Cancel' }, { label: 'Place', primary: true, act: 'place', run: function () {
      const typed = codeFromScan(code.value);
      const pick = typed ? S.api.resolveCode(typed).then(function (r) {
        if (r.type !== 'item') throw new Error('That is a stock item, not an asset.');
        return r.id;
      }) : Promise.resolve(item.value);
      return pick.then(function (iid) {
        if (!iid) throw new Error('Choose the asset to place.');
        if (!spot.value) throw new Error(note.textContent || 'Choose a position.');
        return S.api.updateShelfItem(iid, { location: v.location.id, rack_u: { u: parseInt(spot.value, 10), face: face.value } });
      }).then(function () { ui.toast('Placed', 'ok'); ui.onHash(); });
    } }],
  });
}

function locationDialog(cur, ui) {
  const c = cur || {};
  const all = locs(ui);
  const name = h('input', { type: 'text', id: 'as-loc-f-name', maxlength: '120', value: c.name || '', autofocus: true });
  const parents = [{ value: '', label: 'Top level' }].concat(locationTree(all).filter(function (t) { return t.loc.id !== c.id; }).map(function (t) {
    return { value: t.loc.id, label: t.path };
  }));
  const parent = ui.select(parents, c.parent || '', { id: 'as-loc-f-parent' });
  const kind = ui.select(LOCATION_KINDS, c.kind || 'room', { id: 'as-loc-f-kind' });
  const uh = h('input', { type: 'number', id: 'as-loc-f-u_height', min: '1', max: '60', step: '1', inputmode: 'numeric', value: c.u_height ? String(c.u_height) : '',
    placeholder: String(RACK_U_DEFAULT) });
  const numbering = ui.select([{ value: 'bottom', label: 'From the bottom' }, { value: 'top', label: 'From the top' }], c.numbering || 'bottom', { id: 'as-loc-f-numbering' });
  const link = c.project_rack || {};
  const proj = h('input', { type: 'text', id: 'as-loc-f-project', maxlength: '120', value: link.project || '', placeholder: 'Project name' });
  const rack = h('input', { type: 'text', id: 'as-loc-f-rack', maxlength: '120', value: link.rack || '', placeholder: 'Rack id in that project' });
  const notes = h('textarea', { id: 'as-loc-f-notes', rows: '2', maxlength: '2000' }, c.notes || '');
  const rackBox = h('div', { class: 'as-form', id: 'as-loc-f-rackbox' }, [
    ui.field('Rack height (U)', uh), ui.field('Unit numbers', numbering),
    ui.field('Project', proj, 'Optional: the project rack this one matches.'), ui.field('Project rack', rack),
  ]);
  function sync() { rackBox.hidden = kind.value !== 'rack'; }
  kind.addEventListener('change', sync);
  sync();
  const ctl = { name: name, parent: parent, kind: kind, u_height: uh, numbering: numbering, notes: notes };
  ui.dialog({
    title: cur ? 'Edit ' + c.name : 'New location', id: 'as-loc-dlg', wide: true,
    body: h('div', null, [h('div', { class: 'as-form' }, [ui.field('Name', name), ui.field('Inside', parent), ui.field('Kind', kind), ui.field('Notes', notes)]), rackBox]),
    buttons: [{ label: 'Cancel' }, { label: cur ? 'Save' : 'Add', primary: true, act: 'save', run: function () {
      const form = {};
      Object.keys(ctl).forEach(function (k) { form[k] = ctl[k].value; });
      const res = locationEdit(all, form, cur);
      if (res.error) {
        if (ctl[res.field]) ctl[res.field].focus();
        throw new Error(res.error);
      }
      const ent = res.locations.filter(function (l) { return l.id === res.id; })[0];
      if (kind.value === 'rack' && (proj.value.trim() || rack.value.trim())) {
        if (!proj.value.trim() || !rack.value.trim()) { proj.focus(); throw new Error('Give both the project and its rack, or neither.'); }
        ent.project_rack = { project: proj.value.trim(), rack: rack.value.trim() };
      }
      return saveLocations(ui, res.locations).then(function () {
        ui.toast(cur ? 'Saved' : 'Location added', 'ok');
        if (cur) ui.onHash(); else ui.navigate({ view: 'locations', id: res.id });
      });
    } }],
  });
}

// Move an asset (FR-AIM-13): a location, and at a rack, the position.
export function moveDialog(it, ui, reload) {
  const S = ui.S;
  const loc = ui.select(ui.blank('No location').concat(ui.locationOptions()), it.location || '', { id: 'as-move-loc' });
  const face = ui.select([{ value: 'front', label: 'Front' }, { value: 'rear', label: 'Rear' }], 'front', { id: 'as-move-face' });
  const spot = h('select', { id: 'as-move-u' });
  const rackBox = h('div', { class: 'as-form', id: 'as-move-rack', hidden: true }, [ui.field('Face', face), ui.field('Position', spot, 'Leave as Not placed to rack it later.')]);
  let view = null;
  let seq = 0;
  function refill() {
    spot.innerHTML = '';
    spot.appendChild(h('option', { value: '' }, 'Not placed'));
    if (!view) return;
    const hgt = (it.rack_u && it.rack_u.height) || list(view.units).concat(list(view.unplaced)).filter(function (x) { return x.id === it.id; }).map(function (x) { return x.height; })[0] || 1;
    freeSpots(view, hgt, face.value, it.id).forEach(function (u) {
      spot.appendChild(h('option', { value: String(u) }, 'U' + rackLabel(view.u_height, view.numbering, u)));
    });
  }
  function load() {
    const l = findLoc(ui, loc.value);
    view = null;
    rackBox.hidden = !(l && l.kind === 'rack');
    refill();
    if (rackBox.hidden) return;
    const mine = ++seq;
    S.api.shelfRack(l.id).then(function (v) { if (mine === seq) { view = v; refill(); } }, function () { /* placing is optional */ });
  }
  loc.addEventListener('change', load);
  face.addEventListener('change', refill);
  load();
  ui.dialog({
    title: 'Move ' + (it.name || 'asset'), id: 'as-move-dlg',
    body: h('div', null, [h('div', { class: 'as-form' }, [ui.field('Location', loc)]), rackBox]),
    buttons: [{ label: 'Cancel' }, { label: 'Move', primary: true, act: 'move', run: function () {
      const body = { location: loc.value };
      if (!rackBox.hidden && spot.value) body.rack_u = { u: parseInt(spot.value, 10), face: face.value };
      else if (loc.value === (it.location || '')) body.rack_u = null;
      return S.api.updateShelfItem(it.id, body).then(function () { ui.toast('Moved', 'ok'); reload(); });
    } }],
  });
}
