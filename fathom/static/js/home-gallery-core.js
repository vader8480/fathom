// Pure core of the home project gallery (SPEC §6.13.7a, FR-GAL-01..04): folder groups, the card
// menu, the privacy badge and the plain-language access explanation. No DOM, so it imports in Node.
// Access comes from the existing roles only: admins always have full access, the server-wide role
// with per-project overrides decides the rest, share links are the only per-project outside access,
// and the public viewer (FATHOM_PUBLIC_VIEW) is server-wide.

import { projectCards } from './home-core.js';

export const NO_FOLDER_LABEL = 'No folder';
export const ROLE_LABELS = { admin: 'Admin', editor: 'Editor', viewer: 'Viewer' };
const RANK = { viewer: 1, editor: 2, admin: 3 };

function arr(x) {
  return Array.isArray(x) ? x : [];
}

function str(v) {
  return v === undefined || v === null ? '' : String(v);
}

function plural(n, one, many) {
  return n + ' ' + (n === 1 ? one : many);
}

export function atLeast(role, needed) {
  return (RANK[role] || 0) >= (RANK[needed] || 99);
}

// Server-wide role from the session: login off means everyone is the admin `local`.
export function serverRole(session) {
  const s = session || {};
  if (!s.auth_enabled) return 'admin';
  return str(s.user && s.user.role) || 'viewer';
}

// Folder groups in folder-name order, then "No folder". Empty folders are kept so they can be
// renamed, deleted or moved into. Each card is a home-core project card plus folder, role,
// share_links and locked from the project list.
export function folderGroups(projects, folders, current) {
  const list = arr(projects).filter(function (p) { return p && p.name; });
  const cards = projectCards(list, current);
  const byName = {};
  list.forEach(function (p, i) {
    byName[cards[i].name] = Object.assign({}, cards[i], {
      folder: str(p.folder), role: str(p.role) || 'viewer', locked: !!p.locked, members_only: p.members_only === true,
      share_links: typeof p.share_links === 'number' ? p.share_links : null,
    });
  });
  const known = {};
  const groups = arr(folders).filter(function (f) { return f && f.id; }).map(function (f) {
    known[f.id] = true;
    return { id: str(f.id), name: str(f.name) || str(f.id), cards: [] };
  });
  const loose = { id: '', name: NO_FOLDER_LABEL, cards: [] };
  list.forEach(function (p) {
    const c = byName[str(p.name)];
    const g = c.folder && known[c.folder] ? groups.find(function (x) { return x.id === c.folder; }) : loose;
    g.cards.push(c);
  });
  groups.push(loose);
  return groups.filter(function (g) { return g.id || g.cards.length; });
}

// Whether "Make signed-in only" can mean anything here (mirrors gallery.make_private_support).
export function privateSupport(session) {
  const s = session || {};
  if (!s.auth_enabled) {
    return { supported: false, code: 'auth_off', reason: 'Sign-in is off on this server, so anyone who can reach it has full access to every project.' };
  }
  if (s.public_view) {
    return { supported: false, code: 'public_view', reason: 'This server\u2019s public viewer shows every project read-only to anyone, so no project can be limited to signed-in accounts.' };
  }
  return { supported: true, code: '', reason: '' };
}

// Small badge on a card: what outsiders can do. Viewers do not get share counts, so no badge.
export function privacyBadge(card, session) {
  const sup = privateSupport(session);
  if (sup.code === 'auth_off') return { key: 'open', text: 'No sign-in' };
  if (card && card.members_only) return { key: 'members', text: 'Members only' };
  if (sup.code === 'public_view') return { key: 'public', text: 'Public viewer' };
  if (!card || card.share_links === null || card.share_links === undefined) return null;
  if (card.share_links > 0) return { key: 'shared', text: plural(card.share_links, 'share link', 'share links') };
  return { key: 'private', text: 'Signed-in only' };
}

