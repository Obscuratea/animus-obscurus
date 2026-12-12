import { test } from "node:test";
import assert from "node:assert/strict";
import { watchUrl, toTemplate, siteSearch } from "../js/links.js";

test("watchUrl replaces every {ep}", () => {
  assert.equal(watchUrl("https://site.tv/show-{ep}/watch?e={ep}", 7), "https://site.tv/show-7/watch?e=7");
});

test("watchUrl builds old Miruro links with ?ep=", () => {
  assert.equal(watchUrl("https://www.miruro.tv/watch/12345/frieren", 3), "https://www.miruro.tv/watch/12345/frieren?ep=3");
  assert.equal(watchUrl("https://www.miruro.to/info/999", 2), "https://www.miruro.to/watch/999?ep=2");
});

test("watchUrl leaves other links as they are", () => {
  assert.equal(watchUrl("https://site.tv/watch/123/x", 4), "https://site.tv/watch/123/x");
  assert.equal(watchUrl("", 4), "");
});

test("toTemplate swaps the episode number for {ep}", () => {
  assert.equal(toTemplate("https://site.tv/show/episode-5", 5), "https://site.tv/show/episode-{ep}");
  assert.equal(toTemplate("https://site.tv/watch?id=40&ep=5", 5), "https://site.tv/watch?id=40&ep={ep}");
});

test("toTemplate prefers a labelled ep-12 over a bare 12", () => {
  assert.equal(toTemplate("https://site.tv/ep-12/show-12-season", 12), "https://site.tv/ep-{ep}/show-12-season");
  assert.equal(toTemplate("https://site.tv/12/watch/e12", 12), "https://site.tv/12/watch/e{ep}");
});

test("toTemplate takes the last hit when none is labelled", () => {
  assert.equal(toTemplate("https://site.tv/3/show/3", 3), "https://site.tv/3/show/{ep}");
});

test("toTemplate skips numbers that are part of a longer number", () => {
  assert.equal(toTemplate("https://site.tv/anime-1234/ep-12", 12), "https://site.tv/anime-1234/ep-{ep}");
  assert.equal(toTemplate("https://site.tv/anime-1234", 12), null);
  assert.equal(toTemplate("https://12.site.tv/watch/x", 12), null, "the host is not searched");
});

test("toTemplate keeps a link that already has {ep}", () => {
  assert.equal(toTemplate("https://site.tv/ep-{ep}", 4), "https://site.tv/ep-{ep}");
});

test("toTemplate returns null for something that isn't a web link", () => {
  assert.equal(toTemplate("not a link 5", 5), null);
});

test("siteSearch puts the title into {q}", () => {
  assert.equal(siteSearch("https://site.tv/search?q={q}", "Spy x Family"), "https://site.tv/search?q=Spy%20x%20Family");
  assert.equal(siteSearch("", "x"), "");
});
