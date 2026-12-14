// One list card (My anime / My manga): the prototype's front plus every 1.x card feature, and its back (flip).
// The card reads its show with useShowView(id), and PureCard only redraws when its own show or media change.
// The opened card (opened.js) reuses Cover, Front and Back, and the actions below.
//
//   <${PureCard} key=${id} id=${id} type="anime" lang="en" site=${settings.search} msite=${settings.msearch} running=${resolve.running} onOpen=${id => …} />
// The card redraws on its own show; settings and resolver state come in as props so a change there redraws every card.
import { html, useRef, useState, useEffect, useLayoutEffect } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { store, useShowView, pure, act, progress, saveSettings, applyChange } from "../store.js";
import { STATUS_LABELS, KIND_LABEL, posText, status as statusOf, stepSets, setPosSets, seasonJumpSets, mediaOf, entryTitle, released } from "../model.js";
import { saver, UNC_RE, FMT_LABEL, M_STATE, leadMedia, leadEntry, shownTitle, mangaKind, premiereText, untilText, airText, hasNew, epOptions } from "../listmodel.js";
import { watchUrl, toTemplate, siteSearch } from "../links.js";
import { Icon } from "../ui/icon.js";
import { Dropdown } from "../ui/dropdown.js";
import { bigMenu, Picker } from "../ui/bigmenu.js";
import { ask } from "../ui/prompt.js";
import { confirmAsk } from "../ui/confirm.js";
import { toast } from "../ui/toast.js";
import { Modal, openModal } from "../ui/modal.js";

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const isLink = t => /^https?:\/\/[^/\s]+/i.test(t);
const RATINGS = [["", "No rating"], ...Array.from({ length: 10 }, (_, i) => [String(i + 1), `${i + 1} / 10`])];

// ---- actions shared by the card, the opened card and Check matches

// Ask for a watch (or chapter) link and save it as a template on the entry the ▶ button uses. Returns the template or null.
export async function askLink(show, next, type) {
  const e = next.linkEntry, manga = type === "manga", movie = next.entry.kind === "movie";
  const what = manga ? `chapter ${next.ep} of ${show.title}` : movie ? show.title : `${show.title}, ${next.season ? `season ${next.season}, ` : ""}episode ${next.ep}`;
  const v = await ask({ title: manga ? "Chapter link" : "Watch link", value: e.link,
    label: `Paste the link to ${what} on your ${manga ? "manga" : "streaming"} site.\n(Open that ${manga ? "chapter" : "episode"} there and copy the address.)` });
  if (v === null) return null;
  let t = v.trim();
  if (t && !isLink(t)) { toast("That doesn't look like a web link", { error: true }); return null; }
  if (t && !movie && !t.includes("{ep}") && !/miruro/i.test(t)) {
    let tpl = toTemplate(t, next.ep);
    if (!tpl) {
      const n = await ask({ title: manga ? "Which chapter?" : "Which episode?", value: String(next.ep),
        label: `Which ${manga ? "chapter" : "episode"} number is that link for?\n(So the number can be swapped for other ${manga ? "chapters" : "episodes"}.)` });
      tpl = n && /^\d+$/.test(n.trim()) ? toTemplate(t, +n) : null;
    }
    if (tpl) t = tpl;
    else toast(`No ${manga ? "chapter" : "episode"} number in that link, so it will open that page as-is`);
  }
  await act(api.updateEntry(e.id, { link: t }));
  return t;
}

// The streaming (or manga) site the titles search on: 1.x askSite / askMangaSite.
export async function askSite(type) {
  const key = type === "manga" ? "msearch" : "search";
  const v = await ask({ title: type === "manga" ? "Manga site" : "Streaming site", value: store.settings[key] || "",
    label: `Open your ${type === "manga" ? "manga" : "streaming"} site, search for "naruto", and paste the address of the results page.`,
    hint: "Leave it empty to turn title search links off." });
  if (v === null) return;
  let t = v.trim();
  if (t && !isLink(t)) return toast("That doesn't look like a web link", { error: true });
  if (t && !t.includes("{q}")) {
    const i = t.search(/naruto/i);
    if (i >= 0) t = t.slice(0, i) + "{q}" + t.slice(i + 6);
    else toast('"naruto" isn\'t in that address, so titles will open the site\'s search page as-is');
  }
  if (await saveSettings({ [key]: t })) toast(type === "manga" ? "Manga site saved" : "Streaming site saved");
}

