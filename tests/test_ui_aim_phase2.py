"""AIM: Phase 2 acceptance of the asset and inventory management requirements (SPEC §9.3, FR-AIM).

One test per Phase 2 acceptance criterion, against the real ``/assets`` and ``/login`` pages on a
``tests/_ui.py`` server with login on, the demo inventory (``fathom inventory seed --demo``), mail to a
localhost SMTP sink and OIDC against the local fake provider: ada is an admin, vic a volunteer whose login
is linked to a person record, nia an admin without MFA and pat@example.org an admin who signs in with the
provider.

1. The seeded kit with 4 handhelds and 6 × XLR 25 ft checks out in one action and all 4 mics show as out;
   the return checklist with one mic missing and 5 XLR back marks that mic Missing and takes 1 XLR from
   the store to refill the kit.
2. An audit of a room with 10 expected assets, 8 scanned plus 1 from another room, ends with 8 audited,
   1 moved here, 1 marked Missing and 1 shown as out.
3. A lamp change on a lamp fixture issues 1 HPL 575 from the store (the ledger line names the record) and
   resets the lamp hours to 0.
4. The seeded support contract and licence ending in 25 days show in the tiles' 30-day counts and in the
   next digest email; the volunteer's email has no costs.
5. The seeded booth rack shows its elevation; a 2U unit is not offered over an occupied U and the API
   refuses it.
6. An admin without MFA must enrol before reaching anything else; a second sign-in asks for the code.
7. An existing user signs in with the provider and is linked; an unknown user is refused.

Skips without Chrome; set ``FATHOM_CHROME=/usr/bin/google-chrome-stable``. With ``FATHOM_UI_SHOTS`` set it
writes ``aim2-<n>-<size>`` screenshots.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, timedelta

from fathom import mfa, oidc

try:
    import _fake_idp as fake
    from _smtp_sink import SmtpSink
    from _ui import UiCase
except ImportError:  # pragma: no cover
    from tests import _fake_idp as fake
    from tests._smtp_sink import SmtpSink
    from tests._ui import UiCase

PASSWORDS = {"ada": "ada-password-1", "vic": "vic-password-1", "nia": "nia-password-1", "pat@example.org": "pat-password-1"}


def _code(user: str, offset: int = 0) -> str:
    from fathom import users

    return mfa.code_at(users.mfa_record(user)["secret"], mfa.step_now() + offset)


class AimPhase2(UiCase):

    @classmethod
    def setUpClass(cls) -> None:
        super(AimPhase2, cls).setUpClass()
        from fathom import inventory_seed, people, users

        cls.sink = SmtpSink().__enter__()
        cls.idp = fake.FakeIdp().__enter__()
        env = dict(cls.sink.env(), **cls.idp.env())
        cls._env = {k: os.environ.get(k) for k in list(env) + ["FATHOM_MFA_REQUIRED"]}
        os.environ.update(env)
        oidc.clear_cache()
        users.add_user("ada", PASSWORDS["ada"], role="admin")
        users.add_user("vic", PASSWORDS["vic"], role="none", inventory_role="volunteer")
        users.add_user("nia", PASSWORDS["nia"], role="admin")
        users.add_user("pat@example.org", PASSWORDS["pat@example.org"], role="admin")
        users.set_email("ada", "ada@example.org")
        users.set_email("vic", "vic@example.org")
        cls.seeded = inventory_seed.seed_demo()
        cls.vic = people.create_person({"name": "Vic Volunteer", "username": "vic"}, "ada")

    @classmethod
    def tearDownClass(cls) -> None:
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls.idp.__exit__()
        cls.sink.__exit__(None, None, None)
        oidc.clear_cache()
        super(AimPhase2, cls).tearDownClass()

    @classmethod
    def api(cls, method: str, path: str, body=None, user: str = "ada"):
        token = base64.b64encode(("%s:%s" % (user, PASSWORDS[user])).encode()).decode()
        req = urllib.request.Request(cls.base + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                     headers={"Content-Type": "application/json", "X-Fathom": "1", "Accept": "application/json",
                                              "Authorization": "Basic " + token})
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read()
        return json.loads(data.decode()) if data else None

    def page(self, path: str, size: str = "d", user: str = "", ready: bool = True):
        from fathom import users

        cm = self.open("/login", size, ready=False)
        pg = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        if user:
            pg.command("Network.enable")
            pg.command("Network.setCookie", {"name": "fathom_session", "value": users.make_session(users.get_user(user)),
                                             "url": self.base + "/", "httpOnly": True, "sameSite": "Lax"})
        pg.goto(path, ready=ready)
        if ready:
            self.assertEqual(pg.smoke.get("errors"), [], pg.smoke)
        return pg

    def item(self, item_id: str):
        return self.api("GET", "/api/v2/shelf/items/" + item_id)

    def items(self, **match):
        rows = self.api("GET", "/api/v2/shelf/items?size=500")["items"]
        return [it for it in rows if all(it.get(k) == v for k, v in match.items())]

    def sku(self, code: str):
        return [s for s in self.api("GET", "/api/v2/shelf/stock")["items"] if s["sku"] == code][0]

    def set_value(self, pg, sel: str, value: str) -> None:
        pg.js("(function (el) { el.value = %s; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); })"
              "(document.querySelector(%s))" % (json.dumps(value), json.dumps(sel)))

    def enter(self, pg, sel: str, value: str) -> None:
        self.set_value(pg, sel, value)
        pg.js("document.querySelector(%s).dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))" % json.dumps(sel))

    def sign_in(self, pg, user: str) -> None:
        pg.wait_for("!!document.getElementById('login-user') && !document.getElementById('login-submit').disabled")
        self.set_value(pg, "#login-user", user)
        self.set_value(pg, "#login-pass", PASSWORDS[user])
        pg.click("#login-submit")

    # ------------------------------------------------------------------ 1

    def test_1_kit_checks_out_in_one_action_and_returns_short(self):
        kit = self.items(name="Wireless mic kit A")[0]
        contents = self.api("GET", "/api/v2/shelf/items/%s/kit" % kit["id"])
        mics = [a["id"] for a in contents["assets"]]
        self.assertEqual(len(mics), 4)
        self.assertEqual([(s["sku"], s["qty"]) for s in contents["stock"]], [("XLR-25", 6)])
        xlr = self.sku("XLR-25")
        store = self.api("GET", "/api/v2/shelf/stock/" + xlr["id"])["levels"]["av-store"]
        pg = self.page("/assets#/assets/" + kit["id"], user="ada")
        pg.wait_for("!!document.getElementById('as-checkout')")
        pg.click("#as-checkout")
        pg.wait_for("!!document.getElementById('as-co-dlg')")
        self.set_value(pg, "#as-co-to", "Youth band")
        pg.click("#as-co-dlg [data-act=checkout]")
        pg.wait_for("!document.getElementById('as-co-dlg')")
        for mid in mics:
            self.assertEqual(self.item(mid)["assignment"]["kit"], kit["id"])
        pg.goto("#/kits")
        pg.wait_for("!!document.querySelector('#as-kits tr[data-item=%s]')" % kit["id"])
        self.assertIn("Out: Youth band", pg.js("document.querySelector('#as-kits tr[data-item=%s]').textContent" % kit["id"]))
        pg.shot("aim2-1-out-d")

        pg.goto("#/assets/" + kit["id"])
        pg.wait_for("!!document.getElementById('as-checkin')")
        pg.click("#as-checkin")
        pg.wait_for("!!document.getElementById('as-kit-ret-dlg') && document.querySelectorAll('.as-kit-row').length === 4")
        for mid in mics[:3]:
            self.enter(pg, "#as-kit-scan", self.item(mid)["asset_tag"])
        self.set_value(pg, ".as-kit-srow [data-f=returned]", "5")
        self.set_value(pg, "#as-kit-restock", "av-store")
        self.assertEqual(pg.js("document.getElementById('as-kit-count').textContent"), "3 of 4 back \u00B7 1 XLR-25 short")
        pg.shot("aim2-1-return-d")
        pg.click("#as-kit-ret-dlg [data-act=checkin]")
        pg.wait_for("!document.getElementById('as-kit-ret-dlg')")
        self.assertNotIn("assignment", self.item(kit["id"]))
        self.assertEqual(self.item(mics[3])["lifecycle"], "lost")
        self.assertTrue(all(self.item(m)["lifecycle"] != "lost" and "assignment" not in self.item(m) for m in mics[:3]))
        self.assertEqual(self.api("GET", "/api/v2/shelf/stock/" + xlr["id"])["levels"]["av-store"], store - 1)
        led = self.api("GET", "/api/v2/shelf/stock/%s/ledger" % xlr["id"])["transactions"][0]
        self.assertEqual((led["type"], led["qty"], led["ref"]), ("issue", 1, {"kit": kit["id"]}))

    # ------------------------------------------------------------------ 2

    def test_2_audit_ten_expected_eight_found_one_moved_one_missing_one_out(self):
        self.api("PUT", "/api/v2/shelf/locations", {"locations": self.api("GET", "/api/v2/shelf/dashboard")["locations"]
                                                     + [{"id": "chapel", "name": "Chapel", "parent": "ccc"}]})
        units = self.api("POST", "/api/v2/shelf/items/bulk", {"item": {"name": "Chapel speaker", "category": "audio", "location": "chapel"}, "count": 10})["items"]
        out, lost = units[8], units[9]
        self.api("POST", "/api/v2/shelf/items/%s/checkout" % out["id"], {"to": "Choir"})
        stray = self.api("POST", "/api/v2/shelf/items", {"name": "Office monitor", "category": "audio", "location": "office"})
        pg = self.page("/assets#/audits", "m", user="ada")
        pg.wait_for("!!document.getElementById('as-au-start') && !!document.querySelector('#as-au-loc option[value=chapel]')")
        self.set_value(pg, "#as-au-loc", "chapel")
        pg.click("#as-au-start")
        pg.wait_for("!!document.getElementById('as-au-scan') && !!document.getElementById('as-au-expected')")
        for it in units[:8] + [stray]:
            self.enter(pg, "#as-au-scan", it["asset_tag"])
            pg.wait_for("document.getElementById('as-au-scan').value === '' && (document.getElementById('as-au-last') || {}).textContent"
                        " && document.getElementById('as-au-last').textContent.indexOf(%s) >= 0" % json.dumps(it["asset_tag"]))
        pg.wait_for("document.getElementById('as-au-progress').textContent === %s"
                    % json.dumps("8 of 10 found \u00B7 1 out \u00B7 1 not found \u00B7 1 unexpected"))
        self.assertLessEqual(pg.page_hscroll(), 0)
        pg.shot("aim2-2-audit-m")
        pg.click("#as-au-complete")
        pg.wait_for("!!document.getElementById('as-au-done-dlg')")
        self.assertTrue(pg.js("document.getElementById('as-au-move').checked"))
        pg.js("document.getElementById('as-au-missing').click()")
        pg.click("#as-au-done-dlg [data-act=complete]")
        pg.wait_for("!document.getElementById('as-au-done-dlg') && /Completed/.test((document.getElementById('as-au-state') || {}).textContent || '')")
        au = [a for a in self.api("GET", "/api/v2/shelf/audits")["audits"] if a["location"] == "chapel"][0]
        view = self.api("GET", "/api/v2/shelf/audits/" + au["id"])
        status = {r["id"]: r["status"] for r in view["expected"]}
        self.assertEqual(sorted(status.values()).count("found"), 8)
        self.assertEqual((status[out["id"]], status[lost["id"]]), ("out", "marked_missing"))
        self.assertEqual([(r["id"], r["moved"]) for r in view["unexpected"]], [(stray["id"], True)])
        self.assertEqual(sum(1 for it in units[:8] if self.item(it["id"]).get("audited")), 8)
        self.assertEqual(self.item(stray["id"])["location"], "chapel")
        self.assertEqual(self.item(lost["id"])["lifecycle"], "lost")
        self.assertNotEqual(self.item(out["id"])["lifecycle"], "lost", "an asset that is out is never marked missing")

    # ------------------------------------------------------------------ 3

    def test_3_lamp_change_issues_a_lamp_and_resets_hours(self):
        fx = self.items(model="Source Four 575W")[0]
        self.assertGreater(fx["specs"]["lamp_hours"], 0)
        lamp = self.sku("HPL-575")
        before = self.api("GET", "/api/v2/shelf/stock/" + lamp["id"])["levels"]["av-store"]
        pg = self.page("/assets#/assets/%s/maintenance" % fx["id"], user="ada")
        pg.wait_for("!!document.getElementById('as-mt-new') && !!document.getElementById('as-maint')")
        pg.click("#as-mt-new")
        pg.wait_for("!!document.getElementById('as-mt-dlg')")
        self.set_value(pg, "#as-mt-type", "lamp_change")
        self.assertFalse(pg.js("document.getElementById('as-mt-lampbox').hidden"))
        self.assertTrue(pg.js("document.getElementById('as-mt-issue').checked && document.getElementById('as-mt-reset').checked"))
        pg.js("document.getElementById('as-mt-desc').value = 'Replaced HPL 575'")
        pg.shot("aim2-3-lamp-d")
        pg.click("#as-mt-dlg [data-act=save]")
        pg.wait_for("!document.getElementById('as-mt-dlg') && document.querySelectorAll('#as-maint tbody tr.dt-row').length === 1")
        self.assertEqual(self.api("GET", "/api/v2/shelf/stock/" + lamp["id"])["levels"]["av-store"], before - 1)
        self.assertEqual(self.item(fx["id"])["specs"]["lamp_hours"], 0)
        rec = self.api("GET", "/api/v2/shelf/items/%s/maintenance" % fx["id"])["records"][0]
        led = self.api("GET", "/api/v2/shelf/stock/%s/ledger" % lamp["id"])["transactions"][0]
        self.assertEqual((led["type"], led["qty"], led["ref"]), ("issue", 1, {"maintenance": rec["id"]}))

    # ------------------------------------------------------------------ 4

    def test_4_expiring_in_tiles_and_digest_without_costs(self):
        self.api("PATCH", "/api/v2/shelf/settings", {"notify": {"borrower_reminders": True}})
        loan = self.api("POST", "/api/v2/shelf/items", {"name": "Choir in-ear pack", "category": "audio", "location": "av-store", "cost": 649})
        self.api("POST", "/api/v2/shelf/items/%s/checkout" % loan["id"], {"person": self.vic["id"], "due": (date.today() - timedelta(days=2)).isoformat()})
        pg = self.page("/assets#/dashboard", user="ada")
        pg.wait_for("!!document.querySelector('#as-tiles a[data-k=licenses_expiring] .as-tile-s')")
        for key in ("contracts_expiring", "licenses_expiring"):
            self.assertEqual(pg.js("document.querySelector('#as-tiles a[data-k=%s] .as-tile-s').textContent" % key), "1 in 30 days \u00B7 1 in 60")
        pg.shot("aim2-4-tiles-d")
        pg.click("#as-tiles a[data-k=licenses_expiring]")
        pg.wait_for("!!document.querySelector('#as-ct-table tr[data-rec]')")
        pg.goto("#/contracts?within=30")
        pg.wait_for("document.querySelectorAll('#as-ct-table tr[data-rec]').length === 1")
        self.assertIn("Console support (SQ-6)", pg.js("document.getElementById('as-ct-table').textContent"))

        res = self.api("POST", "/api/v2/shelf/notify/run", {})
        self.assertTrue(res["ran"], res)
        mail = {}
        for m in self.sink.messages:
            mail.setdefault(m["to"][0] if isinstance(m["to"], list) else m["to"], []).append(m)
        ends = (date.today() + timedelta(days=25)).isoformat()
        ada = [m for m in mail["ada@example.org"] if m["subject"].startswith("Fathom digest")][0]
        self.assertIn("Contract Console support (SQ-6): ends %s (25 days)" % ends, ada["body"])
        self.assertIn("Licence ProPresenter: ends %s (25 days)" % ends, ada["body"])
        vic = mail.get("vic@example.org", [])
        self.assertEqual([m["subject"] for m in vic], ["Overdue: please return 1 item"], "a volunteer gets a reminder, never the digest")
        for m in vic + [ada]:
            self.assertNotIn("$", m["body"])
            self.assertIsNone(re.search(r"\b(649|480|1099|6200)\b", m["body"]), "no costs in email")

    # ------------------------------------------------------------------ 5

    def test_5_rack_elevation_refuses_an_overlap(self):
        placed = {it["id"]: it["rack_u"]["u"] for it in self.items(location="rk-booth") if it.get("rack_u")}
        self.assertEqual(sorted(placed.values()), [1, 8, 10, 11])
        amp = self.api("POST", "/api/v2/shelf/items", {"name": "Spare amp", "category": "audio", "template": "powersoft-x8", "location": "rk-booth"})
        pg = self.page("/assets#/locations/rk-booth", user="ada")
        pg.wait_for("document.querySelectorAll('#as-rack-front .as-rack-unit').length === 4")
        for iid, u in placed.items():
            self.assertEqual(pg.js("document.querySelector('#as-rack-front .as-rack-unit[data-item=%s]').getAttribute('data-u')" % iid), str(u))
        pg.wait_for("!!document.querySelector('#as-rack-unplaced tr[data-item=%s]')" % amp["id"])
        pg.shot("aim2-5-rack-d")
        pg.click("#as-rack-front .as-rack-free[data-u='9']")
        pg.wait_for("!!document.getElementById('as-rk-dlg')")
        self.set_value(pg, "#as-rk-item", amp["id"])
        offered = pg.js("Array.prototype.map.call(document.querySelectorAll('#as-rk-u option'), function (o) { return o.value; })")
        self.assertEqual(sorted(offered), ["3", "4", "5", "6"], "a 2U unit is only offered where two free units meet")
        spot = int(pg.js("document.getElementById('as-rk-u').value"))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.api("PATCH", "/api/v2/shelf/items/" + amp["id"], {"rack_u": {"u": 9, "face": "front"}})
        self.assertEqual(ctx.exception.code, 409)
        self.assertEqual(json.loads(ctx.exception.read().decode())["code"], "rack_overlap")
        pg.click("#as-rk-dlg [data-act=place]")
        pg.wait_for("!!document.querySelector('#as-rack-front .as-rack-unit[data-item=%s]')" % amp["id"])
        self.assertEqual(self.item(amp["id"])["rack_u"]["u"], spot)

    # ------------------------------------------------------------------ 6

    def test_6_admin_without_mfa_enrols_first_then_code_on_next_sign_in(self):
        os.environ["FATHOM_MFA_REQUIRED"] = "1"
        try:
            pg = self.page("/login", ready=False)
            self.sign_in(pg, "nia")
            pg.wait_for("!!document.getElementById('mfa-qr') && !!document.getElementById('mfa-code')", timeout=10)
            pg.goto("/assets", ready=False)
            pg.wait_for("location.pathname === '/login' && location.search.indexOf('enrol=1') >= 0 && !!document.getElementById('mfa-qr')", timeout=10)
            self.assertIn("Your role requires", pg.js("document.getElementById('mfa-step').textContent"))
            pg.shot("aim2-6-enrol-d")
            self.set_value(pg, "#mfa-code", _code("nia"))
            pg.click("#mfa-confirm")
            pg.wait_for("document.querySelectorAll('#mfa-codes li').length === 10")
            pg.click("#mfa-saved")
            pg.click("#mfa-done")
            pg.wait_for("location.pathname === '/assets' && !!document.getElementById('as-signout')", timeout=10)
            pg.command("Network.clearBrowserCookies")
            pg.goto("/login?next=%2Fassets", ready=False)
            self.sign_in(pg, "nia")
            pg.wait_for("!!document.getElementById('mfa-login-code')")
            pg.shot("aim2-6-code-d")
            self.set_value(pg, "#mfa-login-code", _code("nia", 1))
            pg.click("#mfa-login-submit")
            pg.wait_for("location.pathname === '/assets' && !!document.getElementById('as-signout')", timeout=10)
        finally:
            os.environ["FATHOM_MFA_REQUIRED"] = "0"

    # ------------------------------------------------------------------ 7

    def test_7_oidc_links_an_existing_user_and_refuses_an_unknown_one(self):
        from fathom import users

        self.idp.claims = {"sub": "sub-nobody", "preferred_username": "nobody@example.org"}
        pg = self.page("/login?next=%2Fassets", "m", ready=False)
        pg.wait_for("!!document.getElementById('login-sso')")
        pg.click("#login-sso")
        pg.wait_for("location.search.indexOf('sso_error=no_account') >= 0 && document.getElementById('login-error').textContent.length > 0", timeout=10)
        self.assertIn("not set up in Fathom", pg.js("document.getElementById('login-error').textContent"))
        pg.shot("aim2-7-refused-m")
        self.assertFalse(users.get_user("pat@example.org")["oidc"])
        self.idp.claims = {"sub": "sub-pat", "preferred_username": "Pat@Example.org"}
        pg.goto("/login?next=%2Fassets", ready=False)
        pg.wait_for("!!document.getElementById('login-sso')")
        pg.click("#login-sso")
        pg.wait_for("location.pathname === '/assets' && !!document.getElementById('as-signout')", timeout=10)
        self.assertTrue(users.get_user("pat@example.org")["oidc"])


if __name__ == "__main__":
    import unittest
    unittest.main()
