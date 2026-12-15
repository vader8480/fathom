// js/patch-frames-core.js: racks on the patch canvas, group frames, system tabs (FR-PV-19..22).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as pv from '../../fathom/static/js/patchview-core.js';
import * as fr from '../../fathom/static/js/patch-frames-core.js';
import { applyOps } from '../../fathom/static/js/model-core.js';

function port(id, dir, medium) { return {id: id, name: id, dir: dir, medium: medium || 'analog'}; }

function doc() {
  return {
    rooms: [{id: 'main', name: 'Main', venue: 'v', flow: {groups: [{id: 'A', label: 'Stage', side: 'left'}]}},
      {id: 'side', name: 'Side', venue: 'v'}],
    systems: [{id: 'main-audio', room: 'main', discipline: 'audio', name: 'Audio'},
      {id: 'main-video', room: 'main', discipline: 'video', name: 'Video'},
      {id: 'side-audio', room: 'side', discipline: 'audio', name: 'Audio'}],
    racks: [{id: 'rk', name: 'FOH rack', room: 'main', units: 12},
      {id: 'big', name: 'Amp rack', room: 'main', units: 24}],
    devices: [
      {id: 'mic', name: 'Mic', kind: 'microphone', room: 'main', system: 'main-audio', ports: [port('out', 'out', 'xlr')],
        patch: {x: 0, y: 0}},
      {id: 'desk', name: 'Desk', kind: 'console', room: 'main', system: 'main-audio', rack: {id: 'rk', u: 10, height: 3},
        ports: [port('in1', 'in', 'xlr'), port('out1', 'out', 'xlr')], patch: {x: 400, y: 0}},
      {id: 'dsp', name: 'DSP', kind: 'dsp', room: 'main', rack: {id: 'rk', u: 2, height: 1},
        ports: [port('in1', 'in', 'xlr'), port('out1', 'out', 'xlr')], patch: {x: 400, y: 300}},
      {id: 'amp', name: 'Amp', kind: 'amplifier', room: 'main', system: 'main-video', ports: [port('in1', 'in', 'xlr')],
        patch: {x: 800, y: 0}},
      {id: 'far', name: 'Far', kind: 'other', room: 'side', system: 'side-audio', ports: []},
    ],
    cables: [
      {id: 'c1', from: {device: 'mic', port: 'out'}, to: {device: 'desk', port: 'in1'}, medium: 'xlr'},
      {id: 'c2', from: {device: 'desk', port: 'out1'}, to: {device: 'dsp', port: 'in1'}, medium: 'xlr'},
      {id: 'c3', from: {device: 'dsp', port: 'out1'}, to: {device: 'amp', port: 'in1'}, medium: 'xlr'},
    ],
  };
}

function scene(d, opts) {
  const sc = pv.buildScene(d, null, {}, {room: 'main'}, opts || {});
  return fr.decorateScene(sc, d, Object.assign({room: 'main'}, opts || {}));
}
const apply = (d, ops) => applyOps(d, ops).doc;

test('expanded rack draws a frame around its member cards; nothing is hidden', () => {
  const sc = scene(doc());
  assert.equal(sc.cards.length, 4);
  const f = sc.frames.find((x) => x.kind === 'rack');
  assert.deepEqual(f.members.sort(), ['desk', 'dsp']);
  assert.equal(f.label, 'FOH rack');
  const desk = sc.cardById.desk, dsp = sc.cardById.dsp;
  assert.ok(f.x < desk.x && f.y < desk.y && f.x + f.w > dsp.x + dsp.w && f.y + f.h > dsp.y + dsp.h);
  assert.equal(sc.wires.length, 3);
  assert.equal(sc.racks.length, 0);
});

