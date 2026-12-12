# Animus 2.0: contract

The single source of truth shared by every builder. If something here is wrong or missing, say so in your report; don't quietly diverge. 1.x behavior referenced as "1.x" is described in `inventory-server-1x.md` / `inventory-frontend-1x.md`.

## Layout

```
server.py                 bootstrap: VERSION line, sys.path fix, self-heal when animus/ is missing, then animus.app.main()
index.html                stub page "Finishing the update…" (needed in release zips for the 1.x updater)
template/Anime Watch List.xlsx   kept: used by the xlsx export as the base workbook
CHANGELOG.md              (shipped as CHANGELOG.txt)
animus/__init__.py        VERSION = "2.0.0" (server.py reads it from here and repeats it for old regexes)
animus/app.py             main(argv): args, data dir, db open + schema, migration, threads, HTTP server
animus/paths.py           data_dir(argv, env, app_root) -> str; legacy_dir(app_root, data_dir) -> str|None
animus/db.py              connect(), tx() context manager, schema + schema_version, json helpers
animus/net.py             EXTRA_ROOTS TLS context (installed globally), why_unreachable(e), fetch_bytes(url, limit, ua)
animus/anilist.py         gql(), gql_batch(), note_limit(), all query strings, limit state (1.x rules unchanged)
animus/matching.py        split_year, search_terms, norm_title, season_numbers, title_likeness, same_series,
                          score_candidate, pick_candidate, replaces_old (1.x logic unchanged)
animus/media.py           media table: upsert_node(), upsert_info(), media_json(), staleness, tidy_description, info_from
animus/ratings.py         Jikan + Kitsu age ratings and MAL scores (want_rating queue + drain thread)
animus/chain.py           build_chain(media_id, get_node) -> list[ChainPart]; related_ids(); episode_count()
animus/library.py         shows/entries/events: all mutations, status rules, undo, coalescing, show_json()
animus/resolver.py        background loop: match unmatched entries, sync chains, refresh info/manga; resolve_state
animus/catalog.py         discover(), random_picks(), calendar(), find_titles(), manga_browse(), manga_random() + cache table
animus/friends.py         friends table, export_recs(), import_recs(), relay client + relay loop
animus/settings.py        get_settings(), put_settings(body) with 1.x validation
animus/images.py          cover/image cache in <data>/covers/, image_for(url), cover_for_media(id)
animus/xlsx.py            read_items(path) (1.x reader), write_export(shows, type) -> bytes
animus/migrate.py         find_v1(), migrate(v1_dir, conn) -> MigrationReport, dry_run()
animus/imports.py         import_mal(xml_text), import_animeplanet(json_text) -> ImportReport
animus/backup.py          make_backup() -> bytes, restore(zip_bytes) -> dict
animus/updater.py         check_update(), update_info(), apply_update(), restart_soon(), relaunch()
animus/http.py            Handler + router; serves web/ and /assets/
web/                      the page (see "Page modules")
tests/                    python unittest; tests/fixtures/
web/tests/                node --test
```

## Storage (`animus.db`, `PRAGMA user_version = 1`, WAL, foreign_keys ON)

