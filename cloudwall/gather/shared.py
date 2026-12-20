import threading
import time

from . import area, feeds, tfr, weather

# a little under how often a place asks (place.py), so a lone place always gets a fresh one
WEATHER_S = 270
MILITARY_S = 50
RESTRICTIONS_S = 870
AIRPORTS_S = 870


class Shared:
    def __init__(self, enricher):
        self.enricher = enricher
        self.tfrs = tfr.TFRs()
        self.lock = threading.Lock()
        self.kept = {}

    def once(self, key, max_age, fetch):
        with self.lock:
            item = self.kept.setdefault(key, {"lock": threading.Lock(), "at": 0.0, "value": None})
        with item["lock"]:
            if time.time() - item["at"] >= max_age:
                item["value"] = fetch()
                item["at"] = time.time()
            return item["value"]

    def weather(self, icao):
        return self.once(("weather", icao), WEATHER_S, lambda: weather.fetch_all(icao))

    def airports(self, icao, lat, lon, radius_nm):
        return self.once(("airports", icao, radius_nm), AIRPORTS_S, lambda: area.fetch(icao, lat, lon, radius_nm))

    def military(self, url):
        return self.once(("military", url), MILITARY_S, lambda: feeds.military_unplaced(url))

    def restrictions(self, home, radius_nm):
        return self.tfrs.candidates(self.once("restrictions", RESTRICTIONS_S, self.tfrs.fetch), home, radius_nm)
