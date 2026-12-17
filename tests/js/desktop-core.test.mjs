// Desktop client (desktop/): the pure logic in desktop/src/core.js, plus the security settings
// of the Electron main process, checked from its source. The app itself is exercised by
// desktop/scripts/e2e-smoke.mjs and the Desktop workflow, not here.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { ROOT } from './fixtures/helpers.mjs';

const require = createRequire(import.meta.url);
const DESKTOP = path.join(ROOT, 'desktop');
const core = require(path.join(DESKTOP, 'src', 'core.js'));
const pkg = JSON.parse(readFileSync(path.join(DESKTOP, 'package.json'), 'utf8'));
const read = (rel) => readFileSync(path.join(DESKTOP, rel), 'utf8');

const SERVER = 'http://10.6.9.239:8080/';
const HEALTH = JSON.stringify({ ok: true, version: '0.3.0' });

// A fake network: `answers` maps a health URL to a reply; anything else refuses the connection.
function network(answers) {
  const asked = [];
  const probe = async (url) => {
    asked.push(url);
    const a = answers[url];
    if (a === undefined) return { error: 'net::ERR_CONNECTION_REFUSED' };
    if (typeof a === 'string') return { error: a };
    return Object.assign({ status: 200, body: HEALTH, url }, a);
  };
  return { probe, asked };
}

// ---- addresses

test('parseAddress accepts what people type and refuses the rest', () => {
  assert.equal(core.parseAddress('10.6.9.239:8080').url.href, 'http://10.6.9.239:8080/');
  assert.equal(core.parseAddress('10.6.9.239:8080').hadScheme, false);
  assert.equal(core.parseAddress('  HTTPS://Fathom.Example.org/app/?x=1#/campus/main  ').url.href, 'https://fathom.example.org/app/');
  assert.equal(core.parseAddress('localhost:8080').url.host, 'localhost:8080');
  for (const bad of ['', '   ', 'ftp://host/', 'file:///etc/passwd', 'javascript://x', 'http://', 'http://user:pw@host/', 'two words', 'http://host:99999']) {
    const r = core.parseAddress(bad);
    assert.equal(r.ok, false, JSON.stringify(bad));
    assert.ok(r.error.length > 10, 'an explanation for ' + JSON.stringify(bad));
  }
});

test('candidateBases orders schemes and paths', () => {
  assert.deepEqual(core.candidateBases('10.6.9.239:8080').candidates, ['http://10.6.9.239:8080/', 'https://10.6.9.239:8080/']);
  assert.deepEqual(core.candidateBases('fathom.example.org').candidates, ['https://fathom.example.org/', 'http://fathom.example.org/']);
  assert.deepEqual(core.candidateBases('fathom.example.org:443').candidates, ['https://fathom.example.org/', 'http://fathom.example.org:443/']);
  assert.deepEqual(core.candidateBases('http://host/').candidates, ['http://host/']);
  assert.deepEqual(core.candidateBases('https://host/fathom/login?next=/#x').candidates,
    ['https://host/fathom/login/', 'https://host/fathom/', 'https://host/']);
  const deep = core.candidateBases('http://host/a/b/c/d/e/f').candidates;
  assert.equal(deep.length, 4);
  assert.equal(deep[0], 'http://host/a/b/c/d/e/f/');
  assert.equal(deep[3], 'http://host/');
  assert.equal(core.candidateBases('nope://x').ok, false);
});

test('normalizeBase gives one canonical form', () => {
  assert.equal(core.normalizeBase('http://HOST:80/app'), 'http://host/app/');
  assert.equal(core.normalizeBase('https://host:443/?q#h'), 'https://host/');
  assert.equal(core.normalizeBase('host:8080'), '', 'a saved server always has its scheme');
  assert.equal(core.normalizeBase('ftp://host/'), '');
  assert.equal(core.normalizeBase(null), '');
  assert.equal(core.healthUrl('http://host/app/'), 'http://host/app/healthz');
});

test('interpretHealth wants Fathom\u2019s own answer', () => {
  assert.deepEqual(core.interpretHealth(200, HEALTH), { ok: true, version: '0.3.0' });
  assert.deepEqual(core.interpretHealth(200, '{"ok":true}'), { ok: true, version: '' });
  assert.equal(core.interpretHealth(404, HEALTH).ok, false);
  assert.equal(core.interpretHealth(200, '<html>hello</html>').ok, false);
  assert.equal(core.interpretHealth(200, '{"ok":"yes"}').ok, false);
  assert.equal(core.interpretHealth(200, 'null').ok, false);
});

