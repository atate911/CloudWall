import json
import math
import time
import unittest
from unittest import mock
from pathlib import Path

from cloudwall.core import config, geo
from cloudwall.gather import demo, feeds
from cloudwall.gather.enrich import Enricher
from cloudwall.memory.store import Store
from cloudwall.picture.tracker import Tracker

import support
from support import AUS, PDX, PUB, RX, SFO, StubEnricher, plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # keeps tests off the network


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
        # 10 nm east, flying west at 120 kt: overhead in 300 s
        lon = -122 + 10 / (60 * 0.7071)
        secs, dist = geo.cpa(45, -122, 45, lon, 270, 120)
        self.assertAlmostEqual(secs, 300, delta=3)
        self.assertLess(dist, 0.05)
        self.assertEqual(geo.cpa(45, -122, 45, lon, 90, 120)[0], 0)

    def test_route_plausibility(self):
        self.assertTrue(geo.route_plausible(*SFO, *PDX, 44.0, -122.8))
        self.assertFalse(geo.route_plausible(*SFO, *AUS, *PDX))


class DateLineTest(unittest.TestCase):
    """179.99°E and 179.99°W on the equator are 1.2 nm apart, not the world's width."""
    E, W = 179.99, -179.99

    def test_the_flat_maths(self):
        self.assertAlmostEqual(geo.local_xy(0, self.E, 0, self.W)[0], 1.2, places=3)
        self.assertAlmostEqual(geo.local_xy(0, self.W, 0, self.E)[0], -1.2, places=3)
        self.assertAlmostEqual(geo.haversine_nm(0, self.E, 0, self.W), 1.2, places=2)
        secs, dist = geo.cpa(0, self.E, 0, self.W, 270, 450)          # heading for the observer
        self.assertAlmostEqual(secs, 9.6, delta=1)
        self.assertLess(dist, 0.01)
        self.assertEqual(geo.cpa(0, self.E, 0, self.W, 90, 450), (0, geo.local_xy(0, self.E, 0, self.W)[0]))

    def test_a_runway_and_a_restriction_across_it(self):
        from cloudwall.gather import tfr
        from cloudwall.picture import atc, situation
        airport = {"elevation_ft": 0, "runways": [{"name": "09/27", "ends": [[0, 179.95], [0, self.E]]}]}
        a = {"lat": 0, "lon": -179.96, "track": 270, "alt": 954, "rwy": "27"}     # 3 nm out on final for 27, east of 180°
        name, togo = situation._to_runway(a, situation.landing_ways(airport, None))
        self.assertEqual(name, "27")
        self.assertAlmostEqual(togo, 3.0, delta=0.05)
        self.assertAlmostEqual(atc._final(a, airport)[1], 3.0, delta=0.05)
        ring = [[-179.98, -0.05], [-179.9, -0.05], [-179.9, 0.05], [-179.98, 0.05]]
        self.assertAlmostEqual(tfr._dist_to_ring({"lat": 0, "lon": self.E}, ring), 1.8, delta=0.01)

