"""Following a car: outside every watched place, a temporary place set up around it, in memory only.

Each is anchored a little ahead of the car. Near its edge the next one is started and takes over once it has
positions, so the board never empties on the way. Inside a watched place, that place answers as ever."""
import copy
import logging
import math
import re
import secrets
import threading
import time
from collections import deque

from ..gather import tfr
from ..memory.logbook import Unkept
from ..picture import atc, viewer
from ..reference import placing
from .place import Place

log = logging.getLogger("cloudwall")
TOKEN = re.compile(r"[0-9a-z]{8,20}")
LIMIT = 4               # cars at once: each asks the public feeds
KEPT_S = 300            # a car not heard from this long is forgotten
WAIT_S = 15             # the next place takes over by then, positions or not
RADIUS_NM = 15          # at least: a smaller tracking radius would be crossed in minutes
SLACK_NM = 1.0          # this far inside a watched place before it takes over: no flipping at its edge
EASY, AHEAD = 0.7, 0.45     # of the way to where overhead is no longer covered: the next one starts; the anchor lies


class Road(Place):
    """Around a car. Its logbook, and what has been logged of a type or an airframe, are base's: nothing
    is logged on the way."""

    def __init__(self, cfg, store, source, shared, base, demo=False):
        super().__init__(cfg, store, source, shared, demo=demo, named=True)
        self.base, self.at = base, None
        self.when_idle = "pause"
        self.tracker.logbook = Unkept(store, cfg["airport"].get("tz"), lambda: base.tracker.today)

    def state(self, *args, **kw):
        s = super().state(*args, **kw)
        if s["observer"]:
            s["observer"]["words"] = None       # the next one is on its way: nothing to do about an edge
        return dict(s, following=True)

    def restrictions(self):
        found = super().restrictions()
        return tfr.measured(found, self.at) if self.at else found

    def logbook(self):
        return self.base.logbook()

    def flyovers(self, *args, **kw):
        return self.base.flyovers(*args, **kw)

    def about_type(self, type_code, hexid=None):
        return dict(self.base.about_type(type_code, hexid),
                    now=atc.describe(self.tracker.live(hexid), self.cfg["airport"]) if hexid else None)

    def take_over(self, was):
        """What the last place knew that holds here too, so tails and the landing direction carry on."""
        old, new = was.tracker, self.tracker
        with old.lock:
            new.tracks.trails = {h: deque(t, t.maxlen) for h, t in old.tracks.trails.items()}
            new.tracks.paths = {h: deque(p, p.maxlen) for h, p in old.tracks.paths.items()}
            new.trail_s, new.fast_seen = old.trail_s, dict(old.fast_seen)
            if was.cfg["airport"]["icao"] == self.cfg["airport"]["icao"]:
                new.flow, new.flow_at, new.flow_log, new.finals = old.flow, old.flow_at, list(old.flow_log), list(old.finals)
                self.weather, self.weather_full, self.airports = was.weather, was.weather_full, was.airports
        self.tfrs, self.contrails, self.temps = was.tfrs, was.contrails, was.temps


class Car:
    def __init__(self):
        self.place = None           # the one answering it; None: whatever its screen has chosen
        self.next = None            # the one to take over
        self.since = 0.0            # when next was first wanted
        self.asked = 0.0


def ahead(at, course, nm):
    if course is None:
        return dict(at)
    c = math.radians(course)
    return {"lat": round(at["lat"] + nm * math.cos(c) / 60, 3),
            "lon": round(at["lon"] + nm * math.sin(c) / (60 * math.cos(math.radians(at["lat"]))), 3)}


class Roads:
    """make(cfg, base) -> an unstarted Road; None where no public feed could cover one."""

    def __init__(self, cfg, places, make, clock=time.time):
        self.cfg = copy.deepcopy({k: v for k, v in cfg.items() if k != "places"})
        self.cfg["tracking"]["radius_nm"] = max(RADIUS_NM, cfg["tracking"]["radius_nm"])
        self.places, self.make, self.clock = places, make, clock
        self.reach_nm = self.cfg["tracking"]["radius_nm"] - self.cfg["tracking"]["overhead_nm"]
        self.lock = threading.Lock()
        self.cars = {}
        self.on_change = None

    def __iter__(self):
        return (p for car in list(self.cars.values()) for p in {car.place, car.next} if isinstance(p, Road))

    def get(self, pid):
        return next((p for p in self if p.id == pid), None)

    def follow(self, token, at, course=None):
        """(the place to answer the car at `at` from, or None for its screen's own; is another on its way)."""
        if not self.make or not at or not TOKEN.fullmatch(token or ""):
            return None, False
        with self.lock:
            now, before = self.clock(), set(self)
            self.cars = {t: c for t, c in self.cars.items() if now - c.asked <= KEPT_S}
            car = self.cars.get(token)
            if car is None:
                if len(self.cars) >= LIMIT:
                    car = None
                else:
                    car = self.cars[token] = Car()
            if car:
                car.asked = now
                try:
                    self._move(car, at, course, now)
                except Exception:
                    log.exception("couldn't set up a place around a car: its own place's sky is shown")
                    car.next = None
            after = set(self)
            for p in before - after:
                p.retire()
        if before != after and self.on_change:
            self.on_change()
        return (car.place, car.next is not None) if car else (None, False)

    def _move(self, car, at, course, now):
        want = self._wanted(car, at, course)
        if want is car.place:
            car.next = None
        else:
            if want is not car.next:
                car.next, car.since = want, now
            want.activity.touch()
            ready = now - want.tracker.status["updated"] <= 30 and want.tracker.status["ok"]
            lost = viewer.zone(car.place.cfg, at)[1] == "outside" if car.place else not isinstance(want, Road)
            if ready or lost or now - car.since > WAIT_S:
                car.place, car.next = want, None
        for p in (car.place, car.next):
            if isinstance(p, Road):
                p.at = at

    def _wanted(self, car, at, course):
        fixed = [p for p in (car.next, car.place) if p and not isinstance(p, Road)]
        best = viewer.best(self.places, at, fixed[0] if fixed else None)
        if best:
            t, (nm, _) = best.cfg["tracking"], viewer.zone(best.cfg, at)
            if nm <= t["radius_nm"] - t["overhead_nm"] - (0 if best in fixed else SLACK_NM):
                return best
        for p in (car.next, car.place):
            if isinstance(p, Road) and viewer.zone(p.cfg, at)[0] <= self.reach_nm * EASY:
                return p
        spot = ahead(at, course, self.reach_nm * AHEAD)
        # ~: no watched place's id has one; not guessable: it says where a car is
        home, airport = placing.entry(dict(spot, name="Around you"), "A car's place")
        road = self.make(placing.place_config(self.cfg, "~" + secrets.token_hex(6), home, airport), self.places.first)
        if car.place:
            road.take_over(car.place)
        road.at = at
        road.activity.touch()           # or its first poll waits for a screen
        road.start()
        log.info("following a car: a place set up around it, by %s", road.cfg["airport"]["icao"])
        return road
