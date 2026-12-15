// Place a shelf item in the current project (SPEC §6.17): one dialog with the count (pools), the
// room and the live availability check, then POST …/shelf/place. The new device arrives in the
// store as a remote op. Used by the shelf view and by the Add gear dialog's Equipment shelf tab.
// openPlaceDialog(ctx, item, {room}) → Promise<device id | null>. The success toast offers Undo
// (remove the new device); unassign(ctx, device, mode) unlinks or removes a placement later.
// Neither restores the project: each is one server revision touching that device only.
import {h} from './dom.js';
import {availabilityText, isSerialized, placeCheck, STATE_HELP} from './shelf-core.js';

function errMsg(e) { return (e && (e.message || String(e))) || 'Could not place the item'; }

function roomOptions(doc) {
  const rooms = (doc && doc.rooms) || [];
  return [{id: '', name: 'Shared inventory (no room)'}].concat(rooms.map(function (r) { return {id: r.id, name: r.name || r.id}; }));
}

function defaultRoom(ctx, want) {
  const doc = (ctx.store && ctx.store.doc) || {};
  const ids = ((doc.rooms) || []).map(function (r) { return r.id; });
  if (want && want !== '*' && ids.indexOf(want) >= 0) return want;
  const cur = ctx.store && ctx.store.room;
  if (cur && cur !== '*' && ids.indexOf(cur) >= 0) return cur;
  const d = doc.settings && doc.settings.default_room;
  if (d && ids.indexOf(d) >= 0) return d;
  return ids[0] || '';
}

export function inventoryMode(doc) {
  return doc && doc.settings && doc.settings.inventory_mode === 'draft' ? 'draft' : 'live';
}

export function openPlaceDialog(ctx, item, opts) {
  opts = opts || {};
  const doc = (ctx.store && ctx.store.doc) || {};
  const mode = inventoryMode(doc);
  const serial = isSerialized(item);
  const count = h('input', {type: 'number', id: 'shf-place-count', min: 1, step: 1, inputmode: 'numeric', value: 1, disabled: serial, 'aria-describedby': 'shf-place-check'});
  const room = h('select', {id: 'shf-place-room'}, roomOptions(doc).map(function (r) {
    return h('option', {value: r.id, selected: r.id === defaultRoom(ctx, opts.room)}, r.name);
  }));
  const name = h('input', {type: 'text', id: 'shf-place-name', value: item.name || '', autocomplete: 'off', maxlength: 120});
  const status = h('select', {id: 'shf-place-status'}, [
    h('option', {value: 'planned', selected: true}, 'Reserved (planned)'),
    h('option', {value: 'spare'}, 'Reserved (spare)'),
    h('option', {value: 'installed'}, 'Installed'),
  ]);
  const check = h('p', {id: 'shf-place-check', class: 'shf-check', role: 'status'});
  const force = h('input', {type: 'checkbox', id: 'shf-place-force'});
  const forceRow = h('label', {class: 'shf-force', for: 'shf-place-force', hidden: true}, [force, ' Place anyway (the shelf will show a conflict)']);
  let last = {level: 'ok'};
  function update() {
    last = placeCheck(item, count.value, mode);
    check.textContent = last.text;
    check.className = 'shf-check shf-check-' + last.level;
    forceRow.hidden = !last.force;
    if (!last.force) force.checked = false;
  }
  count.addEventListener('input', update);
  update();
  const field = function (id, label, el) { return h('div', {class: 'shf-field'}, [h('label', {for: id}, label), el]); };
  const body = h('div', {class: 'shf-place'}, [
    h('div', {class: 'shf-place-head'}, [
      h('strong', null, item.name || item.id),
      h('div', {class: 'shf-muted'}, [[item.manufacturer, item.model].filter(Boolean).join(' '), item.location_path ? ' \u00b7 ' + item.location_path : ''].join('')),
      h('div', {class: 'shf-muted'}, availabilityText(item) + (mode === 'draft' ? ' \u00b7 this project is a draft' : '')),
    ]),
    h('div', {class: 'shf-fields'}, [
      field('shf-place-name', 'Device name', name),
      field('shf-place-room', 'Room', room),
      field('shf-place-count', serial ? 'Units (serialized: one)' : 'Units', count),
      field('shf-place-status', 'Status', status),
    ]),
    check, forceRow,
    h('p', {class: 'shf-hint', id: 'shf-place-help'}, STATE_HELP),
  ]);
  return Promise.resolve(ctx.openDialog({
    title: 'Place from the shelf',
    body: body,
    onOpen: function () { setTimeout(function () { (serial ? name : count).focus(); }, 20); },
    buttons: [{label: 'Cancel', value: null}, {
      label: 'Place in project', primary: true,
      validate: function () {
        update();
        if (last.level === 'error') return false;
        if (last.force && !force.checked) { force.focus(); return false; }
        return true;
      },
      value: function () { return {item: item.id, count: parseInt(count.value, 10) || 1, room: room.value, name: name.value.trim(), status: status.value, force: !!force.checked}; },
    }],
  })).then(function (body) {
    if (!body) return null;
    return place(ctx, body, opts);
  });
}

