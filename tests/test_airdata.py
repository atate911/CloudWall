"""What the aircraft tell of the sky and themselves (picture/airdata.py): winds and temperatures
aloft, GPS interference, circling, and how far your receiver hears."""
import time
import unittest

from cloudwall.gather import feeds
from cloudwall.picture import airdata

import support
from support import plane

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule


def craft(hexid, alt=35000, **kw):
    return plane(hexid, "ASA1", 5.0, alt=alt, **kw)


class FromTheFeedTest(unittest.TestCase):
    def test_what_readsb_sends_is_kept(self):
        a = feeds.normalise({"hex": "abc123", "ias": 280, "tas": 460, "mach": 0.8, "wd": 265, "ws": 88, "oat": -52, "tat": -26,
                             "roll": -1.4, "track_rate": 0.1, "mag_heading": 70.3, "true_heading": 85.6, "nav_heading": 84.4,
                             "nav_qnh": 1013.6, "nav_altitude_fms": 37000, "version": 2, "nic": 8, "rc": 186, "nac_p": 9,
                             "nac_v": 1, "sil": 3, "sil_type": "perhour", "gva": 2, "sda": 2, "nic_baro": 1, "spi": 1, "alert": 0,
                             "gpsOkBefore": 1_700_000_000_123, "rssi": -21.3, "messages": 4812, "seen": 0.2,
                             "r_dst": 112.4, "r_dir": 301.2, "type": "adsb_icao"})
        self.assertEqual(a["air"], {"ias": 280, "tas": 460, "mach": 0.8, "wind_dir": 265, "wind_kt": 88, "oat_c": -52, "tat_c": -26,
                                    "roll": -1.4, "turn_rate": 0.1, "heading_mag": 70.3, "heading": 85.6, "heading_sel": 84.4,
                                    "qnh_hpa": 1013.6, "fms_alt": 37000})
        self.assertEqual(a["transponder"], {"version": 2, "nic": 8, "rc_m": 186, "nac_p": 9, "nac_v": 1, "sil": 3, "gva": 2,
                                            "sda": 2, "nic_baro": 1, "spi": True, "gps_lost_at": 1_700_000_000})
        self.assertEqual(a["reception"], {"rssi": -21.3, "messages": 4812, "seen_s": 0.2, "dist_nm": 112.4, "dir": 301.2})
        self.assertEqual(a["pos_source"], "adsb")
        self.assertIsNone(feeds.normalise({"hex": "abc123", "rssi": -3}, own=False)["reception"])
        bare = feeds.normalise({"hex": "abc123", "type": "something new", "wd": "?"})
        self.assertEqual((bare["air"], bare["transponder"], bare["reception"], bare["pos_source"]), (None, None, None, None))
        self.assertEqual(feeds.normalise({"hex": "a", "type": "mlat"})["pos_source"], "mlat")


class AloftTest(unittest.TestCase):
    def test_winds_are_averaged_as_arrows(self):
        a = airdata.Aloft()
        a.add([craft("a1", air={"wind_dir": 350, "wind_kt": 100, "oat_c": -50}),
               craft("a2", air={"wind_dir": 10, "wind_kt": 100, "oat_c": -54}),
               craft("a3", air={"wind_dir": 10, "wind_kt": 150, "roll": 20}),          # banked: its wind isn't trusted
               craft("a4", alt=1500, air={"wind_dir": 180, "wind_kt": 10}),            # too near the ground
               craft("a5", alt=10000, air={"oat_c": 0})], 1000.0, field_ft=30)
        got = a.summary()
        high = next(b for b in got["bands"] if b["ft"] == 34500)
        self.assertEqual((high["wind_dir"], high["n"], high["temp_c"], high["isa_c"]), (0, 2, -52, 1))
        self.assertAlmostEqual(high["wind_kt"], 98, delta=1)
        self.assertEqual([b["ft"] for b in got["bands"]], [10500, 34500])
        self.assertEqual(got["aircraft"], 3)                   # a3 said nothing else trusted
        self.assertEqual(got["words"], "The strongest wind the aircraft report is 98 kt from 000° (N) at about 34,500 ft. "
                                       "At 34,500 ft it is -52°C, as standard.")
        a.add([], 1000.0 + airdata.ALOFT_KEEP_S + 1, field_ft=30)
        self.assertIsNone(a.summary())


