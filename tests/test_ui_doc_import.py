"""Imports › Import documentation in the real app (FR-IMP-14..18, SPEC §6.8.1).

The real server and UI run end to end; only the provider's HTTP call is replaced (``fathom.llm.http.post_json``), so no
provider is contacted. Files are fed to the file input from the page (DataTransfer), built by the tests.

Covered: the Helper's destination shows before any file is chosen; for a multi-page PDF the pages are picked and the
exact scope (every file and page, the note and the room) is listed next to a consent box naming the destination;
changing a page clears the consent; one request per consent (back and forward does not resend); a failed send is not
retried and "Confirm again" needs a fresh tick; select / rename / skip, apply in one revision, Undo; local reading with
the Helper off (no request) on a phone; Vectorworks files get the export path; Settings › Assistant saves the opt-in.
Skips without Chrome; the PDF cases skip without poppler-utils.
"""
from __future__ import annotations

import base64
import json
import shutil
import time
import unittest
import urllib.request
from unittest import mock

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

from fathom.llm import config, http
from test_doc_import import ARGS, INPUTS, openai_reply, pdf
from test_photo_import import KEY, Recorder

IMPORTS = "#/campus-demo/main/imports"
PROJECT = "/api/v2/projects/campus-demo"
WZ = "[data-wizard=doc-import]"
DRAWINGS = pdf(["SIGNAL FLOW\nShure SM58 -> Mixer", "LIGHTING - not needed", "RACK A\nBehringer X32 Rack"])
HAS_PDF = bool(shutil.which("pdftotext") and shutil.which("pdftoppm"))


def _api(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"X-Fathom": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode() or "{}")


def _set(pg, sel: str, value: str, event: str = "input") -> None:
    pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event(%s, {bubbles: true})); })(document.querySelector(%s))"
          % (json.dumps(value), json.dumps(event), json.dumps(sel)))


def add_files(pg, files) -> None:
    """``files``: [(name, bytes, mime)] → picked in ``#di-files``."""
    spec = [{"name": n, "b64": base64.b64encode(d).decode("ascii"), "type": t} for n, d, t in files]
    pg.js("""(function (spec) {
      var dt = new DataTransfer();
      spec.forEach(function (f) {
        var bin = atob(f.b64), arr = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
        dt.items.add(new File([arr], f.name, {type: f.type}));
      });
      var input = document.querySelector('#di-files'); input.files = dt.files; input.dispatchEvent(new Event('change', {bubbles: true}));
    })(%s)""" % json.dumps(spec))


class _Base(UiCase):
    @classmethod
    def setUpClass(cls) -> None:
        super(_Base, cls).setUpClass()
        config.save({"provider": "openai", "model": "gpt-4o", "api_key": KEY, "doc_import": True}, by="test")
        cls.rec = Recorder()
        cls._patch = mock.patch.object(http, "post_json", cls.rec)
        cls._patch.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._patch.stop()
        super(_Base, cls).tearDownClass()

    def setUp(self) -> None:
        self.rec.calls.clear()
        self.rec.replies.clear()

    def open_dialog(self, size: str = "d"):
        cm = self.open(IMPORTS, size)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.wait_for("!!document.querySelector('#imp-doc')", 20)
        pg.click("#imp-doc")
        pg.wait_for("!!document.querySelector('%s #di-files')" % WZ, 20)
        return pg

    def step(self, pg, key: str, timeout: float = 20) -> None:
        pg.wait_for("document.querySelector('.wz').getAttribute('data-step') === %s" % json.dumps(key), timeout)

    def next_disabled(self, pg) -> bool:
        return bool(pg.js("document.querySelector('.wz-next').disabled || document.querySelector('.wz-next').getAttribute('aria-disabled') === 'true'"))


