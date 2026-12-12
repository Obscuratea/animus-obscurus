// The My anime / My manga page's pure logic: search, filters, sorting, tab counts, the Continue shelf,
// match doubts and duplicates. No DOM, no store, so node tests can run it (web/tests/listmodel.test.mjs).
// `media` is the store's Map(id -> Media) or a plain {id: Media} object, as in model.js.
import { view, tabOf, inTab, mediaOf, released, TABS, needsCheck } from "./model.js";

export const matchDoubt = needsCheck;   // model.js holds the rule so the gear's hint count uses the same one

export const SORTS = {
  anime: [["az", "A–Z"], ["za", "Z–A"], ["added", "Recently added"], ["year", "Newest year"], ["rating", "Highest rated"], ["mal", "MAL score"], ["malpop", "MAL popularity"]],
  manga: [["az", "A–Z"], ["za", "Z–A"], ["added", "Recently added"], ["rating", "Highest rated"], ["score", "AniList score"], ["year", "Newest year"]],
};
export const RATING_ORDER = ["G", "PG", "PG-13", "R-17+", "R+", "Rx"];
export const UNC_RE = /unc\w*sored|unrated/i;   // "Uncesored" typos count
export const FMT_LABEL = { TV: "TV", TV_SHORT: "TV short", MOVIE: "Movie", SPECIAL: "Special", OVA: "OVA", ONA: "ONA", MUSIC: "Music video" };
export const M_STATE = { RELEASING: "Ongoing", FINISHED: "Finished", HIATUS: "On hiatus", CANCELLED: "Cancelled", NOT_YET_RELEASED: "Not yet released" };
const M_FORMAT = { MANGA: "Manga", ONE_SHOT: "One-shot", NOVEL: "Novel" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Manga / Manhwa / Manhua / One-shot / Novel.
export const mangaKind = m => !m ? "" : m.country === "KR" && m.format === "MANGA" ? "Manhwa" : m.country === "CN" && m.format === "MANGA" ? "Manhua" : M_FORMAT[m.format] || "";

// The media that stands for the whole show: its root (first season), else the first matched entry.
export function leadMedia(show, media) {
  const root = mediaOf(media, show.root);
  if (root) return root;
  const e = [...show.entries].sort((a, b) => a.position - b.position).find(x => mediaOf(media, x.media_id));
  return e ? mediaOf(media, e.media_id) : null;
}
// The entry Fix match and the card's "Matched to" talk about: the root's entry, else the first one on the list.
export function leadEntry(show) {
  const byPos = [...show.entries].sort((a, b) => a.position - b.position);
  return byPos.find(e => show.root != null && e.media_id === show.root) || byPos.find(e => e.on_list) || byPos[0] || null;
}

// The name shown for a show: the saved title in English mode, else the root's romaji / Japanese title (1.x shownName).
export function shownTitle(show, media, lang = "en") {
  if (lang === "en") return show.title;
  return leadMedia(show, media)?.titles?.[lang] || show.title;
}

export const withNames = show => (show.with || "").split(",").map(x => x.trim()).filter(Boolean);

// Search: the saved title, other names (1.x row names), and the shown title. `q` is already lower case.
export function matchesSearch(show, media, q, lang = "en") {
  if (!q) return true;
  if (show.title.toLowerCase().includes(q)) return true;
  if ((show.aliases || []).some(a => a.toLowerCase().includes(q))) return true;
  return shownTitle(show, media, lang).toLowerCase().includes(q);
}

export const emptyFilters = () => ({ year: "", rating: "", with: "", tags: [] });
export const filtersOn = f => !!(f.year || f.rating || f.with || f.tags.length);

// Year / age rating / watching with / tags (AND). Rating "none" = no details yet or no rating (1.x passes()).
export function passes(show, media, f) {
  if (f.with && !withNames(show).some(n => n.toLowerCase() === f.with)) return false;
  if (!f.year && !f.rating && !f.tags.length) return true;
  const m = leadMedia(show, media);
  if (f.year && String(m?.year ?? "") !== f.year) return false;
  if (f.rating === "none" ? !!m?.rating : f.rating && m?.rating !== f.rating) return false;
  return f.tags.every(t => (m?.tags || []).includes(t));
}

// What the filter menus offer, from the shows' details: years (newest first), age ratings with counts,
// "Not rated yet" count, watching-with names, and tags with counts (most used first).
export function filterOptions(shows, media) {
  const years = new Set(), rated = {}, names = new Map(), tags = {};
  let unrated = 0;
  for (const s of shows) {
    const m = leadMedia(s, media);
    if (m?.year) years.add(m.year);
    if (m?.rating) rated[m.rating] = (rated[m.rating] || 0) + 1; else unrated++;
    for (const t of m?.tags || []) tags[t] = (tags[t] || 0) + 1;
    for (const n of withNames(s)) if (!names.has(n.toLowerCase())) names.set(n.toLowerCase(), n);
  }
  return {
    years: [...years].sort((a, b) => b - a).map(String),
    ratings: RATING_ORDER.filter(r => rated[r]).map(r => [r, rated[r]]),
    unrated,
    with: [...names].sort((a, b) => a[1].localeCompare(b[1])),
    tags: Object.keys(tags).sort((a, b) => tags[b] - tags[a] || a.localeCompare(b)).map(t => [t, tags[t]]),
  };
}

const byTitle = (a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base", numeric: true });
const score = (s, media) => { const m = leadMedia(s, media); return m?.mal_score || (m?.al_score || 0) / 10; };
const SORT_FNS = {
  az: () => byTitle,
  za: () => (a, b) => byTitle(b, a),
  added: () => (a, b) => (b.added_at - a.added_at) || (b.id - a.id),
  rating: () => (a, b) => (b.rating || 0) - (a.rating || 0) || byTitle(a, b),
  mal: media => (a, b) => score(b, media) - score(a, media) || byTitle(a, b),
  score: media => (a, b) => (leadMedia(b, media)?.al_score || 0) - (leadMedia(a, media)?.al_score || 0) || byTitle(a, b),
  malpop: media => (a, b) => (leadMedia(a, media)?.mal_pop || 1e9) - (leadMedia(b, media)?.mal_pop || 1e9) || byTitle(a, b),
  year: media => (a, b) => (leadMedia(b, media)?.year || 0) - (leadMedia(a, media)?.year || 0) || byTitle(a, b),
};

// Pinned first on every tab; the Airing tab then goes by the soonest next episode, the others by the chosen sort.
export function sortShows(list, media, sort, tab) {
  const pin = (a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0);
  const at = s => view(s, media).airing?.next.at ?? Infinity;
  const fn = tab === "airing" ? (a, b) => at(a) - at(b) || byTitle(a, b) : (SORT_FNS[sort] || SORT_FNS.az)(media);
  return [...list].sort((a, b) => pin(a, b) || fn(a, b));
}

// How many shows each tab holds, in one pass.
export function tabCounts(shows, media, type) {
  const out = Object.fromEntries(TABS[type].map(([k]) => [k, 0]));
  for (const s of shows) {
    const t = tabOf(s, media);
    if (t in out) out[t]++;
    out.all++;
    if ("rec" in out && s.rec) out.rec++;
    if ("airing" in out && inTab(s, media, "airing")) out.airing++;
  }
  return out;
}

// Continue watching: up to n shows being watched that have a next episode, newest watch activity first.
// `events` are /api/events rows (any order); progress and "started" events count as activity.
export function continuePicks(shows, media, events, n = 10) {
  const last = new Map();
  for (const e of events || []) {
    if (e.show_id == null || (e.kind !== "progress" && e.kind !== "started") || e.undone) continue;
    if (!(last.get(e.show_id) >= e.t)) last.set(e.show_id, e.t);
  }
  return shows.filter(s => last.has(s.id) && tabOf(s, media) === "watching" && view(s, media).next)
    .sort((a, b) => last.get(b.id) - last.get(a.id) || a.id - b.id).slice(0, n);
}

// Every entry worth checking: [{show, entry, why}], in list order.
export function doubts(shows, media) {
  const out = [];
  for (const s of shows) for (const e of s.entries) {
    const why = matchDoubt(e, media);
    if (why) out.push({ show: s, entry: e, why });
  }
  return out;
}

// Shows that are seasons of one show (they share a season's AniList entry): groups of 2 or more, for "Combine".
// Each group lists the show to keep first: the shortest title (the plain name, not "… Season 2"), as in 1.x.
export function duplicateGroups(shows) {
  const parent = new Map(shows.map(s => [s.id, s.id]));
  const find = x => { while (parent.get(x) !== x) x = parent.get(x); return x; };
  const owner = new Map();
  for (const s of shows) for (const e of s.entries) {
    if (e.kind !== "season" || e.media_id == null) continue;
    const o = owner.get(e.media_id);
    if (o == null) owner.set(e.media_id, s.id);
    else if (find(o) !== find(s.id)) parent.set(find(s.id), find(o));
  }
  const groups = new Map();
  for (const s of shows) { const r = find(s.id); if (!groups.has(r)) groups.set(r, []); groups.get(r).push(s); }
  return [...groups.values()].filter(g => g.length > 1)
    .map(g => [...g].sort((a, b) => a.title.length - b.title.length || a.id - b.id));
}

// "Premieres Oct 4, 2026" / "Premiere date not announced".
export function premiereText(m) {
  const d = m?.start;
  if (!d?.year) return "Premiere date not announced";
  return `Premieres ${d.month ? `${MONTHS[d.month - 1]} ` : ""}${d.day ? `${d.day}, ` : ""}${d.year}`;
}
// "2d 3h", "3h 10m", "12m", "now".
export function untilText(at, nowMs = Date.now()) {
  const m = Math.floor((at * 1000 - nowMs) / 60000), h = Math.floor(m / 60);
  return m <= 0 ? "now" : h >= 24 ? `${Math.floor(h / 24)}d ${h % 24}h` : h ? `${h}h ${m % 60}m` : `${m}m`;
}
// The card's air line: "S2 E5 airs in 2d 3h" (season episodes counted across its parts), or "E5 airs in …".
export function airText(show, v, media, nowMs) {
  const a = v.airing;
  if (!a) return "";
  let ep = a.next.episode;
  const e = a.entry;
  if (e.kind === "season") {
    for (const p of [...show.entries].sort((x, y) => x.position - y.position)) {
      if (p === e || p.id === e.id) break;
      if (p.kind === "season" && p.season === e.season) ep += released(p, media) ?? p.watched;
    }
  }
  const seasons = v.pos?.seasons > 1 && e.kind === "season";
  return `${seasons ? `S${e.season} ` : ""}E${ep} airs in ${untilText(a.next.at, nowMs)}`;
}

// A show with a new episode out past where you are (1.x hasNew): the card glows.
export const hasNew = v => v.status === "watching" && !!v.cur;

// The episode menu: E– plus E1…E<top>; top = max(known total, where you are, and 12 past it when the length is unknown).
export function epOptions(ep, total, prefix = "E") {
  const top = Math.max(total ?? 0, total == null ? ep + 12 : 0, ep);
  const out = [[0, prefix + "–"]];
  for (let i = 1; i <= top; i++) out.push([i, prefix + i]);
  return out;
}

// The saved tab from 1.x keys (tab2: started / not started / on hold / recs) or 2.0 keys.
const OLD_TABS = { started: "watching", "not started": "plan", "on hold": "hold", recs: "rec" };
export function savedTab(raw, type) {
  const k = OLD_TABS[raw] || raw;
  return TABS[type].some(([t]) => t === k) ? k : "watching";
}

// The autosave behind the notes / "watching with" boxes: input(v) saves v `ms` after the last call; flush() saves a
// pending value now (leaving the box, closing the card, leaving the page). Only values that differ from the last one saved go out.
export function saver(save, last, ms = 600, t = { set: (f, ms) => setTimeout(f, ms), clear: x => clearTimeout(x) }) {
  let timer = 0, pending = false, value = last;
  const flush = () => {
    t.clear(timer);
    if (!pending) return;
    pending = false;
    if (value !== last) { last = value; save(value); }
  };
  return {
    input(v) { value = v; pending = true; t.clear(timer); timer = t.set(flush, ms); },
    flush,
    set(v) { if (!pending) value = last = v; },   // a new value from outside (undo, another tab)
    get pending() { return pending; },
  };
}
