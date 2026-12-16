// Client cache purge: js/cache-core.js (SPEC §6.14, FR-ACC-05): which service-worker cache entries and
// fathom.ui.* storage keys to drop when projects drop out of the list or the user signs out.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadModule } from './fixtures/helpers.mjs';

const { mod, skip: absent, error } = await loadModule('js/cache-core.js', 'CACHE');
const skip = absent || (error ? 'cache-core.js failed to import (see failing test)' : false);
const T = (name, fn) => test(name, { skip }, fn);

if (error) test('cache-core.js imports in Node (pure module)', () => { throw error; });

T('projectOfPath names the project behind a cached URL', () => {
  assert.equal(mod.projectOfPath('p/alpha'), 'alpha');
  assert.equal(mod.projectOfPath('p/alpha/room-1'), 'alpha');
  assert.equal(mod.projectOfPath('api/v2/projects/alpha'), 'alpha');
  assert.equal(mod.projectOfPath('api/v2/projects/alpha/devices'), 'alpha');
  assert.equal(mod.projectOfPath('api/projects/alpha'), 'alpha');
  assert.equal(mod.projectOfPath('builds/alpha/x.pdf'), 'alpha');
  assert.equal(mod.projectOfPath('s/sh-abc'), '*', 'share pages do not name their project');
  assert.equal(mod.projectOfPath('api/v2/meta'), '');
  assert.equal(mod.projectOfPath('static/js/app.js'), '');
});

T('stalePaths drops lost projects (and share pages with them), everything on sign-out', () => {
  const paths = ['p/alpha', 'p/beta', 'api/v2/projects/beta', 's/sh-1', 'api/v2/meta', 'static/css/app.css'];
  assert.deepEqual(mod.stalePaths(paths, ['alpha', 'beta']), []);
  assert.deepEqual(mod.stalePaths(paths, ['alpha']), ['p/beta', 'api/v2/projects/beta', 's/sh-1']);
  assert.deepEqual(mod.stalePaths(paths, null), ['p/alpha', 'p/beta', 'api/v2/projects/beta', 's/sh-1', 'api/v2/meta']);
});

T('staleKeys drops per-project fathom.ui keys of lost projects, and session keys on sign-out', () => {
  const keys = ['fathom.ui.recent.alpha', 'fathom.ui.seen.beta', 'fathom.ui.notices.beta', 'fathom.ui.theme', 'fathom.ui.nav', 'other'];
  assert.deepEqual(mod.staleKeys(keys, ['alpha', 'beta']), []);
  assert.deepEqual(mod.staleKeys(keys, ['alpha']), ['fathom.ui.seen.beta', 'fathom.ui.notices.beta']);
  assert.deepEqual(mod.staleKeys(keys, null), ['fathom.ui.recent.alpha', 'fathom.ui.seen.beta', 'fathom.ui.notices.beta', 'fathom.ui.nav']);
});
