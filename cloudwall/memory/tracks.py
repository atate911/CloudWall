import math
import time
from collections import deque

from ..core import days, geo

TRAIL_POINTS = 30           # the ATC style's history dots
TRAIL_KEPT = 240            # a four-minute tail even at 1 s polling
PATH_STEP_NM = 0.15
PATH_CLIMB_FT = 300
PATH_POINTS = 1500
HEAT_JOIN_S = 90
HEAT_JOIN_NM = 3
HEAT_STEP_NM = 0.05
HEAT_TOLERANCE_NM = 0.02
HEAT_UNIT = 100            # lines are in hundredths of a nm east and north of home
HEAT_SAVE_S = 300          # the whole day is written each time: every minute would be 100 MB a day to an SD card
PRUNE_EVERY_S = 6 * 3600


class Tracks:
    def __init__(self, radius_nm, store, heat_nm=None, tz=None):
        """tz: the place's zone: the heatmap starts again at its midnight."""
        self.radius_nm, self.store, self.tz = radius_nm, store, tz
        self.heat_nm = heat_nm or radius_nm
        self.trails = {}          # hex -> deque of (lat, lon, alt ft or None)
        self.paths = {}           # hex -> deque of (lat, lon, alt hundreds of ft), since it came in range
        self.heat_day = days.day(time.time(), tz)
        saved = store.cache_get("heat-paths", self.heat_day, 2 * 86400)[1] or {}
        self.heat = list(saved.get("paths") or ())    # finished lines, each flat [x0, y0, x1, y1, ...] in HEAT_UNITs
        # each line's heights, hundreds of ft a point (None where unknown), or None
        self.heat_alts = list(saved.get("alts") or [None] * len(self.heat))
        self.heat_seen = set(saved.get("seen") or ())
        self.heat_live = {}       # hex -> [[(x, y, alt), ...] in nm, time of its last point]
        self.heat_saved = time.time()
        self.pruned = time.time() - PRUNE_EVERY_S + 300

    def remember(self, airborne, now, beyond=(), fixes=None):
        """fixes: hex -> {"dist", "brg"} of each new fix as reported, for the heatmap (what is shown may be moved on
        from it); None: each position given is one."""
        seen = set()
        day = days.day(now, self.tz)
        if day != self.heat_day:
            self.heat, self.heat_alts, self.heat_seen, self.heat_live, self.heat_day = [], [], set(), {}, day
        for a in list(beyond) + airborne:
            hexid = a["hex"]
            seen.add(hexid)
            if a.get("coasting"):       # carried on from its last report: nothing new, nothing forgotten
                continue
            trail = self.trails.get(hexid)
            if trail is None:
                trail = self.trails[hexid] = deque(maxlen=TRAIL_KEPT)
            alt_ft = a.get("alt")
            point = (round(a["lat"], 4), round(a["lon"], 4))
            trail.append((*point, None if alt_ft is None else int(alt_ft)))
            path = self.paths.get(hexid)
            if path is None:
                path = self.paths[hexid] = deque(maxlen=PATH_POINTS)
            alt = round(alt_ft / 100) if alt_ft is not None else (path[-1][2] if path else 0)
            if (not path or abs(alt - path[-1][2]) * 100 >= PATH_CLIMB_FT
                    or geo.haversine_nm(path[-1][0], path[-1][1], a["lat"], a["lon"]) >= PATH_STEP_NM):
                path.append((*point, alt))
        for a in airborne + [b for b in beyond if b.get("dist", 1e9) <= self.heat_nm]:
            fix = a if fixes is None else fixes.get(a["hex"])
            if a.get("coasting") or fix is None:
                continue
            brg = math.radians(fix["brg"])
            x = fix["dist"] * math.sin(brg)
            y = fix["dist"] * math.cos(brg)
            self._heat_line(a["hex"], x, y, now, None if a.get("alt") is None else round(a["alt"] / 100))
        for hexid in [h for h in self.trails if h not in seen]:
            del self.trails[hexid]
            self.paths.pop(hexid, None)
        flying = {a["hex"] for a in airborne} | {b["hex"] for b in beyond}      # one coasting keeps its line open
        for hexid in [h for h in self.heat_live if h not in flying]:
            self._finish(hexid)
        if now - self.heat_saved > HEAT_SAVE_S:
            self.heat_saved = now
            self.store.cache_put("heat-paths", self.heat_day, {"seen": sorted(self.heat_seen), "paths": self.heat, "alts": self.heat_alts})
        if now - self.pruned > PRUNE_EVERY_S:
            self.pruned = now
            self.store.prune()

    def _heat_line(self, hexid, x, y, now, alt=None):
        self.heat_seen.add(hexid)
        live = self.heat_live.get(hexid)
        if live and (now - live[1] > HEAT_JOIN_S or math.hypot(x - live[0][-1][0], y - live[0][-1][1]) > HEAT_JOIN_NM):
            self._finish(hexid)
            live = None
        if not live:
            self.heat_live[hexid] = [[(x, y, alt)], now]
            return
        live[1] = now
        if math.hypot(x - live[0][-1][0], y - live[0][-1][1]) >= HEAT_STEP_NM:
            live[0].append((x, y, alt))

    def _finish(self, hexid):
        live = self.heat_live.pop(hexid, None)
        if live and len(live[0]) > 1:
            line, alts = _packed(live[0])
            self.heat.append(line)
            self.heat_alts.append(alts)

    def heatmap(self):
        flying = [_packed(pts) for pts, _ in self.heat_live.values() if len(pts) > 1]
        return {"radius_nm": self.heat_nm, "aircraft": len(self.heat_seen), "unit": HEAT_UNIT,
                "paths": self.heat + [p for p, _ in flying], "alts": self.heat_alts + [a for _, a in flying]}

    def of(self, hexid):
        return list(self.paths.get(hexid, ())), list(self.trails.get(hexid, ()))[-TRAIL_POINTS:]


def _simplified(pts, tol=HEAT_TOLERANCE_NM):
    """Douglas-Peucker, on x and y."""
    if len(pts) < 3:
        return list(pts)
    keep, stack = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (x0, y0), (x1, y1) = pts[i][:2], pts[j][:2]
        L = math.hypot(x1 - x0, y1 - y0)
        far, at = 0.0, None
        for k in range(i + 1, j):
            px, py = pts[k][:2]
            d = abs((x1 - x0) * (y0 - py) - (x0 - px) * (y1 - y0)) / L if L else math.hypot(px - x0, py - y0)
            if d > far:
                far, at = d, k
        if at is not None and far > tol:
            keep.add(at)
            stack += [(i, at), (at, j)]
    return [pts[k] for k in sorted(keep)]


def _packed(pts):
    kept = _simplified(pts)
    alts = [p[2] if len(p) > 2 else None for p in kept]
    return [round(v * HEAT_UNIT) for p in kept for v in p[:2]], (alts if any(a is not None for a in alts) else None)
