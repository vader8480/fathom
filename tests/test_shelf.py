"""Equipment shelf (SPEC FR-SHELF, §4.14, §5.19): org-wide inventory outside every project, live
allocations from ``device.inventory.item`` × ``device.count``, draft exclusion, conflicts,
placement into a project, roles and redaction of projects the caller has no access to."""

from __future__ import annotations

import contextlib
import json
import threading
import unittest
from unittest import mock

from fathom import users

try:
    from _helpers import basic, call, get_app, install_project, install_sunday, jbody, requires, sunday_doc, temp_data_dir
except ImportError:  # pragma: no cover
    from tests._helpers import basic, call, get_app, install_project, install_sunday, jbody, requires, sunday_doc, temp_data_dir

JSON_H = {"Content-Type": "application/json", "X-Fathom": "1"}
PW = {"ada": "ada-password-1", "eve": "eve-password-1", "vic": "vic-password-1", "pat": "pat-password-1", "sam": "sam-password-1"}


def _h(user=None):
    h = dict(JSON_H)
    if user:
        h.update(basic(user, PW[user]))
    return h


def _doc(mode=None, devices=None):
    doc = sunday_doc()
    if mode:
        doc["settings"]["inventory_mode"] = mode
    if devices is not None:
        doc["devices"] = devices
    return doc


def _members_only_role(user, project, members_only_projects):
    """Members-only access as the request helper reports it: ``"none"`` on a members-only project
    unless admin or invited per project."""
    r = users.effective_role(user, project)
    if project in members_only_projects and r != "admin" and project not in ((user or {}).get("projects") or {}):
        return "none"
    return r


def _role_for(user, members_only_projects=()):
    """The ``role_for(project)`` callable the server hands the shelf (``Request.role_for``)."""
    return lambda project: _members_only_role(user, project, members_only_projects)


def _without_access(*projects):
    """Patch ``Request.role_for`` so ``projects`` are members-only. The shelf must take every visibility
    decision from the request helper, at the viewer threshold rather than the role's truthiness."""
    def role_for(self, project=""):
        if self.user is None:
            return "none" if project in projects else "viewer"
        return _members_only_role(self.user, project, projects)
    return mock.patch("fathom.server.Request.role_for", role_for)


def _placed(dev_id, item, count=None, status=None, room="main"):
    d = {"id": dev_id, "name": dev_id.upper(), "kind": "wireless_rx", "room": room, "ports": [], "inventory": {"item": item}}
    if count is not None:
        d["count"] = count
    if status:
        d["status"] = status
    return d


