#!/usr/bin/env python3
"""Publish the current VERSION as a GitHub Release (what the in-app updater and the 1.x -> 2.0 bootstrap look for).

Run packaging/build_windows.py first, then: python3 packaging/release.py [--yes]
Uploads the Update zip + its .sha256 (read by the updater) and the full Windows zip,
with this version's section of CHANGELOG.md as the release notes. Needs `gh` logged in.
"""
import hashlib, importlib.util, os, re, subprocess, sys, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("animus_server_release", os.path.join(ROOT, "server.py"))
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
ver = server.VERSION
log = open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8").read()
m = re.search(rf"^## {re.escape(ver)}\b.*?\n(.*?)(?=^## |\Z)", log, re.M | re.S)
if not m:
    sys.exit(f"CHANGELOG.md has no '## {ver}' section")
# Major (x.0.0) and minor (x.y.0) releases get a fresh "Latest release features" image + text in the README.
if ver.split(".")[-1] == "0" and f"v{ver}" not in open(os.path.join(ROOT, "README.md"), encoding="utf-8").read():
    sys.exit(f"README.md's 'Latest release features' section doesn't mention v{ver}; update the image (docs/latest-release.png) and text first")
d = os.path.join(ROOT, "dist")
files = [os.path.join(d, f"Animus-Obscurus-Update-v{ver}.zip"), os.path.join(d, f"Animus-Obscurus-Update-v{ver}.zip.sha256"),
         os.path.join(d, f"Animus-Obscurus-Windows-v{ver}.zip")]
for f in files:
    if not os.path.exists(f):
        sys.exit(f"missing {f}; run packaging/build_windows.py first")
# The zip must be one the updater (and the bootstrap of 1.x copies) will install: a bad one strands people mid-update.
blob = open(files[0], "rb").read()
if open(files[1]).read().split()[0] != hashlib.sha256(blob).hexdigest():
    sys.exit("the .sha256 doesn't match the Update zip; build again")
names = zipfile.ZipFile(files[0]).namelist()
if any(not n.startswith("Animus Obscurus/") for n in names):
    sys.exit("the Update zip must keep everything under 'Animus Obscurus/'")
tmp = os.path.join(d, ".release-check")
try:
    server.unpack(blob, tmp)   # every needed file present, every .py compiles
    if server.staged_version(tmp) != ver:
        sys.exit("the Update zip holds another version; build again")
except ValueError as e:
    sys.exit(f"the Update zip won't install: {e}")
finally:
    server.shutil.rmtree(tmp, ignore_errors=True)
if "--yes" not in sys.argv and input(f"Publish v{ver} to GitHub Releases? [y/N] ").lower() != "y":
    sys.exit("cancelled")
subprocess.run(["gh", "release", "create", f"v{ver}", *files, "--title", f"Animus Obscurus {ver}", "--notes", m.group(1).strip()], cwd=ROOT, check=True)