// Card menu items, in order. `extra` lets another unit add items (e.g. Duplicate) without editing
// this list. Disabled items carry the reason shown as their title.
export function cardMenu(card, session, extra) {
  const role = str(card && card.role) || 'viewer';
  const edit = atLeast(role, 'editor');
  const sup = privateSupport(session);
  const items = [
    { key: 'open', label: 'Open' },
    { key: 'move', label: 'Move to\u2026', disabled: !edit, reason: edit ? '' : 'Moving needs the editor role on this project.' },
  ];
  arr(extra).forEach(function (x) { if (x && x.key) items.push(x); });
  let reason = '';
  if (!edit) reason = 'Revoking share links needs the editor role on this project.';
  else if (!sup.supported) reason = sup.reason;
  else if (card.share_links === 0) reason = 'Already signed-in only: it has no share links.';
  items.push({ key: 'private', label: 'Make signed-in only\u2026', disabled: !!reason, reason: reason });
  let members = '';
  if (role !== 'admin') members = 'Only admins can turn Members only on or off.';
  else if (sup.code === 'auth_off') members = sup.reason;
  items.push({ key: 'members', label: card && card.members_only ? 'Members only: on\u2026' : 'Members only\u2026', disabled: !!members, reason: members });
  items.push({ key: 'access', label: 'Who has access\u2026', disabled: !edit, reason: edit ? '' : 'Your access: ' + ROLE_LABELS[role] + '. Ask an editor or admin for the full list.' });
  let trash = '';
  if (role !== 'admin') trash = 'Only admins can move a project to the trash.';
  else if (card.current) trash = 'This is the project you have open. Open another project first.';
  items.push({ key: 'trash', label: 'Move to trash\u2026', danger: true, disabled: !!trash, reason: trash });
  return items;
}

// Duplicate (FR-GAL-07), passed to cardMenu as an extra item by home.js. The copy needs the editor
// role on the project and, with sign-in on, the server-wide editor role (it creates a project).
// guess: the first free "<name>-copy[-n]".
export function duplicateItem(card, session, taken) {
  const role = str(card && card.role) || 'viewer';
  const used = {};
  arr(taken).forEach(function (n) { used[str(n)] = true; });
  const base = str(card && card.name);
  let guess = base + '-copy';
  for (let i = 2; used[guess]; i++) guess = base + '-copy-' + i;
  let reason = '';
  if (!atLeast(role, 'editor')) reason = 'Duplicating needs the editor role on this project.';
  else if (!atLeast(serverRole(session), 'editor')) reason = 'Creating projects needs the editor role on this server.';
  else if (card.members_only === true && serverRole(session) !== 'admin') reason = MEMBERS_ONLY_DUP;
  return { key: 'duplicate', label: 'Duplicate\u2026', disabled: !!reason, reason: reason, guess: guess,
    notice: card.members_only === true ? MEMBERS_ONLY_COPY : '' };
}

const MEMBERS_ONLY_DUP = 'Only admins can duplicate a members-only project: the copy is members-only too and starts with no members.';
const MEMBERS_ONLY_COPY = 'This project is members-only, so the copy is members-only too and starts with no members: only admins can open it until you add members.';

// What the copy gets and what stays behind, for the prompt and the toast.
export const DUPLICATE_NOTE = 'The copy gets the model and files, lands in the same folder and starts with draft inventory. ' +
  'History, share links and per-project access settings stay with the original; devices get new label codes.';

// ---------------------------------------------------------------- undo / redo (FR-GAL-06)
// Organisational actions only: folder create / rename / delete, Move to, Move to trash and
// Restore. An entry is plain data; steps() turns it into API ops and checkOps() refuses to act
// when someone changed the gallery since (the op's expectation no longer holds).
//
// Entries: {type: 'create', id, name} | {type: 'rename', id, from, to} |
// {type: 'delete', id, name, members: [project]} | {type: 'move', project, title, from, fromName, to, toName} |
// {type: 'trash' | 'restore', project, title, dir} | {type: 'batch', label, entries: [entry]}.

function q(s) {
  return '\u201c' + str(s) + '\u201d';
}

export function historyLabel(e) {
  if (!e) return '';
  switch (e.type) {
    case 'create': return 'create folder ' + q(e.name);
    case 'rename': return 'rename folder ' + q(e.from) + ' to ' + q(e.to);
    case 'delete': return 'delete folder ' + q(e.name);
    case 'move': return 'move ' + q(e.title || e.project) + ' to ' + (e.to ? str(e.toName) || 'a folder' : NO_FOLDER_LABEL);
    case 'trash': return 'move ' + q(e.title || e.project) + ' to the trash';
    case 'restore': return 'restore ' + q(e.title || e.project) + ' from the trash';
    case 'batch': return str(e.label) || (arr(e.entries).length ? historyLabel(e.entries[e.entries.length - 1]) : '');
    default: return '';
  }
}

