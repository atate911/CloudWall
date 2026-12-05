"""The OpenSky Network's free API (an account's API client, OAuth2): where a flight in the air took off,
from the track OpenSky has of it since, and an airframe's flights of the last two days. Asked only
for the aircraft that matter, and no oftener than [opensky] daily_limit allows.
"""
import logging
import os
import threading
import time
import urllib.error
import urllib.parse

from ..core.http import get_json_headers, post_form
from ..reference import airports

log = logging.getLogger("cloudwall.opensky")
BASE = "https://opensky-network.org/api"
TOKEN_URL = "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token"
TOKEN_SPARE_S = 60          # a token is renewed this long before it expires
REFUSED_REST_S = 3600       # after the account's client is refused, it is tried again this often
DOWN_REST_S = 300           # after OpenSky fails to answer
HISTORY_S = 2 * 86400       # the longest span /flights/aircraft answers for at once
TAKEOFF_NM = 5              # a track starting this close to an airport, low, started there
TAKEOFF_FT = 3000           # and this little above it
TRACK_MAX_AGE_S = 18 * 3600


class Refused(Exception):
    pass


class OpenSky:
    name, label = "opensky", "OpenSky Network"

    def __init__(self, cfg, clock=time.time):
        o = cfg.get("opensky") or {}
        self.client_id = o.get("client_id") or os.environ.get("CLOUDWALL_OPENSKY_ID", "")
        self.secret = o.get("client_secret") or os.environ.get("CLOUDWALL_OPENSKY_SECRET", "")
        self.enabled = bool(self.client_id and self.secret)
        self.daily_limit = int(o.get("daily_limit") or 0)
        self.clock = clock
        self.lock = threading.Lock()
        self.token, self.token_until = None, 0.0
        self.rest_until, self.problem = 0.0, None
        self.day, self.used = None, 0
        self.remaining = None       # the credits OpenSky says are left today

    def _today(self):
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if day != self.day:
            self.day, self.used = day, 0

    def available(self):
        """May it be asked now?"""
        with self.lock:
            self._today()
            return (self.enabled and self.clock() >= self.rest_until
                    and (not self.daily_limit or self.used < self.daily_limit))

    def status(self):
        with self.lock:
            self._today()
            return {"enabled": self.enabled, "used_today": self.used, "daily_limit": self.daily_limit,
                    "remaining": self.remaining, "problem": self.problem}

    def _rest(self, seconds, problem=None):
        with self.lock:
            self.rest_until = self.clock() + seconds
            if problem:
                self.problem = problem

    def _token(self):
        if self.token and self.clock() < self.token_until:
            return self.token
        try:
            got = post_form(TOKEN_URL, {"grant_type": "client_credentials", "client_id": self.client_id,
                                        "client_secret": self.secret}, timeout=10)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                self._rest(REFUSED_REST_S, "it refuses the API client's ID and secret")
                raise Refused(self.problem) from None
            raise
        self.token = got["access_token"]
        self.token_until = self.clock() + float(got.get("expires_in") or 1800) - TOKEN_SPARE_S
        return self.token

    def _call(self, path, **params):
        """GET an API path: its JSON, or None when OpenSky has nothing (404). Counted against the day."""
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        with self.lock:
            self._today()
            self.used += 1
        for attempt in (1, 2):
            try:
                doc, headers = get_json_headers(url, timeout=15, headers={"Authorization": f"Bearer {self._token()}"})
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code == 401 and attempt == 1:          # the token lapsed early: one more with a new one
                    self.token = None
                    continue
                if e.code == 429:
                    try:
                        wait = int((e.headers or {}).get("X-Rate-Limit-Retry-After-Seconds") or 0)
                    except (TypeError, ValueError):
                        wait = 0
                    self._rest(wait or 3600)
                    with self.lock:
                        self.remaining = 0
                    log.info("OpenSky: today's credits are used up; asked again in %d min", (wait or 3600) // 60)
                    return None
                if e.code in (401, 403):
                    self._rest(REFUSED_REST_S, "it refuses the API client's token")
                    raise Refused(self.problem) from None
                self._rest(DOWN_REST_S)
                raise
            except OSError:
                self._rest(DOWN_REST_S)
                raise
            with self.lock:
                self.problem = None
                left = headers.get("x-rate-limit-remaining")
                if left is not None and str(left).strip().lstrip("-").isdigit():
                    self.remaining = int(left)
            return doc
        return None

    def takeoff(self, hexid, callsign=None):
        """Where the flight now in the air took off, from the start of OpenSky's track of it:
        {code, icao, iata, name, city, lat, lon, at}; None when the track doesn't start on or
        low over an airport (OpenSky's receivers didn't hear it leave)."""
        doc = self._call("/tracks/all", icao24=hexid.lower(), time=0)
        path = (doc or {}).get("path") or []
        if not path or len(path[0]) < 6:
            return None
        at, lat, lon, alt_m, _, on_ground = path[0][:6]
        if lat is None or lon is None or not isinstance(at, (int, float)) or self.clock() - at > TRACK_MAX_AGE_S:
            return None
        if callsign and (doc.get("callsign") or "").strip() not in ("", callsign.strip()):
            return None                                     # a track of its flight before this one
        near = airports.nearby(lat, lon, TAKEOFF_NM)
        if not near:
            return None
        ap = near[0]
        if not on_ground and alt_m is not None and alt_m * 3.28084 - (ap.get("elevation_ft") or 0) > TAKEOFF_FT:
            return None
        rec = airports.lookup(ap["icao"]) or {}
        return {"code": ap["code"], "icao": ap["icao"], "iata": rec.get("iata") or None, "name": ap["name"],
                "city": ap.get("city"), "lat": ap["lat"], "lon": ap["lon"], "at": int(at)}

    def flights(self, hexid):
        """The airframe's flights of the last two days as OpenSky has them, newest first: each
        {callsign, from, to, left, arrived}, an end {icao, iata, name, city} or null where OpenSky
        couldn't tell. OpenSky works flights out overnight, so today's appear tomorrow."""
        now = int(self.clock())
        doc = self._call("/flights/aircraft", icao24=hexid.lower(), begin=now - HISTORY_S, end=now)
        out = []
        for f in doc if isinstance(doc, list) else ():
            if not isinstance(f, dict) or not isinstance(f.get("firstSeen"), (int, float)):
                continue
            out.append({"callsign": (f.get("callsign") or "").strip() or None, "from": _end(f.get("estDepartureAirport")),
                        "to": _end(f.get("estArrivalAirport")), "left": f["firstSeen"], "arrived": f.get("lastSeen")})
        return sorted(out, key=lambda f: -f["left"])[:10]


def _end(icao):
    if not icao:
        return None
    rec = airports.lookup(icao)
    return {"icao": icao, "iata": (rec or {}).get("iata") or None, "name": (rec or {}).get("name"), "city": (rec or {}).get("city")}
