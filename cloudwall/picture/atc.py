"""What a flight is doing in the air traffic system, in words for the panel about its type: the
procedure it is flying, who it is probably talking to, the airspace it is in and what its squawk
code means. Worked out from where it is and how high, by US rules; not heard on the radio."""
import math
import re

from ..core import geo
from .situation import landing_ways, _xy

GLIDE_FT_PER_NM = 318            # a 3° glide path: tan 3° in feet per nautical mile
GLIDE_SLACK_FT = 150             # within this of it (or a tenth of the height, if more) is on it
FINAL_NM, FINAL_DEG = 1.0, 25    # this close to the extended centreline, and pointing down it, is on final
CLASS_A_FT = 18000
TOWER_NM, TOWER_FT = 6, 2500     # an arrival or departure this close and low is probably with the tower
APPROACH_NM, APPROACH_FT = 40, 15000
CLASS_G_FT = 700                 # below this above the ground, outside an airport's airspace, is probably uncontrolled

WHY = {"B": "where every aircraft needs a controller's clearance to enter",
       "C": "where every aircraft must be talking to a controller",
       "D": "round a towered airport, where every aircraft must be talking to the tower"}

# The FAA's en-route centers, by where each one sits. The nearest is probably the one working the
# airspace overhead: a rough rule near a boundary, and said as a guess.
CENTERS = [("Albuquerque", 35.17, -106.57), ("Anchorage", 61.23, -149.78), ("Atlanta", 33.38, -84.30),
           ("Boston", 42.74, -71.48), ("Chicago", 41.78, -88.33), ("Cleveland", 41.30, -82.21),
           ("Denver", 40.19, -105.13), ("Fort Worth", 32.83, -97.07), ("Honolulu", 21.32, -157.92),
           ("Houston", 29.96, -95.33), ("Indianapolis", 39.74, -86.28), ("Jacksonville", 30.70, -81.91),
           ("Kansas City", 38.88, -94.79), ("Los Angeles", 34.60, -118.08), ("Memphis", 35.07, -89.96),
           ("Miami", 25.82, -80.32), ("Minneapolis", 44.64, -93.15), ("New York", 40.78, -73.10),
           ("Oakland", 37.54, -122.02), ("Salt Lake", 40.79, -111.95), ("Seattle", 47.29, -122.19),
           ("Washington", 39.10, -77.54)]
CENTER_REACH_NM = 450

SQUAWKS = {"1200": "the code for flying visually, with none assigned by a controller",
           "1202": "the code for a glider, with none assigned by a controller",
           "1255": "the code for an aircraft fighting a fire",
           "1277": "the code for a search and rescue flight",
           "2000": "the code for a flight a controller hasn't given one yet",
           "7400": "the code for a drone that has lost its control link",
           "7500": "the code for a hijacking",
           "7600": "the code for a radio that has failed",
           "7700": "the code for an emergency"}


def _feet(ft):
    return f"{int(round(ft / 100) * 100):,} ft"


