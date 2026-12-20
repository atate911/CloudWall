import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from cloudwall.app.place import take_logbook
from cloudwall.core import config
from cloudwall.gather import demo, feeds
from cloudwall.gather.enrich import Enricher
from cloudwall.memory.store import Store
from cloudwall.picture.tracker import Tracker
from cloudwall.reference import placing

import support
import test_weather
from support import PUB, RX, StubEnricher, approach, plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # keeps tests off the network


class PlacesTest(unittest.TestCase):
    def load(self, toml):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write(toml)
        self.addCleanup(Path(f.name).unlink)
        return config.load(f.name)

    def test_the_defaults_are_one_place_at_pdx(self):
        [p] = placing.places(config.load())
        self.assertEqual((p["place"], p["airport"]["icao"]), ({"id": "home", "name": "Home"}, "KPDX"))
        self.assertEqual([w["name"] for w in p["airport"]["runways"]], ["10R/28L", "10L/28R", "03/21"])
        self.assertEqual([f["code"] for f in p["airport"]["others"]], ["1W1", "TTD", "VUO"])
        self.assertEqual({f["code"]: [w["name"] for w in f["runways"]] for f in p["airport"]["others"]},
                         {"1W1": ["07/25"], "TTD": ["07/25"], "VUO": ["08/26"]})

    def test_an_icao_code_is_enough(self):
        cfg = self.load('[home]\nlat = 37.66\nlon = -122.40\n[airport]\nicao = "ksfo"\n')
        ap = placing.places(cfg)[0]["airport"]
        self.assertEqual((ap["icao"], ap["iata"], ap["city"]), ("KSFO", "SFO", "San Francisco"))
        self.assertAlmostEqual(ap["lat"], 37.619, places=2)
        self.assertIn("OAK", [f["code"] for f in ap["others"]])
        self.assertNotIn("VUO", [f["code"] for f in ap["others"]])
        self.assertEqual(len(ap["runways"]), 4)

    def test_more_places(self):
        cfg = self.load('[[places]]\nname = "Cabin"\nlat = 44.06\nlon = -121.31\nairport = "KRDM"\n'
                        '[[places]]\nname = "cabin"\nlat = 37.66\nlon = -122.40\nairport = "KSFO"\nelevation_ft = 20\n'
                        '[kiosk]\nplace = "Cabin"\n')
        ps = placing.places(cfg)
        self.assertEqual([p["place"]["id"] for p in ps], ["home", "cabin", "cabin-2"])
        self.assertEqual(ps[1]["home"]["elevation_ft"], 3070)           # the airport's
        self.assertEqual(ps[2]["home"]["elevation_ft"], 20)
        self.assertEqual(ps[1]["airport"]["iata"], "RDM")
        self.assertEqual(placing.kiosk_place(cfg, ps), "cabin")
        self.assertEqual(ps[1]["kiosk"]["place"], "Cabin")
        with self.assertRaisesRegex(ValueError, "needs lat and lon, or zip"):
            placing.places(dict(cfg, places=[{"name": "Boat", "lat": 1.0}]))
        with self.assertRaisesRegex(ValueError, "isn't in CloudWall's table"):
            placing.places(dict(cfg, places=[{"name": "Strip", "lat": 1.0, "lon": 2.0, "airport": "ZZZZ"}]))

    def test_a_field_with_no_iata_code_goes_by_its_local_one(self):
        cfg = self.load('[home]\nlat = 45.62\nlon = -122.65\n[airport]\nicao = "KVUO"\n')
        ap = placing.places(cfg)[0]["airport"]
        self.assertEqual((ap["icao"], ap["iata"], ap["name"]), ("KVUO", "VUO", "Pearson Field"))
        self.assertNotIn("VUO", [f["code"] for f in ap["others"]])

    def test_settings_are_checked_when_the_file_is_read(self):
        for toml, said in (('[tracking]\npoll_seconds = "5"\n', "poll_seconds must be a number"),
                           ('[kiosk]\ntracks = "off"\n', "tracks must be true or false"),
                           ('[extras]\nmilitary = 1\n', "military must be true or false"),
                           ('[tracking]\nradius_nm = 0\n', "more than 0"),
                           ('[server]\nport = 70000\n', "1 to 65535"),
                           ('[source]\nurls = "https://feed.example/{lat}"\n', "urls must be a list"),
                           ('places = "cabin"\n', r"\[\[places\]\] sections")):
            with self.assertRaisesRegex(ValueError, said):
                self.load(toml)
        # warned, not refused, so a CloudWall that ran goes on running
        with self.assertLogs("cloudwall", "WARNING") as logs:
            cfg = self.load('[tracking]\nwhen_idle = "puase"\n')
        self.assertEqual(cfg["tracking"]["when_idle"], "pause")
        self.assertIn('must be "pause" or "log"', cfg["_problems"][0])
        self.assertIn("default", logs.output[0])
        self.assertEqual(self.load('[tracking]\nwhen_idle = "Log"\n')["tracking"]["when_idle"], "log")
        with self.assertLogs("cloudwall", "WARNING") as logs:
            cfg = self.load('port = 5050\n[tracking]\nradious_nm = 20\npoll_seconds = 2.5\n[sound]\non = true\n')
        self.assertEqual((cfg["tracking"]["radius_nm"], cfg["tracking"]["poll_seconds"]), (15, 2.5))
        self.assertNotIn("sound", cfg)
        self.assertEqual(len(logs.output), 3)
        import tomllib
        from cloudwall.core import schema
        with tempfile.TemporaryDirectory() as d:
            path, made = config.init(Path(d) / "config.toml")
            self.assertTrue(made)
            started = config.load(str(path))
            written = tomllib.loads(path.read_text())
        for section, values in written.items():
            for key, value in values.items():
                self.assertEqual(value, config.DEFAULTS[section][key], (section, key))
        for sec in schema.SECTIONS:
            for st in sec.settings:
                self.assertRegex(schema.starter(), rf"(?m)^(# )?{st.key} = ", (sec.name, st.key))
        self.assertEqual(started["tracking"]["radius_nm"], 15)

    def test_zip_codes_and_the_closest_major_airport(self):
        from cloudwall.reference import airports
        cfg = self.load('[home]\nzip = "98660"\n[[places]]\nname = "Cabin"\nzip = "97702"\n'
                        '[[places]]\nname = "Allston"\nzip = 2134\n')       # a number: TOML drops the leading 0
        home, cabin, allston = placing.places(cfg)
        self.assertEqual((home["home"]["lat"], home["home"]["zip"], home["airport"]["icao"]), (45.6612, "98660", "KPDX"))
        self.assertEqual((cabin["airport"]["icao"], cabin["home"]["elevation_ft"]), ("KRDM", 3070))
        self.assertEqual((allston["home"]["zip"], allston["airport"]["icao"]), ("02134", "KBOS"))
        with self.assertRaisesRegex(ValueError, "isn't a US ZIP code CloudWall knows"):
            placing.places(dict(cfg, places=[{"zip": "00501"}]))
        # a large airport within 30 nm beats a nearer smaller one
        self.assertEqual(airports.pick_airport(61.22, -149.86), "PANC")    # not Merrill Field, 1 nm away
        self.assertEqual(airports.pick_airport(47.98, -122.20), "KPAE")    # Paine Field: SEA is 32 nm
        self.assertEqual(airports.locate("98683-1234")["zip"], "98683")
        self.assertEqual(airports.locate("45.6387 -122.6615")["lon"], -122.6615)
        for junk in ("hello", "2024-01-15", "91, 10", "123.45"):
            self.assertIsNone(airports.locate(junk), junk)

    def test_runway_flow_at_any_airport(self):
        cfg = self.load('[home]\nlat = 37.66\nlon = -122.40\n[airport]\nicao = "KSFO"\n')
        t = Tracker(placing.places(cfg)[0], Store(":memory:"), StubEnricher())
        ap = t.cfg["airport"]
        for out in (5, 4.6):
            t.update([approach(ap, "28R", out, hexid="w1", callsign="UAL1")], "test")
        self.assertEqual(t.flow, {"dir": "west", "label": "West flow", "runways": "28L / 28R"})
        t.update([approach(ap, "10L", 5, hexid="e1", callsign="UAL2"), approach(ap, "10R", 7, hexid="e2", callsign="UAL4")], "test")
        self.assertEqual(t.flow["runways"], "10L / 10R")

    def test_runway_flow_at_a_high_airport(self):
        cfg = self.load('[home]\nlat = 39.80\nlon = -104.70\n[airport]\nicao = "KDEN"\n')
        t = Tracker(placing.places(cfg)[0], Store(":memory:"), StubEnricher())
        ap = t.cfg["airport"]
        self.assertGreater(ap["elevation_ft"], 5000)
        for out in (3, 2.6):
            t.update([approach(ap, ap["runways"][0]["name"].split("/")[0], out, hexid="d1", callsign="UAL3")], "test")
        self.assertIsNotNone(t.flow)

    def test_the_map_is_served_around_every_place(self):
        from cloudwall.gather import tiles as T
        t = T.Tiles(config.load(), "/tmp/x")
        sfo = (12, 655, 1583)                                            # z12 tile over SFO
        self.assertFalse(t.allowed(*sfo))
        t.homes.append({"lat": 37.66, "lon": -122.40})
        self.assertTrue(t.allowed(*sfo))


