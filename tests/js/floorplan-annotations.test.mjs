// Plan annotations (FR-PLAN-18, SPEC §4.3.11, §6.7) against js/floorplan-core.js.
// The shared numbers come from tests/fixtures/annotation_contract.json (also read by
// tests/test_floorplan_annotations.py against fathom/schema.py and fathom/floorplan.py).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import * as fp from '../../fathom/static/js/floorplan-core.js';

const CONTRACT = JSON.parse(readFileSync(fileURLToPath(new URL('../fixtures/annotation_contract.json', import.meta.url)), 'utf8'));

const PLAN = {id: 'fp-a', name: 'A', room: 'main', image: {attachment: 'att-1', kind: 'svg', width: 2000, height: 1000}, markers: []};

function doc(annotations) {
  const p = Object.assign({}, PLAN);
  if (annotations) p.annotations = annotations;
  return {floorplans: [p], attachments: [{id: 'att-img', name: 'photo.png', file: 'files/att-img-photo.png', mime: 'image/png', kind: 'photo'}]};
}

// Applies the merge op the builders emit (replace the whole annotations list).
function apply(d, ops) {
  const out = JSON.parse(JSON.stringify(d));
  for (const o of ops) {
    assert.equal(o.op, 'merge');
    assert.equal(o.coll, 'floorplans');
    assert.deepEqual(Object.keys(o.value), ['annotations']);
    const p = out.floorplans.find((x) => x.id === o.id);
    p.annotations = JSON.parse(JSON.stringify(o.value.annotations));
  }
  return out;
}
const annos = (d) => d.floorplans[0].annotations || [];

test('contract: types, palette, sizes and strokes match the shared fixture', () => {
  assert.deepEqual(fp.ANNOTATION_TYPES, CONTRACT.types);
  assert.deepEqual(fp.ANNOTATION_COLORS, CONTRACT.colors);
  assert.deepEqual(fp.TEXT_SIZES, CONTRACT.text_sizes);
  assert.deepEqual(fp.STROKES, CONTRACT.strokes);
  assert.equal(fp.NOTE_COLOR, CONTRACT.note_color);
  assert.equal(fp.MARK_COLOR, CONTRACT.mark_color);
  for (const c of fp.ANNOTATION_COLORS) assert.ok(fp.ANNOTATION_COLOR_NAMES[c], 'every colour has a name: ' + c);
  for (const t of fp.ANNOTATION_TYPES) assert.ok(fp.ANNOTATION_LABELS[t], 'every type has a label: ' + t);
  assert.deepEqual(fp.SHAPE_TYPES, CONTRACT.shape_types);
  assert.deepEqual(fp.ROTATIONS, CONTRACT.rotations);
  assert.deepEqual(fp.GRID_PRESETS, CONTRACT.grid_presets);
  assert.deepEqual([fp.GRID_MIN, fp.GRID_MAX], CONTRACT.grid_bounds);
});

test('shapePath draws triangles, half circles (each quarter turn) and polygons like plan_svg', () => {
  const [w, h] = CONTRACT.shape_paths.plan;
  for (const c of CONTRACT.shape_paths.cases) assert.equal(fp.shapePath(c.annotation, w, h), c.d, JSON.stringify(c.annotation));
  assert.equal(fp.shapePath({type: 'box', x: 0, y: 0, w: 1, h: 1}, w, h), '', 'boxes and circles are rect / ellipse');
  assert.equal(fp.shapePath({type: 'polygon', points: [[0, 0], [1, 1]]}, w, h), '', 'a polygon needs three corners');
});

