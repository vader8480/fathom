"""Look up a new model with the language model, in the real app (FR-LIB-11, SPEC §6.13.13).

The real server and UI run end to end; only the provider's HTTP call is replaced (``fathom.llm.http.post_json``
serves recorded-shape replies from ``test_model_lookup``), so no provider is contacted.

Covered: without a language model the wizard says so and cannot go on; on a phone, Shelf › Add item ›
Look up with AI carries the typed names, shows the destination before anything is sent, sends one request
on Next, shows the answer under "AI-suggested, verify", lets every field be edited (category specs, a port
group removed), saves the model marked AI-suggested and fills the shelf form with the template, category
and specs; the catalog picker's "Look it up with AI" entry, where a model the library already has is
offered without a request; the picker marks AI-suggested models. Skips without Chrome.
"""
from __future__ import annotations

import json
import urllib.request
from unittest import mock

try:
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests._ui import UiCase

from fathom.llm import config, http
from test_model_lookup import KEY, Q225, Recorder, openai_reply

SHELF = "#/campus-demo/main/shelf"
WZ = "[data-wizard=model-lookup]"


def _api(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"X-Fathom": "1", "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode() or "{}")


def _set(pg, sel: str, value: str, event: str = "input") -> None:
    pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event(%s, {bubbles: true})); })(document.querySelector(%s))"
          % (json.dumps(value), json.dumps(event), json.dumps(sel)))


def _text(pg, sel: str) -> str:
    return pg.js("(document.querySelector(%s) || {}).textContent || ''" % json.dumps(sel))


class _Base(UiCase):
    def open_add_item(self, size: str):
        cm = self.open(SHELF, size)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)
        pg.click("#shf-add")
        pg.wait_for("!!document.getElementById('shf-f-name')")
        return pg


class NotConfigured(_Base):
    def test_says_no_language_model_and_stops(self):
        pg = self.open_add_item("m")
        pg.click("#shf-f-lookup")
        pg.wait_for("!!document.querySelector('%s .ml-unavailable')" % WZ, 20)
        self.assertEqual(pg.js("document.querySelector('.ml-unavailable').getAttribute('data-reason')"), "not_configured")
        msg = _text(pg, ".ml-unavailable")
        self.assertIn("No language model is set up", msg)
        self.assertIn("Settings \u203a Assistant", msg)
        self.assertIn("add the model by hand", msg)
        self.assertTrue(pg.js("document.querySelector('.wz-next').disabled"), "nothing to do without a language model")
        self.assertIsNone(pg.js("document.getElementById('ml-manufacturer')"))
        pg.shot("model-lookup-not-configured-m")
        pg.click(".wz-close")
        pg.wait_for("!!document.getElementById('shf-f-name')", 10)