class DocImportHelper(_Base):
    @unittest.skipUnless(HAS_PDF, "needs poppler-utils")
    def test_pages_scope_consent_once_review_apply_undo(self):
        rev0 = _api(self.base, "GET", PROJECT)["revision"]
        pg = self.open_dialog("d")
        dest = pg.js("document.querySelector('%s .di-dest').textContent" % WZ)
        for part in ("OpenAI", "api.openai.com", "gpt-4o", "over the internet"):
            self.assertIn(part, dest)
        pg.click("#di-mode-assistant")
        pg.wait_for("!!document.querySelector('#di-hint')")
        add_files(pg, [("inputs.csv", INPUTS, "text/csv"), ("drawings.pdf", DRAWINGS, "application/pdf")])
        pg.wait_for("document.querySelectorAll('.di-file').length === 2")
        _set(pg, "#di-hint", "Page 2 is lighting")
        pg.click(".wz-next")
        self.step(pg, "pages")
        pg.wait_for("document.querySelectorAll('.di-page').length === 3", 30)
        self.assertTrue(pg.js("document.querySelector('.di-page img').src.indexOf('data:image/png') === 0"), "page thumbnails")
        pg.click("input[name=di-page][value='2']")
        scope = pg.js("document.querySelector('#di-scope').textContent")
        for part in ("inputs.csv: whole file", "drawings.pdf: pages 1, 3 of 3 (text and page images)", "Page 2 is lighting", "Room: "):
            self.assertIn(part, scope)
        self.assertEqual(pg.js("document.querySelector('.di-consent label').textContent.trim()"),
                         "Send 2 files (as listed) to OpenAI (api.openai.com), model gpt-4o, once")
        self.assertTrue(self.next_disabled(pg), "Next waits for the consent box")
        pg.click("#di-consent")
        self.assertFalse(self.next_disabled(pg))
        pg.click("input[name=di-page][value='2']")
        self.assertFalse(pg.js("document.querySelector('#di-consent').checked"), "changing a page clears the consent")
        self.assertIn("pages 1\u20133 of 3", pg.js("document.querySelector('#di-scope').textContent"))
        self.assertTrue(self.next_disabled(pg))
        pg.click("input[name=di-page][value='2']")
        self.assertEqual(self.rec.calls, [], "nothing sent before consent")
        pg.shot("doc-import-scope-d")
        self.rec.replies.append(openai_reply(ARGS))
        pg.click("#di-consent")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.di-read-ok')", 30)
        self.assertEqual(len(self.rec.calls), 1)
        sent = self.rec.calls[0]["body"]["messages"][1]["content"]
        self.assertIn("SIGNAL FLOW", sent[0]["text"])
        self.assertNotIn("LIGHTING", sent[0]["text"], "page 2 was not chosen")
        self.assertEqual(sum(1 for p in sent if p.get("type") == "image_url"), 2)
        # back and forward again does not send a second time
        pg.click(".wz-back")
        self.step(pg, "pages")
        self.assertFalse(pg.js("document.querySelector('#di-consent').checked"), "a consent is used up by its send")
        self.assertTrue(pg.js("!!document.querySelector('.di-sent')"))
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.di-read-ok')")
        self.assertEqual(len(self.rec.calls), 1)
        pg.click(".wz-next")
        self.step(pg, "select")
        names = pg.js("Array.prototype.map.call(document.querySelectorAll('.di-dev input[name$=-name]'), function (i) { return i.value; })")
        self.assertEqual(names, ["Sound Board", "Pulpit Mic", "Lobby TV"])
        i_tv = names.index("Lobby TV")
        i_mic = names.index("Pulpit Mic")
        pg.click("[name=di-dev-%d]" % i_tv)
        _set(pg, "[name=di-dev-%d-name]" % i_mic, "Pulpit Lectern Mic")
        self.assertIn("Pulpit Lectern Mic", pg.js("document.querySelector('.di-conn .di-ends').textContent"), "renames follow into connections")
        self.assertIn("Adds 2 devices and 1 connection", pg.js("document.querySelector('.di-sel-sum').textContent"))
        pg.click(".wz-next")
        self.step(pg, "review")
        pg.shot("doc-import-review-d")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.wz-result-text')", 20)
        self.assertIn("Added 2 devices and 1 connection", pg.js("document.querySelector('.wz-result-text').textContent"))
        doc = _api(self.base, "GET", PROJECT)
        self.assertEqual(doc["revision"], rev0 + 1, "one revision")
        by = {d["name"]: d for d in doc["doc"]["devices"]}
        self.assertIn("Pulpit Lectern Mic", by)
        self.assertNotIn("Lobby TV", by)
        self.assertEqual(len(self.rec.calls), 1)
        pg.click(".di-undo", force=True)
        for _ in range(40):
            if "Pulpit Lectern Mic" not in {d["name"] for d in _api(self.base, "GET", PROJECT)["doc"]["devices"]}:
                break
            time.sleep(0.25)
        self.assertNotIn("Pulpit Lectern Mic", {d["name"] for d in _api(self.base, "GET", PROJECT)["doc"]["devices"]}, "Undo")
        self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_a_failed_send_is_not_retried_and_needs_a_new_consent(self):
        pg = self.open_dialog("d")
        pg.click("#di-mode-assistant")
        add_files(pg, [("inputs.csv", INPUTS, "text/csv")])
        pg.wait_for("document.querySelectorAll('.di-file').length === 1")
        pg.click(".wz-next")
        self.step(pg, "pages")
        pg.wait_for("!!document.querySelector('#di-consent')", 20)
        self.rec.replies.append((500, {"error": {"message": "overloaded"}}))
        pg.click("#di-consent")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.di-error[data-field=read]')", 30)
        self.assertIn("Nothing was retried", pg.js("document.querySelector('.di-error').textContent"))
        self.assertEqual(len(self.rec.calls), 1)
        pg.click("#di-retry")
        self.step(pg, "pages")
        self.assertIn("Confirm again", pg.js("document.querySelector('.di-notice').textContent"))
        self.assertFalse(pg.js("document.querySelector('#di-consent').checked"))
        self.assertTrue(self.next_disabled(pg))
        self.assertEqual(len(self.rec.calls), 1, "no request without a new tick")
        self.rec.replies.append(openai_reply(ARGS))
        pg.click("#di-consent")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.di-read-ok')", 30)
        self.assertEqual(len(self.rec.calls), 2, "exactly one request per consent")
        self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_vectorworks_gets_the_export_path(self):
        pg = self.open_dialog("d")
        self.assertIn("Vectorworks", pg.js("document.querySelector('.di-vwx-tip').textContent"))
        add_files(pg, [("Venue.vwx", b"\x00\x01VWX" * 50, "application/octet-stream")])
        pg.wait_for("document.querySelectorAll('.di-file').length === 1")
        pg.click(".wz-next")
        self.step(pg, "pages")
        pg.wait_for("!!document.querySelector('.di-problem')", 20)
        self.assertEqual(pg.js("document.querySelector('.di-problem').getAttribute('data-code')"), "vwx")
        help_ = pg.js("document.querySelector('.di-help').textContent")
        self.assertIn("Excel (.xlsx) or CSV", help_)
        self.assertIn("PDF", help_)
        self.assertTrue(self.next_disabled(pg) or pg.js("!!document.querySelector('.wz-foot-msg').textContent"))
        self.assertEqual(self.rec.calls, [])

    def test_settings_opt_in(self):
        cm = self.open("#/campus-demo/main/settings/assistant", "d")
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.wait_for("!!document.querySelector('#adm-llm-doc')", 20)
        self.assertTrue(pg.js("document.querySelector('#adm-llm-doc').checked"))
        try:
            pg.click("#adm-llm-doc")
            _set(pg, "#adm-llm-doc-role", "admin", "change")
            pg.click("[data-act=save]")
            pg.wait_for("document.querySelector('.adm-llm-saved').textContent === 'Saved'", 20)
            eff = config.effective()
            self.assertEqual((eff["doc_import"], eff["doc_import_role"]), (False, "admin"))
        finally:
            config.save({"doc_import": True, "doc_import_role": "editor"}, by="test")


