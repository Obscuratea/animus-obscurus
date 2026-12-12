from __future__ import annotations

import http.client
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from unittest import mock

import animus.api  # noqa: F401  (registers the system routes)
from animus import VERSION, db, http as router
from animus.api import system


@router.route("GET", "/test-http/<int:n>")
def _int(req):
    return {"n": req.params["n"], "q": req.query}


@router.route("GET", "/test-http/name/<name>")
def _str(req):
    return {"name": req.params["name"]}


@router.route("GET", "/test-http/files/<path:rest>")
def _path(req):
    return {"rest": req.params["rest"]}


@router.route("POST", "/test-http/echo")
def _echo(req):
    return {"body": req.json()}


@router.route("GET", "/test-http/refuse")
def _refuse(req):
    raise router.ApiError(409, "That show is already on your list.")


@router.route("GET", "/test-http/value")
def _value(req):
    raise ValueError("bad number")


@router.route("GET", "/test-http/boom")
def _boom(req):
    raise RuntimeError("AniList is busy, try again in a minute")


@router.route("POST", "/test-http/boom")
def _boom_post(req):
    raise RuntimeError("nope")


class Patterns(unittest.TestCase):
    def test_compile(self):
        rx, conv = router._compile("/api/shows/<int:id>/merge")
        self.assertEqual(rx.match("/api/shows/12/merge").group("id"), "12")
        self.assertIsNone(rx.match("/api/shows/x/merge"))
        self.assertIs(conv["id"], int)
        rx, _ = router._compile("/api/a.b/<name>")
        self.assertIsNone(rx.match("/api/aXb/q"))   # literal parts are escaped
        self.assertIsNone(rx.match("/api/a.b/q/r"))   # <name> is one segment
        rx, _ = router._compile("/web/<path:rest>")
        self.assertEqual(rx.match("/web/js/views/list.js").group("rest"), "js/views/list.js")


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.tmp.name
        for d in ("web/js", "assets"):
            os.makedirs(os.path.join(root, d))
        for name, text in (("secret.png", "no"), ("web/index.html", "<p>page"), ("web/js/app.js", "x=1"),
                           ("assets/mascot.png", "png")):
            with open(os.path.join(root, name), "w") as f:
                f.write(text)
        cls.patches = [mock.patch.object(system, "WEB", os.path.join(root, "web")),
                       mock.patch.object(system, "ASSETS", os.path.join(root, "assets"))]
        for p in cls.patches:
            p.start()
        db.open_db(os.path.join(root, "animus.db"))
        cls.server = router.Server(("127.0.0.1", 0), router.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for p in cls.patches:
            p.stop()
        db.close()
        cls.tmp.cleanup()

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest(method, path, skip_accept_encoding=True)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        if body is not None and "Content-Length" not in (headers or {}):
            c.putheader("Content-Length", str(len(body)))
        c.endheaders(body)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict(r.getheaders()), data

    def json(self, method, path, body=None, headers=None):
        status, h, data = self.call(method, path, body, headers)
        return status, json.loads(data)

    def test_params_and_query(self):
        self.assertEqual(self.json("GET", "/test-http/7?x=1&x=2&y="), (200, {"n": 7, "q": {"x": "1", "y": ""}}))
        self.assertEqual(self.json("GET", "/test-http/name/abc"), (200, {"name": "abc"}))
        self.assertEqual(self.json("GET", "/test-http/files/a/b.js"), (200, {"rest": "a/b.js"}))
        self.assertEqual(self.json("POST", "/test-http/echo", b'{"a": 1}'), (200, {"body": {"a": 1}}))
        self.assertEqual(self.json("POST", "/test-http/echo", b""), (200, {"body": {}}))

    def test_json_headers(self):
        status, h, _ = self.call("GET", "/api/about")
        self.assertEqual((status, h["Content-Type"], h["Cache-Control"]), (200, "application/json", "no-store"))

    def test_errors(self):
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.json("GET", "/test-http/refuse"), (409, {"error": "That show is already on your list."}))
            self.assertEqual(self.json("GET", "/test-http/value"), (400, {"error": "bad request"}))
            self.assertEqual(self.json("GET", "/test-http/boom"), (503, {"error": "AniList is busy, try again in a minute"}))
            self.assertEqual(self.json("POST", "/test-http/boom"), (400, {"error": "nope"}))
            self.assertEqual(self.json("POST", "/test-http/echo", b"{bad"), (400, {"error": "bad request"}))
        self.assertIn("ValueError: bad number", err.getvalue())   # tracebacks still reach the console
        self.assertIn("RuntimeError: nope", err.getvalue())
        self.assertEqual(self.json("GET", "/api/nothing-here"), (404, {"error": "not found"}))
        self.assertEqual(self.json("DELETE", "/api/about"), (404, {"error": "not found"}))
        self.assertEqual(self.json("GET", "/test-http/x"), (404, {"error": "not found"}))

    def test_bad_content_length(self):
        self.assertEqual(self.json("POST", "/test-http/echo", b"{}", {"Content-Length": "abc"}), (400, {"error": "bad request"}))
        self.assertEqual(self.json("POST", "/test-http/echo", b"{}", {"Content-Length": "-4"}), (400, {"error": "bad request"}))

    def test_body_over_the_cap_is_refused_unread(self):
        st, body = self.json("POST", "/test-http/echo", b"{}", {"Content-Length": str(300 * 1024 * 1024)})
        self.assertEqual((st, body), (413, {"error": "That file is too big."}))

    def test_about_and_status(self):
        self.assertEqual(self.json("GET", "/api/about?x=1"), (200, {"version": VERSION}))
        status, body = self.json("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(body["resolve"]["running"], False)
        self.assertIsNone(body["migration"])

    def test_static_files(self):
        status, h, data = self.call("GET", "/")
        self.assertEqual((status, data, h["Content-Type"]), (200, b"<p>page", "text/html; charset=utf-8"))
        status, h, data = self.call("GET", "/web/js/app.js")
        self.assertEqual((status, data, h["Content-Type"], h["Cache-Control"]),
                         (200, b"x=1", "text/javascript; charset=utf-8", "no-cache"))
        status, h, data = self.call("GET", "/assets/mascot.png")
        self.assertEqual((status, data, h["Content-Type"]), (200, b"png", "image/png"))
        self.assertEqual(self.json("GET", "/api/mascots"), (200, ["mascot.png"]))

    def test_traversal_refused(self):
        for path in ("/web/../secret.png", "/web/%2e%2e/secret.png", "/web/js/../../secret.png", "/web/%2e%2e%2fsecret.png",
                     "/assets/../secret.png", "/assets/%2e%2e/secret.png", "/assets/..%2fsecret.png"):
            with self.subTest(path):
                status, _, data = self.call("GET", path)
                self.assertEqual(status, 404)
                self.assertNotEqual(data, b"no")


if __name__ == "__main__":
    unittest.main()
