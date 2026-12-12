// Discover (1.x §5): Season, Tonight, Random. Also exports the pieces Manga Discover and Calendar share.
import { html, useState, useEffect, useRef, useMemo, useCallback } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { store, useStore, act } from "../store.js";
import { view, mediaOf, released, tabOf, listIds } from "../model.js";
import { watchUrl, toTemplate } from "../links.js";
import { Tabs } from "../ui/tabs.js";
import { Dropdown } from "../ui/dropdown.js";
import { Icon } from "../ui/icon.js";
import { ask } from "../ui/prompt.js";
import { toast } from "../ui/toast.js";

export const SEASON_NAMES = ["Winter", "Spring", "Summer", "Fall"];
const FORMAT_NAMES = { TV: "TV", TV_SHORT: "Short", MOVIE: "Movie", ONA: "ONA", OVA: "OVA" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const SORTS = [["popular", "Most popular"], ["rated", "Top rated"], ["soonest", "Airing soonest"], ["new", "New this week"]];
export const R_KINDS = [["anything", "Anything"], ["gems", "Hidden gems"], ["known", "Well known"]];
const PAGE = 24;
const NETWORK = "Couldn't reach AniList. Check your internet and try again.";

// A setting kept in localStorage under the 1.x key; `valid` lists the allowed values (a bad saved value falls back to `init`).
export function useLocal(key, init, valid) {
  const read = () => {
    const v = localStorage.getItem(key);
    if (v == null) return init;
    if (typeof init === "boolean") return v === "1";
    return !valid || valid.includes(v) ? v : init;
  };
  const [v, setV] = useState(read);
  const set = useCallback(n => { setV(n); localStorage.setItem(key, typeof n === "boolean" ? (n ? "1" : "0") : n); }, [key]);
  return [v, set];
}

// A catalogue show's title in the chosen language (en = the title as AniList's English, falling back to romaji).
export const titleOf = (sh, lang) => (lang === "ro" ? sh.ro : lang === "jp" ? sh.jp : sh.title) || sh.title || sh.ro;
export const useLang = () => useStore(s => s.settings.titleLang) || "en";

// "On your list": the ids the server knows (every entry plus relations of season media) or a title that matches (1.x onMyList).
// add(sh) creates the show through the store, so the list page already has it when you go back.
export function useOnList(type) {
  const [extra, setExtra] = useState(() => new Set());   // anime only: relation ids from /api/ids (manga has none, and the two id spaces are separate)
  const shows = useStore(s => s.library[type].shows);
  const [adding, setAdding] = useState(() => new Set());
  useEffect(() => {
    if (type !== "anime") return;
    let on = true;
    api.ids().then(l => on && setExtra(new Set(l))).catch(() => {});
    return () => { on = false; };
  }, [type]);
  const ids = useMemo(() => listIds(shows.values()), [shows]);
  const titles = useMemo(() => new Set([...shows.values()].map(s => s.title.toLowerCase())), [shows]);
  const have = useCallback(sh => ids.has(sh.id) || extra.has(sh.id) || titles.has((sh.title || "").toLowerCase()), [ids, extra, titles]);
  const add = async sh => {
    setAdding(a => new Set(a).add(sh.id));
    await act(api.createShow({ type, media_id: sh.id, title: sh.title }));   // the store now holds the show, so `ids` picks it up
    setAdding(a => { const n = new Set(a); n.delete(sh.id); return n; });
  };
  return useMemo(() => ({ have, add, adding }), [have, adding]);
}

const Cover = ({ src, letter }) => html`<div class="poster">${letter}${src && html`<img src=${src} alt="" loading="lazy" onError=${e => e.currentTarget.remove()} />`}</div>`;

// The card of Season, Random and Manga Discover. `facts`, `air` are ready text; sh.genres, sh.desc, sh.score are shown as given.
export function DCard({ sh, lang, facts, air, url, list, extra }) {
  const title = titleOf(sh, lang), have = list.have(sh), busy = list.adding.has(sh.id);
  return html`<article class="dcard">
    <${Cover} src=${sh.cover} letter=${(title || "?")[0].toUpperCase()} />
    <div class="info">
      <div class="top"><h3>${title}</h3>${sh.score ? html`<span class="score" title="AniList average score">★ ${(sh.score / 10).toFixed(1)}</span>` : null}</div>
      <div class="facts">${facts}</div>
      <div class="tags">${(sh.genres || []).slice(0, 4).map(g => html`<span key=${g}>${g}</span>`)}</div>
      ${sh.desc ? html`<p>${sh.desc}</p>` : null}
      ${air ? html`<div class="air">${air}</div>` : null}
      ${extra}
      <div class="go">
        <button type="button" class="add has-i" disabled=${have || busy} onClick=${() => list.add(sh)}>
          <${Icon} name=${have ? "check" : "add"} />${have ? "On your list" : busy ? "Adding…" : "Add to list"}</button>
        <a class="more" href=${url} target="_blank" rel="noopener">Details</a>
      </div>
    </div>
  </article>`;
}

export function RollBar({ loading, onRoll, kind, onKind }) {
  return html`<div class="dkinds">
    <button type="button" class=${"roll has-i" + (loading ? " rolling" : "")} disabled=${loading} onClick=${onRoll}><${Icon} name="dice" />${loading ? "Rolling…" : "ROLL"}</button>
    <span class="grow"></span>
    ${R_KINDS.map(([k, label]) => html`<button type="button" key=${k} class=${kind === k ? "on" : ""} disabled=${loading} onClick=${() => onKind(k)}>${label}</button>`)}
  </div>`;
}

export const MoreButton = ({ onClick, disabled, children, icon = "more" }) =>
  html`<button type="button" class="dmore has-i" disabled=${disabled} onClick=${onClick}><${Icon} name=${icon} />${children}</button>`;

// ---- Season
const nowIdx = () => { const d = new Date(); return d.getFullYear() * 4 + Math.floor(d.getMonth() / 3); };
const seasonKey = idx => `${SEASON_NAMES[idx % 4].toUpperCase()}-${Math.floor(idx / 4)}`;
const seasonCache = {};   // "FALL-2026" -> [shows], kept while the page is open

function untilText(at) {
  const s = at - Date.now() / 1000;
  if (s <= 0) return "a moment";
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${Math.max(1, m)}m`;
}
const isFresh = sh => {
  if (sh.next) return sh.next.episode <= 2;
  const s = sh.start;
  return !!(s?.year && Date.now() - new Date(s.year, (s.month || 1) - 1, s.day || 1) < 8 * 864e5 && sh.status !== "NOT_YET_RELEASED");
};
function airLine(sh) {
  if (sh.next) return `Ep ${sh.next.episode} airs in ${untilText(sh.next.at)}`;
  if (sh.status === "NOT_YET_RELEASED") return sh.start?.month ? `Starts ${MONTHS[sh.start.month - 1]}${sh.start.day ? " " + sh.start.day : ""}` : "Start date not announced yet";
  return sh.status === "RELEASING" ? "Airing now" : "Finished airing";
}
const animeFacts = sh => {
  const len = sh.format === "MOVIE" ? (sh.duration ? `${sh.duration} min` : "") : sh.episodes ? `${sh.episodes} eps` : "";
  return [FORMAT_NAMES[sh.format] || sh.format, len, sh.studio].filter(Boolean).join(" · ");
};

function SeasonMode({ lang, list }) {
  const now = nowIdx();
  const [idx, setIdx] = useState(now);
  const [sort, setSort] = useLocal("dSort", "popular", SORTS.map(s => s[0]));
  const [hide, setHide] = useLocal("dHide", false);
  const [genre, setGenre] = useState(""), [q, setQ] = useState(""), [shown, setShown] = useState(PAGE);
  const key = seasonKey(idx);
  const [data, setData] = useState({ key: "", shows: seasonCache[key] || null, error: "" });
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (seasonCache[key]) { setData({ key, shows: seasonCache[key], error: "" }); return; }
    let on = true;
    setData({ key, shows: null, error: "" });
    api.discover({ season: SEASON_NAMES[idx % 4].toUpperCase(), year: Math.floor(idx / 4) })
      .then(r => { seasonCache[key] = r.shows; on && setData({ key, shows: r.shows, error: "" }); })
      .catch(() => on && setData({ key, shows: null, error: NETWORK }));
    return () => { on = false; };
  }, [key, retry]);
  const all = data.key === key ? data.shows : null;
  const go = d => { setIdx(idx + d); setShown(PAGE); setGenre(""); };
  const list_ = useMemo(() => {
    if (!all) return [];
    const needle = q.trim().toLowerCase();
    let l = all.filter(sh => (!genre || sh.genres.includes(genre))
      && (!needle || [sh.title, sh.ro, sh.jp, titleOf(sh, lang)].some(t => (t || "").toLowerCase().includes(needle)))
      && !(hide && list.have(sh)));
    const pop = (a, b) => (b.popularity || 0) - (a.popularity || 0);
    if (sort === "soonest") l = l.filter(sh => sh.next).sort((a, b) => a.next.at - b.next.at);
    else if (sort === "rated") l.sort((a, b) => (b.score || 0) - (a.score || 0));
    else if (sort === "new") l = l.filter(isFresh).sort(pop);
    else l.sort(pop);
    return l;
  }, [all, genre, q, hide, sort, lang, list.have]);
  const genres = useMemo(() => [...new Set((all || []).flatMap(sh => sh.genres))].sort(), [all]);
  return html`<div>
    <div class="dhead">
      <button type="button" class="arrow has-i only" title="Earlier season" aria-label="Earlier season" onClick=${() => go(-1)}><${Icon} name="left" /></button>
      <h2><span>${SEASON_NAMES[idx % 4]}</span> ${Math.floor(idx / 4)}</h2>
      <button type="button" class="arrow has-i only" title="Later season" aria-label="Later season" disabled=${idx >= now + 1} onClick=${() => go(1)}><${Icon} name="right" /></button>
      <span class="when">${idx === now ? "This season" : idx > now ? "Coming up" : "Past season"}</span>
      ${all && html`<span class="sub">${all.length} shows</span>`}
    </div>
    <div class="dbar">
      ${SORTS.map(([k, label]) => html`<button type="button" key=${k} class=${sort === k ? "on" : ""} onClick=${() => { setSort(k); setShown(PAGE); }}>${label}</button>`)}
      <input type="search" placeholder="Search this season…" aria-label="Search this season" value=${q} onInput=${e => { setQ(e.currentTarget.value); setShown(PAGE); }} />
      <span class="grow"></span>
      <button type="button" class=${"has-i" + (hide ? " on" : "")} aria-pressed=${String(hide)} onClick=${() => setHide(!hide)}><${Icon} name="hide" />Hide shows on my list</button>
      ${genres.length > 0 && html`<${Dropdown} options=${[["", "All genres"], ...genres.map(g => [g, g])]} value=${genre} label="Genre" class=${genre ? "on" : ""} onPick=${g => { setGenre(g); setShown(PAGE); }} />`}
    </div>
    ${!all ? html`<div class="empty">${data.error || `Loading ${SEASON_NAMES[idx % 4]} ${Math.floor(idx / 4)}…`}</div>
        ${data.error && html`<${MoreButton} icon="refresh" onClick=${() => setRetry(retry + 1)}>Try again<//>`}`
      : !list_.length ? html`<div class="empty">No shows match.</div>`
      : html`<div class="dgrid">${list_.slice(0, shown).map(sh => html`<${DCard} key=${sh.id} sh=${sh} lang=${lang} list=${list} url=${"https://anilist.co/anime/" + sh.id}
            facts=${animeFacts(sh)} air=${airLine(sh)} />`)}</div>
        ${list_.length > shown && html`<${MoreButton} onClick=${() => setShown(shown + PAGE)}>Show more (${list_.length - shown} left)<//>`}`}
  </div>`;
}

// ---- Random
function RandomMode({ lang, list }) {
  const [kind, setKind] = useLocal("rKind", "anything", R_KINDS.map(k => k[0]));
  const [shows, setShows] = useState([]), [loading, setLoading] = useState(false), [error, setError] = useState("");
  const token = useRef(0);
  const roll = async k => {
    const mine = ++token.current;
    setLoading(true); setError("");
    try {
      const all = (await api.random({ kind: k, n: 6 })).shows;
      if (mine !== token.current) return;
      setShows([...all.filter(sh => !list.have(sh)), ...all.filter(list.have)].slice(0, 6));   // shows already on your list only fill gaps
    } catch { if (mine === token.current) setError(NETWORK); }
    if (mine === token.current) setLoading(false);
  };
  useEffect(() => { roll(kind); return () => { token.current++; }; }, []);
  return html`<div>
    <${RollBar} loading=${loading} onRoll=${() => roll(kind)} kind=${kind} onKind=${k => { setKind(k); roll(k); }} />
    ${error ? html`<div class="empty">${error}</div>`
      : !shows.length ? html`<div class="empty">Rolling the dice…</div>`
      : html`<div class=${"dgrid" + (loading ? " busy" : "")}>${shows.map(sh => html`<${DCard} key=${sh.id} sh=${sh} lang=${lang} list=${list}
          url=${"https://anilist.co/anime/" + sh.id} facts=${animeFacts(sh)} air=${airLine(sh)} />`)}</div>`}
  </div>`;
}

// ---- Tonight
export function coverOf(show) {
  if (show.cover_url) return api.imgUrl(show.cover_url);
  for (const e of show.entries) { const c = mediaOf(store.media, e.media_id)?.cover; if (c) return api.imgUrl(c); }
  return "";
}

// The ▶ link for a show's next episode: its saved link with {ep} filled in; with none saved, it asks for one and saves it on the entry.
export function WatchLink({ show, v, class: cls, children }) {
  const nx = v.next;
  if (!nx) return null;
  const link = nx.linkEntry.link;
  const click = async ev => {
    if (link) return;
    ev.preventDefault();
    let url = await ask({ title: "Link to watch", label: `Paste a link to episode ${nx.ep} of ${show.title}`, hint: "Animus remembers it and swaps the episode number next time.", okText: "Save" });
    if (!url || !url.trim()) return;
    url = url.trim();
    let t = toTemplate(url, nx.ep);
    if (!t) {
      const n = await ask({ title: "Which episode?", label: "Which episode number is that link for?", okText: "OK" });
      t = n && toTemplate(url, parseInt(n, 10));
    }
    if (!t) { toast("Couldn't find the episode number in that link.", { error: true }); return; }
    await act(api.updateEntry(nx.linkEntry.id, { link: t }), { quiet: true });
    window.open(watchUrl(t, nx.ep), "_blank", "noopener");
  };
  return html`<a class=${cls} target="_blank" rel="noopener" href=${link ? watchUrl(link, nx.ep) : "#"} onClick=${click}
      title=${link ? `Watch next · ${show.title}` : `Paste a link to watch ${show.title}`}>${children}</a>`;
}

const nextText = nx => nx.season ? `S${nx.season} E${nx.ep}` : `E${nx.ep}`;

// Not started and On hold shows that are out; a pinned show is likelier, a recommended one a little (1.x pickForMe).
export function pickPool(shows, media) {
  return shows.filter(s => { const t = tabOf(s, media); return t === "plan" || t === "hold"; })
    .filter(s => !(s.entries.some(e => e.counted) && s.entries.filter(e => e.counted).every(e => mediaOf(media, e.media_id)?.status === "NOT_YET_RELEASED")));
}
export function pickForMe(pool, avoidId, rnd = Math.random) {
  let p = pool.filter(s => s.id !== avoidId);
  if (!p.length) p = pool;
  if (!p.length) return null;
  const w = p.map(s => 1 + (s.pinned ? 2 : 0) + (s.rec ? 1 : 0));
  let r = rnd() * w.reduce((a, b) => a + b, 0);
  for (let i = 0; i < p.length; i++) { r -= w[i]; if (r <= 0) return p[i]; }
  return p[p.length - 1];
}
// Started shows whose next episode is out (or movies), the most recently watched first.
export function upNext(shows, media, lastAt) {
  return shows.filter(s => {
    if (tabOf(s, media) !== "watching") return false;
    const nx = view(s, media).next;
    return !!nx && released(nx.entry, media) != null;
  }).sort((a, b) => (lastAt.get(b.id) || 0) - (lastAt.get(a.id) || 0));
}

function PickCard({ show, why, onAgain }) {
  const v = view(show, store.media);
  const m = mediaOf(store.media, v.next?.entry.media_id ?? show.entries.find(e => e.media_id)?.media_id);
  const facts = [m?.year, (m?.genres || []).slice(0, 3).join(", "), m?.rating].filter(Boolean).join(" · ");
  return html`<article class="dcard pickbox">
    <${Cover} src=${coverOf(show)} letter=${(show.title || "?")[0].toUpperCase()} />
    <div class="info">
      <div class="top"><h3>${show.title}</h3></div>
      <div class="why">${why}</div>
      <div class="facts">${facts}</div>
      ${m?.desc ? html`<p>${m.desc}</p>` : null}
      <div class="go">
        ${v.next && html`<${WatchLink} show=${show} v=${v} class="watch">${v.next.entry.kind === "movie" ? "▶ Watch the movie" : `▶ Watch ${nextText(v.next)}`}<//>`}
        <button type="button" class="again" onClick=${onAgain}>Pick again</button>
      </div>
    </div>
  </article>`;
}

function TonightMode({ setMode }) {
  const shows = useStore(s => s.library.anime.shows);
  const media = useStore(s => s.media);
  const loaded = useStore(s => s.library.anime.loaded);
  const [pickId, setPickId] = useState(null), [lastAt, setLastAt] = useState(() => new Map());
  useEffect(() => {
    let on = true;
    api.events({ type: "anime" }).then(evs => {
      if (!on) return;
      const m = new Map();
      for (const e of evs) if (e.show_id != null && !e.undone && e.kind !== "remove") m.set(e.show_id, e.t);
      setLastAt(m);
    }).catch(() => {});
    return () => { on = false; };
  }, []);
  const list = useMemo(() => [...shows.values()], [shows]);
  const pool = useMemo(() => pickPool(list, media), [list, media]);
  const pick = shows.get(pickId) && pool.some(s => s.id === pickId) ? shows.get(pickId) : null;
  useEffect(() => { if (!pick && loaded) setPickId(pickForMe(pool, null)?.id ?? null); }, [pick, pool, loaded]);
  const up = useMemo(() => upNext(list, media, lastAt), [list, media, lastAt]);
  const why = s => [tabOf(s, media) === "hold" ? "On hold" : "Not started", s.pinned ? "pinned" : "", s.rec ? "recommended" : ""].filter(Boolean).join(" · ");
  return html`<div>
    <section class="tsec"><h3>Pick for me</h3>
      ${pick ? html`<${PickCard} show=${pick} why=${why(pick)} onAgain=${() => setPickId(pickForMe(pool, pick.id)?.id ?? null)} />`
        : html`<div class="empty">Nothing is waiting on your Plan to watch or On hold lists. Try Random for something new.</div>
          <button type="button" class="dmore has-i" onClick=${() => setMode("random")}><${Icon} name="dice" />Go to Random</button>`}
    </section>
    <section class="tsec"><h3>Up next${up.length > 0 && html`<small>${up.length} ready to watch</small>`}</h3>
      ${!up.length ? html`<div class="empty">You're all caught up. Nothing you're watching has a new episode waiting.</div>`
        : html`<div class="tstrip"><div class="strip">${up.slice(0, 16).map(s => {
            const v = view(s, media), cover = coverOf(s);
            return html`<${WatchLink} key=${s.id} show=${s} v=${v}>
              ${cover ? html`<img src=${cover} alt="" loading="lazy" onError=${e => e.currentTarget.replaceWith(Object.assign(document.createElement("div"), { className: "ph", textContent: s.title[0].toUpperCase() }))} />`
                : html`<div class="ph">${s.title[0].toUpperCase()}</div>`}
              <b>${s.title}</b><span>${v.next.entry.kind === "movie" ? "Movie" : nextText(v.next) + " next"}</span><//>`;
          })}</div></div>`}
    </section>
  </div>`;
}

const MODES = [["season", "Season"], ["tonight", "Tonight"], ["random", "Random"]];

export default function DiscoverView() {
  const [mode, setMode] = useLocal("dMode", "season", MODES.map(m => m[0]));
  const lang = useLang();
  const list = useOnList("anime");
  return html`<section class="discover">
    <${Tabs} id="dmode" variant="seg" class="dmodes" label="Discover" value=${mode} onChange=${setMode} items=${MODES.map(([key, label]) => ({ key, label }))} />
    ${mode === "season" ? html`<${SeasonMode} lang=${lang} list=${list} />`
      : mode === "random" ? html`<${RandomMode} lang=${lang} list=${list} />`
      : html`<${TonightMode} setMode=${setMode} />`}
  </section>`;
}
