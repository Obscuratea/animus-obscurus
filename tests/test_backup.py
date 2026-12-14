from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout

import animus.api  # noqa: F401  (registers the routes)
from animus import backup, db, http as router, migrate, paths
from tests.v1_helpers import DEV
from tests.test_updater import CUR

TABLES = ("shows", "entries", "media", "events", "settings", "friends")


def dump(c=None):
    c = c or db.conn()
    return {t: [tuple(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in TABLES}


def call(method, path, body=b"", query=None):
    req = router.Request(method, path, query or {}, {}, {}, body)
    return router.dispatch(req)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        db.open_db(os.path.join(self.data, "animus.db"))
        self.src = os.path.join(self.tmp.name, "v1")
        shutil.copytree(DEV, self.src)
        self.out = io.StringIO()

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def migrate_dev(self):
        with redirect_stdout(self.out), redirect_stderr(self.out):
            rep = migrate.migrate(self.src, data_dir=None)
        self.assertTrue(rep["ok"], rep)


class Roundtrip(Base):
    def test_backup_roundtrip(self):
        self.migrate_dev()
        want = dump()
        data = backup.make_backup()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(sorted(z.namelist()), ["about.txt", "animus.db"])
            self.assertTrue(z.read("about.txt").startswith(f"Animus Obscurus {CUR} backup, ".encode()))
        with db.tx() as c:   # change things after the backup
            c.execute("DELETE FROM shows WHERE title = 'ONE PIECE'")
            c.execute("UPDATE entries SET watched = 99")
        changed = dump()
        res = backup.restore(data)
        self.assertEqual((res["ok"], res["count"]), (True, 17))
        self.assertEqual(dump(), want)
        before = sqlite3.connect(db.path() + ".before-restore")
        try:
            self.assertEqual(dump(before), changed)
        finally:
            before.close()

    def test_restore_v1_backup(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n in ("Anime Watch List.xlsx", "Manga List.xlsx", "settings.json", "friends.json"):
                z.write(os.path.join(DEV, n), n)
            z.writestr("about.txt", "Animus Obscurus 1.6.1 backup, 2026-12-01 10:00\n")
        with db.tx() as c:
            c.execute("INSERT INTO shows(type, title, added_at, updated_at) VALUES('anime', 'Old', 1, 1)")
        with redirect_stdout(self.out), redirect_stderr(self.out):
            res = backup.restore(buf.getvalue())
        # a 1.x backup holds only the sheets and settings: no matches, so every row is its own show until the resolver runs
        self.assertEqual(res["count"], 18)
        self.assertTrue(res["migration"]["ok"])
        c = db.conn()
        self.assertIsNone(c.execute("SELECT 1 FROM shows WHERE title = 'Old'").fetchone())
        frieren = c.execute("SELECT * FROM shows WHERE title = ?", ("Frieren: Beyond Journey's End",)).fetchone()
        e = c.execute("SELECT * FROM entries WHERE show_id = ?", (frieren["id"],)).fetchone()
        self.assertEqual((frieren["rating"], frieren["pinned"], e["watched"], e["season"], e["media_id"]), (10, 1, 14, 1, None))
        self.assertEqual(db.setting("me"), "Demo")
        self.assertTrue(db.meta("migration_report")["ok"])
        self.assertTrue(os.path.exists(db.path() + ".before-restore"))

    def test_bad_backups(self):
        self.migrate_dev()
        want = dump()
        for data in (b"not a zip", self._zip({"hello.txt": b"x"}), self._zip({"animus.db": b"garbage" * 100}),
                     self._zip({"Anime Watch List.xlsx": b"not a sheet"})):
            with self.subTest(data=data[:20]), redirect_stdout(self.out), redirect_stderr(self.out):
                with self.assertRaises(backup.RestoreError):
                    backup.restore(data)
        self.assertEqual(dump(), want)

    def _zip(self, files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, b in files.items():
                z.writestr(n, b)
        return buf.getvalue()


class Endpoints(Base):
    def test_endpoints(self):
        self.migrate_dev()
        r = call("GET", "/api/backup")
        self.assertEqual((r.status, r.ctype), (200, "application/zip"))
        self.assertIn("attachment", r.headers["Content-Disposition"])
        r2 = call("POST", "/api/restore", r.body)
        self.assertEqual((r2.status, json.loads(r2.body)["count"]), (200, 17))
        bad = call("POST", "/api/restore", b"nope")
        self.assertEqual((bad.status, json.loads(bad.body)), (400, {"error": "that file isn't an Animus Obscurus backup"}))
        x = call("GET", "/api/export.xlsx", query={"type": "anime"})
        self.assertEqual(x.status, 200)
        self.assertTrue(x.ctype.startswith("application/vnd.openxmlformats"))
        self.assertEqual(call("GET", "/api/export.xlsx", query={"type": "films"}).status, 400)

    def test_migrate_endpoint(self):
        app = os.path.join(self.tmp.name, "older")
        shutil.copytree(DEV, os.path.join(app, "data"))
        with redirect_stdout(self.out), redirect_stderr(self.out):
            r = call("POST", "/api/migrate", json.dumps({"folder": app}).encode())
            self.assertEqual(r.status, 200, r.body)
            rep = json.loads(r.body)
            self.assertEqual((rep["ok"], rep["shows"]), (True, 17))
            miss = call("POST", "/api/migrate", json.dumps({"folder": self.tmp.name + "/nowhere"}).encode())
        self.assertEqual(miss.status, 400)
        self.assertEqual(paths.legacy_dir(app, self.data), None)

    def test_migrate_endpoint_twice(self):
        app = os.path.join(self.tmp.name, "older")
        shutil.copytree(DEV, os.path.join(app, "data"))
        other = os.path.join(self.tmp.name, "another copy")
        shutil.copytree(DEV, other)
        c = db.conn()
        with redirect_stdout(self.out), redirect_stderr(self.out):
            first = call("POST", "/api/migrate", json.dumps({"folder": app}).encode())
            self.assertEqual(first.status, 200, first.body)
            counts = [c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("shows", "entries", "events")]
            again = call("POST", "/api/migrate", json.dumps({"folder": app + "/data/"}).encode())
            self.assertEqual((again.status, json.loads(again.body)), (409, {"error": "that folder was already brought in"}))
            # the same list in another folder: nothing is added twice
            dup = call("POST", "/api/migrate", json.dumps({"folder": other}).encode())
        rep = json.loads(dup.body)
        self.assertEqual((dup.status, rep["ok"], rep["shows"], rep["skipped"], rep["events"]), (200, True, 0, 17, 0))
        self.assertEqual([c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("shows", "entries", "events")], counts)
        self.assertEqual(paths.legacy_dir(app, self.data), None)   # renamed: it won't be picked up again


class RestoreWhileResolving(Base):
    """A resolver pass that started before a restore can't write into the restored list (final review M5)."""

    def test_writes_of_an_older_pass_are_refused(self):
        from unittest import mock
        from animus import resolver
        self.migrate_dev()
        blob = backup.make_backup()
        n = db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0]
        with db.pinned():   # the resolver's thread, mid-pass
            with mock.patch.object(migrate, "wake_resolver"):
                backup.restore(blob)
            with self.assertRaises(db.Stale):
                with db.tx() as c:
                    c.execute("DELETE FROM shows")
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0], n)
        with db.tx() as c:   # other writers go on as before
            c.execute("UPDATE shows SET notes = 'x' WHERE id = (SELECT MIN(id) FROM shows)")
        # the pass stops quietly and runs again on the restored list
        resolver.wake_event.clear()
        with mock.patch.object(resolver, "resolve_all", side_effect=db.Stale()), redirect_stdout(self.out):
            resolver.run_once()
        self.assertEqual(resolver.resolve_state["error"], "")
        self.assertTrue(resolver.wake_event.is_set())
        resolver.wake_event.clear()


class BringInFailure(Base):
    """A failed "Bring in an older Animus folder" answers with its error only; it doesn't lock the page (final review C2)."""

    def bad_folder(self):
        bad = os.path.join(self.tmp.name, "bad")
        os.makedirs(bad)
        with open(os.path.join(bad, migrate.ANIME_SHEET), "wb") as f:
            f.write(b"not a zip")
        return bad

    def status(self):
        return json.loads(call("GET", "/api/status").body)

    def test_failed_bring_in_keeps_the_first_report(self):
        self.migrate_dev()
        first = db.meta("migration_report")
        with redirect_stdout(self.out), redirect_stderr(self.out):
            r = call("POST", "/api/migrate", json.dumps({"folder": self.bad_folder()}).encode())
        rep = json.loads(r.body)
        self.assertEqual((r.status, rep["ok"]), (200, False))
        self.assertIn("couldn't be read", rep["error"])
        self.assertEqual(db.meta("migration_report"), first)
        st = self.status()
        self.assertTrue(st["migration"]["ok"])
        self.assertTrue(st["has_shows"])

    def test_failed_bring_in_on_an_empty_list_writes_no_report(self):
        with redirect_stdout(self.out), redirect_stderr(self.out):
            r = call("POST", "/api/migrate", json.dumps({"folder": self.bad_folder()}).encode())
        self.assertFalse(json.loads(r.body)["ok"])
        self.assertIsNone(db.meta("migration_report"))
        self.assertEqual(self.status()["has_shows"], False)

    def test_try_again_after_a_failed_first_start(self):
        bad = self.bad_folder()
        with redirect_stdout(self.out), redirect_stderr(self.out):
            self.assertFalse(migrate.migrate(bad, data_dir=None)["ok"])   # the automatic first-start migration
        self.assertFalse(self.status()["migration"]["ok"])
        shutil.copy(os.path.join(self.src, migrate.ANIME_SHEET), os.path.join(bad, migrate.ANIME_SHEET))   # fixed
        with redirect_stdout(self.out), redirect_stderr(self.out):
            r = call("POST", "/api/migrate", json.dumps({"folder": bad}).encode())
        self.assertTrue(json.loads(r.body)["ok"], r.body)
        st = self.status()
        self.assertTrue(st["migration"]["ok"])   # the failed report is replaced
        self.assertTrue(st["has_shows"])


if __name__ == "__main__":
    unittest.main()
