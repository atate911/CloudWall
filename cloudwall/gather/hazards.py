"""Weather hazards near an airport, from the Aviation Weather Center: its advisories (SIGMETs, the
graphical AIRMETs, the center weather advisories) and pilot reports, kept to those that touch the
airport's reach, ranked, and put in words; and what was checked and found clear."""
import json
import math
import re
import time

from ..core import geo
from ..core.http import fetch
from ..reference import about
from . import weather_words
from .weather import seconds

BASE = "https://aviationweather.gov/api/data"
INTENSITY = {"TRC": "trace", "LGT": "light", "LGT-MOD": "light to moderate", "MOD": "moderate", "MOD-SEV": "moderate to severe",
             "SEV": "severe", "EXTRM": "extreme", "NEG": None, "NONE": None}
ICE_TYPE = {"RIME": "rime", "CLR": "clear", "MXD": "mixed"}
LIGHTNING = re.compile(r"\b(LTG|LIGHTN?ING|LIGHTING) STR(UC)?K|STRUCK BY (LTG|LIGHTNING)|\bLTG STRIKE", re.I)
TOPS = re.compile(r"/SK [^/]*?(\w{3})(\d{3})-TOP(\d{3})")
PLACE = re.compile(r"/OV ([A-Z0-9]{3,4})(\d{3})?(\d{3})?")
GAIRMET_KEEP_S = 2 * 3600          # a G-AIRMET snapshot this far from now isn't the one in force
DUE_TO = {"PCPN": "precipitation", "BR": "mist", "FG": "fog", "HZ": "haze", "FU": "smoke", "CLDS": "cloud", "DU": "dust", "SN": "snow", "RA": "rain"}


def get_list(url):
    """A JSON list; the service answers 204 with no body when there's nothing."""
    data, _ = fetch(url, 15)
    return json.loads(data) if data.strip() else []


def fetch_advisories():
    """Every advisory in force in the US, as the service gives them: (sigmets, gairmets, cwas)."""
    return (get_list(f"{BASE}/airsigmet?format=json"), get_list(f"{BASE}/gairmet?format=json"), get_list(f"{BASE}/cwa?format=json"))


def fetch_pireps(icao, radius_nm):
    return get_list(f"{BASE}/pirep?id={icao}&distance={int(radius_nm)}&age=3&format=json")


# ---------- where ----------
def inside(poly, lat, lon):
    c = False
    for i in range(len(poly)):
        (y1, x1), (y2, x2) = poly[i], poly[i - 1]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _edge_nm(lat, lon, a, b):
    """Distance from a point to a segment, flat-earth near the point (good to a few percent at these ranges)."""
    k = math.cos(math.radians(lat))
    ax, ay, bx, by = (a[1] - lon) * k * 60, (a[0] - lat) * 60, (b[1] - lon) * k * 60, (b[0] - lat) * 60
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + t * dx, ay + t * dy)


def reach(poly, lat, lon):
    """(over the airport, nm to the area's nearest edge)."""
    if len(poly) < 3:
        return False, min((_edge_nm(lat, lon, poly[i], poly[i + 1]) for i in range(len(poly) - 1)), default=1e9)
    if inside(poly, lat, lon):
        return True, 0.0
    return False, min(_edge_nm(lat, lon, poly[i], poly[i - 1]) for i in range(len(poly)))


def _poly(coords):
    out = []
    for c in coords or []:
        try:
            out.append([float(c["lat"]), float(c["lon"])])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _height(v, fzl=None):
    """A G-AIRMET height: '180' (hundreds of feet), 'SFC', 'FZL' -> words."""
    if v in (None, ""):
        return None
    s = str(v).upper()
    if s == "SFC":
        return "the surface"
    if s == "FZL":
        return fzl or "the freezing level"
    try:
        ft = int(float(s)) * 100
    except ValueError:
        return None
    return f"FL{ft // 100:03d}" if ft >= 18000 else f"{weather_words.num(ft)} ft"


def _span(lo, hi):
    return f"from {lo} to {hi}" if lo and hi else f"up to {hi}" if hi else f"from {lo} up" if lo else ""


