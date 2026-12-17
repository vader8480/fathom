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
            self.assertEqual(n, {"locations": 9, "people": 6, "models": len(seed.MODELS), "assets": n["assets"], "stock": 15})
            self.assertGreaterEqual(n["assets"], 90)
            items = shelf.load()["items"]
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
            self.assertEqual(len(shelf.load()["items"]), n["assets"], "a refused seed changes nothing")

    def test_cli(self):
        cli = requires("cli")
        with temp_data_dir():
            code, text = run_cli(cli, "inventory", "seed")
            self.assertEqual(code, 1)
            self.assertIn("--demo", text)
            code, text = run_cli(cli, "inventory", "seed", "--demo")
            self.assertEqual(code, 0, text)
            self.assertRegex(text, r"ok: seeded \d+ assets from \d+ models, 15 stock items, 6 people and 9 locations")
            code, text = run_cli(cli, "inventory", "seed", "--demo")
            self.assertEqual(code, 1)
            self.assertIn("already has assets or stock", text)


if __name__ == "__main__":
    unittest.main()
