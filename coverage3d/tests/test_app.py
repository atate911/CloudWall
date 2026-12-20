import gzip
import json
import tempfile
import time
import unittest
from pathlib import Path

from coverage3d import config, demo, importer
from coverage3d.sampler import Sampler
from coverage3d.server import App
from coverage3d.station import Station, build_station, read_adsb_im_env
from coverage3d.store import DAY, Store


class FakeFeed:
    name, band = "fake", "1090"

    def __init__(self):
        self.n = 0
        self.fail = self.hold = False

    def aircraft(self):
        if self.fail:
            raise OSError("down")
        self.n += 0 if self.hold else 1
        return {"now": 1000.0 + self.n * 2, "aircraft": [
            {"hex": "a00001", "type": "adsb_icao", "flight": "AAL1 ", "alt_baro": 30000, "lat": 45.9 + self.n * 0.001,
             "lon": -122.6, "seen_pos": 0.3, "nac_p": 9, "rssi": -15.0},
            {"hex": "a00002", "type": "tisb_icao", "alt_baro": 3000, "lat": 45.7, "lon": -122.7, "seen_pos": 0.3},
            {"hex": "a00003", "type": "mode_s", "alt_baro": 3000}]}

    def receiver(self):
        return {"lat": 45.59000, "lon": -122.47400}

    def stats(self):
        return {"last1min": {"messages": 600, "local": {"signal": -12.0, "noise": -36.0, "strong_signals": 6}}}

    def outline(self):
        return {}


