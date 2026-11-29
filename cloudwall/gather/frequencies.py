"""The radio frequencies of the airports near a place, from OurAirports' public-domain tables: every
airport with its position, and every frequency listed against one. Both are downloaded when first
asked for and kept for KEEP_S; an older copy is used while a new one can't be had.
"""
import csv
import io
import logging
import math
import os
import threading
import time
from pathlib import Path

from ..core.geo import haversine_nm
from ..core.http import get_text

log = logging.getLogger(__name__)

BASE = "https://davidmegginson.github.io/ourairports-data/"
TABLES = {"airports": BASE + "airports.csv", "frequencies": BASE + "airport-frequencies.csv"}
KEEP_S = 30 * 86400
TIMEOUT_S = 60           # the airports table is about 12 MB


class Frequencies:
    def __init__(self, folder=None, fetch=get_text, clock=time.time):
        self.folder = Path(folder) if folder else None
        self.fetch, self.clock = fetch, clock
        self.lock = threading.Lock()
        self.mem = {}                    # name -> (when fetched, text), without a folder
        self.parsed = {}                 # name -> (its stamp, rows)

    def _text(self, name):
        """A table's text, and when it was fetched."""
        path = self.folder / f"ourairports-{name}.csv" if self.folder else None
        have = None
        if path and path.exists():
            have = (path.stat().st_mtime, None)
        elif name in self.mem:
            have = self.mem[name]
        if have is None or self.clock() - have[0] > KEEP_S:
            try:
                text = self.fetch(TABLES[name], timeout=TIMEOUT_S)
                if "\n" not in text[:2000]:
                    raise ValueError(f"{TABLES[name]} isn't a table")
                if path:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_name(path.name + ".tmp")
                    tmp.write_text(text, encoding="utf-8")
                    os.replace(tmp, path)
                    have = (path.stat().st_mtime, text)
                else:
                    have = self.mem[name] = (self.clock(), text)
            except Exception as e:
                if have is None:
                    raise
                log.warning("couldn't refresh OurAirports' %s (%s): using the copy from %s", name, e,
                            time.strftime("%Y-%m-%d", time.localtime(have[0])))
        if have[1] is None:
            have = (have[0], path.read_text(encoding="utf-8"))
        return have

    def _rows(self, name, keep):
        """The table's rows, as `keep(row)` gives them (None: left out), worked out once a download."""
        with self.lock:
            when, text = self._text(name)
            got = self.parsed.get(name)
            if got is None or got[0] != when:
                rows = [x for x in (keep(r) for r in csv.DictReader(io.StringIO(text))) if x is not None]
                self.parsed[name] = got = (when, rows)
            return got[1], when

    def near(self, lat, lon, radius_nm):
        """The airports within radius_nm that list a frequency, nearest first: [{"ident", "code", "name",
        "type", "nm", "frequencies": [{"mhz", "type", "description"}]}], and when the tables were fetched."""
        def airport(r):
            if r.get("type") == "closed":
                return None
            try:
                return (r["ident"], float(r["latitude_deg"]), float(r["longitude_deg"]),
                        r.get("iata_code") or r.get("local_code") or r["ident"], r.get("name") or r["ident"], r.get("type") or "")
            except (KeyError, ValueError):
                return None

        def frequency(r):
            ident = r.get("airport_ident")
            return (ident, r.get("frequency_mhz") or "", r.get("type") or "", (r.get("description") or "").strip()) if ident else None

        airports, when = self._rows("airports", airport)
        reach = radius_nm / 60
        wide = reach / max(0.05, math.cos(math.radians(lat)))
        close = {}
        for ident, alat, alon, code, name, kind in airports:
            if abs(alat - lat) <= reach and abs(alon - lon) <= wide:
                nm = haversine_nm(lat, lon, alat, alon)
                if nm <= radius_nm:
                    close[ident] = {"ident": ident, "code": code, "name": name, "type": kind, "nm": round(nm, 1), "frequencies": []}
        freqs, fwhen = self._rows("frequencies", frequency)
        for ident, mhz, kind, about in freqs:
            if ident in close:
                close[ident]["frequencies"].append({"mhz": mhz, "type": kind, "description": about})
        out = sorted((a for a in close.values() if a["frequencies"]), key=lambda a: a["nm"])
        return out, min(when, fwhen)
