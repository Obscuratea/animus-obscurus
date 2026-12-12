// Stats (1.x §7, §9): all time from the library, or one year's recap from the events (anime); manga is all time only.
import { html, useState, useEffect, useMemo } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { useStore } from "../store.js";
import { STATUS_LABELS } from "../model.js";
import { eventYears, recap, libraryTotals, topGenres, watchHours, MIN_PER_EP } from "../statsmath.js";

const MONTH_LETTERS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

function HBars({ rows }) {
  const mx = Math.max(1, ...rows.map(r => r[1]));
  return html`<div>${rows.map(([l, v]) => html`<div class="hbar" key=${l}><span class="l" title=${l}>${l}</span>
    <div class="t"><i style=${"width:" + Math.max(3, 100 * v / mx) + "%"}></i></div><span class="v">${v}</span></div>`)}</div>`;
}
function VBars({ vals, labels }) {
  const mx = Math.max(1, ...vals);
  return html`<div><div class="vbars">${vals.map((v, i) => html`<div key=${i}>${v ? html`<b>${v}</b>` : null}
      <i class=${v ? "" : "zero"} style=${v ? "height:" + Math.max(4, 190 * v / mx) + "px" : ""}></i></div>`)}</div>
    <div class="vlab">${labels.map((l, i) => html`<span key=${i}>${l}</span>`)}</div></div>`;
}
const Panel = ({ title, note, children }) => html`<div class="spanel"><h3>${title}</h3>${children}${note && html`<div class="note">${note}</div>`}</div>`;
const Big = ({ value, label }) => html`<div class="big"><b>${value}</b><span>${label}</span></div>`;

function AllTime({ type, shows, media }) {
  const t = useMemo(() => libraryTotals(shows, media, type), [shows, media, type]);
  const manga = type === "manga", noun = manga ? "manga" : "shows";
  if (!shows.length) return html`<div class="cmsg">Nothing to count yet. Add some ${manga ? "manga" : "shows"} first.</div>`;
  const labels = STATUS_LABELS[type];
  return html`<div>
    <div class="stats-top">
      ${manga ? html`<${Big} value=${t.tracked} label="Manga tracked" /><${Big} value=${t.eps.toLocaleString()} label="Chapters read" /><${Big} value=${t.finished} label="Finished" />`
        : html`<${Big} value=${t.tracked} label="Shows tracked" /><${Big} value=${t.eps.toLocaleString()} label="Episodes watched" />
          <${Big} value=${"~" + watchHours(t.eps) + " h"} label=${`Watch time (${MIN_PER_EP} min per episode)`} />`}
      <${Big} value=${t.avg == null ? "–" : t.avg.toFixed(1)} label=${`Average rating (${t.rated} rated)`} />
    </div>
    <div class="spanels">
      <${Panel} title="Where your list stands"><${HBars} rows=${t.statuses.map(([k, n]) => [labels[k], n])} /><//>
      <${Panel} title="Top genres">${t.genres.length ? html`<${HBars} rows=${t.genres} />` : html`<div class="note">Genres show up once your ${noun} are matched.</div>`}<//>
      <${Panel} title="How you rate" note=${`Number of ${noun} per rating, 1 to 10`}><${VBars} vals=${t.ratings} labels=${[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]} /><//>
    </div>
  </div>`;
}

function Recap({ year, events, shows, media }) {
  const r = useMemo(() => recap(events, year), [events, year]);
  const byId = useMemo(() => [...shows.filter(s => r.touched.includes(s.id))], [shows, r]);
  if (!r.count) return html`<div class="cmsg">Nothing logged for ${year} yet. This fills in as you watch.</div>`;
  const genres = topGenres(byId, media, { onlyKnown: true });
  return html`<div>
    <div class="stats-top"><${Big} value=${r.eps} label="Episodes watched" /><${Big} value=${"~" + watchHours(r.eps) + " h"} label=${`Watch time (${MIN_PER_EP} min per episode)`} />
      <${Big} value=${r.finished.length} label="Shows finished" /><${Big} value=${r.started} label="Shows started" /></div>
    <div class="spanels">
      <${Panel} title="Episodes by month" note="Counted from your watch log"><${VBars} vals=${r.perMonth} labels=${MONTH_LETTERS} /><//>
      <${Panel} title="Top genres" note="Among the shows you watched this year">${genres.length ? html`<${HBars} rows=${genres} />` : html`<div class="note">No genres yet.</div>`}<//>
      ${r.finished.length > 0 && html`<${Panel} title="Finished this year"><div class="shelfrow">${r.finished.slice(0, 16).map(f => html`<img key=${f.show_id ?? f.title}
        src=${f.media_id != null ? api.coverUrl(f.media_id) : ""} alt=${f.title} title=${f.title} loading="lazy" onError=${e => e.currentTarget.style.visibility = "hidden"} />`)}</div><//>`}
    </div>
  </div>`;
}

export default function StatsView({ type }) {
  const manga = type === "manga";
  const lib = useStore(s => s.library[type].shows);
  const media = useStore(s => s.media);
  const shows = useMemo(() => [...lib.values()], [lib]);
  const thisYear = new Date().getFullYear();
  const [mode, setMode] = useState("all");
  const [events, setEvents] = useState(null);   // null = loading
  const [error, setError] = useState("");
  // A new mount each time Stats opens, so the log is read again.
  useEffect(() => {
    if (manga) return;
    let on = true;
    api.events({ type }).then(e => on && setEvents(e)).catch(e => on && (setError(e.message), setEvents([])));
    return () => { on = false; };
  }, [type]);
  const years = useMemo(() => eventYears(events, thisYear), [events, thisYear]);
  return html`<section class="stats">
    <div class="dhead"><h2>${mode === "all" ? html`<span>Your</span> ${manga ? "manga " : ""}stats` : html`<span>${mode}</span> recap`}</h2></div>
    ${!manga && html`<div class="dbar">${["all", ...years].map(m => html`<button type="button" key=${m} class=${m === mode ? "on" : ""} aria-pressed=${String(m === mode)}
        onClick=${() => setMode(m)}>${m === "all" ? "All time" : m}</button>`)}</div>`}
    ${error && html`<div class="cmsg">${error}</div>`}
    ${mode === "all" || manga ? html`<${AllTime} type=${type} shows=${shows} media=${media} />`
      : events === null ? html`<div class="cmsg">Loading…</div>` : html`<${Recap} year=${mode} events=${events} shows=${shows} media=${media} />`}
  </section>`;
}