class SharedTest(unittest.TestCase):

    def test_one_fetch_serves_every_asker(self):
        from cloudwall.gather.shared import Shared
        shared, fetched = Shared(StubEnricher()), []
        fetch = lambda: fetched.append(1) or len(fetched)
        self.assertEqual([shared.once("list", 60, fetch) for _ in range(3)], [1, 1, 1])
        shared.kept["list"]["at"] -= 61
        self.assertEqual(shared.once("list", 60, fetch), 2)
        with self.assertRaises(ZeroDivisionError):
            shared.once("other", 60, lambda: 1 / 0)
        self.assertEqual(shared.once("other", 60, lambda: "ok"), "ok")

    def test_two_places_one_list_and_one_weather_report(self):
        from cloudwall.gather import weather
        from cloudwall.gather.shared import Shared
        shared, asked = Shared(StubEnricher()), []
        ring = [[-122.5, 45.5], [-122.4, 45.5], [-122.4, 45.7], [-122.5, 45.7], [-122.5, 45.5]]
        shared.tfrs.fetch_json = lambda url, timeout: asked.append("list") or {"features": [
            {"properties": {"NOTAM_KEY": "6/1111-1-FDC-F", "TITLE": "Camas, WA"}, "geometry": {"type": "Polygon", "coordinates": [ring]}}]}
        shared.tfrs.fetch_text = lambda url, timeout: test_weather.TFRTest.XML
        home, cabin = {"lat": 45.59, "lon": -122.47}, {"lat": 44.06, "lon": -121.31}
        with mock.patch("cloudwall.gather.tfr.time.time", return_value=1e9):  # before TFRTest.XML's dates
            self.assertEqual([len(shared.restrictions(p, 30)) for p in (home, cabin, home)], [1, 0, 1])
        real, weather.fetch_all = weather.fetch_all, lambda icao: asked.append(icao) or ({"station": icao}, {})
        try:
            for _ in range(2):
                self.assertEqual(shared.weather("KPDX")[0], {"station": "KPDX"})
            shared.weather("KRDM")
        finally:
            weather.fetch_all = real
        self.assertEqual(asked, ["list", "KPDX", "KRDM"])

    def test_a_flight_two_places_can_see_is_looked_up_and_paid_for_once(self):
        from cloudwall.app.place import Place
        from cloudwall.gather.shared import Shared
        calls = []

        class Provider:
            name, label, mode, general_aviation, enabled = "fake", "Fake24", "always", False, True
            def available(self): return True
            def status(self): return {}
            def route(self, callsign): calls.append(callsign); return None
        cache = Store(":memory:")
        for kind, key in (("aircraft", "a1"), ("route", "ASA512"), ("photo", "a1||B738")):
            cache.cache_put(kind, key, None)                            # no free lookups in the way
        shared = Shared(Enricher(cache, live=Provider()))
        cfg = config.load()
        cfg["places"] = [{"name": "Next door", "lat": cfg["home"]["lat"] + 0.01, "lon": cfg["home"]["lon"]}]
        home, neighbour = [Place(pc, Store(":memory:"), demo.Demo(), shared) for pc in placing.places(cfg)]
        self.assertIs(home.tracker.enricher, neighbour.tracker.enricher)
        for place in (home, neighbour):
            place.tracker.update([plane("a1", "ASA512", 1.0)], "test")
        time.sleep(0.3)
        self.assertEqual(calls, ["ASA512"])
        self.assertTrue(cache.cache_get("live_route", "fake:ASA512", 3600)[0])
        self.assertFalse(home.store.cache_get("live_route", "fake:ASA512", 3600)[0])


