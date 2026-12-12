"""Loads the recorded AniList answers (tests/record_fixtures.py). Tests that need them skip when they are missing."""
from __future__ import annotations

import json
import os

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "anilist")


def load(name):
    path = os.path.join(DIR, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


NODES = load("nodes.json")
CANDS = load("candidates.json")


def get_node(i):
    """A recorded SEASON_FIELDS node; a KeyError means the fixture needs recording again."""
    return NODES[str(i)]
