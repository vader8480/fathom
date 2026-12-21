# Fathom: notes for coding agents

Fathom is an AVL (audio, video, lighting) documentation web app: a stdlib-only
Python WSGI server (`fathom/server.py`) plus a no-build ES-module frontend in
`fathom/static/`. The full contract is `docs/SPEC.md`; the module map is in
`README.md` under *Development*.

## Conventions

- **No runtime dependencies.** `pyproject.toml` has `dependencies = []`; only
  `gunicorn` (serve) and `pytest` (dev) are optional. Keep Python 3.9 syntax.
- **Frontend is ES2018** (Safari 15+): no `?.`, `??`, class fields, etc.
  `tests/js/syntax.test.mjs` enforces it. No bundler; files are served as-is.
- **Routes** are registered with `@route(method, regex, role=...)` in
  `server.py`. A new route must also be listed in `SPEC_ROLES` in
  `tests/test_security.py` (and get a `PARAM_HINTS` entry for new path
  parameters), or the route/role and OpenAPI tests fail.
- Engine modules are imported lazily inside handlers; follow that pattern.
- All data lives under `FATHOM_DATA` (default `~/.fathom`; `/data` in Docker).
  Writes are atomic and per-project locked (`project.project_lock`).
 `DELETE /api/v2/projects/<n>` moves a project to `<data>/trash/` (30-day
 retention; `fathom trash list|restore|purge`); `?purge=1` deletes for good.
 Devices get an 8-char `short_code` on save (`/c/<code>` resolves it).
 A project with `access.json` is **members only** (SPEC §3.29b FR-ACC):
 non-admins without a per-project override get role `none` (404, absent
 from listings). Check visibility with `req.can_see(name)` /
 `req.role_for(name)`, never the global role; a new cross-project listing
 must filter with `can_see`.
- **Container and Helm chart.** The `Dockerfile` image runs as uid/gid 10001
  and the chart mounts its root filesystem read-only, so the server may only
  write under `FATHOM_DATA` and the temp dir. The chart is
  `deploy/helm/fathom` (one replica, `Recreate`, data on a PVC; its
  `README.md` is the operator guide). `Chart.yaml` `version` and `appVersion`
  equal `fathom.__version__`, and so does `desktop/package.json` `version`:
  bump all four together (`tests/test_helm_chart.py`,
  `tests/test_desktop_client.py` and the publish and desktop workflows check
  it). A new
  `FATHOM_*` variable that carries a credential also goes into
  `fathom.secretVariables` in the chart's `templates/_helpers.tpl`.
- **Desktop client (macOS).** `desktop/` is an Electron shell around a
  running server (client only; no server, no data): `src/main.js` (main
  process), `src/core.js` (pure, tested by `tests/js/desktop-core.test.mjs`),
  the local connect / "can't reach" screens `src/connect.*` with
  `src/preload.js`, `electron-builder.config.js`, `build/` (icon,
  entitlements); `desktop/README.md` is the user and build guide. Electron
  and electron-builder are its only dependencies, pinned exactly. Server
  pages get no preload and no Node (`contextIsolation`, `sandbox`), stay
  fenced to the saved server's origin, and may only write to the clipboard;
  certificate errors are never bypassed. It is main-process CommonJS and
  `.mjs` scripts on current Node, outside the ES2018 check, the Python
  package, the image and the chart. `desktop/package.json` `version` equals
  `fathom.__version__` (then `npm install --package-lock-only` in
  `desktop/`); `tests/test_desktop_client.py` checks it.

## Frontend conventions

The contract is `docs/SPEC.md` §6.4 (shell, router, ctx), §6.13 (shared
components) and §6.14 (storage keys).

