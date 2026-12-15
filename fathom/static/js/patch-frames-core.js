// Fathom patch view — racks on the canvas, group frames and system tabs (pure, no DOM). Spec FR-PV-19..22.
// A collapsed rack (`racks[].patch.collapsed`) replaces its member cards with one rack card that lists the
// rack's U slots; wires to members land on the member's slot. An expanded rack and a framed map group
// (`rooms[].flow.groups[].frame`, members by `devices[].flow.group`) are drawn as frames around their cards.
// Runs in browsers (Safari 15+) and Node >= 18. ES2018 syntax only. Mirrored by fathom/patch_svg.py.

import * as core from './patchview-core.js';
import {
  findRack, rackUnits, rackDevices, rackItems, rackTotals, ruLabel, fits, firstFit, placeOps, unplaceOps, heightOf,
} from './rack-core.js';

export const RACK_PREFIX = 'rack:';
// Racks taller than this collapse runs of 3+ empty U into one "free" row on the card.
export const COMPRESS_OVER_U = 16;
export const GUTTER = 42;
export const FRAME = {rackPad: 12, groupPad: 20, labelH: 26};

function list(v) { return Array.isArray(v) ? v : []; }
function num(v) { return typeof v === 'number' && isFinite(v); }
function isObj(v) { return !!v && typeof v === 'object' && !Array.isArray(v); }

export function rackCardId(rackId) { return RACK_PREFIX + rackId; }
export function isRackCardId(id) { return typeof id === 'string' && id.indexOf(RACK_PREFIX) === 0; }
export function rackIdOf(cardId) { return isRackCardId(cardId) ? cardId.slice(RACK_PREFIX.length) : ''; }
export function rackCollapsed(rack) { return !!(rack && isObj(rack.patch) && rack.patch.collapsed); }

function geomOf(opts) { return Object.assign({}, core.GEOM, (opts && opts.geom) || {}); }

function deviceById(doc) {
  const out = {};
  list(doc && doc.devices).forEach(function (d) { if (d && d.id) out[d.id] = d; });
  return out;
}

// ---------------------------------------------------------------- rack card layout

// Everything that takes U space on the card: devices (shelf children share their shelf's U range) and
// rack items; a shelf that holds devices is drawn by its devices instead.
function rackEntries(doc, rack) {
  const byId = deviceById(doc);
  const items = rackItems(doc, rack.id);
  const itemBy = {};
  items.forEach(function (it) { itemBy[it.id] = it; });
  const shelvesUsed = {};
  const out = [];
  rackDevices(doc, rack.id).forEach(function (p) {
    let u = p.u, h = p.height;
    if (p.shelf) {
      const it = itemBy[p.shelf];
      if (!it) return;
      u = it.u; h = it.height;
      shelvesUsed[it.id] = true;
    }
    const d = byId[p.device] || {};
    out.push({kind: 'device', id: p.device, label: d.name || p.device, u: u, height: h, side: p.side, face: p.face,
      shelf: p.shelf || ''});
  });
  items.forEach(function (it) {
    if (shelvesUsed[it.id]) return;
    out.push({kind: 'item', id: 'item:' + it.id, label: it.label, u: it.u, height: it.height, side: 'full', face: it.face,
      color: it.color});
  });
  return out;
}

