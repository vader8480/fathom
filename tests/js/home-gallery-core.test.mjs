// HOME gallery: js/home-gallery-core.js (SPEC §6.13.7a, FR-GAL-01..06, FR-ACC-03): folder groups, the card menu and its
// reasons, the privacy badge, Move to choices and the access / Make signed-in only wording.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadModule } from './fixtures/helpers.mjs';

const { mod, skip: absent, error } = await loadModule('js/home-gallery-core.js', 'HOME');
const skip = absent || (error ? 'home-gallery-core.js failed to import (see failing test)' : false);
const T = (name, fn) => test(name, { skip }, fn);

if (error) test('home-gallery-core.js imports in Node (pure module)', () => { throw error; });

const SIGNED_IN = { auth_enabled: true, public_view: false, user: { username: 'eve', role: 'editor' } };
const PROJECTS = [
  { name: 'a', title: 'Alpha', folder: 'f-00000001', role: 'editor', share_links: 2, rooms: 1, devices: 3 },
  { name: 'b', title: 'Beta', folder: '', role: 'viewer' },
  { name: 'c', title: 'Gamma', folder: 'f-deadbeef', role: 'admin', share_links: 0 },
];
const FOLDERS = [{ id: 'f-00000001', name: 'Campus' }, { id: 'f-00000002', name: 'Empty one' }];

T('folderGroups: folders in order, empty folders kept, unknown ids fall to No folder', () => {
  const g = mod.folderGroups(PROJECTS, FOLDERS, 'b');
  assert.deepEqual(g.map((x) => [x.id, x.name, x.cards.map((c) => c.name)]),
    [['f-00000001', 'Campus', ['a']], ['f-00000002', 'Empty one', []], ['', 'No folder', ['b', 'c']]]);
  const b = g[2].cards[0];
  assert.equal(b.current, true);
  assert.equal(b.share_links, null, 'viewers get no share count');
  assert.equal(g[0].cards[0].counts, '1 room \u00b7 3 devices');
  assert.deepEqual(mod.folderGroups([{ name: 'x' }], [], '').map((x) => x.id), [''], 'no folders: one No folder group');
  assert.deepEqual(mod.folderGroups([], [], ''), [], 'nothing at all');
});

T('serverRole and privateSupport follow the session', () => {
  assert.equal(mod.serverRole({ auth_enabled: false }), 'admin', 'login off: everyone is admin');
  assert.equal(mod.serverRole(SIGNED_IN), 'editor');
  assert.equal(mod.serverRole({ auth_enabled: true }), 'viewer');
  assert.equal(mod.privateSupport({ auth_enabled: false }).code, 'auth_off');
  assert.equal(mod.privateSupport({ auth_enabled: true, public_view: true }).code, 'public_view');
  assert.equal(mod.privateSupport(SIGNED_IN).supported, true);
});

T('privacyBadge', () => {
  const [a, b, c] = mod.folderGroups(PROJECTS, [], '')[0].cards;
  assert.deepEqual(mod.privacyBadge(a, SIGNED_IN), { key: 'shared', text: '2 share links' });
  assert.equal(mod.privacyBadge(b, SIGNED_IN), null);
  assert.deepEqual(mod.privacyBadge(c, SIGNED_IN), { key: 'private', text: 'Signed-in only' });
  assert.equal(mod.privacyBadge(c, { auth_enabled: true, public_view: true }).key, 'public');
  assert.equal(mod.privacyBadge(c, { auth_enabled: false }).key, 'open');
});

