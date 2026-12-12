# 2.0 build decisions

Calls made while building 2.0 without asking, and small known gaps left for later. Each ruling says what it costs if it was wrong.

## Rulings

Ruling R1: implementers DO commit, each on its own task branch in its own worktree (task-N off v2 at wave start); lead merges reviewed branches into v2 — review packages need BASE..HEAD per task and parallel tasks must not share an index — cost if wrong: merge conflicts in shared files, resolved by lead.
Ruling R2: /api/cover?media= moves from T3 to T5 (images.py owner) — avoids a cross-task import in the same wave — cost if wrong: one endpoint added later.
Ruling R3: wave-3 view tasks may add new files under web/js/ui/ and make small additive exports in web/js/api.js / store.js / model.js, listed in their report — the shared core can't foresee every need — cost if wrong: merge conflicts in those files.
Ruling R4: run tasks in parallel waves (W1: T1,T2; W2: T3,T4,T5; W3: T6,T7,T8,T9; W4: T10) despite the skill's one-implementer-at-a-time default — the user explicitly asked to swarm and the plan gives disjoint file ownership per wave — cost if wrong: integration fixes in T10.
Ruling R5: models — implementers opus for T1,T2,T3,T4,T5,T6; sonnet for T7,T8,T9; task reviewers sonnet; final review opus — scale of judgment per task.
Ruling R6: status rule `upcoming` = nothing watched AND every counted entry matched with media status NOT_YET_RELEASED (design bug: ongoing manga / unmatched shows were "upcoming") — design.md updated — cost if wrong: tab placement only.
Ruling R7: add POST /api/update/rollback (T5) for the migration-error "go back" button (T2 page) — design step 9 needed an endpoint — cost: small.
Ruling R8: T4 converts 1.x theme art `/api/cover?name=X` to `/api/cover?media=<id>` via covers.json — keeps migrated themes' art.
Ruling R9: Undo toasts stay 4.5 s — accepted, time to click.
Ruling R10: rollback to a 1.x layout renames "(before 2.0)" sheets back (if originals absent) and keeps animus.db — else 1.x shows an empty list — sent to T5 before review.
Ruling R11: GET /api/settings omits relay_key — secret shouldn't reach the page — accepted.
Ruling R12: resolver treats media with relations NULL as node-stale (sent to T3) — migrated rows lack relations.
Ruling R13: finished 1.x shows with an unreleased next part keep override=finished (faithful to 1.x) — cost: new season won't surface until user clears override.
Ruling R14: T4's 3-line app.py hook for --migrate-dry-run accepted.
Ruling R15: T3 may edit animus/http.py to close per-request db connections (leak per request thread) — load-bearing for a long-running server.
Ruling R16: T3 choices accepted: one event per change, coalesced field edits, sync-added seasons counted, unarranged shows merged by chain, related ONAs optional; undo writes whole rows (resolver re-fixes) — cost if wrong: minor stats/undo oddities.
Ruling R17: T4 minors 1 (S<n> past chain lost) and 2 (second rating lost) enter the fix round — they silently lose user data, violating the migration anti-goal — cost: small extra work.
Ruling R18: imports use library's private helpers in one transaction instead of create_show — keeps import events non-undoable (source 'import') and the import atomic — cost if wrong: coupling to library internals.
Ruling R19: T9 may edit http.py: global Content-Length cap 256 MiB → 413 before reading — memory safety for every route — cost: a >256 MiB restore is refused (restore cap is 200 MB anyway).
Ruling R20: import AniList lookups run in foreground mode (fail fast >15 s), keeping partial pages — an HTTP request must not hang for minutes — cost: a rate-limited import matches more by name.
Ruling R21: event_json gains additive "undone": bool (api.md updated) — stats must skip undone changes — accepted.
Ruling R22: all-time episodes from library watched (manga capped), year recap from events; episodes sum delta over all non-undone events — migrated users' history is incomplete, the library isn't — cost: none known.
Ruling R23: the "needs a check" rule for matches is owned by Task 6's Matches view; gear's hint count must use the same exported predicate — unify in T10 if both land different — cost: a hint count that disagrees with the Matches list.
Ruling R24: views read store.settings.titleLang (set by gear) — sent to T6.
Ruling R25: T8 fix round 1 re-review done by lead directly — 2-line wording/reorder diff, fully read, no logic — cost: none.
Ruling R26: /api/ids becomes anime-only (both callers want anime; relation ids are anime) — sent to T7 within fix round 1 — cost: none.
Ruling R27: T7 round-2 re-review done by lead directly — 1-line filter + test, fully read — cost: none.
Ruling R28: pure() renders h(Fn, p) — behavior fix (Fn's hooks couldn't redraw past shouldComponentUpdate) — accepted beyond R3.
Ruling R29: card cover keeps age-rating + rating badges; status and progress cover badges dropped since the status chip and position line show them — cost: 1.x users miss the cover badge look.
Ruling R30: web/js/listmodel.js accepted (testable list logic); card.js ~380 lines accepted for now.
Ruling R33: T10's task review is folded into the final whole-branch review (with T10's range named as a focus) — T10 is the integration task and the final review covers it — cost: one fewer gate on T10's 33-file diff.
Ruling R34: theme art kept as 1.x (T10 compared against a 1.6.1 screenshot; item 14 no change) — cost: if the user disliked the half-width art, it stays.
Ruling R35: C1 fix = rollback to 1.x moves animus.db (+ -wal/-shm) aside to animus.db.before-1.x so the next 2.0 start migrates fresh from the sheets the user kept editing; CHANGELOG says so — cost: 2.0-only data from before the rollback (events, manual matches) stays in the side file, not merged.
Ruling R36: all 10 final-review minors go into the single fix wave (each small, several user-visible).
Ruling R37: restore uses a resolver generation check instead of _run_lock (lock could block a restore for minutes) — cost: a resolver pass in flight wastes its work.
Ruling R38: show added while AniList is slow keeps the picked id, resolver fills data — accepted.
Ruling R39: manual merge puts the second show's notes on its first entry (consistent with absorb) — cost: notes move from show level to entry level.
Ruling R40: the two I4 residuals are load-bearing (anti-goal) and tiny — sent to the same fixer as a narrow residual fix (not a second wave), lead verifies the diff directly — cost: skips a reviewer seat on ~20 lines.

