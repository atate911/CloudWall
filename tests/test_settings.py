import unittest
from pathlib import Path
from unittest import mock

from cloudwall.app.admin import Admin
from cloudwall.core import config, schema
from cloudwall.memory.store import Store
from cloudwall.operate import doctor, guide
from cloudwall.reference import placing

import support

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule


class ConfigMistakesTest(unittest.TestCase):
    def load(self, text):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write(text)
        self.addCleanup(Path(f.name).unlink)
        return config.load(f.name)

    def test_a_word_cloudwall_doesnt_know_is_left_out_by_name(self):
        for section, key, bad, toml, words in (
                ("flightradar24", "mode", "alwyas", '"alwyas"', "[flightradar24] mode must be"),
                ("kiosk", "view", "radr", '"radr"', "[kiosk] view must be"),
                ("map", "style", "sattelite", '"sattelite"', "[map] style must be"),
                ("map", "opacity", 4, "4", "[map] opacity must be from 0 to 1")):
            with self.assertLogs("cloudwall", "WARNING"):
                cfg = self.load(f"[{section}]\n{key} = {toml}")
            self.assertIn(words, cfg["_problems"][0])
            self.assertEqual(cfg[section][key], config.DEFAULTS[section][key])
            with self.assertRaises(ValueError):
                config.check(section, {key: bad})
        self.assertEqual(self.load('[flightradar24]\nmode = "Always"')["flightradar24"]["mode"], "always")

    def test_a_config_file_that_isnt_there_is_said_plainly(self):
        with self.assertRaises(ValueError) as e:
            config.load("/nonexistent/cloudwall.toml")
        self.assertIn("no such file", str(e.exception))

    def test_zip_beside_lat_and_lon_is_warned_about(self):
        with self.assertLogs("cloudwall", "WARNING") as logs:
            cfg = self.load('[home]\nzip = "97702"\nlat = 45.59\nlon = -122.47')
        self.assertEqual(cfg["home"]["lat"], 45.59)
        self.assertIn("ZIP code ignored", logs.output[0])

    def test_both_names_for_a_monthly_allowance_are_taken(self):
        from cloudwall.gather.flightradar24 import Flightradar24
        for name in ("monthly_credits", "monthly_limit"):
            cfg = self.load(f'[flightradar24]\n{name} = 30000')
            self.assertEqual(Flightradar24(cfg, Store(":memory:")).monthly_limit, 30000)

    def test_a_written_config_is_readable_by_its_owner_only(self):
        import os
        import stat
        import tempfile
        from cloudwall.operate import privatelink
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            privatelink.write_key(p, "tafo-kemi-luza-nobe")
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
            os.chmod(p, 0o644)
            privatelink.write_key(p, "")
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640)   # the group keeps its read
            path, _ = config.init(Path(d, "new.toml"))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


class DatabaseTest(unittest.TestCase):
    def test_a_file_is_migrated_once_and_says_so(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d, "logbook.db"))
            s = Store(path)
            self.assertEqual(s.version, 4)
            s.close()
            s = Store(path)
            self.assertEqual(s.version, 4)
            s.close()

    def test_a_damaged_file_is_set_aside_not_fatal(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "logbook.db")
            path.write_bytes(b"this is not a database at all" * 100)
            with self.assertLogs("cloudwall.db", "ERROR") as logs:
                s = Store(str(path))
            self.addCleanup(s.close)
            self.assertEqual(s.count("1"), 0)
            self.assertEqual(len(list(Path(d).glob("logbook.db.damaged-*"))), 1)
            self.assertIn("moved aside", logs.output[0])

    def test_a_logbook_that_is_only_busy_is_left_alone(self):
        import sqlite3
        import tempfile
        from cloudwall.core import db
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "logbook.db")
            other = sqlite3.connect(path)
            self.addCleanup(other.close)
            other.execute("CREATE TABLE t (x)")
            other.execute("BEGIN EXCLUSIVE")
            real = db._connect

            def impatient(p):                  # _connect without its 5 s busy wait
                c = sqlite3.connect(p, check_same_thread=False, timeout=0)
                try:
                    c.execute("PRAGMA journal_mode=WAL")
                except sqlite3.Error:
                    c.close()
                    raise
                return c
            db._connect = impatient
            try:
                self.assertRaises(sqlite3.OperationalError, db.open_or_set_aside, path)
            finally:
                db._connect = real
            self.assertEqual(list(Path(d).glob("logbook.db.damaged-*")), [])


class LogbookKeptTest(unittest.TestCase):
    def test_the_logbooks_answer_is_kept_until_a_flyover_changes_it(self):
        s = Store(":memory:")
        self.addCleanup(s.close)
        sid = s.add_sighting(ts=1.0, day="2026-11-27", hex="a1", callsign="ASA1", type="B738")
        first = s.logbook("2026-11-27")
        first["recent"][0]["callsign"] = "scribbled on"            # a caller's own copy
        asked = []
        real, s._logbook = s._logbook, lambda day, tz: asked.append(day) or real(day, tz)
        self.assertEqual(s.logbook("2026-11-27")["recent"][0]["callsign"], "ASA1")
        self.assertEqual(asked, [])
        s.update_sighting(sid, alt_ft=3000)
        s.add_sighting(ts=2.0, day="2026-11-27", hex="b2", callsign="UAL2", type="A320")
        self.assertEqual((s.logbook("2026-11-27")["today"], s.logbook("2026-11-28")["today"]), (2, 0))
        self.assertEqual(asked, ["2026-11-27", "2026-11-28"])


class SettingsFileTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "config.toml"

    def test_a_list_over_several_lines_is_replaced_whole(self):
        import tomllib
        self.path.write_text(schema.starter())
        config.write_setting(self.path, "source", "urls", ["http://pi:8080/data/aircraft.json"])
        got = tomllib.loads(self.path.read_text())
        self.assertEqual(got["source"]["urls"], ["http://pi:8080/data/aircraft.json"])
        self.assertIs(got["source"]["merge"], False)              # the line after the list is still there
        config.remove_setting(self.path, "source", "urls")
        self.assertNotIn("urls", tomllib.loads(self.path.read_text())["source"])

    def test_a_list_over_several_lines_is_taken_out_whole(self):
        import tomllib
        self.path.write_text('[source]\nurls = [\n  "https://a.example/{lat}",\n  "https://b.example/{lat}",\n]\nmerge = true\n')
        config.remove_setting(self.path, "source", "urls")
        self.assertEqual(tomllib.loads(self.path.read_text()), {"source": {"merge": True}})

    def test_numbers_that_cannot_be_used_are_refused(self):
        self.path.write_text("[home]\nlat = 45.6\nlon = -122.6\n")
        for section, key, value in (("tracking", "poll_seconds", float("inf")), ("tracking", "radius_nm", float("nan")),
                                    ("home", "lat", 999), ("home", "lon", -181)):
            with self.assertRaises(ValueError, msg=(section, key, value)):
                config.write_setting(self.path, section, key, value)
        config.write_setting(self.path, "home", "lon", -122.474)
        self.assertEqual(config.load(self.path)["home"]["lon"], -122.474)

    def test_settings_asked_for_while_they_are_read_are_never_none(self):
        import threading
        import time
        from unittest import mock
        self.path.write_text("[radio]\nenabled = true\n")
        saved = config.Saved({"_path": str(self.path)})
        real, reading = config.load, threading.Event()

        def slow(path):
            reading.set()
            time.sleep(0.3)
            return real(path)
        with mock.patch.object(config, "load", slow):
            first = threading.Thread(target=saved.cfg)
            first.start()
            reading.wait(5)
            got = saved.cfg()
            first.join()
        self.assertIsNotNone(got)
        self.assertIs(saved.cfg()["radio"]["enabled"], True)


class SavedAtOnceTest(unittest.TestCase):
    """Settings saved at the same moment, by the server's threads or the command line, all land."""

    def setUp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "config.toml"

    def test_saves_from_many_threads_all_land(self):
        import threading
        import tomllib
        changes = [("kiosk", "tracks", False), ("map", "opacity", 0.8), ("tracking", "radius_nm", 20),
                   ("kiosk", "range_nm", 10), ("map", "style", None)]
        torn = []
        for _ in range(40):
            self.path.write_text('[home]\nlat = 45.6\nlon = -122.5\n[kiosk]\ntracks = true\n[map]\nopacity = 0.45\nstyle = "dark"\n')
            gate = threading.Barrier(len(changes) + 1)

            def save(section, key, value):
                gate.wait()
                if value is None:
                    config.remove_setting(self.path, section, key)
                else:
                    config.write_setting(self.path, section, key, value)

            def read():
                gate.wait()
                for _ in range(20):
                    try:
                        tomllib.loads(self.path.read_text())
                    except tomllib.TOMLDecodeError as e:
                        torn.append(e)
            threads = [threading.Thread(target=save, args=c) for c in changes] + [threading.Thread(target=read)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            got = config.load(self.path)
            self.assertEqual((got["kiosk"]["tracks"], got["map"]["opacity"], got["tracking"]["radius_nm"], got["kiosk"]["range_nm"]),
                             (False, 0.8, 20, 10))
            self.assertNotIn("style", tomllib.loads(self.path.read_text())["map"])
        self.assertEqual(torn, [])
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["config.toml", "config.toml.before", "config.toml.lock"])

    def test_saves_from_two_programs_at_once_all_land(self):
        import subprocess
        import sys
        import time
        root = Path(__file__).resolve().parent.parent
        self.path.write_text("[home]\nlat = 45.6\nlon = -122.5\n")
        code = ("import sys, time; sys.path.insert(0, {root!r}); from cloudwall.core import config\n"
                "time.sleep(max(0, {start} - time.time()))\n"
                "for i in range(60): config.write_setting({path!r}, {section!r}, {key!r}, {value})")
        start = time.time() + 1                 # both under way before either writes
        runs = [subprocess.Popen([sys.executable, "-c", code.format(root=str(root), path=str(self.path), start=start, section=s, key=k, value=v)])
                for s, k, v in (("map", "opacity", "i / 100"), ("tracking", "radius_nm", "i + 1"))]
        self.assertEqual([r.wait(60) for r in runs], [0, 0])
        got = config.load(self.path)
        self.assertEqual((got["map"]["opacity"], got["tracking"]["radius_nm"]), (0.59, 60))


