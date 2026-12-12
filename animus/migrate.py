"""Bring a 1.x list (the Excel sheets plus the JSON files next to them) into animus.db, in one transaction.
design.md § Migration from 1.x. No network: everything comes from the 1.x files."""
from __future__ import annotations

import importlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import time
import traceback
from contextlib import contextmanager
from urllib.parse import parse_qs, urlparse

from . import db, paths, xlsx

ANIME_SHEET = "Anime Watch List.xlsx"
MANGA_SHEET = "Manga List.xlsx"
ANIME_OLD = "Anime Watch List (before 2.0).xlsx"
MANGA_OLD = "Manga List (before 2.0).xlsx"
SEASONS_V = 4                       # 1.x only used seasons.json entries of this version
SEASON_FORMATS = ("TV", "TV_SHORT", "ONA")
KIND_OF_FORMAT = {"MOVIE": "movie", "OVA": "ova", "SPECIAL": "special", "TV_SHORT": "special", "MUSIC": "special",
                  "ONA": "ona"}
PROG_RE = re.compile(r"^S(\d+)(?:\s*E(\d+))?$", re.I)   # 1.x parse()
STATUS_LABEL = {"not started": "Not started", "started": "Started", "on hold": "On hold", "finished": "Finished",
                "dropped": "Dropped"}
EVENT_MIN_T = 631152000              # 1990, as 1.x import_history
EP_GUESS = 12                        # 1.x epsWatched: a season of unknown length counts as 12


class MigrationError(Exception):
    pass


def parse_prog(p):
    m = PROG_RE.match((p or "").strip())
    return (int(m.group(1)), int(m.group(2) or 0)) if m else None


def parse_links(s):
    """1.x parseLinks: "1=url; 2=url" -> [(key, url)] in order; a part without "=" has key None."""
    out = []
    for x in (s or "").split(";"):
        x = x.strip()
        if not x:
            continue
        k, sep, v = x.partition("=")
        if sep and k.strip().isdigit():
            out.append((int(k.strip()), v.strip()))
        else:
            out.append((None, x))
    return out


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
    except FileNotFoundError:
        return default
    except ValueError:
        raise MigrationError(f"{os.path.basename(path)} is damaged")
    return v if isinstance(v, type(default)) else default


