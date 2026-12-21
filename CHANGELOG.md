# Changelog

Notable changes to Fathom. Versions follow `fathom.__version__`; unreleased work is listed at the top.

## Unreleased

### Asset and inventory management (Phase 2)

- **Picklists and settings screens**: Catalog › **Picklists** renames, adds and retires picklist
  values (status, condition, funding source, disposal method, maintenance type, unit of measure;
  built-in values can be renamed but not retired), and Catalog › **Settings** edits the asset tag
  format with a preview, the default loan and overdue grace days, the currency and the tracking
  threshold. Both were API-only in 0.4.0; non-admins see them read-only.
- **Maintenance records** (FR-AIM-50, 52): the asset page's **Maintenance** tab logs repairs,
  inspections, lamp changes, firmware updates and the like with date, who did it, downtime, cost and
  vendor (`<data>/inventory/maintenance.jsonl`, append-only: corrections and voids add lines), with
  per-asset totals. After a damaged check-in or damage report the asset page offers **Log repair**,
  prefilled with the damage note, which can put the asset back in service.
- **Lamp change** (FR-AIM-46): logging a lamp change on a fixture linked to a lamp stock item takes
  one lamp from stock (the ledger line names the record) and resets the lamp hours; voiding the
  record puts the lamp back.
- **Kits** (FR-AIM-20..23): a new *Kits and cases* category (tag prefix `KT`) makes an asset a kit;
  its **Contents** tab adds assets by tag or scan and fixed stock quantities ("6 × XLR-10"), and the
  new **Kits** view lists every kit with its status. Checking a kit out or in carries its items in
  one write; items that are not ready are named and can be left behind. Checking a kit in opens a
  return checklist (scan to tick, damaged notes, stock counts): what is not back is marked Missing,
  and a stock shortfall can be refilled from a store location.
- **Audits** (FR-AIM-60..63): the new **Audits** view starts an audit of a location (and the places
  inside it); the audit screen takes scans from a handheld scanner, the keyboard or the phone camera
  and shows what was found, what is still missing and what turned up from elsewhere. Completing it
  stamps everything seen as audited and can move the strays here and mark what was not found as
  Missing. New dashboard tiles and list filters: **Not audited recently** (Catalog › Settings
  *Audit every*, 180 days by default) and **End of life in 12 months**.
- **Contracts and licences** (FR-AIM-70..72): the new **Contracts** view keeps warranty, support,
  service and lease contracts and software licences, each with its provider, dates, cost, documents,
  history and the assets it covers (add them by tag or scan). Lists filter to what ends in 30, 60 or
  90 days or has expired; licences show seats used against seats bought and keep the key visible
  only to editors (never in history). Each asset's Overview gains a **Coverage** card, and the
  dashboard gains **Contracts ending in 90 days** and **Licences ending in 90 days** tiles.
- **Locations and racks** (FR-AIM-11..13): the new **Locations** view edits the location tree
  (sites, buildings, rooms, storage, racks…) without opening a project. A rack location has a
  height (42U by default) and unit numbering, and its page draws the front and rear elevation:
  click a free unit to place an asset there, or *Unrack* it. Positions never overlap on a face
  and are cleared when the asset moves. Asset pages gain **Move** (pick a location and, at a rack,
  a free position) and show the rack position on the Overview.
- **Sign in with Microsoft (OIDC)** (FR-USER-25..29): with `FATHOM_OIDC_ISSUER`,
  `FATHOM_OIDC_CLIENT_ID` and `FATHOM_OIDC_CLIENT_SECRET` set (an Entra ID app registration), the
  login page offers a provider button. The code flow uses PKCE, and the id_token is checked (RS256
  only) without new dependencies. Sign-ins link to existing logins by username or email and never
  create accounts; Settings › Users shows and unlinks them, and `fathom oidc check` tests the
  settings. Two-step sign-in for these sign-ins is left to Entra; password sign-in stays.
