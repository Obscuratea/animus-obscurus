import { test } from "node:test";
import assert from "node:assert/strict";
import {
  matchesSearch, passes, emptyFilters, filtersOn, filterOptions, sortShows, tabCounts, continuePicks, matchDoubt, doubts,
  duplicateGroups, saver, shownTitle, premiereText, untilText, airText, epOptions, savedTab, leadEntry, mangaKind, hasNew,
} from "../js/listmodel.js";
import { view } from "../js/model.js";

let nid = 5000;
const ent = o => ({ id: ++nid, media_id: null, kind: "season", season: 1, part: 1, counted: true, on_list: true, watched: 0, link: "",
  query: "", match: { conf: 1, manual: false, ok: false, search: null }, ...o });
let sid = 0;
const show = (entries, o = {}) => ({ id: ++sid, type: "anime", title: "Show " + sid, aliases: [], override: null, rec: false, pinned: false,
  rating: null, with: "", notes: "", added_at: 1000 + sid, root: entries[0]?.media_id ?? null,
  entries: entries.map((e, i) => ({ ...e, position: i })), ...o });
const anime = (id, o = {}) => ({ id, type: "ANIME", format: "TV", status: "FINISHED", released: 12, episodes: 12, next: null,
  titles: { en: "A" + id, ro: "Ro" + id, jp: "Jp" + id }, year: 2020, tags: [], rating: null, ...o });
const media = (...ms) => new Map(ms.map(m => [m.id, m]));

test("search: saved title, other names and the shown title", () => {
  const m = media(anime(1, { titles: { en: "Frieren", ro: "Sousou no Frieren", jp: "葬送のフリーレン" } }));
  const s = show([ent({ media_id: 1 })], { title: "Frieren: Beyond Journey's End", aliases: ["Frieren S2"] });
  assert.ok(matchesSearch(s, m, "beyond", "en"));
  assert.ok(matchesSearch(s, m, "frieren s2", "en"));
  assert.ok(!matchesSearch(s, m, "sousou", "en"));
  assert.ok(matchesSearch(s, m, "sousou", "ro"));
  assert.ok(matchesSearch(s, m, "", "en"));
  assert.equal(shownTitle(s, m, "jp"), "葬送のフリーレン");
  assert.equal(shownTitle(s, m, "en"), "Frieren: Beyond Journey's End");
  assert.equal(shownTitle(show([ent()], { title: "Typed" }), m, "ro"), "Typed");
});

test("filters: year, age rating (incl. not rated yet), with, tags (AND)", () => {
  const m = media(anime(1, { year: 2019, rating: "PG-13", tags: ["Action", "Space"] }), anime(2, { year: 2023, rating: null, tags: ["Action"] }));
  const a = show([ent({ media_id: 1 })], { with: "Sam, Alex" });
  const b = show([ent({ media_id: 2 })]);
  const c = show([ent()]);   // unmatched: no details
  const f = emptyFilters();
  assert.ok(!filtersOn(f));
  assert.ok([a, b, c].every(s => passes(s, m, f)));
  const pick = o => [a, b, c].filter(s => passes(s, m, { ...emptyFilters(), ...o })).map(s => s.id);
  assert.deepEqual(pick({ year: "2019" }), [a.id]);
  assert.deepEqual(pick({ rating: "PG-13" }), [a.id]);
  assert.deepEqual(pick({ rating: "none" }), [b.id, c.id]);
  assert.deepEqual(pick({ with: "alex" }), [a.id]);
  assert.deepEqual(pick({ tags: ["Action"] }), [a.id, b.id]);
  assert.deepEqual(pick({ tags: ["Action", "Space"] }), [a.id]);
  assert.ok(filtersOn({ ...emptyFilters(), tags: ["Action"] }));
  const o = filterOptions([a, b, c], m);
  assert.deepEqual(o.years, ["2023", "2019"]);
  assert.deepEqual(o.ratings, [["PG-13", 1]]);
  assert.equal(o.unrated, 2);
  assert.deepEqual(o.with, [["alex", "Alex"], ["sam", "Sam"]]);
  assert.deepEqual(o.tags, [["Action", 2], ["Space", 1]]);
});

