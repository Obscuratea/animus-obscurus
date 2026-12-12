// The opened card (1.x big card, laid out like the prototype's dialog): the show's lead (cover, the card's controls,
// synopsis) on the left; on the right its Seasons / Movies / OVAs / Specials / More, one row per AniList entry with
// its own progress, Counts and Move…. Flipped, it shows the back of the show and of every entry you put on the list.
//
//   <${OpenedView} id=${showId} type="anime" lang="en" env=${{site, msite, running}} onClose=${() => …} />
import { html, useState, useEffect, useRef } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { store, useShowView, act, progress } from "../store.js";
import { KIND_LABEL, mediaOf, released, entryTitle, seasonJumpSets } from "../model.js";
import { FMT_LABEL, untilText, shownTitle, leadEntry } from "../listmodel.js";
import { Cover, Front, Back, Matched, SaveBox, fixMatch, spinSwap } from "./card.js";
import { Icon } from "../ui/icon.js";
import { Tabs } from "../ui/tabs.js";
import { Dropdown } from "../ui/dropdown.js";
import { Modal, openModal } from "../ui/modal.js";

const SECTIONS = [["seasons", "Seasons"], ["movie", "Movies"], ["ova", "OVAs"], ["special", "Specials"], ["manga", "Manga"], ["more", "More on your list"]];
const sectionOf = (e, media) => {
  if (e.kind === "season" || e.kind === "movie" || e.kind === "ova" || e.kind === "manga") return e.kind === "season" ? "seasons" : e.kind;
  const f = mediaOf(media, e.media_id)?.format;
  return e.kind === "special" || f === "TV_SHORT" || f === "MUSIC" ? "special" : "more";
};
const plural = (n, w, ws = w + "s") => `${n} ${n === 1 ? w : ws}`;
const byPos = list => [...list].sort((a, b) => a.position - b.position);
const RATINGS = [["", "No rating"], ...Array.from({ length: 10 }, (_, i) => [String(i + 1), `${i + 1} / 10`])];

// "Move to…": pick another show of the same type (searchable), or its own card.
function MoveBox({ show, entry, close }) {
  const [q, setQ] = useState("");
  const L = store.library[show.type];
  const needle = q.trim().toLowerCase();
  const others = L.order.map(id => L.shows.get(id)).filter(s => s && s.id !== show.id && (!needle || s.title.toLowerCase().includes(needle)))
    .sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base", numeric: true })).slice(0, 60);
  return html`<${Modal} title=${`Move ${entryTitle(entry, store.media) || "this entry"}`} onClose=${() => close(null)} class="ask">
    <input type="search" class="askinput" placeholder="Find a show on your list…" value=${q} autofocus onInput=${e => setQ(e.currentTarget.value)} />
    <div class="mpick movepick">
      <button type="button" class="mres own" onClick=${() => close("new")}><span><b>To its own card</b><small>A new show with just this entry</small></span></button>
      ${others.map(s => html`<button type="button" class="mres" onClick=${() => close(s.id)}><span><b>${s.title}</b></span></button>`)}
    </div>
    <div class="askbtns"><button type="button" onClick=${() => close(null)}>Cancel</button></div>
  <//>`;
}
async function moveEntry(show, entry) {
  const to = await openModal(close => html`<${MoveBox} show=${show} entry=${entry} close=${close} />`);
  if (to != null) await act(api.moveEntry(entry.id, to));
}

