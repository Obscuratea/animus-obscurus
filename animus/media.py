"""The media table: what AniList (and MAL, for ratings) says about each AniList entry, keyed by AniList id."""
from __future__ import annotations

import re
import time

from .chain import episode_count
from .db import jdump, jget
from .ratings import rating_code

AIRING_TTL = 3 * 3600          # airing shows gain episodes weekly
NODE_TTL = 24 * 3600           # a day: a newly announced sequel should show up soon
INFO_TTL = 30 * 24 * 3600
UNRELEASED_TTL = 12 * 3600     # a show that hasn't started airing changes status the day it premieres
MANGA_OPEN_TTL = 12 * 3600     # 1.x manga_stale: running, upcoming or on hiatus
MANGA_TTL = 30 * 24 * 3600
MANGA_OPEN = ("RELEASING", "NOT_YET_RELEASED", "HIATUS")
UNCENSORED_RE = re.compile(r"uncensor|unrated", re.I)
MAL_FIELDS = ("age_rating", "age_rating_text", "rated", "rating_src", "mal_score", "mal_rank", "mal_pop")


def tidy_description(text):
    """AniList synopses come with <br> and <i> tags; return plain text of about 420 characters."""
    text = re.sub(r"<br\s*/?>", " ", text or "")
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 420:
        text = text[:420].rsplit(" ", 1)[0].rstrip(",.;: ") + "…"
    return text


def info_from(m):
    """1.x info entry from an INFO_FIELDS node: tags ranked 60+ without spoilers (top 8) after the genres."""
    names = list(m["title"].values()) + (m["synonyms"] or [])
    tags = sorted((t for t in m["tags"] if t["rank"] >= 60 and not t["isGeneralSpoiler"] and not t["isMediaSpoiler"]),
                  key=lambda t: -t["rank"])
    code, text = rating_code(None, m["isAdult"])
    return {"format": m["format"], "status": m["status"], "start": m["startDate"],
            "year": m["seasonYear"] or (m["startDate"] or {}).get("year"),
            "rating": code, "ratingText": text, "mal": m.get("idMal"), "adult": m["isAdult"],
            "rated": not m.get("idMal"),   # nothing to ask MAL about without an id
            "desc": tidy_description(m.get("description")),
            "al_score": m.get("averageScore"),
            "titles": {"en": m["title"].get("english") or m["title"]["romaji"], "ro": m["title"]["romaji"],
                       "jp": m["title"].get("native") or m["title"]["romaji"]},
            "uncensored": any(UNCENSORED_RE.search(n or "") for n in names),
            "tags": list(dict.fromkeys(m["genres"] + [t["name"] for t in tags[:8]]))}


def _guess_type(node):
    if node.get("type") in ("ANIME", "MANGA"):
        return node["type"]
    return "MANGA" if "chapters" in node and "episodes" not in node else "ANIME"


def _save(c, media_id, mtype, cols, fill=None):
    """Insert the row if new, then set `cols` (always) and `fill` (only where the row has nothing yet)."""
    c.execute("INSERT OR IGNORE INTO media(id, type) VALUES(?, ?)", (media_id, mtype))
    if cols:
        c.execute("UPDATE media SET " + ", ".join(f"{k} = ?" for k in cols) + " WHERE id = ?", (*cols.values(), media_id))
    for k, v in (fill or {}).items():
        c.execute(f"UPDATE media SET {k} = ? WHERE id = ? AND {k} IS NULL", (v, media_id))


def node_cols(node):
    """Columns from any AniList media node (SEASON / CAND / FIND / MANGA / discover fields); only the fields present."""
    cols, fill = {}, {}
    if "type" in node:
        cols["type"] = node["type"]
    for key, col in (("format", "format"), ("status", "status"), ("episodes", "episodes"), ("chapters", "chapters"),
                     ("volumes", "volumes"), ("countryOfOrigin", "country"), ("siteUrl", "site_url"),
                     ("averageScore", "al_score"), ("popularity", "popularity"), ("idMal", "id_mal")):
        if key in node:
            cols[col] = node[key]
    if "isAdult" in node:
        cols["is_adult"] = int(bool(node["isAdult"]))
    t = node.get("title")
    if t:
        for key, col in (("english", "title_en"), ("romaji", "title_ro"), ("native", "title_jp")):
            if key in t:
                cols[col] = t[key]
    if "synonyms" in node:
        cols["synonyms"] = jdump(node["synonyms"] or [])
    if "genres" in node:
        cols["genres"] = jdump(node["genres"] or [])
    if "description" in node:
        cols["description"] = tidy_description(node["description"])
    if "nextAiringEpisode" in node:
        nxt = node["nextAiringEpisode"]
        cols["next_ep"], cols["next_at"] = (nxt["episode"], nxt["airingAt"]) if nxt else (None, None)
        if "status" in node and "episodes" in node:
            cols["released"] = episode_count(node)
    img = node.get("coverImage") or {}
    if img.get("large"):
        cols["cover_url"] = img["large"]
    elif img.get("medium"):
        fill["cover_url"] = img["medium"]   # a small search thumbnail never replaces the full cover
    if img.get("extraLarge"):
        cols["cover_xl"] = img["extraLarge"]
    start = node.get("startDate")
    if "startDate" in node:
        start = start or {}
        for key, col in (("year", "start_y"), ("month", "start_m"), ("day", "start_d")):
            if key in start:
                cols[col] = start[key]
    if "seasonYear" in node or "startDate" in node:
        cols["year"] = node.get("seasonYear") or (start or {}).get("year")
    if "relations" in node:
        cols["relations"] = jdump([{"id": e["node"]["id"], "rel": e["relationType"], "format": e["node"].get("format"),
                                    "en": (e["node"].get("title") or {}).get("english"),
                                    "ro": (e["node"].get("title") or {}).get("romaji")}
                                   for e in (node["relations"] or {}).get("edges") or []])
    return cols, fill


