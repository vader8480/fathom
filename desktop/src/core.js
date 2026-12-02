'use strict';

// Pure logic of the Fathom desktop client: server addresses, the origin fence, the saved
// configuration, window bounds, updates and build switches. No Electron and no I/O in here, so
// tests/js/desktop-core.test.mjs runs it in plain Node.

const CONFIG_VERSION = 1;
const MAX_SERVERS = 20;
const MAX_PATH_CANDIDATES = 4;
const UPDATE_FEED_NAME = 'fathom-desktop-mac.json';
const UPDATE_CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000;
const MIN_WINDOW = { width: 480, height: 360 };
const DEFAULT_WINDOW = { width: 1360, height: 900 };

// What a server page may ask for. The frontend copies links with navigator.clipboard.writeText
// and uses no camera, microphone, location or notifications, so everything else is refused.
const ALLOWED_PERMISSIONS = ['clipboard-sanitized-write'];

// Links that leave the app are handed to the default browser (or mail client) and nothing else.
const EXTERNAL_PROTOCOLS = ['http:', 'https:', 'mailto:'];

const NET_ERRORS = {
  ERR_CONNECTION_REFUSED: 'The server refused the connection. Check that Fathom is running and that the port is right.',
  ERR_NAME_NOT_RESOLVED: 'That name could not be found. Check the spelling, or use the IP address.',
  ERR_CONNECTION_TIMED_OUT: 'The server did not answer in time. Check the address and that this Mac is on the right network or VPN.',
  ERR_TIMED_OUT: 'The server did not answer in time. Check the address and that this Mac is on the right network or VPN.',
  ERR_ADDRESS_UNREACHABLE: 'That address cannot be reached from this network.',
  ERR_INTERNET_DISCONNECTED: 'This Mac is offline.',
  ERR_NETWORK_CHANGED: 'The network changed while connecting. Try again.',
  ERR_CONNECTION_RESET: 'The connection was reset. Try again.',
  ERR_CONNECTION_CLOSED: 'The server closed the connection. Try again.',
  ERR_EMPTY_RESPONSE: 'The server sent nothing back. Check the port.',
  ERR_SSL_PROTOCOL_ERROR: 'That port does not speak HTTPS. Try the address with http:// instead.',
  ERR_TOO_MANY_REDIRECTS: 'The server keeps redirecting. Check the address.',
};

function netErrorCode(text) {
  const m = /ERR_[A-Z0-9_]+/.exec(String(text || ''));
  if (m) return m[0];
  return /tim(e|ed) ?out|abort/i.test(String(text || '')) ? 'ERR_TIMED_OUT' : '';
}

function isCertificateError(code) {
  return /^ERR_(CERT_|SSL_PINNED|SSL_VERSION|SSL_OBSOLETE|BAD_SSL_CLIENT_AUTH)/.test(String(code || ''));
}

function describeNetError(code) {
  const c = String(code || '');
  if (isCertificateError(c)) {
    return 'The server\u2019s certificate is not trusted (' + c + '). Fathom never skips certificate checks: ' +
      'fix the certificate, or add its authority to the macOS keychain.';
  }
  if (NET_ERRORS[c]) return NET_ERRORS[c];
  return c ? 'Could not connect (' + c + ').' : 'Could not connect.';
}

// ---- server addresses

function fail(error) {
  return { ok: false, error };
}