// One AniList entry: its progress (a stepper, or Watched for a one-episode entry), Counts, Move….
function EntryRow({ show, e, label, type }) {
  const media = store.media, m = mediaOf(media, e.media_id), r = released(e, media);
  const total = m?.episodes ?? m?.chapters ?? r;
  const set = n => {
    n = Math.max(0, r != null ? Math.min(n, r) : n);
    if (n !== e.watched) progress(show.id, [{ entry_id: e.id, watched: n }]);
  };
  const unit = type === "manga" ? "Read" : "Watched";
  const facts = [e.kind !== "season" && (KIND_LABEL[e.kind] || FMT_LABEL[m?.format]), m?.year,
    m?.next && `E${m.next.episode} airs in ${untilText(m.next.at)}`, m && r == null && "not out yet", !m && "not matched on AniList",
    !e.on_list && "linked on AniList, not on your list"].filter(Boolean);
  return html`<div class=${"erow" + (e.counted ? "" : " optional")}>
    <div class="etitle"><b>${label || entryTitle(e, media) || show.title}</b><small>${facts.join(" · ")}</small></div>
    <div class="ectl">
      ${total === 1 && r === 1
        ? html`<label class="check"><input type="checkbox" checked=${e.watched > 0} onChange=${ev => set(ev.currentTarget.checked ? 1 : 0)} /> ${unit}</label>`
        : html`<span class="stepper small">
            <button type="button" aria-label="One less" disabled=${e.watched <= 0} onClick=${() => set(e.watched - 1)}>−</button>
            <span class="count">${e.watched} / ${r ?? total ?? "?"}</span>
            <button type="button" class="plus" aria-label="One more" disabled=${r != null && e.watched >= r} onClick=${() => set(e.watched + 1)}>+</button>
          </span>`}
      <label class="check" data-tip="Counts toward Finished and the progress bar"><input type="checkbox" checked=${e.counted}
        onChange=${ev => act(api.updateEntry(e.id, { counted: ev.currentTarget.checked }), { quiet: true })} /> Counts</label>
      <button type="button" class="btn-lite" onClick=${() => moveEntry(show, e)}>Move…</button>
    </div>
    ${(r ?? total) > 1 && html`<div class="ebar"><i style=${{ width: Math.min(100, e.watched / (r ?? total) * 100) + "%" }} /></div>`}
  </div>`;
}

// A season: its cover, "S2 · title", where you are in it, and Jump to / Back to this season; then one row per part.
function SeasonBlock({ show, v, parts, n, lang }) {
  const media = store.media, first = parts[0], m = mediaOf(media, first.media_id);
  const cur = v.pos && !v.pos.single ? v.pos.season : 0;
  const rel = parts.map(e => released(e, media));
  const watched = parts.reduce((s, e) => s + e.watched, 0);
  const allDone = parts.every((e, i) => rel[i] != null && e.watched >= rel[i]);
  const counted = parts.some(e => e.counted);
  const paused = { hold: "On hold", dropped: "Dropped" }[show.override];
  const state = !counted ? "Not counted" : allDone && watched ? "Watched" : n === cur
    ? (paused ? `${paused}${watched ? ` at E${watched}` : ""}` : watched ? `Watching · up to E${watched}` : "Up next")
    : watched ? `Up to E${watched}` : "Not yet";
  const eps = rel.some(x => x != null) ? rel.reduce((s, x) => s + (x ?? 0), 0) : null;
  const airing = parts.map(e => mediaOf(media, e.media_id)?.next).find(Boolean);
  const facts = [eps != null && plural(eps, "episode"), airing && `E${airing.episode} airs in ${untilText(airing.at)}`].filter(Boolean);
  const jump = () => { const sets = seasonJumpSets(show, media, n); if (sets.length) progress(show.id, sets); };
  return html`<div class=${"season" + (n === cur && counted ? " cur" : "")}>
    <div class="shead">
      ${m?.cover ? html`<img src=${api.imgUrl(m.cover)} alt="" loading="lazy" />` : html`<span class="ph">${n}</span>`}
      <div><div class="et">S${n} · ${entryTitle(first, media, lang) || show.title}</div>
        <div class=${"em" + (n === cur ? " on" : "")}>${[state, ...facts].join(" · ")}</div></div>
      ${n !== cur && html`<button type="button" class="btn-lite" data-tip=${`Set ${show.title} to season ${n}`} onClick=${jump}>
        ${n < cur ? "Back to this season" : "Jump to this season"}</button>`}
    </div>
    ${parts.map((e, i) => html`<${EntryRow} key=${e.id} show=${show} e=${e} type="anime" label=${parts.length > 1 ? `Part ${e.part || i + 1}` : "Episodes"} />`)}
  </div>`;
}