test('collapsed rack: one card with U slots, members hidden, wires land on member slots', () => {
  const d = apply(doc(), fr.rackToggleOps(doc(), 'rk', true, {at: {x: 400, y: 0}}));
  assert.deepEqual(d.racks[0].patch, {collapsed: true, x: 400, y: 0});
  const sc = scene(d);
  assert.ok(!sc.cards.some((c) => c.id === 'desk' || c.id === 'dsp'));
  const rc = sc.cardById['rack:rk'];
  assert.equal(rc.kind, 'rack');
  assert.equal(sc.cardById.desk, rc);
  assert.equal(sc.memberOf.dsp, 'rack:rk');
  // 12U: every slot listed (no compression), top U first
  assert.equal(rc.layout.rows.length, 12);
  assert.equal(rc.layout.rows[0].hi, 12);
  assert.equal(rc.layout.rows[11].hi, 1);
  assert.equal(rc.layout.totals.used_u, 4);
  const desk = rc.layout.blocks.find((b) => b.id === 'desk');
  assert.equal(desk.range, '10\u201312');
  assert.equal(desk.h, 3 * 22 - 2);
  // internal desk -> dsp wire is hidden and counted
  assert.equal(sc.wires.length, 2);
  assert.equal(sc.internal['rack:rk'], 1);
  const c1 = sc.wires.find((w) => w.id === 'c1');
  const slot = rc.slotRows.desk;
  assert.equal(c1.b.y, rc.y + slot.y + 11);
  assert.equal(c1.b.x, rc.x); // mic sits to the left
  assert.ok(sc.wiresByDevice['rack:rk'].includes('c1') && sc.wiresByDevice['rack:rk'].includes('c3'));
  // dragging the rack card re-anchors its wires through the member slots
  rc.x += 100;
  pv.updateWires(sc, ['rack:rk']);
  assert.equal(c1.b.x, rc.x);
  assert.equal(c1.b.y, rc.y + slot.y + 11);
});

test('rack card hit testing finds the slot and the member', () => {
  const d = apply(doc(), fr.rackToggleOps(doc(), 'rk', true, {at: {x: 0, y: 0}}));
  const rc = scene(d).cardById['rack:rk'];
  const b = rc.layout.blocks.find((x) => x.id === 'dsp');
  const h = fr.rackHit(rc, b.x + 5, b.y + 5);
  assert.equal(h.member, 'dsp');
  assert.equal(h.u, 2);
  const empty = rc.layout.rows.find((r) => r.hi === 5);
  assert.deepEqual([fr.rackHit(rc, 40, empty.y + 3).u, fr.rackHit(rc, 40, empty.y + 3).member], [5, null]);
  assert.equal(fr.rackHit(rc, 40, 10), null);
});

test('tall racks compress empty runs into one free row', () => {
  const d = doc();
  d.devices[3].rack = {id: 'big', u: 1, height: 2};
  d.racks[1].patch = {collapsed: true, x: 0, y: 600};
  const rc = scene(d).cardById['rack:big'];
  const gaps = rc.layout.rows.filter((r) => r.kind === 'gap');
  assert.equal(gaps.length, 1);
  assert.deepEqual([gaps[0].hi, gaps[0].lo], [24, 3]);
  assert.equal(rc.layout.rows.length, 3);
});

test('half-width neighbours share a U side by side', () => {
  const d = doc();
  d.devices[1].rack = {id: 'rk', u: 5, height: 1, side: 'left'};
  d.devices[2].rack = {id: 'rk', u: 5, height: 1, side: 'right'};
  const L = fr.rackLayout(d, d.racks[0]);
  const a = L.blocks.find((b) => b.id === 'desk'), b = L.blocks.find((x) => x.id === 'dsp');
  assert.equal(a.y, b.y);
  assert.ok(a.x < b.x && a.x + a.w <= b.x);
});

test('expand fans out unplaced members from the rack spot and clears collapsed', () => {
  let d = doc();
  delete d.devices[2].patch;
  d.racks[0].patch = {collapsed: true, x: 640, y: 80};
  const ops = fr.rackToggleOps(d, 'rk', false);
  d = apply(d, ops);
  assert.deepEqual(d.racks[0].patch, {x: 640, y: 80});
  assert.deepEqual(d.devices[2].patch, {x: 640, y: 80});
  assert.deepEqual(d.devices[1].patch, {x: 400, y: 0}); // placed members stay put
});

