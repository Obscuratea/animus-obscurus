// Friends: your friends box (share code, add by code or file, switches, remove), picks from friends, and Compare.
// The share / add / refresh / file actions are exported too: the gear and import menus use them.
// Props: {nav} (see app.js)
import { html, useState, useEffect, useMemo } from "/web/vendor/preact-htm.js";
import * as api from "../api.js";
import { store, set, useStore, load, act, saveSettings } from "../store.js";
import { STATUS_LABELS } from "../model.js";
import { coverArt } from "../theme.js";
import { Icon } from "../ui/icon.js";
import { Tabs } from "../ui/tabs.js";
import { Modal, openModal } from "../ui/modal.js";
import { ask } from "../ui/prompt.js";
import { confirmAsk } from "../ui/confirm.js";
import { toast } from "../ui/toast.js";
import { agoText, rate, plural, friendGroups, mineIndex, mineFor, compare, pickFile } from "../gearlib.js";

const ls = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };
const readHidden = () => { try { const a = JSON.parse(ls.get("fhidden")); return new Set(Array.isArray(a) ? a : []); } catch { return new Set(); } };

// ---- shared data: friends list and the ids on your list live in the store (store.friends, store.myIds)
export async function loadFriends() {
  try { set({ friends: (await api.friends()) || [] }); } catch { set({ friends: store.friends || [] }); }
}
async function loadIds() {
  try { set({ myIds: new Set(await api.ids()) }); } catch {}
}

// ---- actions (also used by the gear and import menus)
export async function setMe(current) {
  const n = await ask({ title: "Your name", label: "Shown to friends on your recommendations", value: current ?? store.settings.me ?? "", hint: "Up to 40 characters" });
  if (n === null || !n.trim()) return "";
  const name = n.trim().slice(0, 40);
  return (await saveSettings({ me: name })) ? name : "";
}

function ShareCode({ first, close }) {
  const [code, setCode] = useState(first);
  const copy = async () => {
    try { await navigator.clipboard.writeText(code); toast("Code copied"); }
    catch { document.getElementById("shareCodeBox")?.select(); toast("Press Ctrl+C to copy"); }
  };
  const fresh = async () => {
    if (!await confirmAsk("Get a new code? Friends using the old one will stop seeing your picks until you send them the new one.", { okText: "New code" })) return;
    try { await api.relayShare({ on: true, reset: true }); setCode((await api.relay()).code); toast("New code ready"); } catch (e) { toast(e.message, { error: true }); }
  };
  const stop = async () => {
    if (!await confirmAsk("Stop sharing? Your picks are removed from the sharing service and the code stops working.", { okText: "Stop sharing", danger: true })) return;
    try { await api.relayShare({ on: false }); close(); toast("Sharing is off"); } catch (e) { toast(e.message, { error: true }); }
  };
  return html`<${Modal} title="Your share code" onClose=${close} class="narrow">
    <p>Send this to a friend. They paste it under Friends, “Add friend”, and your 👍 picks stay up to date on their side.</p>
    <input id="shareCodeBox" class="codebox" type="text" readonly value=${code} onFocus=${e => e.currentTarget.select()} autofocus />
    <div class="modalbtns">
      <button type="button" class="has-i" onClick=${copy}><${Icon} name="copy" />Copy code</button>
      <button type="button" class="has-i" title="The old code stops working" onClick=${fresh}><${Icon} name="refresh" />Get a new code</button>
      <button type="button" class="has-i danger" onClick=${stop}><${Icon} name="stop" />Stop sharing</button>
      <button type="button" onClick=${() => close()}>Close</button>
    </div>
  <//>`;
}

export async function shareCode() {
  let r;
  try { r = await api.relay(); } catch (e) { return toast(e.message, { error: true }); }
  if (!r?.ready) return toast("Live sharing isn't available in this version yet. Use “Save as a file” for now", { error: true });
  if (!r.sharing) {
    if (!store.settings.me && !await setMe("")) return;
    if (!await confirmAsk("Your 👍 recommendations (titles, your ratings, covers and your name) are sent to a small sharing service. Anyone you give your code to can read them, and they stay up to date. Nothing else from your list is shared. You can turn it off any time.",
      { title: "Turn on live sharing?", okText: "Turn on" })) return;
    try { await api.relayShare({ on: true }); r = await api.relay(); } catch (e) { return toast(e.message, { error: true }); }
  }
  if (!r.code) return toast("No share code yet. Try again in a moment", { error: true });
  openModal(close => html`<${ShareCode} first=${r.code} close=${close} />`);
}

export async function addCode(nav) {
  const code = await ask({ title: "Add a friend", label: "Paste your friend's share code (it starts with animus:)", placeholder: "animus:…", okText: "Add" });
  if (code === null || !code.trim()) return;
  toast("Fetching…");
  try {
    const d = await api.relayFollow(code.trim());
    toast(`Added ${d.count} recommendations from ${d.from}`);
    await loadFriends();
    nav?.go("friends");
  } catch (e) { toast(e.message, { error: true }); }
}

