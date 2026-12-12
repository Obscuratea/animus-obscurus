from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

from animus import db, migrate, paths, xlsx
from tests.v1_helpers import DEV, V1, copy_dev, row, season


def hashes(folder):
    out = {}
    for f in os.listdir(folder):
        if os.path.isfile(os.path.join(folder, f)):
            with open(os.path.join(folder, f), "rb") as fh:
                out[f] = hashlib.sha1(fh.read()).hexdigest()
    return out


def quiet():
    return redirect_stdout(StringIO()), redirect_stderr(StringIO())


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        db.open_db(os.path.join(self.data, "animus.db"))

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def run_migrate(self, folder, **kw):
        out, err = quiet()
        with out, err:
            return migrate.migrate(folder, data_dir=kw.pop("data_dir", None), **kw)

    def show(self, title):
        c = db.conn()
        s = c.execute("SELECT * FROM shows WHERE title = ?", (title,)).fetchone()
        self.assertIsNotNone(s, title)
        ents = c.execute("SELECT * FROM entries WHERE show_id = ? ORDER BY position", (s["id"],)).fetchall()
        return s, ents

    def by_media(self, ents):
        return {e["media_id"]: e for e in ents}


class Dev(Base):
    def setUp(self):
        super().setUp()
        self.src = copy_dev(os.path.join(self.tmp.name, "v1"))   # never the fixture itself: migrating renames the sheets

    def test_dev_counts(self):
        rep = self.run_migrate(self.src)
        self.assertTrue(rep["ok"], rep)
        c = db.conn()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM shows WHERE type = 'anime'").fetchone()[0], 17)
        self.assertEqual((rep["shows"], rep["rows"], rep["events"]), (17, 18, 31))
        names = [r["name"] for r in xlsx.read_items(os.path.join(DEV, "Anime Watch List.xlsx"))]
        known = set()
        for s in c.execute("SELECT title, aliases FROM shows"):
            known.add(s["title"])
            known.update(json.loads(s["aliases"]))
        self.assertEqual([n for n in names if n not in known], [])
        s, ents = self.show("Frieren: Beyond Journey's End")
        self.assertEqual(json.loads(s["aliases"]), ["Frieren"])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM events WHERE source = 'v1'").fetchone()[0], 31)
        self.assertEqual(db.meta("migration_report")["shows"], 17)
        self.assertEqual(db.meta("migrated_from"), self.src)

    def test_dev_details(self):
        self.run_migrate(self.src)
        c = db.conn()
        # Frieren: the seasons, plus the linked ONA AniList has (known from info.json) as an optional entry
        s, ents = self.show("Frieren: Beyond Journey's End")
        self.assertEqual([(e["kind"], e["season"], e["media_id"], e["watched"], e["counted"], e["on_list"]) for e in ents],
                         [("season", 1, 154587, 14, 1, 1), ("season", 2, 182255, 0, 1, 1), ("season", 3, 209939, 0, 1, 1),
                          ("ona", None, 170068, 0, 0, 0)])
        self.assertEqual(s["root_media"], 154587)
        # Media rows come from the saved files, info.json's MAL facts kept
        m = c.execute("SELECT * FROM media WHERE id = 195516").fetchone()
        self.assertEqual((m["status"], m["released"], m["next_ep"], m["rating_src"], m["age_rating"], m["rated"]),
                         ("RELEASING", 11, 12, "kitsu", "PG-13", 1))
        self.assertEqual(m["info_at"], 1797082722)
        self.assertIsNotNone(m["node_at"])
        part2 = c.execute("SELECT * FROM media WHERE id = 200927").fetchone()
        self.assertEqual((part2["released"], part2["next_ep"]), (None, None))
        # Apothecary S3 added at season 3, not started: seasons 1-2 not counted
        s, ents = self.show("The Apothecary Diaries Season 3")
        self.assertEqual([(e["season"], e["part"], e["counted"]) for e in ents if e["kind"] == "season"],
                         [(1, 1, 0), (2, 1, 0), (3, 1, 1), (3, 2, 1)])
        # history: deltas along the chain, kinds from status changes
        ev = c.execute("SELECT * FROM events WHERE show_title = 'ONE PIECE' ORDER BY t").fetchall()
        self.assertEqual([e["delta"] for e in ev], [452, -451, 951, -920])
        self.assertEqual(ev[0]["label"], "ONE PIECE · S1 E1 → S1 E453")
        spy = c.execute("SELECT kind, delta FROM events WHERE show_title = 'Spy x Family' ORDER BY t").fetchall()
        self.assertEqual([tuple(r) for r in spy][:1], [("progress", -(12 + 13 + 4))])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM events WHERE undone = 0 AND before IS NULL").fetchone()[0], 31)
        self.assertEqual(db.setting("me"), "Demo")


