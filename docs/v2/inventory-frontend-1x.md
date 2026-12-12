# Animus Obscurus 1.x: complete feature inventory of `/mnt/Work/Projects/anime-list/index.html` (3491 lines)

I read the whole file. I also read the route handlers and response builders in `/mnt/Work/Projects/anime-list/server.py` (about lines 646–2450) to fill in response fields; anything marked "(server)" comes from there. No files were changed.

**File layout**
- CSS: lines 8–697.
- Static DOM: lines 699–751.
- Script 1 (anime, shared helpers, gear menus, Discover, Calendar, Stats, Friends, imports, bootstrap): lines 752–2991.
- Script 2 (manga and the shared Add dialog): lines 2992–3489.
- Both scripts share globals (`el`, `elc`, `ib`, `ico`, `btn`, `dropdown`, `picker`, `flash`, `spinSwap`, `slideTabs`, `watchUrl`, `toTemplate`, `titleLang`, `cornerBtn`, `PIN_ICON`, `panel`, `bigStat`, `hbars`, `vbars`, `byName`, `FORMAT_NAMES`, `mSite`).

**Data model**
- An anime item (`/api/items`; the server normalises it at server.py 2426–2437) is `{name, progress, status, notes, cover, links, rating, pinned, rec, with}`.
  - `progress` is `""`, `"S<n>"`, `"S<n> E<m>"` or `"Movie"`.
  - `status` is one of `not started | started | on hold | finished | dropped`.
  - `links` is `"1=https://…{ep}…; 2=…"`: one link template per season.
  - `rating` is `"1"`–`"10"` or `""`.
  - `with` is a comma list of names, at most 80 characters.
- A manga item has the same shape. `progress` is a chapter-number string, `links` is a single template string, and the server forces `rec: false` and `with: ""` (server.py 1993–2003).

---

## 1. Top bar and navigation

| Feature | What the user sees / does | API | Lines |
|---|---|---|---|
| Logo + wordmark "Animus" | SVG logo using the gradient tokens. Sparkles twinkle (off under reduced motion). The logo tilts on hover. | – | 704–712, CSS 139–148 |
| View switch `#viewSwitch` (`.seg`) | **Anime \| Manga \| Friends**. The Friends tab has a people icon and a **gold** sliding pill (`.thumb[data-kind=gold]`). Clicking Anime goes back to the last anime sub-view (`lastAnime`). | – | 713–715, 2838, 1103 |
| Anime sub-tabs `#animeSub` | **My anime / Discover / Calendar / Stats**. Shown only while an anime view is active. | – | 717–719, 1104–1106, 2839 |
| Sliding "jelly" pill (`slideTabs`) | An absolutely positioned `.thumb` moves to the selected tab. It overshoots (cubic-bezier .34,1.75,.5,1, 600 ms) and squashes with a scale keyframe. The last position is remembered per row id so a rebuilt row still animates. The pill uses `--fill-tert-strong` on the Airing tab and gold on Friends. Repositioned on resize; skipped under reduced motion. | – | 1080–1097, CSS 317–330 |
| `setView(v)` | Saves `view` (and `animeView` for anime pages) to localStorage and closes the gear. Opening Stats clears `sLog` so the log is read again. | – | 2831–2837 |
| `body[data-view]` | The CSS hides the list-only chrome (`.bar`, `.tabs-row`, `.tabactions`, `.shelf`, `#list`, `.controw`) when not on the list, and shows `#discover`, `#calendar`, `#stats`, `#manga` or `#friends` to match. | – | CSS 249–264 |
| Status toast `#status` | `flash(msg, err)`: a pill at top centre. Normal messages last 1.8 s; errors last 4.5 s and are red. | – | 872–876, CSS 635–636, 649 |
| Resolve pill `#resolvePill` | Bottom-left spinner reading "`<phase>… done / total`" while the server matches a big list. | `/api/known` `resolve` | 1767–1770, CSS 637–641 |
| Back-to-top `#toTop` | Shown once scrolled past 300 px. Jelly pop-in and drop-out animation; smooth scroll to top. | – | 745, 2961–2980, CSS 331–337 |
| Floating round buttons on the right | Mascot head (top), gear (78 px), import/export `#xfer` (140 px). When there is no mascot the buttons move up (`body.nomascot`). All are hidden in gallery mode. | – | 741–744, CSS 127–132, 338–359, 2358 |
| Tooltips | CSS-only `[data-tip]::after`, using the inverse-surface colours. | – | CSS 628–633 |
| Themed dropdowns | `dropdown()` / `popMenu()`: a floating listbox that opens up or down depending on space. Keys: ↑↓, Enter/Space, Esc, Tab. Closes on outside pointerdown, resize, or scroll outside the menu. | – | 961–1020 |
| Big episode menu (`bigMenu`) | For more than 40 options or episode pickers. Has a "Go to episode (1 to N)" number box with a live "Go to E<n>" button, an optional "Not started (E–)" row, and collapsible groups of 50 ("E1 to E50"). Only the group holding the current value starts open. | – | 1022–1078, CSS 221–235 |

---

## 2. My anime (list view)

### 2.1 Filter bar `.bar` (lines 720–729; `renderFilters` 1697–1737)

- **Search `#q`.** Live, case-insensitive. Matches the saved name or the displayed (language) name. Lines 2959, 1121.
- **Sort dropdown.** A–Z, Z–A, Recently added (array order, newest last), Newest year, Highest rated (your rating), MAL score (falls back to AniList `al_score/10`), MAL popularity (lower rank first). Pinned items always come first. Saved to localStorage `sort`. Lines 785–798, 1704.
- **Year dropdown.** "Any year" plus the years found in `infoOf`, newest first. Line 1705.
- **Age rating dropdown.**
  - Options follow `RATING_ORDER` G, PG, PG-13, R-17+, R+, Rx, each with a count, e.g. "PG-13 · 4".
  - "Not rated yet · N" counts both items without info and items whose info has no rating.
  - Lines 1706–1715; logic in `passes` 1687–1694.
- **"With" dropdown.** Shown only if any item has `with`. Options are "Anyone" plus "With <name>", taken from comma-split `with` values and matched case-insensitively. Lines 1716–1720.
- **Tags button `#tagBtn`.** Toggles the **tag shelf** `#shelf`: a grid of checkboxes for every tag across `infoOf` with counts, sorted by count. Selected tags combine with AND. The button shows "Tags (n) ▾/▴". It reads "Loading tags…" until info arrives. Lines 726, 2217–2221, 1721–1735.
- **Clear `#clearBtn`.** Shown only while any filter or search is active. Resets year, rating, with, tags and search. Lines 2957–2958, 1736.
- **Add.** Opens the Add dialog (§3). Line 2956.
- Active dropdowns get the `.on` class (tonal fill).

### 2.2 Status tabs `#tabs` (TABS 781; render 1112–1119)

