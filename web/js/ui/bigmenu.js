// The big episode menu (1.x bigMenu): a "Go to episode (1 to N)" box with a live "Go to E<n>" button,
// an optional "Not started (E–)" row, and groups of 50 ("E1 to E50"). Only the group holding the current value starts open.
//
//   <${BigMenu} options=${[[0, "E–"], [1, "E1"], ...]} value=${n} label="Episode" onPick=${n => ...} />
//   <${Picker} ...same props... grouped />   a plain Dropdown-style list for short lists, the big menu for episodes or > 40 options
// Option values are numbers; 0 is "not started". The prefix ("E", "Ch", "S") comes from the first numbered label.
import { html, useRef, useState, useLayoutEffect } from "/web/vendor/preact-htm.js";
import { openLayer, closeMenu, popMenu, Layer } from "./dropdown.js";

const BIG_LIST = 40, GROUP = 50;

function Group({ lo, hi, prefix, value, startOpen, pick }) {
  const [shown, setShown] = useState(startOpen);
  const here = value >= lo && value <= hi;
  const ref = useRef();
  useLayoutEffect(() => { if (here) ref.current?.scrollIntoView({ block: "nearest" }); }, []);
  const nums = [];
  if (shown) for (let n = lo; n <= hi; n++) nums.push(n);
  return html`<div ref=${ref} class=${"ghead" + (here ? " here" : "")} aria-expanded=${shown ? "true" : "false"}
      onClick=${() => setShown(!shown)}>${prefix}${lo} to ${prefix}${hi}</div>
    <div class="ggrid" hidden=${!shown}>
      ${nums.map(n => html`<button type="button" class=${n === value ? "sel" : ""} onClick=${() => pick(n)}>${n}</button>`)}
    </div>`;
}

function Big({ anchor, options, value, onPick }) {
  const nums = options.filter(([v]) => v > 0), top = nums.length;
  const prefix = String(nums[0]?.[1] || "E1").replace(/\d+$/, "");
  const none = options.find(([v]) => v === 0);
  const [typed, setTyped] = useState("");
  const [hint, setHint] = useState("");
  const input = useRef();
  const pick = v => { closeMenu(true); if (v !== value) onPick(v); };
  const n = parseInt(typed, 10), ok = n >= 1 && n <= top;
  useLayoutEffect(() => { input.current?.focus({ preventScroll: true }); }, []);
  const groups = [], cur = Math.max(1, Math.ceil(value / GROUP));
  for (let g = 1; g <= Math.ceil(top / GROUP); g++)
    groups.push(html`<${Group} key=${g} lo=${(g - 1) * GROUP + 1} hi=${Math.min(g * GROUP, top)} prefix=${prefix} value=${value} startOpen=${g === cur} pick=${pick} />`);
  return html`<${Layer} anchor=${anchor} cls="big">
    <div class="jump">
      <input ref=${input} type="number" min="1" max=${top} value=${typed} aria-label="Go to episode number"
        placeholder=${hint || `Go to ${prefix === "E" ? "episode" : "number"} (1 to ${top})`}
        onInput=${ev => setTyped(ev.currentTarget.value)}
        onKeyDown=${ev => {
          if (ev.key !== "Enter") return;
          ev.preventDefault();
          if (ok) pick(n); else { setTyped(""); setHint(`Pick 1 to ${top}`); }
        }} />
      ${ok && html`<button type="button" class="gojump" onClick=${() => pick(n)}>Go to ${prefix}${n}</button>`}
    </div>
    ${none && html`<div class=${"opt" + (value === 0 ? " sel" : "")} onClick=${() => pick(0)}>${none[1] === "E–" ? "Not started (E–)" : none[1]}</div>`}
    ${groups}
  <//>`;
}

export function bigMenu(anchor, options, value, onPick) {
  return openLayer(anchor, html`<${Big} anchor=${anchor} options=${options} value=${value} onPick=${onPick} />`);
}

export function BigMenu({ options, value, label, onPick, class: cls = "blk" }) {
  const shown = (options.find(([v]) => v === value) || [, ""])[1];
  return html`<button type="button" class=${cls} aria-haspopup="listbox" aria-expanded="false" aria-label=${label}
    onClick=${ev => bigMenu(ev.currentTarget, options, value, onPick)}>${shown}</button>`;
}

// 1.x picker: grouped (episodes) or long lists get the big menu, short ones the plain list. Wrapped in a tooltip span.
export function Picker({ options, value, label, onPick, grouped, class: cls = "blk" }) {
  const shown = (options.find(([v]) => v === value) || [, ""])[1];
  return html`<span data-tip=${label}><button type="button" class=${cls} aria-haspopup="listbox" aria-expanded="false" aria-label=${label}
    onClick=${ev => grouped || options.length > BIG_LIST ? bigMenu(ev.currentTarget, options, value, onPick) : popMenu(ev.currentTarget, options, value, onPick)}>${shown}</button></span>`;
}
