from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import animus.api  # noqa: F401
from animus import db, friends
from animus import http as router

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A recs file as 1.x 1.6.1 writes it (export_recs, indent 1).
V1_DOC = {"app": "animus-recs", "v": 1, "from": "Demo", "items": [
    {"name": "Frieren", "id": 154587, "year": 2023, "rating": "10", "cover": "https://s4.anilist.co/file/a/bx154587.jpg"},
    {"name": "Some show AniList lacks", "id": None, "year": None, "rating": "", "cover": ""},
    {"name": "Spy x Family", "id": 140960, "year": 2022, "rating": "8", "cover": "https://s4.anilist.co/file/b/bx140960.jpg"}]}


def add_show(c, title, rec=1, rating=None, root=None, type_="anime", added=0):
    now = int(time.time())
    c.execute("INSERT INTO shows(type, title, root_media, rec, rating, added_at, updated_at) VALUES(?,?,?,?,?,?,?)",
              (type_, title, root, rec, rating, now + added, now))


class RecsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.open_db(os.path.join(self.tmp.name, "animus.db"))

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def call(self, method, path, body=b""):
        resp = router.dispatch(router.Request(method, path, {}, {}, {}, body))
        return resp.status, resp

    def test_import_v1_doc(self):
        status, resp = self.call("POST", "/api/recs/import", json.dumps(V1_DOC).encode())
        self.assertEqual((status, json.loads(resp.body)), (200, {"from": "Demo", "count": 3}))
        fr = friends.list_friends()
        self.assertEqual(len(fr), 1)
        self.assertEqual((fr[0]["from"], fr[0]["live"]), ("Demo", False))
        self.assertEqual(fr[0]["items"], V1_DOC["items"])

    def test_import_cleans_untrusted(self):
        doc = {"app": "animus-recs", "from": "  " + "N" * 60, "items": [
            {"name": "  ", "id": 1}, {"name": "x" * 300, "id": "12", "year": 2020.5, "rating": "11", "cover": "javascript:x"},
            {"name": "ok", "id": True, "rating": 7.9, "cover": "http://a.test/c.jpg"}, "junk"] + [{"name": f"n{i}"} for i in range(400)]}
        who, count = friends.import_recs(doc)
        self.assertEqual(who, "N" * 40)
        items = friends.list_friends()[0]["items"]
        self.assertEqual(items[0], {"name": "x" * 200, "id": None, "year": None, "rating": "", "cover": ""})
        self.assertEqual(items[1], {"name": "ok", "id": None, "year": None, "rating": "7", "cover": "http://a.test/c.jpg"})
        self.assertEqual(count, len(items))
        self.assertLessEqual(count, 300)
        for bad in ({"app": "other", "items": []}, {"app": "animus-recs", "items": {}}, [], "x"):
            with self.assertRaisesRegex(ValueError, "isn't an Animus recommendations file"):
                friends.import_recs(bad)
        status, resp = self.call("POST", "/api/recs/import", b"not json")
        self.assertEqual(status, 400)

    def test_import_replaces_case_insensitive_and_by_code(self):
        friends.import_recs(dict(V1_DOC, **{"from": "sam"}))
        friends.import_recs(dict(V1_DOC, **{"from": "Kim"}), code="c" * 22)
        friends.import_recs(dict(V1_DOC, **{"from": "SAM", "items": V1_DOC["items"][:1]}))
        friends.import_recs(dict(V1_DOC, **{"from": "Kimberly"}), code="c" * 22)   # same code, new name
        names = {f["from"]: f for f in friends.list_friends()}
        self.assertEqual(set(names), {"SAM", "Kimberly"})
        self.assertEqual(len(names["SAM"]["items"]), 1)
        self.assertTrue(names["Kimberly"]["live"])
        self.assertEqual(self.call("POST", "/api/friends/remove", json.dumps({"from": "sam"}).encode())[0], 200)
        self.assertEqual([f["from"] for f in friends.list_friends()], ["Kimberly"])

    def test_too_big(self):
        status, resp = self.call("POST", "/api/recs/import", b" " * 5_000_001)
        self.assertEqual((status, json.loads(resp.body)), (400, {"error": "that file is too big"}))

    def test_export_shape_and_round_trip(self):
        db.put_setting("me", "Josh Ü")
        with db.tx() as c:
            c.execute("INSERT INTO media(id, type, year, cover_url) VALUES(154587, 'ANIME', 2023, 'https://s4.anilist.co/f.jpg')")
            add_show(c, "Frieren", rating=10, root=154587, added=1)
            add_show(c, "Unmatched one", rating=None, added=2)
            add_show(c, "Not recommended", rec=0, root=154587, added=3)
            add_show(c, "A manga", type_="manga", added=4)
        me, doc = friends.export_recs()
        self.assertEqual(me, "Josh Ü")
        self.assertEqual(doc, {"app": "animus-recs", "v": 1, "from": "Josh Ü", "items": [
            {"name": "Frieren", "id": 154587, "year": 2023, "rating": "10", "cover": "https://s4.anilist.co/f.jpg"},
            {"name": "Unmatched one", "id": None, "year": None, "rating": "", "cover": ""}]})
        status, resp = self.call("GET", "/api/recs/export")
        self.assertEqual(status, 200)
        self.assertEqual(resp.headers["Content-Disposition"], 'attachment; filename="animus-recs-Josh.json"')
        self.assertEqual(json.loads(resp.body), doc)
        who, count = friends.import_recs(json.loads(resp.body))   # a friend on 2.0 (or 1.x) reads it
        self.assertEqual((who, count), ("Josh Ü", 2))
        self.assertEqual(friends.list_friends()[0]["items"], doc["items"])

    def test_export_looks_up_missing_cover_once(self):
        with db.tx() as c:
            c.execute("INSERT INTO media(id, type) VALUES(5, 'ANIME')")
            add_show(c, "No cover yet", root=5)
        with mock.patch.object(friends.anilist, "gql", side_effect=RuntimeError("down")):
            self.assertEqual(friends.export_recs()[1]["items"][0]["cover"], "")
        with mock.patch.object(friends.anilist, "gql", return_value={"coverImage": {"large": "https://x.test/5.jpg"}}) as g:
            self.assertEqual(friends.export_recs()[1]["items"][0]["cover"], "https://x.test/5.jpg")
            self.assertEqual(friends.export_recs()[1]["items"][0]["cover"], "https://x.test/5.jpg")   # saved: no new call
        g.assert_called_once()
        self.assertFalse(g.call_args.kwargs.get("background"))
        self.assertEqual(db.conn().execute("SELECT cover_url FROM media WHERE id = 5").fetchone()[0], "https://x.test/5.jpg")

    def test_relay_push_looks_up_covers_in_the_background(self):
        with db.tx() as c:
            c.execute("INSERT INTO media(id, type) VALUES(6, 'ANIME')")
            add_show(c, "No cover either", root=6)
        friends._cover_misses.clear()
        with mock.patch.object(friends.anilist, "gql", side_effect=RuntimeError("down")) as g:
            friends.export_recs(background=True)
            friends.export_recs(background=True)   # a miss is asked once per run
        g.assert_called_once()
        self.assertTrue(g.call_args.kwargs["background"])


