import copy
import logging
import re

from ..core import geo
from . import airports

log = logging.getLogger("cloudwall")

def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-") or "place"


def _zip(z):
    """TOML reads an unquoted 02134 as 2134."""
    return str(z).strip().zfill(5) if isinstance(z, int) else str(z).strip()


def locate_home(h, what="[home]"):
    h = dict(h)
    if h.get("lat") is not None and h.get("lon") is not None:
        h["lat"], h["lon"] = float(h["lat"]), float(h["lon"])
    elif h.get("zip"):
        h["zip"] = _zip(h["zip"])
        p = airports.zip_point(h["zip"])
        if not p:
            raise ValueError(f"{what}: {h['zip']} isn't a US ZIP code CloudWall knows: give lat and lon instead")
        h["lat"], h["lon"] = p
    else:
        raise ValueError(f"{what} needs lat and lon, or zip")
    return h


def _check_runways(ways, what):
    """Runways given in the settings: each {name "10L/28R", ends [[lat, lon], [lat, lon]] in the name's order}."""
    point = lambda e: (isinstance(e, list) and len(e) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in e)
                       and -90 <= e[0] <= 90 and -180 <= e[1] <= 180)
    for w in ways if isinstance(ways, list) else [ways]:
        name, ends = (w.get("name"), w.get("ends")) if isinstance(w, dict) else (None, None)
        if not (isinstance(name, str) and len(name.split("/")) == 2 and all(n.strip() for n in name.split("/"))
                and isinstance(ends, list) and len(ends) == 2 and all(point(e) for e in ends)):
            raise ValueError(f'{what}: each runway is written {{name = "10L/28R", ends = [[lat, lon], [lat, lon]]}}, '
                             f"an end for each half of the name, not {w!r}")


def complete_airport(ap, home, radius_nm):
    ap = dict(ap)
    if "runways" in ap:
        _check_runways(ap["runways"], f"[airport] {ap.get('icao') or ''}".rstrip())
    for f in ap.get("others") or []:
        if isinstance(f, dict) and "runways" in f:
            _check_runways(f["runways"], f"[[airport.others]] {f.get('code') or f.get('icao') or ''}".rstrip())
    if str(ap.get("icao") or "auto").lower() == "auto" and not ap.get("iata"):
        ap["icao"] = airports.pick_airport(home["lat"], home["lon"])
        if not ap["icao"]:
            raise ValueError(f"no airport with airline service near {home['lat']:.3f}, {home['lon']:.3f}: give its ICAO code")
    if str(ap.get("icao") or "").lower() == "auto":      # named by its IATA code alone
        ap["icao"] = ""
    rec = airports.lookup(ap.get("icao")) or airports.lookup(ap.get("iata"))
    if rec and ap.get("lat") is not None and ap.get("lon") is not None:
        off = geo.haversine_nm(float(ap["lat"]), float(ap["lon"]), rec["lat"], rec["lon"])
        if off > 10:
            log.warning("[airport] %s: the config's lat/lon are %.0f nm from %s; the position from the config is used",
                        rec["icao"], off, rec["name"])
    if rec:
        for k in ("icao", "iata", "city", "name", "lat", "lon"):
            if ap.get(k) in (None, ""):
                ap[k] = rec[k]
    if ap.get("lat") is None or ap.get("lon") is None:
        raise ValueError(f"airport {ap.get('icao') or '(no code)'} isn't in CloudWall's table: "
                         "give its lat and lon (and iata and city) in the config")
    ap["icao"] = str(ap.get("icao") or "").upper()
    if not ap.get("iata"):
        ap["iata"] = (rec or {}).get("code") or ap["icao"]
    ap.setdefault("city", ap.get("name") or ap["iata"])
    # the house's time zone: the screens' clocks keep it wherever they are opened
    ap["tz"] = ap.get("tz") or (rec or {}).get("tz") or None
    if ap.get("elevation_ft") is None:
        ap["elevation_ft"] = airports.elevation_ft(ap["icao"]) or 0
    if "others" not in ap:
        ap["others"] = airports.nearby(home["lat"], home["lon"], radius_nm, exclude=[ap["icao"], ap["iata"]])[:6]
    for f in ap["others"]:
        if f.get("elevation_ft") is None:
            f["elevation_ft"] = airports.elevation_ft(f.get("icao") or f.get("code")) or home.get("elevation_ft") or 0
        if "runways" not in f:
            f["runways"] = airports.runways((airports.lookup(f.get("icao") or f.get("code")) or {}).get("icao"))
    if "runways" not in ap:
        ap["runways"] = airports.runways(ap["icao"])
    if "airspace" not in ap:
        ap["airspace"] = airports.airspace_near(home["lat"], home["lon"], own=ap["iata"])
    if "navaids" not in ap:
        ap["navaids"] = airports.navaids_near(home["lat"], home["lon"])
    # past the radar's longest range: where medical helicopters are going
    if "helipads" not in ap:
        ap["helipads"] = airports.helipads_near(home["lat"], home["lon"], max(30, radius_nm + 15))
    return ap


def complete_place(cfg):
    c = dict(cfg)
    c["home"] = locate_home(cfg["home"])
    c["airport"] = complete_airport(cfg["airport"], c["home"], cfg["tracking"]["radius_nm"])
    if c["home"].get("elevation_ft") is None:
        c["home"]["elevation_ft"] = c["airport"]["elevation_ft"]
    return c


def entry(p, what):
    home = locate_home({"name": p.get("name"), "lat": p.get("lat"), "lon": p.get("lon"), "zip": p.get("zip"),
                        "elevation_ft": p.get("elevation_ft")}, what)
    if not home["name"]:
        home["name"] = f"ZIP {home['zip']}" if home.get("zip") else f"{home['lat']:.3f}, {home['lon']:.3f}"
    a = p.get("airport") or "auto"
    ap = dict(a) if isinstance(a, dict) else {"icao": str(a)}
    if "others" in p:
        ap["others"] = p["others"]
    return home, ap


def place_config(cfg, pid, home, airport):
    c = copy.deepcopy({k: v for k, v in cfg.items() if k != "places"})
    c["home"], c["airport"] = dict(home), dict(airport)
    c = complete_place(c)
    c["place"] = {"id": pid, "name": home["name"]}
    return c


def unique_id(name, taken, unusable=None):
    pid = base = _slug(name)
    n = 2
    while pid in taken or (unusable and unusable(pid)):
        pid, n = f"{base}-{n}", n + 1
    return pid


def places(cfg):
    entries = [(dict(cfg["home"], name=cfg["home"].get("name") or "Home"), cfg["airport"])]
    for i, p in enumerate(cfg.get("places") or []):
        entries.append(entry(p, f"[[places]] entry {i + 1} ({p.get('name') or 'no name'})"))
    out, ids = [], set()
    for home, airport in entries:
        pid = unique_id(home["name"], ids)
        ids.add(pid)
        out.append(place_config(cfg, pid, home, airport))
    return out


def kiosk_place(cfg, places_):
    want = str(cfg.get("kiosk", {}).get("place") or "").strip().lower()
    return next((p["place"]["id"] for p in places_ if want in (p["place"]["id"], p["place"]["name"].lower())),
                places_[0]["place"]["id"])
