#!/usr/bin/env python3
"""Animus Obscurus: starts the app in the animus/ package. Stdlib only.

The 1.x updater installs only this file and index.html. When the animus/ package or the page is missing, this file
finishes the update itself (download, checksum, unpack), then starts the app in the same process. The download and
unpack helpers here are also used by animus/updater.py, so this file must not import anything from animus/."""
from __future__ import annotations

import hashlib
import html
import importlib
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "2.0.1"
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)   # embeddable Python doesn't put the script's folder on the path

UPDATE_REPO = "Obscuratea/animus-obscurus"
RELEASES_URL = f"https://github.com/{UPDATE_REPO}/releases"
ZIP_RE = re.compile(r"Animus-Obscurus-Update-v[\d.]+\.zip")
APP_FILES = ("server.py", "index.html", "CHANGELOG.txt")
APP_DIRS = ("animus", "web", "template")
APP_ITEMS = ("web", "template", "CHANGELOG.txt", "index.html", "server.py", "animus")   # animus/ last: it marks "installed"
NEEDED = ("server.py", "index.html", "animus/__init__.py", "web/index.html")
ZIP_LIMIT = 60_000_000
DEFAULT_PORT = 8765
VALUE_OPTS = ("--data", "--from")


# ---- Shared with animus/updater.py: find, download, check and unpack a release. ----

def update_api():
    """The release to read; ANIMUS_UPDATE_API points at a fake one for testing."""
    return os.environ.get("ANIMUS_UPDATE_API") or f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