class LookupFlow(_Base):
    @classmethod
    def setUpClass(cls) -> None:
        super(LookupFlow, cls).setUpClass()
        config.save({"provider": "openai", "model": "gpt-4o", "api_key": KEY}, by="test")
        cls.rec = Recorder()
        cls._patch = mock.patch.object(http, "post_json", cls.rec)
        cls._patch.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._patch.stop()
        super(LookupFlow, cls).tearDownClass()

    def setUp(self) -> None:
        self.rec.calls.clear()
        self.rec.replies.clear()

    def test_phone_shelf_lookup_check_edit_save(self):
        pg = self.open_add_item("m")
        _set(pg, "#shf-f-manufacturer", "DiGiCo")
        _set(pg, "#shf-f-model", "Quantum 225")
        pg.click("#shf-f-lookup")
        pg.wait_for("!!document.querySelector('%s .ml-dest')" % WZ, 20)
        self.assertEqual(pg.js("document.getElementById('ml-manufacturer').value"), "DiGiCo", "the typed names come along")
        self.assertEqual(pg.js("document.getElementById('ml-model').value"), "Quantum 225")
        dest = _text(pg, ".ml-dest")
        for part in ("Leaves your network", "OpenAI", "gpt-4o", "api.openai.com", "manufacturer, model and your note"):
            self.assertIn(part, dest)
        self.assertEqual(self.rec.calls, [], "nothing is sent before Next")
        self.assertEqual(pg.offscreen(WZ + " .wz-body", "x"), 0)
        pg.shot("model-lookup-ask-m")
        _set(pg, "#ml-note", "the surface")
        self.rec.replies.append(openai_reply(Q225))
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.ml-ok')", 20)
        self.assertEqual(len(self.rec.calls), 1)
        self.assertEqual(self.rec.calls[0]["body"]["messages"][-1]["content"], "Manufacturer: DiGiCo\nModel: Quantum 225\nNote from the user: the surface")
        self.assertIn("8\u00d7 Local Mic/Line In", _text(pg, ".ml-ok"))
        pg.click(".wz-back")
        pg.wait_for("document.querySelector('.wz').getAttribute('data-step') === 'ask'")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.ml-ok')")
        self.assertEqual(len(self.rec.calls), 1, "back and forward does not ask again")
        pg.click(".wz-next")
        pg.wait_for("document.querySelector('.wz').getAttribute('data-step') === 'check'")
        self.assertEqual(_text(pg, ".ml-ai .ml-ai-title"), "AI-suggested, verify")
        self.assertIn("OpenAI gpt-4o", _text(pg, ".ml-ai"))
        self.assertIn("Word Clock", _text(pg, ".ml-warnings"), "dropped or fixed values are listed")
        self.assertEqual(pg.js("document.getElementById('ml-f-category').value"), "av")
        self.assertEqual(pg.js("document.getElementById('ml-f-id').value"), "digico-quantum-225")
        self.assertEqual(pg.js("document.querySelectorAll('.ml-port').length"), 5)
        self.assertEqual(pg.js("document.getElementById('ml-spec-power_w').value"), "450")
        self.assertEqual(pg.offscreen(WZ + " .wz-body", "x"), 0, "no sideways scrolling on a phone")
        small = pg.js("Array.prototype.filter.call(document.querySelectorAll('%s input, %s select, %s button'), function (el) {"
                      " var r = el.getBoundingClientRect(); return r.width && r.height < 43 && el.type !== 'checkbox'; }).length" % (WZ, WZ, WZ))
        self.assertEqual(small, 0, "44 px targets on a touch screen")
        pg.shot("model-lookup-check-m")
        # edit: name, a spec, remove the word clock group, rack units
        _set(pg, "#ml-f-name", "Quantum 225 (FOH)")
        _set(pg, "#ml-spec-firmware", "2.0")
        pg.click(".ml-port[data-index='4'] .ml-port-del")
        pg.wait_for("document.querySelectorAll('.ml-port').length === 4")
        _set(pg, "#ml-f-ru", "1.5")
        pg.wait_for("document.querySelector('.wz-next').disabled")
        _set(pg, "#ml-f-ru", "")
        pg.wait_for("!document.querySelector('.wz-next').disabled")
        pg.click(".wz-next")
        pg.wait_for("document.querySelector('.wz').getAttribute('data-step') === 'review'")
        self.assertIn("AI-suggested, verify", _text(pg, ".ml-review"))
        self.assertIn("(digico-quantum-225)", _text(pg, ".ml-review"))
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.wz-result-text')", 20)
        self.assertIn("marked AI-suggested, verify", _text(pg, ".wz-result-text"))
        saved = _api(self.base, "GET", "/api/v2/library/digico-quantum-225")
        self.assertEqual(saved["name"], "Quantum 225 (FOH)")
        self.assertEqual(saved["specs"], {"firmware": "2.0", "power_w": 450})
        self.assertEqual(len(saved["ports"]), 4)
        self.assertEqual(saved["tags"][0], "ai-suggested")
        self.assertEqual((saved["ai_suggested"]["provider"], saved["ai_suggested"]["host"]), ("openai", "api.openai.com"))
        self.assertNotIn("image_front", saved)
        pg.click(".wz-next")
        pg.wait_for("!!document.getElementById('shf-f-name') && document.getElementById('shf-f-template').textContent === 'digico-quantum-225'", 20)
        self.assertEqual(pg.js("document.getElementById('shf-f-category').value"), "av")
        self.assertEqual(pg.js("document.getElementById('shf-f-name').value"), "DiGiCo Quantum 225")
        self.assertEqual(pg.js("document.getElementById('shf-spec-firmware').value"), "2.0")
        pg.shot("model-lookup-shelf-filled-m")
        pg.click(".app-dialog footer button.primary")
        pg.wait_for("Array.prototype.some.call(document.querySelectorAll('#shf-table .shf-name, .shf-card .shf-name'), function (b) {"
                    " return b.textContent === 'DiGiCo Quantum 225'; })", 20)
        item = [i for i in _api(self.base, "GET", "/api/v2/shelf")["items"] if i["name"] == "DiGiCo Quantum 225"][0]
        self.assertEqual((item["template"], item["category"]), ("digico-quantum-225", "av"))
        self.assertEqual(item["specs"].get("firmware"), "2.0")

    def test_picker_entry_existing_model_and_marker(self):
        pg = self.open_add_item("d")
        pg.click("#shf-f-pick")
        pg.wait_for("!!document.getElementById('pick-lookup')", 20)
        pg.js("(function () { var t = Array.prototype.filter.call(document.querySelectorAll('.pf-tab'), function (b) { return b.textContent === 'Library'; })[0];"
              " if (t) t.click(); })()")
        pg.wait_for("!!document.getElementById('pick-lookup').offsetParent")
        _set(pg, "input[aria-label='Search templates']", "dLive DM32 MixRack")
        pg.click("#pick-lookup")
        pg.wait_for("!document.getElementById('pick-lookup')")
        pg.wait_for("!!document.querySelector('%s .ml-dest')" % WZ, 30)
        self.assertEqual(pg.js("document.getElementById('ml-model').value"), "dLive DM32 MixRack", "the search text comes along")
        self.assertTrue(pg.js("document.querySelector('.wz-next').disabled"), "a manufacturer is needed")
        _set(pg, "#ml-manufacturer", "Allen & Heath")
        pg.click(".wz-next")
        pg.wait_for("!!document.querySelector('.ml-exists .ml-use')", 20)
        self.assertEqual(self.rec.calls, [], "no request when the library already has it")
        self.assertIn("Nothing was sent", _text(pg, ".ml-exists"))
        self.assertTrue(pg.js("document.querySelector('.wz-next').disabled"))
        pg.shot("model-lookup-exists-d")
        pg.click(".ml-use[data-template='allen-heath-dlive-dm32']")
        pg.wait_for("!!document.getElementById('shf-f-template') && document.getElementById('shf-f-template').textContent === 'allen-heath-dlive-dm32'", 20)
        self.assertIsNone(pg.js("document.querySelector('%s')" % WZ))
        # an AI-suggested model is marked in the picker
        _api(self.base, "POST", "/api/v2/library/lookup/save", {"id": "acme-ghost-9000", "manufacturer": "Acme", "model": "Ghost 9000", "kind": "other", "ports": [],
                                                                "ai_suggested": {"provider": "openai", "model": "gpt-4o"}})
        pg.click("#shf-f-pick")
        pg.wait_for("!!document.getElementById('pick-lookup')", 20)
        _set(pg, "input[aria-label='Search templates']", "ghost 9000")
        pg.wait_for("!!document.querySelector('li[data-pick=\"acme-ghost-9000\"] .pick-ai')", 20)
        self.assertIn("AI-suggested, verify", _text(pg, "li[data-pick=\"acme-ghost-9000\"] .pick-ai"))


if __name__ == "__main__":
    import unittest

    unittest.main()
