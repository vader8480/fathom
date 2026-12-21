# Fathom

[![CI](https://github.com/vader8480/fathom/actions/workflows/ci.yml/badge.svg)](https://github.com/vader8480/fathom/actions/workflows/ci.yml)

**Know your AV system.** Fathom documents audio, video and lighting
systems room by room: every device with its real ports, every cable
port-to-port with its tag, the network, DMX patch, racks, floor plans and
inventory. It reads the exports you already have (Yamaha console CSV, Dante
Controller presets and Device Info, Waves racks, ETC Eos / USITT ASCII /
Lightwright patch, Blackmagic Videohub dumps, ATEM settings, any device or
cable spreadsheet) and turns them into a live "stage to speaker to stream"
map, an interactive patch view, schedules, printable labels, QR-coded device
pages and a troubleshooting assistant. It runs as a small web app you can
host on a NAS, a Pi or a server, with a read-only viewer to hand to
volunteers.

![Fathom demo](docs/demo.png)

- **App** (`/`): rooms, patch view (drag port to port; racks fold into rack
  cards with U slots and fan back out, group frames, system tabs, expand /
  collapse all I/O), patch table, floor
  plans with device markers, rack elevations, schedules (CSV, or PDF when the
  server has Chrome), inventory, imports,
  history, assistant. Works on desktop, iPad and phones; installable (PWA).
- **Viewer** (`/p/<project>`): the rendered map per room, device pages (the
  QR target), read-only patch tables. Hover or tap a card for details, click
  to light every path it is part of.
- **Device labels**: QR labels at true size for the Brady M511 (seven
  cartridge sizes) or on Avery 5160 / 8160 Letter sheets (30 per page, with a
  start position to reuse a partly used sheet), from Schedules › Labels.
- **Builds**: dated packages (maps, schedules as CSV, label sheet, rack and
  floor-plan SVGs, device pages, QR codes, report, zip) for handing out.
- **CLI**: everything from the terminal (`fathom build`, `fathom trace
  rio-sl:analog-in-1 --up`, `fathom schedule cables`, `fathom ask`).

Pure Python standard library (3.9+). No database: projects are folders
under one data directory, with full revision history.

## Run it

### Running on Ubuntu (VM)

Fathom is meant to live on a small dedicated Ubuntu server or VM (the
reference install is an Ubuntu guest on VMware ESXi 8). A venv, a systemd
unit and a non-root user are all it needs:

```bash
sudo apt install -y python3-venv poppler-utils         # poppler for PDF floor plans and documentation import
sudo git clone https://github.com/vader8480/fathom /opt/fathom && cd /opt/fathom
sudo python3 -m venv --copies .venv                     # --copies: a real interpreter, so setcap can target it if you ever need to
sudo .venv/bin/pip install -e '.[serve,discovery]'      # gunicorn + zeroconf (mDNS / Dante discovery)
sudo deploy/install-service.sh                          # `fathom` system user, /var/lib/fathom, fathom.service on :8080
```

`deploy/fathom.service` runs gunicorn as the unprivileged `fathom` user with

```ini
AmbientCapabilities=CAP_NET_RAW CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_RAW CAP_NET_BIND_SERVICE
```

so the LLDP / CDP listener can open a packet socket and the server can bind
:80 / :443 without root, and never holds any other capability. mDNS needs
no capability at all. If you do not use systemd, the equivalent is
`sudo setcap cap_net_raw,cap_net_bind_service+eip /opt/fathom/.venv/bin/python3`
(hence `--copies`; a symlinked venv would put the capability on the system
interpreter). `fathom discovery doctor` tells you whether it worked, lists
the interfaces with their VLANs, and listens for 35 s to confirm LLDP / CDP
frames from *other* hosts actually reach the VM:

```bash
sudo systemd-run --uid=fathom --gid=fathom -p AmbientCapabilities=CAP_NET_RAW -t /opt/fathom/.venv/bin/fathom discovery doctor
```

**ESXi specifics** for the passive probes:

- The VM's port group (standard vSwitch or distributed port group) must have
  **Promiscuous Mode = Accept** in its security policy, otherwise the vSwitch
  only delivers frames addressed to the VM's own MAC and the LLDP / CDP
  listener and other hosts' multicast never arrive. *Forged Transmits* and
  *MAC Address Changes* can stay **Reject**; Fathom never sends with another
  MAC. (On a vDS, enabling it per port group is enough; on a standard vSwitch
  you can override it on the port group only.)
- If the VM sits on a **VLAN trunk**, either give the port group VLAN ID
  **4095 (VGT)** and create 802.1Q sub-interfaces inside the guest
  (`ens192.20`, `ens192.21`, `ens192.30` … via netplan `vlans:`), or add one
  vNIC per audio VLAN on **per-VLAN port groups**. The doctor lists what it
  sees.
- **mDNS does not cross VLANs**: the VM needs an interface on every VLAN it
  should discover (Dante primary, secondary, control …) unless the network
  runs an mDNS reflector. The ARP probe likewise only sees the subnets the VM
  is on; the UniFi probe sees everything the controller knows.
- The upstream physical switch port must transmit LLDP (or CDP); most do by
  default and announce every 30 s, which is why the doctor listens for 35 s.

Docker is optional: `docker compose up -d` builds the same app on :8080
with data in a volume (see `docker-compose.yml`); the passive probes then
only see the container's network unless you give it the host's. The image
runs as a non-root user (uid 10001); the `Dockerfile` header covers the one
`chown` an older root-owned volume needs.

### Kubernetes (Helm)

Kubernetes is an additional target, for example a k3s cluster on Raspberry
Pis. The Helm chart in `deploy/helm/fathom` runs one pod with the data
directory on a persistent volume, creates the first admin user, and has
opt-in switches for an Ingress and for the layer-2 reach network discovery
needs:

```bash
helm install fathom oci://ghcr.io/vader8480/charts/fathom --namespace fathom --create-namespace
```

Its [README](deploy/helm/fathom/README.md) has the k3s-on-Pi quick start,
the values, upgrade, and backup and restore. `.github/workflows/publish.yml`
publishes the image `ghcr.io/vader8480/fathom` (`linux/arm64`, `linux/amd64`,
`linux/arm/v7`; tags `main` and `sha-<short sha>` from the main branch,
`X.Y.Z` and `latest` from `vX.Y.Z` tags) and, for each `vX.Y.Z` tag, the chart.

### Locally

```bash
pip install .                 # or: pip install -e ".[dev]"
fathom serve --open           # http://127.0.0.1:8080, data in ~/.fathom
fathom demo --open            # build the bundled v1 sample (RRC Littleton)
fathom new campus --template campus-demo && fathom build campus --open
fathom new sanctuary --template church-sanctuary   # church room starters: church-sanctuary,
                                                   # church-youth-room, church-chapel, church-portable, church-broadcast
```

Without installing: `python -m fathom serve` from this folder.

### Desktop app (macOS)

`Fathom.app` is an optional client for a server you already run: a Mac app
that opens straight into your Fathom, in its own window and Dock icon, and
stays signed in. It bundles no server and keeps no data; a browser works
just as well.

1. Download `Fathom-<version>-mac-universal.dmg` (Apple silicon and Intel,
   macOS 13 or later) from the
   [latest release](https://github.com/vader8480/fathom/releases/latest),
   open it and drag **Fathom** onto **Applications**.
2. The app is not signed with an Apple Developer ID yet, so the first launch
   needs one extra step: open it, click **Done** on the warning, then
   **System Settings → Privacy & Security → Open Anyway**.
3. Enter the address of your server (for example `http://10.6.9.239:8080`).
   The app checks it, remembers it and opens there from then on.

Only your server loads inside the app; other links open in your browser.
Exports are saved through the normal Save dialog, **Fathom → Change
Server…** switches between saved servers, and when the server cannot be
reached the app says so with Retry and Change Server. Install, first run,
menus, updates, building and signing are in
[desktop/README.md](desktop/README.md). The source is `desktop/` (Electron);
`.github/workflows/desktop.yml` builds the `.dmg` on `vX.Y.Z` tags and on
manual runs, signed and notarized once the Apple Developer ID secrets are
set.

### Settings (environment variables)

| Variable | Purpose |
| --- | --- |
| `FATHOM_DATA` | data directory (`/var/lib/fathom` with the systemd unit, `/data` in the image, `~/.fathom` otherwise) |
| `FATHOM_HOST`, `FATHOM_PORT` | dev-server bind address (default `127.0.0.1:8080`) |
| `FATHOM_AUTH` | `user:pass[,user2:pass2]` bootstrap admin logins; with neither this nor users (`fathom user add`) the app is open, as in 0.2 |
| `FATHOM_OIDC_ISSUER`, `FATHOM_OIDC_CLIENT_ID`, `FATHOM_OIDC_CLIENT_SECRET` | OIDC sign-in (Entra ID: issuer `https://login.microsoftonline.com/<tenant>/v2.0`); optional `FATHOM_OIDC_SCOPES`, `FATHOM_OIDC_USERNAME_CLAIM` (`preferred_username`), `FATHOM_OIDC_LABEL`. Redirect URI `<FATHOM_PUBLIC_URL>/auth/oidc/callback` |
| `FATHOM_MFA_REQUIRED=0` | stop requiring two-step sign-in for the roles in Catalog › Settings (accounts that turned it on keep it) |
| `FATHOM_PUBLIC_VIEW=1` | keep the viewer (`/p/*`) and build downloads public while the app needs a login |
| `FATHOM_PUBLIC_URL` | base URL encoded in device QR codes (or `settings.public_url` per project) and asset label QR codes (`/t/<tag>`), e.g. `https://av.example.org` |
| `FATHOM_MAX_UPLOAD_MB`, `FATHOM_MAX_JSON_MB` | request size caps (default 50 / 20) |
| `FATHOM_MAX_BACKUP_MB` | largest backup zip accepted by *Upload and restore* (default 4096) |
| `FATHOM_CHROME`, `FATHOM_CHROME_NO_SANDBOX` | Chrome / Chromium for server-side PDF / PNG (`--build-arg WITH_CHROMIUM=true` installs one) |
| `FATHOM_PDF_RASTERIZER` | command template for PDF floor plans, e.g. `pdftoppm -f {page} -l {page} -r {dpi} -png -singlefile {in} {out}` (`{page}` is 0-based); otherwise `pdftoppm`, `mutool`, `gs` or macOS `sips` is used when found |
| `FATHOM_ODA`, `FATHOM_ODA_XVFB=1` | ODA File Converter binary for DWG floor plans (optionally under `xvfb-run`) |
| `FATHOM_PLUGINS` | plugin directories (`os.pathsep`-separated) with importer modules (`register(api)`) |
| `FATHOM_LIBRARY` | extra equipment-template directories (`*.json`) |
| `FATHOM_CHECKLISTS` | extra assistant checklist directories |
| `FATHOM_LLM_PROVIDER`, `FATHOM_LLM_URL`, `FATHOM_LLM_MODEL`, `FATHOM_LLM_API_KEY`, `FATHOM_LLM_API`, `FATHOM_LLM_TIMEOUT`, `FATHOM_LLM_MAX_CONTEXT` | optional language model for the assistant (`openai`, `anthropic`, `xai` or any OpenAI-compatible server such as Ollama, LM Studio, vLLM, llama.cpp); env values override Settings › Assistant field by field; the deterministic answer is always computed locally |
| `FATHOM_UNIFI_URL`, `FATHOM_UNIFI_SITE`, `FATHOM_UNIFI_API_KEY` (or `FATHOM_UNIFI_USER` / `FATHOM_UNIFI_PASSWORD`), `FATHOM_UNIFI_VERIFY_TLS` | server-wide defaults for the UniFi discovery probe; per-project settings in Discovery › Sources take precedence |
| `FATHOM_DISCOVERY_INTERFACE`, `FATHOM_DISCOVERY_INTERFACE_IP` | interface the LLDP listener / mDNS browser bind to (default: all) |
| `FATHOM_SNMP_HOSTS`, `FATHOM_SNMP_VERSION`, `FATHOM_SNMP_COMMUNITY`, `FATHOM_SNMP_USER`, `FATHOM_SNMP_AUTH_PROTOCOL`, `FATHOM_SNMP_AUTH_KEY`, `FATHOM_SNMP_PRIV_PROTOCOL`, `FATHOM_SNMP_PRIV_KEY` | server-wide defaults for the opt-in SNMP probe (switch list and read-only credentials); never turns the probe on by themselves |
| `FATHOM_YAMAHA_HOSTS`, `FATHOM_VIDEOHUB_HOSTS`, `FATHOM_QSYS_HOSTS`, `FATHOM_QSYS_USER`, `FATHOM_QSYS_PASSWORD` | server-wide host lists (and QRC login) for the opt-in console / router probes |
| `FATHOM_DDM_URL`, `FATHOM_DDM_API_KEY`, `FATHOM_DDM_VERIFY_TLS` | server-wide defaults for the opt-in Dante Domain Manager probe |
| `FATHOM_SMTP_HOST`, `FATHOM_SMTP_PORT`, `FATHOM_SMTP_TLS`, `FATHOM_SMTP_USER`, `FATHOM_SMTP_PASSWORD`, `FATHOM_SMTP_FROM` | SMTP relay for inventory email (daily digest, damage reports, borrower reminders); `TLS` is `starttls` (default, port 587), `ssl` (465) or `none`; without a host email is off |
| `FATHOM_DISCOVERY_FIXTURES` | directory of recorded probe payloads to replay instead of touching the network (tests, demos) |

Put it behind your reverse proxy with TLS for anything beyond a trusted LAN.
The app binds `0.0.0.0:8080` in the container; the dev server binds
`127.0.0.1` unless you pass `--host`.

## The model in one screen

A project is one `project.json` (schema 2): venues → rooms → systems and
locations; racks; networks; **devices with explicit ports**; **cables from
port to port** (with tag, type, length, colour, status) and bundles; floor
plans with markers; attachments; project templates; imports. 0.2 projects
(`"fathom": 1`) load unchanged and are migrated in memory; the first save
writes schema 2 and keeps `project.v1.json`. `fathom migrate <project>`
shows what changes.

- **34 device kinds** in 7 disciplines (audio, video, lighting, network,
  control, power, other) and **43 media** (Dante, analog, AES3, MADI, OptoCore, Ultranet, SDI,
  HDMI, HDBaseT, NDI, ST 2110, DMX, sACN, Art-Net, RS-232, GPIO, power …),
  each with a colour and line style: `fathom vocab`.
- Status `installed`, `planned`, `spare`, `retired`; builds and schedules
  can be cut to *as built* or *planned*.
- **Equipment library**: 118 built-in templates (consoles, stage boxes,
  wireless, amps, switchers, routers, cameras, projectors, lighting desks and
  fixtures, switches, control processors …) with real port lists, including
  church staples checked against the manufacturer's published specs
  (Behringer X32 Rack / Compact, S16, WING Rack; Allen & Heath SQ-6 / SQ-7;
  Shure QLXD4 / SLXD4; ChamSys QuickQ 10 / 20 / 30; QSC K8.2 / K10.2 / K12.2;
  PTZOptics Move 4K) and the Allen & Heath dLive family (S and C Class
  Surfaces, DM and CDM MixRacks, DX / GX / DT expanders, DX32 modules and
  I/O option cards). Add your
  own globally (`<data>/library/*.json`), per project, or from a directory
  (`FATHOM_LIBRARY`). `fathom library list -q rio`.
- **Device type presets**: *Add gear* opens on a searchable, grouped list of
  30 generic device types — UPS, PDU, copper and fibre patch panels, 24- and
  48-port switches, router/firewall, access point, server, NAS, KVM, media
  converter, Dante/AES67 interface, stage boxes (Dante, AES50, digital snake,
  analog snake / multicore), audio console, amplifier, DSP,
  wireless mic receiver, IEM transmitter, video switcher, projector, display,
  camera, encoder/decoder, lighting console, dimmer/relay pack, DMX node —
  each with default ports and rack units. Picking one pre-fills a form (name,
  kind, manufacturer, model, RU, port counts) you can edit before creating.
  The same presets are `Generic` templates in the library (`generic-ups`,
  `generic-switch-24`, …) and work as a `kind` in device CSV imports
  (`ups`, `pdu`, `network switch`, `access point` …). `GET /api/v2/presets`.
- **Swap device**: give an existing device another template (*Swap…* in the
  inspector, *Swap device…* on the device page and in the patch canvas menu)
  and it keeps its id, name, room, rack spot, inventory, short code, notes and
  network settings. A preview maps every port to the new model by id, name,
  group and number, or signal type, checks each connection (direction,
  medium, channels, connector) and lists connected ports without a match; you
  pick a port, keep the old port or drop it with its cables before anything
  changes. One undoable step; scenes follow. `POST …/devices/<id>/swap/preview`.
- **LED walls**: the *LED wall* tab of *Add gear* takes a panel (model,
  pixels, and optionally size, power and weight from its data sheet — Fathom
  ships no panel catalogue and leaves blank specs unknown) and columns ×
  rows, previews the grid with resolution, aspect ratio, size, pixel pitch,
  power, weight and the fit in a processor canvas, and creates one `display`
  device whose `count` is the number of panels, so the BOM lists every panel.
  Panels already used in the project can be picked again. The device page's
  *LED wall* tab edits the wall and exports a pixel map (SVG, or PNG up to
  16384 px a side and 16.7 megapixels, the iPhone and iPad canvas limit) at one file pixel per output pixel.
- **Racks**: front and rear elevations in 10, 19, 21 or 23 inch widths with
  a form factor, a starting unit, a row, an empty weight and load and power
  limits. Accessories (blank and vent panels, shelves with up to four cells,
  drawers, cable managers, brush panels, lacing bars) take rack units and
  collide like devices; devices can stand on a shelf cell. Each rack totals
  its U used and free, weight against the max load and power against the
  circuit limit, and warns when it is over. A catalog of 711 rack-mountable
  device types, 155 of them with a front image (`?source=catalog` on the library,
  never mixed into the default list), five starter rack templates, a public
  rack page with a QR code (`/p/<project>/rk/<rack>`), SVG/PNG/print export,
  and import of Rackula layouts and NetBox device-type YAML. In the editor,
  the racks view shows front, rear or both faces with device images and an
  annotation column, groups racks into bays (one rack at a time on a phone),
  drags devices in from a library palette, adds accessories from a menu or
  per-block menu and keys (`?` lists them), creates racks from a template
  or a Rackula import, and opens a rack page with totals cards, an
  accessories tab, export, a QR code and duplicate. These features
  are adapted from [Rackula](https://github.com/RackulaLives/Rackula) (MIT),
  whose device data comes from the NetBox devicetype-library (CC0) and whose
  images mostly come from vastoholic/draw-io; see `THIRD_PARTY_NOTICES.md`.
- **Patch table**: Blocks or Rows, sorted by map order, name, category or
  most patched, with *Collapse all* (`c`), your own input and output columns
  (*+ Column*; the values travel in the CSV) and a click on a cable's dot to
  change its type. The patch canvas can draw right-angle wires (also in its
  SVG export, `?wires=angles`).
- **Inventory**: quantities (`device.count`, the same number the BOM uses),
  tiles for units, gear value, installed and spare here, location chips with
  counts and due dates for temporary locations, and a flag on units whose
  asset tag or serial also appears in another project (*Double-booked* when
  two projects have it installed; `GET /api/v2/inventory`).
- **Duplicate project** (Settings › Project, or *Duplicate…* on a Home
  project card): copies the model, files and exports into a new project in
  the same folder, with fresh label codes and draft inventory. Share links,
  history and per-project access settings are never copied; a members-only
  project gives a members-only copy with no members, so only admins can
  duplicate one.
- **Project gallery**: Home › Projects groups projects into folders (shared
  by everyone on the server). Each card's ⋯ menu has *Move to…*, *Make
  signed-in only…*, *Members only…* (admins) and *Who has access…*. Folders never change access and deleting
  one never deletes a project. *Who has access* spells out the real access:
  admins always have full access, every signed-in account can view every
  project unless it is members only (per-project roles under Settings ›
  Users otherwise only raise or lower editing), and share links or the server-wide public viewer
  (`FATHOM_PUBLIC_VIEW`) let people in without signing in. *Make signed-in
  only* (API: `make-private`) revokes the project's share links (Undo brings
  them back). It does not hide the project from signed-in accounts and does
  not change who can edit. It is not available with sign-in off or with
  the public viewer on.
- **Members only** (admins, card ⋯ *Members only…*; API
  `/api/v2/projects/<n>/members-only`): off by default. When on, only admins
  and the accounts with a role set for that project (Settings › Users ›
  Access) can find or open it; everyone else, signed in or not, gets "not
  found" in the app, the API, listings, search, exports, label codes,
  inventory and the public viewer. It needs sign-in on and no active share
  link (revoke them first), and no link can be created or brought back while
  it is on. Turning it on asks for the project name. Browsers drop their
  cached pages and stored data for projects that leave the list and on Log
  out, and members-only projects are never kept for offline use; copies
  already downloaded or exported cannot be recalled.
  *Undo* / *Redo* (or Ctrl/⌘+Z) step back through folder changes, moves,
  Move to trash and Restore made in this tab; a step someone else's change
  overtook is refused, never forced. Admins also get *Move to trash…* on
  each card and a *Trash* group with *Restore* (30-day retention; delete
  permanently from Settings › Trash).
- **Equipment shelf**: one organisation-wide list of the gear you own, kept
  outside every project (Devices › Shelf, `<data>/inventory/shelf.json`).
  An item is one serialized unit or a pool of identical units, with
  condition, location (its own location tree), vendor, cost and purchase
  date, plus your own custom fields (PO, bin …) edited in the item form. *Place in this project* (or the *Equipment shelf* tab of Add gear)
  adds a device linked by `inventory.item` with a unit `count`; the shelf
  counts units in live projects as assigned: *reserved* while the device
  is planned or spare, *installed* once it is installed. It never counts units in draft projects
  (`settings.inventory_mode: "draft"`) or retired devices, and warns before
  over-allocating or double-booking a serialized unit. A mistaken placement
  is undone from the toast (*Undo* removes the new device) or later with
  *Unassign* in the item dialog, which unlinks the device from the shelf
  and keeps it and its cables. Units in projects you
  cannot see count but stay anonymous. Stable links: `/shelf/<item-id>`.
  Reading needs viewer, editing the shelf a global editor, placing editor
  on the project, deleting for good an admin. Existing projects are not
  changed.
  The shelf is also the asset source of truth for AV, IT and computers:
  each item has a category (audio / video, lighting, computer, network,
  phone / tablet, peripheral, power / infrastructure, tool, other) with its
  own type details (OS, memory, IMEI, port count, capacity …), hostname,
  MAC addresses and IP (unique among live items), a lifecycle (on order, in
  stock, in use, in repair, lost, retired, disposed), an owning department,
  PO and warranty date. Editors check a unit out to a person with a due
  date and back in; a checked-out unit is not free for projects. Every
  change, check-out and placement is kept in the item's History
  (`<data>/inventory/events.jsonl`). The Maintenance tab logs repairs,
  inspections and lamp changes with downtime and cost
  (`<data>/inventory/maintenance.jsonl`); a lamp change takes the linked
  lamp from stock and resets the lamp hours. Kits (the *Kits and cases*
  category) hold assets and fixed stock quantities, go out and come back
  as one, and are checked in against a return checklist. Audits walk a
  location with a scanner (or a phone camera) and reconcile what is really
  there; the dashboard shows assets not audited recently and assets
  reaching end of life. Contracts (warranty, support, service, lease) and
  software licences link to the assets they cover, with expiry windows,
  seat counts, documents and a Coverage card on each asset. The Locations
  view edits the location tree, and rack locations draw a front and rear
  elevation where assets are placed by clicking a free unit.
  Categories form an editable tree (IT, Network and infrastructure, Audio /
  video, Lighting, Cable, Tools, Other, and Consumables tracked as stock),
  each with a tag prefix and a fieldset that its children inherit (text,
  numbers, yes / no, dates, single and multi select, IP, MAC and links).
  Admins add categories and fields, relabel picklists (lifecycle,
  condition, funding source, disposal method, maintenance type, unit of
  measure) and set tag and check-out defaults under Catalog › Picklists
  and Catalog › Settings; editors keep the
  manufacturer, vendor and department lists
  (`<data>/inventory/catalog.json`, `GET /api/v2/shelf/catalog`). Fields,
  categories and picklist values are retired, never deleted, so stored
  values keep their meaning.
- **Inventory roles and people**: each user has an inventory role (admin,
  manager, technician, volunteer, read-only, none) next to the project
  role; without one it follows the global role, so editors stay
  technicians and viewers read-only. Volunteers check gear out and in and
  record borrowers but see no costs; a volunteer account can have the
  global role `none` and see no project at all. People who borrow gear,
  with or without a login, live in `<data>/inventory/people.json`
  (`/api/v2/shelf/people`). Set roles under Settings › Users or with
  `fathom user inventory-role <name> <role>`.
- **Admin guide**: [`docs/inventory-admin.md`](docs/inventory-admin.md)
  walks through roles, categories, locations, getting gear in, labels and
  scanning, email, two-step and Microsoft sign-in, and has a deployment
  checklist; `fathom inventory seed --demo` fills an empty inventory with a
  demo campus to try it on (a rack, kits, contracts, maintenance and an
  audit included).
- **Sign in with Microsoft**: set `FATHOM_OIDC_ISSUER`
  (`https://login.microsoftonline.com/<tenant>/v2.0`), `FATHOM_OIDC_CLIENT_ID` and
  `FATHOM_OIDC_CLIENT_SECRET` and the login page offers the provider; it links to
  existing logins by username or email (never creates one). `fathom oidc check`
  tests the settings; see the admin guide.
- **Two-step sign-in**: a code from an authenticator app after the
  password, with single-use recovery codes. Admins and managers must set it
  up (Catalog › Settings picks the roles); others can turn it on from the
  account menu. Reset a lost phone under Settings › Users or with
  `fathom user mfa-reset <name>` (in Kubernetes:
  `kubectl exec deploy/fathom -- fathom user mfa-reset <name>`).
  `FATHOM_AUTH` accounts never ask for a code.
- **Email notifications**: with `FATHOM_SMTP_*` set, each user with an
  email (account menu › *Notifications*) gets a daily digest of overdue
  loans, low stock and contracts or licences ending at 90 / 60 / 30 days,
  plus damage reports as they happen; borrower reminders are optional.
  Catalog › Settings sets the hour, sends a test email and shows the outbox;
  `fathom inventory notify --dry-run` previews the digest.
- **Asset register**: every new single unit gets the next tag of its
  category's prefix (`AV-00012`; sequences never reuse a tag). Create from
  a model to inherit its category and specs, add up to 500 units at once
  (by count or a list of serials), clone, move or retag many items in one
  step, record owner, department, vendor, invoice, funding source and
  depreciation, request a disposal for a manager to approve, and report
  damage (Damaged, In repair). `GET /api/v2/shelf/items` searches, filters,
  sorts and pages on the server; a page answers in well under a second at
  25 000 assets.
- **Asset inventory page** (`/assets`, also *Asset inventory* in the user
  menu): a dashboard (checked out, overdue, in repair, damaged, missing,
  disposal requests, warranties ending) whose tiles open the matching
  list; the server-paged asset list with search, filters and bulk move or
  archive; each asset's page with check-out and check-in, damage reports,
  disposal requests and decisions, duplicate and history; people and the
  catalog. It needs no project, so a volunteer account (global role
  `none`) lands there after signing in, and `/shelf/<item-id>` links open
  the asset's page.
- **Check-out and check-in** (Asset inventory): lend an asset to someone on
  the People list (or yourself, with **Me**) with a default due date;
  a damaged return goes straight to repair with a note, and **My items**
  shows what you have out.
- **Stock** (Asset inventory › Stock): consumables and bulk goods such as
  cables, lamps, tape and batteries, counted by quantity. Receive, issue,
  transfer, count and write off; levels per location come from an
  append-only ledger and never go below zero, and a mistake is undone
  with a reversing line. Low stock shows on the dashboard; the reorder
  report groups what to order by vendor.
- **Labels and scanning** (Asset inventory): print asset and bin labels
  with a QR code (and optionally a Code 128 barcode) for Brady M511,
  Avery 5160, Dymo 30334 or Brother DK-1201 stock, as a PDF (print at
  100 %), SVG files for the Brady app or a CSV. Scanning a label with a
  phone's Camera app opens the asset with big Check out, Check in and
  Report damage buttons; **Scan** takes a handheld scanner or a typed tag.
  Set `FATHOM_PUBLIC_URL` so the QR codes carry the address phones use.
- **Import and export** (Asset inventory): bring assets, stock, locations
  and library models in from a CSV or Excel sheet. Fathom suggests which
  column is which, previews every row (new, update, unchanged or a
  problem) before anything is saved, imports the good rows and gives you
  the problem rows back as a CSV to fix. Export the asset list (with its
  filters), stock, people or locations as CSV or Excel; an exported sheet
  imports back as updates.
- **Documents and photos** on assets, people and library models (an
  asset's Files tab, a person's dialog): photos, manuals, invoices,
  receipts, warranties and damage photos. The first photo becomes the
  asset's header photo; volunteers can add damage photos; invoices and
  receipts stay hidden from people without financial access.
- **Import documentation** (Imports › Import documentation, editors):
  reads input lists, patch and cable schedules and equipment lists from
  XLSX, CSV, text and PDF on the server, or, when the Helper is configured
  and you tick its consent, sends the exact pages or sheets you chose to
  it once. Everything found is a suggestion you review: devices and
  connections are ticked one by one before *Apply* adds them in a single
  undoable revision. A connection the document does not fully state (an
  input list with no destination column, so Fathom assumes the console)
  is marked *assumed* and starts unticked, as do ones marked *check*.
  Reading PDF text needs `pdftotext` and page thumbnails or Helper page
  images need `pdftoppm`, both from poppler-utils on the server (the
  Docker image has it); without them a PDF is listed but not read.
  Vectorworks `.vwx` is not readable: in Vectorworks use *File › Export ›
  Export Worksheet…* (XLSX or CSV) for equipment and instrument
  worksheets, *Export PDF…* for sheet layers, and import those files.

## Inputs

| Export | How to get it | What Fathom reads |
| --- | --- | --- |
| **Yamaha CL / QL / TF / DM CSV** | Editor `File › CSV File Export` (upload the folder) | channel names, colours, icons, input and output patch, bus names; Omni names become port labels |
| **Dante Controller** | `File › Save Preset` (`.xml`); Receive-tab "Copy Entire Table"; Device Info tab copy | devices, channel labels, every subscription (routes); Primary / Secondary Address → IP schedule |
| **Waves racks** | SuperRack / MultiRack session or a CSV `rack,input,output,plugins,notes` | racks, I/O, plugin chains |
| **ETC Eos / USITT / Lightwright** | Eos `File › Export › CSV`; USITT ASCII `.asc`; Lightwright / Vectorworks instrument schedule (tab or comma text) | channel, universe/address, fixture type, footprint, position, purpose; matched to fixtures, the rest appear as overlay fixtures you can promote |
| **ChamSys MagicQ** | Patch › View Heads › File › Print Window › Create CSV (any columns), or older versions Patch › View Chans › EXPORT HEADS (`Headno, Headname, Dmxno, Headtype, …`) | head number, name, head type (manufacturer/model), universe/DMX (`1-001`, `u/a`, absolute), mode, gel, channel count, XYZ; matched to fixtures, the rest appear as overlay fixtures. `.shw` show files are refused with export instructions |
| **Blackmagic Videohub** | text captured from the router on TCP 9990 (`nc <ip> 9990 > dump.txt`) | input/output labels and routing |
| **ATEM settings** | ATEM Software Control `File › Save As` (`.xml`) | input names as port labels |
| **Device / cable CSV** | any spreadsheet (headers like `name, kind, model, room, serial, ip` or `from_device, from_port, to_device, to_port, tag, type, length`) | one-shot: previewed as changes, then applied; the cable schedule CSV re-imports the same way. The Imports view offers **Devices / Cables templates** to download, fill in and re-upload; every row is validated (kind, status, medium, IP, MAC, VLAN, DMX range, dates, rooms, duplicates) and bad rows are listed by row and column and skipped. `kind` takes a vocabulary kind or a device type preset (`ups`, `pdu`, `network switch`, `copper patch panel`, `router`, `access point`, `server`, `nas`, `kvm`, `stagebox`, `dsp` …), which also brings the preset's ports |
| **Rackula layouts** | a saved Rackula layout (`.Rackula.zip`, YAML or JSON) or a count.racku.la share link, sent to `POST /api/v2/projects/<name>/racks/import` (preview, then `apply`) | racks with width, form factor, numbering, start unit, row; devices with position, face, depth, colour, weight and power; blanks, shelves and cable managers as accessories, shelf contents in their cells; an unracked device with the same name is reused |
| **NetBox device types** | a devicetype-library YAML file (`POST /api/v2/library/import/netbox`) | a global custom template: RU, depth, airflow, weight, power draw, part number, ports grouped from interfaces, console, power and front/rear ports; any template exports back as `GET /api/v2/library/<id>/netbox.yaml` |
| **Floor plans** | PNG, JPG, SVG, PDF, Draw.io (`.drawio`, compressed or not), DXF (ASCII); or paste an image or SVG on the plan view (Ctrl+V / ⌘V, *Paste plan*) | DXF layers and units, Draw.io shapes and edges; DWG needs DXF/PDF/SVG export or `FATHOM_ODA`. *Annotate* adds text, sticky notes, images, boxes, circles, triangles, half circles, polygons and free drawing; *Layers* sets a grid (1 ft … 5 m) on a calibrated plan; both are kept with the plan and in its SVG/PNG/PDF export |

Imports never overwrite what you typed: their results form an **overlay**
(routes, labels, addresses, DMX rows, auto devices) shown in italics, which
you can keep or promote.

### Network discovery

The **Discovery** view looks at the network the server is on and reports
what it finds as findings you promote by hand. It is on demand: nothing
runs unless you press *Run*, a run lasts for the window you set (60 s by
default, 5 minutes at most), there is no scheduler, no background listener
and nothing is ever written to a device. The passive sources are on by
default:

| Source | What it does on the wire | What it yields |
| --- | --- | --- |
| **UniFi controller** | read-only HTTPS calls to the controller you configure (API key or local read-only admin) | switches, APs, their port tables and LLDP neighbours, every client with MAC / IP / VLAN / switch port, the VLAN list |
| **mDNS / Dante** | standard multicast DNS-SD queries for `_netaudio-*` (Dante), Blackmagic, Shure, HTTP/SSH services; never a unicast packet to a device | Dante device names, primary / secondary addresses, manufacturer and model, hostnames |
| **LLDP / CDP** | listens for frames the switches announce anyway (raw socket, `CAP_NET_RAW` from the systemd unit) | which switch and port this host is plugged into, switch model, management IP, VLAN |
| **ARP / neighbour table** | reads the host's own neighbour cache (`ip neigh`, `/proc/net/arp`, `arp -a`) | MAC ↔ IP pairs with vendor from the bundled OUI list |

The **active** sources are off until you enable them per project and list
the hosts they may talk to. They send documented read-only queries to those
hosts only — one host at a time, with a pause between requests, a timeout
per read and a time budget per host — and each card in *Sources* says
exactly what goes on the wire. A run that includes one is marked *Active*:

| Source | Maturity | What it sends (to the listed hosts only) | What it yields |
| --- | --- | --- | --- |
| **SNMP (managed switches)** | tested | SNMP v2c / v3 GET and GETBULK (UDP 161), 10 OIDs per request, 20 ms apart, 5 s timeout, 2 retries; never a SET | switch identity (`sysName`, location, ENTITY-MIB manufacturer / model / serial / firmware), every port with name, alias, link and speed, which MAC sits on which port and VLAN (BRIDGE / Q-BRIDGE), the switch's own LLDP neighbours (so switch-to-switch links are seen from both ends), VLAN names |
| **Yamaha console (SCP)** | tested | TCP 49280: `devinfo productname / deviceid / devicename / protocolver`, `sscurrent_ex MIXER:Lib/Scene`, `get MIXER:Current/<InCh\|Mix\|Mtrx\|DCA>/Label/Name n 0` per channel (stops at the first error; at most 276 reads) | product, device name, MAC (the device id), current scene, input / mix / matrix / DCA channel names |
| **Blackmagic Videohub** | mature | one TCP connection to 9990; nothing is written — the router sends its state on connect and the connection is closed after `END PRELUDE:` | model, friendly name, unique id (MAC), size, input / output labels, current routing |
| **Q-SYS core (QRC)** | tested | TCP 1710 JSON-RPC: `StatusGet`, `Component.GetComponents` (`Logon` first when a user / password is set); no control values are read or written | platform, running design and state, component names and types (Dante components flagged) |
| **Dante Domain Manager** | experimental | one HTTPS POST of a read-only GraphQL query to `<DDM URL>/graphql` (API key as bearer token); never a mutation, nothing to the Dante devices themselves | enrolled devices per domain with Dante name, MACs, addresses, manufacturer / product / version, and their subscriptions as evidence. Dante Controller has no API, so without a DDM the preset-XML import stays the route to full Dante routing |

Findings are correlated into one entity per device (by MAC, then IP within
the run, then Dante name / hostname / serial), matched against the devices
you already have (*Merge into …*), and switch port tables become proposed
connections in cable-schedule form with a confidence (LLDP + client table
high, a single MAC on a port medium, several MACs on a port flagged as an
uplink or an unmanaged switch; a switch-to-switch link reported by both
switches is folded into one *uplink* row). The latest run also feeds the
overlay like any import, so discovered devices and links show up in
italics until you promote or ignore them. When a run finishes and an
earlier completed run exists, the server stores a diff next to it (new,
missing and moved devices, changed addresses, new and lost links); the
*Changes* tab shows it and lets you pick which earlier run to compare with
(`GET …/discovery/runs/<rid>/diff?against=<rid>`). "Repeat runs" are runs
you start again later: there is still no scheduler. Builds get a
*Discovered connections* report section and `discovered-connections.csv`
(cable-schedule columns plus confidence, sources and run) from the latest
completed run and from cables you promoted out of discovery; untick it in
*Builds* or pass `fathom build --no-discovery` to leave it out. The mDNS and SNMP probes need
`pip install "fathom-audio[discovery]"` (`zeroconf`, `puresnmp`; SNMPv3
privacy also `puresnmp[crypto]`); the other sources are standard library
only. On the Ubuntu VM, *Running on Ubuntu (VM)* above covers the
capabilities (`CAP_NET_RAW` for LLDP), the ESXi port-group settings
(Promiscuous Mode = Accept) and one interface per audio VLAN for mDNS;
`fathom discovery doctor` checks all three. Settings live per project
(Discovery › Sources); secrets (UniFi key, SNMP community / v3 keys, QRC
password) are kept in `projects/<name>/discovery-secrets.json`, never in the
project file or its history. `FATHOM_UNIFI_*`, `FATHOM_SNMP_*`,
`FATHOM_YAMAHA_HOSTS`, `FATHOM_VIDEOHUB_HOSTS`, `FATHOM_QSYS_*`, `FATHOM_DDM_*`
and `FATHOM_DISCOVERY_INTERFACE` provide server-wide defaults (an environment
host list never turns an active source on by itself).

## CLI

```text
fathom serve [--host H] [--port N] [--data DIR] [--open]
fathom new <name> [--template blank|rrc-littleton|campus-demo|church-sanctuary|church-youth-room|church-chapel|church-portable|church-broadcast] [--org O]
fathom import <project> <file|folder>... [--kind auto|yamaha|dante|waves|eos|magicq|videohub|csv|atem] [--node ID] [--room R] [--apply]
fathom inspect <file|folder> [--kind K] [--json]
fathom build <project> [--pdf] [--png] [--open] [--out DIR] [--state all|planned|as_built] [--rooms a,b] [--base-url URL] [--no-discovery]
fathom trace <project> <from> [<to>] [--discipline D] [--up]     cards (v0.2) or dev:port
fathom patch <project> [--csv]
fathom schedule patch|cables|ip|dmx|bom|inventory|racks|labels <project> [--room R] [--state S] [--csv|--json]
fathom tags <project> [--scope missing|all] [--apply]             cable tags from settings.cable_tag_pattern
fathom qr <project> [device] [--base-url URL] [--out F] | fathom qr --text T [--ascii]
fathom sop-bundle <project> [-o out.zip | -o folder]              offline HTML copy of the published procedures (phone-friendly, works from file://)
fathom plan convert <file> [--out F] [--page N] [--hide L1,L2]
fathom ask <project> "<question>" [--room R] [--json] [--no-llm]
fathom library list [-q Q] [--discipline D] [--kind K] | fathom library show <id>
fathom migrate <project> [--write] · fathom history <project> · fathom restore <project> <rev>
fathom oidc check
fathom user add <name> [--role none|viewer|editor|admin] [--inventory-role R] [--password-stdin] | list | passwd <name> | role <name> <role> | inventory-role <name> <role|default> | email <name> <addr|none> | mfa-reset <name> | oidc-unlink <name> | remove <name>
fathom inventory seed --demo                                     demo inventory (campus, people, ~100 assets, stock, rack, kits, contracts, maintenance, audit) in an empty inventory
fathom inventory notify [--dry-run [-v]] [--force]               send today's email digest (once a day; --force again)
fathom backup create [--include-builds] [--label L] [--out F] | list | restore <file.zip|name> [--yes] [--no-safety]
fathom vocab [--json] · fathom plugins · fathom validate <project> · fathom list · fathom status · fathom demo · fathom selftest
fathom discovery doctor [--seconds 35] [--interface IF] [--json]   CAP_NET_RAW, interfaces / VLANs, foreign LLDP heard?
```

Cable tags follow `settings.cable_tag_pattern` (default `{D}-{n:03}`:
discipline letter and a number, `A-001`, `V-003`). Tokens: `{D}`, `{disc}`,
`{DISC}`, `{M}` (medium short name), `{room}`, `{from}`, `{to}`, `{n}` /
`{n:03}`.

## Data layout

```text
$FATHOM_DATA/
  users.json  secret.key                     logins (fathom user …) and the session key
  gallery.json                               project gallery folders (Home › Projects)
  backups/fathom-backup-<stamp>.zip          whole-server backups (Settings › Backups, fathom backup)
  library/<template-id>.json                 your global equipment templates
  inventory/shelf.json                       the equipment shelf (items and their locations), shared by every project
  inventory/events.jsonl                     append-only history of shelf items (edits, check-outs, placements) and catalog edits
  inventory/catalog.json                     inventory catalog: category tree + fieldsets, picklists, settings, manufacturers, vendors, departments (only changes from the built-in seed)
  inventory/people.json                      people who borrow or are assigned inventory (with or without a login)
  projects/<name>/project.json               the model (schema 2, with "revision")
  projects/<name>/project.v1.json            the original 0.2 file, kept once after migration
  projects/<name>/exports/<kind>/...         copies of imported exports
  projects/<name>/exports/discovery/<run>/   discovery runs (raw probe payloads, findings, diff against the previous run)
  projects/<name>/discovery-secrets.json     UniFi / SNMP / QRC credentials (mode 0600; excluded from the project file)
  projects/<name>/files/<att-id>/<file>      photos, documents, floor-plan sources and renders
  projects/<name>/history/                   index.jsonl, ops/<rev>.json, snap/<rev>.json
  projects/<name>/shares.json                read-only share links; shares-revoked.json keeps the ones Make signed-in only revoked
  projects/<name>/folder.json                the gallery folder the project is in
  projects/<name>/access.json                present when the project is members only
  builds/<name>/<YYYY-MM-DD_HHMMSS>_<slug>/  build packages (below)
```

A build folder holds `index.html` + `diagram.svg` + `patch-sheet.csv` (the
0.2 artifacts, default room), `project.json`, `build-notes.txt`,
`rooms/<room>/{index.html,diagram.svg,patch.html}`, `rooms/index.html`,
`devices/<device>.html`, `patch-table.csv`, `cable-schedule.csv`,
`cable-labels.html`, `ip-schedule.csv`, `dmx-schedule.csv`, `bom.csv`,
`inventory.csv`, `console-channels.csv` (when a console has channels),
`racks/<rack>-{front,rear}.svg`, `racks/<rack>.svg` (both faces with device
images), `racks/<rack>.html` (the rack page), `floorplans/<plan>.svg`,
`qr/<device>.svg` (when a public URL is known), `report.html`, optional
`report.pdf` / `diagram.png`, and `<run>.zip`. Every link is relative, so the
folder works from `file://`.

Back up the data directory and you have everything.

### Backup and restore

Admins get **Settings › Backups**. *Back up now* zips every project (with
history, attachments, floor plans and imports), `users.json`, `secret.key`
and the custom library into `backups/` and downloads a copy; tick *Include
builds* to add the rendered packages. Keep the downloaded copy off the
server, and treat it like a password file (it holds password hashes).

*Upload and restore* (or *Restore* on a listed backup) verifies the zip,
saves the current state as a `…-pre-restore.zip` backup, then swaps the
backup's data in. Builds are only replaced when the backup includes them;
`backups/` itself is never touched. Restoring brings back the backup's user
accounts, so you may have to sign in again. From a shell on the server
(the same commands work with `docker exec fathom …` in a container):

```bash
sudo -u fathom FATHOM_DATA=/var/lib/fathom /opt/fathom/.venv/bin/fathom backup create     # prints the backup name
scp fathom@server:/var/lib/fathom/backups/fathom-backup-20261021-183105.zip .
sudo -u fathom FATHOM_DATA=/var/lib/fathom /opt/fathom/.venv/bin/fathom backup restore fathom-backup-20261021-183105.zip
```

## Extending

A plugin is a `.py` file (or package) in a `FATHOM_PLUGINS` directory:

```python
from fathom.plugins import Importer

def register(api):
    api.register_importer(Importer(kind="mything", label="My thing export",
                                   detect=lambda path: 0.9 if path.suffix == ".thing" else 0.0,
                                   parse=parse_thing, contribute=contribute_thing, accepts=(".thing",)))
    api.register_template_dir(__file__.rsplit("/", 1)[0] + "/templates")
```

`contribute(result, doc, ctx)` returns overlay data (`devices`, `routes`,
`port_labels`, `interfaces`, `dmx`, `detail`, `notes`). `fathom plugins`
lists importers and load errors.

## Development

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests     # backend tests (also: /usr/bin/python3 for 3.9)
node --test tests/js/*.test.mjs          # frontend cores (and the desktop client's core)
python -m fathom selftest                # parse the samples, migrate, build, QR / DXF / Draw.io checks
python -m fathom serve --open
```

Module map: `vocab.py` (kinds, media, disciplines), `schema.py` (model v2,
migration, ops, validation), `project.py` / `history.py` / `users.py`
(storage, revisions, logins), `gallery.py` (gallery folders, access summary,
Make signed-in only), `plugins.py` + `parsers/` (importers),
`merge.py` (0.2 merge + import overlay), `dedupe.py` (duplicate-device
suggestions and merge plans), `swap.py` (device swap / re-template plans), `library/` (templates; `library/rackula/catalog.json`
is the Rackula catalog tier),
`presets.py` (generic device type presets), `jobs.py` (in-process job
runner), `discovery/` (network discovery: probes, correlation, topology,
settings), `shelf.py` (equipment shelf: items, locations, live
allocations across projects), `asset_types.py` (built-in category tree and spec
validation), `inventory_catalog.py` (editable catalog: categories, fieldsets,
picklists, settings, records), `inventory_store.py` (inventory lock, event log,
cached reads), `inventory_access.py` (inventory roles, capabilities, financial
redaction), `people.py` (borrowers and assignees), `inventory_files.py` (documents and photos on inventory records), `stock.py` (stock items and their ledger), `maintenance.py` (maintenance records and lamp changes), `notify.py` (email digest, damage mail, reminders, outbox), `mfa.py` (two-step sign-in: TOTP, recovery codes, login tickets), `oidc.py` (OIDC sign-in: code flow, PKCE, RS256 id_token check), `asset_labels.py` with `pdf.py` and `code128.py` (asset and stock labels, scan codes), `inventory_io.py` with `xlsx.py` (inventory import and export), `inventory_seed.py` (`fathom inventory seed --demo`), `floorplan.py` (DXF / Draw.io / PDF / SVG), `cables.py`, `network.py`,
`bom.py`, `ledwall.py` (LED wall validation), `qr.py`, `racks.py` (occupancy, collisions, accessories and
shelves, totals, annotations, validation, rack SVG with images),
`rack_templates.py` (starter rack templates), `render_rack.py` (public rack
page), `parsers/rackula.py` (Rackula layouts and share links),
`parsers/netbox_devicetype.py` (NetBox device-type YAML both ways),
`parsers/mini_yaml.py` (stdlib YAML subset), `dmx.py`, `patch.py`, `trace.py`, `search.py`,
`markdown.py` (SOP wiki renderer + sanitizer),
`assistant.py` / `llm.py`, `photo_import.py` (inventory from receipt and equipment photos through the configured model; opt-in), `model_lookup.py` (look up a new equipment model with the configured model, validated against the template schema and saved marked AI-suggested), `doc_import.py` (documentation import: XLSX / CSV / text / PDF readers, table recognition, optional Helper reading with a single-use scoped consent; `llm/images.py` holds the shared destination, consent and image helpers), `layout.py` / `render_html.py` / `render_svg.py`
(maps, viewer pages, public SOP pages with the "Report a problem" sheet, QR sheets, report sections),
`export.py` (builds, offline SOP bundle), `patch_svg.py` + `patch_frames.py`
(patch canvas SVG with rack cards and frames), `server.py` (WSGI app),
`static/` (app). Samples: `samples/rrc-littleton` (0.2 project),
`samples/campus-demo` (three rooms, audio/video/lighting, every importer),
`samples/floorplans` (one file per supported format). `tools/rackula_catalog.py
--src <Rackula checkout>` regenerates the catalog and `static/rack-images/`
from the pinned Rackula commit (not shipped in the package). `desktop/` is
the macOS desktop client (Electron, its own `package.json`; see
[desktop/README.md](desktop/README.md)); it is not part of the Python
package, the container image or the chart.

Frontend module map (`fathom/static/`, contract in `docs/SPEC.md` §6; each
`*-core.js` is pure and runs in Node):

| Files | What |
| --- | --- |
| `js/app.js`, `app.html`, `css/app.css`, `sw.js` | shell: sections nav, tab bar, router wiring, ctx, change queue, service worker |
| `js/router-core.js` | route grammar, `SECTIONS`, roles, nav memory, breakpoints (`layoutFor`) |
| `js/dom.js` | `h`, `esc`, `on` |
| `js/explorer.js`, `js/explorer-core.js`, `css/explorer.css` | filterable, resizable side list (drawer on phones) |
| `js/entity-header.js`, `js/entity-core.js`, `css/entity-header.css` | sticky entity header, facts, URL tabs |
| `js/datatable.js`, `js/datatable-core.js`, `css/datatable.css` | shared table: search, sort, filters, paging, CSV, URL and stored state |
| `js/drawer.js`, `js/drawer-core.js`, `css/drawer.css` | inspector drawer: docked / sheet / full, Esc order, `sel`/`sec`/`drawer` |
| `js/search.js`, `js/search-core.js`, `css/search.css` | search palette, categories, recents, targets |
| `js/home.js`, `js/home-core.js`, `css/home.css` | Home view (launchpad) |
| `js/home-gallery.js`, `js/home-gallery-core.js` | Home project gallery: folders, Move to, Make signed-in only, Who has access, Undo / Redo, trash |
| `js/feedback.js`, `js/feedback-core.js`, `css/feedback.css` | skeleton, empty, error, confirm, stale and review states; bell notices |
| `js/wizard.js`, `js/wizard-core.js`, `css/wizard.css` | step dialogs and bulk add from pasted rows |
| `js/photo-import.js`, `js/photo-import-core.js`, `css/photo-import.css` | inventory import from photos: destination and consent, review and edit, apply (prefix `pi-`) |
| `js/model-lookup.js`, `js/model-lookup-core.js`, `css/model-lookup.css` | look up a new model with the language model from the shelf form or the catalog picker: destination, one request, check and edit under *AI-suggested, verify*, save (prefix `ml-`) |
| `js/doc-import.js`, `js/doc-import-core.js`, `css/doc-import.css` | Imports › Import documentation: files, PDF pages and sheets, exact scope and consent for the Helper, select devices and connections, apply (prefix `di-`) |
| `js/image-consent.js`, `js/image-consent-core.js` | shared destination banner, consent body, nonce and photo re-encoding for features that send files to the configured model |
| `js/page-device.js`, `js/page-room.js`, `css/page-device.css`, `css/page-room.css` | device and room pages |
| `js/page-rack.js`, `css/page-rack.css` | rack page: totals cards, elevation with faces / display / annotation, accessories table, export, QR, duplicate (prefix `rp-`) |
| `js/patchview*.js`, `js/patchtable*.js`, `css/patchview.css`, `css/patchtable.css` | patch view and patch table |
| `js/patch-frames-core.js` | patch canvas racks (rack cards with U slots, expand / drop ops), group frames, system tabs (pure; mirrored by `patch_frames.py`) |
| `js/floorplan*.js`, `css/plan.css` | floor plans |
| `js/rack-core.js` | rack geometry, accessories, shelves, totals and ops (pure) |
| `js/rack-elevation.js`, `css/rack.css` | rack elevation: faces, images, annotations, accessories and shelf cells, drag and external drop, keys, block menu (prefix `rk-`) |
| `js/rack.js`, `css/rack-toolbar.css` | racks landing: toolbar, library panel, accessories, bays and phone pager, rack form, New rack from template, Rackula import, duplicate (prefix `rkt-`) |
| `js/rack-display.js`, `js/rack-display-core.js` | rack block colours, device images, annotations, airflow glyphs; template info from the library |
| `js/rack-palette.js`, `js/rack-palette-core.js`, `css/rack-palette.css` | rack library palette (search, categories, favourites, recents; prefix `rpal-`) |
| `js/rack-export.js`, `js/rack-export-core.js`, `css/rack-export.css` | rack export dialog: SVG, PNG 2×, print (prefix `rx-`) |
| `js/ledwall.js`, `js/ledwall-core.js`, `css/ledwall.css` | LED wall form, grid / resolution preview, pixel map export (prefix `lw-`) |
| `js/schedules.js`, `js/inventory.js`, `css/schedules.css`, `css/inventory.css` | schedules and inventory (DataTables) |
| `js/shelf.js`, `js/shelf-core.js`, `js/shelf-place.js`, `css/shelf.css` | equipment shelf view, item and location dialogs, place-from-shelf dialog (prefix `shf-`) |
| `assets.html`, `js/assets-app.js`, `js/assets-core.js`, `js/assets-stock.js`, `js/assets-scan.js`, `js/assets-io.js`, `js/assets-maint.js`, `css/assets.css` | asset inventory page `/assets`: dashboard, server-paged asset list, asset page with maintenance, stock, scan and labels, import and export, people, catalog (prefix `as-`) |
| `js/inspector.js`, `css/inspector.css`, `js/console-core.js`, `js/trace-ui.js`, `css/trace.css` | drawer content, console channels, trace drawer |
| `js/views-admin.js`, `css/admin.css`, `js/views-discovery.js`, `css/discovery.css`, `js/views-sop.js`, `css/sop.css` | Imports / History / Builds / Settings, Rooms › Locations and Systems, Discovery, SOPs |
| `js/model-core.js`, `js/api.js`, `js/merge-ui.js`, `js/swap-ui.js` (+ `js/swap-core.js`), `js/presets-core.js`, `js/suggest-ui.js`, `js/assistant-ui.js` | doc store and ops, API client, duplicate merge, device swap, presets, suggestions, assistant |
| `dev/*.html`, `dev/*-harness.js`, `dev/fixture-gen.js`, `dev/fixture-v2.json` | harnesses (index at `/static/dev/index.html`): patchview, patchtable, floorplan, rack, schedules, datatable, explorer, entity, drawer, search, feedback, wizard, rack-palette, rack-export |

Tests: `tests/test_*.py` (backend, `unittest`), `tests/js/*.test.mjs`
(`<name>-core.test.mjs` for the pure cores, `<name>-contract.test.mjs` for
the DOM contracts, `dom.test.mjs`, `syntax.test.mjs` for ES2018,
`desktop-core.test.mjs` for the desktop client), `tests/test_desktop_client.py`
(the desktop client's version, dependencies and workflow),
`tests/test_frontend_smoke.py` (every view and harness loads in headless
Chrome), `tests/test_search_kinds.py` (network hits, `status`), and the UI
suites `tests/test_ui_*.py` on the shared helper `tests/_ui.py`: `shell`,
`router` (the helper itself), `explorer`, `entity`, `datatable`, `drawer`,
`search`, `home`, `home_gallery`, `feedback`, `wizard`, the views (`pv`, `pt`, `fp`, `rk`,
`sch`, `inv`, `shelf`, `pdev`, `proom`, `ins`, `adm`, `disc`, `sop`, `rack_palette`,
`rack_export`, `rk_elev`, `rk_landing`, `rk_page`, `rk_regress`, `ledwall`) and the
loading / empty / error states (`states_shell`, `states_entity`,
`states_lists`, `states_canvas`, `states_admin`). UI suites skip without
Chrome (`FATHOM_CHROME`); `FATHOM_UI_SHOTS=<dir>` saves screenshots.

## Limits

- DWG is a closed format: export DXF, PDF or SVG, or configure the ODA File
  Converter. Binary DXF is not read; save ASCII DXF.
- PDF floor plans need a rasterizer on the server (`apt install
  poppler-utils`; the Docker image has it); documentation import reads PDF
  text with its `pdftotext`.
- Vectorworks `.vwx` has no public specification and is not read: export
  worksheets as XLSX or CSV (*Export Worksheet…*) and sheet layers as PDF,
  then use Import documentation.
- Waves session files (`.sprk`) are undocumented; the CSV fallback is the
  reliable path. The console CSV carries names, colours and patching, not
  gain, sends or inserts.
- Network discovery is on demand. The passive sources (UniFi, mDNS / Dante,
  LLDP / CDP, ARP) send nothing to AV devices; the active ones (SNMP, Yamaha
  SCP, Videohub, Q-SYS QRC) are opt-in, read-only and limited to the hosts
  you list. There is no monitoring, no scheduled scan, no subnet sweep and
  no sACN / Art-Net polling; lighting data is still an import-from-dump path.
- Members only is enforced by Fathom only: copies already downloaded,
  exported or backed up stay readable, admins always see every project, and
  with sign-in off it cannot be turned on.
- Port counts of templates marked "not verified" come from general
  knowledge; check them against the datasheet.