T('cardMenu: order, role reasons, Make signed-in only only where supported, extra items slot in', () => {
  const [a, b, c] = mod.folderGroups(PROJECTS, [], '')[0].cards;
  const m = mod.cardMenu(a, SIGNED_IN);
  assert.deepEqual(m.map((x) => x.key), ['open', 'move', 'private', 'members', 'access', 'trash']);
  assert.deepEqual(m.filter((x) => x.disabled).map((x) => x.key), ['members', 'trash'], 'editor with links: all but the admin-only Members only and trash');
  assert.match(m.find((x) => x.key === 'members').reason, /Only admins/);
  assert.match(m.find((x) => x.key === 'trash').reason, /Only admins/);
  const v = mod.cardMenu(b, SIGNED_IN);
  assert.deepEqual(v.filter((x) => x.disabled).map((x) => x.key), ['move', 'private', 'members', 'access', 'trash']);
  assert.match(v.find((x) => x.key === 'move').reason, /editor role/);
  assert.match(v.find((x) => x.key === 'access').reason, /Your access: Viewer/);
  assert.match(mod.cardMenu(c, SIGNED_IN).find((x) => x.key === 'private').reason, /Already signed-in only/);
  assert.equal(mod.cardMenu(c, SIGNED_IN).find((x) => x.key === 'private').label, 'Make signed-in only\u2026', 'never promises privacy');
  assert.ok(mod.cardMenu(a, SIGNED_IN).every((x) => !/\bprivate\b/i.test(x.label + ' ' + (x.reason || ''))), 'no menu text says private');
  assert.match(mod.cardMenu(a, { auth_enabled: true, public_view: true }).find((x) => x.key === 'private').reason, /public viewer/);
  assert.match(mod.cardMenu(a, { auth_enabled: false }).find((x) => x.key === 'private').reason, /Sign-in is off/);
  const dup = mod.cardMenu(a, SIGNED_IN, [{ key: 'duplicate', label: 'Duplicate' }]);
  assert.deepEqual(dup.map((x) => x.key), ['open', 'move', 'duplicate', 'private', 'members', 'access', 'trash']);
  assert.equal(mod.cardMenu(c, SIGNED_IN).find((x) => x.key === 'trash').disabled, false, 'admin on c may trash it');
  const open = mod.folderGroups(PROJECTS, [], 'c')[0].cards[2];
  assert.match(mod.cardMenu(open, SIGNED_IN).find((x) => x.key === 'trash').reason, /you have open/);
});

T('moveChoices marks the current folder', () => {
  assert.deepEqual(mod.moveChoices(FOLDERS, 'f-00000002'), [
    { id: '', name: 'No folder', current: false },
    { id: 'f-00000001', name: 'Campus', current: false },
    { id: 'f-00000002', name: 'Empty one', current: true },
  ]);
  assert.equal(mod.moveChoices([], '')[0].current, true);
});

T('accessLines explain the real access', () => {
  const base = {
    project: 'a', auth_enabled: true, public_view: false, admin: { count: 2, names: ['ada', 'ops'] }, editor: { count: 1 }, viewer: { count: 0 },
    disabled: 1, overrides: 1, share_links: [{ token: 'sh-1', label: 'QR', scope: 'sop', active: true }],
  };
  const keys = (a) => mod.accessLines(a).map((l) => l.key);
  assert.deepEqual(keys(base), ['admin', 'editor', 'overrides', 'disabled', 'signed_in', 'links']);
  const text = mod.accessLines(base).map((l) => l.text).join('\n');
  assert.match(text, /Full access, always: ada, ops/);
  assert.match(text, /Can edit: 1 person\./);
  assert.match(text, /SOP-only/);
  assert.match(text, /unless an admin turns on Members only/);
  const priv = mod.accessLines(Object.assign({}, base, { share_links: [] }));
  assert.match(priv[priv.length - 1].text, /No share links/);
  const pub = mod.accessLines(Object.assign({}, base, { public_view: true, share_links: [] }));
  assert.ok(pub.some((l) => l.key === 'public_view' && /\/p\/a/.test(l.text)));
  assert.ok(!pub.some((l) => l.key === 'links'), 'no "nobody outside" claim while the public viewer is on');
  assert.deepEqual(keys({ auth_enabled: false }), ['auth_off']);
});

