'use strict';

// Fathom desktop client: a window onto a Fathom server you already run. The app holds no data
// of its own beyond the saved server list and the window position (config.json in userData);
// logins live in one persistent session per server origin.

const { app, BrowserWindow, Menu, autoUpdater, clipboard, dialog, ipcMain, net, screen, session, shell } = require('electron');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { fileURLToPath } = require('node:url');
const core = require('./core');
const pkg = require('../package.json');

const ARGS = core.parseArgs(process.argv);
const IS_MAC = process.platform === 'darwin';
const REPOSITORY = pkg.fathomDesktop.repository;
// Set by the build when it is signed and notarized (electron-builder.config.js).
const AUTO_UPDATE = pkg.fathomDesktop.autoUpdate === true && app.isPackaged && IS_MAC;
// Development runs only (scripts/e2e-smoke.mjs): downloads are saved under this folder without
// a dialog and links that leave the app are logged there instead of opened. Packaged apps
// ignore it.
const AUTOMATION_DIR = app.isPackaged ? '' : (process.env.FATHOM_DESKTOP_AUTOMATION || '');
const QUIET = ARGS.smoke || Boolean(AUTOMATION_DIR);

const CONNECT_PAGE = path.join(__dirname, 'connect.html');
const BACKGROUND = '#0b1020';
const PROBE_TIMEOUT_MS = 8000;
const SMOKE_TIMEOUT_MS = 60000;
const OFFLINE_COPY_GRACE_MS = 1500;
const UPDATE_START_DELAY_MS = 15000;

const SECURE_WEB_PREFERENCES = Object.freeze({
  contextIsolation: true,
  nodeIntegration: false,
  nodeIntegrationInWorker: false,
  nodeIntegrationInSubFrames: false,
  sandbox: true,
  webSecurity: true,
  allowRunningInsecureContent: false,
  webviewTag: false,
});

let config = core.defaultConfig();
let connectWin = null;
let failure = null;
let lastDownloadDir = '';
let updateNotice = null;
let switching = 0;
const serverWindows = new Map();
const popupOpeners = new WeakMap();
const preparedSessions = new WeakSet();
const stayDecisions = new WeakMap();

if (ARGS.smoke) app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'fathom-smoke-')));
else if (AUTOMATION_DIR) app.setPath('userData', path.join(AUTOMATION_DIR, 'user-data'));

// ---- configuration

function configFile() {
  return path.join(app.getPath('userData'), 'config.json');
}

function loadConfig() {
  try {
    config = core.parseConfig(fs.readFileSync(configFile(), 'utf8'));
  } catch (e) {
    config = core.defaultConfig();
  }
}

function saveConfig() {
  const file = configFile();
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file + '.tmp', core.serializeConfig(config), { mode: 0o600 });
    fs.renameSync(file + '.tmp', file);
  } catch (e) {
    console.error('Fathom: could not save ' + file + ': ' + e.message);
  }
}

// ---- reaching a server

