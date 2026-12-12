#!/usr/bin/env python3
"""Animus Obscurus: starts the app in the animus/ package. Stdlib only."""
from __future__ import annotations

import os
import sys

VERSION = "2.0.0"
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)   # embeddable Python doesn't put the script's folder on the path


def ensure_app_files():
    """Whether the animus/ package is in place. The 1.x updater installs only server.py and index.html; the self-heal
    that downloads the rest goes here."""
    return True


if __name__ == "__main__":
    if ensure_app_files():
        from animus import app
        app.main(sys.argv[1:])
