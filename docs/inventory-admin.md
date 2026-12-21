# Asset inventory: admin guide

How to set up and run Fathom's asset inventory (`/assets`) for one site. The contract is
`docs/SPEC.md` (FR-AIM, §4.14–4.20, §5.19–5.24, §6.18); this guide is the order to do things in.

## 1. Try it with demo data

On a fresh data directory:

```sh
fathom inventory seed --demo
```

This adds a church campus: nine locations, five departments, four vendors, six people, about 100
assets made from two dozen models (wireless mics, speakers, consoles, PTZ cameras, projectors,
moving lights, switches, laptops, iPads) and 15 stock items (XLR and Cat6 cables, HPL 575 lamps,
gaff tape, AA and 9V batteries) with opening counts. A few items are checked out (one overdue),
one projector is in repair, a camera's warranty ends soon and two stock items are below their
reorder point, so every dashboard tile has something in it. The seed refuses to run when the
inventory already has assets or stock; use a scratch `FATHOM_DATA` to try it.

## 2. Accounts and roles

Each login has a **project role** (none, viewer, editor, admin) and an **inventory role**:

| Inventory role | Can |
| --- | --- |
| admin | everything, plus categories, fields, picklists and settings |
| manager | approve disposals, plus everything a technician can |
| technician | add and edit assets and stock, import, print labels, see costs |
| volunteer | check gear out and in, report damage, add borrowers; no costs, no edits |
| read_only | look, including costs |
| none | no inventory access |

Without an inventory role a login follows its project role: editors are technicians, viewers are
read-only. A volunteer who should see no projects gets project role `none`; they land on
`/assets` when they sign in.

Set roles under **Settings › Users** or on the command line:

```sh
fathom user add maria --role none --inventory-role volunteer
fathom user inventory-role jordan technician
```

Link a login to a **person** (People › the person › *Login*, technicians and up) so **Check out → To me** and
**My items** work for them. Borrowers without a login are people too.

## 3. Catalog

**Catalog › Categories** (inventory admins). The built-in tree covers IT, network, audio / video,
lighting, cable, tools and consumables, each with its own fields. **Add category** creates one:
give it a name, put it inside another category or at the top level, choose whether units are
tagged assets or counted stock, and add fields (text, numbers, dates, yes / no, lists, IP or MAC
addresses). Only top-level categories have a **tag prefix**; sub-categories use their top-level
prefix. Click a category to rename it, change its prefix or add fields. Fields are retired, never
deleted, so values already stored keep their meaning.

Departments, vendors and manufacturers are on the other Catalog tabs.

**Catalog › Picklists** (inventory admins) renames the values offered in drop-downs: status,
condition, funding source, disposal method, maintenance type and unit of measure. Lists without
built-in meaning also take new values, and a value you no longer use is retired (it stays on the
records that have it). Values marked *Built in* drive behaviour (for example Damaged sends an item
to repair), so they can be renamed but not retired; status and condition have a fixed set of
values.

**Catalog › Settings** (inventory admins) sets the asset tag format (digits, separator, whether
new assets get the next tag automatically, with a preview), the default loan length and overdue
grace days, the currency and the cost from which items are usually tracked as assets rather than
stock. Everyone else sees both screens read-only.

## 4. Locations

Locations are a tree (site › building › room › storage, vehicles, cases). Edit them from the
**Shelf** view of any project (**Locations…**) or with `PUT /api/v2/shelf/locations`. A location
that still holds items cannot be removed; move the items first.

## 5. Getting your gear in

- **A few items**: **New asset** on the dashboard or the asset list. Pick a library model under
  *From a model* to fill manufacturer, model, category and specs, and set *How many units* to add
  several at once; each gets the next tag (`AV-00042`).
- **A spreadsheet**: **Import** (technicians and up). Upload CSV or Excel, check which column is
  which, press **Preview** (nothing is saved yet), then **Import**. Rows with problems are left
  out; download them as a CSV, fix them and import that file. Importing the same file again
  changes nothing, so it is safe to re-run. Tip: **Export** a list first to get a sheet with the
  right columns.
- **Stock**: **Stock › New stock item**, then **Receive** the opening count. Set a reorder point
  so the item shows on the low-stock tile when it runs down.

## 6. Labels and scanning

Set `FATHOM_PUBLIC_URL` to the address phones use (for example `https://av.example.org`), so the
QR codes on labels open the right server. Then **Print labels** from the asset list (select rows),
an asset page or a stock item. Presets: Brady M511 (1″ × 0.5″ and 1″ × 1″), Avery 5160 sheets,
Dymo 30334 and Brother DK-1201. Print the PDF at 100 % (no "fit to page"); for the Brady M511
choose *SVG files for the Brady app* and print from Brady Workstation.

