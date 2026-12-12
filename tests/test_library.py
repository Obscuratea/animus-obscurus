from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from animus import db, library, resolver, xlsx
from animus.http import ApiError
from tests import libhelp as h

CASES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "status_cases.json")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = h.open_temp()
        p = mock.patch.object(resolver, "wake")
        self.wake = p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        db.close()
        self.tmp.cleanup()


class Status(unittest.TestCase):
    def test_status_cases(self):
        with open(CASES, encoding="utf-8") as f:
            cases = json.load(f)
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(case["name"]):
                media = {int(k): v for k, v in case["media"].items()}
                got = library.show_status(case["show"], case["show"]["entries"], media)
                self.assertEqual(got, case["status"])
                self.assertEqual(xlsx._status_label(case["show"], case["show"]["entries"], media),
                                 xlsx.SHEET_STATUS[case["status"]])   # the export uses the same rule


class Progress(Base):
    def test_progress_coalesces(self):
        h.media(1, episodes=24)
        sid, (eid,) = h.show("ONE PIECE", entries=[{"media_id": 1, "watched": 3}])
        other, (oid,) = h.show("Other", entries=[{"media_id": 2, "watched": 1}])
        for n in (4, 5, 6, 7):
            ch = library.set_progress(sid, [{"entry_id": eid, "watched": n}])
        evs = h.events()
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["kind"], "progress")
        self.assertEqual(evs[0]["label"], "ONE PIECE · E3 → E7")
        self.assertEqual(evs[0]["delta"], 4)
        self.assertEqual(ch["event"]["id"], evs[0]["id"])
        self.assertTrue(ch["event"]["undoable"])
        self.assertEqual(ch["shows"][0]["entries"][0]["watched"], 7)
        library.set_progress(other, [{"entry_id": oid, "watched": 2}])   # another show: a new event
        self.assertEqual(len(h.events()), 2)
        with self.assertRaises(ApiError):   # only the latest event can be undone
            library.undo(evs[0]["id"])
        library.undo()
        ch = library.undo()   # the coalesced event goes back to before its first step
        self.assertEqual(ch["shows"][0]["entries"][0]["watched"], 3)
        library.set_progress(sid, [{"entry_id": eid, "watched": 4}])   # an undone event isn't extended
        self.assertEqual(len(h.events()), 3)

    def test_finished_event(self):
        h.media(1, episodes=12)
        h.media(2, episodes=10)
        sid, (a, b) = h.show("Two seasons", entries=[{"media_id": 1}, {"media_id": 2}])
        ch = library.set_progress(sid, [{"entry_id": a, "watched": 1}])
        self.assertEqual(ch["event"]["kind"], "started")
        self.assertEqual(ch["event"]["delta"], 1)
        self.assertEqual(ch["shows"][0]["status"], "watching")
        ch = library.set_progress(sid, [{"entry_id": a, "watched": 12}, {"entry_id": b, "watched": 10}])
        self.assertEqual(ch["event"]["kind"], "finished")
        self.assertEqual(ch["event"]["delta"], 21)
        self.assertEqual(ch["shows"][0]["status"], "finished")
        self.assertEqual([e["kind"] for e in h.events()], ["started", "finished"])

    def test_bad_progress(self):
        sid, (eid,) = h.show("A", entries=[{"media_id": None}])
        other, (oid,) = h.show("B", entries=[{"media_id": None}])
        with self.assertRaises(ApiError) as e:
            library.set_progress(sid, [{"entry_id": oid, "watched": 1}])
        self.assertEqual(e.exception.status, 404)
        with self.assertRaises(ApiError) as e:
            library.set_progress(sid, [{"entry_id": eid, "watched": -1}])
        self.assertEqual((e.exception.status, str(e.exception)), (400, "Watched can't be below 0."))
        with self.assertRaises(ApiError) as e:
            library.set_progress(sid, [{"entry_id": eid, "watched": library.MAX_COUNT + 1}])
        self.assertEqual((e.exception.status, str(e.exception)), (400, f"Watched can't be over {library.MAX_COUNT}."))
        with self.assertRaises(ApiError) as e:
            library.set_progress(999, [{"entry_id": eid, "watched": 1}])
        self.assertEqual(e.exception.status, 404)


