// My anime / My manga (1.x §2 and §9): filter bar, tag shelf, status tabs with counts, tab actions (share picks,
// Check matches, Combine), the Continue watching shelf, the cards, and the opened card.
// Props: {type: "anime" | "manga", nav} (see app.js). The library for `type` is loaded before this mounts.
import { html, useState, useEffect, useCallback, useMemo } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { store, useStore, act, undo } from "../store.js";
import { TABS, view, inTab } from "../model.js";
import {
  SORTS, matchesSearch, passes, emptyFilters, filtersOn, filterOptions, sortShows, tabCounts, continuePicks, doubts, duplicateGroups,
  shownTitle, savedTab,
} from "../listmodel.js";
import { PureCard, PlayLink, coverSrc } from "./card.js";
import OpenedView from "./opened.js";
import { Tabs } from "../ui/tabs.js";
import { Icon } from "../ui/icon.js";
import { Dropdown } from "../ui/dropdown.js";
import { confirmAsk } from "../ui/confirm.js";
import { toast } from "../ui/toast.js";
import { useShortcut } from "../shortcuts.js";

const ls = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
const KEYS = { anime: { tab: "tab2", sort: "sort" }, manga: { tab: "mTab", sort: "mSort" } };
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// The Add window switches the list to Plan to watch after an add (1.x), unless All is showing.
const tabSetters = {};
export function showAddedTab(type) { tabSetters[type]?.(t => t === "all" ? t : "plan"); }

// The card grows into the opened card (the prototype's view transition), where the browser can.
function transition(change, cardEl) {
  if (!document.startViewTransition || calm() || !cardEl) return change();
  cardEl.style.viewTransitionName = "opened";
  const t = document.startViewTransition(() => { cardEl.style.viewTransitionName = ""; change(); return new Promise(r => setTimeout(r, 30)); });
  t.finished.catch(() => {});
}

