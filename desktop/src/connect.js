'use strict';

// The local screens: "Connect to Fathom" and "Can't reach Fathom". Talks to the main process
// through window.fathomDesktop (preload.js); it has no other access.
(function () {
  const bridge = window.fathomDesktop;
  const $ = (id) => document.getElementById(id);
  const views = { connect: $('view-connect'), unreachable: $('view-unreachable') };
  let busy = false;
  let failed = '';

  function show(name) {
    for (const key of Object.keys(views)) views[key].hidden = key !== name;
    if (name === 'connect') $('address').focus();
    else $('retry-button').focus();
  }

  function setBusy(on) {
    busy = on;
    for (const el of document.querySelectorAll('button, input')) el.disabled = on;
  }

  function say(el, text, isError) {
    el.textContent = text || '';
    el.classList.toggle('err', Boolean(isError));
  }

  // Runs one bridge call with the controls locked; a successful connect closes this window.
  async function attempt(statusEl, waiting, call) {
    if (busy) return;
    setBusy(true);
    say(statusEl, waiting);
    let res;
    try {
      res = await call();
    } catch (e) {
      res = { ok: false, message: 'Something went wrong. Try again.' };
    }
    setBusy(false);
    if (res && res.ok) say(statusEl, 'Connected.');
    else say(statusEl, (res && res.message) || 'Could not connect.', true);
    return res;
  }

  function renderSaved(state) {
    const list = $('saved-list');
    list.textContent = '';
    for (const server of state.servers) {
      const name = document.createElement('span');
      name.className = 'name';
      name.title = server.url;
      name.textContent = server.label;
      if (server.version) {
        const version = document.createElement('small');
        version.textContent = 'Fathom ' + server.version;
        name.appendChild(version);
      }
      const open = document.createElement('button');
      open.type = 'button';
      open.textContent = 'Open';
      open.setAttribute('aria-label', 'Open ' + server.label);
      open.addEventListener('click', () => attempt($('connect-status'), 'Connecting to ' + server.label + '\u2026', () => bridge.open(server.url)));
      const forget = document.createElement('button');
      forget.type = 'button';
      forget.className = 'quiet';
      forget.textContent = 'Forget';
      forget.setAttribute('aria-label', 'Forget ' + server.label);
      forget.addEventListener('click', async () => {
        if (busy) return;
        render(await bridge.forget(server.url));
      });
      const item = document.createElement('li');
      item.append(name, open, forget);
      list.appendChild(item);
    }
    $('saved').hidden = state.servers.length === 0;
  }

  function render(state) {
    $('about').textContent = 'Fathom desktop ' + state.appVersion;
    renderSaved(state);
    if (state.mode === 'unreachable' && state.failure) {
      $('unreachable-server').textContent = state.failure.label;
      say($('unreachable-message'), state.failure.message, true);
      failed = state.failure.server;
      $('address').value = state.failure.suggest || state.failure.server;
      show('unreachable');
    } else {
      show('connect');
    }
  }

  $('connect-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const address = $('address').value;
    attempt($('connect-status'), 'Looking for Fathom\u2026', () => bridge.connect(address));
  });

  $('retry-button').addEventListener('click', () => {
    attempt($('retry-status'), 'Trying again\u2026', () => bridge.connect(failed));
  });

  $('change-button').addEventListener('click', () => {
    say($('connect-status'), '');
    show('connect');
    $('address').select();
  });

  bridge.state().then(render);
})();