class ShelfModule(unittest.TestCase):
    def setUp(self):
        self.S = requires("shelf")

    def test_create_validate_and_store_atomically(self):
        S = self.S
        with temp_data_dir() as data:
            pool = S.create_item({"name": "SM58", "manufacturer": "Shure", "model": "SM58", "kind": "mic", "quantity": "12", "cost": 99})
            self.assertRegex(pool["id"], r"^it-[a-z0-9]{8}$")
            self.assertEqual((pool["quantity"], pool["cost"], pool["kind"]), (12, 99.0, "mic"))
            stored = json.loads((data / "inventory" / "shelf.json").read_text())
            self.assertEqual(stored["version"], 1)
            self.assertEqual([i["id"] for i in stored["items"]], [pool["id"]])
            self.assertEqual(list((data / "inventory").glob(".*.tmp")), [], "no temp file left behind")
            with self.assertRaises(S.ShelfError) as cm:
                S.create_item({"name": "CL5", "serial": "A1", "quantity": 2})
            self.assertEqual(cm.exception.code, "serialized_quantity")
            for bad in ({}, {"name": "x", "kind": "spaceship"}, {"name": "x", "condition": "mint"}, {"name": "x", "quantity": 0},
                        {"name": "x", "quantity": True}, {"name": "x", "cost": -1}, {"name": "x", "purchase_date": "12/1/26"},
                        {"name": "x", "location": "nowhere"}):
                with self.subTest(bad=bad), self.assertRaises(S.ShelfError):
                    S.create_item(bad)
            self.assertEqual(S.create_item({"manufacturer": "Yamaha", "model": "CL5"})["name"], "Yamaha CL5", "name defaults to make + model")

    def test_distinct_serialized_units(self):
        S = self.S
        with temp_data_dir():
            a = S.create_item({"name": "ULXD4D", "manufacturer": "Shure", "serial": "S-1", "asset_tag": "AT-1"})
            with self.assertRaises(S.ShelfError) as cm:
                S.create_item({"name": "Other", "asset_tag": "at-1"})
            self.assertEqual((cm.exception.status, cm.exception.code, cm.exception.details["item"]), (409, "duplicate_unit", a["id"]))
            with self.assertRaises(S.ShelfError):
                S.create_item({"name": "Twin", "manufacturer": "shure", "serial": "s-1"})
            S.create_item({"name": "Other make", "manufacturer": "Sennheiser", "serial": "S-1"})
            S.update_item(a["id"], {"archived": True})
            S.create_item({"name": "Replacement", "asset_tag": "AT-1"})

    def test_update_archive_and_concurrent_writers(self):
        S = self.S
        with temp_data_dir():
            it = S.create_item({"name": "K12.2", "quantity": 4, "notes": "pair"})
            up = S.update_item(it["id"], {"quantity": 6, "notes": "", "id": "it-hijacked", "created": "x"})
            self.assertEqual((up["id"], up["quantity"], up["created"]), (it["id"], 6, it["created"]))
            self.assertNotIn("notes", up, "an empty value clears the field")
            with self.assertRaises(S.ShelfError) as cm:
                S.update_item("it-00000000", {"name": "x"})
            self.assertEqual(cm.exception.status, 404)
            errors = []

            def add(n):
                try:
                    S.create_item({"name": "Cable %d" % n, "quantity": 10})
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=add, args=(n,)) for n in range(16)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(S.load()["items"]), 17, "every concurrent create survives (locked read-modify-write)")

    def test_locations_tree(self):
        S = self.S
        with temp_data_dir():
            locs = S.set_locations([{"id": "aud", "name": "Auditorium", "kind": "building"},
                                    {"id": "booth", "name": "Production Booth", "parent": "aud", "kind": "room"},
                                    {"id": "rent", "name": "Holiday rental", "temporary": True, "due": "2026-12-04", "notes": "Back by Friday"}])
            self.assertEqual(S.location_path(locs, "booth"), "Auditorium \u203a Production Booth")
            self.assertTrue(locs[2]["temporary"])
            for bad in ([{"id": "a", "parent": "zz"}], [{"id": "a", "parent": "b"}, {"id": "b", "parent": "a"}],
                        [{"id": "a"}, {"id": "a"}], [{"id": "a", "kind": "planet"}], [{"id": "a", "due": "soon"}], "x"):
                with self.subTest(bad=bad), self.assertRaises(S.ShelfError):
                    S.set_locations(bad)
            S.create_item({"name": "CL5", "location": "booth"})
            with self.assertRaises(S.ShelfError) as cm:
                S.set_locations([{"id": "aud", "name": "Auditorium"}])
            self.assertEqual((cm.exception.status, cm.exception.code), (409, "location_in_use"))

    def test_allocations_counts_drafts_retired_and_conflicts(self):
        S = self.S
        with temp_data_dir() as data:
            pool = S.create_item({"name": "SM58", "quantity": 10})
            unit = S.create_item({"name": "CL5", "serial": "CL-1"})
            install_project(data, "live-a", _doc(devices=[_placed("mics", pool["id"], count=4), _placed("desk", unit["id"])]))
            install_project(data, "live-b", _doc(devices=[_placed("mics", pool["id"], count=5), _placed("old", pool["id"], count=9, status="retired")]))
            install_project(data, "drafty", _doc(mode="draft", devices=[_placed("mics", pool["id"], count=8), _placed("desk", unit["id"])]))
            admin = _role_for({"username": "local", "role": "admin", "projects": {}})
            rows = {r["id"]: r["allocation"] for r in S.listing(admin)["items"]}
            a = rows[pool["id"]]
            self.assertEqual((a["quantity"], a["allocated"], a["available"], a["draft"], a["conflict"]), (10, 9, 1, 8, ""))
            self.assertEqual((a["installed"], a["reserved"]), (9, 0), "absent status is installed")
            self.assertEqual([(d["project"], d["count"], d["mode"]) for d in a["deployments"]], [("live-a", 4, "live"), ("live-b", 5, "live"), ("drafty", 8, "draft")])
            self.assertEqual(rows[unit["id"]]["conflict"], "", "the draft copy of a serialized unit does not double-book it")
            install_project(data, "live-c", _doc(devices=[_placed("desk", unit["id"]), _placed("more", pool["id"], count=2, status="spare")]))
            rows = {r["id"]: r["allocation"] for r in S.listing(admin)["items"]}
            self.assertEqual((rows[pool["id"]]["installed"], rows[pool["id"]]["reserved"]), (9, 2), "spare units are reserved and still count")
            self.assertEqual((S.listing(admin)["totals"]["installed"], S.listing(admin)["totals"]["reserved"]), (11, 2))
            self.assertEqual(rows[unit["id"]]["conflict"], "double_booked")
            self.assertEqual((rows[pool["id"]]["allocated"], rows[pool["id"]]["available"], rows[pool["id"]]["conflict"]), (11, -1, "over_allocated"))
            self.assertEqual(S.listing(admin)["totals"]["conflicts"], 2)

    def test_inaccessible_projects_are_folded_into_hidden(self):
        S = self.S
        hidden = ("secret-gala", "secret-draft")
        with temp_data_dir() as data:
            pool = S.create_item({"name": "SM58", "quantity": 10})
            install_project(data, "open", _doc(devices=[_placed("mics", pool["id"], count=2)]))
            install_project(data, "secret-gala", _doc(devices=[_placed("gala-mics", pool["id"], count=3)]))
            install_project(data, "secret-draft", _doc(mode="draft", devices=[_placed("m", pool["id"], count=1)]))
            editor = _role_for({"username": "eve", "role": "editor", "projects": {}}, hidden)
            a = S.listing(editor)["items"][0]["allocation"]
            self.assertEqual((a["allocated"], a["available"], a["hidden"], a["draft"]), (5, 5, 3, 0), "hidden units still count against availability")
            self.assertEqual([d["project"] for d in a["deployments"]], ["open"])
            blob = json.dumps(S.listing(editor))
            for leak in ("secret-gala", "gala-mics", "secret-draft"):
                self.assertNotIn(leak, blob)
            invited = _role_for({"username": "sam", "role": "viewer", "projects": {"secret-gala": "viewer"}}, hidden)
            self.assertEqual(sorted(d["project"] for d in S.listing(invited)["items"][0]["allocation"]["deployments"]), ["open", "secret-gala"])
            self.assertEqual(S.visible_projects(editor), ["open"])
            self.assertEqual(S.visible_projects(lambda p: "none"), [], "'none' is below the viewer threshold")
            self.assertEqual(S.visible_projects(lambda p: ""), [])
            self.assertEqual(S.listing(None)["items"][0]["allocation"]["deployments"], [], "no role_for sees nothing")

    def test_device_for_links_without_copying_codes(self):
        S = self.S
        with temp_data_dir():
            unit = S.create_item({"name": "ULXD4D #1", "template": "shure-ulxd4d", "serial": "U-1", "condition": "good", "cost": 1999})
            pool = S.create_item({"name": "SM58", "manufacturer": "Shure", "model": "SM58", "kind": "mic", "quantity": 12})
            doc = sunday_doc()
            d1 = S.device_for(unit, doc, room="main")
            self.assertEqual((d1["template"], d1["kind"], d1["inventory"]), ("shure-ulxd4d", "wireless_rx",
                             {"item": unit["id"], "serial": "U-1", "asset_tag": "AV-00001", "condition": "good", "cost": 1999.0}))
            self.assertTrue(d1["ports"], "template ports are expanded")
            d2 = S.device_for(pool, doc, count=4)
            self.assertEqual((d2["count"], d2["inventory"], d2["manufacturer"]), (4, {"item": pool["id"]}, "Shure"))
            self.assertNotIn("short_code", d1)
            self.assertNotIn("count", S.device_for(pool, doc, count=1), "count absent means 1")


