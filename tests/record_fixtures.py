"""Record the AniList answers the chain and matching tests run on. Needs the network and takes a few minutes
(every call goes through animus.anilist.gql, so the rate limits apply). Run by hand from the app folder:

    python3 tests/record_fixtures.py

Writes tests/fixtures/anilist/nodes.json (id -> SEASON_FIELDS node, every node build_chain reaches from the roots)
and tests/fixtures/anilist/candidates.json (name -> {"term", "media"}: the first search term AniList answered and its
CAND_QUERY results, the way 1.x fetch_cover searched).
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from animus import anilist, chain, matching  # noqa: E402

OUT = os.path.join(ROOT, "tests", "fixtures", "anilist")
NAMES = ["Initial D", "MF GHOST", "Frieren: Beyond Journey's End", "Frieren", "Toradora!", "Toradora! OVA",
         "My Little Monster OVA", "JoJo's Bizarre Adventure", "The Apothecary Diaries", "SPY x FAMILY", "ONE PIECE",
         "Black Clover", "Haikyu!! Second Season", "Kamisama Kiss 2", "Dororo (2019)", "86 EIGHTY-SIX"]
ROOTS = [185, 154587, 4224, 14719, 161645, 140960, 21, 97940]   # plus MF Ghost, found by its name


def candidates(name):
    for term in matching.search_terms(matching.split_year(name)[0]):
        media = anilist.gql(anilist.CAND_QUERY, {"s": term}, "Page", background=True)["media"]
        if media:
            return {"term": term, "media": media}
    return {"term": None, "media": []}


def main():
    os.makedirs(OUT, exist_ok=True)
    cands = {}
    for name in NAMES:
        cands[name] = candidates(name)
        print("searched", name, "->", len(cands[name]["media"]), flush=True)
    nodes = {}

    def get_node(i):
        if i not in nodes:
            nodes[i] = anilist.gql(anilist.SEASON_QUERY, {"id": i}, background=True)
            print("  node", i, chain._title(nodes[i]), flush=True)
        return nodes[i]

    mf = matching.pick_candidate("MF GHOST", None, cands["MF GHOST"]["media"])[0]["id"]
    for root in ROOTS + [mf]:
        parts = chain.build_chain(root, get_node)
        print("chain", root, [(p["season"], p["part"], p["media_id"]) for p in parts], flush=True)
    with open(os.path.join(OUT, "candidates.json"), "w", encoding="utf-8") as f:
        json.dump(cands, f, indent=1, ensure_ascii=False)
    with open(os.path.join(OUT, "nodes.json"), "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in sorted(nodes.items())}, f, indent=1, ensure_ascii=False)
    print("saved", len(cands), "searches and", len(nodes), "nodes to", OUT)


if __name__ == "__main__":
    main()