test('findServer: a bare host and port finds the http server', async () => {
  const net = network({ 'http://10.6.9.239:8080/healthz': {} });
  assert.deepEqual(await core.findServer('10.6.9.239:8080', net.probe), { ok: true, url: SERVER, version: '0.3.0' });
  assert.deepEqual(net.asked, ['http://10.6.9.239:8080/healthz']);
});

test('findServer: https first for a bare name, then http', async () => {
  const net = network({ 'http://fathom.local/healthz': {} });
  const r = await core.findServer('fathom.local', net.probe);
  assert.equal(r.url, 'http://fathom.local/');
  assert.deepEqual(net.asked, ['https://fathom.local/healthz', 'http://fathom.local/healthz']);
});

test('findServer: a pasted page address walks up to the app root', async () => {
  const net = network({
    'https://host/fathom/login/healthz': { status: 404, body: 'not found' },
    'https://host/fathom/healthz': {},
  });
  const r = await core.findServer('https://host/fathom/login?next=%2F', net.probe);
  assert.equal(r.ok, true);
  assert.equal(r.url, 'https://host/fathom/');
});

test('findServer: a dead origin is asked once, not once per path', async () => {
  const net = network({});
  const r = await core.findServer('http://host/a/b/', net.probe);
  assert.equal(r.ok, false);
  assert.equal(r.kind, 'network');
  assert.equal(r.code, 'ERR_CONNECTION_REFUSED');
  assert.match(r.message, /refused/);
  assert.deepEqual(net.asked, ['http://host/a/b/healthz']);
});

test('findServer: follows a redirect to where the server really is', async () => {
  const net = network({ 'http://fathom.example.org/healthz': { url: 'https://fathom.example.org/healthz' } });
  const r = await core.findServer('http://fathom.example.org', net.probe);
  assert.equal(r.url, 'https://fathom.example.org/');
  const odd = network({ 'http://host/healthz': { url: 'https://sso.example.org/login' } });
  assert.equal((await core.findServer('http://host', odd.probe)).url, 'http://host/', 'only a /healthz answer moves the base');
});

test('findServer: a certificate error stops the search and is never downgraded to http', async () => {
  const net = network({ 'https://fathom.example.org/healthz': 'net::ERR_CERT_AUTHORITY_INVALID', 'http://fathom.example.org/healthz': {} });
  const r = await core.findServer('fathom.example.org', net.probe);
  assert.equal(r.ok, false);
  assert.equal(r.kind, 'tls');
  assert.match(r.message, /certificate/);
  assert.deepEqual(net.asked, ['https://fathom.example.org/healthz']);
});

test('findServer: says when something answered that is not Fathom', async () => {
  const net = network({ 'https://example.org/healthz': { status: 404, body: '' } });
  const r = await core.findServer('example.org', net.probe);
  assert.equal(r.ok, false);
  assert.equal(r.kind, 'not-fathom');
  assert.match(r.message, /not a Fathom server \(HTTP 404\)/);
  const typo = await core.findServer('two words', net.probe);
  assert.equal(typo.kind, 'input');
});

test('net errors are explained', () => {
  assert.equal(core.netErrorCode('net::ERR_NAME_NOT_RESOLVED'), 'ERR_NAME_NOT_RESOLVED');
  assert.equal(core.netErrorCode('The operation was aborted due to timeout'), 'ERR_TIMED_OUT');
  assert.equal(core.netErrorCode('boom'), '');
  assert.match(core.describeNetError('ERR_NAME_NOT_RESOLVED'), /could not be found/);
  assert.match(core.describeNetError('ERR_TIMED_OUT'), /did not answer/);
  assert.match(core.describeNetError('ERR_CERT_DATE_INVALID'), /never skips certificate checks/);
  assert.match(core.describeNetError('ERR_SOMETHING_NEW'), /ERR_SOMETHING_NEW/);
  assert.equal(core.isCertificateError('ERR_CERT_COMMON_NAME_INVALID'), true);
  assert.equal(core.isCertificateError('ERR_CONNECTION_REFUSED'), false);
});

