"""Asset register at scale (SPEC NFR-2, FR-AIM-80): with 25 000 assets a searched, filtered, sorted page answers
within one second, a later page reuses the parsed shelf, and one edit stays a human-paced write."""

from __future__ import annotations

import gzip
import json
import random
import time
import unittest
from pathlib import Path

try:
    from _helpers import call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import call, get_app, jbody, requires, temp_data_dir

N = 25000
CATS = ["audio", "video", "lighting", "computer", "network", "broadcast", "tool", "other", "mobile", "server"]
MAKERS = ["Shure", "Sennheiser", "Yamaha", "Allen & Heath", "Chauvet", "ETC", "Dell", "Apple", "Ubiquiti", "Blackmagic"]


def _items(n: int):
    rnd = random.Random(7)
    locs = ["loc-%02d" % i for i in range(40)]
    for i in range(n):
        cat = CATS[i % len(CATS)]
        it = {"id": "it-%08x" % i, "name": "%s unit %d" % (cat.title(), i), "category": cat, "kind": "other", "quantity": 1,
              "manufacturer": MAKERS[i % len(MAKERS)], "model": "M-%d" % (i % 300), "serial": "SN%07d" % i,
              "asset_tag": "AV-%05d" % i, "location": rnd.choice(locs), "cost": float(rnd.randint(20, 5000)),
              "purchase_date": "2024-%02d-%02d" % (rnd.randint(1, 12), rnd.randint(1, 28)), "notes": "rack %d" % (i % 50),
              "created": "2026-01-01T00:00:00Z", "updated": "2026-01-%02dT00:00:00Z" % (1 + i % 28)}
        if i % 7 == 0:
            it["hostname"] = "host-%d" % i
            it["ip"] = "10.%d.%d.%d" % (i // 65536 % 256, i // 256 % 256, i % 256)
        if i % 97 == 0:
            it["assignment"] = {"to": "Volunteer %d" % i, "since": "2026-01-01T00:00:00Z", "due": "2026-01-08"}
        yield it


class Scale(unittest.TestCase):
    def test_25k_assets_page_under_one_second(self):
        app = get_app()
        S = requires("shelf")
        with temp_data_dir() as data:
            inv = Path(data) / "inventory"
            inv.mkdir(parents=True, exist_ok=True)
            locs = [{"id": "loc-%02d" % i, "name": "Room %d" % i} for i in range(40)]
            (inv / "shelf.json").write_text(json.dumps({"version": 1, "items": list(_items(N)), "locations": locs}), encoding="utf-8")

            t0 = time.perf_counter()
            st, h, b = call(app, "GET", "/api/v2/shelf/items?q=shure&f.category=audio&sort=-updated&size=50", headers={"Accept-Encoding": "gzip"})
            first = time.perf_counter() - t0
            self.assertEqual(st, 200)
            self.assertEqual(h.get("content-encoding"), "gzip")
            body = json.loads(gzip.decompress(b))
            self.assertEqual(body["total"], N // len(CATS))
            self.assertEqual(len(body["items"]), 50)
            self.assertLess(first, 1.0, "first page with a cold cache took %.2fs (NFR-2: < 1 s at 25k assets)" % first)

            t0 = time.perf_counter()
            st, _, b = call(app, "GET", "/api/v2/shelf/items?q=host-7&sort=name&page=3&size=20")
            warm = time.perf_counter() - t0
            self.assertEqual(st, 200)
            self.assertGreater(jbody(b)["total"], 0)
            self.assertLess(warm, 0.5, "a warm page took %.2fs" % warm)

            t0 = time.perf_counter()
            S.update_item("it-%08x" % 42, {"notes": "moved to the loft"})
            write = time.perf_counter() - t0
            self.assertLess(write, 3.0, "one edit at 25k assets took %.2fs" % write)
            st, _, b = call(app, "GET", "/api/v2/shelf/items?q=loft")
            self.assertEqual([i["id"] for i in jbody(b)["items"]], ["it-%08x" % 42], "the cache sees the write")


if __name__ == "__main__":
    unittest.main()
