// Calendar (1.x §6): the episodes airing in one week, Monday first, from AniList's schedule.
import { html, useState, useEffect, useMemo } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { Icon } from "../ui/icon.js";
import { useLocal, useOnList, useLang, titleOf, MoreButton } from "./discover.js";

const weekStart = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const unix = d => Math.floor(d.getTime() / 1000);
const fmt = d => d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
const cache = {};   // unix start -> episodes

function Day({ d0, items, mine, open, onOpen, now, lang, onlyMine }) {
  const d1 = addDays(d0, 1);
  const day = items.filter(x => x.at * 1000 >= d0 && x.at * 1000 < d1).map(x => ({ ...x, mine: mine(x) })).filter(x => !onlyMine || x.mine)
    .sort((a, b) => (b.mine - a.mine) || a.at - b.at);
  const today = d0.toDateString() === new Date().toDateString();
  const limit = open ? day.length : Math.max(10, day.filter(x => x.mine).length);
  return html`<div class=${"cday" + (today ? " today" : "")}>
    <h4>${d0.toLocaleDateString(undefined, { weekday: "long" })}<small>${fmt(d0)}</small>${today && html`<span class="now">Today</span>`}</h4>
    ${day.slice(0, limit).map(x => html`<a key=${x.id + "-" + x.ep} class=${"cep" + (x.mine ? " mine" : "") + (x.at * 1000 < now ? " past" : "")}
        href=${"https://anilist.co/anime/" + x.id} target="_blank" rel="noopener">
      <img src=${x.cover} alt="" loading="lazy" />
      <div><b>${titleOf(x, lang)}</b><small>Ep ${x.ep}${x.eps ? ` of ${x.eps}` : ""} · ${new Date(x.at * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}</small></div>
    </a>`)}
    ${day.length > limit && html`<button type="button" class="cmore" onClick=${onOpen}>Show ${day.length - limit} more</button>`}
    ${!day.length && html`<div class="cmsg small">${onlyMine ? "None from your list" : "Nothing airing"}</div>`}
  </div>`;
}

export default function CalendarView() {
  const [start, setStart] = useState(() => weekStart(new Date()));
  const [onlyMine, setOnlyMine] = useLocal("cMine", false);
  const [open, setOpen] = useState(() => new Set());
  const lang = useLang(), list = useOnList("anime");
  const key = unix(start);
  const [data, setData] = useState({ key: 0, items: cache[key] || null, error: "" });
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (cache[key]) { setData({ key, items: cache[key], error: "" }); return; }
    let on = true;
    setData({ key, items: null, error: "" });
    api.calendar({ start: key, days: 7 })
      .then(r => { cache[key] = r.items; on && setData({ key, items: r.items, error: "" }); })
      .catch(() => on && setData({ key, items: null, error: "Couldn't reach AniList. Check your internet and try again." }));
    return () => { on = false; };
  }, [key, retry]);
  const items = data.key === key ? data.items : null;
  const thisWeek = key === unix(weekStart(new Date()));
  const rel = Math.round((start - weekStart(new Date())) / (7 * 864e5));
  const go = n => { setStart(addDays(start, 7 * n)); setOpen(new Set()); };
  const now = Date.now();
  return html`<section class="calendar">
    <div class="dhead">
      <button type="button" class="arrow has-i only" title="Earlier week" aria-label="Earlier week" onClick=${() => go(-1)}><${Icon} name="left" /></button>
      <h2><span>${thisWeek ? "This week" : rel === 1 ? "Next week" : rel === -1 ? "Last week" : "Week of"}</span> ${fmt(start)} – ${fmt(addDays(start, 6))}</h2>
      <button type="button" class="arrow has-i only" title="Later week" aria-label="Later week" onClick=${() => go(1)}><${Icon} name="right" /></button>
      <span class="when">${thisWeek ? "Current week" : rel > 0 ? "Coming up" : "Past week"}</span>
      ${!thisWeek && html`<button type="button" class="btn-lite has-i" onClick=${() => { setStart(weekStart(new Date())); setOpen(new Set()); }}><${Icon} name="today" />Jump to this week</button>`}
    </div>
    <div class="dbar">
      <button type="button" class=${onlyMine ? "on" : ""} aria-pressed=${String(onlyMine)} onClick=${() => setOnlyMine(!onlyMine)}>Only my list</button>
      <span class="grow"></span><span class="sub">Times are in your time zone</span>
    </div>
    ${!items ? html`<div class="cmsg">${data.error || "Loading this week's schedule…"}</div>
        ${data.error && html`<${MoreButton} icon="refresh" onClick=${() => setRetry(retry + 1)}>Try again<//>`}`
      : html`<div class="cweek">${Array.from({ length: 7 }, (_, i) => html`<${Day} key=${key + "-" + i} d0=${addDays(start, i)} items=${items} mine=${list.have}
          open=${open.has(i)} onOpen=${() => setOpen(new Set(open).add(i))} now=${now} lang=${lang} onlyMine=${onlyMine} />`)}</div>`}
  </section>`;
}
