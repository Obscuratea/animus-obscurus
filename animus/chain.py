"""A series' seasons in order, worked out from AniList's prequel/sequel links (1.x build_seasons, unchanged in logic).
`get_node(id)` returns a SEASON_FIELDS node; the resolver passes one that reads saved nodes or asks AniList."""
from __future__ import annotations

import re

from .matching import same_series

SEASON_FORMATS = ("TV", "TV_SHORT", "ONA")   # entries that count as a season
BRIDGE_FORMATS = ("MOVIE", "OVA")             # walked through to reach the next season, not listed
GROUP_RELS = ("PARENT", "SIDE_STORY", "SPIN_OFF", "SUMMARY", "COMPILATION", "PREQUEL", "SEQUEL")
PART_RE = re.compile(r"\b(part|cour)\s*[2-9]\b|second half|2nd cour", re.I)


def episode_count(node):
    """Episodes out so far: for an airing show that's one before the next to air.
    A part that hasn't started, or is airing with no schedule, has only a planned total: not episodes you can watch."""
    nxt = node.get("nextAiringEpisode")
    if nxt:
        return nxt["episode"] - 1
    if node.get("status") in ("NOT_YET_RELEASED", "RELEASING"):
        return None
    return node.get("episodes") or None


def _title(node):
    t = node.get("title") or {}
    return t.get("english") or t.get("romaji") or ""


def build_chain(media_id, get_node):
    """Walk AniList's prequel/sequel links to list a series' TV seasons in order, one part per AniList entry.
    Returns [{"media_id", "season", "part", "title"}]; a "Part 2" / "Cour 2" entry is folded into the season before it."""

    def step(i, kind, seen):
        """The next season along `kind` links, passing through up to two movies or OVAs
        (Initial D goes Second Stage, Third Stage the movie, Fourth Stage)."""
        for _ in range(3):
            n = get_node(i)
            rel = [(e["node"]["id"], e["node"]["format"]) for e in n["relations"]["edges"]
                   if e["relationType"] == kind and e["node"]["id"] not in seen and same_series(n["title"], e["node"].get("title") or {})]
            hit = [x for x, f in rel if f in SEASON_FORMATS]
            if hit:
                return hit[0]
            via = [x for x, f in rel if f in BRIDGE_FORMATS]
            if not via:
                return None
            i = via[0]
            seen.add(i)
        return None

    cur, back = media_id, {media_id}
    for _ in range(12):
        pre = step(cur, "PREQUEL", back)
        if pre is None:
            break
        cur = pre
        back.add(cur)
    chain, seen = [cur], {cur}
    for _ in range(15):
        nxt = step(chain[-1], "SEQUEL", seen)
        if nxt is None:
            break
        chain.append(nxt)
        seen.add(nxt)
    # AniList files each cour as its own entry; fold "Part 2" / "Cour 2" into the season before it.
    out = []
    for i in chain:
        title = _title(get_node(i))
        if out and PART_RE.search(title):
            season, part = out[-1]["season"], out[-1]["part"] + 1
        else:
            season, part = (out[-1]["season"] + 1 if out else 1), 1
        out.append({"media_id": i, "season": season, "part": part, "title": title})
    return out


def related_ids(node, get_node=None):
    """Entries an OVA, movie or special hangs off (its parent series, side stories), so it can join that show.
    `get_node` is accepted for symmetry with build_chain; only the node's own relations are read."""
    if not node:
        return []
    return [e["node"]["id"] for e in node["relations"]["edges"]
            if e["relationType"] in GROUP_RELS and same_series(node["title"], e["node"].get("title") or {})]
