"""Look up a new equipment model with the language model (FR-LIB-11, SPEC §4.5.2, §5.10.4).

Providers are never contacted: ``fathom.llm.http.post_json`` is replaced by a recorder serving recorded-shape
OpenAI / Anthropic replies, and a socket guard fails any connection. Covered: availability and the
"no language model" message, roles, one request per lookup with only the typed strings, request fields that
cannot redirect the call (provider, base URL, key), validation of the untrusted reply against the template
schema, the existing-model short cut, tools refusal and plain-text retry, the daily cap, and saving with
``ai_suggested`` provenance. The id slug and form shape are shared with the JS core
(``tests/fixtures/model_lookup_contract.json``).
"""

from __future__ import annotations

import contextlib
import copy
import json
import socket
import unittest
from unittest import mock

from _helpers import FIXTURES, call, get_app, jbody, requires, temp_data_dir, temp_env
from test_security import users_env

CONTRACT = json.loads((FIXTURES / "model_lookup_contract.json").read_text(encoding="utf-8"))
JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
KEY = "sk-test-LOOKUP-0123456789"
LOOKUP = "/api/v2/library/lookup"

Q225 = {
    "recognised": True, "manufacturer": "DiGiCo", "model": "Quantum 225", "name": "Quantum 225 Surface", "kind": "console", "category": "av",
    "specs": {"firmware": "1.97", "power_w": "450 W"},
    "ports": [
        {"group": "Local Mic/Line In", "dir": "in", "medium": "analog", "connector": "XLR3F", "count": 8},
        {"group": "Local Line Out", "dir": "out", "medium": "analog", "connector": "XLR3M", "count": 8},
        {"group": "gigaACE", "dir": "io", "medium": "snake", "connector": "etherCON", "channels": 128},
        {"group": "Network", "dir": "bidirectional", "medium": "ethernet", "connector": "RJ45", "count": 2},
        {"group": "Word Clock", "dir": "out", "medium": "quantum-flux", "connector": "BNC"},
    ],
    "depth_mm": 730, "weight_kg": 62, "power_w": 450, "part_number": "X-Q225",
    "source_url": "https://www.digico.biz/consoles/quantum-225/", "image_front": "../../../etc/passwd", "notes": "Surface only.",
    "confidence": "medium",
}


def openai_reply(args):
    return 200, {"id": "chatcmpl-ml1", "model": "gpt-4o", "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
        "role": "assistant", "content": None, "tool_calls": [{"id": "call_ml1", "type": "function", "function": {
            "name": "propose_model", "arguments": json.dumps(args)}}]}}], "usage": {"prompt_tokens": 900, "completion_tokens": 300}}


def anthropic_reply(args):
    return 200, {"id": "msg_ml1", "type": "message", "role": "assistant", "stop_reason": "tool_use",
                 "content": [{"type": "tool_use", "id": "toolu_ml1", "name": "propose_model", "input": args}], "usage": {"input_tokens": 900, "output_tokens": 300}}


def text_reply(text):
    return 200, {"id": "chatcmpl-ml2", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}]}


def no_network(*a, **k):
    raise AssertionError("model lookup opened a socket")


@contextlib.contextmanager
def guard():
    with mock.patch("urllib.request.urlopen", no_network), mock.patch("socket.create_connection", no_network), \
            mock.patch.object(socket.socket, "connect", no_network):
        yield


