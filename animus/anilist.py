"""AniList GraphQL calls, spaced out under their rate limit, and the query strings the app uses (1.x rules unchanged)."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from . import net  # noqa: F401  (installs the TLS opener before the first call)

URL = "https://graphql.anilist.co"

QUERY = """query($s:String){Media(search:$s,type:ANIME){id format seasonYear startDate{year} title{romaji english} coverImage{large}}}"""
ID_QUERY = """query($id:Int){Media(id:$id,type:ANIME){id format seasonYear startDate{year} title{romaji english} coverImage{large}}}"""
SEARCH_QUERY = """query($s:String){Page(perPage:8){media(search:$s,type:ANIME,sort:SEARCH_MATCH){
  id format seasonYear title{romaji english} coverImage{medium}}}}"""
SEASON_FIELDS = ("id format status episodes title{romaji english native} coverImage{large} nextAiringEpisode{episode airingAt} "
                 "relations{edges{relationType node{id format title{romaji english}}}}")
SEASON_QUERY = "query($id:Int){Media(id:$id){" + SEASON_FIELDS + "}}"
CAND_FIELDS = "id format seasonYear startDate{year} title{romaji english native} synonyms coverImage{large}"
CAND_QUERY = "query($s:String){Page(perPage:8){media(search:$s,type:ANIME,sort:SEARCH_MATCH){" + CAND_FIELDS + "}}}"
INFO_FIELDS = ("id idMal format status isAdult seasonYear startDate{year month day} genres synonyms averageScore description(asHtml:false) "
               "title{romaji english native} tags{name rank isGeneralSpoiler isMediaSpoiler}")
INFO_QUERY = "query($id:Int){Media(id:$id){" + INFO_FIELDS + "}}"
DISCOVER_QUERY = """query($season:MediaSeason,$year:Int,$page:Int){Page(page:$page,perPage:50){pageInfo{hasNextPage}
  media(season:$season,seasonYear:$year,type:ANIME,isAdult:false,format_in:[TV,TV_SHORT,MOVIE,ONA,OVA],sort:POPULARITY_DESC){
  id format episodes duration status averageScore popularity genres description(asHtml:false)
  studios(isMain:true){nodes{name}} coverImage{extraLarge} title{romaji english native}
  startDate{year month day} nextAiringEpisode{episode airingAt}}}}"""
RANDOM_FIELDS = DISCOVER_QUERY.split("sort:POPULARITY_DESC){")[1].rsplit("}}}", 1)[0]
CAL_QUERY = """query($from:Int,$to:Int,$page:Int){Page(page:$page,perPage:50){pageInfo{hasNextPage}
  airingSchedules(airingAt_greater:$from,airingAt_lesser:$to,sort:TIME){airingAt episode
  media{id format episodes isAdult popularity title{romaji english native} coverImage{large}}}}}"""
MANGA_FIELDS = ("id format status chapters volumes isAdult countryOfOrigin averageScore popularity genres synonyms siteUrl "
                "description(asHtml:false) startDate{year month day} title{romaji english native} coverImage{large extraLarge}")
FIND_FIELDS = ("id format status episodes chapters volumes isAdult countryOfOrigin genres description(asHtml:false) startDate{year} "
               "title{romaji english native} coverImage{medium}")

ANILIST_GAP = 2.1   # AniList allows 30 calls a minute (X-RateLimit-Limit); one every 2 s stays under it
# AniList counts every alias in a batched call against that limit, so the background jobs watch what is left
# and stop for the minute while RESERVE or fewer remain, keeping room for searches and picks made by hand.
RESERVE = 10
BATCH_MAX = 12   # 30 a minute, less the reserve, leaves room for one full batch at a time
FOREGROUND_WAIT = 15   # a call made for the page fails rather than wait longer than this
rate_lock = threading.Lock()
next_slot = [0.0]
limit_state = {"remaining": None, "reset": 0.0, "paused_until": 0.0}


def gql(query, variables, key="Media", background=False, cost=1, timeout=20, max_wait=None):
    """One AniList call, spaced out to stay under their rate limit (retrying on 429). A foreground call fails rather
    than wait out a lockout longer than FOREGROUND_WAIT; with `max_wait`, rather than wait longer than that for its
    turn at all. `timeout` is per try."""
    body = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request(URL, body, {"Content-Type": "application/json", "User-Agent": "anime-list"})
    tries = 6 if background else 3
    for attempt in range(tries):
        while True:
            with rate_lock:
                now = time.time()
                hold = limit_state["paused_until"] - now
                if background and limit_state["remaining"] is not None and limit_state["remaining"] - cost < RESERVE \
                        and limit_state["reset"] > now:
                    hold = max(hold, limit_state["reset"] - now + 1)
                if hold <= 0:
                    wait = next_slot[0] - now
                    next_slot[0] = max(now, next_slot[0]) + ANILIST_GAP
                    break
            if not background and hold > (FOREGROUND_WAIT if max_wait is None else max_wait):
                raise RuntimeError("AniList is busy, try again in a minute")
            time.sleep(min(hold, 5))   # wake now and then: a reset or a fresh count may free us sooner
        if not background and max_wait is not None and wait > max_wait:
            raise RuntimeError("AniList is busy, try again in a minute")
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                note_limit(resp.headers)
                data = json.load(resp)["data"]
            return data if key is None else data[key]
        except urllib.error.HTTPError as e:
            note_limit(e.headers)
            if e.code == 404 and key is None:   # a batch where some ids are gone: keep the rest
                try:
                    return json.load(e).get("data") or {}
                except ValueError:
                    raise e
                finally:
                    e.close()
            if e.code != 429 or attempt == tries - 1:
                raise
            e.close()
            with rate_lock:   # everyone waits out the lockout, so no one keeps it going by asking again
                limit_state["paused_until"] = max(limit_state["paused_until"],
                                                  time.time() + float(e.headers.get("Retry-After") or 5))


def note_limit(headers):
    """Remember how many AniList calls are left this minute, and when the count resets."""
    try:
        left, reset = headers.get("X-RateLimit-Remaining"), headers.get("X-RateLimit-Reset")
        with rate_lock:
            if left is not None:
                limit_state["remaining"] = int(left)
            limit_state["reset"] = float(reset) if reset else time.time() + 60
    except (AttributeError, TypeError, ValueError):
        pass


def gql_batch(field, keys, size):
    """Many lookups in one AniList call (aliases a0, a1, ...). Halves the batch if AniList finds it too big.
    Each alias counts as one call against the limit, so a batch never takes more than 12."""
    out, i, size = {}, 0, min(size, BATCH_MAX)
    while i < len(keys):
        chunk = keys[i:i + size]
        try:
            data = gql("query{" + " ".join(f"a{j}:{field(k)}" for j, k in enumerate(chunk)) + "}", {}, None,
                       background=True, cost=len(chunk))
        except urllib.error.HTTPError as e:
            if e.code in (400, 413) and size > 1:
                size = max(1, size // 2)
                continue
            raise
        for j, k in enumerate(chunk):
            out[k] = data.get(f"a{j}")
        i += len(chunk)
    return out
