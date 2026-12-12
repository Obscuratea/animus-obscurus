"""Startup: arguments, data folder, database, 1.x migration, background threads, then the HTTP server."""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys
import traceback
import webbrowser

from . import db, paths
from .http import Handler, Server

DEFAULT_PORT = 8765
VALUE_OPTS = ("--data", "--from")   # options that take the next argument as their value
BACKGROUND = ("resolver", "ratings", "friends", "updater")   # modules started if present and they have start_background()
SERVER = None


def port_arg(argv):
    """The first argument that isn't an option (or an option's value), as the port."""
    skip = False
    for a in argv:
        if skip:
            skip = False
            continue
        if a in VALUE_OPTS:
            skip = True
            continue
        if not a.startswith("--"):
            try:
                return int(a)
            except ValueError:
                print(f"{a} isn't a port number; using {DEFAULT_PORT}.", flush=True)
                return DEFAULT_PORT
    return DEFAULT_PORT


def optional(name):
    """animus.<name> if that module exists (later parts of the app add them), else None."""
    full = f"{__package__}.{name}"
    if importlib.util.find_spec(full) is None:
        return None
    return importlib.import_module(full)


def main(argv):
    global SERVER
    if "--migrate-dry-run" in argv:   # print what a 1.x migration would create, then exit (changes nothing)
        from . import migrate
        return migrate.cli(argv)
    port = port_arg(argv)
    data = paths.data_dir(argv, os.environ, paths.APP_ROOT)
    os.makedirs(data, exist_ok=True)
    paths.DATA_DIR = data
    updater = optional("updater")
    if updater is not None and hasattr(updater, "finish_going_back"):
        try:
            updater.finish_going_back([data, os.path.join(paths.APP_ROOT, "data")])
        except OSError:
            traceback.print_exc()
    db.open_db(os.path.join(data, "animus.db"))
    migrate = optional("migrate")
    if migrate is not None and hasattr(migrate, "maybe_migrate"):
        try:
            migrate.maybe_migrate()
        except Exception:   # the migration reports its own errors to the page; the server still starts
            traceback.print_exc()
    importlib.import_module(f"{__package__}.api")
    SERVER = Server(("127.0.0.1", port), Handler)
    for name in BACKGROUND:
        mod = optional(name)
        if mod is not None and hasattr(mod, "start_background"):
            try:
                mod.start_background()
            except Exception:
                traceback.print_exc()
    print(f"Animus Obscurus is running on http://127.0.0.1:{port}  (close this window to stop it)", flush=True)
    if "--open" in argv:
        webbrowser.open(f"http://127.0.0.1:{port}")
    try:
        SERVER.serve_forever()
    except KeyboardInterrupt:
        pass
    updater = sys.modules.get(f"{__package__}.updater")
    if updater is not None and getattr(updater, "RESTART", False):
        updater.relaunch()