class DocImportLocal(_Base):
    def test_local_reading_with_the_helper_off_on_a_phone(self):
        config.save({"doc_import": False}, by="test")
        try:
            existing = _api(self.base, "GET", PROJECT)["doc"]["devices"][0]["name"]
            rev0 = _api(self.base, "GET", PROJECT)["revision"]
            csv = ("From,To,To port,Medium\n%s,Lobby Display,HDMI 1,HDMI\n" % existing).encode()
            pg = self.open_dialog("m")
            self.assertFalse(pg.js("!!document.querySelector('.di-dest')"), "no destination when the Helper is off")
            self.assertTrue(pg.js("!!document.querySelector('#di-assistant-off')"))
            add_files(pg, [("cables.csv", csv, "text/csv")])
            pg.wait_for("document.querySelectorAll('.di-file').length === 1")
            pg.click(".wz-next")
            self.step(pg, "pages")
            pg.wait_for("!!document.querySelector('.di-card[data-kind=csv]')", 20)
            self.assertFalse(pg.js("!!document.querySelector('#di-consent')"), "local reading needs no consent")
            pg.click(".wz-next")
            pg.wait_for("!!document.querySelector('.di-read-ok')", 20)
            pg.click(".wz-next")
            self.step(pg, "select")
            self.assertTrue(pg.js("!!document.querySelector('.di-linked')"), "the existing device is linked")
            self.assertLessEqual(pg.page_hscroll(), 0)
            self.assertLessEqual(pg.js("document.querySelector('.wz-body').scrollWidth - document.querySelector('.wz-body').clientWidth"), 0)
            pg.shot("doc-import-select-m")
            pg.click(".wz-next")
            self.step(pg, "review")
            pg.click(".wz-next")
            pg.wait_for("!!document.querySelector('.wz-result-text')", 20)
            doc = _api(self.base, "GET", PROJECT)
            self.assertEqual(doc["revision"], rev0 + 1)
            self.assertIn("Lobby Display", {d["name"] for d in doc["doc"]["devices"]})
            self.assertEqual(self.rec.calls, [], "no provider request")
            self.assertEqual(pg.js("window.__fathomErrors"), [])
        finally:
            config.save({"doc_import": True}, by="test")

    def test_an_assumed_input_connection_starts_unticked(self):
        csv = b"Ch,Source,Mic\n1,Kick In,Beta 91A\n"
        for size in ("d", "m"):
            with self.subTest(size=size):
                pg = self.open_dialog(size)
                add_files(pg, [("inputs.csv", csv, "text/csv")])
                pg.wait_for("document.querySelectorAll('.di-file').length === 1")
                pg.click(".wz-next")
                self.step(pg, "pages")
                pg.wait_for("!!document.querySelector('.di-card[data-kind=csv]')", 20)
                pg.click(".wz-next")
                pg.wait_for("!!document.querySelector('.di-read-ok')", 20)
                pg.click(".wz-next")
                self.step(pg, "select")
                pg.wait_for("!!document.querySelector('.di-conn .di-tag.di-low')", 10)
                self.assertEqual(pg.js("document.querySelector('.di-conn .di-tag.di-low').textContent"), "assumed")
                self.assertIn("names no destination", pg.js("document.querySelector('.di-conn .di-tag.di-low').title"))
                self.assertFalse(pg.js("document.querySelector('.di-conn input[type=checkbox]').checked"), "not ticked until checked")
                self.assertLessEqual(pg.js("document.querySelector('.wz-body').scrollWidth - document.querySelector('.wz-body').clientWidth"), 0)
                pg.shot("doc-import-assumed-" + size)
                self.assertEqual(pg.js("window.__fathomErrors"), [])