- The tabs are: Started, On hold, Not started, **Upcoming**, Finished, Dropped, **Recommended** (`recs`), All, **Airing**. Each label carries a count (`tabCount`).
- The Airing tab sits on the right (`margin-left:auto`) with tertiary colours.
- The selected tab is saved to localStorage `tab2`. The default is `started`.
- `inTab` (1659–1661):
  - `upcoming` means `status === "not started"` **and** AniList `info.status === "NOT_YET_RELEASED"`. These items are excluded from Not started.
  - `airing` means the item has a season with `next` (an episode still to air) and is not upcoming, whatever its status.
  - `recs` means `it.rec`.
- Sorting inside a tab: Airing sorts by soonest airing time; every other tab uses pinned first, then the chosen sort.
- Empty messages: Recommended → "Nothing recommended yet. Use the thumbs-up on a card."; Upcoming → "No unreleased shows on your list. Shows that haven't premiered yet land here."; otherwise "Nothing here."

### 2.3 Tab actions row `#tabActions` (1256–1273)

- **On the Recommended tab:**
  - "Share with friends" calls `shareCode` (§8).
  - "Save as a file" calls `exportRecs` (§8).
  - A hint about share codes.
- **Match warning:** "N shows may be matched to the wrong entry." plus a **Check matches** button. Hidden while the server resolver is running.
- **Duplicates:** "Some shows are listed more than once…" plus a **Combine** button that runs `mergeDuplicates`.
  - Groups are found by the same AniList root id (`seasonsOf[name][0].parts[0].id`); movies are skipped.
  - After a confirm, each group keeps the shortest name, and takes progress and status from whichever entry has watched furthest.
  - Links are merged per season. Notes are joined with " · ". Pinned/rec are combined with OR. The rating and `with` are kept from the first entry that has them.
  - Lines 1187–1212.

### 2.4 Continue watching shelf `#contRow` (1163–1183)

- Shown only on the Started tab with no search.
- Holds up to 10 started shows that appear in the watch log (`/api/history`) and have a next episode, newest log activity first.
- Each entry is a cover, the name, and "S<s> E<e> next" (or "Movie"). It is a `watchAnchor`: it opens the episode link, or asks for a link first if none is saved.

### 2.5 Card grouping (`groupKeys` 2048–2069)

- Every list entry tied to one AniList show (seasons, OVAs, movies, specials) shows as **one card**.
- The group key is `"a:" + rootId`, where `rootId` is the first part of the first season, else `matchOf.id`. With neither, the key is `"n:" + lowercased name`.
- "Lone" entries (a match with no seasons of its own) are attached through `relOf[name]` (related AniList ids) to a parent group.
- The first entry shown in sort order represents the group. The others go into `li._others`.

### 2.6 Card front (`row` 1945–1955, `frontFace` 1965–2046, `cover` 1816–1839)

- **Card classes:** `finished` (cover greyed .8 and dimmed), `dropped`, `hold`, and `fresh`. `fresh` gives an accent glow when `hasNew`: the show is started and an episode past the logged one is out, or the next season has episodes (952–959).
- **Cover** (`coverSrc` 1802–1808):
  - If `it.cover` is set, it uses `/api/img?url=<it.cover>`.
  - Otherwise it uses the current season's AniList cover (`seasonsOf[name][s-1].cover`) through `/api/img`.
  - Otherwise `/api/cover?name=`.
  - A `&t=` cache-buster is added after a cover change. A letter placeholder shows if the image fails.
- **Badges on the cover:**
  - Status badge (not shown for started; solid for finished, glass otherwise).
  - Top-right chips: **Uncensored** (warm colour; from `info.uncensored`, or the notes matching `/unc\w*sored|unrated/i`, typos included); the age rating (warm text for Rx/R+, tooltip `ratingText`); and **your rating "n/10"**.
  - Bottom-right **progress badge** showing `progress` or "Movie".
- **Corner buttons** (bottom-left of the cover):
  - **Pin** toggles `pinned` (pinned cards sort first in every tab).
  - **Thumbs-up** toggles `rec` (Recommended tab, shared with friends).
- **Title link:**
  - Shows the season title when the current season differs from the matched entry (`seasonTitle` 1958–1963), otherwise `shownName`.
  - `href` is the streaming-site search URL (`siteSearch` with `{q}` replaced by the URL-encoded **saved** name).
  - If no site is set, clicking opens the `askSite` prompt.
  - **Ctrl/Cmd+click renames** (§2.10).
- **Meta lines:**
  - Year plus the first 3 tags.
  - "AL ★ x.x" when there is no MAL score.
  - "MAL ★ x.xx · Rank #n · Popularity #n".
  - Air line: `premiereText` ("Premieres Mon d, yyyy" / "Premiere date not announced") for upcoming shows, or "S<s> E<ep> airs in 2d 3h" (`untilText`).
  - "With <with>".
  - The notes (warm colour if they mention uncensored).
- **"+N · Movie, OVA" chip** (`button.extras`): shown when the group has other entries. Clicking it opens the big card.
- **Synopsis:** shown only in Full width mode (CSS 417, 428).
- **Controls row `.ctrl`:**
  - **Movie:** a "MOVIE" block instead of the pickers.
  - **Season picker:** S1…S<max(seasonCount, current)>. Changing the season calls `setWhere(n, e ? 1 : 0)`, so a show being watched lands on E1.
  - **Episode picker** (always the big grouped menu): E– plus E1…E<top>, where `top = max(epCount, (unknown ? e+12 : 0), e)`.
  - **▶ play** (§2.7).
  - **✓ check** (`watched`, 1672–1685): marks the next episode watched, rolling into the next season. It sets `finished` when the last episode of the last, non-airing season is reached. For movies it sets finished. When nothing is newer it shows "You're all caught up", or finishes the show if the last season has ended.
  - **Flip** button.
- **Status dropdown** (5 statuses).
- **`setWhere` rules** (895–900): E– (no episode) makes a started show "not started". Picking an episode makes a not-started or on-hold show "started". Progress is stored as `""` when S1 E0.
- **Clicking the card** (cover or front body, but not buttons, links, inputs or text selection) opens the **big card** (§2.9).
- **Next-episode rule** (`nextEpisode` 902–913): one past the current episode. If the current season is complete it moves to `{s+1, e:1}`. It returns null when there are no more seasons. Movies always return `{1,1}`.

### 2.7 Watch links and the ▶ button

**How links are stored.** `links` is `"1=URL; 2=URL"`: one template per season. `parseLinks` and `fmtLinks` are at 756–759.

**How the episode number goes into the link** (`watchUrl`, 762–766):
1. If the template contains `{ep}`, every `{ep}` is replaced with the episode number.
2. Otherwise, for legacy **Miruro** links matching `/(watch|info)/<id>(/<slug>)?`, it builds `origin/watch/<id>/<slug>?ep=<n>`.
3. Otherwise it returns the link unchanged.

**How a pasted link becomes a template** (`toTemplate`, 768–778):
- It finds every occurrence of the episode number in the path or query (after the origin) that is not part of a longer number.
- It prefers occurrences labelled with `ep`, `episode`, `episodes` or `e` followed by `-`, `_`, `=`, `/` or a space. It takes the last labelled hit, else the last hit, and swaps in `{ep}`.

**Asking for a link** (`askLink`, 915–934):
- A prompt asks for the link to "<name> — Season s, episode ep". It must be http(s).
- If the number cannot be found, a second prompt asks "Which episode number is that link for?".
- If there is still no number, it warns that the page will open as-is.
- Movies and Miruro links are not templated.
- The link is saved under that season's key.