def chain_show(v1, base, name, progress, status, seasons=((12,), (10, 8), (12,)), extra=None, **kw):
    """A show whose chain has len(seasons) seasons; part ids are base + 100*season + part."""
    chain = [season(n, [(base + 100 * n + p, eps) for p, eps in enumerate(parts, 1)]) for n, parts in enumerate(seasons, 1)]
    match = kw.pop("match", base + 101)
    return v1.add(row(name, progress, status, **kw), match, chain, **(extra or {}))


class ProgressRules(Base):
    def setUp(self):
        super().setUp()
        v = V1(os.path.join(self.tmp.name, "v1"))
        chain_show(v, 1000, "Spread", "S2 E14", "started")                         # 12 / 10+4 / 0
        chain_show(v, 2000, "Added late", "S3", "not started", match=2301)          # S1, S2 not counted
        chain_show(v, 3000, "Started S2", "S2", "started")                          # S1 full
        chain_show(v, 4000, "Done", "S1 E3", "finished")                            # S1 full (finished)
        chain_show(v, 5000, "Done unknown", "S1 E3", "finished", seasons=((None,), (5,)))   # override finished
        v.add(row("A Movie", "Movie", "finished"), 6000, [season(1, [(6000, 1)])], fmt="MOVIE")
        v.add(row("Movie later", "Movie", "not started"), 6100, [season(1, [(6100, 1)])], fmt="MOVIE")
        chain_show(v, 7000, "Paused", "S1 E5", "on hold")
        chain_show(v, 8000, "Gave up", "S2 E1", "dropped")
        chain_show(v, 9000, "Furthest", "S1 E3", "started")
        chain_show(v, 9000, "Furthest Season 2", "S2 E2", "started", match=9201)
        chain_show(v, 9000, "Furthest again", "S1 E7", "started")
        v.add(row("Nobody knows", "S3 E4", "started"))                               # no match at all
        v.add(row("Nobody finished", "", "finished"))
        v.add(row("No seasons saved", "S1 E4", "started"), 9500)                # matched, 1.x never linked its seasons
        chain_show(v, 9600, "Past the end", "S5 E3", "started", seasons=((12,), (12,)))
        self.rep = self.run_migrate(v.write())
        self.assertTrue(self.rep["ok"], self.rep)

    def watched(self, title):
        return [(e["season"], e["part"], e["watched"], e["counted"]) for e in self.show(title)[1]]

    def test_progress_rules(self):
        self.assertEqual(self.watched("Spread"), [(1, 1, 12, 1), (2, 1, 10, 1), (2, 2, 4, 1), (3, 1, 0, 1)])
        self.assertEqual(self.watched("Added late"), [(1, 1, 0, 0), (2, 1, 0, 0), (2, 2, 0, 0), (3, 1, 0, 1)])
        self.assertEqual(self.watched("Started S2"), [(1, 1, 12, 1), (2, 1, 0, 1), (2, 2, 0, 1), (3, 1, 0, 1)])
        self.assertEqual(self.watched("Done"), [(1, 1, 12, 1), (2, 1, 0, 1), (2, 2, 0, 1), (3, 1, 0, 1)])
        self.assertIsNone(self.show("Done")[0]["override"])
        self.assertEqual(self.show("Done unknown")[0]["override"], "finished")
        s, ents = self.show("A Movie")
        self.assertEqual([(e["kind"], e["media_id"], e["watched"]) for e in ents], [("movie", 6000, 1)])
        self.assertEqual([(e["kind"], e["watched"]) for e in self.show("Movie later")[1]], [("movie", 0)])
        self.assertEqual(self.show("Paused")[0]["override"], "hold")
        self.assertEqual(self.show("Gave up")[0]["override"], "dropped")
        self.assertEqual(self.watched("Gave up")[:2], [(1, 1, 12, 1), (2, 1, 1, 1)])
        # furthest wins across rows; the main row is the one furthest along
        s, ents = self.show("Furthest Season 2")
        self.assertEqual(sorted(json.loads(s["aliases"])), ["Furthest", "Furthest again"])
        self.assertEqual([(e["season"], e["watched"]) for e in ents], [(1, 12), (2, 2), (2, 0), (3, 0)])
        self.assertEqual(self.rep["shows"], 14)
        # not matched: one entry, progress kept as season + episodes
        s, ents = self.show("Nobody knows")
        self.assertEqual([(e["media_id"], e["kind"], e["season"], e["watched"], e["query"]) for e in ents],
                         [(None, "season", 3, 4, "Nobody knows")])
        self.assertEqual(self.show("Nobody finished")[0]["override"], "finished")
        self.assertEqual(self.watched("No seasons saved"), [(1, 1, 4, 1)])
        s, ents = self.show("Past the end")
        self.assertEqual([e["watched"] for e in ents], [12, 12])
        self.assertIn("1.x progress: S5 E3", s["notes"])
        self.assertEqual(self.rep["unmatched"], 2)