// "10.6.9.239:8080", "fathom.example.org/app/#/campus" or a full URL → { url, hadScheme }.
function parseAddress(input) {
  const text = String(input == null ? '' : input).trim();
  if (!text) return fail('Enter the address of your Fathom server.');
  if (/\s/.test(text)) return fail('An address cannot contain spaces.');
  const hadScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(text);
  let url;
  try {
    url = new URL(hadScheme ? text : 'http://' + text);
  } catch (e) {
    return fail('That does not look like a server address. Try something like http://10.6.9.239:8080.');
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return fail('Only http:// and https:// addresses work.');
  if (!url.hostname) return fail('The address needs a host name or IP address.');
  if (url.username || url.password) return fail('Leave the user name and password out of the address. You sign in after connecting.');
  url.search = '';
  url.hash = '';
  return { ok: true, url, hadScheme };
}

function directoryPaths(pathname) {
  const segs = String(pathname || '/').split('/').filter(Boolean);
  const out = [];
  for (let n = segs.length; n >= 0; n--) out.push('/' + segs.slice(0, n).map((s) => s + '/').join(''));
  if (out.length <= MAX_PATH_CANDIDATES) return out;
  return out.slice(0, MAX_PATH_CANDIDATES - 1).concat('/');
}

// The base URLs worth probing for what the user typed, most specific first. Without a scheme,
// https is tried first unless a port other than 443 was given.
function candidateBases(input) {
  const parsed = parseAddress(input);
  if (!parsed.ok) return parsed;
  const url = parsed.url;
  let schemes = [url.protocol];
  if (!parsed.hadScheme) schemes = url.port && url.port !== '443' ? ['http:', 'https:'] : ['https:', 'http:'];
  const paths = directoryPaths(url.pathname);
  const candidates = [];
  for (const scheme of schemes) {
    for (const p of paths) candidates.push(new URL(scheme + '//' + url.host + p).href);
  }
  return { ok: true, candidates };
}

// A saved or probed base URL in its one canonical form (http/https, no query, trailing slash),
// or '' when it is not usable.
function normalizeBase(value) {
  const parsed = parseAddress(value);
  if (!parsed.ok || !parsed.hadScheme) return '';
  const url = parsed.url;
  if (!url.pathname.endsWith('/')) url.pathname += '/';
  return url.href;
}

function healthUrl(base) {
  return new URL('healthz', base).href;
}

function interpretHealth(status, body) {
  if (status !== 200) return { ok: false, reason: 'HTTP ' + status };
  let data;
  try {
    data = JSON.parse(String(body || ''));
  } catch (e) {
    return { ok: false, reason: 'no Fathom health answer' };
  }
  if (!data || data.ok !== true) return { ok: false, reason: 'no Fathom health answer' };
  return { ok: true, version: typeof data.version === 'string' ? data.version : '' };
}

// A health answer that came back from another URL (a proxy redirecting http to https, say)
// moves the base there, as long as it still ends in /healthz.
function baseFromHealthUrl(finalUrl, fallback) {
  try {
    const u = new URL(finalUrl);
    if ((u.protocol === 'http:' || u.protocol === 'https:') && u.pathname.endsWith('/healthz')) {
      u.pathname = u.pathname.slice(0, -'healthz'.length);
      return normalizeBase(u.href) || fallback;
    }
  } catch (e) { /* keep the fallback */ }
  return fallback;
}

const FAILURE_RANK = { network: 1, 'not-fathom': 2, tls: 3 };

// Finds the Fathom server behind what the user typed. `probe(url)` fetches a health URL and
// resolves to { status, body, url } or { error: 'ERR_…' }; it never rejects.
async function findServer(input, probe) {
  const plan = candidateBases(input);
  if (!plan.ok) return { ok: false, kind: 'input', message: plan.error };
  const dead = new Set();
  let failure = null;
  for (const base of plan.candidates) {
    const origin = new URL(base).origin;
    if (dead.has(origin)) continue;
    const res = await probe(healthUrl(base));
    let found;
    if (res && res.error) {
      const code = netErrorCode(res.error) || String(res.error);
      dead.add(origin);
      found = { ok: false, kind: isCertificateError(code) ? 'tls' : 'network', code, url: base, message: describeNetError(code) };
    } else {
      const health = interpretHealth(res && res.status, res && res.body);
      if (health.ok) return { ok: true, url: baseFromHealthUrl(res.url || '', base), version: health.version };
      found = {
        ok: false, kind: 'not-fathom', url: base,
        message: 'Something answered at ' + base + ' but it is not a Fathom server (' + health.reason + ').',
      };
    }
    if (!failure || FAILURE_RANK[found.kind] > FAILURE_RANK[failure.kind]) failure = found;
    // Never fall back from a failed certificate to plain http.
    if (found.kind === 'tls') break;
  }
  return failure;
}

function serverLabel(base) {
  try {
    const u = new URL(base);
    const p = u.pathname === '/' ? '' : u.pathname.replace(/\/$/, '');
    return u.host + p;
  } catch (e) {
    return String(base || '');
  }
}

// One persistent Electron session per server origin, so logins never cross servers.
function partitionFor(base) {
  const u = new URL(base);
  const scheme = u.protocol.slice(0, -1);
  const host = u.hostname.replace(/[[\]]/g, '').replace(/:/g, '_');
  const port = u.port || (scheme === 'https' ? '443' : '80');
  return 'persist:fathom-' + scheme + '-' + host + '-' + port;
}

// ---- the origin fence

function originOf(value) {
  try {
    const u = new URL(value);
    if (u.protocol === 'http:' || u.protocol === 'https:') return u.origin;
    // blob:http://host/uuid carries the origin of the page that made it.
    if (u.protocol === 'blob:') return u.origin === 'null' ? '' : u.origin;
  } catch (e) { /* not a URL */ }
  return '';
}

function sameOrigin(a, b) {
  const oa = originOf(a);
  return oa !== '' && oa === originOf(b);
}

// 'allow' (loads in the app), 'external' (hand to the default browser) or 'deny'.
function classifyNavigation(target, server, opts) {
  const mainFrame = !opts || opts.mainFrame !== false;
  let url;
  try {
    url = new URL(String(target));
  } catch (e) {
    return 'deny';
  }
  if (url.protocol === 'about:') return url.href === 'about:blank' || url.href === 'about:srcdoc' ? 'allow' : 'deny';
  if (url.protocol === 'http:' || url.protocol === 'https:' || url.protocol === 'blob:') {
    if (sameOrigin(url.href, server)) return 'allow';
    if (url.protocol === 'blob:') return 'deny';
    return mainFrame ? 'external' : 'deny';
  }
  if (EXTERNAL_PROTOCOLS.includes(url.protocol)) return mainFrame ? 'external' : 'deny';
  return 'deny';
}

function isExternalUrl(target) {
  try {
    return EXTERNAL_PROTOCOLS.includes(new URL(String(target)).protocol);
  } catch (e) {
    return false;
  }
}

function permissionAllowed(permission, requester, server) {
  return ALLOWED_PERMISSIONS.includes(permission) && sameOrigin(requester, server);
}

// A top-level answer from a gateway in front of a stopped server.
function isGatewayError(status) {
  return status === 502 || status === 503 || status === 504;
}

// ---- saved configuration

function defaultConfig() {
  return { version: CONFIG_VERSION, servers: [], current: null, window: null, update: { lastCheck: 0, notified: '' } };
}

function cleanBounds(b) {
  if (!b || typeof b !== 'object') return null;
  const out = {};
  for (const k of ['x', 'y', 'width', 'height']) {
    if (typeof b[k] !== 'number' || !isFinite(b[k])) return null;
    out[k] = Math.round(b[k]);
  }
  if (out.width < MIN_WINDOW.width || out.height < MIN_WINDOW.height) return null;
  out.maximized = b.maximized === true;
  return out;
}

// Reads whatever is on disk and returns a valid config; a damaged file starts over.
function parseConfig(text) {
  const config = defaultConfig();
  let raw;
  try {
    raw = JSON.parse(String(text || ''));
  } catch (e) {
    return config;
  }
  if (!raw || typeof raw !== 'object') return config;
  const seen = new Set();
  for (const entry of Array.isArray(raw.servers) ? raw.servers : []) {
    const url = normalizeBase(entry && entry.url);
    if (!url || seen.has(url) || config.servers.length >= MAX_SERVERS) continue;
    seen.add(url);
    config.servers.push({ url, version: entry && typeof entry.version === 'string' ? entry.version : '' });
  }
  const current = normalizeBase(raw.current);
  config.current = seen.has(current) ? current : (config.servers.length ? config.servers[0].url : null);
  config.window = cleanBounds(raw.window);
  const up = raw.update && typeof raw.update === 'object' ? raw.update : {};
  config.update = {
    lastCheck: typeof up.lastCheck === 'number' && isFinite(up.lastCheck) ? up.lastCheck : 0,
    notified: typeof up.notified === 'string' ? up.notified : '',
  };
  return config;
}

function serializeConfig(config) {
  return JSON.stringify(parseConfig(JSON.stringify(config)), null, 2) + '\n';
}

// Saves a server (or refreshes its version) and makes it the current one.
function addServer(config, base, version) {
  const url = normalizeBase(base);
  if (!url) return config;
  const servers = config.servers.filter((s) => s.url !== url);
  servers.unshift({ url, version: typeof version === 'string' ? version : '' });
  return Object.assign({}, config, { servers: servers.slice(0, MAX_SERVERS), current: url });
}

function removeServer(config, base) {
  const url = normalizeBase(base);
  const servers = config.servers.filter((s) => s.url !== url);
  const current = config.current === url ? (servers.length ? servers[0].url : null) : config.current;
  return Object.assign({}, config, { servers, current });
}

function setCurrent(config, base) {
  const url = normalizeBase(base);
  if (!config.servers.some((s) => s.url === url)) return config;
  return Object.assign({}, config, { current: url });
}

// ---- window bounds

// Saved bounds are used only while their title bar is still on a connected display.
function fitBounds(saved, workAreas) {
  const b = cleanBounds(saved);
  const fallback = Object.assign({}, DEFAULT_WINDOW);
  const areas = Array.isArray(workAreas) ? workAreas : [];
  if (areas.length) {
    fallback.width = Math.min(fallback.width, areas[0].width);
    fallback.height = Math.min(fallback.height, areas[0].height);
  }
  if (!b) return fallback;
  const visible = areas.some((a) => {
    const w = Math.min(b.x + b.width, a.x + a.width) - Math.max(b.x, a.x);
    const top = b.y >= a.y - 1 && b.y < a.y + a.height - 40;
    return w >= 120 && top;
  });
  return visible ? b : fallback;
}

// ---- versions and updates

function versionParts(v) {
  const m = /^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(.*)$/.exec(String(v || '').trim());
  if (!m) return null;
  return { nums: [Number(m[1]), Number(m[2] || 0), Number(m[3] || 0)], pre: m[4] || '' };
}

// -1, 0 or 1; a pre-release ("1.2.0-rc1") sorts before its release. Unreadable versions compare equal.
function compareVersions(a, b) {
  const pa = versionParts(a);
  const pb = versionParts(b);
  if (!pa || !pb) return 0;
  for (let i = 0; i < 3; i++) {
    if (pa.nums[i] !== pb.nums[i]) return pa.nums[i] < pb.nums[i] ? -1 : 1;
  }
  if (pa.pre === pb.pre) return 0;
  if (!pa.pre) return 1;
  if (!pb.pre) return -1;
  return pa.pre < pb.pre ? -1 : 1;
}

function validRepository(repository) {
  return /^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9._-]+$/.test(String(repository || ''));
}

