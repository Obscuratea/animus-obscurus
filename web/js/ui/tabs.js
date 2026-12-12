// A row of tabs with the 1.x "jelly" pill: it slides to the chosen tab, overshoots, then settles, squashing as it goes.
// Where the pill was is remembered per `id`, so a row that is drawn again still animates from there.
//
//   <${Tabs} id="vs" variant="seg" label="Section" value=${v} onChange=${setV}
//     items=${[{ key: "anime", label: "Anime" }, { key: "friends", label: "Friends", icon: "friends", kind: "gold" }]} />
// variant "seg" = the round view switch (role tab, aria-selected); "tabs" = the status tab bar (aria-pressed).
// kind "air" gives the pill the tertiary colour (Airing tab), "gold" the Friends gold. `class` on an item goes on its button.
import { html, useRef, useLayoutEffect, useEffect } from "/web/vendor/preact-htm.js";
import { Icon } from "./icon.js";

const slideAt = {};   // row id -> {x, y, w, h}
const calm = () => typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

function slide(box, id, still) {
  const th = box.querySelector(":scope > .thumb");
  const act = box.querySelector(":scope > [aria-selected=true], :scope > [aria-pressed=true]");
  const b = box.getBoundingClientRect();
  if (!th) return;
  if (!act || !b.width) { th.style.opacity = "0"; return; }
  const r = act.getBoundingClientRect(), to = { x: r.left - b.left, y: r.top - b.top, w: r.width, h: r.height }, from = slideAt[id];
  th.dataset.kind = act.dataset.kind || "";
  th.style.opacity = "1"; th.style.width = `${to.w}px`; th.style.height = `${to.h}px`; th.style.transform = `translate(${to.x}px, ${to.y}px)`;
  slideAt[id] = to;
  const moved = from && (Math.abs(from.x - to.x) > 1 || Math.abs(from.y - to.y) > 1);
  if (!moved || still || calm() || !th.animate) return;
  const key = p => ({ transform: `translate(${p.x}px, ${p.y}px)`, width: `${p.w}px`, height: `${p.h}px` });
  th.animate([key(from), key(to)], { duration: 600, easing: "cubic-bezier(.34, 1.75, .5, 1)" });
  th.animate([{ scale: "1 1" }, { scale: "1.14 .8", offset: .3 }, { scale: ".96 1.07", offset: .62 }, { scale: "1 1" }], { duration: 600, easing: "ease-out" });
}

export function Tabs({ items, value, onChange, id, variant = "tabs", label, class: cls = "" }) {
  const box = useRef();
  const seg = variant === "seg";
  useLayoutEffect(() => { if (box.current) slide(box.current, id); });
  useEffect(() => {
    const again = () => box.current && slide(box.current, id, true);
    addEventListener("resize", again);
    document.fonts?.ready.then(again);   // the web font can change tab widths after the first draw
    return () => removeEventListener("resize", again);
  }, [id]);
  return html`<div ref=${box} class=${(seg ? "seg " : "tabs ") + cls} role=${seg ? "tablist" : "group"} aria-label=${label}>
    <span class="thumb" aria-hidden="true"></span>
    ${items.map(it => {
      const on = it.key === value;
      return html`<button type="button" key=${it.key} class=${it.class || ""} data-kind=${it.kind || ""}
          role=${seg ? "tab" : null} aria-selected=${seg ? String(on) : null} aria-pressed=${seg ? null : String(on)}
          title=${it.title} onClick=${() => onChange(it.key)}>
        ${it.icon && html`<${Icon} name=${it.icon} />`}${it.label}${it.count != null && html` <small>${it.count}</small>`}
      </button>`;
    })}
  </div>`;
}