```sql
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);            -- value is JSON
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);                -- 'created_at', 'migrated_from', 'migration_report', 'v1_progress:<show id>'
CREATE TABLE media(
  id INTEGER PRIMARY KEY,            -- AniList id
  type TEXT NOT NULL,                -- 'ANIME' | 'MANGA'
  format TEXT, status TEXT,
  title_en TEXT, title_ro TEXT, title_jp TEXT, synonyms TEXT,   -- synonyms: JSON list
  episodes INTEGER,                  -- AniList planned total
  released INTEGER,                  -- 1.x episode_count(): out so far; NULL if unknown / not out
  chapters INTEGER, volumes INTEGER, country TEXT,
  next_ep INTEGER, next_at INTEGER,
  cover_url TEXT, cover_xl TEXT, site_url TEXT,
  year INTEGER, start_y INTEGER, start_m INTEGER, start_d INTEGER,
  genres TEXT, tags TEXT,            -- JSON lists
  al_score INTEGER, popularity INTEGER, description TEXT, is_adult INTEGER, id_mal INTEGER, uncensored INTEGER,
  relations TEXT,                    -- JSON [{id, rel, format, en, ro}] (relationType, node format, node titles)
  age_rating TEXT, age_rating_text TEXT, rating_src TEXT, rated INTEGER, rating_try INTEGER,
  mal_score REAL, mal_rank INTEGER, mal_pop INTEGER,
  node_at INTEGER,                   -- when episodes/next/relations were fetched
  info_at INTEGER                    -- when the info fields were fetched
);
CREATE TABLE shows(
  id INTEGER PRIMARY KEY,
  type TEXT NOT NULL,                -- 'anime' | 'manga'
  title TEXT NOT NULL,               -- the user's name for the show
  aliases TEXT NOT NULL DEFAULT '[]',-- JSON: other names (1.x row names), used by search and recs
  root_media INTEGER,                -- first season's media id (NULL until matched)
  pinned INTEGER NOT NULL DEFAULT 0, rec INTEGER NOT NULL DEFAULT 0,
  rating INTEGER, notes TEXT NOT NULL DEFAULT '', with_who TEXT NOT NULL DEFAULT '',
  override TEXT,                     -- NULL | 'hold' | 'dropped' | 'finished'
  cover_url TEXT,                    -- user-chosen image URL (NULL = automatic)
  added_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  chain_at INTEGER                   -- last chain sync; NULL = needs one
);
CREATE TABLE entries(
  id INTEGER PRIMARY KEY,
  show_id INTEGER NOT NULL REFERENCES shows(id) ON DELETE CASCADE,
  media_id INTEGER,                  -- NULL = not matched yet
  query TEXT NOT NULL DEFAULT '',    -- name used for matching
  kind TEXT NOT NULL,                -- 'season'|'movie'|'ova'|'special'|'ona'|'other'|'manga'
  season INTEGER, part INTEGER,      -- seasons only (1-based)
  position INTEGER NOT NULL,         -- order in the show
  counted INTEGER NOT NULL DEFAULT 1,
  on_list INTEGER NOT NULL DEFAULT 1,-- 0 = added from AniList links, not by the user
  user_placed INTEGER NOT NULL DEFAULT 0, -- 1 = moved here by hand; chain sync never moves it away
  watched INTEGER NOT NULL DEFAULT 0,
  link TEXT NOT NULL DEFAULT '',     -- watch/read link template ({ep} placeholder)
  rating INTEGER, notes TEXT NOT NULL DEFAULT '',
  match_conf REAL, match_manual INTEGER NOT NULL DEFAULT 0, match_ok INTEGER NOT NULL DEFAULT 0,
  match_search TEXT, match_v INTEGER, match_at INTEGER,
  UNIQUE(show_id, media_id)
);
CREATE INDEX entries_media ON entries(media_id);
CREATE TABLE events(
  id INTEGER PRIMARY KEY,
  t INTEGER NOT NULL,
  show_id INTEGER, show_type TEXT, show_title TEXT,  -- kept as text so stats survive removed shows
  entry_id INTEGER, media_id INTEGER,
  kind TEXT NOT NULL,                -- 'progress'|'started'|'finished'|'status'|'meta'|'move'|'merge'|'add'|'remove'|'match'
  label TEXT NOT NULL,
  delta INTEGER NOT NULL DEFAULT 0,  -- episodes/chapters watched (+) or unwatched (-)
  before TEXT, after TEXT,           -- JSON snapshots for undo: {"shows": {id: row|null}, "entries": {id: row|null}}
  source TEXT NOT NULL DEFAULT 'app',-- 'app' | 'import' | 'v1'
  undone INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX events_t ON events(t);
CREATE TABLE friends(name TEXT PRIMARY KEY COLLATE NOCASE, at INTEGER NOT NULL, code TEXT, items TEXT NOT NULL);
CREATE TABLE cache(key TEXT PRIMARY KEY, at INTEGER NOT NULL, value TEXT NOT NULL);   -- discover/calendar
```

Writes go through `db.tx()` (module lock + `BEGIN IMMEDIATE`). One connection per thread (`threading.local`), `busy_timeout = 5000`.

## Python interfaces other modules rely on

