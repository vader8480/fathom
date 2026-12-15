// Home project gallery (SPEC §6.13.7a, FR-GAL-01..04): project cards grouped by folder, a ⋯ menu
// per card (Open, Move to…, Make private…, Who has access…) and folder actions (New folder…,
// Rename…, Delete…). The server decides every permission; the menu only explains it up front.
// Data shaping lives in home-gallery-core.js.

import { h } from './dom.js';
import { inlineError, skeleton } from './feedback.js';
import {
  folderGroups, cardMenu, moveChoices, privacyBadge, accessLines, privateConfirm, serverRole, atLeast, NO_FOLDER_LABEL,
} from './home-gallery-core.js';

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

// opts: {hrefFor(name), go(name), refresh()}; refresh re-renders the home view.
export function createGallery(ctx, opts) {
  const st = { folders: [], loaded: false, error: null, loading: false };
  let dead = false;

  function session() { return ctx.session || {}; }
  function canManage() { return !!(ctx.api && ctx.api.createFolder) && atLeast(serverRole(session()), 'editor'); }

  function loadFolders() {
    if (!ctx.api || typeof ctx.api.folders !== 'function') { st.loaded = true; return Promise.resolve(); }
    st.loading = true;
    return ctx.api.folders().then(function (r) {
      st.folders = (r && r.folders) || [];
      st.error = null;
    }, function (e) { st.error = e; }).then(function () {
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
        ctx.toast('Folder "' + r.folder.name + '" created');
        return reload().then(function () { return r.folder; });
      }, function (e) { fail(e); return null; });
    });
  }

  function renameFolder(g) {
    return ctx.prompt('Folder name', g.name, { title: 'Rename folder', ok: 'Rename' }).then(function (name) {
      if (!name || !name.trim() || name.trim() === g.name) return;
      return ctx.api.renameFolder(g.id, name.trim()).then(function () { return reload(); }, fail);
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
      const target = v.folder === NEW
        ? ctx.api.createFolder(v.name).then(function (r) { return r.folder; })
        : Promise.resolve({ id: v.folder, name: (choices.find(function (c) { return c.id === v.folder; }) || {}).name });
      return target.then(function (f) {
        if (f.id === card.folder) return reload();
        return ctx.api.moveProject(card.name, f.id).then(function () {
          ctx.toast('Moved "' + card.title + '" to ' + (f.id ? f.name : NO_FOLDER_LABEL));
          return reload();
        });
      }).catch(fail);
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
        body.push(h('p', { class: 'muted', 'data-line': 'revoked' }, 'Make private revoked ' + a.revoked.count + ' share link' + (a.revoked.count === 1 ? '' : 's') +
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
        title: 'Make "' + card.title + '" private?',
        body: h('div', { class: 'hm-gal-form' }, [
          h('p', null, 'Afterwards only signed-in accounts can open it, each with the role they have now.'),
          h('div', { class: 'hm-gal-revoke' }, [
            h('p', null, c.head),
            c.links.length ? h('ul', { class: 'hm-gal-access' }, c.links.map(function (t) { return h('li', { 'data-line': 'link' }, t); })) : null,
          ]),
          linesEl(c.notes.map(function (t, i) { return { key: 'note' + i, text: t }; })),
        ]),
        buttons: [{ label: 'Cancel', value: false }, { label: 'Make private', primary: true, value: true }],
      }).then(function (ok) {
        if (!ok) return;
        return ctx.api.makePrivate(card.name).then(function (r) {
          const n = ((r && r.revoked) || []).length;
          const t = ctx.toast('"' + card.title + '" is private' + (n ? '; ' + n + ' share link' + (n === 1 ? '' : 's') + ' revoked' : ''));
          if (n && t && t.appendChild) {
            t.appendChild(h('button', { type: 'button', class: 'hm-gal-undo', onclick: function (e) { e.stopPropagation(); t.remove(); undo(card); } }, 'Undo'));
          }
          return reload();
        }, fail);
      });
    }, fail);
  }

  // ---------------------------------------------------------------- render

  function cardMenuFor(card, btn) {
    const run = {
      open: function () { opts.go(card.name); },
      move: function () { moveTo(card); },
      private: function () { makePrivate(card); },
      access: function () { showAccess(card); },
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
  function render(list, current, layout, status, retry) {
    if (!st.loaded && !st.loading) loadFolders();
    const title = h('div', { class: 'hm-gal-head' }, [
      h('h2', { id: 'hm-projects-h', class: 'hm-h' }, 'Projects'),
      canManage() && !status.loading && !status.error ? h('button', { type: 'button', class: 'hm-gal-new', onclick: newFolder }, 'New folder\u2026') : null,
    ]);
    if (status.loading || status.error) {
      return h('section', { class: 'hm-projects', 'aria-labelledby': 'hm-projects-h' }, [title, status.loading ? skeleton('cards', 2) : inlineError(status.error, retry)]);
    }
    const groups = folderGroups(list, st.folders, current);
    const cards = groups.reduce(function (n, g) { return n + g.cards.length; }, 0);
    if (!cards || (cards < 2 && layout !== 'sm' && !st.folders.length)) return null;
    const body = [title];
    if (st.error) body.push(h('p', { class: 'muted hm-gal-note' }, 'Folders could not be loaded: ' + errText(st.error)));
    const showHeads = st.folders.length > 0;
    groups.forEach(function (g) { body.push(groupEl(g, showHeads)); });
    return h('section', { class: 'hm-projects', 'aria-labelledby': 'hm-projects-h' }, body);
  }

  return {
    render: render,
    reload: reload,
    destroy: function () { dead = true; const m = document.querySelector('.hm-gal-menu'); if (m) m.remove(); },
  };
}
