// The page shell: top bar (logo, Anime | Manga | Friends, sub-tabs), routing, floating buttons, back to top,
// resolve pill, keyboard shortcuts, and the screen shown when the 1.x migration failed.
//
// What app.js passes to each view (later tasks replace web/js/views/*.js and keep these props):
//   nav = {
//     view,                 current route: "list" | "discover" | "calendar" | "stats" | "manga" | "friends"
//     mSub,                 manga sub-page: "list" | "discover" | "stats"
//     go(v),                switch page: any route above, or "anime" (back to the last anime page)
//     goManga(sub),         switch to a manga sub-page
//     openAdd(type),        open the Add window for "anime" | "manga"
//     openMatches(type),    open Check matches for "anime" | "manga"
//   }
//   ListView          {type: "anime" | "manga", nav}     My anime (view "list") and My manga (view "manga", mSub "list")
//   DiscoverView      {nav}                              anime Discover
//   CalendarView      {nav}
//   StatsView         {type: "anime" | "manga", nav}     a new mount each time Stats opens (so it reads the events again)
//   FriendsView       {nav}
//   MangaDiscoverView {nav}
//   AddView           {type, nav, onClose}               a window over the page (A key or nav.openAdd)
//   MatchesView       {type, nav, onClose}               a window over the page (nav.openMatches)
//   GearView          {panel: "gear" | "xfer", nav, onClose, update}
//                     the settings panel (gear button) or the import/export panel (arrows button); `update` is
//                     GET /api/update (or null), loaded once at start; onUpdate(info) hands a fresher one back (the red dot); call onClose to close
//   CardView, OpenedView are used by ListView only.
// The library for a type is loaded (store.load) before its ListView / StatsView mounts; views read it with useStore.
// Cards: wrap with store.pure() and read with useShowView(id) -> {show, v}, where v = model.view(show, media). It redraws
// when the show or any of its entries' media change (airing counts, released episodes), not on other shows' edits.
// Plain useShow(id) only follows the show object, so a card using it would miss media-only updates.
import { html, render, useState, useEffect, useRef } from "/web/vendor/preact-htm.js";
import * as api from "./api.js";
import { store, set, useStore, load, loadSettings } from "./store.js";
import { boot as themeBoot, syncTheme } from "./theme.js";
import { initMascot, MascotHead } from "./mascot.js";
import { installShortcuts } from "./shortcuts.js";
import { Tabs } from "./ui/tabs.js";
import { Icon } from "./ui/icon.js";
import { toast } from "./ui/toast.js";
import { migrationView } from "./model.js";
import { confirmAsk } from "./ui/confirm.js";
import ListView from "./views/list.js";
import DiscoverView from "./views/discover.js";
import CalendarView from "./views/calendar.js";
import StatsView from "./views/stats.js";
import FriendsView from "./views/friends.js";
import MangaDiscoverView from "./views/mangadiscover.js";
import AddView from "./views/add.js";
import MatchesView from "./views/matches.js";
import GearView from "./views/gear.js";

const ANIME_VIEWS = ["list", "discover", "calendar", "stats"];
const VIEWS = [...ANIME_VIEWS, "manga", "friends"];
const MANGA_SUBS = ["list", "discover", "stats"];
const ls = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function startRoute() {
  const view = VIEWS.includes(ls.get("view")) ? ls.get("view") : "list";
  const animeView = ANIME_VIEWS.includes(view) ? view : ANIME_VIEWS.includes(ls.get("animeView")) ? ls.get("animeView") : "list";
  const mSub = MANGA_SUBS.includes(ls.get("mSub")) ? ls.get("mSub") : "list";
  return { view, animeView, mSub };
}

