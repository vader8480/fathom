// js/ledwall-core.js: LED wall form parsing, summary maths, panel labels, pixel map SVG, the device
// template / edit ops (count = columns × rows) and the project panel list (SPEC §4.3.8, §6.13.12).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadModule } from './fixtures/helpers.mjs';

const { mod: lw, error } = await loadModule('js/ledwall-core.js', 'ledwall');
const mc = (await loadModule('js/model-core.js', 'W5')).mod;
if (error) test('ledwall-core.js imports in Node', () => { throw error; });
const T = (name, fn) => test(name, { skip: error ? 'ledwall-core.js failed to import' : false }, fn);

const FORM = { model: 'Test Panel 500', manufacturer: 'Acme', px_w: '128', px_h: '128', width_mm: '500', height_mm: '500',
  power_max_w: '150', power_typ_w: '', weight_kg: '7.5', columns: '12', rows: '6', canvas_w: '', canvas_h: '', x: '', y: '' };

T('readWall: valid form → led_wall object; blank optional specs stay out', () => {
  const r = lw.readWall(FORM);
  assert.deepEqual(r.errors, {});
  assert.deepEqual(r.wall, {
    panel: { model: 'Test Panel 500', manufacturer: 'Acme', px_w: 128, px_h: 128, width_mm: 500, height_mm: 500, power_max_w: 150, weight_kg: 7.5 },
    columns: 12, rows: 6,
  });
  assert.ok(!('power_typ_w' in r.wall.panel), 'nothing is guessed for a blank spec');
});

T('readWall: required fields, whole numbers and ranges are enforced', () => {
  const r = lw.readWall(Object.assign({}, FORM, { model: ' ', px_w: '12.5', columns: '0', rows: '201', width_mm: '-3' }));
  assert.equal(r.wall, null);
  assert.deepEqual(Object.keys(r.errors).sort(), ['columns', 'model', 'px_w', 'rows', 'width_mm']);
  assert.match(r.errors.model, /required/);
  assert.match(r.errors.px_w, /whole number/);
  assert.match(r.errors.rows, /1 to 200/);
  assert.match(r.errors.width_mm, /above 0/);
  assert.equal(lw.readWall(Object.assign({}, FORM, { px_h: '' })).errors.px_h, 'Pixels high is required');
});

T('readWall: canvas and offset are kept only when set; offset 0 is allowed', () => {
  const r = lw.readWall(Object.assign({}, FORM, { canvas_w: '3840', canvas_h: '2160', x: '0', y: '64' }));
  assert.deepEqual(r.wall.canvas, { width: 3840, height: 2160, y: 64 });
  assert.equal(lw.readWall(Object.assign({}, FORM, { x: '-1' })).errors.x, 'Offset X (px) must be a whole number from 0 to 65535');
});

T('wallForm round-trips a stored wall', () => {
  const wall = lw.readWall(Object.assign({}, FORM, { canvas_w: '3840', y: '8' })).wall;
  assert.deepEqual(lw.readWall(lw.wallForm(wall)).wall, wall);
  assert.equal(lw.wallForm(null).columns, '');
});

T('wallSummary: resolution, aspect, size, pitch, power and weight multiply by panels', () => {
  const s = lw.wallSummary(lw.readWall(FORM).wall);
  assert.equal(s.panels, 72);
  assert.equal(s.px_w, 1536);
  assert.equal(s.px_h, 768);
  assert.equal(s.pixels, 1536 * 768);
  assert.equal(s.aspect, '2:1');
  assert.equal(s.ratio, 2);
  assert.equal(s.width_mm, 6000);
  assert.equal(s.height_mm, 3000);
  assert.equal(s.area_m2, 18);
  assert.equal(s.pitch_x_mm, 3.906);
  assert.equal(s.power_max_w, 10800);
  assert.equal(s.power_typ_w, null, 'unknown stays unknown');
  assert.equal(s.weight_kg, 540);
  assert.equal(s.canvas, null);
});

T('wallSummary: canvas fit and spill-over', () => {
  const base = lw.readWall(FORM).wall;
  const fit = lw.wallSummary(Object.assign({}, base, { canvas: { width: 1920, height: 1080, x: 100, y: 100 } })).canvas;
  assert.equal(fit.fits, true);
  const over = lw.wallSummary(Object.assign({}, base, { canvas: { width: 1920, height: 800, x: 400, y: 100 } })).canvas;
  assert.deepEqual([over.fits, over.over_x, over.over_y], [false, 16, 68]);
  const rows = lw.summaryRows(Object.assign({}, base, { canvas: { width: 1920, height: 800, x: 400, y: 100 } }), 'metric');
  const cv = rows.find((r) => r.key === 'canvas');
  assert.equal(cv.level, 'warn');
  assert.match(cv.value, /16 px wide and 68 px high/);
});

