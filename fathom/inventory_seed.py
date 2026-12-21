"""Demo inventory for a church campus (``fathom inventory seed --demo``, SPEC FR-AIM-92).

Fills an empty inventory with locations, departments, vendors, people, about 100 assets made from two
dozen models (most from the built-in library, so they inherit manufacturer, model and specs) and 15 stock
items with opening levels, plus a few loans (one overdue), a unit in repair, a warranty that ends soon and
stock below its reorder point, so every dashboard tile has something to open. Phase 2 adds a booth rack
with units placed in it, two kits (mics with XLR cables), a support contract and a licence that end in
25 days plus a licence and a lease further out, maintenance records (a repair, an inspection and a lamp
change that took an HPL 575 from the store) and a completed audit of the youth room. Everything goes through the same
store functions as the API, so tags come from the category prefixes and every record has its history.
Serials and dates are fixed (dates relative to today), so two seeds look alike.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List

from . import audits, contracts, inventory_catalog, kits, maintenance, people, shelf, stock
from .inventory_store import InventoryError

LOCATIONS = [
    {"id": "ccc", "name": "CCC campus", "kind": "site"},
    {"id": "main", "name": "Main building", "parent": "ccc", "kind": "building"},
    {"id": "worship", "name": "Worship center", "parent": "main", "kind": "room"},
    {"id": "booth", "name": "FOH booth", "parent": "worship", "kind": "room"},
    {"id": "av-store", "name": "AV store", "parent": "main", "kind": "storage"},
    {"id": "it-closet", "name": "IT closet", "parent": "main", "kind": "room"},
    {"id": "office", "name": "Church office", "parent": "main", "kind": "room"},
    {"id": "youth", "name": "Youth room", "parent": "ccc", "kind": "room"},
    {"id": "van", "name": "AV van", "parent": "ccc", "kind": "vehicle"},
    {"id": "rk-booth", "name": "Booth rack", "parent": "booth", "kind": "rack", "u_height": 12},
]

DEPARTMENTS = ["Worship", "Youth", "Facilities", "IT", "Office"]
VENDORS = ["Full Compass", "B&H Photo", "CDW", "Sweetwater"]
PEOPLE = [
    {"name": "Jordan Reyes", "email": "jordan@example.org", "department": "Worship"},
    {"name": "Sam Okafor", "email": "sam@example.org", "department": "Worship"},
    {"name": "Priya Natarajan", "email": "priya@example.org", "department": "IT"},
    {"name": "Leah Thompson", "email": "leah@example.org", "department": "Youth"},
    {"name": "Marcus Bell", "phone": "555-0142", "department": "Facilities"},
    {"name": "Grace Kim", "email": "grace@example.org", "department": "Office"},
]

# (category, count, location, body). ``template`` names a built-in library model.
MODELS: List[Any] = [
    ("audio", 2, "booth", {"template": "shure-ulxd4q", "vendor": "Full Compass", "cost": 3999}),
    ("audio", 8, "av-store", {"template": "shure-ulxd2-sm58", "name": "Wireless handheld", "vendor": "Full Compass", "cost": 799}),
    ("audio", 12, "av-store", {"template": "shure-sm58", "vendor": "Sweetwater", "cost": 99}),
    ("audio", 4, "worship", {"template": "qsc-k12-2", "vendor": "Sweetwater", "cost": 899}),
    ("audio", 4, "youth", {"template": "qsc-k10-2", "vendor": "Sweetwater", "cost": 799}),
    ("audio", 1, "booth", {"template": "allen-heath-sq-6", "vendor": "Full Compass", "cost": 4499}),
    ("audio", 1, "youth", {"template": "behringer-x32-rack", "vendor": "Sweetwater", "cost": 1999}),
    ("audio", 1, "worship", {"template": "yamaha-rio1608-d", "vendor": "Full Compass", "cost": 5200}),
    ("audio", 2, "booth", {"template": "shure-p10t", "vendor": "Full Compass", "cost": 2799}),
    ("audio", 1, "booth", {"template": "powersoft-x8", "vendor": "Full Compass", "cost": 6200}),
    ("video", 3, "worship", {"template": "panasonic-aw-ue150", "vendor": "B&H Photo", "cost": 10995}),
    ("video", 2, "booth", {"template": "blackmagic-atem-mini-pro", "vendor": "B&H Photo", "cost": 295}),
    ("video", 2, "worship", {"template": "epson-eb-pu2010", "vendor": "B&H Photo", "cost": 6999}),
    ("video", 4, "youth", {"template": "samsung-qb65c", "vendor": "CDW", "cost": 1299}),
    ("broadcast", 1, "booth", {"template": "blackmagic-web-presenter-hd", "vendor": "B&H Photo", "cost": 495}),
    ("lighting", 12, "worship", {"template": "etc-source-four-lustr-x8", "vendor": "Full Compass", "cost": 3150}),
    ("lighting", 6, "worship", {"template": "chauvet-maverick-storm-2-profile", "vendor": "Full Compass", "cost": 4499}),
    ("lighting", 1, "booth", {"template": "etc-ion-xe-20", "vendor": "Full Compass", "cost": 11950}),
    ("lighting", 4, "worship", {"manufacturer": "ETC", "model": "Source Four 575W", "name": "Source Four ellipsoidal", "vendor": "Full Compass",
                                "cost": 389, "specs": {"lamp_hours_rated": 300}}),
    ("network", 3, "it-closet", {"template": "ubiquiti-usw-pro-24-poe", "vendor": "CDW", "cost": 699}),
    ("network", 6, "main", {"template": "generic-wifi-ap", "manufacturer": "Ubiquiti", "model": "U6 Pro", "vendor": "CDW", "cost": 159}),
    ("computer", 6, "office", {"manufacturer": "Apple", "model": "MacBook Air 13 M2", "name": "MacBook Air", "vendor": "CDW", "cost": 1099,
                               "specs": {"form_factor": "laptop", "os": "macOS", "ram_gb": 16, "storage_gb": 512}}),
    ("computer", 8, "office", {"manufacturer": "Dell", "model": "Latitude 5440", "name": "Latitude laptop", "vendor": "CDW", "cost": 1249,
                               "specs": {"form_factor": "laptop", "os": "Windows 11", "ram_gb": 16, "storage_gb": 256}}),
    ("mobile", 6, "youth", {"manufacturer": "Apple", "model": "iPad (10th generation)", "name": "iPad", "vendor": "CDW", "cost": 449,
                            "specs": {"device_type": "tablet", "os": "iPadOS", "storage_gb": 64}}),
    ("tool", 2, "av-store", {"manufacturer": "Fluke", "model": "MicroScanner2", "name": "Cable verifier", "vendor": "CDW", "cost": 549}),
]

# (sku, description, category, uom, location, on hand, reorder point, reorder qty, vendor)
STOCK = [
    ("XLR-10", "XLR cable 10 ft", "connector", "each", "av-store", 40, 10, 20, "Sweetwater"),
    ("XLR-25", "XLR cable 25 ft", "connector", "each", "av-store", 36, 10, 20, "Sweetwater"),
    ("XLR-50", "XLR cable 50 ft", "connector", "each", "av-store", 12, 4, 8, "Sweetwater"),
    ("CAT6-1000", "Cat6 bulk cable, 1000 ft box", "cable_bulk", "ft", "it-closet", 1650, 500, 1000, "CDW"),
    ("CAT6-P3", "Cat6 patch cable 3 ft", "connector", "each", "it-closet", 48, 12, 24, "CDW"),
    ("CAT6-P7", "Cat6 patch cable 7 ft", "connector", "each", "it-closet", 30, 12, 24, "CDW"),
    ("RJ45-CAT6", "RJ45 Cat6 connectors, box of 100", "connector", "box", "it-closet", 3, 1, 2, "CDW"),
    ("NC3MXX", "Neutrik NC3MXX XLR male connector", "connector", "each", "av-store", 25, 10, 25, "Full Compass"),
    ("HPL-575", "HPL 575 W lamp (Source Four)", "lamp", "each", "av-store", 6, 4, 6, "Full Compass"),
    ("GAFF-BK-2", "Gaff tape 2 in black", "tape", "roll", "av-store", 3, 6, 12, "Full Compass"),
    ("SPIKE-MIX", "Spike tape ½ in, assorted colours", "tape", "roll", "av-store", 10, 4, 10, "Full Compass"),
    ("BAT-AA", "AA batteries (Procell)", "battery", "each", "av-store", 24, 48, 144, "Full Compass"),
    ("BAT-9V", "9V batteries (Procell)", "battery", "each", "av-store", 18, 12, 36, "Full Compass"),
    ("BAT-SB900", "Shure SB900B rechargeable battery", "battery", "each", "booth", 10, 4, 4, "Full Compass"),
    ("ZIP-8", "Velcro cable ties 8 in, pack of 50", "consumable", "pack", "av-store", 4, 2, 4, "Sweetwater"),
]

AUTHOR = "seed"


def is_empty() -> bool:
    return not shelf.load()["items"] and not stock.list_items(include_archived=True)


def _record(kind: str, name: str) -> str:
    rec = next((r for r in inventory_catalog.records(kind) if str(r.get("name", "")).lower() == name.lower()), None)
    return (rec or inventory_catalog.create_record(kind, {"name": name}, AUTHOR))["id"]


def seed_demo() -> Dict[str, int]:
    """Seed the demo inventory; InventoryError 409 ``not_empty`` when there are already assets or stock."""
    if not is_empty():
        raise InventoryError(409, "the inventory already has assets or stock; seed only fills an empty one", "not_empty")
    day = date.today()

    def iso(days: int) -> str:
        return (day + timedelta(days=days)).isoformat()

    have = {loc["id"] for loc in shelf.load()["locations"]}
    shelf.set_locations(shelf.load()["locations"] + [loc for loc in LOCATIONS if loc["id"] not in have])
    deps = {name: _record("departments", name) for name in DEPARTMENTS}
    vendors = {name: _record("vendors", name) for name in VENDORS}
    folks = [people.create_person(dict(p, department=deps[p["department"]]), AUTHOR) for p in PEOPLE]

    made: List[Dict[str, Any]] = []
    for n, (cat, count, loc, body) in enumerate(MODELS):
        base = {k: v for k, v in body.items() if k != "vendor"}
        base.update(category=cat, location=loc, vendor_id=vendors[body["vendor"]], lifecycle="in_stock", condition="good",
                    purchase_date=iso(-200 - 90 * (n % 9)), funding_source="budget")
        prefix = "".join(ch for ch in str(body.get("model") or body.get("template") or "x").upper() if ch.isalnum())[:5]
        serials = ["%s%04d" % (prefix, 1000 + 37 * n + k) for k in range(count)]
        units = shelf.bulk_create({"item": base, "serials": serials}, AUTHOR)
        if cat == "computer":
            for k, unit in enumerate(units):
                shelf.update_item(unit["id"], {"hostname": "ccc-%s-%02d" % (prefix.lower()[:3], k + 1)}, AUTHOR)
        made.extend(units)

    by_model = {}
    for it in made:
        by_model.setdefault(it.get("template") or it.get("model"), []).append(it)
    mics = by_model["shure-ulxd2-sm58"]
    shelf.checkout(mics[0]["id"], {"person": folks[0]["id"], "due": iso(5), "note": "Sunday services"}, AUTHOR)
    shelf.checkout(mics[1]["id"], {"person": folks[3]["id"], "due": iso(-4), "note": "Youth retreat"}, AUTHOR)
    laptops = by_model["Latitude 5440"]
    shelf.checkout(laptops[0]["id"], {"person": folks[2]["id"], "due": ""}, AUTHOR)
    ipads = by_model["iPad (10th generation)"]
    shelf.checkout(ipads[0]["id"], {"person": folks[3]["id"], "due": iso(12)}, AUTHOR)
    proj = by_model["epson-eb-pu2010"][1]
    shelf.update_item(proj["id"], {"lifecycle": "in_repair", "condition": "poor", "notes": "Fan noise; sent for service."}, AUTHOR)
    shelf.update_item(by_model["panasonic-aw-ue150"][0]["id"], {"warranty_until": iso(45)}, AUTHOR)

    for sku, desc, cat, uom, loc, on_hand, point, qty, vendor in STOCK:
        row = stock.create_item({"sku": sku, "description": desc, "category": cat, "uom": uom, "default_location": loc,
                                 "reorder": {"point": point, "qty": qty}, "vendor_id": vendors[vendor]}, AUTHOR)
        stock.record(row["id"], {"type": "receive", "qty": on_hand, "to": loc, "reason": "Opening count"}, AUTHOR)
    extra = _phase2(by_model, {s["sku"]: s["id"] for s in stock.list_items()}, iso)
    return dict({"locations": len(LOCATIONS), "people": len(folks), "models": len(MODELS), "assets": len(made), "stock": len(STOCK)}, **extra)


def _phase2(by_model: Dict[str, List[Dict[str, Any]]], sku: Dict[str, str], iso: Any) -> Dict[str, int]:
    """Racks, kits, contracts and licences, maintenance and an audit on top of the Phase 1 demo."""
    for u, rx in zip((11, 10), by_model["shure-ulxd4q"]):
        shelf.update_item(rx["id"], {"location": "rk-booth", "rack_u": {"u": u, "face": "front"}}, AUTHOR)
    shelf.update_item(by_model["blackmagic-web-presenter-hd"][0]["id"], {"location": "rk-booth", "rack_u": {"u": 8, "face": "front"}}, AUTHOR)
    shelf.update_item(by_model["powersoft-x8"][0]["id"], {"location": "rk-booth", "rack_u": {"u": 1, "face": "front"}}, AUTHOR)

    handhelds = by_model["shure-ulxd2-sm58"]
    kit_a = shelf.create_item({"name": "Wireless mic kit A", "category": "kit", "location": "av-store", "notes": "Four handhelds and cables"}, AUTHOR)
    kits.set_contents(kit_a["id"], {"assets": [it["id"] for it in handhelds[2:6]], "stock": [{"item": sku["XLR-25"], "qty": 6}]}, AUTHOR)
    kit_b = shelf.create_item({"name": "Speech kit", "category": "kit", "location": "av-store"}, AUTHOR)
    kits.set_contents(kit_b["id"], {"assets": [it["id"] for it in by_model["shure-sm58"][:2]], "stock": [{"item": sku["XLR-10"], "qty": 2}]}, AUTHOR)

    sq6 = by_model["allen-heath-sq-6"][0]
    contracts.create("contracts", {"kind": "support", "name": "Console support (SQ-6)", "end": iso(25), "cost": 480, "assets": [sq6["id"]]}, AUTHOR)
    contracts.create("contracts", {"kind": "lease", "name": "Projector lease", "end": iso(400), "cost": 2400,
                                   "assets": [it["id"] for it in by_model["epson-eb-pu2010"]]}, AUTHOR)
    macs = by_model["MacBook Air 13 M2"]
    contracts.create("licenses", {"name": "ProPresenter", "seats": 3, "key": "DEMO-PP7-0000", "expires": iso(25),
                                  "assets": [it["id"] for it in macs[:3]]}, AUTHOR)
    contracts.create("licenses", {"name": "Dante Virtual Soundcard", "seats": 2, "expires": iso(300), "assets": [macs[3]["id"]]}, AUTHOR)

    for n, fx in enumerate(by_model["Source Four 575W"]):
        shelf.update_item(fx["id"], {"specs": {"lamp_type": sku["HPL-575"], "lamp_hours": 120 + 40 * n, "lamp_hours_rated": 300}}, AUTHOR)
    lamp_fx = by_model["Source Four 575W"][-1]
    maintenance.add(lamp_fx["id"], {"type": "lamp_change", "date": iso(-10), "description": "Replaced HPL 575 after it failed in rehearsal",
                                    "lamp": {"location": "av-store"}}, AUTHOR)
    proj = by_model["epson-eb-pu2010"][1]
    maintenance.add(proj["id"], {"type": "repair", "date": iso(-3), "description": "Sent out for fan noise", "vendor": "B&H Photo", "cost": 185,
                                 "downtime_days": 5}, AUTHOR)
    maintenance.add(by_model["allen-heath-sq-6"][0]["id"], {"type": "inspection", "date": iso(-30), "description": "Firmware check and fader clean"}, AUTHOR)

    au = audits.start({"location": "youth"}, AUTHOR)
    for row in au["expected"]:
        if row["status"] == "not_found":
            audits.scan(au["audit"]["id"], {"code": row["asset_tag"]}, AUTHOR)
    audits.complete(au["audit"]["id"], {}, AUTHOR)
    return {"kits": 2, "contracts": 2, "licenses": 2, "maintenance": 3, "audits": 1}
