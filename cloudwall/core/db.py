"""Schema changes only through numbered MIGRATIONS (user_version). An unreadable file is moved
aside so the board always starts."""
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

from .geo import haversine_nm

log = logging.getLogger("cloudwall.db")
SAME_PLACE_NM = 2


def _claimed(db):
    row = db.execute("SELECT json FROM cache WHERE kind='place' AND key='home'").fetchone()
    home = json.loads(row[0]) if row else None
    return home if isinstance(home, dict) and "lat" in home and "lon" in home else None


def logbook_home(path):
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return _claimed(db)
        finally:
            db.close()
    except (sqlite3.Error, ValueError, OSError):
        return None


def another_places(path, home):
    """A removed place leaves its file and a new place can get the same id."""
    if not Path(path).exists():
        return False
    was = logbook_home(path)
    return bool(was) and haversine_nm(was["lat"], was["lon"], home["lat"], home["lon"]) > SAME_PLACE_NM


def _connect(path):
    db = sqlite3.connect(path, check_same_thread=False, timeout=5)
    db.row_factory = sqlite3.Row
    if path != ":memory:":
        # WAL: readers never block the writer; crash-safe
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            db.close()
            raise
    return db


def open_or_set_aside(path):
    db = None
    try:
        db = _connect(path)
        if path != ":memory:":
            ok = db.execute("PRAGMA quick_check").fetchone()[0]
            if ok != "ok":
                raise sqlite3.DatabaseError(ok)
        return db
    except sqlite3.DatabaseError as e:
        if db is not None:
            db.close()
        if isinstance(e, sqlite3.OperationalError):    # locked, disk full, no folder: the file may be sound
            raise
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(path + suffix):
                os.replace(path + suffix, f"{path}.damaged-{stamp}{suffix}")
        log.error("%s couldn't be read (%s): moved aside as %s.damaged-%s and a new one started",
                  path, e, path, stamp)
        return _connect(path)


class Database:
    MIGRATIONS = []         # [(version, fn(db))], each once, in order, in a transaction

    def __init__(self, path):
        self.path = str(path)
        self.db = open_or_set_aside(self.path)
        self.lock = threading.Lock()
        self.ages = {}      # kind -> longest max_age asked for (prune)
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS cache(kind TEXT, key TEXT, json TEXT, ts REAL, PRIMARY KEY(kind, key))")
        self._migrate()

    def reopen(self):
        with self.lock:
            try:
                self.db.close()
            except Exception:
                pass
            self.db = open_or_set_aside(self.path)
            self.db.execute("CREATE TABLE IF NOT EXISTS cache(kind TEXT, key TEXT, json TEXT, ts REAL, PRIMARY KEY(kind, key))")
        self._migrate()

    def _migrate(self):
        have = self.db.execute("PRAGMA user_version").fetchone()[0]
        for version, step in self.MIGRATIONS:
            if version > have:
                with self.lock, self.db:
                    step(self.db)
                    self.db.execute(f"PRAGMA user_version={int(version)}")
                have = version

    @property
    def version(self):
        with self.lock:
            return self.db.execute("PRAGMA user_version").fetchone()[0]

    def cache_get(self, kind, key, max_age):
        return self.cache_entry(kind, key, max_age)[:2]

    def cache_entry(self, kind, key, max_age):
        """(found, value, unix time it was stored)"""
        if max_age > self.ages.get(kind, 0):
            self.ages[kind] = max_age
        with self.lock:
            row = self.db.execute(
                "SELECT json, ts FROM cache WHERE kind=? AND key=?", (kind, key)).fetchone()
        if row and time.time() - row["ts"] < max_age:
            return True, json.loads(row["json"]), row["ts"]
        return False, None, None

    def cache_put(self, kind, key, value):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?,?)",
                            (kind, key, json.dumps(value), time.time()))

    def prune(self):
        now, gone = time.time(), 0
        with self.lock, self.db:
            for kind, age in list(self.ages.items()):
                if age != float("inf"):
                    gone += self.db.execute("DELETE FROM cache WHERE kind=? AND ts<?", (kind, now - age)).rowcount
        return gone

    def forget(self, kinds):
        with self.lock, self.db:
            self.db.execute(f"DELETE FROM cache WHERE kind IN ({','.join('?' * len(kinds))})", tuple(kinds))

    def claim(self, home):
        self.cache_put("place", "home", {"lat": home["lat"], "lon": home["lon"]})

    def claimed(self):
        """The home this logbook was last claimed for, {lat, lon}, or None."""
        with self.lock:
            try:
                return _claimed(self.db)
            except ValueError:
                return None

    def close(self):
        with self.lock:
            try:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")      # what the -wal holds, into the file itself
            except sqlite3.Error:
                pass
            self.db.close()

    def __del__(self):
        try:
            self.db.close()
        except Exception:
            pass