T('summaryRows: units and "not entered" for missing specs', () => {
  const wall = lw.readWall(Object.assign({}, FORM, { width_mm: '', height_mm: '', power_max_w: '', weight_kg: '' })).wall;
  const rows = Object.fromEntries(lw.summaryRows(wall, 'metric').map((r) => [r.key, r.value]));
  assert.equal(rows.panels, '72 (12 \u00d7 6)');
  assert.equal(rows.resolution, '1,536 \u00d7 768 px (1.18 MP)');
  assert.equal(rows.size, 'not entered');
  assert.equal(rows.pitch, 'not entered');
  assert.equal(rows.power_max, 'not entered');
  const imp = Object.fromEntries(lw.summaryRows(lw.readWall(FORM).wall, 'imperial').map((r) => [r.key, r.value]));
  assert.equal(imp.size, '19 ft 8.2 in \u00d7 9 ft 10.1 in (18 m\u00b2)');
  assert.equal(imp.power_max, '10.8 kW');
});

T('panel labels: spreadsheet columns, rows from the top', () => {
  assert.deepEqual([1, 26, 27, 52, 53, 702, 703].map(lw.columnLetters), ['A', 'Z', 'AA', 'AZ', 'BA', 'ZZ', 'AAA']);
  const cells = lw.panelCells({ panel: { px_w: 100, px_h: 50 }, columns: 3, rows: 2, canvas: { x: 10, y: 20 } });
  assert.equal(cells.length, 6);
  assert.deepEqual(cells[0], { col: 1, row: 1, label: 'A1', x: 10, y: 20, w: 100, h: 50 });
  assert.deepEqual(cells[5], { col: 3, row: 2, label: 'C2', x: 210, y: 70, w: 100, h: 50 });
});

T('pixelMapSvg: native-resolution raster, one labelled group per panel, escaped title', () => {
  const wall = lw.readWall(Object.assign({}, FORM, { columns: '3', rows: '2', canvas_w: '1920', canvas_h: '1080', x: '64' })).wall;
  const svg = lw.pixelMapSvg(wall, { title: 'Main <wall> & co' });
  assert.match(svg, /^<svg xmlns="http:\/\/www.w3.org\/2000\/svg" width="1920" height="1080" viewBox="0 0 1920 1080"/);
  assert.equal((svg.match(/class="lw-cell"/g) || []).length, 6);
  assert.match(svg, /data-panel="A1"><rect x="64" y="0" width="128" height="128"/);
  assert.match(svg, /data-panel="C2"><rect x="320" y="128"/);
  assert.match(svg, /Main &lt;wall&gt; &amp; co · 384 × 256 px · 3 × 2 panels/);
  assert.ok(svg.indexOf('<wall>') < 0);
  assert.match(svg, /stroke-dasharray/, 'the canvas edge is drawn');
  assert.deepEqual(lw.mapSize(wall), { width: 1920, height: 1080 });
  const spill = Object.assign({}, wall, { canvas: { width: 300, height: 200, x: 0, y: 0 } });
  assert.deepEqual(lw.mapSize(spill), { width: 384, height: 256 }, 'the raster grows to hold the wall');
});

T('pngAllowed: only below the browser canvas limit', () => {
  assert.equal(lw.pngAllowed({ panel: { px_w: 128, px_h: 128 }, columns: 10, rows: 10 }), true);
  assert.equal(lw.pngAllowed({ panel: { px_w: 1000, px_h: 128 }, columns: 17, rows: 1 }), false);
  assert.equal(lw.pngAllowed({ panel: { px_w: 256, px_h: 256 }, columns: 16, rows: 16 }), true, '4096 x 4096 is the total limit');
  assert.equal(lw.pngAllowed({ panel: { px_w: 256, px_h: 256 }, columns: 30, rows: 17 }), false, '7680 x 4352 is under the side limit but over 16.7 MP');
  assert.equal(lw.mapFilename({ id: 'main wall' }, 'png'), 'main-wall-pixel-map.png');
});