class HalfAHomeTest(unittest.TestCase):
    """A house given only its latitude, or only its longitude, would sit on the placeholder's other one."""

    def setUp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "config.toml"

    def test_the_file_is_refused_and_the_last_that_started_is_used(self):
        from cloudwall.app import main as M
        for text in ("[home]\nlat = 30.1\n", "[home]\nlon = -97.7\n", '[home]\nzip = "78701"\nlat = 30.27\n'):
            self.path.write_text(text)
            with self.assertRaisesRegex(ValueError, r"\[home\] has (lat but no lon|lon but no lat): give both", msg=text):
                config.load(self.path)
        self.path.write_text('[home]\nzip = "78701"\n')
        M.keep_good(str(self.path))
        config.write_setting(self.path, "home", "lat", 30.27)
        with self.assertLogs("cloudwall", "ERROR"):
            cfg, from_good = M.load_settings(str(self.path))
        self.assertTrue(from_good)
        self.assertEqual(placing.places(cfg)[0]["home"]["zip"], "78701")
        self.assertIn("has lat but no lon", cfg["_problems"][0])

    def test_the_control_board_saves_both_or_neither(self):
        import tomllib
        from cloudwall.app.admin import Admin
        self.path.write_text('[home]\nzip = "78701"\n')
        admin = Admin(config.load(self.path), [])
        home = lambda: tomllib.loads(self.path.read_text()).get("home", {})
        for body in ({"value": 30.27}, {"value": "30.27"}, {"value": 30.27, "lon": None}):
            with self.assertRaisesRegex(ValueError, "Latitude and longitude are saved together: use Move it on the map"):
                admin.set_setting({"section": "home", "key": "lat", **body})
        self.assertEqual(home(), {"zip": "78701"})
        with self.assertRaisesRegex(ValueError, "lon must be from -180 to 180"):          # neither is written
            admin.set_setting({"section": "home", "key": "lat", "value": 30.27, "lon": -197.74})
        self.assertEqual(home(), {"zip": "78701"})
        admin.set_setting({"section": "home", "key": "lat", "value": 30.27, "lon": -97.74})       # the map's move
        self.assertEqual(home(), {"zip": "78701", "lat": 30.27, "lon": -97.74})
        admin.set_setting({"section": "home", "key": "lat", "value": "30.3"})                     # typed, beside the other
        with self.assertRaisesRegex(ValueError, "saved together"):
            admin.set_setting({"section": "home", "key": "lon", "value": None})
        self.assertEqual(home(), {"zip": "78701", "lat": 30.3, "lon": -97.74})
        admin.set_setting({"section": "home", "key": "lat", "value": None, "lon": None})          # the move undone
        self.assertEqual(home(), {"zip": "78701"})
        self.assertEqual(placing.places(config.load(self.path))[0]["home"]["zip"], "78701")

    def test_the_file_never_holds_half_a_home_between_writes(self):
        self.path.write_text('[home]\nzip = "78701"\n')
        real, written = config._replace, []

        def replace(path, new, st):
            real(path, new, st)
            written.append(config.load(path)["home"])       # what the settings watcher may read at any moment
        with mock.patch.object(config, "_replace", replace):
            Admin(config.load(self.path), []).set_setting({"section": "home", "key": "lat", "value": 30.27, "lon": -97.74})
            guide.answer("settings.placeholder", "home", "45.63, -122.66", doctor.Context(str(self.path), True))
        self.assertEqual([(h["lat"], h["lon"]) for h in written], [(30.27, -97.74), (45.63, -122.66)])


class SmallFixesTest(unittest.TestCase):
    def test_an_airport_named_by_its_iata_code_alone(self):
        ap = placing.complete_airport({"icao": "auto", "iata": "PDX"}, {"lat": 45.6, "lon": -122.6}, 15)
        self.assertEqual((ap["icao"], ap["iata"]), ("KPDX", "PDX"))

    def test_a_report_hides_every_address_and_key(self):
        from cloudwall.operate.cli import mask
        text = ('[home]\nzip = "98683"\nlat = 45.61234\n[source]\nurls = [\n  "http://user:pw@10.0.0.5:8080/data/aircraft.json",\n]\n'
                '[alerts]\nnotify_url = "https://ntfy.sh/my-secret-topic"\n[receiver]\nhome_url = "http://10.0.0.5"\n'
                '[server]\nkey = "abcdefghijklmnop"\naddress = "wall.example.org"\nport = 5050\n')
        out = mask(text)
        for secret in ("98683", "10.0.0.5", "user:pw", "my-secret-topic", "abcdefghijklmnop", "wall.example.org", "45.61234"):
            self.assertNotIn(secret, out)
        self.assertIn("lat = 45.61", out)
        self.assertIn("port = 5050", out)


if __name__ == "__main__":
    unittest.main()