async function probe(url) {
  try {
    const res = await net.fetch(url, {
      redirect: 'follow', credentials: 'omit', cache: 'no-store',
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    return { status: res.status, body: (await res.text()).slice(0, 4096), url: res.url };
  } catch (e) {
    return { error: core.netErrorCode(e && e.message) || 'ERR_FAILED' };
  }
}

function openExternal(url) {
  if (!core.isExternalUrl(url)) return;
  if (AUTOMATION_DIR) {
    fs.appendFileSync(path.join(AUTOMATION_DIR, 'external.log'), url + '\n');
    return;
  }
  if (ARGS.smoke) return;
  shell.openExternal(url).catch((e) => console.error('Fathom: could not open ' + url + ': ' + e.message));
}

// ---- sessions: permissions and downloads

function prepareSession(server) {
  const ses = session.fromPartition(core.partitionFor(server));
  if (preparedSessions.has(ses)) return ses;
  preparedSessions.add(ses);
  ses.setPermissionRequestHandler((contents, permission, callback, details) => {
    const requester = (details && details.requestingUrl) || (contents ? contents.getURL() : '');
    callback(core.permissionAllowed(permission, requester, server));
  });
  ses.setPermissionCheckHandler((contents, permission, requestingOrigin) => core.permissionAllowed(permission, requestingOrigin, server));
  ses.setDevicePermissionHandler(() => false);
  ses.on('will-download', onDownload);
  return ses;
}

function onDownload(event, item, contents) {
  const name = path.basename(item.getFilename() || '') || 'download';
  const source = contents ? BrowserWindow.fromWebContents(contents) : null;
  // A link opened in a new window that turns out to be a file leaves an empty window behind.
  const emptyPopup = source && popupOpeners.has(source) && ['', 'about:blank'].includes(contents.getURL());
  const owner = emptyPopup ? popupOpeners.get(source) : source;
  let target;
  if (AUTOMATION_DIR) {
    target = path.join(AUTOMATION_DIR, 'downloads', name);
    fs.mkdirSync(path.dirname(target), { recursive: true });
  } else if (!ARGS.smoke) {
    const options = { defaultPath: path.join(lastDownloadDir || app.getPath('downloads'), name) };
    target = owner && !owner.isDestroyed() ? dialog.showSaveDialogSync(owner, options) : dialog.showSaveDialogSync(options);
  }
  if (emptyPopup) setImmediate(() => { if (!source.isDestroyed()) source.destroy(); });
  if (!target) {
    event.preventDefault();
    return;
  }
  item.setSavePath(target);
  item.once('done', (doneEvent, state) => {
    if (state === 'completed') {
      lastDownloadDir = path.dirname(target);
      if (IS_MAC && app.dock) app.dock.downloadFinished(target);
    } else if (state === 'interrupted' && !QUIET) {
      dialog.showMessageBox({ type: 'error', message: 'The download did not finish.', detail: name });
    }
  });
}

// ---- windows onto the server

function focusedServerWindow() {
  const win = BrowserWindow.getFocusedWindow();
  return win && serverWindows.has(win) ? win : null;
}

function anyServerWindow() {
  return focusedServerWindow() || serverWindows.keys().next().value || null;
}

function rememberBounds(win) {
  if (win.isDestroyed() || win.isMinimized() || win.isFullScreen()) return;
  config.window = Object.assign({}, win.getNormalBounds(), { maximized: win.isMaximized() });
}

function showContextMenu(win, params) {
  const contents = win.webContents;
  const items = [];
  if (params.linkURL && core.isExternalUrl(params.linkURL)) {
    items.push({ label: 'Open Link in Browser', click: () => openExternal(params.linkURL) });
    items.push({ label: 'Copy Link', click: () => clipboard.writeText(params.linkURL) });
  }
  if (params.mediaType === 'image' && params.srcURL) {
    items.push({ label: 'Save Image As\u2026', click: () => contents.downloadURL(params.srcURL) });
    items.push({ label: 'Copy Image', click: () => contents.copyImageAt(params.x, params.y) });
  }
  if (items.length) items.push({ type: 'separator' });
  if (params.isEditable) {
    for (const word of params.dictionarySuggestions || []) {
      items.push({ label: word, click: () => contents.replaceMisspelling(word) });
    }
    if ((params.dictionarySuggestions || []).length) items.push({ type: 'separator' });
    items.push({ role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { type: 'separator' }, { role: 'selectAll' });
  } else if (params.selectionText) {
    items.push({ role: 'copy' });
  } else {
    const history = contents.navigationHistory;
    items.push({ label: 'Back', enabled: history.canGoBack(), click: () => history.goBack() });
    items.push({ label: 'Forward', enabled: history.canGoForward(), click: () => history.goForward() });
    items.push({ label: 'Reload', click: () => contents.reload() });
  }
  Menu.buildFromTemplate(items).popup({ window: win });
}

// Keeps a window on the saved server: other origins go to the default browser, same-origin
// pop-ups become app windows, and a failed page load turns into the "can't reach" screen.
function adoptServerWindow(win, server) {
  const contents = win.webContents;
  const track = { server, committed: false, blockedRedirect: '' };
  serverWindows.set(win, track);
  win.on('closed', () => {
    serverWindows.delete(win);
    const decide = stayDecisions.get(win);
    if (decide) decide(false);
  });

  contents.setWindowOpenHandler(({ url }) => {
    const verdict = core.classifyNavigation(url, server);
    if (verdict === 'external') openExternal(url);
    if (verdict !== 'allow') return { action: 'deny' };
    const [x, y] = win.getPosition();
    return {
      action: 'allow',
      overrideBrowserWindowOptions: {
        x: x + 28, y: y + 28, width: 1100, height: 780, minWidth: core.MIN_WINDOW.width, minHeight: core.MIN_WINDOW.height,
        show: !ARGS.smoke, title: 'Fathom', webPreferences: Object.assign({}, SECURE_WEB_PREFERENCES),
      },
    };
  });
  contents.on('did-create-window', (child) => {
    popupOpeners.set(child, win);
    adoptServerWindow(child, server);
  });

  contents.on('will-frame-navigate', (event) => {
    const verdict = core.classifyNavigation(event.url, server, { mainFrame: event.isMainFrame });
    if (verdict === 'allow') return;
    event.preventDefault();
    if (verdict === 'external') openExternal(event.url);
  });
  contents.on('will-redirect', (event) => {
    const verdict = core.classifyNavigation(event.url, server, { mainFrame: event.isMainFrame });
    if (verdict === 'allow') return;
    event.preventDefault();
    // Before anything has loaded this is the server itself moving; checkFirstLoad sorts it out.
    if (event.isMainFrame && !track.committed) track.blockedRedirect = event.url;
    else if (verdict === 'external') openExternal(event.url);
  });

  contents.on('did-navigate', (event, url, status) => {
    track.committed = true;
    // Chromium writes cookies to disk on a timer; a sign-in must survive quitting right after.
    contents.session.cookies.flushStore().catch(() => {});
    if (core.isGatewayError(status)) {
      showUnreachable(server, { message: 'The server answered with an error (HTTP ' + status + '). It may be restarting.' });
    }
  });
  contents.on('did-fail-load', (event, code, description, url, isMainFrame) => {
    // -3 is ERR_ABORTED: a navigation the fence cancelled, or one that became a download.
    if (!isMainFrame || code === -3) return;
    showUnreachable(server, { message: core.describeNetError(core.netErrorCode(description) || description) });
  });

  // The app keeps unsaved edits in a queue and asks before the page goes away.
  contents.on('will-prevent-unload', (event) => {
    const leave = QUIET || dialog.showMessageBoxSync(win, {
      type: 'question', buttons: ['Leave', 'Stay'], defaultId: 1, cancelId: 1,
      message: 'Leave this page?', detail: 'Changes that are still being saved may be lost.',
    }) === 0;
    if (leave) {
      event.preventDefault();
      return;
    }
    const decide = stayDecisions.get(win);
    if (decide) decide(true);
  });

  contents.on('context-menu', (event, params) => showContextMenu(win, params));
}

function createServerWindow(server, target) {
  prepareSession(server);
  const bounds = core.fitBounds(config.window, screen.getAllDisplays().map((d) => d.workArea));
  const offset = serverWindows.size * 28;
  if (typeof bounds.x === 'number') {
    bounds.x += offset;
    bounds.y += offset;
  }
  const win = new BrowserWindow(Object.assign({}, bounds, {
    minWidth: core.MIN_WINDOW.width, minHeight: core.MIN_WINDOW.height,
    show: !ARGS.smoke, backgroundColor: BACKGROUND, title: 'Fathom',
    webPreferences: Object.assign({}, SECURE_WEB_PREFERENCES, { partition: core.partitionFor(server) }),
  }));
  if (bounds.maximized) win.maximize();
  adoptServerWindow(win, server);
  let saveTimer = null;
  const boundsChanged = () => {
    rememberBounds(win);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveConfig, 500);
  };
  win.on('resize', boundsChanged);
  win.on('move', boundsChanged);
  win.on('close', () => {
    clearTimeout(saveTimer);
    rememberBounds(win);
    saveConfig();
  });
  // Failures arrive through did-fail-load; the promise only repeats them.
  win.loadURL(target && core.sameOrigin(target, server) ? target : server).catch(() => {});
  return win;
}

// Closes the server windows. Without `force` each page may ask to stay (unsaved edits);
// resolves false when the user chose to. `switching` tells window-all-closed that another
// window is about to open.
async function closeServerWindows(force) {
  switching++;
  setTimeout(() => { switching--; }, 1000);
  for (const win of Array.from(serverWindows.keys())) {
    if (win.isDestroyed()) continue;
    if (force) {
      win.destroy();
      continue;
    }
    const stayed = await new Promise((resolve) => {
      stayDecisions.set(win, resolve);
      win.close();
    });
    stayDecisions.delete(win);
    if (stayed) return false;
  }
  return true;
}

function closeConnectWindow() {
  if (connectWin && !connectWin.isDestroyed()) connectWin.destroy();
  connectWin = null;
}

// A saved server that does not answer its health check before the page has loaded gets the
// "can't reach" screen instead of an empty window; one that moved (http to https, say) is
// followed.
async function checkFirstLoad(win, server) {
  const res = await core.findServer(server, probe);
  const track = serverWindows.get(win);
  if (!track || track.committed || win.isDestroyed()) return;
  if (res.ok && res.url !== server) {
    config = core.addServer(core.removeServer(config, server), res.url, res.version);
    saveConfig();
    await closeServerWindows(true);
    openServer(res.url);
  } else if (res.ok && track.blockedRedirect) {
    showUnreachable(server, {
      message: 'The server sends this app on to ' + core.serverLabel(track.blockedRedirect) + ', which is not the saved address.',
      suggest: track.blockedRedirect,
    });
  } else if (!res.ok && res.kind !== 'not-fathom') {
    // Over HTTPS (or on localhost) Fathom keeps an offline copy of itself, which may still open.
    await new Promise((resolve) => setTimeout(resolve, OFFLINE_COPY_GRACE_MS));
    if (serverWindows.get(win) === track && !track.committed) showUnreachable(server, { message: res.message });
  }
}

function openServer(server, target) {
  failure = null;
  config = core.setCurrent(config, server);
  saveConfig();
  const win = createServerWindow(server, target);
  closeConnectWindow();
  buildMenu();
  checkFirstLoad(win, server);
  return win;
}

function showUnreachable(server, details) {
  failure = {
    server, label: core.serverLabel(server), message: details.message,
    suggest: details.suggest && core.isExternalUrl(details.suggest) ? details.suggest : '',
  };
  // Not from inside the failing window's own event.
  setImmediate(async () => {
    openConnectWindow();
    await closeServerWindows(true);
    buildMenu();
  });
}

// ---- the connect window

function connectState() {
  return {
    mode: failure ? 'unreachable' : 'connect',
    failure,
    appVersion: app.getVersion(),
    servers: config.servers.map((s) => ({ url: s.url, label: core.serverLabel(s.url), version: s.version })),
  };
}

function openConnectWindow() {
  if (connectWin && !connectWin.isDestroyed()) {
    connectWin.reload();
    connectWin.show();
    connectWin.focus();
    return connectWin;
  }
  connectWin = new BrowserWindow({
    width: 520, height: 640, minWidth: 420, minHeight: 480, show: !ARGS.smoke,
    backgroundColor: BACKGROUND, title: 'Connect to Fathom', maximizable: false, fullscreenable: false,
    webPreferences: Object.assign({}, SECURE_WEB_PREFERENCES, { preload: path.join(__dirname, 'preload.js') }),
  });
  const contents = connectWin.webContents;
  contents.on('will-navigate', (event) => event.preventDefault());
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  connectWin.on('closed', () => { connectWin = null; });
  connectWin.loadFile(CONNECT_PAGE);
  return connectWin;
}

async function connect(address) {
  const res = await core.findServer(address, probe);
  if (!res.ok) return { ok: false, message: res.message };
  if (!(await closeServerWindows(false))) return { ok: false, stayed: true, message: 'Stayed on the current server.' };
  config = core.addServer(config, res.url, res.version);
  saveConfig();
  openServer(res.url);
  return { ok: true, url: res.url, version: res.version };
}

async function forget(server) {
  const url = core.normalizeBase(server);
  if (!url || !config.servers.some((s) => s.url === url)) return;
  const open = Array.from(serverWindows.values()).some((t) => t.server === url);
  if (open && !(await closeServerWindows(false))) return;
  config = core.removeServer(config, url);
  saveConfig();
  // Forgetting a server also signs out of it, unless another saved address shares its origin.
  if (!config.servers.some((s) => core.sameOrigin(s.url, url))) {
    await session.fromPartition(core.partitionFor(url)).clearStorageData();
  }
  if (failure && failure.server === url) failure = null;
  buildMenu();
}

// Only the connect window's own page may call the bridge.
function fromConnectPage(event) {
  if (!connectWin || connectWin.isDestroyed() || event.sender !== connectWin.webContents || !event.senderFrame) return false;
  try {
    return fileURLToPath(event.senderFrame.url) === CONNECT_PAGE;
  } catch (e) {
    return false;
  }
}

function registerBridge() {
  const handle = (channel, fn) => ipcMain.handle(channel, (event, arg) => {
    if (!fromConnectPage(event)) throw new Error('not allowed');
    return fn(typeof arg === 'string' ? arg : '');
  });
  handle('fathom:state', () => connectState());
  handle('fathom:connect', (address) => connect(address));
  handle('fathom:open', (url) => connect(url));
  handle('fathom:forget', async (url) => {
    await forget(url);
    return connectState();
  });
}

// ---- updates

async function fetchUpdate() {
  const res = await net.fetch(core.updateFeedUrl(REPOSITORY), {
    redirect: 'follow', credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
  });
  // No update file yet (no release with a desktop build) is the same as "nothing newer".
  if (res.status === 404) return null;
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return core.updateFromFeed(await res.text(), app.getVersion(), REPOSITORY);
}

async function offerUpdate(update) {
  const { response } = await dialog.showMessageBox({
    type: 'info', buttons: ['Download', 'Later'], defaultId: 0, cancelId: 1,
    message: 'Fathom ' + update.version + ' is available',
    detail: 'You have ' + app.getVersion() + '. The download page opens in your browser; replace Fathom in Applications with the new one.',
  });
  if (response === 0) openExternal(update.page);
}

// The unsigned build cannot update itself, so it says when a newer one exists: once a day
// at most, and once per version.
async function checkForNotice(manual) {
  try {
    const update = await fetchUpdate();
    config.update.lastCheck = Date.now();
    updateNotice = update;
    buildMenu();
    if (!update) {
      if (manual) dialog.showMessageBox({ type: 'info', message: 'Fathom is up to date', detail: 'Version ' + app.getVersion() + ' is the newest.' });
    } else if (manual || config.update.notified !== update.version) {
      config.update.notified = update.version;
      await offerUpdate(update);
    }
    saveConfig();
  } catch (e) {
    if (manual) dialog.showMessageBox({ type: 'warning', message: 'Could not check for updates', detail: 'GitHub did not answer (' + e.message + ').' });
  }
}

function startSelfUpdate() {
  autoUpdater.setFeedURL({ url: core.updateFeedUrl(REPOSITORY), serverType: 'json' });
  autoUpdater.on('error', (e) => console.error('Fathom: update check failed: ' + e.message));
  autoUpdater.on('update-downloaded', async (event, notes, name) => {
    const { response } = await dialog.showMessageBox({
      type: 'info', buttons: ['Restart', 'Later'], defaultId: 0, cancelId: 1,
      message: (name || 'A new version of Fathom') + ' is ready', detail: 'Restart Fathom to finish updating.',
    });
    if (response === 0) autoUpdater.quitAndInstall();
  });
  autoUpdater.checkForUpdates();
  setInterval(() => autoUpdater.checkForUpdates(), 6 * 60 * 60 * 1000).unref();
}

function checkForUpdatesNow() {
  if (!AUTO_UPDATE) {
    checkForNotice(true);
    return;
  }
  const done = (message, detail) => {
    autoUpdater.removeListener('update-not-available', upToDate);
    autoUpdater.removeListener('update-available', downloading);
    dialog.showMessageBox({ type: 'info', message, detail });
  };
  const upToDate = () => done('Fathom is up to date', 'Version ' + app.getVersion() + ' is the newest.');
  const downloading = () => done('A new version of Fathom is downloading', 'You will be asked to restart when it is ready.');
  autoUpdater.once('update-not-available', upToDate);
  autoUpdater.once('update-available', downloading);
  autoUpdater.checkForUpdates();
}

function startUpdates() {
  if (QUIET || !app.isPackaged || !IS_MAC) return;
  if (AUTO_UPDATE) startSelfUpdate();
  else if (core.updateCheckDue(config, Date.now())) setTimeout(() => checkForNotice(false), UPDATE_START_DELAY_MS).unref();
}

// ---- menu

function buildMenu() {
  const serverItems = config.servers.map((s) => ({
    label: core.serverLabel(s.url), type: 'checkbox', checked: s.url === config.current && serverWindows.size > 0,
    click: () => connect(s.url).then((res) => {
      if (res.stayed) buildMenu();
      else if (!res.ok) showUnreachable(s.url, { message: res.message });
    }),
  }));
  const withWindow = (fn) => () => {
    const win = focusedServerWindow();
    if (win) fn(win, win.webContents);
  };
  const updateItem = updateNotice
    ? { label: 'Get Fathom ' + updateNotice.version + '\u2026', click: () => openExternal(updateNotice.page) }
    : { label: 'Check for Updates\u2026', click: checkForUpdatesNow };
  const appItems = [
    { role: 'about' },
    updateItem,
    { type: 'separator' },
    { label: 'Change Server\u2026', accelerator: 'CmdOrCtrl+Shift+O', click: () => { failure = null; openConnectWindow(); } },
    { label: 'Servers', enabled: serverItems.length > 0, submenu: serverItems.length ? serverItems : [{ label: 'No saved servers', enabled: false }] },
    { type: 'separator' },
  ];
  const template = [
    {
      label: app.name,
      submenu: appItems.concat(IS_MAC
        ? [{ role: 'services' }, { type: 'separator' }, { role: 'hide' }, { role: 'hideOthers' }, { role: 'unhide' }, { type: 'separator' }, { role: 'quit' }]
        : [{ role: 'quit' }]),
    },
    {
      label: 'File',
      submenu: [
        { label: 'New Window', accelerator: 'CmdOrCtrl+N', enabled: Boolean(config.current), click: () => {
          if (!config.current) return;
          const from = anyServerWindow();
          if (from) createServerWindow(config.current, from.webContents.getURL());
          else openServer(config.current);
        } },
        { label: 'Open in Browser', accelerator: 'CmdOrCtrl+Shift+B', click: withWindow((win, contents) => openExternal(contents.getURL())) },
        { type: 'separator' },
        { label: 'Print\u2026', accelerator: 'CmdOrCtrl+P', click: withWindow((win, contents) => contents.print()) },
        { type: 'separator' },
        { role: 'close' },
      ],
    },
    { role: 'editMenu' },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'forceReload' },
        { type: 'separator' },
        { label: 'Back', accelerator: 'CmdOrCtrl+[', click: withWindow((win, contents) => contents.navigationHistory.goBack()) },
        { label: 'Forward', accelerator: 'CmdOrCtrl+]', click: withWindow((win, contents) => contents.navigationHistory.goForward()) },
        { label: 'Home', accelerator: 'CmdOrCtrl+Shift+H', click: withWindow((win, contents) => contents.loadURL(serverWindows.get(win).server).catch(() => {})) },
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
        { role: 'toggleDevTools' },
      ],
    },
    { role: 'windowMenu' },
    {
      role: 'help',
      submenu: [
        { label: 'Fathom Desktop Help', click: () => openExternal('https://github.com/' + REPOSITORY + '/blob/main/desktop/README.md') },
        { label: 'Fathom on GitHub', click: () => openExternal('https://github.com/' + REPOSITORY) },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ---- --smoke: start, prove the pieces work, print one line and exit

function loaded(win) {
  return new Promise((resolve, reject) => {
    win.webContents.once('did-finish-load', resolve);
    win.webContents.once('did-fail-load', (event, code, description) => reject(new Error('load failed: ' + description)));
  });
}

async function runSmoke() {
  const report = {
    name: app.getName(), version: app.getVersion(), electron: process.versions.electron, arch: process.arch,
    packaged: app.isPackaged, autoUpdate: AUTO_UPDATE,
  };
  const check = (ok, what) => {
    if (!ok) throw new Error(what);
  };
  await loaded(openConnectWindow());
  report.connect = await connectWin.webContents.executeJavaScript(
    '({ title: document.title, bridge: typeof window.fathomDesktop, node: typeof require + "/" + typeof process,' +
    ' form: Boolean(document.getElementById("address")), shown: !document.getElementById("view-connect").hidden })');
  check(report.connect.bridge === 'object' && report.connect.form && report.connect.shown, 'the connect screen did not render');
  check(report.connect.node === 'undefined/undefined', 'the connect screen can reach Node');
  if (ARGS.smokeServer) {
    const res = await connect(ARGS.smokeServer);
    check(res.ok, 'could not connect to ' + ARGS.smokeServer + ': ' + res.message);
    const win = serverWindows.keys().next().value;
    check(win, 'no server window opened');
    await loaded(win);
    report.server = await win.webContents.executeJavaScript(
      '({ url: location.href, title: document.title, bridge: typeof window.fathomDesktop, node: typeof require + "/" + typeof process })');
    report.server.version = res.version;
    check(core.sameOrigin(report.server.url, res.url), 'the server window is at ' + report.server.url);
    check(report.server.bridge === 'undefined' && report.server.node === 'undefined/undefined', 'the server page can reach the app');
    check(!connectWin, 'the connect window stayed open');
  }
  return report;
}

function smoke() {
  const timer = setTimeout(() => {
    console.log('SMOKE FAIL timed out after ' + SMOKE_TIMEOUT_MS + ' ms');
    app.exit(1);
  }, SMOKE_TIMEOUT_MS);
  runSmoke().then((report) => {
    clearTimeout(timer);
    console.log('SMOKE OK ' + JSON.stringify(report));
    app.exit(0);
  }, (e) => {
    clearTimeout(timer);
    console.log('SMOKE FAIL ' + e.message);
    app.exit(1);
  });
}

// ---- app life cycle

function start() {
  if (config.current) openServer(config.current);
  else openConnectWindow();
}

function main() {
  if (!QUIET && !app.requestSingleInstanceLock()) {
    app.quit();
    return;
  }
  app.on('second-instance', () => {
    const win = anyServerWindow() || connectWin;
    if (!win) return start();
    if (win.isMinimized()) win.restore();
    win.focus();
  });

  // Certificate problems are never waved through, for pages or for the address check.
  app.on('certificate-error', (event, contents, url, error, certificate, callback) => {
    event.preventDefault();
    callback(false);
  });
  app.on('web-contents-created', (event, contents) => {
    contents.on('will-attach-webview', (attachEvent) => attachEvent.preventDefault());
  });
  // Quit only after every session's cookies are on disk.
  let flushed = false;
  app.on('before-quit', (event) => {
    if (flushed) return;
    event.preventDefault();
    const stores = config.servers.map((s) => session.fromPartition(core.partitionFor(s.url)).cookies.flushStore());
    Promise.all(stores).catch(() => {}).then(() => {
      flushed = true;
      app.quit();
    });
  });
  app.on('window-all-closed', () => {
    // macOS apps stay in the Dock without windows; the e2e run ends by closing them.
    if ((!IS_MAC || AUTOMATION_DIR) && !ARGS.smoke && !switching) app.quit();
  });
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0 && !ARGS.smoke) start();
  });

  app.whenReady().then(() => {
    loadConfig();
    registerBridge();
    app.setAboutPanelOptions({
      applicationName: 'Fathom', applicationVersion: app.getVersion(), version: 'Electron ' + process.versions.electron,
      copyright: 'Desktop client for a Fathom server. MIT License.', website: 'https://github.com/' + REPOSITORY,
    });
    buildMenu();
    if (ARGS.smoke) {
      smoke();
      return;
    }
    start();
    startUpdates();
  });
}

main();