class Fields(Base):
    def test_fields_carry(self):
        v = V1(os.path.join(self.tmp.name, "v1"))
        chain_show(v, 1000, "Main", "S2 E3", "started", notes="main notes", rating="8", with_="Sam", pinned=True,
                   cover="https://my/cover.jpg", links="1=https://a/{ep}; 2=https://b/{ep}; 7=https://c/{ep}")
        chain_show(v, 1000, "Main OVA", "", "finished", match=1900, rating="6", notes="the OVA", rec=True, with_="Alex, sam",
                   links="1=https://ova/{ep}", extra={"fmt": "OVA"})
        v.covers["Main OVA"]["fmt"] = "OVA"
        del v.seasons["Main OVA"]
        v.seasons["Main OVA"] = {"at": 1797000000, "v": 4, "seasons": [season(1, [(1900, 2)])], "rel": [1101]}
        v.info["1900"] = {"at": 1797000000, "format": "OVA", "status": "FINISHED", "titles": {"en": "Main OVA", "ro": "Main OVA",
                          "jp": "Main OVA"}, "rated": True, "rating": "R-17+", "ratingText": "R", "rating_src": "mal",
                          "mal_score": 7.5, "mal_rank": 100, "mal_pop": 2000, "mal": 55, "desc": "x", "al_score": 70}
        # legacy covers entry without "id", and a name AniList had no match for
        v.add(row("Old copy", "S1 E2", "started"))
        v.covers["Old copy"] = {"file": "4242.jpg", "match": "Old copy", "conf": 1.0, "v": 1}
        v.add(row("Gibberish"))
        v.covers["Gibberish"] = {"file": None, "match": "", "search": "", "at": 1793853700.08, "v": 4}
        v.manga.append(row("Vinland Saga", "12", "started", links="https://read/ch-{ep}", rating="9", notes="viking"))
        v.manga_db["Vinland Saga"] = {"id": 30642, "title": "Vinland Saga", "ro": "Vinland Saga", "jp": "ヴィンランド・サガ",
                                      "format": "MANGA", "status": "FINISHED", "chapters": 224, "manual": True,
                                      "at": 1793851404.74, "v": 1}
        v.settings = {"search": "https://s/{q}", "me": "Me", "theme": {"title": "Main", "h": 1, "s": 2,
                                                                       "art": "/api/cover?name=Main%20OVA"}}
        v.friends = {"Nevine": {"at": 1797000000, "items": [{"name": "X", "id": 1}], "code": "abc"}}
        rep = self.run_migrate(v.write())
        self.assertTrue(rep["ok"], rep)
        s, ents = self.show("Main")
        self.assertEqual((s["rating"], s["notes"].splitlines()[0], s["pinned"], s["rec"], s["cover_url"]),
                         (8, "main notes", 1, 1, "https://my/cover.jpg"))
        self.assertEqual(s["with_who"], "Sam, Alex")
        self.assertIn("https://c/{ep}", s["notes"])   # no season 7: the link is kept in the notes
        m = self.by_media(ents)
        self.assertEqual((m[1101]["link"], m[1201]["link"], m[1202]["link"]), ("https://a/{ep}", "https://b/{ep}", ""))
        self.assertEqual((m[1900]["kind"], m[1900]["rating"], m[1900]["notes"], m[1900]["watched"], m[1900]["link"]),
                         ("ova", 6, "the OVA", 2, "https://ova/{ep}"))
        self.assertEqual(json.loads(s["aliases"]), ["Main OVA"])
        media = db.conn().execute("SELECT * FROM media WHERE id = 1900").fetchone()
        self.assertEqual((media["rating_src"], media["mal_score"], media["age_rating"], media["rated"], media["info_at"]),
                         ("mal", 7.5, "R-17+", 1, 1797000000))
        s, ents = self.show("Old copy")
        self.assertEqual((ents[0]["media_id"], ents[0]["watched"]), (4242, 2))
        s, ents = self.show("Gibberish")
        self.assertEqual((ents[0]["media_id"], ents[0]["match_at"]), (None, 1793853700))
        s, ents = self.show("Vinland Saga")
        self.assertEqual((s["type"], s["rating"], s["notes"]), ("manga", 9, "viking"))
        self.assertEqual([(e["kind"], e["media_id"], e["watched"], e["link"], e["match_manual"]) for e in ents],
                         [("manga", 30642, 12, "https://read/ch-{ep}", 1)])
        self.assertEqual(db.setting("theme")["art"], "/api/cover?media=1900")
        self.assertEqual(db.setting("search"), "https://s/{q}")
        f = db.conn().execute("SELECT * FROM friends").fetchone()
        self.assertEqual((f["name"], f["code"], json.loads(f["items"])), ("Nevine", "abc", [{"name": "X", "id": 1}]))
        self.assertEqual(rep["manga"], 1)

    def test_theme_art_without_match_is_dropped(self):
        v = V1(os.path.join(self.tmp.name, "v1"))
        v.add(row("Lonely"))
        v.settings = {"theme": {"title": "Lonely", "art": "/api/cover?name=Lonely"}, "look": "neon"}
        self.run_migrate(v.write())
        self.assertNotIn("art", db.setting("theme"))
        self.assertEqual(db.setting("look"), "neon")


