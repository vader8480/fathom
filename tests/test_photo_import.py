"""Inventory photo import (FR-INV-14..16, SPEC §5.10.2): image parts per wire format, opt-in and roles, consent,
graceful rejection, no image retention, review → apply with device.count, and the BOM end to end.

Providers are never contacted: ``fathom.llm.http.post_json`` is replaced by a recorder that serves the
recorded-shape replies in ``tests/fixtures/photo_import/replies.json``, and a socket guard fails any connection.
"""

from __future__ import annotations

import base64
import contextlib
import json
import secrets
import socket
import unittest
from unittest import mock

from _helpers import FIXTURES, call, get_app, install_sunday, jbody, jpg_bytes, png_bytes, requires, temp_data_dir
from test_security import users_env

REPLIES = json.loads((FIXTURES / "photo_import" / "replies.json").read_text(encoding="utf-8"))
CONTRACT = json.loads((FIXTURES / "photo_import_contract.json").read_text(encoding="utf-8"))
JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
KEY = "sk-test-PHOTO-0123456789"
P = "/api/v2/projects/proj"


def reply(name):
    """A fixture reply with the shared tool arguments filled in."""
    raw = json.dumps(REPLIES[name])
    args = REPLIES["arguments"]
    raw = raw.replace('"@ARGS_OBJECT@"', json.dumps(args)).replace("@ARGS@", json.dumps(json.dumps(args))[1:-1])
    out = json.loads(raw)
    return out["status"], out["response"]


def no_network(*a, **k):
    raise AssertionError("photo import opened a socket")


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
        self.calls.append({"url": url, "body": body, "headers": dict(headers), "timeout": timeout, "max_request": max_request})
        return self.replies.pop(0)


@contextlib.contextmanager
def recording(*replies):
    http = requires("llm.http")
    rec = Recorder(*replies)
    with guard(), mock.patch.object(http, "post_json", rec):
        yield rec


def b64(data):
    return base64.b64encode(data).decode("ascii")


def configure(provider="openai", model="gpt-4o", enabled=True, **extra):
    cfg = requires("llm.config")
    body = {"provider": provider, "model": model, "photo_import": enabled}
    if provider != "openai_compat":
        body["api_key"] = KEY
    body.update(extra)
    return cfg.save(body, by="test")


def consent_for(app, headers, project=P):
    st, _, b = call(app, "GET", project + "/inventory/photo-import", None, headers)
    assert st == 200, (st, b)
    d = jbody(b)["destination"]
    return {"accepted": True, "provider": d["provider"], "model": d["model"], "host": d["host"]}


class PlanContract(unittest.TestCase):
    def test_plan_units_matches_the_shared_fixture(self):
        pi = requires("photo_import")
        for case in CONTRACT["plan_units"]:
            with self.subTest(case=case["name"]):
                self.assertEqual(pi.plan_units(case["item"]), case["units"])


