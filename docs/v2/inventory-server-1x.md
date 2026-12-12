# Animus Obscurus 1.6.1: behavior inventory for the 2.0 rebuild

This covers `/mnt/Work/Projects/anime-list/server.py` (2476 lines, `VERSION = "1.6.1"` at L9) with the uncommitted `git diff` included, plus the relay, packaging, docs and data files. Line numbers refer to server.py unless another file is named. I changed no files.

**What the uncommitted diff changes:**
- **`gql()` (L182-221):** gains `background=False, cost=1` arguments and makes 3 tries in the foreground or 6 in the background.
- **Shared limit state:** a `limit_state` dict (L179) is read from the `X-RateLimit-*` headers by `note_limit()` (L224-233). A 429 now makes every caller wait, not just the one that got it.
- **Foreground fail-fast:** a foreground call that would have to wait more than 15 s raises `RuntimeError("AniList is busy, try again in a minute")`.
- **New constants:** `RESERVE = 10` (L177) and `BATCH_MAX = 12` (L178).
- **`gql_batch()` (L1490-1507):** batch size is capped at 12, and it calls `gql(..., background=True, cost=len(chunk))`.

---

## 0. Startup, server and shared plumbing

- **Main block, L2462-2476:**
  - The port is the first argv entry that doesn't start with `--` (default **8765**), and the server binds **127.0.0.1** only.
  - It calls `ensure_list()`, builds `SERVER = Server(...)`, then starts 4 daemon threads: `update_loop`, `relay_loop`, `resolve_loop` and `manga_loop`.
  - It prints `Animus Obscurus is running on http://127.0.0.1:{port}  (close this window to stop it)`.
  - `--open` calls `webbrowser.open`. After `serve_forever()` returns, it runs `relaunch()` if `RESTART` is set.
- **`Server(ThreadingHTTPServer)`, L2454-2459:** `handle_error` swallows `ConnectionError` (the browser closed the socket).
- **`Handler`, L2026:**
  - `log_message` is silenced (L2027).
  - `send()` (L2030) writes a JSON or bytes body with `Cache-Control: no-store`.
  - `send_image()` (L2039-2056) sets an ETag of `"sha1(data)"`, answers a matching `If-None-Match` with 304, and uses `Cache-Control: no-cache`. It can add extra headers.
  - `body_json()` (L2058) returns `{}` for an empty body.
  - There is no `do_DELETE`, so DELETE gets the stdlib's 501.
- **`ensure_list()`, L39-46:** if `data/Anime Watch List.xlsx` is missing, it copies `template/Anime Watch List.xlsx` and writes `settings.json` as `{"search": ""}` if that file is missing too.
- **Global TLS, L1347-1356:** `https_context()` loads `EXTRA_ROOTS` on top of the default context. `urllib.request.install_opener(...)` runs **at import time**, so every urllib call (AniList, Jikan, Kitsu, GitHub, relay, cover images) uses it. See section 5.
- **`run.sh`:** a Linux launcher that runs `python3 server.py 8765` and opens the browser with `xdg-open` after 1 s.

### Locks (keep the same ordering in 2.0)

| Lock | Guards |
|---|---|
| `cover_lock` (L155) | covers.json |
| `seasons_lock` (L156) | seasons.json. `seasons_for` holds it while it calls `cover_for` (which takes `cover_lock`) and does network calls, so the order is seasons → cover. |
| `rate_lock` (L170) | `next_slot`, `limit_state` |
| `info_lock` (L448) | info.json and also `rating_queue` / `rating_worker` |
| `jikan_lock` (L449) | serialises Jikan calls |
| `kitsu_lock` (L496) | serialises Kitsu calls |
| `discover_lock` (L853) | discover.json |
| `cal_lock` (L948) | calendar.json |
| `history_lock` (L993) | history.json |
| `update_lock` (L1056) | `check_update` |
| `friends_lock` (L1207) | friends.json |
| `manga_lock` (L1762) | manga.json |

---

## 1. HTTP routes

Routes are matched in this order. Exact `==` matches **break when a query string is present**. Prefix matches use `startswith`, so for example `/api/coverX` also hits `/api/cover`.

### GET (`do_GET`, L2097-2266)

| # | Line | Path | Input | Response | Calls |
|---|---|---|---|---|---|
| 1 | 2098 | `/api/manga/*` prefix | see the manga table | | `manga_route("GET")` |
| 2 | 2100 | `/api/items` (exact) | none | `[item,...]`; item = `{name, progress, status, notes, cover, links, rating, pinned(bool), rec(bool), with}` | `read_items()` |
| 3 | 2102 | `/api/settings` | none | settings dict, or `{"search": ""}` if the file is missing | `read_settings()` L31 |
| 4 | 2104 | `/api/random` prefix | `kind` ∈ RANDOM_KINDS (default `anything`); `n` clamped 1..12 (default 6) | `{"shows":[show]}`; 400 `bad request` on a bad kind or int; 503 `{error}` on other errors | `random_picks` L922 |
| 5 | 2116 | `/api/discover` prefix | `season` (upper-cased) ∈ WINTER/SPRING/SUMMER/FALL; `year` int in 1960..2100 | `{"at", "shows":[show]}`; 400 `bad season`; 503 | `discover` L878 |
| 6 | 2128 | `/api/calendar` prefix | `start` int with 1e9 < start < 4e9; `days` 1..8 (default 7) | `{"at", "items":[row]}`; 400 `bad range`; 503 | `calendar` L951 |
| 7 | 2139 | `/api/history` (exact) | none | the history.json list, or `[]` if it is missing or invalid | reads HISTORY_DB |
| 8 | 2145 | `/api/changelog` | none | `text/plain; charset=utf-8`: the title chunk plus the newest 5 `## ` sections; 404 `no changelog` | `changelog_text` L1185, `changelog_file` L1197 (CHANGELOG.md first, then CHANGELOG.txt); `CHANGELOG_SHOWN = 5` L1194 |
| 9 | 2148 | `/api/about` | none | `{"version": VERSION}` | |
| 10 | 2150 | `/api/update` | none | `update_info()`: `{current, latest, available, notes, auto, checked(int), error}` | L1087 |
| 11 | 2152 | `/api/find` prefix | `kind` ∈ anime/manga (otherwise 400); `q` | list (≤20) of `{id, title, ro, jp, format, status, year, count (episodes or chapters), volumes, country, genres[:4], adult, desc, cover(medium)}`; 503 | `find_titles` L2007 |
| 12 | 2161 | `/api/search` prefix | `q` | list (≤8) of `{id, format, year, title, cover(medium)}`; 503 | `search_titles` L831 |
| 13 | 2167 | `/api/ids` | none | sorted int list: the AniList ids of every name on the list (cover `id`, or the `file` stem) **plus every season part id** from seasons.json | `load_covers`, SEASONS_DB |
| 14 | 2181 | `/api/friends` | none | `[{from, at, items, live: bool(code)}]` | `load_friends` |
| 15 | 2184 | `/api/relay` | none | `relay_status()`: `{ready, sharing, me, code: "animus:<id>" or "", error, pushed}` | L1400 |
| 16 | 2186 | `/api/recs/export` | none | the JSON doc (indent 1) with `Content-Disposition: attachment; filename="animus-recs-{safe}.json"`; `safe` = `me` with non-`[\w-]` runs turned into `-`, or `friend` | `export_recs` L1233 |
| 17 | 2197 | `/api/backup` | none | zip with `Content-Disposition: attachment; filename="animus-backup-YYYY-MM-DD.zip"` | `make_backup` L1700 |
| 18 | 2206 | `/api/known` | none | `known()`: see below | L1671 |
| 19 | 2208 | `/api/cover` prefix | `name` | JPEG through `send_image`, always `image/jpeg`, with header `X-Match: <match ascii-replaced>`; 404 `no cover` / `cover unavailable` | `cover_for` (can do a foreground AniList lookup), `ensure_image` |
| 20 | 2219 | `/api/seasons` prefix | `name` | `{"seasons": [...] or null}`; 503 | `seasons_for` L772 |
| 21 | 2226 | `/api/info` prefix | `name` | `{"info": ent or null}`; 503 | `info_for` L646 |
| 22 | 2233 | `/api/img` prefix | `url` (http(s) only) | image bytes with the stored content type and an ETag; 404 `{error}` | `image_for` L806 |
| 23 | 2242 | `/api/mascots` | none | sorted filenames in `assets/` ending in `MASCOT_EXTS` (L12: png/webp/gif/jpg/jpeg); falls back to `["mascot.svg"]` if that file exists | |
| 24 | 2248 | `/assets/<name>` | none | only the basename is used (stops path traversal); must have an `image/*` mimetype and exist; `Cache-Control: no-cache` | |
| 25 | 2263 | `/` or `/index.html` | none | index.html as `text/html; charset=utf-8` | |
| | 2266 | anything else | | 404 `{"error":"not found"}` | |

