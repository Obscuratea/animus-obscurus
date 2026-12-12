"""Bring in a MyAnimeList or Anime-Planet export (api.md "POST /api/import").
MAL rows carry an id, so one AniList lookup per 50 ids matches them exactly; the rest (and every Anime-Planet row)
are created by name and left to the resolver. Everything lands in one transaction; watch dates become import events,
which undo never touches."""
from __future__ import annotations

import calendar
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime

from . import anilist, db, library
from .http import ApiError
from .matching import MATCH_V
from .media import get_media, upsert_node

PAGE = 50
MAL_QUERY = "query($ids:[Int]){Page(perPage:50){media(idMal_in:$ids,type:ANIME){idMal " + anilist.SEASON_FIELDS + "}}}"
MAL_STATUS = {"watching": "started", "completed": "finished", "on-hold": "on hold", "dropped": "dropped",
              "plan to watch": "not started"}
AP_STATUS = {"watching": "started", "watched": "finished", "want to watch": "not started", "stalled": "on hold",
             "dropped": "dropped"}
OVERRIDE = {"on hold": "hold", "dropped": "dropped"}
SOURCE = {"mal": "MyAnimeList", "animeplanet": "Anime-Planet"}
EVENT_MIN_T = 631152000   # 1990: older dates are junk (1.x import_history)
DAY = 86400


def export_time(v):
    """1.x exportTime: an export date as epoch seconds; 0 for none, zeros or anything unreadable."""
    s = str(v or "").strip()
    if not s or s.startswith("0000"):
        return 0
    s = s.replace(" ", "T").replace("Z", "+00:00")
    if "T" in s and re.search(r"[+-]\d\d$", s):
        s += ":00"
    try:
        if "T" not in s:   # a plain date counts as UTC midnight
            return calendar.timegm(datetime.strptime(s, "%Y-%m-%d").timetuple())
        return int(datetime.fromisoformat(s).timestamp())
    except (ValueError, OverflowError, OSError):
        return 0


def dated_events(prog, started, done):
    """1.x datedEvents: finished at the finish date; started at the start date unless it is the same day."""
    out = []
    if done:
        out.append(("finished", done, prog))
    if started and (not done or done - started > DAY):
        out.append(("started", started, 0 if done else prog))
    return out


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0


# ---- Reading the files

def parse_mal(text):
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.I):   # no declarations: entity expansion can blow up memory
        raise ApiError(400, "That doesn't look like a MyAnimeList export.")
    try:
        root = ET.fromstring(text.lstrip("﻿").encode("utf-8"))
    except ET.ParseError:
        root = None
    nodes = root.iter("anime") if root is not None else []
    rows = []
    for n in nodes:
        def get(tag):
            return (n.findtext(tag) or "").strip()
        status = MAL_STATUS.get(get("my_status").lower(), "not started")
        rows.append({"name": get("series_title"), "mal": _int(get("series_animedb_id")) or None, "status": status,
                     "movie": "movie" in get("series_type").lower(), "seen": max(0, _int(get("my_watched_episodes"))),
                     "total": max(0, _int(get("series_episodes"))), "rating": _int(get("my_score")),
                     "started": export_time(get("my_start_date")), "done": export_time(get("my_finish_date"))})
    if not rows:
        raise ApiError(400, "That doesn't look like a MyAnimeList export.")
    return rows


def parse_animeplanet(text):
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    rows = data if isinstance(data, list) else data.get("entries") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not any(isinstance(r, dict) and (r.get("name") or r.get("title")) and r.get("status")
                                             for r in rows):
        raise ApiError(400, "That doesn't look like an Anime-Planet export.")
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        try:
            stars = float(r.get("rating") or 0)
        except (TypeError, ValueError):
            stars = 0
        st = str(r.get("status") or "").lower()
        out.append({"name": str(r.get("name") or r.get("title") or "").strip(), "mal": None, "wont": st == "won't watch",
                    "status": AP_STATUS.get(st, "not started"), "movie": "movie" in str(r.get("type") or "").lower(),
                    "seen": max(0, _int(r.get("eps"))), "total": 0, "rating": round(stars * 2),   # half-stars out of 5
                    "started": export_time(r.get("started")), "done": export_time(r.get("completed"))})
    return out


