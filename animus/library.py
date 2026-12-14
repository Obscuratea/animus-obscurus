"""Shows, entries and events: every change to the list, the status rules, undo and coalescing.
Every function that changes the list returns a Change: {"shows": [Show], "removed": [id], "media": {id: Media}, "event"}."""
from __future__ import annotations

import importlib
import importlib.util
import re
import time

from . import anilist, db
from .chain import SEASON_FORMATS
from .db import jdump, jget
from .http import ApiError
from .matching import MATCH_V, same_series
from .media import get_media, media_json, upsert_node

TYPES = ("anime", "manga")
OVERRIDES = (None, "hold", "dropped", "finished")
COALESCE = 60   # progress (or the same edit) on one show within this many seconds is one event
MAX_COUNT = 100000
KIND_OF_FORMAT = {"TV": "season", "TV_SHORT": "season", "MOVIE": "movie", "OVA": "ova", "SPECIAL": "special",
                  "MUSIC": "special", "ONA": "ona"}
KIND_WORDS = {"movie": "Movie", "ova": "OVA", "special": "Special", "ona": "ONA", "other": "Extra"}
SHOW_FIELDS = {"title": "title", "aliases": "aliases", "pinned": "pinned", "rec": "rec", "rating": "rating", "notes": "notes",
               "with": "with_who", "override": "override", "cover_url": "cover_url"}
ENTRY_FIELDS = ("counted", "link", "rating", "notes")
OVERRIDE_WORDS = {None: "status automatic", "hold": "on hold", "dropped": "dropped", "finished": "finished"}
ANIME_NODE_QUERY = "query($id:Int){Media(id:$id){" + anilist.SEASON_FIELDS + "}}"
MANGA_NODE_QUERY = "query($id:Int){Media(id:$id,type:MANGA){" + anilist.MANGA_FIELDS + "}}"
ANIME_SEARCH_ONE = "query($s:String){Media(search:$s,type:ANIME){" + anilist.CAND_FIELDS + "}}"
MANGA_SEARCH_ONE = "query($s:String){Media(search:$s,type:MANGA){" + anilist.MANGA_FIELDS + "}}"
MANGA_CANDS = "query($s:String){Page(perPage:8){media(search:$s,type:MANGA,sort:SEARCH_MATCH){" + anilist.MANGA_FIELDS + "}}}"


def now():
    return int(time.time())


# ---- Status rules (design.md), shared with the page. Work on DB rows or on the JSON shapes alike.

def _get(obj, key, default=None):
    if obj is None:
        return default
    try:
        v = obj[key]
    except (KeyError, IndexError):
        return default
    return default if v is None else v


def _media_of(media_by_id, e):
    mid = _get(e, "media_id")
    if mid is None:
        return None
    m = media_by_id.get(mid)
    return m if m is not None else media_by_id.get(str(mid))


def released(e, media_by_id, show_type):
    """Episodes out so far (anime), or chapters of a finished manga; None when unknown or unmatched."""
    m = _media_of(media_by_id, e)
    if m is None:
        return None
    if show_type == "manga" or _get(m, "type") == "MANGA":
        return _get(m, "chapters") if _get(m, "status") == "FINISHED" else None
    return _get(m, "released")


def _airing(m):
    return m is not None and (_get(m, "next") is not None or _get(m, "next_ep") is not None)


def show_status(show_row, entry_rows, media_by_id):
    """watching | caught | plan | upcoming | hold | finished | dropped (design.md "Status rules")."""
    override = _get(show_row, "override")
    if override:
        return override
    stype = _get(show_row, "type", "anime")
    counted = sorted((e for e in entry_rows if _get(e, "counted")), key=lambda e: _get(e, "position", 0))
    if not counted:
        return "plan"
    rel = [released(e, media_by_id, stype) for e in counted]
    watched = [_get(e, "watched", 0) for e in counted]
    if not any(w > 0 for w in watched):
        ms = [_media_of(media_by_id, e) for e in counted]
        if all(m is not None and _get(m, "status") == "NOT_YET_RELEASED" for m in ms):
            return "upcoming"
        return "plan"
    # Only seasons you've started count: a new season that's out, airing or announced doesn't make it "watching".
    started = [(e, r, w) for e, r, w in zip(counted, rel, watched) if w > 0]
    if any(r is None or w < r for e, r, w in started):
        return "watching"
    if any(_airing(_media_of(media_by_id, e)) for e, r, w in started):
        return "caught"
    return "finished"


# ---- JSON

def entry_json(e):
    return {"id": e["id"], "media_id": e["media_id"], "kind": e["kind"], "season": e["season"], "part": e["part"],
            "position": e["position"], "counted": bool(e["counted"]), "on_list": bool(e["on_list"]),
            "user_placed": bool(e["user_placed"]), "watched": e["watched"], "link": e["link"], "rating": e["rating"],
            "notes": e["notes"], "query": e["query"],
            "match": {"conf": e["match_conf"], "manual": bool(e["match_manual"]), "ok": bool(e["match_ok"]),
                      "search": e["match_search"], "at": e["match_at"]}}


def show_json(row, entries, media_rows):
    return {"id": row["id"], "type": row["type"], "title": row["title"], "aliases": jget(row["aliases"], []),
            "root": row["root_media"], "pinned": bool(row["pinned"]), "rec": bool(row["rec"]), "rating": row["rating"],
            "notes": row["notes"], "with": row["with_who"], "override": row["override"], "cover_url": row["cover_url"],
            "added_at": row["added_at"], "updated_at": row["updated_at"],
            "status": show_status(row, entries, media_rows),
            "entries": [entry_json(e) for e in entries]}


def _entries(c, show_id):
    return c.execute("SELECT * FROM entries WHERE show_id = ? ORDER BY position, id", (show_id,)).fetchall()


def _shows_json(c, rows):
    """[Show] and {id: Media} for these show rows."""
    ents = {r["id"]: [] for r in rows}
    ids = list(ents)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for e in c.execute(f"SELECT * FROM entries WHERE show_id IN ({','.join('?' * len(chunk))}) ORDER BY position, id", chunk):
            ents[e["show_id"]].append(e)
    media = get_media(c, [e["media_id"] for es in ents.values() for e in es])
    return [show_json(r, ents[r["id"]], media) for r in rows], {i: media_json(m) for i, m in media.items()}


def _latest_undoable(c):
    return c.execute("SELECT * FROM events WHERE source = 'app' AND undone = 0 AND before IS NOT NULL "
                     "ORDER BY id DESC LIMIT 1").fetchone()


def event_json(row, latest_id=None):
    return {"id": row["id"], "t": row["t"], "show_id": row["show_id"], "show_type": row["show_type"],
            "show_title": row["show_title"], "entry_id": row["entry_id"], "media_id": row["media_id"], "kind": row["kind"],
            "label": row["label"], "delta": row["delta"], "source": row["source"], "undone": bool(row["undone"]),
            "undoable": bool(latest_id is not None and row["id"] == latest_id and row["source"] == "app"
                             and not row["undone"] and row["before"] is not None)}


