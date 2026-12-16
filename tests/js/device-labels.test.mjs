// Device label presets in Schedules › Labels (SPEC FR-QR-05, FR-QR-07): preset grouping and the sheet start position.
import test from 'node:test';
import assert from 'node:assert/strict';
import {labelPresetGroups, labelSkip, presetOptionText} from '../../fathom/static/js/schedules.js';

const AVERY = {id: 'avery-5160', label: 'Avery 5160 / 8160 sheet', width_mm: 66.675, height_mm: 25.4, printer: 'sheet',
  sheet: {per_page: 30, cols: 3, rows: 10}};
const BRADY = [
  {id: 'm511-1x0.5', label: '1x0.5', width_mm: 25.4, height_mm: 12.7, printer: 'brady-m511', sheet: null},
  {id: 'm511-1x1', label: '1x1', width_mm: 25.4, height_mm: 25.4, printer: 'brady-m511', sheet: null},
];

test('presets group by printer, Brady first, server order kept', () => {
  const g = labelPresetGroups(BRADY.concat([AVERY]));
  assert.deepEqual(g.map((x) => x.label), ['Brady M511 cartridges', 'Sheet labels (laser / inkjet)']);
  assert.deepEqual(g[0].presets.map((p) => p.id), ['m511-1x0.5', 'm511-1x1']);
  assert.deepEqual(g[1].presets.map((p) => p.id), ['avery-5160']);
});

test('empty groups are dropped; a preset without printer joins the first group', () => {
  assert.deepEqual(labelPresetGroups(BRADY).map((x) => x.label), ['Brady M511 cartridges']);
  assert.deepEqual(labelPresetGroups([{id: 'old', label: 'Old', width_mm: 1, height_mm: 1}])[0].presets.map((p) => p.id), ['old']);
  assert.deepEqual(labelPresetGroups(null), []);
});

test('start position → skip for sheets only, clamped to the page', () => {
  assert.equal(labelSkip(AVERY, 1), 0);
  assert.equal(labelSkip(AVERY, '5'), 4);
  assert.equal(labelSkip(AVERY, 30), 29);
  assert.equal(labelSkip(AVERY, 99), 29);
  for (const bad of [0, -3, '', 'x', null, undefined]) assert.equal(labelSkip(AVERY, bad), 0, String(bad));
  assert.equal(labelSkip(BRADY[0], 5), 0, 'cartridges have no start position');
  assert.equal(labelSkip(null, 5), 0);
});

test('option text shows the exact size', () => {
  assert.equal(presetOptionText(AVERY), 'Avery 5160 / 8160 sheet \u2014 66.675\u00d725.4 mm');
});
