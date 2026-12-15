// LED wall utility (pure, ES2018, no DOM; SPEC §4.3.8, §6.13.12). An LED wall is one device
// (kind `display`) whose `count` is columns × rows panels and whose `led_wall` holds the grid and
// the panel specs the user typed in. Fathom ships no panel catalog: every spec comes from the
// user (or from a wall already in the project), and a spec left blank stays unknown.
// Limits mirror fathom/ledwall.py.

export const MAX_SIDE = 200;
export const MAX_PANEL_PX = 4096;
export const MAX_CANVAS_PX = 65535;
// Browsers refuse canvases larger than this per side, so the PNG export is offered only below it.
export const MAX_PNG_SIDE = 16384;
// Safari on iPhone and iPad also caps a canvas at 16,777,216 pixels in total (4096 x 4096).
export const MAX_PNG_PIXELS = 16777216;

// Panel spec fields in form order. `int` / `num` are positive numbers; `required` must be set.
export const PANEL_FIELDS = [
  { key: 'model', label: 'Panel model', type: 'text', required: true, hint: 'As on the data sheet or the panel label' },
  { key: 'manufacturer', label: 'Manufacturer', type: 'text' },
  { key: 'px_w', label: 'Pixels wide', type: 'int', required: true, max: MAX_PANEL_PX },
  { key: 'px_h', label: 'Pixels high', type: 'int', required: true, max: MAX_PANEL_PX },
  { key: 'width_mm', label: 'Width (mm)', type: 'num', max: 10000 },
  { key: 'height_mm', label: 'Height (mm)', type: 'num', max: 10000 },
  { key: 'power_max_w', label: 'Max power (W)', type: 'num', max: 100000 },
  { key: 'power_typ_w', label: 'Typical power (W)', type: 'num', max: 100000 },
  { key: 'weight_kg', label: 'Weight (kg)', type: 'num', max: 10000 },
];

// Wall layout fields: the grid, plus the optional processor output canvas and the wall's offset in it.
export const WALL_FIELDS = [
  { key: 'columns', label: 'Columns', type: 'int', required: true, max: MAX_SIDE },
  { key: 'rows', label: 'Rows', type: 'int', required: true, max: MAX_SIDE },
  { key: 'canvas_w', label: 'Canvas width (px)', type: 'int', max: MAX_CANVAS_PX, group: 'canvas' },
  { key: 'canvas_h', label: 'Canvas height (px)', type: 'int', max: MAX_CANVAS_PX, group: 'canvas' },
  { key: 'x', label: 'Offset X (px)', type: 'int', min: 0, max: MAX_CANVAS_PX, group: 'canvas' },
  { key: 'y', label: 'Offset Y (px)', type: 'int', min: 0, max: MAX_CANVAS_PX, group: 'canvas' },
];

function isObj(v) { return !!v && typeof v === 'object' && !Array.isArray(v); }

function blank(v) { return v === undefined || v === null || String(v).trim() === ''; }

function toNum(v, int) {
  if (blank(v) || typeof v === 'boolean') return null;
  const n = Number(String(v).trim());
  if (!isFinite(n)) return NaN;
  return int && Math.floor(n) !== n ? NaN : n;
}

// {value, error} for one field: blank → value null; out of range or not a number → error text.
export function readField(field, raw) {
  if (field.type === 'text') {
    const s = blank(raw) ? '' : String(raw).trim();
    return { value: s || null, error: field.required && !s ? field.label + ' is required' : '' };
  }
  const n = toNum(raw, field.type === 'int');
  if (n === null) return { value: null, error: field.required ? field.label + ' is required' : '' };
  const lo = field.min !== undefined ? field.min : (field.type === 'int' ? 1 : null);
  const ok = !isNaN(n) && (lo === null ? n > 0 : n >= lo) && (field.max === undefined || n <= field.max);
  if (!ok) {
    const what = field.type === 'int' ? 'a whole number' : 'a number';
    const range = lo === null ? ' above 0' + (field.max !== undefined ? ' and at most ' + field.max : '') : ' from ' + lo + (field.max !== undefined ? ' to ' + field.max : '');
    return { value: null, error: field.label + ' must be ' + what + range };
  }
  return { value: n, error: '' };
}

