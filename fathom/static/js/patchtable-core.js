// Patch table core (§6.6): PatchBlock rows from doc + overlay, filters, CSV,
// cell edits -> ops. Pure; imports in Node.

import { devicePorts, disciplineOf, mediumDiscipline, portLabel, renameOps, connectOps, repatchOps, disconnectOps, stateIncludes, setPortsOps } from './model-core.js';

export const PATCH_COLUMNS = [
  { key: 'room', label: 'Room' },
  { key: 'device', label: 'Device' },
  { key: 'section', label: 'Section' },
  { key: 'dir', label: 'Dir' },
  { key: 'port', label: 'Port' },
  { key: 'label', label: 'Label' },
  { key: 'peer_device', label: 'Peer device' },
  { key: 'peer_port', label: 'Peer port' },
  { key: 'cable_tag', label: 'Cable' },
  { key: 'medium', label: 'Medium' },
  { key: 'source', label: 'Source' },
];

function shortOf(medium, vocab) {
  const m = vocab && vocab.media ? vocab.media[medium] : null;
  return (m && m.short) || String(medium || 'OTH').toUpperCase();
}

function dirWord(dir) {
  return dir === 'in' ? 'In' : dir === 'out' ? 'Out' : 'I/O';
}

function normFilter(filter) {
  const f = filter || {};
  let discs = [];
  if (Array.isArray(f.disciplines)) discs = f.disciplines.filter(Boolean);
  else if (f.discipline) discs = String(f.discipline).split(',').filter(Boolean);
  return {
    room: f.room === undefined || f.room === null ? '*' : f.room,
    discs: discs,
    query: String(f.query || f.text || '').trim().toLowerCase(),
    onlyPatched: !!(f.onlyPatched || f.only_patched),
    includeOverlay: !!(f.includeOverlay || f.include_overlay),
    state: f.state || 'all',
  };
}

function emptyRow(port) {
  const row = {
    port: port ? port.id : null,
    port_name: port ? (port.name || port.id) : null,
    label: port && port.label ? port.label : null,
    peer_device: null, peer_name: null, peer_port: null, peer_port_name: null, peer_label: null,
    cable: null, tag: null,
    medium: port ? (port.medium || null) : null,
    source: null,
  };
  // Only rows of ports with custom-column values carry `fields` (keeps PatchBlock rows as in §6.6).
  if (port && port.fields && typeof port.fields === 'object' && Object.keys(port.fields).length) row.fields = Object.assign({}, port.fields);
  return row;
}

