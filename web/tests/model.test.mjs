import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  status, view, posText, stepSets, setPosSets, seasonJumpSets, finishSets, tabOf, inTab, STATUS_LABELS,
} from "../js/model.js";

const CASES = JSON.parse(readFileSync(new URL("../../tests/fixtures/status_cases.json", import.meta.url)));

test("fixture has the cases design.md asks for", () => {
  assert.ok(CASES.length >= 15);
  for (const s of ["hold", "dropped", "finished", "upcoming", "plan", "watching", "caught"])
    assert.ok(CASES.some(c => c.status === s), "no case for " + s);
});

for (const c of CASES) {
  test("status: " + c.name, () => {
    assert.equal(status(c.show, c.media), c.status);
    assert.equal(view(c.show, c.media).status, c.status);
  });
  test("posText: " + c.name, () => {
    const v = view(c.show, c.media);
    assert.equal(posText(v, "season", c.show.type), c.posText.season);
    assert.equal(posText(v, "overall", c.show.type), c.posText.overall);
  });
}

// ---- helpers for the action tests
let nid = 1000;
const ent = (o) => ({ id: ++nid, media_id: null, kind: "season", season: 1, part: 1, counted: true, on_list: true, watched: 0, link: "", ...o });
const show = (entries, o = {}) => ({ id: 1, type: "anime", title: "T", override: null, rec: false, pinned: false,
  entries: entries.map((e, i) => ({ ...e, position: i })), ...o });
const anime = (id, o = {}) => ({ id, type: "ANIME", format: "TV", status: "FINISHED", released: 12, episodes: 12, next: null, titles: { en: "A" + id }, ...o });
const manga = (id, o = {}) => ({ id, type: "MANGA", format: "MANGA", status: "FINISHED", chapters: 50, released: null, next: null, titles: { en: "M" + id }, ...o });
const media = (...ms) => new Map(ms.map(m => [m.id, m]));   // the store passes a Map; the fixture passes a plain object
const apply = (sh, sets) => ({ ...sh, entries: sh.entries.map(e => { const s = sets.find(x => x.entry_id === e.id); return s ? { ...e, watched: s.watched } : e; }) });

test("media can be a Map or a plain object", () => {
  const sh = show([ent({ media_id: 5, watched: 3 })]);
  assert.equal(status(sh, media(anime(5))), "watching");
  assert.equal(status(sh, { 5: anime(5) }), "watching");
});

test("view is memoised per show object and follows media changes", () => {
  const sh = show([ent({ media_id: 5, watched: 3 })]);
  const m = media(anime(5));
  assert.equal(view(sh, m), view(sh, m));
  const m2 = media(anime(5, { released: 3 }));
  assert.equal(view(sh, m2).status, "finished");
});

test("next: one past the current episode, rolling into the next season", () => {
  const a = ent({ media_id: 1, watched: 12 }), b = ent({ media_id: 2, season: 2, watched: 4 });
  const sh = show([a, b]), m = media(anime(1), anime(2));
  const nx = view(sh, m).next;
  assert.equal(nx.entry.id, b.id); assert.equal(nx.season, 2); assert.equal(nx.ep, 5);
  const done = show([ent({ media_id: 1, watched: 12 }), ent({ media_id: 2, season: 2, watched: 0 })]);
  assert.deepEqual([view(done, m).next.season, view(done, m).next.ep], [2, 1]);
});

test("next: episode numbers run on across the parts of one season", () => {
  const p1 = ent({ media_id: 1, watched: 12 }), p2 = ent({ media_id: 2, part: 2, watched: 2 });
  const nx = view(show([p1, p2]), media(anime(1), anime(2))).next;
  assert.equal(nx.entry.id, p2.id); assert.equal(nx.ep, 15);
  assert.equal(nx.linkEntry.id, p1.id, "the season's link lives on its first part");
});

test("next: null when caught up or the next season is not out", () => {
  const m = media(anime(1), anime(2, { status: "NOT_YET_RELEASED", released: null }));
  assert.equal(view(show([ent({ media_id: 1, watched: 12 }), ent({ media_id: 2, season: 2 })]), m).next, null);
  const air = media(anime(3, { status: "RELEASING", released: 6, next: { episode: 7, at: 1 } }));
  assert.equal(view(show([ent({ media_id: 3, watched: 6 })]), air).next, null);
});