class NothingLost(Base):
    """Review round 1: links, progress and ratings that used to be dropped without a word."""

    def setUp(self):
        super().setUp()
        v = V1(os.path.join(self.tmp.name, "v1"))
        chain_show(v, 1000, "A", "S1 E2", "started", links="2=http://a2; 1=http://a1; 1=http://a1-again")
        chain_show(v, 1000, "A S2", "", "not started", match=1201, links="2=http://b2; 1=http://b1")
        chain_show(v, 2000, "Far", "S5", "started", seasons=((12,), (12,)))
        chain_show(v, 3000, "Q", "S2 E1", "started", rating="9")
        chain_show(v, 3000, "Q one", "", "not started", rating="6")
        chain_show(v, 3000, "Q again", "", "not started", rating="4")
        self.rep = self.run_migrate(v.write())
        self.assertTrue(self.rep["ok"], self.rep)

    def test_second_link_kept(self):
        s, ents = self.show("A")
        m = self.by_media(ents)
        self.assertEqual((m[1101]["link"], m[1201]["link"]), ("http://a1", "http://a2"))
        for url in ("http://b2", "http://b1", "http://a1-again"):
            self.assertIn(url, s["notes"])
        self.assertIn("Watch link for season 2: http://b2", s["notes"])
        self.assertTrue(any("second watch link" in n for n in self.rep["notes"]))

    def test_season_past_the_end_without_episode(self):
        s, ents = self.show("Far")
        self.assertEqual([e["watched"] for e in ents], [12, 12])
        self.assertIn("1.x progress: S5", s["notes"])
        self.assertTrue(any(n.startswith("Far: progress S5") for n in self.rep["notes"]))

    def test_second_rating_kept(self):
        s, ents = self.show("Q")
        self.assertEqual(s["rating"], 9)
        e = self.by_media(ents)[3101]
        self.assertEqual(e["rating"], 6)
        self.assertIn("Rating from Q again: 4", e["notes"])
        self.assertTrue(any("Q again: its rating 4" in n for n in self.rep["notes"]))


