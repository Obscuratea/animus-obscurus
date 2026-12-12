// store.js in node: "/web/..." imports are mapped to this repo's web/ folder, and fetch is a fake server
// whose replies the test releases in any order.
import { test, before } from "node:test";
import assert from "node:assert/strict";
import * as nodeModule from "node:module";

const WEB = new URL("../", import.meta.url).href;   // .../web/
const toWeb = spec => spec.startsWith("/web/") ? WEB + spec.slice(5) : spec;
if (nodeModule.registerHooks) nodeModule.registerHooks({ resolve: (spec, ctx, next) => next(toWeb(spec), ctx) });
else nodeModule.register("data:text/javascript," + encodeURIComponent(`
  export async function resolve(spec, ctx, next) {
    if (spec.startsWith("/web/")) return next(${JSON.stringify(WEB)} + spec.slice(5), ctx);
    return next(spec, ctx);
  }`));

let S;
const calls = [];   // {body, resolve(json), reject(status, json)}
globalThis.fetch = (url, opt = {}) => new Promise(res => {
  const reply = (status, json) => res({ ok: status < 400, status, text: async () => JSON.stringify(json) });
  calls.push({ url, opt, body: opt.body ? JSON.parse(opt.body) : null, ok: json => reply(200, json), fail: (status, json) => reply(status, json) });
});
const tick = () => new Promise(r => setTimeout(r, 0));

before(async () => { S = await import("../js/store.js"); });

const media = { 1: { id: 1, type: "ANIME", status: "FINISHED", released: 12, next: null }, 2: { id: 2, type: "ANIME", status: "RELEASING", released: 6, next: { episode: 7, at: 1 } } };
const mkShow = (id, watched) => ({ id, type: "anime", title: "S" + id, override: null, status: "watching",
  entries: [{ id: id * 10, media_id: id === 5 ? 2 : 1, kind: "season", season: 1, part: 1, position: 0, counted: true, watched }] });
const change = (show, eventId) => ({ shows: [show], removed: [], media: {}, event: { id: eventId, label: "x", undoable: true } });

async function loadWith(shows) {
  const p = S.load("anime");
  calls.pop().ok({ shows, media, resolve: null });
  await p;
}
const watchedOf = id => S.findShow(id).entries[0].watched;

test("an older reply arriving last doesn't overwrite a newer one", async () => {
  await loadWith([mkShow(4, 0)]);
  const a = S.progress(4, [{ entry_id: 40, watched: 1 }]);
  const b = S.progress(4, [{ entry_id: 40, watched: 2 }]);
  assert.equal(watchedOf(4), 2, "optimistic");
  const [ca, cb] = calls.splice(0);
  cb.ok(change(mkShow(4, 2), 2)); await b;
  assert.equal(watchedOf(4), 2);
  ca.ok(change(mkShow(4, 1), 1)); await a;
  assert.equal(watchedOf(4), 2, "the older reply is ignored for this show");
});

test("in-order replies: the older one doesn't undo the newer local edit", async () => {
  await loadWith([mkShow(4, 0)]);
  const a = S.progress(4, [{ entry_id: 40, watched: 1 }]);
  const b = S.progress(4, [{ entry_id: 40, watched: 2 }]);
  const [ca, cb] = calls.splice(0);
  ca.ok(change(mkShow(4, 1), 1)); await a;
  assert.equal(watchedOf(4), 2, "the newer save is still on its way: keep it");
  cb.ok(change(mkShow(4, 2), 2)); await b;
  assert.equal(watchedOf(4), 2);
});

test("the newest save fails: show the newest server state", async () => {
  await loadWith([mkShow(4, 0)]);
  const a = S.progress(4, [{ entry_id: 40, watched: 1 }]);
  const b = S.progress(4, [{ entry_id: 40, watched: 2 }]);
  const [ca, cb] = calls.splice(0);
  ca.ok(change(mkShow(4, 1), 1)); await a;
  cb.fail(500, { error: "disk full" }); await b;
  assert.equal(watchedOf(4), 1);
});

test("every save fails: back to the show before them", async () => {
  await loadWith([mkShow(4, 3)]);
  const a = S.progress(4, [{ entry_id: 40, watched: 4 }]);
  const b = S.progress(4, [{ entry_id: 40, watched: 5 }]);
  const [ca, cb] = calls.splice(0);
  cb.fail(500, { error: "x" }); await b;
  ca.fail(500, { error: "x" }); await a;
  assert.equal(watchedOf(4), 3);
});

test("a reload during a save keeps the local copy", async () => {
  await loadWith([mkShow(4, 0)]);
  const a = S.progress(4, [{ entry_id: 40, watched: 1 }]);
  const ca = calls.pop();
  await loadWith([mkShow(4, 0)]);
  assert.equal(watchedOf(4), 1);
  ca.ok(change(mkShow(4, 1), 1)); await a;
  assert.equal(watchedOf(4), 1);
});

test("showDeps changes when only a show's media change, not for other media", async () => {
  await loadWith([mkShow(5, 6), mkShow(4, 0)]);
  const d1 = S.showDeps(5);
  S.applyChange({ shows: [], removed: [], media: { 1: { ...media[1], released: 13 } }, event: null });
  assert.ok(S.sameItems(S.showDeps(5), d1), "media 1 is not this show's");
  S.applyChange({ shows: [], removed: [], media: { 2: { ...media[2], released: 7, next: { episode: 8, at: 2 } } }, event: null });
  const d2 = S.showDeps(5);
  assert.ok(!S.sameItems(d2, d1), "its own media changed");
  assert.equal(d2[0], d1[0], "the show object itself is the same");
  assert.ok(!S.sameItems(S.showDeps(4), [S.findShow(4)]), "show 4 has one entry: deps are [show, media]");
});

test("useStore with sameItems redraws on media-only changes (subscriber check)", async () => {
  await loadWith([mkShow(5, 6)]);
  let last = S.showDeps(5), redraws = 0;
  const off = S.subscribe(() => { const now = S.showDeps(5); if (!S.sameItems(now, last)) { redraws++; last = now; } });
  S.applyChange({ shows: [], removed: [], media: { 1: { ...media[1] } }, event: null });
  assert.equal(redraws, 0);
  S.applyChange({ shows: [], removed: [], media: { 2: { ...media[2], released: 8 } }, event: null });
  assert.equal(redraws, 1);
  off();
});

test("a failed settings load keeps the settings already here", async () => {
  const ok = S.loadSettings();
  calls.pop().ok({ theme: { h: 120, s: 50 }, look: "8bin" });
  assert.equal((await ok).look, "8bin");
  const bad = S.loadSettings();
  calls.pop().fail(500, { error: "down" });
  assert.equal(await bad, null);
  assert.deepEqual(S.store.settings.theme, { h: 120, s: 50 });
});

test("keepalive only for bodies under 60000 bytes, not characters", async () => {
  const send = notes => { S.saveSettings({ notes }); const c = calls.pop(); c.ok({}); return c.opt.keepalive; };
  assert.equal(send("a".repeat(50000)), true);
  assert.equal(send("é".repeat(40000)), undefined);   // 40000 characters, 80000 bytes
});

test("Undo from a toast names its change; the server refuses another one", async () => {
  const p = S.undo(7);
  const c = calls.pop();
  assert.equal(c.url, "/api/undo");
  assert.deepEqual(c.body, { event_id: 7 });
  c.fail(409, { error: "Only the latest change can be undone." });
  assert.equal(await p, null);
});
