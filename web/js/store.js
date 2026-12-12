// The page's one store. Shows and media are replaced, never changed in place, so `===` tells what changed:
// a card that reads its show with useShowView(id) redraws only when that show or one of its media objects is replaced.
//
//   store.settings                    GET /api/settings (kept in step by saveSettings)
//   store.library.anime / .manga      {shows: Map(id -> Show), order: [id] (server order), loaded: bool}
//   store.media                       Map(id -> Media), shared by both types
//   store.resolve                     the server's background matching state (Resolve)
//   store.status                      GET /api/status (version, migration, data_dir)
//   store.events                      the latest events seen in Change responses (newest last, at most 50)
//   store.loadError                   {anime, manga}: why the last load failed (app.js shows it with Try again)
import { h, useReducer, useEffect, useRef, Component } from "/web/vendor/preact-htm.js";
import * as api from "./api.js";
import { status as showStatus, view, mediaOf } from "./model.js";
import { toast } from "./ui/toast.js";

const lib = () => ({ shows: new Map(), order: [], loaded: false });
export const store = { settings: {}, library: { anime: lib(), manga: lib() }, media: new Map(), resolve: null, status: null, events: [], loadError: {} };

const subs = new Set();
export function subscribe(fn) { subs.add(fn); return () => subs.delete(fn); }
function emit() { for (const fn of [...subs]) fn(store); }

// Replace top-level store fields (e.g. set({resolve})) and tell subscribers.
export function set(patch) { Object.assign(store, patch); emit(); }

// Hook: the selector's value; the component redraws only when that value changes (=== unless `eq` is given).
export function useStore(selector, eq = Object.is) {
  const [, force] = useReducer(n => n + 1, 0);
  const sel = useRef(selector);
  sel.current = selector;
  const value = selector(store);
  const last = useRef(value);
  last.current = value;
  const same = useRef(eq);
  same.current = eq;
  useEffect(() => subscribe(() => { if (!same.current(sel.current(store), last.current)) force(); }), []);
  return value;
}

export function findShow(id) {
  return store.library.anime.shows.get(id) || store.library.manga.shows.get(id) || null;
}
// Hook for one card: redraws only when this show changes.
export const useShow = id => useStore(() => findShow(id));

// What a card shows depends on its show and on its entries' media (released, next, …), which change on their own
// (resolver reloads, Changes for other shows). showDeps(id) = [show, media of each entry]; sameItems compares item by item.
export function showDeps(id) {
  const show = findShow(id);
  return show ? [show, ...show.entries.map(e => mediaOf(store.media, e.media_id))] : [null];
}
export const sameItems = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
// Hook for a card: {show, v} where v = model.view(show, store.media); redraws when the show or any of its media change.
export function useShowView(id) {
  const [show] = useStore(() => showDeps(id), sameItems);
  return { show, v: show ? view(show, store.media) : null };
}

// Wrap a component so its parent redrawing doesn't redraw it unless its props change (shallow ===).
// Use it for cards: <${PureCard} key=${id} id=${id} ... /> with the card reading its show via useShowView(id).
export function pure(Fn) {
  return class Pure extends Component {
    shouldComponentUpdate(next) {
      const a = this.props, ka = Object.keys(a), kb = Object.keys(next);
      return ka.length !== kb.length || kb.some(k => a[k] !== next[k]);
    }
    render(p) { return h(Fn, p); }   // Fn as its own component: its hooks (store subscriptions, state) redraw it past this check
  };
}

// Same content keeps the old object, so a reload (the resolver poll) only redraws what really changed.
const same = (a, b) => a === b || (!!a && !!b && JSON.stringify(a) === JSON.stringify(b));
const mergeMedia = (obj, keep) => {
  const ids = Object.keys(obj || {});
  if (!ids.length) return;
  const m = new Map(store.media);
  for (const id of ids) { const n = Number(id), old = m.get(n); m.set(n, keep && same(old, obj[id]) ? old : obj[id]); }
  store.media = m;
};

export async function load(type) {
  const d = await api.library(type);
  const shows = new Map(), order = [], before = store.library[type].shows;
  for (const s of d.shows || []) {
    const old = before.get(s.id);
    shows.set(s.id, old && (busy(s.id) || same(old, s)) ? old : s);   // a progress save on its way keeps the local copy
    order.push(s.id);
  }
  mergeMedia(d.media, true);
  store.library = { ...store.library, [type]: { shows, order, loaded: true } };
  if (d.resolve) store.resolve = d.resolve;
  emit();
  return d;
}