test('triangles, half circles and polygons: clean, rotate, move and resize', () => {
  let d = doc();
  const t = fp.addAnnotationOps(d, 'fp-a', {type: 'triangle', x: 0.1, y: 0.1, w: 0.2, h: 0.2, rotation: 90, fill: true, points: [[0, 0]]});
  d = apply(d, t.ops);
  assert.deepEqual(annos(d)[0], {id: t.id, type: 'triangle', x: 0.1, y: 0.1, w: 0.2, h: 0.2, color: fp.MARK_COLOR, stroke: 'medium', fill: true, rotation: 90});
  const hc = fp.addAnnotationOps(d, 'fp-a', {type: 'halfcircle', x: 0.5, y: 0.5, w: 0.2, h: 0.1, rotation: 45});
  d = apply(d, hc.ops);
  assert.equal(annos(d)[1].rotation, undefined, 'only quarter turns; 0 and bad values are left out');
  d = apply(d, fp.updateAnnotationOps(d, 'fp-a', hc.id, {rotation: 270}));
  assert.equal(annos(d)[1].rotation, 270);
  d = apply(d, fp.updateAnnotationOps(d, 'fp-a', hc.id, {rotation: 0}));
  assert.equal('rotation' in annos(d)[1], false, 'rotation 0 is the default');
  assert.equal(fp.cleanAnnotation({id: 'an-1', type: 'box', x: 0, y: 0, w: 0.1, h: 0.1, rotation: 90}).rotation, undefined, 'boxes do not turn');

  assert.deepEqual(fp.addAnnotationOps(d, 'fp-a', {type: 'polygon', points: [[0.1, 0.1], [0.2, 0.2]]}).ops, [], 'two corners are not a polygon');
  const pg = fp.addAnnotationOps(d, 'fp-a', {type: 'polygon', points: [[0.1, 0.1], [0.4, 0.1], [0.25, 0.4]], fill: true, stroke: 'thick', x: 3});
  d = apply(d, pg.ops);
  const poly = annos(d)[2];
  assert.deepEqual(poly, {id: pg.id, type: 'polygon', points: [[0.1, 0.1], [0.4, 0.1], [0.25, 0.4]], color: fp.MARK_COLOR, stroke: 'thick', fill: true});
  assert.equal(fp.isPointed(poly), true);
  assert.deepEqual(fp.annotationBox(poly), {x: 0.1, y: 0.1, w: 0.30000000000000004, h: 0.30000000000000004});
  d = apply(d, fp.moveAnnotationOps(d, 'fp-a', pg.id, 0.1, 0.1));
  assert.deepEqual(annos(d)[2].points, [[0.2, 0.2], [0.5, 0.2], [0.35, 0.5]], 'moving shifts every corner');
  const big = fp.resizeAnnotation(annos(d)[2], {x: 0.2, y: 0.2, w: 0.6, h: 0.6});
  assert.deepEqual(big.points, [[0.2, 0.2], [0.8, 0.2], [0.5, 0.8]], 'resizing scales the corners');
});

test('grid: presets, parsing, geometry from the calibration and the merge op', () => {
  assert.deepEqual(fp.parseGridKey('1 ft'), {size: 1, unit: 'ft'});
  assert.deepEqual(fp.parseGridKey('0.5m'), {size: 0.5, unit: 'm'});
  assert.equal(fp.parseGridKey('2 yd'), null);
  assert.equal(fp.gridKey({size: 10, unit: 'ft'}), '10 ft');
  assert.equal(fp.gridOf({grid: {size: 0, unit: 'm'}}), null);
  assert.equal(fp.gridOf({grid: {size: 2000, unit: 'm'}}), null);
  // 2000 px wide; 20 ft between x = 0.1 and 0.5 -> 800 px per 20 ft -> 40 px per foot.
  const plan = Object.assign({}, PLAN, {calibration: {p1: [0.1, 0.2], p2: [0.5, 0.2], distance: 20, unit: 'ft'}});
  assert.equal(fp.gridGeometry(plan), null, 'no grid set');
  const g = fp.gridGeometry(Object.assign({}, plan, {grid: {size: 1, unit: 'ft'}}));
  assert.ok(Math.abs(g.step - 40) < 1e-9, 'one foot is 40 px: ' + g.step);
  assert.deepEqual([g.x0, g.y0], [200, 200], 'lines run through the first calibration point');
  const m = fp.gridGeometry(Object.assign({}, plan, {grid: {size: 1, unit: 'm'}}));
  assert.ok(Math.abs(m.step - 40 / 0.3048) < 1e-9, 'one metre in px');
  assert.equal(fp.gridGeometry(Object.assign({}, PLAN, {grid: {size: 1, unit: 'm'}})), null, 'uncalibrated: no grid');

  const d = {floorplans: [plan]};
  assert.deepEqual(fp.gridOps(d, 'fp-a', {size: 1, unit: 'ft'}), [{op: 'merge', coll: 'floorplans', id: 'fp-a', value: {grid: {size: 1, unit: 'ft'}}}]);
  assert.deepEqual(fp.gridOps(d, 'fp-a', null), [], 'already off');
  assert.deepEqual(fp.gridOps(d, 'fp-a', {size: -1, unit: 'ft'}), [], 'invalid grid writes nothing');
  const on = {floorplans: [Object.assign({}, plan, {grid: {size: 1, unit: 'ft'}})]};
  assert.deepEqual(fp.gridOps(on, 'fp-a', {size: 1, unit: 'ft'}), [], 'unchanged');
  assert.deepEqual(fp.gridOps(on, 'fp-a', null), [{op: 'merge', coll: 'floorplans', id: 'fp-a', value: {grid: null}}]);
});

