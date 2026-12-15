// Inventory photo import, pure helpers (FR-INV-14..16, SPEC §5.10.2 / §6.7.4). Imports in Node.
//
// planUnits mirrors fathom/photo_import.py plan_units (pinned by tests/fixtures/photo_import_contract.json):
// units with distinct serials or asset tags become separate devices; only the identical remainder is
// grouped into one device whose device.count is the remaining quantity (count absent when 1).

export const MAX_QUANTITY = 500;
export const MAX_IMAGES = 4;
export const MAX_EDGE = 2000;
export const ITEM_FIELDS = ['name', 'manufacturer', 'model', 'kind', 'quantity', 'serials', 'asset_tags', 'vendor', 'unit_cost',
  'currency', 'purchase_date', 'po', 'notes', 'condition'];

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const CURRENCY_RE = /^[A-Za-z]{3}$/;

function str(v, limit) {
  if (v === null || v === undefined || typeof v === 'object') return '';
  return String(v).replace(/\s+/g, ' ').trim().slice(0, limit || 200);
}

export function parseIds(v) {
  const parts = typeof v === 'string' ? v.split(/[,;\n]+/) : (Array.isArray(v) ? v : []);
  const out = [];
  parts.forEach(function (x) {
    const s = str(x, 80);
    if (s && out.indexOf(s) < 0) out.push(s);
  });
  return out.slice(0, MAX_QUANTITY);
}

export function quantityOf(v) {
  const n = Math.trunc(Number(v));
  if (!isFinite(n) || isNaN(n)) return 1;
  return Math.max(1, Math.min(MAX_QUANTITY, n));
}

// item -> [{serial, asset_tag, count}]
export function planUnits(item) {
  item = item || {};
  const serials = parseIds(item.serials);
  const tags = parseIds(item.asset_tags);
  const identified = Math.max(serials.length, tags.length);
  const quantity = Math.max(quantityOf(item.quantity), identified);
  const units = [];
  for (let i = 0; i < identified; i++) {
    units.push({serial: i < serials.length ? serials[i] : '', asset_tag: i < tags.length ? tags[i] : '', count: 1});
  }
  if (quantity > identified) units.push({serial: '', asset_tag: '', count: quantity - identified});
  return units;
}

function devicesWord(n) { return n + (n === 1 ? ' device' : ' devices'); }

// "2 devices with serials + 1 device ×4" — what Apply will create for one item.
export function planText(item) {
  const units = planUnits(item);
  const ided = units.filter(function (u) { return u.serial || u.asset_tag; }).length;
  const grouped = units.filter(function (u) { return !(u.serial || u.asset_tag); })[0];
  const parts = [];
  if (ided) parts.push(devicesWord(ided) + ' with ' + (ided === 1 ? 'its own serial or tag' : 'their own serials or tags'));
  if (grouped) parts.push('1 device' + (grouped.count > 1 ? ' \u00d7' + grouped.count : ''));
  return parts.join(' + ');
}

export function planTotals(items) {
  let devices = 0;
  let units = 0;
  (items || []).forEach(function (it) {
    planUnits(it).forEach(function (u) { devices += 1; units += u.count; });
  });
  return {devices: devices, units: units};
}

// The sentence shown before anything is sent.
export function destinationText(dest) {
  if (!dest) return 'No language model is set up.';
  const what = dest.label || dest.provider;
  const where = dest.host ? ' (' + dest.host + ')' : '';
  const model = dest.model ? ', model ' + dest.model : '';
  return dest.local
    ? 'Photos are sent to ' + what + where + model + ' on your own network to read the items.'
    : 'Photos are sent over the internet to ' + what + where + model + ' to read the items. That provider\u2019s data policy applies.';
}

export function consentLabel(dest, n) {
  const what = dest ? (dest.label || dest.provider) + (dest.host ? ' (' + dest.host + ')' : '') : 'the provider';
  return 'Send ' + (n === 1 ? 'this photo' : (n ? n + ' photos' : 'the photos')) + ' to ' + what + ' in one request';
}

export function consentFor(dest, plainText) {
  dest = dest || {};
  const out = {accepted: true, provider: dest.provider || '', model: dest.model || '', host: dest.host || ''};
  if (plainText) out.plain_text = true;
  return out;
}

// Disabled-state text for the inventory menu entry, by status.reason.
export function unavailableText(status) {
  if (!status) return '';
  return status.available ? '' : (status.message || 'Photo import is not available.');
}

// Whether to show the entry at all: hidden until an admin set up a model and turned photo import on.
export function showEntry(status) {
  return !!status && status.reason !== 'not_configured' && status.reason !== 'disabled';
}

export function itemErrors(item) {
  item = item || {};
  const e = {};
  if (!str(item.name)) e.name = 'Name is required';
  const q = Number(item.quantity);
  if (String(item.quantity === undefined || item.quantity === null ? '' : item.quantity).trim() === '' || !isFinite(q) || q < 1 || Math.trunc(q) !== q) e.quantity = 'Quantity is a whole number of 1 or more';
  else if (q > MAX_QUANTITY) e.quantity = 'At most ' + MAX_QUANTITY + ' at a time';
  if (item.unit_cost !== '' && item.unit_cost !== null && item.unit_cost !== undefined) {
    const c = Number(item.unit_cost);
    if (!isFinite(c) || c < 0) e.unit_cost = 'Unit cost is a number of 0 or more';
  }
  if (str(item.purchase_date) && !DATE_RE.test(str(item.purchase_date))) e.purchase_date = 'Use YYYY-MM-DD';
  if (str(item.currency) && !CURRENCY_RE.test(str(item.currency))) e.currency = 'Three letters, e.g. USD';
  return e;
}

// The kept items as the apply route takes them.
export function cleanItems(items) {
  return (items || []).filter(function (it) { return it && it.keep !== false; }).map(function (it) {
    const out = {};
    ITEM_FIELDS.forEach(function (k) {
      if (k === 'serials' || k === 'asset_tags') out[k] = parseIds(it[k]);
      else if (k === 'quantity') out[k] = quantityOf(it[k]);
      else if (k === 'unit_cost') out[k] = it[k] === '' || it[k] === null || it[k] === undefined ? null : Number(it[k]);
      else if (k === 'currency') out[k] = str(it[k], 3).toUpperCase();
      else out[k] = str(it[k], k === 'notes' ? 500 : 200);
    });
    return out;
  });
}

// Scale (w, h) so the long edge is at most `max`.
export function fitSize(w, h, max) {
  max = max || MAX_EDGE;
  const long = Math.max(w, h);
  if (!(long > max)) return {w: Math.round(w), h: Math.round(h)};
  const k = max / long;
  return {w: Math.max(1, Math.round(w * k)), h: Math.max(1, Math.round(h * k))};
}
