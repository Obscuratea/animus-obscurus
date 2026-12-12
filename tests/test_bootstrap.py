from __future__ import annotations

import http.client
import importlib.util
import json
import os
import shutil
import socket
import tempfile
import unittest
from unittest import mock

from tests import test_updater as tu

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_server():
    spec = importlib.util.spec_from_file_location("animus_server_under_test", os.path.join(HERE, "server.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def get(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", path)
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, body


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "Animus Obscurus")
        # What a 1.x install holds after its updater put in 2.0's server.py and stub page: only UPDATE_FILES are new.
        os.makedirs(self.root)
        shutil.copy(os.path.join(HERE, "server.py"), os.path.join(self.root, "server.py"))
        shutil.copy(os.path.join(HERE, "index.html"), os.path.join(self.root, "index.html"))
        tu.write(self.root, "template/Anime Watch List.xlsx", "xlsx")
        tu.write(self.root, "CHANGELOG.txt", "## 2.0.0\n")
        for rel, text in (("server.py", 'VERSION = "1.6.1"\n'), ("index.html", "1.x page")):
            tu.write(self.root, ".update-backup/" + rel, text)
        tu.write(self.root, "data/Anime Watch List.xlsx", "my 1.x list")
        tu.write(self.root, "data/settings.json", '{"search": ""}')
        self.server = load_server()
        self.release = None

    def tearDown(self):
        if self.release:
            self.release.close()
        self.tmp.cleanup()

    def test_installs_and_starts_app(self):
        self.release = tu.FakeRelease(tu.make_zip("2.0.0"), version="2.0.0")
        port = free_port()
        data_before = {k: v for k, v in tu.snapshot(self.root).items() if k.startswith("data")}
        self.assertFalse(self.server.have_app(self.root))
        with mock.patch.dict(os.environ, {"ANIMUS_UPDATE_API": self.release.api}), \
                mock.patch("animus.app.main") as app_main:
            self.server.main([str(port)], root=self.root)
        app_main.assert_called_once_with([str(port)])
        self.assertTrue(self.server.have_app(self.root))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "animus", "app.py")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "web", "js", "app.js")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".update-new")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "web", "tests")))
        self.assertEqual({k: v for k, v in tu.snapshot(self.root).items() if k.startswith("data")}, data_before)
        self.assertEqual(tu.read(self.root, ".update-backup/server.py"), 'VERSION = "1.6.1"\n')   # kept for going back
        with self.assertRaises(OSError):   # the progress page let go of the port for the real app
            get(port, "/")

    def test_present_app_starts_without_download(self):
        tu.write(self.root, "animus/__init__.py", "")
        tu.write(self.root, "web/index.html", "")
        with mock.patch.dict(os.environ, {"ANIMUS_UPDATE_API": "http://127.0.0.1:9/none"}), \
                mock.patch.object(self.server, "Bootstrap") as boot:
            self.assertTrue(self.server.ensure_app_files(self.root, []))
        boot.assert_not_called()

    def test_unreachable_release_shows_reason(self):
        port = free_port()
        boot = self.server.Bootstrap(self.root, port, api="http://127.0.0.1:9/none")
        boot.open()
        try:
            status, body = get(port, "/api/about")
            self.assertEqual(status, 503)
            self.assertFalse(boot.install())
            status, body = get(port, "/api/about")
            self.assertEqual(status, 503)
            self.assertIn("couldn't reach GitHub", json.loads(body)["error"])
            status, body = get(port, "/")
            page = body.decode()
            self.assertEqual(status, 200)
            self.assertIn("couldn't reach GitHub", page)
            self.assertIn("https://github.com/Obscuratea/animus-obscurus/releases", page)
            self.assertNotIn('http-equiv="refresh"', page)   # nothing will change by itself now
        finally:
            boot.close()
        self.assertFalse(self.server.have_app(self.root))
        self.assertEqual(tu.read(self.root, "data/Anime Watch List.xlsx"), "my 1.x list")

    def test_progress_page_refreshes(self):
        port = free_port()
        boot = self.server.Bootstrap(self.root, port)
        boot.open()
        try:
            status, body = get(port, "/")
        finally:
            boot.close()
        self.assertEqual(status, 200)
        self.assertIn("Finishing the update", body.decode())
        self.assertIn('http-equiv="refresh" content="2"', body.decode())

    def test_bad_checksum_installs_nothing(self):
        self.release = tu.FakeRelease(tu.make_zip("2.0.0"), version="2.0.0", sha="0" * 64)
        boot = self.server.Bootstrap(self.root, free_port(), api=self.release.api)
        with mock.patch.dict(os.environ, {"ANIMUS_UPDATE_API": self.release.api}):
            self.assertFalse(boot.install())
        self.assertIn("checksum", boot.error)
        self.assertFalse(os.path.exists(os.path.join(self.root, "animus")))

    def test_1x_updater_accepts_this_server(self):
        # 1.x compiles the new server.py and reads VERSION with this regex
        import re
        with open(os.path.join(HERE, "server.py"), "rb") as f:
            src = f.read()
        compile(src, "server.py", "exec")
        self.assertEqual(re.search(rb'^VERSION = "([^"]+)"', src, re.M).group(1), b"2.0.0")


if __name__ == "__main__":
    unittest.main()
