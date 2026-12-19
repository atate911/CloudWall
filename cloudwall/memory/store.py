import copy
import json
import sqlite3
import time
from collections import Counter
from pathlib import Path

from ..core import days
from ..core.db import Database
from ..reference import airlines

COMPACT_AFTER = 1000
PLACE_KINDS = ("place", "heat-paths")      # cached about the place itself: its claim and calendar, its heatmap


def _sightings_v1(db):
    """Also brings pre-migration files up: they may lack the later columns."""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sightings(
        id INTEGER PRIMARY KEY, ts REAL, day TEXT, hex TEXT, callsign TEXT,
        flight TEXT, reg TEXT, type TEXT, type_name TEXT, airline_icao TEXT,
        airline TEXT, origin TEXT, dest TEXT, origin_nm REAL,
        min_dist_nm REAL, alt_ft INTEGER, gs REAL, badges TEXT);
    CREATE INDEX IF NOT EXISTS sightings_day ON sightings(day);
    CREATE INDEX IF NOT EXISTS sightings_hex ON sightings(hex);
    """)
    cols = {r["name"] for r in db.execute("PRAGMA table_info(sightings)")}
    for col in ("photo TEXT", "model TEXT", "seats INTEGER", "photo_by TEXT", "photo_link TEXT",
                "lat REAL", "lon REAL", "track REAL", "vrate REAL"):
        if col.split()[0] not in cols:
            db.execute(f"ALTER TABLE sightings ADD COLUMN {col}")


def _sightings_v2(db):
    """The badges' counts run under the tracker's lock; without these each reads the whole table."""
    db.executescript("""
    CREATE INDEX IF NOT EXISTS sightings_ts ON sightings(ts);
    CREATE INDEX IF NOT EXISTS sightings_type ON sightings(type);
    CREATE INDEX IF NOT EXISTS sightings_airline ON sightings(airline_icao);
    """)


def _sightings_v3(db):
    """A type or registration learned after an entry started was lost: taken from the same airframe's
    newest other entry that has one (callsigns can't be). The type index gains the time, for each
    type's newest name."""
    for col in ("type", "reg"):
        db.execute(f"UPDATE sightings SET {col} = (SELECT o.{col} FROM sightings o WHERE o.hex = sightings.hex "
                   f"AND o.{col} IS NOT NULL ORDER BY o.ts DESC, o.id DESC LIMIT 1) WHERE {col} IS NULL")
    db.execute("CREATE INDEX IF NOT EXISTS sightings_type_ts ON sightings(type, ts)")
    db.execute("DROP INDEX IF EXISTS sightings_type")


def _sightings_v4(db):
    """The time each flyover was last seen, so a restart part way through a long pass carries it on."""
    if "last_ts" not in {r["name"] for r in db.execute("PRAGMA table_info(sightings)")}:
        db.execute("ALTER TABLE sightings ADD COLUMN last_ts REAL")


def _shown(row):
    """A flyover row as sent: badges a list, and ident, the name to show (the card's)."""
    row["badges"] = json.loads(row["badges"] or "[]")
    row["ident"] = airlines.ident(row["flight"], row["callsign"], row["reg"], row["hex"])


class Store(Database):
    MIGRATIONS = [(1, _sightings_v1), (2, _sightings_v2), (3, _sightings_v3), (4, _sightings_v4)]
    edits = 0             # flyovers added or changed: the logbook cache's key
    _book = None          # (day, tz, edits, answer)

    def count(self, where, args=()):
        with self.lock:
            return self.db.execute(
                f"SELECT COUNT(*) FROM sightings WHERE {where}", args).fetchone()[0]

    def seat_total(self, where, args=()):
        with self.lock:
            r = self.db.execute(f"SELECT SUM(seats), COUNT(seats), COUNT(*) FROM sightings WHERE {where}",
                                args).fetchone()
        return {"seats": r[0] or 0, "known": r[1], "flights": r[2]}

    def add_sighting(self, **f):
        f["badges"] = json.dumps(f.get("badges", []))
        cols = ",".join(f)
        with self.lock, self.db:
            cur = self.db.execute(
                f"INSERT INTO sightings({cols}) VALUES({','.join('?' * len(f))})",
                tuple(f.values()))
            self.edits += 1
            return cur.lastrowid

    def update_sighting(self, sid, **f):
        if "badges" in f:
            f["badges"] = json.dumps(f["badges"])
        sets = ",".join(f"{k}=?" for k in f)
        with self.lock, self.db:
            self.db.execute(f"UPDATE sightings SET {sets} WHERE id=?", (*f.values(), sid))
            self.edits += 1

    def forget_before(self, ts):
        """VACUUM after many, so the space goes back to the disk, not only to the file."""
        with self.lock, self.db:
            gone = self.db.execute("DELETE FROM sightings WHERE ts < ?", (ts,)).rowcount
            if gone:
                self.edits += 1
        if gone >= COMPACT_AFTER:
            with self.lock:
                self.db.execute("VACUUM")
        return gone

    def days_in(self, tz):
        """Each flyover's day in the place's calendar (its zone tz, or this machine's): worked out again from
        its time, once, when the zone the days were worked out in isn't that (before it was kept, this
        machine's, whichever that was). Returns how many changed."""
        zone = days.in_use(tz)
        with self.lock:
            row = self.db.execute("SELECT json FROM cache WHERE kind='place' AND key='zone'").fetchone()
        if row and json.loads(row[0]) == zone:
            return 0
        with self.lock, self.db:
            moved = [(d, r["id"]) for r in self.db.execute("SELECT id, ts, day FROM sightings WHERE ts IS NOT NULL")
                     if (d := days.day(r["ts"], zone)) != r["day"]]
            self.db.executemany("UPDATE sightings SET day=? WHERE id=?", moved)
            self.db.execute("INSERT OR REPLACE INTO cache VALUES('place', 'zone', ?, ?)", (json.dumps(zone), time.time()))
            if moved:
                self.edits += 1
        return len(moved)

    def set_aside(self, to):
        """The whole file copied to `to` (path), then the place's own history cleared from it in one
        transaction: its flyovers and PLACE_KINDS. What the file keeps for every place (lookups, the paid
        provider's budget) stays."""
        with self.lock:
            try:
                aside = sqlite3.connect(to)
                try:
                    self.db.backup(aside)
                finally:
                    aside.close()
                with self.db:
                    self.db.execute("DELETE FROM sightings")
                    self.db.execute(f"DELETE FROM cache WHERE kind IN ({','.join('?' * len(PLACE_KINDS))})", PLACE_KINDS)
            except BaseException:
                Path(to).unlink(missing_ok=True)        # not kept: the history is still here
                raise
            self.edits += 1
            try:
                self.db.execute("VACUUM")               # the space back to the disk: the copy holds it now
            except sqlite3.Error:
                pass

    def query(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def type_seen(self, type_code):
        r = self.query("SELECT COUNT(*) AS n, MIN(ts) AS first, MAX(ts) AS last, COUNT(DISTINCT hex) AS airframes "
                       "FROM sightings WHERE type=?", (type_code,))[0]
        counts = [c["n"] for c in self.query("SELECT COUNT(*) AS n FROM sightings WHERE type IS NOT NULL GROUP BY type")]
        airlines = self.query("SELECT airline_icao AS icao, MAX(airline) AS name, COUNT(*) AS n FROM sightings "
                              "WHERE type=? AND airline_icao IS NOT NULL GROUP BY airline_icao ORDER BY n DESC LIMIT 3",
                              (type_code,))
        return dict(r, of=self.count("1"), rank=1 + sum(c > r["n"] for c in counts) if r["n"] else None,
                    types=len(counts), airlines=airlines)

    def airframe_seen(self, hexid):
        return self.query("SELECT COUNT(*) AS n, MIN(ts) AS first FROM sightings WHERE hex=?", (hexid,))[0]

    def type_name(self, type_code):
        rows = self.query("SELECT type_name FROM sightings WHERE type=? AND type_name IS NOT NULL ORDER BY ts DESC LIMIT 1",
                          (type_code,))
        return rows[0]["type_name"] if rows else None

    def logbook(self, day, tz=None):
        """day: today in the place's zone, tz. Reads the whole table a dozen times (120 ms at a year's
        flyovers) and every screen asks each minute: kept until a flyover is added or changed, or the day turns."""
        kept = self._book
        if not kept or kept[:3] != (day, tz, self.edits):
            edits = self.edits
            kept = self._book = (day, tz, edits, self._logbook(day, tz))
        return copy.deepcopy(kept[3])          # the caller adds to its rows

    def flyovers(self, before=None, before_id=None, limit=50):
        """Newest first, by ts then id. With before_id, those that follow flyover (before, before_id) in that
        order, so a page never splits flyovers logged at the same time; with before alone, those older."""
        where, args = ("1", ()) if before is None else ("ts < ?", (before,)) if before_id is None else \
            ("ts < ? OR (ts = ? AND id < ?)", (before, before, before_id))
        rows = self.query(f"SELECT * FROM sightings WHERE {where} ORDER BY ts DESC, id DESC LIMIT ?", (*args, limit + 1))
        for r in rows:
            _shown(r)
        return rows[:limit], len(rows) > limit

    def _logbook(self, day, tz):
        def rec(col, order, where="1"):
            rows = self.query(
                f"SELECT callsign, flight, reg, hex, type, origin, dest, {col} AS value, ts FROM sightings "
                f"WHERE {col} IS NOT NULL AND {where} ORDER BY {col} {order} LIMIT 1")
            if not rows:
                return None
            r = rows[0]
            r["ident"] = airlines.ident(r["flight"], r["callsign"], r.pop("reg"), r.pop("hex"))
            return r

        def records(where):
            return {"highest": rec("alt_ft", "DESC", where), "lowest": rec("alt_ft", "ASC", where),
                    "fastest": rec("gs", "DESC", where), "closest": rec("min_dist_nm", "ASC", where),
                    "furthest_origin": rec("origin_nm", "DESC", where)}

        def kinds(where, args=(), first=""):
            # name and model from one entry, the newest with either, as the export and About take them
            return self.query(
                f"SELECT k.type, x.type_name AS name, x.model, k.n{first} FROM (SELECT type, COUNT(*) AS n, MIN(ts) AS first, "
                "(SELECT id FROM sightings WHERE type = s.type AND (type_name IS NOT NULL OR model IS NOT NULL) "
                "ORDER BY ts DESC, id DESC LIMIT 1) AS named "
                f"FROM sightings s WHERE {where} AND type IS NOT NULL GROUP BY type) k "
                "LEFT JOIN sightings x ON x.id = k.named ORDER BY k.n DESC", args)

        recent = self.query("SELECT * FROM sightings ORDER BY ts DESC, id DESC LIMIT 40")
        for r in recent:
            _shown(r)
        today = f"day='{day}'"
        return {
            "today": self.count("day=?", (day,)),
            "seats_today": self.seat_total("day=?", (day,)),
            "seats_total": self.seat_total("1"),
            "total": self.count("1"),
            "kept_since": self.query("SELECT MIN(ts) AS ts FROM sightings")[0]["ts"],
            "types": kinds("1", first=", k.first"),
            "types_today": kinds("day=?", (day,)),
            "airlines": self.query(
                "SELECT airline_icao AS icao, MAX(airline) AS name, COUNT(*) AS n FROM sightings "
                "WHERE airline_icao IS NOT NULL GROUP BY airline_icao ORDER BY n DESC"),
            "hours": [{"hour": h, "n": n} for h, n in sorted(Counter(
                days.hour(r["ts"], tz) for r in self.query("SELECT ts FROM sightings WHERE day=?", (day,))).items())],
            "records_today": records(today),
            "records_all": records("1"),
            "recent": recent,
        }