class AppTests(unittest.TestCase):
    def test_sampler_poll_and_flush(self):
        cfg = config.load(None)
        store = Store(":memory:")
        feed = FakeFeed()
        s = Sampler(cfg, store, [feed])
        s.poll_once(); s.poll_once()
        self.assertEqual(len(s.buffer), 2)                 # direct ADS-B only, twice
        self.assertEqual(s.counters["mode_s_seen"], 2)
        seen, at = len(s.live), s.live_time
        self.assertGreater(seen, 0)
        feed.hold = True
        s.poll_once()
        self.assertEqual((len(s.live), s.live_time), (seen, at))
        feed.hold = False
        feed.fail = True
        s.poll_once()
        self.assertFalse(s.up[0])
        s.flush()
        self.assertEqual(store.total_points(), 2)

    def test_nothing_is_sampled_until_the_receiver_says_where_it_is(self):
        cfg = config.load(None)
        feed = FakeFeed()
        there = feed.receiver
        feed.receiver = lambda: (_ for _ in ()).throw(OSError("not up yet"))
        s = Sampler(cfg, Store(":memory:"), [feed])
        s.poll_once()
        self.assertEqual((len(s.buffer), s.live), (0, []))
        feed.receiver = there
        s.poll_once()
        self.assertEqual(len(s.buffer), 1)
        self.assertAlmostEqual(s.station.lat, 45.59)
        feed.receiver = lambda: None
        s.refresh_station()
        self.assertAlmostEqual(s.station.lat, 45.59)

    def test_demo_api(self):
        cfg = config.load(None)
        store = Store(":memory:")
        st = Station(45.590000, -122.474000, 23.0, 4.0)
        n = demo.fill_database(cfg, store, st, days=2)
        self.assertGreater(n, 1000)
        s = Sampler(cfg, store, [demo.DemoFeed(st)])
        app = App(cfg, store, s, s.feeds, demo=True)
        cov = app.api_coverage({"last": ["86400000"]})
        self.assertGreater(len(cov["bands"]), 3)
        self.assertEqual(cov["sector_deg"], 5)
        self.assertGreater(cov["summary"]["max_nm"], 50)
        for b in cov["bands"]:
            for sec in b["sectors"]:
                self.assertLessEqual(sec["p95_nm"], sec["max_nm"] + 1e-9)
        pts = app.api_points({"limit": ["500"]})
        self.assertLessEqual(pts["n"], 500)
        self.assertEqual(len(pts["lon"]), pts["n"])
        self.assertTrue(app.api_vertical({})["cells"])
        self.assertIn("recorder", app.api_stats({}))
        mid = int(time.time()) - 86400
        cmp = app.api_compare({"a_from": [str(mid - 86400)], "a_to": [str(mid)], "b_from": [str(mid)], "b_to": [str(mid + 86400)]})
        self.assertEqual(set(cmp), {"a", "b"})
        with self.assertRaises(ValueError):
            app.api_coverage({"sector": ["7"]})

    def test_station_position_warning_and_env(self):
        cfg = config.load(None)
        with tempfile.TemporaryDirectory() as d:
            env = Path(d) / ".env"
            env.write_text("SECRET_TOKEN=hunter2\nFEEDER_LAT=45.59000\nFEEDER_LONG=-122.47400\nFEEDER_ALT_M=27\n")
            self.assertEqual(read_adsb_im_env(str(env)), {"FEEDER_LAT": 45.59000, "FEEDER_LONG": -122.47400, "FEEDER_ALT_M": 27.0})
            cfg.station["adsb_im_env"] = str(env)
            with self.assertLogs("coverage3d.station", "WARNING") as cm:
                build_station(cfg, {"lat": 45.70, "lon": -122.47400})
            self.assertTrue(any("wrong station position" in m for m in cm.output))
            self.assertNotIn("hunter2", "".join(cm.output))
            st = build_station(cfg, {"lat": 45.59000, "lon": -122.47400})
            self.assertAlmostEqual(st.antenna_asl_m, 27.0)

    def test_import_history(self):
        cfg = config.load(None)
        store = Store(":memory:")
        st = Station(45.590000, -122.474000, 23.0, 4.0)
        with tempfile.TemporaryDirectory() as d:
            snap = lambda now: {"now": now, "messages": 1, "aircraft": [
                {"hex": "a1b2c3", "type": "adsb_icao", "alt_baro": 8000, "lat": 45.9 + (now - 5000) * 1e-5, "lon": -122.6, "seen_pos": 0.5, "nac_p": 9, "rssi": -20}]}
            (Path(d) / "history_1.json").write_text(json.dumps(snap(5000.0)))
            with gzip.open(Path(d) / "current_small.gz", "wt") as f:
                json.dump(snap(5100.0), f)
            (Path(d) / "chunk_1.gz").write_bytes(gzip.compress(json.dumps({"files": [{"now": 1, "aircraft": [["a", 1, 2]]}]}).encode()))
            with self.assertLogs("coverage3d.importer", "WARNING"):
                r = importer.import_files(cfg, store, st, [d, str(Path(d) / 'chunk_1.gz')])
            self.assertEqual(r["imported"], 2)
            self.assertEqual(importer.import_files(cfg, store, st, [d])["imported"], 0)


