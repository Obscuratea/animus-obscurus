// Themed dropdowns (1.x dropdown / popMenu): a pill button that opens a floating listbox.
// The menu opens below the button, or above when there's no room. Keys: ↑ ↓ move, Enter / Space pick, Esc closes
// (focus goes back to the button), Tab closes. It closes on a click outside, on resize, and on scroll outside the menu.
// The menu is drawn in its own layer on <body>, so a card's hover transform can't move it.
//
//   <${Dropdown} options=${[["az", "A–Z"], ...]} value=${v} label="Sort" onPick=${setV} class="on" notes=${["…"]} />
//   popMenu(anchorEl, options, value, onPick, notes)  opens the same menu from any button
//   openLayer(anchorEl, vnode, cls)                    a custom menu body (BigMenu uses it); only Esc is handled
//   closeMenu(refocus), menuOpen()
import { html, render, useRef, useState, useEffect, useLayoutEffect } from "/web/vendor/preact-htm.js";

let open = null;   // {anchor, host}

export const menuOpen = () => !!open;

export function closeMenu(refocus) {
  if (!open) return;
  const { anchor, host } = open;
  open = null;
  render(null, host);
  host.remove();
  anchor.setAttribute("aria-expanded", "false");
  if (refocus) anchor.focus();
}

function place(box, anchor) {
  const r = anchor.getBoundingClientRect();
  box.style.minWidth = `${r.width}px`;
  box.style.left = `${Math.max(8, Math.min(r.left, innerWidth - box.offsetWidth - 8))}px`;
  const up = r.bottom + box.offsetHeight + 14 > innerHeight && r.top > box.offsetHeight + 14;
  box.classList.toggle("up", up);
  box.style.top = `${up ? r.top - box.offsetHeight - 6 : r.bottom + 6}px`;
}

// The menu box: positions itself against the anchor once it's in the page.
export function Layer({ anchor, cls, role, children, onBox }) {
  const ref = useRef();
  useLayoutEffect(() => { place(ref.current, anchor); onBox?.(ref.current); }, []);
  return html`<div ref=${ref} class=${"menu " + (cls || "")} role=${role}>${children}</div>`;
}

export function openLayer(anchor, vnode) {
  const was = open?.anchor === anchor;
  closeMenu();
  if (was) return false;   // a second click on the same button closes it
  const host = document.createElement("div");
  host.className = "menuhost";
  document.body.append(host);
  open = { anchor, host };
  anchor.setAttribute("aria-expanded", "true");
  render(vnode, host);
  return true;
}

function ListMenu({ anchor, options, value, onPick, notes }) {
  const [at, setAt] = useState(Math.max(0, options.findIndex(([v]) => v === value)));
  const box = useRef(), atRef = useRef(at);
  atRef.current = at;
  const pick = v => { closeMenu(true); if (v !== value) onPick(v); };
  useEffect(() => { box.current?.children[at]?.scrollIntoView({ block: "nearest" }); }, [at]);
  useEffect(() => {
    const n = options.length;
    const key = ev => {
      if (!n) return;   // nothing to move to or pick
      if (ev.key === "ArrowDown") { setAt(i => (i + 1) % n); ev.preventDefault(); }
      else if (ev.key === "ArrowUp") { setAt(i => (i + n - 1) % n); ev.preventDefault(); }
      else if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick(options[atRef.current][0]); }
      else return;
      ev.stopImmediatePropagation();
    };
    document.addEventListener("keydown", key, true);
    return () => document.removeEventListener("keydown", key, true);
  }, []);
  return html`<${Layer} anchor=${anchor} role="listbox" onBox=${b => { box.current = b; }}>
    ${options.map(([v, text], i) => html`<div role="option" tabindex="-1" aria-selected=${v === value ? "true" : "false"}
        class=${i === at ? "active" : ""} onMouseEnter=${() => setAt(i)} onClick=${() => pick(v)}>
      ${text}${v === value && html`<i>✓</i>`}</div>`)}
    ${(notes || []).map(t => html`<div class="note">${t}</div>`)}
  <//>`;
}

export function popMenu(anchor, options, value, onPick, notes) {
  return openLayer(anchor, html`<${ListMenu} anchor=${anchor} options=${options} value=${value} onPick=${onPick} notes=${notes} />`);
}

export function Dropdown({ options, value, label, onPick, class: cls = "", notes }) {
  const shown = (options.find(([v]) => v === value) || [, ""])[1];
  return html`<button type="button" class=${"dd " + cls} aria-haspopup="listbox" aria-expanded="false" aria-label=${label}
      onClick=${ev => popMenu(ev.currentTarget, options, value, onPick, notes)}>
    <span>${shown}</span><span class="caret">▾</span>
  </button>`;
}

// Global closing rules, shared by every menu.
if (typeof document !== "undefined") {
  document.addEventListener("pointerdown", ev => {
    if (open && !open.host.contains(ev.target) && !open.anchor.contains(ev.target)) closeMenu();
  });
  document.addEventListener("keydown", ev => {
    if (!open) return;
    if (ev.key === "Escape") { closeMenu(true); ev.stopImmediatePropagation(); ev.preventDefault(); }
    else if (ev.key === "Tab") closeMenu();
  }, true);
  addEventListener("resize", () => closeMenu());
  addEventListener("scroll", ev => { if (open && !open.host.contains(ev.target)) closeMenu(); }, true);
}
