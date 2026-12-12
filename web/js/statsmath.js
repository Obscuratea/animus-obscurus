// Stats maths (pure: no DOM, no store). Inputs are the library's shows and media plus the /api/events list.
// Episodes come from the events' `delta` (progress, started and finished events all carry one); an undone event doesn't count.

export const MIN_PER_EP = 24;
// 1.x counted only these anime genres.
export const GENRES = ["Action", "Adventure", "Comedy", "Drama", "Ecchi", "Fantasy", "Horror", "Mahou Shoujo", "Mecha", "Music", "Mystery",
  "Psychological", "Romance", "Sci-Fi", "Slice of Life", "Sports", "Supernatural", "Thriller"];
const GENRE_SET = new Set(GENRES);

const mediaGet = (media, id) => (id == null ? null : (media instanceof Map ? media.get(id) ?? media.get(String(id)) : media?.[id]) || null);
const live = events => (events || []).filter(e => !e.undone);
const yearOf = e => new Date(e.t * 1000).getFullYear();

export function watchHours(eps) {
  const h = eps * MIN_PER_EP / 60;
  return h >= 100 ? String(Math.round(h)) : h.toFixed(1).replace(/\.0$/, "");
}

// Years for the mode bar: this year, plus every year with an event, newest first.
export function eventYears(events, thisYear) {
  return [...new Set([thisYear, ...live(events).map(yearOf)])].sort((a, b) => b - a);
}

// Total episodes (or chapters) from the events, never below 0.
export function episodesFromEvents(events) {
  return Math.max(0, live(events).reduce((n, e) => n + (e.delta || 0), 0));
}

const key = e => e.show_id != null ? "s" + e.show_id : "t" + e.show_title;

// One year from the log: episodes per month, shows finished (once each), shows started, and the shows that had episodes watched.
export function recap(events, year) {
  const ev = live(events).filter(e => yearOf(e) === year);
  const perMonth = Array(12).fill(0), finished = new Map(), started = new Set(), touched = new Map();
  for (const e of ev) {
    const m = new Date(e.t * 1000).getMonth();
    perMonth[m] += e.delta || 0;
    if (e.delta > 0) touched.set(key(e), e.show_id);
    if (e.kind === "finished" && !finished.has(key(e))) finished.set(key(e), { show_id: e.show_id, title: e.show_title, media_id: e.media_id });
    if (e.kind === "started") started.add(key(e));
  }
  for (let i = 0; i < 12; i++) perMonth[i] = Math.max(0, perMonth[i]);
  return {
    count: ev.length, perMonth, eps: perMonth.reduce((a, b) => a + b, 0),
    finished: [...finished.values()], started: started.size, touched: [...touched.values()].filter(id => id != null),
  };
}

// The genres of a show: those of its counted, matched entries (once each). Anime also reads `tags` (1.x did, and media saved
// by 1.x have tags before they have genres) and keeps only the known genres; manga keeps every genre.
export function genresOfShow(show, media, onlyKnown) {
  const out = new Set();
  for (const e of show.entries) {
    if (!e.counted) continue;
    const m = mediaGet(media, e.media_id);
    for (const g of [...(m?.genres || []), ...(onlyKnown ? m?.tags || [] : [])]) if (!onlyKnown || GENRE_SET.has(g)) out.add(g);
  }
  return [...out];
}

// [[genre, count]] biggest first, ties by name.
export function topGenres(shows, media, { onlyKnown = false, limit = 7 } = {}) {
  const c = new Map();
  for (const s of shows) for (const g of genresOfShow(s, media, onlyKnown)) c.set(g, (c.get(g) || 0) + 1);
  return [...c.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, limit);
}

const ORDER = ["watching", "finished", "plan", "upcoming", "hold", "dropped"];

// Everything the all-time page shows. `type` "manga" caps each series' chapters at its total.
export function libraryTotals(shows, media, type) {
  let eps = 0;
  for (const s of shows) for (const e of s.entries) {
    if (!e.counted) continue;
    const total = type === "manga" ? mediaGet(media, e.media_id)?.chapters : null;
    eps += total ? Math.min(e.watched, total) : e.watched;
  }
  const count = {};
  for (const s of shows) { const k = s.status === "caught" ? "watching" : s.status; count[k] = (count[k] || 0) + 1; }
  const statuses = ORDER.filter(k => count[k]).map(k => [k, count[k]]);
  const rated = shows.filter(s => +s.rating > 0);
  const ratings = Array.from({ length: 10 }, (_, i) => rated.filter(s => +s.rating === i + 1).length);
  return {
    tracked: shows.length, eps, statuses, ratings, rated: rated.length,
    avg: rated.length ? rated.reduce((n, s) => n + +s.rating, 0) / rated.length : null,
    finished: count.finished || 0,
    genres: topGenres(shows, media, { onlyKnown: type !== "manga" }),
  };
}
