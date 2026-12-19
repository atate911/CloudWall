import array
import json
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from collections import namedtuple
from pathlib import Path
from unittest import mock

from cloudwall.core import config, health
from cloudwall.operate import doctor, install as inst
from cloudwall.operate.survey import Machine
from cloudwall.operate.system import System
from cloudwall.sense import station

Disk = namedtuple("Disk", "total used free")
NOW = 1_800_000_000.0


class Pi:
    """Weak supply, hot, clock adrift, card nearly full, DVB driver loaded, readsb failed with
    2-minute-old data, FlightAware down."""

    def __init__(self, **over):
        self.cmds = {
            ("vcgencmd", "get_throttled"): "throttled=0x50005\n",
            ("vcgencmd", "measure_temp"): "temp=81.2'C\n",
            ("timedatectl", "show", "-p", "NTPSynchronized", "--value"): "no\n",
            ("lsusb",): "Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub\n"
                        "Bus 001 Device 003: ID 0bda:2832 Realtek Semiconductor Corp. RTL2832U DVB-T\n",
        }
        self.units = {"readsb": "failed", "piaware": "active", "adsb-tunnel": "active"}
        self.files = {"/proc/device-tree/model": "Raspberry Pi 4 Model B Rev 1.4\0",
                      "/proc/modules": "dvb_usb_rtl28xxu 28672 0 - Live 0x0\nsnd 1 0 - Live\n",
                      "/proc/uptime": "3600.5 1000.0\n",
                      "/run/piaware/status.json": json.dumps({"adept": {"status": "red", "message": "Not connected to FlightAware"}})}
        self.pages = {"http://127.0.0.1:8080/data/aircraft.json": {"now": NOW - 120, "messages": 5, "aircraft": [{"hex": "a", "lat": 1}, {"hex": "b"}]},
                      "http://127.0.0.1:8080/data/stats.json": {"gain_db": 43.9},
                      "http://127.0.0.1:8754/monitor.json": {"feed_status": "connected", "feed_alias": "KPDX229"}}
        self.free = 5
        self.dirs = {}
        self.__dict__.update(over)

    def run(self, cmd):
        if cmd[:2] == ["systemctl", "show"]:
            name = cmd[-1]
            return f"LoadState=loaded\nActiveState={self.units[name]}\n" if name in self.units else "LoadState=not-found\nActiveState=inactive\n"
        return self.cmds.get(tuple(cmd))

    def read(self, path):
        return self.files.get(path)

    def get(self, url, timeout=4):
        return self.pages.get(url)

    def facts(self):
        return station.facts(run=self.run, read=self.read, get=self.get, disk=lambda p: Disk(100, 100 - self.free, self.free),
                             exists=lambda p: p == "/opt/adsb", now=lambda: NOW, ls=self.dirs.get, which=lambda n: None)