class AllOrNothing(Base):
    def test_all_or_nothing(self):
        src = copy_dev(os.path.join(self.tmp.name, "v1"))
        before = hashes(src)
        calls = []

        def boom(c, **f):
            calls.append(f)
            if len(calls) == 5:
                raise RuntimeError("disk full")
            return migrate.__dict__["_real_insert_event"](c, **f)

        migrate._real_insert_event = migrate._insert_event
        try:
            with mock.patch.object(migrate, "_insert_event", boom):
                rep = self.run_migrate(src, data_dir=self.data)
        finally:
            del migrate._real_insert_event
        self.assertFalse(rep["ok"])
        self.assertIn("disk full", rep["error"])
        c = db.conn()
        for t in ("shows", "entries", "media", "events", "settings", "friends"):
            self.assertEqual(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0, t)
        self.assertIsNone(db.meta("migrated_from"))
        self.assertFalse(db.meta("migration_report")["ok"])
        after = hashes(src)
        self.assertEqual(before, after)
        self.assertFalse(os.path.exists(os.path.join(self.data, "covers")))

    def test_damaged_file(self):
        src = copy_dev(os.path.join(self.tmp.name, "v1"))
        with open(os.path.join(src, "seasons.json"), "w") as f:
            f.write("{not json")
        rep = self.run_migrate(src)
        self.assertEqual((rep["ok"], rep["error"]), (False, "seasons.json is damaged"))
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0], 0)


class Startup(Base):
    def test_sheet_renamed_once(self):
        app = os.path.join(self.tmp.name, "app")
        src = copy_dev(os.path.join(app, "data"))
        for f in ("123.jpg", "u-abc", "u-abc.type", "notes.txt"):
            with open(os.path.join(src, "covers", f), "wb") as fh:
                fh.write(b"x")
        out, err = quiet()
        with mock.patch.object(paths, "APP_ROOT", app), mock.patch.object(paths, "DATA_DIR", self.data), out, err:
            self.assertEqual(migrate.find_v1(app, self.data), src)
            rep = migrate.maybe_migrate()
            self.assertTrue(rep["ok"], rep)
            self.assertIsNone(migrate.find_v1(app, self.data))
            self.assertIsNone(migrate.maybe_migrate())
        files = os.listdir(src)
        self.assertIn("Anime Watch List (before 2.0).xlsx", files)
        self.assertIn("Manga List (before 2.0).xlsx", files)
        self.assertNotIn("Anime Watch List.xlsx", files)
        self.assertNotIn("Manga List.xlsx", files)
        self.assertEqual(sorted(os.listdir(os.path.join(self.data, "covers"))), ["123.jpg", "u-abc", "u-abc.type"])
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0], 17)

    def test_data_folder_holding_the_sheet(self):
        copy_dev(os.path.join(self.tmp.name, "legacy"))
        self.assertEqual(migrate.find_v1(os.path.join(self.tmp.name, "noapp"), os.path.join(self.tmp.name, "legacy")),
                         os.path.join(self.tmp.name, "legacy"))
        self.assertIsNone(migrate.find_v1(os.path.join(self.tmp.name, "noapp"), self.data))

    def test_dry_run_changes_nothing(self):
        src = copy_dev(os.path.join(self.tmp.name, "v1"))
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(migrate.cli(["--migrate-dry-run", "--from", src]), 0)
        self.assertIn("Anime: 17 shows from 18 rows", out.getvalue())
        self.assertIn("Anime Watch List.xlsx", os.listdir(src))
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0], 0)
        rep = migrate.migrate(src, dry_run=True)
        self.assertTrue(rep["ok"])
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0], 0)
        self.assertIsNone(db.meta("migration_report"))


