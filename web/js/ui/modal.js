// Modal window (1.x .modal / .panel): closes with Esc (only the top one, and only when no menu is open)
// or a click on the backdrop. It is drawn in its own layer on <body>, so it works from inside a card.
//
//   ${open && html`<${Modal} title="Check matches" onClose=${() => setOpen(false)} class="wide">…<//>`}
//   const result = await openModal(close => html`<${Modal} title="…" onClose=${() => close(null)}>…<//>`);
//   modalOpen()  true while any modal is up (shortcuts use it)
import { html, render, useRef, useEffect, useLayoutEffect } from "/web/vendor/preact-htm.js";
import { menuOpen } from "./dropdown.js";

const stack = [];   // close functions, top last
export const modalOpen = () => stack.length > 0;

if (typeof document !== "undefined") document.addEventListener("keydown", ev => {
  if (ev.key !== "Escape" || !stack.length || menuOpen()) return;
  ev.stopImmediatePropagation();
  ev.preventDefault();
  stack[stack.length - 1]();
}, true);

// Draws its children into a <div> on <body> (Preact here has no createPortal).
export function Portal({ children }) {
  const host = useRef(null);
  if (!host.current && typeof document !== "undefined") host.current = document.createElement("div");
  useLayoutEffect(() => {
    document.body.append(host.current);
    return () => { render(null, host.current); host.current.remove(); };
  }, []);
  useLayoutEffect(() => { render(children, host.current); });
  return null;
}

export function Modal({ title, onClose, class: cls = "", children }) {
  const panel = useRef(), close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const fn = () => close.current?.();
    stack.push(fn);
    const before = document.activeElement;
    const first = panel.current?.querySelector("[autofocus]") || panel.current?.querySelector("input, textarea, select, button");
    (first || panel.current)?.focus({ preventScroll: true });
    return () => {
      const i = stack.lastIndexOf(fn);
      if (i >= 0) stack.splice(i, 1);
      if (before && document.contains(before)) before.focus({ preventScroll: true });
    };
  }, []);
  return html`<${Portal}>
    <div class="modal" onMouseDown=${ev => { if (ev.target === ev.currentTarget) close.current?.(); }}>
      <div ref=${panel} class=${"panel " + cls} role="dialog" aria-modal="true" aria-label=${title} tabindex="-1">
        ${title && html`<h2>${title}</h2>`}
        ${children}
      </div>
    </div>
  <//>`;
}

// Open a modal from code and wait for it: build(close) returns the <Modal>; close(value) resolves the promise.
export function openModal(build) {
  return new Promise(resolve => {
    const host = document.createElement("div");
    document.body.append(host);
    let done = false;
    const close = value => {
      if (done) return;
      done = true;
      render(null, host);
      host.remove();
      resolve(value);
    };
    render(build(close), host);
  });
}
