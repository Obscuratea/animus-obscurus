from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import threading
import unittest
from unittest import mock

import animus.api  # noqa: F401  (registers every route)
from animus import anilist, db, imports, library, resolver
from animus.http import ApiError, Handler, Server
from tests import libhelp as h

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "imports")


def read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def node(id, mal, fmt="TV", status="FINISHED", eps=12, nxt=None):
    """A hand-written AniList node in SEASON_FIELDS shape plus idMal."""
    return {"id": id, "idMal": mal, "format": fmt, "status": status, "episodes": eps,
            "title": {"romaji": f"Show {id}", "english": None, "native": None}, "coverImage": {"large": f"http://x/{id}.jpg"},
            "nextAiringEpisode": {"episode": nxt, "airingAt": 4102444800} if nxt else None, "relations": {"edges": []}}


ANILIST = {m: node(a, m) for m, a in ((1001, 5001), (1003, 5003), (1004, 5004), (1005, 5005), (1010, 5010), (1011, 5011))}
ANILIST[1002] = node(5002, 1002, status="RELEASING", eps=24, nxt=9)
ANILIST[1006] = node(5006, 1006, fmt="MOVIE", eps=1)


class FakeAniList:
    def __init__(self, nodes=ANILIST, fail=False):
        self.nodes, self.fail, self.calls = nodes, fail, []

    def __call__(self, query, variables, key="Media", background=False, cost=1):
        self.calls.append((key, list(variables["ids"]), background))
        if self.fail:
            raise RuntimeError("AniList is busy, try again in a minute")
        return {"media": [self.nodes[i] for i in variables["ids"] if i in self.nodes]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = h.open_temp()
        self.wake = mock.patch.object(resolver, "wake").start()
        self.addCleanup(mock.patch.stopall)
        self.al = FakeAniList()
        mock.patch.object(anilist, "gql", self.al).start()

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def show(self, title):
        return db.conn().execute("SELECT * FROM shows WHERE title = ?", (title,)).fetchone()

    def entry(self, title):
        return db.conn().execute("SELECT * FROM entries WHERE show_id = ?", (self.show(title)["id"],)).fetchone()

    def status(self, title):
        c = db.conn()
        s = self.show(title)
        es = c.execute("SELECT * FROM entries WHERE show_id = ?", (s["id"],)).fetchall()
        return library.show_status(s, es, library.get_media(c, [e["media_id"] for e in es]))


class Mal(Base):
    def setUp(self):
        super().setUp()
        h.show("Iota Existing", entries=[{"query": "Iota Existing", "watched": 12}])
        h.media(5010, status="FINISHED", episodes=12)
        h.media(5000, episodes=12)
        self.parent, _ = h.show("Kappa Parent", entries=[{"media_id": 5000, "watched": 12},
                                                         {"media_id": 5010, "on_list": 0, "counted": 0}])

    def run_mal(self):
        return imports.import_list("mal", read("mal.xml"))

    def test_counts(self):
        r = self.run_mal()
        self.assertEqual((r["added"], r["merged"], r["skipped"], r["wont"], r["events"]), (10, 1, 1, 0, 7))
        self.assertIn("Added 11 shows from MyAnimeList (1 already on your list)", r["note"])
        self.assertIn("Watch dates for 5 shows went into Stats", r["note"])

    def test_ids_ask_anilist_once_in_foreground(self):
        self.run_mal()
        self.assertEqual(len(self.al.calls), 1)
        key, ids, bg = self.al.calls[0]
        self.assertEqual((key, bg, len(ids)), ("Page", False, 12))

    def test_statuses_ratings_progress(self):
        self.run_mal()
        want = {"Alpha Quest": ("finished", 9, 12), "Beta Days": ("watching", None, 5), "Gamma Break": ("hold", 6, 3),
                "Delta Fall": ("dropped", 4, 2), "Epsilon Plans": ("plan", None, 0), "Zeta Movie": ("finished", 8, 1),
                "Eta Unknown": ("finished", 7, 26), "Lambda Undated": ("finished", 10, 12), "Mu Bad Date": ("finished", 3, 12)}
        for title, (status, rating, watched) in want.items():
            self.assertEqual((self.status(title), self.show(title)["rating"], self.entry(title)["watched"]),
                             (status, rating, watched), title)

    def test_matched_by_id_and_by_name(self):
        self.run_mal()
        e = self.entry("Alpha Quest")
        self.assertEqual((e["media_id"], e["match_manual"], e["kind"]), (5001, 1, "season"))
        self.assertEqual(self.show("Alpha Quest")["root_media"], 5001)
        self.assertEqual(self.entry("Zeta Movie")["kind"], "movie")
        e = self.entry("Eta Unknown")   # id AniList doesn't know: created by name for the resolver
        self.assertEqual((e["media_id"], e["query"], e["match_manual"]), (None, "Eta Unknown", 0))
        self.assertEqual(self.entry("Theta Film")["kind"], "movie")
        self.assertEqual(self.status("Theta Film"), "plan")
        self.wake.assert_called()

    def test_linked_entry_goes_on_the_list(self):
        r = self.run_mal()
        e = db.conn().execute("SELECT * FROM entries WHERE media_id = 5010").fetchone()
        self.assertEqual((e["show_id"], e["on_list"], e["counted"], e["watched"]), (self.parent, 1, 1, 6))
        self.assertEqual(self.show("Kappa Parent")["rating"], 5)
        self.assertEqual(r["merged"], 1)

    def test_linked_entry_keeps_more_progress(self):
        with db.tx() as c:   # watched further than the import says (an optional entry with progress)
            c.execute("UPDATE entries SET watched = 10 WHERE media_id = 5010")
        self.run_mal()
        e = db.conn().execute("SELECT * FROM entries WHERE media_id = 5010").fetchone()
        self.assertEqual((e["on_list"], e["watched"]), (1, 10))

    def test_dated_events(self):
        self.run_mal()
        ev = [e for e in h.events() if e["source"] == "import"]
        self.assertEqual(len(ev), 7)
        by = {(e["show_title"], e["kind"]): e for e in ev}
        self.assertEqual(by["Alpha Quest", "finished"]["t"], 1616198400)   # 2021-03-20 UTC
        self.assertEqual(by["Alpha Quest", "finished"]["delta"], 12)
        self.assertEqual(by["Alpha Quest", "finished"]["label"], "Alpha Quest · Finished")
        self.assertEqual((by["Alpha Quest", "started"]["t"], by["Alpha Quest", "started"]["delta"]), (1609632000, 0))
        self.assertEqual(by["Beta Days", "started"]["delta"], 5)      # not finished: the start carries the progress
        self.assertEqual(by["Zeta Movie", "finished"]["delta"], 1)
        self.assertNotIn(("Eta Unknown", "started"), by)              # same day start and finish: one event
        self.assertEqual(by["Eta Unknown", "finished"]["delta"], 26)
        self.assertEqual(by["Iota Existing", "finished"]["show_id"], self.show("Iota Existing")["id"])
        self.assertFalse({"Lambda Undated", "Mu Bad Date", "Gamma Break"} & {k[0] for k in by})
        for e in ev:
            self.assertIsNone(e["before"])
            self.assertEqual(e["undone"], 0)
        self.assertFalse([e for e in h.events() if e["kind"] == "add"])

    def test_reimport_adds_nothing(self):
        self.run_mal()
        shows = db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0]
        evs = len(h.events())
        r = self.run_mal()
        self.assertEqual((r["added"], r["merged"], r["skipped"], r["events"]), (0, 0, 12, 0))
        self.assertTrue(r["note"].startswith("Nothing new: all 12 shows are already on your list"))
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM shows").fetchone()[0], shows)
        self.assertEqual(len(h.events()), evs)

    def test_import_events_are_not_undoable(self):
        self.run_mal()
        with self.assertRaises(ApiError) as cm:
            library.undo()
        self.assertEqual(cm.exception.status, 409)
        sid = self.show("Alpha Quest")["id"]
        ch = library.update_show(sid, {"notes": "hi"})
        library.undo(ch["event"]["id"])
        self.assertEqual(self.show("Alpha Quest")["notes"], "")
        self.assertEqual(len([e for e in h.events() if e["source"] == "import"]), 7)
        self.assertTrue(all(e["undone"] == 0 for e in h.events() if e["source"] == "import"))
        self.assertTrue(all(not e["undoable"] for e in library.list_events() if e["source"] == "import"))

    def test_anilist_down_falls_back_to_names(self):
        self.al.fail = True
        with contextlib.redirect_stdout(io.StringIO()) as out:
            r = self.run_mal()
        self.assertIn("lookup failed", out.getvalue())
        self.assertFalse(self.al.calls[0][2])   # foreground: fails fast instead of holding the request
        self.assertEqual((r["added"], r["merged"], r["skipped"]), (11, 0, 1))   # no ids: Kappa is a new show
        self.assertIn("AniList didn't answer for 12 shows", r["note"])
        self.assertIsNone(self.entry("Alpha Quest")["media_id"])
        self.assertEqual(self.status("Alpha Quest"), "finished")   # length unknown: override
        self.assertEqual(self.show("Alpha Quest")["override"], "finished")

    def test_lookup_batches_of_50(self):
        self.al.nodes = {}
        imports.lookup_mal(range(1, 121))
        self.assertEqual([len(c[1]) for c in self.al.calls], [50, 50, 20])

    def test_failed_page_keeps_earlier_pages_and_stops(self):
        class Flaky(FakeAniList):
            def __call__(s, query, variables, **kw):
                if len(s.calls) == 1:
                    s.calls.append(None)
                    raise RuntimeError("busy")
                return super().__call__(query, variables, **kw)
        al = Flaky({i: node(9000 + i, i) for i in range(1, 121)})
        with mock.patch.object(anilist, "gql", al), contextlib.redirect_stdout(io.StringIO()):
            nodes, unasked = imports.lookup_mal(range(1, 121))
        self.assertEqual((len(nodes), unasked, len(al.calls)), (50, 70, 2))
        self.assertEqual(sorted(nodes)[-1], 50)

    def test_hostile_xml_refused(self):
        bomb = ('<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
                '<myanimelist><anime><series_title>&b;</series_title></anime></myanimelist>')
        for text in (bomb, bomb.replace("<!DOCTYPE", "<!doctype"), '<!ENTITY x "y"><myanimelist><anime/></myanimelist>'):
            with self.assertRaises(ApiError) as cm:
                imports.import_list("mal", text)
            self.assertEqual(cm.exception.status, 400)
        self.assertEqual(self.al.calls, [])

    def test_not_mal(self):
        for text in ("", "not xml", "<myanimelist></myanimelist>", "<a><manga/></a>"):
            with self.assertRaises(ApiError) as cm:
                imports.import_list("mal", text)
            self.assertEqual(cm.exception.status, 400)
        self.assertEqual(self.al.calls, [])