class Images(unittest.TestCase):
    def setUp(self):
        self.pi = requires("photo_import")

    def test_type_comes_from_the_bytes(self):
        out = self.pi.decode_images([{"data": b64(png_bytes())}, {"data": "data:image/png;base64," + b64(jpg_bytes())}])
        self.assertEqual([i.mime for i in out], ["image/png", "image/jpeg"])
        self.assertEqual(self.pi.sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 "), "image/webp")
        self.assertEqual(self.pi.sniff(b"GIF89a\x01\x00"), "image/gif")

    def test_rejections(self):
        E = self.pi.PhotoImportError
        cases = [([], 400, "no_images"), ([{"data": b64(png_bytes())}] * 5, 400, "too_many_images"), ([{"data": "@@not base64@@"}], 400, "bad_image"),
                 ([{"data": b64(b"%PDF-1.7 not an image")}], 415, "unsupported_format"), ([{"name": "x"}], 400, "bad_image"),
                 ([{"data": b64(b"\xff\xd8\xff" + b"0" * (4 * 1024 * 1024))}], 413, "too_large")]
        for items, status, code in cases:
            with self.subTest(code=code), self.assertRaises(E) as cm:
                self.pi.decode_images(items)
            self.assertEqual((cm.exception.status, cm.exception.code), (status, code))
        three_mb = b64(b"\xff\xd8\xff" + b"0" * (3 * 1024 * 1024 + 600 * 1024))
        with self.assertRaises(E) as cm:
            self.pi.decode_images([{"data": three_mb}] * 3)
        self.assertEqual(cm.exception.code, "too_large", "total over 10 MB")


class WireFormats(unittest.TestCase):
    """Each provider puts the image in its own content-part shape and raises the request cap."""

    def chat(self, provider_id, cfg, reply_name):
        base = requires("llm.base")
        providers = requires("llm.providers")
        p = providers.make(dict({"provider": provider_id, "model": "m-vision", "api_key": KEY}, **cfg))
        img = base.ImagePart("image/png", png_bytes())
        with recording(reply(reply_name)) as rec:
            out = p.chat([base.Message("system", "sys"), base.Message("user", "read this", images=[img])], [requires("photo_import").TOOL])
        self.assertEqual(out.tool_calls[0].name, "propose_inventory_items")
        self.assertEqual(rec.calls[0]["max_request"], base.MAX_IMAGE_REQUEST)
        return rec.calls[0]["body"], "data:image/png;base64," + b64(png_bytes())

    def test_chat_completions_family(self):
        for pid, cfg in (("openai", {}), ("xai", {}), ("openai_compat", {"base_url": "http://localhost:11434/v1"})):
            with self.subTest(provider=pid):
                body, url = self.chat(pid, cfg, "openai_chat")
                user = body["messages"][1]
                self.assertEqual(user["content"], [{"type": "text", "text": "read this"}, {"type": "image_url", "image_url": {"url": url}}])

    def test_openai_responses(self):
        body, url = self.chat("openai", {"api": "responses"}, "openai_responses")
        self.assertEqual(body["input"][0]["content"], [{"type": "input_text", "text": "read this"}, {"type": "input_image", "image_url": url}])

    def test_anthropic(self):
        body, _ = self.chat("anthropic", {}, "anthropic")
        self.assertEqual(body["messages"][0]["content"][0], {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64(png_bytes())}})
        self.assertEqual(body["messages"][0]["content"][1], {"type": "text", "text": "read this"})

    def test_text_only_messages_unchanged(self):
        base = requires("llm.base")
        p = requires("llm.providers").make({"provider": "openai", "model": "m", "api_key": KEY})
        with recording(reply("no_items_text")) as rec:
            p.chat([base.Message("user", "hi")])
        self.assertEqual(rec.calls[0]["body"]["messages"], [{"role": "user", "content": "hi"}])
        self.assertIsNone(rec.calls[0]["max_request"], "no images → default 4 MB cap")

    def test_catalog_reports_image_support(self):
        cat = {c["id"]: c for c in requires("llm.providers").catalog()}
        self.assertTrue(all(cat[k]["supports_images"] for k in ("openai", "anthropic", "xai", "openai_compat")))


class Availability(unittest.TestCase):
    def setUp(self):
        self.pi = requires("photo_import")
        self.doc = {"settings": {}}

    def test_reasons_in_order(self):
        with temp_data_dir():
            self.assertEqual(self.pi.status(self.doc, "admin")["reason"], "not_configured")
            configure(enabled=False)
            st = self.pi.status(self.doc, "admin")
            self.assertEqual(st["reason"], "disabled", "admin opt-in is off by default")
            self.assertFalse(requires("llm.config").DEFAULTS["photo_import"])
            configure()
            self.assertEqual(self.pi.status({"settings": {"assistant": {"llm": False}}}, "admin")["reason"], "project_off")
            self.assertEqual(self.pi.status(self.doc, "viewer")["reason"], "role")
            self.assertTrue(self.pi.status(self.doc, "editor")["available"])
            configure(photo_import_role="admin")
            self.assertEqual(self.pi.status(self.doc, "editor")["reason"], "role")
            self.assertIn("admins", self.pi.status(self.doc, "editor")["message"])
            self.assertTrue(self.pi.status(self.doc, "admin")["available"])
            self.assertEqual(self.pi.status({"settings": {"locked": True}}, "admin")["reason"], "locked")
            with mock.patch.object(requires("llm.providers.openai:OpenAIProvider"), "supports_images", False):
                self.assertEqual(self.pi.status(self.doc, "admin")["reason"], "images_unsupported")

    def test_destination_names_provider_model_and_host(self):
        with temp_data_dir():
            configure(model="gpt-4o-mini", vision_model="gpt-4o")
            d = self.pi.status(self.doc, "editor")["destination"]
            self.assertEqual((d["provider"], d["model"], d["host"], d["local"]), ("openai", "gpt-4o", "api.openai.com", False))
            configure("openai_compat", "llava", base_url="http://localhost:11434/v1", vision_model="")
            d = self.pi.status(self.doc, "editor")["destination"]
            self.assertEqual((d["provider"], d["model"], d["host"], d["local"]), ("openai_compat", "llava", "localhost:11434", True))
            self.assertNotIn(KEY, json.dumps(self.pi.status(self.doc, "editor")))
        for host, local in (("127.0.0.1", True), ("::1", True), ("10.6.9.239", True), ("nas.local", True), ("api.x.ai", False), ("8.8.8.8", False)):
            self.assertEqual(self.pi.is_local_host(host), local, host)

    def test_settings_validation(self):
        with temp_data_dir():
            cfg = requires("llm.config")
            with self.assertRaises(cfg.ConfigError) as cm:
                cfg.save({"photo_import_role": "viewer"})
            self.assertEqual(cm.exception.code, "bad_enum")
            out = cfg.save({"photo_import": True, "photo_import_role": "admin", "vision_model": " gpt-4o "})
            self.assertEqual((out["photo_import"], out["photo_import_role"], out["vision_model"]), (True, "admin", "gpt-4o"))