test('labels and session partitions', () => {
  assert.equal(core.serverLabel(SERVER), '10.6.9.239:8080');
  assert.equal(core.serverLabel('https://host/fathom/'), 'host/fathom');
  assert.equal(core.partitionFor(SERVER), 'persist:fathom-http-10.6.9.239-8080');
  assert.equal(core.partitionFor('https://host/'), 'persist:fathom-https-host-443');
  assert.equal(core.partitionFor('https://host/a/'), core.partitionFor('https://host/b/'), 'one session per origin');
  assert.notEqual(core.partitionFor('http://host/'), core.partitionFor('https://host/'));
  assert.equal(core.partitionFor('http://[::1]:8080/'), 'persist:fathom-http-__1-8080');
});

// ---- the fence

test('classifyNavigation keeps the window on the saved origin', () => {
  const cases = [
    ['http://10.6.9.239:8080/', 'allow'],
    ['http://10.6.9.239:8080/p/campus/d/x?y=1#z', 'allow'],
    ['http://10.6.9.239:8080/login?next=%2F', 'allow'],
    ['blob:http://10.6.9.239:8080/5b0c9c1e-0000', 'allow'],
    ['about:blank', 'allow'],
    ['about:srcdoc', 'allow'],
    ['https://10.6.9.239:8080/', 'external'],
    ['http://10.6.9.239:8081/', 'external'],
    ['http://10.6.9.239/', 'external'],
    ['https://example.org/', 'external'],
    ['http://10.6.9.239.evil.example:8080/', 'external'],
    ['http://10.6.9.239:8080.evil.example/', 'deny'],
    ['http://evil.example/http://10.6.9.239:8080/', 'external'],
    ['http://10.6.9.239:8080@evil.example/', 'external'],
    ['mailto:av@example.org', 'external'],
    ['blob:https://example.org/5b0c9c1e-0000', 'deny'],
    ['file:///etc/passwd', 'deny'],
    ['data:text/html,<script>alert(1)</script>', 'deny'],
    ['javascript:alert(1)', 'deny'],
    ['chrome://settings', 'deny'],
    ['about:config', 'deny'],
    ['smb://server/share', 'deny'],
    ['not a url', 'deny'],
    ['', 'deny'],
  ];
  for (const [target, verdict] of cases) assert.equal(core.classifyNavigation(target, SERVER), verdict, target);
});

test('classifyNavigation: frames may load the server and nothing else', () => {
  const frame = { mainFrame: false };
  assert.equal(core.classifyNavigation('http://10.6.9.239:8080/static/dev/index.html', SERVER, frame), 'allow');
  assert.equal(core.classifyNavigation('about:srcdoc', SERVER, frame), 'allow');
  assert.equal(core.classifyNavigation('https://example.org/', SERVER, frame), 'deny');
  assert.equal(core.classifyNavigation('mailto:av@example.org', SERVER, frame), 'deny');
});

test('a server under a path prefix is fenced by origin', () => {
  const server = 'https://av.example.org/fathom/';
  assert.equal(core.classifyNavigation('https://av.example.org/fathom/p/campus/', server), 'allow');
  assert.equal(core.classifyNavigation('https://av.example.org/other/', server), 'allow');
  assert.equal(core.classifyNavigation('https://www.example.org/fathom/', server), 'external');
  assert.equal(core.sameOrigin('https://av.example.org/x', server), true);
  assert.equal(core.sameOrigin('nonsense', 'nonsense'), false);
});

test('only http, https and mailto links are handed to the system', () => {
  for (const ok of ['https://example.org/', 'http://example.org/', 'mailto:a@b.c']) assert.equal(core.isExternalUrl(ok), true, ok);
  for (const no of ['file:///Applications/Calculator.app', 'smb://x/y', 'javascript:1', 'x-apple.systempreferences:', 'tel:123', '', 'nope']) {
    assert.equal(core.isExternalUrl(no), false, no);
  }
});

