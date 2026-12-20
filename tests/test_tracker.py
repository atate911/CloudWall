import datetime
import json
import math
import time
import unittest
import zoneinfo
from unittest import mock
from pathlib import Path

from cloudwall.core import config, geo
from cloudwall.gather import demo, feeds
from cloudwall.gather.enrich import Enricher
from cloudwall.memory.logbook import ordinal
from cloudwall.memory.store import Store
from cloudwall.memory.tracks import Tracks
from cloudwall.picture import situation
from cloudwall.picture.tracker import Tracker

import support
from support import AUS, PDX, SFO, StubEnricher, approach, plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # keeps tests off the network


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.enricher = StubEnricher()
        self.t = Tracker(config.load(), self.store, self.enricher)

    def test_hero_logging_and_badges(self):
        self.t.update([plane("a1", "ASA512", 1.0), plane("a2", "UAL99", 9.0)], "test")
        s = self.t.snapshot()
        self.assertEqual(s["hero"]["hex"], "a1")
        self.assertEqual(s["hero"]["badges"], ["NEW TYPE", "NEW AIRLINE"])
        self.assertEqual(s["today"], 1)
        self.t.update([plane("a1", "ASA512", 0.4)], "test")
        self.assertEqual(self.store.count("1"), 1)
        self.assertAlmostEqual(self.store.query("SELECT min_dist_nm FROM sightings")[0]["min_dist_nm"], 0.4, 1)
        self.t.logbook.active.clear()
        with self.store.db:
            self.store.db.execute("UPDATE sightings SET ts = ts - 3600, last_ts = last_ts - 3600")
        self.t.update([plane("a1", "ASA777", 1.0)], "test")
        self.assertEqual(self.t.snapshot()["hero"]["badges"], ["2nd VISIT"])

    def test_a_flyover_is_logged_where_it_was_closest(self):
        home = config.DEFAULTS["home"]
        self.t.update([plane("a1", "ASA512", 1.0)], "test")
        self.t.update([plane("a1", "ASA512", 0.4, track=275, vrate=-900, gs=165)], "test")
        self.t.update([plane("a1", "ASA512", 0.9, track=260, vrate=-600)], "test")
        [row] = self.store.query("SELECT min_dist_nm, lat, lon, track, vrate, gs FROM sightings")
        self.assertEqual((row["min_dist_nm"], row["track"], row["vrate"], row["gs"]), (0.4, 275, -900, 165))
        self.assertAlmostEqual(row["lat"], home["lat"] + 0.4 / 60, places=4)
        self.assertAlmostEqual(row["lon"], home["lon"], places=4)
        self.assertEqual(self.store.logbook(time.strftime("%Y-%m-%d"))["recent"][0]["track"], 275)

    def test_an_older_logbook_gains_the_new_columns(self):
        import sqlite3
        import tempfile
        path = str(Path(tempfile.mkdtemp()) / "old.db")
        db = sqlite3.connect(path)
        db.executescript("""CREATE TABLE sightings(id INTEGER PRIMARY KEY, ts REAL, day TEXT, hex TEXT, callsign TEXT,
            flight TEXT, reg TEXT, type TEXT, type_name TEXT, airline_icao TEXT, airline TEXT, origin TEXT, dest TEXT,
            origin_nm REAL, min_dist_nm REAL, alt_ft INTEGER, gs REAL, badges TEXT);
            INSERT INTO sightings(ts, day, hex, min_dist_nm, alt_ft, badges) VALUES(1, '2026-01-01', 'a1', 0.5, 3000, '[]');""")
        db.commit()
        db.close()
        store = Store(path)
        self.addCleanup(store.close)
        [old] = store.query("SELECT * FROM sightings")
        self.assertEqual((old["min_dist_nm"], old["lat"], old["track"], old["photo_by"]), (0.5, None, None, None))
        Tracker(config.load(), store, StubEnricher()).update([plane("a2", "ASA512", 1.0)], "test")
        self.assertEqual(store.query("SELECT track FROM sightings WHERE hex='a2'")[0]["track"], 280)

    def test_restart_does_not_double_count(self):
        self.t.update([plane("a1", "ASA512", 1.0)], "test")
        restarted = Tracker(config.load(), self.store, self.enricher)
        restarted.update([plane("a1", "ASA512", 0.6)], "test")
        self.assertEqual(self.store.count("1"), 1)
        self.assertEqual(restarted.snapshot()["hero"]["badges"], ["NEW TYPE", "NEW AIRLINE"])
        self.assertAlmostEqual(self.store.query("SELECT min_dist_nm FROM sightings")[0]["min_dist_nm"], 0.6, 1)

    def test_no_hero_when_nothing_overhead(self):
        self.t.update([plane("a2", "UAL99", 9.0, track=180)], "test")
        s = self.t.snapshot()
        self.assertIsNone(s["hero"])
        self.assertEqual(s["next"]["hex"], "a2")
        self.t.update([plane("g1", "ASA1", 0.1, alt=0, on_ground=True)], "test")
        self.assertIsNone(self.t.snapshot()["hero"])

    def test_taxiing_aircraft_is_not_overhead(self):
        # a real feed report for a taxiing Cessna
        taxi = plane("t1", "N733NV", 1.2, alt=-100, typ="C172", gs=13, category="A1")
        heli = plane("h1", "LIFE3", 1.0, alt=400, typ="EC35", gs=25, category="A7")
        self.t.update([taxi, heli], "test")
        s = self.t.snapshot()
        ac = {a["hex"]: a for a in s["aircraft"]}
        self.assertTrue(ac["t1"]["on_ground"])
        self.assertFalse(ac["h1"]["on_ground"])
        self.assertEqual(s["hero"]["hex"], "h1")
        self.assertEqual(self.store.count("hex='t1'"), 0)

    def test_low_on_the_horizon_is_not_overhead(self):
        self.t.update([plane("a1", "ASA1", 3.4, alt=300)], "test")   # ~1 degree up
        self.assertIsNone(self.t.snapshot()["hero"])

    def test_hysteresis_and_pin(self):
        self.t.update([plane("a1", "ASA1", 1.0), plane("a2", "ASA2", -1.2)], "test")
        self.assertEqual(self.t.snapshot()["hero"]["hex"], "a1")
        self.t.update([plane("a1", "ASA1", 1.0), plane("a2", "ASA2", -0.9)], "test")
        self.assertEqual(self.t.snapshot()["hero"]["hex"], "a1")
        self.t.want_pin("a2")
        self.t.update([plane("a1", "ASA1", 1.0), plane("a2", "ASA2", -3.0)], "test")
        s = self.t.snapshot("a2")
        self.assertEqual((s["hero"]["hex"], s["pinned"], s["overhead"]), ("a2", "a2", "a1"))
        s = self.t.snapshot()
        self.assertEqual((s["hero"]["hex"], s["pinned"], s["overhead"]), ("a1", None, "a1"))

    def test_screens_follow_flights_of_their_own(self):
        # only the nearest ten are looked up unasked
        planes = lambda: [plane(f"b{i}", f"ASA{i}", 2.0 + i) for i in range(12)]
        self.t.update(planes(), "test")
        self.assertNotIn("seats", self.t.snapshot()["aircraft"][-1])
        self.t.want_pin("b11")
        self.t.update(planes(), "test")
        s = self.t.snapshot("b11")
        self.assertEqual(s["hero"]["hex"], "b11")
        self.assertIn("seats", s["hero"])
        self.t.pins["b11"] -= 60
        self.t.update(planes(), "test")
        self.assertEqual(self.t.pins, {})
        self.assertIsNone(self.t.snapshot("gone")["pinned"])
        self.t.want_pin("<script>")
        self.assertEqual(self.t.pins, {})

    def test_route_backfill_and_implausible_route(self):
        apt = lambda code, ll: {"iata": code, "city": code, "name": code, "lat": ll[0], "lon": ll[1]}
        self.t.update([plane("a1", "ASA512", 1.0), plane("a3", "ASA9", 2.0)], "test")
        self.enricher.routes["ASA512"] = {"flight": "AS512", "airline": "Alaska Airlines",
                                          "origin": apt("SFO", SFO), "dest": apt("PDX", PDX)}
        self.enricher.routes["ASA9"] = {"flight": "AS9", "airline": "Alaska Airlines",
                                        "origin": apt("SFO", SFO), "dest": apt("AUS", AUS)}
        self.t.update([plane("a1", "ASA512", 0.9), plane("a3", "ASA9", 2.0)], "test")
        # low over PDX on a route merely passing nearby: not believable
        self.enricher.routes["ASA637"] = {"flight": "AS637", "airline": "Alaska Airlines",
                                          "origin": apt("SFO", SFO), "dest": apt("SEA", (47.449, -122.309))}
        self.t.update([plane("a1", "ASA512", 0.9), plane("a3", "ASA9", 2.0),
                       plane("a4", "ASA637", 6.0, alt=1050)], "test")
        ac = {a["hex"]: a for a in self.t.snapshot()["aircraft"]}
        self.assertFalse(ac["a4"]["route"]["plausible"])
        self.assertEqual(ac["a1"]["local"], "arriving")
        self.assertFalse(ac["a3"]["route"]["plausible"])
        rows = {r["hex"]: r for r in self.store.query("SELECT * FROM sightings")}
        self.assertEqual((rows["a1"]["origin"], rows["a1"]["dest"]), ("SFO", "PDX"))
        self.assertIsNone(rows["a3"]["origin"])
        self.assertEqual(self.store.logbook(self.t.logbook.day(time.time()))["records_today"]["furthest_origin"]["origin"], "SFO")

    def test_infers_arrival_when_route_is_wrong(self):
        ap = self.t.cfg["airport"]
        wrong = {"flight": "AS1363", "airline": "Alaska Airlines",
                 "origin": {"iata": "LAX", "city": "Los Angeles", "lat": 33.94, "lon": -118.41},
                 "dest": {"iata": "PVR", "city": "Puerto Vallarta", "lat": 20.68, "lon": -105.25}}
        self.enricher.routes["ASA1363"] = wrong
        arr = plane("a1", "ASA1363", 0, alt=1550, track=110, vrate=-896)
        arr["lat"], arr["lon"] = ap["lat"] + 0.01, ap["lon"] - 0.12
        dep = plane("a2", "ASA2", 0, alt=2500, track=110, vrate=2000)
        dep["lat"], dep["lon"] = ap["lat"] - 0.02, ap["lon"] + 0.12
        over = plane("a3", "UAL9", 0, alt=3000, track=90, vrate=-800)
        over["lat"], over["lon"] = ap["lat"] - 0.15, ap["lon"] + 0.05
        self.t.update([arr, dep, over], "test")
        ac = {a["hex"]: a for a in self.t.snapshot()["aircraft"]}
        self.assertFalse(ac["a1"]["route"]["plausible"])
        self.assertEqual((ac["a1"]["local"], ac["a1"]["local_inferred"]), ("arriving", True))
        self.assertEqual(ac["a2"]["local"], "departing")
        self.assertIsNone(ac["a3"]["local"])

    def test_flow_and_emergency(self):
        for out in (4, 3.8):                                # seen on final twice
            self.t.update([approach(self.t.cfg["airport"], "28R", out, hexid="a1", squawk="7700")], "test")
        s = self.t.snapshot()
        self.assertEqual(s["flow"]["dir"], "west")
        self.assertEqual(s["aircraft"][0]["emergency"], "EMERGENCY 7700")

    def test_traffic_picture(self):
        ap = self.t.cfg["airport"]
        def east_of_pdx(p, nm, north=0.0):
            p["lat"], p["lon"] = ap["lat"] + north / 60, ap["lon"] + nm / (60 * math.cos(math.radians(ap["lat"])))
            return p
        near = approach(ap, "28R", 4, hexid="a1", alt=1500, gs=150)
        far = approach(ap, "28L", 9, hexid="a2", callsign="ASA2", alt=3500, gs=170)
        dep = east_of_pdx(plane("a3", "ASA3", 0, alt=2500, track=280, vrate=2000), -4)
        high = east_of_pdx(plane("a4", "ASA4", 0, alt=36000, track=165, vrate=0, gs=450), 3, north=6)
        cub = east_of_pdx(plane("a5", "N123", 0, alt=1800, typ="C172", category="A1", squawk="1200",
                                track=40, vrate=0, gs=90), 2, north=8)
        balloon = east_of_pdx(plane("a6", "N9B", 0, alt=1200, typ="BALL", category="B2", squawk="1200",
                                    track=60, vrate=0, gs=6), 12, north=1)
        self.t.update([far, near, dep, high, cub, balloon], "test")
        self.assertEqual(self.t.flow["runways"], "28L / 28R")
        ac = {a["hex"]: a for a in self.t.snapshot()["aircraft"]}
        self.assertEqual({h: a["activity"] for h, a in ac.items()},
                         {"a1": "arr", "a2": "arr", "a3": "dep", "a4": "pass", "a5": "loc", "a6": "loc"})
        self.assertEqual((ac["a1"]["seq"], ac["a2"]["seq"]), (1, 2))
        self.assertIn(ac["a1"]["rwy"], ("28L", "28R"))
        self.assertIsNone(ac["a1"]["gap_s"])
        self.assertEqual(ac["a2"]["gap_s"], ac["a2"]["lands_s"] - ac["a1"]["lands_s"])
        self.assertTrue(60 < ac["a1"]["lands_s"] < 150, ac["a1"]["lands_s"])      # 4 nm at about 130 kt
        self.assertAlmostEqual(ac["a1"]["landing_est"], time.time() + ac["a1"]["lands_s"], delta=5)
        self.assertEqual(ac["a6"].get("notable"), "unusual")
        self.assertNotIn("notable", ac["a1"])
        self.t.update([dict(far, lat=far["lat"] + 0.001), dict(near), dep, high, cub, balloon], "test")
        tail = {a["hex"]: a for a in self.t.snapshot()["aircraft"]}["a2"]["tail"]
        self.assertEqual(len(tail), 2)
        self.assertAlmostEqual(tail[-1][0], round(far["lat"] + 0.001, 4))
        self.assertEqual(tail[-1][2], far["alt"])

    def test_ordinal(self):
        self.assertEqual([ordinal(n) for n in (1, 2, 3, 4, 11, 12, 21)],
                         ["1st", "2nd", "3rd", "4th", "11th", "12th", "21st"])