class Routes(unittest.TestCase):
    def body(self, consent, images=None, **extra):
        """Each call is a new send, so it carries a fresh one-time nonce unless the test pins one."""
        if isinstance(consent, dict) and consent.get("accepted") is True and "nonce" not in consent:
            consent = dict(consent, nonce=secrets.token_urlsafe(16))
        out = {"images": images if images is not None else [{"name": "receipt.jpg", "data": b64(png_bytes())}], "consent": consent}
        out.update(extra)
        return out

    def test_roles_and_admin_restriction(self):
        with users_env() as (app, data, cookies, _pw):
            configure(photo_import_role="admin")
            ed = dict(JSON_H, Cookie=cookies["editor"])
            vi = dict(JSON_H, Cookie=cookies["viewer"])
            ad = dict(JSON_H, Cookie=cookies["admin"])
            st, _, b = call(app, "GET", P + "/inventory/photo-import", None, vi)
            self.assertEqual((st, jbody(b)["reason"]), (200, "role"))
            consent = consent_for(app, ad)
            with recording() as rec:
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), vi)
                self.assertEqual(st, 403, "viewers never send photos")
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), ed)
                self.assertEqual((st, jbody(b)["code"]), (403, "forbidden"), "admin-only setting blocks editors")
                self.assertEqual(rec.calls, [], "nothing was sent")
            with recording(reply("openai_chat")) as rec:
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), ad)
            self.assertEqual(st, 200, b)
            self.assertEqual(len(rec.calls), 1)

    def test_consent_is_required_and_must_match(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            consent = consent_for(app, JSON_H)
            with recording() as rec:
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(None), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (400, "consent_required"))
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(dict(consent, accepted=False)), JSON_H)
                self.assertEqual(jbody(b)["code"], "consent_required")
                configure(model="gpt-4.1")  # admin switched models after the user confirmed
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (409, "destination_changed"))
                self.assertEqual(jbody(b)["details"]["destination"]["model"], "gpt-4.1")
                self.assertEqual(rec.calls, [])

    def test_disabled_unconfigured_and_locked(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            consent = {"accepted": True, "provider": "openai", "model": "gpt-4o", "host": "api.openai.com"}
            with recording() as rec:
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (400, "not_configured"))
                configure(enabled=False)
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (403, "disabled"))
                configure()
                st, _, b = call(app, "POST", P + "/changes", {"ops": [{"op": "root", "key": "settings", "value": {"locked": True}}], "base_revision": 1}, JSON_H)
                self.assertEqual(st, 200, b)
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (423, "locked"))
                self.assertEqual(rec.calls, [])

    def test_extract_returns_reviewable_proposals_and_keeps_no_image(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            consent = consent_for(app, JSON_H)
            img = png_bytes(9, 7)
            with recording(reply("openai_chat")) as rec:
                st, _, b = call(app, "POST", P + "/inventory/photo-import",
                                self.body(consent, [{"name": "inv.png", "data": b64(img)}], hint="for the youth room", room="main"), JSON_H)
            self.assertEqual(st, 200, b)
            res = jbody(b)
            sent = rec.calls[0]["body"]
            self.assertEqual(sent["messages"][1]["content"][1]["image_url"]["url"], "data:image/png;base64," + b64(img))
            self.assertIn("for the youth room", sent["messages"][1]["content"][0]["text"])
            self.assertEqual(sent["tool_choice"], {"type": "function", "function": {"name": "propose_inventory_items"}})
            self.assertEqual(sent["temperature"], 0.0)
            items = res["items"]
            self.assertEqual([i["name"] for i in items], ["Shure SM58 microphone", "Radial ProDI", "Behringer X32 Rack"], "the blank row is dropped")
            sm58, di, x32 = items
            self.assertEqual((sm58["quantity"], sm58["serials"], sm58["unit_cost"], sm58["currency"]), (6, ["SM58-0001", "SM58-0002"], 99.0, "USD"))
            self.assertEqual((sm58["vendor"], sm58["purchase_date"], sm58["po"]), ("Full Compass", "2026-11-30", "PO-7781"), "receipt header fills rows")
            self.assertEqual((di["unit_cost"], di["kind"]), (89.99, "other"))
            self.assertEqual((x32["asset_tags"], x32["condition"], x32["confidence"]), (["CCC-0420"], "new", "low"))
            self.assertEqual(res["note"], "Line 4 was unreadable.")
            self.assertEqual(res["room"], "main")
            self.assertEqual(res["destination"]["provider"], "openai")
            raw = b.decode("utf-8")
            self.assertNotIn(b64(img), raw, "the image is not echoed back")
            self.assertNotIn(KEY, raw)
            needle_b64, needle_raw = b64(img)[:40].encode(), img[16:48]
            for f in data.rglob("*"):
                if f.is_file():
                    blob = f.read_bytes()
                    self.assertNotIn(needle_b64, blob, f"image base64 written to {f}")
                    self.assertNotIn(needle_raw, blob, f"image bytes written to {f}")
            st, _, b = call(app, "GET", P, None, JSON_H)
            self.assertEqual(jbody(b)["revision"], 1, "reading photos writes nothing")
            self.assertEqual(requires("assistant_tools").usage_today()["count"], 1, "one request counted against the daily cap")

    def test_each_provider_round_trips(self):
        app = get_app()
        cases = (("anthropic", "claude-sonnet-4-5", {}, "anthropic"), ("openai", "gpt-4o", {"api": "responses"}, "openai_responses"),
                 ("xai", "grok-4", {}, "openai_chat"), ("openai_compat", "llava", {"base_url": "http://127.0.0.1:11434/v1"}, "openai_chat"))
        for pid, model, extra, rep in cases:
            with self.subTest(provider=pid), temp_data_dir() as data:
                install_sunday(data, "proj")
                configure(pid, model, **extra)
                with recording(reply(rep)) as rec:
                    st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent_for(app, JSON_H)), JSON_H)
                self.assertEqual(st, 200, b)
                self.assertEqual(len(jbody(b)["items"]), 3)
                self.assertEqual(len(rec.calls), 1)

    def test_temperature_rejection_is_not_retried_but_the_next_consent_omits_it(self):
        app = get_app()
        openai_mod = requires("llm.providers.openai")
        rejected = (400, {"error": {"message": "Unsupported parameter: 'temperature' is not supported with this model.",
                                    "type": "invalid_request_error", "param": "temperature", "code": "unsupported_parameter"}})
        for api, rep in (("chat", "openai_chat"), ("responses", "openai_responses")):
            with self.subTest(api=api), temp_data_dir() as data, mock.patch.object(openai_mod, "_NO_TEMPERATURE_MODELS", set()):
                install_sunday(data, "proj")
                configure("openai", "acme-reasoner-photo", api=api)
                with recording(rejected, reply(rep)) as rec:
                    st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent_for(app, JSON_H)), JSON_H)
                    self.assertEqual((st, jbody(b)["code"]), (502, "upstream"), b)
                    self.assertEqual(len(rec.calls), 1, "one provider request per confirmation")
                    self.assertEqual(rec.calls[0]["body"]["temperature"], 0.0)
                    st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent_for(app, JSON_H)), JSON_H)
                    self.assertEqual(st, 200, b)
                    self.assertNotIn("temperature", rec.calls[1]["body"])

    def test_graceful_rejections(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure("openai_compat", "llama3", base_url="http://localhost:11434/v1")
            consent = consent_for(app, JSON_H)
            with recording(reply("image_rejected")):
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (422, "images_unsupported"))
            self.assertIn("vision-capable", jbody(b)["error"])
            with recording(reply("tools_rejected"), reply("text_json")) as rec:
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (422, "tools_unsupported"))
                self.assertEqual(len(rec.calls), 1, "a tool refusal is reported, never re-sent without consent")
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(dict(consent, plain_text=True)), JSON_H)
            self.assertEqual(st, 200, b)
            self.assertEqual(len(rec.calls), 2, "the plain-text request is its own confirmed send")
            self.assertNotIn("tools", rec.calls[1]["body"])
            self.assertEqual(len(jbody(b)["items"]), 3, "JSON in a text reply is read")
            self.assertEqual(requires("assistant_tools").usage_today()["count"], 3, "every provider request counts against the cap")
            with recording(reply("no_items_text")):
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (502, "bad_response"))
            st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent, [{"data": b64(b"<svg/>")}]), JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (415, "unsupported_format"))

    def test_a_consent_sends_once_across_workers(self):
        """The shared single-use claim (fathom.llm.images.claim_consent): a reused nonce is refused before the
        provider is called and before the daily cap is touched; the claim is a file, so other workers see it."""
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure()
            consent = dict(consent_for(app, JSON_H), nonce="photo-once-1234")
            with recording(reply("openai_chat")) as rec:
                self.assertEqual(call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)[0], 200)
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (409, "consent_used"))
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(dict(consent, nonce="x")), JSON_H)
                self.assertEqual((st, jbody(b)["code"]), (400, "consent_required"), "a nonce must look like one")
            self.assertEqual(len(rec.calls), 1, "one provider request, no retry")
            self.assertEqual(len(list((data / "tmp" / "consents").iterdir())), 1)

    def test_daily_cap(self):
        app = get_app()
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            configure(daily_cap=1)
            consent = consent_for(app, JSON_H)
            with recording(reply("openai_chat")) as rec:
                self.assertEqual(call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)[0], 200)
                st, _, b = call(app, "POST", P + "/inventory/photo-import", self.body(consent), JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (429, "cap"))
            self.assertEqual(len(rec.calls), 1)


