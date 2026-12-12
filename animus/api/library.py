"""Library endpoints: the list, shows, entries, progress, undo, events and saved AniList data (api.md "Library")."""
from __future__ import annotations

from .. import anilist, db, library, ratings
from ..http import ApiError, route
from ..media import info_stale, upsert_info
from .system import resolve_state


def _body(req):
    body = req.json()
    if not isinstance(body, dict):
        raise ApiError(400, "bad request")
    return body


def _type(v):
    if v not in library.TYPES:
        raise ApiError(400, "Type must be anime or manga.")
    return v


@route("GET", "/api/library")
def get_library(req):
    out = library.list_shows(_type(req.query.get("type", "anime")))
    out["resolve"] = resolve_state()
    return out


@route("GET", "/api/ids")
def get_ids(req):
    return library.all_ids()


@route("POST", "/api/shows")
def post_show(req):
    b = _body(req)
    return library.create_show(_type(b.get("type")), b.get("media_id"), b.get("title"))


@route("PATCH", "/api/shows/<int:id>")
def patch_show(req):
    return library.update_show(req.params["id"], _body(req))


@route("DELETE", "/api/shows/<int:id>")
def delete_show(req):
    return library.remove_show(req.params["id"])


@route("POST", "/api/shows/<int:id>/merge")
def merge(req):
    b = _body(req)
    if "from" not in b:
        raise ApiError(400, "Say which show to merge in.")
    return library.merge_shows(req.params["id"], b["from"])


@route("POST", "/api/progress")
def progress(req):
    b = _body(req)
    show_id = b.get("show_id")
    if isinstance(show_id, bool) or not isinstance(show_id, int):
        raise ApiError(400, "Say which show.")
    return library.set_progress(show_id, b.get("set"))


@route("PATCH", "/api/entries/<int:id>")
def patch_entry(req):
    return library.update_entry(req.params["id"], _body(req))


@route("POST", "/api/entries/<int:id>/move")
def move(req):
    b = _body(req)
    if "to" not in b:
        raise ApiError(400, "Say where to move it.")
    return library.move_entry(req.params["id"], b["to"])


@route("POST", "/api/entries/<int:id>/match")
def match(req):
    b = _body(req)
    return library.match_entry(req.params["id"], media_id=b.get("media_id"), search=b.get("search"),
                               ok=b.get("ok") is True, auto=b.get("auto") is True)


@route("POST", "/api/undo")
def undo(req):
    return library.undo(_body(req).get("event_id"))


@route("GET", "/api/events")
def events(req):
    t = req.query.get("type") or None
    if t is not None:
        _type(t)
    try:
        since = int(req.query.get("since") or 0)
    except ValueError:
        raise ApiError(400, "since must be a time in seconds.")
    return library.list_events(since, t)


@route("GET", "/api/media/<int:id>")
def media(req):
    """Saved AniList data for one entry; info=1 fetches the details now when they are missing or stale."""
    mid = req.params["id"]
    row = db.conn().execute("SELECT * FROM media WHERE id = ?", (mid,)).fetchone()
    if req.query.get("info") == "1" and (row is None or (row["type"] == "ANIME" and info_stale(row))):
        try:
            node = anilist.gql(anilist.INFO_QUERY, {"id": mid})
        except Exception as e:
            if row is None:
                if getattr(e, "code", None) == 404:
                    raise ApiError(404, "AniList doesn't know that one.")
                raise
            node = None   # AniList down: what's saved is still worth showing
        if node:
            with db.tx() as c:
                upsert_info(c, node)
            ratings.want_rating(mid)
    out = library.get_media_json(mid)
    if out is None:
        raise ApiError(404, "AniList doesn't know that one.")
    return out
