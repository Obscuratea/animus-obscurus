"""Every module in this package registers HTTP handlers when imported; importing the package imports them all,
so a new endpoint file needs no edits anywhere else."""
from __future__ import annotations

import importlib
import pkgutil

for _m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
    importlib.import_module(f"{__name__}.{_m.name}")
