from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

import animus.api  # noqa: F401
from animus import db, friends, settings
from animus import http as router


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.open_db(os.path.join(self.tmp.name, "animus.db"))

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def put(self, body):
        return router.dispatch(router.Request("PUT", "/api/settings", {}, {}, {}, json.dumps(body).encode()))

    def get(self):
        resp = router.dispatch(router.Request("GET", "/api/settings", {}, {}, {}, b""))
        return json.loads(resp.body)

    def test_default(self):
        self.assertEqual(self.get(), {"search": ""})

    def test_site_urls(self):
        for key in ("search", "msearch"):
            self.assertEqual(self.put({key: "  https://example.com/search?q={q} "}).status, 200)
            self.assertEqual(self.get()[key], "https://example.com/search?q={q}")
            self.assertEqual(self.put({key: "http://x.test/"}).status, 200)
            self.assertEqual(self.put({key: ""}).status, 200)
            self.assertEqual(self.get()[key], "")
            for bad in ("ftp://x.test/", "javascript:alert(1)", "example.com"):
                resp = self.put({key: bad})
                self.assertEqual(resp.status, 400, bad)
                self.assertEqual(json.loads(resp.body), {"error": "the site must be an http(s) address"})
            self.assertEqual(self.get()[key], "")

    def test_me_is_cut_and_wakes_relay(self):
        friends.relay_state["wake"].clear()
        self.put({"me": "  " + "x" * 50 + " "})
        self.assertEqual(self.get()["me"], "x" * 40)
        self.assertTrue(friends.relay_state["wake"].is_set())

    def test_bools(self):
        self.put({"autoupdate": 0, "lookPick": "yes"})
        s = self.get()
        self.assertIs(s["autoupdate"], False)
        self.assertIs(s["lookPick"], True)

    def test_theme(self):
        self.put({"theme": {"title": "T" * 300, "h": 400.5, "s": 150, "art": "/api/img?url=https%3A%2F%2Fx"}})
        t = self.get()["theme"]
        self.assertEqual((len(t["title"]), t["h"], t["s"]), (200, 40.5, 100))
        self.assertEqual(t["art"], "/api/img?url=https%3A%2F%2Fx")
        self.put({"theme": {"title": "a", "h": -30, "s": -5, "art": "https://evil.test/x.jpg"}})
        t = self.get()["theme"]
        self.assertEqual((t["h"], t["s"]), (330, 0))
        self.assertNotIn("art", t)
        self.put({"theme": {"title": "a", "h": 1, "s": 1, "art": "/api/" + "a" * 2000}})
        self.assertEqual(len(self.get()["theme"]["art"]), 1000)
        self.put({"theme": None})
        self.assertIsNone(self.get()["theme"])
        self.assertEqual(self.put({"theme": {"title": "a"}}).status, 400)
        self.assertEqual(self.put({"theme": {"title": "a", "h": "x", "s": 1}}).status, 400)

    def test_look_layout_lang(self):
        for v, want in (("neon", "neon"), ("paper", "paper"), ("retro", "retro"), ("gold", ""), (None, "")):
            self.put({"look": v})
            self.assertEqual(self.get()["look"], want)
        for v, want in (("full", "full"), ("wide", "wide"), ("compact", "wide"), ("huge", "wide")):
            self.put({"layout": v})
            self.assertEqual(self.get()["layout"], want)
        for v, want in (("jp", "jp"), ("ro", "ro"), ("en", "en"), ("de", "en")):
            self.put({"titleLang": v})
            self.assertEqual(self.get()["titleLang"], want)

    def test_only_present_keys_change_and_unknown_ignored(self):
        self.put({"search": "https://a.test/", "me": "Sam"})
        self.put({"me": "Kim", "relay": "https://evil.test", "relay_id": "x"})
        s = self.get()
        self.assertEqual((s["search"], s["me"]), ("https://a.test/", "Kim"))
        self.assertNotIn("relay", s)
        self.assertNotIn("relay_id", s)

    def test_bad_body(self):
        self.assertEqual(self.put(["search"]).status, 400)
        resp = router.dispatch(router.Request("PUT", "/api/settings", {}, {}, {}, b"{nope"))
        self.assertEqual(resp.status, 400)

    def test_relay_key_hidden(self):
        db.put_setting("relay_id", "abc")
        db.put_setting("relay_key", "secret")
        s = settings.get_settings()
        self.assertEqual(s["relay_id"], "abc")
        self.assertNotIn("relay_key", s)

    def test_bad_value_saves_nothing(self):
        self.put({"me": "Sam"})
        self.assertEqual(self.put({"me": "Kim", "search": "ftp://x"}).status, 400)
        self.assertEqual(self.get()["me"], "Sam")


if __name__ == "__main__":
    unittest.main()
