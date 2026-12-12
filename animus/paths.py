"""Where the app and the user's data live. User data is kept outside the app folder (design.md § Data)."""
from __future__ import annotations

import os
import sys

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = None   # set by app.main once the data folder is known
APP_NAME = "Animus Obscurus"
V1_SHEET = "Anime Watch List.xlsx"


def data_arg(argv):
    """The folder given with `--data DIR` or `--data=DIR`, or None."""
    for i, a in enumerate(argv):
        if a == "--data" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--data="):
            return a[len("--data="):]
    return None


def data_dir(argv, env, app_root=APP_ROOT):
    """The data folder, first match wins: --data DIR, env ANIMUS_DATA, <app>/data when <app>/portable exists,
    else the platform's folder for app data."""
    given = data_arg(argv) or env.get("ANIMUS_DATA")
    if given:
        return os.path.abspath(os.path.expanduser(given))
    if os.path.exists(os.path.join(app_root, "portable")):
        return os.path.join(app_root, "data")
    home = env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")
    if sys.platform == "win32":
        return os.path.join(env.get("APPDATA") or os.path.join(home, "AppData", "Roaming"), APP_NAME)
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", APP_NAME)
    return os.path.join(env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "animus-obscurus")


def legacy_dir(app_root, data_dir):
    """The 1.x data folder to migrate from: <app>/data, or the data folder itself, when it holds the 1.x sheet."""
    for d in (os.path.join(app_root, "data"), data_dir):
        if d and os.path.isfile(os.path.join(d, V1_SHEET)):
            return d
    return None
