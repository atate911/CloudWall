"""Which channel an aircraft is probably on, from where it is and what it is doing."""
from ..core import geo

TOWER_NM = 6             # inside this and below TOWER_AGL_FT: the tower's
TOWER_AGL_FT = 3000
TERMINAL_NM = 40         # inside this and below TERMINAL_FT, approach or departure's
TERMINAL_FT = 15000


def likely_kinds(a, airport, towered=True):
    """a: the tracker's (lat, lon, alt, on_ground, local: "arriving"/"departing"); airport: lat, lon,
    elevation_ft. Most likely first."""
    dist = geo.haversine_nm(airport["lat"], airport["lon"], a["lat"], a["lon"])
    if not towered:
        return ["ctaf", "unicom", "approach"] if dist < TERMINAL_NM else ["center"]
    if a.get("on_ground"):
        return ["ground", "tower", "clearance"] if dist < 3 else []
    alt = a.get("alt")
    if alt is None:
        return ["approach", "center"]
    agl = alt - airport.get("elevation_ft", 0)
    going = a.get("local")
    if dist <= TOWER_NM and agl <= TOWER_AGL_FT:
        return ["tower", "departure" if going == "departing" else "approach"]
    if dist <= TERMINAL_NM and alt <= TERMINAL_FT:
        if going == "departing":
            return ["departure", "approach", "center"]
        return ["approach", "departure", "tower", "center"]
    return ["center", "approach"]


def likely_channels(a, airport, channels, towered=None):
    """Many airports list approach and departure as one, so each kind's partner follows it."""
    ident = airport.get("icao", "")
    if towered is None:
        towered = any(c.kind == "tower" and c.airport == ident for c in channels)
    out = []
    for kind in likely_kinds(a, airport, towered):
        found = [c for c in channels if c.kind == kind]
        found.sort(key=lambda c: (c.airport != ident, c.freq))
        out += [c for c in found if c not in out]
    return out