class Apply(unittest.TestCase):
    ITEMS = [
        {"name": "Shure SM58", "manufacturer": "Shure", "model": "SM58", "kind": "mic", "quantity": 6, "serials": ["SM58-0001", "SM58-0002"],
         "unit_cost": 99.0, "currency": "USD", "vendor": "Full Compass", "purchase_date": "2026-11-30", "po": "PO-7781"},
        {"name": "Radial ProDI", "manufacturer": "Radial", "model": "ProDI", "kind": "other", "quantity": 2, "unit_cost": 89.99, "currency": "USD"},
        {"name": "Behringer X32 Rack", "manufacturer": "Behringer", "model": "X32 Rack", "kind": "console", "quantity": 1,
         "serials": ["S1100123456"], "asset_tags": ["CCC-0420"], "unit_cost": 1599, "currency": "USD", "condition": "new"},
    ]

    def devices(self, app, ids):
        st, _, b = call(app, "GET", P, None, JSON_H)
        by = {d["id"]: d for d in jbody(b)["doc"]["devices"]}
        return [by[i] for i in ids]

    def test_quantities_and_the_bom_end_to_end(self):
        app = get_app()
        with temp_data_dir() as data, guard():
            install_sunday(data, "proj")
            st, _, b = call(app, "POST", P + "/inventory/photo-import/apply", {"items": self.ITEMS, "room": "main", "status": "spare"}, JSON_H)
            self.assertEqual(st, 200, b)
            res = jbody(b)
            self.assertEqual((res["applied"], res["units"]), (5, 9))
            devs = self.devices(app, res["devices"])
            sm1, sm2, sm_rest, di, x32 = devs
            self.assertEqual((sm1["name"], sm1["inventory"]["serial"]), ("Shure SM58 1", "SM58-0001"))
            self.assertEqual((sm2["name"], sm2["inventory"]["serial"]), ("Shure SM58 2", "SM58-0002"))
            self.assertNotIn("count", sm1, "count absent when 1 (v1 round trips)")
            self.assertEqual((sm_rest["name"], sm_rest["count"]), ("Shure SM58", 4), "identical remainder grouped with device.count")
            self.assertNotIn("serial", sm_rest["inventory"])
            self.assertEqual((di["count"], di["inventory"]["cost"]), (2, 89.99))
            self.assertNotIn("count", x32)
            self.assertEqual((x32["inventory"]["serial"], x32["inventory"]["asset_tag"], x32["inventory"]["condition"]), ("S1100123456", "CCC-0420", "new"))
            for d in devs:
                self.assertEqual((d["room"], d["status"], d["ports"]), ("main", "spare", []))
                self.assertTrue(d.get("short_code"), "short codes are assigned on save")
            self.assertEqual(sm1["inventory"]["vendor"], "Full Compass")
            st, _, b = call(app, "GET", P + "/history", None, JSON_H)
            top = jbody(b)["revisions"][0]
            self.assertEqual((top.get("source"), top.get("summary")), ("photo-import", "Photo import: 5 devices"), "one revision")
            st, _, b = call(app, "GET", P + "/schedules/bom?room=main", None, JSON_H)
            rows = {(r["manufacturer"], r["model"]): r for r in jbody(b)["rows"]}
            sm = rows[("Shure", "SM58")]
            self.assertEqual((sm["qty"], sm["spare"], sm["unit_cost"], sm["extended"]), (6, 6, 99.0, 594.0), "BOM counts 2 serialised + 1 ×4")
            self.assertEqual((rows[("Radial", "ProDI")]["qty"], rows[("Radial", "ProDI")]["extended"]), (2, 179.98))
            self.assertEqual((rows[("Behringer", "X32 Rack")]["qty"], rows[("Behringer", "X32 Rack")]["extended"]), (1, 1599.0))

    def test_ids_do_not_collide_and_validation(self):
        app = get_app()
        with temp_data_dir() as data, guard():
            install_sunday(data, "proj")
            one = [{"name": "Shure SM58", "quantity": 1}]
            ids = []
            for _ in range(2):
                st, _, b = call(app, "POST", P + "/inventory/photo-import/apply", {"items": one}, JSON_H)
                self.assertEqual(st, 200, b)
                ids += jbody(b)["devices"]
            self.assertEqual(ids, ["shure-sm58", "shure-sm58-2"])
            self.assertNotIn("room", self.devices(app, ids[:1])[0], "no room → shared inventory")
            for body, status, code in (({"items": []}, 400, "no_items"), ({"items": [{"name": " "}]}, 400, "missing_name"),
                                       ({"items": one, "status": "lost"}, 400, "bad_enum"), ({"items": one, "room": "nowhere"}, 404, "not_found"),
                                       ({"items": [{"name": "x", "quantity": 500}, {"name": "y", "quantity": 1, "serials": ["a"]}]}, 200, None),
                                       ({"items": [{"name": "x", "serials": [str(i) for i in range(300)]},
                                                   {"name": "y", "serials": [str(i) for i in range(300)]}]}, 400, "too_many")):
                with self.subTest(code=code):
                    st, _, b = call(app, "POST", P + "/inventory/photo-import/apply", body, JSON_H)
                    self.assertEqual(st, status, b)
                    if code:
                        self.assertEqual(jbody(b)["code"], code)

    def test_roles_and_lock(self):
        with users_env() as (app, data, cookies, _pw), guard():
            body = {"items": [{"name": "Shure SM58", "quantity": 2}]}
            st, _, _b = call(app, "POST", P + "/inventory/photo-import/apply", body, dict(JSON_H, Cookie=cookies["viewer"]))
            self.assertEqual(st, 403)
            ad = dict(JSON_H, Cookie=cookies["admin"])
            st, _, b = call(app, "GET", P, None, ad)
            rev = jbody(b)["revision"]
            st, _, b = call(app, "POST", P + "/changes", {"ops": [{"op": "root", "key": "settings", "value": {"locked": True}}], "base_revision": rev}, ad)
            self.assertEqual(st, 200, b)
            st, _, b = call(app, "POST", P + "/inventory/photo-import/apply", body, dict(JSON_H, Cookie=cookies["editor"]))
            self.assertEqual((st, jbody(b)["code"]), (423, "locked"))


if __name__ == "__main__":
    unittest.main()
