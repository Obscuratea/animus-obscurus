# Animus Obscurus 2.0: design

Status: approved to build (the owner opted out of questions on 2026-12-12 and will review the finished branch).
Inputs: the 1.x inventories in this folder (`inventory-frontend-1x.md`, `inventory-server-1x.md`), the card prototype in `/mnt/Work/Projects/animus-2.0-proto/`, and the API contract in `api.md`.

## Why

1.x keeps the list in an Excel sheet keyed by the typed name, saves the whole list on every edit, works out seasons from AniList on every render, and stores progress as text like "S2 E5" that depends on how the season chain was worked out. Most 1.x bug fixes trace back to that. 2.0 changes the foundation and keeps every feature.

## Goals

- Store everything in one SQLite file. Shows are identified by AniList ids, not names.
- Progress is saved per AniList entry (episodes or chapters watched). "S2 E5" is only worked out for display.
- A show is a saved group of entries the user can fix (move an entry to another show, or onto its own card; merge two shows).
- One item model for anime and manga.
- Each edit saves one change. Every change is an event; recent ones can be undone; the event log feeds Stats.
- 1.x users update and keep everything, with no action needed (automatic migration).
- The 1.x updater can install 2.0 (bootstrap), and 2.0 updates itself as a whole folder.
- User data lives outside the app folder.
- The page is Preact + htm (vendored, no build step). A card redraws only when its own show changes.
- Tests: Python `unittest` for the server (matching tests run on recorded AniList fixtures, no network), `node --test` for the page's pure logic.

## Non-goals

- No new hosting, accounts or sync. Still local, `127.0.0.1` only.
- No build tooling, no npm dependencies at runtime, no pip dependencies.
- No change to the relay protocol or the recs file format (friends on 1.x and 2.0 must still share).
- No publishing: the branch is built and tested locally; releasing is the owner's call.

## Anti-goals (would make 2.0 a failure even if it runs)

- Any 1.x user losing a show, progress, rating, note, link, watch date or friend in the migration.
- A 1.x user who clicks "Update" ending up with an app that won't start.
- A feature from the 1.x inventory silently missing.
- The page feeling slower than 1.x on a 500-show list.

## Constraints