T('Members only: badge, admin-only menu item, access lines (FR-ACC-03)', () => {
  const c = Object.assign({}, mod.folderGroups(PROJECTS, [], '')[0].cards[2], { members_only: true, share_links: 0 });
  assert.deepEqual(mod.privacyBadge(c, SIGNED_IN), { key: 'members', text: 'Members only' });
  assert.deepEqual(mod.privacyBadge(c, { auth_enabled: true, public_view: true }), { key: 'members', text: 'Members only' }, 'the public viewer skips it');
  assert.equal(mod.privacyBadge(c, { auth_enabled: false }).key, 'open', 'no promise while sign-in is off');
  const it = mod.cardMenu(c, SIGNED_IN).find((x) => x.key === 'members');
  assert.equal(it.label, 'Members only: on\u2026');
  assert.equal(it.disabled, false, 'admin');
  assert.match(mod.cardMenu(c, { auth_enabled: false }).find((x) => x.key === 'members').reason, /Sign-in is off/);
  const lines = mod.accessLines({ project: 'c', auth_enabled: true, public_view: true, members_only: true, no_access: 3, admin: { count: 1, names: ['ada'] }, editor: { count: 1 }, share_links: [] });
  assert.deepEqual(lines.map((l) => l.key), ['admin', 'editor', 'members_only', 'links']);
  assert.match(lines[2].text, /3 other accounts see .not found.*public viewer included/);
  assert.ok(!lines.some((l) => l.key === 'public_view' || l.key === 'signed_in'), 'no "everyone can view" claim');
});

T('membersDialog: who keeps access, blockers, offline note, turning off', () => {
  const m = {
    members_only: false, members: [{ username: 'eve', role: 'editor', disabled: false }, { username: 'vic', role: 'viewer', disabled: true }],
    admins: { count: 1, names: ['ada'] }, non_members: 2, public_view: true, offline_note: 'cannot be recalled',
    blockers: [{ code: 'active_links', reason: '1 share link still lets people in' }],
  };
  const d = mod.membersDialog(m);
  assert.deepEqual(d.keep, ['Admins, always: ada.', 'eve \u2014 can edit.', 'vic \u2014 can view (account disabled).']);
  assert.match(d.lose, /2 other accounts and anyone not signed in/);
  assert.equal(d.canApply, false, 'active links block it');
  assert.equal(d.blockers[0].code, 'active_links');
  assert.ok(d.notes.some((n) => /cannot be recalled/.test(n)));
  assert.ok(d.notes.some((n) => /public viewer/.test(n)));
  const ok = mod.membersDialog(Object.assign({}, m, { blockers: [], members: [] }));
  assert.equal(ok.canApply, true);
  assert.equal(ok.action, 'Make members only');
  assert.match(ok.keep[1], /Nobody else has a role/);
  const off = mod.membersDialog(Object.assign({}, m, { members_only: true }));
  assert.equal(off.action, 'Turn off Members only');
  assert.equal(off.canApply, true, 'turning off is never blocked');
  assert.equal(off.lose, '');
  assert.match(off.notes[0], /Share links stay revoked/);
});

T('privateConfirm lists the links and what does not change', () => {
  const c = mod.privateConfirm({ share_links: [{ token: 'sh-1', label: '', scope: 'all', active: true }, { token: 'sh-2', label: 'Rack QR', scope: 'sop', active: false }] });
  assert.equal(c.head, 'Revoke 2 share links:');
  assert.deepEqual(c.links, ['sh-1', 'Rack QR (SOPs only) (expired)']);
  assert.match(c.notes[0], /QR labels/);
  assert.ok(c.notes.some((l) => /admins keep full access/.test(l)));
  assert.ok(c.notes.some((l) => /Undo/.test(l)));
  const none = mod.privateConfirm({ share_links: [] });
  assert.equal(none.head, 'There are no share links to revoke.');
  assert.deepEqual(none.links, []);
  assert.ok(!none.notes.some((l) => /QR labels/.test(l)));
});

// ---- undo / redo and trash (FR-GAL-06)

const STATE = {
  folders: [{ id: 'f-00000001', name: 'Campus' }],
  projects: [{ name: 'a', folder: 'f-00000001' }, { name: 'b', folder: '' }],
  trash: ['old'], current: 'b',
};