export async function renameShow(show) {
  const v = await ask({ title: "Rename", value: show.title, okText: "Rename" });
  const name = (v || "").trim();
  if (name && name !== show.title) await act(api.updateShow(show.id, { title: name }));
}

export async function removeShow(show) {
  if (await confirmAsk(`Remove “${show.title}” from your list?`, { okText: "Remove", danger: true })) await act(api.removeShow(show.id));
}

// "Which one is it?": AniList results for a title; resolves to a media id or null.
function pickFrom(type, q, found) {
  return openModal(close => html`<${Modal} title="Which one is it?" onClose=${() => close(null)} class="ask">
    <p>AniList results for “${q}”.</p>
    <div class="mpick">${found.map(r => html`<button type="button" class="mres" onClick=${() => close(r.id)}>
      ${r.cover ? html`<img src=${r.cover} alt="" loading="lazy" />` : html`<span class="ph">${(r.title || "?")[0]}</span>`}
      <span><b>${r.title}</b><small>${[type === "manga" ? mangaKind(r) : FMT_LABEL[r.format] || r.format, r.year].filter(Boolean).join(" · ")}</small></span>
    </button>`)}</div>
    <div class="askbtns"><button type="button" onClick=${() => close(null)}>Cancel</button></div>
  <//>`);
}

// Fix match (1.x changeCover / mFixMatch): an image URL sets the cover, a title searches AniList, empty = automatic.
export async function fixMatch(show, entry, type) {
  const v = await ask({ title: "Fix match", value: show.cover_url || entry?.match?.search || "", okText: "Go",
    label: `Wrong ${type === "manga" ? "manga" : "show"}? Type its title to search AniList. The cover, ${type === "manga" ? "chapters" : "seasons"} and details follow the match.`,
    hint: "Or paste an image URL to use it as the cover. Leave it empty to pick automatically." });
  if (v === null) return;
  const t = v.trim();
  if (isLink(t)) return act(api.updateShow(show.id, { cover_url: t }));
  if (!entry) return;
  if (!t) {
    if (show.cover_url) await act(api.updateShow(show.id, { cover_url: null }), { quiet: true });
    return act(api.matchEntry(entry.id, { auto: true }));
  }
  let found = [];
  try { found = await api.find({ kind: type, q: t }); }
  catch { return toast("Couldn't reach AniList. Check your internet and try again.", { error: true }); }
  if (!found.length) return toast(`No match: AniList found nothing for “${t}”`, { error: true });
  const id = found.length === 1 ? found[0].id : await pickFrom(type, t, found);
  if (id != null) await act(api.matchEntry(entry.id, { media_id: id }));
}

// ---- small parts

// The flip: swing edge-on, swap sides, swing back (1.x spinSwap). Wider cards turn a little slower and deeper.
export function spinSwap(el, swap) {
  if (!el?.animate || calm()) return swap();
  const w = el.offsetWidth, p = Math.max(900, w * 1.8), ms = w > 900 ? 230 : w > 600 ? 200 : 170;
  const spin = (a, b, easing, fill) => el.animate([{ transform: `perspective(${p}px) rotateY(${a}deg)` },
    { transform: `perspective(${p}px) rotateY(${b}deg)` }], { duration: ms, easing, fill, composite: "add" });
  const out = spin(0, 90, "ease-in", "forwards");
  out.onfinish = () => { swap(); spin(-90, 0, "ease-out", "none"); out.cancel(); };
}

