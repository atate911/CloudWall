"""The weather at the airports around a place: each one's latest report and its forecast's flight
categories, from the Aviation Weather Center, nearest first."""
import json
import math
import re
import time

from ..core import geo
from ..core.http import fetch as http_fetch
from ..reference import airports
from . import weather, weather_words

BASE = "https://aviationweather.gov/api/data"
SUFFIX = re.compile(r"\s+(Arpt|Airport|Muni|Rgnl|Intl|Fld|Field|Arpk|Arfld|AAF|Ind|Airpark|Co|Cnty|State)\.?$", re.I)
TAF_IDS = 40                                   # stations a forecast request asks for at once


def get_list(url):
    """A JSON list; the service answers 204 with no body when there's nothing."""
    data, _ = http_fetch(url, 15)
    return json.loads(data) if data.strip() else []


def short_name(name, icao):
    """'Portland/Troutdale Arpt, OR, US' -> 'Portland/Troutdale'."""
    s = (name or "").split(",")[0].strip()
    for _ in range(3):
        s = SUFFIX.sub("", s)
    return s or icao


def strip(taf):
    """A forecast as its flight categories through time."""
    return [{"from": p["from"], "to": p["to"], "category": p["category"], "change": p["change"], "probability": p["probability"]}
            for p in weather.decode_taf(taf)["periods"]]


def fetch(icao, lat, lon, radius_nm):
    """[{icao, name, lat, lon, nm, bearing, time, category, wind, visibility, visibility_plus, ceiling,
    weather, temp_c, dew_c, raw, summary, forecast}], nearest first; forecast is null for an airport
    that issues none."""
    dlat, dlon = radius_nm / 60, radius_nm / (60 * max(0.2, math.cos(math.radians(lat))))
    metars = get_list(f"{BASE}/metar?bbox={lat - dlat:.2f},{lon - dlon:.2f},{lat + dlat:.2f},{lon + dlon:.2f}&format=json")
    out = {}
    for m in metars:
        sid = m.get("icaoId")
        if not sid or sid == icao or m.get("lat") is None or m.get("obsTime") is None:
            continue
        nm = geo.haversine_nm(lat, lon, m["lat"], m["lon"])
        if nm > radius_nm or (sid in out and out[sid]["time"] >= m["obsTime"]):
            continue
        d = weather.decode_metar(m, round((m.get("elev") or 0) * 3.281))
        out[sid] = {"icao": sid, "name": short_name(m.get("name"), sid), "lat": m["lat"], "lon": m["lon"], "nm": round(nm, 1),
                    "bearing": round(geo.bearing_deg(lat, lon, m["lat"], m["lon"])), "time": d["time"], "category": d["category"],
                    "wind": d["wind"], "visibility": d["visibility"], "visibility_plus": d["visibility_plus"], "ceiling": d["ceiling"],
                    "weather": d["weather"], "temp_c": d["temp_c"], "dew_c": d["dew_c"], "raw": d["raw"],
                    "summary": weather_words.report(d)["summary"], "forecast": None}
    ids = sorted(out)
    for i in range(0, len(ids), TAF_IDS):
        tafs = get_list(f"{BASE}/taf?ids={','.join(ids[i:i + TAF_IDS])}&format=json")
        newest = {}
        for t in tafs:
            if t.get("icaoId") in out and str(t.get("issueTime")) >= str(newest.get(t["icaoId"], {}).get("issueTime", "")):
                newest[t["icaoId"]] = t
        for sid, t in newest.items():
            out[sid]["forecast"] = strip(t)
    return sorted(out.values(), key=lambda a: a["nm"])


def demo(home, icao, radius_nm=100):
    """Demo neighbours from the airport table: clear near home, fog to the south, low cloud east."""
    now = int(time.time()) // 3600 * 3600
    picks = [a for a in airports.nearby(home["lat"], home["lon"], radius_nm, exclude=[icao]) if a.get("icao")][:16]
    out = []
    for n, a in enumerate(picks):
        nm = geo.haversine_nm(home["lat"], home["lon"], a["lat"], a["lon"])
        brg = geo.bearing_deg(home["lat"], home["lon"], a["lat"], a["lon"])
        south, east = 120 < brg < 240 and nm > 40, 45 < brg < 120 and nm > 30
        cat = "LIFR" if south and n % 2 else "IFR" if south else "MVFR" if east else "VFR"
        ceil = {"LIFR": 300, "IFR": 800, "MVFR": 2400, "VFR": 6000}[cat]
        vis = {"LIFR": 0.5, "IFR": 2, "MVFR": 6, "VFR": 10}[cat]
        rep = {"category": cat, "ceiling": ceil, "visibility": vis, "visibility_plus": vis >= 10, "weather": "fog" if cat == "LIFR" else "",
               "wind": {"dir": None if cat == "LIFR" else 300, "speed": 0 if cat == "LIFR" else 6 + n % 5, "gust": None, "variable": False},
               "clouds": [{"cover": "OVC" if cat != "VFR" else "BKN", "base": ceil}]}
        later = "MVFR" if cat in ("LIFR", "IFR") else "VFR"
        out.append(dict(rep, icao=a["icao"], name=short_name(a["name"], a["icao"]), lat=a["lat"], lon=a["lon"], nm=round(nm, 1), bearing=round(brg),
                        time=now - 600, temp_c=6.0, dew_c=5.0 if cat != "VFR" else 2.0, raw=f"METAR {a['icao']} (demo)",
                        summary=weather_words.report(rep)["summary"],
                        forecast=[{"from": now, "to": now + 6 * 3600, "category": cat, "change": None, "probability": None},
                                  {"from": now + 6 * 3600, "to": now + 24 * 3600, "category": later, "change": "FM", "probability": None}]
                        if n % 3 else None))
    return sorted(out, key=lambda a: a["nm"])
