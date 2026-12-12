// Manga Discover (1.x §9): Trending, Most popular, Top rated, New & ongoing, Random (AniList manga).
import { html, useState, useEffect, useRef } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { Tabs } from "../ui/tabs.js";
import { Dropdown } from "../ui/dropdown.js";
import { Icon } from "../ui/icon.js";
import { DCard, RollBar, MoreButton, useLocal, useOnList, useLang } from "./discover.js";

const MODES = [["trending", "Trending"], ["popular", "Most popular"], ["top", "Top rated"], ["new", "New & ongoing"], ["random", "Random"]];
const ORIGINS = [["", "Anywhere"], ["JP", "Japan · manga"], ["KR", "Korea · manhwa"], ["CN", "China · manhua"]];
const GENRES = ["Action", "Adventure", "Comedy", "Drama", "Ecchi", "Fantasy", "Horror", "Mahou Shoujo", "Mecha", "Music", "Mystery", "Psychological",
  "Romance", "Sci-Fi", "Slice of Life", "Sports", "Supernatural", "Thriller"];
const FORMAT = { MANGA: "Manga", ONE_SHOT: "One-shot", NOVEL: "Novel" };
const STATE = { RELEASING: "Ongoing", FINISHED: "Finished", HIATUS: "On hiatus", CANCELLED: "Cancelled", NOT_YET_RELEASED: "Not yet released" };
const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const kindOf = f => f.country === "KR" && f.format === "MANGA" ? "Manhwa" : f.country === "CN" && f.format === "MANGA" ? "Manhua" : FORMAT[f.format] || "";
const facts = sh => [kindOf(sh), sh.year, sh.chapters && count(sh.chapters, "chapter"), sh.volumes && count(sh.volumes, "volume")].filter(Boolean).join(" · ");

export default function MangaDiscoverView() {
  const [mode, setMode] = useLocal("mdMode", "trending", MODES.map(m => m[0]));
  const [kind, setKind] = useLocal("mdKind", "anything", ["anything", "gems", "known"]);
  const [hide, setHide] = useLocal("mdHide", false);
  const [origin, setOrigin] = useState(""), [genre, setGenre] = useState(""), [query, setQuery] = useState(""), [page, setPage] = useState(1);
  const [text, setText] = useState("");
  const [state, setState] = useState({ shows: [], more: false, loading: true, error: "" });
  const [retry, setRetry] = useState(0);
  const lang = useLang(), list = useOnList("manga");
  const token = useRef(0);
  // One request per change of filters or page; a reply that arrives after a newer request started is dropped.
  useEffect(() => {
    const mine = ++token.current, more = page > 1 && mode !== "random";
    setState(s => ({ ...s, shows: more ? s.shows : [], loading: true, error: "" }));
    (async () => {
      try {
        let d;
        if (mode === "random") {
          const all = (await api.mangaRandom({ kind, n: 6 })).shows;
          d = { shows: [...all.filter(s => !list.have(s)), ...all.filter(list.have)].slice(0, 6), more: false };
        } else d = await api.mangaBrowse({ sort: mode, origin, genre, search: query, page });
        if (mine === token.current) setState(s => ({ shows: more ? [...s.shows, ...d.shows] : d.shows, more: d.more, loading: false, error: "" }));
      } catch { if (mine === token.current) setState(s => ({ ...s, loading: false, error: "Couldn't reach AniList. Check your internet and try again." })); }
    })();
  }, [mode, kind, origin, genre, query, page, retry]);
  const reset = f => v => { f(v); setPage(1); };
  const roll = () => { setPage(1); setRetry(retry + 1); };
  const shows = state.shows.filter(s => !(hide && list.have(s)));
  const submit = v => { setText(v); if (v === "" && query) { setQuery(""); setPage(1); } };
  return html`<section class="discover">
    <${Tabs} id="mmode" variant="seg" class="dmodes mmodes" label="Manga Discover" value=${mode} onChange=${reset(setMode)} items=${MODES.map(([key, label]) => ({ key, label }))} />
    ${mode === "random"
      ? html`<${RollBar} loading=${state.loading} onRoll=${roll} kind=${kind} onKind=${k => { setKind(k); setPage(1); }} />`
      : html`<div class="dbar">
        <input type="search" placeholder="Search manga on AniList…" aria-label="Search manga on AniList" value=${text}
          onInput=${e => submit(e.currentTarget.value)} onKeyDown=${e => { if (e.key === "Enter") { setQuery(text.trim()); setPage(1); } }} />
        <span class="grow"></span>
        <button type="button" class=${"has-i" + (hide ? " on" : "")} aria-pressed=${String(hide)} onClick=${() => setHide(!hide)}><${Icon} name="hide" />Hide ones on my list</button>
        <${Dropdown} options=${ORIGINS} value=${origin} label="Where from" class=${origin ? "on" : ""} onPick=${reset(setOrigin)} />
        <${Dropdown} options=${[["", "All genres"], ...GENRES.map(g => [g, g])]} value=${genre} label="Genre" class=${genre ? "on" : ""} onPick=${reset(setGenre)} />
      </div>`}
    ${state.error ? html`<div class="empty">${state.error}</div><${MoreButton} icon="refresh" onClick=${() => setRetry(retry + 1)}>Try again<//>`
      : html`${!shows.length ? html`<div class="empty">${state.loading ? "Loading…" : "No manga match."}</div>`
        : html`<div class=${"dgrid" + (state.loading ? " busy" : "")}>${shows.map(sh => html`<${DCard} key=${sh.id} sh=${sh} lang=${lang} list=${list}
            url=${sh.url} facts=${facts(sh)} air=${STATE[sh.status] || ""} />`)}</div>`}
        ${state.more && mode !== "random" && html`<${MoreButton} disabled=${state.loading} onClick=${() => setPage(page + 1)}>${state.loading ? "Loading…" : "Show more"}<//>`}`}
  </section>`;
}