class Recorder:
    """Stands in for ``http.post_json``: records each request and serves queued ``(status, body)`` replies."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, body, headers, timeout=None, max_request=None):
        self.calls.append({"url": url, "body": body, "headers": dict(headers), "timeout": timeout})
        return self.replies.pop(0)


@contextlib.contextmanager
def recording(*replies):
    http = requires("llm.http")
    rec = Recorder(*replies)
    with guard(), mock.patch.object(http, "post_json", rec):
        yield rec


def configure(provider="openai", model="gpt-4o", **extra):
    body = {"provider": provider, "model": model}
    if provider != "openai_compat":
        body["api_key"] = KEY
    body.update(extra)
    return requires("llm.config").save(body, by="test")


def post(app, path, body, headers=None):
    st, _, b = call(app, "POST", path, body, dict(JSON_H, **(headers or {})))
    return st, jbody(b)


class Contract(unittest.TestCase):
    def test_slugs_match_the_shared_fixture(self):
        ml = requires("model_lookup")
        for case in CONTRACT["slugs"]:
            with self.subTest(case=case):
                self.assertEqual(ml.template_id(case["manufacturer"], case["model"]), case["id"])
        self.assertEqual(ml.template_id("DiGiCo", "Quantum 225", {"digico-quantum-225"}), "digico-quantum-225-2")

    def test_contract_templates_validate_and_save(self):
        ml = requires("model_lookup")
        library = requires("library")
        with temp_data_dir():
            for case in CONTRACT["forms"]:
                with self.subTest(case=case["name"]):
                    self.assertEqual(library.validate_template(case["template"]), [])
                    t = ml.prepare_save(copy.deepcopy(case["template"]), by="eve")
                    self.assertEqual(t["ai_suggested"]["by"], "eve")
                    self.assertEqual(t["tags"][0], "ai-suggested")


class Normalize(unittest.TestCase):
    def setUp(self):
        self.ml = requires("model_lookup")

    def test_untrusted_reply_is_coerced_to_the_template_schema(self):
        t, warnings, recognised, conf = self.ml.normalize(copy.deepcopy(Q225), "DiGiCo", "Quantum 225", set())
        self.assertTrue(recognised)
        self.assertEqual(conf, "medium")
        self.assertEqual(requires("library").validate_template(t), [])
        self.assertEqual(t["id"], "digico-quantum-225")
        self.assertEqual((t["kind"], t["category"]), ("console", "av"))
        self.assertEqual(t["specs"], {"firmware": "1.97", "power_w": 450}, "units stripped from typed spec numbers")
        groups = {g["group"]: g for g in t["ports"]}
        self.assertEqual(groups["Local Mic/Line In"], {"group": "Local Mic/Line In", "dir": "in", "medium": "analog", "connector": "XLR3F", "count": 8})
        self.assertEqual(groups["gigaACE"]["channels"], 128)
        self.assertEqual((groups["Network"]["dir"], groups["Network"]["medium"]), ("io", "network"), "aliases mapped")
        self.assertEqual(groups["Word Clock"]["medium"], "other")
        self.assertTrue(any("Word Clock" in w for w in warnings), warnings)
        self.assertNotIn("image_front", t, "image paths from the model are never kept")
        self.assertEqual(t["source_url"], "https://www.digico.biz/consoles/quantum-225/")
        self.assertEqual(t["tags"], ["ai-suggested"])

    def test_bad_values_are_dropped_with_warnings(self):
        raw = {"recognised": True, "kind": "spaceship", "category": "boats", "specs": {"bogus": 1}, "ru": 99, "width": "quarter", "depth_mm": -5,
               "weight_kg": "a lot", "power_w": 1e9, "dmx_footprint": 0, "source_url": "file:///etc/passwd", "ports": [
                   {"group": "", "dir": "in", "medium": "analog"}, "not a dict", {"group": "A", "dir": "?", "medium": "analog", "count": 9999},
                   {"group": "a", "dir": "in", "medium": "analog"}] + [{"group": "G%d" % i, "dir": "in", "medium": "analog"} for i in range(50)]}
        t, warnings, _, _ = self.ml.normalize(raw, "Acme", "X1", set())
        self.assertEqual((t["kind"], t["category"]), ("other", "other"))
        for k in ("ru", "width", "depth_mm", "weight_kg", "power_w", "dmx_footprint", "source_url", "specs"):
            self.assertNotIn(k, t)
        self.assertEqual(len(t["ports"]), self.ml.MAX_GROUPS - 2, "two of the first 40 were unusable")
        self.assertEqual(t["ports"][0], {"group": "A", "dir": "io", "medium": "analog"}, "unclear direction → io, bad count → 1")
        self.assertEqual(t["ports"][1]["group"], "a 2", "duplicate group names are numbered")
        self.assertEqual(requires("library").validate_template(t), [])
        joined = " ".join(warnings)
        for part in ("Unknown kind", "bogus", "first 40 port groups", "without a name", "direction unclear", "count out of range", "source link"):
            self.assertIn(part, joined)

    def test_unrecognised_model_keeps_only_the_typed_names(self):
        t, warnings, recognised, conf = self.ml.normalize({"recognised": False, "kind": "console", "ports": [{"group": "X", "dir": "in", "medium": "analog"}]},
                                                          "Acme", "Ghost 9000", {"acme-ghost-9000"})
        self.assertFalse(recognised)
        self.assertEqual(conf, "low")
        self.assertEqual(t["ports"], [])
        self.assertEqual(t["kind"], "other")
        self.assertEqual(t["id"], "acme-ghost-9000-2", "a taken id gets a suffix")
        self.assertIn("did not recognise", warnings[0])


class Availability(unittest.TestCase):
    def test_not_configured_says_so_and_sends_nothing(self):
        app = get_app()
        with temp_data_dir(), temp_env(FATHOM_LLM_URL=None, FATHOM_LLM_MODEL=None, FATHOM_LLM_API_KEY=None, FATHOM_LLM_PROVIDER=None), guard():
            st, _, b = call(app, "GET", LOOKUP)
            self.assertEqual(st, 200)
            out = jbody(b)
            self.assertFalse(out["available"])
            self.assertEqual(out["reason"], "not_configured")
            self.assertIsNone(out["destination"])
            self.assertIn("No language model is set up", out["message"])
            self.assertIn("Settings \u203a Assistant", out["message"])
            self.assertTrue(any(c["id"] == "network" for c in out["categories"]))
            st, body = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
            self.assertEqual((st, body["code"]), (400, "not_configured"))
            self.assertIn("No language model is set up", body["error"])

    def test_destination_names_provider_model_and_host(self):
        app = get_app()
        with temp_data_dir():
            configure("anthropic", "claude-sonnet-4-5")
            out = jbody(call(app, "GET", LOOKUP)[2])
            self.assertTrue(out["available"])
            self.assertEqual(out["destination"], {"provider": "anthropic", "label": "Anthropic Claude", "model": "claude-sonnet-4-5", "host": "api.anthropic.com",
                                                  "local": False})
            self.assertEqual(out["sends"], ["manufacturer", "model", "note"])
            self.assertNotIn(KEY, json.dumps(out))
            configure("openai_compat", "llama3.1", base_url="http://localhost:11434/v1")
            self.assertTrue(jbody(call(app, "GET", LOOKUP)[2])["destination"]["local"])

    def test_roles(self):
        with users_env() as (app, data, cookies, _pw), guard():
            configure()
            for role, can in (("viewer", False), ("editor", True), ("admin", True)):
                with self.subTest(role=role):
                    out = jbody(call(app, "GET", LOOKUP, None, {"Cookie": cookies[role]})[2])
                    self.assertEqual(out["available"], can)
                    self.assertEqual(out["reason"], None if can else "role")
            st, body = post(app, LOOKUP, {"manufacturer": "A", "model": "B"}, {"Cookie": cookies["viewer"]})
            self.assertEqual(st, 403)
            st, body = post(app, LOOKUP + "/save", CONTRACT["forms"][0]["template"], {"Cookie": cookies["viewer"]})
            self.assertEqual(st, 403)
            with recording(openai_reply(Q225)) as rec:
                st, body = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"}, {"Cookie": cookies["editor"]})
            self.assertEqual(st, 200, body)
            self.assertEqual(len(rec.calls), 1)
            st, saved = post(app, LOOKUP + "/save", dict(body["draft"], ai_suggested=body["ai_suggested"]), {"Cookie": cookies["editor"]})
            self.assertEqual(st, 201, saved)
            self.assertEqual(saved["ai_suggested"]["by"], "eve")


class Lookup(unittest.TestCase):
    def test_one_request_with_only_the_typed_strings(self):
        app = get_app()
        with temp_data_dir():
            configure()
            with recording(openai_reply(Q225)) as rec:
                st, out = post(app, LOOKUP, {"manufacturer": " DiGiCo ", "model": "Quantum  225", "note": "the 2024 revision"})
            self.assertEqual(st, 200, out)
            self.assertEqual(len(rec.calls), 1, "exactly one provider request")
            c = rec.calls[0]
            self.assertEqual(c["url"], "https://api.openai.com/v1/chat/completions")
            self.assertEqual(c["body"]["tool_choice"], {"type": "function", "function": {"name": "propose_model"}})
            self.assertNotIn("temperature", c["body"], "no sampling parameters (reasoning models reject them)")
            self.assertNotIn("top_p", c["body"])
            user = c["body"]["messages"][-1]["content"]
            self.assertEqual(user, "Manufacturer: DiGiCo\nModel: Quantum 225\nNote from the user: the 2024 revision")
            self.assertEqual(out["draft"]["id"], "digico-quantum-225")
            self.assertEqual(out["draft"]["manufacturer"], "DiGiCo", "the typed names win")
            self.assertEqual(out["problems"], [])
            self.assertEqual(out["ai_suggested"]["provider"], "openai")
            self.assertEqual(out["ai_suggested"]["host"], "api.openai.com")
            self.assertEqual(out["destination"]["model"], "gpt-4o")
            self.assertNotIn(KEY, json.dumps(out))
            self.assertFalse(list((requires("project").data_root() / "library").glob("*.json")) if (requires("project").data_root() / "library").exists() else [],
                             "nothing is saved by a lookup")

    def test_request_fields_cannot_change_the_destination(self):
        """Only the configured provider, base URL and key are used; a body cannot redirect the call or the key (SSRF)."""
        app = get_app()
        with temp_data_dir():
            configure()
            with recording(openai_reply(Q225)) as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225", "base_url": "http://169.254.169.254/latest",
                                             "provider": "openai_compat", "api_key": "sk-attacker-0000000000", "model_name": "x", "url": "http://evil.test"})
            self.assertEqual(st, 200, out)
            self.assertEqual(rec.calls[0]["url"], "https://api.openai.com/v1/chat/completions")
            self.assertEqual(rec.calls[0]["headers"]["Authorization"], "Bearer " + KEY)

    def test_no_sampling_parameters_for_any_provider_or_api(self):
        """Reasoning models answer 400 "Unsupported parameter: 'temperature'"; the lookup never sets temperature or top_p."""
        app = get_app()
        responses_reply = (200, {"id": "resp_ml1", "status": "completed", "model": "gpt-5", "output": [
            {"type": "function_call", "call_id": "call_ml1", "name": "propose_model", "arguments": json.dumps(Q225)}], "usage": {"input_tokens": 1, "output_tokens": 1}})
        cases = (({"provider": "openai", "model": "gpt-5", "api": "responses"}, responses_reply, "https://api.openai.com/v1/responses"),
                 ({"provider": "openai", "model": "gpt-4.1", "api": "responses"}, responses_reply, "https://api.openai.com/v1/responses"),
                 ({"provider": "openai", "model": "o3", "api": "chat"}, openai_reply(Q225), "https://api.openai.com/v1/chat/completions"),
                 ({"provider": "anthropic", "model": "claude-sonnet-4-5"}, anthropic_reply(Q225), "https://api.anthropic.com/v1/messages"),
                 ({"provider": "openai_compat", "model": "llama3.1", "base_url": "http://localhost:11434/v1"}, openai_reply(Q225),
                  "http://localhost:11434/v1/chat/completions"))
        with temp_data_dir():
            for cfg, reply, url in cases:
                with self.subTest(cfg=cfg):
                    configure(**cfg)
                    with recording(reply) as rec:
                        st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
                    self.assertEqual(st, 200, out)
                    self.assertEqual(rec.calls[0]["url"], url)
                    self.assertNotIn("temperature", rec.calls[0]["body"])
                    self.assertNotIn("top_p", rec.calls[0]["body"])
                    self.assertEqual(out["draft"]["kind"], "console")

    def test_anthropic_and_text_replies(self):
        app = get_app()
        with temp_data_dir():
            configure("anthropic", "claude-sonnet-4-5")
            with recording(anthropic_reply(Q225)) as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
            self.assertEqual(st, 200, out)
            self.assertEqual(rec.calls[0]["url"], "https://api.anthropic.com/v1/messages")
            self.assertEqual(rec.calls[0]["body"]["tool_choice"], {"type": "tool", "name": "propose_model"})
            self.assertEqual(len(out["draft"]["ports"]), 5)
            configure()
            with recording(text_reply("Sure:\n```json\n" + json.dumps(Q225) + "\n```")):
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
            self.assertEqual(st, 200, out)
            self.assertEqual(out["draft"]["kind"], "console")
            with recording(text_reply("I have no idea.")):
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
            self.assertEqual((st, out["code"]), (502, "bad_response"))

    def test_existing_model_short_cut_and_force(self):
        app = get_app()
        with temp_data_dir():
            configure()
            with recording() as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "Allen & Heath", "model": "dLive DM32 MixRack"})
            self.assertEqual((st, out["code"]), (409, "exists_in_library"))
            self.assertEqual(rec.calls, [], "no request when the library already has it")
            self.assertEqual(out["details"]["matches"][0]["template"], "allen-heath-dlive-dm32")
            with recording(openai_reply(Q225)) as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "Allen & Heath", "model": "dLive DM32 MixRack", "force": True})
            self.assertEqual(st, 200, out)
            self.assertEqual(len(rec.calls), 1)
            self.assertNotEqual(out["draft"]["id"], "allen-heath-dlive-dm32", "a free id is proposed")

    def test_missing_names_tools_refusal_upstream_and_cap(self):
        app = get_app()
        with temp_data_dir():
            configure(daily_cap=3)
            with recording() as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "", "model": "Q225"})
            self.assertEqual((st, out["code"]), (400, "missing"))
            self.assertEqual(rec.calls, [])
            with recording((400, {"error": {"message": "registry.ollama.ai/library/llama2 does not support tools"}})) as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
            self.assertEqual((st, out["code"]), (422, "tools_unsupported"))
            self.assertEqual(len(rec.calls), 1, "never retried behind the user's back")
            with recording(text_reply(json.dumps(Q225))) as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225", "plain_text": True})
            self.assertEqual(st, 200, out)
            self.assertNotIn("tools", rec.calls[0]["body"])
            with recording((401, {"error": {"message": "Incorrect API key provided: " + KEY}})):
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
            self.assertEqual(st, 502)
            self.assertNotIn(KEY, json.dumps(out), "upstream errors are redacted")
            with recording() as rec:
                st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
            self.assertEqual((st, out["code"]), (429, "cap"))
            self.assertEqual(rec.calls, [])


class Save(unittest.TestCase):
    def lookup(self, app):
        with recording(openai_reply(Q225)):
            st, out = post(app, LOOKUP, {"manufacturer": "DiGiCo", "model": "Quantum 225"})
        self.assertEqual(st, 200, out)
        return dict(out["draft"], ai_suggested=out["ai_suggested"])

    def test_save_marks_the_model_and_lists_it(self):
        app = get_app()
        with temp_data_dir() as data:
            configure()
            draft = self.lookup(app)
            draft["tags"] = ["console"]
            draft["image_front"] = "digico/quantum-225.webp"
            draft["ai_suggested"]["host"] = "api.openai.com"
            draft["ai_suggested"]["by"] = "mallory"
            st, saved = post(app, LOOKUP + "/save", draft)
            self.assertEqual(st, 201, saved)
            self.assertEqual(saved["tags"], ["ai-suggested", "console"])
            self.assertEqual(saved["ai_suggested"]["provider"], "openai")
            self.assertNotEqual(saved["ai_suggested"].get("by"), "mallory", "the server stamps who saved it")
            self.assertNotIn("image_front", saved)
            stored = json.loads((data / "library" / "digico-quantum-225.json").read_text())
            self.assertEqual(stored["ai_suggested"], saved["ai_suggested"])
            self.assertEqual(stored["category"], "av")
            st, _, b = call(app, "GET", "/api/v2/library?q=Quantum%20225")
            hit = [t for t in jbody(b)["templates"] if t["id"] == "digico-quantum-225"][0]
            self.assertEqual(hit["source"], "custom")
            self.assertEqual(hit["category"], "av")
            self.assertEqual(hit["ai_suggested"]["provider"], "openai")
            st, _, b = call(app, "GET", "/api/v2/library/digico-quantum-225")
            self.assertEqual(jbody(b)["specs"], {"firmware": "1.97", "power_w": 450})
            st, again = post(app, LOOKUP + "/save", draft)
            self.assertEqual((st, again["code"]), (409, "exists"))
            self.assertEqual(again["details"]["suggested_id"], "digico-quantum-225-2")
            st, again = post(app, LOOKUP + "/save", dict(draft, id="allen-heath-dlive-dm32"))
            self.assertEqual((st, again["code"]), (409, "exists"), "a built-in id is never shadowed from here")

    def test_save_validation(self):
        app = get_app()
        with temp_data_dir():
            base = copy.deepcopy(CONTRACT["forms"][1]["template"])
            for patch, word in (({"id": "Bad Id"}, "id"), ({"kind": "spaceship"}, "kind"), ({"ru": 0}, "ru"), ({"category": "boats"}, "category"),
                                ({"specs": {"os": "linux"}}, "specs"), ({"source_url": "javascript:alert(1)"}, "source_url"),
                                ({"ports": [{"group": "A", "dir": "in", "medium": "telepathy"}]}, "medium")):
                with self.subTest(patch=patch):
                    st, out = post(app, LOOKUP + "/save", dict(base, **patch))
                    self.assertEqual((st, out["code"]), (422, "invalid"), out)
                    self.assertTrue(any(word in p for p in out["details"]["problems"]), out)
            st, out = post(app, LOOKUP + "/save", ["not", "an", "object"])
            self.assertEqual(st, 400)

    def test_plain_library_post_rejects_bad_provenance(self):
        app = get_app()
        with temp_data_dir():
            t = dict(CONTRACT["forms"][1]["template"], ai_suggested={"provider": {"nested": True}})
            st, _, b = call(app, "POST", "/api/v2/library", t, JSON_H)
            self.assertEqual(st, 422, b)


class OpenApi(unittest.TestCase):
    def test_routes_are_documented(self):
        app = get_app()
        st, _, b = call(app, "GET", "/api/openapi.json")
        paths = jbody(b)["paths"]
        self.assertIn("get", paths["/api/v2/library/lookup"])
        self.assertIn("post", paths["/api/v2/library/lookup"])
        self.assertIn("post", paths["/api/v2/library/lookup/save"])
        self.assertIn("ModelLookup", jbody(b)["components"]["schemas"])


if __name__ == "__main__":
    unittest.main()