// -> {w, h, rows: [{kind: 'slot'|'gap', hi, lo, y, label}], blocks: [{kind, id, label, u, height, x, y, w, h, range}],
//     slotRows: {deviceId: row}, outside: [ids], units, totals}. Row y values are card-local.
export function rackLayout(doc, rack, opts) {
  const g = geomOf(opts);
  const units = rackUnits(rack);
  const entries = rackEntries(doc, rack);
  const occ = [];
  for (let u = 0; u <= units + 1; u++) occ.push(0);
  const outside = [];
  entries.forEach(function (e) {
    let any = false;
    for (let u = e.u; u < e.u + e.height; u++) if (u >= 1 && u <= units) { occ[u]++; any = true; }
    if (!any && e.kind === 'device') outside.push(e.id);
  });
  const compress = units > COMPRESS_OVER_U;
  const rows = [];
  const yOf = {};
  let y = g.headerH + g.pad;
  let u = units;
  function slot(k) {
    rows.push({kind: 'slot', hi: k, lo: k, y: y, label: ruLabel(rack, k)});
    yOf[k] = y;
    y += g.rowH;
  }
  while (u >= 1) {
    if (occ[u]) { slot(u); u--; continue; }
    let lo = u;
    while (lo - 1 >= 1 && !occ[lo - 1]) lo--;
    if (compress && u - lo + 1 >= 3) {
      rows.push({kind: 'gap', hi: u, lo: lo, y: y, label: ruLabel(rack, lo) + '\u2013' + ruLabel(rack, u)});
      for (let k = lo; k <= u; k++) yOf[k] = y;
      y += g.rowH;
    } else {
      for (let k = u; k >= lo; k--) slot(k);
    }
    u = lo - 1;
  }
  const h = y + g.pad;
  // Lanes: entries sharing a U (half-width pairs, front + rear, collisions) sit side by side.
  const placed = entries.filter(function (e) { return e.u + e.height - 1 >= 1 && e.u <= units; })
    .sort(function (a, b) {
      const ta = a.u + a.height, tb = b.u + b.height;
      if (ta !== tb) return tb - ta;
      const sa = a.side === 'right' ? 1 : 0, sb = b.side === 'right' ? 1 : 0;
      return sa - sb;
    });
  const overlap = function (a, b) { return a.u <= b.u + b.height - 1 && b.u <= a.u + a.height - 1; };
  placed.forEach(function (e, i) {
    const taken = {};
    for (let j = 0; j < i; j++) if (overlap(placed[j], e)) taken[placed[j].lane] = true;
    let lane = 0;
    while (taken[lane]) lane++;
    e.lane = lane;
  });
  const innerX = GUTTER + 4, innerW = g.cardW - innerX - 10;
  const blocks = [];
  const slotRows = {};
  placed.forEach(function (e) {
    let lanes = e.lane + 1;
    placed.forEach(function (o) { if (o !== e && overlap(o, e) && o.lane + 1 > lanes) lanes = o.lane + 1; });
    const hi = Math.min(units, e.u + e.height - 1), lo = Math.max(1, e.u);
    const top = yOf[hi], bottom = yOf[lo] + g.rowH;
    const bw = innerW / lanes;
    const b = {kind: e.kind, id: e.id, label: e.label, u: e.u, height: e.height, side: e.side, face: e.face,
      x: Math.round(innerX + e.lane * bw), y: top + 1, w: Math.round(bw) - 2, h: bottom - top - 2, color: e.color || '',
      range: e.height > 1 ? ruLabel(rack, lo) + '\u2013' + ruLabel(rack, hi) : ruLabel(rack, lo)};
    blocks.push(b);
    if (e.kind === 'device') slotRows[e.id] = {side: 'both', y: (top + bottom) / 2 - g.rowH / 2, member: e.id, port: null};
  });
  return {w: g.cardW, h: h, rows: rows, blocks: blocks, slotRows: slotRows, outside: outside, units: units,
    totals: rackTotals(doc, rack.id) || {units: units, used_u: 0, free_u: units, devices: 0}, geom: g};
}

// U slot (or member) under a card-local point: {u, member, row} or null outside the slot area.
export function rackHit(card, lx, ly) {
  const L = card.layout;
  const g = L.geom;
  let member = null;
  for (let i = 0; i < L.blocks.length; i++) {
    const b = L.blocks[i];
    if (b.kind === 'device' && lx >= b.x && lx <= b.x + b.w && ly >= b.y && ly <= b.y + b.h) { member = b.id; break; }
  }
  for (let i = 0; i < L.rows.length; i++) {
    const r = L.rows[i];
    if (ly >= r.y && ly < r.y + g.rowH) return {u: r.hi, gap: r.kind === 'gap', row: r, member: member};
  }
  return member ? {u: 0, member: member, row: null} : null;
}

// ---------------------------------------------------------------- scene decoration

function frameBox(cards, pad, labelH) {
  const b = core.boundsOf(cards);
  return {x: b.x - pad, y: b.y - pad - labelH, w: b.w + 2 * pad, h: b.h + 2 * pad + labelH};
}

// Recompute every frame's box from the current card positions (also used while dragging).
export function updateFrames(scene) {
  (scene.frames || []).forEach(function (f) {
    const cards = f.members.map(function (id) { return scene.cardById[id]; }).filter(Boolean);
    const box = cards.length ? frameBox(cards, f.kind === 'group' ? FRAME.groupPad : FRAME.rackPad, FRAME.labelH)
      : {x: 0, y: 0, w: 0, h: 0};
    f.x = box.x; f.y = box.y; f.w = box.w; f.h = box.h; f.lift = 0;
  });
  liftLabels(scene.frames || []);
  return scene.frames || [];
}