# ---- AniList

def lookup_mal(ids):
    """({MAL id: AniList node}, number of ids left unasked) 50 ids per call. After the first failed call the rest
    aren't asked, and the pages already fetched are kept; those ids fall back to names."""
    ids = list(dict.fromkeys(i for i in ids if i))
    out = {}
    for i in range(0, len(ids), PAGE):
        chunk = ids[i:i + PAGE]
        try:
            page = anilist.gql(MAL_QUERY, {"ids": chunk}, key="Page", cost=PAGE)
        except Exception as e:
            print("import: AniList lookup failed:", e)
            return out, len(ids) - i
        for node in (page or {}).get("media") or []:
            if node.get("idMal"):
                out[node["idMal"]] = node
    return out, 0


# ---- Writing

def _have(c):
    """What is already on the anime list: names, media ids (on the list, or linked on a show), for skipping."""
    names, listed, linked = {}, {}, {}
    for s in c.execute("SELECT id, title, aliases FROM shows WHERE type = 'anime'"):
        for n in [s["title"]] + db.jget(s["aliases"], []):
            names.setdefault(str(n).lower(), s["id"])
    for e in c.execute("SELECT e.id, e.show_id, e.media_id, e.query, e.on_list FROM entries e JOIN shows s ON s.id = e.show_id "
                       "WHERE s.type = 'anime'"):
        if e["query"]:
            names.setdefault(e["query"].lower(), e["show_id"])
        if e["media_id"] is not None:
            (listed if e["on_list"] else linked).setdefault(e["media_id"], (e["show_id"], e["id"]))
    return names, listed, linked


def _watched_of(r, node):
    """Episodes to mark watched, and whether the show needs a `finished` override (length unknown)."""
    done = r["status"] == "finished"
    if r["movie"] or (node or {}).get("format") == "MOVIE":
        return (1 if done or r["seen"] else 0), False
    eps = (node or {}).get("episodes")
    if done:
        if node and node.get("status") == "FINISHED" and eps:
            return eps, False
        return max(r["seen"], r["total"], 1), True
    return (min(r["seen"], eps) if eps else r["seen"]), False


def _event(c, show_id, title, media_id, entry_id, kind, t, delta):
    if not EVENT_MIN_T <= t <= time.time() + DAY:
        return 0
    if c.execute("SELECT 1 FROM events WHERE show_id = ? AND kind = ? AND t = ? AND source = 'import'",
                 (show_id, kind, t)).fetchone():
        return 0
    library.record_event(c, t=t, show_id=show_id, show_type="anime", show_title=title, entry_id=entry_id, media_id=media_id,
                         kind=kind, label=f"{title} · {'Finished' if kind == 'finished' else 'Started'}", delta=delta,
                         source="import")
    return 1


def _add(c, r, node, now):
    """A new show (one entry) for a row; returns (show_id, entry_id, media_id)."""
    mid = node["id"] if node else None
    media = get_media(c, [mid]).get(mid) if mid is not None else None
    watched, force = _watched_of(r, node)
    kind = library.kind_of("anime", media) if node else ("movie" if r["movie"] else "season")
    sid = library._new_show(c, "anime", r["name"], mid)
    override = OVERRIDE.get(r["status"]) or ("finished" if force else None)
    c.execute("UPDATE shows SET rating = ?, override = ? WHERE id = ?",
              (r["rating"] if 1 <= r["rating"] <= 10 else None, override, sid))
    eid = c.execute(
        "INSERT INTO entries(show_id, media_id, query, kind, season, part, position, watched, match_conf, match_manual, "
        "match_v, match_at) VALUES(?,?,?,?,?,?,0,?,?,?,?,?)",
        (sid, mid, r["name"], kind, 1 if kind == "season" else None, 1 if kind == "season" else None, watched,
         1.0 if node else None, 1 if node else 0, MATCH_V if node else None, now if node else None)).lastrowid
    return sid, eid, mid