class Undo(Base):
    def test_undo_latest_only(self):
        h.media(1, episodes=24)
        sid, (eid,) = h.show("Show", entries=[{"media_id": 1, "watched": 2}])
        library.set_progress(sid, [{"entry_id": eid, "watched": 3}])
        library.update_show(sid, {"rating": 8})
        ch = library.undo()
        self.assertIsNone(ch["shows"][0]["rating"])
        self.assertEqual(ch["shows"][0]["entries"][0]["watched"], 3)
        self.assertEqual(ch["event"]["kind"], "meta")
        self.assertFalse(ch["event"]["undoable"])
        ch = library.undo()   # now the progress event is the latest app event
        self.assertEqual(ch["shows"][0]["entries"][0]["watched"], 2)
        self.assertEqual([e["undone"] for e in h.events()], [1, 1])
        # v1 / import events are never undone
        with db.tx() as c:
            library.record_event(c, kind="progress", label="old", show_id=sid, source="v1",
                                 before={"shows": {}, "entries": {}}, after={"shows": {}, "entries": {}})
        with self.assertRaises(ApiError) as e:
            library.undo()
        self.assertEqual(e.exception.status, 409)
        self.assertEqual(library.list_events()[-1]["undoable"], False)

    def test_remove_and_undo(self):
        h.media(1)
        h.media(2)
        sid, ids = h.show("Gone", entries=[{"media_id": 1, "watched": 12, "link": "https://x/{ep}"},
                                           {"media_id": 2, "watched": 4, "notes": "good"}], rating=9)
        before = h.entries(sid)
        ch = library.remove_show(sid)
        self.assertEqual(ch["removed"], [sid])
        self.assertEqual(h.entries(sid), [])
        ch = library.undo()
        self.assertEqual([s["id"] for s in ch["shows"]], [sid])
        self.assertEqual(h.entries(sid), before)
        self.assertEqual(ch["shows"][0]["rating"], 9)