// Frames whose label bands collide (a rack frame inside a group, two groups sharing a top row): the larger
// frame grows upwards until its label sits above the smaller one's. Mirrored by patch_frames.lift_labels.
export function liftLabels(fs) {
  const gap = 4;
  const order = fs.filter(function (f) { return f.w > 0; }).sort(function (a, b) { return a.w * a.h - b.w * b.h || (a.id < b.id ? -1 : 1); });
  for (let pass = 0; pass < 3; pass++) {
    let moved = false;
    order.forEach(function (small, i) {
      order.slice(i + 1).forEach(function (big) {
        const xHit = small.x < big.x + big.w && big.x < small.x + small.w;
        const yHit = small.y < big.y + FRAME.labelH + gap && big.y < small.y + FRAME.labelH + gap;
        if (!xHit || !yHit) return;
        const top = small.y - FRAME.labelH - gap;
        if (top >= big.y) return;
        big.h += big.y - top; big.lift = (big.lift || 0) + big.y - top; big.y = top;
        moved = true;
      });
    });
    if (!moved) break;
  }
  return fs;
}

// Turns a patchview-core scene into the rack/group aware scene, in place. opts: {room, frames (default true),
// geom, query}. Adds scene.frames, scene.memberOf (device id -> rack card id), scene.racks (card ids) and
// scene.internal (rack card id -> count of wires hidden inside it).
export function decorateScene(scene, doc, opts) {
  opts = opts || {};
  const g = geomOf(opts);
  const room = opts.room == null ? (scene.room == null ? '*' : scene.room) : opts.room;
  const q = String(opts.query || '').trim().toLowerCase();
  scene.frames = [];
  scene.memberOf = {};
  scene.racks = [];
  scene.internal = {};
  const removed = {};
  const newCards = [];
  list(doc && doc.racks).forEach(function (rack) {
    if (!rack || !rack.id) return;
    const members = rackDevices(doc, rack.id).map(function (p) { return p.device; });
    const vis = members.filter(function (id) { const c = scene.cardById[id]; return c && !c.external && !c.auto; });
    const here = room === '*' || (rack.room || '') === room || vis.length > 0;
    if (rackCollapsed(rack)) {
      if (!here) return;
      const L = rackLayout(doc, rack, {geom: opts.geom});
      const p = isObj(rack.patch) && num(rack.patch.x) && num(rack.patch.y) ? rack.patch : null;
      const visCards = vis.map(function (id) { return scene.cardById[id]; });
      let x = 0, y = 0;
      if (p) { x = p.x; y = p.y; } else if (visCards.length) { const b = core.boundsOf(visCards); x = b.x; y = b.y; }
      const id = rackCardId(rack.id);
      const card = {id: id, kind: 'rack', rack: rack, device: null, x: x, y: y, w: L.w, h: L.h, layout: L,
        slotRows: L.slotRows, external: false, auto: false, discipline: 'other', status: 'installed',
        title: rack.name || rack.id, model: '', placed: !!p || visCards.length > 0, members: vis.slice(),
        dim: !!q && !vis.some(function (m) { return !scene.cardById[m].dim; }) &&
          String(rack.name || rack.id).toLowerCase().indexOf(q) < 0};
      vis.forEach(function (m) { removed[m] = true; scene.memberOf[m] = id; });
      newCards.push(card);
      scene.racks.push(id);
    } else if (vis.length) {
      scene.frames.push({kind: 'rack', id: 'frame:' + rackCardId(rack.id), rackId: rack.id, label: rack.name || rack.id,
        units: rackUnits(rack), members: vis.slice()});
    }
  });
  if (newCards.length) {
    const unplaced = newCards.filter(function (c) { return !c.placed; });
    scene.cards = scene.cards.filter(function (c) { return !removed[c.id]; });
    if (unplaced.length) {
      const b = core.boundsOf(scene.cards.concat(newCards.filter(function (c) { return c.placed; })));
      let x = scene.cards.length ? b.x : 40;
      const y0 = scene.cards.length ? b.y + b.h + 80 : 40;
      unplaced.forEach(function (c) { c.x = core.snap(x, g.grid); c.y = core.snap(y0, g.grid); x += c.w + 48; });
    }
    newCards.forEach(function (c) {
      scene.cards.push(c);
      scene.cardById[c.id] = c;
      c.members.forEach(function (m) { scene.cardById[m] = c; });
    });
  }
  // Wires and routes: re-anchor ends that moved onto a rack card; a wire with both ends in one rack is hidden.
  if (Object.keys(scene.memberOf).length) {
    const keep = [];
    scene.wires.forEach(function (w) {
      const fr = scene.memberOf[w.from.device], to = scene.memberOf[w.to.device];
      if (!fr && !to) { keep.push(w); return; }
      if (fr && fr === to) {
        scene.internal[fr] = (scene.internal[fr] || 0) + 1;
        delete scene.wireById[w.id];
        return;
      }
      const an = core.wireAnchors(scene.cardById[w.from.device], w.from.port, scene.cardById[w.to.device], w.to.port,
        w.from.device, w.to.device);
      w.a = an.a; w.b = an.b;
      [fr, to].forEach(function (rid) {
        if (!rid) return;
        const ls = scene.wiresByDevice[rid] || (scene.wiresByDevice[rid] = []);
        if (ls.indexOf(w.id) < 0) ls.push(w.id);
      });
      keep.push(w);
    });
    scene.wires = keep;
    scene.routes = (scene.routes || []).filter(function (r) {
      const fc = scene.cardById[r.from.device], tc = scene.cardById[r.to.device];
      if (!fc || !tc || fc === tc) return false;
      if (scene.memberOf[r.from.device] || scene.memberOf[r.to.device]) {
        const an = core.wireAnchors(fc, r.from.port, tc, r.to.port, r.from.device, r.to.device);
        r.a = an.a; r.b = an.b;
      }
      return true;
    });
  }
  if (opts.frames !== false) groupFrames(scene, doc, room).forEach(function (f) { scene.frames.push(f); });
  // Group frames first so the (smaller) rack frames draw on top of them.
  scene.frames.sort(function (a, b) { return (a.kind === 'group' ? 0 : 1) - (b.kind === 'group' ? 0 : 1); });
  updateFrames(scene);
  scene.bounds = core.boundsOf(scene.cards.concat(scene.frames));
  return scene;
}

