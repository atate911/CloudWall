"""The aircraft types the logbooks have seen, how often, and what CloudWall knows of each: which
types matter most over the house, and which of them it lacks a drawing, measurements, a wake
category, a seat count or a write-up for. `cloudwall types` prints it; the control board's Backups
page downloads it."""
import sqlite3
import time
from collections import Counter
from pathlib import Path

from .. import __version__
from ..core import config
from ..reference import about, aircraft, drawings
from ..reference.seats import seats

ROWS = "SELECT type, type_name, model, hex, airline_icao, airline, ts FROM sightings"
ASPECTS = ("drawing", "measurements", "wake", "seats", "write_up")     # in the order they matter to the screens


def logbook_files(cfg):
    """Every logbook beside the house's (each other place's is there too)."""
    db = Path(cfg["storage"]["db_path"] or config.default_db_path()).expanduser()
    return sorted(f for f in db.parent.glob("*.db") if f.is_file()) if db.parent.is_dir() else []


def read_file(path):
    """A logbook file's flyovers, read without changing it; [] for a file that keeps none (calls.db)."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='sightings'").fetchone():
            return []
        return [dict(r) for r in con.execute(ROWS)]
    finally:
        con.close()


def known(code):
    """What CloudWall has for a type, and what it lacks."""
    shape, seat = aircraft.shape(code), seats(None, code)
    has = {"drawing": code in drawings.drawn(), "measurements": shape["known"], "wake": aircraft.wake(code),
           "seats": seat["n"] if seat else None, "write_up": code in about.covered()}
    return {**has, "shape": shape["shape"], "icon": aircraft.icon(code), "rare": aircraft.rare(code)}, \
        [k for k in ASPECTS if not has[k]]


def export(logbooks):
    """logbooks: [(name, [flyover rows])]. The types seen, most first, each with what CloudWall knows of it."""
    day = lambda ts: time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else None
    by, untyped = {}, Counter()
    total = 0
    for _, rows in logbooks:
        for r in rows:
            total += 1
            code = (r["type"] or "").strip().upper()
            if not code:
                untyped[(r["type_name"] or r["model"] or "").strip() or "(nothing known)"] += 1
                continue
            t = by.setdefault(code, {"n": 0, "hexes": set(), "first": None, "last": None, "name": None, "seen": 0,
                                     "airlines": Counter(), "airline_names": {}})
            ts = r["ts"] or 0
            t["n"] += 1
            t["hexes"].add(r["hex"])
            t["first"] = ts if t["first"] is None else min(t["first"], ts)
            t["last"] = ts if t["last"] is None else max(t["last"], ts)
            if (r["type_name"] or r["model"]) and ts >= t["seen"]:      # the name it was last logged under
                t["name"], t["seen"] = r["type_name"] or r["model"], ts
            if r["airline_icao"]:
                t["airlines"][r["airline_icao"]] += 1
                t["airline_names"][r["airline_icao"]] = r["airline"] or t["airline_names"].get(r["airline_icao"])
    typed = sum(t["n"] for t in by.values())
    types, lacking = [], Counter()
    for code, t in sorted(by.items(), key=lambda kv: (-kv[1]["n"], kv[0])):
        has, missing = known(code)
        for k in missing:
            lacking[k] += t["n"]
        types.append({"type": code, "name": t["name"], "flyovers": t["n"], "percent": round(100 * t["n"] / typed, 2),
                      "airframes": len(t["hexes"]), "first": day(t["first"]), "last": day(t["last"]),
                      "airlines": [{"icao": a, "name": t["airline_names"].get(a), "flyovers": n}
                                   for a, n in t["airlines"].most_common(3)],
                      "cloudwall": has, "missing": missing})
    return {
        "made": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "cloudwall": __version__,
        "logbooks": [name for name, _ in logbooks],
        "flyovers": total, "with_type": typed, "types": len(types),
        # of the flyovers with a type, how many were of a type CloudWall has each thing for
        "covered_percent": {k: round(100 * (typed - lacking[k]) / typed, 1) if typed else None for k in ASPECTS},
        "types_missing": {k: [t["type"] for t in types if k in t["missing"]] for k in ASPECTS},
        "seen": types,
        "without_type": [{"name": name, "flyovers": n} for name, n in untyped.most_common(50)],
    }


def from_files(cfg):
    """The export from the logbook files on this machine (what `cloudwall types` reads)."""
    books = []
    for f in logbook_files(cfg):
        rows = read_file(f)
        if rows:
            books.append((f.name, rows))
    return export(books)
