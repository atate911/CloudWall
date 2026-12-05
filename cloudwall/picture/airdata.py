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
GOOD_NIC, GOOD_NACP = 7, 8  # below either, a position isn't good to the 0.2 nm (NIC) or 93 m (NACp) of GPS working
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


# -- one aircraft's own figures in words, for the panel a tap on its type opens (type.now)
NACP_M = {11: "3 m", 10: "10 m", 9: "30 m", 8: "93 m", 7: "0.1 nm", 6: "0.3 nm", 5: "0.5 nm", 4: "1 nm", 3: "2 nm",
          2: "4 nm", 1: "10 nm"}
STANDARD_HPA = 1013.25
TRANSITION_FT = 18000       # above it, in the US, every altimeter is set to standard


def _ago(seconds):
    m = max(0, round(seconds / 60))
    return "just now" if m < 1 else f"{m} min ago" if m < 90 else f"{m // 60} h {m % 60} min ago" if m % 60 else f"{m // 60} h ago"


def _inches(hpa):
    return f"{hpa * 0.02953:.2f} in ({hpa:.1f} hPa)"


def flying(a):
    air = a.get("air") or {}
    speeds = [f"{round(air['ias'])} kt indicated" if air.get("ias") is not None else None,
              f"{round(air['tas'])} kt true" if air.get("tas") is not None else None,
              f"Mach {air['mach']:.2f}" if air.get("mach") is not None else None]
    speeds = [x for x in speeds if x]
    nose = air.get("heading")
    if not speeds and nose is None:
        return None
    said = f"Flying at {', '.join(speeds)}" if speeds else "Flying"
    if nose is not None:
        said += f", its nose on {round(nose) % 360:03d}°"
        crab = (nose - a["track"] + 180) % 360 - 180 if a.get("track") is not None else 0
        if abs(crab) >= 3:
            said += f", {abs(round(crab))}° {'right' if crab > 0 else 'left'} of the way it is going, into the wind"
    if air.get("roll") is not None and abs(air["roll"]) >= 5:
        said += f"; banked {abs(round(air['roll']))}° {'right' if air['roll'] > 0 else 'left'}"
    return said + "."


def outside(a):
    air = a.get("air") or {}
    said = []
    if air.get("oat_c") is not None:
        t = f"Outside it is {round(air['oat_c'])}°C"
        if a.get("alt") is not None and a["alt"] >= 5000:
            t += f" (standard at its height is {round(isa_c(a['alt']))}°C)"
        said.append(t)
    if air.get("wind_kt") is not None and air.get("wind_dir") is not None:
        w = f"the wind it is flying in is from {round(air['wind_dir']) % 360:03d}° at {round(air['wind_kt'])} kt"
        if a.get("track") is not None and air["wind_kt"] >= 5:
            head = air["wind_kt"] * math.cos(math.radians(air["wind_dir"] - a["track"]))
            w += (f", a {round(head)} kt headwind" if head >= 5 else f", a {round(-head)} kt tailwind" if head <= -5 else ", across its path")
        said.append(w)
    if not said:
        return None
    return ("; ".join(said) + ".")[:1].upper() + ("; ".join(said) + ".")[1:]


def altimeter(a, airport_hpa=None):
    hpa = (a.get("air") or {}).get("qnh_hpa")
    if hpa is None:
        return None
    said = f"Its altimeter is set to {_inches(hpa)}"
    if abs(hpa - STANDARD_HPA) < 0.6:
        return said + (", standard pressure, as every aircraft sets above 18,000 ft." if (a.get("alt") or 0) >= TRANSITION_FT - 1000
                       else ", standard pressure: below 18,000 ft it should be the local setting.")
    if airport_hpa is None:
        return said + ", the local setting."
    if abs(hpa - airport_hpa) <= 1:
        return said + ", the same as the airport's report."
    return said + f"; the airport's report says {_inches(airport_hpa)}."


def position(a, now):
    t, src = a.get("transponder") or {}, a.get("pos_source")
    if src == "mlat":
        said = "Its position is worked out by multilateration, from when several receivers heard it: it sends none of its own."
    elif src == "tisb":
        said = "Its position is relayed from ground radar (TIS-B): it has no ADS-B of its own."
    elif src == "adsr":
        said = "Its position comes from its own GPS, relayed from the other ADS-B frequency (978 MHz)."
    elif src == "adsc":
        said = "Its position comes by satellite (ADS-C)."
    elif t.get("nac_p") is not None and t["nac_p"] in NACP_M:
        v = f" (ADS-B version {t['version']})" if t.get("version") is not None else ""
        poor = t["nac_p"] < GOOD_NACP
        said = f"Its position comes from its own GPS, good to {'only ' if poor else ''}within {NACP_M[t['nac_p']]}{v}" + \
               (": an older GPS, or interference." if poor else ".")
    elif src == "adsb":
        said = "Its position comes from its own GPS."
    else:
        said = None
    if t.get("gps_lost_at") is not None:
        said = (said + " " if said else "") + f"It lost its GPS accuracy {_ago(now - t['gps_lost_at'])}, and hasn't had it back."
    if t.get("spi"):
        said = (said + " " if said else "") + "Its pilot is pressing IDENT, as a controller asked, to pick it out on radar."
    return said


def heard(a):
    r = a.get("reception") or {}
    if r.get("rssi") is None and r.get("dist_nm") is None:
        return None
    said = "Your receiver hears it"
    if r.get("rssi") is not None:
        loud = "strongly" if r["rssi"] > -10 else "well" if r["rssi"] > -25 else "faintly"
        said += f" {loud}, at {r['rssi']:.0f} dBFS"
    if r.get("dist_nm") is not None:
        said += f", {r['dist_nm']:.0f} nm away" + (f" to the {geo.compass(r['dir'])}" if r.get("dir") is not None else "")
    if r.get("messages"):
        said += f"; {r['messages']:,} messages since it came in range"
    return said + "."


def circling_words(a):
    c = a.get("circling")
    if not c:
        return None
    n = "a full circle" if c["turns"] == 1 else f"{c['turns']} full circles"
    return f"It has flown {n} to the {c['dir']} in the last ten minutes: holding, or circling over something."


def took_off(a, now):
    off = a.get("takeoff")
    if not off:
        return None
    name = off.get("name") or off.get("code")
    code = off.get("iata") or off.get("code")
    return f"It took off from {name}{f' ({code})' if code and code not in name else ''}, {_ago(now - off['at'])}, as the OpenSky Network tracked it."


def describe(a, now=None, airport_hpa=None):
    """The aircraft's own figures in words: {flying, outside, altimeter, position, heard, circling,
    took_off}, each a sentence or None; None for an aircraft not in the air."""
    if not a or a.get("on_ground"):
        return None
    now = time.time() if now is None else now
    return {"flying": flying(a), "outside": outside(a), "altimeter": altimeter(a, airport_hpa), "position": position(a, now),
            "heard": heard(a), "circling": circling_words(a), "took_off": took_off(a, now)}