class OlderSeasonsCache(Base):
    """1.3.x saved seasons.json without "v", 1.4.0-1.4.1 with v2, 1.4.2 with v3: same shape, still read (final review I4)."""

    def test_older_versions_are_read(self):
        v = V1(os.path.join(self.tmp.name, "v1"))
        for base, name, ver in ((1000, "No version", None), (2000, "Version two", 2), (3000, "Version three", 3)):
            chain_show(v, base, name, "S3 E4", "started", seasons=((12,), (13,), (12,)))
            if ver is None:
                v.seasons[name].pop("v")
            else:
                v.seasons[name]["v"] = ver
            v.seasons[name].pop("rel")   # "rel" came with v4
        chain_show(v, 4000, "Version nine", "S3 E4", "started", seasons=((12,), (13,), (12,)))
        v.seasons["Version nine"]["v"] = 9   # not a shape 1.x ever wrote
        rep = self.run_migrate(v.write())
        self.assertTrue(rep["ok"], rep)
        for name in ("No version", "Version two", "Version three"):
            self.assertEqual([(e["season"], e["watched"]) for e in self.show(name)[1]], [(1, 12), (2, 13), (3, 4)], name)
            self.assertNotIn("1.x progress", self.show(name)[0]["notes"])
        self.assertEqual(len(self.show("Version nine")[1]), 1)

    def test_damaged_entry_is_skipped(self):
        v = V1(os.path.join(self.tmp.name, "v1"))
        chain_show(v, 1000, "Odd", "S1 E4", "started")
        v.seasons["Odd"]["seasons"] = [{"parts": [{"id": "x"}]}]
        rep = self.run_migrate(v.write())
        self.assertTrue(rep["ok"], rep)
        self.assertEqual([(e["season"], e["watched"]) for e in self.show("Odd")[1]], [(1, 4)])