test('dropping a device on a slot places it with its top at that U, else first fit', () => {
  const d = doc();
  let r = fr.rackDropOps(d, 'amp', 'rk', 7);
  assert.equal(r.u, 7);
  assert.deepEqual(r.ops[0].value.rack.id, 'rk');
  // the desk covers 10..12; dropping a 1U onto 11 is refused there and goes to the first free U from the top
  r = fr.rackDropOps(d, 'amp', 'rk', 11);
  assert.equal(r.u, 9);
  const full = doc();
  full.racks[0].units = 4;
  full.devices[1].rack = {id: 'rk', u: 1, height: 4};
  assert.equal(fr.rackDropOps(full, 'amp', 'rk', 2).reason, 'full');
  assert.equal(fr.rackDropOps(d, 'dsp', 'rk', 2).reason, 'same');
});

test('rack card positions move through racks[].patch; devices through devices[].patch', () => {
  const ops = fr.moveOps(doc(), {'rack:rk': {x: 13, y: 21}, mic: {x: 5, y: 5}});
  assert.deepEqual(ops.find((o) => o.coll === 'racks'), {op: 'merge', coll: 'racks', id: 'rk', value: {patch: {x: 16, y: 24}}});
  assert.deepEqual(ops.find((o) => o.coll === 'devices').value, {patch: {x: 8, y: 8}});
});

test('group frames: create, frame, rename, remove frame, ungroup', () => {
  let d = doc();
  const r = fr.groupOps(d, 'main', ['mic', 'amp', 'far'], {label: 'Front'});
  assert.equal(r.id, 'B');
  d = apply(d, r.ops);
  assert.deepEqual(d.rooms[0].flow.groups[1], {id: 'B', label: 'Front', side: 'left', frame: true});
  assert.equal(d.devices[0].flow.group, 'B');
  assert.equal(d.devices[4].flow, undefined); // other room
  let sc = scene(d);
  const f = sc.frames.find((x) => x.kind === 'group');
  assert.deepEqual(f.members.sort(), ['amp', 'mic']);
  assert.equal(f.label, 'Front');
  // un-framed map groups draw nothing
  assert.equal(sc.frames.filter((x) => x.kind === 'group').length, 1);
  assert.equal(sc.frames[0].kind, 'group'); // groups under racks
  d = apply(d, fr.renameGroupOps(d, 'main', 'B', 'Downstage'));
  assert.equal(d.rooms[0].flow.groups[1].label, 'Downstage');
  const kept = apply(d, fr.ungroupOps(d, 'main', 'B', true));
  assert.equal(kept.rooms[0].flow.groups[1].frame, undefined);
  assert.equal(kept.devices[0].flow.group, 'B');
  d = apply(d, fr.ungroupOps(d, 'main', 'B'));
  assert.equal(d.rooms[0].flow.groups.length, 1);
  assert.equal(d.devices[0].flow.group, undefined);
  sc = scene(d, {frames: false});
  assert.ok(!sc.frames.some((x) => x.kind === 'group'));
});

test('a group frame takes in a collapsed rack holding a member', () => {
  let d = apply(doc(), fr.groupOps(doc(), 'main', ['mic', 'desk']).ops);
  d = apply(d, fr.rackToggleOps(d, 'rk', true, {at: {x: 400, y: 0}}));
  const f = scene(d).frames.find((x) => x.kind === 'group');
  assert.deepEqual(f.members.sort(), ['mic', 'rack:rk']);
});

test('newGroupId skips used letters', () => {
  assert.equal(fr.newGroupId({flow: {groups: [{id: 'A'}, {id: 'B'}]}}), 'C');
  const all = [];
  for (let i = 0; i < 26; i++) all.push({id: String.fromCharCode(65 + i)});
  assert.equal(fr.newGroupId({flow: {groups: all}}), 'G27');
});

