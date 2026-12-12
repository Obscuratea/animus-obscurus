"""Age ratings and MyAnimeList scores for anime, from Jikan (MAL) with Kitsu as the fallback for the rating.
One worker drains a queue in the background; results go into the media table (1.x rating pipeline unchanged)."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from . import db, net  # noqa: F401  (net installs the TLS opener)

# MyAnimeList's age ratings (via Jikan), shortened for the cards. Order matters: first prefix wins.
RATINGS = [("G ", "G"), ("PG - ", "PG"), ("PG-13", "PG-13"), ("R - 17", "R-17+"), ("R+", "R+"), ("Rx", "Rx")]
JIKAN_GAP = 1.5            # seconds between calls: at most 40 a minute, under Jikan's 60
JIKAN_PAUSE = 30 * 60      # after any failure, no calls at all for this long
RATING_RETRY = 24 * 3600   # a title whose rating could not be fetched waits this long
KITSU_GAP = 0.6
jikan_lock = threading.Lock()
kitsu_lock = threading.Lock()
queue_lock = threading.Lock()   # guards rating_queue and rating_worker
jikan_pause_until = [0.0]
rating_queue = []          # media ids waiting for a rating; one worker drains it
rating_worker = [None]


class JikanDown(Exception):
    """MyAnimeList's API is failing or refusing us; stop asking for a while."""


def jikan_data(mal_id):
    """MyAnimeList's facts for a show: age rating text ('R+ - Mild Nudity'), score, rank, popularity; None if MAL has none.
    Raises JikanDown on any failure and then makes no more calls for JIKAN_PAUSE."""
    with jikan_lock:
        if time.time() < jikan_pause_until[0]:
            raise JikanDown("paused")
        time.sleep(JIKAN_GAP)
        req = urllib.request.Request(f"https://api.jikan.moe/v4/anime/{mal_id}", headers={"User-Agent": "anime-list"})
        try:
            with urllib.request.urlopen(req, timeout=6) as r:
                return json.load(r)["data"]
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 404:
                return None
            pause = float(e.headers.get("Retry-After") or 0) if e.code == 429 else 0
            jikan_pause_until[0] = time.time() + max(JIKAN_PAUSE, pause)
            raise JikanDown(str(e))
        except (OSError, ValueError) as e:
            jikan_pause_until[0] = time.time() + JIKAN_PAUSE
            raise JikanDown(str(e))


def rating_code(text, adult):
    code = next((c for pre, c in RATINGS if text and text.startswith(pre)), "")
    if not code and adult:
        return "Rx", "Adult (AniList)"
    return code, text or ""


def kitsu_text(rating, guide):
    """Kitsu's age rating (G / PG / R / R18 plus a guide line) in MyAnimeList's wording, so rating_code() reads it."""
    g = (guide or "").lower()
    if rating == "G":
        return "G - All Ages"
    if rating == "PG":
        return "PG-13 - Teens 13 or older" if "teen" in g else "PG - Children"
    if rating == "R":
        return "R+ - Mild Nudity" if "nudity" in g else "R - 17+ (violence & profanity)"
    if rating == "R18":
        return "Rx - Hentai"
    return None


def kitsu_rating(mal_id):
    """Age rating from Kitsu, looked up by MyAnimeList id. Used when MyAnimeList's own API can't be reached.
    Returns the MAL-style text, or None when Kitsu has no rating for the show; raises OSError/ValueError if Kitsu is down."""
    url = ("https://kitsu.io/api/edge/mappings?filter%5BexternalSite%5D=myanimelist/anime"
           f"&filter%5BexternalId%5D={int(mal_id)}&include=item")
    with kitsu_lock:
        time.sleep(KITSU_GAP)
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.api+json", "User-Agent": "anime-list"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.load(r)
    for item in data.get("included", []):
        a = item.get("attributes", {})
        text = kitsu_text(a.get("ageRating"), a.get("ageRatingGuide"))
        if text:
            return text
    return None


def mal_done(row):
    """Nothing more to ask MAL: the rating and the MAL score/rank/popularity are saved (or there is no MAL entry).
    1.x checked for a saved mal_score key; here a MAL-sourced rating marks the same thing (MAL's score can be empty)."""
    return bool(row["rated"] and (row["rating_src"] == "mal" or not row["id_mal"]))


def _row(media_id):
    return db.conn().execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()


def fetch_rating(media_id):
    """Ask MAL for one title's rating, score, rank and popularity and save them. When MAL can't be reached the age rating
    comes from Kitsu instead (score/rank/popularity wait for MAL). Failures are remembered so we don't retry soon."""
    ent = _row(media_id)
    if ent is None or ent["info_at"] is None or mal_done(ent):
        return
    data, text, got, paused = {}, None, False, False
    try:
        data = (jikan_data(ent["id_mal"]) if ent["id_mal"] else None) or {}
        text, got = data.get("rating"), True
    except JikanDown as e:
        paused = str(e) == "paused"
    source = "mal"
    if not got and not ent["rated"] and ent["id_mal"]:
        try:
            text = kitsu_rating(ent["id_mal"])
            got, source = text is not None, "kitsu"
        except (OSError, ValueError):
            pass
    if not got and paused:
        return   # nothing was asked; it gets queued again after the pause
    with db.tx() as c:
        ent = c.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
        if ent is None:
            return
        if not got:
            c.execute("UPDATE media SET rating_try = ? WHERE id = ?", (int(time.time()), media_id))
            return
        code, shown = rating_code(text, ent["is_adult"])
        c.execute("UPDATE media SET age_rating = ?, age_rating_text = ?, rated = 1, rating_src = ? WHERE id = ?",
                  (code, shown, source, media_id))
        if source == "mal" and ent["id_mal"]:
            c.execute("UPDATE media SET mal_score = ?, mal_rank = ?, mal_pop = ? WHERE id = ?",
                      (data.get("score"), data.get("rank"), data.get("popularity"), media_id))


def drain_ratings():
    while True:
        with queue_lock:
            if not rating_queue:
                rating_worker[0] = None
                return
            media_id = rating_queue.pop(0)
        try:
            fetch_rating(media_id)
        except Exception as e:
            print("rating lookup failed:", media_id, e)


def want_rating(media_id):
    """Queue a rating lookup (once per title), unless the last try failed recently."""
    ent = _row(media_id)
    with queue_lock:
        if (ent is None or ent["info_at"] is None or mal_done(ent) or media_id in rating_queue
                or time.time() - (ent["rating_try"] or 0) < RATING_RETRY
                or (ent["rated"] and time.time() < jikan_pause_until[0])):
            return
        rating_queue.append(media_id)
        if rating_worker[0] is None:
            rating_worker[0] = threading.Thread(target=drain_ratings, daemon=True)
            rating_worker[0].start()


def start_background():
    """At startup, queue every anime whose details are saved but whose rating or MAL score is still missing
    (1.x asked each time a card's details were read)."""
    rows = db.conn().execute("SELECT id FROM media WHERE type = 'ANIME' AND info_at IS NOT NULL AND "
                             "NOT (COALESCE(rated, 0) AND (COALESCE(rating_src, '') = 'mal' OR id_mal IS NULL))").fetchall()
    for r in rows:
        want_rating(r["id"])