export async function syncNow() {
  toast("Refreshing…");
  try {
    const d = await api.relaySync();
    await loadFriends();
    const problem = d.problems?.[0];
    toast(problem || (d.updated ? `Updated ${plural(d.updated, "friend")}` : "No friends added by code yet"), { error: !!problem });
  } catch (e) { toast(e.message, { error: true }); }
}

export async function addFriendFile(nav) {
  const f = await pickFile(".json,application/json");
  if (!f) return;
  try {
    const d = await api.recsImport(await f.text());
    toast(`Added ${d.count} recommendations from ${d.from}`);
    await loadFriends();
    nav?.go("friends");
  } catch (e) { toast(e.message, { error: true }); }
}

export async function exportRecs() {
  if (!store.library.anime.loaded) { try { await load("anime"); } catch {} }
  if (![...store.library.anime.shows.values()].some(s => s.rec)) return toast("Tap the thumbs-up on a few shows first", { error: true });
  if (!store.settings.me && !await setMe("")) return;
  toast("Preparing your recommendations…");
  location.href = api.recsExportUrl();
}

// ---- cards
const Cover = ({ url, name }) => html`<div class="fcover"><div class="ph">${(name[0] || "?").toUpperCase()}</div>${url && html`<img loading="lazy" alt="" src=${url} onError=${e => e.currentTarget.remove()} />`}</div>`;

function PickCard({ m, by, have, onAdd, busy }) {
  const chip = by.length > 1 ? `${by.length} friends` : by[0].rating ? `${by[0].rating}/10` : "";
  const who = by.map(b => b.rating ? `${b.who} (${b.rating}/10)` : b.who).join(", ");
  return html`<li class="fcard">
    <div class="fcover"><div class="ph">${(m.name[0] || "?").toUpperCase()}</div>${m.cover && html`<img loading="lazy" alt="" src=${api.imgUrl(m.cover)} onError=${e => e.currentTarget.remove()} />`}
      ${chip && html`<div class="chips"><span class="chip rate">${chip}</span></div>`}</div>
    <div class="fbody">
      <div class="name">${m.name}</div>
      <div class="meta">${[`Recommended by ${who}`, m.year].filter(Boolean).join(" · ")}</div>
      <button type="button" class="has-i add" disabled=${have || busy} onClick=${() => onAdd(m)}><${Icon} name=${have ? "check" : "add"} />${have ? "On your list" : "Add to my list"}</button>
    </div>
  </li>`;
}

function CmpCard({ m, show, note }) {
  const name = show?.title || m.name;
  const url = m?.cover ? api.imgUrl(m.cover) : show ? coverArt(show, store.media) : "";
  return html`<li class="fcard">
    <${Cover} url=${url} name=${name} />
    <div class="fbody"><div class="name">${name}</div><div class="meta">${note}</div></div>
  </li>`;
}

// ---- the page
function FriendsBox({ friends, hidden, setHidden, nav }) {
  const toggle = from => {
    const next = new Set(hidden);
    next.has(from) ? next.delete(from) : next.add(from);
    ls.set("fhidden", JSON.stringify([...next]));
    setHidden(next);
  };
  const remove = async f => {
    if (!await confirmAsk(`Remove ${f.from} and their recommendations?`, { okText: "Remove", danger: true })) return;
    try { await api.removeFriend(f.from); } catch (e) { return toast(e.message, { error: true }); }
    const next = new Set(hidden); next.delete(f.from);
    ls.set("fhidden", JSON.stringify([...next]));
    setHidden(next);
    loadFriends();
  };
  return html`<div class="fman">
    <div class="fman-head">
      <h3>Your friends</h3>
      <button type="button" class="has-i add" title="Get a code your friends can add" onClick=${shareCode}><${Icon} name="share" />Share my picks</button>
      <button type="button" class="has-i" title="Paste a friend's share code" onClick=${() => addCode(nav)}><${Icon} name="personAdd" />Add friend</button>
      <button type="button" class="has-i only" aria-label="Refresh" title="Refresh: fetch your friends' latest picks now" onClick=${syncNow}><${Icon} name="refresh" /></button>
      <button type="button" class="has-i only" aria-label="Add a friend's file" title="Add a friend's file (for a friend who sent a file)" onClick=${() => addFriendFile(nav)}><${Icon} name="file" /></button>
    </div>
    ${!friends.length && html`<div class="fnone">No friends yet. Tap “Add friend” and paste the share code they sent you.</div>`}
    ${friends.map(f => {
      const on = !hidden.has(f.from);
      return html`<div class=${"frow" + (on ? "" : " off")} key=${f.from}>
        <button type="button" class="sw" role="switch" aria-checked=${String(on)} aria-label=${`Show ${f.from}'s picks`}
          title=${on ? `Showing ${f.from}'s picks. Tap to hide them` : `Hidden. Tap to show ${f.from}'s picks`} onClick=${() => toggle(f.from)} />
        <div class="av">${f.from[0].toUpperCase()}</div>
        <div class="who"><b>${f.from}</b><small>${f.live ? html`<span class="live">● Updates by itself</span> · ` : "From a file · "}${plural(f.items.length, "pick")} · ${agoText(f.at)}</small></div>
        <button type="button" class="has-i only danger rm" aria-label=${`Remove ${f.from}`} title=${`Remove ${f.from}`} onClick=${() => remove(f)}><${Icon} name="trash" /></button>
      </div>`;
    })}
  </div>`;
}

