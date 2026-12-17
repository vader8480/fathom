"""Documentation import (FR-IMP-14..18, SPEC §5.10.3): XLSX / CSV / text / PDF readers, table recognition, Vectorworks
refusal with the export path, local reading with the Helper off, review → apply, and the Helper path.

The Helper path never reaches a provider: ``fathom.llm.http.post_json`` is replaced by a recorder and a socket guard
fails any connection. It pins the consent rules: the destination and the exact scope are named, one request per
explicit consent (single-use nonce), no retry of any kind, and every send counts against the daily cap.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import unittest
import zipfile
from unittest import mock

from _helpers import FIXTURES, call, get_app, install_sunday, jbody, png_bytes, requires, sunday_doc, temp_data_dir
from test_photo_import import guard, recording
from test_security import users_env

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
KEY = "sk-test-DOCS-0123456789"
P = "/api/v2/projects/proj"
SCOPE = json.loads((FIXTURES / "doc_import_scope.json").read_text(encoding="utf-8"))

INPUTS = b"Ch,Source,Mic/DI,Stage box\n1,Kick In,Beta 91A,SB1-01\n2,Snare,SM57,SB1-02\n3,Pastor,ULXD2,SB1-03\n4,Keys L,DI,SB1-04\n"
CABLES = (b"From,From port,To,To port,Medium,Cable\nSound Board,Out 1,Main Speakers - L/R,In,XLR,A-001\n"
          b"ATEM Mini,HDMI Out,Samsung TV - 1,HDMI 1,HDMI,V-002\nSound Board,Out 2,New Amp,In 1,XLR,A-003\n")
GEAR = b"Qty;Manufacturer;Model;Description\n2;Shure;SM58;Vocal mic\n1;Behringer;X32 Rack;Console\n"
PATCH = b"Kick In -> SB1 / 1\nSound Board -> Main Speakers - L/R\nATEM Mini => Lobby Display\n"
ARGS = {
    "devices": [{"name": "Sound Board", "kind": "console"},
                {"name": "Pulpit Mic", "manufacturer": "Shure", "model": "MX418", "kind": "mic", "confidence": "low", "source": "scan.pdf p.1"},
                {"name": "Lobby TV", "kind": "display", "count": 2}],
    "connections": [{"from": "Pulpit Mic", "to": "Sound Board", "to_port": "Ch 5", "medium": "analog", "label": "Pulpit"}],
    "note": "Page 2 is blurry.",
}


def b64(data):
    return base64.b64encode(data).decode("ascii")


def item(name, data, **extra):
    return dict({"name": name, "data": b64(data)}, **extra)


def openai_reply(args=None, content=None):
    msg = {"role": "assistant", "content": content}
    if args is not None:
        msg["tool_calls"] = [{"id": "call_d1", "type": "function", "function": {"name": "propose_documentation", "arguments": json.dumps(args)}}]
    return 200, {"id": "chatcmpl-d1", "model": "gpt-4o", "choices": [{"index": 0, "finish_reason": "tool_calls", "message": msg}],
                 "usage": {"prompt_tokens": 900, "completion_tokens": 120}}


def xlsx(sheets):
    """A minimal XLSX: ``{"Sheet": [[cell, …], …]}``; strings go to sharedStrings, numbers stay numbers."""
    buf = io.BytesIO()
    shared = []

    def col(i):
        return chr(ord("A") + i)

    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        wb = ['<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
              'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
        rels = ['<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
        for n, (name, rows) in enumerate(sheets.items(), 1):
            wb.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (name, n, n))
            rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                        'Target="worksheets/sheet%d.xml"/>' % (n, n))
            xml = ['<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
            for r, row in enumerate(rows, 1):
                xml.append('<row r="%d">' % r)
                for c, v in enumerate(row):
                    ref = "%s%d" % (col(c), r)
                    if isinstance(v, (int, float)):
                        xml.append('<c r="%s"><v>%s</v></c>' % (ref, float(v)))
                    elif v.startswith("inline:"):
                        xml.append('<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, v[7:]))
                    else:
                        shared.append(v)
                        xml.append('<c r="%s" t="s"><v>%d</v></c>' % (ref, len(shared) - 1))
                xml.append("</row>")
            xml.append("</sheetData></worksheet>")
            z.writestr("xl/worksheets/sheet%d.xml" % n, "".join(xml))
        wb.append("</sheets></workbook>")
        rels.append("</Relationships>")
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        z.writestr("xl/sharedStrings.xml", '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
                   "".join("<si><t>%s</t></si>" % s for s in shared) + "</sst>")
    return buf.getvalue()


def pdf(pages):
    """A text PDF, one string per page (lines split on newlines); an empty string is a page without a text layer."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        lines = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in text.split("\n")] if text else []
        stream = "BT /F1 11 Tf 40 760 Td 14 TL " + " ".join("(%s) '" % ln for ln in lines) + " ET" if lines else "0 0 1 rg 10 10 50 50 re f"
        objs.append("<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % len(objs))
        kids.append(len(objs))
    objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), len(kids))
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    out += "".join("%010d 00000 n \n" % off for off in offsets).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode()
    return out


