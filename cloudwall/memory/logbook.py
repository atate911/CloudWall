import json
import time

from ..core import days
from ..reference import aircraft, airlines

RESIGHT_SECONDS = 30 * 60      # overhead again after this long is a new flyover
SEEN_SAVE_S = 60               # the time last seen, written this often: enough for a restart, kind to an SD card
IDENTITY = ("type", "callsign", "reg", "airline_icao")     # filled in once known, never changed, so they can't flap
ORDER = ("MILITARY", "MEDICAL", "RARE TYPE", "HEAVY", "HELICOPTER", "NEW TYPE", "NEW AIRLINE")   # after emergencies; the visit last


def ordinal(n):
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def closest(a):
    return {"min_dist_nm": round(a["dist"], 2), "alt_ft": a["alt"], "gs": a.get("gs"), "lat": round(a["lat"], 5),
            "lon": round(a["lon"], 5), "track": a.get("track"), "vrate": a.get("vrate")}


def emergency(a):
    """The badge of a confirmed trouble code (the tracker sets emergency_code), not of one stray squawk."""
    return a.get("emergency") if a.get("emergency_code") else None


def _rank(b):
    return ORDER.index(b) + 1 if b in ORDER else len(ORDER) + 1 if b.endswith(" VISIT") else 0


def with_badge(badges, b):
    """A badge learned after the entry started, where _badges would have put it."""
    if b in badges:
        return badges
    i = sum(1 for x in badges if _rank(x) <= _rank(b))
    return badges[:i] + [b] + badges[i:]


