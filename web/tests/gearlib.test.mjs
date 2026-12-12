import { test } from "node:test";
import assert from "node:assert/strict";
import { nextLang, langName, agoText, friendGroups, mineIndex, mineFor, compare, siteTemplate, hostOf, importKind, isGzip, importNote,
  waitForRestart, changelogBlocks, doubtCount } from "../js/gearlib.js";

test("title language cycles en -> ro -> jp -> en", () => {
  assert.equal(nextLang("en"), "ro"); assert.equal(nextLang("ro"), "jp"); assert.equal(nextLang("jp"), "en");
  assert.equal(nextLang("junk"), "ro");
  assert.equal(langName("jp"), "Japanese (日本語)");
});

test("agoText", () => {
  assert.equal(agoText(1000, 1030), "just now");
  assert.equal(agoText(0, 600), "10 min ago");
  assert.equal(agoText(0, 3 * 3600), "3 h ago");
  assert.equal(agoText(0, 2 * 86400), "2 d ago");
});

const F = (from, items) => ({ from, at: 0, live: false, items });
test("friendGroups merges by id or name, hides, sorts by how many picked", () => {
  const friends = [
    F("Sam", [{ name: "Frieren", id: 1, rating: 9, cover: "" }, { name: "Zeta", id: null, rating: "" }]),
    F("Kim", [{ name: "Frieren (TV)", id: 1, rating: 8, cover: "http://c" }, { name: "alpha", id: null, rating: "" }, { name: "ZETA", id: null, rating: "" }]),
    F("Lee", [{ name: "Only Lee", id: 5 }]),
  ];
  const g = friendGroups(friends, new Set(["Lee"]));
  assert.deepEqual(g.map(x => x.by.length), [2, 2, 1]);
  assert.equal(g[0].m.name, "Frieren");
  assert.equal(g[0].m.cover, "http://c");   // took the cover from the second friend
  assert.equal(g[1].m.name, "Zeta");
  assert.equal(g[2].m.name, "alpha");
});

const show = (id, title, root, rec, extra = {}) => ({ id, title, aliases: [], root, rec, entries: [{ media_id: root }, ...(extra.parts || []).map(p => ({ media_id: p }))], ...extra });
test("compare splits a friend's picks four ways", () => {
  const mine = [show(1, "Frieren", 100, true), show(2, "Bleach", 200, false, { parts: [201] }), show(3, "Mine only", 300, true), show(4, "Plain", 400, false)];
  const idx = mineIndex(mine);
  const f = F("Sam", [{ name: "frieren", id: null }, { name: "Bleach TYBW", id: 201 }, { name: "New one", id: 999 }]);
  const r = compare(f, idx);
  assert.deepEqual(r.both.map(([, s]) => s.title), ["Frieren"]);
  assert.deepEqual(r.onList.map(([, s]) => s.title), ["Bleach"]);
  assert.deepEqual(r.notYet.map(m => m.name), ["New one"]);
  assert.deepEqual(r.onlyMine.map(s => s.title), ["Mine only"]);
  assert.equal(mineFor({ name: "x", id: 400 }, idx).title, "Plain");
  assert.equal(mineFor({ name: "x", id: null }, idx), null);
});

test("siteTemplate puts {q} where naruto was", () => {
  assert.deepEqual(siteTemplate("https://s.tv/search?q=naruto&x=1"), { value: "https://s.tv/search?q={q}&x=1", note: "" });
  assert.equal(siteTemplate("https://s.tv/search?q={q}").value, "https://s.tv/search?q={q}");
  assert.equal(siteTemplate("").value, "");
  assert.ok(siteTemplate("not a link").error);
  assert.match(siteTemplate("https://s.tv/home").note, /naruto/);
  assert.equal(siteTemplate("https://s.tv/home").value, "https://s.tv/home");
});