test('permissions: clipboard writes for the server, nothing else for anyone', () => {
  assert.deepEqual(core.ALLOWED_PERMISSIONS, ['clipboard-sanitized-write']);
  assert.equal(core.permissionAllowed('clipboard-sanitized-write', 'http://10.6.9.239:8080/', SERVER), true);
  assert.equal(core.permissionAllowed('clipboard-sanitized-write', 'http://10.6.9.239:8080', SERVER), true);
  assert.equal(core.permissionAllowed('clipboard-sanitized-write', 'https://example.org/', SERVER), false);
  assert.equal(core.permissionAllowed('clipboard-sanitized-write', '', SERVER), false);
  for (const p of ['media', 'geolocation', 'notifications', 'clipboard-read', 'fullscreen', 'openExternal', 'hid', 'serial', 'usb', 'display-capture', 'unknown']) {
    assert.equal(core.permissionAllowed(p, SERVER, SERVER), false, p);
  }
});

test('only the asset scan screen asks for the camera', () => {
  // Camera access stays refused in the desktop app (ALLOWED_PERMISSIONS above): there the scan
  // screen (assets-scan.js, FR-AIM-91) works with a handheld scanner or the keyboard. Any other
  // camera use fails this, as the reminder to decide about the camera in the desktop app.
  const js = path.join(ROOT, 'fathom', 'static', 'js');
  const offenders = readdirSync(js).filter((f) => f.endsWith('.js'))
    .filter((f) => /getUserMedia|BarcodeDetector|mediaDevices/.test(readFileSync(path.join(js, f), 'utf8')));
  assert.deepEqual(offenders, ['assets-scan.js']);
});

test('gateway errors count as an unreachable server', () => {
  for (const s of [502, 503, 504]) assert.equal(core.isGatewayError(s), true);
  for (const s of [200, 302, 401, 404, 500]) assert.equal(core.isGatewayError(s), false);
});

// ---- configuration

test('parseConfig survives anything on disk', () => {
  for (const junk of ['', 'not json', 'null', '[]', '42', '{"servers":"x","current":7,"window":"big","update":3}']) {
    assert.deepEqual(core.parseConfig(junk), core.defaultConfig(), junk);
  }
  const c = core.parseConfig(JSON.stringify({
    servers: [{ url: 'http://HOST:8080' }, { url: 'http://host:8080/' }, { url: 'ftp://x/' }, null, { url: 'https://b/', version: '0.4.0', extra: 1 }],
    current: 'https://gone/',
    window: { x: 10.4, y: 20, width: 1200, height: 800, maximized: true },
    update: { lastCheck: 5, notified: '0.4.0' },
  }));
  assert.deepEqual(c.servers, [{ url: 'http://host:8080/', version: '' }, { url: 'https://b/', version: '0.4.0' }]);
  assert.equal(c.current, 'http://host:8080/', 'an unknown current falls back to the first server');
  assert.deepEqual(c.window, { x: 10, y: 20, width: 1200, height: 800, maximized: true });
  assert.deepEqual(c.update, { lastCheck: 5, notified: '0.4.0' });
  assert.equal(core.parseConfig('{"window":{"x":0,"y":0,"width":100,"height":50}}').window, null, 'a tiny window is dropped');
});

test('serializeConfig round-trips and holds nothing but addresses and window state', () => {
  let c = core.addServer(core.defaultConfig(), SERVER, '0.3.0');
  c = core.addServer(c, 'https://b/', '0.4.0');
  const text = core.serializeConfig(c);
  assert.deepEqual(core.parseConfig(text), c);
  assert.ok(text.endsWith('}\n'));
  assert.deepEqual(Object.keys(JSON.parse(text)).sort(), ['current', 'servers', 'update', 'version', 'window']);
});

test('servers are added, switched and removed', () => {
  let c = core.addServer(core.defaultConfig(), 'http://a:8080', '0.3.0');
  c = core.addServer(c, 'http://b:8080/', '0.3.0');
  assert.deepEqual(c.servers.map((s) => s.url), ['http://b:8080/', 'http://a:8080/']);
  assert.equal(c.current, 'http://b:8080/');
  c = core.addServer(c, 'http://a:8080/', '0.3.1');
  assert.deepEqual(c.servers, [{ url: 'http://a:8080/', version: '0.3.1' }, { url: 'http://b:8080/', version: '0.3.0' }], 're-adding refreshes, not duplicates');
  assert.equal(core.setCurrent(c, 'http://b:8080/').current, 'http://b:8080/');
  assert.equal(core.setCurrent(c, 'http://nope/').current, 'http://a:8080/');
  assert.equal(core.addServer(c, 'nonsense', '').servers.length, 2);
  c = core.removeServer(c, 'http://a:8080/');
  assert.equal(c.current, 'http://b:8080/', 'removing the current server moves to the next');
  c = core.removeServer(c, 'http://b:8080/');
  assert.deepEqual([c.servers, c.current], [[], null]);
  let many = core.defaultConfig();
  for (let i = 0; i < 30; i++) many = core.addServer(many, 'http://host' + i + '/', '');
  assert.equal(many.servers.length, 20);
  assert.equal(many.servers[0].url, 'http://host29/');
});

