"""Friends' recommendations: the recs file (export/import, format unchanged from 1.x), the friends table, and live
sharing through the relay (relay/worker.js): my recommendations are pushed, friends' lists are read by their code."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import anilist, db, net

RELAY_DEFAULT = "https://animus-relay.joshua-waguespack10.workers.dev"   # ANIMUS_RELAY or the setting "relay" override it
RELAY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,40}$")
MAX_ITEMS = 300
relay_state = {"err": "", "pushed": 0, "hash": "", "wake": threading.Event()}
_thread = [None]


def clean_rating(v):
    """A 1-10 rating as text, or "" for none (the recs file keeps ratings as text)."""
    try:
        n = int(float(str(v).strip()))
    except (ValueError, OverflowError):
        return ""
    return str(n) if 1 <= n <= 10 else ""


# ---- the friends table ----

def list_friends():
    """[{from, at, items, live}] in the order they were added (1.x GET /api/friends)."""
    return [{"from": r["name"], "at": r["at"], "items": db.jget(r["items"], []), "live": bool(r["code"])}
            for r in db.conn().execute("SELECT * FROM friends ORDER BY rowid")]


def remove_friend(name):
    with db.tx() as c:
        c.execute("DELETE FROM friends WHERE name = ?", (str(name),))


# ---- the recs file ----

_cover_misses = set()   # media ids AniList gave no cover for in a background push (asked once per run)


def _cover_lookup(media_id, background=False):
    """The cover URL of a media row that has none yet, saved to the row so later exports don't ask again."""
    if background and media_id in _cover_misses:
        return ""
    try:
        url = anilist.gql("query($id:Int){Media(id:$id){coverImage{large}}}", {"id": media_id},
                          background=background)["coverImage"]["large"] or ""
    except Exception:
        url = ""
    if not url:
        if background:
            _cover_misses.add(media_id)
        return ""
    with db.tx() as c:
        c.execute("UPDATE media SET cover_url = ? WHERE id = ? AND (cover_url IS NULL OR cover_url = '')", (url, media_id))
    return url


def export_recs(background=False):
    """(me, doc): my recommended anime as the 1.x recs file. Title = the show's name, id = its first season.
    `background` (the relay push) uses AniList's background tries for missing covers."""
    me = db.setting("me") or "A friend"
    rows = db.conn().execute(
        "SELECT s.title, s.rating, s.root_media, m.year, m.cover_url FROM shows s LEFT JOIN media m ON m.id = s.root_media "
        "WHERE s.type = 'anime' AND s.rec = 1 ORDER BY s.added_at, s.id").fetchall()
    out = []
    for r in rows:
        mid = r["root_media"]
        cover = (r["cover_url"] or _cover_lookup(mid, background)) if mid else ""
        out.append({"name": r["title"], "id": mid, "year": r["year"], "rating": clean_rating(r["rating"] or ""),
                    "cover": cover})
    return me, {"app": "animus-recs", "v": 1, "from": me, "items": out}


def import_recs(doc, code=None):
    """Keep a friend's list (replacing their earlier one). Everything in it is untrusted text. `code` is the friend's
    live share id, kept so their list can be refreshed later. Returns (who, count)."""
    if not isinstance(doc, dict) or doc.get("app") != "animus-recs" or not isinstance(doc.get("items"), list):
        raise ValueError("that isn't an Animus recommendations file")
    who = str(doc.get("from") or "A friend").strip()[:40] or "A friend"
    items = []
    for m in doc["items"][:MAX_ITEMS]:
        if not isinstance(m, dict):
            continue
        name = str(m.get("name", "")).strip()[:200]
        if not name:
            continue
        cover = str(m.get("cover") or "")
        items.append({"name": name,
                      "id": m["id"] if isinstance(m.get("id"), int) and not isinstance(m.get("id"), bool) else None,
                      "year": m["year"] if isinstance(m.get("year"), int) and not isinstance(m.get("year"), bool) else None,
                      "rating": clean_rating(m.get("rating", "")),
                      "cover": cover if urlparse(cover).scheme in ("http", "https") else ""})
    with db.tx() as c:
        c.execute("DELETE FROM friends WHERE name = ?", (who,))   # NOCASE: "sam" and "Sam" are the same friend
        if code:
            c.execute("DELETE FROM friends WHERE code = ?", (code,))   # the same person under a new name
        c.execute("INSERT INTO friends(name, at, code, items) VALUES(?, ?, ?, ?)",
                  (who, int(time.time()), code or None, db.jdump(items)))
    return who, len(items)


# ---- live sharing (relay) ----

def relay_url():
    return (os.environ.get("ANIMUS_RELAY") or db.setting("relay") or RELAY_DEFAULT).rstrip("/")


