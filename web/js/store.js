// The page's one store. Shows and media are replaced, never changed in place, so `===` tells what changed:
// a card that reads its show with useShow(id) redraws only when that show object is replaced.
//
//   store.settings                    GET /api/settings (kept in step by saveSettings)
//   store.library.anime / .manga      {shows: Map(id -> Show), order: [id] (server order), loaded: bool}
//   store.media                       Map(id -> Media), shared by both types
//   store.resolve                     the server's background matching state (Resolve)
//   store.status                      GET /api/status (version, migration, data_dir)
//   store.events                      the latest events seen in Change responses (newest last, at most 50)
//   store.loadError                   {anime, manga}: why the last load failed (app.js shows it with Try again)
import { useReducer, useEffect, useRef, Component } from "/web/vendor/preact-htm.js";
import * as api from "./api.js";
import { status as showStatus } from "./model.js";
import { toast } from "./ui/toast.js";

const lib = () => ({ shows: new Map(), order: [], loaded: false });
export const store = { settings: {}, library: { anime: lib(), manga: lib() }, media: new Map(), resolve: null, status: null, events: [], loadError: {} };

const subs = new Set();
export function subscribe(fn) { subs.add(fn); return () => subs.delete(fn); }
function emit() { for (const fn of [...subs]) fn(store); }

// Replace top-level store fields (e.g. set({resolve})) and tell subscribers.
export function set(patch) { Object.assign(store, patch); emit(); }

// Hook: the selector's value; the component redraws only when that value changes (===).
export function useStore(selector) {
  const [, force] = useReducer(n => n + 1, 0);
  const sel = useRef(selector);
  sel.current = selector;
  const value = selector(store);
  const last = useRef(value);
  last.current = value;
  useEffect(() => subscribe(() => { if (sel.current(store) !== last.current) force(); }), []);
  return value;
}

export function findShow(id) {
  return store.library.anime.shows.get(id) || store.library.manga.shows.get(id) || null;
}
// Hook for one card: redraws only when this show changes.
export const useShow = id => useStore(() => findShow(id));

// Wrap a component so its parent redrawing doesn't redraw it unless its props change (shallow ===).
// Use it for cards: <${PureCard} key=${id} id=${id} ... /> with the card reading its show via useShow(id).
export function pure(Fn) {
  return class Pure extends Component {
    shouldComponentUpdate(next) {
      const a = this.props, ka = Object.keys(a), kb = Object.keys(next);
      return ka.length !== kb.length || kb.some(k => a[k] !== next[k]);
    }
    render(p) { return Fn(p); }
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
    shows.set(s.id, old && (pending.has(s.id) || same(old, s)) ? old : s);   // a progress save on its way keeps the local copy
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
    if (ev && !quiet) toast(ev.label, ev.undoable ? { undo: () => undo() } : {});
    return change;
  } catch (e) {
    toast(e.message, { error: true });
    return null;
  }
}

// Progress edits show at once; the server's Change then replaces the show. A failed save puts the old show back.
const pending = new Map();   // show id -> progress saves still on their way
export async function progress(showId, sets) {
  const old = findShow(showId);
  if (!old || !sets?.length) return null;
  const want = new Map(sets.map(s => [s.entry_id, s.watched]));
  const local = { ...old, entries: old.entries.map(e => want.has(e.id) ? { ...e, watched: want.get(e.id) } : e) };
  local.status = showStatus(local, store.media);
  putLocal(local);
  pending.set(showId, (pending.get(showId) || 0) + 1);
  const call = api.progress(showId, sets);
  let change = null;
  try {
    change = await call;
  } catch (e) {
    toast(e.message, { error: true });
  }
  const left = pending.get(showId) - 1;
  left ? pending.set(showId, left) : pending.delete(showId);
  if (!change) { if (findShow(showId) === local) putLocal(old); return null; }
  applyChange(change, left ? new Set([showId]) : null);
  const ev = change.event;
  if (ev) toast(ev.label, ev.undoable ? { undo: () => undo() } : {});
  return change;
}
function putLocal(show) { store.library = putShows([show]).next; emit(); }

export async function undo() {
  const change = await act(api.undo(), { quiet: true });
  if (change) toast(change.event ? "Undone: " + change.event.label : "Nothing to undo");
  return change;
}

export async function loadSettings() {
  try { store.settings = (await api.settings()) || {}; } catch { store.settings = {}; }
  emit();
  return store.settings;
}
// Save settings keys (PUT /api/settings); the store has them at once. Returns false when the save failed.
export async function saveSettings(patch) {
  store.settings = { ...store.settings, ...patch };
  emit();
  try { await api.putSettings(patch); return true; } catch (e) { toast("Couldn't save: " + e.message, { error: true }); return false; }
}
