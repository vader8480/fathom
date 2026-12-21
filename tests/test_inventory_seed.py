"""Demo inventory seed (SPEC FR-AIM-92): ``fathom inventory seed --demo`` fills an empty inventory with
locations, people, tagged assets from library models and stocked consumables, gives every dashboard tile
something to show, and refuses an inventory that already has assets or stock."""

from __future__ import annotations

import contextlib
import io
import re
import unittest

try:
    from _helpers import requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import requires, temp_data_dir


def run_cli(cli, *args):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cli.main(list(args))
        except SystemExit as exc:
            code = exc.code or 0
    return code, out.getvalue() + err.getvalue()


class InventorySeed(unittest.TestCase):
    def test_seed_fills_every_tile_and_runs_once(self):
        seed = requires("inventory_seed")
        shelf = requires("shelf")
        stock = requires("stock")
        people = requires("people")
        with temp_data_dir():
            n = seed.seed_demo()
            self.assertEqual(n, {"locations": 10, "people": 6, "models": len(seed.MODELS), "assets": n["assets"], "stock": 15,
                                 "kits": 2, "contracts": 2, "licenses": 2, "maintenance": 3, "audits": 1})
            self.assertGreaterEqual(n["assets"], 90)
            items = [it for it in shelf.load()["items"] if not it.get("is_kit") and it.get("category") != "kit"]
            self.assertEqual(len(items), n["assets"])
            for it in items:
                self.assertRegex(it["asset_tag"], r"^(AV|LX|IT|NW|TL)-\d{5}$")
                self.assertTrue(it.get("serial") and it.get("location") and it.get("vendor_id"), it)
            self.assertEqual(len({it["asset_tag"] for it in items}), len(items))
            ulxd = [it for it in items if it.get("template") == "shure-ulxd4q"][0]
            self.assertEqual((ulxd["manufacturer"], ulxd["model"]), ("Shure", "ULXD4Q"), "a library model fills manufacturer and model")
            laptops = [it for it in items if it.get("model") == "MacBook Air 13 M2"]
            self.assertEqual(laptops[0]["specs"]["ram_gb"], 16)
            self.assertTrue(all(re.match(r"^ccc-mac-\d\d$", it["hostname"]) for it in laptops))

            counts = shelf.dashboard()["counts"]
            self.assertGreaterEqual(counts["checked_out"], 3)
            self.assertEqual(counts["overdue"], 1)
            self.assertEqual(counts["warranty_expiring"], 1)
            self.assertEqual(sum(1 for it in items if it.get("lifecycle") == "in_repair"), 1)
            self.assertEqual(stock.low_count(), 2, "AA batteries and gaff tape start below their reorder point")
            levels = stock.levels()
            xlr = [s for s in stock.list_items() if s["sku"] == "XLR-25"][0]
            self.assertEqual(levels[xlr["id"]], {"av-store": 36})
            self.assertEqual(len(people.list_people()), 6)

            with self.assertRaises(Exception) as ctx:
                seed.seed_demo()
            self.assertEqual(getattr(ctx.exception, "status", None), 409)
            self.assertEqual(len(shelf.load()["items"]), n["assets"] + 2, "a refused seed changes nothing")

    def test_phase2_records(self):
        seed = requires("inventory_seed")
        shelf = requires("shelf")
        stock = requires("stock")
        kits = requires("kits")
        contracts = requires("contracts")
        maintenance = requires("maintenance")
        audits = requires("audits")
        racks = requires("inventory_racks")
        with temp_data_dir():
            seed.seed_demo()
            data = shelf.load()
            sku = {s["sku"]: s["id"] for s in stock.list_items()}
            self.assertEqual(sorted(k["name"] for k in kits.listing()), ["Speech kit", "Wireless mic kit A"])
            kit_a = [it for it in data["items"] if it.get("name") == "Wireless mic kit A"][0]
            view = kits.view(kit_a["id"])
            self.assertEqual(len(view["assets"]), 4)
            self.assertEqual([(s["sku"], s["qty"]) for s in view["stock"]], [("XLR-25", 6)])
            self.assertTrue(view["ready"])

            rack = racks.view(data["locations"], data["items"], "rk-booth")
            self.assertEqual(rack["u_height"], 12)
            placed = sorted(it["rack_u"]["u"] for it in data["items"] if it.get("location") == "rk-booth")
            self.assertEqual(placed, [1, 8, 10, 11])

            ending = {r["name"] for r in contracts.soon(30)}
            self.assertEqual(ending, {"Console support (SQ-6)", "ProPresenter"})
            self.assertEqual(contracts.expiring(), {"contracts": {"30": 1, "60": 1, "90": 1}, "licenses": {"30": 1, "60": 1, "90": 1}})

            fx = [it for it in data["items"] if it.get("model") == "Source Four 575W"]
            self.assertEqual(len(fx), 4)
            self.assertEqual(fx[-1]["specs"]["lamp_hours"], 0)
            rec = maintenance.view(fx[-1]["id"])["records"][0]
            self.assertEqual(rec["type"], "lamp_change")
            led = [t for t in stock.ledger() if t.get("item") == sku["HPL-575"]][-1]
            self.assertEqual(led["ref"], {"maintenance": rec["id"]})
            self.assertEqual(stock.levels()[sku["HPL-575"]], {"av-store": 5})

            self.assertEqual([(a["location"], a["state"]) for a in audits.listing()], [("youth", "completed")])
            youth = [it for it in data["items"] if it.get("location") == "youth"]
            self.assertTrue(all(it.get("audited") or it.get("assignment") for it in youth))

    def test_cli(self):
        cli = requires("cli")
        with temp_data_dir():
            code, text = run_cli(cli, "inventory", "seed")
            self.assertEqual(code, 1)
            self.assertIn("--demo", text)
            code, text = run_cli(cli, "inventory", "seed", "--demo")
            self.assertEqual(code, 0, text)
            self.assertRegex(text, r"ok: seeded \d+ assets from \d+ models, 15 stock items, 6 people and 10 locations")
            self.assertIn("plus 2 kits, a rack, 2 contracts, 2 licences, 3 maintenance records and 1 completed audit", text)
            code, text = run_cli(cli, "inventory", "seed", "--demo")
            self.assertEqual(code, 1)
            self.assertIn("already has assets or stock", text)


if __name__ == "__main__":
    unittest.main()
