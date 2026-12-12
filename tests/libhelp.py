"""Small helpers the library, resolver and library API tests share: a temp database and rows put straight into it."""
from __future__ import annotations

import os
import tempfile
import time

from animus import db
from animus.db import jdump


def open_temp():
    tmp = tempfile.TemporaryDirectory()
    db.open_db(os.path.join(tmp.name, "animus.db"))
    return tmp


def media(id, type="ANIME", format="TV", status="FINISHED", episodes=12, released="same", chapters=None, next_ep=None,
          title=None, relations=None):
    """A media row as the resolver would have saved it (fresh)."""
    if released == "same":
        released = episodes
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO media(id, type, format, status, title_en, title_ro, episodes, released, chapters, "
                  "next_ep, next_at, relations, node_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (id, type, format, status, title or f"Show {id}", title or f"Show {id}", episodes, released, chapters,
                   next_ep, int(time.time()) + 86400 if next_ep else None, jdump(relations or []), int(time.time())))


def show(title="Show", type="anime", entries=(), **fields):
    """A show with entries: each entry is a dict of column values (media_id, kind, watched, ...)."""
    now = int(time.time())
    with db.tx() as c:
        cols = {"type": type, "title": title, "added_at": now, "updated_at": now, **fields}
        cur = c.execute(f"INSERT INTO shows({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", list(cols.values()))
        sid = cur.lastrowid
        ids = []
        for i, e in enumerate(entries):
            e = {"kind": "manga" if type == "manga" else "season", "position": i, **e, "show_id": sid}
            if e["kind"] == "season":
                e.setdefault("season", i + 1)
                e.setdefault("part", 1)
            cur = c.execute(f"INSERT INTO entries({', '.join(e)}) VALUES({', '.join('?' * len(e))})", list(e.values()))
            ids.append(cur.lastrowid)
    return sid, ids


def entries(show_id):
    return [dict(r) for r in db.conn().execute("SELECT * FROM entries WHERE show_id = ? ORDER BY position", (show_id,))]


def events():
    return [dict(r) for r in db.conn().execute("SELECT * FROM events ORDER BY id")]
