"""POST /api/import: a MyAnimeList or Anime-Planet export (api.md "Library")."""
from __future__ import annotations

from .. import imports
from ..http import ApiError, route

MAX_IMPORT = 50_000_000


@route("POST", "/api/import")
def post_import(req):
    if len(req.body) > MAX_IMPORT:
        raise ApiError(400, "that file is too big to be an export")
    b = req.json()
    if not isinstance(b, dict):
        raise ApiError(400, "bad request")
    return imports.import_list(b.get("format"), b.get("text"))
