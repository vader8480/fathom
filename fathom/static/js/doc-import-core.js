// Documentation import, pure helpers (FR-IMP-14..18, SPEC §5.10.3 / §6.8.1). Imports in Node.
//
// scopeOf mirrors fathom/doc_import.py scope_of: the exact files, pages, sheets, room and note an assistant read
// sends. The consent carries it, so the server refuses (409 scope_changed) when what would be sent differs from
// what the user saw; any change to it clears the consent tick in the dialog.
import { destinationName } from './image-consent-core.js';

export const MAX_FILES = 8;
export const MAX_AI_PAGES = 8;
export const ACCEPT = '.csv,.tsv,.txt,.md,.text,.xlsx,.xlsm,.pdf,.jpg,.jpeg,.png,.webp,.gif,.vwx,.vwxp,.vwxw';
const IMAGE_EXT = ['.jpg', '.jpeg', '.png', '.webp', '.gif'];
const VWX_EXT = ['.vwx', '.vwxp', '.vwxw', '.sta', '.mcd'];

function ext(name) {
  const m = /\.[^.]+$/.exec(String(name || '').toLowerCase());
  return m ? m[0] : '';
}

// Browser-side guess from the name: 'image' files are re-encoded before sending; 'vwx' shows the export guide.
export function clientKind(name) {
  const e = ext(name);
  if (IMAGE_EXT.indexOf(e) >= 0) return 'image';
  if (VWX_EXT.indexOf(e) >= 0) return 'vwx';
  if (e === '.pdf') return 'pdf';
  if (e === '.xlsx' || e === '.xlsm') return 'xlsx';
  if (e === '.csv' || e === '.tsv') return 'csv';
  return 'text';
}

// Same as the server's name cleaning, so the scope names match.
export function safeName(name, i) {
  const n = String(name || ('file ' + ((i || 0) + 1))).replace(/[\x00-\x1f/\\]+/g, '_');
  return n.slice(0, 120);
}

// files: [{name, bytes, kind, pages?: [n], sheets?: [name]}] (pages / sheets only for PDF / XLSX selections).
export function scopeOf(files, room, hint) {
  return {
    files: (files || []).map(function (f, i) {
      const e = {name: safeName(f.name, i), bytes: f.bytes};
      if (f.pages) e.pages = f.pages.slice().sort(function (a, b) { return a - b; });
      if (f.sheets) e.sheets = f.sheets.slice();
      return e;
    }),
    room: room || '',
    hint: String(hint || '').replace(/\s+/g, ' ').trim().slice(0, 2000),
  };
}

// [1, 2, 3, 5] -> "1–3, 5"
export function pageRanges(pages) {
  const p = (pages || []).slice().sort(function (a, b) { return a - b; });
  const out = [];
  let i = 0;
  while (i < p.length) {
    let j = i;
    while (j + 1 < p.length && p[j + 1] === p[j] + 1) j++;
    out.push(j > i ? p[i] + '\u2013' + p[j] : String(p[i]));
    i = j + 1;
  }
  return out.join(', ');
}

// One line per file of exactly what is sent.
export function scopeLines(files, opts) {
  opts = opts || {};
  return (files || []).map(function (f) {
    if (f.kind === 'vwx' || f.problem) return f.name + ': not sent (' + (f.kind === 'vwx' ? 'Vectorworks: export first' : 'not readable') + ')';
    if (f.kind === 'image') return f.name + ': photo' + (opts.images === false ? ' \u2014 not sent, this model takes no images' : ' (re-encoded, no location data)');
    if (f.kind === 'pdf') {
      const n = (f.pages || []).length;
      return f.name + ': ' + (n === 1 ? 'page ' : 'pages ') + pageRanges(f.pages) + ' of ' + (f.pageCount || '?') + ' (text' + (opts.images === false ? '' : ' and page images') + ')';
    }
    if (f.kind === 'xlsx') return f.name + ': ' + ((f.sheets || []).length === 1 ? 'sheet ' : 'sheets ') + (f.sheets || []).join(', ');
    return f.name + ': whole file';
  });
}

export function consentLabel(dest, files) {
  const n = (files || []).filter(function (f) { return f.kind !== 'vwx' && !f.problem; }).length;
  return 'Send ' + (n === 1 ? 'this file' : n + ' files') + ' (as listed) to ' + destinationName(dest) + (dest && dest.model ? ', model ' + dest.model : '') + ', once';
}