class PlaceStateTest(unittest.TestCase):

    def test_a_screen_gets_the_board_with_the_places_own_weather_and_airspace(self):
        from cloudwall.app.place import Place
        [pc] = placing.places(config.load())
        place = Place(pc, Store(":memory:"), demo.Demo(), demo=True)
        self.assertEqual(place.state()["weather"], None)
        place.start = lambda: None
        place.weather, place.weather_full = {"station": "KPDX"}, {"now": {"category": "VFR"}}
        place.tfrs, place.heard = [{"id": "6/1", "dist_nm": 2.0}], [{"hex": "ae01"}]
        airspace = [{"id": "6/1", "dist_nm": 2.0, "active": None, "when": "Times not known"}]     # its notice not read
        place.contrails = {"summary": "None today", "levels": [{"ft": 34000, "state": "persistent"}]}
        place.tracker.update([plane("a1", "ASA512", 1.0, alt=34000)], "test", contrails=place.contrails)
        s = place.state(pin="a1", range_nm=30)
        self.assertEqual((s["place"], s["hero"]["hex"], s["pinned"], s["weather"], s["tfrs"], s["heard"]),
                         ("home", "a1", "a1", {"station": "KPDX", "stale": True}, airspace, [{"hex": "ae01"}]))
        self.assertEqual(s["contrails"], {"summary": "None today"})      # levels are the Weather tab's
        self.assertEqual(s["hero"]["contrail"], "persistent")
        self.assertEqual(place.tracker.fetch_radius(), 30)
        self.assertIsNone(s["live_routes"])
        w = place.weather_report()
        self.assertEqual((w["now"], len(w["contrails"]["levels"]), w["tfrs"]), ({"category": "VFR"}, 1, airspace))
        self.assertEqual(place.heatmap()["unit"], 100)
        self.assertEqual(place.logbook()["total"], 1)
        self.assertFalse({"weather", "tfrs", "heard", "contrails", "basemap", "charts", "logos"} & set(place.tracker.snapshot()))