test("sorting: pinned first, then the chosen sort; Recently added is newest first; Airing by soonest", () => {
  const m = media(anime(1, { year: 2001, mal_score: 8.1, mal_pop: 50 }), anime(2, { year: 2010, al_score: 90, mal_pop: 5 }),
    anime(3, { year: 2005, status: "RELEASING", released: 3, next: { episode: 4, at: 500 } }),
    anime(4, { year: null, status: "RELEASING", released: 3, next: { episode: 4, at: 100 } }));
  const a = show([ent({ media_id: 1 })], { title: "Bravo", added_at: 10, rating: 5 });
  const b = show([ent({ media_id: 2 })], { title: "alpha", added_at: 30, rating: 9 });
  const c = show([ent({ media_id: 3, watched: 1 })], { title: "Charlie", added_at: 20, pinned: true });
  const d = show([ent({ media_id: 4, watched: 1 })], { title: "Delta", added_at: 5 });
  const ids = (sort, tab = "all") => sortShows([a, b, c, d], m, sort, tab).map(s => s.title);
  assert.deepEqual(ids("az"), ["Charlie", "alpha", "Bravo", "Delta"]);
  assert.deepEqual(ids("za"), ["Charlie", "Delta", "Bravo", "alpha"]);
  assert.deepEqual(ids("added"), ["Charlie", "alpha", "Bravo", "Delta"]);
  assert.deepEqual(ids("year"), ["Charlie", "alpha", "Bravo", "Delta"]);
  assert.deepEqual(ids("rating"), ["Charlie", "alpha", "Bravo", "Delta"]);
  assert.deepEqual(ids("mal"), ["Charlie", "alpha", "Bravo", "Delta"]);   // AniList 90 -> 9.0 beats MAL 8.1
  assert.deepEqual(ids("malpop"), ["Charlie", "alpha", "Bravo", "Delta"]);
  assert.deepEqual(ids("az", "airing"), ["Charlie", "Delta", "alpha", "Bravo"]);   // pinned, then soonest, then no airing
  c.pinned = false;
  assert.deepEqual(sortShows([a, b, c, d], m, "az", "airing").map(s => s.title), ["Delta", "Charlie", "alpha", "Bravo"]);
});

test("tab counts: watching holds caught up; Upcoming, Recommended, Airing and All", () => {
  const m = media(anime(1), anime(2, { status: "RELEASING", released: 5, next: { episode: 6, at: 9 } }),
    anime(3, { status: "NOT_YET_RELEASED", released: null }), anime(4));
  const shows = [
    show([ent({ media_id: 1, watched: 3 })], { rec: true }),        // watching
    show([ent({ media_id: 2, watched: 5 })]),                       // caught up + airing
    show([ent({ media_id: 3 })]),                                   // upcoming
    show([ent({ media_id: 4 })]),                                   // plan
    show([ent({ media_id: 4, watched: 12 })], { override: "hold" }),
    show([ent({ media_id: 1, watched: 12 })]),                      // finished
  ];
  const c = tabCounts(shows, m, "anime");
  assert.deepEqual(c, { watching: 2, hold: 1, plan: 1, upcoming: 1, finished: 1, dropped: 0, rec: 1, all: 6, airing: 1 });
  const mc = tabCounts(shows.map(s => ({ ...s, type: "manga" })), m, "manga");
  assert.equal(mc.all, 6);
  assert.ok(!("airing" in mc) && !("rec" in mc));
});