// Problems that block a send in assistant mode.
export function scopeErrors(files) {
  const e = [];
  (files || []).forEach(function (f) {
    if (f.kind === 'pdf' && (f.pages || []).length > MAX_AI_PAGES) e.push(f.name + ': choose at most ' + MAX_AI_PAGES + ' pages for the Helper');
    if (f.kind === 'pdf' && !(f.pages || []).length) e.push(f.name + ': choose at least one page');
    if (f.kind === 'xlsx' && f.sheets && !f.sheets.length) e.push(f.name + ': choose at least one sheet');
  });
  return e;
}

function lower(s) { return String(s || '').trim().toLowerCase(); }

// Whether a connection end resolves: a kept candidate or an existing project device (by name, id or alias).
export function endOk(name, devices, existing) {
  const n = lower(name);
  if (!n) return false;
  if ((existing || []).indexOf(n) >= 0) return true;
  return (devices || []).some(function (d) { return d.keep !== false && (lower(d.name) === n || lower(d.original) === n); });
}

export function connectionProblem(c, devices, existing) {
  const miss = ['from', 'to'].filter(function (k) { return !endOk(c[k] && c[k].device, devices, existing); }).map(function (k) { return c[k] && c[k].device; });
  return miss.length ? 'Needs ' + miss.join(' and ') + ' (not selected)' : '';
}

// Renaming a candidate renames the connection ends that used its original name.
export function renameEnds(connections, from, to) {
  const f = lower(from);
  (connections || []).forEach(function (c) {
    ['from', 'to'].forEach(function (k) { if (c[k] && lower(c[k].device) === f) c[k].device = to; });
  });
}

// Ticked by default only when the document states both ends: a connection the reader had to assume (an input
// list with no destination) or one marked unsure starts unticked, so nothing unverified is added by accident.
export function connectionKeep(c) {
  return !(c && (c.assumed || c.confidence === 'low'));
}

export function selection(devices, connections, existing) {
  const devs = (devices || []).filter(function (d) { return d.keep !== false; });
  const add = devs.filter(function (d) { return !d.existing; });
  const conns = (connections || []).filter(function (c) { return c.keep !== false && !connectionProblem(c, devices, existing); });
  return {devices: devs, add: add, connections: conns};
}

export function selectionText(sel) {
  const a = sel.add.length;
  const c = sel.connections.length;
  return 'Adds ' + a + (a === 1 ? ' device' : ' devices') + ' and ' + c + (c === 1 ? ' connection' : ' connections');
}

// The selected candidates as the apply route takes them.
export function applyBody(sel) {
  return {
    devices: sel.devices.map(function (d) {
      const o = {name: String(d.name || '').trim(), kind: d.kind || 'other', manufacturer: d.manufacturer || '', model: d.model || '',
        count: Math.max(1, Math.min(500, Math.trunc(Number(d.count) || 1))), room: d.room || '', note: d.note || ''};
      if (d.existing) o.existing = d.existing;
      if (d.template) o.template = d.template;
      return o;
    }),
    connections: sel.connections.map(function (c) {
      return {from: {device: c.from.device, port: c.from.port || ''}, to: {device: c.to.device, port: c.to.port || ''}, medium: c.medium || '',
        tag: c.tag || '', label: c.label || '', type: c.type || ''};
    }),
  };
}

// Entry text in the Imports view, by status.
export function assistantNote(status) {
  const a = status && status.assistant;
  if (!a) return '';
  if (a.available) return '';
  if (a.reason === 'not_configured' || a.reason === 'disabled') return 'Reading with the Helper is off on this server; CSV, XLSX, text and PDF text are read here.';
  return a.message || '';
}

// One entry of the read route's `read` list as text.
export function readLine(r) {
  r = r || {};
  const bits = [];
  if (r.skipped) bits.push(r.skipped === 'image' ? 'photo, not read here' : (r.skipped === 'images_unsupported' ? 'not sent: this model takes no images' : 'not read'));
  if (r.shape) bits.push(SHAPE_NAMES[r.shape] || r.shape);
  if (r.pages) bits.push((r.pages.length === 1 ? 'page ' : 'pages ') + pageRanges(r.pages) + (r.page_images ? ' (' + r.page_images + ' as images)' : ''));
  if (r.sheets) bits.push(r.sheets.map(function (s) { return typeof s === 'string' ? s : s.name + (s.shape ? ' (' + (SHAPE_NAMES[s.shape] || s.shape) + ')' : ''); }).join(', '));
  if (r.images) bits.push('photo');
  return (r.name || '') + (bits.length ? ': ' + bits.join('; ') : '');
}

export const SHAPE_NAMES = {inputs: 'input list', connections: 'connection list', equipment: 'equipment list'};