class PlaceThreadsTest(unittest.TestCase):
    def place(self, source):
        from cloudwall.app.place import Place
        [pc] = placing.places(config.load())
        place = Place(pc, Store(":memory:"), source, demo=True)         # demo: no lookups, no weather
        place.tracker.enricher = StubEnricher()
        place.activity.sleep = place.stopped.wait = lambda seconds: None
        return place

    def test_a_loop_that_trips_is_started_again(self):
        place, runs = self.place(demo.Demo()), []

        def loop():
            runs.append(1)
            if len(runs) == 1:
                raise RuntimeError("nobody foresaw this")
            place.stopped.set()
        with self.assertLogs("cloudwall", "ERROR"):
            place._keep_going(loop)
        self.assertEqual(len(runs), 2)

    def test_a_fault_of_cloudwalls_own_isnt_blamed_on_the_feed(self):
        class Source:
            name = "test"

            def fetch(self, lat, lon, radius_nm):
                place.stopped.set()                                     # one turn of the loop
                return [plane("a1", "ASA1", 1.0)]
        place = self.place(Source())
        place.tracker.update = lambda raw, source, **how: 1 / 0
        with self.assertLogs("cloudwall", "ERROR") as logs:
            place._poll()
        self.assertIn("the board couldn't be worked out", logs.output[0])
        self.assertIn("ZeroDivisionError", logs.output[0])
        self.assertIn("division by zero", place.tracker.status["error"])


class NobodyWatchingTest(unittest.TestCase):
    """No screen open, "pause": your own receiver is still asked (it costs nothing) however the feeds are
    set up; the public feeds aren't."""

    def idle_place(self, urls, merge=False, failed_over=False, receiver_down=False):
        """A place with no screen open, and the feeds it asks in self.asked."""
        from cloudwall.app.place import Place
        self.asked = []

        def doc(url):
            self.asked.append("rx" if url == RX else "pub")
            if receiver_down and url == RX:
                raise OSError("connection refused")
            return {"now": time.time(), "ac": []}
        real, feeds.ask = feeds.ask, support.answering(doc)
        self.addCleanup(setattr, feeds, "ask", real)
        source = feeds.Merged(urls, every=1) if merge else feeds.Feeds(urls)
        if merge:
            self.addCleanup(source.close)
        if failed_over:
            source.current = 1
        [pc] = placing.places(config.load())
        place = Place(pc, Store(":memory:"), source)
        place.tracker.enricher = StubEnricher()
        place.activity.idle = lambda: True
        place.when_idle = "pause"
        return place

    def poll(self, place, turns=2):
        """Turns of the poll loop: (sleeps, what was logged)."""
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == turns:
                place.stopped.set()
        place.activity.sleep = sleep
        with self.assertLogs("cloudwall", "INFO") as said:
            place._poll()
        return sleeps, said.output

    def poll_idle(self, urls, **kw):
        """Two turns of the poll loop with no screen open: (feeds asked, sleeps, what was logged first)."""
        sleeps, said = self.poll(self.idle_place(urls, **kw))
        return self.asked, sleeps, said[0]

    def test_your_receiver_alone(self):
        asked, sleeps, said = self.poll_idle([RX])
        self.assertEqual((asked, sleeps), (["rx", "rx"], [config.DEFAULTS["tracking"]["poll_seconds"]] * 2))
        self.assertIn("asking only your receiver", said)

    def test_your_receiver_with_a_public_feed_to_fall_back_on(self):
        self.assertEqual(self.poll_idle([RX, PUB])[0], ["rx", "rx"])
        self.assertEqual(self.poll_idle([RX, PUB], failed_over=True)[0], ["rx", "rx"])     # even while on the public one

    def test_your_receiver_combined_with_a_public_feed(self):
        self.assertEqual(self.poll_idle([RX, PUB], merge=True)[0], ["rx", "rx"])

    def test_public_feeds_alone_are_left_alone(self):
        asked, sleeps, said = self.poll_idle([PUB])
        self.assertEqual((asked, sleeps), ([], [60, 60]))
        self.assertIn("pausing data requests", said)

    def test_a_receiver_switched_off_is_asked_once_a_minute_and_said_once(self):
        for merge in (False, True):
            place = self.idle_place([RX, PUB], merge=merge, receiver_down=True)
            sleeps, said = self.poll(place, turns=3)
            self.assertEqual((self.asked, sleeps), (["rx"] * 3, [60] * 3), merge)
            self.assertEqual(sum(line.startswith("WARNING:") for line in said), 2 if merge else 1, said)     # Merged's own, once

    def test_a_screen_opened_after_a_pause_isnt_told_the_feed_is_offline(self):
        place = self.idle_place([PUB])
        place.tracker.update([plane("a1", "ASA1", 1.0)], "test")
        place.tracker.status["updated"] -= 3600                     # the last positions, before an hour's pause
        self.poll(place, turns=1)
        s = place.state()                                           # the first screen to open
        self.assertEqual((s["aircraft"], s["status"]["ok"], s["status"]["error"]), ([], True, None))
        place.tracker.pause(False)                                  # its poller woken: asking again
        self.assertTrue(place.tracker.snapshot()["status"]["ok"])
        place.tracker.resumed -= 61                                 # still nothing a minute on
        self.assertRegex(place.tracker.snapshot()["status"]["error"], r"^no positions for 6\d s$")


