"""Inventory › From photos in the real app (FR-INV-14..16, SPEC §6.7.4).

The real server and UI run end to end; only the provider's HTTP call is replaced (``fathom.llm.http.post_json``
serves the recorded-shape replies of ``tests/fixtures/photo_import/replies.json``), so no provider is contacted,
nothing is charged and no real image is used: the test photo is drawn on a canvas in the page.

Covered: the entry is hidden until an admin opts in; the destination (provider, model, host) shows before any
photo is chosen and nothing is sent before the consent box is ticked; the photo is re-encoded as JPEG in the
browser; review and edit (serials, skip a row, rename) with the live "creates" line; apply → one revision,
device.count for identical units, separate devices for serials, the BOM quantity, Undo; a model that refuses
images explains itself; Settings › Assistant saves the opt-in; an editor under an admin-only setting gets the
reason instead of the dialog and a viewer sees no entry; phone layout. Skips without Chrome.
"""
from __future__ import annotations

import json
import time
import urllib.request
from unittest import mock

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

from fathom import users
from fathom.llm import config, http
from test_photo_import import KEY, Recorder, reply

CAMPUS = "#/campus-demo/main/inventory"
PROJECT = "/api/v2/projects/campus-demo"
WZ = "[data-wizard=photo-import]"

# Draws a synthetic "receipt" on a canvas and feeds it to the file input like a picked file.
ADD_PHOTO = """new Promise(function (resolve) {
  var c = document.createElement('canvas'); c.width = 2400; c.height = 1200;
  var g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, 2400, 1200); g.fillStyle = '#000'; g.font = '80px sans-serif';
  g.fillText('INVOICE  SM58 x6  99.00', 100, 300);
  c.toBlob(function (blob) {
    var dt = new DataTransfer(); dt.items.add(new File([blob], 'receipt.png', {type: 'image/png'}));
    var input = document.querySelector('#pi-files'); input.files = dt.files; input.dispatchEvent(new Event('change', {bubbles: true}));
    resolve(true);
  }, 'image/png');
})"""


def _api(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"X-Fathom": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode() or "{}")


def _set(pg, sel: str, value: str, event: str = "input") -> None:
    pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event(%s, {bubbles: true})); })(document.querySelector(%s))"
          % (json.dumps(value), json.dumps(event), json.dumps(sel)))


class _Base(UiCase):
    @classmethod
    def setUpClass(cls) -> None:
        super(_Base, cls).setUpClass()
        config.save({"provider": "openai", "model": "gpt-4o", "api_key": KEY, "photo_import": True}, by="test")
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

    def open_inventory(self, size: str = "d"):
        cm = self.open(CAMPUS, size)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.wait_for("!!document.querySelector('#inv-table tbody tr.dt-row')", 20)
        return pg

    def bom_qty(self, manufacturer: str, model: str) -> int:
        rows = _api(self.base, "GET", PROJECT + "/schedules/bom")["rows"]
        return sum(r["qty"] for r in rows if r.get("manufacturer") == manufacturer and r.get("model") == model)


