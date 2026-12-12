"""Builds small 1.x data folders for the migration tests."""
from __future__ import annotations

import json
import os
import shutil

from animus import xlsx

HERE = os.path.dirname(os.path.abspath(__file__))
DEV = os.path.join(HERE, "fixtures", "v1", "dev")
SHEETS = os.path.join(HERE, "fixtures", "v1", "sheets")


def row(name, progress="", status="not started", notes="", cover="", links="", rating="", pinned=False, rec=False, with_=""):
    return {"name": name, "progress": progress, "status": status, "notes": notes, "cover": cover, "links": links,
            "rating": rating, "pinned": pinned, "rec": rec, "with": with_}


def season(n, parts, title=None, next_=None):
    """parts: [(id, released)]."""
    known = [e for _, e in parts if e is not None]
    return {"n": n, "title": title or f"Season {n}", "ro": title or f"Season {n}", "jp": title or f"Season {n}",
            "parts": [{"id": i, "episodes": e} for i, e in parts], "next": next_, "cover": f"https://img/{parts[0][0]}.jpg",
            "episodes": sum(known) if known else None, "airing": bool(next_)}


class V1:
    """A 1.x data folder being put together: add rows with their match and seasons, then write()."""

    def __init__(self, path):
        self.path = path
        self.anime, self.manga = [], []
        self.covers, self.seasons, self.info, self.manga_db = {}, {}, {}, {}
        self.settings, self.friends, self.history = {"search": ""}, {}, []

    def add(self, r, mid=None, chain=None, rel=(), fmt="TV", at=1797000000):
        self.anime.append(r)
        if mid is not None:
            self.covers[r["name"]] = {"file": f"{mid}.jpg", "id": mid, "url": f"https://img/{mid}.jpg", "match": r["name"],
                                      "fmt": fmt, "year": 2020, "conf": 1.0, "search": "", "manual": False, "v": 4}
        if chain is not None:
            self.seasons[r["name"]] = {"at": at, "v": 4, "seasons": chain, "rel": list(rel)}
        return r

    def write(self):
        os.makedirs(os.path.join(self.path, "covers"), exist_ok=True)
        with open(os.path.join(self.path, "Anime Watch List.xlsx"), "wb") as f:
            f.write(xlsx.items_to_xlsx(self.anime))
        if self.manga:
            with open(os.path.join(self.path, "Manga List.xlsx"), "wb") as f:
                f.write(xlsx.items_to_xlsx(self.manga, xlsx.MANGA_HEADERS))
        for name, value in (("covers/covers.json", self.covers), ("seasons.json", self.seasons), ("info.json", self.info),
                            ("manga.json", self.manga_db), ("settings.json", self.settings), ("friends.json", self.friends),
                            ("history.json", self.history)):
            with open(os.path.join(self.path, name), "w", encoding="utf-8") as f:
                json.dump(value, f)
        return self.path


def copy_dev(dst):
    shutil.copytree(DEV, dst)
    return dst