- **Two-step sign-in** (FR-USER-20..24): sign-in can ask for a 6-digit code from an authenticator
  app (TOTP) after the password, with ten single-use recovery codes. Admins and managers must set
  it up at their next sign-in (Catalog › Settings › **Two-step sign-in** picks the roles); anyone
  can turn it on under the account menu › **Two-step sign-in…**. Admins reset a lost phone under
  Settings › Users › *Reset MFA*, with `fathom user mfa-reset <name>` or the Helm value
  `admin.resetMfa`; `FATHOM_AUTH` accounts are exempt as break-glass and `FATHOM_MFA_REQUIRED=0`
  lifts the requirement server-wide. HTTP Basic auth is refused for accounts with it on.
- **Email notifications** (FR-AIM-110..113): with an SMTP relay configured (`FATHOM_SMTP_HOST`,
  `_PORT`, `_TLS`, `_USER`, `_PASSWORD`, `_FROM`; the chart treats `FATHOM_SMTP_PASSWORD` as a
  secret) the server mails a **daily digest** (overdue loans, low stock, contracts and licences at
  90, 60 and 30 days, each mark once) at the hour set in Catalog › Settings, **damage reports**
  right away, and optional **borrower reminders** once a day. Each user sets an email and what they
  receive under **Notifications** (account menu, or My items); defaults follow the inventory role.
  No email carries a cost or licence key. Inventory admins get an **Email** card with a test email,
  a digest preview, *Send digest now* and the outbox (`<data>/inventory/outbox.jsonl`). New CLI:
  `fathom user email <name> <addr>` and `fathom inventory notify [--dry-run] [--force]`.
- **Expiry tiles** show the 30- and 60-day counts under the 90-day number ("1 in 30 days · 1 in 60").
- **Demo data and Phase 2 acceptance**: `fathom inventory seed --demo` now also seeds a 12U booth
  rack with four units placed, two kits (four wireless handhelds with 6 × XLR 25 ft; a speech kit),
  a support contract and a licence ending in 25 days plus a lease and a licence further out, a
  repair, an inspection and a lamp change (one HPL 575 issued from the store), and a completed
  audit of the youth room. `tests/test_ui_aim_phase2.py` walks the seven Phase 2 acceptance
  criteria on it (kit out and short return, audit reconciliation, lamp change, expiry tiles and
  digest, rack overlap, MFA enrolment, OIDC). The admin guide gains a deployment checklist for
  Microsoft sign-in, the SMTP relay and MFA enrolment.

## 0.4.0

### Asset and inventory management (Phase 1)

- **Inventory catalog** (FR-AIM-01..04): the shelf's nine fixed categories become an editable tree
  (IT, Network and infrastructure, Audio / video, Lighting, Cable, Tools, Other, Consumables as
  stock) with tag prefixes and inherited fieldsets seeded from the requirements' §4.4 (new field
  types: multi select, IP, MAC, link). Picklists (lifecycle, condition, funding source, disposal
  method, maintenance type, unit of measure), inventory settings and manufacturer, vendor and
  department records. Lifecycle and condition read as Available, In service, Missing and Damaged.
  Stored shelf data is unchanged; `catalog.json` holds only what an admin changed.
- **Inventory roles and people** (FR-AIM-05..07): inventory roles admin, manager, technician,
  volunteer, read-only and none, defaulting from the global role (editor → technician, viewer →
  read-only). Volunteers check out and in and add borrowers without seeing financial fields; the
  new global role `none` gives an inventory-only account no project access. Shelf routes now
  check inventory capabilities, and categories, picklists and settings need inventory admin.
  People register (`people.json`, `/api/v2/shelf/people`), set roles in Settings › Users, invites
  and `fathom user inventory-role`.
- **Asset register** (FR-AIM-08, 09, 80): auto asset tags per category prefix from never-reused
  sequences; create from a model; bulk create (count or serials), clone and batch changes in one
  write; owner, department, vendor, invoice, funding source, replacement cost, depreciation,
  in-service and end-of-life dates; disposal requests with manager approval; damage reports.
  Server-side search, filters, sort and paging (`GET /api/v2/shelf/items`, gzip), with a 25k-asset
  performance test; the shelf now holds up to 50 000 items. A new single unit now gets an asset
  tag (pass `auto_tag: false` to skip), and setting lifecycle Disposed directly needs a manager.