class ImportKeepsTheArchiveTests(unittest.TestCase):
    """A day aggregated whose raw points have expired takes no more points; every other day keeps its totals."""
    BASE = 20000 * DAY

    def setUp(self):
        self.cfg = config.load(None)
        self.res = (self.cfg.coverage["sector_deg"], self.cfg.coverage["band_ft"], self.cfg.coverage["max_alt_ft"])
        self.st = Station(45.59, -122.474, 23.0, 4.0)
        self.store = Store(":memory:")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.n = Path(tmp.name), 0

    def snap(self, t, hexs="a1b2c3", lat=None):
        self.n += 1
        return {"now": t + 0.5, "aircraft": [{"hex": hexs, "type": "adsb_icao", "alt_baro": 8000, "lon": -122.6, "seen_pos": 0.5,
                                              "lat": 45.9 + self.n * 1e-3 if lat is None else lat, "nac_p": 9, "rssi": -20}]}

    def load(self, *snaps):
        files = []
        for s in snaps:
            files.append(str(self.dir / f"history_{self.n}_{len(files)}.json"))
            Path(files[-1]).write_text(json.dumps(s))
        with self.assertLogs("coverage3d.importer", "INFO") as said:
            got = importer.import_files(self.cfg, self.store, self.st, files)
        self.said = said.output
        return got

    def days(self, now):
        self.store.aggregate_days(*self.res, now=now)
        return {d - self.BASE // DAY: n for d, n in self.store.db().execute("SELECT day, sum(n) FROM daily_dist GROUP BY day")}

    def test_two_dates_far_apart_leave_the_days_between_alone(self):
        self.load(*[self.snap(self.BASE + 3600 + k * DAY) for k in range(12)])
        now = self.BASE + 12 * DAY + 3600
        self.assertEqual(self.days(now), {k: 1 for k in range(12)})
        self.store.prune(1, now=now)                       # days 0 to 10 now kept only as totals
        got = self.load(self.snap(self.BASE + 7200, "b00001"), self.snap(self.BASE + 10 * DAY + 7200, "b00001"),
                        self.snap(self.BASE + 11 * DAY + 7200, "b00001"))
        self.assertEqual((got["imported"], got["duplicates"], got["on_archived_days"]), (1, 0, 2))
        self.assertTrue(any("2 points left out" in m for m in self.said))
        self.assertEqual(self.days(now), {**{k: 1 for k in range(11)}, 11: 2})

    def test_a_day_only_partly_expired_takes_no_more(self):
        self.load(self.snap(self.BASE + 3600), self.snap(self.BASE + 20 * 3600), self.snap(self.BASE + DAY + 3600))
        self.assertEqual(self.days(self.BASE + 2 * DAY + 3600), {0: 2, 1: 1})
        self.store.prune(1, now=self.BASE + DAY + 12 * 3600)      # day 0's first point expired, its second kept
        got = self.load(self.snap(self.BASE + 15 * 3600, "b00002"), self.snap(self.BASE + DAY + 7200, "b00002"))
        self.assertEqual((got["imported"], got["on_archived_days"]), (1, 1))
        self.assertEqual(self.days(self.BASE + 2 * DAY + 3600), {0: 2, 1: 2})

    def test_the_same_history_again(self):
        first = [self.snap(self.BASE + 3600 + k * DAY, lat=46 + k * 1e-3) for k in range(3)]
        self.load(*first)
        now = self.BASE + 3 * DAY + 3600
        self.assertEqual(self.days(now), {0: 1, 1: 1, 2: 1})
        got = self.load(*first)
        self.assertEqual((got["imported"], got["duplicates"], got["on_archived_days"]), (0, 3, 0))
        self.store.prune(1, now=now)
        got = self.load(*first)
        self.assertEqual((got["imported"], got["duplicates"], got["on_archived_days"]), (0, 1, 2))     # day 2 still raw
        self.assertEqual(self.days(now), {0: 1, 1: 1, 2: 1})

    def test_snapshots_at_the_same_moment_are_all_read(self):
        two = [self.snap(self.BASE), self.snap(self.BASE, "a00002")]
        self.assertEqual(self.load(*two, *two)["imported"], 2)      # the same snapshot twice is still once

    def test_an_older_callsign_doesnt_replace_a_newer_one(self):
        from coverage3d.filters import Point
        p = lambda t, cs: Point(t, 0xA00001, cs, 0, 45.9, -122.6, 8000, None, 8000, False, -20.0, 20.0, 330.0, 1.0)
        self.store.insert_points([p(10000, "NEW123")])
        self.store.insert_points([p(5000, "OLD999")])
        self.assertEqual(self.store.db().execute("SELECT callsign, last_seen FROM aircraft").fetchall(), [("NEW123", 10000)])
        self.store.insert_points([p(12000, "NEWER1")])
        self.assertEqual(self.store.aircraft_name(0xA00001), "NEWER1")


if __name__ == "__main__":
    unittest.main()