# ---------- the advisories in words ----------
def _gairmet(g, fzl):
    hz, sev = (g.get("hazard") or "").upper(), INTENSITY.get((g.get("severity") or "").upper())
    lo, hi = _height(g.get("fzlbase")), _height(g.get("fzltop"))
    if lo and hi:                                  # the advisory's own range for the freezing level
        fzl = f"the freezing level ({lo.removesuffix(' ft') if hi.endswith(' ft') else lo} to {hi})" if lo != hi else f"the freezing level ({lo})"
    due = g.get("due_to") or ""
    span = _span(_height(g.get("base"), fzl), _height(g.get("top")))
    if hz == "IFR":
        wx = [DUE_TO[t] for t in re.split(r"[\s/]+", due) if t in DUE_TO]
        return 50, "Low cloud and poor visibility (IFR)", f"Ceilings below 1,000 ft or visibility below 3 miles{', in ' + ', '.join(wx) if wx else ''}."
    if hz == "MT_OBSC":
        return 45, "Mountains hidden in cloud", "Mountain tops obscured" + (" by cloud and mist." if "BR" in due else " by cloud.")
    if hz.startswith("TURB"):
        return 55 + (10 if sev and "severe" in sev else 0), f"Turbulence{': ' + sev if sev else ''}", f"{cap(span)}." if span else ""
    if hz == "ICE":
        return 60 + (10 if sev and "severe" in sev else 0), f"Icing{': ' + sev if sev else ''}, in cloud and rain", f"{cap(span)}." if span else ""
    if hz == "LLWS":
        return 60, "Low-level wind shear", "Wind changing sharply within 2,000 ft of the ground."
    if hz == "SFC_WND":
        return 50, "Strong surface wind", "Sustained over 30 knots."
    return None


def cap(t):
    return weather_words.cap(t)


SIGMET_WORDS = {"CONVECTIVE": "Thunderstorms", "TS": "Thunderstorms", "TURB": "Severe turbulence", "ICE": "Severe icing",
                "IFR": "Low cloud and poor visibility", "MTN OBSCN": "Mountains hidden in cloud", "ASH": "Volcanic ash"}
CWA_WORDS = {"TS": "Thunderstorms", "TURB": "Turbulence", "ICE": "Icing", "IFR": "Low cloud and poor visibility",
             "PCPN": "Heavy precipitation", "SFC_WND": "Strong surface wind", "LLWS": "Low-level wind shear"}