// A text box that saves itself 600 ms after typing stops, on leaving it (trimmed), when it closes (Esc on the opened card,
// flipping back) and when the page goes away. It keeps what you type when the show is redrawn, and only takes a new
// value from outside (undo, another tab) while you aren't typing in it.
export function SaveBox({ multiline, value, onSave, ...rest }) {
  const ref = useRef(), save = useRef(onSave);
  save.current = onSave;
  const s = useRef(null);
  if (!s.current) s.current = saver(v => save.current(v), value);
  useLayoutEffect(() => { ref.current.value = value; }, []);
  useEffect(() => {
    s.current.set(value);
    if (document.activeElement !== ref.current && !s.current.pending && ref.current.value !== value) ref.current.value = value;
  }, [value]);
  useEffect(() => {
    const flush = () => s.current.flush();
    addEventListener("pagehide", flush);
    return () => { removeEventListener("pagehide", flush); flush(); };
  }, []);
  const onInput = () => s.current.input(ref.current.value);
  const onChange = () => { const v = ref.current.value.trim(); ref.current.value = v; s.current.input(v); s.current.flush(); };
  return multiline ? html`<textarea ref=${ref} ...${rest} onInput=${onInput} onChange=${onChange} />`
    : html`<input ref=${ref} ...${rest} onInput=${onInput} onChange=${onChange} />`;
}

export function coverSrc(show, v, media) {
  if (show.cover_url) return api.imgUrl(show.cover_url);
  const at = v.cur || v.pos?.single || v.next?.entry;
  const m = (at && mediaOf(media, at.media_id)) || leadMedia(show, media);
  return m?.cover ? api.imgUrl(m.cover) : show.root ? api.coverUrl(show.root) : "";
}

// The cover with the 1.x badges: uncensored, age rating, your rating, and the pin / thumbs-up corner buttons.
export function Cover({ show, v, type }) {
  const media = store.media, m = leadMedia(show, media), src = coverSrc(show, v, media);
  const unc = m?.uncensored || UNC_RE.test(show.notes || "");
  const adult = m?.rating === "Rx" || m?.rating === "R+";
  const toggle = (k, on) => act(api.updateShow(show.id, { [k]: !on }), { quiet: true });
  return html`<div class="cover">
    <div class="ph" aria-hidden="true">${(show.title[0] || "?").toUpperCase()}</div>
    ${src && html`<img src=${src} alt="" loading="lazy" onError=${e => e.currentTarget.remove()} />`}
    ${(unc || m?.rating || show.rating) && html`<div class="chips">
      ${unc && html`<span class="chip unc" title="Marked uncensored">Uncensored</span>`}
      ${m?.rating && html`<span class=${"chip" + (adult ? " adult" : "")} title=${m.ratingText || ""}>${m.rating}</span>`}
      ${show.rating && html`<span class="chip rate" title="Your rating">${show.rating}/10</span>`}
    </div>`}
    <div class="corner">
      <button type="button" class=${show.pinned ? "on" : ""} data-tip=${show.pinned ? "Unpin" : "Pin to the top"} aria-label=${show.pinned ? "Unpin" : "Pin to the top"}
        aria-pressed=${String(!!show.pinned)} onClick=${() => toggle("pinned", show.pinned)}><${Icon} name="pin" class="" /></button>
      ${type === "anime" && html`<button type="button" class=${show.rec ? "on" : ""} aria-pressed=${String(!!show.rec)}
        data-tip=${show.rec ? "Remove from recommendations" : "Recommend to friends"} aria-label=${show.rec ? "Remove from recommendations" : "Recommend to friends"}
        onClick=${() => toggle("rec", show.rec)}><${Icon} name="thumb" class="" /></button>`}
    </div>
  </div>`;
}

const inText = at => { const u = untilText(at); return u === "now" ? "out now" : "in " + u; };
// The prototype's badge next to the position: how far behind, or what's left. When the next episode is airing,
// its time is on the air line below (anime), so the badge doesn't repeat it.
function Badge({ v, type }) {
  const air = type === "anime" && v.airing && v.status !== "upcoming";
  if (v.behind > 0 && v.behind <= 13) return html`<span class="badge warm">${v.behind} behind</span>`;
  if (v.behind > 13) return html`<span class="badge">${v.behind} to go</span>`;
  if (v.airing && v.behind === 0) return html`<span class="badge">Caught up</span>`;
  if (v.airing && !air && v.status !== "upcoming") return html`<span class="badge">Airing · E${v.airing.next.episode} ${inText(v.airing.next.at)}</span>`;
  if ((v.status === "caught" || v.status === "finished") && v.upcoming) return html`<span class="badge">${entryTitle(v.upcoming, store.media) || "More"} announced</span>`;
  if (v.cur && v.pos?.total != null && v.status === "watching") return html`<span class="badge">${v.pos.total - v.pos.ep} left</span>`;
  return null;
}

