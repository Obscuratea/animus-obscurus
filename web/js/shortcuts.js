// Keyboard shortcuts (1.x §13). Ignored while typing, while a menu, window or the gear panel is open, or with a modifier held.
//   /        focus the page's search box          A       Add (My anime / My manga)
//   1 – 6    My anime, Discover, Calendar, Stats, Manga, Friends
//   [ ]      previous / next status tab           ?       this help
//   Esc      close an opened card                 Ctrl+Z  undo the last change (not while typing)
// Views plug in what only they know with useShortcut("tabStep", d => …) and useShortcut("closeOpened", () => …);
// a handler returns false when it had nothing to do.
import { html, useEffect, useRef } from "/web/vendor/preact-htm.js";
import { menuOpen } from "./ui/dropdown.js";
import { modalOpen, Modal, openModal } from "./ui/modal.js";
import { undo } from "./store.js";

export const VIEW_KEYS = ["list", "discover", "calendar", "stats", "manga", "friends"];
export const SHORTCUTS = [["/", "Search"], ["A", "Add an anime or manga"], ["1 – 6", "My anime, Discover, Calendar, Stats, Manga, Friends"],
  ["[  ]", "Previous / next tab"], ["Esc", "Close an opened card"], ["Ctrl+Z", "Undo the last change"], ["?", "Show this help"]];

const handlers = {};   // name -> fn, set by the mounted views

export function useShortcut(name, fn) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    const call = (...a) => ref.current(...a);
    handlers[name] = call;
    return () => { if (handlers[name] === call) delete handlers[name]; };
  }, [name]);
}

export function showShortcuts() {
  return openModal(close => html`<${Modal} title="Keyboard shortcuts" onClose=${close}>
    <div class="md keys">${SHORTCUTS.map(([k, d]) => html`<p><b>${k}</b> ${d}</p>`)}</div>
    <button type="button" onClick=${close}>Close</button>
  <//>`);
}

const typing = t => !!t?.closest?.("input, textarea, select, [contenteditable]");

// app: {go(viewKey), canAdd(), openAdd()}
export function installShortcuts(app) {
  document.addEventListener("keydown", ev => {
    const k = ev.key, t = ev.target;
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey && (k === "z" || k === "Z")) {
      if (typing(t) || typing(document.activeElement) || modalOpen() || menuOpen()) return;
      ev.preventDefault();
      undo();
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey || ev.defaultPrevented) return;
    if (typing(t) || menuOpen() || modalOpen() || document.querySelector(".gearpanel")) return;
    if (k === "/") {
      const box = document.querySelector("main input[type=search]");
      if (box) { box.focus(); ev.preventDefault(); }
    } else if ((k === "a" || k === "A") && app.canAdd()) { ev.preventDefault(); app.openAdd(); }
    else if (k >= "1" && k <= "6") app.go(VIEW_KEYS[+k - 1]);
    else if ((k === "[" || k === "]") && handlers.tabStep) { if (handlers.tabStep(k === "]" ? 1 : -1) !== false) ev.preventDefault(); }
    else if (k === "?") showShortcuts();
    else if (k === "Escape" && handlers.closeOpened) handlers.closeOpened();
  });
}
