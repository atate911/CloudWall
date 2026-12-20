import ast
import re
import json
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path

from cloudwall.core import config, health, schema, troubles
from cloudwall.core.health import OK
from cloudwall.gather import feeds
from cloudwall.memory.incidents import Incidents
from cloudwall.memory.store import Store

PACKAGE = Path(__file__).resolve().parent.parent / "cloudwall"


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class FakeActivity:
    def idle(self):
        return False


class FakeTracker:
    def __init__(self, clock):
        self.status = {"ok": True, "updated": clock(), "error": None, "storage": None}
        self.storage_error = None
        self.vitals = {"since": clock(), "updates": 0, "aircraft": 0, "closest_nm": None}


class FakePlace:
    def __init__(self, clock, source=None, pid="home"):
        self.id, self.name = pid, "Home"
        self.cfg = config.load(None)
        self.activity = FakeActivity()
        self.when_idle = "pause"
        self.tracker = FakeTracker(clock)
        self.source = source
        self.weather = None
        self.restarts = []
        self.threads = []
        self.store = None


def watch(places, cfg=None, **kw):
    from cloudwall.app.watch import Watch
    cfg = cfg or config.load(None)
    cfg["home"] = dict(cfg["home"], lat=45.6, lon=-122.6)      # not the placeholder
    return Watch(cfg, places, **kw)


class CatalogueTest(unittest.TestCase):
    def test_every_problem_says_what_it_means_and_what_to_do(self):
        for code, t in troubles.CATALOGUE.items():
            self.assertTrue(t.title and t.means and t.steps, code)

    def test_every_code_a_check_names_is_in_the_catalogue(self):
        named = set()
        for p in PACKAGE.rglob("*.py"):
            for node in ast.walk(ast.parse(p.read_text())):
                if (isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) == "trouble"
                        and node.args and isinstance(node.args[0], ast.Constant)):
                    named.add(node.args[0].value)
        self.assertTrue(named)
        self.assertEqual(sorted(named - set(troubles.CATALOGUE)), [])

    def test_every_repair_named_exists(self):
        from cloudwall.operate import repair
        for code, t in troubles.CATALOGUE.items():
            if t.repair:
                self.assertIn(t.repair, repair.REPAIRS, code)


