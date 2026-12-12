// The two floating panels under the round buttons: Settings (panel "gear") and Import & export (panel "xfer"),
// plus What's new and the update flow. Props: {panel: 'gear'|'xfer', nav, onClose, update, onUpdate} (see app.js).
// An action closes the panel first (so a window it opens gets the focus), then runs.
import { html, useState, useEffect, useRef, useLayoutEffect } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { store, useStore, load, loadSettings, saveSettings } from "../store.js";
import { LOOKS, current as themeNow, pickLook, pickTheme } from "../theme.js";
import { showShortcuts } from "../shortcuts.js";
import { Icon, IC } from "../ui/icon.js";
import { Modal, openModal } from "../ui/modal.js";
import { ask } from "../ui/prompt.js";
import { confirmAsk } from "../ui/confirm.js";
import { toast } from "../ui/toast.js";
import { shareCode, addCode, setMe, exportRecs, addFriendFile, loadFriends } from "./friends.js";
import { TITLE_LANGS, langName, nextLang, siteTemplate, hostOf, importKind, isGzip, SOURCE_NAME, importNote, waitForRestart,
  changelogBlocks, doubtCount, plural, pickFile } from "../gearlib.js";

const ls = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
const reloadLibraries = () => Promise.all(["anime", "manga"].map(t => load(t).catch(() => {})));

// ---- What's new
async function showChangelog() {
  const blocks = changelogBlocks(await api.changelog());
  const parts = ps => ps.map(p => p.b ? html`<b>${p.s}</b>` : p.s);
  openModal(close => html`<${Modal} title="" onClose=${close}>
    <div class="md">${blocks.map(b => b.t === "ul" ? html`<ul>${b.items.map(i => html`<li>${parts(i)}</li>`)}</ul>`
      : b.t === "h2" ? html`<h2>${parts(b.parts)}</h2>` : b.t === "h3" ? html`<h3>${parts(b.parts)}</h3>` : html`<p>${parts(b.parts)}</p>`)}</div>
    <button type="button" class="closebtn" onClick=${() => close()}>Close</button>
  <//>`);
}

// ---- updates
function Working({ title, text }) {
  return html`<${Modal} title=${title} onClose=${() => {}} class="narrow"><p>${text}</p><//>`;
}
// Show a window with a message until stop() is called.
function working(title, text) {
  let stop;
  openModal(close => { stop = close; return html`<${Working} title=${title} text=${text} />`; });
  return () => stop();
}

async function restartFlow({ title, text, run, want, from, failText }) {
  const stop = working(title, text);
  let r;
  try { r = await run(); } catch (e) { stop(); return toast(e.message, { error: true }); }
  const back = await waitForRestart(api.about, { from, want: want ?? r?.version });
  stop();
  if (back) return location.reload();
  await new Promise(done => openModal(close => html`<${Modal} title=${title} onClose=${() => { close(); done(); }} class="narrow">
    <p>${failText}</p><button type="button" onClick=${() => { close(); done(); }}>Close</button><//>`));
}

function installUpdate(upd, version) {
  return confirmAsk(`Update Animus to v${upd.latest}?\nYour list and settings are not touched. The page reloads when it's done.`, { okText: "Update" }).then(ok => ok &&
    restartFlow({ title: `Updating to v${upd.latest}…`, text: "Downloading and installing. This takes a few seconds; the page reloads by itself.",
      run: api.updateApply, from: version, failText: "Installed. If this page doesn't come back, close the black window and start Animus again." }));
}
function goBack(version) {
  return confirmAsk("Go back to the version of Animus you had before the last update? Your list and settings are not touched.", { okText: "Go back" }).then(ok => ok &&
    restartFlow({ title: "Going back…", text: "Putting the earlier version back. The page reloads when it's up.",
      run: api.updateRollback, from: version, failText: "It's taking a while. Close the black window and start Animus again." }));
}