function updateFeedUrl(repository) {
  return 'https://github.com/' + repository + '/releases/latest/download/' + UPDATE_FEED_NAME;
}

function releasePageUrl(repository, version) {
  return 'https://github.com/' + repository + '/releases/tag/v' + version;
}

// The update file attached to every release: Squirrel.Mac's static JSON format (what Electron's
// autoUpdater reads with serverType 'json'), which the unsigned app also reads for its notice.
function buildUpdateFeed(opts) {
  const version = String(opts.version);
  if (!versionParts(version) || !validRepository(opts.repository) || !/^[A-Za-z0-9._-]+\.zip$/.test(String(opts.zipName || ''))) {
    throw new Error('buildUpdateFeed needs a version, an owner/name repository and a .zip file name');
  }
  const base = 'https://github.com/' + opts.repository + '/releases/download/v' + version + '/';
  return {
    currentRelease: version,
    releases: [{
      version,
      updateTo: {
        version,
        name: 'Fathom ' + version,
        pub_date: opts.date || new Date().toISOString(),
        notes: opts.notes || 'See ' + releasePageUrl(opts.repository, version),
        url: base + opts.zipName,
      },
    }],
  };
}

// The newer release named by an update file, or null (also for anything unreadable).
function updateFromFeed(text, currentVersion, repository) {
  let feed;
  try {
    feed = JSON.parse(String(text || ''));
  } catch (e) {
    return null;
  }
  const version = feed && typeof feed.currentRelease === 'string' ? feed.currentRelease : '';
  if (!versionParts(version) || !/^[0-9A-Za-z.+-]+$/.test(version)) return null;
  if (compareVersions(version, currentVersion) <= 0) return null;
  return { version, page: releasePageUrl(repository, version) };
}

