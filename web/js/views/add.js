// The Add window (1.x openAdd): search AniList by any title, add several without closing, or add a name as typed.
// Props: {type: "anime" | "manga", nav, onClose} (see app.js). Opened with the Add button or the A key.
import { html, useState, useRef, useEffect } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { useStore, act } from "../store.js";
import { FMT_LABEL, mangaKind } from "../listmodel.js";
import { Modal } from "../ui/modal.js";
import { showAddedTab } from "./list.js";

const HINT = "Type a title. English, romaji and Japanese names all work. Add as many as you like, then close this window.";
const titleIn = (r, lang) => lang === "ro" ? r.ro || r.title : lang === "jp" ? r.jp || r.title : r.title;

function Row({ r, type, lang, have, onAdd }) {
  const [state, setState] = useState("");   // "" | "adding" | "added"
  const title = titleIn(r, lang);
  const fmt = type === "manga" ? mangaKind(r) : FMT_LABEL[r.format] || r.format;
  const len = r.count ? (type === "manga" ? `${r.count} chapter${r.count === 1 ? "" : "s"}` : `${r.count} eps`) : "";
  const on = have || state === "added";
  const add = async () => { setState("adding"); setState(await onAdd(r) ? "added" : ""); };
  return html`<div class="arow">
    ${r.cover ? html`<img src=${r.cover} alt="" loading="lazy" />` : html`<div class="ph">${(title[0] || "?").toUpperCase()}</div>`}
    <div><b>${title}</b><div class="sub">${[fmt, r.year, len, r.adult && "Adult", ...(r.genres || []).slice(0, 3)].filter(Boolean).join(" · ")}</div>
      ${r.desc && html`<div class="syn">${r.desc}</div>`}</div>
    <button type="button" class=${on ? "" : "go"} disabled=${on || state === "adding"} onClick=${add}>
      ${on ? "On your list ✓" : state === "adding" ? "Adding…" : "Add"}</button>
  </div>`;
}

export default function AddView({ type, onClose }) {
  const lang = useStore(s => s.settings.titleLang) || "en";
  const lib = useStore(s => s.library[type]);
  const [text, setText] = useState("");
  const [found, setFound] = useState(null);   // null = nothing searched yet
  const [hint, setHint] = useState(HINT);
  const [typedState, setTypedState] = useState("");
  const [offline, setOffline] = useState(false);
  const tok = useRef(0), timer = useRef(0);
  const mine = new Set();
  for (const s of lib.shows.values()) for (const e of s.entries) if (e.on_list && e.media_id != null) mine.add(e.media_id);

  const search = async t => {
    const q = t.trim(), me = ++tok.current;
    setTypedState("");
    if (q.length < 2) { setHint(HINT); setFound(null); return; }
    setHint("Searching…");
    try {
      const res = await api.find({ kind: type, q });
      if (me !== tok.current) return;
      setFound(res); setOffline(false);
      setHint(res.length ? "" : `Nothing found for “${q}”. Try another spelling, or the Japanese name.`);
    } catch {
      if (me === tok.current) { setFound([]); setOffline(true); setHint("Couldn't reach AniList. Check your internet and try again, or add the name as typed."); }
    }
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  const onInput = e => { const v = e.currentTarget.value; setText(v); clearTimeout(timer.current); timer.current = setTimeout(() => search(v), 300); };
  const onKey = e => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer.current); search(e.currentTarget.value); } };

  const added = ok => { if (ok) showAddedTab(type); return !!ok; };
  const addPick = async r => added(await act(api.createShow({ type, media_id: r.id, title: r.title })));
  const q = text.trim();
  const exists = [...lib.shows.values()].some(s => s.title.toLowerCase() === q.toLowerCase());
  const addTyped = async () => { setTypedState("adding"); setTypedState(added(await act(api.createShow({ type, title: q }))) ? "added" : ""); };

  return html`<${Modal} title=${type === "manga" ? "Add a manga" : "Add an anime"} onClose=${onClose} class="addpanel">
    <input type="search" class="asearch" autofocus autocomplete="off" value=${text} onInput=${onInput} onKeyDown=${onKey}
      placeholder=${`Search ${type} by any title (English, romaji or Japanese)…`} aria-label=${`Search ${type}`} />
    ${hint && html`<div class="ahint" role="status">${hint}</div>`}
    <div class="alist">
      ${(found || []).map(r => html`<${Row} key=${r.id} r=${r} type=${type} lang=${lang} have=${mine.has(r.id)} onAdd=${addPick} />`)}
      ${found && !found.length && (!exists || typedState === "added") && html`<div class="arow typed">
        <div class="ph">+</div>
        <div><b>Add “${q}” as typed</b><div class="sub">${offline ? "It has no cover or details until you match it" : "Not found on AniList, so it has no cover or details until you match it"}</div></div>
        <button type="button" class="go" disabled=${!!typedState} onClick=${addTyped}>
          ${typedState === "added" ? "On your list ✓" : typedState === "adding" ? "Adding…" : "Add anyway"}</button>
      </div>`}
    </div>
    <button type="button" class="adone" onClick=${onClose}>Done</button>
  <//>`;
}
