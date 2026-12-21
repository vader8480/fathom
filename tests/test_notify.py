"""Email notifications (SPEC FR-AIM-110..113, §4.26, §5.30): relay configuration, preferences by role,
the daily digest (once a day, marks mailed once, no financial values), damage mail, borrower reminders,
the outbox, the routes and the CLI. Mail goes to a tiny SMTP sink on localhost."""

from __future__ import annotations

import io
import json
import threading
import time
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta

from fathom import notify

try:
    from _helpers import basic, call, get_app, jbody, requires, temp_data_dir, temp_env
    from _smtp_sink import SmtpSink
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, jbody, requires, temp_data_dir, temp_env
    from tests._smtp_sink import SmtpSink

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def wait(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


class Notify(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self.users = requires("users")
        self.sink = SmtpSink()
        self.sink.__enter__()
        self.addCleanup(self.sink.__exit__, None, None, None)
        self._tmp = temp_data_dir(**self.sink.env(FATHOM_PUBLIC_URL="https://fathom.example.org/"))
        self.data = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        u = self.users
        u.add_user("ada", "ada-password-1", role="admin")
        u.add_user("mia", "mia-password-1", role="none", inventory_role="manager")
        u.add_user("tom", "tom-password-1", role="viewer", inventory_role="technician")
        u.add_user("val", "val-password-1", role="none", inventory_role="volunteer")
        u.add_user("ned", "ned-password-1", role="none", inventory_role="manager")
        for name in ("ada", "mia", "tom", "val"):
            u.set_email(name, name + "@example.org")
        self.h = {n: dict(JSON_H, **basic(n, n + "-password-1")) for n in ("ada", "mia", "tom", "val", "ned")}

    def req(self, method, path, body=None, user="ada"):
        st, h, raw = call(self.app, method, path, body, self.h[user])
        return st, h, (jbody(raw) if raw else None)

    def ok(self, method, path, body=None, user="ada", want=200):
        st, _, b = self.req(method, path, body, user)
        self.assertEqual(st, want, b)
        return b

    def item(self, **kw):
        return self.ok("POST", "/api/v2/shelf/items", dict({"category": "audio"}, **kw), want=201)

    def seed(self):
        """An overdue loan to a person with an email, a low stock item with a cost, a contract at 25 days."""
        sam = self.ok("POST", "/api/v2/shelf/people", {"name": "Sam Lee", "email": "sam@example.org"}, want=201)["person"]
        mic = self.item(name="Wireless mic", cost=899)
        self.ok("POST", "/api/v2/shelf/items/%s/checkout" % mic["id"], {"person": sam["id"], "due": day(-3)})
        self.ok("POST", "/api/v2/shelf/stock", {"sku": "AA", "description": "AA battery", "category": "battery",
                                               "reorder": {"point": 10, "qty": 48}, "last_unit_cost": 0.75}, want=201)
        ct = self.ok("POST", "/api/v2/shelf/contracts", {"kind": "support", "name": "Console support", "end": day(25), "cost": 1234}, want=201)
        return {"sam": sam, "mic": mic, "contract": ct}

    def by_to(self):
        return {m["to"][0]: m for m in self.sink.messages}

    # ------------------------------------------------------------------ configuration

    def test_config_and_email_off(self):
        c = notify.public_config()
        self.assertEqual((c["enabled"], c["host"], c["tls"], c["from"], c["auth"]), (True, "127.0.0.1", "none", "fathom@example.org", False))
        with temp_env(FATHOM_SMTP_HOST=None):
            self.assertFalse(notify.enabled())
            row = notify.send("test", ["a@example.org"], "x", "y")
            self.assertEqual((row["ok"], row["error"]), (False, "email is off (FATHOM_SMTP_HOST is not set)"))
            self.assertEqual(self.req("POST", "/api/v2/shelf/notify/test", {"to": "a@example.org"})[2]["code"], "email_off")
            self.assertEqual(self.req("POST", "/api/v2/shelf/notify/run", {})[2]["code"], "email_off")
            self.assertFalse(self.ok("GET", "/api/v2/shelf/notify/outbox")["config"]["enabled"])
            self.assertFalse(notify.start_scheduler())
        with temp_env(FATHOM_SMTP_TLS="ssl", FATHOM_SMTP_PORT=None, FATHOM_SMTP_FROM=None, FATHOM_SMTP_USER="relay@example.org"):
            c = notify.config()
            self.assertEqual((c["port"], c["tls"], c["from"]), (465, "ssl", "relay@example.org"))

    def test_test_email_auth_and_outbox_without_secrets(self):
        with temp_env(FATHOM_SMTP_USER="relay@example.org", FATHOM_SMTP_PASSWORD="hunter2-secret"):
            res = self.ok("POST", "/api/v2/shelf/notify/test", {})
            self.assertTrue(res["ok"], res)
            self.assertEqual(self.sink.logins, ["relay@example.org"])
            m = self.sink.messages[0]
            self.assertEqual((m["to"], m["subject"], m["msg"]["From"]), (["ada@example.org"], "Fathom test email", "fathom@example.org"))
            self.assertIn("https://fathom.example.org/assets#/me", m["body"])
            self.sink.refuse_auth = True
            res = self.ok("POST", "/api/v2/shelf/notify/test", {"to": "other@example.org"})
            self.assertEqual((res["ok"], res["error"]), (False, "authentication failed (535)"))
            out = self.ok("GET", "/api/v2/shelf/notify/outbox")
            self.assertEqual([(e["kind"], e["ok"]) for e in out["entries"]], [("test", False), ("test", True)])
            self.assertEqual(out["config"]["auth"], True)
            raw = (self.data / "inventory" / "outbox.jsonl").read_text() + json.dumps(out)
            self.assertNotIn("hunter2-secret", raw)
            self.assertNotIn("secret-echo", raw, "the relay's reply text is not logged")
        self.assertEqual(self.req("POST", "/api/v2/shelf/notify/test", {"to": "nope"})[2]["code"], "bad_value")
        self.assertEqual(self.req("POST", "/api/v2/shelf/notify/test", {}, "ned")[0], 403, "configure only")
        self.users.set_email("ada", None)
        self.assertEqual(self.req("POST", "/api/v2/shelf/notify/test", {})[2]["code"], "no_address")
        for path in ("/api/v2/shelf/notify/outbox",):
            self.assertEqual(self.req("GET", path, None, "mia")[0], 403)

    def test_unreachable_relay_is_logged(self):
        with temp_env(FATHOM_SMTP_PORT="1"):
            res = notify.send("test", ["a@example.org"], "s", "b")
        self.assertFalse(res["ok"])
        self.assertIn("ConnectionRefusedError", res["error"])

    # ------------------------------------------------------------------ preferences

    def test_preferences_follow_role_and_me_routes(self):
        me = self.ok("GET", "/api/v2/me/notify", None, "tom")
        self.assertEqual((me["account"], me["email_enabled"], me["email"]), (True, True, "tom@example.org"))
        self.assertEqual(me["notify"], {"overdue": False, "low_stock": True, "expiring": True, "damage": False})
        self.assertEqual(me["allowed"], {"overdue": False, "low_stock": True, "expiring": True, "damage": False})
        self.assertEqual(self.ok("GET", "/api/v2/me/notify", None, "val")["notify"],
                         {"overdue": False, "low_stock": False, "expiring": False, "damage": False})
        self.assertEqual(self.ok("GET", "/api/v2/me/notify", None, "mia")["notify"],
                         {"overdue": True, "low_stock": True, "expiring": True, "damage": True})
        me = self.ok("PATCH", "/api/v2/me/notify", {"email": "tom.t@example.org", "notify": {"low_stock": False, "damage": True}}, "tom")
        self.assertEqual((me["email"], me["notify"]["low_stock"], me["notify"]["damage"]), ("tom.t@example.org", False, False),
                         "a preference the role cannot use stays off")
        self.assertEqual(self.users.get_user("tom")["notify"], {"low_stock": False, "damage": True})
        self.assertEqual(self.req("PATCH", "/api/v2/me/notify", {"email": "not an address"}, "tom")[0], 400)
        self.assertEqual(self.req("PATCH", "/api/v2/me/notify", {"notify": {"weekly": True}}, "tom")[0], 400)
        self.assertEqual(self.req("PATCH", "/api/v2/me/notify", {"notify": {"overdue": "yes"}}, "tom")[0], 400)
        self.assertEqual(self.ok("PATCH", "/api/v2/me/notify", {"email": ""}, "tom")["email"], "")
        # Admin users PATCH gains email; the CLI sets it too.
        u = self.ok("PATCH", "/api/v2/users/ned", {"email": "ned@example.org"})["user"]
        self.assertEqual(u["email"], "ned@example.org")
        self.assertEqual(self.req("PATCH", "/api/v2/users/ned", {"email": "x"})[0], 400)
        self.assertEqual(self.req("PATCH", "/api/v2/users/ned", {"email": "x@example.org"}, "mia")[0], 403)
        cli = requires("cli")
        with redirect_stdout(io.StringIO()) as buf:
            cli.main(["user", "email", "ned", "none"])
            cli.main(["user", "list"])
        self.assertIn("ned email is now unset", buf.getvalue())
        self.assertIn("<ada@example.org>", buf.getvalue())
        self.assertNotIn("email", self.users.get_user("ned"))

    def test_no_account_without_users_json(self):
        with temp_data_dir(**self.sink.env()):
            st, _, me = call(self.app, "GET", "/api/v2/me/notify", None, JSON_H)
            self.assertEqual((st, jbody(me)["account"]), (200, False))
            st, _, b = call(self.app, "PATCH", "/api/v2/me/notify", {"email": "a@example.org"}, JSON_H)
            self.assertEqual((st, jbody(b)["code"]), (403, "no_account"))

    # ------------------------------------------------------------------ settings

    def test_settings_validation(self):
        s = self.ok("PATCH", "/api/v2/shelf/settings", {"notify": {"hour": 6, "borrower_reminders": True, "damage_to": "technicians"}})
        self.assertEqual(s["notify"], {"hour": 6, "borrower_reminders": True, "damage_to": "technicians"})
        self.assertEqual(self.ok("PATCH", "/api/v2/shelf/settings", {"notify": {"hour": 8}})["notify"]["damage_to"], "technicians")
        for bad in ({"notify": []}, {"notify": {"hour": 24}}, {"notify": {"hour": True}}, {"notify": {"damage_to": "everyone"}}):
            st, _, b = self.req("PATCH", "/api/v2/shelf/settings", bad)
            self.assertEqual(st, 400, bad)
        self.assertIn('"notify.hour"', (self.data / "inventory" / "events.jsonl").read_text())

    # ------------------------------------------------------------------ digest

    def test_digest_contents_per_recipient(self):
        s = self.seed()
        res = self.ok("POST", "/api/v2/shelf/notify/run", {})
        self.assertTrue(res["ran"])
        self.assertEqual((res["sent"], res["failed"]), (3, 0))
        got = self.by_to()
        self.assertEqual(sorted(got), ["ada@example.org", "mia@example.org", "tom@example.org"], "a volunteer gets no digest")
        ada = got["ada@example.org"]
        self.assertEqual(ada["subject"], "Fathom digest: 1 overdue, 1 low stock, 1 ending soon")
        for want in ("Overdue loans (1)", "Wireless mic: Sam Lee, due " + day(-3), "https://fathom.example.org/assets#/assets/" + s["mic"]["id"],
                     "AA AA battery: 0 each on hand", "Contract Console support: ends %s (25 days)" % day(25),
                     "https://fathom.example.org/assets#/contracts/" + s["contract"]["id"]):
            self.assertIn(want, ada["body"])
        tom = got["tom@example.org"]
        self.assertEqual(tom["subject"], "Fathom digest: 1 low stock, 1 ending soon")
        self.assertNotIn("Wireless mic", tom["body"], "overdue loans are for managers")
        for m in self.sink.messages:
            for money in ("899", "1234", "1,234", "0.75", "$"):
                self.assertNotIn(money, m["body"], "no financial values in email")
        self.assertNotIn("sam@example.org", got, "borrower reminders are off by default")

    def test_digest_once_a_day_and_marks_once(self):
        self.seed()
        today = datetime.now().replace(hour=6, minute=59)
        self.assertEqual(notify.run(at=today)["reason"], "not due", "before the hour (7)")
        res = notify.run(at=today.replace(hour=7, minute=0))
        self.assertTrue(res["ran"])
        n = len(self.sink.messages)
        self.assertEqual(n, 3)
        self.assertEqual(notify.run(at=today.replace(hour=9))["reason"], "not due", "at most one digest a day")
        self.assertEqual(len(self.sink.messages), n)
        state = json.loads((self.data / "inventory" / "notify.json").read_text())
        self.assertEqual(state["last_digest"], today.strftime("%Y-%m-%d"))
        self.assertEqual(len(state["sent"]), 1)
        self.assertTrue(next(iter(state["sent"])).endswith("@30@" + day(25)))
        res = notify.run(at=today.replace(hour=8) + timedelta(days=1))
        tom = [m for m in self.sink.messages[n:] if m["to"] == ["tom@example.org"]][0]
        self.assertNotIn("Console support", tom["body"], "a mark is mailed once")
        self.assertIn("Low stock", tom["body"], "low stock repeats while it is low")

    def test_marks_30_60_90(self):
        self.assertEqual(notify.expiring(day(0), {}), [])
        for name, offset in (("A", 10), ("B", 45), ("C", 80), ("D", 120), ("E", -1)):
            self.ok("POST", "/api/v2/shelf/licenses", {"name": name, "expires": day(offset)}, want=201)
        rows = notify.expiring(day(0), {})
        self.assertEqual([(r["name"], r["mark"]) for r in rows], [("A", 30), ("B", 60), ("C", 90)])
        sent = {rows[0]["key"]: "x"}
        self.assertEqual([r["name"] for r in notify.expiring(day(0), sent)], ["B", "C"])

    def test_dry_run_and_cli(self):
        self.seed()
        res = self.ok("POST", "/api/v2/shelf/notify/run", {"dry_run": True})
        self.assertEqual(len(res["messages"]), 3)
        self.assertIn("body", res["messages"][0])
        self.assertEqual(self.sink.messages, [])
        self.assertFalse((self.data / "inventory" / "notify.json").exists(), "a dry run records nothing")
        cli = requires("cli")
        with redirect_stdout(io.StringIO()) as buf:
            cli.main(["inventory", "notify", "--dry-run"])
        self.assertIn("would send\tdigest\tada@example.org\tFathom digest", buf.getvalue())
        with redirect_stdout(io.StringIO()) as buf:
            cli.main(["inventory", "notify", "--force"])
        self.assertIn("ok: 3 sent, 0 failed", buf.getvalue())
        with redirect_stdout(io.StringIO()) as buf:
            cli.main(["inventory", "notify"])
        self.assertIn("nothing to do (not due)", buf.getvalue())
        self.assertEqual(self.req("POST", "/api/v2/shelf/notify/run", {}, "mia")[0], 403)

    def test_borrower_reminders(self):
        s = self.seed()
        self.ok("PATCH", "/api/v2/shelf/settings", {"notify": {"borrower_reminders": True}})
        val_person = self.ok("POST", "/api/v2/shelf/people", {"name": "Val", "username": "val"}, want=201)["person"]
        lamp = self.item(name="Lamp")
        self.ok("POST", "/api/v2/shelf/items/%s/checkout" % lamp["id"], {"person": val_person["id"], "due": day(-5)})
        cable = self.item(name="Cable")
        self.ok("POST", "/api/v2/shelf/items/%s/checkout" % cable["id"], {"to": "Walk-in", "due": day(-5)})
        self.ok("POST", "/api/v2/shelf/notify/run", {})
        got = self.by_to()
        self.assertEqual(got["sam@example.org"]["subject"], "Overdue: please return 1 item")
        self.assertIn("Wireless mic, due " + day(-3), got["sam@example.org"]["body"])
        self.assertEqual(got["val@example.org"]["subject"], "Overdue: please return 1 item", "a person linked to a login uses its email")
        self.assertNotIn("Cable", json.dumps([m["body"] for m in self.sink.messages if m["subject"].startswith("Overdue")]))
        n = len(self.sink.messages)
        self.ok("POST", "/api/v2/shelf/notify/run", {})
        self.assertFalse([m for m in self.sink.messages[n:] if m["subject"].startswith("Overdue")], "one reminder a day")
        del s

    # ------------------------------------------------------------------ damage

    def test_damage_mail_in_background(self):
        mic = self.item(name="Wireless\nmic", asset_tag="AV-00042")
        self.ok("POST", "/api/v2/shelf/items/%s/damage" % mic["id"], {"note": "Capsule cracked"}, "val")
        self.assertTrue(wait(lambda: self.sink.messages), "damage mail arrives")
        m = self.sink.messages[0]
        self.assertEqual(sorted(m["to"]), ["ada@example.org", "mia@example.org"], "managers and up by default")
        self.assertEqual(m["subject"], "Damage reported: AV-00042 Wireless mic")
        self.assertIn("val reported damage", m["body"])
        self.assertIn("Note: Capsule cracked", m["body"])
        self.users.set_notify("mia", {"damage": False})
        self.ok("PATCH", "/api/v2/shelf/settings", {"notify": {"damage_to": "technicians"}})
        self.assertEqual(sorted(notify.damage_recipients()), ["ada@example.org", "tom@example.org"])
        self.ok("PATCH", "/api/v2/shelf/settings", {"notify": {"damage_to": "none"}})
        self.assertEqual(notify.damage_recipients(), [])

    def test_damage_never_fails_the_request(self):
        mic = self.item(name="Mic")
        with temp_env(FATHOM_SMTP_PORT="1"):
            st, _, b = self.req("POST", "/api/v2/shelf/items/%s/damage" % mic["id"], {}, "val")
            self.assertEqual((st, b["condition"]), (200, "broken"))
            self.assertTrue(wait(lambda: notify.outbox()))
        row = notify.outbox()[0]
        self.assertEqual((row["kind"], row["ok"]), ("damage", False))

    # ------------------------------------------------------------------ scheduler

    def test_scheduler_and_cross_process_lock(self):
        ticks = []
        notify.stop_scheduler()
        self.addCleanup(notify.stop_scheduler)
        with temp_env(FATHOM_NOTIFY_SCHEDULER="1"):
            self.assertTrue(notify.start_scheduler(interval=0.01, tick=lambda: ticks.append(1)))
            self.assertFalse(notify.start_scheduler(interval=0.01, tick=lambda: ticks.append(1)), "one per process")
        self.assertTrue(wait(lambda: len(ticks) >= 2))
        held = threading.Event()
        release = threading.Event()

        def hold():
            with notify._file_lock(blocking=True):
                held.set()
                release.wait(5)

        t = threading.Thread(target=hold)
        t.start()
        held.wait(5)
        try:
            self.assertEqual(notify.run(at=datetime.now().replace(hour=23))["reason"], "another process is running the digest")
        finally:
            release.set()
            t.join()


if __name__ == "__main__":
    unittest.main()