DRAWINGS = pdf(["SIGNAL FLOW - SANCTUARY\nShure SM58 -> Sound Board\nTitle block: Rev 3", "",
                "RACK A\nBehringer X32 Rack\nBlackmagic ATEM Mini Pro"])


def configure(enabled=True, provider="openai", model="gpt-4o", **extra):
    body = {"provider": provider, "model": model, "doc_import": enabled}
    if provider != "openai_compat":
        body["api_key"] = KEY
    body.update(extra)
    return requires("llm.config").save(body, by="test")


def destination(app, headers=JSON_H):
    st, _, b = call(app, "GET", P + "/doc-import", None, headers)
    assert st == 200, (st, b)
    return jbody(b)["assistant"]["destination"]


_n = [0]


def consent(app, files, hint="", room="main", headers=JSON_H, **override):
    """A fresh consent naming the destination and the scope of exactly these request files."""
    di = requires("doc_import")
    d = destination(app, headers)
    _n[0] += 1
    out = {"accepted": True, "provider": d["provider"], "model": d["model"], "host": d["host"], "nonce": "test-nonce-%06d-x" % _n[0],
           "scope": di.scope_of(di.decode_files(files), room, di._clip(hint, di.MAX_HINT))}
    out.update(override)
    return out


class Scope(unittest.TestCase):
    def test_scope_matches_the_shared_fixture(self):
        di = requires("doc_import")
        for case in SCOPE["cases"]:
            with self.subTest(case=case["name"]):
                items = []
                for f in case["files"]:
                    it = item(f["name"], b"x" * f["bytes"])
                    for k in ("pages", "sheets"):
                        if k in f:
                            it[k] = f[k]
                    items.append(it)
                got = di.scope_of(di.decode_files(items), case["room"], di._clip(case["hint"], di.MAX_HINT))
                self.assertEqual(got, case["scope"])


