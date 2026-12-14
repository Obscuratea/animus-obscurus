// What a card shows, worked out from a show and the media map. Pure: no DOM, no store.
// Progress is saved per AniList entry ("watched"); "S2 E5" is only worked out here, for display.
// The status rules are design.md § Status rules (the server runs the same ones).
// `media` is the store's Map(id -> Media) or a plain {id: Media} object (API responses, test fixtures).

export const STATUS_LABELS = {
  anime: { watching: "Watching", caught: "Caught up", plan: "Plan to watch", upcoming: "Upcoming", hold: "On hold", finished: "Finished", dropped: "Dropped" },
  manga: { watching: "Reading", caught: "Caught up", plan: "Plan to read", upcoming: "Upcoming", hold: "On hold", finished: "Finished", dropped: "Dropped" },
};

// The list tabs, in 1.x order. "watching" holds watching + caught; "airing" sits on the right.
export const TABS = {
  anime: [["watching", "Watching"], ["hold", "On hold"], ["plan", "Plan to watch"], ["upcoming", "Upcoming"], ["finished", "Finished"],
    ["dropped", "Dropped"], ["rec", "Recommended"], ["all", "All"], ["airing", "Airing"]],
  manga: [["watching", "Reading"], ["hold", "On hold"], ["plan", "Plan to read"], ["upcoming", "Upcoming"], ["finished", "Finished"],
    ["dropped", "Dropped"], ["all", "All"]],
};

export const KIND_LABEL = { season: "Season", movie: "Movie", ova: "OVA", special: "Special", ona: "ONA", other: "Extra", manga: "Manga" };

export function mediaOf(media, id) {
  if (id == null || !media) return null;
  return (media instanceof Map ? media.get(id) ?? media.get(String(id)) : media[id]) || null;
}

const byPos = entries => [...entries].sort((a, b) => a.position - b.position);

// Episodes (or chapters) out so far for one entry; null if unknown, not out, or not matched.
export function released(e, media) {
  const m = mediaOf(media, e.media_id);
  if (!m) return null;
  if (m.type === "MANGA") return m.status === "FINISHED" ? m.chapters ?? null : null;
  return m.released ?? null;
}
export const done = (e, media) => { const r = released(e, media); return r != null && e.watched >= r; };

// An entry's title from its media, in the chosen title language; the typed name for unmatched entries.
export function entryTitle(e, media, lang = "en") {
  const t = mediaOf(media, e.media_id)?.titles;
  return (t && (t[lang] || t.en || t.ro || t.jp)) || e.query || "";
}

export function status(show, media) {
  if (show.override) return show.override;
  const counted = show.entries.filter(e => e.counted);
  if (!counted.length) return "plan";
  const rel = counted.map(e => released(e, media));
  const anyWatched = counted.some(e => e.watched > 0);
  if (!anyWatched && counted.every(e => mediaOf(media, e.media_id)?.status === "NOT_YET_RELEASED")) return "upcoming";
  if (!anyWatched) return "plan";
  // Only seasons you've started count: a new season that's out, airing or announced doesn't make it "watching".
  const started = counted.map((e, i) => [e, rel[i]]).filter(([e]) => e.watched > 0);
  if (started.some(([e, r]) => r == null || e.watched < r)) return "watching";
  if (started.some(([e]) => mediaOf(media, e.media_id)?.next)) return "caught";
  return "finished";
}

// Is there something to watch in this entry right now? Not for media AniList says aren't out yet.
const notOut = (e, media) => mediaOf(media, e.media_id)?.status === "NOT_YET_RELEASED";

// The episode the ▶ button opens and ✓ marks: one past the current one, rolling into the next entry.
// Season entries number episodes across the parts of their season (1.x "S2 E15"); the link sits on the season's first part.
function nextOf(show, entries, media) {
  const counted = entries.filter(e => e.counted);
  for (const e of counted) {
    const r = released(e, media);
    if (r != null ? e.watched >= r : notOut(e, media)) continue;
    return place(e, e.watched + 1, entries, media);
  }
  // A movie on its own always plays (1.x), even after it's watched.
  if (counted.length === 1 && counted[0].kind === "movie") return place(counted[0], 1, entries, media);
  return null;
}
function place(e, n, entries, media) {
  if (e.kind !== "season") return { entry: e, season: null, ep: n, linkEntry: e };
  const parts = entries.filter(x => x.kind === "season" && x.season === e.season);
  let before = 0;
  for (const p of parts) { if (p === e) break; before += released(p, media) ?? p.watched; }
  return { entry: e, season: e.season, ep: before + n, linkEntry: e.link ? e : parts.find(p => p.link) || parts[0] };
}

const memo = new WeakMap();