class FactsTest(unittest.TestCase):
    def test_what_a_pi_says_about_itself(self):
        f = Pi().facts()
        self.assertEqual(f["board"], "Raspberry Pi 4 Model B Rev 1.4")
        self.assertEqual((f["image"], f["throttled"], f["temp_c"], f["clock_synced"]), ("adsb.im", 0x50005, 81.2, False))
        self.assertEqual([s["id"] for s in f["sdr"]], ["0bda:2832"])
        self.assertTrue(f["dvb_driver"])
        self.assertEqual(f["units"], {"readsb": "failed", "piaware": "active", "adsb-tunnel": "active"})
        self.assertEqual((f["decoder"]["aircraft"], f["decoder"]["with_pos"], f["decoder"]["gain_db"]), (2, 1, 43.9))
        self.assertEqual(f["feeders"], {"flightaware": {"connected": False, "detail": "Not connected to FlightAware"},
                                        "flightradar24": {"connected": True, "detail": "connected KPDX229"}})
        self.assertIsNone(f["containers"])
        json.dumps(f)                                                                    # sent as JSON as it is

    def test_what_it_means(self):
        found = {x.code: x for x in station.findings(Pi().facts(), now=NOW)}
        self.assertEqual(found["receiver.undervoltage"].state, health.FAIL)
        for code in ("receiver.throttled", "receiver.hot", "receiver.clock", "receiver.disk", "receiver.dvb-driver",
                     "receiver.service-failed", "receiver.decoder-stuck", "receiver.feeder-down"):
            self.assertIn(code, found)
        self.assertTrue(found["receiver.clock"].subtle)                                 # MLAT looks right, isn't
        self.assertIn("FlightAware", found["receiver.feeder-down"].summary)
        oks = [x.summary for x in station.findings(Pi().facts(), now=NOW) if x.state == health.OK]
        self.assertIn("Flightradar24: connected", oks)
        for f in station.findings(Pi().facts(), now=NOW):
            self.assertEqual(f.part, "receiver")

    def test_a_well_receiver_has_nothing_to_say_against_it(self):
        pi = Pi(units={"readsb": "active", "dump1090-fa": "inactive", "adsb-tunnel": "active"}, free=60)
        pi.cmds.update({("vcgencmd", "get_throttled"): "throttled=0x0\n", ("vcgencmd", "measure_temp"): "temp=52.0'C\n",
                        ("timedatectl", "show", "-p", "NTPSynchronized", "--value"): "yes\n"})
        pi.files["/proc/modules"] = "snd 1 0 - Live\n"
        pi.files["/run/piaware/status.json"] = json.dumps({"adept": {"status": "green", "message": "Connected"}})
        pi.pages["http://127.0.0.1:8080/data/aircraft.json"]["now"] = NOW - 1
        bad = [x for x in station.findings(pi.facts(), now=NOW) if x.state != health.OK]
        self.assertEqual(bad, [])                       # dump1090-fa installed but stopped: fine

    def test_a_failing_sd_card_and_a_clock_off_the_walls(self):
        pi = Pi()
        pi.files["/proc/1/mounts"] = "rootfs / rootfs rw 0 0\n/dev/root / ext4 ro,noatime 0 0\n/dev/mmcblk0p1 /boot vfat rw 0 0\n"
        pi.dirs["/sys/fs/ext4"] = ["features", "mmcblk0p2"]
        pi.files["/sys/fs/ext4/mmcblk0p2/errors_count"] = "3\n"
        f = pi.facts()
        self.assertEqual((f["root_readonly"], f["fs_errors"]), (True, 3))
        found = {x.code: x for x in station.findings(f, now=NOW, skew=-600)}
        self.assertEqual(found["receiver.sd-failing"].state, health.FAIL)
        self.assertIn("10 min behind", found["receiver.clock-off"].summary)
        self.assertNotIn("receiver.clock-off", {x.code for x in station.findings(f, now=NOW, skew=20)})
        well = Pi()
        well.files["/proc/mounts"] = "/dev/root / ext4 ro,noatime 0 0\n"     # its own sandbox's view: not judged
        well.files["/proc/1/mounts"] = "/dev/root / ext4 rw,noatime 0 0\n"
        self.assertEqual((well.facts()["root_readonly"], well.facts()["fs_errors"]), (False, None))

    def test_whether_the_gain_is_automatic(self):
        from cloudwall.sense.station import gain_control
        def pi(files, dirs=None):
            d = {"/proc": ["1", "812"], **(dirs or {})}
            return gain_control(read=files.get, ls=d.get)
        readsb = lambda *args: "\0".join(["/usr/local/bin/readsb", "--device-type", "rtlsdr", *args]) + "\0"
        self.assertTrue(pi({"/proc/812/cmdline": readsb("--gain=auto")})["auto"])
        self.assertTrue(pi({"/proc/812/cmdline": readsb("--gain", "49.6", "--adaptive-range")})["auto"])
        self.assertEqual(pi({"/proc/812/cmdline": readsb("--gain", "-10")})["how"], "the stick's own AGC")
        fixed = {"/proc/812/cmdline": readsb("--gain", "40.2")}
        self.assertEqual(pi(fixed)["auto"], None)                                       # a number: maybe ultrafeeder's autogain set it
        self.assertTrue(pi(fixed, {"/opt/adsb/ultrafeeder/globe_history/autogain": ["gain"]})["auto"])
        self.assertTrue(pi({**fixed, "/opt/adsb/config/.env": "FEEDER_READSB_GAIN=autogain\n"})["auto"])
        self.assertEqual(pi({**fixed, "/opt/adsb/config/.env": 'FEEDER_READSB_GAIN="40.2"\n'}), {"auto": False, "how": "a fixed gain in adsb.im", "set": "40.2"})

    def test_dropped_samples_mlat_and_adsbim_updates(self):
        from cloudwall.sense import station as st
        ac = {"now": NOW, "aircraft": [{"hex": "a", "lat": 1, "type": "adsb_icao"}, {"hex": "b", "lat": 2, "type": "mlat"},
                                       {"hex": "c", "lat": 3, "mlat": ["lat", "lon"]}, {"hex": "d"}]}
        dec = st._decoder("x", ac, {"last15min": {"local": {"samples_processed": 970, "samples_dropped": 20, "samples_lost": 10}}})
        self.assertEqual((dec["mlat"], dec["dropped_pct"]), (2, 3.0))
        found = {x.code for x in st.findings({"host": "pi", "decoder": dict(dec, now=NOW)}, now=NOW)}
        self.assertIn("receiver.dropping", found)
        self.assertIsNone(st._decoder("x", ac, {})["dropped_pct"])
        # mlat-client runs in a container: read through /proc/PID/root
        cmd = "\0".join(["/usr/bin/python3", "/usr/bin/mlat-client", "--server", "feed.adsb.fi:31090", "--stats-json", "/run/mlat/fi.json"])
        files = {"/proc/77/cmdline": cmd, "/proc/77/root/run/mlat/fi.json": json.dumps({"now": NOW, "peer_count": 14, "bad_sync_timeout": 0})}
        got = st.sharing(read=files.get, ls={"/proc": ["77"]}.get, now=lambda: NOW, resolve=lambda h: set())
        self.assertEqual((got[0]["kind"], got[0]["peers"], got[0]["synced"]), ("mlat", 14, True))
        # the newest release is asked once a day
        st._latest[:] = [0, None]
        asked = []
        def get(url):
            asked.append(url)
            return {"tag_name": "v2.3.4"}
        older = st.adsbim(read={"/opt/adsb/adsb.im.version": "v2.3.1(stable)\n"}.get, get=get, now=lambda: NOW)
        self.assertEqual(older, {"version": "v2.3.1(stable)", "latest": "v2.3.4", "update": True})
        same = st.adsbim(read={"/opt/adsb/adsb.im.version": "v2.3.4"}.get, get=get, now=lambda: NOW + 60)
        self.assertFalse(same["update"])
        self.assertEqual(len(asked), 1)
        self.assertIsNone(st.adsbim(read={}.get, get=get, now=lambda: NOW))

    def test_under_voltage_since_it_started_is_worth_a_look_not_a_failure(self):
        pi = Pi()
        pi.cmds[("vcgencmd", "get_throttled")] = None
        pi.files["/sys/devices/platform/soc/soc:firmware/get_throttled"] = "50000\n"      # the firmware's file, no 0x
        f = pi.facts()
        self.assertEqual(f["throttled"], 0x50000)
        u = next(x for x in station.findings(f, now=NOW) if x.code == "receiver.undervoltage")
        self.assertEqual(u.state, health.WARN)

    def test_a_machine_that_isnt_a_receiver_says_nothing_of_what_it_hasnt(self):
        f = station.facts(run=lambda c: None, read=lambda p: None, get=lambda u: None, disk=lambda p: Disk(100, 50, 50),
                          exists=lambda p: False, now=lambda: NOW, ls=lambda p: None, which=lambda n: None)
        self.assertFalse(station.is_receiver(f))
        self.assertEqual([x.summary for x in station.findings(f)], ["SD card 50% used"])

    def test_where_the_wall_finds_the_station(self):
        cfg = config.load(None)
        cfg["source"].update(urls=["http://127.0.0.1:18080/data/aircraft.json"], merge=True)
        self.assertEqual(station.urls(cfg), ("http://127.0.0.1:18080", "http://127.0.0.1:18090", "http://127.0.0.1:18095"))
        cfg["receiver"]["url"] = "http://192.168.3.3:8080"
        self.assertEqual(station.urls(cfg)[2], "http://192.168.3.3:8095")
        cfg["receiver"]["station_url"] = "http://10.0.0.9:9000/"
        self.assertEqual(station.urls(cfg)[2], "http://10.0.0.9:9000")