// One segment per counted season entry, sized by its length, filled by what you've watched.
function Bar({ show }) {
  const media = store.media;
  const segs = show.entries.filter(e => e.counted && e.kind === "season").sort((a, b) => a.position - b.position);
  if (!segs.length) return null;
  return html`<div class="segbar" aria-hidden="true">${segs.map(e => {
    const m = mediaOf(media, e.media_id), r = released(e, media), total = m?.episodes ?? r;
    const pct = total ? Math.min(100, e.watched / total * 100) : 0;
    return html`<span class=${"pseg" + (r == null ? " soon" : "")} style=${{ flexGrow: total || Math.max(e.watched, 6) }}
      title=${`S${e.season}${e.part > 1 ? " part " + e.part : ""}: ${e.watched} / ${total ?? "?"}`}><i style=${{ width: pct + "%" }} /></span>`;
  })}</div>`;
}

function MetaLines({ show, v, type, env }) {
  const media = store.media, m = leadMedia(show, media), out = [];
  if (type === "manga") {
    if (m) {
      out.push([mangaKind(m), m.year, M_STATE[m.status]].filter(Boolean).join(" · "));
      if (m.genres?.length) out.push(m.genres.slice(0, 3).join(" · "));
      const len = [m.chapters && `${m.chapters} chapter${m.chapters === 1 ? "" : "s"}`, m.volumes && `${m.volumes} volume${m.volumes === 1 ? "" : "s"}`].filter(Boolean).join(" · ");
      if (len) out.push(len);
      if (m.al_score) out.push(["AL ★ " + (m.al_score / 10).toFixed(1), "", "AniList average score"]);
    }
  } else if (m) {
    const top = [m.year, ...(m.tags || []).slice(0, 3)].filter(Boolean).join(" · ");
    if (top) out.push(top);
    if (!m.mal_score && m.al_score) out.push([`AL ★ ${(m.al_score / 10).toFixed(1)}`, "", "AniList average score (MyAnimeList's replaces it when available)"]);
    const mal = [m.mal_score && `MAL ★ ${m.mal_score.toFixed(2)}`, m.mal_rank && `Rank #${m.mal_rank.toLocaleString()}`, m.mal_pop && `Popularity #${m.mal_pop.toLocaleString()}`].filter(Boolean);
    if (mal.length) out.push([mal.join(" · "), "", "From MyAnimeList: score, overall rank, popularity rank"]);
    if (v.status === "upcoming") out.push([premiereText(m), "air"]);
    else if (v.airing) out.push([airText(show, v, media), "air"]);
  }
  if (!m) out.push(env.running ? "Looking it up…" : "Not found on AniList. Flip the card and use Fix match");
  if (show.with) out.push(`With ${show.with}`);
  if (show.notes) out.push([show.notes, UNC_RE.test(show.notes) ? "unc" : "notes"]);
  return out.map(x => Array.isArray(x) ? html`<div class=${"meta " + x[1]} title=${x[2] || null}>${x[0]}</div>` : html`<div class="meta">${x}</div>`);
}

// ▶: opens the next episode (or chapter) on your site; asks for a link when there's none; Shift+click changes it.
export function PlayLink({ show, v, type, env, class: cls = "play", children }) {
  const nx = v.next, manga = type === "manga";
  if (!nx) return html`<a class=${cls} aria-disabled="true" data-tip=${manga ? "No more chapters" : "No more episodes"}>${children || "▶"}</a>`;
  const link = nx.linkEntry?.link || "";
  const url = link ? watchUrl(link, nx.ep) : manga ? siteSearch(env.msite, show.title) : "";
  const label = manga ? `chapter ${nx.ep}` : nx.entry.kind === "movie" ? "the movie" : `${nx.season ? `S${nx.season} ` : ""}E${nx.ep}`;
  const tip = url ? `${manga ? "Read" : "Watch"} ${label} · Shift+click to change link` : manga ? "Set your manga site or paste a chapter link" : `Paste a link to watch ${label}`;
  const click = async ev => {
    if (!ev.shiftKey && url) return;
    ev.preventDefault();
    const shift = ev.shiftKey, t = await askLink(show, nx, type);
    if (t && !shift) window.open(watchUrl(t, nx.ep), "_blank", "noopener");
  };
  return html`<a class=${cls} href=${url || "#"} target="_blank" rel="noopener" data-tip=${tip} aria-label=${tip} onClick=${click}>${children || "▶"}</a>`;
}