class TracksTest(unittest.TestCase):
    def test_heat_lines_are_simplified_and_split_at_gaps(self):
        from cloudwall.memory.tracks import _simplified
        bent = [(0, 0), (1, 0.001), (2, 0), (2, 1), (2, 2)]
        self.assertEqual(_simplified(bent), [(0, 0), (2, 0), (2, 2)])
        t = Tracks(15, Store(":memory:"))
        pos = lambda north: [{"hex": "a1", "lat": 45, "lon": -122, "dist": north, "brg": 0}]
        t.remember(pos(5.0), 1000); t.remember(pos(4.0), 1005)
        t.remember(pos(3.0), 1200)
        t.remember(pos(2.0), 1205)
        self.assertEqual(t.heatmap()["paths"], [[0, 500, 0, 400], [0, 300, 0, 200]])
        t.remember([], 1210)
        self.assertEqual(len(t.heatmap()["paths"]), 2)
        self.assertEqual(t.heatmap()["aircraft"], 1)

    def test_trails_heatmap_and_photo(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, StubEnricher())
        for north in (3.0, 2.0, 1.0):
            t.update([plane("a1", "ASA1", north), plane("g1", "ASA2", 0.5, alt=0, on_ground=True)], "test")
        trail = list(t.tracks.trails["a1"])
        self.assertEqual(len(trail), 3)
        self.assertGreater(trail[0][0], trail[-1][0])
        heat = t.heatmap()
        self.assertEqual(heat["aircraft"], 1)
        self.assertEqual(heat["paths"], [[0, 300, 0, 100]])           # 3 nm to 1 nm due north: straight, so two points
        for _ in range(3):
            t.update([plane("a1", "ASA1", 1.0)], "test")
        self.assertEqual(t.heatmap()["paths"], [[0, 300, 0, 100]])
        t.update([], "test")
        self.assertEqual(t.tracks.trails, {})
        self.assertIn("photo", {r["name"] for r in store.db.execute("PRAGMA table_info(sightings)")})