test('addAnnotationOps adds tidy per-type annotations with an an-xxxxxxxx id', () => {
  let d = doc();
  const t = fp.addAnnotationOps(d, 'fp-a', {type: 'text', x: 0.1, y: 0.2, w: 0.3, h: 0.9, text: 'FOH', size: 'l', color: '#3E8EF7', stroke: 'thick', fill: true});
  assert.match(t.id, /^an-[0-9a-f]{8}$/);
  d = apply(d, t.ops);
  assert.deepEqual(annos(d)[0], {id: t.id, type: 'text', x: 0.1, y: 0.2, w: 0.3, text: 'FOH', size: 'l', color: '#3e8ef7'}, 'text has no h, stroke or fill; colour lower-cased');
  const n = fp.addAnnotationOps(d, 'fp-a', {type: 'note', x: 0.5, y: 0.5, w: 0.1, h: 0.1});
  d = apply(d, n.ops);
  assert.deepEqual(annos(d)[1], {id: n.id, type: 'note', x: 0.5, y: 0.5, w: 0.1, h: 0.1, text: '', size: 'm', color: fp.NOTE_COLOR}, 'an empty note is fine; yellow by default');
  const b = fp.addAnnotationOps(d, 'fp-a', {type: 'box', x: 0.2, y: 0.2, w: 0.1, h: 0.1, fill: true, size: 'xl', text: 'x'});
  d = apply(d, b.ops);
  assert.deepEqual(annos(d)[2], {id: b.id, type: 'box', x: 0.2, y: 0.2, w: 0.1, h: 0.1, color: fp.MARK_COLOR, stroke: 'medium', fill: true});
  const c = fp.addAnnotationOps(d, 'fp-a', {type: 'circle', x: 1.5, y: -1, w: 0, h: 0, stroke: 'bogus', color: 'red'});
  d = apply(d, c.ops);
  assert.deepEqual(annos(d)[3], {id: c.id, type: 'circle', x: 1, y: 0, w: fp.MIN_ANNOTATION, h: fp.MIN_ANNOTATION, color: fp.MARK_COLOR, stroke: 'medium'}, 'clamped; bad enums fall back');
  const dr = fp.addAnnotationOps(d, 'fp-a', {type: 'draw', points: [[0.1, 0.1], {x: 0.2, y: 0.3}, [0.2, 0.3], [2, 2]], stroke: 'thin', x: 9});
  d = apply(d, dr.ops);
  assert.deepEqual(annos(d)[4], {id: dr.id, type: 'draw', points: [[0.1, 0.1], [0.2, 0.3], [1, 1]], color: fp.MARK_COLOR, stroke: 'thin'}, 'points clamped, duplicates dropped');
  const im = fp.addAnnotationOps(d, 'fp-a', {type: 'image', x: 0.6, y: 0.6, w: 0.2, h: 0.2, attachment: 'att-img', color: '#ffffff'});
  d = apply(d, im.ops);
  assert.deepEqual(annos(d)[5], {id: im.id, type: 'image', x: 0.6, y: 0.6, w: 0.2, h: 0.2, attachment: 'att-img'}, 'images carry no colour');
  assert.equal(new Set(annos(d).map((a) => a.id)).size, 6, 'ids are unique');
  assert.deepEqual(fp.annotationAttachments(d), {'att-img': ['fp-a']});
});

