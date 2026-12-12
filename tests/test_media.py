from __future__ import annotations

import os
import tempfile
import time
import unittest

from animus import db, media

SEASON_NODE = {"id": 195516, "format": "TV", "status": "RELEASING", "episodes": 24,
               "title": {"romaji": "Kusuriya no Hitorigoto 3rd Season", "english": "The Apothecary Diaries Season 3",
                         "native": "薬屋のひとりごと 第3期"},
               "coverImage": {"large": "https://img/large.jpg"},
               "nextAiringEpisode": {"episode": 6, "airingAt": 1793973600},
               "relations": {"edges": [{"relationType": "PREQUEL",
                                        "node": {"id": 176496, "format": "TV",
                                                 "title": {"romaji": "Kusuriya no Hitorigoto 2nd Season",
                                                           "english": "The Apothecary Diaries Season 2"}}}]}}


def tag(name, rank, spoil=False, media_spoil=False):
    return {"name": name, "rank": rank, "isGeneralSpoiler": spoil, "isMediaSpoiler": media_spoil}


INFO_NODE = {"id": 195516, "idMal": 61987, "format": "TV", "status": "RELEASING", "isAdult": False, "seasonYear": 2026,
             "startDate": {"year": 2026, "month": 10, "day": 2}, "genres": ["Drama", "Mystery"], "synonyms": ["KusuriHito 3"],
             "averageScore": 85, "description": "In the aftermath<br>of <i>everything</i>.",
             "title": {"romaji": "Kusuriya no Hitorigoto 3rd Season", "english": "The Apothecary Diaries Season 3",
                       "native": "薬屋のひとりごと 第3期"},
             "tags": [tag("Medicine", 90), tag("Spoiler", 95, spoil=True), tag("Twist", 99, media_spoil=True),
                      tag("Low", 59), tag("Drama", 80)] + [tag(f"T{i}", 61 + i) for i in range(9)]}


class Upserts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.open_db(os.path.join(self.tmp.name, "animus.db"))

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def row(self, i=195516):
        return media.get_media(db.conn(), [i])[i]

    def test_node_then_info_keeps_both(self):
        with db.tx() as c:
            media.upsert_node(c, SEASON_NODE)
            media.upsert_info(c, INFO_NODE)
        j = media.media_json(self.row())
        self.assertEqual(j["type"], "ANIME")
        self.assertEqual((j["episodes"], j["released"]), (24, 5))
        self.assertEqual(j["next"], {"episode": 6, "at": 1793973600})
        self.assertEqual(j["cover"], "https://img/large.jpg")
        self.assertEqual(j["relations"][0]["id"], 176496)
        self.assertEqual(j["relations"][0]["rel"], "PREQUEL")
        self.assertEqual(j["mal"], 61987)
        self.assertEqual(j["al_score"], 85)
        self.assertEqual(j["start"], {"year": 2026, "month": 10, "day": 2})
        self.assertEqual(j["desc"], "In the aftermath of everything.")
        self.assertFalse(j["rated"])
        self.assertEqual(j["titles"]["en"], "The Apothecary Diaries Season 3")
        self.assertIsNotNone(self.row()["node_at"])
        self.assertIsNotNone(self.row()["info_at"])

    def test_info_then_node_keeps_both(self):
        with db.tx() as c:
            media.upsert_info(c, INFO_NODE)
            media.upsert_node(c, SEASON_NODE)
            # a search result carries only a few fields: it must not wipe the rest
            media.upsert_node(c, {"id": 195516, "format": "TV", "title": {"romaji": "Kusuriya no Hitorigoto 3rd Season"},
                                  "coverImage": {"medium": "https://img/medium.jpg"}})
        j = media.media_json(self.row())
        self.assertEqual(j["released"], 5)
        self.assertEqual(j["al_score"], 85)
        self.assertEqual(j["tags"][:2], ["Drama", "Mystery"])
        self.assertEqual(j["cover"], "https://img/large.jpg")
        self.assertEqual(j["titles"]["en"], "The Apothecary Diaries Season 3")

    def test_info_keeps_mal_facts(self):
        with db.tx() as c:
            media.upsert_info(c, INFO_NODE)
            c.execute("UPDATE media SET rated = 1, age_rating = 'PG-13', rating_src = 'mal', mal_score = 8.9 WHERE id = 195516")
            media.upsert_info(c, INFO_NODE)
        r = self.row()
        self.assertEqual((r["age_rating"], r["rating_src"], r["mal_score"]), ("PG-13", "mal", 8.9))
        with db.tx() as c:
            media.upsert_info(c, dict(INFO_NODE, idMal=1))   # another MAL entry: the old facts don't apply
        r = self.row()
        self.assertEqual((r["age_rating"], r["rated"], r["mal_score"]), ("", 0, None))

    def test_manga_node(self):
        node = {"id": 30642, "format": "MANGA", "status": "FINISHED", "chapters": 224, "volumes": 29, "countryOfOrigin": "JP",
                "siteUrl": "https://anilist.co/manga/30642", "title": {"romaji": "Vinland Saga", "english": None, "native": "x"},
                "coverImage": {"large": "l", "extraLarge": "xl"}}
        with db.tx() as c:
            media.upsert_node(c, node)
        j = media.media_json(self.row(30642))
        self.assertEqual((j["type"], j["chapters"], j["cover_xl"]), ("MANGA", 224, "xl"))
        self.assertEqual(j["titles"]["en"], "Vinland Saga")


