from __future__ import annotations

import unittest

from animus import matching
from tests.anilist_fixtures import CANDS


def pick(name):
    return matching.pick_candidate(name, None, CANDS[name]["media"])


class Pure(unittest.TestCase):
    def test_search_terms(self):
        self.assertIn("My Little Monster", matching.search_terms("My Little Monster OVA"))
        self.assertIn("Haikyu!!", matching.search_terms("Haikyu!! Second Season"))
        self.assertIn("Kamisama Kiss", matching.search_terms("Kamisama Kiss 2"))
        self.assertEqual(matching.search_terms("Frieren")[0], "Frieren")

    def test_split_year(self):
        self.assertEqual(matching.split_year("Dororo (2019)"), ("Dororo", 2019))
        self.assertEqual(matching.split_year("Dororo [2019]"), ("Dororo", 2019))
        self.assertEqual(matching.split_year("Dororo"), ("Dororo", None))

    def test_season_numbers(self):
        self.assertEqual(matching.season_numbers("Haikyu!! Second Season"), {"2"})
        self.assertEqual(matching.season_numbers("Overlord II"), {"2"})
        self.assertEqual(matching.season_numbers("Season 1"), set())

    def test_likeness_of_a_title_start(self):
        a, b = matching.norm_title("86"), matching.norm_title("86 EIGHTY-SIX")
        self.assertGreaterEqual(matching.title_likeness(a, b), .8)

    def test_same_series(self):
        mf = {"romaji": "MF Ghost", "english": "MF GHOST", "native": "MFゴースト"}
        final = {"romaji": "Initial D Final Stage", "english": "Initial D Final Stage"}
        self.assertFalse(matching.same_series(mf, final))
        self.assertTrue(matching.same_series({"romaji": "Monogatari"}, {"romaji": "Nisemonogatari"}))
        self.assertTrue(matching.same_series({"romaji": "Bakemonogatari"}, {"romaji": "Nisemonogatari"}))


@unittest.skipIf(CANDS is None, "tests/fixtures/anilist/candidates.json not recorded (run tests/record_fixtures.py)")
class Picks(unittest.TestCase):
    def test_toradora_ova(self):
        c, _ = pick("Toradora! OVA")
        self.assertEqual(c["format"], "OVA")

    def test_my_little_monster_ova(self):
        # AniList finds nothing for the name as written; the plain term without "OVA" is the one that answers
        self.assertEqual(CANDS["My Little Monster OVA"]["term"], "My Little Monster")

    def test_frieren(self):
        c, _ = pick("Frieren")
        self.assertEqual(c["id"], 154587)

    def test_dororo_2019(self):
        c, _ = pick("Dororo (2019)")
        self.assertEqual(c.get("seasonYear") or c["startDate"]["year"], 2019)

    def test_86(self):
        _, sim = pick("86 EIGHTY-SIX")
        self.assertGreaterEqual(sim, .8)

    def test_frieren_chibi_replaced(self):
        cands = CANDS["Frieren"]["media"]
        chibi = next(c for c in cands if c["id"] != 154587 and c["format"] == "ONA")
        new, _ = pick("Frieren")
        self.assertTrue(matching.replaces_old("Frieren", {"id": chibi["id"]}, new, cands))
        self.assertFalse(matching.replaces_old("Frieren", {"id": 154587}, chibi, cands))

    def test_side_entry_rule(self):
        cands = CANDS["Toradora!"]["media"]
        tv = next(c for c in cands if c["format"] == "TV")
        ova = next(c for c in cands if c["format"] == "OVA")
        self.assertTrue(matching.replaces_old("Toradora!", {"id": ova["id"]}, tv, cands))
        self.assertFalse(matching.replaces_old("Toradora!", {"id": 999999999}, tv, cands))


if __name__ == "__main__":
    unittest.main()