test('fitBounds restores a window only where a display still is', () => {
  const laptop = [{ x: 0, y: 25, width: 1440, height: 875 }];
  const saved = { x: 100, y: 80, width: 1200, height: 800, maximized: false };
  assert.deepEqual(core.fitBounds(saved, laptop), saved);
  assert.deepEqual(core.fitBounds(null, laptop), { width: 1360, height: 875 });
  assert.deepEqual(core.fitBounds(null, []), core.DEFAULT_WINDOW);
  const onSecond = { x: 2000, y: 100, width: 1200, height: 800 };
  assert.deepEqual(core.fitBounds(onSecond, laptop), { width: 1360, height: 875 }, 'the second display is gone');
  assert.equal(core.fitBounds(onSecond, laptop.concat({ x: 1440, y: 0, width: 1920, height: 1080 })).x, 2000);
  assert.equal(core.fitBounds({ x: 100, y: 880, width: 1200, height: 800 }, laptop).x, undefined, 'title bar below the screen');
  assert.equal(core.fitBounds({ x: -1150, y: 80, width: 1200, height: 800 }, laptop).x, undefined, 'only a sliver on screen');
});

// ---- versions and updates

test('compareVersions', () => {
  const order = ['0.2.9', '0.3.0-rc1', '0.3.0', '0.3.1', '0.10.0', '1.0.0'];
  for (let i = 0; i < order.length; i++) {
    for (let j = 0; j < order.length; j++) {
      assert.equal(core.compareVersions(order[i], order[j]), Math.sign(i - j), order[i] + ' vs ' + order[j]);
    }
  }
  assert.equal(core.compareVersions('v0.3.0', '0.3.0'), 0);
  assert.equal(core.compareVersions('0.3', '0.3.0'), 0);
  assert.equal(core.compareVersions('junk', '0.3.0'), 0);
});

test('the update file is what both kinds of build expect', () => {
  const feed = core.buildUpdateFeed({ version: '0.4.0', repository: 'vader8480/fathom', zipName: 'Fathom-0.4.0-mac-universal.zip', date: '2026-12-02T00:00:00Z' });
  assert.equal(feed.currentRelease, '0.4.0');
  assert.deepEqual(feed.releases, [{
    version: '0.4.0',
    updateTo: {
      version: '0.4.0', name: 'Fathom 0.4.0', pub_date: '2026-12-02T00:00:00Z',
      notes: 'See https://github.com/vader8480/fathom/releases/tag/v0.4.0',
      url: 'https://github.com/vader8480/fathom/releases/download/v0.4.0/Fathom-0.4.0-mac-universal.zip',
    },
  }]);
  const text = JSON.stringify(feed);
  assert.deepEqual(core.updateFromFeed(text, '0.3.0', 'vader8480/fathom'), { version: '0.4.0', page: 'https://github.com/vader8480/fathom/releases/tag/v0.4.0' });
  assert.equal(core.updateFromFeed(text, '0.4.0', 'vader8480/fathom'), null);
  assert.equal(core.updateFromFeed(text, '0.5.0', 'vader8480/fathom'), null);
  for (const junk of ['', 'Not Found', '{}', '{"currentRelease":7}', '{"currentRelease":"../../evil"}', '{"currentRelease":"9.9.9/../x"}']) {
    assert.equal(core.updateFromFeed(junk, '0.3.0', 'vader8480/fathom'), null, junk);
  }
  assert.equal(core.updateFeedUrl('vader8480/fathom'), 'https://github.com/vader8480/fathom/releases/latest/download/fathom-desktop-mac.json');
  assert.throws(() => core.buildUpdateFeed({ version: '0.4.0', repository: 'vader8480/fathom', zipName: 'Fathom.dmg' }));
  assert.throws(() => core.buildUpdateFeed({ version: '0.4.0', repository: 'https://evil.example/x', zipName: 'a.zip' }));
  assert.throws(() => core.buildUpdateFeed({ version: 'latest', repository: 'vader8480/fathom', zipName: 'a.zip' }));
});