// ---- sites
async function askSite(kind) {
  const manga = kind === "manga", key = manga ? "msearch" : "search";
  const v = await ask({ title: manga ? "Manga site" : "Streaming site",
    label: `Open your ${manga ? "manga" : "streaming"} site, search for “naruto”, and paste the address of the results page.`,
    value: store.settings[key] || "", hint: "Leave empty to turn title search links off", okText: "Save", placeholder: "https://…" });
  if (v === null) return;
  const r = siteTemplate(v);
  if (r.error) return toast(r.error, { error: true });
  if (r.note) toast(r.note);
  if (await saveSettings({ [key]: r.value })) { if (!r.note) toast(manga ? "Manga site saved" : "Streaming site saved"); }
}

// ---- bringing lists in, restoring, older folder
async function readImport(f) {
  if (!isGzip(f.name)) return f.text();
  if (typeof DecompressionStream === "undefined") throw new Error("This browser can't open .gz files. Unzip it first and pick the .xml file");
  try { return await new Response(f.stream().pipeThrough(new DecompressionStream("gzip"))).text(); }
  catch { throw new Error("Couldn't open that .gz file"); }
}
async function importList(format, nav) {
  const f = await pickFile(format === "mal" ? ".xml,.gz,.xml.gz,application/xml,text/xml,application/gzip" : ".json,application/json");
  if (!f) return;
  try {
    const text = await readImport(f);
    const seen = importKind(f.name, text.slice(0, 40));
    if (seen && seen !== format) return toast(`That looks like a ${SOURCE_NAME[seen]} file, not ${SOURCE_NAME[format]}`, { error: true });
    toast("Importing…");
    const r = await api.importList(format, text);
    await reloadLibraries();
    if (r.added) nav?.go("anime");
    toast(importNote(SOURCE_NAME[format], r), { error: false });
  } catch (e) { toast(e.message, { error: true }); }
}
async function restoreBackup() {
  const f = await pickFile(".zip,application/zip");
  if (!f) return;
  if (!await confirmAsk(`Replace your whole list with “${f.name}”?\nYour current list is saved as animus.db.before-restore in your data folder first.`, { okText: "Restore", danger: true })) return;
  try {
    const d = await api.restore(f);
    await Promise.all([reloadLibraries(), loadSettings(), loadFriends()]);
    toast(`Restored ${d.count ?? ""} titles`.replace("  ", " "));
  } catch (e) { toast(e.message, { error: true }); }
}
async function bringInFolder() {
  const folder = await ask({ title: "Bring in an older Animus folder", label: "The folder where your older Animus (1.x) lives",
    hint: "Its list, history and friends are copied in. The older folder is not changed.", okText: "Bring in", placeholder: "/home/you/animus-obscurus" });
  if (folder === null || !folder.trim()) return;
  toast("Bringing it in…");
  try {
    const r = await api.migrate(folder.trim());
    if (r.ok === false) return toast(r.error || "That didn't work. Nothing was changed", { error: true });
    await Promise.all([reloadLibraries(), loadSettings(), loadFriends()]);
    toast(`Brought in ${plural(r.shows || 0, "show")}` + (r.manga ? ` and ${r.manga} manga` : "") + (r.skipped ? `. ${r.skipped} were already here` : ""));
  } catch (e) { toast(e.message, { error: true }); }
}

// ---- the panel
function Row({ r, onGo }) {
  const [act, icon, name, hint, go, stay] = r;
  const btn = html`<button class="it" type="button" onClick=${() => onGo(act, stay)}>
    <span class="ic">${IC[icon] ? html`<${Icon} name=${icon} />` : icon}</span><span><b>${name}</b><small>${hint}</small></span></button>`;
  if (!go) return btn;
  return html`<div class="itwrap">${btn}<a class="gogo" href=${go} target="_blank" rel="noopener" title=${`Open ${hostOf(go).host}`} onClick=${() => onGo(null)}>Go<${Icon} name="right" /></a></div>`;
}

