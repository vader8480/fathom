// Look up a new model with the language model (FR-LIB-11, SPEC §6.13.13), pure helpers: the request body,
// the editable review form, its checks (mirroring library.validate_template) and the template it saves.
// The id slug and the form → template shape are pinned for both languages by tests/fixtures/model_lookup_contract.json.

export const AI_LABEL = 'AI-suggested, verify';
export const TAG = 'ai-suggested';
export const PORT_DIRS = ['in', 'out', 'io'];
export const LIMITS = { manufacturer: 120, model: 120, note: 500, ru: 60, depth_mm: 3000, weight_kg: 2000, power_w: 100000, count: 512, channels: 1024, dmx_footprint: 512, groups: 40 };
const ID_RE = /^[a-z0-9][a-z0-9-]{1,79}$/;
const URL_RE = /^https?:\/\/\S+$/;
const NUMBER_FIELDS = ['depth_mm', 'weight_kg', 'power_w'];

function str(v) { return v === undefined || v === null ? '' : String(v); }
function trim(v) { return str(v).replace(/\s+/g, ' ').trim(); }

// Mirrors library._slug + model_lookup.template_id (without the "-2" suffix the server adds when taken).
export function slugId(manufacturer, model) {
  let base = (trim(manufacturer) + ' ' + trim(model)).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
  base = base.slice(0, 72).replace(/^-+|-+$/g, '') || 'model';
  return base.length < 2 ? 'model-' + base : base;
}

export function destinationText(dest) {
  if (!dest) return 'No language model is set up.';
  const who = (dest.label || dest.provider) + (dest.model ? ' (' + dest.model + ')' : '');
  return 'Sends only the manufacturer, model and your note to ' + who + (dest.host ? ' at ' + dest.host : '') +
    (dest.local ? ', on your network.' : ', over the internet.');
}

export function unavailableText(status) {
  if (!status) return 'Could not check whether models can be looked up.';
  return status.message || (status.reason === 'not_configured' ? 'No language model is set up.' : 'Looking up models is not available.');
}

export function askErrors(form) {
  const e = {};
  if (!trim(form.manufacturer)) e.manufacturer = 'Enter the manufacturer';
  else if (trim(form.manufacturer).length > LIMITS.manufacturer) e.manufacturer = 'At most ' + LIMITS.manufacturer + ' characters';
  if (!trim(form.model)) e.model = 'Enter the model';
  else if (trim(form.model).length > LIMITS.model) e.model = 'At most ' + LIMITS.model + ' characters';
  if (str(form.note).length > LIMITS.note) e.note = 'At most ' + LIMITS.note + ' characters';
  return e;
}

export function lookupBody(form, opts) {
  opts = opts || {};
  const b = { manufacturer: trim(form.manufacturer), model: trim(form.model) };
  if (trim(form.note)) b.note = trim(form.note);
  if (opts.force) b.force = true;
  if (opts.plainText) b.plain_text = true;
  return b;
}

// What the lookup asked for, so a changed name or note needs a new request.
export function askKey(form) {
  return [trim(form.manufacturer), trim(form.model), trim(form.note)].join('\u0000');
}

function portRow(g) {
  g = g || {};
  return { group: str(g.group), dir: PORT_DIRS.indexOf(g.dir) >= 0 ? g.dir : 'io', medium: str(g.medium || 'other'), connector: str(g.connector),
    count: g.count ? String(g.count) : '1', channels: g.channels ? String(g.channels) : '' };
}

export function blankPort() { return portRow({ medium: 'analog', dir: 'in' }); }

// Lookup response → the editable form (strings for inputs; specs keep their stored types).
export function formFromDraft(res) {
  res = res || {};
  const d = res.draft || {};
  const f = {
    id: str(d.id), manufacturer: str(d.manufacturer), model: str(d.model), name: str(d.name), kind: str(d.kind || 'other'),
    category: str(d.category), specs: Object.assign({}, d.specs || {}), ru: d.ru ? String(d.ru) : '', width: str(d.width),
    dante: d.dante === true, dmx_footprint: d.dmx_footprint ? String(d.dmx_footprint) : '', part_number: str(d.part_number),
    source_url: str(d.source_url), notes: str(d.notes), ports: (d.ports || []).map(portRow),
    tags: (d.tags || []).slice(), ai_suggested: Object.assign({}, res.ai_suggested || {}),
  };
  NUMBER_FIELDS.forEach(function (k) { f[k] = d[k] === undefined || d[k] === null ? '' : String(d[k]); });
  return f;
}

function num(v) {
  const s = trim(v);
  if (s === '') return null;
  const n = Number(s);
  return isFinite(n) ? n : NaN;
}

function intIn(v, lo, hi) {
  const n = num(v);
  return n === null ? null : (n === Math.floor(n) && n >= lo && n <= hi ? n : NaN);
}