class SharingTest(unittest.TestCase):
    def test_every_service_the_decoder_sends_to(self):
        files = {
            "/proc/101/cmdline": "/usr/local/bin/readsb\0--net\0--net-connector=feed.adsb.fi,30004,beast_reduce_plus_out,uuid=x\0"
                                 "--net-connector=feed1.adsbexchange.com,30004,beast_reduce_plus_out\0"
                                 "--net-connector=127.0.0.1,30005,beast_in\0--net-connector=new.example.net,1234,beast_out\0",
            # adsb.fi's (10.0.0.1:30004) up; ADSBexchange's not
            "/proc/101/net/tcp": "  sl  local_address rem_address   st\n   0: 0100007F:0001 0100000A:7534 01 0\n",
            "/proc/202/cmdline": "python3\0/usr/bin/mlat-client\0--input-type\0beast\0--server\0feed.adsb.fi:31090\0",
            "/proc/303/cmdline": "/usr/sbin/sshd\0",
        }
        addresses = {"feed.adsb.fi": {"10.0.0.1"}, "feed1.adsbexchange.com": {"10.0.0.2"}}
        got = station.sharing(read=files.get, ls=lambda path: ["101", "202", "303", "self"], resolve=lambda h: addresses.get(h, set()))
        self.assertEqual([(g["kind"], g["name"], g["connected"]) for g in got], [
            ("feed", "adsb.fi", True), ("feed", "ADSBexchange", False), ("feed", "new.example.net", False),
            ("mlat", "adsb.fi", None)])                    # mlat-client's can't be seen: not guessed
        self.assertIsNone(station.sharing(read=lambda p: None, ls=lambda p: ["1"], resolve=lambda h: set()))


class ServerTest(unittest.TestCase):
    def test_it_answers_what_it_knows_and_only_reads(self):
        from cloudwall.app.station import Station, make_server
        asked = []
        srv = make_server("127.0.0.1", 0, Station(gather=lambda: asked.append(1) or {"format": 1, "host": "pi"}))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        for _ in range(2):
            with urllib.request.urlopen(f"{base}/station.json") as r:
                self.assertEqual(json.loads(r.read()), {"format": 1, "host": "pi"})
        self.assertEqual(len(asked), 1)                                                  # cached
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(f"{base}/station.json", data=b"{}", method="POST"))
        self.assertEqual(e.exception.code, 405)


class MachineTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.said = []

    def system(self):
        return System(self.root, say=self.said.append)

    def at(self, p):
        return self.root / p.lstrip("/")


class InstallTest(MachineTest):
    def test_a_station_is_set_up_and_needs_no_settings(self):
        s = inst.install(inst.Options("station"), self.system())
        unit = self.at(inst.STATION_UNIT).read_text()
        for line in ("ExecStart=/usr/local/bin/cloudwall station", "User=cloudwall", "SupplementaryGroups=video plugdev", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK",
                     "ProtectSystem=strict", "Type=notify", "Restart=always"):
            self.assertIn(line, unit)
        self.assertTrue(self.at("/opt/cloudwall/current/cloudwall/sense/station.py").exists())
        self.assertFalse(self.at(inst.CONFIG).exists())
        self.assertFalse(self.at(inst.UNIT).exists())
        self.assertIn("run systemctl restart cloudwall-station", s.done)
        self.assertEqual(inst.install(inst.Options("station"), self.system()).done, [])

    def test_taking_it_off_leaves_a_wall_on_the_same_machine(self):
        inst.install(inst.Options("wall"), self.system())
        inst.install(inst.Options("station"), self.system())
        inst.uninstall("station", system=self.system())
        self.assertFalse(self.at(inst.STATION_UNIT).exists())
        self.assertTrue(self.at(inst.BIN).exists() and self.at(inst.UNIT).exists())
        inst.uninstall("wall", system=self.system())
        inst.install(inst.Options("station"), self.system())
        inst.uninstall("station", system=self.system())
        self.assertFalse(self.at(inst.BIN).exists() or self.at("/opt/cloudwall").exists())

    def test_upgrade_on_a_receiver_updates_its_station_and_sets_up_no_wall(self):
        from cloudwall.operate.upgrade import upgrade
        inst.install(inst.Options("station"), self.system())
        upgrade(self.system(), say=self.said.append)
        self.assertIn("Found: this receiver's CloudWall station", self.said)
        self.assertFalse(self.at(inst.UNIT).exists() or self.at(inst.CONFIG).exists())
        self.assertTrue(any("join it there" in x for x in self.said))
        self.at(inst.ETC + "/station.toml").write_text('wall = "https://wall.example"\n')
        self.said.clear()
        upgrade(self.system(), say=self.said.append)
        self.assertFalse(any("join it there" in x for x in self.said))

    def test_doctor_on_a_receiver_checks_the_receiver_not_a_walls_settings(self):
        inst.install(inst.Options("station"), self.system())
        found, _ = doctor.doctor(machine=Machine(self.root))
        self.assertIn("the CloudWall station is running (it reports this receiver to the wall)", [f.summary for f in found])
        self.assertFalse([f for f in found if f.part in ("settings", "feeds")])