test('system tabs, new system, rename, move devices', () => {
  const d = doc();
  const tabs = fr.systemTabs(d, 'main');
  assert.deepEqual(tabs.map((t) => [t.id, t.name, t.count]), [['', 'All', 4], ['main-audio', 'Audio', 2], ['main-video', 'Video', 1]]);
  assert.equal(fr.systemTabs(d, '*').find((t) => t.id === 'side-audio').name, 'Audio \u00b7 Side');
  const n = fr.newSystemOps(d, 'main', 'Audio');
  assert.equal(n.id, 'main-audio-2');
  assert.deepEqual(n.ops[0].value, {id: 'main-audio-2', room: 'main', discipline: 'other', name: 'Audio'});
  assert.equal(fr.newSystemOps(d, 'main', 'Desk', {discipline: 'audio'}).ops[0].value.discipline, 'audio');
  assert.deepEqual(fr.newSystemOps(d, 'nope', 'X').ops, []);
  assert.deepEqual(fr.renameSystemOps(d, 'main-video', 'Projection')[0].value, {name: 'Projection'});
  assert.deepEqual(fr.renameSystemOps(d, 'main-video', 'Video'), []);
  const mv = fr.setSystemOps(d, ['mic', 'dsp'], 'main-video');
  assert.equal(mv.length, 2);
  assert.deepEqual(fr.setSystemOps(d, ['mic'], '')[0].value, {system: null});
});

test('collapsed I/O: a header-only card, wires on the header', () => {
  const sc = pv.buildScene(doc(), null, {}, {room: 'main'}, {collapsed: new Set(['mic'])});
  const mic = sc.cardById.mic;
  assert.equal(mic.layout.rows.length, 0);
  assert.ok(mic.layout.collapsed);
  assert.equal(mic.h, pv.GEOM.headerH + 4);
  const c1 = sc.wires.find((w) => w.id === 'c1');
  assert.equal(c1.a.y, mic.y + pv.GEOM.headerH / 2);
});

test('system-filtered collapsed rack: right-angle wires start and end on the member slots (FR-PV-23)', () => {
  const d = apply(doc(), fr.rackToggleOps(doc(), 'rk', true, {at: {x: 400, y: 0}}));
  const sc = fr.decorateScene(pv.buildScene(d, null, {}, {room: 'main', system: 'main-audio'}, {}), d, {room: 'main'});
  assert.ok(!sc.cards.some((c) => c.id === 'amp'), 'other systems are left out');
  const rc = sc.cardById['rack:rk'];
  assert.deepEqual(rc.members, ['desk']);
  const c1 = sc.wires.find((w) => w.id === 'c1');
  const path = pv.wirePath(c1.a, c1.b, 'angles');
  assert.doesNotMatch(path, / C /);
  const pts = pv.wireCorners(c1.a, c1.b);
  assert.deepEqual(pts[pts.length - 1], {x: rc.x, y: rc.y + rc.slotRows.desk.y + 11}, 'ends on the desk slot row');
  assert.ok(path.endsWith(rc.x + ' ' + (rc.y + rc.slotRows.desk.y + 11)));
  for (let i = 1; i < pts.length; i++) {
    assert.ok(pts[i].x === pts[i - 1].x || pts[i].y === pts[i - 1].y, 'every leg is horizontal or vertical');
  }
});

test('label bands never collide: the larger frame lifts above the smaller one', () => {
  const sc = scene(apply(doc(), fr.groupOps(doc(), 'main', ['desk', 'dsp']).ops));
  const g = sc.frames.find((x) => x.kind === 'group');
  const r = sc.frames.find((x) => x.kind === 'rack');
  assert.ok(r.x >= g.x && r.x + r.w <= g.x + g.w, 'the rack frame sits inside the group frame');
  assert.ok(g.y + fr.FRAME.labelH <= r.y, 'group label band above the rack label band');
  assert.ok(g.lift > 0 && r.lift === 0);
  assert.ok(g.y + g.h >= r.y + r.h, 'the group still wraps the rack frame');
  // two side-by-side frames that do not overlap keep their spots
  const fs = fr.liftLabels([{id: 'a', x: 0, y: 0, w: 100, h: 100}, {id: 'b', x: 200, y: 0, w: 300, h: 300}]);
  assert.deepEqual(fs.map((f) => f.y), [0, 0]);
});