class ShelfApi(unittest.TestCase):
    def setUp(self):
        requires("shelf")
        self.users = requires("users")
        self.app = get_app()

    @contextlib.contextmanager
    def env(self):
        with temp_data_dir() as data:
            install_sunday(data, "proj")
            install_project(data, "other", _doc())
            U = self.users
            U.add_user("ada", PW["ada"], role="admin")
            U.add_user("eve", PW["eve"], role="editor")
            U.add_user("vic", PW["vic"], role="viewer")
            U.add_user("pat", PW["pat"], role="viewer", projects={"proj": "editor"})
            U.add_user("sam", PW["sam"], role="editor", projects={"proj": "viewer"})
            yield data

    def req(self, method, path, body=None, user="eve"):
        st, h, b = call(self.app, method, path, body, _h(user))
        return st, h, (jbody(b) if b and h.get("content-type", "").startswith("application/json") else b)

    def test_roles(self):
        with self.env():
            self.assertEqual(self.req("GET", "/api/v2/shelf", user="vic")[0], 200, "global viewer reads the shelf")
            self.assertEqual(self.req("POST", "/api/v2/shelf/items", {"name": "x"}, user="vic")[0], 403)
            self.assertEqual(self.req("POST", "/api/v2/shelf/items", {"name": "x"}, user="pat")[0], 403, "a project override is not a shelf role")
            st, _, it = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "quantity": 3})
            self.assertEqual(st, 201)
            path = "/api/v2/shelf/items/" + it["id"]
            self.assertEqual(self.req("PATCH", path, {"archived": True}, user="vic")[0], 403)
            st, _, out = self.req("PATCH", path, {"archived": True})
            self.assertEqual((st, out["archived"]), (200, True), "editor archives")
            self.assertEqual(self.req("DELETE", path, user="eve")[0], 403, "no purge unless admin")
            self.assertEqual(self.req("DELETE", path, user="ada")[0], 204)
            self.assertEqual(self.req("GET", path, user="vic")[0], 404)
            self.assertEqual(call(self.app, "GET", "/api/v2/shelf", None, {"Accept": "application/json"})[0], 401)

    def test_listing_archived_and_shape(self):
        with self.env():
            _, _, a = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "quantity": 3})
            _, _, b = self.req("POST", "/api/v2/shelf/items", {"name": "Old DI"})
            self.req("PATCH", "/api/v2/shelf/items/" + b["id"], {"archived": True})
            st, _, out = self.req("GET", "/api/v2/shelf", user="vic")
            self.assertEqual([i["id"] for i in out["items"]], [a["id"]])
            self.assertEqual((out["role"], out["totals"]["archived"], out["totals"]["units"]), ("viewer", 1, 3))
            self.assertIn("good", out["conditions"])
            _, _, out = self.req("GET", "/api/v2/shelf?archived=1", user="vic")
            self.assertEqual(sorted(i["id"] for i in out["items"]), sorted([a["id"], b["id"]]))
            _, _, locs = self.req("PUT", "/api/v2/shelf/locations", {"locations": [{"id": "shop", "name": "Shop"}]})
            self.assertEqual(locs["locations"], [{"id": "shop", "name": "Shop"}])
            self.assertEqual(self.req("PUT", "/api/v2/shelf/locations", {"locations": []}, user="vic")[0], 403)

    def test_place_into_project(self):
        with self.env() as data:
            _, _, pool = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "manufacturer": "Shure", "model": "SM58", "kind": "mic", "quantity": 6})
            other_before = (data / "projects" / "other" / "project.json").read_bytes()
            st, h, r = self.req("POST", "/api/v2/projects/proj/shelf/place", {"item": pool["id"], "count": 4, "room": "main"})
            self.assertEqual(st, 201, r)
            self.assertEqual((r["mode"], r["allocation"]["allocated"], r["allocation"]["available"]), ("live", 4, 2))
            self.assertEqual((r["value"]["status"], r["allocation"]["reserved"], r["allocation"]["installed"]), ("planned", 4, 0), "a placement starts reserved")
            self.assertEqual(h["etag"], '"r%d"' % r["revision"])
            _, _, proj = self.req("GET", "/api/v2/projects/proj")
            dev = next(d for d in proj["doc"]["devices"] if d["id"] == r["device"])
            self.assertEqual((dev["count"], dev["inventory"]["item"], dev["room"]), (4, pool["id"], "main"))
            codes = [d.get("short_code") for d in proj["doc"]["devices"] if d.get("short_code")]
            self.assertIn(dev.get("short_code"), codes, "the project assigns the new device its own code")
            self.assertEqual(len(codes), len(set(codes)), "short codes stay unique in the project")
            self.assertEqual((data / "projects" / "other" / "project.json").read_bytes(), other_before, "other projects untouched")
            st, _, err = self.req("POST", "/api/v2/projects/proj/shelf/place", {"item": pool["id"], "count": 3})
            self.assertEqual((st, err["code"], err["details"]["available"]), (409, "over_allocated", 2))
            st, _, r2 = self.req("POST", "/api/v2/projects/proj/shelf/place", {"item": pool["id"], "count": 3, "force": True})
            self.assertEqual((st, r2["allocation"]["conflict"], r2["allocation"]["available"]), (201, "over_allocated", -1))
            self.assertNotEqual(r2["device"], r["device"])
            for bad, code in (({"item": pool["id"], "count": 0}, 400), ({"item": pool["id"], "count": "2"}, 400),
                              ({"item": "it-00000000"}, 404), ({"item": pool["id"], "room": "nope"}, 400),
                              ({"item": pool["id"], "status": "retired"}, 400)):
                with self.subTest(bad=bad):
                    self.assertEqual(self.req("POST", "/api/v2/projects/proj/shelf/place", bad)[0], code)

    def test_undo_and_unassign_keep_wiring(self):
        with self.env():
            _, _, pool = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "quantity": 6})
            place, unassign = "/api/v2/projects/proj/shelf/place", "/api/v2/projects/proj/shelf/unassign"
            _, _, before = self.req("GET", "/api/v2/projects/proj")
            _, _, r = self.req("POST", place, {"item": pool["id"], "count": 4, "room": "main"})
            st, h, out = self.req("POST", unassign, {"device": r["device"], "mode": "remove"})
            self.assertEqual((st, out["mode"], out["value"], out["allocation"]["available"]), (200, "remove", None, 6), out)
            self.assertEqual(out["revision"], r["revision"] + 1, "one revision, not a project restore")
            _, _, after = self.req("GET", "/api/v2/projects/proj")
            self.assertEqual([d["id"] for d in after["doc"]["devices"]], [d["id"] for d in before["doc"]["devices"]])
            self.assertEqual(after["doc"]["cables"], before["doc"]["cables"])

            _, _, r = self.req("POST", place, {"item": pool["id"], "count": 2, "room": "main"})
            src = before["doc"]["devices"][0]["id"]
            cable = {"id": "c-shelf-test", "medium": "analog", "from": {"device": src}, "to": {"device": r["device"]}}
            st, _, ch = self.req("POST", "/api/v2/projects/proj/changes",
                                 {"base_revision": r["revision"], "ops": [{"op": "put", "coll": "cables", "id": cable["id"], "value": cable}]})
            self.assertEqual(st, 200, ch)
            st, _, err = self.req("POST", unassign, {"device": r["device"], "mode": "remove"})
            self.assertEqual((st, err["code"], err["details"]), (409, "device_in_use", {"cables": 1}))
            st, _, out = self.req("POST", unassign, {"device": r["device"]})
            self.assertEqual((st, out["mode"], out["allocation"]["allocated"]), (200, "unlink", 0))
            self.assertNotIn("item", out["value"].get("inventory") or {})
            _, _, now = self.req("GET", "/api/v2/projects/proj")
            self.assertIn(r["device"], [d["id"] for d in now["doc"]["devices"]], "the device stays")
            self.assertIn("c-shelf-test", [c["id"] for c in now["doc"]["cables"]], "its wiring stays")
            self.assertEqual(self.req("POST", unassign, {"device": r["device"]})[2]["code"], "not_linked")
            self.assertEqual(self.req("POST", unassign, {"device": "nope"})[0], 404)
            self.assertEqual(self.req("POST", unassign, {"device": r["device"], "mode": "zap"})[0], 400)
            _, _, r = self.req("POST", place, {"item": pool["id"]})
            self.assertEqual(self.req("POST", unassign, {"device": r["device"]}, user="sam")[0], 403, "viewer on the project")
            self.assertEqual(self.req("POST", unassign, {"device": r["device"]}, user="pat")[0], 200, "editor on the project")

    def test_undo_refuses_a_device_only_a_scene_uses(self):
        with self.env():
            _, _, pool = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "quantity": 6})
            place, unassign = "/api/v2/projects/proj/shelf/place", "/api/v2/projects/proj/shelf/unassign"
            _, _, r = self.req("POST", place, {"item": pool["id"], "count": 1, "room": "main"})
            st, _, sc = self.req("POST", "/api/v2/projects/proj/scenes", {"name": "Show", "activate": True})
            self.assertIn(st, (200, 201), sc)
            sid = (sc.get("scene") or sc)["id"]
            _, _, now = self.req("GET", "/api/v2/projects/proj")
            src = next(d["id"] for d in now["doc"]["devices"] if d["id"] != r["device"])
            cable = {"id": "c-scene-only", "medium": "analog", "from": {"device": src}, "to": {"device": r["device"]}}
            st, _, ch = self.req("POST", "/api/v2/projects/proj/changes",
                                 {"base_revision": now["revision"], "ops": [{"op": "put", "coll": "cables", "id": cable["id"], "value": cable}]})
            self.assertEqual(st, 200, ch)
            st, _, _ = self.req("POST", "/api/v2/projects/proj/scenes/base/activate", {})
            self.assertEqual(st, 200)
            _, _, base = self.req("GET", "/api/v2/projects/proj")
            self.assertNotIn("c-scene-only", [c["id"] for c in base["doc"]["cables"]], "control: only the scene wires it")
            st, _, err = self.req("POST", unassign, {"device": r["device"], "mode": "remove"})
            self.assertEqual((st, err["code"], err["details"]), (409, "device_in_use", {"scenes": 1}), sid)
            st, _, out = self.req("POST", unassign, {"device": r["device"]})
            self.assertEqual((st, out["mode"]), (200, "unlink"), "unlink still works and keeps the scene's wiring")

    def test_place_serialized_draft_locked_and_roles(self):
        with self.env() as data:
            _, _, unit = self.req("POST", "/api/v2/shelf/items", {"name": "ULXD4D #1", "template": "shure-ulxd4d", "serial": "U-1"})
            place = "/api/v2/projects/%s/shelf/place"
            self.assertEqual(self.req("POST", place % "proj", {"item": unit["id"], "count": 2})[2]["code"], "serialized_quantity")
            self.assertEqual(self.req("POST", place % "proj", {"item": unit["id"]}, user="vic")[0], 403)
            self.assertEqual(self.req("POST", place % "proj", {"item": unit["id"]}, user="sam")[0], 403, "project viewer override")
            st, _, r = self.req("POST", place % "proj", {"item": unit["id"]}, user="pat")
            self.assertEqual(st, 201, "project editor override + global viewer shelf access may place")
            self.assertEqual(self.req("POST", place % "other", {"item": unit["id"]}, user="pat")[0], 403)
            st, _, err = self.req("POST", place % "other", {"item": unit["id"]})
            self.assertEqual((st, err["code"]), (409, "double_booked"))
            install_project(data, "rehearsal", _doc(mode="draft"))
            st, _, r = self.req("POST", place % "rehearsal", {"item": unit["id"]})
            self.assertEqual((st, r["mode"], r["allocation"]["allocated"], r["allocation"]["draft"], r["allocation"]["conflict"]), (201, "draft", 1, 1, ""))
            install_project(data, "frozen", dict(_doc(), settings=dict(_doc()["settings"], locked=True)))
            self.assertEqual(self.req("POST", place % "frozen", {"item": unit["id"], "force": True})[0], 423)
            self.req("PATCH", "/api/v2/shelf/items/" + unit["id"], {"archived": True})
            self.assertEqual(self.req("POST", place % "rehearsal", {"item": unit["id"]})[2]["code"], "archived")
            st, _, err = self.req("DELETE", "/api/v2/shelf/items/" + unit["id"], user="ada")
            self.assertEqual((st, err["code"], err["details"]), (409, "in_use", {"units": 2}))

    def test_inaccessible_project_names_never_leak(self):
        with self.env() as data, _without_access("board-retreat"):
            _, _, pool = self.req("POST", "/api/v2/shelf/items", {"name": "SM58", "quantity": 4})
            install_project(data, "board-retreat", _doc(devices=[_placed("retreat-mics", pool["id"], count=3)]))
            for user in ("eve", "vic", "pat"):
                st, _, body = call(self.app, "GET", "/api/v2/shelf", None, _h(user))
                self.assertEqual(st, 200)
                self.assertNotIn(b"board-retreat", body)
                self.assertNotIn(b"retreat-mics", body)
                st, _, body = call(self.app, "GET", "/api/v2/shelf/items/" + pool["id"], None, _h(user))
                self.assertNotIn(b"board-retreat", body)
                self.assertEqual(jbody(body)["allocation"]["hidden"], 3)
            st, _, err = self.req("POST", "/api/v2/projects/proj/shelf/place", {"item": pool["id"], "count": 2})
            self.assertEqual((st, err["details"]["available"]), (409, 1))
            self.assertNotIn("board-retreat", json.dumps(err))
            _, _, out = self.req("GET", "/api/v2/shelf/items/" + pool["id"], user="ada")
            self.assertEqual([d["project"] for d in out["allocation"]["deployments"]], ["board-retreat"], "admins see every project")

    def test_stable_link(self):
        with self.env():
            _, _, it = self.req("POST", "/api/v2/shelf/items", {"name": "SM58"})
            st, h, _ = call(self.app, "GET", "/shelf/" + it["id"], None, basic("vic", PW["vic"]))
            self.assertEqual(st, 302)
            self.assertEqual(h["location"], "/#/other/*/shelf/" + it["id"])
            st, _, _ = call(self.app, "GET", "/shelf/it-00000000", None, basic("vic", PW["vic"]))
            self.assertEqual(st, 404)

    def test_no_login_mode_and_no_migration(self):
        with temp_data_dir() as data:
            pdir = install_sunday(data, "proj")
            before = (pdir / "project.json").read_bytes()
            st, _, out = call(self.app, "GET", "/api/v2/shelf", None, {})
            self.assertEqual((st, jbody(out)["items"], jbody(out)["role"]), (200, [], "admin"))
            self.assertFalse((data / "inventory").exists(), "reading an empty shelf writes nothing")
            self.assertEqual((pdir / "project.json").read_bytes(), before, "existing projects are not migrated")


if __name__ == "__main__":
    unittest.main()
