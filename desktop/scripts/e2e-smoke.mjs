// End-to-end smoke of the real Electron app against a real Fathom server.
//
//   node desktop/scripts/e2e-smoke.mjs [--shots DIR] [--keep]
//
// Starts a throwaway Fathom server from this checkout (login on, the campus sample project),
// starts the app from desktop/ with Chrome's remote debugging port, and drives it over the
// DevTools protocol: connect screen, sign-in, permissions, the origin fence, a download, the
// "can't reach" screen with Retry, and a restart that goes straight back in, still signed in.
// On Linux run it under a display, e.g. `xvfb-run -a node desktop/scripts/e2e-smoke.mjs`.
//
// Needs Node 22+ (built-in WebSocket and fetch), `npm ci` in desktop/, and a Python that can
// run this checkout (FATHOM_PYTHON, else .venv/bin/python, else python3). No other packages.
import { spawn, spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, openSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { createServer } from 'node:net';
import { networkInterfaces, tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const DESKTOP = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REPO = path.resolve(DESKTOP, '..');
const ELECTRON = createRequire(import.meta.url)('electron');
const EXTERNAL_LINK = 'https://example.org/fathom-e2e-link';
const EXTERNAL_NAV = 'https://example.org/fathom-e2e-navigation';

const argv = process.argv.slice(2);
const shotsDir = argv.includes('--shots') ? path.resolve(argv[argv.indexOf('--shots') + 1]) : '';
const keep = argv.includes('--keep');
const work = mkdtempSync(path.join(tmpdir(), 'fathom-e2e-'));
const automation = path.join(work, 'app');
const dataDir = path.join(work, 'data');
const user = 'e2e';
const password = randomBytes(12).toString('hex');
const results = [];
const serverLog = openSync(path.join(work, 'server.log'), 'a');
let serverProc = null;
let appProc = null;
let appLog = '';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function step(name, detail) {
  results.push({ name, detail: detail || '' });
  console.log('ok  ' + name + (detail ? '  (' + detail + ')' : ''));
}

function expect(ok, what) {
  if (!ok) throw new Error(what);
}

async function waitFor(fn, what, timeout = 20000) {
  const end = Date.now() + timeout;
  for (;;) {
    let value;
    try {
      value = await fn();
    } catch (e) {
      value = null;
    }
    if (value) return value;
    if (Date.now() > end) throw new Error('timed out waiting for ' + what);
    await sleep(150);
  }
}

function freePort() {
  return new Promise((resolve, reject) => {
    const s = createServer();
    s.once('error', reject);
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
  });
}

// ---- the Fathom server

// The server is reached on this machine's LAN address when it has one, like a real install
// (http://10.6.9.239:8080): that is not a secure context, so Fathom registers no service worker.
// On localhost it does, and a stopped server would still open from its offline copy.
function serverHost() {
  if (process.env.FATHOM_E2E_HOST) return process.env.FATHOM_E2E_HOST;
  for (const list of Object.values(networkInterfaces())) {
    for (const a of list || []) {
      if (a.family === 'IPv4' && !a.internal) return a.address;
    }
  }
  return '127.0.0.1';
}

function python() {
  if (process.env.FATHOM_PYTHON) return process.env.FATHOM_PYTHON;
  const venv = path.join(REPO, '.venv', 'bin', 'python');
  return existsSync(venv) ? venv : 'python3';
}

function serverEnv() {
  return Object.assign({}, process.env, { FATHOM_DATA: dataDir, FATHOM_AUTH: user + ':' + password, PYTHONUNBUFFERED: '1' });
}

function seedProject() {
  const r = spawnSync(python(), ['-m', 'fathom', 'new', 'campus', '--template', 'campus-demo'], { cwd: REPO, env: serverEnv(), encoding: 'utf8' });
  expect(r.status === 0, 'could not create the sample project: ' + (r.stderr || r.stdout));
}

async function startServer(host, port) {
  serverProc = spawn(python(), ['-m', 'fathom', 'serve', '--host', host, '--port', String(port)], {
    cwd: REPO, env: serverEnv(), stdio: ['ignore', serverLog, serverLog],
  });
  // Binding to a LAN address can take a while on macOS (the reverse lookup of the host name).
  await waitFor(async () => {
    expect(serverProc.exitCode === null, 'the Fathom server exited with code ' + serverProc.exitCode);
    return (await fetch('http://' + host + ':' + port + '/healthz')).ok;
  }, 'the Fathom server on ' + host + ':' + port, 120000);
}

async function stopServer() {
  const proc = serverProc;
  serverProc = null;
  if (!proc || proc.exitCode !== null) return;
  const gone = new Promise((r) => proc.once('exit', r));
  proc.kill('SIGTERM');
  await gone;
}

// ---- the app, over the DevTools protocol

class Page {
  constructor(target) {
    this.id = target.id;
    this.seq = 0;
    this.waiting = new Map();
    this.ws = new WebSocket(target.webSocketDebuggerUrl);
    this.ready = new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', () => reject(new Error('DevTools socket failed')), { once: true });
    });
    this.ws.addEventListener('message', (event) => {
      const msg = JSON.parse(event.data);
      const pending = this.waiting.get(msg.id);
      if (!pending) return;
      this.waiting.delete(msg.id);
      if (msg.error) pending.reject(new Error(msg.error.message));
      else pending.resolve(msg.result);
    });
  }

  async send(method, params) {
    await this.ready;
    const id = ++this.seq;
    const reply = new Promise((resolve, reject) => this.waiting.set(id, { resolve, reject }));
    this.ws.send(JSON.stringify({ id, method, params: params || {} }));
    return reply;
  }

  async eval(expression) {
    const res = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true });
    if (res.exceptionDetails) throw new Error(res.exceptionDetails.exception ? res.exceptionDetails.exception.description : res.exceptionDetails.text);
    return res.result.value;
  }

  async shot(name) {
    if (!shotsDir) return;
    mkdirSync(shotsDir, { recursive: true });
    const { data } = await this.send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(path.join(shotsDir, name), Buffer.from(data, 'base64'));
    console.log('    screenshot ' + path.join(shotsDir, name));
  }

  close() {
    this.ws.close();
  }
}

