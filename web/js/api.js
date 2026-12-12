// One function per server endpoint (docs/v2/api.md § Endpoints). Each throws Error(message) when the server answers {error}.
// Download links (export, backup, recs file) and image URLs are plain URL builders: the page navigates to them or uses them as src.

async function req(method, path, body, raw) {
  const opt = { method, headers: {} };
  if (body !== undefined) {
    if (raw) opt.body = body;
    else {
      opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json";
      if (new Blob([opt.body]).size < 60000) opt.keepalive = true;   // a save sent as the page closes (notes) still arrives; the cap is in bytes
    }
  }
  let r;
  try { r = await fetch(path, opt); }
  catch { throw new Error("Can't reach Animus. Is it still running?"); }
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!r.ok) throw new Error((data && data.error) || `The server answered ${r.status}`);
  return data;
}
const qs = o => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o || {})) if (v !== undefined && v !== null && v !== "") p.set(k, v);
  const s = p.toString();
  return s ? "?" + s : "";
};
const get = (path, q) => req("GET", path + qs(q));

// ---- library
export const library = type => get("/api/library", { type });
export const status = () => get("/api/status");
export const ids = () => get("/api/ids");
export const createShow = ({ type, media_id, title }) => req("POST", "/api/shows", { type, media_id, title });
export const updateShow = (id, fields) => req("PATCH", `/api/shows/${id}`, fields);
export const removeShow = id => req("DELETE", `/api/shows/${id}`);
export const mergeShows = (intoId, fromId) => req("POST", `/api/shows/${intoId}/merge`, { from: fromId });
export const progress = (showId, sets) => req("POST", "/api/progress", { show_id: showId, set: sets });
export const updateEntry = (id, fields) => req("PATCH", `/api/entries/${id}`, fields);
export const moveEntry = (id, to) => req("POST", `/api/entries/${id}/move`, { to });
export const matchEntry = (id, body) => req("POST", `/api/entries/${id}/match`, body);   // {media_id} | {search} | {ok: true} | {auto: true}
export const undo = eventId => req("POST", "/api/undo", eventId ? { event_id: eventId } : {});
export const events = ({ since, type } = {}) => get("/api/events", { since, type });
export const media = (id, { info } = {}) => get(`/api/media/${id}`, { info: info ? 1 : undefined });
export const importList = (format, text) => req("POST", "/api/import", { format, text });
export const exportUrl = type => "/api/export.xlsx" + qs({ type });
export const migrate = folder => req("POST", "/api/migrate", { folder });

// ---- kept from 1.x
export const settings = () => get("/api/settings");
export const putSettings = body => req("PUT", "/api/settings", body);
export const random = ({ kind, n } = {}) => get("/api/random", { kind, n });
export const discover = ({ season, year } = {}) => get("/api/discover", { season, year });
export const calendar = ({ start, days } = {}) => get("/api/calendar", { start, days });
export const find = ({ kind, q }) => get("/api/find", { kind, q });
export const imgUrl = (url, bust) => url ? "/api/img" + qs({ url, t: bust }) : "";
export const coverUrl = (mediaId, bust) => "/api/cover" + qs({ media: mediaId, t: bust });
export const mascots = () => get("/api/mascots");
export const assetUrl = file => "/assets/" + encodeURIComponent(file);
export const about = () => get("/api/about");
export const update = () => get("/api/update");
export const updateCheck = () => req("POST", "/api/update/check");
export const updateApply = () => req("POST", "/api/update/apply");
export const updateRollback = () => req("POST", "/api/update/rollback");   // {ok}, then the server restarts; 409 {error} with no backup
export const changelog = async () => {
  const r = await fetch("/api/changelog").catch(() => null);
  return r && r.ok ? r.text() : "";
};
export const friends = () => get("/api/friends");
export const removeFriend = from => req("POST", "/api/friends/remove", { from });
export const relay = () => get("/api/relay");
export const relayShare = ({ on, reset } = {}) => req("POST", "/api/relay/share", reset ? { on, reset } : { on });
export const relayFollow = code => req("POST", "/api/relay/follow", { code });
export const relaySync = () => req("POST", "/api/relay/sync", {});
export const recsExportUrl = () => "/api/recs/export";
export const recsImport = text => req("POST", "/api/recs/import", text, true);
export const backupUrl = () => "/api/backup";
export const restore = blob => req("POST", "/api/restore", blob, true);
export const mangaBrowse = ({ sort, origin, genre, search, page } = {}) => get("/api/manga/browse", { sort, origin, genre, search, page });
export const mangaRandom = ({ kind, n } = {}) => get("/api/manga/random", { kind, n });
