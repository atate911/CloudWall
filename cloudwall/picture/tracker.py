import logging
import math
import re
import threading
import time

from ..core import geo
from ..gather import contrails as contrail_mod
from ..gather.weather_words import long_point
from . import situation
from ..reference import aircraft, airlines, placing
from .details import Details, named
from ..memory.logbook import Logbook
from ..memory.tracks import Tracks

log = logging.getLogger("cloudwall.tracker")

# squawk -> (badge, headline, meaning)
EMERGENCIES = {
    "7700": ("EMERGENCY 7700", "Emergency", "The crew has declared an emergency."),
    "7600": ("RADIO FAIL 7600", "Radio failure", "The crew has lost radio contact with air traffic control."),
    "7500": ("HIJACK 7500", "Hijack code", "The code for unlawful interference. It is occasionally set by mistake "
                                           "and corrected within seconds."),
}
EMERGENCY_STATUS = {"general": "7700", "nordo": "7600", "unlawful": "7500"}
EMERGENCY_CONFIRM = 2       # reports running, each of a new fix: one stray code isn't enough
LOOKAHEAD_S = 10 * 60
STRAIGHT_OVER_NM = 0.3      # passing closer than this is straight overhead
STALE_SECONDS = 60
RADAR_RANGES = (20, 30)     # nm
HEAT_REACH = 2              # x tracking radius: heatmap reach, and how far the feed is asked
RANGE_HOLD_S = 90
PIN_HOLD_S = 15
HEX = re.compile(r"[~0-9a-z]{1,10}")    # as a screen sends one: ~ for an address the feed made up
PIN_GRACE_S = 30
FLOW_KEEP_S = 60 * 60       # not seen again this long, the landing direction lapses
FLOW_SEEN_S = 3 * 60        # a new one needs two sightings within this: two arrivals, or one on two updates
FINAL_OUT_NM, FINAL_WIDE_NM = 10, 1.5   # an arrival counts this far out at most, this close to the centreline
FLOW_LOG_S = 30 * 3600      # the Weather tab shows a day
LOW_FT, LOW_KT = 10_000, 250  # 14 CFR 91.117, indicated
WIND_KT = 60                # tailwind allowed for: the feed gives only ground speed
FAST_KEEP_S = 30 * 60       # stays a fighter this long after (slowing to land)


def emergency_code(a):
    return a.get("squawk") if a.get("squawk") in EMERGENCIES else EMERGENCY_STATUS.get(a.get("emergency_status"))


def too_fast_low(a):
    """True airspeed runs ~2% over indicated per 1,000 ft."""
    alt, gs = a.get("alt"), a.get("gs")
    return (not a["on_ground"] and alt is not None and gs is not None and alt < LOW_FT
            and gs > LOW_KT * (1 + 0.02 * max(alt, 0) / 1000) + WIND_KT)


def unidentified(a):
    """A category ending in 0 means "no information"."""
    category = a.get("category") or ""
    return not (a.get("type") or a.get("desc") or a.get("type_name") or a.get("airline") or a.get("icon")
                or (category and not category.endswith("0")))


def closest_alt(a):
    """ft at closest approach, climbing or descending as now; None without an altitude."""
    return None if a["alt"] is None else max(0, a["alt"] + (a.get("vrate") or 0) * a["cpa_s"] / 60)


def pass_words(a, home):
    """Where it passes nearest: "straight overhead, at 2,100 ft", "3.3 nm to the north, about 12° up, at
    4,500 ft"; None once past."""
    if a["cpa_s"] <= 0:
        return None
    alt = closest_alt(a)
    if a["cpa_nm"] < STRAIGHT_OVER_NM:
        where = "straight overhead"
    else:
        x, y = geo.local_xy(home["lat"], home["lon"], a["lat"], a["lon"])
        nm, track = a["gs"] * a["cpa_s"] / 3600, math.radians(a["track"])
        brg = math.degrees(math.atan2(x + nm * math.sin(track), y + nm * math.cos(track)))
        where = f"{a['cpa_nm']:.1f} nm to the {long_point(brg)}"
        if alt is not None:
            where += f", about {round(geo.elevation_deg(a['cpa_nm'], alt, home.get('elevation_ft', 0)))}° up"
    return where if alt is None else f"{where}, at {round(alt / 100) * 100:,} ft"