**`known()` shape (L1683-1697):**

```
{
  "seasons": {name: seasons[]},            // only when the entry's v == SEASONS_V
  "rel":     {name: [ids]},
  "info":    {name: info_ent},              // only when "titles" is in the entry
  "match":   {name: {id, match, fmt, year, conf,
                     manual: bool(manual or search),
                     ok: bool(ok), none: not file}},
  "resolve": {running, phase, done, total, error}   // resolve_state without "wake"
}
```

It is built only for names on the sheet that have a covers.json entry.

### POST (`do_POST`, L2268-2380)

| Line | Path | Body | Response | Behavior |
|---|---|---|---|---|
| 2269 | `/api/manga/*` | | | `manga_route("POST")` |
| 2272 | `/api/rename` | `{from, to}` | `{"ok":true}`; 400 `{error}` | For covers.json, then seasons.json (each under its lock, sequential, not nested): pop `from`. `keep` is computed from the cover entry only: `(manual or search or ok) and file`. If `keep`, the entry is stored under `to` in both files; otherwise it is dropped in both (re-resolved). Wakes `resolve_state`. If covers.json is missing, `keep` stays False. |
| 2297 | `/api/history/import` | `{events:[...], replace:[names]}` | `{"ok", "count"}` | `import_history` L996 |
| 2304 | `/api/match/ok` | `{name}` | `{"ok"}` | Sets `covers[name]["ok"] = True` ("Looks right" in Check matches). |
| 2315 | `/api/relay/share` | `{on, reset}` | `relay_status()` | `relay_set_sharing(bool(on), bool(reset))` |
| 2315 | `/api/relay/follow` | `{code}` | `{from, count}` | `relay_follow` |
| 2315 | `/api/relay/sync` | none | `{updated, problems:[str]}` | `relay_push()` then `relay_refresh()` |
| 2329 | `/api/recs/import` | a recs doc (≤5,000,000 bytes, otherwise 400 `that file is too big`) | `{from, count}` | `import_recs(doc)` |
| 2329 | `/api/friends/remove` | `{from}` | `{"ok"}` | Pops the exact key under `friends_lock` and rewrites friends.json. |
| 2346 | `/api/update/check` | none | `update_info()` | `check_update()` |
| 2346 | `/api/update/apply` | none | `{ok, version}`, or 400 `{error}` | `apply_update()` then `restart_soon()` |
| 2356 | `/api/restore` | raw zip bytes (≤20,000,000, otherwise 400 `that file is too big to be a backup`) | `{ok, count}` | `restore_backup` |
| 2365 | `/api/cover` | `{name, search?, id?}` | `{"match"}`; 404 `no AniList match` if no file; 400 on error | Under `cover_lock`: `fetch_cover(name, search.strip() or None, id)`, saved to covers.json; then `forget_seasons(name)`. Does **not** wake the resolver. |
| | anything else | | 404 | |

### PUT (`do_PUT`, L2382-2451)

- **`/api/manga/*`:** goes to `manga_route("PUT")`.
- **`/api/settings` (L2387-2420)** merges only the keys present in the body:
  - `search`: stripped, must be an http(s) URL or empty.
  - `msearch`: the manga site's search URL with `{q}`; same check.
  - `me`: stripped, max 40 chars; also wakes the relay loop.
  - `autoupdate`: bool.
  - `theme`: `null`, or `{title[:200], h: float % 360, s: clamped 0..100}`; `art` is kept only if it starts with `/api/` (max 1000 chars).
  - `look`: one of `paper`/`neon`/`retro`, else `""`.
  - `lookPick`: bool.
  - It writes the file directly (not through `write_settings`). Response `{"ok"}`, or 400.
- **`/api/items` (L2421-2451):**
  - The body is either a list, or `{items, imported:[names]}`.
  - Each item is cleaned: name stripped (empty names are dropped); progress stripped; status checked against STATUS_LABELS (default `not started`); notes, cover and links stripped; `rating` through `clean_rating`; `pinned` and `rec` as bool; `with` stripped to 80 chars.
  - It reads the old items, calls `write_items`, wakes the relay and resolver, and runs `log_history(old, items, imported)` (errors there are ignored).
  - Response `{"ok", "count"}`.
- Anything else: 404.

### `manga_route` (L2061-2095)

`q` is a dict of the first value of each query parameter. A `ValueError` gives 400 `bad request`. Any other exception gives 503 on GET and 400 otherwise, with `{error: str(e)}`. Unmatched paths give 404.

| Method | Path | Input | Response | Calls |
|---|---|---|---|---|
| GET | `/api/manga/items` | none | item list (from the manga sheet) | `manga_items` L1774 |
| PUT | `/api/manga/items` | list body | `{ok, count}` | `manga_save_items` L1971 |
| GET | `/api/manga/known` | none | `{"info": {name: manga_entry}, "resolve": {running, done, total, error}}` | `manga_known` L1882 |
| GET | `/api/manga/search` | `q` | ≤8 `{id, format, year, title, cover}` | `manga_search` L1900 |
| GET | `/api/manga/browse` | `sort` ∈ MANGA_SORTS (default trending), `origin` ∈ {JP, KR, CN, ""}, `genre` ∈ MANGA_GENRES or "", `search[:80]`, `page` clamped 1..40 | `{"shows":[manga_entry], "more": bool}`; 400 on a bad enum | `manga_browse` L1921 |
| GET | `/api/manga/random` | `kind` ∈ MANGA_RANDOM; `n` clamped 1..12 (default 6) | `{"shows":[manga_entry]}` | `manga_random` L1952 |
| POST | `/api/manga/pick` | `{name, id}` | manga_entry (`manual=True`) | `manga_pick` L1890 |
| POST | `/api/manga/rename` | `{from, to}` | `{ok}` | `manga_rename` L1990 |

Client usage (index.html) confirms all of these routes. The relay calls go through `fetch("/api/relay/"+path, POST)` (index.html L1319). The items PUT sends `{items, imported}` on import (index.html L878-880).

---

## 2. Data files

All paths are under `ROOT/data/`.

### `Anime Watch List.xlsx` (`XLSX`, L13)

- **Layout:**
  - Sheet `xl/worksheets/sheet1.xml` (L14). Shared strings `xl/sharedStrings.xml` (L15). Namespace L16.
  - Row 1 is a link (A1 = shared string 0, `https://fmhy.net/video#anime-streaming`). Row 2 holds the headers (A2 = shared string `NAME`). Data starts at `FIRST_ROW = 3` (L20).
- **Columns and cell styles (`STYLES`, L21):** A=6, B=6, C=7, D–J=8. Only these columns are read; K and beyond are ignored.
- **Headers (`HEADERS`, L22):** A NAME, B "Season / Episode", C "Status", D "Notes", E "Cover URL", F "Watch Links", G "Rating", H "Pinned", I "Recommended", J "Watch With".
- **Status values (L25-28):** `STATUS_LABELS` maps ids `not started|started|on hold|finished|dropped` to `Not started|Started|On hold|Finished|Dropped`. `FROM_SHEET` is the reverse, plus the legacy spellings `comepleted` and `completed` → finished.
- **`read_items(path)`, L58-103:**
  - Handles shared-string (`t="s"`), `inlineStr` and plain `<v>` cells. Blank names are skipped.
  - Progress `0` or `0.0` becomes `""`.
  - An unknown or legacy status (`x`, blank) becomes `started` if there is progress, else `not started`.
  - `rating = clean_rating(G)` (L49: an int 1..10 as text, else `""`).
  - `pinned` = H is `yes`; `rec` = I is `yes`; `with` = J.
- **`write_items(items, path, headers)`, L114-150:**
  - Rebuilds `<sheetData>`, keeping rows 1-2 (the `head`) and rewriting their header cells for the columns in `headers` (style s=4, inlineStr).
  - Empty progress is written as numeric `<v>0</v>`. Other cells are inlineStr with `xml:space="preserve"`; empty cells are just a style.
  - H and I are written as `yes` or blank.
  - It rewrites the data-validation `sqref` to `C3:C{max(last,1000)}` and `formula1` to the status list.
  - It writes a temp file, copies the old file to `.bak`, then `os.replace`. Example `.bak` files exist in data/.
- **Example row 6:** `Frieren: Beyond Journey's End | S1 E14 | Started | "Slow, gentle, gorgeous. Best watched one episode at a time." | | | 10 | yes | yes |`.
- **Progress formats seen:** `S1 E14`, `S3`, `Movie` (`resolve_all` turns progress `movie` into kind `MOVIE`, L1632), `0`/blank. Progress is parsed client-side (`parseProg` in index.html).
- **Other example rows:** `Your Name. | Movie | Finished | G=9 | I=yes | J=Alex`.