**▶ behaviour** (2013–2035):
- No next episode: the button is disabled with "No more episodes".
- A link exists: `href = watchUrl(link, next.e)`, tip "Watch S1 E5 · Shift+click to change link".
- No link: clicking prompts for one, then opens it.
- **Shift+click** always re-prompts and does not open.
- `watchAnchor` (1150–1161) is the same logic, used by Continue, Up next and the Pick card.

**Streaming site** (`askSite`, 936–950):
- The prompt says: search "naruto" on your site and paste the results URL.
- "naruto" in the URL is replaced with `{q}`. An empty value turns title links off.
- Saved with `PUT /api/settings {search}`.

### 2.8 Card back (flip) (`backFace` 1910–1942; flip anim `spinSwap` 1895–1908)

- **Flip animation:** rotateY 0→90°, then the face is swapped, then −90→0°. Perspective and duration grow with card width (170/200/230 ms). `composite: "add"` keeps the hover lift. The front height is held while flipped (`flipHeight`). Skipped under reduced motion.
- **Back contents:**
  - The name and a "Done" flip button.
  - "Matched to <AniList link anilist.co/anime/id> · Format · Year", or "Not found on AniList yet".
  - The synopsis (`info.desc`).
  - **Your rating** dropdown: No rating, 1/10 … 10/10.
  - **"Watching with…"** input: saves 600 ms after typing (debounced), refreshes the filters on change, max 80 characters.
  - **Notes** textarea: saves 600 ms after typing, trimmed on change.
  - **Fix match** calls `changeCover`.
  - **Remove** (after a confirm) takes the item out of the list and saves.
- In Full width mode the back is a two-column grid (CSS 430–436).

### 2.9 Opened card / big card (2071–2174)

- **Layout:** spans every column, about the window height (560–1200 px), scrolls into view. On the left is a "lead" pane: cover plus the full front controls without the "+N" chip; the synopsis is always shown.
- **Lead entry:** the first entry whose format is a season format (TV, TV_SHORT, ONA). The others are "members".
- **Header:** the title, a **Flip** button, and **Close (Esc)**. Closing scrolls back to the small card.
- **Sub line:** "3 seasons · 2 other entries on your list", or "Just this one on your list".
- **Section tabs** (shown when there is more than one section; a single section shows its name as a heading):
  - **Seasons**: the AniList seasons of the lead.
  - **Movies, OVAs, Specials** (Specials also take TV_SHORT and MUSIC) and **More on your list**: the members, bucketed by `matchOf.fmt`.
  - The tab is remembered in `bigTab` while the card is open.
- **Season entry** (`seasonEntries` 2139–2162):
  - A thumbnail (season cover) and "S<n> · <season title>".
  - A state: Watched / "Watching · up to E<e>" / Up next / Not yet / "Dropped at E<e>" / "On hold at E<e>".
  - "<eps> episodes", and "E<n> airs in …" or "Airing".
  - "Also on your list as “X” · status · progress" when a separate list entry matches that season.
  - A **Jump to / Back to this season** button: `setWhere(n, e ? 1 : 0)`.
  - The current season is outlined in the accent colour.
- **Member entry** (`memberEntry` 2164–2174): thumbnail, name, "Format · Year · S E", "AniList: <match>" when it differs, a ✓ check button, and a status dropdown.
- **Flipped big card:** a grid of `backFace`s, one per entry (lead and members): notes, rating, with, Fix match and Remove for each.
- Empty state: "AniList hasn't linked any seasons, movies or OVAs to this one yet."
- The scroll position of `.bigbody` is kept across re-renders of the same card (1140–1144).

### 2.10 Other list actions

- **Rename** (Ctrl+click on the title; `renameItem` 1855–1868):
  - A prompt asks for the new name. Duplicate names are rejected (with a suggestion to add the year).
  - Calls `POST /api/rename {from, to}`. The local seasons, info and match caches for the old name are cleared.
  - The server moves manual or approved matches to the new name; automatic ones are redone.
- **Fix match / change cover** (`changeCover` 1841–1853):
  - The prompt accepts an image URL (sets `it.cover`), a title to search AniList with, or blank for automatic.
  - Calls `POST /api/cover {name, search}`. The response is `{match}`, or an error, shown as "No match: …".
  - Clears the seasons and info for that name, then saves, runs `loadIds`, and runs `loadKnown`.
- **Background loading:**
  - `loadKnown` calls `GET /api/known` and polls every 3 s while `resolve.running`.
  - `prefetchSeasons` fetches `GET /api/seasons?name=` one show at a time (skipped while the resolver runs).
  - `prefetchInfo` fetches `GET /api/info?name=` one at a time.
  - `scheduleRender` debounces renders by 120 ms and does not re-render while you are typing in a card.
  - `save()` sends `PUT /api/items` with the **whole** list. It flashes "Saved to sheet", re-runs `loadKnown` after 6 s, and reloads the log if it is loaded.
- **On load** (2985–2988): items with status "started" and E0 are fixed to "not started" and saved.

---

## 3. Add dialog (anime and manga) (`openAdd` 3422–3488; `canAdd` 3423)

- Available only on My anime or My manga. Opened with the Add button or the **A** key.
- **Search box** (16 px, autofocus): "Search anime by any title (English, romaji or Japanese)…".
  - Searches 300 ms after typing stops, or on Enter. At least 2 characters.
  - Stale responses are dropped (token).
- **Request:** `GET /api/find?kind=anime|manga&q=` (server 2007–2031). Up to 20 results, each `{id, title, ro, jp, format, status, year, count (episodes or chapters), volumes, country, genres[≤4], adult, desc, cover}`.
- **Result row:**
  - Cover, title (`shownTitle`, so it follows title language).
  - A sub line "Format · Year · 12 eps / 30 chapters · Adult · genres". Manga format goes through `mKind`: Manhwa for KR, Manhua for CN.
  - A 2-line synopsis.
  - An **Add** button, or a disabled "On your list ✓" when already present.
  - Add shows "Adding…", then "On your list ✓". The dialog stays open so you can add several.
- **No results:** "Nothing found for “x”…" plus an **"Add “x” as typed"** row (unless that name already exists) that adds with no match.
- **Anime add** (`addTitle` 2176–2187):
  - Duplicate names are refused ("Already on the list").
  - With an AniList pick it calls `POST /api/cover {name, id}` to pin the match first, then runs `loadIds`.
  - The new item gets `progress = "Movie"` if `format === "MOVIE"`.
  - It switches to the Not started tab unless `stay` or the current tab is All.
- **Manga add:** `mAddTitle` (§9).
- Close with Esc, a click on the backdrop, or Done.

---

## 4. Check matches / Fix match (1213–1255)

- **`matchDoubt(it)`** flags a match unless it is manual or OK. Its messages:
  - "Not found".
  - "Matched to a special / an OVA / a music video / a short" when the format is minor but the name has no OVA/special word and confidence is below 0.95.
  - "No separate entry found, matched to the movie/main series" when the name says OVA/special etc. but the format is not minor.
  - "Title is only a loose fit" when `conf < 0.72`.