- **Shared components** live in `fathom/static/js/`, each a DOM module plus a
  pure `*-core.js` that imports in Node: `router-core.js`, `explorer.js`,
 `entity-header.js` (+ `entity-core.js`), `datatable.js`, `drawer.js`,
 `search.js`, `home.js` (its Projects gallery is `home-gallery.js`: folders,
 Move to, Make private, Who has access, Undo / Redo, trash; card menu items
 go through `cardMenu(…, extra)`; an undoable action is a data entry for
 `home-gallery-core` `steps` / `checkOps`), `feedback.js`, `wizard.js`; CSS in
  `fathom/static/css/<name>.css` with its prefix (`ex-`, `eh-`, `dt-`, `dr-`,
  `sr-`, `hm-`, `fb-`, `wz-`); a harness in `fathom/static/dev/<name>.html`.
  Build views from them; do not re-implement a list, drawer or state.
- **Rack components** (SPEC §4.4.7, §6.7–6.7.3, §6.13.11): `rack-core.js`
  (placement, items, shelves, totals, ops; pure), `rack-elevation.js` (the
  drawn racks, `rk-` in `rack.css`; the landing and the rack page build on
  `createElevation`, and the library drops in through `beginExternalDrag` /
  `onExternalDrop`), `rack.js` (the racks landing, `rkt-` in
  `rack-toolbar.css`), `page-rack.js` (the rack page, `rp-` in
  `page-rack.css`), `rack-display.js` (+
  `rack-display-core.js`: block colours, images, annotations, template info),
  `rack-palette.js` (+ `rack-palette-core.js`, `rpal-`, harness
  `dev/rack-palette.html`) and `rack-export.js` (+ `rack-export-core.js`,
  `rx-`, harness `dev/rack-export.html`). Rack rules mirror `fathom/racks.py`
  and are pinned for both languages by `tests/fixtures/rack_contract.json`.
  UI suites: `test_ui_rk` (the original elevation contract), `test_ui_rk_elev`
  (elevation), `test_ui_rk_landing` (landing), `test_ui_rk_page` (rack page),
  `test_ui_rk_regress` (cross-app regressions), `test_ui_rack_palette`,
  `test_ui_rack_export`.
- **Photo import** (SPEC FR-INV-14..16, §5.10.2, §6.7.4): `fathom/photo_import.py`
 plus `photo-import.js` / `photo-import-core.js` (`pi-`). Opt-in per server
 (`llm.json` `photo_import`), consent bound to the destination, images never
 stored; quantities use `device.count` (serialised units separate). Unit
 rules are pinned for both languages by `tests/fixtures/photo_import_contract.json`;
 tests mock `fathom.llm.http.post_json` (`test_photo_import`,
 `test_ui_photo_import`), never a live provider.
- **Equipment shelf** (SPEC FR-SHELF, §4.14, §5.19, §6.17): `fathom/shelf.py`
 stores the org-wide inventory in `<data>/inventory/shelf.json` (take
 `shelf.lock()` before any project lock) and computes allocations live from
 devices with `inventory.item` (`count`, absent = 1; draft projects and
 retired devices never count). Never return a name, title, device or room
 of a project the caller cannot see; fold it into `hidden`. It is also the
 asset source of truth (FR-SHELF-09..13): categories, typed `specs` and
 lifecycles live in `fathom/asset_types.py` (served to the form by
 `GET /api/v2/shelf`), check-out / check-in in `shelf.checkout` / `checkin`,
 and every shelf write appends to `<data>/inventory/events.jsonl`
 (`shelf.log_event`, under the shelf lock; history redacts hidden projects).
 Visibility comes
 only from the `role_for` callable the server passes (`req.role_for`) at
 the viewer threshold; the module does not call `effective_role`. Frontend:
 `shelf.js` (+ `shelf-core.js`, `shelf-place.js`, `shf-` in `shelf.css`);
 UI suite `test_ui_shelf`, API suite `test_shelf`.