class GPSTest(unittest.TestCase):
    good, poor = {"version": 2, "nic": 8, "nac_p": 10}, {"version": 2, "nic": 0, "nac_p": 0}

    def test_only_a_fall_counts(self):
        g = airdata.GPSWatch()
        crafts = [craft(f"g{i}", transponder=self.good) for i in range(6)] + [craft("old", transponder={"version": 0, "nic": 6, "nac_p": 7})]
        g.add(crafts, 100.0)
        self.assertEqual((g.summary()["degraded"], g.summary()["words"]), (0, None))
        g.add([dict(c, transponder=self.poor) for c in crafts[:2]] + crafts[2:], 110.0)     # two lose it; the old one never had it
        s = g.summary()
        self.assertEqual((s["degraded"], s["of"], s["likely"]), (2, 7, False))
        self.assertIn("too few to say", s["words"])
        g.add([dict(c, transponder=self.poor) for c in crafts[:3]] + crafts[3:], 120.0)
        s = g.summary()
        self.assertEqual((s["degraded"], s["likely"], s["hexes"]), (3, True, ["g0", "g1", "g2"]))
        self.assertIn("GPS jamming", s["words"])

    def test_readsbs_own_mark_and_multilateration(self):
        g = airdata.GPSWatch()
        g.add([craft("m1", transponder={"nic": 0, "nac_p": 0, "gps_lost_at": 95}),
               craft("m2", transponder=self.poor, pos_source="mlat")], 100.0)
        self.assertEqual(g.summary()["hexes"], ["m1"])


class TurnsTest(unittest.TestCase):
    def test_full_circles(self):
        t = airdata.Turns()
        for i, track in enumerate((350, 80, 170, 260, 350, 80)):        # a right-hand circle and a quarter
            t.add([craft("h1", track=track)], 1000.0 + 10 * i)
        self.assertEqual(t.circling("h1"), {"turns": 1, "dir": "right"})
        t.add([craft("h1", track=80)], 1000.0 + 50 + airdata.TURN_GAP_S + 1)     # lost a while: start again
        self.assertIsNone(t.circling("h1"))
        for i, track in enumerate((0, 270, 180, 90, 0, 270, 180, 90, 0)):
            t.add([craft("h2", track=track)], 2000.0 + 5 * i)
        self.assertEqual(t.circling("h2"), {"turns": 2, "dir": "left"})


class ReachTest(unittest.TestCase):
    def test_furthest_today(self):
        r = airdata.Reach()
        self.assertIsNone(r.summary())
        now = time.mktime((2026, 12, 5, 12, 0, 0, 0, 0, -1))
        r.add([craft("r1", ident="AS 1", reception={"dist_nm": 140.2, "dir": 300}, pos_source="adsb"),
               craft("r2", reception={"dist_nm": 210.0}, pos_source="mlat"),                    # placed by others: not its own reach
               craft("r3")], now)
        s = r.summary()
        self.assertEqual((s["heard"], s["mlat"], s["furthest_nm"], s["record"]["ident"], s["record"]["dist_nm"]),
                         (2, 1, 140.2, "AS 1", 140.2))
        r.add([craft("r4", reception={"dist_nm": 90.0})], now + 60)
        self.assertEqual((r.summary()["furthest_nm"], r.summary()["record"]["hex"]), (90.0, "r1"))
        r.add([craft("r4", reception={"dist_nm": 90.0})], now + 86400)                     # a new day
        self.assertEqual(r.summary()["record"]["hex"], "r4")


if __name__ == "__main__":
    unittest.main()