T('wallTemplate → addDeviceFromTemplateOps: display device, count = panels, led_wall stored, no ports', () => {
  const wall = lw.readWall(FORM).wall;
  const t = lw.wallTemplate('  Main LED wall ', wall);
  assert.deepEqual([t.name, t.kind, t.manufacturer, t.model, t.count], ['Main LED wall', 'display', 'Acme', 'Test Panel 500', 72]);
  const r = mc.addDeviceFromTemplateOps({ devices: [] }, t, { room: 'main' });
  const dev = r.ops[0].value;
  assert.equal(dev.count, 72);
  assert.deepEqual(dev.led_wall, wall);
  assert.deepEqual(dev.ports, []);
  assert.equal(dev.template, undefined);
  wall.columns = 1;
  assert.equal(dev.led_wall.columns, 12, 'the stored wall is a copy');
});

T('addDeviceFromTemplateOps: a plain template keeps ignoring template.count', () => {
  const r = mc.addDeviceFromTemplateOps({ devices: [] }, { name: 'Amp', kind: 'amp', count: 4, ports: [] }, {});
  assert.equal(r.ops[0].value.count, undefined);
  assert.equal(mc.addDeviceFromTemplateOps({ devices: [] }, { name: 'Amp', kind: 'amp', ports: [] }, { count: 3 }).ops[0].value.count, 3);
});

T('wallOps: edits keep count, manufacturer and model in step; other fields survive', () => {
  const dev = { id: 'w', name: 'Wall', kind: 'display', manufacturer: 'Acme', model: 'Old', count: 4, room: 'main', ports: [], inventory: { cost: 900 },
    led_wall: { panel: { model: 'Old', manufacturer: 'Acme', px_w: 64, px_h: 64 }, columns: 2, rows: 2 } };
  const wall = { panel: { model: 'New', px_w: 128, px_h: 128 }, columns: 5, rows: 3 };
  const ops = lw.wallOps(dev, wall);
  assert.equal(ops.length, 1);
  assert.equal(ops[0].op, 'put');
  const v = ops[0].value;
  assert.deepEqual([v.count, v.model, v.manufacturer, v.room, v.inventory.cost], [15, 'New', undefined, 'main', 900]);
  assert.equal(dev.count, 4, 'the input device is not mutated');
  const doc = mc.applyOps({ devices: [dev] }, ops).doc;
  assert.equal(doc.devices[0].count, 15);
});

T('countMismatch flags a count edited apart from the grid', () => {
  const wall = { panel: { px_w: 1, px_h: 1 }, columns: 2, rows: 3 };
  assert.equal(lw.countMismatch({ count: 6, led_wall: wall }), false);
  assert.equal(lw.countMismatch({ count: 5, led_wall: wall }), true);
  assert.equal(lw.countMismatch({ led_wall: wall }), true);
  assert.equal(lw.countMismatch({ count: 3 }), false);
});

T('projectPanels: distinct specs from walls in the project, with where they are used', () => {
  const p1 = { manufacturer: 'Acme', model: 'P5', px_w: 128, px_h: 128, width_mm: 500 };
  const doc = { devices: [
    { id: 'a', name: 'Wall A', led_wall: { panel: p1, columns: 2, rows: 2 } },
    { id: 'b', name: 'Wall B', led_wall: { panel: Object.assign({}, p1), columns: 4, rows: 2 } },
    { id: 'c', name: 'Side', led_wall: { panel: { model: 'Z3', px_w: 64, px_h: 128 }, columns: 1, rows: 4 } },
    { id: 'd', name: 'Broken', led_wall: { panel: { model: 'Q' }, columns: 1, rows: 1 } },
    { id: 'e', name: 'Amp' },
  ] };
  const list = lw.projectPanels(doc);
  assert.deepEqual(list.map((p) => p.label), ['Acme P5 \u00b7 128 \u00d7 128 px', 'Z3 \u00b7 64 \u00d7 128 px']);
  assert.deepEqual(list[0].used, ['Wall A', 'Wall B']);
  assert.equal(list[0].panel.width_mm, 500);
  assert.deepEqual(lw.projectPanels(null), []);
});

T('limits mirror fathom/ledwall.py', () => {
  assert.equal(lw.MAX_SIDE, 200);
  assert.equal(lw.MAX_PANEL_PX, 4096);
  assert.equal(lw.MAX_CANVAS_PX, 65535);
});