function putShows(list, skip) {
  const next = { ...store.library }, copied = new Set();
  const own = type => {
    if (!copied.has(type)) { next[type] = { ...next[type], shows: new Map(next[type].shows), order: next[type].order }; copied.add(type); }
    return next[type];
  };
  for (const s of list) {
    if (skip && skip.has(s.id)) continue;
    const L = own(s.type);
    if (!L.shows.has(s.id)) L.order = [...L.order, s.id];
    L.shows.set(s.id, s);
  }
  return { next, own };
}

// Apply a Change from the server: changed shows replace the old objects, removed ones go, media merge in.
// `skip` = show ids not to overwrite (they have a newer local edit still on its way to the server).
export function applyChange(change, skip) {
  if (!change) return;
  const { next, own } = putShows(change.shows || [], skip);
  for (const id of change.removed || []) for (const type of ["anime", "manga"]) {
    if (!next[type].shows.has(id)) continue;
    const L = own(type);
    L.shows.delete(id);
    L.order = L.order.filter(x => x !== id);
  }
  store.library = next;
  mergeMedia(change.media);
  if (change.event) store.events = [...store.events.slice(-49), change.event];
  emit();
}

// Await an API call that returns a Change, apply it, and show its label (with Undo when the server says it can be undone).
// Errors become a red toast; act() then returns null.
export async function act(promise, { quiet = false, skip } = {}) {
  try {
    const change = await promise;
    applyChange(change, skip);
    const ev = change?.event;
    if (ev && !quiet) toast(ev.label, ev.undoable ? { undo: () => undo(ev.id) } : {});
    return change;
  } catch (e) {
    toast(e.message, { error: true });
    return null;
  }
}

// Progress edits show at once; the server's Change then replaces the show.
// Several saves for one show can be on their way, and their replies can come back in any order. Each save gets a
// number; a reply's show is used only when no newer save is still on its way and nothing newer was shown already.
// When the newest save fails, the page goes back to the newest show the server sent (or the show before these saves).
const saves = new Map();   // show id -> {seq, inflight: Set(seq), shown: seq on screen, best: {seq, show} | null, base: show}
const busy = id => (saves.get(id)?.inflight.size || 0) > 0;
export async function progress(showId, sets) {
  const old = findShow(showId);
  if (!old || !sets?.length) return null;
  let st = saves.get(showId);
  if (!st) saves.set(showId, st = { seq: 0, inflight: new Set(), shown: 0, best: null, base: old });
  if (!st.inflight.size) { st.base = old; st.best = null; }
  const seq = ++st.seq;
  st.inflight.add(seq);
  const want = new Map(sets.map(x => [x.entry_id, x.watched]));
  const local = { ...old, entries: old.entries.map(e => want.has(e.id) ? { ...e, watched: want.get(e.id) } : e) };
  local.status = showStatus(local, store.media);
  putLocal(local);
  let change = null;
  try { change = await api.progress(showId, sets); }
  catch (e) { toast(e.message, { error: true }); }
  st.inflight.delete(seq);
  const newerOnWay = [...st.inflight].some(x => x > seq);
  if (change) {
    const mine = (change.shows || []).find(x => x.id === showId);
    if (mine && (!st.best || seq > st.best.seq)) st.best = { seq, show: mine };
    const use = !newerOnWay && seq > st.shown;
    if (use) st.shown = seq;
    applyChange(change, use ? null : new Set([showId]));
    const ev = change.event;
    if (ev) toast(ev.label, ev.undoable ? { undo: () => undo(ev.id) } : {});
  } else if (!newerOnWay && seq > st.shown) {
    if (st.best) { st.shown = st.best.seq; putLocal(st.best.show); }
    else putLocal(st.base);
  }
  return change;
}
function putLocal(show) { store.library = putShows([show]).next; emit(); }

// Undo the latest change; with an event id (a toast's Undo), only that change: the server answers 409 when a newer
// change came since, and its message is shown.
export async function undo(eventId) {
  const change = await act(api.undo(eventId), { quiet: true });
  if (change) toast(change.event ? "Undone: " + change.event.label : "Nothing to undo");
  return change;
}

// Returns the settings, or null when they couldn't be read (the copy already here is kept, so the theme stays).
export async function loadSettings() {
  try { store.settings = (await api.settings()) || {}; } catch { return null; }
  emit();
  return store.settings;
}
// Save settings keys (PUT /api/settings); the store has them at once. Returns false when the save failed.
export async function saveSettings(patch) {
  store.settings = { ...store.settings, ...patch };
  emit();
  try { await api.putSettings(patch); return true; } catch (e) { toast("Couldn't save: " + e.message, { error: true }); return false; }
}