test("next: unknown length keeps counting up", () => {
  const m = media(anime(1, { status: "RELEASING", released: null, episodes: null }));
  assert.equal(view(show([ent({ media_id: 1, watched: 40 })]), m).next.ep, 41);
});

test("next: a movie always plays", () => {
  const m = media(anime(1, { format: "MOVIE", released: 1, episodes: 1 }));
  assert.equal(view(show([ent({ media_id: 1, kind: "movie", watched: 1 })]), m).next.ep, 1);
});

test("next: optional entries are skipped", () => {
  const a = ent({ media_id: 1, watched: 12 }), o = ent({ media_id: 2, kind: "ova", counted: false });
  assert.equal(view(show([a, o]), media(anime(1), anime(2, { format: "OVA", released: 2 }))).next, null);
});

test("stepSets +1 marks the next episode and rolls into the next season", () => {
  const a = ent({ media_id: 1, watched: 11 }), b = ent({ media_id: 2, season: 2 });
  const m = media(anime(1), anime(2));
  let sh = show([a, b]);
  assert.deepEqual(stepSets(sh, m, 1), [{ entry_id: a.id, watched: 12 }]);
  sh = apply(sh, stepSets(sh, m, 1));
  assert.deepEqual(stepSets(sh, m, 1), [{ entry_id: b.id, watched: 1 }]);
});

test("stepSets +1 finishes the show after the last episode", () => {
  const a = ent({ media_id: 1, watched: 11 }), m = media(anime(1));
  const sh = apply(show([a]), stepSets(show([a]), m, 1));
  assert.equal(status(sh, m), "finished");
  assert.deepEqual(stepSets(sh, m, 1), [], "nothing newer: no change");
});

test("stepSets -1 takes back the last watched episode", () => {
  const a = ent({ media_id: 1, watched: 12 }), b = ent({ media_id: 2, season: 2, watched: 1 });
  const m = media(anime(1), anime(2));
  let sh = show([a, b]);
  assert.deepEqual(stepSets(sh, m, -1), [{ entry_id: b.id, watched: 0 }]);
  sh = apply(sh, stepSets(sh, m, -1));
  assert.deepEqual(stepSets(sh, m, -1), [{ entry_id: a.id, watched: 11 }]);
  assert.deepEqual(stepSets(show([ent({ media_id: 1 })]), m, -1), []);
});

test("stepSets on a movie marks it watched", () => {
  const mv = ent({ media_id: 1, kind: "movie" });
  assert.deepEqual(stepSets(show([mv]), media(anime(1, { format: "MOVIE", released: 1 })), 1), [{ entry_id: mv.id, watched: 1 }]);
});

test("stepSets works on manga chapters", () => {
  const e = ent({ media_id: 1, kind: "manga", season: null, part: null, watched: 49 });
  const m = media(manga(1));
  assert.deepEqual(stepSets(show([e], { type: "manga" }), m, 1), [{ entry_id: e.id, watched: 50 }]);
  const full = { ...e, watched: 50 };
  assert.deepEqual(stepSets(show([full], { type: "manga" }), m, 1), [], "disabled at the last chapter");
  const ongoing = media(manga(1, { status: "RELEASING", chapters: null }));
  assert.deepEqual(stepSets(show([full], { type: "manga" }), ongoing, 1), [{ entry_id: e.id, watched: 51 }]);
});

test("setPosSets in season mode fills earlier seasons and spreads over parts", () => {
  const s1 = ent({ media_id: 1, watched: 12 }), p1 = ent({ media_id: 2, season: 2, watched: 3 }), p2 = ent({ media_id: 3, season: 2, part: 2 });
  const s3 = ent({ media_id: 4, season: 3, watched: 2 });
  const m = media(anime(1), anime(2), anime(3), anime(4));
  const sh = show([s1, p1, p2, s3]);
  // the card is at S2 (first season not done); typing 15 means S2 E15
  const sets = setPosSets(sh, m, 15, "season");
  assert.deepEqual(sets, [{ entry_id: p1.id, watched: 12 }, { entry_id: p2.id, watched: 3 }, { entry_id: s3.id, watched: 0 }]);
});

