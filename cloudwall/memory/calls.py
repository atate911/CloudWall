"""The radio's calls: each transmission a station heard and sent here, kept for the control board and
the screens to list and play. A row a call in calls.db; its audio (a WAV from a channel heard at once, an MP3 from the scan, as
RTLSDR-Airband writes those) beside it, in calls/<day>/.

Kept for [radio] keep_days, and never more than MAX_BYTES of audio: the oldest go first.
"""
import json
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


def _calls_v2(db):
    """Each call's outline, for the Scanner tab's log: its loudness in PEAKS steps, 0 to 100."""
    cols = {r["name"] for r in db.execute("PRAGMA table_info(calls)")}
    if "peaks" not in cols:
        db.execute("ALTER TABLE calls ADD COLUMN peaks TEXT")


PEAKS = 48


def peaks(wav, n=PEAKS):
    """A WAV's loudness in n steps along it, each 0 to 100 (the loudest step 100); None if unreadable."""
    import array
    import io
    import wave
    try:
        with wave.open(io.BytesIO(wav)) as w:
            if w.getsampwidth() != 2:
                return None
            pcm = array.array("h", w.readframes(w.getnframes()))
            step = max(1, w.getnchannels())
    except (wave.Error, EOFError, ValueError):
        return None
    if array.array("h", [1]).tobytes()[0] != 1:
        pcm.byteswap()
    pcm = pcm[::step]
    if not pcm:
        return None
    size = max(1, len(pcm) // n)
    out = [max(abs(x) for x in pcm[i:i + size]) for i in range(0, size * n, size) if pcm[i:i + size]]
    top = max(out) or 1
    return [round(100 * v / top) for v in out]


class Calls(Database):
    MIGRATIONS = [(1, _calls_v1), (2, _calls_v2)]

    def __init__(self, path, folder=None, clock=time.time):
        super().__init__(path)
        self.folder = Path(folder) if folder else (None if self.path == ":memory:" else Path(self.path).with_name("calls"))
        self.clock = clock
        self.mem = {}                        # id -> audio, for a store kept in memory (the demo, tests)

    def add(self, station, freq, channel, kind, start, end, level, audio, fmt="wav"):
        """Keep a call; returns its id."""
        if fmt not in TYPES:
            raise ValueError(f"a call's audio is one of {', '.join(TYPES)}")
        outline = peaks(audio) if fmt == "wav" else None
        with self.lock, self.db:
            cid = self.db.execute(
                "INSERT INTO calls(ts, end, station, freq, channel, kind, level, bytes, fmt, peaks) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (float(start), float(end), str(station)[:40], int(freq), str(channel)[:60], str(kind)[:20],
                 None if level is None else float(level), len(audio), fmt,
                 json.dumps(outline) if outline else None)).lastrowid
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

    def recent(self, limit=100, after=0, freq=None, since=None, before=None):
        """The latest calls, newest first: those after id `after` (or before id `before`), on `freq`
        (one, or a list), since a time. Each with its outline (`peaks`, a list, or None)."""
        where, args = ["id > ?"], [int(after)]
        if before:
            where.append("id < ?")
            args.append(int(before))
        if freq:
            freqs = [int(f) for f in (freq if isinstance(freq, (list, tuple, set)) else [freq])]
            where.append(f"freq IN ({','.join('?' * len(freqs))})")
            args += freqs
        if since:
            where.append("ts >= ?")
            args.append(float(since))
        with self.lock:
            rows = self.db.execute(f"SELECT id, ts, end, station, freq, channel, kind, level, peaks FROM calls "
                                   f"WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?", (*args, int(limit))).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["peaks"] = json.loads(d["peaks"]) if d["peaks"] else None
            except ValueError:
                d["peaks"] = None
            out.append(d)
        return out

    def buckets(self, since, step, n):
        """{freq: [seconds of talk in each of n spans of step seconds from `since`]}, for the sparklines."""
        with self.lock:
            rows = self.db.execute("SELECT freq, ts, end FROM calls WHERE ts >= ?", (float(since),)).fetchall()
        out = {}
        for freq, ts, end in rows:
            i = int((ts - since) // step)
            if 0 <= i < n:
                out.setdefault(freq, [0] * n)[i] += max(0.0, (end or ts) - ts)
        return {f: [round(v) for v in b] for f, b in out.items()}

    def forget(self, freq, before):
        """Forget a channel's calls that began before a time (a broadcast's, which nobody goes back over)."""
        with self.lock:
            gone = self.db.execute("SELECT id, file FROM calls WHERE freq=? AND ts<?", (int(freq), float(before))).fetchall()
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
        return len(gone)

    def last_heard(self):
        """{freq: when its last call ended}."""
        with self.lock:
            return {r[0]: r[1] for r in self.db.execute("SELECT freq, MAX(end) FROM calls GROUP BY freq")}

    def count(self, since):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM calls WHERE ts >= ?", (float(since),)).fetchone()[0]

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

    def size(self):
        """The calls' audio on disk, in bytes."""
        with self.lock:
            return self.db.execute("SELECT COALESCE(SUM(bytes), 0) FROM calls").fetchone()[0]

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