T('historyLabel names each organisational action', () => {
  assert.equal(mod.historyLabel({ type: 'create', id: 'f-1', name: 'X' }), 'create folder \u201cX\u201d');
  assert.equal(mod.historyLabel({ type: 'rename', from: 'A', to: 'B' }), 'rename folder \u201cA\u201d to \u201cB\u201d');
  assert.equal(mod.historyLabel({ type: 'move', project: 'a', title: 'Alpha', to: '' }), 'move \u201cAlpha\u201d to No folder');
  assert.equal(mod.historyLabel({ type: 'trash', project: 'a' }), 'move \u201ca\u201d to the trash');
  const move = { type: 'move', project: 'a', title: 'Alpha', to: 'f-2', toName: 'New' };
  assert.equal(mod.historyLabel({ type: 'batch', entries: [{ type: 'create', id: 'f-2', name: 'New' }, move] }), mod.historyLabel(move));
});

T('steps: undo is the inverse of redo; a deleted folder comes back with its id and members', () => {
  assert.deepEqual(mod.steps({ type: 'create', id: 'f-1', name: 'X' }, 'undo'), [{ op: 'deleteFolder', id: 'f-1', name: 'X', emptyOnly: true }]);
  assert.deepEqual(mod.steps({ type: 'create', id: 'f-1', name: 'X' }, 'redo'), [{ op: 'createFolder', id: 'f-1', name: 'X' }]);
  assert.deepEqual(mod.steps({ type: 'delete', id: 'f-1', name: 'X', members: ['a'] }, 'undo'),
    [{ op: 'createFolder', id: 'f-1', name: 'X' }, { op: 'move', project: 'a', folder: 'f-1', expect: '', optional: true }]);
  assert.deepEqual(mod.steps({ type: 'move', project: 'a', from: '', to: 'f-1' }, 'undo'), [{ op: 'move', project: 'a', folder: '', expect: 'f-1' }]);
  assert.deepEqual(mod.steps({ type: 'trash', project: 'a', dir: 'a' }, 'undo'), [{ op: 'restore', dir: 'a', project: 'a' }]);
  assert.deepEqual(mod.steps({ type: 'restore', project: 'a', dir: 'a' }, 'undo'), [{ op: 'trash', project: 'a' }]);
  const batch = { type: 'batch', entries: [{ type: 'create', id: 'f-2', name: 'N' }, { type: 'move', project: 'b', from: '', to: 'f-2' }] };
  assert.deepEqual(mod.steps(batch, 'undo').map((o) => o.op), ['move', 'deleteFolder'], 'batch undo runs backwards');
  assert.deepEqual(mod.steps(batch, 'redo').map((o) => o.op), ['createFolder', 'move']);
});

T('checkOps refuses when someone changed the gallery since, and judges batches in order', () => {
  const ok = (ops) => mod.checkOps(ops, STATE);
  assert.equal(ok(mod.steps({ type: 'move', project: 'a', from: '', to: 'f-00000001' }, 'undo')).problem, '');
  assert.match(ok(mod.steps({ type: 'move', project: 'b', from: '', to: 'f-00000001' }, 'undo')).problem, /moved to No folder since/);
  assert.match(ok(mod.steps({ type: 'move', project: 'gone', from: '', to: '' }, 'undo')).problem, /no longer on the list/);
  assert.match(ok(mod.steps({ type: 'rename', id: 'f-00000001', from: 'Old', to: 'Other' }, 'undo')).problem, /now called \u201cCampus\u201d/);
  assert.match(ok(mod.steps({ type: 'create', id: 'f-00000001', name: 'Campus' }, 'undo')).problem, /holds 1 project/, 'never unfiles projects someone added');
  assert.match(ok(mod.steps({ type: 'delete', id: 'f-00000009', name: 'campus', members: [] }, 'undo')).problem, /another folder is now called/);
  const back = ok(mod.steps({ type: 'delete', id: 'f-00000009', name: 'Racks', members: ['b', 'gone', 'a'] }, 'undo'));
  assert.equal(back.problem, '');
  assert.deepEqual(back.ops.filter((o) => o.op === 'move').map((o) => o.project), ['b'], 'members that left or were refiled are skipped');
  const batch = { type: 'batch', entries: [{ type: 'create', id: 'f-00000002', name: 'N' }, { type: 'move', project: 'a', from: '', to: 'f-00000002' }] };
  assert.equal(mod.checkOps(mod.steps(batch, 'undo'), { folders: STATE.folders.concat([{ id: 'f-00000002', name: 'N' }]), projects: [{ name: 'a', folder: 'f-00000002' }] }).problem, '',
    'moving the project out first leaves the new folder empty');
  assert.match(ok([{ op: 'trash', project: 'b' }]).problem, /you have open/);
  assert.equal(ok([{ op: 'restore', dir: 'old', project: 'old' }]).problem, '');
  assert.match(ok([{ op: 'restore', dir: 'old', project: 'a' }]).problem, /named \u201ca\u201d is on the list/);
  assert.match(ok([{ op: 'restore', dir: 'purged', project: 'p' }]).problem, /no longer in the trash/, 'purged or expired: nothing to bring back');
  assert.equal(mod.checkOps([{ op: 'restore', dir: 'x', project: 'x' }], { projects: [] }).problem, '', 'trash not loaded: the server decides');
});

