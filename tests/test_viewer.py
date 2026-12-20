import math
import types
import unittest
from unittest import mock

from cloudwall.core import config
from cloudwall.gather import demo
from cloudwall.memory.store import Store
from cloudwall.picture import look, viewer
from cloudwall.picture.tracker import Tracker
from cloudwall.reference import placing
from cloudwall.app.place import Place

import support
from support import StubEnricher, plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # keeps tests off the network

HOME = config.DEFAULTS["home"]


def north(nm, east_nm=0.0, home=HOME):
    return {"lat": round(home["lat"] + nm / 60, 3), "lon": round(home["lon"] + east_nm / (60 * math.cos(math.radians(home["lat"]))), 3)}


class PointTest(unittest.TestCase):
    def test_a_position_is_read_and_kept_to_about_100_m(self):
        self.assertEqual(viewer.point("45.63127,-122.66015"), {"lat": 45.631, "lon": -122.66})
        self.assertEqual(viewer.point(" -33.9, 151.2 "), {"lat": -33.9, "lon": 151.2})
        for bad in ("", None, "45.6", "45.6,-122.6,7", "north", "95,10", "45,-190", "1e3,2"):
            self.assertIsNone(viewer.point(bad), bad)


class MeasuredFromAScreenTest(unittest.TestCase):
    def setUp(self):
        self.t = Tracker(config.load(), Store(":memory:"), StubEnricher())

    def test_distances_and_what_is_overhead_are_the_screens(self):
        self.t.update([plane("a1", "ASA512", 1.0), plane("a2", "UAL99", 6.0)], "test")
        home, mine = self.t.snapshot(), self.t.snapshot(at=north(6))
        self.assertEqual((home["hero"]["hex"], home["overhead"]), ("a1", "a1"))
        self.assertEqual((mine["hero"]["hex"], mine["overhead"]), ("a2", "a2"))
        self.assertEqual([a["hex"] for a in mine["aircraft"]], ["a2", "a1"])        # nearest the screen first
        near = {a["hex"]: a for a in mine["aircraft"]}
        self.assertLess(near["a2"]["dist"], 0.1)
        self.assertAlmostEqual(near["a1"]["dist"], 5.0, delta=0.1)
        self.assertEqual(near["a1"]["compass"], "S")
        self.assertGreater(near["a2"]["elev"], 80)
        # the place's own board and logbook are home's
        self.assertAlmostEqual({a["hex"]: a for a in self.t.aircraft}["a2"]["dist"], 6.0, delta=0.1)
        self.assertEqual(self.t.hero_hex, "a1")
        self.assertEqual(home["today"], 1)

    def test_what_is_due_is_due_over_the_screen(self):
        # 5 nm east of the screen, heading west over it; it passes 6 nm north of home
        crossing = plane("c1", "SKW3301", 6.0, track=270, gs=180, vrate=0, lat=north(6)["lat"], lon=north(6, 5)["lon"])
        self.t.update([crossing], "test")
        home, mine = self.t.snapshot(), self.t.snapshot(at=north(6))
        self.assertIsNone(home["next"])
        self.assertFalse(home["aircraft"][0]["due"])
        self.assertEqual(mine["next"]["hex"], "c1")
        self.assertTrue(mine["aircraft"][0]["due"])
        self.assertAlmostEqual(mine["next"]["cpa_s"], 100, delta=3)
        self.assertRegex(mine["next"]["passes"], r"^straight overhead, at 3,000 ft$")
        self.assertAlmostEqual(mine["next"]["cpa_at"], self.t.status["updated"] + mine["next"]["cpa_s"], delta=0.1)
        self.t.updated_at += 5          # the next update under way, its positions not yet published
        self.assertAlmostEqual(self.t.snapshot(at=north(6))["next"]["cpa_at"], mine["next"]["cpa_at"], delta=0.1)

    def test_the_one_shown_overhead_stays_until_another_is_well_higher(self):
        self.t.update([plane("a1", "ASA512", 6.3, alt=5000), plane("a2", "UAL99", 6.0, alt=5000)], "test")
        self.assertEqual(self.t.snapshot(at=north(6.1))["overhead"], "a2")          # the nearer, a little higher
        self.assertEqual(self.t.snapshot(at=north(6.1), was="a1")["overhead"], "a1")
        self.assertEqual(self.t.snapshot(at=north(6.0), was="a1")["overhead"], "a2")  # straight up: far higher

    def test_an_emergency_is_nearest_the_screen_first(self):
        self.t.update([plane("e1", "ASA1", 2.0, squawk="7700"), plane("e2", "ASA2", 8.0, squawk="7700")], "test")
        self.t.update([plane("e1", "ASA1", 2.1, squawk="7700"), plane("e2", "ASA2", 8.1, squawk="7700")], "test")
        self.assertEqual([a["hex"] for a in self.t.snapshot()["emergency"]], ["e1", "e2"])
        self.assertEqual([a["hex"] for a in self.t.snapshot(at=north(8))["emergency"]], ["e2", "e1"])


