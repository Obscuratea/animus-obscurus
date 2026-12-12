"""Backup, restore, the .xlsx export and bringing in an older Animus folder."""
from __future__ import annotations

import time

from .. import backup, migrate, xlsx
from ..http import ApiError, Response, route

MAX_RESTORE = 200_000_000
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@route("GET", "/api/backup")
def get_backup(req):
    data = backup.make_backup()
    name = f"animus-backup-{time.strftime('%Y-%m-%d')}.zip"
    return Response(200, data, "application/zip",
                    {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@route("POST", "/api/restore")
def post_restore(req):
    if len(req.body) > MAX_RESTORE:
        raise ApiError(400, "that file is too big to be a backup")
    if not req.body:
        raise ApiError(400, "that file isn't an Animus Obscurus backup")
    try:
        return backup.restore(req.body)
    except backup.RestoreError as e:
        raise ApiError(400, str(e))


@route("GET", "/api/export.xlsx")
def get_export(req):
    kind = req.query.get("type", "anime")
    if kind not in ("anime", "manga"):
        raise ApiError(400, "type must be anime or manga")
    data = xlsx.write_export(kind)
    return Response(200, data, XLSX_TYPE,
                    {"Content-Disposition": f'attachment; filename="{xlsx.export_name(kind)}"', "Cache-Control": "no-store"})


@route("POST", "/api/migrate")
def post_migrate(req):
    folder = (req.json() or {}).get("folder")
    if not isinstance(folder, str) or not folder.strip():
        raise ApiError(400, "choose the folder of your older Animus")
    v1 = migrate.folder_for(folder.strip())
    if v1 is None:
        raise ApiError(400, "there's no Animus list in that folder")
    if migrate.already_migrated(v1):
        raise ApiError(409, "that folder was already brought in")
    report = migrate.migrate(v1, record=migrate.retrying_first_start(v1))
    if report["ok"]:
        migrate.wake_resolver()
    return report
