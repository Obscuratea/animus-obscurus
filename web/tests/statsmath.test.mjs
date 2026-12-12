import { test } from "node:test";
import assert from "node:assert/strict";
import { recap, eventYears, episodesFromEvents, libraryTotals, topGenres, watchHours } from "../js/statsmath.js";

const at = (y, m, d = 10) => Math.floor(new Date(y, m, d, 12).getTime() / 1000);
let id = 0;
const ev = (t, o) => ({ id: ++id, t, show_id: 1, show_type: "anime", show_title: "A", kind: "progress", delta: 1, source: "app", undone: false, media_id: 7, ...o });

test("episodesFromEvents sums deltas from every source and skips undone events", () => {
  const events = [ev(at(2026, 0), { delta: 5 }), ev(at(2026, 1), { delta: 3, source: "v1" }), ev(at(2026, 2), { delta: 2, source: "import" }),
    ev(at(2026, 3), { delta: 4, undone: true }), ev(at(2026, 4), { delta: -1 }), ev(at(2026, 5), { kind: "status", delta: 0 })];
  assert.equal(episodesFromEvents(events), 9);
  assert.equal(episodesFromEvents([ev(at(2026, 0), { delta: -3 })]), 0);
  assert.equal(episodesFromEvents([]), 0);
});

test("eventYears: this year plus event years, newest first", () => {
  const events = [ev(at(2024, 1)), ev(at(2022, 5)), ev(at(2024, 8))];
  assert.deepEqual(eventYears(events, 2026), [2026, 2024, 2022]);
  assert.deepEqual(eventYears(events, 2023), [2024, 2023, 2022]);
  assert.deepEqual(eventYears(undefined, 2026), [2026]);
});

test("recap: months, finished once per show, started, touched", () => {
  const events = [
    ev(at(2025, 11, 30), { delta: 40, show_id: 9 }),                                // other year
    ev(at(2026, 0), { delta: 4 }),
    ev(at(2026, 0, 20), { delta: 6, show_id: 2, show_title: "B" }),
    ev(at(2026, 2), { kind: "started", delta: 1, show_id: 3, show_title: "C" }),
    ev(at(2026, 5), { kind: "finished", delta: 2 }),
    ev(at(2026, 6), { kind: "finished", delta: 0 }),                                // same show again: counted once
    ev(at(2026, 6, 12), { delta: 5, undone: true }),                                // undone
    ev(at(2026, 7), { kind: "meta", delta: 0, show_id: 4, show_title: "D" }),
  ];
  const r = recap(events, 2026);
  assert.equal(r.count, 6);
  assert.deepEqual(r.perMonth, [10, 0, 1, 0, 0, 2, 0, 0, 0, 0, 0, 0]);
  assert.equal(r.eps, 13);
  assert.deepEqual(r.finished, [{ show_id: 1, title: "A", media_id: 7 }]);
  assert.equal(r.started, 1);
  assert.deepEqual(r.touched.sort(), [1, 2, 3]);
  assert.equal(recap(events, 2024).count, 0);
});

test("recap: a month never goes below 0; shows without an id are told apart by title", () => {
  const r = recap([ev(at(2026, 3), { delta: -2 }), ev(at(2026, 3), { kind: "finished", show_id: null, show_title: "X" }),
    ev(at(2026, 3), { kind: "finished", show_id: null, show_title: "Y" })], 2026);
  assert.equal(r.perMonth[3], 0);
  assert.equal(r.finished.length, 2);
});

const media = new Map([
  [10, { genres: ["Action", "Comedy", "Isekai"], chapters: null }], [11, { genres: ["Action"], chapters: 50 }], [12, { genres: ["Drama"] }], [13, { genres: [], tags: ["Romance", "Space", "Romance"] }],
]);
const show = (status, rating, ents) => ({ status, rating, entries: ents.map(([media_id, watched, counted = true]) => ({ media_id, watched, counted })) });

test("libraryTotals: episodes, status rows, ratings, average", () => {
  const shows = [show("watching", 8, [[10, 12], [12, 5]]), show("caught", null, [[10, 3]]), show("finished", 10, [[12, 24, false], [10, 1]]), show("plan", 0, [[10, 0]])];
  const t = libraryTotals(shows, media, "anime");
  assert.equal(t.tracked, 4);
  assert.equal(t.eps, 21);   // the uncounted entry's 24 is left out
  assert.deepEqual(t.statuses, [["watching", 2], ["finished", 1], ["plan", 1]]);
  assert.equal(t.rated, 2);
  assert.equal(t.avg, 9);
  assert.deepEqual(t.ratings, [0, 0, 0, 0, 0, 0, 0, 1, 0, 1]);
  assert.equal(t.finished, 1);
});

test("libraryTotals: manga chapters are capped at the total", () => {
  const t = libraryTotals([show("watching", 5, [[11, 80]]), show("watching", null, [[12, 7]])], media, "manga");
  assert.equal(t.eps, 57);
});

test("topGenres: anime keeps the known genres only, manga keeps all; ties by name", () => {
  const shows = [show("watching", 1, [[10, 1]]), show("watching", 1, [[10, 1], [11, 1]]), show("plan", 1, [[12, 0]])];
  assert.deepEqual(topGenres(shows, media, { onlyKnown: true }), [["Action", 2], ["Comedy", 2], ["Drama", 1]]);
  assert.deepEqual(topGenres(shows, media, { limit: 2 }), [["Action", 2], ["Comedy", 2]]);
  assert.ok(topGenres(shows, media).some(([g]) => g === "Isekai"));
});

test("topGenres: anime reads tags when genres are empty", () => {
  assert.deepEqual(topGenres([show("plan", 1, [[13, 0]])], media, { onlyKnown: true }), [["Romance", 1]]);
  assert.deepEqual(topGenres([show("plan", 1, [[13, 0]])], media), []);
});

test("watchHours", () => {
  assert.equal(watchHours(10), "4");
  assert.equal(watchHours(5), "2");
  assert.equal(watchHours(7), "2.8");
  assert.equal(watchHours(1000), "400");
});
