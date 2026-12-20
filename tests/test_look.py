import unittest

from cloudwall.core import geo
from cloudwall.picture import look
from cloudwall.reference import aircraft


def craft(hex_, dist, brg, alt, type="B738", category=None, track=None, gs=0, vrate=0, **more):
    """As the tracker has it: the icon from type and category, no length (only those looked up have one)."""
    a = {"hex": hex_, "dist": dist, "brg": brg, "alt": alt, "track": track, "gs": gs, "vrate": vrate, "on_ground": False,
         "elev": geo.elevation_deg(dist, alt), "type": type, "category": category}
    a["icon"] = aircraft.icon(type, more.get("desc"), category)
    a.update(more)
    return a


class LikeliestTest(unittest.TestCase):
    def test_a_near_jet_comes_before_a_light_single_further_off_and_a_heavy_on_the_horizon(self):
        jet, single, heavy = craft("jet", 2, 200, 3000), craft("single", 2.5, 90, 1500, "C172"), craft("heavy", 14, 300, 5000, "B77W")
        self.assertEqual([x["hex"] for x in look.order([single, heavy, jet])], ["jet", "single", "heavy"])

    def test_a_glider_or_a_balloon_with_no_type_is_not_taken_for_an_airliner(self):
        jet = craft("jet", 2, 0, 3000)
        for category in ("B1", "B2", "B4", "B6"):
            small = craft("small", 2, 90, 3000, type=None, category=category)
            self.assertLess(look.score(small), look.score(jet) / 2, category)
        # nothing known of it at all: an airliner, the likeliest
        self.assertGreater(look.score(craft("x", 2, 0, 3000, type=None)), look.score(jet) * 0.8)
        # taken for a fighter by its speed, it is drawn and sized as one
        fighter = craft("f", 2, 0, 3000, type=None, icon="fighter", **aircraft.shape(None, "A6"))
        self.assertLess(look.score(fighter), look.score(jet) * 0.6)

    def test_the_ground_it_is_seen_from_counts(self):
        a = craft("a", 3, 0, 5000)
        self.assertGreater(look.score(a, ground_ft=2000), look.score(a))

    def test_what_is_on_the_ground_or_below_the_trees_is_left_out(self):
        low = craft("low", 10, 0, 1500)                              # about 1.4° up
        parked = craft("parked", 0.5, 0, 0, on_ground=True)
        self.assertLess(low["elev"], look.LOW_DEG)
        self.assertEqual(look.order([low, parked]), [])

    def test_from_15_degrees_up_nothing_is_in_the_way(self):
        size = lambda elev: look.score(dict(craft("a", 2, 0, 3000), elev=elev))
        self.assertEqual(size(15), size(40))
        self.assertLess(size(14), size(15))
        self.assertAlmostEqual(size(look.LOW_DEG) / size(15), 0.1, places=3)

    def test_no_more_than_a_screen_swipes_through(self):
        many = [craft(f"a{i}", 1 + i, 10 * i, 4000) for i in range(8)]
        self.assertEqual(len(look.order(many)), look.SHOWN)

    def test_the_one_shown_first_stays_first_until_another_looks_much_bigger(self):
        a, b = craft("a", 2.0, 0, 3000), craft("b", 2.2, 90, 3000)
        self.assertEqual(look.order([a, b])[0]["hex"], "a")
        self.assertEqual(look.order([a, b], first="b")[0]["hex"], "b")
        far = craft("b", 5, 90, 3000)
        self.assertEqual(look.order([a, far], first="b")[0]["hex"], "a")

    def test_the_one_shown_first_is_kept_even_from_below_the_fifth(self):
        many = [craft(f"a{i}", 2 + 0.04 * i, 10 * i, 3000) for i in range(7)]
        self.assertLess(look.score(many[0]), look.score(many[6]) * look.KEEP)
        listed = look.order(many, first="a6")
        self.assertEqual((listed[0]["hex"], len(listed)), ("a6", look.SHOWN))


class WordsTest(unittest.TestCase):
    def test_where_to_look(self):
        self.assertEqual(look.where(craft("a", 2, 225, 7000)), "Southwest, about 30° up")
        self.assertEqual(look.where(craft("a", 8, 90, 4000)), "Low in the east, about 5° up")
        self.assertEqual(look.where(craft("a", 0.1, 0, 3000)), "Nearly straight up")

    def test_from_a_moving_car_the_side_it_is_on(self):
        east = lambda brg, alt=7000: look.where(craft("a", 2, brg, alt), travelling=90)
        self.assertEqual(east(100), "Ahead, about 30° up")
        self.assertEqual(east(40), "Ahead on your left, about 30° up")
        self.assertEqual(east(0), "On your left, about 30° up")
        self.assertEqual(east(200), "On your right, about 30° up")
        self.assertEqual(east(230), "Behind you on the right, about 30° up")
        self.assertEqual(east(275), "Behind you, about 30° up")
        self.assertEqual(look.where(craft("a", 8, 180, 4000), travelling=90), "On your right, low, about 5° up")
        self.assertEqual(look.where(craft("a", 0.1, 0, 3000), travelling=90), "Nearly straight up")
        listed = look.order([craft("a", 2, 0, 7000)], travelling=90)
        self.assertEqual(listed[0]["where"], "On your left, about 30° up")

    def test_a_course_is_degrees_or_nothing(self):
        self.assertEqual(look.course("370"), 10)
        self.assertEqual(look.course("-90"), 270)
        self.assertEqual(look.course("-1e-20"), 0)
        for bad in (None, "", "north", "nan", "inf"):
            self.assertIsNone(look.course(bad), bad)

    def test_which_way_it_moves_for_someone_facing_it(self):
        north = lambda track: look.moving(craft("a", 3, 0, 5000, track=track, gs=200))
        self.assertEqual(north(90), "moving right")
        self.assertEqual(north(270), "moving left")
        self.assertEqual(north(10), "moving away")
        self.assertEqual(north(185), "coming toward you")
        self.assertEqual(look.moving(craft("a", 0.1, 0, 3000, track=135, gs=200)), "heading southeast")
        self.assertIsNone(look.moving(craft("a", 3, 0, 5000)))

    def test_the_sound_lags_a_fast_aircraft_far_enough_to_say(self):
        # 2.4 nm east at 3,000 ft, flying north at 250 kt: 13 s off as sound goes, but what is heard now
        # left it 14 s ago, when it was 2.6 nm off
        s = look.sound(craft("a", 2.4, 90, 3000, track=0, gs=250))
        self.assertGreater(s["brg"], 90)           # heard south of where it is: it has moved on north
        self.assertRegex(s["words"], r"^Its sound takes 14 s to reach you: look about \d+° ahead of where you hear it\.$")

    def test_a_slow_or_near_aircraft_is_heard_about_where_it_is(self):
        self.assertIsNone(look.sound(craft("a", 0.5, 90, 1000, track=0, gs=60)))
        self.assertIsNone(look.sound(craft("a", 2, 90, 3000, track=90, gs=250)))      # flying straight away
        self.assertIsNone(look.sound(craft("a", 2, 90, 3000)))


if __name__ == "__main__":
    unittest.main()