class WallTest(unittest.TestCase):

    def cfg(self):
        cfg = config.load(None)
        cfg["receiver"]["station_url"] = "http://127.0.0.1:18095"
        return cfg

    def test_the_board_shows_what_the_station_says_and_what_it_means(self):
        from cloudwall.app.admin import Admin
        admin = Admin(self.cfg(), [])
        with mock.patch("cloudwall.core.http.get_json", lambda url, timeout=8: Pi().facts()):
            got = admin.station()
        self.assertEqual(got["station"]["host"], Pi().facts()["host"])
        self.assertIn("receiver.feeder-down", [f["code"] for f in got["station_findings"]])

    def test_the_watcher_raises_its_problems_and_a_station_that_stops(self):
        from cloudwall.app.watch import STATION_S, Watch
        clock = [NOW]
        w = Watch(self.cfg(), [], clock=lambda: clock[0])
        with mock.patch("cloudwall.core.http.get_json", lambda url, timeout=8: {"format": 1, "host": "pi", "throttled": 0x10000, "checked": NOW}):
            codes = [f.code for f in w.station()]
        self.assertEqual(codes, ["receiver.undervoltage"])
        clock[0] += STATION_S

        def down(url, timeout=8):
            raise OSError("connection refused")
        with mock.patch("cloudwall.core.http.get_json", down):
            self.assertEqual([f.code for f in w.station()], ["receiver.station-down"])
        fresh = Watch(self.cfg(), [], clock=lambda: clock[0])
        with mock.patch("cloudwall.core.http.get_json", down):
            self.assertEqual(fresh.station(), [])                                       # never reached: nothing to say