function groupFrames(scene, doc, room) {
  const out = [];
  const rooms = list(doc && doc.rooms).filter(function (r) { return r && (room === '*' || r.id === room); });
  rooms.forEach(function (r) {
    const groups = list(r.flow && r.flow.groups).filter(function (gr) { return gr && gr.id && gr.frame; });
    groups.forEach(function (gr) {
      const members = [];
      scene.cards.forEach(function (c) {
        if (c.kind === 'rack') {
          if (c.members.some(function (m) { return inGroup(findIn(doc, m), r.id, gr.id); })) {
            members.push(c.id);
          }
          return;
        }
        if (!c.external && !c.auto && inGroup(c.device, r.id, gr.id)) members.push(c.id);
      });
      if (members.length) {
        out.push({kind: 'group', id: 'frame:group:' + r.id + ':' + gr.id, room: r.id, group: gr.id,
          label: gr.label || gr.id, members: members});
      }
    });
  });
  return out;
}

function findIn(doc, id) {
  const ds = list(doc && doc.devices);
  for (let i = 0; i < ds.length; i++) if (ds[i] && ds[i].id === id) return ds[i];
  return null;
}

function inGroup(d, roomId, gid) {
  return !!d && (d.room || '') === roomId && !!d.flow && d.flow.group === gid;
}

// ---------------------------------------------------------------- ops

// Positions keyed by card id: devices get `patch {x, y}`, rack cards `racks[].patch {x, y}`.
export function moveOps(doc, positions, grid) {
  const devPos = {};
  const ops = [];
  const gr = grid === undefined ? core.GEOM.grid : grid;
  Object.keys(positions || {}).forEach(function (id) {
    const p = positions[id];
    if (!isRackCardId(id)) { devPos[id] = p; return; }
    const rack = findRack(doc, rackIdOf(id));
    if (!rack || !p || !num(p.x) || !num(p.y)) return;
    ops.push({op: 'merge', coll: 'racks', id: rack.id, value: {patch: {x: core.snap(p.x, gr), y: core.snap(p.y, gr)}}});
  });
  return core.moveOps(doc, devPos, grid).concat(ops);
}