class Logbook:
    def __init__(self, store, tz=None):
        """tz: the place's zone, whose calendar its days are in."""
        self.store, self.tz = store, tz
        self.active = {}          # hex -> the flyover in progress: {"id", "min", "ts" (last seen), "badges", ...}
        self.tidied = 0.0

    def day(self, ts):
        return days.day(ts, self.tz)

    def today(self):
        day = self.day(time.time())
        return self.store.count("day=?", (day,)), self.store.seat_total("day=?", (day,))["seats"]

    def flush(self, overhead=()):
        """Save the final partial minute when a pass ends or the service stops."""
        for hexid, s in self.active.items():
            if hexid not in overhead and s["ts"] > s["seen_saved"]:
                self.store.update_sighting(s["id"], last_ts=s["ts"])
                s["seen_saved"] = s["ts"]

    def tidy(self, now):
        if now - self.tidied > 60:
            self.tidied = now
            self.active = {h: s for h, s in self.active.items() if now - s["ts"] <= RESIGHT_SECONDS}

    def _badges(self, a, airline_icao):
        b = []
        if emergency(a):
            b.append(emergency(a))
        if a.get("military"):
            b.append("MILITARY")
        if a.get("medical"):
            b.append("MEDICAL")
        if aircraft.rare(a.get("type")):
            b.append("RARE TYPE")
        if a.get("category") == "A5":
            b.append("HEAVY")
        if a.get("category") == "A7":
            b.append("HELICOPTER")
        if a.get("type") and not self.store.count("type=?", (a["type"],)):
            b.append("NEW TYPE")
        if airline_icao and not self.store.count("airline_icao=?", (airline_icao,)):
            b.append("NEW AIRLINE")
        visits = self.store.count("hex=?", (a["hex"],))
        if visits:
            b.append(f"{ordinal(visits + 1)} VISIT")
        return b

    def record(self, a, now):
        """Sets a["badges"]. The entry in memory changes only once the row has."""
        known = {"type": a.get("type"), "callsign": a.get("callsign"), "reg": a.get("reg"),
                 "airline_icao": airlines.code(a.get("callsign"))}
        n = (a.get("seats") or {}).get("n")
        s = self.active.get(a["hex"])
        if not s:
            s = self._resume(a["hex"], now)
        if not s or now - s["ts"] > RESIGHT_SECONDS:
            badges = self._badges(a, known["airline_icao"])
            sid = self.store.add_sighting(
                ts=now, last_ts=now, day=self.day(now), hex=a["hex"],
                badges=badges, seats=n, flight=a.get("flight_no"), **known, **closest(a))
            s = self.active[a["hex"]] = dict(known, id=sid, min=a["dist"], badges=badges, seats=n, seen_saved=now,
                                             flight=a.get("flight_no"))
        s["ts"] = now
        upd, new = {}, {}         # the row's changes; the entry's, once they are saved
        if now - s["seen_saved"] >= SEEN_SAVE_S:
            new["seen_saved"] = upd["last_ts"] = now
        if a["dist"] < s["min"]:
            new["min"] = a["dist"]
            upd.update(closest(a))
        if a.get("photo") and not s.get("photo"):
            new["photo"] = True
            upd.update(photo=a["photo"], photo_link=a.get("photo_link"), photo_by=a.get("photo_by"))
        if n is not None and n != s.get("seats"):
            new["seats"] = upd["seats"] = n
        for k in IDENTITY:          # the airline only with its callsign, so the two agree
            if known[k] and not s.get(k) and (k != "airline_icao" or "callsign" in new):
                new[k] = upd[k] = known[k]
        if a.get("flight_no") and not s.get("flight"):      # the card's: its callsign came late
            new["flight"] = upd["flight"] = a["flight_no"]
        if a.get("type_name") and not s.get("named"):
            new["named"] = True
            upd["type_name"] = a["type_name"]
        if a.get("model") and not s.get("modeled"):
            new["modeled"] = True
            upd["model"] = a["model"]
        r = a.get("route")
        if r and r["plausible"]:
            # by its ends: the row keeps the card's flight number, not the route's own, so the key survives a restart
            key, nm = (r["origin"]["iata"], r["dest"]["iata"]), r.get("flown_nm")
            # the first believable route stays, unless the paid provider corrects a free one
            if not s.get("route") or (key != s["route"] and r.get("source") and not s.get("paid")):
                # the flight number the card shows (Horizon's QX2162 is sold as AS2162)
                new.update(route=key, paid=bool(r.get("source")), origin_nm=nm, flight=a.get("flight_no") or r["flight"])
                upd.update(flight=new["flight"], airline=r.get("airline"), origin=key[0], dest=key[1],
                           origin_nm=round(nm) if nm is not None else None)
            elif key == s["route"] and s.get("origin_nm") is None and nm is not None:
                new["origin_nm"] = nm
                upd["origin_nm"] = round(nm)
        badges = s["badges"]
        # each may be known only after the entry started: a code needs confirming; medical, a hospital landing
        if emergency(a):
            badges = with_badge(badges, emergency(a))
        if a.get("medical"):
            badges = with_badge(badges, "MEDICAL")
        if new.get("type"):
            if aircraft.rare(new["type"]):
                badges = with_badge(badges, "RARE TYPE")
            if not self.store.count("type=? AND id!=?", (new["type"], s["id"])):
                badges = with_badge(badges, "NEW TYPE")
        if new.get("airline_icao") and not self.store.count("airline_icao=? AND id!=?", (new["airline_icao"], s["id"])):
            badges = with_badge(badges, "NEW AIRLINE")
        if badges != s["badges"]:
            new["badges"] = upd["badges"] = badges
        a["badges"] = s["badges"]
        if upd:
            self.store.update_sighting(s["id"], **upd)
            s.update(new)
            a["badges"] = s["badges"]

    def _resume(self, hexid, now):
        """After a restart, carry on a recent flyover rather than count it twice."""
        rows = self.store.query("SELECT id, COALESCE(last_ts, ts) AS seen, min_dist_nm, badges, origin, dest, flight, origin_nm, "
                                "type, callsign, reg, airline_icao, type_name, model, photo, seats "
                                "FROM sightings WHERE hex=? AND COALESCE(last_ts, ts)>=? ORDER BY ts DESC LIMIT 1",
                                (hexid, now - RESIGHT_SECONDS))
        if not rows:
            return None
        r = rows[0]
        s = {k: r[k] for k in IDENTITY}
        s.update(id=r["id"], ts=r["seen"], seen_saved=r["seen"], min=r["min_dist_nm"], badges=json.loads(r["badges"] or "[]"), seats=r["seats"],
                 named=bool(r["type_name"]), modeled=bool(r["model"]), photo=bool(r["photo"]), flight=r["flight"])
        if r["origin"]:
            s.update(route=(r["origin"], r["dest"]), origin_nm=r["origin_nm"])
        self.active[hexid] = s
        return s


class Unkept(Logbook):
    """Around a car: nothing is logged, so an aircraft's badges say only what it is, not how new it is here.
    today: the logbook's it stands in for."""

    def __init__(self, store, tz, today):
        super().__init__(store, tz)
        self.today = today

    def record(self, a, now):
        a["badges"] = [b for b in self._badges(a, None) if b != "NEW TYPE"]