class RegistryTest(unittest.TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.now = [NOW]

    def reg(self):
        from cloudwall.memory.stations import Stations
        return Stations(self.dir / "stations.json", clock=lambda: self.now[0])

    def test_a_code_joins_once_and_runs_out(self):
        r = self.reg()
        code, until = r.code()
        self.assertRegex(code, r"^cw-[0-9a-f]{4}-[0-9a-f]{4}$")
        sid, key = r.join(code.upper(), name="Garage Pi <b>", host="adsb-pi")
        self.assertTrue(r.authorized(sid, key))
        self.assertFalse(r.authorized(sid, key + "x") or r.authorized("st-00000000", key))
        self.assertEqual(r.public(sid)["name"], "Garage Pi b")
        with self.assertRaises(ValueError):
            r.join(code)
        late, _ = r.code()
        self.now[0] += 31 * 60
        with self.assertRaises(ValueError):
            r.join(late)

    def test_kept_private_and_across_restarts(self):
        r = self.reg()
        sid, key = r.join(r.code()[0], name="Radio Pi")
        self.assertEqual(oct((self.dir / "stations.json").stat().st_mode & 0o777), "0o640")
        self.assertNotIn(key, (self.dir / "stations.json").read_text())
        self.assertTrue(self.reg().authorized(sid, key))

    def test_reports_bring_back_the_settings_and_new_sticks_get_a_job(self):
        r = self.reg()
        adsb_pi, _ = r.join(r.code()[0])
        radio_pi, _ = r.join(r.code()[0])
        got = r.report(adsb_pi, Pi().facts())
        self.assertEqual(got["jobs"], {"0bda:2832": "adsb"})                     # lsusb gives no serial: the id names it
        vhf = {"sdr": [{"id": "0bda:2838", "serial": "VHF1"}, {"id": "0bda:2838", "serial": "VHF2"}], "units": {"rtl_airband": "inactive"}}
        self.assertEqual(r.report(radio_pi, vhf)["jobs"], {"VHF1": "spare", "VHF2": "spare"})   # no decoder: spare
        r.update(radio_pi, jobs={"VHF1": "vhf", "VHF2": "vhf"}, name="Radio")
        self.assertEqual(r.report(radio_pi, vhf), {"name": "Radio", "jobs": {"VHF1": "vhf", "VHF2": "vhf"}})
        self.assertEqual([s for _, s in r.vhf()], ["VHF1", "VHF2"])
        with self.assertRaises(ValueError):
            r.update(radio_pi, jobs={"VHF1": "television"})
        r.remove(radio_pi)
        self.assertEqual([s["id"] for s in r.all()], [adsb_pi])


class FakeRequest:

    def __init__(self, body, key=None, addr="203.0.113.5"):
        self.body, self.client_address = body, (addr, 1234)
        self.headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.sent = None

    def _body(self, limit=None):
        return self.body

    def _send(self, code, body, *a, **k):
        self.sent = (code, body)


class JoiningTest(unittest.TestCase):

    def setUp(self):
        from cloudwall.app.admin import Admin
        from cloudwall.memory.stations import Stations
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        cfg = config.load(None)
        cfg["radio"]["channels"] = ["118.700 PDX Tower", "119.000 Approach", "120.100 Departure", "124.350 Approach", "133.000 Center"]
        from cloudwall.memory.calls import Calls
        self.admin = Admin(cfg, [], stations=Stations(self.dir / "stations.json"), calls=Calls(self.dir / "calls.db"))

    def wall(self, path, body, key=None):
        h = FakeRequest(body, key)
        self.admin.stations_api(h, path)
        return h.sent

    def test_join_report_and_take_the_settings(self):
        from cloudwall.app import station as app
        code = self.admin.route("POST", "stations/code", {}, {})["code"]

        def post(url, body, timeout=20, headers=None, limit=None):
            path = url.split("http://wall.example")[1]
            code_, got = self.wall(path, body, (headers or {}).get("Authorization", "")[7:] or None)
            if code_ != 200:
                raise OSError(f"{code_} {got}")
            return json.dumps(got).encode()
        conf = self.dir / "station.toml"
        self.assertEqual(app.join("http://wall.example/", code, "Radio Pi", post=post, conf_path=conf), "Radio Pi")
        self.assertEqual(oct(conf.stat().st_mode & 0o777), "0o640")
        c = app.read_conf(conf)
        self.assertEqual((c["wall"], c["name"]), ("http://wall.example", "Radio Pi"))
        facts = {"format": 1, "host": "radio-pi", "sdr": [{"id": "0bda:2838", "serial": "VHF1"}, {"id": "0bda:2838", "serial": "VHF2"}]}
        rep = app.Reporter(c, app.Station(gather=lambda: facts), post=post, state=self.dir / "state")
        rep.report_once()
        self.assertEqual(rep.applied["radio"]["state"], "none of this station's sticks is given to the radio")
        sid = c["id"]
        self.admin.route("POST", f"stations/{sid}", {}, {"jobs": {"VHF1": "vhf", "VHF2": "vhf"}})
        desired = rep.report_once()
        self.assertEqual(desired["radio"]["channels"][0], [118700000, "PDX Tower", "tower"])
        conf_text = (self.dir / "state" / "rtl_airband.conf").read_text()
        self.assertIn('serial = "VHF1"', conf_text)
        self.assertIn("freq = 118700000", conf_text)
        self.assertEqual(rep.applied["radio"]["state"], "ready, and off")
        self.assertTrue(json.loads((self.dir / "state" / "desired.json").read_text())["jobs"])
        rep.report_once()                    # applied state reaches the wall with the next report
        listed = self.admin.stations_list()["stations"][0]
        self.assertEqual((listed["name"], listed["applied"]["jobs"]), ("Radio Pi", {"VHF1": "vhf", "VHF2": "vhf"}))
        self.assertNotIn("receiver.no-decoder", [f["code"] for f in listed["findings"]])
        facts["sdr"] = [{"id": "0bda:2838", "serial": "VHF2"}]
        self.admin.route("POST", f"stations/{sid}", {}, {"jobs": {"VHF1": "vhf", "VHF2": "spare"}})
        rep.report_once()
        self.assertEqual(rep.applied["radio"]["state"], "the stick given to the radio isn't plugged in")
        rep.report_once()
        found = [f for f in self.admin.stations_list()["stations"][0]["findings"] if f["code"] == "receiver.stick-missing"]
        self.assertIn("VHF1", found[0]["summary"])
        path = self.dir / "state" / "desired.json"
        stamp = path.stat().st_mtime_ns
        rep.report_once()
        self.assertEqual(path.stat().st_mtime_ns, stamp)

    def test_started_with_the_wall_away_it_goes_on_with_the_last_settings(self):
        from cloudwall.app import station as app
        state = self.dir / "state"
        state.mkdir()
        (state / "desired.json").write_text(json.dumps({"jobs": {"VHF1": "vhf"}, "radio": {
            "enabled": False, "channels": [[118700000, "PDX Tower", "tower"]]}}))
        facts = {"format": 1, "host": "radio-pi", "sdr": [{"id": "0bda:2838", "serial": "VHF1"}]}

        def away(*a, **kw):
            raise OSError("no route to host")
        rep = app.Reporter({"wall": "http://wall.example", "id": "st-00000000", "key": "k"},
                           app.Station(gather=lambda: facts), post=away, state=state)
        rep.stopped.set()
        rep.run()
        self.assertEqual(rep.applied["radio"]["state"], "ready, and off")
        self.assertTrue((state / "rtl_airband.conf").exists())

    def test_the_radio_runs_and_its_calls_reach_the_board(self):
        from cloudwall.app import station as app
        from cloudwall.radio.receive import Radio
        from cloudwall.radio.segment import Transmission
        from cloudwall.radio import channels as ch
        sid, key = self.admin.stations.join(self.admin.stations.code()[0], name="Radio Pi")
        self.admin.stations.update(sid, jobs={"VHF1": "vhf"})

        def post(url, body, timeout=20, headers=None, limit=None):
            code_, got = self.wall(url.split("http://wall.example")[1], json.loads(json.dumps(body)),
                                   (headers or {}).get("Authorization", "")[7:] or None)
            if code_ != 200:
                raise OSError(f"{code_} {got}")
            return json.dumps(got).encode()
        started = []

        class Proc:
            stdout, returncode = None, None

            def __init__(self, cmd, **kw):
                started.append(cmd)

            def poll(self):
                return self.returncode

            def send_signal(self, sig):
                self.returncode = -sig

            def wait(self, timeout=None):
                return self.returncode
        radio = Radio(self.dir / "state", which=lambda p: "/usr/local/bin/rtl_airband", popen=Proc)
        self.addCleanup(radio.close)
        facts = {"format": 1, "host": "radio-pi", "sdr": [{"id": "0bda:2838", "serial": "VHF1"}]}
        rep = app.Reporter({"wall": "http://wall.example", "id": sid, "key": key}, app.Station(gather=lambda: facts),
                           post=post, state=self.dir / "state", radio=radio)
        rep.report_once()
        self.assertEqual(rep.applied["radio"]["state"], "ready, and off")
        self.admin.cfg["radio"]["enabled"] = True
        rep.report_once()
        radio.tick()
        self.assertEqual(started[0][-1], str(self.dir / "state" / "rtl_airband.conf"))
        self.assertIn("gain = 30.0;", (self.dir / "state" / "rtl_airband.conf").read_text())
        radio.on_call(Transmission(ch.Channel(118_700_000, "PDX Tower", "tower"), time.time(),
                                   samples=array.array("f", [0.25] * 8000)))
        self.assertEqual(rep.send_calls(), 1)
        self.assertEqual(radio.outbox.pending(), [])
        rep.report_once()
        rep.report_once()                    # applied state reaches the wall with the next report
        got = self.admin.route("GET", "radio/calls", {}, {})
        self.assertEqual([(c["mhz"], c["channel"], c["station"]) for c in got["calls"]], [("118.700", "PDX Tower", "Radio Pi")])
        self.assertEqual(got["stations"][0]["state"], "listening")
        kind, audio, ctype = self.admin.route("GET", f"radio/calls/{got['calls'][0]['id']}", {}, {})
        self.assertEqual((kind, audio[:4], ctype), ("audio", b"RIFF", "audio/wav"))
        self.assertIsNone(self.admin.route("GET", "radio/calls/999", {}, {}))
        self.assertEqual(self.wall(f"/api/stations/{sid}/calls", {"freq": 1, "start": 1, "type": "wav", "audio": "bm90IGEgd2F2"}, key)[0], 400)
        self.assertEqual(self.wall(f"/api/stations/{sid}/calls", {"freq": 1}, "wrong")[0], 401)
        self.admin.cfg["radio"]["enabled"] = False
        rep.report_once()
        self.assertEqual(radio.state()["state"], "off")

    def test_what_the_radio_says_becomes_its_problems(self):
        rf = station.radio_findings
        self.assertEqual(rf({"state": "ready, and off"}), [])
        self.assertEqual([f.code for f in rf({"state": "x", "running": False, "installed": False})], ["radio.not-installed"])
        busy = {"state": "rtl_airband keeps stopping", "running": False, "installed": True, "stops": 2,
                "log": ["Found 2 device(s)", "usb_claim_interface error -6", "Failed to open rtlsdr device #0"]}
        self.assertEqual([f.code for f in rf(busy)], ["radio.stick-busy"])
        self.assertEqual([f.code for f in rf({**busy, "log": ["config: syntax error"]})], ["radio.failing"])
        lost = {**busy, "log": ["udp_stream: sending Mono 32-bit float at 8000 Hz to 127.0.0.1:6001",
                                "RTLSDR device with serial number 00000001 not found"]}
        self.assertEqual([f.code for f in rf(lost)], ["radio.stick-not-found"])
        gone = {**busy, "log": ["RTLSDR device #0: async read failed, disabling", "All receivers failed, exiting"]}
        self.assertEqual([f.code for f in rf(gone)], ["radio.stick-gone"])
        self.assertEqual([f.code for f in rf({"state": "listening", "running": True, "installed": True, "waiting": 40})],
                         ["radio.not-sending", None])
        same = station.findings({"sdr": [{"id": "0bda:2838", "serial": "00000001"}, {"id": "0bda:2838", "serial": "00000001"}]})
        self.assertIn("receiver.same-serial", [f.code for f in same])

    def test_a_wrong_key_or_code_is_refused_and_codes_are_rate_limited(self):
        self.assertEqual(self.wall("/api/stations/st-12345678/report", {"facts": {}}, "nope")[0], 401)
        for _ in range(5):
            self.assertEqual(self.wall("/api/stations/join", {"code": "cw-0000-0000"})[0], 403)
        code = self.admin.route("POST", "stations/code", {}, {})["code"]
        self.assertEqual(self.wall("/api/stations/join", {"code": code})[0], 429)              # even a good one waits

    def test_the_radio_plan_from_the_settings_and_the_sticks(self):
        sid, _ = self.admin.stations.join(self.admin.stations.code()[0], name="Radio Pi")
        self.admin.stations.update(sid, jobs={"VHF1": "vhf"})
        plan = self.admin.radio_plan()
        self.assertEqual(plan["sticks"], [{"station": "Radio Pi", "serial": "VHF1"}])
        self.assertEqual(plan["slices"][0]["serial"], "VHF1")
        heard = [c["mhz"] for c in plan["slices"][0]["channels"]]
        self.assertIn("118.700", heard)
        self.assertIn("121.500", [c["mhz"] for c in plan["channels"]])                          # guard, added by itself
        self.assertTrue(plan["scan"])                                                            # 133.000 is out of reach

    def test_channels_must_be_airband(self):
        with self.assertRaises(ValueError):
            config.check("radio", {"channels": ["99.5 KINK FM"]})
        config.check("radio", {"channels": ["118.700 PDX Tower", "136.975"]})


class CallDeliveryTest(unittest.TestCase):
    """A call the wall can't keep waits on the station; one sent again after its answer was lost is kept once."""

    def setUp(self):
        from cloudwall.app import station as app
        from cloudwall.app.admin import Admin
        from cloudwall.memory.calls import Calls
        from cloudwall.memory.stations import Stations
        from cloudwall.radio.receive import Radio
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "full").write_text("")               # a file where the calls folder should be: like a full disk
        self.calls = Calls(self.dir / "calls.db", folder=self.dir / "full" / "calls")
        self.addCleanup(self.calls.close)
        self.admin = Admin(config.load(None), [], stations=Stations(self.dir / "stations.json"), calls=self.calls)
        sid, key = self.admin.stations.join(self.admin.stations.code()[0], name="Radio Pi")
        self.radio = Radio(self.dir / "state", which=lambda p: None)
        self.rep = app.Reporter({"wall": "http://wall.example", "id": sid, "key": key}, app.Station(gather=lambda: {}),
                                post=self.post, state=self.dir / "state", radio=self.radio)
        self.answers, self.lost = [], False

    def post(self, url, body, timeout=20, headers=None, limit=None):
        h = FakeRequest(json.loads(json.dumps(body)), (headers or {}).get("Authorization", "")[7:])
        self.admin.stations_api(h, url.split("http://wall.example")[1])
        self.answers.append(h.sent[0])
        if self.lost:
            raise TimeoutError("timed out")
        if h.sent[0] != 200:
            raise urllib.error.HTTPError(url, h.sent[0], h.sent[1]["error"], {}, None)
        return json.dumps(h.sent[1]).encode()

    def hear(self):
        from cloudwall.radio import channels as ch
        from cloudwall.radio.segment import Transmission
        self.radio.on_call(Transmission(ch.Channel(118_700_000, "PDX Tower", "tower"), time.time(),
                                        samples=array.array("f", [0.25] * 8000)))

    def test_a_call_the_wall_cant_keep_waits_on_the_station(self):
        self.hear()
        with self.assertLogs("cloudwall", "WARNING") as said:
            for _ in range(3):
                self.assertEqual(self.rep.send_calls(), 0)
        self.assertEqual([m.split(":")[2] for m in said.output], ["couldn't save a call's recording", "couldn't send calls to http"])
        self.assertEqual(self.answers, [503] * 3)
        self.assertEqual((self.calls.recent(), len(self.radio.outbox.pending())), ([], 1))
        self.calls.folder = self.dir / "calls"
        self.assertEqual(self.rep.send_calls(), 1)
        self.assertEqual((len(self.calls.recent()), self.radio.outbox.pending()), (1, []))

    def test_a_call_whose_answer_was_lost_is_kept_once(self):
        self.calls.folder = self.dir / "calls"
        self.hear()
        self.lost = True
        with self.assertLogs("cloudwall.station", "WARNING"):
            self.assertEqual(self.rep.send_calls(), 0)
        self.lost = False
        self.assertEqual(self.rep.send_calls(), 1)
        self.assertEqual((self.answers, len(self.calls.recent())), ([200, 200], 1))


