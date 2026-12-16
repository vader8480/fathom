"""Knox parity, inventory and device settings: pooled shelf items (inventory.item), draft projects,
duplicates start as drafts, nested locations, hidden projects stay out of cross-project answers,
and the extra device settings (custom network roles, redundancy, PoE, latency, video, DNS, DMX controller)."""
from __future__ import annotations

import json
import unittest

from _helpers import basic, call, get_app, install_campus, install_project, jbody, sunday_doc, temp_data_dir

from fathom import bom, schema, users

H = {"Content-Type": "application/json", "X-Fathom": "1"}


def _dev(did, room, item=None, count=None, status=None, **inv):
    d = {"id": did, "name": did, "kind": "speaker", "room": room, "ports": []}
    if item or inv:
        d["inventory"] = dict(inv, **({"item": item} if item else {}))
    if count:
        d["count"] = count
    if status:
        d["status"] = status
    return d


def _doc(devices, mode=None):
    doc = sunday_doc()
    room = doc["rooms"][0]["id"]
    doc["devices"] = [dict(d, room=room if d["room"] == "*" else d["room"]) for d in devices]
    doc["cables"] = []
    if mode:
        doc.setdefault("settings", {})["inventory_mode"] = mode
    return doc


class Pools(unittest.TestCase):
    def test_pool_with_enough_units_is_not_double_booked(self):
        a = _doc([_dev("a1", "*", item="itm-sm58", count=4)])
        b = _doc([_dev("b1", "*", item="itm-sm58", count=2)])
        res = bom.cross_project_inventory([("a", a), ("b", b)], pools={"itm-sm58": 6})
        c = next(x for x in res["conflicts"] if x["match"] == "item")
        self.assertEqual((c["kind"], c["pool"], c["in_use"]), ("pooled", 6, 6))
        res = bom.cross_project_inventory([("a", a), ("b", b)], pools={"itm-sm58": 5})
        c = next(x for x in res["conflicts"] if x["match"] == "item")
        self.assertEqual((c["kind"], c["in_use"]), ("double_booked", 6), "more installed than the pool owns")

    def test_unknown_pool_size_never_claims_double_booking(self):
        a = _doc([_dev("a1", "*", item="itm-x")])
        b = _doc([_dev("b1", "*", item="itm-x")])
        c = next(x for x in bom.cross_project_inventory([("a", a), ("b", b)])["conflicts"] if x["match"] == "item")
        self.assertEqual((c["kind"], c["pool"]), ("pooled", None))

    def test_planned_and_spare_reserve_retired_and_draft_do_not(self):
        """One rule with the shelf (FR-SHELF-03): linked planned and spare devices are assigned (reserved)."""
        a = _doc([_dev("a1", "*", item="itm-y", count=3), _dev("a2", "", item="itm-y", count=5, status="spare"),
                  _dev("a3", "*", item="itm-y", count=2, status="planned"), _dev("a4", "*", item="itm-y", count=9, status="retired")])
        d = _doc([_dev("d1", "*", item="itm-y", count=7)], mode="draft")
        c = next(x for x in bom.cross_project_inventory([("a", a), ("d", d)], pools={"itm-y": 10})["conflicts"] if x["match"] == "item")
        self.assertEqual((c["kind"], c["in_use"], c["installed"], c["reserved"]), ("pooled", 10, 3, 7))
        c = next(x for x in bom.cross_project_inventory([("a", a)], pools={"itm-y": 9})["conflicts"] if x["match"] == "item")
        self.assertEqual((c["kind"], c["in_use"]), ("double_booked", 10), "reserved units count against the pool")

    def test_shelf_allocation_is_authoritative(self):
        a = _doc([_dev("a1", "*", item="it-00000001", count=2)])
        alloc = {"it-00000001": {"quantity": 4, "allocated": 5, "installed": 2, "reserved": 3, "hidden": 3, "conflict": "over_allocated"}}
        c = bom.cross_project_inventory([("a", a)], allocations=alloc)["conflicts"][0]
        self.assertEqual((c["kind"], c["pool"], c["in_use"], c["installed"], c["reserved"], c["hidden"]), ("double_booked", 4, 5, 2, 3, 3),
                         "units in projects the caller cannot see still count, as a number only")

    def test_same_unit_by_asset_tag_is_still_a_unit_match(self):
        a = _doc([_dev("a1", "*", item="itm-z", asset_tag="AV-1")])
        b = _doc([_dev("b1", "*", item="itm-z", asset_tag="av-1")])
        res = bom.cross_project_inventory([("a", a), ("b", b)], pools={"itm-z": 10})
        kinds = {c["match"]: c["kind"] for c in res["conflicts"]}
        self.assertEqual(kinds["asset"], "double_booked", "a pool cannot make one tagged unit be in two rooms")
        self.assertEqual(kinds["item"], "pooled")

    def test_draft_projects_never_conflict_but_are_listed(self):
        a = _doc([_dev("a1", "*", asset_tag="AV-9")])
        b = _doc([_dev("b1", "*", asset_tag="AV-9")], mode="draft")
        res = bom.cross_project_inventory([("a", a), ("b", b)])
        self.assertEqual(res["conflicts"], [])
        self.assertEqual({p["name"]: p["mode"] for p in res["projects"]}, {"a": "live", "b": "draft"})


