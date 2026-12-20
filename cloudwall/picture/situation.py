import math
from itertools import islice

from ..core import geo
from . import medical
from ..reference import aircraft

# with no route, flying locally (a turboprop is more likely passing through)
LOCAL_KINDS = {"heli", "tandem", "glider", "balloon", "light", "gyro", "ultralight", "twin",
               "seaplane", "airship", "drone"}
UNUSUAL_KINDS = {"balloon", "airship", "glider", "tandem", "tiltrotor", "gyro"}
TAIL_S = 240
TAIL_POINTS = 24
FINAL_LATERAL_NM = 2.5      # this close to the extended centreline, pointing down it, is on final
FINAL_JOIN_NM = 6           # an arrival not on final is reckoned to join it this far out


def activity(a, iata, field_ft=0):
    """"arr", "dep", "loc" or "pass"."""
    r = a.get("route") if (a.get("route") or {}).get("plausible") else None
    v, alt = a.get("vrate") or 0, (a.get("alt") or 0) - field_ft        # height above the airport
    if a.get("local_field"):
        return "loc"
    if a.get("local") == "arriving" or (r and r["dest"].get("iata") == iata and v <= 300 and alt < 14000):
        return "arr"
    if a.get("local") == "departing" or (r and r["origin"].get("iata") == iata and v >= -300 and alt < 20000):
        return "dep"
    if not r and (a.get("squawk") == "1200" or a.get("icon") in LOCAL_KINDS or a.get("local") == "local"):
        return "loc"
    return "pass"


def notable(a):
    if a.get("emergency"):
        return "emergency"
    if a.get("medical"):
        return "medical"
    if a.get("military"):
        return "military"
    if aircraft.rare(a.get("type")):
        return "rare"
    if a.get("icon") in UNUSUAL_KINDS:
        return "unusual"
    return None


def landing_ways(airport, flow):
    """[(name, threshold lat, lon, landing direction deg)]: those in use if the flow is known, else all."""
    ways = []
    for w in airport.get("runways") or []:
        (lat1, lon1), (lat2, lon2) = w["ends"]
        first, second = w["name"].split("/")
        h = geo.bearing_deg(lat1, lon1, lat2, lon2)          # landing on the first-named end
        ways += [(first, lat1, lon1, h), (second, lat2, lon2, (h + 180) % 360)]
    if flow and flow.get("runways"):
        used = {n.strip() for n in flow["runways"].split("/")}
        ways = [w for w in ways if w[0] in used] or ways
    return ways


def off_final(a, way):
    """(nm out from the threshold, negative past it; nm off the extended centreline) of a landing_ways way."""
    _, lat, lon, hdg = way
    ux, uy = math.sin(math.radians(hdg)), math.cos(math.radians(hdg))
    px, py = geo.local_xy(lat, lon, a["lat"], a["lon"])
    return -(px * ux + py * uy), abs(px * uy - py * ux)


def _to_runway(a, ways):
    """(runway, nm to touchdown): along final if on it, else via its point FINAL_JOIN_NM out."""
    off = lambda x, y: abs((x - y + 180) % 360 - 180)
    best = None
    for way in ways:
        along, lateral = off_final(a, way)
        track = a.get("track")
        aligned = track is not None and off(track, way[3]) < 40
        if along > 0 and lateral < FINAL_LATERAL_NM and aligned:
            cost, togo = lateral, along
        else:
            to_join = math.hypot(along - FINAL_JOIN_NM, lateral)
            cost, togo = 10 + to_join, to_join + FINAL_JOIN_NM
        if not best or cost < best[0]:
            best = (cost, way[0], togo)
    return best[1], best[2]


def sequence(arrivals, airport, flow):
    """Sorts into landing order; sets rwy, lands_s (s to touchdown), seq (from 1), gap_s (None first)."""
    ways = landing_ways(airport, flow)
    if not ways:
        return
    for a in arrivals:
        a["rwy"], togo = _to_runway(a, ways)
        a["lands_s"] = round(togo / max((a.get("gs") or 140) * 0.85, 60) * 3600)
    arrivals.sort(key=lambda a: a["lands_s"])
    for i, a in enumerate(arrivals):
        a["seq"] = i + 1
        a["gap_s"] = a["lands_s"] - arrivals[i - 1]["lands_s"] if i else None


def tail(points, trail_s):
    """[lat, lon, alt] points, oldest first."""
    n = max(2, math.ceil(TAIL_S / max(trail_s or 5, 1)))
    newest = list(islice(reversed(points), n))
    step = max(1, math.ceil(len(newest) / TAIL_POINTS))
    return [list(p) for p in newest[::step][::-1]]      # keeps the newest point


NUMBER_WORDS = ("no", "one", "two", "three", "four")


def headline(aircraft_list, emergencies, radius_nm, status):
    """The radar's summary line: an emergency, else how busy it is. A failing feed with nothing left on
    the board says so, never an empty sky."""
    if emergencies:
        e = emergencies[0]
        name = e.get("ident") or e["hex"].upper()
        return f"{name} is squawking {e['emergency_code']}: {(e.get('emergency_title') or 'emergency').lower()}"
    n, r = sum(1 for a in aircraft_list if not a.get("on_ground")), f"{radius_nm:g}"
    if not n and not status["ok"] and status["source"]:
        return "No flight data"
    if not n:
        return f"Nothing on the radar within {r} nm"
    return f"A quiet spell: {NUMBER_WORDS[n]} aircraft within {r} nm" if n < len(NUMBER_WORDS) else f"{n} aircraft within {r} nm"


def describe(aircraft_list, airport, flow, said=None):
    """Clears what an earlier update said. said: the tracker's hospital claims (medical.mark)."""
    iata = airport.get("iata")
    arrivals = []
    for a in aircraft_list:
        for k in ("notable", "rwy", "lands_s", "seq", "gap_s"):
            a.pop(k, None)
    medical.mark(aircraft_list, airport.get("helipads") or [], said)
    for a in aircraft_list:
        if a.get("on_ground"):
            continue
        a["activity"] = activity(a, iata, airport.get("elevation_ft") or 0)
        why = notable(a)
        if why:
            a["notable"] = why
        if a["activity"] == "arr":
            arrivals.append(a)
    sequence(arrivals, airport, flow)