class AtHomeTest(unittest.TestCase):
    def test_plain_http_is_warned_of_only_off_the_home_network(self):
        from cloudwall.app.station import at_home
        for url in ("http://192.168.1.20:5050", "http://10.0.0.5", "http://wall.local:5050", "http://localhost:5050", "http://cloudwall"):
            self.assertTrue(at_home(url), url)
        for url in ("http://93.184.216.34", "http://wall.example.com/k/key"):
            self.assertFalse(at_home(url), url)


class JoinedWatchTest(unittest.TestCase):
    def test_a_joined_station_silent_too_long_is_said(self):
        from cloudwall.app.watch import STATION_SILENT_S, Watch
        from cloudwall.memory.stations import Stations
        clock = [NOW]
        reg = Stations(None, clock=lambda: clock[0])
        sid, _ = reg.join(reg.code()[0], name="Garage Pi")
        w = Watch(config.load(None), [], clock=lambda: clock[0], stations=reg)
        self.assertEqual(w.station(), [])
        from cloudwall.core import paths
        reg.report(sid, {"format": 1, "host": "pi", "throttled": 0x1, "checked": NOW, "code": paths.code_id()})
        self.assertEqual([f.code for f in w.station()], ["receiver.undervoltage"])
        reg.report(sid, {"format": 1, "host": "pi", "checked": NOW, "code": "0.1.0-0123456789"})
        self.assertEqual([f.code for f in w.station()], ["receiver.other-code"])
        reg.report(sid, {"format": 1, "host": "pi", "throttled": 0x1, "checked": NOW, "code": paths.code_id()})
        clock[0] += STATION_SILENT_S + 1
        self.assertEqual([f.code for f in w.station()], ["receiver.station-down"])

    def test_two_stations_down_are_two_problems_and_reach_the_phone_once_they_last(self):
        from unittest import mock
        from cloudwall.app.watch import ALERT_HOLD_S, STATION_SILENT_S, Watch
        from cloudwall.memory.stations import Stations
        clock = [NOW]
        reg = Stations(None, clock=lambda: clock[0])
        for name in ("Garage Pi", "Attic Pi"):
            reg.join(reg.code()[0], name=name)
        cfg = config.load(None)
        cfg["health"]["notify_url"] = "https://ntfy.example/topic"
        w = Watch(cfg, [], clock=lambda: clock[0], stations=reg)
        w.monitor.clock = lambda: clock[0]
        w.checks = w.station
        sent = []
        with mock.patch("cloudwall.core.http.post_alert", lambda url, body, timeout=10: sent.append(body)):
            clock[0] += STATION_SILENT_S + 1
            w.check_once()
            self.assertEqual(len(w.monitor.open), 2)
            self.assertEqual(sent, [])
            clock[0] += ALERT_HOLD_S
            w.check_once()
            self.assertEqual(sorted(b["event"] for b in sent), ["started", "started"])
            w.check_once()
            self.assertEqual(len(sent), 2)
            for st in reg.all():
                reg.report(st["id"], {"format": 1, "host": "pi", "checked": clock[0]})
            w.check_once()
            self.assertEqual([b["event"] for b in sent[2:]], ["ended", "ended"])


