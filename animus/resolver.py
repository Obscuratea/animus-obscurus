"""The background resolver (1.x resolve_all + resolve_manga): matches list entries to AniList, keeps each show's season chain
in step, and refreshes saved AniList data, many shows per AniList call. Runs at start, when woken, and hourly."""
from __future__ import annotations

import json
import threading
import time
import traceback

from . import anilist, db, library, ratings
from .chain import BRIDGE_FORMATS, SEASON_FORMATS, build_chain, related_ids
from .db import jget
from .matching import MATCH_V, NEG_RETRY, pick_candidate, replaces_old, same_series, score_candidate, search_terms, split_year
from .media import NODE_TTL, get_media, info_stale, node_stale, upsert_info, upsert_node

EVERY = 3600     # hourly, for airing shows
SETTLE = 4       # after a wake, let a burst of edits settle
GROUP = 20       # names per round of searches (1.x)
CHAIN_GROUP = 25  # shows whose season chains are walked together
resolve_state = {"running": False, "phase": "", "done": 0, "total": 0, "error": ""}
wake_event = threading.Event()
_thread = [None]
_run_lock = threading.Lock()


def wake():
    wake_event.set()


def start_background():
    if _thread[0] is None:
        _thread[0] = threading.Thread(target=loop, daemon=True, name="resolver")
        _thread[0].start()


def loop(max_runs=None):
    wake_event.set()   # run once at start
    runs = 0
    while max_runs is None or runs < max_runs:
        wake_event.wait(EVERY)
        time.sleep(SETTLE)
        wake_event.clear()
        run_once()
        runs += 1


def run_once():
    """One full pass. Errors (AniList down, rate limited) are kept in resolve_state; nothing half-done is saved for
    the step that failed, and the next wake tries again."""
    with _run_lock, db.pinned():
        resolve_state.update(running=True, error="")
        try:
            resolve_all()
        except db.Stale:   # the list was restored meanwhile: start over on the restored one
            wake()
        except Exception as e:
            resolve_state["error"] = str(e) or type(e).__name__
            print("resolve failed:", resolve_state["error"])
        finally:
            resolve_state.update(running=False, phase="", done=0, total=0)


def resolve_all():
    match_anime()
    sync_chains()
    refresh_nodes()
    fetch_info()
    match_manga()
    refresh_manga()


def _phase(name, total):
    resolve_state.update(phase=name, total=total, done=0)


# ---- Ids AniList has nothing for (deleted or merged entries): asked about again after a day, not every pass

def _missing():
    t = time.time()
    return {int(k): v for k, v in (db.meta("missing_media") or {}).items() if t - v < NEG_RETRY}


def _skip_missing(ids):
    gone = _missing()
    return [i for i in ids if i not in gone]


def _note_missing(got):
    """Remember the ids a batch got nothing back for."""
    miss = [i for i, m in got.items() if not m]
    if miss:
        gone = _missing()
        gone.update({i: int(time.time()) for i in miss})
        db.put_meta("missing_media", {str(k): v for k, v in gone.items()})


# ---- Matching (1.x resolve_matches)

def _needs_match(e, t):
    if e["media_id"] is None:   # 1.x cover_retry: a name AniList didn't know is asked about again after a day
        return e["match_v"] != MATCH_V or e["match_at"] is None or t - e["match_at"] > NEG_RETRY
    return e["match_conf"] is not None and e["match_v"] != MATCH_V   # an automatic name match, made by older matching


def _search(type_, fields):
    return lambda term: f"Page(perPage:8){{media(search:{json.dumps(term)},type:{type_},sort:SEARCH_MATCH){{{fields}}}}}"


def _staged_search(todo, search, pick, write):
    """1.x staged search: groups of 20 names, the current search term of each in one batched call; a name whose term found
    nothing tries its next term in a later group. pick(item, cands) -> result; write(results) saves a group."""
    pending = [[it, search_terms(split_year(it["name"])[0]) or [it["name"]], 0] for it in todo]
    while pending:
        batch, pending = pending[:GROUP], pending[GROUP:]
        res = anilist.gql_batch(search, list(dict.fromkeys(p[1][p[2]] for p in batch)), GROUP)
        out = []
        for p in batch:
            it, terms, i = p
            cands = (res.get(terms[i]) or {}).get("media") or []
            if not cands and i + 1 < len(terms):
                p[2] += 1
                pending.append(p)
                continue
            out.append((it, pick(it, cands) if cands else None, cands))
            resolve_state["done"] += 1
        write(out)


