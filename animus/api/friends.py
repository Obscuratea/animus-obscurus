"""Friends and sharing (1.x shapes): /api/friends, /api/friends/remove, /api/relay*, /api/recs/export|import."""
from __future__ import annotations

import json
import re

from .. import friends
from ..http import ApiError, Response, route

RECS_LIMIT = 5_000_000


def plain(fn):
    """1.x answered every failure here with 400 and the message itself."""
    try:
        return fn()
    except ApiError:
        raise
    except Exception as e:
        raise ApiError(400, str(e) or "bad request")


@route("GET", "/api/friends")
def list_(req):
    return friends.list_friends()


@route("POST", "/api/friends/remove")
def remove(req):
    if len(req.body) > RECS_LIMIT:
        raise ApiError(400, "that file is too big")
    body = req.json()
    plain(lambda: friends.remove_friend(str(body.get("from", ""))))
    return {"ok": True}


@route("GET", "/api/relay")
def relay(req):
    return friends.relay_status()


@route("POST", "/api/relay/share")
def share(req):
    body = req.json()
    plain(lambda: friends.relay_set_sharing(bool(body.get("on")), bool(body.get("reset"))))
    return friends.relay_status()


@route("POST", "/api/relay/follow")
def follow(req):
    body = req.json()
    who, count = plain(lambda: friends.relay_follow(body.get("code", "")))
    return {"from": who, "count": count}


@route("POST", "/api/relay/sync")
def sync(req):
    def go():
        friends.relay_push()
        return friends.relay_refresh()
    done, problems = plain(go)
    return {"updated": done, "problems": problems}


@route("GET", "/api/recs/export")
def export(req):
    me, doc = friends.export_recs()
    data = json.dumps(doc, indent=1).encode()
    safe = re.sub(r"[^\w-]+", "-", me, flags=re.ASCII).strip("-") or "friend"   # a header must stay ASCII
    return Response(200, data, "application/json",
                    {"Content-Disposition": f'attachment; filename="animus-recs-{safe}.json"', "Cache-Control": "no-store"})


@route("POST", "/api/recs/import")
def import_(req):
    if len(req.body) > RECS_LIMIT:
        raise ApiError(400, "that file is too big")

    def go():
        return friends.import_recs(json.loads(req.body or b"null"))
    who, count = plain(go)
    return {"from": who, "count": count}