- **Asset inventory page** (FR-AIM-81): `/assets` with a dashboard, the server-paged asset list
  (search, filters, bulk move and archive), an asset page (check-out and in, damage, disposal
  request and decision, duplicate, history), people and catalog lists. Accounts with global role
  `none` land there from `/`, `/shelf/<item>` links open the asset's page instead of a project's
  shelf view, and `GET /api/v2/shelf/dashboard` serves the counts. The shared DataTable gains a
  `remote` mode for server paging, and item filters accept `a|b`.
- **Documents and photos** (FR-AIM-15): upload photos, manuals, invoices, receipts, warranties
  and other documents to assets, people and library models (`inventory/files/`, an index in
  `inventory/files.json`). An asset's first photo becomes its header photo (`PUT …/photo`
  changes it); volunteers may add damage photos, also from the Report damage dialog; invoices
  and receipts need financial access. Only common document and image types are accepted, and
  files download with the sandboxing file CSP. Purging an asset deletes its files.
- Inventory access fixes: `/shelf/<item>` links need inventory view (an account without it gets 403
  whether or not the item exists), and `f.vendor_id` is ignored for callers without financial access.
- **Stock** (FR-AIM-40..45): consumables and bulk goods by quantity (`inventory/stock.json`) with
  an append-only ledger (`inventory/stock-ledger.jsonl`): receive, issue (to a person or text),
  transfer, count / adjust and write off, with levels per location replayed from the ledger,
  never below zero; mistakes are undone with a reversing line. Low stock by total and by
  location, a Low stock dashboard tile, and a reorder report grouped by vendor for people with
  financial access. `/assets` gains Stock: list, item page with levels and ledger, dialogs.
- **Check-out and check-in v2** (FR-AIM-30..33): check out to a person record (or `"me"`),
  with **Me** and recent borrowers in the dialog; the due date defaults to `checkout_days` on the
  server too. Returning an item as damaged needs a note and sends it to repair, and items in
  repair or on order cannot go out (409 `not_ready`). New `overdue_grace_days` setting, and a
  **My items** view (`GET /api/v2/shelf/me`) with check-in.
- **Labels and scanning** (FR-AIM-90, 91): print asset and stock labels with a QR code (and an
  optional Code 128 barcode) as a PDF, SVG files for the Brady app or a CSV, for Brady M511,
  Avery 5160, Dymo 30334 and Brother DK-1201 stock (`GET /api/v2/shelf/labels`, a stdlib PDF
  writer). Scanning a label with a phone's camera opens `/t/<tag>`, which lands on quick actions:
  check out to yourself or a recent borrower in two taps, check in, report damage. `/assets`
  gains **Scan** for handheld scanners, typed codes and, where the browser supports it, the camera.
- **Import and export** (FR-AIM-82, 83): `/assets` › **Import** brings in assets, stock items,
  locations and library models from CSV, TSV or XLSX: upload, check the suggested column mapping,
  preview every row (new, update, unchanged, problem; nothing saved), then import the valid rows in
  one write and download the problem rows as `errors.csv`. Dates, money, and names or paths of
  categories, locations, people and picklist values are understood; re-importing a file changes
  nothing. **Export** on the asset (with its filters), stock and people lists downloads CSV or XLSX
  (stdlib writer) that imports back as updates; financial columns need financial access.
- **Catalog admin and models in the UI**: Catalog › **Add category** (inventory admins) creates a
  category with its tracking, tag prefix (top level only) and fields; clicking a category edits
  its name, prefix and fields (retire, never delete). **New asset** gains *From a model*, which
  picks a library model and fills manufacturer, model, category and specs. The person dialog gains
  *Login* (technicians and up) to link a person to a Fathom login for **Me** and **My items**.
- **Demo data and acceptance** (FR-AIM-92): `fathom inventory seed --demo` fills an empty inventory
  with a church campus (locations, people, about 100 assets from two dozen models, stock with
  reorder points, loans, a repair) so every dashboard tile has data. `tests/test_ui_aim_acceptance.py`
  walks the nine Phase 1 acceptance criteria in headless Chrome, and `docs/inventory-admin.md` is
  the admin guide.

## 0.3.2

Baseline for this changelog: equipment shelf as the asset source of truth (categories,
identifiers, lifecycle, check-out / check-in, history), model lookup, desktop client, Helm chart.