class UndoAfterResolver(Base):
    """Undo must never delete what the resolver gathered into a show after the change."""

    def setUp(self):
        super().setUp()
        h.media(1, title="Show A")
        h.media(14, format="MOVIE", episodes=1, title="Show A Movie")
        self.movie, (self.me,) = h.show("Movie", entries=[{"media_id": 14, "kind": "movie", "watched": 1,
                                                           "notes": "loved it", "rating": 9}])

    def gather(self, sid):
        library.sync_chain(sid, [{"media_id": 1, "season": 1, "part": 1, "title": "S1"}], [14])
        self.assertIsNone(db.conn().execute("SELECT id FROM shows WHERE id = ?", (self.movie,)).fetchone())
        self.assertIn(self.me, [e["id"] for e in h.entries(sid)])

    def check_movie_kept(self, ch):
        row = db.conn().execute("SELECT * FROM entries WHERE id = ?", (self.me,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual((row["watched"], row["notes"], row["rating"]), (1, "loved it", 9))
        self.assertIn(row["show_id"], [s["id"] for s in ch["shows"]])
        self.assertEqual(db.conn().execute("SELECT title FROM shows WHERE id = ?", (row["show_id"],)).fetchone()[0],
                         "Show A Movie")

    def test_undo_add_after_gather(self):
        ch = library.create_show("anime", media_id=1)
        sid = ch["shows"][0]["id"]
        self.gather(sid)
        ch = library.undo()
        self.assertIn(sid, ch["removed"])
        self.assertIsNone(db.conn().execute("SELECT id FROM entries WHERE media_id = 1").fetchone())
        self.check_movie_kept(ch)

    def test_undo_add_keeps_off_list_entry_with_notes(self):
        ch = library.create_show("anime", media_id=1)
        sid = ch["shows"][0]["id"]
        with db.tx() as c:   # the resolver brought in an extra the user had notes on, not on the list
            c.execute("UPDATE entries SET show_id = ?, on_list = 0, watched = 0, rating = NULL WHERE id = ?", (sid, self.me))
            c.execute("DELETE FROM shows WHERE id = ?", (self.movie,))
        ch = library.undo()
        self.assertIn(sid, ch["removed"])
        row = db.conn().execute("SELECT * FROM entries WHERE id = ?", (self.me,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["notes"], "loved it")
        self.assertIn(row["show_id"], [s["id"] for s in ch["shows"]])

    def test_undo_move_new_after_gather(self):
        h.media(2)
        a, (ea,) = h.show("Pair", entries=[{"media_id": 1}])
        b, (eb,) = h.show("Other", entries=[{"media_id": 2}])
        library.merge_shows(b, a)                 # entry 1 now in b, placed by hand
        ch = library.move_entry(ea, "new")        # ...and onto its own card
        new = [s["id"] for s in ch["shows"] if s["id"] != b][0]
        with db.tx() as c:                         # the new card isn't hand-arranged as far as gathering goes
            c.execute("UPDATE entries SET user_placed = 0 WHERE id = ?", (ea,))
        self.gather(new)
        ch = library.undo()
        self.assertEqual(db.conn().execute("SELECT show_id FROM entries WHERE id = ?", (ea,)).fetchone()[0], b)
        self.check_movie_kept(ch)

    def test_undo_merge_after_gather(self):
        h.media(2)
        a, (ea,) = h.show("A", entries=[{"media_id": 1}])
        b, (eb,) = h.show("B", entries=[{"media_id": 2}])
        library.merge_shows(a, b)
        with db.tx() as c:
            c.execute("UPDATE entries SET user_placed = 0 WHERE show_id = ?", (a,))
        self.gather(a)
        ch = library.undo()
        self.assertEqual(db.conn().execute("SELECT show_id FROM entries WHERE id = ?", (eb,)).fetchone()[0], b)
        row = db.conn().execute("SELECT * FROM entries WHERE id = ?", (self.me,)).fetchone()
        self.assertEqual((row["show_id"], row["watched"], row["notes"]), (a, 1, "loved it"))


class Moves(Base):
    def test_move_new_and_back(self):
        h.media(1)
        h.media(2, format="MOVIE", episodes=1)
        sid, (a, b) = h.show("Main", entries=[{"media_id": 1, "watched": 5}, {"media_id": 2, "kind": "movie", "watched": 1}])
        ch = library.move_entry(b, "new")
        new = [s for s in ch["shows"] if s["id"] != sid][0]
        self.assertEqual([e["id"] for e in new["entries"]], [b])
        self.assertTrue(new["entries"][0]["user_placed"])
        self.assertEqual(new["entries"][0]["watched"], 1)
        self.assertEqual(new["title"], "Show 2")
        self.assertEqual([e["id"] for e in h.entries(sid)], [a])
        ch = library.move_entry(b, sid)
        self.assertEqual(ch["removed"], [new["id"]])
        self.assertEqual([e["id"] for e in h.entries(sid)], [a, b])
        self.assertIsNone(db.conn().execute("SELECT id FROM shows WHERE id = ?", (new["id"],)).fetchone())
        library.undo()   # the move back is undone: the new show is back
        self.assertEqual([e["id"] for e in h.entries(new["id"])], [b])

    def test_merge(self):
        h.media(1)
        h.media(2)
        a, (ea,) = h.show("A", entries=[{"media_id": 1, "watched": 3}], notes="one", pinned=1)
        b, (eb,) = h.show("B", entries=[{"media_id": 2, "watched": 2}], notes="two", rating=7)
        ch = library.merge_shows(a, b)
        self.assertEqual(ch["removed"], [b])
        s = ch["shows"][0]
        self.assertEqual([e["id"] for e in s["entries"]], [ea, eb])
        self.assertEqual((s["notes"], s["rating"], s["pinned"]), ("one", 7, True))
        self.assertEqual(s["entries"][1]["notes"], "two")   # B's notes went with its entry, as the migration does
        self.assertIn("B", s["aliases"])
        with self.assertRaises(ApiError):
            library.merge_shows(a, a)

    def fields(self, sid):
        return dict(db.conn().execute("SELECT title, rating, notes, with_who, pinned, rec, override, cover_url, aliases "
                                      "FROM shows WHERE id = ?", (sid,)).fetchone())

    def test_moving_the_last_entry_keeps_the_shows_fields(self):
        h.media(1)
        h.media(2)
        a, (ea,) = h.show("Alpha", entries=[{"media_id": 1, "watched": 3}], rating=9, notes="loved it", with_who="Sam",
                          pinned=1, rec=1, cover_url="http://mine")
        b, _ = h.show("Beta", entries=[{"media_id": 2}])
        ch = library.move_entry(ea, b)
        self.assertEqual(ch["removed"], [a])
        f = self.fields(b)
        self.assertEqual((f["rating"], f["notes"], f["with_who"], f["pinned"], f["rec"], f["cover_url"]),
                         (9, "loved it", "Sam", 1, 1, "http://mine"))
        self.assertIn("Alpha", json.loads(f["aliases"]))
        library.undo()
        self.assertEqual(self.fields(a)["rating"], 9)
        self.assertIsNone(self.fields(b)["rating"])

    def test_moving_the_last_entry_onto_its_own_card(self):
        h.media(1)
        a, (ea,) = h.show("Alpha", entries=[{"media_id": 1, "watched": 3}], rating=9, notes="loved it", with_who="Sam",
                          pinned=1, override="hold")
        ch = library.move_entry(ea, "new")
        self.assertEqual(ch["removed"], [a])
        new = ch["shows"][0]
        self.assertEqual((new["rating"], new["notes"], new["with"], new["pinned"], new["override"]),
                         (9, "loved it", "Sam", True, "hold"))

    def test_moving_the_last_entry_to_a_show_with_its_own_fields(self):
        h.media(1)
        h.media(2)
        a, (ea,) = h.show("Alpha", entries=[{"media_id": 1, "watched": 3}], rating=9, notes="loved it", with_who="Sam, Ann")
        b, _ = h.show("Beta", entries=[{"media_id": 2}], rating=7, notes="fine", with_who="ann")
        library.move_entry(ea, b)
        f = self.fields(b)
        self.assertEqual((f["rating"], f["notes"], f["with_who"]), (7, "fine", "ann, Sam"))
        e = [x for x in h.entries(b) if x["id"] == ea][0]
        self.assertEqual((e["rating"], e["notes"]), (9, "loved it"))

    def test_gather_keeps_both_ratings_and_people(self):
        h.media(10)
        h.media(11)
        x, (ex,) = h.show("X S1", entries=[{"media_id": 10, "watched": 12}], rating=8, with_who="Ann", cover_url="http://c1")
        y, (ey,) = h.show("X S2", entries=[{"media_id": 11, "watched": 4, "notes": "ep 3 was great"}], rating=6,
                          with_who="Bob", notes="s2 notes", cover_url="http://c2")
        with db.tx() as c:
            library.absorb(c, x, y, False)
        f = self.fields(x)
        self.assertEqual((f["rating"], f["with_who"], f["cover_url"], f["notes"]), (8, "Ann, Bob", "http://c1", "s2 notes"))
        e = [r for r in h.entries(x) if r["id"] == ey][0]
        self.assertEqual(e["rating"], 6)
        for part in ("ep 3 was great", "Cover from X S2: http://c2"):
            self.assertIn(part, e["notes"])

    def test_gather_into_an_entry_that_has_its_own_rating(self):
        h.media(10)
        x, _ = h.show("X", entries=[{"media_id": 10, "watched": 12, "rating": 5}], rating=8)
        y, _ = h.show("X again", entries=[{"media_id": 10, "watched": 4, "on_list": 1}], rating=6)
        with db.tx() as c:
            library.absorb(c, x, y, False)
        (e,) = h.entries(x)
        self.assertEqual((e["rating"], e["watched"]), (5, 12))
        self.assertIn("Rating from X again: 6", e["notes"])


class Sync(Base):
    def test_sync_chain_keeps_progress(self):
        for i in (1, 2, 3):
            h.media(i)
        h.media(10, format="OVA", episodes=1)
        h.media(11, format="SPECIAL", episodes=1)
        h.media(12, format="MUSIC", episodes=1)
        h.media(13, format="MOVIE", episodes=1, status="CANCELLED")
        h.media(14, format="MOVIE", episodes=1)
        sid, (a, b, old, mine) = h.show("Chain", entries=[
            {"media_id": 1, "watched": 12, "link": "https://a/{ep}", "notes": "n1"},
            {"media_id": 2, "watched": 5},
            {"media_id": 11, "kind": "special", "counted": 0, "on_list": 0},
            {"media_id": 14, "kind": "movie", "user_placed": 1, "watched": 1}])
        other, (o,) = h.show("Elsewhere", entries=[{"media_id": 3, "user_placed": 1, "watched": 2}])
        h.media(4)
        chain = [{"media_id": 1, "season": 1, "part": 1, "title": "S1"}, {"media_id": 2, "season": 2, "part": 1, "title": "S2"},
                 {"media_id": 3, "season": 3, "part": 1, "title": "S3"}, {"media_id": 4, "season": 4, "part": 1, "title": "S4"}]
        library.sync_chain(sid, chain, [10, 12, 13])
        es = {e["media_id"]: e for e in h.entries(sid)}
        self.assertEqual((es[1]["watched"], es[1]["link"], es[1]["notes"]), (12, "https://a/{ep}", "n1"))
        self.assertEqual(es[2]["watched"], 5)
        self.assertEqual((es[4]["watched"], es[4]["kind"], es[4]["season"], es[4]["counted"]), (0, "season", 4, 1))
        self.assertNotIn(3, es)                     # a user-placed entry in another show stays there
        self.assertEqual([e["id"] for e in h.entries(other)], [o])
        self.assertIn(14, es)                        # user-placed here: kept
        self.assertNotIn(11, es)                     # optional and no longer related: dropped
        self.assertEqual((es[10]["kind"], es[10]["counted"], es[10]["on_list"]), ("ova", 0, 0))
        self.assertNotIn(12, es)                     # music videos and cancelled entries are not added
        self.assertNotIn(13, es)
        self.assertEqual([e["media_id"] for e in h.entries(sid)][:3], [1, 2, 4])
        row = db.conn().execute("SELECT root_media, chain_at FROM shows WHERE id = ?", (sid,)).fetchone()
        self.assertEqual(row["root_media"], 1)
        self.assertIsNotNone(row["chain_at"])

    def test_sync_gathers_a_lone_season(self):
        h.media(1)
        h.media(2)
        a, (ea,) = h.show("S1", entries=[{"media_id": 1, "watched": 12}])
        b, (eb,) = h.show("S2", entries=[{"media_id": 2, "watched": 3}], notes="keep")
        library.sync_chain(a, [{"media_id": 1, "season": 1, "part": 1, "title": ""},
                               {"media_id": 2, "season": 2, "part": 1, "title": ""}], [])
        self.assertEqual([(e["id"], e["watched"]) for e in h.entries(a)], [(ea, 12), (eb, 3)])
        self.assertIsNone(db.conn().execute("SELECT id FROM shows WHERE id = ?", (b,)).fetchone())
        self.assertEqual(db.conn().execute("SELECT notes FROM shows WHERE id = ?", (a,)).fetchone()[0], "keep")


class Create(Base):
    def test_create_show_from_media(self):
        cases = [("MOVIE", "movie"), ("OVA", "ova"), ("SPECIAL", "special"), ("MUSIC", "special"), ("TV", "season"),
                 ("TV_SHORT", "season"), ("ONA", "ona")]
        for i, (fmt, kind) in enumerate(cases, start=1):
            with self.subTest(fmt):
                h.media(i, format=fmt)
                with mock.patch("animus.anilist.gql", side_effect=AssertionError("no network")):
                    ch = library.create_show("anime", media_id=i)
                s = ch["shows"][0]
                self.assertEqual(len(s["entries"]), 1)
                self.assertEqual(s["entries"][0]["kind"], kind)
                self.assertEqual(s["entries"][0]["media_id"], i)
                self.assertEqual(s["title"], f"Show {i}")
                self.assertIsNone(db.conn().execute("SELECT chain_at FROM shows WHERE id = ?", (s["id"],)).fetchone()[0])
                self.assertEqual(ch["event"]["kind"], "add")
                self.assertIn(i, ch["media"])
        # an ONA with a TV prequel of the same series is a season
        h.media(50, format="TV", title="Chained")
        h.media(51, format="ONA", title="Chained 2", relations=[{"id": 50, "rel": "PREQUEL", "format": "TV", "en": "Chained",
                                                                 "ro": "Chained"}])
        ch = library.create_show("anime", media_id=51)
        self.assertEqual(ch["shows"][0]["entries"][0]["kind"], "season")
        self.assertTrue(self.wake.called)
        with self.assertRaises(ApiError) as e:
            library.create_show("anime", media_id=51)
        self.assertEqual(e.exception.status, 409)

    def test_slow_anilist_doesnt_hold_up_adding(self):
        import socket
        with mock.patch("animus.anilist.gql", side_effect=socket.timeout("timed out")) as g, \
                mock.patch("sys.stdout", new_callable=__import__("io").StringIO):
            ch = library.create_show("anime", media_id=77, title="Picked")
        self.assertLessEqual(g.call_args.kwargs["timeout"], 6)
        self.assertLessEqual(g.call_args.kwargs["max_wait"], 6)
        s = ch["shows"][0]
        self.assertEqual((s["title"], s["entries"][0]["media_id"]), ("Picked", 77))   # the resolver fills it in
        self.assertTrue(self.wake.called)

    def test_create_by_title_and_undo(self):
        ch = library.create_show("manga", title="Berserk")
        s = ch["shows"][0]
        self.assertEqual((s["type"], s["title"], s["entries"][0]["kind"], s["entries"][0]["media_id"]),
                         ("manga", "Berserk", "manga", None))
        ch = library.undo()
        self.assertEqual(ch["removed"], [s["id"]])

    def test_ids(self):
        h.media(1, relations=[{"id": 99, "rel": "SEQUEL", "format": "TV", "en": None, "ro": "x"}])
        h.show("A", entries=[{"media_id": 1}, {"media_id": 5, "kind": "movie"}])
        self.assertEqual(sorted(library.all_ids()), [1, 5, 99])

    def test_ids_leave_out_manga(self):
        h.media(1, relations=[{"id": 20, "rel": "ADAPTATION", "format": "MANGA", "en": None, "ro": "m"},
                              {"id": 21, "rel": "ADAPTATION", "format": "NOVEL", "en": None, "ro": "n"},
                              {"id": 22, "rel": "SEQUEL", "format": "TV", "en": None, "ro": "s"}])
        h.show("A", entries=[{"media_id": 1}])
        h.show("M", type="manga", entries=[{"media_id": 7}])
        self.assertEqual(sorted(library.all_ids()), [1, 22])


if __name__ == "__main__":
    unittest.main()