- **Asset inventory page** (SPEC FR-AIM-81, §6.18): `/assets` serves
 `assets.html`, a standalone page (no project or shell store) built from
 `assets-app.js` + `assets-core.js` (`as-` in `assets.css`); its asset
 list is a `remote` DataTable over `GET /api/v2/shelf/items`. Controls
 follow `inventory_caps` from `GET /api/v2/shelf/dashboard`; accounts with
 global role `none` land here. UI suite `test_ui_assets`. Documents and
 photos on assets, people and models live in `fathom/inventory_files.py`
 (`<data>/inventory/files/`, index `files.json`; API suite
 `test_inventory_files`); invoices and receipts need `financial`. Stock
 (FR-AIM-40..45) is `fathom/stock.py`: `stock.json` plus the append-only
 `stock-ledger.jsonl`; levels are always the ledger replayed (never
 store or edit them) and fixes are reversing lines. UI in
 `assets-stock.js`; API suite `test_stock`.
 Maintenance (FR-AIM-46, 50, 52) is `fathom/maintenance.py`:
 append-only `maintenance.jsonl` (corrections `supersedes`, voids
 `void: true`; never rewrite a line); a lamp change issues the linked
 lamp through `stock.record` (ledger `ref.maintenance`) inside the same
 lock. UI in `assets-maint.js`; suites `test_maintenance`,
 `test_ui_assets_maint`.
 Kits (FR-AIM-20..23) are `fathom/kits.py`: `kit_contents` / `kit` are
 read-only to the item routes and change only through
 `kits.set_contents`; check-out / check-in of a kit cascade through the
 `cascade` callback of `shelf.checkout` / `checkin` (same lock, one
 save), and `shelf.kit_follow` keeps children with their kit on moves and
 archives. UI in `assets-kits.js` (return checklist `#as-kit-ret` is a
 D9 exemption); suites `test_kits`, `test_ui_assets_kits`.
 Audits (FR-AIM-60..63) are `fathom/audits.py`: one JSON file per session
 under `<data>/inventory/audits/`; `expected` is a snapshot taken at the
 start, and completion writes the `audited` stamp (read-only to item
 routes), moves and missing marks in one shelf save. UI in
 `assets-audit.js` (the camera reader is `assets-scan.cameraReader`);
 suites `test_audits`, `test_ui_assets_audit`.
 Contracts and licences (FR-AIM-70..72) are `fathom/contracts.py`
 (`<data>/inventory/contracts.json`, `ct-` / `li-` ids); `cost` and
 `renewal_cost` are financial, and a licence `key` is dropped without
 `edit` and never logged (`key_changed`). UI in `assets-contracts.js`;
 suites `test_contracts`, `test_ui_assets_contracts`.
 Rack locations (FR-AIM-11..13) are `fathom/inventory_racks.py` (pure
 rules; `shelf` calls `check_item` on every item write and
 `check_locations` on location writes). Its `fit` mirrors
 `assets-core.rackFit` (`rack-core.fits` on half-depth placements), pinned
 by `tests/fixtures/inventory_rack_contract.json`. UI in
 `assets-locations.js`; suites `test_inventory_racks`,
 `test_ui_assets_locations`.
 Check-out (FR-AIM-30..33) takes a `person` id or `"me"`; overdue is
 always `shelf.overdue_before()` (today less `overdue_grace_days`), never
 a bare `due < today`. API suite `test_checkout`.
 Labels and scan (FR-AIM-90, 91): `fathom/pdf.py` (stdlib PDF writer),
 `fathom/code128.py` and `fathom/asset_labels.py` (presets, drawing,
 `resolve` for `/t/<code>` and `GET /api/v2/shelf/resolve`); UI in
 `assets-scan.js`. `test_asset_labels` decodes every preset with `zbarimg`
 when it and `pdftoppm` are installed (`apt install zbar-tools`). Only
 `assets-scan.js` may use the camera (`tests/js/desktop-core.test.mjs`).
 Import and export (FR-AIM-82, 83): `fathom/inventory_io.py` (field
 tables, name lookups, preview / apply over an upload kept 24 h in
 `<data>/inventory/.imports/`) and `fathom/xlsx.py` (stdlib XLSX writer);
 UI in `assets-io.js`. Preview and apply share one code path, so keep row
 validation in the module's `_run_*` functions, never in the route. A new
 asset or stock field also gets an `ASSET_FIELDS` / `STOCK_FIELDS` entry.
 API suite `test_inventory_io`.
 Catalog admin (`#as-cat-dlg`, body from `assets-core.categoryBody`) and
 *From a model* in New asset live in `assets-app.js`. Demo data:
 `fathom/inventory_seed.py` (`fathom inventory seed --demo`, empty
 inventory only; `test_inventory_seed`). `test_ui_aim_acceptance` walks the
 nine Phase 1 acceptance criteria on the seed and `test_ui_aim_phase2` the
 seven Phase 2 ones (kits, audit, lamp change, expiry tiles and digest via
 the SMTP sink, rack overlap, MFA, OIDC via the fake IdP); keep them
 passing when a dialog id, flow or seed record changes. The operator guide is `docs/inventory-admin.md`.