def _int(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def sheet_path(v1_dir, kind="anime"):
    names = (ANIME_SHEET, ANIME_OLD) if kind == "anime" else (MANGA_SHEET, MANGA_OLD)
    for n in names:
        p = os.path.join(v1_dir, n)
        if os.path.isfile(p):
            return p
    return None


# ---- Reading the 1.x folder

def read_v1(v1_dir):
    """Everything the migration needs from a 1.x data folder, as plain Python data."""
    anime_path = sheet_path(v1_dir, "anime")
    if anime_path is None:
        raise MigrationError("there's no Anime Watch List.xlsx in that folder")
    try:
        anime = xlsx.read_items(anime_path)
    except Exception:
        raise MigrationError("the anime list sheet couldn't be read")
    manga_path = sheet_path(v1_dir, "manga")
    manga = []
    if manga_path:
        try:
            manga = xlsx.read_items(manga_path)
        except Exception:
            raise MigrationError("the manga list sheet couldn't be read")
    covers = _load(os.path.join(v1_dir, "covers", "covers.json"), {})
    for ent in covers.values():   # copies before 1.4.2 saved only the file, which is named after the AniList id
        if not isinstance(ent, dict):
            continue
        stem = (ent.get("file") or "").split(".")[0]
        if "id" not in ent and stem.isdigit():
            ent["id"] = int(stem)
    return {
        "dir": v1_dir, "anime_path": anime_path, "manga_path": manga_path,
        "anime": anime, "manga": manga,
        "covers": {k: v for k, v in covers.items() if isinstance(v, dict)},
        "seasons": {k: v for k, v in _load(os.path.join(v1_dir, "seasons.json"), {}).items() if isinstance(v, dict)},
        "info": {k: v for k, v in _load(os.path.join(v1_dir, "info.json"), {}).items() if isinstance(v, dict)},
        "manga_db": {k: v for k, v in _load(os.path.join(v1_dir, "manga.json"), {}).items() if isinstance(v, dict)},
        "settings": _load(os.path.join(v1_dir, "settings.json"), {}),
        "friends": {k: v for k, v in _load(os.path.join(v1_dir, "friends.json"), {}).items() if isinstance(v, dict)},
        "history": [e for e in _load(os.path.join(v1_dir, "history.json"), []) if isinstance(e, dict)],
    }


# ---- Media rows from the saved AniList data

def _next_part(season):
    """The part a season's next episode belongs to: the one with next-1 episodes out, else the last known one."""
    nxt = season.get("next")
    parts = season.get("parts") or []
    if not nxt or not parts:
        return None
    for p in parts:
        if p.get("episodes") is not None and p["episodes"] == nxt.get("episode", 0) - 1:
            return p["id"]
    known = [p for p in parts if p.get("episodes") is not None]
    return (known[-1] if known else parts[0])["id"]


def build_media(v1):
    """{media id: {column: value}} from seasons.json, covers.json, info.json and manga.json."""
    media = {}

    def row(i, mtype="ANIME"):
        return media.setdefault(int(i), {"type": mtype})

    for ent in v1["seasons"].values():
        if not _seasons_ok(ent):
            continue
        at = _int(ent.get("at"))
        for s in ent.get("seasons") or []:
            nxt_id = _next_part(s)
            for k, p in enumerate(s.get("parts") or []):
                if not isinstance(p, dict) or _int(p.get("id")) is None:
                    continue
                r = row(p["id"])
                r["released"] = _int(p.get("episodes"))
                if at and (r.get("node_at") or 0) < at:
                    r["node_at"] = at
                if p["id"] == nxt_id:
                    r["next_ep"], r["next_at"] = _int(s["next"].get("episode")), _int(s["next"].get("at"))
                if k == 0:
                    r.setdefault("title_en", s.get("title"))
                    r.setdefault("title_ro", s.get("ro") or s.get("title"))
                    r.setdefault("title_jp", s.get("jp") or s.get("ro") or s.get("title"))
                    if s.get("cover"):
                        r.setdefault("cover_url", s["cover"])
    for ent in v1["covers"].values():
        i = _int(ent.get("id"))
        if i is None or not ent.get("file"):
            continue
        r = row(i)
        if ent.get("url"):
            r.setdefault("cover_url", ent["url"])
        if ent.get("fmt"):
            r.setdefault("format", ent["fmt"])
        if ent.get("year"):
            r.setdefault("year", _int(ent["year"]))
        if ent.get("match"):
            r.setdefault("title_en", ent["match"])
    for key, ent in v1["info"].items():
        i = _int(key)
        if i is None:
            continue
        r = row(i)
        titles = ent.get("titles") or {}
        for k, col in (("en", "title_en"), ("ro", "title_ro"), ("jp", "title_jp")):
            if titles.get(k):
                r[col] = titles[k]
        for k, col in (("format", "format"), ("status", "status"), ("rating", "age_rating"), ("ratingText", "age_rating_text"),
                       ("rating_src", "rating_src"), ("desc", "description")):
            if ent.get(k) is not None:
                r[col] = ent[k]
        for k, col in (("year", "year"), ("al_score", "al_score"), ("mal", "id_mal"), ("mal_rank", "mal_rank"),
                       ("mal_pop", "mal_pop"), ("rating_try", "rating_try")):
            if ent.get(k) is not None:
                r[col] = _int(ent[k])
        if ent.get("mal_score") is not None:
            r["mal_score"] = float(ent["mal_score"])
        start = ent.get("start") or {}
        r["start_y"], r["start_m"], r["start_d"] = _int(start.get("year")), _int(start.get("month")), _int(start.get("day"))
        if "adult" in ent:
            r["is_adult"] = int(bool(ent["adult"]))
        if "uncensored" in ent:
            r["uncensored"] = int(bool(ent["uncensored"]))
        if ent.get("tags") is not None:
            r["tags"] = db.jdump(ent["tags"])
        rated = ent.get("rated")
        if "partial" in ent and rated is None:
            rated = ent["partial"] is False   # 1.x info_for: partial False meant rated
        r["rated"] = int(bool(rated))
        complete = all(ent.get(k) is not None for k in ("format", "desc", "al_score", "titles", "status"))
        r["info_at"] = _int(ent.get("at")) if complete and ent.get("partial") is not True else None
    for ent in v1["manga_db"].values():
        i = _int(ent.get("id"))
        if i is None:
            continue
        r = row(i, "MANGA")
        r["type"] = "MANGA"
        for k, col in (("title", "title_en"), ("ro", "title_ro"), ("jp", "title_jp"), ("format", "format"),
                       ("status", "status"), ("country", "country"), ("desc", "description"), ("cover", "cover_url"),
                       ("url", "site_url")):
            if ent.get(k):
                r[col] = ent[k]
        for k, col in (("chapters", "chapters"), ("volumes", "volumes"), ("score", "al_score"), ("pop", "popularity"),
                       ("year", "year")):
            if ent.get(k) is not None:
                r[col] = _int(ent[k])
        if ent.get("genres") is not None:
            r["genres"] = db.jdump(ent["genres"])
        r["node_at"] = _int(ent.get("at"))
    for r in media.values():
        if r["type"] != "ANIME":
            continue
        if "status" not in r:   # info.json didn't say: work it out from what 1.x saved (unknown stays NULL)
            if r.get("next_ep") is not None:
                r["status"] = "RELEASING"
            elif r.get("released") is not None:
                r["status"] = "FINISHED"
        if r.get("status") == "FINISHED" and r.get("released") is not None:
            r.setdefault("episodes", r["released"])
    return media


# ---- Grouping and progress (anime)

def match_of(v1, name):
    """The covers.json entry for a row, or None; `id` is None for a name AniList had no match for."""
    return v1["covers"].get(name)


def _seasons_ok(ent):
    """A seasons.json entry 1.x wrote: v4 (1.5+), v3 (1.4.2), v2 (1.4.0-1.4.1) or no "v" (1.3.x). They all hold
    seasons -> parts -> {id, episodes}; only v4 has "rel"."""
    v = ent.get("v")
    if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= SEASONS_V):
        return False
    ss = ent.get("seasons")
    return isinstance(ss, list) and all(
        isinstance(s, dict) and isinstance(s.get("parts") or [], list)
        and all(isinstance(p, dict) and isinstance(p.get("id"), int) and not isinstance(p.get("id"), bool)
                and (p.get("episodes") is None or isinstance(p.get("episodes"), int)) for p in s.get("parts") or [])
        for s in ss)


def seasons_of(v1, name):
    ent = v1["seasons"].get(name)
    if ent and _seasons_ok(ent) and v1["covers"].get(name) is not None:
        ss = [s for s in ent.get("seasons") or [] if s.get("parts")]
        return ss or None
    return None