def upsert_node(c, node, type=None):
    """Save an AniList node; only the fields it carries are overwritten. A SEASON_FIELDS node (it has relations) or a
    MANGA_FIELDS node (it has siteUrl) marks the row's node data fresh. `type` ('ANIME'/'MANGA') is for nodes that don't
    say; otherwise a node with chapters and no episodes is manga."""
    cols, fill = node_cols(node)
    if "relations" in node or "siteUrl" in node:
        cols["node_at"] = int(time.time())
    _save(c, node["id"], type or _guess_type(node), cols, fill)


def upsert_info(c, node):
    """Save an INFO_FIELDS node with the 1.x info rules; the MAL rating facts are kept when the MAL id is unchanged."""
    info = info_from(node)
    cols, _ = node_cols({k: v for k, v in node.items() if k != "description"})
    old = c.execute("SELECT * FROM media WHERE id = ?", (node["id"],)).fetchone()
    cols.update(description=info["desc"], tags=jdump(info["tags"]), uncensored=int(info["uncensored"]),
                year=info["year"], info_at=int(time.time()), id_mal=info["mal"])
    if old is not None and old["rated"] and old["id_mal"] == info["mal"]:
        cols.update({k: old[k] for k in MAL_FIELDS})
    else:
        cols.update(age_rating=info["rating"], age_rating_text=info["ratingText"], rated=int(bool(info["rated"])),
                    rating_src=None, mal_score=None, mal_rank=None, mal_pop=None, rating_try=None)
    _save(c, node["id"], _guess_type(node), cols)


def get_media(c, ids):
    ids = list(dict.fromkeys(int(i) for i in ids if i is not None))
    out = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for row in c.execute(f"SELECT * FROM media WHERE id IN ({','.join('?' * len(chunk))})", chunk):
            out[row["id"]] = row
    return out


def media_json(row):
    ro = row["title_ro"]
    return {"id": row["id"], "type": row["type"], "format": row["format"], "status": row["status"],
            "titles": {"en": row["title_en"] or ro, "ro": ro, "jp": row["title_jp"] or ro},
            "synonyms": jget(row["synonyms"], []),
            "episodes": row["episodes"], "released": row["released"], "chapters": row["chapters"], "volumes": row["volumes"],
            "country": row["country"],
            "next": {"episode": row["next_ep"], "at": row["next_at"]} if row["next_ep"] is not None else None,
            "cover": row["cover_url"], "cover_xl": row["cover_xl"],
            "url": row["site_url"] or f"https://anilist.co/{(row['type'] or 'anime').lower()}/{row['id']}",
            "year": row["year"], "start": {"year": row["start_y"], "month": row["start_m"], "day": row["start_d"]},
            "genres": jget(row["genres"], []), "tags": jget(row["tags"], []),
            "al_score": row["al_score"], "popularity": row["popularity"], "desc": row["description"],
            "adult": bool(row["is_adult"]), "mal": row["id_mal"], "uncensored": bool(row["uncensored"]),
            "rating": row["age_rating"], "ratingText": row["age_rating_text"], "rated": bool(row["rated"]),
            "mal_score": row["mal_score"], "mal_rank": row["mal_rank"], "mal_pop": row["mal_pop"],
            "relations": jget(row["relations"], [])}


def node_stale(row, now=None):
    """Whether episodes / next episode / relations need fetching again (1.x seasons_fresh; manga: 1.x manga_stale)."""
    now = time.time() if now is None else now
    if row is None or row["node_at"] is None:
        return True
    age = now - row["node_at"]
    if row["type"] == "MANGA":
        return age > (MANGA_OPEN_TTL if row["status"] in MANGA_OPEN else MANGA_TTL)
    if row["next_at"] is not None and row["next_at"] < now:
        return True   # an episode has aired since
    return age > (AIRING_TTL if row["next_ep"] is not None else NODE_TTL)


def info_stale(row, now=None):
    """Whether the details (description, tags, score) need fetching again: 30 days, 12 h for a show not out yet."""
    now = time.time() if now is None else now
    if row is None or row["info_at"] is None:
        return True
    return now - row["info_at"] > (UNRELEASED_TTL if row["status"] == "NOT_YET_RELEASED" else INFO_TTL)
