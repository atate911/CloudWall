"""Winds and temperatures aloft over a place, and the freezing level through the next day, from the
GFS model (Open-Meteo, as the contrail forecast is)."""
import calendar
import time

from ..core.http import get_json

LEVELS = (925, 850, 700, 600, 500, 400, 300, 250, 200)          # hPa: about 2,500 to 39,000 ft
URL = ("https://api.open-meteo.com/v1/gfs?latitude={lat:.3f}&longitude={lon:.3f}&forecast_days=2&timezone=UTC&wind_speed_unit=kn"
       "&hourly=freezing_level_height," + ",".join(f"{v}_{p}hPa" for p in LEVELS
                                                  for v in ("temperature", "wind_speed", "wind_direction", "geopotential_height")))
FT = 3.28084


def parse(data, now=None):
    """{at, levels ([{hpa, ft, dir, kt, temp_c}], lowest first), freezing_ft, freezing ([{time, ft}], hourly,
    the next day), source}. A value the model leaves out is left out here too."""
    h = data["hourly"]
    now = now or time.time()
    stamps = [calendar.timegm(time.strptime(t, "%Y-%m-%dT%H:%M")) for t in h["time"]]
    i = min(range(len(stamps)), key=lambda k: abs(stamps[k] - now))
    levels = []
    for p in LEVELS:
        vals = [(h.get(f"{v}_{p}hPa") or [None] * len(stamps))[i] for v in ("geopotential_height", "wind_direction", "wind_speed", "temperature")]
        z, d, kt, t = vals
        if z is None or t is None:
            continue
        levels.append({"hpa": p, "ft": round(z * FT / 100) * 100, "dir": None if d is None else round(d) % 360 or 360,
                       "kt": None if kt is None else round(kt), "temp_c": round(t, 1)})
    fz = h.get("freezing_level_height") or []
    freezing = [{"time": stamps[k], "ft": round(fz[k] * FT / 100) * 100} for k in range(i, min(i + 25, len(fz))) if fz[k] is not None]
    return {"at": stamps[i], "levels": sorted(levels, key=lambda l: l["ft"]), "freezing_ft": freezing[0]["ft"] if freezing else None,
            "freezing": freezing, "source": "GFS via Open-Meteo"}


def fetch(lat, lon, now=None):
    return parse(get_json(URL.format(lat=lat, lon=lon), timeout=20), now)


def demo():
    now = int(time.time()) // 3600 * 3600
    rows = ((925, 2500, 100, 22, 5), (850, 4900, 150, 28, 0), (700, 9900, 185, 34, -6), (600, 13800, 200, 42, -12), (500, 18300, 210, 58, -21),
            (400, 23600, 220, 78, -33), (300, 30000, 230, 104, -46), (250, 34000, 235, 116, -52), (200, 38600, 240, 98, -56))
    return {"at": now, "levels": [{"hpa": p, "ft": ft, "dir": d, "kt": kt, "temp_c": t} for p, ft, d, kt, t in rows],
            "freezing_ft": 5000, "freezing": [{"time": now + k * 3600, "ft": 5000 + 150 * k} for k in range(25)], "source": "demo"}
