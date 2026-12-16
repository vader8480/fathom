// Home project gallery (SPEC §6.13.7a, FR-GAL-01..06, FR-ACC-03): project cards grouped by folder, a ⋯ menu
// per card (Open, Move to…, Make signed-in only…, Members only…, Who has access…, Move to trash…), folder actions (New
// folder…, Rename…, Delete…), Undo / Redo of those organisational actions and, for admins, the
// trash with Restore. The server decides every permission; the menu only explains it up front.
// Data shaping lives in home-gallery-core.js.

import { h } from './dom.js';
import { inlineError, skeleton } from './feedback.js';
import {
  folderGroups, cardMenu, moveChoices, privacyBadge, accessLines, privateConfirm, membersDialog, serverRole, atLeast, NO_FOLDER_LABEL,
  createHistory, historyLabel, steps, checkOps, trashCards,
} from './home-gallery-core.js';

// One undo history per tab and signed-in user, so it survives leaving Home and coming back.
const shared = { user: null, history: null };
function historyFor(session) {
  const user = session && session.auth_enabled ? String((session.user && session.user.username) || '') : '';
  if (!shared.history || shared.user !== user) {
    shared.user = user;
    shared.history = createHistory(50);
  }
  return shared.history;
}

function cap(s) {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

function errText(e) {
  return (e && e.message) || String(e || 'Something went wrong');
}

function openMenu(anchor, items, label) {
  const old = document.querySelector('.app-menu');
  if (old) old.remove();
  const menu = h('div', { class: 'app-menu hm-gal-menu', role: 'menu', 'aria-label': label });
  items.forEach(function (it) {
    menu.appendChild(h('button', {
      type: 'button', role: 'menuitem', 'data-action': it.key, disabled: !!it.disabled, title: it.reason || null, class: it.danger ? 'danger' : null,
      onclick: function () { close(); it.run(); },
    }, it.label));
    if (it.disabled && it.reason) menu.appendChild(h('div', { class: 'hm-gal-why', 'data-why': it.key }, it.reason));
  });
  document.body.appendChild(menu);
  const r = anchor.getBoundingClientRect();
  let top = r.bottom + 4;
  if (top + menu.offsetHeight > window.innerHeight - 8) top = Math.max(8, r.top - menu.offsetHeight - 4);
  menu.style.top = top + 'px';
  menu.style.left = Math.max(8, Math.min(window.innerWidth - menu.offsetWidth - 8, r.right - menu.offsetWidth)) + 'px';
  anchor.setAttribute('aria-expanded', 'true');
  const first = menu.querySelector('button:not([disabled])');
  if (first) first.focus();
  function close() {
    menu.remove();
    anchor.setAttribute('aria-expanded', 'false');
    document.removeEventListener('pointerdown', outside, true);
    document.removeEventListener('keydown', key, true);
  }
  function outside(e) { if (!menu.contains(e.target) && e.target !== anchor) close(); }
  function key(e) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); anchor.focus(); return; }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const bs = Array.prototype.slice.call(menu.querySelectorAll('button:not([disabled])'));
      const i = bs.indexOf(document.activeElement);
      const n = bs[(i + (e.key === 'ArrowDown' ? 1 : bs.length - 1)) % bs.length];
      if (n) n.focus();
    } else if (e.key === 'Tab') close();
  }
  document.addEventListener('keydown', key, true);
  setTimeout(function () { document.addEventListener('pointerdown', outside, true); }, 0);
  return { close: close, el: menu };
}

