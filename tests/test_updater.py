from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from animus import db, updater
from animus import VERSION

CUR = VERSION   # this app
NEXT = ".".join(VERSION.split(".")[:2] + [str(int(VERSION.split(".")[2]) + 1)])   # a newer release

TOP = "Animus Obscurus"


def make_zip(version=NEXT, extra=None, drop=()):
    """An Update zip like build_windows.py makes; `extra` adds or replaces files, `drop` leaves some out."""
    files = {
        "server.py": f'VERSION = "{version}"\nprint("new server")\n',
        "index.html": "<!DOCTYPE html><title>stub</title><!--STATUS-->",
        "animus/__init__.py": f'VERSION = "{version}"\n',
        "animus/app.py": "def main(argv):\n    return argv\n",
        "animus/api/__init__.py": "",
        "web/index.html": "<!DOCTYPE html><title>new page</title>",
        "web/js/app.js": "export {}\n",
        "web/tests/model.test.mjs": "// not shipped\n",
        "template/Anime Watch List.xlsx": "xlsx",
        "CHANGELOG.txt": f"## {version}\n- new\n",
        "UPDATE.txt": "how to update\n",
        "data/settings.json": "{}",
    }
    files.update(extra or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for rel, text in files.items():
            if rel not in drop:
                z.writestr(f"{TOP}/{rel}", text)
    return buf.getvalue()


class FakeRelease:
    """GitHub's "latest release" answer and its two assets, served on 127.0.0.1."""

    def __init__(self, blob, version=NEXT, sha=None):
        self.files = {"/zip": blob, "/zip.sha256": ((sha or hashlib.sha256(blob).hexdigest()) + "\n").encode()}
        self.version = version
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                base = f"http://127.0.0.1:{fake.port}"
                name = f"Animus-Obscurus-Update-v{fake.version}.zip"
                if self.path == "/release":
                    body = json.dumps({"tag_name": "v" + fake.version, "body": "notes here", "assets": [
                        {"name": name, "browser_download_url": base + "/zip"},
                        {"name": name + ".sha256", "browser_download_url": base + "/zip.sha256"}]}).encode()
                elif self.path in fake.files:
                    body = fake.files[self.path]
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        self.api = f"http://127.0.0.1:{self.port}/release"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def write(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(root, rel):
    with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
        return f.read()


def snapshot(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def installed_v2(root):
    """An app folder of this version with a portable data folder beside it."""
    write(root, "server.py", f'VERSION = "{CUR}"\n')
    write(root, "index.html", "old stub")
    write(root, "animus/__init__.py", f'VERSION = "{CUR}"\n')
    write(root, "animus/old_module.py", "x = 1\n")
    write(root, "web/index.html", "old page")
    write(root, "template/Anime Watch List.xlsx", "old xlsx")
    write(root, "CHANGELOG.txt", f"## {CUR}\n")
    write(root, "portable", "")
    write(root, "data/animus.db", "my list")
    write(root, "data/covers/1.jpg", "img")


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "app")
        installed_v2(self.root)
        db.open_db(os.path.join(self.tmp.name, "db", "animus.db"))
        self.release = None

    def tearDown(self):
        if self.release:
            self.release.close()
        db.close()
        self.tmp.cleanup()

    def serve(self, blob, **kw):
        self.release = FakeRelease(blob, **kw)
        env = mock.patch.dict(os.environ, {"ANIMUS_UPDATE_API": self.release.api})
        env.start()
        self.addCleanup(env.stop)
        updater.check_update()

    def test_check_reports_the_release(self):
        self.serve(make_zip())
        info = updater.update_info()
        self.assertTrue(info["available"])
        self.assertEqual((info["current"], info["latest"], info["notes"], info["error"]), (CUR, NEXT, "notes here", ""))
        self.assertTrue(info["auto"])

    def test_unreachable_release(self):
        with mock.patch.dict(os.environ, {"ANIMUS_UPDATE_API": "http://127.0.0.1:9/none"}):
            updater.check_update()
        info = updater.update_info()
        self.assertFalse(info["available"])
        self.assertEqual(info["error"], "couldn't reach GitHub")

    def test_installs_whole_app(self):
        self.serve(make_zip())
        data_before = {k: v for k, v in snapshot(self.root).items() if k.startswith("data")}
        self.assertEqual(updater.apply_update(self.root), NEXT)
        self.assertIn("new server", read(self.root, "server.py"))
        self.assertEqual(read(self.root, "web/index.html"), "<!DOCTYPE html><title>new page</title>")
        self.assertTrue(os.path.exists(os.path.join(self.root, "animus", "app.py")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "animus", "old_module.py")))   # whole folder swapped
        self.assertFalse(os.path.exists(os.path.join(self.root, "web", "tests")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "UPDATE.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".update-new")))
        self.assertEqual(read(self.root, ".update-backup/animus/old_module.py"), "x = 1\n")
        self.assertEqual(read(self.root, ".update-backup/server.py"), f'VERSION = "{CUR}"\n')
        self.assertEqual({k: v for k, v in snapshot(self.root).items() if k.startswith("data")}, data_before)
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "settings.json")))   # the zip's data/ is ignored

    def assert_unchanged(self, before):
        after = snapshot(self.root)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith(".update-backup")}, before)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".update-new")))

    def test_checksum_mismatch_changes_nothing(self):
        self.serve(make_zip(), sha="0" * 64)
        before = snapshot(self.root)
        with self.assertRaisesRegex(ValueError, "didn't match its checksum"):
            updater.apply_update(self.root)
        self.assert_unchanged(before)

    def test_broken_py_changes_nothing(self):
        self.serve(make_zip(extra={"animus/broken.py": "def oops(:\n"}))
        before = snapshot(self.root)
        with self.assertRaisesRegex(ValueError, r"broken file \(animus/broken.py\)"):
            updater.apply_update(self.root)
        self.assert_unchanged(before)

    def test_not_an_update(self):
        self.serve(make_zip(drop=("animus/__init__.py",)))
        before = snapshot(self.root)
        with self.assertRaisesRegex(ValueError, "isn't an Animus update"):
            updater.apply_update(self.root)
        self.assert_unchanged(before)

    def test_not_newer(self):
        self.serve(make_zip(extra={"server.py": 'VERSION = "1.9.0"\n'}))
        before = snapshot(self.root)
        with self.assertRaisesRegex(ValueError, "isn't newer"):
            updater.apply_update(self.root)
        self.assert_unchanged(before)

    def test_failure_mid_swap_rolls_back(self):
        self.serve(make_zip())
        before = snapshot(self.root)
        real, calls = updater._move, []

        def flaky(src, dst):
            calls.append(src)
            if len(calls) == 5:   # web and template are in; the third item fails
                raise OSError("disk trouble")
            real(src, dst)
        with mock.patch.object(updater, "_move", flaky):
            with self.assertRaisesRegex(OSError, "disk trouble"):
                updater.apply_update(self.root)
        self.assert_unchanged(before)

    def test_refuses_git(self):
        os.makedirs(os.path.join(self.root, ".git"))
        self.serve(make_zip())
        with self.assertRaisesRegex(ValueError, "git working copy"):
            updater.apply_update(self.root)
        self.assertEqual(read(self.root, "server.py"), f'VERSION = "{CUR}"\n')

    def test_rollback_after_update(self):
        self.serve(make_zip())
        updater.apply_update(self.root)
        self.assertTrue(updater.has_backup(self.root))
        updater.rollback(self.root)
        self.assertEqual(read(self.root, "server.py"), f'VERSION = "{CUR}"\n')
        self.assertEqual(read(self.root, "animus/old_module.py"), "x = 1\n")
        self.assertFalse(os.path.exists(os.path.join(self.root, "animus", "app.py")))
        self.assertEqual(read(self.root, "data/animus.db"), "my list")
        self.assertFalse(updater.has_backup(self.root))

    def test_rollback_to_1x_leaves_package_alone(self):
        # what the 1.x updater saves before installing 2.0's server.py and stub page
        for rel, text in (("server.py", 'VERSION = "1.6.1"\n'), ("index.html", "1.x page"),
                          ("template/Anime Watch List.xlsx", "1.x xlsx"), ("CHANGELOG.txt", "## 1.6.1\n")):
            write(self.root, ".update-backup/" + rel, text)
        updater.rollback(self.root)
        self.assertEqual(read(self.root, "server.py"), 'VERSION = "1.6.1"\n')
        self.assertEqual(read(self.root, "index.html"), "1.x page")
        self.assertEqual(read(self.root, "template/Anime Watch List.xlsx"), "1.x xlsx")
        self.assertEqual(read(self.root, "web/index.html"), "old page")
        self.assertEqual(read(self.root, "animus/old_module.py"), "x = 1\n")
        self.assertEqual(read(self.root, "data/animus.db"), "my list")

    def test_rollback_to_1x_renames_sheets_back(self):
        write(self.root, ".update-backup/server.py", 'VERSION = "1.6.1"\n')
        write(self.root, "data/Anime Watch List (before 2.0).xlsx", "anime")
        write(self.root, "data/Manga List (before 2.0).xlsx", "manga")
        other = os.path.join(self.tmp.name, "appdata")
        write(other, "Anime Watch List (before 2.0).xlsx", "other anime")
        write(other, "Anime Watch List.xlsx", "already there")
        write(other, "animus.db", "db")
        updater.rollback(self.root, data_dir=other)
        self.assertEqual(read(self.root, "data/Anime Watch List.xlsx"), "anime")
        self.assertEqual(read(self.root, "data/Manga List.xlsx"), "manga")
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "Anime Watch List (before 2.0).xlsx")))
        self.assertEqual(read(other, "Anime Watch List.xlsx"), "already there")   # never overwritten
        self.assertEqual(read(other, "Anime Watch List (before 2.0).xlsx"), "other anime")
        # animus.db goes aside, so the next 2.0 start brings the list over again from the sheets 1.x keeps using
        self.assertFalse(os.path.exists(os.path.join(other, "animus.db")))
        self.assertEqual(read(other, "animus.db.before-1.x"), "db")
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "animus.db")))
        self.assertEqual(read(self.root, "data/animus.db.before-1.x"), "my list")

    def test_rollback_to_1x_replaces_an_older_aside_copy(self):
        write(self.root, ".update-backup/server.py", 'VERSION = "1.6.1"\n')
        write(self.root, "data/Anime Watch List (before 2.0).xlsx", "anime")
        write(self.root, "data/animus.db-wal", "wal")
        write(self.root, "data/animus.db.before-1.x", "older")
        write(self.root, "data/animus.db.before-1.x-shm", "older shm")
        updater.rollback(self.root, data_dir=os.path.join(self.root, "data"))
        self.assertEqual(read(self.root, "data/animus.db.before-1.x"), "my list")
        self.assertEqual(read(self.root, "data/animus.db.before-1.x-wal"), "wal")
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "animus.db.before-1.x-shm")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "animus.db-wal")))

    def test_rollback_to_1x_without_a_sheet_keeps_the_database(self):
        write(self.root, ".update-backup/server.py", 'VERSION = "1.6.1"\n')
        updater.rollback(self.root, data_dir=os.path.join(self.root, "data"))
        self.assertEqual(read(self.root, "data/animus.db"), "my list")   # 1.x has no list to go on with: 2.0's stays

    def test_database_that_cant_move_now_moves_at_next_start(self):
        write(self.root, ".update-backup/server.py", 'VERSION = "1.6.1"\n')
        write(self.root, "data/Anime Watch List (before 2.0).xlsx", "anime")
        data = os.path.join(self.root, "data")
        with mock.patch.object(updater, "_move_db", side_effect=PermissionError("in use")), \
                redirect_stdout(io.StringIO()):   # Windows: the file is open
            updater.rollback(self.root, data_dir=data)
        self.assertEqual(read(self.root, "data/animus.db"), "my list")
        self.assertTrue(os.path.exists(os.path.join(data, updater.GO_BACK_MARK)))
        updater.finish_going_back([data])
        self.assertFalse(os.path.exists(os.path.join(data, "animus.db")))
        self.assertEqual(read(self.root, "data/animus.db.before-1.x"), "my list")
        self.assertFalse(os.path.exists(os.path.join(data, updater.GO_BACK_MARK)))

    def test_rollback_to_2x_keeps_sheet_names(self):
        self.serve(make_zip())
        updater.apply_update(self.root)
        write(self.root, "data/Anime Watch List (before 2.0).xlsx", "anime")
        updater.rollback(self.root, data_dir=os.path.join(self.root, "data"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "data", "Anime Watch List.xlsx")))

    def test_rollback_without_backup(self):
        with self.assertRaises(updater.NoBackup):
            updater.rollback(self.root)
        os.makedirs(os.path.join(self.root, ".update-backup"))
        with self.assertRaisesRegex(updater.NoBackup, "no older version"):
            updater.rollback(self.root)


