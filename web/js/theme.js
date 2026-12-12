// Theme from a show's cover and the special looks (1.x §12.2, §12.3).
// localStorage keeps 1.x's keys: `theme` = {title, art, h, s} | null, `look` = {id, pick}. The finished CSS is also cached
// (`themeCss`, `lookCss`) so the small script in web/index.html can put it in before the first paint.
// The server copy lives in settings (`theme`, `look`, `lookPick`); syncTheme(settings) applies it on load.
import { html, useState } from "/web/vendor/preact-htm.js";
import { saveSettings, store } from "./store.js";
import { Modal, openModal } from "./ui/modal.js";
import { toast } from "./ui/toast.js";
import { imgUrl, coverUrl } from "./api.js";
import { mediaOf } from "./model.js";

const ls = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
const readJson = k => { try { return JSON.parse(ls.get(k)); } catch { return null; } };

// ---- colours from a hue: full light and dark Material-style palettes
export function themeTokens(h, s) {
  s = Math.min(Math.max(s, 28), 72);
  const c = (hh, ss, l) => `hsl(${Math.round(((hh % 360) + 360) % 360)} ${Math.round(ss)}% ${l}%)`;
  const hi = Math.min(s + 12, 85);
  const light = { primary: c(h, s, 42), "on-primary": "#fff", "primary-container": c(h, hi, 91), "on-primary-container": c(h, s, 14),
    secondary: c(h, s * .25, 41), "on-secondary": "#fff", "secondary-container": c(h, s * .5, 91), "on-secondary-container": c(h, s * .5, 14),
    tertiary: c(h + 150, s * .6, 42), "on-tertiary": "#fff", "tertiary-container": c(h + 150, s * .8, 92), "on-tertiary-container": c(h + 150, s, 15),
    surface: c(h, 30, 98), "surface-dim": c(h, 14, 86), "surface-bright": c(h, 30, 98), "surface-container-lowest": "#fff",
    "surface-container-low": c(h, 32, 96), "surface-container": c(h, 28, 94), "surface-container-high": c(h, 24, 92), "surface-container-highest": c(h, 20, 89),
    "on-surface": c(h, 14, 11), "on-surface-variant": c(h, 10, 29), outline: c(h, 6, 49), "outline-variant": c(h, 20, 82),
    "inverse-surface": c(h, 10, 20), "inverse-on-surface": c(h, 25, 95), "inverse-primary": c(h, hi, 80),
    accent: c(h, hi, 62), "gradient-start": c(h, hi, 62), "gradient-end": c(h + 28, hi - 5, 60) };
  const hd = Math.min(s + 28, 90);
  const dark = { primary: c(h, hd, 80), "on-primary": c(h, s, 22), "primary-container": c(h, s, 33), "on-primary-container": c(h, 70, 92),
    secondary: c(h, s * .35, 80), "on-secondary": c(h, s * .3, 21), "secondary-container": c(h, s * .3, 29), "on-secondary-container": c(h, s * .5, 91),
    tertiary: c(h + 150, hd - 8, 82), "on-tertiary": c(h + 150, s, 22), "tertiary-container": c(h + 150, s * .6, 30), "on-tertiary-container": c(h + 150, 70, 92),
    surface: c(h, 12, 8), "surface-dim": c(h, 12, 8), "surface-bright": c(h, 8, 23), "surface-container-lowest": c(h, 14, 6),
    "surface-container-low": c(h, 11, 11), "surface-container": c(h, 10, 13), "surface-container-high": c(h, 9, 17), "surface-container-highest": c(h, 8, 21),
    "on-surface": c(h, 14, 89), "on-surface-variant": c(h, 12, 82), outline: c(h, 6, 60), "outline-variant": c(h, 10, 29),
    "inverse-surface": c(h, 14, 89), "inverse-on-surface": c(h, 10, 20), "inverse-primary": c(h, s, 42),
    accent: c(h, hd, 78), "gradient-start": c(h, hd, 78), "gradient-end": c(h + 28, hd - 8, 72) };
  return { light, dark };
}
const declTokens = o => Object.entries(o).map(([k, v]) => `--mat-${k}:${v}`).join(";");
function themeCss(h, s) {
  const { light, dark } = themeTokens(h, s);
  return `:root{${declTokens(light)}}@media (prefers-color-scheme: dark){:root{${declTokens(dark)}}}`;
}

