// The mascot, Nyx (1.x §11). A random picture from assets/ on each load, never the same as last time (localStorage `mascotLast`).
// She stands behind the list on the left; the round head button toggles gallery mode (body.gallery): the list fades out
// and she is shown whole, with her name top-left. Esc always leaves gallery mode. With no pictures, body.nomascot moves
// the gear and import/export buttons up.
// The <img class="mascot"> and .mascot-name live in web/index.html; app.js draws <${MascotHead} />.
import { html, useState, useEffect } from "/web/vendor/preact-htm.js";
import { mascots, assetUrl } from "./api.js";
import { placeArt } from "./theme.js";

export const MASCOT_NAME = "Nyx";
let src = "", gallery = false;
const subs = new Set();
const tell = () => subs.forEach(fn => fn());

export async function initMascot() {
  let files = [];
  try { files = (await mascots()) || []; } catch {}
  document.body.classList.toggle("nomascot", !files.length);
  const name = document.querySelector(".mascot-name");
  if (name) name.textContent = MASCOT_NAME;
  if (!files.length) return false;
  let last = null;
  try { last = localStorage.getItem("mascotLast"); } catch {}
  const pool = files.length > 1 ? files.filter(f => f !== last) : files;
  const pick = pool[Math.floor(Math.random() * pool.length)];
  try { localStorage.setItem("mascotLast", pick); } catch {}
  src = assetUrl(pick);
  const img = document.querySelector(".mascot");
  if (img) { img.src = src; img.hidden = false; }
  placeArt();
  tell();
  return true;
}

export function toggleGallery(on = !gallery) {
  gallery = !!on && !!src;
  document.body.classList.toggle("gallery", gallery);
  tell();
}
export const inGallery = () => gallery;

if (typeof document !== "undefined") document.addEventListener("keydown", ev => { if (ev.key === "Escape" && gallery) toggleGallery(false); });

export function MascotHead() {
  const [, redraw] = useState(0);
  useEffect(() => { const fn = () => redraw(n => n + 1); subs.add(fn); return () => subs.delete(fn); }, []);
  if (!src) return null;
  const tip = gallery ? "Show list" : `Show ${MASCOT_NAME}`;
  return html`<button type="button" class="head" data-tip=${tip} aria-label=${tip} aria-pressed=${String(gallery)} onClick=${() => toggleGallery()}>
    <span><img alt="" src=${src} /></span>
  </button>`;
}
