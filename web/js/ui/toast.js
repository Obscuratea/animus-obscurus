// The status pill at the top centre (1.x flash). toast(text, {undo, error}).
// Normal messages last 1.8 s, errors 4.5 s (red). With an Undo button it stays 4.5 s so there is time to click,
// and it waits while the pointer is over it.
import { html, render } from "/web/vendor/preact-htm.js";

let box = null, timer = 0, current = null;

function draw() {
  if (!box) { box = document.createElement("div"); box.id = "toastHost"; document.body.append(box); }
  const t = current;
  render(t ? html`<div class=${"toast show" + (t.error ? " err" : "")} role=${t.error ? "alert" : "status"}
      onMouseEnter=${() => clearTimeout(timer)} onMouseLeave=${() => arm(1200)}>
    <span>${t.text}</span>
    ${t.undo && html`<button type="button" onClick=${() => { const fn = t.undo; hide(); fn(); }}>Undo</button>`}
  </div>` : null, box);
}
function arm(ms) { clearTimeout(timer); timer = setTimeout(hide, ms); }
function hide() { clearTimeout(timer); current = null; draw(); }

export function toast(text, { undo = null, error = false } = {}) {
  if (typeof document === "undefined") return;   // node tests
  current = { text: String(text), undo, error };
  draw();
  arm(error || undo ? 4500 : 1800);
}
toast.hide = hide;