// Continue watching (1.x renderContinue): covers of the shows you moved forward most recently, each opening its next episode.
function ContinueShelf({ picks, lang, env }) {
  if (!picks.length) return null;
  const media = store.media;
  return html`<div class="controw"><h3>Continue watching</h3><div class="strip">${picks.map(s => {
    const v = view(s, media), nx = v.next, src = coverSrc(s, v, media);
    return html`<${PlayLink} key=${s.id} show=${s} v=${v} type="anime" env=${env} class="cont">
      ${src ? html`<img src=${src} alt="" loading="lazy" />` : html`<span class="ph">${s.title[0]}</span>`}
      <b>${shownTitle(s, media, lang)}</b><span>${nx.entry.kind === "movie" ? "Movie" : `${nx.season ? `S${nx.season} ` : ""}E${nx.ep} next`}</span>
    <//>`;
  })}</div></div>`;
}

// The thumbs-up picks, duplicates to combine, and matches to check (1.x renderActions).
function TabActions({ type, tab, shows, media, nav }) {
  const running = useStore(s => !!s.resolve?.running);
  const nDoubt = running ? 0 : new Set(doubts(shows, media).map(d => d.show.id)).size;   // wait until matching is done before asking
  const dups = useMemo(() => duplicateGroups(shows), [shows]);
  const combine = async () => {
    const names = dups.map(g => g.map(s => `“${s.title}”`).join(" + ")).join("\n");
    if (!await confirmAsk(`Combine these into one card each? Progress, notes and links are kept.\n\n${names}`, { okText: "Combine" })) return;
    // Each merge is its own change; only the newest app change can be undone, so the toast offers Undo for the last one.
    const pairs = dups.flatMap(g => g.slice(1).map(s => [g[0].id, s.id]));
    let last = null;
    for (const [into, from] of pairs) if (!(last = await act(api.mergeShows(into, from), { quiet: true }))) return;
    const ev = last?.event;
    toast(pairs.length > 1 ? `Combined ${pairs.length + dups.length} shows into ${dups.length}. Only the last one can be undone.` : ev?.label || "Combined",
      ev?.undoable ? { undo: () => undo(ev.id) } : {});
  };
  const rec = tab === "rec";
  if (!rec && !nDoubt && !dups.length) return null;
  return html`<div class="tabactions">
    ${rec && html`<button type="button" class="has-i" onClick=${() => nav.go("friends")}><${Icon} name="share" />Share with friends</button>
      <button type="button" class="has-i" onClick=${() => { location.href = api.recsExportUrl(); }}><${Icon} name="download" />Save as a file</button>
      <span class="hint">Friends add your code under Friends and always see your latest picks.</span>`}
    ${nDoubt > 0 && html`<span class="hint">${nDoubt} ${type === "manga" ? "manga" : nDoubt > 1 ? "shows" : "show"} may be matched to the wrong entry.</span>
      <button type="button" class="has-i" onClick=${() => nav.openMatches(type)}><${Icon} name="search" />Check matches</button>`}
    ${dups.length > 0 && html`<span class="hint">Some shows are listed more than once (they are seasons of the same show).</span>
      <button type="button" class="has-i" onClick=${combine}><${Icon} name="merge" />Combine</button>`}
  </div>`;
}

export default function ListView({ type, nav }) {
  const lib = useStore(s => s.library[type]);
  const media = useStore(s => s.media);
  const lang = useStore(s => s.settings.titleLang) || ls.get("titleLang") || "en";
  const running = useStore(s => !!s.resolve?.running);
  const site = useStore(s => s.settings.search || "");
  const msite = useStore(s => s.settings.msearch || "");
  const env = useMemo(() => ({ site, msite, running }), [site, msite, running]);
  const recent = useStore(s => s.events);
  const keys = KEYS[type];
  const [tab, setTab] = useState(() => savedTab(ls.get(keys.tab), type));
  const [sort, setSort] = useState(() => SORTS[type].some(([k]) => k === ls.get(keys.sort)) ? ls.get(keys.sort) : "az");
  const [q, setQ] = useState("");
  const [filt, setFilt] = useState(emptyFilters);
  const [shelf, setShelf] = useState(false);
  const [open, setOpen] = useState(null);
  const [log, setLog] = useState(null);
  tabSetters[type] = setTab;

  useEffect(() => { ls.set(keys.tab, tab); }, [tab]);
  useEffect(() => { ls.set(keys.sort, sort); }, [sort]);
  useEffect(() => { if (type === "anime") api.events({ type }).then(setLog, () => setLog([])); }, [type]);

  const tabs = TABS[type];
  const step = d => { const i = tabs.findIndex(([k]) => k === tab); setTab(tabs[(i + d + tabs.length) % tabs.length][0]); };
  useShortcut("tabStep", step);

  const onOpen = useCallback(id => {
    transition(() => setOpen(id), document.querySelector(`.card[data-id="${id}"]`));
  }, []);
  const close = useCallback(() => setOpen(null), []);

  const shows = useMemo(() => lib.order.map(id => lib.shows.get(id)).filter(Boolean), [lib]);
  const counts = useMemo(() => tabCounts(shows, media, type), [shows, media]);
  const opts = useMemo(() => type === "anime" ? filterOptions(shows, media) : null, [shows, media]);
  const needle = q.trim().toLowerCase();
  const shown = useMemo(() => sortShows(shows.filter(s => inTab(s, media, tab) && matchesSearch(s, media, needle, lang)
    && (type !== "anime" || passes(s, media, filt))), media, sort, tab), [shows, media, tab, needle, lang, filt, sort]);
  const picks = useMemo(() => type === "anime" && tab === "watching" && !needle && log ? continuePicks(shows, media, [...log, ...recent]) : [],
    [shows, media, tab, needle, log, recent]);

  const active = filtersOn(filt) || !!needle;
  const clear = () => { setFilt(emptyFilters()); setQ(""); };
  const f = (k, val) => setFilt(x => ({ ...x, [k]: val }));
  const empty = !shows.length ? (type === "manga" ? "No manga yet. Add one with the Add button, or find something in Discover." : "Nothing on your list yet. Add a show with the Add button.")
    : tab === "rec" ? "Nothing recommended yet. Use the thumbs-up on a card."
    : tab === "upcoming" ? "No unreleased shows on your list. Shows that haven't premiered yet land here."
    : needle ? "Nothing matches that search." : "Nothing here.";

  let filters = null;
  if (opts) {
    const year = opts.years.includes(filt.year) ? filt.year : "";
    const ratingOpts = [["", "Any rating"], ...opts.ratings.map(([r, n]) => [r, `${r} · ${n}`]), ...(opts.unrated ? [["none", `Not rated yet · ${opts.unrated}`]] : [])];
    const rating = ratingOpts.some(([k]) => k === filt.rating) ? filt.rating : "";
    filters = html`
      <${Dropdown} options=${[["", "Any year"], ...opts.years.map(y => [y, y])]} value=${year} label="Year" class=${year ? "on" : ""} onPick=${y => f("year", y)} />
      <${Dropdown} options=${ratingOpts} value=${rating} label="Age rating" class=${rating ? "on" : ""} onPick=${r => f("rating", r)} />
      ${opts.with.length > 0 && html`<${Dropdown} options=${[["", "Anyone"], ...opts.with.map(([k, n]) => [k, `With ${n}`])]} value=${filt.with}
        label="Watching with" class=${filt.with ? "on" : ""} onPick=${w => f("with", w)} />`}
      <button type="button" class=${"tagbtn has-i" + (filt.tags.length ? " on" : "")} aria-expanded=${String(shelf)} onClick=${() => setShelf(s => !s)}>
        <${Icon} name="tag" />Tags${filt.tags.length ? ` (${filt.tags.length})` : ""} ${shelf ? "▴" : "▾"}</button>`;
  }

  return html`<section class="listview" data-type=${type}>
    <div class="bar">
      <input type="search" value=${q} placeholder=${type === "manga" ? "Search your manga…" : "Search your list…"} aria-label=${type === "manga" ? "Search your manga" : "Search your list"}
        onInput=${e => setQ(e.currentTarget.value)} />
      <${Dropdown} options=${SORTS[type]} value=${sort} label="Sort by" onPick=${setSort} />
      ${filters}
      ${active && html`<button type="button" class="clear has-i" onClick=${clear}><${Icon} name="close" />Clear</button>`}
      <button type="button" class="addbtn has-i" onClick=${() => nav.openAdd(type)}><${Icon} name="add" />Add</button>
    </div>
    ${opts && shelf && html`<div class="shelf">${opts.tags.length ? opts.tags.map(([t, n]) => html`<label key=${t}>
        <input type="checkbox" checked=${filt.tags.includes(t)} onChange=${e => f("tags", e.currentTarget.checked ? [...filt.tags, t] : filt.tags.filter(x => x !== t))} />
        <span>${t}</span><i>${n}</i></label>`)
      : html`<span class="meta">${running ? "Loading tags…" : "No tags yet."}</span>`}</div>`}
    <div class="tabs-row"><${Tabs} id=${type + "tabs"} label="Status" value=${tab} onChange=${setTab} items=${tabs.map(([k, label]) =>
      ({ key: k, label, count: counts[k], kind: k === "airing" ? "air" : "", class: k === "airing" ? "airing-tab" : "" }))} /></div>
    <${TabActions} type=${type} tab=${tab} shows=${shows} media=${media} nav=${nav} />
    <${ContinueShelf} picks=${picks} lang=${lang} env=${env} />
    ${shown.length ? html`<ul class="cards">${shown.map(s => html`<${PureCard} key=${s.id} id=${s.id} type=${type} lang=${lang} site=${site} msite=${msite} running=${running} onOpen=${onOpen} />`)}</ul>`
      : html`<p class="empty">${empty}</p>`}
    ${open != null && html`<${OpenedView} id=${open} type=${type} lang=${lang} env=${env} onClose=${close} />`}
  </section>`;
}