// The most vivid hue in a picture, as {h, s}: drawn to 40×60, dark and grey pixels skipped, 36 hue bins weighted by sat² × value.
export function dominantColor(img) {
  const W = 40, H = 60, cv = document.createElement("canvas");
  cv.width = W; cv.height = H;
  const ctx = cv.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(img, 0, 0, W, H);
  const px = ctx.getImageData(0, 0, W, H).data, bins = Array.from({ length: 36 }, () => ({ w: 0, h: 0, s: 0 }));
  for (let i = 0; i < px.length; i += 4) {
    const r = px[i] / 255, g = px[i + 1] / 255, b = px[i + 2] / 255, mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
    if (mx < .25 || d / mx < .25) continue;
    const hue = (mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60;
    const h = (hue + 360) % 360, sat = d / mx, w = sat * sat * mx, bin = bins[Math.floor(h / 10) % 36];
    bin.w += w; bin.h += h * w; bin.s += sat * w;
  }
  let best = 0, score = -1;
  bins.forEach((b, i) => { const sc = b.w + bins[(i + 1) % 36].w * .5 + bins[(i + 35) % 36].w * .5; if (sc > score) { score = sc; best = i; } });
  const b = bins[best];
  return b.w ? { h: b.h / b.w, s: Math.round(b.s / b.w * 80) } : { h: 260, s: 30 };
}

// ---- special looks: a small palette mapped onto every token
const pal = p => ({ primary: p.pri, "on-primary": p.onPri, "primary-container": p.con, "on-primary-container": p.onCon,
  secondary: p.high, "on-secondary": p.ink, "secondary-container": p.high, "on-secondary-container": p.ink,
  tertiary: p.tert, "on-tertiary": p.onTert, "tertiary-container": p.tcon, "on-tertiary-container": p.onTcon,
  error: "#e5484d", "on-error": "#fff", "error-container": p.high, "on-error-container": p.ink,
  surface: p.low, "surface-dim": p.low, "surface-bright": p.top, "surface-container-lowest": p.lowest, "surface-container-low": p.low,
  "surface-container": p.mid, "surface-container-high": p.high, "surface-container-highest": p.top,
  "on-surface": p.ink, "on-surface-variant": p.dim, outline: p.line, "outline-variant": p.line2 || p.line,
  "inverse-surface": p.ink, "inverse-on-surface": p.low, "inverse-primary": p.acc,
  accent: p.acc, "gradient-start": p.g1, "gradient-end": p.g2, font: p.font });
const FLAT = "--fill-tone:var(--tone);--fill-accent:var(--mat-accent);--fill-tert:var(--mat-tertiary-container);--fill-tert-strong:var(--mat-tertiary);--grad:linear-gradient(var(--mat-accent),var(--mat-accent));--glass:var(--mat-surface-container-high);";
export const LOOKS = {
  paper: { name: "Paper / Manga", blurb: "Black ink on cream paper, halftone dots, hard shadows, one red accent", dark: false, flat: true,
    tokens: pal({ low: "#f3ecd8", lowest: "#fffdf4", mid: "#fbf6e6", high: "#fffdf4", top: "#e9dfc3", ink: "#111111", dim: "#4d483f", line: "#111111",
      pri: "#d7263d", onPri: "#ffffff", con: "#111111", onCon: "#ffffff", tert: "#111111", onTert: "#fff", tcon: "#ffd93b", onTcon: "#111111",
      acc: "#d7263d", g1: "#111111", g2: "#111111", font: "'Trebuchet MS', 'Segoe UI', system-ui, sans-serif" }) },
  neon: { name: "Neon Tokyo", blurb: "Blue-black night with glowing pink and cyan, grid lines", dark: true, flat: false,
    tokens: pal({ low: "#0a0a16", lowest: "#06060f", mid: "#11112a", high: "#1a1a3a", top: "#23234c", ink: "#e9e9ff", dim: "#9393c4", line: "#3b3b78",
      pri: "#ff5fd2", onPri: "#1a0020", con: "#5a1a6e", onCon: "#ffd9f7", tert: "#19f0ff", onTert: "#00282c", tcon: "#0b4a5a", onTcon: "#c4faff",
      acc: "#19f0ff", g1: "#ff3cc7", g2: "#19f0ff", font: "'Rajdhani', 'Segoe UI', system-ui, sans-serif" }) },
  retro: { name: "Retro 90s anime", blurb: "Cream paper, thick navy outlines, sticker buttons, sunburst and scanlines", dark: false, flat: true,
    tokens: pal({ low: "#fdf0d0", lowest: "#ffffff", mid: "#fff8e6", high: "#ffffff", top: "#ffe3b3", ink: "#1d1b3a", dim: "#56537a", line: "#1d1b3a",
      pri: "#ee2e6b", onPri: "#ffffff", con: "#ffd23f", onCon: "#1d1b3a", tert: "#1d1b3a", onTert: "#fff", tcon: "#2ab7ca", onTcon: "#1d1b3a",
      acc: "#ee2e6b", g1: "#ee2e6b", g2: "#ee2e6b", font: "'Trebuchet MS', Verdana, system-ui, sans-serif" }) },
};
// The keys "use the colours of the show I picked" takes from the theme.
const PICK_KEYS = ["primary", "on-primary", "primary-container", "on-primary-container", "tertiary", "on-tertiary", "tertiary-container", "on-tertiary-container",
  "inverse-primary", "accent", "gradient-start", "gradient-end"];

let look = "", lookPick = false, curTheme = null;
export const current = () => ({ look, lookPick, theme: curTheme });

function styleTag(id) {
  let st = document.getElementById(id);
  if (!st) { st = document.createElement("style"); st.id = id; }
  return st;
}

export function applyLook(id, pick, save) {
  look = LOOKS[id] ? id : ""; lookPick = !!pick;
  const root = document.documentElement, st = styleTag("lookStyle");
  document.head.append(st);   // always last, so it wins over the theme colours
  if (!look) { st.textContent = ""; delete root.dataset.look; }
  else {
    const L = LOOKS[look], tok = { ...L.tokens };
    if (lookPick && curTheme) { const t = themeTokens(curTheme.h, curTheme.s)[L.dark ? "dark" : "light"]; for (const k of PICK_KEYS) tok[k] = t[k]; }
    st.textContent = `:root{color-scheme:${L.dark ? "dark" : "light"};${declTokens(tok)};${L.flat ? FLAT : ""}}`;
    root.dataset.look = look;
  }
  ls.set("look", JSON.stringify({ id: look, pick: lookPick }));
  ls.set("lookCss", st.textContent);
  if (save) saveSettings({ look, lookPick });
}

// The theme's picture sits on the left like Nyx does; when Nyx is shown it goes right, fading the other way.
export function placeArt() {
  const m = document.querySelector(".mascot"), art = document.getElementById("themeArt");
  art?.classList.toggle("right", !!m && !m.hidden);
}

// The theme picture; an address that doesn't load (an old 1.x link, a cover gone) just means no picture.
function showArt(url) {
  const art = document.getElementById("themeArt");
  if (!art) return;
  art.hidden = true;
  art.dataset.url = url;
  if (!url) return;
  const probe = new Image();
  probe.onload = () => {
    if (art.dataset.url !== url) return;   // another theme was picked meanwhile
    art.style.setProperty("--art", `url("${url}")`);
    art.hidden = false;
  };
  probe.src = url;
}

export function applyTheme(t, save) {
  const st = styleTag("themeStyle");
  if (!st.parentNode) document.head.append(st);
  st.textContent = t ? themeCss(t.h, t.s) : "";
  curTheme = t || null;
  showArt(t?.art || "");
  placeArt();
  ls.set("theme", JSON.stringify(curTheme));
  ls.set("themeCss", st.textContent);
  applyLook(look, lookPick);   // keeps the look on top (and recoloured when that is on)
  if (save) saveSettings({ theme: curTheme });
}

// Server settings win over this browser's copy (another browser may have changed them). null = they couldn't be
// read: keep this browser's copy.
export function syncTheme(settings) {
  if (!settings) return;
  applyTheme(settings?.theme || null);
  applyLook(settings?.look || "", settings?.lookPick);
}

// Before the app draws: what this browser last used (the inline script in index.html already put the CSS in).
export function boot() {
  const l = readJson("look");
  look = LOOKS[l?.id] ? l.id : ""; lookPick = !!l?.pick;
  const t = readJson("theme");
  if (t && typeof t.h === "number") applyTheme(t); else applyLook(look, lookPick);
}

// ---- pickers (opened from the gear)

function LookPicker({ close }) {
  const [, redraw] = useState(0);
  const pickBox = useState(lookPick);
  const choose = id => { applyLook(id, pickBox[0], true); redraw(n => n + 1); };
  const all = [["", { name: "Default look", blurb: "The soft purple Animus look" }], ...Object.entries(LOOKS)];
  return html`<${Modal} title="Special look" onClose=${close}>
    <p>A whole new style with its own colours. Pick one, or go back to the default.</p>
    <div class="looks">${all.map(([id, L]) => {
      const t = id ? L.tokens : null;
      const sw = t ? [t["surface-container-low"], t["surface-container-high"], t["on-surface"], t.accent, t["primary-container"]] : ["#f4f2fb", "#e9e7f0", "#1c1b21", "#8e74d3", "#e5defe"];
      return html`<button type="button" class=${"lookopt" + (look === id ? " on" : "")} onClick=${() => choose(id)}>
        <span class="lk-sw">${sw.map(c => html`<i style=${{ background: c }} />`)}</span><b>${L.name}</b><small>${L.blurb}</small></button>`;
    })}</div>
    <label class="lookpick"><input type="checkbox" checked=${pickBox[0]}
      onChange=${e => { pickBox[1](e.currentTarget.checked); applyLook(look, e.currentTarget.checked, true); }} />
      <span>Use the colours of the show I picked in “Theme from a show”</span></label>
    <button type="button" onClick=${close}>Done</button>
  <//>`;
}
export const pickLook = () => openModal(close => html`<${LookPicker} close=${close} />`);

// Every cover on the anime list, A–Z. art is an /api/ URL (the server only keeps those).
export function coverArt(show, media) {
  if (show.cover_url) return imgUrl(show.cover_url);
  const m = mediaOf(media, show.root);
  return m?.cover ? imgUrl(m.cover) : show.root ? coverUrl(show.root) : "";
}

function ThemePicker({ close }) {
  const { shows, order } = store.library.anime;
  const list = order.map(id => shows.get(id)).filter(Boolean).sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base", numeric: true }));
  const choose = t => {
    applyTheme(t, true);
    toast(t ? `Theme: ${t.title}` : "Default theme");
    close();
  };
  const fromCover = (show, img) => {
    const go = () => { try { choose({ title: show.title, art: coverArt(show, store.media), ...dominantColor(img) }); } catch { toast("Couldn't read that cover", { error: true }); } };
    img.complete && img.naturalWidth ? go() : img.addEventListener("load", go, { once: true });
  };
  return html`<${Modal} title="Theme from a show" onClose=${close} class="wide">
    <p>Pick a cover and the page takes its colours. It follows your light or dark setting.</p>
    <button type="button" onClick=${() => choose(null)}>Back to the default look</button>
    <div class="posters">${list.map(s => html`<button type="button" class=${"poster" + (curTheme?.title === s.title ? " on" : "")} title=${s.title}
        onClick=${ev => { const img = ev.currentTarget.querySelector("img"); img ? fromCover(s, img) : toast("No cover for this one", { error: true }); }}>
      <img alt=${s.title} loading="lazy" src=${coverArt(s, store.media)} onError=${e => e.currentTarget.replaceWith(s.title)} />
    </button>`)}</div>
  <//>`;
}
export const pickTheme = () => openModal(close => html`<${ThemePicker} close=${close} />`);