def latest_release(api=None):
    """{"latest", "notes", "zip", "sha"} for the newest release; zip and sha are "" when it has no update file."""
    req = urllib.request.Request(api or update_api(),
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "animus-obscurus"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rel = json.load(r)
    tag = str(rel.get("tag_name", "")).lstrip("vV")
    assets = rel.get("assets") or []
    zips = [a for a in assets if ZIP_RE.fullmatch(a.get("name", ""))]
    urls = {a.get("name"): a.get("browser_download_url") for a in assets}
    out = {"latest": tag, "notes": str(rel.get("body") or ""), "zip": "", "sha": ""}
    if tag and zips and zips[0]["name"] + ".sha256" in urls:
        out.update(zip=zips[0]["browser_download_url"], sha=urls[zips[0]["name"] + ".sha256"])
    return out


def release_error(e):
    """A plain reason a release couldn't be read or downloaded (1.x wording)."""
    if isinstance(e, urllib.error.HTTPError):
        return "no releases found" if e.code == 404 else f"GitHub said {e.code}"
    return "couldn't reach GitHub"


def fetch(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": "animus-obscurus"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("download is too big")
    return data


def download_verified(rel):
    """The update zip's bytes, checked against its .sha256 file."""
    for u in (rel["zip"], rel["sha"]):
        if not u.startswith("https://") and not os.environ.get("ANIMUS_UPDATE_API"):
            raise ValueError("update address is not https")
    blob = fetch(rel["zip"], ZIP_LIMIT)
    want = fetch(rel["sha"], 4096).decode("ascii", "replace").split()
    if not want or hashlib.sha256(blob).hexdigest() != want[0].lower():
        raise ValueError("the download didn't match its checksum, so nothing was changed")
    return blob


def is_app_path(rel):
    """Whether a path inside the zip (top folder removed) is one of the app's files."""
    parts = rel.split("/")
    if not rel or "\\" in rel or ":" in rel or any(p in ("", ".", "..") for p in parts) or "__pycache__" in parts:
        return False
    if len(parts) == 1:
        return rel in APP_FILES
    return parts[0] in APP_DIRS and not (parts[0] == "web" and parts[1] == "tests")


def unpack(blob, dest):
    """Extract the app files of an update zip into `dest` (made fresh) after compile-checking every .py.
    Returns the relative paths written."""
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        raise ValueError("that isn't an Animus update")
    files = {}
    for name in z.namelist():
        parts = name.split("/", 1)   # the top folder ("Animus Obscurus/") is dropped
        rel = parts[1] if len(parts) == 2 else ""
        if is_app_path(rel):
            files[rel] = z.read(name)
    if any(n not in files for n in NEEDED):
        raise ValueError("that isn't an Animus update")
    for rel, data in files.items():
        if rel.endswith(".py"):
            try:
                compile(data, rel, "exec")
            except (SyntaxError, ValueError):
                raise ValueError(f"the update has a broken file ({rel}), so nothing was changed")
    shutil.rmtree(dest, ignore_errors=True)
    for rel, data in files.items():
        path = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    return sorted(files)


def staged_version(folder):
    """VERSION from the server.py in `folder`, or None."""
    return file_version(os.path.join(folder, "server.py"))


def remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


# ---- Bootstrap: finish a 1.x -> 2.0 update. ----

def file_version(path):
    """VERSION = "..." from a file, read as text (never imported), or None."""
    try:
        with open(path, "rb") as f:
            m = re.search(rb'^VERSION = "([^"]+)"', f.read(), re.M)
    except OSError:
        return None
    return m.group(1).decode() if m else None


def have_app(root=ROOT):
    """Whether the app is in place and matches this server.py. A package left from another version (a rollback to
    1.x followed by a new update, or an update cut off halfway) counts as missing, so the bootstrap installs a whole
    matching app."""
    if not os.path.isfile(os.path.join(root, "web", "index.html")):
        return False
    pkg = file_version(os.path.join(root, "animus", "__init__.py"))
    return pkg is not None and pkg == (file_version(os.path.join(root, "server.py")) or VERSION)


def port_arg(argv):
    """The first argument that isn't an option (or an option's value); the same rule as animus.app."""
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


def place(root, new):
    """Move the unpacked app from `new` into `root`. Leftovers of an earlier try are replaced; .update-backup (the
    files the 1.x updater saved, for going back) is left alone."""
    for name in APP_ITEMS:
        src = os.path.join(new, name)
        if not os.path.lexists(src):
            continue
        dst = os.path.join(root, name)
        if os.path.isdir(dst) and not os.path.islink(dst):
            shutil.rmtree(dst)
        os.replace(src, dst)
    shutil.rmtree(new, ignore_errors=True)


FALLBACK_PAGE = ('<!DOCTYPE html><meta charset="utf-8"><meta http-equiv="refresh" content="2">'
                 '<title>Animus Obscurus</title><h1>Finishing the update…</h1><!--STATUS-->')


class Bootstrap:
    """A small page on the app's port while the rest of 2.0 is downloaded, then out of the way."""

    def __init__(self, root, port, api=None):
        self.root, self.port, self.api = root, port, api
        self.status, self.error = "Getting the rest of the update…", ""
        self.retry = threading.Event()
        self.server = None

    def page(self):
        try:
            with open(os.path.join(self.root, "index.html"), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = FALLBACK_PAGE
        if "<!--STATUS-->" not in text:
            text = FALLBACK_PAGE
        if self.error:
            text = re.sub(r'<meta http-equiv="refresh"[^>]*>', "", text).replace("<h1>Finishing the update…</h1>",
                                                                               "<h1>The update didn't finish</h1>")
            body = (f'<p class="err">The update couldn\'t finish: {html.escape(self.error, quote=False)}.</p>'
                    '<p>Your list is safe: nothing in your data folder was changed.</p>'
                    '<p><a href="/retry">Try again</a>, or download the new version from '
                    f'<a href="{RELEASES_URL}">{RELEASES_URL}</a> and unzip it over this folder.</p>')
        else:
            body = (f"<p>{html.escape(self.status, quote=False)}</p>"
                    "<p>This page reloads by itself. Keep the Animus window open.</p>")
        return text.replace("<!--STATUS-->", body)

    def handler(self):
        boot = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body, ctype):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def busy(self):
                msg = boot.error or "the update is still being installed"
                self.reply(503, json.dumps({"error": msg}).encode(), "application/json")

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path.startswith("/api/"):   # 503 keeps the 1.x page polling /api/about until 2.0 answers
                    return self.busy()
                if path == "/retry":
                    boot.retry.set()
                    self.send_response(303)
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.reply(200, boot.page().encode("utf-8"), "text/html; charset=utf-8")

            do_HEAD = do_GET

            def do_POST(self):
                self.busy()

            do_PUT = do_PATCH = do_DELETE = do_POST

        return H

    def open(self):
        """Bind the port (the old server may need a moment to let go of it). Without it the install still goes on."""
        for _ in range(20):
            try:
                self.server = ThreadingHTTPServer(("127.0.0.1", self.port), self.handler())
                break
            except OSError:
                time.sleep(0.5)
        if self.server is None:
            print(f"Port {self.port} is busy; finishing the update without the progress page.", flush=True)
            return
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        print(f"Finishing the update: see http://127.0.0.1:{self.port}", flush=True)

    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def install(self):
        """Download, check and unpack the update. True when the app is in place; else self.error says why."""
        self.error = ""
        try:
            if os.path.exists(os.path.join(self.root, ".git")):
                raise ValueError("this is a git working copy; it is changed with git, not the updater")
            self.status = "Asking GitHub for the update…"
            try:
                rel = latest_release(self.api)
            except (OSError, ValueError) as e:
                raise ValueError(release_error(e))
            if not rel["zip"]:
                raise ValueError("the newest release has no update file")
            self.status = f"Downloading Animus Obscurus {rel['latest']}…"
            try:
                blob = download_verified(rel)
            except urllib.error.URLError as e:
                raise ValueError(release_error(e))
            self.status = "Installing…"
            new = os.path.join(self.root, ".update-new")
            unpack(blob, new)
            place(self.root, new)
            importlib.invalidate_caches()
            self.status = "Starting…"
            return True
        except Exception as e:   # shown on the page; the window stays open so the reason can be read
            self.error = str(e) or type(e).__name__
            print("The update couldn't finish:", self.error, flush=True)
            return False


def ensure_app_files(root=ROOT, argv=None):
    """True when the animus/ package and the page are in place, installing them first when the 1.x updater left them
    out. Meanwhile the port answers with a progress page. After a failure it waits for "Try again" on that page."""
    if have_app(root):
        return True
    argv = sys.argv[1:] if argv is None else argv
    boot = Bootstrap(root, port_arg(argv))
    boot.open()
    try:
        while not boot.install():
            boot.retry.wait()
            boot.retry.clear()
    except KeyboardInterrupt:
        boot.close()
        return False
    boot.close()
    return True


def main(argv, root=ROOT):
    if ensure_app_files(root, argv):
        from animus import app
        app.main(argv)


if __name__ == "__main__":
    main(sys.argv[1:])