class SourceTest(unittest.TestCase):
    def test_normalise_real_feed(self):
        data = json.loads((Path(__file__).parent / "fixtures/adsblol_point.json").read_text())
        ac = [feeds.normalise(a) for a in data["ac"]]
        by = {a["callsign"]: a for a in ac}
        self.assertEqual(by["UAL1953"]["type"], "B738")
        self.assertEqual(by["UAL1953"]["alt"], 3625)
        self.assertTrue(by["ASA714"]["on_ground"])
        self.assertEqual(by["ASA714"]["alt"], 0)

    def test_an_address_that_isnt_icao_keeps_its_mark(self):
        self.assertEqual(feeds.normalise({"hex": "~ABC123"})["hex"], "~abc123")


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
            f.fetch(45, -122, 15)
            self.assertEqual([("bad" in c) for c in calls], [True, False, False])
            f2 = feeds.Feeds(["https://bad.example/{lat}", "https://bad.example/b/{lat}"])
            self.assertRaises(OSError, f2.fetch, 45, -122, 15)
        finally:
            feeds.ask = real

    def test_an_answer_that_is_no_feed_fails_over(self):
        # None: a 404; a list: JSON of another shape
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
    """The receiver answers like readsb's aircraft.json (now in s); the public feed like the community
    APIs (now in ms)."""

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
        got = {a["hex"] for a in self.m.fetch(45.6, -122.7, 15, own_only=True)}
        self.assertEqual((got, asked), ({"aaa111"}, ["rx"]))
        self.assertEqual(self.m.name, "receiver.local")

    def test_union_of_both_feeds(self):
        self.answers = {"rx": [self.rec("aaa111", 45.6, -122.7)],
                        "pub": [self.rec("aaa111", 45.6, -122.71, seen_pos=4), self.rec("bbb222", 46.0, -122.0)]}
        got = self.fetch()
        self.assertEqual(set(got), {"aaa111", "bbb222"})
        self.assertAlmostEqual(got["aaa111"]["lon"], -122.7, places=6)
        self.assertEqual(self.m.name, "receiver.local + public.example")
        self.assertEqual((got["aaa111"]["heard_by"], got["bbb222"]["heard_by"]), ("receiver", "public"))

    def test_lagging_report_is_moved_on_to_now(self):
        # 360 kt east, 5 s old: 0.5 nm on by now
        self.answers = {"rx": [], "pub": [self.rec("ccc333", 45.0, -122.0, seen_pos=5)]}
        a = self.fetch()["ccc333"]
        moved = geo.haversine_nm(45.0, -122.0, a["lat"], a["lon"])
        self.assertAlmostEqual(moved, 0.5, delta=0.01)
        self.assertGreater(a["lon"], -122.0)
        self.assertEqual(a["measured"], (45.0, -122.0))

    def test_newer_public_position_beats_a_stale_receiver_one(self):
        self.answers = {"rx": [self.rec("ddd444", 45.0, -122.0, seen_pos=20)],
                        "pub": [self.rec("ddd444", 45.0, -121.97, seen_pos=2)]}
        a = self.fetch()["ddd444"]
        expected = feeds.project(feeds.normalise(self.rec("ddd444", 45.0, -121.97)), 2)
        self.assertAlmostEqual(a["lon"], expected["lon"], places=6)

    def test_never_goes_backwards(self):
        self.answers = {"rx": [self.rec("eee555", 45.0, -122.0)], "pub": []}
        first = self.fetch()["eee555"]
        # 5 s on: the receiver lost it; the public report is 8 s old (3 s before the first)
        self.t += 5
        self.answers = {"rx": [], "pub": [self.rec("eee555", 45.0, -122.0 - 3 * 0.1 / 60 / math.cos(math.radians(45)), seen_pos=8)]}
        second = self.fetch()["eee555"]
        self.assertGreater(second["lon"], first["lon"])
        self.assertAlmostEqual(geo.haversine_nm(45.0, first["lon"], 45.0, second["lon"]), 0.5, delta=0.01)

    def test_details_filled_from_the_other_feed(self):
        self.answers = {"rx": [self.rec("fff666", 45.0, -122.0)],
                        "pub": [self.rec("fff666", 45.0, -122.0, seen_pos=3, t="B39M", r="N123AS", dbFlags=1)]}
        a = self.fetch()["fff666"]
        self.assertEqual((a["type"], a["reg"]), ("B39M", "N123AS"))
        self.assertTrue(a["military"])
        self.assertEqual(set(a), set(feeds.normalise({"hex": "x"})) | {"heard_by", "measured"})

    def test_an_address_that_isnt_icao_is_another_aircraft(self):
        self.answers = {"rx": [self.rec("abc123", 45.0, -122.0, t="B738")],
                        "pub": [self.rec("~abc123", 45.5, -122.5, seen_pos=1)]}
        got = self.fetch()
        self.assertEqual(set(got), {"abc123", "~abc123"})
        self.assertEqual((got["abc123"]["type"], got["~abc123"]["type"]), ("B738", None))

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
        for _ in range(4):
            self.t += 1
            got = self.fetch()
        self.assertEqual((asked.count("rx"), asked.count("pub")), (5, 1))
        self.assertIn("bbb222", got)
        self.assertGreater(got["bbb222"]["lon"], lon0)
        self.t += 1
        self.fetch()
        self.assertEqual(asked.count("pub"), 2)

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
        self.assertNotIn("old111", got)                          # over a minute old
        self.assertEqual(got["gnd222"]["lon"], -122.0)

    def test_clocks_and_times(self):
        self.assertEqual(feeds.feed_time({"now": 1_000_000_000_000}, 1_000_000_000.5), 1_000_000_000)   # ms
        self.assertEqual(feeds.feed_time({"now": 999_000_000}, 1_000_000_000), 1_000_000_000)  # far off: arrival time used
        self.assertEqual(feeds.feed_time({}, 5.0), 5.0)
        # a receiver clock 2 s ahead: not newer than now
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


