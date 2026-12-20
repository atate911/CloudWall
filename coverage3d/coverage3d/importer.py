"""tar1090's positional-array layout is unverified, so it is skipped rather than guessed at."""
from __future__ import annotations

import glob
import gzip
import json
import logging
import os

from .filters import PointFilter
from .store import DAY

log = logging.getLogger("coverage3d.importer")


def _load(path: str):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rb") as f:
        return json.loads(f.read())


def _snapshots_from(doc, path):
    if isinstance(doc, dict) and isinstance(doc.get("aircraft"), list):
        if all(isinstance(a, dict) for a in doc["aircraft"][:20]) and "now" in doc:
            yield doc
        elif doc["aircraft"]:
            log.warning("%s: aircraft are positional arrays (unverified layout); skipped", path)
        return
    if isinstance(doc, dict) and isinstance(doc.get("files"), list):      # tar1090 chunk
        files = doc["files"]
        if files and isinstance(files[0], dict) and isinstance(files[0].get("aircraft"), list) \
                and files[0]["aircraft"] and isinstance(files[0]["aircraft"][0], dict):
            for s in files:
                yield s
        else:
            log.warning("%s: tar1090 chunk with positional-array layout; skipped "
                        "(inspect with zcat and add support before importing)", path)
        return
    log.warning("%s: unrecognised layout; skipped", path)


def expand_paths(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            out += sorted(glob.glob(os.path.join(p, "history_*.json")))
            out += [x for x in (os.path.join(p, n) for n in ("current_large.gz", "current_small.gz"))
                    if os.path.exists(x)]
        else:
            out.append(p)
    return out


def import_files(cfg, store, station, paths, band="1090") -> dict:
    files = expand_paths(paths)
    flt = PointFilter(station.lat, station.lon, station.antenna_asl_m, station.ground_elevation_m,
                      cfg.sampler, band)
    snaps = []
    for p in files:
        try:
            snaps += list(_snapshots_from(_load(p), p))
        except Exception as e:
            log.warning("%s: cannot read (%s)", p, e)
    snaps.sort(key=lambda s: s["now"])
    points = []
    for s in snaps:
        for ac in s.get("aircraft", ()):
            p = flt.process(ac, s["now"])
            if p:
                points.append(p)
    if not points:
        return {"files": len(files), "snapshots": len(snaps), "imported": 0, "duplicates": 0, "on_archived_days": 0}
    t0, t1 = min(p.t for p in points), max(p.t for p in points)
    have = store.existing_times(t0 - 2, t1 + 2)
    new = [p for p in points if (p.t, p.hex) not in have]
    archived = store.archived_days({p.t // DAY for p in new})
    fresh = [p for p in new if p.t // DAY not in archived]
    store.insert_points(fresh)
    store.invalidate_days({p.t // DAY for p in fresh})
    res = {"files": len(files), "snapshots": len(snaps), "imported": len(fresh),
           "duplicates": len(points) - len(new), "on_archived_days": len(new) - len(fresh)}
    log.info("import: %s", res)
    if res["on_archived_days"]:
        log.info("import: %d points left out: they fall on days kept only as daily totals, whose raw points "
                 "have expired, so those days can't take more", res["on_archived_days"])
    return res


def backfill_on_first_start(cfg, store, station) -> dict | None:
    if not cfg.sampler["backfill_on_start"] or store.total_points() or store.get_meta("backfilled"):
        return None
    d = cfg.sampler["backfill_dir"]
    if not d or not os.path.isdir(d):
        return None
    res = import_files(cfg, store, station, [d])
    store.set_meta("backfilled", "1")
    return res