- **Modal "Check matches":** one row per flagged show with the cover, your name, "Matched to “X” · Format · Year" (or "Couldn't find this on AniList"), and a reason pill.
  - **Looks right** calls `POST /api/match/ok {name}`; the server sets the `ok` flag.
  - **Fix** calls `changeCover`.
  - When all are done: "Nothing left to check. Every show is matched."
- Opened from the tab actions button or the xfer menu → Matching.

---

## 5. Discover (anime) (2440–2688)

**Mode bar** (`.seg.dmodes`): Season | Tonight | Random. Saved to localStorage `dMode`.

### Season mode
- **Header:** ◀ (earlier season), "**Winter** 2026", ▶ (later season; disabled beyond next season), a pill (This season / Coming up / Past season), and "N shows".
- **Request:** `GET /api/discover?season=WINTER|SPRING|SUMMER|FALL&year=YYYY`. The response `{shows:[…]}` is cached per season.
  - Each show (server `show_from`): `{id, title, ro, jp, format, episodes, duration, status, score, popularity, genres, studio, cover(extraLarge), desc, start{year,month,day}, next{episode,at}|null}`.
- **Bar:**
  - Sort buttons: Most popular / Top rated / Airing soonest (only shows with `next`) / New this week (`isFresh`: next.episode ≤ 2, or started within 8 days). Saved as `dSort`.
  - "Search this season…" (filters only the grid, so focus is kept).
  - **Hide shows on my list** (`dHide`).
  - Genre dropdown built from the loaded shows.
- **Grid:** 24 cards at a time, with "Show more (N left)" adding 24.
- **Discover card:** poster, title, "★ x.x", "Format · 12 eps / 90 min · Studio", up to 4 genre chips, synopsis (4 lines), air line ("Ep n airs in …", "Starts Mon d", "Airing now", "Finished airing"), **Add to list** (disabled "On your list" when present) and **Details** (link to AniList).
- **On your list** is decided by `onMyList`: the AniList id is in `myIds` (from `/api/ids`, which includes every season id) or a name matches.
- On error: a "Try again" button.

### Tonight mode (2581–2656)
- **Pick for me:**
  - A random choice weighted from Not started and On hold shows that have been released. Weight is 1, +2 if pinned, +1 if recommended.
  - The card shows the cover, name, why ("On hold · pinned · recommended"), facts (year, tags, rating), the synopsis, **▶ Watch S1 E1** (a `watchAnchor`) and **Pick again** (avoids the current pick).
  - Empty state links to Random ("Go to Random").
- **Up next:**
  - Started shows whose next episode is actually out (next.e ≤ episode count), or movies. Sorted by most recent log activity, up to 16.
  - Shown as a strip of `watchAnchor`s with "S E next". The header shows "N ready to watch".
  - Empty: "You're all caught up…".

### Random mode (2549–2579)
- A big **ROLL** button with a dice icon (spins while loading).
- Kind buttons: **Anything / Hidden gems / Well known** (`rKind`). Clicking one rolls again.
- **Request:** `GET /api/random?kind=anything|gems|known&n=6`, response `{shows:[…]}` (same show shape). Shows already on your list only fill gaps.
- Rolls automatically the first time.

---

## 6. Calendar (2689–2751)

- The week starts on **Monday**. Header: ◀ / ▶ week, "**This week** Mon d – Mon d" (or Next week / Last week / Week of), a pill (Current week / Coming up / Past week), and **Jump to this week** when not on the current week.
- Bar: **Only my list** toggle (`cMine`) and the note "Times are in your time zone".
- **Request:** `GET /api/calendar?start=<unix monday 00:00 local>&days=7`, response `{items:[{id, title, ro, jp, cover, at, ep, eps, format, pop}]}`, cached per week.
- **Layout:** 7 day columns. Today is highlighted with a "Today" pill.
- **Episode tile:** links to anilist.co/anime/id. Shows the cover, title, and "Ep n of N · 9:30 PM".
- Shows on your list sort first, with an accent outline and a ● dot. Past episodes are faded.
- Each day shows at most `max(10, number of mine)` tiles, with "Show N more".
- Empty day: "Nothing airing" / "None from your list".

---

## 7. Stats (anime) (2753–2829)

- **Mode bar:** "All time" plus one button per year (the current year, plus every year present in the log). `sMode` is not persisted.
- Reads `GET /api/history`: an array of `{t, name, from, to, was, status}`. The log is reloaded every time Stats opens.
- **All time:**
  - Big numbers: Shows tracked, Episodes watched, "~N h" watch time, Average rating (n rated).
  - `epsWatched` counts the current episode plus every earlier season's episodes (12 assumed if unknown). Watch time uses 24 min per episode.
  - Panels: "Where your list stands" (horizontal bars by status), "Top genres" (top 7, limited to a fixed set of 18 genres), "How you rate" (vertical bars 1–10).
- **Year recap mode:**
  - Built from log events in that year. Episodes per month come from from→to progress deltas.
  - Shows finished counts transitions to finished; shows started counts transitions to started.
  - Big numbers: Episodes watched, Watch time, Shows finished, Shows started.
  - Panels: "Episodes by month" (J…D bars), "Top genres among shows watched this year", "Finished this year" (cover row of up to 16, from `/api/cover?name=`).
  - Empty: "Nothing logged for this year yet… since version 1.3.2".
- Bars animate (grow/rise), and the animation is off under reduced motion.

---

## 8. Friends (1274–1480, 2840–2852)

- **Header:** "Friends", plus "N shows picked by X of Y friends".
- **"Your friends" box `.fman`:**
  - Buttons: **Share my picks** (`shareCode`), **Add friend** (`addCode`), **Refresh** (icon only, `syncNow`), **Add a friend's file** (icon only, file picker for `.json`).
  - One row per friend:
    - A **switch** that shows or hides that friend's picks (saved in localStorage `fhidden`).
    - An avatar letter and the name.
    - "● Updates by itself" (live, by code) or "From a file", "· N picks · 3 h ago".
    - A **Remove** button (after a confirm) that calls `POST /api/friends/remove {from}`.
  - With no friends: an empty message.
- **Sub-tabs** (`fsub`, saved): **Picks from friends** | **Compare**.
- **Picks:**
  - "Search friends' picks…" box.
  - Grid of `friendCard`s, grouped by AniList id or lowercased name, sorted by how many friends picked it.
  - Card: cover via `/api/img?url=`, a chip ("N friends" or "r/10"), "Recommended by A (8/10), B · year", and **Add to my list** (`addTitle(name, {id}, true)`) or a disabled "On your list".
- **Compare:**
  - Friend selector buttons ("Compare with …").
  - A line "You and X both recommend N shows".
  - Four sections with counts:
    - "You both recommend" (your rating vs theirs).
    - "X recommends, already on your list" (your status).
    - "X recommends, not on your list yet" (friend cards with Add).
    - "You recommend, X hasn't".
  - Matching uses the name, or the AniList id against any season part id of your items (`mineFor`, `idsOf`).