def east(nm, north=0.0, **kw):
    """A feed's record nm east and north of home, heading west at 480 kt."""
    home = config.DEFAULTS["home"]
    return dict({"hex": "abc123", "flight": "ASA1", "lat": home["lat"] + north / 60, "alt_baro": 3000, "gs": 480, "track": 270,
                 "lon": home["lon"] + nm / (60 * math.cos(math.radians(home["lat"])))}, **kw)


class BoardFromFeedTest(unittest.TestCase):
    """The tracker fed by a feed: its clock (and the tracker's) at self.t."""

    def setUp(self):
        self.t = time.time()
        self.rows = {"rx": [], "pub": []}

        def fake(url, timeout=0):
            return {"now": self.t, "aircraft": self.rows["rx"]} if url == RX else {"now": self.t * 1000, "ac": self.rows["pub"]}
        real, feeds.ask = feeds.ask, support.answering(fake)
        self.addCleanup(setattr, feeds, "ask", real)
        self.store = Store(":memory:")
        self.tracker = Tracker(config.load(), self.store, StubEnricher())

    def update(self, source):
        raw = source.fetch(45.6, -122.6, 15, clock=lambda: self.t) if isinstance(source, feeds.Feeds) \
            else source.fetch(45.6, -122.6, 15)
        with mock.patch("cloudwall.picture.tracker.time.time", return_value=self.t):
            self.tracker.update(raw, "test")
            return self.tracker.snapshot()

    def logged(self):
        return [(r["hex"], r["min_dist_nm"], json.loads(r["badges"]))
                for r in self.store.query("SELECT hex, min_dist_nm, badges FROM sightings ORDER BY id")]


class OldFixTest(BoardFromFeedTest):
    """readsb lists a lost aircraft at its last fix for up to a minute, seen_pos growing as its clock moves on."""

    def test_the_same_fix_again_is_no_new_observation_and_ages_out(self):
        feed, fixed = feeds.Feeds([RX], quiet=True), self.t - 2
        row = east(0, north=1.0, squawk="7700")

        def answer(later):
            self.t = fixed + 2 + later
            self.rows["rx"] = [dict(row, seen_pos=self.t - fixed)]
            return self.update(feed)
        self.assertEqual([a["hex"] for a in answer(0)["aircraft"]], ["abc123"])
        visit, line = self.tracker.logbook.active["abc123"]["ts"], self.tracker.tracks.heat_live["abc123"][1]
        for later in (5, 30, 58):
            s = answer(later)
            self.assertEqual((self.tracker.logbook.active["abc123"]["ts"], self.tracker.tracks.heat_live["abc123"][1]),
                             (visit, line), later)
            self.assertEqual(s["emergency"], [])
        self.assertEqual(answer(59)["aircraft"], [])                   # over a minute old


class MeasuredFixTest(BoardFromFeedTest):
    """Merged moves a lagging fix on to now, for display: the logbook, heatmap and emergency count take the fix."""

    def setUp(self):
        super().setUp()
        self.m = feeds.Merged([RX, PUB], clock=lambda: self.t)
        self.addCleanup(self.m.close)

    def test_a_flight_that_turns_short_of_overhead_isnt_logged(self):
        self.rows["pub"] = [east(5.0, seen_pos=12)]                     # 12 s at 480 kt: 1.6 nm on, inside 3.5 nm
        [a] = self.update(self.m)["aircraft"]
        self.assertAlmostEqual(a["dist"], 3.4, delta=0.02)
        self.assertNotIn("measured", a)
        self.t += 5
        self.rows["pub"] = [east(4.4, north=0.3, track=0, seen_pos=12)]
        self.update(self.m)
        self.assertEqual(self.logged(), [])

    def test_the_closest_logged_is_where_it_was_measured(self):
        self.rows["pub"] = [east(2.0, seen_pos=10, gs=360)]             # 1 nm on, to 1 nm out
        self.assertAlmostEqual(self.update(self.m)["aircraft"][0]["dist"], 1.0, delta=0.02)
        [(_, closest, _)] = self.logged()
        self.assertAlmostEqual(closest, 2.0, delta=0.01)
        x, _, _ = self.tracker.tracks.heat_live["abc123"][0][-1]
        self.assertAlmostEqual(x, 2.0, delta=0.01)

    def test_a_fix_moved_on_again_is_no_second_report_of_an_emergency(self):
        self.m.public_every = 10                                       # its answer kept between asks
        self.rows["pub"] = [east(8.0, seen_pos=1, squawk="7700")]
        for _ in range(3):
            self.assertEqual(self.update(self.m)["emergency"], [])
            self.t += 1
        self.t += 10
        self.rows["pub"] = [east(6.0, seen_pos=1, squawk="7700")]
        self.assertEqual([a["hex"] for a in self.update(self.m)["emergency"]], ["abc123"])


