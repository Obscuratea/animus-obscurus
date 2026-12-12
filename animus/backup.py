"""Backup zip (animus.db + about.txt) and restore from a 2.0 backup or a 1.x one (which is migrated)."""
from __future__ import annotations

import io
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile

from . import VERSION, db, migrate

MAX_DB = 2_000_000_000
V1_FILES = (migrate.ANIME_SHEET, migrate.MANGA_SHEET, "settings.json", "friends.json")


class RestoreError(ValueError):
    """A plain sentence for the page."""


def _copy_db(src, dst_path):
    """A consistent copy of the open database `src` into a new file."""
    if os.path.exists(dst_path):
        os.remove(dst_path)
    dst = sqlite3.connect(dst_path)
    try:
        with db.write_lock:
            src.backup(dst)
    finally:
        dst.close()


def make_backup():
    """The backup zip as bytes: a copy of animus.db plus about.txt."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "animus.db")
        _copy_db(db.conn(), path)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(path, "animus.db")
            z.writestr("about.txt", f"Animus Obscurus {VERSION} backup, {time.strftime('%Y-%m-%d %H:%M')}\n")
    return buf.getvalue()


def _check_v2(path):
    try:
        c = sqlite3.connect(path)
        try:
            ver = c.execute("PRAGMA user_version").fetchone()[0]
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            ok = c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            c.close()
    except sqlite3.DatabaseError:
        raise RestoreError("that file isn't an Animus Obscurus backup")
    if not ok or not {"shows", "entries", "media", "events", "settings"} <= tables or ver < 1:
        raise RestoreError("that file isn't an Animus Obscurus backup")
    if ver > db.SCHEMA_VERSION:
        raise RestoreError("that backup is from a newer Animus Obscurus; update first")


def _from_v1(z, tmp):
    """A 1.x backup: lay its files out like a 1.x data folder and migrate them into a new database file."""
    folder = os.path.join(tmp, "v1")
    os.makedirs(folder)
    names = set(z.namelist())
    for n in V1_FILES:
        if n in names:
            with open(os.path.join(folder, n), "wb") as f:
                f.write(z.read(n))
    path = os.path.join(tmp, "restored.db")
    c = sqlite3.connect(path, isolation_level=None)
    c.row_factory = sqlite3.Row
    try:
        c.executescript(db.SCHEMA)
        c.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION}")
        c.execute("INSERT OR IGNORE INTO meta(key, value) VALUES('created_at', ?)", (db.jdump(int(time.time())),))
        report = migrate.migrate(folder, conn=c, data_dir=None, rename=False)
    finally:
        c.close()
    if not report["ok"]:
        raise RestoreError(f"that 1.x backup couldn't be read: {report['error']}")
    report["from"] = "a 1.x backup"
    c = sqlite3.connect(path)
    try:
        c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('migration_report', ?)", (db.jdump(report),))
        c.commit()
    finally:
        c.close()
    return path, report


def restore(zip_bytes):
    """Replace the library with a backup. The current database is kept as animus.db.before-restore."""
    try:
        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        raise RestoreError("that file isn't an Animus Obscurus backup")
    with z, tempfile.TemporaryDirectory() as tmp:
        names = set(z.namelist())
        report = None
        if "animus.db" in names:
            if z.getinfo("animus.db").file_size > MAX_DB:
                raise RestoreError("that backup is too big")
            path = os.path.join(tmp, "restored.db")
            with z.open("animus.db") as src, open(path, "wb") as dst:
                shutil.copyfileobj(src, dst)
            _check_v2(path)
        elif migrate.ANIME_SHEET in names:
            path, report = _from_v1(z, tmp)
        else:
            raise RestoreError("that file isn't an Animus Obscurus backup")
        live = db.conn()
        with db.write_lock:
            _copy_db(live, db.path() + ".before-restore")
            src = sqlite3.connect(path)
            try:
                src.backup(live)
            finally:
                src.close()
            db.replaced()   # a resolver pass that began before this can't write into the restored list
    count = live.execute("SELECT COUNT(*) FROM shows WHERE type = 'anime'").fetchone()[0]
    manga = live.execute("SELECT COUNT(*) FROM shows WHERE type = 'manga'").fetchone()[0]
    migrate.wake_resolver()
    return {"ok": True, "count": count, "manga": manga, "migration": report}