class ZoneTest(unittest.TestCase):
    cfg = {"home": HOME, "tracking": {"radius_nm": 15, "overhead_nm": 3.5}}

    def test_inside_everything_overhead_the_screen_is_in_the_feed(self):
        seen = viewer.observer(self.cfg, "Home", north(11))
        self.assertEqual((seen["from"], seen["words"]), ("you", None))
        self.assertAlmostEqual(seen["from_home_nm"], 11, delta=0.1)

    def test_near_the_edge_it_says_which_side_may_be_missing(self):
        seen = viewer.observer(self.cfg, "Home", north(13))
        self.assertEqual(seen["from"], "you")
        self.assertEqual(seen["words"], "You're 13 nm from Home, near the edge of the 15 nm it watches, "
                                        "so aircraft past you to the north may be missing.")

    def test_outside_it_stays_on_home_and_says_so(self):
        seen = viewer.observer(self.cfg, "Home", north(140))
        self.assertEqual(seen["from"], "home")
        self.assertEqual(seen["words"], "You're 140 nm from Home, past the 15 nm it watches, so this is Home's sky. "
                                        "To watch where you are, choose Add a place here in the place menu.")
        seen = viewer.observer(self.cfg, "Home", north(140), better="Cabin")
        self.assertTrue(seen["words"].endswith("Home's sky. Cabin watches where you are: choose it in the place menu."))

    def test_the_place_that_watches_a_spot_best(self):
        place = lambda lat_nm: types.SimpleNamespace(cfg={"home": north(lat_nm), "tracking": self.cfg["tracking"]})
        home, cabin, far = place(0), place(20), place(200)
        every = [home, cabin, far]
        self.assertIs(viewer.best(every, north(1), home), home)
        self.assertIs(viewer.best(every, north(19), home), cabin)        # inside it, past home's radius
        self.assertIs(viewer.best(every, north(10), cabin), cabin)       # inside both, as near: the current one stays
        self.assertIs(viewer.best(every, north(10), home), home)
        self.assertIs(viewer.best(every, north(10.4), home), home)       # cabin under 1 nm nearer: no flipping
        self.assertIs(viewer.best(every, north(11.5), home), cabin)      # inside both, the cabin 3 nm nearer
        self.assertIs(viewer.best(every, north(8.5), cabin), home)
        self.assertIs(viewer.best(every, north(13), home), cabin)        # home's edge, inside the cabin's
        self.assertIsNone(viewer.best(every, north(100), home))


def a_place(enricher, traffic):
    pc = placing.places(config.load())[0]
    place = Place(pc, Store(":memory:"), demo.Demo(), demo=True)
    place.tracker = Tracker(pc, place.store, enricher)
    place.heard, place.tfrs = [], []
    place.tracker.update([dict(a) for a in traffic], "test")
    return place