class Case(unittest.TestCase):
    def setUp(self):
        self.app = get_app()
        self._ctx = temp_data_dir()
        self.data = self._ctx.__enter__()
        self.addCleanup(self._ctx.__exit__, None, None, None)
        install_campus(self.data, "campus")

    def ok(self, method, path, body=None, status=200):
        st, h, b = call(self.app, method, path, body, dict(H) if body is not None else {"X-Fathom": "1"})
        self.assertEqual(st, status, "%s %s -> %s %s" % (method, path, st, b[:300]))
        return jbody(b) if h.get("content-type", "").startswith("application/json") else b

    def change(self, name, ops, status=200):
        rev = self.ok("GET", "/api/v2/projects/" + name)["revision"]
        st, _, b = call(self.app, "POST", "/api/v2/projects/%s/changes" % name, {"base_revision": rev, "ops": ops, "summary": "t"}, dict(H))
        self.assertEqual(st, status, b[:300])
        return b


class Duplicates(Case):
    def test_duplicate_starts_as_draft_and_keeps_item_links(self):
        doc = self.ok("GET", "/api/v2/projects/campus")["doc"]
        dev = next(d for d in doc["devices"] if d.get("room") and not d.get("auto") and (d.get("status") or "installed") == "installed")
        self.change("campus", [{"op": "merge", "coll": "devices", "id": dev["id"], "value": {"inventory": {"asset_tag": "AV-77", "item": "itm-cl5"}}}])
        self.ok("POST", "/api/v2/projects/campus/duplicate", {"name": "campus-copy"}, status=201)
        copy_doc = self.ok("GET", "/api/v2/projects/campus-copy")["doc"]
        self.assertEqual(copy_doc["settings"]["inventory_mode"], "draft")
        twin = next(d for d in copy_doc["devices"] if d["id"] == dev["id"])
        self.assertEqual(twin["inventory"]["item"], "itm-cl5", "inventory.item is the durable link")
        self.assertNotEqual(twin.get("short_code"), self.ok("GET", "/api/v2/projects/campus")["doc"]["devices"][doc["devices"].index(dev)].get("short_code"),
                            "short codes stay unique per record")
        res = self.ok("GET", "/api/v2/inventory")
        self.assertFalse([c for c in res["conflicts"] if c["value"] == "AV-77"], "the draft copy reserves nothing")
        self.change("campus-copy", [{"op": "root", "key": "settings", "value": {"inventory_mode": "live"}}])
        res = self.ok("GET", "/api/v2/inventory")
        hit = next(c for c in res["conflicts"] if c["value"] == "AV-77")
        self.assertEqual(hit["kind"], "double_booked", "switching the copy to live surfaces the clash")

    def test_inventory_mode_is_validated(self):
        b = self.change("campus", [{"op": "root", "key": "settings", "value": {"inventory_mode": "maybe"}}], status=422)
        self.assertIn(b"inventory_mode", b)


