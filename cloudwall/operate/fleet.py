import sqlite3
import time
from collections import Counter

from .. import __version__
from ..core import config
from ..reference import about, aircraft, drawings
from ..reference.seats import seats

ROWS = "SELECT type, type_name, model, hex, airline_icao, airline, ts, day FROM sightings"
ASPECTS = ("drawing", "measurements", "wake", "seats", "write_up")     # most important first


def logbook_files(cfg):
    return config.logbook_files(cfg["storage"]["db_path"] or config.default_db_path())


def read_file(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='sightings'").fetchone():
            return []
        return [dict(r) for r in con.execute(ROWS)]
    finally:
        con.close()


def known(code):
    shape, seat = aircraft.shape(code), seats(None, code)
    has = {"drawing": code in drawings.drawn(), "measurements": shape["known"], "wake": aircraft.wake(code),
           "seats": seat["n"] if seat else None, "write_up": code in about.covered()}
    return {**has, "shape": shape["shape"], "icon": aircraft.icon(code), "rare": aircraft.rare(code)}, \
        [k for k in ASPECTS if not has[k]]


def export(logbooks):
    """logbooks: [(name, [flyover rows])]. Dates are each flyover's day, in its place's calendar."""
    by, untyped = {}, Counter()
    total = 0
    for _, rows in logbooks:
        for r in rows:
            total += 1
            code = (r["type"] or "").strip().upper()
            if not code:
                untyped[(r["type_name"] or r["model"] or "").strip() or "(nothing known)"] += 1
                continue
            t = by.setdefault(code, {"n": 0, "hexes": set(), "first": None, "last": None, "first_day": None, "last_day": None,
                                     "name": None, "seen": 0, "airlines": Counter(), "airline_names": {}})
            ts = r["ts"] or 0
            t["n"] += 1
            t["hexes"].add(r["hex"])
            if t["first"] is None or ts < t["first"]:
                t["first"], t["first_day"] = ts, r["day"]
            if t["last"] is None or ts >= t["last"]:
                t["last"], t["last_day"] = ts, r["day"]
            if (r["type_name"] or r["model"]) and ts >= t["seen"]:      # the name last logged under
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
                      "airframes": len(t["hexes"]), "first": t["first_day"], "last": t["last_day"],
                      "airlines": [{"icao": a, "name": t["airline_names"].get(a), "flyovers": n}
                                   for a, n in t["airlines"].most_common(3)],
                      "cloudwall": has, "missing": missing})
    return {
        "made": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "cloudwall": __version__,
        "logbooks": [name for name, _ in logbooks],
        "flyovers": total, "with_type": typed, "types": len(types),
        # of typed flyovers, the share whose type CloudWall has each aspect for
        "covered_percent": {k: round(100 * (typed - lacking[k]) / typed, 1) if typed else None for k in ASPECTS},
        "types_missing": {k: [t["type"] for t in types if k in t["missing"]] for k in ASPECTS},
        "seen": types,
        "without_type": [{"name": name, "flyovers": n} for name, n in untyped.most_common(50)],
    }


def from_files(cfg):
    books = []
    for f in logbook_files(cfg):
        rows = read_file(f)
        if rows:
            books.append((f.name, rows))
    return export(books)
