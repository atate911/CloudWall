"""Where each aircraft has been: recent positions, its whole path since it came in range (kept
for every aircraft, so a tapped one shows all of it at once), and the day's heatmap.
"""
import math
import time
from collections import deque

from ..core import geo

TRAIL_POINTS = 30           # the ATC style's history dots
TRAIL_KEPT = 240            # positions kept: a four-minute tail even at the quickest polling (one a second)
PATH_STEP_NM = 0.15         # a path keeps a point each time the aircraft has moved this far,
PATH_CLIMB_FT = 300         # or climbed or descended this much,
PATH_POINTS = 1500          # up to this many
HEAT_JOIN_S = 90           # a position this soon after the last continues its heatmap line,
HEAT_JOIN_NM = 3           # if it is this near; otherwise a new line starts
HEAT_STEP_NM = 0.05        # a line keeps a point each time the aircraft has moved this far,
HEAT_TOLERANCE_NM = 0.02   # and, once finished, is simplified to stay this close to its path
HEAT_UNIT = 100            # lines are sent in hundredths of a nm east and north of home
HEAT_SAVE_S = 300          # the day's whole heatmap is written each time: every minute was 100 MB a day to an SD card
PRUNE_EVERY_S = 6 * 3600


class Tracks:
    def __init__(self, radius_nm, store, heat_nm=None):
        """heat_nm: how far out the heatmap keeps lines (the tracking radius when not given)."""
        self.radius_nm, self.store = radius_nm, store
        self.heat_nm = heat_nm or radius_nm
        self.trails = {}          # hex -> deque of (lat, lon, alt ft or None), every update
        self.paths = {}           # hex -> deque of (lat, lon, alt in hundreds of ft), since it came in range
        self.heat_day = time.strftime("%Y-%m-%d")
        # cached as "heat-paths", so an old heatmap kept as a grid of squares isn't misread
        saved = store.cache_get("heat-paths", self.heat_day, 2 * 86400)[1] or {}
        self.heat = list(saved.get("paths") or ())    # finished lines, each flat [x0, y0, x1, y1, ...] in HEAT_UNITs
        # each line's heights, hundreds of feet a point (null where unknown); a heatmap saved before had none
        self.heat_alts = list(saved.get("alts") or [None] * len(self.heat))
        self.heat_seen = set(saved.get("seen") or ())
        self.heat_live = {}       # hex -> [[(x, y), ...] in nm, time of its last point]: the line still being flown
        self.heat_saved = time.time()
        self.pruned = time.time() - PRUNE_EVERY_S + 300    # first prune a few minutes in

    def remember(self, airborne, now, beyond=()):
        """Extend each aircraft's trail, path and heatmap line. `beyond` (aircraft past the tracking
        radius) are on the heatmap too, out to heat_nm."""
        seen = set()
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        if day != self.heat_day:
            self.heat, self.heat_alts, self.heat_seen, self.heat_live, self.heat_day = [], [], set(), {}, day
        for a in list(beyond) + airborne:
            seen.add(a["hex"])
            if a.get("coasting"):       # carried on from its last report: nothing new, nothing forgotten
                continue
            trail = self.trails.setdefault(a["hex"], deque(maxlen=TRAIL_KEPT))
            trail.append((round(a["lat"], 4), round(a["lon"], 4), None if a.get("alt") is None else int(a["alt"])))   # (the side view draws its height)
            path = self.paths.setdefault(a["hex"], deque(maxlen=PATH_POINTS))
            alt = round(a["alt"] / 100) if a.get("alt") is not None else (path[-1][2] if path else 0)
            if (not path or abs(alt - path[-1][2]) * 100 >= PATH_CLIMB_FT
                    or geo.haversine_nm(path[-1][0], path[-1][1], a["lat"], a["lon"]) >= PATH_STEP_NM):
                path.append((round(a["lat"], 4), round(a["lon"], 4), alt))
        for a in airborne + [b for b in beyond if b.get("dist", 1e9) <= self.heat_nm]:
            if a.get("coasting"):
                continue
            x = a["dist"] * math.sin(math.radians(a["brg"]))
            y = a["dist"] * math.cos(math.radians(a["brg"]))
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
        """Extend an aircraft's heatmap line; a gap in the feed finishes it and starts another."""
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
        """(path, trail) for an aircraft: the trail its last TRAIL_POINTS positions."""
        return list(self.paths.get(hexid, ())), list(self.trails.get(hexid, ()))[-TRAIL_POINTS:]


def _simplified(pts, tol=HEAT_TOLERANCE_NM):
    """Douglas-Peucker: the fewest points that keep a line within tol (judged on x and y)."""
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
    """A simplified line: (flat [x0, y0, x1, y1, ...] in whole HEAT_UNITs, [height in hundreds of
    feet a point, or None where unknown] or None if none is known)."""
    kept = _simplified(pts)
    alts = [p[2] if len(p) > 2 else None for p in kept]
    return [round(v * HEAT_UNIT) for p in kept for v in p[:2]], (alts if any(a is not None for a in alts) else None)