```python
# db.py
def open_db(path: str) -> None          # create/upgrade schema, remember path
def conn() -> sqlite3.Connection         # this thread's connection, row_factory = sqlite3.Row
@contextmanager
def tx() -> Iterator[sqlite3.Connection] # serialised write transaction
def jget(s: str | None, default=None)    # json.loads tolerant of None/''
def setting(key, default=None); def put_setting(key, value) -> None

# anilist.py  (1.x semantics, see inventory §3)
def gql(query: str, variables: dict, key: str | None = "Media", background=False, cost=1)
def gql_batch(field: Callable[[key], str], keys: list, size: int) -> dict   # field(k) -> "Media(id:..){..}"; {key: data or None}
SEASON_FIELDS, CAND_FIELDS, INFO_FIELDS, MANGA_FIELDS, FIND_FIELDS: str

# media.py
def upsert_node(c, node: dict, type: str | None = None) -> None   # from SEASON_FIELDS / CAND / FIND / MANGA nodes; only overwrites fields present;
                                                # type 'ANIME'|'MANGA' for nodes that don't say (else chapters without episodes = MANGA)
def upsert_info(c, node: dict) -> None          # from INFO_FIELDS node (1.x info_from rules, keep_mal)
def get_media(c, ids: Iterable[int]) -> dict[int, sqlite3.Row]
def media_json(row) -> dict                     # the "Media" JSON below
def node_stale(row) -> bool; def info_stale(row) -> bool       # 1.x TTLs: airing 3h, else 24h; info 30d, unreleased 12h

# http.py  (handlers live in animus/api/<name>.py; the package imports every module there)
@route(method: str, pattern: str)               # pattern: /api/shows/<int:id>, /api/x/<name> (one segment), /web/<path:rest>
def handler(req) -> dict | list | Response      # dict/list -> 200 JSON with Cache-Control: no-store
req.method, req.path, req.query (first value of each key), req.params, req.headers, req.body (bytes); req.json() ({} if empty, bad JSON -> 400)
Response(status=200, body=b"", ctype="application/json", headers={})
raise ApiError(status, "plain sentence")        # -> {"error": ...}; ValueError -> 400 "bad request"; other errors -> 503 on GET, 400 otherwise
image_response(req, data, ctype, extra=None)    # ETag + 304 (1.x send_image); error(status, message) -> Response

# chain.py
ChainPart = dict  # {"media_id", "season", "part", "title"}
def build_chain(media_id: int, get_node: Callable[[int], dict]) -> list[ChainPart]   # 1.x build_seasons order + cour folding
def related_ids(node: dict, get_node) -> list[int]                                   # 1.x GROUP_RELS + same_series
def episode_count(node: dict) -> int | None

# library.py  (every mutating function returns a Change)
Change = dict  # {"shows": [show_json], "removed": [show_id], "media": {id: media_json}, "event": event_json | None}
def show_status(show_row, entry_rows, media_by_id) -> str      # design.md status rules
def list_shows(type: str) -> dict                               # {"shows": [...], "media": {...}}
def create_show(type, media_id=None, title=None) -> Change
def update_show(show_id, fields: dict) -> Change                # title, aliases, pinned, rec, rating, notes, with, override, cover_url
def remove_show(show_id) -> Change
def set_progress(show_id, sets: list[dict]) -> Change           # [{"entry_id", "watched"}]; coalesces (60 s, same show, kind progress, source app)
def update_entry(entry_id, fields: dict) -> Change              # counted, link, rating, notes
def move_entry(entry_id, to: int | str) -> Change               # to = show id or "new"
def merge_shows(into_id, from_id) -> Change
def match_entry(entry_id, media_id=None, search=None, ok=False, auto=False) -> Change
def sync_chain(show_id, chain: list[ChainPart], related: list[int]) -> None   # used by resolver
def undo(event_id=None) -> Change                               # latest undoable app event only
def list_events(since=0, type=None) -> list[dict]
def record_event(c, **fields) -> int                            # used by migrate/imports
```

## JSON shapes

**Show**
```json
{"id": 12, "type": "anime", "title": "Frieren: Beyond Journey's End", "aliases": ["Frieren"],
 "root": 154587, "pinned": true, "rec": true, "rating": 10, "notes": "...", "with": "",
 "override": null, "cover_url": null, "added_at": 1790000000, "updated_at": 1790000500,
 "status": "watching",
 "entries": [{"id": 40, "media_id": 154587, "kind": "season", "season": 1, "part": 1, "position": 0,
              "counted": true, "on_list": true, "user_placed": false, "watched": 14, "link": "",
              "rating": null, "notes": "", "query": "Frieren",
              "match": {"conf": 1.0, "manual": false, "ok": false, "search": null, "at": 1790000000}}]}
```
`match.at` is when matching last ran for the entry (null = not tried yet). `status` is computed by the server with the shared rules (the page recomputes it the same way after optimistic edits).