### `Manga List.xlsx` (`MANGA_XLSX`, L1756)

- It uses the same reader and writer as the anime sheet, created from the anime template by `ensure_manga()` L1767, which copies it and runs `write_items([], ..., MANGA_HEADERS)`.
- **Headers (`MANGA_HEADERS`, L1758):** A NAME, B **"Chapter"**, C Status, D Notes, E Cover URL, F **"Read Link"**, G Rating, H Pinned. I and J are left out of the header rewrite (they stay as the template's blank s=5 cells), and I and J data are always written blank.
- The current file has headers only and no data rows.

### `settings.json` (`SETTINGS`, L18)

- **Read by** `read_settings` (default `{"search": ""}`). **Written by** `write_settings` L1290, `PUT /api/settings`, `ensure_list` and `restore_backup`.
- **Keys:**
  - `search`: the streaming-site search URL. `DEFAULT_SEARCH = ""` (L19).
  - `msearch`: the manga site URL.
  - `me`: display name.
  - `autoupdate`: default True.
  - `theme`: `{title, h, s, art}`.
  - `look`, `lookPick`, `share`.
  - `relay_id`, `relay_key`: secrets.
  - `relay`: relay URL override.
- **Real example:**

```json
{"search":"","me":"Demo","autoupdate":false,"theme":{"title":"Spy x Family","h":213.63980568265552,"s":56.0,"art":"/api/img?url=https%3A%2F%2Fs4.anilist.co%2F...%2Fbx140960-Kb6R5nYQfjmP.jpg"},"share":false,"look":"","lookPick":false}
```

### `covers/covers.json` (`COVER_DB`, L154) and `covers/` (`COVERS`, L153)

- **Shape:** list name → entry. 19 entries now.
- **Matched entry** (`cover_entry`, L378):

```json
"Frieren: Beyond Journey's End": {"file":"154587.jpg","id":154587,"url":"https://s4.anilist.co/.../bx154587-qQTzQnEJJ3oB.jpg","match":"Frieren: Beyond Journey’s End","fmt":"TV","year":2023,"conf":1.0,"search":"","manual":false,"v":4}
```

  The `coverImage{large}` URLs AniList returns contain `/medium/`.
- **No-match entry** (`no_match`, L386): `"qqqzzzxxyy": {"file":null,"match":"","search":"","at":1793853700.08,"v":4}`.
- **Manual entry:** `"Initial D 1st Stage": {... "manual":true, "v":2}`.
- **Other flags:** `ok: true` (set by `/api/match/ok`). Legacy entries without `id` get it from the `file` stem in `load_covers` (L248-251, copies before 1.4.2).
- **Read by:** `load_covers` L242 (used by `cover_for`, `known`, `/api/ids`, `resolve_all`, `/api/match/ok`, `/api/rename`).
- **Written by:** `save_covers` L236 (creates the folder), `cover_for`, `POST /api/cover`, `resolve_matches`, `/api/match/ok`, `/api/rename`.
- **Image files:**
  - `covers/<anilistId>.jpg` is downloaded lazily by `ensure_image` L390 (from `ent.url`, or `ID_QUERY` if there is none; browser UA; timeout 15).
  - `covers/u-<sha1(url)>` plus `u-<sha1>.type` (the content type) are written by `image_for` L806 for user-supplied URLs. They must be `image/*`, are capped at 15,000,000 bytes, and are cached forever.
- **Constants:** `MATCH_V = 4` (L274), `NEG_RETRY = 24h` (L281).

### `seasons.json` (`SEASONS_DB`, L164)

- **Shape:** list name → `{at, v, seasons, rel}`.
- **Real example:**

```json
"Black Clover Season 2": {"at":1797082718.28,"v":4,"seasons":[
  {"n":1,"title":"Black Clover","ro":"Black Clover","jp":"ブラッククローバー","parts":[{"id":97940,"episodes":170}],"next":null,"cover":"https://...bx97940-fyh8o7gNbha0.png","episodes":170,"airing":false},
  {"n":2,"title":"Black Clover Season 2","ro":"Black Clover 2nd Season","jp":"ブラッククローバー 第2期","parts":[{"id":195604,"episodes":10}],"next":{"episode":11,"at":1797084000},"cover":"...","episodes":10,"airing":true}],
 "rel":[97940]}
```

  Entries with more than one part include Spy x Family, The Apothecary Diaries Season 3 and Ascendance of a Bookworm.
- **Constants:** `SEASONS_V = 4` (L165), `AIRING_TTL = 3h` (L166), `SEASONS_TTL = 24h` (L167).
- **Freshness (`seasons_fresh`, L762-769):**
  - Stale if `v` differs, if any season lacks `cover`, or if an airing season lacks `next`.
  - Stale if any `next.at` is already in the past.
  - Otherwise fresh while younger than 3h (if any season is airing; a missing `airing` key counts as airing) or 24h.
- **Read and written by:** `seasons_for` L772, `forget_seasons` L794, `resolve_seasons` (merges every 50), `resolve_all` (read), `known`, `/api/ids`, `cover_url_for` L1218, `/api/rename`.

### `info.json` (`INFO_DB`, L445)

- **Shape:** str(AniList id) → entry.
- **Real example:**

```json
"195516": {"at":1797082722.50,"format":"TV","status":"RELEASING","start":{"year":2026,"month":10,"day":2},"year":2026,"rating":"PG-13","ratingText":"PG-13 - Teens 13 or older","mal":61987,"adult":false,"rated":true,"desc":"In the aftermath of ...…","al_score":85,"titles":{"en":"The Apothecary Diaries Season 3","ro":"Kusuriya no Hitorigoto 3rd Season","jp":"薬屋のひとりごと 第3期"},"uncensored":false,"tags":["Drama","Mystery","Medicine",...],"rating_src":"kitsu"}
```

- **Other keys:** `rating_try` (time of the last failed rating fetch), `mal_score`, `mal_rank`, `mal_pop`. Legacy `partial` is handled in `info_for` L654-660: `partial is False` → `rated = True`, otherwise the entry is refetched.
- **Constants:** `INFO_TTL = 30 days` (L446), `UNRELEASED_TTL = 12h` for `NOT_YET_RELEASED` (L447).
- **Staleness (`info_stale`, L617-619):** stale if the entry is missing, if it lacks any of `format`, `desc`, `al_score`, `titles` or `status`, or if it is past its TTL.
- **Built by** `info_from` L629-643:
  - Tags are those with rank ≥60 and no spoiler flag, sorted by rank, top 8, merged after `genres` and de-duplicated.
  - `uncensored` = any title or synonym matches `uncensor|unrated` (L452).
  - `rated` starts True when there is no `idMal`.
  - `desc` goes through `tidy_description` L856 (removes tags, `<br>` becomes a space, cut to about 420 chars ending in `…`).
- **`keep_mal` L622:** a refreshed entry keeps `rating`, `ratingText`, `rated`, `rating_src`, `mal_score`, `mal_rank` and `mal_pop` when the old entry was `rated` and has the same `mal`.
- **Read and written by:** `load_info` / `save_info`, `info_for`, `fetch_rating`, `want_rating`, `resolve_info`, `export_recs`, `known`, `resolve_all`.

### `discover.json` (`DISCOVER_DB`, L846)

- **Shape:** `"FALL-2026": {"at", "shows":[show]}`.
- **Show** (`show_from`, L866):

```json
{"id":195539,"title":"Cyberpunk: Edgerunners 2","ro":"...","jp":"サイバーパンク: エッジランナーズ2","format":"ONA","episodes":10,"duration":28,"status":"FINISHED","score":83,"popularity":116324,"genres":["Action","Drama","Sci-Fi"],"studio":"TRIGGER","cover":".../large/bx195539-4LdfmKIHzuxr.png","desc":"…","start":{"year":2026,"month":10,"day":20},"next":null}
```

- **TTL (L889):** 3h when `year*4 + seasonIndex >= curYear*4 + (month-1)//3 - 1` (the current or previous season), otherwise 7 days.
- Entries are also refetched when the first show lacks `ro`. If AniList is down, the stale copy is returned. Pages 1-4 of 50.

### `calendar.json` (`CAL_DB`, L944)

- **Shape:** `"1792990800-7": {"at", "items":[row]}`; the key is `{start}-{days}`.
- **Row:**

```json
{"id":207191,"title":"Hello, I am a Witch...","ro":"Doumo, ...","jp":"…","cover":"...","at":1793017800,"ep":4,"eps":12,"format":"TV","pop":28390}
```

- **TTL (L962):** 1h if the window ends in the future, otherwise 30 days. Entries are refetched when the first item lacks `ro`.
- Entries older than 60 days are pruned on write (L984). The stale copy is used on failure.
- Adult shows and formats outside TV/TV_SHORT/MOVIE/ONA/OVA are dropped. Up to 10 pages.

### `history.json` (`HISTORY_DB`, L992)

- **Shape:** a list of events `{"t":1793428675,"name":"ONE PIECE","from":"S1 E1","to":"S1 E453","was":"started","status":"started"}`. 31 entries now.
- Capped at 30,000 (keeps the last). See section 6.

### `friends.json` (`FRIENDS`, L1206)

- **Shape:** `{who: {"at", "items":[{name,id,year,rating,cover}], "code"?: relayId}}`. Currently `{}`.
- **Read and written by:** `load_friends`, `import_recs`, `/api/friends/remove`, `restore_backup`, `relay_refresh`.

### `manga.json` (`MANGA_DB`, L1757)

- **Shape:** list name → `manga_entry` (L1779).
- **Real example:**

```json
"Vinland Saga": {"id":30642,"title":"Vinland Saga","ro":"Vinland Saga","jp":"ヴィンランド・サガ","format":"MANGA","status":"FINISHED","chapters":224,"volumes":29,"country":"JP","score":90,"pop":140402,"genres":["Action","Adventure","Drama"],"desc":"…","cover":".../large/bx30642-0mjRDkf4THpo.jpg","year":2005,"url":"https://anilist.co/manga/30642","manual":true,"at":1793851404.74,"v":1}
```

- **No-match entry:** `{"id":null,"at","v":1}`.
- **Constants:** `MANGA_V = 1` (L1761).
- **Staleness (`manga_stale`, L1805):** stale if `v` differs, or if the entry is older than 12h when the status is RELEASING, NOT_YET_RELEASED or HIATUS, otherwise 30 days.
- **`manga_needs_match` L1812:** true if there is no entry, or if it has no id, isn't manual, and is older than NEG_RETRY (24h).

### In-memory caches (not persisted)

| Cache | Line | Key | Limit / TTL |
|---|---|---|---|
| `search_cache` | L828 | lowercased q | FIFO, max 200 |
| `find_cache` | L2004 | (kind, q.lower()) | FIFO, max 200 |
| `manga_search_cache` | L1764 | | FIFO, max 200 |
| `manga_browse_cache` | L1918 | (sort, origin, genre, search, page) | 3h TTL, max 100 |
| `random_top` | L919 | highest anime id | 6h; fallback 220000 |
| `manga_top` | L1949 | highest manga id | 6h; fallback 150000 |
| `_same_series` | L328 | | `lru_cache` 50000 |

---

## 3. External APIs, rate limits, background workers

### AniList (`https://graphql.anilist.co`, POST JSON, `User-Agent: anime-list`, timeout 20)

**`gql(query, variables, key="Media", background=False, cost=1)`, L182-221:**
1. **Spacing:** global slots `ANILIST_GAP = 2.1 s` apart (`next_slot`, L171, L198).
2. **Hold time:** `hold = paused_until - now`. For **background** calls only: if `remaining` is known, `remaining - cost < RESERVE (10)`, and `reset > now`, then `hold = max(hold, reset - now + 1)`.
3. **While held:**
   - A foreground call raises `RuntimeError("AniList is busy, try again in a minute")` when `hold > 15`.
   - Otherwise the caller sleeps `min(hold, 5)` and checks again.
4. **Every response, including errors:** `note_limit(headers)` (L224) stores `X-RateLimit-Remaining` and `reset = X-RateLimit-Reset` (a unix timestamp), or `now + 60` when that header is missing.
5. **404 with `key=None` (batches):** returns `json.load(e).get("data") or {}`, so the other aliases are kept.
6. **429:** sets the shared `paused_until = max(old, now + Retry-After (default 5))` and retries. Other errors, or the last try, are re-raised.
7. **Tries:** 3 in the foreground, 6 in the background. Only `gql_batch` calls pass `background=True`.
8. **Return value:** `data[key]`, or all of `data` when `key` is None.

**`gql_batch(field, keys, size)`, L1490-1507:**
- Sends `query{a0:<field(k0)> a1:...}` with `size = min(size, BATCH_MAX = 12)` and `cost = len(chunk)`.
- On a 400 or 413 it halves the size and retries the same chunk.
- Returns `{key: data["a<j>"]}`, which can be None.

**Queries and their fields:**

| Name | Line | Query | Used by |
|---|---|---|---|
| `QUERY` | L157 | `Media(search:$s,type:ANIME){id format seasonYear startDate{year} title{romaji english} coverImage{large}}` | `fetch_cover` with a typed search |
| `ID_QUERY` | L158 | the same fields by `Media(id:$id,type:ANIME)` | `fetch_cover(media_id)`, `ensure_image` |
| `SEARCH_QUERY` | L159 | `Page(perPage:8){media(search,type:ANIME,sort:SEARCH_MATCH){id format seasonYear title{romaji english} coverImage{medium}}}` | `search_titles` |
| `SEASON_FIELDS` / `SEASON_QUERY` | L161-163 | `id format status episodes title{romaji english native} coverImage{large} nextAiringEpisode{episode airingAt} relations{edges{relationType node{id format title{romaji english}}}}` (`Media(id)` with no type) | `build_seasons`, `resolve_seasons` (batched) |
| `CAND_FIELDS` / `CAND_QUERY` | L272-273 | `id format seasonYear startDate{year} title{romaji english native} synonyms coverImage{large}`, `Page(perPage:8)` search ANIME SEARCH_MATCH | `fetch_cover` automatic matching; `resolve_matches` (batched with the term inlined via `json.dumps`, L1537) |
| `INFO_FIELDS` / `INFO_QUERY` | L442-444 | `id idMal format status isAdult seasonYear startDate{year month day} genres synonyms averageScore description(asHtml:false) title{romaji english native} tags{name rank isGeneralSpoiler isMediaSpoiler}` | `build_info`, `resolve_info` (batched) |
| `DISCOVER_QUERY` | L847-851 | `Page(page,perPage:50){pageInfo{hasNextPage} media(season,seasonYear,type:ANIME,isAdult:false,format_in:[TV,TV_SHORT,MOVIE,ONA,OVA],sort:POPULARITY_DESC){id format episodes duration status averageScore popularity genres description(asHtml:false) studios(isMain:true){nodes{name}} coverImage{extraLarge} title{romaji english native} startDate{year month day} nextAiringEpisode{episode airingAt}}}` | `discover` |
| `RANDOM_FIELDS` | L918 | the media field list sliced out of DISCOVER_QUERY | |
| Random top id | L927 | `{Media(type:ANIME,sort:ID_DESC){id}}` | `random_picks` |
| Random query | L931 | `Page(perPage:50){media(id_in:$ids,type:ANIME,isAdult:false,format_in:[TV,MOVIE],<filter>){RANDOM_FIELDS}}` | `random_picks` |
| `CAL_QUERY` | L945 | `Page(page,perPage:50){pageInfo{hasNextPage} airingSchedules(airingAt_greater:$from,airingAt_lesser:$to,sort:TIME){airingAt episode media{id format episodes isAdult popularity title{romaji english native} coverImage{large}}}}`; `from = start - 1`, `to = start + days*86400` | `calendar` |
| Cover URL lookup | L1228 | `Media(id){coverImage{large}}` | `cover_url_for` |
| `MANGA_FIELDS` | L1759 | `id format status chapters volumes isAdult countryOfOrigin averageScore popularity genres synonyms siteUrl description(asHtml:false) startDate{year month day} title{romaji english native} coverImage{large extraLarge}` | manga queries |
| Manga search | L1826 | Page(8) search MANGA SEARCH_MATCH with MANGA_FIELDS | resolver, batched |
| Manga refresh | L1855 | `Media(id){MANGA_FIELDS}` | resolver, batched |
| Manga pick | L1892 | `Media(id,type:MANGA){MANGA_FIELDS}` | `manga_pick` |
| Manga search box | L1905 | `Page(8){media(search,type:MANGA,isAdult:false,sort:SEARCH_MATCH){id format startDate{year} title{romaji english} coverImage{medium}}}` | `manga_search` |
| Manga browse | L1938 | `Page(page,perPage:24){pageInfo{hasNextPage}media(type:MANGA,isAdult:false,format:MANGA,sort:X[,countryOfOrigin][,genre][,search][,top: popularity_greater:5000][,new: status:RELEASING,popularity_greater:1500]){MANGA_FIELDS}}` | `manga_browse` |
| Manga random | L1956-1960 | top id via `{Media(type:MANGA,sort:ID_DESC){id}}`; then `id_in` with `format:MANGA` + filter | `manga_random` |
| `FIND_FIELDS` | L2002, L2013 | `id format status episodes chapters volumes isAdult countryOfOrigin genres description(asHtml:false) startDate{year} title{romaji english native} coverImage{medium}`; `Page(perPage:20)` search `type:ANIME` or `MANGA`, SEARCH_MATCH (adult **not** filtered) | `find_titles` |

**Random sampling (L910-940):**
- `RANDOM_KINDS` (L913): `anything` = (`popularity_greater:800`, 1500 ids), `known` = (`popularity_greater:20000`, 4000), `gems` = (`averageScore_greater:70,popularity_greater:2000,popularity_lesser:20000`, 3000).
- `MANGA_RANDOM` (L1947): `anything` = (`popularity_greater:500`, 2500), `known` = (`popularity_greater:15000`, 5000), `gems` = (`averageScore_greater:74,popularity_greater:1500,popularity_lesser:15000`, 4000).
- It samples ids from 1..top, makes up to 3 rounds until it has n+4 results, shuffles, and returns n+4 so the page can drop ones already on the list.

**Manga enums:**
- `MANGA_SORTS` L1914: trending→TRENDING_DESC, popular→POPULARITY_DESC, top→SCORE_DESC, new→START_DATE_DESC.
- `MANGA_ORIGINS` L1915: JP, KR, CN.
- `MANGA_GENRES` L1916: 18 genres.

### Jikan (MyAnimeList), L455-485

- **Request:** `GET https://api.jikan.moe/v4/anime/{mal_id}` with `User-Agent: anime-list`, timeout 6, holding `jikan_lock`, after a `JIKAN_GAP = 1.5 s` sleep.
- **Result:** `data` (the fields used are `rating`, `score`, `rank`, `popularity`). A 404 returns None.
- **Failures:**
  - A 429 pauses calls for `max(JIKAN_PAUSE = 30 min, Retry-After)`.
  - Any other HTTP, OSError or ValueError error pauses calls for 30 min.
  - Either way it raises `JikanDown`. While paused it raises `JikanDown("paused")`.
- **`RATINGS` (L451):** a prefix map `G `→G, `PG - `→PG, `PG-13`→PG-13, `R - 17`→R-17+, `R+`→R+, `Rx`→Rx.
- **`rating_code` (L488):** applies that map; with no match and `adult` set it returns `("Rx", "Adult (AniList)")`.

### Kitsu fallback, L495-527

- **Request:** `GET https://kitsu.io/api/edge/mappings?filter[externalSite]=myanimelist/anime&filter[externalId]=<mal>&include=item` with `Accept: application/vnd.api+json`, timeout 8, after a `KITSU_GAP = 0.6 s` sleep under `kitsu_lock`.
- **Mapping (`kitsu_text`, L499):** turns `ageRating` and `ageRatingGuide` into MAL-style text:
  - G → `G - All Ages`
  - PG → `PG-13 - Teens 13 or older` if the guide mentions "teen", else `PG - Children`
  - R → `R+ - Mild Nudity` if the guide mentions "nudity", else `R - 17+ (violence & profanity)`
  - R18 → `Rx - Hentai`

### Rating pipeline

- **`want_rating(id)`, L598:**
  - Skips the title if it has no info entry, if `mal_done` (L543: `rated` and (`mal_score` in the entry, or no mal id)), if it is already queued, if `rating_try` is younger than `RATING_RETRY = 24h` (L461), or if it is `rated` while Jikan is paused.
  - Otherwise it appends the id to `rating_queue` and starts the single `drain_ratings` thread (L585) if none is running.
  - Called from `info_for` and `resolve_info`.
- **`fetch_rating`, L548-582:**
  - Tries Jikan first.
  - If Jikan got nothing, the title isn't `rated` yet, and it has a mal id, it falls back to Kitsu.
  - If nothing was fetched and Jikan was only paused, it returns without saving anything (the title is queued again later).
  - If nothing was fetched otherwise, it sets `rating_try = now`.
  - On success it sets `rating`, `ratingText`, `rated=True` and `rating_src` (`mal` or `kitsu`). With a MAL source it also sets `mal_score`, `mal_rank` and `mal_pop`.
  - A Kitsu-rated entry with a MAL id is never `mal_done`, so it is queued again later for the MAL score.

### GitHub releases

`GET UPDATE_API` (L1053) defaults to `https://api.github.com/repos/Obscuratea/animus-obscurus/releases/latest` and is overridden by the env var `ANIMUS_UPDATE_API`. Headers: `Accept: application/vnd.github+json`, `User-Agent: animus-obscurus`. See section 5.

### Relay

Cloudflare Worker, see section 6. `RELAY_DEFAULT = "https://animus-relay.joshua-waguespack10.workers.dev"` (L1281). It is overridden by the env var `ANIMUS_RELAY`, then by the settings key `relay`.

### Image hosts

- `ensure_image` and `image_for` send `User-Agent: Mozilla/5.0 (X11; Linux x86_64)` with timeout 15.

### Background threads and their triggers

**`resolve_loop`, L1655-1668**
- **Triggers:** it sets its own event at start (so it runs at startup), waits on `resolve_state["wake"]` with a 3600 s timeout (hourly), then sleeps 4 s to let a burst of edits settle and clears the event.
- **Woken by:** `PUT /api/items` (L2444) and `POST /api/rename` (L2293). It is not woken by `POST /api/cover` or `/api/restore`.
- **State:** `resolve_state` (L1487) is `{running, phase, done, total, error, wake}`. This is the **"resolve" object reported by `/api/known`**, minus `wake`.
- **Phases:** "Finding your shows", "Linking seasons", "Getting details". `error` holds the last exception text; `running`, `phase`, `done` and `total` are reset in `finally`.
- **`resolve_all()`, L1630:**
  1. Read the items; kinds = `MOVIE` where progress is `movie`.
  2. `todo` = names where `needs_match` (L1510) is true; run `resolve_matches`.
  3. `matched` = names with a `file` and an `id`. Run `resolve_seasons` for those whose seasons entry is not `seasons_fresh`.
  4. Collect the unique ids whose info is stale and run `resolve_info`.
- **`needs_match`:** true for no entry. False if `manual` or `ok`. Otherwise, with no file: `cover_retry` (L421: not manual, and (`v != MATCH_V` or older than NEG_RETRY)). With a file: `v != MATCH_V`.
- **`resolve_matches`, L1535-1576:**
  - Each pending item is `[name, search_terms(split_year(name)[0]), term_index]`.
  - Works in groups of 20 names. The current terms (de-duplicated) go to `gql_batch(search, terms, 20)`.
  - **No candidates and more terms left:** advance the index and re-queue the name at the end of the pending list.
  - **No candidates at the last term:** keep the old entry if it had a file, otherwise `no_match()`.
  - **Candidates found:** `pick_candidate`. If the old entry had a file and a different id, and `replaces_old` is false, keep the old entry with `v = MATCH_V`, refreshing `fmt`, `year` and `conf` from the old pick's candidate if it is among today's results.
  - **Writing (under `cover_lock`):** names now `manual` or `ok` are skipped (picked by hand while the resolver was busy). Names whose id changed are collected in `moved`, and `forget_seasons` runs for them afterwards.
- **`replaces_old`, L1518-1532:**
  - False if the old pick isn't among today's candidates.
  - True if the new pick scores higher overall **and** has title similarity ≥ the old one's (the Frieren chibi-shorts case).
  - Otherwise false if the name contains MINOR_WORDS or MOVIE_WORDS.
  - Otherwise true only when the old pick's format is minor (SPECIAL/OVA/MUSIC/TV_SHORT) and the new one is TV, MOVIE or ONA.
- **`resolve_seasons`, L1579-1611:**
  - A breadth-first walk of up to 20 rounds, starting from the match ids. Each round fetches the missing nodes with `gql_batch(Media(id){SEASON_FIELDS}, missing, 25→12)`.
  - Next round's frontier = PREQUEL/SEQUEL edges whose node format is in SEASON_FORMATS or BRIDGE_FORMATS and passes `same_series`.
  - Then `build_seasons(id, nodes)` and `related_ids` run for each name. Any node still missing is fetched by `build_seasons` through **foreground** `gql`.
  - Per-name failures are printed. Results are merged into seasons.json every 50 names and at the last name.
- **`resolve_info`, L1614:** works in chunks of 40, through `gql_batch(Media(id){INFO_FIELDS}, chunk, 20→12)`. It writes `keep_mal({"at":now, **info_from(m)}, old)` and then calls `want_rating` for each id.

**`manga_loop`, L1866**
- Runs at start, then waits up to 3600 s, sleeps 3 s, and runs `resolve_manga`.
- **Woken by:** `manga_save_items`, `manga_rename` and `restore_backup` (when the backup has a manga sheet).
- **State:** `manga_state` (L1763) is `{wake, running, done, total, error}`.

**`relay_loop`, L1467**
- Sets its own event at start, then waits up to 1800 s. When woken it sleeps 15 s and clears the event.
- If there is no relay URL it skips the round. Otherwise it runs `relay_push()`, and `relay_refresh()` every 3h (`last_pull`).
- Exceptions go to `relay_state["err"]`.
- **Woken by:** `PUT /api/items` and `PUT /api/settings` when `me` is in the body.
- **State:** `relay_state` (L1283) is `{err, pushed, hash, wake}`.

**`update_loop`, L1094**
- Every hour: if `autoupdate` (default True) and more than `UPDATE_EVERY = 24h` since the last check, it runs `check_update()`.
- `update_state["at"]` starts at 0, so the first check happens at startup when auto-update is on.

**Other threads**
- `drain_ratings`: started on demand.
- `restart_soon`: a thread started after an update is applied.

---

## 4. Matching logic

### `split_year`, L284 / `YEAR_RE`, L278

`"Dororo (2019)"` → `("Dororo", 2019)`. It matches `(19xx|20xx)` inside `()` or `[]`, because AniList can't search by year. Every search path uses the base without the year (`search_terms(split_year(n)[0])`). The year is used again in scoring.

### `search_terms(name)`, L258-265

Returns this ordered list with duplicates and empties removed:
1. **`name`** as written.
2. **`loose`:** cuts `[:-–] (netflix|season N|sN)...` to the end (sheet names carry extras like `: Netflix`).
3. **`plain`:** removes `FORMAT_WORDS` (L268: `(the )?(ova|oav|oad|ona|special(s)|recap|movie(s)|film|tv series|tv)`), then empty `()`/`[]`, collapses spaces and strips ` :-–`. AniList returns nothing for "My Little Monster OVA"; the format words still steer the pick, because `score_candidate` sees the full name.
4. **`bare`:** removes everything from `SEASON_WORDS` (L255: `season N`, `Nth season`, `second..final season`, `part N`, `cour N`) to the end. "Haikyu!! Second Season" → "Haikyu!!"; the season is then picked by number.
5. **`unnumbered`:** `bare` without a trailing 1-2 digit number or ii/iii/iv. "Kamisama Kiss 2" is "Kamisama Kiss◎" on AniList.
6. **The text before the first `:`.**

`fetch_cover` (L414) tries the terms in order and uses the **first** term that returns any candidates. The resolver does the same, but batched and moving to the next term only when a term returns nothing.

### Helpers

- **`norm_title`, L290:** NFKC, lowercase, non-word runs to spaces, collapse.
- **`season_numbers`, L295-304:** tokens matching `\d{1,2}(st|nd|rd|th)?` (as an int string), or words in `ROMAN` (L280: ii..vi and second..fifth). "1" is removed. "86" also counts as a number.
- **`title_likeness(a, b)`, L307:** `difflib` ratio. If `b` starts with `a + " "`, the score is `max(r, .8 + .2*len(a)/len(b))` ("86" for "86 EIGHTY-SIX").

### `score_candidate(base, year, kind, cand, rank)`, L345-368

Returns `(score, sim)`.
1. **Compared name:** `n = norm_title(base with SAID_ANY words removed)`, falling back to the plain normalized base. "Toradora! OVA" is compared as "Toradora!". `SAID` (L341): OVA = `ova|oad|oav`, SPECIAL = `specials?`, MUSIC = `music|pv`.
2. **Titles:** english, romaji, native and all synonyms. `sim` = the best `title_likeness`, and `best` = that title.
3. **Rank:** `s = sim - .03*rank` (the AniList result order).
4. **Format:**
   - If `kind` is given (`MOVIE` from progress `movie`, or `MANGA`): +.15 if the format equals it, else −.1.
   - Else if `MOVIE_WORDS` (L277: `movie|film|gekijouban`) is in the base: +.12 if MOVIE.
   - Else if `MINOR_WORDS` (L276: `ova|oad|specials?|recap|shorts?|chibi|pilot|mini|music|pv|omake|picture drama`) is in the base: +.05 if the format is in `MINOR_FORMATS` (L275: SPECIAL, OVA, MUSIC, TV_SHORT). Then, if `SAID_ANY` matches: +.1 if the format is the one the name asks for ("Toradora! OVA" gets the OVA, not the special), 0 for another minor format, −.08 for a non-minor format.
   - Else `FORMAT_PRIOR` (L279): TV +.1, MOVIE +.06, ONA +.06, TV_SHORT −.05, OVA −.1, SPECIAL −.15, MUSIC −.2. A plain name means the show itself.
5. **Season numbers** (base vs `best`): if either has any, +.06 when they are equal, −.12 when the name has numbers the title lacks, −.06 otherwise.
6. **Year:** candidate year = `seasonYear` or `startDate.year`. When both exist: +.25 if equal, −.2 if not.

### `pick_candidate(name, kind, cands)`, L371

It splits the year off, scores each candidate with its rank, and returns `(cand, sim)` for the highest **score**. `conf` is stored as `round(sim, 2)`. For manga, `kind = "MANGA"` (L1840).

### `fetch_cover(name, search, media_id, kind)`, L403-418 (foreground)

- **An id given:** `ID_QUERY`, `manual=True`, conf 1.0.
- **A typed search:** `QUERY` returns AniList's single best Media, `manual=True`. A 404 stores `no_match(search)`.
- **Otherwise:** automatic matching through `search_terms` and `CAND_QUERY`.
- **`cover_for`, L427:** only fetches when there is **no** entry. Negative entries are left for the resolver. On an exception it prints and returns None without saving anything, so the lookup is retried on the next load.

### `same_series(a, b)`, L321-338

- **Inputs:** two title dicts; all their non-empty values (english, romaji, native) are normalized and sorted into tuples (cached).
- **True if any pair `(x, y)`:**
  - has the same first word, ignoring the/a/an;
  - or has a SequenceMatcher ratio ≥ .6;
  - or one significant word is a substring of the other (≥3 chars and not in `SERIES_GENERIC`, L317: the, and, season(s), part, cour, stage, final, first..fifth, new, series, movie, special(s), chapter, arc, story, end, no, wa, tv). Example: "monogatari" in "nisemonogatari".
- **Purpose:** a prequel link can cross into another series. **MF Ghost's prequel is Initial D Final Stage**, and they are kept apart ("stage" and "final" are generic words, and the first words differ).
- **Used by:** `build_seasons.step`, `related_ids` and the `resolve_seasons` frontier.

### `build_seasons(media_id, nodes)`, L688-747

- **`step(i, kind, seen)`:** up to 3 hops. Takes the relations of type `kind` (PREQUEL or SEQUEL) whose node is not in `seen` and passes `same_series`.
  - If any has a format in `SEASON_FORMATS` (L168: TV, TV_SHORT, ONA), it returns the first.
  - Otherwise it moves to the first one with a format in `BRIDGE_FORMATS` (L169: MOVIE, OVA), adds it to `seen`, and repeats. That lets it pass through **up to two** movies or OVAs. Initial D goes Second Stage → Third Stage (the movie) → Fourth Stage.
  - Bridge nodes are never listed as seasons.
- **Walk back:** PREQUEL up to 12 times, with `back` as its seen set.
- **Walk forward:** SEQUEL up to 15 times.
- **Grouping cours:** a node whose english title (or romaji) matches `\b(part|cour)\s*[2-9]\b|second half|2nd cour` is folded into the previous group's `parts`. AniList files each cour as its own entry.
- **Each season:** `{n, title (english or romaji of the first node), ro, jp, parts:[{id, episodes}], next, cover, episodes, airing}`.
  - `next` = the first part's `nextAiringEpisode` as `{episode, at}`.
  - `cover` = the first part's `coverImage.large`.
  - `episodes` = the sum of the known part counts, or None.
  - `airing` = any part has a `nextAiringEpisode`.
- **`episode_count(node)`, L677:** `nextAiringEpisode.episode - 1` if a next episode is set. None if NOT_YET_RELEASED or RELEASING without a schedule. Otherwise `episodes or None`.
- **Changelog 1.5.0 (CHANGELOG.md L51):** this logic fixed "MF Ghost showed Initial D's cover and seasons". With the bridge walk, **Initial D has all five stages and JoJo gains Stone Ocean** (an ONA after a bridge or link that used to end the chain). The current data has an "Initial D 1st Stage" manual match and an "MF GHOST" row to test with.

### `related_ids(media_id, nodes)`, L750-759

Returns the ids of relations of type `GROUP_RELS` (PARENT, SIDE_STORY, SPIN_OFF, SUMMARY, COMPILATION, PREQUEL, SEQUEL) that pass `same_series`. They are stored as `rel` in seasons.json, so the page can put an OVA, movie or special on its parent show's card.

### Named examples and where they live

- **Initial D:** L699 (bridge stages), L323 (MF Ghost vs Initial D Final Stage).
- **Frieren:** L1520-1521; its chibi shorts are filed as ONA, so the side-entry rule alone kept the bad pick, and the "better on both score and sim" rule fixes it. There are "Frieren" and "Frieren: Beyond Journey's End" rows in the data.
- **Toradora! OVA:** L347 (compared without "OVA"; the SAID bonus picks the OVA over the special).
- **My Little Monster OVA:** L262 (the `plain` search term).
- **JoJo:** CHANGELOG only (Stone Ocean).
- **Others:** Haikyu!! (L261), Kamisama Kiss (L264), Dororo (2019) (L285), 86 EIGHTY-SIX (L308), monogatari (L336).

---

## 5. Updater

- **Constants, L1051-1058:**
  - `UPDATE_REPO = "Obscuratea/animus-obscurus"`.
  - `UPDATE_FILES = ("server.py", "index.html", "template/Anime Watch List.xlsx", "CHANGELOG.txt")`.
  - `UPDATE_EVERY = 24h`.
  - `update_state = {at, latest, notes, zip, sha, error}`.
  - `SERVER` is a global.
- **`vtuple`, L1061:** up to 4 integer groups.
- **`check_update`, L1065-1084 (under `update_lock`):**
  - Sets `at = now`.
  - Takes `tag_name` without a leading v or V.
  - The zip asset must match `Animus-Obscurus-Update-v[\d.]+\.zip`, **and** an asset named `<zip>.sha256` must exist. Then `zip` and `sha` are set to their `browser_download_url`.
  - `notes` = the release body.
  - An HTTP 404 gives `error = "no releases found"`. Other HTTP errors give `"GitHub said {code}"`. Any other exception gives `"couldn't reach GitHub"`.
- **`update_info`, L1087:**
  - `available` = latest and zip are set and `vtuple(latest) > vtuple(VERSION)`.
  - `notes` is returned only when an update is available.
  - `auto` = settings `autoupdate` (default True). `checked` = int(`at`).
- **`apply_update`, L1110-1158:**
  1. **Refuses a git working copy:** if `ROOT/.git` exists it raises "this is a git working copy; it is changed with git, not the updater".
  2. Requires `available`.
  3. The zip and sha URLs must be `https://`, unless `ANIMUS_UPDATE_API` is set (for testing).
  4. `fetch_bytes` (L1101: UA `animus-obscurus`, timeout 60, size limit): zip ≤ 60,000,000 bytes, sha file ≤ 4096 bytes. The first whitespace token of the sha file must equal the zip's sha256 (lowercase), otherwise "the download didn't match its checksum, so nothing was changed".
  5. Inside the zip, the **first path component is stripped** (the top folder `Animus Obscurus/`), and only paths in `UPDATE_FILES` are kept. `server.py` and `index.html` must both be present ("that isn't an Animus update").
  6. `compile()` checks the new server.py. Its `^VERSION = "..."` must be newer than the running VERSION ("the update isn't newer than this copy").
  7. **Rollback copy:** `ROOT/.update-backup` is removed and recreated. Each existing destination file is copied there (keeping relative paths), and the new file is written to `dest + ".new"` then `os.replace`d. If an exception happens partway, the files already replaced are copied back from the backup and the error is re-raised. A file that is new in the update is not deleted on rollback. `.update-backup` also stays on disk as a manual rollback; there is no endpoint that uses it.
  8. Returns the new version.
  9. `data/` is never touched.
- **`restart_soon`, L1164:** sets `RESTART = True` and starts a thread that sleeps 0.8 s, then calls `SERVER.shutdown()`. `serve_forever` then returns in the main thread, which calls `relaunch`.
- **`relaunch`, L1174-1182:**
  - `SERVER.server_close()`.
  - Args = `[sys.executable, ROOT/server.py] + argv[1:]` without `--open`.
  - On Windows: `subprocess.Popen(args, cwd=ROOT, creationflags=CREATE_NEW_CONSOLE)`, then `os._exit(0)`.
  - Elsewhere: `os.chdir(ROOT)`, then `os.execv`.
- **`EXTRA_ROOTS`, L1296-1344:**
  - The PEMs of Let's Encrypt's **ISRG Root X1** (RSA) and **ISRG Root X2** (ECDSA). These sign the relay's workers.dev certificate.
  - Reason: Python on Windows trusts only the roots already in the Windows store, and Windows adds this one lazily, so on some PCs the relay was unreachable while AniList and GitHub worked (CHANGELOG 1.5.1).
  - `https_context()` L1347 calls `load_verify_locations(cadata=EXTRA_ROOTS)` and ignores `SSLError`. It is installed globally at L1356.
- **`why_unreachable(e)`, L1359-1370:** turns a connection error into a readable reason: certificate rejected, DNS (`gaierror`), timeout, refused/reset/aborted, or the error text cut to 160 chars.

---

## 6. Import and export

### Backup zip (`make_backup`, L1700)

- **Contents:**
  - `Anime Watch List.xlsx` (always).
  - `Manga List.xlsx` (if it exists).
  - `settings.json` and `friends.json` (if they exist).
  - `about.txt` containing `Animus Obscurus {VERSION} backup, YYYY-MM-DD HH:MM\n`.
- **Not included:** covers, seasons.json, info.json, history.json, manga.json, discover.json, calendar.json.
- **Note:** settings.json carries `relay_id` and `relay_key`.

### Restore (`restore_backup`, L1713-1752)

1. `Anime Watch List.xlsx` must be present (otherwise a KeyError gives a 400).
2. It is written to a temp file and validated with `read_items`; a failure gives "that file isn't an Animus Obscurus backup".
3. The current sheet is copied to `XLSX + ".bak-before-restore"`, then the new one replaces it.
4. A manga sheet, if present, gets the same treatment (the error is "the manga list in that backup is damaged"), plus `.bak-before-restore`, and wakes the manga resolver.
5. `settings.json` and `friends.json` are validated with `json.loads` and written as **raw bytes**.
6. Returns the anime item count.
7. It does **not** wake the anime resolver or the relay.

### History (L991-1048)

- **`log_history(old, new, quiet)`:**
  - Called from `PUT /api/items`; `quiet` = the `imported` names, which are skipped.
  - Unchanged progress and status means no event.
  - A new item with no progress and status `not started` means no event.
  - Event = `{t: now, name, from: old progress or "", to, was: old status or "", status}`.
  - Appended, keeping the last 30,000.
- **`import_history(events, replace)`:**
  - Reads at most 50,000 events.
  - Keeps an event only if `631152000 ≤ t ≤ now + 86400` (1990 to tomorrow) and its status is valid.
  - Cleans `name[:300]`, `from[:20]` and `to[:20]`, and sets `was` to a valid status or `""`.
  - Removes existing entries for names in `replace` that have no `from` and no `was` (the import-day entries that older imports logged).
  - De-duplicates on `(t, name, to, status)`, sorts by `t`, keeps the last 30,000, and returns the number of valid events.
- **Client side (index.html L2853-2869):** `exportTime` and `datedEvents(name, prog, started, done)` build the events. A finished event is made when there is a done date. A started event is made when there is a started date and either no done date or more than a day between them. Both have empty `from` and `was`. The Anime-Planet and MAL export files are parsed entirely in index.html.

### Recommendations export and import

- **Export (`export_recs`, L1233):**

```json
{"app":"animus-recs","v":1,"from": me or "A friend",
 "items":[{"name","id","year","rating","cover"}]}
```

  - Covers only items with `rec`. `id` comes from the cover match. `year` comes from info.json.
  - `cover` is the AniList cover URL: the first season's `cover` from seasons.json via `cover_url_for` (L1218), or one live lookup, or `""`.
- **Import (`import_recs(doc, code)`, L1248-1277):**
  - Requires `app == "animus-recs"` and `items` to be a list.
  - `who` = `from` stripped, at most 40 chars, default `"A friend"`.
  - At most 300 items. Each: `name[:200]` (required), `id` and `year` only if they are ints, `clean_rating`, and `cover` only if http(s).
  - Removes existing friends whose name matches **case-insensitively**. If `code` is given, also removes any entry with the same code (the same person under a new name).
  - Stores `db[who] = {at, items, code?}`. Returns `(who, count)`.

### Relay protocol (`relay/worker.js`, 38 lines; local copy `relay/mock_relay.py`; `wrangler.toml` binds KV `RECS`)

| Method | Path | Behavior |
|---|---|---|
| any | path not `/r/<id>`, or id fails `^[A-Za-z0-9_-]{20,40}$` | 400 |
| GET | `/r/<id>` | KV `d:<id>`; 200 with the doc, or 404 |
| PUT | `/r/<id>` | needs `X-Key` (else 400); 403 if `k:<id>` holds a different hash; 413 if the body is over 262,144 chars; else stores `d:<id>` = body and `k:<id>` = sha256(key), both with `expirationTtl` 90 days (renewed on every PUT); 200 `{}` |
| DELETE | `/r/<id>` | same key check; deletes both keys; 200 `{}` |
| other methods | | 405 |

The first PUT claims the id. Responses are `Content-Type: application/json`.

### Client side of the relay (server.py)

- **`relay_call(method, rid, body, key)`, L1373:**
  - Calls `{relay_url}/r/{rid}` with UA `animus-obscurus`, JSON content type, optional `X-Key`, timeout 20, and reads at most 1 MB.
  - Error messages: 404 "nobody is sharing with that code (they may have turned it off)"; 403 "the sharing service refused this"; 413 "your list is too big to share"; anything else "the sharing service answered N".
  - URL and OS errors give "couldn't reach the sharing service: <why_unreachable>".
- **`parse_code`, L1392:** removes whitespace and an optional case-insensitive `animus:` prefix, then checks the id regex (L1282).
- **`relay_push(force)`, L1407:**
  - Requires `share` and `relay_id`.
  - The body is compact JSON of `export_recs`. It is skipped unless forced, the sha256 changed, or more than 24h has passed since the last push.
  - Sends `PUT` with `relay_key`.
- **`relay_set_sharing(on, reset)`, L1422:**
  - Turning off, or resetting: `DELETE` (errors ignored), then remove `relay_id` and `relay_key`.
  - Turning on: requires `me` ("set your name first..."). Creates `relay_id = token_urlsafe(16)` and `relay_key = token_urlsafe(24)` if there are none.
  - Saves `share`. When on, it pushes with `force`; if that fails, `share` goes back to False and the error is re-raised.
- **`relay_follow`, L1446:** refuses your own code ("that's your own code"), then `GET` and `import_recs(doc, rid)`.
- **`relay_refresh`, L1453:** re-reads every friend that has a `code`. Returns `(count, ["who: error"])`.
- **Share code format:** `animus:<relay_id>`.

---

## 7. Manga

- **Sheet:** see section 2. Same columns A–H as the anime sheet with B = Chapter and F = Read Link; I and J are always blank.
- **`manga_save_items(body)`, L1971:**
  - Takes a list.
  - **`progress` keeps only digits, cut to 6 chars, with leading zeros removed** (the chapter number).
  - Status is checked; `rec` = False; `with` = "".
  - Writes with `MANGA_HEADERS` and wakes the manga resolver. There is no history logging for manga.
- **Chapters:** the server only stores the chapter number. The client handles +/−, typing, "reading a chapter starts the title", and "reaching the last chapter of a finished series marks it Finished" (CHANGELOG 1.6.0), using `chapters` and `status` from manga.json. The read link swaps the chapter number into a pasted chapter URL, or uses the `msearch` setting with `{q}`.
- **`resolve_manga`, L1818-1863:**
  - Same staged search as anime: `search_terms`, groups of 20, `gql_batch(..., 20→12)`, next term on an empty result, `pick_candidate(name, "MANGA", cands)`.
  - No `replaces_old` logic, and no negative entries are kept for names with matches.
  - A no-match gives `{"id": None, "at", "v"}`.
  - Manual entries are never overwritten.
  - Then it refreshes the stale ids among names still on the list, in chunks of 25 (`gql_batch` 25→12), rebuilding `manga_entry(m, keep manual)` for every name pointing at that id.
  - `manga_state.total = len(todo) + len(names)`.
- **`manga_pick`, L1890:** stores `manga_entry(m, True)`.
- **`manga_rename`, L1990:** pops the old name; moves the entry to the new name only if it was manual (otherwise it is re-resolved). Wakes the resolver.
- **`manga_known`, L1882:** see the route table.
- **`manga_entry`, L1779:**
  - `cover` = `extraLarge` or `large`.
  - `url` = `siteUrl`, or `https://anilist.co/manga/{id}`.
  - `year` = `startDate.year`.
  - `desc` goes through `tidy_description`.
  - Also used for the Discover and browse results.
- **Queries:** see the table in section 3.

---

## 8. Windows packaging and release

### `packaging/build_windows.py` (106 lines)

- **Inputs:**
  - `PY = "3.12.8"`. The embeddable Python comes from `https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip`.
  - `VERSION` is read from `server.py` with a regex.
  - `APP_FILES = server.py, index.html, template/Anime Watch List.xlsx`.
  - `TOP = "Animus Obscurus"`.
- **Update zip:** `dist/Animus-Obscurus-Update-v{V}.zip` contains:
  - the app files;
  - `CHANGELOG.md` saved as `CHANGELOG.txt`;
  - `UPDATE.txt` (5-step instructions, CRLF).
  - No assets.
- **Checksum:** `dist/Animus-Obscurus-Update-v{V}.zip.sha256` (hex plus a newline).
- **Full zip:** `dist/Animus-Obscurus-Windows-v{V}.zip` contains:
  - the embeddable Python under `Animus Obscurus/python/`;
  - the app files;
  - mascot images from `assets/` only with `--mascot`;
  - `CHANGELOG.txt`;
  - an empty `assets/` directory entry;
  - `Start Animus Obscurus.bat`;
  - `README.txt` (CRLF).
  - User data (`data/`) is never included.
- **Launcher `.bat` (L58 of that file):**

```
@echo off
cd /d "%~dp0"
title Animus Obscurus
"python\python.exe" server.py --open
if errorlevel 1 pause
```

  It runs on the default port 8765 and opens the browser. After an update, `relaunch` starts the new server in a new console (`CREATE_NEW_CONSOLE`) and exits the old one.

### `packaging/release.py` (27 lines)

1. Reads VERSION from server.py.
2. Takes the `## {ver}` section of CHANGELOG.md as the release notes, and exits if there is none.
3. For an x.y.0 release (last part is "0"), README.md must mention `v{ver}`, otherwise it exits and asks for `docs/latest-release.png` and the text to be updated.
4. Requires the Update zip, its `.sha256` and the Windows zip in `dist/`.
5. Asks y/N unless `--yes` is passed.
6. Runs `gh release create v{ver} <3 files> --title "Animus Obscurus {ver}" --notes <section>`.

### `docs/BUILDING.md`

- Python 3.9+, stdlib only.
- Release checklist: work in a git copy (the updater refuses `.git`) → bump VERSION → add a CHANGELOG section → for x.y.0, a new image and README update → build → commit and push → `release.py`.
- Updater notes: fork by changing `UPDATE_REPO`; `ANIMUS_UPDATE_API` points at a fake release for testing; only the 4 `UPDATE_FILES` are replaced; rollback copy in `.update-backup/`.

---

## 9. Behaviors 2.0 must keep, or decide about on purpose

1. **Lists are keyed by name.** Renaming moves a cover or seasons entry only when the match was manual, typed (`search`) or approved (`ok`) and has a file. Otherwise the cached data is dropped and re-resolved. Manga renames move manual entries only.
2. **A match picked by hand is never overwritten** (`manual`, `search`, `ok`). The resolver re-checks a write before saving, in case the user picked a match while it was busy.
3. **Changing `MATCH_V` re-checks automatic matches once.** An old match is replaced only by the `replaces_old` rules.
4. **Matches that have changed drop their seasons entry.**
5. **The stale copy is served when AniList is down,** for discover, calendar and info.
6. **Rate limiting:**
   - A 2.1 s gap between AniList calls.
   - Background work keeps a reserve of 10 calls and caps batches at 12 aliases.
   - A 429 pauses every caller.
   - A foreground call fails fast if it would wait more than 15 s.
   - Jikan: 1.5 s gap and a 30 min pause after any failure. Kitsu: 0.6 s gap.
7. **The sheet format stays Excel-compatible:**
   - `.bak` on every write and `.bak-before-restore` on restore.
   - The status data validation is rewritten.
   - Legacy status spellings are read.
   - Empty progress is written as the number 0.
8. **Changelog parsing:** the title chunk plus 5 sections, from CHANGELOG.md, falling back to CHANGELOG.txt.
9. **Image caching:** `/api/cover` and `/api/img` answer with ETags; the JSON API sends `no-store`.
10. **Local only:** the server binds 127.0.0.1, with a port argument and `--open`.
11. **Unused data entries:** covers.json and seasons.json keep entries for names that are no longer on the list. `known` and `/api/ids` filter them out by the current names.