// opts: {hrefFor(name), go(name), refresh(), trashHref?(), extraItems?(card)}; refresh re-renders the home view.
export function createGallery(ctx, opts) {
  const st = { folders: [], loaded: false, error: null, loading: false, trash: null, retention: 0, busy: false };
  let dead = false;

  function session() { return ctx.session || {}; }
  function canManage() { return !!(ctx.api && ctx.api.createFolder) && atLeast(serverRole(session()), 'editor'); }
  function isAdmin() { return !!(ctx.api && ctx.api.listTrash) && serverRole(session()) === 'admin'; }
  function history() { return historyFor(session()); }
  function record(e) { history().push(e); }

  function loadTrash() {
    if (!isAdmin()) { st.trash = null; return Promise.resolve(); }
    return ctx.api.listTrash().then(function (r) {
      st.trash = (r && r.items) || [];
      st.retention = Number(r && r.retention_days) || 0;
    }, function () { st.trash = null; });
  }

  function loadFolders() {
    if (!ctx.api || typeof ctx.api.folders !== 'function') { st.loaded = true; return Promise.resolve(); }
    st.loading = true;
    return Promise.all([ctx.api.folders().then(function (r) {
      st.folders = (r && r.folders) || [];
      st.error = null;
    }, function (e) { st.error = e; }), loadTrash()]).then(function () {
      st.loading = false;
      st.loaded = true;
      if (!dead) opts.refresh();
    });
  }

  // After any change: refetch folders and the project list, then re-render.
  function reload() {
    const p = typeof ctx.reloadProjects === 'function' ? Promise.resolve(ctx.reloadProjects()).catch(function () { return null; }) : Promise.resolve();
    return Promise.all([p, loadFolders()]).then(function () { if (!dead) opts.refresh(); });
  }

  function fail(e) { ctx.toast(errText(e), 'err'); }

  // ---------------------------------------------------------------- dialogs

  function newFolder() {
    return ctx.prompt('Folder name', '', { title: 'New folder', ok: 'Create' }).then(function (name) {
      if (!name || !name.trim()) return null;
      return ctx.api.createFolder(name.trim()).then(function (r) {
        record({ type: 'create', id: r.folder.id, name: r.folder.name });
        ctx.toast('Folder "' + r.folder.name + '" created');
        return reload().then(function () { return r.folder; });
      }, function (e) { fail(e); return null; });
    });
  }

  function renameFolder(g) {
    return ctx.prompt('Folder name', g.name, { title: 'Rename folder', ok: 'Rename' }).then(function (name) {
      if (!name || !name.trim() || name.trim() === g.name) return;
      return ctx.api.renameFolder(g.id, name.trim()).then(function (r) {
        record({ type: 'rename', id: g.id, from: g.name, to: (r && r.folder && r.folder.name) || name.trim() });
        return reload();
      }, fail);
    });
  }

  function deleteFolder(g) {
    const n = g.cards.length;
    const msg = n
      ? 'Delete the folder "' + g.name + '"? Its ' + (n === 1 ? 'project' : n + ' projects') + ' (' + g.cards.map(function (c) { return c.title; }).join(', ') + ') move to ' + NO_FOLDER_LABEL + '. No project is deleted.'
      : 'Delete the empty folder "' + g.name + '"?';
    return ctx.confirm(msg, { title: 'Delete folder', ok: 'Delete folder', danger: true }).then(function (ok) {
      if (!ok) return;
      return ctx.api.deleteFolder(g.id).then(function (r) {
        const moved = (r && r.unfiled) || [];
        record({ type: 'delete', id: g.id, name: g.name, members: moved });
        ctx.toast('Folder deleted' + (moved.length ? '; ' + moved.length + ' moved to ' + NO_FOLDER_LABEL : ''));
        return reload();
      }, fail);
    });
  }

  function moveTo(card) {
    const NEW = '__new__';
    const choices = moveChoices(st.folders, card.folder);
    const select = h('select', { id: 'hm-move-to', 'aria-label': 'Folder' }, choices.map(function (c) {
      return h('option', { value: c.id, selected: c.current ? true : null }, c.name + (c.current ? ' (current)' : ''));
    }).concat(canManage() ? [h('option', { value: NEW }, 'New folder\u2026')] : []));
    const nameInput = h('input', { type: 'text', id: 'hm-move-new', maxlength: 60, placeholder: 'New folder name', hidden: true, 'aria-label': 'New folder name' });
    select.addEventListener('change', function () {
      nameInput.hidden = select.value !== NEW;
      if (!nameInput.hidden) nameInput.focus();
    });
    return ctx.openDialog({
      title: 'Move "' + card.title + '" to',
      body: h('div', { class: 'hm-gal-form' }, [
        select, nameInput,
        h('p', { class: 'muted' }, 'Folders only organise this list for everyone on the server. They do not change who can open the project.'),
      ]),
      buttons: [
        { label: 'Cancel', value: null },
        { label: 'Move', primary: true, validate: function () {
          if (select.value === NEW && !nameInput.value.trim()) { ctx.toast('Give the new folder a name', 'warn'); nameInput.focus(); return false; }
          return true;
        }, value: function () { return { folder: select.value, name: nameInput.value.trim() }; } },
      ],
    }).then(function (v) {
      if (!v) return;
      let created = null;
      const target = v.folder === NEW
        ? ctx.api.createFolder(v.name).then(function (r) { created = { type: 'create', id: r.folder.id, name: r.folder.name }; return r.folder; })
        : Promise.resolve({ id: v.folder, name: (choices.find(function (c) { return c.id === v.folder; }) || {}).name });
      return target.then(function (f) {
        if (f.id === card.folder) return reload();
        return ctx.api.moveProject(card.name, f.id).then(function () {
          const from = choices.find(function (c) { return c.current; }) || { id: '', name: NO_FOLDER_LABEL };
          const move = { type: 'move', project: card.name, title: card.title, from: from.id, fromName: from.name, to: f.id, toName: f.name };
          record(created ? { type: 'batch', label: historyLabel(move), entries: [created, move] } : move);
          ctx.toast('Moved "' + card.title + '" to ' + (f.id ? f.name : NO_FOLDER_LABEL));
          return reload();
        });
      }).catch(function (e) {
        if (created) record(created);
        fail(e);
        return reload();
      });
    });
  }

  function linesEl(lines) {
    return h('ul', { class: 'hm-gal-access' }, lines.map(function (l) { return h('li', { 'data-line': l.key }, l.text); }));
  }

  function undo(card) {
    return ctx.api.undoPrivate(card.name).then(function (r) {
      const n = ((r && r.restored) || []).length;
      ctx.toast(n === 1 ? '1 share link is back' : n + ' share links are back');
      return reload();
    }, fail);
  }

  function showAccess(card) {
    return ctx.api.projectAccess(card.name).then(function (a) {
      const body = [linesEl(accessLines(a))];
      const buttons = [{ label: 'Close', value: null }];
      if (a.revoked && a.revoked.count) {
        body.push(h('p', { class: 'muted', 'data-line': 'revoked' }, 'Make signed-in only revoked ' + a.revoked.count + ' share link' + (a.revoked.count === 1 ? '' : 's') +
          (a.revoked.by ? ' (' + a.revoked.by + ')' : '') + '; they can be brought back.'));
        buttons.unshift({ label: 'Bring back links', value: 'undo' });
      }
      if (!a.make_private.supported) body.push(h('p', { class: 'muted', 'data-line': 'unsupported' }, a.make_private.reason));
      return ctx.openDialog({ title: 'Who has access to "' + card.title + '"', body: h('div', { class: 'hm-gal-form' }, body), buttons: buttons }).then(function (v) {
        if (v === 'undo') return undo(card);
      });
    }, fail);
  }

  function makePrivate(card) {
    return ctx.api.projectAccess(card.name).then(function (a) {
      if (!a.make_private.supported) { ctx.toast(a.make_private.reason, 'warn'); return; }
      const c = privateConfirm(a);
      return ctx.openDialog({
        title: 'Make "' + card.title + '" signed-in only?',
        body: h('div', { class: 'hm-gal-form' }, [
          h('p', null, 'Afterwards only signed-in accounts can open it. This does not hide it from them: every enabled account can still view it, and editing stays as it is now.'),
          h('div', { class: 'hm-gal-revoke' }, [
            h('p', null, c.head),
            c.links.length ? h('ul', { class: 'hm-gal-access' }, c.links.map(function (t) { return h('li', { 'data-line': 'link' }, t); })) : null,
          ]),
          linesEl(c.notes.map(function (t, i) { return { key: 'note' + i, text: t }; })),
        ]),
        buttons: [{ label: 'Cancel', value: false }, { label: 'Revoke links', primary: true, value: true }],
      }).then(function (ok) {
        if (!ok) return;
        return ctx.api.makePrivate(card.name).then(function (r) {
          const n = ((r && r.revoked) || []).length;
          const t = ctx.toast('"' + card.title + '" is signed-in only' + (n ? '; ' + n + ' share link' + (n === 1 ? '' : 's') + ' revoked' : ''));
          if (n && t && t.appendChild) {
            t.appendChild(h('button', { type: 'button', class: 'hm-gal-undo', onclick: function (e) { e.stopPropagation(); t.remove(); undo(card); } }, 'Undo'));
          }
          return reload();
        }, fail);
      });
    }, fail);
  }

  // Members only (FR-ACC-03): admins only, typed-name confirmation, never alongside active share
  // links. Not part of Undo: it is an access setting, not an organisational action.
  function membersOnly(card) {
    return ctx.api.membersOnly(card.name).then(function (m) {
      const d = membersDialog(m);
      const input = h('input', { type: 'text', class: 'hm-gal-confirm', 'aria-label': 'Type ' + card.name + ' to confirm', autocomplete: 'off', spellcheck: 'false' });
      const linksBlocked = d.blockers.some(function (b) { return b.code === 'active_links'; });
      const buttons = [{ label: 'Cancel', value: false }];
      if (linksBlocked) buttons.push({ label: 'Revoke links\u2026', value: 'revoke' });
      const err = h('p', { class: 'hm-gal-err', role: 'alert' });
      if (d.canApply) {
        buttons.push({ label: d.action, primary: true, danger: !d.on, value: true, validate: function () {
          const ok = input.value.trim() === card.name;
          err.textContent = ok ? '' : 'Type ' + card.name + ' exactly to confirm.';
          if (!ok) input.focus();
          return ok;
        } });
      }
      return ctx.openDialog({
        title: d.title + ': "' + card.title + '"',
        body: h('div', { class: 'hm-gal-form hm-members', 'data-members-only': d.on ? 'on' : 'off' }, [
          h('p', null, d.on
            ? 'Only the accounts below can find or open this project. Everyone else, signed in or not, gets \u201cnot found\u201d.'
            : 'Only the accounts below will be able to find or open this project, in the app, the API, search, exports and codes.'),
          h('p', { class: 'hm-members-h' }, 'Keep access'),
          h('ul', { class: 'hm-gal-access' }, d.keep.map(function (t) { return h('li', { 'data-line': 'keep' }, t); })),
          d.lose ? h('p', { 'data-line': 'lose' }, d.lose) : null,
          d.blockers.length ? h('ul', { class: 'hm-gal-access hm-members-block' }, d.blockers.map(function (b) { return h('li', { 'data-blocker': b.code }, b.reason); })) : null,
          linesEl(d.notes.map(function (t, i) { return { key: 'note' + i, text: t }; })),
          d.canApply ? h('label', { class: 'hm-gal-field' }, ['Type the project name (' + card.name + ') to confirm', input]) : null,
          err,
        ]),
        buttons: buttons,
      }).then(function (v) {
        if (v === 'revoke') return makePrivate(card).then(function () { return membersOnly(card); });
        if (v !== true) return;
        return ctx.api.setMembersOnly(card.name, !d.on).then(function (r) {
          ctx.toast(r && r.members_only ? '"' + card.title + '" is members only' : '"' + card.title + '" is visible to every account again', 'ok');
          return reload();
        }, fail);
      });
    }, fail);
  }

  function retentionText() {
    return st.retention ? 'kept for ' + st.retention + ' day' + (st.retention === 1 ? '' : 's') + ', then deleted for good' : 'kept until an admin deletes it permanently';
  }

  // Same guard as Settings › Project: typing the name.
  function trashProject(card) {
    return ctx.prompt('Type the project name (' + card.name + ') to move "' + card.title + '" to the trash. It leaves the project list for everyone and its share links stop working; ' +
      'an admin can restore it with its history and files (' + retentionText() + '). Undo also brings it back.', '', { title: 'Move to trash', ok: 'Move to trash' }).then(function (v) {
      if (v === null || v === undefined) return;
      if (v !== card.name) { ctx.toast('Name did not match', 'warn'); return; }
      return ctx.api.deleteProject(card.name).then(function (r) {
        if (r && r.trash) record({ type: 'trash', project: card.name, title: card.title, dir: r.trash });
        ctx.toast('"' + card.title + '" moved to the trash');
        return reload();
      }, fail);
    });
  }

  function restoreProject(t) {
    return ctx.api.restoreTrash(t.dir).then(function (r) {
      const name = (r && r.name) || t.name;
      record({ type: 'restore', project: name, title: name, dir: t.dir });
      ctx.toast('Restored "' + name + '"', 'ok');
      return reload();
    }, fail);
  }

  function runOp(o, entry) {
    const api = ctx.api;
    if (o.op === 'createFolder') return api.createFolder(o.name, o.id);
    if (o.op === 'deleteFolder') return api.deleteFolder(o.id);
    if (o.op === 'renameFolder') return api.renameFolder(o.id, o.name);
    if (o.op === 'move') return api.moveProject(o.project, o.folder);
    if (o.op === 'trash') return api.deleteProject(o.project).then(function (r) { if (r && r.trash) entry.dir = r.trash; });
    if (o.op === 'restore') return api.restoreTrash(o.dir);
    return Promise.resolve();
  }

  // Undo or redo the newest entry. The gallery is reloaded first so a change someone else made
  // in the meantime is noticed; then the entry is refused rather than applied over it.
  function step(dir) {
    const h0 = history();
    const entry = h0.peek(dir);
    if (!entry || st.busy || !ctx.api) return Promise.resolve();
    st.busy = true;
    const verb = dir === 'undo' ? 'undo' : 'redo';
    const what = historyLabel(entry);
    return reload().then(function () {
      const projects = (ctx.projects || []).map(function (p) { return { name: p.name, folder: p.folder }; });
      const res = checkOps(steps(entry, dir), {
        folders: st.folders, projects: projects, current: ctx.project,
        trash: st.trash ? st.trash.map(function (t) { return t.dir; }) : null,
      });
      if (res.problem) {
        h0.drop(dir);
        ctx.toast('Could not ' + verb + ' ' + what + ': ' + res.problem + '.', 'warn');
        return null;
      }
      return res.ops.reduce(function (p, o) { return p.then(function () { return runOp(o, entry); }); }, Promise.resolve()).then(function () {
        h0.done(dir);
        ctx.toast((dir === 'undo' ? 'Undid: ' : 'Redid: ') + what);
      }, function (e) {
        h0.drop(dir);
        ctx.toast('Could not ' + verb + ' ' + what + ': ' + errText(e), 'err');
      });
    }).then(function () {
      st.busy = false;
      return reload();
    }, function (e) { st.busy = false; fail(e); });
  }

  function onKey(e) {
    if (dead || e.defaultPrevented || !(e.metaKey || e.ctrlKey) || e.altKey) return;
    const k = (e.key || '').toLowerCase();
    const dir = k === 'z' ? (e.shiftKey ? 'redo' : 'undo') : (k === 'y' && e.ctrlKey ? 'redo' : '');
    if (!dir || !history().peek(dir)) return;
    const t = e.target;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
    if (document.querySelector('.app-dialog-backdrop, #app-palette, .app-menu')) return;
    if (!document.querySelector('.hm-projects')) return;
    e.preventDefault();
    step(dir);
  }
  document.addEventListener('keydown', onKey, true);

  // ---------------------------------------------------------------- render

  function cardMenuFor(card, btn) {
    const run = {
      open: function () { opts.go(card.name); },
      move: function () { moveTo(card); },
      private: function () { makePrivate(card); },
      members: function () { membersOnly(card); },
      access: function () { showAccess(card); },
      trash: function () { trashProject(card); },
    };
    const items = cardMenu(card, session(), opts.extraItems ? opts.extraItems(card) : null).map(function (it) {
      return Object.assign({}, it, { run: it.run || run[it.key] || function () {} });
    });
    openMenu(btn, items, 'Actions for ' + card.title);
  }

  function folderMenuFor(g, btn) {
    openMenu(btn, [
      { key: 'rename', label: 'Rename\u2026', run: function () { renameFolder(g); } },
      { key: 'delete', label: 'Delete folder\u2026', danger: true, run: function () { deleteFolder(g); } },
    ], 'Folder ' + g.name);
  }

  function cardEl(card) {
    const badge = privacyBadge(card, session());
    const btn = h('button', {
      type: 'button', class: 'hm-gal-more', 'aria-haspopup': 'menu', 'aria-expanded': 'false', 'aria-label': 'Actions for ' + card.title,
      onclick: function (e) { e.preventDefault(); cardMenuFor(card, btn); },
    }, '\u22EF');
    return h('div', { class: 'hm-gal-card', 'data-project': card.name }, [
      h('a', { class: 'hm-project', 'data-project': card.name, 'aria-current': card.current ? 'page' : null, href: opts.hrefFor(card.name) }, [
        h('span', { class: 'hm-project-title' }, card.title),
        card.org || card.counts ? h('span', { class: 'hm-project-sub' }, [card.org, card.counts].filter(Boolean).join(' \u00b7 ')) : null,
        badge ? h('span', { class: 'hm-gal-badge', 'data-badge': badge.key }, badge.text) : null,
      ]),
      btn,
    ]);
  }

  function groupEl(g, showHeads) {
    const head = showHeads ? h('div', { class: 'hm-folder-head' }, [
      h('h3', { class: 'hm-folder-name' }, [g.name, h('span', { class: 'hm-folder-count' }, String(g.cards.length))]),
      g.id && canManage() ? (function () {
        const b = h('button', {
          type: 'button', class: 'hm-gal-more', 'aria-haspopup': 'menu', 'aria-expanded': 'false', 'aria-label': 'Folder actions for ' + g.name,
          onclick: function () { folderMenuFor(g, b); },
        }, '\u22EF');
        return b;
      })() : null,
    ]) : null;
    const grid = g.cards.length
      ? h('div', { class: 'hm-project-grid' }, g.cards.map(cardEl))
      : h('p', { class: 'muted hm-folder-empty' }, 'Empty. Use Move to\u2026 on a project to file it here.');
    return h('div', { class: 'hm-folder', 'data-folder': g.id || 'none' }, [head, grid]);
  }

  // The projects section, or null when there is nothing to show (one project at md/lg, no folders).
  function historyButton(dir) {
    const e = history().peek(dir);
    const label = dir === 'undo' ? 'Undo' : 'Redo';
    const tip = e ? cap(dir) + ' ' + historyLabel(e) + ' (' + (/Mac|iP/.test(navigator.platform || '') ? '\u2318' : 'Ctrl+') + (dir === 'undo' ? 'Z' : '\u21e7Z') + ')' : 'Nothing to ' + dir;
    return h('button', {
      type: 'button', class: 'hm-gal-hist', 'data-history': dir, disabled: !e || st.busy, title: tip, 'aria-label': tip,
      onclick: function () { step(dir); },
    }, label);
  }

  function trashEl() {
    const cards = trashCards(st.trash, st.retention);
    if (!cards.length) return null;
    return h('details', { class: 'hm-trash', 'data-folder': 'trash' }, [
      h('summary', { class: 'hm-folder-head' }, h('h3', { class: 'hm-folder-name' }, ['Trash', h('span', { class: 'hm-folder-count' }, String(cards.length))])),
      h('p', { class: 'muted hm-trash-note' }, [
        'Only admins see the trash. Each project is ' + retentionText() + '. To delete one permanently, use ',
        opts.trashHref ? h('a', { href: opts.trashHref(), 'data-link': 'settings-trash' }, 'Settings \u203a Trash') : 'Settings \u203a Trash', '.',
      ]),
      h('div', { class: 'hm-project-grid' }, cards.map(function (t) {
        return h('div', { class: 'hm-gal-card hm-trash-card', 'data-trash': t.dir }, [
          h('div', { class: 'hm-project' }, [
            h('span', { class: 'hm-project-title' }, t.name),
            h('span', { class: 'hm-project-sub' }, [t.counts, t.by ? 'trashed by ' + t.by : ''].filter(Boolean).join(' \u00b7 ')),
            h('span', { class: 'hm-gal-badge', 'data-badge': 'trash' }, t.note),
          ]),
          h('button', { type: 'button', class: 'hm-trash-restore', 'aria-label': 'Restore ' + t.name, onclick: function () { restoreProject(t); } }, 'Restore'),
        ]);
      })),
    ]);
  }

  function render(list, current, layout, status, retry) {
    if (!st.loaded && !st.loading) loadFolders();
    const ready = !status.loading && !status.error;
    const title = h('div', { class: 'hm-gal-head' }, [
      h('h2', { id: 'hm-projects-h', class: 'hm-h' }, 'Projects'),
      canManage() && ready ? h('div', { class: 'hm-gal-tools' }, [
        historyButton('undo'), historyButton('redo'),
        h('button', { type: 'button', class: 'hm-gal-new', onclick: newFolder }, 'New folder\u2026'),
      ]) : null,
    ]);
    if (status.loading || status.error) {
      return h('section', { class: 'hm-projects', 'aria-labelledby': 'hm-projects-h' }, [title, status.loading ? skeleton('cards', 2) : inlineError(status.error, retry)]);
    }
    const groups = folderGroups(list, st.folders, current);
    const cards = groups.reduce(function (n, g) { return n + g.cards.length; }, 0);
    const trash = isAdmin() ? trashEl() : null;
    const undoable = history().size('undo') + history().size('redo') > 0;
    if (!trash && !undoable && (!cards || (cards < 2 && layout !== 'sm' && !st.folders.length))) return null;
    const body = [title];
    if (st.error) body.push(h('p', { class: 'muted hm-gal-note' }, 'Folders could not be loaded: ' + errText(st.error)));
    const showHeads = st.folders.length > 0;
    groups.forEach(function (g) { body.push(groupEl(g, showHeads)); });
    if (trash) body.push(trash);
    return h('section', { class: 'hm-projects', 'aria-labelledby': 'hm-projects-h' }, body);
  }

  return {
    render: render,
    reload: reload,
    destroy: function () { dead = true; document.removeEventListener('keydown', onKey, true); const m = document.querySelector('.hm-gal-menu'); if (m) m.remove(); },
  };
}
