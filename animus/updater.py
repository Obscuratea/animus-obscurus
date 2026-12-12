"""Self-update from GitHub Releases, whole app at once (design.md § Updates). The download, checksum and unpack
helpers live in server.py (the 1.x -> 2.0 bootstrap needs them without this package) and are loaded from there.
Only the app files are swapped; the data folder is never touched."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import threading
import time

from . import VERSION, db, paths

UPDATE_EVERY = 24 * 3600
update_lock = threading.Lock()
swap_lock = threading.Lock()   # one apply or rollback at a time: they share .update-new and .update-backup
update_state = {"at": 0, "latest": "", "notes": "", "zip": "", "sha": "", "error": ""}
RESTART = False
RESTART_PENDING = [False]   # an apply or rollback is done and the restart is on its way: refuse another one
_boot = [None]
BOOT_FILE = os.path.join(paths.APP_ROOT, "server.py")   # this copy's own server.py
_thread = [None]


class NoBackup(Exception):
    """There is no .update-backup to go back to."""


class Busy(Exception):
    """Another apply or rollback is running."""


def _one_at_a_time(fn):
    """One apply or rollback at a time. With restart=True (the page's buttons), a successful one also starts the
    restart, and every later one is refused until then, so a second click can't replace .update-backup."""
    def run(*a, restart=False, **kw):
        if not swap_lock.acquire(blocking=False):
            raise Busy("An update is already running.")
        try:
            if RESTART_PENDING[0]:
                raise Busy("Animus is restarting for the update. Reload the page in a moment.")
            out = fn(*a, **kw)
            if restart:
                RESTART_PENDING[0] = True
                restart_soon()
            return out
        finally:
            swap_lock.release()
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


def boot():
    """server.py's shared update helpers (loaded from the app folder; `import server` fails when it runs as __main__)."""
    if _boot[0] is None:
        spec = importlib.util.spec_from_file_location("animus_server_boot", BOOT_FILE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _boot[0] = mod
    return _boot[0]


def check_update():
    """Ask GitHub for the newest release. Needs no login; a private or missing repo just means no update."""
    b = boot()
    with update_lock:
        st = update_state
        st["at"] = time.time()
        try:
            rel = b.latest_release()
            st.update(error="", **rel)
        except Exception as e:
            st.update(latest="", zip="", sha="", error=b.release_error(e))
        return st


def update_info():
    st = update_state
    avail = bool(st["latest"] and st["zip"] and boot().vtuple(st["latest"]) > boot().vtuple(VERSION))
    return {"current": VERSION, "latest": st["latest"], "available": avail, "notes": st["notes"] if avail else "",
            "auto": db.setting("autoupdate", True), "checked": int(st["at"]), "error": st["error"]}


def _move(src, dst):
    os.replace(src, dst)


def _swap(root, names, src_dir, keep_dir):
    """Move each of `names` from root into keep_dir (when present) and from src_dir into root. On any error the
    moves already made are undone and the error is raised again."""
    out, inn = [], []
    try:
        for name in names:
            dst = os.path.join(root, name)
            if os.path.lexists(dst):
                _move(dst, os.path.join(keep_dir, name))
                out.append(name)
            _move(os.path.join(src_dir, name), dst)
            inn.append(name)
    except BaseException:
        for name in reversed(inn):   # put what came in back where it came from
            try:
                os.replace(os.path.join(root, name), os.path.join(src_dir, name))
            except OSError:
                boot().remove(os.path.join(root, name))
        for name in reversed(out):
            os.replace(os.path.join(keep_dir, name), os.path.join(root, name))
        raise


@_one_at_a_time
def apply_update(root=None):
    """Download, verify and install the update, keeping the current app in .update-backup. Returns the new version."""
    b = boot()
    root = root or paths.APP_ROOT
    st = update_state
    if os.path.exists(os.path.join(root, ".git")):
        raise ValueError("this is a git working copy; it is changed with git, not the updater")
    if not update_info()["available"]:
        raise ValueError("no update available")
    try:
        blob = b.download_verified(st)
    except OSError as e:
        raise ValueError(b.release_error(e))
    new = os.path.join(root, ".update-new")
    try:
        b.unpack(blob, new)
        ver = b.staged_version(new)
        if not ver or b.vtuple(ver) <= b.vtuple(VERSION):
            raise ValueError("the update isn't newer than this copy")
        back = os.path.join(root, ".update-backup")
        shutil.rmtree(back, ignore_errors=True)
        os.makedirs(back)
        _swap(root, [n for n in b.APP_ITEMS if os.path.lexists(os.path.join(new, n))], new, back)
    finally:
        shutil.rmtree(new, ignore_errors=True)
    return ver


def has_backup(root=None):
    back = os.path.join(root or paths.APP_ROOT, ".update-backup")
    return any(os.path.lexists(os.path.join(back, n)) for n in boot().APP_ITEMS)


@_one_at_a_time
def rollback(root=None, data_dir=None):
    """Put back the app files saved in .update-backup. Only what is there is restored, so going back to 1.x (whose
    backup has no animus/ or web/) leaves those folders alone; 1.x ignores them."""
    b = boot()
    root = root or paths.APP_ROOT
    back = os.path.join(root, ".update-backup")
    names = [n for n in b.APP_ITEMS if os.path.lexists(os.path.join(back, n))]
    if not names:
        raise NoBackup("There's no older version to go back to.")
    if os.path.exists(os.path.join(root, ".git")):
        raise ValueError("this is a git working copy; it is changed with git, not the updater")
    ver = b.staged_version(back)
    old = os.path.join(root, ".update-new")
    shutil.rmtree(old, ignore_errors=True)
    os.makedirs(old)
    _swap(root, names, back, old)
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(back, ignore_errors=True)
    if ver and b.vtuple(ver) < (2,):   # back to 1.x: it reads the sheets the migration renamed
        dirs = [os.path.join(root, "data"), paths.DATA_DIR if data_dir is None else data_dir]
        restore_v1_sheets(dirs)
        move_db_aside(dirs)


V1_SHEETS = (("Anime Watch List (before 2.0).xlsx", "Anime Watch List.xlsx"),
             ("Manga List (before 2.0).xlsx", "Manga List.xlsx"))
DB_NAME = "animus.db"
DB_ASIDE = "animus.db.before-1.x"
GO_BACK_MARK = "animus.db.go-back"   # the database couldn't move while open (Windows): it moves at the next start
DB_SUFFIXES = ("", "-wal", "-shm")


def _dirs(dirs):
    return list(dict.fromkeys(os.path.abspath(x) for x in dirs if x))


def restore_v1_sheets(dirs):
    """Give the 1.x sheets their names back (only where the original name is free)."""
    for d in _dirs(dirs):
        for renamed, name in V1_SHEETS:
            src, dst = os.path.join(d, renamed), os.path.join(d, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                os.replace(src, dst)


def _move_db(d):
    """animus.db (with its -wal and -shm) -> animus.db.before-1.x in folder d, replacing an older copy. When it is the
    open database, the app keeps using the moved file until it restarts."""
    src, dst = os.path.join(d, DB_NAME), os.path.join(d, DB_ASIDE)
    live = bool(db.path()) and os.path.normcase(os.path.realpath(db.path())) == os.path.normcase(os.path.realpath(src))
    with db.write_lock:
        if live:
            try:
                db.conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
        os.replace(src, dst)
        for suf in DB_SUFFIXES[1:]:
            if os.path.lexists(dst + suf):
                os.remove(dst + suf)
            if os.path.lexists(src + suf):
                os.replace(src + suf, dst + suf)
        if live:
            db.repoint(dst)


def move_db_aside(dirs):
    """Going back to 1.x: 1.x goes on with its sheets, so animus.db is put aside (kept as animus.db.before-1.x) and the
    next 2.0 start brings the list over again from those sheets. Without a 1.x sheet there is nothing to bring over,
    so the database stays."""
    dirs = _dirs(dirs)
    if not any(os.path.isfile(os.path.join(d, V1_SHEETS[0][1])) for d in dirs):
        return
    for d in dirs:
        if not os.path.isfile(os.path.join(d, DB_NAME)):
            continue
        try:
            _move_db(d)
        except OSError as e:
            print("couldn't move animus.db aside now, it moves at the next start:", e, flush=True)
            with open(os.path.join(d, GO_BACK_MARK), "w") as f:
                f.write("move animus.db to animus.db.before-1.x at the next start\n")


def finish_going_back(dirs):
    """At start, before the database opens: finish a move that couldn't happen while the file was open."""
    for d in _dirs(dirs):
        mark = os.path.join(d, GO_BACK_MARK)
        if not os.path.exists(mark):
            continue
        if os.path.isfile(os.path.join(d, DB_NAME)):
            _move_db(d)
        os.remove(mark)


def update_loop():
    while True:
        try:
            if db.setting("autoupdate", True) and time.time() - update_state["at"] > UPDATE_EVERY:
                check_update()
        except Exception as e:
            update_state["error"] = str(e)
        time.sleep(3600)


def start_background():
    if _thread[0] is None:
        _thread[0] = threading.Thread(target=update_loop, daemon=True, name="updater")
        _thread[0].start()


def restart_soon():
    """Let the reply reach the page, then stop serving; the main thread then starts the new server.py."""
    global RESTART
    RESTART = True

    def go():
        time.sleep(0.8)
        from . import app
        if app.SERVER is not None:
            app.SERVER.shutdown()
    threading.Thread(target=go, daemon=True).start()


def relaunch():
    from . import app
    if app.SERVER is not None:
        app.SERVER.server_close()
    args = [sys.executable, os.path.join(paths.APP_ROOT, "server.py")] + [a for a in sys.argv[1:] if a != "--open"]
    if os.name == "nt":
        import subprocess
        subprocess.Popen(args, cwd=paths.APP_ROOT, creationflags=subprocess.CREATE_NEW_CONSOLE)
        os._exit(0)
    os.chdir(paths.APP_ROOT)
    os.execv(sys.executable, args)