- **Documentation import** (SPEC FR-IMP-14..18, §5.10.3, §6.7.5):
 `fathom/doc_import.py` plus `doc-import.js` / `doc-import-core.js` (`di-`),
 entry `#imp-doc` in Imports. Local reading (XLSX, CSV, text, PDF text via
 `pdftotext`) needs no model; the Helper is opt-in (`llm.json` `doc_import`).
 Each Helper send needs its own consent naming the destination and the exact
 scope (`scope_of` / `scopeOf`, fixture `tests/fixtures/doc_import_scope.json`)
 with a single-use nonce: one request, no retry, counted against the cap.
 Shared helpers: `fathom/llm/images.py` and `image-consent.js` /
 `image-consent-core.js`. `.vwx` is refused with the export path. Tests:
 `test_doc_import`, `test_ui_doc_import`, `tests/js/doc-import-core.test.mjs`.
- **Model lookup** (SPEC FR-LIB-11, §4.5.2, §5.10.4, §6.13.13):
 `fathom/model_lookup.py` plus `model-lookup.js` / `model-lookup-core.js`
 (`ml-`), entries `#shf-f-lookup` (shelf item form) and `#pick-lookup`
 (catalog picker). Editors, whenever a language model is configured; one
 request per press carrying only the typed manufacturer, model and note. The
 reply is untrusted: `normalize` coerces it to the template schema
 (`library.validate_template`, which also checks `category`, `specs`,
 `ai_suggested`) and the save route stamps `ai_suggested` and the
 `ai-suggested` tag. Never take a provider, base URL, model or key from a
 request; `llm.http` blocks metadata / link-local hosts and redirects. Id
 slug and form shape: `tests/fixtures/model_lookup_contract.json`. Tests:
 `test_model_lookup`, `test_ui_model_lookup`,
 `tests/js/model-lookup-core.test.mjs`.
