// Watch and read links (1.x watchUrl / toTemplate / site search).
// A link template has {ep} where the episode or chapter number goes; it is made from a pasted link.

// Miruro ids are opaque (/watch/<id>/<slug>?ep=<n>); links saved from it before templates still work.
const MIRURO_RE = /^(https?:\/\/[^/]+)\/(?:watch|info)\/([^/?#]+)(?:\/([^/?#]+))?/i;

export function watchUrl(template, n) {
  const link = template || "";
  if (link.includes("{ep}")) return link.split("{ep}").join(n);
  const m = /miruro/i.test(link) && MIRURO_RE.exec(link);
  return m ? `${m[1]}/watch/${m[2]}${m[3] ? "/" + m[3] : ""}?ep=${n}` : link;
}

// Turn a pasted link for episode `n` into a template, or null if the number isn't in it.
// Only the path and query are searched; a number inside a longer number doesn't count;
// a number labelled ep / episode / episodes / e (then - _ = / or space) wins, else the last one.
export function toTemplate(url, n) {
  if (url.includes("{ep}")) return url;
  const origin = /^https?:\/\/[^/]*/i.exec(url);
  if (!origin) return null;
  const o = origin[0], rest = url.slice(o.length), s = String(n), hits = [];
  for (let i = rest.indexOf(s); i >= 0; i = rest.indexOf(s, i + 1))
    if (!/\d/.test(rest[i - 1] || "") && !/\d/.test(rest[i + s.length] || "")) hits.push(i);
  if (!hits.length) return null;
  const labelled = hits.filter(i => /(ep(isodes?)?|e)[-_=/ ]?$/i.test(rest.slice(0, i)));
  const at = labelled.length ? labelled[labelled.length - 1] : hits[hits.length - 1];
  return o + rest.slice(0, at) + "{ep}" + rest.slice(at + s.length);
}

// The streaming (or manga) site's search page with {q} swapped for the title; "" when no site is set.
export function siteSearch(site, q) {
  return site ? site.split("{q}").join(encodeURIComponent(q)) : "";
}
