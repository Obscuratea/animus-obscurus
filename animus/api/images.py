"""Images: GET /api/cover?media=<id> (AniList covers, cached) and GET /api/img?url= (any image URL, cached)."""
from __future__ import annotations

from .. import images
from ..http import error, image_response, route


@route("GET", "/api/cover")
def cover(req):
    try:
        media_id = int(req.query.get("media", ""))
    except ValueError:
        return error(404, "no cover")
    try:
        path = images.cover_for_media(media_id)
    except Exception:
        return error(404, "cover unavailable")
    if not path:
        return error(404, "no cover")
    with open(path, "rb") as f:
        data = f.read()
    match = images.media_title(media_id).encode("ascii", "replace").decode()
    return image_response(req, data, "image/jpeg", {"X-Match": match} if match else None)


@route("GET", "/api/img")
def img(req):
    try:
        path, ctype = images.image_for(req.query.get("url", ""))
    except Exception as e:
        return error(404, str(e) or "image unavailable")
    with open(path, "rb") as f:
        data = f.read()
    return image_response(req, data, ctype)