class ActivityTest(unittest.TestCase):
    def test_idle_and_wake(self):
        import threading
        from cloudwall.core.activity import Activity
        a = Activity(idle_after=1)
        self.assertTrue(a.idle())
        woke = []
        t = threading.Thread(target=lambda: (a.sleep(5), woke.append(time.time())))
        start = time.time(); t.start()
        time.sleep(0.1); a.touch(); t.join(2)
        self.assertTrue(woke and woke[0] - start < 1)
        self.assertFalse(a.idle())

    def test_no_paid_lookups_while_idle(self):
        calls = []

        class Provider:
            name, label, mode, general_aviation, enabled = "fake", "Fake", "always", False, True
            def available(self): return True
            def status(self): return {}
            def route(self, cs): calls.append(cs); return None

        store = Store(":memory:")
        store.cache_put("aircraft", "a1", None)
        store.cache_put("route", "ASA512", None)          # no free lookups in the way
        t = Tracker(config.load(), store, Enricher(store, live=Provider()))
        t.update([plane("a1", "ASA512", 1.0)], "test", idle=True)
        time.sleep(0.1)
        self.assertEqual(calls, [])
        t.update([plane("a1", "ASA512", 1.0)], "test")
        time.sleep(0.2)
        self.assertEqual(calls, ["ASA512"])


class KioskQuietTest(unittest.TestCase):
    def test_density_is_checked(self):
        self.assertTrue(config.check("kiosk", {"density": "detailed"}))
        given = {"density": "Detailed"}
        self.assertTrue(config.check("kiosk", given))
        self.assertEqual(given["density"], "detailed")                  # the page compares lowercase
        with self.assertRaises(ValueError):
            config.check("kiosk", {"density": "detail"})

    def test_quiet_hours_are_checked(self):
        for ok in ("", "23:00-06:30", "0:00 - 7:15", "22:30-23:45"):
            self.assertTrue(config.check("kiosk", {"quiet": ok}), ok)
        for bad in ("11pm-6am", "23:00", "25:00-06:00", "23:00-6:60"):
            with self.assertRaises(ValueError, msg=bad):
                config.check("kiosk", {"quiet": bad})
        self.assertEqual(config.DEFAULTS["kiosk"]["quiet"], "")


class HousekeepingTest(unittest.TestCase):
    def test_cached_values_past_their_use_are_cleared(self):
        s = Store(":memory:")
        s.cache_put("heat", "2026-11-01", {"1,1": 3})
        s.cache_put("route", "ASA1", {"flight": "AS1"})
        s.cache_put("other", "k", 1)
        with s.lock, s.db:
            s.db.execute("UPDATE cache SET ts = ts - 10 * 86400")
        s.cache_get("heat", "today", 2 * 86400)                         # each read sets its kind's max age
        s.cache_get("route", "ASA1", 30 * 86400)
        self.assertEqual(s.prune(), 1)
        # route within its 30 days; a kind never read is left alone
        self.assertEqual([r["kind"] for r in s.query("SELECT kind FROM cache ORDER BY kind")], ["other", "route"])
        s.claim({"lat": 45.6, "lon": -122.5})                           # whose logbook it is: never cleared
        with s.lock, s.db:
            s.db.execute("UPDATE cache SET ts = 0")
        self.assertEqual(s.cache_get("place", "home", float("inf"))[1], {"lat": 45.6, "lon": -122.5})
        s.prune()
        self.assertTrue(s.cache_get("place", "home", float("inf"))[0])

    def test_lookups_in_memory_are_bounded(self):
        from cloudwall.gather import enrich
        e = Enricher(Store(":memory:"), demo=object())                  # demo: no worker threads
        with e.lock:
            for i in range(enrich.MEM_MAX + 10):
                e._keep(("aircraft", str(i)), None, at=i)
        self.assertLessEqual(len(e.mem), enrich.MEM_MAX)
        self.assertIn(("aircraft", str(enrich.MEM_MAX + 9)), e.mem)
        self.assertNotIn(("aircraft", "0"), e.mem)