def relay_call(method, rid, body=None, key=None):
    url = relay_url()
    if not url:
        raise ValueError("live sharing isn't switched on in this version yet")
    headers = {"User-Agent": "animus-obscurus", "Content-Type": "application/json"}
    if key:
        headers["X-Key"] = key
    req = urllib.request.Request(f"{url}/r/{rid}", data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read(1_000_000)
    except urllib.error.HTTPError as e:
        e.close()
        raise ValueError({404: "nobody is sharing with that code (they may have turned it off)",
                          403: "the sharing service refused this", 413: "your list is too big to share"}
                         .get(e.code, f"the sharing service answered {e.code}"))
    except (urllib.error.URLError, OSError) as e:
        print("sharing service unreachable:", repr(e))
        raise ValueError(f"couldn't reach the sharing service: {net.why_unreachable(e)}")


def parse_code(text):
    rid = re.sub(r"\s+", "", str(text))
    rid = rid[7:] if rid.lower().startswith("animus:") else rid
    if not RELAY_ID_RE.match(rid):
        raise ValueError("that doesn't look like an Animus share code")
    return rid


def relay_status():
    share, rid = db.setting("share"), db.setting("relay_id")
    return {"ready": bool(relay_url()), "sharing": bool(share), "me": db.setting("me", ""),
            "code": "animus:" + rid if share and rid else "", "error": relay_state["err"], "pushed": relay_state["pushed"]}


def relay_push(force=False, background=False):
    """Send my recommendations when they changed (or once a day, so the relay keeps them). `background`: the relay loop
    (missing covers use AniList's background tries); a push for a click on the page doesn't wait on those."""
    if not db.setting("share") or not db.setting("relay_id"):
        return False
    _, doc = export_recs(background=background)
    body = json.dumps(doc, separators=(",", ":")).encode()
    h = hashlib.sha256(body).hexdigest()
    if not force and h == relay_state["hash"] and time.time() - relay_state["pushed"] < 86400:
        return False
    relay_call("PUT", db.setting("relay_id"), body, db.setting("relay_key"))
    relay_state.update(hash=h, pushed=time.time(), err="")
    return True


def _forget_code():
    with db.tx() as c:
        c.execute("DELETE FROM settings WHERE key IN ('relay_id', 'relay_key')")


def relay_set_sharing(on, reset=False):
    rid, key = db.setting("relay_id"), db.setting("relay_key")
    if (not on or reset) and rid:
        try:
            relay_call("DELETE", rid, key=key)
        except ValueError:
            pass   # already gone, or unreachable: forgetting the code here is what matters
        _forget_code()
        rid = None
    if on:
        if not db.setting("me"):
            raise ValueError("set your name first, so friends can see who is sharing")
        if not rid:
            with db.tx() as c:
                for k, v in (("relay_id", secrets.token_urlsafe(16)), ("relay_key", secrets.token_urlsafe(24))):
                    c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (k, db.jdump(v)))
    db.put_setting("share", bool(on))
    if on:
        try:
            relay_push(force=True)
        except ValueError:
            db.put_setting("share", False)
            raise


def relay_follow(code_text):
    rid = parse_code(code_text)
    if rid == db.setting("relay_id"):
        raise ValueError("that's your own code")
    try:
        doc = json.loads(relay_call("GET", rid))
    except ValueError as e:
        if isinstance(e, json.JSONDecodeError):
            raise ValueError("that isn't an Animus recommendations file")
        raise
    return import_recs(doc, rid)


def relay_refresh():
    """Re-read every friend that was added by code. Returns (how many updated, problems)."""
    done, problems = 0, []
    for r in db.conn().execute("SELECT name, code FROM friends WHERE code IS NOT NULL AND code != '' ORDER BY rowid").fetchall():
        try:
            import_recs(json.loads(relay_call("GET", r["code"])), r["code"])
            done += 1
        except ValueError as e:
            problems.append(f"{r['name']}: {e}")
    return done, problems


def wake():
    """Something shared changed (recommendations, my name): push soon."""
    relay_state["wake"].set()


def relay_loop():
    relay_state["wake"].set()
    last_pull = 0
    while True:
        woke = relay_state["wake"].wait(1800)
        if woke:
            time.sleep(15)   # let a burst of edits settle
            relay_state["wake"].clear()
        if not relay_url():
            continue
        try:
            relay_push(background=True)
            if time.time() - last_pull > 3 * 3600:
                last_pull = time.time()
                relay_refresh()
        except Exception as e:
            relay_state["err"] = str(e)


def start_background():
    if _thread[0] is None:
        _thread[0] = threading.Thread(target=relay_loop, daemon=True, name="relay")
        _thread[0].start()
