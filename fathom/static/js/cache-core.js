// What the browser keeps per project, and what to drop when access changes or the user signs out
// (SPEC FR-ACC-05, §6.14). Pure, so it imports in Node. The service worker caches viewer pages and project
// docs under 'fathom-pages-*'; per-project UI data lives under the storage keys below.
// Copies already downloaded or exported cannot be recalled; this only cleans what Fathom itself stored.

export const PAGES_CACHE_PREFIX = 'fathom-pages-';
// Storage keys that hold project data (ids, notice text), as opposed to layout preferences.
export const PROJECT_KEY_PREFIXES = ['fathom.ui.recent.', 'fathom.ui.notices.', 'fathom.ui.seen.'];
export const SESSION_KEYS = ['fathom.ui.nav'];

function decode(s) {
  try { return decodeURIComponent(s); } catch (e) { return s; }
}

// The project a cached URL path (relative to the app root, no leading slash) belongs to; '' for none,
// '*' for share pages (their token does not name the project).
export function projectOfPath(path) {
  const p = String(path || '').replace(/^\/+/, '').split('?')[0];
  let m = /^p\/([^/]+)/.exec(p) || /^api\/v2\/projects\/([^/]+)/.exec(p) || /^api\/projects\/([^/]+)/.exec(p) || /^builds\/([^/]+)/.exec(p);
  if (m) return decode(m[1]);
  if (/^s\//.test(p)) return '*';
  return '';
}

// Cached paths to delete: on sign-out (keep null) every data path, i.e. all but the app shell and static/;
// else the paths of projects not in keep. Share pages go whenever any project is dropped.
export function stalePaths(paths, keep) {
  if (keep === null || keep === undefined) {
    return (paths || []).filter(function (path) {
      const p = String(path || '').replace(/^\/+/, '').split('?')[0];
      return p !== '' && !/^static\//.test(p);
    });
  }
  const allowed = {};
  (keep || []).forEach(function (n) { allowed[n] = true; });
  const drop = [];
  let lost = false;
  (paths || []).forEach(function (path) {
    const n = projectOfPath(path);
    if (n && n !== '*' && !allowed[n]) { drop.push(path); lost = true; }
  });
  if (lost) (paths || []).forEach(function (path) { if (projectOfPath(path) === '*' && drop.indexOf(path) < 0) drop.push(path); });
  return drop;
}

// Storage keys to remove: project data keys of projects not in keep (all of them when keep is null).
export function staleKeys(keys, keep) {
  const allowed = {};
  (keep || []).forEach(function (n) { allowed[n] = true; });
  return (keys || []).filter(function (k) {
    const pre = PROJECT_KEY_PREFIXES.find(function (x) { return String(k).indexOf(x) === 0; });
    if (!pre) return keep === null || keep === undefined ? SESSION_KEYS.indexOf(k) >= 0 : false;
    return keep === null || keep === undefined || !allowed[String(k).slice(pre.length)];
  });
}