def match_anime():
    t = time.time()
    rows = db.conn().execute("SELECT e.*, s.title AS show_title FROM entries e JOIN shows s ON s.id = e.show_id "
                             "WHERE s.type = 'anime' AND e.on_list = 1 AND e.match_manual = 0 AND e.match_ok = 0").fetchall()
    todo = [{"id": r["id"], "name": r["query"] or r["show_title"], "kind": "MOVIE" if r["kind"] == "movie" else None,
             "old": r["media_id"]} for r in rows if _needs_match(r, t)]
    if not todo:
        return
    _phase("Finding your shows", len(todo))

    def pick(it, cands):
        c, sim = pick_candidate(it["name"], it["kind"], cands)
        if it["old"] is not None and it["old"] != c["id"] and not replaces_old(it["name"], {"id": it["old"]}, c, cands, it["kind"]):
            was = next((x for x in cands if x["id"] == it["old"]), None)   # keep what was there; just note what it is
            conf = round(score_candidate(*split_year(it["name"]), it["kind"], was, 0)[1], 2) if was else None
            return was, conf
        return c, round(sim, 2)

    def write(results):
        with db.tx() as c:
            for it, got, _ in results:
                if got is None:
                    library.apply_auto_match(c, it["id"], None, None)
                    continue
                cand, conf = got
                if cand is not None:
                    upsert_node(c, cand, "ANIME")
                library.apply_auto_match(c, it["id"], cand["id"] if cand else it["old"], conf)
    _staged_search(todo, _search("ANIME", anilist.CAND_FIELDS), pick, write)


# ---- Season chains (1.x resolve_seasons)

def node_from_row(row):
    """A SEASON_FIELDS-shaped node from a saved media row (so a fresh chain needs no AniList call)."""
    rels = jget(row["relations"], [])
    return {"id": row["id"], "format": row["format"], "status": row["status"], "episodes": row["episodes"],
            "title": {"romaji": row["title_ro"], "english": row["title_en"], "native": row["title_jp"]},
            "nextAiringEpisode": {"episode": row["next_ep"], "airingAt": row["next_at"]} if row["next_ep"] is not None else None,
            "relations": {"edges": [{"relationType": r.get("rel"), "node": {"id": r["id"], "format": r.get("format"),
                                                                          "title": {"english": r.get("en"), "romaji": r.get("ro")}}}
                                    for r in rels]}}


def _fresh_node(row, t):
    return row is not None and row["relations"] is not None and row["type"] == "ANIME" and not node_stale(row, t)


class Nodes:
    """SEASON_FIELDS nodes: saved ones while fresh, the rest fetched from AniList (batched) and saved."""

    def __init__(self):
        self.nodes = {}

    def save(self, got):
        with db.tx() as c:
            for i, m in got.items():
                if m:
                    upsert_node(c, m, "ANIME")
                    self.nodes[i] = m
        _note_missing(got)

    def load(self, ids, t):
        ids = [i for i in dict.fromkeys(ids) if i not in self.nodes]
        rows = get_media(db.conn(), ids)
        missing = []
        for i in ids:
            if _fresh_node(rows.get(i), t):
                self.nodes[i] = node_from_row(rows[i])
            else:
                missing.append(i)
        missing = _skip_missing(missing)
        if missing:
            self.save(anilist.gql_batch(lambda i: f"Media(id:{i}){{{anilist.SEASON_FIELDS}}}", missing, 25))

    def get(self, i):
        if i not in self.nodes:
            if not _skip_missing([i]):
                raise KeyError(i)
            node = anilist.gql(library.ANIME_NODE_QUERY, {"id": i}, background=True)
            if not node:
                raise KeyError(i)
            self.save({i: node})
        return self.nodes[i]

    def walk(self, roots, t):
        """1.x frontier walk along prequel/sequel links, one batched call per step."""
        frontier, seen = set(roots), set()
        for _ in range(20):
            step = frontier - seen
            if not step:
                break
            self.load(step, t)
            seen |= step
            frontier = set()
            for i in step:
                m = self.nodes.get(i)
                if not m:
                    continue
                frontier.update(e["node"]["id"] for e in (m.get("relations") or {}).get("edges") or []
                                if e["relationType"] in ("PREQUEL", "SEQUEL")
                                and e["node"].get("format") in SEASON_FORMATS + BRIDGE_FORMATS
                                and same_series(m["title"], e["node"].get("title") or {}))


def _chain_stale(show, entries, media, t):
    if show["chain_at"] is None:
        return True
    if t - show["chain_at"] > NODE_TTL:
        return True
    # a season whose links were never saved (a migrated 1.x row: relations NULL) needs its node, and the chain a sync
    return any(e["kind"] == "season" and e["media_id"] is not None
               and (node_stale(media.get(e["media_id"]), t) or media[e["media_id"]]["relations"] is None)
               for e in entries)


def _root(entries):
    """The entry a show's chain is worked out from: its first listed season, else its first matched entry."""
    listed = [e for e in entries if e["media_id"] is not None and e["on_list"]]
    season = next((e for e in listed if e["kind"] == "season"), None)
    return season or (listed[0] if listed else None)