export default function GearView({ panel, nav, onClose, update, onUpdate }) {
  const box = useRef();
  const [upd, setUpd] = useState(update);
  const [relay, setRelay] = useState(null);
  const [version, setVersion] = useState(store.status?.version || "");
  const s = useStore(st => st.settings);
  const { look, lookPick, theme } = themeNow();
  const anime = useStore(st => st.library.anime);
  const dataDir = useStore(st => st.status?.data_dir || "");
  const gear = panel === "gear";

  useEffect(() => {
    if (!gear) return;
    api.update().then(u => { if (u?.current) { setUpd(u); onUpdate?.(u); } }).catch(() => {});
    api.relay().then(setRelay).catch(() => {});
    api.about().then(a => setVersion(a?.version || "")).catch(() => {});
  }, [gear]);

  useLayoutEffect(() => {
    const btn = document.getElementById(gear ? "gear" : "xfer");
    box.current.style.top = `${(btn?.getBoundingClientRect().bottom ?? 70) + 10}px`;
    box.current.focus({ preventScroll: true });   // arrow keys / Tab then move to the first item
  }, [panel]);

  useEffect(() => {
    const down = ev => { if (!box.current.contains(ev.target) && !ev.target.closest("#gear, #xfer, .modal")) onClose(); };
    const key = ev => {
      if (document.querySelector(".modal")) return;
      if (ev.key === "Escape") { ev.stopImmediatePropagation(); onClose(); document.getElementById(gear ? "gear" : "xfer")?.focus(); }
      else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        const b = [...box.current.querySelectorAll("button, a")], i = b.indexOf(document.activeElement);
        b[(i + (ev.key === "ArrowDown" ? 1 : b.length - 1)) % b.length]?.focus();
        ev.preventDefault();
      }
    };
    document.addEventListener("pointerdown", down);
    document.addEventListener("keydown", key, true);
    addEventListener("resize", onClose);
    return () => { document.removeEventListener("pointerdown", down); document.removeEventListener("keydown", key, true); removeEventListener("resize", onClose); };
  }, [panel]);

  const size = (s.layout || ls.get("layout")) === "full" ? "full" : "wide";   // older copies saved "compact", which is gone
  const lang = TITLE_LANGS.some(([k]) => k === s.titleLang) ? s.titleLang : "en";
  const me = s.me || "";
  const site = hostOf(s.search), msite = hostOf(s.msearch);
  const checked = upd?.checked ? new Date(upd.checked * 1000).toLocaleDateString() : "";
  const doubts = anime.loaded ? doubtCount([...anime.shows.values()], store.media) : 0;

  const actions = {
    look: pickLook, theme: pickTheme, me: () => setMe(me), share: shareCode, code: () => addCode(nav),
    site: () => askSite("anime"), msite: () => askSite("manga"),
    update: () => installUpdate(upd, version), back: () => goBack(version),
    titles: () => { const k = nextLang(lang); ls.set("titleLang", k); saveSettings({ titleLang: k });
      toast(`Titles: ${langName(k)}${k !== "en" ? ". Titles fill in as each show is looked up" : ""}`); },
    layout: () => { const k = size === "full" ? "wide" : "full"; ls.set("layout", k); saveSettings({ layout: k }); },
    check: async () => {
      toast("Checking…");
      try {
        const u = await api.updateCheck();
        setUpd(u); onUpdate?.(u);
        toast(u.available ? `v${u.latest} is available` : u.error ? `Couldn't check: ${u.error}` : "You're up to date", { error: !!u.error && !u.available });
      } catch (e) { toast(e.message, { error: true }); }
    },
    auto: async () => {
      const on = upd?.auto === false;
      if (!await saveSettings({ autoupdate: on })) return;
      setUpd(u => ({ ...u, auto: on }));
      toast(on ? "Automatic checks are on" : "Automatic checks are off");
    },
    mal: () => importList("mal", nav), ap: () => importList("animeplanet", nav),
    matches: () => nav?.openMatches("anime"),
    backup: () => { location.href = api.backupUrl(); },
    xlsxA: () => { location.href = api.exportUrl("anime"); }, xlsxM: () => { location.href = api.exportUrl("manga"); },
    restore: restoreBackup, folder: bringInFolder,
    export: exportRecs, import: () => addFriendFile(nav),
  };
  const go = (act, stay) => {
    if (!stay) onClose();
    if (act) actions[act]();
  };

  const groups = gear ? [
    ...(upd?.available ? [["Update available", [["update", "up", `Update to v${upd.latest}`, "Downloads it and restarts Animus. Your list and settings are not touched"]]]] : []),
    ["Look", [
      ["look", "sparkle", "Special look", look ? `Now: ${LOOKS[look].name}${lookPick ? " (with your picked show's colours)" : ""}` : "Paper / Manga, Neon Tokyo, Retro 90s: a whole new style"],
      ["theme", "palette", "Theme from a show", theme?.title ? `Now: ${theme.title}` : "Colours and background art taken from a cover you pick"],
      ["titles", "translate", "Title language", `Now: ${langName(lang)}. Tap to switch to ${langName(nextLang(lang))}`, null, true],
      ["layout", "grid", "Card size", size === "full" ? "Now: Full width, one card per row. Tap for Wide" : "Now: Wide, as many across as fit. Tap for Full width", null, true]]],
    ["Streaming", [
      ["site", "play", "Streaming site", site.host ? `Now: ${site.host}` : "The site your ▶ buttons and title links open (not set yet)", site.origin],
      ["msite", "file", "Manga site", msite.host ? `Now: ${msite.host}` : "The site your manga ▶ buttons and title links open (not set yet)", msite.origin]]],
    ["Friends", [
      ["me", "person", "Your name", me ? `Shown as “${me}” on your recommendations` : "Shown on the recommendations you share"],
      ["share", "share", "Share with friends", relay?.sharing ? "On. Show my share code" : "Get a code friends can add; their lists and yours stay up to date"],
      ["code", "personAdd", "Add a friend's code", "Paste the code a friend sent you"]]],
    ["Updates", [
      ["check", "refresh", "Check for updates", upd?.error ? `Couldn't check: ${upd.error}` : `You have v${version || upd?.current || ""}${checked ? ", checked " + checked : ""}`, null, true],
      ["auto", upd?.auto === false ? "○" : "●", "Check automatically", upd?.auto === false ? "Off. Animus never contacts GitHub on its own" : "On. Checks once a day", null, true],
      ["back", "history", "Go back to the previous version", "Only after an update. Your list and settings are not touched"]]],
  ] : [
    ["Bring in a list", [
      ["mal", "upload", "MyAnimeList", "Adds the shows from your MAL export (.xml or .xml.gz). Your current list is kept"],
      ["ap", "upload", "Anime-Planet", "Adds the shows from your Anime-Planet export (.json). Your current list is kept"],
      ["folder", "file", "Bring in an older Animus folder", "Copies the list, history and friends from Animus 1.x. The old folder is not changed"]]],
    ["Matching", [["matches", "search", "Check matches", doubts ? `${plural(doubts, "show")} to look at` : "See how your shows were matched to AniList"]]],
    ["Back up", [
      ["backup", "download", "Back up my list", "Downloads everything as one file"],
      ["restore", "history", "Restore from a backup", "Replaces your list with a backup file"],
      ["xlsxA", "download", "Save my anime as a spreadsheet", "An .xlsx file you can open in Excel or LibreOffice"],
      ["xlsxM", "download", "Save my manga as a spreadsheet", "The same for your manga list"]]],
    ["Friends' files", [
      ["export", "share", "Save my recommendations as a file", "For friends who can't use a share code"],
      ["import", "file", "Add a friend's file", "Open a file a friend sent you"]]],
  ];

  return html`<div ref=${box} class="gearpanel" role="dialog" aria-label=${gear ? "Settings" : "Import and export"} tabindex="-1">
    ${groups.map(([title, rows]) => html`<h4>${title}</h4>${rows.map(r => html`<${Row} key=${r[0]} r=${r} onGo=${go} />`)}`)}
    ${gear && html`<div class="foot"><span>${version ? `Animus Obscurus v${version}` : "Animus Obscurus"}</span>
      <span><button type="button" onClick=${() => { onClose(); showShortcuts(); }}>Shortcuts</button><button type="button" onClick=${() => { onClose(); showChangelog(); }}>What's new</button></span></div>`}
    ${gear && dataDir && html`<div class="where">Your list is kept in <b>${dataDir}</b></div>`}
  </div>`;
}
