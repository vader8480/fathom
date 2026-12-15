// Device swap (Swap device…): pure helpers for the preview dialog in swap-ui.js.
// The server computes the plan (POST …/devices/<id>/swap/preview, fathom/swap.py);
// these turn it into select options, summary chips and the reason the Swap button
// is disabled. No DOM, so it imports in Node (tests/js/swap-core.test.mjs).

export const KEEP = 'keep';
export const DROP = 'drop';
export const AUTO = '';

export const MATCH_LABELS = {
  id: 'same id', name: 'same name', group: 'same group', type: 'same type',
  manual: 'your choice', keep: 'kept', drop: 'dropped', none: 'no match',
};

function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }

function cableCount(row) { return (row.cables || []).length + (row.scene_cables || []).length; }

// A row worth showing by default: it carries a connection, a label / note / reference,
// or the mapping has something to say.
export function needsAttention(row) {
  if (!row) return false;
  if (cableCount(row) || row.label || row.note || (row.refs || []).length) return true;
  if (row.choice && row.choice !== 'auto') return true;
  return row.status === 'unresolved' || row.status === 'error' || row.status === 'warn';
}

export function rowChoice(row) {
  return row && row.choice && row.choice !== 'auto' ? row.choice : AUTO;
}

// Options for one old port's select: Automatic (naming what it picked), the new
// ports grouped by their group (ports another row already maps to are marked),
// Keep old port, and Drop (with the cable count when it has cables).
export function optionsFor(plan, row) {
  const out = [];
  const auto = row.choice && row.choice !== 'auto' ? null : row;
  let autoLabel = 'Automatic: no match';
  if (auto && auto.action === 'map' && auto.to_name) autoLabel = 'Automatic: ' + auto.to_name;
  else if (!auto) autoLabel = 'Automatic';
  out.push({ value: AUTO, label: autoLabel, group: '' });
  const usedBy = {};
  (plan.rows || []).forEach(function (r) { if (r.action === 'map' && r.to && r.port !== row.port) usedBy[r.to] = r.name; });
  (plan.new_ports || []).forEach(function (p) {
    const taken = usedBy[p.id];
    out.push({
      value: p.id,
      label: p.name + (p.medium ? ' \u00b7 ' + p.medium : '') + (p.dir ? ' ' + p.dir : '') + (taken ? ' (from ' + taken + ')' : ''),
      group: p.group || 'Ports',
      taken: !!taken,
    });
  });
  const n = cableCount(row);
  out.push({ value: KEEP, label: 'Keep the old port', group: 'Other' });
  out.push({ value: DROP, label: n ? 'Drop the port and delete ' + plural(n, 'cable') : 'Drop the port', group: 'Other' });
  return out;
}

export function summaryChips(plan) {
  const c = (plan && plan.counts) || {};
  const chips = [];
  chips.push({ key: 'mapped', text: plural(c.mapped || 0, 'port') + ' mapped', tone: '' });
  if (c.cables) chips.push({ key: 'cables', text: plural(c.cables - (c.cables_removed || 0), 'cable') + ' kept', tone: 'ok' });
  if (c.unresolved) chips.push({ key: 'unresolved', text: c.unresolved + ' need' + (c.unresolved === 1 ? 's' : '') + ' a decision', tone: 'err' });
  if (c.errors) chips.push({ key: 'errors', text: plural(c.errors, 'incompatible mapping'), tone: 'err' });
  if (c.warnings) chips.push({ key: 'warnings', text: plural(c.warnings, 'warning'), tone: 'warn' });
  if (c.kept) chips.push({ key: 'kept', text: plural(c.kept, 'old port') + ' kept', tone: '' });
  if (c.cables_removed || c.scene_cables_removed) chips.push({ key: 'removed', text: plural((c.cables_removed || 0) + (c.scene_cables_removed || 0), 'cable') + ' deleted', tone: 'warn' });
  if (c.dropped) chips.push({ key: 'dropped', text: plural(c.dropped, 'port') + ' dropped', tone: '' });
  if (c.new_unused) chips.push({ key: 'new', text: plural(c.new_unused, 'new port') + ' start empty', tone: '' });
  return chips;
}

// Why the Swap button is disabled ('' when the plan can be applied).
export function blocker(plan) {
  if (!plan) return 'Preparing the preview\u2026';
  if (plan.applicable) return '';
  const c = plan.counts || {};
  const bits = [];
  if (c.unresolved) bits.push(plural(c.unresolved, 'connected port') + ' without a match');
  if (c.errors) bits.push(plural(c.errors, 'mapping') + ' that would break a cable');
  return 'Decide ' + bits.join(' and ') + ': pick a port, keep the old port, or drop it.';
}

// The rows in display order: decisions first, then problems, then the rest in port order.
export function orderedRows(plan, onlyAttention) {
  const rank = { unresolved: 0, error: 1, warn: 2 };
  return (plan.rows || [])
    .map(function (r, i) { return { r: r, i: i }; })
    .filter(function (x) { return !onlyAttention || needsAttention(x.r); })
    .sort(function (a, b) {
      const ra = rank[a.r.status] === undefined ? 3 : rank[a.r.status];
      const rb = rank[b.r.status] === undefined ? 3 : rank[b.r.status];
      return ra - rb || a.i - b.i;
    })
    .map(function (x) { return x.r; });
}

export function formatValue(v) {
  if (v === null || v === undefined || v === '') return '\u2014';
  if (v === true) return 'yes';
  if (v === false) return 'no';
  if (typeof v === 'object') {
    return Object.keys(v).filter(function (k) { return v[k] !== null && v[k] !== undefined && v[k] !== ''; })
      .map(function (k) { return k + ' ' + (typeof v[k] === 'object' ? JSON.stringify(v[k]) : v[k]); }).join(' \u00b7 ') || '\u2014';
  }
  return String(v);
}

export function endpointText(cable) {
  const o = cable.other || {};
  const arrow = cable.end === 'from' ? '\u2192 ' : '\u2190 ';
  return arrow + (o.device_name || o.device || '?') + (o.port_name ? ' \u00b7 ' + o.port_name : '') + (cable.tag ? ' (' + cable.tag + ')' : '');
}