export function buildPatchTable(doc, overlay, vocab, filter) {
  const f = normFilter(filter);
  const devices = (doc && doc.devices) || [];
  const byId = {};
  devices.forEach(function (d) { byId[d.id] = d; });
  const cables = (doc && doc.cables) || [];
  const routes = (f.includeOverlay && overlay && Array.isArray(overlay.routes)) ? overlay.routes : [];
  const blocks = [];
  devices.forEach(function (d) {
    if (d.auto) return;
    if (f.room !== '*' && (d.room || '') !== f.room) return;
    if (!stateIncludes(d.status, f.state)) return;
    if (f.discs.length && f.discs.indexOf(disciplineOf(d, vocab)) < 0) {
      const any = devicePorts(d).some(function (p) { return f.discs.indexOf(mediumDiscipline(p.medium, vocab)) >= 0; });
      if (!any) return;
    }
    if (f.query) {
      const hay = [d.id, d.name, d.manufacturer, d.model, d.sub, d.code].concat(d.aliases || []).filter(Boolean).join(' ').toLowerCase();
      if (hay.indexOf(f.query) < 0) return;
    }
    const portsById = {};
    devicePorts(d).forEach(function (p) { portsById[p.id] = p; });
    function peerOf(c, mine) {
      const other = mine === 'from' ? c.to : c.from;
      const pd = byId[other && other.device];
      const pp = pd && other.port ? (devicePorts(pd).filter(function (x) { return x.id === other.port; })[0] || null) : null;
      return {
        peer_device: other ? other.device : null,
        peer_name: pd ? (pd.name || pd.id) : (other ? other.device : null),
        peer_port: other && other.port ? other.port : null,
        peer_port_name: pp ? (pp.name || pp.id) : (other && other.port ? other.port : null),
        peer_label: pp && pp.label ? pp.label : null,
      };
    }
    function cableRows(port) {
      const rows = [];
      cables.forEach(function (c) {
        if (c.auto) return;
        let mine = null;
        if (c.from && c.from.device === d.id && (c.from.port || null) === port.id) mine = 'from';
        else if (c.to && c.to.device === d.id && (c.to.port || null) === port.id) mine = 'to';
        if (!mine) return;
        const r = emptyRow(port);
        Object.assign(r, peerOf(c, mine));
        r.cable = c.id;
        r.tag = c.tag || null;
        r.medium = c.medium || port.medium || null;
        r.source = 'cable';
        rows.push(r);
      });
      return rows;
    }
    function routeRows(port) {
      const rows = [];
      routes.forEach(function (rt) {
        let mine = null;
        if (rt.from && rt.from.device === d.id && (rt.from.port || null) === port.id) mine = 'from';
        else if (rt.to && rt.to.device === d.id && (rt.to.port || null) === port.id) mine = 'to';
        if (!mine) return;
        const other = mine === 'from' ? rt.to : rt.from;
        const pd = byId[other && other.device];
        const r = emptyRow(port);
        r.peer_device = other ? other.device : null;
        r.peer_name = pd ? (pd.name || pd.id) : (other ? other.device : null);
        r.peer_port = other && other.port ? other.port : null;
        r.peer_port_name = (other && (other.channel || other.port)) || null;
        r.peer_label = rt.label || null;
        r.medium = rt.medium || port.medium || null;
        r.source = rt.kind || 'import';
        rows.push(r);
      });
      return rows;
    }
    const sections = [];
    let cur = null;
    devicePorts(d).forEach(function (p) {
      const title = p.group || (shortOf(p.medium, vocab) + ' ' + dirWord(p.dir));
      if (!cur || cur._key !== title) {
        cur = { _key: title, title: title, dir: p.dir || 'io', medium: p.medium || null, rows: [] };
        sections.push(cur);
      } else if (cur.dir !== (p.dir || 'io')) {
        cur.dir = 'io';
      }
      let rows = cableRows(p);
      if (!rows.length) rows = [emptyRow(p)];
      rows = rows.concat(routeRows(p));
      rows.forEach(function (r) { cur.rows.push(r); });
    });
    // device-level cable endpoints
    const devRows = [];
    let dirs = {};
    cables.forEach(function (c) {
      if (c.auto) return;
      let mine = null;
      if (c.from && c.from.device === d.id && !c.from.port) mine = 'from';
      else if (c.to && c.to.device === d.id && !c.to.port) mine = 'to';
      if (!mine) return;
      dirs[mine === 'from' ? 'out' : 'in'] = true;
      const r = emptyRow(null);
      Object.assign(r, peerOf(c, mine));
      r.cable = c.id;
      r.tag = c.tag || null;
      r.medium = c.medium || null;
      r.source = 'cable';
      devRows.push(r);
    });
    if (devRows.length) {
      const dd = dirs.in && dirs.out ? 'io' : dirs.in ? 'in' : 'out';
      sections.push({ _key: '\u0000device', title: 'Device', dir: dd, medium: devRows[0].medium, rows: devRows });
    }
    let out = sections.map(function (s) { return { title: s.title, dir: s.dir, medium: s.medium, rows: s.rows }; });
    if (f.onlyPatched) {
      out = out.map(function (s) { return { title: s.title, dir: s.dir, medium: s.medium, rows: s.rows.filter(function (r) { return !!r.source; }) }; }).filter(function (s) { return s.rows.length; });
      if (!out.length) return;
    }
    blocks.push({
      device: d.id,
      name: d.name || d.id,
      model: ((d.manufacturer || '') + ' ' + (d.model || '')).trim() || d.sub || '',
      room: d.room || '',
      discipline: disciplineOf(d, vocab),
      kind: d.kind || 'other',
      sections: out,
    });
  });
  return blocks;
}