class HiddenProjects(Case):
    """A real members-only project (FR-ACC): non-members get nothing from cross-project answers."""

    def test_members_only_project_is_not_disclosed(self):
        secret = _doc([_dev("vault", "*", asset_tag="AV-SECRET"), _dev("vault2", "*", item="itm-hidden", count=3)])
        secret["devices"][0].update(name="Secret console", short_code="VAULT234")
        install_project(self.data, "private-proj", secret)
        doc = self.ok("GET", "/api/v2/projects/campus")["doc"]
        dev = next(d for d in doc["devices"] if d.get("room") and not d.get("auto") and (d.get("status") or "installed") == "installed")
        self.change("campus", [{"op": "merge", "coll": "devices", "id": dev["id"], "value": {"inventory": {"asset_tag": "AV-SECRET", "item": "itm-hidden"}}}])
        code = next(d for d in self.ok("GET", "/api/v2/projects/private-proj")["doc"]["devices"] if d["id"] == "vault").get("short_code")
        self.assertTrue(code)
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("eve", "eve-password-1", role="editor")
        users.add_user("mia", "mia-password-1", role="viewer", projects={"private-proj": "viewer"})
        ada, eve, mia = basic("ada", "ada-password-1"), basic("eve", "eve-password-1"), basic("mia", "mia-password-1")
        st, _, b = call(self.app, "PUT", "/api/v2/projects/private-proj/members-only", {"enabled": True, "confirm": "private-proj"}, dict(H, **ada))
        self.assertEqual(st, 200, b[:300])
        for who, sees in ((ada, True), (mia, True), (eve, False)):
            st, _, b = call(self.app, "GET", "/api/v2/inventory", None, dict({"X-Fathom": "1"}, **who))
            self.assertEqual(st, 200, b[:200])
            text = b.decode("utf-8")
            clash = [c for c in json.loads(text)["conflicts"] if c["value"] == "AV-SECRET"]
            if sees:
                self.assertTrue(clash, "members and admins see the clash")
                continue
            for leak in ("private-proj", "Secret console", "vault", code, "itm-hidden"):
                self.assertNotIn(leak, text, "members-only project data leaked: %s" % leak)
            self.assertFalse(clash, "no clash against a project the caller cannot open")
            st, _, b = call(self.app, "GET", "/api/v2/codes/" + code, None, dict({"X-Fathom": "1"}, **who))
            self.assertEqual(st, 404, "a members-only project's short code resolves like an unknown one")
            self.assertNotIn(b"private-proj", b)
            st, _, b = call(self.app, "POST", "/api/v2/projects/private-proj/duplicate", {"name": "leak"}, dict(H, **who))
            self.assertIn(st, (403, 404), "a non-member cannot copy it either")
            self.assertFalse((self.data / "projects" / "leak").exists())


class ShelfAndInventoryAgree(Case):
    """The shelf and GET /api/v2/inventory give the same assigned / installed / reserved numbers,
    with a real members-only project the caller is not a member of."""

    def test_same_numbers_and_hidden_project_counts_only(self):
        from fathom import shelf

        item = shelf.create_item({"name": "SM58", "manufacturer": "Shure", "model": "SM58", "quantity": 6})
        install_project(self.data, "vault", _doc([_dev("v1", "*", item=item["id"], count=3, status="spare")]))
        users.add_user("ada", "ada-password-1", role="admin")
        users.add_user("eve", "eve-password-1", role="editor")
        ada, eve = basic("ada", "ada-password-1"), basic("eve", "eve-password-1")
        st, _, b = call(self.app, "PUT", "/api/v2/projects/vault/members-only", {"enabled": True, "confirm": "vault"}, dict(H, **ada))
        self.assertEqual(st, 200, b[:300])
        for status, count in (("installed", 2), ("planned", 2)):
            st, _, b = call(self.app, "POST", "/api/v2/projects/campus/shelf/place", {"item": item["id"], "count": count, "status": status, "force": True}, dict(H, **eve))
            self.assertEqual(st, 201, b[:300])
        for who in (ada, eve):
            st, _, b = call(self.app, "GET", "/api/v2/shelf", None, dict({"X-Fathom": "1"}, **who))
            a = next(i for i in jbody(b)["items"] if i["id"] == item["id"])["allocation"]
            st, _, b = call(self.app, "GET", "/api/v2/inventory", None, dict({"X-Fathom": "1"}, **who))
            text = b.decode("utf-8")
            c = next(x for x in jbody(b)["conflicts"] if x["match"] == "item" and x["value"] == item["id"])
            self.assertEqual((c["in_use"], c["installed"], c["reserved"], c["pool"]), (a["allocated"], a["installed"], a["reserved"], a["quantity"]))
            self.assertEqual((c["in_use"], c["installed"], c["reserved"]), (7, 2, 5), "spare + planned reserve, installed is apart")
            self.assertEqual(c["kind"], "double_booked", "7 assigned of 6 owned")
            if who is eve:
                self.assertEqual((a["hidden"], c["hidden"]), (3, 3))
                self.assertNotIn("vault", text)
                self.assertNotIn("v1", [e["device"] for e in c["entries"]])
            else:
                self.assertEqual(c["hidden"], 0)