T('createHistory: push clears redo, done moves between stacks, drop discards, limit holds', () => {
  const hs = mod.createHistory(2);
  hs.push(1); hs.push(2); hs.push(3);
  assert.equal(hs.size('undo'), 2, 'oldest dropped past the limit');
  assert.equal(hs.done('undo'), 3);
  assert.equal(hs.peek('redo'), 3);
  hs.push(4);
  assert.equal(hs.size('redo'), 0, 'a new action clears redo');
  assert.equal(hs.drop('undo'), 4);
  assert.equal(hs.peek('undo'), 2);
  assert.equal(hs.done('redo'), null);
});

T('trashCards: retention countdown from trashed_at', () => {
  const now = Date.parse('2026-12-15T12:00:00Z');
  const c = mod.trashCards([{ dir: 'a-1', name: 'a', trashed_at: '2026-12-01T12:00:00Z', trashed_by: 'ada', rooms: 1, devices: 2 }, { name: 'nodir' }], 30, now);
  assert.equal(c.length, 1);
  assert.equal(c[0].daysLeft, 16);
  assert.equal(c[0].note, 'Deleted for good in 16 days.');
  assert.equal(c[0].counts, '1 room \u00b7 2 devices');
  assert.match(mod.trashCards([{ dir: 'x', trashed_at: '' }], 30, now)[0].note, /until an admin deletes/);
});

T('duplicateItem: roles, members-only notice, free name; slots into cardMenu (FR-GAL-07)', () => {
  const on = (role) => ({ auth_enabled: true, user: { role: role } });
  const card = { name: 'a', title: 'A', role: 'editor', share_links: 0 };
  const it = mod.duplicateItem(card, on('editor'), ['a', 'a-copy']);
  assert.deepEqual([it.key, it.disabled, it.guess, it.notice], ['duplicate', false, 'a-copy-2', '']);
  assert.match(mod.duplicateItem(Object.assign({}, card, { role: 'viewer' }), on('editor'), []).reason, /editor role on this project/);
  assert.match(mod.duplicateItem(card, on('viewer'), []).reason, /editor role on this server/);
  const listed = mod.folderGroups([{ name: 'a', role: 'admin', members_only: true }, { name: 'b' }], [], '')[0].cards;
  assert.deepEqual(listed.map((x) => x.members_only), [true, false], 'the project list flag reaches the card');
  const mo = Object.assign({}, card, { members_only: true });
  const ed = mod.duplicateItem(mo, on('editor'), []);
  assert.equal(ed.disabled, true);
  assert.match(ed.reason, /Only admins/);
  const ad = mod.duplicateItem(Object.assign({}, mo, { role: 'admin' }), on('admin'), []);
  assert.equal(ad.disabled, false);
  assert.match(ad.notice, /members-only too and starts with no members/);
  assert.equal(mod.duplicateItem(mo, {}, []).disabled, false, 'sign-in off: everyone is admin');
  const keys = mod.cardMenu(card, on('editor'), [it]).map((x) => x.key);
  assert.deepEqual(keys.slice(0, 3), ['open', 'move', 'duplicate']);
  assert.doesNotMatch(mod.DUPLICATE_NOTE + ad.notice, /\bprivate\b/i);
});
