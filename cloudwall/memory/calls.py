"""The radio's calls: each transmission a station heard and sent here, kept for the control board and
the screens to list and play. A row a call in calls.db; its audio (a WAV from a channel heard at once, an MP3 from the scan, as
RTLSDR-Airband writes those) beside it, in calls/<day>/.

Kept for [radio] keep_days, and never more than MAX_BYTES of audio: the oldest go first.
"""
import re
import time
from pathlib import Path

from ..core.db import Database

MAX_BYTES = 2 * 1024 ** 3
TYPES = {"wav": "audio/wav", "mp3": "audio/mpeg"}


def _calls_v1(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS calls(
        id INTEGER PRIMARY KEY, ts REAL, end REAL, station TEXT, freq INTEGER, channel TEXT, kind TEXT,
        level REAL, bytes INTEGER, fmt TEXT, file TEXT);
    CREATE INDEX IF NOT EXISTS calls_ts ON calls(ts);
    CREATE INDEX IF NOT EXISTS calls_freq ON calls(freq);
    """)


class Calls(Database):
    MIGRATIONS = [(1, _calls_v1)]

    def __init__(self, path, folder=None, clock=time.time):
        super().__init__(path)
        self.folder = Path(folder) if folder else (None if self.path == ":memory:" else Path(self.path).with_name("calls"))
        self.clock = clock
        self.mem = {}                        # id -> audio, for a store kept in memory (the demo, tests)

    def add(self, station, freq, channel, kind, start, end, level, audio, fmt="wav"):
        """Keep a call; returns its id."""
        if fmt not in TYPES:
            raise ValueError(f"a call's audio is one of {', '.join(TYPES)}")
        with self.lock, self.db:
            cid = self.db.execute(
                "INSERT INTO calls(ts, end, station, freq, channel, kind, level, bytes, fmt) VALUES(?,?,?,?,?,?,?,?,?)",
                (float(start), float(end), str(station)[:40], int(freq), str(channel)[:60], str(kind)[:20],
                 None if level is None else float(level), len(audio), fmt)).lastrowid
        if self.folder is None:
            self.mem[cid] = bytes(audio)
            return cid
        day = time.strftime("%Y%m%d", time.localtime(start))
        rel = f"{day}/{cid}.{fmt}"
        path = self.folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(audio)
        with self.lock, self.db:
            self.db.execute("UPDATE calls SET file=? WHERE id=?", (rel, cid))
        return cid

    def recent(self, limit=100, after=0, freq=None, since=None):
        """The latest calls, newest first: those after id `after`, on `freq`, since a time."""
        where, args = ["id > ?"], [int(after)]
        if freq:
            where.append("freq = ?")
            args.append(int(freq))
        if since:
            where.append("ts >= ?")
            args.append(float(since))
        with self.lock:
            rows = self.db.execute(f"SELECT id, ts, end, station, freq, channel, kind, level FROM calls "
                                   f"WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?", (*args, int(limit))).fetchall()
        return [dict(r) for r in rows]

    def activity(self, since):
        """{freq: (calls, seconds, last)} since a time, for each channel heard."""
        with self.lock:
            rows = self.db.execute("SELECT freq, COUNT(*), SUM(end - ts), MAX(end) FROM calls WHERE ts >= ? GROUP BY freq",
                                   (float(since),)).fetchall()
        return {r[0]: (r[1], r[2] or 0, r[3]) for r in rows}

    def audio(self, cid):
        """(a call's audio, its media type), or None."""
        with self.lock:
            row = self.db.execute("SELECT file, fmt FROM calls WHERE id=?", (int(cid),)).fetchone()
        if not row:
            return None
        ctype = TYPES.get(row["fmt"] or "wav", "audio/wav")
        if self.folder is None:
            got = self.mem.get(int(cid))
            return (got, ctype) if got is not None else None
        if not row["file"] or not re.fullmatch(r"\d{8}/\d+\.(wav|mp3)", row["file"]):
            return None
        try:
            return (self.folder / row["file"]).read_bytes(), ctype
        except OSError:
            return None

    def prune(self, keep_days=7, max_bytes=MAX_BYTES):
        """Forget calls older than keep_days, then the oldest until the audio fits max_bytes. Returns how many."""
        cut = self.clock() - keep_days * 86400
        with self.lock:
            old = self.db.execute("SELECT id, file FROM calls WHERE ts < ?", (cut,)).fetchall()
            total = self.db.execute("SELECT COALESCE(SUM(bytes), 0) FROM calls WHERE ts >= ?", (cut,)).fetchone()[0]
            over = []
            if total > max_bytes:
                for r in self.db.execute("SELECT id, file, bytes FROM calls WHERE ts >= ? ORDER BY id", (cut,)):
                    if total <= max_bytes:
                        break
                    over.append(r)
                    total -= r["bytes"] or 0
        gone = [*old, *over]
        for r in gone:
            self.mem.pop(r["id"], None)
            if self.folder is not None and r["file"]:
                try:
                    (self.folder / r["file"]).unlink()
                except OSError:
                    pass
        if gone:
            with self.lock, self.db:
                self.db.executemany("DELETE FROM calls WHERE id=?", [(r["id"],) for r in gone])
        if self.folder is not None and self.folder.is_dir():
            for d in self.folder.iterdir():          # a day's folder left empty
                try:
                    d.rmdir()
                except OSError:
                    pass
        return len(gone)
