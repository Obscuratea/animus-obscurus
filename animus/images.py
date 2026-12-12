"""Image cache in <data>/covers/: AniList covers by media id (<id>.jpg, the 1.x file names) and user-given image URLs
(u-<sha1>, with the content type beside it). Each is downloaded the first time it is shown."""
from __future__ import annotations

import hashlib
import os
import threading
import urllib.request
from urllib.parse import urlparse

from . import anilist, db, media, net, paths  # noqa: F401  (net installs the TLS opener)

UA = "Mozilla/5.0 (X11; Linux x86_64)"
IMAGE_LIMIT = 15_000_000
COVER_QUERY = "query($id:Int){Media(id:$id){id type coverImage{large}}}"
_locks = {}
_locks_lock = threading.Lock()


def covers_dir():
    if not paths.DATA_DIR:
        raise RuntimeError("the data folder isn't set, so covers have nowhere to go")
    d = os.path.join(paths.DATA_DIR, "covers")
    os.makedirs(d, exist_ok=True)
    return d


def _lock(key):
    """One download per file at a time (a page draw asks for the same cover from several cards)."""
    with _locks_lock:
        return _locks.setdefault(key, threading.Lock())


def _write(path, data):
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def download(url):
    """(bytes, content type) of an image URL."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read(IMAGE_LIMIT), r.headers.get_content_type()


def image_for(url):
    """Download a user-supplied image URL once; returns (path, content type)."""
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("cover must be an http(s) URL")
    base = os.path.join(covers_dir(), "u-" + hashlib.sha1(url.encode()).hexdigest())
    with _lock(base):
        if os.path.exists(base) and os.path.exists(base + ".type"):
            with open(base + ".type") as f:
                return base, f.read().strip()
        data, ctype = download(url)
        if not ctype.startswith("image/"):
            raise ValueError("that URL is not an image")
        with open(base + ".type", "w") as f:
            f.write(ctype)
        _write(base, data)
    return base, ctype


def cover_url(media_id):
    """AniList's cover URL for a media id: from the media table, else one lookup (saved for next time)."""
    row = db.conn().execute("SELECT cover_url FROM media WHERE id = ?", (media_id,)).fetchone()
    if row is not None and row["cover_url"]:
        return row["cover_url"]
    node = anilist.gql(COVER_QUERY, {"id": media_id})
    if not node:
        return None
    with db.tx() as c:
        media.upsert_node(c, node)
    return (node.get("coverImage") or {}).get("large")


def cover_for_media(media_id):
    """Path of the cached cover for an AniList id, downloading it first if needed (1.x ensure_image)."""
    path = os.path.join(covers_dir(), f"{int(media_id)}.jpg")
    with _lock(path):
        if not os.path.exists(path):
            url = cover_url(media_id)
            if not url:
                return None
            _write(path, download(url)[0])
    return path


def media_title(media_id):
    row = db.conn().execute("SELECT title_en, title_ro FROM media WHERE id = ?", (media_id,)).fetchone()
    return (row and (row["title_en"] or row["title_ro"])) or ""
