"""AniList's catalogue for Discover, Random, Calendar, the Add search and manga browsing (1.x behavior).
Discover and Calendar answers are kept in the cache table, and the saved copy is used when AniList is down."""
from __future__ import annotations

import json
import random
import threading
import time

from . import anilist, db
from .media import tidy_description

SEASONS = ("WINTER", "SPRING", "SUMMER", "FALL")
CAL_FORMATS = ("TV", "TV_SHORT", "MOVIE", "ONA", "OVA")
discover_lock = threading.Lock()
cal_lock = threading.Lock()


# ---- cache table ----

def cache_get(key):
    row = db.conn().execute("SELECT at, value FROM cache WHERE key = ?", (key,)).fetchone()
    return None if row is None else db.jget(row["value"])


def cache_put(key, value):
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO cache(key, at, value) VALUES(?, ?, ?)", (key, int(value["at"]), db.jdump(value)))


# ---- Discover: every show of one season ----

def show_from(m):
    """One AniList media node as the dict the Discover cards use."""
    t = m["title"]
    nxt = m.get("nextAiringEpisode")
    return {"id": m["id"], "title": t.get("english") or t["romaji"], "ro": t["romaji"], "jp": t.get("native") or t["romaji"],
            "format": m["format"], "episodes": m["episodes"], "duration": m["duration"], "status": m["status"],
            "score": m["averageScore"], "popularity": m["popularity"], "genres": m["genres"],
            "studio": (m["studios"]["nodes"] or [{}])[0].get("name", ""),
            "cover": m["coverImage"]["extraLarge"], "desc": tidy_description(m["description"]),
            "start": m["startDate"], "next": {"episode": nxt["episode"], "at": nxt["airingAt"]} if nxt else None}


def discover_ttl(season, year, now):
    """A season still running changes by the hour (new episodes), a finished one hardly at all."""
    lt = time.localtime(now)
    current = year * 4 + SEASONS.index(season) >= lt.tm_year * 4 + (lt.tm_mon - 1) // 3 - 1
    return 3 * 3600 if current else 7 * 24 * 3600


def discover(season, year):
    """Every show of one season (up to 4 AniList pages); the saved copy is used if AniList is down."""
    key = f"discover:{season}-{year}"
    with discover_lock:
        ent = cache_get(key)
        now = time.time()
        if ent and now - ent["at"] < discover_ttl(season, year, now) and all("ro" in x for x in ent["shows"][:1]):
            return ent
        shows = []
        try:
            for page in range(1, 5):
                data = anilist.gql(anilist.DISCOVER_QUERY, {"season": season, "year": year, "page": page}, "Page")
                shows.extend(show_from(m) for m in data["media"])
                if not data["pageInfo"]["hasNextPage"]:
                    break
        except Exception:
            if ent:
                return ent   # AniList is down: show what we saved
            raise
        ent = {"at": time.time(), "shows": shows}
        cache_put(key, ent)
        return ent


# ---- Random: shows picked at random from the whole catalogue ----
# AniList can't page past 5000 results and has no random sort, so one call asks about a big random batch of ids
# (id_in) and the filters keep the real anime worth showing; whatever matches is a fair sample of the catalogue.
RANDOM_KINDS = {   # filter, how many random ids to try (rarer kinds need more)
    "anything": ("popularity_greater:800", 1500),
    "known": ("popularity_greater:20000", 4000),
    "gems": ("averageScore_greater:70,popularity_greater:2000,popularity_lesser:20000", 3000),
}
random_top = [0, 0.0]   # highest AniList anime id, when it was looked up


def _sample(top, kind_type, fallback, filt, tries, n, fields, extra):
    if time.time() - top[1] > 6 * 3600:
        try:
            top[:] = [anilist.gql("{Media(type:" + kind_type + ",sort:ID_DESC){id}}", {})["id"], time.time()]
        except Exception:
            top[0] = top[0] or fallback
            top[1] = time.time()
    query = ("query($ids:[Int]){Page(perPage:50){media(id_in:$ids,type:" + kind_type + ",isAdult:false," + extra + ","
             + filt + "){" + fields + "}}}")
    found = []
    for _ in range(3):   # a thin kind may need a second batch of ids
        ids = random.sample(range(1, top[0] + 1), min(tries, top[0]))
        seen = {f["id"] for f in found}
        found = [m for m in anilist.gql(query, {"ids": ids}, "Page")["media"] if m["id"] not in seen] + found
        if len(found) >= n + 4:
            break
    random.shuffle(found)
    return found[:n + 4]


def random_picks(kind, n):
    """`n` random shows of one kind (a few extra, so the page can drop the ones already on the list)."""
    filt, tries = RANDOM_KINDS[kind]
    return [show_from(m) for m in _sample(random_top, "ANIME", 220000, filt, tries, n, anilist.RANDOM_FIELDS,
                                          "format_in:[TV,MOVIE]")]


# ---- Calendar: what airs in a week (AniList's real schedule) ----