**Media** (`media_json`)
```json
{"id": 154587, "type": "ANIME", "format": "TV", "status": "FINISHED",
 "titles": {"en": "...", "ro": "...", "jp": "..."}, "synonyms": [],
 "episodes": 28, "released": 28, "chapters": null, "volumes": null, "country": "JP",
 "next": null, "cover": "https://...", "cover_xl": null, "url": "https://anilist.co/anime/154587",
 "year": 2023, "start": {"year": 2023, "month": 9, "day": 29},
 "genres": [], "tags": [], "al_score": 90, "popularity": 0, "desc": "...", "adult": false, "mal": 52991,
 "uncensored": false, "rating": "PG-13", "ratingText": "PG-13 - Teens 13 or older", "rated": true,
 "mal_score": 9.3, "mal_rank": 1, "mal_pop": 120, "relations": [{"id": 170068, "rel": "SIDE_STORY", "format": "ONA", "en": "...", "ro": "..."}]}
```
`next` is `{"episode": 6, "at": 1793973600}` or null.

**Event**
```json
{"id": 501, "t": 1793428675, "show_id": 12, "show_type": "anime", "show_title": "ONE PIECE", "entry_id": 40,
 "media_id": 21, "kind": "progress", "label": "ONE PIECE · E33 → E34", "delta": 1, "source": "app", "undone": false, "undoable": true}
```
`undoable` = source app, not undone, has `before`, and is the latest such event.

**Change** = `{"shows": [Show], "removed": [id], "media": {id: Media}, "event": Event | null}`.

Errors: HTTP 4xx/5xx with `{"error": "plain sentence"}`.

## Endpoints

All JSON unless noted. Query strings are allowed on every path (match on `urlparse(path).path`). JSON responses send `Cache-Control: no-store`; images send ETags (1.x `send_image`).

