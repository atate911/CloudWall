import json
import math
import time
import unittest
from pathlib import Path

from cloudwall.core import config, geo
from cloudwall.gather import demo, feeds
from cloudwall.gather.enrich import Enricher
from cloudwall.memory.store import Store
from cloudwall.picture.tracker import Tracker

import support
from support import AUS, PDX, PUB, RX, SFO, StubEnricher, plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # the guard that keeps tests off the network


class GeoTest(unittest.TestCase):
    def test_distance_and_bearing(self):
        self.assertAlmostEqual(geo.haversine_nm(*PDX, *SFO), 478, delta=3)
        self.assertAlmostEqual(geo.bearing_deg(45, -122, 46, -122), 0, delta=0.1)
        self.assertAlmostEqual(geo.bearing_deg(45, -122, 45, -121), 90, delta=1)
        self.assertEqual(geo.compass(281), "W")
        self.assertEqual(geo.compass(350), "N")

    def test_elevation(self):
        self.assertAlmostEqual(geo.elevation_deg(1, geo.FT_PER_NM), 45, delta=0.01)

    def test_cpa(self):
        # 10 nm due east of home, flying west at 120 kt: overhead in 5 minutes
        lon = -122 + 10 / (60 * 0.7071)
        secs, dist = geo.cpa(45, -122, 45, lon, 270, 120)
        self.assertAlmostEqual(secs, 300, delta=3)
        self.assertLess(dist, 0.05)
        self.assertEqual(geo.cpa(45, -122, 45, lon, 90, 120)[0], 0)   # flying away

    def test_route_plausibility(self):
        self.assertTrue(geo.route_plausible(*SFO, *PDX, 44.0, -122.8))
        self.assertFalse(geo.route_plausible(*SFO, *AUS, *PDX))


class SourceTest(unittest.TestCase):
    def test_normalise_real_feed(self):
        data = json.loads((Path(__file__).parent / "fixtures/adsblol_point.json").read_text())
        ac = [feeds.normalise(a) for a in data["ac"]]
        by = {a["callsign"]: a for a in ac}
        self.assertEqual(by["UAL1953"]["type"], "B738")
        self.assertEqual(by["UAL1953"]["alt"], 3625)
        self.assertTrue(by["ASA714"]["on_ground"])
        self.assertEqual(by["ASA714"]["alt"], 0)