class NonIcaoAddressTest(BoardFromFeedTest):
    """readsb marks an address that isn't ICAO's (TIS-B, anonymous) with "~": not the aircraft with those digits."""

    def test_both_at_once_and_one_after_the_other(self):
        feed = feeds.Feeds([RX], quiet=True)
        self.rows["rx"] = [east(0, north=1.0, seen_pos=0), east(0, north=2.0, hex="~ABC123", flight=None, seen_pos=0)]
        self.assertEqual({a["hex"] for a in self.update(feed)["aircraft"]}, {"abc123", "~abc123"})
        self.assertEqual([(h, b) for h, _, b in self.logged()], [("abc123", ["NEW AIRLINE"]), ("~abc123", [])])
        self.tracker.logbook.active.clear()
        with self.store.db:
            self.store.db.execute("UPDATE sightings SET ts = ts - 3600, last_ts = last_ts - 3600")
        self.t += 5
        self.rows["rx"] = [east(0, north=0.5, hex="~abc123", flight=None, seen_pos=0)]
        self.update(feed)
        self.assertEqual([(h, b) for h, _, b in self.logged()][2:], [("~abc123", ["2nd VISIT"])])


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
        class Registry(StubEnricher):
            def aircraft(self, hexid):
                return {"type_name": "Vans RV-7A", "owner": None, "photo": None, "reg": "N7RV"}
        t = Tracker(config.load(), Store(":memory:"), Registry())
        t.update([plane("a2", "N7RV", 1.0, typ="RV7", desc="Van's RV-7", category="A1")], "test")
        h = t.snapshot()["hero"]
        self.assertEqual((h["type_name"], h["model"]), ("Van's RV-7", "Vans RV-7A"))
        L = t.store.logbook(t.logbook.day(time.time()))
        self.assertEqual([(x["type"], x["model"], x["n"]) for x in L["types_today"]], [("RV7", "Vans RV-7A", 1)])
        self.assertEqual(L["types"][0]["model"], "Vans RV-7A")


class BadAnswerTest(unittest.TestCase):
    """What a feed sends that isn't a list of aircraft is that feed failing: the next is asked."""
    A, B = "https://a.example/{lat}/{lon}/{radius}", "https://b.example/{lat}/{lon}/{radius}"
    GOOD = {"hex": "abc123", "lat": 45.6, "lon": -122.6, "seen_pos": 1}

    def ask(self, first, urls=None):
        asked = []

        def fake(url, timeout=0):
            asked.append("a" if "a.example" in url else "b")
            return first if "a.example" in url else {"now": 1e9, "ac": [self.GOOD]}
        real, feeds.ask = feeds.ask, support.answering(fake)
        self.addCleanup(setattr, feeds, "ask", real)
        f = feeds.Feeds(urls or [self.A, self.B], quiet=True)
        return [a["hex"] for a in f.fetch(45.6, -122.6, 15)], asked, f

    def test_an_error_or_a_list_of_something_else_fails_over(self):
        for junk in ({"error": "quota exceeded"}, {"now": 1e9, "ac": {"abc123": self.GOOD}}, {"now": 1e9, "ac": None},
                     {"aircraft": [None, "error"]}, {"ac": [{"error": "unavailable"}]}):
            got, asked, f = self.ask(junk)
            self.assertEqual((got, asked, f.name), (["abc123"], ["a", "b"], "b.example"), junk)
            self.assertIn("no aircraft list", f.state[self.A]["error"])
        with self.assertRaises(ValueError):
            self.ask({"error": "quota exceeded"}, urls=[self.A])

    def test_an_empty_list_is_an_empty_sky(self):
        for empty in ({"now": 1e9, "ac": []}, {"now": 1e9, "aircraft": []}):
            self.assertEqual(self.ask(empty)[:2], ([], ["a"]))

    def test_rows_that_make_no_sense_are_left_out(self):
        got, asked, f = self.ask({"now": 1e9, "ac": [
            self.GOOD, "junk", None, {"hex": 123456, "lat": 45.6, "lon": -122.6},
            {"hex": "def456", "lat": 45.6, "lon": -122.6, "flight": 1234, "nav_modes": 5}]})
        self.assertEqual((got, asked, f.vitals.count), (["abc123", "def456"], ["a"], 2))
        a = feeds.normalise({"hex": "def456", "flight": 1234, "nav_modes": 5})
        self.assertEqual((a["callsign"], a["modes"]), (None, []))

    def test_merged_an_error_from_one_side_is_that_side_failing(self):
        def fake(url, timeout=0):
            return {"error": "decoder starting"} if url == RX else {"now": 1e12, "ac": [dict(self.GOOD, seen_pos=0)]}
        real, feeds.ask = feeds.ask, support.answering(fake)
        self.addCleanup(setattr, feeds, "ask", real)
        m = feeds.Merged([RX, PUB], clock=lambda: 1e9)
        self.addCleanup(m.close)
        self.assertEqual([a["hex"] for a in m.fetch(45.6, -122.6, 15)], ["abc123"])
        self.assertEqual(m.name, "public.example")
        self.assertIn("no aircraft list", m.receiver.vitals.error)