// The editable form state (strings) for a stored `led_wall` (or nothing, for a new wall).
export function wallForm(wall) {
  const w = isObj(wall) ? wall : {};
  const p = isObj(w.panel) ? w.panel : {};
  const c = isObj(w.canvas) ? w.canvas : {};
  const s = function (v) { return v === undefined || v === null ? '' : String(v); };
  const f = {};
  PANEL_FIELDS.forEach(function (fd) { f[fd.key] = s(p[fd.key]); });
  f.columns = s(w.columns);
  f.rows = s(w.rows);
  f.canvas_w = s(c.width);
  f.canvas_h = s(c.height);
  f.x = s(c.x);
  f.y = s(c.y);
  return f;
}

// {wall, errors}: the `led_wall` object for a form (null while any field is invalid) and
// {fieldKey: message} for each invalid field.
export function readWall(form) {
  const f = form || {};
  const errors = {};
  const panel = {};
  PANEL_FIELDS.forEach(function (fd) {
    const r = readField(fd, f[fd.key]);
    if (r.error) errors[fd.key] = r.error;
    else if (r.value !== null) panel[fd.key] = r.value;
  });
  const vals = {};
  WALL_FIELDS.forEach(function (fd) {
    const r = readField(fd, f[fd.key]);
    if (r.error) errors[fd.key] = r.error;
    else vals[fd.key] = r.value;
  });
  if (!errors.columns && !errors.rows && vals.columns && vals.rows && vals.columns * vals.rows > MAX_SIDE * MAX_SIDE) {
    errors.rows = 'At most ' + MAX_SIDE * MAX_SIDE + ' panels';
  }
  if (Object.keys(errors).length) return { wall: null, errors: errors };
  const wall = { panel: panel, columns: vals.columns, rows: vals.rows };
  const canvas = {};
  if (vals.canvas_w) canvas.width = vals.canvas_w;
  if (vals.canvas_h) canvas.height = vals.canvas_h;
  if (vals.x) canvas.x = vals.x;
  if (vals.y) canvas.y = vals.y;
  if (Object.keys(canvas).length) wall.canvas = canvas;
  return { wall: wall, errors: errors };
}

function gcd(a, b) { while (b) { const t = a % b; a = b; b = t; } return a; }

function round(n, d) { const k = Math.pow(10, d); return Math.round(n * k) / k; }

// Everything the preview shows, derived from a valid `led_wall`. Unknown specs give null.
export function wallSummary(wall) {
  const w = isObj(wall) ? wall : {};
  const p = isObj(w.panel) ? w.panel : {};
  const cols = w.columns || 0;
  const rows = w.rows || 0;
  const panels = cols * rows;
  const pxW = (p.px_w || 0) * cols;
  const pxH = (p.px_h || 0) * rows;
  const g = pxW && pxH ? gcd(pxW, pxH) : 0;
  const out = {
    columns: cols, rows: rows, panels: panels, px_w: pxW, px_h: pxH, pixels: pxW * pxH,
    aspect: g ? (pxW / g) + ':' + (pxH / g) : '', ratio: pxH ? round(pxW / pxH, 2) : null,
    width_mm: p.width_mm ? round(p.width_mm * cols, 1) : null,
    height_mm: p.height_mm ? round(p.height_mm * rows, 1) : null,
    pitch_x_mm: p.width_mm && p.px_w ? round(p.width_mm / p.px_w, 3) : null,
    pitch_y_mm: p.height_mm && p.px_h ? round(p.height_mm / p.px_h, 3) : null,
    area_m2: null,
    power_max_w: p.power_max_w ? round(p.power_max_w * panels, 1) : null,
    power_typ_w: p.power_typ_w ? round(p.power_typ_w * panels, 1) : null,
    weight_kg: p.weight_kg ? round(p.weight_kg * panels, 2) : null,
    canvas: null,
  };
  if (out.width_mm && out.height_mm) out.area_m2 = round(out.width_mm * out.height_mm / 1e6, 2);
  const c = isObj(w.canvas) ? w.canvas : {};
  const x = c.x || 0;
  const y = c.y || 0;
  if (c.width || c.height || x || y) {
    const over = { x: c.width ? Math.max(0, x + pxW - c.width) : 0, y: c.height ? Math.max(0, y + pxH - c.height) : 0 };
    out.canvas = { width: c.width || null, height: c.height || null, x: x, y: y, over_x: over.x, over_y: over.y, fits: !over.x && !over.y };
  }
  return out;
}

