"""What a flight is doing in the air traffic system (picture/atc.py)."""
import unittest

from cloudwall.picture import atc

# one east-west runway, 10L at the west end and 28R at the east, inside a square of Class C
AIRPORT = {"iata": "PDX", "icao": "KPDX", "city": "Portland", "lat": 45.59, "lon": -122.595, "elevation_ft": 30,
           "runways": [{"name": "10L/28R", "ends": [[45.59, -122.62], [45.59, -122.57]], "length_ft": 11000}],
           "airspace": [{"id": "PDX", "class": "C", "floor": 0, "ceiling": 4000,
                         "rings": [[[45.50, -122.75], [45.68, -122.75], [45.68, -122.40], [45.50, -122.40]]]}]}
NM_LON = 60 * 0.6996            # nm in a degree of longitude at this latitude


def plane(**k):
    return dict({"hex": "a1", "lat": 45.59, "lon": -122.595, "alt": 3000, "vrate": 0, "track": 270, "on_ground": False,
                 "squawk": "4521", "activity": "pass"}, **k)


def final(nm, above=0, **k):
    """An arrival nm out on 28R's final, `above` feet over the 3° path."""
    return plane(lat=45.59, lon=-122.57 + nm / NM_LON, alt=30 + nm * 318 + above, vrate=-750, activity="arr", rwy="28R", seq=1, **k)


class ATCWordsTest(unittest.TestCase):
    def test_an_arrival_on_final(self):
        d = atc.describe(final(4), AIRPORT)
        self.assertEqual(d["doing"], "On final approach to 28R, 4.0 nm out, on the 3° glide path")
        self.assertEqual(d["talking"], "Probably Portland Tower")
        self.assertTrue(d["airspace"].startswith("Portland's Class C airspace, where every aircraft must be talking"))
        self.assertTrue(d["squawk"].startswith("4521, a code a controller gave it"))

    def test_off_the_glide_path(self):
        self.assertTrue(atc.describe(final(4, above=600), AIRPORT)["doing"].endswith("above the 3° glide path"))
        self.assertTrue(atc.describe(final(6, above=-400), AIRPORT)["doing"].endswith("below the 3° glide path"))

    def test_an_arrival_not_yet_on_final(self):
        a = plane(lat=45.75, lon=-122.5, alt=5000, vrate=-900, track=200, activity="arr", rwy="28R", seq=2)
        self.assertEqual(atc.describe(a, AIRPORT)["doing"], "Being lined up for runway 28R, number 2 to land")

    def test_a_departure_climbing_to_its_cleared_height(self):
        a = plane(lon=-122.595 - 20 / NM_LON, alt=6000, vrate=2000, activity="dep", target_alt=15000)
        d = atc.describe(a, AIRPORT)
        self.assertEqual(d["doing"], "Climbing out of PDX toward 15,000 ft, the height set on its autopilot")
        self.assertTrue(d["talking"].startswith("Probably Portland Approach"))
        self.assertTrue(d["airspace"].startswith("Class E"))

    def test_high_cruise_is_a_flight_level_with_the_center(self):
        d = atc.describe(plane(lat=45.7, lon=-122.3, alt=36000), AIRPORT)
        self.assertEqual(d["doing"], "Cruising at flight level 360")
        self.assertTrue(d["airspace"].startswith("Class A"))
        self.assertTrue(d["talking"].startswith("Probably Seattle Center"))
        far = atc.describe(plane(lat=51.5, lon=-0.1, alt=36000), AIRPORT)
        self.assertEqual(far["talking"], "Probably the area's en-route center")

    def test_flying_visually(self):
        out = plane(lat=45.9, lon=-122.9, alt=2500, squawk="1200", activity="loc")
        d = atc.describe(out, AIRPORT)
        self.assertEqual(d["doing"], "Flying visually at 2,500 ft, finding its own way")
        self.assertTrue(d["talking"].startswith("Probably nobody"))
        self.assertTrue(d["squawk"].startswith("1200, the code for flying visually"))
        self.assertTrue(atc.describe(dict(out, alt=400), AIRPORT)["airspace"].startswith("Probably Class G"))
        # inside the Class C it must talk to someone: the approach controllers
        inside = atc.describe(plane(alt=2500, squawk="1200", activity="loc", lat=45.66, lon=-122.7), AIRPORT)
        self.assertTrue(inside["talking"].startswith("Probably Portland Approach"))

    def test_squawks(self):
        self.assertEqual(atc.squawk("7700"), "7700, the code for an emergency")
        self.assertIsNone(atc.squawk("8888"))
        self.assertIsNone(atc.squawk(None))
        self.assertTrue(atc.describe(plane(squawk="7600"), AIRPORT)["talking"].startswith("Nobody"))

    def test_a_medical_flight_and_one_on_the_ground(self):
        med = plane(alt=1400, activity="loc", hospital={"short": "Portland Adventist", "state": "coming"})
        self.assertEqual(atc.describe(med, AIRPORT)["doing"], "Heading for Portland Adventist")
        self.assertIsNone(atc.describe(plane(on_ground=True), AIRPORT))
        self.assertIsNone(atc.describe(plane(alt=None), AIRPORT))


if __name__ == "__main__":
    unittest.main()
