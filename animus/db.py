"""The SQLite store (animus.db): schema, one connection per thread, serialised write transactions, small JSON helpers."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS media(
  id INTEGER PRIMARY KEY,
  type TEXT NOT NULL,
  format TEXT, status TEXT,
  title_en TEXT, title_ro TEXT, title_jp TEXT, synonyms TEXT,
  episodes INTEGER,
  released INTEGER,
  chapters INTEGER, volumes INTEGER, country TEXT,
  next_ep INTEGER, next_at INTEGER,
  cover_url TEXT, cover_xl TEXT, site_url TEXT,
  year INTEGER, start_y INTEGER, start_m INTEGER, start_d INTEGER,
  genres TEXT, tags TEXT,
  al_score INTEGER, popularity INTEGER, description TEXT, is_adult INTEGER, id_mal INTEGER, uncensored INTEGER,
  relations TEXT,
  age_rating TEXT, age_rating_text TEXT, rating_src TEXT, rated INTEGER, rating_try INTEGER,
  mal_score REAL, mal_rank INTEGER, mal_pop INTEGER,
  node_at INTEGER,
  info_at INTEGER
);
CREATE TABLE IF NOT EXISTS shows(
  id INTEGER PRIMARY KEY,
  type TEXT NOT NULL,
  title TEXT NOT NULL,
  aliases TEXT NOT NULL DEFAULT '[]',
  root_media INTEGER,
  pinned INTEGER NOT NULL DEFAULT 0, rec INTEGER NOT NULL DEFAULT 0,
  rating INTEGER, notes TEXT NOT NULL DEFAULT '', with_who TEXT NOT NULL DEFAULT '',
  override TEXT,
  cover_url TEXT,
  added_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  chain_at INTEGER
);
CREATE TABLE IF NOT EXISTS entries(
  id INTEGER PRIMARY KEY,
  show_id INTEGER NOT NULL REFERENCES shows(id) ON DELETE CASCADE,
  media_id INTEGER,
  query TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  season INTEGER, part INTEGER,
  position INTEGER NOT NULL,
  counted INTEGER NOT NULL DEFAULT 1,
  on_list INTEGER NOT NULL DEFAULT 1,
  user_placed INTEGER NOT NULL DEFAULT 0,
  watched INTEGER NOT NULL DEFAULT 0,
  link TEXT NOT NULL DEFAULT '',
  rating INTEGER, notes TEXT NOT NULL DEFAULT '',
  match_conf REAL, match_manual INTEGER NOT NULL DEFAULT 0, match_ok INTEGER NOT NULL DEFAULT 0,
  match_search TEXT, match_v INTEGER, match_at INTEGER,
  UNIQUE(show_id, media_id)
);
CREATE INDEX IF NOT EXISTS entries_media ON entries(media_id);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY,
  t INTEGER NOT NULL,
  show_id INTEGER, show_type TEXT, show_title TEXT,
  entry_id INTEGER, media_id INTEGER,
  kind TEXT NOT NULL,
  label TEXT NOT NULL,
  delta INTEGER NOT NULL DEFAULT 0,
  before TEXT, after TEXT,
  source TEXT NOT NULL DEFAULT 'app',
  undone INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS events_t ON events(t);
CREATE TABLE IF NOT EXISTS friends(name TEXT PRIMARY KEY COLLATE NOCASE, at INTEGER NOT NULL, code TEXT, items TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, at INTEGER NOT NULL, value TEXT NOT NULL);
"""

_path = [None]
_local = threading.local()
write_lock = threading.RLock()   # one writer at a time across threads; BEGIN IMMEDIATE covers other processes
_generation = [0]   # goes up when a restore replaces the whole database


class Stale(Exception):
    """A background pass that began before a restore tried to write into the restored database."""


def replaced():
    """A restore swapped the database (call while holding write_lock): passes pinned before it may no longer write."""
    _generation[0] += 1


@contextmanager
def pinned():
    """Writes on this thread (the resolver's pass) are refused with Stale once a restore happened meanwhile."""
    _local.pin = _generation[0]
    try:
        yield
    finally:
        _local.pin = None


def path():
    return _path[0]


def _connect(p):
    c = sqlite3.connect(p, timeout=5, isolation_level=None, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout = 5000")
    c.execute("PRAGMA foreign_keys = ON")
    return c


def open_db(p):
    """Create or upgrade the schema in the file at `p` and make it the database every thread uses."""
    d = os.path.dirname(os.path.abspath(p))
    os.makedirs(d, exist_ok=True)
    c = _connect(p)
    try:
        c.execute("PRAGMA journal_mode = WAL")
        with write_lock:
            c.execute("BEGIN IMMEDIATE")
            try:
                if c.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
                    for stmt in SCHEMA.split(";"):
                        if stmt.strip():
                            c.execute(stmt)
                    c.execute("INSERT OR IGNORE INTO meta(key, value) VALUES('created_at', ?)", (json.dumps(int(time.time())),))
                    c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
    finally:
        c.close()
    _path[0] = p


def repoint(p):
    """Use the database file at `p` from now on (it was moved while open); each thread reconnects on its next call."""
    _path[0] = p


def conn():
    """This thread's connection to the open database (rows are sqlite3.Row)."""
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "path", None) != _path[0]:
        if _path[0] is None:
            raise RuntimeError("the database isn't open yet")
        if c is not None:
            c.close()
        c = _local.conn = _connect(_path[0])
        _local.path = _path[0]
        _local.depth = 0
    return c


@contextmanager
def tx():
    """A write transaction, one at a time. Nested calls on the same thread join the outer transaction."""
    c = conn()
    with write_lock:
        if _local.depth:
            _local.depth += 1
            try:
                yield c
            finally:
                _local.depth -= 1
            return
        pin = getattr(_local, "pin", None)
        if pin is not None and pin != _generation[0]:
            raise Stale("the list was restored from a backup meanwhile")
        c.execute("BEGIN IMMEDIATE")
        _local.depth = 1
        try:
            yield c
        except BaseException:
            _local.depth = 0
            c.execute("ROLLBACK")
            raise
        _local.depth = 0
        c.execute("COMMIT")


def close():
    """Close this thread's connection (tests and shutdown)."""
    c = getattr(_local, "conn", None)
    if c is not None:
        c.close()
        _local.conn = None


def jget(s, default=None):
    """json.loads that takes None or '' (and returns `default` for them)."""
    if s is None or s == "":
        return default
    try:
        return json.loads(s)
    except ValueError:
        return default


def jdump(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def setting(key, default=None):
    row = conn().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return default if row is None else jget(row[0], default)


def put_setting(key, value):
    with tx() as c:
        c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, jdump(value)))


def meta(key, default=None):
    row = conn().execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return default if row is None else jget(row[0], default)


def put_meta(key, value):
    with tx() as c:
        c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, jdump(value)))