test('the update notice is checked once a day', () => {
  const day = 24 * 60 * 60 * 1000;
  const at = (lastCheck) => ({ update: { lastCheck, notified: '' } });
  assert.equal(core.updateCheckDue(core.defaultConfig(), 1e12), true);
  assert.equal(core.updateCheckDue(at(1e12), 1e12 + day - 1), false);
  assert.equal(core.updateCheckDue(at(1e12), 1e12 + day), true);
  assert.equal(core.updateCheckDue(at(2e12), 1e12), true, 'a clock that went backwards');
});

// ---- build and launch switches

test('signingPlan: unsigned without secrets, signed and self-updating only with all five', () => {
  const cert = { CSC_LINK: 'base64', CSC_KEY_PASSWORD: 'pw' };
  const apple = { APPLE_ID: 'a@b.c', APPLE_APP_SPECIFIC_PASSWORD: 'x', APPLE_TEAM_ID: 'TEAM' };
  assert.deepEqual(core.signingPlan({}), {
    signed: false, notarize: false, autoUpdate: false,
    missing: ['CSC_LINK', 'CSC_KEY_PASSWORD', 'APPLE_ID', 'APPLE_APP_SPECIFIC_PASSWORD', 'APPLE_TEAM_ID'],
  });
  assert.equal(core.signingPlan({ CSC_LINK: '', CSC_KEY_PASSWORD: '  ' }).signed, false, 'unset GitHub secrets arrive as empty strings');
  assert.equal(core.signingPlan({ CSC_LINK: 'base64' }).signed, false);
  assert.deepEqual(core.signingPlan(cert), { signed: true, notarize: false, autoUpdate: false, missing: Object.keys(apple) });
  assert.deepEqual(core.signingPlan(apple), { signed: false, notarize: false, autoUpdate: false, missing: Object.keys(cert) });
  assert.deepEqual(core.signingPlan(Object.assign({}, cert, apple)), { signed: true, notarize: true, autoUpdate: true, missing: [] });
  assert.equal(core.signingPlan({ FATHOM_DESKTOP_SIGN: '1' }).signed, true, 'a certificate already in the keychain');
});

test('parseArgs', () => {
  assert.deepEqual(core.parseArgs(['/path/Fathom']), { smoke: false, smokeServer: '' });
  assert.deepEqual(core.parseArgs(['electron', '.', '--smoke', '--smoke-server=http://127.0.0.1:8080']), { smoke: true, smokeServer: 'http://127.0.0.1:8080' });
  assert.deepEqual(core.parseArgs(undefined), { smoke: false, smokeServer: '' });
});

// ---- the package and the main process, from their source

test('desktop/package.json follows fathom.__version__ and depends on Electron and electron-builder only', () => {
  const init = readFileSync(path.join(ROOT, 'fathom', '__init__.py'), 'utf8');
  const version = /^__version__ = "([^"]+)"$/m.exec(init)[1];
  assert.equal(pkg.version, version, 'desktop/package.json version must equal fathom.__version__');
  const lock = JSON.parse(read('package-lock.json'));
  assert.equal(lock.version, version, 'desktop/package-lock.json is out of date: run npm install in desktop/');
  assert.equal(lock.packages[''].version, version);
  assert.deepEqual(Object.keys(pkg.devDependencies).sort(), ['electron', 'electron-builder']);
  for (const v of Object.values(pkg.devDependencies)) assert.match(v, /^\d+\.\d+\.\d+$/, 'pinned exactly');
  assert.equal(pkg.dependencies, undefined, 'the app ships no node_modules');
  assert.equal(pkg.fathomDesktop.autoUpdate, false, 'only the signing build switches this on');
  assert.equal(pkg.main, 'src/main.js');
});