class MonitorTest(unittest.TestCase):
    def test_a_problem_starts_goes_on_and_ends_once_each(self):
        clock = Clock()
        with tempfile.TemporaryDirectory() as d:
            log = Incidents(str(Path(d, "health.db")))
            m = health.Monitor(log, clock)
            down = health.trouble("feeds.receiver-down", "your receiver hasn't answered for 3 min")
            with self.assertLogs("cloudwall.health", "WARNING") as said:
                self.assertEqual(m.observe([down]), [("started", down)])
            self.assertEqual(len(said.output), 1)
            clock.t += 30
            self.assertEqual(m.observe([down]), [])
            clock.t += 30
            self.assertEqual([c[0] for c in m.observe([health.ok("feeds", "answering")])], ["ended"])
            [row] = log.recent()
            self.assertEqual((row["code"], row["ended"] - row["started"]), ("feeds.receiver-down", 60))
            log.close()

    def test_a_major_problem_is_said_loudly(self):
        m = health.Monitor()
        with self.assertLogs("cloudwall.health", "ERROR") as said:
            m.observe([health.trouble("feeds.no-positions", "Home: no positions for 300 s")])
        self.assertIn("feeds.no-positions", [f.code for f in m.majors()])
        self.assertIn("no positions", said.output[0])
        self.assertEqual(m.summary()["major_title"], "no positions are arriving")

    def test_the_report_says_the_subtle_ones_look_right_but_arent(self):
        text = health.render([health.trouble("receiver.deaf", "your receiver: 0 aircraft, the public feed 23")])
        self.assertIn("looks right on the screens, but isn't", text)
        self.assertIn("1. ", text)


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def merged_place(self):
        m = feeds.Merged(["http://rx/data/aircraft.json", "https://pub/{lat}/{lon}/{radius}"], clock=self.clock)
        self.addCleanup(m.close)
        return FakePlace(self.clock, m), m

    def answer(self, feed, n, moving=True, now=None, seen_pos=0.5, same_positions=False, stamped=True):
        data = {"now": now if now is not None else self.clock(),
                "aircraft": [{"hex": f"a{i:05x}", "lat": 45.6 + (0 if same_positions else i * 0.01 + (self.clock() % 1000) * 1e-4),
                              "lon": -122.6, "gs": 300 if moving else 0, "alt_baro": 10000, "seen_pos": seen_pos}
                             for i in range(n)]}
        if not stamped:
            del data["now"]
        feed.vitals.answered(data, feeds.placed_with_times(data, self.clock()), self.clock(), "host")

    def codes(self, w):
        return {f.code for f in w.checks() if f.state != OK}

    def test_a_watched_board_with_no_positions_fails_loudly(self):
        place = FakePlace(self.clock)
        w = watch([place], clock=self.clock)
        w.checks()                                                      # as Watch.start does
        self.clock.t += 600
        self.assertIn("feeds.no-positions", self.codes(w))
        place.tracker.status["updated"] = self.clock()
        self.assertNotIn("feeds.no-positions", self.codes(w))

    def test_a_feed_that_refuses_this_server_is_said_with_what_to_do(self):
        place, m = self.merged_place()
        place.source = m
        m.public.state["https://pub/{lat}/{lon}/{radius}"].update(refused=403, rest_until=self.clock() + 900,
                                                                why="it answers only the addresses that feed it")
        w = watch([place], clock=self.clock)
        [found] = [f for f in w.checks() if f.code == "feeds.refused"]
        self.assertIn("pub refuses this server: it answers only the addresses that feed it", found.summary)
        m.public.state["https://pub/{lat}/{lon}/{radius}"]["via"] = "station"
        self.assertNotIn("feeds.refused", self.codes(w))

    def test_old_flyovers_and_calls_are_deleted_a_few_times_a_day(self):
        from unittest import mock
        from cloudwall.app import watch as wmod
        from cloudwall.memory import store as smod
        place = FakePlace(self.clock)
        place.store = smod.Store(":memory:")
        now = time.time()
        for age in (400, 366, 10):
            place.store.add_sighting(ts=now - age * 86400, day="2026-01-01", hex=f"a{age}")
        pruned = []
        w = watch([place], clock=self.clock)
        w.calls = mock.Mock(prune=lambda keep: pruned.append(keep) or 0)
        w.checks()
        self.assertEqual(place.store.count("1=1"), 3)                   # not in the first minutes
        w.forgot_at -= wmod.FORGET_EVERY_S
        old, smod.COMPACT_AFTER = smod.COMPACT_AFTER, 2
        try:
            with self.assertLogs("cloudwall", "INFO") as said:
                w.checks()
        finally:
            smod.COMPACT_AFTER = old
        self.assertEqual([r["hex"] for r in place.store.query("SELECT hex FROM sightings")], ["a10"])
        self.assertIn("2 flyovers older than 365 days deleted", said.output[0])
        self.assertEqual(pruned, [7])                                   # the radio's calls by their own limit
        w.forgot_at -= wmod.FORGET_EVERY_S
        w._saved.section = lambda name: {"keep_days": 0} if name == "storage" else {}
        w.checks()
        self.assertEqual(place.store.count("1=1"), 1)                   # 0: kept for ever

    def test_a_logbook_set_aside_at_start_is_said_with_both_files(self):
        place = FakePlace(self.clock)
        place.store = Store(":memory:")
        w = watch([place], clock=self.clock)
        self.assertNotIn("place.moved", self.codes(w))
        place.moved = "/var/lib/cloudwall/cloudwall-moved-20261214.db"
        [found] = [f for f in w.checks() if f.code == "place.moved"]
        self.assertIn("set aside as /var/lib/cloudwall/cloudwall-moved-20261214.db, and its logbook :memory: started again", found.summary)
        self.assertIn("location", schema.pages_of("place.moved", found.part))

    def test_a_logbook_that_couldnt_be_set_aside_is_said(self):
        place = FakePlace(self.clock)
        w = watch([place], clock=self.clock)
        self.assertNotIn("place.not-set-aside", self.codes(w))
        place.unmoved = "Home: its logbook /var/lib/cloudwall/cloudwall.db holds the history of a home 900 nm away and couldn't be set aside"
        [found] = [f for f in w.checks() if f.code == "place.not-set-aside"]
        self.assertEqual(found.summary, place.unmoved)
        self.assertEqual(schema.pages_of("place.not-set-aside", found.part), ["location", "backups"])

    def test_weather_that_stops_arriving_is_said(self):
        place = FakePlace(self.clock)
        place.weather = {"station": "KPDX", "time": self.clock()}
        w = watch([place], clock=self.clock)
        w.checks()
        self.clock.t += 3600
        place.tracker.status["updated"] = self.clock()
        self.assertNotIn("weather.old", self.codes(w))                  # an hour old is how often a station reports
        self.clock.t += 3 * 3600
        place.tracker.status["updated"] = self.clock()
        [found] = [f for f in w.checks() if f.code == "weather.old"]
        self.assertIn("KPDX is 4 h old", found.summary)
        place.weather = {"station": "KPDX", "time": self.clock()}
        self.assertNotIn("weather.old", self.codes(w))

    def test_a_screen_opening_after_an_idle_pause_is_no_alarm(self):
        place = FakePlace(self.clock)
        idle = [True]
        place.activity.idle = lambda: idle[0]
        w = watch([place], clock=self.clock)
        self.clock.t += 8 * 3600
        self.assertNotIn("feeds.no-positions", self.codes(w))
        idle[0] = False
        self.clock.t += 2
        self.assertNotIn("feeds.no-positions", self.codes(w))
        self.clock.t += 30
        self.assertNotIn("feeds.no-positions", self.codes(w))
        self.clock.t += 120
        self.assertIn("feeds.no-positions", self.codes(w))

    def test_a_frozen_feed_is_found(self):
        place, m = self.merged_place()
        w = watch([place], clock=self.clock)
        made = self.clock()
        for _ in range(4):
            self.answer(m.receiver, 12, now=made)
            self.answer(m.public, 12)
            self.clock.t += 5
        self.assertIn("feeds.frozen", self.codes(w))

    def test_one_aircraft_out_of_range_isnt_a_frozen_feed(self):
        """Its one aircraft out of range, listed at its last position as it ages; each answer is fresh."""
        place, m = self.merged_place()
        w = watch([place], clock=self.clock)
        for i in range(6):
            self.answer(m.receiver, 1, same_positions=True, seen_pos=5 * i)
            self.answer(m.public, 1)
            self.clock.t += 5
        self.assertNotIn("feeds.frozen", self.codes(w))

    def test_a_feed_with_no_time_stamp_is_judged_by_many_moving_aircraft(self):
        place, m = self.merged_place()
        w = watch([place], clock=self.clock)
        for _ in range(4):
            self.answer(m.public, 12, same_positions=True, stamped=False)
            self.answer(m.receiver, 12)
            self.clock.t += 5
        self.assertIn("feeds.frozen", self.codes(w))

    def test_parked_aircraft_answering_the_same_isnt_frozen(self):
        place, m = self.merged_place()
        w = watch([place], clock=self.clock)
        for _ in range(4):
            self.answer(m.public, 12, moving=False, same_positions=True)
            self.answer(m.receiver, 12)
            self.clock.t += 5
        self.assertNotIn("feeds.frozen", self.codes(w))

    def test_a_deaf_receiver_is_found_after_a_while_not_at_once(self):
        place, m = self.merged_place()
        w = watch([place], clock=self.clock)
        found = []
        for i in range(12):
            self.answer(m.public, 25)
            self.answer(m.receiver, 0)
            found.append("receiver.deaf" in self.codes(w))
            self.clock.t += 30
        self.assertFalse(any(found[:5]))
        self.assertTrue(found[-1])

    def test_a_receiver_down_is_said_as_such_after_a_blip(self):
        place, m = self.merged_place()
        w = watch([place], clock=self.clock)
        self.answer(m.public, 10)
        m.receiver.vitals.failed(ConnectionRefusedError("refused"), self.clock())
        self.assertNotIn("feeds.receiver-down", self.codes(w))
        self.clock.t += 300
        self.answer(m.public, 10)
        self.assertIn("feeds.receiver-down", self.codes(w))

    def test_clocks_that_disagree_and_lagging_positions(self):
        place, m = self.merged_place()
        w = watch([place], clock=self.clock)
        self.answer(m.public, 10, now=self.clock() + 40)
        self.answer(m.receiver, 10, seen_pos=12)
        codes = self.codes(w)
        self.assertIn("clock.skew", codes)
        self.assertIn("receiver.lagging", codes)

    def test_only_the_aircraft_near_say_whether_positions_arrive_late(self):
        place, m = self.merged_place()
        near = [{"hex": f"b{i}", "lat": 45.6, "lon": -122.6, "seen_pos": 0.4} for i in range(4)]
        far = [{"hex": f"c{i}", "lat": 47.6, "lon": -120.0, "seen_pos": 40} for i in range(9)]
        data = {"now": self.clock(), "aircraft": near + far}
        m.receiver.vitals.answered(data, feeds.placed_with_times(data, self.clock()), self.clock(), "host", near=(45.6, -122.6, 30))
        self.assertEqual(m.receiver.vitals.lag_s, 0.4)
        self.assertNotIn("receiver.lagging", self.codes(watch([place], clock=self.clock)))

    def test_a_house_no_aircraft_comes_near(self):
        place = FakePlace(self.clock)
        place.tracker.vitals.update(aircraft=5000, closest_nm=22.0)
        w = watch([place], clock=self.clock)
        self.clock.t += 4 * 3600
        place.tracker.status["updated"] = self.clock()
        self.assertIn("home.suspect", self.codes(w))

    def test_sample_routes_a_demo_and_a_placeholder_house(self):
        class Provider:
            enabled, sandbox, label, unit = True, True, "Flightradar24", "credits"

            def status(self):
                return {"problem": None, "period_budget": None}
        w = watch([], provider=Provider(), demo=True, clock=self.clock)
        codes = self.codes(w)
        self.assertIn("routes.sandbox", codes)
        self.assertIn("display.demo", codes)
        w.cfg["home"] = dict(config.DEFAULTS["home"])
        w.demo = False
        self.assertIn("settings.placeholder", self.codes(w))

    def test_a_settings_file_changed_under_it(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            home = "[home]\nlat = 45.6\nlon = -122.6\n"                                    # as watch() sets it
            p.write_text(home + "[tracking]\nradius_nm = 15\n")
            cfg = config.load(p)
            w = watch([], cfg=cfg, clock=self.clock)
            self.assertNotIn("settings.changed", self.codes(w))
            p.write_text(home + "[tracking]\nradius_nm = 15\n[radio]\nenabled = true\n")    # the radio: no restart needed
            os.utime(p, (time.time() + 3, time.time() + 3))
            self.assertNotIn("settings.changed", self.codes(w))
            p.write_text("[tracking]\nradius_nm = 20\n")
            os.utime(p, (time.time() + 5, time.time() + 5))
            self.assertIn("settings.changed", self.codes(w))
            p.write_text("[tracking]\nradius_nm = \"far\"\n")
            os.utime(p, (time.time() + 10, time.time() + 10))
            found = [f for f in w.checks() if f.code == "settings.changed-broken"]
            self.assertTrue(found and found[0].major)

    def test_a_logbook_that_keeps_failing_is_reopened(self):
        with tempfile.TemporaryDirectory() as d:
            place = FakePlace(self.clock)
            place.store = Store(str(Path(d, "cloudwall.db")))
            self.addCleanup(place.store.close)
            reopened = []
            real = place.store.reopen
            place.store.reopen = lambda: (reopened.append(1), real())
            place.tracker.storage_error = "the logbook couldn't be saved (OperationalError: disk I/O error)"
            w = watch([place], clock=self.clock)
            with self.assertLogs("cloudwall.health", "WARNING"):
                for _ in range(4):
                    w.check_once()
            self.assertEqual(reopened, [1])

    def test_a_check_that_trips_doesnt_stop_the_watcher(self):
        place = FakePlace(self.clock)
        place.tracker = None
        w = watch([place], clock=self.clock)
        found = w.checks()
        self.assertTrue(any("check itself failed" in f.summary for f in found))


class IdleWeatherTest(unittest.TestCase):
    """Weather is fetched only while a screen is open, in "log" mode too: an old report with none open is no fault."""

    def setUp(self):
        self.clock = Clock()
        self.place = FakePlace(self.clock)
        self.place.weather = {"station": "KPDX", "time": self.clock()}
        self.idle = [True]
        self.place.activity.idle = lambda: self.idle[0]

    def codes(self, w, hours):
        self.clock.t += hours * 3600
        self.place.tracker.status["updated"] = self.clock()          # positions keep arriving
        return {f.code for f in w.checks() if f.state != OK} & {"weather.old", "weather.stale", "feeds.no-positions"}

    def test_logging_with_no_screen_open_says_nothing_of_the_weather(self):
        self.place.when_idle = "log"
        w = watch([self.place], clock=self.clock)
        w.checks()
        self.assertEqual([self.codes(w, h) for h in (0.5, 3, 5)], [set(), set(), set()])
        self.place.weather = None
        self.assertEqual(self.codes(w, 1), set())

    def test_positions_are_still_judged_while_logging(self):
        self.place.when_idle = "log"
        w = watch([self.place], clock=self.clock)
        w.checks()
        self.clock.t += 600
        self.assertIn("feeds.no-positions", {f.code for f in w.checks() if f.state != OK})

    def test_a_screen_opening_gives_the_weather_time_to_come(self):
        for mode in ("log", "pause"):
            self.place.when_idle, self.idle[0] = mode, True
            self.place.weather = {"station": "KPDX", "time": self.clock()}
            w = watch([self.place], clock=self.clock)
            self.assertEqual(self.codes(w, 8), set(), mode)
            self.idle[0] = False
            self.assertEqual(self.codes(w, 0.1), set(), mode)
            self.assertEqual(self.codes(w, 0.3), {"weather.old", "weather.stale"}, mode)


class SystemdTest(unittest.TestCase):
    def test_systemd_is_told(self):
        from cloudwall.app import watch as W
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "notify")
            s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            s.bind(path)
            self.addCleanup(s.close)
            os.environ["NOTIFY_SOCKET"] = path
            try:
                self.assertTrue(W.sd_notify("READY=1"))
                self.assertEqual(s.recv(100), b"READY=1")
            finally:
                del os.environ["NOTIFY_SOCKET"]
        self.assertFalse(W.sd_notify("READY=1"))