- **Share code** (`shareCode` 1324–1338, `showCode` 1339–1362):
  - Calls `GET /api/relay`, which returns `{ready, sharing, me, code:"animus:<id>", error, pushed}`. If `!ready`: "Live sharing isn't available…".
  - If not sharing yet: asks for your name if it is not set (`PUT /api/settings {me}`), then a privacy confirm, then `POST /api/relay/share {on:true}`.
  - Modal "Your share code": a read-only input with the code, **Copy code** (clipboard), **Get a new code** (confirm, then `POST /api/relay/share {on:true, reset:true}`), **Stop sharing** (confirm, then `POST /api/relay/share {on:false}`), and Close.
- **Add friend's code** (`addCode`): a prompt "starts with animus:", then `POST /api/relay/follow {code}`, which returns `{from, count}`. Flash "Added N recommendations from X", then switch to Friends.
- **Refresh** (`syncNow`): `POST /api/relay/sync {}` returns `{updated, problems[]}`. The flash shows the first problem, "Updated N friends", or "No friends added by code yet".
- **Rec files:**
  - Export (`exportRecs`): requires at least one rec and asks for your name if missing, then navigates to `GET /api/recs/export`. That downloads `animus-recs-<me>.json` = `{app:"animus-recs", v:1, from, items:[{name, id, year, rating, cover}]}`.
  - Import: the `#friendFile` `.json` content is posted raw to `POST /api/recs/import`, which returns `{from, count}`. The server checks `app === "animus-recs"`, takes at most 300 items, and replaces any earlier list from the same (case-insensitive) name.
- `GET /api/friends` returns `[{from, at, items:[{name, id, year, rating, cover}], live}]`.
- `GET /api/ids` returns the sorted AniList ids of your shows, including every season part.

---

## 9. Manga (script 2, 2993–3420)

**Overall:** a separate list (its own sheet), shown inside `#manga` with its own sub-bar **My manga | Discover | Stats** (`mSub`, saved).
- Loaded lazily the first time Manga opens: `GET /api/manga/items`, then `GET /api/manga/known`.
- `known` returns `{info:{name: entry}, resolve}`. A manga entry is `{id, title, ro, jp, format, status, chapters, volumes, country, score, pop, genres, desc, cover, year, url, manual, at, v}`.
- While some titles are still unmatched, `pollManga` checks every 4 s (up to 40 tries).
- Error state: "Couldn't load your manga. Is the server up to date?…".

### My manga (3282–3312)
- **Bar:** "Search your manga…", Sort dropdown (A–Z, Z–A, Recently added, Highest rated, AniList score, Newest year; saved as `mSort`), Clear (only while searching), Add.
- **Tabs** (`mTab`, saved): Reading, On hold, Plan to read, Finished, Dropped, All, each with a count. Pinned items first.
- Status labels: not started = "Plan to read", started = "Reading", on hold, finished, dropped.
- **Card front** (`mFront` 3178–3226):
  - Cover from `it.cover` or `mInfo.cover` through `/api/img`.
  - Status badge, your rating chip, a **pin** corner button (no thumbs-up for manga), and a "Ch n" badge.
  - **Title link:** the chapter link for the next chapter if `links` is set, else the manga-site search, else the AniList URL. If none, clicking opens `askMangaSite`. Ctrl+click renames.
  - Meta: "Manga/Manhwa/Manhua/One-shot/Novel · year · Ongoing/Finished/On hiatus/Cancelled/Not yet released"; genres (3); "N chapters · N volumes"; "AL ★"; "Not found on AniList. Flip the card and use Fix match"; "Looking it up…" while matching; notes; synopsis.
- **Controls:**
  - **−** (previous chapter; disabled at 0).
  - **Chapter number input** (0…total; commits on Enter or change; tip "Chapter (of N)").
  - **+** (mark the next chapter read; disabled at the last chapter).
  - **▶ read**.
  - Flip.
  - Status dropdown.
- **`mSetCh` rules** (3067–3074): the chapter is clamped to [0, total or 9999]. 0 makes a reading series "plan to read". Reaching the total of a series AniList lists as FINISHED makes it "finished". Otherwise a plan/on-hold series, or a finished one below the total, becomes "reading".
- **▶ read** (3208–3220):
  - URL is `mReadUrl(it, next)`. If `it.links` is set, that template goes through `watchUrl` (so `{ep}` becomes the chapter number). Otherwise it is the manga-site search (`mSite` with `{q}` replaced by the name).
  - **Shift+click, or no URL:** `mAskLink` prompts for a chapter link and templates it with `toTemplate`; if the number is missing it asks "Which chapter number is that link for?". The link is saved as a single string. When there is no URL, it then opens the chapter.
  - Disabled at the last chapter.
- **Card back** (`mBack` 3227–3248): "Matched to <AniList url> · kind · year", synopsis, rating dropdown, notes (autosave 600 ms), **Fix match**, **Remove**. There is no "with" field.
- **Manga Fix match** (`mFixMatch` 3125–3155):
  - A prompt for the search text, then `GET /api/manga/search?q=`, which returns up to 8 `[{id, format, year, title, cover}]`.
  - Modal "Which one is it?" lists the results. Clicking one calls `POST /api/manga/pick {name, id}`, which returns the manga entry (stored as manual).
- **Manga rename:** `POST /api/manga/rename {from, to}`. The server keeps manual matches.
- **Manga add** (`mAddTitle` 3114–3124): with a pick, `POST /api/manga/pick {name, id}` fills `mInfo`; then the item is added and the list saved. Without a pick, polling starts after 5 s.
- **Saving:** `mSave` sends `PUT /api/manga/items` with the whole array, which returns `{ok, count}`. The server strips non-digits from progress.
- **Manga site:** `askMangaSite` (3097–3111) works like the anime site. Saved with `PUT /api/settings {msearch}`.

### Manga Discover (3314–3401)
- **Modes** (`mdMode`, saved): Trending, Most popular, Top rated, New & ongoing, Random.
- **Browse modes:**
  - "Search manga on AniList…" (applies on Enter; clearing it with × resets).
  - **Hide ones on my list** (`mdHide`).
  - **Where from:** Anywhere / Japan · manga / Korea · manhwa / China · manhua (JP, KR, CN).
  - **Genre:** a fixed list of 18.
  - Request: `GET /api/manga/browse?sort=trending|popular|top|new&origin=&genre=&search=&page=n`, response `{shows:[manga entry], more:bool}`.
  - "Show more" loads the next page.
- **Random:** ROLL plus kinds Anything / Hidden gems / Well known (`mdKind`, saved). Request: `GET /api/manga/random?kind=&n=6`, response `{shows}`.
- **Card:** title follows title language; "★", "kind · year · chapters · volumes", genres, synopsis, state, **Add to list**, **Details** (`sh.url`).
- A request token drops stale responses.

### Manga Stats (3403–3420)
- Big numbers: Manga tracked, Chapters read (each capped at its total), Finished, Average rating.
- Panels: status bars, Top genres (from `mInfo.genres`), How you rate.
- All time only; there is no year recap. Empty: "Nothing to count yet. Add some manga first."

---

## 10. Gear menu (Settings) and import/export menu