class RadarRangeTest(unittest.TestCase):
    def test_longer_range_is_for_the_radar_alone(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, StubEnricher())
        self.assertEqual(t.ranges(), [15, 20, 30])
        self.assertEqual(t.fetch_radius(), 30)                        # the heatmap's twice the radius
        t.want_range(45)
        self.assertEqual(t.fetch_radius(), 30)
        t.want_range(30)
        self.assertEqual(t.fetch_radius(), 30)
        for north in (25.0, 24.0):
            t.update([plane("a1", "ASA1", 2.0), plane("f1", "FAR1", north)], "test")
        s = t.snapshot()
        self.assertEqual([a["hex"] for a in s["aircraft"]], ["a1"])
        self.assertEqual([a["hex"] for a in s["beyond"]], ["f1"])
        self.assertEqual(len(t.tracks.trails["f1"]), 2)
        self.assertNotIn("trail", s["beyond"][0])
        self.assertEqual((t.heatmap()["aircraft"], t.heatmap()["radius_nm"]), (2, 30))
        t.range_wanted[30] -= 120
        self.assertEqual(t.fetch_radius(), 30)

    def test_far_targets_are_named_as_near_ones(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        t.want_range(30)
        t.update([plane("a1", "ASA1", 2.0), plane("f1", "SWA4608", 25.0), plane("f2", "QXE2116", 24.0), plane("f3", "N160WC", 26.0)], "test")
        far = {a["hex"]: (a["ident"], a["flight_no"], a.get("airline")) for a in t.snapshot()["beyond"]}
        self.assertEqual(far["f1"], ("WN 4608", "WN4608", "Southwest Airlines"))
        self.assertEqual(far["f2"], ("AS 2116", "AS2116", "Alaska Airlines"))
        self.assertEqual(far["f3"], ("N160WC", None, None))

    def test_a_square_display_reaches_into_its_corners(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        t.want_range(20, square=True)
        self.assertEqual(t.fetch_radius(), 30)                        # corners 28.3 nm: within the heatmap's 30
        t.want_range(30)
        self.assertEqual(t.fetch_radius(), 30)
        t.want_range(30, square=True)
        self.assertEqual(t.fetch_radius(), 42.4)

    def test_the_map_view_reaches_into_its_corners(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        t.want_range(15, reach=2.02)
        self.assertEqual(t.fetch_radius(), 30.3)
        t.want_range(20, reach=9)                                     # capped at 3x
        self.assertEqual(t.fetch_radius(), 60)
        t.range_wanted.clear()
        t.want_range(15, reach=0.2)
        self.assertEqual(t.fetch_radius(), 30)                        # the heatmap's 30 nm anyway

    def test_data_blocks_get_wake_categories_and_history_spacing(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        t.update([dict(plane("a1", "ASA1", 2.0), type="B738"), dict(plane("c1", "N123", 3.0), type="C172"),
                  dict(plane("x1", "XXX1", 4.0), type="ZZZZ")], "test")
        cwt = {a["hex"]: a["cwt"] for a in t.snapshot()["aircraft"]}
        self.assertEqual(cwt, {"a1": "F", "c1": "I", "x1": None})
        self.assertEqual(t.snapshot()["trail_s"], t.cfg["tracking"]["poll_seconds"])
        t.updated_at -= 4.0
        t.update([plane("a1", "ASA1", 1.9)], "test")
        self.assertAlmostEqual(t.snapshot()["trail_s"], 4.0, delta=0.1)

    def test_far_targets_cant_be_pinned_and_go_stale(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        t.want_range(30)
        t.update([plane("a1", "ASA1", 2.0), plane("f1", "FAR1", 25.0)], "test")
        self.assertIsNone(t.snapshot("f1")["pinned"])
        self.assertEqual(t.snapshot("a1")["hero"]["hex"], "a1")
        t.update([plane("f1", "FAR1", 24.0)], "test")
        t.status["updated"] -= 120
        self.assertEqual(t.snapshot()["beyond"], [])

    def test_the_headline_says_when_no_flight_data_comes_rather_than_an_empty_sky(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        r = f"{t.cfg['tracking']['radius_nm']:g} nm"
        t.update([plane("a1", "ASA1", 2.0), plane("a2", "UAL2", 6.0)], "test")
        self.assertEqual(t.snapshot()["headline"], f"A quiet spell: two aircraft within {r}")
        t.update([plane(f"b{i}", f"DAL{i}", 1.0 + i) for i in range(6)], "test")
        self.assertEqual(t.snapshot()["headline"], f"6 aircraft within {r}")
        t.update([], "test")
        self.assertEqual(t.snapshot()["headline"], f"Nothing on the radar within {r}")       # a healthy, empty sky
        t.failed("adsb.fi", "timed out")
        t.status["updated"] -= 120
        self.assertEqual(t.snapshot()["headline"], "No flight data")
        em = {"hex": "a1", "ident": "AS 512", "emergency_code": "7700", "emergency_title": "Emergency"}
        self.assertEqual(situation.headline([em], [em], 15, {"ok": True, "source": "test"}), "AS 512 is squawking 7700: emergency")

    def test_demo_fills_a_longer_range(self):
        sim = demo.Demo()
        home = config.DEFAULTS["home"]
        sim.fetch(home["lat"], home["lon"], 30)
        sim.next_spawn = 0
        sim.fetch(home["lat"], home["lon"], 30)
        self.assertLessEqual(min(a["along"] for a in sim.active), -28)


class EmergencyTest(unittest.TestCase):
    def test_needs_two_updates_and_clears(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, StubEnricher())
        sq = lambda code, nm=6: [plane("e1", "ASA1", nm, squawk=code), plane("e2", "ASA2", 7)]
        t.update(sq("7700"), "test")
        self.assertEqual(t.snapshot()["emergency"], [])
        t.update(sq("7700", 5.9), "test")
        em = t.snapshot()["emergency"]
        self.assertEqual([(a["hex"], a["emergency_code"], a["emergency_title"]) for a in em], [("e1", "7700", "Emergency")])
        t.update(sq("1234"), "test")
        self.assertEqual(t.snapshot()["emergency"], [])

    def test_transponder_status_counts(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        for nm in (6, 5.9):
            t.update([plane("e1", "N123", nm, emergency_status="nordo")], "test")
        self.assertEqual(t.snapshot()["emergency"][0]["emergency_code"], "7600")
        self.assertEqual(t.snapshot()["aircraft"][0]["spc"], "7600")
        t.update([plane("a1", "ASA1", 6)], "test")
        self.assertNotIn("spc", t.snapshot()["aircraft"][0])


class FastAndLowTest(unittest.TestCase):
    def setUp(self):
        self.t = Tracker(config.load(), Store(":memory:"), StubEnricher())

    def icons(self, *planes, now=None):
        if now is not None:
            with mock.patch("cloudwall.picture.tracker.time.time", return_value=now):
                self.t.update(list(planes), "test")
        else:
            self.t.update(list(planes), "test")
        return {a["hex"]: a.get("icon") for a in self.t.snapshot()["aircraft"]}

    def test_an_unknown_aircraft_too_fast_below_10000_feet_is_taken_for_a_fighter(self):
        bare = dict(typ=None, category=None)
        got = self.icons(plane("f1", "VIPER11", 4, alt=3000, gs=420, **bare),
                         plane("f2", "N123AB", 5, alt=3000, gs=300, **bare),            # wind allowance
                         plane("f3", "N456CD", 6, alt=9000, gs=350, **bare),            # 250 KIAS is ~295 KTAS at 9,000 ft
                         plane("f4", "N789EF", 7, alt=14000, gs=480, **bare),           # no limit above 10,000 ft
                         plane("f5", "ASA512", 8, alt=3000, gs=420, **bare),            # airline callsign
                         plane("f6", "N111GH", 9, alt=3000, gs=420, typ="C172"),
                         plane("f7", "N222IJ", 3, alt=3000, gs=420, typ=None, category="A1"),
                         plane("f8", "N333KL", 2, alt=3000, gs=420, typ=None, category="A0"))  # A0: "no information"
        self.assertEqual(got["f1"], "fighter")
        self.assertEqual(got["f8"], "fighter")
        for h, icon in [("f2", None), ("f3", None), ("f4", None), ("f5", None), ("f6", "light"), ("f7", "light")]:
            self.assertEqual(got[h], icon, h)
        f1 = next(a for a in self.t.snapshot()["aircraft"] if a["hex"] == "f1")
        self.assertEqual((f1["shape"], f1["known"]), ("fighter", False))

    def test_it_stays_a_fighter_as_it_slows_to_land(self):
        bare = dict(typ=None, category=None)
        now = time.time()
        self.assertEqual(self.icons(plane("f1", "VIPER11", 6, gs=450, **bare), now=now)["f1"], "fighter")
        self.assertEqual(self.icons(plane("f1", "VIPER11", 4, alt=1500, gs=160, **bare), now=now + 600)["f1"], "fighter")
        self.assertIsNone(self.icons(plane("f1", "VIPER11", 4, alt=1500, gs=160, **bare), now=now + 3600)["f1"])


class PathTest(unittest.TestCase):
    def test_the_whole_path_is_kept_compactly_with_its_altitude(self):
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        for i in range(40):
            t.update([plane("a1", "ASA1", 10 - i * 0.05, alt=8000 - i * 50)], "test")
        s = t.snapshot("a1")
        a = s["aircraft"][0]
        self.assertNotIn("path", a)
        self.assertNotIn("trail", a)
        self.assertEqual(s["hero"]["hex"], "a1")
        self.assertEqual(len(s["hero"]["trail"]), 30)
        path = [list(q) for q in s["hero"]["path"]]
        self.assertEqual(path[0], [round(t.home["lat"] + 10 / 60, 4), round(t.home["lon"], 4), 80])
        self.assertTrue(8 <= len(path) <= 14)                         # a point every 0.15 nm or 300 ft
        self.assertIn(path[-1][2], range(60, 63))                     # hundreds of ft: ~6,050 ft
        t.update([plane("a1", "ASA1", 8.0, alt=None)], "test")
        self.assertEqual(t.snapshot("a1")["hero"]["path"][-1][2], path[-1][2])
        t.update([plane("a1", "ASA1", 7.5), plane("b1", "ASA2", 9.0)], "test")
        s = t.snapshot("b1")
        self.assertEqual(len(s["hero"]["path"]), 1)
        self.assertEqual(len(s["hero"]["trail"]), 1)
        self.assertEqual([a.get("trail") for a in s["aircraft"]], [None, None])
        self.assertGreater(len(t.tracks.paths["a1"]), len(path))
        t.update([plane("b1", "ASA2", 5.0)], "test")
        self.assertNotIn("a1", t.tracks.paths)


class SmallFieldTest(unittest.TestCase):
    def test_light_aircraft_at_pearson(self):
        from cloudwall.reference import airports
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        vuo = airports.lookup("VUO")
        a = plane("g1", "N733NV", 0, alt=900, typ="C172", category="A1", vrate=-500, track=260)
        a.update(lat=vuo["lat"], lon=vuo["lon"] + 0.02)
        self.assertEqual(t.details.infer_local(a), "arriving")
        self.assertEqual(a["local_field"]["code"], "VUO")
        b = dict(a, callsign="ASA512", category="A3")
        b.pop("local_field")
        t.details.infer_local(b)
        self.assertNotIn("local_field", b)

    def test_light_aircraft_at_grove_field(self):
        from cloudwall.reference import airports
        t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        grove = airports.lookup("1W1")
        a = plane("g2", "N12345", 0, alt=1300, typ="C172", category="A1", vrate=-400, track=250)
        a.update(lat=grove["lat"], lon=grove["lon"] + 0.015)
        self.assertEqual(t.details.infer_local(a), "arriving")
        self.assertEqual(a["local_field"], {"code": "1W1", "name": "Grove Field", "city": "Camas"})


class FollowedThroughGapsTest(unittest.TestCase):
    def setUp(self):
        self.t = Tracker(config.load(), Store(":memory:"), StubEnricher())

    def test_a_followed_flight_is_carried_over_a_gap_in_the_feed(self):
        t = self.t
        far = plane("a2", "UAL1", 8.0)                                  # 280 at 180 kt: 0.5 nm in 10 s
        t.want_pin("a2")
        t.update([plane("a1", "ASA1", 6.0), far], "test")
        self.assertEqual(t.snapshot("a2")["pinned"], "a2")
        t.status["updated"] -= 10
        t.want_pin("a2")
        t.update([], "test")
        s = t.snapshot("a2")
        self.assertEqual((s["pinned"], s["hero"]["hex"], [a["hex"] for a in s["aircraft"]]), ("a2", "a2", ["a2"]))
        held = s["hero"]
        self.assertTrue(held["coasting"])
        self.assertLess(held["lon"], far["lon"])
        self.assertAlmostEqual(geo.haversine_nm(far["lat"], far["lon"], held["lat"], held["lon"]), 0.5, places=1)
        self.assertEqual(len(s["hero"]["path"]), 1)
        t.want_pin("a2")
        t.update([plane("a2", "UAL1", 8.0)], "test")
        self.assertNotIn("coasting", t.snapshot("a2")["hero"])
        # let go after 30 s unreported
        t.status["updated"] -= 10
        t.want_pin("a2")
        t.update([], "test")
        next(a for a in t.aircraft if a["hex"] == "a2")["coasting"] -= 40
        t.want_pin("a2")
        t.update([], "test")
        self.assertIsNone(t.snapshot("a2")["pinned"])

    def test_one_odd_record_doesnt_cost_the_update(self):
        odd = plane("bad", "XXX1", 2.0, gs="fast")
        with self.assertLogs("cloudwall.tracker", "WARNING"):
            self.t.update([odd, plane("a1", "ASA1", 1.0)], "test")
        self.assertEqual(([a["hex"] for a in self.t.aircraft], self.t.status["ok"]), (["a1"], True))
        n = feeds.normalise({"hex": "A1", "gs": "fast", "lat": "45.6", "lon": -122.5, "track": True, "dbFlags": None})
        self.assertEqual((n["gs"], n["lat"], n["track"], n["military"]), (None, None, None, False))

    def test_finished_flyovers_and_stale_runways_are_forgotten(self):
        t = self.t
        for out in (8, 7.6):
            t.update([plane("a1", "ASA1", 1.0), approach(t.cfg["airport"], "28R", out, hexid="f1")], "test")
        self.assertEqual((list(t.logbook.active), t.flow["dir"]), (["a1"], "west"))
        t.logbook.active["a1"]["ts"] -= 3600
        t.logbook.tidied, t.flow_at, t.finals = 0, t.flow_at - 3601, []
        t.update([], "test")
        self.assertEqual((t.logbook.active, t.flow), ({}, None))
        self.assertEqual([e["dir"] for e in t.flow_log], ["west", None])


class MedicalTest(unittest.TestCase):
    EMANUEL = {"code": "7OR5", "name": "Emanuel Hospital", "short": "Emanuel", "city": "Portland",
               "lat": 45.54348, "lon": -122.67087, "elevation_ft": 163}
    OHSU = {"code": "9OR6", "name": "Oregon Health Sciences University", "short": "OHSU", "city": "Portland",
            "lat": 45.49916, "lon": -122.68517, "elevation_ft": 621}

    def setUp(self):
        from cloudwall.picture import medical
        self.m = medical
        medical._said.clear()

    def heli(self, pad, nm, from_deg, **kw):
        """nm out from the pad on bearing from_deg, flying straight at it."""
        lat = pad["lat"] + nm * math.cos(math.radians(from_deg)) / 60
        lon = pad["lon"] + nm * math.sin(math.radians(from_deg)) / (60 * math.cos(math.radians(pad["lat"])))
        return dict({"hex": "h1", "callsign": "N123AB", "icon": "heli", "on_ground": False, "lat": lat, "lon": lon,
                     "track": (from_deg + 180) % 360, "gs": 120, "vrate": 0, "alt": 1500, "military": False}, **kw)

    def test_by_transponder_operator_or_callsign(self):
        yes = [{"emergency_status": "lifeguard"}, {"owner": "LIFE FLIGHT NETWORK LLC"}, {"owner_op": "Air Methods Corp"},
               {"callsign": "MERCY12"}, {"owner": "Legacy Emanuel Hospital"}, {"operated_by": "PHI Air Medical"}]
        no = [{"callsign": "REACH123"}, {"owner": "KGW News"}, {"callsign": "N123AB"},
              {"emergency_status": "lifeguard", "military": True}]      # said as military instead
        self.assertEqual([self.m.by_name(a) for a in yes], [True] * len(yes))
        self.assertEqual([self.m.by_name(a) for a in no], [False] * len(no))

    def test_heading_for_a_hospital(self):
        a = self.heli(self.EMANUEL, 6, 90)
        h = self.m.hospital(a, [self.EMANUEL, self.OHSU], medical=True)
        self.assertEqual((h["code"], h["state"], h["short"]), ("7OR5", "heading", "Emanuel"))
        self.assertAlmostEqual(h["eta_s"], 180, delta=5)
        self.assertIsNone(self.m.hospital(dict(a, hex="h2"), [self.EMANUEL, self.OHSU], medical=False))

    def test_two_helipads_on_its_line_say_nothing(self):
        # from 13 deg, OHSU lies beyond Emanuel on the same line
        a = self.heli(self.EMANUEL, 4, 13)
        self.assertIsNone(self.m.hospital(a, [self.EMANUEL, self.OHSU], medical=True))

    def test_landing_and_lifting_off_make_it_medical(self):
        landing = self.heli(self.EMANUEL, 0.8, 90, alt=600, vrate=-700)
        left = dict(self.heli(self.EMANUEL, 0.8, 270, alt=650, vrate=800), hex="h2", track=270)
        plain = dict(self.heli(self.EMANUEL, 9, 0, alt=1500), hex="h3", track=90)
        said = {}
        self.m.mark([landing, left, plain], [self.EMANUEL, self.OHSU], said)
        self.assertNotIn("medical", landing)                    # once could be chance
        self.assertNotIn("hospital", landing)
        self.m.mark([landing, left, plain], [self.EMANUEL, self.OHSU], said)
        self.assertEqual(self.m._said, {})                      # state is the caller's said, not the module's
        self.assertEqual((landing["hospital"]["state"], landing.get("medical")), ("landing", True))
        self.assertNotIn("seen", landing["hospital"])
        self.assertEqual((left["hospital"]["state"], left.get("medical")), ("left", True))
        self.assertNotIn("hospital", plain)
        self.assertNotIn("medical", plain)
        self.assertEqual(situation.notable(landing), "medical")

    def test_a_helicopter_descending_past_a_hospital_is_not_medical(self):
        news = self.heli(self.EMANUEL, 2.0, 90, alt=1100, vrate=-500, track=250)
        life = dict(news, hex="h2", callsign="LIFE3")
        said = {}
        for _ in range(3):
            self.m.mark([news, life], [self.EMANUEL], said)
        self.assertNotIn("medical", news)
        self.assertNotIn("hospital", news)
        self.assertEqual((life["medical"], life["hospital"]["state"]), (True, "landing"))

    def test_an_estimated_position_has_no_hospital(self):
        a = self.heli(self.EMANUEL, 0.8, 90, alt=600, vrate=-600)
        said = {}
        for _ in range(2):
            self.m.mark([a], [self.EMANUEL], said)
        self.assertEqual(a["hospital"]["state"], "landing")
        coasted = dict(a, coasting=time.time(), notable="medical", seq=2, lands_s=40)
        situation.describe([coasted], {"iata": "PDX", "helipads": [self.EMANUEL]}, None, said)
        self.assertNotIn("hospital", coasted)
        self.assertNotIn("seq", coasted)
        self.assertEqual((coasted["medical"], coasted["notable"]), (True, "medical"))
        gone = dict(a, medical=True, hospital=a["hospital"], vrate=0, alt=3000)
        self.m.mark([gone], [self.EMANUEL], said)
        self.assertNotIn("medical", gone)
        self.assertNotIn("hospital", gone)

    def test_one_odd_record_leaves_the_rest_marked(self):
        odd = dict(self.heli(self.EMANUEL, 1, 90), hex="h2", track="north")
        life = dict(self.heli(self.EMANUEL, 6, 90), callsign="LIFE3")
        with self.assertLogs("cloudwall.medical", "WARNING"):
            self.m.mark([odd, life], [self.EMANUEL], {})
        self.assertTrue(life["medical"])

    def test_the_logbook_gets_the_medical_badge(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, Enricher(store, demo=demo.Demo()))
        home = config.DEFAULTS["home"]
        over = {"hex": "ab1", "callsign": "LIFE3", "lat": home["lat"] + 0.004, "lon": home["lon"], "alt": 1500, "gs": 110,
                "track": 90, "vrate": 0, "category": "A7", "type": "EC35", "on_ground": False}
        late = dict(over, hex="ab2", callsign="N123AB", lon=home["lon"] + 0.004)
        t.update([dict(over), dict(late)], "test")
        by = {a["hex"]: a for a in t.snapshot()["aircraft"]}
        self.assertIn("MEDICAL", by["ab1"]["badges"])
        self.assertNotIn("MEDICAL", by["ab2"]["badges"])
        t.update([dict(over), dict(late, emergency_status="lifeguard")], "test")
        by = {a["hex"]: a for a in t.snapshot()["aircraft"]}
        self.assertIn("MEDICAL", by["ab2"]["badges"])
        rows = {r["hex"]: json.loads(r["badges"]) for r in store.query("SELECT hex, badges FROM sightings")}
        self.assertTrue("MEDICAL" in rows["ab1"] and "MEDICAL" in rows["ab2"], rows)

    def test_not_landing_on_a_helipad_up_a_hill(self):
        # 250 ft, below OHSU's 621 ft pad on its hill
        a = self.heli(self.OHSU, 2.0, 60, alt=250, vrate=-400)
        h = self.m.hospital(a, [self.OHSU], medical=True)
        self.assertNotEqual((h or {}).get("state"), "landing")

    def test_helipads_near_home(self):
        from cloudwall.reference import airports
        near = {p["code"]: p for p in airports.helipads_near(45.52, -122.68, 5)}
        self.assertEqual((near["9OR6"]["short"], near["7OR5"]["name"]), ("OHSU", "Emanuel Hospital"))
        self.assertTrue(all(isinstance(p["lat"], float) and isinstance(p["elevation_ft"], int) for p in near.values()))

    def test_names_tidied_from_the_faa(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_data", Path(__file__).resolve().parent.parent / "tools" / "build_data.py")
        bd = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bd)
        self.assertEqual([bd.tidy_name(n) for n in ("ST VINCENT HOSPITAL & MEDICAL CENTER", "OREGON HEALTH SCIENCES UNIVERSITY EMERG",
                                                       "GRINNELL RGNL MEDICAL CENTER", "ST JOSEPH'S HOSPITAL", "MEML HOSPITAL-THE WOODLANDS")],
                         ["St. Vincent Hospital & Medical Center", "Oregon Health Sciences University", "Grinnell Regional Medical Center",
                          "St. Joseph's Hospital", "Memorial Hospital-The Woodlands"])
        self.assertEqual([bd.short_name(n) for n in ("Emanuel Hospital", "Oregon Health Sciences University", "Doctors Memorial Hospital",
                                                        "Providence St. Vincent Medical Center")],
                         ["Emanuel", "OHSU", "Doctors Memorial", "Providence St. Vincent"])
        self.assertIsNone(bd.HOSPITAL.search("ROSE QUARTER"))
        self.assertTrue(bd.HOSPITAL.search("BAPTIST HLTH LEXINGTON") and bd.HOSPITAL.search("UPMC EAST"))

    def test_demo_air_ambulance(self):
        sim = demo.Demo()
        store = Store(":memory:")
        t = Tracker(config.load(), store, Enricher(store, demo=sim))
        home = config.DEFAULTS["home"]
        t.update(sim.fetch(home["lat"], home["lon"], 15), "demo")
        life = next(a for a in t.snapshot()["aircraft"] if a.get("callsign") == "LIFE3")
        self.assertEqual((life["medical"], life["notable"], life["hospital"]["state"]), (True, "medical", "heading"))
        self.assertGreater(life["hospital"]["eta_s"], 60)


class SeatsTest(unittest.TestCase):
    def test_airline_layout_then_type_then_cargo(self):
        from cloudwall.reference.seats import seats
        self.assertEqual(seats("ASA", "B39M"), {"n": 178, "lo": 178, "hi": 178, "basis": "airline"})
        self.assertEqual(seats("SKW", "E75L")["n"], 76)
        self.assertEqual(seats("XYZ", "B738")["basis"], "type")
        self.assertEqual(seats(None, "C172")["n"], 4)
        self.assertEqual(seats("FDX", "B763"), {"n": 0, "lo": 0, "hi": 0, "basis": "cargo"})
        self.assertIsNone(seats("ASA", None))
        self.assertIsNone(seats("RCH", "C17"))

    def test_logbook_totals_seats(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, StubEnricher())
        t.update([plane("a1", "ASA512", 0.5, typ="B39M"), plane("a2", "FDX12", 0.6, typ="B763"),
                  plane("a3", "N12345", 0.7, typ="ZZZZ")], "test")
        tot = store.logbook(t.logbook.day(time.time()))["seats_today"]
        self.assertEqual(tot, {"seats": 178, "known": 2, "flights": 3})
        self.assertEqual(t.snapshot()["seats_today"], 178)


class DisplayWordsTest(unittest.TestCase):
    def test_runways_in_words(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("needs node")
        util = Path(__file__).resolve().parent.parent / "cloudwall" / "web" / "js" / "util.js"
        script = ("const { runwayList, degF } = await import(process.argv[1]);"
                  'console.log(JSON.stringify([["28L / 28R", "27C / 27L / 27R / 28C", "08", ""].map(runwayList),'
                  " [12.2, 0, null, undefined].map(degF)]));")
        run = subprocess.run(["node", "--input-type=module", "-e", script, str(util)], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        runways, temperatures = json.loads(run.stdout)
        self.assertEqual(runways, ["28L and 28R", "27C, 27L, 27R and 28C", "08", ""])
        self.assertEqual(temperatures, ["54°F", "32°F", "–", "–"])


class PresentationDataTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.enricher = StubEnricher()
        self.t = Tracker(config.load(), self.store, self.enricher)

    def test_flight_number_and_partner_airline(self):
        from cloudwall.reference.airlines import flight_number
        self.assertEqual([flight_number(c) for c in ("ASA508", "SKW3108", "DAL0012", "N733NV")], ["AS508", "OO3108", "DL12", None])
        apt = lambda code, ll: {"iata": code, "city": code, "lat": ll[0], "lon": ll[1]}
        self.enricher.routes["SKW3108"] = {"flight": "AS3108", "airline": None, "source": "fr24", "painted_as": "ASA",
                                           "operating_as": "SKW", "origin": apt("PSP", (33.83, -116.51)), "dest": apt("PDX", PDX)}
        self.t.update([plane("a1", "SKW3108", 1.0, typ="E75L")], "test")
        a = self.t.snapshot()["hero"]
        self.assertEqual((a["flight_no"], a["airline"], a["operated_by"], a["airline_iata"]),
                         ("AS3108", "Alaska Airlines", "SkyWest Airlines", "AS"))
        self.assertGreater(a["route"]["eta_est"], time.time())

    def test_airline_name_agrees_with_logo_and_flight_number(self):
        apt = lambda code, ll: {"iata": code, "city": code, "lat": ll[0], "lon": ll[1]}
        # the route database gives the brand; logo and number are the operator's
        self.enricher.routes["SKW3486"] = {"flight": "DL3486", "airline": "Delta Connection", "airline_iata": "DL",
                                           "origin": apt("SEA", (47.45, -122.31)), "dest": apt("PDX", PDX)}
        # Horizon only flies as Alaska
        self.enricher.routes["QXE2162"] = {"flight": "QX2162", "airline": "Horizon Air", "airline_iata": "QX",
                                           "origin": apt("BOI", (43.56, -116.22)), "dest": apt("PDX", PDX)}
        self.t.update([plane("a1", "SKW3486", 1.0, typ="CRJ9"), plane("a2", "QXE2162", 3.0, typ="E75L")], "test")
        got = {a["hex"]: (a["flight_no"], a["airline"], a.get("operated_by"), a["airline_iata"]) for a in self.t.snapshot()["aircraft"]}
        self.assertEqual(got["a1"], ("OO3486", "SkyWest Airlines", None, "OO"))
        self.assertEqual(got["a2"], ("AS2162", "Alaska Airlines", "Horizon Air", "AS"))

    def test_general_aviation_from_how_it_flies_not_its_drawing(self):
        self.t.update([plane("g1", "N733NV", 1.0, typ="C172", category="A1"),        # under its registration
                       plane("g2", "GABCD", 1.5, typ="C172", reg="G-ABCD"),         # the same, abroad
                       plane("g3", None, 2.0, typ="EC35", category="A7"),           # no callsign
                       plane("g4", "ZZQ501", 2.5, typ="C56X", private_owner=True),  # a private owner
                       plane("o1", "LIFE3", 3.0, typ="EC35", category="A7"),        # an operator's own callsign
                       plane("o2", "ASA512", 3.5, typ="PC12"),                      # drawn as a light single, flown by an airline
                       plane("o3", None, 4.0, typ="C172", military=True),
                       plane("o4", None, 4.5, typ="B738")], "test")         # an airliner whose callsign hasn't come yet
        got = {a["hex"]: a["sector"] for a in self.t.snapshot()["aircraft"]}
        self.assertEqual(got, {"g1": "General aviation", "g2": "General aviation", "g3": "General aviation",
                               "g4": "General aviation", "o1": None, "o2": None, "o3": None, "o4": None})

    def test_only_a_flight_number_is_spaced(self):
        calls = {"f1": "ASA7123", "f2": "AAL0045", "r1": "N12345", "r2": "N7123", "r3": "JA8089", "r4": "A1234", "r5": "N751SP"}
        self.t.update([plane(h, c, 1.0 + i / 4) for i, (h, c) in enumerate(calls.items())]
                      + [plane("r6", None, 3.0, reg="N1234"), plane("r7", None, 3.2)], "test")
        got = {a["hex"]: a["ident"] for a in self.t.snapshot()["aircraft"]}
        self.assertEqual(got, {"f1": "AS 7123", "f2": "AA 45", "r1": "N12345", "r2": "N7123", "r3": "JA8089", "r4": "A1234",
                               "r5": "N751SP", "r6": "N1234", "r7": "R7"})

    def test_the_logbook_names_a_flight_as_the_card_does(self):
        apt = lambda code, ll: {"iata": code, "city": code, "lat": ll[0], "lon": ll[1]}
        self.enricher.routes["QXE2162"] = {"flight": "QX2162", "airline": "Horizon Air", "airline_iata": "QX",
                                           "origin": apt("BOI", (43.56, -116.22)), "dest": apt("PDX", PDX)}
        self.t.update([plane("a1", "QXE2162", 0.5, typ="E75L"), plane("g1", "N7123", 1.0, typ="C172")], "test")
        self.assertEqual(self.t.snapshot()["hero"]["ident"], "AS 2162")
        rows, _ = self.store.flyovers()
        self.assertEqual({r["hex"]: (r["flight"], r["ident"]) for r in rows}, {"a1": ("AS2162", "AS 2162"), "g1": (None, "N7123")})
        book = self.store.logbook(self.t.logbook.day(time.time()))
        self.assertEqual({r["ident"] for r in book["recent"]}, {"AS 2162", "N7123"})
        self.assertEqual(book["records_all"]["closest"]["ident"], "AS 2162")

    def test_brief_feed_outage_is_not_a_warning(self):
        self.t.update([plane("a1", "ASA1", 1.0)], "test")
        self.t.failed("test", "timeout")
        self.assertTrue(self.t.snapshot()["status"]["ok"])
        self.t.status["updated"] -= 40
        self.t.failed("test", "timeout")
        self.assertFalse(self.t.snapshot()["status"]["ok"])


class LiveFirstTest(unittest.TestCase):

    def setUp(self):
        import threading
        self.store = Store(":memory:")
        self.calls, self.gate = [], threading.Event()
        test = self

        class Provider:
            name, label, mode, general_aviation, enabled = "fake", "Fake24", "always", False, True
            def available(self): return True
            def status(self): return {"label": self.label}
            def route(self, callsign):
                test.calls.append(callsign)
                test.gate.wait(2)
                return {"flight": "AS1363", "airline": None, "source": "fake", "source_label": "Fake24",
                        "origin": {"iata": "SEA", "city": "Seattle", "lat": 47.449, "lon": -122.309},
                        "dest": {"iata": "PDX", "city": "Portland", "lat": PDX[0], "lon": PDX[1]},
                        "eta": None, "progress_percent": None}

        self.enricher = Enricher(self.store, live=Provider())
        for hexid in ("a1", "a2"):
            self.store.cache_put("aircraft", hexid, None)
        # a stale guess that looks geometrically fine
        self.store.cache_put("route", "ASA1363", {"flight": "AS1363", "airline": "Alaska Airlines",
            "origin": {"iata": "SFO", "city": "San Francisco", "lat": 37.62, "lon": -122.38},
            "dest": {"iata": "PDX", "city": "Portland", "lat": PDX[0], "lon": PDX[1]}})
        self.t = Tracker(config.load(), self.store, self.enricher)

    def wait_calls(self, n):
        for _ in range(100):
            if len(self.calls) >= n:
                return
            time.sleep(0.01)

    def test_looks_up_early_and_never_shows_the_stale_guess(self):
        # 7 min out, level, just inside the 15 nm radius
        inbound = plane("a1", "ASA1363", 14.0, track=180, gs=120, vrate=0)
        self.t.update([inbound], "test")
        self.wait_calls(1)
        self.assertEqual(self.calls, ["ASA1363"])
        a = self.t.snapshot()["aircraft"][0]
        self.assertTrue(a.get("route_pending"))
        self.assertNotIn("route", a)
        self.gate.set()
        for _ in range(100):
            self.t.update([inbound], "test")
            a = self.t.snapshot()["aircraft"][0]
            if a.get("route"):
                break
            time.sleep(0.01)
        self.assertEqual((a["route"]["origin"]["iata"], a["route"]["source"]), ("SEA", "fake"))
        self.assertEqual(a["route"]["airline"], "Alaska Airlines")
        self.t.update([inbound], "test")
        self.assertEqual(len(self.calls), 1)

    def test_no_lookup_for_traffic_not_heading_this_way(self):
        self.gate.set()
        self.t.update([plane("a2", "ASA1363", 9.0, track=90)], "test")
        time.sleep(0.1)
        self.assertEqual(self.calls, [])

    def test_lookup_for_a_flight_a_screen_follows(self):
        self.gate.set()
        self.t.want_pin("a2")
        self.t.update([plane("a2", "ASA1363", 9.0, track=90)], "test")
        self.wait_calls(1)
        self.assertEqual(self.calls, ["ASA1363"])


class WakeTest(unittest.TestCase):
    def test_categories(self):
        from cloudwall.reference import aircraft
        self.assertEqual([aircraft.wake(t) for t in ("A388", "B77W", "B738", "e75l", "C172")], ["A", "B", "F", "G", "I"])
        self.assertIsNone(aircraft.wake(None))
        self.assertIsNone(aircraft.wake("NOPE"))


def overhead(hexid="a1b2c3", dist=1.0, **kw):
    """What Logbook.record is given for an aircraft overhead, as the tracker has worked it out."""
    home = config.DEFAULTS["home"]
    return dict({"hex": hexid, "dist": dist, "alt": 3000, "lat": home["lat"] + dist / 60, "lon": home["lon"], "gs": 200,
                 "track": 90, "vrate": 0}, **kw)


class LateIdentityTest(unittest.TestCase):
    """A type, callsign or registration first known part way through a pass is kept, and never changed."""
    def setUp(self):
        from cloudwall.memory.logbook import Logbook
        self.store = Store(":memory:")
        self.lb = Logbook(self.store)

    def row(self, hexid="a1b2c3"):
        [r] = self.store.query("SELECT * FROM sightings WHERE hex=?", (hexid,))
        return dict(r, badges=json.loads(r["badges"]))

    def test_identity_that_arrives_late_is_saved_with_its_badges(self):
        self.lb.record(overhead(), 1000)
        self.assertEqual(self.row()["badges"], [])
        a = overhead(dist=0.9, type="B738", callsign="ASA123", reg="N123AK", type_name="Boeing 737-800")
        self.lb.record(a, 1005)
        r = self.row()
        self.assertEqual((r["type"], r["callsign"], r["airline_icao"], r["reg"], r["type_name"]),
                         ("B738", "ASA123", "ASA", "N123AK", "Boeing 737-800"))
        self.assertEqual(r["badges"], ["NEW TYPE", "NEW AIRLINE"])
        self.assertEqual(a["badges"], r["badges"])
        # later answers don't change what was kept
        self.lb.record(overhead(dist=0.8, type="B739", callsign="ASA9", reg="N999"), 1010)
        self.assertEqual((self.row()["type"], self.row()["callsign"], self.row()["reg"]), ("B738", "ASA123", "N123AK"))

    def test_identity_known_from_the_start_isnt_blanked(self):
        self.lb.record(overhead(type="B738", callsign="ASA123", reg="N123AK"), 1000)
        self.lb.record(overhead(dist=0.5, type_name="Boeing 737-800"), 1005)       # a later answer without them
        r = self.row()
        self.assertEqual((r["type"], r["callsign"], r["airline_icao"], r["reg"], r["min_dist_nm"]),
                         ("B738", "ASA123", "ASA", "N123AK", 0.5))

    def test_a_registration_after_the_name(self):
        self.lb.record(overhead(type="C172", type_name="Cessna 172"), 1000)
        self.lb.record(overhead(type="C172", type_name="Cessna 172", reg="N733NV"), 1005)
        self.assertEqual(self.row()["reg"], "N733NV")

    def test_new_type_and_airline_count_other_flyovers_only(self):
        self.lb.record(overhead("b1", type="B738", callsign="ASA1"), 900)
        self.lb.record(overhead(), 1000)
        self.lb.record(overhead(type="B738", callsign="ASA2"), 1005)
        self.assertEqual(self.row()["badges"], [])
        self.lb.record(overhead("c1"), 1000)
        self.lb.record(overhead("c1", type="B52", callsign="N123AB"), 1005)    # an airline's callsign only would say which
        self.assertEqual(self.row("c1")["badges"], ["RARE TYPE", "NEW TYPE"])
        self.assertIsNone(self.row("c1")["airline_icao"])

    def test_after_a_restart_what_was_kept_stays(self):
        from cloudwall.memory.logbook import Logbook
        self.lb.record(overhead(callsign="ASA123"), 1000)
        again = Logbook(self.store)                                           # the same file, fresh memory
        again.record(overhead(dist=0.8, callsign="N55", type="B738", reg="N1"), 1010)
        r = self.row()
        self.assertEqual((r["callsign"], r["type"], r["reg"], r["min_dist_nm"]), ("ASA123", "B738", "N1", 0.8))
        self.assertEqual(self.store.count("1"), 1)

    def test_old_entries_are_repaired_from_the_same_airframe(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = str(Path(d.name) / "old.db")
        s = Store(path)
        for ts, hexid, typ, reg in ((100, "a1", "B738", "N1"), (200, "a1", None, None), (300, "a1", "B739", None),
                                    (400, "a1", None, "N2"), (500, "b2", None, None)):
            s.add_sighting(ts=ts, day="2026-01-01", hex=hexid, type=typ, reg=reg, min_dist_nm=1, alt_ft=3000)
        with s.db:
            s.db.execute("PRAGMA user_version=2")                             # an older logbook
        s.close()
        s = Store(path)
        self.addCleanup(s.close)
        got = [(r["ts"], r["type"], r["reg"], r["callsign"]) for r in s.query("SELECT * FROM sightings ORDER BY ts")]
        self.assertEqual(got, [(100, "B738", "N1", None), (200, "B739", "N2", None), (300, "B739", "N2", None),
                               (400, "B739", "N2", None), (500, None, None, None)])


class EmergencyConfirmedTest(unittest.TestCase):
    """The badge, the chime and the panel all go by a code seen in two reports running, each a new fix."""
    def setUp(self):
        self.store = Store(":memory:")
        self.t = Tracker(config.load(), self.store, StubEnricher())

    def em(self, *planes):
        self.t.update(list(planes), "test")
        return [(a["hex"], a["emergency_code"]) for a in self.t.snapshot()["emergency"]]

    def badges(self, hexid="e1"):
        return json.loads(self.store.query("SELECT badges FROM sightings WHERE hex=?", (hexid,))[0]["badges"])

    def test_one_report_is_no_emergency(self):
        self.assertEqual(self.em(plane("e1", "ASA1", 1.0, squawk="7700")), [])
        self.assertEqual(self.badges(), ["NEW TYPE", "NEW AIRLINE"])
        self.assertEqual(self.em(plane("e1", "ASA1", 0.9)), [])
        self.assertEqual(self.badges(), ["NEW TYPE", "NEW AIRLINE"])

    def test_two_reports_are_and_it_goes_in_the_entry_already_started(self):
        self.em(plane("e1", "ASA1", 1.0, squawk="7700", military=True))
        self.assertEqual(self.badges(), ["MILITARY", "NEW TYPE", "NEW AIRLINE"])
        self.assertEqual(self.em(plane("e1", "ASA1", 0.9, squawk="7700", military=True)), [("e1", "7700")])
        self.assertEqual(self.badges(), ["EMERGENCY 7700", "MILITARY", "NEW TYPE", "NEW AIRLINE"])
        self.assertEqual(self.t.snapshot()["hero"]["badges"], self.badges())

    def test_the_same_fix_again_is_no_second_report(self):
        self.em(plane("e1", "ASA1", 1.0, squawk="7700"))
        self.assertEqual(self.em(plane("e1", "ASA1", 1.0, squawk="7700")), [])
        self.assertEqual(self.em(plane("e1", "ASA1", 0.9, squawk="7700")), [("e1", "7700")])

    def test_a_coasted_copy_is_no_second_report(self):
        t = self.t
        t.want_pin("e1")
        self.em(plane("e1", "ASA1", 8.0, squawk="7700"))
        t.status["updated"] -= 10                                       # ten seconds on, the feed leaves it out
        t.want_pin("e1")
        self.assertEqual(self.em(), [])
        self.assertTrue(t.snapshot("e1")["hero"]["coasting"])
        self.assertEqual(self.em(plane("e1", "ASA1", 8.0, squawk="7700")), [])
        t.want_pin("e1")
        self.assertEqual(self.em(plane("e1", "ASA1", 7.9, squawk="7700")), [("e1", "7700")])
        t.status["updated"] -= 10                                       # confirmed, it stays so while coasted
        t.want_pin("e1")
        self.assertEqual(self.em(), [("e1", "7700")])

    def test_a_change_of_code_starts_again(self):
        self.em(plane("e1", "ASA1", 1.0, squawk="7700"))
        self.assertEqual(self.em(plane("e1", "ASA1", 0.9, squawk="7600")), [])
        self.assertEqual(self.badges(), ["NEW TYPE", "NEW AIRLINE"])
        self.assertEqual(self.em(plane("e1", "ASA1", 0.8, squawk="7600")), [("e1", "7600")])
        self.assertEqual(self.badges(), ["RADIO FAIL 7600", "NEW TYPE", "NEW AIRLINE"])

    def test_badges_learned_late_go_where_they_would_have(self):
        from cloudwall.memory.logbook import with_badge
        self.assertEqual(with_badge(["EMERGENCY 7700", "MILITARY", "NEW TYPE", "2nd VISIT"], "MEDICAL"),
                         ["EMERGENCY 7700", "MILITARY", "MEDICAL", "NEW TYPE", "2nd VISIT"])
        self.assertEqual(with_badge(["MEDICAL", "3rd VISIT"], "RADIO FAIL 7600"), ["RADIO FAIL 7600", "MEDICAL", "3rd VISIT"])
        self.assertEqual(with_badge(["EMERGENCY 7700", "HEAVY"], "RADIO FAIL 7600"), ["EMERGENCY 7700", "RADIO FAIL 7600", "HEAVY"])
        self.assertEqual(with_badge(["NEW TYPE", "2nd VISIT"], "NEW AIRLINE"), ["NEW TYPE", "NEW AIRLINE", "2nd VISIT"])
        self.assertEqual(with_badge(["HEAVY"], "HEAVY"), ["HEAVY"])


class FlyoverPagesTest(unittest.TestCase):
    def test_flyovers_logged_at_the_same_time_are_each_reached_once(self):
        store = Store(":memory:")
        for i, ts in enumerate([100, 200, 200, 200, 200, 200, 300, 300, 400]):
            store.add_sighting(ts=ts, day="2026-01-01", hex=f"x{i}", min_dist_nm=1, alt_ft=3000)
        everyone = [r["id"] for r in store.query("SELECT id FROM sightings")]
        for limit in (1, 2, 3, 4, 50):
            got, last, more = [], None, True
            while more:
                rows, more = store.flyovers(*(last or (None, None)), limit=limit)
                got += [r["id"] for r in rows]
                last = (rows[-1]["ts"], rows[-1]["id"]) if rows else last
            self.assertEqual(sorted(got), sorted(everyone), limit)
            self.assertEqual(len(got), len(set(got)), limit)
        newest = store.logbook("2026-01-01")["recent"]
        self.assertEqual([(r["ts"], r["id"]) for r in newest], sorted([(r["ts"], r["id"]) for r in newest], reverse=True))
        rows, more = store.flyovers(200, limit=50)                          # before alone: only older ones
        self.assertEqual(([r["ts"] for r in rows], more), ([100], False))


class FailedWriteTest(unittest.TestCase):
    """A write that fails leaves the entry in memory as the file has it, so the next update tries again."""
    def setUp(self):
        self.store = Store(":memory:")
        self.t = Tracker(config.load(), self.store, StubEnricher())

    def failing(self, method):
        import sqlite3

        def boom(*a, **kw):
            raise sqlite3.OperationalError("disk I/O error")
        return mock.patch.object(self.store, method, boom)

    def test_a_failed_write_is_made_good_by_the_next(self):
        self.t.update([plane("a1", "ASA512", 1.0)], "test")
        with self.failing("update_sighting"):
            self.t.update([plane("a1", "ASA512", 0.2, desc="BOEING 737-800", photo="p.jpg")], "test")
        self.assertIn("disk I/O error", self.t.status["storage"])
        self.t.update([plane("a1", "ASA512", 0.3, desc="BOEING 737-800", photo="p.jpg")], "test")
        [row] = self.store.query("SELECT min_dist_nm, type_name, photo FROM sightings")
        self.assertEqual((row["min_dist_nm"], row["type_name"], row["photo"]), (0.3, "BOEING 737-800", "p.jpg"))
        self.assertIsNone(self.t.status["storage"])

    def test_one_failure_doesnt_cost_the_others(self):
        import sqlite3
        real = self.store.add_sighting

        def add(**f):
            if f["hex"] == "n1":
                raise sqlite3.OperationalError("database is locked")
            return real(**f)
        with mock.patch.object(self.store, "add_sighting", add):
            self.t.update([plane("n1", "ASA1", 0.5), plane("n2", "ASA2", 1.5)], "test")
        self.assertEqual([r["hex"] for r in self.store.query("SELECT hex FROM sightings")], ["n2"])
        self.assertEqual(self.t.snapshot()["today"], 1)
        self.t.update([plane("n1", "ASA1", 0.6), plane("n2", "ASA2", 1.6)], "test")
        self.assertEqual(self.store.count("1"), 2)


class EveryOverheadAircraftTest(unittest.TestCase):
    def test_more_than_ten_overhead_all_get_their_seats(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, StubEnricher())
        t.update([plane(f"c{i}", f"N{i}AB", 0.5 + i * 0.2, alt=1500, typ="C172", category="A1", desc="CESSNA 172", track=0)
                  for i in range(12)], "test")                          # flying away from the house
        rows = store.query("SELECT seats FROM sightings")
        self.assertEqual((len(rows), [r["seats"] for r in rows]), (12, [4] * 12))


class OneNamePerTypeTest(unittest.TestCase):
    def test_name_and_model_come_from_one_flyover_whatever_the_order(self):
        from cloudwall.operate import fleet
        a = {"type_name": "VANS RV-7A", "model": "Vans RV-7A"}
        b = {"type_name": "Vans RV-7", "model": "Bergstrom RV7"}
        day = time.strftime("%Y-%m-%d")
        for older, newer in ((a, b), (b, a)):
            store = Store(":memory:")
            store.add_sighting(ts=1000, day=day, hex="aa1", type="RV7", min_dist_nm=1, alt_ft=2000, **older)
            store.add_sighting(ts=2000, day=day, hex="aa2", type="RV7", min_dist_nm=1, alt_ft=2000, **newer)
            store.add_sighting(ts=3000, day=day, hex="aa3", type="RV7", min_dist_nm=1, alt_ft=2000)     # nothing known
            book = store.logbook(day)
            for kind in (book["types"], book["types_today"]):
                self.assertEqual([(t["type"], t["name"], t["model"], t["n"]) for t in kind],
                                 [("RV7", newer["type_name"], newer["model"], 3)])
            self.assertEqual(book["types"][0]["first"], 1000)
            self.assertEqual(fleet.export([("x.db", store.query(fleet.ROWS))])["seen"][0]["name"], newer["type_name"])


class RouteKeptTest(unittest.TestCase):
    """The first believable route stays, so it can't flap; the paid provider may correct a free one."""
    def setUp(self):
        from cloudwall.memory.logbook import Logbook
        self.store = Store(":memory:")
        self.lb = Logbook(self.store)
        self.ts = 1000

    def fly(self, flight, origin, dest, plausible=True, flown_nm=300.0, source=None):
        self.ts += 5
        route = {"flight": flight, "airline": "Alaska Airlines", "origin": {"iata": origin}, "dest": {"iata": dest},
                 "plausible": plausible, "flown_nm": flown_nm, "source": source}
        self.lb.record(overhead(route=route), self.ts)
        r = self.store.query("SELECT flight, origin, dest, origin_nm FROM sightings")[0]
        return r["flight"], r["origin"], r["dest"], r["origin_nm"]

    def test_free_then_paid(self):
        self.assertEqual(self.fly("AS1", "SFO", "PDX"), ("AS1", "SFO", "PDX", 300))
        self.assertEqual(self.fly("AS1", "SFO", "SEA"), ("AS1", "SFO", "PDX", 300))           # another free one: kept
        self.assertEqual(self.fly("AS1", "SFO", "AUS", plausible=False), ("AS1", "SFO", "PDX", 300))
        self.assertEqual(self.fly("AS1", "LAX", "PDX", flown_nm=700, source="fr24"), ("AS1", "LAX", "PDX", 700))
        self.assertEqual(self.fly("AS1", "SFO", "PDX"), ("AS1", "LAX", "PDX", 700))
        self.assertEqual(self.fly("AS1", "SJC", "PDX", source="fr24"), ("AS1", "LAX", "PDX", 700))

    def test_a_route_flown_under_another_number_is_the_same_route_after_a_restart(self):
        from cloudwall.memory.logbook import Logbook
        route = lambda nm: {"flight": "QX2162", "airline": "Horizon Air", "origin": {"iata": "SEA"}, "dest": {"iata": "PDX"},
                            "plausible": True, "flown_nm": nm, "source": None}
        self.lb.record(overhead(route=route(None), flight_no="AS2162"), 1000)
        Logbook(self.store).record(overhead(route=route(120.4), flight_no="AS2162"), 1005)      # the same file, fresh memory
        [r] = self.store.query("SELECT flight, origin, dest, origin_nm FROM sightings")
        self.assertEqual((r["flight"], r["origin"], r["dest"], r["origin_nm"]), ("AS2162", "SEA", "PDX", 120))

    def test_how_far_it_came_is_filled_in_once_known(self):
        self.assertEqual(self.fly("AS1", "SFO", "PDX", flown_nm=None, source="fr24"), ("AS1", "SFO", "PDX", None))
        self.assertEqual(self.fly("AS1", "SFO", "PDX", flown_nm=480.4, source="fr24"), ("AS1", "SFO", "PDX", 480))
        self.assertEqual(self.fly("AS1", "SFO", "PDX", flown_nm=470, source="fr24"), ("AS1", "SFO", "PDX", 480))


class BadRunwaysTest(unittest.TestCase):
    def test_runways_that_cant_be_read_dont_stop_the_update(self):
        store = Store(":memory:")
        t = Tracker(config.load(), store, StubEnricher())
        t.cfg["airport"]["runways"] = [{"name": "28L", "ends": [[45.59, -122.6]]}]
        with self.assertLogs("cloudwall.tracker", "WARNING"):
            t.update([plane("a1", "ASA1", 1.0)], "test")
        self.assertEqual((t.status["ok"], t.flow, store.count("1"), t.snapshot()["hero"]["hex"]), (True, None, 1, "a1"))


class QuietFeedTest(unittest.TestCase):
    """Positions that stop coming are not an empty sky: the board is cleared and says why."""
    def setUp(self):
        self.t = Tracker(config.load(), Store(":memory:"), StubEnricher())

    def test_a_feed_gone_quiet_without_failing(self):
        self.t.update([plane("a1", "ASA512", 1.0)], "test")
        self.t.status["updated"] -= 75                      # the poller stuck, nothing failed
        s = self.t.snapshot()
        self.assertEqual((s["aircraft"], s["hero"], s["next"]), ([], None, None))
        self.assertEqual((s["status"]["ok"], s["status"]["source"]), (False, "test"))
        self.assertRegex(s["status"]["error"], r"^no positions for 7\d s$")
        self.assertTrue(self.t.status["ok"])                # what the feed itself last did is kept as it was
        self.t.update([plane("a1", "ASA512", 1.0)], "test")
        self.assertEqual((self.t.snapshot()["status"]["ok"], self.t.snapshot()["status"]["error"]), (True, None))

    def test_a_failing_feed_keeps_its_own_error(self):
        self.t.update([plane("a1", "ASA512", 1.0)], "test")
        self.t.status["updated"] -= 90
        self.t.failed("test", "timed out")
        self.assertEqual((self.t.snapshot()["status"]["ok"], self.t.snapshot()["status"]["error"]), (False, "timed out"))

    def test_fresh_positions_and_none_yet(self):
        self.assertEqual((self.t.snapshot()["status"]["ok"], self.t.snapshot()["status"]["error"]), (False, None))
        self.t.update([], "test")                           # an empty sky, answered just now
        self.assertEqual((self.t.snapshot()["status"]["ok"], self.t.snapshot()["status"]["error"]), (True, None))


class PlaceCalendarTest(unittest.TestCase):
    """A place's days and hours are its own zone's, whatever this machine's is."""
    FL = "America/New_York"

    def setUp(self):
        support.host_zone(self, "America/Los_Angeles")

    def at(self, *when, tz=FL):
        return datetime.datetime(*when, tzinfo=zoneinfo.ZoneInfo(tz)).timestamp()

    def florida(self):
        cfg = config.load()
        cfg["home"] = dict(cfg["home"], lat=28.54, lon=-81.38)
        cfg["airport"] = {"icao": "KMCO"}
        return cfg

    def test_a_florida_flyover_after_midnight_on_a_pacific_host(self):
        from cloudwall.memory.logbook import Logbook
        store = Store(":memory:")
        lb = Tracker(self.florida(), store, StubEnricher()).logbook
        self.assertEqual(lb.tz, self.FL)
        ts = self.at(2026, 12, 13, 0, 30)
        self.assertEqual(time.strftime("%Y-%m-%d %H", time.localtime(ts)), "2026-12-12 21")      # this machine's
        lb.record(overhead(), ts)
        self.assertEqual(store.query("SELECT day FROM sightings")[0]["day"], "2026-12-13")
        book = store.logbook("2026-12-13", self.FL)
        self.assertEqual((book["today"], book["hours"]), (1, [{"hour": 0, "n": 1}]))
        with mock.patch("time.time", return_value=ts + 60):
            self.assertEqual(Logbook(store, self.FL).today()[0], 1)
        tracks = Tracks(15, store, tz=self.FL)
        tracks.remember([], ts)
        self.assertEqual(tracks.heat_day, "2026-12-13")

    def test_both_daylight_saving_changes(self):
        from cloudwall.memory.logbook import Logbook
        store = Store(":memory:")
        lb = Logbook(store, self.FL)
        utc = lambda *when: datetime.datetime(*when, tzinfo=datetime.timezone.utc).timestamp()
        spring = [self.at(2026, 3, 8, 0, 30), self.at(2026, 3, 8, 1, 30), self.at(2026, 3, 8, 3, 30)]    # no 2 AM
        fall = [utc(2026, 11, 1, 4, 30), utc(2026, 11, 1, 5, 30), utc(2026, 11, 1, 6, 30),               # 00:30, 1:30 twice
                self.at(2026, 11, 2, 0, 30)]
        for i, ts in enumerate(spring + fall):
            lb.record(overhead(f"a{i}"), ts)
        self.assertEqual(store.logbook("2026-03-08", self.FL)["hours"], [{"hour": 0, "n": 1}, {"hour": 1, "n": 1}, {"hour": 3, "n": 1}])
        self.assertEqual(store.logbook("2026-11-01", self.FL)["hours"], [{"hour": 0, "n": 1}, {"hour": 1, "n": 2}])
        self.assertEqual(store.logbook("2026-11-02", self.FL)["hours"], [{"hour": 0, "n": 1}])

    def test_days_logged_in_the_machines_zone_are_put_right_once_and_stay_put(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = str(Path(d.name) / "cloudwall.db")
        store = Store(path)
        ts = self.at(2026, 12, 13, 0, 30)
        store.add_sighting(ts=ts, day="2026-12-12", hex="a1", min_dist_nm=1, alt_ft=3000)       # an older logbook's day
        store.close()
        days = lambda s: [r["day"] for r in s.query("SELECT day FROM sightings ORDER BY ts")]
        store = Store(path)
        self.addCleanup(lambda: store.close())
        Tracker(self.florida(), store, StubEnricher())
        self.assertEqual(days(store), ["2026-12-13"])
        support.host_zone(self, "Asia/Tokyo")                                   # this machine's zone changes
        store.close()
        store = Store(path)
        t = Tracker(self.florida(), store, StubEnricher())
        self.assertEqual(days(store), ["2026-12-13"])
        t.logbook.record(overhead("b2"), self.at(2026, 12, 14, 0, 30))
        self.assertEqual(days(store), ["2026-12-13", "2026-12-14"])
        self.assertEqual(store.days_in("America/Chicago"), 2)                   # the place's own zone changes
        self.assertEqual(days(store), ["2026-12-12", "2026-12-13"])
        self.assertEqual(store.days_in("America/Chicago"), 0)


class LongPassRestartTest(unittest.TestCase):
    """The 30 minutes between flyovers run from the last time it was seen, across a restart too."""
    T0 = 1_000_000.0

    def visits(self, seen, restart_before=None):
        from cloudwall.memory.logbook import Logbook
        store = Store(":memory:")
        lb = Logbook(store)
        for s in seen:
            if s == restart_before:
                lb = Logbook(store)                                             # the same file, fresh memory
            lb.record(overhead(), self.T0 + s)
        return store.count("1")

    def test_a_long_pass_stays_one_flyover_after_a_restart(self):
        self.assertEqual(self.visits([0, 1200, 1900, 1901]), 1)
        self.assertEqual(self.visits([0, 1200, 1900, 1901], restart_before=1901), 1)

    def test_the_30_minute_boundary_is_the_same_with_and_without_a_restart(self):
        for gap, n in ((1800, 1), (1801, 2)):
            self.assertEqual(self.visits([0, gap]), n, gap)
            self.assertEqual(self.visits([0, gap], restart_before=gap), n, gap)
            self.assertEqual(self.visits([0, 1000, 1000 + gap], restart_before=1000 + gap), n, gap)

    def test_final_partial_minute_survives_departure_and_shutdown(self):
        for departed in (True, False):
            store = Store(":memory:")
            tracker = Tracker(config.load(), store, StubEnricher())
            for seconds, nm in [(0, 1.0), (55, 1.1)]:
                with mock.patch("time.time", return_value=self.T0 + seconds):
                    tracker.update([plane("e1", "ASA1", nm)], "test")
            if departed:
                with mock.patch("time.time", return_value=self.T0 + 59):
                    tracker.update([], "test")
            else:
                tracker.flush_logbook()
            self.assertEqual(store.query("SELECT last_ts FROM sightings")[0]["last_ts"], self.T0 + 55)
            with mock.patch("time.time", return_value=self.T0 + 1850):
                Tracker(config.load(), store, StubEnricher()).update([plane("e1", "ASA1", 1.2)], "test")
            self.assertEqual(store.count("1"), 1)

    def test_the_last_time_seen_is_written_once_a_minute(self):
        from cloudwall.memory.logbook import Logbook
        store = Store(":memory:")
        lb, writes = Logbook(store), []
        real = store.update_sighting
        store.update_sighting = lambda sid, **f: (writes.append(f), real(sid, **f))
        for s in range(0, 181, 5):
            lb.record(overhead(), self.T0 + s)
        self.assertEqual([w["last_ts"] - self.T0 for w in writes if "last_ts" in w], [60, 120, 180])
        self.assertEqual(store.query("SELECT last_ts FROM sightings")[0]["last_ts"], self.T0 + 180)


class LandingDirectionTest(unittest.TestCase):
    """PDX: 10L/28R and 10R/28L, 28 landing about 299° true. Times are as the tracker's updates give them."""
    def setUp(self):
        self.t = Tracker(config.load(), Store(":memory:"), StubEnricher())
        self.ap = self.t.cfg["airport"]
        self.now = 1_000_000.0

    def seen(self, planes, after_s=10):
        self.now += after_s
        self.t._update_flow(planes, self.now)
        return self.t.flow and (self.t.flow["dir"], self.t.flow["runways"])

    def west(self):
        self.seen([approach(self.ap, "28L", 6, hexid="w1"), approach(self.ap, "28R", 4, hexid="w2")])

    def test_an_arrival_on_final_on_two_updates(self):
        self.assertIsNone(self.seen([approach(self.ap, "28R", 6)]))           # one sighting isn't enough
        self.assertEqual(self.seen([approach(self.ap, "28R", 5.6)]), ("west", "28L / 28R"))
        self.assertEqual([e["dir"] for e in self.t.flow_log], ["west"])

    def test_a_fix_given_again_or_coasted_on_is_no_new_sighting(self):
        a = approach(self.ap, "28R", 6, hexid="w1")
        for _ in range(2):
            self.t.update([dict(a)], "test")                                # an answer held: the same fix twice
        self.assertIsNone(self.t.flow)
        self.t.want_pin("w1")
        self.t.update([], "test")                                           # followed, left out: coasted on
        self.assertIsNone(self.t.flow)
        self.t.update([approach(self.ap, "28R", 5.6, hexid="w1")], "test")
        self.assertEqual(self.t.flow["dir"], "west")

    def test_two_arrivals_on_parallel_runways_at_once(self):
        self.west()
        self.assertEqual(self.t.flow, {"dir": "west", "label": "West flow", "runways": "28L / 28R"})

    def test_traffic_flying_away_is_no_arrival(self):
        # 6 nm out on 28R's side, descending, but flying the other way: away from the field
        for out in (6, 6.4, 6.8):
            self.assertIsNone(self.seen([approach(self.ap, "28R", out, track=119)]))
        # past 10L's threshold, the way it lands: going away too
        for out in (-4, -4.4):
            self.assertIsNone(self.seen([approach(self.ap, "10L", out)]))
        # well off to the side, or too far out
        for out in (6, 5.6):
            self.assertIsNone(self.seen([approach(self.ap, "28R", out, aside_nm=2.5), approach(self.ap, "28L", out + 9, hexid="f2")]))

    def test_a_jet_on_the_downwind_leg(self):
        self.west()
        # eastbound, descending, 3 nm north of the field: the same way as 10L/10R, but not lined up for them
        for out in (1, -1, -3, -5):
            self.assertEqual(self.seen([approach(self.ap, "10L", out, aside_nm=-3, alt=2500, gs=210, hexid="d1")]), ("west", "28L / 28R"))
        self.assertEqual([e["dir"] for e in self.t.flow_log], ["west"])

    def test_opposing_traffic(self):
        self.west()
        # one landing the other way while others keep landing west: the airport hasn't turned round
        for i in range(4):
            self.assertEqual(self.seen([approach(self.ap, "10R", 4 - i * 0.4, hexid="e1"),
                                        approach(self.ap, "28L", 8 - i * 0.4, hexid="w3")], after_s=15), ("west", "28L / 28R"))
        # once only the other way is seen, two sightings within 3 min turn it round
        self.seen([], after_s=200)
        self.assertEqual(self.seen([approach(self.ap, "10R", 5, hexid="e2")]), ("west", "28L / 28R"))
        self.assertEqual(self.seen([approach(self.ap, "10L", 7, hexid="e3")], after_s=170), ("east", "10L / 10R"))
        self.assertEqual([e["dir"] for e in self.t.flow_log], ["west", "east"])

    def test_sightings_too_far_apart_turn_nothing(self):
        self.west()
        self.seen([], after_s=600)
        self.seen([approach(self.ap, "10R", 5, hexid="e1")])
        self.assertEqual(self.seen([approach(self.ap, "10R", 5, hexid="e2")], after_s=200), ("west", "28L / 28R"))

    def test_the_direction_lapses(self):
        self.west()
        self.assertEqual(self.seen([], after_s=3599), ("west", "28L / 28R"))
        self.assertIsNone(self.seen([], after_s=10))
        self.assertEqual([e["dir"] for e in self.t.flow_log], ["west", None])
        self.assertIsNone(self.seen([approach(self.ap, "28R", 6)]))           # and it needs seeing twice again
        self.assertEqual(self.seen([approach(self.ap, "28R", 5.6)]), ("west", "28L / 28R"))


class NextOverheadTest(unittest.TestCase):
    """Next overhead is judged as a flyover is logged, at its closest approach. Ceiling here 10,000 ft."""
    def setUp(self):
        cfg = config.load()
        cfg["tracking"]["max_overhead_alt_ft"] = 10000
        self.t = Tracker(cfg, Store(":memory:"), StubEnricher())

    def coming(self, east_nm, hexid="n1", **kw):
        """6 nm north of home, flying south at 180 kt: closest in 2 min, east_nm east of it."""
        p = plane(hexid, "ASA1", 6, **dict(dict(track=180, gs=180, vrate=0), **kw))
        p["lon"] += east_nm / (60 * math.cos(math.radians(p["lat"])))
        return p

    def next_up(self, *planes):
        self.t.update(list(planes), "test")
        n = self.t.snapshot()["next"]
        return n and n["hex"]

    def test_a_level_pass_above_the_ceiling_isnt_next(self):
        self.assertIsNone(self.next_up(self.coming(0, alt=12000)))
        self.assertFalse(self.t.snapshot()["aircraft"][0]["due"])                          # nor over the house soon
        self.assertEqual(self.next_up(self.coming(0, alt=12000, vrate=-1500)), "n1")     # 9,000 ft by then
        self.assertTrue(self.t.snapshot()["aircraft"][0]["due"])

    def test_low_at_the_edge_isnt_next(self):
        self.assertIsNone(self.next_up(self.coming(3.4, alt=500)))                       # about 1° up then
        self.assertEqual(self.next_up(self.coming(3.4, alt=3000)), "n1")

    def test_the_pass_in_words(self):
        self.next_up(self.coming(3.3, alt=6000))
        self.assertEqual(self.t.snapshot()["next"]["passes"], "3.3 nm to the east, about 17° up, at 6,000 ft")
        self.next_up(self.coming(0.2, alt=6000))
        self.assertEqual(self.t.snapshot()["next"]["passes"], "straight overhead, at 6,000 ft")
        self.next_up(self.coming(-1.2, alt=6000, vrate=-1000))
        self.assertEqual(self.t.snapshot()["next"]["passes"], "1.2 nm to the west, about 29° up, at 4,000 ft")

    def test_the_card_gives_its_pass_too(self):
        self.t.update([dict(self.coming(0.6, alt=3000), lat=self.t.home["lat"] + 1 / 60)], "test")
        hero = self.t.snapshot()["hero"]
        self.assertEqual(hero["passes"], "0.6 nm to the east, about 39° up, at 3,000 ft")
        self.t.update([dict(self.coming(0.6, alt=3000), lat=self.t.home["lat"] - 1 / 60)], "test")
        self.assertIsNone(self.t.snapshot()["hero"]["passes"])                           # past already

    def test_its_time_is_the_positions_not_the_answers(self):
        now = time.time()
        with mock.patch("cloudwall.picture.tracker.time.time", return_value=now):
            self.t.update([self.coming(0, alt=6000)], "test")
        with mock.patch("cloudwall.picture.tracker.time.time", return_value=now + 30):
            n = self.t.snapshot()["next"]
        self.assertEqual(n["cpa_s"], 120)
        self.assertAlmostEqual(n["cpa_at"], now + 120, places=0)


if __name__ == "__main__":
    unittest.main()
