from __future__ import annotations

import unittest

from animus import chain, matching
from tests.anilist_fixtures import CANDS, NODES, get_node

NEED = "tests/fixtures/anilist not recorded (run tests/record_fixtures.py)"


def seasons(parts):
    """{season: [media ids of its parts]}"""
    out = {}
    for p in parts:
        out.setdefault(p["season"], []).append(p["media_id"])
    return out


def mf_ghost_id():
    return matching.pick_candidate("MF GHOST", None, CANDS["MF GHOST"]["media"])[0]["id"]


@unittest.skipIf(NODES is None or CANDS is None, NEED)
class InitialD(unittest.TestCase):
    def test_five_stages(self):
        parts = chain.build_chain(185, get_node)
        self.assertEqual([seasons(parts)[n][0] for n in range(1, 6)], [185, 186, 18, 15059, 19613])
        self.assertNotIn(187, [p["media_id"] for p in parts])   # Third Stage is a movie: walked through, not listed

    def test_mf_ghost_separate(self):
        mf = mf_ghost_id()
        self.assertNotIn(mf, [p["media_id"] for p in chain.build_chain(185, get_node)])
        parts = chain.build_chain(mf, get_node)
        self.assertEqual(parts[0]["media_id"], mf)
        self.assertEqual((parts[0]["season"], parts[0]["part"]), (1, 1))

    def test_start_from_a_later_stage(self):
        self.assertEqual(chain.build_chain(15059, get_node), chain.build_chain(185, get_node))


@unittest.skipIf(NODES is None, NEED)
class Cours(unittest.TestCase):
    def test_apothecary_part2_folded(self):
        s = seasons(chain.build_chain(161645, get_node))
        self.assertEqual(s[3], [195516, 200927])

    def test_parts_numbered(self):
        parts = [p for p in chain.build_chain(161645, get_node) if p["season"] == 3]
        self.assertEqual([p["part"] for p in parts], [1, 2])


@unittest.skipIf(NODES is None, NEED)
class JoJo(unittest.TestCase):
    def test_stone_ocean_present(self):
        stone_ocean = next(int(i) for i, n in NODES.items()
                           if (n["title"].get("english") or n["title"]["romaji"]).lower().endswith("stone ocean"))
        self.assertIn(stone_ocean, [p["media_id"] for p in chain.build_chain(14719, get_node)])


@unittest.skipIf(NODES is None or CANDS is None, NEED)
class Related(unittest.TestCase):
    def test_related_ids_same_series_only(self):
        rel = chain.related_ids(get_node(154587), get_node)
        self.assertIn(170068, rel)   # the chibi shorts hang off Frieren
        mf = get_node(mf_ghost_id())
        final = [e["node"]["id"] for e in mf["relations"]["edges"] if e["relationType"] == "PREQUEL"]
        self.assertFalse(set(final) & set(chain.related_ids(mf)))   # Initial D Final Stage isn't MF Ghost's


class EpisodeCount(unittest.TestCase):
    def test_episode_count_rules(self):
        ec = chain.episode_count
        self.assertEqual(ec({"status": "RELEASING", "episodes": 12, "nextAiringEpisode": {"episode": 6, "airingAt": 1}}), 5)
        self.assertIsNone(ec({"status": "RELEASING", "episodes": 12, "nextAiringEpisode": None}))
        self.assertIsNone(ec({"status": "NOT_YET_RELEASED", "episodes": 12, "nextAiringEpisode": None}))
        self.assertEqual(ec({"status": "FINISHED", "episodes": 12, "nextAiringEpisode": None}), 12)
        self.assertIsNone(ec({"status": "FINISHED", "episodes": None, "nextAiringEpisode": None}))


if __name__ == "__main__":
    unittest.main()