class PhotoImportFlow(_Base):
    def test_consent_review_apply_bom_and_undo(self):
        before = self.bom_qty("Shure", "SM58")
        rev0 = _api(self.base, "GET", PROJECT)["revision"]
        pg = self.open_inventory("d")
        pg.wait_for("!document.querySelector('#inv-photo-import').hidden")
        self.assertIsNone(pg.js("document.querySelector('#inv-photo-import').getAttribute('aria-disabled')"))
        pg.click("#inv-photo-import")
        pg.wait_for("!!document.querySelector('%s .pi-dest')" % WZ)
        # the destination is on screen before anything is chosen or sent
        dest = pg.js("document.querySelector('.pi-dest').textContent")
        for part in ("OpenAI", "api.openai.com", "gpt-4o", "over the internet", "does not keep the photos"):
            self.assertIn(part, dest)
        self.assertEqual(pg.js("document.querySelector('.pi-dest').getAttribute('data-local')"), "false")
        self.assertTrue(pg.js("document.querySelector('.wz-next').disabled"))
        pg.js(ADD_PHOTO)
        pg.wait_for("document.querySelectorAll('.pi-thumb').length === 1")
        self.assertEqual(pg.js("document.querySelector('.pi-consent label').textContent.trim()"), "Send this photo to OpenAI (api.openai.com) in one request")
        self.assertTrue(pg.js("document.querySelector('.wz-next').disabled"), "Next waits for the consent box")
        self.assertEqual(self.rec.calls, [], "nothing sent before consent")
        pg.shot("photo-import-consent-d")
        self.rec.replies.append(reply("openai_chat"))
        pg.click("#pi-consent")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.pi-read-ok')", 20)
        self.assertIn("Found 3 items", pg.js("document.querySelector('.pi-read-ok').textContent"))
        self.assertEqual(len(self.rec.calls), 1)
        part = self.rec.calls[0]["body"]["messages"][1]["content"][1]["image_url"]["url"]
        self.assertTrue(part.startswith("data:image/jpeg;base64,"), "re-encoded as JPEG in the browser (no EXIF/GPS)")
        # back and forward again does not send a second time
        pg.click(".wz-back")
        pg.wait_for("document.querySelector('.wz').getAttribute('data-step') === 'photos'")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.pi-read-ok')")
        self.assertEqual(len(self.rec.calls), 1)
        # a changed note is a new request: the tick was used up, so Next waits for a fresh one
        pg.click(".wz-back")
        pg.wait_for("document.querySelector('.wz').getAttribute('data-step') === 'photos'")
        self.assertFalse(pg.js("document.querySelector('#pi-consent').checked"), "consent is single-use")
        _set(pg, "#pi-hint", "for the youth room")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.wz-err')")
        self.assertEqual(len(self.rec.calls), 1, "no re-send without a fresh tick")
        self.rec.replies.append(reply("openai_chat"))
        pg.click("#pi-consent")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.pi-read-ok')", 20)
        self.assertEqual(len(self.rec.calls), 2)
        pg.click(".wz-next")
        pg.wait_for("document.querySelectorAll('.pi-item').length === 3")
        plan = "document.querySelector('.pi-item[data-index=\"%d\"] .pi-plan').textContent"
        self.assertEqual(pg.js(plan % 0), "Creates 2 devices with their own serials or tags + 1 device \u00d74")
        self.assertTrue(pg.js("document.querySelector('.pi-item[data-index=\"2\"]').classList.contains('pi-low')"), "low confidence is flagged")
        # edit: a third serial on the SM58s, skip the DIs, rename the X32
        _set(pg, "[name=item-0-serials]", "SM58-0001\nSM58-0002\nSM58-0003")
        self.assertEqual(pg.js(plan % 0), "Creates 3 devices with their own serials or tags + 1 device \u00d73")
        pg.click("[name=item-1-keep]")
        self.assertEqual(pg.js(plan % 1), "Skipped")
        _set(pg, "[name=item-2-name]", "FOH X32 Rack")
        _set(pg, "#pi-status", "spare", "change")
        _set(pg, "[name=item-0-quantity]", "0")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.wz-err')")
        self.assertIn("whole number", pg.js("document.querySelector('.wz-err').textContent"))
        _set(pg, "[name=item-0-quantity]", "6")
        pg.click(".wz-next")
        pg.wait_for("document.querySelector('.wz').getAttribute('data-step') === 'review'")
        self.assertIn("Adds 5 devices (7 units)", pg.js("document.querySelector('.pi-review').textContent"))
        self.assertEqual(pg.js("document.querySelector('.wz-next').textContent"), "Add 5 devices")
        pg.shot("photo-import-review-d")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.wz-result-text')", 20)
        self.assertIn("Added 5 devices (7 units)", pg.js("document.querySelector('.wz-result-text').textContent"))
        doc = _api(self.base, "GET", PROJECT)
        self.assertEqual(doc["revision"], rev0 + 1, "one revision")
        by = {d["name"]: d for d in doc["doc"]["devices"]}
        self.assertEqual(by["Shure SM58 microphone"]["count"], 3)
        self.assertEqual(by["Shure SM58 microphone 3"]["inventory"]["serial"], "SM58-0003")
        self.assertNotIn("count", by["Shure SM58 microphone 1"])
        self.assertEqual((by["FOH X32 Rack"]["inventory"]["asset_tag"], by["FOH X32 Rack"]["status"]), ("CCC-0420", "spare"))
        self.assertNotIn("Radial ProDI", by)
        self.assertEqual(self.bom_qty("Shure", "SM58"), before + 6, "BOM counts 3 serialised + 1 ×3")
        pg.click(".pi-undo", force=True)
        for _ in range(40):
            if self.bom_qty("Shure", "SM58") == before:
                break
            time.sleep(0.25)
        self.assertEqual(self.bom_qty("Shure", "SM58"), before, "Undo removes the imported devices")
        pg.click(".wz-next")  # Close
        pg.wait_for("!document.querySelector('%s')" % WZ)
        self.assertFalse(pg.js("Array.prototype.some.call(document.querySelectorAll('#inv-table tbody tr.dt-row'), function (r) { return r.textContent.indexOf('FOH X32 Rack') >= 0; })"))
        self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_a_model_without_vision_explains_itself(self):
        pg = self.open_inventory("d")
        pg.wait_for("!document.querySelector('#inv-photo-import').hidden")
        pg.click("#inv-photo-import")
        pg.wait_for("!!document.querySelector('#pi-files')")
        pg.js(ADD_PHOTO)
        pg.wait_for("document.querySelectorAll('.pi-thumb').length === 1")
        self.rec.replies.append(reply("image_rejected"))
        pg.click("#pi-consent")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.pi-read-error')", 20)
        self.assertEqual(pg.js("document.querySelector('.pi-read-error').getAttribute('data-code')"), "images_unsupported")
        self.assertIn("vision-capable", pg.js("document.querySelector('.pi-read-error').textContent"))
        self.assertTrue(pg.js("document.querySelector('.wz-next').disabled"))
        self.assertEqual(len(self.rec.calls), 1)
        self.assertIn("Send again to OpenAI (api.openai.com)", pg.js("document.querySelector('#pi-retry').textContent"))
        self.rec.replies.append(reply("openai_chat"))
        pg.click("#pi-retry")
        pg.wait_for("!!document.querySelector('.pi-read-ok')", 20)
        self.assertEqual(len(self.rec.calls), 2)
        self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_phone_layout(self):
        pg = self.open_inventory("m")
        pg.wait_for("!document.querySelector('#inv-photo-import').hidden")
        pg.click("#inv-photo-import")
        pg.wait_for("!!document.querySelector('#pi-files')")
        pg.js(ADD_PHOTO)
        pg.wait_for("document.querySelectorAll('.pi-thumb').length === 1")
        self.rec.replies.append(reply("openai_chat"))
        pg.click("#pi-consent")
        self.assertGreaterEqual(pg.rect(".pi-consent label")["height"], 44)
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.pi-read-ok')", 20)
        pg.click(".wz-next")
        pg.wait_for("document.querySelectorAll('.pi-item').length === 3")
        self.assertLessEqual(pg.page_hscroll(), 0)
        self.assertLessEqual(pg.js("document.querySelector('.wz-body').scrollWidth - document.querySelector('.wz-body').clientWidth"), 0)
        pg.shot("photo-import-check-m")
        self.assertEqual(pg.js("window.__fathomErrors"), [])

    def test_settings_opt_in_and_hidden_when_off(self):
        cm = self.open("#/campus-demo/main/settings/assistant", "d")
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.wait_for("!!document.querySelector('#adm-llm-photo')", 20)
        self.assertTrue(pg.js("document.querySelector('#adm-llm-photo').checked"))
        pg.click("#adm-llm-photo")
        _set(pg, "#adm-llm-photo-role", "admin", "change")
        _set(pg, "#adm-llm-vision-model", "gpt-4o")
        pg.click("[data-act=save]")
        pg.wait_for("document.querySelector('.adm-llm-saved').textContent === 'Saved'", 20)
        eff = config.effective()
        self.assertEqual((eff["photo_import"], eff["photo_import_role"], eff["vision_model"]), (False, "admin", "gpt-4o"))
        try:
            pg2 = self.open_inventory("d")
            pg2.wait_for("!!document.querySelector('#inv-photo-import')")
            pg2.wait_for("document.querySelector('#inv-photo-import').getAttribute('data-reason') === 'disabled'")
            self.assertTrue(pg2.js("document.querySelector('#inv-photo-import').hidden"), "hidden until an admin opts in")
        finally:
            config.save({"photo_import": True, "photo_import_role": "editor", "vision_model": ""}, by="test")


