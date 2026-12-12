"""Updates (1.x shapes): GET /api/update, POST /api/update/check|apply, and POST /api/update/rollback (new)."""
from __future__ import annotations

from .. import updater
from ..http import ApiError, route


@route("GET", "/api/update")
def info(req):
    return updater.update_info()


@route("POST", "/api/update/check")
def check(req):
    updater.check_update()
    return updater.update_info()


@route("POST", "/api/update/apply")
def apply(req):
    try:
        ver = updater.apply_update()
    except updater.Busy as e:
        raise ApiError(409, str(e))
    except Exception as e:
        raise ApiError(400, str(e) or "the update failed")
    updater.restart_soon()
    return {"ok": True, "version": ver}


@route("POST", "/api/update/rollback")
def rollback(req):
    try:
        updater.rollback()
    except (updater.NoBackup, updater.Busy) as e:
        raise ApiError(409, str(e))
    except Exception as e:
        raise ApiError(400, str(e) or "going back failed")
    updater.restart_soon()
    return {"ok": True}
