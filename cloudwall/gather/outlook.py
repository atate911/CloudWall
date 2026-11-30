"""The next day's temperatures at the house, hour by hour, from the GFS model (Open-Meteo, as the
contrail forecast is): an airport's own forecast gives none."""
import calendar
import math
import time

from ..core.http import get_json

URL = "https://api.open-meteo.com/v1/gfs?latitude={lat:.3f}&longitude={lon:.3f}&hourly=temperature_2m&forecast_days=2&timezone=UTC"
AHEAD_S = 30 * 3600


def parse(data, now=None):
    """{at, temps ([{time, temp_c}], each hour from the one before now to 30 hours on), source}."""
    now = now or time.time()
    h = data["hourly"]
    out = []
    for t, v in zip(h["time"], h.get("temperature_2m") or []):
        s = calendar.timegm(time.strptime(t, "%Y-%m-%dT%H:%M"))
        if v is not None and now - 3600 <= s <= now + AHEAD_S:
            out.append({"time": s, "temp_c": round(v, 1)})
    return {"at": now, "temps": out, "source": "GFS via Open-Meteo"}


def fetch(lat, lon, now=None):
    return parse(get_json(URL.format(lat=lat, lon=lon), timeout=20), now)


def demo(now=None):
    """A mild day: highest mid-afternoon, lowest before dawn (the demo's clock is the server's)."""
    now = int(now or time.time()) // 3600 * 3600
    hour = time.localtime(now).tm_hour
    temps = [{"time": now + k * 3600, "temp_c": round(8 + 3 * math.sin((hour + k - 9) / 24 * 2 * math.pi), 1)} for k in range(0, 31)]
    return {"at": now, "temps": temps, "source": "GFS via Open-Meteo"}