class PackagingTest(unittest.TestCase):
    """build_windows.py's Update zip is one the updater (and the 1.x bootstrap) installs."""

    def test_update_zip_file_list(self):
        import importlib.util
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("build_windows", os.path.join(here, "packaging", "build_windows.py"))
        bw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bw)
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "src")
            for rel, text in (("server.py", f'VERSION = "{NEXT}"\n'), ("index.html", "stub"), ("animus/__init__.py", f'VERSION = "{NEXT}"\n'),
                              ("animus/api/system.py", ""), ("animus/__pycache__/x.cpython-312.pyc", "pyc"), ("animus/notes.txt", ""),
                              ("web/index.html", "page"), ("web/js/app.js", ""), ("web/tests/model.test.mjs", ""),
                              ("template/Anime Watch List.xlsx", "x"), ("CHANGELOG.md", f"## {NEXT}\n"), ("tests/test_x.py", ""),
                              ("data/animus.db", "mine"), ("README.md", "")):
                write(root, rel, text)
            path = bw.build_update(root, os.path.join(tmp, "dist"))
            self.assertTrue(path.endswith(f"Animus-Obscurus-Update-v{NEXT}.zip"))
            with zipfile.ZipFile(path) as z:
                names = sorted(z.namelist())
            self.assertEqual(names, sorted(f"{TOP}/{n}" for n in (
                "server.py", "index.html", "animus/__init__.py", "animus/api/system.py", "web/index.html", "web/js/app.js",
                "template/Anime Watch List.xlsx", "CHANGELOG.txt", "UPDATE.txt")))
            with open(path, "rb") as f:
                blob = f.read()
            with open(path + ".sha256") as f:
                self.assertEqual(f.read().strip(), hashlib.sha256(blob).hexdigest())
            rels = updater.boot().unpack(blob, os.path.join(tmp, "check"))
            self.assertNotIn("UPDATE.txt", rels)
            self.assertEqual(updater.boot().staged_version(os.path.join(tmp, "check")), NEXT)


class UpdateApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.open_db(os.path.join(self.tmp.name, "animus.db"))

    def tearDown(self):
        updater.RESTART_PENDING[0] = False   # this process "restarts" between tests
        db.close()
        self.tmp.cleanup()

    def call(self, method, path):
        import animus.api  # noqa: F401
        from animus import http as router
        return router.dispatch(router.Request(method, path, {}, {}, {}, b""))

    def test_rollback_409_without_backup(self):
        with mock.patch.object(updater.paths, "APP_ROOT", self.tmp.name), \
                mock.patch.object(updater, "restart_soon") as restart:
            resp = self.call("POST", "/api/update/rollback")
        self.assertEqual(resp.status, 409)
        self.assertEqual(json.loads(resp.body), {"error": "There's no older version to go back to."})
        restart.assert_not_called()

    def test_second_update_while_one_runs_is_409(self):
        write(self.tmp.name, ".update-backup/server.py", 'VERSION = "1.6.1"\n')
        with mock.patch.object(updater.paths, "APP_ROOT", self.tmp.name), \
                mock.patch.object(updater, "restart_soon") as restart:
            with updater.swap_lock:
                for path in ("/api/update/apply", "/api/update/rollback"):
                    resp = self.call("POST", path)
                    self.assertEqual((resp.status, json.loads(resp.body)), (409, {"error": "An update is already running."}))
                with self.assertRaises(updater.Busy):
                    updater.apply_update(self.tmp.name)
                restart.assert_not_called()
                self.assertTrue(os.path.exists(os.path.join(self.tmp.name, ".update-backup", "server.py")))
            resp = self.call("POST", "/api/update/rollback")   # the lock is free again
            self.assertEqual(resp.status, 200)

    def test_nothing_more_once_a_restart_is_on_its_way(self):
        write(self.tmp.name, ".update-backup/server.py", 'VERSION = "1.6.1"\n')
        with mock.patch.object(updater.paths, "APP_ROOT", self.tmp.name), \
                mock.patch.object(updater, "restart_soon") as restart:
            self.assertEqual(self.call("POST", "/api/update/rollback").status, 200)
            write(self.tmp.name, ".update-backup/server.py", f'VERSION = "{CUR}"\n')
            for path in ("/api/update/apply", "/api/update/rollback"):
                resp = self.call("POST", path)
                self.assertEqual(resp.status, 409, path)
                self.assertIn("restarting", json.loads(resp.body)["error"])
        restart.assert_called_once()
        self.assertEqual(read(self.tmp.name, ".update-backup/server.py"), f'VERSION = "{CUR}"\n')

    def test_rollback_restarts(self):
        write(self.tmp.name, ".update-backup/server.py", 'VERSION = "1.6.1"\n')
        with mock.patch.object(updater.paths, "APP_ROOT", self.tmp.name), \
                mock.patch.object(updater, "restart_soon") as restart:
            resp = self.call("POST", "/api/update/rollback")
        self.assertEqual((resp.status, json.loads(resp.body)), (200, {"ok": True}))
        restart.assert_called_once()
        self.assertEqual(read(self.tmp.name, "server.py"), 'VERSION = "1.6.1"\n')


if __name__ == "__main__":
    unittest.main()