// Collapse a rack into its card (at `at` {x, y}, else the rack's stored spot) or expand it ("fan the gear out"):
// members without a stored canvas position get one in a column from the rack card's spot, so expanding never
// throws them to the auto-layout area.
export function rackToggleOps(doc, rackId, collapse, opts) {
  opts = opts || {};
  const rack = findRack(doc, rackId);
  if (!rack) return [];
  const p = isObj(rack.patch) ? rack.patch : {};
  if (collapse) {
    const at = opts.at && num(opts.at.x) && num(opts.at.y) ? opts.at : (num(p.x) && num(p.y) ? p : null);
    const value = {collapsed: true};
    if (at) { value.x = core.snap(at.x, core.GEOM.grid); value.y = core.snap(at.y, core.GEOM.grid); }
    return [{op: 'merge', coll: 'racks', id: rackId, value: {patch: value}}];
  }
  const ops = [{op: 'merge', coll: 'racks', id: rackId, value: {patch: {collapsed: null}}}];
  const ox = num(p.x) ? p.x : 40, oy = num(p.y) ? p.y : 40;
  const pos = {};
  let y = oy;
  const byId = deviceById(doc);
  const heights = opts.heights || {};
  rackDevices(doc, rackId).forEach(function (pl) {
    const d = byId[pl.device];
    if (!d || (d.patch && num(d.patch.x) && num(d.patch.y))) return;
    pos[d.id] = {x: ox, y: y};
    y += (heights[d.id] || core.cardLayout(d, {geom: opts.geom}).h) + 24;
  });
  return ops.concat(core.moveOps(doc, pos));
}

// Put a device into a rack at `u` when it fits there, else at the first free U from the top.
// -> {ops, u, reason}; reason 'full' when nothing fits, 'same' when it is already there.
export function rackDropOps(doc, deviceId, rackId, u) {
  const rack = findRack(doc, rackId);
  const d = findIn(doc, deviceId);
  if (!rack || !d) return {ops: [], u: 0, reason: 'unknown'};
  let at = 0;
  if (u >= 1) {
    const h = heightOf(doc, d);
    // A drop on a slot means "this slot is the top of the device".
    const top = Math.max(1, u - h + 1);
    if (fits(doc, rackId, deviceId, top).ok) at = top;
    else if (fits(doc, rackId, deviceId, u).ok) at = u;
  }
  if (!at) at = firstFit(doc, rackId, deviceId);
  if (!at) return {ops: [], u: 0, reason: 'full'};
  if (d.rack && d.rack.id === rackId && parseInt(d.rack.u, 10) === at && !d.rack.shelf) return {ops: [], u: at, reason: 'same'};
  return {ops: placeOps(doc, deviceId, rackId, at), u: at, reason: ''};
}

export function rackRemoveOps(doc, deviceId) { return unplaceOps(doc, deviceId); }

// Racks a device in `room` could go into (same room or no room), in doc order.
export function racksFor(doc, room) {
  return list(doc && doc.racks).filter(function (r) { return r && r.id && (room === '*' || !r.room || r.room === room); });
}

function roomOf(doc, roomId) {
  return list(doc && doc.rooms).filter(function (r) { return r && r.id === roomId; })[0] || null;
}

function groupsOf(room) { return list(room && room.flow && room.flow.groups).filter(isObj); }

// Next free group id: the map uses single letters (A, B, …); after Z it falls back to G27, G28, …
export function newGroupId(room) {
  const taken = {};
  groupsOf(room).forEach(function (g) { taken[g.id] = true; });
  for (let i = 0; i < 26; i++) { const k = String.fromCharCode(65 + i); if (!taken[k]) return k; }
  let n = 27;
  while (taken['G' + n]) n++;
  return 'G' + n;
}

// Frame the given devices (those in `roomId`) as a new map group. `side` defaults from where the
// group sits on the canvas relative to the rest (opts.side, opts.leftOfCentre). -> {ops, id}
export function groupOps(doc, roomId, deviceIds, opts) {
  opts = opts || {};
  const room = roomOf(doc, roomId);
  if (!room) return {ops: [], id: ''};
  const ids = list(deviceIds).filter(function (id) { const d = findIn(doc, id); return d && (d.room || '') === roomId; });
  if (!ids.length) return {ops: [], id: ''};
  const id = newGroupId(room);
  const label = String(opts.label || '').trim() || 'Group ' + id;
  const side = opts.side === 'right' ? 'right' : 'left';
  const groups = groupsOf(room).map(function (g) { return Object.assign({}, g); });
  groups.push({id: id, label: label, side: side, frame: true});
  const ops = [{op: 'merge', coll: 'rooms', id: roomId, value: {flow: {groups: groups}}}];
  ids.forEach(function (d) { ops.push({op: 'merge', coll: 'devices', id: d, value: {flow: {group: id}}}); });
  return {ops: ops, id: id};
}