class MovedHomeTest(unittest.TestCase):
    """A logbook claimed over the tracking radius from its place's home holds another place's history: set
    aside whole at start, and the place starts afresh; what the first place's file keeps for all stays."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def place(self, lat, lon):
        cfg = config.load()
        cfg["home"] = dict(cfg["home"], lat=lat, lon=lon)
        return placing.places(cfg)[0]

    def start(self, pc, name="cloudwall.db", flyover=None):
        """As main.make_place does, then a flyover logged."""
        store = Store(str(self.dir / name))
        moved, self.unmoved = take_logbook(store, pc)
        t = Tracker(pc, store, StubEnricher())
        if flyover:
            t.logbook.record(dict(plane(flyover, "ASA1", 0.5, home=pc["home"]), dist=0.5), time.time())
        rows = [r["hex"] for r in store.query("SELECT hex FROM sightings ORDER BY ts")]
        store.close()
        return moved, rows

    def history(self, path):
        s = Store(str(path))
        try:
            return [r["hex"] for r in s.query("SELECT hex FROM sightings ORDER BY ts")], s.claimed(), \
                s.cache_get("route", "ASA1", float("inf"))[1], s.cache_get("heat-paths", "2026-12-14", float("inf"))[0]
        finally:
            s.close()

    def test_two_distant_homes_in_turn(self):
        vancouver, florida = self.place(45.6, -122.6), self.place(28.54, -81.38)
        self.assertEqual(self.start(vancouver, flyover="a1"), (None, ["a1"]))
        s = Store(str(self.dir / "cloudwall.db"))
        s.cache_put("route", "ASA1", {"flight": "AS1"})                      # a lookup every place shares
        s.cache_put("heat-paths", "2026-12-14", {"paths": [[0, 0, 100, 100]]})
        s.close()
        moved, rows = self.start(florida, flyover="b2")
        self.assertRegex(Path(moved).name, r"^cloudwall-moved-\d{8}\.db$")
        self.assertEqual(rows, ["b2"])                                         # started afresh
        self.assertEqual(self.history(moved), (["a1"], {"lat": 45.6, "lon": -122.6}, {"flight": "AS1"}, True))
        self.assertEqual(self.history(self.dir / "cloudwall.db"), (["b2"], {"lat": 28.54, "lon": -81.38}, {"flight": "AS1"}, False))
        self.assertEqual(self.start(florida, flyover="b3"), (None, ["b2", "b3"]))
        nearby = self.place(28.54 + 0.15, -81.38)                             # 9 nm: the same place, a closer house
        self.assertEqual(self.start(nearby), (None, ["b2", "b3"]))
        again, rows = self.start(vancouver)
        self.assertEqual((Path(again).name, rows), (Path(moved).name.replace(".db", "-2.db"), []))
        self.assertEqual(self.history(again)[0], ["b2", "b3"])
        self.assertEqual(sorted(f.name for f in config.logbook_files(self.dir / "cloudwall.db")),
                         sorted(["cloudwall.db", Path(moved).name, Path(again).name]))      # backed up too

    def test_another_places_file_and_the_placeholder(self):
        cabin = dict(self.place(44.06, -121.31), place={"id": "cabin", "name": "Cabin"})
        self.start(cabin, "cloudwall-cabin.db", flyover="c1")
        moved, rows = self.start(dict(self.place(37.66, -122.40), place={"id": "cabin", "name": "Cabin"}), "cloudwall-cabin.db")
        self.assertTrue(Path(moved).name.startswith("cloudwall-cabin-moved-"))
        self.assertEqual((self.history(moved)[0], rows), (["c1"], []))
        placeholder = self.place(config.DEFAULTS["home"]["lat"], config.DEFAULTS["home"]["lon"])
        self.assertEqual(self.start(placeholder, flyover="p1"), (None, ["p1"]))
        real = self.place(45.62, -122.65)                                     # the house, 8 nm from the example's
        moved, rows = self.start(real)
        self.assertEqual((self.history(moved)[0], rows), (["p1"], []))       # the example's sky, not the house's
        self.start(real, flyover="h1")
        self.assertEqual(self.start(placeholder), (None, ["h1"]))             # settings lost: the house's history stays,
        self.assertEqual(self.history(self.dir / "cloudwall.db")[1], {"lat": 45.62, "lon": -122.65})   # and its claim

    def test_an_empty_logbook_started_at_the_placeholder_is_claimed_again(self):
        placeholder = self.place(config.DEFAULTS["home"]["lat"], config.DEFAULTS["home"]["lon"])
        self.assertEqual(self.start(placeholder), (None, []))
        s = Store(str(self.dir / "cloudwall.db"))
        s.cache_put("heat-paths", "2026-12-14", {"paths": [[0, 0, 100, 100]]})        # the example's sky
        s.close()
        self.assertEqual(self.start(self.place(28.54, -81.38)), (None, []))
        self.assertEqual(self.history(self.dir / "cloudwall.db")[1:], ({"lat": 28.54, "lon": -81.38}, None, False))
        self.assertEqual([f.name for f in self.dir.iterdir() if "moved" in f.name], [])

    def test_a_copy_that_cant_be_made_changes_nothing(self):
        self.start(self.place(45.6, -122.6), flyover="a1")
        full = sqlite3.OperationalError("database or disk is full")
        with mock.patch.object(Store, "set_aside", side_effect=full), self.assertLogs("cloudwall", "ERROR"):
            self.assertEqual(self.start(self.place(28.54, -81.38)), (None, ["a1"]))
        self.assertIn("holds the history of a home 2192 nm away and couldn't be set aside (database or disk is full)", self.unmoved)
        self.assertEqual(self.history(self.dir / "cloudwall.db")[:2], (["a1"], {"lat": 45.6, "lon": -122.6}))    # tried again next start
        self.assertEqual(sorted(f.name for f in self.dir.iterdir() if "moved" in f.name), [])
        s = Store(str(self.dir / "cloudwall.db"))
        with self.assertRaises(sqlite3.OperationalError):
            s.set_aside(str(self.dir / "no such folder" / "aside.db"))
        self.assertEqual(s.count("1"), 1)
        s.close()


class FaultToleranceTest(unittest.TestCase):

    def test_a_logbook_that_cant_be_written_doesnt_stop_the_board(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, StubEnricher())

        def full(**f):
            raise OSError(28, "No space left on device")
        store.add_sighting = full
        with self.assertLogs("cloudwall", "ERROR") as logs:
            t.update([plane("a1", "ASA512", 1.0)], "test")
        s = t.snapshot()
        self.assertTrue(s["status"]["ok"])
        self.assertEqual(s["hero"]["hex"], "a1")
        self.assertIn("No space left", s["status"]["storage"])
        self.assertIn("carries on", logs.output[0])
        t.update([plane("a1", "ASA512", 0.9)], "test")
        del store.add_sighting
        t.update([plane("b2", "UAL1", 0.8)], "test")
        self.assertIsNone(t.snapshot()["status"]["storage"])

    def test_todays_count_survives_a_restart(self):
        store = Store(":memory:")
        Tracker(config.load(), store, StubEnricher()).update([plane("a1", "ASA512", 1.0)], "test")
        self.assertEqual(Tracker(config.load(), store, StubEnricher()).snapshot()["today"], 1)

    def test_followed_flights_are_capped(self):
        from cloudwall.picture import tracker
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        for i in range(tracker.MAX_PINS + 20):
            t.want_pin(f"{i:06x}")
        self.assertEqual(len(t.pins), tracker.MAX_PINS)
        t.want_pin("000000")
        self.assertIn("000000", t.pins)

    def test_a_hanging_feed_is_skipped(self):
        import threading
        release = threading.Event()
        real = feeds.ask

        @support.answering
        def fake(url, timeout=0):
            if url == RX:
                release.wait(5)
                return {"now": 0, "aircraft": []}
            return {"now": time.time() * 1000, "ac": [{"hex": "abc123", "lat": 45.6, "lon": -122.6,
                                                       "alt_baro": 9000, "seen_pos": 0}]}
        feeds.ask = fake
        m = feeds.Merged([RX, PUB])
        old, feeds.MERGE_WAIT_S = feeds.MERGE_WAIT_S, 0.2
        try:
            with self.assertLogs("cloudwall.feeds", "WARNING"):
                got = m.fetch(45.6, -122.6, 15)
            self.assertEqual([a["hex"] for a in got], ["abc123"])
        finally:
            feeds.MERGE_WAIT_S, feeds.ask = old, real
            release.set()
            m.close()

    def test_tile_cache_is_kept_within_bounds(self):
        import os
        from cloudwall.gather import tiles
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            for i in range(10):
                p = Path(d, "layer", "12", str(i), "1.tile")
                p.parent.mkdir(parents=True)
                p.write_bytes(b"x" * 1000)
                os.utime(p, (now - i * 3600, now - i * 3600))
            stale = Path(d, "layer", "12", "old.tile")
            stale.write_bytes(b"x")
            os.utime(stale, (now - 3 * tiles.MAX_AGE,) * 2)
            Path(d, "layer", "half.tmp").write_bytes(b"x")
            removed, kept = tiles.sweep(d, 5000, now)
            self.assertLessEqual(kept, 4500)
            left = sorted(int(p.parent.name) for p in Path(d).rglob("*.tile"))
            self.assertEqual(left, list(range(len(left))))
            self.assertFalse(stale.exists() or Path(d, "layer", "half.tmp").exists())
            self.assertFalse(Path(d, "layer", "12", "9").exists())

    def test_restrictions_the_faa_dropped_are_forgotten(self):
        from cloudwall.gather.tfr import TFRs
        feature = {"properties": {"NOTAM_KEY": "6/1111-1-FDC-F"}}
        t = TFRs(fetch_json=lambda url, timeout=0: {"features": [feature]})
        t.details = {"6/1111": ("x", {}), "6/2222": ("y", {})}
        t.fetch()
        self.assertEqual(list(t.details), ["6/1111"])

    def test_a_removed_place_lets_go_of_its_file(self):
        from cloudwall.app.place import Place
        [pc] = placing.places(config.load())
        store = Store(":memory:")
        place = Place(pc, store, demo.Demo(), demo=True)
        closed = []
        store.close = lambda: closed.append(True)
        place.retire()
        for _ in range(50):
            if closed:
                break
            time.sleep(0.05)
        self.assertEqual(closed, [True])


class PlaceListUnsavedTest(unittest.TestCase):
    """A place added or removed from a screen is changed on disk first: if places.json can't be written, nothing changes."""

    def setUp(self):
        from cloudwall.app.place import Places
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.saved = Path(d.name) / "places.json"
        self.made = []

        class Place:
            def __init__(me, pc):
                me.id, me.name, me.cfg, me.added, me.started, me.retired = pc["place"]["id"], pc["place"]["name"], pc, False, 0, 0

            def start(me):
                me.started += 1

            def retire(me):
                me.retired += 1

        def make(pc):
            self.made.append(Place(pc))
            return self.made[-1]
        cfg = config.load()
        self.places = Places(cfg, make, self.saved)
        for pc in placing.places(cfg):
            self.places.add_config(pc)
        self.places.add({"name": "Cabin", "lat": 44.06, "lon": -121.31, "airport": "auto"})

    def full(self):
        import errno
        from cloudwall.app.place import Places
        return mock.patch.object(Places, "_save", side_effect=OSError(errno.ENOSPC, "No space left on device"))

    def test_adding(self):
        with self.full(), self.assertRaisesRegex(ValueError, r"^Couldn't save the list of places \(No space left on device\): nothing changed\.$"):
            self.places.add({"name": "Florida", "lat": 27.9, "lon": -82.5, "airport": "auto"})
        self.assertEqual([p.id for p in self.places], ["home", "cabin"])
        self.assertEqual(list(self.places.added), ["cabin"])
        florida = self.made[-1]
        self.assertEqual((florida.id, florida.started, florida.retired), ("florida", 0, 1))      # its new logbook let go
        self.places.add({"name": "Ohio", "lat": 40.0, "lon": -83.0, "airport": "auto"})
        self.assertEqual([e["id"] for e in json.loads(self.saved.read_text())], ["cabin", "ohio"])

    def test_removing(self):
        cabin = self.places["cabin"]
        with self.full(), self.assertRaisesRegex(ValueError, "nothing changed"):
            self.places.remove("cabin")
        self.assertEqual([p.id for p in self.places], ["home", "cabin"])
        self.assertEqual(cabin.retired, 0)
        self.places.remove("cabin")
        self.assertEqual((json.loads(self.saved.read_text()), cabin.retired), ([], 1))


