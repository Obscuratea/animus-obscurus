from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from unittest import mock

import animus.api  # noqa: F401
from animus import catalog, db
from animus import http as router


def disc_node(i, ro="Romaji"):
    return {"id": i, "title": {"romaji": ro, "english": None, "native": "ネイティブ"}, "format": "TV", "episodes": 12,
            "duration": 24, "status": "RELEASING", "averageScore": 80, "popularity": 1000, "genres": ["Action"],
            "studios": {"nodes": [{"name": "TRIGGER"}]}, "coverImage": {"extraLarge": f"https://x.test/{i}.jpg"},
            "description": "A <i>show</i><br>about things.", "startDate": {"year": 2026, "month": 10, "day": 1},
            "nextAiringEpisode": {"episode": 3, "airingAt": 1793000000}}


def cal_row(i, fmt="TV", adult=False):
    return {"airingAt": 1793000000 + i, "episode": 4, "media": {
        "id": i, "format": fmt, "episodes": 12, "isAdult": adult, "popularity": 50,
        "title": {"romaji": f"R{i}", "english": f"E{i}", "native": None}, "coverImage": {"large": f"https://x.test/{i}.jpg"}}}


class Fake:
    """Stands in for anilist.gql: answers from pages, counts calls, can be made to fail."""

    def __init__(self, pages):
        self.pages, self.calls, self.fail = pages, 0, False

    def __call__(self, query, variables, key="Media", background=False, cost=1):
        self.calls += 1
        if self.fail:
            raise RuntimeError("AniList is busy, try again in a minute")
        return self.pages[variables["page"] - 1]


class CatalogCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.open_db(os.path.join(self.tmp.name, "animus.db"))
        self.now = time.time()
        p = mock.patch.object(catalog.time, "time", lambda: self.now)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def season_now(self):
        lt = time.localtime(self.now)
        return catalog.SEASONS[(lt.tm_mon - 1) // 3], lt.tm_year

    def test_discover_pages_and_shape(self):
        fake = Fake([{"media": [disc_node(1)], "pageInfo": {"hasNextPage": True}},
                     {"media": [disc_node(2)], "pageInfo": {"hasNextPage": False}}])
        with mock.patch.object(catalog.anilist, "gql", fake):
            ent = catalog.discover(*self.season_now())
        self.assertEqual(fake.calls, 2)
        self.assertEqual([s["id"] for s in ent["shows"]], [1, 2])
        s = ent["shows"][0]
        self.assertEqual((s["title"], s["ro"], s["jp"], s["studio"], s["desc"]), ("Romaji", "Romaji", "ネイティブ", "TRIGGER", "A show about things."))
        self.assertEqual(s["next"], {"episode": 3, "at": 1793000000})
        self.assertEqual(s["cover"], "https://x.test/1.jpg")

    def test_discover_ttl_current_season(self):
        fake = Fake([{"media": [disc_node(1)], "pageInfo": {"hasNextPage": False}}])
        season, year = self.season_now()
        with mock.patch.object(catalog.anilist, "gql", fake):
            catalog.discover(season, year)
            self.now += 3 * 3600 - 60
            catalog.discover(season, year)
            self.assertEqual(fake.calls, 1)
            self.now += 120
            catalog.discover(season, year)
            self.assertEqual(fake.calls, 2)

    def test_discover_ttl_old_season(self):
        fake = Fake([{"media": [disc_node(1)], "pageInfo": {"hasNextPage": False}}])
        with mock.patch.object(catalog.anilist, "gql", fake):
            catalog.discover("SPRING", 2001)
            self.now += 7 * 24 * 3600 - 60
            catalog.discover("SPRING", 2001)
            self.assertEqual(fake.calls, 1)
            self.now += 120
            catalog.discover("SPRING", 2001)
            self.assertEqual(fake.calls, 2)

    def test_discover_stale_on_failure(self):
        fake = Fake([{"media": [disc_node(1)], "pageInfo": {"hasNextPage": False}}])
        with mock.patch.object(catalog.anilist, "gql", fake):
            first = catalog.discover("SPRING", 2001)
            self.now += 30 * 24 * 3600
            fake.fail = True
            self.assertEqual(catalog.discover("SPRING", 2001), first)
            with self.assertRaisesRegex(RuntimeError, "busy"):
                catalog.discover("FALL", 2001)   # nothing saved: the error goes to the page

    def test_calendar_filters_and_ttls(self):
        rows = [cal_row(1), cal_row(2, adult=True), cal_row(3, fmt="MUSIC"), cal_row(4, fmt="ONA")]
        fake = Fake([{"airingSchedules": rows, "pageInfo": {"hasNextPage": False}}])
        future = int(self.now) - 86400   # the window ends in the future: 1 h
        with mock.patch.object(catalog.anilist, "gql", fake):
            ent = catalog.calendar(future, 7)
            self.assertEqual([r["id"] for r in ent["items"]], [1, 4])
            self.assertEqual(ent["items"][0], {"id": 1, "title": "E1", "ro": "R1", "jp": "R1", "cover": "https://x.test/1.jpg",
                                               "at": 1793000001, "ep": 4, "eps": 12, "format": "TV", "pop": 50})
            self.now += 3500
            catalog.calendar(future, 7)
            self.assertEqual(fake.calls, 1)
            self.now += 200
            catalog.calendar(future, 7)
            self.assertEqual(fake.calls, 2)
            past = int(self.now) - 30 * 86400   # a past week: 30 days
            catalog.calendar(past, 7)
            self.now += 29 * 86400
            catalog.calendar(past, 7)
            self.assertEqual(fake.calls, 3)
            fake.fail = True
            self.now += 2 * 86400
            self.assertEqual([r["id"] for r in catalog.calendar(past, 7)["items"]], [1, 4])   # stale copy

    def test_calendar_prunes_old_weeks(self):
        fake = Fake([{"airingSchedules": [cal_row(1)], "pageInfo": {"hasNextPage": False}}])
        with mock.patch.object(catalog.anilist, "gql", fake):
            catalog.calendar(1_700_000_000, 7)
            self.now += 61 * 86400
            catalog.calendar(1_700_604_800, 7)
        keys = [r[0] for r in db.conn().execute("SELECT key FROM cache")]
        self.assertEqual(keys, ["calendar:1700604800-7"])

    def test_routes_validate(self):
        def get(path, **q):
            with redirect_stderr(io.StringIO()):   # the router prints the traceback of a failed call
                resp = router.dispatch(router.Request("GET", path, q, {}, {}, b""))
            return resp.status, json.loads(resp.body)
        self.assertEqual(get("/api/discover", season="autumn", year="2020"), (400, {"error": "bad season"}))
        self.assertEqual(get("/api/discover", season="fall", year="1900"), (400, {"error": "bad season"}))
        self.assertEqual(get("/api/discover", season="fall", year="x"), (400, {"error": "bad season"}))
        self.assertEqual(get("/api/calendar", start="5", days="7"), (400, {"error": "bad range"}))
        self.assertEqual(get("/api/calendar", start="1793000000", days="9"), (400, {"error": "bad range"}))
        self.assertEqual(get("/api/random", kind="weird")[0], 400)
        self.assertEqual(get("/api/random", n="x")[0], 400)
        self.assertEqual(get("/api/find", kind="film", q="x")[0], 400)
        self.assertEqual(get("/api/manga/browse", sort="hot")[0], 400)
        self.assertEqual(get("/api/manga/browse", origin="US")[0], 400)
        self.assertEqual(get("/api/manga/browse", genre="Cooking")[0], 400)
        self.assertEqual(get("/api/manga/random", kind="weird")[0], 400)
        with mock.patch.object(catalog.anilist, "gql", side_effect=RuntimeError("AniList is busy, try again in a minute")):
            self.assertEqual(get("/api/discover", season="fall", year="1999"),
                             (503, {"error": "AniList is busy, try again in a minute"}))

    def test_random_and_manga(self):
        node = dict(disc_node(7))
        with mock.patch.object(catalog.anilist, "gql", side_effect=[{"id": 200}] + [{"media": [node]}] * 3) as g:
            catalog.random_top[:] = [0, 0.0]
            shows = catalog.random_picks("gems", 2)
        self.assertEqual([s["id"] for s in shows], [7])
        q = g.call_args_list[1][0][0]
        self.assertIn("averageScore_greater:70,popularity_greater:2000,popularity_lesser:20000", q)
        self.assertIn("format_in:[TV,MOVIE]", q)
        self.assertEqual(len(g.call_args_list[1][0][1]["ids"]), 200)   # capped at the top id

        m = {"id": 9, "title": {"romaji": "R", "english": None, "native": None}, "coverImage": {"large": "L"},
             "description": None, "startDate": {"year": 2001}}
        with mock.patch.object(catalog.anilist, "gql", return_value={"media": [m], "pageInfo": {"hasNextPage": True}}) as g:
            out = catalog.manga_browse("top", "KR", "Sci-Fi", "space", 2)
            catalog.manga_browse("top", "KR", "Sci-Fi", "space", 2)   # cached
        self.assertEqual(g.call_count, 1)
        q = g.call_args[0][0]
        for part in ("sort:SCORE_DESC", "countryOfOrigin:KR", 'genre:"Sci-Fi"', 'search:"space"', "popularity_greater:5000"):
            self.assertIn(part, q)
        self.assertTrue(out["more"])
        e = out["shows"][0]
        self.assertEqual((e["title"], e["jp"], e["cover"], e["year"], e["url"]), ("R", "R", "L", 2001, "https://anilist.co/manga/9"))


if __name__ == "__main__":
    unittest.main()