def rel_of(v1, name):
    ent = v1["seasons"].get(name)
    if ent and _seasons_ok(ent) and v1["covers"].get(name) is not None:
        return [i for i in (ent.get("rel") or []) if isinstance(i, int)]
    return []


def group_keys(v1, items):
    """1.x groupKeys: which card each row is on. "a:<root id>" for matched rows, "n:<name>" for the rest."""
    key, by_id, lone = {}, {}, []
    for it in items:
        ss, m = seasons_of(v1, it["name"]), match_of(v1, it["name"])
        root = ss[0]["parts"][0]["id"] if ss else (m or {}).get("id")
        if not root:
            key[it["name"]] = "n:" + it["name"].lower()
            continue
        key[it["name"]] = f"a:{root}"
        # An OVA, movie, special or one-off spin-off with no seasons of its own: AniList hangs it off its parent show.
        if m and m.get("id") and (not ss or (len(ss) == 1 and len(ss[0]["parts"]) == 1)):
            lone.append(it)
            continue
        for s in ss or []:
            for p in s["parts"]:
                by_id[p["id"]] = f"a:{root}"
    lone_by = {match_of(v1, it["name"])["id"]: key[it["name"]] for it in lone}
    for it in lone:
        rel = rel_of(v1, it["name"])
        k = next((by_id[i] for i in rel if i in by_id), None) or next((lone_by[i] for i in rel if i in lone_by), None)
        if k:
            key[it["name"]] = k
            lone_by[match_of(v1, it["name"])["id"]] = k
    return key


def _fmt_of(v1, media, mid):
    if mid is None:
        return None
    return (media.get(mid) or {}).get("format")


def _is_movie(it, fmt):
    """1.x isMovie: added as a movie, or AniList says it is one (imports brought movies in as "S1 E1")."""
    p = it["progress"]
    if p.lower() == "movie":
        return True
    pp = parse_prog(p)
    return (pp is None or pp in ((1, 0), (1, 1))) and fmt == "MOVIE"


def _kind(fmt, movie):
    if movie:
        return "movie"
    return KIND_OF_FORMAT.get(fmt or "", "other")


def _rank(it, row_season):
    p = parse_prog(it["progress"])
    fin = it["status"] == "finished"
    if p:
        return (p[0], p[1], fin)
    if fin:
        return (row_season or 0, 10 ** 9, fin)   # finished, no progress text: all of its season
    return (0, 0, False)                          # nothing watched yet: no progress to rank by


class Plan:
    """What the migration will write: shows (with entries), media rows, events, settings and friends."""

    def __init__(self):
        self.shows = []
        self.media = {}
        self.events = []
        self.settings = {}
        self.friends = {}
        self.notes = []
        self.by_name = {}      # anime row name -> index into shows
        self.listed_ids = set()   # AniList ids some anime row is matched to
        self.anime_rows = 0
        self.manga_rows = 0


def _new_entry(**kw):
    e = {"media_id": None, "query": "", "kind": "season", "season": None, "part": None, "counted": 1, "on_list": 1,
         "watched": 0, "link": "", "rating": None, "notes": "", "match_conf": None, "match_manual": 0, "match_ok": 0,
         "match_search": None, "match_v": None, "match_at": None}
    e.update(kw)
    return e


def _match_cols(m, name):
    if not m:
        return {"query": name}
    return {"query": name, "match_conf": m.get("conf"), "match_manual": int(bool(m.get("manual") or m.get("search"))),
            "match_ok": int(bool(m.get("ok"))), "match_search": m.get("search") or None, "match_v": _int(m.get("v")),
            "match_at": _int(m.get("at"))}


def _rating(v):
    r = xlsx.clean_rating(v)
    return int(r) if r else None


def _times(history, names):
    ts = [int(e["t"]) for e in history if e.get("name") in names and isinstance(e.get("t"), (int, float))]
    return (min(ts), max(ts)) if ts else (None, None)