def _change(c, show_ids, removed=(), event_id=None):
    rows = []
    for sid in dict.fromkeys(show_ids):
        row = c.execute("SELECT * FROM shows WHERE id = ?", (sid,)).fetchone()
        if row is not None:
            rows.append(row)
    shows, media = _shows_json(c, rows)
    ev = None
    if event_id is not None:
        latest = _latest_undoable(c)
        ev = event_json(c.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone(), latest and latest["id"])
    return {"shows": shows, "removed": list(dict.fromkeys(removed)), "media": media, "event": ev}


# ---- Reading

def list_shows(type):
    if type not in TYPES:
        raise ApiError(400, "Type must be anime or manga.")
    c = db.conn()
    rows = c.execute("SELECT * FROM shows WHERE type = ? ORDER BY id", (type,)).fetchall()
    shows, media = _shows_json(c, rows)
    return {"shows": shows, "media": media}


def all_ids():
    """Every anime media id on the list, plus everything their seasons link to (for "On your list" in Discover).
    Manga ids are left out: anime and manga ids are separate id spaces."""
    c = db.conn()
    ids = [r[0] for r in c.execute("SELECT DISTINCT e.media_id FROM entries e JOIN shows s ON s.id = e.show_id "
                                   "WHERE e.media_id IS NOT NULL AND s.type = 'anime'")]
    out = dict.fromkeys(ids)
    for r in c.execute("SELECT m.relations FROM media m WHERE m.id IN "
                       "(SELECT e.media_id FROM entries e JOIN shows s ON s.id = e.show_id "
                       "WHERE e.kind = 'season' AND e.media_id IS NOT NULL AND s.type = 'anime')"):
        for rel in jget(r[0], []):
            if rel.get("format") not in ("MANGA", "NOVEL", "ONE_SHOT"):   # manga-side relations are another id space
                out.setdefault(rel["id"])
    return list(out)


def list_events(since=0, type=None):
    c = db.conn()
    q, args = "SELECT * FROM events WHERE t >= ?", [int(since or 0)]
    if type:
        q += " AND show_type = ?"
        args.append(type)
    latest = _latest_undoable(c)
    return [event_json(r, latest and latest["id"]) for r in c.execute(q + " ORDER BY t, id", args)]


def get_media_json(media_id):
    row = get_media(db.conn(), [media_id]).get(media_id)
    return media_json(row) if row is not None else None


# ---- Snapshots for undo

def _row(c, table, id):
    r = c.execute(f"SELECT * FROM {table} WHERE id = ?", (id,)).fetchone()
    return dict(r) if r is not None else None


class _Snap:
    """Rows of the shows a change touches (and all their entries) before it, so it can be undone."""

    def __init__(self, c):
        self.c, self.shows, self.entries = c, {}, {}

    def watch(self, show_id):
        if show_id in self.shows:
            return
        self.shows[show_id] = _row(self.c, "shows", show_id)
        for r in self.c.execute("SELECT * FROM entries WHERE show_id = ?", (show_id,)):
            self.entries.setdefault(r["id"], dict(r))

    def new_show(self, show_id):
        self.shows.setdefault(show_id, None)

    def take(self):
        """(before, after) as stored in events."""
        after_e = {i: _row(self.c, "entries", i) for i in self.entries}
        for sid in self.shows:
            for r in self.c.execute("SELECT * FROM entries WHERE show_id = ?", (sid,)):
                after_e[r["id"]] = dict(r)
                self.entries.setdefault(r["id"], None)
        after = {"shows": {str(i): _row(self.c, "shows", i) for i in self.shows}, "entries": {str(i): r for i, r in after_e.items()}}
        before = {"shows": {str(i): r for i, r in self.shows.items()}, "entries": {str(i): r for i, r in self.entries.items()}}
        return before, after


def _put(c, table, row):
    cols = [k for k in row if k != "id"]
    if c.execute(f"SELECT 1 FROM {table} WHERE id = ?", (row["id"],)).fetchone():
        c.execute(f"UPDATE {table} SET {', '.join(k + ' = ?' for k in cols)} WHERE id = ?", [row[k] for k in cols] + [row["id"]])
    else:
        c.execute(f"INSERT INTO {table}(id, {', '.join(cols)}) VALUES(?{', ?' * len(cols)})", [row["id"]] + [row[k] for k in cols])


def _restore(c, snap):
    shows = {int(k): v for k, v in (snap.get("shows") or {}).items()}
    entries = {int(k): v for k, v in (snap.get("entries") or {}).items()}
    for eid, row in entries.items():
        if row is None:
            c.execute("DELETE FROM entries WHERE id = ?", (eid,))
    for row in shows.values():
        if row is not None:
            _put(c, "shows", row)
    for eid, row in entries.items():
        if row is not None:
            if row["media_id"] is not None:   # an entry added since (the resolver) would clash with the one coming back
                c.execute("DELETE FROM entries WHERE show_id = ? AND media_id = ? AND id != ?", (row["show_id"], row["media_id"], eid))
            _put(c, "entries", row)
    rescued = []
    for sid, row in shows.items():
        if row is None:
            new = _rescue(c, sid, entries)
            if new is not None:
                rescued.append(new)
            _delete_show(c, sid)
    return rescued


def has_user_data(e):
    """Whether an entry holds something of the user's (on the list, placed by hand, progress, notes, link, rating)."""
    return bool(e["on_list"] or e["user_placed"] or e["watched"] or e["notes"] or e["link"] or e["rating"] is not None)


def _rescue(c, show_id, snap_entries):
    """Before undo deletes a show the change created, entries that came into it later (the resolver gathered another
    show into it) move to a show of their own, with their progress, links and notes. Returns that show's id or None."""
    others = [e for e in _entries(c, show_id) if e["id"] not in snap_entries]
    kept = [e for e in others if has_user_data(e)]
    if not kept:
        return None
    first = next((e for e in kept if e["on_list"]), kept[0])
    show = c.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone()
    m = get_media(c, [first["media_id"]]).get(first["media_id"])
    title = media_title(m) or first["query"] or show["title"]
    cols = {k: show[k] for k in show.keys() if k not in ("id", "title", "chain_at")}
    cols.update(title=title, root_media=first["media_id"], updated_at=now())
    new = c.execute(f"INSERT INTO shows({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", list(cols.values())).lastrowid
    for e in others:
        c.execute("UPDATE entries SET show_id = ? WHERE id = ?", (new, e["id"]))
    _renumber(c, new)
    return new


# ---- Events