function updateCheckDue(config, now) {
  const last = config && config.update ? config.update.lastCheck : 0;
  return !(last > 0) || now - last >= UPDATE_CHECK_INTERVAL_MS || now < last;
}

// ---- build and launch switches

const SIGNING_SECRETS = ['CSC_LINK', 'CSC_KEY_PASSWORD'];
const NOTARY_SECRETS = ['APPLE_ID', 'APPLE_APP_SPECIFIC_PASSWORD', 'APPLE_TEAM_ID'];

// What the build does with the environment it is given. Signing needs the Developer ID
// certificate (CSC_LINK + CSC_KEY_PASSWORD, or FATHOM_DESKTOP_SIGN=1 for one already in the
// keychain); notarizing needs the three Apple ID values on top. Auto-update is on only for a
// build that is both, because that is the only kind macOS installs silently.
function signingPlan(env) {
  const has = (k) => typeof env[k] === 'string' && env[k].trim() !== '';
  const signed = SIGNING_SECRETS.every(has) || env.FATHOM_DESKTOP_SIGN === '1';
  const notarize = signed && NOTARY_SECRETS.every(has);
  const missing = SIGNING_SECRETS.concat(NOTARY_SECRETS).filter((k) => !has(k));
  return { signed, notarize, autoUpdate: signed && notarize, missing };
}

function parseArgs(argv) {
  const out = { smoke: false, smokeServer: '' };
  for (const arg of Array.isArray(argv) ? argv : []) {
    if (arg === '--smoke') out.smoke = true;
    else if (String(arg).startsWith('--smoke-server=')) out.smokeServer = String(arg).slice('--smoke-server='.length);
  }
  return out;
}

module.exports = {
  ALLOWED_PERMISSIONS,
  CONFIG_VERSION,
  DEFAULT_WINDOW,
  MIN_WINDOW,
  UPDATE_FEED_NAME,
  addServer,
  buildUpdateFeed,
  candidateBases,
  classifyNavigation,
  compareVersions,
  defaultConfig,
  describeNetError,
  findServer,
  fitBounds,
  healthUrl,
  interpretHealth,
  isCertificateError,
  isExternalUrl,
  isGatewayError,
  netErrorCode,
  normalizeBase,
  parseAddress,
  parseArgs,
  parseConfig,
  partitionFor,
  permissionAllowed,
  releasePageUrl,
  removeServer,
  sameOrigin,
  serializeConfig,
  serverLabel,
  setCurrent,
  signingPlan,
  updateCheckDue,
  updateFeedUrl,
  updateFromFeed,
};