def advisories(raw, lat, lon, radius_nm, now=None, fzl=None):
    """The advisories that reach within radius_nm of (lat, lon), as hazards."""
    now = now or time.time()
    sigmets, gairmets, cwas = raw
    out = []
    for s in sigmets or []:
        if (s.get("airSigmetType") or "").upper() != "SIGMET" or (s.get("validTimeTo") or now) < now:
            continue
        poly = _poly(s.get("coords"))
        over, nm = reach(poly, lat, lon) if poly else (False, 1e9)
        if nm > radius_nm:
            continue
        hz = (s.get("hazard") or "").upper()
        lo, hi = s.get("altitudeLow1"), s.get("altitudeHi1")
        span = _span(lo and f"{weather_words.num(lo)} ft", hi and (f"FL{hi // 100:03d}" if hi >= 18000 else f"{weather_words.num(hi)} ft"))
        move = f" Moving {weather_words.long_point(s['movementDir'] + 180)}ward at {s['movementSpd']} kt." \
            if s.get("movementDir") is not None and s.get("movementSpd") else ""
        out.append({"kind": "sigmet", "rank": 90 if hz == "CONVECTIVE" else 80, "title": SIGMET_WORDS.get(hz, cap(hz.lower()) or "Severe weather"),
                    "detail": f"{cap(span) + '.' if span else ''}{move}".strip(), "source": "Convective SIGMET" if hz == "CONVECTIVE" else "SIGMET",
                    "over": over, "nm": round(nm), "until": s.get("validTimeTo"), "poly": poly})
    # the graphical AIRMETs come as snapshots three hours apart: the one nearest now, of each tag
    snaps = [g for g in gairmets or [] if abs((seconds(g.get("validTime")) or 0) - now) <= GAIRMET_KEEP_S]
    best = {}
    for g in snaps:
        key = (g.get("product"), g.get("tag"), g.get("hazard"))
        if key not in best or abs(seconds(g["validTime"]) - now) < abs(seconds(best[key]["validTime"]) - now):
            best[key] = g
    for g in best.values():
        if (g.get("geometryType") or "").upper() != "AREA" or (g.get("hazard") or "").upper() in ("FZLVL", "M_FZLVL"):
            continue
        poly = _poly(g.get("coords"))
        over, nm = reach(poly, lat, lon) if poly else (False, 1e9)
        words = _gairmet(g, fzl)
        if nm > radius_nm or not words:
            continue
        rank, title, detail = words
        product = cap((g.get("product") or "").lower())
        out.append({"kind": "airmet", "rank": rank + (5 if over else 0), "title": title, "detail": detail,
                    "source": f"AIRMET {product}".strip(), "over": over, "nm": round(nm), "until": g.get("expireTime"), "poly": poly})
    for c in cwas or []:
        if (c.get("validTimeTo") or now) < now:
            continue
        poly = _poly(c.get("coords"))
        over, nm = reach(poly, lat, lon) if poly else (False, 1e9)
        if nm > radius_nm:
            continue
        hz, how = (c.get("hazard") or "").upper(), INTENSITY.get((c.get("qualifier") or "").upper())
        out.append({"kind": "cwa", "rank": 70, "title": f"{CWA_WORDS.get(hz, cap(hz.lower()) or 'Hazardous weather')}{': ' + how if how else ''}",
                    "detail": f"From {c['name']} Center." if c.get("name") else "",
                    "source": "Center weather advisory", "over": over, "nm": round(nm), "until": c.get("validTimeTo"), "poly": poly})
    return out


# ---------- pilot reports in words ----------
def aircraft_name(code):
    e = about.entry(code) if code else None
    return (e or {}).get("name") or code or "An aircraft"


def pirep(p, lat, lon, field_ft=0):
    """A pilot report as a hazard (or, with nothing hazardous in it, a note of what the pilot saw)."""
    raw = p.get("rawOb") or ""
    fl = p.get("fltLvl")
    ft = fl * 100 if isinstance(fl, (int, float)) else None
    what, rank = [], 20
    if LIGHTNING.search(raw):
        what.append("struck by lightning")
        rank = 75
    tb = INTENSITY.get((p.get("tbInt1") or "").upper())
    if tb:
        what.append(f"{tb} turbulence")
        rank = max(rank, 65 if "severe" in tb else 50 if "moderate" in tb else 30)
    ice = INTENSITY.get((p.get("icgInt1") or "").upper())
    if ice:
        kind = ICE_TYPE.get((p.get("icgType1") or "").upper(), "")
        what.append(f"{ice} {kind + ' ' if kind else ''}ice")
        rank = max(rank, 65 if "severe" in ice else 50 if "moderate" in ice else 35)
    m = TOPS.search(raw)
    if m:
        what.append(f"{weather_words.COVER.get(m.group(1), m.group(1).lower())} at {weather_words.num(int(m.group(2)) * 100)} ft, "
                    f"tops {weather_words.num(int(m.group(3)) * 100)} ft")
    if not what:
        return None
    nm = geo.haversine_nm(lat, lon, p["lat"], p["lon"])
    brg = geo.bearing_deg(lat, lon, p["lat"], p["lon"])
    where = "over the airport" if nm < 3 else f"{round(nm)} nm {geo.compass(brg)}"
    height = "on the approach" if ft is not None and ft - field_ft < 1500 else \
        (f"at FL{fl:03d}" if ft and ft >= 18000 else f"at {weather_words.num(ft)} ft" if ft else "")
    temp = f", {p['temp']:g}°C outside" if p.get("temp") is not None else ""
    urgent = (p.get("pirepType") or "").upper() == "URGENT PIREP" or bool(re.search(r"\bUUA\b", raw))
    return {"kind": "pirep", "rank": rank + (10 if urgent else 0), "title": cap(", ".join(what)),
            "detail": f"{aircraft_name(p.get('acType'))}{' ' + height if height else ''}, {where}{temp}.",
            "source": "Urgent pilot report" if urgent else "Pilot report", "urgent": urgent, "over": nm < 3, "nm": round(nm),
            "time": p.get("obsTime"), "lat": p["lat"], "lon": p["lon"], "ft": ft}