class Locations(Case):
    def test_nested_locations_render_as_paths_and_loops_are_refused(self):
        self.change("campus", [
            {"op": "put", "coll": "locations", "id": "loc-aud", "value": {"id": "loc-aud", "name": "Auditorium"}},
            {"op": "put", "coll": "locations", "id": "loc-booth", "value": {"id": "loc-booth", "name": "Production Booth", "parent": "loc-aud"}},
        ])
        doc = self.ok("GET", "/api/v2/projects/campus")["doc"]
        dev = next(d for d in doc["devices"] if not d.get("auto"))
        self.change("campus", [{"op": "merge", "coll": "devices", "id": dev["id"], "value": {"location": "loc-booth"}}])
        inv = self.ok("GET", "/api/v2/projects/campus/schedules/inventory?room=*")
        row = next(r for r in inv["rows"] if r["id"] == dev["id"])
        self.assertEqual(row["location"], "Auditorium \u203a Production Booth")
        entry = next(e for e in inv["summary"]["locations"] if e["id"] == "loc-booth")
        self.assertEqual((entry["name"], entry["parent"]), ("Auditorium \u203a Production Booth", "loc-aud"))
        b = self.change("campus", [{"op": "merge", "coll": "locations", "id": "loc-aud", "value": {"parent": "loc-booth"}}], status=422)
        self.assertIn(b"loop", b)

    def test_unknown_parent_is_a_warning(self):
        probs = schema.validate_doc(_doc_with_locations([{"id": "loc-a", "name": "A", "parent": "loc-missing"}]))
        hit = [p for p in probs if p["path"] == "locations/loc-a/parent"]
        self.assertEqual([p["level"] for p in hit], ["warning"])


def _doc_with_locations(locs):
    doc = sunday_doc()
    doc["locations"] = locs
    return doc


class DeviceSettings(Case):
    def test_extra_settings_validate_and_custom_roles(self):
        doc = self.ok("GET", "/api/v2/projects/campus")["doc"]
        dev = doc["devices"][0]["id"]
        self.change("campus", [{"op": "merge", "coll": "devices", "id": dev, "value": {
            "network_tier": "Broadcast truck", "redundancy": "primary_secondary", "poe": "at",
            "clock": {"role": "auto", "source": "PTP", "latency_ms": 0.5},
            "video": {"resolution": "1080p", "frame_rate": 59.94, "reference": "genlock", "color_space": "Rec. 709"},
            "interfaces": [{"id": "pri", "ip": "10.0.0.5", "dns": "10.0.0.1, 1.1.1.1"}],
            "dmx": {"universe": 2, "address": 101, "controller": "grandMA3"},
        }}])
        d = next(x for x in self.ok("GET", "/api/v2/projects/campus")["doc"]["devices"] if x["id"] == dev)
        self.assertEqual((d["network_tier"], d["poe"], d["clock"]["role"], d["video"]["frame_rate"]), ("Broadcast truck", "at", "auto", 59.94))
        self.assertEqual((d["interfaces"][0]["dns"], d["dmx"]["controller"]), ("10.0.0.1, 1.1.1.1", "grandMA3"))
        for bad, word in (({"poe": "bt2"}, b"poe"), ({"redundancy": "both"}, b"redundancy"), ({"network_tier": "x" * 41}, b"network_tier"),
                          ({"network_tier": 7}, b"network_tier"), ({"clock": {"latency_ms": -1}}, b"latency_ms"),
                          ({"video": {"frame_rate": 0}}, b"frame_rate"), ({"video": "1080p"}, b"video")):
            with self.subTest(bad=bad):
                b = self.change("campus", [{"op": "merge", "coll": "devices", "id": dev, "value": bad}], status=422)
                self.assertIn(word, b)


if __name__ == "__main__":
    unittest.main()