test("continue shelf: shows being watched with a next episode, newest activity first, at most n", () => {
  const m = media(anime(1), anime(2), anime(3, { status: "RELEASING", released: 4, next: { episode: 5, at: 9 } }), anime(4));
  const a = show([ent({ media_id: 1, watched: 2 })]);
  const b = show([ent({ media_id: 2, watched: 5 })]);
  const caught = show([ent({ media_id: 3, watched: 4 })]);           // nothing out to watch next
  const done = show([ent({ media_id: 4, watched: 12 })]);            // finished
  const quiet = show([ent({ media_id: 1, watched: 1 })]);            // never in the log
  const ev = [
    { show_id: a.id, kind: "progress", t: 100 }, { show_id: b.id, kind: "started", t: 300 }, { show_id: a.id, kind: "progress", t: 200 },
    { show_id: caught.id, kind: "progress", t: 400 }, { show_id: done.id, kind: "progress", t: 500 }, { show_id: a.id, kind: "meta", t: 900 },
    { show_id: null, kind: "progress", t: 999 },
  ];
  assert.deepEqual(continuePicks([a, b, caught, done, quiet], m, ev).map(s => s.id), [b.id, a.id]);
  assert.deepEqual(continuePicks([a, b], m, ev, 1).map(s => s.id), [b.id]);
  assert.deepEqual(continuePicks([a, b], m, []), []);
});

test("match doubts (1.x reasons); manual and approved matches are left alone", () => {
  const m = media(anime(1, { format: "OVA" }), anime(2, { format: "TV" }), anime(3, { format: "MOVIE" }));
  assert.equal(matchDoubt(ent({ media_id: null, query: "X", match: { at: 1790000000 } }), m), "Not found");
  assert.equal(matchDoubt(ent({ media_id: null, query: "X", match: { at: null } }), m), "");   // matching hasn't tried it yet
  assert.equal(matchDoubt(ent({ media_id: 1, query: "Bleach", match: { conf: 0.9 } }), m), "Matched to an OVA");
  assert.equal(matchDoubt(ent({ media_id: 1, query: "Bleach OVA", match: { conf: 0.9 } }), m), "");
  assert.equal(matchDoubt(ent({ media_id: 1, query: "Bleach", match: { conf: 0.96 } }), m), "");
  assert.equal(matchDoubt(ent({ media_id: 2, query: "Bleach Specials", match: { conf: 1 } }), m), "No separate entry found, matched to the main series");
  assert.equal(matchDoubt(ent({ media_id: 3, query: "Bleach recap", match: { conf: 1 } }), m), "No separate entry found, matched to the movie");
  assert.equal(matchDoubt(ent({ media_id: 2, query: "Blech", match: { conf: 0.6 } }), m), "Title is only a loose fit");
  assert.equal(matchDoubt(ent({ media_id: 2, query: "Blech", match: { conf: 0.6, manual: true } }), m), "");
  assert.equal(matchDoubt(ent({ media_id: 2, query: "Blech", match: { conf: 0.6, ok: true } }), m), "");
  assert.equal(matchDoubt(ent({ media_id: 2, query: "", match: { conf: null } }), m), "");               // added by the chain
  assert.equal(matchDoubt(ent({ media_id: null, query: "X", on_list: false }), m), "");                // optional
  const s = show([ent({ media_id: 2, query: "Blech", match: { conf: 0.6 } }), ent({ media_id: 1, query: "", match: {} })]);
  assert.deepEqual(doubts([s], m).map(d => d.why), ["Title is only a loose fit"]);
});

test("duplicates: shows sharing a season entry group together, shortest title kept first", () => {
  const a = show([ent({ media_id: 10 }), ent({ media_id: 11, season: 2 })], { title: "Show Season 2" });
  const b = show([ent({ media_id: 10 })], { title: "Show" });
  const c = show([ent({ media_id: 11, season: 2 })], { title: "Show 2nd Season" });
  const d = show([ent({ media_id: 20, kind: "movie", season: null })], { title: "Movie" });
  const e = show([ent({ media_id: 20, kind: "movie", season: null })], { title: "Movie again" });   // movies are skipped, as in 1.x
  const f = show([ent()], { title: "Unmatched" });
  const g = duplicateGroups([a, b, c, d, e, f]);
  assert.equal(g.length, 1);
  assert.deepEqual(g[0].map(s => s.title), ["Show", "Show Season 2", "Show 2nd Season"]);
});