// Field errors keyed by the wizard field name (`id`, `ru`, `port-0-group`, …); opts {kinds, media, categories}.
export function formErrors(f, opts) {
  opts = opts || {};
  const e = {};
  if (!ID_RE.test(str(f.id))) e.id = 'Lower-case letters, digits and dashes (2–80), starting with a letter or digit';
  if (!trim(f.manufacturer)) e.manufacturer = 'Enter the manufacturer';
  if (!trim(f.model)) e.model = 'Enter the model';
  if (opts.kinds && opts.kinds.indexOf(f.kind) < 0) e.kind = 'Choose a kind';
  if (f.category && opts.categories && opts.categories.indexOf(f.category) < 0) e.category = 'Choose a category';
  const ru = intIn(f.ru, 1, LIMITS.ru);
  if (ru !== null && isNaN(ru)) e.ru = 'Whole number of rack units, 1–' + LIMITS.ru + ' (empty when not racked)';
  NUMBER_FIELDS.forEach(function (k) {
    const n = num(f[k]);
    if (n !== null && (isNaN(n) || n < 0 || n > LIMITS[k])) e[k] = 'A number from 0 to ' + LIMITS[k];
  });
  const dmx = intIn(f.dmx_footprint, 1, LIMITS.dmx_footprint);
  if (dmx !== null && isNaN(dmx)) e.dmx_footprint = 'Whole number of channels, 1–' + LIMITS.dmx_footprint;
  if (trim(f.source_url) && (!URL_RE.test(trim(f.source_url)) || trim(f.source_url).length > 500)) e.source_url = 'An http:// or https:// link';
  const seen = {};
  (f.ports || []).forEach(function (p, i) {
    const pre = 'port-' + i + '-';
    const name = trim(p.group);
    if (!name) e[pre + 'group'] = 'Name the port group';
    else if (seen[name.toLowerCase()]) e[pre + 'group'] = 'Another group has this name';
    seen[name.toLowerCase()] = true;
    if (PORT_DIRS.indexOf(p.dir) < 0) e[pre + 'dir'] = 'In, out or both';
    if (opts.media && opts.media.indexOf(p.medium) < 0) e[pre + 'medium'] = 'Choose a signal type';
    const c = intIn(p.count, 1, LIMITS.count);
    if (c === null || isNaN(c)) e[pre + 'count'] = 'Whole number, 1–' + LIMITS.count;
    const ch = intIn(p.channels, 1, LIMITS.channels);
    if (ch !== null && isNaN(ch)) e[pre + 'channels'] = 'Whole number, 1–' + LIMITS.channels;
  });
  if ((f.ports || []).length > LIMITS.groups) e.ports = 'At most ' + LIMITS.groups + ' port groups';
  return e;
}

function specValue(v) {
  if (v === undefined || v === null) return null;
  if (typeof v === 'string') return v.trim() === '' ? null : v.trim();
  return v;
}

// The reviewed form as the template POST /api/v2/library/lookup/save expects (empty fields left out).
export function templateFromForm(f) {
  const t = { id: str(f.id), manufacturer: trim(f.manufacturer), model: trim(f.model), kind: f.kind || 'other' };
  if (trim(f.name)) t.name = trim(f.name);
  if (f.category) t.category = f.category;
  const specs = {};
  Object.keys(f.specs || {}).forEach(function (k) { const v = specValue(f.specs[k]); if (v !== null) specs[k] = v; });
  if (Object.keys(specs).length) t.specs = specs;
  const ru = intIn(f.ru, 1, LIMITS.ru);
  if (ru) t.ru = ru;
  if (f.width === 'full' || f.width === 'half') t.width = f.width;
  NUMBER_FIELDS.forEach(function (k) { const n = num(f[k]); if (n !== null && !isNaN(n)) t[k] = n; });
  if (f.dante) t.dante = true;
  const dmx = intIn(f.dmx_footprint, 1, LIMITS.dmx_footprint);
  if (dmx) t.dmx_footprint = dmx;
  if (trim(f.part_number)) t.part_number = trim(f.part_number);
  if (trim(f.source_url)) t.source_url = trim(f.source_url);
  if (str(f.notes).trim()) t.notes = str(f.notes).trim();
  t.ports = (f.ports || []).map(function (p) {
    const g = { group: trim(p.group), dir: p.dir, medium: p.medium };
    if (trim(p.connector)) g.connector = trim(p.connector);
    const c = intIn(p.count, 1, LIMITS.count);
    if (c && c > 1) g.count = c;
    const ch = intIn(p.channels, 1, LIMITS.channels);
    if (ch && ch > 1) g.channels = ch;
    return g;
  });
  t.tags = [TAG].concat((f.tags || []).filter(function (x) { return x && x !== TAG; }));
  t.ai_suggested = Object.assign({}, f.ai_suggested || {});
  return t;
}

export function portsSummary(ports) {
  const parts = (ports || []).map(function (p) {
    const c = intIn(p.count, 1, LIMITS.count) || 1;
    return (c > 1 ? c + '\u00d7 ' : '') + trim(p.group);
  }).filter(Boolean);
  return parts.length ? parts.join(', ') : 'No ports';
}

export function confidenceText(c, recognised) {
  if (recognised === false) return 'Not recognised: fill in from the datasheet';
  return c === 'high' ? 'Model was confident' : c === 'low' ? 'Model was unsure: check every field' : 'Check against the datasheet';
}

// Shelf form fields filled from a saved template (category, specs, kind, names); existing values win.
export function shelfFieldsFromTemplate(form, t) {
  const out = Object.assign({}, form);
  if (!t) return out;
  out.template = t.id;
  if (!out.manufacturer) out.manufacturer = t.manufacturer || '';
  if (!out.model) out.model = t.model || '';
  if (t.kind) out.kind = t.kind;
  if (!out.name) out.name = [t.manufacturer, t.model].filter(Boolean).join(' ') || t.name || '';
  if (t.category && !out.category) out.category = t.category;
  if (t.specs && out.category === t.category) {
    const mine = out.specVals || {};
    const merged = Object.assign({}, t.specs);
    Object.keys(mine).forEach(function (k) { if (mine[k] !== '' && mine[k] !== null && mine[k] !== undefined) merged[k] = mine[k]; });
    out.specVals = merged;
  }
  return out;
}