test("setPosSets in overall mode spreads over every counted season", () => {
  const s1 = ent({ media_id: 1 }), s2 = ent({ media_id: 2, season: 2 });
  const m = media(anime(1), anime(2));
  assert.deepEqual(setPosSets(show([s1, s2]), m, 14, "overall"), [{ entry_id: s1.id, watched: 12 }, { entry_id: s2.id, watched: 2 }]);
});

test("setPosSets on a single entry clamps to what is out", () => {
  const e = ent({ media_id: 1, kind: "manga", season: null, part: null, watched: 3 });
  assert.deepEqual(setPosSets(show([e], { type: "manga" }), media(manga(1)), 80, "season"), [{ entry_id: e.id, watched: 50 }]);
  assert.deepEqual(setPosSets(show([e], { type: "manga" }), media(manga(1)), -4, "season"), [{ entry_id: e.id, watched: 0 }]);
  assert.deepEqual(setPosSets(show([e], { type: "manga" }), media(manga(1)), 3, "season"), [], "unchanged: no sets");
});

test("seasonJumpSets lands on E1 of the season when watching, E0 otherwise", () => {
  const s1 = ent({ media_id: 1, watched: 4 }), s2 = ent({ media_id: 2, season: 2 }), s3 = ent({ media_id: 3, season: 3 });
  const m = media(anime(1), anime(2), anime(3));
  assert.deepEqual(seasonJumpSets(show([s1, s2, s3]), m, 2), [{ entry_id: s1.id, watched: 12 }, { entry_id: s2.id, watched: 1 }]);
  const fresh = show([ent({ media_id: 1 }), ent({ media_id: 2, season: 2 })]);
  assert.deepEqual(seasonJumpSets(fresh, m, 2), [{ entry_id: fresh.entries[0].id, watched: 12 }]);
  const back = show([ent({ media_id: 1, watched: 12 }), ent({ media_id: 2, season: 2, watched: 5 })]);
  assert.deepEqual(seasonJumpSets(back, m, 1), [{ entry_id: back.entries[0].id, watched: 1 }, { entry_id: back.entries[1].id, watched: 0 }]);
});

test("finishSets fills every counted entry that has a known length", () => {
  const a = ent({ media_id: 1, watched: 3 }), b = ent({ media_id: 2, season: 2 }), o = ent({ media_id: 3, kind: "ova", counted: false });
  const u = ent({ media_id: 4, season: 3 });
  const m = media(anime(1), anime(2), anime(3, { released: 2 }), anime(4, { released: null }));
  assert.deepEqual(finishSets(show([a, b, o, u]), m), [{ entry_id: a.id, watched: 12 }, { entry_id: b.id, watched: 12 }]);
});

test("tabs: watching holds caught; airing and rec are extra tabs", () => {
  const air = media(anime(1, { status: "RELEASING", released: 6, next: { episode: 7, at: 1 } }));
  const caught = show([ent({ media_id: 1, watched: 6 })], { rec: true });
  assert.equal(tabOf(caught, air), "watching");
  assert.ok(inTab(caught, air, "watching"));
  assert.ok(inTab(caught, air, "airing"));
  assert.ok(inTab(caught, air, "rec"));
  assert.ok(inTab(caught, air, "all"));
  assert.ok(!inTab(caught, air, "plan"));
  const soon = media(anime(1, { status: "NOT_YET_RELEASED", released: null, next: { episode: 1, at: 1 } }));
  const up = show([ent({ media_id: 1 })]);
  assert.equal(tabOf(up, soon), "upcoming");
  assert.ok(!inTab(up, soon, "airing"), "upcoming shows stay out of Airing");
});

test("status labels for both types", () => {
  assert.equal(STATUS_LABELS.anime.watching, "Watching");
  assert.equal(STATUS_LABELS.manga.watching, "Reading");
  assert.equal(STATUS_LABELS.manga.plan, "Plan to read");
  assert.equal(STATUS_LABELS.anime.caught, "Caught up");
});

import { listIds } from "../js/model.js";
test("listIds: media ids of every entry, unmatched ones skipped", () => {
  const ids = listIds([{ entries: [{ media_id: 5 }, { media_id: null }] }, { entries: [{ media_id: 9 }, { media_id: 5 }] }]);
  assert.deepEqual([...ids].sort(), [5, 9]);
  assert.equal(listIds([]).size, 0);
});