class RunwaysGivenTest(unittest.TestCase):
    """Runways written into the settings by hand are checked when the file is read, not by every update."""

    def test_each_runway_needs_a_name_with_two_ends(self):
        home = {"lat": 45.6, "lon": -122.5}
        good = {"name": "10L/28R", "ends": [[45.5946, -122.6082], [45.5809, -122.5776]]}
        for what, ways in (("a plain name", ["10L/28R"]), ("no ends", [{"name": "10L/28R"}]),
                           ("one end", [{"name": "10L/28R", "ends": [[45.59, -122.6]]}]),
                           ("no slash", [{"name": "10", "ends": good["ends"]}]), ("not a list", "10L/28R")):
            with self.assertRaisesRegex(ValueError, r'\[airport\] KPDX: each runway is written \{name = "10L/28R", ends', msg=what):
                placing.complete_airport({"icao": "KPDX", "runways": ways}, home, 15)
        self.assertEqual(placing.complete_airport({"icao": "KPDX", "runways": [good]}, home, 15)["runways"], [good])
        with self.assertRaisesRegex(ValueError, r"\[\[airport.others\]\] W99: each runway"):
            placing.complete_airport({"icao": "KPDX", "others": [{"code": "W99", "runways": [{"name": "09/27"}]}]}, home, 15)

    def test_a_file_with_one_wrong_starts_on_the_last_that_did(self):
        from cloudwall.app import main as M
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.toml"
            p.write_text('[home]\nlat = 45.6\nlon = -122.5\n[airport]\nicao = "KPDX"\n')
            M.keep_good(str(p))
            p.write_text(p.read_text() + 'runways = [{name = "10L/28R", ends = [[45.59, -122.6]]}]\n')
            with self.assertLogs("cloudwall", "ERROR"):
                cfg, from_good = M.load_settings(str(p))
        self.assertTrue(from_good)
        self.assertEqual(len(placing.places(cfg)[0]["airport"]["runways"]), 3)


if __name__ == "__main__":
    unittest.main()