class PhotoImportRoles(_Base):
    """Signed-in editor under an admin-only setting, and a viewer."""

    @classmethod
    def setUpClass(cls) -> None:
        super(PhotoImportRoles, cls).setUpClass()
        users.add_user("eddie", "eddie-password-1", role="editor")
        users.add_user("vera", "vera-password-1", role="viewer")
        config.save({"photo_import_role": "admin"}, by="test")

    def signed_in(self, username: str):
        cookie = users.make_session(users.get_user(username))
        cm = self.open("/login", "d", ready=False)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        pg.command("Network.enable")
        pg.command("Network.setCookie", {"name": "fathom_session", "value": cookie, "url": self.base + "/", "httpOnly": True, "sameSite": "Lax"})
        pg.goto("/" + CAMPUS)
        pg.wait_for("!!document.querySelector('#inv-table tbody tr.dt-row')", 20)
        return pg

    def test_editor_gets_the_reason_instead_of_the_dialog(self):
        pg = self.signed_in("eddie")
        pg.wait_for("document.querySelector('#inv-photo-import').getAttribute('data-reason') === 'role'")
        self.assertFalse(pg.js("document.querySelector('#inv-photo-import').hidden"))
        self.assertEqual(pg.js("document.querySelector('#inv-photo-import').getAttribute('aria-disabled')"), "true")
        pg.click("#inv-photo-import")
        pg.wait_for("Array.prototype.some.call(document.querySelectorAll('.app-toast'), function (t) { return t.textContent.indexOf('Only admins') >= 0; })")
        self.assertFalse(pg.js("!!document.querySelector('%s')" % WZ))
        self.assertEqual(self.rec.calls, [])

    def test_viewer_sees_no_entry(self):
        pg = self.signed_in("vera")
        pg.wait_for("document.querySelector('#inv-photo-import').getAttribute('data-reason') === 'role'")
        self.assertTrue(pg.js("document.querySelector('#inv-photo-import').hidden"))