function seasonTitle(show, v, media, lang) {
  const p = v.pos;
  if (!p || p.single || p.seasons < 2) return null;
  const first = show.entries.filter(e => e.kind === "season" && e.season === p.season).sort((a, b) => a.position - b.position)[0];
  const rootSeason = show.entries.find(e => e.media_id === show.root)?.season;
  return first && first.season !== rootSeason ? entryTitle(first, media, lang) || null : null;
}

// The title link: your site's search for the saved name (Ctrl+click renames; no site set asks for one).
// Manga: the next chapter's link, else the manga site's search, else the AniList page.
function TitleLink({ show, v, type, lang, env }) {
  const media = store.media, st = seasonTitle(show, v, media, lang), name = shownTitle(show, media, lang);
  let href, tip;
  if (type === "manga") {
    const link = v.next?.linkEntry?.link, site = env.msite;
    href = link ? watchUrl(link, v.next.ep) : site ? siteSearch(site, show.title) : leadMedia(show, media)?.url || "";
    tip = link ? "Open on your site" : site ? "Search on your site" : "Set your manga site";
  } else {
    const site = env.site;
    href = site ? siteSearch(site, show.title) : "";
    tip = site ? "Search on your site" : "Set your streaming site";
  }
  tip = (st ? `On your list as “${show.title}” · ` : "") + tip + " · Ctrl+click to rename";
  const click = ev => {
    if (ev.ctrlKey || ev.metaKey) { ev.preventDefault(); renameShow(show); }
    else if (!href) { ev.preventDefault(); askSite(type); }
  };
  return html`<a class="name" href=${href || "#"} target="_blank" rel="noopener" data-tip=${tip} onClick=${click}>${st || name}</a>
    ${st && html`<div class="sub">${name}</div>`}`;
}

// −  [E5]  +   (anime; the middle opens the big episode menu)   or   −  [12]  +   (manga; type a chapter, Enter saves)
function Stepper({ show, v, type }) {
  const media = store.media, p = v.pos;
  const down = show.entries.some(e => e.counted && e.watched > 0);
  const step = d => { const sets = stepSets(show, media, d); if (sets.length) progress(show.id, sets); };
  const setTo = n => { const sets = setPosSets(show, media, n, "season"); if (sets.length) progress(show.id, sets); };
  const manga = type === "manga", what = manga ? "chapter" : "episode";
  const plusTip = v.next ? `Mark ${manga ? "chapter " + v.next.ep + " read" : (v.next.season ? `S${v.next.season} ` : "") + "E" + v.next.ep + " watched"}`
    : manga ? "That's the last chapter" : "Nothing newer to mark";
  return html`<span class="stepper">
    <button type="button" aria-label=${`One ${what} back`} data-tip=${`One ${what} back`} disabled=${!down} onClick=${() => step(-1)}>−</button>
    ${manga
      ? html`<input class="chin" type="number" min="0" max=${p.total || 9999} value=${p.ep || ""} placeholder="Ch" aria-label="Chapter you are on"
          data-tip=${p.total ? `Chapter (of ${p.total})` : "Chapter"} onKeyDown=${ev => { if (ev.key === "Enter") ev.currentTarget.blur(); }}
          onChange=${ev => setTo(parseInt(ev.currentTarget.value, 10) || 0)} />`
      : html`<button type="button" class="ep" aria-haspopup="listbox" aria-expanded="false" aria-label="Choose episode" data-tip="Choose episode"
          onClick=${ev => bigMenu(ev.currentTarget, epOptions(p.ep, p.total), p.ep, setTo)}>${p.ep ? "E" + p.ep : "E–"}</button>`}
    <button type="button" class="plus" aria-label=${`Mark the next ${what} ${manga ? "read" : "watched"}`} data-tip=${plusTip}
      disabled=${!v.next} onClick=${() => step(1)}>+</button>
  </span>`;
}