// Everything a card shows, memoised per show object (and redone when one of its media objects changes).
export function view(show, media) {
  const deps = show.entries.map(e => mediaOf(media, e.media_id));
  const hit = memo.get(show);
  if (hit && hit.deps.length === deps.length && hit.deps.every((m, i) => m === deps[i])) return hit.v;
  const v = compute(show, media);
  memo.set(show, { deps, v });
  return v;
}

function compute(show, media) {
  const entries = byPos(show.entries);
  const counted = entries.filter(e => e.counted);
  const seasonEntries = entries.filter(e => e.kind === "season");
  const countedSeasons = counted.filter(e => e.kind === "season");
  const rel = e => released(e, media);
  const cur = counted.find(e => rel(e) != null && e.watched < rel(e)) || null;

  // Where the card is: the current entry, else the last watched season, else the last watched entry, else the first.
  const lastWatched = list => [...list].reverse().find(e => e.watched > 0);
  const at = cur || lastWatched(countedSeasons) || lastWatched(counted) || counted[0];
  let pos = null;
  if (at?.kind === "season") {
    const parts = countedSeasons.filter(e => e.season === at.season);
    const ep = parts.reduce((n, e) => n + e.watched, 0);
    const total = parts.some(e => rel(e) != null) ? parts.reduce((n, e) => n + (rel(e) ?? 0), 0) : null;
    const more = parts.some(e => rel(e) == null || mediaOf(media, e.media_id)?.next);   // more of this season still to come
    const overall = countedSeasons.filter(e => e.season < at.season).reduce((n, e) => n + e.watched, 0) + ep;
    const overallTotal = countedSeasons.reduce((n, e) => n + (rel(e) ?? 0), 0);
    pos = { season: at.season, seasons: Math.max(0, ...seasonEntries.map(e => e.season || 0)), ep, total, more, overall, overallTotal,
      title: entryTitle(at, media) };
  } else if (at) pos = { single: at, ep: at.watched, total: rel(at), title: entryTitle(at, media) };

  const airingEntry = (cur && mediaOf(media, cur.media_id)?.next ? cur : null)
    || counted.find(e => mediaOf(media, e.media_id)?.next) || null;
  const airing = airingEntry && { entry: airingEntry, next: mediaOf(media, airingEntry.media_id).next };
  const behind = airing && airing.entry === cur ? rel(cur) - cur.watched : null;
  const upcoming = counted.find(e => rel(e) == null && e.watched === 0) || null;
  const extras = {};
  for (const e of entries) if (e.kind !== "season" && e.kind !== "manga") extras[e.kind] = (extras[e.kind] || 0) + 1;
  const seasons = [];
  for (const e of seasonEntries) {
    const last = seasons[seasons.length - 1];
    if (last?.season === e.season) last.parts.push(e);
    else seasons.push({ season: e.season, parts: [e], title: entryTitle(e, media) });
  }
  return { status: status(show, media), cur, pos, airing, behind, upcoming, extras, next: nextOf(show, entries, media), seasons };
}

export function posText(v, mode, type) {
  const p = v.pos;
  if (!p) return "Nothing to track";
  if (type === "manga") return `Ch ${p.ep}${p.total != null ? " / " + p.total : ""}`;
  if (p.single) return p.total === 1 && p.single.kind === "movie" ? (p.ep ? "Watched" : "Not watched") : `E${p.ep}${p.total != null ? " / " + p.total : ""}`;
  if (mode === "overall") return `Ep ${p.overall}${p.overallTotal ? " / " + p.overallTotal : ""}`;
  return `${p.seasons > 1 ? "S" + p.season + " · " : ""}E${p.ep}${p.total != null ? " / " + p.total + (p.more ? " so far" : "") : ""}`;
}

// ---- changes: each returns the [{entry_id, watched}] to send to POST /api/progress (only entries that change)

const clamp = (e, n, media) => { const r = released(e, media); n = Math.max(0, Math.floor(n) || 0); return r != null ? Math.min(n, r) : n; };
function diff(show, want) {
  const out = [];
  for (const e of byPos(show.entries)) if (want.has(e.id) && want.get(e.id) !== e.watched) out.push({ entry_id: e.id, watched: want.get(e.id) });
  return out;
}

// + / − on the card and ✓: d > 0 marks the next episode(s), d < 0 takes back the last watched one(s).
export function stepSets(show, media, d) {
  let cur = show;
  for (let i = 0; i < Math.abs(d); i++) {
    const entries = byPos(cur.entries);
    let e, n;
    if (d > 0) {
      const nx = nextOf(cur, entries, media);
      if (!nx) break;
      e = nx.entry; n = clamp(e, e.watched + 1, media);
      if (n === e.watched) break;
    } else {
      e = [...entries].reverse().find(x => x.counted && x.watched > 0);
      if (!e) break;
      n = e.watched - 1;
    }
    cur = { ...cur, entries: cur.entries.map(x => x.id === e.id ? { ...x, watched: n } : x) };
  }
  return diff(show, new Map(cur.entries.map(e => [e.id, e.watched])));
}