Scanning a label with a phone's Camera app opens the asset with big **Check out**, **Check in**
and **Report damage** buttons. On a desktop, **Scan** takes a handheld barcode scanner or a
typed tag.

## 7. Day to day

- **Dashboard**: checked out, overdue, in repair, damaged, missing, disposal requests, warranties
  ending in 90 days and low stock; each tile opens the matching list.
- **Check in damaged** sends the unit to repair and keeps the note in its history. Managers
  approve or reject disposal requests from the asset page.
- **Maintenance**: the asset page's Maintenance tab logs repairs, inspections, lamp changes and
  other work with the date, who did it, days out of service, cost and vendor, and totals them.
  After a damage report the asset shows **Log repair**, prefilled with the note; tick *Back in
  service* when it is fixed. A mistake is corrected with **Edit** or removed with **Void**; the
  earlier version is kept.
- **Lamp changes**: give a fixture's *Lamp* field the lamp's stock item (for example HPL-575).
  Logging a lamp change then takes one lamp from stock and resets the lamp hours to 0; voiding
  the record puts the lamp back on the shelf.
- **Kits**: create an asset in *Kits and cases* (it gets a `KT` tag), then use its **Contents**
  tab to scan in the assets that live in the case and add fixed stock quantities (for example
  6 × XLR-10). Checking the kit out takes everything with it; if something is in repair or already
  out, the dialog names it and a second press leaves it behind. Checking it in opens a checklist:
  scan or tick what came back, note damage, count the cables. Anything not ticked is marked
  Missing (untick *Mark … as Missing* to leave it with the borrower), and a cable shortfall can be
  refilled from the store in the same step. The **Kits** view shows which kits are out or not ready.
- **Audits**: open **Audits**, pick a location (the rooms inside it are included) and press
  *Start audit*. Walk the room scanning labels with a handheld scanner or *Use the camera* on a
  phone; the screen shows what is found, what is not found yet and anything that belongs
  elsewhere. *Complete audit* stamps everything seen as audited and, if you tick them, moves the
  strays to this location and marks what was not found as Missing (checked-out items never are).
  The dashboard's **Not audited recently** tile (Catalog › Settings *Audit every*, 180 days by
  default) and **End of life in 12 months** tile show what needs attention.
- **Contracts and licences**: open **Contracts** and press *New contract* (warranty, support,
  service or lease) or switch to *Licences* and press *New licence*. Pick the provider from the
  vendor list or type one, set the dates and cost, then add the covered assets by tag or scan on
  the record's page and upload the terms or certificate under *Documents*. The filter shows what
  ends in 30, 60 or 90 days or has expired, and the dashboard tiles count what ends in 90 days.
  Licence keys are shown only to people who can edit the inventory and never appear in history;
  costs need financial access. Each asset's Overview lists the contracts and licences that cover
  it. Records are archived, not deleted.
- **Locations and racks**: open **Locations** to add, rename or move locations (*New location*,
  then *Edit* on a location's page). A location can only be deleted once its assets, stock and
  the locations inside it have moved. Set the kind to *Rack* to give it a height and unit
  numbering; its page then shows the front and rear of the rack. Click a free unit to place an
  asset that is already at the rack (or scan one from elsewhere), and *Unrack* to take it out.
  An asset's *Move* button moves it and, at a rack, picks a free position for its height (from
  its library model, 1U otherwise). Moving an asset out of a rack frees its units.
- **History** on each asset lists every change with the old and new value, who and when.
- **Export** the asset list (with its current filters), stock or people as Excel or CSV for
  audits and insurance. People without financial access get no cost columns.

## 8. Email

Fathom can email people about what needs attention. It needs an SMTP relay (for Microsoft 365,
`smtp.office365.com`, port 587, a mailbox with SMTP AUTH enabled). Set on the server:

```bash
FATHOM_SMTP_HOST=smtp.office365.com
FATHOM_SMTP_PORT=587
FATHOM_SMTP_TLS=starttls          # ssl for port 465, none for a local relay
FATHOM_SMTP_USER=fathom@example.org
FATHOM_SMTP_PASSWORD=...          # a secret: in the Helm chart, put it in the Secret
FATHOM_SMTP_FROM=fathom@example.org
FATHOM_PUBLIC_URL=https://fathom.example.org   # so emails link back to the asset
```

Restart the server, then under **Catalog › Settings › Email** send a test email. Then:

- **Who gets what.** Each person sets their email under **Notifications** (the account menu in
  the project app, or **My items**); an admin can also set it under Settings › Users or with
  `fathom user email <name> <address>`. Technicians and up get low stock and contracts ending by
  default; managers and admins also get overdue loans and damage reports. Volunteers get nothing
  but their own reminders. Anyone can turn a kind off.