def plan_anime_group(v1, plan, rows, now):
    """One show from the rows 1.x put on one card."""
    media = plan.media
    matches = {it["name"]: match_of(v1, it["name"]) for it in rows}
    mid_of = {n: _int((m or {}).get("id")) for n, m in matches.items()}
    # The chain: the longest seasons list among the rows whose own seasons start this show.
    chain, chain_at = [], None
    for it in rows:
        ss = seasons_of(v1, it["name"])
        if ss and len(ss) > len(chain):
            chain, chain_at = ss, _int(v1["seasons"][it["name"]].get("at"))
    if len(chain) == 1 and len(chain[0]["parts"]) == 1:
        only = chain[0]["parts"][0]["id"]
        fmt = _fmt_of(v1, media, only)
        lead_movie = any(mid_of[it["name"]] == only and _is_movie(it, fmt) for it in rows)
        if (fmt and fmt not in SEASON_FORMATS) or lead_movie:
            chain = []   # a lone movie / OVA: its "season" is the entry itself
    entries, by_mid, season_parts = [], {}, {}
    for sn, s in enumerate(chain, 1):
        for pn, p in enumerate(s["parts"], 1):
            e = _new_entry(media_id=p["id"], kind="season", season=sn, part=pn)
            entries.append(e)
            by_mid[p["id"]] = e
            season_parts.setdefault(sn, []).append(e)
    rel_src = {}

    def released(e):
        return (media.get(e["media_id"]) or {}).get("released") if e["media_id"] is not None else None

    def season_of_mid(mid):
        e = by_mid.get(mid)
        return e["season"] if e is not None and e["kind"] == "season" else None

    # Every row gets its entry.
    row_entry = {}
    for it in rows:
        mid = mid_of[it["name"]]
        fmt = _fmt_of(v1, media, mid)
        movie = _is_movie(it, fmt)
        if mid is not None and mid in by_mid:
            e = by_mid[mid]
        elif mid is not None and not season_parts and not movie and (fmt in SEASON_FORMATS or fmt is None):
            # a show with no saved seasons yet (1.x hadn't linked them): its match is season 1 until the resolver runs
            e = _new_entry(media_id=mid, kind="season", season=1, part=1)
            entries.append(e)
            by_mid[mid] = e
            season_parts[1] = [e]
        elif mid is not None:
            e = _new_entry(media_id=mid, kind=_kind(fmt, movie), season=None, part=None)
            entries.append(e)
            by_mid[mid] = e
        else:
            p = parse_prog(it["progress"])
            e = _new_entry(kind="movie" if movie else "season", season=None if movie else (p[0] if p else 1),
                           part=None if movie else 1)
            entries.append(e)
        if not e["query"]:
            e.update(_match_cols(matches[it["name"]], it["name"]))
        row_entry[id(it)] = (e, movie)
        for i in rel_of(v1, it["name"]):
            rel_src.setdefault(i, None)
    season_rows = [it for it in rows if row_entry[id(it)][0]["kind"] == "season" and row_entry[id(it)][0]["media_id"] is not None]
    pool = season_rows or rows
    main = max(pool, key=lambda it: _rank(it, season_of_mid(mid_of[it["name"]])))   # max keeps the first of equals
    finished_unknown = False

    def fill_season(sn):
        """Every part of season sn fully watched; False when a part's length isn't known."""
        ok = True
        for e in season_parts.get(sn, []):
            r = released(e)
            if r is None:
                ok = False
            else:
                e["watched"] = max(e["watched"], r)
        return ok

    uncounted_sets, notes_extra = [], []
    for it in rows:
        e, movie = row_entry[id(it)]
        p = parse_prog(it["progress"])
        fin = it["status"] == "finished"
        if e["kind"] == "season" and e["media_id"] is not None and season_parts:
            row_season = e["season"]
            uncounted = set()
            if p:
                n, m = p
                if m > 0 or it["status"] != "not started":
                    for sn in range(1, n):
                        fill_season(sn)
                else:
                    for sn in range(1, n):
                        uncounted.update(id(x) for x in season_parts.get(sn, []))
                parts = season_parts.get(n, [])
                if not parts:   # further than the saved seasons go: keep what the row said in the notes
                    notes_extra.append(f"1.x progress: {it['progress']}")
                    plan.notes.append(f"{it['name']}: progress {it['progress']} is past the saved seasons; kept in the notes")
                if m > 0:
                    rem = m
                    for k, x in enumerate(parts):
                        r = released(x)
                        take = rem if (k == len(parts) - 1 or r is None) else min(rem, r)
                        x["watched"] = max(x["watched"], take)
                        rem -= take
                        if rem <= 0:
                            break
                row_season = n
            uncounted_sets.append(uncounted)
            if fin:
                ok = all([fill_season(sn) for sn in range(1, row_season + 1)])
                if not ok and it is main:
                    finished_unknown = True
        elif e["kind"] == "season" and e["media_id"] is None:   # not matched yet: keep what the row said
            if p:
                e["watched"] = max(e["watched"], p[1])
            if fin and it is main:
                finished_unknown = True
        else:
            r = released(e)
            if movie:
                if fin:
                    e["watched"] = max(e["watched"], 1)
                    if r is None and it is main:
                        finished_unknown = True
            else:
                if p:
                    e["watched"] = max(e["watched"], p[1])
                if fin:
                    if r is not None:
                        e["watched"] = max(e["watched"], r)
                    elif it is main:
                        finished_unknown = True
    if uncounted_sets:
        drop = set.intersection(*uncounted_sets)
        for e in entries:
            if id(e) in drop and not e["watched"]:
                e["counted"] = 0
    # Ratings and notes of the other rows go on their own entries.
    for it in rows:
        if it is main:
            continue
        e = row_entry[id(it)][0]
        if it["rating"] and e["rating"] is None:
            e["rating"] = _rating(it["rating"])
        elif it["rating"] and _rating(it["rating"]) != e["rating"]:   # two rows on one entry, two ratings: keep both
            e["notes"] = (e["notes"] + f"\nRating from {it['name']}: {it['rating']}").strip()
            plan.notes.append(f"{it['name']}: its rating {it['rating']} shares an entry with another rating; kept in the notes")
        if it["notes"]:
            e["notes"] = (e["notes"] + "\n" + it["notes"]).strip()
    # Links: "1=url; 2=url" go to the first part of each season; the main row's win.
    no_season = 0
    for it in [main] + [x for x in rows if x is not main]:
        e, movie = row_entry[id(it)]
        for k, url in parse_links(it["links"]):
            if not url:
                continue
            target = None
            if e["kind"] == "season" and e["media_id"] is not None and k is not None:
                target = (season_parts.get(k) or [None])[0]
                if target is None:
                    notes_extra.append(f"Watch link for season {k}: {url}")
                    no_season += 1
                    continue
            elif e["kind"] == "season" and e["media_id"] is None and k is not None and k != (e["season"] or 1):
                notes_extra.append(f"Watch link for season {k}: {url}")
                no_season += 1
                continue
            else:
                target = e
            if not target["link"]:
                target["link"] = url
            elif target["link"] != url:   # another row (or the same row twice) had a different link here: keep it
                where = f" for season {k}" if k is not None else ""
                notes_extra.append(f"Watch link{where}: {url}")
                plan.notes.append(f"{it['name']}: a second watch link{where} was kept in the notes")
    # Linked AniList entries not on the list: optional, once their media are known (format from info.json).
    on_list_ids = plan.listed_ids
    for i in rel_src:
        if i in by_mid or i in on_list_ids:
            continue
        fmt = _fmt_of(v1, media, i)
        if not fmt:
            continue
        e = _new_entry(media_id=i, kind=_kind(fmt, False), counted=0, on_list=0)
        entries.append(e)
        by_mid[i] = e
    for pos, e in enumerate(entries):
        e["position"] = pos
    names = [it["name"] for it in rows]
    first, last = _times(v1["history"], set(names))
    withs = []
    for it in [main] + [x for x in rows if x is not main]:
        for w in it["with"].split(","):
            w = w.strip()
            if w and w.lower() not in [x.lower() for x in withs]:
                withs.append(w)
    notes = main["notes"]
    if notes_extra:
        notes = (notes + "\n" + "\n".join(notes_extra)).strip()
        if no_season:
            plan.notes.append(f"{main['name']}: {no_season} watch link(s) had no season to go on; kept in the notes")
    override = {"on hold": "hold", "dropped": "dropped"}.get(main["status"])
    if override is None and finished_unknown:
        override = "finished"
    # Progress past the seasons 1.x had saved (or a show it never linked seasons for): kept per show until the resolver
    # links the seasons, then spread over them (library.sync_chain), as step 4 does here.
    v1_progress = None
    main_e, mp = row_entry[id(main)][0], parse_prog(main["progress"])
    if main_e["kind"] == "season" and main_e["media_id"] is not None and mp and mp[0] > len(chain) \
            and (chain or mp[0] > 1 or mp[1] > 0 or main["status"] == "finished"):
        v1_progress = {"prog": main["progress"], "status": main["status"],
                       "override": "finished" if override == "finished" and finished_unknown else None}
    root = chain[0]["parts"][0]["id"] if chain else next((mid_of[it["name"]] for it in [main] + rows if mid_of[it["name"]]), None)
    show = {"type": "anime", "title": main["name"], "aliases": [n for n in dict.fromkeys(names) if n != main["name"]],
            "root_media": root, "pinned": int(any(it["pinned"] for it in rows)), "rec": int(any(it["rec"] for it in rows)),
            "rating": _rating(main["rating"]), "notes": notes, "with_who": ", ".join(withs),
            "override": override,
            "cover_url": main["cover"] or next((it["cover"] for it in rows if it["cover"]), "") or None,
            "added_at": first or now, "updated_at": last or now, "chain_at": chain_at if chain else None,
            "entries": entries, "chain": chain, "v1_progress": v1_progress}
    idx = len(plan.shows)
    plan.shows.append(show)
    for n in names:
        plan.by_name[n] = idx