**Panel.** Both round buttons open one floating `.gearpanel` (`openPanel` 2305–2332).
- Each section is a heading plus rows: an icon tile, a bold name, and a small hint.
- Rows that have a web address get a **"Go →"** pill that opens the site's origin in a new tab.
- Keys: ↑↓ move between buttons, Esc closes. Closes on outside click or resize.
- The gear first awaits `loadUpdate()` and `loadRelay()` (2333–2341).
- A **red dot** on the gear means an update is available (`#gear.has-update`).

**Gear sections** (`gearItems` 2247–2265; actions `gearAction` 2278–2303):

1. **Update available** (only when `upd.available`): "Update to v<latest>". Runs `installUpdate` (2360–2375):
   - Confirm, then a modal "Updating to v…", then `POST /api/update/apply`, which returns `{ok, version}`.
   - Polls `GET /api/about` every 750 ms (up to 40 times) until the version matches, then reloads.
   - Fallback message: "close the black window and start Animus again".
2. **Look:**
   - **Special look** opens `pickLook` (§12).
   - **Theme from a show** opens `pickTheme` (§12). Hint "Now: <title>".
   - **Title language:** cycles English → Japanese (romaji) → Japanese (日本語). Saved as `titleLang`. It changes only what is displayed: list cards, Discover, Calendar, Add, manga. It uses `info.titles.{ro,jp}`, row fields `ro`/`jp`, and manga `mInfo.ro`/`jp`. Search matches both the saved and the shown name.
   - **Card size:** toggles **Wide** (grid of cards at least 480 px wide, cover on the left) and **Full width** (`body.full-cards`: one strip per row, synopsis visible, actions column at 40%, two-column back). Saved as `layout` = `wide` or `full`; the old "compact" value is treated as wide.
3. **Streaming:**
   - **Streaming site** ("Now: host", with Go) runs `askSite`.
   - **Manga site** ("Now: host", with Go) runs `askMangaSite`.
4. **Friends:**
   - **Your name** (prompt, then `PUT /api/settings {me}`; the server keeps at most 40 characters).
   - **Share with friends** ("On. Show my share code" when sharing).
   - **Add a friend's code**.
5. **Updates:**
   - **Check for updates**: `POST /api/update/check`, which returns the update info. Flash "vX is available", "You're up to date", or the error.
   - **Check automatically** (●/○): `PUT /api/settings {autoupdate: bool}`, then reload the info and reopen the gear.
   - `GET /api/update` returns `{current, latest, available, notes, auto, checked, error}`. It is also called once on page load (2224).
6. **Footer:** "Animus Obscurus v<version>" (from `GET /api/about` → `{version}`) and a **What's new** button.
   - **What's new** (`showChangelog` 2378–2404): `GET /api/changelog` returns plain-text markdown.
   - It is rendered by a tiny parser: `# ` becomes h2, `## ` becomes h3, `- ` becomes bullet lists, `**bold**`; HTML is escaped. Falls back to "No changelog found."

**Import/export menu `#xfer`** (`xferItems` 2267–2277):

1. **Bring in a list:**
   - **MyAnimeList** (`.xml` / `.xml.gz`), handled at 2874–2910:
     - `.gz` files are decompressed in the browser (`DecompressionStream("gzip")`), then parsed with DOMParser as XML.
     - Each `<anime>` uses `series_title`, `my_status`, `series_type`, `my_watched_episodes`, `series_episodes`, `my_score`, `my_start_date` and `my_finish_date`.
     - Status map: watching→started, completed→finished, on-hold→on hold, dropped, "plan to watch"→not started.
     - Movies (series_type contains "movie") get progress "Movie". Otherwise progress is `S1 E<n>`, where finished uses `seen || total`.
     - A score of 1–10 becomes the rating.
     - Names already on the list (case-insensitive) are skipped.
   - **Anime-Planet** (`.json`), handled at 2911–2945:
     - Accepts an array or `{entries:[…]}` with `name` or `title`, `status`, `eps`, `rating` (0–5 stars, half-steps), `started`, `completed`, and `type` if present.
     - Status map: watching→started, watched→finished, "want to watch"→not started, stalled→on hold, dropped. "won't watch" entries are skipped and counted.
     - Finished entries get at least E1. Stars ×2, rounded, become the rating.
     - There is no type field, so movies come in as S1 E1. `isMovie` detects them later from AniList's MOVIE format (819).
   - **Shared by both importers:**
     - If anything was added, the tab switches to All and the list is saved with `PUT /api/items {items, imported:[fresh names]}`. The `imported` field keeps those changes out of the watch log.
     - Watch dates become log events through `datedEvents` (a finished event at the finish time; a started event if the start is more than a day before the finish) and `exportTime` (which treats `0000…` as no date).
     - These are sent with `POST /api/history/import {events:[{t, name, from, to, was, status}], replace:[names already on the list]}`.
     - A summary flash is built by `importNote`.
2. **Matching:** **Check matches** (hint "N shows to look at").
3. **Back up:**
   - **Back up my list**: navigates to `GET /api/backup`, which downloads `animus-backup-YYYY-MM-DD.zip`.
   - **Restore from a backup**: a `.zip` picker, a confirm (the current list is kept as `.bak-before-restore`), then `POST /api/restore` with the raw zip as the body. Returns `{ok, count}`; flash "Restored N titles", then reload.
4. **Friends' files:** **Save my recommendations as a file** (`exportRecs`) and **Add a friend's file**.

There is **no "clear list" setting** anywhere in 1.x. The only "Clear" is the filter Clear button in the bar.

---

## 11. Mascot / gallery (2188–2216)

- On load, `GET /api/mascots` returns a list of image file names in `assets/`.
- A random one is picked, never the same as last time (localStorage `mascotLast`), and served from `/assets/<file>`.
- The mascot (named **"Nyx"**) is fixed at the left, 94vh tall, at opacity .36, behind the content.
- **The head button** (top-right, a cropped mascot avatar) toggles **gallery mode** (`body.gallery`):
  - `main` fades out, the mascot is centred at full height and full opacity, and the caption "NYX" appears top-left.
  - Gear, xfer, toTop and theme art are hidden.
  - Tooltip: "Show Nyx" / "Show list".
- **Esc** always leaves gallery mode (2216).
- With no mascots, `body.nomascot` moves the gear and xfer buttons up.
- The theme art moves to the right side when a mascot is shown (`placeArt` 1558–1561).

---

## 12. Theming

### 12.1 Design tokens (CSS 9–117)

- **MatOS / Material 3 style tokens** generated from seed `#b69cff` (a lavender):
  - Shapes: `--mat-shape-*` (0, 4, 8, 12, 16, 28, 9999).
  - Fonts: `--mat-font` ('Roboto Flex') and `--mat-font-mono`.
  - Easings: `--mat-easing` (0.2,0,0,1) and `--mat-easing-emphasized`.
  - Colours: `--mat-primary/on-primary/primary-container/on-primary-container`, secondary ×4, tertiary ×4, error ×4, `surface`, `surface-dim`, `surface-bright`, `surface-container-lowest/low/(base)/high/highest`, `on-surface`, `on-surface-variant`, `outline`, `outline-variant`, `inverse-surface`, `inverse-on-surface`, `inverse-primary`, `shadow`, `scrim`, `accent`, `gradient-start`, `gradient-end`.
  - There is a light set (24–61) and a dark set under `prefers-color-scheme: dark` (62–101). It follows the OS; there is no manual light/dark toggle.
