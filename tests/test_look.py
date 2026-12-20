import unittest

from cloudwall.core import geo
from cloudwall.picture import look


def craft(hex_, dist, brg, alt, length=None, track=None, gs=0, vrate=0, **more):
    a = {"hex": hex_, "dist": dist, "brg": brg, "alt": alt, "track": track, "gs": gs, "vrate": vrate, "on_ground": False,
         "elev": geo.elevation_deg(dist, alt), "length": length}
    a.update(more)
    return a


class LikeliestTest(unittest.TestCase):
    def test_a_near_jet_comes_before_a_light_single_further_off_and_a_heavy_on_the_horizon(self):
        jet, single, heavy = craft("jet", 2, 200, 3000, 38), craft("single", 2.5, 90, 1500, 8), craft("heavy", 15, 300, 5000, 70)
        self.assertEqual([x["hex"] for x in look.order([single, heavy, jet])], ["jet", "single", "heavy"])

    def test_what_is_on_the_ground_or_below_the_trees_is_left_out(self):
        low = craft("low", 10, 0, 1500, 40)                          # about 1.4° up
        parked = craft("parked", 0.5, 0, 0, 40, on_ground=True)
        self.assertLess(low["elev"], look.LOW_DEG)
        self.assertEqual(look.order([low, parked]), [])

    def test_no_more_than_a_screen_swipes_through(self):
        many = [craft(f"a{i}", 1 + i, 10 * i, 4000, 30) for i in range(8)]
        self.assertEqual(len(look.order(many)), look.SHOWN)

    def test_the_one_shown_first_stays_first_until_another_looks_much_bigger(self):
        a, b = craft("a", 2.0, 0, 3000, 36), craft("b", 2.2, 90, 3000, 36)
        self.assertEqual(look.order([a, b])[0]["hex"], "a")
        self.assertEqual(look.order([a, b], first="b")[0]["hex"], "b")
        far = craft("b", 5, 90, 3000, 36)
        self.assertEqual(look.order([a, far], first="b")[0]["hex"], "a")

    def test_the_type_table_stands_in_for_a_length_not_looked_up(self):
        a = craft("a", 2, 0, 3000, type="B738")
        self.assertGreater(look.score(a), 0)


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
        listed = look.order([craft("a", 2, 0, 7000, length=40)], travelling=90)
        self.assertEqual(listed[0]["where"], "On your left, about 30° up")

    def test_a_course_is_degrees_or_nothing(self):
        self.assertEqual(look.course("370"), 10)
        self.assertEqual(look.course("-90"), 270)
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
        # 2.4 nm east at 3,000 ft, flying north at 250 kt: its sound is about 13 s old
        s = look.sound(craft("a", 2.4, 90, 3000, track=0, gs=250))
        self.assertEqual(s["late_s"], 13)
        self.assertGreaterEqual(s["gap_deg"], 15)
        self.assertGreater(s["brg"], 90)           # heard south of where it is: it has moved on north
        self.assertRegex(s["words"], r"^Its sound takes 13 s to reach you: look about \d+° ahead of where you hear it\.$")

    def test_a_slow_or_near_aircraft_is_heard_about_where_it_is(self):
        self.assertIsNone(look.sound(craft("a", 0.5, 90, 1000, track=0, gs=60)))
        self.assertIsNone(look.sound(craft("a", 2, 90, 3000, track=90, gs=250)))      # flying straight away
        self.assertIsNone(look.sound(craft("a", 2, 90, 3000)))


if __name__ == "__main__":
    unittest.main()