class SchemaTest(unittest.TestCase):
    def test_every_setting_is_explained(self):
        from cloudwall.core import schema
        described = {(s.name, st.key) for s in schema.SECTIONS for st in s.settings}
        missing = [(sec, key) for sec, keys in config.DEFAULTS.items() for key in keys if (sec, key) not in described]
        self.assertEqual(missing, [], "add these to core/schema.py, with what they do")
        pages = {p.id for p in schema.PAGES}
        for s in schema.SECTIONS:
            self.assertIn(s.page, pages)
            for st in s.settings:
                self.assertTrue(st.label and len(st.help) > 20, (s.name, st.key))
                self.assertIn(st.page or s.page, pages)

    def test_every_problem_has_a_page_and_every_page_named_is_one(self):
        from cloudwall.core import schema, troubles
        titles = {p.title for p in schema.PAGES}
        self.assertEqual({p.group for p in schema.PAGES}, {g for g, _ in schema.GROUPS})
        for code, t in troubles.CATALOGUE.items():
            self.assertTrue(schema.pages_of(code, code.split(".")[0]), f"{code}: which page of the board shows it? (schema.PAGES)")
            for words in (*t.steps, t.means):
                for name in re.findall(r"(?:board's|the) ((?:[A-Z][\w-]*(?: & | )?)+) page", words):
                    self.assertIn(name.strip(), titles, f"{code} names a page the board doesn't have")
        for path in ("app/admin.py", "app/station.py", "app/main.py", "operate/install.py"):
            for name in re.findall(r"board's ((?:[A-Z][\w-]*(?: & | )?)+) page", (Path(config.__file__).parent.parent / path).read_text()):
                self.assertIn(name.strip(), titles, f"{path} names a page the board doesn't have")

    def test_secrets_are_never_shown_back(self):
        from cloudwall.core import schema
        cfg = config.load(None)
        cfg["flightradar24"]["api_key"] = "fr24-secret"
        text = repr(schema.describe(cfg))
        self.assertNotIn("fr24-secret", text)
        [fr] = [s for s in schema.describe(cfg) if s["name"] == "flightradar24"]
        self.assertEqual(fr["settings"][0]["value"], {"set": True})


