from __future__ import annotations

import http.client
import json
import threading
import unittest
from unittest import mock

import animus.api  # noqa: F401  (registers every route)
from animus import db, resolver
from animus.http import Handler, Server
from tests import libhelp as h


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = h.open_temp()
        p = mock.patch.object(resolver, "wake")
        p.start()
        self.addCleanup(p.stop)
        h.media(1, episodes=12)

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        c.request(method, path, data, {"Content-Type": "application/json"} if data else {})
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"null")
        c.close()
        return out

    def test_create_progress_undo_delete(self):
        st, ch = self.call("POST", "/api/shows", {"type": "anime", "media_id": 1})
        self.assertEqual(st, 200, ch)
        show = ch["shows"][0]
        self.assertEqual(show["status"], "plan")
        self.assertIn("1", ch["media"])
        eid = show["entries"][0]["id"]
        st, ch = self.call("POST", "/api/progress", {"show_id": show["id"], "set": [{"entry_id": eid, "watched": 3}]})
        self.assertEqual(st, 200, ch)
        self.assertEqual(ch["shows"][0]["entries"][0]["watched"], 3)
        self.assertEqual(ch["event"]["kind"], "started")
        st, lib = self.call("GET", "/api/library?type=anime")
        self.assertEqual(st, 200)
        self.assertEqual([s["id"] for s in lib["shows"]], [show["id"]])
        self.assertEqual(set(lib["resolve"]), {"running", "phase", "done", "total", "error"})
        st, ch = self.call("POST", "/api/undo", {})
        self.assertEqual(st, 200, ch)
        self.assertEqual(ch["shows"][0]["entries"][0]["watched"], 0)
        self.assertFalse(ch["event"]["undoable"])
        st, evs = self.call("GET", "/api/events?since=0&type=anime")
        self.assertEqual([e["kind"] for e in evs], ["add", "started"])
        st, ch = self.call("PATCH", f"/api/shows/{show['id']}", {"rating": 9, "pinned": True})
        self.assertEqual((st, ch["shows"][0]["rating"], ch["shows"][0]["pinned"]), (200, 9, True))
        st, ch = self.call("PATCH", f"/api/entries/{eid}", {"notes": "nice", "counted": False})
        self.assertEqual((st, ch["shows"][0]["entries"][0]["notes"]), (200, "nice"))
        st, ch = self.call("DELETE", f"/api/shows/{show['id']}")
        self.assertEqual((st, ch["removed"]), (200, [show["id"]]))
        st, ids = self.call("GET", "/api/ids")
        self.assertEqual(ids, [])
        st, m = self.call("GET", "/api/media/1")
        self.assertEqual((st, m["id"], m["episodes"]), (200, 1, 12))

    def test_move_merge_match(self):
        st, a = self.call("POST", "/api/shows", {"type": "anime", "title": "A"})
        st, b = self.call("POST", "/api/shows", {"type": "anime", "title": "B"})
        a, b = a["shows"][0], b["shows"][0]
        st, ch = self.call("POST", f"/api/shows/{a['id']}/merge", {"from": b["id"]})
        self.assertEqual((st, ch["removed"]), (200, [b["id"]]))
        eb = ch["shows"][0]["entries"][1]["id"]
        st, ch = self.call("POST", f"/api/entries/{eb}/move", {"to": "new"})
        self.assertEqual(st, 200, ch)
        self.assertEqual(len(ch["shows"]), 2)
        st, ch = self.call("POST", f"/api/entries/{eb}/match", {"media_id": 1})
        self.assertEqual(st, 200, ch)
        self.assertEqual(ch["shows"][0]["entries"][0]["media_id"], 1)
        self.assertTrue(ch["shows"][0]["entries"][0]["match"]["manual"])
        st, ch = self.call("POST", f"/api/entries/{eb}/match", {"ok": True})
        self.assertTrue(ch["shows"][0]["entries"][0]["match"]["ok"])

    def test_not_found(self):
        for method, path, body in [("PATCH", "/api/shows/999", {"rating": 3}), ("DELETE", "/api/shows/999", None),
                                   ("POST", "/api/progress", {"show_id": 999, "set": [{"entry_id": 1, "watched": 1}]}),
                                   ("PATCH", "/api/entries/999", {"notes": ""}), ("POST", "/api/entries/999/move", {"to": "new"}),
                                   ("POST", "/api/shows/999/merge", {"from": 998}), ("GET", "/api/media/999", None)]:
            with self.subTest(path):
                st, out = self.call(method, path, body)
                self.assertEqual(st, 404, out)
                self.assertIn("error", out)

    def test_bad_bodies(self):
        st, ch = self.call("POST", "/api/shows", {"type": "anime", "title": "A"})
        sid, eid = ch["shows"][0]["id"], ch["shows"][0]["entries"][0]["id"]
        for method, path, body in [("POST", "/api/shows", {"type": "film", "title": "x"}),
                                   ("POST", "/api/shows", {"type": "anime"}),
                                   ("POST", "/api/shows", [1, 2]),
                                   ("POST", "/api/progress", {"show_id": sid, "set": "3"}),
                                   ("POST", "/api/progress", {"show_id": sid, "set": [{"entry_id": eid, "watched": "x"}]}),
                                   ("PATCH", f"/api/shows/{sid}", {"rating": 11}),
                                   ("PATCH", f"/api/shows/{sid}", {"override": "maybe"}),
                                   ("PATCH", f"/api/shows/{sid}", {"color": "red"}),
                                   ("PATCH", f"/api/entries/{eid}", {"watched": 3}),
                                   ("POST", f"/api/entries/{eid}/move", {"to": "elsewhere"}),
                                   ("POST", f"/api/entries/{eid}/match", {}),
                                   ("GET", "/api/library?type=books", None)]:
            with self.subTest(f"{method} {path} {body}"):
                st, out = self.call(method, path, body)
                self.assertEqual(st, 400, out)
        st, out = self.call("POST", "/api/progress", raw=b"{not json")
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