class FeedsThroughTheStationTest(unittest.TestCase):

    AIRPLANES = "https://api.airplanes.live/v2/point/{lat}/{lon}/{radius}"
    ADSBFI = "https://opendata.adsb.fi/api/v3/lat/{lat}/lon/{lon}/dist/{radius}"

    def setUp(self):
        from cloudwall.app import feedboard, station_feeds
        from cloudwall.app.admin import Admin
        from cloudwall.gather import feedcheck, feeds
        from cloudwall.memory.stations import Stations
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        path = self.dir / "cloudwall.toml"
        path.write_text('[home]\nlat = 45.59\nlon = -122.47\n[source]\nmerge = true\n'
                        f'urls = ["http://127.0.0.1:18080/data/aircraft.json", "{self.ADSBFI}"]\n')
        cfg = config.load(str(path))
        place = mock.Mock(cfg=cfg, source=mock.Mock(parts={}))
        self.relay = feeds.Relay("auto")
        self.admin = Admin(cfg, mock.Mock(first=place), stations=Stations(self.dir / "stations.json"), relay=self.relay)
        self.admin.feeds.start_thread = lambda fn: fn()
        self.here = {"now": time.time(), "aircraft": [{"hex": "aaa111", "lat": 45.60, "lon": -122.50, "seen_pos": 0.5}]}
        for mod, name, value in ((feedcheck, "ROUNDS", 2), (feedcheck, "GAP_S", 0), (station_feeds, "LEAST_GAP_S", 0),
                                 (feedcheck, "ask", self.ask), (feedboard, "get_json", lambda url, timeout=6: self.here)):
            self.addCleanup(setattr, mod, name, getattr(mod, name))
            setattr(mod, name, value)
        self.at_home = True             # whether requests come from the home address (station) or the wall's

    def ask(self, url, headers=None):
        doc = {"now": time.time() * 1000, "ac": [{"hex": "aaa111", "lat": 45.60, "lon": -122.50, "seen_pos": 1},
                                                 {"hex": "bbb222", "lat": 45.62, "lon": -122.45, "seen_pos": 2}]}
        if "/0/me" in url:
            return 200, {}, {"clients": {"beast": [{}] if self.at_home else [], "mlat": []}}, 0.1
        if "airplanes" in url:
            return (200, {}, doc, 0.2) if self.at_home else (403, {}, None, 0.2)
        if "adsb.fi" in url:
            return 200, {}, dict(doc, ac=doc["ac"][:1]), 0.2
        return 403, {}, None, 0.1

    def station(self):
        from cloudwall.app import station as app
        from cloudwall.app.station_feeds import StationFeeds
        sid, key = self.admin.stations.join(self.admin.stations.code()[0], name="Receiver Pi")
        conf = {"wall": "http://wall.example", "id": sid, "key": key}

        def post(url, body, timeout=20, headers=None, limit=None):
            h = FakeRequest(body, key)
            self.at_home = False                # the wall answers from its own address
            try:
                self.admin.stations_api(h, url.split("http://wall.example")[1])
            finally:
                self.at_home = True
            if h.sent[0] != 200:
                raise OSError(f"{h.sent}")
            return json.dumps(h.sent[1]).encode()
        facts = {"format": 1, "host": "receiver-pi", "decoder": {"where": "http://127.0.0.1:8080/data"}, "units": {"readsb": "active"},
                 "sharing": [{"name": "airplanes.live", "host": "feed.airplanes.live", "kind": "feed", "connected": True},
                             {"name": "adsb.one", "host": "feed.adsb.one", "kind": "feed", "connected": False}]}
        sf = StationFeeds(conf, post, decoder=lambda: self.here, asker=lambda url, headers=None: self.ask(url, headers),
                          start=lambda fn, name: fn() if name == "feed-check" else None)
        return app.Reporter(conf, app.Station(gather=lambda: facts), post=post, state=self.dir / "state", feeds=sf), sf

    def test_feeds_wanted_through_the_station_come_back_from_your_home_address(self):
        from cloudwall.gather import feeds
        rep, sf = self.station()
        rep.report_once()
        self.assertEqual(self.admin.feeds.page()["station"]["name"], "Receiver Pi")
        url = feeds.formatted(self.AIRPLANES, 45.59, -122.47, 15)
        self.relay.want(url)
        desired = rep.report_once()
        self.assertEqual(desired["feeds"]["fetch"]["urls"], [url])
        self.assertEqual(sf.fetch_once()[url]["status"], 200)
        status, _, doc = self.relay.get(url)
        self.assertEqual((status, len(doc["ac"])), (200, 2))
        self.assertEqual(sf.fetch_once(), {})                        # airplanes.live allows one every 10 s
        # nothing else: not the home network, not another site
        sf.take({"fetch": {"urls": ["http://192.168.1.1/cgi-bin/x", "https://evil.example/", url.replace("15", "15&x=1")]}})
        self.assertEqual(sf.urls, [])

    def test_the_check_runs_on_the_station_and_the_wall_and_recommends_an_order(self):
        rep, sf = self.station()
        rep.report_once()
        self.at_home = False
        started = self.admin.route("POST", "feeds/check", {}, {})
        self.at_home = True
        self.assertEqual(started["check"]["state"], "running")
        rep.report_once()
        self.assertEqual(sf.said()["check"]["round"], 2)
        rep.report_once()
        check = self.admin.feeds.page()["check"]
        self.assertEqual(check["state"], "done")
        j = check["judged"]
        rows = {r["id"]: r for r in j["rows"]}
        self.assertEqual(rows["airplanes.live"]["how"], "station")
        self.assertTrue(rows["airplanes.live"]["fed"])
        self.assertEqual(rows["adsb.fi"]["how"], "here")
        self.assertEqual(j["order"][0], self.AIRPLANES)                 # it adds aircraft the receiver lacked
        self.assertEqual(j["me"]["home"]["adsb.lol"]["beast"], 1)
        self.assertEqual(j["me"]["here"]["adsb.lol"]["beast"], 0)
        page = self.admin.feeds.page()
        self.assertIn("adsb.one, which has shut down", page["notes"][0])
        said = self.admin.route("POST", "feeds/use", {}, {})
        self.assertTrue(said["restart"])
        saved = config.load(self.admin.cfg["_path"])["source"]
        self.assertEqual(saved["urls"][:2], ["http://127.0.0.1:18080/data/aircraft.json", self.AIRPLANES])

    def test_a_station_too_old_to_check_is_said_so(self):
        from cloudwall.app import feedboard
        sid, _ = self.admin.stations.join(self.admin.stations.code()[0], name="Old Pi")
        self.admin.stations.report(sid, {"format": 1, "decoder": {"where": "/run/readsb"}}, {"radio": {}})
        self.assertFalse(self.admin.feeds.page()["station"]["ready"])
        self.admin.route("POST", "feeds/check", {}, {})
        self.admin.feeds.check["started"] -= feedboard.PICKUP_S + 1
        check = self.admin.feeds.view()
        self.assertEqual(check["state"], "done")
        self.assertIn("older CloudWall", check["home_error"])


if __name__ == "__main__":
    unittest.main()