def plan_manga(v1, plan, now):
    for it in v1["manga"]:
        m = v1["manga_db"].get(it["name"]) or {}
        mid = _int(m.get("id"))
        digits = re.sub(r"\D", "", it["progress"].split(".")[0])[:6]
        watched = int(digits) if digits else 0
        med = plan.media.get(mid) or {}
        override = {"on hold": "hold", "dropped": "dropped"}.get(it["status"])
        if it["status"] == "finished":
            if med.get("status") == "FINISHED" and med.get("chapters"):
                watched = max(watched, med["chapters"])
            else:
                override = "finished"
        link = it["links"]
        e = _new_entry(media_id=mid, kind="manga", watched=watched, link=link, query=it["name"], position=0,
                       match_manual=int(bool(m.get("manual"))), match_at=_int(m.get("at")), match_v=_int(m.get("v")),
                       match_conf=1.0 if m.get("manual") and mid else None)
        plan.shows.append({"type": "manga", "title": it["name"], "aliases": [], "root_media": mid,
                           "pinned": int(it["pinned"]), "rec": 0, "rating": _rating(it["rating"]), "notes": it["notes"],
                           "with_who": "", "override": override, "cover_url": it["cover"] or None,
                           "added_at": now, "updated_at": now, "chain_at": None, "entries": [e], "chain": []})


# ---- History -> events

def _overall(prog, status, chain, media, movie):
    """Episodes watched for a 1.x (progress, status) pair, counted along the show's chain."""
    if status == "not started":
        return 0
    if movie or (prog or "").lower() == "movie":
        return 1 if status == "finished" else 0
    p = parse_prog(prog)
    if not p:
        return 0
    n, m = p
    total = 0
    for sn in range(1, n):
        eps = None
        if sn <= len(chain):
            known = [(media.get(x["id"]) or {}).get("released") for x in chain[sn - 1]["parts"]]
            known = [k for k in known if k is not None]
            eps = sum(known) if known else None
        total += eps if eps is not None else EP_GUESS
    return total + m