MAX_PINS = 40


class Tracker:
    def __init__(self, cfg, store, enricher):
        if "runways" not in cfg["airport"]:      # tests, scripts: not via placing.places
            cfg = placing.complete_place(cfg)
        self.cfg, self.store, self.enricher = cfg, store, enricher
        self.home = cfg["home"]
        self.details = Details(cfg, enricher)
        tz = cfg["airport"].get("tz")
        self.logbook = Logbook(store, tz)
        self.tracks = Tracks(cfg["tracking"]["radius_nm"], store, heat_nm=cfg["tracking"]["radius_nm"] * HEAT_REACH, tz=tz)
        self.lock = threading.Lock()
        self.aircraft = []
        self.beyond = []          # past the tracking radius: radar and Look up
        self.range_wanted = {}    # nm -> when last asked
        self.updated_at = None
        self.trail_s = None       # s between trail samples, smoothed
        self.hero_hex = None
        self.said = {}            # medical.py's hospital claims
        self.pins = {}            # hex -> when last asked
        self.pinned_now = set()
        self.looks = {}           # hex -> when a phone's Look up last showed it, or had it next
        self.flow = None
        self.flow_at = 0.0
        self.flow_log = []        # [{time, dir, runways}]; dir None once it lapses
        self.finals = []          # [(time, hex, (dir, runways))]: lined up on final, the last FLOW_SEEN_S
        self.complained = 0.0
        self.storage_said = 0.0
        self.storage_error = None
        self.today = (0, 0)       # (flyovers, seats)
        # health watcher: traffic but none near means [home] is wrong
        self.vitals = {"since": time.time(), "updates": 0, "aircraft": 0, "closest_nm": None}
        self._stored("the logbook", lambda: store.days_in(tz))
        self._stored("the logbook", lambda: setattr(self, "today", self.logbook.today()))
        self.every = cfg["tracking"]["poll_seconds"]     # set by the place's loop
        self.status = {"source": None, "ok": False, "updated": 0, "error": None, "storage": None, "every": self.every}
        self.paused = False       # the place's loop asks for nothing: no screen open
        self.resumed = 0.0        # when it last asked again after a pause
        self.fixes = {}           # hex -> its last fix as reported: see _fixes
        self.emergency_seen = {}  # (hex, code) -> (reports running, first seen)
        self.fast_seen = {}       # hex -> when last too fast and low, unidentified
        self.emergency = []

    def _on_ground(self, a):
        """Many transponders never report "on ground"; helicopters fly slowly on purpose."""
        if a["on_ground"]:
            return True
        alt, gs, field = a["alt"], a.get("gs"), self.home.get("elevation_ft", 0)
        if alt is None or gs is None:
            return False
        if a.get("category") == "A7":
            return gs < 10 and alt < field + 100
        return gs < 45 and alt < field + 400

    @staticmethod
    def _measure(a, o):
        """Distance, direction, angle above the horizon and closest approach, as seen from o."""
        a["dist"] = geo.haversine_nm(o["lat"], o["lon"], a["lat"], a["lon"])
        a["brg"] = geo.bearing_deg(o["lat"], o["lon"], a["lat"], a["lon"])
        a["compass"] = geo.compass(a["brg"])
        a["elev"] = (geo.elevation_deg(a["dist"], a["alt"], o.get("elevation_ft", 0))
                     if a["alt"] is not None else None)
        a["cpa_s"], a["cpa_nm"] = geo.cpa(o["lat"], o["lon"], a["lat"], a["lon"], a.get("track"), a.get("gs"))

    def _derive(self, a):
        if self._on_ground(a):
            a["on_ground"] = True
        self._measure(a, self.home)
        a["cwt"] = aircraft.wake(a.get("type"))
        icon = aircraft.icon(a.get("type"), a.get("desc"), a.get("category"))
        if icon:
            a["icon"] = icon
        colors = airlines.colors(a.get("callsign"))
        if colors:
            a["colors"] = colors
        v = a.get("vrate") or 0
        a["phase"] = ("ground" if a["on_ground"] else
                      "climbing" if v > 300 else "descending" if v < -300 else "level")
        code = emergency_code(a)
        a["emergency"] = EMERGENCIES[code][0] if code else None
        if code:
            a["spc"] = code

    def _over(self, a, nm, alt):
        """The one test of overhead: of the shown position for the card, of the fix as reported for the logbook,
        of closest approach for what's next."""
        t = self.cfg["tracking"]
        return (not a["on_ground"] and alt is not None and nm <= t["overhead_nm"] and alt <= t["max_overhead_alt_ft"]
                and geo.elevation_deg(nm, alt, self.home.get("elevation_ft", 0)) >= 2)

    def _soon(self, a):
        return 0 < a["cpa_s"] <= LOOKAHEAD_S and self._over(a, a["cpa_nm"], closest_alt(a))

    def _overhead(self, a):
        return self._over(a, a["dist"], a["alt"])

    def _pick_hero(self, by_hex, was):
        """was: the one shown overhead last, kept unless another is well higher."""
        cands = [a for a in by_hex.values() if self._overhead(a)]
        if not cands:
            return None
        best = max(cands, key=lambda a: a["elev"])
        cur = by_hex.get(was)
        if cur and self._overhead(cur) and best["elev"] < cur["elev"] + 12:
            return cur["hex"]
        return best["hex"]

    def _update_flow(self, aircraft, now=None):
        """An arrival counts only short of the threshold, lined up on final. A new direction needs two
        sightings within FLOW_SEEN_S, and more arrivals then than any other way. aircraft: those with a new fix
        this update; a fix given again, or a coasted copy, is no new sighting."""
        now = now or time.time()
        if self.flow and now - self.flow_at > FLOW_KEEP_S:
            self.flow = None
            self._log_flow(self.flow_at, None, None)
        ap = self.cfg["airport"]
        ways = situation.landing_ways(ap, None)
        if not ways:
            return
        off = lambda a, b: abs((a - b + 180) % 360 - 180)
        field = ap.get("elevation_ft") or 0
        cur = self.flow and (self.flow["dir"], self.flow["runways"])
        self.finals = [f for f in self.finals if now - f[0] <= FLOW_SEEN_S]
        for a in aircraft:
            if (a["on_ground"] or a["alt"] is None or a["alt"] - field > 4000 or a.get("track") is None
                    or (a.get("vrate") or 0) > -200 or (a.get("gs") or 0) < 110):
                continue
            best = None
            for w in ways:
                along, lateral = situation.off_final(a, w)
                if (off(a["track"], w[3]) < 25 and 0 < along <= FINAL_OUT_NM and lateral <= FINAL_WIDE_NM
                        and (best is None or lateral < best[0])):
                    best = (lateral, w[3])
            if best is None:
                continue
            word = ("north", "east", "south", "west")[round(best[1] / 90) % 4]
            way = (word, " / ".join(sorted(w[0] for w in ways if off(w[3], best[1]) < 10)))      # parallels
            self.finals.append((now, a["hex"], way))
            if way == cur:
                self.flow_at = now
        count = {}                # way -> (arrivals, sightings)
        for _, hexid, way in self.finals:
            planes, n = count.get(way, (set(), 0))
            count[way] = (planes | {hexid}, n + 1)
        new = max(count, key=lambda w: (len(count[w][0]), count[w][1]), default=None)
        if (new and new != cur and count[new][1] >= 2
                and all(len(count[w][0]) < len(count[new][0]) for w in count if w != new)):
            word, runways = new
            self._log_flow(now, word, runways)
            self.flow = {"dir": word, "label": f"{word.capitalize()} flow", "runways": runways}
            self.flow_at = now

    def _log_flow(self, t, word, runways):
        if self.flow_log and (self.flow_log[-1]["dir"], self.flow_log[-1]["runways"]) == (word, runways):
            return                                  # unchanged, e.g. after a restart
        self.flow_log.append({"time": t, "dir": word, "runways": runways})
        keep = t - FLOW_LOG_S
        while len(self.flow_log) > 1 and self.flow_log[1]["time"] < keep:      # the one in force at the start stays
            self.flow_log.pop(0)

    def ranges(self):
        r = self.cfg["tracking"]["radius_nm"]
        return sorted({r, *(x for x in RADAR_RANGES if x > r)})

    def want_range(self, nm, square=False, reach=1.0):
        """square: corners reach √2 as far; reach: the Map view's or chart radar's corner factor (max 3)."""
        if nm in self.ranges():
            far = max(math.sqrt(2) if square else 1, min(max(float(reach or 1), 1), 3))
            self.range_wanted[round(nm * far, 1)] = time.time()

    def fetch_radius(self):
        now = time.time()
        # a copy: server threads add to it meanwhile
        recent = [nm for nm, at in list(self.range_wanted.items()) if now - at < RANGE_HOLD_S]
        return max([self.cfg["tracking"]["radius_nm"] * HEAT_REACH, *recent])

    def want_pin(self, hexid):
        if isinstance(hexid, str) and HEX.fullmatch(hexid):
            if hexid not in self.pins and len(self.pins) >= MAX_PINS:
                return
            self.pins[hexid] = time.time()

    def want_look(self, hexes):
        """What phones show on Look up, or have next: looked up while asked (free sources only), wherever
        they are, so a swipe finds the photo and route already there."""
        now = time.time()
        for h in hexes:
            if isinstance(h, str) and HEX.fullmatch(h) and (h in self.looks or len(self.looks) < MAX_PINS):
                self.looks[h] = now

    def _pins_wanted(self, now):
        # a copy: server threads add to it meanwhile
        return {h for h, at in list(self.pins.items()) if now - at < PIN_HOLD_S}

    def _coast(self, here, now):
        """Followed flights the feed left out, dead-reckoned for up to PIN_GRACE_S; "coasting" = since when."""
        out, last = [], self.status["updated"]
        for a in self.aircraft:
            if a["hex"] not in self.pinned_now or a["hex"] in here or a["on_ground"] or not last:
                continue
            since = a.get("coasting") or last
            if now - since > PIN_GRACE_S:
                continue
            b = dict(a, coasting=since)
            nm, track = (a.get("gs") or 0) * (now - last) / 3600, math.radians(a.get("track") or 0)
            b["lat"] = a["lat"] + nm * math.cos(track) / 60
            b["lon"] = a["lon"] + nm * math.sin(track) / (60 * math.cos(math.radians(a["lat"])))
            self._derive(b)
            if b["dist"] <= self.cfg["tracking"]["radius_nm"]:
                out.append(b)
        return out

    def _left_out(self, what, a, e):
        if time.time() - self.complained > 60:
            self.complained = time.time()
            log.warning("%s of %s couldn't be worked out (%s: %s): going on without",
                        what, a.get("hex"), type(e).__name__, e)

    def flush_logbook(self):
        with self.lock:
            self._stored("the logbook", self.logbook.flush)

    def _stored(self, what, write):
        try:
            write()
            return True
        except Exception as e:
            self.storage_error = f"{what} couldn't be saved ({type(e).__name__}: {e})"
            if time.time() - self.storage_said > 600:
                self.storage_said = time.time()
                log.error("%s: the board carries on without it", self.storage_error)
            return False

    def update(self, raw, source, idle=False, contrails=None):
        """idle: no screen open, so nothing billed. contrails: contrails.fetch's forecast."""
        now = time.time()
        if self.updated_at is not None and 0 < now - self.updated_at < 120:
            gap = now - self.updated_at
            self.trail_s = gap if self.trail_s is None else self.trail_s * 0.8 + gap * 0.2
        self.updated_at = now
        self.pinned_now = self._pins_wanted(now)
        self.pins = {h: at for h, at in list(self.pins.items()) if h in self.pinned_now}
        placed, measured = [], {}
        for a in raw:
            try:
                measured[a["hex"]] = a.pop("measured", None)
                self._derive(a)
                placed.append(a)
            except Exception as e:
                self._left_out("the position", a, e)
        placed.sort(key=lambda a: a["dist"])
        r = self.cfg["tracking"]["radius_nm"]
        beyond = [a for a in placed if a["dist"] > r and not a["on_ground"]]
        raw = [a for a in placed if a["dist"] <= r]
        coasted = self._coast({a["hex"] for a in placed}, now)
        raw += coasted
        raw.sort(key=lambda a: a["dist"])
        airborne = [a for a in raw if not a["on_ground"]]
        soon = [a for a in airborne[10:] if self._soon(a) or self._overhead(a)]
        fixes, new = self._fixes(placed, measured, now, coasted)
        emergency = self._emergencies(raw, now, new)
        followed = [a for a in raw if a["hex"] in self.pinned_now]
        self.looks = {h: at for h, at in list(self.looks.items()) if now - at < PIN_HOLD_S}
        looked = [a for a in airborne + beyond if a["hex"] in self.looks]
        done = set()
        for a in airborne[:10] + soon + emergency + followed + looked:
            if a["hex"] not in done:
                done.add(a["hex"])
                try:
                    self.details.fill(a, wanted=self._overhead(a) or self._soon(a) or a["hex"] in self.pinned_now, idle=idle)
                except Exception as e:
                    self._left_out("the details", a, e)
        for a in airborne:
            a["contrail"] = contrail_mod.for_altitude(contrails, a["alt"])
            if a["hex"] not in done and "local" not in a:
                try:
                    a["local"] = self.details.infer_local(a)
                except Exception as e:
                    self._left_out("the activity", a, e)
        for a in raw + beyond:
            if "ident" not in a:
                named(a)
        self._fighters(raw + beyond, now)
        by_hex = {a["hex"]: a for a in raw}
        v = self.vitals
        v["updates"] += 1
        v["aircraft"] += len(airborne)
        if airborne:
            near = airborne[0]["dist"]
            v["closest_nm"] = near if v["closest_nm"] is None else min(v["closest_nm"], near)
        with self.lock:
            self.storage_error = None
            self.hero_hex = self._pick_hero(by_hex, self.hero_hex)
            self._stored("the heatmap", lambda: self.tracks.remember(airborne, now, beyond, new))
            try:
                self._update_flow([a for a in raw if a["hex"] in new], now)
            except Exception as e:
                self._left_out("the runways in use", {"hex": "-"}, e)
            self._describe(raw, beyond, now)       # before the logbook: sets its MEDICAL badge
            overhead_now = set()
            for a in airborne:
                reported = a["hex"] in fixes and dict(a, **fixes[a["hex"]])     # a coasted copy has none
                if reported and self._overhead(reported):
                    overhead_now.add(a["hex"])
                    # as of its fix: one given again is no new sighting, but what was learned since is kept
                    self._stored("the logbook", lambda r=reported: self.logbook.record(r, r["heard"]))
                    if "badges" in reported:
                        a["badges"] = reported["badges"]
            self._stored("the logbook", lambda: self.logbook.flush(overhead_now))
            self.logbook.tidy(now)
            self._stored("the logbook", lambda: setattr(self, "today", self.logbook.today()))
            self.aircraft = raw
            self.beyond = beyond
            self.emergency = emergency
            self.status = {"source": source, "ok": True, "updated": now, "error": None, "storage": self.storage_error,
                           "every": self.every}

    def _describe(self, raw, beyond, now=None):
        now = now or time.time()
        try:
            situation.describe(raw, self.cfg["airport"], self.flow, self.said)
            iata = self.cfg["airport"].get("iata")
            for a in raw:
                # the card's ETA is the landing order's time
                if a.get("lands_s") is None:
                    continue
                r = a.get("route")
                if r and not r.get("eta") and (r.get("dest") or {}).get("iata") == iata:
                    a["route"] = dict(r, eta_est=now + a["lands_s"])
                if a.get("landing_est") is not None:
                    a["landing_est"] = now + a["lands_s"]
            for a in beyond:
                a["activity"] = situation.activity(a, iata, self.cfg["airport"].get("elevation_ft") or 0)
        except Exception as e:
            self._left_out("the traffic picture", {"hex": "-"}, e)
        for a in raw + beyond:
            a["cpa_at"] = round(now + a["cpa_s"], 1)          # from these positions' time, not an answer's
            a["due"] = self._soon(a)
            if not a["on_ground"]:
                a["tail"] = situation.tail(self.tracks.trails.get(a["hex"], ()), self.trail_s)

    def _fighters(self, crafts, now):
        for a in crafts:
            if not unidentified(a):
                continue
            if too_fast_low(a):
                self.fast_seen[a["hex"]] = now
            if now - self.fast_seen.get(a["hex"], -math.inf) < FAST_KEEP_S:
                a["icon"] = "fighter"
                a.update(aircraft.shape(None, "A6"))
        self.fast_seen = {h: t for h, t in self.fast_seen.items() if now - t < FAST_KEEP_S}

    def _fixes(self, placed, measured, now, coasted):
        """(all, new): hex -> where each aircraft was reported and when first so, {"lat", "lon", "alt", "dist", "brg",
        "elev", "heard"}. Merged moves a lagging fix on to now for display, and a feed can give a fix again (an answer
        held while it is paced, a decoder holding a lost aircraft): the logbook, heatmap and emergency count go by the
        fix, and one given before is no new observation. measured: hex -> (lat, lon) as reported, if not as shown."""
        h, last, new = self.home, self.fixes, {}
        current = {}
        for a in placed:
            lat, lon = measured.get(a["hex"]) or (a["lat"], a["lon"])
            alt, fix = a["alt"], last.get(a["hex"])
            if not fix or (fix["lat"], fix["lon"], fix["alt"]) != (lat, lon, alt):
                dist = geo.haversine_nm(h["lat"], h["lon"], lat, lon)
                fix = new[a["hex"]] = {"lat": lat, "lon": lon, "alt": alt, "dist": dist, "heard": now,
                                       "brg": geo.bearing_deg(h["lat"], h["lon"], lat, lon),
                                       "elev": None if alt is None else geo.elevation_deg(dist, alt, h.get("elevation_ft", 0))}
            current[a["hex"]] = fix
        # Keep the comparison point through a dropout without logging an estimated position.
        self.fixes = {a["hex"]: last[a["hex"]] for a in coasted if a["hex"] in last}
        self.fixes.update(current)
        return current, new

    def _emergencies(self, raw, now, new):
        """A new code starts the count again. Only a new fix is a new report: a coasted copy, or a fix the feed gave
        before, carries the count on without adding to it. new: _fixes's."""
        seen, out = {}, []
        for a in raw:
            code = emergency_code(a)
            if not code:
                continue
            n, since = self.emergency_seen.get((a["hex"], code), (0, now))
            if a["hex"] in new:
                n += 1
            seen[(a["hex"], code)] = (n, since)
            if n >= EMERGENCY_CONFIRM:
                _, title, meaning = EMERGENCIES[code]
                a.update(emergency_code=code, emergency_title=title, emergency_meaning=meaning, emergency_since=since)
                out.append(a)
        self.emergency_seen = seen
        return sorted(out, key=lambda a: a["dist"])

    def pause(self, on):
        """Nothing is asked while paused, so no positions then is no fault: the quiet counts from its end."""
        with self.lock:
            if self.paused and not on:
                self.resumed = time.time()
            self.paused = on

    def failed(self, source, error):
        with self.lock:
            self.status.update(source=source, error=str(error))
            if time.time() - self.status["updated"] > 30:
                self.status["ok"] = False

    def heatmap(self):
        with self.lock:
            return self.tracks.heatmap()

    def live(self, hexid):
        with self.lock:
            a = next((a for a in self.aircraft if a["hex"] == hexid), None)
            return dict(a) if a else None

    def _seen_from(self, a, o):
        b = dict(a)
        self._measure(b, o)
        # the published positions' time (updated_at moves on before the next ones are published)
        b["cpa_at"] = round(self.status["updated"] + b["cpa_s"], 1)
        b["due"] = self._soon(b)
        return b

    def _whole(self, a, origin):
        """As a card shows it: with its track, and where it passes nearest origin."""
        path, trail = self.tracks.of(a["hex"])
        return dict(a, path=path, trail=trail, passes=pass_words(a, origin))

    def snapshot(self, pin=None, at=None, was=None, show=None):
        """at: a screen's own position ({lat, lon}), for distances, times and what is overhead to be measured
        from instead of home. was: the flight that screen last showed overhead. show: the one a phone's Look
        up shows, sent back whole as `shown`, as the card is."""
        with self.lock:
            status, now = self.status, time.time()
            if self.status["updated"] and now - self.status["updated"] > STALE_SECONDS:
                self.aircraft, self.beyond, self.hero_hex = [], [], None
                # a feed gone quiet without failing (a stuck poller) is not an empty sky
                quiet = now - max(self.status["updated"], self.resumed)
                if not self.paused and quiet > STALE_SECONDS:
                    status = dict(status, ok=False, error=status["error"] or f"no positions for {quiet:.0f} s")
            crafts, beyond, emergency, origin, over = self.aircraft, self.beyond, self.emergency, self.home, self.hero_hex
            emergency = emergency if crafts else []
            if at:
                # the screen's ground taken to be as high as home's: the feed has no terrain
                origin = dict(at, elevation_ft=self.home.get("elevation_ft", 0))
                crafts = sorted((self._seen_from(a, origin) for a in crafts), key=lambda a: a["dist"])
                beyond = [self._seen_from(a, origin) for a in beyond]
                by_hex = {a["hex"]: a for a in crafts}
                emergency = sorted((by_hex[a["hex"]] for a in emergency if a["hex"] in by_hex), key=lambda a: a["dist"])
                over = self._pick_hero(by_hex, was)
            overhead = next((a for a in crafts if a["hex"] == over), None)
            chosen = next((a for a in crafts if a["hex"] == pin), None) if pin else None
            hero = chosen or overhead
            hero = hero and self._whole(hero, origin)
            shown = None
            if show:
                shown = hero if hero and hero["hex"] == show else next((self._whole(a, origin) for a in crafts + beyond if a["hex"] == show), None)
            nxt = None
            if not hero:
                nxt = min((a for a in crafts if self._soon(a)), key=lambda a: a["cpa_s"], default=None)
                nxt = nxt and dict(nxt, passes=pass_words(nxt, origin))
            today, seats_today = self.today
            return {
                "now": time.time(), "home": self.home, "airport": self.cfg["airport"],
                "tracking": self.cfg["tracking"], "hero": hero, "pinned": chosen and chosen["hex"],
                "overhead": overhead and overhead["hex"], "shown": shown,
                "next": nxt, "aircraft": crafts, "flow": self.flow,
                "beyond": beyond, "ranges": self.ranges(), "kiosk": self.cfg["kiosk"], "status": status,
                "trail_s": round(self.trail_s or self.cfg["tracking"]["poll_seconds"], 2),
                "today": today, "seats_today": seats_today,
                "emergency": emergency,
                "headline": situation.headline(crafts, emergency, self.cfg["tracking"]["radius_nm"], status),
            }
