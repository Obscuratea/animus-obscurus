# Building and releasing

Animus Obscurus needs only Python 3.9+ (standard library). The page is plain ES modules with Preact + htm vendored in
`web/vendor/`, so there is no build step. Packaging and publishing use the scripts in `packaging/`.

## Layout

- `server.py`: starts the app. When `animus/` or `web/` is missing or from another version (a 1.x copy that just
  installed 2.0's `server.py`), it finishes the update itself first. It must not import `animus/`.
- `index.html`: the small "Finishing the update" page the 1.x updater needs in a release.
- `animus/`: the server.
  - `app.py` startup, `paths.py` the data folder, `db.py` the SQLite file (`animus.db`), `http.py` the router.
  - `library.py` shows, entries, progress and undo; `resolver.py` the background AniList matcher and season linker;
    `chain.py`, `matching.py`, `media.py`, `anilist.py`, `ratings.py` the AniList side.
  - `migrate.py` and `xlsx.py` the 1.x migration and the spreadsheet export; `backup.py`, `imports.py`, `friends.py`,
    `catalog.py` (Discover, Calendar), `settings.py`, `images.py`, `updater.py`.
  - `api/`: one file per group of endpoints. Every module there is imported at start, so a new file needs no wiring.
- `web/`: the page. `js/api.js` has one function per endpoint, `js/store.js` the store, `js/model.js` the status
  and display rules shared with the tests, `js/views/` one file per page, `js/ui/` small widgets, `styles/` the CSS.
- `template/`: the blank 1.x sheet.
- `tests/`: server tests (`unittest`) and fixtures. `web/tests/`: page tests (`node --test`).
- `docs/v2/`: the 2.0 design, the API and the 1.x feature lists.

## Tests

```
python3 -W error::ResourceWarning -m unittest discover -s tests -t .
node --test web/tests/
```

Tests never touch the network. AniList answers come from `tests/fixtures/anilist/`; `tests/record_fixtures.py`
records them again (run it by hand, it calls AniList). `tests/fixtures/status_cases.json` is shared by both suites.

To try a real list without touching it, copy its data folder and point the app at the copy:
`python3 server.py 8790 --data /tmp/copy-of-data`. A folder holding a 1.x `Anime Watch List.xlsx` is migrated on
the first start. `python3 server.py --migrate-dry-run --from DIR` prints what a migration would create.

## Build the packages

```
python3 packaging/build_windows.py
```

Writes to `dist/` (not tracked by git):

- `Animus-Obscurus-Windows-vX.Y.Z.zip`: the full app with an embeddable Python 3.12 (downloaded once), a blank list template and a start script.
- `Animus-Obscurus-Update-vX.Y.Z.zip`: only the app files, for the in-app updater and the 1.x bootstrap.
- `Animus-Obscurus-Update-vX.Y.Z.zip.sha256`: the checksum the updater checks before installing.

App files are `server.py`, `index.html`, `animus/`, `web/` (without `web/tests/`), `template/`, and `CHANGELOG.md`
as `CHANGELOG.txt`. The version comes from `VERSION` in `server.py` and must match `animus/__init__.py`. User data
and mascot art (`assets/`) are never included (pass `--mascot` to put the images in `assets/` into the full zip).

## Release checklist

1. Make the changes in a git working copy (the updater refuses to run in a folder with `.git`).
2. Bump `VERSION` in `server.py` and `animus/__init__.py`.
3. Add a `## X.Y.Z` section to `CHANGELOG.md`. It is shown in the app under the gear menu, "What's new", and used as the release notes.
4. For a major (x.0.0) or minor (x.y.0) release, also make a new `docs/latest-release.png` and update the
   "Latest release features" section of `README.md`. `release.py` refuses to publish an x.y.0 release unless the README mentions it.
   Patch releases skip this.
5. Run the tests, then `python3 packaging/build_windows.py`.
6. Commit and push, then publish:

```
python3 packaging/release.py          # asks y/N first
python3 packaging/release.py --yes    # no prompt
```

`release.py` needs the [GitHub CLI](https://cli.github.com/) (`gh`) logged in. It checks that the Update zip unpacks
and compiles, then creates the `vX.Y.Z` release and uploads the three files above. Installed copies find it through
the GitHub Releases API, so the update zip and its `.sha256` must both be attached.

## Updates and the 1.x bootstrap

- The updater reads `UPDATE_REPO` in `server.py` (fork it? change that). Set `ANIMUS_UPDATE_API` to test against a local fake release.
- 2.0 and later: download, check the `.sha256`, unpack into `.update-new/`, compile every `.py`, check the version is
  newer, move the current app files into `.update-backup/` and the new ones in (undone on any error), restart. One
  update or rollback runs at a time. The data folder is never touched.
- Going back: gear → "Go back to the previous version" puts `.update-backup/` back. Going back to 1.x also gives the
  `(before 2.0)` sheets their old names, so 1.x finds the list, and moves `animus.db` aside to `animus.db.before-1.x`,
  so updating again brings the list over again from the sheets (with what was done in 1.x meanwhile).
- From 1.x: the 1.x updater only installs `server.py`, `index.html`, the template and `CHANGELOG.txt`. 2.0's
  `server.py` sees `animus/` is missing, shows a "Finishing the update" page on the port, downloads the Update zip,
  checks it, unpacks it and starts the app in the same process. If GitHub can't be reached, that page says why.

## Known gaps

- AniList allows 30 calls a minute at the moment, so after the first start a long list takes a few minutes to link
  every season. The list shows at once; seasons and details fill in as they arrive.
- Combining two shows (by hand, by the resolver, or by moving a show's last entry) keeps the first show's rating, notes
  and cover; the other show's go on its first entry when they differ. "Watch with" names are joined.
- A 1.x show split over several rows takes On hold or Dropped only from its main row.
- Stats: a removed show still counts in Finished but not in the genres.
- The opened card has no Remove for a single season or movie. Move it onto its own card, then remove that card.
- When a 1.x copy finishing the update can't get its port and the download fails, there is no page with "Try again",
  so the window just waits. Closing it and starting Animus again tries again.