def plan_events(v1, plan):
    now = time.time() + 86400
    for e in v1["history"]:
        t = _int(e.get("t"))
        status = e.get("status")
        if t is None or not EVENT_MIN_T <= t <= now or status not in STATUS_LABEL:
            continue
        name = str(e.get("name", ""))[:300]
        frm, to = str(e.get("from") or "")[:20], str(e.get("to") or "")[:20]
        was = e.get("was") if e.get("was") in STATUS_LABEL else ""
        idx = plan.by_name.get(name)
        show = plan.shows[idx] if idx is not None else None
        movie = bool(show) and not show["chain"] and any(x["kind"] == "movie" for x in show["entries"])
        chain = show["chain"] if show else []
        delta = _overall(to, status, chain, plan.media, movie) - _overall(frm, was, chain, plan.media, movie)
        if status == "finished" and was != "finished":
            kind, label = "finished", f"{name} · Finished"
        elif status == "started" and was != "started":
            kind, label = "started", f"{name} · Started"
        elif frm != to:
            kind, label = "progress", f"{name} · {frm or '–'} → {to or '–'}"
        else:
            kind, label = "status", f"{name} · {STATUS_LABEL[status]}"
        plan.events.append({"t": t, "show": idx, "show_title": show["title"] if show else name,
                            "media_id": show["root_media"] if show else None, "kind": kind, "label": label,
                            "delta": delta})


# ---- Settings and friends

def plan_settings(v1, plan):
    for k, v in v1["settings"].items():
        if k == "theme" and isinstance(v, dict) and isinstance(v.get("art"), str) and v["art"].startswith("/api/cover"):
            v = dict(v)
            name = (parse_qs(urlparse(v["art"]).query).get("name") or [""])[0]
            mid = _int((v1["covers"].get(name) or {}).get("id")) if name else None
            if mid:
                v["art"] = f"/api/cover?media={mid}"
            else:
                v.pop("art")
        plan.settings[k] = v
    for who, ent in v1["friends"].items():
        items = ent.get("items")
        if not isinstance(items, list):
            continue
        plan.friends[str(who)[:40]] = {"at": _int(ent.get("at")) or int(time.time()), "code": ent.get("code"),
                                       "items": items}


def build_plan(v1):
    now = int(time.time())
    plan = Plan()
    plan.media = build_media(v1)
    plan.anime_rows = len(v1["anime"])
    plan.manga_rows = len(v1["manga"])
    plan.listed_ids = {_int((match_of(v1, it["name"]) or {}).get("id")) for it in v1["anime"]} - {None}
    keys = group_keys(v1, v1["anime"])
    groups = {}
    for it in v1["anime"]:
        groups.setdefault(keys[it["name"]], []).append(it)
    for rows in groups.values():
        plan_anime_group(v1, plan, rows, now)
    plan_manga(v1, plan, now)
    plan_events(v1, plan)
    plan_settings(v1, plan)
    return plan


# ---- Writing

def _insert_event(c, **f):
    """The events row for a 1.x history line (library.record_event's columns; not undoable)."""
    cols = ("t", "show_id", "show_type", "show_title", "entry_id", "media_id", "kind", "label", "delta", "before", "after",
            "source", "undone")
    vals = [f.get(k) for k in cols]
    vals[cols.index("source")] = f.get("source") or "app"
    vals[cols.index("undone")] = f.get("undone") or 0
    vals[cols.index("delta")] = f.get("delta") or 0
    cur = c.execute(f"INSERT INTO events({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", vals)
    return cur.lastrowid


MEDIA_COLS = None


def _media_cols(c):
    global MEDIA_COLS
    if MEDIA_COLS is None:
        MEDIA_COLS = {r[1] for r in c.execute("PRAGMA table_info(media)")}
    return MEDIA_COLS


def write_plan(c, plan, merge):
    """Insert the plan's rows. `merge` = the library already has shows: existing media, settings and friends win."""
    cols_ok = _media_cols(c)
    for mid, cols in plan.media.items():
        if c.execute("SELECT 1 FROM media WHERE id = ?", (mid,)).fetchone():
            continue
        cols = {k: v for k, v in cols.items() if k in cols_ok}
        c.execute(f"INSERT INTO media(id, {', '.join(cols)}) VALUES(?, {', '.join('?' * len(cols))})", (mid, *cols.values()))
    show_ids = []
    stats = {"entries": 0, "anime": 0, "manga": 0, "skipped": 0, "events": 0}
    have = {"anime": set(), "manga": set()}
    if merge:   # bringing in another folder: a show already on the list (by title or alias) isn't added twice
        for r in c.execute("SELECT type, title, aliases FROM shows"):
            names = have.setdefault(r["type"], set())
            names.add(r["title"].strip().lower())
            names.update(str(a).strip().lower() for a in db.jget(r["aliases"], []))
    for s in plan.shows:
        if merge and {n.strip().lower() for n in [s["title"]] + s["aliases"]} & have.get(s["type"], set()):
            show_ids.append(None)
            stats["skipped"] += 1
            continue
        stats[s["type"]] += 1
        cur = c.execute("INSERT INTO shows(type, title, aliases, root_media, pinned, rec, rating, notes, with_who, override, "
                        "cover_url, added_at, updated_at, chain_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (s["type"], s["title"], db.jdump(s["aliases"]), s["root_media"], s["pinned"], s["rec"], s["rating"],
                         s["notes"] or "", s["with_who"] or "", s["override"], s["cover_url"], s["added_at"], s["updated_at"],
                         s["chain_at"]))
        sid = cur.lastrowid
        show_ids.append(sid)
        if s.get("v1_progress"):
            left = {str(e["media_id"]): e["watched"] for e in s["entries"] if e["media_id"] is not None}
            c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                      (f"v1_progress:{sid}", db.jdump(dict(s["v1_progress"], t=int(time.time()), root=s["root_media"],
                                                           left=left))))
        for e in s["entries"]:
            c.execute("INSERT INTO entries(show_id, media_id, query, kind, season, part, position, counted, on_list, "
                      "user_placed, watched, link, rating, notes, match_conf, match_manual, match_ok, match_search, match_v, "
                      "match_at) VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,?)",
                      (sid, e["media_id"], e["query"] or "", e["kind"], e["season"], e["part"], e["position"], e["counted"],
                       e["on_list"], e["watched"], e["link"] or "", e["rating"], e["notes"] or "", e["match_conf"],
                       e["match_manual"], e["match_ok"], e["match_search"], e["match_v"], e["match_at"]))
            stats["entries"] += 1
    for ev in plan.events:
        sid = show_ids[ev["show"]] if ev["show"] is not None else None
        if merge and (ev["show"] is not None and sid is None or c.execute(
                "SELECT 1 FROM events WHERE source = 'v1' AND t = ? AND label = ?", (ev["t"], ev["label"])).fetchone()):
            continue   # its show was skipped, or this history line is already in
        stats["events"] += 1
        _insert_event(c, t=ev["t"], show_id=sid, show_type="anime", show_title=ev["show_title"], media_id=ev["media_id"],
                      kind=ev["kind"], label=ev["label"], delta=ev["delta"], source="v1")
    verb = "INSERT OR IGNORE" if merge else "INSERT OR REPLACE"
    for k, v in plan.settings.items():
        c.execute(f"{verb} INTO settings(key, value) VALUES(?, ?)", (k, db.jdump(v)))
    for who, f in plan.friends.items():
        c.execute(f"{verb} INTO friends(name, at, code, items) VALUES(?, ?, ?, ?)",
                  (who, f["at"], f["code"], db.jdump(f["items"])))
    return stats