class ProgressAfterSeasonsLinked(Base):
    """A row 1.x never linked seasons for (or past the saved ones) keeps its S<n> E<m> until the resolver links the
    seasons, then it is spread over them (final review I4)."""

    def setUp(self):
        super().setUp()
        from animus import library, resolver
        from tests import libhelp
        self.library, self.h = library, libhelp
        p = mock.patch.object(resolver, "wake")
        p.start()
        self.addCleanup(p.stop)
        v = V1(os.path.join(self.tmp.name, "v1"))
        v.add(row("Mob", "S3 E4", "started"), 1)                   # matched, no seasons saved
        v.add(row("Done", "S2", "finished"), 10)
        v.add(row("Late", "S3", "not started"), 20)
        v.add(row("Watched since", "S3 E4", "started"), 30)
        chain_show(v, 9600, "Past the end", "S4 E3", "started", seasons=((12,), (12,)))
        self.rep = self.run_migrate(v.write())
        self.assertTrue(self.rep["ok"], self.rep)
        for base in (1, 10, 20, 30):
            for k, n in enumerate((12, 13, 12)):
                self.h.media(base + k, episodes=n)
        for k in range(1, 5):
            self.h.media(9600 + 100 * k + 1, episodes=12)

    def chain(self, base, n=3):
        return [{"media_id": base + k, "season": k + 1, "part": 1} for k in range(n)]

    def sync(self, title, chain):
        sid = self.show(title)[0]["id"]
        self.library.sync_chain(sid, chain, [])
        return [(e["season"], e["watched"], e["counted"]) for e in self.show(title)[1]]

    def key(self, title):
        return db.meta(f"v1_progress:{self.show(title)[0]['id']}")

    def test_spread_once_the_seasons_are_linked(self):
        self.assertIsNotNone(self.key("Mob"))
        self.assertIn("1.x progress: S3 E4", self.show("Mob")[0]["notes"])
        self.assertEqual(self.sync("Mob", self.chain(1, 2)), [(1, 0, 1), (2, 0, 1)])   # season 3 not linked yet: wait
        self.assertIsNotNone(self.key("Mob"))
        self.assertEqual(self.sync("Mob", self.chain(1)), [(1, 12, 1), (2, 13, 1), (3, 4, 1)])
        self.assertIsNone(self.key("Mob"))
        self.assertNotIn("1.x progress", self.show("Mob")[0]["notes"])
        self.assertEqual(self.sync("Mob", self.chain(1)), [(1, 12, 1), (2, 13, 1), (3, 4, 1)])   # once only

    def test_finished_and_not_started(self):
        self.assertEqual(self.show("Done")[0]["override"], "finished")   # lengths weren't known at migration
        self.assertEqual(self.sync("Done", self.chain(10)), [(1, 12, 1), (2, 13, 1), (3, 0, 1)])
        self.assertIsNone(self.show("Done")[0]["override"])   # now they are: season 3 is simply not watched yet
        self.assertEqual(self.sync("Late", self.chain(20)), [(1, 0, 0), (2, 0, 0), (3, 0, 1)])

    def test_past_the_saved_seasons(self):
        chain = [{"media_id": 9600 + 100 * k + 1, "season": k, "part": 1} for k in range(1, 5)]
        self.assertEqual(self.sync("Past the end", chain), [(1, 12, 1), (2, 12, 1), (3, 12, 1), (4, 3, 1)])

    def test_key_follows_a_gathered_show(self):
        mob = self.show("Mob")[0]["id"]
        other, _ = self.h.show("Mob II", entries=[{"media_id": 2}])
        with db.tx() as c:
            self.library.absorb(c, other, mob, False)
        self.assertIsNotNone(db.meta(f"v1_progress:{other}"))
        self.assertIsNone(db.meta(f"v1_progress:{mob}"))

    def test_progress_gathered_in_after_migration_is_kept(self):
        mob = self.show("Mob")[0]["id"]
        other, _ = self.h.show("Mob III", entries=[{"media_id": 3, "watched": 10}])   # added in 2.0, no event
        with db.tx() as c:
            self.library.absorb(c, mob, other, False)
        self.assertEqual(self.sync("Mob", self.chain(1)), [(1, 0, 1), (2, 0, 1), (3, 10, 1)])
        self.assertIsNone(self.key("Mob"))
        self.assertIn("1.x progress: S3 E4", self.show("Mob")[0]["notes"])   # not applied: the note stays

    def test_key_goes_with_a_removed_show(self):
        last = db.conn().execute("SELECT MAX(id) FROM shows").fetchone()[0]
        self.assertEqual(self.show("Past the end")[0]["id"], last)
        self.assertIsNotNone(db.meta(f"v1_progress:{last}"))
        self.library.remove_show(last)
        self.assertIsNone(db.meta(f"v1_progress:{last}"))
        for i in (50, 51, 52, 53):
            self.h.media(i)
        ch = self.library.create_show("anime", media_id=50)
        self.assertEqual(ch["shows"][0]["id"], last)   # the id is used again
        self.assertEqual(self.sync(ch["shows"][0]["title"], self.chain(50, 4)), [(1, 0, 1), (2, 0, 1), (3, 0, 1), (4, 0, 1)])

    def test_key_goes_when_the_last_entry_moves(self):
        mob, (e,) = self.show("Mob")
        other, _ = self.h.show("Elsewhere", entries=[{"media_id": 60}])
        self.library.move_entry(e["id"], other)
        self.assertIsNone(db.meta(f"v1_progress:{mob['id']}"))

    def test_key_of_another_show_is_not_used(self):
        # a key left behind by some other path: the show under that id now isn't the migrated one
        mob = self.show("Mob")[0]["id"]
        with db.tx() as c:
            c.execute("DELETE FROM entries WHERE show_id = ?", (mob,))
            c.execute("INSERT INTO entries(show_id, media_id, kind, season, part, position) VALUES(?, 40, 'season', 1, 1, 0)",
                      (mob,))
        for i in (40, 41, 42):
            self.h.media(i)
        self.assertEqual(self.sync("Mob", self.chain(40)), [(1, 0, 1), (2, 0, 1), (3, 0, 1)])
        self.assertIsNone(self.key("Mob"))

    def test_watched_since_migration_is_left_alone(self):
        s, (e,) = self.show("Watched since")
        self.library.set_progress(s["id"], [{"entry_id": e["id"], "watched": 2}])
        self.assertEqual(self.sync("Watched since", self.chain(30)), [(1, 2, 1), (2, 0, 1), (3, 0, 1)])
        self.assertIsNone(self.key("Watched since"))