Library (new):
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/api/library` | `type=anime\|manga` | `{"shows": [Show], "media": {id: Media}, "resolve": Resolve}` |
| GET | `/api/status` | | `{"version", "resolve": Resolve, "migration": MigrationReport \| null, "has_shows": bool, "data_dir"}`. `migration` is the first-start migration's report; the page shows the failure screen only while `has_shows` is false |
| GET | `/api/ids` | | `[int]` every media id in any anime entry plus every relation id of season media (anime only; for "On your list") |
| POST | `/api/shows` | `{"type", "media_id"?, "title"?}` | Change (show created at once with one entry; chain filled in by the resolver) |
| PATCH | `/api/shows/<id>` | any of `title, aliases, pinned, rec, rating, notes, with, override, cover_url` | Change |
| DELETE | `/api/shows/<id>` | | Change (undoable) |
| POST | `/api/shows/<id>/merge` | `{"from": id}` | Change. The show keeps its rating, notes and cover; the other show's go on its first entry when they differ; "with" names are joined |
| POST | `/api/progress` | `{"show_id", "set": [{"entry_id", "watched"}]}` | Change |
| PATCH | `/api/entries/<id>` | any of `counted, link, rating, notes` | Change |
| POST | `/api/entries/<id>/move` | `{"to": show_id \| "new"}` | Change. Moving a show's last entry on the list carries that show's fields over, as merge does |
| POST | `/api/entries/<id>/match` | `{"media_id"}` or `{"search"}` or `{"ok": true}` or `{"auto": true}` | Change |
| POST | `/api/undo` | `{"event_id"?}` | Change (event = the undone one, `undoable: false`) |
| GET | `/api/events` | `since=<t>&type=anime\|manga` | `[Event]` (all sources, newest last) |
| GET | `/api/media/<id>` | `info=1` fetches info now if stale | `Media` |
| POST | `/api/import` | `{"format": "mal"\|"animeplanet", "text"}` (MAL `.gz` is unzipped by the page) | `{"added", "merged", "skipped", "wont", "events", "note"}` |
| GET | `/api/export.xlsx` | `type=anime\|manga` | xlsx download, 1.x sheet columns |
| POST | `/api/update/rollback` | | `{ok}` then restart; 409 `{error}` when there is no `.update-backup`, an update is already running, or a restart for one is on its way |
| POST | `/api/migrate` | `{"folder"}` (bring in an older Animus folder) | `MigrationReport`. Not kept for `/api/status`, unless it is "Try again" for a failed first-start migration of that folder |

Kept from 1.x (same shapes unless noted): `GET /api/settings`, `PUT /api/settings` (same keys and validation; also `layout`, `titleLang` are now saved server-side too), `GET /api/random`, `GET /api/discover`, `GET /api/calendar`, `GET /api/find`, `GET /api/img?url=`, `GET /api/cover?media=<id>` (was `?name=`), `GET /api/mascots`, `GET /assets/<file>`, `GET /api/about`, `GET /api/update`, `POST /api/update/check`, `POST /api/update/apply` (409 while another apply or rollback runs, or its restart is on its way), `GET /api/changelog`, `GET /api/friends`, `POST /api/friends/remove`, `GET /api/relay`, `POST /api/relay/share|follow|sync`, `GET /api/recs/export`, `POST /api/recs/import`, `GET /api/backup` (zip now holds `animus.db` + `about.txt`), `POST /api/restore` (accepts a 2.0 or a 1.x backup), `GET /api/manga/browse`, `GET /api/manga/random`.
Gone: `/api/items`, `/api/known`, `/api/seasons`, `/api/info`, `/api/history*`, `/api/rename`, `/api/match/ok`, `/api/cover` POST, `/api/search`, `/api/manga/items|known|search|pick|rename` (replaced above).

`Resolve` = `{"running": bool, "phase": str, "done": int, "total": int, "error": str}` (1.x phases: "Finding your shows", "Linking seasons", "Getting details"; manga adds "Finding your manga").
`MigrationReport` = `{"from": dir, "at": t, "shows": n, "entries": n, "rows": n, "manga": n, "events": n, "friends": n, "unmatched": n, "ok": bool, "error": str | null, "notes": [str]}`.

Static: `/` and `/index.html` → `web/index.html`; `/web/...` → files under `web/` (path traversal refused, correct MIME, `text/javascript` for `.js`, `Cache-Control: no-cache`).

## Page modules (`web/`)

```
web/index.html                 shell; pre-paint look/theme script; <script type=module src=/web/js/app.js>
web/vendor/preact-htm.js       copy of htm@3.1.1 preact standalone (exports html, render, Component, hooks)
web/styles/tokens.css          1.x tokens (CSS lines 9-117)
web/styles/base.css            shared components (buttons, pills, glass, tabs pill, dropdown, modal, toast, tooltips)
web/styles/looks.css           paper / neon / retro
web/styles/<view>.css          one per view
web/js/api.js                  one exported async function per endpoint; throws Error(message) on {error}
web/js/store.js                state + actions (below)
web/js/model.js                pure logic (below); no DOM
web/js/links.js                watchUrl(template, n), toTemplate(url, n), siteSearch(site, q) (1.x logic)
web/js/ui/*.js                 shared widgets: Dropdown, BigMenu, Modal, Prompt (async ask({title, label, value, hint}) -> string|null),
                               Confirm (async confirmAsk(text) -> bool), Toast (toast(text, {undo, error})), Tabs (jelly pill), Icon
web/js/views/*.js              list, card, opened, add, matches, discover, calendar, stats, friends, mangadiscover, gear
web/js/theme.js, mascot.js, shortcuts.js
web/js/app.js                  shell: top bar, Anime | Manga | Friends, sub-tabs, routing, mounts views
web/tests/*.test.mjs           node --test
```

`model.js` exports (pure, tested with `tests/fixtures/status_cases.json`):
```js
status(show, media) -> 'watching'|'caught'|'plan'|'upcoming'|'hold'|'finished'|'dropped'
view(show, media) -> {status, cur, pos, airing, behind, upcoming, extras, next, seasons}   // memoised per show object
  // pos: {season, seasons, ep, total, more, overall, overallTotal, title} or {single, ep, total, title}
  // next: {entry, season, ep} for the ▶ button / ✓, or null
posText(v, mode, type) -> string            // 'season' | 'overall'; manga: "Ch 12 / 224"
stepSets(show, media, d) -> [{entry_id, watched}]          // + / − and ✓
setPosSets(show, media, n, mode) -> [{entry_id, watched}]  // typed episode/chapter box
seasonJumpSets(show, media, season) -> [{entry_id, watched}]
finishSets(show, media) -> [{entry_id, watched}]
tabOf(show, media) / inTab(show, media, tab)
STATUS_LABELS = {anime: {...}, manga: {...}}
```

`store.js`:
```js
export const store   // {settings, library: {anime: {shows: Map(id->Show), order: [id]}, manga: {...}}, media: Map(id->Media), resolve, events}
subscribe(fn) -> unsubscribe
useStore(selector) -> value                         // hook; re-renders only when selector result changes (===)
useShow(id) -> Show                                 // per-card subscription
load(type) ; applyChange(change) ; act(promise)     // act: awaits an api call, applies its Change, shows the toast with Undo when event.undoable
progress(showId, sets)                              // optimistic: updates the show locally, then applies the server Change
undo()
```