function csvField(v) {
  const s = v === null || v === undefined ? '' : String(v);
  if (/[",\r\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
  return s;
}

export function patchTableRows(blocks) {
  const rows = [];
  (blocks || []).forEach(function (b) {
    (b.sections || []).forEach(function (s) {
      (s.rows || []).forEach(function (r) {
        rows.push({
          room: b.room || '',
          device: b.name || '',
          section: s.title || '',
          dir: s.dir || '',
          port: r.port ? (r.label || r.port_name || r.port) : '',
          label: r.label || '',
          peer_device: r.peer_name || '',
          peer_port: r.peer_port ? (r.peer_label || r.peer_port_name || r.peer_port) : (r.peer_port_name || ''),
          cable_tag: r.tag || '',
          medium: r.medium || '',
          source: r.source || '',
        });
        Object.defineProperty(rows[rows.length - 1], '_dir', { value: s.dir || '' });
        Object.defineProperty(rows[rows.length - 1], '_fields', { value: r.fields || null });
      });
    });
  });
  return rows;
}

// Custom columns (Knox "+ Column"): `settings.patch_columns = {in: [{id, label}], out: [...]}`;
// the values live on the port as `port.fields[<id>]`. In and Out columns are separate lists.
export const PT_SIDES = ['in', 'out'];
const COL_ID_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;

export function customColumns(doc) {
  const raw = doc && doc.settings && doc.settings.patch_columns;
  const out = { in: [], out: [] };
  PT_SIDES.forEach(function (side) {
    const seen = {};
    ((raw && Array.isArray(raw[side])) ? raw[side] : []).forEach(function (c) {
      if (!c || typeof c.id !== 'string' || !COL_ID_RE.test(c.id) || seen[c.id]) return;
      seen[c.id] = true;
      out[side].push({ id: c.id, label: String(c.label || c.id) });
    });
  });
  return out;
}

// Which custom-column sides a row of direction `dir` fills (an I/O port fills both).
export function sidesForDir(dir) {
  return dir === 'in' ? ['in'] : dir === 'out' ? ['out'] : ['in', 'out'];
}

function columnId(label, taken) {
  const base = String(label || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 24) || 'col';
  let id = base, n = 2;
  while (taken.indexOf(id) >= 0) id = base + '-' + (n++);
  return id;
}

function columnsOp(cols) {
  return [{ op: 'root', key: 'settings', value: { patch_columns: { in: cols.in, out: cols.out } } }];
}

export function addColumnOps(doc, side, label) {
  const text = String(label || '').trim().slice(0, 40);
  if (!text || PT_SIDES.indexOf(side) < 0) return { ops: [], id: null };
  const cols = customColumns(doc);
  const id = columnId(text, cols.in.concat(cols.out).map(function (c) { return c.id; }));
  cols[side] = cols[side].concat([{ id: id, label: text }]);
  return { ops: columnsOp(cols), id: id };
}

export function renameColumnOps(doc, side, id, label) {
  const text = String(label || '').trim().slice(0, 40);
  const cols = customColumns(doc);
  let changed = false;
  cols[side] = (cols[side] || []).map(function (c) {
    if (c.id !== id || !text || c.label === text) return c;
    changed = true;
    return { id: c.id, label: text };
  });
  return changed ? columnsOp(cols) : [];
}

// Removes the column and clears its values on every port that has one.
export function removeColumnOps(doc, side, id) {
  const cols = customColumns(doc);
  const before = (cols[side] || []).length;
  cols[side] = (cols[side] || []).filter(function (c) { return c.id !== id; });
  if (cols[side].length === before) return [];
  let ops = columnsOp(cols);
  const stillUsed = cols.in.concat(cols.out).some(function (c) { return c.id === id; });
  if (stillUsed) return ops;
  ((doc && doc.devices) || []).forEach(function (d) {
    let hit = false;
    const ports = devicePorts(d).map(function (p) {
      if (!p.fields || !Object.prototype.hasOwnProperty.call(p.fields, id)) return p;
      hit = true;
      const np = Object.assign({}, p, { fields: Object.assign({}, p.fields) });
      delete np.fields[id];
      if (!Object.keys(np.fields).length) delete np.fields;
      return np;
    });
    if (hit) ops = ops.concat(setPortsOps(doc, d.id, ports));
  });
  return ops;
}

export function portFieldOps(doc, deviceId, portId, colId, value) {
  const d = ((doc && doc.devices) || []).filter(function (x) { return x.id === deviceId; })[0];
  if (!d || !portId) return [];
  const text = value == null ? '' : String(value).trim().slice(0, 500);
  let changed = false;
  const ports = devicePorts(d).map(function (p) {
    if (p.id !== portId) return p;
    const cur = (p.fields && p.fields[colId]) || '';
    if (cur === text) return p;
    changed = true;
    const np = Object.assign({}, p, { fields: Object.assign({}, p.fields || {}) });
    if (text) np.fields[colId] = text; else delete np.fields[colId];
    if (!Object.keys(np.fields).length) delete np.fields;
    return np;
  });
  return changed ? setPortsOps(doc, d.id, ports) : [];
}

// Inline "change cable type" (Knox per-row cable-type dot).
export function cableMediumOps(doc, cableId, medium) {
  const c = ((doc && doc.cables) || []).filter(function (x) { return x.id === cableId; })[0];
  if (!c || !medium || c.medium === medium) return [];
  return [{ op: 'merge', coll: 'cables', id: cableId, value: { medium: medium } }];
}

// Flat CSV header + cells for the custom columns: "<label> (in)" / "<label> (out)".
export function customCsvColumns(cols) {
  const c = cols || { in: [], out: [] };
  return (c.in || []).map(function (x) { return { side: 'in', id: x.id, label: x.label + ' (in)' }; })
    .concat((c.out || []).map(function (x) { return { side: 'out', id: x.id, label: x.label + ' (out)' }; }));
}

function customCell(col, dir, fields) {
  if (!fields || sidesForDir(dir).indexOf(col.side) < 0) return '';
  return fields[col.id] || '';
}

export function patchTableCsv(blocks, cols) {
  const extra = customCsvColumns(cols);
  const lines = [PATCH_COLUMNS.map(function (c) { return csvField(c.label); }).concat(extra.map(function (c) { return csvField(c.label); })).join(',')];
  patchTableRows(blocks).forEach(function (r) {
    lines.push(PATCH_COLUMNS.map(function (c) { return csvField(r[c.key]); }).concat(extra.map(function (c) { return csvField(customCell(c, r._dir, r._fields)); })).join(','));
  });
  return lines.join('\r\n') + '\r\n';
}

// ------------------------------------------------------------ block order and stats (Knox sort / collapse)

export const PT_SORTS = ['map', 'name', 'category', 'patched'];
export const PT_SORT_LABELS = { map: 'Map order', name: 'Device name', category: 'Category', patched: 'Most patched' };

export function blockStats(block) {
  let ports = 0, patched = 0;
  ((block && block.sections) || []).forEach(function (s) {
    (s.rows || []).forEach(function (r) {
      if (r.port) ports += 1;
      if (r.peer_device) patched += 1;
    });
  });
  return { ports: ports, patched: patched };
}

// Stable: equal keys keep map (document) order.
export function sortBlocks(blocks, mode, vocab) {
  const list = (blocks || []).map(function (b, i) { return { b: b, i: i }; });
  if (PT_SORTS.indexOf(mode) < 1) return list.map(function (x) { return x.b; });
  const discs = (vocab && vocab.disciplines) || {};
  const kinds = (vocab && vocab.kinds) || {};
  const discOrder = Object.keys(discs);
  function name(b) { return String(b.name || b.device || '').toLowerCase(); }
  function cmpName(a, b) { return name(a).localeCompare(name(b), undefined, { numeric: true }); }
  list.sort(function (x, y) {
    const a = x.b, b = y.b;
    let c = 0;
    if (mode === 'category') {
      const da = discOrder.indexOf(a.discipline), db = discOrder.indexOf(b.discipline);
      c = (da < 0 ? 99 : da) - (db < 0 ? 99 : db);
      if (!c) c = String((kinds[a.kind] && kinds[a.kind].label) || a.kind || '').localeCompare(String((kinds[b.kind] && kinds[b.kind].label) || b.kind || ''));
      if (!c) c = cmpName(a, b);
    } else if (mode === 'patched') {
      c = blockStats(b).patched - blockStats(a).patched;
      if (!c) c = cmpName(a, b);
    } else {
      c = cmpName(a, b);
    }
    return c || x.i - y.i;
  });
  return list.map(function (x) { return x.b; });
}

export function patchCellOps(doc, rowRef, field, value) {
  rowRef = rowRef || {};
  if (field === 'label') {
    if (!rowRef.port) return [];
    return renameOps(doc, { coll: 'devices', id: rowRef.device, port: rowRef.port }, value);
  }
  if (field === 'clear') {
    return rowRef.cable ? disconnectOps(doc, rowRef.cable) : [];
  }
  if (field === 'peer') {
    if (!value || !value.device) return [];
    if (rowRef.cable) {
      const c = ((doc && doc.cables) || []).filter(function (x) { return x.id === rowRef.cable; })[0];
      if (!c) return [];
      const mineFrom = c.from && c.from.device === rowRef.device && (c.from.port || null) === (rowRef.port || null);
      return repatchOps(doc, rowRef.cable, mineFrom ? 'to' : 'from', value);
    }
    const dev = ((doc && doc.devices) || []).filter(function (x) { return x.id === rowRef.device; })[0];
    const port = dev ? devicePorts(dev).filter(function (p) { return p.id === rowRef.port; })[0] : null;
    const here = { device: rowRef.device, port: rowRef.port || null };
    if (port && port.dir === 'in') return connectOps(doc, value, here, {});
    return connectOps(doc, here, value, {});
  }
  return [];
}

export function blockPortCount(block) {
  let n = 0;
  (block.sections || []).forEach(function (s) { n += s.rows.length; });
  return n;
}

// ------------------------------------------------------------ Rows mode (docs/ui-audit.md B.3 PT)

export const PT_MODES = ['blocks', 'rows'];

// URL `mode` beats the stored explicit choice (table state extra.mode), which
// beats the layout default (rows at sm, blocks at md/lg).
export function pickMode(query, stored, layout) {
  const q = query && query.mode;
  if (PT_MODES.indexOf(q) >= 0) return { mode: q, source: 'url' };
  if (PT_MODES.indexOf(stored) >= 0) return { mode: stored, source: 'stored' };
  return { mode: layout === 'sm' ? 'rows' : 'blocks', source: 'default' };
}

export function peerPortText(row) {
  if (!row || !row.peer_device) return '';
  return row.peer_label || row.peer_port_name || row.peer_port || 'device';
}

// One flat record per patch-table row (the DataTable rows of Rows mode). Ids are
// stable across renders: device|port|cable, or a per-port counter for import rows.
export function patchRows(blocks, doc, vocab) {
  const rooms = {};
  ((doc && doc.rooms) || []).forEach(function (r) { rooms[r.id] = r.name || r.id; });
  const devs = {};
  ((doc && doc.devices) || []).forEach(function (d) { devs[d.id] = d; });
  const discs = (vocab && vocab.disciplines) || {};
  const out = [];
  (blocks || []).forEach(function (b) {
    const ports = {};
    devicePorts(devs[b.device] || {}).forEach(function (p) { ports[p.id] = p; });
    const seen = {};
    (b.sections || []).forEach(function (s) {
      (s.rows || []).forEach(function (r) {
        const p = r.port ? ports[r.port] : null;
        const dir = (p && p.dir) || s.dir || 'io';
        const disc = mediumDiscipline(r.medium, vocab);
        const media = (vocab && vocab.media) || {};
        const m = media[r.medium] || null;
        let tail = 'free';
        if (r.cable) tail = 'c:' + r.cable;
        else if (r.source) {
          const k = b.device + '|' + (r.port || '') + '|' + r.source;
          seen[k] = (seen[k] || 0) + 1;
          tail = 's:' + r.source + ':' + seen[k];
        }
        out.push({
          id: b.device + '|' + (r.port || '') + '|' + tail,
          device: b.device,
          device_name: b.name,
          discipline: b.discipline,
          room: b.room || '',
          room_name: b.room ? (rooms[b.room] || b.room) : 'Shared inventory',
          port: r.port || null,
          port_name: r.port ? (r.port_name || r.port) : '',
          label: r.label || '',
          dir: dir === 'in' ? 'In' : dir === 'out' ? 'Out' : 'I/O',
          signal: r.medium ? ((discs[disc] && discs[disc].label) || disc) : '',
          signal_key: r.medium ? disc : '',
          medium: r.medium || '',
          medium_label: r.medium ? ((m && m.label) || r.medium) : '',
          peer_device: r.peer_device || null,
          peer_name: r.peer_device ? (r.peer_name || r.peer_device) : '',
          peer_port: r.peer_port || null,
          peer_port_text: peerPortText(r),
          cable: r.cable || null,
          tag: r.tag || '',
          source: r.source || null,
          dir_key: dir,
          fields: r.fields || null,
        });
      });
    });
  });
  return out;
}

// Distinct doc cables among rows (a cable shows twice when both of its ends are listed).
export function rowCables(rows) {
  const out = [];
  (rows || []).forEach(function (r) {
    if (r && r.cable && r.source === 'cable' && out.indexOf(r.cable) < 0) out.push(r.cable);
  });
  return out;
}

export { portLabel };
