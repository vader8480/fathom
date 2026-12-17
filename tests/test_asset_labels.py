"""Asset and stock labels and scanning (SPEC FR-AIM-90, 91, §4.19, §5.23): the stdlib PDF writer, Code 128,
label output per preset, code resolution and the /t/<code> link. When ``zbarimg`` and ``pdftoppm`` are
installed, the rendered labels are decoded to prove the QR and Code 128 symbols scan."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from urllib.parse import quote

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir

from fathom import asset_labels, code128
from fathom.pdf import Pdf, fit_text, text_width

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


def pdf_pages(data: bytes):
    """(page count, [decompressed content streams]) after checking the xref offsets."""
    assert data.startswith(b"%PDF-1.4"), data[:10]
    start = int(re.search(rb"startxref\n(\d+)", data).group(1))
    assert data[start:start + 4] == b"xref"
    rows = re.findall(rb"(\d{10}) 00000 n ", data[start:])
    for n, off in enumerate(rows, 1):
        assert data[int(off):].startswith(b"%d 0 obj" % n), n
    streams = [zlib.decompress(m.group(1)) for m in re.finditer(rb"stream\n(.*?)\nendstream", data, re.S)]
    return len(re.findall(rb"/Type /Page ", data)), streams


class Writers(unittest.TestCase):
    def test_pdf_writer(self):
        doc = Pdf(title="T (1)")
        page = doc.page(50, 20)
        page.rect(1, 1, 5, 5)
        page.text(10, 10, "AV-(1) \u00e9\u4e2d", 8, bold=True)
        n, streams = pdf_pages(doc.bytes())
        self.assertEqual(n, 1)
        self.assertIn(b"/F2 8 Tf", streams[0])
        self.assertIn(b"(AV-\\(1\\) \xe9?) Tj", streams[0], "escaped, WinAnsi, unmappable as ?")
        self.assertIn(b"re f", streams[0])
        self.assertAlmostEqual(text_width("AV", 10), 13.34, places=2)
        txt, size = fit_text("A very long asset name indeed", 10, 12)
        self.assertTrue(txt.endswith("\u2026") and size == 4.0)

    def test_code128(self):
        self.assertTrue(all(sum(map(int, p)) == 11 for p in code128.PATTERNS[:106]))
        self.assertEqual(len(set(code128.PATTERNS)), 107)
        self.assertEqual(code128.values("PJJ123C"), [104, 48, 42, 42, 17, 18, 19, 35, 55, 106])
        self.assertEqual(code128.values("12345678"), [105, 12, 34, 56, 78, 47, 106], "digits use code set C")
        self.assertEqual(code128.values("AV-00012")[:5], [104, 33, 54, 13, 99])
        with self.assertRaises(ValueError):
            code128.values("caf\u00e9")
        self.assertFalse(asset_labels.code128_fits("AV-00012", 20))
        self.assertTrue(asset_labels.code128_fits("AV-00012", 40))

    def test_label_outputs(self):
        labs = [asset_labels.item_label({"id": "it-abcd1234", "asset_tag": "AV-00012", "name": "Beta 58"}, "https://f.example/", "Property of CCC"),
                asset_labels.stock_label({"id": "sk-abcd1234", "sku": "XLR 25", "description": "XLR cable"}, "https://f.example")]
        self.assertEqual(labs[1]["url"], "https://f.example/t/XLR%2025")
        n, streams = pdf_pages(asset_labels.pdf_bytes(labs, "dymo-30334", True))
        self.assertEqual(n, 2, "one page per roll label")
        self.assertIn(b"(AV-00012) Tj", streams[0])
        self.assertIn(b"(Property of CCC) Tj", streams[0])
        n, _ = pdf_pages(asset_labels.pdf_bytes(labs * 15, "avery-5160", skip=29))
        self.assertEqual(n, 2, "29 skipped + 30 labels on 30-up sheets")
        with self.assertRaises(asset_labels.LabelError):
            asset_labels.check_skip(asset_labels.PRESETS["avery-5160"], 30)
        with self.assertRaises(asset_labels.LabelError):
            asset_labels.check_skip(asset_labels.PRESETS["dymo-30334"], 1)
        with zipfile.ZipFile(io.BytesIO(asset_labels.zip_bytes(labs + labs[:1], "m511-1x1"))) as z:
            self.assertEqual(sorted(z.namelist()), ["AV-00012-2.svg", "AV-00012.svg", "XLR_25.svg", "labels.csv"])
            self.assertIn('width="25.400mm"', z.read("AV-00012.svg").decode())
        self.assertEqual(asset_labels.csv_text(labs).splitlines()[0], "code,name,extra,url,id")

    @unittest.skipUnless(shutil.which("zbarimg") and shutil.which("pdftoppm"), "needs zbarimg and pdftoppm")
    def test_labels_scan(self):
        labs = [asset_labels.item_label({"id": "it-abcd1234", "asset_tag": "AV-00012", "name": "Shure Beta 58A wireless"}, "https://fathom.example.org"),
                asset_labels.stock_label({"id": "sk-abcd1234", "sku": "XLR-25", "description": "XLR cable 25 ft"}, "https://fathom.example.org")]
        with tempfile.TemporaryDirectory() as tmp:
            for preset in asset_labels.PRESETS:
                pdf = Path(tmp) / (preset + ".pdf")
                pdf.write_bytes(asset_labels.pdf_bytes(labs, preset, True))
                subprocess.run(["pdftoppm", "-r", "600", "-png", str(pdf), str(Path(tmp) / preset)], check=True)
                found = set()
                for png in Path(tmp).glob(preset + "-*.png"):
                    found |= set(subprocess.run(["zbarimg", "-q", "--raw", str(png)], capture_output=True, text=True).stdout.split())
                self.assertTrue({"https://fathom.example.org/t/AV-00012", "https://fathom.example.org/t/XLR-25"} <= found, (preset, found))
                if preset in ("brother-dk1201", "avery-5160"):
                    self.assertTrue({"AV-00012", "XLR-25"} <= found, (preset, found))


class Routes(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        users = requires("users")
        self._tmp = temp_data_dir()
        self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        users.add_user("nob", "nob-password-1", role="viewer", inventory_role="none")
        self.h = {u: dict(JSON_H, **basic(u, u + "-password-1")) for u in ("ada", "val", "nob")}
        self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "store", "name": "Store"}]})
        self.it = self.req("POST", "/api/v2/shelf/items", {"name": "Beta 58", "category": "audio", "location": "store", "serial": "SN-77"})[2]
        self.sk = self.req("POST", "/api/v2/shelf/stock", {"sku": "XLR-25", "description": "XLR cable"})[2]

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        ctype = dict((k.lower(), v) for k, v in h).get("content-type", "") if isinstance(h, list) else (h or {}).get("Content-Type", "")
        return st, h, (jbody(raw) if raw and "json" in ctype else raw)

    def test_labels_route(self):
        tag = self.it["asset_tag"]
        st, h, data = self.req("GET", "/api/v2/shelf/labels?items=%s&stock=%s&preset=dymo-30334&code128=1&extra=CCC" % (self.it["id"], self.sk["id"]), user="val")
        self.assertEqual(st, 200)
        n, streams = pdf_pages(data)
        self.assertEqual(n, 2)
        self.assertIn(("(%s) Tj" % tag).encode(), streams[0])
        st, _, csv = self.req("GET", "/api/v2/shelf/labels?items=%s&format=csv" % self.it["id"])
        self.assertIn("http://127.0.0.1/t/" + tag, csv.decode())
        st, _, z = self.req("GET", "/api/v2/shelf/labels?stock=%s&format=zip&preset=m511-1x1" % self.sk["id"])
        self.assertEqual(zipfile.ZipFile(io.BytesIO(z)).namelist(), ["XLR-25.svg", "labels.csv"])
        for q, code in (("", "bad_value"), ("items=it-00000000", "not_found"), ("items=%s&preset=nope" % self.it["id"], "bad_value"),
                        ("items=%s&format=png" % self.it["id"], "bad_value"), ("items=%s&skip=2" % self.it["id"], "bad_value")):
            st, _, err = self.req("GET", "/api/v2/shelf/labels?" + q)
            self.assertEqual(err["code"], code, q)
        self.assertEqual(self.req("GET", "/api/v2/shelf/labels?items=" + self.it["id"], user="nob")[0], 403)
        _, _, pre = self.req("GET", "/api/v2/shelf/labels/presets", user="val")
        self.assertIn("brother-dk1201", [p["id"] for p in pre["presets"]])
        self.assertEqual(pre["presets"][0]["label"], "Brady M511, 1\u2033 \u00d7 0.5\u2033 die-cut")

    def test_resolve_and_tag_link(self):
        tag = self.it["asset_tag"]
        for code, want in ((tag.lower(), self.it["id"]), ("SN-77", self.it["id"]), ("xlr-25", self.sk["id"]),
                           ("https://x.example/t/" + tag, self.it["id"]), (self.it["id"], self.it["id"])):
            st, _, hit = self.req("GET", "/api/v2/shelf/resolve?code=" + quote(code, safe=""), user="val")
            self.assertEqual((st, hit["id"]), (200, want), code)
        self.assertEqual(self.req("GET", "/api/v2/shelf/resolve?code=NOPE-1", user="val")[0], 404)
        st, h, _ = self.req("GET", "/t/" + tag, user="val")
        loc = dict(h).get("Location") if isinstance(h, list) else h["Location"]
        self.assertEqual((st, loc), (302, "/assets#/scan/" + self.it["id"]))
        st, h, _ = self.req("GET", "/t/NOPE-1", user="val")
        loc = dict(h).get("Location") if isinstance(h, list) else h["Location"]
        self.assertEqual(loc, "/assets#/scan?code=NOPE-1")
        self.assertIn(self.req("GET", "/t/" + tag, user="nob")[0], (403, 404))
        st, h, _ = call(self.app, "GET", "/t/" + tag, None, {"Accept": "text/html"})
        loc = dict(h).get("Location") if isinstance(h, list) else h["Location"]
        self.assertEqual(st, 302)
        self.assertTrue(loc.startswith("/login?next=") and tag in loc, loc)


if __name__ == "__main__":
    unittest.main()