// Remove the group (members are released); with keepGroup only its canvas frame goes.
export function ungroupOps(doc, roomId, gid, keepGroup) {
  const room = roomOf(doc, roomId);
  if (!room) return [];
  const groups = groupsOf(room);
  if (!groups.some(function (g) { return g.id === gid; })) return [];
  const next = keepGroup
    ? groups.map(function (g) { if (g.id !== gid) return g; const c = Object.assign({}, g); delete c.frame; return c; })
    : groups.filter(function (g) { return g.id !== gid; });
  const ops = [{op: 'merge', coll: 'rooms', id: roomId, value: {flow: {groups: next}}}];
  if (!keepGroup) {
    list(doc.devices).forEach(function (d) {
      if (inGroup(d, roomId, gid)) ops.push({op: 'merge', coll: 'devices', id: d.id, value: {flow: {group: null}}});
    });
  }
  return ops;
}

export function renameGroupOps(doc, roomId, gid, label) {
  const room = roomOf(doc, roomId);
  const text = String(label || '').trim();
  if (!room || !text) return [];
  let changed = false;
  const groups = groupsOf(room).map(function (g) {
    if (g.id !== gid || g.label === text) return g;
    changed = true;
    return Object.assign({}, g, {label: text});
  });
  return changed ? [{op: 'merge', coll: 'rooms', id: roomId, value: {flow: {groups: groups}}}] : [];
}

export function leaveGroupOps(doc, deviceIds) {
  return list(deviceIds).filter(function (id) { const d = findIn(doc, id); return d && d.flow && d.flow.group; })
    .map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {flow: {group: null}}}; });
}

// ---------------------------------------------------------------- system tabs (the store's `filter.system`)

// -> [{id, name, count, discipline, room}] with a leading {id: '', name: 'All'} tab; systems of `room`
// (every room for '*', named "<system> · <room>").
export function systemTabs(doc, room) {
  const rooms = {};
  list(doc && doc.rooms).forEach(function (r) { if (r && r.id) rooms[r.id] = r; });
  const counts = {};
  let all = 0;
  list(doc && doc.devices).forEach(function (d) {
    if (!d || (room !== '*' && (d.room || '') !== room)) return;
    all++;
    if (d.system) counts[d.system] = (counts[d.system] || 0) + 1;
  });
  const tabs = [{id: '', name: 'All', count: all, discipline: '', room: room}];
  list(doc && doc.systems).forEach(function (s) {
    if (!s || !s.id || (room !== '*' && s.room !== room)) return;
    const name = s.name || s.id;
    tabs.push({id: s.id, name: room === '*' && rooms[s.room] ? name + ' \u00b7 ' + (rooms[s.room].name || s.room) : name,
      count: counts[s.id] || 0, discipline: s.discipline || '', room: s.room});
  });
  return tabs;
}

// A new system in `room` (discipline defaults to the busiest discipline among the room's devices). -> {ops, id}
export function newSystemOps(doc, room, name, opts) {
  opts = opts || {};
  const text = String(name || '').trim();
  if (!text || !roomOf(doc, room)) return {ops: [], id: ''};
  const taken = list(doc.systems).map(function (s) { return s && s.id; });
  const base = core.slug(room + '-' + text);
  let id = base, n = 2;
  while (taken.indexOf(id) >= 0) id = base + '-' + (n++);
  const disc = opts.discipline || 'other';
  return {ops: [{op: 'put', coll: 'systems', id: id, value: {id: id, room: room, discipline: disc, name: text}}], id: id};
}

export function renameSystemOps(doc, id, name) {
  const text = String(name || '').trim();
  const s = list(doc && doc.systems).filter(function (x) { return x && x.id === id; })[0];
  if (!s || !text || s.name === text) return [];
  return [{op: 'merge', coll: 'systems', id: id, value: {name: text}}];
}

// Move devices into a system ('' clears it).
export function setSystemOps(doc, deviceIds, systemId) {
  return list(deviceIds).filter(function (id) { const d = findIn(doc, id); return d && (d.system || '') !== (systemId || ''); })
    .map(function (id) { return {op: 'merge', coll: 'devices', id: id, value: {system: systemId || null}}; });
}