test('every window is isolated, sandboxed and without Node', () => {
  const main = read('src/main.js');
  const prefs = /const SECURE_WEB_PREFERENCES = Object\.freeze\(\{([^}]*)\}\)/.exec(main)[1];
  for (const want of ['contextIsolation: true', 'nodeIntegration: false', 'sandbox: true', 'webSecurity: true', 'allowRunningInsecureContent: false', 'webviewTag: false']) {
    assert.ok(prefs.includes(want), want);
  }
  const uses = main.match(/webPreferences: [^\n]*/g);
  assert.ok(uses.length >= 3);
  for (const line of uses) assert.match(line, /Object\.assign\(\{\}, SECURE_WEB_PREFERENCES/, line);
  assert.equal(main.match(/new BrowserWindow\(/g).length, 2, 'the server window and the connect window (pop-ups come through setWindowOpenHandler)');
  assert.equal(main.match(/preload:/g).length, 1, 'only the connect window has a preload');
  for (const never of ['nodeIntegration: true', 'contextIsolation: false', 'sandbox: false', 'webSecurity: false', 'setCertificateVerifyProc',
    'callback(true)', 'ignore-certificate-errors', 'allowRunningInsecureContent: true', 'enableRemoteModule', 'insecure']) {
    assert.ok(!main.replace('allowRunningInsecureContent: false', '').includes(never), never);
  }
  assert.match(main, /app\.on\('certificate-error'[^]*?event\.preventDefault\(\);\s*callback\(false\);/);
  assert.match(main, /shell\.openExternal\(url\)/);
  assert.equal(main.match(/shell\.openExternal\(/g).length, 1, 'one guarded door to the default browser');
});

test('the connect screen has a strict CSP and a four-call bridge', () => {
  const html = read('src/connect.html');
  assert.match(html, /Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'"/);
  assert.ok(!/<script(?![^>]*\bsrc=)[^>]*>/.test(html), 'no inline script');
  assert.ok(!/\son[a-z]+=/.test(html), 'no inline handlers');
  const preload = read('src/preload.js');
  assert.deepEqual(preload.match(/ipcRenderer\.invoke\('([^']+)'/g).map((m) => m.slice(20, -1)).sort(),
    ['fathom:connect', 'fathom:forget', 'fathom:open', 'fathom:state']);
  assert.ok(!/require\('(?!electron')/.test(preload), 'the preload uses Electron\u2019s bridge and nothing else');
});

test('the build configuration signs only with secrets and ships no credentials', () => {
  const saved = Object.assign({}, process.env);
  const load = (env) => {
    for (const k of ['CSC_LINK', 'CSC_KEY_PASSWORD', 'APPLE_ID', 'APPLE_APP_SPECIFIC_PASSWORD', 'APPLE_TEAM_ID', 'FATHOM_DESKTOP_SIGN']) delete process.env[k];
    Object.assign(process.env, env);
    const file = path.join(DESKTOP, 'electron-builder.config.js');
    delete require.cache[file];
    try {
      return require(file);
    } finally {
      for (const k of Object.keys(process.env)) if (!(k in saved)) delete process.env[k];
      Object.assign(process.env, saved);
    }
  };
  const unsigned = load({ CSC_LINK: '', APPLE_ID: '' });
  assert.equal(unsigned.mac.identity, '-');
  assert.equal(unsigned.mac.hardenedRuntime, false);
  assert.equal(unsigned.mac.notarize, false);
  assert.deepEqual(unsigned.extraMetadata, { fathomDesktop: { autoUpdate: false } });
  assert.deepEqual(unsigned.mac.target, [{ target: 'dmg', arch: ['universal'] }, { target: 'zip', arch: ['universal'] }]);
  assert.deepEqual(unsigned.files, ['src/**/*', 'package.json']);
  assert.deepEqual(unsigned.electronFuses, { runAsNode: false, enableNodeOptionsEnvironmentVariable: false, enableNodeCliInspectArguments: false });
  assert.equal(unsigned.publish, null);
  const signed = load({ CSC_LINK: 'x', CSC_KEY_PASSWORD: 'y', APPLE_ID: 'a@b.c', APPLE_APP_SPECIFIC_PASSWORD: 'z', APPLE_TEAM_ID: 'T' });
  assert.equal(signed.mac.identity, undefined);
  assert.equal(signed.mac.hardenedRuntime, true);
  assert.equal(signed.mac.notarize, true);
  assert.deepEqual(signed.extraMetadata, { fathomDesktop: { autoUpdate: true } });
  const entitlements = read('build/entitlements.mac.plist');
  assert.deepEqual(entitlements.match(/<key>[^<]+<\/key>/g), ['<key>com.apple.security.cs.allow-jit</key>']);
});