class AlertWordsTest(unittest.TestCase):
    def test_an_ntfy_topic_gets_words_and_a_webhook_the_json(self):
        from unittest import mock
        from cloudwall.core import http
        got = []

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return b"ok"

        def urlopen(req, timeout=None):
            got.append(req)
            return Answer()
        body = {"event": "started", "major": False, "title": "Garage Pi hasn't reported for 6 min",
                "means": "This page can't see the receiver.", "steps": ["Check it's on."]}
        with mock.patch("urllib.request.urlopen", urlopen):
            http.post_alert("https://ntfy.sh/my-topic", body)
            http.post_alert("https://ntfy.sh/my-topic", {**body, "event": "ended", "title": "the receiver is at 81 °C"})
            http.post_alert("https://hooks.example/cw", body)
        self.assertEqual(got[0].data.decode(), "This page can't see the receiver.\nTo fix: Check it's on.")
        self.assertEqual(got[0].get_header("Title"), "Garage Pi hasn't reported for 6 min")
        self.assertTrue(got[1].get_header("Title").startswith("=?UTF-8?B?"))          # headers are latin-1: RFC 2047 encoded
        self.assertEqual(got[1].get_header("Tags"), "white_check_mark")
        self.assertEqual(json.loads(got[2].data)["title"], body["title"])


if __name__ == "__main__":
    unittest.main()