test("small helpers", () => {
  assert.equal(premiereText({ start: { year: 2027, month: 4, day: 3 } }), "Premieres Apr 3, 2027");
  assert.equal(premiereText({ start: { year: 2027 } }), "Premieres 2027");
  assert.equal(premiereText(null), "Premiere date not announced");
  const now = 1_000_000_000_000, at = s => now / 1000 + s;
  assert.equal(untilText(at(-5), now), "now");
  assert.equal(untilText(at(12 * 60 + 30), now), "12m");
  assert.equal(untilText(at(3 * 3600 + 600), now), "3h 10m");
  assert.equal(untilText(at(2 * 86400 + 3 * 3600 + 5), now), "2d 3h");
  assert.deepEqual(epOptions(2, 3).map(o => o[1]), ["E–", "E1", "E2", "E3"]);
  assert.equal(epOptions(5, null).length, 18);   // E– plus 5 + 12 more
  assert.equal(epOptions(30, 24).length, 31);    // never below where you are
  assert.equal(savedTab("started", "anime"), "watching");
  assert.equal(savedTab("recs", "anime"), "rec");
  assert.equal(savedTab("rec", "manga"), "watching");
  assert.equal(savedTab("airing", "anime"), "airing");
  assert.equal(savedTab(null, "anime"), "watching");
  assert.equal(mangaKind({ country: "KR", format: "MANGA" }), "Manhwa");
  assert.equal(mangaKind({ country: "JP", format: "ONE_SHOT" }), "One-shot");
});

test("air line counts season episodes across parts; lead entry is the root's", () => {
  const m = media(anime(1, { released: 12 }), anime(2, { status: "RELEASING", released: 3, next: { episode: 4, at: 2_000_000_000 } }),
    anime(3, { released: 10 }));
  const s = show([ent({ media_id: 3, watched: 10 }), ent({ media_id: 1, season: 2, watched: 12 }), ent({ media_id: 2, season: 2, part: 2, watched: 3 })]);
  const v = view(s, m);
  assert.match(airText(s, v, m, 1_000_000_000_000), /^S2 E16 airs in /);
  assert.ok(!hasNew(v));
  const one = show([ent({ media_id: 2, watched: 1 })]);
  assert.match(airText(one, view(one, m), m), /^E4 airs in /);
  assert.ok(hasNew(view(one, m)));
  const r = show([ent({ media_id: 9, on_list: false }), ent({ media_id: 7 })], { root: 7 });
  assert.equal(leadEntry(r).media_id, 7);
});

test("autosave: saves 600 ms after the last keystroke, flushes on close, skips unchanged values", () => {
  let now = 0, q = [];
  const t = { set: (fn, ms) => { const x = { at: now + ms, fn }; q.push(x); return x; }, clear: x => { q = q.filter(y => y !== x); } };
  const tick = ms => { now += ms; for (const x of q.filter(x => x.at <= now)) { q = q.filter(y => y !== x); x.fn(); } };
  const saved = [];
  const s = saver(v => saved.push(v), "old", 600, t);
  s.input("a"); tick(300); s.input("ab"); tick(599);
  assert.deepEqual(saved, []);
  tick(1);
  assert.deepEqual(saved, ["ab"]);
  s.input("abc"); s.flush();                       // the card closes before the timer
  assert.deepEqual(saved, ["ab", "abc"]);
  tick(1000);
  assert.deepEqual(saved, ["ab", "abc"]);          // the timer was cleared: no second save
  s.flush();
  assert.deepEqual(saved, ["ab", "abc"]);          // nothing pending
  s.input("abc"); s.flush();
  assert.deepEqual(saved, ["ab", "abc"]);          // same as last saved
  s.set("from undo"); s.input("from undo"); s.flush();
  assert.deepEqual(saved, ["ab", "abc"]);
});