// API ops for undoing (dir 'undo') or redoing (dir 'redo') an entry, in run order.
// Op shapes: {op: 'createFolder', id, name} | {op: 'deleteFolder', id, name, emptyOnly} |
// {op: 'renameFolder', id, name, expect} | {op: 'move', project, folder, expect, optional} |
// {op: 'trash', project} | {op: 'restore', dir, project}.
export function steps(e, dir) {
  const undo = dir === 'undo';
  if (!e) return [];
  switch (e.type) {
    case 'create':
      return undo ? [{ op: 'deleteFolder', id: e.id, name: e.name, emptyOnly: true }] : [{ op: 'createFolder', id: e.id, name: e.name }];
    case 'rename':
      return [{ op: 'renameFolder', id: e.id, name: undo ? e.from : e.to, expect: undo ? e.to : e.from }];
    case 'delete':
      return undo
        ? [{ op: 'createFolder', id: e.id, name: e.name }].concat(arr(e.members).map(function (p) { return { op: 'move', project: p, folder: e.id, expect: '', optional: true }; }))
        : [{ op: 'deleteFolder', id: e.id, name: e.name, emptyOnly: false }];
    case 'move':
      return [{ op: 'move', project: e.project, folder: undo ? e.from : e.to, expect: undo ? e.to : e.from }];
    case 'trash':
      return undo ? [{ op: 'restore', dir: e.dir, project: e.project }] : [{ op: 'trash', project: e.project }];
    case 'restore':
      return undo ? [{ op: 'trash', project: e.project }] : [{ op: 'restore', dir: e.dir, project: e.project }];
    case 'batch': {
      const kids = arr(e.entries).slice();
      if (undo) kids.reverse();
      return kids.reduce(function (out, k) { return out.concat(steps(k, dir)); }, []);
    }
    default: return [];
  }
}

function lower(s) {
  return str(s).toLowerCase();
}

// Checks ops against the current gallery, simulating each so a batch is judged in order.
// state: {folders: [{id, name}], projects: [{name, folder}], trash: [dir] | null (not loaded), current}.
// Returns {ops: runnable ops (optional ones that no longer apply dropped), problem: '' | why not}.
export function checkOps(ops, state) {
  state = state || {};
  const folders = arr(state.folders).map(function (f) { return { id: str(f.id), name: str(f.name) }; });
  const projects = {};
  arr(state.projects).forEach(function (p) { if (p && p.name) projects[p.name] = str(p.folder); });
  const trash = state.trash ? arr(state.trash).slice() : null;
  const folderBy = function (id) { return folders.find(function (f) { return f.id === id; }); };
  const nameOf = function (id) { const f = folderBy(id); return f ? f.name : id; };
  const live = function (name) { return Object.prototype.hasOwnProperty.call(projects, name); };
  const out = [];
  for (let i = 0; i < arr(ops).length; i++) {
    const o = ops[i];
    let problem = '';
    if (o.op === 'createFolder') {
      if (folderBy(o.id)) problem = 'that folder already exists again';
      else if (folders.some(function (f) { return lower(f.name) === lower(o.name); })) problem = 'another folder is now called ' + q(o.name);
      else folders.push({ id: o.id, name: o.name });
    } else if (o.op === 'deleteFolder') {
      const holds = Object.keys(projects).filter(function (n) { return projects[n] === o.id; });
      if (!folderBy(o.id)) problem = 'folder ' + q(o.name) + ' is already gone';
      else if (o.emptyOnly && holds.length) problem = 'folder ' + q(o.name) + ' now holds ' + plural(holds.length, 'project', 'projects') + '; delete it from its menu instead';
      else {
        folders.splice(folders.indexOf(folderBy(o.id)), 1);
        holds.forEach(function (n) { projects[n] = ''; });
      }
    } else if (o.op === 'renameFolder') {
      const f = folderBy(o.id);
      if (!f) problem = 'folder ' + q(o.expect) + ' is gone';
      else if (f.name !== o.expect) problem = 'the folder is now called ' + q(f.name);
      else if (folders.some(function (x) { return x !== f && lower(x.name) === lower(o.name); })) problem = 'another folder is now called ' + q(o.name);
      else f.name = o.name;
    } else if (o.op === 'move') {
      if (!live(o.project)) problem = q(o.project) + ' is no longer on the list';
      else if (projects[o.project] !== str(o.expect)) problem = q(o.project) + ' has been moved to ' + (projects[o.project] ? nameOf(projects[o.project]) : NO_FOLDER_LABEL) + ' since';
      else if (o.folder && !folderBy(o.folder)) problem = 'its folder is gone';
      else projects[o.project] = str(o.folder);
      if (problem && o.optional) continue;
    } else if (o.op === 'trash') {
      if (!live(o.project)) problem = q(o.project) + ' is not on the list';
      else if (o.project === state.current) problem = q(o.project) + ' is the project you have open';
      else delete projects[o.project];
    } else if (o.op === 'restore') {
      if (live(o.project)) problem = 'a project named ' + q(o.project) + ' is on the list';
      else if (trash && trash.indexOf(o.dir) < 0) problem = q(o.project) + ' is no longer in the trash';
      else {
        projects[o.project] = '';
        if (trash) trash.splice(trash.indexOf(o.dir), 1);
      }
    }
    if (problem) return { ops: [], problem: problem };
    out.push(o);
  }
  return { ops: out, problem: '' };
}