class InfoRules(unittest.TestCase):
    def test_tags(self):
        info = media.info_from(INFO_NODE)
        self.assertEqual(info["tags"], ["Drama", "Mystery", "Medicine", "T8", "T7", "T6", "T5", "T4", "T3"])  # Drama (80) is in the top 8 but already a genre
        self.assertTrue(info["rated"] is False)
        self.assertEqual(info["titles"]["jp"], "薬屋のひとりごと 第3期")

    def test_uncensored_and_adult(self):
        info = media.info_from(dict(INFO_NODE, idMal=None, isAdult=True, synonyms=["Foo (Uncensored)"]))
        self.assertTrue(info["uncensored"])
        self.assertTrue(info["rated"])
        self.assertEqual((info["rating"], info["ratingText"]), ("Rx", "Adult (AniList)"))

    def test_tidy_description(self):
        text = "<i>Word</i> " + "word " * 200
        out = media.tidy_description(text)
        self.assertTrue(out.endswith("…"))
        self.assertLessEqual(len(out), 421)
        self.assertGreater(len(out), 400)
        self.assertNotIn("<", out)
        self.assertEqual(media.tidy_description("a<br/>b<br>c"), "a b c")
        self.assertEqual(media.tidy_description(None), "")


class Staleness(unittest.TestCase):
    def row(self, **kw):
        base = {"type": "ANIME", "status": "FINISHED", "next_ep": None, "next_at": None, "node_at": 1000, "info_at": 1000}
        base.update(kw)
        return base

    def test_node_ttls(self):
        now = 1000 + 4 * 3600
        self.assertFalse(media.node_stale(self.row(), now))
        self.assertTrue(media.node_stale(self.row(next_ep=3, next_at=now + 100), now))
        self.assertTrue(media.node_stale(self.row(next_ep=3, next_at=1000), 1001))
        self.assertTrue(media.node_stale(self.row(node_at=None), now))
        self.assertTrue(media.node_stale(self.row(), 1000 + 25 * 3600))
        self.assertTrue(media.node_stale(self.row(type="MANGA", status="RELEASING"), 1000 + 13 * 3600))
        self.assertFalse(media.node_stale(self.row(type="MANGA"), 1000 + 13 * 3600))

    def test_info_ttls(self):
        self.assertFalse(media.info_stale(self.row(), 1000 + 29 * 86400))
        self.assertTrue(media.info_stale(self.row(), 1000 + 31 * 86400))
        self.assertTrue(media.info_stale(self.row(status="NOT_YET_RELEASED"), 1000 + 13 * 3600))
        self.assertTrue(media.info_stale(None))


if __name__ == "__main__":
    unittest.main()