// The back of one entry you put on the list (not the lead): its match, your rating and notes for it, Fix match.
function EntryBack({ show, e, type }) {
  return html`<div class="body back">
    <div class="backhead"><span class="name">${entryTitle(e, store.media) || e.query || show.title}</span></div>
    <${Matched} entry=${e} type=${type} />
    <div class="backrow">
      <${Dropdown} options=${RATINGS} value=${e.rating ? String(e.rating) : ""} label="Your rating"
        onPick=${r => act(api.updateEntry(e.id, { rating: r ? +r : null }), { quiet: true })} />
    </div>
    <${SaveBox} multiline class="notes" value=${e.notes || ""} placeholder="Notes for this one…" aria-label="Notes"
      onSave=${n => act(api.updateEntry(e.id, { notes: n }), { quiet: true })} />
    <div class="backbtns"><button type="button" class="wide has-i" onClick=${() => fixMatch(show, e, type)}><${Icon} name="search" />Fix match</button></div>
  </div>`;
}

export default function OpenedView({ id, type, lang, env, onClose }) {
  const { show, v } = useShowView(id);
  const [tab, setTab] = useState("");
  const [back, setBack] = useState(false);
  const box = useRef();
  useEffect(() => { if (!show) onClose(); }, [!show]);
  if (!show) return null;
  const media = store.media, entries = byPos(show.entries);
  const groups = {};
  for (const e of entries) (groups[sectionOf(e, media)] ||= []).push(e);
  const seasons = [];
  for (const e of groups.seasons || []) {
    const last = seasons[seasons.length - 1];
    if (last?.n === e.season) last.parts.push(e); else seasons.push({ n: e.season, parts: [e] });
  }
  const sections = SECTIONS.filter(([k]) => groups[k]?.length)
    .map(([k, label]) => ({ key: k, label, count: k === "seasons" ? seasons.length : groups[k].length }));
  const cur = sections.some(s => s.key === tab) ? tab : sections[0]?.key || "";
  const others = entries.filter(e => e.on_list && e.kind !== "season" && e.kind !== "manga").length;
  const sub = [seasons.length && plural(seasons.length, "season"), others && `${plural(others, "other entry", "other entries")} on your list`]
    .filter(Boolean).join(" · ") || "Just this one on your list";
  const lead = leadEntry(show);
  const flip = () => spinSwap(box.current?.closest(".panel"), () => setBack(b => !b));
  return html`<${Modal} onClose=${onClose} class="opened">
    <div ref=${box} class=${"obox" + (back ? " backs" : "")}>
      ${!back && html`<div class="olead"><${Cover} show=${show} v=${v} type=${type} />
        <div class="body front"><${Front} show=${show} v=${v} type=${type} lang=${lang} env=${env} lead /></div></div>`}
      <div class="opane">
        <div class="bighead">
          <h2>${shownTitle(show, media, lang)}</h2>
          <button type="button" class="icon" data-tip=${back ? "Back to the show" : "Flip · notes, ratings and matches for each entry"}
            aria-label="Flip" onClick=${flip}><${Icon} name="flip" class="" /></button>
          <button type="button" class="icon" data-tip="Close · Esc" aria-label="Close" onClick=${onClose}><${Icon} name="close" class="" /></button>
        </div>
        <p class="bigsub">${sub}</p>
        ${back ? html`<div class="bigbody backs">
            <${Back} show=${show} type=${type} lang=${lang} />
            ${entries.filter(e => e.on_list && e !== lead).map(e => html`<${EntryBack} key=${e.id} show=${show} e=${e} type=${type} />`)}
          </div>`
        : html`${sections.length > 1 ? html`<${Tabs} id=${"open" + type} label="Parts of this show" value=${cur} onChange=${setTab}
              items=${sections.map(s => ({ key: s.key, label: s.label, count: s.count }))} />`
            : sections.length === 1 && html`<h3 class="bigsub">${sections[0].label}</h3>`}
          <div class="bigbody">
            ${cur === "seasons" ? seasons.map(s => html`<${SeasonBlock} key=${s.n} show=${show} v=${v} parts=${s.parts} n=${s.n} lang=${lang} />`)
              : (groups[cur] || []).map(e => html`<${EntryRow} key=${e.id} show=${show} e=${e} type=${type} />`)}
            ${cur && cur !== "seasons" && groups[cur].some(e => !e.counted) && html`<p class="hint">Dimmed entries are linked on AniList but don't count toward Finished until you tick Counts.</p>`}
            ${!sections.length && html`<div class="bigempty">AniList hasn't linked any seasons, movies or OVAs to this one yet.</div>`}
          </div>`}
      </div>
    </div>
  <//>`;
}