test('addAnnotationOps refuses what cannot be drawn', () => {
  const d = doc();
  assert.deepEqual(fp.addAnnotationOps(d, 'fp-a', {type: 'text', x: 0, y: 0, text: '   '}).ops, [], 'empty text');
  assert.deepEqual(fp.addAnnotationOps(d, 'fp-a', {type: 'draw', points: [[0.1, 0.1]]}).ops, [], 'one point');
  assert.deepEqual(fp.addAnnotationOps(d, 'fp-a', {type: 'image', x: 0, y: 0}).ops, [], 'image without attachment');
  assert.deepEqual(fp.addAnnotationOps(d, 'fp-a', {type: 'arrow', x: 0, y: 0}).ops, [], 'unknown type');
  assert.deepEqual(fp.addAnnotationOps(d, 'fp-nope', {type: 'note', x: 0, y: 0}).ops, [], 'unknown plan');
  const long = fp.addAnnotationOps(d, 'fp-a', {type: 'note', x: 0, y: 0, text: 'x'.repeat(fp.MAX_TEXT + 50)});
  assert.equal(annos(apply(d, long.ops))[0].text.length, fp.MAX_TEXT, 'text capped');
});

test('update / delete / move / resize', () => {
  let d = doc([
    {id: 'an-00000001', type: 'text', x: 0.1, y: 0.1, w: 0.3, text: 'A', size: 'm', color: '#e5484d'},
    {id: 'an-00000002', type: 'box', x: 0.8, y: 0.8, w: 0.1, h: 0.1, color: '#e5484d', stroke: 'medium'},
    {id: 'an-00000003', type: 'draw', points: [[0.1, 0.5], [0.3, 0.7]], color: '#e5484d', stroke: 'medium'},
    {id: 'an-00000004', type: 'image', x: 0.4, y: 0.4, w: 0.2, h: 0.1, attachment: 'att-img'},
  ]);
  assert.deepEqual(fp.updateAnnotationOps(d, 'fp-a', 'an-00000001', {text: 'A'}), [], 'no change, no op');
  d = apply(d, fp.updateAnnotationOps(d, 'fp-a', 'an-00000002', {color: '#30a46c', fill: true, type: 'circle', id: 'x'}));
  assert.deepEqual(fp.annotationById(d.floorplans[0], 'an-00000002'), {id: 'an-00000002', type: 'box', x: 0.8, y: 0.8, w: 0.1, h: 0.1, color: '#30a46c', stroke: 'medium', fill: true}, 'id and type are fixed');
  d = apply(d, fp.updateAnnotationOps(d, 'fp-a', 'an-00000002', {fill: false}));
  assert.equal('fill' in fp.annotationById(d.floorplans[0], 'an-00000002'), false, 'fill false is dropped');
  // moving keeps the whole box on the plan
  d = apply(d, fp.moveAnnotationOps(d, 'fp-a', 'an-00000002', 0.5, -0.05));
  const box = fp.annotationById(d.floorplans[0], 'an-00000002');
  assert.equal(box.x, 0.9);
  assert.equal(box.y, 0.75);
  d = apply(d, fp.moveAnnotationOps(d, 'fp-a', 'an-00000003', -0.2, 0.1));
  assert.deepEqual(fp.annotationById(d.floorplans[0], 'an-00000003').points, [[0, 0.6], [0.2, 0.8]], 'drawings move every point, clamped as a whole');
  // resize: drawings scale, text changes width only, images keep their aspect
  const dr = fp.resizeAnnotation(fp.annotationById(d.floorplans[0], 'an-00000003'), {x: 0, y: 0.6, w: 0.4, h: 0.1});
  assert.deepEqual(dr.points, [[0, 0.6], [0.4, 0.7]]);
  const tx = fp.resizeAnnotation(fp.annotationById(d.floorplans[0], 'an-00000001'), {x: 0.1, y: 0.1, w: 0.5, h: 0.5});
  assert.equal(tx.w, 0.5);
  assert.equal('h' in tx, false);
  const img = fp.annotationById(d.floorplans[0], 'an-00000004');
  const big = fp.resizeAnnotation(img, {x: 0.4, y: 0.4, w: 0.4, h: 0.05}, img.w / img.h);
  assert.deepEqual([big.w, big.h], [0.4, 0.2]);
  const capped = fp.resizeAnnotation(img, {x: 0.4, y: 0.4, w: 0.6, h: 0}, img.w / img.h);
  assert.ok(capped.y + capped.h <= 1 + 1e-9 && Math.abs(capped.w / capped.h - 2) < 1e-6, 'aspect kept inside the plan');
  const tiny = fp.resizeAnnotation(img, {x: 0.4, y: 0.4, w: -1, h: -1});
  assert.deepEqual([tiny.w, tiny.h], [fp.MIN_ANNOTATION, fp.MIN_ANNOTATION]);
  // clearing a text deletes it; delete removes one
  d = apply(d, fp.updateAnnotationOps(d, 'fp-a', 'an-00000001', {text: ' '}));
  assert.equal(fp.annotationById(d.floorplans[0], 'an-00000001'), null);
  d = apply(d, fp.deleteAnnotationOps(d, 'fp-a', 'an-00000004'));
  assert.deepEqual(annos(d).map((a) => a.id), ['an-00000002', 'an-00000003']);
  assert.deepEqual(fp.deleteAnnotationOps(d, 'fp-a', 'an-nope'), []);
  assert.deepEqual(fp.updateAnnotationOps(d, 'fp-a', 'an-nope', {text: 'x'}), []);
});