- Python 3.9+ standard library only (the Windows zip bundles embeddable Python 3.12.8; Linux users run their own). No `match`, use `from __future__ import annotations` for `X | Y` hints, no SQLite `RETURNING` or `STRICT`.
- Embeddable Python does not put the script folder on `sys.path`: `server.py` must insert its own folder before importing `animus`.
- AniList rate limit rules from 1.x stay exactly (2.1 s gap, reserve 10 for background, batches of 12, shared 429 pause, foreground fail-fast over 15 s). Jikan 1.5 s gap and 30 min pause. Kitsu 0.6 s.
- The old updater keeps only `server.py`, `index.html`, `template/Anime Watch List.xlsx`, `CHANGELOG.txt` from a release zip, and refuses a zip without both `server.py` and `index.html`.
- Copy: plain, short, no jargon (owner's rule for notes, docs and UI text).

## Approaches considered

1. **Keep the sheet, add ids to it.** Least work, but keeps whole-list saves, fragile Excel writing, and no event log. Rejected.
2. **SQLite + new model, port 1.x code module by module, new Preact page reusing 1.x styles (chosen).** Keeps the proven AniList, matching, rating, discover, relay and updater code; replaces storage, model and page engine.
3. **Rewrite on a framework (FastAPI/React).** Needs pip/npm and a build step; breaks the "nothing to install" promise and the Windows zip. Rejected.

## Data

One SQLite file `animus.db` in the data folder, plus `covers/` (image cache files). Schema in `api.md` § Storage. The data folder is, in order: `--data DIR`, env `ANIMUS_DATA`, `<app>/data` if the file `<app>/portable` exists, else the platform folder (Linux `$XDG_DATA_HOME/animus-obscurus` or `~/.local/share/animus-obscurus`; Windows `%APPDATA%\Animus Obscurus`; macOS `~/Library/Application Support/Animus Obscurus`).

## Status rules (shared by server and page)

For a show, over its entries in `position` order, using `counted` entries only:
- `released(e)`: anime: the media's `released` (episodes out so far; null if unknown or not out). Manga: `chapters` if the media status is FINISHED, else null. Unmatched entries: null.
- `done(e)`: `released(e) != null and watched >= released(e)`.
- `cur`: first counted entry with `released != null` and not done.
- Status, first match wins: `override` if set (`hold`, `dropped`, `finished`); `upcoming` if nothing watched and every counted entry is matched and its media status is NOT_YET_RELEASED; `plan` if nothing watched; Only started entries (`watched > 0`) count from here: `watching` if a started entry isn't done (`watched < released`, or `released == null`); `caught` if a started entry is airing (`next` set); else `finished`. A new season that's out, airing or announced but not started never makes a show watching.
- A show with no counted entries is `plan`.
Page tabs: Watching (watching + caught), On hold, Plan to watch, Upcoming, Finished, Dropped, Recommended (rec), All, Airing (any entry airing, any status except upcoming). Manga labels: Reading, Caught up, Plan to read, Upcoming, On hold, Finished, Dropped.

Fixture `tests/fixtures/status_cases.json` holds cases both test suites run.

## Migration from 1.x (automatic, first start)

Trigger: no `animus.db` in the data folder and a 1.x folder found (`<app>/data/Anime Watch List.xlsx`, or the data folder itself holding one). Steps, all in one transaction, rows counted before commit:
1. Read the anime and manga sheets with the 1.x reader (shared strings, inline strings, plain values; legacy statuses).
2. Read covers.json (name → AniList id, conf, manual/search/ok), seasons.json (name → chain, rel), info.json (id → info), manga.json, settings.json, friends.json, history.json.
3. Group anime rows exactly like 1.x `groupKeys` (root = first part of the first season, else the match id; lone movies/OVAs attach through `rel`). Each group becomes a show; each chain part becomes a season entry; rows matched to something outside the chain become movie/OVA/special/other entries; linked AniList entries not on the list become optional entries (`counted = 0`, `on_list = 0`) once their media are known; rows with no match become one entry with `media_id = NULL`.
4. Progress per row: `S<n> E<m>` → seasons before n fully watched, season n gets m spread over its parts in order. `S<n>` with status started/finished → seasons before n watched. `S<n>` with status not started → seasons before n set `counted = 0` (the row was added at that season), nothing watched. `Movie`/finished movie → watched 1. Status finished → every counted season entry up to and including the row's season fully watched; if lengths are unknown, `override = finished`. On hold / dropped → `override`. When rows of one show disagree, the furthest progress wins. seasons.json entries from 1.3.x (no `v`) and 1.4.x (`v` 2, 3) have the same shape as v4 and are read too. A row whose `S<n>` is past the saved seasons (or a show 1.x never linked seasons for) keeps its progress in meta `v1_progress:<show id>`; when the resolver first links seasons that reach season n, and nothing was watched on the show since, it is spread the same way and the key is removed.
5. Show fields from the main row (the one matched to the chain, most progress first): title = the row name, pinned/rec = any row, rating/notes/with/cover URL from the main row; other rows' rating and notes go on their own entries. Link templates `1=url; 2=url` go to the first part of each season; manga links to its entry. All row names are kept as the show's `aliases`.
6. Media rows are created from seasons.json/info.json/manga.json data (no network needed). Covers folder images are copied.
7. history.json → events (`source = 'v1'`, not undoable) with episode deltas computed from the chain; finished/started transitions become `finished`/`started` events.
8. Settings and friends copied. The 1.x sheet is renamed `Anime Watch List (before 2.0).xlsx` (manga likewise). Nothing else in the 1.x folder is changed or deleted.
9. On any error: nothing is written, the page shows "Your list wasn't changed" with the error and a button to go back to 1.x (restores `.update-backup` when present).
`python3 server.py --migrate-dry-run [--from DIR]` prints what would be created and exits.

## Updates

- **1.x → 2.0 (bootstrap):** the 1.x updater installs 2.0's `server.py` and a stub `index.html`. 2.0's `server.py` sees the `animus/` package is missing, serves a "Finishing the update…" page on the port (and 503 on `/api/about` so the 1.x page keeps polling), downloads the 2.0 Update zip with its `.sha256`, verifies it, extracts the app into place, then starts the real app in the same process.
- **Going back:** `POST /api/update/rollback` puts the app files in `.update-backup/` back and restarts (used by the migration-error screen's "Go back to the old version" button). It answers 409 when there is no backup. Going back to 1.x also renames the 1.x sheets back and moves `animus.db` (with `-wal`, `-shm`) aside to `animus.db.before-1.x`, so the next 2.0 start migrates again from the sheets 1.x kept using. If the file can't move while open (Windows), a marker file `animus.db.go-back` makes the next start move it.
- **2.0 → later:** download, verify sha256, extract to `<app>/.update-new/`, compile-check every `.py`, check VERSION is newer, move the current app files to `.update-backup/` and the new ones in (roll back on any error), restart. App files = `server.py`, `index.html`, `animus/`, `web/`, `template/`, `CHANGELOG.txt`. The data folder is never touched. A git working copy is still refused.

## Page

Preact + htm from `web/vendor/preact-htm.js`. One store holds the library per type and the media map; every mutation goes to one endpoint, the response's changed shows replace the old objects, and only those cards redraw (cards are pure components keyed by show id). The card design follows the prototype; 1.x looks, theme-from-cover, mascot, title language, card sizes and every view in the inventory are kept. Prompts use themed dialogs instead of `window.prompt`.

## What's left to the builders

Exact CSS, component splits inside a view, helper names not listed in `api.md`, and copy for new messages (plain and short).
