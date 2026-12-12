"""Catalogue endpoints (1.x shapes): /api/random, /api/discover, /api/calendar, /api/find, /api/manga/browse|random."""
from __future__ import annotations

from .. import catalog
from ..http import ApiError, route


def clamp_n(q):
    return max(1, min(12, int(q.get("n", "6"))))


@route("GET", "/api/random")
def random_(req):
    kind = req.query.get("kind", "anything")
    if kind not in catalog.RANDOM_KINDS:
        raise ApiError(400, "bad request")
    return {"shows": catalog.random_picks(kind, clamp_n(req.query))}


@route("GET", "/api/discover")
def discover(req):
    season = req.query.get("season", "").upper()
    try:
        year = int(req.query.get("year", "0"))
    except ValueError:
        raise ApiError(400, "bad season")
    if season not in catalog.SEASONS or not 1960 <= year <= 2100:
        raise ApiError(400, "bad season")
    return catalog.discover(season, year)


@route("GET", "/api/calendar")
def calendar(req):
    try:
        start, days = int(req.query.get("start", "0")), int(req.query.get("days", "7"))
    except ValueError:
        raise ApiError(400, "bad range")
    if not 1_000_000_000 < start < 4_000_000_000 or not 1 <= days <= 8:
        raise ApiError(400, "bad range")
    return catalog.calendar(start, days)


@route("GET", "/api/find")
def find(req):
    kind = req.query.get("kind", "")
    if kind not in ("anime", "manga"):
        raise ApiError(400, "bad request")
    return catalog.find_titles(kind, req.query.get("q", ""))


@route("GET", "/api/manga/browse")
def manga_browse(req):
    q = req.query
    sort, origin, genre = q.get("sort", "trending"), q.get("origin", ""), q.get("genre", "")
    if sort not in catalog.MANGA_SORTS or origin not in catalog.MANGA_ORIGINS | {""} or genre not in catalog.MANGA_GENRES + [""]:
        raise ApiError(400, "bad request")
    page = max(1, min(40, int(q.get("page", "1"))))
    return catalog.manga_browse(sort, origin, genre, q.get("search", "").strip()[:80], page)


@route("GET", "/api/manga/random")
def manga_random(req):
    kind = req.query.get("kind", "anything")
    if kind not in catalog.MANGA_RANDOM:
        raise ApiError(400, "bad request")
    return {"shows": catalog.manga_random(kind, clamp_n(req.query))}