class AnimePlanet(Base):
    def setUp(self):
        super().setUp()
        h.show("Alpha Quest", entries=[{"query": "Alpha Quest", "watched": 3}])

    def run_ap(self):
        return imports.import_list("animeplanet", read("animeplanet.json"))

    def test_counts_and_notes(self):
        r = self.run_ap()
        self.assertEqual((r["added"], r["merged"], r["skipped"], r["wont"], r["events"]), (6, 0, 1, 1, 4))
        self.assertIn('Added 6 shows from Anime-Planet (1 already on your list), 1 "won\'t watch" left out', r["note"])
        self.assertEqual(self.al.calls, [])   # no ids: the resolver matches names

    def test_statuses_ratings_progress(self):
        self.run_ap()
        want = {"Nu Watching": ("watching", 7, 4), "Xi Watched": ("finished", 10, 12), "Omicron Want": ("plan", None, 0),
                "Pi Stalled": ("hold", 4, 3), "Rho Dropped": ("dropped", 3, 2), "Tau Film": ("finished", 8, 1)}
        for title, (status, rating, watched) in want.items():
            self.assertEqual((self.status(title), self.show(title)["rating"], self.entry(title)["watched"]),
                             (status, rating, watched), title)
        self.assertIsNone(self.show("Sigma Wont"))
        self.assertEqual(self.entry("Nu Watching")["media_id"], None)
        self.wake.assert_called()

    def test_events(self):
        self.run_ap()
        by = {(e["show_title"], e["kind"]): e for e in h.events()}
        self.assertEqual(len(by), 4)
        self.assertEqual((by["Nu Watching", "started"]["t"], by["Nu Watching", "started"]["delta"]), (1675282500, 4))
        self.assertEqual((by["Xi Watched", "finished"]["delta"], by["Xi Watched", "started"]["delta"]), (12, 0))
        self.assertEqual(by["Tau Film", "finished"]["t"], 1622937600)
        self.assertTrue(all(e["source"] == "import" for e in by.values()))

    def test_reimport(self):
        self.run_ap()
        r = self.run_ap()
        self.assertEqual((r["added"], r["skipped"], r["wont"], r["events"]), (0, 7, 1, 0))

    def test_not_animeplanet(self):
        for text in ("", "nope", "{}", '{"entries": []}', '[{"foo": 1}]', "3"):
            with self.assertRaises(ApiError) as cm:
                imports.import_list("animeplanet", text)
            self.assertEqual(cm.exception.status, 400, text)

    def test_bare_list_and_title_key(self):
        r = imports.import_list("animeplanet", json.dumps([{"title": "Bare One", "status": "watching", "eps": 2}]))
        self.assertEqual(r["added"], 1)
        self.assertEqual(self.entry("Bare One")["watched"], 2)


