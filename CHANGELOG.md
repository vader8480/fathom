# Changelog

Notable changes to Fathom. Versions follow `fathom.__version__`; unreleased work is listed at the top.

## Unreleased

### Asset and inventory management (Phase 1)

- **Inventory catalog** (FR-AIM-01..04): the shelf's nine fixed categories become an editable tree
  (IT, Network and infrastructure, Audio / video, Lighting, Cable, Tools, Other, Consumables as
  stock) with tag prefixes and inherited fieldsets seeded from the requirements' §4.4 (new field
  types: multi select, IP, MAC, link). Picklists (lifecycle, condition, funding source, disposal
  method, maintenance type, unit of measure), inventory settings and manufacturer, vendor and
  department records. Lifecycle and condition read as Available, In service, Missing and Damaged.
  Stored shelf data is unchanged; `catalog.json` holds only what an admin changed.

## 0.3.2

Baseline for this changelog: equipment shelf as the asset source of truth (categories,
identifiers, lifecycle, check-out / check-in, history), model lookup, desktop client, Helm chart.