class FeedsTest(unittest.TestCase):
    def test_failover_is_sticky(self):
        calls = []

        def fake(url, timeout=0):
            calls.append(url)
            if "bad" in url:
                raise OSError("handshake timed out")
            return {"ac": [{"hex": "abc123", "lat": 45.0, "lon": -122.0, "flight": "ASA1 "}]}

        real, feeds.ask = feeds.ask, support.answering(fake)
        try:
            f = feeds.Feeds(["https://bad.example/{lat}/{lon}/{radius}", "https://good.example/{lat}/{lon}/{radius}"])
            self.assertEqual(f.fetch(45, -122, 15)[0]["callsign"], "ASA1")
            self.assertEqual(f.name, "good.example")
            f.fetch(45, -122, 15)                       # stays on the working feed
            self.assertEqual([("bad" in c) for c in calls], [True, False, False])
            f2 = feeds.Feeds(["https://bad.example/{lat}", "https://bad.example/b/{lat}"])
            self.assertRaises(OSError, f2.fetch, 45, -122, 15)
        finally:
            feeds.ask = real

    def test_an_answer_that_is_no_feed_fails_over(self):
        # a 404 (get_json gives None) or JSON of some other shape is no answer: the next feed is asked
        for junk in (None, ["maintenance"]):
            def fake(url, timeout=0, junk=junk):
                return junk if "bad" in url else {"ac": [{"hex": "abc123", "lat": 45.0, "lon": -122.0, "flight": "ASA1 "}]}
            real, feeds.ask = feeds.ask, support.answering(fake)
            try:
                f = feeds.Feeds(["https://bad.example/{lat}", "https://good.example/{lat}"], quiet=True)
                self.assertEqual(f.fetch(45, -122, 15)[0]["callsign"], "ASA1")
                self.assertEqual(f.name, "good.example")
                self.assertRaises(ValueError, feeds.Feeds(["https://bad.example/{lat}"], quiet=True).fetch, 45, -122, 15)
            finally:
                feeds.ask = real

    def test_legacy_single_url_config(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as t:
            t.write('[source]\nurl = "http://localhost:8080/data/aircraft.json"\n')
            t.flush()
            urls = config.load(t.name)["source"]["urls"]
        self.assertEqual(urls[0], "http://localhost:8080/data/aircraft.json")
        self.assertEqual(len(urls), 3)


class MergedTest(unittest.TestCase):
    """Your own receiver and a public feed together (feeds.Merged). The receiver answers like
    readsb's aircraft.json (now in seconds); the public feed like the community APIs (now in ms)."""

    def setUp(self):
        self.t = 1_000_000.0
        self.answers = {}          # "rx" / "pub" -> list of records, or an exception
        self.now = {"rx": None, "pub": None}

        def fake(url, timeout=0):
            key = "rx" if url == RX else "pub"
            got = self.answers.get(key, [])
            if isinstance(got, Exception):
                raise got
            made = self.t if self.now[key] is None else self.now[key]
            return {"now": made, "aircraft": got} if key == "rx" else {"now": made * 1000, "ac": got}

        self.real, feeds.ask = feeds.ask, support.answering(fake)
        self.m = feeds.Merged([RX, PUB], clock=lambda: self.t)

    def tearDown(self):
        feeds.ask = self.real
        self.m.pool.shutdown()

    @staticmethod
    def rec(hexid, lat, lon, seen_pos=0.0, **kw):
        return dict({"hex": hexid, "lat": lat, "lon": lon, "seen_pos": seen_pos, "alt_baro": 10000,
                     "gs": 360.0, "track": 90.0}, **kw)

    def fetch(self):
        return {a["hex"]: a for a in self.m.fetch(45.6, -122.7, 15)}

    def test_nobody_watching_only_your_receiver_is_asked(self):
        asked = []
        real = feeds.ask

        def counting(url, headers=None):
            asked.append("rx" if url == RX else "pub")
            return real(url, headers)
        feeds.ask = counting
        self.answers = {"rx": [self.rec("aaa111", 45.6, -122.7)], "pub": [self.rec("bbb222", 46.0, -122.0)]}
        got = {a["hex"] for a in self.m.fetch(45.6, -122.7, 15, public=False)}
        self.assertEqual((got, asked), ({"aaa111"}, ["rx"]))
        self.assertEqual(self.m.name, "receiver.local")

    def test_union_of_both_feeds(self):
        self.answers = {"rx": [self.rec("aaa111", 45.6, -122.7)],
                        "pub": [self.rec("aaa111", 45.6, -122.71, seen_pos=4), self.rec("bbb222", 46.0, -122.0)]}
        got = self.fetch()
        self.assertEqual(set(got), {"aaa111", "bbb222"})          # one only the public feed sees, too
        self.assertAlmostEqual(got["aaa111"]["lon"], -122.7, places=6)    # the receiver's fresh position
        self.assertEqual(self.m.name, "receiver.local + public.example")
        self.assertEqual((got["aaa111"]["heard_by"], got["bbb222"]["heard_by"]), ("receiver", "public"))

    def test_signal_strength_is_your_receivers_alone(self):
        air = {"wd": 250, "ws": 40, "oat": -30, "mach": 0.78, "nic": 8, "nac_p": 10, "version": 2, "type": "adsb_icao"}
        self.answers = {"rx": [self.rec("aaa111", 45.6, -122.7, seen_pos=20, rssi=-14.2, r_dst=31.5, r_dir=12)],
                        "pub": [self.rec("aaa111", 45.6, -122.6, seen_pos=1, rssi=-3.0, **air), self.rec("bbb222", 46.0, -122.0, rssi=-2.0)]}
        got = self.fetch()
        a = got["aaa111"]                                       # the public feed's position, newer, and its air data
        self.assertEqual((a["air"], a["transponder"], a["pos_source"]),
                         ({"wind_dir": 250, "wind_kt": 40, "oat_c": -30, "mach": 0.78}, {"version": 2, "nic": 8, "nac_p": 10}, "adsb"))
        self.assertEqual(a["reception"], {"rssi": -14.2, "dist_nm": 31.5, "dir": 12})    # but how loud is your receiver's
        self.assertIsNone(got["bbb222"]["reception"])           # a network's receivers' signal isn't yours

    def test_lagging_report_is_moved_on_to_now(self):
        # 360 kt due east, reported 5 s ago: 0.5 nm further east now
        self.answers = {"rx": [], "pub": [self.rec("ccc333", 45.0, -122.0, seen_pos=5)]}
        a = self.fetch()["ccc333"]
        moved = geo.haversine_nm(45.0, -122.0, a["lat"], a["lon"])
        self.assertAlmostEqual(moved, 0.5, delta=0.01)
        self.assertGreater(a["lon"], -122.0)

    def test_newer_public_position_beats_a_stale_receiver_one(self):
        # the receiver last heard it 20 s ago; the public feed has it from 2 s ago
        self.answers = {"rx": [self.rec("ddd444", 45.0, -122.0, seen_pos=20)],
                        "pub": [self.rec("ddd444", 45.0, -121.97, seen_pos=2)]}
        a = self.fetch()["ddd444"]
        expected = feeds.project(feeds.normalise(self.rec("ddd444", 45.0, -121.97)), 2)
        self.assertAlmostEqual(a["lon"], expected["lon"], places=6)

    def test_never_goes_backwards(self):
        # update 1: the receiver hears it now
        self.answers = {"rx": [self.rec("eee555", 45.0, -122.0)], "pub": []}
        first = self.fetch()["eee555"]
        # update 2, 5 s later: the receiver has lost it; the public feed is 8 s behind (3 s before update 1)
        self.t += 5
        self.answers = {"rx": [], "pub": [self.rec("eee555", 45.0, -122.0 - 3 * 0.1 / 60 / math.cos(math.radians(45)), seen_pos=8)]}
        second = self.fetch()["eee555"]
        self.assertGreater(second["lon"], first["lon"])           # carried on east, not pulled back west
        self.assertAlmostEqual(geo.haversine_nm(45.0, first["lon"], 45.0, second["lon"]), 0.5, delta=0.01)

    def test_details_filled_from_the_other_feed(self):
        self.answers = {"rx": [self.rec("fff666", 45.0, -122.0)],
                        "pub": [self.rec("fff666", 45.0, -122.0, seen_pos=3, t="B39M", r="N123AS", dbFlags=1)]}
        a = self.fetch()["fff666"]
        self.assertEqual((a["type"], a["reg"]), ("B39M", "N123AS"))
        self.assertTrue(a["military"])
        self.assertEqual(set(a), set(feeds.normalise({"hex": "x"})) | {"heard_by"})   # any feed's record, and who heard it

    def test_receiver_asked_often_the_public_feed_only_every_few_seconds(self):
        asked = []
        real = feeds.ask

        def counting(url, headers=None):
            asked.append("rx" if url == RX else "pub")
            return real(url, headers)
        feeds.ask = counting
        self.m.every, self.m.public_every = 1, 5
        self.answers = {"rx": [self.rec("aaa111", 45.6, -122.7)], "pub": [self.rec("bbb222", 46.0, -122.0)]}
        lon0 = self.fetch()["bbb222"]["lon"]
        for _ in range(4):                                  # four more seconds: the receiver each time
            self.t += 1
            got = self.fetch()
        self.assertEqual((asked.count("rx"), asked.count("pub")), (5, 1))
        self.assertIn("bbb222", got)                        # the public feed's last answer stands in,
        self.assertGreater(got["bbb222"]["lon"], lon0)      # carried on along its track (east, at 360 kt)
        self.t += 1
        self.fetch()
        self.assertEqual(asked.count("pub"), 2)             # and after five seconds it is asked again

    def test_one_feed_down_the_other_carries_on(self):
        self.answers = {"rx": OSError("tunnel down"), "pub": [self.rec("abc123", 45.0, -122.0)]}
        self.assertEqual(set(self.fetch()), {"abc123"})
        self.assertEqual(self.m.name, "public.example")
        self.answers = {"rx": [self.rec("abc123", 45.0, -122.0)], "pub": OSError("rate limited")}
        self.assertEqual(set(self.fetch()), {"abc123"})
        self.answers = {"rx": OSError("down"), "pub": OSError("down")}
        self.assertRaises(OSError, self.m.fetch, 45.6, -122.7, 15)

    def test_old_positions_and_ground_traffic(self):
        self.answers = {"rx": [self.rec("old111", 45.0, -122.0, seen_pos=75),
                               self.rec("gnd222", 45.0, -122.0, seen_pos=5, alt_baro="ground", gs=15.0)],
                        "pub": []}
        got = self.fetch()
        self.assertNotIn("old111", got)                          # older than a minute: left out
        self.assertEqual(got["gnd222"]["lon"], -122.0)            # taxiing: not moved on

    def test_clocks_and_times(self):
        self.assertEqual(feeds.feed_time({"now": 1_000_000_000_000}, 1_000_000_000.5), 1_000_000_000)   # ms
        self.assertEqual(feeds.feed_time({"now": 999_000_000}, 1_000_000_000), 1_000_000_000)  # far off: arrival
        self.assertEqual(feeds.feed_time({}, 5.0), 5.0)
        # a receiver clock a little ahead doesn't make its report count as newer than now
        self.now["rx"] = self.t + 2
        self.answers = {"rx": [self.rec("ahd333", 45.0, -122.0)], "pub": []}
        self.assertAlmostEqual(self.fetch()["ahd333"]["lon"], -122.0, places=6)

    def test_merge_setting(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as t:
            t.write(f'[source]\nurls = ["{RX}", "{PUB}"]\nmerge = true\n')
            t.flush()
            self.assertTrue(config.load(t.name)["source"]["merge"])
        self.assertFalse(config.DEFAULTS["source"]["merge"])
        self.assertRaises(ValueError, config.check, "source", {"merge": "yes"})


class FeedExtrasTest(unittest.TestCase):
    def test_extra_fields(self):
        raw = {"hex": "ac32f2", "flight": "SWA4083 ", "r": "N8851Q", "t": "B38M", "desc": "BOEING 737 MAX 8", "year": "2023",
               "ownOp": "SOUTHWEST AIRLINES CO", "alt_baro": 9000, "gs": 300, "lat": 45.6, "lon": -122.5, "baro_rate": -1200,
               "nav_altitude_mcp": 6016, "nav_modes": ["autopilot", "althold", "lnav"], "dbFlags": 8}
        a = feeds.normalise(raw)
        self.assertEqual((a["desc"], a["year"], a["target_alt"], a["modes"]), ("Boeing 737 MAX 8", 2023, 6016, ["autopilot", "althold", "lnav"]))
        self.assertTrue(a["private_owner"])                       # LADD flag
        self.assertEqual(feeds.tidy_type("CESSNA 172S SKYHAWK SP"), "Cessna 172S Skyhawk SP")
        self.assertEqual(feeds.tidy_type("Airbus A321neo"), "Airbus A321neo")

    def test_owner_hidden_for_privacy_aircraft(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        a = plane("a1", "N123AB", 1.0, typ="C172", desc="Cessna 172", owner_op="JOHN SMITH", private_owner=True, year=1978)
        t.update([a], "test")
        h = t.snapshot()["hero"]
        self.assertIsNone(h.get("owner"))
        self.assertEqual(h["type_name"], "Cessna 172")
        self.assertGreater(h["age"], 40)

    def test_registry_model_kept_beside_feed_description(self):
        # the feed names the type code; the registry's model tells an RV-7A from an RV-7
        class Registry(StubEnricher):
            def aircraft(self, hexid):
                return {"type_name": "Vans RV-7A", "owner": None, "photo": None, "reg": "N7RV"}
        t = Tracker(config.load(), Store(":memory:"), Registry())
        t.update([plane("a2", "N7RV", 1.0, typ="RV7", desc="Van's RV-7", category="A1")], "test")
        h = t.snapshot()["hero"]
        self.assertEqual((h["type_name"], h["model"]), ("Van's RV-7", "Vans RV-7A"))
        # the logbook keeps it, and lists today's types for the fleet lineup
        L = t.store.logbook(time.strftime("%Y-%m-%d"))
        self.assertEqual([(x["type"], x["model"], x["n"]) for x in L["types_today"]], [("RV7", "Vans RV-7A", 1)])
        self.assertEqual(L["types"][0]["model"], "Vans RV-7A")


class MilitaryTest(unittest.TestCase):
    def test_positionless_nearby_only(self):
        feed = {"ac": [
            {"hex": "ae0001", "t": "F15", "alt_baro": 15000, "rr_lat": 45.6, "rr_lon": -122.6, "seen": 2, "dbFlags": 1},
            {"hex": "ae0002", "t": "F15", "alt_baro": 15000, "rr_lat": 47.6, "rr_lon": -122.3, "seen": 2, "dbFlags": 1},   # Seattle
            {"hex": "ae0003", "t": "C17", "alt_baro": 30000, "lat": 45.6, "lon": -122.6, "seen": 1, "dbFlags": 1}]}      # has a position
        real = feeds.get_json
        feeds.get_json = lambda url, timeout: feed
        try:
            heard = feeds.military_unplaced()                          # one request, whatever the places
            out = feeds.heard_near(heard, {"lat": 45.59, "lon": -122.47}, 40)
            self.assertEqual([a["hex"] for a in feeds.heard_near(heard, {"lat": 47.6, "lon": -122.3}, 40)], ["ae0002"])
        finally:
            feeds.get_json = real
        self.assertEqual([(a["hex"], a["alt"], a["military"]) for a in out], [("ae0001", 15000, True)])


AIRPLANES = "https://api.airplanes.live/v2/point/{lat}/{lon}/{radius}"
ADSBFI = "https://opendata.adsb.fi/api/v3/lat/{lat}/lon/{lon}/dist/{radius}"
ADSBLOL = "https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}"


def refused(code, headers=None):
    import email.message
    import urllib.error
    h = email.message.Message()
    for k, v in (headers or {}).items():
        h[k] = v
    return urllib.error.HTTPError("https://x", code, "refused", h, None)


class CatalogueTest(unittest.TestCase):
    """The networks a receiver can share with (reference/aggregators.py)."""

    def test_every_network_the_station_names_is_in_it_and_the_readable_ones_say_how(self):
        from cloudwall.reference import aggregators as ag
        from cloudwall.sense import station
        self.assertIs(station.SHARED, ag.SHARED)
        self.assertEqual(ag.SHARED["feed.adsb.fi"], "adsb.fi")
        for a in ag.CATALOGUE:
            if a.access in ag.READABLE:
                self.assertTrue(all(f"{{{k}}}" in a.url for k in ("lat", "lon", "radius")), a.id)
                self.assertTrue(a.url.startswith("https://"), a.id)
            if a.key_setting:
                self.assertIn(a.key_setting, config.DEFAULTS["source"], a.id)
            self.assertTrue(a.about or a.access == ag.NONE, a.id)

    def test_a_station_fetches_only_the_networks_own_read_addresses(self):
        from cloudwall.reference import aggregators as ag
        ok = feeds.formatted(AIRPLANES, 45.59, -122.47, 15)
        self.assertTrue(ag.asked_by_station(ok))
        self.assertTrue(ag.asked_by_station("https://api.adsb.lol/0/me"))
        for bad in ("http://api.airplanes.live/v2/point/1/2/3", "https://192.168.1.1/admin", "https://evil.example/x",
                    "https://user@api.airplanes.live/v2/point/1/2/3", "https://api.airplanes.live:8443/v2/point/1/2/3",
                    "https://api.adsb.lol/0/other", "file:///etc/passwd", None):
            self.assertFalse(ag.asked_by_station(bad), bad)


class AllowanceTest(unittest.TestCase):
    def test_adsb_lol_headers_and_the_gap_that_makes_them_last(self):
        a = feeds.allowance({"X-RateLimit-Limit": "500, 500;w=86400", "x-ratelimit-remaining": "319", "x-ratelimit-reset": "38859"})
        self.assertEqual(a, {"limit": 500, "remaining": 319, "reset_s": 38859})
        self.assertAlmostEqual(feeds.gap_for(a), 38859 / (319 - 25), places=3)
        self.assertEqual(feeds.gap_for(dict(a, remaining=20)), 38859)       # the last 5% kept: rest until it renews
        self.assertIsNone(feeds.allowance({"content-type": "application/json"}))
        self.assertEqual(feeds.gap_for(None), 0)


class PacedFeedsTest(unittest.TestCase):
    """Feeds that refuse, count requests, or are read through your receiver's station."""

    def setUp(self):
        self.t = 1_000_000.0
        self.asked = []
        self.replies = {}           # host part -> a function giving (doc, allowance) or raising

        def fake(url, headers=None):
            self.asked.append((url, headers))
            for k, reply in self.replies.items():
                if k in url:
                    return reply()
            raise OSError("no such feed")
        self.real, feeds.ask = feeds.ask, fake
        self.addCleanup(setattr, feeds, "ask", self.real)

    def doc(self, *hexes):
        return {"now": self.t * 1000, "ac": [{"hex": h, "lat": 45.6, "lon": -122.5, "seen_pos": 1} for h in hexes]}

    def fetch(self, f):
        return sorted(a["hex"] for a, _ in f.fetch_timed(45.59, -122.47, 15, clock=lambda: self.t))

    def test_a_counted_allowance_spaces_its_feed_out_and_the_next_stands_in(self):
        allow = {"limit": 500, "remaining": 319, "reset_s": 38859}
        self.replies = {"adsb.lol": lambda: (self.doc("aaa111"), allow), "adsb.fi": lambda: (self.doc("bbb222"), None)}
        f = feeds.Feeds([ADSBLOL, ADSBFI], quiet=True)
        self.assertEqual(self.fetch(f), ["aaa111"])
        self.t += 5
        self.assertEqual(self.fetch(f), ["bbb222"])                     # adsb.lol resting: adsb.fi stands in
        st = f.state[ADSBLOL]
        self.assertIn("so its 500 requests a day last", st["why"])
        self.assertEqual(sum("adsb.lol" in u for u, _ in self.asked), 1)
        self.t += feeds.MAIN_RETRY_S + 140                              # past its gap and the retry: back to the main feed
        self.assertEqual(self.fetch(f), ["aaa111"])

    def test_a_feeders_only_network_that_refuses_is_left_alone(self):
        def no():
            raise refused(403)
        self.replies = {"airplanes.live": no, "adsb.fi": lambda: (self.doc("bbb222"), None)}
        f = feeds.Feeds([AIRPLANES, ADSBFI], quiet=True)
        self.assertEqual(self.fetch(f), ["bbb222"])
        self.assertEqual(f.state[AIRPLANES]["why"], "it answers only the addresses that feed it")
        for _ in range(2):
            self.t += feeds.MAIN_RETRY_S
            self.fetch(f)
        self.assertEqual(sum("airplanes" in u for u, _ in self.asked), 1)     # refusals count against a limit: not asked again yet
        self.t += feeds.REFUSED_REST_S - 2 * feeds.MAIN_RETRY_S
        self.fetch(f)
        self.assertEqual(sum("airplanes" in u for u, _ in self.asked), 2)

    def test_too_many_requests_waits_as_long_as_it_says(self):
        def no():
            raise refused(429, {"Retry-After": "120"})
        self.replies = {"adsb.fi": no, "adsb.lol": lambda: (self.doc("aaa111"), None)}
        f = feeds.Feeds([ADSBFI, ADSBLOL], quiet=True)
        self.fetch(f)
        self.assertEqual(f.state[ADSBFI]["rest_until"], self.t + 120)

    def test_one_feed_spacing_itself_out_holds_its_last_answer(self):
        self.replies = {"airplanes.live": lambda: (self.doc("ccc333"), None)}
        f = feeds.Feeds([AIRPLANES], quiet=True, pace_s=5)
        self.assertEqual(self.fetch(f), ["ccc333"])
        self.t += 5                                                     # its 10 s gap isn't up: the last answer stands
        self.assertEqual(self.fetch(f), ["ccc333"])
        self.assertEqual(len(self.asked), 1)

    def test_a_key_goes_with_its_own_network_only(self):
        self.replies = {"adsb.lol": lambda: (self.doc("aaa111"), None)}
        f = feeds.Feeds([ADSBLOL], quiet=True, keys={"api.adsb.lol": {"x-api-key": "k"}})
        self.fetch(f)
        self.assertEqual(self.asked[0][1], {"x-api-key": "k"})

    def test_read_through_the_station_when_it_has_an_answer(self):
        relay = feeds.Relay("auto", clock=lambda: self.t)
        self.assertTrue(relay.through("api.airplanes.live"))
        self.assertFalse(relay.through("opendata.adsb.fi"))
        self.assertTrue(feeds.Relay("all").through("opendata.adsb.fi"))
        self.assertFalse(feeds.Relay("all").through("127.0.0.1"))
        self.assertFalse(feeds.Relay("off").through("api.airplanes.live"))

        def no():
            raise refused(403)
        self.replies = {"airplanes.live": no, "adsb.fi": lambda: (self.doc("bbb222"), None)}
        f = feeds.Feeds([AIRPLANES, ADSBFI], quiet=True, relay=relay)
        self.assertEqual(self.fetch(f), ["bbb222"])                     # no answer from the station yet: asked here, refused
        url = feeds.formatted(AIRPLANES, 45.59, -122.47, 15)
        self.assertEqual(relay.wanted_now(), [url])
        relay.put("st-00000001", {url: {"at": self.t, "status": 200, "allowance": None, "doc": self.doc("ccc333")},
                                  "https://unwanted.example/": {"at": self.t, "status": 200, "doc": {}}})
        self.assertEqual(list(relay.answers), [url])
        self.t += feeds.MAIN_RETRY_S                                    # the main feed tried again: the station's answer
        self.relay_answer_time = self.t
        relay.answers[url] = (self.t, 200, None, self.doc("ccc333"))
        self.assertEqual(self.fetch(f), ["ccc333"])
        self.assertEqual((f.vitals.via, f.current), ("station", 0))
        self.t += feeds.RELAY_FRESH_S + 1                               # the station stopped sending: no answer, and resting here
        self.assertEqual(self.fetch(f), ["bbb222"])
        relay.answers[url] = (self.t, 403, None, None)                  # refused at home too: said so
        self.t += feeds.MAIN_RETRY_S
        relay.answers[url] = (self.t, 403, None, None)
        self.fetch(f)
        self.assertIn("doesn't know your home address", f.state[AIRPLANES]["error"])


class FeedCheckTest(unittest.TestCase):
    """The feed check (gather/feedcheck.py): measured beside your receiver, then judged."""

    def test_measured_beside_the_receiver(self):
        from cloudwall.gather import feedcheck
        t = [1_000_000.0]
        here = {"now": t[0], "aircraft": [{"hex": "aaa111", "lat": 45.60, "lon": -122.50, "seen_pos": 0.5, "gs": 360, "track": 90}]}
        asked = []

        def asker(url, headers=None):
            asked.append(url)
            if "airplanes" in url:
                return 403, {}, None, 0.2
            if "/0/me" in url:
                return 200, {}, {"clients": {"beast": [{"x": 1}], "mlat": []}}, 0.1
            if "adsb.fi" in url:
                return 200, {}, {"now": t[0] * 1000, "ac": [
                    {"hex": "aaa111", "lat": 45.60, "lon": -122.5036, "seen_pos": 2.0, "gs": 360, "track": 90},
                    {"hex": "bbb222", "lat": 45.62, "lon": -122.45, "seen_pos": 3.0},
                    {"hex": "far999", "lat": 47.6, "lon": -122.3, "seen_pos": 1.0}]}, 0.3
            return "timed out", {}, None, 8
        job = {"id": "fc-1", "lat": 45.59, "lon": -122.47, "radius": 15, "rounds": 3, "gap": 10,
               "feeds": [{"id": "adsb.fi", "url": ADSBFI}, {"id": "airplanes.live", "url": AIRPLANES},
                         {"id": "nowhere", "url": "https://nowhere.example/{lat}/{lon}/{radius}"}],
               "me": [{"id": "adsb.lol", "url": "https://api.adsb.lol/0/me"}]}
        from cloudwall.reference import aggregators
        got = feedcheck.run(job, local=lambda: here, asker=asker, sleep=lambda s: None, clock=lambda: t[0],
                            allowed=aggregators.asked_by_station)
        fi, al = got["feeds"]["adsb.fi"], got["feeds"]["airplanes.live"]
        self.assertNotIn("nowhere", got["feeds"])                       # not a network's own address: never asked
        self.assertEqual((fi["answered"], fi["aircraft"], fi["adds"]), (3, 2, 1))
        self.assertEqual(fi["age_s"], 2.5)
        self.assertLess(fi["apart_m"], 30)                              # carried along its track to the receiver's moment
        self.assertEqual((al["asked"], al["refused"]), (2, {"403": 2}))   # stopped after its second refusal
        self.assertEqual(got["receiver"]["aircraft"], 1)
        self.assertEqual(got["me"], {"adsb.lol": {"beast": 1, "mlat": 0}})

    def test_judged_into_an_order(self):
        from cloudwall.gather import feedcheck

        def m(answered=6, aircraft=30, adds=3, age=2.0, apart=50, refused=None, allowance=None):
            return {"asked": 6, "answered": answered, "refused": refused or {}, "error": None if answered else "HTTP 403",
                    "reply_s": 0.3, "aircraft": aircraft, "adds": adds, "age_s": age, "apart_m": apart, "allowance": allowance}
        home = {"feeds": {"adsb.fi": m(adds=3), "airplanes.live": m(adds=5), "adsb.lol": m(adds=6, allowance={"limit": 500, "remaining": 400, "reset_s": 80000}),
                          "flyitalyadsb": m(answered=0, refused={"401": 2})},
                "around": 40, "receiver": {"aircraft": 25}, "me": {"adsb.lol": {"beast": 1, "mlat": 1}}}
        here = {"feeds": {"adsb.fi": m(adds=2), "airplanes.live": m(answered=0, refused={"403": 2}), "adsb.lol": m(adds=5),
                          "flyitalyadsb": m(answered=0, refused={"401": 2})}}
        j = feedcheck.judge(home, here, fed={"adsb.fi": True, "airplanes.live": True}, station=True, listed=[ADSBFI, ADSBLOL])
        rows = {r["id"]: r for r in j["rows"]}
        self.assertEqual(rows["airplanes.live"]["how"], "station")
        self.assertEqual(rows["adsb.fi"]["how"], "here")
        self.assertEqual(rows["adsb.lol"]["verdict"], "standby")        # 500 a day: one every few minutes, so never the main feed
        self.assertEqual(rows["flyitalyadsb"]["verdict"], "no")
        self.assertIn("needs a key", rows["flyitalyadsb"]["say"])
        self.assertEqual(j["order"], [AIRPLANES, ADSBFI, ADSBLOL])
        self.assertEqual(j["via_station"], "auto")
        self.assertTrue(j["said"].startswith("Use airplanes.live (through your station) as the main feed"))
        none = feedcheck.judge(None, {"feeds": {"adsb.fi": m(answered=0)}}, station=False)
        self.assertEqual(none["order"], [])


class DemoTest(unittest.TestCase):
    def test_demo_runs_end_to_end(self):
        sim = demo.Demo()
        store = Store(":memory:")
        t = Tracker(config.load(), store, Enricher(store, demo=sim))
        home = config.DEFAULTS["home"]
        t.update(sim.fetch(home["lat"], home["lon"], 15), "demo")
        s = t.snapshot()
        self.assertGreaterEqual(len(s["aircraft"]), 3)
        json.dumps(s)


if __name__ == "__main__":
    unittest.main()