let debugPort = 0;

async function targets() {
  const list = await (await fetch('http://127.0.0.1:' + debugPort + '/json/list')).json();
  return list.filter((t) => t.type === 'page');
}

async function pageWhere(test, what, timeout) {
  const target = await waitFor(async () => (await targets()).find(test), what, timeout);
  return new Page(target);
}

const isConnect = (t) => t.url.startsWith('file:') && t.url.endsWith('/connect.html');

async function startApp() {
  debugPort = await freePort();
  appProc = spawn(ELECTRON, ['.', '--remote-debugging-port=' + debugPort], {
    cwd: DESKTOP, env: Object.assign({}, process.env, { FATHOM_DESKTOP_AUTOMATION: automation }), stdio: ['ignore', 'pipe', 'pipe'],
  });
  appProc.stdout.on('data', (d) => { appLog += d; });
  appProc.stderr.on('data', (d) => { appLog += d; });
  await waitFor(targets, 'the app to start');
}

// Closing every window quits the app the normal way, so cookies are flushed to disk.
async function quitApp() {
  const proc = appProc;
  appProc = null;
  if (!proc || proc.exitCode !== null) return;
  const gone = new Promise((r) => proc.once('exit', r));
  for (const t of await targets().catch(() => [])) {
    await fetch('http://127.0.0.1:' + debugPort + '/json/close/' + t.id).catch(() => {});
  }
  const timer = setTimeout(() => proc.kill('SIGKILL'), 10000);
  await gone;
  clearTimeout(timer);
}

function externalLog() {
  const file = path.join(automation, 'external.log');
  return existsSync(file) ? readFileSync(file, 'utf8').split('\n').filter(Boolean) : [];
}

const fill = (id, value) => '(() => { const el = document.getElementById(' + JSON.stringify(id) + '); el.value = ' + JSON.stringify(value) +
  '; el.dispatchEvent(new Event("input", { bubbles: true })); })()';

// ---- the run