// ✓: mark the next episode watched (1.x); with nothing newer, say so.
function checkNext(show, v) {
  const sets = v.next ? stepSets(show, store.media, 1) : [];
  if (sets.length) progress(show.id, sets);
  else toast("You're all caught up");
}

export function StatusPick({ show, type }) {
  const labels = STATUS_LABELS[type], auto = statusOf({ ...show, override: null }, store.media);
  const opts = [["", `Automatic · ${labels[auto]}`], ["hold", "On hold"], ["dropped", "Dropped"], ["finished", "Finished"]];
  return html`<${Dropdown} options=${opts} value=${show.override || ""} label="Status" class="status-dd"
    onPick=${o => act(api.updateShow(show.id, { override: o || null }))} />`;
}

// The front: status, title, position, bar, details, and the controls. `onFlip` null hides the flip button (opened card);
// `lead` shows the synopsis always and leaves out the "2 Movies · OVA" chip.
export function Front({ show, v, type, lang, env, onFlip, onOpen, lead }) {
  const media = store.media, p = v.pos, labels = STATUS_LABELS[type];
  const extras = Object.entries(v.extras);
  const m = leadMedia(show, media);
  const movie = p?.single?.kind === "movie";
  const seasons = p && !p.single ? Array.from({ length: Math.max(p.seasons, p.season) }, (_, i) => [i + 1, `S${i + 1}`]) : null;
  const dev = globalThis.__animusDev;
  return html`<div class="info">
      <div class="top">
        <span class=${"stchip st-" + v.status}>${labels[v.status]}</span>
        ${dev && html`<span class="draws">drawn ${dev.draws[show.id] || 0}×</span>`}
      </div>
      <${TitleLink} show=${show} v=${v} type=${type} lang=${lang} env=${env} />
      <div class="prog"><span class="pos">${posText(v, "season", type)}</span><${Badge} v=${v} type=${type} /></div>
      <${Bar} show=${show} />
      <${MetaLines} show=${show} v=${v} type=${type} env=${env} />
      ${!lead && extras.length > 0 && html`<button type="button" class="extras" data-tip="Open the show: every season, movie and OVA" onClick=${() => onOpen?.(show.id)}>
        <${Icon} name="grid" class="" />${extras.map(([k, n]) => (n > 1 ? n + " " : "") + KIND_LABEL[k] + (n > 1 ? "s" : "")).join(" · ")}</button>`}
      ${m?.desc && html`<div class=${"synopsis" + (lead ? " always" : "")}>${m.desc}</div>`}
    </div>
    <div class="acts">
      <div class="ctrl">
        ${movie ? html`<span class="blk movieblk">MOVIE</span>`
        : p && html`${seasons && type === "anime" && html`<${Picker} options=${seasons} value=${p.season} label="Choose season"
              onPick=${n => { const sets = seasonJumpSets(show, media, n); if (sets.length) progress(show.id, sets); }} />`}
            <${Stepper} show=${show} v=${v} type=${type} />`}
        <${PlayLink} show=${show} v=${v} type=${type} env=${env} />
        ${type === "anime" && html`<button type="button" class="icon" aria-label="Mark the next one watched"
          data-tip=${movie ? "Mark the movie watched" : v.next ? `Mark ${v.next.season ? `S${v.next.season} ` : ""}E${v.next.ep} watched` : "Nothing newer to mark"}
          onClick=${() => checkNext(show, v)}><${Icon} name="check" class="" /></button>`}
        ${onFlip && html`<button type="button" class="icon flipbtn" aria-label="Flip card" data-tip="Flip card · notes and remove" onClick=${onFlip}>
          <${Icon} name="flip" class="" /></button>`}
      </div>
      <${StatusPick} show=${show} type=${type} />
    </div>`;
}