const Logo = () => html`<svg class="logo" viewBox="0 0 64 64" aria-hidden="true">
<defs><linearGradient id="lgbg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--mat-gradient-start)"/><stop offset="1" style="stop-color:var(--mat-gradient-end)"/></linearGradient></defs>
<rect x="1" y="1" width="62" height="62" rx="18" fill="url(#lgbg)"/>
<g transform="rotate(-6 32 33.75)"><rect x="20.5" y="10.5" width="27.75" height="43" rx="2" fill="#8f6ad8"/><rect x="19" y="9" width="27.75" height="43" rx="2" fill="#fff1f8"/><rect x="19" y="9" width="4.25" height="43" rx="2" fill="#b98cff"/><rect x="21.25" y="9" width="2" height="43" fill="#b98cff"/>
<rect x="25.5" y="12" width="17.5" height="1.75" rx=".9" fill="#3a124f"/><rect x="25.5" y="15.25" width="12" height="1.25" rx=".6" fill="#b98cff"/>
<rect x="26.75" y="21.5" width="15" height="15" rx="4.25" fill="#ff5ea8"/><polygon points="31.5,25.75 31.5,32.25 37.5,29" fill="#fff1f8"/>
<rect x="25.5" y="41.25" width="17.5" height="1.25" rx=".6" fill="#b98cff"/><rect x="25.5" y="44" width="12" height="1.25" rx=".6" fill="#d9c2ff"/><rect x="25.5" y="47.25" width="5" height="1.25" rx=".6" fill="#ff5ea8"/></g>
<polygon class="spark" fill="#ffe3f4" points="13.5,5.0 14.4,8.6 18.0,9.5 14.4,10.4 13.5,14.0 12.6,10.4 9.0,9.5 12.6,8.6"/><polygon fill="#c9a7ff" points="52.5,6.0 53.1,8.4 55.5,9.0 53.1,9.6 52.5,12.0 51.9,9.6 49.5,9.0 51.9,8.4"/><polygon class="spark" fill="#ffe3f4" points="54.0,45.5 54.9,49.1 58.5,50.0 54.9,50.9 54.0,54.5 53.1,50.9 49.5,50.0 53.1,49.1"/><polygon fill="#c9a7ff" points="11.5,47.5 12.0,49.5 14.0,50.0 12.0,50.5 11.5,52.5 11.0,50.5 9.0,50.0 11.0,49.5"/><polygon fill="#ffe3f4" points="55.5,28.4 55.8,29.7 57.1,30.0 55.8,30.3 55.5,31.6 55.2,30.3 53.9,30.0 55.2,29.7"/>
</svg>`;

// ---- loading a type's library once, with a retry on failure
const loading = { anime: null, manga: null };
function ensureLoaded(type) {
  if (store.library[type].loaded || loading[type]) return loading[type];
  loading[type] = load(type).catch(e => { toast("Couldn't load your list: " + e.message, { error: true }); set({ loadError: { ...store.loadError, [type]: e.message } }); })
    .finally(() => { loading[type] = null; });
  return loading[type];
}

function NeedsLibrary({ type, children }) {
  const ready = useStore(s => s.library[type].loaded);
  const err = useStore(s => s.loadError?.[type]);
  useEffect(() => { ensureLoaded(type); }, [type]);
  if (ready) return children;
  if (err) return html`<section class="soon"><h2>Couldn't load your ${type}</h2><p class="dim">${err}</p>
    <div class="row"><button type="button" onClick=${() => { set({ loadError: { ...store.loadError, [type]: null } }); ensureLoaded(type); }}>Try again</button></div></section>`;
  return html`<p class="empty">Loading your ${type === "manga" ? "manga" : "list"}…</p>`;
}

function ResolvePill() {
  const r = useStore(s => s.resolve);
  if (!r?.running) return null;
  return html`<div id="resolvePill" role="status">${r.phase || "Working"}… ${r.done ?? 0} / ${r.total ?? 0}</div>`;
}

// Back to top: pops up from the bottom with the jelly overshoot, drops away again near the top.
function ToTop() {
  const ref = useRef();
  useEffect(() => {
    const b = ref.current;
    let shown = false, anim = null;
    const setShown = on => {
      if (on === shown) return;
      shown = on;
      anim?.cancel(); b.getAnimations?.().forEach(a => a.cancel());
      if (on) b.classList.add("show");
      if (calm() || !b.animate) { if (!on) b.classList.remove("show"); return; }
      if (on) {
        anim = b.animate([{ transform: "translateY(90px)", opacity: 0 }, { transform: "translateY(0)", opacity: 1 }], { duration: 600, easing: "cubic-bezier(.34, 1.75, .5, 1)", fill: "backwards" });
        b.animate([{ scale: ".6 1.3" }, { scale: "1.16 .82", offset: .35 }, { scale: ".95 1.07", offset: .65 }, { scale: "1 1" }], { duration: 600, easing: "ease-out" });
      } else {
        anim = b.animate([{ transform: "translateY(0)", opacity: 1 }, { transform: "translateY(90px)", opacity: 0 }], { duration: 220, easing: "ease-in", fill: "forwards" });
        anim.onfinish = () => { if (!shown) { b.classList.remove("show"); anim.cancel(); } };
      }
    };
    const onScroll = () => setShown(scrollY > 300);
    addEventListener("scroll", onScroll, { passive: true });
    return () => removeEventListener("scroll", onScroll);
  }, []);
  return html`<button ref=${ref} id="toTop" class="fab" type="button" aria-label="Back to top" data-tip="Back to top"
    onClick=${() => scrollTo({ top: 0, behavior: calm() ? "auto" : "smooth" })}><${Icon} name="chevronUp" class="" /></button>`;
}

