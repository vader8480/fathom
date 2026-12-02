# Fathom desktop (macOS)

`Fathom.app` is a window onto a Fathom server you already run. It bundles no
server and keeps no data of its own: everything stays on the server. The app
remembers which server to open, keeps you signed in between launches, and
adds the Mac pieces a browser tab lacks (its own Dock icon and windows, a
menu, Save dialogs for exports).

It is a universal app (Apple silicon and Intel) for macOS 13 or later, built
with Electron.

## Install

1. Get `Fathom-<version>-mac-universal.dmg`:
   - from the [latest release](https://github.com/vader8480/fathom/releases/latest), or
   - from a run of the **Desktop** workflow
     ([Actions → Desktop](https://github.com/vader8480/fathom/actions/workflows/desktop.yml)):
     open the run, scroll to **Artifacts**, download
     `fathom-desktop-mac-<version>` and unzip it. You need to be signed in to
     GitHub to download artifacts.
2. Open the `.dmg` and drag **Fathom** onto **Applications**.

### First launch of an unsigned build ("Open Anyway")

Until the project has an Apple Developer ID, the app is not signed by a
known developer, so macOS stops the first launch. This is needed once per
install:

1. Open **Fathom** from Applications. macOS says *"Fathom" Not Opened: Apple
   could not verify "Fathom" is free of malware*. Click **Done** (not Move to
   Trash).
2. Open **System Settings → Privacy & Security** and scroll down to
   **Security**. It says *"Fathom" was blocked to protect your Mac.* Click
   **Open Anyway**.
3. Confirm with **Open Anyway** again and your password or Touch ID.

From then on Fathom opens normally. On macOS 13 and 14 the shortcut is to
Control-click the app in Applications, choose **Open**, then **Open**.

The same thing from Terminal, if you prefer:

```bash
xattr -dr com.apple.quarantine /Applications/Fathom.app
```

A signed and notarized build (see [Signing](#signing-and-notarization)) opens
without any of this.

## First run

The app asks for the address of your Fathom server, for example
`http://10.6.9.239:8080`. You can leave out `http://`; a pasted page address
works too. The app checks that Fathom answers there (`GET /healthz`), saves
the address and opens it. If the server has logins, its normal sign-in page
appears. The next launch goes straight in.

If nothing answers, the screen says why (connection refused, name not found,
timed out, untrusted certificate, or "something answered but it is not
Fathom").

## Using it

| Menu | What |
| --- | --- |
| **Fathom → Change Server…** (⇧⌘O) | connect to another server; saved ones are listed with **Open** and **Forget** |
| **Fathom → Servers** | switch between saved servers |
| **Fathom → Check for Updates…** | see [Updates](#updates) |
| **File → New Window** (⌘N) | a second window on the same server |
| **File → Open in Browser** (⇧⌘B) | the current page in your default browser |
| **File → Print…** (⌘P) | the system print dialog |
| **View → Reload / Back / Forward / Home** | ⌘R, ⌘[, ⌘], ⇧⌘H |
| **View → Actual Size / Zoom In / Zoom Out** | ⌘0, ⌘+, ⌘- |

- **Only your server loads in the app.** Links to anything else (another
  site, a `mailto:`) open in your default browser or mail client. Pages of
  your server that open in a new tab in a browser (viewer pages, print
  views, QR sheets) open as app windows.
- **Exports** (PDF, CSV, ZIP, JSON) go through the normal Save dialog, which
  starts in Downloads and then remembers the last folder.
- **Right-click** gives Copy / Paste, Copy Link, Open Link in Browser, Save
  Image As and spelling suggestions.
- **Window size and position** are remembered.
- **Forget** removes a saved server and signs you out of it.

### When the server cannot be reached

Instead of an empty window the app shows *Can't reach Fathom* with the
reason, **Retry** and **Change Server**. That covers a server that is down,
a Mac that is off the network or VPN, and a gateway answering 502/503/504
for a stopped server.

A server reached over HTTPS (or on `localhost`) installs Fathom's own
offline copy, exactly as in a browser. With such a server the app still
opens while the server is away and Fathom itself tells you it is offline;
projects saved for offline use stay readable.

### What the app allows a page to do

Server pages run with no access to the Mac beyond what a browser tab has,
and less: the only permission granted is writing to the clipboard (the
**Copy link** buttons). Camera, microphone, location, notifications, USB,
serial and screen capture are refused; Fathom's pages use none of them.
Certificate errors are never bypassed: a server with an untrusted
certificate does not load. If you run your own certificate authority, add it
to the macOS keychain and trust it there.

### Where things are kept

`~/Library/Application Support/Fathom/`: `config.json` (saved server
addresses, window position, when updates were last checked) and one
`Partitions/fathom-…` folder per server with its cookies and cache. Deleting
the folder resets the app. No passwords are stored; the server's session
cookie is what keeps you signed in.

## Updates

- **Unsigned build:** once a day at most the app looks at the latest GitHub
  release. When a newer version exists it says so and offers the download
  page; replace the app in Applications with the new one. Nothing is
  installed automatically, and the check is a plain download of one small
  file from GitHub.
- **Signed and notarized build:** the app downloads the new version in the
  background and asks to restart.

## Development

Requirements: Node 22 or later. Building the `.dmg` needs macOS; running the
app and the tests works on Linux too.

```bash
cd desktop
npm ci
npm start                 # run the app from source
npm test                  # unit tests (the same file runs in the repo's node test step)
npm run e2e               # end-to-end: real app, throwaway Fathom server (Linux: prefix with xvfb-run -a)
npm run dist              # macOS only: dist/Fathom-<version>-mac-universal.dmg and .zip
```

| File | What |
| --- | --- |
| `src/main.js` | main process: windows, menu, the origin fence, permissions, downloads, the "can't reach" screen, updates, `--smoke` |
| `src/core.js` | pure logic: addresses, health check, fence rules, saved configuration, window bounds, versions, signing plan; runs in plain Node |
| `src/connect.html`, `connect.js`, `connect.css` | the local *Connect to Fathom* and *Can't reach Fathom* screens |
| `src/preload.js` | the four-call bridge for the connect screen; server pages get no preload |
| `electron-builder.config.js` | packaging; signing switches on from the environment |
| `build/` | `icon.icns` / `icon.png` (from `scripts/make-icon.mjs`) and the hardened-runtime entitlements |
| `scripts/e2e-smoke.mjs` | drives the real app over the DevTools protocol |
| `scripts/make-update-feed.mjs` | writes `fathom-desktop-mac.json`, the update file attached to a release |

Checks:

- `tests/js/desktop-core.test.mjs` covers `core.js` and pins the security
  settings in `main.js`; `tests/test_desktop_client.py` pins the version,
  the dependency list, the ignore files and the workflow triggers. Both run
  in CI on every pull request.
- `Fathom.app/Contents/MacOS/Fathom --smoke [--smoke-server=URL]` starts the
  packaged app without showing a window, checks the connect screen (and,
  with a server, that it connects and loads it), prints one `SMOKE OK {…}`
  line and exits 0. It uses a throwaway profile.
- `FATHOM_DESKTOP_AUTOMATION=<dir>` is honoured by an app run from source
  only (never a packaged one): downloads are saved under `<dir>/downloads`
  without a dialog and links that leave the app are written to
  `<dir>/external.log` instead of opened. `scripts/e2e-smoke.mjs` uses it.

### Version

`desktop/package.json` `version` equals `fathom.__version__`. Bump it
together with `fathom/__init__.py` and the Helm chart, then run
`npm install --package-lock-only` in `desktop/` so `package-lock.json`
follows. The tests fail when they differ.

### Building in GitHub Actions

`.github/workflows/desktop.yml` (**Desktop**) runs on a macOS runner:

- **By hand:** Actions → Desktop → Run workflow. The `.dmg`, the `.zip` and
  the update file are the `fathom-desktop-mac-<version>` artifact of the run.
- **On a `vX.Y.Z` tag:** the same build, then the three files are attached
  to the GitHub Release for the tag (created if it does not exist).

Every run checks that the app is a universal binary with a valid signature,
starts the packaged app with `--smoke` (natively, as Intel under Rosetta,
from the mounted `.dmg` and from the `.zip`) against a Fathom server started
on the runner, and runs the end-to-end script.

### Signing and notarization

Signing needs a paid Apple Developer account. Add these repository secrets
(Settings → Secrets and variables → Actions) and the next build is signed,
notarized and self-updating; nothing in the repository changes:

| Secret | Value |
| --- | --- |
| `CSC_LINK` | the *Developer ID Application* certificate with its private key, exported from Keychain Access as `.p12`, base64-encoded: `base64 -i DeveloperID.p12 \| pbcopy` |
| `CSC_KEY_PASSWORD` | the password set when exporting the `.p12` |
| `APPLE_ID` | the Apple ID of the developer account |
| `APPLE_APP_SPECIFIC_PASSWORD` | an app-specific password for that Apple ID (account.apple.com → Sign-In and Security) |
| `APPLE_TEAM_ID` | the ten-character team id (developer.apple.com → Membership) |

The certificate is created at developer.apple.com → Certificates → **+** →
*Developer ID Application*. With only the two `CSC_*` secrets the app is
signed but not notarized, which Gatekeeper still blocks; the run's summary
says which secrets are missing. On a Mac that already has the certificate
in its keychain, `FATHOM_DESKTOP_SIGN=1 npm run dist` signs locally.

The bundle id is `io.github.vader8480.fathom`
(`electron-builder.config.js`). Change it before the first signed release if
you want another; afterwards it should stay the same.