# ---------- together ----------
def near(raw_advisories, raw_pireps, lat, lon, radius_nm, taf=None, field_ft=0, now=None, fzl=None):
    """{"items": hazards, most serious first, "clear": what was checked and found clear}.
    raw_advisories None means they couldn't be fetched: nothing is said about them."""
    now = now or time.time()
    items = advisories(raw_advisories, lat, lon, radius_nm, now, fzl) if raw_advisories is not None else []
    reports = [r for r in (pirep(p, lat, lon, field_ft) for p in raw_pireps or []) if r and r["nm"] <= radius_nm]
    items += reports
    items.sort(key=lambda h: (-h["rank"], h["nm"]))
    kept = {}                                      # one of each advisory (an AIRMET can come as several areas): the nearest
    for h in items:
        key = (h["source"], h["title"]) if h["kind"] != "pirep" else id(h)
        if key not in kept:
            kept[key] = h
        elif h["over"] and not kept[key]["over"]:
            kept[key]["over"] = True
    items = list(kept.values())
    clear = []
    titles = " ".join(h["title"].lower() for h in items)
    if raw_advisories is not None:
        if not any(h["kind"] in ("sigmet", "cwa") for h in items):
            clear.append("No SIGMETs or center weather advisories")
        if "turbulence" not in titles:
            clear.append("No turbulence advised or reported")
        if "icing" not in titles and " ice" not in f" {titles}":
            clear.append("No icing advised or reported")
    periods = (taf or {}).get("periods") or []
    if periods and not any(p.get("wind_shear") for p in periods):
        clear.append("No wind shear in the forecast")
    if periods and not any("thunderstorm" in (p.get("weather") or "") for p in periods):
        clear.append("No thunderstorms in the forecast")
    return {"items": items, "clear": clear, "radius_nm": radius_nm, "checked": raw_advisories is not None}


def demo(home):
    """Demo hazards, as the service would send them: (advisories, pilot reports): icing over the
    airport, low cloud nearby, an urgent pilot report and a routine one."""
    lat, lon, now = home["lat"], home["lon"], time.time()
    box = lambda dlat, dlon, s: [[lat + dlat - s, lon + dlon - s], [lat + dlat - s, lon + dlon + s], [lat + dlat + s, lon + dlon + s],
                                 [lat + dlat + s, lon + dlon - s]]
    vt = time.strftime("%Y-%m-%dT%H:00:00Z", time.gmtime(now))
    gair = [{"product": "ZULU", "tag": "1W", "hazard": "ICE", "severity": "MOD", "geometryType": "AREA", "validTime": vt,
             "expireTime": now + 3 * 3600, "base": "FZL", "top": "200", "coords": [{"lat": a, "lon": b} for a, b in box(0, 0, 1.5)]},
            {"product": "SIERRA", "tag": "2W", "hazard": "IFR", "geometryType": "AREA", "validTime": vt, "expireTime": now + 3 * 3600,
             "due_to": "CIG BLW 010 VIS BLW 3SM BR FG", "coords": [{"lat": a, "lon": b} for a, b in box(-1.2, 0.2, 0.5)]}]
    reps = [{"rawOb": "UA /OV PDX180035/TM 0725/FL135/TP A333/RM LTG STRIKE", "pirepType": "Urgent PIREP", "fltLvl": 135, "acType": "A333",
             "lat": lat - 0.58, "lon": lon, "obsTime": now - 3 * 3600},
            {"rawOb": "UA /OV PDX090020/TM 0900/FL080/TP B738/TB LGT", "fltLvl": 80, "acType": "B738", "tbInt1": "LGT",
             "lat": lat, "lon": lon + 0.47, "obsTime": now - 1800}]
    return ([], gair, []), reps