@contextmanager
def _write(c, dry_run):
    """One transaction; rolled back at the end for a dry run."""
    with db.write_lock:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            c.execute("ROLLBACK")
            raise
        c.execute("ROLLBACK" if dry_run else "COMMIT")


def memory_db():
    """An empty in-memory database with the 2.0 schema (dry runs)."""
    c = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.executescript(db.SCHEMA)
    c.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION}")
    return c


def copy_covers(v1_dir, data_dir):
    """The 1.x cover images (<id>.jpg and u-<sha1> files) into <data>/covers/; existing files are kept."""
    src = os.path.join(v1_dir, "covers")
    dst = os.path.join(data_dir, "covers")
    if not os.path.isdir(src) or os.path.realpath(src) == os.path.realpath(dst):
        return 0
    os.makedirs(dst, exist_ok=True)
    n = 0
    for f in os.listdir(src):
        if not (re.fullmatch(r"\d+\.jpg", f) or f.startswith("u-")):
            continue
        to = os.path.join(dst, f)
        if os.path.exists(to) or not os.path.isfile(os.path.join(src, f)):
            continue
        shutil.copy2(os.path.join(src, f), to)
        n += 1
    return n


def _rename_sheets(v1):
    notes = []
    for path, new in ((v1["anime_path"], ANIME_OLD), (v1["manga_path"], MANGA_OLD)):
        if not path or os.path.basename(path) == new:
            continue
        to = os.path.join(os.path.dirname(path), new)
        try:
            if os.path.exists(to):
                raise OSError("a file with that name is already there")
            os.rename(path, to)
        except OSError as e:
            notes.append(f"couldn't rename {os.path.basename(path)}: {e}")
    return notes


def report_for(v1_dir, plan=None, stats=None, ok=True, error=None, notes=None):
    """MigrationReport. `stats` (from write_plan) gives what went in; without it, what the plan holds."""
    shows = [s for s in plan.shows if s["type"] == "anime"] if plan else []
    out = {"from": v1_dir, "at": int(time.time()), "shows": len(shows),
           "entries": sum(len(s["entries"]) for s in plan.shows) if plan else 0, "rows": plan.anime_rows if plan else 0,
           "manga": sum(1 for s in plan.shows if s["type"] == "manga") if plan else 0,
           "events": len(plan.events) if plan else 0, "friends": len(plan.friends) if plan else 0,
           "unmatched": sum(1 for s in plan.shows for e in s["entries"] if e["media_id"] is None) if plan else 0,
           "ok": ok, "error": error, "notes": list(notes or [])}
    if stats:
        out.update(shows=stats["anime"], manga=stats["manga"], entries=stats["entries"], events=stats["events"])
        if stats["skipped"]:
            out["skipped"] = stats["skipped"]
            out["notes"].append(f"{stats['skipped']} show(s) were already on your list and were left as they are")
    return out


def same_folder(a, b):
    return bool(a) and bool(b) and os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def already_migrated(v1_dir, c=None):
    """Whether this 1.x folder was brought in before (meta migrated_from / migrated_folders)."""
    c = c or db.conn()
    seen = []
    for key in ("migrated_from", "migrated_folders"):
        row = c.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        v = db.jget(row[0]) if row else None
        seen += v if isinstance(v, list) else [v]
    return any(same_folder(v1_dir, x) for x in seen if isinstance(x, str))


AUTO = object()