## Deferred (small, known)

- Task 2: minor (deferred): overlapping failed saves rollback to first optimistic edit (store.js:147)
- Task 2: minor (deferred): act() ignores pending progress → flicker (store.js ~113)
- Task 2: minor (deferred): re-added show appends to end of order (store.js:90)
- Task 2: minor (deferred): failed settings load resets saved theme/look (store.js:162 + theme.js:155) — user-visible, fix in T10
- Task 2: minor (deferred): ListMenu crashes on empty options (ui/dropdown.js:62)
- Task 2: minor (deferred): ls helper duplicated (app.js:49, theme.js:12)
- Task 2: minor (deferred): seasonJumpSets unknown-length earlier seasons untested
- Task 2: minor (deferred): store media test re-implements subscribe instead of mounting useStore
- Task 2: minor (deferred): optimistic status may be stale vs media until reply
- Task 4: minor (deferred): export duplicates the status rule; switch to library.show_status in T10
- Task 5: minor (deferred, FLAG FOR FINAL REVIEW — can lose app files): no lock around apply_update/rollback; concurrent POSTs share .update-new/.update-backup
- Task 5: minor (deferred): failed bootstrap with port never free waits forever (server.py:275,329)
- Task 5: minor (deferred): recs covers looked up on every relay push, not saved, foreground tries (friends.py:49,65)
- Task 5: minor (deferred): no hostile-zip test
- Task 5: minor (deferred): bootstrap test imports repo animus, not installed one
- Task 5: minor (deferred): images covers dir falls back to cwd if DATA_DIR unset (images.py:21)
- Task 4: minor (deferred): hold/dropped only from main row (acceptable, maybe report note)
- Task 4: minor (deferred): older-schema 2.0 backup copied in without upgrade (fine while schema 1)
- Task 4: minor (deferred): 1.x restore lacks uncompressed size check on sheets
- Task 4: minor (deferred): matched row with no saved seasons + S3 E4 makes season 1 from match until resolver rebuilds
- Task 5: minor (deferred): test output not pristine — prints "couldn't reach GitHub", "sharing service unreachable", and a ResourceWarning (unclosed response in a T5 test). Fix in T10.
- Task 3: minor (deferred): show created offline gets kind "season" forever (library.py:416, 896) — user-visible for movies added offline; fix in T10
- Task 3: minor (deferred): coalesce window slides (t reset each merge)
- Task 3: minor (deferred): resolver write doesn't compare media_id read vs now (library.py:884)
- Task 3: minor (deferred): chain worked from stale root if user moves root during pass (resolver.py:242)
- Task 3: minor (deferred): `elsewhere` counts optional entries in other shows (library.py:962)
- Task 3: minor (deferred): "Watched can't be below 0" also used for above-max (library.py:616)
- Task 3: minor (deferred): ids AniList returns nothing for are refetched every pass (no negative cache)
- Task 4: minor (deferred): merge-mode event de-dup by (t,label) could drop two same-second same-label history lines
- Task 3: minor (deferred): _rescue filters on on_list only; use the resolver's has-user-data predicate (library.py ~1017)
- Task 3: minor (deferred): absorb keeps only one show rating/with_who when both set (1.x merge rules; notes are joined)
- Task 9: minor (deferred): broad except in import_list; naive datetime local vs UTC (1.x parity); note doesn't explain merged
- Task 2: minor (deferred, T10 visual check): page background gradient ends ~700px across at 1500px width (seen in T7 screenshots, both looks) — compare with 1.x
- Task 3: minor (deferred, T10, user-visible): resolve.done stays 0 during 'Linking seasons' while shows' chain_at fills in (smoke: 61/72 linked, counter 0/65)
- Task 8: minor (deferred): auto-check toggle when upd null; settings saved optimistically without await (store.js); share window shows relay errors only as toasts; doubtCount rule vs T6 (R23)
- Task 7: minor (deferred): stats.js byId naming; removed shows count in finished but not genres
- Task 6: minor (deferred): Share with friends → Friends page instead of 1.x one-click share code
- Task 6: minor (deferred): entry backs in opened card have no Remove (Move→own card→Remove covers it)
- Task 6: minor (deferred): doubts() reruns each ListView render
- Task 6: minor (deferred): api.js keepalive guard counts chars not bytes (<60000); use Blob size or ~20000
- Final review: minor (deferred): key deleted when sync leaves no season entries (note stays, spread never happens)
- Final review: minor (deferred): duplicate-entry gather can leave two "Rating from X" lines
- Final review: minor (deferred): finish_going_back could tidy stray -wal/-shm when animus.db absent (theoretical on Windows)
- Final review: minor (deferred): Try again answers 400 forever if the 1.x folder was moved after a failed first-start migration (Go back still works)
- Final review: minor (deferred): undoing a change made before the spread can wipe spread values (spread writes no event)
- Final review: minor (deferred): undoing a show removal doesn't restore its saved 1.x progress key (nothing overwritten; seasons not filled from it)