- **Email notifications** (SPEC FR-AIM-110..113, §4.26, §5.30): `fathom/notify.py`
 sends with `smtplib` through `FATHOM_SMTP_*` (no host = off; `FATHOM_SMTP_PASSWORD`
 is in the chart's `fathom.secretVariables`). `notify.send` never raises and logs
 every attempt to `<data>/inventory/outbox.jsonl` without bodies or secrets; no email
 carries a financial field or licence key. The digest runs once a day under an
 `fcntl` lock with its state in `inventory/notify.json`; the scheduler thread starts
 from the first request (`FATHOM_NOTIFY_SCHEDULER=0` keeps it off). Frontend:
 `notify-core.js` (pure), `notify-prefs.js` (`nt-` in `app.css`), `assets-notify.js`.
 Tests use the localhost SMTP sink `tests/_smtp_sink.py` (`test_notify`,
 `test_ui_assets_notify`), never a real relay.
- **Two-step sign-in** (SPEC FR-USER-20..24, §4.27, §5.31, §6.19): `fathom/mfa.py`
 (RFC 6238 in the stdlib, recovery codes hashed, login tickets signed with a key derived
 from the session secret) and `users.mfa_record` / `update_mfa`. Required roles come from
 `settings.mfa.required_roles`; until such an account enrols, the dispatcher answers 403
 `mfa_enrol_required` (pages redirect to `/login?enrol=1`). `FATHOM_AUTH` accounts are
 exempt; `fathom user mfa-reset` is the admin recovery. `tests/_helpers.py` and
 `tests/_ui.py` set `FATHOM_MFA_REQUIRED=0` so suites can sign in as admins with Basic
 auth; `test_mfa` and `test_ui_mfa` turn it back on. Frontend: `mfa-core.js` (pure),
 `mfa-enrol.js` (`mfa-` in `app.css`).
- **OIDC sign-in** (SPEC FR-USER-25..29, §4.28, §5.32, §6.20): `fathom/oidc.py` (code
 flow + PKCE, discovery / JWKS over https with a cache, RS256 verified in the stdlib) and
 `users.link_oidc` / `unlink_oidc`; routes `/auth/oidc/login` and `/auth/oidc/callback`.
 Accounts are only linked, never created; an OIDC session (`auth_method: "oidc"`) skips
 the local MFA gate. Tests use the local fake provider `tests/_fake_idp.py` (fixed test
 RSA key; `test_oidc`, `test_ui_oidc`), never a real tenant; call `oidc.clear_cache()`.
- **DOM helpers:** `h(tag, attrs, children)`, `esc(s)` and `on(target, type,
  fn)` → `off()` from `dom.js`.
- **Routes:** `#/<project>/<room>/<view>[/<seg4>[/<seg5>[/<seg6>]]][?<query>]`,
  segments named per view by `router-core.VIEW_SHAPES` (e.g.
  `devices/<id>/<tab>/<sub>`); view, id or tab changes push, selection and
  table state replace; write with `ctx.navigateRoute` / `ctx.setParams`.
- **Storage keys** start with `fathom.ui.` (table in SPEC §6.14).
- **Breakpoints:** `layoutFor(width)` → sm < 700, md 700–1099, lg ≥ 1100;
  44 px targets under `(pointer: coarse)`.
- **Every list uses `datatable.js`** (`createTable`, `openTableDialog`).
  Exempt (D9): patch-table blocks, the label sheet, SOP Markdown tables,
  inspector editor grids, the documentation-import selection grids, the
  inventory import mapping grid `#as-imp-map`, the picklist editor
  `#as-pick-values`, the kit return checklist `#as-kit-ret`, picker
 dialogs (including the rack palette list and the device swap port mapping),
  the search list, explorer lists,
  the drag lists `#rk-unracked` / `#fp-unplaced`, the JSON view and viewer
  pages.
- **UI tests** (`tests/test_ui_*.py`) drive headless Chrome through
  `tests/_ui.py` (`UiCase`, `open(path, size)` with sizes `d`/`t`/`m`,
  `click`, `press`, `wait_for`, `intercept`, `shot`); they skip without
  Chrome. Set `FATHOM_UI_SHOTS=<dir>` to save screenshots. To hold a request
  open (loading states), copy the `Hold` helper from
  `tests/test_ui_states_shell.py`.

## CI

`.github/workflows/ci.yml` runs on every pull request and on pushes to
`main` (Ubuntu, Python 3.12, Node LTS, Google Chrome stable as
`FATHOM_CHROME`). The unittest suite runs in five parallel `Test shard`
jobs, split by `.github/scripts/ci_shards.py`: `core` (every
`tests/test*.py` that is not `test_ui_*`, then
`node --test tests/js/*.test.mjs` and `fathom selftest`) and `ui-1`..`ui-4`
(the `test_ui_*` suites, balanced by the per-module seconds in
`UI_SECONDS`; a suite missing there counts as 30 s). End to end, a run
takes about as long as its slowest shard, not the sum of all five. Each
shard records the modules it ran; the aggregate **`Tests`** job (the single
gating check that Approve PR, Auto-merge and branch protection depend on)
fails unless every shard passed and every test module ran in exactly one
shard. `tests/test_ci_shards.py` keeps the `matrix.shard` list equal to
`shard_names()`. If you add a shard, change `UI_SHARDS` and the matrix
together, and refresh `UI_SECONDS` when the shards drift apart. When one
shard fails, use "Re-run failed jobs". Logs are uploaded per shard as
`test-logs-<shard>-…` when a step fails. Each shard installs
`.[serve,discovery]` when the `discovery` extra exists in `pyproject.toml`,
else `.[serve]`.

- **Approve PR** posts an approving review from `github-actions[bot]` on
  same-repo PRs once tests pass (skipped if one is already there). Needs
  Settings → Actions → General → Workflow permissions → "Allow GitHub Actions
  to create and approve pull requests".
- **Auto-merge worker PR** squash-merges non-draft PRs from `cursor/*`
  branches into `main` (deleting the branch) after the approval; stacked
  PRs whose base is another branch are left alone. It is on by default;
  switch it off with the repository variable `AUTO_MERGE_WORKER_PRS=false`
  (Settings → Secrets and variables → Actions → Variables). It uses
  GitHub-native auto-merge when "Allow auto-merge" (Settings → General →
  Pull Requests) and required status checks on the base branch exist, and
  merges directly otherwise. Merges made by the workflow token do not start
  a `push` run on `main`; the PR run is the record.
- A PR only gets a run once the workflow file is in its base branch (GitHub
  reads workflows from the PR merge commit); push a commit or close/reopen
  an older PR to start its first run.
- **Publish** (`.github/workflows/publish.yml`) builds the multi-arch image
  (`linux/amd64`, `linux/arm64`, `linux/arm/v7`) and pushes
  `ghcr.io/vader8480/fathom` as `main` + `sha-<short sha>` from `main`, and
  as `X.Y.Z`, `X.Y`, `latest` from a `vX.Y.Z` tag, which also pushes the
  chart to `oci://ghcr.io/vader8480/charts`. The tag must equal
  `v` + `fathom.__version__`. Because workflow-token merges start no `push`
  run, it also runs after every green pull-request CI run (`workflow_run`)
  and publishes `main` when the image for its head commit is missing; it
  adds no check to pull requests. `workflow_run` jobs get a read-only
  Actions cache, so those builds only read the BuildKit `gha` cache; push,
  tag and dispatch runs write it with `ignore-error=true`. Anonymous pulls
  from the runners get throttled (Docker Hub and `mirror.gcr.io` alike), so
  each image-job pull (binfmt, BuildKit, the Python base) retries once from
  another source; the base comes from `public.ecr.aws` unless the optional
  `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` secrets exist, which log in to
  Docker Hub first (`tests/test_publish_workflow.py` pins both). The `core` test shard
  covers the chart through `tests/test_helm_chart.py` with the runner's
  preinstalled `helm`.
- **Desktop** (`.github/workflows/desktop.yml`) builds the macOS app on a
  macOS runner for `vX.Y.Z` tags and manual runs (`workflow_dispatch`) only;
  it adds no check to pull requests. It builds the universal `.dmg` and
  `.zip`, checks the bundle, starts the packaged app with `--smoke` against a
  server on the runner, runs `desktop/scripts/e2e-smoke.mjs`, and uploads the
  `fathom-desktop-mac-<version>` artifact; a tag run also attaches the files
  to the GitHub Release. The app is signed and notarized only when the
  secrets `CSC_LINK`, `CSC_KEY_PASSWORD`, `APPLE_ID`,
  `APPLE_APP_SPECIFIC_PASSWORD` and `APPLE_TEAM_ID` exist; without them it
  is ad-hoc signed (first launch needs "Open Anyway").

## Application server

`ccc-apps01` (`10.6.9.239`) is the application server. The checkout is
`/home/cccadmin/Code/fathom` for user `cccadmin`, data is
`/home/cccadmin/.fathom`, and `fathom.service` is enabled and listens on
`http://10.6.9.239:8080`. Connect with SSH host `ccc-apps01`
(`HostName 10.6.9.239`, `User cccadmin`). Key login is already in place;
do not recreate the account, `.venv`, packages, or sample data on this host.
Open that checkout in Cursor with Remote-SSH. Restart `fathom.service` after
Python changes (`sudo systemctl restart fathom.service`); static JS/CSS
changes need only a browser reload. Port 8080 is taken by that service, so
do not start a second `fathom serve` on it.

## Cursor Cloud specific instructions

These steps apply to a Cursor-hosted cloud VM, not to a session already on
`ccc-apps01`. The environment (`.cursor/environment.json`) creates `.venv`
with `pip install -e '.[dev,serve]'`, installs `poppler-utils`, and seeds a
`campus` sample project in `~/.fathom`.

- **Dev server:** `start` (`.cursor/start.sh`) runs it on boot in the
 `fathom-server` tmux session at <http://localhost:8080> with login off
 (everyone is admin); log in `/tmp/fathom-server.log`, boot output in
 `/tmp/cursor/start-user/start-user.log`. After changing Python files,
 `tmux kill-session -t fathom-server && bash .cursor/start.sh`; JS/CSS
 changes need only a reload. The editor UI is at `/` (there is no `/ui`).
- **Backend tests:**
  `FATHOM_CHROME=/usr/bin/google-chrome-stable .venv/bin/python -m unittest discover -s tests -q`
  (1769 tests, about 31 min, most of it the `test_ui_*.py` Chrome suites; all
  pass with 9 skips when the `discovery` extra is installed, as in CI: the
  six `fits` cases of `test_rack_contract` (fit checks are JS only), the
  catalog regeneration check in `test_rack_catalog` (needs a
  Rackula checkout in `/tmp/rackula`), the report PDF render in
  `test_exports` (set `FATHOM_T1_CHROME=1`) and the kubeconform schema check
  in `test_helm_chart` (no `kubeconform` on the runner; the publish workflow
  runs it)). This
  VM installs only `.[dev,serve]`, so two discovery tests skip and
  `test_discovery.ActiveGuard.test_snmp_pacer_counts_and_pauses` errors (no
  `puresnmp`); `.venv/bin/pip install -e '.[dev,serve,discovery]'` matches
  CI. It has no `helm` either, so the seven render tests of
  `test_helm_chart` skip here (they fail instead of skipping on GitHub
  Actions); install Helm to run them. Without `FATHOM_CHROME`
  the headless-Chrome smoke suite picks up `/usr/local/bin/google-chrome`, a
  desktop wrapper that pins `--remote-debugging-port=9222`; its parallel runs
  then time out (~57 failures, 15 min). To leave out the `test_ui_*.py`
  suites run `-p 'test_[!u]*.py'` and `-p 'test_u[!i]*.py'` (keep
  `FATHOM_CHROME` set; `test_frontend_smoke.py` still uses Chrome). Single suite:
  `FATHOM_CHROME=/usr/bin/google-chrome-stable .venv/bin/python -m unittest discover -s tests -p test_backup.py -v`
  (not `python -m unittest tests.test_backup`: the `discovery` extra installs
  `x690`, whose stray top-level `tests` package shadows ours).
- **Frontend tests:** `node --test tests/js/*.test.mjs` (947 tests; pass the
  files, the bare directory form fails on recent Node).
- **End-to-end check:** `.venv/bin/fathom selftest`.
- **Desktop client:** not installed by the environment; `cd desktop && npm ci`
  (Node 22+, downloads Electron). Run it under a virtual display:
  `xvfb-run -a npx electron . --smoke --smoke-server=http://localhost:8080`
  prints one `SMOKE OK` line, and
  `xvfb-run -a -s "-screen 0 1600x1000x24" node desktop/scripts/e2e-smoke.mjs --shots <dir>`
  (from the repo root) drives the real app against a throwaway server. The
  `.dmg` only builds on macOS (the Desktop workflow).
- **Calling the API with curl:** mutating requests need `X-Fathom: 1`
  (CSRF guard), e.g.
  `curl -X POST -H 'Content-Type: application/json' -H 'X-Fathom: 1' -d '{}' localhost:8080/api/v2/backups`.
  Route list: <http://localhost:8080/api/docs>.
- **Testing with a login:** run a second server with its own data dir, e.g.
  `echo admin-password-1 | FATHOM_DATA=/tmp/fathom-auth .venv/bin/fathom user add admin --role admin --password-stdin`
  then `FATHOM_DATA=/tmp/fathom-auth .venv/bin/fathom serve --port 8081` and
  sign in at `/login` (or use HTTP basic auth with curl: `-u admin:admin-password-1`).
- Tests create throwaway data dirs (`tests/_helpers.py: temp_data_dir`);
  never point them at `~/.fathom`.