test('geometry helpers: box, sizes, ink, rect from a drag, stroke simplification', () => {
  assert.deepEqual(fp.annotationBox({type: 'draw', points: [[0.2, 0.4], [0.1, 0.6], [0.3, 0.5]]}), {x: 0.1, y: 0.4, w: 0.19999999999999998, h: 0.19999999999999996});
  assert.deepEqual(fp.annotationBox({type: 'text', x: 0.1, y: 0.2, w: 0.3, h: 9}), {x: 0.1, y: 0.2, w: 0.3, h: 0});
  assert.equal(fp.textSizePx(PLAN, 'm'), 20, 'fraction of the shorter side (1000 px)');
  assert.equal(fp.textSizePx(PLAN, 'nope'), 20);
  assert.equal(fp.strokePx(PLAN, 'thick'), 8);
  assert.equal(fp.inkOn('#f7d154'), '#1b1f2a', 'dark ink on yellow');
  assert.equal(fp.inkOn('#1b1f2a'), '#ffffff', 'white ink on black');
  assert.equal(fp.inkOn('bogus'), '#1b1f2a');
  assert.deepEqual(fp.rectFromPoints({x: 0.5, y: 0.6}, {x: 0.2, y: 1.4}), {x: 0.2, y: 0.6, w: 0.3, h: 0.4});
  const line = [];
  for (let i = 0; i <= 50; i++) line.push([i / 50, 0.5 + (i % 2 ? 0.0001 : 0)]);
  assert.deepEqual(fp.simplifyStroke(line, 0.001), [[0, 0.5], [1, 0.5]], 'jitter below the tolerance collapses to the end points');
  const corner = fp.simplifyStroke([[0, 0], [0.25, 0], [0.5, 0], [0.5, 0.25], [0.5, 0.5]], 0.001);
  assert.deepEqual(corner, [[0, 0], [0.5, 0], [0.5, 0.5]], 'corners stay');
  const many = [];
  for (let i = 0; i < 2000; i++) many.push([Math.random(), Math.random()]);
  const cleaned = fp.cleanAnnotation({id: 'an-1', type: 'draw', points: many});
  assert.ok(cleaned.points.length <= fp.MAX_STROKE_POINTS, 'long strokes are capped');
});