class ExportTime(unittest.TestCase):
    def test_values(self):
        t = imports.export_time
        self.assertEqual(t("2021-03-20"), 1616198400)
        self.assertEqual(t("2023-02-01 20:15:00+00"), 1675282500)
        self.assertEqual(t("2023-02-01T20:15:00Z"), 1675282500)
        for v in (None, "", "0000-00-00", "garbage", "2021-13-40"):
            self.assertEqual(t(v), 0)

    def test_dated_events(self):
        d = imports.dated_events
        self.assertEqual(d(5, 100, 100 + 3600), [("finished", 100 + 3600, 5)])   # same day: finish only
        self.assertEqual(d(5, 100, 100 + 2 * 86400), [("finished", 100 + 2 * 86400, 5), ("started", 100, 0)])
        self.assertEqual(d(5, 100, 0), [("started", 100, 5)])
        self.assertEqual(d(5, 0, 0), [])


class Api(Base):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, body):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        c.request("POST", "/api/import", json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    def test_import(self):
        st, d = self.post({"format": "mal", "text": read("mal.xml")})
        self.assertEqual(st, 200, d)
        self.assertEqual(set(d), {"added", "merged", "skipped", "wont", "events", "note"})
        self.assertEqual((d["added"], d["merged"], d["skipped"]), (12, 0, 0))   # nothing on the list yet, no linked entries

    def test_errors(self):
        self.assertEqual(self.post({"format": "csv", "text": "x"})[0], 400)
        self.assertEqual(self.post({"format": "mal"})[0], 400)
        st, d = self.post({"format": "animeplanet", "text": "nope"})
        self.assertEqual(st, 400)
        self.assertIn("Anime-Planet", d["error"])


if __name__ == "__main__":
    unittest.main()