// "Matched to <AniList> · Format · Year" for one entry.
export function Matched({ entry, type }) {
  const m = entry && mediaOf(store.media, entry.media_id);
  if (!m) return html`<div class="matched">Not found on AniList yet</div>`;
  const bits = [type === "manga" ? mangaKind(m) : FMT_LABEL[m.format], m.year].filter(Boolean).map(x => ` · ${x}`).join("");
  return html`<div class="matched">Matched to <a href=${m.url} target="_blank" rel="noopener">${entryTitle(entry, store.media) || m.id}</a>${bits}</div>`;
}

// The back of a card (1.x backFace / mBack): match, synopsis, your rating, watching with, notes, Fix match, Remove.
export function Back({ show, type, lang, onDone }) {
  const media = store.media, entry = leadEntry(show), m = leadMedia(show, media);
  useEffect(() => {   // details not fetched yet: ask once, so the synopsis shows
    if (type === "anime" && m && !m.desc && m.id) api.media(m.id, { info: true })
      .then(x => x?.desc && applyChange({ shows: [], removed: [], media: { [x.id]: x } })).catch(() => {});
  }, [m?.id]);
  return html`<div class="body back">
    <div class="backhead"><span class="name">${shownTitle(show, media, lang)}</span>
      ${onDone && html`<button type="button" class="icon" aria-label="Done" data-tip="Done" onClick=${onDone}><${Icon} name="flip" class="" /></button>`}</div>
    <${Matched} entry=${entry} type=${type} />
    ${m?.desc && html`<div class="synopsis">${m.desc}</div>`}
    <div class="backrow">
      <${Dropdown} options=${RATINGS} value=${show.rating ? String(show.rating) : ""} label="Your rating"
        onPick=${r => act(api.updateShow(show.id, { rating: r ? +r : null }), { quiet: true })} />
      ${type === "anime" && html`<${SaveBox} value=${show.with || ""} placeholder="Watching with…" maxLength="80" aria-label="Watching with"
        onSave=${w => act(api.updateShow(show.id, { with: w }), { quiet: true })} />`}
    </div>
    <${SaveBox} multiline class="notes" value=${show.notes || ""} placeholder="Notes…" aria-label="Notes"
      onSave=${n => act(api.updateShow(show.id, { notes: n }), { quiet: true })} />
    <div class="backbtns">
      <button type="button" class="wide has-i" data-tip=${type === "manga" ? "Wrong manga? Search for the right one" : "Wrong show? Search for the right one"}
        onClick=${() => fixMatch(show, entry, type)}><${Icon} name="search" />Fix match</button>
      <button type="button" class="wide has-i rm" data-tip="Take it off your list" onClick=${() => removeShow(show)}><${Icon} name="trash" />Remove</button>
    </div>
  </div>`;
}

function Card({ id, type, lang, site, msite, running, onOpen }) {
  const { show, v } = useShowView(id);
  const li = useRef(), height = useRef(0);
  const [back, setBack] = useState(false);
  const env = { site, msite, running };
  const dev = globalThis.__animusDev;
  if (dev) dev.draws[id] = (dev.draws[id] || 0) + 1;
  if (!show) return null;
  const turn = () => spinSwap(li.current, () => {
    if (!back) height.current = li.current?.offsetHeight || 0;
    setBack(b => !b);
  });
  const open = ev => {
    if (back || ev.target.closest("button, a, input, textarea, select, .menu") || getSelection().toString()) return;
    onOpen(id);
  };
  const cls = "card s-" + v.status + (v.status === "finished" ? " finished" : v.status === "dropped" ? " dropped" : v.status === "hold" ? " hold" : hasNew(v) ? " fresh" : "");
  return html`<li ref=${li} class=${cls} data-id=${id} style=${back ? { minHeight: height.current + "px" } : null} onClick=${open}
      tabindex=${back ? null : "0"} onKeyDown=${ev => { if (ev.key === "Enter" && ev.target === ev.currentTarget) onOpen(id); }}>
    ${back ? html`<${Back} show=${show} type=${type} lang=${lang} onDone=${turn} />`
      : html`<${Cover} show=${show} v=${v} type=${type} /><div class="body front"><${Front} show=${show} v=${v} type=${type} lang=${lang} env=${env} onFlip=${turn} onOpen=${onOpen} /></div>`}
  </li>`;
}

export const PureCard = pure(Card);
export default PureCard;