def run(rows, fmt, nodes, unasked=0):
    """Add the rows that aren't on the list yet; every row's watch dates become events. Returns the response body."""
    added = merged = skipped = wont = 0
    events, dated = 0, set()
    now = library.now()
    with db.tx() as c:
        for node in nodes.values():
            upsert_node(c, node, "ANIME")
        names, listed, linked = _have(c)
        for r in rows:
            if r.get("wont"):
                wont += 1
                continue
            if not r["name"]:
                continue
            node = nodes.get(r["mal"]) if r["mal"] else None
            mid = node["id"] if node else None
            prog = _watched_of(r, node)[0]
            if mid in listed or r["name"].lower() in names:
                skipped += 1
                sid, eid = listed.get(mid) or (names.get(r["name"].lower()), None)
                title = c.execute("SELECT title FROM shows WHERE id = ?", (sid,)).fetchone()["title"]
            elif mid in linked:   # AniList links it on a show already: put it on the list there
                sid, eid = linked[mid]
                c.execute("UPDATE entries SET on_list = 1, counted = 1, watched = MAX(watched, ?) WHERE id = ?", (prog, eid))
                s = c.execute("SELECT * FROM shows WHERE id = ?", (sid,)).fetchone()
                if s["rating"] is None and 1 <= r["rating"] <= 10:
                    c.execute("UPDATE shows SET rating = ? WHERE id = ?", (r["rating"], sid))
                if s["override"] is None and OVERRIDE.get(r["status"]):
                    c.execute("UPDATE shows SET override = ? WHERE id = ?", (OVERRIDE[r["status"]], sid))
                library._touch(c, sid)
                title = s["title"]
                merged += 1
                listed[mid] = linked.pop(mid)
            else:
                sid, eid, mid = _add(c, r, node, now)
                names[r["name"].lower()] = sid
                if mid is not None:
                    listed[mid] = (sid, eid)
                title = r["name"]
                added += 1
            n = sum(_event(c, sid, title, mid, eid, kind, t, delta) for kind, t, delta in dated_events(prog, r["started"], r["done"]))
            if n:
                dated.add(sid)
                events += n
    if added or merged:
        library.wake_resolver()
        library.wake_friends()
    return {"added": added, "merged": merged, "skipped": skipped, "wont": wont, "events": events,
            "note": _note(SOURCE[fmt], added + merged, skipped, len(dated), wont, unasked)}


def _note(src, added, skipped, dated, wont, unasked):
    if added:
        s = f"Added {added} shows from {src}" + (f" ({skipped} already on your list)" if skipped else "")
    elif skipped:
        s = f"Nothing new: all {skipped} shows are already on your list"
    else:
        s = "Nothing to add"
    if wont:
        s += f", {wont} \"won't watch\" left out"
    if dated:
        s += f". Watch dates for {dated} shows went into Stats"
    if added:
        s += ". Covers fill in as you scroll."
    if unasked:
        s += f" AniList didn't answer for {unasked} shows, so those will be matched by name."
    return s


def import_list(fmt, text):
    if fmt not in SOURCE:
        raise ApiError(400, "Format must be mal or animeplanet.")
    if not isinstance(text, str):
        raise ApiError(400, "Send the file's text.")
    rows = parse_mal(text) if fmt == "mal" else parse_animeplanet(text)
    nodes, unasked = {}, 0
    if fmt == "mal":   # before the write transaction, never inside it
        nodes, unasked = lookup_mal([r["mal"] for r in rows if r["name"]])
    return run(rows, fmt, nodes, unasked)
