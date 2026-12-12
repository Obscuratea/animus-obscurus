"""The user's settings (one JSON value per key in the settings table), with the 1.x checks on what the page may save."""
from __future__ import annotations

from urllib.parse import urlparse

from . import db

DEFAULTS = {"search": ""}   # no streaming site until the user picks one (gear → Streaming site)
SECRET = ("relay_key",)     # the relay password never goes to the page
LOOKS = ("paper", "neon", "retro")
LAYOUTS = ("wide", "full")
TITLE_LANGS = ("en", "ro", "jp")


def get_settings():
    """Every saved setting (1.x settings.json shape), without the relay password."""
    out = dict(DEFAULTS)
    for row in db.conn().execute("SELECT key, value FROM settings"):
        if row["key"] not in SECRET:
            out[row["key"]] = db.jget(row["value"])
    return out


def site_url(v):
    v = str(v).strip()
    if v and urlparse(v).scheme not in ("http", "https"):
        raise ValueError("the site must be an http(s) address")
    return v


def clean_theme(t):
    """{title, h, s} picked from a cover (plus the cover as `art` when it is one of ours), or None for the default look."""
    if not t:
        return None
    if not isinstance(t, dict):
        raise ValueError("bad theme")
    try:
        out = {"title": str(t["title"])[:200], "h": float(t["h"]) % 360, "s": min(max(float(t["s"]), 0), 100)}
    except (KeyError, TypeError):
        raise ValueError("bad theme")
    if out["h"] != out["h"] or out["s"] != out["s"]:   # NaN
        raise ValueError("bad theme")
    if str(t.get("art", "")).startswith("/api/"):
        out["art"] = str(t["art"])[:1000]
    return out


def clean(body):
    """The keys of a PUT /api/settings body, checked like 1.x. Raises ValueError with a plain message."""
    if not isinstance(body, dict):
        raise ValueError("bad request")
    out = {}
    if "search" in body:
        out["search"] = site_url(body["search"])
    if "msearch" in body:   # the manga site's search page ({q} for the title)
        out["msearch"] = site_url(body["msearch"])
    if "me" in body:
        out["me"] = str(body["me"]).strip()[:40]
    if "autoupdate" in body:
        out["autoupdate"] = bool(body["autoupdate"])
    if "theme" in body:
        out["theme"] = clean_theme(body["theme"])
    if "look" in body:   # a special look, or "" for the default
        out["look"] = body["look"] if body["look"] in LOOKS else ""
    if "lookPick" in body:
        out["lookPick"] = bool(body["lookPick"])
    if "layout" in body:   # card size; 1.x's old "compact" is wide
        out["layout"] = body["layout"] if body["layout"] in LAYOUTS else "wide"
    if "titleLang" in body:
        out["titleLang"] = body["titleLang"] if body["titleLang"] in TITLE_LANGS else "en"
    return out


def put_settings(body):
    """Save the keys present in `body` (others are kept). A new name is sent to friends with the shared list."""
    vals = clean(body)
    with db.tx() as c:
        for k, v in vals.items():
            c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (k, db.jdump(v)))
    if "me" in vals:
        from . import friends
        friends.wake()
    return {"ok": True}