def calendar(start, days=7):
    """Episodes airing from `start` (unix seconds) for `days` days; the saved copy is used if AniList is down."""
    key = f"calendar:{start}-{days}"
    with cal_lock:
        ent = cache_get(key)
        now = time.time()
        # this week and later change as schedules are published; a past week never changes
        ttl = 3600 if start + days * 86400 > now else 30 * 24 * 3600
        if ent and now - ent["at"] < ttl and all("ro" in x for x in ent["items"][:1]):
            return ent
        rows = []
        try:
            for page in range(1, 11):
                data = anilist.gql(anilist.CAL_QUERY, {"from": start - 1, "to": start + days * 86400, "page": page}, "Page")
                for r in data["airingSchedules"]:
                    m = r["media"]
                    if m["isAdult"] or m["format"] not in CAL_FORMATS:
                        continue
                    t = m["title"]
                    rows.append({"id": m["id"], "title": t.get("english") or t["romaji"], "ro": t["romaji"],
                                 "jp": t.get("native") or t["romaji"], "cover": m["coverImage"]["large"],
                                 "at": r["airingAt"], "ep": r["episode"], "eps": m["episodes"], "format": m["format"],
                                 "pop": m["popularity"]})
                if not data["pageInfo"]["hasNextPage"]:
                    break
        except Exception:
            if ent:
                return ent
            raise
        ent = {"at": time.time(), "items": rows}
        cache_put(key, ent)
        with db.tx() as c:   # forget very old weeks
            c.execute("DELETE FROM cache WHERE key LIKE 'calendar:%' AND at < ?", (int(time.time()) - 60 * 24 * 3600,))
        return ent


# ---- The Add window's search: over every title spelling ----
find_cache = {}


def find_titles(kind, q):
    q = q.strip()
    if len(q) < 2:
        return []
    key = (kind, q.lower())
    if key not in find_cache:
        media = anilist.gql("query($s:String){Page(perPage:20){media(search:$s,type:" + kind.upper()
                            + ",sort:SEARCH_MATCH){" + anilist.FIND_FIELDS + "}}}", {"s": q}, "Page")["media"]
        find_cache[key] = [{"id": m["id"],
                            "title": m["title"].get("english") or m["title"].get("romaji") or m["title"].get("native") or "",
                            "ro": m["title"].get("romaji") or "", "jp": m["title"].get("native") or m["title"].get("romaji") or "",
                            "format": m.get("format"), "status": m.get("status"), "year": (m.get("startDate") or {}).get("year"),
                            "count": m.get("episodes") if kind == "anime" else m.get("chapters"), "volumes": m.get("volumes"),
                            "country": m.get("countryOfOrigin"), "genres": (m.get("genres") or [])[:4],
                            "adult": bool(m.get("isAdult")), "desc": tidy_description(m.get("description")),
                            "cover": m["coverImage"]["medium"]} for m in media]
        if len(find_cache) > 200:
            find_cache.pop(next(iter(find_cache)))
    return find_cache[key]


# ---- Manga Discover ----
MANGA_V = 1
MANGA_SORTS = {"trending": "TRENDING_DESC", "popular": "POPULARITY_DESC", "top": "SCORE_DESC", "new": "START_DATE_DESC"}
MANGA_ORIGINS = {"JP", "KR", "CN"}
MANGA_GENRES = ["Action", "Adventure", "Comedy", "Drama", "Ecchi", "Fantasy", "Horror", "Mahou Shoujo", "Mecha", "Music",
                "Mystery", "Psychological", "Romance", "Sci-Fi", "Slice of Life", "Sports", "Supernatural", "Thriller"]
MANGA_RANDOM = {"anything": ("popularity_greater:500", 2500), "known": ("popularity_greater:15000", 5000),
                "gems": ("averageScore_greater:74,popularity_greater:1500,popularity_lesser:15000", 4000)}
manga_browse_cache = {}
manga_top = [0, 0.0]


def manga_entry(m, manual=False):
    """One AniList manga node as the dict the browse cards use (1.x manga_entry)."""
    t = m["title"]
    img = m.get("coverImage") or {}
    return {"id": m["id"], "title": t.get("english") or t.get("romaji") or t.get("native") or "", "ro": t.get("romaji") or "",
            "jp": t.get("native") or t.get("romaji") or "", "format": m.get("format"), "status": m.get("status"),
            "chapters": m.get("chapters"), "volumes": m.get("volumes"), "country": m.get("countryOfOrigin"),
            "score": m.get("averageScore"), "pop": m.get("popularity"), "genres": m.get("genres") or [],
            "desc": tidy_description(m.get("description")), "cover": img.get("extraLarge") or img.get("large") or "",
            "year": (m.get("startDate") or {}).get("year"), "url": m.get("siteUrl") or f"https://anilist.co/manga/{m['id']}",
            "manual": manual, "at": time.time(), "v": MANGA_V}


def manga_browse(sort, origin, genre, search, page):
    """A page of AniList manga (sorted and filtered), kept in memory for 3 hours."""
    key = (sort, origin, genre, search, page)
    hit = manga_browse_cache.get(key)
    if hit and time.time() - hit[0] < 3 * 3600:
        return hit[1]
    args = ["type:MANGA", "isAdult:false", "format:MANGA", f"sort:{MANGA_SORTS[sort]}"]
    if origin:
        args.append(f"countryOfOrigin:{origin}")
    if genre:
        args.append(f"genre:{json.dumps(genre)}")
    if search:
        args.append(f"search:{json.dumps(search)}")
    if sort == "top":
        args.append("popularity_greater:5000")
    if sort == "new":
        args += ["status:RELEASING", "popularity_greater:1500"]
    data = anilist.gql("query($page:Int){Page(page:$page,perPage:24){pageInfo{hasNextPage}media(" + ",".join(args) + "){"
                       + anilist.MANGA_FIELDS + "}}}", {"page": page}, "Page")
    out = {"shows": [manga_entry(m) for m in data["media"]], "more": data["pageInfo"]["hasNextPage"]}
    manga_browse_cache[key] = (time.time(), out)
    if len(manga_browse_cache) > 100:
        manga_browse_cache.pop(next(iter(manga_browse_cache)))
    return out


def manga_random(kind, n):
    filt, tries = MANGA_RANDOM[kind]
    return [manga_entry(m) for m in _sample(manga_top, "MANGA", 150000, filt, tries, n, anilist.MANGA_FIELDS, "format:MANGA")]