def migrate(v1_dir, conn=None, dry_run=False, data_dir=AUTO, rename=True, record=True):
    """Move a 1.x data folder into the database in one transaction and return a MigrationReport.
    Cover images go to <data_dir>/covers (default: the app's data folder; None skips them).
    `record`: keep the report in meta for the page (the automatic first-start migration). "Bring in an older Animus
    folder" passes False: its report is only its answer.
    On any error nothing is written (except a recorded report) and the 1.x files are untouched."""
    v1_dir = os.path.abspath(v1_dir)
    c = conn if conn is not None else db.conn()
    plan = None
    try:
        v1 = read_v1(v1_dir)
        plan = build_plan(v1)
        with _write(c, dry_run):
            before = c.execute("SELECT COUNT(*) FROM shows").fetchone()[0]
            merge = before > 0
            stats = write_plan(c, plan, merge)
            report = report_for(v1_dir, plan, stats, notes=plan.notes)
            n_shows = c.execute("SELECT COUNT(*) FROM shows").fetchone()[0]
            if n_shows - before != stats["anime"] + stats["manga"]:
                raise MigrationError("the shows didn't all go in")
            row = c.execute("SELECT value FROM meta WHERE key = 'migrated_folders'").fetchone()
            folders = [f for f in (db.jget(row[0], []) if row else []) if isinstance(f, str)]
            c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('migrated_folders', ?)",
                      (db.jdump(folders + [os.path.realpath(v1_dir)]),))
            c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('migrated_from', ?)", (db.jdump(v1_dir),))
            if record:
                c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('migration_report', ?)", (db.jdump(report),))
    except Exception as e:
        traceback.print_exc()
        msg = str(e) if isinstance(e, MigrationError) else f"{type(e).__name__}: {e}"
        report = report_for(v1_dir, plan, ok=False, error=msg, notes=plan.notes if plan else [])
        if not dry_run and record:
            try:
                with _write(c, False):
                    c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('migration_report', ?)", (db.jdump(report),))
            except Exception:
                traceback.print_exc()
        return report
    if dry_run:
        report["dry_run"] = True
        report["plan"] = [{"type": s["type"], "title": s["title"], "aliases": s["aliases"], "override": s["override"],
                           "entries": [(e["kind"], e["season"], e["part"], e["media_id"], e["watched"], e["counted"])
                                       for e in s["entries"]]} for s in plan.shows]
        return report
    extra = []
    target = paths.DATA_DIR if data_dir is AUTO else data_dir   # None: don't copy the cover images
    if target:
        try:
            copy_covers(v1_dir, target)
        except OSError as e:
            extra.append(f"couldn't copy the cover images: {e}")
    if rename:
        extra += _rename_sheets(v1)
    if extra:
        report["notes"] += extra
    if extra and record:
        with _write(c, False):
            c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('migration_report', ?)", (db.jdump(report),))
    return report


def wake_resolver():
    if importlib.util.find_spec("animus.resolver") is None:
        return
    try:
        mod = importlib.import_module("animus.resolver")
        if hasattr(mod, "wake"):
            mod.wake()
    except Exception:
        traceback.print_exc()


def retrying_first_start(v1_dir):
    """Whether bringing in this folder is "Try again" after the automatic migration of it failed."""
    rep = db.meta("migration_report")
    return isinstance(rep, dict) and rep.get("ok") is False and same_folder(rep.get("from"), v1_dir)


def find_v1(app_root, data_dir):
    """The 1.x data folder to migrate on this start, or None (the library has shows, or a migration already ran)."""
    c = db.conn()
    if c.execute("SELECT 1 FROM shows LIMIT 1").fetchone() or db.meta("migrated_from"):
        return None
    return paths.legacy_dir(app_root, data_dir)


def maybe_migrate():
    """Called by app.main before the port opens: migrate a 1.x list found next to the app or in the data folder."""
    v1 = find_v1(paths.APP_ROOT, paths.DATA_DIR)
    if v1 is None:
        return None
    print(f"Moving your 1.x list from {v1} …", flush=True)
    report = migrate(v1)
    if report["ok"]:
        print(f"Done: {report['shows']} shows, {report['manga']} manga, {report['events']} history events.", flush=True)
        wake_resolver()
    else:
        print(f"Your list wasn't changed: {report['error']}", flush=True)
    return report


def folder_for(path):
    """A 1.x data folder from what the user points at: the data folder itself or the app folder holding data/."""
    path = os.path.abspath(os.path.expanduser(path or ""))
    for d in (path, os.path.join(path, "data")):
        if sheet_path(d, "anime"):
            return d
    return None


def cli(argv):
    """python3 server.py --migrate-dry-run [--from DIR]: print what a migration would create, change nothing."""
    src = None
    for i, a in enumerate(argv):
        if a == "--from" and i + 1 < len(argv):
            src = argv[i + 1]
        elif a.startswith("--from="):
            src = a[len("--from="):]
    if src:
        v1 = folder_for(src)
    else:
        data = paths.data_dir(argv, os.environ, paths.APP_ROOT)
        v1 = paths.legacy_dir(paths.APP_ROOT, data)
    if not v1:
        print("No 1.x list found (looked for Anime Watch List.xlsx).")
        return 1
    c = memory_db()
    try:
        report = migrate(v1, conn=c, dry_run=True)
    finally:
        c.close()
    print(format_report(report))
    return 0 if report["ok"] else 1


def format_report(r):
    lines = [f"From: {r['from']}"]
    if not r["ok"]:
        lines.append(f"Would fail: {r['error']}")
    lines.append(f"Anime: {r['shows']} shows from {r['rows']} rows · Manga: {r['manga']} · Entries: {r['entries']} "
                 f"({r['unmatched']} not matched yet) · History events: {r['events']} · Friends: {r['friends']}")
    for s in r.get("plan") or []:
        ents = s["entries"]
        watched = sum(e[4] for e in ents)
        extra = f" (also: {', '.join(s['aliases'])})" if s["aliases"] else ""
        state = f", {s['override']}" if s["override"] else ""
        lines.append(f"  [{s['type']}] {s['title']}{extra}: {len(ents)} entries, {watched} watched{state}")
    for n in r["notes"]:
        lines.append(f"Note: {n}")
    return "\n".join(lines)