class PrivateOwnerTest(unittest.TestCase):
    """An owner who asked not to be named (LADD/PIA) isn't, if any feed says so."""
    OWNER = "Example Holdings LLC"

    def merged(self, rx, pub):
        def fake(url, timeout=0):
            row = dict({"hex": "a1b2c3", "lat": 45.6, "lon": -122.6}, **(rx if url == RX else pub))
            return {"now": 1e9, "aircraft": [row]} if url == RX else {"now": 1e12, "ac": [row]}
        real, feeds.ask = feeds.ask, support.answering(fake)
        self.addCleanup(setattr, feeds, "ask", real)
        m = feeds.Merged([RX, PUB], clock=lambda: 1e9)
        self.addCleanup(m.close)
        [a] = m.fetch(45.6, -122.6, 15)
        return a

    def test_the_flag_from_either_feed_hides_the_owner(self):
        for rx, pub in (({"seen_pos": 0.5}, {"seen_pos": 3, "dbFlags": 8, "ownOp": self.OWNER}),      # the receiver's is newer
                        ({"seen_pos": 3, "dbFlags": 4}, {"seen_pos": 0.5, "ownOp": self.OWNER})):     # the public feed's is
            a = self.merged(rx, pub)
            self.assertEqual((a["private_owner"], a["owner_op"]), (True, None), (rx, pub))

    def test_the_card_names_neither_the_registry_nor_the_feed_owner(self):
        class Registry(StubEnricher):
            def aircraft(self, hexid):
                return {"type_name": "Example 100", "owner": PrivateOwnerTest.OWNER, "reg": "N100EX"}
        t = Tracker(config.load(), Store(":memory:"), Registry())
        t.update([plane("a1b2c3", "N100EX", 1.0, typ="C172", owner_op=self.OWNER, private_owner=True)], "test")
        h = t.snapshot()["hero"]
        self.assertEqual((h["owner"], h["owner_op"], h["model"]), (None, None, "Example 100"))


