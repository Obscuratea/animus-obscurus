#!/usr/bin/env python3
"""Build a portable Windows zip: the app plus python.org's embeddable Python, so nothing needs installing.

    python3 packaging/build_windows.py [--mascot]

Writes into dist/:
  Animus-Obscurus-Windows-v<version>.zip     the full app with Python, for a first install
  Animus-Obscurus-Update-v<version>.zip      just the app files, for the in-app updater (and the 1.x -> 2.0 bootstrap)
  Animus-Obscurus-Update-v<version>.zip.sha256
App files: server.py, index.html (the "Finishing the update" page the 1.x updater needs), animus/**/*.py, web/** (no
tests), template/, and CHANGELOG.md as CHANGELOG.txt. Both zips keep the "Animus Obscurus/" top folder.
The user's data is never included. Nyx (assets/) is left out unless --mascot is given. The version comes from server.py.
"""
import hashlib, io, os, re, sys, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = "3.12.8"
URL = f"https://www.python.org/ftp/python/{PY}/python-{PY}-embed-amd64.zip"
TOP = "Animus Obscurus"
BAT = '@echo off\r\ncd /d "%~dp0"\r\ntitle Animus Obscurus\r\n"python\\python.exe" server.py --open\r\nif errorlevel 1 pause\r\n'
README = """ANIMUS OBSCURUS - your anime and manga list
===========================================

1. Unzip this whole folder anywhere (not inside the zip itself).
2. Double-click "Start Animus Obscurus.bat". A black window opens and your browser
   shows the list. Keep the black window open while you use it; close it to stop.
   (If Windows SmartScreen warns about the .bat, choose More info > Run anyway.)

Use it
- Press Add and type a title. Covers and episode counts come from AniList
  automatically (needs internet).
- Use + and - on a card to mark episodes watched.
- Open Settings (top right) and pick your streaming site once: the play button then
  opens the next episode for you.

Updating
- When a new version is out, Settings shows "Update to ...". One click installs it.

Where your list is kept
- Your list, covers and settings are in %APPDATA%\\Animus Obscurus
  (paste that into the File Explorer address bar to open it). Updates never touch it.
- To back up, copy that folder.
- To keep everything inside this folder instead (a USB stick), create an empty file
  named "portable" next to server.py; the list then lives in the "data" folder here.
"""

UPDATE_README = """ANIMUS OBSCURUS - update %s
==============================
You don't need this zip if your copy is 1.3.1 or newer: Settings shows "Update to ..."
when a new version is out, and one click installs it. See CHANGELOG.txt for what is new.

To update by hand:
1. Close the black Animus window if it is open.
2. Open this zip (double-click it). Open the "Animus Obscurus" folder inside.
3. Press Ctrl+A to select everything in it, then drag it all into your own
   "Animus Obscurus" folder (the one with Start Animus Obscurus.bat in it).
4. When Windows asks, choose "Replace the files in the destination".
5. Double-click Start Animus Obscurus.bat as usual. In the page, open Settings at the top
   right: the bottom of that menu shows the version (%s).

Your list: from 2.0 on it is kept in %%APPDATA%%\\Animus Obscurus, not in the app folder.
The first start of 2.0 brings a 1.x list over by itself. Updates never touch your list.
"""


def version(root=ROOT):
    with open(os.path.join(root, "server.py"), encoding="utf-8") as f:
        v = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)
    with open(os.path.join(root, "animus", "__init__.py"), encoding="utf-8") as f:
        pv = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)
    if v != pv:
        sys.exit(f"server.py says {v} but animus/__init__.py says {pv}")
    return v


def _walk(root, sub, keep):
    out = []
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__" and not x.startswith(".")
                         and not (os.path.relpath(os.path.join(d, x), root).replace(os.sep, "/") == "web/tests"))
        for f in sorted(files):
            if keep(f):
                full = os.path.join(d, f)
                out.append((full, os.path.relpath(full, root).replace(os.sep, "/")))
    return out


def app_files(root=ROOT):
    """[(path on disk, path in the zip under TOP/)] for every app file."""
    out = [(os.path.join(root, f), f) for f in ("server.py", "index.html")]
    out += _walk(root, "animus", lambda f: f.endswith(".py"))
    out += _walk(root, "web", lambda f: not f.startswith("."))
    out += _walk(root, "template", lambda f: not f.startswith("."))
    out.append((os.path.join(root, "CHANGELOG.md"), "CHANGELOG.txt"))
    missing = [p for p, _ in out if not os.path.isfile(p)]
    if missing or not any(a == "web/index.html" for _, a in out):
        sys.exit("missing app files: " + ", ".join(missing or ["web/index.html"]))
    return out


def add_app(z, root, mascot):
    for path, arc in app_files(root):
        z.write(path, f"{TOP}/{arc}")
    if mascot:
        adir = os.path.join(root, "assets")
        for f in sorted(os.listdir(adir)):
            if os.path.isfile(os.path.join(adir, f)) and f.lower().endswith((".png", ".webp", ".gif", ".jpg", ".jpeg")):
                z.write(os.path.join(adir, f), f"{TOP}/assets/{f}")


def build_update(root=ROOT, out_dir=None):
    """Write the Update zip and its .sha256; returns the zip's path."""
    v = version(root)
    out_dir = out_dir or os.path.join(root, "dist")
    os.makedirs(out_dir, exist_ok=True)
    update = os.path.join(out_dir, f"Animus-Obscurus-Update-v{v}.zip")
    with zipfile.ZipFile(update, "w", zipfile.ZIP_DEFLATED) as z:
        add_app(z, root, False)
        z.writestr(f"{TOP}/UPDATE.txt", (UPDATE_README % (v, v)).replace("\n", "\r\n"))
    with open(update, "rb") as f, open(update + ".sha256", "w") as out:   # the updater checks the download against this
        out.write(hashlib.sha256(f.read()).hexdigest() + "\n")
    return update


def main():
    mascot = "--mascot" in sys.argv
    v = version()
    update = build_update()
    print("wrote", update, f"({os.path.getsize(update) // 1024} KB)")
    print("downloading", URL)
    emb = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(URL, timeout=60).read()))
    out = os.path.join(ROOT, "dist", f"Animus-Obscurus-Windows-v{v}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in emb.infolist():
            z.writestr(f"{TOP}/python/{info.filename}", emb.read(info.filename))
        add_app(z, ROOT, mascot)
        z.writestr(f"{TOP}/assets/", "")
        z.writestr(f"{TOP}/Start Animus Obscurus.bat", BAT)
        z.writestr(f"{TOP}/README.txt", README.replace("\n", "\r\n"))
    print("wrote", out, f"({os.path.getsize(out) // 1024} KB)")


if __name__ == "__main__":
    main()