// Shown instead of the app when moving the 1.x list into 2.0 failed on the first start and the list is still empty.
// Nothing was written; the old files are as they were. "Try again" runs the migration of that folder again (POST /api/migrate).
// "Go back to the old version" puts the app files from before the update back (POST /api/update/rollback), then the server restarts.
function MigrationError({ m }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const tryAgain = async () => {
    if (!m.from) return location.reload();
    setBusy(true); setMsg("Trying again…");
    try {
      const r = await api.migrate(m.from);
      if (r?.ok) return location.reload();
      setMsg("It didn't work: " + (r?.error || "unknown error"));
    } catch (e) { setMsg("It didn't work: " + e.message); }
    setBusy(false);
  };
  const goBack = async () => {
    if (!await confirmAsk("Go back to the version of Animus you had before? Your list stays as it is.", { okText: "Go back" })) return;
    setBusy(true); setMsg("");
    try { await api.updateRollback(); }
    catch (e) { setBusy(false); setMsg(e.message); return; }
    setMsg("Going back… the page reloads when the old version is up.");
    let tries = 0;
    const wait = async () => {
      try { if ((await fetch("/", { cache: "no-store" })).ok && tries > 2) return location.reload(); } catch {}
      if (++tries < 40) setTimeout(wait, 750);
      else setMsg("It's taking a while. Close the black window and start Animus again.");
    };
    setTimeout(wait, 1000);
  };
  return html`<main><section class="soon">
    <div class="soon-art">✦</div>
    <h2>Your list wasn't changed</h2>
    <p>Animus 2.0 couldn't bring in your list from the older version, so it left everything as it was.</p>
    ${m.error && html`<pre>${m.error}</pre>`}
    ${m.from && html`<p class="dim">Your list is still in ${m.from}</p>`}
    ${(m.notes || []).map(n => html`<p class="dim">${n}</p>`)}
    <div class="row">
      <button type="button" disabled=${busy} onClick=${tryAgain}>Try again</button>
      <button type="button" class="addbtn" disabled=${busy} onClick=${goBack}>Go back to the old version</button>
    </div>
    ${msg && html`<p class="dim" role="status">${msg}</p>`}
  </section></main>`;
}

// Notes from bringing the 1.x list over (a link with no season to go on, a second rating…), shown once after it worked.
// Closing it is remembered per migration (its time).
function MigrationNotes() {
  const [closed, setClosed] = useState(() => ls.get("migrationNotesSeen"));
  const at = useStore(s => migrationView(s.status, closed).notice?.at ?? null);
  if (at == null) return null;
  const m = store.status.migration;
  const close = () => { ls.set("migrationNotesSeen", String(at)); setClosed(String(at)); };
  return html`<section class="mignotes" role="status">
    <h3>Your 1.x list is here</h3>
    <p class="dim">A few things didn't fit 2.0 exactly, so they were kept in the notes:</p>
    <ul>${m.notes.map(n => html`<li>${n}</li>`)}</ul>
    <button type="button" class="btn-lite" onClick=${close}>Got it</button>
  </section>`;
}