def load_mock_relay():
    spec = importlib.util.spec_from_file_location("mock_relay", os.path.join(HERE, "relay", "mock_relay.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.open_db(os.path.join(self.tmp.name, "animus.db"))
        self.relay = load_mock_relay()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.relay.H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        env = mock.patch.dict(os.environ, {"ANIMUS_RELAY": f"http://127.0.0.1:{self.srv.server_address[1]}/"})
        env.start()
        self.addCleanup(env.stop)
        friends.relay_state.update(err="", pushed=0, hash="")
        with db.tx() as c:
            add_show(c, "Frieren", rating=9)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        db.close()
        self.tmp.cleanup()

    def post(self, path, body):
        resp = router.dispatch(router.Request("POST", path, {}, {}, {}, json.dumps(body).encode()))
        return resp.status, json.loads(resp.body)

    def test_share_needs_name(self):
        status, body = self.post("/api/relay/share", {"on": True})
        self.assertEqual((status, body["error"]), (400, "set your name first, so friends can see who is sharing"))
        self.assertFalse(friends.relay_status()["sharing"])

    def test_share_follow_sync_stop(self):
        db.put_setting("me", "Sam")
        status, st = self.post("/api/relay/share", {"on": True})
        self.assertEqual(status, 200)
        self.assertTrue(st["sharing"] and st["ready"])
        self.assertTrue(st["code"].startswith("animus:"))
        rid = st["code"][7:]
        self.assertIn(rid, self.relay.store)
        self.assertEqual(json.loads(self.relay.store[rid][1])["items"][0]["name"], "Frieren")
        self.assertGreater(st["pushed"], 0)

        status, body = self.post("/api/relay/follow", {"code": st["code"]})
        self.assertEqual((status, body["error"]), (400, "that's your own code"))
        self.assertEqual(self.post("/api/relay/follow", {"code": "nope"})[1]["error"], "that doesn't look like an Animus share code")
        self.assertEqual(self.post("/api/relay/follow", {"code": "animus:" + "z" * 22})[1]["error"],
                         "nobody is sharing with that code (they may have turned it off)")

        # a friend shares; I follow by code (spaces and a capitalised prefix are fine)
        fid = "f" * 22
        self.relay.store[fid] = ("k", json.dumps(dict(V1_DOC, **{"from": "Kim"})).encode())
        status, body = self.post("/api/relay/follow", {"code": " Animus: " + fid})
        self.assertEqual((status, body), (200, {"from": "Kim", "count": 3}))
        self.assertTrue(friends.list_friends()[0]["live"])

        # they change their list; sync reads it again and pushes mine when it changed
        self.relay.store[fid] = ("k", json.dumps(dict(V1_DOC, **{"from": "Kim", "items": V1_DOC["items"][:1]})).encode())
        with db.tx() as c:
            add_show(c, "Spy x Family", rating=8, added=5)
        status, body = self.post("/api/relay/sync", {})
        self.assertEqual((status, body), (200, {"updated": 1, "problems": []}))
        self.assertEqual(len(friends.list_friends()[0]["items"]), 1)
        self.assertEqual(len(json.loads(self.relay.store[rid][1])["items"]), 2)

        # a friend who stopped sharing shows up as a problem
        del self.relay.store[fid]
        status, body = self.post("/api/relay/sync", {})
        self.assertEqual(body["problems"], ["Kim: nobody is sharing with that code (they may have turned it off)"])

        # stop: the relay forgets my list and the code is dropped
        status, st = self.post("/api/relay/share", {"on": False})
        self.assertEqual((st["sharing"], st["code"]), (False, ""))
        self.assertNotIn(rid, self.relay.store)
        self.assertIsNone(db.setting("relay_id"))

    def test_reset_gives_new_code(self):
        db.put_setting("me", "Sam")
        old = self.post("/api/relay/share", {"on": True})[1]["code"]
        new = self.post("/api/relay/share", {"on": True, "reset": True})[1]["code"]
        self.assertNotEqual(old, new)
        self.assertNotIn(old[7:], self.relay.store)
        self.assertIn(new[7:], self.relay.store)

    def test_only_the_relay_loop_pushes_in_the_background(self):
        db.put_setting("me", "Josh")
        real = friends.export_recs
        seen = []

        def spy(background=False):
            seen.append(background)
            return real(background=background)
        with mock.patch.object(friends, "export_recs", spy):
            self.assertEqual(self.post("/api/relay/share", {"on": True})[0], 200)
            self.assertEqual(self.post("/api/relay/sync", {})[0], 200)
            self.assertEqual(seen, [False, False])   # a click on the page doesn't wait on background AniList tries
            friends.relay_state["hash"] = ""
            with mock.patch.object(friends.relay_state["wake"], "wait", side_effect=[False, KeyboardInterrupt]), \
                    mock.patch.object(friends, "relay_refresh", return_value=(0, [])):
                with self.assertRaises(KeyboardInterrupt):
                    friends.relay_loop()
        self.assertEqual(seen[-1], True)

    def test_push_skips_unchanged(self):
        db.put_setting("me", "Sam")
        self.post("/api/relay/share", {"on": True})
        self.assertFalse(friends.relay_push())
        self.assertTrue(friends.relay_push(force=True))

    def test_unreachable(self):
        db.put_setting("me", "Sam")
        with mock.patch.dict(os.environ, {"ANIMUS_RELAY": "http://127.0.0.1:9"}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            status, body = self.post("/api/relay/share", {"on": True})
        self.assertIn("sharing service unreachable", out.getvalue())
        self.assertEqual(status, 400)
        self.assertTrue(body["error"].startswith("couldn't reach the sharing service: "))
        self.assertFalse(friends.relay_status()["sharing"])   # turned back off

    def test_wake(self):
        friends.relay_state["wake"].clear()
        friends.wake()
        self.assertTrue(friends.relay_state["wake"].is_set())


if __name__ == "__main__":
    unittest.main()