class MilitaryTest(unittest.TestCase):
    def test_positionless_nearby_only(self):
        feed = {"ac": [
            {"hex": "ae0001", "t": "F15", "alt_baro": 15000, "rr_lat": 45.6, "rr_lon": -122.6, "seen": 2, "dbFlags": 1},
            {"hex": "ae0002", "t": "F15", "alt_baro": 15000, "rr_lat": 47.6, "rr_lon": -122.3, "seen": 2, "dbFlags": 1},
            {"hex": "ae0003", "t": "C17", "alt_baro": 30000, "lat": 45.6, "lon": -122.6, "seen": 1, "dbFlags": 1}]}
        real = feeds.get_json
        feeds.get_json = lambda url, timeout: feed
        try:
            heard = feeds.military_unplaced()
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
        self.assertEqual(self.fetch(f), ["bbb222"])
        st = f.state[ADSBLOL]
        self.assertIn("so its 500 requests a day last", st["why"])
        self.assertEqual(sum("adsb.lol" in u for u, _ in self.asked), 1)
        self.t += feeds.MAIN_RETRY_S + 140                              # past its ~132 s gap and the retry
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
        self.assertEqual(sum("airplanes" in u for u, _ in self.asked), 1)     # refusals count against a limit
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
        self.t += 5                                                     # airplanes.live's 10 s gap isn't up
        self.assertEqual(self.fetch(f), ["ccc333"])
        self.assertEqual(len(self.asked), 1)

    def test_a_held_answer_comes_afresh_while_its_fixes_are_under_a_minute_old(self):
        allow = {"limit": 500, "remaining": 319, "reset_s": 38859}     # asked every 2 min
        self.replies = {"adsb.lol": lambda: (self.doc("aaa111"), allow)}
        f = feeds.Feeds([ADSBLOL], quiet=True)
        fetch = lambda: f.fetch(45.59, -122.47, 15, clock=lambda: self.t)
        fetch()[0]["on_ground"] = True                                  # as the tracker may
        self.t += 30
        self.assertEqual([(a["hex"], a["on_ground"]) for a in fetch()], [("aaa111", False)])
        self.t += 30                                                    # its fix 61 s old: nothing fresh is left
        with self.assertRaisesRegex(feeds.Resting, r"^api.adsb.lol: asked every 2 min so its 500 requests a day last; "
                                                   r"nothing newer until it is next asked, in 72 s$") as said:
            fetch()
        self.assertTrue(said.exception.paced)
        self.assertEqual(len(self.asked), 1)

    def test_a_held_empty_sky_stands_while_the_answer_is_under_a_minute_old(self):
        allow = {"limit": 500, "remaining": 319, "reset_s": 38859}
        self.replies = {"adsb.lol": lambda: ({"now": self.t * 1000, "ac": []}, allow)}
        f = feeds.Feeds([ADSBLOL], quiet=True)
        fetch = lambda: f.fetch(45.59, -122.47, 15, clock=lambda: self.t)
        self.assertEqual(fetch(), [])
        self.t += 60
        self.assertEqual(fetch(), [])
        self.t += 1
        self.assertRaises(feeds.Resting, fetch)

    def test_your_receiver_alone_asked_with_none_among_the_feeds(self):
        with self.assertRaisesRegex(LookupError, "none of the position feeds is your own receiver"):
            feeds.Feeds([ADSBLOL]).fetch(45.59, -122.47, 15, own_only=True)
        self.assertEqual(self.asked, [])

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
        self.assertEqual(self.fetch(f), ["bbb222"])                     # no station answer yet: asked here, refused
        url = feeds.formatted(AIRPLANES, 45.59, -122.47, 15)
        self.assertEqual(relay.wanted_now(), [url])
        relay.put("st-00000001", {url: {"at": self.t, "status": 200, "allowance": None, "doc": self.doc("ccc333")},
                                  "https://unwanted.example/": {"at": self.t, "status": 200, "doc": {}}})
        self.assertEqual(list(relay.answers), [url])
        self.t += feeds.MAIN_RETRY_S                                    # main feed retried: the station's answer
        relay.answers[url] = (self.t, 200, None, self.doc("ccc333"))
        self.assertEqual(self.fetch(f), ["ccc333"])
        self.assertEqual((f.vitals.via, f.current), ("station", 0))
        self.t += feeds.RELAY_FRESH_S + 1                               # station silent: resting here
        self.assertEqual(self.fetch(f), ["bbb222"])
        relay.answers[url] = (self.t, 403, None, None)                  # refused at home too: said so
        self.t += feeds.MAIN_RETRY_S
        relay.answers[url] = (self.t, 403, None, None)
        self.fetch(f)
        self.assertIn("doesn't know your home address", f.state[AIRPLANES]["error"])


class FeedCheckTest(unittest.TestCase):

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
        self.assertNotIn("nowhere", got["feeds"])                       # not a network's own address
        self.assertEqual((fi["answered"], fi["aircraft"], fi["adds"]), (3, 2, 1))
        self.assertEqual(fi["age_s"], 2.5)
        self.assertLess(fi["apart_m"], 30)                              # projected to the receiver's moment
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
        self.assertEqual(rows["adsb.lol"]["verdict"], "standby")        # 500 a day: never the main feed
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
