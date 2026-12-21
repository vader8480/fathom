# Fathom 0.3 "AVL" — Product & Engineering Specification

Status: **approved for implementation** · Spec date: 2026-10-20 · Applies to repo `/Users/pallen/Code/Fathom` (package `fathom`, current version 0.2.0 → this release **0.3.0**).

This document is the single source of truth for six implementation workers (W1–W6), two test workers (T1, T2) and one QA worker. It must be read stand-alone. Where this spec and the existing code disagree, the spec wins, **except** for the compatibility guarantees in §2.3, which are absolute.

Conventions used throughout:

- **MUST / MUST NOT / SHOULD / MAY** have RFC 2119 meaning.
- Every functional requirement has an ID (`FR-<AREA>-<NN>`), a priority and a one-line acceptance criterion. **P0** = release blocker. **P1** = should ship; if it cannot, QA records it as a gap (not a failure of other units). **P2** = stretch; may slip to the roadmap without penalty.
- Paths are repo-relative. `fathom/…` is the Python package. "The data dir" is `$FATHOM_DATA` (default `~/.fathom`, `/data` in Docker).
- JSON examples are normative unless marked *illustrative*.
- "doc" = a v2 project document (a plain `dict` in Python, a plain object in JS). "Project" (capital P) = the existing v1 dataclass `fathom.model.Project`, which survives as the **flow-view model** used by the signal-flow map renderer.

## Table of contents

1. Vision & personas
2. Scope of this release · Out of scope / roadmap · Compatibility guarantees
3. Functional requirements
4. Data model v2 (schema, vocabulary, migration, storage)
5. API contract v2
6. Frontend module contracts
7. Work decomposition (units, file ownership, interfaces, integration order)
8. Quality gates
9. Acceptance checklist
10. Research notes (with citations)
- Appendix A — Vocabulary tables (kinds, media, disciplines, connectors)
- Appendix B — Canonical fixture `sunday-demo` (v2)
- Appendix C — QR reference vectors
- Appendix D — Floor-plan fixtures (Draw.io, DXF)
- Appendix E — Starter equipment library (55 templates)
- Appendix F — Checklist & lexicon formats with seed content
- Appendix G — Migration worked example (RRC Littleton excerpt)

---

## 1. Vision & personas

### 1.1 Vision

Fathom becomes a full **AVL (audio, video, lighting) documentation, troubleshooting and planning tool**: one living model of every venue, room, rack, device, port and cable, from which the team gets signal-flow maps, an interactive patch view, patch tables, floor plans with gear placed on them, rack elevations, cable schedules and labels, IP/DMX schedules, a bill of materials and a troubleshooting assistant that answers questions *about this system* — on a laptop, an iPad at FOH or a phone in the catwalk, online or (for reading) offline.

Design principles:

1. **One model, many views.** Every view (map, patch view, patch table, floor plan, racks, schedules) is a projection of the same doc; an edit anywhere updates everything ("Live — edits update the map").
2. **Imports never overwrite people.** Console/Dante/Waves/Eos/Videohub exports are re-parsed on every build into an *overlay*; manual data always wins (existing v0.2 rule, kept).
3. **Stdlib only, runs anywhere.** Pure Python 3.9+ standard library server, vanilla JS (no build, no CDN). Optional extras (gunicorn, poppler-utils, Chromium, an LLM endpoint) add capability but are never required.
4. **Honest about formats.** Where a format is closed (DWG) or needs a renderer we do not have (PDF in the browser), Fathom says so and offers the realistic path.
5. **Grounded help.** The assistant answers from the traced graph and curated checklists; an LLM, when configured, only rephrases and augments, and its text is labelled.

### 1.2 Personas

| Persona | Context | Top jobs | What "done" looks like for them |
| --- | --- | --- | --- |
| **Volunteer tech** ("Sam", Sunday service) | Phone or iPad, limited training, minutes before service | "Livestream has no audio — what do I check?"; find which port a mic is on; read the patch table | Opens the shared link on a phone, asks the assistant, gets the path and 3 numbered checks; sees port labels; works offline in the booth |
| **FOH engineer** ("Priya", touring/house engineer) | Laptop + iPad at FOH, Dante/Yamaha/Waves exports | Keep patch sheets current from console/Dante exports; re-patch quickly; print patch tables | Imports exports, drags wires in Patch view, prints a patch table and cable labels |
| **Integrator** ("Marco", AV contractor) | Desktop, designing and commissioning | Plan a system (planned vs installed), rack elevations, cable schedule with IDs, IP schedule, BOM with costs, as-built package | Builds a zip with viewer HTML, schedules CSVs, rack SVGs, labels, BOM; hands over QR-labelled gear |
| **Campus AVL director** ("Dana", multi-venue) | Desktop + iPad, several auditoriums, staff + volunteers | Multiple rooms, shared inventory/spares, roles, history/audit, find any device or IP fast | Switches rooms, sees spares across rooms, restores yesterday's revision, gives volunteers read-only access |

---

## 2. Scope of this release

### 2.1 In scope (0.3.0)

| Area | Summary | Owner(s) |
| --- | --- | --- |
| Data model v2 | Venues → rooms → systems; locations; racks; devices with explicit **ports**; **port-to-port cables** (+ bundles); networks/interfaces; DMX addressing; inventory & planning status; floor plans with markers; attachments; project-local templates; schema version 2 with automatic migration from v1 | W1 |
| Storage | Atomic writes, per-project lock, **revisions** with history (ops log + snapshots), restore, **entity-level optimistic concurrency** (ETag/If-Match + rebasing change ops) | W1 |
| Users & roles | admin / editor / viewer, session cookie login, PBKDF2-SHA256 passwords, CLI user admin, `FATHOM_AUTH` bootstrap, public read-only viewer, share links (P1) | W1 (+W2 CLI) |
| API v2 + OpenAPI | Full REST API under `/api/v2`, v1 endpoints kept, `/api/openapi.json`, static/PWA routes, hardening | W1 |
| AVL vocabulary | 35 device kinds, 43 media (audio, video, lighting, control, power), 7 disciplines with colors and key | W2 |
| Importers | Plugin registry; existing Yamaha/Dante/Waves; **new** ETC Eos (CSV/USITT ASCII/Lightwright text), Blackmagic Videohub (protocol dump), generic device/cable CSV (one-shot) | W2 |
| Equipment library | 55 starter templates (Appendix E; ≥ 48 required) + custom templates (global and per project) | W2 |
| Floor plans | Upload PNG/JPG/SVG/PDF/Draw.io/DXF; server converts Draw.io & DXF subsets to SVG, PDF → PNG via a local rasterizer when present; DWG explained | W2 (convert), W4 (UI) |
| Schedules & exports | Cable schedule + auto cable tags + printable label sheet; IP schedule; build package with per-room maps, CSVs, rack SVGs, floor-plan SVGs, BOM, device pages, **QR codes (stdlib encoder)** | W2, W6 |
| Patch view | Knox-style node editor: cards with port rows, port-to-port wires, drag, re-patch, rename inline, pan/zoom/pinch, undo/redo, keyboard, filters | W3 |
| Floor plan & rack UI | Place markers, calibrate scale, measure; rack elevations front/rear with drag-to-RU; schedules and inventory views | W4 |
| App shell | New SPA (hash routing, lazy views), inspector, patch table, search palette, assistant panel, admin views, login, mobile/iPad layout, PWA registration | W5 |
| Viewer upgrades | Per-room signal-flow maps, room index, device pages (QR target), read-only patch table page, tap-friendly tips, offline via service worker | W5 (+W1 SW) |
| Assistant & tracing | Port-level tracing incl. device internal routing and overlay routes; deterministic troubleshooting assistant with checklists and "Update the map?" suggestions; optional OpenAI-compatible LLM bridge | W6 |
| Analysis | Search index, rack occupancy/collisions + rack SVG, DMX schedule/conflicts (W6); BOM and inventory schedule (W2) | W6, W2 |
| Tests & QA | Backend unittest suites, Node unit tests for pure JS cores, headless-Chrome smoke test, QA report | T1, T2, QA |

### 2.2 Out of scope / roadmap

These are deliberately **not** in 0.3.0. Workers MUST NOT start them; the data model leaves room for them.

| Item | Why not now | Prerequisite / note |
| --- | --- | --- |
| Native DWG parsing | DWG is a closed, version-fragmented binary format; no reliable pure-Python reader exists. 0.3 asks for DXF/PDF/SVG and optionally shells out to ODA File Converter (FR-PLAN-07) | ODA licensing; could be a plugin |
| In-browser PDF rendering | Needs pdf.js (third-party JS, forbidden). PDF is rasterized server-side when a rasterizer exists | — |
| Real-time co-editing (live cursors, CRDT/OT, websockets) | WSGI + stdlib has no websocket server; entity-level merge (FR-HIST-05) covers the common case | Could use SSE polling later |
| Webhooks / notifications (Slack, Teams, email) | Needs delivery/retry/secret management; low demand vs. scope | Event names reserved: `project.saved`, `build.created` |
| Live device **monitoring** and active probing (Videohub TCP 9990 live, sACN monitor, SNMP walks, Q-SYS QRC, scheduled scans) | Security review of anything that talks to devices; long-running workers | Passive, on-demand discovery (UniFi controller, mDNS / Dante, LLDP / CDP, ARP) ships as the Discovery view, §3.25a / §5.7.5; import-from-dump paths stay for the rest |
| MVR/GDTF import & export (lighting) | Valuable open standard (zip + XML) but W2 is at capacity; Eos/Lightwright text covers patch now | MVR `GeneralSceneDescription.xml` fixtures/addresses map cleanly onto `device.dmx` |
| ATEM settings XML import | Small, but W2 capacity; listed P2 in FR-IMP-09 and moves here if not delivered | `<Input id shortName longName externalPortType>` |
| Shure Wireless Workbench `.shw`, Dante Controller `.dcproj`, Q-SYS design import, Crestron/Control4/Savant as-built import | Undocumented or proprietary formats; need real sample files | Generic CSV import is the bridge |
| RF frequency coordination | Specialist domain; WWB does this | — |
| Rack heat budgets, side views, cable-path routing with length estimation on floor plans | Need reliable template data first | Rack weight and power totals against `max_load_kg` / `power_limit_w` now ship (FR-RACK-09, §4.4.7) |
| Photo thumbnails / image resizing | No stdlib image codec for JPEG; serve originals with `loading=lazy` | Optional Pillow plugin later |
| SSO (OIDC/SAML/LDAP), per-field audit UI, i18n, native apps | Scope | Users model allows `provider` later |
| LLM tool-calling that edits the model | Safety/grounding; 0.3 only proposes ops the user confirms | Suggestion op format reused |
| Label printer drivers (Brother/Brady), in-app QR scanning | Hardware/APIs vary | Printable sheets + QR SVGs now |
| DXF/Visio export of plans, `.vsdx` import | Scope | — |

### 2.3 Compatibility guarantees (absolute)

1. Every existing `project.json` / `.jsonc` / `.toml` / `.yaml` with `"fathom": 1`, `"signalflow": 1` or **no version key** MUST load, auto-migrate in memory (§4.6) and render. It is written as v2 only on the next save, and the first v2 write saves the original as `project.v1.json` beside it (never overwritten afterwards).
2. `fathom/samples/rrc-littleton/` stays a **v1** project (frozen; nobody edits `project.json` or its existing exports) and MUST still build: `python -m fathom demo`, `python -m fathom selftest`, and the frozen test file `tests/test_fathom.py` (12 tests, nobody edits it) MUST pass unchanged.
3. The flow map of a migrated v1 project MUST be **layout-identical** to v0.2: same card ids and boxes (x, y, w, h), same number of routed links (FR-MIG-03).
4. Existing CLI commands and flags keep working: `serve new import inspect build pdf trace patch validate list demo status selftest`.
5. Existing HTTP routes keep working with the same request/response shapes (§5.12 lists each and its mapping).
6. These public Python functions keep their v0.2 signatures and behavior on v1 `Project` objects: `fathom.model.{Project,Node,Link,Group,Column,Options,Meta,ImportSpec,project_from_dict,validate,slug,norm_name,KINDS,MEDIA,BRANDS,DEFAULT_COLUMNS}`, `fathom.project.{load_project,save_project,new_project,list_projects,load_dict,find_project_file,resolve_project,data_root,projects_root,builds_root,SAMPLES_DIR,STATIC_DIR,blank_project_dict,list_builds,new_build_dir}`, `fathom.merge.apply_imports`, `fathom.layout.compute_layout`, `fathom.render_html.render_html(project, layout)`, `fathom.render_svg.render_svg(project, layout)`, `fathom.patch.{build_patch_sheet,patch_sheet_csv}`, `fathom.trace.{build_graph,find_paths,downstream,upstream,resolve_node,describe_path,graph_json}`, `fathom.parsers.{detect_kind,parse_any,parse_yamaha,parse_dante,parse_waves,KINDS}`, `fathom.parsers.yamaha.{parse_port,parse_channel_label,categorize}`, `fathom.export.{build,write_build,render_project,find_chrome,html_to_pdf,html_to_png}`, `fathom.selftest.run_selftest`.
7. The WSGI entry point stays `fathom.server:app`; the Docker image keeps `gunicorn … fathom.server:app`, port 8080, volume `/data`, `/healthz`.
8. With **no** `FATHOM_AUTH` and no users file, the app behaves as today: no login, everyone has full access (single-user local tool).
9. Python 3.9 compatibility: no `match`, no `X | Y` type unions evaluated at runtime, no parenthesized context managers, no backslashes or same-quote nesting inside f-string expressions, no top-level `import tomllib` (keep it lazy as today), no `zip(strict=)`, no `itertools.pairwise`, no `int.bit_count`, no `isinstance(x, A | B)`. (3.9 APIs such as `str.removeprefix`, `Path.is_relative_to`, `dict | dict` are allowed.) Every module keeps `from __future__ import annotations`. JavaScript is limited to **ES2018 syntax** (no `?.`, `??`, class fields, `#private`, static blocks, top-level `await`, numeric separators, `||=`), and must run in Safari 15+ and current Chrome.

---

## 3. Functional requirements

Format: `ID · Priority · Requirement — **AC:** acceptance criterion · Owner`. "Fixture" means `sunday-demo` (Appendix B, committed as `fathom/static/dev/fixture-v2.json`); "RRC" means `fathom/samples/rrc-littleton`; "campus-demo" means the new v2 sample `fathom/samples/campus-demo` (§7.3, W2).

### 3.1 FR-ROOM — Venues, rooms, systems, locations, shared inventory

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-ROOM-01 | P0 | The doc holds `venues[]`, `rooms[]` (each with a `venue`), `systems[]` (room + discipline) and `locations[]` (§4.3). | `validate_doc(fixture)` returns no errors; an op adding a room is returned by the next GET. | W1 |
| FR-ROOM-02 | P0 | Every device has `room`; `""` means shared inventory / unassigned (spares, storage). | `filterDevices(fixture, {room: ""})` returns exactly `spare-ulxd4d`. | W1, W5 |
| FR-ROOM-03 | P0 | Room picker in the top bar (venue › room, plus "All rooms" for inventory/schedules); room-scoped views (map, patch, table, plan, racks) follow it; the URL carries the room. | Switching room changes the hash to `#/<project>/<room>/<view>` and the patch view shows only that room's devices plus external ghosts. | W5 |
| FR-ROOM-04 | P0 | CRUD for venues and rooms (name, code ≤ 8 chars, kind, venue, order) in Settings › Venues & rooms; systems and locations in the Rooms section (Rooms › Systems, Rooms › Locations, §6.4). The device inspector's Room, System and Location pickers link to where those are made and create a system or location inline (§6.8). | Creating room "Chapel" in the UI shows it in the picker after reload; *New location…* in a device's inspector adds the location and assigns it in one change. | W5 |
| FR-ROOM-05 | P0 | Moving a device to another room keeps its cables; cross-room cables appear as external ghost cards/stubs in the other room's views. | After moving `atem-mini` to a new room, the main room patch view shows a ghost "ATEM Mini (Room X)" card with its 4 cables. | W5, W3 |
| FR-ROOM-06 | P1 | Locations (booth, stage, rack room, storage, catwalk) per venue/room; `device.location`; racks reference a location. | Inventory view groups by location. | W4 |
| FR-ROOM-07 | P0 | Each room has its own signal-flow map configuration (`room.flow`: columns, groups, spine, options, extra cards). | `/p/campus-demo/r/<room>` renders a different map for each of the 3 rooms. | W1, W5 |
| FR-ROOM-08 | P1 | Systems: devices may reference a system; inventory and patch view can filter by system. | Filter "Main video" on the fixture shows exactly the 4 devices with `system: main-video`. | W4, W3 |
| FR-ROOM-09 | P1 | Five church room starters ship as samples (`fathom/samples/church-{sanctuary,youth-room,chapel,portable,broadcast}`): schema v2, one room each, every id prefixed with the room id, cable tags from the project's `cable_tag_pattern`, networks with VLANs, one "Sunday power-up" SOP page, `meta.org` "Your church", no `short_code`, `inventory.condition` filled; the portable starter uses `container` devices. They are also `fathom new --template` / `POST /api/v2/projects` templates and are listed by `GET /api/v2/starters`. | `validate_doc` on each starter returns no errors; `fathom new x --template church-sanctuary` builds. | P3C |
| FR-ROOM-10 | P1 | **Add room from starter…** in the Rooms view (editors): a dialog (bottom sheet below 700 px) lists the starters as cards (label, blurb, counts, tags) with a name field prefilled with the starter label; **Add room** calls `POST /api/v2/projects/<n>/rooms/from-starter`, which merges the starter as a new room (ids and page slugs re-prefixed with the new room id, cable tags re-coded, networks shared by id) in one history revision (source `starter`, summary "Added room X from starter Y"), then the doc reloads and the UI navigates to `rooms/<id>`. | Adding `church-chapel` twice to campus-demo yields two rooms with distinct ids, zero validation errors and unique cable tags; a locked project answers 423; at 390 px the cards stack and targets are ≥ 44 px. | P3C |
| FR-ROOM-11 | P1 | **Save as starter…** (Knox "Save as template…"; editors) on every room row of the Rooms landing and in the room page's ⋯ menu: a dialog with Label (prefilled with the room name), Blurb, tag chips (`audio` `video` `lighting` `network` `inventory`, pre-checked from the room's device disciplines; `inventory` when the room has containers) and the note *Serials, asset tags, prices, short codes and attached files are not saved* calls `POST /api/v2/projects/<n>/rooms/<room>/save-starter`, which extracts the room (`starters.room_to_starter_doc`) into a **user starter** `FATHOM_DATA/starters/user-<slug(label)>/{starter.json, project.json}`; toast *Saved starter <label>* (with the cross-room cables and files left out). A 409 `exists` keeps the dialog open and turns the primary button into **Replace starter** (`replace: true`). User starters appear in `GET /api/v2/starters` (`"source": "user"`, after the bundled ones), in the Add-room dialog under **Your starters** (with an admin-only trash button → confirm → `DELETE /api/v2/starters/<id>`), in `fathom starters`, and work with `rooms/from-starter` and `fathom new --template user-<slug>`. Extraction keeps the room, its venue, systems / locations / racks, devices, cables with **both** ends in the room, bundles with remaining members, floor plans without file refs (markers of kept devices only), pages that list the room or a kept device, the networks and project templates kept devices use; it never copies attachments, sets `status: planned` and removes `inventory.serial` / `asset_tag` / `price` / `cost`, `code` and `short_code`. | Saving campus-demo's main room yields a doc with zero validation errors, `dropped_cables` = the cross-room cables and `dropped_files` = the floor-plan files; the same label twice → 409 `exists`, with `replace` → 201; `DELETE` on a bundled id → 409 `bundled`; `fathom new x --template user-<slug>` builds; at 390 px the dialog is a bottom sheet with ≥ 44 px targets (`test_starters.py`, `test_ui_proom.py`). | P6A |
| FR-ROOM-12 | P1 | **Add device in room context** (editors: not `viewer`, not locked; needs `ctx.pickTemplate`). The Devices view's Add gear flow (`ctx.pickTemplate({shelf: true, room})`: Presets, Library, Equipment shelf, LED wall, *Look it up with AI…*; then `addDeviceFromTemplateOps` with `room` set) is offered in three places, always with the room pre-filled (shelf placements default `#shf-place-room` to it): (1) the room page's Devices tab toolbar — `button.primary.pr-add-device[data-action=add-device][data-room]` *Add device* and `button.pr-bulk-add[data-action=bulk-add]` *Bulk add* (wizard, §6.13.9, room pre-set) in `.dt-actions`; the new row appears in place, highlighted (`setHighlight`), and opens in the drawer (`sel=device:<id>`); (2) the devices drill-down from the overview's Devices card (`openTableDialog`, key `room.drill.device`) — *Add device* in its toolbar; the dialog stays open, follows the doc while open (rows and the title *N devices · Room* update in place), highlights the new row, and a row pick still closes it and opens the drawer; (3) the Rooms landing — `button.small.pr-add-device` per row in the trailing *Actions* column (before *Save as starter…*; `hideOnMobile`); after the add it navigates to `rooms/<room>/devices?hl=<id>&sel=device:<id>`. Rooms carry no single location or system, so neither is pre-filled; the inspector's Location / System rows set them. Escape in the stacked picker closes only the picker. | Add from the Devices tab, the drill-down and a landing row each save the device with `room` = that room and `template` = the pick; the row count, tab count and dialog title move by one without a reload; viewers see no add buttons; ≥ 44 px targets at 390 px (`test_ui_proom.py::RoomAddDeviceUi`). | — |

### 3.2 FR-VOC — AVL vocabulary & color coding

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-VOC-01 | P0 | `fathom/vocab.py` defines the 35 device kinds of Appendix A.1; the 9 v1 keys keep their v1 colors. | `len(KINDS) == 34`; v1 keys present with identical `color`. | W2 |
| FR-VOC-02 | P0 | 43 media (Appendix A.2) with `label, color, dash, width, arrow, discipline, carries, ip, connector, short`; the 14 v1 keys keep identical `label/color/dash/width/arrow`. | Unit test compares the v1 subset field by field. | W2 |
| FR-VOC-03 | P0 | 7 disciplines (audio, video, lighting, network, control, power, other) with color and tag letter (Appendix A.3). | `vocab.as_dict()["disciplines"]` has 7 entries with `color` and `letter`. | W2 |
| FR-VOC-04 | P0 | `GET /api/v2/meta` returns `vocab.as_dict()`; `GET /api/meta` (v1) still returns `kinds`/`media` keyed dicts (now larger) and its other v1 keys. | API test on both endpoints. | W1 |
| FR-VOC-05 | P0 | Per-discipline color coding everywhere: patch-view category pill, wire color/dash by medium, map key shows used kinds and media, schedule rows show discipline chips. | QA visual check against Appendix A colors on the fixture. | W3, W4, W5 |
| FR-VOC-06 | P1 | Connector suggestions (Appendix A.4) offered as a datalist when editing ports and cables. | Inspector port "Connector" field offers the list. | W5 |
| FR-VOC-07 | P0 | Unknown kind/medium values are preserved, rendered as `other`, and reported as warnings, never errors. | A save with medium `"laser"` returns 200 with warning code `unknown_medium`. | W1 |

### 3.3 FR-PORT — Port-level model

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-PORT-01 | P0 | Devices declare ports `{id, name, dir: in|out|io, medium, connector, group, channels, label, note, index, origin}` (§4.3.8). | Validation rejects duplicate port ids in a device (`duplicate_port`) and bad `dir` (`bad_enum`). | W1 |
| FR-PORT-02 | P0 | Cables connect `{device, port}` → `{device, port}`; `port` may be empty (device-level cable, legacy/unknown). | A migrated device-level cable renders in the patch view as a wire to/from the card header. | W1, W3 |
| FR-PORT-03 | P0 | Port-group expansion (§4.4.3) is implemented identically in Python (`schema.expand_port_groups`) and JS (`model-core.expandPortGroups`). | T1 and T2 both pass the shared vectors in `tests/fixtures/port-expansion.json`. | W1, W5 |
| FR-PORT-04 | P0 | Connection rules (§4.4.4): out→in, out→io, io→in, io→io allowed; in→in and out→out refused; medium compatibility warnings; `in` port overuse warning. | JS unit vectors for `canConnect`; Python `validate_doc` emits `port_overuse` for the same case. | W5, W1 |
| FR-PORT-05 | P0 | Device internal routing modes `matrix`, `passthrough`, `none`, `explicit` (§4.4.5), defaulted per kind, used by tracing. | On the fixture, tracing upstream from `stage-box-1:hdmi-out-1` reaches only `hdmi-in-1` (not the analog inputs). | W6 |
| FR-PORT-06 | P0 | Ports editor in the inspector: add, remove, reorder, rename; bulk add "N × <group>"; apply template ports (merge by id, keep cabled ports). | Bulk "8 × Analog In" creates `analog-in-1 … analog-in-8`. | W5 |
| FR-PORT-07 | P1 | Port labels from imports (Yamaha channel names, Videohub labels) show as overlay labels (italic, "from import") when the doc label is empty; never persisted unless the user clicks "Keep label". | Videohub sample labels appear in the patch view; the doc is unchanged. | W3, W5 |

### 3.4 FR-MIG — Migration & compatibility

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-MIG-01 | P0 | `schema.migrate(v1_dict) -> doc` per §4.6. | RRC migrates; `validate_doc` returns 0 errors. | W1 |
| FR-MIG-02 | P0 | Loading auto-migrates in memory for `.json/.jsonc/.toml/.yaml`, `"fathom": 1`, `"signalflow": 1`, or no version key. | Test with a copy of RRC whose version key is `"signalflow": 1`. | W1 |
| FR-MIG-03 | P0 | Layout identity: after `apply_imports` on both, `compute_layout(flow_project(migrate(v1), default_room))` equals `compute_layout(project_from_dict(v1))` box-for-box (ids, x, y, w, h rounded to 0.01) with equal link counts; `to_dict()` equal except node `ports`. | `tests/test_model_v2.py::test_rrc_layout_identity`. | W1 |
| FR-MIG-04 | P0 | First v2 write of a v1 file saves `project.v1.json` (once). | Temp-dir test: file exists after first save, unchanged after second. | W1 |
| FR-MIG-05 | P0 | `fathom migrate <project> [--write]` prints a summary (devices, ports declared/generated, cables, bundles, warnings); `--write` saves v2. | CLI test on a temp copy of RRC. | W2 |
| FR-MIG-06 | P0 | v1 HTTP endpoints keep working (§5.12). v1 `PUT /api/projects/<n>` is accepted only if the stored doc is v1-expressible (§4.6.7); otherwise 409 `code: "v2_required"`. | `tests/test_api.py` covers both branches. | W1 |
| FR-MIG-07 | P0 | v1 port texts resolve to declared ports or generate ports deterministically (§4.6.4). | Migrated RRC: link `drums → neve1` becomes 8 cables `drums:kit-mics-1..8 → neve1:mic-line-in-1..8` in bundle `b-0001`. | W1 |

### 3.5 FR-PV — Patch view (interactive node editor, Knox screenshot b)

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-PV-01 | P0 | Dotted dark canvas. Each device is a card: discipline pill (uppercase, discipline color), name, model line (`manufacturer model`, else `sub`), optional brand badge, `×count`, planned = dashed border, external = 50% opacity + room name. Two port columns: inputs left (dot on the left edge), outputs right (dot on the right edge); `io` ports in a bottom "I/O" section with dots on both edges. Each row: index, ← / → glyph, label (or name), colored medium dot. | Harness renders the fixture; QA compares with Knox screenshot (b). | W3 |
| FR-PV-02 | P0 | Wires port-to-port as cubic curves, color + dash from medium; device-level cables attach to the card header; hovered/selected wire width ×1.6; arrowheads optional (setting). | Harness on fixture shows 15 wires; one per cable. | W3 |
| FR-PV-03 | P0 | Drag cards with mouse, pen and touch; 8 px grid snap (toggle); on drag end one `merge` op per moved device sets `patch: {x, y}` — one undo step per drag. | Drag then ⌘Z restores the previous position exactly. | W3 |
| FR-PV-04 | P0 | Draw a wire by dragging from a port dot onto another port; while dragging, incompatible ports dim and compatible ones glow; dropping on empty canvas cancels; result uses `connectOps`. | Creates one `put` cable op with correct endpoints; in→in drop is refused with a toast. | W3 |
| FR-PV-05 | P0 | Re-patch by dragging a wire end (grab radius 12 px screen) to another port (`repatchOps`); select a wire and press Delete/Backspace to remove (`disconnectOps`). | Re-patch changes only the dragged end; undo restores. | W3 |
| FR-PV-06 | P0 | Inline rename: double-click or Enter on a card title renames the device; on a port row renames the port label; Esc cancels; empty label clears to name. | Op recorded; patch table shows the new label without reload. | W3 |
| FR-PV-07 | P0 | Pan: drag background (mouse/one finger), space+drag, plain wheel/trackpad scroll. Zoom: ⌘/Ctrl+wheel and trackpad pinch (`ctrlKey` wheel), two-finger pinch on touch, `+`/`-`/`0` keys, toolbar buttons, Fit (`F`). Zoom limits 0.15–3.0 about the pointer/midpoint. `gesturestart/change/end` prevented on the canvas only. | On iPad Safari a pinch zooms the canvas, not the page. | W3 |
| FR-PV-08 | P0 | Undo/redo via the shared store (⌘/Ctrl+Z, ⇧⌘Z or Ctrl+Y, toolbar). Every user action = one undo step. | 20 random edits, 20 undos → doc deep-equals the start; 20 redos → deep-equals the end. | W3, W5 |
| FR-PV-09 | P0 | Keyboard: Tab/Shift+Tab cycle cards; arrows move the selected card 8 px (Shift 40 px); Enter rename; Delete removes selected wire (card delete asks to confirm); `C` on a focused port starts a connection, arrows cycle compatible targets, Enter commits, Esc cancels. | Keyboard-only connect works in the harness. | W3 |
| FR-PV-10 | P0 | Filters: discipline chips, status chips, current room / all rooms, text filter (non-matches dim to 25%); toggle "show unconnected ports"; columns with > 12 ports collapse to connected/labelled ports plus "+N more" (click expands that card). | Video chip only: audio-only devices hidden, mixed devices (ATEM) shown. | W3 |
| FR-PV-11 | P0 | Add gear (`ctx.pickTemplate`) placed at viewport center; duplicate; delete with `deleteDeviceOps` (also removes its cables, floor-plan markers, extra map cards). | Adding "Blackmagic ATEM Mini Pro" creates a card with the template's ports. | W3 |
| FR-PV-12 | P0 | Auto-arrange: devices without `patch` get positions from `autoLayout` (layered left→right by cable direction) on load (not persisted until moved or "Save arrangement"); "Auto-arrange" button for selection/all emits ops (one undo step). | Migrated RRC (no positions) shows zero overlapping cards. | W3 |
| FR-PV-13 | P0 | Read-only mode (viewer role, history time-travel, offline viewer): pan/zoom/select/highlight only. | Dragging does nothing; no ops are emitted. | W3 |
| FR-PV-14 | P0 | Highlight API: store `highlight` events dim everything except the given devices/ports/cables; Esc or empty click clears. | An assistant path chip highlights 3 devices and their 3 cables. | W3 |
| FR-PV-15 | P0 | Performance with `makeFixture({devices:150, cables:600})`: initial render ≤ 1500 ms in desktop Chrome, ≤ 2500 ms on an A12+ iPad; card drag ≥ 50 fps (only wires attached to moved cards are recomputed, in `requestAnimationFrame`); pan/zoom = one CSS transform on the world layer. | Smoke test reads `window.__pvStats.renderMs ≤ 1500` from the harness. | W3 |
| FR-PV-16 | P1 | Box select (Shift+drag background), Shift-click multi-select, move all selected together (one undo step). Minimap P2. | Shift-drag selects 3 cards; dragging moves all 3. | W3 |
| FR-PV-17 | P1 | Toggle "Show network routes": overlay routes (Dante subscriptions, Videohub crosspoints) drawn as faint dotted lines between the devices' network ports (aggregated per device pair with a channel count). | Migrated RRC shows Dante routes when toggled. | W3 |
| FR-PV-18 | P0 | Context menu (right-click, or long-press 500 ms on touch): Rename, Duplicate, Delete, Add port…, Open details, Show in rack, Show on plan, Trace from here. | Long-press on iPad opens the menu. | W3 |
| FR-PV-19 | P1 | **Racks on the canvas** (`patch-frames-core.js`, §6.5.1). An expanded rack with devices on the canvas is a frame round their cards (label *RACK · nU name*, *Collapse*). Collapsing (frame button, View ▸ Racks chip, frame menu, `E` on the label) stores `racks[].patch {collapsed: true, x, y}` and draws one **rack card** listing the rack's U slots top-down (racks over 16U fold runs of ≥ 3 empty U into one *nU free* row; half-width and front/rear neighbours sit side by side), with each device as a block on its slots; wires to a device land on its slot on either edge, wires between two devices of the rack are hidden and counted (*n inside*). Tapping a block selects that device; dragging a device card onto a slot racks it there (the slot is its top U; first fit when it does not fit; a toast when the rack is full); *Remove from rack* / *Put in rack…* in the device menu. **Expand** (card button, `E`, menu) clears `collapsed` and fans the devices back out: devices without a stored position get a column at the rack card's spot. One undo step each. | Collapse *FOH rack* → one card with 12 U rows and its 5 devices; Expand → the 5 cards return. | Knox parity |
| FR-PV-20 | P1 | **Group frames.** *Group selection* (Arrange, `G`, device menu) puts the selected devices of one room into a new map group (`rooms[].flow.groups[]`, next free letter, `frame: true`, side from the canvas position) and opens its name for editing; the frame (dashed, under the cards) follows its members, a rack card counts when one of its devices is a member. Dragging the frame label moves every member (one undo step); its menu has *Rename group*, *Select the group*, *Remove frame (keep map group)*, *Ungroup*; `F2` renames, `Enter` selects, `Shift+F10` opens the menu. View ▸ *Frames* hides group frames for the session. The group is the signal-flow map's group, so the map shows it too. | Group 2 cards, name *Stage left*, drag the label → both cards move. | Knox parity |
| FR-PV-21 | P1 | **System tabs** over the existing `filter.system`: a tab strip (`role=tablist`) under the toolbar with *All* and the room's systems (`name · room` with *All rooms*), each with its device count; a tab sets the filter (URL key `system`, export `?system=`), arrows/Home/End move focus and Enter selects (manual activation), double-click or `F2` renames, *+* adds a system (`newSystemOps`, discipline from the discipline filter, else `other`) and selects it. *Add gear* while a system tab is on puts the device in it; *Set system…* in the device menu moves the selection. Changing room drops a system that is not in it. | Tab *Main video* → only its devices; export link carries `system=main-video`. | Knox parity |
| FR-PV-22 | P1 | **Expand / collapse I/O.** View ▸ *Expand all I/O* (every port row, no *+n more* cap) and *Collapse all I/O* (every card folds to its header, *· n ports* after the model; wires land on the header anchors); a per-card toggle (`.pv-io-toggle`, `E` on a focused card, menu *Fold to header* / *Show ports*) overrides the default for that card. View state only: kept across view switches (`getState`), not saved in the doc or drawn in exports. | Collapse all → no port rows; one card's toggle shows its ports. | Knox parity |
| FR-PV-23 | P1 | **Right-angle wires.** View ▸ *Right-angle wires* (`#pv-angles`, `fathom.ui.patch.wires`) draws every wire, the routes overlay and the wire being dragged as orthogonal runs (`wireCorners`: 16 px stubs out of each anchor, then vertical / horizontal legs) instead of curves; hit-testing follows the drawn path. Wires into a collapsed rack card land on its slot rows exactly as curves do (FR-PV-19). The SVG / PNG / PDF export takes `?wires=angles` (the View menu adds it to the export links, with `?system=`). View state only, never saved in the doc. | Toggle → no `C` segments in any `path[data-cable]`; export with `?wires=angles&system=` matches. | Knox parity |

### 3.6 FR-PT — Patch table (editable, Knox screenshot c)

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-PT-01 | P0 | One block per device (pill, name, model). One section per port group with a medium-colored heading; inputs table `Device · Source · ← · Input` and outputs table `Output · → · Dest · Device`; side by side ≥ 900 px wide, stacked below. Data = `buildPatchTable` (§6.6). | Structure matches Knox screenshot (c) for the fixture. | W5 |
| FR-PT-02 | P0 | Unpatched ports show "Patch…" → `ctx.pickPort` filtered to compatible ports → `connectOps`. | Patch `main-speakers` Input 2 from `audio-rack-1` Output 2 from the table. | W5 |
| FR-PT-03 | P0 | Inline edit of port labels; "×" removes a patch; all undoable. | Edits show in the patch view without reload. | W5 |
| FR-PT-04 | P0 | Live: the table re-renders on store `doc` events; banner "Live — edits update every view"; optional split view (patch view above, table below) on ≥ 1100 px. | In split view, re-patching a wire updates the table immediately. | W5 |
| FR-PT-05 | P0 | Export CSV client-side (`patchTableCsv`, byte-identical to server `GET …/schedules/patch?format=csv` for the same filter) and Print/PDF (print stylesheet; blocks avoid page breaks). | CSV equality test on the fixture (T2). | W5, W6 |
| FR-PT-06 | P0 | Filters: room, discipline, device text, "only patched". | Filter "atem" shows exactly one block. | W5 |
| FR-PT-07 | P1 | "Show import rows": overlay routes listed under network ports, marked "from import". | RRC FOH console block lists Dante rows when enabled. | W5 |
| FR-PT-08 | P0 | Read-only server page `/p/<n>/r/<room>/patch` (phones, viewers, print). | Renders and prints with no console errors. | W5 |

### 3.7 FR-MAP — Signal-flow map (existing viewer, now per room)

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-MAP-01 | P0 | The existing renderer stays and draws one map per room from `flow_project(doc, room)`. `/p/<n>` = default room (backward compatible); `/p/<n>/r/<room>`; a room switcher in the viewer toolbar when the doc has > 1 room. | campus-demo shows 3 room maps; RRC `/p/<n>` output identical to v0.2 except added toolbar links. | W5, W1 |
| FR-MAP-02 | P0 | The key lists used kinds and media from the new vocabulary; the `network` kind row uses the spine label when the spine is shown. | RRC key still reads "Dante network". | W5 |
| FR-MAP-03 | P0 | Mobile viewer: tap a card toggles its tip (no hover dependence), second tap traces; toolbar wraps; page pinch-zoom is never disabled. | QA on iPhone Safari. | W5 |
| FR-MAP-04 | P0 | Map editing in the app: inspector "Signal-flow map" section (group, column, order, show on map) and a "Groups & columns" dialog in Map view (room.flow groups/columns CRUD, spine label/show, options). | Moving a device to group G re-renders the map iframe after save. | W5 |
| FR-MAP-05 | P1 | The viewer accepts `window.postMessage({type: "fathom:highlight", nodes: [...ids], edges: [[s, d], ...]}, origin)` from the same origin and lights those cards/links; `{type:"fathom:highlight", nodes: []}` clears. | Assistant path highlights in Map view. | W5 |
| FR-MAP-06 | P0 | Room index `/p/<n>/rooms`; device pages `/p/<n>/d/<device>` (identity, location, rack, interfaces, patch rows, notes, photos, QR). | Pages render; links work offline after a visit when the SW is active. | W5, W1 |

### 3.8 FR-PLAN — Floor plans

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-PLAN-01 | P0 | Upload per room: PNG, JPG, SVG, PDF, Draw.io (`.drawio`, `.drawio.xml`, `.xml` with `<mxfile>`/`<mxGraphModel>`), DXF (ASCII). | Every file in `fathom/samples/floorplans/` uploads and displays. | W2, W4, W1 |
| FR-PLAN-02 | P0 | Draw.io → SVG: uncompressed `<mxGraphModel>` children and compressed `<diagram>` text (`base64 → raw inflate (wbits −15) → URL-decode`); vertices (rect, `rounded=1`, `ellipse`, `rhombus`, `text`), edges (source/target centers + `<Array as="points">`), child geometry relative to parent vertex, labels with HTML stripped, `fillColor/strokeColor/dashed/fontSize/fontColor/strokeWidth`; page index selectable. | Appendix D.1 renders 2 shapes, 1 dashed edge, label text "FOH booth". | W2 |
| FR-PLAN-03 | P0 | DXF (ASCII) → SVG subset: LINE, LWPOLYLINE (bulge → SVG arc), POLYLINE/VERTEX/SEQEND, CIRCLE, ARC, TEXT, MTEXT (codes stripped, `\P` → line break), INSERT (translate/scale/rotate, nested ≤ 8), layers (off when color < 0, frozen when flag 70 & 1), `$INSUNITS`; y flipped; entities on hidden layers skipped. ELLIPSE, MINSERT, DIMENSION blocks, SOLID are P1. Binary DXF → 415. | Appendix D.2 expectations (size, layer groups, element counts). | W2 |
| FR-PLAN-04 | P0 | SVG sanitization: drop `<script>`, `<foreignObject>`, `on*` attributes, `javascript:` URLs, external `href`/`xlink:href` (only `#frag` and `data:image/(png|jpeg|gif|svg+xml)` kept), `<iframe>/<embed>/<object>`; plans shown via `<img>`. | Security fixture loses all active content (T1). | W2 |
| FR-PLAN-05 | P0 | PDF → PNG (page `page`, default 0) with the first available rasterizer: `$FATHOM_PDF_RASTERIZER` (command template with `{in} {out} {page} {dpi}`), `pdftoppm`, `mutool draw`, `gs`, macOS `sips`. None → HTTP 422 `code: "pdf_unsupported"` with guidance ("Export the page as PNG or SVG, or install poppler-utils"). Docker image installs `poppler-utils` by default. | With `pdftoppm` present a PNG floor plan is created; with an empty `PATH` → 422 with that guidance. | W2, W1 |
| FR-PLAN-06 | P0 | DWG upload → 415 `code: "dwg_unsupported"`: "DWG is a closed format. Export DXF (AutoCAD: SAVEAS → DXF), PDF or SVG, or configure the ODA File Converter (FATHOM_ODA)." | Message contains "DXF". | W2, W1 |
| FR-PLAN-07 | P1 | Optional ODA File Converter: if `FATHOM_ODA` names the binary, convert DWG → DXF with args `<in_dir> <out_dir> ACAD2018 DXF 0 1 <filename>` (prefixed by `xvfb-run -a` when `FATHOM_ODA_XVFB=1`), 120 s timeout, verify output exists (exit code is not trusted), then process as DXF. | Unit test with a fake converter script that writes a DXF. | W2 |
| FR-PLAN-08 | P0 | Place markers by dragging devices from a side list (room devices, unplaced first) onto the plan; drag to move; delete; marker = discipline-colored dot + name (+ count); tap selects the device (inspector) with "Open device page". | Markers persist in `floorplan.markers[]` with normalized `x, y ∈ [0,1]`. | W4 |
| FR-PLAN-09 | P0 | Pan/zoom by mouse, trackpad and touch pinch (same rules as FR-PV-07). | iPad pinch zooms the plan. | W4 |
| FR-PLAN-10 | P0 | Calibrate: pick 2 points, enter real distance + unit (m/ft); measure tool shows distances in settings units. | Calibrating 10 m on the DXF fixture then measuring the same two points shows 10.0 m (±1%). | W4 |
| FR-PLAN-11 | P1 | Layer toggles for DXF-derived plans (server re-render with `?hide=` and image swap). | Hiding `WALLS` removes the walls. | W4, W2 |
| FR-PLAN-12 | P0 | Multiple plans per room (floor, RCP/ceiling, stage); rename, reorder, delete (keeps files unless "also delete files"). | campus-demo main room has 2 plans. | W4 |
| FR-PLAN-13 | P0 | Server-side SVG of a plan with markers and a legend for exports. | Build contains `floorplans/<id>.svg` with one `<g data-device="…">` per marker. | W2 |
| FR-PLAN-14 | P1 | **Shared paths** (Knox *Path*): the venue's trunks — tray, catwalk, trench, conduit, floor run — drawn as polylines on a plan (`floorplan.paths[]`, §4.3.11) with a name, kind, optional colour, note and `elevation_m` (vertical run added once per use). *Nearest Route* snaps a point onto the closest path within `max` (`runs.snap`, `POST …/floorplans/<fp>/runs/snap`). | A point 0.01 (normalised) from a tray snaps onto it; 0.1 away returns `{"path": null}` at the default `max` 0.02. | P5A, P5B |
| FR-PLAN-15 | P1 | **Cable runs**: a cable (or bundle) whose two end devices both have a marker on a plan has a run there. `cable.route` (§4.3.10) is advisory: `manual` corners, or `via` = the ordered paths the run follows (marker → nearest point on the first path → along it to the point nearest the next path / the far marker → …); no route = straight line. A missing marker or an unknown path never blocks a write (warnings `route_dangling_path`, `route_wrong_plan`; the run falls back to a straight line). | `tests/test_runs.py`: a `via` run along a three-corner tray equals the hand-computed polyline length ±1 %. | P5A, P5B |
| FR-PLAN-16 | P1 | Every run has a measured length in metres from the plan calibration (FR-PLAN-10; `ft` converted) or in plan pixels (`unit: "px"`) when uncalibrated, and an **estimate** = length + `slack_m` + 2 × `drop_m` + Σ `elevation_m` of the paths used. The plan shows each run with its length label (`floorplan.js`, P5B) and `plan_svg(…, runs=True)` draws the `paths` and `runs` layers with a "Runs: n · total … (estimated)" legend line. | Two markers 10 m apart on the calibrated DXF fixture → `length_m` 10.0 ±1 %; `plan_svg(runs=True)` has one `<g data-cable>` per run and nothing new when `runs=False`. | P5A, P5B, P5C |
| FR-PLAN-17 | P1 | **Estimate lengths**: `POST …/floorplans/<fp>/runs/estimate` writes each chosen cable's estimate (rounded *up* to `round_to`, default 0.5 m) into `length_m` as one revision (source `plan`); cables already equal are left alone, cables without a run are `skipped`. The cable schedule carries `length_est_m` (CSV *Est. m*) next to the stored length. | Estimate 10.2 m → `length_m` 10.5; a second call writes nothing; 409 stale, 423 locked, 403 viewer. | P5A, P5B |
| FR-PLAN-18 | P1 | **Annotations and pasted plans** (Knox *Plot*: text, image, sticky, box, circle, polygon, half circle, triangle, draw, paste a floor plan). Editors add, edit, move, resize and remove `floorplan.annotations[]` (§4.3.11) on a plan: text, sticky notes, images (uploaded to `/files` as `kind: photo`), boxes, circles, triangles and half circles (turned in quarter turns), closed polygons and free drawings, with a colour from a fixed palette, text size and line width; they persist through `/changes` like every edit (undo, scenes untouched) and are drawn in the plan SVG / PNG / PDF export (`?annotations=0` leaves them out). Viewers see them and may hide them locally. Pasting an image or SVG (Ctrl+V / ⌘V, or *Paste plan*) uploads it as a new plan (`POST …/floorplans`) or places it as an image annotation; pasted text becomes a text annotation. Phone and tablet: same tools with touch and 44 px targets. | A tap with *Note* adds a yellow note; a box drag adds a box; the export of that plan holds both in `<g class="annotations">`; `?annotations=0` omits them; a pasted PNG with no plan open becomes plan *Pasted plan*; an attachment an image annotation uses is `in_use` (409); three corners and a click on the first close a polygon; *Rotate 90°* turns a triangle. | Knox parity |
| FR-PLAN-19 | P1 | **Plan grid** (Knox grid units): an editor sets `floorplan.grid` (§4.3.11) under *Layers* to 1, 2, 5 or 10 ft or 0.5, 1, 2 or 5 m on a calibrated plan; square grid lines run through the calibration's first point, on screen (hidden while a cell is under 4 screen px) and in the plan SVG / PNG / PDF export with a legend line *Grid: 1 ft* (`?grid=0` leaves it out). | On the campus chapel (18 m calibration) *1 ft* draws a 15.92 px cell; the export holds `<g class="grid" data-grid="1 ft">`; an uncalibrated plan's grid control is disabled. | Knox parity |

### 3.9 FR-RACK — Rack elevations

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-RACK-01 | P0 | Racks: name, room, location, units (1–60), numbering `bottom_up`/`top_down`, faces, notes; plus (Rackula features, §4.3.7) `width_in` 10/19/21/23, `form_factor`, `start_u`, empty `weight_kg`, `max_load_kg`, `power_limit_w`, `row`, `items`. | Create a 12U rack in the UI. | W4, W1 |
| FR-RACK-02 | P0 | Device placement `rack: {id, u, height, face, side, depth}`: `u` = lowest occupied RU (1-based, 1 = bottom), `height` defaults to template `ru` (else 1), face `front`/`rear`, side `full`/`left`/`right` (half-width), depth `full`/`half` (full-depth blocks both faces). Optional `shelf`, `slot`, `color`, `image_front`, `image_rear` (§4.3.8). | Fixture `shure-wireless` renders at U10, left half, front. | W4, W6 |
| FR-RACK-03 | P0 | Front/rear elevation: rails with RU numbers per numbering, device blocks (name, model, `nU`, discipline color stripe), empty RU shown as blanks. | Harness shows the 12U FOH rack with one device. | W4 |
| FR-RACK-04 | P0 | Drag within/between racks snapping to RU; drag unracked devices in from a side list; dropping on an occupied RU is refused (red ghost) unless Alt/Option is held (force, creates a collision warning). | Drop onto an occupied RU is refused; Alt-drop places with a warning. | W4 |
| FR-RACK-05 | P0 | Validation warnings `rack_overlap`, `rack_out_of_range`, `rack_unknown`, and for items, shelves and budgets `rack_shelf_unknown`, `rack_slot_out_of_range`, `rack_shelf_overlap`, `rack_overweight`, `rack_over_power` (§4.7). | `racks.validate_racks` lists an overlap for two full-width devices at the same U/face. | W6 |
| FR-RACK-06 | P0 | Print stylesheet (one rack per page, front and rear side by side) and server SVG per rack/face for builds; builds also carry a both-faces SVG and a rack page per rack (§5.9). | Build contains `racks/rk-foh-front.svg`, `racks/rk-foh-rear.svg`, `racks/rk-foh.svg` and `racks/rk-foh.html`. | W4, W6 |
| FR-RACK-07 | P1 | Rack accessories (`racks[].items`, §4.3.7): blank, vent, shelf, drawer, cable manager, brush, lacing bar, other. Items are full width, occupy RUs and collide with devices by the face/depth rules; each type draws distinctly in the SVG. | `tests/test_rack_contract.py` (fixture `rack_contract.json`) passes in Python and JS. | — |
| FR-RACK-08 | P1 | Shelves: a `shelf` item has 1–4 cells; a device with `rack.shelf` + `rack.slot` stands in a cell, outside rack-level occupancy (§4.4.7). | `racks.shelf_contents` returns one entry per cell; two devices on one cell warn `rack_shelf_overlap`. | — |
| FR-RACK-09 | P1 | Rack totals: U used/free, weight (rack + devices + items) against `max_load_kg`, power against `power_limit_w` (§4.4.7); `GET …/racks/<rack>/totals`. | Over the limit → `rack_overweight` / `rack_over_power`. | — |
| FR-RACK-10 | P1 | Public rack page `/p/<n>/rk/<rack>` (front + rear elevation, totals, device and accessory lists, notes, QR) and its QR route (§5.8.3, §5.13). | `tests/test_rack_viewer.py`. | — |
| FR-RACK-11 | P1 | Rack SVG options: `face=both`, `images=1` (device images from the catalog, §4.5.1), `annotate=<field>` (a right-hand column of device facts). | `rack_svg(doc, rack, face="both", images=True)` parses as XML and embeds `data:image/webp`. | — |
| FR-RACK-12 | P1 | Rackula import: `.Rackula.zip`, YAML/JSON layouts and count.racku.la share links preview as ops and apply as one revision (§4.13.2). | Fixture `tests/fixtures/rackula/media-server.rackula.yaml` previews 6 devices. | — |
| FR-RACK-13 | P1 | Five starter rack templates create a rack with placeholder devices and accessories (§4.13.1). | Every template applies to a new doc and to campus-demo with no schema errors and no rack collisions (`tests/test_rack_templates.py`). | — |
| FR-RACK-14 | P1 | Rack UI (§6.7.1–6.7.3, §6.13.11): device images and an annotation column, both faces side by side, accessories and shelves with a block menu and keys, a library palette over every tier (including the catalog) that drags into the elevation, an export dialog (SVG, PNG 2×, print), racks grouped into bays with a phone pager, New rack from template, Rackula import, and a rack page with totals cards, an `accessories` tab, QR and duplicate. | `tests/test_ui_rk_elev.py`, `test_ui_rk_landing.py`, `test_ui_rk_page.py`, `test_ui_rack_palette.py`, `test_ui_rack_export.py`. | — |

### 3.10 FR-CAB — Cable schedule & labels

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-CAB-01 | P0 | Cable fields: tag, type, `length_m` (shown in settings units), color, channels, status, signal, note, bundle. | Inspector edits round-trip through save/reload. | W5, W1 |
| FR-CAB-02 | P0 | Auto cable tags from `settings.cable_tag_pattern` (default `{D}-{n:03}`, grammar §4.8): `GET …/cables/tag-preview?scope=missing|all` returns ops; the UI shows them and commits on confirm; `missing` never changes existing tags. | Fixture `scope=missing`: c-0001, c-0002, c-0007, c-0009, c-0010, c-0011 → `A-006…A-011`; c-0012, c-0013, c-0014 → `V-001…V-003`; c-0015 (usb, discipline other) → `X-001`; `A-001…A-005` unchanged (§4.8). | W2, W4 |
| FR-CAB-03 | P0 | Cable schedule JSON + CSV (columns §5.8.2), filters room, state, discipline; every schedule but labels also prints to PDF on the server (`format=pdf`, Chrome) with the stored length and the plan estimate (`length_est_m`, FR-PLAN-17). | CSV header row equals the spec; the PDF holds the *Length* and *Est. m* columns. | W2 |
| FR-CAB-04 | P0 | Printable label sheet (HTML): two labels per cable (end A, end B); row 1 = tag (AVIXA F501.01 primary identifier), row 2 = `FROM-CODE port → TO-CODE port` (secondary), row 3 = end marker `A`/`B`; uppercase sans-serif ≥ 2.5 mm cap height; grid configurable (`cols, rows, width_in, height_in, page letter|a4`, default 3×10, 2.625×1 in, letter). | Fixture sheet contains 2 × (number of tagged cables) labels. | W2 |
| FR-CAB-05 | P1 | Bundles (multicore/loom/snake) with tag prefix and member cables, listed in the schedule. | Migrated RRC bundle `b-0001` lists 8 members. | W2, W4 |
| FR-CAB-06 | P0 | The cable schedule CSV re-imports via the generic CSV importer, updating tag/type/length/color/note by cable `id` (or tag). | Changing one length in the CSV yields exactly one `merge` op in preview. | W2 |

### 3.11 FR-NET — IP / network schedule

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-NET-01 | P0 | `networks[]` (name, vlan, subnet CIDR, gateway, protocol) and `device.interfaces[]` (§4.3.9), validated with stdlib `ipaddress`. | Invalid IP → `bad_ip` warning; invalid CIDR → `bad_subnet` warning. | W1 |
| FR-NET-02 | P0 | IP schedule JSON/CSV of manual interfaces plus overlay interfaces from imports (Dante preset addresses; Dante Device Info paste "Primary Address"/"Secondary Address"), each row with `source` (`manual`, `dante`, …); manual wins on the same device+role. | A Device Info paste with addresses yields rows with `source: "dante"`. | W2 |
| FR-NET-03 | P0 | Warnings: `ip_duplicate` (same IP twice in the same network or both without network), `ip_outside_subnet`, `bad_mac`, `vlan_mismatch`. | Duplicate IP test. | W2 |
| FR-NET-04 | P0 | MAC display normalized to `aa:bb:cc:dd:ee:ff`; accepted inputs: colon, dash, dotted (Cisco `aabb.ccdd.eeff`), bare 12 hex. | `AABB.CCDD.EEFF` displays `aa:bb:cc:dd:ee:ff`. | W2, W4 |
| FR-NET-05 | P1 | Switch port mapping: `interface.switch` = device of kind `switch`/`network`, `switch_port` = one of its port ids (or free text); schedule shows "Switch · Port". | campus-demo IP schedule shows switch ports. | W2, W4 |

### 3.12 FR-DMX — Lighting addressing

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-DMX-01 | P0 | `device.dmx = {universe 1–63999, address 1–512, footprint 1–512, mode, channel (string), protocol dmx|sacn|artnet, port}`; footprint defaults from template `dmx_footprint`. | Out-of-range universe → `dmx_range` warning. | W1, W6 |
| FR-DMX-02 | P0 | DMX schedule per universe sorted by address, end = address + footprint − 1; warnings `dmx_overlap`, `dmx_overflow` (end > 512), `dmx_footprint_unknown`. | An overlapping pair is flagged with both device ids. | W6 |
| FR-DMX-03 | P0 | Overlay DMX from Eos/Lightwright imports fills rows for devices without manual `dmx` (manual wins); auto fixtures listed with `source`. | Eos sample yields rows with `source: "eos"`. | W6, W2 |
| FR-DMX-04 | P1 | Show sACN multicast group `239.255.<u>>8>.<u&255>` and Art-Net Net/Sub-Net/Universe split of port-address `u − 1` (Art-Net counts from 0) in the schedule. | Universe 300 → `239.255.1.44`; Art-Net port-address 299 = Net 1, Sub-Net 2, Universe 11. | W6 |

### 3.13 FR-LIB — Equipment library

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-LIB-01 | P0 | ≥ 48 templates (Appendix E lists 55; ship all that you can verify) as `fathom/library/templates/<id>.json`. | `len(load_library()) ≥ 48`; every template passes `validate_template`. | W2 |
| FR-LIB-02 | P0 | Template format §4.5 (port groups expanded by §4.4.3; `ru`, `width`, `power_w`, `weight_kg`, `cost`, `dmx_footprint`, `routing`, `checks`, `tags`, `source_url`). | Schema test. | W2 |
| FR-LIB-03 | P0 | Library list/search/get API and a picker dialog (search, discipline filter, port-group preview). | Search "rio" returns `yamaha-rio3224-d2` and `yamaha-rio1608-d2`. | W2, W1, W5 |
| FR-LIB-04 | P0 | Custom templates: per project (`doc.templates[]`) and global (`<data>/library/*.json`, editor role via API); extension dirs `FATHOM_LIBRARY`. Precedence: project > global custom > extension dirs > built-in > presets > Rackula catalog (§4.5.1). | A project template with a built-in id overrides it in that project only. | W2 |
| FR-LIB-05 | P0 | "Save as template" from a device (ports → groups by `group`) and "Apply template" (adds missing ports by id, never removes cabled ports; idempotent). | Applying twice yields no ops the second time. | W2, W5 |
| FR-LIB-06 | P1 | **Device type presets** (`fathom/presets.py`, `GET /api/v2/presets`): ≥ 26 generic AV / IT device types (UPS, PDU, copper and fibre patch panels, 24/48-port switches, router/firewall, access point, server, NAS, KVM, media converter, Dante/AES67 interface, stagebox, AES50 stagebox (16 × 8, AES50 A/B), digital snake stagebox (16 × 8, one proprietary snake link, `medium: snake`), analog snake (16 channels + 4 returns, `routing: passthrough`), audio console, amplifier, DSP, wireless mic receiver, IEM transmitter, video switcher, projector, display, camera, encoder/decoder, lighting console, dimmer/relay pack, DMX node) grouped Power / Network & IT / Audio / Video / Lighting. Each has an Appendix A.1 `kind` (no new kinds), default port groups, typical `ru`, aliases and the relevant fields (`dante`, `dmx_footprint`, `width`, `routing`). Presets are also library templates (`manufacturer: "Generic"`, `source: "preset"`, lowest precedence; cannot be deleted, `?override=1` to shadow). The Add gear dialog opens on a **Presets** tab (searchable, grouped) that pre-fills a create form (name, kind, manufacturer, model, rack units, per-group port counts; 0 drops a group); the **Library** tab is the FR-LIB-03 picker. An unedited form keeps `device.template = <preset id>`; editing kind, manufacturer, model, RU or ports detaches the device and stores its RU as `rack.height`. The CSV `kind` column accepts a preset id, label or alias (§5.7.4). | `len(presets) ≥ 26`; every preset validates as a template; CSV `kind: ups` → `kind: power`, `template: generic-ups`, 6 outlets. | — |
| FR-LIB-07 | P1 | **Rackula catalog tier** (§4.5.1): 711 rack-mountable device types from Rackula (NetBox devicetype-library data) with RU, depth, airflow, weight, category and front/rear images, read-only, lowest precedence, hidden from the default library list and from `library.suggest`; `?source=catalog\|all`, `?ids=`, `?rack=1` on `GET /api/v2/library`. | `len(catalog_templates()) ≥ 600`; every entry validates; every image path exists (`tests/test_rack_catalog.py`). | — |
| FR-LIB-08 | P1 | NetBox device-type YAML: import as a global custom template (`POST /api/v2/library/import/netbox`) and export any template (`GET /api/v2/library/<id>/netbox.yaml`) (§4.13.3). | Export → import round-trips the subset (`tests/test_netbox_devicetype.py`). | — |
| FR-LIB-09 | P1 | **Swap device…** (Knox *Swap device*; editors): re-template an existing device (§4.11.2). Entry points: *Swap…* in the inspector actions, *Swap device…* in the device page ⋯ menu and in the patch canvas card menu (persisted devices only, online only). The library picker opens titled *Swap <name> to…*; the preview dialog (§6.8.8) shows every old port with its connections, the new port it maps to (automatic by id, name, group + number, then medium + direction; or the user's pick), the match and the checks, decisions first. Connected ports without a match are **unresolved**: the Swap button stays disabled until each is mapped, kept as an extra port, or dropped with its cables; nothing is deleted unless chosen. Applied as one undoable step (`ctx.commit` of the plan's ops; API: one revision, source `swap`). | `tests/test_device_swap.py` (mapping passes, cabled-first, keep / drop / manual / duplicate target, bad direction blocks, medium checks, identity kept, labels and cables follow, interfaces / switch links / channel links / routing re-pointed, scene snapshots, rack height and overlap warning, 409 `unresolved`, 423 under the lock, restore undoes); `tests/js/swap-core.test.mjs`; `tests/test_ui_swap.py` (inspector flow at d with an unresolved port, device page at m, canvas menu). | — |
| FR-LIB-10 | P1 | **LED wall utility** (§4.3.8 `led_wall`, §6.13.12): the Add gear dialog's **LED wall** tab takes a panel spec typed by the user (model and pixels required; manufacturer, size, max / typical power and weight optional; panels already used by walls in the project can be picked) and columns × rows (1–200 each), with an optional processor canvas and offset; a live preview shows the grid and resolution, aspect ratio, size, pixel pitch, power, weight and the canvas fit. Create makes one `display` device with `count` = columns × rows, the panel as `manufacturer` / `model`, `led_wall`, and no ports. The device page's **LED wall** tab edits it (keeping `count`, `manufacturer`, `model` in step) and exports the pixel map (SVG; PNG up to 16384 px a side and 16.7 megapixels). No panel catalogue ships; a blank spec stays unknown. The tab is offered only by pickers that add a device (with the Equipment shelf tab), never by *Swap device…* or suggestion pickers; swapping a wall to another template (FR-LIB-09) keeps `count` and removes `led_wall`, with a preview warning. | A 12 × 6 wall of 128 px panels → 1536 × 768 px, 2:1, BOM qty 72; editing to 16 × 9 → `count: 144`. | — |
| FR-LIB-11 | P1 | **Look up a new model with the language model** (§4.5.2, §5.10.4, §6.13.13; editors, user-triggered only): from the shelf item form (*Look up with AI…*) or the catalog picker (*Look it up with AI…* under the library list), the user types a manufacturer and model the library lacks. The destination (provider, model, host; *leaves* / *stays on* your network) shows before anything is sent; Next makes exactly one request that carries only the typed manufacturer, model and an optional note, counted against the daily cap. When the library already has a close match (`library.suggest` score ≥ 0.85) nothing is sent and the match is offered (*Use this model*, or *Ask anyway*). The reply is untrusted: it is coerced to the template schema (category and its typed specs, port groups, rack units, depth, weight, power, DMX footprint, part number, datasheet link, notes), anything else is dropped with a listed warning, image paths are never kept and the link is never fetched. Every field is then editable under an **AI-suggested, verify** banner; saving stores a global custom template stamped `ai_suggested` and tagged `ai-suggested`, which the picker marks too. Without a configured language model the step says so and points to *Settings › Assistant* or adding the model by hand. No request field can change the provider, base URL, model or key. | *DiGiCo Quantum 225* → one request → the check step shows 5 port groups, category *Audio / video*, its specs and a dropped *Word Clock* medium; saved as `digico-quantum-225` with `ai_suggested.provider = openai`; the shelf form is filled with the template, category and specs. | `tests/test_model_lookup.py`, `tests/js/model-lookup-core.test.mjs`, `tests/test_ui_model_lookup.py` |

### 3.14 FR-INV — Inventory

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-INV-01 | P0 | `device.inventory` = serial, asset_tag, firmware, purchase_date, warranty_until, vendor, cost, currency, po, notes; plus status, location, rack, interfaces, attachments. | Inspector edits persist. | W1, W5 |
| FR-INV-02 | P0 | Inventory view: device table (current room or all), configurable columns, sort, filters (status, room, location, kind, text), multi-select bulk set status/room/location. | Bulk set 3 devices to `spare` = one undo step. | W4 |
| FR-INV-03 | P0 | Photos/documents per device: upload (`<input type=file accept="image/*,application/pdf" capture>` on iOS), list, open, delete. | JPG uploaded on iPad appears in the inspector. | W5, W1 |
| FR-INV-04 | P0 | Inventory CSV export (all device fields flattened, one row per device). | CSV contains `serial` and `asset_tag` columns. | W4 |
| FR-INV-05 | P1 | Quick filters "warranty < 90 days" and "missing serial". | Filter works on fixture (`sound-board` has no warranty → excluded). | W4 |
| FR-INV-06 | P1 | `device.inventory.condition` ∈ `vocab.CONDITIONS` (`new, good, fair, poor, broken`, Appendix A.5; `GET /api/v2/meta` → `conditions`). `normalize` drops unknown values; `validate_doc` warns `bad_condition`. Inventory schedule / CSV column `condition`. | `conditions` has 5 entries; `condition: "mint"` → warning then dropped on save. | P1A |
| FR-INV-07 | P1 | **Custom fields**: `device.inventory.fields` is a str→str object (≤ 32 keys, keys trimmed to ≤ 40 chars, values stringified to ≤ 500 chars, empty keys dropped). The inventory schedule adds one `field:<key>` column per distinct key (sorted) after the fixed columns. **Project trash**: `DELETE /api/v2/projects/<n>` moves the project (and its builds) to `$FATHOM_DATA/trash/` (§4.10) for 30 days; `GET /api/v2/trash`, restore and purge routes (§5.6); `fathom trash list\|restore\|purge [--expired]`. | 40 keys → 32 kept; trashed project absent from `GET /api/v2/projects`, back after restore; restore onto a live name → 409. | P1A |
| FR-INV-08 | P1 | **Containers**: kind `container` ("Container / case", discipline `other`); `device.container` = id of the container device. Warnings `container_missing`, `container_not_container`, `container_cycle`; `schema.container_contents(doc) -> {container_id: [device_id]}` (computed, never persisted). Schedule column `container` = the container's name. | Cycle a→b→a yields two `container_cycle` warnings. | P1A |
| FR-INV-09 | P1 | **Short codes**: `device.short_code` = 8 chars over `23456789ABCDEFGHJKLMNPQRSTUVWXYZ` (no 0/1/I/O), shown as `XXXX-XXXX` (`schema.format_short_code` / `parse_short_code`). Every write (`save_doc`, `/changes`), project creation from a template and `fathom codes backfill [project]` assign missing codes (`schema.ensure_short_codes`, unique per doc, `secrets.choice`); a device written without its code keeps the stored one (codes are sticky); `settings.short_codes: false` opts a project out. Search: exact code (either spelling, any case) scores 100 and the device subtitle ends with ` · XXXX-XXXX`. `GET /api/v2/codes/<code>` resolves a code across projects; `GET /c/<code>` is the URL printed on labels (§5.13). | `/c/<code>` → 302 to the app for editors, to `/p/<n>/d/<id>` for viewers, HTML 404 when unknown. | P1A |
| FR-INV-10 | P0 | UI for FR-INV-06 — physical condition `device.inventory.condition` ∈ `new | good | fair | poor | broken` (server vocabulary `GET /api/v2/meta` `conditions`; the client falls back to those five). Inventory view: `condition` column (chip, same pill as status) with a multi-value filter, bulk **Set condition…** (one undo step); inspector: Condition select with an empty option. | Bulk set 2 devices to `poor` = one undo step; the inspector select writes `inventory.condition` and `—` clears it. | P1A, P1C |
| FR-INV-11 | P0 | UI for FR-INV-07 — custom fields `device.inventory.fields` (string → string, ≤ 32 keys, key trimmed to ≤ 40 chars). Inventory view: one `field:<key>` column per distinct key (the first three shown by default, the rest in Columns); inspector: key/value editor (add, remove, inline edit) that writes the whole object through ops on change/blur (removed keys are `null` in the merge), duplicate keys refused inline (`feedback.inlineError`). | Editing `bin` keeps the other keys; a duplicate key writes nothing and shows the error. | P1A, P1C |
| FR-INV-12 | P0 | UI for FR-INV-08 — containers: a device of kind `container` holds others through `device.container` (its id). Inventory view: `container` column (name; click selects the container), filter by container, quick filters **Accessories** (no ports, not a container), **In containers**, **Containers**, bulk **Put in container…** (containers or *None*); inspector: *Stored in* select on ordinary devices, *Holds (n)* list on containers (each entry selects that device). | Quick filter *Containers* lists `case-foh` only; bulk put 2 devices in it = one undo step. | P1A, P1C |
| FR-INV-13 | P0 | UI for FR-INV-09 — short codes: `device.short_code` (8 chars from `23456789ABCDEFGHJKLMNPQRSTUVWXYZ`, server-assigned) shown as `XXXX-XXXX`, `—` when absent; **Copy link** copies `api.codeLink(code)` = `<origin>/c/XXXX-XXXX`; `GET /api/v2/codes/<code>` resolves it. Inventory `code` column and the inspector *Code* row (with the device QR as a thumbnail). | `foh-cl5` with `short_code: ABCD2345` shows `ABCD-2345`; the Copy link button carries `/c/ABCD-2345`. | P1A, P1C |
| FR-INV-14 | P1 | **Import from photos** (opt-in): receipts, packing slips, nameplates and serial stickers are read by the configured Helper model (§6.9.6a) into editable item proposals (`fathom/photo_import.py`, §5.10.2). Off until an admin turns on `photo_import` under Settings › Assistant; a minimum role (`photo_import_role` editor\|admin); only providers with `supports_images` (OpenAI, Anthropic, xAI, OpenAI-compatible incl. local servers); an optional `vision_model` overrides the model for photos. A model that refuses images is reported as 422 `images_unsupported`, never a 500. | Not configured or off → no entry; viewer → 403; a text-only model → 422 with the reason. |
| FR-INV-15 | P1 | **Consent and retention**: the destination (provider, label, model, host, local or internet) is shown before a photo is chosen; the user ticks a consent box naming it, and the server refuses a send whose consent does not match the destination it would use (400 `consent_required`, 409 `destination_changed`) or whose one-time `nonce` was already used (409 `consent_used`; the same on-disk claim as FR-IMP-17). Photos are re-encoded in the browser (JPEG, long edge ≤ 2000 px, which drops EXIF/GPS), sent in exactly one provider request per confirmation (the server never retries on its own; the tick is used up by the send, so a changed photo set, note or room needs a fresh tick, and every re-send is a button naming the destination), held only in request memory and never written, logged, cached or returned. Each send counts against the daily cap. | No request before consent; one confirmation → one provider request (no automatic retry); after a send no image bytes exist under `FATHOM_DATA` or in the response. |
| FR-INV-16 | P1 | **Review, quantity and apply**: every proposal is editable before commit; apply is one revision (history source `photo-import`, one undo). Quantity uses `device.count`: units with their own serial or asset tag become separate devices; only the identical remainder is one device with `count` (absent when 1). Unit cost goes to `inventory.cost`, so the BOM shows qty Σ count and extended = cost × count. | SM58 ×6 with 2 serials → 2 devices + 1 device `count: 4`; BOM qty 6, extended 6 × unit cost. |

### 3.15 FR-PLN — Planning & BOM

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-PLN-01 | P0 | Status `planned | installed | spare | retired` on devices and cables; views, schedules and builds filter by state `as_built` (installed), `planned` (planned + installed), `all` (default; retired hidden unless `all`). | A build with `state=as_built` omits planned devices from maps and schedules. | W1, W2, W5 |
| FR-PLN-02 | P0 | Planned items render distinctly: dashed border (patch view, map), "planned" chip (tables). | QA visual. | W3, W5 |
| FR-PLN-03 | P0 | BOM: group by template id (else `manufacturer + model`, else `kind`); qty = Σ(count or 1); per device line cost = (`inventory.cost` if set, else template `cost`, else 0) × (count or 1); group `extended` = Σ line costs, `unit_cost` = extended/qty when every member has the same per-unit cost, else `null` ("varies"); per-status counts; cables grouped by medium + type with count and total length; totals per currency; CSV. Starter templates ship with `cost: null`. | Fixture BOM grand total = 6498.00 USD (4499 + 1999). | W2 |
| FR-PLN-04 | P1 | Bulk "Mark installed" for selected planned items. | Ops set `status: installed`. | W4 |

### 3.16 FR-AST — Troubleshooting assistant (Knox screenshot a)

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-AST-01 | P0 | Assistant panel: drawer (desktop/iPad) or full-screen sheet (phone); question box, 4 suggestion chips, transcript (session-local); opened by toolbar button and ⌘/Ctrl+J. | Opens via both; Esc closes. | W5 |
| FR-AST-02 | P0 | Deterministic pipeline (§5.10, §6.9): parse intent (type, symptom, discipline, targets, working references, room) → port-level upstream trace from each target → differential against working references → suspect segment → numbered checks from checklists (kinds, media, template `checks`) → optional suggestion. No network access needed. | Fixture, question "House sound is fine, but the livestream has no audio.": `paths[0].text == "Audio Rack 1 · Stream → ATEM Mini · Stream → USB Stream Out → Restream"`; `len(checks) ≥ 3`; `checks[0].text` contains "Audio Rack 1" and "Stream"; `intent.symptom == "no_audio"`, `intent.targets == ["restream"]`, `intent.working == ["main-speakers", "sub-x2"]`. | W6 |
| FR-AST-03 | P0 | "Update the map?" card: the answer may carry `suggestion {text, ops, base_revision}`; Yes commits the ops through the normal pipeline (undoable), No dismisses; if the doc revision moved since `base_revision`, the UI re-asks before committing. | Yes on the fixture answer sets `atem-mini` port `analog-in-1` note to `Stream feed: Audio Rack 1 → ATEM Mini · check Audio tab`. | W6, W5 |
| FR-AST-04 | P0 | Trace questions ("how does the sound board get to the subs", "what feeds Samsung TV - 1") return `intent.type = "trace"` with paths and no checks. | "What feeds Samsung TV - 1?" returns a path through `video-converter` and `atem-mini`. | W6 |
| FR-AST-05 | P1 | Locate/describe questions ("where is the spare ULXD4D", "what is on Audio Rack 1 input 3"). | Answers include location/rack and port label "Wireless 1". | W6 |
| FR-AST-06 | P0 | Path chips are buttons: click selects the device/port and emits `highlight` for the whole path (patch view dims others; Map view via postMessage). | Clicking a chip selects that device in the inspector. | W5 |
| FR-AST-07 | P0 | Optional LLM bridge (OpenAI-compatible `POST {FATHOM_LLM_URL}/chat/completions`), configured by env (`FATHOM_LLM_URL`, `FATHOM_LLM_MODEL`, `FATHOM_LLM_API_KEY`, `FATHOM_LLM_TIMEOUT` default 20 s, `FATHOM_LLM_MAX_CONTEXT` default 24000 chars) or, since Phase 4, by the admin settings of FR-AST-10 (env still wins field by field). Grounding = question + traced subgraph + checks (§6.9.6). Output shown as "AI notes — verify against the system". The deterministic answer is always present; failures set `llm.error` and never fail the request. | Stub server → `llm.used == true` and `llm.text` non-empty; not configured → `llm.used == false` and no socket opened (T1 patches `urllib.request.urlopen` to assert). | W6 |
| FR-AST-08 | P0 | Unresolved entity names are reported with up to 3 search suggestions ("I couldn't find 'projector 2'. Did you mean: …?"). | `unresolved` non-empty for "projector 2 has no picture" on the fixture. | W6 |
| FR-AST-09 | P0 | CLI `fathom ask <project> "<question>" [--room R] [--json] [--no-llm]`. | Prints summary, path(s) and numbered checks. | W2 (CLI), W6 |
| FR-AST-10 | P0 | Multi-provider LLM adapter (`fathom/llm/`, §6.9.6a): `openai` (Chat Completions or Responses API), `anthropic` (Messages API), `xai` (Grok, OpenAI schema), `openai_compat` (any OpenAI-compatible server — Ollama, LM Studio, vLLM, llama.cpp — with a custom base URL). One `Message`/`ToolSpec`/`ToolCall`/`Reply` contract; tool calls normalised to dicts; stdlib `urllib` only; streaming optional. Server-level settings in `FATHOM_DATA/llm.json` + key in `llm-secrets.json` (0600), `FATHOM_LLM_*` env wins field by field; `FATHOM_LLM_URL` alone still means `openai_compat`. Admin routes under `/api/v2/llm/*` (§5.10 *Assistant settings*) and CLI `fathom llm show\|models\|test`. The key never appears in responses, logs, OpenAPI or the CLI. | `tests/test_llm_providers.py` (recorded fixtures per provider, socket guard), `tests/test_llm_settings.py` (file/secret round-trip, env precedence, roles, 400/502 paths, CLI). | P4A |
| FR-AST-11 | P0 | Grounded tool calling (Phase 4, §6.9.6 tool loop): when the LLM provider supports tools, the model answers only from read-only project tools — `search`, `trace`, `device`, `schedule`, `list_rooms`, `list_scenes`, `sop_page`, `attachment_text` — each result ≤ 6 kB; at most 6 rounds; `llm.tools` lists the calls made. The deterministic answer is computed first and never changes. | Campus fixture with the scripted fake provider (`FATHOM_LLM_FAKE`, test only): every tool returns project data; the loop stops at `finish == "stop"` or 6 steps; `use_llm: false` / unconfigured → the Phase 3 answer byte-for-byte (`tests/fixtures/assistant/golden-deterministic.json`). | P4B |
| FR-AST-12 | P0 | `web_lookup(query)` (one DuckDuckGo HTML GET, top 5 titles + URLs, 5 s timeout) is offered only when `llm.config.effective()["web_lookup"]` is true; off by default. | Off: the tool is absent from the tool list and no socket is opened (T1 patches `urllib.request.urlopen` / `socket`); on: 5 results parsed. | P4B |
| FR-AST-13 | P1 | Request context: `attachments: [att_id]` and `manual_text` (≤ 20 kB, sent as a user message prefixed "Reference text pasted by the user:"). Attachment content is reachable only through `attachment_text`, which checks the attachment belongs to the project (txt/md/csv read directly; PDF via `pdftotext` when installed, else `"(PDF text extraction unavailable)"`). | A `.txt` attachment is quoted; an id outside the project → tool error, request 404. | P4B |
| FR-AST-14 | P0 | Confirm-before-edit: the model proposes edits with `propose_changes` (typed `add_device` / `remove_device` / `connect` / `disconnect` / `move_device` / `set_field`); the answer carries `proposal {id, summary, ops, applicable, problems, expires}` instead of `suggestion`; nothing is written until `POST …/assistant/apply` (editor; 423 under the lock; one normal revision, history source `assistant`, undoable). Daily cap `daily_cap` LLM requests per server per UTC day (`<FATHOM_DATA>/llm-usage.json`); over the cap → deterministic answer with `llm: {used: false, reason: "cap"}`. | "add a second ULXD4D and patch it to input 5" on the campus fixture → `proposal.ops` = put `chapel-wireless-2` (template `shure-ulxd4d`) + put cable `c-0110` (`analog-out-1` → `ch-mixer:analog-in-5`, tag `A-053`); revision unchanged until `/apply`; `/apply` → revision + 1; restore undoes it; viewer `/apply` → 403. | P4B |
| FR-AST-15 | P1 | **Draft a room** (Phase 6, §6.9.5b; Knox *Quick setup* parity). `POST …/assistant` with `mode: "draft"` turns a free-text room description ("X32 with an S16 stage box, 4 ULXD wireless, 2 K12.2 on stands, ATEM Mini, QuickQ 10") into ONE proposal of `add_device` + `connect` changes through the normal confirm-before-edit path (FR-AST-14; no new apply route). The deterministic drafter `assistant_draft.draft(doc, text, room)` tokenises the description into mentions with quantities, resolves each to a library template, else a preset, else a bare vocabulary kind, and adds default links from the `SIGNAL_FLOW` table **using only ports that exist on the resolved template / preset**; a link with no matching free port is listed in `note`, never forced. At most 40 changes per draft (devices first, the rest named in `note`). Nothing is written until `/apply`. | `tests/test_assistant_draft.py`: the example → 10 devices + 11 cables (ULXD4D 1–4 → X32 Mic In 1–8, S16 AES50 A → X32 AES50 A, X32 XLR Out 1–2 → K12.2 1–2; "QuickQ 10" → `chamsys-quickq-10`); "Zork 7 stage box" → the `generic-stagebox` preset, and "X32 with a stage box" leaves the generic stage box unpatched with a note; `tests/test_library_church.py::StageBoxes`: "AES50 stage box" / "analog snake" / "digital snake" pick their presets, "48x16 AES50 stage box" → a free-standing 48 × 16 box (`rack.height` 2) linked over AES50, "24-channel analog snake" → 24 channel pairs patched analog into the console; every cable op's port exists on its device's template; "16 ULXD4D, 16 K12.2, 16 SM58, X32" → exactly 40 changes; `/apply` adds the devices in the chosen room. | P6B |
| FR-AST-16 | P1 | Draft contract: `room` is required in draft mode (400 `room_required`, also for an unknown room; id, name or code accepted); `Answer.draft = {recognised: [{text, count, kind, label, template\|preset?}], unknown: [str], note}` always present in draft answers; unknown mentions are listed, never invented (nothing recognised → no `proposal`, summary says so). `Answer.intent.type == "draft"`. | `{"question": …, "mode": "draft"}` → 400 `room_required`; "a frobnicator 9000 and three widgets" → `draft.unknown == ["frobnicator 9000", "widgets"]`, no `proposal`; `mode` other than `ask`/`draft` → 400. | P6B |
| FR-AST-17 | P1 | Draft with a model: the system prompt gets a DRAFT MODE line naming the room and the tool `draft_room(devices: [{text, model?, kind?, count?, role?, inputs?, outputs?}], room)` runs `assistant_draft.from_items` (same resolver as FR-AST-15) and tells the model to pass the changes to `propose_changes`; the tool's `recognised`/`unknown`/`note` feed `Answer.draft`. No proposal from the model (cap, error, nothing proposed) → the deterministic draft is proposed with note "Drafted from your description". `use_llm: false` → deterministic. | Fixtures `tests/fixtures/assistant/draft-church-basic.json` (draft_room → propose_changes → 13 ops applied) and `draft-unknown.json` (draft_room only → no proposal, unknown listed), socket guard; `build_messages` in draft mode contains `DRAFT MODE` and the room id, ask mode does not. UI: `tests/test_ui_assistant.py::AssistantDraft`. | P6B |

### 3.17 FR-TRC — Tracing

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-TRC-01 | P0 | Port graph (§6.9.3): cable edges (direction from→to; both ways when `bidirectional` or both ports `io`), device internal edges by routing mode and `carries` intersection, overlay route edges (Dante subscriptions, console patch, Videohub crosspoints). | Unit tests on the fixture. | W6 |
| FR-TRC-02 | P0 | Discipline filter: only edges whose medium carries the discipline; internal edges need both ports' media to carry it. | Video trace from `samsung-tv-1:sdi-in-1` reaches `atem-mini:hdmi-in-1` but not `atem-mini:analog-in-1`. | W6 |
| FR-TRC-03 | P0 | Upstream, downstream and A→B search (depth 24, limit 50, simple paths), path text rendering §6.9.4. | Unit test. | W6 |
| FR-TRC-04 | P0 | `GET …/trace` and CLI `fathom trace <project> <dev[:port]> [<dev[:port]>] [--discipline D] [--up]`; v1 card-level functions unchanged. | `tests/test_fathom.py` still passes; port-level CLI prints hops. | W6, W2 |
| FR-TRC-05 | P0 | Patch view "Trace from here" highlights reachable ports/cables (client-side using the same algorithm on the doc; overlay routes included when loaded). | Harness: downstream audio trace from `audio-rack-1:analog-out-4` highlights exactly cables c-0011, c-0013, c-0014, c-0015. | W3 |

### 3.18 FR-SRCH — Search

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-SRCH-01 | P0 | Search devices (name, code, aliases, manufacturer, model, serial, asset tag, note), ports (name, label, note), cables (tag, label, signal, note), interfaces (ip, mac, hostname), networks (name, id, VLAN, subnet, protocol), rooms, racks, floor plans, attachments (name), SOP pages. Every hit carries `status` (§5.11). Known limits: the query must be a field value, so `vlan 20` does not match a network (`20` does); `model-core.searchLocal` (offline) indexes no SOP pages. | `10.20.0.40` finds the `atem-mini` interface; `20` ranks network `av-dante` first (match `vlan`). | W6, SEARCH |
| FR-SRCH-02 | P0 | Search palette (⌘/Ctrl+K, `#app-search`; §6.13.6): a dropdown under `#app-search` at md/lg, a full-screen sheet at sm; a category select (`CATEGORIES`: All, Devices, Inventory, Rooms, Racks, Ports, Cables, Networks, Plans, Procedures, Files); results grouped by kind (6 per group in All, 50 in a single category); recents (`fathom.ui.recent.<project>`) and, in All, a *Go to* list of sections when the query is empty; arrows + Enter navigate to `targetFor(hit)` (device → `devices/<id>`; port → `devices/<dev>/ports?sel=port:…`; cable → `schedules/cables?sel=cable:<id>`; interface → `devices/<dev>/network?hl=<iface>`; network → `settings/networks?hl=<id>`; room → `rooms/<id>`; rack → `racks/<id>`; floor plan → `plan/<id>`; attachment → `devices/<dev>/files?hl=<id>`; page → `sop?page=<slug>`; Inventory category → `inventory?sel=device:<id>&sec=inventory`). Viewers see no draft pages. | Keyboard navigation works at three sizes. | W5, SEARCH |
| FR-SRCH-03 | P0 | Offline fallback `searchLocal` with the same hit shape (§5.11); the palette wraps it in `search-core.augmentLocal`, which adds network hits (same fields as `fathom/search.py`) and `status` on every hit. | Works with the network disabled. | W5, SEARCH |
| FR-SRCH-04 | P0 | Ranking: exact (100) > prefix (80) > token (60) > substring (40) > fuzzy, edit distance 1 on tokens ≥ 4 chars (25); ties by kind order device, port, cable, interface, network, room, rack, floorplan, attachment, page (`fathom.search.KIND_ORDER` = `search-core.KIND_ORDER`), then title. | "atem" ranks `ATEM Mini` first; networks do not reorder other hits. | W6, W5 |
| FR-SRCH-05 | P0 | Short-code match: when `search-core.isShortCodeQuery(q)` (`^[A-Za-z0-9]{4}-?[A-Za-z0-9]{4}$`) the palette also calls `api.lookupCode(q)` in parallel with the text search; a 200 prepends the device hit `{kind: 'device', id, title: name, subtitle: 'Code XXXX-XXXX · <room>', score: 100, match: 'code'}` (`search-core.codeHit`, deduped by id); 404 or offline adds nothing. Offline, `augmentLocal` adds the same hit for a device whose `short_code` equals the query. | `abcd-2345` leads with `foh-cl5` when the lookup answers; an unknown code shows the text results only. | P1C |

### 3.19 FR-HIST — History & concurrency

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-HIST-01 | P0 | Every successful write creates revision N+1 with UTC time, author, summary, source (`put|changes|restore|migrate|import|files|cli`), touched entity refs. | Three writes → three history entries. | W1 |
| FR-HIST-02 | P0 | View any revision read-only (nearest snapshot + ops replay) and restore it as a new revision. | Restoring rev 2 makes the doc content equal to rev 2 (except `revision`), with a new revision number. | W1, W5 |
| FR-HIST-03 | P0 | `ETag: "r<rev>"` on GET; full PUT needs `If-Match: "r<rev>"` or body `base_revision`; missing → 428. | Test. | W1 |
| FR-HIST-04 | P0 | Stale PUT whose touched refs do not intersect refs touched since the base revision is rebased and accepted (`rebased: true`); intersecting → 409 with `conflicts`. | Two-client test. | W1 |
| FR-HIST-05 | P0 | `POST …/changes` (ops + base_revision) follows the same rule. | Test. | W1 |
| FR-HIST-06 | P0 | Client conflict UI: banner "Someone else changed <names>"; **Reload** (drop my pending ops for conflicting refs, re-apply the rest on fresh doc) or **Keep mine** (resend all with the current revision as base). | Manual two-tab QA. | W5 |
| FR-HIST-07 | P1 | Diff between two revisions (added/removed/changed refs) in the History view. | Shows changed device ids. | W1, W5 |
| FR-HIST-08 | P0 | Snapshot every 25 revisions and at revision 1; history files are append-only. | Storage layout test. | W1 |

### 3.20 FR-USER — Users, roles, sessions

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-USER-01 | P0 | Roles admin > editor > viewer > none (matrix §5.2); per-project overrides P1. `none` holds no project role (an inventory-only account, FR-AIM-05): no project is visible without a per-project override, other viewer routes answer 403, and the app shell still loads. | Viewer PUT → 403. | W1 |
| FR-USER-02 | P0 | `<data>/users.json`; PBKDF2-HMAC-SHA256, 600 000 iterations, 16-byte salt, stored `pbkdf2_sha256$600000$<b64 salt>$<b64 hash>`; `hmac.compare_digest`. | File never contains a plaintext password. | W1 |
| FR-USER-03 | P0 | `/login` page; `POST /api/v2/session` sets `fathom_session` (HMAC-SHA256 signed, HttpOnly, SameSite=Lax, Secure on HTTPS, Max-Age 14 days, Path = app root); logout clears; password change bumps `epoch` (other sessions invalid). | Tests. | W1, W5 |
| FR-USER-04 | P0 | HTTP Basic still accepted for users.json users and `FATHOM_AUTH` users. | `curl -u` works. | W1 |
| FR-USER-05 | P0 | `FATHOM_AUTH="u:p[,u2:p2]"` users are admins, in memory only. Auth is on iff `FATHOM_AUTH` is set or users.json has ≥ 1 enabled user; when off, every request acts as an admin named `local`. | Tests both modes. | W1 |
| FR-USER-06 | P0 | `FATHOM_PUBLIC_VIEW=1` keeps `/p/**`, `/builds/**` public. | Test. | W1 |
| FR-USER-07 | P0 | CLI `fathom user add <name> [--role R] [--inventory-role I] [--password-stdin]`, `list`, `passwd <name>`, `role <name> <role>`, `inventory-role <name> <role\|default>`, `remove <name>`. | CLI test with a temp data dir. | W2, W1 |
| FR-USER-08 | P0 | Admin UI: list, add, disable/enable, reset password, set role. | Manual QA. | W5 |
| FR-USER-09 | P1 | Share links: `POST …/shares` → token; `/s/<token>/…` mirrors `/p/<project>/…` read-only; revocable; optional expiry. | Revoked token → 404. | W1, W5 |
| FR-USER-10 | P1 | Login throttling: 5 failures per (IP, username) in 5 min → 429 for 5 min (per process). | Test. | W1 |
| FR-USER-11 | P1 | **Invite links** (no e-mail): admins create one-time links (`POST /api/v2/invites` → `url`, `fathom invite create`), stored in `<data>/invites.json` with role, per-project overrides, creator, expiry (default 72 h) and `used_by`/`used_at`. `GET /invite/<token>` (public page `invite.html` + `invite.js`) asks `GET /api/v2/invites/<token>/check` and posts username + password to `…/accept`, which creates the user, marks the invite used and sets the session cookie like a login. Accepting with login off creates the first user (that is how an admin bootstraps logins). Expired entries are pruned on list; revoked / used / expired → 404 `invalid_invite`; accept attempts are throttled per (IP, token) like logins. | `tests/test_invites.py`. | P2A |
| FR-USER-12 | P1 | **Editing lock**: `settings.locked` (+ server-stamped `locked_by`, `locked_at`). While locked, `POST …/changes` and `PUT /api/v2/projects/<n>` answer **423** `{"error", "code": "locked", "details": {"locked_by", "locked_at"}}` unless the request is the lock change itself (only `settings/locked*` touched). Any editor may unlock (the lock prevents accidents, not people). Covers the model editors only: builds, problem reports, SOP pages and file uploads are unaffected. `GET /api/v2/projects` entries carry `locked`, `locked_by`, `locked_at`. | `tests/test_lock.py`. | P2A |
| FR-USER-13 | P1 | **Suggest an improvement**: problem reports carry `kind ∈ problem \| suggestion` (§5.16); suggestions are optionally forwarded as JSON to `settings.suggest_url` / `FATHOM_SUGGEST_URL` (5 s timeout, failures logged, `forwarded` flag) and listed server-wide for admins at `GET /api/v2/suggestions`. | `tests/test_suggestions.py`. | P2A |
| FR-USER-20 | P1 | **Two-step sign-in (TOTP)**: RFC 6238 (HMAC-SHA1, 6 digits, 30 s steps, ±1 step), a 160-bit base32 secret per account in `users.json` `mfa {secret, enabled, since, recovery [sha256], last_step}`; a code's step is accepted once. Ten single-use recovery codes `xxxxx-xxxxx`, stored hashed, shown once. Only users.json accounts; `FATHOM_AUTH` accounts are exempt (break-glass) and nothing changes with login off. | `tests/test_mfa.py` (RFC vectors, reuse, recovery). | P2-18 |
| FR-USER-21 | P1 | **Enrolment** from the account menu *Two-step sign-in…* (and the login page): `POST /api/v2/me/mfa` → secret, `otpauth://` URI and its QR (`fathom/qr.py`); `…/confirm {code}` turns it on and returns the recovery codes; `…/recovery {code}` replaces them; `DELETE … {code}` turns it off unless the role requires it (409 `mfa_required_by_role`). | `tests/test_mfa.py`, `tests/test_ui_mfa.py`. | P2-18 |
| FR-USER-22 | P1 | **Login**: with MFA on, a correct password answers `{mfa_required, ticket}` (HMAC-signed with a key derived from the session secret, so never a session; 5 minutes; bound to the user and the session epoch) and no cookie; `POST /api/v2/session/mfa {ticket, code}` takes a TOTP or recovery code and sets the cookie. Wrong codes count toward the FR-USER-10 throttle. **Required roles**: `settings.mfa.required_roles` (inventory roles, default `admin`, `manager`; a server admin counts as `admin`); until such an account enrols, every request except the session, `/api/v2/me/mfa*`, `/login` and static files answers 403 `mfa_enrol_required`, and app pages redirect to `/login?enrol=1&next=…`. `FATHOM_MFA_REQUIRED=0` switches the requirement off server-wide (enrolled accounts keep MFA). | An admin without MFA must enrol before reaching anything else; a second login asks for the code (`test_ui_mfa`). | P2-18 |
| FR-USER-23 | P1 | HTTP Basic is refused (401 `mfa_required`) for an account with MFA on; scripts use an account without it, or `FATHOM_AUTH`. | `tests/test_mfa.py`. | P2-18 |
| FR-USER-24 | P1 | **Admin recovery**: *Reset MFA* in Settings › Users (`PATCH /api/v2/users/<n> {mfa: false}`), `fathom user mfa-reset <name>` and the Helm value `admin.resetMfa` remove the secret and recovery codes and bump the session epoch (signed out everywhere); a required role enrols again at the next sign-in. `fathom user list` marks accounts with ` mfa`. | `tests/test_mfa.py` (CLI and PATCH). | P2-18 |
| FR-USER-25 | P1 | **OIDC sign-in** (Entra ID first) when `FATHOM_OIDC_ISSUER` and `FATHOM_OIDC_CLIENT_ID` are set (`FATHOM_OIDC_CLIENT_SECRET`, `FATHOM_OIDC_SCOPES` default `openid profile email`, `FATHOM_OIDC_USERNAME_CLAIM` default `preferred_username`, `FATHOM_OIDC_LABEL` default "Sign in with Microsoft"): authorization code flow with PKCE (S256), `state`, `nonce` and the verifier in a signed 10-minute HttpOnly cookie `fathom_oidc` (Path `/auth/oidc/`); redirect URI `<FATHOM_PUBLIC_URL or request root>/auth/oidc/callback`. Password sign-in stays. | `tests/test_oidc.py` against a local fake provider. | P2-19 |
| FR-USER-26 | P1 | Discovery and JWKS over HTTPS only (plain HTTP for loopback issuers), 10 s timeouts, no redirects, cached an hour (JWKS refetched for an unknown `kid`, at most once a minute); the discovery `issuer` must equal the configured one. The id_token must be **RS256** (any other `alg` refused) from an RSA key of 2048 bits or more, verified in the stdlib (PKCS#1 v1.5, SHA-256, constant-time compare), with `iss`, `aud` (and `azp` when several), `exp` / `iat` (±120 s), `nonce` and `sub` checked. | `tests/test_oidc.py` (`Tokens`, tampered tokens). | P2-19 |
| FR-USER-27 | P1 | **Account match**: the user whose `oidc_sub` equals `sub`, else the single user whose username or email equals the username claim (case-insensitive), which then stores `oidc_sub`. Never creates an account. Refusals redirect to `/login?sso_error=<code>`: `no_account`, `conflict` (that login is linked to another subject, or the name is ambiguous), `disabled`, `state`, `provider`, `token`. | An existing user signs in with the provider and is linked; an unknown user is refused (`test_ui_oidc`). | P2-19 |
| FR-USER-28 | P1 | An OIDC session (`am: "oidc"` in the signed cookie) is never asked for local two-step sign-in: MFA for these sign-ins is the provider's (Entra conditional access). | `tests/test_oidc.py`. | P2-19 |
| FR-USER-29 | P1 | Admin: Settings › Users column **SSO** (Linked) and *Unlink SSO* (`PATCH /api/v2/users/<n> {oidc_sub: null}`); CLI `fathom user oidc-unlink <name>`, `fathom oidc check` (settings, redirect URI, discovery and keys; never the secret); `fathom user list` marks linked accounts with ` sso`. The chart treats `FATHOM_OIDC_CLIENT_SECRET` as a secret variable. | `tests/test_oidc.py`. | P2-19 |

### 3.21 FR-MOB — Mobile, responsive, PWA

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-MOB-01 | P0 | Breakpoints (`router-core.layoutFor`, `BP = {md: 700, lg: 1100}`): **lg** ≥ 1100 px = section nav `#app-views` + docked drawer; **md** 700–1099 px (iPad portrait) = drawer as a right-hand sheet; **sm** < 700 px = section bar `#app-tabbar` (one `button[data-tab=<section>]` per `SECTIONS` entry the role may see), drawer as an 88dvh bottom sheet, explorer as a slide-in drawer, search and assistant full screen. Under `(pointer: coarse)` buttons, selects, chips, inputs, section buttons (`.app-sec`) and the `#app-views`/`#app-subnav` bars are ≥ 44 px; the subnav pills (`a.app-subtab`) are 36 px inside the 44 px bar (28 px on fine pointers). No view scrolls the page horizontally. | QA at 390×844, 820×1180, 1440×900; `test_ui_shell.py::test_sections_and_tab_bar`, `::test_no_page_hscroll_on_any_view`. | W5, SHELL |
| FR-MOB-02 | P0 | Editing works on iPad by touch in patch view, plans, racks, inspector; inputs ≥ 16 px font; hit targets ≥ 44 px under `(pointer: coarse)`. | QA on iPad Safari or Chrome touch emulation. | W3, W4, W5 |
| FR-MOB-03 | P0 | Viewer pages work on phones (map pinch-zoom, tap tips, stacked patch table, device pages). | QA. | W5 |
| FR-MOB-04 | P0 | `/manifest.webmanifest` (name "Fathom", short_name "Fathom", id "/", start_url "./", scope "./", display "standalone", theme_color `#0b1020`, background_color `#0b1020`, icons 192/512 PNG any + 512 maskable) and `apple-touch-icon` 180 PNG. | Chrome DevTools manifest pane shows no errors. | W1 |
| FR-MOB-05 | P0 | `/sw.js` (scope `/` or the app root): precache app shell (§6.10 asset list); network-first + cache fallback for `/p/**` navigations and `GET /api/v2/projects/<n>`; stale-while-revalidate for `/static/**`; never cache non-GET, `/api/v2/session`, `/login`, `/builds/**/*.zip`. Registered only when `window.isSecureContext`. | Offline reload of a visited `/p/<n>` on `http://localhost` works. | W1, W5 |
| FR-MOB-06 | P0 | "Make available offline" per project: shell posts `{type: "fathom:prefetch", urls: [...]}` to the SW, which caches them and replies `{type: "fathom:prefetched", ok, failed}`. URL list = `GET /api/v2/projects/<n>/offline-manifest`. | Then offline navigation to a device page works. | W1, W5 |
| FR-MOB-07 | P0 | iOS quirks handled (FR list in §6.11): `100vh`→`100dvh` fallback, safe-area insets, no hover-only affordances, canvas-only `touch-action: none` and `gesture*` prevention, pointer capture, non-selectable draggables, no `position: fixed` inputs under the keyboard. | QA checklist §6.11. | W3, W4, W5 |
| FR-MOB-08 | P0 | Offline editing: queued ops persist in `localStorage["fathom.pending.<project>"]` and flush on reconnect; banner shows the pending count. | DevTools offline, 2 edits, online → exactly one new revision. | W5 |

### 3.22 FR-EXT — Extensibility

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-EXT-01 | P0 | Importer registry `fathom.plugins`: built-ins registered on import of `fathom.parsers`; plugin modules (`*.py`, packages) in `FATHOM_PLUGINS` dirs (os.pathsep-separated) are imported and their `register(api)` called; any exception is caught, logged to stderr and listed in `/api/v2/meta` `plugins_errors`. | A temp plugin dir registering importer `dummy` makes it appear in `/api/v2/meta` `importers`. | W2 |
| FR-EXT-02 | P0 | Plugin API object: `api.version` (str), `api.register_importer(Importer)`, `api.register_template_dir(path)`, `api.register_checklist_dir(path)`. | Test. | W2 |
| FR-EXT-03 | P0 | Library extension dirs (`FATHOM_LIBRARY`) and checklist extension dirs (`FATHOM_CHECKLISTS`, plus plugin-registered) are merged at load. | An extra checklist file changes the assistant's checks for its kind. | W2, W6 |
| FR-EXT-04 | P0 | `/api/openapi.json` (OpenAPI 3.1) documents every route registered in `server.py`; `/api/docs` renders it as HTML (no third-party JS). | Test enumerates the route table and asserts each path+method is in the spec. | W1 |
| FR-EXT-05 | P0 | `fathom plugins` lists importers (kind, label, mode, source module) and plugin errors. | CLI test. | W2 |

### 3.23 FR-EXP — Exports & builds

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-EXP-01 | P0 | Build package layout per §5.9. | `tests/test_exports.py` lists the files for campus-demo. | W2 |
| FR-EXP-02 | P0 | v0.2 artifacts keep their names and semantics: `index.html`, `diagram.svg`, `patch-sheet.csv` (v1 columns), `project.json` (now v2), `build-notes.txt`, `<run>.zip`, optional `report.pdf`, `diagram.png`. | `fathom selftest` v0.2 checks pass. | W2 |
| FR-EXP-03 | P0 | Options: `state` (`as_built`, `planned`, `all`), `rooms` (subset), `pdf`, `png`. | API test with `rooms: ["main"]` builds only that room folder. | W2, W1 |
| FR-EXP-04 | P0 | Device pages use relative links; QR codes encode `<public_url>/p/<project>/d/<device>` where public_url = `settings.public_url` or `FATHOM_PUBLIC_URL` or (server builds) the request's scheme+host+script root; none → no QR, with a build note. | Test both branches. | W2 |
| FR-EXP-05 | P1 | `report.html` (print-oriented: maps, patch tables, schedules, and a *Console channels* section — `render_html.render_console_report_section`, one `<article class="console-report" id="console-<device>">` per console with channels, the same Inputs / Buses / DCAs & mute groups / Racks tables as its device page, no trace buttons — alongside `console-channels.csv`) and `report.pdf` from it when Chrome is present. | With Chrome, `report.pdf` > 10 KB; `test_console_channels.py::Overlay::test_build_report_tables_and_csv`. | W2, W5 |
| FR-EXP-06 | P1 | **Patch canvas export** (Phase 5 P5C). `fathom/patch_svg.py` renders a room's patch canvas as a standalone SVG that mirrors `patchview.js` (one `<g class="card" data-device>` per device, one `<path data-cable>` per cable, ghost cards for cross-room ends, title block *project · room · scene · date*, discipline legend; geometry from `GEOM`, equal to `patchview-core.js` `GEOM`). Routes `GET …/rooms/<room>/patch.svg|png|pdf` (§5.9; `?scene=`, `?state=`, `?system=`; PNG `?width=` ≤ 6000, PDF `?paper=`/`?orientation=`); PNG/PDF go through `fathom/raster.py` (headless Chrome, 60 s) and answer 400 `chrome_missing` without a browser — SVG always works. The patch view's ⋯ More menu has an **Export** group (*Patch SVG*, *Patch PNG*, *Patch PDF*, *Print…*) of plain anchors with `download`; PNG/PDF grey out ("Needs Chrome on the server") after one HEAD probe per session. Builds write `rooms/<room>/patch.svg` for every room, plus `patch.pdf` with the `pdf` option and Chrome. | `tests/test_patch_export.py` (card/wire counts for campus-demo main, legend, unplaced devices, `?scene=`, 400 `chrome_missing`, HEAD without rendering, PNG > 5 kB and `%PDF` with `FATHOM_CHROME`, `GEOM` equality, build file); `tests/test_ui_pv.py::test_export_menu*`. | P5C |
| FR-EXP-07 | P1 | **Floor plan raster export** (Phase 5 P5C). `GET …/floorplans/<fp>.png|.pdf` (§5.7) rasterise `floorplan.plan_svg` with the same Chrome pipeline and errors as FR-EXP-06; `?runs=1` draws shared paths and cable runs (passed to `plan_svg` only once it takes `runs=`, P5A), `?scene=` and `?hide=` as the image route. Builds add `floorplans/<id>-runs.svg` next to each plain plan SVG once `plan_svg` supports `runs=`; the build notes say when they were skipped. | `tests/test_patch_export.py::ExportRoutes` (400 / HEAD / PNG for `fp-chapel`), `tests/test_exports.py` build layout (`-runs.svg` when supported). | P5C |
| FR-EXP-08 | P1 | Racks in builds: per rack `racks/<rack>-front.svg`, `-rear.svg`, a both-faces SVG with images `racks/<rack>.svg` and the rack page `racks/<rack>.html` (relative links); device pages link their Rack line to it; `report.html` has a *Racks* section (§5.9). | `tests/test_rack_builds.py`. | — |

### 3.24 FR-QR — QR codes

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-QR-01 | P0 | Stdlib encoder `fathom/qr.py`: byte mode (UTF-8), EC L/M/Q/H, versions 1–40, smallest fitting version by default, mask chosen by ISO/IEC 18004 penalties (N1=3, N2=3, N3=40, N4=10) or forced; SVG with 4-module quiet zone. | Appendix C vectors match bit-for-bit with `mask=2, ecl="M"`; Reed–Solomon self-check (all syndromes zero) on 200 random payloads. | W2 |
| FR-QR-02 | P0 | `GET /api/v2/projects/<n>/qr/<device>.svg`; QR in inspector, device pages, builds (`qr/<device>.svg`); label sheet QR P1. | SVG parses as XML; module count = 17 + 4·version. | W2, W1, W5 |
| FR-QR-03 | P1 | **Device labels at true size for the Brady M511** (300 dpi thermal-transfer; prints from Brady Express Labels / Brady Workstation, not a browser). `fathom/labels.py` (stdlib, pure): `PRESETS` in this order — `m511-1x0.5` 25.4×12.7 mm (M4-47-422 / M4-47-483 / M5-17-351, **default**), `m511-1x1` 25.4×25.4 (M4-49-422 / M4-49-498), `m511-1x2` 25.4×50.8 (M4-60-483 / M4-60-428 / M5-20-351), `m511-0.5x1` 12.7×25.4 (M4-131-499), `m511-1.9x1` 48.26×25.4 (M5-78-492), `m511-cont-1.5` continuous 38.1 mm tape, label 50.8 long (M5C-1500-*), `m511-cont-1` continuous 25.4 mm tape, label 38.1 long (M5C-1000-*); each `{id, label, width_mm, height_mm, parts, continuous}`. `device_label_svg(doc, device, preset, base_url)`: root `width="<w>mm" height="<h>mm" viewBox="0 0 <w·300/25.4> <h·300/25.4>"` (300 dpi units, rounded); QR (`qr.encode`, EC M, one quiet module) on the left sized to the height minus 1.5 mm margins when the label is wide (`1x0.5`, `1.9x1`), on top with the text below otherwise (`0.5x1`, `1x1`, `1x2`, continuous); big line = the dashed short code (`schema.format_short_code`) in `ui-monospace, Menlo, monospace` sized to fit (≈ 0.6 em per character), else the device id; then the name (`system-ui, sans-serif`, truncated with `…`), then `room · location` smallest; black on white, no external fonts, text XML-escaped. The QR encodes `<base>/c/<code>` when the device has a short code (and this build formats them), else `<base>/p/<project>/d/<id>`. | `test_labels.py`: seven presets in order, root attributes per preset (`m511-1x0.5` → `viewBox 0 0 300 150`), QR inside the label, `&`/`<` escaped, URL branches. | P1B |
| FR-QR-04 | P1 | Delivery: `label_sheet_html` — self-contained printable page (`@page { margin: 10mm }`, header *Print at 100 % — <preset label> (<w>×<h> mm)*, each label an inline SVG at true size in `div.label[data-device][data-url]` with a hairline border and `break-inside: avoid`; satisfies the file CSP: inline styles only, no scripts or external resources); `labels_csv` — RFC 4180 (CRLF) `device_id,short_code,name,room,location,url,kind,manufacturer,model` for Brady Workstation data import; `labels_zip` — `README.txt` (preset, size, parts, "import SVG/PNG into Brady Express Labels or Brady Workstation; print at 100 %"), `labels.csv`, `<device_id>.svg` per device and `<device_id>.png` (300 dpi) per device when `export.find_chrome()` finds a headless Chrome (skipped silently otherwise); `select_devices(doc, ids, room, state)` — explicit ids in the given order, else a room, else every non-`auto` device sorted by room name then device name, filtered by `status` when `state` is given. Routes §5.8 (`GET /api/v2/labels/presets`, `GET /api/v2/projects/<n>/labels/devices`); every build writes `device-labels.html` (§5.9, default preset, all devices in scope). | Routes: presets, html, csv, zip, svg (400 unless exactly one id), 400 `bad_preset`, viewer allowed; `test_exports.py` build file list. | P1B |
| FR-QR-05 | P1 | Schedules › Labels: section **Device labels** under the cable-label controls (§6.7) — preset select, scope (all devices / this room / selected devices with a filterable picker), **Preview** (new tab), **Download ZIP**, **Download CSV** as plain links to the §5.8 route; for sheet presets a *Start at label* input (FR-QR-07); stacks at < 700 px with full-width buttons and 40 / 44 px targets. | `test_ui_sch.py::test_device_labels_section`. | P1B |
| FR-QR-07 | P1 | **Avery 5160 / 8160 sheet** (preset `avery-5160`, `printer: "sheet"`, after the seven Brady presets): US Letter 215.9×279.4 mm, 3 columns × 10 rows of 66.675×25.4 mm (2⅝″×1″) labels, left margin 4.7625 mm, top margin 12.7 mm, pitch 69.85 × 25.4 mm, corner 1.5875 mm, 30 per page; every preset carries `printer` (`brady-m511`\|`sheet`), `margin_mm` (1.5 Brady, 2.0 sheet) and `sheet` (geometry above, or `null`). `sheet_slots(preset)` gives the slot rectangles in mm, row-major. `sheet_pages_svg(doc, devices, preset, base_url, project, skip=0, guides=False)` → one SVG per page, root `width="215.9mm" height="279.4mm" viewBox="0 0 215.9 279.4"` with `data-preset`, `data-page`, `data-labels`; each label is the FR-QR-03 layout as a nested `svg.label[data-device][data-url][data-slot]` placed at its slot (4-decimal mm); `skip` leaves the first *n* slots of page 1 empty (reusing a partly used sheet). `label_sheet_html` for a sheet preset: `@page { size: 215.9mm 279.4mm; margin: 0 }`, one `div.page` per sheet, an on-screen print hint and die-cut guides that are hidden in print; no scripts. `labels_zip`: README (Avery parts, "print at 100 % / Actual size, margins None"), `labels.csv`, `labels.html`, `sheet-<n>.svg` per page and `<device_id>.svg` per device (no PNGs). `skip` is valid 0..29 for sheet presets only (`check_skip`). Builds also write `device-labels-avery-5160.html`. The UI groups the preset select into *Brady M511 cartridges* / *Sheet labels* and shows **Start at label** (1–30, → `skip`) for sheets. | `test_labels.py` (`AverySheet*`: geometry, slots, skip, HTML print CSS, zip, `bad_skip`); `test_ui_sch.py::test_device_labels_avery_sheet`. | — |
| FR-QR-06 | P1 | `GET /api/v2/projects/<n>/qr/rack/<rack>.svg` encodes the public rack page, or its share-link mirror with `?share=` (§5.8.3); the rack page shows it. | `tests/test_rack_routes.py`. | — |

### 3.25 FR-IMP — Importers

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-IMP-01 | P0 | Yamaha/Dante/Waves importers keep behavior, are registered in the registry, and are lifted into the overlay (devices, detail, routes, port labels, interfaces). | RRC overlay has > 200 `dante` routes. | W2 |
| FR-IMP-02 | P0 | Dante Device Info table paste: `Primary Address` / `Secondary Address` columns → overlay interfaces (role primary/secondary, protocol dante). | Sample paste in `fathom/samples/campus-demo/exports/dante/device-info.txt`. | W2 |
| FR-IMP-03 | P0 | ETC Eos CSV export: blocks `START_<NAME>` … `END_<NAME>` with a title row; patch from `CHANNELS` (alias `PATCH`) block columns `CHANNEL, FIXTURE_TYPE, ADDRESS, LABEL` (+ `PROPORTION, CURVE` ignored); `FIXTURES` block gives footprint = max(`PARAMETER_ADDRESS_OFFSET`)+1 per `FIXTURE_TYPE_NAME`; ADDRESS accepts absolute (`1025`), `u/a` and `u.a`. | Sample yields fixtures with universe/address/footprint. | W2 |
| FR-IMP-04 | P0 | USITT ASCII 3.0 (`.asc`): records are lines; delimiters tab, space, `, / ; < = > @`; keyword match on first 10 chars, case-insensitive; `PATCH page chan dim level …` triplets; channel 0 = unpatched; dimmer = absolute DMX address; `ENDDATA` stops; `$`/`$$` records and `!` comments ignored. | Sample with `Patch 1 5<8@100 2<9@100` yields channel 5 → 1/8, channel 2 → 1/9. | W2 |
| FR-IMP-05 | P0 | Lightwright/Vectorworks instrument-schedule text (tab or comma, header row, any order, case-insensitive): Channel, Dimmer | Address | Absolute Address | DMX, Universe, U Address, Universe Address (`u/a`), Instrument Type | Fixture Type | Type, Position, Unit | Unit Number, Purpose, Color, Mode, Footprint, Label. | Sample yields position/unit/purpose. | W2 |
| FR-IMP-06 | P0 | Lighting contribution: match existing devices by `dmx.channel` = Channel, then by name = Label; unmatched → auto fixture devices (kind `fixture`, room = import room, `auto: true`, `source: "eos"`) in the overlay only; "Promote" persists via ops. | Overlay device count equals unmatched fixtures. | W2 |
| FR-IMP-07 | P0 | Blackmagic Videohub protocol dump (text as received on TCP 9990): blocks `HEADER:` … blank line; parse `VIDEOHUB DEVICE:` (`Model name`, `Friendly name`, `Video inputs`, `Video outputs`), `INPUT LABELS:`, `OUTPUT LABELS:`, `VIDEO OUTPUT ROUTING:`; ignore unknown blocks/lines; zero-based numbers → ports `sdi-in-<n+1>` / `sdi-out-<n+1>`; labels → overlay port labels; routing `o i` → overlay route `sdi-in-<i+1> → sdi-out-<o+1>`; target device = import `device`, else match by friendly name, else auto device from the Videohub template. | Sample (20×20) yields 40 labels and 20 routes. | W2 |
| FR-IMP-08 | P0 | Generic CSV one-shot importer (devices or cables, detected by headers §5.7.4): `POST …/imports/preview` returns ops + warnings, never writes; the client commits. | Preview of the campus-demo `devices.csv` yields `put` ops for new devices and `merge` ops for existing ids. | W2, W1 |
| FR-IMP-09 | P2 | ATEM Software Control settings XML: `<Input id shortName longName externalPortType>` → overlay port labels on the ATEM device (inputs by index). | Sample XML yields labels. | W2 |
| FR-IMP-11 | P1 | ChamSys MagicQ head-list CSV (Patch → View Heads → Print Window → Create CSV, or the legacy EXPORT HEADS file `Headno, Headname, Dmxno, Headtype, Gel, Pinv, Tinv, Swap`): headings matched with MagicQ's own IMPORT HEADS synonyms, case-insensitive; delimiter = first `,` / `;` / tab; DMX `u-aaa`, `u/a`, `u.a`, absolute, or in-universe with a `Universe` column; `virtual`/blank = unpatched (noted, skipped); `Headtype` `Manufacturer_Model` split unless a Manufacturer column exists; overlaps and runs past 512 noted. Contribution as FR-IMP-06 with `source: "magicq"`, ids `mq-<head>`, and name matching only for head names that are unique in the file. A `.shw` show file (undocumented format) is refused with 422 and export instructions. | Samples yield heads with universe/address/footprint/mode. | — |
| FR-IMP-12 | P1 | Generic CSV templates and validation: importers may declare `templates` (+ `template(name, doc)`); `GET …/imports/templates/<kind>/<name>.csv` returns an example file (UTF-8 BOM, examples use the project's default room) that previews without errors; every row is validated and rows with problems are skipped and returned as `errors: [{row, column, value, message}]` (spreadsheet row numbers, the user's header text) and mirrored into `warnings`. | Template download → edit → preview → apply round-trip. | — |
| FR-IMP-13 | P1 | Rackula layouts (`POST …/racks/import`, FR-RACK-12, mapping §4.13.2) and NetBox device types (FR-LIB-08, §4.13.3), read with the stdlib YAML subset `parsers/mini_yaml.py`. | `tests/test_import_rackula.py`, `tests/test_netbox_devicetype.py`. | — |
| FR-IMP-14 | P1 | **Import documentation** (`fathom/doc_import.py`): drawing sets (PDF, multi-page), patch sheets, input lists and equipment lists (XLSX, CSV / TSV, text) and photos become device and connection **candidates**; nothing is written before the user selects them. Files: up to 8, 12 MB each, 14 MB together. | `test_doc_import.py`, `test_ui_doc_import.py` |
| FR-IMP-15 | P1 | **Local reading** (no model, always available to editors, also with the Helper off): XLSX through `zipfile` + ElementTree (shared / inline strings; DTDs refused), CSV with sniffed delimiter, text, PDF text per page through `pdftotext` (poppler-utils; pages without a text layer are reported). Tables are recognised by header aliases as input lists (channel, source, mic / DI, stage box → mic candidates wired to the stage box or the room's only console), connection lists (from / to device and port, medium, cable tag) or equipment lists (qty, make, model); text lines with `->`, `=>` or `→` become connections; loose mentions resolve through the library like Draft a room (FR-AST). Candidates link to existing devices by name, id or alias. Every candidate is a suggestion: a connection whose end the document does not state (an input list with no destination column, or a destination with a port but no device, so the console is assumed) carries `confidence: "low"` and `assumed: <reason>`, and the review starts it, and any other `low` one, unticked with an *assumed* / *check* tag (`doc-import-core.connectionKeep`); nothing is added without being ticked. | `test_doc_import.py::LocalRead`, `doc-import-core.test.mjs` |
| FR-IMP-16 | P1 | **Helper reading** (opt-in, `llm.json` `doc_import`, role `doc_import_role`): photos, scans and drawings without text go to the configured model as images (PDF pages rasterised at 100 dpi, at most 8 pages and 8 images per send) with the extracted text. The destination (provider, model, host, local or internet) is shown before files are chosen; for a multi-page PDF the user picks the pages and sees the exact scope (every file with its pages or sheets, the note, the room) before sending. | `test_doc_import.py::Helper`, `test_ui_doc_import.py::DocImportHelper` |
| FR-IMP-17 | P1 | **Consent per send**: the consent names the destination and the exact scope and carries a single-use nonce; the server refuses a missing consent (400), a changed destination (409 `destination_changed`), a changed scope (409 `scope_changed`) and a reused nonce (409 `consent_used`). One provider request per consent, never retried by the server or the client (also not without tools); a retry needs a new confirmation; any change of files, pages, sheets, note, room or settings clears the consent; every send counts against `daily_cap` (429 `cap`). Files are never stored or echoed. | `test_doc_import.py::Helper`, `test_ui_doc_import.py` |
| FR-IMP-18 | P1 | **Vectorworks and other formats**: `.vwx` is a proprietary binary without a public specification, so it is not parsed; it is recognised and answered with the export path (worksheets → *Export Worksheet…* as XLSX or CSV, sheet layers → *Export PDF…*, Spotlight / Lightwright data as CSV or the Eos importer). Legacy `.xls`, `.ods`, `.numbers` and DWG / DXF get their own export hints. Apply adds the selected devices (library template when matched) and cables (`from_text` / `to_text` when a port does not resolve) in one revision, history source `import`, one undo; already patched connections and unresolved ends are skipped and listed. | `test_doc_import.py::Readers`, `Routes` |
| FR-IMP-10 | P0 | Imports view: upload cards generated from registry metadata (label, help, accepts, folder), registered imports with Inspect/Remove, overlay summary with "Promote" for auto devices. | Manual QA. | W5 |

### 3.25a FR-DISC — Network discovery (on demand; passive by default, opt-in read-only active probes)

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-DISC-01 | P0 | A discovery **run** is started only by an explicit `POST …/discovery/runs` (editor). No scheduler, no always-on listener, no periodic polling anywhere; a run lasts `window` s (10–300, default 60) plus parsing and is killed by a hard time limit. One run per project at a time (409 `run_active`). Runs execute in-process (`jobs.py` thread pool) with live `status`, `progress`, `stage` and a bounded log; `DELETE` cancels and keeps partial results. | Tests: 409 on second start; cancel ends the run; time limit. | — |
| FR-DISC-02 | P0 | Probes are **passive**: UniFi (read-only HTTPS to the configured controller only), mDNS/DNS-SD (standard multicast queries; never a unicast packet to a Dante endpoint), LLDP/CDP (raw-socket listener; sends nothing), ARP (reads the host neighbour cache). Nothing writes to any device. Each probe declares `mode` (`passive` or `active`, FR-DISC-10), `maturity` (`experimental` / `tested` / `mature`), `default_enabled` and a `sends` note. Probes replay recorded payloads when `FATHOM_DISCOVERY_FIXTURES` is set. | Guard test: with sockets patched, a fixture-free run opens no outbound connection except to the configured UniFi host and mDNS multicast. | — |
| FR-DISC-03 | P0 | Correlation: observations merge into one entity by MAC, same-run IP, hostname / Dante name (normalised, generic names excluded) and serial; each entity lists sources, services, uplinks and evidence. Entity confidence: MAC 0.50 (else 0.25) + 0.20 for ≥ 2 sources + 0.15 named + 0.10 manufacturer/model + 0.05 serial; `high` ≥ 0.8, `medium` ≥ 0.5. Entities are matched against document devices using the signals of `dedupe.score_pair` (the entity rendered as a device; exact MAC / serial / IP / name / alias / Dante name / hostname and the differing-serial penalty, no fuzzy name similarity) with discovery's weights (MAC or serial 0.60, IP 0.30, name family 0.35 once, model 0.10 only with another hit, ×0.2 when both serials are known and differ): ≥ 0.60 `match`, ≥ 0.35 `possible`, else `new`; no MAC and no name → `unresolved`. | Tests from fixtures. | — |
| FR-DISC-04 | P0 | Topology: switch port tables (UniFi, SNMP MAC table) and LLDP/CDP neighbours (sniffed, UniFi, SNMP LLDP-MIB) become connections. LLDP/CDP/UniFi-LLDP/SNMP-LLDP 0.90, UniFi uplink/client table 0.85, LLDP + client agree 0.95, a single MAC learned on a port 0.60; a switch-to-switch link reported by both switches (consistent ports) is folded into one `uplink` row with the union of methods plus `mirrored`, confidence 0.95 and the peer port filled in; a port with several MACs is flagged `uplink` when one peer is infrastructure (switch/AP/gateway) else `unmanaged` (−0.2); peers behind an uplink are `via` rows. Connections with confidence ≥ 0.5 and both ends on known or proposed devices carry a proposed cable (`medium` dante/network by role, `type` cat6, `status` planned); existing cables between the same ports mark the row `exists`. Discovered VLANs/subnets become network findings, matched to document networks by VLAN then subnet. | Tests from fixtures. | — |
| FR-DISC-05 | P0 | Findings are promoted by hand (`POST …/findings/promote`): new entities → `put devices` (tags `discovered`, interfaces with `source: "discovery"`, `last_seen`), *merge into* → `merge` on the chosen device (interfaces added or refreshed, blanks filled, nothing overwritten), connections → `put cables`, networks → `put networks`; ignore decisions persist in `exports/discovery/decisions.json`. Re-running after promotion must produce no duplicates (promoted entities re-correlate as `match`, cables as `exists`). | End-to-end test. | — |
| FR-DISC-06 | P0 | The latest run is registered as an import of kind `discovery` (folder `exports/discovery/<run>`), so new entities with confidence ≥ 0.5, interfaces for matched devices and proposed links (routes kind `network`) appear in the overlay like any import. | Overlay test. | — |
| FR-DISC-07 | P0 | Settings per project under `settings.discovery` (`window`, `probes.<id>.{enabled, fields…}`). Secret fields (UniFi API key / password, SNMP community and v3 keys, QRC password) are written to `projects/<n>/discovery-secrets.json` (mode 0600), never to `project.json`, history or API responses (`<key>_set` flags only); run logs and error messages are redacted. `FATHOM_UNIFI_*`, `FATHOM_SNMP_*`, `FATHOM_YAMAHA_HOSTS`, `FATHOM_VIDEOHUB_HOSTS`, `FATHOM_QSYS_*` / `FATHOM_DISCOVERY_INTERFACE*` are server-wide fallbacks (an environment value never enables an active probe). Field types: `text`, `check`, `secret`, `select` (value must be one of `options`), `list` (hosts; comma / newline separated text or a JSON list, stored comma-joined, deduplicated). `POST …/discovery/test` checks one probe's settings (unsaved values allowed) without starting a run. | Tests. | — |
| FR-DISC-08 | P0 | Discovery view: Sources (mode, maturity, settings, Test, last run; active cards carry an *Off by default* chip while disabled and a one-line *What this sends to the device* note), Run (window, Run / Cancel, 1 s polling of progress and log, previous runs, an explicit note that nothing runs unless started here), Findings tabs *New devices / Matches existing / Connections / Networks & VLANs / Unresolved / Changes* (FR-DISC-11) with sources, confidence, evidence, Promote / Merge into / Ignore and bulk select; connections in cable-schedule columns. Inspector shows a *discovered* badge on discovery interfaces. Install hint when the `discovery` extra is missing. Responsive. | Smoke test; manual QA. | — |
| FR-DISC-09 | P1 | Deployment on a plain Ubuntu VM (ESXi): `deploy/fathom.service` runs gunicorn as the non-root `fathom` user with `AmbientCapabilities=CAP_NET_RAW CAP_NET_BIND_SERVICE` (and a matching `CapabilityBoundingSet`) so the LLDP listener and mDNS work without root; `setcap` on the venv's python is the documented alternative. `fathom discovery doctor [--seconds N] [--interface IF] [--json]` reports, without sending anything to a device: `CAP_NET_RAW` / `CAP_NET_BIND_SERVICE` and whether a packet socket opens, interfaces with MAC, addresses, 802.1Q VLAN id, link and promiscuous flag, and (default 35 s) whether LLDP / CDP frames from *other* hosts were heard — the test for ESXi *Promiscuous Mode = Accept*; exit 1 with advice when something is missing. | `tests/test_discovery.py::Doctor`. | — |
| FR-DISC-10 | P1 | **Active probes** are opt-in, read-only and host-scoped: SNMP (`snmp`, v2c / v3; `SNMPv2-MIB` system, `IF-MIB`, `BRIDGE-MIB` / `Q-BRIDGE-MIB` learned MACs per port and VLAN, `LLDP-MIB` neighbours, `ENTITY-MIB` chassis manufacturer / model / serial / firmware, VLAN names; GET / GETBULK of 10 OIDs, 20 ms apart, 5 s timeout, 2 retries, one switch at a time, 120 s per switch, never a SET), Yamaha SCP (`yamaha`, TCP 49280: `devinfo`, `sscurrent_ex`, `get … Label/Name`; ≤ 276 reads), Blackmagic Videohub (`videohub`, TCP 9990: reads the preamble the router sends on connect, writes nothing) and Q-SYS QRC (`qsys`, TCP 1710: `StatusGet`, `Component.GetComponents`, `Logon` only with credentials). Each declares `mode: active`, a maturity label, `default_enabled: false`, a `sends` note and `targets: "hosts"`; a probe without hosts is left out of the run (400 when nothing remains); runs record `mode` (`active` when any active probe took part) and `targets` (probe → hosts) and log that only those hosts are queried. Console connections pause 50 ms between commands, time out per read and have a 20 s budget per host; parse failures are per host. | Fixture tests (SNMP walk dumps, SCP / Videohub / QRC captures); guard test: with sockets patched, each active probe connects only to the listed hosts and, with no hosts, opens nothing; API test: targets, mode, SNMP-derived and mirrored connections. | — |
| FR-DISC-11 | P1 | **Run-to-run diff.** When a run finishes and an earlier completed run exists, the server computes a diff against the previous completed run (by id order) and stores it as `exports/discovery/<rid>/diff.json`; the run brief carries `diff: {against, counts}`. `GET …/discovery/runs/<rid>/diff[?against=<rid>]` recomputes it on request against any other completed run (default: the previous one), with both sides correlated against the *live* document so a promotion in between is not a change. Entities are paired by MAC (identity; several current hosts may share one previous host and vice versa), then serial, then Dante name / hostname / name (normalised, generic names excluded), then IP for MAC-less hosts only. Reported: `new_devices`, `missing_devices`, `moved` (same box, different switch / port; a controller's "behind port N" view and a switch's own port view of the same link are not a move), `changed` (IP, VLAN, hostname by first label, Dante name, name; blanks are not changes), `new_links`, `lost_links` (keyed by switch, canonical port and peer; `via` rows and ignored rows excluded), plus `counts`. No scheduler: "repeat runs" are runs a person starts later. The Discovery view shows a *Changes* tab with a prior-run picker. | `tests/test_discovery.py::RunDiff`, `::RunDiffApi`. | — |
| FR-DISC-12 | P1 | **Discovered connections in the report.** The build writes a *Discovered connections* section (and `discovered-connections.csv`) right after the cable schedule: the cable-schedule columns plus `Signal`, `Status`, `Confidence` (`level (nn%)`), `Sources` (probe methods), `Run`, `Note`. Rows come from cables promoted out of a run (marked `source: "discovery"` with a `discovery: {run, confidence, level, methods}` block; they follow the build's `state` and `rooms` like the cable schedule) and from the latest completed run's connections not yet promoted (`proposed`, `documented` when a hand-drawn cable matches, `observed` when not promotable; `via` and ignored rows excluded; room-scoped by either end). `BuildOptions.discovery` (default `true`; `fathom build --no-discovery`) leaves the section and CSV out; with no run and no promoted cable the section is omitted and a build note says so. | `tests/test_discovery.py::DiscoveredConnectionsReport`. | — |
| FR-DISC-13 | P2 | **Dante Domain Manager** (`ddm`, active, *experimental*, `targets: "url"`): one HTTPS POST of a read-only GraphQL `query` (domains → devices → identity, interfaces, rx / tx channels with subscriptions) to `<url>/graphql` with the API key as a bearer token; no `mutation`, nothing sent to Dante devices. Yields Dante name, MACs, addresses, manufacturer / product / version and the subscriptions as evidence (the preset-XML import remains the route to full Dante routing; the UI says so). Without a URL or key nothing leaves the host. Vendors without a documented read API (ATEM beyond the existing import, Allen & Heath, DiGiCo, Avid) stay mDNS / OUI identified. | `tests/test_discovery.py::DdmProbe` (fixture, correlation, opt-in run, guard). | — |

### 3.26 FR-SEC — Security

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-SEC-01 | P0 | Path traversal: every file route resolves the target and checks containment (`target.resolve().is_relative_to(root.resolve())`); names/ids validated by regex (§4.2) before touching disk. | `..`, `%2e%2e`, absolute paths, NUL bytes → 400/404. | W1 |
| FR-SEC-02 | P0 | Body caps: `FATHOM_MAX_UPLOAD_MB` (default 50) for multipart; `FATHOM_MAX_JSON_MB` (default 20) for JSON; both checked from `Content-Length` before reading; chunked bodies read with the same cap. | Oversize → 413. | W1 |
| FR-SEC-03 | P0 | CSRF: mutating requests must be non-simple (JSON content type, or PUT/PATCH/DELETE) or carry `X-Fathom: 1`; multipart/urlencoded/text POSTs without it → 403; if a cookie session authenticates and `Origin` is present it must equal the request origin. `api.js` always sends `X-Fathom: 1`. | Tests. | W1, W5 |
| FR-SEC-04 | P0 | Headers on all responses: `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `X-Frame-Options: SAMEORIGIN`; CSP for app pages `default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'`; viewer pages same with `script-src 'self' 'unsafe-inline'`; user files `default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox`. | Header test per route class. | W1 |
| FR-SEC-05 | P0 | User files: images served inline with the right type; everything else `Content-Disposition: attachment`; SVG only after sanitization. | Test. | W1, W2 |
| FR-SEC-06 | P0 | `<data>/secret.key` (32 random bytes hex, mode 0600) created on first need; secrets/API keys never logged or returned. | `/api/v2/meta` and OpenAPI contain no key material. | W1 |
| FR-SEC-07 | P0 | Per-project write lock (`fcntl.flock` on `projects/<n>/.lock`; Windows `msvcrt.locking`; fallback `O_CREAT|O_EXCL` lockfile with 10 s stale timeout) around read-check-write; atomic replace (`tmp` + `os.replace`). | 10 threads × 10 changes → revisions 2…101, no lost update. | W1 |
| FR-SEC-08 | P0 | 500 responses are `{"error": "internal error", "id": "<8 hex>"}`; the traceback (with id) goes to stderr only. | Test with a handler forced to raise. | W1 |

### 3.27 FR-A11Y — Accessibility

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-A11Y-01 | P0 | Everything keyboard-reachable with visible focus; dialogs trap focus, Esc closes, focus returns to the opener. | QA keyboard pass. | W3, W4, W5 |
| FR-A11Y-02 | P0 | ARIA: canvases `role="application"` + `aria-label`; cards `role="group"` + `aria-label="<name>, <model>, <n> ports"`; one shared `aria-live="polite"` region (`#fathom-live`) announces commits (e.g. "Connected Stage Box 1 Output 1 to Audio Rack 1 Input 1"); tables use `<th scope>`. | VoiceOver spot check. | W3, W4, W5 |
| FR-A11Y-03 | P0 | Contrast ≥ 4.5:1 body text, ≥ 3:1 large text/icons; color never the only cue (media differ by dash, pills carry text). | QA spot check. | W3, W4, W5 |
| FR-A11Y-04 | P0 | `prefers-reduced-motion: reduce` disables transitions/animations. | QA. | W3, W4, W5 |

### 3.28 FR-UX — App shell

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-UX-01 | P0 | Top bar: brand, project picker, room picker, view tabs, search, assistant, save state (`Saved · r17`, `Saving…`, `3 pending`, `Offline · 3 pending`, `Conflict`), user menu; ⌘/Ctrl+S flushes immediately. | QA. | W5 |
| FR-UX-02 | P0 | Hash routing `#/<project>/<room>/<view>[/<seg4>[/<seg5>[/<seg6>]]][?<query>]` (§6.4 Router); `sel=<type>:<id>[:<port>]` selects. Legacy `/?p=<project>` (no hash) is replaced by `#/<project>//home`, keeping the other search params; an empty view canonicalizes to `home` and keeps the query. | A deep link selects the device; `test_ui_shell.py::test_legacy_project_url_lands_on_home`. | W5, ROUTER, SHELL |
| FR-UX-03 | P0 | Views load via dynamic `import()`; a failing module shows an inline error card with the message; the rest of the app keeps working. | Smoke test with a deliberately missing module path. | W5 |
| FR-UX-04 | P0 | Inspector for device, port, cable, rack, floor plan, marker covering every editable field of §4.3; text edits debounce 400 ms into one op. | QA. | W5 |
| FR-UX-05 | P0 | Autosave default on (`settings.autosave`); off → ops queue until Save. | QA. | W5 |
| FR-UX-06 | P0 | New project dialog (blank + samples), project settings (meta, units, tag pattern, public URL, currency), JSON view (raw doc; Apply = PUT with If-Match). | QA. | W5 |
| FR-UX-07 | P0 | Admin views: Imports, History, Builds, Settings (venues/rooms/networks, users for admins, share links P1); Rooms › Locations and Rooms › Systems. | QA. | W5 |
| FR-UX-08 | P0 | Dark theme on the existing palette (`--bg #0b1020`, `--panel #111828`, `--border rgba(255,255,255,.09)`, `--text #e6eaf4`, `--muted #8e97ab`, `--accent #8ea2ff`, `--ok #2fd4b4`, `--warn #ff9548`, `--err #f06aa8`); fonts = system stack; no web fonts. | QA. | W3, W4, W5 |
| FR-UX-09 | P0 | Sections and nav memory: the shell groups views into `router-core.SECTIONS` (Home, Patch, Rooms, Devices, Schedules, SOPs, Data, Settings; filtered by `sectionsFor(role)`). md/lg: `#app-views` holds one `button.app-sec[data-section]` per section with a `ul.app-sec-menu` of its views (ArrowDown, context menu or 500 ms long-press); `#app-subnav` shows `a.app-subtab[data-view]` when the section has ≥ 2 views. sm: `#app-tabbar`. Clicking another section returns to its last route this session (`navMemory`, sessionStorage `fathom.ui.nav`, room rewritten to the current room); clicking the active section goes to its root view. | `test_ui_shell.py::test_sections_and_tab_bar`, `::test_nav_memory`, `::test_section_menu_lists_views`. | ROUTER, SHELL |
| FR-UX-10 | P0 | Entity pages with URL tabs: `devices/<id>/<tab>[/<sub>]`, `rooms/<id>/<tab>`, `racks/<id>/<tab>[/<sub>]` (tabs §6.13.3). Each page = explorer (§6.13.2) + sticky entity header (compact after scroll and at sm) + tab body. Without an id, `devices` and `rooms` are landing pages listing the entities in a DataTable, and `racks` is the rack elevation canvas (`rack.js`, which mounts `page-rack.js` when the route has an id; the elevation tab's `<sub>` is `front` or `rear`). A missing or unknown tab resolves to `overview` with a history *replace*; a tab click *pushes* (Back returns); an unknown id shows an inline error with a back link. | `test_ui_entity.py`, `test_ui_pdev.py`, `test_ui_proom.py`, `test_ui_rk.py`. | ENTITY, PDEV, PROOM, RK |
| FR-UX-11 | P0 | Every list of records renders through the shared DataTable (§6.13.4; exemptions §6.13.4): search, sort, per-column filters, pagination, column chooser, density, CSV of the filtered rows, select-all of the filtered set, sticky header with `th[scope]`, mobile columns hidden at sm. Table state is in the URL (`q`, `sort`, `f.<col>`, `pg`; history *replace*); sort, filters, page size, hidden columns and density also persist in `fathom.ui.table.<scope>.<key>` (§6.14); search text and page are URL-only. | `test_ui_datatable.py`; `tests/js/datatable-core.test.mjs`. | TABLE |
| FR-UX-12 | P0 | Drawer URL state (§6.13.5): `sel` names the subject, `sec` the inspector section, `drawer=0` keeps the selection with the drawer closed (`#app-selbar` shows it). Opening from closed *pushes* when there is explicit intent or below lg, so Back closes it; switching subject or section *replaces*. A canvas selection (patch, plan, map, rack elevation) below lg leaves the drawer closed. Modes docked/sheet/full by width; Esc closes the top layer (palette, dialog, trace, assistant, explorer, drawer); reload restores the drawer and section. | `test_ui_drawer.py`, `test_ui_ins.py`, `test_ui_shell.py::test_deep_link_opens_drawer`, `::test_drawer_closed_shows_selection_bar`, `::test_canvas_selection_below_lg_keeps_drawer_closed`. | DRAWER, INS, SHELL |
| FR-UX-13 | P0 | Home launchpad (`DEFAULT_VIEW = 'home'`, §6.13.7): project title and counts, one card per permitted section, room cards, a recents strip (`fathom.ui.recent.<project>`: devices, rooms, racks, pages; 8 each) and project cards; every card is a real `<a href>`. An empty project shows a start card. | `test_ui_home.py`; `tests/js/home-core.test.mjs`. | HOME |
| FR-UX-14 | P0 | Feedback states (§6.13.8): every view shows a skeleton while loading, an empty state with a next action, an inline error with Retry (never a blank pane or only a toast), a scoped confirm for destructive or bulk changes (verb, count, noun, room), a stale badge on overlay data, review badges, and bell notices (`#app-notify`) for offline edits, overlay refresh failures and finished builds. Viewers get the states without write actions. | `test_ui_feedback.py`, `test_ui_states_shell.py`, `test_ui_states_entity.py`, `test_ui_states_lists.py`, `test_ui_states_canvas.py`, `test_ui_states_admin.py`. | FEEDBACK, ST-* |
| FR-UX-15 | P1 | Light theme: `html[data-theme]` is `dark` (default), `light` or `system` (`system` follows `prefers-color-scheme`). The light palette only swaps the base variables (`--bg #f6f7fb`, `--panel #fff`, `--panel-2 #eef1f7`, `--text #111827`, `--muted #5b6475`, borders `rgba(15,23,42,.10/.18)`); accent and discipline colours do not change. `app.js` applies the stored choice (`fathom.ui.theme`, §6.14) before the first paint and keeps `<meta name="theme-color">` in step (`#0b1020` / `#f6f7fb`). The user menu item *Theme: Dark ▸ Light* cycles dark → light → system; `?theme=<t>` (search or hash query) overrides for that load without persisting. | `test_ui_shell.py::test_theme_cycles_and_persists`, `::test_theme_query_override_renders_light_without_hscroll`. | SHELL |
| FR-UX-16 | P1 | First-run tour (`js/tour.js`, `css/tour.css`; §6.4): after the first project load, when `fathom.ui.tour` is unset, the shell runs a five-step spotlight tour (project and room pickers, section nav `#app-views` / `#app-tabbar`, search, Helper, save state and user menu) and then stores `{done: true, at, reason}` whatever the exit (Done, Skip tour, Esc, ×). Steps whose targets are not rendered are skipped; the card docks as a bottom sheet below 700 px; Esc closes, Tab is trapped, Back/Next/Done and ← → move, focus returns to the opener. *Take the tour* in the user menu and in the shortcuts dialog footer re-runs it; `?tour=1` forces a run and `?tour=0` (or `?smoke=1`) suppresses the automatic one. | `test_ui_tour.py`. | SHELL, TOUR |
| FR-UX-17 | P1 | Editing lock: when `doc.settings.locked === true` (`model-core.isLocked`), `#app-lock` (`role=status`, under the top bar) says *Editing is locked by <locked_by> · <relative time>* with an *Unlock* button for editors and admins; the store goes read-only, `ctx.role` reads `viewer` for every view except `settings`, `#app-save` shows *Locked · r<rev>*, and *Lock editing* in the user menu (editors and admins, unlocked projects) locks it. Lock and unlock are a single `{op: 'root', key: 'settings', value: {locked}}` through the change queue. A `/changes` flush that fails with `isLockedError` (HTTP 423 or `code: 'locked'`) drops every queued op, toasts *Someone locked editing — your last change was not saved* and reloads the doc. | `test_ui_shell.py::test_locked_project_shows_banner_and_viewer_mode`, `::test_locked_change_flush_drops_ops_and_reloads`; `api.test.mjs`, `model-core.test.mjs`. | SHELL, API |
| FR-UX-18 | P1 | *Suggest an improvement…* (every role; `js/improve-ui.js`): a dialog with a required description (`#imv-text`, ≤ 2000 chars with a counter), an optional name (`#imv-name`, prefilled with the session user) and a read-only *About: <project> · <view> · <room>* line; Send calls `api.reportSuggestion(project, {text, name, kind: 'suggestion', url})` (`POST /api/v2/projects/<n>/problems`) and toasts *Thanks — your suggestion was saved* (plus *and forwarded* when the response has `forwarded: true`); failures toast the error. Usable at 390 px. | `test_ui_shell.py::test_suggest_improvement_dialog_posts`; `api.test.mjs`. | SHELL, API |

### 3.29 FR-SCN — Scenes

Knox AV keeps whole copies of a map per event; Fathom keeps one shared model and lets a **scene** vary only what changes between events: the *patch* (`cables`, `bundles`) and the *gear placement* (device `room` / `location` / `rack` / `patch` position, floor-plan markers). Devices, networks, pages and everything else stay shared. Exactly one scene is active at a time; the untouched starting point is the implicit **Base** (`fathom/scenes.py`, §4.3.18, §5.6 *Scenes*).

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-SCN-01 | P1 | A scene is a `scenes[]` entry whose `data` is a `SceneData` snapshot (`scenes.capture(doc)`): deep copies of `cables`, `bundles`, every floor plan's `markers` keyed by floor plan id, and per device only the placement fields present. `scenes.apply(doc, data)` returns a new doc with cables / bundles replaced, markers replaced for the floor plans named in `data.markers` (others keep theirs) and each named device's placement set exactly to its entry (absent keys removed; unnamed devices untouched). `capture → apply` is the identity; refs to devices deleted since the capture are dropped on apply. `normalize` keeps `data` verbatim (empty lists and `{}` inside it are meaningful); a doc with scenes is v2-only. | `test_scenes.py::CaptureApply`. | P3A |
| FR-SCN-02 | P1 | `scenes.diff(a, b)` reports the change from `a` to `b`: cables / bundles added, removed and changed (`{id, before, after, fields}`), devices moved (`{id, before, after, fields}`), markers added / removed / moved per `(fp, device)`, a numeric `summary` and a human `text` such as `+3 cables · −1 cable · 2 devices moved` (zero parts omitted, `No differences` when equal). | `test_scenes.py::Diff`. | P3A |
| FR-SCN-03 | P1 | Switching (`scenes.activate`) captures the live state into the scene being left — on the first switch away from Base it creates the `base: true` entry named *Base* — applies the target's data and sets `settings.scene` (`""` for Base). It is one ordinary revision (source `scene`, summary *Switched to scene X (+1 cable)*), so it rebases, conflicts and restores like any other change; `POST …/history/<rev>/restore` undoes it. The active scene is always compared live: its stored `data` may be stale until the next switch or *Save*. | `test_scenes.py::Activate`, `::Routes::test_scene_flow_over_http`. | P3A |
| FR-SCN-04 | P1 | Create (optionally `copy_from` another scene, optionally `activate`), rename / note, *Save current state into scene*, delete (the active scene is left for Base first; Base cannot be deleted) — each one revision through the same commit path, refused with 423 `locked` while `settings.locked` (FR-USER-12). | `test_scenes.py::Routes`. | P3A |
| FR-SCN-05 | P1 | Validation never blocks a save because of history: duplicate scene names, a `settings.scene` naming no scene and scene-data cables / markers / device entries pointing at devices or ports that no longer exist are warnings (`duplicate_name`, `dangling_link`); two `base` entries (`bad_enum`), a name over 80 chars (`bad_enum`) and mistyped `data` (`bad_type`) are errors. | `test_scenes.py::Validation`. | P3A |
| FR-SCN-06 | P1 | `GET …/scenes` lists Base first (synthesised as `{id: "base"}` when no entry exists yet) with `active`, created / by / updated and each scene's `diff` summary and `text` against Base (Base carries what switching back would change); summaries never carry `data`. | `test_scenes.py::Routes::test_scene_flow_over_http`. | P3A |
| FR-SCN-07 | P1 | Viewers look without switching: `GET …/scenes/<sid>/doc` returns the doc as it would be with that scene active, `…/diff?against=` compares any two, and `?scene=<sid|base>` on `/p/<n>…` pages renders that scene read-only with a *Scene: <name>* caption in the org eyebrow; unknown scene → 404. Nothing is written. | `test_scenes.py::Routes::test_viewer_pages_render_a_scene`. | P3A |
| FR-SCN-08 | P1 | Scene bar and dialogs in the app (switch, create, save, rename, delete, compare) built on these routes. | P3B tests. | P3B |

### 3.29a FR-GAL — Project gallery: folders, Move to, Duplicate, access, Make signed-in only, Undo, trash

Knox AV's gallery card menu has *Move to*, *Make private* (Knox: limit the map to people it is shared with), *Duplicate map* and *Delete map*. Fathom's gallery is the Projects section of Home (§6.13.7a). Folders only organise that list; access stays exactly the existing model (§5.2): admins always have full access, every enabled account has at least its server-wide role (min. viewer) on every project, per-project overrides (FR-USER-01) raise or lower editors and viewers, share links (`/s/<token>`) are the only per-project outside access, and the public viewer (`FATHOM_PUBLIC_VIEW`) is server-wide. Nothing here adds an access level or changes the public sharing policy (`fathom/gallery.py`, §5.17).

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-GAL-01 | P1 | **Folders**: `<data>/gallery.json` holds `{id: "f-<8 hex>", name, created, by}` (name 1–60 chars, whitespace collapsed, unique case-insensitively, ≤ 200 folders). Create / rename need the server-wide editor role; delete needs editor on every project inside (403 naming the others) and returns its projects to *No folder* (`unfiled`); a folder never deletes a project. Folders are server-wide (everyone sees the same list) and are covered by backups like every other data file. | `tests/test_gallery.py`. | GAL |
| FR-GAL-02 | P1 | **Move to**: `PUT …/projects/<n>/folder` (editor on that project) writes `projects/<n>/folder.json`; `""` removes it. Membership lives with the project, so it goes to the trash and back with it and disappears with a purge (a new project reusing the name starts in *No folder*); an id that names no folder reads as *No folder*. A move is not a model edit: no revision, and it works while editing is locked (FR-USER-12). `GET /api/v2/projects` rows carry `folder` (`""` = No folder) and, for editors and admins of that project, `share_links` (count). | `tests/test_gallery.py`. | GAL |
| FR-GAL-03 | P1 | **Who has access**: `GET …/projects/<n>/access` (editor) reports from the existing roles: `admin` / `editor` / `viewer` `{count, names?}` by effective role on that project (env `FATHOM_AUTH` users count as admins; `names` only when the caller is an admin), `disabled`, `overrides`, `share_links` (with `active`), `active_links`, `auth_enabled`, `public_view`, `private` (sign-in on, public viewer off, no active link), `make_private {supported, code, reason}` and `revoked {count, at, by}`. | `tests/test_gallery.py`. | GAL |
| FR-GAL-04 | P1 | **Make signed-in only** (`POST …/make-private`, editor) revokes every share link of the project (expired ones too) and keeps them in `shares-revoked.json` (merged with an earlier batch); `POST …/make-private/undo` brings them back (tokens already live again are skipped) or 409 `nothing_to_undo`. Offered only where it can mean something: with sign-in off (everyone is admin) it answers 409 `auth_off`, with the public viewer on 409 `public_view`, each with the reason. It never touches users, roles or overrides; admins keep full access. **Visibility contract:** it adds no per-project *none* role (only Members only, FR-ACC, hides a project), so afterwards every enabled account still views the project (at least its server-wide role, per-project overrides only raise or lower editing) and editing rights are unchanged; only anonymous access through share links ends. The UI therefore calls it *Make signed-in only*, never *private*, and the badge says `Signed-in only`. | `tests/test_gallery.py`; `tests/js/home-gallery-core.test.mjs` (no menu text says private). | GAL |
| FR-GAL-05 | P1 | Home gallery UI (§6.13.7a): cards grouped by folder, *New folder…*, folder ⋯ (Rename…, Delete folder… with the list of projects that move), card ⋯ (Open, Move to… with *New folder…*, Make signed-in only…, Members only… (FR-ACC-03), Who has access…, Move to trash…) where each disabled item shows why, an outside-access badge (`Members only`, `Signed-in only`, `N share links`, `Public viewer`, `No sign-in`), the confirmation listing each link and saying that signed-in accounts still view it and editing stays as it is, Undo on the toast and *Bring back links* in Who has access. | `tests/test_ui_home_gallery.py`; `tests/js/home-gallery-core.test.mjs`. | GAL |
| FR-GAL-06 | P1 | **Undo / Redo and the trash in the gallery.** *Undo* / *Redo* (and Ctrl/⌘+Z, Ctrl/⌘+⇧Z, Ctrl+Y on Home when the gallery has a step; otherwise the keys keep undoing project edits) step through this tab's organisational actions: New folder, Rename, Delete folder (Undo recreates it under its id, `POST /api/v2/folders {name, id}`, and refiles the projects it held), Move to (with a new folder: one step), Move to trash and Restore. History is per tab and signed-in user, 50 steps, and is not shared or kept across reloads. Before each step the gallery reloads and refuses (toast, step dropped) when the step no longer applies: the project was moved, the folder was renamed again, a folder created by the step now holds projects, the trash entry was purged or expired, or the project is the one open; nothing is overwritten. Make signed-in only keeps its own Undo (FR-GAL-04) and is not in this history. **Trash** keeps the existing rules (FR-INV-07, §4.10): admin-only, typed-name confirmation, `DELETE …/projects/<n>` returns the trash entry; the open project cannot be trashed from the gallery. Admins get a collapsible *Trash* group listing each entry with *Restore* and the days left under the retention period (`retention_days`, 30); permanent deletion stays in Settings › Trash. Restore puts a project back in its folder (FR-GAL-02). | `tests/test_gallery.py`; `tests/test_ui_home_gallery.py`; `tests/js/home-gallery-core.test.mjs`. | GAL |
| FR-GAL-07 | P1 | **Duplicate** from the card ⋯ (`createGallery` `extraItems`, `home-gallery-core.duplicateItem`; the same `POST …/projects/<n>/duplicate` as Settings › Project). Needs editor on the project and, with sign-in on, the server-wide editor role. The copy lands in the source's folder, starts with draft inventory and gets fresh label codes; it never takes share links (active or revoked), history, the editing lock or per-project overrides, and any override or open invitation still naming the new project's name (left by an earlier project of that name) is dropped first (`users.forget_project`), so a reused name never revives an old grant. A members-only source (`access.json` `members_only: true`) gives a members-only copy: only that flag is written, inside the copy before it appears; because members are stored per project name, the copy starts with no members, so only an admin may duplicate it (403 `members_only` otherwise) and the menu explains this up front. Duplicate is not a gallery Undo step (an admin can move the copy to the trash). | `tests/test_gallery.py::DuplicateFromGallery`; `tests/js/home-gallery-core.test.mjs`; `tests/test_ui_home_gallery.py::GalleryDuplicate`. | GAL |

### 3.29b FR-ACC — Members only (per-project restriction)

Opt-in, per project, admin-managed. Default unchanged: a project without `access.json` behaves exactly as before, and nothing is migrated. The public viewer (`FATHOM_PUBLIC_VIEW`) stays a server-wide setting; Members only only takes a project out of it.

| ID | Pri | Requirement | Acceptance | Unit |
| --- | --- | --- | --- | --- |
| FR-ACC-01 | P1 | **Effective role with Members only** (`projects/<n>/access.json` `{members_only: true, at, by}`, `fathom/access.py`): admins (and `FATHOM_AUTH` users) stay admin; a user with a per-project override (`users.json` `projects`) gets that role (viewer or editor); every other account, and every anonymous request, gets **none**. Turning it off deletes the file. A file that exists but cannot be read, or does not say `members_only: false`, counts as on (fails closed). | `tests/test_members_only.py` (default and requirements, malformed file). | ACC |
| FR-ACC-02 | P1 | **Enforced everywhere through the role.** Role *none* answers 404 `not_found` (never 403, so the name is not confirmed) on every route with a project in its path: `/api/v2/projects/<n>/…` and v1 `/api/projects/<n>/…` (docs, search, schedules, exports, builds, files, history, SOPs), the viewer `/p/<n>/…`, and the duplicate route. Listings skip it: `GET /api/v2/projects` (and v1), folder counts, the cross-project `GET /api/v2/inventory`, the library `?project=` scope. `/c/<code>` and `GET /api/v2/codes/<code>` resolve only codes of visible projects. Share links never open it (`/s/<token>` → 404). Deleting a folder holding a project the caller cannot see is 403. Responses for a members-only project carry `Cache-Control: private, no-store` and `X-Fathom-Restricted: 1`. | `tests/test_members_only.py::test_enforced_everywhere`, `test_public_viewer_excludes_restricted`; `tests/test_knox_inventory.py`. | ACC |
| FR-ACC-03 | P1 | **Managing it** (admins only): `GET/PUT /api/v2/projects/<n>/members-only` (§5.18). Turning it on needs sign-in on (409 `auth_off`) and **no active share link** (409 `active_links` with the links; revoke them first with Make signed-in only or Settings › Sharing). While it is on, creating a share link and *Bring back links* (make-private undo) answer 409 `members_only`. The check and the write share the project lock with link creation and undo, so neither can slip in between. The PUT needs `confirm: <project name>`. Gallery: card ⋯ *Members only…* (disabled with the reason for non-admins and with sign-in off) opens a dialog listing who keeps access (admins by name, then each account with a role on this project), how many lose it, the blockers (with *Revoke links…*), the offline note, and a typed-name confirmation; the card badge reads `Members only`; Who has access replaces "every account can view" with the members-only line. It is not a gallery Undo step. | `tests/test_members_only.py`; `tests/test_ui_home_gallery.py::GalleryMembersOnly`; `tests/js/home-gallery-core.test.mjs`. | ACC |
| FR-ACC-04 | P1 | **Names are reused safely.** Members are stored per project name, so when a project directory is created under a name (new, imported, restored from trash under a new name, or duplicated) any override or open invitation still naming it is dropped first (`users.forget_project`). The trash keeps `access.json` with the project, so a restored project is still members only. | `tests/test_members_only.py::test_trash_restore_and_name_reuse`. | ACC |
| FR-ACC-05 | P1 | **Client copies.** The service worker never stores a response marked `X-Fathom-Restricted` and drops what it stored for a URL that now answers 401/403/404, so members-only projects are not available offline, not even to members. After each project list the app drops the cached pages and docs (`fathom-pages-*`) and the project data keys (`fathom.ui.recent.`, `.notices.`, `.seen.`) of projects no longer listed; *Log out* drops every cached data page and those keys for all projects plus `fathom.ui.nav` (`js/cache-core.js`, §6.14). Copies already downloaded or exported (PDFs, CSVs, label sheets, `project.json`, backups) and anything saved outside Fathom cannot be recalled; the dialog says so. | `tests/js/cache-core.test.mjs`; `tests/test_ui_home_gallery.py::GalleryMembersOnly`. | ACC |
| FR-ACC-06 | P1 | **Not covered:** with sign-in off everyone is admin, so it cannot be turned on; admins always see every project; backups (admin-only) include restricted projects; a member who saves one of the project's templates to the shared library makes that template visible to others. | Documentation. | ACC |

### 3.30 FR-SHELF — Equipment shelf (organisation-wide inventory)

Knox keeps one equipment list that every map draws from; Fathom keeps the **equipment shelf** outside every project (`fathom/shelf.py`, §4.14) and links devices to it. Projects never hold a copy of the shelf and nothing is migrated: a project only refers to the shelf through `device.inventory.item` on devices placed from it.

| ID | Pri | Requirement | Acceptance criterion | Owner |
| --- | --- | --- | --- | --- |
| FR-SHELF-01 | P1 | Shelf items (§4.14): one serialized unit (`serial` or `asset_tag`, `quantity` 1) or a pool of identical units (`quantity` n). Create, edit, archive / restore (`archived`), purge (admin, only while nothing is placed). The same asset tag, or the same manufacturer + serial, twice among non-archived items is refused (409 `duplicate_unit`). | Two items with tag `A-1` → 409; archiving the first lets the second through. |
| FR-SHELF-02 | P1 | Shelf locations: a tree of `{id, name, parent, kind, temporary, due, notes}` (the project location shape), replaced as a whole; cycles, unknown parents and removing a location an item still uses are refused. | Removing `shop` while an item sits there → 409 `location_in_use`. |
| FR-SHELF-03 | P1 | Live allocation per item, computed from the projects on every read (never stored): `allocated` = units on non-retired devices in live projects (all projects, including ones the caller cannot see), split into `installed` (device `status` installed or absent) and `reserved` (planned, spare or any other non-retired status), both counted; `available` = `quantity` − `allocated` (may go negative), `draft` = visible units in draft projects (`settings.inventory_mode: "draft"`, never counted), conflicts `over_allocated` (allocated > quantity) and `double_booked` (a serialized unit on more than one live device or with count > 1). A device counts `count` units (absent = 1). Units stay assigned until the device is unlinked (FR-SHELF-08) or retired. `GET /api/v2/inventory` reports shelf-linked items with this same allocation (`in_use` = `allocated`, `installed`, `reserved`, `hidden`, `pool` = `quantity`), so the two never disagree. | 10 mics, 4 placed live + 6 in a draft → allocated 4, available 6, draft 6; retiring the live device → allocated 0. |
| FR-SHELF-04 | P1 | Place from the shelf: `POST /api/v2/projects/<n>/shelf/place` adds one device with `inventory.item`, its `count`, `status` (`planned` by default = reserved; `spare` or `installed` on request) and the item's serial / asset tag / condition / purchase fields (the catalog template's ports when the item has a `template`). The device gets its own `short_code` on save; codes are never copied. Refused with 409 when the units are not free unless `force: true`; never refused for a draft project. | Placing 7 of 6 free → 409 `over_allocated`; with `force` → 201 and the shelf shows the conflict. |
| FR-SHELF-05 | P1 | Privacy: allocations in projects the caller cannot view are folded into one anonymous `hidden` count; no name, title, device or room of such a project is returned. Access is the request's `role_for(project)` (`Request.role_for`, the helper every project route uses, which applies members-only access) at the viewer threshold, so `"none"` or an empty role sees nothing; `fathom/shelf.py` takes that callable and never looks up roles itself, so the shelf adds no visibility rule of its own. Placing needs editor on the target project (the route role) plus shelf access. | With `role_for("other")` returning `"none"`, the shelf shows `hidden: 1` and no `other` string anywhere in the response. |
| FR-SHELF-06 | P1 | Stable link `GET /shelf/<item-id>` → the shelf view with that item open (`#/<first visible project>/*/shelf/<id>`). | Link survives a reload and opens the item dialog. |
| FR-SHELF-08 | P1 | Undo / unassign without restoring the project: `POST …/shelf/unassign` with `mode: "remove"` deletes a placed device only while nothing in the project refers to it (cables, floor-plan markers, rack slot, contents, flow cards, and stored scenes that wire it, put it on a plan or rack it — `scenes`; 409 `device_in_use` with counts otherwise); `mode: "unlink"` (default) drops `inventory.item` and keeps the device, its cables and position. Each is one revision touching that device only. The place toast offers **Undo** (remove) for 12 s; the item dialog offers **Unassign** (unlink) per placement in the current project. | Place → Undo leaves the device list and cables as before; a wired device, or one only a stored scene wires, can only be unlinked and keeps its cable. |
| FR-SHELF-09 | P1 | **Asset categories and type details** (asset source of truth for AV, IT and computers): `category` ∈ `av, lighting, computer, network, mobile, peripheral, infrastructure, tool, other` (`fathom/asset_types.py`); an item without one gets a category inferred from `kind` on read, and a new item with a category and no kind gets the category's default kind (so placing it still makes a sensible device). `specs` holds the category's typed fields (text, int, number, date, bool, select; served by `GET /api/v2/shelf` as `categories[].fields`); an unknown key or a bad value is 400 `bad_spec` (`details.key`), keys of another category are dropped when the category changes. | A laptop with `specs.ram_gb: "16"` stores 16; `{category: "network", specs: {ram_gb: 4}}` → 400 `bad_spec`. |
| FR-SHELF-10 | P1 | **Identifiers, lifecycle, ownership**: `hostname`, `macs` (normalised `aa:bb:cc:dd:ee:ff`, ≤ 8), `ip`; an item with a serial, asset tag, hostname or MAC is one unit. Hostname (case-insensitive) and any MAC are unique among non-archived items like asset tag and make + serial (409 `duplicate_unit`, `details.field`). `lifecycle` ∈ `on_order, in_stock, in_use, in_repair, lost, retired, disposed` (absent = `in_stock`), `owner`, `warranty_until`, `po`. Placement refuses `lost` / `retired` / `disposed` (409 `not_deployable`, even with `force`) and needs `force` for `on_order` / `in_repair` (409 `not_ready`). The placed device's `inventory` also gets `warranty_until` and `po`. | Two live items with MAC `00:11:22:33:44:55` → 409; placing a `disposed` item → 409 `not_deployable`. |
| FR-SHELF-11 | P1 | **Check-out / check-in**: `POST …/items/<id>/checkout` assigns a single unit (`quantity` 1; a pool → 409 `pool_checkout`) to a person: `assignment {to, user?, since, due?, note?}`, `lifecycle` becomes `in_use` unless set otherwise; refused when archived, already out (409 `checked_out`), lost / retired / disposed, or placed in a live project unless `force` (409 `double_booked`). `…/checkin` clears it, returns `in_use` to `in_stock` and may set location and condition (409 `not_checked_out`). `assignment` is never written by PATCH. Allocation adds `checked_out` (0 / 1) and `available = quantity − allocated − checked_out`; a checked-out unit that is also placed live is `double_booked`; a project placement of a checked-out unit is refused like any unit that is not free. Totals add `checked_out` and `overdue` (due date before today, UTC). | Check out → `available` 0 and placing it → 409 `double_booked`; check in → `available` 1. |
| FR-SHELF-12 | P1 | **History**: every shelf write appends one event to `<data>/inventory/events.jsonl` (append-only, written under the shelf lock): `created`, `updated` (`changes {field: [old, new]}`, `specs.<key>` / `fields.<key>` per key), `archived`, `restored`, `checked_out`, `checked_in`, `placed`, `unassigned`, `removed`, `purged` (events survive a purge). `GET …/items/<id>/history` returns newest first (`?limit`, ≤ 500); an event about a project the caller cannot see loses `project` and `device` and carries `hidden: true` (FR-SHELF-05). A placement event logged while its project was members only carries `restricted: <project id>`, a random id kept in `projects/<name>/project-id` (written on the first such event; it moves with the folder through trash and restore, is in backups, and is not copied by duplicate). It shows its project to admins, and to users who can view the project only while that same folder (same id) is still members only, so trashing or purging the project or reusing its name, even for a new members-only project, never reveals it. | Place in a members-only project → its event in another user's history has no project name, also after the project is trashed and its name reused, and to members of a new members-only project with that name. |
| FR-SHELF-13 | P1 | **Discovery stays user-triggered**: nothing on the shelf scans, listens or schedules; matching discovered hosts to assets is a later, user-run step. | No network access from shelf routes. |
| FR-SHELF-07 | P1 | UI (§6.17): Devices › Shelf view on the shared DataTable with summary tiles, filters, conflict chips and the item dialog; the Add gear dialog's **Equipment shelf** tab places through the same dialog as the shelf view; it appears only where Add gear adds a device (`pickTemplate({shelf: true})`), never in template-only pickers such as Swap or import suggestions. | `tests/test_ui_shelf.py` at d and m. |


### 3.31 FR-AIM — Asset and inventory management

Patrick's requirements (2026-12-17) for a full asset and inventory system grow the equipment shelf
(§3.30) into it: an editable catalog, roles, stock, labels and scanning, import and export. Numbers
follow the requirements document (FR-AIM-10 = its FR-10). Everything is additive: stored shelf data,
project placement and the per-project inventory keep their meaning.

| ID | Pri | Requirement | Acceptance |
| --- | --- | --- | --- |
| FR-AIM-01 | P1 | **Category tree** (`fathom/inventory_catalog.py`, §4.15): categories have a `parent`, a `tracking` mode (`serialized` or `stock`; a top level sets it, children inherit) and, on top levels only, a unique `tag_prefix` (2–4 letters). The built-in tree keeps the nine FR-SHELF-09 ids and adds IT (`it`: computer, server, mobile, peripheral), Network and infrastructure (`nw`: network, infrastructure), Audio / video (`av`: audio, video, broadcast), Lighting, Cable, Tools, Other and Consumables (`consumable`, stock: cable_bulk, lamp, battery, tape, connector), prefixes IT, NW, AV, LX, CB, TL, GN. Admins add categories and edit labels, parents, tracking, prefixes and `retired`; categories are retired, never deleted. Cycles, unknown parents, nesting deeper than 6, a prefix below the top level or used twice, and a stock tracking mode for a category a live shelf item uses (409 `category_in_use`) are refused. A shelf item cannot be put in a stock category (400 `stock_category`) or newly in a retired one (400 `retired_category`). | `{id: "wireless", parent: "audio"}` gets prefix AV and the audio + Audio / video fields; `PATCH av {tracking: "stock"}` while an item uses `audio` → 409. |
| FR-AIM-02 | P1 | **Fieldsets**: each category lists its own fields; its effective fields are its ancestors' fields followed by its own (`all_fields`). Field types `text, int, number, bool, date, select, multi_select, ip, mac, link` (`link` ∈ `stock, asset, person, license`, stored as that record's id). A key is unique along every chain, and its key and type never change; a field is retired, never removed (400 `field_removed`, `field_type_change`, 409 `field_taken`). A retired field keeps its stored value, accepts only that value or a clear, and leaves forms. The seed carries the requirements' §4.4 fieldsets; network identifiers (hostname, MAC, IP) stay item fields (FR-SHELF-10). | Retiring `phantom_required` keeps `true` on an item, refuses `false`, allows a clear. |
| FR-AIM-03 | P1 | **Picklists**: `lifecycle`, `condition` (fixed ids, labels only; seed labels Available, In service, Missing, Damaged … for `in_stock`, `in_use`, `lost`, `broken`), `funding_source`, `disposal_method`, `maintenance_type`, `unit_of_measure` (extensible). Values are retired, never removed (400 `value_removed`); system values (behaviour attached) cannot be retired (400 `system_value`). `GET /api/v2/shelf` serves the lifecycle labels as `lifecycles` and the condition labels as `condition_labels`. | Relabel `in_stock` → the shelf's lifecycle column shows the new label. |
| FR-AIM-04 | P1 | **Settings and catalog records**: settings `tags {pad 3–8 (5), separator - . or empty (-), auto (true)}`, `serialize_threshold` (250, guidance only), `currency` (USD), `checkout_days` (7), `overdue_grace_days` (0), `audit_days` (180, FR-AIM-63). Manufacturers (`id` = slug, the library's `brand`; `name`, `website`, `support {phone, email, url}`, `aliases`), vendors (`vn-` + 8 hex; `name`, `account`, `website`, `contacts [{name, email, phone}]`, `notes`) and departments (`dp-` + 8 hex; `name`, `parent`, `cost_center`). Names are unique (case-insensitive, aliases included; 409 `exists`); a record something still refers to cannot be deleted (409 `in_use`). Every catalog write logs an event with `entity` (`category`, `picklist`, `settings`, `manufacturer`, `vendor`, `department`). | Deleting a manufacturer whose name or alias a live item uses → 409. |
| FR-AIM-05 | P1 | **Inventory roles** (`fathom/inventory_access.py`): every user has an inventory role, separate from the project role: `admin`, `manager`, `technician`, `volunteer`, `read_only` or `none`. An explicit `inventory_role` on the user wins; without one it follows the global role (admin → admin, editor → technician, viewer → read_only, none → none), so existing accounts keep their shelf rights. Global admins are always inventory admins. Capabilities: `view` (all but none), `financial` (all but volunteer and none), `circulate` = check out / in and add people (admin, manager, technician, volunteer), `edit` = assets, locations, catalog records, people (admin, manager, technician), `manage` (admin, manager; disposal approval in later PRs), `configure` = categories, picklists, settings, purge (admin). Inventory routes declare `inv:<capability>` as their role (§5.19–5.21). Volunteers see every asset without its financial fields so a scan can open any tag. | A volunteer checks an item out; `POST /api/v2/shelf/items` as a volunteer → 403; a viewer with `inventory_role: technician` adds items. |
| FR-AIM-06 | P1 | **Financial redaction**: without `financial`, item reads (`GET /api/v2/shelf`, one item, write responses) drop `cost`, `currency`, `po` and the other `inventory_access.FINANCIAL` keys (also inside `specs` and `fields`), and history drops those keys and their `changes`. | A volunteer's `GET /api/v2/shelf` rows carry no `cost`. |
| FR-AIM-07 | P1 | **People** (`fathom/people.py`, §4.16): borrowers and assignees with or without a login: `name`, `email`, `phone`, `department` (a catalog department), `username` (at most one live person per login), `notes`. People are archived, never deleted, and each write logs an event with `entity: "person"`. Volunteers may add people at the desk; editing needs `edit`. | A second person with the same `username` → 409 `exists`. |
| FR-AIM-08 | P1 | **Asset register** (§4.14 register fields): asset tags from never-reused per-prefix sequences; create from a model (`template`: manufacturer, model, kind, category and specs the request leaves out come from the library template); bulk create of up to 500 units in one write (`count`, or one unit per `serials` entry; a clash names the unit, `details.index`, and saves nothing); clone without identifiers, check-out, disposal or owner; batch changes to up to 5000 items in one write (`location`, `department`, `assigned_person`, `lifecycle`, `condition`, `owner`, `archived`, `assign_tags`), logged as `moved` when only the location changes. | Three units in bulk get consecutive tags; a typed `AV-00041` makes the next tag `AV-00042`. |
| FR-AIM-09 | P1 | **Disposal and damage**: `edit` requests a disposal with a `disposal_method` and a reason; `manage` approves (lifecycle `disposed`, disposal date; 409 `in_use` while a live project places the item) or rejects. Setting lifecycle `disposed` directly needs `manage` (403 otherwise). Anyone with `circulate` reports damage: condition `broken` (Damaged), lifecycle `in_repair` (retired and disposed stay), event `damage_reported` with the note. | A technician's approval → 403; a manager's → `disposed`. |
| FR-AIM-11 | P1 | **Locations view** (§6.18): the shelf location tree is edited from `/assets` (add, rename, move under another location, change kind, delete when nothing is there). A location of kind `rack` has `u_height` (1–60, default 42), `numbering` (`bottom` default, `top`) and an optional `project_rack {project, rack}` link (no sync: project racks hold devices, location racks hold inventory units); other kinds drop these fields. | A 12U rack inside the booth shows a 12-unit front and rear elevation. |
| FR-AIM-12 | P1 | **Rack positions** (§4.25): an asset at a rack location may have `rack_u {u, face, height?}` (`u` the lowest unit, counted from the bottom whatever the numbering; `face` `front` or `rear`, independent of each other; height `rack_u.height`, else the library model's `ru`, else 1). Refused at a non-rack location (400 `not_a_rack`), on a pool (400), outside the rack (400 `out_of_range`) or over another live unit on that face (409 `rack_overlap`, `details.items`). Moving, archiving, a batch move or a kit moving its children clears it; clones never copy it. A location change that would leave a racked asset outside a rack or its height → 409 `rack_in_use` (`details.items`). The fit rule is shared with `assets-core.rackFit` (`rack-core.fits` on half-depth placements) through `tests/fixtures/inventory_rack_contract.json`. | A 2U amp at U1 blocks a DSP at U2 on the front, not on the rear. |
| FR-AIM-13 | P1 | **Move**: an asset's **Move** action (`edit`; not a kit child, which follows its kit) picks a location and, at a rack, a free position for its height; the move logs as an update. | Move a DSP into the main rack at U3 → its Overview shows *U3, front*. |
| FR-AIM-15 | P1 | **Documents and photos** (`fathom/inventory_files.py`, §4.17) on assets, people, library models, contracts and licences: kinds `photo`, `manual`, `invoice`, `receipt`, `warranty`, `damage`, `document`, `other` (default `photo` for images, else `document`). Accepted types: PNG, JPEG, GIF, WebP, HEIC, PDF, TXT, CSV, MD, XLSX, XLS, DOCX, DOC, PPTX, ZIP (400 `bad_type` otherwise, SVG and HTML included); at most 50 files per record (409 `too_many`); size under `FATHOM_MAX_UPLOAD_MB`. Uploading needs `edit`, except that `circulate` may add `damage` photos to an asset; invoices and receipts need `financial` to upload, list or download and their history lines drop the file name without it. Downloads use `FILE_CSP`; only PNG, JPEG, GIF and WebP render inline, everything else downloads. An asset's header photo is its `photo` field: the first photo uploaded becomes it, `PUT …/photo` changes or clears it, deleting it clears it; plain edits and clones never set it. Purging an asset deletes its files. Adds and deletes log `file_added` / `file_removed` against the record. | A volunteer adds a damage photo, cannot add a manual, and does not see the invoice. |
| FR-AIM-20 | P1 | **Kit** (§4.22): an asset in the built-in category `kit` *Kits and cases* (tag prefix `KT`, serialized), or any category under it, is a kit: it has its own tag, label, location and check-out. `item_view` sets `is_kit`; a child's view has `kit_of {id, name, asset_tag, out}`. | Create "Speech kit A" in Kits and cases → KT-00001. |
| FR-AIM-21 | P1 | **Kit contents**: `PUT …/kit` sets `kit_contents {assets, stock [{item, qty}]}` (at most 200 assets, 50 stock lines); each child carries `kit`. A child is in one kit; kits do not nest (409 `nested_kit`); pools (409 `pool`), archived or checked-out units (409) and units of another kit (409 `in_kit`) are refused, and contents cannot change while the kit is out (409 `checked_out`). Added children move to the kit's location; moving the kit moves them (one `moved` event each); archiving a kit empties it and an archived child leaves its kit. Changes log `kit_changed` with `added` / `removed`. | Add AV-00003 and 6 × XLR-10 → both listed; move the kit to Stage → AV-00003 is at Stage. |
| FR-AIM-22 | P1 | **Kit check-out and check-in cascade** in one write: every child gets the kit's assignment plus `kit`. A child that is not ready (checked out on its own, in repair, lost, retired, disposed, archived) fails the request with 409 `kit_not_ready` and `details.items [{id, name, asset_tag, reason}]` unless `leave_behind` names it (recorded on the kit's `assignment.left_behind`; it stays in the contents). While the kit is out a child cannot be checked in or out alone (409 `in_kit`), and the kit cannot be checked in through the plain shelf path (409 `is_kit`); a checked-out kit cannot be archived or deleted. Children out with a kit are left out of My items and the overdue list (the kit stands for them). | Check out a kit whose mic is in repair → 409 naming it; again with `leave_behind` → the rest go out. |
| FR-AIM-23 | P1 | **Return checklist**: `POST …/checkin` on a kit takes `missing [ids]` (children that did not come back), `mark_missing` (default true: they become `lost`, lose the assignment and stay in the kit; false: they stay checked out to the borrower without `kit`), `damaged_items [{item, note}]` (condition `broken`, lifecycle `in_repair`, `damage_reported`), `stock [{item, returned}]` (each kit line at most once, 400 `bad_value` otherwise) and `restock_location` (each shortfall is issued from there with `ref {kit}` and reason *Kit restock*; 409 `insufficient_stock` and nothing written when it cannot); without it the shortfall is only noted. Gaps log `kit_returned` with `missing`, `shortfall`, `mark_missing`. | Return with one mic missing and 3 of 4 XLR, restocking from the store → mic Missing, store XLR −1. |
| FR-AIM-30 | P1 | **Check out to a person** (extends FR-SHELF-11): `person` (a person record id, or `"me"` for the caller's linked record; 400 `no_person` / `bad_ref`, 409 `archived`) sets `assignment {to: the person's name, person, user?: their login}`; free text `to` still works. Without `due` the loan is due after `settings.checkout_days`; `due: ""` means no due date. An item that is `in_repair` or `on_order` cannot go out (409 `not_ready`). The `checked_out` event carries `person`. | `{person: "me"}` from a volunteer linked to a record → due in 7 days, `assignment.person` set. |
| FR-AIM-31 | P1 | **Damaged return**: check-in with `damaged: true` (or condition `broken`) needs a `note` (400 otherwise), sets condition `broken` and lifecycle `in_repair` (retired / disposed keep theirs) and logs `checked_in` then `damage_reported` with the note and the changes. The maintenance view then carries that report (`damage {note, at}`) until a repair record follows it, and the asset page offers **Log repair** prefilled with the note. | Return damaged with "Capsule rattles" → In repair; the next check-out → 409 `not_ready`. |
| FR-AIM-32 | P1 | **Overdue**: a loan is overdue when its `due` is before today less `settings.overdue_grace_days` (0–90, default 0); the dashboard (`counts.overdue`, the overdue list, `overdue_before`), `f.status=overdue` and the shelf totals all use that day. Email reminders are Phase 2. | With a grace of 1, a loan one day late is not overdue. |
| FR-AIM-33 | P1 | **My items**: `GET /api/v2/shelf/me` lists the caller's loans (their linked person record's, or naming their login as `user`), overdue first; the dashboard carries `me {id, name}` when the login is linked. | A volunteer sees their two loans and not a colleague's. |
| FR-AIM-40 | P1 | **Stock items** (`fathom/stock.py`, §4.18): consumables and bulk goods counted by quantity: unique `sku` (case-insensitive, 409 `exists`), `description`, `manufacturer`, `mfr_part_number`, `category` (a stock-tracked category; 400 `asset_category` otherwise), `uom` (`unit_of_measure` picklist, default `each`), `default_location`, `reorder {point, qty, locations: {location: {point, qty}}}`, `vendor_id`, `last_unit_cost`, `lead_time_days`, `compatible_models`, `notes`, `archived`. Deleting needs `configure` and an empty ledger (409 `in_use`; archive instead). Pools (FR-SHELF quantity items reserved by projects) stay pools. | `XLR-25` and `xlr-25` cannot both exist. |
| FR-AIM-41 | P1 | **Ledger**: append-only `stock-ledger.jsonl`; types `receive` (+to), `issue` (−from, `issued_to {person, text}`), `transfer` (−from, +to), `write_off` (−from, reason required), `adjust` (`delta` or `counted`, stored as the difference, reason required). Quantities are positive, up to 3 decimals; from / to default to the item's `default_location`. A line that would take a location below zero is refused (409 `insufficient_stock` with `details.on_hand`). Writes need `edit`; an archived item takes none (409 `archived`). | Issue 6 with 5 on hand → 409. |
| FR-AIM-42 | P1 | **Levels** per location are the ledger replayed, never stored or edited. A location that still holds stock cannot be removed from the location tree (409 `in_use`). | Receive 50 / issue 12 / transfer 10 → A 28, B 10, three ledger lines. |
| FR-AIM-43 | P1 | **Reversal**: `{reverses: tx id, reason?}` appends a line with the original's fields and the opposite effect; the original is marked `reversed_by` in the ledger view. A reversal cannot be reversed and a line is reversed at most once (409 `already_reversed`); the zero floor applies. | Reversing a write-off of 90 brings the 90 back. |
| FR-AIM-44 | P1 | **Low stock**: an item is low when its total on hand is at or below `reorder.point`, or a location with its own point is at or below that point. The dashboard counts low items (`counts.low_stock`, tile **Low stock**). | AA with a point of 4 at B is low while A holds 30 and B none. |
| FR-AIM-45 | P1 | **Reorder report** (`financial`): low items grouped by vendor (items without one last) with the order quantity (`reorder.qty`, else the sum of the low locations' quantities), last unit cost and lead time. Without `financial`, `last_unit_cost`, `vendor_id` and ledger `unit_cost` are redacted and a costed receipt is refused (403). A costed receipt sets `last_unit_cost`. | A volunteer's stock rows carry no cost. |
| FR-AIM-46 | P1 | **Lamp change** (§4.21): a maintenance record of type `lamp_change` on an asset whose category has a stock link field with a value (`lamp_type` first) issues `lamp.qty` (1) of that stock item from `lamp.location` (default: its usual location; 400 `bad_value` without one) in the same write, the ledger line carrying `ref {maintenance: <record id>}`, and sets `specs.lamp_hours` to 0 when the category has that field (`hours_before` kept on the record). `issue_lamp: false` and `reset_hours: false` skip either step. Not enough stock → 409 `insufficient_stock` and nothing is written. Voiding the record reverses the ledger line; the hours stay. | A moving light linked to HPL-575 with 1840 h: log a lamp change → one fewer HPL-575 at the store, the ledger line names the record, lamp hours 0; void it → the lamp is back. |
| FR-AIM-50 | P1 | **Maintenance records** (`fathom/maintenance.py`, §4.21): `date` (default today), `type` (`maintenance_type` picklist), `description` (required), `performed_by {person?, text}`, `downtime_days` (0–3650), `cost`, `vendor_id`, `vendor` (the last three financial). Append-only: a correction appends a new version with `supersedes` (only the latest version of a chain can be corrected, else 409 `stale`); `{supersedes, void: true, reason?}` voids it. Reads show the latest version of each live chain, newest date first, with `versions` and `first`. Writes need `edit` (cost and vendor also `financial`), are refused on archived items (409 `archived`) and log `maintenance_logged`, `maintenance_corrected` or `maintenance_voided` with the record id. `back_in_service: true` returns an asset in repair to In stock and a damaged one to `condition` (default good). | Log a repair, correct its cost, void it: three lines in `maintenance.jsonl`, none shown; correcting the first version again → 409 `stale`. |
| FR-AIM-52 | P1 | **Maintenance totals** per asset: `{count, cost, downtime_days, last: {type: date}}` over live records (`cost` only with `financial`); category roll-ups wait for the Phase 3 reports. | Repairs of 40.50 and 100 with 3 and 10 days down plus an inspection → count 3, cost 140.5, 13 days. |
| FR-AIM-60 | P1 | **Audit session** (§4.23): `edit` starts an audit of a location (with the locations under it unless `include_children: false`); `expected` is snapshotted then: live single assets there, leaving out kit children (the kit stands for them) and pools. One open audit per location (409 `audit_open` with `details.audit`). | Start an audit of the hall → its speakers and the stage's DI box are expected; a second start → 409. |
| FR-AIM-61 | P1 | **Scanning**: each code resolves like `/shelf/resolve` to `found` (expected), `unexpected` (an asset recorded elsewhere), `in_kit` (a child of an expected kit), `duplicate` (that asset was already scanned), `stock` or `unknown`; scans are kept in order (at most 5000). Checked-out expected assets count as *out*, never as not found. | Scan the office mic in the hall → *Not expected here*. |
| FR-AIM-62 | P1 | **Completion**: in one write every asset seen (found, unexpected, in a kit) gets `audited {at, by, session}` (read-only to the item routes, not cloned) and an `audited` event; `move` moves listed unexpected assets to the audited location (their kit children follow); `mark_missing` sets listed expected assets that were not found to `lost` (`marked_missing` event; 409 `checked_out` for a loaned one). Cancelling keeps the file (`cancelled`). A closed audit refuses scans (409 `audit_closed`). | Complete moving the office mic and marking the DI box missing → mic in the hall, DI box Missing. |
| FR-AIM-63 | P1 | **Not audited and end of life**: `f.status=not_audited` (a single asset not in a kit, not lost, retired or disposed, last audited more than `settings.audit_days` (30–3650, default 180) ago or never) and `f.status=eol_soon` (`eol_date`, else the in-service or purchase date plus `depreciation.life_months`, within 12 months or past; not retired or disposed); dashboard `counts.not_audited` and `counts.eol_soon` with tiles. | A new asset is Not audited; after an audit that scans it, it is not. |
| FR-AIM-70 | P1 | **Contracts** (§4.24): warranty, support, service and lease contracts (`ct-` + 8 hex): `kind`, `name` (required), `provider_id` (a vendor `vn-…`) or free-text `provider`, `number`, `start`, `end` (not before `start`; 400), `cost` (financial), `renewal` (`manual` \| `auto`), `contact`, `notes`, `assets` (asset ids, unique, at most 1000; 400 `bad_ref` for unknown ones), `archived`. Records are archived, never deleted; every write logs `created` / `updated` with `entity: contract` and the changes. | A support contract ending in 20 days lists as *Ending soon*. |
| FR-AIM-71 | P1 | **Licences**: software licences and subscriptions (`li-` + 8 hex): `name`, `vendor_id` or `vendor`, `product`, `seats` (whole number or none), `expires`, `renewal_cost` (financial), `key`, `assets`, `notes`, `archived`. `seats_used` counts linked live assets; `over_seats` when it exceeds `seats`. The `key` is returned only to callers with `edit` (others get `has_key`) and never enters history: a change logs `key_changed: true`. An asset's **coverage** lists its warranty date and the live contracts and licences naming it. Contracts and licences take documents (FR-AIM-15). | A volunteer sees a licence without its key or renewal cost. |
| FR-AIM-72 | P1 | **Expiry**: every record gets `days_left` and `status` (`active`, `expiring` within 90 days, `expired`, `open` without an end date); lists filter `within=30\|60\|90` (ending within, not yet ended; other values 400) and `expired=1`; the dashboard adds `counts.contracts_expiring` and `counts.licenses_expiring` (90 days) and `expiring {contracts, licenses: {"30", "60", "90"}}`, with tiles (each also reads "N in 30 days · N in 60", `.as-tile-s` from `assets-core.windowsLine`). `contracts.soon(days)` feeds the reminder email (PR 17). | Three contracts ending in 10, 45 and 80 days → 30 / 60 / 90 = 1 / 2 / 3. |
| FR-AIM-80 | P1 | **Server-side list** `GET /api/v2/shelf/items`: words in `q` must all match tag, serial, name, manufacturer, model, hostname, IP, MAC, spec values, owner, borrower or notes (never financial fields); filters (`a|b` matches either value) `f.category` and `f.location` include descendants, `f.status` ∈ `checked_out, overdue, disposal_requested, warranty_expiring` (warranty ends within 90 days), `not_audited`, `eol_soon` (FR-AIM-63) or a lifecycle, plus `f.lifecycle`, `f.condition`, `f.department`, `f.assigned_person`, `f.manufacturer`, `f.vendor_id` (only with `financial`; ignored otherwise); `archived` = `0` (default), `1`, `only`; `sort` (`-key` descending; missing values last; cost only with `financial`); `page`, `size` ≤ 500; gzip when accepted. NFR-2: a cold page at 25 000 assets answers in under 1 s (`tests/test_shelf_scale.py`). | `f.category=av` returns audio and video items. |
| FR-AIM-90 | P1 | **Labels** (`fathom/asset_labels.py`, §4.19): `GET /api/v2/shelf/labels` prints assets and stock items as a PDF (stdlib writer `fathom/pdf.py`, `/PrintScaling /None`, one label per page on rolls, a grid with `skip` on sheets), SVG files in a ZIP (for the Brady Workstation app) or a CSV (code, name, extra, url, id) for label software. Each label carries a QR code (ECC M, 2-module quiet zone) of `<base>/t/<code>` (base = `FATHOM_PUBLIC_URL` or the request root; code = asset tag, else the id; stock: the SKU), the code in bold, the name on up to two lines and an optional extra line; `code128=1` adds a Code 128 barcode (`fathom/code128.py`, set B with set C for digit runs) where its narrowest bar is at least 0.19 mm. Presets: Brady M511 1″×0.5″ and 1″×1″, Avery 5160 (sheet), Dymo 30334, Brother DK-1201. At most 1000 labels. |
| FR-AIM-91 | P1 | **Scan**: `GET /t/<code>` (inv:view; signed out → login and back) redirects to `/assets#/scan/<id>`, or `#/scan?code=<code>` when nothing matches; `GET /api/v2/shelf/resolve?code=` takes a code or a full `…/t/<code>` URL and matches an item id, asset tag or serial (live before archived, case-insensitive), then a stock id or SKU. Phones scan the QR with the Camera app (no in-page decoder); in the page a handheld scanner (keyboard wedge, Enter), the camera where the browser has `BarcodeDetector` (QR and Code 128) or the keyboard enter a code. Quick actions make a check-out to the caller or a recent borrower two taps (default due date). The desktop app keeps refusing the camera. |
| FR-AIM-82 | P1 | **Import** (`fathom/inventory_io.py`, §4.20): assets, stock items, locations and library models from CSV, TSV or XLSX (≤ 12 MB, 10 000 rows, 200 columns) in three steps: inspect (sheets, the detected header row, sample values and a suggested column → field mapping per entity from labels, keys and aliases), preview (every row validated and matched exactly as apply would; nothing written) and apply (the valid rows in one write; each row is new, update, unchanged or a problem; problem rows are left out and downloadable as `errors.csv` with the original cells). Modes `upsert` (default), `create`, `update`. Cells take names or paths for categories, locations, departments, vendors, people, funding sources, units and picklist values, dates as ISO, m/d/y or d/m/y (`date_order`) or Excel serials, money with symbols and separators; empty cells leave a value alone. Assets match by Fathom id or asset tag (blank tags are assigned) and refuse clashing tags, serials, hostnames and MACs; stock matches by id or SKU and `on_hand` receives (new) or counts (existing); locations match by id or name, and parents may come later in the file; models match by id or manufacturer + model (built-ins are skipped) and need global editor. Imported events carry `via: import` and the batch id. inv:edit; uploads are private to their author (admins excepted) and removed after 24 h. As on the item routes, a row that would set lifecycle `disposed` (a new asset, or one not yet disposed) needs `manage` (403 `forbidden` on that row). | 500 asset rows with 5 bad ones preview as 495 new and 5 problems; apply saves 495; importing the file again changes nothing. |
| FR-AIM-83 | P1 | **Export**: the asset list (with the list's search, filters, sort and archived scope), stock, people and locations as CSV (UTF-8 with BOM; cells starting `= + - @` or a tab are prefixed with `'`) or XLSX (stdlib writer `fathom/xlsx.py`; bold, frozen, filtered header row). Columns use the importer's labels, so an exported file imports back as updates; assets add one column per spec field. Without `financial` the cost, value, vendor, invoice and funding columns are left out, and so are spec columns whose key is financial (`inventory_access.FINANCIAL`, as `redact_item`). inv:view. | A volunteer's export has no Cost column. |
| FR-AIM-92 | P2 | **Demo data**: `fathom inventory seed --demo` (`fathom/inventory_seed.py`) fills an empty inventory (no assets, no stock; else exit 1, `409 not_empty` from `seed_demo`) with a single-site church campus: 10 locations (one a 12U booth rack `rk-booth`), departments, vendors, 6 people, about 100 assets from 25 models (mostly built-in library templates; deterministic serials), 15 stock items with reorder rules and opening counts, check-outs (one overdue), one unit in repair and one warranty ending within 90 days, so every dashboard tile has data. Phase 2 adds four units placed in the rack (a 2U amplifier at U1–2), two kits ("Wireless mic kit A": 4 handhelds and 6 × XLR-25; "Speech kit": 2 SM58 and 2 × XLR-10), a support contract and a licence ending in 25 days plus a lease and a licence further out, three maintenance records (a repair, an inspection and a lamp change on a Source Four that issued one HPL-575 from the store) and a completed audit of the youth room. `seed_demo` returns `{locations, people, models, assets, stock, kits, contracts, licenses, maintenance, audits}`. Writes go through the normal engine functions (events by `seed`). | `test_inventory_seed`; `test_ui_aim_acceptance` walks the nine Phase 1 acceptance criteria on it and `test_ui_aim_phase2` the seven Phase 2 ones (§9 rows 204–210). |
| FR-AIM-110 | P1 | **Email relay** (`fathom/notify.py`, §4.26): mail goes out with `smtplib` to `FATHOM_SMTP_HOST` (`FATHOM_SMTP_PORT`, default 587 or 465 with `ssl`; `FATHOM_SMTP_TLS` `starttls` (default) \| `ssl` \| `none`; `FATHOM_SMTP_USER` / `FATHOM_SMTP_PASSWORD` for AUTH; `FATHOM_SMTP_FROM`, default the user). Without a host email is off: nothing is sent, the routes that send answer 409 `email_off` and the UI says so. Each users.json account has an optional `email` (users admin PATCH, `PATCH /api/v2/me/notify`, `fathom user email <name> <addr\|none>`); nobody gets mail without one. Every send or failure appends `{at, kind, to, subject, ok, error?}` to `inventory/outbox.jsonl` (never a body, password or the relay's reply text). | A test email from Catalog › Settings reaches the relay and lists as *Sent* in the outbox. |
| FR-AIM-111 | P1 | **Preferences**: `users.json` `notify {overdue, low_stock, expiring, damage}`; a preference applies only when the inventory role has its capability (`overdue`, `damage`: `manage`; `low_stock`, `expiring`: `edit`) and defaults to on there, so volunteers and read-only accounts get no digest. Edited under **Notifications** (account menu, My items). | A technician can turn low stock off; overdue and damage are greyed out. |
| FR-AIM-112 | P1 | **Daily digest**: once a day at `settings.notify.hour` (0–23, default 7, server time) each account with an email gets one message listing what its preferences ask for: overdue loans (tag, name, borrower, due), low stock (SKU, description, on hand) and contracts and licences that crossed the 90, 60 or 30-day mark before their end (each record mailed once per mark and end date). No costs, prices or licence keys; links use `FATHOM_PUBLIC_URL`. Nothing to say means no mail. A server thread checks every minute; the run takes an exclusive `fcntl` lock on `inventory/.notify.lock` and records the day in `inventory/notify.json`, so several workers and restarts send at most one digest a day. `fathom inventory notify [--dry-run] [--force]` runs it from the CLI. | A licence ending in 25 days is in the next digest, and not in the one after. |
| FR-AIM-113 | P1 | **Damage and reminders**: a damage report mails at once, from a background thread after the write (a failure only reaches the outbox), to `settings.notify.damage_to` (`managers` default: `manage` capability; `technicians`: `edit`; `none`) minus those who turned `damage` off. With `settings.notify.borrower_reminders` (default off) the digest run also mails each borrower with an email (the person record's, else the linked login's) one reminder a day listing their overdue items. | Reporting damage on a mic mails the managers; the request answers 200 even when the relay is down. |
| FR-AIM-81 | P1 | **Asset inventory page** `/assets` (§6.18): dashboard counts with links to filtered lists, the server-paged asset list with search, filters, sort and bulk move / archive, an asset page with check-out / in, damage, disposal, duplicate and history, people and catalog lists. It needs no project and is where accounts with global role `none` land; controls follow the inventory capabilities. | A volunteer opens `/`, lands on `/assets`, checks an item out and sees no Edit button. |

---

## 4. Data model v2

### 4.1 Principles

- A project is one folder; its model is one JSON file `project.json` holding a **doc**: a JSON object with root objects (`meta`, `settings`, `media`) and **collections** (arrays of entities with unique `id`).
- Python passes docs as plain `dict` (no dataclasses for v2). JS passes plain objects. The v1 dataclasses (`fathom.model.Project` etc.) remain and are produced from a doc by the **flow adapter** `schema.flow_project(doc, room_id)` for the signal-flow map.
- Collections (exact names, in this order when serialized): `venues, rooms, systems, locations, racks, networks, devices, cables, bundles, floorplans, attachments, templates, imports, pages, problems, scenes`. `pages` (§4.3.15), `problems` (§4.3.16) and `scenes` (§4.3.18) are optional on disk; `normalize` adds them.
- Optional fields are **omitted** when empty/default (like v1 `to_dict`), except where a table says "always written". Readers MUST tolerate missing optional fields and unknown extra fields (unknown fields are preserved on round-trip).
- Units: lengths in meters (`length_m`), distances on plans in meters internally; `settings.units` only affects display.
- Computed data (imports overlay, validation problems, search index, trace graphs) is **never persisted** in `project.json`. Entities marked `"auto": true` are overlay-only and MUST be stripped by `schema.normalize` before saving.

### 4.2 Identifiers & references

| Thing | Format | Notes |
| --- | --- | --- |
| Entity id (all collections) | `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$` | No `:`, `/` or spaces. Case-sensitive. Unique within its collection. |
| Port id | same regex, unique within its device | |
| Generated ids | devices `slug(name)` (dedupe `-2`, `-3`…), cables `c-` + 4 digits (migration) or `c-` + 8 random `[a-z0-9]` (client/server new), bundles `b-` + 4 digits / 8 random, rooms/venues/systems/locations `slug(name)`, racks `rk-` + slug, floor plans `fp-` + slug, attachments `att-` + 12 hex, imports `imp-` + 4 digits, shares `sh-` + 22 base64url | `slug()` = existing `fathom.model.slug` (lowercase, runs of non `[a-z0-9]` → `-`, trimmed, default `item`). JS `model-core.slug` MUST produce identical output for ASCII input. |
| Entity ref (history, conflicts, highlights) | `<collection>/<id>` e.g. `devices/rio3224`; root objects `meta`, `settings`, `media` | |
| Port ref (query strings, CLI) | `<device_id>:<port_id>`; device-level `<device_id>` | |
| Project name | existing `SAFE_NAME_RE` `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` | unchanged |
| Build run name / file names | existing `_RUN_RE` per path segment | builds now have sub-folders (§5.9) |

### 4.3 Entity reference

Types: `str`, `int`, `num` (float), `bool`, `obj`, `[T]` array of T. "Req" = required on save. Defaults apply on read when omitted.

#### 4.3.1 Root

| Field | Type | Req | Default | Notes |
| --- | --- | --- | --- | --- |
| `fathom` | int | yes | — | Always `2` (always written first). |
| `revision` | int | yes | 0 | Managed by the server/storage; client values are ignored on write. |
| `meta` | obj | yes | — | §4.3.2 |
| `settings` | obj | yes | — | §4.3.3 |
| `media` | obj | no | `{}` | Per-project overrides of MEDIA entries by key, e.g. `{"analog": {"label": "Analog · XLR/TRS"}}` (v1 `media`). |
| collections | `[…]` | yes | `[]` | Always written (possibly empty) in the order of §4.1. |

#### 4.3.2 `meta` (v1 fields, unchanged)

`org` (str), `system` (str, default "Audio system"), `title` (str, default "Signal flow, mic to speaker"), `intro` (str, default v1 intro), `footnote` (str, default v1 footnote), `slug` (str), `version` (str), `author` (str), `description` (str, new, optional).

#### 4.3.3 `settings`

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `default_room` | str | first room id | Room used by `/p/<n>`, v1 endpoints and `load_project`. |
| `units` | `"metric"`\|`"imperial"` | `"metric"` | Display of lengths and plan distances. |
| `cable_tag_pattern` | str | `"{D}-{n:03}"` | §4.8 |
| `currency` | str | `"USD"` | ISO 4217 code for BOM/inventory. |
| `public_url` | str | `""` | Base URL used in QR codes, e.g. `https://av.example.org`. No trailing slash. |
| `problem_email` | str | `""` | Address offered as the e-mail fallback of "Report a problem" (§5.16) on SOP pages and the only channel in the offline bundle. Empty → no e-mail option. |
| `autosave` | bool | `true` | |
| `labels` | obj | `{"cols":3,"rows":10,"width_in":2.625,"height_in":1.0,"page":"letter"}` | Label sheet grid. |
| `assistant` | obj | `{"llm": true}` | `llm:false` disables the LLM bridge for this project even if configured. |
| `locked` | bool | absent (`false`) | Editing lock (FR-USER-12): while `true`, `/changes` and `PUT` answer 423 unless they only change `locked*`. Error `bad_type` when not a bool. |
| `locked_by`, `locked_at` | str | absent | Stamped by the server when `locked` flips to `true` (login or `local`, UTC `YYYY-MM-DDTHH:MM:SSZ`); removed when it flips back. Values clients send are overridden. |
| `suggest_url` | str | `""` | http(s) URL that receives a JSON copy of every improvement suggestion (§5.16); `FATHOM_SUGGEST_URL` is the server-wide fallback. Error `bad_enum` when not `http(s)://…`. |
| `scene` | str | absent (`""`) | Id of the active scene (§4.3.18, FR-SCN); absent or `""` = Base. Set by the server on every switch (`""` when switching back to Base). Error `bad_type` when not a string; warning `dangling_link` when no scene has that id. |

#### 4.3.4 `venues[]`

`id` (req), `name` (req), `address`, `notes`, `order` (int).

#### 4.3.5 `rooms[]`

| Field | Type | Req | Notes |
| --- | --- | --- | --- |
| `id`, `name` | str | yes | |
| `venue` | str | yes | venue id |
| `code` | str | no | ≤ 8 chars `[A-Z0-9-]`, used in cable tags (`{room}`) and labels; default = uppercase first 4 letters of slug |
| `kind` | str | no | one of `ROOM_KINDS` (Appendix A.5); default `other` |
| `order` | int | no | picker order |
| `notes` | str | no | |
| `flow` | obj | no | Signal-flow map config for this room (below) |

`room.flow` (all optional; defaults from v1 `model.py`):

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `title`, `intro`, `footnote`, `system` | str | from `meta` for the default room; `title` = meta.title, `system` = room name for other rooms | Eyebrow is `org · system`. |
| `columns` | `[{id,label,side}]` | `DEFAULT_COLUMNS` | v1 Column dicts. |
| `groups` | `[{id,label,side,note?,order?,frame?}]` | `[]` | v1 Group dicts (never `auto`). `frame: true` also draws the group as a frame on the patch canvas (FR-PV-20); members are the devices of this room whose `flow.group` is the id. |
| `spine` | `{label, show}` | `{"label":"Dante network","show":true}` | |
| `options` | obj | v1 `Options` defaults | v1 `options` dict verbatim (`auto_dante_nodes`, `auto_sources`, `dante_counts`, `appendix`, `appendix_print`, `card_width`, `column_gap`). |
| `extra_cards` | `[ExtraCard]` | `[]` | Additional cards for a device drawn twice (v1 `ref` nodes). |

`ExtraCard`: `id` (req, unique among devices **and** extra cards of the doc), `device` (req, device id), `seq` (int), and any v1 node display/placement fields: `name`, `sub`, `lines`, `kind`, `brand`, `group`, `column`, `order`, `dante`, `count`, `suffix`, `icon`, `note`, `aliases`.

#### 4.3.6 `systems[]`, `locations[]`

- System: `id`, `room` (req), `discipline` (req, Appendix A.3 key), `name` (req), `notes`.
- Location: `id`, `name` (req), `venue`, `room` (either may be empty), `kind` (`booth|stage|rack_room|storage|catwalk|closet|other`, default `other`), `notes`, `temporary` (bool: a loan, rental or event site; Settings › Locations *Temporary*), `due` (YYYY-MM-DD return date, *Due back*; the inventory location chips show it and flag it overdue).

#### 4.3.7 `racks[]`

`id`, `name` (req), `room`, `location`, `units` (int 1–60, req), `numbering` (`bottom_up` default | `top_down`), `faces` (`["front","rear"]` default), `depth_mm` (num), `order` (int), `notes`.

Rackula features (all optional, additive; `schema.RACK_WIDTHS`, `RACK_FORM_FACTORS`, `RACK_ITEM_TYPES`):

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `width_in` | int | 19 | `10` \| `19` \| `21` \| `23`; else `bad_enum` |
| `form_factor` | str | `cabinet` | `cabinet` \| `open_frame` \| `two_post` \| `four_post` \| `wall_mount` \| `road_case`; else `bad_enum` |
| `start_u` | int ≥ 0 | 1 | the label of RU 1 (§4.4.7) |
| `weight_kg` | num ≥ 0 | | the empty rack |
| `max_load_kg`, `power_limit_w` | num ≥ 0 | | budgets for `rack_overweight` / `rack_over_power` |
| `row` | str | | bay/row name; racks sharing a row are grouped (`rack-core.racksByRow`) |
| `items` | `[RackItem]` | | accessories, below |
| `patch` | `{x, y, collapsed}` | | patch canvas (FR-PV-19): `collapsed: true` draws the rack as one rack card at `x, y` in place of its devices' cards |

**RackItem** — `{id, type, u, height, face, depth, label, color, slots, weight_kg, notes}`:

| Field | Type | Req | Notes |
| --- | --- | --- | --- |
| `id` | str | yes | unique within its rack (`duplicate_id`); new ids are `ri-<n>` with the smallest unused n ≥ 1 |
| `type` | str | yes | a key of the table below (`bad_enum`); readers treat an unknown type as `other` |
| `u` | int ≥ 1 | yes | lowest occupied RU, as for devices |
| `height` | int ≥ 1 | no | default from the type |
| `face`, `depth` | `front`\|`rear`, `full`\|`half` | no | default from the type (`bad_enum`) |
| `label`, `color` (`#rrggbb`), `notes` | str | no | |
| `slots` | int 1–4 | no | shelves only, default 2 |
| `weight_kg` | num | no | counted in the rack totals |

Items are always full width. **ITEM_TYPES** (`racks.ITEM_TYPES` in Python and `rack-core.ITEM_TYPES` in JS, same order):

| type | label | height | face | depth | color | slots |
| --- | --- | --- | --- | --- | --- | --- |
| `blank` | Blank panel | 1 | front | half | `#44475a` | — |
| `vent` | Vent panel | 1 | front | half | `#44475a` | — |
| `shelf` | Shelf | 1 | front | full | `#6272a4` | 2 |
| `drawer` | Drawer | 2 | front | full | `#6272a4` | — |
| `cable_manager` | Cable manager | 1 | front | half | `#6272a4` | — |
| `brush` | Brush panel | 1 | front | half | `#6272a4` | — |
| `lacing_bar` | Lacing bar | 1 | rear | half | `#6272a4` | — |
| `other` | Accessory | 1 | front | half | `#6272a4` | — |

#### 4.3.8 `devices[]` and ports

| Field | Type | Req | Notes |
| --- | --- | --- | --- |
| `id`, `name` | str | yes | `name` = v1 `label` |
| `kind` | str | yes | Appendix A.1 key (unknown kept, warning) |
| `discipline` | str | no | override; default `KINDS[kind].discipline` (§4.4.2) |
| `room`, `system`, `location` | str | no | ids; `room: ""` = shared inventory |
| `template` | str | no | library template id it was made from |
| `manufacturer`, `model` | str | no | |
| `code` | str | no | short label code (≤ 12 chars) for cable labels; default uppercase slug without dashes, truncated to 8 |
| `sub`, `lines`, `brand`, `count`, `suffix`, `icon`, `note`, `aliases` | | no | v1 display fields (`lines`, `aliases` are `[str]`, `count` int). `count` is also the device's **quantity**: the BOM, the inventory `qty` column and summary and grouped imports all read it (absent = 1); serialised units stay separate devices |
| `dante` | bool | no | v1: card has a Dante stub on the map spine / is a Dante device |
| `dante_name` | str | no | Dante device name for import matching |
| `status` | str | no | `installed` (default) \| `planned` \| `spare` \| `retired` |
| `tags` | `[str]` | no | free tags |
| `routing` | obj | no | `{"mode": "matrix"\|"passthrough"\|"indexed"\|"none"\|"explicit", "map": [[in_port, out_port], …]}`; default mode from kind (§4.4.5) |
| `ports` | `[Port]` | yes | always written (may be `[]`) |
| `channels`, `channel_links` | `[Channel]`, `[ChannelLink]` | no | console internals — input channels, buses, DCAs and the patch edges between them (§4.3.17); a doc with them is v2-only |
| `flow` | obj | no | `{group, column, order, seq, show}` map placement for the device's primary card; `show:false` hides it from the map |
| `patch` | obj | no | `{x, y}` world coordinates in the patch view (px at zoom 1); `collapsed: bool` |
| `rack` | obj | no | `{id, u, height, face, side, depth}` (FR-RACK-02), plus optional `shelf` (str: id of a `shelf` item in the same rack), `slot` (int ≥ 0: the cell, 0 = leftmost), `color` (`#rrggbb` block colour override), `image_front`, `image_rear` (str: attachment ids of this device). A device with `shelf` keeps `u` and `face` equal to the shelf's so older clients draw it at the right height (§4.4.7) |
| `weight_kg`, `power_w` | num ≥ 0 | no | override the template values in rack totals and annotations; a doc with either is v2-only (§4.6.7) |
| `inventory` | obj | no | `{serial, asset_tag, firmware, purchase_date (YYYY-MM-DD), warranty_until (YYYY-MM-DD), vendor, cost (num), currency, po, notes, condition, fields}`; `condition` ∈ `CONDITIONS` (A.5; unknown values are dropped by `normalize`, warning `bad_condition`), `fields` = custom fields `{str: str}` (≤ 32 keys ≤ 40 chars, values ≤ 500 chars; FR-INV-07) |
| `container` | str | no | id of the `container`-kind device this device travels or lives in (FR-INV-08); warnings `container_missing`, `container_not_container`, `container_cycle`; contents are computed (`schema.container_contents`) |
| `short_code` | str | no | 8 chars over `23456789ABCDEFGHJKLMNPQRSTUVWXYZ`, unique per doc, shown as `XXXX-XXXX` (FR-INV-09); `normalize` upper-cases, strips `-` and drops malformed values, never assigns; the store assigns missing codes on every write and keeps existing ones (unless `settings.short_codes` is `false`) |
| `interfaces` | `[Interface]` | no | §4.3.9 |
| `dmx` | obj | no | `{universe, address, footprint, mode, channel, protocol, port}` (FR-DMX-01) |
| `clock` | obj | no | `{role: CLOCK_ROLES (leader\|follower\|internal\|external), source: str, sample_rate: int Hz 8000–768000}` word clock / PTP role (inspector *Clock & network*); `bad_enum` / `bad_value` errors |
| `network_tier` | str | no | `NETWORK_TIERS`: `core` \| `distribution` \| `access` (switch layer; inspector *Clock & network*); `bad_enum` error |
| `led_wall` | obj | no | LED wall (FR-LIB-10): `{columns, rows (int 1–200), panel: {model, manufacturer (str), px_w, px_h (int 1–4096, required), width_mm, height_mm, power_max_w, power_typ_w, weight_kg (num > 0)}, canvas?: {width, height (int ≥ 1), x, y (int ≥ 0; the wall's top-left pixel)}}`. The device's `count` is the panel count (columns × rows; warning `led_wall_count_mismatch` otherwise), so the BOM (§5.8.2) counts panels and `inventory.cost` is per panel. Panel specs are only what the user entered; nothing is looked up or defaulted (`fathom/ledwall.py`, `js/ledwall-core.js`) |
| `merged_from` | `[obj]` | no | provenance written by a device merge (§4.11.1): `[{id, name, source, at, by, fields: [str]}]` per absorbed duplicate |
| `auto`, `source` | | — | overlay-only; never persisted |

**Port**

| Field | Type | Req | Default | Notes |
| --- | --- | --- | --- | --- |
| `id` | str | yes | | unique per device |
| `name` | str | yes | | physical name ("Input 1", "AES Out 1/2") |
| `dir` | `in`\|`out`\|`io` | yes | | |
| `medium` | str | yes | | MEDIA key |
| `connector` | str | no | medium default | e.g. `XLR3F` |
| `group` | str | no | `""` | section heading ("Analog In"); expansion sets it |
| `index` | int | no | position in group (1-based) | display number |
| `channels` | int | no | 1 | multichannel ports (Dante 64, AES 2, MADI 64) |
| `label` | str | no | | what's on it ("Kick In", "Wireless 1") |
| `note` | str | no | | troubleshooting/map note (assistant suggestions write here) |
| `fields` | obj | no | | patch-table custom column values `{<column id>: str}` (§6.6, `settings.patch_columns`) |
| `origin` | `template`\|`declared`\|`link`\|`user` | no | `user` | `declared` = from v1 `ports`, `link` = generated by migration from link text |

#### 4.3.9 `networks[]` and interfaces

- Network: `id`, `name` (req), `vlan` (int 1–4094), `subnet` (CIDR, e.g. `10.20.0.0/24`), `gateway` (IP), `protocol` (`dante|aes67|avb|ndi|st2110|sacn|artnet|qlan|control|management|other`), `dhcp_range` (str), `notes`.
- Interface (in `device.interfaces[]`): `id` (req, unique per device, e.g. `primary`), `role` (`primary|secondary|control|management|media`, default `primary`), `ip`, `prefix` (int 0–32) or derive from network, `gateway`, `vlan`, `mac`, `hostname`, `dhcp` (bool), `protocol` (as Network), `network` (network id), `switch` (device id), `switch_port` (port id or text), `port` (this device's port id carrying it), `note`.

#### 4.3.10 `cables[]` and `bundles[]`

**Cable**

| Field | Type | Req | Notes |
| --- | --- | --- | --- |
| `id` | str | yes | |
| `from`, `to` | `{device, port?}` | yes | `port` omitted = device-level endpoint |
| `medium` | str | yes | MEDIA key (default from the from-port, else to-port, else `analog`) |
| `tag` | str | no | printed cable ID (unique within doc; duplicate → warning `tag_duplicate`) |
| `type` | str | no | physical type ("XLR3 M-F", "Cat6 STP", "RG6 12G") |
| `length_m` | num | no | |
| `color` | str | no | jacket/label color name or `#rrggbb` |
| `channels` | int | no | channels carried (default = min(port channels) or 1) |
| `status` | str | no | as device status |
| `bidirectional` | bool | no | |
| `bundle` | str | no | bundle id |
| `label`, `signal`, `note`, `count`, `from_text`, `to_text` | | no | v1 link display fields (`label` = map label "AES · L/R", `signal` = "Main L/R", `count` = v1 channel count, `from_text`/`to_text` = v1 `from_port`/`to_port` text) |
| `flow` | obj | no | `{seq, from_card, to_card}`: map ordering and v1 ref-card endpoints |
| `route` | obj | no | FR-PLAN-15 advisory routing on one plan: `{plan: <floorplan id>, points: [[x, y], …] (user corners between the two markers, normalised), via: [<path id>, …] (ordered `floorplan.paths` the run follows), slack_m (default 0), drop_m (vertical drop at each end, added once per end, default 0), mode: "auto"\|"manual"}`. The run exists only where both end devices have a marker (`floorplan.markers[].device`); otherwise the route is ignored. `mode` outside the enum, non-numeric `slack_m`/`drop_m` or malformed `points` → error `bad_type`/`bad_enum`; `plan` that is not a floor plan → warning `route_wrong_plan`; a `via` id with no such path on the plan → warning `route_dangling_path` (straight run instead). Never added by `normalize`. |
| `auto`, `source` | | — | overlay-only |

**Bundle** (multicore / loom / snake): `id`, `kind` (`multicore|loom|snake|link`, default `link` for migration), `tag`, `type`, `length_m`, `medium`, `label`, `signal`, `note`, `count`, `from_text`, `to_text`, `bidirectional`, `flow {seq, from_card, to_card}`, `route` (same shape as a cable's; a bundle's run uses its first member cable's end devices). Member cables reference it via `cable.bundle`.

#### 4.3.11 `floorplans[]`

| Field | Type | Req | Notes |
| --- | --- | --- | --- |
| `id`, `name`, `room` | str | yes | |
| `source` | `{attachment, kind, page}` | yes | original upload (`kind` ∈ `png jpg svg pdf drawio dxf dwg`) |
| `image` | `{attachment, kind, width, height}` | yes | displayable render (`kind` ∈ `png jpg svg`); width/height in px |
| `layers` | `[{name, color, visible, count}]` | no | DXF/Draw.io layers |
| `hidden_layers` | `[str]` | no | |
| `calibration` | `{p1:[x,y], p2:[x,y], distance, unit:"m"|"ft"}` | no | normalized points |
| `units` | obj | no | from DXF: `{"insunits": 6, "meters_per_unit": 1.0}` |
| `markers` | `[{device, x, y, rotation?, label?}]` | no | normalized 0–1 coordinates relative to `image` width/height; one marker per device per plan |
| `paths` | `[Path]` | no (`normalize` → `[]`) | FR-PLAN-14 shared trunks: `{id: "pt-xxxxxxxx", name, kind: tray\|catwalk\|trench\|conduit\|floor\|other, points: [[x, y], …] (normalised, ≥ 2), color?: "#rrggbb", elevation_m?: number (extra vertical run added once per path use, default 0), note?}`. Validation: `paths` not a list → error `bad_type`; a path whose `points` is not ≥ 2 `[x, y]` number pairs → error `path_bad_points`; a point outside [0, 1] → warning `path_bad_points`; ids follow §4.2 and are unique per plan. Edited through `/changes` ops on the floor plan. |
| `annotations` | `[Annotation]` | no | FR-PLAN-18 drawn notes, in normalised plan coordinates: `{id: "an-xxxxxxxx", type: text\|note\|image\|box\|circle\|triangle\|halfcircle\|polygon\|draw, x, y, w (top-left and width; not for `draw`, `polygon`), h (`note`, `image`, `box`, `circle`, `triangle`, `halfcircle`), points: [[x, y], …] (`draw` ≥ 2, `polygon` ≥ 3, closed), rotation: 90\|180\|270 (`triangle`, `halfcircle`; clockwise inside the box, omitted = 0: apex / dome up), text (`text`, `note`; ≤ 2000 chars), size: s\|m\|l\|xl (`text`, `note`), color: "#rrggbb" (every type but `image`), stroke: thin\|medium\|thick (shapes and `draw`), fill: true (`box`, `circle`, `triangle`, `halfcircle`, `polygon`), attachment (`image`, an `attachments[]` id)}`. Text size and line width are fractions of the plan's shorter side (`s` 0.012, `m` 0.02, `l` 0.032, `xl` 0.05; `thin` 0.002, `medium` 0.004, `thick` 0.008), so the export matches the screen; the palette is `#e5484d #f5a524 #f7d154 #30a46c #3e8ef7 #8e4ec6 #1b1f2a #ffffff` (notes default `#f7d154`, everything else `#e5484d`); pinned for JS and Python by `tests/fixtures/annotation_contract.json`. Validation: not a list / not an object → error `bad_type`; missing, bad or duplicate id → `missing_field` / `bad_id` / `duplicate_id`; unknown `type`, `size`, `stroke`, `rotation` → `bad_enum`; a non-number coordinate, a colour that is not `#rrggbb` or a non-boolean `fill` → `bad_type`; a drawing without ≥ 2 points or a polygon without ≥ 3 → `annotation_bad_points`; an image without `attachment` → `missing_field`; `x`/`y` or a point outside [0, 1] → warning `annotation_out_of_bounds`; an unknown attachment → warning `dangling_ref`. Edited by replacing the list with one `merge` op on the floor plan (`floorplan-core.addAnnotationOps` / `updateAnnotationOps` / `deleteAnnotationOps`). Not part of scenes. Triangle, half-circle and polygon outlines come from `floorplan-core.shapePath` / `floorplan.shape_path` (same path data, pinned by the fixture). |
| `grid` | `{size, unit: "m"\|"ft"}` \| null | no | FR-PLAN-19 square grid every `size` units (0.01–1000) through `calibration.p1`; drawn only when the plan is calibrated. Presets 1, 2, 5, 10 ft and 0.5, 1, 2, 5 m (`floorplan-core.GRID_PRESETS`); set with one `merge` op (`gridOps`). Validation: not an object → `bad_type`; unit not m/ft → `bad_enum` (missing → `missing_field`); size out of range → `bad_type`. |
| `order`, `notes` | | no | |

#### 4.3.12 `attachments[]`

`id`, `name` (original filename, req), `file` (path relative to the project dir, `files/<id>/<safe-name>`, req), `mime` (req), `size` (int), `sha256`, `device` (optional device id), `kind` (`photo|document|floorplan|floorplan-source|other`), `uploaded` (UTC ISO), `by` (username), `note`.

#### 4.3.13 `imports[]`

`id` (req), `kind` (registry key, req), `path` (relative to project dir or absolute, req), `device` (v1 `node`), `room` (default = default room), `label`, `options` (obj, importer-specific), `added`, `by`.

#### 4.3.14 `templates[]`

Project-local templates in the format of §4.5 plus `"source": "project"`.

#### 4.3.15 `pages[]` — SOP wiki

Standard operating procedures, troubleshooting guides, checklists and reference pages written in Markdown and linked to the equipment they apply to. A doc with pages is v2-only (`is_v1_expressible` → false).

| Field | Type | Req | Default | Notes |
| --- | --- | --- | --- | --- |
| `id` | str | yes | — | Generated `pg-` + 8 hex. |
| `slug` | str | yes | — | `^[a-z0-9][a-z0-9-]{0,79}$`, unique in the project (error `duplicate_slug`); used in URLs and `[[page:<slug>]]` links. |
| `title` | str | yes | — | |
| `kind` | str | no | `sop` | `sop`, `troubleshooting`, `checklist`, `reference` (error `bad_enum`). |
| `status` | str | no | `published` | `draft` (hidden from viewers), `published`, `archived`. |
| `parent` | str | no | — | Parent page id; must exist (`dangling_ref`), no loops (`page_cycle`). |
| `order` | int | no | — | Position among siblings (renumbered 1..n by `/move`). |
| `summary` | str | no | — | One line for lists; falls back to the first 160 characters of the body. |
| `body` | str | no | `""` | Markdown (§5.15). |
| `tags`, `rooms`, `devices`, `attachments` | `[str]` | no | `[]` | Explicit "applies to" links (unknown ids are warnings `dangling_link`). Body refs count too (§5.15 backlinks). |
| `review_due` | str | no | — | ISO date (warning `bad_date`). |
| `owner`, `created`, `updated`, `updated_by` | str | no | — | Set by the server/editor. |
| `completions` | `[{at, by}]` | no | `[]` | "Mark complete" records by editors (§5.16), newest last, capped at 20. |

Archived pages are hidden from viewers and volunteers everywhere (app tree, inspector "Procedures", public routes, QR sheets, report section, offline bundle); editors see them under the tree's "Archived" filter (or when searching) and can restore them (`status: published`). Deleting a page that has children archives it instead (§5.15 DELETE).

#### 4.3.16 `problems[]` — problem reports

"Report a problem" entries filed from SOP pages (app, public `/p/` pages, share links). Small on purpose: a problem is a line of text tied to a device and/or page, with its reporter and channel, until an editor resolves it. A doc with problems is v2-only.

| Field | Type | Req | Default | Notes |
| --- | --- | --- | --- | --- |
| `id` | str | yes | — | Generated `pr-` + 8 hex. |
| `text` | str | yes | — | Description (error `missing_field` when empty; the server caps at 2000 chars). |
| `status` | str | no | `open` | `open`, `resolved` (error `bad_enum`). |
| `device`, `room`, `page` | str | no | — | Device id, its room at report time, page slug (unknown ids are warnings `dangling_link`). |
| `attachment` | str | no | — | Photo uploaded with the report (`attachments[]` entry with `kind: photo`, `note: "Problem report <id>"`; warning `dangling_link`). |
| `created`, `by`, `via` | str | no | — | Set by the server: UTC time, reporter (login, or the typed name, or `anonymous`), channel `app` / `public` / `share`. |
| `resolved`, `resolved_by`, `note` | str | no | — | Set when resolved (cleared on reopen). |
| `kind` | str | no | `problem` | `problem` or `suggestion` ("Suggest an improvement", FR-UX-18 / §5.16); suggestions never change a device status and may be forwarded to `settings.suggest_url`. |

#### 4.3.17 Console channels — `devices[].channels[]` and `channel_links[]` (`fathom/console.py`)

A mixing console is more than its connectors: the signal enters on a Dante receive channel, lands on an **input channel**, is sent to **buses** (mix, matrix, stereo, mono), grouped under **DCAs**, and leaves on a transmit channel or an Omni output. `channels[]` lists those logical channels and `channel_links[]` the edges between them, so a trace can follow *Bass → Rio analog in 6 → Dante 17 → CH 12 "Bass" → ST L/R → Dante 63/64 → Rio out 1/2 → amps*. The model is generic (any console); importers populate it (today the Yamaha CL/QL CSV export, §7.3.x), users edit it, and the tracer reads it. A doc that has them is v2-only (`is_v1_expressible` → false).

**Channel**

| Field | Type | Req | Notes |
| --- | --- | --- | --- |
| `id` | str | yes | unique per device; convention `<prefix>-<index>[-<side>]`: `in-12`, `stin-4-l`, `mix-3`, `mtx-7`, `st-l`, `mono`, `dca-1`, `mute-2`, racks `fx-1` / `geq-3` / `prfx-6` (`console.channel_id`) |
| `kind` | str | yes | `input`, `stereo_input`, `mix`, `aux`, `group`, `matrix`, `stereo`, `mono`, `dca`, `mute_group`, `rack`, `monitor`, `cue`, `talkback`, `oscillator` (`vocab.CHANNEL_KINDS`; unknown kept, warning `unknown_channel_kind`) |
| `index` | int | no | console number (`CH 12` → 12); omitted for `stereo` / `mono` |
| `side` | str | no | `L` / `R` for stereo pairs (`stereo_input`, `stereo`) |
| `rack` | str | no | rack family for `kind: rack` (`FX`, `GEQ`, `PRFX`, `PEQ`); the rack's two sides are endpoint `tag`s `A` / `B` |
| `name` | str | no | console name ("Bass", "9 IEM", "BAND") |
| `label` | str | no | display label override; default `CH 12`, `ST IN 4 L`, `MIX 3`, `MATRIX 7`, `ST L`, `MONO`, `DCA 1`, `FX 1` (`console.channel_label`) |
| `color`, `icon`, `note` | str | no | console colour / icon names, free note |
| `source` | str | no | `user` (default when edited in the app), `yamaha`, `clf`, `dante`, `csv` (`vocab.CHANNEL_SOURCES`; warning `bad_enum`). `user` and `csv` are hand-entered (`console.MANUAL_SOURCES`): imports never overwrite them (§4.11). `clf` is reserved — the CL Editor `.CLF` console file is a proprietary, undocumented binary and is **not** parsed (§7.3, *Console sends*); sends and DCA membership are entered in the inspector or through the console CSV template (§5.7.4). |

**ChannelLink** — `{from, to, kind, insert?, note?, source?}`; `from`/`to` are **endpoints**:

| Endpoint | Meaning |
| --- | --- |
| `{"channel": "in-12"}` | a console channel of this device; racks add `"tag": "A"` / `"B"` |
| `{"port": "dante-primary", "ch": 17}` | sub-channel `ch` (1-based) of a multichannel port of this device; `ch` omitted for mono connectors (`{"port": "omni-out-7"}`). At `from` the signal **enters** the device (a receive channel), at `to` it **leaves** (a transmit channel). |
| `{"text": "REC 1"}` | a console port the importer could not map onto a device port (kept verbatim; warning `dangling_port` when a `port` id is unknown, the link is kept as text) |

| `kind` | Edge | Example |
| --- | --- | --- |
| `input_patch` | port / rack → input channel | `DANTE 17 → CH 12` |
| `send` | channel → bus (level not modelled; absence means *not recorded*, never *off*) | `CH 12 → ST L`, `CH 12 → MIX 9` |
| `output_patch` | bus / channel → port / rack | `ST L → DANTE 63`, `MIX 9 → OMNI 3` |
| `direct_out` | input channel → port (`DIR CH 43`) | `CH 43 → SLOT1 9` |
| `insert_send` / `insert_return` | channel ↔ rack or port; `insert` = insert slot 1/2 | `MATRIX 7 → PRFX 1 A`, `PRFX 1 A → MATRIX 7` |
| `dca`, `mute` | input channel / bus → DCA / mute group (control only — a trace reports them as *via*, never as an audio hop unless asked) | `CH 12 → DCA 1` |

Validation (`schema._channel_problems`): errors `bad_type`, `missing_field` (channel `id`/`kind`, link `from`/`to`/`kind`), `bad_id`, `duplicate_channel`, `dangling_channel` (endpoint channel not in `channels[]`), `bad_enum` for a non-positive `ch` or an `insert` other than 1/2; warnings `unknown_channel_kind`, `unknown_link_kind`, `bad_enum` (source), `dangling_port`. A link whose two endpoints are both ports is allowed (console-internal port-to-port patch). Links are unordered; `console.sort_channels` orders channels by kind, rack, index, side.

#### 4.3.18 `scenes[]` — named patch + placement variants (`fathom/scenes.py`, FR-SCN)

A scene is a named snapshot of the parts of the model that change between events (§3.29). The collection is the last one in §4.1 order, optional on disk (`normalize` adds it), and makes a doc v2-only. `settings.scene` (§4.3.3) names the active one; the implicit **Base** has no entry until the first switch away from it, when the server stores Base's state in an entry flagged `base: true` so it can be restored. The API always exposes Base under the id `base`.

| Field | Type | Req | Default | Notes |
| --- | --- | --- | --- | --- |
| `id` | str | yes | — | Generated `sc-` + 8 hex (`scenes.new_id`). |
| `name` | str | yes | — | ≤ 80 chars (error `bad_enum` beyond; `missing_field` when empty). Duplicate names (case-insensitive) are a warning `duplicate_name`. |
| `note` | str | no | — | Free text. |
| `base` | bool | no | `false` | The entry holding Base while another scene is active (named *Base*, created automatically). At most one (error `bad_enum` on the others). Cannot be deleted. |
| `created`, `by`, `updated` | str | no | — | UTC `YYYY-MM-DDTHH:MM:SSZ`, login of the creator; `updated` is stamped on every capture into / activation of the entry. |
| `data` | `SceneData` | no | — | The snapshot (below). Kept verbatim by `normalize`. For the **active** scene it is only as fresh as the last switch or *Save*; readers compare the active scene live (`scenes.capture(doc)`). |

**`SceneData`** = `{"cables": [cable…], "bundles": [bundle…], "markers": {<floorplan id>: [marker…]}, "devices": {<device id>: {"room"?, "location"?, "rack"?, "patch"?}}}` — full cable / bundle / marker objects (§4.3.10, §4.3.11); per device only the four placement fields, each present only when the device had it (an empty object means *no placement*). Validation: `data` and its four members must have these types (error `bad_type`); cables, markers and device entries that point at devices or ports that no longer exist are warnings `dangling_link` (`scenes.apply` drops such cables and markers), so deleting a device never makes a scene unsaveable.

Functions (pure): `capture(doc) -> SceneData`, `apply(doc, data) -> doc`, `diff(a, b) -> {cables: {added, removed, changed}, bundles: {…}, devices: {moved}, markers: {added, removed, moved}, summary: {cables_added, cables_removed, cables_changed, bundles_changed, devices_moved, markers_changed}, text}`, `summarize(doc) -> [{id, name, note, base, active, created, by, updated, diff: <summary>, text}]` (Base first), `scene_data(doc, sid)`, `activate(doc, sid, by="") -> (doc, {from, to, diff})` (`sid` may be `base`; no-op when already active; `KeyError` unknown), `create(doc, name, note="", by="", copy_from=None) -> (doc, scene)`, `save_current(doc, sid)`, `delete(doc, sid)` (`ValueError` for Base; the active scene is left for Base first), `rename(doc, sid, name=None, note=None)`.

### 4.4 Semantics

#### 4.4.1 Normalization (`schema.normalize(doc) -> doc`)

Returns a new doc: sets `fathom: 2`; ensures every collection exists; strips entities/ports with `auto: true`; drops `null` values and empty strings/arrays/objects from optional fields (except `ports`); sorts nothing (order is meaningful). `normalize` is idempotent and is applied before every save.

#### 4.4.2 Discipline

`discipline(device) = device.discipline or KINDS[device.kind].discipline or "other"`. A cable's discipline = `MEDIA[cable.medium].discipline` (unknown → `other`). A port's discipline = its medium's discipline.

#### 4.4.3 Port-group expansion (shared Python/JS algorithm)

Input: list of groups `{group, dir, medium, connector?, count?, names?, dirs?, channels?, start?, label?, labels?}` (`dirs` maps a name to its own direction, e.g. `{"In": "in", "Out": "out"}`). Output: list of ports in order.

```
for g in groups:
    base = slug(g.group)                        # "Mic/Line In" -> "mic-line-in"
    if g.names:                                 # explicit per-port names
        for i, nm in enumerate(g.names, 1):
            emit(id = base + "-" + slug(nm), name = g.group + " " + nm, index = i)
    elif (g.count or 1) > 1 or g.start:         # numbered
        s = g.start or 1
        for k in range(count):
            n = s + k
            emit(id = base + "-" + str(n), name = g.group + " " + str(n), index = n)
    else:                                       # single
        emit(id = base, name = g.group, index = 1)
    each emitted port: dir = g.dirs[nm] if g.dirs and the port came from names and nm in g.dirs else g.dir,
                       medium = g.medium, connector = g.connector (if any),
                       group = g.group, channels = g.channels (if > 1), origin = "template",
                       label = g.labels[i-1] if g.labels and i <= len(labels) else g.label (if any)
de-duplicate ids: if an id already exists in the output, append "-b", "-c", ...
```

v1 `ports` declarations use `{name, direction, medium, count?, labels?}`: they are converted first (`group = name`, `dir = {"in":"in","out":"out","bi":"io","io":"io"}[direction]` default `io`), with `labels` acting as `names` (v1 semantics: one port per label), origin `declared`. **Network media rule (v1 only):** a v1 group whose medium is in `{dante, avb, aes67, aes50, madi, snake, network, qlan}` with `count` N > 1 becomes **one** port (id `slug(name)`, `channels: N`), because v1 counts there are channels, not connectors.

Shared vectors live in `tests/fixtures/port-expansion.json` (T1 creates; T2 reads): `[{"input": {...groups...}, "v1": false, "expected": [...ports...]}]`, at least 8 cases (numbered, named, single, start offset, labels, dedupe, v1 network rule, v1 labels).

#### 4.4.4 Connection rules (`canConnect`)

| From dir → To dir | Result |
| --- | --- |
| out → in, out → io, io → in, io → io | allowed |
| in → anything, anything → out | error `bad_direction` (UI refuses) |
| same device, same port | error `self_loop` |

Medium checks (only when both ports have media): equal → ok; `carries` intersect → warn `medium_mismatch` ("HDMI → SDI: needs a converter?"); disjoint → warn `medium_incompatible`. Target `in` port already having ≥ `channels` cables → warn `port_overuse`. A port with `dir: in` receiving a cable from a device-level endpoint is ok.

#### 4.4.5 Internal routing (used by tracing)

| Mode | Internal edges |
| --- | --- |
| `matrix` | every `in`/`io` port → every `out`/`io` port (≠ itself) where `carries(in) ∩ carries(out) ≠ ∅` (∩ the trace discipline when filtered) |
| `passthrough` | port A (`in`/`io`) → port B (`out`/`io`), `A.medium == B.medium`, and either (a) A and B are in the **same** group and that group has exactly one `in` port (thru semantics: `DMX In → DMX Out/Thru`, `Power In → Power Out`), or (b) `idx(A) == idx(B)` and `stem(A.group) == stem(B.group)` for different groups, where `idx(p) = p.index or (1-based position of p among ports with the same group)` and `stem(g)` = `slug(g)` split on `-` with the tokens `in, input, inputs, out, output, outputs, thru, through, loop` removed, re-joined with `-`. Examples: "Analog In"/"Analog Out" → `analog`; "HDMI In"/"HDMI Out" → `hdmi`; "IEM Return" → `iem-return` (no partner). Used for passive snakes, wall plates, DMX thru, speaker thru. |
| `indexed` | channel-numbered stage boxes and converters: analog/AES **in** port *n* → sub-channel *n* of every multichannel (`channels > 1`) `out`/`io` port, and sub-channel *n* of every multichannel `in`/`io` port → analog/AES **out** port *n*, where *n* counts the device's single-channel in (resp. out) ports in port order, a 2-channel AES port taking two numbers (Rio3224-D: analog in 1–32 → Dante TX 1–32; Dante RX 1–16 → analog out 1–16, RX 17–24 → AES out 1/2–7/8). Port-level tracers (which do not know sub-channels) treat it as `matrix`. |
| `none` | no internal edges (endpoints: speakers without thru, streams, projectors) |
| `explicit` | exactly `routing.map` pairs |

Default mode per kind is the `routing` column of Appendix A.1; a template's `routing` (§4.5) is copied onto devices made from it (`library.instantiate`). The built-in Yamaha R/Tio and Focusrite RedNet stage-box templates use `indexed`.

#### 4.4.6 State filter

`state=all` (default): everything except `retired`; `state=everything`: include retired; `state=planned`: planned + installed; `state=as_built`: installed only. Applies to devices; cables follow their own status, and a cable is excluded if either endpoint device is excluded. Spares (`spare`) are included only in `all`/`everything` and in inventory/BOM regardless of state.

#### 4.4.7 Rack semantics (shared Python/JS: `fathom/racks.py`, `js/rack-core.js`, `js/rack-display-core.js`)

The contract fixture `tests/fixtures/rack_contract.json` (≥ 14 cases, run by `tests/test_rack_contract.py` and `tests/js/rack-contract.test.mjs`) pins these rules in both languages. It is `{"cases": [{name, doc, rack, expect}]}`; every `expect` key is optional: `labels {u: label}`, `width_px`, `collisions`, `fits [{device|item, u, spec|opts, ok, reason, conflicts}]`, `shelf {item, cells}`, `totals`, `annotations {deviceId: {field: value}}`, `problems [codes]` (Python only), and `rows [[rack ids per group]]` and `add_item {spec, id, u}` (JS only). A case skips only when the function under test is missing.

- **Labels.** `racks.ru_label(rack, u)` / `ruLabel(rack, u)` returns the printed label of physical RU `u` as a string. With `s = start_u` (default 1): `bottom_up` → `u − 1 + s`; `top_down` → `units − u + s`. Numbering changes **only the labels**: RU 1 is always drawn at the bottom (`_block_y`, `uToY`), and `u` in the data always counts from the bottom.
- **Width.** `racks.rack_width_px(rack)` / `rackWidthPx(rack)` = `round(320 × width_in / 19)`: 10″ → 168, 19″ → 320, 21″ → 354, 23″ → 387 px. `RU_PX = 22`.
- **Participants.** Rack-level devices (racked, with a `u`, not on a shelf) and items with a `u`. Item refs are written `item:<id>`. A device occupies `u … u+height−1`; full depth blocks both faces, half depth only its `face`; half-width sides collide only with the same side or `full`; items are always `full` width.
- **Collisions.** `collisions(doc, rack)` → `[{a, b, u, face}]`, one per colliding pair and face, `u` = lowest overlapping RU, `a < b` as strings, sorted by `(u, face, a, b)`. `fits(doc, rack, device, u, opts)` counts items, so its conflicts may contain `item:<id>`. `itemFits(doc, rack, itemId|null, u, spec)` → `{ok, reason, conflicts}` with `reason` ∈ `''`, `rack_unknown`, `out_of_range`, `occupied`.
- **Shelves.** A device with `rack.shelf` stands in cell `rack.slot` of that shelf item: it is drawn inside the cell (cell x = `slot × width / slots`), is **not** a participant and keeps `u`/`face` equal to the shelf's. `racks.shelf_contents(doc, rack, item)` / `shelfCells` → `[{slot, device}]` of length `slots`; `device` is the first device on that cell in `doc.devices` order, or null; devices whose slot is outside `0…slots−1` are left out. Taking a device off a shelf (`placeOps`) clears `shelf` and `slot`; deleting a shelf (`delItemOps`) unracks its children.
- **Totals.** `racks.rack_totals(doc, rack)` / `rackTotals(doc, rack, info)` → `{units, used_u, free_u, weight_kg, max_load_kg, power_w, power_limit_w, devices, items}`. `used_u` = number of RUs 1…units with a participant on either face; `free_u = units − used_u`. `weight_kg` = rack `weight_kg` + Σ device weight + Σ item `weight_kg`; `power_w` = Σ device power; device weight/power = the device's `weight_kg`/`power_w`, else the template's, else 0, over every device whose `rack.id` is this rack (shelf children and devices without a `u` included). `max_load_kg`/`power_limit_w` = the rack value or null; `devices` / `items` = counts. Numbers are rounded to 1 decimal. Python resolves templates with `library.get_template` (every tier, including the catalog); JS uses `doc.templates`, then the optional `info` map `{templateId: summary}` (`rack-display.loadTemplateInfo`). Unknown rack: Python raises `KeyError`, JS returns null. See the known differences below.
- **Annotations.** `racks.annotation_value(doc, device, field)` / `annotationValue(doc, device, field, info)` → string, `''` when unknown: `name`; `model` = `manufacturer + ' ' + model` trimmed; `ip` = the first interface ip with `role: "primary"`, else the first non-empty ip; `serial`, `asset_tag` (from `inventory`); `code`; `power` = `'<n> W'` and `weight` = `'<n> kg'` when > 0 (no trailing `.0`); `status` (default `installed`).
- **Block colour.** `rack.color`, else `CATEGORY_COLORS[template.rack_category]`, else the discipline colour, else `#9aa3b5` (JS). Category colours (from Rackula): server `#4A7A8A`, network `#7968A6`, firewall `#C0392B`, storage `#3D7A4A`, power `#A84A4A`, kvm `#926A40`, av-media `#A85A7A`, cooling `#75753F`, chassis `#5A6A8A`, shelf `#6272A4`, blank `#44475A`, cable-management / patch-panel / other `#6272A4`. Text on a block is black or white by WCAG contrast (`textColorOn`).
- **Images.** A device image for a face is the template's `image_<face>` (a path under `static/rack-images/`, §4.5.1). The front image is never shown on the rear. JS `deviceImage(device, info, face, {base, attachmentUrl})` prefers the device's `rack.image_<face>` attachment when `attachmentUrl` is given; the server SVG uses template images only.
- **Ops** (JS, pure, §6.7): every item op is one `merge racks/<id>` with the whole `items` array (plus device merges where needed). `addItemOps` without `u` takes the first fit from the top and returns `{ops: [], id: ''}` when nothing fits; `moveItemOps` refuses (`[]`) on a collision unless `force`; `placeOnShelfOps` writes `{id, u: shelf.u, height: 1, face: shelf.face, side: 'full', shelf, slot}` and returns `[]` when the target is not a shelf, the slot is out of range or the cell is taken. `duplicateDeviceOps` copies a device (new slug id, name + ` (copy)`; drops serial, asset tag, interface ip/mac/hostname, `merged_from`, `patch`) to the first fit in the same rack, else unracked; `duplicateRackOps` copies the rack (new `rk-` id, same items) and, with `devices`, its devices at the same positions.
- **SVG** (`racks.rack_svg(doc, rack_id, face="front", scale=1.0, *, images=False, annotate=None, base_url="")`, Python only). The title reads `<name> · <face>` (`front + rear` for `both`) with tspans `<used>/<units>U used · <free>U free`, `<kg>[/<max>] kg` and `<W>[/<limit>] W`, red when over a limit. `face="both"` draws front and rear side by side, each with a caption. Rails carry the `ru_label` labels and the width follows `width_in`. Full-depth blocks of the other face are drawn at opacity 0.45, with the face they belong to (`(rear)` / `(front)`) after their label, and colliding blocks get a red stroke. Each item type has its own look: `blank` is flat, `vent` slotted, `brush` has bristles, `drawer` a handle, `cable_manager` rings, `lacing_bar` is a thin bar with dots, and `shelf` is a tray with dashed cells that hold its child devices. With `images=True`, a device whose template has `image_<face>` gets an `<image>`: with `base_url` its `href` is `base_url + "static/rack-images/" + path`; without it the file is embedded once as a `<symbol>` with a `data:image/webp;base64,` URI, up to `IMAGE_BUDGET = 3 MB` per SVG; blocks past the budget get no image. Paths must match `_IMG_PATH`, contain no `..` and resolve inside `static/rack-images/`. `annotate=<field>` adds an `.rk-annotations` column with `annotation_value` per device. All text is XML-escaped and the result parses with `xml.etree`.

**Known differences** (recorded, not yet reconciled):

1. **Totals: `auto` devices and rounding.** Python `rack_totals` counts every device with `rack.id` equal to the rack, including overlay devices with `auto: true`, and rounds half up (`floor(x × 10 + 0.5) / 10`, so 0.25 → 0.3). JS `rackTotals` (and `rackDevices`, `shelfCells`) leave out `auto` devices and round exact binary ties to even like Python's `round()` (0.25 → 0.2). Persisted docs never hold `auto` devices (§4.4.1), so the counts only differ for overlay-merged docs; the rounding differs on exact ties.
2. **Item label.** Python `rack_items` returns `label: ''` for an unlabeled item (with `type_label` beside it); JS `rackItems` fills `label` with the type label.
3. **Item colour.** The schema checks only that an item `color` is a string; readers fall back to the type colour when it is not `#rrggbb`.
4. **Fit checks are JS only.** `fits` and `itemFits` exist only in `rack-core.js`; `racks.py` has no `fits`/`item_fits`, so the six `fits` cases of the contract fixture skip in `tests/test_rack_contract.py` and run only in `tests/js/rack-contract.test.mjs`. Python checks collisions after the fact (`collisions`, `validate_racks`).
5. **Moving an item to another rack gives it a new id.** Item ids are unique only within a rack, so the elevation moves an item across racks (a drag, the block menu, or `[` / `]`) as `delItemOps` in the old rack plus `addItemOps` in the new one: the item gets the smallest free `ri-<n>` there, so anything holding its old id (a URL, a note) no longer finds it. The devices on a moved shelf follow it: each gets a merge to the new rack and shelf id, keeping its `slot`. A device keeps its id when it moves.
6. **Forced placements persist collisions.** Holding Alt/Option while dropping (or with ↑/↓) places a device or item on an occupied RU (`placeOps` / `moveItemOps` with `force`). The commit label ends in `(collision)`, a warning toast appears, and the overlap is stored as data: `validate_racks` reports `rack_overlap` and the elevation draws the blocks `rk-collide` until someone moves one. A force never places a block out of range or onto a taken shelf cell. An external drop (§6.7.1) passes `force: true` to `onExternalDrop`, and the landing carries it into the same ops.

### 4.5 Equipment template format (library, `doc.templates`, `<data>/library/*.json`)

```json
{
  "id": "yamaha-rio3224-d2",
  "manufacturer": "Yamaha",
  "model": "Rio3224-D2",
  "name": "Rio3224-D2",
  "kind": "stage_io",
  "discipline": "audio",
  "brand": "yamaha",
  "ru": 5, "width": "full", "depth_mm": 368, "power_w": 120, "weight_kg": 13.5,
  "cost": null, "currency": "USD",
  "dante": true,
  "routing": "indexed",
  "dmx_footprint": null,
  "ports": [
    {"group": "Analog In", "dir": "in", "medium": "analog", "connector": "XLR3F", "count": 32},
    {"group": "Analog Out", "dir": "out", "medium": "analog", "connector": "XLR3M", "count": 16},
    {"group": "AES Out", "dir": "out", "medium": "aes3", "connector": "XLR3M", "names": ["1/2", "3/4", "5/6", "7/8"], "channels": 2},
    {"group": "Dante", "dir": "io", "medium": "dante", "connector": "etherCON", "names": ["Primary", "Secondary"], "channels": 32}
  ],
  "dante_channels": {"tx": 32, "rx": 24},
  "checks": [
    {"id": "rio.ha-gain", "symptoms": ["no_audio", "noise"], "when": {"port_dir": "in"}, "text": "On the console, check the {device} HA gain and +48V for **{port}**."}
  ],
  "tags": ["stagebox", "dante"],
  "source_url": "https://usa.yamaha.com/products/proaudio/interfaces/r_series_adda_2/specs.html",
  "notes": ""
}
```

| Field | Req | Notes |
| --- | --- | --- |
| `id` | yes | `^[a-z0-9][a-z0-9-]{1,79}$`, convention `<manufacturer-slug>-<model-slug>` |
| `manufacturer`, `model`, `kind` | yes | |
| `name` | no | default `model` |
| `discipline`, `brand`, `ru`, `width` (`full|half`), `depth_mm`, `power_w`, `weight_kg`, `cost`, `currency`, `dante`, `routing`, `dmx_footprint`, `dante_channels`, `checks`, `tags`, `source_url`, `notes` | no |`source_url`, when present, is an `http(s)` URL of at most 500 characters |
| `full_depth` | no | bool (rack depth; the Rackula importer maps it to `rack.depth`) |
| `airflow` | no | str, NetBox values `front-to-rear` \| `rear-to-front` \| `left-to-right` \| `right-to-left` \| `side-to-rear` \| `passive` \| `mixed` |
| `rack_category` | no | str, Rackula category `server` \| `network` \| `firewall` \| `patch-panel` \| `power` \| `storage` \| `kvm` \| `av-media` \| `cooling` \| `shelf` \| `blank` \| `cable-management` \| `chassis` \| `other` (block colour, §4.4.7) |
| `image_front`, `image_rear` | no | str, a path relative to `fathom/static/rack-images/`, e.g. `apc/apc-smt1500rmi2uc.front.webp`; `validate_template` rejects `\`, `:`, control characters, more than 200 characters, and empty, `.` or `..` segments (the rack SVG reads these files from disk) |
| `part_number` | no | str; matched by the library search `q` |
| `category`, `specs` | no | shelf asset category (`asset_types.CATEGORY_IDS`) and its typed specs; `specs` must already be clean for the category (`asset_types.clean_specs` of `category`, else the kind's category), so the shelf form can take them over (FR-LIB-11) |
| `ai_suggested` | no | provenance of a model looked up with the language model (FR-LIB-11): `{provider (≤ 40), model (≤ 200), host (≤ 260), at (YYYY-MM-DD, ≤ 20), by (≤ 120)}`, strings only, no other keys; listings and summaries carry it (and `category`) so pickers can mark the model *AI-suggested, verify* |
| `ports` | yes | groups for §4.4.3 (non-v1 mode) |

`library.instantiate(template, device_id=..., name=None, room="", count=None)` returns a device dict: `id, name (name or template.name), kind, discipline (only if ≠ kind default), manufacturer, model, brand, template: <id>, room, ports: expand_port_groups(template.ports)`, `dante: true` if template.dante, `dmx: {"footprint": dmx_footprint}` if set, `rack: {"height": ru}` is **not** set until racked (the UI reads `ru` from the template when racking).

#### 4.5.1 Tiers and the Rackula catalog (`fathom/library/__init__.py`)

Tiers, later wins on the same id: **catalog** < presets (`source: "preset"`) < built-in (`builtin`) < extension dirs (`extension`) < global custom (`custom`) < project (`project`). The catalog is read-only and opt-in:

- `CATALOG_PATH = fathom/library/rackula/catalog.json` = `{"source", "license": "MIT (Rackula) / CC0 (NetBox devicetype-library data)", "commit", "generated", "count", "templates": [...]}`, generated by `tools/rackula_catalog.py --src <Rackula checkout>` from Rackula commit `9c7af6dd28209a776aebdb92080bcf2916cd29e6` (sorted by manufacturer then model, one template per line). It is loaded once and re-read when its mtime or size changes; a missing, unreadable or > 32 MB file gives an empty tier. Only entries that pass `validate_template` load, each stamped `source: "catalog"`.
- **Generator** (`tools/rackula_catalog.py`, stdlib only; `--src` default `/tmp/rackula`, `--out`, `--images`, `--date` for a fixed `generated`; it warns when the checkout is not at the pinned commit and prints the counts per kind, the skips and the image size). It reads Rackula's brand packs and starter library (TypeScript object literals) and `bundledImages.ts`. Per device type, in source order:
  - Skip: a slug already seen, the categories `blank`, `shelf` and `cable-management`, and sub-U or fractional `u_height`.
  - `id` = the sanitized slug. A built-in or preset id becomes `<id[:77]>-rk`, and an invalid or repeated id is skipped.
  - `name` = `model`; starter-library models that occur more than once get ` (<n>U)`.
  - `part_number`, `kind` = `kind_for(category, model)` (model keyword rules first, then the category map), and `ru`. `slot_width: 1` gives `width: "half"`. `full_depth` = `is_full_depth` is not `false`. `airflow` only when it is a NetBox value.
  - `weight_kg` converts `lb`/`lbs` ×0.4536, `g` ×0.001 and `oz` ×0.02835, rounded to 0.1.
  - `rack_category` = the Rackula category, and `tags: ["rackula"]`.
  - `ports` come from the interfaces: consecutive entries of one type, direction and base name form one group, with `count` (+ `start`) when the numbers run on, else `names`.
  - `image_front` / `image_rear` are set only for the vendor folders in `IMAGE_VENDORS` (the folders listed below, plus `tp-link`, which is allowed but contributes no files), copied to `<folder>/<file>.webp` (`_generic` → `generic`).
  - Every entry must have a kind in `vocab.KINDS` and pass `validate_template`, and the images must total ≤ 4.5 MB (`IMAGE_BUDGET`); otherwise the run fails.
  The output is deterministic for a fixed `--date` (tested when `/tmp/rackula` exists). Stale image files are removed.
- Contents (generated 2026-10-28): 711 templates with integer `ru ≥ 1` (Rackula's `blank`, `shelf` and `cable-management` categories are skipped; they are rack items in Fathom). Kinds: switch 224, computer 222, network 138, power 97, patch_panel 9, video_switcher 8, other 6, amp 5, processor 1, encoder 1. Ids follow §4.5 and get `-rk` when they would collide with a built-in or preset id; `tags: ["rackula"]`; weights converted to kg. A model matching `patch panel` / `keystone` is `patch_panel` whatever its Rackula category.
- Images: 260 WebP files (1.4 MB) under `fathom/static/rack-images/<vendor>/` (ac-infinity, apc, apple, cisco, dell, eaton, generic, lenovo, mikrotik, netgear, qnap, supermicro, synology, ubiquiti); 155 templates have a front image and 105 a rear image. Rackula's `_generic` folder ships as `generic/` because every `/static/` path segment must start with a letter or digit. Budget ≤ 4.5 MB. Origin and licence: `fathom/static/rack-images/README.md` and `THIRD_PARTY_NOTICES.md` (Rackula MIT; NetBox devicetype-library CC0; device images from vastoholic/draw-io; Dracula palette MIT for the category colours).
- `load_library()`, the default `list_templates()` and `library.suggest` do **not** see the catalog. `get_template(id, doc)` falls back to it last, so a device with `template: <catalog id>` resolves its `ru`, weight, power and images. `catalog_templates(refresh=False)` → the list in file order.
- `list_templates(q="", discipline="", kind="", doc=None, source=None, ids=None, rack=False)`: `source` `None` = every tier but the catalog; `"catalog"` = the catalog only; `"all"` = every tier (higher tiers shadow the same id); any other value (`builtin`, `extension`, `custom`, `project`, `preset`) keeps that source. `ids` (list or comma string) returns exactly those templates, in the given order (unsorted), unknown ids skipped, from every tier (only the catalog with `source="catalog"`). `rack` keeps `ru ≥ 1`. `q` also matches `part_number`.
- `summarize(t)` adds `full_depth`, `airflow`, `rack_category`, `image_front`, `image_rear`, `part_number`, `weight_kg`, `power_w`, `width`, `depth_mm` when present.
- Global custom ids are checked against `_builtin_ids()` (built-in, extension and preset ids) for the 409 override rule; the catalog is **not** in that set, so a custom template may shadow a catalog id without `override`.

#### 4.5.2 Models looked up with the language model (`fathom/model_lookup.py`, FR-LIB-11)

`model_lookup.normalize(payload, manufacturer, model, taken)` turns the `propose_model` tool arguments into a template that passes `validate_template`: the typed manufacturer and model win over the reply; `id` = slug of `"<manufacturer> <model>"` (lowercase, runs of anything but `a-z0-9` → `-`, at most 72 characters, `model` when empty), then `-2`, `-3`… while the id is taken by the library or the catalog (`template_id`, mirrored by `model-lookup-core.slugId`; fixture `tests/fixtures/model_lookup_contract.json`); `kind` from `vocab.KINDS` else `other`; `category` from `asset_types.CATEGORY_IDS` else the kind's category; `specs` through `asset_types.clean_specs` (units stripped from int / number specs; bad keys dropped with a warning); at most 40 port groups (`dir` aliases → `in|out|io`, unclear → `io`; `medium` from `vocab.MEDIA` or an alias, else `other`; `count` 1–512, `channels` 1–1024; duplicate names numbered); `ru` 1–60, `width` `full|half`, `depth_mm` ≤ 3000, `weight_kg` ≤ 2000, `power_w` ≤ 100000, `dmx_footprint` 1–512, `part_number`, `source_url` (`http(s)` only, never fetched), `notes` ≤ 1000; `image_front` / `image_rear` and every other key are dropped; `tags` = `["ai-suggested"]`. A reply with `recognised: false` keeps only the typed names (no ports) and says so. Every fix is returned as a warning sentence. `prepare_save(raw, by)` keeps only template keys, removes image paths, stamps `ai_suggested.by` (the signed-in user) and `at` (today unless given), puts `ai-suggested` first in `tags`, and refuses an invalid template (422 `invalid`, `details.problems`) or a taken id (409 `exists`, `details.suggested_id`; built-in and catalog ids are never shadowed from here).

### 4.6 Migration v1 → v2 (`schema.migrate`)

#### 4.6.1 Detection (`schema.doc_version(d)`)

`2` if `d.get("fathom") == 2`; `1` if `d.get("fathom") == 1` or `"signalflow" in d` or (no `fathom` key and any of `nodes`, `links`, `groups`, `columns` present); `0` for an empty dict (treated as v1 blank). Version > 2 → `SchemaError("project written by a newer Fathom (schema N)")`. `schema.load_any(d) -> doc` migrates v0/v1, normalizes v2.

#### 4.6.2 Root mapping

| v1 | v2 |
| --- | --- |
| `meta` | `meta` (verbatim) |
| `spine`, `columns`, `groups` (non-auto), `options` | `rooms[0].flow.spine/columns/groups/options` |
| `media` | `media` |
| — | `venues = [{"id": "main", "name": meta.org or "Main venue"}]` |
| — | `rooms = [{"id": "main", "venue": "main", "name": "Main room", "code": "MAIN", "kind": "other", "flow": {…}}]` |
| — | `systems = [{"id": "main-audio", "room": "main", "discipline": "audio", "name": meta.system or "Audio system"}]` |
| — | `settings = {"default_room": "main", "units": "metric", "cable_tag_pattern": "{D}-{n:03}", "currency": "USD", "autosave": true}` |
| `imports[i]` | `imports[i] = {"id": "imp-%04d" % (i+1), "kind", "path", "label", "device": node (if any), "room": "main"}` |

#### 4.6.3 Nodes → devices / extra cards

Process v1 `nodes` in order with `seq = position`:

- **Id remap:** if a node id fails the §4.2 regex, new id = `slug(id)` deduped; the old id is appended to `aliases`; every reference (links, imports `node`, `ref`) is remapped.
- Node **without** `ref` → device: `id, name = label, kind, room = "main", system = "main-audio"` (no `status` key: default installed), display fields `sub, lines, brand, count, suffix, icon, note, aliases, dante, dante_name` copied when present, `flow = {"group", "column", "order", "seq"}` (only non-empty keys, `seq` always), `ports = expand_port_groups(v1 ports, v1=True)` (origin `declared`).
- Node **with** `ref` → `rooms[0].flow.extra_cards[]`: `{id, device: canonical(ref), seq, name = label, sub, lines, kind, brand, group, column, order, dante, count, suffix, icon, note, aliases}`; its declared `ports` (if any) are merged into the canonical device's ports (skip ids already present).

#### 4.6.4 Port text resolution (`from_port` / `to_port`)

`parse_port_text(text)` (after `strip()`):

1. `^(?P<prefix>.*?)\s*(?P<a>\d+)\s*[-–]\s*(?P<b>\d+)$` with a ≤ b → **range** (prefix, a, b). "in 1-8", "Omni out 1-8", "out 1-11".
2. `^(?P<prefix>.*?)\s*(?P<n>\d+)$` → **index** (prefix, n, n), **unless** the character immediately before the number is one of `/ . : &` (then opaque). "line out 1", "in 5".
3. otherwise → **opaque** (text). "AES out 1/2", "AES50 A", "OH L/R, ride, perc, TB", "line in L/R ×4", "kit mics" (no digits).

`norm(s)` = `fathom.model.norm_name(s)`. Generic prefixes = `{"", "in", "input", "inputs", "out", "output", "outputs", "ch", "channel"}` (compared after `norm`).

`resolve(device, text, side, medium, count) -> [port_id]` where side is `out` (from) or `in` (to), and a bidirectional link uses `io`:

```
if not text: return []
p = parse_port_text(text)
if p is range/index:
    groups = numbered port groups of device (ports sharing `group`, dir compatible with side:
             out-side accepts out/io, in-side accepts in/io), in device port order
    g = first group where norm(p.prefix) in GENERIC
          or norm(p.prefix) is a substring of norm(group) or norm(group) is a substring of norm(p.prefix)
    if g and p.b <= len(g): return ids of g[p.a-1 : p.b]
    if g is None and device has no numbered group compatible with side:
        name = p.prefix.strip(); if norm(name) in GENERIC: name = "Out" if side == "out" else "In"   # "io" → "I/O"
        g = generate numbered group `name`, size p.b, dir side, medium, origin "link"   # ids slug(name)-1..b
        return ids of g[p.a-1 : p.b]
# opaque, or unresolved range/index
existing = port of device whose norm(name) == norm(text)
if existing: return [existing.id]
if "," not in text and "&" not in text:                 # trailing-token match, e.g. "AES out 1/2" -> "AES/EBU out 1/2"
    tok = last whitespace-separated token of text
    cands = ports with dir compatible with side, medium == link medium, last token of name == tok
    if len(cands) == 1: return [cands[0].id]
create single port: id = slug(text) (dedupe), name = text, dir side, medium, channels = max(1, count), origin "link"
return [that id]
```

A "numbered group" = a `group` value shared by ≥ 2 ports of the device (whatever their naming). If a generated numbered group already exists (from an earlier link) and the needed range exceeds it, extend it to `p.b` ports (keeping ids `slug(name)-<n>`).

**Empty-text side with a K-port other side:** when one side's text is empty and the other resolves to K > 1 ports, the empty side allocates the next K **uncabled** ports of its generated group `"Out"` (from side) / `"In"` (to side), creating/extending that group as needed (origin `link`). This makes RRC `crowd → rio3224 (6)` and `crowd → rio1608 (4)` produce `crowd:out-1…out-6` and `out-7…out-10`.

**Opaque side with a K-port other side (K > 1):** instead of a single port, generate K ports on the opaque side in a group named `text`: if splitting `text` on `,` gives exactly K non-empty parts, the ports are named by the parts (ids `slug(part)`, deduped with `-b`, `-c`…; e.g. "DI, amp mic" → ports `di` "DI" and `amp-mic` "amp mic"); otherwise named `"<text> <i>"` (ids `slug(text)-<i>`).

#### 4.6.5 Links → cables / bundles

For each v1 link in order (`seq` = position), with endpoints remapped to canonical devices (`from_card`/`to_card` recorded when an endpoint was a `ref` card):

- F = resolved from-ports, T = resolved to-ports (after the empty/opaque rules above).
- If `len(F) == len(T) > 1`: create bundle `b-%04d` (`kind: "link"`, `medium`, `label`, `count`, `from_text`, `to_text`, `signal`, `note`, `bidirectional`, `flow: {seq, from_card?, to_card?}`) and `len(F)` cables `c-%04d` pairing F[i]→T[i] with `bundle`, `medium`, `bidirectional`, `flow.seq = seq`.
- Else: one cable `c-%04d` from F[0] (or device-level if F empty) to T[0] (or device-level), with `medium, label, count, from_text, to_text, signal, note, bidirectional, flow {seq, from_card?, to_card?}`.
- Cable/bundle numbering is global and sequential in link order starting at 1.
- `auto` links are never migrated (they are not in v1 files).

#### 4.6.6 Flow adapter (`schema.flow_project(doc, room_id=None) -> Project`)

`room_id` defaults to `settings.default_room`. Produces a v1 `Project` (dataclasses) such that existing `merge.apply_imports`, `layout.compute_layout`, `render_html`, `render_svg`, `patch.build_patch_sheet`, `trace.*` work unchanged:

1. `meta` = `Meta(**doc.meta)` overridden by `room.flow.title/intro/footnote` when set; `meta.system` = `room.flow.system` or (`doc.meta.system` if room is the default room else `room.name`).
2. `columns`, `groups`, `options`, `spine_label`, `spine_show` from `room.flow` (v1 defaults when absent); `media_overrides = doc.media`.
3. Nodes: devices with `room == room_id`, `flow.show != false`, passing the state filter; plus `room.flow.extra_cards` (as nodes with `ref = device`). Sorted by `seq` (missing seq → `1_000_000 + index` in their list, devices before extra cards). Node fields: `id, label = name, sub, lines, kind, brand, group = flow.group, column = flow.column, dante, dante_name, aliases, count, suffix, order = flow.order, icon, note, ref`; `ports` = v1-style groups rebuilt from ports with `origin == "declared"` (group by `group`; `count` = number of ports, or `channels` for a single network-media port; `labels` when the group was built from labels). Devices with `auto` (overlay) are not included — imports re-create them via `apply_imports`.
4. External devices: for each cable with exactly one endpoint device in the room, the other device becomes an auto node (`auto=True`) in auto group `ext-left` / `ext-right` (side by kind) labelled "Other rooms", `sub` = "in <room name>".
5. Links: one per bundle and one per unbundled cable touching a node of this room, ordered by `flow.seq` (entities without `seq` after all with, in list order): `source = flow.from_card or from.device`, `target = flow.to_card or to.device`, `medium`, `label`, `note`, `bidirectional`, `signal`. For **migrated** entities (those having `flow.seq`) `count`, `from_port`, `to_port` are taken verbatim from `count`, `from_text`, `to_text` (absent → `None`/`""`), which preserves v1 exactly. For v2-native entities: bundle `count` = number of member cables, cable `count` = `channels` if > 1 else `None`; `from_port`/`to_port` = `from_text`/`to_text` if set, else the endpoint port's name (bundles: `""`).
6. `imports` = `ImportSpec(kind, path, node=device, label)` for imports whose `room` is this room.

#### 4.6.7 v1-expressibility (`schema.is_v1_expressible(doc) -> bool`)

True iff: ≤ 1 venue and ≤ 1 room; no `racks`, `networks`, `floorplans`, `attachments`, `templates`, `locations`; ≤ 1 system; every device has no `inventory`, `rack`, `interfaces`, `dmx`, `template`, `routing`, `patch`, `tags`, `weight_kg`, `power_w`, `status` other than `installed`; every port has `origin ∈ {declared, link}` and no `label`/`note`; no cable has `tag`, `type`, `length_m`, `color`, `status`; no bundle has `tag`, `type`, `length_m`. `schema.to_v1(doc) -> dict` = `flow_project(doc).to_dict()` (with declared ports) for such docs.

#### 4.6.8 Identity invariant (tested, FR-MIG-03)

For every v1 dict `d` among RRC, `blank_project_dict()`, and T1's extra fixtures: let `p1 = project_from_dict(d)` and `p2 = flow_project(migrate(d))`; after `apply_imports` on both (same project dir), `strip_ports(p1.to_dict()) == strip_ports(p2.to_dict())`, and `compute_layout` boxes (rounded to 0.01) are identical for every card id. Appendix G shows the RRC excerpt.

### 4.7 Validation (`schema.validate_doc(doc) -> [Problem]`)

`Problem = {"level": "error"|"warning", "code": str, "ref": "<coll>/<id>" | "meta" | "", "path": "devices/rio3224/ports/3/dir", "message": str}`. **Errors block writes** (HTTP 422); warnings are returned with successful writes and shown in the UI.

| Code | Level | Condition |
| --- | --- | --- |
| `bad_type` | error | wrong JSON type for a known field (e.g. `ports` not a list) |
| `missing_field` | error | required field absent/empty |
| `bad_id` | error | id fails §4.2 regex |
| `duplicate_id` | error | duplicate id in a collection (devices and extra cards share one id space) |
| `duplicate_port` | error | duplicate port id in a device |
| `dangling_ref` | error | cable endpoint device, bundle, room.venue, system.room, extra_card.device, marker.device, floorplan.room, attachment.device, import.device that does not exist |
| `dangling_port` | warning | cable endpoint port id not on the device (kept; drawn device-level) |
| `bad_enum` | error | `dir`, `status`, `numbering`, `face`, `side`, `depth`, `units` outside its enum; rack `width_in` / `form_factor`; rack item `type` / `face` / `depth` |
| `bad_type` (racks) | error | rack `start_u` not an int ≥ 0; rack `weight_kg` / `max_load_kg` / `power_limit_w` not a number ≥ 0; `row` not a string; `items` not a list or an item not an object; item `id` not a string; item `u` / `height` not an int ≥ 1, `slots` not an int 1–4, `weight_kg` not a number ≥ 0, `label` / `color` / `notes` not strings; device `weight_kg` / `power_w` not a number ≥ 0; device `rack.slot` not an int ≥ 0; `rack.shelf` / `color` / `image_front` / `image_rear` not strings. An **out-of-range** integer (`start_u: -1`, `slots: 5`, `u: 0`) also reports `bad_type`, not `bad_enum` |
| `missing_field` (racks) / `duplicate_id` (racks) | error | rack item without `id`, `type` or `u` / an item id repeated within one rack (path `racks/<rack>/items/<index>/<field>`) |
| `bad_type` (LED wall) | error | `led_wall` not an object; `columns` / `rows` not an int 1–200; `panel` missing or not an object, `px_w` / `px_h` missing or not an int 1–4096, other panel numbers not > 0 (or over their cap), `model` / `manufacturer` not strings; `canvas` values not ints in range (path `devices/<id>/led_wall/…`) |
| `led_wall_count_mismatch` | warning | a device's `count` (absent = 1) is not `led_wall.columns × rows` (path `devices/<id>/count`) |
| `unknown_kind` / `unknown_medium` / `unknown_discipline` | warning | not in vocab (kept) |
| `bad_direction` | warning | cable from an `in` port or to an `out` port |
| `medium_mismatch` / `medium_incompatible` | warning | §4.4.4 |
| `port_overuse` | warning | §4.4.4 |
| `tag_duplicate` | warning | two cables (or bundles) with the same tag |
| `rack_unknown` / `rack_out_of_range` / `rack_overlap` | warning | §3.9 (computed by `racks.validate_racks`, called from `validate_doc`); range and overlap cover items too: an item problem has ref `racks/<rack>` and path `racks/<rack>/items/<index>`, a device–item overlap is reported on the device |
| `rack_shelf_unknown` / `rack_slot_out_of_range` / `rack_shelf_overlap` | warning | a device's `rack.shelf` is not a shelf item of that rack / its `slot` is outside `0…slots−1` / two devices on one cell (ref `devices/<id>`, path `devices/<id>/rack`) |
| `rack_overweight` / `rack_over_power` | warning | totals `weight_kg > max_load_kg` / `power_w > power_limit_w` (§4.4.7; ref `racks/<rack>`, path `racks/<rack>/max_load_kg` / `…/power_limit_w`) |
| `bad_ip` / `bad_subnet` / `bad_mac` / `ip_duplicate` / `ip_outside_subnet` / `vlan_mismatch` | warning | §3.11 (helpers in `network.py`, called from `validate_doc`) |
| `dmx_range` / `dmx_overlap` / `dmx_overflow` | warning | §3.12 (helpers in `dmx.py`) |
| `bad_date` | warning | inventory dates not `YYYY-MM-DD` |
| `marker_out_of_bounds` | warning | marker x/y outside [0, 1] |
| `path_bad_points` | error / warning | `floorplan.paths[].points` not ≥ 2 `[x, y]` pairs (error); a point outside [0, 1] (warning) — §4.3.11 |
| `annotation_bad_points` | error | a `draw` annotation whose `points` is not ≥ 2 `[x, y]` number pairs, or a `polygon` with fewer than 3 — §4.3.11 |
| `annotation_out_of_bounds` | warning | an annotation's `x`/`y` or a drawing point outside [0, 1] — §4.3.11 |
| `route_dangling_path` / `route_wrong_plan` | warning | `cable.route.via` names no path on the plan / `route.plan` is not a floor plan (the run falls back to a straight line) — §4.3.10 |

`validate_doc` must import the W2/W6 helpers lazily and skip a check (no exception) if a helper module fails to import, so W1 can ship first.

### 4.8 Cable tag pattern grammar

A pattern is literal text with tokens `{name}` or `{name:fmt}`:

| Token | Value |
| --- | --- |
| `{D}` | discipline letter of the cable's medium (A audio, V video, L lighting, N network, C control, P power, X other) |
| `{disc}` | discipline key (`audio`) ; `{DISC}` uppercase |
| `{M}` | `MEDIA[medium].short` uppercase (e.g. `XLR`, `SDI`, `DMX`, `CAT`) |
| `{room}` | room code of the from-device's room (`MAIN`; `X` if none) |
| `{from}` / `{to}` | device `code` of the endpoints |
| `{n}` | sequence number; `{n:03}` zero-pads to 3 digits (`:0W` = width W) |

Algorithm `cables.assign_tags_ops(doc, scope="missing", pattern=None)`: iterate cables in list order; skip cables with a tag when `scope == "missing"`; render the pattern with `{n}` replaced by a placeholder to get the **prefix key**; next n for that key = 1 + max n already used by any existing tag matching the same rendered pattern (regex built from the pattern with `\d+` for `{n}`), counting tags assigned earlier in this run; emit `{"op":"merge","coll":"cables","id":id,"value":{"tag":tag}}`. With `scope == "all"`, existing tags are ignored when computing maxima (full renumber). Bundles get tags with the same rules (P1) using their medium.

### 4.9 Change ops (shared Python/JS contract)

All writes are expressed as ops (PUT computes them by diff). One op per line below (each line is a JSON object; a request carries them in an array):

```json
{"op": "put",   "coll": "devices", "id": "rio3224", "value": {"id": "rio3224", "name": "Rio3224", "kind": "stage_io", "ports": []}}
{"op": "merge", "coll": "devices", "id": "rio3224", "value": {"name": "Rio 1", "patch": {"x": 10, "y": 20}, "note": null}}
{"op": "del",   "coll": "cables",  "id": "c-0012"}
{"op": "root",  "key": "settings", "value": {"units": "imperial"}}
```

| Op | Semantics |
| --- | --- |
| `put` | create or replace the entity with that id; new entities are appended to the end of the collection; replacing keeps the position. `value.id` must equal `id`. |
| `merge` | RFC 7396 JSON Merge Patch applied to the existing entity: objects merge recursively, `null` deletes a key, arrays replace wholesale. Merging into a missing entity is an error `missing_entity` (409 conflict class). |
| `del` | remove the entity; deleting a missing entity is a no-op (idempotent). |
| `root` | RFC 7396 merge into `meta`, `settings` or `media`. |
| `move` (P1) | `{"op":"move","coll":"devices","id":…,"before":<id or null>}` reorder in collection. |

- **Touched refs** of an op: `<coll>/<id>` (or the root key). A batch's touched set is the union.
- **Inverse** (for undo): for `put`/`merge`/`del` capture the entity before (`put` of the old entity, or `del` if it did not exist); for `root` the old root object (`root` with a full-replacement flag `{"op":"root","key":…,"value":…,"replace":true}`).
- `schema.apply_ops(doc, ops) -> (new_doc, touched)` (pure; deep-copies only touched entities), `schema.invert_ops(doc, ops) -> ops`, `schema.merge_patch(target, patch) -> value`, `schema.diff_docs(a, b) -> ops` (per collection: `del` for ids missing in b, `put` for new or changed entities (compared by canonical JSON), `root` with `replace:true` for changed root objects; collection order changes → `move` ops P1, else ignored).
- JS `model-core` implements the same four functions with the same semantics (`applyOps`, `invertOps`, `mergePatch`, `diffDocs`); shared vectors `tests/fixtures/ops-vectors.json` (T1 creates, T2 reads): `[{"doc": …, "ops": […], "expected": …, "touched": […]}]`, ≥ 10 cases.

### 4.10 Storage layout, revisions, history

```text
$FATHOM_DATA/
  users.json                       users (W1 users.py)
  secret.key                       32-byte hex, mode 0600
  library/<template-id>.json       global custom templates
  projects/<name>/
    project.json                   v2 doc (with "revision": N)
    project.v1.json                original v1 file, written once on first v2 save
    .lock                          lock file (POSIX flock / Windows msvcrt)
    exports/<kind>/...             import files (unchanged from v0.2)
    files/<att-id>/<safe-name>     attachments (photos, documents, plan sources and renders)
    files/<att-id>/cache/<sha1>.svg  derived renders (layer-hidden variants); deletable
    history/index.jsonl            one JSON line per revision (append-only)
    history/ops/<rev:06d>.json     ops that produced <rev> from <rev-1>
    history/snap/<rev:06d>.json    full normalized doc at <rev> (rev 1 and every 25th)
    shares.json                    share-link tokens (P1)
    shares-revoked.json            {at, by, shares}: links Make signed-in only revoked, kept for Undo (FR-GAL-04)
    folder.json                    {folder, at, by}: the gallery folder this project is filed in (FR-GAL-02)
    access.json                    {members_only: true, at, by}: Members only is on (FR-ACC-01); absent = off
  gallery.json                     {"folders": [{id, name, created, by}]}: gallery folder definitions (FR-GAL-01)
  builds/<name>/<stamp>_<slug>/... build runs (layout §5.9)
  trash/<name>/                    a deleted project: the whole projects/<name>/ folder moved here (FR-INV-07)
  trash/<name>/.trashed            {"at": ISO-8601 UTC, "by": username or "", "name": original project name}
  trash/<name>/.builds/...         its builds/<name>/ runs, moved along
  inventory/shelf.json             the equipment shelf (§4.14), shared by every project
  inventory/.lock                  its writer lock
```

Trash rules: `DELETE /api/v2/projects/<n>` (and `project.delete_project` / `trash_project`) moves the folder with `shutil.move` under the project lock; when `trash/<name>` already exists the new entry is `trash/<name>-<YYYYmmddHHMMSS>` and `.trashed.name` keeps the original name. `project.list_trashed()` returns `[{name, trashed_at, trashed_by, dir, rooms, devices}]` (`dir` is the trash entry used by the restore / purge routes; counts read from the stored project file, 0 when unreadable) and first purges entries older than 30 days (`purge_expired`, also `fathom trash purge --expired`). `restore_project(dir)` moves the folder and builds back and raises `ProjectExists` when a live project has that name; `purge_project(dir)` deletes the entry. Trashed projects are not under `projects/`, so `list_projects`, `GET /api/v2/projects`, search and `find_by_short_code` never see them.

`history/index.jsonl` line: `{"revision": 18, "time": "2026-10-20T21:14:03Z", "author": "priya", "summary": "Moved 3 devices", "source": "changes", "touched": ["devices/foh", "devices/mon"], "ops": 3, "snapshot": false}`.

Revision rules:
- A project without history (v0.2 or new) gets revision 1 + snapshot on its first write (source `migrate` for a migrated v1 file, else `put`) — before applying the incoming change, so the pre-change state is restorable.
- Each write: under the project lock, load current doc (rev N), check precondition (§5.4), apply ops, `normalize`, `validate_doc` (errors → reject), set `revision = N+1`, append `ops/<N+1>.json`, write snapshot if `(N+1) % 25 == 0`, append index line, atomically replace `project.json`. If any step before the final replace fails, nothing becomes visible (orphan ops files are ignored when `index.jsonl` lacks the line).
- `history.get_revision_doc(dir, rev)` = nearest snapshot ≤ rev + replay ops; if the chain is broken, return 404 `history_missing`.
- `history.touched_since(dir, base_rev) -> set` = union of `touched` of index lines with revision > base_rev.

### 4.11 Overlay (computed, `merge.build_overlay`)

```json
{
  "revision": 17,
  "imports_hash": "9f2c…",
  "devices":    [{"id": "dante-am2-7", "name": "AM2-7", "kind": "iem", "room": "main", "auto": true, "source": "dante", "ports": [{"id": "dante", "name": "Dante", "dir": "io", "medium": "dante", "channels": 2}]}],
  "detail":     {"foh": {"dante": {"name": "FOH-CL5", "tx": 64, "rx": 64}, "console": {"model": "CL5", "inputs_named": 58}}, "foh-pc": {"waves": {"app": "SuperRack SoundGrid", "racks": []}}},
  "routes":     [{"kind": "dante", "from": {"device": "neve1", "port": "dante-tx", "channel": "1 · Kick In", "ch": 1}, "to": {"device": "foh", "port": "dante", "channel": "1 · 01", "ch": 1}, "label": "Kick In", "medium": "dante"}],
  "channels":   {"foh": {"channels": [{"id": "in-12", "kind": "input", "index": 12, "name": "Bass", "source": "yamaha"}], "links": [{"from": {"port": "dante", "ch": 17}, "to": {"channel": "in-12"}, "kind": "input_patch", "source": "yamaha"}]}},
  "channel_labels": {"rio3224": {"dante-primary": {"out": {"6": "Bass 17"}, "in": {"1": "Main L"}}}},
  "port_labels": {"vhub": {"sdi-in-1": "CAM 1"}},
  "interfaces": {"rio3224": [{"id": "dante-primary", "role": "primary", "ip": "192.168.1.21", "protocol": "dante", "source": "dante"}]},
  "dmx":        {"fx-12": {"universe": 1, "address": 101, "footprint": 16, "channel": "12", "source": "eos"}},
  "patch_rows": [],
  "appendix":   {"dante": [], "console": []},
  "notes":      ["dante: added card for unplaced device 'AM2-7'"],
  "suggestions": {"dante-am2-7": [{"template": "focusrite-rednet-am2", "manufacturer": "Focusrite", "model": "RedNet AM2", "name": "RedNet AM2", "kind": "iem", "source": "builtin", "score": 1.0, "level": "high", "evidence": "model \"RedNet AM2\" = RedNet AM2 · manufacturer Focusrite", "kind_matches": true}]}
}
```

- Legacy importers run through `merge.apply_imports` on each room's flow project; results are lifted: auto nodes → overlay devices (kind as inferred, ports: one `dante` io port with `channels = max(tx, rx)` when Dante), `node.detail` → `detail`, Dante subscriptions → `routes` (device-level port = the device's first `dante`-medium port, else omitted; `from.ch` / `to.ch` = the integer TX / RX channel numbers when known), console channel names → `port_labels` on the console's matching Omni ports when they exist.
- `channel_labels[device][port] = {"out": {ch: tx_name}, "in": {ch: rx_name}}` — the Dante channel names of every device in a Dante preset, keyed by its first `dante` port; the UI shows both the Dante name and the console name of a channel.
- `channels[device] = {"channels", "links"}` (§4.3.17) — the console importer's channels and links for the console device the import is attached to, mapped onto that device's ports (`console.console_contribution`: `DANTE n` → the first `dante` io port with `ch: n`; `OMNI n` → the n-th analog Omni in/out port; `SLOTk n` → the k-th slot port with `ch: n`; anything else is kept as a `text` endpoint and listed in `notes`). Nothing is written to the doc: `console.effective_channels` serves the persisted set once the user has applied it (`POST …/channels/apply`, §5.6, or promoting the device copies them) and the overlay set before; on (re-)apply hand-entered (`user` / `csv`) channels and links survive and imported ones are replaced (`pending` compares the two sets regardless of link order).
- New importers contribute directly (`Importer.contribute`, §7.4.2).
- Routes always reference canonical device ids (never extra-card ids).
- Cache key: `(project, revision, imports_hash)` where `imports_hash` = sha1 of `(path, size, mtime_ns)` for every import file.
- `suggestions` (`library.suggest.suggest_for_device`): ranked library models for every overlay device without a `template`, scored from the `manufacturer` / `model` strings the source reported (Dante preset `manufacturer_name` / `model_name`, Device Info, CSV columns) and the device's name / subtitle; `level` is `high` ≥ 0.85, `medium` ≥ 0.60, else `low`. Variants (`Rio1608-D` vs `Rio1608-D2`) never score as exact. Discovery findings carry the same list per entity as `model_suggestions`; one-shot previews return it as `suggestions` keyed by device id.

#### 4.11.1 Merging duplicate devices (`dedupe.py`)

Two entries for one physical box (typically an import-created device and a hand-made one) are merged into a *survivor*; the duplicates disappear. `dedupe.find_duplicates(doc, overlay, device_id, min_score)` scores every pair of persisted + overlay devices (never overlay vs overlay) and `dedupe.merge_plan(doc, survivor, duplicates, choices, overlay)` returns a plan plus the change ops (§4.9) that perform it; both are pure.

- **Field rules.** Scalars (`name`, `kind`, `room`, `manufacturer`, `model`, `dante_name`, `status`, `inventory.*`, …): the survivor's non-empty value wins, blanks are filled from the duplicates in the given order; a differing non-empty value is flagged `conflict` and can be overridden per field (`choices[key] = device_id`). `tags`, `lines`, `aliases` are unioned; `note` / `inventory.notes` are concatenated; `dante` is OR-ed; `rack`, `flow`, `patch`, `dmx` are kept whole from the first device that has them; `routing.mode` comes from the winner, `routing.map` is unioned. Names, Dante names and ids that the merged device no longer carries become `aliases`, so importers that matched a duplicate keep matching the survivor. Unknown extra keys follow the scalar rule.
- **Ports** are unioned by id: same id with compatible `dir`/`medium` → one port (blank `label`/`note`/… filled); same id but incompatible → the duplicate's port is renamed (`_letter_dedupe`) and its cables remapped; new ids are appended. **Interfaces** are unioned by id, then by IP / MAC, blanks filled.
- **References** are re-pointed to the survivor: `cables[].from/to` (with port remap) and `cables[].flow.from_card/to_card`, `rooms[].flow.extra_cards[].device`, `floorplans[].markers[].device` (dropped when the survivor already has a marker on that plan), `attachments[].device`, `imports[].device`, other devices' `interfaces[].switch`. A cable that ends up on the survivor at both ends is kept and reported as a self-loop.
- **Provenance.** The survivor gets `merged_from: [{id, name, source, at, by, fields}]` (duplicates' own entries are carried along). Overlay (`auto`) devices can only be duplicates, are never deleted (they are not persisted) and merely enrich the survivor; the survivor must be a persisted device.
- **Transaction.** The ops are `put devices/<survivor>`, `merge …` for every re-pointed reference, then `del devices/<dup>`; applied together they form one revision (source `merge` via the API, or the client's own undo entry when the app commits them), so a history restore or Cmd/Ctrl+Z undoes the whole merge.
- **Scoring** (noisy-OR of positive signals, then multiplicative penalties; `high` ≥ 0.85, `medium` ≥ 0.65, suggestions below `min_score` 0.5 are dropped): serial 0.97, MAC 0.97, Dante name matching the other's name/alias 0.95, asset tag 0.9, IP 0.9, hostname 0.85, alias ↔ name 0.85, same normalised name 0.8, similar names (token-aware) up to ~0.55, shared model-like name token (`cl5`, `rio3224d`) 0.4, same manufacturer+model 0.3 / model 0.2 / model named in the other's text 0.3–0.45, same rack U 0.6 / same rack 0.15, +0.05 each for same room and kind; ×0.25 for numbered-series names (`Lustr 1`/`Lustr 2`, `Mon L`/`Mon R`) without a hard identifier, ×0.5 differing kinds, ×0.3 differing models, ×0.2 differing serials, ×0.85 differing rooms.

#### 4.11.2 Swapping a device's template (`swap.py`, FR-LIB-09)

`swap.swap_plan(doc, device_id, template, ports=None, *, rename=False)` (pure; `template` is an id resolved with `library.get_template` over every tier, or a template dict) → `{device, template, old_template, same_template, rename, rows, new_ports, unresolved, errors, changes, kept, warnings, counts, applicable, summary, ops}`. `SwapError` codes `not_found`, `template_not_found`, `bad_mapping` (an unknown old port id, or a target that is not a port of the new template).

- **Mapping.** The new ports are `expand_port_groups(template.ports)`. `ports` maps an old port id to a new port id, `keep` or `drop` (`auto` / `""` / missing = automatic); explicit choices claim their targets first. The automatic passes run in order, each new port claimed once: **id** (equal id), **name** (normalised name equal, direction compatible), **group** (equal group slug and `index`), **type** (equal medium and direction; first with the same `index`, then the first free port). The type passes run cabled ports first, then ports with a label, note, patch-table values (`fields`) or reference, then the rest, so a spare port never takes a connected port's match. Direction compatible: a port with a cable starting on it needs `out`/`io`, one ending on it `in`/`io`; uncabled, the directions are equal or one is `io`.
- **Rows** (one per old port, port order): `{port, name, label, note, dir, medium, group, cables: [{id, tag, end, other: {device, device_name, port, port_name}}], scene_cables: [{cable, scene, scene_name, end}], refs: [{kind, text}], choice, action: map|keep|drop|null, to, to_name, match: id|name|group|type|manual|keep|drop|none, status, issues: [{level: error|warn|info, code, text}]}`. `status`: `ok` / `warn` / `error` for a mapped port (worst issue), `kept`, `removed` (dropped with cables), `dropped` (no cables), `unresolved`. Checks per cable on a mapped port: `bad_direction` (error), `medium_mismatch` / `medium_incompatible` against the far-end port when the medium changes (warn, §4.4.4 `carries`), `channels_reduced` (warn), `connector_changed` (info); uncabled: `direction_changed`, `medium_changed` (info); `duplicate_target` (error) when two choices name one port; `lost` (warn) lists the label, note and references a dropped or unresolved port takes with it. Scene-only cables (in a `scenes[]` snapshot other than the live one) count as connections.
- **Applicable** iff no row is `unresolved` or `error`; otherwise `ops` is `[]` (the plan never hands out ops that would delete undecided cables).
- **The device** keeps every field but these: `kind`, `template`, `manufacturer` / `model` / `brand` (from the template; a value that came from the old template and has no new one is removed), `discipline` (as `library.suggest.apply_template_to_device`), `dante` and `dmx.footprint` (set from the template; removed when they came from the old one), `routing` (the template's when the device had none or the old template's; an `explicit` map is kept with its pairs re-pointed and pairs on dropped ports removed, with a warning; another user-set mode is kept), `rack.height` (the new `ru` when it was unset or equal to the old template's `ru`; a new overlap in that rack is a warning), `name` only with `rename`. Ports: the template's ports in order, each carrying the `label` and `note` of the old port mapped onto it, then the kept old ports (`origin: user`; id suffixed `-old` when the template uses it). `kept` lists the preserved identity fields (name, room, status, tags, notes, label code, short code, inventory, interfaces, rack placement when its rack / U / face / side are unchanged, patch and map placement, container, quantity, weight / power overrides, console channels, Dante name, merge history, aliases); `changes` lists `{field, label, from, to}`; the device's own `weight_kg` / `power_w` overrides are kept with a warning.
- **Port data and Knox-parity fields.** A mapped port takes the old port's `label`, `note` and `fields` (patch-table custom column values, §6.6); a dropped or unresolved port that carries any of them gets a `lost` warning naming them. `count` (quantity), `clock`, `network_tier` and `inventory` are kept and listed under *Kept*; the new media (`optocore`, `ultranet`) follow the same medium checks as the rest.
- **References.** Cables on mapped or kept ports are re-pointed (tag, type, length, colour, bundle, route and everything else kept); cables on dropped ports are deleted. This device's `interfaces[].port` follows the mapping (removed for a dropped port); other devices' `interfaces[].switch_port` naming this device follows it (a dropped port leaves its name as text); `channel_links` endpoints follow it (a dropped port becomes `{"text": <port name>}`); every `scenes[]` snapshot gets the same cable remap.
- **Ops**: `put devices/<id>`, `put` / `del` per touched cable, `merge devices/<other>` `{interfaces}` per switch link, `put scenes/<sid>` per touched snapshot. Summary `Swap <name>: <old manufacturer model> → <new manufacturer model>`.

### 4.12 JSON Schema

`schema.JSON_SCHEMA` is a JSON Schema 2020-12 document covering §4.3 (types, required, enums, id patterns; `additionalProperties: true` everywhere for forward compatibility), served at `GET /api/v2/schema.json` and referenced from OpenAPI. `validate_doc` does **not** need a general JSON-Schema engine: it implements the rules of §4.7 directly. T1 checks the fixture and campus-demo against both (`validate_doc`, plus a tiny in-test subset validator for `type/required/enum/pattern/items/properties`). The schema carries the §4.3.7 rack fields, `RackItem` (required `id`, `type`, `u`), device `weight_kg` / `power_w` and the `rack` placement keys `shelf`, `slot`, `color`, `image_front`, `image_rear`.

Annotated example: Appendix B is the normative full example. Minimal valid doc (what `schema.new_doc(org="Hillside")` returns):

```json
{
  "fathom": 2,
  "revision": 0,
  "meta": {"org": "Hillside", "system": "Audio system", "title": "Signal flow, mic to speaker", "intro": "…v1 default…", "footnote": "…v1 default…"},
  "settings": {"default_room": "main", "units": "metric", "cable_tag_pattern": "{D}-{n:03}", "currency": "USD", "autosave": true},
  "venues": [{"id": "main", "name": "Hillside"}],
  "rooms": [{"id": "main", "venue": "main", "name": "Main room", "code": "MAIN", "kind": "auditorium",
             "flow": {"columns": "…DEFAULT_COLUMNS…", "groups": "…blank_project_dict groups…", "spine": {"label": "Dante network", "show": true},
                      "options": {"auto_dante_nodes": true, "auto_sources": true, "dante_counts": false, "appendix": true}}}],
  "systems": [], "locations": [], "racks": [], "networks": [], "devices": [], "cables": [], "bundles": [],
  "floorplans": [], "attachments": [], "templates": [], "imports": []
}
```

`fathom.project.blank_project_dict()` keeps returning the **v1** dict (frozen tests use it); `new_project(..., template="blank")` writes `schema.new_doc(org)` (v2).

### 4.13 Rack templates and rack importers

Rack features adapted from [Rackula](https://github.com/RackulaLives/Rackula) (MIT, commit `9c7af6dd`). Fathom re-implements the behaviour; it copies only the catalog data and images (§4.5.1).

#### 4.13.1 Rack templates (`fathom/rack_templates.py`)

Plain Python data (`TEMPLATES`), in display order:

| id | Name | Units | Width | Form factor |
| --- | --- | --- | --- | --- |
| `church-audio-12u` | Church audio rack · 12U | 12 | 19″ | `cabinet` |
| `road-case-8u` | Wireless road case · 8U | 8 | 19″ | `road_case` |
| `video-stream-16u` | Video & streaming rack · 16U | 16 | 19″ | `cabinet` |
| `network-closet-24u` | Network closet · 24U | 24 | 19″ | `four_post` |
| `desk-10in-6u` | Desk rack · 10in 6U | 6 | 10″ | `open_frame` |

Every device names a library template id from `fathom/presets.py` or `fathom/library/templates/*.json` (tested). `list_templates()` → `[{id, name, description, units, width_in, form_factor}]`; `get_rack_template(id)` (a deep copy, or None); `template_ids(id)` (the library template ids it uses); `apply_ops(doc, template_id, *, name="", room="", location="")` → `{ops: [put racks/<rack> (with its items), put devices/<id> …], rack_id}`, `KeyError` for an unknown template, `RuntimeError` when a library template is missing. The rack id is `rk-<slug of name>` deduped against the doc; devices come from `library.instantiate` with `status: "planned"`, ids deduped, at fixed U/face; item ids are `ri-1, ri-2, …`. **Shelf children** get `height: 1`, the shelf's `u` and `face`, `depth: "full"`, `shelf` + `slot`, and `side` `left` / `right` by slot on a 2-cell shelf (else `full`).

#### 4.13.2 Rackula layouts (`fathom/parsers/rackula.py`)

`preview(doc, payload)` → `{layout: {name, version, format}, racks: [{id, name, units, width_in, form_factor, row, order, devices, items, source}], devices: [{id, name, kind, manufacturer, model, template, rack, u, height, face, shelf, slot, new}], items: [{rack, id, type, u, height, face, depth, label, slots}], warnings: [str], ops}`; `ValueError` on unreadable input. Never writes.

- **Payload** (one of): `text` — a Rackula YAML or JSON layout, the minimal share JSON, or a share link pasted as text; `zip_b64` — a `.Rackula.zip` (a `data:` URL prefix is accepted; `assets/` is ignored; with several layouts one is picked, with a warning); `url` — a count.racku.la share link (`?l=` lz-string URI-encoded, or the older zlib/gzip base64url) or the bare code. Optional `room`: the room id for the new racks and devices (default: the doc's default room, `settings.default_room`, else the first room). The parser itself falls back to that default for an unknown id; the route answers 404 before it gets there (§5.8.3). Limits: 64 KB encoded share, 8 MB decompressed, 16 MB text, 48 MB zip.
- **Positions** are in 1/6 U (`u = position // 6`); legacy whole-U layouts are converted with a warning.
- **Racks**: id `rk-<slug>` deduped (a warning when a rack of that name exists); `units` = height (non-integer → 42 with a warning, clamped to 60); `numbering: top_down` when `desc_units`; `start_u` = `starting_unit`; `width_in` (other than 10/19/21/23 → 19 with a warning); `form_factor` via `FORM_FACTORS` (`2-post` → `two_post`, `4-post` → `four_post`, `4-post-cabinet` → `cabinet`, `wall-mount` → `wall_mount`, `open-frame` → `open_frame`; unknown → `cabinet` with a warning); `depth_mm`; `weight_kg` = `base_weight`; `notes`; `order` = the doc's highest `order` + 1 + position; `row` = the rack group name (or id).
- **Accessories**: placed device types of category `blank`, `cable-management` or `shelf`, or any type with `slots`, become RackItems: a container → `shelf`; `blank` → `vent` when the name says vent, else `blank`; `cable-management` → `brush`, `lacing_bar` or `cable_manager` by name; otherwise `drawer` when the name says drawer, else `shelf`. Shelf `slots` = the cell count, capped at 4 with a warning; `colour_override` → `color`; weight and notes carried.
- **Shelf children** (`container_id` + `slot_id`) → `rack.shelf` + `rack.slot`. An unknown cell takes the first free cell (warning); more children than cells → unracked (warning); two on one cell → warning.
- **Devices**: `kind` = the matched template's kind; else, for `av-media` / `other`, model keywords (ATEM / switcher → `video_switcher`, amp, processor, encoder, …); patch panel / keystone → `patch_panel`; `network` with router / gateway / firewall / UDM in the name → `network`; else `KIND_BY_CATEGORY` (server, storage, kvm, chassis → `computer`; network → `switch`; firewall → `network`; patch-panel → `patch_panel`; power → `power`; av-media → `video`; else `other`). `template` = the device-type slug when `library.get_template(slug)` finds it (any tier, including the catalog). Placement `{id, u, height, face, depth, side}`: face `both` → `front` + full depth; `is_full_depth: false` → half depth; `slot_position` left/right → `side`; `colour_override` → `rack.color`; a device past the top is moved down with a warning. `weight_kg` (unit-converted), `power_w` = Σ `allocated_draw`, `note` = notes. Ports from the device type's interfaces and power ports (origin `user`, the NetBox port table of §4.13.3), else the template's.
- **Reuse**: an unracked doc device with the same normalized name is merged (placement, plus manufacturer/model/template when missing) instead of created, and listed with `new: false`.
- Collisions after import are warnings, not refusals. The ops are validated with `schema.apply_ops` + `validate_doc`; errors are reported as warnings.

#### 4.13.3 NetBox device types (`fathom/parsers/netbox_devicetype.py`)

`to_template(text, warnings=None)` reads one NetBox devicetype-library YAML (≤ 2 MB) into a template that passes `validate_template`; `ValueError` when it is not a device type. Mapping: `manufacturer`, `model` (required); `id` = `slug`, else `<manufacturer>-<model>` slugged, else `netbox-<model>`; `brand` when known; `part_number`; `ru` = ceil(`u_height`), ≤ 60; `full_depth` = `is_full_depth`; `airflow` when in `AIRFLOWS`; `weight_kg` (from `weight` + `weight_unit`); `power_w` = Σ power-port `allocated_draw`; `rack_category` by kind; `notes` from description/comments; `tags: ["netbox"]`. Components (interfaces, console-ports, power-ports, power-outlets, front-ports, rear-ports) become port groups: consecutive ports of one type with consecutive numbers collapse into a numbered group; straight-through rear ports are folded; `module-bays`, `device-bays` and `inventory-items` are noted as not imported. `kind`: power outlets → `power`; AV keywords (ATEM / switcher → `video_switcher`, Videohub → `video_router`, HyperDeck / recorder → `recorder`, amplifier, DSP / processor, encoder / streaming / Web Presenter, receiver → `wireless_rx`); front ports or unpowered rear ports → `patch_panel`; router / gateway / firewall / FortiGate → `network`; ≥ 8 interfaces → `switch`; else `other`. When the result fails validation, the extension keys (`full_depth`, `airflow`, `part_number`, `rack_category`) are dropped and it is retried.

`from_template(t)` writes NetBox YAML for any template; a port whose medium, direction or connector NetBox cannot express carries `description: "fathom: medium=… dir=… connector=…"`, which `to_template` reads back, so template → YAML → template keeps the ports. `port_kind`, `port_groups`, `kind_from_keywords`, `AIRFLOWS` and `SIGNAL_MEDIUM` are shared with the Rackula importer.

`fathom/parsers/mini_yaml.py` (stdlib YAML subset used by both): `loads(text)` reads one document of block mappings and sequences, plain / quoted scalars with escapes, core-schema scalars, `|` / `>` block scalars with indicators, flow collections, comments and `---` / `...`; anchors, aliases, tags, directives, complex keys and multiple documents raise `ValueError("line N: …")`. `dumps(obj)` writes plain block style; `resolve_scalar(text)`.

### 4.14 Equipment shelf store (`fathom/shelf.py`, FR-SHELF)

`$FATHOM_DATA/inventory/shelf.json` = `{"version": 1, "items": [Item], "locations": [Location], "sequences": {prefix: n}}`, written with `project._atomic_write_json` under `shelf.lock()` (`project.project_lock` on `inventory/`). A writer that also changes a project takes the shelf lock **before** the project lock (placement does), never the other way round.

**Item.** `id` (`it-` + 8 lowercase hex, server-assigned), `name` (≤ 120; defaults to "manufacturer model"), `kind` (`vocab.KINDS`, default `other`), `manufacturer`, `model`, `template` (library template id), `serial`, `asset_tag`, `quantity` (1–100000; forced to 1 when `serial` or `asset_tag` is set), `condition` (`vocab.CONDITIONS`), `location` (a shelf location id), `vendor`, `cost` (≥ 0, per unit), `currency` (≤ 8), `purchase_date` (`YYYY-MM-DD`), `notes` (≤ 4000), `fields` (custom fields, the `device.inventory.fields` rules), `archived` (bool), `created` / `updated` (ISO UTC) and `by`. Empty values are dropped. At most 50000 items and 500 locations. Readers share one parsed copy per change (`shelf.snapshot()`, cached on inode, mtime and size); writers parse afresh under the lock.

**Asset fields** (FR-SHELF-09..11). `category` (a non-stock category of the catalog tree, FR-AIM-01; read views always carry the effective category), `specs` (the category's typed fields), `hostname` (≤ 253, letters, digits, hyphens, dots), `macs` (list ≤ 8, normalised), `ip` (IPv4 or IPv6), `lifecycle` (absent = `in_stock`; read views always carry it), `owner` (≤ 120), `po` (≤ 120), `warranty_until` (`YYYY-MM-DD`), `assignment` (`{to, user, since, due, note}`, only through check-out / check-in).

**Register fields** (FR-AIM-08, 09; all optional). `in_service_date`, `eol_date` (`YYYY-MM-DD`), `assigned_person` (a live person `pe-…`, the long-term owner; a check-out is separate), `department` (`dp-…`), `vendor_id` (`vn-…`), `invoice` (≤ 120), `funding_source` (a live `funding_source` picklist value), `replacement_cost` (≥ 0), `depreciation` (`{method: straight_line | none, life_months 1–600}`), `disposal` (`{state: requested | approved | rejected, method, reason, requested_by, requested_at, decided_by, decided_at, note, date}`, only through the disposal routes). A link that no longer resolves (archived person, retired value) may stay as stored but cannot be newly set. Read views add `status` = `checked_out` while `assignment` is set, else the lifecycle.

**Asset tags** (FR-AIM-08). A new single unit (quantity 1) without `asset_tag` gets `<prefix><separator><n>` with the top-level category's prefix and the settings' padding (`AV-00012`), unless `auto_tag: false` or `settings.tags.auto` is off; pools of several stay untagged. `sequences[prefix]` only grows, in the same write, so a tag is never handed out twice (also after archive or purge); a tag typed in a prefix's pattern moves that prefix's sequence past it.

**Events.** `$FATHOM_DATA/inventory/events.jsonl`: one JSON object per line, `{at, item, action, by?, changes?, note?, to?, due?, project?, device?, count?, status?, forced?, restricted?}`, appended (`O_APPEND` + fsync) under `shelf.lock()`; a line that does not parse is skipped on read.

**Location.** `{id, name, parent, kind, temporary, due, notes}` as in project `locations[]`, plus `u_height`, `numbering` and `project_rack` on kind `rack` (FR-AIM-11); `kind` ∈ `site, building, room, storage, rack, case, vehicle, other`; `due` is `YYYY-MM-DD`; `location_path` (`A › B`) is computed on read.

**Placements (computed).** Every project file is scanned (cached on mtime and size); a v2 device with a string `inventory.item` is one placement of `count` units (absent or invalid = 1), `auto` devices are skipped. Live projects are those without `settings.inventory_mode: "draft"`; devices with `status: "retired"` never count. `allocation` on every item = `{quantity, allocated, installed, reserved, available, draft, hidden, conflict, deployments}` (`allocated` = `installed` + `reserved`, hidden projects included as numbers only); `deployments` lists the **visible** placements only (`{project, title, device, name, room, count, status, mode}`), live first.


### 4.15 Inventory catalog store (`fathom/inventory_catalog.py`, `fathom/inventory_store.py`, FR-AIM-01..04)

`$FATHOM_DATA/inventory/catalog.json` = `{"version": 1, "categories": [Node], "picklists": {name: [Value]}, "settings": {…}, "manufacturers": [], "vendors": [], "departments": []}`, written atomically under the inventory lock (`inventory_store.lock()`, the same lock as the shelf). Only changes are stored: a missing file, key or node means the built-in seed (`asset_types.seed_nodes()`, `inventory_catalog.PICKLISTS`, `DEFAULT_SETTINGS`). A stored built-in node replaces its seed node and still receives seed fields it lacks, so new releases add fields without a migration. Reads are cached per process on the file's inode, mtime and size (`inventory_store.read_cached`).

**Node.** `{id (2–32, a–z 0–9 _), label (≤ 60), parent, tracking?, tag_prefix?, default_kind (vocab.KINDS), retired?, fields: [Field]}`. **Field.** `{key (a–z 0–9 _, ≤ 40), label, type, options? (select, multi_select: 1–64 distinct, no commas), unit? (≤ 12), link? (link), retired?}`. Effective values (`asset_types.build_tree`): `top`, `path` (`IT › Server`), `depth`, `tracking`, `tag_prefix`, `retired` (self or an ancestor), `all_fields`; the node's own values as `tracking_own`, `tag_prefix_own`, `retired_own`. Shelf items and library templates validate `category` and `specs` against this tree (`asset_types.clean_specs(category, raw, base, tree)`).

**Value.** `{id (a–z 0–9 _, ≤ 32), label (≤ 60), retired?}`; read views add `system: true`.

**Events.** Catalog writes append to `inventory/events.jsonl` like shelf items, with `entity` and the record id in `item` (`created`, `updated` with `changes`, `deleted`). Lines without `entity` are shelf-item events.

### 4.16 People store (`fathom/people.py`, FR-AIM-07)

`$FATHOM_DATA/inventory/people.json` = `{"people": [{id ("pe-" + 8 hex), name (≤ 120), email?, phone? (≤ 40), department? ("dp-…"), username?, notes? (≤ 2000), archived?, created, updated, by?}]}`, written atomically under the inventory lock; empty values are left out. At most 20 000 people. A department a person belongs to cannot be deleted (409 `in_use`).

The inventory role (FR-AIM-05) is stored on the user in `users.json` as `inventory_role` (absent = the default from the global role); invites carry it too.

### 4.18 Stock (`fathom/stock.py`, FR-AIM-40..45)

`$FATHOM_DATA/inventory/stock.json` = `{"version": 1, "items": [{id ("sk-" + 8 hex), sku, description, manufacturer?, mfr_part_number?, category?, uom, default_location?, reorder? {point?, qty?, locations? {location: {point?, qty?}}}, vendor_id?, last_unit_cost?, lead_time_days?, compatible_models?, notes?, archived?, created, updated, by?}]}`, written atomically under the inventory lock; at most 20 000 items. `$FATHOM_DATA/inventory/stock-ledger.jsonl` holds one transaction per line, appended with `fsync` under the same lock: `{id ("tx-" + 10 hex), at, by?, item, type, qty? | delta (+ counted?), from?, to?, location? (adjust), reason?, ref? {po?, event?}, issued_to? {person?, text?}, unit_cost?, reverses?}`. Stock edits log `created` / `updated` / `purged` events with `entity: "stock"`; movements live only in the ledger. A vendor a live stock item names cannot be deleted.

### 4.17 Inventory files (`fathom/inventory_files.py`, FR-AIM-15)

`$FATHOM_DATA/inventory/files/<att-id>/<safe-name>` holds each file; `$FATHOM_DATA/inventory/files.json` = `{"files": [{id ("att-" + 12 hex), entity (item | person | model | contract | license), owner (the record id or library template id), name, file ("files/<att>/<safe-name>"), mime, size, sha256, kind, at, by?}]}` is the index, written atomically under the inventory lock. A shelf item stores its header photo as `photo` (an `att-…` id of one of its image files). At most 100 000 files.

### 4.19 Labels (`fathom/pdf.py`, `fathom/code128.py`, `fathom/asset_labels.py`, FR-AIM-90, 91)

`pdf.py` writes PDF 1.4 with the base-14 Helvetica and Helvetica-Bold fonts (WinAnsi, widths built in for fitting), zlib-compressed content streams and millimetre coordinates with a top-left origin; it knows rectangles, frames and text. `code128.py` encodes Code 128 (start B, switching to set C for at least four digits at an end or six inside) to module widths. `asset_labels.py` holds the presets (`labels.PRESETS` plus Dymo 30334 57.15×31.75 mm and Brother DK-1201 90.3×29 mm), draws one label onto a PDF page or an SVG (landscape: QR left, text right, barcode under the text; portrait: QR above the text), and resolves scanned codes. Labels are made on request and never stored. `tests/test_asset_labels.py` renders every preset with `pdftoppm` and decodes it with `zbarimg` when both are installed.

### 4.20 Import and export (`fathom/inventory_io.py`, `fathom/xlsx.py`, FR-AIM-82, 83)

Reading reuses `doc_import.read_csv` / `read_xlsx` (with the inventory limits). An upload lives in `<data>/inventory/.imports/<im-id>/` (`upload.<kind>`, `meta.json` with author and time); each inspect first removes uploads older than 24 h. Field tables (`ASSET_FIELDS`, `STOCK_FIELDS`, `LOCATION_FIELDS`, `MODEL_FIELDS`, plus `specs.<key>` for every spec field in the category tree) give key, label, kind, aliases and whether the field is financial (export leaves those out without `financial`; every role that may import has it). `Lookups` turns names into ids (category and location paths like `AV / Audio`, lifecycle and condition synonyms such as *available*, *broken*); an ambiguous name is a problem, never a guess. Rows then go through the API's own validation (`shelf.clean_item`, `stock.clean_item`, `shelf.clean_locations`, `library.validate_template`) under the store locks, so preview and apply agree; apply writes once per entity and logs one event per changed record with `batch` = the upload id. Export builds rows from `shelf.query_rows` (the list query without paging), `stock`, `people` and the location tree; `xlsx.workbook` writes inline strings, numbers and booleans and drops characters XML cannot hold.


### 4.21 Maintenance (`fathom/maintenance.py`, FR-AIM-46, 50, 52)

`$FATHOM_DATA/inventory/maintenance.jsonl` holds one record version per line, appended under the inventory lock: `{id ("mt-" + 8 hex), item, date, type, description, vendor_id?, vendor?, cost?, downtime_days?, performed_by? {person?, text}, lamp? {stock, location, qty, tx, hours_before?}, supersedes?, void?, reason?, at, by?}`. A version whose id another version names in `supersedes` is replaced; a `void` version ends its chain. A lamp change's `lamp.tx` is the stock ledger line it issued (`ref.maintenance` on that line); stock ledger `ref` accepts `po`, `event` and `maintenance`.

### 4.22 Kits (`fathom/kits.py`, FR-AIM-20..23)

A kit is a shelf item whose category's top is `kit` (or that has `kit_contents`): `kit_contents {assets: [it-…], stock: [{item: sk-…, qty}]}`, and each child has `kit: <kit id>`. Both fields are read-only to the item routes (`shelf.READ_ONLY`) and change only through `kits.set_contents`. Stock lines are the quantities expected in the case, not a stock location: they never change levels except through a restock on return. `shelf.kit_follow(data, changed, stamp, author)` runs in every shelf write that can move or archive items (`update_item`, `batch_update`, `purge_item`): children follow the kit's location, an archived kit is emptied, an archived child leaves its kit. `shelf.checkout` / `checkin` take a `cascade(data, item, raw[, asg])` callback that `kits` supplies, run under the same lock and save, so a kit and its children change in one write; `_kit_guard` refuses a child of a checked-out kit (`in_kit`) and a kit without the cascade (`is_kit`). `kits.view(id)` → `{kit, assets [{id, name, asset_tag, category, lifecycle, condition, location, out, with_kit, to, ready, reason}], stock [{item, qty, sku, description, uom, on_hand}], out, ready, not_ready, left_behind}`; `kits.listing()` → `[{id, name, asset_tag, location, out, to, due, assets, stock, missing, ready}]`. Stock ledger `ref` accepts `kit`.

### 4.23 Audits (`fathom/audits.py`, FR-AIM-60..63)

`$FATHOM_DATA/inventory/audits/<au-id>.json` (`au-` + 8 hex) holds one session, written atomically under the inventory lock: `{id, location, include_children, state (open | completed | cancelled), started, started_by, completed, completed_by, expected [item ids], scans [{code, at, by, item?, result}], actions {moved, marked_missing}}`. `expected` never changes after the start; `view` reads the items live (`expected [row + status found | out | not_found | marked_missing]`, `unexpected [row + moved]`, `unknown [{code, at, result}]`, the 20 latest `scans` newest first, `audit` with `counts {expected, found, out, not_found, unexpected, unknown, scans}`). Completion stamps, moves and marks in one shelf save (`shelf.kit_follow` moves a moved kit's children), then closes the session and logs `audited` / `marked_missing` events with `audit`. `shelf.audit_before()` (today less `audit_days`) and `shelf.end_of_life(item)` back the FR-AIM-63 statuses.

### 4.24 Contracts and licences (`fathom/contracts.py`, FR-AIM-70..72)

`$FATHOM_DATA/inventory/contracts.json` = `{"contracts": [...], "licenses": [...]}`, written atomically under the inventory lock (a write to one kind keeps the other's rows; at most 5000 of each). Stored fields as FR-AIM-70 / 71 plus `id`, `created`, `updated`, `by`; empty values are dropped. Reads add `days_left`, `status` and, for licences, `seats_used` / `over_seats` (`decorate`); `view` adds `asset_rows [{id, name, asset_tag, location, archived}]`, and the record route adds `history` (its events, newest first). `cost` and `renewal_cost` are in `inventory_access.FINANCIAL`; the server drops them (and vendor ids) without `financial`, and drops `key` (adding `has_key`) without `edit`. `coverage(item)` → `{warranty_until, contracts, licenses}`; `expiring()` → the 30 / 60 / 90 counts; `soon(days)` → `[{kind, id, name, ends}]` soonest first.

### 4.25 Rack locations (`fathom/inventory_racks.py`, FR-AIM-11..13)

Pure rules over the shelf's `locations` and `items` (no file of its own). `clean_rack_fields` validates a rack location's settings inside `shelf.clean_locations`; `clean_rack_u` validates the item field inside `shelf.clean_item`; `check_item(items, locations, item)` runs in create, bulk, update and batch writes after cleaning; `check_locations` runs in `shelf.set_locations`. `fit(units, placed, cand)` → `(ok, reason, conflicts)` with placements `{id, u, height, face}`; `view(locations, items, loc)` → `{location, u_height, numbering, project_rack, units [{id, name, asset_tag, u, face, height}] (top first), unplaced [{id, name, asset_tag, height}] (live single assets there without a position)}`.

### 4.26 Email notifications (`fathom/notify.py`, FR-AIM-110..113)

`config()` reads `FATHOM_SMTP_*` per call (`public_config()` drops the password); `send(kind, to, subject, body)` sends one plain-text message (`Auto-Submitted: auto-generated`, 20 s timeout) and never raises: it returns and logs the outbox row (authentication failures read `authentication failed (<code>)`, other SMTP errors only the exception name and code). `prefs_for(user)` and `allowed(role)` implement FR-AIM-111 over `inventory_access.caps`. `run(force, dry_run, at)` is the daily job: without `force` it runs once a day at or after the hour (non-blocking lock; `{ran: false, reason}` when busy or not due); `dry_run` composes without sending or recording. `$FATHOM_DATA/inventory/notify.json` = `{last_digest, last_reminders, sent: {"<id>@<mark>@<end>": at}}` (keys older than 400 days are dropped). `outbox.jsonl` keeps its newest 1000 lines once it passes about 800 KB. `damage_async(item, note, author)` starts the damage mail thread; `start_scheduler()` starts the per-process minute loop from the first request (skipped without a host or with `FATHOM_NOTIFY_SCHEDULER=0`).


### 4.27 Two-step sign-in (`fathom/mfa.py`, FR-USER-20..24)

`code_at(secret, step)` and `match_step(secret, code, last_step, now)` implement RFC 6238 with the stdlib (`hmac`, `base64`); `check(username, code)` accepts a TOTP code (recording `last_step` so a step works once) or spends a recovery code (SHA-256 of the code without its dash), under `users.update_mfa`, which writes `users.json` atomically and can bump the epoch. `begin` / `confirm` / `new_codes` / `turn_off` / `reset` back the routes and the CLI; `status(user)` is the public view (never the secret). Policy: `required_roles()` reads `inventory_catalog.settings()["mfa"]` unless `FATHOM_MFA_REQUIRED` is `0`/`false`/`off`; `required_for(user)` applies to users.json accounts through `inventory_access.role_of`; `must_enrol` = required and not on. Login tickets (`make_ticket` / `read_ticket`) are `base64(json {u, ep, exp}).hmac` with `hmac(secret_key, "fathom-mfa-ticket")`. The dispatcher enforces the enrolment gate after authentication and before the handler (public routes are never gated).


### 4.28 OIDC sign-in (`fathom/oidc.py`, FR-USER-25..29)

`config()` reads `FATHOM_OIDC_*` per call; `discovery(issuer)` and the JWKS go through `_fetch` (https or loopback http, no redirects, 1 MB cap) and a one-hour cache (`clear_cache()`). `begin(root_url, next)` returns the authorization URL and the signed state cookie (`hmac(secret_key, "fathom-oidc-state")`); `finish(root_url, query, cookie)` checks the state, posts the code with the PKCE verifier and the client secret (`client_secret_post`) to the token endpoint, verifies the id_token (`verify_id_token`, `rs256_verify`) and links the account through `users.link_oidc(sub, name)` under the users lock. Errors are `OidcError(code, message)`; the callback logs the message to stderr and redirects with only the code. `users.make_session(user, method="oidc")` marks the session; `read_session` returns it as `auth_method`, which `mfa.must_enrol` honours.

---

## 5. API contract v2

### 5.1 Conventions

- WSGI app `fathom.server:app`. All URLs below are relative to the **app root** (`SCRIPT_NAME`, empty by default); the SPA and viewer always use relative URLs so Fathom works behind a sub-path reverse proxy.
- JSON in/out (`application/json; charset=utf-8`). Request JSON must be an object. Dates are UTC ISO 8601 with `Z`.
- Every mutating request from `api.js`, the CLI or scripts SHOULD send `X-Fathom: 1`; multipart/urlencoded/text POSTs MUST (FR-SEC-03).
- Errors: `{"error": "<human message>", "code": "<machine code>", "details": {…}}` with these status codes: 400 `bad_request`, 401 `auth_required` (with `WWW-Authenticate: Basic realm="Fathom"` only when the request had a Basic header or `Accept` is not HTML), 403 `forbidden` / `csrf`, 404 `not_found`, 405 `method_not_allowed`, 409 `conflict` / `v2_required` / `exists`, 413 `too_large`, 415 `unsupported_format` / `dwg_unsupported`, 422 `invalid` (with `details.problems`) / `pdf_unsupported`, 428 `precondition_required`, 429 `throttled`, 500 `internal` (no trace), 501 `not_available` (an optional engine module or function a route needs is not installed: the handler raises 501 "not available", never a 500; server helper `_engine(module, name)`), 507 `no_space`.
- Unauthenticated browser navigation to an app page (`/`, `/static/app.html`) when auth is on → `302 /login?next=<path>`.
- Caching: API responses `Cache-Control: no-store`; `/static/**`, `/sw.js`, `/manifest.webmanifest` → `Cache-Control: no-cache` + `ETag` (sha1 of path+size+mtime) with 304 support; viewer pages `no-cache`.
- Every handler is registered with `@route(method, pattern, role=..., summary=..., tags=..., body=..., response=...)`; `openapi.py` builds the spec from that table (§5.14).

### 5.2 Roles & permissions

Effective role = per-project override (P1: `users.json` user `projects: {"<project>": "viewer"|"editor"}`) else the user's global role. Admin is always admin. When auth is off, every request is admin `local`. On a **Members only** project (FR-ACC-01) a non-admin without an override, and every anonymous request, gets **none**: 404 on its routes and absent from listings.

| Capability | viewer | editor | admin |
| --- | --- | --- | --- |
| Read projects, docs, overlay, history, schedules, search, trace, assistant (without applying), viewer pages, builds, SOP pages and their versions | ✓ | ✓ | ✓ |
| Write docs (`PUT`, `/changes`), imports, files, floor plans, restore, builds (create/delete), project-local templates, assistant suggestions, SOP pages (put/delete/move/restore/preview) | | ✓ | ✓ |
| Create projects; write global custom templates; create/revoke share links | | ✓ | ✓ |
| Read the equipment shelf (§5.19); place shelf items in a project needs editor on that project | ✓ | ✓ | ✓ |
| Create, edit, archive, check out / in shelf items and edit locations (global role only) | | ✓ | ✓ |
| Delete projects; manage users; see `/api/v2/users` | | | ✓ |
| Purge shelf items | | | ✓ |

### 5.3 Session & users

| Method | Path | Role | Request | Response (200 unless noted) |
| --- | --- | --- | --- | --- |
| GET | `/api/v2/session` | public | — | `{"auth_enabled": bool, "authenticated": bool, "user": {"username", "role"} \| null, "public_view": bool, "inventory": {"role", "caps"}}` (FR-AIM-05) |
| POST | `/api/v2/session` | public | `{"username", "password"}` | `{"user": {"username", "role"}}` + `Set-Cookie: fathom_session=…`; 401 `bad_credentials`; 429 `throttled` |
| DELETE | `/api/v2/session` | any | — | `{"ok": true}` + expired cookie |
| GET | `/api/v2/users` | admin | — | `{"users": [{"username", "role", "disabled", "created", "projects", "inventory_role?"}]}` (never hashes) |
| POST | `/api/v2/users` | admin | `{"username", "password", "role", "projects?", "inventory_role?"}` | 201 `{"user": …}`; 409 `exists`; 400 weak password (< 8 chars) |
| PATCH | `/api/v2/users/<username>` | admin | any of `{"role", "password", "disabled", "projects", "inventory_role"}` (`null` = back to the default) | `{"user": …}`; 404 |
| DELETE | `/api/v2/users/<username>` | admin | — | 204; 409 if deleting the last enabled admin |
| POST | `/api/v2/users/me/password` | any authenticated users.json user | `{"old", "new"}` | `{"ok": true}`; 403 wrong old password |
| GET | `/login` | public | — | `static/login.html` |
| GET | `/api/v2/invites` | admin | — | `{"invites": [open invites], "accept_url": "<app root>/invite/{token}"}`; expired entries are pruned, used ones hidden |
| POST | `/api/v2/invites` | admin | `Invite` `{"role?": none\|viewer\|editor\|admin (editor), "inventory_role?", "projects?": {name: viewer\|editor}, "ttl_hours?": 72, "note?"}` | 201 the stored invite `{token, role, projects, created_by, created, expires, note, used_by, used_at}` + `"url"` (absolute: `FATHOM_PUBLIC_URL` or the request origin + `/invite/<token>`); 400 bad role / projects / ttl |
| DELETE | `/api/v2/invites/<token>` | admin | — | `{"ok": true}`; 404 |
| GET | `/invite/<token>` | public | — | `static/invite.html` (200 whatever the token; the page asks the API). App CSP; assets via `../static/…`, a trailing slash is redirected away |
| GET | `/api/v2/invites/<token>/check` | public | — | `{"ok": true, "role", "expires", "auth_enabled"}`; 404 `invalid_invite` (unknown, used, expired, revoked) |
| POST | `/api/v2/invites/<token>/accept` | public | `{"username", "password"}` | Creates the user with the invite's role and project overrides, marks the invite `used_by`/`used_at`, sets `fathom_session` exactly like `POST /api/v2/session`; `{"user": {"username", "role", "projects?"}}`. 404 `invalid_invite`; 409 `exists`; 400 bad username / `weak_password` (the invite stays open); 429 `throttled` after 5 bad tokens per (IP, token) in 5 min. Works with login off too: the new user turns login on. |

Username regex `^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$`. Session cookie payload `{"u": username, "exp": unix_seconds, "ep": epoch}` → `base64url(json) + "." + base64url(hmac_sha256(secret, base64url(json)))`; valid iff signature ok, `exp` in the future, user exists, enabled, and `ep == user.epoch`. Basic auth checks users.json then `FATHOM_AUTH`. The session `user` object adds `projects` (the per-project override map) when the user has overrides. Invite tokens are `inv-` + 26 url-safe chars (`secrets.token_urlsafe`), stored in `<data>/invites.json` (atomic write, mode 0600, like `users.json`); CLI `fathom invite create [--role R] [--project name=role …] [--hours 72] [--note …]` (prints the path), `fathom invite list [--all]`, `fathom invite revoke <token>`.

**Editing lock (FR-USER-12).** When the stored doc has `settings.locked: true`, `POST /api/v2/projects/<n>/changes` and `PUT /api/v2/projects/<n>` answer **423** `{"error": "this project is locked for editing", "code": "locked", "details": {"locked_by", "locked_at"}}` — unless the request is the lock change itself: every op is a `root` op on `settings` whose value touches only `locked`, `locked_by`, `locked_at` (a `replace: true` root op counts when nothing else differs from the stored settings), or for PUT the only difference from the stored doc is those three keys. Any editor may lock or unlock. The handlers stamp `locked_by` (login, or `local`) and `locked_at` (UTC) when `locked` flips to true, keep the original stamp on a re-lock, and remove both when it flips to false — clients send only `locked`. The lock covers the model editors only: builds, problem reports, SOP page writes, checklist completions and file uploads are unaffected. `GET /api/v2/projects` entries carry `locked` (bool), `locked_by` and `locked_at` (empty strings when unlocked).

### 5.4 Concurrency contract

- `GET /api/v2/projects/<n>` returns `ETag: "r<revision>"`.
- `PUT /api/v2/projects/<n>` requires `If-Match: "r<rev>"` **or** body `"base_revision": <rev>`; neither → 428 `precondition_required`.
- `POST …/changes` requires body `base_revision`.
- Let `cur` = stored revision and `base` = client base. `base > cur` → 409 `conflict` (client ahead/corrupt). `base == cur` → apply. `base < cur` → `T_client` = touched refs of the request ops (for PUT: of `diff_docs(doc_at(base), body.doc)` — computed against the **base** revision doc so the client's unchanged entities are not counted); `T_since = history.touched_since(base)`; if `T_client ∩ T_since == ∅` → apply the client ops to the current doc, respond `rebased: true`; else 409:

```json
{"error": "Someone else changed 2 items since your revision 17", "code": "conflict",
 "details": {"revision": 19, "conflicts": ["devices/atem-mini", "cables/c-0011"], "by": ["sam"]}}
```

- The PUT body `doc` is never stored verbatim when rebased; only its diff ops are applied.

### 5.5 Meta, schema, library

| Method | Path | Role | Response |
| --- | --- | --- | --- |
| GET | `/api/v2/meta` | viewer | `{"version", "vocab": vocab.as_dict(), "importers": [{"kind", "label", "mode", "accepts", "folder", "help"}], "plugins_errors": [str], "samples": [str], "user_starters": [{"id", "label"}], "capabilities": {"chrome": bool, "pdf_rasterizer": str\|null, "oda": bool, "llm": {"configured": bool, "model": str}, "secure_context_hint": bool}, "auth": {"enabled": bool, "public_view": bool}, "limits": {"max_upload_mb", "max_json_mb"}, "library_count": int}` |
| GET | `/api/v2/schema.json` | public | `schema.JSON_SCHEMA` |
| GET | `/api/v2/library?q=&discipline=&kind=&project=&source=&ids=&rack=` | viewer | `{"templates": [{"id", "manufacturer", "model", "name", "kind", "discipline", "ru", "ports_summary": "32× Analog In · 16× Analog Out …", "source": "builtin\|extension\|custom\|project\|preset\|catalog", "tags"}]}` (project-local included when `project` given). Summaries add `full_depth`, `airflow`, `rack_category`, `image_front`, `image_rear`, `part_number`, `weight_kg`, `power_w`, `width`, `depth_mm` when present. `source=catalog\|all\|<source>`, `ids=a,b` (that order, unknown skipped) and `rack=1\|true\|yes` (`ru ≥ 1`) per §4.5.1; without `source` the catalog is left out |
| GET | `/api/v2/library/<id>?project=` | viewer | full template; 404 |
| GET | `/api/v2/library/suggest?manufacturer=&model=&text=&kind=&project=&limit=` | viewer | `{"query": {…}, "suggestions": [{"template", "manufacturer", "model", "name", "kind", "source", "score", "level": "high\|medium\|low", "evidence", "kind_matches"}]}` ranked library models for identity strings (§4.11 `suggestions`); presets are never suggested; `limit` ≤ 20 |
| POST | `/api/v2/library` | editor | body = template → 201 (written to `<data>/library/<id>.json`); 422 problems; 409 when id is built-in and `?override=1` absent |
| DELETE | `/api/v2/library/<id>` | editor | custom only → 204; built-in → 409 |
| POST | `/api/v2/library/import/netbox` | editor | body `{"text": <NetBox device-type YAML>, "override?": true}` (route body name `NetboxImport`; `?override=1` also works) → 201 with the saved global custom template (§4.13.3); 400 without `text`; 422 `invalid` when it does not parse, or with `details.problems` when it does not validate; 409 `exists` when the id is a built-in, extension or preset id and no override (a catalog id may be shadowed freely) |
| GET | `/api/v2/library/<id>/netbox.yaml?project=` | viewer | `application/yaml; charset=utf-8` attachment `<id>.yaml` (`from_template`, any tier, project templates with `project`); 404 |
| GET | `/api/v2/presets` | viewer | `{"groups": ["Power", "Network & IT", "Audio", "Video", "Lighting"], "presets": [{"id", "label", "group", "kind", "description", "aliases", "ru", "ports": [port groups], "dante"?, "dmx_footprint"?, "width"?, "routing"?, "tags"}]}` (FR-LIB-06; the same presets are served by the library routes with `source: "preset"`) |

### 5.6 Projects, documents, changes, history

| Method | Path | Role | Request | Response / codes |
| --- | --- | --- | --- | --- |
| GET | `/api/v2/projects` | viewer | — | `{"projects": [{"name", "org", "title", "schema": 1\|2, "revision", "rooms", "devices", "cables", "updated", "builds", "role"}]}` |
| POST | `/api/v2/projects` | editor | `{"name", "template": "blank"\|<sample>\|user-<slug>, "org"}` | 201 `{"name", "revision"}`; a `user-` template is a saved starter (§6.16) written as the whole project; 400 bad name or unknown template; 409 `exists` |
| GET | `/api/v2/projects/<n>` | viewer | — | `{"name", "revision", "doc", "problems", "role", "migrated_from": 1\|null}` + `ETag` |
| PUT | `/api/v2/projects/<n>` | editor | `{"doc", "summary?", "base_revision?"}` + `If-Match` | `{"revision", "rebased", "problems"}`; 409; 422; 428 |
| POST | `/api/v2/projects/<n>/changes` | editor | `{"base_revision", "ops": [...], "summary?"}` (≤ 2000 ops, else 400) | `{"revision", "rebased", "problems", "touched"}`; 409; 422 |
| DELETE | `/api/v2/projects/<n>?confirm=<n>[&purge=1]` | admin | — | moves the project and its builds to the trash (§4.10): `{"ok": true, "trashed": true, "trash": <dir>}` (`dir` is the trash entry, for restore and gallery Undo); `purge=1` deletes for good → `{"ok": true, "trashed": false}`; 400 without confirm |
| POST | `/api/v2/projects/<n>/duplicate` | editor (and a server-wide editor when login is on) | `{"name", "title?"}` | 201 `{"name", "revision", "source"}`: copies the document, `files/` and `exports/` (`project.duplicate_project`); history, `shares.json`, `shares-revoked.json`, `folder.json` (the copy is filed in the source's folder instead) and v1 originals stay behind; per-project overrides and open invitations naming the new name are dropped (`users.forget_project`); a members-only source (`access.json`) gives a members-only copy and needs an admin (403 `members_only`), FR-GAL-07, the editing lock and active scene are cleared, every `short_code` is regenerated so `/c/<code>` stays unique; 400 bad name; 404; 409 `exists` |
| GET | `/api/v2/inventory` | viewer | — | cross-project inventory (`bom.cross_project_inventory`) over the projects the caller may view: `{"projects": [{"name", "summary"}], "conflicts": [{"match": "asset"\|"serial", "value", "kind": "double_booked"\|"listed_twice", "entries": [{"project", "device", "name", "room", "status", "deployed", "short_code"}]}]}`; a unit matches by asset tag, or by manufacturer + serial (case-insensitive); `double_booked` when two or more projects have it installed in a room. Shelf-linked devices (`inventory.item`) also give `{"match": "item", "kind": "pooled"\|"double_booked", "pool", "in_use", "installed", "reserved", "hidden", "entries"}` from the shelf's own allocation (FR-SHELF-03: planned and spare reserve; `hidden` counts units in projects the caller cannot view, without names) |
| GET | `/api/v2/trash` | admin | — | `{"items": [{"name", "trashed_at", "trashed_by", "dir", "rooms", "devices"}], "retention_days": 30}` (newest first; expired entries are purged first) |
| POST | `/api/v2/trash/<dir>/restore` | admin | — | `{"ok": true, "name": <original name>}`; 404 `not_found`; 409 `exists` when a live project has that name |
| DELETE | `/api/v2/trash/<dir>` | admin | — | `{"ok": true}`; 404 `not_found` |
| GET | `/api/v2/codes/<code>` | viewer | — | `<code>` = `XXXX-XXXX` or `XXXXXXXX`, any case: `{"project", "device", "name", "room", "kind"}` for the device carrying that `short_code` in any live project the caller may view; 404 `{"error": "not_found"}` |
| GET | `/api/v2/projects/<n>/doc.json` | viewer | — | doc as download (`Content-Disposition: attachment; filename="<n>-project.json"`) |
| GET | `/api/v2/projects/<n>/history?limit=50&before=<rev>` | viewer | — | `{"revisions": [index lines, newest first]}` |
| GET | `/api/v2/projects/<n>/history/<rev>` | viewer | — | `{"revision", "entry": {…index line…}, "doc"}`; 404 `history_missing` |
| GET | `/api/v2/projects/<n>/history/<rev>/diff?against=<rev2>` | viewer | — | P1 `{"added": [refs], "removed": [refs], "changed": [refs]}` |
| POST | `/api/v2/projects/<n>/history/<rev>/restore` | editor | `{"base_revision"}` | `{"revision"}` (source `restore`, summary "Restored revision <rev>") |
| GET | `/api/v2/projects/<n>/overlay` | viewer | — | overlay (§4.11) + `ETag: "r<rev>-<imports_hash>"` |
| GET | `/api/v2/projects/<n>/devices/duplicates?device=<id>&min=0.5&limit=50` | viewer | — | `{"revision", "min_score", "total", "duplicates": [{"devices": [survivor, duplicate], "score", "confidence": high\|medium\|low, "reasons": [{"signal", "weight", "text"}], "suggested_survivor"}]}` — persisted and overlay devices; scored by serial / MAC / asset tag / IP / hostname / Dante name / aliases / name similarity / model / rack position, penalised for numbered series, differing kinds, models, serials and rooms; 404 unknown `device` |
| POST | `/api/v2/projects/<n>/devices/merge/preview` | editor | `{"survivor", "duplicates": [ids], "choices?": {field: device_id\|"union"}}` | merge plan — **no write**: `{"revision", "survivor", "duplicates", "devices", "fields": [{"key", "label", "rule", "values": {id: v}, "winner", "result", "conflict", "overridable", "reason"}], "ports", "interfaces", "references", "warnings", "result", "ops", "summary"}`; 400 `self_merge`/`no_duplicates`/`auto_survivor`; 404 `not_found` |
| POST | `/api/v2/projects/<n>/devices/merge` | editor | preview body + `"base_revision?"` | applies the plan's ops as one revision (source `merge`, summary "Merged '<dup>' into '<survivor>'"): `{"revision", "rebased", "problems", "touched", "survivor", "duplicates", "summary", "warnings", "ops"}`; 409 on stale `base_revision` |
| POST | `/api/v2/projects/<n>/devices/<id>/swap/preview` | editor | `{"template", "ports?": {old_port: new_port\|"keep"\|"drop"\|"auto"}, "rename?"}` (`SwapRequest`) | swap plan (§4.11.2) + `revision` — **no write**; 400 bad body or `bad_mapping`, 404 unknown device or `template_not_found` |
| POST | `/api/v2/projects/<n>/devices/<id>/swap` | editor | preview body + `"base_revision?"` | applies the plan's ops as one revision (source `swap`, summary as the plan): `{revision, …, device, template, summary, counts, warnings, ops}`; 409 `unresolved` with `details: {unresolved, errors}` (nothing written) while a connected port is undecided or a mapping is an error; 423 under the lock |
| GET | `/api/v2/projects/<n>/devices/<id>/channels` | viewer | — | console channels of a device (§4.3.17): `{"device", "channels", "links", "source": "device"\|"overlay"\|"none", "pending", "labels": {port: {"in": {ch: label}, "out": {ch: label}}}, "summary": {"channels", "links", "by_kind", "by_link", "named", "sends", "dca_members"}}` — the persisted set when the device has `channels`, else the imports overlay's; `pending` = an import contribution exists that a (re-)apply would write; `labels` = Dante channel names from the overlay |
| POST | `/api/v2/projects/<n>/devices/<id>/channels/apply` | editor | — | persists the overlay's channels and links onto the device (`console.apply_ops`; `user` / `csv`-sourced entries are kept, everything else replaced) as one revision (source `import`, summary "Apply console channels to <name>"): `{"revision", "changed", "summary"}`; 404 `not_found` when the overlay has nothing for the device |
| GET | `/api/v2/projects/<n>/offline-manifest` | viewer | — | `{"urls": ["p/<n>", "p/<n>/rooms", "p/<n>/r/<room>", "p/<n>/r/<room>/patch", "p/<n>/d/<device>", …, "api/v2/projects/<n>", "api/v2/meta", <app shell assets>]}` (relative) |
| GET/POST/DELETE | `/api/v2/projects/<n>/shares[/<token>]` | editor | POST `{"label?", "expires?", "scope?": "all"\|"sop"}` | P1 `{"shares": [{"token", "label", "created", "expires", "by", "scope"}]}` / 201 `{"share": …, "url": "s/<token>/"}` / 204. `scope: "sop"` (400 `bad_enum` otherwise) limits the mirror to `/s/<token>/sop[/…]` and `/s/<token>/files/…`; other paths → 403 `share_scope`, the bare token opens the procedures index. |

**Scenes** (FR-SCN, §4.3.18; tag `scenes`; `<sid>` = `sc-xxxxxxxx` or the literal `base`). Every mutation is one revision with source `scene` through the ordinary commit path under the project lock, and answers 423 `locked` while `settings.locked` (§5.3). `scene` objects in responses are `scenes.summarize` entries (never the data).

| Method | Path | Role | Request | Response / codes |
| --- | --- | --- | --- | --- |
| GET | `/api/v2/projects/<n>/scenes` | viewer | — | `{"scenes": [{id, name, note, base, active, created, by, updated, diff: <summary>, text}…], "active": <sid>\|"base", "revision"}` — Base first (synthesised with `id: "base"` when no entry exists); each scene's `diff` / `text` is against Base, Base's is what switching back from the active scene would change |
| POST | `/api/v2/projects/<n>/scenes` | editor | `{"name", "note?", "copy_from?": <sid>, "activate?": bool}` | 201 `{"scene", "revision"}` — data = the live state, or a copy of `copy_from` (the active scene always means the live state); `activate: true` also switches to it. Summary *Created scene X*. 400 `missing_field` / `bad_enum` (name empty / > 80); 404 unknown `copy_from` |
| PATCH | `/api/v2/projects/<n>/scenes/<sid>` | editor | `{"name?", "note?"}` (`note: ""` clears) | `{"scene", "revision"}`; 400 empty name; 404 |
| DELETE | `/api/v2/projects/<n>/scenes/<sid>` | editor | — | `{"ok": true, "revision", "active"}` — deleting the active scene first switches to Base; 400 for `base`; 404 |
| POST | `/api/v2/projects/<n>/scenes/<sid>/activate` | editor | — | `{"active", "from", "diff", "revision"}` (summary *Switched to scene X (<text>)*); re-activating the active scene writes nothing and answers the current revision with an empty diff; 404 |
| POST | `/api/v2/projects/<n>/scenes/<sid>/save` | editor | — | `{"scene", "revision"}` — overwrites the scene's stored data with the live state (summary *Saved current state into scene X*); 404 |
| GET | `/api/v2/projects/<n>/scenes/<sid>/diff?against=<sid\|base>` | viewer | — | the full `scenes.diff(against, sid)` dict + `{"scene", "against", "revision"}` (default `against=base`); 404 when either is unknown |
| GET | `/api/v2/projects/<n>/scenes/<sid>/doc` | viewer | — | `{"doc": <doc as it would be with that scene active>, "scene", "revision"}` — read-only preview, nothing is written; 404 |

**Starters** (FR-ROOM-09/10/11)

| Method | Path | Role | Request | Response / codes |
| --- | --- | --- | --- | --- |
| GET | `/api/v2/starters` | viewer | — | `{"starters": [{"id", "label", "blurb", "tags", "room", "source": "bundled" \| "user", "room_name", "room_kind", "devices", "cables", "racks", "pages", "description"}]}` — bundled starters in `fathom.starters.STARTERS` order (sanctuary, youth room, chapel, portable, broadcast), then user starters by id (each also with `"created", "created_by", "source_project", "source_room"`); missing or corrupt user starters are skipped |
| GET | `/api/v2/starters/<id>` | viewer | — | `{"starter": <list entry>}` (`StarterInfo`) for a bundled or user id; 404 `not_found` |
| POST | `/api/v2/projects/<n>/rooms/<room>/save-starter` | editor | `{"label", "blurb?", "tags?": [...], "replace?": bool, "id?": "user-<slug>"}` (`StarterSave`) | 201 `{"starter": <list entry>, "dropped_cables", "dropped_files"}` — writes `FATHOM_DATA/starters/user-<slug(label)>/{starter.json, project.json}` atomically under `starters/.lock` (`starter.json` = `{"id", "label", "blurb", "room", "tags", "created", "created_by", "source_project", "source_room"}`; the project itself is not written); 409 `exists` when the id is taken and `replace` is not true; 409 `bundled` when `id` names a bundled starter; 400 `missing_field` (empty label), `bad_id`, `bad_type`; 404 unknown project / room |
| DELETE | `/api/v2/starters/<id>` | admin | — | 204 for a user starter; 409 `bundled` for bundled ids; 404 `not_found` |
| POST | `/api/v2/projects/<n>/rooms/from-starter` | editor | `{"starter", "name?"}` (`Starter`; `name` defaults to the starter's room name) | 201 `{"room", "info": {"room", "name", "code", "starter", "networks", "devices", "cables", "racks", "pages"}, "revision", "problems"}` + `ETag` — one revision (source `starter`, summary "Added room <name> from starter <label>"); the new room id is the slug of `name` (deduped `-2`, `-3`…), every copied id and page slug is re-prefixed, `[[device:…]]` / `[[room:…]]` / `[[page:…]]` refs rewritten, cable and bundle tags re-coded to the new room code, networks shared by id, IPs already used in the project dropped, `short_code` never copied; 400 `bad_enum` unknown starter; 404 unknown project; 423 `locked` |

### 5.7 Imports, files, floor plans

| Method | Path | Role | Request | Response / codes |
| --- | --- | --- | --- | --- |
| POST | `/api/v2/projects/<n>/imports?kind=&device=&room=&folder=` | editor | multipart files (+`X-Fathom`) | 201 `{"import": {…}, "summary": {…}, "revision"}`; 400 undetectable kind (files removed); 413 |
| DELETE | `/api/v2/projects/<n>/imports/<import_id>?delete_files=1` | editor | — | `{"revision"}` |
| GET | `/api/v2/projects/<n>/imports/<import_id>/inspect` | viewer | — | `{"kind", "summary"}` |
| POST | `/api/v2/projects/<n>/imports/preview?kind=&room=` | editor | multipart (one-shot importers, e.g. `csv`) | `{"kind", "ops": [...], "summary": {"create": n, "update": n, "skip": n}, "warnings": [str], "errors": [{"row", "column", "value", "message"}], "base_revision"}` — **no write** |
| GET | `/api/v2/projects/<n>/imports/templates/<kind>/<name>.csv` | viewer | — | `text/csv` attachment `fathom-<name>-template.csv`; 404 unknown importer/template (FR-IMP-12) |
| POST | `/api/v2/projects/<n>/files?device=&kind=` | editor | multipart (1..n files) | 201 `{"attachments": [{…}], "revision"}` (attachments appended by server-side ops) |
| GET | `/api/v2/projects/<n>/files/<att_id>/<filename>` | viewer | — | bytes; headers per FR-SEC-04/05 |
| DELETE | `/api/v2/projects/<n>/files/<att_id>` | editor | — | `{"revision"}` (removes entity + folder; also clears references: markers no, floor plans referencing it → 409 `in_use`) |
| POST | `/api/v2/projects/<n>/floorplans?room=&name=&page=` | editor | multipart (one file) | 201 `{"floorplan": {…}, "warnings": [str], "revision"}`; 415 `dwg_unsupported`/`unsupported_format`; 422 `pdf_unsupported` |
| POST | `/api/v2/projects/<n>/floorplans/<fp>/reconvert` | editor | `{"page?", "hidden_layers?"}` | P1 `{"floorplan", "revision"}` |
| GET | `/api/v2/projects/<n>/floorplans/<fp>/image?hide=L1,L2` | viewer | — | rendered image (SVG/PNG); `hide` only for SVG plans from DXF/Draw.io (cached in `files/<att>/cache`) |
| GET | `/api/v2/projects/<n>/floorplans/<fp>.svg` | viewer | — | plan + annotations + markers + legend (export); `?runs=1` adds the paths and cable-run layer, `?annotations=0` leaves out the annotations (FR-PLAN-18), `?grid=0` the grid (FR-PLAN-19), `?scene=<id>` renders a scene's placement |
| GET | `/api/v2/projects/<n>/floorplans/<fp>.png` / `.pdf` | viewer | `?width=` (PNG, 200–6000, default 2000), `?paper=A4\|A3\|letter\|tabloid` + `?orientation=auto\|landscape\|portrait` (PDF, default A3 / auto from the drawing's aspect ratio), `?annotations=0` (FR-PLAN-18), `?grid=0` (FR-PLAN-19), `?runs=1` (shared paths and cable runs), `?scene=`, `?hide=` | FR-EXP-07 (P5C): `image/png` / `application/pdf`, `Content-Disposition: attachment; filename="<project>-<fp>[-runs].png\|pdf"`, rendered with headless Chrome (`fathom/raster.py`, 60 s); 400 `{"error": "chrome_missing", "message": "PNG/PDF export needs Google Chrome on the server (SVG export always works)"}` without Chrome; 502 `chrome_failed` (`details.detail`); 404 unknown plan or scene. **HEAD** answers 200 / 400 without rendering. |
| GET | `/api/v2/projects/<n>/floorplans/<fp>/runs?scene=` | viewer | — | FR-PLAN-15/16 cable runs on the plan (`runs.plan_runs`, §6.9.9): `{"plan", "unit": "m"\|"px", "calibrated": bool, "paths": [path + "length_m"], "runs": [Run…], "totals": {"runs", "length_m", "estimate_m"}, "unplaced": [cable ids with exactly one end on the plan], "revision"}`; `?scene=<sid\|base>` renders that scene's markers and patch; 404 unknown plan or scene |
| POST | `/api/v2/projects/<n>/floorplans/<fp>/runs/snap` | viewer | `{"point": [x, y], "max"?: 0.02}` | FR-PLAN-14 Nearest Route: `runs.snap` → `{"path", "point": [x, y], "dist", "t"}` or `{"path": null, "point": null}`; 400 bad point |
| POST | `/api/v2/projects/<n>/floorplans/<fp>/runs/estimate` | editor | `{"cables": [ids] \| "all": true, "base_revision", "round_to"?: 0.5}` | FR-PLAN-17: applies `runs.estimate_ops` as one revision (source `plan`, summary "Estimated cable lengths from <plan name> (n cables)") → `{"revision", "updated": [{"cable", "from_m", "to_m"}], "skipped": [ids without a run / unknown], "problems"}`; cables whose `length_m` already equals the rounded estimate are neither updated nor skipped and, when nothing differs, no revision is written; 400 neither `cables` nor `all`; 409 stale `base_revision`; 423 locked; 428 missing `base_revision` |

Markers, calibration, names, order, `hidden_layers`, `paths` and cable `route`s change through `/changes` ops on `floorplans` / `cables` / `bundles`.

#### 5.7.5 Network discovery (FR-DISC)

| Method | Path | Role | Request | Response / codes |
| --- | --- | --- | --- | --- |
| GET | `/api/v2/projects/<n>/discovery/runs` | viewer | — | `{"runs": [run…], "active": id\|null, "sources": [{"id", "label", "mode", "maturity", "help", "sends", "needs", "fields", "available", "unavailable_reason", "settings"}], "capabilities": {"zeroconf", "zeroconf_version", "net_raw", "net_raw_message", "puresnmp", "puresnmp_version", "fixtures", "install_hint"}, "mode": "passive"}` (source fields also carry `default_enabled` and `targets`; `settings.<probe>.enabled` says whether an active source is on) |
| POST | `/api/v2/projects/<n>/discovery/runs` | editor | `{"window?": 10–300, "probes?": [id]}` | 202 `{"run": {"id", "status", "progress", "stage", "window", "probes", "mode": "passive"\|"active", "targets": {probe: [host]}, "started", "by", "log": [...]}}`; 409 `run_active` (`details.run`); 400 bad window/probe or no probe left to run (an active probe needs at least one host) |
| GET | `/api/v2/projects/<n>/discovery/runs/<rid>` | viewer | — | `{"run": {… "counts", "summaries", "errors", "finished"}}`; 404 |
| DELETE | `/api/v2/projects/<n>/discovery/runs/<rid>` | editor | — | `{"run": {…}}` (cancel requested; partial results are kept) |
| GET | `/api/v2/projects/<n>/discovery/runs/<rid>/findings` | viewer | — | `{"run", "entities": [{"id", "status", "label", "confidence", "level", "reasons", "sources", "macs", "ips", "match?", "proposed?", "interfaces", "connections"}], "connections": [{"id", "switch", "port", "peer", "methods", "confidence", "level", "flag", "cable?", "status"}], "rows": [cable-schedule columns], "networks": [...], "counts", "notes"}` |
| GET | `/api/v2/projects/<n>/discovery/runs/<rid>/diff` | viewer | `?against=<rid>` (optional; default: the previous completed run) | `{"run", "against": rid\|null, "candidates": [run brief…], "persisted": bool, "diff": {"run", "against", "computed", "new_devices": [entity summary…], "missing_devices", "moved": [{"label", "from": {switch, port…}, "to"}], "changed": [{"label", "field", "before", "after"}], "new_links": [{"switch", "port", "peer", "peer_port", "methods", "confidence", "level", "flag"}], "lost_links", "counts": {"new_devices", "missing_devices", "moved", "changed", "new_links", "lost_links", "unchanged", "paired", "entities", "previous_entities", "links", "previous_links", "changes"}}}`; 400 `against` not another completed run; 404 |
| POST | `/api/v2/projects/<n>/discovery/runs/<rid>/findings/promote` | editor | `{"entities": [id], "merge": {entity: device}, "templates?": {entity: template_id}, "connections": [id], "networks": [id], "ignore": {"entities", "connections", "networks"}, "unignore": {…}, "room?"}` (`templates` applies a library model to a new device the way Add gear does, or to a merge target that has no `template` yet) | `{"ops": n, "summary": {"devices", "merged", "cables", "networks", "ignored"}, "revision"}`; 400 unknown id / unpromotable |
| GET | `/api/v2/projects/<n>/discovery/settings` | viewer | — | `{"settings": {"window", "probes": {id: {"enabled", fields…, "<secret>_set", "<secret>_from_env", "<secret>_env"}}}, "sources", "limits": {"min_window", "max_window"}}` (no secret values) |
| PUT | `/api/v2/projects/<n>/discovery/settings` | editor | same shape; secret `null` keeps, `""` clears | `{"settings", "revision"}` |
| POST | `/api/v2/projects/<n>/discovery/test` | editor | `{"probe", "settings?"}` | `{"probe", "result": {"ok": bool, "message", …}}` (message redacted); 400 unknown probe |

Run ids are `run-YYYYMMDD-HHMMSS-xxxx`; runs live under `exports/discovery/<rid>/{run.json, raw/<probe>.json, findings.json, diff.json}` and the last 20 are kept. `POST …/builds` accepts `discovery: false` to leave the *Discovered connections* report section out (FR-DISC-12).

#### 5.7.4 Generic CSV one-shot importer headers

Header matching: case-insensitive, `common.norm_header`, synonyms in brackets. Cables CSV is detected when `from_device` [from, source device, start device] and `to_device` [to, destination device, end device] exist; console CSV when `console` [mixer, desk, console name] and `channel` [ch, console channel, input, bus] exist; devices CSV when a `name` [device, device name, label] column exists.

| Devices columns | Cables columns |
| --- | --- |
| `id`, `name`*, `kind` [type, category], `manufacturer` [make, brand], `model`, `template`, `room`, `location`, `system`, `status`, `code`, `serial` [serial number], `asset_tag` [asset, asset tag], `firmware`, `purchase_date`, `warranty_until` [warranty], `vendor`, `cost` [price, unit cost], `ip` [ip address, primary ip], `mac`, `vlan`, `hostname`, `rack`, `ru` [u, rack unit], `height` [ru height, size], `face`, `universe`, `address` [dmx address], `footprint`, `dmx_channel` [channel], `notes` [note, comments] | `id`, `tag` [cable id, cable, label], `from_device`*, `from_port` [from port, source port], `to_device`*, `to_port` [to port, destination port], `medium` [signal type, cable type?], `type` [cable type, product], `length` [len], `length_unit` [unit] (`m` default, `ft`, `in`, `cm`), `color` [colour], `channels`, `signal`, `status`, `note` [notes] |

Rows match existing entities by `id`, else devices by exact name (normalized) / cables by `tag`; matched → `merge` ops with only the non-empty cells; unmatched → `put` ops with new ids. Device `ip`/`mac`/`vlan`/`hostname` populate interface `primary`. `rack` matches a rack by id or name. Cable ports that do not exist are created on the device (`merge` of its `ports`, origin `user`, medium from the row). Unresolvable device names → error and row skipped.

Validation (FR-IMP-12) — a row with any problem is skipped and listed in `errors`: device `name` required (unless `id` matches) and unique in the file (normalized); `kind` must be a vocab kind (labels and `video switcher` / `video-switcher` spellings normalize) or a device type preset id / alias (FR-LIB-06, `generic_csv.kind_and_preset`; the column guide's allowed list and the "did you mean" suggestions include them); other values are row errors; `status` ∈ statuses (case-insensitive); `room` must match a room id or name; `ip` valid IPv4/IPv6; `mac` as `aa:bb:…`, `aa-bb-…`, `aabb.ccdd.eeff` or 12 hex digits; `vlan` 1–4094; `ru`/`height` 1–60; `face` front/rear; `universe` ≥ 1; `address`/`footprint` 1–512 with address + footprint − 1 ≤ 512; `cost` numeric; `purchase_date`/`warranty_until` `YYYY-MM-DD`. Cables: `from_device`/`to_device` required for new cables and must resolve; `tag` unique in the file; `medium` a vocab medium; `length` parseable; `channels` ≥ 1; `status` ∈ statuses. Unknown columns and extra cells are reported as warnings. The campus-demo sample ships `exports/csv/devices.csv` and `exports/csv/cables.csv`.

**Console table** (`console` template, *Console sends & DCAs*; §4.3.17) — one row per console channel: `console`*, `channel`*, `name` [channel name, new name], `sends` [send, send to, sends to, feeds, buses], `dca` [dcas, dca group, dca groups, vca], `mute` [mute group, mute groups, mutes], `note` [notes]. `console` is a device name or id that already has channels (persisted, or imported and not yet applied — the preview then builds the overlay and the resulting op persists the imported set together with the rows; the preview says so in `warnings`). `channel` and every list entry are resolved by `console.resolve_channels` against that console's channels: ids (`in-12`), console labels (`CH 12`, `ST IN 2`, `MIX 1`, `MATRIX 3` / `MTX 3`, `ST L`, `MONO`, `DCA 1`, `FX 1`), a bare number (`12` → `CH 12`; in the `dca` / `mute` column → that group), `ST` / `ST L/R` / `MAIN` → both sides of the stereo bus, `ST IN 2` → both sides, `AUX n` ↔ `MIX n` when the console has only one of them, or a channel's console name when unique (`Band` → the DCA named Band). Lists are separated by `;` `,` `|`; `MIX 1-4` expands to a range; an entry prefixed with `-` removes that link (`-MIX 3`). Rows **add** `send` links (`channel` → each bus, `source: csv`), `dca` and `mute` links (`channel` → group), rename (`name`) and annotate (`note`) the channel (`source: csv`); existing identical links of any source are left alone; nothing else is removed. Row errors (skipped): console not found, console without channels, channel not found (with the accepted forms), a DCA / mute group in the `channel` column, a send target that is not a bus, an unknown DCA / mute group. Ops: one `merge` per console with its full `channels` + `channel_links`; `summary.create` counts rows that added links, `update` rows that only removed or renamed, `skip` rows with errors or nothing to change (also listed in `warnings`). `console.MANUAL_SOURCES` makes the next import re-apply keep these entries. The template's example rows name the project's first console that has channels and its real first input / mix / DCA labels so the unedited file previews cleanly.

Device `kind` cells are normalized to an Appendix A.1 key when they spell a kind key or label (`Video switchers`, `video-switcher` → `video_switcher`). A cell that is not a vocabulary kind but names a device type preset (FR-LIB-06) by id, label or alias — `ups`, `pdu`, `network switch`, `copper patch panel`, `fibre patch panel`, `router`, `firewall`, `access point`, `server`, `nas`, `kvm`, `media converter`, `dante interface`, `stagebox`, `audio console`, `power amplifier`, `dsp`, `wireless mic receiver`, `iem transmitter`, `production switcher`, `ptz camera`, `decoder`, `lighting desk`, `dimmer pack`, `dmx gateway`, … (`GET /api/v2/presets` lists every id and alias) — resolves to the preset's kind and, for a **new** device without a `template` cell, to `template: <preset id>` so the device is created with the preset's ports and RU. Vocabulary kinds always win (`switch`, `projector`, `dmx node`, `lighting console` stay plain devices of that kind with no ports; use the preset id or a non-kind alias to get the ports); an explicit `template` cell wins over the preset; matched existing devices only get the kind. Anything else is a row error (FR-IMP-12) whose message lists the kinds and preset aliases.

### 5.8 Schedules, analysis, trace, search, QR

| Method | Path | Role | Query | Response |
| --- | --- | --- | --- | --- |
| GET | `/api/v2/projects/<n>/schedules/<kind>` | viewer | `room`, `state`, `discipline`, `format=json\|csv\|html\|pdf`; PDF: `paper=letter\|A4\|A3\|tabloid` (default letter), `orientation=landscape\|portrait` (default landscape) | `kind ∈ patch, cables, ip, dmx, bom, inventory, racks, labels`. JSON: `{"kind", "columns": [{"key", "label"}], "rows": [{…}], "problems": [Problem], "totals?": {…}}`; CSV: `text/csv` attachment `<n>-<kind>.csv` (UTF-8, header row = column labels, `\r\n` line endings as `csv` module default); `labels` supports only `format=html` (printable sheet); PDF: the HTML table printed by headless Chrome (`raster.html_to_pdf`, 10 mm margins, header row repeated per page; fixed column widths that wrap inside the page, text 9 / 7 / 5.5 pt for up to 12 / 20 / more columns, so wide schedules such as inventory never run off the edge), `application/pdf` attachment `<n>-<kind>.pdf`, 400 `chrome_missing` without Chrome, 502 `chrome_failed`; **HEAD** answers 200 / 400 without rendering |
| GET | `/api/v2/projects/<n>/cables/tag-preview` | editor | `scope=missing\|all`, `pattern?` | `{"ops": [...], "count": int, "base_revision"}` |
| GET | `/api/v2/projects/<n>/racks/<rack>.svg` | viewer | `face=front\|rear\|both`, `images=1`, `annotate=name\|model\|ip\|serial\|asset_tag\|code\|power\|weight\|status` | SVG (`racks.rack_svg`, images embedded as data URIs, `FILE_CSP`); 400 bad `face`, 400 `bad_enum` bad `annotate`; 404; 501 `not_available` for `face=both` on an engine without the keyword arguments (§5.8.3) |
| GET | `/api/v2/projects/<n>/qr/<device>.svg` | viewer | `ecl=M`, `scale=4` | SVG; 409 `no_public_url` when no base URL can be determined |
| GET | `/api/v2/labels/presets` | viewer | — | `{"presets": [{"id", "label", "width_mm", "height_mm", "parts": [str], "continuous": bool, "printer": "brady-m511"\|"sheet", "margin_mm", "sheet": {…}\|null}], "default": "m511-1x0.5"}` — Brady M511 cartridge sizes in cartridge order (FR-QR-03), then the Avery 5160 sheet (FR-QR-07) |
| GET | `/api/v2/projects/<n>/labels/devices` | viewer | `preset=m511-1x0.5`, `format=html\|csv\|zip\|svg` (default `html`), `devices=<id,id>` (explicit list, order kept), `room=<id>`, `status=<installed\|planned\|spare\|retired>`, `png=0` (zip without PNGs), `skip=<0..29>` (sheet presets only: empty slots before the first label, FR-QR-07) | `html`: the printable sheet (`text/html`, viewer-page CSP like `schedules/labels`); `csv`: `text/csv` attachment `device-labels.csv`; `zip`: `application/zip` attachment `device-labels-<preset>.zip` (README, CSV, one SVG and — with Chrome — one 300 dpi PNG per device; for a sheet preset: `labels.html`, `sheet-<n>.svg` per page and one SVG per device, no PNGs); `svg`: one device's label (`image/svg+xml`, file CSP; needs exactly one id in `devices`, else 400 `one_device`). Default scope: every non-`auto` device, room then name. 400 `{"error": "bad_preset", "code": "bad_preset"}` for an unknown preset; 400 `bad_skip` for a `skip` out of range, not an integer, or given with a Brady preset; 404 unknown room. QR URLs use the request's public base (`settings.public_url`, `FATHOM_PUBLIC_URL` or the request origin) and the project name (FR-QR-04) |
| GET | `/api/v2/projects/<n>/trace` | viewer | `from=<dev[:port]>` (also `dev:in-12`, `CL5 · CH 12`, `CL5 · Bass`, `Rio · Dante 6`, `rio:dante-primary#tx6`, §6.9.4), `to?`, `direction=up\|down` (when no `to`), `discipline?`, `max_depth=24`, `limit=50`, `dca=1?` (DCA membership as hops) | `{"paths": [{"hops": [{"device", "device_name", "port", "label", …channel-level keys §6.9.4}], "cables": [ids], "via": [str], "text", "incomplete?"}], "from": "<node ref>", "to": "<node ref>\|null"}`; the node refs it returns (`dev:@in-12`, `dev:@fx-1.A`, `dev:~REC 1`, `dev:port#rx17`) are accepted back in `from` / `to`; 400 unknown endpoint |
| GET | `/api/v2/projects/<n>/search` | viewer | `q`, `limit=20`, `kinds=device,port,…` | `{"hits": [Hit]}` (§5.11) |
| POST | `/api/v2/projects/<n>/assistant` | viewer | body §5.10 | answer §5.10 |

#### 5.8.2 Schedule columns (JSON `key` / CSV label)

| Kind | Columns (in order) |
| --- | --- |
| `patch` | `room` Room, `device` Device, `section` Section, `dir` Dir, `port` Port, `label` Label, `peer_device` Peer device, `peer_port` Peer port, `cable_tag` Cable, `medium` Medium, `source` Source |
| `cables` | `tag` Tag, `from_room` From room, `from_device` From device, `from_port` From port, `to_room` To room, `to_device` To device, `to_port` To port, `medium` Medium, `type` Type, `length` Length, `length_unit` Unit, `length_est_m` Est. m (FR-PLAN-17: `runs.estimates` — the estimate on the first calibrated plan where the cable has a run, blank otherwise; the JSON row also carries `length_m`), `color` Color, `channels` Channels, `signal` Signal, `status` Status, `bundle` Bundle, `note` Note, `id` Id |
| `ip` | `room` Room, `device` Device, `interface` Interface, `role` Role, `ip` IP, `prefix` Prefix, `gateway` Gateway, `vlan` VLAN, `network` Network, `mac` MAC, `hostname` Hostname, `switch` Switch, `switch_port` Switch port, `protocol` Protocol, `dhcp` DHCP, `source` Source, `note` Note |
| `dmx` | `universe` Universe, `address` Address, `end` End, `footprint` Footprint, `device` Device, `room` Room, `mode` Mode, `channel` Console channel, `protocol` Protocol, `sacn_group` sACN group, `artnet` Art-Net (net:sub:uni), `source` Source |
| `bom` | `category` Category (discipline), `manufacturer` Manufacturer, `model` Model, `template` Template, `qty` Qty, `unit_cost` Unit cost, `extended` Extended, `currency` Currency, `planned` Planned, `installed` Installed, `spare` Spare, `retired` Retired; cable lines use `category = "cable"`, `model = "<medium> · <type>"`, `qty` = count, plus `length_total_m` Total length (m) |
| `inventory` | `id`, `name`, `room`, `location`, `kind`, `discipline`, `manufacturer`, `model`, `status`, `serial`, `asset_tag`, `firmware`, `purchase_date`, `warranty_until`, `vendor`, `cost`, `currency`, `po`, `rack`, `ru`, `ips` (semicolon-joined), `notes`, … `qty` last before the custom-field columns (`device.count`, 1 when absent); the JSON also carries `summary` = `bom.inventory_summary`: `{"units", "value": {<currency>: n}, "in_use", "free", "planned", "retired", "locations": [{"id", "name", "units", "temporary", "due"}]}` where `units` and `value` are the BOM's own device totals (same state and room), `in_use` = installed in a room, `free` = spare or installed without a room, `condition`, `container` (container device name), `short_code` (`XXXX-XXXX`), then one `field:<key>` column per custom-field key in the doc (sorted; FR-INV-06..09) |
| `racks` | `rack` Rack, `room` Room, `units` Units, `face` Face, `u` U, `height` Height, `side` Side, `device` Device, `model` Model — one row per racked device (shelf children included), then one per rack item (`device` = item label or type label, `model` = type label, `side` = `full`, JSON adds `item_id`, `item_type`, `device_id: ""`) |

Device and port columns contain **names** (device `name`, port `label or name`) in CSV and both `*_id` and name keys in JSON rows (e.g. `device`, `device_id`, `port`, `port_id`).

#### 5.8.3 Racks (Rackula features; server block `# ---- racks: Rackula features`)

| Method | Path | Role | Request / query | Response / codes |
| --- | --- | --- | --- | --- |
| GET | `/api/v2/projects/<n>/racks/<rack>/totals` | viewer | — | `racks.rack_totals` (§4.4.7); 404 unknown rack |
| GET | `/api/v2/projects/<n>/qr/rack/<rack>.svg` | viewer (page `file`) | `ecl=M` (L/M/Q/H, else 400), `scale=4` (1–40), `share?` | QR SVG of `<public base>/p/<n>/rk/<rack>`, or with `share` of `<public base>/s/<token>/rk/<rack>`; 404 unknown rack; 409 `no_public_url`; 404 `share_missing` (unknown token); 409 `share_scope` (a `scope: "sop"` link cannot open racks) |
| POST | `/api/v2/projects/<n>/racks/import` | editor | `{"text"\|"zip_b64"\|"url", "room?", "apply?", "base_revision?"}` (route body name `RackImport`). `room` (optional) is the id of the room the new racks and devices go into; an unknown id gives 404, and when it is left out the document's default room is used (`settings.default_room`, else the first room); a non-string `room` gives 400 | without `apply`: the preview of §4.13.2, **no write**. With `apply: true`: the ops are committed like `POST …/changes` (`base_revision` required → 428; rebase/409 rules of §5.4; one revision, source `import`, summary "Import from Rackula") → `{"revision", "applied": <op count>, "warnings"}` + `ETag`; an empty op list still needs `base_revision` and returns the current revision with `applied: 0`. 400 when none of `text`/`zip_b64`/`url` is a non-empty string; 422 `invalid` when the layout cannot be read |
| GET | `/api/v2/rack-templates` | viewer | — | `{"templates": [{id, name, description, units, width_in, form_factor}]}` (§4.13.1) |
| POST | `/api/v2/projects/<n>/racks/from-template` | editor | `{"template", "name?", "room?", "location?", "base_revision"}` (route body name `RackFromTemplate`) | **201** `{"revision", "rack": <new rack id>}` + `ETag` (one revision, source `changes`, summary "Added rack from template <id>"); an empty or missing `room` creates the rack and its devices without a room (the all-rooms landing sends `''`); 400 without `template`; 404 unknown `room`; 404 unknown template; 428 without `base_revision`; 409 conflict |

The rack page, totals, import, template and NetBox handlers load their engine through `_engine(module, name)`: a missing module or function answers 501 `not_available`; the rack SVG answers 501 for `face=both` when `rack_svg` lacks the keyword arguments and falls back to the plain call for one face. Server-built ops (import, from-template) go through `_rack_apply` → `project.apply_changes`, the same path as `/changes`, but without its 2000-op cap: an applied Rackula import is **not** limited to 2000 ops. Of the import body, only `text`, `zip_b64`, `url` and a checked `room` reach the parser. The landing previews and applies an import into the current room (no `room` from the all-rooms view), so the racks and devices land in one revision without a follow-up move. Every route of this section has a component schema or query table in `GET /api/openapi.json` (§5.14).

### 5.9 Builds

| Method | Path | Role | Request | Response |
| --- | --- | --- | --- | --- |
| POST | `/api/v2/projects/<n>/builds` | editor | `{"pdf": false, "png": false, "state": "all", "rooms": null}` | 201 `{"build", "files": [relative paths], "url": "builds/<n>/<run>/index.html", "zip": "builds/<n>/<run>/<run>.zip"}`; 400 PDF/PNG without Chrome |
| GET | `/api/v2/projects/<n>/builds` | viewer | — | `{"builds": [{"name", "files", "created"}]}` (files recursive, relative) |
| DELETE | `/api/v2/projects/<n>/builds/<run>` | editor | — | `{"ok": true}` |
| GET | `/builds/<n>/<run>/<path>` | viewer (public with PUBLIC_VIEW) | — | file; `<path>` may contain `/`, each segment must match `_RUN_RE`; containment check |
| GET | `/api/v2/projects/<n>/rooms/<room>/patch.svg` | viewer | `?scene=<sid\|base>`, `?state=all\|planned\|as_built\|everything`, `?system=<id>`, `?wires=curves\|angles` (right-angle wires; 400 otherwise) | FR-EXP-06 (P5C): the room's patch canvas as `image/svg+xml` (`fathom/patch_svg.py`, §6.9.10; the import overlay's devices appear as dotted *auto* cards as on the live canvas; collapsed racks as rack cards, frames for expanded racks and framed groups; `?system=` draws only that system's devices, FR-PV-21); `Content-Disposition: inline; filename="<project>-<room>-patch.svg"`; 404 unknown room / scene; 400 bad `state`, `wires` or unknown `system`. Never needs Chrome. |
| GET | `/api/v2/projects/<n>/rooms/<room>/patch.png` / `.pdf` | viewer | as `patch.svg` plus `?width=` (PNG, 200–6000, default 2000), `?paper=A4\|A3\|letter\|tabloid`, `?orientation=auto\|landscape\|portrait` (PDF, default A3 / auto from the canvas aspect ratio) | FR-EXP-06: `image/png` / `application/pdf`, `Content-Disposition: attachment; filename="<project>-<room>-patch.png\|pdf"`, rendered with headless Chrome (`fathom/raster.py`, 60 s); 400 `{"error": "chrome_missing", "code": "chrome_missing", "message": "PNG/PDF export needs Google Chrome on the server (SVG export always works)"}` without Chrome; 502 `chrome_failed` (`details.detail`, redacted). **HEAD** answers 200 (Chrome present) or 400 without rendering — the patch view probes it once per session. |

Build package (run folder):

```text
index.html                     default-room map (v0.2 compatible)
diagram.svg                    default-room map SVG
patch-sheet.csv                v0.2 patch sheet (default room)
project.json                   normalized v2 doc
build-notes.txt                notes (merge notes, skipped QR, missing rasterizer…)
rooms/<room>/index.html        per-room map ; rooms/<room>/diagram.svg ; rooms/<room>/patch.html (read-only patch table)
rooms/<room>/patch.svg         patch canvas (FR-EXP-06, every room) ; rooms/<room>/patch.pdf (optional: `pdf` option + Chrome)
rooms/index.html               room index
devices/<device>.html          device pages
patch-table.csv  cable-schedule.csv  cable-labels.html  ip-schedule.csv  dmx-schedule.csv  bom.csv  inventory.csv
device-labels.html             device labels at true size for the Brady M511 (default preset m511-1x0.5, every device in scope; FR-QR-04; linked from the build nav)
device-labels-avery-5160.html  the same devices on Avery 5160 / 8160 Letter sheets (FR-QR-07; linked from the build nav)
console-channels.csv           (only when a console has channels, §4.3.17: Console, Group, Channel, Name, Fed by, Goes to, DCA / mute, Members, Source — `console.console_schedule`)
racks/<rack>-front.svg  racks/<rack>-rear.svg
racks/<rack>.svg               both faces with template images embedded (rack_svg face="both", images=True)
racks/<rack>.html              rack page (render_rack.rack_page_html, link_style="build")
floorplans/<floorplan>.svg
floorplans/<floorplan>-runs.svg (FR-EXP-07: with shared paths and cable runs, once `floorplan.plan_svg` takes `runs=`; a build note says when they were skipped)
qr/<device>.svg                (when a public URL is known)
report.html                    (P1) print-oriented compilation ; report.pdf (optional, Chrome)
diagram.png                    (optional, Chrome)
<run>.zip                      everything above under <run>/
```

All internal links in a build are relative so the folder works from `file://` and from `/builds/…`.

Racks in a build (`export._write_racks`, written before the device pages): `-front.svg` / `-rear.svg` always (a built-in fallback renderer when `fathom.racks` is missing or fails, with a build note); `racks/<rack>.svg` is skipped with a note when `rack_svg` does not take `face="both"` / `images` or fails; `racks/<rack>.html` is skipped with a note when `fathom.render_rack` is missing or the page fails. The rack page in a build links devices as `../devices/<id>.html` and the room as `../rooms/<room>/index.html`, embeds the elevation images, and inlines a QR only when `settings.public_url` or `FATHOM_PUBLIC_URL` is an absolute URL. Device pages link their Rack line to `racks/<rack>.html` only when that page was written (`render_device_page(..., rack_pages=…)`). `report.html` has a **Racks** section (`render_html.render_rack_report_section`, CSS prefix `rr-`; `export._fallback_rack_section` when unavailable): one row per rack — Rack, Room, Units, Used U, Free U, Devices, Files (Page, Elevation SVG, Front SVG, Rear SVG) — then a figure per rack (the both-faces SVG, else front and rear).

### 5.10 Assistant

Request:

```json
{"question": "House sound is fine, but the livestream has no audio.", "room": "main", "use_llm": true,
 "history": [{"role": "user", "text": "…"}, {"role": "assistant", "text": "…"}],
 "attachments": ["att-0000000000aa"], "manual_text": "Reference text the user pasted (≤ 20 kB)"}
```

`attachments` (Phase 4, optional) lists attachment ids of this project the model may read through the `attachment_text` tool (400 when not a list of strings, 404 when an id is not in the project; at most 10 are passed on); `manual_text` (optional, ≤ 20 kB else 400) is sent to the model as a user message prefixed `Reference text pasted by the user:`. Both are ignored on the deterministic path.

Response (normative shape; values for the fixture):

```json
{
  "question": "House sound is fine, but the livestream has no audio.",
  "intent": {"type": "troubleshoot", "symptom": "no_audio", "discipline": "audio",
             "targets": ["restream"], "working": ["main-speakers", "sub-x2"], "room": "main"},
  "summary": "Your stream audio takes its own path: **Audio Rack 1 · Stream** → **ATEM Mini · Stream** → USB Stream Out → Restream.",
  "paths": [{"hops": [{"device": "audio-rack-1", "port": "analog-out-4", "label": "Audio Rack 1 · Stream"},
                      {"device": "atem-mini", "port": "analog-in-1", "label": "ATEM Mini · Stream"},
                      {"device": "atem-mini", "port": "usb-out-1", "label": "USB Stream Out"},
                      {"device": "restream", "port": "usb-in-1", "label": "Restream"}],
             "cables": ["c-0011", "c-0015"],
             "text": "Audio Rack 1 · Stream → ATEM Mini · Stream → USB Stream Out → Restream",
             "role": "suspect"}],
  "branch": {"device": "audio-rack-1", "reason": "Shared with Main Speakers - L/R, which works"},
  "suspects": [{"device": "audio-rack-1", "port": "analog-out-4"}, {"device": "atem-mini", "port": "analog-in-1"},
               {"device": "atem-mini", "port": "usb-out-1"}, {"device": "restream", "port": "usb-in-1"}],
  "checks": [
    {"n": 1, "text": "Confirm the **Stream** output is up on Audio Rack 1 — it feeds ATEM Mini separately from Main Speakers - L/R.", "device": "audio-rack-1", "port": "analog-out-4", "source": "kinds:stage_io/output-up"},
    {"n": 2, "text": "On the ATEM Mini's Audio tab, make sure the **Stream** input is set to ON, not AFV (inputs default to audio-follow-video).", "device": "atem-mini", "port": "analog-in-1", "source": "template:blackmagic-atem-mini-pro/audio-on"},
    {"n": 3, "text": "Check levels on the ATEM Mini's Program meter before it reaches Restream.", "device": "atem-mini", "port": "usb-out-1", "source": "kinds:video_switcher/program-meter"}
  ],
  "notes": ["HDMI In 1 on ATEM Mini also carries embedded audio, but its source (Stage Box 1 · Video Display) is not patched."],
  "suggestion": {"text": "Add note \"Stream feed: Audio Rack 1 → ATEM Mini · check Audio tab\" to ATEM Mini · Stream",
                 "ops": [{"op": "merge", "coll": "devices", "id": "atem-mini", "value": {"ports": ["…full ports array with analog-in-1.note set…"]}}],
                 "base_revision": 1},
  "confidence": "high",
  "unresolved": [],
  "llm": {"used": false}
}
```

Rules (normative where tested): `summary` uses `**bold**` only (UI escapes HTML then renders bold); `checks` ≤ 8, numbered from 1; `suggestion` null when nothing useful; `confidence` = `high` (target + working resolved and one suspect path), `medium` (target resolved), `low` otherwise; `llm` = `{"used": true, "model", "text"}` | `{"used": false, "error?": str}`. Errors: 400 empty question; never 5xx because of the LLM.

**Assistant settings** (server-level LLM configuration, §6.9.6a; tag `assistant`; the key is write-only):

| Method | Path | Role | Body / result |
|---|---|---|---|
| GET | `/api/v2/llm/providers` | viewer | `{"providers": [{id, label, default_base_url, needs_key, lists_models, presets, apis}]}` — `openai`, `anthropic`, `xai`, `openai_compat` (presets `ollama`, `lmstudio`, `vllm`, `llamacpp`). |
| GET | `/api/v2/llm/settings` | admin | `LlmSettings`: `{provider, base_url, model, api, temperature, max_tokens, web_lookup, daily_cap, photo_import, photo_import_role, vision_model, doc_import, doc_import_role, timeout, max_context, updated, updated_by, api_key_set, configured, effective_base_url, source: {field: "env"\|"file"\|"default"}}` — never the key. |
| PUT | `/api/v2/llm/settings` | admin | Partial `LlmSettings` plus `api_key` (non-empty replaces, `""` leaves it) or `clear_api_key: true`; returns the new public settings. 400 `bad_enum` (unknown `provider`/`api`), 400 `bad_url` (non-http(s) `base_url`), 400 for out-of-range numbers. Fields pinned by `FATHOM_LLM_*` stay overridden (`source` says so). |
| POST | `/api/v2/llm/models` | admin | `LlmProbe` `{provider?, base_url?, api_key?, api?}` — unsaved form values; empty key = stored key (not reused when the provider differs from the saved one) → `{"provider", "models": [sorted ids]}`. 400 `not_configured` (no provider), 400 `bad_url` (`openai_compat` without a base URL), 400 `not_supported`; upstream failure → 502 `{"error": "upstream", "code": "upstream", "detail": redacted, "status"}`. |
| POST | `/api/v2/llm/test` | admin | `LlmProbe` + `model?`, `timeout?` (1–120 s) → `{"ok": true, "provider", "model", "latency_ms", "detail"}` from a short (16-token) chat ("Say OK"; without a model the provider's model list is used instead). Failure → 502 with the same fields plus `error`/`code`/`detail`; never 500. |
**Phase 4 additions (tool loop, §6.9.6).** When the provider supports tool calling (`llm.chat_tools`) and is configured — or the test-only fake provider is wired with `FATHOM_LLM_FAKE=<fixture.json>` — `llm` becomes `{"used": true, "model", "text", "tools": [{"name", "args_summary"}], "steps": n, "finish": "stop|max_steps|cap"}`; `llm.raw` / provider payloads / the API key are never returned and each tool result the model saw was ≤ 6 kB. Over the daily cap: `{"used": false, "reason": "cap"}` with the deterministic answer intact. When the model called `propose_changes`, the response carries

```json
"proposal": {"id": "pp-3f9a1c2e", "note": "Second ULXD4D in the Chapel, patched to mixer input 5",
             "summary": ["Add device **Chapel wireless 2** (Shure ULXD4D) in Chapel (id chapel-wireless-2)",
                         "Patch **Chapel wireless 2 · Analog Out 1** → **Chapel mixer · Analog In 5** (analog, cable A-034)"],
             "ops": [{"op": "put", "coll": "devices", "id": "chapel-wireless-2", "value": {"…": "…"}},
                     {"op": "put", "coll": "cables", "id": "c-0110", "value": {"…": "…"}}],
             "applicable": true, "problems": [], "expires": "2026-10-28T18:15:00Z", "base_revision": 1,
             "changes": [{"action": "add_device", "…": "…"}, {"action": "connect", "…": "…"}]}
```

and **omits `suggestion`** (the deterministic "Update the map?" card stays for every other answer). `summary` lines are human text (`**bold**` only); `problems` are the names that could not be resolved (ambiguity → no op for that change) and any validation errors the ops would introduce (then `applicable: false`). The proposal is cached server-side for 15 minutes keyed by `id` (in-memory, bounded) and returned in full, so a stateless client can send it back.

**Phase 6 additions (Draft a room, §6.9.5b, FR-AST-15..17).** `Question.mode` is `"ask"` (default; everything above) or `"draft"`; any other value → 400. In draft mode `Question.room` is **required** and names the room (id, name or code) the drafted devices are added to — missing or unknown → 400 `{"error": …, "code": "room_required"}` — and `question` is the room description. The answer keeps the §5.10 shape (`intent.type == "draft"`, `paths`/`checks` empty, `summary` = "Drafted **n devices** and **m connections** for **Room**." or the apology when nothing was recognised) and gains

```json
"draft": {"recognised": [{"text": "X32", "count": 1, "kind": "console", "label": "Behringer X32", "template": "behringer-x32"},
                         {"text": "S16 stage box", "count": 1, "kind": "stage_io", "label": "Behringer S16", "template": "behringer-s16"},
                         {"text": "ULXD wireless", "count": 4, "kind": "wireless_rx", "label": "Shure ULXD4D", "template": "shure-ulxd4d"}],
          "unknown": ["frobnicator 9000"],
          "note": ""}
```

plus the usual `proposal` (note `"Drafted from your description"` on the deterministic path, the model's note on the tool path) when at least one device was recognised; `suggestion` is never present in draft answers. `draft.note` is also appended to `notes`. `confidence` is `high` when the proposal is applicable and nothing was unknown, `medium` with unknowns, `low` without a proposal. Applying is the unchanged `POST …/assistant/apply`.

#### 5.10.1 `POST /api/v2/projects/{name}/assistant/apply` (editor)

Body `{"id": "pp-…"}` (cached proposal) or `{"proposal": {…as returned…}}`, plus optional `base_revision` (default: the current revision). The ops go through the same commit path as `/changes` (`project.apply_changes`, history source `assistant`, summary `Assistant: <note>`), so the result is one normal, undoable revision and the Phase 2 editing lock applies (423 `locked`). Response `{"revision", "applied": <op count>, "summary": [...], "rebased", "problems", "id"}` with `ETag: "r<revision>"`. Errors: 400 missing / malformed proposal or op, 403 viewer, 404 unknown or expired `id`, 409 conflict (as `/changes`), 422 validation, 423 locked.

#### 5.10.2 Inventory photo import (FR-INV-14..16; tag `inventory`)

| Method | Path | Role | Body / result |
|---|---|---|---|
| GET | `/api/v2/projects/{name}/inventory/photo-import` | viewer | `{available, reason, message, destination, role_required, limits}`. `reason` (first that applies): `not_configured`, `disabled` (admin opt-in off), `project_off` (`settings.assistant.llm` false), `images_unsupported` (provider without image input), `role`, `locked`; `null` when available. `destination` = `{provider, label, model, host, local, supports_images}` (`model` is `vision_model` or the model; `local` for loopback, private, link-local, `localhost`, `.local`, `.lan`). `limits` = `{max_images 4, max_image_mb 4, max_total_mb 10, max_items 60, max_quantity 500}`. |
| POST | `/api/v2/projects/{name}/inventory/photo-import` | editor | `{images: [{name?, data: data URL or base64}], consent: {accepted: true, provider, model, host, nonce, plain_text?}, hint?, room?}` (`nonce`: one-time id, 8–80 of `A-Za-z0-9_-`, claimed with the shared `llm.images.claim_consent` like documentation import, so a reused consent is 409 `consent_used` in every worker and never reaches the provider or the daily cap) → `{items, document, note, destination, usage, room}`. Images: JPEG, PNG, WebP or GIF by magic bytes. Errors: 400 `no_images` / `too_many_images` / `bad_image` / `consent_required` / `not_configured`, 403 `disabled` / `project_off` / `forbidden` (below `photo_import_role`), 404 unknown room, 409 `destination_changed` (`details.destination`), 413 `too_large`, 415 `unsupported_format`, 422 `images_unsupported` / `tools_unsupported`, 423 `locked`, 429 `cap`, 502 `upstream` / `bad_response`, 504 `timeout`. Exactly one model call per request (`propose_inventory_items`, `tool_choice` forced, temperature 0), counted against the cap; a server that rejects tools gets 422 `tools_unsupported` and is not retried; the user may send again with `consent.plain_text: true`, which makes one call without tools (JSON in the text). Each item: `{name, manufacturer, model, kind (vocab.KINDS, else other), quantity (1–500, ≥ serials/tags), serials, asset_tags, vendor, unit_cost, currency (ISO 4217), purchase_date (YYYY-MM-DD), po, notes, condition, confidence high\|medium\|low, source receipt\|nameplate\|label\|other}`; receipt-level `document {vendor, date, po, currency}` fills blanks. |
| POST | `/api/v2/projects/{name}/inventory/photo-import/apply` | editor | `{items, room?, status? ("", spare, planned), base_revision?}` → `{revision, applied, devices: [ids], units, summary, ops, rebased, problems}` with `ETag`. `put` ops on `devices` (id = slug of the name, `-2`, `-3`… on collision; identified units named `Name 1..n` when an item yields more than one device; `ports: []`; `count` only when > 1; `inventory` serial, asset_tag, vendor, cost, currency, purchase_date, po, notes, condition) through `project.apply_changes`, summary `Photo import: n device(s)`, source `photo-import`. Errors: 400 `no_items` / `missing_name` / `bad_enum` / `too_many` (> 500 devices), 403 viewer, 423 `locked`. No images are accepted here. |

#### 5.10.3 Documentation import (FR-IMP-14..18; tag `imports`)

| Method | Path | Role | Body / result |
|---|---|---|---|
| GET | `/api/v2/projects/{name}/doc-import` | viewer | `{local: {available, reason, message}, assistant: {available, reason, message, destination, role_required}, capabilities: {pdf_text, pdf_pages}, formats, limits}`. `local.reason`: `role` (viewers), `locked`. `assistant.reason` (first that applies): `not_configured`, `disabled` (admin opt-in `doc_import` off), `project_off`, `role` (below `doc_import_role`), `locked`; `destination` as §5.10.2 (shown before any send). |
| POST | `/api/v2/projects/{name}/doc-import/inspect` | editor | `{files: [{name, data: data URL or base64}], thumbs?}` → `{files: [{name, kind (csv, xlsx, text, pdf, image, vwx, xls, ods, numbers, dwg, unknown), bytes, local, assistant, notes, problem? {code, message, help[]}, page_count, pages: [{n, chars, snippet, thumb?}], sheets: [{name, rows, cols, header, shape}], rows, cols, header, shape, lines, preview}]}`. No model, no write. Thumbnails (24 dpi PNG) for the first 24 pages when a rasteriser exists. |
| POST | `/api/v2/projects/{name}/doc-import/read` | editor | `{mode: local\|assistant, files: [{name, data, pages?: [n], sheets?: [name]}], room?, hint?, consent?}` → `{devices: [{key, name, kind, manufacturer, model, count, room, note, sources, confidence, existing?, template?, template_label?}], connections: [{key, from: {device, port}, to: {device, port}, medium, tag, label, type, source, confidence}], notes, unknown, read, mode, room, base_revision}` (+ `destination`, `usage` for the Helper). `pages` (1-based) / `sheets` limit what is read and sent; `[]` reads none. Helper: `consent = {accepted: true, provider, model, host, nonce (8–80 of [A-Za-z0-9_-], single use: claimed as an exclusive marker in `<FATHOM_DATA>/tmp/consents/`, so every worker process agrees; markers expire after 6 h), scope}` where `scope = {files: [{name, bytes, pages?, sheets?}], room, hint}` exactly as the server derives it from the request (`doc_import.scope_of`, mirrored by `doc-import-core.scopeOf`; fixture `tests/fixtures/doc_import_scope.json`). One model call (`propose_documentation`, `tool_choice` forced, temperature 0); no retry. Errors: 400 `no_files` / `too_many_files` / `bad_file` / `bad_pages` / `bad_sheets` / `consent_required` / `too_many_pages` / `not_configured` / `bad_enum`, 403 `disabled` / `project_off` / `forbidden`, 404 unknown room, 409 `destination_changed` / `scope_changed` (`details.scope`) / `consent_used`, 413 `too_large`, 422 `nothing_to_send` / `images_unsupported`, 423 `locked`, 429 `cap`, 502 `upstream` / `bad_response`, 504 `timeout`. Nothing is saved; the bytes are dropped when the request ends. |
| POST | `/api/v2/projects/{name}/doc-import/apply` | editor | `{devices: [{name, existing?, template?, kind, manufacturer, model, count, room, note}], connections: [{from: {device, port}, to: {device, port}, medium, tag, label, type}], room?, status? ("", planned, …), files?: [names], base_revision?}` → `{revision, applied, devices: [ids], cables: [ids], skipped, summary, ops, rebased, problems}` with `ETag`. Devices with `existing` are linked; others get a slug id and are instantiated from `template` when given; connection ends resolve by selected name or existing name / id / alias; summary `Import documentation: <files> (n devices, m connections)`, source `import`. Errors: 400 `no_items` / `missing_name` / `bad_enum` / `too_many`, 403 viewer, 404 room, 423 `locked`. |

#### 5.10.4 Look up a new model (FR-LIB-11; tag `library`)

| Method | Path | Role | Body / result |
|---|---|---|---|
| GET | `/api/v2/library/lookup` | viewer | `{available, reason, message, destination, role_required (editor), sends: [manufacturer, model, note], limits, categories}`. `reason`: `not_configured` (no language model; `message` says so and points to *Settings › Assistant* or adding the model by hand), `role` (viewers); `null` when available. `destination` = `{provider, label, model, host, local}` or `null`. `categories` = `asset_types.as_dict()` categories with their spec fields. Never contacts the provider. |
| POST | `/api/v2/library/lookup` | editor | `{manufacturer, model (1–120 chars each), note? (≤ 500), force?, plain_text?}` → `{draft, warnings, problems, recognised, confidence high\|medium\|low, destination, usage, ai_suggested: {provider, model, host, at}}`. Only the configured provider, base URL, model and key are used; other body fields are ignored. Exactly one model call (`propose_model`, `tool_choice` forced, no `temperature` or `top_p` so reasoning models accept it, at least 1800 output tokens and 60 s), counted against the daily cap; the user message is `Manufacturer: …` and `Model: …` lines plus `Note from the user: …`. Without `force`, a library match scoring ≥ 0.85 is 409 `exists_in_library` with `details.matches` and nothing is sent. Nothing is saved. Errors: 400 `missing` / `not_configured`, 403 `forbidden`, 409 `exists_in_library`, 422 `tools_unsupported` (not retried; send again with `plain_text: true` for one call without tools, JSON in the text), 429 `cap`, 502 `upstream` / `bad_response`, 504 `timeout`. |
| POST | `/api/v2/library/lookup/save` | editor | a template (§4.5) → 201 the saved global custom template (`<data>/library/<id>.json`) with `ai_suggested` stamped and the `ai-suggested` tag (§4.5.2). Errors: 400 not an object, 409 `exists` (`details.suggested_id`), 422 `invalid` (`details.problems`). |

### 5.11 Search hit shape

```json
{"kind": "device|port|cable|interface|network|room|rack|floorplan|attachment|page",
 "id": "atem-mini", "device": "atem-mini", "port": null,
 "title": "ATEM Mini", "subtitle": "Blackmagic Design ATEM Mini Pro · Main Auditorium",
 "room": "main", "score": 100, "match": "name", "status": "installed"}
```

For ports `id` = `<device>:<port>`; cables `id` = cable id; interfaces `id` = `<device>/<interface>`; networks `id` = network id (`device`/`port` null, `room` `""`, subtitle `VLAN <n> · <subnet>` without missing parts; matches name, id, vlan, subnet, protocol); pages `id` = slug (matches title, slug, summary, tags, headings and body text). `status` is always present: the device status for devices, the page status for pages, `""` for other kinds. Kinds sort per FR-SRCH-04 (`fathom.search.KIND_ORDER`). A whole query is matched against each field value, so `vlan 20` finds no network; offline (`model-core.searchLocal`) there are no page hits.

### 5.12 v1 endpoints (kept)

| v1 route | v2 behavior |
| --- | --- |
| `GET /` | serves new `static/app.html` (SPA); `?p=<name>` handled client-side |
| `GET /healthz` | unchanged `{"ok": true, "version"}` |
| `GET /api/meta` | v1 keys (`version, kinds, media, brands, import_kinds, default_columns, samples, chrome, auth, public_view, max_upload_mb`) with new vocab content |
| `GET /api/projects` | unchanged shape (`name, org, title, cards, updated, builds`); `cards` = device count |
| `POST /api/projects` | unchanged; creates a v2 project |
| `GET /api/projects/<n>` | `{"name", "data": schema.to_v1_dict(doc), "problems": [str…], "exports", "builds", "schema": 2, "v1_expressible": bool}` where `to_v1_dict` = `flow_project(doc).to_dict()` |
| `PUT /api/projects/<n>` | if stored doc is v1-expressible: `doc = migrate(body)` keeping `imports` if absent (v0.2 rule) → saved as a new revision (source `put`, author, no If-Match needed); else 409 `v2_required` |
| `DELETE /api/projects/<n>?confirm=` | admin; unchanged |
| `POST /api/projects/<n>/imports?kind=&node=&folder=` | same as v2 import with `device=node`; response v1 shape `{"ok", "kind", "path", "summary"}` |
| `DELETE /api/projects/<n>/imports?path=&delete=1` | removes the import with that path |
| `GET /api/projects/<n>/inspect?path=&kind=` | unchanged |
| `GET /api/projects/<n>/trace?from=&to=` | unchanged (card-level, `describe_path` strings) |
| `POST /api/projects/<n>/build`, `GET …/builds`, `DELETE …/builds/<run>` | unchanged shapes (build now includes v2 extras) |
| `GET /p/<n>`, `/p/<n>/diagram.svg`, `/p/<n>/patch-sheet.csv`, `/p/<n>/project.json` | unchanged (default room); `project.json` returns the v2 doc |
| `GET /builds/<n>/<run>/<file>` | unchanged (now also nested paths) |

### 5.13 Viewer, static and PWA routes

| Method | Path | Role | Response |
| --- | --- | --- | --- |
| GET | `/p/<n>/rooms` | viewer | room index HTML |
| GET | `/p/<n>/r/<room>` | viewer | room map HTML (`render_html` with nav) |
| GET | `/p/<n>/r/<room>/diagram.svg` | viewer | room map SVG |
| GET | `/p/<n>/r/<room>/patch` | viewer | read-only patch table HTML |
| GET | `/p/<n>/d/<device>` | viewer | device page HTML; its Rack line links to `../rk/<rack>` (carrying `?share=<token>` when the page was opened with a valid `?share=` or through `/s/<token>/`) |
| GET | `/p/<n>/rk/<rack>` | viewer (page `viewer`) | rack page HTML (`render_rack.rack_page_html(doc, project, rack, base=<script root>/, share=…, link_style="viewer")`, CSS prefix `rv-`, print stylesheet): header (name, room, U, width, form factor; nav to the room map, All rooms, and *Open in editor* only without a share), facts (room, location, row, units with numbering and start, width, form factor, depth, empty weight), totals cards (space, weight vs max load, power vs limit, contents; over a limit styled `.rv-over`) and an overlap warning, the front and rear elevations as two `rack_svg` calls with image `href`s under the app root, the device list top-down (`U<top>–<bottom>`, shelf/cell, half depth), accessories, Markdown notes and a QR. 404 unknown rack. **Share links**: `share` = a valid `?share=` token, else the token of a `/s/<token>/rk/<rack>` path; with a share, links go through the `s/<token>/…` mirror and the QR is inlined (anonymous visitors cannot call the QR API) from `settings.public_url` / `FATHOM_PUBLIC_URL`, omitted when neither is set; without a share the QR is `<img src="api/v2/projects/<n>/qr/rack/<rack>.svg">`. Overlay (`auto`) devices are listed without links |
| GET | `/c/<code>` | viewer | the short link printed on device labels (FR-INV-09; `<code>` = `XXXX-XXXX` or `XXXXXXXX`, any case): 302 to `/#/<project>//devices/<device>` when the caller is an editor or admin of that project, else to `/p/<project>/d/<device>`; unknown code → 404 HTML page |
| GET | `/p/<n>/sop` | viewer | published procedures index (`render_html.render_sop_index`): tree order, kind / review-due badges, ≥44 px rows |
| GET | `/p/<n>/sop/<slug>` | viewer | chrome-free SOP page (`render_html.render_sop_page`, §5.15): published pages only (drafts/archived → 404), the pages-API payload rendered with relative refs (`../d/<id>`, `../r/<id>`, `../sop/<slug>`, `../files/<att>/<name>`), phone-first (17 px body, sticky "Applies to", collapsible contents, tap-to-toggle checklist kept in `sessionStorage` under the app's key, tap-to-zoom images, prev/next, Print button), no edit controls, inline CSS/JS only (`static/css/sop.css` is inlined). Through a `scope: "sop"` share link device/room refs render as plain chips. |
| GET | `/p/<n>/files/<att>/<filename>` | viewer | attachment (same as `/api/v2/…/files/…`) so share links can mirror images embedded in pages |
| GET | `/s/<token>/…` | public (valid token) | P1 mirror of `/p/<project>/…` read-only; honours the share `scope` (§5.6) |
| GET | `/static/<path>` | public | files under `fathom/static/` with extensions `.html .js .css .json .svg .png .webmanifest .txt .webp` (`.webp` as `image/webp`; the server also registers it with `mimetypes`), every path segment matching `^[A-Za-z0-9][A-Za-z0-9._-]*$`; rack images live under `static/rack-images/<vendor>/` (§4.5.1); `.js` served as `text/javascript; charset=utf-8`; containment check; `dev/` harness files served only when `FATHOM_DEV=1` or the request comes from loopback |
| GET | `/sw.js` | public | `fathom/static/sw.js`, `Service-Worker-Allowed: /` (scope = app root) |
| GET | `/manifest.webmanifest` | public | `application/manifest+json` |
| GET | `/favicon.ico`, `/apple-touch-icon.png` | public | icons from `fathom/static/icons/` |
| GET | `/api/openapi.json` | public | OpenAPI 3.1 |
| GET | `/api/docs` | public | HTML endpoint reference |

`?scene=<sid|base>` on `/p/<n>`, `/p/<n>/r/<room>`, `…/diagram.svg`, `…/patch` and `/p/<n>/d/<device>` (and through `/s/<token>/…`) renders that scene read-only (`scenes.apply`, FR-SCN-07): the org eyebrow and `<title>` carry a *Scene: <name>* caption; nothing is written; an unknown scene answers 404.

### 5.14 OpenAPI

`openapi.build_spec(routes, version) -> dict`: `openapi: "3.1.0"`, `info {title: "Fathom API", version}`, `servers: [{"url": "./"}]`, `components.securitySchemes {basic: http basic, session: apiKey cookie fathom_session}`, `components.schemas` (`Doc` → `$ref` to `/api/v2/schema.json`, `Op`, `Problem`, `Hit`, `Answer`, `Error`, `Floorplan`, `Attachment`, `Import`, `User`, `Page`, `PagePreview`, `PageMove`, …, and for racks `RackImport` (`text`, `zip_b64`, `url`, `room`, `apply`, `base_revision`), `RackImportPreview`, `RackImportApplied`, `RackFromTemplate`, `RackCreated`, `RackTemplate`, `RackTotals`, `NetboxImport`), and one `paths` entry per registered route (path params converted from regex groups to `{name}`), each with `summary`, `tags`, `x-fathom-role`, `requestBody` (when declared) and `responses` including the error codes of §5.1. A route body name without a component schema is emitted as `{"type": "object"}`. Per handler (`openapi.py` tables):
- `_QUERY` documents query parameters: `share` on the rack viewer page; `face`, `images`, `annotate` on the rack SVG; `share`, `ecl`, `scale` on the rack QR; `q`, `discipline`, `kind`, `project`, `source`, `ids`, `rack` on `GET /api/v2/library`; `project` on the NetBox export.
- `_OK_TYPES` gives the non-JSON 200 bodies: `text/html` (rack viewer page), `image/svg+xml` (rack SVG, rack QR), `application/yaml` (NetBox export).
- `_OK_SCHEMAS`: totals → `RackTotals`; import → one of `RackImportPreview` / `RackImportApplied`; rack templates → `{templates: [RackTemplate]}`.
- `_CREATED`: `POST …/racks/from-template` (`RackCreated`) and `POST /api/v2/library/import/netbox` (`Template`) document **201** instead of 200.
- `_ENGINE_ROUTES` (rack viewer page, rack SVG, totals, import, rack templates, from-template, both NetBox routes) also list 501 `not_available`.

`/api/docs` renders a table of method/path/role/summary grouped by tag.

### 5.15 SOP pages (`fathom/markdown.py`, server section "SOP pages")

Pages are stored in `pages[]` (§4.3.15) and edited like any collection (`/changes` ops; the app commits `put` ops so undo, offline queueing and history work unchanged). The API adds page-shaped reads and conveniences. Rendering happens **only on the server**: `markdown.render(text, resolver) -> {html, toc, refs, missing, tasks}` implements a stdlib Markdown subset — ATX headings (ids `h-<slug>`), paragraphs, hard breaks, `**bold**`/`*em*`/`~~del~~`/`` `code` ``, fenced code, nested ordered/unordered lists, task lists (`- [ ]` → `<li class="md-task"><label><input type="checkbox" data-task="n">…`), GFM tables (wrapped in `<div class="md-table">`), blockquotes, callouts `> [!NOTE|TIP|IMPORTANT|WARNING|CAUTION] title`, rules, links, bare/angle autolinks, images, and Fathom refs `[[device:<id>|label]]`, `[[room:<id>]]`, `[[page:<slug>]]` plus `![alt](att:<attachment id>)` images. Raw HTML is always escaped; the output passes through an allow-list sanitizer (`markdown.sanitize`) that drops scripts, event handlers, `style`, non-checkbox inputs and any `href`/`src` whose scheme is not http(s)/mailto/tel/relative (`markdown.safe_url`). Unresolved refs render as `<span class="md-missing" data-ref="kind:id">` and are listed in `missing`.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/projects/{name}/pages` | viewer | `{pages: [summary…], revision}` sorted by parent then `order`. Filters `?device=`, `?room=` (backlinks: explicit lists ∪ body refs), `?status=`, `?kind=`. Summary = page fields without `body` plus `summary`, `children` (count). |
| POST | `/api/v2/projects/{name}/pages/preview` | editor | `{body}` → `render()` result (1 MB cap → 413). |
| GET | `/api/v2/projects/{name}/pages/{slug}` | viewer | `{page, html, toc, tasks, missing, links: {devices: [{id,name,room,kind}], rooms, pages}, backlinks: [{slug,title}], breadcrumbs, children, prev, next, revision}`. `prev`/`next` are siblings in `order`. |
| PUT | `/api/v2/projects/{name}/pages/{slug}` | editor | Upsert: body carries page fields (not `id`). Creates (201) with `pg-` id, `created`, `owner`, `status: draft`, `kind: sop`, `order` = last sibling + 1; else 200. Optional `base_revision` → conflict semantics of `/changes`; otherwise a server op. Errors: 400 `bad_slug`/`missing_field`/`bad_enum`/`bad_type`/`dangling_ref`/`page_cycle`, 409 `duplicate_slug`. Returns the GET payload + `problems`; `ETag`. |
| DELETE | `/api/v2/projects/{name}/pages/{slug}` | editor | A page with children is archived (`status: archived`), a leaf is removed. `{archived, revision}`. |
| POST | `/api/v2/projects/{name}/pages/{slug}/move` | editor | `{parent, before, order}`; cycle check; siblings renumbered 1..n. |
| GET | `/api/v2/projects/{name}/pages/{slug}/versions` | viewer | `{versions: [{revision, time, author, summary, source}]}` — the history entries whose touched refs include `pages/<id>`, newest first. |
| GET | `/api/v2/projects/{name}/pages/{slug}/versions/{rev}` | viewer | The page as it was at `rev`, rendered (GET shape + `current_revision`). |
| POST | `/api/v2/projects/{name}/pages/{slug}/restore/{rev}` | editor | Puts the page content of `rev` back as a new revision, keeping today's `id`, `slug`, `parent`, `order`, `created`. |
| GET | `/api/v2/projects/{name}/qr/page/{slug}.svg` | viewer | QR code (`?ecl=`, `?scale=`) for the public page: `<public base>/p/<n>/sop/<slug>`, or `<public base>/s/<token>/sop/<slug>` with `?share=<token>` (404 `share_missing` if the token is not this project's). Public base as FR-EXP-04 (409 `no_public_url` when unknown). Only published pages (409 `not_published`). |
| GET | `/api/v2/projects/{name}/qr/pages.html` | viewer | Printable QR sheet (`render_html.render_sop_qr_sheet`): one label (code, kind, title, URL) per published page, tree order; `?room=<id>` keeps pages that apply to the room (explicit `rooms` ∪ body refs; 404 for an unknown room); `?share=<token>` as above. |

Ref hrefs produced by the server are fallbacks for chrome-less pages (`p/<project>/d/<device>`, `p/<project>/r/<room>`, `#/<project>/*/sop?page=<slug>`, `api/v2/projects/<project>/files/<att>/<name>`); the app intercepts clicks on `a[data-ref]` and opens the inspector / navigates instead. A resolver may also return `{"href": "", "label"}` for a ref that is known but not navigable (procedures-only share links): it renders as `<span class="md-ref md-ref-<kind>" data-ref=…>` without `md-missing`. `render_html.sop_link_resolver(doc, device=, room=, page=, attachment=)` builds resolvers for the public pages (relative hrefs) and for builds (`devices/<id>.html`, `rooms/<id>/index.html`, `#sop-<slug>`, `files/<att>/<name>`).

**Report section.** `export.write_build` adds a "Standard operating procedures" section to `report.html` (hence `report.pdf`) when the project has published pages: `render_html.render_sop_report_section` renders them in tree order (`render_html.sop_tree`), each page as `<article class="sop-report-page" id="sop-<slug>">` starting on a new printed page with title, kind, "Applies to", review-due / updated line, summary and the `.md` body (checkboxes unticked, `disabled` look). Images referenced as `att:` are copied to `files/<att>/<name>` in the run folder; `static/css/sop.css` is inlined via `render_report(extra_css=…)`. A build scoped to some rooms keeps only pages that apply to those rooms or to no room. Drafts and archived pages never appear.

### 5.16 Problem reports, checklist completion, offline bundle (server section "problem reports")

Every SOP page — in the app, under `/p/<n>/sop/<slug>` and through share links — has a **Report a problem** button opening a phone-first bottom sheet (`render_html._report_sheet` + `SOP_REPORT_JS` on server pages; `views-sop.js reportSheet` in the app): the devices the page applies to (pre-selected when there is exactly one), a short description, an optional name (anonymous channels), an optional photo (`<input type=file accept=image/* capture=environment>` → the phone camera), and for editors in the app an optional new device status. The sheet posts `multipart/form-data` (or JSON) and always creates a `problems[]` entry (§4.3.16); when `settings.problem_email` is set it also offers a `mailto:` built from the form, which is the only channel in the offline bundle and the fallback when the POST fails.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| POST | `/api/v2/projects/{name}/problems` | viewer | Body `ProblemReport` (`text`, `device`, `page`, `name`, `device_status`, `kind`) as JSON or multipart with a `photo` part (images only, 400 `bad_type`). 201 `{problem, noted, revision}` (+ `forwarded` for suggestions). Channel `app`. For **editor+** callers with a `device`, the device additionally gets a timestamped line appended to `note` (`[YYYY-MM-DD HH:MM user] Problem: <text>`, `Suggestion: <text>` for suggestions) and, with `device_status`, a new `status` (§4.3.5 enum, 400 `bad_enum`; ignored for suggestions); `noted: true`. 400 `missing_field` (empty text), `dangling_ref` (unknown device/page), `bad_enum` (unknown `kind`). One revision, history source `problems`. |
| GET | `/api/v2/projects/{name}/problems` | viewer | `{problems: [...], open, open_suggestions, revision}`, newest first; filters `?status=`, `?device=`, `?page=`, `?kind=problem\|suggestion`. `open` counts open problems (entries without a `kind` count as problems), `open_suggestions` open suggestions. Each entry adds `device_name`, `page_title`, `photo` (relative file URL) when resolvable. |
| GET | `/api/v2/suggestions` | admin | Server-wide `{items: [{project, …problem entry…}]}` of every `kind: suggestion` entry across live (non-trashed) projects, newest first. |
| PATCH | `/api/v2/projects/{name}/problems/{pid}` | editor | Body `ProblemPatch` `{status, note}`; `resolved` sets `resolved`/`resolved_by`, `open` clears them. 404 unknown, 400 `bad_enum`. |
| POST | `/p/{name}/problems` | viewer | Same as the API POST, channel `public`; never touches the device (an anonymous or viewer channel). Reporter = typed `name`, else the login (not the implicit local admin), else `anonymous`. |
| POST | `/s/{token}/problems` | public | Same through a share link (any scope), channel `share`. 404 for unknown tokens. |
| POST | `/api/v2/projects/{name}/pages/{slug}/complete` | editor | Appends `{at, by}` to `page.completions` (last 20 kept). `{completion, completions, revision}`. |
| GET | `/api/v2/projects/{name}/sop/bundle.zip` | editor | `export.sop_bundle_zip`: standalone offline copy of the **published** pages (`<project>-procedures/index.html`, `pages/<slug>.html`, `files/<att>/<name>` for embedded images). The same renderers as the public pages with CSS/JS inlined, no manifest/service worker (works from `file://`), relative page links (`page_href`), device/room chips as plain text, an "Offline copy from <stamp>" banner, sessionStorage checklists, and the report sheet as mailto-only when `problem_email` is set. CLI: `fathom sop-bundle <project> [-o out.zip | -o folder]`. |

**Suggest an improvement (FR-USER-13).** A problem report with `kind: "suggestion"` (stored on the entry; absent or `"problem"` = a problem) is an improvement idea rather than a fault: same storage, resolve / reopen and photo handling, but the device status is never changed and the note line reads `Suggestion:`. When `settings.suggest_url` (http(s), validated) or the env `FATHOM_SUGGEST_URL` is set, the server additionally POSTs `{"project", "kind", "text", "name", "device", "page", "url"}` as JSON (`urllib.request`, 5 s timeout) to that URL after the report is stored — `url` is the public link to the device, the page or the project (`settings.public_url` / `FATHOM_PUBLIC_URL` / request origin). Forward errors are logged and ignored; the response says `"forwarded": true|false`. Admins see every suggestion at `GET /api/v2/suggestions`.

**App surfaces.** `views-sop.js`: the page has the report button under the body and in the ⋯ menu; the tree head shows an "N open" badge and a ⋯ menu with **Problems** (list view `#/<p>/<room>/sop?problems=1`: open first, device / page chips, photo, Resolve / Reopen for editors) and **Download offline bundle** (editors); the page menu adds **Mark complete**, **Reset checklist**, **Download offline bundle** and, for archived pages, **Restore page**. Checklist progress reads "n of m done"; **Mark complete** ticks everything and, for editors, calls `/complete` (the footer then shows "Last completed <date> by <user>"); for viewers and on public pages it is session-only (`sessionStorage` key `fathom.sop.done.<project>.<slug>`, shown as "Marked complete at <time> on this device"). `inspector.js`: a device with open reports shows a red "⚠ N open" badge in its header (tap → the **Problems** section, which lists the device's reports with Resolve / Reopen) and hides archived pages from the "Procedures" section for read-only users. Settings (`views-admin.js`) exposes `problem_email`.

**Starter templates and review badges (app).** `views-sop.js` offers templates on page create (System power-up, System shut-down, Troubleshooting: no audio, Troubleshooting: no video, Weekly checks); when the page is started from a device the `{{device}}` placeholders become `[[device:<id>]]`. `reviewState(page)` → `"overdue"` / `"soon"` (≤30 days) drives the `sop-badge-due` / `sop-badge-soon` badges in the tree, page header and server-rendered pages. The page menu has Print (`window.print()`, print CSS in `sop.css`) and QR label (dialog: code, link choice — project viewer or a share link, "New procedures-only link" creating a `scope: "sop"` share, URL, Open SVG / Open public page, QR sheet per room); the editor topbar has the same QR label action for published pages.

### 5.17 Gallery folders, Move to, access and Make signed-in only (`fathom/gallery.py`, server section "gallery folders")

FR-GAL-01..04, 06. Folder routes carry no project, so their role is the server-wide one; project routes use the effective role on that project (§5.2). Errors: 400 `bad_request` / `bad_type`, 404 `not_found`, 409 `exists` / `too_many`.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/folders` | viewer | `{folders: [{id, name, created, by, count}]}` sorted by name; `count` = live projects filed there. |
| POST | `/api/v2/folders` | editor | Body `Folder` `{name, id?}` → 201 `{folder}`. 409 `exists` for a duplicate name (case-insensitive) or an `id` in use; `id` (`f-<8 hex>`, else 400) recreates a deleted folder under its old id (gallery Undo, FR-GAL-06). |
| PATCH | `/api/v2/folders/{fid}` | editor | Body `Folder` → `{folder}`. |
| DELETE | `/api/v2/folders/{fid}` | editor | Needs editor on every project in the folder (403 names the others). `{ok, unfiled: [project…]}`; those projects go back to No folder, none is deleted. |
| PUT | `/api/v2/projects/{name}/folder` | editor | Body `ProjectFolder` `{folder}` (`""` = No folder) → `{name, folder}`. No revision; allowed while editing is locked. |
| GET | `/api/v2/projects/{name}/access` | editor | `Access` (FR-GAL-03). Usernames only for admins. |
| POST | `/api/v2/projects/{name}/make-private` | editor | Revokes every share link, keeps them for Undo → `{revoked: [share…], access}`; idempotent. 409 `auth_off` (sign-in off) or `public_view` (`FATHOM_PUBLIC_VIEW=1`) with the reason. |
| POST | `/api/v2/projects/{name}/make-private/undo` | editor | Restores the kept links → `{restored: [token…], access}`; 409 `nothing_to_undo`. |

### 5.18 Members only (server section "members only")

FR-ACC-01..05. Admin only; the effective role on a members-only project is described in §5.2.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/projects/{name}/members-only` | admin | `MembersOnly` `{project, members_only, at, by, supported, blockers: [{code, reason}], members: [{username, role, disabled}], admins: {count, names}, non_members, active_links, auth_enabled, public_view, offline_note}`. `members` = non-admins with a role set for this project; `blockers` codes `auth_off`, `active_links`. |
| PUT | `/api/v2/projects/{name}/members-only` | admin | Body `MembersOnlySet` `{enabled: bool, confirm: "<name>"}` → `MembersOnly`. 400 `bad_type`, 400 `confirm` (name missing or different); turning on: 409 `auth_off`, 409 `active_links` (`details.active_links`). Turning off is never blocked and restores no link. |

While it is on, `POST …/shares` and `POST …/make-private/undo` answer 409 `members_only`; so does saving a room as a starter from it.

### 5.19 Equipment shelf (server section "equipment shelf", FR-SHELF)

Shelf routes need an inventory capability (FR-AIM-05; `inv:<cap>` in the Role column): reads `view`, writes `edit`, check-out / in `circulate`, purge `configure`. A per-project override never grants shelf rights. Callers without `financial` get items and history without financial fields (FR-AIM-06). List responses (`GET /api/v2/shelf`, `GET /api/v2/shelf/items`) are gzip-compressed when the client accepts it. Errors use the common shape; shelf-specific codes: `duplicate_unit`, `location_in_use`, `in_use`, `archived`, `serialized_quantity`, `over_allocated`, `double_booked` (the last two with `details: {quantity, allocated, available, requested}`), `bad_spec`, `not_deployable`, `not_ready`, `pool_checkout`, `checked_out`, `not_checked_out`, `disposal_pending`, `no_disposal_request`, `bad_ref`.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf` | inv:view | `{items, locations, totals: {items, units, allocated, installed, reserved, available, conflicts, archived, checked_out, overdue}, role, inventory_role, inventory_caps, conditions, location_kinds, categories: [{id, label, default_kind, fields: [{key, label, type, options?, unit?}]}], lifecycles: [{id, label}]}`; `?archived=1` includes archived items. Items carry `allocation`, `location_path`, `serialized`, `category`, `lifecycle`. |
| POST | `/api/v2/shelf/items` | inv:edit | Create (§4.14 fields). 201 the item. |
| GET | `/api/v2/shelf/items/{item}` | inv:view | One item with `allocation`. |
| PATCH | `/api/v2/shelf/items/{item}` | inv:edit | Partial update; `null` or `""` clears a field; `{archived: true}` archives. |
| DELETE | `/api/v2/shelf/items/{item}` | inv:configure | Purge. 409 `in_use` (`details.units`) while any project still places it; archive instead. 204. |
| POST | `/api/v2/shelf/items/{item}/checkout` | inv:circulate | `{person | to, user?, location?, due?, note?, force?}` → the item (FR-SHELF-11, FR-AIM-30); 409 `not_ready`. |
| POST | `/api/v2/shelf/items/{item}/checkin` | inv:circulate | `{location?, condition?, note?, damaged?}` → the item (FR-AIM-31); a kit also takes the return checklist (FR-AIM-23, §5.26). |
| GET | `/api/v2/shelf/me` | inv:view | FR-AIM-33 `{username, person: {id, name} | null, items: [{id, name, asset_tag, category, photo, since, due, overdue}]}`. |
| GET | `/api/v2/shelf/items/{item}/history` | inv:view | `{item, events}` newest first, `?limit=` 1–500 (default 200), redacted per FR-SHELF-12. |
| PUT | `/api/v2/shelf/locations` | inv:edit | `{locations: [Location]}` replaces the tree; 409 `in_use` (`details.locations`) when a removed location still holds stock. |
| GET | `/api/v2/shelf/items` | inv:view | FR-AIM-80 query → `{items, total, all, page, size, pages, sort}` (`total` matches the filters, `all` counts the archived scope before filters); items as in `GET /api/v2/shelf` (redacted without `financial`); ties sort by name, then tag. |
| GET | `/api/v2/shelf/dashboard` | inv:view | FR-AIM-81 `{counts: {assets, units, checked_out, overdue, disposal_requested, warranty_expiring, damaged, archived}, lifecycles: {id: n}, overdue: [{id, name, asset_tag, to, due}] (10 most overdue), today, locations, inventory_role, inventory_role_label, inventory_caps, projects (false for global role none), username, currency, library_edit (may save library models: global editor, or login off)}` over live items. |
| POST | `/api/v2/shelf/items/bulk` | inv:edit | `ShelfBulk` `{item, count \| serials}` → 201 `{items}`; events carry one `batch` id. |
| POST | `/api/v2/shelf/items/batch` | inv:edit | `ShelfBatch` `{ids, set, assign_tags?}` → `{updated, items}`; 400 `bad_ref` with `details.items` for unknown ids. |
| POST | `/api/v2/shelf/items/{item}/clone` | inv:edit | `{count?}` → 201 `{items}`; events carry `source`. |
| POST | `/api/v2/shelf/items/{item}/dispose` | inv:edit | `{method, reason?}` → the item; 409 `disposal_pending`, `checked_out`, `archived`. |
| POST | `/api/v2/shelf/items/{item}/dispose/decision` | inv:manage | `{approve, note?, date?}` → the item; 409 `no_disposal_request`, `in_use`. |
| POST | `/api/v2/shelf/items/{item}/damage` | inv:circulate | `{note?}` → the item. |
| GET | `/api/v2/shelf/items/{item}/files` | inv:view | FR-AIM-15 `{files}` newest first (invoices and receipts only with `financial`). Also `/api/v2/shelf/people/{person}/files`, `/api/v2/shelf/models/{tid}/files`, `/api/v2/shelf/contracts/{contract}/files` and `/api/v2/shelf/licenses/{license}/files`; 404 for an unknown record. |
| POST | `/api/v2/shelf/items/{item}/files` | inv:circulate (`?kind=damage`), else inv:edit | Multipart, one or more `file` parts, `?kind=` → 201 `{files}`. People and models: `POST /api/v2/shelf/people/{person}/files`, `/api/v2/shelf/models/{tid}/files` (inv:edit). |
| PUT | `/api/v2/shelf/items/{item}/photo` | inv:edit | `{att}` (one of its PNG / JPEG / GIF / WebP files) or `{att: null}` → the item; 400 `bad_ref`, `bad_type`. |
| GET | `/api/v2/shelf/files/{att}/{filename}` | inv:view | The file with `FILE_CSP` (images inline, the rest as attachments); 404 when hidden. |
| DELETE | `/api/v2/shelf/files/{att}` | inv:edit | 204; clears the asset's photo when it was this file. |
| POST | `/api/v2/projects/{name}/shelf/place` | editor on the project + inventory `view` | `{item, count?, room?, name?, status? (planned \| spare \| installed, default planned), force?}` → 201 `{device, value, revision, mode, allocation}` with `ETag`. One `/changes`-style revision (source `shelf`, summary "Placed X from the shelf"); 423 while the project is locked. |
| POST | `/api/v2/projects/{name}/shelf/unassign` | editor on the project + inventory `view` | `{device, mode?: unlink \| remove}` → `{device, item, mode, value (null after remove), revision, allocation}` with `ETag`. 404 unknown device, 409 `not_linked` (no `inventory.item`), 409 `device_in_use` (`details: {cables, markers, racked, contents, cards}`) for `remove`; 423 while locked. |
| GET | `/shelf/{item}` | inv:view | 302 to `/assets#/assets/<item>` (§6.18); 404 page for an unknown item. |
| GET | `/assets` | viewer (role `none` too) | The asset inventory page (§6.18). `GET /` sends a signed-in account with global role `none` here (302). |


### 5.20 Inventory catalog (FR-AIM-01..04)

Errors use the common shape; codes `exists`, `bad_ref`, `field_removed`, `field_type_change`, `field_taken`, `prefix_taken`, `category_in_use`, `value_removed`, `system_value`, `fixed_list`, `in_use`.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/catalog` | inv:view | `{categories: [{id, label, path, parent, top, depth, tracking, tracking_own, tag_prefix, tag_prefix_own, default_kind, builtin, retired, retired_own, fields, all_fields}], picklists: {name: {values, extensible}}, settings, manufacturers, vendors, departments, field_types, link_targets, tracking}` in tree order. |
| POST | `/api/v2/shelf/categories` | inv:configure | `{id, label, parent?, tracking?, tag_prefix?, default_kind?, fields?}` → 201 the category. |
| PATCH | `/api/v2/shelf/categories/{cat}` | inv:configure | Any of `label, parent, tracking, tag_prefix, default_kind, retired, fields` (the whole own field list). |
| PUT | `/api/v2/shelf/picklists/{pick}` | inv:configure | `{values: [{id, label, retired?}]}` → `{values}`. |
| PATCH | `/api/v2/shelf/settings` | inv:configure | Any of `tags {pad, separator, auto}`, `serialize_threshold`, `currency`, `checkout_days`, `overdue_grace_days`, `audit_days` → the settings. |
| POST | `/api/v2/shelf/{rec_kind}` | inv:edit | `rec_kind` ∈ `manufacturers, vendors, departments` → 201 the record. |
| PATCH | `/api/v2/shelf/{rec_kind}/{rec_id}` | inv:edit | Partial update → the record. |
| DELETE | `/api/v2/shelf/{rec_kind}/{rec_id}` | inv:edit | 204; 409 `in_use` (`details.count`). |

### 5.21 People (FR-AIM-07)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/people` | inv:view | `{people}` sorted by name; `?archived=1` includes archived people. |
| POST | `/api/v2/shelf/people` | inv:circulate | `Person` `{name, email?, phone?, department?, username?, notes?}` → 201 `{person}`; 409 `exists` (login taken). |
| PATCH | `/api/v2/shelf/people/{person}` | inv:edit | Partial update, `{archived: true}` archives → `{person}`; 404. |

### 5.22 Stock (FR-AIM-40..45)

Stock rows carry `levels {location: qty}`, `on_hand`, `low`, `low_total` and `low_at [{location, on_hand, point, qty}]`; without `financial` they and ledger lines drop the `inventory_access.FINANCIAL` keys.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/stock` | inv:view | `{items}` sorted by SKU; `?archived=1` includes archived; gzip when accepted. |
| POST | `/api/v2/shelf/stock` | inv:edit | `StockItem` → 201 the item; 409 `exists`. |
| GET | `/api/v2/shelf/stock/reorder` | inv:financial | FR-AIM-45 `{vendors: [{vendor_id, vendor, items: [{id, sku, description, uom, on_hand, point, order_qty, last_unit_cost, lead_time_days, low_at}]}]}`. |
| GET | `/api/v2/shelf/stock/{stock}` | inv:view | One item with its levels; 404. |
| PATCH | `/api/v2/shelf/stock/{stock}` | inv:edit | Partial update; `{archived: true}` archives. |
| DELETE | `/api/v2/shelf/stock/{stock}` | inv:configure | 204; 409 `in_use` once it has ledger lines. |
| POST | `/api/v2/shelf/stock/{stock}/tx` | inv:edit | `StockTransaction` → 201 `{tx, levels}`; 400 `bad_value` / `bad_ref`, 409 `insufficient_stock`, `no_change` (a count equal to on hand), `archived`, `already_reversed`. |
| GET | `/api/v2/shelf/stock/{stock}/ledger` | inv:view | `{item, transactions}` newest first, `?limit=` 1–5000 (default 500); reversed lines carry `reversed_by`. |

### 5.23 Labels and scan (FR-AIM-90, 91)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/t/{code}` | inv:view | Label link: 302 to `/assets#/scan/<id>`, or `/assets#/scan?code=<code>` when nothing matches (an app page: signed out, it goes through `/login?next=`). |
| GET | `/api/v2/shelf/resolve` | inv:view | `?code=` (a code or a `…/t/<code>` URL) → `{type: item \| stock, id}`; 404 `not_found`. |
| GET | `/api/v2/shelf/labels/presets` | inv:view | `{presets: [{id, label (Brady presets name the printer), width_mm, height_mm, margin_mm, continuous, printer, sheet}], default}`. |
| GET | `/api/v2/shelf/labels` | inv:view | `?items=<ids>&stock=<ids>&preset=&format=pdf\|zip\|csv&code128=1&skip=&extra=` → the file as an attachment; 400 `bad_value` (nothing asked, unknown preset or format, `skip` on a roll), `too_many` (over 1000), 404 `not_found`. |

### 5.24 Import and export (FR-AIM-82, 83)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| POST | `/api/v2/shelf/import/inspect` | inv:edit | Body `ImportUpload` `{name, data}` (base64 or a `data:` URL) → 201 `{id, name, kind, by, created, sheets: [{name, rows, header_row, columns: [{index, header, samples}], suggest: {entity: {col: field}}, entity}], fields: {entity: [{key, label, kind}]}, modes}`; 413 `too_many` over 10 000 rows, 415 `bad_file`, 422 `empty`. |
| POST | `/api/v2/shelf/import/preview` | inv:edit | Body `ImportRun` `{id, entity, sheet?, header_row?, mapping: {col: field}, mode?, date_order?}` → `{id, entity, sheet, header_row, mode, applied: false, counts: {create, update, skip, error}, rows: [{row, action, label, id?, changes?, messages?: [{field, message}]}], errors_csv}`; nothing is written. 404 for an unknown, expired or another user's upload; 403 for `models` without global editor. |
| POST | `/api/v2/shelf/import/apply` | inv:edit | As preview, saving the valid rows; `applied: true`. |
| GET | `/api/v2/shelf/import/{imp}/errors.csv` | inv:edit | The last run's problem rows: Row, Problem, then the original columns. |
| GET | `/api/v2/shelf/export/{ent}.{ext}` | inv:view | `ent` ∈ `assets, stock, people, locations`, `ext` ∈ `csv, xlsx`; assets take the `GET /api/v2/shelf/items` query (`page` / `size` ignored), stock and people `archived=1`; attachment `fathom-<ent>-<date>.<ext>`. |


### 5.25 Maintenance (FR-AIM-46, 50, 52)

Without `financial`, records drop `cost`, `vendor` and `vendor_id` and the totals drop `cost`.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/items/{item}/maintenance` | inv:view | `{item, records, totals {count, cost, downtime_days, last}, damage {note, at} \| {}, lamp {field, stock, sku, hours} \| {}}`; 404. |
| POST | `/api/v2/shelf/items/{item}/maintenance` | inv:edit | `MaintenanceRecord` → 201 the view plus `record`; 400 `bad_value` / `bad_enum` / `bad_ref` / `bad_date`, 403 (cost or vendor without `financial`), 404, 409 `stale`, `archived`, `insufficient_stock`, `lamp_issued` (changing a lamp change's type). |

### 5.26 Kits (FR-AIM-20..23)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/kits` | inv:view | `{kits}` (`kits.listing`, live kits by name). |
| GET | `/api/v2/shelf/items/{item}/kit` | inv:view | `kits.view`; 404, 409 `not_a_kit`. |
| PUT | `/api/v2/shelf/items/{item}/kit` | inv:edit | `KitContents {assets?, stock?}` (a missing key keeps its value) → the view; 400 `bad_value` / `bad_type` / `bad_ref`, 404, 409 `not_a_kit`, `archived`, `checked_out`, `nested_kit`, `in_kit`, `pool`. |
| POST | `/api/v2/shelf/items/{kit}/checkout` | inv:circulate | Also `leave_behind [ids]`; 409 `kit_not_ready` with `details.items`. |
| POST | `/api/v2/shelf/items/{kit}/checkin` | inv:circulate | Also `missing`, `mark_missing`, `damaged_items`, `stock`, `restock_location`; 400 `bad_ref` (ids that did not go out with the kit), 409 `insufficient_stock`. A child of a checked-out kit → 409 `in_kit`. |

### 5.27 Audits (FR-AIM-60..63)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/audits` | inv:view | `{audits}`: summaries (`location_name`, `counts`), open ones first, then newest. |
| POST | `/api/v2/shelf/audits` | inv:edit | `AuditStart {location, include_children?}` → 201 the view; 400 `bad_ref`, 409 `audit_open`. |
| GET | `/api/v2/shelf/audits/{audit}` | inv:view | The view (§4.23); 404. |
| POST | `/api/v2/shelf/audits/{audit}/scan` | inv:edit | `AuditScan {code}` → the view plus `scan`; 400, 404, 409 `audit_closed`, `too_many`. |
| POST | `/api/v2/shelf/audits/{audit}/complete` | inv:edit | `AuditComplete {move?, mark_missing?}` → the view; 400 `bad_ref` (not unexpected / found or not expected), 409 `checked_out`, `audit_closed`. |
| POST | `/api/v2/shelf/audits/{audit}/cancel` | inv:edit | → the view (`cancelled`); 409 `audit_closed`. |

### 5.28 Contracts and licences (FR-AIM-70..72)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/contracts` | inv:view | `{contracts}` by end date (open-ended last); `archived` (`1`, `only`), `within` (30 \| 60 \| 90; else 400), `expired=1`, `asset`. |
| POST | `/api/v2/shelf/contracts` | inv:edit | `Contract` → 201 the view; 400 `bad_enum`, `bad_date`, `bad_value`, `bad_ref`; 409 `too_many`. |
| GET | `/api/v2/shelf/contracts/{contract}` | inv:view | The view plus `history`; 404. |
| PATCH | `/api/v2/shelf/contracts/{contract}` | inv:edit | Partial `Contract` (also `archived`, `assets`) → the view. |
| GET, POST | `/api/v2/shelf/contracts/{contract}/files` | inv:view, inv:edit | Documents (FR-AIM-15). |
| GET | `/api/v2/shelf/licenses` | inv:view | `{licenses}`; the same parameters. |
| POST | `/api/v2/shelf/licenses` | inv:edit | `License` → 201 the view. |
| GET | `/api/v2/shelf/licenses/{license}` | inv:view | The view plus `history` (`key` only with `edit`); 404. |
| PATCH | `/api/v2/shelf/licenses/{license}` | inv:edit | Partial `License` → the view. |
| GET, POST | `/api/v2/shelf/licenses/{license}/files` | inv:view, inv:edit | Documents (FR-AIM-15). |
| GET | `/api/v2/shelf/items/{item}/coverage` | inv:view | `{warranty_until, contracts, licenses}` naming the asset (redacted as above); 404. |

### 5.29 Rack locations (FR-AIM-11..13)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/shelf/locations/{loc}/rack` | inv:view | The rack view (§4.25); 404 unknown, 400 `not_a_rack`. |

Positions are written with `PATCH /api/v2/shelf/items/{item}` `{rack_u: {u, face, height?} \| null}` (optionally with `location` in the same write); rack settings with `PUT /api/v2/shelf/locations` (409 `rack_in_use`).

### 5.30 Email notifications (FR-AIM-110..113)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/api/v2/me/notify` | any | `{email_enabled, account, allowed, email?, notify?}` (`account` false for FATHOM_AUTH users and with login off). |
| PATCH | `/api/v2/me/notify` | any | `NotifyPrefs` `{email, notify}` → as GET; 400 bad address or keys; 403 `no_account` without a users.json account. |
| POST | `/api/v2/shelf/notify/test` | inv:configure | `{to?}` (default your email) → the outbox row; 400 `no_address` / `bad_value`; 409 `email_off`. |
| POST | `/api/v2/shelf/notify/run` | inv:configure | `{dry_run?}` → `{ran, day, messages [{kind, to, subject, ok?, error?, body? (dry run)}], sent, failed}`; runs even if today's digest went out; 409 `email_off` unless a dry run. |
| GET | `/api/v2/shelf/notify/outbox` | inv:configure | `{config (no password), settings, last_digest, entries}` newest first (`limit`, default 100, at most 1000). |

`PATCH /api/v2/users/{username}` also takes `email` (empty clears it); `PATCH /api/v2/shelf/settings` takes `notify {hour, borrower_reminders, damage_to}`.


### 5.31 Two-step sign-in (FR-USER-20..24)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| POST | `/api/v2/session` | public | With MFA on: `{mfa_required: true, ticket}` and no cookie; otherwise `{user, mfa_enrol}` and the cookie. |
| POST | `/api/v2/session/mfa` | public | `MfaLogin {ticket, code}` → `{user, via: totp\|recovery, recovery_left}` and the cookie; 401 `bad_ticket` / `bad_code`; 429 `throttled`. |
| GET | `/api/v2/session` | public | Adds `mfa {enabled, required, enrol}` for users.json accounts. |
| GET | `/api/v2/me/mfa` | any | `{account, enabled, since, pending, recovery_left, required}`. |
| POST | `/api/v2/me/mfa` | any | Start enrolment → `{secret, uri, qr_svg}`; 403 `no_account`; 409 `mfa_on`. |
| POST | `/api/v2/me/mfa/confirm` | any | `MfaCode {code}` → `{enabled: true, recovery_codes}`; 400 `bad_code`; 409 `no_enrolment`. |
| POST | `/api/v2/me/mfa/recovery` | any | `MfaCode` (TOTP or recovery) → `{recovery_codes}` (replaces them). |
| DELETE | `/api/v2/me/mfa` | any | `MfaCode` → status; 409 `mfa_required_by_role`. |

`PATCH /api/v2/users/{username}` takes `mfa: false` (admin reset; `true` is 400 `bad_value`); user rows carry `mfa` (bool). `PATCH /api/v2/shelf/settings` takes `mfa {required_roles}` (a list of `admin`, `manager`, `technician`, `volunteer`, `read_only`). Every other route answers 403 `mfa_enrol_required` to an account that must enrol; Basic auth answers 401 `mfa_required` for an account with MFA on.


### 5.32 OIDC sign-in (FR-USER-25..29)

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| GET | `/auth/oidc/login` | public | `?next=<local path>` → 302 to the provider with the state cookie; 404 `oidc_off` when not configured; a provider failure → 302 `/login?sso_error=provider`. |
| GET | `/auth/oidc/callback` | public | The provider's redirect: 302 to `next` with the session cookie, or to `/login?sso_error=<code>`; clears the state cookie either way. |

`GET /api/v2/session` adds `sso {label, url}` when login is on and OIDC is configured, and `signed_in_with: "oidc"` for such a session. User rows carry `oidc` (linked); `PATCH /api/v2/users/{username}` takes `oidc_sub: null` (anything else is 400 `bad_value`).

---

## 6. Frontend module contracts

### 6.1 Conventions

- Files live under `fathom/static/`: `app.html`, `login.html`, `js/*.js`, `css/*.css`, `icons/*`, `dev/*` (harnesses), `manifest.webmanifest`, `sw.js`. `fathom/static/js/package.json` = `{"type": "module"}` so Node treats `js/*.js` as ES modules.
- Plain ES modules (`import`/`export`), ES2018 syntax only (§2.3 item 9), no third-party code, no build step, no inline event-handler attributes (CSP). Relative imports with explicit `.js` extensions.
- **`*-core.js` modules and `model-core.js` are pure**: no access to `window`, `document`, `localStorage`, `fetch` or timers at import time or in exported functions (they may accept callbacks). They MUST import and run in Node ≥ 18 (`node --test tests/js`). DOM modules may import cores, never the reverse.
- DOM modules render into the element they are given, never query outside it (except `#fathom-live` for announcements and `document` for global key listeners they add/remove in `mount`/`destroy`).
- CSS: each unit owns its CSS file; class names prefixed (`pv-` patch view, `fp-` floor plan, `rk-` rack elevation (`rack.css`), `rkt-` racks landing toolbar, bays, pager and dialogs (`rack-toolbar.css`), `rpal-` rack library palette, `rx-` rack export dialog, `sch-` schedules, `inv-` inventory, `app-`/`pt-`/`ins-`/`ast-` shell; shared components §6.13: `ex-` explorer, `eh-` entity header, `dt-` DataTable, `dr-` drawer, `sr-` search, `hm-` home, `fb-` feedback, `wz-` wizard; pages: `pd-` device, `pr-` room, `rp-` rack (`page-rack.css`); also `adm-` admin, `disc-` discovery, `sop-` SOPs, `trace-` trace drawer). Shared CSS variables are defined only in `css/app.css` (`:root{--bg…}` as FR-UX-08 plus `--discipline-<key>` colors injected at runtime from vocab by `app.js`).
- Loading: `app.html` loads `css/app.css` and `<script type="module" src="static/js/app.js">`; views and their CSS are loaded lazily by `app.js` (`import()` + `<link rel=stylesheet>` added once).

### 6.2 `js/model-core.js` (W5) — doc helpers, ops, store

```js
export const COLLECTIONS = ['venues','rooms','systems','locations','racks','networks','devices','cables','bundles','floorplans','attachments','templates','imports'];
export const ROOTS = ['meta', 'settings', 'media'];

// identifiers
export function slug(text) {}                       // identical to Python fathom.model.slug for ASCII
export function newId(prefix, taken, base) {}       // base ? dedupe(slug(base)) : prefix + '-' + 8 random [a-z0-9]; taken: Set|Array|Object
export function portRef(device, port) {}            // "dev:port" | "dev"
export function parsePortRef(ref) {}                // -> {device, port|null}

// indexing & lookup
export function indexDoc(doc) {}                    // -> Index {byId:{coll:{id:entity}}, ports:{dev:{port:Port}}, cablesByDevice:{dev:[Cable]}, cablesByPort:{'dev:port':[Cable]}, devicesByRoom:{room:[Device]}}
export function devicePorts(device) {}              // always an array
export function portLabel(port) {}                  // label || name || id
export function deviceTitle(device) {}              // name + ' ×count' + ' suffix'
export function disciplineOf(device, vocab) {}
export function mediumInfo(medium, vocab) {}        // vocab.media[medium] || vocab.media.other
export function carries(medium, vocab) {}           // string[]
export function expandPortGroups(groups, opts) {}   // §4.4.3; opts.v1 boolean

// ops (§4.9) — pure, never mutate inputs
export function mergePatch(target, patch) {}
export function applyOps(doc, ops) {}               // -> {doc, inverse, touched:string[]}
export function invertOps(doc, ops) {}
export function diffDocs(a, b) {}

// editing helpers -> ops arrays
export function canConnect(doc, from, to, vocab) {} // -> {ok, level:'ok'|'warn'|'error', code, reason}
export function connectOps(doc, from, to, opts, vocab) {}     // opts {medium, tag, type, length_m, id}
export function disconnectOps(doc, cableId) {}
export function repatchOps(doc, cableId, end, target) {}      // end 'from'|'to'
export function deleteDeviceOps(doc, deviceId) {}             // device + its cables + markers + extra cards
export function duplicateDeviceOps(doc, deviceId, opts) {}    // -> {ops, id}; copies ports, not cables; offsets patch by +24,+24
export function renameOps(doc, ref, value) {}                 // ref {coll:'devices', id, port?}: device name or port label
export function addDeviceFromTemplateOps(doc, template, opts) {} // opts {room, name, x, y, id} -> {ops, id}
export function setPortsOps(doc, deviceId, ports) {}

// filtering & search
export function filterDevices(doc, filter, vocab) {}  // filter {room ('*' all), disciplines:[], statuses:[], state, query, system}
export function searchLocal(doc, q, limit) {}         // -> Hit[] (§5.11), ranking FR-SRCH-04
export function validateLocal(doc, vocab) {}          // subset of §4.7: dangling refs, bad_direction, port_overuse, medium_*
export function formatLength(m, units) {}             // "5 m" / "16.4 ft"

// viewport math (used by patch view and floor plan)
export const viewport = {
  fit(bounds, size, margin) {},          // -> {x, y, k}
  zoomAt(view, pt, factor, min, max) {}, // keeps pt fixed
  screenToWorld(view, pt) {}, worldToScreen(view, pt) {},
  clampK(k, min, max) {},
};

// store
export function createStore({doc, vocab, readOnly, overlay, room}) {}  // -> Store
```

**Store** (DOM-free, extends `EventTarget`; Node ≥ 18 has `EventTarget`/`CustomEvent`-compatible `Event` — use `new Event(type)` + a `detail` property for Node compatibility):

| Member | Description |
| --- | --- |
| `doc`, `vocab`, `overlay`, `room`, `selection`, `filter`, `readOnly`, `revision` | current state (read-only properties) |
| `index` | lazily rebuilt `indexDoc(doc)` (invalidated on change) |
| `commit(ops, label)` | if read-only → throws `ReadOnlyError`; else `applyOps`, push `{label, ops, inverse}` on the undo stack (cap 200), clear redo, emit `doc` `{ops, inverse, source: 'local', label}`; returns the new doc |
| `applyRemote(ops, source)` | apply without touching undo (source `remote`/`load`), emit `doc` |
| `replaceDoc(doc, revision, source)` | load a whole doc (clears undo), emit `doc` `{source: 'load'}` |
| `undo()`, `redo()`, `canUndo`, `canRedo`, `undoLabel`, `redoLabel` | undo applies the inverse as a commit with source `undo`/`redo` (these ops ARE sent to the server) |
| `select(sel)` | `sel = {type: 'device'|'port'|'cable'|'rack'|'floorplan'|'marker'|'bundle', id, device?, port?, floorplan?}` or null; emits `selection` |
| `highlight(h)` | `{devices:[], ports:['dev:port'], cables:[], source}` or null; emits `highlight` |
| `setFilter(partial)`, `setRoom(id)`, `setOverlay(o)`, `setReadOnly(b)`, `setRevision(n)` | emit `filter`, `room`, `overlay`, `mode`, `revision` |

Events (`store.addEventListener(type, e => e.detail)`): `doc`, `selection`, `highlight`, `filter`, `room`, `overlay`, `mode`, `revision`, `saving` (`{state: 'idle'|'pending'|'saving'|'saved'|'offline'|'conflict'|'error', pending: n, revision, error?, conflicts?}` — emitted by the shell's change queue through the store).

### 6.3 `js/api.js` (W5)

```js
export class ApiError extends Error {}   // .status, .code, .details
export function createApi({base = '', fetchImpl} = {}) {
  return {
    meta, session, login(username, password), logout,
    listProjects, createProject({name, template, org}), deleteProject(name, {purge}),   // ?confirm=<name>[&purge=1]
    listTrash(), restoreTrash(name), purgeTrash(name),   // GET/POST …/restore/DELETE api/v2/trash[/<name>] (P1A)
    lookupCode(code), codeLink(code),     // GET api/v2/codes/<XXXXXXXX>; absolute URL for /c/<XXXX-XXXX>
    labelPresets(), deviceLabelsUrl(name, params),       // P1B label endpoints
    getProject(name),                     // -> {doc, revision, problems, role, etag}
    putProject(name, doc, baseRevision, summary),
    postChanges(name, baseRevision, ops, summary),   // -> {revision, rebased, problems, touched}
    overlay(name), offlineManifest(name),
    history(name, {limit, before}), historyDoc(name, rev), historyDiff(name, rev, against), restore(name, rev, baseRevision),
    upload(name, target, files, params),  // target 'imports'|'files'|'floorplans'; FormData + X-Fathom
    importPreview(name, files, params), deleteImport(name, id, deleteFiles), inspectImport(name, id),
    schedule(name, kind, params), scheduleUrl(name, kind, params),   // url for CSV/HTML downloads
    tagPreview(name, scope, pattern), trace(name, params), search(name, q, opts), ask(name, payload),
    qrUrl(name, device), rackSvgUrl(name, rack, face), floorplanImageUrl(name, fp, hide), fileUrl(name, att),
    builds(name), build(name, opts), deleteBuild(name, run),
    library(params), template(id, project), saveTemplate(t), deleteTemplate(id),
    users(), createUser(u), updateUser(username, patch), deleteUser(username), changePassword(old, nw),
    shares(name), createShare(name, opts), deleteShare(name, token),
  };
}
export class ChangeQueue extends EventTarget {
  constructor({api, project, store, debounceMs = 600, maxBatch = 200, storage /* localStorage-like or null */}) {}
  enqueue(ops, label) {}   // called by the shell on store 'doc' events with source local|undo|redo
  flush() {}               // -> Promise; ⌘S
  get pending() {}
  // emits 'state' {state, pending, revision, error, conflicts}
}
```

Rules: every request sends `X-Fathom: 1` and `Accept: application/json`; JSON bodies `Content-Type: application/json`; non-2xx → `ApiError` from the error body. `ChangeQueue` batches ops (debounce 600 ms, max 200 per request), sends `postChanges` with the last known revision, updates the store revision on success, keeps order, retries network errors with backoff 1, 2, 5, 10, 30 s while emitting `offline`, persists unsent ops to `storage["fathom.pending.<project>"]` (JSON) and restores them on startup (FR-MOB-08). On 409 it emits `conflict` with `details.conflicts` and pauses until the shell calls `resolveConflict('reload'|'keep')`.

### 6.4 `js/app.js` (W5, SHELL) — shell, router, view contract

Exports for harnesses/tests: `export function boot(root, {api})` (called by app.html; `api` defaults to `createApi({base: <app root>})`), `bootLogin()` (login.html), `bootHarness(name)`, `export const VIEWS` (registry), `export function makeCtx(store, extras)`, `ensureCss(file | file[])` (adds each `<link rel=stylesheet>` once; resolves on load or error), `markRendered()`, `announce(text)` (`#fathom-live`), `toast(message, level)`, `openDialog(o)`, `confirmDialog(message, opts)`, `promptDialog(message, value, opts)`, the legacy router wrappers `parseHash(hash)` → `{project, room, view, params: URLSearchParams}` and `buildHash(project, room, view, params)` (= `router-core.legacyHash`; `views-sop.js` uses both), and re-exports `h`, `esc` (`dom.js`), `selToString`, `selFromString` (`router-core.js`).

**View registry** (`VIEWS[key] = {label, module, export, css}`; `css` is loaded with `ensureCss` before the module mounts; `PAGE_CSS` = `entity-header.css`, `datatable.css`, `explorer.css`; `ADMIN_CSS` = `datatable.css`, `admin.css`). The shell always loads `BOOT_CSS` = `drawer.css`, `inspector.css`, `search.css`, `feedback.css`, `scenes.css`.

| key | label | module | export | css |
| --- | --- | --- | --- | --- |
| `home` | Home | `./home.js` (§6.13.7) | `mount` | `home.css` |
| `map` | Map | `./app.js` (internal iframe view) | — | — |
| `patch` | Patch | `./patchview.js` | `mount` | `patchview.css` |
| `table` | Table | `./patchtable.js` | `mount` | `datatable.css`, `patchtable.css` |
| `rooms` | Rooms | `./page-room.js` | `mount` | `PAGE_CSS` + `page-room.css` |
| `locations` | Locations | `./views-admin.js` | `mountLocations` | `ADMIN_CSS` |
| `systems` | Systems | `./views-admin.js` | `mountSystems` | `ADMIN_CSS` |
| `racks` | Racks | `./rack.js` (mounts `page-rack.js` when the route has an id) | `mount` | `plan.css`, `explorer.css`, `entity-header.css`, `datatable.css`, `rack.css`; `rack.js` adds `rack-toolbar.css` and `rack-palette.css`, `page-rack.js` adds `page-rack.css`, and the export dialog `rack-export.css` (all through `ctx.ensureCss`) |
| `plan` | Plan | `./floorplan.js` | `mount` | `plan.css`, `explorer.css` |
| `devices` | Devices | `./page-device.js` | `mount` | `PAGE_CSS` + `page-device.css` |
| `inventory` | Inventory | `./inventory.js` | `mount` | `plan.css`, `datatable.css`, `inventory.css` |
| `files` | Files | `./files.js` | `mount` | `plan.css`, `datatable.css`, `files.css` — project attachments table (name link, kind, device, size, uploaded, by; filters on kind and device; CSV; `cards` at sm), multi-file upload via `upload(name, 'files', files)` (fixed bottom-right button at sm), bulk delete behind a danger confirm. Read-only for viewers. |
| `schedules` | Schedules | `./schedules.js` | `mount` | `plan.css`, `datatable.css`, `schedules.css` |
| `imports` | Imports | `./views-admin.js` | `mountImports` | `ADMIN_CSS` |
| `discovery` | Discovery | `./views-discovery.js` | `mount` | `datatable.css`, `discovery.css` |
| `history` | History | `./views-admin.js` | `mountHistory` | `ADMIN_CSS` |
| `builds` | Builds | `./views-admin.js` | `mountBuilds` | `ADMIN_CSS` |
| `settings` | Settings | `./views-admin.js` | `mountSettings` | `ADMIN_CSS` |
| `sop` | SOPs | `./views-sop.js` | `mount` | `sop.css` — phone-first SOP wiki (§5.15): drill-down page tree with sticky search, rendered page (sticky "Applies to" chips, collapsible TOC, tappable task lists kept in `sessionStorage`, tap-to-zoom images, prev/next), split Markdown editor with live server preview, versions drawer. Query keys `page=<slug>`, `edit=1`, `new=1[&parent=<slug>&device=<id>&from=<slug>]`, `problems=1`. It has no `route(r)` member and listens to `hashchange` itself. |
| `json` | JSON | `./app.js` (internal) | — | — |

`DEFAULT_VIEW` = `'home'` (`router-core.js`). While a module loads, `#app-main` shows `skeleton(kind)` (§6.13.8): `cards` for home, patch, plan, map; `list` for sop; `table` for the list views (including `locations` and `systems`); `page` for devices/rooms/racks with an id, `table` without. A failing import shows `.app-error-card[data-error-view]` with Retry (FR-UX-03).

**Sections** (`router-core.SECTIONS`, `{key, label, glyph, views, nav}`; a view's section is `sectionOf(view)`, unknown views → `data`):

| key | label | views | nav |
| --- | --- | --- | --- |
| `home` | Home | `home` | `sm` (the brand link `#app-home` at md/lg) |
| `patch` | Patch | `patch`, `table`, `map` | `all` |
| `rooms` | Rooms | `rooms`, `locations`, `systems`, `racks`, `plan` | `all` |
| `devices` | Devices | `devices`, `inventory`, `files` | `all` |
| `schedules` | Schedules | `schedules`, `builds` | `all` |
| `sop` | SOPs | `sop` | `all` |
| `data` | Data | `imports`, `discovery`, `history`, `json` | `all` |
| `settings` | Settings | `settings` | `all` |

Roles: `VIEW_ROLES` is empty (every view is open to viewers); `TAB_ROLES = {settings: {users: 'admin', backups: 'admin', sharing: 'editor', trash: 'admin', invites: 'admin', suggestions: 'admin'}}`; `canSee(view, role, tab)`, `sectionsFor(role)` (sections with ≥ 1 permitted view), `sectionRoot(key, route, role)` (route to the section's first permitted view, same project and room).

**View contract** (every `mount*` export):

```js
export function mount(el, ctx) {
  // render into el, subscribe to ctx.store events
  return {
    destroy() {},          // remove listeners, timers, DOM
    focus(sel) {},         // optional: scroll/zoom to a selection
    route(r) {},           // optional: same-view route change (copy of the parsed route); the view re-renders itself
    getState() {},         // optional: {zoom, scroll, …} restored by the shell when re-mounted
    setState(s) {},        // optional
  };
}
```

Same-view route changes (`applyRoute`): when the handle has `route(r)` it is called and the view stays mounted; otherwise the view re-mounts when `id`, `tab` or `sub` changed; otherwise the shell calls `focus(store.selection)` and re-renders the nav. The inspector handle (`mountInspector`, §6.8) adds `render()`, `focusSection(key)` (opens and scrolls to `details[data-section=key]`, writes `sec`; returns false for an unknown key) and `sections()` (the section keys in order).

**ctx** (built by `makeCtx(store, extras)`; the defaults are harness-safe, the shell passes the rest as `extras`; extras are copied as property descriptors, so getters stay live):

| Member | Type | Notes |
| --- | --- | --- |
| `store` | Store | §6.2 |
| `vocab` | object | `meta.vocab` (store vocab) |
| `api` | api or null | null in harnesses; in the app `build()` is wrapped to post a bell notice when a build finishes or fails |
| `project` | string | project name |
| `meta`, `role`, `session` | object, string, object | `GET /api/v2/meta`; `viewer`\|`editor`\|`admin` (harness: `viewer` when the store is read-only, else `admin`); `GET /api/v2/session` |
| `env` | `{touch, narrow, platform: 'ios'\|'mac'\|'other', online, secure}` | |
| `commit(ops, label)` | fn | store.commit + announce label in `#fathom-live`; no-op + toast when read-only |
| `select(sel)`, `highlight(h)` | fn | store passthrough (re-selecting the item the shell is focusing is a no-op) |
| `navigate(view, params)` | fn | legacy: `params {room, sel, keepSel}`; pushes; adds `drawer=0` when the selection would not open the drawer (§6.13.5) |
| `navigateRoute(partial, {replace})` | fn → hash | `mergeRoute` onto the current route (a different view or id clears the query unless `query` is given) and write it (push unless `replace`); harness: `''` |
| `routeHref(partial)` | fn → string | the hash `navigateRoute` would write; harness: `'#'` |
| `setParams(patch, {replace = true})` | fn | merge query keys (`null` deletes); `sel`/`sec`/`drawer` also apply the selection and drawer |
| `route` | getter → Route | copy of the current parsed route (§6.13.1) |
| `openDrawer(sel, {section})` / `openInspector(sel)` | fn | select with intent (opens the drawer at any width; `sel` may be a string); `section` focuses that inspector section |
| `closeDrawer()` / `closeInspector()` | fn | close and clear the selection |
| `layout()` | fn → `'sm'\|'md'\|'lg'` | `layoutFor(innerWidth)` |
| `subscribe(type, fn)` | fn → off | types `route` (Route), `layout` (`'sm'\|'md'\|'lg'`), `problems`, `overlay` |
| `recent` | getter | snapshot `{device, room, rack, page: [{id, t}]}` of `fathom.ui.recent.<project>` with non-enumerable `push(type, id)` and `list(type)` → ids |
| `notify({text, level, href})` | fn | adds a bell notice (§6.13.8; harness: toast) |
| `sections` | Section[] | `sectionsFor(role)` |
| `projects`, `projectsStatus()`, `reloadProjects()` | getter, fn, fn → Promise | `[{name, title}]`; `{loading, error}`; re-lists projects |
| `setTitle(text)` | fn | `document.title = text · project · Fathom` |
| `problems()` | fn → array | the **validation** results of §4.7 (`{level, code, ref, path, message}` from `getProject` / `postChanges`), not problem reports (`doc.problems`, §5.15) |
| `overlayInfo()`, `refreshOverlay()` | fn | `{fetchedAt, revision}` of the overlay; refetch it (Promise) |
| `reload()`, `flush()` | fn → Promise | change-queue resync; flush pending ops |
| `timeTravel(rev)`, `endTimeTravel()`, `restoreRevision(rev)`, `isTimeTravel()` | fn | History view (FR-HIST) |
| `queue`, `appRoot` | ChangeQueue, string | |
| `ensureCss(file)`, `viewCss(key)` | fn → Promise | load a stylesheet; load `VIEWS[key].css` |
| `pickTemplate({discipline?, kind?, shelf?, room?})` | fn → Promise\<template\|null\> | library picker dialog (W5); `room` is the default room of a shelf placement (else the store room) |
| `pickPort({compatibleWith: {device, port}, room})` | fn → Promise\<{device, port}\|null\> | port picker dialog (W5) |
| `pickDevice({room, filter})` | fn → Promise\<deviceId\|null\> | device picker (W5) |
| `toast(message, level)` | fn | `level` ∈ `info`, `ok`, `warn`, `err` |
| `confirm(message, {danger, ok})`, `prompt(message, value, opts)`, `openDialog(o)` | fn → Promise | modals; when dialogs stack, only the topmost handles Escape and the Tab trap |
| `preview` | getter → `{scene, name}` or null | the scene being previewed read-only (§6.15); harness: null |
| `sceneEditor` | getter → bool | may change scenes: editor/admin, online, not locked, not time-travelling, not previewing (harness: store not read-only) |
| `previewScene(sid, name)`, `exitPreview()` | fn → Promise, fn | enter/switch the scene preview; leave it and restore the live doc (harness: toast *Scenes need a server with scene support*, no-op) |

**Router** (pure parts in `router-core.js`, §6.13.1). Grammar `#/<project>/<room>/<view>[/<seg4>[/<seg5>[/<seg6>]]][?<query>]`; `<room>` `*` = all rooms. Segments after the view are named by `VIEW_SHAPES`: `devices` [id, tab, sub], `rooms` [id, tab], `racks` [id, tab, sub], `plan` [id], `schedules` [tab], `imports` [tab], `settings` [tab], `discovery` [tab, sub], `history` [id]; other views take none (surplus segments land in `extra`). Query keys: `sel` (`device:<id>`, `port:<dev>:<port>`, `cable:<id>`, `rack:<id>`, `floorplan:<id>`, `marker:<fp>:<dev>`, `channel:<dev>:<ch>`, `bundle:<id>`, `room:<id>`), `sec` (inspector section), `drawer=0`, `filter` / `q` / `status` (patch view), DataTable `q`, `sort`, `f.<col>`, `pg` (§6.13.4), `hl` (row to highlight), `mode` (patch table `blocks`\|`rows`), `quick` (inventory quick filters), `run` (discovery run), `scene=<sid>` (read-only scene preview on `patch`, `table`, `map`, `plan`, `racks`, `rooms`, §6.15), and the SOP keys above. `?smoke=1` and `?debug_missing_view=<key>` are test hooks in `location.search`, not the hash.

History rules (D1): a change of view, id or tab **pushes**; a selection change **replaces**; opening the drawer from closed pushes when there is intent or the layout is below lg (Back closes it), else replaces; DataTable state replaces; `setParams` replaces unless `{replace: false}`. Routing writes go through `historyWrite` (push/replaceState) and then dispatch a synthetic `hashchange` (`writeHash`), so views that listen to `hashchange` (`views-sop.js`) see them; shell-state writes (`syncRoute`) update the URL silently without re-routing. Canonicalization replaces: an empty, unknown or unpermitted view becomes `home` (the query is kept); an unknown room becomes the store room; `rooms/<id>` sets the room to `<id>`. Moved tabs: `movedRoute(route)` maps `settings/locations` and `settings/systems` (`MOVED_TABS`) to the `locations` and `systems` views, keeping project, room and query; `applyRoute` canonicalizes them (replace) before the view check, and nav memory does not offer a moved hash as the Settings section's target. Legacy: `/?p=<project>` without a hash is replaced by `legacyHash(project, '', 'home')` keeping the other search params; `buildHash` output is unchanged for every non-empty view. Nav memory: `navMemory(sessionStorage)` stores the last hash per section per project under `fathom.ui.nav`; a section click goes to that hash (when still permitted, with the room rewritten to the current one) or the section root; clicking the active section goes to its root. Every routed hash is recorded in nav memory and emits `route`; devices, rooms, racks and SOP pages that exist are pushed to recents.

On boot: `GET /api/v2/session` (redirect to `login` if needed), `GET /api/v2/meta`, project list, `GET /api/v2/projects/<n>`, then overlay in the background (`store.setOverlay`). Keys: ⌘/Ctrl+K search, ⌘/Ctrl+J assistant, ⌘/Ctrl+S flush, ⌘/Ctrl+Z undo, ⌘/Ctrl+⇧Z or Ctrl+Y redo; Esc per D4 (§6.13.5).

Shell DOM ids (stable; `SHELL_IDS` in `tests/test_frontend_smoke.py` asserts all but `#app-home`, `#app-undo`, `#app-redo`, `#app-notify-count` and `#app-body`), in `app.html` order: `#app`, `#app-banner` (time-travel and conflict banner, before the header; holds `#app-conflict-reload`, `#app-conflict-keep`), `#app-top`, `#app-home` (brand link), `#app-project`, `#app-room`, `#app-search`, `#app-undo`, `#app-redo`, `#app-assistant-btn`, `#app-notify` (bell) with `#app-notify-count`, `#app-save`, `#app-user`, `#app-lock` (editing-lock banner, `role=status`, hidden unless locked; holds `#app-unlock`), `#app-preview` (scene-preview banner, `role=status`, hidden unless previewing; holds `#app-preview-switch` for editors and `#app-preview-exit`; created by `ensureShellRows()` on boot when `app.html` lacks it), `#app-views` (md/lg section nav: `div.app-sec-item` > `button.app-sec[data-section][data-views][aria-haspopup=menu]` + `ul.app-sec-menu[role=menu]` of `button[role=menuitem][data-view]`; `.app-views--icons` when labels do not fit), `#app-subnav` (`a.app-subtab[data-view][href]`, hidden for one-view sections), `#app-scenes` (scene bar host, §6.15; hidden unless a scene view is mounted and the bar has something to show; created by `ensureShellRows()` like `#app-preview`), `#app-body`, `#app-main` (view host), `#app-inspector` (drawer host), `#app-selbar` (selection bar while the drawer is closed; `.app-selbar-title`), `#app-tabbar` (sm: `button[data-tab=<section>]` with `span.ico`), `#app-assistant`, `#app-toasts`, `#app-dialog`, `#fathom-live`. Every view key appears as a `[data-view=<key>]` control (section menu or subnav).

User menu (`#app-user` → `.app-menu[role=menu]`), after the sm-only undo/redo/Helper/projects block: *Theme: <current> ▸ <next>* (`#app-menu-theme`), *Make available offline*, *Keyboard shortcuts*, *Take the tour* (`#app-menu-tour`, disabled without a project), *Scenes…* (`#app-menu-scenes`, disabled without a project; opens the scene bar's ⋯ menu, navigating to `patch` first when the current view has no bar; toasts *Scenes need a server with scene support* on a 404 server and *This project has no scenes yet* when the bar is hidden), *Lock editing* (`#app-menu-lock`; editors and admins, online, not time-travelling, project unlocked), *Suggest an improvement…* (`#app-menu-suggest`, every role), then sign-in/out. The menu binds its keydown handler at once (Esc, ↑ ↓) and its outside-pointerdown handler on the next tick.

Theme (FR-UX-15): `readTheme()` → `?theme=` (search or hash query, not persisted) else `fathom.ui.theme` else `dark`; `applyTheme(t)` sets `html[data-theme]` and the `theme-color` meta (`resolvedScheme(t)`: `system` follows `matchMedia('(prefers-color-scheme: light)')`, re-applied on change); `setTheme(t, persist)`; `nextTheme(t)` cycles `THEMES` `['dark', 'light', 'system']`. Light-theme CSS lives in `app.css` as `html[data-theme="light"]` plus the same block under `@media (prefers-color-scheme: light) { html[data-theme="system"] }`; component files use the variables and need no light block unless they hard-code dark colours.

Tour (FR-UX-16): `tour.js` exports `startTour(steps, opts)` → `{done: Promise<{done, reason, step}>, index(), isOpen(), next(), back(), goTo(i), close(reason), relayout()}` with `steps = [{target: '<selector list>', title, text}]` and `opts = {onClose, onStep, root}`; it builds `.tour-backdrop`, `.tour-hl` (box-shadow cut-out around the first rendered target, 6 px padding) and `.tour-card[role=dialog][aria-modal=true][data-step][data-side]` (`.tour-count` *n of N*, `.tour-close`, `h2.tour-title`, `p.tour-text`, `.tour-skip`, `.tour-back`, `.tour-next[data-last]`); `placeCard(targetRect, w, h, W, H)` is pure (below → above → right → left → over → centre); below 700 px the card is a sheet (`.tour-card--sheet`, docked at the bottom, or `.tour-card--sheet-top` / `data-side=sheet-top` when the target is in the lower half, so the tab bar stays visible); `findTarget(selectors, root)` and `stepVisible(step, root)` skip hidden targets. The shell (`tourSteps()`, `runTour()`, `maybeStartTour()`) loads `tour.css` and `tour.js` lazily, runs the tour 350 ms after the first `applyRoute` of the first project when `fathom.ui.tour` is unset, and writes `{done: true, at, reason}` on close (`reason`: `done`, `skip`, `esc`, `close`).

Editing lock (FR-UX-17): `lockInfo()` reads `settings.locked`, `locked_by`, `locked_at`; `applyLock()` runs after every doc load and whenever a doc event touches `settings`, sets `A.locked`, `store.setReadOnly(baseReadOnly() || locked)` (`baseReadOnly` = viewer or offline), renders `#app-lock` (hidden while time-travelling) and re-mounts the current view (except `settings`) when the state changed; the view ctx `role` getter returns `viewer` while locked for every view except `settings`. `setLocked(on)` commits one root op on `settings` with label *Lock editing* / *Unlock editing* (temporarily lifting the read-only flag so the op can pass). The change queue (`api.js`) treats `isLockedError` on flush as drop-everything: it clears the queue and its persisted copy, emits `state` `{state: 'error', locked: true, dropped: n}` and `dropped` `{error, ops, locked: true}` and resyncs; the shell toasts *Someone locked editing — your last change was not saved*.

Scene preview (FR-SCN, §6.15): the shell owns preview mode. `A.preview = {scene, name, doc, revision}` while a scene is previewed (`doc`/`revision` are the live doc being held aside); `ctx.preview` exposes `{scene, name}`. `startPreview(sid, name)` fetches `GET …/scenes/<sid>/doc`, calls `store.setReadOnly(true)` and `store.replaceDoc(doc, liveRevision, 'preview')`, writes `?scene=<sid>` with `syncRoute`, renders `#app-preview` (*Previewing scene <name> — read-only*, *Switch to this scene* for `sceneEditor()`, *Exit preview*), re-mounts the current view and announces; a 404 toasts *Scenes need a server with scene support*, other failures *Could not preview the scene: …*, and both drop the query. `endPreview(restore)` restores the live doc (`replaceDoc(live, revision, 'load')` when `restore`), re-runs `applyLock`, removes `scene` from the query and re-mounts. `applyLock` treats a preview like a lock (`store.readOnly` is on, `#app-save` shows *Preview · r<rev>*) and the view ctx `role` getter returns `viewer` while previewing (except `settings`). The preview ends without restoring when a `doc` event with source `load`, `remote` or `pending` arrives (the server's doc wins), with restoring when the route leaves `SCENE_VIEWS` (`applySceneRoute`, run in `applyRoute` before the mount) or time travel starts, and on project teardown. Routing to a scene view with `?scene=<sid>` enters (or switches) the preview; routing between scene views without the key re-adds it. *Switch to this scene* posts `…/scenes/<sid>/activate` and resyncs the queue, which ends the preview with the now-active doc. `syncSceneBar()` (called from `mountView` after `renderNav`) lazily imports `scenes.js` and mounts `mountSceneBar(#app-scenes, ctx)` once per project ctx on `SCENE_VIEWS` = `patch`, `table`, `map`, `plan`, `racks`, `rooms`, and destroys it (`destroySceneBar`) elsewhere and on teardown.

Suggestions (FR-UX-18): `improve-ui.js` exports `SUGGESTION_MAX` 2000, `suggestionBody(text, name, url)` → `{text, kind: 'suggestion', name?, url?}` (trimmed and clipped; name ≤ 80, url ≤ 500), `thanksText(res)` and `openImproveDialog(ctx, {about, name, url})`, which uses `ctx.openDialog` and `ctx.api.reportSuggestion`. The shell passes `about` = project · view label · room name and `url` = `location.href`.

### 6.5 Patch view: `js/patchview-core.js` + `js/patchview.js` (W3)

**Core (pure)**

```js
export const GEOM = {cardW: 248, headerH: 56, rowH: 22, sectionH: 18, ioSectionH: 18, pad: 8, dotR: 5, grid: 8, maxRows: 12};
export function cardLayout(device, opts) {}
  // opts {connected:Set<portId>, labels:{portId:label}, showUnconnected:true, expanded:false, maxRows}
  // -> {w, h, rows:[{port:Port, side:'left'|'right'|'both', y, index, label, overlayLabel:boolean}], hidden:{left, right, io}}
export function buildScene(doc, overlay, vocab, filter, opts) {}
  // filter {room, disciplines, statuses, query, system, showUnconnected}
  // -> {cards:[{id, device, x, y, w, h, layout, external, auto, dim}], wires:[{id, cable, from:{device, port}, to:{device, port}, medium, color, dash, width, external}], routes:[...overlay aggregated...], bounds:{x, y, w, h}}
export function portAnchor(card, portId, side) {}       // -> {x, y} world coords; header anchor when portId null
export function wirePath(a, b, style) {}                 // "M ax ay C c1x c1y c2x c2y bx by"; c = horizontal tangents, offset max(40, |dx|/2); style 'angles' -> "M … L …" through wireCorners(a, b) (16 px stubs out of each side, then vertical and horizontal legs; `#pv-angles` *Right-angle wires*, `fathom.ui.patch.wires`; `patch_svg.wire_path` mirrors it for `?wires=angles`)
export function autoLayout(doc, deviceIds, vocab, opts) {} // -> {id: {x, y}}; layered by longest path, colGap 96, rowGap 24, origin opts
export function hitTest(scene, pt, opts) {}              // -> {type:'port'|'wire-end'|'wire'|'card'|'header'|'background', card?, port?, wire?, end?}; the nearest dot within opts.dotHit / k wins across cards (a card stacked above it still takes a point inside its body)
export function compatibleTargets(doc, scene, from, vocab) {} // -> Set<'dev:port'>
export function moveOps(doc, positions) {}               // {id:{x, y}} -> merge ops (snapped)
export function snap(v, grid) {}
export function traceLocal(doc, overlay, start, opts) {} // §6.9 client port-graph trace -> {ports:Set, cables:Set, devices:Set}
```

**DOM module** `mount(el, ctx)`:

- Structure: `div.pv-root` (toolbar `div.pv-toolbar`, viewport `div.pv-viewport[role=application][aria-label="Patch view"][tabindex=0]` with `touch-action:none`, containing `div.pv-world` transformed by `translate3d(x,y,0) scale(k)`; inside: `svg.pv-wires` (one `<path data-cable=id>` per wire), `div.pv-card[data-device=id][role=group]` cards with `div.pv-port[data-port=id]` rows).
- Toolbar (`div.pv-toolbar[role=toolbar]`, one row): `#pv-add`, `#pv-fit`, `#pv-zoom-out`, `#pv-zoom-in`, `#pv-undo`, `#pv-redo`, `#pv-filter-text` (with `button.pv-search-toggle`), then popovers (`div.pv-pop-wrap[data-menu]` > `button[aria-haspopup]` + `div.pv-pop[role=group]`): **View** (`.pv-menu-view`: `#pv-show-unconnected`, `#pv-show-routes`, `#pv-all-rooms`, `#pv-snap`, `#pv-angles` (FR-PV-23), `#pv-frames`, `#pv-filter-disc` (chips `[data-disc]`), `#pv-filter-status`, then *I/O* `#pv-io-expand` / `#pv-io-collapse` (FR-PV-22) and *Racks* `#pv-racks` (one pressed chip per rack shown as a rack card, hidden when the room has none)), **Arrange** (`.pv-menu-arrange`: `#pv-arrange`, `#pv-save-arrangement`, `#pv-group` (shown while the selection can be grouped)), **More** (`.pv-menu-more`, ⋯, shown at every width). At sm zoom, undo and both popover panes move into More (ahead of the Export group); every `#pv-*` control stays in the DOM exactly once.
- **Export group** (Phase 5 P5C, FR-EXP-06; `div.pv-pane.pv-pane-export` inside More, heading *Export*): `a#pv-export-svg`, `a#pv-export-png`, `a#pv-export-pdf` (class `pv-export`, `data-ext`) are plain anchors with `download="<project>-<room>-patch.<ext>"` pointing at `api/v2/projects/<n>/rooms/<room>/patch.<ext>` for the room on screen (the default room when *All rooms* is on), plus `?scene=<sid>` while the shell previews a scene (`ctx.preview.scene`) or `doc.settings.scene` names an active one; `button#pv-print` *Print…* calls `window.print()`. PNG and PDF need Chrome on the server: one `fetch(patch.png, {method: 'HEAD'})` per browser session (result `ok` / `missing` in `sessionStorage['fathom.pv.raster']`) and on 400 both anchors lose `href`/`download`, get `aria-disabled="true"`, class `pv-disabled` and `title="Needs Chrome on the server"`. The pane is hidden without `ctx.project` (harness). Printing: `beforeprint` / `afterprint` (and the Print… button) add `pv-printing` to `.pv-root`, fit the canvas into 960 × 640 px (`fitView`, min zoom 0.05) and restore the view afterwards; `patchview.css` `@media print` hides the toolbar, badge, hint, menus and popovers and prints the viewport on a landscape page. URL keys `filter`, `q`, `status` mirror the discipline, text and status filters. Context menu `div.pv-menu[role=menu]`; empty state `.pv-empty`; stale overlay badge `.pv-stale-host`.
- **System tabs** (FR-PV-21): `div.pv-tabs[role=tablist]` between the toolbar and the viewport, `button.pv-tab[role=tab][data-system]` (`""` = *All*, roving `tabindex`, `.pv-tab-n` count), `button.pv-tab-add`; rename / new system edit in place (`input.pv-tab-input`). Hidden when the room has no systems and nothing can be added. URL key `system`; the export anchors add `?system=`. A popover taller than the room below its trigger gets a `max-height` so it scrolls inside the window.
- **Frames and rack cards** (FR-PV-19, FR-PV-20): `div.pv-frames` (first child of `.pv-world`, under the wires) holds `div.pv-frame.pv-frame-rack|pv-frame-group[data-frame]` boxes (`pointer-events: none`) with a focusable `div.pv-frame-label[tabindex=0]` (`.pv-frame-kicker`, `.pv-frame-name`, `button.pv-frame-btn`). A rack card is `div.pv-card.pv-rack[data-device="rack:<id>"][data-rack]` (`aria-roledescription="rack"`) with `div.pv-rk-row[data-u]` rows (`.pv-rk-gap` for a folded run) and `div.pv-rk-block[data-member]` (`.pv-rk-item` for accessories); `button.pv-rack-toggle` expands it. While a card is dragged over a rack card the card gets `pv-rk-dropping` and the slot `pv-rk-target`. Device cards carry `button.pv-io-toggle`. Keys: `E` folds / unfolds the focused card or expands a rack card, `G` groups the selection.
- Fit: when the content still overflows at the minimum zoom, *Fit* shows its top-left corner instead of its middle.
- Emits only through `ctx.commit` / `ctx.select` / `ctx.highlight`; listens to store `doc` (incremental update by touched refs; full rebuild when > 50 refs), `filter`, `room`, `highlight`, `overlay`, `mode`.
- Perf contract: sets `window.__pvStats = {renderMs, cards, wires, lastDragFrameMs}` after first render (harness and app).
- Inline rename uses an absolutely positioned `<input class="pv-rename">` over the title/row; commit on Enter/blur.

#### 6.5.1 Racks, frames and systems on the canvas: `js/patch-frames-core.js` (pure)

```js
export const RACK_PREFIX = 'rack:', COMPRESS_OVER_U = 16, GUTTER = 42, FRAME = {rackPad: 12, groupPad: 20, labelH: 26};
export function rackLayout(doc, rack, opts) {}   // -> {w, h, rows:[{kind:'slot'|'gap', hi, lo, y, label}], blocks:[{kind:'device'|'item', id, label, x, y, w, h, range}], slotRows:{deviceId: row}, units, totals}
export function rackHit(card, lx, ly) {}         // card-local point -> {u, gap, row, member} | null
export function decorateScene(scene, doc, opts) {} // in place: collapsed racks -> rack cards (members aliased in cardById, wires re-anchored with core.wireAnchors(..., fromDev, toDev), internal wires dropped and counted), frames, memberOf, racks, internal, bounds
export function updateFrames(scene) {}           // frame boxes from current card positions (used while dragging)
export function liftLabels(frames) {}            // label bands that collide: the larger frame grows up (labelH + 4 px) above the smaller one's label; sets f.lift (patch_frames.lift_labels)
export function moveOps(doc, positions, grid) {} // rack card ids -> racks[].patch {x, y}; devices -> core.moveOps
export function rackToggleOps(doc, rackId, collapse, opts) {} // collapse: {collapsed: true, x, y}; expand: collapsed null + a column of positions for members without one
export function rackDropOps(doc, deviceId, rackId, u) {}      // -> {ops, u, reason: ''|'full'|'same'|'unknown'}
export function groupOps(doc, room, ids, opts) {}  // -> {ops, id}; ungroupOps(doc, room, gid, keepGroup), renameGroupOps, leaveGroupOps, newGroupId(room)
export function systemTabs(doc, room) {}         // -> [{id:'', name:'All', count}, {id, name, count}…]
export function newSystemOps(doc, room, name, opts) {} // -> {ops, id}; renameSystemOps(doc, id, name), setSystemOps(doc, ids, systemId)
```

`patchview-core.js` takes the optional device ids it needs for rack cards: `portAnchor(card, portId, side, deviceId)`, `wireAnchors(fromCard, fromPort, toCard, toPort, fromDev, toDev)` and `findRow` use `card.slotRows[deviceId]` when one card stands in for several devices; `cardLayout(device, {collapsed})` returns the header-only layout (FR-PV-22) and `buildScene` takes `opts.collapsed` (a Set of device ids). `fathom/patch_frames.py` mirrors `rackLayout` / `decorateScene` for the export (§6.9.10).

### 6.6 Patch table: `js/patchtable-core.js` + `js/patchtable.js` (W5)

```js
export function buildPatchTable(doc, overlay, vocab, filter) {}  // -> PatchBlock[]
export function patchTableCsv(blocks, columns) {}                  // CSV string, columns = §5.8.2 'patch' labels (+ custom columns), "\r\n" line endings, RFC 4180 quoting
export function patchCellOps(doc, rowRef, field, value) {}         // field 'label' -> renameOps; 'peer' -> connect/repatch; 'clear' -> disconnect
```

**PatchBlock** (same structure produced by W6 `patch.patch_table` in Python; JSON-equal for the fixture):

```json
{"device": "audio-rack-1", "name": "Audio Rack 1", "model": "Allen & Heath AR84", "room": "main",
 "discipline": "audio", "kind": "stage_io",
 "sections": [
   {"title": "Analog In", "dir": "in", "medium": "analog",
    "rows": [{"port": "analog-in-1", "port_name": "Input 1", "label": "SB1-Out 1",
              "peer_device": "stage-box-1", "peer_name": "Stage Box 1", "peer_port": "analog-out-1",
              "peer_port_name": "Output 1", "peer_label": "SB1-Out 1",
              "cable": "c-0005", "tag": "A-003", "medium": "analog", "source": "cable"}]}]}
```

Rules: blocks in `devices` order (filtered by room/discipline/text; `room: '*'` = all); `model` = `manufacturer + " " + model` trimmed, else `sub`; sections = consecutive port groups in device port order (title = `group`, else `"<MEDIA.short> <In|Out|I/O>"`), `dir` = the group's ports' dir (mixed → `io`), `medium` = first port's medium; one row per port, plus one extra row per additional cable on the same port; unpatched ports have all `peer_*`, `cable`, `tag` = `null` and `source: null`; `source: "cable"` for doc cables, `"dante"|"videohub"|"console"` for overlay rows (only when `filter.includeOverlay`); device-level cable endpoints appear as a row with `port: null` in a final section titled "Device" (`dir` from the cable direction).

CSV row order = blocks → sections → rows; `section` column = section title; `dir` = `in|out|io`; `port` = port label or name; `label` = port label; `peer_device` = peer name; `peer_port` = peer port label or name; `cable_tag` = tag; `source` = source or empty.

**Custom columns, sort, collapse, cable type** (Knox parity). `settings.patch_columns = {"in": [{id, label}], "out": [{id, label}]}` defines extra columns per side; values live on the port as `port.fields[<id>]` (strings). Core: `customColumns(doc)`, `sidesForDir(dir)` (`io` → both), `addColumnOps(doc, side, label)` → `{ops, id}` (ids unique across sides), `renameColumnOps`, `removeColumnOps` (also clears the values), `portFieldOps(doc, device, port, col, value)`, `cableMediumOps(doc, cable, medium)`, `PT_SORTS` (`map`, `name`, `category`, `patched`) with `sortBlocks(blocks, mode, vocab)` (stable) and `blockStats(block)` → `{ports, patched}`. A row carries `fields` only when its port has values. The CSV appends `<label> (in)` then `<label> (out)` columns, filled for rows of the matching side; Python mirrors it (`patch.custom_columns(doc)`, `patch_table_csv(blocks, columns)`), and the server, CLI and export callers pass the doc's columns, so the output is unchanged without custom columns. UI (Blocks mode): `+ Column` (`button.pt-addcol[data-side]`) in the first section heading per side, header buttons `.pt-colhead` rename (clearing the name removes, after a confirm), `input.pt-field[data-col]` per port; `select#pt-sort` (persisted as `fathom.ui.patchtable.sort`); per-block `button.pt-fold[aria-expanded]` plus `#pt-collapse` *Collapse all* / *Expand all* and the `c` shortcut (collapsed ids in the view state only), a block head shows `n ports · m patched`; a patched cable's dot is `button.pt-medium[data-cable]` that swaps to a media select and commits `cableMediumOps` (also in the Rows *Medium* column). Rows mode adds one `field:<side>:<id>` column per custom column.

DOM `mount(el, ctx)`: ids `#pt-filter-room`, `#pt-filter-disc`, `#pt-filter-text`, `#pt-only-patched`, `#pt-show-overlay`, `#pt-csv`, `#pt-print`, `#pt-mode` (`div[role=group]` with the **Blocks** / **Rows** buttons; URL key `mode=blocks|rows`), `#pt-split` (`button[aria-pressed]`, patch view above the table); blocks mode renders `section.pt-block[data-device]` (a §6.13.4 exemption) with "Patch…" buttons `button.pt-patch[data-port]`; rows mode is a DataTable (`ids {search: 'pt-filter-text', csv: 'pt-csv'}`, bulk action *Remove patch*, per-row `button.pt-remove`). Switching to blocks drops the table keys (`sort`, `pg`, `f.*`) from the URL.

### 6.7 Floor plan, rack, schedules, inventory (W4)

**`js/floorplan-core.js` (pure)**

```js
export function normToImage(fp, pt) {}          // {x,y} 0..1 -> image px
export function imageToNorm(fp, pt) {}
export function metersPerPx(fp) {}               // from calibration; null if none
export function distance(fp, a, b, units) {}     // a,b normalized -> {meters, text}
export function markerOps(doc, fpId, deviceId, pt) {}       // add or move (merge floorplans markers array)
export function removeMarkerOps(doc, fpId, deviceId) {}
export function calibrateOps(doc, fpId, p1, p2, dist, unit) {}
export function unplacedDevices(doc, fpId, room) {}         // devices in room without a marker on this plan
// P5B paths & cable runs (normalised plan coordinates; metres when calibrated, image px otherwise)
export const PATH_KINDS = ['tray', 'catwalk', 'trench', 'conduit', 'floor', 'other'];
export function metersPerNorm(fp) {}             // {x, y} metres per normalised unit; null if uncalibrated
export function polylineLength(points, fp) {}    // [[x,y]…] -> metres (calibrated) or plan px
export function nearestPointOnPath(path, pt) {}  // -> {point, t (segment index + fraction), dist} in normalised space
export function snapToPaths(fp, pt, maxNorm) {}  // -> {path, point, t, dist} | null (default radius SNAP_NORM = 0.02)
export function resolveRun(doc, fp, cable) {}    // -> {cable, plan, points, segments [{kind drop|path|free, path, length_m}], length_m, estimate_m, unit 'm'|'px', auto, via, from, to} | null
export function runsForPlan(doc, fpId) {}        // runs of every non-auto cable (and bundle with device ends) whose two ends are placed
export function estimateOf(run, cable, fp) {}    // length + slack_m + 2·drop_m + Σ elevation_m of the paths used; null when unit is px
export function estimateChanges(doc, fpId, only, roundTo) {} // [{cable, from_m, to_m}] where round-up(estimate) ≠ length_m
export function runLabel(run, units) {}          // formatLength or '?' when uncalibrated
export function addPathOps(doc, fpId, spec) {}   // {name, kind, points, color?, elevation_m?, note?} -> {ops, id 'pt-xxxxxxxx'}
export function updatePathOps(doc, fpId, pathId, patch) {}
export function deletePathOps(doc, fpId, pathId) {}  // also strips the id from every cable/bundle route.via
export function setRouteOps(doc, cableId, route) {}  // merge {route: {plan, points, via, slack_m, drop_m, mode}}
export function clearRouteOps(doc, cableId) {}       // merge {route: null}
```

**`js/rack-core.js` (pure)** — geometry `RU_PX = 22`, rack inner width 19" drawn as `RACK_W = 320` px, half width = 160 px.

```js
export function rackDevices(doc, rackId) {}       // -> [{device, u, height, face, side, depth}]
export function occupancy(doc, rackId, face) {}   // -> array index u (1..units) of {left:id|null, right:id|null}
export function collisions(doc, rackId) {}        // -> [{a, b, u, face}]
export function fits(doc, rackId, deviceId, u, opts) {}  // -> {ok, reason}
export function placeOps(doc, deviceId, rackId, u, opts) {} // opts {face, height, side, depth, force}
export function unplaceOps(doc, deviceId) {}
export function uToY(rack, u, height) {}          // top px of a block; respects numbering
export function yToU(rack, y, height) {}          // snapped, clamped to 1..units-height+1
export function ruLabel(rack, u) {}               // honours start_u (§4.4.7)
// Rackula features (§4.4.7; ids of items are 'item:<id>' wherever devices and items mix):
export const ITEM_TYPES = [];                     // §4.3.7 table
export function rackItems(doc, rackId) {}         // normalized items; unlabeled items get the type label
export function itemBlocks(doc, rackId, face) {}  // [{id:'item:'+id, item, type, u, height, face, depth, label, color, slots, x:0, y, w, h, behind}]
export function shelfCells(doc, rackId, itemId) {}       // [{slot, device|null}]
export function shelfChildBlocks(doc, rackId, face) {}   // [{device, item, slot, x, y, w, h, behind}]
export function itemFits(doc, rackId, itemId, u, spec) {} // {ok, reason, conflicts}
export function rackTotals(doc, rackId, info) {}  // §4.4.7, null for an unknown rack
export function racksByRow(racks) {}              // [{row, racks}], racks by (order ?? 1e9, name), a shared row grouped at its first rack
export function rackWidthPx(rack) {}              // 168 / 320 / 354 / 387
export function sideX(side, rack) {} ; export function sideW(side, rack) {}  // rack optional (width_in)
export function addItemOps(doc, rackId, spec) {}  // {ops, id}; spec {type, u?, height?, face?, depth?, label?, color?, slots?, force?}
export function moveItemOps(doc, rackId, itemId, u, opts) {}   // opts {face?, force?}
export function updateItemOps(doc, rackId, itemId, patch) {}
export function delItemOps(doc, rackId, itemId) {}             // unracks shelf children
export function placeOnShelfOps(doc, deviceId, rackId, itemId, slot) {}
export function duplicateDeviceOps(doc, deviceId, opts) {}     // {ops, id}; opts {rackId?}
export function duplicateRackOps(doc, rackId, opts) {}         // {ops, id}; opts {devices?}
```

`fits`, `firstFit`, `occupancy` and `collisions` count items; `faceBlocks` leaves out shelf children; `placement()` adds `shelf`, `slot`, `color`. Existing exports keep their signatures and behaviour for docs without the new fields.

DOM modules: `floorplan.js` `mount(el, ctx)`: toolbar `div.fp-toolbar[role=toolbar]` with `#fp-select`, `#fp-fit`, `#fp-zoom-out`, `#fp-zoom-in`, `#fp-upload` (file input, label *Upload plan…*), `#fp-dev-plan` (sample plans), `#fp-calibrate` (dialog `#fp-cal-distance`, `#fp-cal-unit`), `#fp-measure`, `#fp-layers`; tools that do not fit move into ⋯ (`button.fp-menu-more` → `#fp-menu`); the device list is an explorer (§6.13.2, key `plan-unplaced`, title *Devices*, *Unplaced* and *Placed* groups) whose `ul.ex-list` is `#fp-unplaced`; canvas `div.fp-viewport[role=application]`, markers `div.fp-marker[data-device]`; delete dialog `#fp-del-*`. **Paths and cable runs (P5B, FR-PLAN-10):** `#fp-paths` (tool, `aria-pressed`; click corners, double-click or Enter finishes, Esc cancels, Space adds the crosshair point; the sheet `form.fp-pathform` asks `#fp-path-name` / `#fp-path-kind`, `#fp-path-save` commits `addPathOps`), `#fp-runs` (toggle, `aria-pressed`, remembered in `fathom.ui.plan.runs`, on by default) and `#fp-export` (menu `.fp-export-pop` of `a.fp-export-item[data-fmt=svg|png|pdf][download]` to `api.floorplanExportUrl(project, fp, fmt, {runs: <toggle>, scene: <active preview>})`; one `HEAD` on the PNG route per mount: 400 `chrome_missing` leaves SVG only with the hint *Needs Chrome on the server*, 404 disables the menu) sit after *Measure* and overflow into ⋯ like the other tools. The runs layer is an `svg.fp-runs` under the markers: `polyline.fp-path.fp-path-<kind>[data-path]` (kind colours by class) and `polyline.fp-run[data-run]` (dashed `.fp-auto` for computed routes, colour from the cable medium's discipline) each with a wide transparent `.fp-*-hit` twin, plus `span.fp-runlabel[data-run][role=button]` labels in `div.fp-runlabels` at the midpoint offset along the normal (`tag · 12.5 m` / `41 ft` per `settings.units`; `?` with the title *Calibrate the plan to get lengths* when uncalibrated; coincident runs stack downwards). Runs are computed locally with `runsForPlan`; the server's `GET …/floorplans/<fp>/runs?scene=` (fetched once per plan and scene, again 1.5 s after a change) wins for `length_m` when its points match. A 404 from `/runs` hides the layer, the Paths tool, the Runs toggle and the bar for that plan. `.fp-runsbar` (bottom left) shows `.fp-runs-total` (*n runs · total*), the device filter chip `.fp-chip[data-act=clear-filter]` set by *Show runs for this device* in the marker menu (`[data-act=runs]`, also on right-click / long-press) and `#fp-estimate-all` (confirm lists up to six `tag: from → to` changes, then `POST …/runs/estimate {all: true, base_revision, round_to: 0.5}`). Selecting a run (label, stroke, Enter/Space) opens `#fp-runpanel` (right at ≥700 px, a bottom sheet below; 44 px targets under a coarse pointer) with `.fp-runhead`, `.fp-runends`, `.fp-runlen` *Length (plan)* (straight / via n paths / manual route), `.fp-runentered` *Length (entered)*, `.fp-runest` *Estimate*, the `.fp-viarow` chips (`[data-act=drop-via]` ✕), `#fp-use-estimate` (`POST …/runs/estimate {cables: [id], base_revision, round_to}`; the `updated` rows are applied with `store.applyRemote` and the toast *Length set to 12.5 m · Undo* reverts them; 409 reloads, 423 and 404 toast; without an API the estimate is committed locally), `#fp-edit-route` (`div.fp-handles`: `.fp-handle.fp-corner[data-corner]` drag / Delete / double-click to remove, `.fp-handle.fp-mid[data-seg]` adds a corner; a drop within 20 screen px of a path (`.fp-snapping`) appends it to `route.via` and keeps the route automatic, anywhere else converts it to `mode: 'manual'` points), `#fp-straighten` (`clearRouteOps`), `#fp-run-slack`, `#fp-run-drop`, *Cable details*. A selected path shows name, kind, length, corners, *Used by n runs*, `#fp-path-rename`, `#fp-path-rekind`, `#fp-path-elev` and `#fp-path-delete` (confirm mentions the runs that follow it). Read-only renders no Paths tool, estimate buttons, route handles or path fields. **Annotations and paste (FR-PLAN-18):** `#fp-paste` (*Paste plan*, beside *Upload plan…*; `navigator.clipboard.read()`, which browsers allow only over HTTPS, else a toast pointing to Ctrl+V / ⌘V) and a document `paste` listener (ignored in text fields and read-only): an image file or SVG markup (`image/svg+xml` or text that is an `<svg>` document) becomes a new plan named *Pasted plan* through `api.upload(project, 'floorplans', …)` when no plan is open; with a plan open `.fp-pastepop` offers `#fp-paste-plan` (*New floor plan*) and `#fp-paste-place` (*Image on this plan*); plain text pasted with the canvas focused becomes a text annotation. The harness (no API) uses object URLs. `#fp-annotate` (`aria-pressed`, after *Measure*, overflows into ⋯; hidden read-only) opens `div.fp-anbar#fp-anbar[role=toolbar]` (top centre, bottom on phones, left while the panel is open) with `.fp-antool[data-tool=an-text|an-note|an-image|an-box|an-circle|an-triangle|an-halfcircle|an-polygon|an-draw]`, `#fp-anno-finish` (`[data-act=finish-polygon]`, shown from a polygon's third corner) and `[data-act=close-anbar]` (one scrolling row on phones); *Image* is a `label[for=fp-anno-file]` (`input#fp-anno-file[accept=image/*]`): the file is uploaded with `api.upload(project, 'files', [file], {kind: 'photo'})` after `ctx.flush()`, its attachment applied with `store.applyRemote`, and the annotation committed at the view centre sized to the image's aspect. *Text* and *Note* place on a tap (or Enter at the crosshair) and open the editor with the text selected; *Box*, *Circle*, *Triangle* and *Half circle* drag corner to corner (a tap makes a default size) and release the tool; *Polygon* adds a corner per tap (drawn in the overlay) and closes on a tap on the first corner (3+ corners), a double-click, Enter or *Finish* (Esc cancels); the editor's `#fp-anno-rotate` (*Rotate 90°*) turns a triangle or half circle; *Draw* records one stroke per drag (simplified with `simplifyStroke` at ~1.5 screen px), stays on until Esc, and two fingers still pan and zoom. Annotations render in plan pixels inside the world under the runs and markers: `div.fp-an-imgs` (`img.fp-an-img`), `svg.fp-an-shapes` (`g.fp-an-shape` with a wide transparent `.fp-an-hit` twin) and `div.fp-an-texts` (`div.fp-an-text`, `div.fp-an-note`), each `[data-anno][data-type][role=button][tabindex=0]` for editors. Without a tool a tap selects (`.fp-anbox` frame plus one `.fp-anhandle` resize handle, 44 px and screen-sized), a drag moves, the handle resizes (text: width only; images keep their aspect), double-click edits the text, arrow keys nudge (Shift = larger steps), Delete removes, Enter opens the editor, Esc deselects. The editor `#fp-annopanel` (side panel ≥ 700 px, bottom sheet below) has `#fp-anno-text` (live preview while typing, committed on change; clearing a text removes it), `#fp-anno-size`, `.fp-swatches[role=radiogroup]` of `button.fp-swatch[role=radio][data-color]`, `#fp-anno-stroke`, `#fp-anno-fill`, `#fp-anno-delete` and *Done*. *Layers* (enabled whenever a plan is open) starts with `select#fp-grid[data-grid]` (*Off* plus the FR-PLAN-19 presets; disabled read-only and on an uncalibrated plan, with `#fp-grid-hint` *Calibrate the plan to draw a grid.*; the grid draws in `svg.fp-grid[data-grid]` under the annotations and the export menu adds `#fp-export-grid`), then `#fp-layer-annos` *Annotations (n)* (enabled read-only too; remembered in `fathom.ui.plan.annotations`); hidden annotations also leave the export links with `annotations=0` (`api.floorplanExportUrl(…, {annotations: false})`) and the export menu says so. `floorplan-core.js` exports `ANNOTATION_TYPES`, `ANNOTATION_LABELS`, `ANNOTATION_COLORS`, `ANNOTATION_COLOR_NAMES`, `TEXT_SIZES`, `STROKES`, `NOTE_COLOR`, `MARK_COLOR`, `annotationsOf`, `annotationById`, `annotationBox`, `textSizePx`, `strokePx`, `inkOn`, `cleanAnnotation`, `addAnnotationOps`, `updateAnnotationOps`, `deleteAnnotationOps`, `moveAnnotation`, `moveAnnotationOps`, `resizeAnnotation`, `rectFromPoints`, `simplifyStroke` and `annotationAttachments`. `DELETE …/files/<att>` answers 409 `in_use` while an image annotation uses the file. `rack.js` is the racks landing (§6.7.2); with a route id it mounts the rack page `page-rack.js` (§6.7.3). Both draw racks with `rack-elevation.createElevation` (§6.7.1). `schedules.js` tabs `a[role=tab]#sch-tab-<kind>[data-kind]` for `cables|ip|dmx|bom|patch|racks|labels` (`schedules/<kind>` in the URL), panel `#sch-panel`; `#sch-state` (select), `#sch-assign-tags` (`#sch-tag-scope`, `#sch-tag-pattern`), `#sch-bulk-add` (§6.13.9 wizard), `#sch-print`, `#sch-csv-all` (server CSV of every row), `#sch-pdf-all` (server PDF of every row, `format=pdf`; one HEAD probe per mount sets `aria-disabled` with a *needs Chrome* title on 400), `#sch-csv`; each kind is a DataTable (key `schedules.<kind>`, `ids {root: 'sch-dt', search: 'sch-filter', csv: 'sch-csv', filters: {disc: 'sch-disc', room: 'sch-room'}}`; `#sch-disc` filters a client-side Discipline column; in the app `#sch-room` is the Room column filter, in the harness a room select); BOM drill-downs open `openTableDialog` (keys `schedules.bom.cables`, `schedules.bom.devices`); the labels tab keeps its print sheet (`.sch-labels`, §6.13.4 exemption) and, with the API, adds `section.sch-devlabels` **Device labels** (FR-QR-05) right under the cable-label controls and before the cable sheet preview: `#sch-dl-preset` (select filled from `GET /api/v2/labels/presets`, default selected, option text `<label> — <w>×<h> mm`, options in `optgroup`s *Brady M511 cartridges* / *Sheet labels (laser / inkjet)* by `printer` — `labelPresetGroups`), `label.sch-dl-start` (shown for sheet presets: `input#sch-dl-start[type=number][min=1][max=<per_page>]` *Start at label*, sent as `skip=<start − 1>` on the preview and zip links — `labelSkip`; FR-QR-07; the note below switches between Brady and sheet printing advice), `#sch-dl-scope` (`all` | `room` — disabled when the header room is *All rooms* | `selected`), `#sch-dl-count`, the picker `.sch-dl-pick` (shown for `selected`: `#sch-dl-filter` search box, `ul.pick-list#sch-dl-list[aria-multiselectable]` of `li[role=option][data-pick][aria-selected]`, *Select shown* / *Clear*), and plain links `a#sch-dl-preview[target=_blank]`, `a#sch-dl-zip[download]`, `a#sch-dl-csv[download]` to `…/labels/devices?preset=&format=html|zip|csv` plus `room=` or `devices=` per scope (`aria-disabled` without a preset or devices). Preset, scope and selection live in the view state and survive re-renders; below 700 px the rows stack with full-width controls. Inline edits commit ops for doc-backed columns (cable tag/type/length/color/note/status; interface ip/vlan/mac/hostname/switch/switch_port; dmx universe/address/footprint/mode/channel). `inventory.js`: a DataTable (key `inventory`, `ids {table: 'inv-table', columns: 'inv-columns', csv: 'inv-csv', search: 'inv-filter', selectAll: 'inv-select-all', filters: {room: 'inv-room', status: 'inv-status', location: 'inv-location', kind: 'inv-kind', system: 'inv-system'}}`); `#inv-scope` (select: current room, all rooms, shared inventory), quick filters `#inv-q-warranty`, `#inv-q-serial` (URL key `quick`), `#inv-group` (group by location), `#inv-bulk-add` (wizard), `#inv-dups` (duplicates, with the API), `#inv-csv-all` (import-format export, in ⋯); bulk bar (`.dt-bulk`): `#inv-bulk-status`, `#inv-bulk-room`, `#inv-bulk-location`, `#inv-mark-installed`, `#inv-merge`; edit form `#inv-form-*`. Scope and grouping persist in the table state's `extra`. Knox parity (P1C, FR-INV-10..13): columns `condition` (chip `span.inv-status.inv-cond[data-condition]`, filter `#inv-condition`, values from `conditionsOf(vocab, meta)` — `vocab.conditions`, else `meta.conditions`, else `model-core.CONDITIONS`), `container` (button `.inv-container-link[data-container]` selects the container; filter `#inv-container`, `(empty)` = loose), `code` (`code.inv-code-text` + `button.inv-copy[data-copy]` copying `api.codeLink(code)`), and one `field:<key>` column per custom-field key in the doc (`fieldKeys(doc)`; the first three visible, the rest in the column panel; all `hideOnMobile`); CSV adds Condition, Container, Code. Quick filters `#inv-q-accessories` (no ports), `#inv-q-contained` (in a container), `#inv-q-containers` (kind `container`); bulk `#inv-bulk-condition` (`inventory.condition`, `__none` clears) and `#inv-bulk-container` (`device.container`, a container never stores itself); the edit form gains Condition and *Stored in*. At sm the table is `cards: true` (`.dt-cards`) showing name, kind, status, condition, container, code and Edit. Knox parity, second pass: a `qty` column (*Qty*, `device.count`, default 1, right-aligned, last in the local CSV like the server's); `section#inv-summary` above the table with tiles `.inv-tile[data-tile=units|value|in_use|free]` (*Units tracked*, *Gear value*, *Installed*, *Spare here*; the shelf's *Assigned* = installed + reserved is a different, org-wide number) from the server's inventory `summary` (fetched on mount, on scope change and 600 ms after a revision; `inventorySummary(doc, room)` computes a local fallback that only counts inventory costs) and location chips `button.inv-loc[data-location][aria-pressed]` with unit counts that toggle the Location column filter (`.inv-loc-temp` dashed for temporary locations, `.inv-loc-due` *due YYYY-MM-DD*, `.inv-loc-overdue` past it); with `api.crossInventory` the name cell gets `span.inv-elsewhere[data-elsewhere]` (*⚠ Also in <project>* or *⚠ Double-booked* `.inv-double`, title lists each project, device and room) from `elsewhereMap(GET /api/v2/inventory, project)` and the quick filter `#inv-q-elsewhere` *Also in other projects* appears when any unit matches. Schedules and inventory read rows from the server when `ctx.api` exists, else compute minimal rows locally from the doc (harness mode).

#### 6.7.1 Rack elevation — `js/rack-elevation.js` + `css/rack.css` (prefix `rk-`)

`createElevation(el, ctx, opts)` draws one or more racks. Every option is optional:

| Option | Meaning |
| --- | --- |
| `rack` | one rack id: embedded mode (`.rk-embedded`); no title links, and `setState` ignores `rack` |
| `racks()` | the racks to draw without `rack` (default `roomRacks` of the store room); state `rack: '*'` draws them all, an id draws that one |
| `face` | `front` \| `rear` \| `both` (default `front`) |
| `display` | `label` \| `image` \| `both` (default `label`) |
| `annotate` | an `ANNOTATION_FIELDS` key; `''` = none |
| `root` | an existing `.rk-root` that carries `rk-readonly`, `rk-printing`, `--rk-ru`, `--rk-w` and holds the ghost; `el` then gets only the viewport |
| `list` | `{el, accept(e)?, onLift()?, focus()?}`: a device list that starts drags (`startDrag`) and takes drops. A racked device dropped where `accept(e)` is true (default: inside `el`) is unracked, and `el` has `.rk-droptarget` while one hovers |
| `empty()` | the node drawn when there is no rack to show |
| `onChange(state, api)` | runs after every render |
| `onExternalDrop(payload, at)` | an external drag dropped on a free spot, `at = {rackId, u, face, shelf?, slot?, force?}`; the host creates the device or item |

The API is `{render, destroy, setFace(face), getState() → {rack, face, display, annotate}, setState({rack?, face?}), setOptions(o), focus(sel), route(r), startDrag(e, deviceId, fromList, grabEl), beginExternalDrag(payload, e), openMenu(target), closeMenu(), print(done), addToRack(deviceId, rackId?), addDevice(), templateInfo(dev), _state}`. `setOptions` sets `face` and `rack` like `setState`, merges every other key into the options (`display` and `annotate` are read from there) and renders. `route(r)` takes the face from `sub` (`front` \| `rear` \| `both`). The viewport carries the API as `__rkElevation` for tests. The module also exports `roomRacks`, `deviceById`, `disciplineOf`, `discColor` and `modelLine`.

- **DOM.** Each rack is a `section.rk-rack[data-rack]` holding:
  - `h3.rk-title`: `a.rk-pagelink` to the rack page (not when embedded or printing); `.rk-sub` with the units, the width when it is not 19″, the location and "numbered top-down"; and `.rk-facetoggle` at sm when the face is `both`.
  - `.rk-faces` of `figure.rk-face[data-face]`: a figcaption and `.rk-frame`, which holds the `.rk-rail` columns of `.rk-ru` labels (`ruLabel`) and `.rk-slots[data-rack][data-face][data-w]`.
  - With `annotate`, an `.rk-annot[data-face][data-field]` column beside each face, one `.rk-anno[data-device]` row per device (`annotationValue`).
  - `ul.rk-warnings`: overlaps and out-of-range blocks, naming items by label, else by type label.
- **Blocks.**
  - `div.rk-block[data-device][data-rack]` is a racked device.
  - `div.rk-block.rk-onshelf[data-device][data-shelf][data-slot]` is a device drawn inside its shelf cell.
  - `div.rk-item.rk-item-<type>[data-item][data-rack][data-type]` is an accessory; each type looks different, and a shelf draws its `.rk-cell`s.
  - Classes: `rk-behind` (a full-depth block of the other face, named "Rear of …"), `rk-collide`, `rk-selected`, `rk-planned`, `rk-1u`, `rk-hl` / `rk-dim`.
  - A focused block shows a `.rk-more` ⋯ button. The fill is `blockColor` and the text `textColorOn`.
- **Size.** Blocks are placed in percent of `rackWidthPx(rack)`, so 10, 21 and 23″ racks keep their proportions; a rack is `var(--rk-w) × width_px / 320` wide. `fitWidth` measures only the racks drawn and sets `--rk-w` between 200 px (120 px with both faces or an annotation column) and 320 px, again after every change. `--rk-ru` is 22 px, 44 px under a coarse pointer.
- **Faces.** `both` draws front and rear side by side at md/lg. At sm it draws the last single face, and `.rk-facetoggle` flips it. Printing draws both faces.
- **Display.** `image` and `both` draw `deviceImage` (base `ctx.appRoot`; device attachments through `ctx.api.fileUrl`) with `.rk-showimg`. `both` lays the label over the image (`rk-imglabel`) with the airflow glyph `.rk-air`. An image that fails to load falls back to the label. Template info comes from `doc.templates`, else `loadTemplateInfo` for the racked devices.
- **Highlight.** Selecting a racked device highlights the devices it shares a cable with (`rk-hl`; the rest `rk-dim`). A store `highlight` event takes precedence.
- **Drag.**
  - The ghost `.rk-ghost` is `rk-ok`, `rk-bad`, `rk-force` (Alt/Option over an occupied RU; never over a shelf cell) or `rk-float`.
  - A drop on the other face's column takes that face. A device dropped on a free shelf cell goes through `placeOnShelfOps`; one dropped on the list is unracked.
  - A forced drop commits with a label ending in `(collision)` and a warning toast (§4.4.7 known difference 6). Moving an item to another rack gives it a new id (known difference 5).
  - Dragging the background pans the viewport.
- **Keys on a device block.**
  - ↑/↓ move 1 U (Shift: 5 U; Alt: force). On a shelf, ↑/↓ lift the device off above or below, and ←/→ move it to the next free cell.
  - Delete or Backspace unracks it.
  - Ctrl/⌘+D duplicates it (`duplicateDeviceOps`; it stays unracked, with a warning, when nothing fits).
  - `r` flips front ↔ rear (refused on a shelf).
  - `[` / `]` move it to the previous / next rack at the same U when it fits (among the drawn racks; every rack when embedded).
  - Shift+F10 or the context-menu key opens the block menu. Enter or Space selects it and opens the inspector. Esc clears the selection.
- **Keys on an accessory.** ↑/↓ (Shift, Alt as for devices); Delete or Backspace removes it (`delItemOps`; a shelf that holds devices asks first, and they become unracked); Ctrl/⌘+D, `r` and `[` / `]` as for devices; Enter, Space, Shift+F10 or the context-menu key opens the menu; Esc.
- **Block menu** (`.rk-menu[role=dialog]`; at sm a `.rk-sheet` bottom sheet with `.rk-menu-back`). It opens on right-click, a 500 ms press, the ⋯ button or the keys.
  - For a device: Face, Side and Depth segments (fixed on a shelf, with a note); colour swatches (one per distinct category colour, plus a clear that removes `rack.color`); a rack select `.rk-menu-rack` with Move (first fit; full racks are disabled); Shelf (up to 8 free cells across the drawn racks); Duplicate; Off the shelf; Unrack; Open.
  - For an accessory: Label (`.rk-menu-label`; empty clears it), colour, Cells 1–4 (a shelf; shrinking asks first when devices would be unracked), a Height stepper, Face, Depth, Duplicate, Remove.
- **External drop.** `beginExternalDrag(payload, e)` starts a drag the host began elsewhere and returns false when the elevation is read-only.
  - The payload is `{kind: 'template', entry, template}` (ghost height `template.ru` ≤ 60; `width: half` takes the left side; `full_depth: false` is half depth) or `{kind: 'item', type}`.
  - The drag tracks document pointer events. A drop on a free spot calls `onExternalDrop`; a free shelf cell (templates only) passes `shelf` and `slot` with the shelf's `u` and face.
  - Esc, a drop outside a rack or on a taken spot cancels it ("Drop cancelled.").
- **Viewer** (`ctx.store.readOnly`): `.rk-readonly`; no drag, no edits and no menu actions, but focus, Enter and panning still work.

#### 6.7.2 Racks landing — `js/rack.js` + `css/rack-toolbar.css` (prefix `rkt-`)

`mount(el, ctx)` for the `racks` view without an id builds the chrome around one elevation and loads `explorer.css`, `rack.css`, `rack-toolbar.css` and `rack-palette.css` (`ctx.ensureCss`, or `<link>`s next to `plan.css` in the harness).

- **Toolbar** `div.rk-toolbar.rkt-bar[role=toolbar]`, in groups:
  - `#rk-select` (*All racks (n)*, then the racks in `racksByRow` order), `#rk-add` *New rack*, `#rk-edit`.
  - `#rk-face`: a segmented control `.rkt-seg` of `button[data-value][aria-pressed]` front / rear / both. A click on a segment picks it; a click on the group itself flips front ↔ rear.
  - `#rk-display`: the same control for label / image / both.
  - `#rk-annotate`: a menu button (*Annotate: <field>*) over `ANNOTATION_FIELDS`.
  - `#rk-library` (`aria-pressed`, controls `#rk-library-panel`), `#rk-accessory` (a menu of `ITEM_TYPES`), `#rk-export`, `#rk-print`, `#rk-more` ⋯, `#rk-help` `?`, and a `.rk-readout[role=status]`.
- **⋯ menu**: *New rack from template…* and *Import from Rackula…* (both need the API), *Duplicate rack…*, a separator, *Export…*, *Print*, *Keyboard shortcuts*. Menus are `.rkt-menu`.
- **Shortcuts.** `?` (or the help button) opens the `.rkt-help` popover, a `dl.rkt-keys` of the rack keys: `i` cycles the display, `a` cycles the annotation, `?`, ↑/↓, Shift+↑/↓, `[` `]`, `r`, Ctrl/⌘+D, Delete, Enter, Esc, Alt/Option + drop, and the phone swipe. `i`, `a` and `?` are ignored with a modifier, while typing, inside the library or a menu, while a dialog or the search palette is open, and while the rack form is open. Esc with focus on the page body closes the library.
- **Persistence.** Face, display and annotation are written as plain strings under `fathom.ui.rack.face`, `.display` and `.annotate` (§6.14) and read back on mount; an unknown value falls back to front, label and none. `getState()` is `{rack, face, page}`.
- **Rack form** (`#rk-f-*`): name, units (1–60), numbering, location, `#rk-f-row` *Row / bay* (with the `#rk-f-rows` datalist of existing rows), `#rk-f-width`, `#rk-f-form`, `#rk-f-start` *Label of RU 1*, `#rk-f-weight`, `#rk-f-maxload`, `#rk-f-power`, notes. A default value (19″, cabinet, start 1) is saved as null; delete asks first.
- **Unracked devices**: an explorer (key `racks-unracked`, list `#rk-unracked`, a D9 drag list) with grips, Add buttons, discipline chips (only with two or more disciplines) and a *Shared inventory* group.
- **Library** `aside#rk-library-panel.rkt-lib` around `mountRackPalette` (§6.13.11): a right-hand panel at lg, an overlay at md, a bottom sheet at sm.
  - The target rack is the rack shown, else the only rack, else the paged rack at sm; otherwise a *Which rack?* dialog (`.rkt-picks`) asks.
  - Add or a drop is one commit, *Add <name> to <rack>*: `deviceFromTemplate` plus `placeOps` at the first fit (using `ru`, `width` and `full_depth`; the rear face when the face shown is rear), or `placeOnShelfOps` for a shelf cell, with `force` when the drop was forced. The full template is fetched first when the entry has no ports.
  - A drag from the palette goes through `beginExternalDrag`. While it runs at md/sm the panel gets `.rkt-lib-dragging` and slides out of the way.
- **Accessories** (`#rk-accessory`): `addItemOps` at the first fit in the target rack (chosen as for the library, asking when needed), on the rear when the face shown is rear; a toast when nothing fits.
- **Totals chip** per rack, `p.rkt-totals[data-rack]`: *n U free* (`rkt-full` at 0), *W / limit* and *kg / max* (shown when > 0 or when the rack has a limit). A part over its limit is `.rkt-over` and the chip `.rkt-warn`.
- **Bays** (md/lg): racks sharing a `row` form `.rkt-row[data-row]`, with `h3.rkt-row-title` (*<row> · n racks*) and a horizontally scrolling `.rkt-strip`. Racks without a row go into `.rkt-row.rkt-norow > .rkt-strip.rkt-wrap`. When no rack has a row, nothing is grouped.
- **Pager** (sm, *All racks*, more than one rack): the root gets `.rkt-paged` and shows one rack at a time, with `.rkt-pager` = `#rk-prev`, a label *<row> · <name> · i of n* and `#rk-next`. A horizontal swipe on the background of at least 60 px, and more than 1.5× the vertical movement, pages (never during a block drag). Selecting a device pages to its rack.
- **New rack from template** (dialog): `.rkt-tpls` radios over `GET /api/v2/rack-templates`, `#rkt-tpl-name`, `#rkt-tpl-location`. It flushes pending ops, POSTs `…/racks/from-template` `{template, room (the current room; '' for all rooms), name, location, base_revision}`, reloads the doc and selects the new rack.
- **Import from Rackula** (dialog): `#rkt-imp-file` (`.yaml`, `.yml`, `.json` or `.zip`; a zip is sent as `zip_b64`) or `#rkt-imp-text` (an `http(s)` link or a long token with no whitespace and none of `:{}[]` is sent as `url`, anything else as `text`).
  - *Preview* POSTs with `room` = the current room (left out for all rooms) and shows the summary, the warnings and two DataTables, `racks.import.racks` and `racks.import.devices` (not persisted, 25 rows a page).
  - *Apply* POSTs `apply: true` + `base_revision`, reloads, and shows the imported rack when there is exactly one.
- **Duplicate rack** (dialog): `#rkt-dup-rack` and `#rkt-dup-devices` (checked by default) → `duplicateRackOps`.
- **Viewer**: Library and Accessory are hidden, New and Edit are disabled, and ⋯ holds only Export, Print and Keyboard shortcuts; the root gets `.rkt-ro`.

#### 6.7.3 Rack page — `js/page-rack.js` + `css/page-rack.css` (prefix `rp-`)

`mountRackPage` serves `racks/<id>/<tab>[/front|rear|both]` with an explorer of racks (`#rp-racks`) and an entity header (§6.13.3).

- **Tabs** `rackTabs(doc, rack)`: `overview`, `elevation`, `devices`, `accessories`, `cables`. An unknown tab or face is replaced in the URL.
- **Badges**: *n collisions* (`err`; opens the elevation at that face), *n devices outside the rack* (`warn`), *Over max load* and *Over power limit* (`warn`, titled with the numbers).
- **Actions**: *Edit* (*Details* for viewers; opens the rack drawer) and *Print* (this rack, both faces). Editors get a ⋯ menu with *Export…* (`openRackExport` for this rack and face), *Open viewer page* (`<appRoot>p/<n>/rk/<rack>`, new tab), *QR code…*, *Duplicate rack…* and *Delete rack* (asks first, then opens the landing). Viewers have no ⋯ menu; Export, *Viewer page* and QR sit in the bar.
- **Overview**: `summaryCards('rack', …)` with `rackTotals` and `loadTemplateInfo` as `.rp-card`s (`.rp-card--warn` and `.rp-card-warn` over a limit), then the notes.
- **Elevation**: `nav.rp-faces` of `a.rp-face[data-face]` (`aria-current`) for front, rear and both; `.rp-display` of `.rp-display-opt[data-display]`; an annotation picker `.rp-ann-btn` with `#rp-ann-menu` of `.rp-ann-opt[role=menuitemradio]`; and *Add device…* `.rp-add` for editors when `ctx.pickDevice` exists. Display and annotation persist under the §6.14 keys (JSON-quoted values are accepted on read); the face comes from the URL only.
- **Accessories**: `#rp-acc-type` + `.rp-acc-add`, then a DataTable (key `rack-accessories`, project scope) of the items. Columns: U (`input.rp-acc-u` with the printed label; a change goes through `moveItemOps`, and a refusal toasts and resets the value), Type, Label (`input.rp-acc-label`, `updateItemOps`), Face, Depth, Slots (*used / n used*), Weight, and `.rp-acc-del` (asks first when a shelf holds devices). Rows carry `data-type`; viewers get plain cells.
- **QR dialog**: `.rp-qr-img` with `src` `<appRoot>api/v2/projects/<n>/qr/rack/<rack>.svg`, fetched first so that a 409 `no_public_url` shows an explanation instead (set the Public URL in Settings → Project, or `FATHOM_PUBLIC_URL`); `.rp-qr-url` (the viewer link) and `.rp-qr-print` (prints with `html.rp-qr-printing`).
- **Duplicate**: `#rp-dup-devices` (unchecked by default) → `duplicateRackOps`, then the new rack's overview.

#### 6.7.4 Import from photos — `js/photo-import.js` + `js/photo-import-core.js` + `css/photo-import.css` (prefix `pi-`)

- Entry `#inv-photo-import` *From photos…* next to *Bulk add* in the inventory actions, fed by `api.photoImportStatus` on mount and on mode change: hidden for `not_configured` / `disabled` (`showEntry`), in read-only mode and for viewers; otherwise shown, with `aria-disabled="true"` and `data-reason` when unavailable (a click toasts `unavailableText(status)`, e.g. *Only admins can import from photos on this server.*).
- Wizard `[data-wizard=photo-import]` (§6.13.9): **Photos** — `.pi-dest[data-local][data-provider]` first (*Leaves your network* / *Stays on your network*, `destinationText`, the no-retention line), `#pi-files` (JPEG, PNG, WebP, GIF; up to 4), `.pi-thumbs` with remove buttons, `#pi-hint`, `#pi-room` (current room or *Shared inventory*), `#pi-consent` labelled `consentLabel(dest, n)` (*Send 2 photos to OpenAI (api.openai.com) in one request*), reset whenever the photos change and used up by each send; Next needs photos and, when a request would be made (no reply yet for this photo set, note and room), a fresh tick. Photos are drawn on a canvas and re-encoded (`fitSize`, JPEG 0.85). **Read** — one request per confirmation (`.pi-reading`, then `.pi-read-ok` or `.pi-read-error[data-code]` with `#pi-retry` *Send again to <destination>* — *Send again as plain text to <destination>* with `[data-plain]` for `tools_unsupported` — and the note that this makes one more request; `images_unsupported` adds the Settings hint; without a fresh tick `.pi-read-wait` sends nothing). **Check items** — `#pi-status` (Installed, Spare, Planned) and one `fieldset.pi-item[data-index]` per proposal (`.pi-low` for low confidence) with inputs `item-<i>-<field>`, a keep box and `.pi-plan` (*Creates 2 devices with their own serials or tags + 1 device ×4*, `planText`); `#pi-add-row`; errors from `itemErrors`. **Review** — totals (`planTotals`) and the list; submit *Add n devices* → `api.photoImportApply`, `store.applyRemote(ops)`, toast with `.pi-undo` (inverse ops). Photos and items are dropped when the dialog closes.
- `photo-import-core.js` (pure): `planUnits` mirrors `photo_import.plan_units` (pinned by `tests/fixtures/photo_import_contract.json`), `parseIds`, `quantityOf`, `cleanItems` (the apply shape), `consentFor(dest, plainText)`.
- Settings › Assistant card **Photo import** `[data-card=photo-import]`: `#adm-llm-photo` (opt-in), `#adm-llm-photo-role` (*Editors and admins* / *Admins only*), `#adm-llm-vision-model` (optional), saved with the rest of the form.

#### 6.7.5 Import documentation — `js/doc-import.js` + `js/doc-import-core.js` + `css/doc-import.css` (prefix `di-`)

- Entry: Imports view card `[data-card=doc-import]` with `#imp-doc` *Import documentation…* for writers; `#imp-doc-assistant` says when the Helper is off (`assistantNote`). A click loads `api.docImportStatus` and opens the wizard.
- Wizard `[data-wizard=doc-import]` (§6.13.9): **Files** — `.di-dest` first when the Helper is offered (shared `image-consent.js` `destinationBanner`), mode radios `#di-mode-local` *Read here* / `#di-mode-assistant` *Read with the Helper* (disabled with the reason; `#di-assistant-off` when not configured or not opted in), `#di-files` (up to 8; photos re-encoded as in §6.7.4, other files sent unchanged), `.di-files` with remove buttons, the Vectorworks tip `.di-vwx-tip`, `#di-room`, `#di-hint` (Helper only). **Pages** — `api.docImportInspect`; one `.di-card[data-kind]` per file: PDF page grid `.di-page` (thumbnail, `input[name=di-page][value=n]`, text size; *First 8* / *All* and *None*), XLSX sheets `input[name=di-sheet]`, table shape, text preview, `.di-problem[data-code]` + `.di-help` for Vectorworks and other unreadable files. With the Helper: `#di-scope` lists exactly what is sent (`scopeLines`: every file with its pages or sheets, the note, the room) under the destination, and `#di-consent` is labelled `consentLabel` (*Send 2 files (as listed) to OpenAI (api.openai.com), model gpt-4o, once*). Ticking it draws a new nonce; any change of files, pages, sheets, note, room or mode clears it, and so does every send. Next needs a consent unless that exact scope was already read. **Read** — `api.docImportRead`: one request per consent; `.di-read-ok` with the `read` lines and notes, or `.di-error[data-code]`: with the Helper `#di-retry` *Confirm again…* goes back to Pages for a new consent (nothing is retried), locally it reads again; `destination_changed` / `scope_changed` reload the status. **Select** — `#di-status`, devices `#di-devices` (`.di-dev` rows: keep box `di-dev-<i>`, name, kind, model, count; `.di-linked` for existing devices, template and low-confidence tags, sources) and connections `#di-connections` (`.di-conn` with `.di-warn` when an end is not selected, `connectionProblem`); renaming a device renames its connection ends (`renameEnds`); *All* / *None* per list; `.di-sel-sum`. **Review** — the selection, left-out connections; submit → `api.docImportApply`, `store.applyRemote(ops)`, toast with `.di-undo`. Files and candidates are dropped when the dialog closes.
- `doc-import-core.js` (pure): `scopeOf` (mirrors `doc_import.scope_of`), `scopeLines`, `consentLabel`, `scopeErrors`, `pageRanges`, `selection`, `applyBody`, `readLine`. `image-consent-core.js` (pure, shared): `destinationText`, `destinationName`, `consentFor`, `newNonce`, `fitSize`, `b64Bytes`; `image-consent.js`: `destinationBanner`, `nonce`, `readPhoto`, `readFile`.
- Settings › Assistant card **Documentation import** `[data-card=doc-import]`: `#adm-llm-doc` (opt-in for the Helper; local reading needs none), `#adm-llm-doc-role`.

### 6.8 Inspector, assistant UI, admin views, search palette (W5)

- `js/inspector.js`: `export function mountInspector(el, ctx)` → handle; renders the current selection's form; field changes → ops via `ctx.commit` (text debounced 400 ms, one op per field burst). Device sections: Identity (its Room, System and Location rows are `div.field[data-pick=room|system|location]`: for editors the label cell `.ins-pick-label` holds `a.ins-manage[data-manage]` *Manage* to Settings › Venues & rooms, Rooms › Systems and Rooms › Locations with `?hl=<current id>`; System and Location end with the option *New system…* / *New location…* (value `__new__`), which prompts for a name and commits the new entity plus the device's reference as one change (`newSystemOps` in the device's room, else the current or first room, discipline from the device; `model-core.newLocationOps`, in the device's room); an empty list reads *No systems yet* / *No locations yet* with the hint `.ins-pick-hint[data-hint]` *Pick “New system…” to add one.*; the rack inspector's Room and Location rows behave the same), Map placement, Ports (table editor + bulk add + apply template), **Console channels** (§6.8.6, only when the device has channels persisted or in the overlay), Rack, Inventory, Network interfaces, DMX, Attachments (upload/list), QR, Notes. Cable: endpoints (pickers), medium, tag, type, length (unit aware), color, channels, status, bundle, signal, note. Port: label, name, medium, connector, channels, note, connected cables. Rack, floor plan, marker: their fields. Devices, ports and channels carry a **Trace path** button (§6.8.7).
- Drawer content (D4, B.3 INS): the inspector renders into the drawer host `#app-inspector` (§6.13.5 owns modes, focus, Esc). Header `div.ins-head.ins-title[data-kind]`: `.ins-head-row` (`.ins-glyph`, kind label, `a.chip.ins-open-page` to the entity page for devices, rooms and racks, `button.ins-close`), `h3` title, `.ins-head-meta` (`span.ins-status[data-status]` status pill, subtitle), then `div.ins-badges` (review badges on their own row: `[data-badge=dups]` possible duplicates, `[data-badge=problems]` open problem reports of `doc.problems` for the device; each jumps to its section). Every section is `details[data-section=<key>]` (device keys `identity`, `map`, `ports`, `console`, `rack`, `inventory`, `clock` (*Clock & network*: clock role, source, sample rate, network tier; open when set), `net`, `dmx`, `files`, `procedures`, `problems`, `qr`, `notes`, `dups`, `merged`; port `cables`, `fields`; cable `endpoints`, `fields`; channel `fields`, `input`, `fedby`, `sends`, `groups`, `members`, `outputs`; rack, floor plan, marker, bundle, room `fields`). With ≥ 3 sections a sticky index `nav.ins-index` of `a.ins-index-chip[data-sec][href]` deep links (`sel=…&sec=<key>`) leads; `focusSection(key)` opens and scrolls to the section and writes `sec` (the shell calls it with the URL's `sec`). Ports lead with *Now connected* (`section cables`: `.ins-now-row[data-cable]` with direction, far end `.ins-now-peer`, cable chip `.ins-now-cable`, Trace), then the port fields; cables lead with *Endpoints*. Open/closed state of sections the user toggled persists per entity kind in localStorage `fathom.ui.inspector` (`{"v": 1, "open": {"<kind>": {"<section>": bool}}}`); defaults open: identity, ports, endpoints, fields, console. Viewers get a read-only drawer; an unknown selection says it was not found.
- Device *Inventory* section, Knox parity (P1C): leads with *Condition* (`boundSelect` on `inventory.condition`, options `conditionsOf(vocab, ctx.meta)`, empty `—`); non-containers get *Stored in* (select over `containerDevices(doc)`, writes `device.container`, `null` clears); containers get *Holds (n)* (`.ins-holds-row` > `ul.ins-holds` of `a.ins-holds-link[data-device]` selecting the content); *Code* (`.ins-code[data-code]`: `code.ins-code-text` as `XXXX-XXXX`, `button.ins-copy-link[data-copy]` copies `api.codeLink`, `img.ins-qr-thumb` from `api.qrUrl`; `—` without a code — codes are server-assigned, never edited here); *Custom fields* editor at the end (`.ins-fields[data-fields]`, `button.ins-field-add`, rows `.ins-field-row` of `input.ins-field-key` (≤ 40 chars) / `input.ins-field-val` / `button.ins-field-rm`, ≤ 32 rows). Each change writes the whole `inventory.fields` object in one `merge` op (removed keys → `null`, empty → `fields: null`); a duplicate key marks both rows `.ins-field-dup` and shows an `inlineError` in `.ins-fields-err` without committing. Read-only for viewers.

#### 6.8.6 Console channels (inspector)

- Pure helpers in `js/console-core.js` (Node-tested): `effectiveChannels(device, overlay)` mirrors `console.effective_channels` (`{channels, links, source: device|overlay|none, pending}`), `groupChannels` → Inputs (`input`, `stereo_input`) | Buses (`mix`, `aux`, `group`, `matrix`, `stereo`, `mono`, …) | DCAs (`dca`, `mute_group`) | Racks, `channelLabel` / `channelTitle` (same wording as the Python), `channelIndex(links)` (per channel: `inputs`, `sends`, `feeds`, `outputs`, `direct`, `insertSend`, `insertReturn`, `dca`, `mute`, `members`), `endpointText(ep, ctx)` (port label + channel number + Dante name from `overlay.channel_labels`, console title, rack side, or the text), `routePeer(routes, dev, port, ch, dir)` (far end of an overlay route), `channelSummary`, `filterChannels`, refs `channelRef(dev, ch, tag?)` → `dev:@in-12`, `portChannelRef`.
- Device section *Console channels (n)*: a note + **Apply to device** (POST `…/channels/apply`, then reload doc and overlay) when the set is overlay-only or a newer import differs; segmented control `Inputs n | Buses n | DCAs n | Racks n`; a filter box (matches title, name, fed-by / goes-to text, Dante channel); dense rows `button.ins-chan[data-channel]` — title `CH 12 · Bass`, sub line `← Dante Primary 17 “17 Bass” (Rio3224 · Bass 17) · → ST L, MIX 1 · DCA 1 · BAND` (or `no input patch` / `nothing patched`). Tapping a row selects `{type: "channel", device, channel}` (hash `sel=channel:<dev>:<ch>`; patch view highlights the console card without re-selecting it). Editors can add a channel (`nextChannel`: next free index of a kind, `source: "user"`).
- Channel inspector: head (kind, title, device, import source) with a back button; actions *Trace path* and *Show console in patch view*; sections *Channel* (name, label override, colour, icon, note → `merge` on `devices[].channels`, the edited channel gets `source: "user"`), *Input patch* (inputs / insert returns with remove ×; picker: a port of this device (+ channel number when `channels > 1`), a rack side, or free text), *Fed by* (buses and racks: the channels sending into it, tap to jump), *Sends* (inputs → every bus; mix/aux/group → matrix / stereo / mono; chip toggles; note that nothing is assumed, not even Stereo L/R), *DCA / mute groups* (chip toggles), *Members* (DCA / mute group: chips over inputs and buses), *Output patch* or *Direct out & inserts* (links to ports / text with remove ×; picker adds `output_patch` or `direct_out`), *Delete channel* (removes its links too). Every edit is one `merge` op on `devices[].channel_links` (whole array, user links stamped `source: "user"`; `console-core` editors are pure and idempotent). Everything is read-only while the set is overlay-only — apply first.

#### 6.8.8 Swap device dialog (FR-LIB-09)

- `js/swap-core.js` (pure, Node-tested): `optionsFor(plan, row)` (*Automatic: <port>* / *Automatic: no match*, the new ports in optgroups by group with `(from <old port>)` on ports another row maps to, *Keep the old port*, *Drop the port [and delete N cables]*), `needsAttention(row)`, `orderedRows(plan, onlyAttention)` (unresolved, error, warn, then port order), `summaryChips(plan)`, `blocker(plan)` (why Swap is disabled), `endpointText`, `formatValue`, `MATCH_LABELS`.
- `js/swap-ui.js`: `openSwapDialog(ctx, deviceId, {template?, discipline?})` → `ctx.pickTemplate({title: 'Swap <name> to…', ok: 'Use this preset', discipline})` (an edited preset has no id and is refused with a toast), then a wide dialog `.app-dialog.sw-dialog` (CSS `css/swap.css`, prefix `sw-`, loaded on first open): From → To with *Change template…*, *Rename to "<template name>"* when the names differ, the explanation of what is kept, a live status line, an alert callout while decisions are pending, chips, the toggle *Only connected or labelled ports (n of N)* (on by default), the mapping table `table.sw-table` (`tr[data-port][data-status]`, a `select.sw-pick[data-port]` per row, *Keep old port* / *Drop with cables* buttons on unresolved and error rows), then *Changes* / *Kept*, warnings and *Reset my choices*. Every change re-runs the preview; *Swap device* (`[data-action=swap]`) is disabled until `plan.applicable`, re-previews when the store revision moved, then commits `plan.ops` with the summary as the undo label, toasts and selects the device. Below 700 px the dialog is a bottom sheet and rows are cards; under `(pointer: coarse)` selects and buttons are ≥ 44 px. The mapping table is exempt from D9 (an editor grid in a dialog, like the merge table).

#### 6.8.7 Trace drawer

- `js/trace-ui.js` (no dependency on `app.js`, also loaded by the public device page): `openTraceDrawer({from, title, sub, direction, dca, fetchPaths, actions, onHop, onClose})` renders `.trace-backdrop > .trace-sheet[role=dialog]` — a right-hand drawer from 720 px up, a full-screen sheet below (`static/css/trace.css`): sticky header (eyebrow *Signal path*, title, sub, ×), controls (segmented `← Upstream | Downstream →`, *DCA hops* checkbox → `dca=1`, *Copy as text* → the `text` lines, optional actions such as *Open in patch view*), a status line (`n paths · m incomplete`), then one `section.trace-path` per path: hops grouped by device (`chainOf(path)` uses the hop's `device_name` and strips the `Device · ` prefix from `label`), each hop with its `via` chip (`cable c-0001`, `dante route`, `input patch`, `internal`, …) and a kind tag (`console`, `stream`, `control`, `note`); an incomplete path ends with a warning line `⚠ <reason>`. Escape / backdrop / × close; focus returns to the opener. In the editor a hop is clickable: it selects that channel / port / device in the inspector and closes the drawer.
- `bindTraceButtons(root, {base, project})`: any `[data-trace="<node ref>"]` (`data-trace-title`, `data-trace-sub`, `data-trace-dir`) opens the drawer over `fetch(base + "api/v2/projects/<p>/trace?…")`. The viewer device page (`/p/<n>/d/<id>`) renders *Console channels* tables (Inputs, Buses, DCAs & mute groups, Racks: channel, name, fed by, goes to, DCA / mute, members) from `console.effective_channels` plus a *Trace* button per channel (inputs trace upstream, the rest downstream), per port and for the whole device, and loads `trace-ui.js` + `trace.css`; build output (`link_style="build"`, no API) renders the tables from the doc alone and no buttons.
- `js/assistant-ui.js`: `export function mountAssistant(el, ctx)`; calls `ctx.api.ask(project, {question, room, use_llm, history})`; renders summary (escape HTML, then `**x**` → `<strong>`), path chips (`button.ast-chip[data-device][data-port]`), numbered checks with checkboxes (state local), notes, suggestion card (`#ast-suggest-yes`, `#ast-suggest-no`), "AI notes — verify" block when `llm.used`; offline → message "The assistant needs the server" plus local `traceLocal` path suggestions for any device named in the question.
- Helper panel, Knox parity (P4C; styles in `static/css/assistant.css`, loaded with `ctx.ensureCss`): a status line `.ast-status` under the composer — `span.ast-status-llm[data-llm=on|off]` reads *Deterministic mode (no model configured)* (or *Deterministic mode (<reason>)*) until an answer says otherwise, then `<provider> · <model>` from the answer's `llm`; `details.ast-tools` (collapsed, hidden without tools) lists `used_tools` as `Used: search, trace` with `span.ast-tool[data-tool]` chips carrying `args_summary`. **Proposed changes** card `.ast-proposal[data-proposal=<id>][data-state]` when the answer has `proposal {id, summary[], ops, applicable, problems, expires}`: `ul.ast-proposal-summary` (bold markup as in summaries), `.ast-proposal-problem` warn lines, `#ast-proposal-yes` *Yes, apply* (editors only; disabled when `!applicable` or no ops) and `#ast-proposal-no` *No, leave it* (hides the card). Yes flushes the queue, then `api.applyProposal(project, {proposal, id, base_revision: store.revision})`; on success the ops are applied to the store (`applyRemote` + `setRevision`), `ctx.reload()` fetches the server doc, the card becomes `[data-state=applied]` (*Applied as revision n*) and the toast *Applied · <summary>* carries `button.ast-undo` that commits the inverse ops (`invertOps` on the pre-apply doc) as a normal, undoable local edit. 423/`locked` → `.ast-proposal-err` *Editing is locked…*; 409 → *The system changed since this answer. Ask again…*; the card stays. Viewers (and a locked store) get `[data-state=readonly]` with a hint and no buttons; a passed `expires` gives `[data-state=expired]` *Proposal expired — ask again*. **Attach** (`button.ast-attach`) opens `ctx.openDialog` *Attach files* (`.ast-pick` of `label.ast-pick-row[data-att]` with a checkbox, the name, the owning device and a `span.ast-pick-kind[data-kind]` chip; a project without files says so) and **Paste manual text…** (`button.ast-manual`) opens a sheet with `textarea#ast-manual-text` (≤ 20 kB, `.ast-manual-count`). Choices show as `.ast-attached` chips (`span.ast-att[data-att]`, `.ast-manual-chip`, each with `button.ast-chip-x`) and go with the *next* question only: the request gets `attachments: [ids]`, the current turn appended to `history` as `{role: 'user', text, attachments}`, and `manual_text`; later turns keep `attachments` on that history entry; the question bubble shows `.ast-q-ctx` chips. **Voice input**: `js/speech.js` (`available()`, `listening()`, `start({lang, interim, continuous, onResult({interim, final, isFinal}), onEnd, onError(code)})`, `stop()`, `errorText(code)`; `SpeechRecognition` or `webkitSpeechRecognition`) is imported on demand; when a recogniser exists `button.ast-mic[aria-pressed][data-state=idle|listening]` sits before Send (`form.ast-form[data-voice=ready|none]` once resolved). A press starts a session in `navigator.language` (pulsing `.listening`, placeholder *Listening…*), interim text fills the composer, final text replaces it (appended to what was typed), silence or a second press stops; errors (denied microphone, no speech, …) show in `.ast-voice-hint`. Hidden when neither constructor exists.
- Settings › **Assistant** (P4C; tab `assistant`, admin only via `TAB_ROLES`): over the P4A endpoints `api.llmProviders()` → `{providers}` and `api.llmSettings()`; a 404 from either shows card `[data-card=llm-missing]` *This server has no language-model settings yet* instead of the form. Card **Language model** `[data-card=llm]`: `#adm-llm-provider` (labels *OpenAI · Anthropic · xAI Grok · Local / OpenAI-compatible server*), `#adm-llm-url` prefilled with the provider's `default_base_url` when empty or still equal to the previous provider's default, `.adm-llm-presets` chips `button.adm-llm-preset[data-preset=ollama|lmstudio|vllm|llamacpp]` for `openai_compat` (the provider's `presets` or the usual localhost ports) that fill the URL, `#adm-llm-key` (password; placeholder *Stored* when `api_key_set`, `button[data-act=clear-key]` *Clear key*), `#adm-llm-api` (*Chat Completions* / *Responses*, OpenAI only), `#adm-llm-model` with `datalist#adm-llm-models` and `button[data-act=fetch-models]` (enabled only when the provider `lists_models`; `api.llmModels({provider, base_url, api_key?})`; failures in `.adm-llm-models-err`), `#adm-llm-temp`, `#adm-llm-max`, `button[data-act=test]` *Test connection* → `api.llmTest({provider, base_url, api_key?, model})` → `.adm-llm-test-out[data-ok]` *OK · <model> · <n> ms* or *Failed · <detail>*. Card **Behaviour** `[data-card=behaviour]`: `#adm-llm-web` *Web lookup for manuals* (hint *When off, the assistant never contacts the internet.*), `#adm-llm-cap` *Daily request cap*. `button[data-act=save]` PUTs `{provider, base_url, model, api (openai), temperature, max_tokens, web_lookup, daily_cap}` through `api.saveLlmSettings`; `api_key` travels only when typed, `clear_api_key: true` after *Clear key*; fields whose `source[field]` is `env` are disabled, omitted from the body and carry `.adm-llm-env[data-env]` *Set by environment (FATHOM_LLM_…)* (`base_url` → `FATHOM_LLM_URL`, `api_key` → `FATHOM_LLM_API_KEY`, else `FATHOM_LLM_<FIELD>`). Stacked at sm with 44 px targets.
- `js/views-admin.js`: `mountImports`, `mountHistory`, `mountBuilds`, `mountSettings`, `mountLocations`, `mountSystems` per FR-UX-07/FR-IMP-10/FR-HIST/FR-USER-08/FR-ROOM-04. Settings tabs: `project`, `rooms` (*Venues & rooms*; under the Rooms table `p.adm-moved` links `a[data-moved=systems]` / `a[data-moved=locations]` to the new views), `networks`, `templates`, `users`, `invites`, `backups`, `sharing`, `suggestions`, `assistant`, `offline`, `trash`. **Rooms › Locations** and **Rooms › Systems** (`div.adm.adm-coll[data-coll-view]`: `h2`, `p.adm-coll-lede`, then the editable collection table `.adm-crud[data-coll=locations|systems]` that Settings used, DataTable keys `settings.locations` / `settings.systems`, URL-bound with `?hl=`, an *Add* row for editors; a new system goes into the current room, or the first room under *All rooms*). They follow the editing lock like other model views. Settings › **Trash** (P1C; tab `trash`, admin only via `TAB_ROLES`): card `[data-card=trash]` with a DataTable (key `settings.trash`, rows `[data-trash=<name>]`: project, trashed (relative time), by, rooms, devices, actions) over `api.listTrash()` → `{items, retention_days}`; `button[data-act=restore]` *Restore* (`api.restoreTrash`, then `ctx.reloadProjects()`), `button.danger[data-act=purge]` *Delete permanently* behind a scoped confirm (`api.purgeTrash`); empty state *Nothing in the trash.* names the retention days; load failures use `inlineError` with Retry. The project danger zone's delete is now `button[data-act=trash-project]` *Move to trash* (prompt: type the project name; copy points at Settings › Trash) and calls `api.deleteProject(name)` without `purge`.
- Settings › **Users**, per-project access (P2C): the users DataTable (`cards: true` at sm, rows `[data-user=<name>]`) gains a *Projects* column (`td[data-col=projects]`: `n override(s)` or `—`, title lists `project: role`) and an *Access* action (`button[data-act=access]`) that opens `ctx.openDialog` with `.adm-access[data-user]`: the per-project rows component `projectRolesEditor` (`.adm-pr` → `.adm-pr-row` of `select.adm-pr-proj` (live projects from `ctx.projects`, current project first) · `select.adm-pr-role` (`viewer|editor`) · `button.adm-pr-rm`, `button.adm-pr-add` *+ Add project*, hint `.adm-pr-hint` when empty; a project listed twice marks both rows `.adm-pr-dup`, fills `.adm-pr-err` and blocks Save). *Save* PATCHes the whole map (`api.updateUser(u, {projects})`); admins see *Admins have full access everywhere.* (`.adm-access-admin`) and only *Close*. Enable/disable, reset password and remove stay as before.
- Settings › **Invites** (P2C; tab `invites`, admin only via `TAB_ROLES`): card `[data-card=invite]` — `#adm-inv-role` (viewer/editor/admin, default editor), *Access per project* (`projectRolesEditor`; hidden for admin with `.adm-access-admin`), `#adm-inv-ttl` (24 h / 72 h / 7 days → `ttl_hours` 24/72/168), `#adm-inv-note`, `button[data-act=create-invite]` *Create link* → `POST api/v2/invites {role, projects, ttl_hours, note}`; on 201 `.adm-inv-out` shows the absolute link in `input.adm-inv-url[readonly]` with `button[data-act=copy-invite]` *Copy* (clipboard API, else select + `execCommand`) and the hint *Send this link yourself — it works once…*. Below, DataTable `settings.invites` (`cards: true`, rows `[data-invite=<token>]`: role, projects, created by, expires, note, actions) over `GET api/v2/invites` → `{invites, accept_url}`; `button.danger[data-act=revoke]` *Revoke* behind a scoped confirm → `DELETE api/v2/invites/<token>`; empty state *No open invites.*; a 404/405 from a server without the endpoint is the empty state, not an error. The calls go through `api.request` (no `api.*` method yet).
- Settings › **Project**, lock editing (P2C): card `[data-card=lock]` with `.adm-lock-status[data-locked]` (chip *Unlocked* / *Locked* plus `.adm-lock-who` “by <locked_by> · <locked_at>” when the server stamped them), `button[data-act=lock-toggle]` *Lock editing* / *Unlock editing* for every editor (also while the store is read-only, since unlocking is the way out; never for viewers or in time travel) committing one op `{op: 'root', key: 'settings', value: {locked: true|false}}` through `ctx.commit`, and the hint *While locked, nobody can change the model until someone unlocks it. Builds, files and procedures are unaffected.* The card re-renders with the doc (the Project panel is `rebuild: true`).
- Settings › **Project**, duplicate: card `[data-card=duplicate]` *Duplicate project* (editors, with `api.duplicateProject`) with `button[data-act=duplicate-project]` *Duplicate…*: a prompt for the new name (default `<project>-copy`, then `-copy-2`…), then `POST …/duplicate {name, title: '<title> (copy)'}`, a toast and a jump to the copy; errors stay in the card's error slot with Retry.
- Settings › **Suggestions** (P2C; tab `suggestions`, admin only): `.adm-sug-head` with `#adm-sug-all` *All projects* and `.adm-sug-summary` (`n open · m total`); DataTable `settings.suggestions` (`cards: true`, rows `[data-suggestion=<pid>][data-project]`: text (with the resolved line), project, by, when, about (`a.chip.adm-sug-about[data-device|data-page]` deep link built with `buildRoute`), status chip `[data-status]`, actions) over `api.problems(project, {kind: 'suggestion'})` filtered to `kind === 'suggestion'` client-side (an older server ignores `?kind=`), or `GET api/v2/suggestions` → `{items: [{project, …}]}` when *All projects* is on; `button[data-act=resolve|reopen]` → `api.patchProblem(project, pid, {status})` then reload; empty state *No suggestions yet. Anyone can send one from the user menu.*; 404 → empty.
- Short-code search (P1C, FR-SRCH-05): `search-core.isShortCodeQuery(q)` (8 base-32 chars, optional dash) makes `search.js` run `api.lookupCode(q)` alongside the text search and lead the hit list with the `codeHit` (title = device name, subtitle `Code XXXX-XXXX · <room>`, `match: 'code'`); offline, `localCodeHits(doc, q)` matches `device.short_code` in the document.
- Search palette: `js/search.js` (§6.13.6; it moved out of `app.js`), opened by `#app-search` and ⌘/Ctrl+K.

### 6.9 Tracing & assistant algorithms (W6 Python; W3 client `traceLocal` implements §6.9.1–6.9.4)

#### 6.9.1 Graph nodes

Node = port ref `dev:port`; plus a virtual node `dev:*` per device used by device-level cable endpoints (connected internally to every port of the device both ways, subject to the discipline filter). Channel-level nodes (`fathom/trace.py`, `parse_ref` / `hop_ref`): **sub-channels** of a multichannel port `dev:port#tx6` (signal leaving the device on channel 6) / `dev:port#rx17` (entering on channel 17), created only when something refers to them (an overlay route with `ch`, a console link, `indexed` routing); **console channels** `dev:@in-12` (§4.3.17; rack sides carry their tag, `dev:@fx-1.A`); and **text** nodes `dev:~REC 1` for console ports the importer could not map. `split_ref` reports a sub-channel node's port and `None` for the others, so port-level consumers keep working.

#### 6.9.2 Discipline

`carries(medium)` from vocab. With discipline D, an edge is usable iff its medium (cable edges: cable medium; internal edges: both port media; route edges: route medium) carries D. No discipline = all edges.

#### 6.9.3 Edges

1. Cable: `from → to`; also `to → from` when `cable.bidirectional` or both ports are `io`.
2. Internal (per device, by routing mode §4.4.5; the mode is the device's `routing`, else its library template's, else the kind default): `in/io → out/io`. `indexed` devices get channel-level edges instead (`analog-in-6 → dante-primary#tx6`, `dante-primary#rx17 → aes-out-1-2`), wired to the first stream port per medium only (Dante Secondary is not a second copy of every path). A device with console `channel_links` gets **no** generic internal edges: its links are its routing.
3. Overlay routes (when an overlay is supplied): `route.from → route.to` (device-level `dev:*` when a route port is missing); when both ends carry an integer `ch`, also `from.port#tx<ch> → to.port#rx<ch>`.
4. Console links (`console.effective_channels`: the device's own set once applied, else the overlay's; audio only): one `link` edge per `input_patch` / `send` / `output_patch` / `direct_out` / `insert_send` / `insert_return` (a `{port, ch}` endpoint is `#rx` at `from` and `#tx` at `to`, a mono port is the port node, `text` is a text node); `dca` / `mute` links are control only — they annotate the member channel's hop (`dca: [{channel, title}]`) and are never traversed.
5. Excluded devices (state filter) contribute no nodes. Sub-channel nodes have no edge to their port node: a port-level cable trace stops at `CL5 · Dante Primary` and a channel-level trace stops at `Dante Primary 6` with a gap, instead of pretending every channel reaches every other.

#### 6.9.4 Search and rendering

- `upstream(start)`: DFS over reversed edges producing simple paths from a *source* (node with no further usable incoming edge, or depth 24) to `start`; `downstream` symmetric; `paths(a, b)` DFS a→b. Limit 50 paths, shortest first, ties by lexical order of hop refs (deterministic).
- A **path** = ordered list of hops `[{device, port}]` (cable and internal steps both appear as consecutive hops) + the cable ids traversed + `via` (one entry per hop naming the edge into it: `""`, `cable:<id>`, `internal`, `device`, `route:dante`, `link:input_patch`, `link:send`, …). Plain port / device hops stay exactly `{device, port}`; channel-level hops add `kind`: `port_channel` (`{device, port, ch, dir, name?}` — `name` is the Dante channel name from `overlay.channel_labels`), `channel` (`{device, port: null, channel, channel_kind, title, name?, tag?, dca?}`), `text` (`{device, text}`), and, with the DCA toggle (`with_dca_hops`, API `dca=1`, CLI `--dca`), control hops `{kind: "dca", channel, title, control: true}` inserted after a member channel (`via` `link:dca`).
- **Gaps.** `upstream` / `downstream` paths whose end has no usable edge at all in the walk direction carry `incomplete: "<reason>"` (`gap_reason`): a transmit sub-channel with no Dante subscriber, a receive sub-channel with no transmitter or (on a device with console data) not patched to a channel, a sub-channel arriving at / leaving a `console` that has no console data at all ("no console patch data for …"; other devices without channel data end naturally), an input channel with no recorded sends (nothing is assumed — a CL5 CSV export has no send levels) or no input patch, a bus with no output patch or nothing sent to it, an unpatched rack side, or an output / input connector with no cable on a device that normally passes signal on (routing not `none` / `passthrough`). An end whose only continuation loops back into the path (insert send + return) is a natural end. A channel-level start with no edge at all returns a single-hop path with its `incomplete` instead of nothing; plain ports keep returning `[]`.
- **Start refs.** `dev:port` on a multichannel port also starts from its sub-channels on that side; `dev:port#17` without `rx`/`tx` leaves on `tx` when tracing downstream / as the A side and arrives on `rx` otherwise; `dev:@fx-1` stands for both rack sides; a bare device expands to its ports **and** their sub-channels. `resolve_ref(doc, text, overlay)` accepts `CL5 · CH 12`, `CL5 · Bass` (unique console name), `foh:in-12`, `CL5 · MIX 9`, `CL5 · ST L`, `Rio · Dante 6`, `Rio · Dante Primary 6`, `rio:dante-primary#tx6` in addition to the port forms, and the API's own node refs `foh:@in-12` / `foh:@fx-1.A` (the channel must exist) and `foh:~REC 1`; a port label / name wins, then a console channel, then a stream-port sub-channel (`Dante 1` is channel 1, not the port whose group index is 1), then the group-index port rule.
- **Path text**: for each hop `h_i`: if `i == last` and the hop is an input of the final device → `device.name`; else if `i == 0` or `h_i.device != h_{i-1}.device` → `"<device.name> · <local>"`; else → `"<local>"`, where `<local>` is the port label or name, `"<port label> <ch> “<Dante name>”"` for a sub-channel, `console.channel_title` (`CH 12 · Bass`, plus ` (via DCA 1 · BAND)` when the channel has DCA membership and no DCA hop follows), `(via DCA 1 · BAND)` for a DCA hop, or the text. Join with `" → "`; an incomplete path appends ` ⚠ <reason>`. Example (fixture in `tests/test_trace_channels.py`): `Bass DI · Out → Rio3224 SL · Analog In 6 → Dante Primary 6 “Bass 17” → FOH CL5 · Dante Primary 17 “17 Bass” → CH 12 · Bass (via DCA 1 · BAND) → ST L → Dante Primary 63 “Main L” → Rio1608 FOH · Dante Primary 1 “FOH/SIDE FILLS L” → Analog Out 1 → d&b D80 · In 1 → Out A → PA Left`.
- **Trimming for answers**: the answer path is trimmed to start at the branch point's output port (§6.9.5) so the fixture text is exactly `Audio Rack 1 · Stream → ATEM Mini · Stream → USB Stream Out → Restream`.

#### 6.9.5 Assistant pipeline (`assistant.answer`)

1. **Normalize** the question (lowercase, collapse spaces, strip punctuation except `·:-`).
2. **Intent type**: `trace` if it matches `^(how does|how do|what feeds|where does|what is fed by|trace)\b`; `locate` for `^(where is|where's|which rack|what rack)\b`; `describe` for `^(what is on|what's on|what is plugged into)\b`; else `troubleshoot`.
3. **Symptom** (troubleshoot): first lexicon match in `checklists/symptoms.json` (Appendix F.1); none → `general`.
4. **Entities**: split clauses on `but|and|,|;|however|although|while`. In each clause, first remove the matched symptom phrase, then find mentions via (a) `checklists/synonyms.json` role phrases (Appendix F.2: e.g. "livestream" → kinds `stream, encoder`; "house sound" → kinds `speaker, amp, pa`), resolved to devices of those kinds in the room (all devices of the kind, document order); (b) search hits (`search.search(index, phrase)`) with score ≥ 60 for n-grams (1–4 words) of what remains after removing role phrases already matched, stopwords (`symptoms.json` `stopwords`) and discipline words (`symptoms.json` `discipline_words`), preferring longest phrases; ports "input 3" bind to the preceding device mention. (So "the livestream has no audio" never matches "Audio Rack 1".)
5. **Working vs failing**: a clause containing a positive marker (`fine|works|working|ok|okay|good|is great|no problem`) yields `working` entities; the remaining entities are `targets`. If the question has a symptom but no target, use the room's endpoints of the symptom discipline (devices with kind routing `none` or no outgoing usable edges) as targets with confidence `low`.
6. **Discipline**: symptom's discipline (`no_audio`/`noise`/`feedback` → audio; `no_video`/`flicker` → video; `lighting_no_response` → lighting; `no_network` → network; `no_power` → power); else the targets' discipline.
7. **Trace**: for each target, `upstream` paths in discipline D from each target input port that has a cable. For each working entity, upstream paths likewise; `W` = set of nodes on working paths.
8. **Branch & suspects**: for a target path P (source → target), the **branch hop** = the last hop of P (walking from the source) whose node is in `W`. Suspect segment = the hops after the branch hop, but starting at the branch device's **output** port that P leaves through (for the fixture: `audio-rack-1:analog-out-4`). Paths are de-duplicated by suspect segment. Ranking: (i) paths with a branch hop in W first; (ii) a path without any W node whose source is an input port with no incoming cable on a device whose kind is not a source kind (`mic, source, video_source, camera, computer, lighting_console, touch_panel`) is **not** a candidate — it becomes a `notes` line "<port> on <device> also carries <discipline>, but its source (<source device> · <source port label>) is not patched."; (iii) shorter suspect segment; (iv) lexical order of hop refs. `paths[0]` = best with `role: "suspect"`; up to 2 more as `role: "context"`. Without any W node the whole path (from its source) is the suspect segment. `branch = {"device", "reason": "Shared with <first working device whose paths contain the branch hop>, which works"}`.
9. **Checks** (three passes, de-duplicated by check id, cap 8): pass 1, for each suspect hop in order: the hop device's template checks (`template.checks`, template resolved via `device.template`), then its kind checks (`checklists/kinds.json[kind]`); pass 2, for each cable in the suspect segment in order: medium checks (`checklists/media.json[medium]`); pass 3, generic checks (`checklists/generic.json`) only while fewer than 3 checks exist. A check applies iff its `symptoms` contain the symptom (or `"*"`) and every key of `when` matches the hop: `port_dir` (str or list), `medium` (list, port medium), `kind` (list), `has_working` (bool). Placeholders: `{device}`, `{port}` (hop port label or name), `{next_device}`, `{next_port}`, `{prev_device}`, `{working}` = name of the working device named in `branch.reason` (else the first working device), `{feeds}` = `" — it feeds {next_device} separately from {working}"` when a working device exists, else `""`, `{medium}` = medium label. `source` = `kinds:<kind>/<id>`, `media:<medium>/<id>`, `generic/<id>` or `template:<template id>/<id>`.
10. **Summary**: troubleshoot → `"Your <discipline-noun> takes its own path: " + bolded first two hop labels + rest + "."` when a branch exists (discipline-noun: audio → "stream audio" when the target kind is stream/encoder, else "<target name> audio"; video → "picture"); else `"Here is how the signal reaches <target>: <path text>."`; trace → `"<n> path(s) from <a> to <b>"`; nothing resolved → apology + unresolved suggestions.
11. **Suggestion**: if a suspect path exists, propose a note on the first suspect **input** port: `"<Discipline> feed: <branch device name> → <device name> · <first template/kind check keyword>"` — for the fixture `Stream feed: Audio Rack 1 → ATEM Mini · check Audio tab` (the keyword phrase comes from the check's optional `"note"` field, e.g. `"check Audio tab"`; the leading word is the target port label "Stream" when the port has a label, else the discipline name). Skip if that port's note already contains the text. Ops = one `merge` of the device's full `ports` array with that port's `note` set (appending `"; "` to an existing note).
12. **LLM** (§6.9.6) when allowed; **confidence** per §5.10. With a tool-calling provider the loop of §6.9.6 "tool loop" runs after steps 1–11; a `proposal` it produced replaces `suggestion` (§5.10); the other fields are never changed.

#### 6.9.5a Proposals → ops (`assistant_edits.py`, Phase 4)

`to_ops(doc, changes) -> {"ops", "summary", "problems", "applicable"}` turns the typed changes of a `propose_changes` call into §4.9 ops, resolving each change in order against a working copy (so `connect` may name a device added by an earlier `add_device`):

- **Names → ids**: device by id, exact name / alias / code, unique substring of name / id / model, else the unique top device search hit (score ≥ 60); several equally good matches → a `problems` line ("… is ambiguous (A, B); say which one") and **no op**. Rooms by id, name or code; racks and locations by id or name.
- **Ports**: `trace._match_port` (id, label, name, `<group> <index>`), then phrases like `input 5` / `output 2` / `analog in 5` (the N‑th port of that direction, preferring the medium of the other end); a free port is allocated when none is named (first unpatched `out`/`in` port of the device, same medium as the other end when known, never `power` / `rf`).
- **`add_device {template|model|manufacturer, kind?, name?, room?, id?}`**: library template by id, then `library.list_templates` (exact model wins; several → ambiguity problem), then a preset (`presets.find_preset` / `resolve_kind`, instantiated through `as_template`), else a bare device of `kind`; `library.instantiate` expands the ports; id = slug of the name (deduped `-2`, `-3`…); room defaults to `settings.default_room`; a repeated default name gets a running number. Optional `port_counts {group: n}` resizes counted port groups first (`library.with_port_counts`, the twin of `presets-core.presetPorts`: 0 drops a group, named groups and unknown groups are ignored, ≤ 512); when that changes the ports the device is free-standing (no `template`) and keeps the type's RU as `rack.height`, like the Add gear form. Op: `put devices`.
- **`connect {from: {device, port?}, to: {device, port?}, medium?, type?, length_m?, tag?}`**: cable id `c-NNNN` (next free number), medium from the ports, tag from `cables.assign_tags_ops` on a probe holding the working doc's *tagged* cables plus the new one (so `{D}-{n:03}` continues the project's numbering consecutively across a multi-cable proposal; existing untagged cables are left to *Assign tags*, which numbers on from the highest tag); an existing identical cable → problem, no op. `disconnect {cable | tag | from, to}` deletes the matching cable(s) (either orientation). `remove_device` deletes the device **and** its cables. `move_device {room?, rack?: {id, u, face?}, location?}` and `set_field {device|cable|room, port?, field, value}` are `merge` ops; `set_field` only accepts whitelisted fields (device: name, note, notes, status, aliases, manufacturer, model, location, dante_name, code, inventory serial / asset_tag / …; port: label, note, name — the full `ports` array is merged like step 11; cable: tag, type, length_m, color, note, status, signal, channels; room: name, note, code).
- **Validation**: the working doc is normalized and `schema.validate_doc`'d; only errors the proposal *introduces* (same rule as the commit path) count — they are appended to `problems` as `validation: …` and make `applicable: false`. At most 50 changes per proposal.

`new_proposal` wraps the result as the §5.10 `proposal` object and caches it (`pp-<8 hex>`, 15 min, at most 200 entries); `get_proposal(id)` serves `/apply`; `check_proposal` validates a client-sent proposal (ops shape via `schema._check_op`, ≤ 2000 ops).

#### 6.9.5b Draft a room (`assistant_draft.py`, Phase 6)

`draft(doc, text, room) -> {"changes", "recognised", "unknown", "note"}` is pure apart from reading the equipment library; `from_items(doc, items, room)` is the same pipeline for the structured list the model passes to `draft_room`; `answer_draft(doc, text, room, use_llm, history, base_revision, ctx)` is the server-side orchestration `assistant.answer` dispatches to when `ctx["mode"] == "draft"`.

1. **Tokenise** (`tokenize`): split on newlines, `;`, `,`, `+`, `&`, `•` and the words *and / with / plus / also / then / feeding / driving / powering*; strip lead-ins ("we have", "a", "the", …) and tails ("on stands", "at FOH", "in the rack", …). A **quantity** is a leading `N`, `Nx`, `N ×`, `N pcs` or a number word (*two, pair, dozen* …) or a trailing `×N`, `(x4)`, `4 pcs`; `N` followed by a unit (*channel, way, port, in/out, U, inch, k, W, m, ft* …) is a spec, not a count ("32 channel mixer", "24 port switch"); counts over 16 stay in the text. Result: `[{"text", "count"}]`.
2. **Role** (`ROLES`, first match wins, specific phrases first): a regex per kind → `(kind, preset id or None, default name)`, e.g. *lighting console / QuickQ / Hog / grandMA / Eos* → `lighting_console` / `generic-lighting-console`; *AES50 stage box* → `generic-aes50-stagebox`, *analog snake / multicore / snake box* → `generic-analog-snake`, *digital snake* → `generic-digital-snake`, else *stage box / snake / I/O rack* → `stage_io` / `generic-stagebox`; *ATEM / video switcher* → `video_switcher`; *wireless / handheld / lav / receiver* → `wireless_rx` / `generic-wireless-mic-rx`; *console / mixer / desk* → `console`; *speakers / mains / PA / wedges / subs* → `speaker` (no preset); *pars / washes / movers / fixtures* → `fixture` (no preset); *laptop / Mac / PC / ProPresenter* → `computer` (no preset); switch, Wi‑Fi, router, UPS, PDU, IEM, amp, DSP, mic, projector, display, camera, encoder, recorder, intercom, server.
3. **Resolve** (`resolve_item`), in order: the model hint (`model`) or the model-ish remainder of the mention (letters plus a digit, or ≥ 4 letters once stop words are removed) → `library.get_template(id)`, then `library.suggest.suggest_models` (score ≥ 0.45, the role's kind preferred, ties → the longest model name so "ATEM Mini Pro ISO" beats "ATEM Mini Pro"), then `library.list_templates` matched on identity fields only (id / manufacturer / model / name — a tag such as *wireless* never turns a generic word into a specific model; several hits → the kind's, then the shortest model name); else the role's **preset** (`presets.as_template`) or `presets.find_preset` / `resolve_kind` on the text; else the bare **kind** (ports empty); else `{"unknown": text}`. `kind` / `role` hints accept a vocab kind, a preset id / alias or a role word. Templates whose `source` is `preset` are never picked as templates. **Stage box size**: for a `stage_io` **preset** (never a real model), the `inputs` / `outputs` hints or the first of "16 in / 8 out", "32x16" and "24-channel" in the mention (`stage_size`) become `port_counts` (`stage_port_counts`): the first analog input group gets the inputs and the first analog output group the outputs; on a passthrough snake each count goes to both groups of the pair (*Channel In / Out*, then *Return In / Out*). The change carries `port_counts` (and `recognised` lists it); links budget the sized ports.
4. **Names**: the template / preset / kind name, numbered `Name 1 … Name N` for a count > 1, and never colliding (case-insensitively) with an existing device of the project or an earlier mention (a single repeat becomes `Name 2`). Each device becomes `{"action": "add_device", "name", "room", "template": <template or preset id>}` or `{…, "kind"}` for a bare kind.
5. **Default links** (`default_links`, `SIGNAL_FLOW`): rules `{from kinds, to kinds, media in preference order, policy, unless kinds, routing?}` (`routing` keeps only sources of that type routing, `!x` all but `x`) walked in order — mic → stage box (→ console unless a stage box); wireless → console (*fan*: one link per channel of the receiver's largest output group, ≤ 4, analog then Dante); stage box → console (AES50 / Dante / network, then a console's own digital snake link such as SLink or dLive DX; an analog snake — `routing` `passthrough` — patches analog into the console instead, so a box's returns are never wired to mic inputs); console → DSP → amp → speakers (*each-to*, *spread*; each stage skipped when the next one is present — console → speakers directly only without DSP and amp); console → IEM; camera / computer → switcher (or → encoder / projector / display without one); switcher → projector / display / encoder; lighting console → DMX node (sACN) or *daisy* DMX to dimmers → fixtures; finally everything with a free `network` output → the switch. A link is emitted only when the source has a free output and the destination a free input of that medium on its **resolved ports** (per-device budget, `power` / `rf` never used); otherwise the human line "A → B (no matching free m1/m2 port)" goes to `note`. The emitted change is `{"action": "connect", "from": {"device"}, "to": {"device"}, "medium"}` — `assistant_edits.to_ops` allocates the concrete ports in order.
6. **Cap**: `MAX_CHANGES = 40` — devices first, links fill the rest; what is left out is named in `note` ("Only the first 40 changes are in this draft; left out: …. Apply, then describe the rest."). Bare kinds are noted as "Added without ports".
7. **Answer** (`answer_draft`): with a tool-calling provider (and `settings.assistant.llm != false`, `use_llm`) the §6.9.6 loop runs with `ctx.mode = "draft"` — `build_messages` appends the DRAFT MODE system line (call `draft_room` once for room *X*, then `propose_changes` with its changes, 2–4 line summary, never add equipment the user did not mention) and the `draft_room` tool (`assistant_tools.t_draft_room`: `devices` list or string, `room` from args or ctx; the result is also kept in the shared `ctx["draft"]` holder so the answer can report it, and carries a `hint` for the model). A `proposal` from the loop is used as is; otherwise (no provider, cap, error, no proposal) `draft()` runs and `assistant_edits.new_proposal(doc, changes, note="Drafted from your description")` is the proposal. `Answer.draft` and `summary` per §5.10.

**UI** (`assistant-ui.js`, `assistant-core.js` pure, `assistant.css`): a segmented control `.ast-mode[role=radiogroup] > .ast-mode-btn[data-mode=ask|draft][aria-checked]` above the composer with a Room `<select class="ast-room">` (`.ast-room-wrap`, hidden in Ask; defaults to the current room, options = project rooms) — the choice is remembered per project for the session (module state, not storage). Draft mode swaps the placeholder to "Describe the room: e.g. X32 with an S16 stage box, 4 ULXD wireless, 2 K12.2 on stands, ATEM Mini, QuickQ 10", shows one example chip (`.ast-draft-example`) instead of the question chips, keeps the mic (dictation restores the mode's placeholder) and posts `{question, mode: "draft", room, use_llm, history}` (`buildPayload`). The answer renders a **Draft card** `.ast-draft[data-recognised][data-unknown]` — `h4` "Draft · Room", `.ast-draft-chip` per recognised item ("Shure ULXD4D wireless receiver ×2" via `recognisedLabel`), `.ast-draft-unknown` "Couldn't place: …" — followed by the usual proposal card whose buttons read **Apply** / **Not now** and a `.ast-draft-hint` "Nothing is changed until you apply."; the question bubble is tagged `.ast-q-draft[data-room]`. `document.dispatchEvent(new CustomEvent('fathom:assistant-open', {detail: {mode: 'draft', room}}))` (or the exported `openAssistant(detail)`) opens the Helper in Draft mode for that room (buffered until the panel mounts; with the panel open it just switches mode / room). sm (< 700 px): toggle and room select stack full-width, 40 px targets (44 under `pointer: coarse`). Room views offer this through a "Describe a room…" button (page-room.js).

#### 6.9.6 LLM grounding (`llm.py`)

- `llm.configured()` = `FATHOM_LLM_URL` and `FATHOM_LLM_MODEL` set. `llm.info()` = `{"configured", "model", "host"}` (no key).
- `llm.chat(messages, temperature=0.2, max_tokens=700, timeout=None) -> str`: `POST <url>/chat/completions` JSON `{"model", "messages", "temperature", "max_tokens", "stream": false}`, headers `Content-Type: application/json`, `Authorization: Bearer <key>` when set; returns `choices[0].message.content`; raises `LLMError` on HTTP error, timeout, bad JSON.
- Messages: system = "You are Fathom's AV/lighting troubleshooting assistant. Answer ONLY from the SYSTEM DATA. Name devices and ports exactly as given. If the data does not say, say you don't know. Keep the numbered checks; you may add at most 3 more, marked 'extra'. Never invent equipment." User = question + `"\n\nSYSTEM DATA (JSON):\n"` + JSON of `{room, intent, paths (with hop labels, cables with medium/type/tag), suspects with their device kind/model/ports/notes, checks, working endpoints}` truncated to `FATHOM_LLM_MAX_CONTEXT` chars (drop context paths, then port lists, never the suspect path) + prior `history` (last 6 turns).
- Called only when `use_llm` and `settings.assistant.llm != false` and configured. The returned text is stored in `llm.text`; the deterministic fields are unchanged.
- Since Phase 4 `llm.py` is the package `fathom/llm/` (§6.9.6a). `configured()`, `info()` (now also `provider`), `chat()`, `LLMError`, `max_context()` and `timeout_default()` keep their meaning; `chat()` goes through the configured provider, so `FATHOM_LLM_URL` + `FATHOM_LLM_MODEL` behave exactly as before (`openai_compat`, `POST <url>/chat/completions`, `stream: false`, `Authorization: Bearer` when a key is set).

#### 6.9.6a LLM providers (`fathom/llm`)

Layout: `base.py` (types), `http.py` (client), `config.py` + `secrets.py` (settings), `providers/` (`openai.py`, `anthropic.py`, `xai.py`, `openai_compat.py`, registry in `__init__.py`). Stdlib `urllib` only; `http`/`https` only; request cap 4 MB, response cap 16 MB; errors are `LLMError(message, status, code)` whose message never contains headers or the key (the known key and anything shaped like one is masked, upstream bodies are truncated to 500 chars). `FATHOM_LLM_TIMEOUT` (default 20 s) applies when a call passes no timeout.

**Types** (`fathom.llm.base`): `ToolSpec(name, description, parameters: JSON Schema object)`; `ToolCall(id, name, arguments: dict, raw: str)` — `arguments` is the parsed JSON, invalid JSON becomes `{"_raw": str}` and `raw` is what goes back upstream; `Message(role system|user|assistant|tool, content, tool_calls, tool_call_id, name)`; `Reply(text, tool_calls, finish stop|tool_calls|length|other, usage {input, output} when known, raw)`. `Provider` (class attributes `id, label, default_base_url, needs_key, lists_models, presets, apis`) implements `chat(messages, tools=(), *, model, temperature=0.2, max_tokens=700, tool_choice="auto", timeout=None, stream=False, on_delta=None) -> Reply`, `list_models() -> [str]` (sorted; `LLMError(code="not_supported")` when `lists_models` is false) and `test_connection(model="", timeout=None) -> {"ok", "model", "latency_ms", "detail"}` (a short (16-token) "Say OK" chat; never raises).

**Wire formats.** OpenAI style (`openai` with `api: chat`, `xai`, `openai_compat`): `POST <base>/chat/completions` with `tools=[{"type":"function","function":{name,description,parameters}}]`, `tool_choice` `auto|none|required|{function}`, assistant `tool_calls[].function.arguments` JSON string ↔ `ToolCall`, tool results as `{"role":"tool","tool_call_id","content"}`; `finish_reason` `stop|tool_calls|length` map 1:1 (a `stop` with tool calls counts as `tool_calls`, as Ollama reports it); `openai` sends `max_completion_tokens` and omits `temperature` for reasoning models (`o1*`, `o3*`, `o4*`, `gpt-5*`, `codex*`, also behind an `ft:` prefix) on both APIs, and when any other model answers HTTP 400 that `temperature` is unsupported it retries that request once without it (not for photo or documentation import, which make exactly one request per consent and fail instead) and omits it for that model until restart; the others send `max_tokens`; `GET <base>/models` → `data[].id` (`openai_compat` treats a 404 as `[]`). OpenAI Responses API (`openai`, `api: responses`): `POST <base>/responses` with merged system text as `instructions`, `input` items (`{role, content}`, `{"type":"function_call", call_id, name, arguments}`, `{"type":"function_call_output", call_id, output}`), `tools=[{"type":"function", name, description, parameters}]`, `max_output_tokens`; output `message/output_text` → text, `function_call{call_id,name,arguments}` → `ToolCall`; `status: incomplete` with `max_output_tokens` → `length`. Anthropic (`POST <base>/messages`, headers `x-api-key`, `anthropic-version: 2023-06-01`): all system messages merged into the top-level `system` string, `tools=[{name, description, input_schema}]`, `tool_choice` `{"type": auto|none|any|tool}`, assistant `tool_use{id,name,input}` ↔ `ToolCall(arguments=input)`, tool results as **user** turns of `tool_result{tool_use_id, content}` blocks (consecutive tool messages collapse into one turn and a following user text joins it), `max_tokens` always sent; `stop_reason` `end_turn→stop`, `tool_use→tool_calls`, `max_tokens→length`; `GET <base>/models` → `data[].id`.

**Images** (FR-INV-14): `Message.images = [ImagePart(mime, data: bytes)]` on user messages; providers with `supports_images = True` (OpenAI both APIs, Anthropic, xAI, OpenAI-compatible) send them as Chat Completions `content: [{type: text}, {type: image_url, image_url: {url: data URL}}]`, Responses `input_text` + `input_image`, Anthropic `{type: image, source: {type: base64, media_type, data}}` blocks before the text. `Provider.request_cap(messages)` raises the request cap to 16 MB (`base.MAX_IMAGE_REQUEST`) only for requests that carry images. `GET /api/v2/llm/providers` adds `supports_images`. Whether a model reads images is only known from its reply. Images are not streamed.

**Streaming** (`stream=True`, optional — the assistant uses the non-streaming contract): SSE `data:` lines are parsed by `http.iter_sse`; text deltas go to `on_delta(chunk)`, tool-call argument fragments are accumulated (Chat Completions `delta.tool_calls[index]`, Responses `response.function_call_arguments.delta/done` + the final `response.completed` object, Anthropic `content_block_start/delta(input_json_delta)`), and the same `Reply` is returned at the end.

**Configuration** (`fathom.llm.config`): non-secret fields in `<FATHOM_DATA>/llm.json` — `{provider, base_url, model, api (chat|responses), temperature (0–2), max_tokens (1–128000), web_lookup (default false), daily_cap (default 200), photo_import (default false), photo_import_role (editor|admin, default editor), vision_model (≤ 200 chars, default ""), doc_import (default false), doc_import_role (editor|admin, default editor), updated, updated_by}` — written atomically; the key in `<FATHOM_DATA>/llm-secrets.json` (`{"api_key"}`, mode 0600, atomic, removed when empty). Env overrides win field by field: `FATHOM_LLM_PROVIDER`, `FATHOM_LLM_URL` (base URL), `FATHOM_LLM_MODEL`, `FATHOM_LLM_API_KEY`, `FATHOM_LLM_API`, plus `FATHOM_LLM_TIMEOUT` and `FATHOM_LLM_MAX_CONTEXT` (env only). When no provider is set anywhere but a base URL is, the provider is `openai_compat` (legacy env-only setups). `effective()` (merged, with `api_key`; server-side only), `public()` (no key; `api_key_set`, `configured`, `effective_base_url`, `source` map), `save(update, by)` (validates: `bad_enum`, `bad_url`; `api_key` non-empty replaces, `""` leaves, `clear_api_key: true` removes), `probe_config(body)` (effective + unsaved form values for the models/test routes; a stored key is not reused for a different provider), `configured()` = provider known, model set, key set when `needs_key`, base URL resolvable (`openai_compat` has no default). Package facade `fathom.llm`: `configured()`, `info() → {"configured", "provider", "model", "host"}`, `chat(dicts) → str` (legacy), `chat_tools(messages, tools, **kw) → Reply` (Phase 4 tool calling), `provider()`, `LLMError`, `Message`, `ToolSpec`, `ToolCall`, `Reply`, `max_context()`, `timeout_default()`. CLI: `fathom llm show [--json]`, `fathom llm models [--provider --url --api --json]`, `fathom llm test [--provider --url --model --api --json]` (exit 2 on failure; the key is never printed).

**Destination safety.** `http.blocked_host` refuses link-local, unspecified and multicast addresses (IPv4-mapped too), `fd00:ec2::254` and the `metadata` / `metadata.google.internal` / `metadata.goog` names: `config.save`, `probe_config` and every request (`check_url`) answer `bad_url`; loopback and private LAN addresses stay allowed for local servers. Redirects are never followed (`LLMError(code="redirect")`), so a key header is never resent to another host. The models / test routes (`probe_config`) never overlay a field pinned by a `FATHOM_LLM_*` variable, and drop a `FATHOM_LLM_API_KEY` key when the form points at another base URL without typing a key. Feature routes that call the model (photo import, documentation import, model lookup) take no provider, base URL, model or key from the request.

**Tests** never open a socket: `tests/fixtures/llm/<openai|openai-responses|anthropic|xai|openai_compat>/` hold `{"request": subset, "status", "response"}` fixtures (`chat-text`, `chat-toolcall`, `chat-toolresult`, `chat-length`, `chat-badjson`, `test-ok`, `models`, `error-401`) and raw `stream-text.sse` / `stream-toolcall.sse` bodies; `tests/test_llm_providers.py` monkeypatches `fathom.llm.http.post_json/get_json/post_stream` with a recorder that asserts the request subset, and a guard test re-runs the module in a child interpreter whose `socket.socket` raises.

**Tool loop (`assistant_tools.answer_with_tools`, Phase 4).** Used instead of the plain `chat` call whenever the provider offers `chat_tools(messages, tools, *, temperature, max_tokens, tool_choice) -> Reply` (the `fathom.llm` package of §6.9.6a; `Message(role, content, tool_calls, tool_call_id, name)`, `ToolSpec(name, description, parameters)`, `ToolCall(id, name, arguments)`, `Reply(text, tool_calls, finish, usage, raw)`) or when the test-only fake provider is wired (`FATHOM_LLM_FAKE=<fixture.json>`; `tests/fixtures/assistant/*.json` script `text → tool_calls → text`). While only the legacy `llm.chat` exists, `assistant_tools` carries minimal stand-ins for those types and the legacy path of this section stays in force.

1. **Messages**: system = project title (and name), the room, the user's role and the rule *"Answer ONLY from tool results … To change the documentation, call `propose_changes`; the user confirms before anything is applied, so never claim a change was made"*; the last 6 `history` turns; `manual_text` as a user message prefixed `Reference text pasted by the user:`; the attached ids (so the model reads them with `attachment_text`); the question, followed by the deterministic summary / paths / checks of steps 1–11 as extra grounding (≤ 2 kB).
2. **Tools** (`assistant_tools.TOOLS`; `run_tool(name, args, ctx) -> str`, JSON text ≤ 6 kB, truncated with a note): `search(query, kinds?)` (`fathom.search`, 20 hits), `trace(device, port?, direction up|down|both)` (§6.9.4 path text, 10 paths per direction), `device(id_or_name)` (full device incl. ports with their connections, inventory, rack, interfaces, short code, container / contents), `schedule(kind, room?)` (patch, cables, ip, dmx, bom, inventory, racks; the first 60 rows, fewer when 6 kB would be exceeded), `list_rooms()`, `list_scenes()` (`scenes.summarize`), `sop_page(slug)` (by slug, id or unique title; `markdown.plain_text` of the body), `attachment_text(att_id, max_chars ≤ 6000)` (only attachments of the project; txt / md / csv / json read directly, PDF through `pdftotext` when `shutil.which` finds it, else `"(PDF text extraction unavailable)"`, other types `"(no text extraction for …)"`), `propose_changes(changes, note)` (§6.9.5a; the tool answer tells the model the proposal awaits confirmation), and `web_lookup(query)` **only** when `llm.config.effective()["web_lookup"]` is true (single `GET https://html.duckduckgo.com/html/?q=…`, 5 s timeout, `html.parser` on `a.result__a`, redirect `uddg` unwrapped, top 5 `{title, url}`); when off it is absent from the tool list and a scripted call answers `{"error": "web_lookup is disabled …"}` without opening a socket. Unknown tools and tool exceptions are reported to the model as `{"error"}`, never raised.
3. **Loop**: up to `max_steps = 6` rounds of `chat_tools(…, temperature 0.2, max_tokens 700, tool_choice "auto")`; each round first counts one request against the daily cap (`reserve_request`; a cap reached before the first round → `llm: {used: false, reason: "cap"}`, later → `finish: "cap"`); on `tool_calls` every call runs and is appended as `Message(role="tool", content, tool_call_id, name)` after the assistant message; a reply without tool calls ends the loop (`finish` = the provider's, normally `stop`); exhausting the rounds gives `finish: "max_steps"`. `used_tools = [{name, args_summary}]` (arguments summarised to ≤ 80 chars) is returned as `llm.tools`. `LLMError` / any exception → `llm: {used: false, error}` (a proposal already built still comes back). `llm.raw` is dropped.
4. **Cap storage**: `<FATHOM_DATA>/llm-usage.json` = `{"day": "YYYY-MM-DD" (UTC), "count": n}`, rewritten atomically under a process lock; the legacy `chat` path counts too. A missing or non-positive `daily_cap` means no limit; a storage failure never blocks the request.

#### 6.9.9 Cable runs (`fathom/runs.py`, Phase 5 P5A)

Pure functions over a doc (no I/O; `floorplan-core.js` re-implements the same geometry for the plan UI, P5B). All points are a plan's normalised `[0, 1]` coordinates (as `markers[]`).

- **Scale.** `meters_per_norm(fp) -> (mx, my) | None` from `fp.calibration` (`p1`, `p2` normalised, `distance`, `unit` m|ft → metres) and `fp.image.width/height`: `mpp = distance_m / hypot((p2x−p1x)·W, (p2y−p1y)·H)` (metres per plan pixel), `mx = W·mpp`, `my = H·mpp`, so `hypot(dx·mx, dy·my)` is metres for any normalised delta; `None` when uncalibrated (missing/zero-length calibration). Lengths are then **plan pixels** (`mx = W`, `my = H`) and every result says `unit: "px"`. `polyline_length(points, fp)` sums the segments in those units.
- **Nearest point.** `nearest_point_on_path(path, pt) -> (point, t, dist)`: closest point on the path's polyline, `t` = its arc position as a fraction 0..1 of the path length, `dist` in normalised units. Nearest-point search, `max_dist_norm` and `t` are all in normalised plan units (what the path tool draws and what the UI compares against); only lengths are converted. `project_to_paths(fp, pt, max_dist_norm) -> (path_id, point, dist) | None` picks the closest path within the radius; `snap(fp, pt, max_dist_norm=0.02) -> {"path", "point", "dist", "t"} | None` is the UI/route form (`SNAP_DIST = 0.02`).
- **Run.** `resolve_run(doc, fp, cable) -> Run | None`. Endpoints are the two end devices' markers on `fp` (`None` unless both exist; a bundle's ends are its first member cable's). `route = cable.route` when its `plan` is this plan or absent. `mode: "manual"` → `[A] + route.points + [B]` verbatim. Otherwise (`auto`): a straight line `A → B`, unless `via` names paths that exist on the plan — then for each path in order: free leg from the current point to its nearest point on the path, then along the path (the shorter way round when the path is a closed loop) to the point nearest the *next* via path (closest pair of points between the two polylines, crossings included) or, for the last path, nearest the far marker; finally a free leg to `B`. Unknown `via` ids are skipped. `Run = {"cable", "kind": "cable"|"bundle", "plan", "from", "to", "medium", "points": [[x, y], …], "segments": [{"kind": "drop"|"free"|"path", "path": id|None, "length_m"}], "length_m", "estimate_m", "slack_m", "drop_m", "elevation_m", "unit": "m"|"px", "auto": bool, "mode", "via": [ids used]}`; `length_m` is the polyline's length, `estimate_m = length_m + slack_m + 2·drop_m + Σ elevation_m` of the paths used (each once); `drop` segments (one per end, when `drop_m > 0`) bracket the geometry. Numbers are rounded to 2 decimals (points to 6).
- **Per plan.** `plan_runs(doc, fp_id, scene=None) -> {"plan", "unit", "calibrated", "paths": [path + "length_m"], "runs", "totals": {"runs", "length_m", "estimate_m"}, "unplaced": [ids with exactly one end placed]}` over every cable and bundle (`auto` overlay entries excluded; `KeyError` for an unknown plan); `runs_for_plan(doc, fp_id, scene=None) -> [Run]` is its `runs` list. `scene` = a scene id or `base` → `scenes.apply(doc, scenes.scene_data(doc, scene))` first (`KeyError` when unknown); `None` = the live doc, which already reflects the active scene. Totals sum every run returned (a bundle counts beside its member cables). `scene_doc(doc, scene)` is the shared helper (`plan_svg(…, scene=)` uses it too).
- **Estimates.** `estimate(doc, fp_id, cable_id) -> float | None` = `estimate_m` of the run, `None` when there is no run or the plan is uncalibrated (no metres to write). `estimates(doc) -> {id: estimate_m}` for the schedule: the first calibrated plan (doc order) on which the cable has a run wins. `round_up(v, round_to)` rounds *up* to the next multiple (`round_to ≤ 0` → 2 decimals). `estimate_plan(doc, fp_id, cable_ids | None, *, round_to=0.5) -> {"ops", "updated": [{"cable", "from_m", "to_m"}], "skipped"}` and `estimate_ops(…) -> ops`: one §4.9 `merge` op `{"length_m": rounded}` per cable (or bundle, `coll: "bundles"`) whose rounded estimate differs from its `length_m`; `cable_ids None` = every entity with a run on the plan; unknown ids and cables without a (metric) run are `skipped`; equal ones produce nothing.
- **Annotation layer** (`plan_svg(…, annotations=True)`, FR-PLAN-18). Between the plan image and `<g class="markers">`: `<g class="annotations">` with one `<g data-annotation="<id>" data-type="<type>">` per annotation, images first, then shapes and drawings, then text and notes (list order within each group): `<image>` with the attachment inlined as a data URI (SVG sanitised; a missing file or a non-image type draws a dashed placeholder `<rect>`), `<rect>` / `<ellipse>` / `<path>` (triangle, half circle, polygon; filled at 20 % opacity when `fill`), `<polyline>`, `<text>` with a halo in the contrasting ink, and notes as a `<rect>` plus word-wrapped `<tspan>` lines (the note grows to fit its text). `annotations=False` (`?annotations=0`) leaves the layer out.
- **Grid layer** (`plan_svg(…, grid=True)`, FR-PLAN-19). Right after the plan image: `<g class="grid" data-grid="1 ft">` holding a `userSpaceOnUse` `<pattern>` (cell = `size` in plan px from the calibration, offset to `calibration.p1`) filling the plan; the legend gains *Grid: 1 ft*. Nothing when the plan has no `grid`, no calibration or a cell under 2 px; `grid=False` (`?grid=0`) leaves it out.
- **Plan SVG layer** (`floorplan.plan_svg(doc, fp_id, project_dir, *, runs=False, scene=None, annotations=True, grid=True)`, FR-PLAN-16). With `runs=True`, after `<g class="markers">`: `<g class="paths">` with one `<polyline data-path="<id>" class="path path-<kind>">` per path (its own `color` or a per-kind default, 55 % opacity) and the path name as `<text>`; `<g class="runs">` with one `<g data-cable="<id>" data-length="12.5" data-estimate="13">` per run holding a `<polyline>` (stroke = the cable medium's discipline colour from `vocab.DISCIPLINES`, dashed when `auto`) and a `<text>` "12.5 m" (or "… px") at the arc-length midpoint; the legend gains the line "Runs: n · total 123 m (estimated)" (`estimate_m` total). `runs=False` output is byte-identical to before; `scene` renders that scene's markers and patch.

#### 6.9.10 Patch canvas SVG (`fathom/patch_svg`) and rasteriser (`fathom/raster`) — Phase 5 P5C

`patch_svg(doc, room_id, *, overlay=None, vocab=None, scene=None, filter=None) -> str` is a static, server-side rendering of what `patchview.js` shows for one room (`"*"` = every room), used by the `patch.svg|png|pdf` routes (§5.9) and the build (`rooms/<room>/patch.svg`). Stdlib only; no script, fonts or `foreignObject` in the output.

- **Geometry.** `GEOM = {cardW 248, headerH 56, rowH 22, sectionH 18, ioSectionH 18, pad 8, dotR 5, grid 8, maxRows 12}` must equal `patchview-core.js` `GEOM` (`tests/test_patch_export.py::test_geom_matches_patchview_core` reads the JS constant with a regex). `card_layout(dev, connected, labels)` mirrors `cardLayout`: inputs left / outputs right in parallel rows, I/O ports below in their own section, row text = the port's own `label`, else the import overlay's label (`overlay.port_labels[device][port]`), else its name; a column with more than `maxRows` ports keeps only connected or labelled rows and folds the rest into a *+n more* line. `wire_path(a, b)` is the same cubic as `wireControls` (horizontal offset `max(40, |dx| / 2)`), `pick_side` the same side choice. Devices without `patch.{x,y}` are placed by `auto_layout` (layered DFS topological order, `COL_GAP 96`, `ROW_GAP 24`) below the placed block — the same algorithm as `autoLayout`, so an export matches the live canvas before the user saves an arrangement.
- **Scene (`build_scene`).** Primary cards: the room's devices (plus the import overlay's devices as dotted *auto* cards) whose status passes `filter.state` (`all` = not retired, default; `planned` = planned + installed; `as_built` = installed; `everything`) and, with `filter.disciplines`, whose device or port disciplines intersect it. Cables are drawn when both ends resolve to a card and pass the state filter (medium discipline / `carries` for the discipline filter); a cable into another room adds a **ghost** card (`class="card ext"`, 50 % opacity, the other room's name under the title) for the far end. `scene` (`sc-…` or `base`) renders the doc with `scenes.apply(doc, scenes.scene_data(doc, scene))` (`KeyError` when unknown); without it the stored state is drawn and the active scene, if any, is named in the title.
- **Racks, frames, systems** (`fathom/patch_frames.py`, a port of `patch-frames-core.js` `rackLayout` / `decorateScene`; `COMPRESS_OVER_U`, `GUTTER` and `FRAME` equal the JS constants, `tests/test_patch_export.py::test_frame_constants_match_js`). A collapsed rack (`racks[].patch.collapsed`) in the room is one `<g class="card rack" data-device="rack:<id>" data-rack>` with its U rows and a `<g data-member="<device>">` block per device; wires to members end on the member's slot, wires inside the rack are left out (the title count and `data-devices` still count racked devices). Expanded racks with members on the canvas and groups with `frame: true` are `<g class="frame frame-rack|frame-group" data-frame>` under the wires (group frames first). `filter.system` keeps only that system's devices (title line *System: name*). The per-card I/O fold (FR-PV-22) is view state and is not exported. Frame label bands that collide are lifted by `lift_labels` exactly as `liftLabels` does; `?wires=angles` routes the same slot anchors through `wire_corners`, and layout snapping rounds halves up (`js_round`, `Math.round`) so card positions, wires and frames equal the live canvas (`tests/test_patch_export.py::AnglesFrames` runs `patch-frames-core.js` in node).
- **Output.** `<svg xmlns width height viewBox data-room data-devices data-cables>` with `<title>project · room · patch</title>`, a dot-grid pattern on the canvas colour, a title block (`<g class="title">`: *project · room · Patch* and *room · Scene: name · ISO date · n devices · n cables*), `<g class="wires">` of `<path data-cable="id" stroke stroke-width [stroke-dasharray] [opacity]>` (0.5 for ghost wires, 0.7 for planned), `<g class="cards">` of `<g class="card [planned] [ext] [auto]" data-device="id" transform="translate(x y)">` (discipline pill, title, model, status chip, port rows with dots coloured by medium, filled when connected), and `<g class="legend">` with one dot + label per discipline in use. The `viewBox` is the content bounds plus a 40 px margin, the title block above and the legend below; an empty room renders *No devices in <room>.* Colours follow the patch view palette (`#090d1a` canvas, `#111828` cards, `#e6eaf4` / `#8e97ab` text, medium colours from `vocab.MEDIA`).

`fathom/raster.py` turns SVG text into PNG / PDF with the headless Chrome that `export.find_chrome` / `export._run_chrome` already use (60 s timeout): `svg_to_png(svg_text, out_path, *, width=2000, scale=1)` (height from the `viewBox` ratio, `--screenshot --window-size --force-device-scale-factor`), `svg_to_pdf(svg_text, out_path, *, paper="A3", landscape=True)` (`@page { size }`, `--print-to-pdf --no-pdf-header-footer`; `PAPERS` A4, A3, letter, tabloid), `render_bytes(svg_text, fmt, …)`, `viewbox_size(svg_text)`, `available()`, `MAX_PNG_WIDTH = 6000`. Errors are `RasterError(code, detail)` with `code` `chrome_missing` (no browser) or `chrome_failed` (non-zero exit, timeout, empty output; `detail` is a short redacted message). The server maps them to 400 `chrome_missing` / 502 `chrome_failed` (§5.7, §5.9) and answers HEAD without rendering.

### 6.10 Service worker & manifest (W1 files, W5 registration)

`sw.js` (W1, SHELL): `const VERSION = '0.5.2'`, cache names `fathom-shell-<VERSION>`, `fathom-pages-<VERSION>`, plus `IMAGES_CACHE = 'fathom-images-1'` for rack images. `VERSION` is bumped whenever the precache list or a precached file's contract changes, so `activate` drops the old caches; it is no longer equal to `fathom.__version__` (`0.4.0`). The server still replaces a `__FATHOM_VERSION__` placeholder when serving `/sw.js`, but the file holds a literal version. Precache list (exact; relative to the SW scope; `const PRECACHE` in `sw.js`):

```text
./  static/app.html  static/login.html  static/css/app.css  static/css/patchview.css  static/css/plan.css
static/js/app.js  static/js/api.js  static/js/model-core.js  static/js/inspector.js  static/js/assistant-ui.js
static/js/patchtable.js  static/js/patchtable-core.js  static/js/patchview.js  static/js/patchview-core.js
static/js/floorplan.js  static/js/floorplan-core.js  static/js/rack.js  static/js/rack-core.js
static/js/schedules.js  static/js/inventory.js  static/js/views-admin.js  static/js/presets-core.js  static/js/suggest-ui.js
static/js/views-sop.js  static/css/sop.css  static/js/console-core.js  static/js/trace-ui.js  static/css/trace.css
static/icons/icon-192.png  manifest.webmanifest
static/js/router-core.js  static/js/dom.js  static/js/explorer.js  static/js/explorer-core.js
static/js/entity-header.js  static/js/entity-core.js  static/js/datatable.js  static/js/datatable-core.js
static/js/drawer.js  static/js/drawer-core.js  static/js/search.js  static/js/search-core.js
static/js/home.js  static/js/home-core.js  static/js/feedback.js  static/js/feedback-core.js
static/js/wizard.js  static/js/wizard-core.js  static/js/page-device.js  static/js/page-room.js
static/js/page-rack.js  static/js/views-discovery.js  static/js/merge-ui.js
static/css/explorer.css  static/css/entity-header.css  static/css/datatable.css  static/css/drawer.css
static/css/search.css  static/css/home.css  static/css/feedback.css  static/css/wizard.css
static/css/page-device.css  static/css/page-room.css  static/css/rack.css  static/css/inventory.css
static/css/schedules.css  static/css/admin.css  static/css/discovery.css  static/css/inspector.css
static/css/patchtable.css
static/js/rack-elevation.js  static/js/rack-display.js  static/js/rack-display-core.js
static/js/rack-palette.js  static/js/rack-palette-core.js  static/js/rack-export.js  static/js/rack-export-core.js
static/css/rack-toolbar.css  static/css/rack-palette.css  static/css/rack-export.css  static/css/page-rack.css
static/js/tour.js  static/css/tour.css  static/js/improve-ui.js  static/js/scenes.js  static/css/scenes.css
static/js/speech.js  static/js/assistant-core.js  static/css/assistant.css
static/js/swap-ui.js  static/js/swap-core.js  static/css/swap.css
```
Every file under `static/js/` (except `package.json`) and `static/css/` is precached, so every view works offline once the shell has loaded online.

Precache uses `cache.addAll` per file with individual try/catch (a missing file must not break install). Strategies: navigations under `p/` and `s/` → network-first (3 s timeout) then cache; `GET api/v2/projects/<n>` and `api/v2/meta` → network-first then cache (response header `X-Fathom-Offline: 1` added when served from cache so the shell switches to read-only offline mode); `static/rack-images/**` → stale-while-revalidate in `IMAGES_CACHE` (never precached; that cache name does not follow `VERSION`, so images survive version bumps); other `static/**` → stale-while-revalidate; everything else → network only. `activate` deletes `fathom-*` caches other than the current shell, pages and images caches. Message `{type: "fathom:prefetch", urls}` → fetch + cache each (pages cache), reply via `event.source.postMessage({type: "fathom:prefetched", ok: n, failed: [urls]})`. `{type: "fathom:skip-waiting"}` → `skipWaiting()`.

Registration (W5, `app.js` and viewer pages): only if `'serviceWorker' in navigator && window.isSecureContext && location.protocol !== 'file:'`; `navigator.serviceWorker.register(<app root> + 'sw.js', {scope: <app root>})`; viewer pages get `<app root>` from `render_html(..., base_url=...)`. When not a secure context, Settings shows "Offline mode needs HTTPS (or localhost)".

`manifest.webmanifest` (W1) per FR-MOB-04; icons in `fathom/static/icons/`: `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `apple-touch-icon.png` (180), `favicon.ico` (32×32 PNG-in-ICO or plain PNG served as `image/png`); simple design: accent "F" glyph or three stacked bars on `#0b1020`. W1 generates them with a stdlib PNG writer (`zlib` + `struct`) once; the generator script is not shipped.

### 6.11 Mobile & iOS rules (all frontend units)

1. Layout heights: `height: 100vh; height: 100dvh;` (fallback first); `min-height: -webkit-fill-available` for the body on iOS < 15.4.
2. `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">`; pad top bar/bottom bar with `env(safe-area-inset-*)`.
3. No hover-only affordances; tooltips also on tap/long-press; `@media (hover: none)` shows always-visible action buttons.
4. Canvases (`.pv-viewport`, `.fp-viewport`, `.rk-viewport`): `touch-action: none`; listen to `gesturestart`/`gesturechange`/`gestureend` with `{passive: false}` and `preventDefault()`; `touchmove` with `{passive: false}` only on the canvas and only `preventDefault()` when ≥ 2 touches or a drag is active. Page-level pinch zoom stays enabled elsewhere.
5. Pointer Events everywhere (`pointerdown/move/up/cancel`), `setPointerCapture` on drag start, cancel cleanly on `pointercancel`/`lostpointercapture`; at most 2 active pointers tracked for pinch.
6. Long-press = 500 ms without moving > 8 px → context menu (also suppress the iOS callout with `-webkit-touch-callout: none` on draggables).
7. Form controls ≥ 16 px font; `inputmode` on numeric fields (`decimal`, `numeric`); date fields use `<input type="date">`.
8. Hit targets ≥ 44 × 44 px under `@media (pointer: coarse)` (port rows grow to 32 px height on touch, with a 44 px invisible hit area for dots).
9. Avoid `position: fixed` inputs at the bottom on iOS (keyboard overlap); sheets use `position: fixed` with `bottom: 0` but scroll their content.
10. File inputs for photos: `accept="image/*"` with `capture="environment"` offered as a separate "Take photo" button.

### 6.12 Harnesses & isolation

Each frontend unit ships a harness page under `fathom/static/dev/` that works when served by `fathom serve` (`/static/dev/<name>.html`, loopback or `FATHOM_DEV=1`), loads `fixture-v2.json` (or `?devices=N&cables=M` via `fixture-gen.js`), builds a store with `createStore`, a fake ctx (pickers resolve to the first candidate, `toast` logs) and mounts the module. Every harness and the app set `window.__fathomErrors = []` and push from `window.onerror`, `unhandledrejection` and a `console.error` wrapper; when the URL has `?smoke=1`, after the first render plus 1000 ms they write `document.documentElement.setAttribute('data-smoke', JSON.stringify({ready: true, errors: window.__fathomErrors, stats: window.__pvStats || null}))` (T2 reads this via `--dump-dom`).

| Harness | Owner | Mounts |
| --- | --- | --- |
| `dev/patchview.html` | W3 | `patchview.js` (`?devices=150&cables=600` uses `fixture-gen.js`) |
| `dev/floorplan.html`, `dev/rack.html`, `dev/schedules.html` | W4 | `floorplan.js` (with `samples/floorplans` images served from `/static/dev/plans/` copies), `rack.js`, `schedules.js` + `inventory.js` |
| `dev/patchtable.html`, `dev/index.html` | W5 | `patchtable.js`; index links all harnesses (with their query variants), the app, the viewer pages and `/login` |
| `dev/datatable.html` + `datatable-harness.js` | TABLE | `createTable` bound to the hash query; `?rows=N` synthetic rows (default 240), `?cards=1` card mode at sm, `?readonly=1`, `?appdialog=1` drill-down through `app.js` `openDialog` |
| `dev/explorer.html` + `explorer-harness.js` | EXPLORER | `mountExplorer` over the fixture devices; `?many=N` extra items, `?empty=1`, `?key=<k>` storage key (default `harness-devices`) |
| `dev/entity.html` + `entity-harness.js` | ENTITY | `mountEntityHeader` + `entity-core` facts, tabs and summary cards; hash `#/<device\|room\|rack>/<id>[/<tab>]`; `?rows=N`; `window.__eh` |
| `dev/drawer.html` + `drawer-harness.js` | DRAWER | `createDrawer` on a shell-shaped `#app-inspector`; state in the hash (`sel`, `sec`, `drawer=0`) written with `drawerHistory` |
| `dev/search.html` + `search-harness.js` | SEARCH | `openSearch` against the server (`?project=`, default `campus-demo`) or the fixture offline (`?fixture=1`); `?role=viewer`, `?recent=`, `?q=&cat=`; navigations in `window.__sr` |
| `dev/feedback.html` + `feedback-harness.js` | FEEDBACK | every `feedback.js` state side by side, notices and bell; `window.__fb` |
| `dev/wizard.html` + `wizard-harness.js` | WIZARD | `openWizard` and `bulkAdd` with a `makeCtx` ctx; `?open=devices\|cables\|generic`, `&sample=1`, `&step=…`, `?readonly=1`; commits in `window.__wz` |
| `dev/rack-palette.html` | PAL | `mountRackPalette` over a stub library (`bootHarness` in `rack-palette.js`); `?api=0` offline presets only, `?fail=1` library failure, `?many=N` extra entries |
| `dev/rack-export.html` + `rack-export-harness.js` | XPT | `openRackExport` on the page's inline doc with a stub ctx (stub library API, attachments resolved to a static image); `?api=0` drops `ctx.api`, `?open=1` opens on load; `window.__rx = {ctx, open(opts), results, last, calls}` |

`fathom/static/dev/fixture-gen.js` (W3): `export function makeFixture({devices = 150, cables = 600, seed = 1} = {})` → a valid v2 doc (single room `main`, mixed disciplines, 4–24 ports per device, cables only between compatible ports, deterministic for a seed). T2 tests validate it with `validateLocal` (0 errors).

### 6.13 Shared UI components (UI uplift; `docs/ui-audit.md` B.2, D1–D11)

Each component is a DOM module plus, where it has logic, a pure `*-core.js` (§6.1 rules: Node-importable, tested by `tests/js/<name>-core.test.mjs`, the DOM contract by `tests/js/<name>-contract.test.mjs` and the browser behaviour by `tests/test_ui_<name>.py`). Class prefixes per D11 (§6.1). Every view builds its lists, pages, drawers and states from these; a view does not re-implement one.

#### 6.13.1 Router core — `js/router-core.js` (ROUTER)

Pure (no DOM, timers or storage globals; storage is injected).

```js
export const BP = {md: 700, lg: 1100};
export function layoutFor(width) {}          // 'sm' (< 700) | 'md' (700–1099) | 'lg' (>= 1100)
export const DEFAULT_VIEW = 'home';
export const VIEW_SHAPES = {devices: ['id','tab','sub'], rooms: ['id','tab'], racks: ['id','tab','sub'], plan: ['id'],
  schedules: ['tab'], imports: ['tab'], settings: ['tab'], discovery: ['tab','sub'], history: ['id']};
export const SECTIONS = [/* {key, label, glyph, views, nav: 'sm'|'all'} — table in §6.4 */];
export const VIEW_ROLES = {};                // view -> minimum role (none today)
export const TAB_ROLES = {settings: {users: 'admin', backups: 'admin', sharing: 'editor', trash: 'admin', invites: 'admin', suggestions: 'admin'}};
export function canSee(view, role, tab) {}   // role rank viewer < editor < admin
export function sectionOf(view) {}           // section key; unknown views -> 'data'
export function sectionsFor(role) {}         // SECTIONS with only the permitted views; empty sections dropped
export function sectionRoot(key, route, role) {} // Route of the section's first permitted view, or null
export function parseRoute(hash) {}          // -> Route
export function buildRoute(route) {}         // -> '#/…'; trailing empty segments dropped; query values keep : , | / unescaped
export function withQuery(route, patch) {}   // merge query keys; null/undefined/'' deletes
export function mergeRoute(route, partial) {}// a new view clears id/tab/sub/extra; a given query replaces the whole query
export function sameRoute(a, b, ignoreKeys) {} // routes or hashes; empty view == DEFAULT_VIEW
export function selToString(sel) {}          // §6.4 `sel` grammar
export function selFromString(s) {}
export function navMemory(storage) {}        // -> {remember(project, hash), target(project, key, route, role) -> hash|'', clear()}
export function legacyHash(project, room, view, params) {} // app.js buildHash's algorithm; empty view -> DEFAULT_VIEW
export const MOVED_TABS = {settings: {locations: 'locations', systems: 'systems'}};
export function movedRoute(route) {}         // route or hash -> the route it moved to (view swapped, room and query kept), or null
```

**Route** = `{project, room, view, id, tab, sub, extra: string[], query: {key: string}}` (all strings; segments decoded; `__proto__` keys ignored). Grammar, query keys and history rules: §6.4 Router. Tests: `tests/js/router-core.test.mjs`, `router-contract.test.mjs`; `tests/test_ui_router.py` smoke-tests the shared Chrome helper `tests/_ui.py`.

#### 6.13.2 Explorer — `js/explorer.js` + `js/explorer-core.js` (EXPLORER)

A filterable, grouped list beside a page (entity pages, plan, racks). Side panel at md/lg, resizable 240–480 px (pointer drag on `.ex-resizer`, 12 px hit area, 20 px under coarse pointers; arrow keys step 16 px) and collapsible to a 56 px rail; at sm a slide-in drawer with `.ex-backdrop`, focus trap and Esc (D4 layer `explorer`). Width and collapse persist per `key` (§6.14).

```js
export function mountExplorer(el, opts) {} // -> handle
// opts: key (storage key, required), title, glyph, items, chips, match(item, q), toolbar, footer(shown, total) | string,
//   rail, selected, onSelect(item), mobileLabel, listId, contentLabel, storage, renderItem(item, base) -> Node,
//   itemAttrs(item) -> {}, headSlot: Node, emptyText: string | (query, total) -> string
// item: {id, label, sub, group, glyph, href, badge, depth}; chip: {key, label, test(item)} (OR within chips, AND with the query)
// toolbar: [{key, label, glyph, title, pressed, run}]; rail: [{key, label, glyph, href, active}] or groups [{items: [...]}]
// handle: {root, side, list, content, search, setItems(items), setRail(rail), setChips(chips), setHeadSlot(node),
//   update(partial), setSelected(id), open(), close(), isOpen(), mode() -> 'side'|'drawer', isCollapsed(),
//   width(), setCollapsed(bool), setWidth(px), relayout(), destroy()}
```

DOM: `div.ex-root` > `aside.ex-side` (`.ex-head` with `.ex-titlebar` (`.ex-title`, `.ex-close`), `input.ex-search`, `.ex-chips` of `button.ex-chip[aria-pressed]`, `.ex-toolbar` of `.ex-tool`; `.ex-slot` head slot; `ul.ex-list[role=listbox]` (id = `listId`) of `li.ex-item[role=option][data-id][aria-selected]` holding `a.ex-item-link` or a `div.ex-item-row`; group headers `.ex-group`; `.ex-foot`; `.ex-collapse`; `.ex-rail` when collapsed), `.ex-resizer`, `.ex-backdrop`, and `section.ex-content` > `div.ex-page` (= `handle.content`, where the page renders). Controls inside a row that must not pick the item carry `[data-ex-ignore]`. `open()`/`close()` act only at sm. `update(partial)` applies items, selected, chips, rail, headSlot, toolbar, footer, emptyText, match, renderItem, itemAttrs and mobileLabel without a remount (key, title and glyph are fixed).

Core: `MIN_WIDTH` 240, `MAX_WIDTH` 480, `DEFAULT_WIDTH` 300, `RAIL_WIDTH` 56, `KEY_STEP` 16, `STORAGE_PREFIX` `'fathom.ui.explorer.'`, `storageKey(key)`, `clampWidth(w)`, `loadExplorer(storage, key)` / `saveExplorer(storage, key, state)` (`{w, c}`), `defaultMatch(item, q)` (label or sub contains q), `filterItems(items, q, activeChipKeys, chips, match)`, `groupItems(items)`, `flattenGroups(groups)`, `nextIndex(count, current, key)` (Arrow/Home/End/PageUp/PageDown), `resizeKey(width, key)`, `dragWidth(startWidth, startX, x)`, `explorerMode(width)` (`'drawer'` at sm, else `'side'`), `footerText(shown, total, footer)`, `openLabel(label, total)`. Harness `dev/explorer.html`. Tests: `test_ui_explorer.py`, `explorer-core.test.mjs`, `explorer-contract.test.mjs`.

#### 6.13.3 Entity header — `js/entity-header.js` + `js/entity-core.js` (ENTITY, D5)

Sticky page header for device, room and rack pages. The header and a sentinel are **prepended** to `host` (the page content must follow inside `host`, since `position: sticky` sticks within its parent). Compact (`.eh--compact`) once the sentinel leaves the scroller and always at sm; compact mode keeps badges and tabs.

```js
export function mountEntityHeader(host, options) {} // -> {el, update(partial), setTab(key), setTabs(tabs, activeTab), isCompact(), destroy()}
// options: kind, id, glyph, title, subtitle, status, facts, badges,
//   actions: [{key, label, primary?, danger?, href? | run}], overflow: [{key, label, danger?, run}] (⋯ menu),
//   tabs: [{key, label, count?, href}], activeTab, thumb, onTab(key)
// facts: [{key?, label, value, href?}]; badges: [{label, level, title?, onClick?}]
```

DOM: `.eh-sentinel`, then `header.eh` > `.eh-bar` (`.eh-main`: `.eh-glyph`, `.eh-titles` (`.eh-title`, `.eh-subtitle`), `.eh-status`, `.eh-badges`, `.eh-facts`; `.eh-actions` of `button.eh-action` or `a.eh-action` (with `href`; `.eh-primary` / danger look kept), `.eh-more-wrap` > `button.eh-more[aria-haspopup=menu]` + `.eh-menu` of `.eh-menu-item`), then `nav.eh-tabs[role=tablist]` of `a.eh-tab[role=tab][data-tab][href][aria-selected]` (with `.eh-count`); `.eh--stuck` while stuck. Tabs are real links (the URL is the state, FR-UX-10); Arrow keys move focus only, Enter follows. `setTabs` changes labels, counts and hrefs in place (a different tab set rebuilds only the strip); `update` with other keys re-renders and restores focus to the same tab, action, ⋯ or badge.

Core: `TAB_LABELS` (`overview`, `ports`, `cables`, `network`, `dmx`, `channels`, `inventory`, `procedures`, `files`, `devices`, `racks`, `plans`, `elevation`, `ledwall`), `tabLabel(key)`, `statusPill(status)`, `primaryAddress(device)`, `rackPosition(doc, device)`, `deviceFacts(doc, vocab, device, overlay, opts)`, `roomFacts(doc, room, opts)`, `rackFacts(doc, rack, opts)`, `deviceTabs(doc, device)` (`overview`, `ports`, `cables`, `network`, then `dmx` when the device has DMX, `channels` when it has console channels and `ledwall` when it has `led_wall`, then `inventory`, `procedures`, `files`), `roomTabs()` (`overview`, `devices`, `cables`, `racks`, `plans`, `procedures`), `rackTabs(doc, rack)` (`overview`, `elevation`, `devices`, then `accessories` when a rack is given, even an empty one, then `cables`), `resolveTab(tabs, requested)` → `{tab, redirect}` (missing, empty or unknown → `overview` with `redirect: true`, so the page replaces the URL), `summaryCards(kind, doc, entity, ctxInfo)` (overview drill-down cards; problem counts use problem reports `doc.problems`, never validation results). For racks, `rackFacts(doc, rack, {info})` lists room, height, width, form factor (`2-post`, `4-post`, …), used, free, devices, location and row, and `summaryCards('rack', doc, rack, {info, tabs})` gives used (*of n U*), free, weight (with a limit: *kg of X max*, level `warn` and a title *x kg over the max* when over), power (*W of X limit*, the same way), devices, accessories (linking to its tab when `tabs` has it), cables and problems; without `info` it keeps the older set (height, used, free, devices, cables, problems). Pages: `page-device.js` (`pd-`), `page-room.js` (`pr-`), `page-rack.js` (`rp-`). Harness `dev/entity.html`. Tests: `test_ui_entity.py`, `test_ui_pdev.py`, `test_ui_proom.py`, `test_ui_rk.py`, `entity-core.test.mjs`, `entity-contract.test.mjs`.

#### 6.13.4 DataTable — `js/datatable.js` + `js/datatable-core.js` (TABLE, D8, D9)

Every read list of records renders through `createTable`; drill-down counts open `openTableDialog`. **Exemptions (D9)**: the patch table's blocks mode (`.pt-block table`), the label sheet (`.sch-labels`), Markdown tables in SOP pages (`.md-table`), inspector editor grids and the documentation-import selection grids (`#di-devices`, `#di-connections`), the inventory import mapping grid (`#as-imp-map`), picklist editor (`#as-pick-values`) and kit return checklist (`#as-kit-ret`, `#as-kit-ret-stock`), picker dialogs and the map groups dialog, the search list `#app-palette-list`, explorer lists, the drag-source lists `#rk-unracked` and `#fp-unplaced`, the JSON view and the server-rendered viewer pages.

```js
export { PAGE_SIZES, EMPTY } from './datatable-core.js';
export function createTable(host, opts) {} // -> handle
// opts: key (required), scope, caption, columns, rows, rowId(row), onRow(row, ev), rowAttrs(row) -> {}, rowClass(row),
//   groupBy, groupOrder, selectable (bool | fn(row)), bulkActions: [{label, danger?, run(rows)}], actions (toolbar nodes),
//   ids: {root, table, search, csv, columns, selectAll, filters: {colKey: id}}, url: {get() -> query, set(patch, {replace})},
//   urlFilters: 'authoritative', pageSizes, pageSize, sticky, density, empty: {title, text, action}, csvName, highlight,
//   storage, persist (false = no localStorage), noun: {one, many}, bulkNoun: {one, many}, readOnly (bool | fn),
//   tableClass, cards (card layout at sm, opt-in), search: false, csv: false, searchPlaceholder,
//   remote: (state) -> Promise<{rows, total, all?}> (server paging: asks again when q, sort, filters, page or page
//   size change, 250 ms after typing; shows rows as returned, no client sort/search/filter; a newer request drops an
//   older answer; the CSV link is hidden; selection covers the page on screen; errors show Retry)
// column: {key, header, value(row), cell(row) -> Node|string, csv: fn | false, sortable, filterable, searchable,
//   hideOnMobile, hidden, align: 'right'|'center', width, sticky, options: [value | {value, label}] (remote filter choices)}
// handle: {root, setRows(rows), setLoading(bool), setError(err, retry), setHighlight(id, {scroll}), setCsvName(name),
//   getState(), setState(partial), readUrl(), info() -> {total, filtered, page, pages, pageSize},
//   getSelection(), clearSelection(), refresh(), reload() (remote: ask the server again), destroy()}
// events on root: 'dt:state' (state snapshot), 'dt:select' ({ids}), 'dt:row' ({id, row}; Enter or click, not from controls)
export function openTableDialog(ctx, opts) {} // {title, columns, rows, onRow, key, rowId, noun, empty, csvName, pageSize,
//   storage, rowAttrs, rowClass, tableClass, actions: [Node], onOpen({table, close, box}) -> cleanup?};
//   persists only pageSize, hidden and density
```

DOM: `div.dt-root` > `.dt-toolbar` (`input.dt-search`, `.dt-filters` of `button.dt-filter` per visible filterable column opening a `.dt-pop` value list, `.dt-cols` column chooser + density, `a.dt-csv[role=button][download]` whose `href` is a Blob URL of the filtered rows as CSV (visible columns, `csv` overrides), `.dt-count`), `.dt-bulk` (`.dt-bulk-count`, `.dt-bulk-actions`) while rows are selected, `.dt-scroll` > `table.dt-table` (`thead` sticky, `th[scope=col]` with `.dt-sort`; `tr.dt-row[data-id]`, `.dt-hl` highlighted, `.dt-group` headers; `.dt-hide-sm` mobile-hidden cells; `.dt-cards` card mode), `.dt-pager` (page size `.dt-size`, `.dt-range`, `.dt-pager-nav`), `.dt-empty` / `.dt-error` (with `.dt-retry`) / `.dt-skel`. Row clicks ignore `input, button, a, select, textarea, label, summary, [contenteditable], [data-dt-ignore]`. Space toggles selection; select-all selects the whole filtered set across pages. `cell(row)` may return the same Node every call; the table re-parents it so its state survives re-renders.

State: `{q, sort: {col, dir: 1|-1} | null, filters: {col: [values]}, page, pageSize, hidden: [col], density: 'normal'|'compact', extra: {}}`. URL (with `url`): `q`, `sort` (`col`, or `-col` descending), `f.<col>` (values joined with `|`; `\` escapes `\ | ~`; `~` = the `EMPTY` value `(empty)`), `pg` (only when > 1); every table write *replaces*. Storage: `fathom.ui.table.<scope>.<key>` keeps `{v, sort, filters, pageSize, hidden, density, extra}`; `q` and `page` are URL-only. Without `f.*` in the URL stored filters apply, unless `urlFilters: 'authoritative'` (then the URL alone decides). Core: `PAGE_SIZES` `[25, 50, 100, 200]`, `DEFAULT_PAGE_SIZE` 50, `STATE_VERSION` 1, `EMPTY` `'(empty)'`, `DENSITIES`, `textOf(v)`, `normalizeColumns(cols)`, `compareValues(a, b)` (numeric-aware; empty values sort last), `createIndex(rows, columns)`, `cleanFilters(filters, columns)`, `defaultState(columns, opts)`, `mergeState(state, partial, columns)`, `matchesQuery(row, columns, q, hidden)`, `applyState(rows, columns, state, opts)` → `{rows, total, filtered, pageRows, page, …}` (opts `index`, `groupBy`, `groupOrder`), `distinctValues(rows, column, index)`, `selectAllFiltered(rows, columns, state, rowId, canSelect)`, `toCsv(columns, rows)` (RFC 4180, `\r\n`), `isTableParam(key)` (`q`, `sort`, `pg`, `f.*`), `stateToParams(state)`, `paramsToState(query, columns)`, `urlPatch(query, state)`, `storageKey(scope, key)`, `loadState(storage, scope, key, columns, defaults)`, `saveState(storage, scope, key, state)`. Harness `dev/datatable.html`. Tests: `test_ui_datatable.py`, `datatable-core.test.mjs`, `datatable-contract.test.mjs`.

#### 6.13.5 Drawer — `js/drawer.js` + `js/drawer-core.js` (DRAWER, D3, D4)

Owns the inspector host `#app-inspector`: mode classes, roles, backdrop, focus trap, Esc and focus return; `inspector.js` renders its content (§6.8).

```js
export function createDrawer(host, {label, onClose(reason), layers}) {}
// -> {el, open({focus = true}), close(), isOpen(), mode() -> 'docked'|'sheet'|'full', relayout(width?), destroy()}
export function domLayers(doc, host) {} // -> {palette, dialog, trace, assistant, explorer}: which layers are open in the DOM
// (dialog = any rendered [role=dialog][aria-modal=true] outside the host and the other layers)
```

Modes by width: **docked** ≥ 1100 px (beside `#app-main`, not modal; the parent gets `.dr-docked-open`), **sheet** 700–1099 px (right-hand sheet), **full** < 700 px (88dvh bottom sheet); sheet and full are modal (`role=dialog`, `aria-modal`, `.dr-backdrop`, focus trap). Classes on the host: `.dr-host`, `.dr-docked|.dr-sheet|.dr-full`, `.dr-open`. Esc (D4 order, topmost first: palette, dialog, trace, assistant, explorer, drawer): the drawer closes only when it is the top layer; inside a text field the first Esc blurs it and the second closes; a docked drawer closes on Esc only while focus is inside it. Motion respects `prefers-reduced-motion`.

Core: `drawerMode(width)`, `isModal(mode)`, `parseDrawer(query)` → `{sel, section, open}` (only `drawer=0` keeps a selection with the drawer closed), `drawerParams(state)` (query patch: `sel`, `sec`, `drawer`), `drawerHistory(prev, next)` → `'push'` (opening from closed) \| `'replace'` (switching subject or section, closing) \| `null`, `LAYERS`, `topLayer(flags)`, `CANVAS_VIEWS` `['patch', 'plan', 'map']`, `isCanvas(view, route)` (canvas views, plus `racks` with no id or tab `elevation`), `selectionOpensDrawer(view, route, layout, intent)` (intent — list row, search, *Details* — always opens; a canvas selection opens only at lg), `trapIndex(count, current, back)`. In the shell a canvas selection below lg writes `drawer=0` and shows `#app-selbar` (*Details* opens, × clears). Harness `dev/drawer.html`. Tests: `test_ui_drawer.py`, `test_ui_ins.py`, `drawer-core.test.mjs`, `drawer-contract.test.mjs`.

#### 6.13.6 Search — `js/search.js` + `js/search-core.js` (SEARCH, FR-SRCH)

```js
export function openSearch(ctx, {query, category}) {} // -> {root, input, close()}; one palette at a time
export function closeSearch() {}
```

A dropdown anchored under `#app-search` at md/lg, a full-screen sheet at sm. Online it calls `api.search(project, q, {limit: 40, kinds})` (150 ms debounce) and merges network hits computed from the doc; offline, without `api` or on error it uses `augmentLocal` and the footer says *Offline search*. Hits without `status` get it from the doc; `roleFilter` hides draft pages from viewers. With an empty query it lists **Recent** (`recentHits`, from `ctx.recent`) and, in All, **Go to** (one entry per `ctx.sections`). Enter opens `targetFor(hit, route, doc)` through `ctx.navigateRoute` and pushes the target to recents. DOM: `div#app-palette.sr-root[role=dialog]`, `input#app-palette-input.sr-input[role=combobox][aria-expanded][aria-activedescendant]`, `select#app-search-cat.sr-cat`, `ul#app-palette-list.sr-list[role=listbox]` of `li.sr-group` headers and `li.sr-hit[role=option]#sr-hit-<n>[data-hit-kind][data-hit-id]`; the no-results row and `button.sr-all` (search all categories) sit outside the listbox.

Core: `CATEGORIES` (`{key, label, glyph, kinds}`: `all`, `devices` [device], `inventory` [device], `rooms`, `racks`, `ports`, `cables`, `networks` [network, interface], `plans` [floorplan], `procedures` [page], `files` [attachment]), `KIND_ORDER` (= `fathom.search.KIND_ORDER`), `kindsFor(key)`, `categorize(hit)`, `groupHits(hits, cat)` (6 per group in All, 50 in one category), `augmentLocal(doc, q, limit)`, `mergeHits(a, b)`, `roleFilter(hits, role)`, `targetFor(hit, route, doc)` → partial route with `id`, `tab`, `sub` and `query` always set, or `null` (attachment without a device) — targets per FR-SRCH-02, `recentType(hit)`, `recentHits(doc, recent)`, `moveActive(count, index, delta)`, `noMatchText(q, cat)`. Harness `dev/search.html`. Tests: `test_ui_search.py`, `test_ui_shell.py::test_search_palette_keyboard`, `test_search_kinds.py`, `search-core.test.mjs`, `search-contract.test.mjs`.

#### 6.13.7 Home — `js/home.js` + `js/home-core.js` (HOME, FR-UX-13)

`mount(el, ctx)` → `{route(), refresh(), destroy()}`; the `home` view and `DEFAULT_VIEW`. Renders `div.hm-root`: `.hm-head` (`.hm-kicker`, `h1.hm-title` project title, `.hm-lede` counts), `section.hm-sections` > `.hm-grid` of `a.hm-card[data-section]` (one per `ctx.sections`, copy from `SECTION_COPY`), `section.hm-rooms` of `a.hm-room[data-room]` with `.hm-links` (`a.hm-link[data-link]`: `patch`, then `plan`, `racks`, `sop` when the room has them, and `room` (the room page)), `section.hm-recent` / `.hm-strip` of `a[data-type][data-id]` (recents, newest first), `section.hm-projects` of `a.hm-project`, and `.hm-start` for an empty project. Every card is a real `<a href>` from `ctx.routeHref`. It reads `fathom.ui.recent.<project>` directly (through `recentKey`) when `ctx.recent` is not given; the projects section shows a skeleton, then an inline error with Retry (`ctx.projectsStatus`, `ctx.reloadProjects`). Core: `SECTION_COPY`, `RECENT_TYPES` (`device`, `room`, `rack`, `page`), `RECENT_MAX` 8, `RECENT_LABELS`, `recentKey(project)`, `countsText(devices, cables)`, `projectTitle(doc, name)`, `sectionCards(sections)`, `recentInput(lists, stored)`, `recentStrip(doc, recent)`, `roomCards(doc, recent, pages)`, `projectCards(projects, current)`. Tests: `test_ui_home.py`, `home-core.test.mjs`, `home-contract.test.mjs`.

#### 6.13.7a Project gallery — `js/home-gallery.js` + `js/home-gallery-core.js` (FR-GAL-05, FR-GAL-06, FR-ACC-03)

Members only (FR-ACC-03): `cardMenu` adds `members` after `private` (admins only); `privacyBadge` gives `{key: 'members'}` for `card.members_only` (from the project list, through `folderGroups`); `accessLines` ends with `members_only` and `links` when it is on; `membersDialog(state)` → `{on, title, keep, lose, blockers, notes, action, canApply}` shapes the dialog (`.hm-members`, typed-name `input`, `.hm-gal-err`, *Revoke links…* when `active_links` blocks).

`home.js` builds `section.hm-projects` through `createGallery(ctx, {hrefFor, go, refresh, trashHref?, extraItems?})` → `{render(list, current, layout, status, retry), reload(), destroy()}`. It fetches `GET /api/v2/folders` once, then renders `.hm-gal-head` (`h2#hm-projects-h`, `.hm-gal-tools` for server-wide editors: `button.hm-gal-hist[data-history=undo|redo]` (title names the step) and `button.hm-gal-new` *New folder…*) and one `div.hm-folder[data-folder=<fid>|none]` per folder (empty folders included) and for *No folder*, each with `.hm-folder-head` (name, count, `button.hm-gal-more` with Rename… / Delete folder…) once any folder exists, and a grid of `div.hm-gal-card[data-project]` = `a.hm-project` (title, org · counts, `span.hm-gal-badge[data-badge=private|shared|public|open]`) + `button.hm-gal-more` opening `.app-menu.hm-gal-menu` with `button[data-action=open|move|private|access|trash]`; a disabled item is followed by `.hm-gal-why[data-why=<action>]` with the reason (touch has no tooltips). For admins a `details.hm-trash` group follows (`.hm-trash-card[data-trash=<dir>]` with `button.hm-trash-restore`, a link `a[data-link=settings-trash]`). The section is hidden with one project at md/lg unless a folder, a trash entry or an undo step exists. `ctx.projects` rows carry `folder`, `role`, `locked`, `share_links`, `org`, `rooms`, `devices`; `ctx.session` gives `auth_enabled`, `public_view` and the server-wide role. `extraItems(card)` adds menu items after Move to (for Duplicate). Core: `NO_FOLDER_LABEL`, `ROLE_LABELS`, `atLeast(role, needed)`, `serverRole(session)`, `folderGroups(projects, folders, current)`, `privateSupport(session)`, `privacyBadge(card, session)`, `cardMenu(card, session, extra)`, `moveChoices(folders, current)`, `accessLines(access)`, `privateConfirm(access)` → `{head, links, notes}`, `historyLabel(entry)`, `steps(entry, 'undo'|'redo')` → ops, `checkOps(ops, state)` → `{ops, problem}`, `createHistory(limit)`, `trashCards(items, retentionDays, now)`. Tests: `test_ui_home_gallery.py`, `home-gallery-core.test.mjs`.

#### 6.13.8 Feedback — `js/feedback.js` + `js/feedback-core.js` (FEEDBACK, FR-UX-14)

```js
export function skeleton(kind, n) {}        // kind table|cards|page|list -> div.fb-skeleton.fb-skeleton-<kind>[aria-busy=true]
export function emptyState({title, text, action, secondary}) {} // action/secondary: Node | string | {label, href} | {label, run}
export function inlineError(err, retry, {compact}) {} // div.fb-error[role=alert] (.fb-error-offline offline) + button.fb-retry
export { inlineError as errorState };
export function confirmScope(ctx, {verb, count, noun: {one, many}, scope, danger, detail, ok, title}) {} // -> Promise<bool>
export function staleBadge({fetchedAt, fetchedRev, currentRev, onRefresh, label, always, now}) {}
//   -> span.fb-stale (+ .fb-is-stale, data-reason age|revision) with update(patch), refresh(), destroy(); re-checks every 30 s
export function reviewBadge({count, label, title, onClick}) {} // -> button.fb-review ('<count> <label>'), or null when count <= 0
export function createNotices(storage, project, opts) {} // -> {key, add(n), list(), unread(), markRead(id), markAllRead(), clear(), subscribe(fn)}
export function mountBell(button, countEl, notices, ctx) {}
//   -> {open(), close(), toggle(), render(), isOpen(), destroy(), pop, menu}; the popover .fb-bell-pop is appended to body
```

Rules: loading shows a skeleton, never a blank pane; an empty list says what is missing and offers the next action; a failed load or write shows `inlineError` beside the content with Retry (a toast alone is not enough); bulk and destructive changes confirm with `confirmScope` naming verb, count, noun and scope (*Delete 3 devices from Main Auditorium?*); overlay-derived data carries a stale badge (stale after `STALE_AFTER_MS` = 15 min or when the project revision moved); review badges (duplicates, open problems) jump to their section. Notices (`{id, level, text, href, t, read}`, newest first, max `MAX_NOTICES` 50; the same text again within `NOTICE_DEDUPE_MS` 60 s is dropped) persist per project in sessionStorage; the shell posts restored offline edits, overlay refresh failures and finished or failed builds. Core: `STALE_AFTER_MS`, `NOTICE_DEDUPE_MS`, `MAX_NOTICES`, `NOTICES_PREFIX` `'fathom.ui.notices.'`, `relTime(ms, now)`, `freshText(fetchedAt, now, stale, label)`, `freshness(fetchedAt, now, fetchedRev, currentRev)` → `{stale, reason, text}`, `scopeText(o)`, `addNotice(list, n, now)`, `markRead(list, id)`, `markAllRead(list)`, `unreadCount(list)`, `noticesKey(project)`, `parseNotices(raw)`, `bellLabel(unread)`, `countText(unread)`, `errorInfo(err, online)` → `{kind: 'offline'|'server'|'error', title, message}`, `SKELETON_KINDS`, `skeletonSpec(kind, n)`. Harness `dev/feedback.html`. Tests: `test_ui_feedback.py`, `test_ui_states_*.py`, `feedback-core.test.mjs`, `feedback-contract.test.mjs`.

#### 6.13.9 Wizard — `js/wizard.js` + `js/wizard-core.js` (WIZARD)

```js
export function openWizard(ctx, spec) {} // -> Promise (resolves with the submit result, or null when cancelled)
// spec: {key, title, data, steps: [{key, label, render(body, data, api) -> leave?, validate(data) -> {field: message}}],
//   review(data) -> Node, submit(data) -> Promise, result(res) -> {text, href, hrefLabel}, submitLabel, busyLabel,
//   reviewLabel, resultLabel, discardText, onClose}
// api passed to render: {data, body, box, revalidate(), rerender(), finish(value), …}
//   finish(value) closes the wizard at once and resolves with value (not while submitting)
export function bulkAdd(ctx, {kind: 'devices'|'cables', room}) {} // paste -> map -> preview -> review -> result
export function rememberForm(key, data) {}  // localStorage fathom.ui.form.<key>
export function recallForm(key) {}
```

`div.wz-backdrop.app-dialog-backdrop` > `div.wz[role=dialog][aria-modal=true][data-wizard]` (`.wz-head`, `ol.wz-steps` of `li.wz-step[data-step]`, `.wz-body`, `.wz-foot` with `.wz-back`, `.wz-next`). Review and Result steps are appended automatically; Next stays disabled while `validate` returns errors, shown inline under their field via `aria-describedby`; Esc, × and the backdrop ask before discarding entered data; a read-only store opens nothing. `bulkAdd` writes one `ctx.commit(ops, label)` (one undo step through the change queue); its result link (`resultRoute`) opens the new device's page, the devices landing or `schedules/cables` with `hl` = the first new id and `f.id` = all of them (2–50 ids); the column mapping is remembered per kind (`fathom.ui.form.bulk-devices`, `bulk-cables`). Used by `#inv-bulk-add`, `#sch-bulk-add`, the devices landing and the room page's empty Devices tab. Core: `MAX_ROWS` 1000, `FORM_PREFIX` `'fathom.ui.form.'`, `DEVICE_FIELDS`, `CABLE_FIELDS`, `fieldsFor(kind)`, `splitRecords(text, delim)`, `detectDelimiter(text)`, `parsePasted(text, opts)`, `normHeader(text)`, `guessMapping(header, fields)`, `looksLikeHeader(header, fields)`, `mappingErrors(mapping, fields, header)`, `rowObject(cells, mapping)`, `resolveRoom(doc, text)`, `resolveStatus(text, vocab)`, `resolveKind(text, vocab)`, `resolveEndpoint(doc, value, portText)`, `validateDeviceRow(doc, row, opts)`, `deviceRowWarnings(doc, row)`, `validateCableRow(doc, row, opts)`, `cableRowWarnings(doc, row, opts)`, `validateRows(doc, kind, rows, opts)`, `bulkDeviceOps(doc, rows, opts)`, `bulkCableOps(doc, rows, opts)`, `replacedCables(ops)`, `canAdvance(step, errors)`, `plural(n, one, many)`, `reviewText(kind, count, roomName)`, `commitLabel(kind, count)`, `resultRoute(kind, ids)`, `loadForm(storage, key)`, `saveForm(storage, key, data)`, `applyRemembered(header, mapping, remembered, fields)`, `rememberMapping(header, mapping)`. Harness `dev/wizard.html`. Tests: `test_ui_wizard.py`, `wizard-core.test.mjs`, `wizard-contract.test.mjs`.

#### 6.13.10 DOM helpers — `js/dom.js`

```js
export function h(tag, attrs, children) {} // element; attrs: class, text, html, on<event> (listener), style (string or object:
//   camelCase, hyphenated and --custom keys; null values skipped), other keys as attributes (undefined/null/false skipped,
//   true = ''); children: Node | string | number | array of them (null/undefined/false skipped)
export function esc(s) {}                  // HTML-escape & < > " '
export function on(target, type, fn, opts) {} // addEventListener -> idempotent off()
```

New modules import `h`/`esc`/`on` from `dom.js` (`app.js` re-exports `h` and `esc` for older callers). Tests: `tests/js/dom.test.mjs`.

#### 6.13.11 Rack modules — display, palette, export, elevation (Rackula features)

The racks landing (§6.7.2) and the rack page (§6.7.3) are built from these modules. Some modules import another module as a namespace and check that an export exists before calling it; they keep that pattern.

- **`js/rack-display-core.js`** (pure): `DISPLAY_MODES = ['label', 'image', 'both']`; `ANNOTATION_FIELDS` = `[{key: '', label: 'None'}, name, model, ip ("IP address"), serial, asset_tag, code, power, weight, status]`; `CATEGORY_COLORS` (§4.4.7); `STORAGE = {display, annotate, face}` (§6.14); `FALLBACK_COLOR = '#9aa3b5'`; `isHexColor(s)`, `templateInfo(doc, device, info)` (`info[template]`, else the `doc.templates` entry — the reverse of `rack-core.rackTotals`, which looks in `doc.templates` first), `blockColor(device, vocab, info)`, `deviceImage(device, info, face, {base, attachmentUrl})`, `formatNumber(n)`, `annotationValue(doc, device, field, info)` (§4.4.7), `airflowGlyph(airflow, face)` → `{glyph, title}` or null (mirrored on the rear), `luminance(hex)`, `contrastRatio(l1, l2)`, `textColorOn(hex)` → `#000` or `#fff`.
- **`js/rack-display.js`**: `loadTemplateInfo(ctx, ids)` → Promise of `{id: summary}` — project templates come from `ctx.store.doc.templates`; the rest from `ctx.api.library({ids, project})` in chunks of `CHUNK = 100` ids, cached per project and id; never rejects (`{}` without `ctx.api`). `peekTemplateInfo(ctx, id)` (a project template, the cached summary or null once settled, `undefined` while unknown or in flight), `clearTemplateInfoCache()`.
- **`js/rack-palette-core.js`** (pure) + **`js/rack-palette.js`** + `css/rack-palette.css` (prefix `rpal-`): a searchable library palette of rack-mountable templates. `mountRackPalette(el, ctx, {onPick(entry, template), onDragStart(entry, event), presets, storage})` → `{root, destroy, focus, refresh}`. Data from `ctx.api.library({source: 'all', rack: 1, project})` (presets passed in `opts` without an API); `onPick` gets the full template (`ctx.api.template`). Search, category chips, Favourites and Recent sections, results in pages of 200 with "show more"; rows show a lazy thumbnail (`static/rack-images/<image_front>`) or a category swatch, name, maker/model, `nU`, a star and Add; Enter adds, `f` stars, arrows move; a pointer drag calls `onDragStart` (long-press 350 ms on touch); 44 px rows under coarse pointers; a picker list (D9 exemption), not a DataTable. Core: `STORAGE_KEY`, `PREFS_VERSION = 1`, `MAX_RECENTS = 12`, `MAX_FAVS = 200`, `CATEGORY_ORDER`, `CATEGORY_LABELS`, `SOURCE_ORDER = [project, custom, builtin, extension, preset, catalog]`, `categoryOf`, `categoryLabel`, `categoryColor`, `kindLabel`, `presetAsTemplate`, `dedupeCatalog` (catalog twins with the same manufacturer + model collapse into one entry with `aliases`), `normalizeEntries(libraryResponse, presets)`, `compareEntries`, `entryFields`, `scoreEntry` / `searchEntries(entries, q, opts)` (exact 100 > prefix 80 > token 60 > substring 40 > edit distance 1 on tokens ≥ 4 chars 25, over name, manufacturer, model, part number, kind label and category; ties by source then name), `groupByCategory`, `readPrefs` / `isFav` / `toggleFav` / `pushRecent`, `entriesFor`, `nextRow`, and `deviceFromTemplate(doc, template, {room, name, vocab})` → `{ops: [put device], id}` mirroring `library.instantiate` (slug id deduped, ports expanded like `presets-core.presetPorts`, `template` kept; it never sets `rack`).
- **`js/rack-export-core.js`** (pure) + **`js/rack-export.js`** + `css/rack-export.css` (prefix `rx-`): `openRackExport(ctx, {racks, face})` opens a dialog (racks, face front / rear / both, format SVG / PNG 2× / Print-PDF, legend, annotation field, live preview; full screen at sm) and resolves with `{format, filename, racks, face}` of the export made, or null when cancelled. Device images (`imageRequests`) are fetched as data URLs so the PNG canvas is not tainted. Core: `STORAGE_KEY`, `FACE_CHOICES`, `FORMATS`, `DEFAULT_PREFS = {v: 1, face: 'front', format: 'svg', legend: true, annotate: ''}`, `readPrefs`, `exportFilename(project, rackIds, face, ext)` → `<project>-<rack|racks>-<face>.<ext>`, `pngScale(width, height, want)` (kept under Safari's canvas limits), `templateIds`, `imageRequests`, `legendEntries`, `buildRackSvg(doc, rackIds, {face, annotate, legend, images, info, vocab, title})` → a standalone, escaped SVG string (racks left to right by `racksByRow`, titles, U labels, blocks, items, shelf children, legend of categories/disciplines, footer with project and date).
- **`js/rack-elevation.js`** + `css/rack.css` (prefix `rk-`): `createElevation(el, ctx, opts)` — faces, blocks, accessories and shelf cells, images and the annotation column, the ghost, drags (within and between racks, to and from a device list, external drops), keys, the block menu, selection and cable highlight, fitWidth and print (§6.7.1). It also exports `roomRacks`, `deviceById`, `disciplineOf`, `discColor` and `modelLine`, which `rack.js` imports; `rack.js` re-exports `createElevation`.
- **`js/rack.js`** + `css/rack-toolbar.css` (prefix `rkt-`): the racks landing (§6.7.2). **`js/page-rack.js`** + `css/page-rack.css` (prefix `rp-`): the rack page (§6.7.3).

Harnesses: `dev/rack.html` (`?walk=1` runs `walkRack` from `dev/plans/harness.js`), `dev/rack-palette.html` (`?api=0` offline presets, `?fail=1` API failure, `?many=N`), `dev/rack-export.html` + `rack-export-harness.js`. Tests: `tests/js/rack-core-items.test.mjs`, `rack-contract.test.mjs`, `rack-display-core.test.mjs`, `rack-palette-core.test.mjs`, `rack-export-core.test.mjs`, `entity-core.test.mjs`; `tests/test_ui_rk.py`, `test_ui_rk_elev.py` (elevation), `test_ui_rk_landing.py` (landing), `test_ui_rk_page.py` (rack page), `test_ui_rk_regress.py` (regressions across the app), `test_ui_rack_palette.py`, `test_ui_rack_export.py`, `test_rack_routes.py`.

#### 6.13.12 LED wall — `js/ledwall.js` + `js/ledwall-core.js` (FR-LIB-10)

- **`js/ledwall-core.js`** (pure): `MAX_SIDE = 200`, `MAX_PANEL_PX = 4096`, `MAX_CANVAS_PX = 65535` (mirroring `fathom/ledwall.py`), `MAX_PNG_SIDE = 16384`, `MAX_PNG_PIXELS = 16777216` (`pngAllowed` needs both); `PANEL_FIELDS` / `WALL_FIELDS` (`{key, label, type: text|int|num, required, min, max, group}`); `readField(field, raw)` → `{value, error}`; `wallForm(wall)` (form strings) and `readWall(form)` → `{wall | null, errors: {key: message}}` (blank optional specs are left out, never filled in); `wallSummary(wall)` (panels, px_w / px_h, pixels, `aspect` reduced like `16:9`, `ratio`, width / height mm, pitch x / y mm, area m², max / typical power and weight × panels, `canvas: {width, height, x, y, over_x, over_y, fits}` or null; an unknown input gives null); `summaryRows(wall, units)` (`metric` m, `imperial` ft / in; unknown → *not entered*); `columnLetters(n)` / `panelLabel(col, row)` (A1 = top-left, columns A…Z, AA…); `panelCells(wall)` (pixel rectangle per panel, offset by the canvas x / y); `mapSize(wall)` (the canvas, grown to hold the wall), `pngAllowed(wall)`; `pixelMapSvg(wall, {title})` (one SVG unit = one output pixel: coloured panels labelled with name and pixel origin, wall diagonals and centre circle, dashed canvas edge, escaped caption); `mapFilename(device, ext)` → `<id>-pixel-map.<ext>`; `panelKey(panel)` and `projectPanels(doc)` (distinct panel specs used by walls in the doc, with the devices using them); `wallTemplate(name, wall)` (template for `addDeviceFromTemplateOps`: kind `display`, `count`, `led_wall`, `ports: []`; `addDeviceFromTemplateOps` copies `led_wall` and, only for such a template, its `count`); `wallOps(device, wall)` → one `put` that also sets `count`, `manufacturer`, `model`; `countMismatch(device)`.
- **`js/ledwall.js`** + `css/ledwall.css` (prefix `lw-`): `mountWallForm(el, {doc, units, wall, name, showName, readOnly, onChange})` → `{root, result() → {name, wall} | null, focus, destroy}` (panel picker when the project has walls, panel / wall / optional canvas sections, inline errors after a field is touched or on submit, live preview SVG and stats; two columns, one below 700 px and in the device tab below 1100 px); `mountWallEditor(el, ctx, device, {readOnly, commit, toast})` (the device page tab: Save wall — enabled after an edit or when the count mismatches — and Pixel map SVG / PNG of the saved wall); `exportPixelMap(device, 'svg' | 'png')`. The Add gear dialog (`app.js` `makePickTemplate`) shows the **LED wall** tab unless `pickTemplate({ledWall: false})` (suggestion controls, which re-template existing devices) or a `kind` other than `display` is asked for; `fathom.addgear.tab` may hold `ledwall`. The device page re-renders the tab only when the stored wall changes, so unsaved edits survive other doc events.

Tests: `tests/js/ledwall-core.test.mjs`, `tests/test_ledwall.py` (validation, BOM quantities, persistence), `tests/test_ui_ledwall.py` (create, edit, export and panel reuse at d and m; count-mismatch repair; BOM).

#### 6.13.13 Look up a new model — `js/model-lookup.js` + `js/model-lookup-core.js` (FR-LIB-11)

- **`js/model-lookup-core.js`** (pure): `AI_LABEL` (`AI-suggested, verify`), `TAG`, `PORT_DIRS`, `LIMITS` (mirroring `fathom/model_lookup.py`); `slugId(manufacturer, model)`; `destinationText(dest)`; `unavailableText(status)`; `askErrors(form)`, `lookupBody(form, {force, plainText})`, `askKey(form)`; `formFromDraft(res)` (form strings) and `templateFromForm(form)` (blank optionals left out, `ai-suggested` first in `tags`; fixture `tests/fixtures/model_lookup_contract.json`); `formErrors(form, {kinds, media, categories})` → `{key: message}` mirroring `validate_template` (keys `id`, `manufacturer`, `model`, `kind`, `category`, `ru`, `depth_mm`, `weight_kg`, `power_w`, `dmx_footprint`, `source_url`, `ports`, `port-<i>-group|dir|medium|count|channels`); `blankPort()`, `portsSummary(ports)`, `confidenceText(confidence, recognised)`; `shelfFieldsFromTemplate(form, template)` (template, names and kind; category only when empty; specs merged when the categories match, the user's non-empty values win).
- **`js/model-lookup.js`** + `css/model-lookup.css` (prefix `ml-`; `.ml-entry` and `.pick-ai` in the picker): `openModelLookup(ctx, {manufacturer, model, query, status})` → Promise of the saved or chosen template, or null. An `openWizard` (`data-wizard=model-lookup`): **Model** (`.ml-dest` destination, `#ml-manufacturer`, `#ml-model`, `#ml-note`; without a language model `.ml-unavailable[data-reason]` and Next stays disabled), **Look up** (sends on entering the step when the typed strings changed; `.ml-asking`, `.ml-exists` with `.ml-use[data-template]` and `#ml-ask-anyway`, `.ml-error` with `#ml-retry`, `.ml-ok`), **Check** (`.ml-ai` banner and confidence chip, `.ml-warnings`, fieldsets for the model and id, the category's typed specs `#ml-specs`, size and power, port group cards `.ml-port` with `#ml-add-port` / `.ml-port-del`, part number, datasheet link, notes), Review, Save. One column below 700 px; 44 px targets under `(pointer: coarse)`. Entry points: the shelf item form's `#shf-f-lookup` (fills the form through `shelfFieldsFromTemplate`) and the picker's `#pick-lookup` (`makePickTemplate`; `pickTemplate({lookup: false})` hides it), whose saved template returns to the caller as if picked. The port card list is an editor grid (D9).

Tests: `tests/js/model-lookup-core.test.mjs`, `tests/test_model_lookup.py`, `tests/test_ui_model_lookup.py` (not configured; phone shelf flow; picker with an existing model).

### 6.14 Client storage keys (D8)

All UI state keys start with `fathom.ui.`; every read tolerates missing, full or throwing storage and corrupt JSON.

| Key | Storage | Scope | Stores |
| --- | --- | --- | --- |
| `fathom.ui.nav` | session | tab | `{<project>: {<section>: '#/…'}}` last hash per section (nav memory, FR-UX-09) |
| `fathom.ui.recent.<project>` | local | project | `{device, room, rack, page: [{id, t}]}`, newest first, 8 each (search recents, home) |
| `fathom.ui.table.<scope>.<key>` (`fathom.ui.table.<key>` without a scope) | local | table | `{v: 1, sort, filters, pageSize, hidden, density, extra}` |
| `fathom.ui.explorer.<key>` | local | explorer | `{w: width px, c: collapsed}` |
| `fathom.ui.inspector` | local | browser | `{v: 1, open: {<kind>: {<section>: bool}}}` — only sections the user toggled |
| `fathom.ui.notices.<project>` | session | tab, project | bell notices (max 50) |
| `fathom.ui.seen.<project>` | local | project | ISO time of the newest open problem report already announced |
| `fathom.ui.form.<key>` | local | form | remembered wizard input, e.g. `bulk-devices`, `bulk-cables` column mappings |
| `fathom.ui.rack.display` | local | browser | rack block display mode `label` \| `image` \| `both`, a plain string (`rack-display-core.STORAGE.display`; the racks landing and the rack page elevation) |
| `fathom.ui.rack.annotate` | local | browser | rack annotation field, `''` = none (`STORAGE.annotate`; landing and rack page) |
| `fathom.ui.rack.face` | local | browser | rack face `front` \| `rear` \| `both` (`STORAGE.face`; the landing only, since the rack page takes its face from the URL) |
| `fathom.ui.rack.palette` | local | browser | `{v: 1, favs: [ids ≤ 200], recents: [ids ≤ 12]}` library palette favourites and recents |
| `fathom.ui.rack.export` | local | browser | `{v: 1, face, format, legend, annotate}` last rack export choices |
| `fathom.ui.theme` | local | browser | `dark` \| `light` \| `system` (FR-UX-15); unset = dark; `?theme=` overrides a load without writing it |
| `fathom.ui.assets.recent-people` | local | browser | `[{id, name}]`, the last six borrowers picked in the `/assets` check-out dialog, newest first (FR-AIM-30) |
| `fathom.ui.assets.labels` | local | browser | `{preset, format, code128, extra}` last choices in the `/assets` labels dialog (FR-AIM-90) |
| `fathom.ui.tour` | local | browser | `{done: true, at: <ms>, reason}` once the first-run tour has been completed or dismissed (FR-UX-16); unset = run it after the first project load |
| `fathom.ui.patch.wires` | local | browser | `curves` \| `angles` — patch canvas wire style (`#pv-angles` *Right-angle wires*); the SVG export takes `?wires=angles` |
| `fathom.ui.patchtable.sort` | local | browser | patch table Blocks order `map` \| `name` \| `category` \| `patched` |
| `fathom.ui.plan.runs` | local | browser | `'1'` \| `'0'` — the floor plan *Runs* layer toggle (§6.7, P5B); unset = on |
| `fathom.ui.plan.annotations` | local | browser | `'1'` \| `'0'` — the floor plan *Annotations* toggle under *Layers* (§6.7, FR-PLAN-18); unset = on |

**Purge (FR-ACC-05, `js/cache-core.js`):** after every project list the app removes the `fathom.ui.recent.`, `fathom.ui.notices.` and `fathom.ui.seen.` keys and the `fathom-pages-*` cache entries (`p/<n>`, `api/v2/projects/<n>`, `api/projects/<n>`, `builds/<n>`; `s/<token>` whenever any project goes) of projects that are no longer listed; *Log out* removes those keys for every project, `fathom.ui.nav`, and every cached data entry except the app shell and `static/`. Layout preferences (table, theme, rack, …) stay.

Deliberately **not** persisted: DataTable search text (`q`) and page (`pg`) — URL only; the selection, drawer and section (`sel`, `sec`, `drawer`) — URL only; search palette text and category; the scene preview (`scene`, §6.15) — URL only. Older keys outside the prefix stay as they were: `fathom.pending.<project>` (local, unsent ops, §6.3), `fathom.sop.tasks.*` and `fathom.sop.done.*` (session, SOP task ticks), `fathom.sop.draft.*` (local, SOP editor drafts), `fathom.addgear.tab` (local, add-gear dialog tab), `fathom:login-bounces` (session, login redirect loop guard).

### 6.15 Scene bar (`js/scenes.js`, FR-SCN)

A slim bar (`#app-scenes`, 36 px; 44 px under `(pointer: coarse)`) under the sub-nav on the views `patch`, `table`, `map`, `plan`, `racks`, `rooms` (`SCENE_VIEWS`, exported by `scenes.js` and mirrored in `app.js`). It talks to the scene routes (`…/projects/<n>/scenes…`, server unit in §5.6) and tolerates a server without them: a 404 on `GET …/scenes` hides the bar, a 404 on any action toasts *Scenes need a server with scene support* (`UNSUPPORTED_TEXT`), a 423 toasts *Editing is locked — this change was not made*. Stylesheet `scenes.css` (in `BOOT_CSS`); `sw.js` precaches both files.

**Pure helpers** (`model-core.js`): `activeSceneId(doc)` → `settings.scene` or `'base'`; `sceneById(doc, id)` (`'base'`/empty → the entry with `base: true`); `activeScene(doc)` → the active non-base scene or null; `sceneDiffText(summary)` (also accepts `{summary}` / `{diff}`) → the non-zero parts of `cables_added` (`+N cable(s)`), `cables_removed` (`−N cable(s)`), `cables_changed` (`N cable(s) changed`), `devices_moved` (`N device(s) moved`), `markers_changed` (`N marker(s) changed`) joined with ` · `, else *No differences*.

**API** (`api.js`): `scenes(name)`, `createScene(name, body)`, `patchScene(name, sid, body)`, `deleteScene(name, sid)`, `activateScene(name, sid)` (POST `…/scenes/<sid or 'base'>/activate`, body `{}`), `saveScene(name, sid)`, `sceneDiff(name, sid, against = 'base')`, `sceneDoc(name, sid or 'base')`.

**Exports**: `SCENE_VIEWS`, `UNSUPPORTED_TEXT`, `isBase(s)` (`id === 'base'` or `base: true`), `sceneKey(s)` (`'base'` or the id), `sceneName(s)`, `optionText(s)` (`<name> — <text or sceneDiffText(diff)>`; Base reads *Base*), `openNewSceneDialog(ctx, scenes, opts)`, `openRenameDialog(ctx, scene)`, `openPickSceneDialog(ctx, scenes, {title, ok, exclude, allowBase, text, empty})` (`select#scn-pick`; resolves the sid or null; toasts `empty` and resolves null when nothing is left to pick), `renderDiff(doc, diff)`, `openCompareDialog(ctx, scene, {canSwitch})`, `mountSceneBar(el, ctx)`.

**Bar DOM** (`el.app-scenes[role=toolbar]`, in order): `label.app-scenes-label` *Scene:* (visually hidden at sm), `select#app-scene-select` (option per scene with `value = sceneKey`, text `optionText`; Base first — the list is prefixed with `{id: 'base', name: 'Base', base: true}` when the server sends none; while previewing a scene missing from the list, an extra option for it), `span.app-scene-chip` (*Scene <name>*, tinted; shown only while a non-base scene is active and no preview is on), `span.app-scenes-status.muted` (*Switching…*, *Loading preview…*), `span.grow`, `button#app-scene-menu.icon.ghost.app-scenes-more[aria-haspopup=menu]` (⋯, sticky at the right edge when the bar scrolls). Classes `app-scenes--active` (non-base scene active) and `app-scenes--preview` tint the bar. The bar is `hidden` until `GET …/scenes` has answered, when the GET failed, and when the user cannot edit scenes and there are no scenes and no preview.

`mountSceneBar` returns `{el, update(doc), refresh(), render(), openMenu(), newScene(), compare(), state(), destroy()}`; `state()` → `{scenes (null until loaded), active, supported, failed, hidden}`. It re-fetches the list (150 ms debounce) on store `doc` events with source `load`, `remote` or `pending` or that touch `settings` or `scenes/…`, re-renders on `mode` events and on `preview`-sourced doc events. Editing ability is `ctx.sceneEditor` (fallback `ctx.role !== 'viewer'`); the preview is `ctx.preview`; the shell supplies `ctx.previewScene(sid, name)`, `ctx.exitPreview()` and `ctx.reload()`.

**Select**: changing it while previewing previews the chosen scene (or exits the preview when it is the active scene); for an editor it posts `activate` (toast *Switched to <name> (<diff text>)*, then `ctx.reload()` and a list refresh); for a viewer it previews. **⋯ menu** (`.app-menu.app-scenes-menu[role=menu]`, same keyboard and outside-pointerdown rules as the shell's menus): editors get *New scene from current…* (`#app-scene-new`), and while a non-base scene is active *Save current state into <name>* (`#app-scene-save`), *Rename…* (`#app-scene-rename`), *Delete scene…* (`#app-scene-delete`, danger), then a separator; everyone gets *Compare with base…* (`#app-scene-compare`) and *Preview without switching…* (`#app-scene-preview`), both disabled without scenes. While previewing the menu is *Compare with base…* (non-base preview), *Switch to <name>* (`#app-scene-switch`, editors, when the previewed scene is not the active one) and *Exit preview* (`#app-scene-exit`). Every mutation toasts, then reloads the doc (`ctx.reload()`, except save and rename, which only refresh the list) and refreshes the list.

**Dialogs** (via `ctx.openDialog`; bottom sheets at sm): *New scene* — `#scn-name` (required; empty → toast *Give the scene a name*), `#scn-note`, `#scn-from` (*Current state* | *Copy of <scene>*), `#scn-activate` (*Switch to it now*, checked by default); Enter submits; resolves `{name, note, activate[, copy_from]}` and posts it as the create body. *Rename scene* — name and note → `PATCH`. *Delete scene* — `ctx.confirm` (danger, *Delete scene*). *Compare <name> with Base* (`wide`): loads `sceneDiff(sid, 'base')` into `.scn-compare` → `renderDiff`: `p.scn-diff-text` (the diff text), then `.scn-cols` of two `.scn-col` (stacked at sm) — left: `.scn-sec` *Cables added (n)* / *Cables removed (n)* / *Cables changed (n)* / bundles; right: *Devices moved (n)* / *Markers added/removed/moved (n)*; rows `li.scn-row.add|del|chg` with `span.scn-tag` and `span.scn-ends` (`<device> : <port> → <device> : <port>`, device ids resolved to names from the current doc) and `.scn-extra` for field changes; the empty side reads *Same patch as Base.* / *Same gear placement as Base.*; a failed load shows `.scn-error[role=alert]`. Buttons: *Switch to <name>* (editors, when not active) and *Close*. *Compare with base…* acts on the current scene when it is not Base, else opens the picker (*Compare with Base*, base excluded); *Preview without switching…* always opens the picker (current scene excluded).

**Preview** (shell-owned, §6.4): `#app-preview[role=status]` after `#app-lock` shows *Previewing scene <name> — read-only* with *Switch to this scene* (`#app-preview-switch`, editors) and *Exit preview* (`#app-preview-exit`); the store is read-only, views get `ctx.role = 'viewer'`, `#app-save` reads *Preview · r<rev>*, the route carries `?scene=<sid>` (deep-linkable; not persisted, §6.14); a server-sourced doc event or a route outside `SCENE_VIEWS` ends it.


### 6.16 User starters (`fathom/starters.py`, `js/page-room.js`, FR-ROOM-11)

**Store.** `FATHOM_DATA/starters/<id>/starter.json` + `project.json`; ids `user-<slug(label)>` (`is_user_id`, `^user-[a-z0-9][a-z0-9-]{0,79}$`). `starters_root()`, `get_starter(id)` (bundled descriptors gain `"source": "bundled"`, user ones come from `starter.json` with `"source": "user"`), `load_starter_doc(id)` (user ids read `starters/<id>/project.json`; unknown / corrupt → `StarterError(…, "not_found")`), `starter_entry(id)` (one list row with counts), `list_starters()` (bundled then user; broken entries skipped), `room_to_starter_doc(doc, room_id, blurb="") -> (doc, info)` (the extraction described in FR-ROOM-11; `info = {"room", "name", "devices", "cables", "racks", "pages", "networks", "dropped_cables", "dropped_files"}`), `save_starter(doc, room_id, label, blurb="", tags=None, *, replace=False, dedupe=False, starter_id=None, author="", source_project="") -> (entry, info)` (`StarterError` codes `missing_field`, `not_found`, `bundled`, `bad_id`, `exists`; `dedupe=True` appends `-2`, `-3`…), `delete_starter(id)` (`bundled` / `not_found`), `new_project_from_starter(name, id, org="", force=False)` (behind `fathom new --template user-…`). Writes use `project._atomic_write_json` under `project.project_lock(starters_root())`, i.e. `starters/.lock`. `merge_room` and `fathom new` accept user ids transparently; `STARTER_TAGS` mirrors the dialog's chips.

**Rooms view** (`pr-` prefix, `page-room.css`). Landing: an editor-only trailing *Actions* column (`span.pr-row-actions`) with `button.pr-add-device[data-action=add-device][data-room]` (FR-ROOM-12) and `button.pr-save-starter[data-action=save-starter][data-room]` per row (`hideOnMobile`; the DataTable ignores row clicks on buttons). Room page: ⋯ menu item `[data-action=save-starter]` *Save as starter…*. Dialog *Save as starter* (`.pr-ss-dialog`; bottom sheet at sm): `#pr-ss-label` (prefilled room name, max 80), `#pr-ss-blurb` (max 500), `.pr-ss-tags` with `label.pr-ss-chip[data-tag] > input.pr-ss-tag` (pre-checked from `disciplineOf` over the room's devices, `inventory` when a device is a `container`), `.pr-ss-note`, inline `.pr-starter-error`. Primary *Save starter* posts `save-starter`; success closes the dialog, clears the module-level starter cache and toasts *Saved starter <label>* (+ *(left out: n cables to other rooms, n attached files)* when non-zero). A 409 `exists` keeps the dialog open and relabels the primary *Replace starter* (next submit sends `replace: true`; editing the label reverts it). The Add-room dialog groups cards in `.pr-starter-groups > section.pr-starter-group[data-group=bundled|user]` with `h3.pr-starter-group-title` *Bundled starters* / *Your starters* (no titles when there are no user starters); each user card (`button.pr-starter[data-source=user]`) sits in `.pr-starter-user` with, for `ctx.role === 'admin'`, `button.pr-starter-del[data-del=<id>]` (40 px; 44 px at sm / coarse) → `confirmScope` → `DELETE /api/v2/starters/<id>` → the card is removed and the selection falls back to the first card. Tests: `test_starters.py` (`RoomExtraction`, `UserStarterStore`, `UserStarterRoutes`, `UserStarterCli`), `test_ui_proom.py::RoomSaveStarterUi`.

### 6.17 Equipment shelf UI (`js/shelf.js`, `js/shelf-core.js`, `js/shelf-place.js`, `css/shelf.css`, prefix `shf-`, FR-SHELF)

**Route.** `#/<project>/<room>/shelf[/<item>]` (`VIEW_SHAPES.shelf = ['id']`), in the Devices section after Inventory. The shelf itself does not belong to the project; the project only decides where *Place* puts a device.

**View** (`shelf.js`, `mount(el, ctx)`). Header with the help line `#shf-help` (`shelf-core.STATE_HELP`: reserved while planned or spare, installed once installed, drafts never count), summary tiles `#shf-summary [data-k=items|units|installed|reserved|available|conflicts]` (the conflicts tile turns `shf-tile-warn`), then one DataTable (`key: 'shelf'`, `scope: 'org'`, ids `shf-table`, `shf-filter`, `shf-columns`, `shf-csv`, filters `shf-f-kind|location|condition|status`). Columns: name (button `.shf-name`), kind, make / model, location, condition, serial, asset tag, qty, assigned, installed, reserved, free (negative = `shf-neg`), status chip `shf-chip-free|in-use|over|double|archived` (`in-use` reads *Assigned*), placed in, vendor, cost, id; vendor, cost, id and asset tag start hidden; at sm only name, free and status. Editors get **Add item…** (`#shf-add`), **Locations…** (`#shf-locations`) and bulk **Archive** / **Restore**; everyone gets **Show archived** (`#shf-archived`).

**Assets** (FR-SHELF-09..12). Columns category, lifecycle and *Checked out to* (overdue `shf-overdue`) with filters `shf-fl-category` / `shf-fl-lifecycle`; hostname, MAC, IP, owner, warranty and PO start hidden; status chip `shf-chip-out` (*Checked out*); summary tile `data-k=checked_out` (warns when any is overdue). The add / edit form adds Category `#shf-f-category` (*From kind* for new items; a change moves the kind to the category default when it was `other` or the previous default), Lifecycle `#shf-f-lifecycle`, `#shf-f-hostname`, `#shf-f-macs` (comma separated), `#shf-f-ip`, `#shf-f-owner`, `#shf-f-po`, `#shf-f-warranty_until` and the category's type details `#shf-specs` (inputs `#shf-spec-<key>`, rendered from `categories[].fields`). The item dialog shows the assignment `#shf-assignment`, identifiers and type details, **Check out…** `#shf-checkout` (single units, editors; dialog `#shf-co-to|user|due|location|note`, a `double_booked` answer asks to check out anyway) or **Check in…** `#shf-checkin` (`#shf-ci-location|condition|note`), and a collapsed **History** `#shf-history-box` that loads `…/history` when opened (`.shf-ev[data-action]`, `shelf-core.historyLines`).

**Item dialog.** Availability text, conflict chip, `#shf-deployments` (visible placements linked to `#/<p>//devices/<id>`, each with an *Installed* / *Reserved* chip `shf-chip-installed|reserved`, drafts marked "not counted", one anonymous line for hidden units), the item fields, and **Place in this project…** (`#shf-place`, project editors), **Copy link** (`api.shelfLink(id)` = `<origin>/shelf/<id>`), **Edit…**, **Archive** / **Restore**, **Delete for good** (admin, only when nothing is placed). Opening an item writes its id into the route (replace); the route opens it on load.

**Custom fields.** The add / edit form has a key / value editor `#shf-cf-list` (rows `.shf-cf[data-key]` with `.shf-cf-key`, `.shf-cf-val`, remove `.shf-cf-del`; **Add field** `#shf-cf-add`, disabled at 32). Existing fields load sorted by key and can be renamed, changed or removed; Save sends the whole object (`shelf-core.fieldsFromRows`: keys trimmed to 40, values to 500, empty keys dropped, `{}` clears). The item dialog lists them.

**Place dialog** (`shelf-place.js`, `openPlaceDialog(ctx, item, {room}) → Promise<device id | null>`). Device name, room (incl. *Shared inventory*), units (disabled for serialized items), status `#shf-place-status` (*Reserved (planned)* default, *Reserved (spare)*, *Installed*), the help line `#shf-place-help` and a live check `#shf-place-check` (`shelf-core.placeCheck`: `ok`, `warn` with **Place anyway** `#shf-place-force`, `error`). It flushes pending ops, posts `…/shelf/place` and applies the returned device as a remote op. The success toast (12 s, `toast(msg, level, {ms})`) carries **Undo** `#shf-undo`: `unassign(ctx, device, 'remove')`, and when the device has meanwhile been wired a confirm offers `'unlink'` instead. The item dialog lists **Unassign** `.shf-unassign[data-device]` next to each placement in the current project (project editors; confirm first; `'unlink'`). Both are server revisions on that one device, not a History restore and not the client undo stack.

**Add gear tab.** `ctx.pickTemplate()` shows a third tab **Equipment shelf** (`#shf-pick-q`, `#shf-pick-list`, conflicts flagged `.sub.warn`) when the API has the shelf routes and `opts.shelf !== false`; picking an item runs the place dialog and selects the new device, and `pickTemplate` resolves `null` so callers add nothing themselves. The tab choice is remembered in `fathom.addgear.tab`.

**Asset inventory.** The header links to `/assets` (`#shf-assets`); the user menu has **Asset inventory** (`#app-menu-assets`).

**Pure helpers** (`shelf-core.js`, Node-importable, `tests/js/shelf-core.test.mjs`): `shelfStatus`, `availabilityText`, `deploymentLines`, `placedIn`, `shelfRows`, `shelfTotals`, `filterShelf`, `placeCheck`, `locationOptions`, `slugId`, `itemPayload`, `shelfHash`, `deviceHash`, `roleAtLeast`, `isSerialized`, `lifecycleOf`, `labelOf`, `assigneeOf`, `isOverdue`, `macsFromText`, `specPayload`, `specLines`, `historyLines` (`tests/js/shelf-assets-core.test.mjs`).

### 6.18 Asset inventory page (`assets.html`, `js/assets-app.js`, `js/assets-core.js`, `js/assets-stock.js`, `js/assets-scan.js`, `js/assets-io.js`, `js/assets-maint.js`, `js/assets-kits.js`, `js/assets-audit.js`, `css/assets.css`, prefix `as-`, FR-AIM-81)

**Page.** `GET /assets` serves `assets.html`, a standalone page (no project, no shell store) so inventory-only accounts (global role `none`, FR-AIM-06) can work; `/shelf/<item>` and `/` for those accounts land here. It loads `app.css` (tokens, dialog, toasts) and `datatable.css`; the theme follows `fathom.ui.theme`. Header: brand, section links `#as-nav a[data-view]`, **Projects** `#as-projects` (hidden when `dashboard.projects` is false), the user and inventory role `#as-who`, **Sign out** `#as-signout` (with login on). Without inventory `view` the page shows `#as-noaccess`. It answers `?smoke=1` like the app (`data-smoke` on `<html>`).

**Routes** (`assets-core.parseHash` / `buildHash`): `#/dashboard` (default), `#/assets[?q=&f.<col>=a|b&sort=&pg=&archived=1]`, `#/assets/<item>[/contents|/maintenance|/files|/history]` (tabs `overview`, `contents` (kits only, `assets-core.assetTabs`), `maintenance`, `files`, `history`), `#/kits`, `#/audits[/<au-id>]`, `#/stock[?low=1|t=reorder]`, `#/stock/<sk-id>`, `#/people`, `#/me`, `#/scan[/<it- or sk-id>][?code=]`, `#/catalog[?t=categories|departments|vendors|manufacturers]`. Table state is written back with `history.replaceState` (no new history entry).

**Dashboard.** Tiles `#as-tiles a.as-tile[data-k]` from `assets-core.tiles(dashboard)`: assets, checked out, overdue, in repair, damaged, missing, disposal requests, warranty ending in 90 days, low stock (to `#/stock?low=1`), not audited recently (`not_audited`), end of life in 12 months (`eol_soon`); each links to the asset or stock list with its filter, and a non-zero warning tile has class `warn`. **New asset** `#as-new` with `edit`. The overdue list is a DataTable `#as-overdue`.

**Asset list.** One remote DataTable `#as-table` (§6.13.4 `remote`) over `GET /api/v2/shelf/items` (`assets-core.itemsQuery` maps the state: column keys to `SORTS`, filters in `FILTERS` joined with `|`). Columns tag, name (link), category, manufacturer, model, serial (hidden), location, status chip `.as-chip` (`statusOf`: out / overdue / disposal requested / lifecycle), condition, department (hidden), warranty, updated, and cost (hidden; only with `financial`). Filters category, location, status (`statusOptions`), condition, department list their choices from the catalog and dashboard. **Archived too** `#as-archived`. With `edit`: row selection and bulk **Move to…** (`#as-move-loc`, `POST /items/batch`), **Print labels** and **Archive**.

**Asset page** `#as-asset[data-item]`: header photo `#as-photo` (when the item has `photo`; links to Files), tag, name, status `#as-status`; actions by `assets-core.itemActions(item, caps)`: **Check out** `#as-checkout` (dialog `#as-co-dlg`: **Me** `#as-co-me` when the login is linked and recent borrowers `#as-co-recent [data-person]` (`fathom.ui.assets.recent-people`), to `#as-co-to` with a people datalist (a matching name sends `person`, anything else `to`), due `#as-co-due` defaulting to `settings.checkout_days` (clear it for none), note; a double-booking 409 asks before `force`; hidden while in repair or on order), **Check in** `#as-checkin` (`#as-ci-dlg`: **Came back damaged** `#as-ci-damaged` → `damaged: true` with the note required, location, condition, note), **Edit** `#as-edit`, **Report damage** `#as-damage`, **Request disposal** `#as-dispose` (method from `disposal_method`, reason), **Decide disposal** `#as-decide` (`manage`: approve / reject with a note), **Duplicate** `#as-clone`, **Archive** / **Restore**, **Print label** `#as-label`, **Copy link** (`/shelf/<item>`). Overview cards: details (`.as-dl dd[data-k]`), dates and money (financial values only when the API sent them), the check-out, the disposal, specifications labelled from the category fields, and project placements (hidden ones counted). History is a DataTable `#as-history` of `assets-core.eventLine` rows. **Report damage** also takes optional photos `#as-dmg-photo`, uploaded as `damage` after the report.

**Files** (FR-AIM-15): a DataTable `#as-files` (`tr[data-att]`: name with a thumbnail for images, linking to the download; type; size; added; by; **Use as photo** `[data-act=photo]` and **Delete** `[data-act=delete]` → `#as-file-del-dlg` with `edit`). Upload: type select `#as-file-kind` (`assets-core.uploadKinds(caps, entity)`: a volunteer gets only Damage photo; invoices and receipts need `financial`; "Detect type" sends none) and **Upload** `#as-file-upload` over the hidden `#as-file-input`. An asset made from a library model also lists **Model documents** `#as-models-files` (same controls, prefix `as-models-file`). An existing person's dialog lists their files `#as-people-files`.

**Maintenance** (FR-AIM-46, 50, 52, `js/assets-maint.js`): the tab's card `#as-mt-summary` shows `assets-core.maintenanceSummary` in `#as-mt-totals` (count, days down, cost with `financial`), the last repair, inspection and lamp change, and the lamp hours with a link `#as-mt-lamp` to the linked lamp stock item; an open damage report shows in `#as-mt-damage` with **Log repair** `#as-mt-repair`. The records are a DataTable `#as-maint` (`tr[data-mt]`: date, type, what was done with an *edited* chip after a correction, by, downtime, cost and vendor with `financial`, **Edit** `[data-act=edit]` and **Void** `[data-act=void]` with `edit`). **Log maintenance** `#as-mt-new` and Edit open `#as-mt-dlg` (`#as-mt-date`, `#as-mt-type`, `#as-mt-desc`, `#as-mt-who`, `#as-mt-down`, with `financial` `#as-mt-cost`, `#as-mt-vendor`); for a new lamp change `#as-mt-lampbox` offers **Take a lamp from stock** `#as-mt-issue` from `#as-mt-lamp-loc` and **Reset lamp hours to 0** `#as-mt-reset`; for an asset in repair or damaged **Back in service** `#as-mt-back` (checked for a repair). `assets-core.maintenanceBody` builds the body (a correction sends `supersedes` and only the changed keys). **Void** asks for a reason in `#as-mt-void-dlg` (`#as-mt-void-reason`). The asset header shows **Log repair** `#as-log-repair` (`itemActions(…).repair`: `edit`, the asset in repair or damaged), which opens the dialog as a repair prefilled with the damage note.

**Kits** (FR-AIM-20..23, `js/assets-kits.js`): the nav view **Kits** `#/kits` is a DataTable `#as-kits` (`tr[data-item]`: tag, name linking to the Contents tab, items, stock lines, status: *Out: <to>*, *n missing*, *Ready* or *Not ready*, due, location). A kit's **Contents** tab shows `#as-kit-sum` (counts and what is not ready) and two DataTables, `#as-kit-assets` (`tr[data-item]`, status chip: *Out with the kit*, *Ready* or the reason) and `#as-kit-stock` (`tr[data-stock]`: SKU, description, quantity in the kit, on the shelf); with `edit` while the kit is in, `#as-kit-code` (tag or scan, Enter or **Add item** `#as-kit-add`, through `GET /api/v2/shelf/resolve`), `#as-kit-sku` + `#as-kit-qty` + **Add stock** `#as-kit-add-stock`, and **Remove** `[data-act=remove]` per row. Checking out a kit that is not ready shows `#as-co-kit` in `#as-co-dlg` (`assets-core.kitBlockedText`); the next **Check out** sends `leave_behind`. **Check in** on a kit (asset page or scan card) opens the return checklist `#as-kit-ret-dlg`: `#as-kit-scan` ticks the scanned child (Enter), **Everything is back** `#as-kit-all`, rows `.as-kit-row[data-item]` (`[data-f=back]`, `[data-f=damaged]` with a note `[data-f=note]`), stock rows `.as-kit-srow[data-stock]` (`[data-f=returned]`, the expected quantity by default), **Mark items that are not back as Missing** `#as-kit-mark` (on), **Refill short stock from** `#as-kit-restock`, and a live count `#as-kit-count` (`kitReturnSummary`); `kitReturnBody` builds the body. A child's header shows `#as-kit-of` (*Part of kit …*, *out with the kit*) and, while the kit is out, no Check in or Check out (`itemActions`); the scan card shows `#as-qa-kit`.

**Audits** (FR-AIM-60..63, `js/assets-audit.js`): `#/audits` lists sessions in a DataTable `#as-audits` (`tr[data-audit]`: location, state chip, progress `assets-core.auditProgress`, started, by, closed); with `edit`, **Start an audit** `#as-au-new` (`#as-au-loc`, `#as-au-children` on, `#as-au-start`; an `audit_open` refusal opens the open one). `#/audits/<au-id>` shows the state `#as-au-state` and the progress line `#as-au-progress`; while open and with `edit`, the scan box `#as-au-scan` (Enter or **Record** `#as-au-go`; **Use the camera** `#as-au-camera` where the browser has `BarcodeDetector`, shared with the Scan view through `assets-scan.cameraReader`, which ignores the same code for 2 s) and the last result `#as-au-last[data-result]` (`AUDIT_RESULTS`). DataTables `#as-au-expected` (`tr[data-item][data-status]`) and `#as-au-unexpected`, and `#as-au-unknown` for codes that matched no asset. **Complete audit** `#as-au-complete` opens `#as-au-done-dlg` with **Move the n unexpected assets here** `#as-au-move` (on) and **Mark the n not found as Missing** `#as-au-missing` (off); `assets-core.auditCompleteBody` builds the body. **Cancel audit** `#as-au-cancel` confirms first. Catalog › Settings has **Audit every (days)** `#as-set-audit`.

**Contracts and licences** (FR-AIM-70..72, `js/assets-contracts.js`): `#/contracts[?kind=licenses][&within=30|60|90|expired|archived]` has tabs **Contracts** / **Licences** (`.as-tab[data-tab]`) and a DataTable `#as-ct-table` (`tr[data-rec][data-status]`: name, kind or product and seats (`n of m`, a warning chip when over), provider or vendor, end, time left, status chip `assets-core.CONTRACT_STATUS`, asset count, cost hidden and only with `financial`) whose toolbar holds the filter `#as-ct-within` (`assets-core.CONTRACT_FILTERS` → `contractsQuery`); with `edit`, **New contract** / **New licence** `#as-ct-new`. `#/contracts/<ct-|li- id>` shows `#as-ct-state` (status, time left), **Details** `#as-ct-details` (a licence key behind **Show** `#as-ct-key-show`), **Covered assets** (add by tag or scan `#as-ct-code` + `#as-ct-add` with `edit`; DataTable `#as-ct-assets-table` with **Remove**), **Documents** (the files panel, prefix `as-contracts-file` / `as-licenses-file`) and **History** `#as-ct-history`; **Edit** `#as-ct-edit` and **Archive** / **Restore** `#as-ct-archive`. The form `#as-ct-dlg` (inputs `#as-ct-f-<key>`) is checked by `assets-core.contractBody`, which sends only changed fields on edit. An asset's Overview adds **Coverage** `#as-coverage` (`assets-core.coverageRows`) when anything names it. Dashboard tiles `contracts_expiring` and `licenses_expiring` open the 90-day lists.

**Locations and racks** (FR-AIM-11..13, `js/assets-locations.js`): `#/locations` is a DataTable `#as-loc-table` (`tr[data-loc][data-kind]`) in tree order (`assets-core.locationTree`; names indented by depth, kind, rack height, an **Assets** link to the filtered list); with `edit`, **New location** `#as-loc-new`. The form `#as-loc-dlg` (`#as-loc-f-name`, `-parent`, `-kind`, `-notes`; for racks `#as-loc-f-rackbox` with `-u_height`, `-numbering`, `-project`, `-rack`) builds the whole new list with `assets-core.locationEdit` (ids from `locationId`; a location cannot move inside itself) and saves it with `PUT /api/v2/shelf/locations`. `#/locations/<id>` shows **Details** `#as-loc-details`, **Assets here** `#as-loc-assets`, **Edit** `#as-loc-edit` and **Delete** `#as-loc-delete` (refused while locations sit inside it). A rack adds the elevation: `#as-rack-front` and `#as-rack-rear` (rows from `assets-core.elevationRows`, top first, labels by `rackLabel` under the numbering; placed units `.as-rack-unit[data-item][data-u]` linking to the asset with **Unrack** `[data-act=unrack]`; with `edit`, free units `button.as-rack-free[data-u][data-face]`, otherwise `.as-rack-empty`; faces side by side, stacked below 700 px, 44 px rows under coarse pointers) and the DataTable `#as-rack-unplaced` with **Place**. Placing opens `#as-rk-dlg` (asset `#as-rk-item`, a tag from elsewhere `#as-rk-code`, face `#as-rk-face`, position `#as-rk-u` listing every lowest unit where it fits by `rackFit`). An asset page's **Move** `#as-move` opens `#as-move-dlg` (`#as-move-loc`; at a rack `#as-move-rack` with `#as-move-face` and `#as-move-u`, *Not placed* allowed); the Overview shows **Rack position** (`dd[data-k=rack_u]`, e.g. *U3, front*).

**Email** (FR-AIM-110..113, `js/assets-notify.js`, `js/notify-core.js` (pure), `js/notify-prefs.js`, `nt-` in `app.css`): Catalog › Settings adds **Notifications** (`#as-set-hour`, `#as-set-damage-to`, `#as-set-reminders`; `assets-core.settingsPatch`) and, with `configure`, the **Email** card `#as-email` (relay status `#as-email-status`, test address `#as-email-to`, **Send test email** `#as-email-test`, **Preview digest** `#as-email-preview` → `#as-email-preview-dlg`, **Send digest now** `#as-email-run`, DataTable `#as-email-outbox` (`tr[data-kind]`, rows by `notify-core.outboxRows`)). The preferences form `#nt-form` (`#nt-email`, checkboxes `#nt-<key>` disabled where the role does not allow them, `#nt-off` when email is off; body from `notify-core.notifyPatch`) opens from **Notifications** in the project app's account menu (`#app-menu-notify`) and from My items (`#as-mine-notify` → `#as-nt-dlg`) when login is on.

**Asset form** (`#as-new-dlg`, `#as-edit-dlg`, inputs `#as-f-<key>`): `assets-core.FORM_FIELDS`, financial fields only with `financial`; `formPatch` sends only changed values (`null` clears) and refuses an empty name or a non-number. Lifecycle **Disposed** is offered only with `manage`. New asset also takes **How many units** (`> 1` uses `POST /items/bulk`). **From a model** `#as-f-template` (datalist `#as-f-template-list` of `GET /api/v2/library?source=all` through `assets-core.modelChoices`; disabled when the library cannot load) sends `template`, so the server fills manufacturer, model, category and specs; choosing one fills an empty name.

**My items** (`#/me`, FR-AIM-33): a DataTable `#as-mine` (`tr[data-item]`, overdue rows `.as-late` first with an overdue chip) of `GET /api/v2/shelf/me` with **Check in** `[data-act=checkin]` (`circulate`) opening the check-in dialog; `#as-mine-unlinked` explains when the login has no person record.

**Stock** (FR-AIM-40..45, `js/assets-stock.js`): a client-side DataTable `#as-stock` (`tr[data-stock]`: SKU link, description, category, on hand with unit, reorder point, status chip Low / OK, usual location) with **Low only** `#as-stock-low`, bulk **Print bin labels** (`edit`) (`?low=1`), **Archived too** `#as-stock-archived`, **New stock item** `#as-new-stock` (`edit`) and **Reorder report** `#as-reorder` (`financial`; DataTable `#as-reorder-table`). A stock item `#as-stock-item[data-stock]`: on hand `#as-stk-onhand` (with "low"), **Receive / Issue / Transfer / Count / adjust / Write off** `#as-stk-<type>` (`edit`, dialog `#as-tx-dlg` with `#as-tx-qty`, `#as-tx-from`, `#as-tx-to`, `#as-tx-loc`, `#as-tx-counted`, `#as-tx-delta`, `#as-tx-who` (people datalist; a matching name sends the person id), `#as-tx-po`, `#as-tx-cost` (`financial`), `#as-tx-reason`), **Edit** `#as-stk-edit` (`#as-stock-dlg`, inputs `#as-s-<key>`), **Archive** / **Restore** `#as-stk-archive`, **Print label** `#as-stk-label`; on hand by location `#as-levels` (`dd[data-k=<location>]`), details, and the ledger DataTable `#as-ledger` (`tr[data-tx]`, `assets-core.txLine`) with **Reverse** `[data-act=reverse]` → `#as-rev-dlg`. Per-location reorder rules are set through the API.

**Scan and labels** (FR-AIM-90, 91, `js/assets-scan.js`). `#/scan`: input `#as-scan-input` (focused; Enter or **Find** `#as-scan-go` resolves it through `assets-core.codeFromScan`, so a scanned label URL works), **Use the camera** `#as-scan-camera` only where `BarcodeDetector` and `getUserMedia` exist (video `#as-scan-video`), message `#as-scan-msg` (misses, and `?code=` from an unmatched `/t/` link), and a hint to use the phone's Camera app otherwise. `#/scan/<it-id>`: card `#as-qa[data-item]` (photo, tag, name, status `#as-qa-status`, borrower and location) with big buttons from `assets-core.quickActions`: **Check out** `#as-qa-checkout` opens `#as-qa-people` (**To me** `#as-qa-me`, recent borrowers `[data-person]`, which check out at once with the default due date, and **Someone else…** `#as-qa-other` for the full dialog), **Check in** `#as-qa-checkin` (at once), **Check in damaged…** `#as-qa-checkin-damaged`, **Report damage** `#as-qa-damage`; then **Scan another** `#as-scan-next` and **Open the asset** `#as-qa-open`. `#/scan/<sk-id>`: card `#as-qa[data-stock]` with on hand and a link to the stock page. The labels dialog `#as-lbl-dlg`: label stock `#as-lbl-preset`, format `#as-lbl-format`, extra line `#as-lbl-extra`, skip positions `#as-lbl-skip` (sheets, PDF only), Code 128 `#as-lbl-code128`; **Download** `[data-act=labels]` opens `assets-core.labelsUrl` and saves the choices in `fathom.ui.assets.labels`. Buttons are at least 48 px tall.

**Import and export** (FR-AIM-82, 83, `js/assets-io.js`). `#/import` (nav **Import** only with `edit`): file input `#as-imp-file` (message `#as-imp-msg`) uploads through inspect; `#as-imp-setup` has what the rows are `#as-imp-entity` (Library models only when the dashboard's `library_edit` is true), sheet `#as-imp-sheet` (more than one sheet), mode `#as-imp-mode`, date order `#as-imp-dates` and the mapping grid `#as-imp-map` (a row per column: header, samples, `select[data-col]` with Skip and the entity's fields, preset from the suggestion; `assets-core.importMapping` keeps the first column per field). **Preview** `#as-imp-preview` fills `#as-imp-counts` (`importSummary`) and the DataTable `#as-imp-rows` (Row, Result, Item, Details from `importDetail`; `tr[data-row]`); **Import N rows** `#as-imp-apply` is enabled only after a preview with new or changed rows, and any change of settings disables it again; the result `#as-imp-done` links the problem rows `#as-imp-errors`. **Export** buttons `#as-export-assets` (the list's search, filters and archived scope through `itemsQuery`), `#as-export-stock` and `#as-export-people` open `#as-exp-dlg` (format `#as-exp-format`, XLSX by default) and download `assets-core.exportUrl`. History lines of imported events say *imported*.

**People** (`#as-people`, add `#as-add-person` with `circulate`, edit / archive with `edit` in `#as-person-dlg`; *Login* `#as-p-user` with `edit` sets `username`) and **Catalog** (`#as-categories`, `tr[data-cat]`; departments, vendors, manufacturers `#as-records` with **Add** `#as-add-record` for `edit`). With `configure`, **Add category** `#as-add-cat` and a row click open `#as-cat-dlg`: name `#as-cat-label`, parent `#as-cat-parent` (fixed once created), tracking `#as-cat-tracking` (inherit, asset, stock), tag prefix `#as-cat-prefix` (top level only), fields `#as-cat-fields` (rows `.as-cat-field[data-key]` with `[data-f=label|type|options|unit|retired]`; a saved field's key and type are fixed and it can only be retired; **Add field** `#as-cat-addf`). `assets-core.categoryBody` builds the `POST` / `PATCH /api/v2/shelf/categories` body (new ids and field keys from `slugKey`) and refuses a missing name, a bad prefix or a list field without options. **Catalog › Picklists** (`?t=picklists&p=<list>`, `#as-picklists`): list select `#as-pick-name` (`assets-core.PICKLIST_NAMES`), rows `#as-pick-values .as-pick-row[data-id]` with `[data-f=label]` and `[data-f=retired]` (a `system` value shows *Built in* and has no retire box), **Add value** `#as-pick-add` for extensible lists, **Save** `#as-pick-save` (`assets-core.picklistBody`: stored ids kept, new ids from the label, at least one value in use) → `PUT /api/v2/shelf/picklists/<list>`, message `#as-pick-msg`. **Catalog › Settings** (`#as-settings`): tag digits `#as-set-pad`, separator `#as-set-sep`, automatic tags `#as-set-auto`, preview `#as-set-preview` (`tagPreview`), default loan `#as-set-checkout`, overdue grace `#as-set-grace`, currency `#as-set-currency`, tracking threshold `#as-set-threshold`; **Save settings** `#as-set-save` sends only changed keys (`settingsPatch`) to `PATCH /api/v2/shelf/settings`, errors in `#as-set-msg`. Without `configure` both tabs are read-only (no add or save buttons).

**Tests.** `tests/js/assets-core.test.mjs` (routes, query mapping, tiles, status, form patch, history lines, actions, upload kinds, stock lines, scan codes, label URLs, import mapping and summaries, export URLs, remote view), `tests/test_ui_assets_maint.py` (lamp change, Log repair, correct and void, volunteer view), `tests/test_ui_assets_kits.py` (contents, leave behind, return checklist), `tests/test_ui_assets_audit.py` (start, scan, complete, phone, volunteer), `tests/test_ui_assets.py`, `tests/test_inventory_files.py`, `tests/test_stock.py`, `tests/test_asset_labels.py`, `tests/test_inventory_io.py`, `tests/test_inventory_seed.py` and the acceptance walks `tests/test_ui_aim_acceptance.py` (Phase 1) and `tests/test_ui_aim_phase2.py` (Phase 2).


### 6.19 Two-step sign-in (`js/mfa-core.js`, `js/mfa-enrol.js`, prefix `mfa-` in `css/app.css`, FR-USER-20..24)

`mfa-core.js` (pure): `normCode`, `codeKind` (`totp` / `recovery`), `codeProblem`, `groupSecret`, `recoveryText`, `sessionState(session)` (`none` / `enrol` / `on` / `off`), `statusText`, `errorText`. `mfa-enrol.js`: `enrolPanel(api, {who, intro, doneLabel, onDone})` (QR `#mfa-qr` as an SVG data URI, key `#mfa-secret`, code `#mfa-code`, **Turn on** `#mfa-confirm`, error `#mfa-error`), `recoveryView` (`#mfa-codes`, **Copy** `#mfa-copy`, **Download** `#mfa-download`, `#mfa-saved` enables `#mfa-done`), `codeStep` (`#mfa-login-code`, `#mfa-login-submit`, `#mfa-login-error`, *Use another account*), `accountPanel` (`#mfa-status`, `#mfa-on`, `#mfa-new-codes`, `#mfa-off`). The login page (`bootLogin`) swaps the password form for the code step on `mfa_required` and for the enrolment step on `mfa_enrol` or when an already signed-in session reports `mfa.enrol` (no bounce); the project app and the asset page send such a session to `login?enrol=1&next=…`. Account menu **Two-step sign-in…** `#app-menu-mfa` (users.json accounts). Settings › Users: column `mfa` (On / Off) and **Reset MFA** `[data-act=mfa-reset]` (confirm) for accounts with it on. Catalog › Settings: **Two-step sign-in** checkboxes `#as-set-mfa-<role>` (`assets-core.MFA_ROLES`, `settingsPatch` `mfa_roles`). Tests: `tests/js/mfa-core.test.mjs`, `tests/test_ui_mfa.py`.


### 6.20 Provider sign-in on the login page (`js/login-core.js`, FR-USER-25..29)

`login-core.js` (pure): `ssoHref(sso, next)` and `ssoErrorText(code)`. When the session reports `sso`, the login page shows `#login-sso` (the label, linking to `/auth/oidc/login?next=…`) above the password fields with "or with your Fathom password"; `?sso_error=<code>` puts the explanation in `#login-error`. Settings › Users: column `sso` (Linked / —) and **Unlink SSO** `[data-act=sso-unlink]` (confirm). Tests: `tests/js/login-core.test.mjs`, `tests/test_ui_oidc.py`.

---

## 7. Work decomposition

### 7.1 Units at a glance

| Unit | Mission | Owned files (summary; full list §7.2) | Key interfaces it provides |
| --- | --- | --- | --- |
| **W1** Backend core | Model v2 + migration + flow adapter, storage/locks, history, users/sessions, API v1+v2, OpenAPI, static/PWA routes, hardening, packaging | `model.py`, `schema.py`, `project.py`, `history.py`, `users.py`, `openapi.py`, `server.py`, `__init__.py`, `static/manifest.webmanifest`, `static/sw.js`, `static/icons/*`, `static/dev/fixture-v2.json`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml` | `schema.*` (migrate, normalize, validate_doc, apply_ops, invert_ops, merge_patch, diff_docs, flow_project, expand_port_groups, is_v1_expressible, to_v1_dict, new_doc, load_any, JSON_SCHEMA), `project.load_doc/save_doc/apply_changes/…`, `history.*`, `users.*`, HTTP API §5 |
| **W2** Engine & importers | Vocabulary, plugin registry, importers (3 legacy lifted + Eos + Videohub + CSV), overlay, library, floor-plan conversion, cable tags/schedule/labels, IP schedule, BOM/inventory schedule, QR, builds, CLI, selftest, samples, README | `vocab.py`, `plugins.py`, `parsers/*`, `library/**`, `floorplan.py`, `cables.py`, `network.py`, `bom.py`, `qr.py`, `merge.py`, `export.py`, `cli.py`, `selftest.py`, `samples/campus-demo/**`, `samples/floorplans/**`, new files under `samples/rrc-littleton/exports/` (none required), `README.md` | `vocab.*`, `plugins.*`, `merge.build_overlay`, `library.*`, `floorplan.convert/…`, `cables.*`, `network.*`, `bom.*`, `qr.*`, `export.write_build/build`, CLI |
| **W3** Patch view | Knox-style node editor | `static/js/patchview.js`, `static/js/patchview-core.js`, `static/css/patchview.css`, `static/dev/patchview.html`, `static/dev/fixture-gen.js` | `mount(el, ctx)`, core functions §6.5, `makeFixture` |
| **W4** Plans, racks, schedules, inventory UI | Floor plan editor, rack elevations, schedules & inventory views | `static/js/floorplan.js`, `floorplan-core.js`, `rack.js`, `rack-core.js`, `schedules.js`, `inventory.js`, `static/css/plan.css`, `static/dev/floorplan.html`, `rack.html`, `schedules.html`, `static/dev/plans/*` | `mount(el, ctx)` ×4, cores §6.7 |
| **W5** App shell & viewer | SPA shell/router/store wiring, api client, model-core, inspector, patch table, assistant UI, admin views, search palette, login, mobile layout, SW registration; server-rendered viewer pages | `static/app.html`, `static/login.html`, `static/js/{app,api,model-core,inspector,patchtable,patchtable-core,assistant-ui,views-admin}.js`, `static/js/package.json`, `static/css/app.css`, `static/dev/patchtable.html`, `static/dev/index.html`, `render_html.py`, `render_svg.py`, `layout.py` | `model-core.*`, `createStore`, `api.*`, `ChangeQueue`, ctx contract, `render_html.*` §7.4.4 |
| **W6** Assistant, tracing & analysis | Port-level trace, assistant + checklists, LLM bridge, patch table data, search, racks, DMX | `assistant.py`, `llm.py`, `trace.py`, `patch.py`, `search.py`, `racks.py`, `dmx.py`, `checklists/**` | §7.4.3 |
| **T1** Backend tests | unittest suites + shared vectors/fixtures | `tests/test_model_v2.py`, `test_api.py`, `test_importers.py`, `test_assistant.py`, `test_exports.py`, `test_security.py`, `test_compat.py`, `tests/_helpers.py`, `tests/fixtures/**` | shared vectors `port-expansion.json`, `ops-vectors.json`, golden `patchtable-sunday.json` |
| **T2** Frontend tests | Node unit tests for pure cores + headless-Chrome smoke | `tests/js/*.test.mjs`, `tests/js/fixtures/**`, `tests/test_frontend_smoke.py` | — |
| **QA** | Run gates, verify acceptance checklist, report | `docs/QA-REPORT.md` | — |

### 7.2 File ownership (exhaustive)

A file not listed here MUST NOT be created or edited, except: each unit MAY create `docs/notes/<unit>.md` (e.g. `docs/notes/W3.md`) for its own implementation notes and contract questions. **Frozen (nobody edits):** `tests/test_fathom.py`, `fathom/samples/rrc-littleton/project.json`, `fathom/samples/rrc-littleton/exports/cl5/*`, `…/exports/dante/rrc-littleton-preset.xml`, `…/exports/waves/*`, `docs/SPEC.md`, `docs/Inspo/*`, `docs/demo.png`, `.gitignore`, `.dockerignore`, `fathom/__main__.py`.

| Owner | Files (create or edit) |
| --- | --- |
| W1 | `fathom/__init__.py` (version `0.3.0`, docstring), `fathom/model.py`, `fathom/schema.py`, `fathom/project.py`, `fathom/history.py`, `fathom/users.py`, `fathom/openapi.py`, `fathom/server.py`, `fathom/static/manifest.webmanifest`, `fathom/static/sw.js`, `fathom/static/icons/icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `apple-touch-icon.png`, `favicon.ico`, `fathom/static/dev/fixture-v2.json` (verbatim Appendix B), `pyproject.toml`, `Dockerfile`, `docker-compose.yml` |
| W2 | `fathom/vocab.py`, `fathom/plugins.py`, `fathom/parsers/__init__.py`, `parsers/common.py`, `parsers/yamaha.py`, `parsers/dante.py`, `parsers/waves.py`, `parsers/eos.py`, `parsers/videohub.py`, `parsers/generic_csv.py`, `parsers/atem.py` (P2), `fathom/library/__init__.py`, `fathom/library/templates/*.json`, `fathom/floorplan.py`, `fathom/cables.py`, `fathom/network.py`, `fathom/bom.py`, `fathom/qr.py`, `fathom/merge.py`, `fathom/export.py`, `fathom/cli.py`, `fathom/selftest.py`, `fathom/samples/campus-demo/**`, `fathom/samples/floorplans/**`, `README.md` |
| W3 | `fathom/static/js/patchview.js`, `fathom/static/js/patchview-core.js`, `fathom/static/css/patchview.css`, `fathom/static/dev/patchview.html`, `fathom/static/dev/fixture-gen.js` |
| W4 | `fathom/static/js/floorplan.js`, `floorplan-core.js`, `rack.js`, `rack-core.js`, `schedules.js`, `inventory.js`, `fathom/static/css/plan.css`, `fathom/static/dev/floorplan.html`, `rack.html`, `schedules.html`, `fathom/static/dev/plans/*` (copies of the sample plan renders for the harness) |
| W5 | `fathom/static/app.html`, `fathom/static/login.html`, `fathom/static/js/app.js`, `api.js`, `model-core.js`, `inspector.js`, `patchtable.js`, `patchtable-core.js`, `assistant-ui.js`, `views-admin.js`, `fathom/static/js/package.json`, `fathom/static/css/app.css`, `fathom/static/dev/patchtable.html`, `fathom/static/dev/index.html`, `fathom/render_html.py`, `fathom/render_svg.py`, `fathom/layout.py` |
| W6 | `fathom/assistant.py`, `fathom/llm.py`, `fathom/trace.py`, `fathom/patch.py`, `fathom/search.py`, `fathom/racks.py`, `fathom/dmx.py`, `fathom/checklists/symptoms.json`, `synonyms.json`, `kinds.json`, `media.json`, `generic.json` |
| T1 | `tests/_helpers.py`, `tests/test_model_v2.py`, `tests/test_api.py`, `tests/test_importers.py`, `tests/test_assistant.py`, `tests/test_exports.py`, `tests/test_security.py`, `tests/test_compat.py`, `tests/fixtures/**` |
| T2 | `tests/js/*.test.mjs`, `tests/js/fixtures/**`, `tests/test_frontend_smoke.py` |
| QA | `docs/QA-REPORT.md` |

### 7.3 Unit briefs

#### W1 — Backend core

Build, in this order:
1. **Milestone 0 (first, within the first ~10% of the pass):** commit `static/dev/fixture-v2.json` (Appendix B verbatim); `schema.py` with `SCHEMA_VERSION = 2`, `COLLECTIONS`, `new_doc`, `normalize`, `merge_patch`, `apply_ops`, `invert_ops`, `expand_port_groups`, `doc_version`, `load_any` (v2 only at first); `model.py` re-exporting `KINDS, MEDIA, BRANDS` from `vocab.py` with a fallback to the current inline dicts if `vocab` cannot be imported yet.
2. Migration (`migrate`, §4.6) + `flow_project` + `is_v1_expressible` + `to_v1_dict`; RRC identity holds (run `tests/test_fathom.py` and your own identity check).
3. `validate_doc` (§4.7) with lazy optional helpers; `diff_docs`; `JSON_SCHEMA`.
4. `project.py`: `load_doc`, `save_doc`, `apply_changes`, `project_lock`, `files_dir`, `ConflictError`, `ValidationError`, `PreconditionError`; v1 functions keep working via the adapter; `new_project` writes v2 for `blank`, copies samples verbatim.
5. `history.py`, `users.py`, session cookie, auth middleware, roles.
6. `server.py`: route table with metadata, all routes of §5, static/SW/manifest, security headers, CSRF, body caps, error ids; engine calls per §7.4.5 with **lazy imports inside handlers** so a missing W2/W6 module only breaks its own endpoints (500 `internal` with message in logs).
7. `openapi.py`, `/api/docs`.
8. Packaging: `pyproject.toml` (packages `fathom, fathom.parsers, fathom.library`; package-data `static/**/*`, `samples/**/*`, `library/templates/*.json`, `checklists/*.json`; version via `fathom.__version__`; description updated to AVL), `Dockerfile` (`ARG WITH_PDF_TOOLS=true` installs `poppler-utils`; keep `WITH_CHROMIUM`; `ENV FATHOM_DATA=/data`; document `FATHOM_PUBLIC_URL`, `FATHOM_LLM_*`), `docker-compose.yml` (commented examples for the new env vars).

Isolation proof: `python -m unittest` on your own scratch tests (not committed) or T1's suites as they land; `curl` walkthrough against `fathom serve` with a temp `FATHOM_DATA`; RRC identity.

#### W2 — Engine & importers

1. **Milestone 0:** `vocab.py` complete (Appendix A, `as_dict()`), so W1/W5/W6 can import it.
2. `plugins.py` registry; refactor `parsers/__init__.py` onto it (keep `KINDS`, `detect_kind`, `parse_any`, `parse_yamaha/dante/waves` exports); `fathom plugins`.
3. Dante Device Info addresses; `merge.build_overlay` (lifting legacy results) + new importers `eos.py`, `videohub.py`, `generic_csv.py` with `contribute`/preview; samples for each under `samples/campus-demo/exports/`.
4. `library/` loader + the 55 templates of Appendix E (≥ 48 required) + `validate_template`, `instantiate`, `template_from_device`, `save_custom_template`.
5. `floorplan.py` (convert/sanitize/drawio/dxf/pdf/dwg/ODA, plan SVG with markers) + `samples/floorplans/` (`main-floor.dxf` = Appendix D.2 extended into a plausible auditorium, `stage.drawio` (compressed), `lobby.svg`, `chapel.png`, `rcp.pdf` (one page, generated with any tool you have; if none, ship without and note it)).
6. `cables.py` (tags, schedule, label sheet), `network.py` (IP schedule, MAC/IP helpers, warnings), `bom.py` (BOM + inventory schedule, FR-PLN-03, FR-INV-04), `qr.py` (+ Appendix C vectors).
7. `export.py` build package §5.9 (calls W5 renderers and W6 analysis); `campus-demo` sample (v2): venue "Riverside Campus", rooms `main` (Main Auditorium: audio + video + lighting, 2 racks, 2 floor plans), `chapel` (small system), `broadcast` (broadcast suite); ≥ 40 devices from the library, ≥ 80 cables, networks + interfaces, Eos patch import, Videohub dump import, Dante preset/device-info import, CSV files, at least one planned and one spare device.
8. `cli.py`: new commands `migrate`, `user` (calls W1 `users.*`), `library list|show`, `schedule <kind>`, `qr`, `plan convert`, `ask`, `history`, `restore`, `vocab --json`, `plugins`; existing commands keep flags (`--kind` choices from the registry); `trace` accepts `dev:port` and `--discipline/--up`.
9. `selftest.py`: keep every v0.2 check; add: RRC migration identity, campus-demo build (all §5.9 files present), QR vector, DXF/Draw.io fixture conversions, Eos/Videohub sample parse counts, assistant answer on the fixture (if `fathom.assistant` importable; else "skip").
10. `README.md`: features, new env vars, data layout, CLI.
11. **Console sends (§4.3.17).** A console's CSV export carries names and patches but no send levels or DCA assignments. Those live in the CL Editor / console session file (`.CLF`, `.CLE`; QL `.QLF`, TF `.TFF`, …), a proprietary flat binary that Yamaha does not document (only partial community reverse engineering of names / input patch exists, with a checksum, and the software terms forbid reverse engineering). Fathom therefore does **not** parse them: `parsers.yamaha.BINARY_CONSOLE_FILES` makes `detect_kind` route such files to the Yamaha importer, which sets `ConsoleData.fatal` (`BINARY_CONSOLE_NOTE`: what the file is, export CSV instead, use the console CSV template) so the upload is refused with 422 and nothing is kept; a folder that mixes a `.CLF` with the CSVs parses the CSVs and keeps the note. Sends and DCA / mute membership come from the inspector (§6.8.6) or the console CSV template (§5.7.4); the `clf` channel source stays reserved should a documented export appear.

Isolation proof: `python -m fathom selftest`; `fathom build` of campus-demo; CLI walkthrough.

#### W3 — Patch view

Ship `patchview-core.js` first (pure, with your own scratch Node checks), then `patchview.js`, `patchview.css`, `fixture-gen.js` and `dev/patchview.html`. Use `model-core.js` (W5) for ops/store/viewport; until it lands, develop against the contract in §6.2 with a local shim **inside your harness page only** (never in owned module files' import paths). Isolation proof: harness with fixture and with `?devices=150&cables=600`; `__pvStats` within budget; keyboard-only and touch (Chrome device emulation) walkthrough.

#### W4 — Floor plans, racks, schedules, inventory

Ship cores first, then DOM modules and harnesses. Upload flows call `ctx.api.upload(project, 'floorplans', files, {room, name})`; in harness mode (`ctx.api === null`) the plan picker offers the images in `static/dev/plans/` and creates floor-plan entities locally via ops. Isolation proof: harnesses for plan (calibrate + measure 10 m test on the DXF render), rack (drag/collision), schedules (fixture rows, tag preview in local mode by a simple local implementation of §4.8 *inside schedules.js only for harness mode* — production uses the server preview).

#### W5 — App shell & viewer

1. **Milestone 0:** `model-core.js` (complete per §6.2, it unblocks W3/W4/T2) and `js/package.json`.
2. `api.js` + `ChangeQueue`; `app.js` shell (router, store wiring, view registry with lazy import and error cards, top bar, room picker, pickers, toasts, dialogs, palette, offline/conflict handling, SW registration), `app.html`, `login.html`, `app.css`.
3. `inspector.js`, `patchtable-core.js` + `patchtable.js` (+ harness), `assistant-ui.js`, `views-admin.js`.
4. Python renderers: `render_html.render_html(project, layout, nav=None, base_url="", sw=False, highlight_bridge=True)` adding the room switcher, mobile tap tips, SW registration and the postMessage bridge **without changing the HTML structure that frozen tests assert** (`class="card`, `data-id="foh"`, `SF_DATA`, `Patch sheet`); new `render_room_index`, `render_device_page`, `render_patch_page`; `layout.py`/`render_svg.py` only for new kinds' colors/gradients and the key's network row (spine label).

Isolation proof: app against `fathom serve` on campus-demo with W1's API; harness `dev/patchtable.html`; frozen tests.

#### W6 — Assistant, tracing & analysis

1. **Milestone 0:** `checklists/*.json` with the Appendix F seeds and `trace.py` port-graph functions (v1 functions untouched).
2. `search.py`, `patch.py` additions (`patch_table`, `patch_table_csv`; v1 `build_patch_sheet` untouched), `racks.py`, `dmx.py`.
3. `assistant.py` (§6.9.5) and `llm.py` (§6.9.6).

Isolation proof: Python REPL/scratch scripts on the fixture reproducing §5.10 exactly; T1's `test_assistant.py`.

#### T1 — Backend tests

Write the shared vector files first (`tests/fixtures/port-expansion.json`, `tests/fixtures/ops-vectors.json`) from §4.4.3/§4.9 so W1 and W5 can test against them; then suites. Tests must run with `python -m unittest discover -s tests` on 3.9 and 3.11+, use temp `FATHOM_DATA` dirs (`tests/_helpers.py: temp_data_dir()` context manager setting/restoring the env var), call the WSGI app in-process (`tests/_helpers.py: call(app, method, path, body=None, headers=None) -> (status, headers, body)` using `wsgiref.util.setup_testing_defaults`), never require network or Chrome (skip cleanly), and never modify the repo. Coverage map: §9.

#### T2 — Frontend tests

`tests/js/*.test.mjs` with `node:test` + `node:assert/strict` only. Import cores via relative paths (`../../fathom/static/js/model-core.js`). Fixtures: `tests/js/fixtures/vocab.json` (generate with `python3 -m fathom vocab --json > tests/js/fixtures/vocab.json`, commit the output), plus reading `fathom/static/dev/fixture-v2.json` and T1's vectors. `tests/test_frontend_smoke.py`: start `fathom.server.serve` in a thread on a free port with a temp data dir containing campus-demo and the fixture as project `sunday-demo`; for each URL run Chrome `--headless=new --disable-gpu --virtual-time-budget=8000 --dump-dom <url>?smoke=1` (via `fathom.export.find_chrome()`), parse `data-smoke` and assert `ready` and `errors == []`; URLs: app `/#/sunday-demo/main/<view>` for every view, the 5 harnesses, `/p/sunday-demo`, `/p/sunday-demo/rooms`, `/p/sunday-demo/d/atem-mini`, `/p/sunday-demo/r/main/patch`, `/login`; perf: harness `?devices=150&cables=600` `stats.renderMs ≤ 1500`. Skip (not fail) when Chrome is absent. Also an ES2018 syntax lint test (§8.1 gate 6).

#### QA

No code. Run every gate in §8, walk the acceptance checklist §9 (automated items: confirm the named test exists and passes; manual items: perform them, at least desktop Chrome + Safari (macOS) + iPad or Chrome touch emulation), write `docs/QA-REPORT.md`: gate results with command output summaries, per-FR status (pass/fail/gap with evidence), defects with repro steps and the owning unit, P1/P2 slips.

### 7.4 Backend interfaces (exact signatures)

All modules start with `from __future__ import annotations`. Type names: `Doc = Dict[str, Any]`, `Op = Dict[str, Any]`, `Problem = Dict[str, Any]`.

#### 7.4.1 W1

```python
# fathom/schema.py
SCHEMA_VERSION: int = 2
COLLECTIONS: Tuple[str, ...]
ROOTS: Tuple[str, ...] = ("meta", "settings", "media")
JSON_SCHEMA: Dict[str, Any]
class SchemaError(ValueError): ...
def new_doc(org: str = "") -> Doc: ...
def doc_version(d: Dict[str, Any]) -> int: ...
def load_any(d: Dict[str, Any]) -> Doc: ...                         # migrate v0/v1, normalize v2
def migrate(v1: Dict[str, Any]) -> Doc: ...
def normalize(doc: Doc) -> Doc: ...
def validate_doc(doc: Doc) -> List[Problem]: ...
def errors(problems: List[Problem]) -> List[Problem]: ...           # level == "error"
def expand_port_groups(groups: List[Dict[str, Any]], v1: bool = False) -> List[Dict[str, Any]]: ...
def parse_port_text(text: str) -> Tuple[str, str, int, int]: ...    # ("range"|"index"|"opaque", prefix_or_text, a, b)
def merge_patch(target: Any, patch: Any) -> Any: ...
def apply_ops(doc: Doc, ops: List[Op]) -> Tuple[Doc, Set[str]]: ... # raises SchemaError(code) on bad op
def invert_ops(doc: Doc, ops: List[Op]) -> List[Op]: ...
def diff_docs(a: Doc, b: Doc) -> List[Op]: ...
def touched_refs(ops: List[Op]) -> Set[str]: ...
def index(doc: Doc) -> "DocIndex": ...                              # .device(id), .port(dev, port), .cables_of(dev), .cables_at(dev, port), .room(id), .rack(id), .template_ids
def discipline_of(device: Dict[str, Any]) -> str: ...
def flow_project(doc: Doc, room_id: Optional[str] = None, state: str = "all") -> "Project": ...
def is_v1_expressible(doc: Doc) -> bool: ...
def to_v1_dict(doc: Doc) -> Dict[str, Any]: ...
def filter_state(doc: Doc, state: str) -> Doc: ...                  # §4.4.6, returns a filtered copy

# fathom/project.py (additions; v0.2 functions keep their signatures)
class ConflictError(Exception): revision: int; conflicts: List[str]; by: List[str]
class ValidationError(Exception): problems: List[Problem]
class PreconditionError(Exception): ...
def load_doc(target: str) -> Tuple[Doc, Path]: ...                  # migrates v1 in memory (no write); same target rules as load_project
def load_doc_info(target: str) -> Tuple[Doc, Path, int]: ...        # (doc, dir, source_version 0|1|2)
def save_doc(doc: Doc, project_dir: Path, *, base_revision: Optional[int], author: str = "", summary: str = "", source: str = "put") -> Dict[str, Any]: ...   # {"revision","rebased","problems","touched"}
def apply_changes(project_dir: Path, ops: List[Op], *, base_revision: int, author: str = "", summary: str = "", source: str = "changes") -> Dict[str, Any]: ...
def project_lock(project_dir: Path): ...                            # context manager
def files_dir(project_dir: Path) -> Path: ...
def add_attachment(project_dir: Path, filename: str, data: bytes, *, mime: str, device: str = "", kind: str = "other", author: str = "") -> Dict[str, Any]: ...  # writes file, returns attachment entity (not yet in doc)
def project_dir_for(name: str) -> Path: ...                         # validates name, 404-able FileNotFoundError

# fathom/history.py
def record(project_dir: Path, revision: int, ops: List[Op], doc_after: Doc, *, author: str, summary: str, source: str, touched: Set[str]) -> None: ...
def list_revisions(project_dir: Path, limit: int = 50, before: Optional[int] = None) -> List[Dict[str, Any]]: ...
def get_revision_doc(project_dir: Path, revision: int) -> Doc: ...  # raises KeyError
def touched_since(project_dir: Path, base_revision: int) -> Set[str]: ...
def diff_revisions(project_dir: Path, a: int, b: int) -> Dict[str, List[str]]: ...

# fathom/users.py
ROLES: Tuple[str, ...] = ("viewer", "editor", "admin")
def auth_enabled() -> bool: ...
def list_users() -> List[Dict[str, Any]]: ...
def add_user(username: str, password: str, role: str = "editor", projects: Optional[Dict[str, str]] = None) -> Dict[str, Any]: ...
def set_password(username: str, password: str) -> None: ...         # bumps epoch
def set_role(username: str, role: str) -> None: ...
def set_disabled(username: str, disabled: bool) -> None: ...
def remove_user(username: str) -> None: ...
def verify(username: str, password: str) -> Optional[Dict[str, Any]]: ...   # users.json then FATHOM_AUTH
def hash_password(password: str, iterations: int = 600_000) -> str: ...
def check_password(stored: str, password: str) -> bool: ...
def make_session(user: Dict[str, Any], max_age: int = 1_209_600) -> str: ...
def read_session(cookie_value: str) -> Optional[Dict[str, Any]]: ...
def effective_role(user: Dict[str, Any], project: str = "") -> str: ...
```

`model.py` keeps every v0.2 name. It imports `KINDS, MEDIA, BRANDS` from `vocab` (W2) for the flow renderer; `Project.used_kinds/used_media` keep their logic over the larger vocab.

#### 7.4.2 W2

```python
# fathom/vocab.py
KINDS: Dict[str, Dict[str, Any]]        # Appendix A.1: label, discipline, color, side, routing, legacy
MEDIA: Dict[str, Dict[str, Any]]        # Appendix A.2: label, color, dash, width, arrow, discipline, carries, ip, connector, short
DISCIPLINES: Dict[str, Dict[str, str]]  # Appendix A.3: label, color, letter
BRANDS: Dict[str, Dict[str, str]]       # v1 brands + additions (Appendix A.6)
CONNECTORS: List[str]; STATUSES: Tuple[str, ...]; ROOM_KINDS: Tuple[str, ...]; PORT_DIRS = ("in", "out", "io")
NETWORK_MEDIA: FrozenSet[str]           # dante, avb, aes67, aes50, madi, snake, network, qlan  (v1 network rule)
SOURCE_KINDS: FrozenSet[str]            # mic, source, video_source, camera, computer, lighting_console, touch_panel
def as_dict() -> Dict[str, Any]: ...    # {"kinds","media","disciplines","brands","connectors","statuses","room_kinds","port_dirs"}
def kind_discipline(kind: str) -> str: ...
def medium_carries(medium: str) -> Tuple[str, ...]: ...

# fathom/plugins.py
@dataclass
class Importer:
    kind: str; label: str
    detect: Callable[[Path], float]                    # 0..1 confidence
    parse: Callable[..., Any]                          # parse(path: Path, **options) -> ParseResult
    contribute: Optional[Callable[[Any, Doc, Dict[str, Any]], Dict[str, Any]]] = None   # (result, doc, ctx{import, room, device}) -> Contribution
    preview: Optional[Callable[[Any, Doc, Dict[str, Any]], Dict[str, Any]]] = None      # one-shot: -> {"ops","summary","warnings"}
    mode: str = "live"                                  # live | oneshot
    accepts: Tuple[str, ...] = ()                       # extensions incl. dot
    folder: bool = False
    help: str = ""
    source: str = "builtin"
def register_importer(imp: Importer) -> None: ...
def get_importer(kind: str) -> Optional[Importer]: ...
def importers() -> List[Importer]: ...
def detect(path: Path) -> str: ...                      # best kind with confidence ≥ 0.3, else "unknown"
def load_plugins(paths: Optional[List[str]] = None) -> List[str]: ...   # returns loaded module names; idempotent
def plugin_errors() -> List[str]: ...
def template_dirs() -> List[Path]: ...; def checklist_dirs() -> List[Path]: ...
class PluginAPI: version: str; register_importer; register_template_dir; register_checklist_dir

# Contribution (returned by Importer.contribute), all keys optional:
# {"devices": [device…], "detail": {dev: {key: …}}, "routes": [route…], "port_labels": {dev: {port: label}},
#  "interfaces": {dev: [iface…]}, "dmx": {dev: {…}}, "patch_rows": […], "appendix": {…}, "notes": [str]}

# fathom/merge.py (apply_imports unchanged)
def build_overlay(doc: Doc, project_dir: Path) -> Dict[str, Any]: ...          # §4.11; never mutates doc
def promote_ops(doc: Doc, overlay: Dict[str, Any], device_ids: List[str]) -> List[Op]: ...

# fathom/library/__init__.py
def load_library(refresh: bool = False) -> Dict[str, Dict[str, Any]]: ...      # builtin + extension + custom
def list_templates(q: str = "", discipline: str = "", kind: str = "", doc: Optional[Doc] = None, source: Optional[str] = None, ids: Any = None, rack: Any = False) -> List[Dict[str, Any]]: ...  # §4.5.1
def get_template(template_id: str, doc: Optional[Doc] = None) -> Optional[Dict[str, Any]]: ...   # falls back to the catalog
def catalog_templates(refresh: bool = False) -> List[Dict[str, Any]]: ...                       # Rackula catalog tier, file order
def validate_template(t: Dict[str, Any]) -> List[str]: ...
def instantiate(t: Dict[str, Any], *, device_id: str, name: Optional[str] = None, room: str = "", count: Optional[int] = None) -> Dict[str, Any]: ...
def apply_template_ops(doc: Doc, device_id: str, t: Dict[str, Any]) -> List[Op]: ...
def template_from_device(device: Dict[str, Any], template_id: str) -> Dict[str, Any]: ...
def save_custom_template(t: Dict[str, Any], override: bool = False) -> Path: ...
def delete_custom_template(template_id: str) -> None: ...

# fathom/floorplan.py
class UnsupportedPlan(Exception): code: str; message: str            # dwg_unsupported | pdf_unsupported | unsupported_format | binary_dxf
@dataclass
class ConvertResult:
    kind: str                     # source kind
    image_kind: str               # svg | png | jpg
    data: bytes                   # displayable image bytes (SVG utf-8)
    width: float; height: float
    layers: List[Dict[str, Any]]  # [{"name","color","visible","count"}]
    warnings: List[str]
    units: Optional[Dict[str, Any]] = None
def detect_plan_kind(filename: str, head: bytes) -> str: ...
def convert(path: Path, *, page: int = 0, hide_layers: Optional[List[str]] = None) -> ConvertResult: ...
def sanitize_svg(text: str) -> str: ...
def drawio_to_svg(xml_text: str, page: int = 0) -> ConvertResult: ...
def dxf_to_svg(text: str, hide_layers: Optional[List[str]] = None, use_dxf_colors: bool = False) -> ConvertResult: ...
def pdf_to_png(path: Path, page: int = 0, dpi: int = 150) -> bytes: ...      # raises UnsupportedPlan("pdf_unsupported", …)
def rasterizer() -> Optional[str]: ...
def plan_svg(doc: Doc, floorplan_id: str, project_dir: Path) -> str: ...      # export with markers + legend

# fathom/cables.py
def assign_tags_ops(doc: Doc, scope: str = "missing", pattern: Optional[str] = None) -> List[Op]: ...
def render_tag(pattern: str, cable: Dict[str, Any], doc: Doc, n: int) -> str: ...
def cable_schedule(doc: Doc, room: str = "*", state: str = "all", discipline: str = "") -> Dict[str, Any]: ...  # {"kind","columns","rows","problems"}
def label_sheet_html(doc: Doc, *, room: str = "*", layout: Optional[Dict[str, Any]] = None, qr: bool = False, base_url: str = "") -> str: ...

# fathom/network.py
def normalize_mac(text: str) -> Optional[str]: ...
def ip_schedule(doc: Doc, overlay: Optional[Dict[str, Any]] = None, room: str = "*") -> Dict[str, Any]: ...
def network_problems(doc: Doc) -> List[Problem]: ...

# fathom/bom.py
def bom(doc: Doc, state: str = "all", room: str = "*") -> Dict[str, Any]: ...       # {"kind","columns","rows","totals":{"USD": 6498.0}}
def inventory_schedule(doc: Doc, room: str = "*") -> Dict[str, Any]: ...

# fathom/qr.py
def encode(data: Union[str, bytes], ecl: str = "M", version: Optional[int] = None, mask: Optional[int] = None) -> List[List[bool]]: ...
def to_svg(matrix: List[List[bool]], scale: int = 4, border: int = 4, dark: str = "#000000", light: str = "#ffffff") -> str: ...
def svg(text: str, ecl: str = "M", **kw: Any) -> str: ...

# fathom/export.py (v0.2 functions keep signatures; new keyword-only params)
def write_build(project, project_dir: Path, run_dir: Path, pdf: bool = False, png: bool = False, *, doc: Optional[Doc] = None, state: str = "all", rooms: Optional[List[str]] = None, base_url: str = "") -> Dict[str, str]: ...
def build_doc(name_or_dir: str, *, state: str = "all", rooms: Optional[List[str]] = None, pdf: bool = False, png: bool = False, base_url: str = "", run_dir: Optional[Path] = None) -> Path: ...
def device_url(base_url: str, project: str, device_id: str) -> str: ...

# fathom/rack_templates.py (§4.13.1)
def list_templates() -> List[Dict[str, Any]]: ...                     # [{id, name, description, units, width_in, form_factor}]
def get_rack_template(template_id: str) -> Optional[Dict[str, Any]]: ...
def template_ids(template_id: str) -> List[str]: ...             # library template ids a rack template uses
def apply_ops(doc: Doc, template_id: str, *, name: str = "", room: str = "", location: str = "") -> Dict[str, Any]: ...   # {ops, rack_id}; KeyError

# fathom/parsers/rackula.py (§4.13.2), parsers/netbox_devicetype.py (§4.13.3), parsers/mini_yaml.py
def preview(doc: Doc, payload: Dict[str, Any]) -> Dict[str, Any]: ...        # {layout, racks, devices, items, warnings, ops}; ValueError
def read_layout(payload: Dict[str, Any], warnings: Optional[List[str]] = None) -> Dict[str, Any]: ...
def decode_share(value: str) -> Dict[str, Any]: ...
def to_template(text: str, warnings: Optional[List[str]] = None) -> Dict[str, Any]: ...   # ValueError
def from_template(t: Dict[str, Any]) -> str: ...
def loads(text: str) -> Any: ...  ; def dumps(obj: Any) -> str: ...  ; def resolve_scalar(text: str) -> Any: ...

# tools/rackula_catalog.py (not shipped in the wheel): python tools/rackula_catalog.py --src <Rackula checkout> writes
# fathom/library/rackula/catalog.json and fathom/static/rack-images/<vendor>/*.webp (deterministic for a pinned commit)
```

#### 7.4.3 W6

```python
# fathom/trace.py (v0.2 functions unchanged)
class PortGraph: ...                                   # .edges_out(node), .edges_in(node); node = "dev:port" | "dev:*"
def port_graph(doc: Doc, overlay: Optional[Dict[str, Any]] = None, discipline: Optional[str] = None, state: str = "all") -> PortGraph: ...
def upstream_paths(g: PortGraph, start: str, max_depth: int = 24, limit: int = 50) -> List[Dict[str, Any]]: ...   # [{"hops":[{"device","port"}], "cables":[ids]}]
def downstream_paths(g: PortGraph, start: str, max_depth: int = 24, limit: int = 50) -> List[Dict[str, Any]]: ...
def port_paths(g: PortGraph, a: str, b: str, max_depth: int = 24, limit: int = 50) -> List[Dict[str, Any]]: ...
def path_text(doc: Doc, path: Dict[str, Any]) -> str: ...
def hop_labels(doc: Doc, path: Dict[str, Any]) -> List[str]: ...
def resolve_ref(doc: Doc, text: str) -> Optional[Tuple[str, Optional[str]]]: ...   # "dev[:port]" or a name -> (dev, port)

# fathom/patch.py (v0.2 functions unchanged)
def patch_table(doc: Doc, overlay: Optional[Dict[str, Any]] = None, room: str = "*", discipline: str = "", query: str = "", include_overlay: bool = False, only_patched: bool = False) -> List[Dict[str, Any]]: ...   # PatchBlock[] (§6.6)
def patch_table_csv(blocks: List[Dict[str, Any]]) -> str: ...
def patch_schedule(doc: Doc, overlay=None, room: str = "*", discipline: str = "") -> Dict[str, Any]: ...      # columns/rows form

# fathom/search.py
class SearchIndex: ...
def build_index(doc: Doc, overlay: Optional[Dict[str, Any]] = None) -> SearchIndex: ...
def search(index_or_doc: Union[SearchIndex, Doc], q: str, limit: int = 20, kinds: Optional[List[str]] = None) -> List[Dict[str, Any]]: ...  # Hit[] §5.11

# fathom/racks.py
def rack_occupancy(doc: Doc, rack_id: str) -> Dict[str, Any]: ...    # {"rack","devices","items","shelved","slots":[…],"collisions":[…]}
def validate_racks(doc: Doc) -> List[Problem]: ...
def rack_svg(doc: Doc, rack_id: str, face: str = "front", scale: float = 1.0, *, images: bool = False,
             annotate: Optional[str] = None, base_url: str = "") -> str: ...   # face "both"; KeyError for an unknown rack
def rack_schedule(doc: Doc, room: str = "*") -> Dict[str, Any]: ...
# Rackula features (§4.4.7)
ITEM_TYPES: List[Dict[str, Any]]; CATEGORY_COLORS: Dict[str, str]; ANNOTATION_LABELS: Dict[str, str]; RACK_IMAGES_DIR: Path; IMAGE_BUDGET = 3 * 1024 * 1024
def ru_label(rack: Optional[Dict[str, Any]], u: int) -> str: ...
def rack_width_px(rack: Optional[Dict[str, Any]]) -> int: ...
def placement(doc: Doc, dev: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...   # {device, rack, u, height, face, side, depth, shelf, slot, color}
def rack_devices(doc: Doc, rack_id: str) -> List[Dict[str, Any]]: ...          # shelf children included (shelf set)
def rack_items(doc: Doc, rack_id: str) -> List[Dict[str, Any]]: ...            # [{id: 'item:<id>', item, index, type, type_label, u, height, face, depth, side, label, color, slots, weight_kg, notes}]
def collisions(doc: Doc, rack_id: str) -> List[Dict[str, Any]]: ...            # [{a, b, u, face}]
def shelf_contents(doc: Doc, rack_id: str, item_id: str) -> List[Dict[str, Any]]: ...   # [{slot, device}]
def rack_totals(doc: Doc, rack_id: str) -> Dict[str, Any]: ...                 # KeyError for an unknown rack
def annotation_value(doc: Doc, device: Dict[str, Any], field: str) -> str: ...

# fathom/dmx.py
def dmx_schedule(doc: Doc, overlay: Optional[Dict[str, Any]] = None, room: str = "*") -> Dict[str, Any]: ...
def dmx_problems(doc: Doc, overlay: Optional[Dict[str, Any]] = None) -> List[Problem]: ...
def sacn_group(universe: int) -> str: ...                              # "239.255.<u>>8>.<u&255>"
def artnet_split(universe: int) -> Tuple[int, int, int]: ...          # port-address u-1 -> (net, subnet, universe)

# fathom/assistant.py
def answer(doc: Doc, question: str, *, room: Optional[str] = None, overlay: Optional[Dict[str, Any]] = None, use_llm: bool = True, history: Optional[List[Dict[str, str]]] = None, base_revision: Optional[int] = None) -> Dict[str, Any]: ...   # §5.10
def parse_intent(doc: Doc, question: str, room: Optional[str] = None, index=None) -> Dict[str, Any]: ...
def load_checklists(refresh: bool = False) -> Dict[str, Any]: ...    # merges fathom/checklists + extension dirs

# fathom/llm.py
class LLMError(Exception): ...
def configured() -> bool: ...
def info() -> Dict[str, Any]: ...
def chat(messages: List[Dict[str, str]], temperature: float = 0.2, max_tokens: int = 700, timeout: Optional[float] = None) -> str: ...
```

#### 7.4.4 W5 (Python renderers)

```python
# fathom/render_html.py
def render_html(project, layout, *, nav: Optional[Dict[str, Any]] = None, base_url: str = "", sw: bool = False) -> str: ...
    # nav = {"project": "rrc", "rooms": [{"id","name","url"}], "current": "main", "links": [{"label","url"}]}
def render_room_index(doc: Doc, *, project: str, base_url: str = "", sw: bool = False) -> str: ...
def render_device_page(doc: Doc, device_id: str, *, project: str, overlay=None, base_url: str = "", qr_svg: str = "", sw: bool = False) -> str: ...
def render_patch_page(doc: Doc, room_id: str, blocks: List[Dict[str, Any]], *, project: str, base_url: str = "", sw: bool = False) -> str: ...
def render_report(doc: Doc, *, project: str, sections: Dict[str, str]) -> str: ...   # P1, print-oriented report.html
# device pages also take link_style ("viewer" | "build"), share="" (carried on the rack link) and rack_pages=None (§5.9)
def rack_summary(doc: Doc, rack_id: str) -> Dict[str, Any]: ...
def render_rack_report_section(doc: Doc, files: Dict[str, Dict[str, str]]) -> str: ...   # report.html Racks section (rr-)
# fathom/render_rack.py
def rack_page_html(doc: Doc, project: str, rack_id: str, *, base: str, share: str = "", link_style: str = "viewer") -> str: ...   # §5.13; KeyError
# fathom/render_svg.py, fathom/layout.py: signatures unchanged
```

`base_url` = relative prefix from the page to the app root (e.g. `"../../"`); used for SW registration, static links and room/device links. In builds, pages use relative links between build files instead (W2 passes `nav` with relative URLs and `sw=False`).

#### 7.4.5 Server → engine call map (W1 calls; owners implement)

| Route | Calls |
| --- | --- |
| `GET /api/v2/meta` | `vocab.as_dict()`, `plugins.importers()`, `plugins.plugin_errors()`, `export.find_chrome()`, `floorplan.rasterizer()`, `llm.info()`, `library.load_library()` |
| `GET …/overlay` | `merge.build_overlay(doc, dir)` (cached by key §4.11) |
| imports POST | `plugins.detect`, `get_importer(kind).parse`, `.contribute` (summary only) |
| `imports/preview` | `importer.parse` + `importer.preview(result, doc, ctx)` |
| floorplans POST | `floorplan.convert`, `project.add_attachment` ×2, ops `put floorplans` |
| `floorplans/<fp>/image`, `<fp>.svg` | `floorplan.convert(..., hide_layers=…)` (cached), `floorplan.plan_svg` |
| schedules `patch` | `patch.patch_schedule` / `patch_table_csv(patch_table(...))` |
| schedules `cables`, `labels` | `cables.cable_schedule`, `cables.label_sheet_html` |
| schedules `ip` | `network.ip_schedule(doc, overlay)` |
| schedules `dmx` | `dmx.dmx_schedule(doc, overlay)` |
| schedules `bom`, `inventory` | `bom.bom`, `bom.inventory_schedule` |
| schedules `racks`, `racks/<rack>.svg` | `racks.rack_schedule`, `racks.rack_svg(doc, rack, face=…, images=…, annotate=…, base_url="")` |
| `racks/<rack>/totals` | `racks.rack_totals` |
| `racks/import` | `parsers.rackula.preview(doc, {text\|zip_b64\|url})`, then `project.apply_changes` (via `_rack_apply`) |
| `rack-templates`, `racks/from-template` | `rack_templates.list_templates()`, `rack_templates.apply_ops(doc, template, name=, room=, location=)` + `project.apply_changes` |
| `qr/rack/<rack>.svg` | `qr.svg(<base>/p/<n>/rk/<rack>` or `<base>/s/<token>/rk/<rack>)` |
| `/p/<n>/rk/<rack>` | `render_rack.rack_page_html(doc, project, rack, base=<script root>/, share=…, link_style="viewer")` |
| `library?source=&ids=&rack=` | `library.list_templates(q, discipline, kind, doc, source=, ids=, rack=)` |
| `library/import/netbox`, `library/<id>/netbox.yaml` | `parsers.netbox_devicetype.to_template` + `library.validate_template` + `library.save_custom_template`; `library.get_template` + `parsers.netbox_devicetype.from_template` |
| `cables/tag-preview` | `cables.assign_tags_ops` |
| `qr/<device>.svg` | `qr.svg(export.device_url(base, project, device))` |
| `trace` | `trace.resolve_ref`, `trace.port_graph`, `*_paths`, `path_text` |
| `search` | `search.build_index` (cached per revision) + `search.search` |
| `assistant` | `assistant.answer(doc, q, room=…, overlay=…, use_llm=…, history=…, base_revision=rev)` |
| builds POST | `export.write_build(flow_project(doc), dir, run_dir, pdf, png, doc=doc, state=…, rooms=…, base_url=…)` |
| `/p/<n>[/r/<room>]` | `export.render_project`-equivalent on `flow_project(doc, room)` + `render_html(..., nav, base_url, sw=True)` |
| `/p/<n>/rooms`, `/d/<dev>`, `/r/<room>/patch` | `render_room_index`, `render_device_page(qr_svg=qr.svg(...) when base known)`, `render_patch_page(patch.patch_table(...))` |
| `validate_doc` (inside W1) | lazily `racks.validate_racks`, `network.network_problems`, `dmx.dmx_problems` |

### 7.5 Integration order

1. **Contracts first (all units, first ~10%)**: W2 `vocab.py`; W1 `fixture-v2.json` + `schema.py` ops/expansion + `model.py` re-export; W5 `model-core.js` + `js/package.json`; W6 checklists seeds; T1 vector files; W3 `fixture-gen.js`.
2. **Parallel build** in isolation (each unit's isolation proof in §7.3). Cross-unit calls go only through the interfaces of §6 and §7.4. If an interface is ambiguous, follow this spec literally and document the question in `docs/notes/<unit>.md`; do not edit another unit's file.
3. **Wiring**: W1 wires routes to W2/W6 engines (lazy imports); W5 wires views (lazy `import()`), assistant UI to the API, renderers to W1's viewer routes; W2's `export` wires W5 renderers + W6 analysis.
4. **Tests land**: T1 suites and T2 tests run against the integrated tree; failures are reported to the owning unit, which fixes its own files.
5. **QA** runs §8 gates and §9 checklist, writes the report.

### 7.6 Rules of engagement

- Never edit a file you do not own (§7.2). Need a hook in someone else's file? It is already specified here; if not, record it in your notes and implement the closest compliant behavior in your own files.
- Keep every v0.2 public function working (§2.3). When in doubt, add new functions instead of changing old ones.
- No new runtime dependencies. Optional binaries (Chrome, pdftoppm, ODA) are detected, never required.
- Deterministic output (sorted where order is not semantic, seeded randomness in fixtures, no timestamps in content except build stamps and history).
- All user-visible strings in English; keep the existing terse, friendly tone.

---

## 8. Quality gates

### 8.1 Commands (all MUST pass; run from the repo root)

| # | Gate | Command | Pass condition |
| --- | --- | --- | --- |
| G1 | Unit tests, current Python | `python3 -m unittest discover -s tests -v` | 0 failures/errors; skips only with a reason mentioning Chrome, rasterizer, Docker or ODA |
| G2 | Unit tests, Python 3.9 | `/usr/bin/python3 -m unittest discover -s tests` (macOS ships 3.9.6) — or `uv run --python 3.9 --no-project python -m unittest discover -s tests` — or `docker run --rm -v "$PWD":/src -w /src python:3.9-slim python -m unittest discover -s tests` | same as G1 |
| G3 | Selftest | `python3 -m fathom selftest` and `/usr/bin/python3 -m fathom selftest` | exit 0, last line `ok: fathom selftest passed` |
| G4 | JS unit tests | `node --test tests/js/*.test.mjs` (Node ≥ 18; pass the files, the bare directory form fails on recent Node) | 0 failures |
| G5 | Py 3.9 syntax | `/usr/bin/python3 -m compileall -q fathom tests` (or the uv/docker equivalents) | exit 0 |
| G6 | JS syntax & ES2018 | `for f in fathom/static/js/*.js fathom/static/sw.js fathom/static/dev/*.js; do node --check "$f" \|\| exit 1; done` and `node --test tests/js/syntax.test.mjs` (T2: rejects `?.`, `??`, `\|\|=`, `&&=`, `??=`, class fields/`#private`, `static {`, numeric separators, top-level `await` outside functions, `import.meta` outside `*.mjs` tests; ignores strings/comments) | exit 0 |
| G7 | Frontend smoke | `python3 -m unittest discover -s tests -p test_frontend_smoke.py -v` (the dotted `tests.test_frontend_smoke` form breaks when the `discovery` extra's `x690` installs a top-level `tests` package); the UI suites: `-p 'test_ui_*.py'` | all pages `ready` with `errors == []`; perf budget met; skipped only if no Chrome |
| G8 | Frozen files untouched | `git diff --quiet -- tests/test_fathom.py fathom/samples/rrc-littleton/project.json fathom/samples/rrc-littleton/exports` | exit 0 |
| G9 | Ownership | `git status --porcelain` — every new/modified path is listed in §7.2 (or `docs/notes/*.md`, `docs/QA-REPORT.md`) | QA confirms |
| G10 | Demo builds | `python3 -m fathom demo` ; `FATHOM_DATA=$(mktemp -d) sh -c 'python3 -m fathom new cd --template campus-demo && python3 -m fathom build cd'` | exit 0; run folder contains every §5.9 file (QR only if a public URL is set: run once with `FATHOM_PUBLIC_URL=http://localhost:8080`) |
| G11 | Packaging | `python3 -m pip wheel . --no-deps -w "$(mktemp -d)"` then `python3 -m zipfile -l <wheel>` | wheel contains `fathom/static/js/patchview.js`, `fathom/library/templates/yamaha-rio3224-d2.json`, `fathom/library/rackula/catalog.json`, `fathom/static/rack-images/apc/` images, `fathom/checklists/kinds.json`, `fathom/samples/campus-demo/project.json`, `fathom/static/sw.js` |
| G12 | Docker | `docker build -t fathom:0.3 .` ; `docker run --rm -d --name fq -p 18080:8080 fathom:0.3` ; `curl -fsS http://127.0.0.1:18080/healthz` ; `docker exec fq which pdftoppm` ; `docker rm -f fq` | healthz `{"ok": true, "version": "0.3.0"}` within 20 s; pdftoppm present |
| G13 | Live server walk | `FATHOM_DATA=$(mktemp -d) python3 -m fathom serve --port 18081` + the manual items of §9 | QA report |

**Selftest rack checks** (`selftest._check_racks`, part of G3): the catalog has ≥ 600 templates and every id resolves through `get_template`; for the catalog templates with both a front and a rear image (104 today) the front image file exists (`tests/test_rack_catalog.py` checks every image path); a rack with a blank, a vent, a shelf, a catalog device and a shelf child validates with no errors, no collisions and no rack warnings; `shelf_contents` and `rack_totals` give the exact expected values; `rack_svg(face="both", images=True)` parses and embeds `data:image/webp`, and with `base_url` the rear face links only the rear image; an inline Rackula layout and `tests/fixtures/rackula/media-server.rackula.yaml` (6 devices, no collisions) preview and apply without errors; all five rack templates apply to a new doc and to campus-demo; the campus-demo build contains `racks/rk-foh-front.svg`, `racks/rk-foh-rear.svg`, `racks/rk-foh.svg` and `racks/rk-foh.html`.

### 8.2 Performance targets

| Scenario | Target | Measured by |
| --- | --- | --- |
| Patch view, 150 devices / 600 cables, first render | ≤ 1500 ms desktop Chrome (M1-class); ≤ 2500 ms iPad (A12+) | `__pvStats.renderMs` (G7 asserts desktop) |
| Patch view drag | ≥ 50 fps; ≤ 16 ms per frame of JS on desktop | `__pvStats.lastDragFrameMs` + DevTools (QA) |
| Pan/zoom | ≥ 55 fps (single transform) | DevTools (QA) |
| `GET /api/v2/projects/<n>` for the 150/600 fixture | ≤ 200 ms server time (local) | T1 timing test (soft: warn above, fail above 1000 ms) |
| `POST …/changes` (10 ops) | ≤ 150 ms (local, excluding fsync) | T1 timing test (soft) |
| Overlay for RRC | ≤ 1.5 s cold, cached afterwards | T1 timing test (soft) |
| Build of campus-demo without PDF | ≤ 10 s | G10 (QA notes time) |
| DXF conversion, 50 000 entities | ≤ 5 s, ≤ 30 MB SVG | T1 synthetic test (soft) |
| App shell first load (cached) | ≤ 1.5 s to interactive on desktop | QA |

### 8.3 Accessibility basics

FR-A11Y-01…04 plus: every icon-only button has `aria-label`; form fields have `<label for>`; error text is linked with `aria-describedby`; the patch view offers the patch table as an equivalent non-graphical editor (WCAG alternative); zoom up to 200% keeps the shell usable.

### 8.4 Security checklist (QA verifies each)

1. No route serves a file outside its root (`..`, encoded `..`, absolute, symlink to outside — symlinks are resolved and rejected).
2. Uploads capped; filenames sanitized (`_safe_filename`), stored under random attachment ids.
3. SVG uploads sanitized; user files served with the restrictive CSP and `nosniff`.
4. CSRF rule enforced (multipart without `X-Fathom` → 403).
5. Passwords PBKDF2-SHA256 600k; constant-time comparisons for passwords, cookie signatures and Basic auth.
6. Session cookie flags (HttpOnly, SameSite=Lax, Secure on HTTPS, Path).
7. Roles enforced on every mutating route (T1 matrix test iterates the route table).
8. No secrets in responses, logs, OpenAPI, builds (`users.json`, `secret.key`, `FATHOM_LLM_API_KEY`).
9. Error bodies have no stack traces.
10. LLM requests only when configured; the assistant never executes model output; suggestions require a click.
11. Imports parse untrusted files with stdlib parsers only; XML parsed with `xml.etree.ElementTree` (no external entities resolved by default) and size limits (reject > 50 MB); DXF parser bounded (entity cap 500 000, block nesting ≤ 8, time budget 20 s).
12. Subprocesses (Chrome, rasterizers, ODA) invoked with argument lists (no shell), timeouts, temp dirs.

### 8.5 Browser matrix

Chrome (current) macOS/Windows/Android; Safari 15+ macOS; iOS/iPadOS Safari 15+ (16+ for best results); Firefox current (best effort, not gated).

---

## 9. Acceptance checklist

Legend: **A** = automated (file::test name prefix that MUST exist and pass), **M** = manual by QA (steps). Test names are prefixes; owners may add more tests.

| # | FR | Verify | How |
| --- | --- | --- | --- |
| 1 | FR-ROOM-01 | A | `test_model_v2.py::test_room_collections_validate` (fixture validates; room op round-trip) |
| 2 | FR-ROOM-02 | A | `tests/js/model-core.test.mjs` "filterDevices shared inventory" |
| 3 | FR-ROOM-03 | M | Open campus-demo, switch rooms; hash changes; patch view content changes |
| 4 | FR-ROOM-04 | M | Settings → add room "Chapel 2" → reload → in picker |
| 5 | FR-ROOM-05 | A+M | `model-core.test.mjs` "external ghost devices"; M: move a device, see ghost in old room |
| 6 | FR-ROOM-06 | M | Inventory grouped by location |
| 7 | FR-ROOM-07 | A | `test_api.py::test_viewer_room_maps` (3 rooms → 3 distinct maps) |
| 8 | FR-ROOM-08 | A | `patchview-core.test.mjs` "filter by system" |
| 9 | FR-VOC-01 | A | `test_model_v2.py::test_vocab_kinds` |
| 10 | FR-VOC-02 | A | `test_model_v2.py::test_vocab_media_v1_subset` |
| 11 | FR-VOC-03 | A | `test_model_v2.py::test_vocab_disciplines` |
| 12 | FR-VOC-04 | A | `test_api.py::test_meta_v1_and_v2` |
| 13 | FR-VOC-05 | M | Compare pill/wire colors with Appendix A on fixture |
| 14 | FR-VOC-06 | M | Connector datalist in inspector |
| 15 | FR-VOC-07 | A | `test_api.py::test_unknown_medium_is_warning` |
| 16 | FR-PORT-01 | A | `test_model_v2.py::test_port_validation` |
| 17 | FR-PORT-02 | A+M | `test_model_v2.py::test_device_level_cable`; M: header wire in patch view |
| 18 | FR-PORT-03 | A | `test_model_v2.py::test_port_expansion_vectors` and `model-core.test.mjs` "expandPortGroups vectors" |
| 19 | FR-PORT-04 | A | `model-core.test.mjs` "canConnect"; `test_model_v2.py::test_port_overuse_warning` |
| 20 | FR-PORT-05 | A | `test_assistant.py::test_passthrough_routing` |
| 21 | FR-PORT-06 | M | Bulk add 8 × Analog In |
| 22 | FR-PORT-07 | M | Videohub labels italic in patch view; doc unchanged (history shows no new revision) |
| 23 | FR-MIG-01 | A | `test_model_v2.py::test_migrate_rrc_valid` |
| 24 | FR-MIG-02 | A | `test_model_v2.py::test_load_signalflow_v1` |
| 25 | FR-MIG-03 | A | `test_model_v2.py::test_rrc_layout_identity` |
| 26 | FR-MIG-04 | A | `test_model_v2.py::test_v1_backup_written_once` |
| 27 | FR-MIG-05 | A | `test_exports.py::test_cli_migrate` |
| 28 | FR-MIG-06 | A | `test_api.py::test_v1_put_expressible_and_409` |
| 29 | FR-MIG-07 | A | `test_model_v2.py::test_migration_bundles_drums_neve1` |
| 30 | FR-PV-01 | M | Harness vs Knox (b) |
| 31 | FR-PV-02 | A | `test_frontend_smoke.py::test_patchview_harness` (DOM has 15 `path[data-cable]`) |
| 32 | FR-PV-03 | A+M | `patchview-core.test.mjs` "moveOps snaps"; M: drag + undo |
| 33 | FR-PV-04 | A+M | `model-core.test.mjs` "connectOps"; M: drag a wire, in→in refused |
| 34 | FR-PV-05 | A+M | `model-core.test.mjs` "repatchOps"; M: re-patch and delete |
| 35 | FR-PV-06 | M | Inline rename card + port; table updates |
| 36 | FR-PV-07 | M | Wheel/pinch/keys/fit; iPad pinch |
| 37 | FR-PV-08 | A | `model-core.test.mjs` "store undo/redo 20 steps" |
| 38 | FR-PV-09 | M | Keyboard-only connect |
| 39 | FR-PV-10 | A+M | `patchview-core.test.mjs` "buildScene filters"; M: chips |
| 40 | FR-PV-11 | A+M | `model-core.test.mjs` "addDeviceFromTemplateOps", "deleteDeviceOps"; M: add ATEM |
| 41 | FR-PV-12 | A | `patchview-core.test.mjs` "autoLayout no overlap on migrated RRC" |
| 42 | FR-PV-13 | M | Viewer login → no drags |
| 43 | FR-PV-14 | M | Assistant chip highlights |
| 44 | FR-PV-15 | A | `test_frontend_smoke.py::test_patchview_perf_150_600` |
| 45 | FR-PV-16 | M | Box select (P1) |
| 46 | FR-PV-17 | M | Routes toggle on RRC (P1) |
| 47 | FR-PV-18 | M | Context menu mouse + long-press |
| 47a | FR-PV-19 | A | `patch-frames-core.test.mjs` (rack frame, rack card + slot anchors, compression, lanes, fan-out, drop ops); `test_ui_pv_frames.py::RackCards` (collapse / expand / undo, member tap, real mouse drop onto a U slot, remove from rack, t and m); `test_patch_export.py::test_collapsed_rack_card` |
| 47b | FR-PV-20 | A | `patch-frames-core.test.mjs` (group ops, frames, rack card member); `test_ui_pv_frames.py::GroupFrames` (group, name, label drag moves members, Frames toggle, Shift+F10 menu, Ungroup); `test_patch_export.py::test_group_frames` |
| 47c | FR-PV-21 | A | `patch-frames-core.test.mjs` (system tabs, new / rename / set system ops); `test_ui_pv_frames.py::SystemTabs` (filter, URL, export link, keyboard, + and rename, phone width); `test_patch_export.py::test_system_filter`, `::test_patch_svg_route` |
| 47d | FR-PV-22 | A | `patch-frames-core.test.mjs` "collapsed I/O"; `test_ui_pv_frames.py::IoFolding` (collapse all, per-card toggle, expand all lifts the cap, `E`, d/t/m) |
| 47e | FR-PV-23 | A | `knox-current.test.mjs` (wirePath / wireDistance angles); `test_knox_current.py` (`?wires=angles`); `test_patch_export.py::AnglesFrames` (collapsed rack + system filter, Python = JS slot anchors); `test_ui_pv_frames.py::AnglesSystemRack` (d/m) |
| 48 | FR-PT-01 | A+M | `patchtable-core.test.mjs` "fixture blocks equal golden" (golden `tests/fixtures/patchtable-sunday.json`); M: vs Knox (c) |
| 49 | FR-PT-02 | M | Patch… from the table |
| 50 | FR-PT-03 | M | Label edit + remove, undo |
| 51 | FR-PT-04 | M | Split view live update |
| 52 | FR-PT-05 | A | `patchtable-core.test.mjs` "csv equals server" (compares to `tests/fixtures/patchtable-sunday.csv` produced by T1 from the server) and `test_api.py::test_schedule_patch_csv` |
| 53 | FR-PT-06 | A | `patchtable-core.test.mjs` "filters" |
| 54 | FR-PT-07 | M | Overlay rows on RRC (P1) |
| 55 | FR-PT-08 | A | `test_frontend_smoke.py::test_viewer_pages` (`/p/…/r/main/patch`) |
| 56 | FR-MAP-01 | A | `test_api.py::test_viewer_room_maps`; `test_compat.py::test_rrc_viewer_unchanged_structure` |
| 57 | FR-MAP-02 | A | `test_compat.py::test_rrc_key_label` |
| 58 | FR-MAP-03 | M | iPhone Safari tips |
| 59 | FR-MAP-04 | M | Groups & columns dialog |
| 60 | FR-MAP-05 | M | Highlight via assistant in Map view (P1) |
| 61 | FR-MAP-06 | A | `test_api.py::test_room_index_and_device_page` |
| 62 | FR-PLAN-01 | A+M | `test_api.py::test_floorplan_uploads` (png, jpg, svg, drawio, dxf; pdf if rasterizer); M: display |
| 63 | FR-PLAN-02 | A | `test_importers.py::test_drawio_compressed_and_plain` |
| 64 | FR-PLAN-03 | A | `test_importers.py::test_dxf_fixture` |
| 65 | FR-PLAN-04 | A | `test_security.py::test_svg_sanitize` |
| 66 | FR-PLAN-05 | A | `test_importers.py::test_pdf_rasterizer_and_fallback` (skip positive half if none) |
| 67 | FR-PLAN-06 | A | `test_api.py::test_dwg_415` |
| 68 | FR-PLAN-07 | A | `test_importers.py::test_oda_fake_converter` (P1) |
| 69 | FR-PLAN-08 | A+M | `floorplan-core.test.mjs` "markerOps"; M: drag markers |
| 70 | FR-PLAN-09 | M | iPad pinch on plan |
| 71 | FR-PLAN-10 | A+M | `floorplan-core.test.mjs` "calibrate 10 m"; M: measure tool |
| 72 | FR-PLAN-11 | A+M | `test_api.py::test_floorplan_hide_layers` (P1); M toggle |
| 73 | FR-PLAN-12 | M | Two plans in campus-demo main |
| 74 | FR-PLAN-13 | A | `test_exports.py::test_build_floorplan_svg_markers` |
| 75 | FR-RACK-01 | M | Create 12U rack |
| 76 | FR-RACK-02 | A | `rack-core.test.mjs` "fixture placement U10 left" |
| 77 | FR-RACK-03 | A | `test_frontend_smoke.py::test_rack_harness` |
| 78 | FR-RACK-04 | A+M | `rack-core.test.mjs` "fits refuses overlap"; M: drag/Alt-drop |
| 79 | FR-RACK-05 | A | `test_exports.py::test_validate_racks_overlap` |
| 80 | FR-RACK-06 | A | `test_exports.py::test_build_rack_svgs` |
| 81 | FR-CAB-01 | M | Inspector cable edits round-trip |
| 82 | FR-CAB-02 | A | `test_exports.py::test_assign_tags_fixture` (exact tags of FR-CAB-02) |
| 83 | FR-CAB-03 | A | `test_api.py::test_schedule_cables_csv_header` |
| 84 | FR-CAB-04 | A | `test_exports.py::test_label_sheet_counts` |
| 85 | FR-CAB-05 | A | `test_exports.py::test_bundle_members_rrc` (P1) |
| 86 | FR-CAB-06 | A | `test_importers.py::test_cable_csv_roundtrip` |
| 87 | FR-NET-01 | A | `test_model_v2.py::test_network_validation` |
| 88 | FR-NET-02 | A | `test_importers.py::test_dante_device_info_addresses` |
| 89 | FR-NET-03 | A | `test_exports.py::test_ip_duplicate_warning` |
| 90 | FR-NET-04 | A | `test_exports.py::test_mac_normalization` |
| 91 | FR-NET-05 | A | `test_exports.py::test_ip_switch_ports_campus` (P1) |
| 92 | FR-DMX-01 | A | `test_model_v2.py::test_dmx_range_warning` |
| 93 | FR-DMX-02 | A | `test_exports.py::test_dmx_overlap` |
| 94 | FR-DMX-03 | A | `test_importers.py::test_eos_overlay_dmx` |
| 95 | FR-DMX-04 | A | `test_exports.py::test_sacn_artnet_helpers` (P1) |
| 96 | FR-LIB-01 | A | `test_importers.py::test_library_count_and_valid` |
| 97 | FR-LIB-02 | A | `test_importers.py::test_template_schema` |
| 98 | FR-LIB-03 | A+M | `test_api.py::test_library_search_rio`; M: picker |
| 99 | FR-LIB-04 | A | `test_api.py::test_custom_template_precedence` |
| 100 | FR-LIB-05 | A | `test_importers.py::test_apply_template_idempotent` |
| 101 | FR-INV-01 | M | Inventory fields round-trip |
| 102 | FR-INV-02 | M | Bulk status = one undo |
| 103 | FR-INV-03 | A+M | `test_api.py::test_file_upload_download`; M: iPad photo |
| 104 | FR-INV-04 | A | `test_api.py::test_schedule_inventory_csv` |
| 105 | FR-INV-05 | M | Quick filters (P1) |
| 106 | FR-PLN-01 | A | `test_exports.py::test_build_state_as_built` |
| 107 | FR-PLN-02 | M | Planned dashed |
| 108 | FR-PLN-03 | A | `test_exports.py::test_bom_fixture_total` |
| 109 | FR-PLN-04 | M | Mark installed (P1) |
| 110 | FR-AST-01 | M | Open/close panel |
| 111 | FR-AST-02 | A | `test_assistant.py::test_livestream_no_audio` |
| 112 | FR-AST-03 | A+M | `test_assistant.py::test_suggestion_ops`; M: Yes adds note |
| 113 | FR-AST-04 | A | `test_assistant.py::test_trace_question_tv` |
| 114 | FR-AST-05 | A | `test_assistant.py::test_locate_spare` (P1) |
| 115 | FR-AST-06 | M | Chip selects/highlights |
| 116 | FR-AST-07 | A | `test_assistant.py::test_llm_stub_and_unconfigured` |
| 117 | FR-AST-08 | A | `test_assistant.py::test_unresolved_suggestions` |
| 118 | FR-AST-09 | A | `test_assistant.py::test_cli_ask` |
| 119 | FR-TRC-01 | A | `test_assistant.py::test_port_graph_edges` |
| 120 | FR-TRC-02 | A | `test_assistant.py::test_discipline_filter_video` |
| 121 | FR-TRC-03 | A | `test_assistant.py::test_path_text_rule` |
| 122 | FR-TRC-04 | A | `tests/test_fathom.py` (frozen) + `test_assistant.py::test_cli_trace_port` |
| 123 | FR-TRC-05 | A | `patchview-core.test.mjs` "traceLocal downstream audio" (exact cable set) |
| 124 | FR-SRCH-01 | A | `test_assistant.py::test_search_ip` |
| 125 | FR-SRCH-02 | A+M | `test_ui_search.py` (dropdown keyboard and recents at d, tablet network hit, phone full screen, categories and no results, viewer drafts, inventory target), `test_ui_shell.py::test_search_palette_keyboard`, `search-core.test.mjs`; M: palette keyboard |
| 126 | FR-SRCH-03 | A | `model-core.test.mjs` "searchLocal"; `search-core.test.mjs` (`augmentLocal`); `test_ui_search.py::test_offline_fixture_and_inventory_target` |
| 127 | FR-SRCH-04 | A | `test_assistant.py::test_search_ranking`, `model-core.test.mjs` "searchLocal ranking", `test_search_kinds.py` (network kind order, fields, `kinds=network`, `status` on every hit, ranking unchanged) |
| 128 | FR-HIST-01 | A | `test_api.py::test_history_entries` |
| 129 | FR-HIST-02 | A | `test_api.py::test_restore_revision` |
| 130 | FR-HIST-03 | A | `test_api.py::test_put_requires_if_match` |
| 131 | FR-HIST-04 | A | `test_api.py::test_stale_put_rebase_and_conflict` |
| 132 | FR-HIST-05 | A | `test_api.py::test_changes_rebase_and_conflict` |
| 133 | FR-HIST-06 | M | Two tabs conflict UI |
| 134 | FR-HIST-07 | A | `test_api.py::test_history_diff` (P1) |
| 135 | FR-HIST-08 | A | `test_model_v2.py::test_history_snapshots_every_25` |
| 136 | FR-USER-01 | A | `test_security.py::test_role_matrix` |
| 137 | FR-USER-02 | A | `test_security.py::test_password_hash_format` |
| 138 | FR-USER-03 | A | `test_security.py::test_session_cookie_flags_and_epoch` |
| 139 | FR-USER-04 | A | `test_security.py::test_basic_auth_users_and_env` |
| 140 | FR-USER-05 | A | `test_security.py::test_auth_off_is_admin` |
| 141 | FR-USER-06 | A | `test_security.py::test_public_view` |
| 142 | FR-USER-07 | A | `test_security.py::test_cli_user_commands` |
| 143 | FR-USER-08 | M | Admin users UI |
| 144 | FR-USER-09 | A | `test_api.py::test_share_links` (P1) |
| 145 | FR-USER-10 | A | `test_security.py::test_login_throttle` (P1) |
| 146 | FR-MOB-01 | A+M | `tests/_ui.py` `SIZES` d 1280×900, t 820×1180 (touch), m 390×844 (touch); the `test_ui_*.py` suites check their layouts at these sizes; `test_ui_shell.py::test_sections_and_tab_bar`, `::test_no_page_hscroll_on_any_view`, `test_ui_drawer.py` (docked/sheet/full); M: three viewport sizes |
| 147 | FR-MOB-02 | M | iPad editing walkthrough |
| 148 | FR-MOB-03 | M | Phone viewer walkthrough |
| 149 | FR-MOB-04 | A+M | `test_api.py::test_manifest`; M: DevTools manifest pane |
| 150 | FR-MOB-05 | M | Offline reload on localhost |
| 151 | FR-MOB-06 | M | Make available offline → offline device page |
| 152 | FR-MOB-07 | M | §6.11 checklist |
| 153 | FR-MOB-08 | A+M | `api.test.mjs` "ChangeQueue persists and flushes" (fake fetch + fake storage); M: DevTools offline |
| 154 | FR-EXT-01 | A | `test_importers.py::test_plugin_dir_registers` |
| 155 | FR-EXT-02 | A | `test_importers.py::test_plugin_api` |
| 156 | FR-EXT-03 | A | `test_assistant.py::test_extra_checklist_dir` |
| 157 | FR-EXT-04 | A | `test_api.py::test_openapi_covers_routes` |
| 158 | FR-EXT-05 | A | `test_importers.py::test_cli_plugins` |
| 159 | FR-EXP-01 | A | `test_exports.py::test_build_layout_campus` |
| 160 | FR-EXP-02 | A | selftest (G3) + `test_exports.py::test_v1_artifacts` |
| 161 | FR-EXP-03 | A | `test_api.py::test_build_rooms_subset` |
| 162 | FR-EXP-04 | A | `test_exports.py::test_qr_public_url_branches` |
| 163 | FR-EXP-05 | A | `test_exports.py::test_report_pdf` (skip without Chrome; P1) |
| 164 | FR-QR-01 | A | `test_exports.py::test_qr_vectors` and `test_qr_rs_selfcheck` |
| 165 | FR-QR-02 | A | `test_api.py::test_qr_endpoint` |
| 166 | FR-IMP-01 | A | `test_importers.py::test_legacy_overlay_rrc` |
| 167 | FR-IMP-02 | A | `test_importers.py::test_dante_device_info_addresses` |
| 168 | FR-IMP-03 | A | `test_importers.py::test_eos_csv` |
| 169 | FR-IMP-04 | A | `test_importers.py::test_usitt_ascii` |
| 170 | FR-IMP-05 | A | `test_importers.py::test_lightwright_text` |
| 171 | FR-IMP-06 | A | `test_importers.py::test_lighting_contribution_matching` |
| 172 | FR-IMP-07 | A | `test_importers.py::test_videohub_dump` |
| 173 | FR-IMP-08 | A | `test_importers.py::test_generic_csv_preview` |
| 174 | FR-IMP-09 | A | `test_importers.py::test_atem_xml` (P2; skip if importer absent) |
| 175 | FR-IMP-10 | M | Imports view walkthrough incl. Promote |
| 175a | FR-IMP-11 | A | `test_importers.py::MagicQ` |
| 175c | FR-IMP-14..18 | A | `test_doc_import.py`, `test_ui_doc_import.py`, `tests/js/doc-import-core.test.mjs` |
| 175b | FR-IMP-12 | A | `test_importers.py::CsvTemplates::test_template_download_edit_upload_roundtrip`, `GenericCsv::test_generic_csv_row_validation` |
| 176 | FR-SEC-01 | A | `test_security.py::test_path_traversal` |
| 177 | FR-SEC-02 | A | `test_security.py::test_body_caps` |
| 178 | FR-SEC-03 | A | `test_security.py::test_csrf_rule` |
| 179 | FR-SEC-04 | A | `test_security.py::test_security_headers` |
| 180 | FR-SEC-05 | A | `test_security.py::test_user_file_headers` |
| 181 | FR-SEC-06 | A | `test_security.py::test_no_secrets_exposed` |
| 182 | FR-SEC-07 | A | `test_security.py::test_concurrent_changes_lock` |
| 183 | FR-SEC-08 | A | `test_security.py::test_500_has_no_trace` |
| 184 | FR-A11Y-01 | M | Keyboard pass |
| 185 | FR-A11Y-02 | A+M | `test_frontend_smoke.py::test_aria_landmarks` (roles/labels present in dumped DOM); M: VoiceOver |
| 186 | FR-A11Y-03 | M | Contrast spot check |
| 187 | FR-A11Y-04 | M | Reduced motion |
| 188 | FR-UX-01 | M | Top bar states incl. offline/conflict |
| 189 | FR-UX-02 | A | `test_frontend_smoke.py::test_deep_link_selection` (`?sel=device:atem-mini` → inspector shows "ATEM Mini") |
| 190 | FR-UX-03 | A | `test_frontend_smoke.py::test_view_error_card` (app with `?debug_missing_view=racks` renders the error card; W5 implements this debug switch) |
| 191 | FR-UX-04 | M | Inspector fields |
| 192 | FR-UX-05 | M | Autosave off/on |
| 193 | FR-UX-06 | M | New project, settings, JSON view |
| 194 | FR-UX-07 | M | Admin views |
| 195 | FR-UX-08 | M | Theme |
| 196 | §2.3 compat | A | `tests/test_fathom.py` (frozen), `test_compat.py::test_public_v1_functions_exist`, `test_compat.py::test_py39_forbidden_syntax` (scans `fathom/**/*.py` with `ast` for `match`, PEP 604 unions in runtime positions, `zip(strict=)`, top-level `tomllib`) |
| 197 | FR-UX-09 | A | `test_ui_shell.py::test_sections_and_tab_bar`, `::test_nav_memory`, `::test_section_menu_lists_views`, `::test_legacy_project_url_lands_on_home`, `::test_empty_view_canonicalizes_to_home_and_keeps_selection`; `router-core.test.mjs`, `router-contract.test.mjs` |
| 198 | FR-UX-10 | A | `test_ui_entity.py` (sticky/compact header, tab links, arrow keys, overflow menu, unknown tab/id), `test_ui_pdev.py`, `test_ui_proom.py`, `test_ui_rk.py` (default tab replaced, tab click pushes, reload keeps the tab, explorer width persists, three sizes); `entity-core.test.mjs` |
| 199 | FR-UX-11 | A | `test_ui_datatable.py` (URL state survives reload, storage restores sort/filters, pagination and `pg`, column chooser and density, CSV of filtered rows, select-all across pages, sticky `th[scope]`, phone columns and cards, 20 000 rows); `datatable-core.test.mjs`, `datatable-contract.test.mjs` |
| 200 | FR-UX-12 | A | `test_ui_drawer.py` (modes at three sizes, Esc order, relayout, reduced motion, modal dialog above the drawer), `test_ui_ins.py` (`sec` round trip, index chips, collapse state per kind, port and cable drawer order), `test_ui_shell.py::test_deep_link_opens_drawer`, `::test_drawer_closed_shows_selection_bar`, `::test_canvas_selection_below_lg_keeps_drawer_closed`; `drawer-core.test.mjs` |
| 201 | FR-UX-13 | A | `test_ui_home.py` (three sizes, room chips, every card link mounts its view, project cards, recents order, empty project); `home-core.test.mjs`, `home-contract.test.mjs` |
| 202 | FR-UX-14 | A | `test_ui_feedback.py`, `test_ui_states_shell.py`, `test_ui_states_entity.py`, `test_ui_states_lists.py`, `test_ui_states_canvas.py`, `test_ui_states_admin.py`; `feedback-core.test.mjs`, `feedback-contract.test.mjs` |
| 203 | FR-UX-09…14 | A | `tests/test_ui_acceptance.py` (written by QA in wave 4): end-to-end acceptance of FR-UX-09…14 |
| 204 | FR-AIM-20..23 | A | `test_ui_aim_phase2.py::test_1` on the demo seed: the kit with 4 handhelds and 6 × XLR-25 checks out in one action and all 4 mics are out; returning 3 mics and 5 XLR marks the fourth Missing and issues 1 XLR-25 from the store (ledger `ref {kit}`) |
| 205 | FR-AIM-60..63 | A | `test_ui_aim_phase2.py::test_2`: 10 expected, 8 scanned plus 1 from another room, one out → 8 audited, 1 moved here, 1 marked Missing, 1 shown as out (never marked) |
| 206 | FR-AIM-50..52 | A | `test_ui_aim_phase2.py::test_3`: a lamp change issues 1 HPL-575 (ledger `ref {maintenance}`) and resets lamp hours to 0 |
| 207 | FR-AIM-70..72, FR-AIM-110..113 | A | `test_ui_aim_phase2.py::test_4`: the support contract and licence ending in 25 days show in the tiles' 30-day counts and in the next digest; the volunteer gets only a borrower reminder, with no costs |
| 208 | FR-AIM-12 | A | `test_ui_aim_phase2.py::test_5`: the booth rack shows its elevation; a 2U unit is not offered over an occupied U and `PATCH rack_u` there is 409 `rack_overlap` |
| 209 | FR-USER-20..24 | A | `test_ui_aim_phase2.py::test_6`: an admin without MFA is held on enrolment (even when opening `/assets`); the next sign-in asks for the code |
| 210 | FR-USER-25..29 | A | `test_ui_aim_phase2.py::test_7` against `tests/_fake_idp.py`: an existing user signs in with the provider and is linked; an unknown user is refused |

---

## 10. Research notes (with citations)

Research done 2026-10-20 by web search and vendor documentation. Each note states what we learned and the decision it drove.

### 10.1 AV design & documentation tools

- **D-Tools System Integrator / Cloud**: engineering drawings (line diagrams, plan views with DWG import, rack elevations, schematics) synchronized with the BOM, "draw-first" BOM generation, port-level interconnect schematics in D-Tools Cloud, title blocks, and installation reports including wire checklists and wire labels by head end / location / wire number on 21-up label sheets. → One model drives drawings + BOM (§1.1), port-level cables (FR-PORT), label sheets with configurable grids (FR-CAB-04). Sources: https://www.d-tools.com/system-integrator-features , https://www.d-tools.com/system-integrator , https://www.d-tools.com/system-design , https://docs.d-tools.com/en/articles/9220891-wire-labels , https://docs.d-tools.com/en/collections/9259789-installation-reports
- **Stardraw Design 7.4**: block schematics with rubber-banding cables, auto-incrementing cable labels, start/middle/end labels, cable schedules exported to Excel (start product, start port, labels, end port, end product), cables grid view with editing, layers for Audio/Video/Control/Power/Lighting, rack layouts front/rear/side on a 1 RU grid, DWG/DXF import R12–2018. → Disciplines incl. power and control (Appendix A.3), cable schedule columns (§5.8.2), front/rear rack views (FR-RACK-03). Sources: https://stardraw.com/sd7/features/modules/blockschematic , http://blob.stardraw.com/www/products/stardrawdesign7_4/help/Cable_Schedule.htm , https://www.stardraw.com/sd7/features/modules/racklayout , https://stardraw.com/sd7/features/utilities/dwgimportexport , https://www.stardraw.com/sd7/overview
- **XTEN-AV X-DRAW / X-DOC**: line schematics and signal flow, rack elevations with RU assignment from the BOM, floor plans (upload AutoCAD drawings, place products which then join the BOM), multiple drawing tabs per project, cable schedules from connections, design ZIP export (BOM, cable schedule, schematics, rack layout, floor plans), mobile viewing of signal flow. → Multiple rooms/views per project (FR-ROOM), floor-plan markers tied to devices (FR-PLAN-08), zip package (§5.9). Sources: https://knowledgebase.xtenav.com/en-us/article/what-is-the-difference-between-x-draw-x-doc-and-x-pro-1ieqec4/ , https://knowledgebase.xtenav.com/en-us/category/x-draw-1w51sk9/ , https://xtenav.com/blog/commercial-av-installation-documentation/ , https://knowledgebase.xtenav.com/en-us/article/how-can-i-create-a-rack-elevation-based-on-the-bom-10qwkk5/
- **designMACHINE (Simply Reliable)**: auto-generated wiring diagrams, cable schedules with wire numbers at both ends, labels, IP address schedule, BOM, floor plans (drag a room's products onto the print), as-builts imported from Control4/Crestron/Savant projects; J-STD-710 symbols. → IP schedule (FR-NET), both-end labels (FR-CAB-04); control-system as-built import on the roadmap (§2.2). Sources: https://www.simplyreliable.com/designmachine/ , https://www.simplyreliable.com/faq/ , https://www.simplyreliable.com/design-systems-minutes-not-hours-days/
- **Knox (knoxav.com)** — interaction reference: patch view of device cards with numbered port rows and colored wires ("Drag gear · re-patch wires · rename anything"), patch table per device with "Patch…" placeholders and "Live — edits update the map above", a "Knox Helper" that traces the stream path and offers "Update the map?", and per-map sharing with Owner/Editor/Viewer roles. → FR-PV, FR-PT, FR-AST, FR-USER, share links (FR-USER-09). Source: https://knoxav.com

### 10.2 Standards & practice (AVIXA / CEDIA)

- **ANSI/INFOCOMM J-STD-710 (CEA/CEDIA-2039)** standardizes architectural floor-plan and reflected-ceiling-plan **symbols** for AV/control; it is not a cable-labeling standard. → Floor-plan markers with discipline color now; J-STD-710 symbol set is a possible later marker style. Sources: https://webstore.ansi.org/preview-pages/ANSI/preview_ANSI+J-STD-710-2015.pdf , https://www.avixa.org/resources/standards/av-control-architectural-drawing-symbols
- **AVIXA F501.01:2015 Cable Labeling for Audiovisual Systems**: each cable has a human-readable alphanumeric **unique identifier** defined by the project's scheme, on the first row nearest the connector, with a consistent number of digits; optional prefix/suffix (signal type, room…); optional secondary source-to-destination data; same identifier at both ends; machine-readable codes optional. Georgia Tech's AV standard uses `X###` with type letters (A audio, V video, C control, S speaker, N network, U USB). → Tag pattern `{D}-{n:03}` with discipline letters, both-end labels with FROM → TO row, optional QR (FR-CAB-02/04, §4.8). Sources: https://www.avixa.org/resources/standards/cable-labeling-for-av-systems , https://pdfcoffee.com/download/cable-labeling-working-draft-for-town-hall-pdf-free.html , https://standards.avservices.gatech.edu/standards/audiovisual_standard/
- **EIA-310**: 1 RU = 1.75 in (44.45 mm); 19-in racks; AVIXA F502.01/F502.02 cover rack building/planning. → `u`/`height` integer RU model, half-width side (FR-RACK-02). Sources: https://www.racksolutions.com/news/data-center-optimization/eia-310-definition/ , https://aeonstech.com/blogs/aeons-blogs/standard-rack-and-eia-310

### 10.3 Lighting

- **ETC Eos exports**: USITT ASCII (`.asc`, optional manufacturer data, comma delimiter, mixed-case keywords) and CSV (block format `START_<X>`/`END_<X>` with a title row; community-documented columns include `CHANNELS: CHANNEL FIXTURE_TYPE ADDRESS LABEL PROPORTION CURVE` and `FIXTURES: FIXTURE_TYPE_NAME FIXTURE_TYPE_MANUFACTURER … PARAMETER_ADDRESS_OFFSET …`). Eos also imports Lightwright text patches (Channel, Address, Type, Fixture Type headers). → FR-IMP-03/04/05. Sources: https://www.etcconnect.com/WebDocs/Controls/EosFamilyOnlineHelp/en/Content/05_Show_Files/Exporting_Show_Data.htm , https://support.etcconnect.com/ETC/Consoles/Eos_Family/Software_and_Programming/Importing_and_Exporting_CSV_Files_for_Eos , https://community.etcconnect.com/control_consoles/eos-family-consoles/f/eos-family/25263/is-there-a-document-listing-all-the-targets-lists-and-other-types-that-are-exported-in-the-csv-export-file , https://support.etcconnect.com/ETC/Consoles/Eos_Family/Software_and_Programming/CSV_Importing_and_Exporting_for_Pixel_Maps , https://www.manula.com/manuals/avld/mla/131/en/topic/import-export-eos-patch
- **USITT ASCII 3.0**: `PATCH page chan<dim@level …`; page required (1 when no pages); delimiters tab, space and `, / ; < = > @` are interchangeable; keywords unique in 10 chars; `ENDDATA`; `$`/`$$` manufacturer records. → FR-IMP-04 parser rules. Sources: http://moicestpilou.free.fr/export/ASCII-protocol.pdf , http://westsidesystems.com/alq/sample.html , https://support.etcconnect.com/ETC/Consoles/Eos_Family/Software_and_Programming/Eos_Family_USITT_ASCII_Import
- **grandMA3**: patch export is grandMA3 XML (`/gma3_library/patch`) or **MVR**; CSV only via third-party plugins (e.g. ma3.tools PatchExporter). → MVR (open, zip + XML) is the right future path (§2.2) rather than MA XML now. Sources: https://help.malighting.com/grandMA3/2.5/HTML/patch.html , https://help.malighting.com/grandMA3/2.5/HTML/keyword_export.html , https://www.ma3.tools/Exporters/Patch/
- **MVR / GDTF (DIN SPEC 15801/15800)**: `.mvr` zip with `GeneralSceneDescription.xml`; `Fixture` nodes carry `FixtureID`, `UnitNumber`, `GDTFSpec`, `GDTFMode`, and `Addresses/Address break="0"` as absolute or `Universe.Address`. → Roadmap importer maps onto `device.dmx`. Sources: https://github.com/mvrdevelopment/spec/blob/main/mvr-spec.md , https://www.gdtf.eu/mvr/mvr-spec/file-format-definition/
- **Lightwright / Vectorworks Spotlight**: shared fields Unit Number, Channel, Dimmer, Universe, Address (absolute), Position, Purpose, Color, Instrument Type; Lightwright links Address, Universe and "u/a" forms. → FR-IMP-05 header synonyms and address forms. Sources: https://www.lightwright.com/docs/user-guide/14-external-integration/01-vectorworks.html , https://www.lightwright.com/lightwright-6/support/addresses , https://lw-static-assets.s3.amazonaws.com/assets/pdf/LW6_Reference_Manual.pdf
- **sACN (ANSI E1.31) & Art-Net 4**: sACN universes 1–63999 on UDP 5568, multicast `239.255.<hi>.<lo>` (universe 300 → 239.255.1.44); Art-Net 4 15-bit Port-Address Net(7)/Sub-Net(4)/Universe(4), 0–32767 (0 deprecated), counting from 0. → `dmx.universe` 1–63999 and FR-DMX-04 helpers. Sources: https://art-net.org.uk/downloads/art-net.pdf , https://www.dmxdesktop.com/guides/what-is-sacn , https://www.cuesync.live/docs/connect/art-net-and-sacn
- **Console/fixture port counts** used in Appendix E: ETC Ion Xe 20 has four DMX/RDM 5-pin ports and two Gigabit RJ45; Eos Apex has an I/O Garage (Gadget II, 2 DMX each), four etherCON PoE++ ports and two SFP+. Sources: https://www.etcconnect.com/Products/Consoles/Eos-Consoles/Ion-Xe/Tech-Specs.aspx , https://www.etcconnect.com/Products/Consoles/Eos-Consoles/Apex/Tech-Specs.aspx , https://www.christielites.com/file_uploads/Eos_Apex_10_Datasheet_revA.pdf

### 10.4 Video

- **Vectorworks** (`.vwx`, also `.vwxp` / `.vwxw`): a proprietary, versioned binary with no public specification; the SDK (VectorScript / Python) runs only inside Vectorworks. → Not parsed. Worksheets (equipment, Spotlight instrument summaries, ConnectCAD schedules) export as Excel or CSV (*Export Worksheet…*), sheet layers as PDF (*Export PDF…*); both import through FR-IMP-14.
- **ChamSys MagicQ**: the `.shw` show file is proprietary and undocumented (header `\ MagicQ Show File. Chamsys Ltd.`); the patch leaves the console as a head-list CSV — Patch → View Heads → File → Print Window → Create CSV (user-selected columns), or in older versions Patch → View Chans → EXPORT HEADS with fixed columns `Headno, Headname, Dmxno, Headtype, Gel, Pinv, Tinv, Swap` (`Dmxno` `1-001`). IMPORT HEADS documents the accepted heading synonyms and `,`/`;` delimiter detection; MagicQ imports MVR but does not export it. → FR-IMP-11. Sources: https://docs.chamsys.co.uk/magicq/1.9.9.x/manual/patching.html , https://secure.chamsys.co.uk/docs/magicq/manual/system_management.html , https://squaresmile.de/help/lighting-watchdog/magicq
- **Blackmagic Videohub Ethernet Protocol v2.3**: text protocol on TCP 9990, blocks with an ALL-CAPS header and colon terminated by a blank line (`VIDEOHUB DEVICE:`, `INPUT LABELS:`, `OUTPUT LABELS:`, `VIDEO OUTPUT ROUTING:`, monitoring/serial/lock/status blocks), zero-based port numbers, clients must ignore unknown blocks/lines. → FR-IMP-07 parses a saved dump; live polling is roadmap. Sources: https://documents.blackmagicdesign.com/DeveloperManuals/VideohubEthernetProtocol.pdf , https://documents.blackmagicdesign.com/DeveloperManuals/VideohubDeveloperInformation.pdf
- **ATEM**: ATEM Software Control saves switcher state as XML; inputs have a 20-char long name, 4-char short name and port type (SDI/HDMI/…). ATEM 1 M/E Constellation HD: 10 × 3G-SDI in, 6 × 3G-SDI out, USB-C webcam out, 2 × ¼" TRS audio in. → FR-IMP-09 (P2) and Appendix E. Sources: https://docs.openswitcher.org/commands/hardware.html , https://www.avned.nl/avned-uploads/handleiding/user-manual-atem-constellation_Engels.pdf , https://www.blackmagicdesign.com/products/atemconstellation/techspecs
- **Ross Ultrix**: source/destination tables export/import as `.xlsx` in DashBoard 6.0+ (no CSV); copy/paste to a spreadsheet works. → Use the generic CSV importer (user saves the sheet as CSV); no native Ultrix importer now. Sources: https://rossvideo.community/discussion/exporting-ultrix-db , https://documentation.rossvideo.com/files/Manuals/Routers/Ultrix/User%20Guides/Ultrix%20and%20Ultricore%20Database%20Guide.pdf
- **Interfaces**: SDI rates (ST 259 SD, ST 292 HD, ST 424 3G, ST 2081 6G, ST 2082 12G), HDMI 1.4/2.0/2.1, DisplayPort, HDBaseT, NDI/NDI HX, SMPTE ST 2110. → Media `sdi, hdmi, displayport, hdbaset, fiber, ndi, st2110` with `carries` (Appendix A.2). Sources: https://coolaboolatech.com/mediaserver/standards/ , https://www.smpte.org/standards/st2110 , https://the-audio-video-company.com/education/networking/av-over-ip

### 10.5 Audio networks beyond Dante

- **Dante Controller Device Info** shows device name, model, versions, Primary/Secondary Address and link speeds (no MAC); no native CSV export — users copy the table; Dante Domain Manager shows primary/secondary IPs per device. → FR-IMP-02 reads the pasted table's address columns. Sources: https://dev.audinate.com/GA/dante-controller/userguide/webhelp/content/device_info_view.htm , https://dev.audinate.com/GA/ddm/userguide/1.7/webhelp/content/ui_device_details.htm , https://www.reddit.com/r/audinate_dante/comments/1k1klet/data_export/
- **AES67 / Milan-AVB / Q-SYS**: L-Acoustics LA7.16i takes Milan-AVB or AES67 on two etherCON ports plus one AES3/analog aux input, 16 outputs on 8 terminal blocks; Q-SYS Designer has no design-inventory CSV export (Core Manager bulk configuration CSV covers MAC/IP), inventory available via Lua `Design.GetInventory`. → Media `aes67`, `avb`, `qlan`; Q-SYS import is roadmap; generic CSV covers Q-SYS bulk CSV columns. Sources: https://www.l-acoustics.com/products/la7-16i/ , https://help.qsys.com/Content/Core_Manager/System_Management/Bulk_Peripheral_Management.htm , https://help.qsys.com/Content/Control_Scripting/Using_Lua_in_Q-Sys/Design.htm , https://www.qscaudio.com/resource-files/applicationguides/systems/q_qsg_sys_dn_qsys_aes67.pdf
- **Shure Wireless Workbench**: inventory report exports PDF/CSV (headers undocumented); coordination report CSV and native `.shw`/`.cws` XML are undocumented but readable. → Roadmap; generic CSV handles flat exports. Sources: https://content-files.shure.com/Pubs/WWB/en-US/en-US/reports.html , https://github.com/allansargeant/wsm-wwb-bridge
- **Port counts** used in Appendix E: Yamaha DM7 (32 in / 16 out, Dante 144×144, AES 2 in/2 out), DM7 Compact (16/16), TF-Rack (16 mic/line + stereo RCA, 16 outs, NY64-D slot), Rio3224-D2 (32/16 + 8 AES out, 5U) and Rio1608-D2 (16/8, 3U), SQ-5 (16 XLR in, talkback, 12 XLR + 2 TRS out, AES out, SLink), AR84 (8 in, 4 out, dSnake). Sources: https://usa.yamaha.com/products/proaudio/mixers/dm7/specs.html , https://usa.yamaha.com/products/proaudio/mixers/tf-rack/specs.html , https://usa.yamaha.com/products/proaudio/interfaces/r_series_adda_2/specs.html , https://www.allen-heath.com/content/uploads/2023/05/SQ-5-Technical-Datasheet_G.pdf , https://support.allen-heath.com/hc/en-gb/articles/40221963830161-AR84-Getting-Started-Guide
- **Extron IPCP Pro 350**: 1 × RS-232/422/485, 2 × RS-232, 2 × IR/serial, 4 relays, 4 digital I/O, eBUS, 3-port LAN switch. Source: https://www.it-revolutions.com/wp-content/uploads/2022/09/IPCP_Pro_350_datasheet.pdf

### 10.6 Floor-plan formats

- **Draw.io**: a `.drawio` file is `<mxfile>` with one `<diagram>` per page holding either an `<mxGraphModel>` child or compressed text = Base64(raw DEFLATE(encodeURIComponent(xml))); Python decode `urllib.parse.unquote(zlib.decompress(base64.b64decode(t), -15).decode())`; new files are uncompressed by default. → FR-PLAN-02, Appendix D.1 fixture (verified round-trip). Source: https://github.com/jgraph/drawio/wiki/File-Format
- **DXF**: ASCII group-code/value pairs; sections HEADER, TABLES (LAYER), BLOCKS, ENTITIES; LWPOLYLINE codes 90/70/10/20/42 (bulge); INSERT 2/10/20/41/42/50/70/71; `$INSUNITS` code 70 (0 unitless, 1 in, 2 ft, 4 mm, 5 cm, 6 m …). → FR-PLAN-03 subset. Sources: https://damassets.autodesk.net/content/dam/autodesk/www/developer-network/platform-technologies/autocad-dxf-archive/acad_r12_dxf.pdf , https://help.autodesk.com/cloudhelp/2023/ENU/AutoCAD-DXF/files/GUID-748FC305-F3F2-4F74-825A-61F04D757A50.htm , https://documentation.help/AutoCAD-DXF/WS1a9193826455f5ff18cb41610ec0a2e719-7a04.htm , https://images.autodesk.com/adsk/files/autocad_2012_pdf_dxf-reference_enu.pdf
- **DWG**: closed, version-fragmented binary; no reliable pure-Python reader; the practical route is the free ODA File Converter (`<inDir> <outDir> <ver> DXF <recurse> <audit> <filter>`, Qt app needing `xvfb-run -a` headless, exit code unreliable — verify the output file). → FR-PLAN-06/07, roadmap for native DWG. Sources: https://www.opendesign.com/guestfiles/oda_file_converter , https://www.cad-gis-bim-interop.org/python-parsing-geometry-extraction/pydwg-integration/batch-converting-dwg-to-dxf-with-oda-file-converter/
- **PDF**: headless Chrome (old and `--headless=new`) does **not** render PDFs to screenshots (it treats them as downloads); rasterize with poppler `pdftoppm`, MuPDF `mutool`, Ghostscript, or macOS `sips`. **This overrides the brief's "PDF via Chrome" idea** (decision D-03). Sources: https://github.com/puppeteer/puppeteer/issues/1872 , https://developer.chrome.com/docs/automation-and-testing/headless-cli
- **SVG**: scripts and external references in user SVG are an XSS vector when served same-origin; display via `<img>` (no script execution) plus sanitization and a sandbox CSP. (Design decision; standard web-security practice.)

### 10.7 Mobile / PWA

- iOS/iPadOS Safari reads `name`, `short_name`, `start_url`, `scope`, `display: standalone`, `id`, `theme_color`; `icons` only without `apple-touch-icon`; no `background_color` splash; manifest changes don't update existing installs; since iOS 26 every Home Screen site opens as a web app by default; Home Screen app storage is isolated from Safari (cookies copied at install); eviction is LRU under pressure; `navigator.storage.persist()` helps. → FR-MOB-04/05, offline-manifest prefetch, apple-touch-icon. Sources: https://progressivewebapps.com/platforms/ios-safari/ , https://webkit.org/blog/17333/webkit-features-in-safari-26-0/ , https://webkit.org/blog/14403/updates-to-storage-policy/ , https://openpwa.net/reference/storage/home-screen-storage-isolation/
- Service worker scope = its URL path; register at the app root. Service workers require a secure context (HTTPS or localhost) — a LAN `http://192.168…` deployment gets no offline mode (documented in-app). Source: https://web.dev/learn/pwa/service-workers
- Touch: `touch-action: none` only on custom canvases; iOS Safari additionally needs `gesturestart/gesturechange/gestureend` `preventDefault()` and non-passive `touchmove` when two touches are active; pointer events with capture; reset on `pointercancel`; `100dvh` instead of `100vh`. → §6.11. Sources: https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/touch-action , https://le.land/blog/ios-mobile-web-meta/ , https://github.com/byronjohnson/litelight/issues/5 , https://github.com/tldraw/tldraw/blob/c8a2902d/packages/editor/src/lib/hooks/useGestureEvents.ts

### 10.8 Assistant & security primitives

- OpenAI-compatible Chat Completions (`POST /v1/chat/completions`, `model` + `messages`, response `choices[0].message.content`) is implemented by Ollama (`http://localhost:11434/v1`) and LM Studio (`http://localhost:1234/v1`) as well as hosted APIs → one stdlib `urllib` client covers local and cloud models (FR-AST-07). Sources: https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx , https://beta.lmstudio.ai/docs/developer/openai-compat/chat-completions , https://developers.openai.com/api/reference/resources/chat/
- Password storage: OWASP recommends PBKDF2-HMAC-SHA256 with ≥ 600 000 iterations when Argon2id/scrypt are unavailable (stdlib has `hashlib.pbkdf2_hmac`). → FR-USER-02. Source: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
- QR encoding (ISO/IEC 18004): byte mode indicator `0100`, 8-bit count for versions 1–9 and 16-bit for 10–40, RS over GF(256) with modulus `0x11D`, block interleaving, 8 masks scored by penalties N1–N4 (3, 3, 40, 10). Reference implementation for cross-checking: Nayuki QR-Code-generator (MIT). Appendix C vectors were generated with python-qrcode 8 (byte mode, level M, mask fixed to 2). Sources: https://www.thonky.com/qr-code-tutorial/data-encoding , https://www.thonky.com/qr-code-tutorial/error-correction-coding , https://www.thonky.com/qr-code-tutorial/data-masking , https://github.com/nayuki/QR-Code-generator , https://useqr.app/docs/reference

### 10.9 Decisions taken without the owner (summary; details in the reply)

| ID | Decision |
| --- | --- |
| D-01 | Ports are stored **explicitly** per device (templates use groups); port ids are stable strings. |
| D-02 | All writes are **ops** with entity-level optimistic concurrency (rebase when disjoint), not whole-file last-writer-wins and not CRDT. |
| D-03 | PDF floor plans are rasterized by local tools (poppler/mutool/gs/sips), not Chrome (Chrome cannot). Docker ships poppler-utils. |
| D-04 | DWG is not parsed; DXF/PDF/SVG requested; optional ODA bridge. |
| D-05 | v1 `PUT` only for v1-expressible docs; otherwise 409 `v2_required`. |
| D-06 | Storage stays JSON files (no SQLite); history = ops log + snapshot every 25 revisions. |
| D-07 | RRC sample stays v1 (exercises migration); new v2 sample `campus-demo`; canonical test fixture `sunday-demo` modelled on the Knox screenshots. |
| D-08 | Assistant is deterministic first; LLM optional, env-configured, clearly labelled, never applies changes. |
| D-09 | Hash routing, lazy view modules, autosave on by default, undo stack per session shared by all views. |
| D-10 | ES2018 syntax ceiling kept as briefed (even though Safari 15 supports more). |
| D-11 | Lengths stored in meters; display per project units. |
| D-12 | Version 0.3.0; PyPI name `fathom-audio` unchanged. |

---

## Appendix A — Vocabulary tables (`fathom/vocab.py`)

### A.1 Device kinds (35)

`side` = default side on the signal-flow map; `routing` = default internal routing (§4.4.5); `legacy` = v1 kind whose layout heuristics apply (used by `layout.py` default-column logic and `merge.py` side inference). The first 9 rows are v1 and their `color` MUST NOT change; the v1 `network` label changes to "Network" (the map key shows the spine label for this row when the spine is drawn, FR-MAP-02).

| key | label | discipline | color | side | routing | legacy |
| --- | --- | --- | --- | --- | --- | --- |
| `source` | Sources | audio | `#2fd4b4` | left | none | source |
| `stage_io` | Stage I/O | audio | `#4ea8ff` | left | matrix | stage_io |
| `computer` | Computers | audio | `#a98bff` | left | matrix | computer |
| `console` | Consoles | audio | `#7c5cff` | right | matrix | console |
| `iem` | IEM gear | audio | `#f06aa8` | right | matrix | iem |
| `pa` | PA · amps, speakers | audio | `#ff9548` | right | matrix | pa |
| `network` | Network | network | `#7b86ff` | right | matrix | network |
| `video` | Video | video | `#c084fc` | left | matrix | video |
| `other` | Other | other | `#9aa3b5` | right | matrix | other |
| `mic` | Microphones | audio | `#2fd4b4` | left | none | source |
| `wireless_rx` | Wireless receivers | audio | `#38bdf8` | left | matrix | stage_io |
| `processor` | Processors · DSP | audio | `#60a5fa` | right | matrix | console |
| `amp` | Amplifiers | audio | `#fb923c` | right | matrix | pa |
| `speaker` | Loudspeakers | audio | `#fdba74` | right | passthrough | pa |
| `recorder` | Recorders | audio | `#a78bfa` | right | matrix | computer |
| `intercom` | Intercom | audio | `#f472b6` | right | matrix | other |
| `camera` | Cameras | video | `#34d399` | left | matrix | video |
| `video_source` | Playback · media servers | video | `#2dd4bf` | left | matrix | video |
| `video_switcher` | Video switchers | video | `#22c55e` | right | matrix | console |
| `video_router` | Video routers | video | `#10b981` | right | matrix | console |
| `converter` | Converters · extenders | video | `#86efac` | right | matrix | video |
| `encoder` | Encoders · streaming | video | `#4ade80` | right | matrix | computer |
| `stream` | Stream destinations | network | `#fb923c` | right | none | pa |
| `display` | Displays | video | `#a3e635` | right | passthrough | pa |
| `projector` | Projectors | video | `#bef264` | right | none | pa |
| `lighting_console` | Lighting consoles | lighting | `#fbbf24` | left | matrix | console |
| `dmx_node` | DMX nodes · splitters | lighting | `#f59e0b` | right | matrix | stage_io |
| `dimmer` | Dimmers · relays | lighting | `#eab308` | right | matrix | pa |
| `fixture` | Lighting fixtures | lighting | `#fde047` | right | passthrough | pa |
| `switch` | Network switches | network | `#fb923c` | right | matrix | network |
| `control` | Control processors | control | `#c084fc` | right | matrix | other |
| `touch_panel` | Touch panels | control | `#d8b4fe` | left | none | source |
| `power` | Power · UPS · PDU | power | `#f87171` | right | matrix | other |
| `patch_panel` | Patch panels · wall plates | other | `#94a3b8` | right | passthrough | stage_io |
| `container` | Container / case | other | `#8b94a6` | right | none | other |

### A.2 Media (43)

`carries` uses discipline keys; `ip` = appears in the IP schedule; `short` = tag token `{M}` and patch-table fallback heading. The first 14 rows are v1: `label/color/dash/width/arrow` MUST NOT change.

| key | label | discipline | color | dash | width | arrow | carries | ip | connector | short |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `dante` | Dante · Cat6 | audio | `#7b86ff` | | 1.6 | no | audio, network | yes | etherCON | DANTE |
| `analog` | Analog · XLR | audio | `#aab3c5` | | 1.4 | yes | audio | no | XLR3 | XLR |
| `aes3` | AES3 · 110 Ω | audio | `#2dd4ee` | `7 4` | 1.5 | yes | audio | no | XLR3 | AES |
| `aes50` | AES50 · Cat5e | audio | `#5ac8fa` | `2 4` | 1.6 | no | audio, control | no | etherCON | AES50 |
| `madi` | MADI | audio | `#fbbf24` | `10 4` | 1.5 | yes | audio | no | BNC | MADI |
| `avb` | AVB / Milan | audio | `#34d399` | `6 3 2 3` | 1.5 | no | audio, network | yes | etherCON | AVB |
| `speaker` | Speaker · NL4/NL8 | audio | `#ff9548` | | 1.8 | yes | audio | no | NL4 | SPK |
| `iem_wired` | Wired IEM | audio | `#f472b6` | `1.5 4` | 1.6 | yes | audio | no | TRS 1/4" | IEM |
| `iem_wireless` | Wireless IEM | audio | `#e879f9` | `1.5 6` | 1.6 | yes | audio | no | RF | IEM |
| `rf` | RF · wireless mic | audio | `#f0abfc` | `1.5 6` | 1.6 | yes | audio | no | BNC | RF |
| `usb` | USB | other | `#cbd5e1` | `4 3` | 1.2 | yes | audio, video, control | no | USB-C | USB |
| `video` | SDI / HDMI | video | `#c084fc` | | 1.2 | yes | video, audio | no | BNC | VID |
| `network` | Control · IP | network | `#94a3b8` | `3 3` | 1.0 | no | network, control, audio, video, lighting | yes | RJ45 | CAT |
| `other` | Other | other | `#9aa3b5` | | 1.2 | yes | audio, video, lighting, control, network, power | no | | OTH |
| `aes67` | AES67 · IP audio | audio | `#818cf8` | | 1.6 | no | audio, network | yes | RJ45 | AES67 |
| `qlan` | Q-LAN | audio | `#60a5fa` | | 1.6 | no | audio, video, control, network | yes | RJ45 | QLAN |
| `snake` | Digital snake · Cat5e | audio | `#38bdf8` | `2 3` | 1.6 | no | audio, control | no | etherCON | SNAKE |
| `adat` | ADAT · optical | audio | `#67e8f9` | `1 3` | 1.4 | yes | audio | no | TOSLINK | ADAT |
| `speaker_70v` | 70/100 V line | audio | `#fdba74` | `8 3` | 1.6 | yes | audio | no | terminal | 70V |
| `intercom` | Intercom · XLR | audio | `#fb7185` | `5 2 1 2` | 1.4 | no | audio, control | no | XLR3 | COM |
| `sdi` | SDI · 75 Ω BNC | video | `#facc15` | | 1.6 | yes | video, audio | no | BNC | SDI |
| `hdmi` | HDMI | video | `#f59e0b` | | 1.6 | yes | video, audio | no | HDMI-A | HDMI |
| `displayport` | DisplayPort | video | `#fda4af` | | 1.4 | yes | video, audio | no | DP | DP |
| `hdbaset` | HDBaseT · Cat6 | video | `#fcd34d` | `5 2` | 1.6 | yes | video, audio, control | no | RJ45 | HDBT |
| `fiber` | Fiber | other | `#22d3ee` | `12 3` | 1.6 | no | audio, video, network, control, lighting | no | LC | FIB |
| `ndi` | NDI · IP video | video | `#a3e635` | `4 2` | 1.4 | no | video, audio, network | yes | RJ45 | NDI |
| `st2110` | SMPTE ST 2110 | video | `#84cc16` | `4 2 1 2` | 1.4 | no | video, audio, network | yes | SFP | 2110 |
| `dmx` | DMX512 · XLR5 | lighting | `#fde047` | | 1.6 | yes | lighting | no | XLR5 | DMX |
| `rdm` | DMX + RDM | lighting | `#fef08a` | `6 2` | 1.6 | no | lighting, control | no | XLR5 | RDM |
| `sacn` | sACN (E1.31) | lighting | `#fbbf24` | `3 2` | 1.4 | yes | lighting, network | yes | RJ45 | SACN |
| `artnet` | Art-Net | lighting | `#f59e0b` | `3 2 1 2` | 1.4 | yes | lighting, network | yes | RJ45 | ARTN |
| `rs232` | RS-232 · serial | control | `#c4b5fd` | `2 2` | 1.0 | yes | control | no | DB9 | 232 |
| `rs422` | RS-422/485 | control | `#a78bfa` | `2 2` | 1.0 | no | control | no | Phoenix | 422 |
| `ir` | IR emitter | control | `#ddd6fe` | `1 3` | 1.0 | yes | control | no | TS 3.5mm | IR |
| `gpio` | GPIO · contact closure | control | `#e9d5ff` | `1 2` | 1.0 | yes | control | no | Phoenix | GPIO |
| `osc` | OSC · IP control | control | `#d8b4fe` | `3 3` | 1.0 | yes | control, network | yes | RJ45 | OSC |
| `midi` | MIDI | control | `#f0abfc` | `2 3` | 1.0 | yes | control | no | DIN5 | MIDI |
| `timecode` | Timecode (LTC) | control | `#f5d0fe` | `1 2` | 1.0 | yes | control | no | XLR3 | LTC |
| `sync` | Sync · word clock / genlock | other | `#94a3b8` | `1 4` | 1.0 | yes | control | no | BNC | SYNC |
| `power` | Power · mains | power | `#f87171` | | 2.0 | yes | power | no | IEC C13 | PWR |
| `power_dc` | DC power | power | `#fca5a5` | | 1.4 | yes | power | no | barrel | DC |
| `optocore` | OptoCore · fiber | audio | `#0891b2` | `12 2 2 2` | 1.6 | no | audio, video, control | no | opticalCON | OPTO |
| `ultranet` | Ultranet · Cat5e | audio | `#a5b4fc` | `2 2 6 2` | 1.5 | yes | audio | no | RJ45 | ULTRA |

### A.3 Disciplines (7)

| key | label | color | letter |
| --- | --- | --- | --- |
| `audio` | Audio | `#4ea8ff` | A |
| `video` | Video | `#34d399` | V |
| `lighting` | Lighting | `#fbbf24` | L |
| `network` | Network | `#fb923c` | N |
| `control` | Control | `#c084fc` | C |
| `power` | Power | `#f87171` | P |
| `other` | Other | `#9aa3b5` | X |

### A.4 Connectors (suggestions, not enforced)

`XLR3F, XLR3M, XLR5F, XLR5M, XLR/TRS combo, TRS 1/4", TS 1/4", TRS 3.5mm, TS 3.5mm, RCA, BNC, HD-BNC, NL2, NL4, NL8, terminal, Phoenix, etherCON, RJ45, SFP, SFP+, LC, SC, ST, opticalCON, TOSLINK, HDMI-A, HDMI-mini, HDMI-micro, DP, mini DP, USB-A, USB-B, USB-C, DB9, DB15, DB25, DIN5, IEC C13, IEC C14, IEC C19, IEC C20, powerCON, powerCON TRUE1, Edison 5-15, Edison 5-20, Schuko, L5-20, Socapex 19, barrel, F-type, TNC, DVI, VGA`

### A.5 Other enums

- `STATUSES = ("installed", "planned", "spare", "retired")`
- `CONDITIONS = ("new", "good", "fair", "poor", "broken")` — `device.inventory.condition` (FR-INV-06); `GET /api/v2/meta` → `conditions` (also `vocab.conditions`)
- `ROOM_KINDS = ("auditorium", "sanctuary", "chapel", "theatre", "studio", "control_room", "broadcast", "classroom", "conference", "lobby", "outdoor", "rack_room", "storage", "other")`
- Location kinds: `booth, stage, rack_room, storage, catwalk, closet, other`
- Rack `numbering`: `bottom_up, top_down`; `face`: `front, rear`; `side`: `full, left, right`; `depth`: `full, half`
- Interface `role`: `primary, secondary, control, management, media`; `protocol`: `dante, aes67, avb, ndi, st2110, sacn, artnet, qlan, control, management, other`
- DMX `protocol`: `dmx, sacn, artnet`
- Symptoms (assistant): `no_audio, no_video, noise, feedback, dropout, latency, no_power, no_network, lighting_no_response, flicker, wrong_source, general`

### A.6 Brands (text badges; v1 entries unchanged, additions)

Add with the same shape `{text, bg, fg, style}`: `ma` ("MA", `#111111`/`#f5c518`), `etc` ("ETC", `#111111`/`#ffffff`), `chauvet` ("CHAUVET", `#111111`/`#e5e7eb`), `martin` ("MARTIN", `#111111`/`#ef4444`), `panasonic` ("Panasonic", `#f3f4f6`/`#1d4ed8`, serif), `sony` ("SONY", `#111111`/`#ffffff`), `epson` ("EPSON", `#f3f4f6`/`#1e3a8a`), `samsung` ("SAMSUNG", `#1e3a8a`/`#ffffff`), `extron` ("EXTRON", `#111111`/`#ffffff`), `crestron` ("CRESTRON", `#111111`/`#93c5fd`), `cisco` ("CISCO", `#f3f4f6`/`#0369a1`), `netgear` ("NETGEAR", `#111111`/`#a78bfa`), `ubiquiti` ("UBNT", `#f3f4f6`/`#0ea5e9`), `decimator` ("DECIMATOR", `#111111`/`#f97316`), `whirlwind` ("WHIRLWIND", `#111111`/`#e5e7eb`), `electro-voice` ("EV", `#111111`/`#ef4444`).

---

## Appendix B — Canonical fixture `sunday-demo` (v2)

W1 commits this JSON **byte-for-byte** as `fathom/static/dev/fixture-v2.json`; T1/T2 also load it from there. It models the Knox screenshots (b)/(c): 12 devices (one spare in shared inventory), 47 ports, 15 cables, one rack, one network. It is the reference for FR-AST-02/03, FR-CAB-02, FR-PLN-03, FR-TRC-02/05, FR-PT-01 and §5.10. Templates it references (`shure-ulxd4d`, `allen-heath-sq-5`, `allen-heath-ar84`, `blackmagic-atem-mini-pro`, `qsc-k12-2`, `decimator-md-hx`) exist in Appendix E; its own `ports` are instance data and intentionally differ from the templates (Knox-style labels).

```json
{
  "fathom": 2,
  "revision": 1,
  "meta": {"org": "Hillside Church", "system": "Main Auditorium", "title": "Signal flow, mic to stream", "intro": "", "footnote": "", "slug": "sunday-demo"},
  "settings": {"default_room": "main", "units": "imperial", "cable_tag_pattern": "{D}-{n:03}", "currency": "USD", "public_url": "", "autosave": true},
  "venues": [{"id": "hillside", "name": "Hillside Church"}],
  "rooms": [{"id": "main", "venue": "hillside", "name": "Main Auditorium", "code": "MAIN", "kind": "auditorium", "flow": {"columns": [{"id": "sources", "label": "Sources", "side": "left"}, {"id": "stage_io", "label": "Stage I/O", "side": "left"}, {"id": "mix", "label": "Mix & video", "side": "right"}, {"id": "outputs", "label": "Speakers · screens · stream", "side": "right"}], "groups": [{"id": "A", "label": "Stage", "side": "left"}, {"id": "E", "label": "Mix & video", "side": "right"}, {"id": "G", "label": "Outputs", "side": "right"}], "spine": {"label": "Network", "show": false}}}],
  "systems": [{"id": "main-audio", "room": "main", "discipline": "audio", "name": "Main audio"}, {"id": "main-video", "room": "main", "discipline": "video", "name": "Main video"}],
  "locations": [{"id": "foh", "name": "FOH booth", "venue": "hillside", "room": "main", "kind": "booth"}, {"id": "stage-left", "name": "Stage left", "venue": "hillside", "room": "main", "kind": "stage"}],
  "racks": [{"id": "rk-foh", "name": "FOH rack", "room": "main", "location": "foh", "units": 12, "numbering": "bottom_up", "faces": ["front", "rear"]}],
  "networks": [{"id": "av-lan", "name": "AV LAN", "vlan": 20, "subnet": "10.20.0.0/24", "gateway": "10.20.0.1", "protocol": "control"}],
  "devices": [
    {"id": "wireless-mics", "name": "Wireless Mics", "kind": "mic", "room": "main", "system": "main-audio", "manufacturer": "Shure", "model": "ULXD2/SM58", "count": 2, "status": "installed",
     "flow": {"group": "A", "column": "sources"}, "patch": {"x": 40, "y": 40},
     "ports": [
       {"id": "rf-out-1", "name": "Output 1", "dir": "out", "medium": "rf", "group": "RF Out", "label": "Wireless 1"},
       {"id": "rf-out-2", "name": "Output 2", "dir": "out", "medium": "rf", "group": "RF Out", "label": "Wireless 2"}]},
    {"id": "shure-wireless", "name": "Shure Wireless", "kind": "wireless_rx", "room": "main", "system": "main-audio", "manufacturer": "Shure", "model": "ULX-D ULXD4D", "template": "shure-ulxd4d", "status": "installed",
     "flow": {"group": "A", "column": "stage_io"}, "patch": {"x": 40, "y": 220},
     "rack": {"id": "rk-foh", "u": 10, "height": 1, "face": "front", "side": "left"},
     "interfaces": [{"id": "primary", "role": "control", "ip": "10.20.0.31", "vlan": 20, "network": "av-lan", "protocol": "control"}],
     "ports": [
       {"id": "rf-in-1", "name": "Input 1", "dir": "in", "medium": "rf", "group": "RF In", "label": "Wireless 1"},
       {"id": "rf-in-2", "name": "Input 2", "dir": "in", "medium": "rf", "group": "RF In", "label": "Wireless 2"},
       {"id": "analog-out-1", "name": "Output 1", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Wireless 1"},
       {"id": "analog-out-2", "name": "Output 2", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Wireless 2"}]},
    {"id": "stage-box-1", "name": "Stage Box 1", "kind": "stage_io", "room": "main", "system": "main-audio", "location": "stage-left", "manufacturer": "Whirlwind", "model": "Unwired Stage Box", "status": "installed",
     "routing": {"mode": "passthrough"},
     "flow": {"group": "A", "column": "stage_io"}, "patch": {"x": 40, "y": 420},
     "ports": [
       {"id": "analog-in-1", "name": "Input 1", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "Keyboard"},
       {"id": "analog-in-2", "name": "Input 2", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "Acoustic"},
       {"id": "analog-out-1", "name": "Output 1", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "SB1-Out 1"},
       {"id": "analog-out-2", "name": "Output 2", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "SB1-Out 2"},
       {"id": "return-in-1", "name": "Return 1", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "IEM Return", "label": "Monitor Out 1"},
       {"id": "hdmi-in-1", "name": "Input 1", "dir": "in", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI In", "label": "Video Display"},
       {"id": "hdmi-out-1", "name": "Output 1", "dir": "out", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI Out", "label": "SB-Video-1"}]},
    {"id": "sound-board", "name": "Sound Board", "kind": "console", "room": "main", "system": "main-audio", "location": "foh", "manufacturer": "Allen & Heath", "model": "SQ-5", "brand": "allen-heath", "template": "allen-heath-sq-5", "status": "installed",
     "flow": {"group": "E", "column": "mix"}, "patch": {"x": 360, "y": 40},
     "inventory": {"serial": "SQ5-004211", "asset_tag": "HC-0012", "firmware": "1.6.2", "purchase_date": "2023-04-02", "vendor": "Sweetwater", "cost": 4499.0},
     "interfaces": [{"id": "primary", "role": "control", "ip": "10.20.0.10", "vlan": 20, "network": "av-lan", "protocol": "control"}],
     "ports": [
       {"id": "slink", "name": "SLink", "dir": "io", "medium": "snake", "connector": "etherCON", "group": "Network Out", "label": "SLink", "channels": 128}]},
    {"id": "audio-rack-1", "name": "Audio Rack 1", "kind": "stage_io", "room": "main", "system": "main-audio", "location": "stage-left", "manufacturer": "Allen & Heath", "model": "AR84", "brand": "allen-heath", "template": "allen-heath-ar84", "status": "installed",
     "flow": {"group": "A", "column": "stage_io"}, "patch": {"x": 360, "y": 260},
     "ports": [
       {"id": "analog-in-1", "name": "Input 1", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "SB1-Out 1"},
       {"id": "analog-in-2", "name": "Input 2", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "SB1-Out 2"},
       {"id": "analog-in-3", "name": "Input 3", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "Wireless 1"},
       {"id": "analog-in-4", "name": "Input 4", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "Wireless 2"},
       {"id": "analog-in-5", "name": "Input 5", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In"},
       {"id": "analog-in-6", "name": "Input 6", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In"},
       {"id": "analog-in-7", "name": "Input 7", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In"},
       {"id": "analog-in-8", "name": "Input 8", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In"},
       {"id": "analog-out-1", "name": "Output 1", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Monitor Out 1"},
       {"id": "analog-out-2", "name": "Output 2", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Mains"},
       {"id": "analog-out-3", "name": "Output 3", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Sub"},
       {"id": "analog-out-4", "name": "Output 4", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Stream"},
       {"id": "dsnake", "name": "dSnake", "dir": "io", "medium": "snake", "connector": "etherCON", "group": "Network In", "label": "dSnake", "channels": 12}]},
    {"id": "atem-mini", "name": "ATEM Mini", "kind": "video_switcher", "room": "main", "system": "main-video", "location": "foh", "manufacturer": "Blackmagic Design", "model": "ATEM Mini Pro", "brand": "blackmagic", "template": "blackmagic-atem-mini-pro", "status": "installed",
     "flow": {"group": "E", "column": "mix"}, "patch": {"x": 700, "y": 300},
     "interfaces": [{"id": "primary", "role": "control", "ip": "10.20.0.40", "vlan": 20, "network": "av-lan", "protocol": "control"}],
     "ports": [
       {"id": "hdmi-in-1", "name": "Input 1", "dir": "in", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI In", "label": "SB-Video-1"},
       {"id": "hdmi-in-2", "name": "Input 2", "dir": "in", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI In", "label": "HDMI In 2"},
       {"id": "analog-in-1", "name": "Mic 1", "dir": "in", "medium": "analog", "connector": "TRS 3.5mm", "group": "Analog In", "label": "Stream"},
       {"id": "hdmi-out-1", "name": "Output 1", "dir": "out", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI Out", "label": "Program Out"},
       {"id": "usb-out-1", "name": "USB", "dir": "out", "medium": "usb", "connector": "USB-C", "group": "USB Out", "label": "USB Stream Out"}]},
    {"id": "main-speakers", "name": "Main Speakers - L/R", "kind": "speaker", "room": "main", "system": "main-audio", "manufacturer": "QSC", "model": "K12.2", "count": 2, "template": "qsc-k12-2", "status": "installed",
     "flow": {"group": "G", "column": "outputs"}, "patch": {"x": 1040, "y": 40},
     "ports": [
       {"id": "analog-in-1", "name": "Input 1", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "Main L"},
       {"id": "analog-in-2", "name": "Input 2", "dir": "in", "medium": "analog", "connector": "XLR3F", "group": "Analog In", "label": "Main R"},
       {"id": "thru-1", "name": "Thru 1", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Thru"},
       {"id": "thru-2", "name": "Thru 2", "dir": "out", "medium": "analog", "connector": "XLR3M", "group": "Analog Out", "label": "Thru"}]},
    {"id": "sub-x2", "name": "Sub x2", "kind": "speaker", "room": "main", "system": "main-audio", "manufacturer": "Electro-Voice", "model": "E118sw 18\" Passive Subwoofer", "count": 2, "status": "installed",
     "flow": {"group": "G", "column": "outputs"}, "patch": {"x": 1040, "y": 220},
     "ports": [
       {"id": "analog-in-1", "name": "Input 1", "dir": "in", "medium": "analog", "group": "Analog In", "label": "Sub 1"},
       {"id": "analog-in-2", "name": "Input 2", "dir": "in", "medium": "analog", "group": "Analog In", "label": "Sub 2"}]},
    {"id": "video-converter", "name": "Video Converter", "kind": "converter", "room": "main", "system": "main-video", "location": "foh", "manufacturer": "Decimator Design", "model": "MD-HX", "template": "decimator-md-hx", "status": "installed",
     "flow": {"group": "E", "column": "mix"}, "patch": {"x": 1040, "y": 400},
     "ports": [
       {"id": "hdmi-in-1", "name": "HDMI In", "dir": "in", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI In", "label": "Program In"},
       {"id": "sdi-in-1", "name": "SDI In", "dir": "in", "medium": "sdi", "connector": "BNC", "group": "SDI In", "label": "SDI Input 1"},
       {"id": "hdmi-out-1", "name": "HDMI Out", "dir": "out", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI Out", "label": "HDMI Thru"},
       {"id": "sdi-out-1", "name": "SDI Out A", "dir": "out", "medium": "sdi", "connector": "BNC", "group": "SDI Out", "label": "SDI Program Output"},
       {"id": "sdi-out-2", "name": "SDI Out B", "dir": "out", "medium": "sdi", "connector": "BNC", "group": "SDI Out"}]},
    {"id": "samsung-tv-1", "name": "Samsung TV - 1", "kind": "display", "room": "main", "system": "main-video", "manufacturer": "Samsung", "model": "65\" QBC Series 4K UHD Display", "status": "installed",
     "flow": {"group": "G", "column": "outputs"}, "patch": {"x": 1380, "y": 400},
     "ports": [
       {"id": "sdi-in-1", "name": "Input 1", "dir": "in", "medium": "sdi", "connector": "BNC", "group": "SDI In", "label": "TV 1"},
       {"id": "hdmi-in-1", "name": "HDMI 1", "dir": "in", "medium": "hdmi", "connector": "HDMI-A", "group": "HDMI In"}]},
    {"id": "restream", "name": "Restream", "kind": "stream", "room": "main", "system": "main-video", "sub": "Video Stream", "status": "installed",
     "flow": {"group": "G", "column": "outputs"}, "patch": {"x": 1040, "y": 600},
     "ports": [
       {"id": "usb-in-1", "name": "Input 1", "dir": "in", "medium": "usb", "group": "USB In", "label": "USB Stream In"},
       {"id": "net-out-1", "name": "Output 1", "dir": "out", "medium": "network", "group": "Network Out", "label": "YouTube"}]},
    {"id": "spare-ulxd4d", "name": "ULXD4D (spare)", "kind": "wireless_rx", "room": "", "manufacturer": "Shure", "model": "ULX-D ULXD4D", "template": "shure-ulxd4d", "status": "spare",
     "inventory": {"serial": "3HX0042", "cost": 1999.0}, "ports": []}
  ],
  "cables": [
    {"id": "c-0001", "from": {"device": "wireless-mics", "port": "rf-out-1"}, "to": {"device": "shure-wireless", "port": "rf-in-1"}, "medium": "rf"},
    {"id": "c-0002", "from": {"device": "wireless-mics", "port": "rf-out-2"}, "to": {"device": "shure-wireless", "port": "rf-in-2"}, "medium": "rf"},
    {"id": "c-0003", "tag": "A-001", "from": {"device": "shure-wireless", "port": "analog-out-1"}, "to": {"device": "audio-rack-1", "port": "analog-in-3"}, "medium": "analog", "type": "XLR3 M-F", "length_m": 3.0},
    {"id": "c-0004", "tag": "A-002", "from": {"device": "shure-wireless", "port": "analog-out-2"}, "to": {"device": "audio-rack-1", "port": "analog-in-4"}, "medium": "analog", "type": "XLR3 M-F", "length_m": 3.0},
    {"id": "c-0005", "tag": "A-003", "from": {"device": "stage-box-1", "port": "analog-out-1"}, "to": {"device": "audio-rack-1", "port": "analog-in-1"}, "medium": "analog", "type": "XLR3 M-F", "length_m": 1.5},
    {"id": "c-0006", "tag": "A-004", "from": {"device": "stage-box-1", "port": "analog-out-2"}, "to": {"device": "audio-rack-1", "port": "analog-in-2"}, "medium": "analog", "type": "XLR3 M-F", "length_m": 1.5},
    {"id": "c-0007", "from": {"device": "audio-rack-1", "port": "analog-out-1"}, "to": {"device": "stage-box-1", "port": "return-in-1"}, "medium": "analog"},
    {"id": "c-0008", "tag": "A-005", "from": {"device": "sound-board", "port": "slink"}, "to": {"device": "audio-rack-1", "port": "dsnake"}, "medium": "snake", "type": "Cat6 STP", "length_m": 45.0, "bidirectional": true},
    {"id": "c-0009", "from": {"device": "audio-rack-1", "port": "analog-out-2"}, "to": {"device": "main-speakers", "port": "analog-in-1"}, "medium": "analog"},
    {"id": "c-0010", "from": {"device": "audio-rack-1", "port": "analog-out-3"}, "to": {"device": "sub-x2", "port": "analog-in-1"}, "medium": "analog"},
    {"id": "c-0011", "from": {"device": "audio-rack-1", "port": "analog-out-4"}, "to": {"device": "atem-mini", "port": "analog-in-1"}, "medium": "analog", "type": "XLR3F to TRS 3.5mm", "length_m": 30.0},
    {"id": "c-0012", "from": {"device": "stage-box-1", "port": "hdmi-out-1"}, "to": {"device": "atem-mini", "port": "hdmi-in-1"}, "medium": "hdmi"},
    {"id": "c-0013", "from": {"device": "atem-mini", "port": "hdmi-out-1"}, "to": {"device": "video-converter", "port": "hdmi-in-1"}, "medium": "hdmi"},
    {"id": "c-0014", "from": {"device": "video-converter", "port": "sdi-out-1"}, "to": {"device": "samsung-tv-1", "port": "sdi-in-1"}, "medium": "sdi", "type": "RG6 12G", "length_m": 25.0},
    {"id": "c-0015", "from": {"device": "atem-mini", "port": "usb-out-1"}, "to": {"device": "restream", "port": "usb-in-1"}, "medium": "usb"}
  ],
  "bundles": [],
  "floorplans": [],
  "attachments": [],
  "templates": [],
  "imports": []
}
```

Expected facts (T1/T2 assert them): `validate_doc` → `[]` (no errors and no warnings); `validateLocal` → `[]`; `filterDevices(room="")` → `["spare-ulxd4d"]`; BOM grand total 6498.0 USD; untagged cables per FR-CAB-02; the assistant answer of §5.10.

---

## Appendix C — QR reference vectors

Generated with python-qrcode 8 (`QRCode(error_correction=ERROR_CORRECT_M, mask_pattern=2, border=0)`, data forced to **byte mode**). `qr.encode(text, ecl="M", mask=2)` MUST return exactly these matrices (`1` = dark), row by row, **without** quiet zone. With `mask=None` the encoder chooses the mask by penalty score; T1 then checks function patterns, format bits (BCH-valid for the chosen mask) and zero Reed–Solomon syndromes rather than exact bits.

**C.1** `"FATHOM"` → version 1 (21×21):

```text
111111100010001111111
100000100110001000001
101110101111001011101
101110101111101011101
101110101111101011101
100000101010101000001
111111101010101111111
000000001111100000000
101111100010101111100
101000011110100100100
111110110001010011110
011101000110000111101
010001100001010011110
000000001111111101100
111111100110101100110
100000101011111001101
101110101110100010110
101110101100100100000
101110101101010000100
100000100110000011100
111111101101010010110
```

**C.2** `"https://fathom.example/p/demo/d/rio3224"` (38 bytes) → version 3 (29×29):

```text
11111110011010100111001111111
10000010001111011100101000001
10111010110110000000101011101
10111010111111011100001011101
10111010111010100001101011101
10000010101001011010001000001
11111110101010101010101111111
00000000101000001010100000000
10111110010111000111001111100
00010100010110101111111110001
01111111000100111100001010000
11111000110110010000001001010
11010110100010000100100001100
00010100011001001011111110001
11010111010011110000101011100
00010101011101000010100110010
10000110110010111101010101100
11011101011100001011111110101
10110010011110011000101110100
10010101100010101000011010010
10110110011010000100111110111
00000000111101100110100011111
11111110000111110001101011100
10000010100101011001100010001
10111010101000110100111110100
10111010110000001110000001111
10111010101111111100111111110
10000010001111001001100001010
11111110111110100111000110100
```

**C.3** Version auto-selection (byte-mode capacity at level M: v1 14, v2 26, v3 42, v4 62, v5 84, v6 106, v7 122, v8 152, v9 180, v10 213 bytes): `encode("A" * 100, "M")` → version 6 (41×41); `encode("x" * 2332, "M")` → version 40; 2400 bytes at M raises `ValueError`.

**C.4** `to_svg(matrix, scale=4, border=4)` parses with `xml.etree.ElementTree`; `viewBox = "0 0 (n+8) (n+8)"` in module units with `width/height = (n+8)·4`; dark modules drawn as one `<path>` (preferred) or rects.

---

## Appendix D — Floor-plan fixtures

### D.1 Draw.io

Uncompressed model (one page; shown with line breaks for reading — the compressed payload below encodes the same XML **without** line breaks):

```xml
<mxGraphModel dx="800" dy="600" grid="1" gridSize="10"><root><mxCell id="0"/><mxCell id="1" parent="0"/>
<mxCell id="stage" value="Stage" style="rounded=0;whiteSpace=wrap;html=1;fillColor=#f5f5f5;strokeColor=#666666;" vertex="1" parent="1"><mxGeometry x="40" y="40" width="400" height="120" as="geometry"/></mxCell>
<mxCell id="foh" value="FOH &lt;b&gt;booth&lt;/b&gt;" style="ellipse;whiteSpace=wrap;html=1;" vertex="1" parent="1"><mxGeometry x="200" y="400" width="80" height="60" as="geometry"/></mxCell>
<mxCell id="snake" value="" style="endArrow=none;dashed=1;strokeColor=#3333ff;" edge="1" parent="1" source="stage" target="foh"><mxGeometry relative="1" as="geometry"><Array as="points"><mxPoint x="240" y="300"/></Array></mxGeometry></mxCell>
</root></mxGraphModel>
```

Compressed file — W2 ships it as `fathom/samples/floorplans/fixture-compressed.drawio`; T1 copies it to `tests/fixtures/plans/compressed.drawio` (round-trip verified at spec time with `zlib.decompress(base64.b64decode(t), -15)` + `urllib.parse.unquote`):

```xml
<mxfile host="Fathom spec"><diagram id="p1" name="Main floor">rZTdcoMgEIWfxnvU1sltY5P2ptPO5AloXIUpigMkap++i+BPoml7EZ1xlrPsAT6QIE7L9kXRmr3JDEQQkawN4ucgijaE4NcKnROSQSgUz5wUTsKBf4MX+27xLohTJaVxUdmmIKz9UOq89jey3rimCirznwJtaAGu6EzFyU/lMKnadMKrSp6qDGwhCeJtw7iBQ02PNtsgCdSYKQW2QgxzLkQqhVR9bZw/2hd1bZT8glkm6R/M+FmAMtDeXE04MkL8IEswqsMuvuDBk+4umw3PDBskrzHgBRtMPSRCtROK0XlCh4Gnt04yl2zBcf/+GljvROBI208Mij7A7WWDir5jYoEch+C1hr9x3wFeRK7pLfFtVugld4CnK/q1PIZLHFX2pJRssFXJymLJqGb9kQzXzpZ98nzEA1kBv8PB0eRJHWHxcxiqCjAXO70EqUBQw8+XY6xh6UtxJbSbdaglr4yeOX9YYbY/V6c7JuQKsXOcgI9TW9sDbE7XjOs+XWfx7gc=</diagram></mxfile>
```

Expectations for `drawio_to_svg(text, page=0)`: one rectangle (stage: x 40, y 40, 400 × 120, fill `#f5f5f5`, stroke `#666666`); one ellipse (foh: center 240,430, rx 40, ry 30); one dashed polyline/path in stroke `#3333ff` whose points include the waypoint (240,300) between the stage and the foh shapes (endpoints may be clipped to shape outlines); texts "Stage" and "FOH booth" (HTML stripped); `width`/`height` cover the bounds 40…440 × 40…460 plus a margin; the uncompressed variant (`<diagram>` containing the `<mxGraphModel>` element) yields identical SVG; `layers` = `[]` (Draw.io layers P2).

### D.2 DXF (ASCII)

T1 saves this as `tests/fixtures/plans/fixture.dxf` (one group code or value per line, exactly as shown):

```text
0
SECTION
2
HEADER
9
$INSUNITS
70
6
9
$EXTMIN
10
0.0
20
0.0
9
$EXTMAX
10
20.0
20
15.0
0
ENDSEC
0
SECTION
2
TABLES
0
TABLE
2
LAYER
70
3
0
LAYER
2
WALLS
70
0
62
7
6
CONTINUOUS
0
LAYER
2
SEATS
70
0
62
3
6
CONTINUOUS
0
LAYER
2
HIDDEN
70
0
62
-1
6
CONTINUOUS
0
ENDTAB
0
ENDSEC
0
SECTION
2
BLOCKS
0
BLOCK
8
0
2
SEAT
70
0
10
0.0
20
0.0
0
CIRCLE
8
SEATS
10
0.0
20
0.0
40
0.25
0
ENDBLK
8
0
0
ENDSEC
0
SECTION
2
ENTITIES
0
LWPOLYLINE
8
WALLS
90
4
70
1
10
0.0
20
0.0
10
20.0
20
0.0
10
20.0
20
15.0
10
0.0
20
15.0
0
LINE
8
WALLS
10
2.0
20
12.0
11
18.0
21
12.0
0
LWPOLYLINE
8
WALLS
90
2
70
0
10
8.0
20
12.0
42
1.0
10
12.0
20
12.0
0
ARC
8
WALLS
10
10.0
20
3.0
40
2.0
50
0.0
51
180.0
0
TEXT
8
WALLS
10
9.0
20
13.0
40
0.6
1
STAGE
0
MTEXT
8
WALLS
10
9.5
20
2.0
40
0.4
1
FOH\PBooth
0
INSERT
8
SEATS
2
SEAT
10
5.0
20
5.0
0
INSERT
8
SEATS
2
SEAT
10
6.0
20
5.0
41
1.0
42
1.0
50
0.0
0
CIRCLE
8
HIDDEN
10
1.0
20
1.0
40
0.5
0
ENDSEC
0
EOF
```

Expectations for `dxf_to_svg(text)` (T1 `test_dxf_fixture`):

- Scale: bounds of rendered geometry on visible layers (here 0…20 × 0…15, from the closed polyline) → `k = 2000 / max(w, h)` = 100 px per unit; margin 40 px on every side → `width="2080" height="1580" viewBox="0 0 2080 1580"`.
- y is flipped: a drawing point (x, y) maps to `(40 + (x − minx)·k, 40 + (maxy − y)·k)`; text is upright (not mirrored).
- `<g data-layer="WALLS">` contains 1 closed polygon/path with 4 vertices, 1 line, 1 path containing an SVG arc command `A` with radius 200 (the bulge 1.0 segment from (8,12) to (12,12)), 1 arc path (ARC center (10,3) r 2 from 0° to 180°), a `<text>` "STAGE", and MTEXT rendered as two lines "FOH" and "Booth".
- `<g data-layer="SEATS">` contains exactly 2 `<circle>` with `r="25"` centred at the mapped points of (5,5) and (6,5), i.e. (540, 1040) and (640, 1040).
- Nothing from layer HIDDEN (off: color < 0); `layers` = `[{"name": "WALLS", "visible": true, …}, {"name": "SEATS", "visible": true, …}, {"name": "HIDDEN", "visible": false, …}]` in LAYER-table order; `units == {"insunits": 6, "meters_per_unit": 1.0}`.
- Default stroke `#c8cfdd` on transparent background unless `use_dxf_colors=True` (then ACI 7 → `#ffffff`, ACI 3 → `#00ff00`).
- `dxf_to_svg(text, hide_layers=["WALLS"])` has no WALLS group and its bounds come from the SEATS circles.

---

## Appendix E — Starter equipment library (55 templates)

Notation per port group: `count × Group [medium dir connector chN]`; `names a/b/c` = one port per name; `start S` = numbering offset (§4.4.3). Column **Src**: ✓ = port counts verified against the cited datasheet at spec time (§10); `check` = from general knowledge — W2 ships it with `"notes": "Port counts not verified against the datasheet; please check."` and a `source_url` to the product page if known. All templates: `cost: null`. Group names in **bold** are relied on by importers/tests and MUST be exact.

| # | id | Manufacturer · Model | kind | RU / width | Ports | Src |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `yamaha-cl5` | Yamaha · CL5 | console | — | 8 × Omni In [analog in XLR3F] · 8 × Omni Out [analog out XLR3M] · 1 × AES Out [aes3 out XLR3M ch2] · Dante names Primary/Secondary [dante io etherCON ch64] · 3 × MY Slot [other io ch16] · Word Clock names In/Out [sync] | check |
| 2 | `yamaha-ql5` | Yamaha · QL5 | console | — | 32 × Analog In [analog in XLR3F] · 16 × Omni Out [analog out XLR3M] · 1 × AES Out [aes3 out ch2] · Dante names Primary/Secondary [dante io ch64] · 2 × MY Slot [other io] | check |
| 3 | `yamaha-dm7` | Yamaha · DM7 | console | — | 32 × Analog In [analog in XLR3F] · 16 × Omni Out [analog out XLR3M] · 2 × AES In [aes3 in ch2] · 2 × AES Out [aes3 out ch2] · Dante names Primary/Secondary [dante io ch144] · 1 × PY Slot [other io] · Word Clock names In/Out [sync] · 5 × GPI In [gpio in] · 5 × GPI Out [gpio out] · TC In [timecode in] | ✓ |
| 4 | `yamaha-dm7-compact` | Yamaha · DM7 Compact | console | — | 16 × Analog In · 16 × Omni Out · 1 × AES Out [aes3 out ch2] · Dante names Primary/Secondary [dante io ch144] · PY Slot | ✓ |
| 5 | `yamaha-tf-rack` | Yamaha · TF-Rack | console | 3U | 16 × Analog In [analog in XLR/TRS combo] · ST In names L/R [analog in RCA] · 8 × Omni Out [analog out XLR3M] · 8 × Omni Out start 9 [analog out TRS 1/4"] · NY64-D names Primary/Secondary [dante io ch64] · USB [usb io USB-B] | ✓ |
| 6 | `yamaha-rio3224-d2` | Yamaha · Rio3224-D2 | stage_io | 5U | 32 × **Analog In** [analog in XLR3F] · 16 × Analog Out [analog out XLR3M] · AES Out names 1/2, 3/4, 5/6, 7/8 [aes3 out XLR3M ch2] · Dante names Primary/Secondary [dante io etherCON ch32]; `dante_channels {tx 32, rx 24}` | ✓ |
| 7 | `yamaha-rio1608-d2` | Yamaha · Rio1608-D2 | stage_io | 3U | 16 × Analog In · 8 × Analog Out · Dante names Primary/Secondary [dante io ch16]; `dante_channels {tx 16, rx 8}` | ✓ |
| 8 | `shure-ulxd4q` | Shure · ULXD4Q | wireless_rx | 1U | Antenna names A/B [rf in BNC] · 4 × Analog Out [analog out XLR3M] · Mix Out [analog out TRS 1/4"] · Dante names Primary/Secondary [dante io ch4] · Network [network io RJ45] | check |
| 9 | `shure-ulxd4d` | Shure · ULXD4D | wireless_rx | 1U half | Antenna names A/B [rf in BNC] · 2 × Analog Out [analog out XLR3M] · Mix Out [analog out TRS 1/4"] · Dante names Primary/Secondary [dante io ch2] · Network [network io] | check |
| 10 | `shure-ad4q` | Shure · Axient Digital AD4Q | wireless_rx | 1U | Antenna names A/B [rf in BNC] · 4 × Analog Out [analog out XLR3M] · 2 × AES3 Out [aes3 out ch2] · Dante names Primary/Secondary [dante io ch4] · Network [network io] | check |
| 11 | `shure-p10t` | Shure · PSM1000 P10T | iem | 1U | Audio In names Ch1 L/Ch1 R/Ch2 L/Ch2 R [analog in XLR/TRS combo] · Loop Out names Ch1 L/Ch1 R/Ch2 L/Ch2 R [analog out TRS 1/4"] · RF Out names Ch1/Ch2 [iem_wireless out BNC] · Network [network io] | check |
| 12 | `shure-ulxd2-sm58` | Shure · ULXD2/SM58 | mic | — | RF Out [rf out] | ✓ |
| 13 | `shure-sm58` | Shure · SM58 | mic | — | Mic Out [analog out XLR3M] | ✓ |
| 14 | `focusrite-rednet-am2` | Focusrite · RedNet AM2 | iem | — | Dante [dante io RJ45 ch2] · Headphones names 1/4"/3.5mm [iem_wired out] | check |
| 15 | `focusrite-rednet-mp8r` | Focusrite · RedNet MP8R | stage_io | 1U | 8 × Mic In [analog in XLR3F] · Dante names Primary/Secondary [dante io ch8] | check |
| 16 | `focusrite-rednet-a16r-mkii` | Focusrite · RedNet A16R MkII | stage_io | 1U | 16 × Analog In [analog in DB25] · 16 × Analog Out [analog out DB25] · Dante names Primary/Secondary [dante io ch16] | check |
| 17 | `allen-heath-sq-5` | Allen & Heath · SQ-5 | console | — | 16 × Mic In [analog in XLR3F] · Talkback In [analog in XLR3F] · ST In names ST1 L/ST1 R/ST2 L/ST2 R [analog in TRS 1/4"] · 12 × XLR Out [analog out XLR3M] · Out names A/B [analog out TRS 1/4"] · AES Out [aes3 out ch2] · **SLink** [snake io etherCON ch128] · I/O Port [other io] · USB [usb io] | ✓ |
| 18 | `allen-heath-ar84` | Allen & Heath · AR84 | stage_io | — | 8 × Analog In [analog in XLR3F] · 4 × Analog Out [analog out XLR3M] · dSnake [snake io etherCON ch12] | ✓ |
| 19 | `allen-heath-dlive-dm32` | Allen & Heath · DM32 (dLive DM32 MixRack) | console | 7U | see D9 under *Allen & Heath dLive additions* below | ✓ [source](https://www.allen-heath.com/content/uploads/2023/07/DM32-Datasheet-2.pdf) |
| 20 | `behringer-x32` | Behringer · X32 | console | — | 32 × Mic In [analog in XLR3F] · 16 × XLR Out [analog out XLR3M] · 6 × Aux In [analog in TRS 1/4"] · 6 × Aux Out [analog out TRS 1/4"] · AES50 names A/B [aes50 io etherCON ch48] · AES Out [aes3 out ch2] · Card Slot [other io] · Talkback In [analog in XLR3F] | check |
| 21 | `behringer-wing` | Behringer · Wing | console | — | 8 × Mic In [analog in XLR3F] · 8 × XLR Out [analog out XLR3M] · AES50 names A/B/C [aes50 io ch48] · StageConnect [other io] · Card Slot [other io] | check |
| 22 | `behringer-s32` | Behringer · S32 | stage_io | 3U | 32 × Mic In · 16 × XLR Out · AES50 names A/B [aes50 io ch48] | check |
| 23 | `midas-m32` | Midas · M32 | console | — | 32 × Mic In · 16 × XLR Out · 6 × Aux In · 6 × Aux Out · AES50 names A/B [aes50 io ch48] · AES Out [aes3 out ch2] · Card Slot | check |
| 24 | `digico-sd12` | DiGiCo · SD12 | console | — | 8 × Mic In [analog in XLR3F] · 8 × Line Out [analog out XLR3M] · 2 × AES In [aes3 in ch2] · 2 × AES Out [aes3 out ch2] · MADI names A/B [madi io BNC ch64] | check |
| 25 | `l-acoustics-la12x` | L-Acoustics · LA12X | amp | 2U | 4 × Analog In [analog in XLR3F] · 4 × Link Out [analog out XLR3M] · AES In names 1/2, 3/4 [aes3 in ch2] · AVB [avb io etherCON] · 4 × Speaker Out [speaker out NL4] | check |
| 26 | `l-acoustics-la7-16i` | L-Acoustics · LA7.16i | amp | 1U | Network names Primary/Secondary [avb io etherCON ch16] · AES/Analog Aux In [aes3 in terminal ch2] · Speaker Out names 1/2, 3/4, 5/6, 7/8, 9/10, 11/12, 13/14, 15/16 [speaker out terminal ch2] · 3 × GPIO [gpio io terminal] | ✓ |
| 27 | `powersoft-x8` | Powersoft · X8 | amp | 2U | 8 × Analog In [analog in XLR3F] · Dante names Primary/Secondary [dante io ch8] · 8 × Speaker Out [speaker out NL4] | check |
| 28 | `qsc-core-110f` | QSC · Core 110f | processor | 1U | 8 × Mic/Line In [analog in Phoenix] · 8 × Line Out [analog out Phoenix] · 8 × Flex I/O [analog io Phoenix] · LAN names A/B [qlan io RJ45] · USB [usb io] · GPIO [gpio io] · RS-232 [rs232 io] | check |
| 29 | `qsc-k12-2` | QSC · K12.2 | speaker | — | 2 × Input [analog in XLR/TRS combo] · Stereo In [analog in TRS 3.5mm] · 2 × Thru [analog out XLR3M] · Mix Out [analog out XLR3M] · Power In [power in IEC C14] | ✓ [source](https://www.qscaudio.com/resource-files/productresources/spk/k.2/q_spk_k2_specs.pdf) |
| 30 | `blackmagic-atem-mini-pro` | Blackmagic Design · ATEM Mini Pro | video_switcher | — | 4 × HDMI In [hdmi in HDMI-A] · 2 × Mic In [analog in TRS 3.5mm] · HDMI Out [hdmi out HDMI-A] · USB Webcam Out [usb out USB-C] · Ethernet [network io RJ45]; checks: `audio-on` (Appendix F.6) | ✓ |
| 31 | `blackmagic-atem-mini-pro-iso` | Blackmagic Design · ATEM Mini Pro ISO | video_switcher | — | same as #30 (+ USB-C disk recording) | ✓ |
| 32 | `blackmagic-atem-1me-constellation-hd` | Blackmagic Design · ATEM 1 M/E Constellation HD | video_switcher | 1U | 10 × SDI In [sdi in BNC] · 6 × SDI Out [sdi out BNC] · Multiview Out [sdi out BNC] · Audio In names 1/2 [analog in TRS 1/4"] · Talkback [intercom io XLR5F] · Reference In [sync in BNC] · Ethernet [network io] · USB Webcam Out [usb out USB-C] | ✓ |
| 33 | `blackmagic-videohub-20x20-12g` | Blackmagic Design · Videohub 20x20 12G | video_router | — | 20 × **SDI In** [sdi in BNC] (ids `sdi-in-1…20`) · 20 × **SDI Out** [sdi out BNC] (ids `sdi-out-1…20`) · Ethernet [network io] | check |
| 34 | `blackmagic-web-presenter-hd` | Blackmagic Design · Web Presenter HD | encoder | — | SDI In [sdi in BNC] · SDI Loop Out [sdi out BNC] · USB Webcam Out [usb out USB-C] · Ethernet [network out RJ45] | check |
| 35 | `ross-ultrix-fr1` | Ross Video · Ultrix-FR1 | video_router | 1U | 16 × SDI In [sdi in BNC] · 16 × SDI Out [sdi out BNC] · Ethernet [network io]; note: "frame is software/licence configurable — adjust port counts" | check |
| 36 | `decimator-md-hx` | Decimator Design · MD-HX | converter | — | HDMI In [hdmi in] · SDI In [sdi in BNC] · SDI Out names A/B [sdi out BNC] · HDMI Out [hdmi out] | ✓ |
| 37 | `panasonic-aw-ue150` | Panasonic · AW-UE150 | camera | — | SDI Out names 12G/3G [sdi out BNC] · HDMI Out [hdmi out] · Network [network io RJ45] · Genlock In [sync in BNC] · 2 × Audio In [analog in XLR3F] · RS-422 [rs422 io] | check |
| 38 | `sony-srg-x400` | Sony · SRG-X400 | camera | — | HDMI Out [hdmi out] · SDI Out [sdi out BNC] · Network [network io] · RS-232/422 [rs422 io] · Audio In [analog in TRS 3.5mm] | check |
| 39 | `epson-eb-pu2010` | Epson · EB-PU2010 | projector | — | 2 × HDMI In [hdmi in] · HDBaseT In [hdbaset in RJ45] · SDI In [sdi in BNC] · RS-232 [rs232 in DB9] · LAN [network io] | check |
| 40 | `panasonic-pt-req12` | Panasonic · PT-REQ12 | projector | — | HDMI In [hdmi in] · DIGITAL LINK In [hdbaset in RJ45] · SDI In [sdi in BNC] · RS-232 [rs232 in DB9] · LAN [network io] | check |
| 41 | `samsung-qb65c` | Samsung · QB65C (QBC series 65") | display | — | 2 × HDMI In [hdmi in] · RS-232 [rs232 in TRS 3.5mm] · LAN [network io] · USB [usb in USB-A] | check |
| 42 | `etc-ion-xe-20` | ETC · Ion Xe 20 | lighting_console | — | 4 × DMX Out [rdm out XLR5F] · 2 × Ethernet [sacn io RJ45] · Contact Closure [gpio in DB25] | ✓ |
| 43 | `etc-eos-apex-10` | ETC · Eos Apex 10 | lighting_console | — | 4 × Ethernet [sacn io etherCON] · 2 × SFP+ [network io SFP+] · 4 × I/O Garage [other io] | ✓ |
| 44 | `etc-colorsource-20` | ETC · ColorSource 20 | lighting_console | — | DMX Out [dmx out XLR5F] · Ethernet [sacn io RJ45] | check |
| 45 | `ma-grandma3-light` | MA Lighting · grandMA3 light | lighting_console | — | 4 × DMX Out [rdm out XLR5F] · 3 × Ethernet [network io etherCON] | check |
| 46 | `chauvet-maverick-storm-2-profile` | Chauvet Professional · Maverick Storm 2 Profile | fixture | — | DMX names In/Out [dmx XLR5; In = in, Out = out] · Ethernet names In/Out [sacn etherCON] · Power names In/Out [power powerCON TRUE1] | check |
| 47 | `martin-mac-aura-pxl` | Martin · MAC Aura PXL | fixture | — | DMX names In/Thru [dmx XLR5] · Power names In/Thru [power powerCON TRUE1] | check |
| 48 | `etc-source-four-lustr-x8` | ETC · Source Four LED Series 3 Lustr X8 | fixture | — | DMX names In/Thru [dmx XLR5] · Power names In/Thru [power powerCON TRUE1] | check |
| 49 | `etc-sensor3-48` | ETC · Sensor3 48-module rack | dimmer | — | DMX In names A/B [dmx in XLR5F] · Ethernet [sacn in RJ45] · 48 × Dimmer Out [power out terminal] | check |
| 50 | `etc-response-mk2-4port` | ETC · Response Mk2 Four-Port DMX Gateway | dmx_node | — | Ethernet [sacn in RJ45] · 4 × DMX Out [dmx out XLR5F] | check |
| 51 | `cisco-catalyst-9200-24p` | Cisco · Catalyst 9200-24P | switch | 1U | 24 × GbE PoE+ [network io RJ45] · 4 × SFP Uplink [network io SFP] · Console [rs232 io RJ45] | check |
| 52 | `netgear-m4250-26g4f-poe` | NETGEAR · M4250-26G4F-PoE+ | switch | 1U | 24 × GbE PoE+ [network io RJ45] · 2 × GbE start 25 [network io RJ45] · 4 × SFP [network io SFP] | check |
| 53 | `ubiquiti-usw-pro-24-poe` | Ubiquiti · USW-Pro-24-PoE | switch | 1U | 24 × GbE PoE [network io RJ45] · 2 × SFP+ [network io SFP+] | check |
| 54 | `extron-ipcp-pro-350` | Extron · IPCP Pro 350 | control | 1U | COM 1 RS-232/422/485 [rs422 io Phoenix] · 2 × COM start 2 RS-232 [rs232 io Phoenix] · 2 × IR/Serial [ir out Phoenix] · 4 × Relay [gpio out Phoenix] · 4 × Digital I/O [gpio io Phoenix] · eBUS [rs422 io Phoenix] · 3 × LAN [network io RJ45] | ✓ |
| 55 | `crestron-cp4n` | Crestron · CP4-N | control | 1U | 2 × COM [rs232 io DB9] · 8 × IR/Serial [ir out Phoenix] · 8 × Relay [gpio out Phoenix] · 8 × Versiport [gpio io Phoenix] · Cresnet [rs422 io Phoenix] · LAN [network io RJ45] · Control Subnet [network io RJ45] | check |

**Church-common additions (2026, Knox parity row 12).** Built-in templates added after the starter set, each with `source_url` (the manufacturer page, spec sheet or manual it was checked against) and no "not verified" note; only I/O the source lists is modelled (FR-LIB-01). Behringer ULTRANET ports use the `ultranet` medium (Appendix A); StageConnect has no medium of its own and uses `other` (with the channel count); the QuickQ Ethernet port is `sacn` (it carries sACN or Art-Net) so drafts link it to a DMX node. Gaps the sources leave open stay open and are named in each template's `notes`: no RU for the WING Rack, no audio-out / MIDI for the QuickQ 20 / 30 (footnoted on the product pages), no audio-in connector for the QuickQ 20 / 30. `qsc-k12-2` (#29) was re-checked against the same K.2 sheet as the K8.2 / K10.2.

| # | id | Manufacturer · Model | kind | RU / width | Ports | Src |
| --- | --- | --- | --- | --- | --- | --- |
| E1 | `behringer-s16` | Behringer · S16 | stage_io | 2U | 16 × Mic In [analog in XLR3F] · 8 × XLR Out [analog out XLR3M] · Phones [analog out TRS 1/4"] · AES50 names A/B [aes50 io etherCON ch48] · ULTRANET [ultranet out RJ45 ch16] · 2 × ADAT Out [adat out TOSLINK ch8] · MIDI names In/Out [midi io DIN5] · USB [usb io USB-B] | ✓ [source](https://www.behringer.com/en/products/0606-ABC) |
| E2 | `behringer-x32-rack` | Behringer · X32 Rack | console | 3U | 16 × Mic In [analog in XLR3F] · Talkback In [analog in XLR3F] · 6 × Aux In [analog in TRS 1/4"] · RCA In names L/R [analog in RCA] · 8 × XLR Out [analog out XLR3M] · 6 × Aux Out [analog out TRS 1/4"] · RCA Out names L/R [analog out RCA] · Monitor Out names L/R [analog out TRS 1/4"] · Phones [analog out TRS 1/4"] · AES50 names A/B [aes50 io etherCON ch48] · Card Slot [other io ch32] · ULTRANET [ultranet out RJ45 ch16] · MIDI names In/Out [midi io DIN5] · Ethernet [network io RJ45] · USB [usb io USB-A] | ✓ [source](https://www.behringer.com/en/products/0604-AAA) |
| E3 | `behringer-x32-compact` | Behringer · X32 Compact | console | — | 16 × Mic In [analog in XLR3F] · Talkback In [analog in XLR3F] · 6 × Aux In [analog in TRS 1/4"] · RCA In names L/R [analog in RCA] · 8 × XLR Out [analog out XLR3M] · 6 × Aux Out [analog out TRS 1/4"] · RCA Out names L/R [analog out RCA] · Monitor Out names L/R [analog out TRS 1/4"] · 2 × Phones [analog out TRS 1/4"] · AES Out [aes3 out XLR3M ch2] · AES50 names A/B [aes50 io etherCON ch48] · Card Slot [other io ch32] · ULTRANET [ultranet out RJ45 ch16] · MIDI names In/Out [midi io DIN5] · Ethernet [network io RJ45] · USB [usb io USB-A] | ✓ [source](https://www.behringer.com/en/products/0603-AAB) |
| E4 | `behringer-wing-rack` | Behringer · WING Rack | console | — | 24 × Mic In [analog in XLR/TRS combo] · 8 × XLR Out [analog out XLR3M] · 5 × Phones [analog out TRS 1/4"] · AES In [aes3 in XLR3F ch2] · AES Out [aes3 out XLR3M ch2] · AES50 names A/B/C [aes50 io etherCON ch48] · StageConnect [other io XLR3F ch32] · Expansion Card [other io ch64] · MIDI names In/Out [midi io DIN5] · 2 × GPIO [gpio io TRS 1/4"] · USB Audio [usb io USB-B ch48] · USB Host [usb io USB-A] · 2 × Ethernet [network io RJ45] | ✓ [source](https://www.behringer.com/en/products/0604-AAE) |
| E5 | `allen-heath-sq-6` | Allen & Heath · SQ-6 | console | — | 24 × Mic In [analog in XLR3F] · Talkback In [analog in XLR3F] · ST In names ST1 L/ST1 R/ST2 L/ST2 R [analog in TRS 1/4"] · ST3 In [analog in TRS 3.5mm] · 14 × XLR Out [analog out XLR3M] · Out names A/B [analog out TRS 1/4"] · AES Out [aes3 out XLR3M ch2] · SLink [snake io etherCON ch128] · I/O Port [other io] · USB [usb io USB-B] · Network [network io RJ45] | ✓ [source](https://www.allen-heath.com/hardware/sq/sq-6/) |
| E6 | `allen-heath-sq-7` | Allen & Heath · SQ-7 | console | — | 32 × Mic In [analog in XLR3F] · Talkback In [analog in XLR3F] · ST In names ST1 L/ST1 R/ST2 L/ST2 R [analog in TRS 1/4"] · ST3 In [analog in TRS 3.5mm] · 16 × XLR Out [analog out XLR3M] · Out names A/B [analog out TRS 1/4"] · AES Out [aes3 out XLR3M ch2] · SLink [snake io etherCON ch128] · I/O Port [other io] · USB [usb io USB-B] · Network [network io RJ45] | ✓ [source](https://www.allen-heath.com/hardware/sq/sq-7/) |
| E7 | `shure-qlxd4` | Shure · QLXD4 | wireless_rx | 1U half | Antenna names A/B [rf in BNC] · XLR Out [analog out XLR3M] · Instrument Out [analog out TRS 1/4"] · Network [network io RJ45] | ✓ [source](https://www.shure.com/en-US/products/wireless-systems/qlx-d_digital_wireless/qlxd4) |
| E8 | `shure-slxd4` | Shure · SLXD4 | wireless_rx | 1U half | Antenna names A/B [rf in BNC] · XLR Out [analog out XLR3M] · 1/4" Out [analog out TRS 1/4"] · Network [network io RJ45] | ✓ [source](https://pubs.shure.com/view/guide/SLXD/en-US.pdf) |
| E9 | `chamsys-quickq-10` | ChamSys · QuickQ 10 | lighting_console | — | DMX Out [dmx out XLR5F] · Ethernet [sacn io RJ45] · 2 × USB [usb io USB-A] · HDMI Out [hdmi out HDMI-A] · Audio In [analog in TRS 3.5mm] · Audio Out [analog out TRS 3.5mm] | ✓ [source](https://chamsyslighting.com/product/quickq-10/) |
| E10 | `chamsys-quickq-20` | ChamSys · QuickQ 20 | lighting_console | — | 2 × DMX Out [dmx out XLR5F] · Ethernet [sacn io RJ45] · 2 × USB [usb io USB-A] · HDMI Out [hdmi out HDMI-A] · Audio In [analog in] | ✓ [source](https://chamsyslighting.com/product/quickq-20/) |
| E11 | `chamsys-quickq-30` | ChamSys · QuickQ 30 | lighting_console | — | 3 × DMX Out [dmx out XLR5F] · Ethernet [sacn io RJ45] · 2 × USB [usb io USB-A] · HDMI Out [hdmi out HDMI-A] · Audio In [analog in] | ✓ [source](https://chamsyslighting.com/product/quickq-30/) |
| E12 | `qsc-k8-2` | QSC · K8.2 | speaker | — | 2 × Input [analog in XLR/TRS combo] · Stereo In [analog in TRS 3.5mm] · 2 × Thru [analog out XLR3M] · Mix Out [analog out XLR3M] · Power In [power in IEC C14] | ✓ [source](https://www.qscaudio.com/resource-files/productresources/spk/k.2/q_spk_k2_specs.pdf) |
| E13 | `qsc-k10-2` | QSC · K10.2 | speaker | — | 2 × Input [analog in XLR/TRS combo] · Stereo In [analog in TRS 3.5mm] · 2 × Thru [analog out XLR3M] · Mix Out [analog out XLR3M] · Power In [power in IEC C14] | ✓ [source](https://www.qscaudio.com/resource-files/productresources/spk/k.2/q_spk_k2_specs.pdf) |
| E14 | `ptzoptics-move-4k` | PTZOptics · Move 4K | camera | — | HDMI Out [hdmi out HDMI-A] · SDI Out [sdi out BNC] · LAN [ndi io RJ45] · USB [usb out USB-A] · Audio In [analog in TRS 3.5mm] · Audio Out [analog out TRS 3.5mm] · RS-232 names In/Out [rs232 io mini DIN 8] · RS-485 [rs422 io Phoenix] · DC In [power_dc in barrel] | ✓ [source](https://docs.ptzoptics.com/docs/cameras/move-4k/technical-specs/) |


**Allen & Heath dLive additions (2026).** The dLive family as built-in templates, each checked against an Allen & Heath datasheet, getting-started guide, product page or fitting note (`source_url`), with no "not verified" note; only I/O the source lists is modelled (FR-LIB-01). `allen-heath-dlive-dm32` (#19) was re-checked and replaced by D9. `model` is the product code (`DM32`, `S5000`, `M-DL-DANT64`) so discovery and import suggestions match it; `name` is the descriptive name. The mix engine lives in the MixRack (128 inputs, 64 mix buses, 24 DCAs, 16 RackFX per the datasheets, in each MixRack's `notes`); Surfaces are controls plus local I/O on the gigaACE link. gigaACE, DX and GX links use the `snake` medium (drafts link a DX / GX expander to the MixRack over it, §6.9.5b), ME is `other`, and the I/O Port option-card slots are `other io ch128` (`ch64` for 64-channel cards). There is no slot / card model, so each option card and each DX32 module is its own template with a `Host I/O Port` (or `Host DX32 Slot`) to cable to the host's I/O Port (or Module Slot). Fixed expanders (DX, GX, DT) use routing `indexed`: input n rides channel n of the link. Gaps the sources leave open stay open and are named in each template's `notes`: no RU for the Surfaces, the DX168 / DT168 / DX164-W / DT164-W, the DX88-P and the DX Hub (rack kits are optional and their RU is not published); no weight or power except for the MixRacks and the DX32; connectors unstated for the Dante and fibreACE card Port B, the DX Hub, the DX88-P DX ports and the GX inputs / DX ports; the DX012 analog / AES switching is modelled as analog; superMADI links are 64 channels (the 48 kHz figure). Console channel lists are not part of a template (§4.3.17): a dLive channel list comes from the console CSV template or the inspector until there is a dLive show-file importer, which needs a real dLive show file to build and test against.

| # | id | Manufacturer · Model | kind | RU / width | Ports | Src |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | `allen-heath-dlive-s3000` | Allen & Heath · dLive S3000 Surface | console | — | 8 × Mic In [analog in XLR3F] · 2 × AES In [aes3 in XLR3F ch2] · 8 × Line Out [analog out XLR3M] · 3 × AES Out [aes3 out XLR3M ch2] · 2 × I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE names A/B [snake io etherCON ch128] · DX names 5/6 [snake io etherCON ch32] · Word Clock names In/Out [sync io BNC] · USB [usb io USB-A] · USB Front names Record/Data [usb io] · Screen Out [video out VGA] · Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40830747674769-dLive-S-Class-Surface-Getting-Started-Guide) |
| D2 | `allen-heath-dlive-s5000` | Allen & Heath · dLive S5000 Surface | console | — | 8 × Mic In [analog in XLR3F] · 2 × AES In [aes3 in XLR3F ch2] · 8 × Line Out [analog out XLR3M] · 3 × AES Out [aes3 out XLR3M ch2] · 2 × I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE names A/B [snake io etherCON ch128] · DX names 5/6 [snake io etherCON ch32] · Word Clock names In/Out [sync io BNC] · USB [usb io USB-A] · USB Front names Record/Data [usb io] · Screen Out [video out VGA] · 2 × Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40830747674769-dLive-S-Class-Surface-Getting-Started-Guide) |
| D3 | `allen-heath-dlive-s7000` | Allen & Heath · dLive S7000 Surface | console | — | 8 × Mic In [analog in XLR3F] · 2 × AES In [aes3 in XLR3F ch2] · 8 × Line Out [analog out XLR3M] · 3 × AES Out [aes3 out XLR3M ch2] · 2 × I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE names A/B [snake io etherCON ch128] · DX names 5/6 [snake io etherCON ch32] · Word Clock names In/Out [sync io BNC] · USB [usb io USB-A] · USB Front names Record/Data [usb io] · Screen Out [video out VGA] · 2 × Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40830747674769-dLive-S-Class-Surface-Getting-Started-Guide) |
| D4 | `allen-heath-dlive-c1500` | Allen & Heath · dLive C1500 Surface | console | — | 6 × Mic In [analog in XLR3F] · AES In [aes3 in XLR3F ch2] · 6 × Line Out [analog out XLR3M] · AES Out [aes3 out XLR3M ch2] · I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE [snake io etherCON ch128] · DX [snake io etherCON ch32] · Word Clock [sync io BNC] · USB Front names Record/Data [usb io] · Screen Out [video out VGA] · 2 × Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40859247877137-dLive-C-Class-Surface-Getting-Started-Guide) |
| D5 | `allen-heath-dlive-cti-1500` | Allen & Heath · dLive CTi-1500 Surface | console | — | 6 × Mic In [analog in XLR3F] · AES In [aes3 in XLR3F ch2] · 6 × Line Out [analog out XLR3M] · AES Out [aes3 out XLR3M ch2] · I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE [snake io etherCON ch128] · DX [snake io etherCON ch32] · Word Clock [sync io BNC] · USB Front names Record/Data [usb io] · Screen Out [video out VGA] · 2 × Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40859247877137-dLive-C-Class-Surface-Getting-Started-Guide) |
| D6 | `allen-heath-dlive-c2500` | Allen & Heath · dLive C2500 Surface | console | — | 6 × Mic In [analog in XLR3F] · AES In [aes3 in XLR3F ch2] · 6 × Line Out [analog out XLR3M] · AES Out [aes3 out XLR3M ch2] · I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE [snake io etherCON ch128] · DX [snake io etherCON ch32] · Word Clock [sync io BNC] · USB Front names Record/Data [usb io] · Screen Out [video out VGA] · Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40859247877137-dLive-C-Class-Surface-Getting-Started-Guide) |
| D7 | `allen-heath-dlive-c3500` | Allen & Heath · dLive C3500 Surface | console | — | 6 × Mic In [analog in XLR3F] · AES In [aes3 in XLR3F ch2] · 6 × Line Out [analog out XLR3M] · AES Out [aes3 out XLR3M ch2] · I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE [snake io etherCON ch128] · DX [snake io etherCON ch32] · Word Clock [sync io BNC] · USB Front names Record/Data [usb io] · Screen Out [video out VGA] · Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40859247877137-dLive-C-Class-Surface-Getting-Started-Guide) |
| D8 | `allen-heath-dlive-dm0` | Allen & Heath · dLive DM0 MixRack | console | 4U | 3 × I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE names A/B [snake io etherCON ch128] · DX names 1/2/3/4 [snake io etherCON ch32] · ME [other out etherCON ch40] · Word Clock names In/Out [sync io BNC] · Phones [analog out TRS 1/4"] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40789319135121-DM0-Getting-Started-Guide) |
| D9 | `allen-heath-dlive-dm32` | Allen & Heath · dLive DM32 MixRack | console | 7U | 32 × Mic In [analog in XLR3F] · 16 × Line Out [analog out XLR3M] · 3 × I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE names A/B [snake io etherCON ch128] · DX names 1/2/3/4 [snake io etherCON ch32] · ME [other out etherCON ch40] · Word Clock names In/Out [sync io BNC] · Phones [analog out TRS 1/4"] | ✓ [source](https://www.allen-heath.com/content/uploads/2023/07/DM32-Datasheet-2.pdf) |
| D10 | `allen-heath-dlive-dm48` | Allen & Heath · dLive DM48 MixRack | console | 8U | 48 × Mic In [analog in XLR3F] · 24 × Line Out [analog out XLR3M] · 3 × I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE names A/B [snake io etherCON ch128] · DX names 1/2/3/4 [snake io etherCON ch32] · ME [other out etherCON ch40] · Word Clock names In/Out [sync io BNC] · Phones [analog out TRS 1/4"] | ✓ [source](https://www.allen-heath.com/content/uploads/2023/07/DM48-Datasheet-2.pdf) |
| D11 | `allen-heath-dlive-dm64` | Allen & Heath · dLive DM64 MixRack | console | 10U | 64 × Mic In [analog in XLR3F] · 32 × Line Out [analog out XLR3M] · 3 × I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE names A/B [snake io etherCON ch128] · DX names 1/2/3/4 [snake io etherCON ch32] · ME [other out etherCON ch40] · Word Clock names In/Out [sync io BNC] · Phones [analog out TRS 1/4"] | ✓ [source](https://www.allen-heath.com/content/uploads/2023/07/DM64-Datasheet-2.pdf) |
| D12 | `allen-heath-dlive-cdm32` | Allen & Heath · dLive CDM32 MixRack | console | 5U | 32 × Mic In [analog in XLR3F] · 16 × Line Out [analog out XLR3M] · I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE [snake io etherCON ch128] · DX names 1/3 [snake io etherCON ch32] · ME [other out etherCON ch40] · Word Clock [sync io BNC] · Phones [analog out TRS 1/4"] | ✓ [source](https://www.allen-heath.com/content/uploads/2023/07/CDM32-Datasheet-1-1.pdf) |
| D13 | `allen-heath-dlive-cdm48` | Allen & Heath · dLive CDM48 MixRack | console | 7U | 48 × Mic In [analog in XLR3F] · 24 × Line Out [analog out XLR3M] · I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE [snake io etherCON ch128] · DX names 1/3 [snake io etherCON ch32] · ME [other out etherCON ch40] · Word Clock [sync io BNC] · Phones [analog out TRS 1/4"] | ✓ [source](https://www.allen-heath.com/content/uploads/2023/07/CDM48-Datasheet-1-1.pdf) |
| D14 | `allen-heath-dlive-cdm64` | Allen & Heath · dLive CDM64 MixRack | console | 8U | 64 × Mic In [analog in XLR3F] · 32 × Line Out [analog out XLR3M] · I/O Port [other io ch128] · 2 × Network [network io RJ45] · gigaACE [snake io etherCON ch128] · DX names 1/3 [snake io etherCON ch32] · ME [other out etherCON ch40] · Word Clock [sync io BNC] · Phones [analog out TRS 1/4"] | ✓ [source](https://www.allen-heath.com/content/uploads/2023/07/CDM64-Datasheet-1.pdf) |
| D15 | `allen-heath-dx168` | Allen & Heath · DX168 | stage_io | — | 16 × Mic In [analog in XLR3F] · 8 × Line Out [analog out XLR3M] · DX names A/B [snake io etherCON ch32]; routing `indexed` | ✓ [source](https://www.allen-heath.com/hardware/everything-i-o/dx168/) |
| D16 | `allen-heath-dx168-r` | Allen & Heath · DX168-R | stage_io | 2U | 16 × Mic In [analog in XLR3F] · 8 × Line Out [analog out XLR3M] · DX names A/B [snake io etherCON ch32]; routing `indexed` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/53642423199377-DX168-R-Getting-Started-Guide) |
| D17 | `allen-heath-dx164-w` | Allen & Heath · DX164-W | stage_io | — | 16 × Mic In [analog in XLR3F] · 4 × Line Out [analog out XLR3M] · DX names A/B [snake io etherCON ch32]; routing `indexed` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40435977847441-DX164-W-Getting-Started-Guide) |
| D18 | `allen-heath-dx84` | Allen & Heath · DX84 | stage_io | 1U | 8 × Mic In [analog in XLR3F] · 4 × Line Out [analog out XLR3M] · DX names A/B [snake io etherCON ch32]; routing `indexed` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/53610000752785-DX84-Getting-Started-Guide) |
| D19 | `allen-heath-dx88-p` | Allen & Heath · DX88-P | stage_io | — | 8 × Mic In [analog in Phoenix] · 8 × Line Out [analog out Phoenix] · DX names A/B [snake io ch32]; routing `indexed` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40220128010001-DX88-P-Getting-Started-Guide) |
| D20 | `allen-heath-dx012` | Allen & Heath · DX012 | stage_io | 1U | 12 × Line Out [analog out XLR3M] · DX names A/B [snake io etherCON ch32]; routing `indexed` | ✓ [source](https://www.allen-heath.com/hardware/everything-i-o/dx012/) |
| D21 | `allen-heath-dx32` | Allen & Heath · DX32 | stage_io | 4U | 4 × Module Slot [other io ch8] · DX names A/B [snake io etherCON ch32] | ✓ [source](https://www.allen-heath.com/content/uploads/2023/06/DX32-Datasheet-2.pdf) |
| D22 | `allen-heath-dx-hub` | Allen & Heath · DX Hub | stage_io | — | gigaACE [snake io ch128] · DX names 1/2/3/4 [snake io ch32] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40250077208721-DX-Hub-Getting-Started-Guide) |
| D23 | `allen-heath-gx4816` | Allen & Heath · GX4816 | stage_io | 5U | GX [snake io etherCON ch128] · 48 × Mic In [analog in] · 16 × Line Out [analog out XLR3M] · DX names 1/2 [snake io ch32]; routing `indexed` | ✓ [source](https://www.allen-heath.com/hardware/everything-i-o/gx4816/) |
| D24 | `allen-heath-gx2412` | Allen & Heath · GX2412 | stage_io | 3U | GX [snake io etherCON ch128] · 24 × Mic In [analog in] · 12 × Line Out [analog out XLR3M] · DX names 1/2 [snake io ch32]; routing `indexed` | ✓ [source](https://www.allen-heath.com/hardware/everything-i-o/gx2412/) |
| D25 | `allen-heath-dt168` | Allen & Heath · DT168 | stage_io | — | 16 × Mic In [analog in XLR3F] · 8 × Line Out [analog out XLR3M] · Dante names Primary/Secondary [dante io etherCON ch16]; `dante_channels {tx 16, rx 8}`; routing `indexed` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40225664374289-DT168-Getting-Started-Guide) |
| D26 | `allen-heath-dt164-w` | Allen & Heath · DT164-W | stage_io | — | 16 × Mic In [analog in XLR3F] · 4 × Line Out [analog out XLR3M] · Dante names Primary/Secondary [dante io etherCON ch16]; `dante_channels {tx 16, rx 4}`; routing `indexed` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40251084817169-DT164-W-Getting-Started-Guide) |
| D27 | `allen-heath-dx32-m-ain` | Allen & Heath · DX32 M-AIN Input Module | converter | — | 8 × Mic In [analog in XLR3F] · Host DX32 Slot [other io ch8] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/39972838290833-DX32-Getting-Started-Guide) |
| D28 | `allen-heath-dx32-m-aout` | Allen & Heath · DX32 M-AOUT Output Module | converter | — | 8 × Line Out [analog out XLR3M] · Host DX32 Slot [other io ch8] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/39972838290833-DX32-Getting-Started-Guide) |
| D29 | `allen-heath-dx32-m-din` | Allen & Heath · DX32 M-DIN AES Input Module | converter | — | 4 × AES In [aes3 in XLR3F ch2] · Host DX32 Slot [other io ch8] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/39972838290833-DX32-Getting-Started-Guide) |
| D30 | `allen-heath-dx32-m-dout` | Allen & Heath · DX32 M-DOUT AES Output Module | converter | — | 4 × AES Out [aes3 out XLR3M ch2] · Host DX32 Slot [other io ch8] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/39972838290833-DX32-Getting-Started-Guide) |
| D31 | `allen-heath-dx32-prime-in` | Allen & Heath · DX32 PRIME Input Module (M-DX32-INPR) | converter | — | 8 × Mic In [analog in XLR3F] · Host DX32 Slot [other io ch8] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/48830893970193-DX-GX-System-Guide) |
| D32 | `allen-heath-dx32-prime-out` | Allen & Heath · DX32 PRIME Output Module (M-DX32-OUTPR) | converter | — | 8 × Line Out [analog out XLR3M] · Host DX32 Slot [other io ch8] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/48830893970193-DX-GX-System-Guide) |
| D33 | `allen-heath-m-dl-dant64` | Allen & Heath · dLive Dante 64x64 Card (M-DL-DANT64) | converter | — | Dante names Primary/Secondary [dante io ch64] · Control Network [network io] · Host I/O Port [other io ch64]; `dante_channels {tx 64, rx 64}` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40487771409937-M-DL-DANT64-M-DL-DANT128-Fitting-Note) |
| D34 | `allen-heath-m-dl-dant128` | Allen & Heath · dLive Dante 128x128 Card (M-DL-DANT128) | converter | — | Dante names Primary/Secondary [dante io ch128] · Control Network [network io] · Host I/O Port [other io ch128]; `dante_channels {tx 128, rx 128}` | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40487771409937-M-DL-DANT64-M-DL-DANT128-Fitting-Note) |
| D35 | `allen-heath-m-dl-gace` | Allen & Heath · dLive gigaACE Card (M-DL-GACE) | converter | — | gigaACE names A/B [snake io etherCON ch128] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40496737174801-M-DL-GACE-fitting-note) |
| D36 | `allen-heath-m-dl-gopt` | Allen & Heath · dLive fibreACE Card (M-DL-GOPT) | converter | — | Port A Optical [fiber io opticalCON ch128] · Port A Copper [snake io etherCON ch128] · Port B [fiber io ch128] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40495217801233-M-DL-GOPT-fibreACE-fitting-note) |
| D37 | `allen-heath-m-dl-smadi` | Allen & Heath · dLive superMADI Card (M-DL-SMADI) | converter | — | 4 × Link In [madi in BNC ch64] · 4 × Link Out [madi out BNC ch64] · 4 × Link SFP start 5 [madi io SFP ch64] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40502416581905-M-DL-SMADI-fitting-note) |
| D38 | `allen-heath-m-dl-waves3` | Allen & Heath · dLive Waves V3 Card (M-DL-WAVES3) | converter | — | 3 × SoundGrid [network io etherCON] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40488232359569-M-DL-WAVES3-fitting-note) |
| D39 | `allen-heath-m-dl-aes10o` | Allen & Heath · dLive AES3 Card 10 out (M-DL-AES10O) | converter | — | 5 × AES Out [aes3 out XLR3M ch2] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40489352616977-M-DL-AES-fitting-note) |
| D40 | `allen-heath-m-dl-aes2i8o` | Allen & Heath · dLive AES3 Card 2 in / 8 out (M-DL-AES2I8O) | converter | — | AES In [aes3 in XLR3F ch2] · 4 × AES Out [aes3 out XLR3M ch2] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40489352616977-M-DL-AES-fitting-note) |
| D41 | `allen-heath-m-dl-aes4i6o` | Allen & Heath · dLive AES3 Card 4 in / 6 out (M-DL-AES4I6O) | converter | — | 2 × AES In [aes3 in XLR3F ch2] · 3 × AES Out [aes3 out XLR3M ch2] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40489352616977-M-DL-AES-fitting-note) |
| D42 | `allen-heath-m-dl-aes6i4o` | Allen & Heath · dLive AES3 Card 6 in / 4 out (M-DL-AES6I4O) | converter | — | 3 × AES In [aes3 in XLR3F ch2] · 2 × AES Out [aes3 out XLR3M ch2] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40489352616977-M-DL-AES-fitting-note) |
| D43 | `allen-heath-m-dl-dxlink` | Allen & Heath · dLive DX Link Card (M-DL-DXLINK) | converter | — | 4 × DX Link [snake io etherCON ch32] · Host I/O Port [other io ch128] | ✓ [source](https://support.allen-heath.com/hc/en-gb/articles/40490513360785-M-DL-DXLINK-fitting-note) |

Plus two generic templates (not counted above, IDs reserved): `generic-dmx-splitter-6` (dmx_node: DMX In [dmx in], DMX Thru [dmx out], 6 × DMX Out [dmx out]) and `generic-pdu-8` (power, 1U: Power In [power in IEC C14], 8 × Outlet [power out IEC C13]).

Routing overrides: `speaker`-kind and `fixture`-kind templates use the kind default `passthrough`; templates #46–#48 rely on passthrough pairing (`DMX In`/`DMX Out|Thru` stems → `dmx`; `Power In`/`Power Out|Thru` → `power`), so their group names MUST be `DMX` with names `In`/`Out`|`Thru` expanded as ids `dmx-in`, `dmx-out`/`dmx-thru` and `dir` set per name (template groups may carry `"dirs": {"In": "in", "Out": "out"}` to give per-name directions; §4.4.3 applies `dirs[name]` when present, else `dir`). DMX footprints (`dmx_footprint`) are left `null` because they depend on the fixture mode.

---

## Appendix F — Checklist & lexicon formats (seed content, W6)

All files are UTF-8 JSON with `"version": 1`. Extension dirs (`FATHOM_CHECKLISTS`, plugin-registered) may contain files with the same names; their entries are **appended** (same `id` within the same key replaces).

### F.1 `fathom/checklists/symptoms.json`

```json
{
  "version": 1,
  "symptoms": {
    "no_audio":   {"discipline": "audio",    "phrases": ["no audio", "no sound", "silent", "can't hear", "cant hear", "cannot hear", "muted", "nothing coming through", "dead mic", "mic not working", "no signal"]},
    "noise":      {"discipline": "audio",    "phrases": ["hum", "buzz", "noise", "crackle", "static", "hiss", "distortion", "distorted"]},
    "feedback":   {"discipline": "audio",    "phrases": ["feedback", "ringing", "squeal", "howl"]},
    "dropout":    {"discipline": "audio",    "phrases": ["dropout", "drops out", "dropping out", "cutting out", "cuts out", "intermittent", "glitch"]},
    "latency":    {"discipline": "audio",    "phrases": ["latency", "lip sync", "out of sync", "delayed", "echo"]},
    "no_video":   {"discipline": "video",    "phrases": ["no video", "no picture", "black screen", "blank screen", "no image", "blue screen", "no input", "no signal on the screen"]},
    "flicker":    {"discipline": "video",    "phrases": ["flicker", "flickering", "flashing", "sparkles", "snow"]},
    "wrong_source": {"discipline": "video",  "phrases": ["wrong source", "wrong input", "wrong camera", "wrong picture"]},
    "lighting_no_response": {"discipline": "lighting", "phrases": ["not responding", "lights not working", "fixture not responding", "no dmx", "lights won't", "stuck on", "not changing"]},
    "no_network": {"discipline": "network",  "phrases": ["offline", "not on the network", "can't see", "cannot see", "not discovered", "no link", "no connection", "disconnected"]},
    "no_power":   {"discipline": "power",    "phrases": ["no power", "won't turn on", "wont turn on", "not powering", "tripped", "dead"]}
  },
  "discipline_words": {
    "audio": ["audio", "sound", "mic", "mics", "microphone", "speaker", "speakers", "mix", "vocal", "vocals"],
    "video": ["video", "picture", "screen", "image", "display", "camera"],
    "lighting": ["light", "lights", "lighting", "dmx", "fixture", "fixtures", "dimmer"],
    "network": ["network", "ip", "ethernet", "wifi"],
    "power": ["power", "breaker", "outlet"]
  },
  "positive": ["fine", "works", "working", "is ok", "is okay", "okay", "good", "great", "no problem", "no problems"],
  "stopwords": ["the", "a", "an", "is", "are", "was", "has", "have", "had", "but", "and", "on", "in", "of", "to", "from", "my", "our", "it", "its", "it's", "no", "not", "there", "this", "that", "we", "i", "for", "with", "at", "any", "all", "now"]
}
```

Matching: lowercase, longest phrase first across all symptoms; ties broken by the discipline whose `discipline_words` occur in the question.

### F.2 `fathom/checklists/synonyms.json`

```json
{
  "version": 1,
  "roles": [
    {"phrases": ["livestream", "live stream", "stream", "streaming", "restream", "youtube", "facebook live", "webcast", "online service"], "kinds": ["stream", "encoder"]},
    {"phrases": ["house sound", "house", "mains", "main speakers", "the pa", "pa", "front of house speakers", "room sound"], "kinds": ["speaker", "amp", "pa"]},
    {"phrases": ["subs", "subwoofers", "sub"], "kinds": ["speaker", "pa"], "name_contains": ["sub"]},
    {"phrases": ["monitors", "wedges", "in-ears", "in ears", "iems", "iem"], "kinds": ["iem"]},
    {"phrases": ["projector", "projectors"], "kinds": ["projector"]},
    {"phrases": ["screen", "screens", "tv", "tvs", "display", "displays", "confidence monitor"], "kinds": ["display", "projector"]},
    {"phrases": ["camera", "cameras", "ptz"], "kinds": ["camera"]},
    {"phrases": ["recording", "recorder", "multitrack"], "kinds": ["recorder", "computer"]},
    {"phrases": ["wireless", "wireless mics", "handhelds", "lavs", "lav"], "kinds": ["wireless_rx", "mic"]},
    {"phrases": ["console", "desk", "board", "mixer"], "kinds": ["console"]},
    {"phrases": ["lighting console", "light board", "lighting desk"], "kinds": ["lighting_console"]},
    {"phrases": ["lights", "fixtures", "movers", "moving lights"], "kinds": ["fixture", "dimmer"]},
    {"phrases": ["switcher", "vision mixer"], "kinds": ["video_switcher"]},
    {"phrases": ["network switch", "switch"], "kinds": ["switch", "network"]}
  ]
}
```

A role resolves to the devices of those kinds in the question's room (document order), filtered by `name_contains` (case-insensitive) when given. Exact device-name search hits (score 100) take precedence over role phrases for the same words (e.g. "Sound Board").

### F.3 `fathom/checklists/kinds.json` (seed; W6 adds at least 2 checks for every kind of Appendix A.1)

```json
{
  "version": 1,
  "kinds": {
    "stage_io": [
      {"id": "output-up", "symptoms": ["no_audio", "dropout"], "when": {"port_dir": "out"}, "text": "Confirm the **{port}** output is up on {device}{feeds}.", "note": "check output level"},
      {"id": "input-gain", "symptoms": ["no_audio", "noise"], "when": {"port_dir": "in"}, "text": "Check the head-amp gain, +48V and pad for **{port}** on {device}."},
      {"id": "link-lights", "symptoms": ["no_audio", "dropout", "no_network"], "when": {"medium": ["dante", "snake", "aes50", "avb", "network"]}, "text": "Check the link/sync lights on {device}'s **{port}** port."}
    ],
    "console": [
      {"id": "channel-routing", "symptoms": ["no_audio"], "when": {"port_dir": "out"}, "text": "On {device}, check that the bus feeding **{port}** is unmuted, its fader is up and the channels are assigned to it."},
      {"id": "input-patch", "symptoms": ["no_audio"], "when": {"port_dir": "in"}, "text": "On {device}, confirm **{port}** is patched to the channel you expect and the channel is unmuted."}
    ],
    "video_switcher": [
      {"id": "program-meter", "symptoms": ["no_audio"], "when": {"port_dir": "out", "medium": ["usb", "hdmi", "sdi", "network"]}, "text": "Check levels on the {device}'s Program meter before it reaches {next_device}."},
      {"id": "program-source", "symptoms": ["no_video", "wrong_source"], "when": {"port_dir": "out"}, "text": "Make sure the right source is on Program on {device} and **{port}** is set to Program, not Preview or Multiview."},
      {"id": "input-format", "symptoms": ["no_video", "flicker"], "when": {"port_dir": "in"}, "text": "Check that the source on **{port}** matches {device}'s video format (resolution and frame rate)."}
    ],
    "stream": [
      {"id": "stream-source", "symptoms": ["no_audio", "no_video"], "when": {"port_dir": "in"}, "text": "In the streaming software for {device}, confirm the input is **{port}** and its audio is not muted."}
    ],
    "speaker": [
      {"id": "amp-power", "symptoms": ["no_audio", "no_power"], "when": {}, "text": "Check that {device} (or its amplifier) is powered and its input level is up."}
    ],
    "fixture": [
      {"id": "dmx-address", "symptoms": ["lighting_no_response"], "when": {}, "text": "Check {device}'s DMX address and mode match the patch, and that the DMX signal LED is lit."}
    ]
  }
}
```

### F.4 `fathom/checklists/media.json` (seed)

For medium checks `{device}`/`{port}` = the cable's from end and `{next_device}`/`{next_port}` = its to end.

```json
{
  "version": 1,
  "media": {
    "analog": [{"id": "reseat", "symptoms": ["no_audio", "noise", "dropout"], "text": "Re-seat or swap the cable from {device} **{port}** to {next_device} **{next_port}**."}],
    "usb":    [{"id": "usb-device", "symptoms": ["no_audio", "no_video"], "text": "Check the USB cable from {device} to {next_device} and that the computer sees {device} as an audio/video input."}],
    "hdmi":   [{"id": "hdmi-handshake", "symptoms": ["no_video", "no_audio", "flicker"], "text": "Re-seat the HDMI cable from {device} to {next_device}; long HDMI runs often fail — try a shorter cable."}],
    "sdi":    [{"id": "sdi-format", "symptoms": ["no_video", "flicker"], "text": "Check the SDI cable from {device} to {next_device} and that both ends use the same SDI rate (HD / 3G / 12G)."}],
    "dante":  [{"id": "dante-subscription", "symptoms": ["no_audio", "dropout"], "text": "In Dante Controller, check {next_device}'s subscription to {device} is green (no clock or latency errors)."}],
    "snake":  [{"id": "snake-link", "symptoms": ["no_audio", "dropout"], "text": "Check the digital snake link between {device} and {next_device} (link lights, cable, connectors)."}],
    "rf":     [{"id": "rf-battery", "symptoms": ["no_audio", "dropout", "noise"], "text": "Check batteries, mute switch and RF signal on {device}; make sure it is on {next_device}'s frequency."}],
    "speaker": [{"id": "speaker-cable", "symptoms": ["no_audio", "noise"], "text": "Check the speaker cable from {device} **{port}** to {next_device}."}],
    "network": [{"id": "network-link", "symptoms": ["no_network", "no_audio", "no_video"], "text": "Check the network link between {device} and {next_device} (link light, switch port, VLAN)."}],
    "dmx":    [{"id": "dmx-chain", "symptoms": ["lighting_no_response", "flicker"], "text": "Check the DMX cable from {device} **{port}** to {next_device} and that the end of the chain is terminated."}],
    "sacn":   [{"id": "sacn-universe", "symptoms": ["lighting_no_response"], "text": "Check {next_device} listens to the same sACN universe {device} sends."}],
    "power":  [{"id": "power-feed", "symptoms": ["no_power"], "text": "Check the power feed from {device} to {next_device} (breaker, outlet, cable)."}]
  }
}
```

### F.5 `fathom/checklists/generic.json`

```json
{
  "version": 1,
  "checks": [
    {"id": "power", "symptoms": ["*"], "text": "Make sure every device on the path is powered and not in standby."},
    {"id": "recent-change", "symptoms": ["*"], "text": "Ask what changed since it last worked (a re-patch, a new scene or show file, a firmware update)."},
    {"id": "swap-test", "symptoms": ["no_audio", "no_video", "noise", "dropout"], "text": "Swap in a known-good cable or source to isolate the fault."}
  ]
}
```

### F.6 Template checks (in templates, W2)

`blackmagic-atem-mini-pro` and `-iso` carry (template excerpt):

```json
{"checks": [
  {"id": "audio-on", "symptoms": ["no_audio"], "when": {"port_dir": "in", "medium": ["analog", "hdmi"]},
   "text": "On the {device}'s Audio tab, make sure the **{port}** input is set to ON, not AFV (inputs default to audio-follow-video).",
   "note": "check Audio tab"}
]}
```

With Appendix B this yields exactly the three first checks of §5.10 in that order (pass 1: Audio Rack 1 `output-up`, ATEM `audio-on`, ATEM `program-meter`; then `stream-source` for Restream; pass 2: `analog/reseat`, `usb/usb-device`).

---

## Appendix G — Migration worked example (RRC Littleton excerpt)

v1 input (excerpt of `fathom/samples/rrc-littleton/project.json`; node index in brackets):

```json
{"nodes": [
  {"id": "drums", "label": "Drums", "count": 12, "suffix": "+ TB", "sub": "8 → Neve #1 · 4 + TB → #2", "kind": "source", "group": "A", "column": "sources"},
  {"id": "neve1", "label": "1073OPX #1", "sub": "8 of 8 · drums", "kind": "stage_io", "brand": "neve", "group": "A", "column": "stage_io", "dante": true, "dante_name": "1073OPX-1",
   "ports": [{"name": "Mic/line in", "direction": "in", "medium": "analog", "count": 8}, {"name": "Dante tx", "direction": "out", "medium": "dante", "count": 8}]},
  {"id": "rio3224", "label": "Rio3224", "kind": "stage_io", "brand": "yamaha", "group": "A", "column": "stage_io", "dante": true, "dante_name": "Rio3224",
   "ports": [{"name": "Mic/line in", "direction": "in", "medium": "analog", "count": 32}, {"name": "Line out", "direction": "out", "medium": "analog", "count": 16}, {"name": "AES/EBU out", "direction": "out", "medium": "aes3", "labels": ["1/2", "3/4", "5/6", "7/8"]}]},
  {"id": "rio3224-out", "ref": "rio3224", "label": "Rio3224", "sub": "stage box · AES + line outs", "kind": "stage_io", "brand": "yamaha", "group": "G", "column": "mix", "dante": true}
 ],
 "links": [
  {"from": "drums", "to": "neve1", "medium": "analog", "count": 8, "from_port": "kit mics 1-8", "to_port": "in 1-8", "signal": "kick in/out, snare top/bottom, hi-hat, toms"},
  {"from": "rio3224-out", "to": "la7-1", "medium": "aes3", "count": 2, "label": "AES · L/R", "from_port": "AES out 1/2", "to_port": "AES in A", "signal": "Main L/R"}
 ]}
```

Positions in the full file: `drums` node 0, `neve1` node 6, `rio3224` node 8, `rio3224-out` node 28; the drums→neve1 link is link 0 and rio3224-out→la7-1 is link 15 (cables c-0001…c-0049 are created by links 0–14 per §4.6.5).

v2 output (excerpt):

```json
{
  "devices": [
    {"id": "drums", "name": "Drums", "kind": "source", "room": "main", "system": "main-audio",
     "sub": "8 → Neve #1 · 4 + TB → #2", "count": 12, "suffix": "+ TB",
     "flow": {"group": "A", "column": "sources", "seq": 0},
     "ports": [
       {"id": "kit-mics-1", "name": "kit mics 1", "dir": "out", "medium": "analog", "group": "kit mics", "index": 1, "origin": "link"},
       "… kit-mics-2 … kit-mics-8 …",
       {"id": "oh-l-r-ride-perc-tb-1", "name": "OH L/R, ride, perc, TB 1", "dir": "out", "medium": "analog", "group": "OH L/R, ride, perc, TB", "index": 1, "origin": "link"},
       "… -2 … -5 (link 1: 5 opaque-side ports because the comma split gives 4 parts ≠ 5) …"
     ]},
    {"id": "neve1", "name": "1073OPX #1", "kind": "stage_io", "room": "main", "system": "main-audio",
     "sub": "8 of 8 · drums", "brand": "neve", "dante": true, "dante_name": "1073OPX-1",
     "flow": {"group": "A", "column": "stage_io", "seq": 6},
     "ports": [
       {"id": "mic-line-in-1", "name": "Mic/line in 1", "dir": "in", "medium": "analog", "group": "Mic/line in", "index": 1, "origin": "declared"},
       "… mic-line-in-2 … mic-line-in-8 …",
       {"id": "dante-tx", "name": "Dante tx", "dir": "out", "medium": "dante", "group": "Dante tx", "index": 1, "channels": 8, "origin": "declared"}
     ]},
    {"id": "rio3224", "name": "Rio3224", "kind": "stage_io", "room": "main", "system": "main-audio",
     "lines": ["stage box", "15 of 32 in used", "outputs: see G · PA & zones"], "brand": "yamaha", "dante": true, "dante_name": "Rio3224",
     "flow": {"group": "A", "column": "stage_io", "seq": 8},
     "ports": [
       "… mic-line-in-1 … mic-line-in-32, line-out-1 … line-out-16 …",
       {"id": "aes-ebu-out-1-2", "name": "AES/EBU out 1/2", "dir": "out", "medium": "aes3", "group": "AES/EBU out", "index": 1, "origin": "declared"},
       "… aes-ebu-out-3-4, aes-ebu-out-5-6, aes-ebu-out-7-8 …"
     ]}
  ],
  "rooms": [{"id": "main", "venue": "main", "name": "Main room", "code": "MAIN", "kind": "other",
             "flow": {"columns": ["…v1 columns…"], "groups": ["…v1 groups…"], "spine": {"label": "Dante network", "show": true}, "options": {"…v1 options…": true},
                      "extra_cards": [{"id": "rio3224-out", "device": "rio3224", "seq": 28, "name": "Rio3224", "sub": "stage box · AES + line outs",
                                       "kind": "stage_io", "brand": "yamaha", "group": "G", "column": "mix", "dante": true}]}}],
  "bundles": [
    {"id": "b-0001", "kind": "link", "medium": "analog", "count": 8, "from_text": "kit mics 1-8", "to_text": "in 1-8",
     "signal": "kick in/out, snare top/bottom, hi-hat, toms", "flow": {"seq": 0}}
  ],
  "cables": [
    {"id": "c-0001", "from": {"device": "drums", "port": "kit-mics-1"}, "to": {"device": "neve1", "port": "mic-line-in-1"}, "medium": "analog", "bundle": "b-0001", "flow": {"seq": 0}},
    "… c-0002 … c-0008 (kit-mics-n → mic-line-in-n) …",
    {"id": "c-0050", "from": {"device": "rio3224", "port": "aes-ebu-out-1-2"}, "to": {"device": "la7-1", "port": "aes-in-a"}, "medium": "aes3",
     "label": "AES · L/R", "count": 2, "from_text": "AES out 1/2", "to_text": "AES in A", "signal": "Main L/R",
     "flow": {"seq": 15, "from_card": "rio3224-out"}}
  ]
}
```

Notes: `AES out 1/2` resolves to the declared `aes-ebu-out-1-2` by the trailing-token rule; `la7-1` gets a generated port `aes-in-a` (`dir: in`, `medium: aes3`, `channels: 2`, `origin: link`). The flow adapter turns bundle `b-0001` back into the v1 link `drums → neve1` (count 8, texts and signal from the bundle) and cable `c-0050` into the link `rio3224-out → la7-1` (from `flow.from_card`), which is what makes FR-MIG-03 hold.

<!-- END OF SPEC -->