const UNDO_MS = 12000;

function applyResult(store, res) {
  if (!store || !store.applyRemote || !res) return;
  const op = res.value ? {op: 'put', coll: 'devices', id: res.device, value: res.value} : {op: 'del', coll: 'devices', id: res.device};
  store.applyRemote([op], 'remote');
  if (res.revision && store.setRevision && !(store.revision >= res.revision)) store.setRevision(res.revision);
}

// mode 'remove' deletes the device (refused while it is wired or placed: the caller is offered
// 'unlink' instead); 'unlink' drops inventory.item and keeps the device, its cables and position.
export function unassign(ctx, device, mode, label) {
  const name = label || device;
  const go = ctx.flush ? ctx.flush() : Promise.resolve();
  return go.then(function () { return ctx.api.unassignFromShelf(ctx.project, {device: device, mode: mode}); }).then(function (res) {
    applyResult(ctx.store, res);
    ctx.toast(mode === 'remove' ? 'Removed ' + name + '; its units are back on the shelf' : 'Unassigned ' + name + ' from the shelf; the device and its cables stay', 'ok');
    return res;
  }, function (e) {
    if (mode === 'remove' && e && e.code === 'device_in_use' && ctx.confirm) {
      return ctx.confirm(name + ' is already wired or placed in this project' + (e.details && e.details.scenes ? ' or one of its scenes' : '') + ', so it is kept. Unassign it from the shelf instead? The device and its cables stay.', {ok: 'Unassign'}).then(function (yes) {
        return yes ? unassign(ctx, device, 'unlink', label) : null;
      });
    }
    ctx.toast(errMsg(e), 'err');
    return null;
  });
}

export function place(ctx, body, opts) {
  const store = ctx.store;
  const go = ctx.flush ? ctx.flush() : Promise.resolve();
  return go.then(function () { return ctx.api.placeFromShelf(ctx.project, body); }).then(function (res) {
    if (res && res.value && store && store.applyRemote) {
      store.applyRemote([{op: 'put', coll: 'devices', id: res.device, value: res.value}], 'remote');
      if (res.revision && store.setRevision && !(store.revision >= res.revision)) store.setRevision(res.revision);
    } else if (ctx.reload) {
      ctx.reload();
    }
    const a = (res && res.allocation) || {};
    const note = res && res.mode === 'draft' ? ' (draft project, not counted)' : a.conflict ? ' \u2014 the shelf now shows a conflict' : '';
    const t = ctx.toast('Placed ' + ((res && res.value && res.value.name) || body.name || 'item') + ' from the shelf' + note, a.conflict && res.mode !== 'draft' ? 'warn' : 'ok', {ms: UNDO_MS});
    if (res && res.device && t && t.appendChild) {
      t.appendChild(document.createTextNode(' \u00b7 '));
      t.appendChild(h('button', {type: 'button', class: 'small shf-undo', id: 'shf-undo', onclick: function (e) {
        e.stopPropagation();
        t.remove();
        unassign(ctx, res.device, 'remove', res.value && res.value.name).then(function (r) { if (r && opts && opts.onUndo) opts.onUndo(r); });
      }}, 'Undo'));
    }
    return res ? res.device : null;
  }, function (e) {
    ctx.toast(errMsg(e), 'err');
    return null;
  });
}
