"""What the aircraft tell of the sky and of themselves over the last minutes, beyond their positions:
the wind and temperature aloft as their own instruments measure them, GPS interference (aircraft
losing their position's accuracy together), aircraft flying circles, and how far your receiver hears.
"""
import math
import time

from ..core import geo

BAND_FT = 3000              # wind and temperature are given for each band this deep
ALOFT_KEEP_S = 30 * 60
ALOFT_MIN_FT = 2000         # nearer the ground than this, a transponder's wind is mostly the airport's
STEADY_ROLL = 5             # banked more than this, the wind worked out aboard is unreliable
GPS_KEEP_S = 10 * 60
GOOD_NIC, GOOD_NACP = 7, 8  # below either, a position isn't good to the 0.1 nm (NIC) or 30 m (NACp) of GPS working
GPS_LIKELY_N, GPS_LIKELY_SHARE = 3, 0.25
TURN_WINDOW_S = 10 * 60
TURN_GAP_S = 30             # a longer gap between reports ends a run of turning


def isa_c(alt_ft):
    """The standard atmosphere's temperature at a height."""
    return max(-56.5, 15 - 1.98 * alt_ft / 1000)


def _band(alt_ft):
    return int(alt_ft // BAND_FT) * BAND_FT + BAND_FT // 2


class Aloft:
    """Wind and temperature by height, from the aircraft that report them (Comm-B replies readsb
    decodes): each aircraft's latest in each band, kept ALOFT_KEEP_S."""

    def __init__(self):
        self.reports = {}       # (hex, band) -> (time, wind_dir, wind_kt, temp_c)

    def add(self, crafts, now, field_ft):
        for a in crafts:
            air = a.get("air") or {}
            if a["on_ground"] or a.get("alt") is None or a["alt"] - field_ft < ALOFT_MIN_FT or a.get("coasting"):
                continue
            steady = abs(air.get("roll") or 0) <= STEADY_ROLL
            wind = (air.get("wind_dir"), air.get("wind_kt")) if steady and air.get("wind_kt") is not None \
                and air.get("wind_dir") is not None and 0 <= air["wind_kt"] < 300 else (None, None)
            temp = air.get("oat_c") if air.get("oat_c") is not None and -90 < air["oat_c"] < 50 else None
            if wind[1] is not None or temp is not None:
                self.reports[(a["hex"], _band(a["alt"]))] = (now, wind[0], wind[1], temp)
        self.reports = {k: v for k, v in self.reports.items() if now - v[0] <= ALOFT_KEEP_S}

    def summary(self):
        """{bands, aircraft, words}, or None with nothing reported."""
        if not self.reports:
            return None
        by_band = {}
        for (hexid, band), r in self.reports.items():
            by_band.setdefault(band, []).append((hexid, *r))
        bands = []
        for ft in sorted(by_band):
            got = by_band[ft]
            winds = [(d, s) for _, _, d, s, _ in got if s is not None]
            temps = [t for *_, t in got if t is not None]
            # a mean of the wind as vectors: 350° and 010° average to north, not south
            u = sum(s * math.sin(math.radians(d)) for d, s in winds) / len(winds) if winds else None
            v = sum(s * math.cos(math.radians(d)) for d, s in winds) / len(winds) if winds else None
            temp = round(sum(temps) / len(temps)) if temps else None
            bands.append({"ft": ft, "wind_dir": round(math.degrees(math.atan2(u, v))) % 360 if winds else None,
                          "wind_kt": round(math.hypot(u, v)) if winds else None,
                          "temp_c": temp, "isa_c": round(temp - isa_c(ft)) if temp is not None else None,
                          "n": len({h for h, *_ in got}), "at": max(t for _, t, *_ in got)})
        return {"bands": bands, "aircraft": len({h for h, _ in self.reports}), "words": self._words(bands)}

    @staticmethod
    def _words(bands):
        windy = [b for b in bands if b["wind_kt"] is not None]
        said = []
        if windy:
            top = max(windy, key=lambda b: b["wind_kt"])
            said.append(f"The strongest wind the aircraft report is {top['wind_kt']} kt from {top['wind_dir']:03d}° "
                        f"({geo.compass(top['wind_dir'])}) at about {top['ft']:,} ft.")
        warm = [b for b in bands if b["isa_c"] is not None and b["ft"] >= 20000] or [b for b in bands if b["isa_c"] is not None]
        if warm:
            b = max(warm, key=lambda b: b["ft"])
            off = b["isa_c"]
            said.append(f"At {b['ft']:,} ft it is {b['temp_c']}°C, " + ("as standard." if abs(off) < 2 else
                        f"{abs(off)}°C {'warmer' if off > 0 else 'colder'} than standard."))
        return " ".join(said) or None


class GPSWatch:
    """Aircraft whose position has lost the accuracy it had: readsb's own mark (gps_lost_at), or a
    NIC or NACp fallen below GPS's while the same aircraft was seen with good ones. Avionics that
    are never that good aren't counted, so only a change says anything. Several together, most
    likely GPS jamming nearby."""

    def __init__(self):
        self.best = {}          # hex -> (time, was it ever good)
        self.lost = {}          # hex -> when last seen lost

    def add(self, crafts, now):
        for a in crafts:
            t = a.get("transponder") or {}
            if a["on_ground"] or a.get("pos_source") in ("mlat", "tisb", "adsr") or not t:
                continue
            nic, nacp = t.get("nic"), t.get("nac_p")
            good = nic is not None and nacp is not None and nic >= GOOD_NIC and nacp >= GOOD_NACP
            poor = (nic is not None and nic < GOOD_NIC) or (nacp is not None and nacp < GOOD_NACP)
            was_good = good or self.best.get(a["hex"], (0, False))[1]
            self.best[a["hex"]] = (now, was_good)
            if (poor and was_good) or (t.get("gps_lost_at") is not None and now - t["gps_lost_at"] <= GPS_KEEP_S):
                self.lost[a["hex"]] = now
        self.best = {h: v for h, v in self.best.items() if now - v[0] <= GPS_KEEP_S}
        self.lost = {h: at for h, at in self.lost.items() if now - at <= GPS_KEEP_S}

    def summary(self):
        """{degraded, of, likely, hexes, words}, or None with no aircraft to judge by."""
        if not self.best:
            return None
        n, of = len(self.lost), len(self.best)
        likely = n >= GPS_LIKELY_N and n >= of * GPS_LIKELY_SHARE
        words = None
        if likely:
            words = (f"{n} of the {of} aircraft in range have lost their GPS accuracy in the last {GPS_KEEP_S // 60} minutes: "
                     "most likely GPS jamming or interference nearby. Their positions may be off.")
        elif n:
            words = (f"{n} of the {of} aircraft in range lost their GPS accuracy in the last {GPS_KEEP_S // 60} minutes: "
                     "too few to say it is interference.")
        return {"degraded": n, "of": of, "likely": likely, "hexes": sorted(self.lost), "words": words}


class Turns:
    """How many full circles each aircraft has flown in the last TURN_WINDOW_S, by adding up the
    turns between its reported tracks: holding patterns, orbiting news and police helicopters,
    sightseeing and training."""

    def __init__(self):
        self.last = {}          # hex -> (time, track)
        self.turned = {}        # hex -> [(time, degrees turned since the report before, + right)]

    def add(self, crafts, now):
        for a in crafts:
            h, track = a["hex"], a.get("track")
            if a["on_ground"] or track is None or a.get("coasting"):
                continue
            prev = self.last.get(h)
            self.last[h] = (now, track)
            if not prev or now <= prev[0]:
                continue
            if now - prev[0] > TURN_GAP_S:
                self.turned.pop(h, None)
                continue
            self.turned.setdefault(h, []).append((now, (track - prev[1] + 180) % 360 - 180))
        for h in list(self.turned):
            self.turned[h] = [x for x in self.turned[h] if now - x[0] <= TURN_WINDOW_S]
            if not self.turned[h]:
                del self.turned[h]
        self.last = {h: v for h, v in self.last.items() if now - v[0] <= TURN_WINDOW_S}

    def circling(self, hexid):
        """{"turns", "dir"} for one that has flown a full circle or more, else None."""
        total = sum(d for _, d in self.turned.get(hexid, ()))
        turns = int(abs(total) // 360)
        return {"turns": turns, "dir": "right" if total > 0 else "left"} if turns else None


class Reach:
    """How far your own receiver hears: now, and the furthest today (by the house's clock). Only
    aircraft your receiver heard carry `reception`."""

    def __init__(self):
        self.day = None
        self.record = None
        self.now = []           # this update's aircraft your receiver heard

    def add(self, crafts, now):
        heard = [a for a in crafts if (a.get("reception") or {}).get("dist_nm") is not None]
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        if day != self.day:
            self.day, self.record = day, None
        self.now = heard
        if not heard:
            return
        own = [a for a in heard if a.get("pos_source") not in ("mlat", "tisb")]     # (the others' positions are others' reach)
        far = max(own, key=lambda a: a["reception"]["dist_nm"], default=None)
        if far and (not self.record or far["reception"]["dist_nm"] > self.record["dist_nm"]):
            self.record = {"dist_nm": far["reception"]["dist_nm"], "dir": far["reception"].get("dir"), "hex": far["hex"],
                           "ident": far.get("ident") or far.get("callsign") or far["hex"].upper(), "type": far.get("type"),
                           "alt": far.get("alt"), "at": now}

    def summary(self):
        """{heard, mlat, tisb, furthest_nm, record}, or None while your receiver hears nothing (or isn't merged)."""
        heard = self.now
        if not heard and not self.record:
            return None
        adsb = [a for a in heard if a.get("pos_source") not in ("mlat", "tisb")]
        return {"heard": len(heard), "mlat": sum(a.get("pos_source") == "mlat" for a in heard),
                "tisb": sum(a.get("pos_source") == "tisb" for a in heard),
                "furthest_nm": max((a["reception"]["dist_nm"] for a in adsb), default=None), "record": self.record}


class AirData:
    """The four together, as the tracker feeds them each update."""

    def __init__(self):
        self.aloft, self.gps, self.turns, self.reach = Aloft(), GPSWatch(), Turns(), Reach()

    def add(self, near, beyond, now, field_ft):
        crafts = near + beyond
        self.aloft.add(crafts, now, field_ft)
        self.gps.add(near, now)
        self.turns.add(crafts, now)
        self.reach.add(crafts, now)
        for a in near:
            c = self.turns.circling(a["hex"])
            if c:
                a["circling"] = c

    def summary(self):
        return {"aloft": self.aloft.summary(), "gps": self.gps.summary(), "hearing": self.reach.summary()}
