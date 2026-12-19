"""A screen's own position, sent with its request, and how a place's sky is measured for it.

inside: every aircraft that could pass overhead the screen is in the place's feed, so distances, times and
what is overhead are measured from the screen. edge: measured from it too, though aircraft past it may be
missing. outside: past what the place watches; its home stays the point measured from."""
import re

from ..core import geo
from ..gather.weather_words import long_point

PLACES = 3          # decimal places of a position kept: about 100 m, as close as is needed or held
RANK = {"inside": 0, "edge": 1, "outside": 2}
KEEP_NM = 1.0       # another place's home must be this much nearer to take over: no flipping between two
POINT = re.compile(r"\s*(-?\d{1,3}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*")


def point(text):
    """"45.6312,-122.6601" -> {"lat": 45.631, "lon": -122.66}, or None."""
    m = POINT.fullmatch(text or "")
    if not m:
        return None
    lat, lon = float(m[1]), float(m[2])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return {"lat": round(lat, PLACES), "lon": round(lon, PLACES)}


def zone(cfg, at):
    """(nm from the place's home, "inside" | "edge" | "outside")."""
    home, t = cfg["home"], cfg["tracking"]
    nm = geo.haversine_nm(home["lat"], home["lon"], at["lat"], at["lon"])
    return nm, ("inside" if nm + t["overhead_nm"] <= t["radius_nm"] else "edge" if nm <= t["radius_nm"] else "outside")


def best(places, at, current):
    """The place that watches `at` best: inside before edge, then the nearest home, the current place
    keeping it unless another's is KEEP_NM nearer. None if none watches it."""
    ranked = []
    for p in places:
        nm, z = zone(p.cfg, at)
        if z != "outside":
            ranked.append((RANK[z], nm - (KEEP_NM if p is current else 0), p))
    return min(ranked, key=lambda r: r[:2])[2] if ranked else None


def _nm(nm):
    return f"{nm:.1f}" if nm < 10 else f"{nm:.0f}"


def observer(cfg, name, at, better=None):
    """The answer's `observer`. better: the name of another place that watches `at` better, or None."""
    nm, z = zone(cfg, at)
    home, radius = cfg["home"], cfg["tracking"]["radius_nm"]
    words = None
    if z == "edge":
        side = long_point(geo.bearing_deg(home["lat"], home["lon"], at["lat"], at["lon"]))
        words = (f"You're {_nm(nm)} nm from {name}, near the edge of the {radius:g} nm it watches, "
                 f"so aircraft past you to the {side} may be missing.")
    elif z == "outside":
        words = f"You're {_nm(nm)} nm from {name}, past the {radius:g} nm it watches, so this is {name}'s sky."
    if words and better:
        words += f" {better} watches where you are: choose it in the place menu."
    elif z == "outside":
        words += " To watch where you are, choose Add a place here in the place menu."
    return {"lat": at["lat"], "lon": at["lon"], "from_home_nm": round(nm, 1), "zone": z,
            "from": "home" if z == "outside" else "you", "words": words}