- **App alias layer** (102–116), which is what components use:
  - `--bg` = surface-container-low; `--panel` = container; `--raised` = container-high; `--well` = container-highest.
  - `--line` = outline-variant; `--ink` = on-surface; `--dim` = on-surface-variant.
  - `--accent`; `--on-accent` = on-primary; `--tone` = primary-container; `--on-tone`.
  - `--grad` = 135° gradient-start→gradient-end.
  - Coloured fills are gradients by default, and a theme can flatten them: `--fill-tone`, `--fill-accent`, `--fill-tert`, `--fill-tert-strong`.
  - `--warm` / `--on-warm` (amber, for uncensored chips) and `--danger`, both with light overrides.
  - `--glass` = 78% container mixed with transparent. Used with backdrop blur on cards, shelves and panels.
  - `--mono` and `--sans`.
  - `--mascot-opacity`.
- **Component look:** pill buttons (`border-radius: 999px`), 24–26 px card radius, glass blur, hover lift with an accent ring, `color-mix()` hovers.

### 12.2 Theme from a show (1482–1648)

- **`pickTheme` modal:** a grid of every list cover, sorted A–Z. The current theme is outlined. There is also a "Back to the default look" button.
- Clicking a cover runs `dominantColor(img)`:
  - The image is drawn to a 40×60 canvas.
  - Dark pixels (max < .25) and grey pixels (sat < .25) are skipped.
  - The rest go into 36 hue bins of 10°, weighted by sat² × value. Each bin is scored with its neighbours at ×0.5.
  - The result is `{h, s}` with s = mean sat × 80. The fallback is `{h:260, s:30}`.
- **`themeTokens(h, s)`:**
  - Clamps s to 28–72.
  - Builds full **light and dark** HSL palettes: primary at hue h, tertiary at h+150, gradient-end at h+28, and surfaces tinted with hue h at low saturation.
- **`themeCss`** writes `--mat-*` overrides into `<style id="themeStyle">`, inside `:root{}` and a `@media (prefers-color-scheme: dark)` block.
- **Background art `#themeArt`:**
  - A fixed panel `min(62vw, 780px)` wide, with `--art: url(<season cover /api/img…> or /api/cover?name=)`.
  - Opacity .42 in light mode, .3 in dark, .2 on phones.
  - A mask gradient fades it from left to right, or the other way when it is on the right because a mascot is present.
- **Persistence:**
  - localStorage `theme` = `{title, art, h, s}`, applied before first paint (1574).
  - Server: `PUT /api/settings {theme: {title, art, h, s} | null}`; the server keeps `art` only if it starts with `/api/`.
  - On load, `GET /api/settings` re-applies it.

### 12.3 Special looks (1512–1556, 1593–1617, CSS 651–696)

- There is **no "8bin" or "coffee" style** anywhere in the file (searched). The special looks are **Paper / Manga**, **Neon Tokyo** and **Retro 90s anime**.
- **How a look is applied:**
  - `LOOKS[id].tokens` is built by `pal()`, which maps a small palette (low, lowest, mid, high, top, ink, dim, line, pri, onPri, con, onCon, tert, onTert, tcon, onTcon, acc, g1, g2, font) onto every `--mat-*` token, including `--mat-font`.
  - It is written into `<style id="lookStyle">`, which is always re-appended last in `<head>` so it wins. The rule also sets `color-scheme` to light or dark for that look.
  - `flat: true` looks (Paper, Retro) also append `FLAT`, which turns the gradient fills into flat colours and sets `--glass` to a solid surface.
  - `html[data-look=<id>]` drives the structural CSS: `--lk-r` (radius forced with `!important` on almost everything), `--lk-bw`/`--lk-line` (borders), `--lk-shadow`/`--lk-shadow-hover` (hard offset shadows), `--lk-track` (wordmark letter-spacing). Backdrop blur is removed.
- **Paper:** radius 0, 2 px black borders, 4 px hard shadows, a halftone-dot background, an Impact wordmark with an accent text-shadow, grayscale covers that turn colour on hover or when fresh, Impact headings.
- **Neon:** radius 6, pink borders, cyan and pink glow shadows, a grid-line plus radial-glow background, uppercase names, tabs and buttons, a glowing pill.
- **Retro:** radius 14, 3 px navy outlines, 5 px navy shadows, a yellow sunburst conic background, a scanline overlay (`body::after`), a pink stroked Arial Black wordmark, cards tilted ±.5° by odd/even, weight 800.
- **"Use the colours of the show I picked" checkbox** (`lookPick`): overwrites the primary, tertiary and accent tokens (`PICK_KEYS`) with the theme-from-cover palette (light or dark to match the look).
- **Persistence:** localStorage `look` = `{id, pick}` (applied before first paint, 1556), and `PUT /api/settings {look, lookPick}`.
- **Look picker modal:** tiles with 5 swatch circles, name and blurb, including "Default look".

---

## 13. Keyboard shortcuts (2406–2438 plus scattered handlers)

- **Global shortcuts.** Ignored while typing in an input, a menu or a modal is open, or a modifier key is held.
  - `/` focuses search: `#q` on My anime, otherwise the view's `input[type=search]`.
  - `A` opens Add (My anime or My manga only).
  - `1`–`6` switch to My anime, Discover, Calendar, Stats, Manga, Friends.
  - `[` / `]` go to the previous / next status tab (list view, wrapping).
  - `?` opens the shortcuts help modal (built from the `SHORTCUTS` array).
  - `Esc` closes the opened big card.
- **Elsewhere:**
  - Esc also closes every modal, dropdown and gear panel, and leaves gallery mode.
  - Dropdowns: ↑↓, Enter/Space, Tab.
  - Gear panel: ↑↓.
  - Big episode menu: Enter in the jump box.
  - Manga chapter input: Enter commits.
  - Add dialog: Enter searches now.
- **Mouse modifiers:** Ctrl/Cmd+click on a title renames; Shift+click on ▶ changes the link.

---

## 14. localStorage keys

| Key | Values | Lines |
|---|---|---|
| `tab2` | anime status tab key | 783, 1116, 2435, 2906, 2941 |
| `sort` | az, za, added, year, rating, mal, malpop | 786, 1704 |
| `titleLang` | en, ro, jp | 801, 2293 |
| `view` | list, calendar, discover, manga, stats, friends | 808, 2833 |
| `animeView` | the last anime sub-view | 809, 2834 |
| `fhidden` | JSON array of friend names that are hidden | 810, 1415 |
| `fsub` | picks, compare | 811, 1428 |
| `look` | JSON `{id, pick}` | 1553, 1556 |
| `theme` | JSON `{title, art, h, s}` or null | 1571, 1574, 1631, 2248 |
| `layout` | wide, full | 2234, 2297 |
| `mascotLast` | file name of the last mascot shown | 2199–2202 |
| `dSort` | popular, rated, soonest, new | 2444, 2675 |
| `dHide` | "1", "0" | 2444, 2680 |
| `dMode` | season, tonight, random | 2526, 2536, 2638 |
| `rKind` | anything, gems, known | 2528, 2567 |
| `cMine` | "1", "0" | 2691, 2719 |
| `mSub` | list, discover, stats | 3006, 3269 |
| `mTab` | manga status tab | 3006, 3302 |
| `mSort` | az, za, added, rating, score, year | 3006, 3291 |
| `mdMode` | trending, popular, top, new, random | 3007, 3378 |
| `mdKind` | anything, gems, known | 3007, 3386 |
| `mdHide` | "1", "0" | 3007, 3393 |