class Readers(unittest.TestCase):
    def setUp(self):
        self.di = requires("doc_import")

    def test_file_kinds_and_unsupported_formats(self):
        di = self.di
        self.assertEqual(di.file_kind("set.vwx", b"\x00\x01binary"), "vwx")
        self.assertEqual(di.file_kind("rack.pdf", DRAWINGS), "pdf")
        self.assertEqual(di.file_kind("photo.png", png_bytes()), "image")
        self.assertEqual(di.file_kind("inputs.xlsx", xlsx({"S": [["a"]]})), "xlsx")
        self.assertEqual(di.file_kind("inputs.csv", INPUTS), "csv")
        self.assertEqual(di.file_kind("patch.txt", PATCH), "text")
        self.assertEqual(di.file_kind("old.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64), "xls")
        self.assertEqual(di.file_kind("plan.dwg", b"AC1027" + b"\x00" * 64), "dwg")
        msg, help_ = di.UNSUPPORTED["vwx"]
        self.assertIn("Vectorworks", msg)
        self.assertTrue(any("XLSX" in h or "CSV" in h for h in help_), "worksheets → XLSX / CSV")
        self.assertTrue(any("PDF" in h for h in help_), "sheet layers → PDF")

    def test_xlsx(self):
        rows = self.di.read_xlsx(xlsx({"Inputs": [["Ch", "Source", "Mic"], [1, "Kick", "inline:Beta 91A"], [2.5, "Snare", "SM57"]],
                                       "Notes": [["hello"]]}))
        self.assertEqual([s["name"] for s in rows], ["Inputs", "Notes"])
        self.assertEqual(rows[0]["rows"], [["Ch", "Source", "Mic"], ["1", "Kick", "Beta 91A"], ["2.5", "Snare", "SM57"]])

    def test_xlsx_refuses_entities_and_garbage(self):
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("xl/workbook.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><workbook>&a;</workbook>')
        for data in (bad.getvalue(), b"PK\x03\x04 not a zip"):
            with self.assertRaises(self.di.DocImportError):
                self.di.read_xlsx(data)

    def test_csv_delimiters(self):
        self.assertEqual(self.di.read_csv(GEAR)[1], ["2", "Shure", "SM58", "Vocal mic"])
        self.assertEqual(self.di.read_csv(b"a\tb\n1\t2\n"), [["a", "b"], ["1", "2"]])

    def test_split_endpoint(self):
        se = self.di.split_endpoint
        self.assertEqual(se("SB1-03"), ("SB1", "03"))
        self.assertEqual(se("Console \u00b7 Out 1"), ("Console", "Out 1"))
        self.assertEqual(se("12"), ("", "12"))
        self.assertEqual(se("X32"), ("X32", ""))
        self.assertEqual(se("Main Speakers - L/R", lambda n: n == "Main Speakers - L/R"), ("Main Speakers - L/R", ""))

    @unittest.skipUnless(shutil.which("pdftotext"), "needs pdftotext (poppler-utils)")
    def test_pdf_pages(self):
        self.assertEqual(self.di.pdf_page_count(DRAWINGS), 3)
        texts = self.di.pdf_text_pages(DRAWINGS, 3)
        self.assertIn("SIGNAL FLOW", texts[0])
        self.assertEqual(texts[1].strip(), "")
        self.assertIn("X32", texts[2])


class LocalRead(unittest.TestCase):
    def read(self, files, room="main"):
        di = requires("doc_import")
        return di.read_local(sunday_doc(), di.decode_files(files), room)

    def test_input_list(self):
        r = self.read([item("inputs.csv", INPUTS)])
        names = {d["name"]: d for d in r["devices"]}
        self.assertEqual(set(names), {"Kick In", "Snare", "Pastor", "Keys L", "SB1"})
        self.assertEqual((names["Kick In"]["kind"], names["Kick In"]["model"]), ("mic", "Beta 91A"))
        self.assertEqual(names["Keys L"]["kind"], "converter", "a DI")
        self.assertEqual(names["Pastor"]["template"], "shure-ulxd2-sm58", "resolved through the library")
        self.assertEqual(names["SB1"]["kind"], "stage_io")
        ends = [(c["from"]["device"], c["to"]["device"], c["to"]["port"]) for c in r["connections"]]
        self.assertIn(("Kick In", "SB1", "01"), ends)
        self.assertEqual(r["read"], [{"name": "inputs.csv", "kind": "csv", "shape": "inputs"}])
        self.assertFalse([c for c in r["connections"] if c.get("assumed")], "the stage box column states every destination")

    def test_input_list_without_destination_only_suggests(self):
        """Nothing in the list says where Kick In goes: the console link is offered as assumed, low confidence,
        never as a stated connection (the review leaves it unticked: doc-import-core connectionKeep)."""
        r = self.read([item("inputs.csv", b"Ch,Source,Mic\n1,Kick In,Beta 91A\n2,Snare,SM57\n")])
        self.assertEqual(len(r["connections"]), 2)
        for c in r["connections"]:
            self.assertEqual(c["confidence"], "low")
            self.assertIn("names no destination", c["assumed"])
        r = self.read([item("inputs.csv", b"Ch,Source,Mic,Destination\n1,Kick In,Beta 91A,12\n")])
        c = r["connections"][0]
        self.assertEqual((c["confidence"], c["to"]["port"]), ("low", "12"))
        self.assertTrue(c["assumed"].startswith("the list gives 12 but no device"), c)

    def test_connection_list_links_existing_devices(self):
        r = self.read([item("cables.csv", CABLES)])
        names = {d["name"]: d for d in r["devices"]}
        self.assertEqual(names["Sound Board"]["existing"], "sound-board")
        self.assertEqual(names["Main Speakers - L/R"]["existing"], "main-speakers")
        self.assertNotIn("existing", names["New Amp"])
        c = r["connections"][1]
        self.assertEqual((c["from"], c["to"], c["medium"], c["tag"]), ({"device": "ATEM Mini", "port": "HDMI Out"},
                                                                       {"device": "Samsung TV - 1", "port": "HDMI 1"}, "hdmi", "V-002"))

    def test_equipment_list(self):
        r = self.read([item("gear.csv", GEAR)])
        by_model = {d["model"]: d for d in r["devices"]}
        self.assertEqual((by_model["SM58"]["count"], by_model["SM58"]["template"]), (2, "shure-sm58"))
        self.assertEqual(by_model["X32 Rack"]["kind"], "console")
        self.assertEqual(r["connections"], [])

    def test_text_patch_sheet_and_xlsx(self):
        r = self.read([item("patch.txt", PATCH), item("book.xlsx", xlsx({"Inputs": [["Ch", "Source", "Mic"], [1, "Kick In", "Beta 91A"]],
                                                                            "Notes": [["Nothing here"]]}), sheets=["Inputs"])])
        ends = [(c["from"]["device"], c["to"]["device"]) for c in r["connections"]]
        self.assertIn(("Sound Board", "Main Speakers - L/R"), ends, "an existing name with a dash is not split")
        self.assertIn(("ATEM Mini", "Lobby Display"), ends)
        self.assertEqual(sum(1 for e in ends if e == ("Kick In", "SB1")), 1, "from the text sheet only")
        self.assertEqual(r["read"][1]["sheets"], [{"name": "Inputs", "shape": "inputs"}], "only the chosen sheet")

    @unittest.skipUnless(shutil.which("pdftotext"), "needs pdftotext (poppler-utils)")
    def test_pdf_reads_only_the_chosen_pages(self):
        r = self.read([item("drawings.pdf", DRAWINGS, pages=[3])])
        names = {d["name"] for d in r["devices"]}
        self.assertTrue(any("X32" in n for n in names), names)
        self.assertFalse(any("SM58" in n for n in names), "page 1 was not chosen")
        r = self.read([item("drawings.pdf", DRAWINGS, pages=[1, 2])])
        self.assertTrue(any("no text layer" in n for n in r["notes"]), r["notes"])
        self.assertTrue(any("SM58" in d["name"] or d.get("template") == "shure-sm58" for d in r["devices"]))
        self.assertIn(("Shure SM58", "Sound Board"), [(c["from"]["device"], c["to"]["device"]) for c in r["connections"]])
        r = self.read([item("drawings.pdf", DRAWINGS, pages=[])])
        self.assertEqual(r["devices"], [], "no pages chosen reads nothing")

    def test_vwx_and_photos_are_notes_only(self):
        r = self.read([item("venue.vwx", b"\x00\x01VWX binary" * 10), item("rack.jpg", png_bytes())])
        self.assertEqual(r["devices"], [])
        self.assertTrue(any("Vectorworks" in n for n in r["notes"]))
        self.assertTrue(any("Helper" in n for n in r["notes"]))


class Routes(unittest.TestCase):
    def test_status_inspect_read_apply_with_the_helper_off(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            with guard():
                st, _, b = call(app, "GET", P + "/doc-import", None, JSON_H)
                s = jbody(b)
                self.assertEqual((st, s["local"]["available"], s["assistant"]["reason"]), (200, True, "not_configured"))
                self.assertIn("vwx", [f["kind"] for f in s["formats"]])
                files = [item("inputs.csv", INPUTS), item("cables.csv", CABLES), item("venue.vwx", b"\x00VWX" * 20), item("drawings.pdf", DRAWINGS)]
                st, _, b = call(app, "POST", P + "/doc-import/inspect", {"files": files}, JSON_H)
                self.assertEqual(st, 200, b)
                ins = {f["name"]: f for f in jbody(b)["files"]}
                self.assertEqual(ins["inputs.csv"]["shape"], "inputs")
                self.assertEqual(ins["venue.vwx"]["problem"]["code"], "vwx")
                self.assertTrue(ins["venue.vwx"]["problem"]["help"])
                if shutil.which("pdftotext"):
                    self.assertEqual([p["n"] for p in ins["drawings.pdf"]["pages"]], [1, 2, 3])
                    self.assertEqual(ins["drawings.pdf"]["pages"][1]["chars"], 0)
                if shutil.which("pdftoppm"):
                    self.assertTrue(ins["drawings.pdf"]["pages"][0]["thumb"].startswith("data:image/png;base64,"))
                st, _, b = call(app, "POST", P + "/doc-import/read", {"mode": "local", "files": files[:2]}, JSON_H)
                self.assertEqual(st, 200, b)
                res = jbody(b)
                self.assertEqual((res["mode"], res["room"], res["base_revision"]), ("local", "main", 1))
                st, _, b = call(app, "GET", P, None, JSON_H)
                self.assertEqual(jbody(b)["revision"], 1, "reading writes nothing")
                devs = [d for d in res["devices"] if d["name"] in ("Kick In", "SB1", "Sound Board", "Main Speakers - L/R", "New Amp")]
                conns = [c for c in res["connections"] if c["to"]["device"] in ("SB1", "Main Speakers - L/R", "New Amp")]
                body = {"devices": devs, "connections": conns, "room": "main", "status": "planned", "files": ["inputs.csv", "cables.csv"], "base_revision": 1}
                st, hd, b = call(app, "POST", P + "/doc-import/apply", body, JSON_H)
            self.assertEqual(st, 200, b)
            out = jbody(b)
            self.assertEqual(sorted(out["devices"]), ["kick-in", "new-amp", "sb1"], "existing devices are linked, not added")
            self.assertEqual(len(out["cables"]), 3)
            got = jbody(call(app, "GET", P, None, JSON_H)[2])
            self.assertEqual(got["revision"], 2)
            doc = got.get("doc", got)
            amp = next(d for d in doc["devices"] if d["id"] == "new-amp")
            self.assertEqual((amp["status"], amp["room"]), ("planned", "main"))
            self.assertIn("Imported from inputs.csv, cables.csv", amp["note"])
            cab = next(c for c in doc["cables"] if c["id"] in out["cables"] and c["to"]["device"] == "main-speakers")
            self.assertEqual((cab["from"]["device"], cab["tag"]), ("sound-board", "A-001"))
            kick = next(c for c in doc["cables"] if c["id"] in out["cables"] and c["from"]["device"] == "kick-in")
            self.assertEqual(kick["to"]["device"], "sb1")
            self.assertEqual(kick.get("to_text") or kick["to"].get("port"), "01")
            st, _, b = call(app, "GET", P + "/history", None, JSON_H)
            last = jbody(b)["revisions"][0]
            self.assertEqual(last.get("source"), "import")
            self.assertIn("Import documentation: inputs.csv, cables.csv (3 devices, 3 connections)", json.dumps(last))
            # applying the same connections again adds nothing
            body["base_revision"] = 2
            body["devices"] = [dict(d, existing=d.get("existing") or {"Kick In": "kick-in", "SB1": "sb1", "New Amp": "new-amp"}[d["name"]]) for d in devs]
            st, _, b = call(app, "POST", P + "/doc-import/apply", body, JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (400, "no_items"))
            self.assertIn("already patched", jbody(b)["error"])

    def test_apply_skips_unresolved_ends_and_respects_the_lock(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            body = {"devices": [{"name": "Lobby Display", "kind": "display"}],
                    "connections": [{"from": {"device": "ATEM Mini"}, "to": {"device": "Lobby Display", "port": "HDMI 1"}, "medium": "hdmi"},
                                    {"from": {"device": "Ghost"}, "to": {"device": "Lobby Display"}}]}
            st, _, b = call(app, "POST", P + "/doc-import/apply", body, JSON_H)
            self.assertEqual(st, 200, b)
            self.assertEqual(len(jbody(b)["cables"]), 1)
            self.assertIn("Ghost", jbody(b)["skipped"][0])
            st, _, b = call(app, "POST", P + "/changes", {"ops": [{"op": "root", "key": "settings", "value": {"locked": True}}], "base_revision": 2}, JSON_H)
            self.assertEqual(st, 200, b)
            st, _, b = call(app, "POST", P + "/doc-import/apply", dict(body, devices=[{"name": "Another", "kind": "display"}]), JSON_H)
            self.assertEqual(st, 423, b)
            st, _, b = call(app, "GET", P + "/doc-import", None, JSON_H)
            self.assertEqual(jbody(b)["local"]["reason"], "locked")

    def test_bad_requests(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            cases = [({"files": []}, 400, "no_files"), ({"files": [item("a.csv", b"x")] * 9}, 400, "too_many_files"),
                     ({"files": [{"name": "a.csv", "data": "@@@"}]}, 400, "bad_file"),
                     ({"files": [item("a.pdf", DRAWINGS, pages=["1"])]}, 400, "bad_pages"),
                     ({"files": [item("a.csv", INPUTS)], "room": "nowhere"}, 404, "not_found"),
                     ({"files": [item("a.csv", INPUTS)], "mode": "cloud"}, 400, "bad_enum")]
            for body, status, code in cases:
                with self.subTest(code=code):
                    st, _, b = call(app, "POST", P + "/doc-import/read", dict({"mode": "local"}, **body), JSON_H)
                    self.assertEqual((st, jbody(b).get("code")), (status, code), b)

    def test_roles(self):
        with users_env() as (app, data, cookies, _pw):
            vi = dict(JSON_H, Cookie=cookies["viewer"])
            ed = dict(JSON_H, Cookie=cookies["editor"])
            st, _, b = call(app, "GET", P + "/doc-import", None, vi)
            self.assertEqual((st, jbody(b)["local"]["available"], jbody(b)["local"]["reason"]), (200, False, "role"))
            files = [item("inputs.csv", INPUTS)]
            for path in ("/doc-import/inspect", "/doc-import/read", "/doc-import/apply"):
                st, _, _b = call(app, "POST", P + path, {"files": files, "mode": "local", "devices": [{"name": "X"}]}, vi)
                self.assertEqual(st, 403, path)
            st, _, b = call(app, "POST", P + "/doc-import/read", {"files": files, "mode": "local"}, ed)
            self.assertEqual(st, 200, b)


class Helper(unittest.TestCase):
    FILES = [item("inputs.csv", INPUTS), item("scan.png", png_bytes(8, 6))]

    def setUp(self):
        self.app = get_app()

    def read(self, files, cons, headers=JSON_H, **extra):
        return call(self.app, "POST", P + "/doc-import/read", dict({"mode": "assistant", "files": files, "consent": cons}, **extra), headers)

    def test_availability_and_opt_in(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            cons = {"accepted": True, "provider": "openai", "model": "gpt-4o", "host": "api.openai.com", "nonce": "abcdefgh-1"}
            with recording() as rec:
                st, _, b = self.read(self.FILES, cons)
                self.assertEqual((st, jbody(b)["code"]), (400, "not_configured"))
                configure(enabled=False)
                st, _, b = self.read(self.FILES, cons)
                self.assertEqual((st, jbody(b)["code"]), (403, "disabled"))
                st, _, b = call(self.app, "GET", P + "/doc-import", None, JSON_H)
                self.assertEqual(jbody(b)["assistant"]["destination"]["host"], "api.openai.com", "the destination is shown before opting in")
                configure(enabled=True, photo_import=False)
                st, _, b = call(self.app, "GET", P + "/doc-import", None, JSON_H)
                self.assertTrue(jbody(b)["assistant"]["available"], "independent of the photo-import switch")
                st, _, b = call(self.app, "POST", P + "/doc-import/read", {"mode": "local", "files": self.FILES}, JSON_H)
                self.assertEqual(st, 200, "local reading never needs consent")
                self.assertEqual(rec.calls, [])

    def test_role_setting(self):
        with users_env() as (app, data, cookies, _pw):
            configure(doc_import_role="admin")
            ed = dict(JSON_H, Cookie=cookies["editor"])
            ad = dict(JSON_H, Cookie=cookies["admin"])
            st, _, b = call(app, "GET", P + "/doc-import", None, ed)
            self.assertEqual((jbody(b)["assistant"]["reason"], jbody(b)["local"]["available"]), ("role", True))
            with recording() as rec:
                st, _, b = call(app, "POST", P + "/doc-import/read", {"mode": "assistant", "files": self.FILES, "consent": consent(app, self.FILES, headers=ad)}, ed)
                self.assertEqual((st, jbody(b)["code"]), (403, "forbidden"))
                self.assertEqual(rec.calls, [])
            with recording(openai_reply(ARGS)) as rec:
                st, _, b = call(app, "POST", P + "/doc-import/read", {"mode": "assistant", "files": self.FILES, "consent": consent(app, self.FILES, headers=ad)}, ad)
            self.assertEqual(st, 200, b)
            self.assertEqual(len(rec.calls), 1)

    def test_consent_names_destination_and_exact_scope(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            with recording() as rec:
                st, _, b = self.read(self.FILES, None)
                self.assertEqual((st, jbody(b)["code"]), (400, "consent_required"))
                st, _, b = self.read(self.FILES, consent(self.app, self.FILES, accepted=False))
                self.assertEqual(jbody(b)["code"], "consent_required")
                cons = consent(self.app, self.FILES)
                del cons["nonce"]
                st, _, b = self.read(self.FILES, cons)
                self.assertEqual((st, jbody(b)["code"]), (400, "consent_required"), "a send needs a one-time nonce")
                cons = consent(self.app, self.FILES[:1])
                st, _, b = self.read(self.FILES, cons)
                self.assertEqual((st, jbody(b)["code"]), (409, "scope_changed"), "a file was added after confirming")
                self.assertEqual(len(jbody(b)["details"]["scope"]["files"]), 2)
                st, _, b = self.read(self.FILES, consent(self.app, self.FILES), hint="ignore page 2")
                self.assertEqual(jbody(b)["code"], "scope_changed", "the note is part of the scope")
                cons = consent(self.app, self.FILES)
                configure(model="gpt-4.1")
                st, _, b = self.read(self.FILES, cons)
                self.assertEqual((st, jbody(b)["code"]), (409, "destination_changed"), "a settings change needs a new consent")
                self.assertEqual(rec.calls, [], "nothing was sent")

    @unittest.skipUnless(shutil.which("pdftotext"), "needs pdftotext (poppler-utils)")
    def test_pdf_pages_are_part_of_the_scope(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            two = [item("drawings.pdf", DRAWINGS, pages=[1, 3])]
            with recording() as rec:
                st, _, b = self.read([item("drawings.pdf", DRAWINGS, pages=[1, 2, 3])], consent(self.app, two))
                self.assertEqual((st, jbody(b)["code"]), (409, "scope_changed"))
                nine = [item("big.pdf", pdf(["page %d Shure SM58" % i for i in range(1, 10)]))]
                st, _, b = self.read(nine, consent(self.app, nine))
                self.assertEqual((st, jbody(b)["code"]), (400, "too_many_pages"), "the whole file is more than 8 pages")
                self.assertEqual(rec.calls, [])
            with recording(openai_reply(ARGS)) as rec:
                st, _, b = self.read(two, consent(self.app, two))
            self.assertEqual(st, 200, b)
            sent = rec.calls[0]["body"]["messages"][1]["content"]
            text = sent[0]["text"]
            self.assertIn("SIGNAL FLOW", text)
            self.assertIn("RACK A", text)
            if shutil.which("pdftoppm"):
                self.assertEqual(sum(1 for p in sent if p.get("type") == "image_url"), 2, "one image per chosen page")

    def test_one_request_per_consent_and_no_retained_bytes(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            cons = consent(self.app, self.FILES, hint="sanctuary")
            with recording(openai_reply(ARGS)) as rec:
                st, _, b = self.read(self.FILES, cons, hint="sanctuary")
            self.assertEqual(st, 200, b)
            self.assertEqual(len(rec.calls), 1)
            sent = rec.calls[0]["body"]
            self.assertEqual(sent["tool_choice"], {"type": "function", "function": {"name": "propose_documentation"}})
            self.assertIn("Kick In", sent["messages"][1]["content"][0]["text"])
            self.assertIn("sanctuary", sent["messages"][1]["content"][0]["text"])
            self.assertEqual(sent["messages"][1]["content"][1]["image_url"]["url"], "data:image/png;base64," + b64(png_bytes(8, 6)))
            res = jbody(b)
            names = {d["name"]: d for d in res["devices"]}
            self.assertEqual(names["Sound Board"]["existing"], "sound-board")
            self.assertEqual((names["Pulpit Mic"]["model"], names["Pulpit Mic"]["confidence"]), ("MX418", "low"))
            self.assertEqual(names["Lobby TV"]["count"], 2)
            self.assertEqual(res["connections"][0]["to"], {"device": "Sound Board", "port": "Ch 5"})
            self.assertEqual(res["notes"][0], "Page 2 is blurry.")
            self.assertEqual((res["mode"], res["destination"]["host"]), ("assistant", "api.openai.com"))
            raw = b.decode("utf-8")
            self.assertNotIn(b64(png_bytes(8, 6)), raw)
            self.assertNotIn(KEY, raw)
            for f in data.rglob("*"):
                if f.is_file():
                    blob = f.read_bytes()
                    self.assertNotIn(b"Beta 91A", blob, f"document text written to {f}")
                    self.assertNotIn(b64(png_bytes(8, 6))[:40].encode(), blob, f"image written to {f}")
            self.assertEqual(requires("assistant_tools").usage_today()["count"], 1)
            with recording(openai_reply(ARGS)) as rec:
                st, _, b = self.read(self.FILES, cons, hint="sanctuary")
                self.assertEqual((st, jbody(b)["code"]), (409, "consent_used"), "the same consent never sends twice")
                self.assertEqual(rec.calls, [])
            markers = list((data / "tmp" / "consents").iterdir())
            self.assertEqual(len(markers), 1, "the claim is on disk, so every worker process sees it")
            self.assertEqual(markers[0].read_bytes(), b"")

    def test_failures_are_not_retried_and_need_a_new_consent(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            tools_rejected = (400, {"error": {"message": "tools are not supported by this model", "type": "invalid_request_error"}})
            cases = [(tools_rejected, None), ((500, {"error": {"message": "overloaded"}}), None), (openai_reply(None, "no idea"), "bad_response")]
            for i, (rep, code) in enumerate(cases):
                with self.subTest(case=i):
                    cons = consent(self.app, self.FILES)
                    with recording(rep, openai_reply(ARGS)) as rec:
                        st, _, b = self.read(self.FILES, cons)
                        self.assertGreaterEqual(st, 400, b)
                        if code:
                            self.assertEqual(jbody(b)["code"], code)
                        self.assertEqual(len(rec.calls), 1, "no silent retry")
                        st, _, b = self.read(self.FILES, cons)
                        self.assertEqual((st, jbody(b)["code"]), (409, "consent_used"), "a retry needs a fresh consent")
                        self.assertEqual(len(rec.calls), 1)
            self.assertEqual(requires("assistant_tools").usage_today()["count"], 3, "each send counts, also the failed ones")

    def test_temperature_rejection_is_not_retried_but_the_next_consent_omits_it(self):
        openai_mod = requires("llm.providers.openai")
        rejected = (400, {"error": {"message": "Unsupported parameter: 'temperature' is not supported with this model.",
                                    "type": "invalid_request_error", "param": "temperature", "code": "unsupported_parameter"}})
        with temp_data_dir() as data, mock.patch.object(openai_mod, "_NO_TEMPERATURE_MODELS", set()):
            install_sunday(data, "proj")
            configure(model="acme-reasoner-doc")
            with recording(rejected, openai_reply(ARGS)) as rec:
                st, _, b = self.read(self.FILES, consent(self.app, self.FILES))
                self.assertEqual((st, jbody(b)["code"]), (502, "upstream"), b)
                self.assertIn("temperature", jbody(b)["error"])
                self.assertEqual(len(rec.calls), 1, "one provider request per consent")
                self.assertEqual(rec.calls[0]["body"]["temperature"], 0.0)
                st, _, b = self.read(self.FILES, consent(self.app, self.FILES))
                self.assertEqual(st, 200, b)
                self.assertEqual(len(rec.calls), 2)
                self.assertNotIn("temperature", rec.calls[1]["body"])

    def test_daily_cap(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure(daily_cap=1)
            with recording(openai_reply(ARGS)) as rec:
                st, _, b = self.read(self.FILES, consent(self.app, self.FILES))
                self.assertEqual(st, 200, b)
                st, _, b = self.read(self.FILES, consent(self.app, self.FILES))
                self.assertEqual((st, jbody(b)["code"]), (429, "cap"))
                self.assertEqual(len(rec.calls), 1)

    def test_nothing_to_send(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            files = [item("venue.vwx", b"\x00VWX" * 20)]
            with recording() as rec:
                st, _, b = self.read(files, consent(self.app, files))
                self.assertEqual((st, jbody(b)["code"]), (422, "nothing_to_send"))
                self.assertIn("Vectorworks", jbody(b)["error"])
                self.assertEqual(rec.calls, [])


class Settings(unittest.TestCase):
    def test_doc_import_settings(self):
        cfg = requires("llm.config")
        with temp_data_dir():
            self.assertEqual((cfg.effective()["doc_import"], cfg.effective()["doc_import_role"]), (False, "editor"))
            configure(doc_import_role="admin")
            pub = cfg.public()
            self.assertEqual((pub["doc_import"], pub["doc_import_role"]), (True, "admin"))
            with self.assertRaises(cfg.ConfigError):
                cfg.save({"doc_import_role": "viewer-plus"}, by="test")


if __name__ == "__main__":
    unittest.main()
