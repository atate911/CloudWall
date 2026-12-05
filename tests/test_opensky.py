"""The OpenSky Network's API (gather/opensky.py), answered here as OpenSky answers: its token, its
credits, where a flight took off and an airframe's recent flights; and their place on the board."""
import io
import unittest
import urllib.error

from cloudwall.core import config
from cloudwall.gather import enrich, opensky
from cloudwall.memory.store import Store
from cloudwall.picture.details import Details
from cloudwall.reference import airports, placing

import support
from support import plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule
NOW = 1_780_000_000.0


def http_error(code, headers=None):
    return urllib.error.HTTPError("https://opensky-network.org/api", code, "no", headers or {}, io.BytesIO(b""))


class Fake:
    """OpenSky's two servers: the token endpoint and the API, each answering from a list."""

    def __init__(self):
        self.tokens, self.asked, self.answers = 0, [], []
        self.refuse_token = False

    def post(self, url, fields, timeout=0, headers=None):
        assert url == opensky.TOKEN_URL and fields["grant_type"] == "client_credentials"
        if self.refuse_token:
            raise http_error(401)
        self.tokens += 1
        return {"access_token": f"token{self.tokens}", "expires_in": 1800}

    def get(self, url, timeout=0, headers=None):
        self.asked.append((url, headers["Authorization"]))
        got = self.answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got, {"x-rate-limit-remaining": "3990"}


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.real = opensky.post_form, opensky.get_json_headers
        opensky.post_form, opensky.get_json_headers = self.fake.post, self.fake.get
        self.t = NOW
        cfg = config.load(None)
        cfg["opensky"] = dict(cfg["opensky"], client_id="me-api-client", client_secret="s3cret", daily_limit=3)
        self.o = opensky.OpenSky(cfg, clock=lambda: self.t)

    def tearDown(self):
        opensky.post_form, opensky.get_json_headers = self.real

    def track(self, lat, lon, alt_m, on_ground=False, start=None, callsign="ASA512  "):
        start = start or self.t - 3600
        return {"icao24": "a1b2c3", "callsign": callsign, "startTime": start, "endTime": self.t,
                "path": [[start, lat, lon, alt_m, 280.0, on_ground], [start + 60, lat + 0.05, lon, 900, 280.0, False]]}

    def test_takeoff_from_the_start_of_the_track(self):
        sfo = airports.lookup("KSFO")
        self.fake.answers = [self.track(sfo["lat"] + 0.01, sfo["lon"], 150)]
        off = self.o.takeoff("A1B2C3", "ASA512")
        self.assertEqual((off["icao"], off["iata"], off["at"]), ("KSFO", "SFO", int(NOW - 3600)))
        url, auth = self.fake.asked[0]
        self.assertEqual((url, auth), (f"{opensky.BASE}/tracks/all?icao24=a1b2c3&time=0", "Bearer token1"))
        self.assertEqual(self.o.status()["remaining"], 3990)

    def test_a_track_that_starts_in_the_air_says_nothing(self):
        sfo = airports.lookup("KSFO")
        self.fake.answers = [self.track(sfo["lat"], sfo["lon"], 9000),            # high over it: heard only on its way
                             self.track(10.0, -150.0, 50),                         # far from any airport
                             self.track(sfo["lat"], sfo["lon"], 0, True, start=NOW - 86400),      # yesterday's
                             self.track(sfo["lat"], sfo["lon"], 0, True, callsign="ASA77")]       # its flight before
        self.assertEqual([self.o.takeoff("a1b2c3", "ASA512") for _ in range(3)], [None] * 3)
        self.o.daily_limit = 0
        self.assertIsNone(self.o.takeoff("a1b2c3", "ASA512"))

    def test_flights_of_the_last_two_days(self):
        self.fake.answers = [[{"icao24": "a1b2c3", "firstSeen": NOW - 90000, "lastSeen": NOW - 80000, "estDepartureAirport": "KPDX",
                               "estArrivalAirport": None, "callsign": "ASA9    "},
                              {"icao24": "a1b2c3", "firstSeen": NOW - 50000, "lastSeen": NOW - 40000, "estDepartureAirport": "KSEA",
                               "estArrivalAirport": "KPDX", "callsign": "ASA12   "}]]
        got = self.o.flights("a1b2c3")
        self.assertEqual([(f["callsign"], f["from"]["iata"], f["to"] and f["to"]["iata"]) for f in got],
                         [("ASA12", "SEA", "PDX"), ("ASA9", "PDX", None)])
        self.assertIn(f"begin={int(NOW) - 172800}&end={int(NOW)}", self.fake.asked[0][0])

    def test_token_kept_renewed_and_refused(self):
        self.fake.answers = [None, None]
        self.o.takeoff("a1", None)
        self.o.takeoff("a2", None)
        self.assertEqual(self.fake.tokens, 1)                                 # one token for both
        self.t += 1800
        self.fake.answers = [http_error(401), None]                           # lapsed: a new one, and asked again
        self.assertIsNone(self.o.takeoff("a3", None))
        self.assertEqual((self.fake.tokens, self.fake.asked[-1][1]), (3, "Bearer token3"))
        self.assertFalse(self.o.available())                                  # three a day, as set
        self.o.daily_limit = 0
        self.o.token, self.fake.refuse_token = None, True
        with self.assertRaises(opensky.Refused):
            self.o.takeoff("a4", None)
        self.assertEqual((self.o.available(), self.o.status()["problem"]), (False, "it refuses the API client's ID and secret"))

    def test_out_of_credits_waits_as_told(self):
        self.fake.answers = [http_error(429, {"X-Rate-Limit-Retry-After-Seconds": "7200"})]
        self.assertIsNone(self.o.takeoff("a1", None))
        self.assertEqual((self.o.available(), self.o.status()["remaining"]), (False, 0))
        self.t += 7201
        self.o.daily_limit = 0
        self.assertTrue(self.o.available())

    def test_a_refusal_is_a_problem_for_the_owner(self):
        from types import SimpleNamespace
        from cloudwall.app.watch import Watch
        self.o.problem = "it refuses the API client's ID and secret"
        [found] = list(Watch.routes(SimpleNamespace(opensky=self.o, provider=None)))
        self.assertEqual((found.code, found.summary), ("routes.opensky-refused", "OpenSky: it refuses the API client's ID and secret"))

    def test_off_without_a_client(self):
        self.assertFalse(opensky.OpenSky(config.load(None)).enabled)