def _inside(lat, lon, ring):
    """Ray casting on [lat, lon] points: close enough at an airport's scale."""
    hit = False
    for (y1, x1), (y2, x2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def airspace(a, airport):
    """(class letter, words) for where it is now."""
    alt = a["alt"]
    if alt >= CLASS_A_FT:
        return "A", "Class A: above 18,000 ft every flight is on an instrument flight plan, with a controller"
    for s in airport.get("airspace") or []:
        if s["floor"] <= alt <= s["ceiling"] and any(_inside(a["lat"], a["lon"], r) for r in s["rings"]):
            whose = airport.get("city") if s["id"] == airport.get("iata") and airport.get("city") else s["id"]
            return s["class"], f"{whose}'s Class {s['class']} airspace, {WHY.get(s['class'], 'controlled airspace')}"
    if alt - (airport.get("elevation_ft") or 0) < CLASS_G_FT:
        return "G", "Probably Class G: low and outside the airport's airspace, where no controller is involved"
    return "E", "Class E: controlled airspace, where a flight flying visually needn't talk to anyone"


def _center(lat, lon):
    d, name = min((geo.haversine_nm(lat, lon, clat, clon), n) for n, clat, clon in CENTERS)
    return name if d <= CENTER_REACH_NM else None


def talking(a, airport, cls):
    """Who it is probably talking to: a guess from its height, where it is and its squawk."""
    sq, alt = a.get("squawk"), a["alt"]
    city = airport.get("city") or airport.get("iata") or "the airport's"
    if sq == "7600":
        return "Nobody, if its squawk is right: it says its radio has failed"
    if sq in ("1200", "1202") and cls not in ("B", "C", "D"):
        return "Probably nobody: flying visually out here needs no controller"
    near = geo.haversine_nm(a["lat"], a["lon"], airport["lat"], airport["lon"])
    low = alt - (airport.get("elevation_ft") or 0) < TOWER_FT
    if cls == "D" or (low and near <= TOWER_NM and a.get("activity") in ("arr", "dep")):
        return f"Probably {city} Tower"
    if alt < APPROACH_FT and near <= APPROACH_NM:
        return f"Probably {city} Approach, the radar controllers for the airspace round {airport.get('iata') or 'the airport'}"
    center = _center(a["lat"], a["lon"])
    return f"Probably {center} Center, the controllers for the high airways" if center else "Probably the area's en-route center"


def _final(a, airport):
    """(runway, nm out, feet above the 3° path) for an arrival on its final; else None."""
    way = next((w for w in landing_ways(airport, None) if w[0] == a.get("rwy")), None)
    if not way or a.get("track") is None:
        return None
    name, lat, lon, hdg = way
    ux, uy = math.sin(math.radians(hdg)), math.cos(math.radians(hdg))
    px, py = _xy(lat, lon, a["lat"], a["lon"])
    out, lateral = -(px * ux + py * uy), abs(px * uy - py * ux)
    if out <= 0 or lateral > FINAL_NM or abs((a["track"] - hdg + 180) % 360 - 180) > FINAL_DEG:
        return None
    return name, out, a["alt"] - (airport.get("elevation_ft") or 0) - out * GLIDE_FT_PER_NM


def procedure(a, airport):
    """What it is doing, as a controller would see it."""
    alt, v, act = a["alt"], a.get("vrate") or 0, a.get("activity")
    here = airport.get("iata") or airport.get("icao")
    if act == "arr":
        f = _final(a, airport)
        if f:
            name, out, gap = f
            on = "on the 3° glide path" if abs(gap) <= max(GLIDE_SLACK_FT, out * GLIDE_FT_PER_NM * 0.1) \
                else f"{'above' if gap > 0 else 'below'} the 3° glide path"
            return f"On final approach to {name}, {out:.1f} nm out, {on}"
        if a.get("rwy"):
            return f"Being lined up for runway {a['rwy']}" + (f", number {a['seq']} to land" if a.get("seq") else "")
        return f"Descending toward {here}"
    tgt = a.get("target_alt")
    toward = f" toward {_feet(tgt)}, the height set on its autopilot" if tgt and (tgt - alt) * v > 0 and abs(tgt - alt) > 300 else ""
    if act == "dep":
        return f"Climbing out of {here}{toward}"
    h = a.get("hospital")
    if h and h.get("state") != "left":
        return f"Heading for {h.get('short') or h.get('name')}"
    if alt >= CLASS_A_FT:
        level = f"flight level {round(alt / 100):03d}"
        return f"Cruising at {level}" if abs(v) <= 300 else f"{'Climbing' if v > 0 else 'Descending'} through {level}{toward}"
    if a.get("squawk") == "1200":
        return f"Flying visually at {_feet(alt)}, finding its own way"
    if abs(v) <= 300:
        return f"Level at {_feet(alt)}"
    return f"{'Climbing' if v > 0 else 'Descending'} through {_feet(alt)}{toward}"


def squawk(code):
    if not code or not re.fullmatch(r"[0-7]{4}", str(code)):
        return None
    return f"{code}, {SQUAWKS.get(code) or 'a code a controller gave it, so it shows as this flight on their radar'}"


def describe(a, airport):
    """{doing, talking, airspace, squawk} in words for an aircraft in the air, else None."""
    if not a or a.get("on_ground") or a.get("lat") is None or a.get("alt") is None:
        return None
    cls, where = airspace(a, airport)
    return {"doing": procedure(a, airport), "talking": talking(a, airport, cls), "airspace": where,
            "squawk": squawk(a.get("squawk"))}
