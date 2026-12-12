// Plain logic for the Friends page and the gear / import-export panels (no DOM, no store), so node can test it.
import { needsCheck } from "./model.js";

export const TITLE_LANGS = [["en", "English"], ["ro", "Japanese (romaji)"], ["jp", "Japanese (日本語)"]];
export const langName = k => (TITLE_LANGS.find(([x]) => x === k) || TITLE_LANGS[0])[1];
export const nextLang = k => TITLE_LANGS[(Math.max(0, TITLE_LANGS.findIndex(([x]) => x === k)) + 1) % TITLE_LANGS.length][0];

export function agoText(at, now = Date.now() / 1000) {
  const m = Math.floor((now - at) / 60);
  return m < 2 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.floor(m / 60)} h ago` : `${Math.floor(m / 1440)} d ago`;
}
export const rate = r => r ? `${r}/10` : "no score";
export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// ---- friends' picks

// One card per show, however many friends picked it: [{m, by: [{who, rating}]}], most picked first, then by name.
export function friendGroups(friends, hidden) {
  const groups = new Map();
  for (const f of friends) {
    if (hidden.has(f.from)) continue;
    for (const m of f.items) {
      const key = m.id ? `id${m.id}` : m.name.toLowerCase();
      if (!groups.has(key)) groups.set(key, { m, by: [] });
      const g = groups.get(key);
      g.by.push({ who: f.from, rating: m.rating });
      if (!g.m.cover && m.cover) g.m = { ...g.m, cover: m.cover };
    }
  }
  return [...groups.values()].sort((a, b) => b.by.length - a.by.length || a.m.name.localeCompare(b.m.name, undefined, { sensitivity: "base", numeric: true }));
}

// Your shows as {show, names, ids} so a friend's pick can be found by name or by AniList id (any season part).
export function mineIndex(shows) {
  return shows.map(show => ({
    show,
    names: new Set([show.title, ...(show.aliases || [])].map(n => String(n).toLowerCase())),
    ids: new Set([show.root, ...show.entries.map(e => e.media_id)].filter(x => x != null)),
  }));
}
export const mineFor = (m, index) => index.find(x => x.names.has(m.name.toLowerCase()) || (m.id && x.ids.has(m.id)))?.show || null;

// The four sections of Compare, for one friend F.
export function compare(F, index) {
  const both = [], onList = [], notYet = [];
  for (const m of F.items) {
    const show = mineFor(m, index);
    if (!show) notYet.push(m);
    else if (show.rec) both.push([m, show]);
    else onList.push([m, show]);
  }
  const bothShows = new Set(both.map(([, s]) => s));
  const onlyMine = index.map(x => x.show).filter(s => s.rec && !bothShows.has(s));
  return { both, onList, notYet, onlyMine };
}

// ---- site links (1.x askSite / askMangaSite)

// What the user pasted -> {value, note, error}. A result page address gets {q} where "naruto" was.
export function siteTemplate(input) {
  let t = String(input ?? "").trim();
  if (t && !/^https?:\/\/[^/\s]+/i.test(t)) return { error: "That doesn't look like a web link" };
  let note = "";
  if (t && !t.includes("{q}")) {
    const i = t.search(/naruto/i);
    if (i >= 0) t = t.slice(0, i) + "{q}" + t.slice(i + 6);
    else note = `"naruto" isn't in that address, so titles will open the site's search page as-is`;
  }
  return { value: t, note };
}
export function hostOf(url) {
  try { const u = new URL(String(url).replace("{q}", "x")); return { host: u.host, origin: u.origin }; } catch { return { host: "", origin: "" }; }
}

// ---- importing and restoring

// Which importer a file belongs to, from its name first and then from what's inside. null = not something we know.
export function importKind(name, head = "") {
  const n = String(name || "").toLowerCase();
  if (/\.xml(\.gz)?$/.test(n) || n.endsWith(".gz")) return "mal";
  if (n.endsWith(".json")) return "animeplanet";
  const h = String(head).trimStart();
  if (h.startsWith("<")) return "mal";
  if (h.startsWith("[") || h.startsWith("{")) return "animeplanet";
  return null;
}
export const isGzip = name => String(name || "").toLowerCase().endsWith(".gz");
export const SOURCE_NAME = { mal: "MyAnimeList", animeplanet: "Anime-Planet" };

// The sentence after an import: the server's counts -> plain words.
export function importNote(src, r) {
  const added = r.added || 0, merged = r.merged || 0, skipped = r.skipped || 0, wont = r.wont || 0;
  let t;
  if (added) t = `Added ${plural(added, "show")} from ${src}` + (skipped ? ` (${skipped} already on your list)` : "");
  else if (skipped || merged) t = `Nothing new: all ${plural(skipped + merged, "show")} are already on your list`;
  else t = `Nothing to add from ${src}`;
  if (merged && added) t += `, ${merged} joined shows you have`;
  if (wont) t += `. ${wont} "won't watch" ${wont === 1 ? "was" : "were"} left out`;
  if (r.events) t += `. Watch dates for ${plural(r.events, "show")} went into Stats`;
  if (r.note) t += `. ${r.note}`;
  return t + (added ? ". Covers fill in as the matching runs." : "");
}

// ---- update flow

// Wait for the server to answer again after an update or a rollback.
//   about() -> {version} (rejects while the server is down), from = version before, want = version expected (update only).
// Resolves true once it is back (with the wanted version; or after it went down, or has another version), false after `tries`.
export async function waitForRestart(about, { from = "", want = "", tries = 40, wait = ms => new Promise(r => setTimeout(r, ms)), delay = 750 } = {}) {
  let down = false;
  for (let i = 0; i < tries; i++) {
    await wait(delay);
    let v = null;
    try { v = (await about())?.version ?? ""; } catch { down = true; continue; }
    if (want ? v === want : (down || (from && v !== from))) return true;
  }
  return false;
}

// ---- What's new: the changelog's tiny markdown -> blocks. Text is never HTML.
// -> [{t: "h2"|"h3"|"p", parts}, {t: "ul", items: [parts]}]; parts = [{b: bool, s}]
export function inlineParts(text) {
  const parts = [];
  let last = 0;
  for (const m of text.matchAll(/\*\*(.+?)\*\*/g)) {
    if (m.index > last) parts.push({ b: false, s: text.slice(last, m.index) });
    parts.push({ b: true, s: m[1] });
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push({ b: false, s: text.slice(last) });
  return parts;
}
export function changelogBlocks(text) {
  const out = [];
  let ul = null;
  for (const line of String(text || "No changelog found.").split("\n")) {
    if (line.startsWith("- ")) {
      if (!ul) { ul = { t: "ul", items: [] }; out.push(ul); }
      ul.items.push(inlineParts(line.slice(2)));
      continue;
    }
    ul = null;
    if (!line.trim()) continue;
    out.push({ t: line.startsWith("## ") ? "h3" : line.startsWith("# ") ? "h2" : "p", parts: inlineParts(line.replace(/^#+ /, "")) });
  }
  return out;
}

// ---- Check matches hint: shows with a match worth a look (not confirmed, not picked by hand, loose or missing)
// Shows with at least one entry Check matches lists (model.needsCheck, the one rule).
export function doubtCount(shows, media) {
  let n = 0;
  for (const s of shows) if (s.entries.some(e => needsCheck(e, media))) n++;
  return n;
}

// ---- a file chosen by the user: resolves with the File, or null when the picker is cancelled
export function pickFile(accept) {
  return new Promise(resolve => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = accept;
    input.style.display = "none";
    document.body.append(input);
    const done = f => { input.remove(); resolve(f || null); };
    input.addEventListener("change", () => done(input.files[0]), { once: true });
    input.addEventListener("cancel", () => done(null), { once: true });
    input.click();
  });
}