- **Daily digest.** Once a day at the hour in **Catalog › Settings › Notifications** (server
  time, 07:00 by default): overdue loans, low stock, and contracts and licences 90, 60 and 30 days
  before they end (each only once per step). People with nothing to read get no email. Emails
  never show costs or licence keys.
- **Damage reports** go out as soon as someone reports damage, to managers by default (or
  technicians, or nobody).
- **Borrower reminders** (off by default): a borrower with an email gets one reminder a day while
  something is overdue. The email comes from their People record, or from their login if it is
  linked.
- **Check it.** *Preview digest* shows what each person would get today; *Send digest now*
  sends it again; the **Outbox** lists every email sent or failed (failures say why, never the
  password). `fathom inventory notify --dry-run -v` prints the same preview on the server, and a
  systemd timer can run `fathom inventory notify` instead of the built-in scheduler.

## 9. Two-step sign-in

Admins and managers must use an authenticator app (Microsoft Authenticator, Google Authenticator,
1Password or similar) as a second step when they sign in. The first time they sign in after this is
turned on, Fathom shows a QR code to scan, asks for one code from the app, and shows ten
**recovery codes** to keep somewhere safe; nothing else opens until that is done. After that, every
sign-in asks for the password and then the 6-digit code. Anyone else can turn it on for
themselves under the account menu › **Two-step sign-in…**.

- **Who must use it.** **Catalog › Settings › Two-step sign-in** lists the inventory roles that
  must (admins and managers by default; a server admin counts as an admin).
- **Lost phone.** Sign in with a recovery code instead of the app code (each works once), then
  make new codes or ask an admin for a reset.
- **Reset someone.** **Settings › Users** › *Reset MFA*, or on the server
  `fathom user mfa-reset <name>`. It removes their app and codes and signs them out; if their role
  requires it, they set it up again at their next sign-in.
- **Locked out yourself (Kubernetes).** Reset from inside the pod:

  ```sh
  kubectl -n <namespace> exec deploy/fathom -- fathom user mfa-reset admin
  ```

  or upgrade the release once with `--set admin.resetMfa=true` (the init container resets the
  `admin.username` account), then set it back to `false`. Accounts from `FATHOM_AUTH` never ask
  for a code, so a break-glass account there always gets in; `FATHOM_MFA_REQUIRED=0` turns the
  requirement off server-wide without touching anyone's app.
- **Scripts** that use HTTP Basic auth (`curl -u`) need an account without two-step sign-in
  (for example a technician that is not required to use it) or a `FATHOM_AUTH` account.

## 10. Sign in with Microsoft

Staff can sign in with their Microsoft 365 account instead of a Fathom password.

1. In the Entra admin center, **App registrations › New registration**: single tenant, platform
   **Web**, redirect URI `https://<your Fathom address>/auth/oidc/callback`. Under
   **Certificates & secrets** add a client secret.
2. On the server set (the secret goes in the Secret in Kubernetes):

   ```bash
   FATHOM_OIDC_ISSUER=https://login.microsoftonline.com/<tenant id>/v2.0
   FATHOM_OIDC_CLIENT_ID=<application (client) id>
   FATHOM_OIDC_CLIENT_SECRET=...
   FATHOM_PUBLIC_URL=https://fathom.example.org
   ```

   Restart, then run `fathom oidc check`: it prints the redirect URI to register and checks that
   Fathom can reach Microsoft.
3. The login page now shows **Sign in with Microsoft** above the password fields.

- **Who gets in.** Only people who already have a Fathom login. The first sign-in links the
  Microsoft account to the login whose **username or email** equals their sign-in name (usually
  their work email); after that the link holds even if the name changes. Anyone else is told to
  ask an admin. Add people under Settings › Users (set their email) before they try.
- **Two-step sign-in** for Microsoft sign-ins is Microsoft's (use Entra conditional access);
  Fathom does not ask for its own code then. Password sign-ins still need Fathom's.
- **Wrong person linked?** Settings › Users › *Unlink SSO* (or `fathom user oidc-unlink <name>`);
  the next Microsoft sign-in links again by name.
- **Microsoft down?** Password sign-in keeps working.

## 11. Data and backups

Inventory data lives in `<FATHOM_DATA>/inventory/`: `shelf.json` (assets and locations),
`stock.json` and `stock-ledger.jsonl`, `people.json`, `catalog.json`, `events.jsonl` (history),
`notify.json` and `outbox.jsonl` (email state and log) and `files/` (photos and documents). Uploaded import files are kept for a day in
`inventory/.imports/`. **Settings › Backups** (or `fathom backup create`) includes all of it.
