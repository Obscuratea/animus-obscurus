from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest

from animus import db

TABLES = {"settings", "meta", "media", "shows", "entries", "events", "friends", "cache"}


class Schema(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "animus.db")
        db.open_db(self.path)

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def test_every_table(self):
        names = {r[0] for r in db.conn().execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertEqual(names, TABLES)
        idx = {r[0] for r in db.conn().execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        self.assertTrue({"entries_media", "events_t"} <= idx)
        cols = {r[1] for r in db.conn().execute("PRAGMA table_info(entries)")}
        self.assertTrue({"user_placed", "on_list", "match_v", "watched"} <= cols)

    def test_version_and_pragmas(self):
        c = db.conn()
        self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(c.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_reopen_is_idempotent(self):
        db.put_setting("search", "https://example.com/?q={q}")
        created = db.meta("created_at")
        db.open_db(self.path)
        db.open_db(self.path)
        self.assertEqual(db.setting("search"), "https://example.com/?q={q}")
        self.assertEqual(db.meta("created_at"), created)
        self.assertEqual(db.conn().execute("PRAGMA user_version").fetchone()[0], 1)

    def test_tx_serialises_threads(self):
        db.put_setting("n", 0)
        spans = []

        def bump():
            for _ in range(5):
                with db.tx() as c:
                    start = time.monotonic()
                    n = db.jget(c.execute("SELECT value FROM settings WHERE key = 'n'").fetchone()[0])
                    time.sleep(0.01)
                    c.execute("UPDATE settings SET value = ? WHERE key = 'n'", (str(n + 1),))
                    spans.append((start, time.monotonic()))
            db.close()

        threads = [threading.Thread(target=bump) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(db.setting("n"), 10)
        spans.sort()
        for (_, end), (start, _) in zip(spans, spans[1:]):
            self.assertLessEqual(end, start)

    def test_tx_rolls_back_and_nests(self):
        with self.assertRaises(RuntimeError):
            with db.tx() as c:
                c.execute("INSERT INTO meta(key, value) VALUES('x', '1')")
                raise RuntimeError("boom")
        self.assertIsNone(db.meta("x"))
        with db.tx():
            with db.tx() as c:
                c.execute("INSERT INTO meta(key, value) VALUES('y', '2')")
        self.assertEqual(db.meta("y"), 2)

    def test_foreign_key_cascade(self):
        with db.tx() as c:
            c.execute("INSERT INTO shows(id, type, title, added_at, updated_at) VALUES(1, 'anime', 'A', 0, 0)")
            c.execute("INSERT INTO entries(show_id, kind, position) VALUES(1, 'season', 0)")
            c.execute("DELETE FROM shows WHERE id = 1")
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM entries").fetchone()[0], 0)

    def test_jget(self):
        self.assertIsNone(db.jget(None))
        self.assertEqual(db.jget("", []), [])
        self.assertEqual(db.jget("[1]"), [1])
        self.assertEqual(db.jget("nope", {}), {})


if __name__ == "__main__":
    unittest.main()
