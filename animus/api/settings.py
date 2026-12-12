"""GET/PUT /api/settings (1.x keys and checks; layout and titleLang are saved too)."""
from __future__ import annotations

from .. import settings
from ..http import ApiError, route


@route("GET", "/api/settings")
def get(req):
    return settings.get_settings()


@route("PUT", "/api/settings")
def put(req):
    try:
        return settings.put_settings(req.json())
    except ValueError as e:
        raise ApiError(400, str(e))