async function run() {
  const host = serverHost();
  const port = await freePort();
  const base = 'http://' + host + ':' + port + '/';
  const onServer = (t) => t.url.startsWith(base);
  mkdirSync(dataDir, { recursive: true });
  seedProject();
  await startServer(host, port);
  await startApp();

  // 1. First launch: the connect screen, with a bridge and nothing else.
  let connect = await pageWhere(isConnect, 'the connect screen');
  const first = await waitFor(() => connect.eval('document.getElementById("view-connect").hidden === false &&' +
    ' ({ title: document.title, bridge: Object.keys(window.fathomDesktop).sort().join(","), node: typeof require + "/" + typeof process })'), 'the connect form');
  expect(first.title === 'Connect to Fathom', 'the connect screen is not showing');
  expect(first.bridge === 'connect,forget,open,state' && first.node === 'undefined/undefined', 'unexpected bridge: ' + JSON.stringify(first));
  await connect.shot('01-connect.png');
  step('first launch shows the connect screen');

  // 2. An address nothing answers on is refused with a reason.
  const dead = await freePort();
  await connect.eval(fill('address', 'http://127.0.0.1:' + dead));
  await connect.eval('document.getElementById("connect-button").click()');
  const refusal = await waitFor(() => connect.eval('document.querySelector("#connect-status.err") && document.getElementById("connect-status").textContent'), 'the connection error');
  expect(/refused/.test(refusal), 'unexpected error text: ' + refusal);
  step('a dead address is refused', refusal);

  // 3. The real one, typed without a scheme, connects and lands on the server's login page.
  await connect.eval(fill('address', host + ':' + port));
  await connect.eval('document.getElementById("connect-button").click()');
  let page = await pageWhere(onServer, 'the server window');
  connect.close();
  await waitFor(() => page.eval('Boolean(document.getElementById("login-form"))'), 'the login form');
  const login = await page.eval('({ path: location.pathname, title: document.title, bridge: typeof window.fathomDesktop, node: typeof require + "/" + typeof process })');
  expect(login.path === '/login', 'expected the login page, got ' + login.path);
  expect(login.bridge === 'undefined' && login.node === 'undefined/undefined', 'the server page can reach the app: ' + JSON.stringify(login));
  expect(!(await targets()).some(isConnect), 'the connect window stayed open');
  const saved = JSON.parse(readFileSync(path.join(automation, 'user-data', 'config.json'), 'utf8'));
  expect(saved.current === base && saved.servers[0].url === base, 'the server was not saved: ' + JSON.stringify(saved));
  await page.shot('02-login.png');
  step('connects and loads the login page', login.title + ', saved as ' + saved.current);

  // 4. Sign in through the page itself.
  await page.eval(fill('login-user', user));
  await page.eval(fill('login-pass', password));
  await page.eval('document.getElementById("login-submit").click()');
  await waitFor(() => page.eval('location.pathname === "/" && Boolean(document.querySelector("#app-project option"))'), 'the editor after signing in');
  await sleep(1200);
  await page.shot('03-signed-in.png');
  step('signs in', await page.eval('document.title'));

  // 5. Permissions: clipboard writes only.
  const perms = await page.eval('Promise.all(["clipboard-write", "camera", "microphone", "geolocation", "notifications"].map((name) =>' +
    ' navigator.permissions.query({ name }).then((s) => name + "=" + s.state, () => name + "=unsupported"))).then((a) => a.join(" "))');
  expect(/clipboard-write=granted/.test(perms), 'clipboard write is not granted: ' + perms);
  expect(/camera=denied/.test(perms) && /microphone=denied/.test(perms) && /geolocation=denied/.test(perms) && /notifications=denied/.test(perms),
    'a permission is not denied: ' + perms);
  step('permissions: clipboard write only', perms);

  // 6. The fence: other origins go to the browser (logged here), the window stays put.
  await page.eval('(() => { const a = document.createElement("a"); a.href = ' + JSON.stringify(EXTERNAL_LINK) +
    '; a.target = "_blank"; a.rel = "noopener"; a.textContent = "external"; document.body.appendChild(a); a.click(); a.remove(); })()');
  await waitFor(() => externalLog().includes(EXTERNAL_LINK), 'the new-window link to reach the browser');
  await page.eval('void (location.href = ' + JSON.stringify(EXTERNAL_NAV) + ')');
  await waitFor(() => externalLog().includes(EXTERNAL_NAV), 'the navigation to reach the browser');
  await sleep(500);
  const after = await page.eval('location.href');
  const open = await targets();
  expect(after.startsWith(base), 'the window left the server: ' + after);
  expect(open.length === 1 && !open.some((t) => t.url.includes('example.org')), 'an outside page opened in the app: ' + open.map((t) => t.url));
  step('external links are fenced out', externalLog().join(', '));

  // 7. A same-origin link in a new window opens as an app window.
  await page.eval('void window.open("p/campus/", "_blank")');
  const popup = await pageWhere((t) => t.url.startsWith(base + 'p/campus'), 'the viewer pop-up');
  const popupInfo = await waitFor(() => popup.eval('document.readyState === "complete" && ({ title: document.title, bridge: typeof window.fathomDesktop })'), 'the viewer page');
  expect(popupInfo.bridge === 'undefined', 'the pop-up can reach the app');
  popup.close();
  await fetch('http://127.0.0.1:' + debugPort + '/json/close/' + popup.id);
  await waitFor(async () => (await targets()).length === 1, 'the pop-up to close');
  step('same-origin pop-ups open in the app', popupInfo.title);

  // 8. Downloads: a download link, then one opened in a new window (which must not linger).
  const file = path.join(automation, 'downloads', 'campus-project.json');
  await page.eval('(() => { const a = document.createElement("a"); a.href = "api/v2/projects/campus/doc.json"; a.download = ""; document.body.appendChild(a); a.click(); a.remove(); })()');
  await waitFor(() => existsSync(file) && JSON.parse(readFileSync(file, 'utf8')), 'the download');
  const bytes = readFileSync(file).length;
  rmSync(file);
  await page.eval('void window.open("api/v2/projects/campus/doc.json", "_blank", "noopener")');
  await waitFor(() => existsSync(file) && JSON.parse(readFileSync(file, 'utf8')), 'the download from a new window');
  await waitFor(async () => (await targets()).length === 1, 'the empty download window to close');
  step('downloads save', 'campus-project.json, ' + bytes + ' bytes, twice');

  // 9. Server down: reload gives the "can't reach" screen; Retry brings the app back.
  await page.eval('"serviceWorker" in navigator ? navigator.serviceWorker.getRegistrations().then((all) => Promise.all(all.map((r) => r.unregister()))) : null');
  await stopServer();
  await page.eval('void location.reload()').catch(() => {});
  page.close();
  connect = await pageWhere(isConnect, 'the "can\'t reach" screen');
  const down = await waitFor(() => connect.eval('document.getElementById("view-unreachable").hidden === false && ({ server: document.getElementById("unreachable-server").textContent,' +
    ' message: document.getElementById("unreachable-message").textContent })'), 'the "can\'t reach" view');
  expect(down.server === host + ':' + port && /refused/.test(down.message), 'unexpected outage screen: ' + JSON.stringify(down));
  expect(!(await targets()).some(onServer), 'the dead server window stayed open');
  await connect.shot('04-unreachable.png');
  await connect.eval('document.getElementById("retry-button").click()');
  const still = await waitFor(() => connect.eval('document.querySelector("#retry-status.err") && document.getElementById("retry-status").textContent'), 'Retry to fail while the server is down');
  step('a stopped server shows the "can\'t reach" screen', down.message + ' Retry: ' + still);
  await startServer(host, port);
  await connect.eval('document.getElementById("retry-button").click()');
  page = await pageWhere(onServer, 'the server window after Retry');
  connect.close();
  await waitFor(() => page.eval('location.pathname === "/" && Boolean(document.querySelector("#app-project option"))'), 'the editor after Retry');
  step('Retry reconnects, still signed in');

  // 10. Quit and start again: straight to the server, no connect screen, login kept.
  page.close();
  await quitApp();
  await startApp();
  page = await pageWhere(onServer, 'the server window after a restart');
  await waitFor(() => page.eval('location.pathname === "/" && Boolean(document.querySelector("#app-project option"))'), 'the editor after a restart');
  expect(!(await targets()).some(isConnect), 'the connect screen showed on a later launch');
  await page.shot('05-relaunch.png');
  page.close();
  step('a later launch opens straight into Fathom, still signed in');
}

let failed = null;
let openAtFailure = '';
try {
  await run();
} catch (e) {
  failed = e;
  openAtFailure = (await targets().catch(() => [])).map((t) => t.url).join('\n');
}
await quitApp().catch(() => {});
await stopServer().catch(() => {});
const serverOutput = failed ? readFileSync(path.join(work, 'server.log'), 'utf8').trim().split('\n').slice(-40).join('\n') : '';
if (!keep) rmSync(work, { recursive: true, force: true });
if (failed) {
  console.error('FAIL ' + failed.message);
  if (openAtFailure) console.error('--- open windows ---\n' + openAtFailure);
  if (appLog.trim()) console.error('--- app output ---\n' + appLog.trim());
  if (serverOutput) console.error('--- server output ---\n' + serverOutput);
  process.exit(1);
}
console.log('E2E OK ' + results.length + ' steps');