class Lookups:
    """OpenSky as the Enricher sees it."""
    enabled = True

    def __init__(self, off):
        self.off, self.asked = off, []

    def available(self):
        return True

    def takeoff(self, hexid, callsign):
        self.asked.append(hexid)
        return self.off


class OnTheBoardTest(unittest.TestCase):
    def test_a_free_route_from_somewhere_else_is_doubted(self):
        cfg = placing.places(config.load())[0]
        os_ = Lookups({"code": "SEA", "icao": "KSEA", "iata": "SEA", "name": "Seattle-Tacoma", "city": "Seattle",
                       "lat": 47.449, "lon": -122.309, "at": NOW})
        e = enrich.Enricher(Store(":memory:"), opensky=os_)
        e.opensky_q.put = lambda k: (e.store.cache_put(k[0], k[1], e._fetch(*k)), e.pending.discard(k))     # at once, not on its thread
        e.route = lambda cs: {"flight": "AS512", "airline": "Alaska", "airline_iata": "AS",
                              "origin": airports.describe("KSFO"), "dest": airports.describe("KPDX")}
        d = Details(cfg, e)
        a = plane("a1", "ASA512", -20.0, alt=12000, home=cfg["home"])
        d.fill(a, wanted=False)
        self.assertNotIn("takeoff", a)                                        # not one that matters: not asked
        self.assertEqual(os_.asked, [])
        d.fill(a, wanted=True)
        d.fill(a, wanted=True)
        self.assertEqual((a["takeoff"]["iata"], a["route"]["plausible"], os_.asked), ("SEA", False, ["a1"]))
        os_.off = dict(os_.off, code="SFO", icao="KSFO", iata="SFO")
        b = plane("b1", "ASA600", -20.0, alt=12000, home=cfg["home"])
        d.fill(b, wanted=True)
        d.fill(b, wanted=True)
        self.assertEqual((b["takeoff"]["iata"], b["route"]["plausible"]), ("SFO", True))


if __name__ == "__main__":
    unittest.main()