These are **not persisted**: filters (year, rating, with, tags), search text, Discover season / genre / query, Calendar week, Stats mode, Friends compare target and search, manga Discover origin / genre / query.

---

## 15. Every `fetch()` and other API use

Request bodies are JSON strings sent without a Content-Type header. Responses are as observed in server.py.

| Line | Method | Path | Body | Response used |
|---|---|---|---|---|
| 880 | PUT | `/api/items` | the full items array, or `{items, imported:[names]}` | ok, or `{error}` |
| 947 | PUT | `/api/settings` | `{search}` | ok |
| 1243 | POST | `/api/match/ok` | `{name}` | – |
| 1275 | GET | `/api/ids` | – | `[int]` |
| 1278 | GET | `/api/friends` | – | `[{from, at, items, live}]` |
| 1317 | GET | `/api/relay` | – | `{ready, sharing, me, code, error, pushed}` |
| 1319 | POST | `/api/relay/share` | `{on, reset?}` | relay status |
| 1319 | POST | `/api/relay/follow` | `{code}` | `{from, count}` |
| 1319 | POST | `/api/relay/sync` | `{}` | `{updated, problems[]}` |
| 1420 | POST | `/api/friends/remove` | `{from}` | `{ok}` |
| 1475 | GET (navigation) | `/api/recs/export` | – | JSON file download |
| 1479 | PUT | `/api/settings` | `{me}` | – |
| 1554 | PUT | `/api/settings` | `{look, lookPick}` | – |
| 1626 | PUT | `/api/settings` | `{theme:{title, art, h, s} or null}` | – |
| 1747 | GET | `/api/info?name=` | – | `{info:{format, status, start, year, rating, ratingText, mal, adult, rated, desc, al_score, titles{en,ro,jp}, uncensored, tags[], mal_score?, mal_rank?, mal_pop?}}` |
| 1763 | GET | `/api/known` | – | `{seasons:{name:[season]}, rel:{name:[ids]}, info:{name:info}, match:{name:{id, match, fmt, year, conf, manual, ok, none}}, resolve:{running, phase, done, total, error}}` |
| 1789 | GET | `/api/seasons?name=` | – | `{seasons:[{n, title, ro, jp, parts:[{id, episodes}], next:{episode, at} or null, cover, episodes, airing}]}` |
| 1848 | POST | `/api/cover` | `{name, search}` | `{match}` or 404/400 `{error}` |
| 2180 | POST | `/api/cover` | `{name, id}` | `{match}` |
| 1863 | POST | `/api/rename` | `{from, to}` | `{ok}` |
| 2196 | GET | `/api/mascots` | – | `[filename]` |
| 2223, 2371 | GET | `/api/about` | – | `{version}` |
| 2238 | GET | `/api/update` | – | `{current, latest, available, notes, auto, checked, error}` |
| 2238 | POST | `/api/update/check` | none | same as `/api/update` |
| 2290 | PUT | `/api/settings` | `{autoupdate: bool}` | – |
| 2301 | GET (navigation) | `/api/backup` | – | zip download |
| 2366 | POST | `/api/update/apply` | none | `{ok, version}` or `{error}` |
| 2380 | GET | `/api/changelog` | – | text/plain markdown |
| 2458 | GET | `/api/discover?season=&year=` | – | `{shows:[show]}` |
| 2554 | GET | `/api/random?kind=&n=6` | – | `{shows}` |
| 2699 | GET | `/api/calendar?start=&days=7` | – | `{items:[{id, title, ro, jp, cover, at, ep, eps, format, pop}]}` |
| 2765 | GET | `/api/history` | – | `[{t, name, from, to, was, status}]` |
| 2845 | POST | `/api/recs/import` | raw file text (an animus-recs JSON) | `{from, count}` |
| 2867 | POST | `/api/history/import` | `{events, replace}` | `{ok, count}` |
| 2950 | POST | `/api/restore` | raw zip File | `{ok, count}` |
| 2982 | GET | `/api/settings` | – | `{search, msearch, me, theme, look, lookPick, autoupdate, share, relay_id…}` |
| 2983 | GET | `/api/items` | – | items array |
| 3031 | GET | `/api/manga/items` | – | manga items array |
| 3040 | GET | `/api/manga/known` | – | `{info:{name: manga entry}, resolve}` |
| 3058 | PUT | `/api/manga/items` | the full manga array | `{ok, count}` |
| 3108 | PUT | `/api/settings` | `{msearch}` | – |
| 3117, 3143 | POST | `/api/manga/pick` | `{name, id}` | the manga entry |
| 3129 | GET | `/api/manga/search?q=` | – | `[{id, format, year, title, cover}]` |
| 3161 | POST | `/api/manga/rename` | `{from, to}` | `{ok}` |
| 3323 | GET | `/api/manga/random?kind=&n=6` | – | `{shows}` |
| 3329 | GET | `/api/manga/browse?sort=&origin=&genre=&search=&page=` | – | `{shows, more}` |
| 3463 | GET | `/api/find?kind=anime or manga&q=` | – | the find results array |

**Image URLs, used as `src` (not fetch):**
- `/api/img?url=<encoded>[&t=bust]` (1296, 1387, 1807, 3018).
- `/api/cover?name=<encoded>[&t=]` (1569, 1807, 2823).
- `/assets/<file>` (2203).
- AniList cover URLs directly, in Discover, Calendar, Add and manga Discover/search.

**Server endpoint not used by index.html:** `GET /api/search?q=` (server 2161). It may be dead code.

---

## 16. Small behaviours to keep (easy to drop by accident)

- Status text is shown in lowercase as stored (e.g. "not started") on the cover badges of anime cards.
- Saves are always the whole list (PUT). Notes and "with" debounce at 600 ms and keep their value across re-renders.
- `render()` keeps the big card's scroll position and does not re-render while you type in a card (`scheduleRender`, `mQuietFill`).
- Pinned items sort first on every anime and manga tab (except Airing, which sorts by soonest).
- Discover, Calendar, Stats, Friends and Manga keep `scrollY` across re-renders.
- Movies: progress "Movie", or "S1 E0/E1" plus AniList format MOVIE. ▶ uses season 1 and episode 1; ✓ finishes the movie.
- Upcoming shows are excluded from the Tonight pick pool.
- Every modal closes with Esc (capture phase, stops propagation) and with a click on the backdrop.
- Reduced motion turns off the tab pill, card flip, toTop jelly, logo sparkle, bars and roll spin.
- Responsive breakpoints: 560, 600, 700, 820, 900, 1000 and 520 px (phone layouts for cards, big card, calendar, discover grid).