// The number typed into the card's box. Season mode: episode n of the card's season (earlier seasons full, later ones 0).
// Overall mode: n episodes spread over every counted season in order. A single entry (movie, manga, unmatched) just gets n.
export function setPosSets(show, media, n, mode) {
  const v = view(show, media), want = new Map();
  if (!v.pos) return [];
  if (v.pos.single) { want.set(v.pos.single.id, clamp(v.pos.single, n, media)); return diff(show, want); }
  let left = Math.max(0, Math.floor(n) || 0);
  for (const e of byPos(show.entries).filter(e => e.counted && e.kind === "season")) {
    const r = released(e, media);
    if (mode !== "overall" && e.season < v.pos.season) { if (r != null) want.set(e.id, r); continue; }
    if (mode !== "overall" && e.season > v.pos.season) { want.set(e.id, 0); continue; }
    const w = r != null ? Math.min(left, r) : left;
    want.set(e.id, w);
    left -= w;
  }
  return diff(show, want);
}

// "Jump to this season" (1.x setWhere(n, e ? 1 : 0)): earlier seasons watched, E1 of that season if the show was started, else E0.
export function seasonJumpSets(show, media, season) {
  const started = show.entries.some(e => e.counted && e.watched > 0), want = new Map();
  let first = true;
  for (const e of byPos(show.entries).filter(e => e.counted && e.kind === "season")) {
    const r = released(e, media);
    if (e.season < season) { if (r != null) want.set(e.id, r); }
    else if (e.season === season && first) { want.set(e.id, started ? clamp(e, 1, media) : 0); first = false; }
    else want.set(e.id, 0);
  }
  return diff(show, want);
}

// Mark the show watched: every counted entry with a known length gets all of it.
export function finishSets(show, media) {
  const want = new Map();
  for (const e of show.entries) { const r = released(e, media); if (e.counted && r != null) want.set(e.id, r); }
  return diff(show, want);
}

export function tabOf(show, media) {
  const s = view(show, media).status;
  return s === "caught" ? "watching" : s;
}

export function inTab(show, media, tab) {
  if (tab === "all") return true;
  if (tab === "rec") return !!show.rec;
  if (tab === "airing") return tabOf(show, media) !== "upcoming" && show.entries.some(e => mediaOf(media, e.media_id)?.next);
  return tabOf(show, media) === tab;
}

// Every AniList id on one type's list (entries of each show), for "On your list". `shows` is any iterable of shows.
export function listIds(shows) {
  const ids = new Set();
  for (const s of shows) for (const e of s.entries) if (e.media_id != null) ids.add(e.media_id);
  return ids;
}

// ---- Check matches (1.x matchDoubt): why one entry you put on the list may be matched wrong; "" when it looks fine.
// Used by the list's "N shows may be matched to the wrong entry" line, Check matches and the gear's hint.
const MINOR_FMT = new Set(["SPECIAL", "OVA", "MUSIC", "TV_SHORT"]);
const MINOR_RE = /\b(ova|oad|specials?|recap|shorts?|chibi|pilot|mini|music|pv|omake)\b/i;
const A_MINOR = { SPECIAL: "a special", OVA: "an OVA", MUSIC: "a music video", TV_SHORT: "a short" };
export function needsCheck(e, media, name) {
  if (!e.on_list || e.match?.manual || e.match?.ok) return "";
  if (e.media_id == null) return e.match?.at ? "Not found" : "";   // only once matching has tried it (match.at), as 1.x
  const m = mediaOf(media, e.media_id), fmt = m?.format, conf = e.match?.conf;
  name = name || e.query || "";
  if (!name) return "";   // entries the chain added (no name of yours to compare)
  if (MINOR_FMT.has(fmt) && !MINOR_RE.test(name) && !(conf >= 0.95)) return `Matched to ${A_MINOR[fmt]}`;
  if (fmt && !MINOR_FMT.has(fmt) && MINOR_RE.test(name)) return `No separate entry found, matched to the ${fmt === "MOVIE" ? "movie" : "main series"}`;
  if (typeof conf === "number" && conf < 0.72) return "Title is only a loose fit";
  return "";
}

// ---- The 1.x migration report from /api/status: {lockout, notice}.
// lockout: the first-start migration failed and the list is still empty, so the page shows "Your list wasn't changed".
// notice: notes from a migration that worked, shown once; `dismissedAt` is the report's `at` the user closed.
export function migrationView(status, dismissedAt) {
  const m = status?.migration;
  if (!m) return { lockout: null, notice: null };
  if (m.ok === false) return { lockout: status.has_shows ? null : m, notice: null };
  const notice = m.ok && m.notes?.length && String(m.at) !== String(dismissedAt ?? "") ? m : null;
  return { lockout: null, notice };
}