class PlaceStateTest(unittest.TestCase):
    def setUp(self):
        self.place = a_place(StubEnricher(), [plane("a1", "ASA512", 1.0), plane("a2", "UAL99", 6.0)])

    def test_inside_the_answer_is_measured_from_the_screen(self):
        s = self.place.state(at=north(6), best=self.place)
        self.assertEqual((s["observer"]["from"], s["observer"]["place"], s["overhead"]), ("you", self.place.id, "a2"))

    def test_outside_the_answer_is_home_and_another_place_may_be_named(self):
        cabin = types.SimpleNamespace(id="cabin", name="Cabin")
        s = self.place.state(at=north(140), best=cabin)
        self.assertEqual((s["observer"]["from"], s["observer"]["place"], s["overhead"]), ("home", "cabin", "a1"))
        self.assertIn("Cabin watches where you are", s["observer"]["words"])

    def test_without_a_position_there_is_no_observer(self):
        self.assertIsNone(self.place.state()["observer"])


class LookUpTest(unittest.TestCase):
    """A phone's Look up through the place: what it can see, its card, and the way it's going."""

    class Photos(StubEnricher):
        def photo(self, hexid, reg=None, icao_type=None):
            return {"src": f"https://t.plnspttrs.net/{hexid}.jpg", "link": "https://www.planespotters.net/", "by": "A. Spotter"}

    def setUp(self):
        far = config.load()["tracking"]["radius_nm"] + 5
        self.traffic = [plane("a1", "ASA512", 1.0)] + [plane(f"n{i}", f"UAL{i}", 2.0 + i, alt=2000) for i in range(10)] + \
            [plane("high", "DAL1", far, alt=37000)]
        self.place = a_place(self.Photos(), self.traffic)

    def test_a_high_jet_past_the_radius_can_be_seen_and_shown_whole(self):
        s = self.place.state(show="high")
        self.assertIn("high", [b["hex"] for b in s["beyond"]])
        self.assertIn("high", [x["hex"] for x in s["look"]])
        self.assertEqual(s["shown"]["hex"], "high")
        self.assertTrue({"path", "trail", "passes"} <= set(s["shown"]))
        self.assertIsNone(s["shown"].get("photo"))          # past the radius, not looked up until shown
        self.place.tracker.update([dict(a) for a in self.traffic], "test")
        self.assertEqual(self.place.state(show="high")["shown"]["photo"], "https://t.plnspttrs.net/high.jpg")

    def test_what_look_up_swipes_through_is_looked_up_beyond_the_ten_nearest(self):
        # ten near and too low to see, then two high ones further off: the 12th and 13th nearest
        traffic = [plane("a1", "ASA512", 1.0)] + [plane(f"n{i}", f"UAL{i}", 4.0 + 0.5 * i, alt=1000) for i in range(10)] + \
            [plane("h1", "DAL1", 12.0, alt=35000), plane("h2", "DAL2", 13.0, alt=35000)]
        place = a_place(self.Photos(), traffic)
        self.assertEqual([x["hex"] for x in place.state(show="a1")["look"]], ["a1", "h1", "h2"])
        place.tracker.update([dict(a) for a in traffic], "test")
        s = place.state()
        filled = {a["hex"] for a in s["aircraft"] + s["beyond"] if a.get("photo")}
        self.assertTrue({"h1", "h2"} <= filled, filled)
        self.assertNotIn("n9", filled)                       # neither among the ten nearest nor in view

    def test_shown_is_null_unless_asked_or_once_gone(self):
        self.assertIsNone(self.place.state()["shown"])
        self.assertIsNone(self.place.state(show="gone")["shown"])

    def test_the_way_a_screen_goes_says_the_side_only_while_measured_from_it(self):
        # going west, a mile south of the line of traffic north of home: all of it on the right
        moving = self.place.state(at=north(0.5), best=self.place, travelling=270)
        self.assertEqual((moving["observer"]["from"], len(moving["look"])), ("you", 5))
        self.assertTrue(all(x["where"].startswith(("On your right", "Nearly straight up")) for x in moving["look"]), moving["look"])
        from_home = self.place.state(travelling=270)
        self.assertFalse(any("your" in x["where"] for x in from_home["look"]))

    def test_the_one_shown_first_reaches_the_order(self):
        with mock.patch("cloudwall.app.place.look.order", wraps=look.order) as order:
            self.place.state(first="n0")
        self.assertEqual(order.call_args.args[2], "n0")