EVENT_COLS = ("t", "show_id", "show_type", "show_title", "entry_id", "media_id", "kind", "label", "delta", "before", "after",
              "source", "undone")


def record_event(c, **fields):
    """Add an event row (migrate and imports use this too). `before`/`after` may be dicts."""
    bad = set(fields) - set(EVENT_COLS)
    if bad:
        raise ValueError(f"unknown event fields: {sorted(bad)}")
    fields.setdefault("t", now())
    fields.setdefault("source", "app")
    for k in ("before", "after"):
        if isinstance(fields.get(k), dict):
            fields[k] = jdump(fields[k])
    cols = list(fields)
    return c.execute(f"INSERT INTO events({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                     [fields[k] for k in cols]).lastrowid


def _event(c, snap, show, kind, label, entry_id=None, media_id=None, delta=0, coalesce=False):
    """Record (or, for a repeat of the same edit within COALESCE seconds, extend) the event for a change."""
    before, after = snap.take()
    if coalesce:
        last = c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()
        if (last is not None and last["kind"] == kind and last["show_id"] == show["id"] and last["source"] == "app"
                and not last["undone"] and last["before"] is not None and now() - last["t"] <= COALESCE
                and (kind == "progress" or (last["entry_id"] == entry_id and last["label"] == label))):
            old = jget(last["before"], {})
            for part in ("shows", "entries"):
                for k, v in before[part].items():
                    old.setdefault(part, {}).setdefault(k, v)
            if kind == "progress":
                label, delta = _progress_label(c, show, old, after)
            c.execute("UPDATE events SET t = ?, label = ?, delta = ?, before = ?, after = ? WHERE id = ?",
                      (now(), label, delta, jdump(old), jdump(after), last["id"]))
            return last["id"]
    return record_event(c, show_id=show["id"], show_type=show["type"], show_title=show["title"], entry_id=entry_id,
                        media_id=media_id, kind=kind, label=label, delta=delta, before=before, after=after)


def _counted_total(entries):
    return sum(e["watched"] for e in entries if e["counted"])


def _pos_text(c, show_type, entries, media):
    """Where the user is in a show, for event labels: "S2 E5", "E33", "Ch 12", "Movie"."""
    counted = sorted((e for e in entries if e["counted"]), key=lambda e: e["position"])
    if show_type == "manga":
        e = next((e for e in reversed(counted) if e["watched"] > 0), counted[0] if counted else None)
        return f"Ch {e['watched'] if e else 0}"
    started = [e for e in counted if e["watched"] > 0]
    if not started:
        return "not started"
    e = started[-1]
    if e["kind"] != "season":
        word = KIND_WORDS.get(e["kind"], "Extra")
        return word if e["kind"] == "movie" else f"{word} E{e['watched']}"
    parts = [p for p in counted if p["kind"] == "season" and p["season"] == e["season"]]
    ep = 0
    for p in parts:
        if p["id"] == e["id"]:
            break
        r = released(p, media, "anime")
        ep += r if r is not None else p["watched"]
    ep += e["watched"]
    seasons = {p["season"] for p in counted if p["kind"] == "season"}
    return f"S{e['season']} E{ep}" if len(seasons) > 1 else f"E{ep}"


def _progress_label(c, show, before, after):
    """("Title · E3 → E7", delta) from two snapshots of a show."""
    sid = str(show["id"])
    b = [e for e in before["entries"].values() if e and e["show_id"] == show["id"]]
    a = [e for e in after["entries"].values() if e and e["show_id"] == show["id"]]
    media = get_media(c, [e["media_id"] for e in a + b])
    title = (after["shows"].get(sid) or show)["title"]
    return (f"{title} · {_pos_text(c, show['type'], b, media)} → {_pos_text(c, show['type'], a, media)}",
            _counted_total(a) - _counted_total(b))


# ---- Helpers

def _show(c, show_id):
    row = c.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone()
    if row is None:
        raise ApiError(404, "That show isn't on your list.")
    return row


def _entry(c, entry_id):
    row = c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        raise ApiError(404, "That entry isn't on your list.")
    return row


def _int(v, what):
    if isinstance(v, bool) or not isinstance(v, int):
        raise ApiError(400, f"{what} must be a whole number.")
    return v


def _bool(v, what):
    if isinstance(v, bool) or v in (0, 1):
        return int(bool(v))
    raise ApiError(400, f"{what} must be true or false.")


def _rating(v):
    if v is None:
        return None
    v = _int(v, "The rating")
    if not 1 <= v <= 10:
        raise ApiError(400, "The rating must be 1 to 10.")
    return v


def _text(v, what):
    if not isinstance(v, str):
        raise ApiError(400, f"{what} must be text.")
    return v


def _optional(name):
    full = f"{__package__}.{name}"
    if importlib.util.find_spec(full) is None:
        return None
    return importlib.import_module(full)


def wake_resolver():
    from . import resolver
    resolver.wake()


def wake_friends():
    """The relay pushes recommendations again after the list changes (1.x woke it after every save)."""
    friends = _optional("friends")
    if friends is not None and hasattr(friends, "wake"):
        try:
            friends.wake()
        except Exception as e:
            print("friends wake failed:", e)


def media_title(m):
    if m is None:
        return None
    return m["title_en"] or m["title_ro"] or m["title_jp"]


def kind_of(show_type, m):
    """An entry's kind from its media's format. An ONA that continues a TV series (prequel/sequel of the same series)
    is a season; other ONAs are extras."""
    if show_type == "manga":
        return "manga"
    if m is None or not m["format"]:
        return "season"
    kind = KIND_OF_FORMAT.get(m["format"], "other")
    if kind == "ona":
        mine = {"english": m["title_en"], "romaji": m["title_ro"]}
        for r in jget(m["relations"], []):
            if r.get("rel") in ("PREQUEL", "SEQUEL") and r.get("format") in SEASON_FORMATS \
                    and same_series(mine, {"english": r.get("en"), "romaji": r.get("ro")}):
                return "season"
    return kind


def _renumber(c, show_id, chain_ids=None):
    """Positions 0..n: chain parts in chain order first (when given), then season entries by season and part, then the rest."""
    order = {m: i for i, m in enumerate(chain_ids or [])}
    rows = _entries(c, show_id)

    def key(e):
        if e["media_id"] in order:
            return (0, order[e["media_id"]], 0, 0)
        if chain_ids is None and e["kind"] == "season":
            return (1, e["season"] or 0, e["part"] or 0, e["position"])
        return (2, 0, 0, e["position"])
    for i, e in enumerate(sorted(rows, key=key)):
        if e["position"] != i:
            c.execute("UPDATE entries SET position = ? WHERE id = ?", (i, e["id"]))


def _touch(c, show_id):
    c.execute("UPDATE shows SET updated_at = ? WHERE id = ?", (now(), show_id))


def _new_show(c, type, title, root=None, aliases=None):
    t = now()
    return c.execute("INSERT INTO shows(type, title, aliases, root_media, added_at, updated_at) VALUES(?,?,?,?,?,?)",
                     (type, title, jdump(aliases or []), root, t, t)).lastrowid


LOOKUP_WAIT = 6   # seconds an add or a pick waits for AniList before going on without its data


def ensure_media(media_id, show_type):
    """Make sure a media row exists for an id the page picked (asks AniList once, briefly; best effort, the resolver
    fills it in later)."""
    c = db.conn()
    if c.execute("SELECT 1 FROM media WHERE id = ?", (media_id,)).fetchone():
        return
    try:
        q = MANGA_NODE_QUERY if show_type == "manga" else ANIME_NODE_QUERY
        node = anilist.gql(q, {"id": media_id}, timeout=LOOKUP_WAIT, max_wait=LOOKUP_WAIT)
    except Exception as e:
        print("media lookup failed:", media_id, e)
        return
    if node:
        with db.tx() as c:
            upsert_node(c, node, "MANGA" if show_type == "manga" else "ANIME")


def _show_entry_with(c, show_id, media_id, but=None):
    if media_id is None:
        return None
    return c.execute("SELECT * FROM entries WHERE show_id = ? AND media_id = ? AND id IS NOT ?",
                     (show_id, media_id, but)).fetchone()


# ---- Changes

def create_show(type, media_id=None, title=None):
    if type not in TYPES:
        raise ApiError(400, "Type must be anime or manga.")
    if media_id is not None:
        media_id = _int(media_id, "The AniList id")
    if title is not None:
        title = _text(title, "The title").strip()
    if media_id is None and not title:
        raise ApiError(400, "Give a title or an AniList id.")
    if media_id is not None:
        ensure_media(media_id, type)
    with db.tx() as c:
        snap = _Snap(c)
        if media_id is not None:
            have = c.execute("SELECT e.* FROM entries e JOIN shows s ON s.id = e.show_id WHERE e.media_id = ? AND s.type = ? "
                             "ORDER BY e.on_list DESC", (media_id, type)).fetchall()
            if any(e["on_list"] for e in have):
                raise ApiError(409, "That's already on your list.")
            if have:   # linked from AniList on a show already: put it on the list there
                e = have[0]
                snap.watch(e["show_id"])
                c.execute("UPDATE entries SET on_list = 1, counted = 1 WHERE id = ?", (e["id"],))
                _touch(c, e["show_id"])
                show = _show(c, e["show_id"])
                m = get_media(c, [media_id]).get(media_id)
                ev = _event(c, snap, show, "add", f"Added {media_title(m) or show['title']}", e["id"], media_id)
                out = _change(c, [show["id"]], event_id=ev)
                created = None
            else:
                created = True
        else:
            created = True
        if created:
            m = get_media(c, [media_id]).get(media_id) if media_id is not None else None
            title = title or media_title(m) or f"AniList {media_id}"
            kind = kind_of(type, m)
            sid = _new_show(c, type, title, media_id)
            snap.new_show(sid)
            t = now()
            eid = c.execute(
                "INSERT INTO entries(show_id, media_id, query, kind, season, part, position, match_conf, match_manual, "
                "match_v, match_at) VALUES(?,?,?,?,?,?,0,?,?,?,?)",
                (sid, media_id, title, kind, 1 if kind == "season" else None, 1 if kind == "season" else None,
                 1.0 if media_id is not None else None, 1 if media_id is not None else 0,
                 MATCH_V if media_id is not None else None, t if media_id is not None else None)).lastrowid
            show = _show(c, sid)
            ev = _event(c, snap, show, "add", f"Added {title}", eid, media_id)
            out = _change(c, [sid], event_id=ev)
    wake_resolver()
    wake_friends()
    return out


def update_show(show_id, fields):
    if not isinstance(fields, dict) or not fields:
        raise ApiError(400, "Nothing to change.")
    bad = set(fields) - set(SHOW_FIELDS)
    if bad:
        raise ApiError(400, f"Can't change {', '.join(sorted(bad))}.")
    vals = {}
    for k, v in fields.items():
        if k == "title":
            v = _text(v, "The title").strip()
            if not v:
                raise ApiError(400, "The title can't be empty.")
        elif k == "aliases":
            if not isinstance(v, list) or not all(isinstance(a, str) for a in v):
                raise ApiError(400, "Other names must be a list of text.")
            v = jdump([a.strip() for a in v if a.strip()])
        elif k in ("pinned", "rec"):
            v = _bool(v, k)
        elif k == "rating":
            v = _rating(v)
        elif k in ("notes", "with"):
            v = _text(v, k)
        elif k == "override":
            if v not in OVERRIDES:
                raise ApiError(400, "The status must be hold, dropped, finished or automatic.")
        elif k == "cover_url":
            v = (_text(v, "The cover") if v is not None else "").strip() or None
        vals[SHOW_FIELDS[k]] = v
    with db.tx() as c:
        show = _show(c, show_id)
        changed = {k: v for k, v in vals.items() if show[k] != v}
        if not changed:
            return _change(c, [show_id])
        snap = _Snap(c)
        snap.watch(show_id)
        c.execute(f"UPDATE shows SET {', '.join(k + ' = ?' for k in changed)}, updated_at = ? WHERE id = ?",
                  list(changed.values()) + [now(), show_id])
        show2 = _show(c, show_id)
        if "override" in changed:
            kind, label = "status", f"{show2['title']} · {OVERRIDE_WORDS[changed['override']]}"
        else:
            kind, label = "meta", f"{show2['title']} · {_words(changed)}"
        ev = _event(c, snap, show2, kind, label, coalesce=kind == "meta")
        out = _change(c, [show_id], event_id=ev)
    wake_friends()
    return out


def _words(changed):
    out = []
    for k, v in changed.items():
        if k == "pinned":
            out.append("pinned" if v else "unpinned")
        elif k == "rec":
            out.append("recommended" if v else "not recommended")
        elif k == "rating":
            out.append(f"rated {v}/10" if v else "no rating")
        else:
            out.append({"title": "renamed", "aliases": "other names", "notes": "notes", "with_who": "watching with",
                        "cover_url": "cover", "link": "link", "counted": "counted" if v else "not counted"}.get(k, k))
    return ", ".join(out)


def remove_show(show_id):
    with db.tx() as c:
        show = _show(c, show_id)
        snap = _Snap(c)
        snap.watch(show_id)
        _delete_show(c, show_id)
        ev = _event(c, snap, show, "remove", f"Removed {show['title']}")
        out = _change(c, [], [show_id], ev)
    wake_friends()
    return out


def set_progress(show_id, sets):
    if not isinstance(sets, list) or not sets:
        raise ApiError(400, "Nothing to change.")
    want = {}
    for s in sets:
        if not isinstance(s, dict):
            raise ApiError(400, "bad request")
        w = _int(s.get("watched"), "Watched")
        if w < 0:
            raise ApiError(400, "Watched can't be below 0.")
        if w > MAX_COUNT:
            raise ApiError(400, f"Watched can't be over {MAX_COUNT}.")
        want[_int(s.get("entry_id"), "The entry id")] = w
    with db.tx() as c:
        show = _show(c, show_id)
        ents = {e["id"]: e for e in _entries(c, show_id)}
        if set(want) - set(ents):
            raise ApiError(404, "That entry isn't in this show.")
        todo = {i: w for i, w in want.items() if ents[i]["watched"] != w}
        if not todo:
            return _change(c, [show_id])
        media = get_media(c, [e["media_id"] for e in ents.values()])
        old_status = show_status(show, ents.values(), media)
        snap = _Snap(c)
        snap.watch(show_id)
        for i, w in todo.items():
            c.execute("UPDATE entries SET watched = ? WHERE id = ?", (w, i))
        _touch(c, show_id)
        new = _entries(c, show_id)
        new_status = show_status(show, new, media)
        if new_status == "finished" and old_status != "finished":
            kind = "finished"
        elif old_status in ("plan", "upcoming") and new_status not in ("plan", "upcoming"):
            kind = "started"
        else:
            kind = "progress"
        first = next(iter(todo))
        before, after = {"entries": {str(k): dict(v) for k, v in ents.items()}}, {"entries": {str(e["id"]): dict(e) for e in new}}
        before["shows"] = after["shows"] = {}
        label, delta = _progress_label(c, show, before, after)
        ev = _event(c, snap, show, kind, label, first, ents[first]["media_id"], delta, coalesce=kind == "progress")
        return _change(c, [show_id], event_id=ev)


def update_entry(entry_id, fields):
    if not isinstance(fields, dict) or not fields:
        raise ApiError(400, "Nothing to change.")
    bad = set(fields) - set(ENTRY_FIELDS)
    if bad:
        raise ApiError(400, f"Can't change {', '.join(sorted(bad))}.")
    vals = {}
    for k, v in fields.items():
        if k == "counted":
            vals[k] = _bool(v, "Counted")
        elif k == "rating":
            vals[k] = _rating(v)
        else:
            vals[k] = _text(v, k)
    with db.tx() as c:
        e = _entry(c, entry_id)
        changed = {k: v for k, v in vals.items() if e[k] != v}
        if not changed:
            return _change(c, [e["show_id"]])
        snap = _Snap(c)
        snap.watch(e["show_id"])
        c.execute(f"UPDATE entries SET {', '.join(k + ' = ?' for k in changed)} WHERE id = ?", list(changed.values()) + [entry_id])
        _touch(c, e["show_id"])
        show = _show(c, e["show_id"])
        m = get_media(c, [e["media_id"]]).get(e["media_id"])
        label = f"{show['title']} · {media_title(m) or e['query'] or 'entry'}: {_words(changed)}"
        ev = _event(c, snap, show, "meta", label, entry_id, e["media_id"], coalesce=True)
        return _change(c, [e["show_id"]], event_id=ev)


def _emptied(c, show_id):
    """A show with nothing the user put on the list is removed (its AniList-linked extras go with it)."""
    if c.execute("SELECT 1 FROM entries WHERE show_id = ? AND on_list = 1", (show_id,)).fetchone():
        return False
    _delete_show(c, show_id)
    return True


def move_entry(entry_id, to):
    if to != "new":
        to = _int(to, "Where to move it")
    with db.tx() as c:
        e = _entry(c, entry_id)
        src = _show(c, e["show_id"])
        snap = _Snap(c)
        snap.watch(src["id"])
        m = get_media(c, [e["media_id"]]).get(e["media_id"])
        name = media_title(m) or e["query"] or src["title"]
        if to == "new":
            target = _new_show(c, src["type"], name, e["media_id"])
            snap.new_show(target)
            where = "its own card"
        else:
            dest = _show(c, to)
            if dest["id"] == src["id"]:
                raise ApiError(400, "It's already in that show.")
            if dest["type"] != src["type"]:
                raise ApiError(400, "Anime and manga can't share a show.")
            snap.watch(dest["id"])
            dup = _show_entry_with(c, dest["id"], e["media_id"])
            if dup is not None:
                if dup["on_list"] or dup["watched"]:
                    raise ApiError(409, "That show already has this one.")
                c.execute("DELETE FROM entries WHERE id = ?", (dup["id"],))
            target, where = dest["id"], dest["title"]
        c.execute("UPDATE entries SET show_id = ?, user_placed = 1, on_list = 1, position = ? WHERE id = ?",
                  (target, MAX_COUNT, entry_id))
        _renumber(c, target)
        c.execute("UPDATE shows SET chain_at = NULL, updated_at = ? WHERE id IN (?, ?)", (now(), target, src["id"]))
        if not c.execute("SELECT 1 FROM entries WHERE show_id = ? AND on_list = 1", (src["id"],)).fetchone():
            _carry(c, _show(c, target), src, entry_id)   # the old show goes: its rating, notes, people and pin come along
        removed = [src["id"]] if _emptied(c, src["id"]) else []
        if not removed:
            _renumber(c, src["id"])
        ev = _event(c, snap, src, "move", f"{src['title']} · moved {name} to {where}", entry_id, e["media_id"])
        out = _change(c, [src["id"], target], removed, ev)
    wake_resolver()
    wake_friends()
    return out


def _join(a, b):
    a, b = (a or "").strip(), (b or "").strip()
    return a if not b or b == a else b if not a else f"{a} · {b}"


def _delete_show(c, show_id):
    """Every show deletion goes here: ids are used again, so what is kept about a show by id goes with it."""
    c.execute("DELETE FROM meta WHERE key = ?", (v1_progress_key(show_id),))
    c.execute("DELETE FROM shows WHERE id = ?", (show_id,))


def _join_names(a, b):
    """"Ann, Sam" + "sam, Bob" -> "Ann, Sam, Bob" (names compared without case)."""
    out = []
    for w in f"{a or ''},{b or ''}".split(","):
        w = w.strip()
        if w and w.lower() not in [x.lower() for x in out]:
            out.append(w)
    return ", ".join(out)


def _add_line(text, line):
    text, line = (text or "").strip(), (line or "").strip()
    if not line or line in text.split("\n"):
        return text
    return f"{text}\n{line}".strip()


def _carry(c, into, frm, entry_id):
    """Show `frm` goes away and its entries are now in show `into` (gathered, merged, or its last entry moved): `into`
    keeps its own rating, notes and cover; where frm's differ they go on `entry_id` (frm's first entry on the list),
    as the migration does with a second row's. Watching-with names are joined; pinned, recommended and an override
    carry over; frm's names become other names of into."""
    e = c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone() if entry_id is not None else None
    e_rating, e_notes = (e["rating"], e["notes"]) if e is not None else (None, "")
    extra = []
    rating = into["rating"]
    if frm["rating"] is not None and frm["rating"] != rating:
        if rating is None:
            rating = frm["rating"]
        elif e is not None and e_rating is None:
            e_rating = frm["rating"]
        elif e is None or e_rating != frm["rating"]:
            extra.append(f"Rating from {frm['title']}: {frm['rating']}")
    notes, fn = into["notes"] or "", (frm["notes"] or "").strip()
    if fn and fn != notes.strip():
        if not notes.strip():
            notes = frm["notes"]
        else:
            extra.insert(0, fn)
    cover = into["cover_url"]
    if frm["cover_url"] and frm["cover_url"] != cover:
        if not cover:
            cover = frm["cover_url"]
        else:
            extra.append(f"Cover from {frm['title']}: {frm['cover_url']}")
    for line in extra:
        if e is not None:
            e_notes = _add_line(e_notes, line)
        else:
            notes = _add_line(notes, line)
    if e is not None and (e_rating, e_notes) != (e["rating"], e["notes"]):
        c.execute("UPDATE entries SET rating = ?, notes = ? WHERE id = ?", (e_rating, e_notes, e["id"]))
    aliases = [a for a in dict.fromkeys(jget(into["aliases"], []) + [frm["title"]] + jget(frm["aliases"], []))
               if a != into["title"]]
    c.execute("UPDATE shows SET aliases = ?, pinned = ?, rec = ?, rating = ?, notes = ?, with_who = ?, override = ?, "
              "cover_url = ?, added_at = ?, updated_at = ?, chain_at = NULL WHERE id = ?",
              (jdump(aliases), max(into["pinned"], frm["pinned"]), max(into["rec"], frm["rec"]), rating, notes,
               _join_names(into["with_who"], frm["with_who"]), into["override"] or frm["override"], cover,
               min(into["added_at"], frm["added_at"]), now(), into["id"]))


def absorb(c, into, frm, by_user):
    """Move every entry of show `frm` into show `into` and delete `frm`. The show's fields follow _carry."""
    into, frm = _show(c, into), _show(c, frm)
    ents = _entries(c, frm["id"])
    first = next((e for e in ents if e["on_list"]), ents[0] if ents else None)
    landed = None
    for e in ents:
        d = _show_entry_with(c, into["id"], e["media_id"])
        if d is not None:
            c.execute("UPDATE entries SET watched = ?, on_list = ?, counted = ?, link = ?, notes = ?, rating = ? WHERE id = ?",
                      (max(d["watched"], e["watched"]), max(d["on_list"], e["on_list"]), max(d["counted"], e["counted"]),
                       d["link"] or e["link"], _join(d["notes"], e["notes"]),
                       d["rating"] if d["rating"] is not None else e["rating"], d["id"]))
            if d["rating"] is not None and e["rating"] is not None and d["rating"] != e["rating"]:
                c.execute("UPDATE entries SET notes = ? WHERE id = ?",
                          (_add_line(_join(d["notes"], e["notes"]), f"Rating from {frm['title']}: {e['rating']}"), d["id"]))
            c.execute("DELETE FROM entries WHERE id = ?", (e["id"],))
            if first is not None and e["id"] == first["id"]:
                landed = d["id"]
        else:
            c.execute("UPDATE entries SET show_id = ?, position = ?, user_placed = ? WHERE id = ?",
                      (into["id"], MAX_COUNT + e["position"], 1 if by_user else e["user_placed"], e["id"]))
            if first is not None and e["id"] == first["id"]:
                landed = e["id"]
    _carry(c, into, frm, landed)
    c.execute("UPDATE OR IGNORE meta SET key = ? WHERE key = ?", (v1_progress_key(into["id"]), v1_progress_key(frm["id"])))
    _delete_show(c, frm["id"])
    _renumber(c, into["id"])


def merge_shows(into_id, from_id):
    from_id = _int(from_id, "The show to merge")
    with db.tx() as c:
        into, frm = _show(c, into_id), _show(c, from_id)
        if into["id"] == frm["id"]:
            raise ApiError(400, "A show can't be merged with itself.")
        if into["type"] != frm["type"]:
            raise ApiError(400, "Anime and manga can't share a show.")
        snap = _Snap(c)
        snap.watch(into["id"])
        snap.watch(frm["id"])
        absorb(c, into["id"], frm["id"], True)
        ev = _event(c, snap, into, "merge", f"Merged {frm['title']} into {into['title']}")
        out = _change(c, [into["id"]], [frm["id"]], ev)
    wake_resolver()
    wake_friends()
    return out


def _search_one(show_type, search):
    try:
        return anilist.gql(MANGA_SEARCH_ONE if show_type == "manga" else ANIME_SEARCH_ONE, {"s": search})
    except Exception as e:
        if getattr(e, "code", None) == 404:
            return None
        raise


def _auto_pick(show_type, name, kind):
    from .matching import pick_candidate, search_terms, split_year
    for term in search_terms(split_year(name)[0]):
        if show_type == "manga":
            cands = anilist.gql(MANGA_CANDS, {"s": term}, "Page")["media"]
        else:
            cands = anilist.gql(anilist.CAND_QUERY, {"s": term}, "Page")["media"]
        if cands:
            return pick_candidate(name, "MANGA" if show_type == "manga" else kind, cands)
    return None, 0


def match_entry(entry_id, media_id=None, search=None, ok=False, auto=False):
    modes = [media_id is not None, bool(search), bool(ok), bool(auto)]
    if sum(modes) != 1:
        raise ApiError(400, "Give one of media_id, search, ok or auto.")
    c = db.conn()
    e = _entry(c, entry_id)
    stype = _show(c, e["show_id"])["type"]
    mtype = "MANGA" if stype == "manga" else "ANIME"
    new = None   # (media_id, conf, manual, search)
    if media_id is not None:
        media_id = _int(media_id, "The AniList id")
        ensure_media(media_id, stype)
        new = (media_id, 1.0, 1, None)
    elif search:
        search = _text(search, "The search").strip()
        node = _search_one(stype, search)
        if not node:
            raise ApiError(404, "AniList found nothing for that.")
        with db.tx() as w:
            upsert_node(w, node, mtype)
        new = (node["id"], 1.0, 1, search)
    elif auto:
        cand, sim = _auto_pick(stype, e["query"] or _show(c, e["show_id"])["title"], "MOVIE" if e["kind"] == "movie" else None)
        if cand is None:
            raise ApiError(404, "AniList found nothing for that.")
        with db.tx() as w:
            upsert_node(w, cand, mtype)
        new = (cand["id"], round(sim, 2), 0, None)
    with db.tx() as c:
        e = _entry(c, entry_id)
        show = _show(c, e["show_id"])
        snap = _Snap(c)
        snap.watch(show["id"])
        if new is None:
            c.execute("UPDATE entries SET match_ok = 1 WHERE id = ?", (entry_id,))
            m = get_media(c, [e["media_id"]]).get(e["media_id"])
            label = f"{show['title']} · match confirmed"
        else:
            mid, conf, manual, srch = new
            if _show_entry_with(c, show["id"], mid, entry_id) is not None:
                dup = _show_entry_with(c, show["id"], mid, entry_id)
                if dup["on_list"] or dup["watched"]:
                    raise ApiError(409, "This show already has that one.")
                c.execute("DELETE FROM entries WHERE id = ?", (dup["id"],))
            m = get_media(c, [mid]).get(mid)
            kind = e["kind"] if mid == e["media_id"] else kind_of(stype, m)
            c.execute("UPDATE entries SET media_id = ?, kind = ?, match_conf = ?, match_manual = ?, match_ok = 0, "
                      "match_search = ?, match_v = ?, match_at = ? WHERE id = ?",
                      (mid, kind, conf, manual, srch, MATCH_V, now(), entry_id))
            c.execute("UPDATE shows SET chain_at = NULL WHERE id = ?", (show["id"],))
            if show["root_media"] is None or show["root_media"] == e["media_id"]:
                c.execute("UPDATE shows SET root_media = ? WHERE id = ?", (mid, show["id"]))
            label = f"{show['title']} · matched to {media_title(m) or mid}"
        _touch(c, show["id"])
        ev = _event(c, snap, show, "match", label, entry_id, new[0] if new else e["media_id"])
        out = _change(c, [show["id"]], event_id=ev)
    wake_resolver()
    wake_friends()
    return out


def undo(event_id=None):
    with db.tx() as c:
        latest = _latest_undoable(c)
        if latest is None:
            raise ApiError(409, "Nothing to undo.")
        if event_id is not None and _int(event_id, "The event id") != latest["id"]:
            raise ApiError(409, "Only the latest change can be undone.")
        before = jget(latest["before"], {})
        rescued = _restore(c, before)
        c.execute("UPDATE events SET undone = 1 WHERE id = ?", (latest["id"],))
        ids = [int(k) for k in (before.get("shows") or {})] + rescued
        ids += [r["show_id"] for r in (before.get("entries") or {}).values() if r]
        ids = list(dict.fromkeys(ids))
        here = [i for i in ids if c.execute("SELECT 1 FROM shows WHERE id = ?", (i,)).fetchone()]
        out = _change(c, here, [i for i in ids if i not in here], latest["id"])
    wake_resolver()
    wake_friends()
    return out


# ---- Used by the resolver

def apply_auto_match(c, entry_id, media_id, conf):
    """Save an automatic match (or, with media_id None, that nothing was found) unless the user picked one meanwhile."""
    e = c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if e is None or e["match_manual"] or e["match_ok"]:
        return False
    if media_id is None or media_id == e["media_id"]:
        c.execute("UPDATE entries SET match_v = ?, match_at = ?, match_conf = COALESCE(?, match_conf) WHERE id = ?",
                  (MATCH_V, now(), conf, entry_id))
        return False
    if _show_entry_with(c, e["show_id"], media_id, entry_id) is not None:
        c.execute("UPDATE entries SET match_v = ?, match_at = ? WHERE id = ?", (MATCH_V, now(), entry_id))
        return False
    show = c.execute("SELECT * FROM shows WHERE id = ?", (e["show_id"],)).fetchone()
    kind = e["kind"]
    if e["media_id"] is None and show["type"] == "anime":
        kind = kind_of("anime", get_media(c, [media_id]).get(media_id))
    c.execute("UPDATE entries SET media_id = ?, kind = ?, season = ?, part = ?, match_conf = ?, match_v = ?, match_at = ? "
              "WHERE id = ?", (media_id, kind, (e["season"] or 1) if kind == "season" else None,
                               (e["part"] or 1) if kind == "season" else None, conf, MATCH_V, now(), entry_id))
    root = show["root_media"] if show["root_media"] != e["media_id"] else None
    c.execute("UPDATE shows SET chain_at = NULL, root_media = ? WHERE id = ?", (root if root is not None else media_id, show["id"]))
    return True


def fix_guessed_kinds(c, show_id):
    """An entry added while AniList was down was taken for a season. Once its media row says it is a movie, OVA or
    other extra (never a season format), give it the right kind."""
    ents = [e for e in _entries(c, show_id) if e["kind"] == "season" and e["media_id"] is not None]
    media = get_media(c, [e["media_id"] for e in ents])
    for e in ents:
        m = media.get(e["media_id"])
        if m is not None and m["format"] and m["format"] not in SEASON_FORMATS:
            c.execute("UPDATE entries SET kind = ?, season = NULL, part = NULL WHERE id = ?", (kind_of("anime", m), e["id"]))


def _gather(c, show, chain_ids, related_all):
    """Shows the resolver put together on their own (no entry placed by hand) that belong to this chain become one:
    a lone later season, or a lone movie/OVA linked to it. Returns the id of the show that stays."""
    mine = _entries(c, show["id"])
    if any(e["user_placed"] for e in mine):
        return show["id"]
    chain, related = set(chain_ids), set(related_all) - set(chain_ids)
    group = chain | related
    if not group:
        return show["id"]
    q = ",".join("?" * len(group))
    hits = {r[0] for r in c.execute(f"SELECT DISTINCT e.show_id FROM entries e JOIN shows s ON s.id = e.show_id "
                                    f"WHERE s.type = ? AND e.show_id != ? AND e.on_list = 1 AND e.media_id IN ({q})",
                                    [show["type"], show["id"], *group])}
    takers = []
    for sid in sorted(hits):
        es = _entries(c, sid)
        if any(e["user_placed"] for e in es):
            continue
        listed = [e for e in es if e["on_list"]]
        if not all(e["media_id"] in group for e in listed):
            continue
        if not any(e["media_id"] in chain for e in listed) and any(e["kind"] == "season" for e in listed):
            continue   # another season show only linked as a side story: not the same show
        takers.append(sid)
    if not takers:
        return show["id"]

    def has_season(sid):
        return c.execute("SELECT 1 FROM entries WHERE show_id = ? AND on_list = 1 AND kind = 'season' AND media_id IN "
                         f"({','.join('?' * len(chain)) or 'NULL'})", [sid, *chain]).fetchone() is not None
    everyone = [show["id"]] + takers
    keep = min(everyone, key=lambda s: (not has_season(s), s))
    for sid in everyone:
        if sid != keep:
            absorb(c, keep, sid, False)
    return keep


def sync_chain(show_id, chain, related):
    """Bring a show's entries in line with its AniList season chain: existing entries keep their progress, links and notes;
    new seasons are added unwatched; linked extras are optional entries; entries placed by hand are never moved away."""
    with db.tx() as c:
        show = c.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone()
        if show is None:
            return
        chain_ids = [p["media_id"] for p in chain]
        related = [i for i in dict.fromkeys(related) if i not in chain_ids]
        if show["type"] == "anime":
            fix_guessed_kinds(c, show_id)
        keep = _gather(c, show, chain_ids, related)
        if keep != show_id:   # this show joined another one; that one is synced on its own chain next
            return
        ents = {e["media_id"]: e for e in _entries(c, show_id) if e["media_id"] is not None}
        group = set(chain_ids) | set(related)
        elsewhere = set()
        if group:
            q = ",".join("?" * len(group))
            elsewhere = {r[0] for r in c.execute(f"SELECT e.media_id FROM entries e JOIN shows s ON s.id = e.show_id "
                                                 f"WHERE s.type = ? AND e.show_id != ? AND e.media_id IN ({q})",
                                                 [show["type"], show_id, *group])}
        media = get_media(c, group)
        for p in chain:
            mid = p["media_id"]
            e = ents.get(mid)
            if e is not None:
                if show["type"] == "anime":
                    c.execute("UPDATE entries SET kind = 'season', season = ?, part = ? WHERE id = ?", (p["season"], p["part"], e["id"]))
            elif mid not in elsewhere:
                c.execute("INSERT INTO entries(show_id, media_id, query, kind, season, part, position, match_v, match_at) "
                          "VALUES(?,?,?,?,?,?,?,?,?)", (show_id, mid, p.get("title") or "", "season", p["season"], p["part"],
                                                        MAX_COUNT, MATCH_V, now()))
        fmt = {}
        for m in media.values():
            for r in jget(m["relations"], []):
                fmt.setdefault(r["id"], r.get("format"))
        for i, m in media.items():
            if m["format"]:
                fmt[i] = m["format"]
        for mid in related:
            if mid in ents or mid in elsewhere:
                continue
            f, m = fmt.get(mid), media.get(mid)
            if f is None or f in ("TV", "TV_SHORT", "MUSIC") or (m is not None and m["status"] == "CANCELLED"):
                continue
            c.execute("INSERT INTO entries(show_id, media_id, query, kind, position, counted, on_list, match_v, match_at) "
                      "VALUES(?,?,?,?,?,0,0,?,?)", (show_id, mid, media_title(m) or "", KIND_OF_FORMAT.get(f, "other"),
                                                    MAX_COUNT, MATCH_V, now()))
        for e in ents.values():
            if e["media_id"] not in group and not has_user_data(e):
                c.execute("DELETE FROM entries WHERE id = ?", (e["id"],))
        _renumber(c, show_id, chain_ids)
        first = next((e for e in _entries(c, show_id) if e["media_id"] is not None and e["on_list"]), None)
        root = chain_ids[0] if chain_ids else (first["media_id"] if first else show["root_media"])
        c.execute("UPDATE shows SET root_media = ?, chain_at = ? WHERE id = ?", (root, now(), show_id))
        if show["type"] == "anime":
            _spread_v1_progress(c, show_id)


V1_PROG_RE = re.compile(r"^S(\d+)(?:\s*E(\d+))?$", re.I)   # 1.x "S3 E4" (migrate.PROG_RE)


def v1_progress_key(show_id):
    return f"v1_progress:{show_id}"


def _spread_v1_progress(c, show_id):
    """A migrated 1.x row said "S3 E4" but its seasons weren't linked then (migrate.py keeps it in meta). Once the chain
    reaches that season, and nothing was watched on the show since, spread it the way the migration does: seasons
    before n fully watched (or not counted, for a row added at season n), m episodes over season n's parts."""
    key = v1_progress_key(show_id)
    row = c.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if row is None:
        return
    want = jget(row[0], {}) or {}
    m = V1_PROG_RE.match(str(want.get("prog") or "").strip())
    seasons = {}
    for e in _entries(c, show_id):
        if e["kind"] == "season" and e["media_id"] is not None and e["season"]:
            seasons.setdefault(e["season"], []).append(e)
    if m and seasons and max(seasons) < int(m.group(1)):
        return   # the chain doesn't reach that season yet
    since = c.execute("SELECT 1 FROM events WHERE show_id = ? AND source != 'v1' AND undone = 0 AND kind IN "
                      "('progress', 'started', 'finished') AND t >= ? LIMIT 1", (show_id, int(want.get("t") or 0))).fetchone()
    c.execute("DELETE FROM meta WHERE key = ?", (key,))
    if not m or not seasons or since:
        return
    left = want.get("left") or {}
    root = want.get("root")
    if root is None or str(root) not in left or root not in {e["media_id"] for e in _entries(c, show_id)}:
        return   # not the show the migration kept this for
    if any(e["watched"] > (left.get(str(e["media_id"])) or 0) for e in _entries(c, show_id)):
        return   # watched further since (gathered in, imported): leave it, and the note

    n, ep = int(m.group(1)), int(m.group(2) or 0)
    status = want.get("status")
    media = get_media(c, [e["media_id"] for es in seasons.values() for e in es])
    for es in seasons.values():
        es.sort(key=lambda e: (e["part"] or 0, e["position"]))
    unknown = False

    def put(e, w):   # never lowers
        c.execute("UPDATE entries SET watched = MAX(watched, ?) WHERE id = ?", (w, e["id"]))

    for sn in range(1, n):
        for e in seasons.get(sn, []):
            if ep > 0 or status != "not started":
                r = released(e, media, "anime")
                if r is None:
                    unknown = True
                else:
                    put(e, r)
            elif not e["watched"]:
                c.execute("UPDATE entries SET counted = 0 WHERE id = ?", (e["id"],))
    parts = seasons.get(n, [])
    if ep > 0:
        rem = ep
        for k, e in enumerate(parts):
            r = released(e, media, "anime")
            take = rem if (k == len(parts) - 1 or r is None) else min(rem, r)
            put(e, take)
            rem -= take
            if rem <= 0:
                break
    if status == "finished":
        for e in parts:
            r = released(e, media, "anime")
            if r is None:
                unknown = True
            else:
                put(e, max(r, ep if len(parts) == 1 else 0))
    show = c.execute("SELECT notes, override FROM shows WHERE id = ?", (show_id,)).fetchone()
    line = f"1.x progress: {want.get('prog')}"
    notes = "\n".join(x for x in (show["notes"] or "").split("\n") if x.strip() != line)
    override = show["override"]
    if want.get("override") == "finished" and override == "finished" and not unknown:
        override = None   # it was only set because the season lengths weren't known
    c.execute("UPDATE shows SET notes = ?, override = ? WHERE id = ?", (notes, override, show_id))