// Undo / redo stacks of entries (newest last). No I/O: the gallery runs the ops and then calls
// done('undo' | 'redo'), or drop() when an entry can no longer be applied.
export function createHistory(limit) {
  const max = limit || 50;
  const undo = [];
  const redo = [];
  return {
    push: function (e) { undo.push(e); if (undo.length > max) undo.shift(); redo.length = 0; },
    peek: function (dir) { const s = dir === 'redo' ? redo : undo; return s.length ? s[s.length - 1] : null; },
    done: function (dir) {
      const from = dir === 'redo' ? redo : undo;
      const to = dir === 'redo' ? undo : redo;
      const e = from.pop();
      if (e) to.push(e);
      return e || null;
    },
    drop: function (dir) { return (dir === 'redo' ? redo : undo).pop() || null; },
    clear: function () { undo.length = 0; redo.length = 0; },
    size: function (dir) { return (dir === 'redo' ? redo : undo).length; },
  };
}

// Trash cards (newest first): when each entry is deleted for good under the retention period.
export function trashCards(items, retentionDays, now) {
  const days = Number(retentionDays) > 0 ? Number(retentionDays) : 0;
  const t0 = typeof now === 'number' ? now : Date.now();
  return arr(items).filter(function (t) { return t && t.dir; }).map(function (t) {
    const at = Date.parse(str(t.trashed_at));
    const until = days && !isNaN(at) ? at + days * 86400000 : null;
    const left = until === null ? null : Math.max(0, Math.ceil((until - t0) / 86400000));
    return {
      dir: str(t.dir), name: str(t.name) || str(t.dir), by: str(t.trashed_by), at: str(t.trashed_at),
      counts: plural(Number(t.rooms) || 0, 'room', 'rooms') + ' \u00b7 ' + plural(Number(t.devices) || 0, 'device', 'devices'),
      until: until, daysLeft: left,
      note: left === null ? 'Kept until an admin deletes it in Settings \u203a Trash.'
        : left === 0 ? 'Deleted for good today.' : 'Deleted for good in ' + plural(left, 'day', 'days') + '.',
    };
  });
}

// Move to choices: every folder plus No folder, the current one marked.
export function moveChoices(folders, currentFolder) {
  const cur = str(currentFolder);
  const out = [{ id: '', name: NO_FOLDER_LABEL, current: !cur }];
  arr(folders).forEach(function (f) {
    if (f && f.id) out.push({ id: str(f.id), name: str(f.name) || str(f.id), current: f.id === cur });
  });
  return out;
}

function who(g) {
  const n = (g && g.count) || 0;
  const names = arr(g && g.names);
  return names.length ? names.join(', ') : plural(n, 'person', 'people');
}