function App() {
  const [route, setRoute] = useState(startRoute);
  const [panel, setPanel] = useState(null);      // "gear" | "xfer" | null
  const [adding, setAdding] = useState(null);    // "anime" | "manga" | null
  const [matching, setMatching] = useState(null);
  const [update, setUpdate] = useState(null);
  const failedAt = useStore(s => migrationView(s.status).lockout?.at ?? null);   // a plain value: status changes every poll
  const layout = useStore(s => s.settings.layout);

  const go = v => {
    if (v === "anime") v = route.animeView;
    if (!VIEWS.includes(v)) return;
    setPanel(null);
    setRoute(r => {
      const next = { ...r, view: v, animeView: ANIME_VIEWS.includes(v) ? v : r.animeView };
      ls.set("view", v);
      if (ANIME_VIEWS.includes(v)) ls.set("animeView", v);
      return next;
    });
  };
  const goManga = sub => {
    if (!MANGA_SUBS.includes(sub)) return;
    ls.set("mSub", sub); ls.set("view", "manga");
    setPanel(null);
    setRoute(r => ({ ...r, view: "manga", mSub: sub }));
  };
  const canAdd = () => route.view === "list" || (route.view === "manga" && route.mSub === "list");
  const nav = { view: route.view, mSub: route.mSub, go, goManga, openAdd: type => setAdding(type), openMatches: type => setMatching(type) };

  const live = useRef();
  live.current = { go, canAdd, openAdd: () => setAdding(route.view === "manga" ? "manga" : "anime") };
  useEffect(() => {
    installShortcuts({ go: v => live.current.go(v), canAdd: () => live.current.canAdd(), openAdd: () => live.current.openAdd() });
    api.update().then(u => u?.current && setUpdate(u)).catch(() => {});
  }, []);

  useEffect(() => { document.body.dataset.view = route.view; }, [route.view]);
  useEffect(() => {
    const full = (layout || ls.get("layout")) === "full";
    document.body.classList.toggle("full-cards", full);
  }, [layout]);

  if (failedAt != null) return html`<${MigrationError} m=${store.status.migration} />`;

  const inAnime = ANIME_VIEWS.includes(route.view);
  const top = inAnime ? "anime" : route.view;
  let page;
  if (route.view === "list") page = html`<${NeedsLibrary} type="anime"><${ListView} type="anime" nav=${nav} /><//>`;
  else if (route.view === "discover") page = html`<${DiscoverView} nav=${nav} />`;
  else if (route.view === "calendar") page = html`<${CalendarView} nav=${nav} />`;
  else if (route.view === "stats") page = html`<${NeedsLibrary} type="anime"><${StatsView} key="as" type="anime" nav=${nav} /><//>`;
  else if (route.view === "friends") page = html`<${FriendsView} nav=${nav} />`;
  else if (route.mSub === "discover") page = html`<${MangaDiscoverView} nav=${nav} />`;
  else if (route.mSub === "stats") page = html`<${NeedsLibrary} type="manga"><${StatsView} key="ms" type="manga" nav=${nav} /><//>`;
  else page = html`<${NeedsLibrary} type="manga"><${ListView} type="manga" nav=${nav} /><//>`;

  return html`
    <main>
      <header>
        <h1><${Logo} /><span class="wordmark" role="img" aria-label="Animus Obscurus">Animus</span></h1>
        <${Tabs} id="vs" variant="seg" label="Section" value=${top} onChange=${k => k === "manga" ? goManga(route.mSub) : go(k)} items=${[
          { key: "anime", label: "Anime" }, { key: "manga", label: "Manga" },
          { key: "friends", label: "Friends", icon: "friends", kind: "gold", class: "friends-tab", title: "Friends: shared picks, share code, compare" }]} />
      </header>
      ${inAnime && html`<${Tabs} id="asub" variant="seg" class="dmodes subnav" label="Anime" value=${route.view} onChange=${go} items=${[
        { key: "list", label: "My anime" }, { key: "discover", label: "Discover" }, { key: "calendar", label: "Calendar" }, { key: "stats", label: "Stats" }]} />`}
      ${route.view === "manga" && html`<${Tabs} id="msub" variant="seg" class="dmodes subnav" label="Manga" value=${route.mSub} onChange=${goManga} items=${[
        { key: "list", label: "My manga" }, { key: "discover", label: "Discover" }, { key: "stats", label: "Stats" }]} />`}
      <${MigrationNotes} />
      ${page}
    </main>
    <${MascotHead} />
    <button id="gear" class=${"fab" + (update?.available ? " has-update" : "")} type="button" aria-label="Settings" aria-haspopup="dialog"
      aria-expanded=${String(panel === "gear")} data-tip="Settings" onClick=${() => setPanel(p => p === "gear" ? null : "gear")}>
      <${Icon} name="gear" class="" /><i class="dot"></i></button>
    <button id="xfer" class="fab" type="button" aria-label="Import and export" aria-haspopup="dialog"
      aria-expanded=${String(panel === "xfer")} data-tip="Import & export" onClick=${() => setPanel(p => p === "xfer" ? null : "xfer")}>
      <${Icon} name="xfer" class="" /></button>
    <${ToTop} />
    <${ResolvePill} />
    ${panel && html`<${GearView} panel=${panel} nav=${nav} update=${update} onUpdate=${setUpdate} onClose=${() => setPanel(null)} />`}
    ${adding && html`<${AddView} type=${adding} nav=${nav} onClose=${() => setAdding(null)} />`}
    ${matching && html`<${MatchesView} type=${matching} nav=${nav} onClose=${() => setMatching(null)} />`}
  `;
}

// ---- the server's background work: poll /api/status every 3 s while it runs (else every 15 s);
// reload the loaded lists while it works and once it's done, so new matches and seasons show up.
let pollTimer = 0, ticks = 0;
async function poll() {
  clearTimeout(pollTimer);
  let s = null;
  try { s = await api.status(); } catch {}
  if (s) {
    const was = !!store.resolve?.running, now = !!s.resolve?.running;
    set({ status: s, resolve: s.resolve || null });
    if ((was && !now) || (now && ++ticks % 3 === 0))
      for (const type of ["anime", "manga"]) if (store.library[type].loaded) load(type).catch(() => {});
  }
  pollTimer = setTimeout(poll, store.resolve?.running ? 3000 : 15000);
}

themeBoot();
render(html`<${App} />`, document.getElementById("app"));
loadSettings().then(syncTheme);
initMascot();
poll();
