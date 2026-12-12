// Check matches (1.x showMatches): entries on your list that may be matched to the wrong AniList entry,
// with the reason, "Looks right" (keeps the match) and Fix (the card's Fix match).
// Props: {type: "anime" | "manga", nav, onClose} (see app.js).
import { html } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { useStore, act } from "../store.js";
import { mediaOf, entryTitle } from "../model.js";
import { doubts, FMT_LABEL, mangaKind } from "../listmodel.js";
import { fixMatch } from "./card.js";
import { Modal } from "../ui/modal.js";
import { Icon } from "../ui/icon.js";

export default function MatchesView({ type, onClose }) {
  const lib = useStore(s => s.library[type]);
  const media = useStore(s => s.media);
  const rows = doubts(lib.order.map(id => lib.shows.get(id)).filter(Boolean), media);
  return html`<${Modal} title="Check matches" onClose=${onClose} class="matchpanel">
    <p>These may be matched to the wrong AniList entry. Your names are never changed: fixing a match only changes the cover, ${type === "manga" ? "chapters" : "seasons"} and details.</p>
    <div class="mlist">
      ${rows.length ? rows.map(({ show, entry, why }) => {
        const m = mediaOf(media, entry.media_id);
        const what = m ? `Matched to “${entryTitle(entry, media)}”${[type === "manga" ? mangaKind(m) : FMT_LABEL[m.format], m.year].filter(Boolean).map(x => ` · ${x}`).join("")}`
          : "Couldn't find this on AniList";
        return html`<div class="mrow" key=${entry.id}>
          ${m?.cover ? html`<img src=${api.imgUrl(m.cover)} alt="" loading="lazy" />` : html`<div class="ph">${(show.title[0] || "?").toUpperCase()}</div>`}
          <div class="mi"><b>${entry.query || show.title}</b><small>${what}</small><span class="why">${why}</span></div>
          ${m && html`<button type="button" class="has-i" title="Keep this match" onClick=${() => act(api.matchEntry(entry.id, { ok: true }))}><${Icon} name="check" />Looks right</button>`}
          <button type="button" class="has-i" title="Search for the right one" onClick=${() => fixMatch(show, entry, type)}><${Icon} name="search" />Fix</button>
        </div>`;
      }) : html`<p>Nothing left to check. Every ${type === "manga" ? "manga" : "show"} is matched.</p>`}
    </div>
    <button type="button" onClick=${onClose}>Close</button>
  <//>`;
}