// Plain-language lines for the access dialog, from GET …/access.
export function accessLines(a) {
  a = a || {};
  const lines = [];
  if (!a.auth_enabled) {
    lines.push({ key: 'auth_off', text: 'Sign-in is off on this server: anyone who can reach it opens this project with full (admin) access.' });
    return lines;
  }
  lines.push({ key: 'admin', text: 'Full access, always: ' + who(a.admin) + ' (admins; Make signed-in only never changes this).' });
  if (a.editor && a.editor.count) lines.push({ key: 'editor', text: 'Can edit: ' + who(a.editor) + '.' });
  if (a.viewer && a.viewer.count) lines.push({ key: 'viewer', text: 'Can view: ' + who(a.viewer) + '.' });
  if (a.overrides) lines.push({ key: 'overrides', text: plural(a.overrides, 'person has', 'people have') + ' a role set for this project only (Settings \u203a Users \u203a Access).' });
  if (a.disabled) lines.push({ key: 'disabled', text: plural(a.disabled, 'disabled account', 'disabled accounts') + ' cannot sign in.' });
  if (a.members_only) {
    lines.push({ key: 'members_only', text: 'Members only: just admins and the people with a role set for this project can find or open it. ' +
      (a.no_access ? plural(a.no_access, 'other account sees', 'other accounts see') : 'Other accounts see') + ' \u201cnot found\u201d, and so does anyone not signed in (public viewer included).' });
    lines.push({ key: 'links', text: 'Share links cannot be created or restored while Members only is on.' });
    return lines;
  }
  lines.push({ key: 'signed_in', text: 'Every enabled account can at least view every project unless an admin turns on Members only for it.' });
  if (a.public_view) {
    lines.push({ key: 'public_view', text: 'Anyone, without signing in, can view it read-only at /p/' + str(a.project) + ': the server\u2019s public viewer is on (FATHOM_PUBLIC_VIEW).' });
  }
  const active = arr(a.share_links).filter(function (l) { return l.active; });
  if (active.length) {
    lines.push({ key: 'links', text: 'Anyone with one of ' + plural(active.length, 'share link', 'share links') + ' can view it read-only' + (active.some(function (l) { return l.scope === 'sop'; }) ? ' (SOP-only links show just the procedures)' : '') + '.' });
  } else if (!a.public_view) {
    lines.push({ key: 'links', text: 'No share links: nobody outside the signed-in accounts can open it.' });
  }
  return lines;
}

// The Make signed-in only confirmation: exactly what changes and what does not.
// {head, links: [text], notes: [text]}.
export function privateConfirm(a) {
  a = a || {};
  const links = arr(a.share_links);
  const notes = [];
  if (links.some(function (l) { return l.scope === 'sop'; })) notes.push('Printed QR labels that use these links stop working until you undo.');
  notes.push('Signed-in roles do not change: admins keep full access, editors and viewers keep theirs.');
  notes.push('You can bring the links back with Undo, or later from Who has access.');
  return {
    head: links.length ? 'Revoke ' + plural(links.length, 'share link', 'share links') + ':' : 'There are no share links to revoke.',
    links: links.map(function (l) { return (l.label || l.token) + (l.scope === 'sop' ? ' (SOPs only)' : '') + (l.active ? '' : ' (expired)'); }),
    notes: notes,
  };
}

// The Members only dialog (FR-ACC-03) from GET .../members-only: who keeps access, who loses it and
// what blocks the change. {on, title, keep: [text], lose: text, blockers: [{code, reason}], notes: [text],
// action, canApply}.
export function membersDialog(m) {
  m = m || {};
  const on = !!m.members_only;
  const members = arr(m.members);
  const admins = m.admins || {};
  const keep = ['Admins, always: ' + (arr(admins.names).join(', ') || 'none') + '.'];
  members.forEach(function (x) {
    keep.push(str(x.username) + ' \u2014 ' + (x.role === 'editor' ? 'can edit' : 'can view') + (x.disabled ? ' (account disabled)' : '') + '.');
  });
  if (!members.length) keep.push('Nobody else has a role set for this project (Settings \u203a Users \u203a Access).');
  const blockers = on ? [] : arr(m.blockers);
  const notes = [];
  if (on) {
    notes.push('Turning it off makes the project visible again to every enabled account with their server-wide role. Share links stay revoked until someone makes new ones.');
  } else {
    notes.push('Members need to sign in. Nothing else changes: roles, folders and data stay as they are, and you can turn it off again.');
    if (m.public_view) notes.push('The public viewer (FATHOM_PUBLIC_VIEW) stops showing this project.');
    notes.push(str(m.offline_note));
  }
  return {
    on: on,
    title: on ? 'Members only is on' : 'Make members only',
    keep: keep,
    lose: on ? '' : (m.non_members ? plural(m.non_members, 'other account', 'other accounts') + ' and anyone not signed in will no longer see it.' : 'Anyone not signed in will no longer see it.'),
    blockers: blockers,
    notes: notes.filter(Boolean),
    action: on ? 'Turn off Members only' : 'Make members only',
    canApply: on || !blockers.length,
  };
}