export default function FriendsView({ nav }) {
  const friends = useStore(s => s.friends);
  const myIds = useStore(s => s.myIds);
  const libReady = useStore(s => s.library.anime.loaded);
  const shows = useStore(s => s.library.anime.shows);
  const [hidden, setHidden] = useState(readHidden);
  const [sub, setSub] = useState(() => ls.get("fsub") === "compare" ? "compare" : "picks");
  const [q, setQ] = useState("");
  const [who, setWho] = useState("");
  const [adding, setAdding] = useState(() => new Set());

  useEffect(() => {
    loadFriends(); loadIds();
    if (!store.library.anime.loaded) load("anime").catch(() => {});
  }, []);
  const index = useMemo(() => mineIndex([...shows.values()]), [shows]);

  if (!friends) return html`<p class="empty" id="friends">Loading your friends…</p>`;

  const groups = friendGroups(friends, hidden);
  const shown = friends.filter(f => !hidden.has(f.from)).length;
  const have = m => !!((m.id && myIds?.has(m.id)) || mineFor(m, index));
  const add = async m => {
    setAdding(a => new Set(a).add(m.name));
    const c = await act(api.createShow({ type: "anime", media_id: m.id || undefined, title: m.name }));
    setAdding(a => { const n = new Set(a); n.delete(m.name); return n; });
    if (c) loadIds();
  };
  const card = (m, by) => html`<${PickCard} key=${m.id || m.name} m=${m} by=${by} have=${have(m)} busy=${adding.has(m.name)} onAdd=${add} />`;
  const pick = k => { setSub(k); ls.set("fsub", k); };

  let body;
  if (sub === "picks") {
    const needle = q.trim().toLowerCase();
    const cards = groups.filter(g => g.m.name.toLowerCase().includes(needle));
    body = html`<input type="search" class="fsearch" placeholder="Search friends' picks…" aria-label="Search friends' picks" value=${q} onInput=${e => setQ(e.currentTarget.value)} />
      <ul class="fgrid">${cards.length ? cards.map(g => card(g.m, g.by))
        : html`<div class="empty">${friends.length ? (hidden.size >= friends.length ? "All your friends are switched off above." : "Nothing here.")
          : "No picks yet. Ask a friend for their share code and add it above."}</div>`}</ul>`;
  } else if (!friends.length) {
    body = html`<div class="empty">Add a friend first, then you can see what you have in common.</div>`;
  } else if (!libReady) {
    body = html`<div class="empty">Loading your list…</div>`;
  } else {
    const F = friends.find(f => f.from === who) || friends[0];
    const { both, onList, notYet, onlyMine } = compare(F, index);
    const sec = (title, cards) => cards.length ? html`<h3 class="cmphead">${title}<span>${cards.length}</span></h3><ul class="fgrid">${cards}</ul>` : null;
    body = html`<div class="fbar"><span class="sub">Compare with</span>
        ${friends.map(f => html`<button type="button" key=${f.from} class=${f.from === F.from ? "on" : ""} aria-pressed=${String(f.from === F.from)} onClick=${() => setWho(f.from)}>${f.from}</button>`)}</div>
      <p class="sub">You and ${F.from} both recommend ${plural(both.length, "show")}.</p>
      ${sec("You both recommend", both.map(([m, s]) => html`<${CmpCard} key=${s.id} m=${m} show=${s} note=${`You ${rate(s.rating)} · ${F.from} ${rate(m.rating)}`} />`))}
      ${sec(`${F.from} recommends, already on your list`, onList.map(([m, s]) => html`<${CmpCard} key=${s.id} m=${m} show=${s} note=${`${STATUS_LABELS.anime[s.status] || s.status} · ${F.from} ${rate(m.rating)}`} />`))}
      ${sec(`${F.from} recommends, not on your list yet`, notYet.map(m => card(m, [{ who: F.from, rating: m.rating }])))}
      ${sec(`You recommend, ${F.from} hasn't`, onlyMine.map(s => html`<${CmpCard} key=${s.id} m=${null} show=${s} note=${`You ${rate(s.rating)}`} />`))}`;
  }

  return html`<section id="friends">
    <div class="fhead"><h2>Friends</h2><span class="sub">${friends.length ? `${plural(groups.length, "show")} picked by ${shown} of ${plural(friends.length, "friend")}` : ""}</span></div>
    <${FriendsBox} friends=${friends} hidden=${hidden} setHidden=${setHidden} nav=${nav} />
    <${Tabs} id="ftabs" class="ftabs" label="Friends" value=${sub} onChange=${pick} items=${[{ key: "picks", label: "Picks from friends" }, { key: "compare", label: "Compare" }]} />
    ${body}
  </section>`;
}