// Spreadsheet-style column letters: 1 → A, 26 → Z, 27 → AA.
export function columnLetters(n) {
  let s = '';
  let k = n;
  while (k > 0) { const r = (k - 1) % 26; s = String.fromCharCode(65 + r) + s; k = Math.floor((k - 1) / 26); }
  return s;
}

// Panel label: column letter + row number, counted from the top-left panel (A1).
export function panelLabel(col, row) { return columnLetters(col) + row; }

// One entry per panel in reading order, with its pixel rectangle on the output canvas.
export function panelCells(wall) {
  const w = isObj(wall) ? wall : {};
  const p = isObj(w.panel) ? w.panel : {};
  const c = isObj(w.canvas) ? w.canvas : {};
  const ox = c.x || 0;
  const oy = c.y || 0;
  const out = [];
  for (let r = 1; r <= (w.rows || 0); r++) {
    for (let k = 1; k <= (w.columns || 0); k++) {
      out.push({ col: k, row: r, label: panelLabel(k, r), x: ox + (k - 1) * p.px_w, y: oy + (r - 1) * p.px_h, w: p.px_w, h: p.px_h });
    }
  }
  return out;
}

// The pixel map's full raster: the canvas when one is set, grown to hold the wall if it spills over.
export function mapSize(wall) {
  const s = wallSummary(wall);
  const c = s.canvas || { width: 0, height: 0, x: 0, y: 0 };
  return { width: Math.max(c.width || 0, c.x + s.px_w), height: Math.max(c.height || 0, c.y + s.px_h) };
}

export function pngAllowed(wall) {
  const m = mapSize(wall);
  return m.width > 0 && m.height > 0 && m.width <= MAX_PNG_SIDE && m.height <= MAX_PNG_SIDE && m.width * m.height <= MAX_PNG_PIXELS;
}

const PALETTE = ['#2563eb', '#16a34a', '#dc2626', '#9333ea', '#ea580c', '#0891b2'];

function xmlEsc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (ch) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
  });
}

export function fmtInt(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }

// Pixel map as SVG at 1 unit = 1 output pixel: each panel coloured and labelled with its name and
// pixel origin, wall diagonals and a centre circle for alignment, the canvas edge dashed.
export function pixelMapSvg(wall, opts) {
  const o = opts || {};
  const s = wallSummary(wall);
  const size = mapSize(wall);
  const W = size.width;
  const H = size.height;
  const cells = panelCells(wall);
  const c = s.canvas || { x: 0, y: 0 };
  const thin = Math.max(1, Math.round(Math.min(s.px_w, s.px_h) / 400));
  const parts = [];
  parts.push('<svg xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '" font-family="Helvetica, Arial, sans-serif">');
  parts.push('<rect width="' + W + '" height="' + H + '" fill="#111111"/>');
  cells.forEach(function (cell) {
    const fill = PALETTE[(cell.col + cell.row) % PALETTE.length];
    const fs = Math.max(6, Math.round(Math.min(cell.w, cell.h) * 0.24));
    const small = Math.max(5, Math.round(fs * 0.4));
    parts.push('<g class="lw-cell" data-panel="' + cell.label + '">' +
      '<rect x="' + cell.x + '" y="' + cell.y + '" width="' + cell.w + '" height="' + cell.h + '" fill="' + fill + '" stroke="#ffffff" stroke-width="' + thin + '"/>' +
      '<text x="' + (cell.x + cell.w / 2) + '" y="' + (cell.y + cell.h / 2) + '" fill="#ffffff" font-size="' + fs + '" font-weight="700" text-anchor="middle" dominant-baseline="central">' + cell.label + '</text>' +
      '<text x="' + (cell.x + cell.w / 2) + '" y="' + (cell.y + cell.h / 2 + fs * 0.75) + '" fill="#ffffff" font-size="' + small + '" text-anchor="middle" dominant-baseline="hanging">' + cell.x + ',' + cell.y + '</text>' +
      '</g>');
  });
  const x0 = c.x;
  const y0 = c.y;
  const x1 = c.x + s.px_w;
  const y1 = c.y + s.px_h;
  const line = 'stroke="#ffffff" stroke-width="' + thin + '" fill="none"';
  parts.push('<line x1="' + x0 + '" y1="' + y0 + '" x2="' + x1 + '" y2="' + y1 + '" ' + line + '/>');
  parts.push('<line x1="' + x1 + '" y1="' + y0 + '" x2="' + x0 + '" y2="' + y1 + '" ' + line + '/>');
  parts.push('<circle cx="' + (x0 + s.px_w / 2) + '" cy="' + (y0 + s.px_h / 2) + '" r="' + Math.min(s.px_w, s.px_h) / 2 + '" ' + line + '/>');
  if (s.canvas && (s.canvas.width || s.canvas.height)) {
    parts.push('<rect x="0" y="0" width="' + (s.canvas.width || W) + '" height="' + (s.canvas.height || H) + '" fill="none" stroke="#facc15" stroke-width="' + (thin * 2) + '" stroke-dasharray="' + (thin * 12) + ' ' + (thin * 8) + '"/>');
  }
  const cap = [o.title || 'LED wall', fmtInt(s.px_w) + ' \u00d7 ' + fmtInt(s.px_h) + ' px', s.columns + ' \u00d7 ' + s.rows + ' panels'].join(' \u00b7 ');
  const capFs = Math.max(8, Math.round(Math.min(s.px_w, s.px_h) * 0.03));
  parts.push('<text x="' + (x0 + capFs * 0.6) + '" y="' + (y0 + capFs * 1.4) + '" fill="#ffffff" stroke="#000000" stroke-width="' + Math.max(1, capFs / 8) + '" paint-order="stroke" font-size="' + capFs + '">' + xmlEsc(cap) + '</text>');
  parts.push('</svg>');
  return parts.join('');
}

export function mapFilename(device, ext) {
  const base = String((device && (device.id || device.name)) || 'led-wall').replace(/[^A-Za-z0-9._-]+/g, '-');
  return base + '-pixel-map.' + ext;
}

// Identity of a panel spec for the picker: manufacturer, model and pixel size.
export function panelKey(p) {
  return [p.manufacturer || '', p.model || '', p.px_w || '', p.px_h || ''].join('\u001f').toLowerCase();
}

// Distinct panel specs already used by LED walls in this project, for the "pick panel" list:
// [{key, label, panel, used: [device names]}], sorted by label.
export function projectPanels(doc) {
  const by = {};
  ((doc && doc.devices) || []).forEach(function (d) {
    if (!isObj(d) || !isObj(d.led_wall) || !isObj(d.led_wall.panel)) return;
    const p = d.led_wall.panel;
    if (!p.model || !p.px_w || !p.px_h) return;
    const k = panelKey(p);
    if (!by[k]) {
      by[k] = { key: k, label: (p.manufacturer ? p.manufacturer + ' ' : '') + p.model + ' \u00b7 ' + p.px_w + ' \u00d7 ' + p.px_h + ' px', panel: JSON.parse(JSON.stringify(p)), used: [] };
    }
    by[k].used.push(d.name || d.id);
  });
  return Object.keys(by).map(function (k) { return by[k]; }).sort(function (a, b) { return a.label.localeCompare(b.label); });
}

// Template for addDeviceFromTemplateOps: kind `display`, the panel as manufacturer / model, and
// `count` = panels so the BOM lists each panel. No ports are invented.
export function wallTemplate(name, wall) {
  const p = wall.panel || {};
  const t = { name: String(name || '').trim() || 'LED wall', kind: 'display', ports: [], count: wall.columns * wall.rows, led_wall: JSON.parse(JSON.stringify(wall)) };
  if (p.manufacturer) t.manufacturer = p.manufacturer;
  if (p.model) t.model = p.model;
  return t;
}

// Ops that store an edited wall on an existing device, keeping count, manufacturer and model in step.
export function wallOps(device, wall) {
  const dev = JSON.parse(JSON.stringify(device));
  dev.led_wall = JSON.parse(JSON.stringify(wall));
  dev.count = wall.columns * wall.rows;
  const p = wall.panel || {};
  if (p.manufacturer) dev.manufacturer = p.manufacturer; else delete dev.manufacturer;
  if (p.model) dev.model = p.model; else delete dev.model;
  return [{ op: 'put', coll: 'devices', id: dev.id, value: dev }];
}

// True when the stored count no longer equals columns × rows (someone edited one without the other).
export function countMismatch(device) {
  const w = device && device.led_wall;
  if (!isObj(w) || !(w.columns >= 1) || !(w.rows >= 1)) return false;
  return (device.count || 1) !== w.columns * w.rows;
}

function fmtLen(mm, units) {
  if (units === 'imperial') {
    const inches = mm / 25.4;
    const ft = Math.floor(inches / 12);
    const rest = round(inches - ft * 12, 1);
    return (ft ? ft + ' ft ' : '') + rest + ' in';
  }
  return round(mm / 1000, 3) + ' m';
}

function fmtPower(w) { return w >= 1000 ? round(w / 1000, 2) + ' kW' : round(w, 1) + ' W'; }

// [{key, label, value, level?}] rows for the summary list; unknown values say so.
export function summaryRows(wall, units) {
  const s = wallSummary(wall);
  const unknown = 'not entered';
  const rows = [
    { key: 'panels', label: 'Panels', value: fmtInt(s.panels) + ' (' + s.columns + ' \u00d7 ' + s.rows + ')' },
    { key: 'resolution', label: 'Resolution', value: fmtInt(s.px_w) + ' \u00d7 ' + fmtInt(s.px_h) + ' px' + (s.pixels ? ' (' + round(s.pixels / 1e6, 2) + ' MP)' : '') },
    { key: 'aspect', label: 'Aspect ratio', value: s.aspect ? s.aspect + ' (' + s.ratio.toFixed(2) + ':1)' : '' },
  ];
  rows.push({ key: 'size', label: 'Size', value: s.width_mm && s.height_mm ? fmtLen(s.width_mm, units) + ' \u00d7 ' + fmtLen(s.height_mm, units) + (s.area_m2 ? ' (' + s.area_m2 + ' m\u00b2)' : '') : unknown });
  const pitch = s.pitch_x_mm && s.pitch_y_mm && s.pitch_x_mm !== s.pitch_y_mm ? s.pitch_x_mm + ' \u00d7 ' + s.pitch_y_mm + ' mm' : (s.pitch_x_mm || s.pitch_y_mm ? (s.pitch_x_mm || s.pitch_y_mm) + ' mm' : unknown);
  rows.push({ key: 'pitch', label: 'Pixel pitch', value: pitch });
  rows.push({ key: 'power_max', label: 'Max power', value: s.power_max_w ? fmtPower(s.power_max_w) : unknown });
  rows.push({ key: 'power_typ', label: 'Typical power', value: s.power_typ_w ? fmtPower(s.power_typ_w) : unknown });
  rows.push({ key: 'weight', label: 'Weight', value: s.weight_kg ? round(s.weight_kg, 1) + ' kg' : unknown });
  if (s.canvas) {
    const cv = s.canvas;
    const at = ' at ' + cv.x + ',' + cv.y;
    if (cv.fits) rows.push({ key: 'canvas', label: 'Canvas', value: (cv.width && cv.height ? 'Fits ' + cv.width + ' \u00d7 ' + cv.height : 'Placed') + at, level: 'ok' });
    else rows.push({ key: 'canvas', label: 'Canvas', value: 'Spills over by ' + [cv.over_x ? cv.over_x + ' px wide' : '', cv.over_y ? cv.over_y + ' px high' : ''].filter(Boolean).join(' and ') + at, level: 'warn' });
  }
  return rows;
}