def sync_chains():
    t = time.time()
    nodes, failed = Nodes(), set()
    for _ in range(3):   # a show that took in another is synced again in the next pass
        c = db.conn()
        todo = []
        for show in c.execute("SELECT * FROM shows WHERE type = 'anime' ORDER BY id").fetchall():
            ents = c.execute("SELECT * FROM entries WHERE show_id = ? ORDER BY position", (show["id"],)).fetchall()
            root = _root(ents)
            if root is None or show["id"] in failed:
                continue
            media = get_media(c, [e["media_id"] for e in ents])
            if _chain_stale(show, ents, media, t):
                todo.append((show["id"], root))
        if not todo:
            return
        _phase("Linking seasons", len(todo))
        for k, (sid, root) in enumerate(todo):
            if k % CHAIN_GROUP == 0:   # walk a group of chains at a time, so the count moves while AniList is asked
                nodes.walk([r["media_id"] for _, r in todo[k:k + CHAIN_GROUP]], t)
            try:
                fmt = nodes.get(root["media_id"]).get("format")
                if root["kind"] == "season" and (fmt is None or fmt in SEASON_FORMATS):   # not a movie taken for a season
                    chain = build_chain(root["media_id"], nodes.get)
                else:
                    chain = []
                rel = []
                for mid in [p["media_id"] for p in chain] or [root["media_id"]]:
                    rel += related_ids(nodes.get(mid))
                library.sync_chain(sid, chain, rel)
            except db.Stale:
                raise
            except Exception as e:   # one show's odd data doesn't stop the rest (1.x)
                print("seasons failed:", sid, e)
                failed.add(sid)
                if isinstance(e, OSError):
                    raise
            resolve_state["done"] += 1


def refresh_nodes():
    """Stale or missing AniList data for anime entries outside the chains just synced (movies, extras)."""
    t = time.time()
    c = db.conn()
    ids = [r[0] for r in c.execute("SELECT DISTINCT e.media_id FROM entries e JOIN shows s ON s.id = e.show_id "
                                   "WHERE s.type = 'anime' AND e.media_id IS NOT NULL")]
    rows = get_media(c, ids)
    stale = _skip_missing([i for i in ids if not _fresh_node(rows.get(i), t)])
    if not stale:
        return
    _phase("Linking seasons", len(stale))
    for k in range(0, len(stale), 25):
        Nodes().save(anilist.gql_batch(lambda i: f"Media(id:{i}){{{anilist.SEASON_FIELDS}}}", stale[k:k + 25], 25))
        resolve_state["done"] += len(stale[k:k + 25])


# ---- Details (1.x resolve_info)

def fetch_info():
    t = time.time()
    c = db.conn()
    ids = [r[0] for r in c.execute("SELECT DISTINCT e.media_id FROM entries e JOIN shows s ON s.id = e.show_id "
                                   "WHERE s.type = 'anime' AND e.on_list = 1 AND e.media_id IS NOT NULL")]
    rows = get_media(c, ids)
    ids = _skip_missing([i for i in ids if info_stale(rows.get(i), t)])
    if not ids:
        return
    _phase("Getting details", len(ids))
    for k in range(0, len(ids), 20):   # one AniList call each, so the count moves as it goes
        chunk = ids[k:k + 20]
        got = anilist.gql_batch(lambda i: f"Media(id:{i}){{{anilist.INFO_FIELDS}}}", chunk, 20)
        with db.tx() as w:
            for i, m in got.items():
                if m:
                    upsert_info(w, m)
        _note_missing(got)
        resolve_state["done"] += len(chunk)
        for i in chunk:
            try:
                ratings.want_rating(i)
            except Exception:
                traceback.print_exc()


# ---- Manga (1.x resolve_manga)

def match_manga():
    t = time.time()
    rows = db.conn().execute("SELECT e.*, s.title AS show_title FROM entries e JOIN shows s ON s.id = e.show_id "
                             "WHERE s.type = 'manga' AND e.media_id IS NULL AND e.match_manual = 0 AND e.match_ok = 0").fetchall()
    todo = [{"id": r["id"], "name": r["query"] or r["show_title"]} for r in rows
            if r["match_at"] is None or t - r["match_at"] > NEG_RETRY]
    if not todo:
        return
    _phase("Finding your manga", len(todo))

    def pick(it, cands):
        c, sim = pick_candidate(it["name"], "MANGA", cands)
        return c, round(sim, 2)

    def write(results):
        with db.tx() as c:
            for it, got, _ in results:
                if got is None:
                    library.apply_auto_match(c, it["id"], None, None)
                else:
                    upsert_node(c, got[0], "MANGA")
                    library.apply_auto_match(c, it["id"], got[0]["id"], got[1])
    _staged_search(todo, _search("MANGA", anilist.MANGA_FIELDS), pick, write)


def refresh_manga():
    t = time.time()
    c = db.conn()
    ids = [r[0] for r in c.execute("SELECT DISTINCT e.media_id FROM entries e JOIN shows s ON s.id = e.show_id "
                                   "WHERE s.type = 'manga' AND e.media_id IS NOT NULL")]
    rows = get_media(c, ids)
    stale = _skip_missing([i for i in ids if rows.get(i) is None or rows[i]["type"] != "MANGA" or node_stale(rows[i], t)])
    if not stale:
        return
    _phase("Finding your manga", len(stale))
    for k in range(0, len(stale), 25):
        got = anilist.gql_batch(lambda i: f"Media(id:{i}){{{anilist.MANGA_FIELDS}}}", stale[k:k + 25], 25)
        with db.tx() as w:
            for i, m in got.items():
                if m:
                    upsert_node(w, m, "MANGA")
        _note_missing(got)
        resolve_state["done"] += len(stale[k:k + 25])
