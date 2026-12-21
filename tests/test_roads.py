import time
import unittest

from cloudwall.app import roads
from cloudwall.app.place import AnyActivity, Place, Places
from cloudwall.app.roads import Road, Roads
from cloudwall.core import config, geo
from cloudwall.gather import tfr
from cloudwall.gather.shared import Shared
from cloudwall.memory.store import Store
from cloudwall.picture import viewer
from cloudwall.reference import placing

import support
from support import StubEnricher, plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # keeps tests off the network

HOME = config.DEFAULTS["home"]
TOKEN = "abcdefgh1234"


def south(nm):
    return {"lat": round(HOME["lat"] - nm / 60, 3), "lon": HOME["lon"]}


class NoFeed:
    name = "test"

    def fetch(self, *a, **kw):
        raise AssertionError("the poller isn't started")


class RoadsTest(unittest.TestCase):
    def setUp(self):
        self.now, self.made, self.retired = time.time(), [], []
        self.cfg = config.load()
        self.places = Places(self.cfg, lambda pc: Place(pc, Store(":memory:"), NoFeed(), Shared(StubEnricher())))
        for pc in placing.places(self.cfg):
            self.places.add_config(pc)
        self.home = self.places.first
        self.feed(self.home)

        def make(pc, base):
            road = Road(pc, Store(":memory:"), NoFeed(), Shared(StubEnricher()), base)
            road.start = lambda: None
            road.retire = lambda: self.retired.append(road)
            self.made.append(road)
            return road
        self.roads = self.places.roads = Roads(self.cfg, self.places, make, clock=lambda: self.now)

    def feed(self, place, *crafts):
        place.tracker.update(list(crafts) or [plane("a1", "ASA512", 1.0, home=place.cfg["home"])], "test")
        place.tracker.status["updated"] = self.now

    def test_home_answers_until_well_out_of_it_and_a_place_ahead_takes_over_once_it_has_positions(self):
        self.assertEqual(self.roads.follow(TOKEN, south(5)), (self.home, False))
        self.assertEqual(self.roads.follow(TOKEN, south(11)), (self.home, False))
        self.assertEqual(self.roads.follow(TOKEN, south(12), 180), (self.home, True))      # still near enough to serve
        road, = self.made
        self.assertAlmostEqual(geo.haversine_nm(*south(12).values(), road.cfg["home"]["lat"], road.cfg["home"]["lon"]), 5.2, delta=0.2)
        self.assertLess(road.cfg["home"]["lat"], south(12)["lat"])                         # ahead, the way it is going
        self.feed(road)
        self.assertEqual(self.roads.follow(TOKEN, south(12.5), 180), (road, False))
        self.assertEqual(self.roads.follow(TOKEN, south(11), 0), (road, False))            # not back at the edge
        self.assertEqual(self.roads.follow(TOKEN, south(10), 0)[0], self.home)
        self.assertEqual((self.retired, list(self.roads)), ([road], []))

    def test_a_long_drive_is_always_measured_from_the_car(self):
        changes = []
        self.roads.on_change = lambda: changes.append(len(list(self.roads)))
        for tenth in range(0, 1200, 2):                        # 120 nm, answered every 0.2 nm
            self.now += 12
            self.feed(self.home)
            at = south(tenth / 10)
            place, _ = self.roads.follow(TOKEN, at, 180)
            self.assertNotEqual(viewer.zone(place.cfg, at)[1], "outside", tenth)
            self.assertTrue(place.tracker.status["ok"], tenth)
            for p in self.roads:
                self.feed(p)
        self.assertLess(len(self.made), 12)
        self.assertEqual(len(self.retired), len(self.made) - 1)
        self.assertLessEqual(max(changes), 2)

    def test_a_place_with_no_positions_takes_over_in_the_end(self):
        self.assertEqual(self.roads.follow(TOKEN, south(60)), (None, True))                # the screen's own place meanwhile
        self.now += roads.WAIT_S + 1
        self.assertEqual(self.roads.follow(TOKEN, south(60)), (self.made[0], False))

    def test_who_is_followed(self):
        for token in ("", None, "short", "has a space in", "x" * 40):
            self.assertEqual(self.roads.follow(token, south(60)), (None, False))
        self.assertEqual(self.roads.follow(TOKEN, None), (None, False))
        for i in range(roads.LIMIT):
            self.assertTrue(self.roads.follow(f"car0000{i}", south(60))[1])
        self.assertEqual(self.roads.follow(TOKEN, south(60)), (None, False))
        self.now += roads.KEPT_S + 1
        self.assertTrue(self.roads.follow(TOKEN, south(60))[1])                            # the silent ones are forgotten
        self.assertEqual(len(self.retired), roads.LIMIT)
        self.assertEqual(Roads(self.cfg, self.places, None).follow(TOKEN, south(60)), (None, False))

    def test_one_that_cannot_be_set_up_leaves_the_screens_own(self):
        def broken(pc, base):
            raise ValueError("no")
        self.roads.make = broken
        with self.assertLogs("cloudwall", "ERROR"):
            self.assertEqual(self.roads.follow(TOKEN, south(60)), (None, False))

    def driven(self, nm=60):
        self.roads.follow(TOKEN, south(nm))
        road = self.made[0]
        self.feed(road)
        self.assertIs(self.roads.follow(TOKEN, south(nm))[0], road)
        return road

    def test_nothing_is_logged_and_the_logbook_is_homes(self):
        road = self.driven()
        s = road.state(at=south(60), best=road)
        self.assertEqual((s["following"], s["place"], s["observer"]["place"], s["observer"]["words"]), (True, road.id, road.id, None))
        self.assertEqual(s["overhead"], "a1")
        self.assertEqual(s["hero"]["badges"], [])                                          # not "new" to anywhere
        self.assertEqual((road.store.count("1"), s["today"], road.logbook()["today"]), (0, 1, 1))
        self.assertEqual(road.about_type("B738")["seen"]["n"], 1)
        self.assertFalse(self.home.state()["following"])

    def test_it_is_found_by_its_id_but_is_not_one_of_the_places(self):
        road = self.driven()
        self.assertIs(self.roads.get(road.id), road)
        self.assertIsNone(self.roads.get("~nobody"))
        self.assertNotIn(road.id, [p["id"] for p in self.places.summaries()])
        road.activity.touch()
        self.home.activity.last = 0
        self.assertFalse(AnyActivity(self.places).idle())

    def test_a_restriction_is_as_far_as_it_is_from_the_car(self):
        road = self.driven()
        road.tfrs = tfr.demo(road.cfg["home"])
        there = {"lat": round(road.cfg["home"]["lat"] + 0.06, 3), "lon": round(road.cfg["home"]["lon"] - 0.12, 3)}
        self.assertGreater(road.state(at=south(60), best=road)["tfrs"][0]["dist_nm"], 2)
        self.roads.follow(TOKEN, there)
        self.assertEqual(road.restrictions()[0]["dist_nm"], 0)

    def test_tails_carry_on_from_one_place_to_the_next(self):
        road = self.driven()
        self.roads.follow(TOKEN, south(70))
        self.assertEqual(list(self.made[1].tracker.tracks.trails["a1"]), list(road.tracker.tracks.trails["a1"]))


if __name__ == "__main__":
    unittest.main()
