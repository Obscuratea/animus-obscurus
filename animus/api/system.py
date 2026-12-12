"""App-level endpoints: version, status, changelog, mascots, and the static files (the page and assets/)."""
from __future__ import annotations

import importlib
import importlib.util
import mimetypes
import os
import re

from .. import VERSION, db, paths
from ..http import Response, error, route

ASSETS = os.path.join(paths.APP_ROOT, "assets")
WEB = os.path.join(paths.APP_ROOT, "web")
MASCOT_EXTS = (".png", ".webp", ".gif", ".jpg", ".jpeg")
CHANGELOG_SHOWN = 5
IDLE = {"running": False, "phase": "", "done": 0, "total": 0, "error": ""}
NO_PAGE = (b"<!DOCTYPE html><meta charset=utf-8><title>Animus Obscurus</title>"
           b"<p>The page isn't installed yet (web/index.html is missing).</p>")
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html",
         ".svg": "image/svg+xml", ".json": "application/json", ".woff2": "font/woff2", ".woff": "font/woff"}


def resolve_state():
    """The resolver's progress (Resolve shape), or idle when there is no resolver yet."""
    if importlib.util.find_spec("animus.resolver") is None:
        return dict(IDLE)
    st = getattr(importlib.import_module("animus.resolver"), "resolve_state", None) or IDLE
    return {k: st.get(k, IDLE[k]) for k in IDLE}


@route("GET", "/api/about")
def about(req):
    return {"version": VERSION}


@route("GET", "/api/status")
def status(req):
    has_shows = db.conn().execute("SELECT 1 FROM shows LIMIT 1").fetchone() is not None
    return {"version": VERSION, "resolve": resolve_state(), "migration": db.meta("migration_report"),
            "has_shows": has_shows, "data_dir": paths.DATA_DIR}


def changelog_file():
    for name in ("CHANGELOG.md", "CHANGELOG.txt"):
        path = os.path.join(paths.APP_ROOT, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return f.read()
    return None


def changelog_text():
    """The file keeps every release; the "What's new" window only gets the newest few."""
    full = changelog_file()
    if not full:
        return full
    parts = re.split(r"(?m)^(?=## )", full)   # the title, then one chunk per release
    return "".join(parts[:1 + CHANGELOG_SHOWN])


@route("GET", "/api/changelog")
def changelog(req):
    text = changelog_text()
    if not text:
        return error(404, "no changelog")
    return Response(200, text.encode("utf-8"), "text/plain; charset=utf-8", {"Cache-Control": "no-store"})


@route("GET", "/api/mascots")
def mascots(req):
    # Every image in assets/ is a mascot; the page picks one at random per load.
    files = sorted(f for f in (os.listdir(ASSETS) if os.path.isdir(ASSETS) else []) if f.lower().endswith(MASCOT_EXTS))
    if not files and os.path.exists(os.path.join(ASSETS, "mascot.svg")):
        files = ["mascot.svg"]
    return files


def file_response(path, ctype):
    with open(path, "rb") as f:
        return Response(200, f.read(), ctype, {"Cache-Control": "no-cache"})


@route("GET", "/assets/<path:name>")
def asset(req):
    name = os.path.basename(req.params["name"])   # only the file name: nothing outside assets/
    ctype = mimetypes.guess_type(name)[0] or ""
    path = os.path.join(ASSETS, name)
    if not ctype.startswith("image/") or not os.path.isfile(path):
        return error(404, "not found")
    return file_response(path, ctype)


def web_file(rel):
    """A file under web/, or a 404; paths that leave web/ are refused."""
    root = os.path.realpath(WEB)
    path = os.path.realpath(os.path.join(root, rel))
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        return None
    return path


def ctype_for(path):
    ext = os.path.splitext(path)[1].lower()
    ctype = TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype in ("application/json", "image/svg+xml"):
        ctype += "; charset=utf-8"
    return ctype


@route("GET", "/")
@route("GET", "/index.html")
def index(req):
    path = web_file("index.html")
    if not path:
        return Response(404, NO_PAGE, "text/html; charset=utf-8", {"Cache-Control": "no-store"})
    return file_response(path, "text/html; charset=utf-8")


@route("GET", "/web/<path:rest>")
def web(req):
    path = web_file(req.params["rest"])
    if not path:
        return error(404, "not found")
    return file_response(path, ctype_for(path))