test("hostOf", () => {
  assert.deepEqual(hostOf("https://www.s.tv/search?q={q}"), { host: "www.s.tv", origin: "https://www.s.tv" });
  assert.deepEqual(hostOf(""), { host: "", origin: "" });
});

test("importKind from the name, then from the start of the file", () => {
  assert.equal(importKind("animelist_1.xml"), "mal");
  assert.equal(importKind("animelist_1.xml.gz"), "mal");
  assert.equal(importKind("export.GZ"), "mal");
  assert.equal(importKind("list.json"), "animeplanet");
  assert.equal(importKind("noext", "  <?xml version"), "mal");
  assert.equal(importKind("noext", '[{"name"'), "animeplanet");
  assert.equal(importKind("noext", "{"), "animeplanet");
  assert.equal(importKind("notes.txt", "hello"), null);
  assert.ok(isGzip("a.xml.GZ")); assert.ok(!isGzip("a.xml"));
});

test("importNote words", () => {
  assert.equal(importNote("MyAnimeList", { added: 3, skipped: 1, merged: 0, wont: 0, events: 0 }), "Added 3 shows from MyAnimeList (1 already on your list). Covers fill in as the matching runs.");
  assert.equal(importNote("X", { added: 0, skipped: 2, merged: 0 }), "Nothing new: all 2 shows are already on your list");
  assert.match(importNote("X", { added: 1, wont: 2, events: 1, note: "Hello" }), /^Added 1 show from X\. 2 "won't watch" were left out\. Watch dates for 1 show went into Stats\. Hello\./);
});

test("waitForRestart: wanted version, or back after being down", async () => {
  const wait = async () => {};
  let n = 0;
  assert.equal(await waitForRestart(async () => (++n < 3 ? { version: "2.0.0" } : { version: "2.1.0" }), { want: "2.1.0", wait }), true);
  let m = 0;
  assert.equal(await waitForRestart(async () => { if (++m < 3) throw new Error("down"); return { version: "2.0.0" }; }, { from: "2.0.0", wait }), true);
  assert.equal(await waitForRestart(async () => ({ version: "2.0.0" }), { from: "2.0.0", tries: 4, wait }), false);   // never went down, never changed
  assert.equal(await waitForRestart(async () => { throw new Error("down"); }, { want: "2.1.0", tries: 3, wait }), false);
});

test("changelogBlocks: headings, bullets, bold; never HTML", () => {
  const b = changelogBlocks("# Title\n\n## 2.0\n- one **bold** two\n- <b>x</b>\nplain");
  assert.deepEqual(b.map(x => x.t), ["h2", "h3", "ul", "p"]);
  assert.deepEqual(b[2].items[0], [{ b: false, s: "one " }, { b: true, s: "bold" }, { b: false, s: " two" }]);
  assert.equal(b[2].items[1][0].s, "<b>x</b>");   // kept as text; the page prints it as text
  assert.equal(changelogBlocks("")[0].parts[0].s, "No changelog found.");
});

test("doubtCount counts shows Check matches lists (model.needsCheck)", () => {
  const e = (media_id, conf, extra = {}) => ({ media_id, on_list: true, query: "Some Show", match: { conf, manual: false, ok: false, at: 1, ...extra } });
  const media = new Map([1, 2, 3, 4, 5, 6].map(id => [id, { id, format: "TV" }]));
  media.set(7, { id: 7, format: "SPECIAL" });
  const shows = [{ entries: [e(1, 1)] }, { entries: [e(2, 0.5)] }, { entries: [e(null, null)] }, { entries: [e(3, 0.5, { ok: true })] },
    { entries: [e(4, 0.5, { manual: true })] }, { entries: [e(5, 0.9), e(6, 0.6)] },
    { entries: [e(7, 0.9)] },                                   // a special matched to a plain name
    { entries: [e(null, null, { at: null })] },                 // not tried yet
    { entries: [{ ...e(2, 0.5), on_list: false }] }];          // an extra off the list
  assert.equal(doubtCount(shows, media), 4);
});
