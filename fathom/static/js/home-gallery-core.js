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
      folder: str(p.folder), role: str(p.role) || 'viewer', locked: !!p.locked,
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

// Whether "Make private" can mean anything here (mirrors gallery.make_private_support).
export function privateSupport(session) {
  const s = session || {};
  if (!s.auth_enabled) {
    return { supported: false, code: 'auth_off', reason: 'Sign-in is off on this server, so anyone who can reach it has full access to every project.' };
  }
  if (s.public_view) {
    return { supported: false, code: 'public_view', reason: 'This server\u2019s public viewer shows every project read-only to anyone, so no project can be private.' };
  }
  return { supported: true, code: '', reason: '' };
}

// Small badge on a card: what outsiders can do. Viewers do not get share counts, so no badge.
export function privacyBadge(card, session) {
  const sup = privateSupport(session);
  if (sup.code === 'auth_off') return { key: 'open', text: 'No sign-in' };
  if (sup.code === 'public_view') return { key: 'public', text: 'Public viewer' };
  if (!card || card.share_links === null || card.share_links === undefined) return null;
  if (card.share_links > 0) return { key: 'shared', text: plural(card.share_links, 'share link', 'share links') };
  return { key: 'private', text: 'Private' };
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
  if (!edit) reason = 'Making a project private needs the editor role on it.';
  else if (!sup.supported) reason = sup.reason;
  else if (card.share_links === 0) reason = 'Already private: it has no share links.';
  items.push({ key: 'private', label: 'Make private\u2026', disabled: !!reason, reason: reason });
  items.push({ key: 'access', label: 'Who has access\u2026', disabled: !edit, reason: edit ? '' : 'Your access: ' + ROLE_LABELS[role] + '. Ask an editor or admin for the full list.' });
  return items;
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
  lines.push({ key: 'admin', text: 'Full access, always: ' + who(a.admin) + ' (admins; Make private never changes this).' });
  if (a.editor && a.editor.count) lines.push({ key: 'editor', text: 'Can edit: ' + who(a.editor) + '.' });
  if (a.viewer && a.viewer.count) lines.push({ key: 'viewer', text: 'Can view: ' + who(a.viewer) + '.' });
  if (a.overrides) lines.push({ key: 'overrides', text: plural(a.overrides, 'person has', 'people have') + ' a role set for this project only (Settings \u203a Users \u203a Access).' });
  if (a.disabled) lines.push({ key: 'disabled', text: plural(a.disabled, 'disabled account', 'disabled accounts') + ' cannot sign in.' });
  lines.push({ key: 'signed_in', text: 'Every enabled account can at least view every project; Fathom has no per-project hiding from signed-in users.' });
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

// The Make private confirmation: exactly what changes and what does not.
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