class RoundTrip(Base):
    """2.0 -> back to 1.x -> edits in 1.x -> 2.0 again: the 1.x edits come over (final review C1)."""

    def start(self, app):
        out, err = quiet()
        with mock.patch.object(paths, "APP_ROOT", app), mock.patch.object(paths, "DATA_DIR", self.data), out, err:
            return migrate.maybe_migrate()

    def restart(self, app):
        from animus import updater
        db.close()
        updater.finish_going_back([self.data, os.path.join(app, "data")])
        db.open_db(os.path.join(self.data, "animus.db"))
        return self.start(app)

    def test_edits_made_in_1x_come_over(self):
        from animus import updater
        app = os.path.join(self.tmp.name, "app")
        v = V1(os.path.join(app, "data"))
        v.add(row("Frieren", "S1 E3", "started", rating="9"), 1, [season(1, [(1, 28)])])
        v.write()
        self.assertTrue(self.start(app)["ok"])
        with open(os.path.join(app, "server.py"), "w") as f:
            f.write('VERSION = "2.0.0"\n')
        os.makedirs(os.path.join(app, ".update-backup"))
        with open(os.path.join(app, ".update-backup", "server.py"), "w") as f:
            f.write('VERSION = "1.6.1"\n')
        updater.rollback(app, data_dir=self.data)
        self.assertIn("Anime Watch List.xlsx", os.listdir(v.path))
        self.assertIn("animus.db.before-1.x", os.listdir(self.data))
        # 1.x goes on with its sheet
        v.anime[0]["progress"] = "S1 E20"
        v.add(row("Dandadan", "S1 E5", "started"), 2, [season(1, [(2, 12)])])
        v.write()
        rep = self.restart(app)
        self.assertTrue(rep and rep["ok"], rep)
        _, ents = self.show("Frieren")
        self.assertEqual([e["watched"] for e in ents], [20])
        self.assertEqual([e["watched"] for e in self.show("Dandadan")[1]], [5])
        self.assertIn("Anime Watch List (before 2.0).xlsx", os.listdir(v.path))
        # what was in 2.0 before going back is kept aside, not lost
        old = __import__("sqlite3").connect(os.path.join(self.data, "animus.db.before-1.x"))
        try:
            self.assertEqual(old.execute("SELECT title FROM shows").fetchall(), [("Frieren",)])
        finally:
            old.close()


if __name__ == "__main__":
    unittest.main()
