// HOME gallery: js/home-gallery-core.js (SPEC §6.13.7a, FR-GAL-01..04): folder groups, the card menu and its
// reasons, the privacy badge, Move to choices and the access / Make private wording.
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
  assert.deepEqual(mod.privacyBadge(c, SIGNED_IN), { key: 'private', text: 'Private' });
  assert.equal(mod.privacyBadge(c, { auth_enabled: true, public_view: true }).key, 'public');
  assert.equal(mod.privacyBadge(c, { auth_enabled: false }).key, 'open');
});

T('cardMenu: order, role reasons, Make private only where supported, extra items slot in', () => {
  const [a, b, c] = mod.folderGroups(PROJECTS, [], '')[0].cards;
  const m = mod.cardMenu(a, SIGNED_IN);
  assert.deepEqual(m.map((x) => x.key), ['open', 'move', 'private', 'access']);
  assert.ok(m.every((x) => !x.disabled), 'editor with links: everything enabled');
  const v = mod.cardMenu(b, SIGNED_IN);
  assert.deepEqual(v.filter((x) => x.disabled).map((x) => x.key), ['move', 'private', 'access']);
  assert.match(v.find((x) => x.key === 'move').reason, /editor role/);
  assert.match(v.find((x) => x.key === 'access').reason, /Your access: Viewer/);
  assert.match(mod.cardMenu(c, SIGNED_IN).find((x) => x.key === 'private').reason, /Already private/);
  assert.match(mod.cardMenu(a, { auth_enabled: true, public_view: true }).find((x) => x.key === 'private').reason, /public viewer/);
  assert.match(mod.cardMenu(a, { auth_enabled: false }).find((x) => x.key === 'private').reason, /Sign-in is off/);
  const dup = mod.cardMenu(a, SIGNED_IN, [{ key: 'duplicate', label: 'Duplicate' }]);
  assert.deepEqual(dup.map((x) => x.key), ['open', 'move', 'duplicate', 'private', 'access']);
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
  assert.match(text, /no per-project hiding/);
  const priv = mod.accessLines(Object.assign({}, base, { share_links: [] }));
  assert.match(priv[priv.length - 1].text, /No share links/);
  const pub = mod.accessLines(Object.assign({}, base, { public_view: true, share_links: [] }));
  assert.ok(pub.some((l) => l.key === 'public_view' && /\/p\/a/.test(l.text)));
  assert.ok(!pub.some((l) => l.key === 'links'), 'no "nobody outside" claim while the public viewer is on');
  assert.deepEqual(keys({ auth_enabled: false }), ['auth_off']);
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
