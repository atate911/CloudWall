import array
import io
import math
import socket
import threading
import time
import unittest
import wave

from cloudwall.radio import airband, channels, plan, predict
from cloudwall.radio.channels import parse_mhz
from cloudwall.radio.listen import listen
from cloudwall.radio.segment import Segmenter, decode

# made up, in OurAirports' layout
TABLE = """\
"id","airport_ref","airport_ident","type","description","frequency_mhz"
1,1,"KAAA","TWR","TWR",118.7
2,1,"KAAA","GND","GND",121.9
3,1,"KAAA","ATIS","ATIS",128.35
4,1,"KAAA","APP","AAA APP",124.35
5,1,"KAAA","DEP","AAA DEP",118.1
6,1,"KAAA","CLD","CLNC DEL",118.55
7,1,"KAAA","TWR","TWR",118.7
8,2,"KBBB","CTAF","CTAF",122.8
12,2,"KBBB","A/D","AAA APP/DEP",133.0
13,2,"KBBB","APP","AAA APP",124.35
9,2,"KBBB","AWOS","AWOS",135.875
10,3,"KZZZ","TWR","TWR",119.9
11,1,"KAAA","MISC","VOR",113.0
"""


class Frequencies(unittest.TestCase):
    def test_25_khz_and_833_names(self):
        self.assertEqual(parse_mhz("118.7"), 118_700_000)
        self.assertEqual(parse_mhz("123.775"), 123_775_000)
        self.assertEqual(parse_mhz("118.010"), 118_008_333)
        self.assertEqual(parse_mhz("118.015"), 118_016_667)
        self.assertEqual(channels.format_mhz(118_008_333), "118.010")
        self.assertEqual(channels.format_mhz(123_775_000), "123.775")

    def test_off_raster_and_out_of_band(self):
        for bad in ("118.702", "113.0", "137.0"):
            with self.assertRaises(ValueError):
                parse_mhz(bad)

    def test_ourairports(self):
        chans = channels.from_ourairports(TABLE, ["KAAA", "kbbb"])
        self.assertEqual(len(chans), 9)                     # duplicates and the VOR left out
        self.assertEqual(next(c for c in chans if c.mhz == "124.350").airport, "KAAA")   # the first named
        kinds = {c.mhz: c.kind for c in chans}
        self.assertEqual(kinds["118.700"], "tower")
        self.assertEqual(kinds["118.550"], "clearance")
        self.assertEqual(kinds["135.875"], "weather")
        self.assertEqual(kinds["133.000"], "approach")      # OurAirports' A/D is approach/departure
        self.assertNotIn("119.900", kinds)
        self.assertEqual([c.freq for c in chans], sorted(c.freq for c in chans))
        self.assertIn(channels.GUARD, [c.freq for c in channels.with_guard(chans)])


class Plans(unittest.TestCase):
    chans = channels.with_guard(channels.from_ourairports(TABLE, ["KAAA", "KBBB"]))

    def test_one_dongle_takes_the_richest_slice(self):
        p = plan.make_plan(self.chans, [plan.Receiver()])
        s, = p.slices
        self.assertLessEqual(s.hi - s.lo, 2_400_000)
        heard = {c.mhz for c in s.channels}
        self.assertTrue({"118.100", "118.550", "118.700"} <= heard)
        self.assertEqual(len(p.heard) + len(p.scan) + len(p.unscanned), len(self.chans))
        self.assertEqual(p.scan[0].kind, "approach")
        self.assertFalse([c for c in p.scan if c.kind in plan.CONTINUOUS])   # ATIS would hold a scanner
        self.assertTrue(all(c.kind in plan.CONTINUOUS for c in p.unscanned))

    def test_centre_stays_off_every_channel(self):
        for r in (plan.Receiver(), plan.Receiver("airspy-mini"), plan.Receiver("airspy-r2")):
            s = plan.best_slice(self.chans, r)
            self.assertEqual((s.center - 12_500) % 25_000, 0)
            self.assertTrue(all(abs(c.freq - s.center) >= plan.DC_CLEAR for c in self.chans))

    def test_more_receivers_hear_more(self):
        one = plan.make_plan(self.chans, [plan.Receiver()])
        two = plan.make_plan(self.chans, [plan.Receiver(), plan.Receiver(index=1)])
        r2 = plan.make_plan(self.chans, [plan.Receiver("airspy-r2")])
        self.assertGreater(len(two.heard), len(one.heard))
        self.assertGreater(len(r2.heard), len(one.heard))
        self.assertFalse({c.freq for c in two.slices[0].channels} & {c.freq for c in two.slices[1].channels})

    def test_the_voice_filter(self):
        from cloudwall.radio.segment import voice_band
        rms = lambda a: math.sqrt(sum(x * x for x in a) / len(a))     # noqa: E731
        for hz, kept in ((50, False), (1000, True), (3900, False)):
            wave_ = array.array("f", (0.5 * math.sin(2 * math.pi * hz * i / 8000) for i in range(8000)))
            ratio = rms(voice_band(wave_)[2000:]) / rms(wave_[2000:])
            self.assertTrue(ratio > 0.9 if kept else ratio < 0.05, (hz, ratio))

    def test_squelch_in_the_config(self):
        p = plan.make_plan([channels.Channel(118_700_000, "Tower", "tower")], [plan.Receiver()])
        self.assertIn("squelch_snr_threshold = 13.0;", airband.config(p, squelch_snr=13.0))
        self.assertNotIn("squelch", airband.config(p))                      # 0: rtl_airband's own

    def test_a_scanner_with_nothing_to_scan_parks(self):
        atis = [channels.Channel(120_625_000, "PDX ATIS", "atis")]
        p = plan.make_plan(atis, [], scanner=plan.Receiver())
        self.assertEqual(([c.freq for c in p.heard], p.scan, p.scanner), ([120_625_000], [], None))
        self.assertIn('mode = "multichannel";', airband.config(p))       # never a config with no device in it

    def test_config(self):
        p = plan.make_plan(self.chans, [plan.Receiver()], scanner=plan.Receiver(index=1))
        text = airband.config(p, gain=28.0)
        self.assertIn('mode = "multichannel";', text)
        self.assertIn(f"centerfreq = {p.slices[0].center};", text)
        self.assertIn("dest_port = 6001;", text)
        self.assertIn('mode = "scan";', text)
        self.assertIn("split_on_transmission = true;", text)
        self.assertEqual(text.count("{"), text.count("}"))
        self.assertEqual(text.count("("), text.count(")"))
        self.assertEqual(list(airband.ports(p)), list(range(6001, 6001 + len(p.heard))))
        soapy = airband.config(plan.make_plan(self.chans, [plan.Receiver("airspy-r2")]))
        self.assertIn('device_string = "driver=airspy";', soapy)
        two = airband.config(plan.make_plan(self.chans, [plan.Receiver(serial="00000101"),
                                                         plan.Receiver(index=1, serial="00000102")]))
        self.assertIn('serial = "00000102";', two)
        self.assertNotIn("index =", two)


def tone(n, amp=0.5):
    return array.array("f", (amp * math.sin(i / 3) for i in range(n)))


class Calls(unittest.TestCase):
    def test_gaps_split_calls(self):
        seg = Segmenter(gap_s=1.0, min_s=0.3)
        done = []
        for i in range(10):
            done += seg.feed("a", 100 + i * 0.1, tone(800))
        done += seg.feed("b", 100.5, tone(80))
        self.assertEqual(done, [])
        done += seg.flush(102)
        self.assertEqual([t.channel for t in done], ["a"])
        self.assertAlmostEqual(done[0].duration, 1.0)
        self.assertAlmostEqual(done[0].level_db, 20 * math.log10(0.5 / math.sqrt(2)), delta=0.5)

    def test_wav(self):
        seg = Segmenter()
        seg.feed("a", 0, tone(4000))
        tx, = seg.flush(10)
        with wave.open(io.BytesIO(tx.wav())) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()),
                             (1, 2, 8000, 4000))

    def test_udp(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        calls, stop = [], threading.Event()
        t = threading.Thread(target=listen, args=({port: "tower"}, calls.append, stop),
                             kwargs={"segmenter": Segmenter(gap_s=0.3)})
        t.start()
        time.sleep(0.2)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
            for _ in range(10):
                out.sendto(tone(400).tobytes(), ("127.0.0.1", port))
        deadline = time.time() + 3
        while not calls and time.time() < deadline:
            time.sleep(0.05)
        stop.set()
        t.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].channel, "tower")
        self.assertEqual(len(calls[0].samples), 4000)
        self.assertEqual(list(decode(tone(3).tobytes())), list(tone(3)))


class Guesses(unittest.TestCase):
    airport = {"icao": "KAAA", "lat": 45.0, "lon": -122.0, "elevation_ft": 30}
    chans = channels.from_ourairports(TABLE, ["KAAA", "KBBB"])

    def at(self, nm_north, alt, **kw):
        return {"lat": 45.0 + nm_north / 60, "lon": -122.0, "alt": alt, "on_ground": alt == 0, **kw}

    def test_by_phase(self):
        k = predict.likely_kinds
        self.assertEqual(k(self.at(0.5, 0), self.airport)[0], "ground")
        self.assertEqual(k(self.at(4, 1500, local="arriving"), self.airport)[0], "tower")
        self.assertEqual(k(self.at(20, 8000, local="arriving"), self.airport)[0], "approach")
        self.assertEqual(k(self.at(20, 8000, local="departing"), self.airport)[0], "departure")
        self.assertEqual(k(self.at(20, 35000), self.airport)[0], "center")
        self.assertEqual(k(self.at(5, 2000), self.airport, towered=False)[0], "ctaf")

    def test_channels(self):
        got = predict.likely_channels(self.at(4, 1500, local="arriving"), self.airport, self.chans)
        self.assertEqual([c.mhz for c in got[:2]], ["118.700", "124.350"])


class Config(unittest.TestCase):
    def test_what_rtl_airband_5_needs(self):
        chans = [channels.Channel(118_700_000, "Tower", "tower"), channels.Channel(119_000_000, "Approach", "approach")]
        text = airband.config(plan.make_plan(chans, [plan.Receiver()]), pidfile="/var/lib/cloudwall/station/rtl_airband.pid")
        self.assertIn("gain = 30.0;", text)                 # an RTL-SDR must be given one
        self.assertIn("sample_rate = 2.4;", text)           # in MHz, as its examples write it
        self.assertIn('pidfile = "/var/lib/cloudwall/station/rtl_airband.pid";', text)
        self.assertIn("gain = 22.5;", airband.config(plan.make_plan(chans, [plan.Receiver()]), gain=22.5))
        self.assertNotIn("gain =", airband.config(plan.make_plan(chans, [plan.Receiver("airspy-mini")])))

    def test_scan_file_names(self):
        self.assertEqual(airband.scan_file("scan_20261129_141502_118700000.mp3"), (1795961702, 118_700_000))
        self.assertIsNone(airband.scan_file("scan_20261129_141502_118700000.mp3.tmp"))
        self.assertIsNone(airband.scan_file("other.mp3"))


class FakeProc:
    def __init__(self, cmd, **kw):
        self.cmd, self.returncode, self.stdout = cmd, None, None
        self.signals = []

    def poll(self):
        return self.returncode

    def send_signal(self, sig):
        self.signals.append(sig)
        self.returncode = -sig

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.returncode = -9


class Receiving(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        from pathlib import Path
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.now = [1000.0]
        self.procs = []

    def radio(self, installed=True):
        from cloudwall.radio.receive import Radio

        def popen(cmd, **kw):
            self.procs.append(FakeProc(cmd, **kw))
            return self.procs[-1]
        return Radio(self.dir, which=lambda p: f"/usr/local/bin/{p}" if installed else None, popen=popen,
                     clock=lambda: self.now[0])

    def test_kept_going_restarted_on_a_new_config_and_stopped(self):
        r = self.radio()
        conf = self.dir / "rtl_airband.conf"
        conf.write_text("one")
        r.set(conf)
        r.tick()
        self.assertEqual(self.procs[0].cmd, ["/usr/local/bin/rtl_airband", "-F", "-e", "-c", str(conf)])
        self.assertEqual(r.state()["state"], "listening")
        r.tick()
        self.assertEqual(len(self.procs), 1)
        conf.write_text("two")
        r.set(conf)
        r.tick()
        self.assertEqual((len(self.procs), self.procs[0].signals), (2, [15]))
        self.procs[1].returncode = 1
        r.tick()
        self.assertEqual((len(self.procs), r.state()["state"]), (2, "rtl_airband keeps stopping"))
        self.now[0] += 6
        r.tick()
        self.assertEqual(len(self.procs), 3)
        from cloudwall.radio.receive import HEALTHY_S
        self.now[0] += HEALTHY_S
        r.tick()
        self.assertEqual((r.stops, r.state()["state"]), (0, "listening"))
        r.close()
        self.assertTrue(self.procs[2].signals)
        self.assertEqual(r.state()["state"], "off")

    def test_not_installed_is_said(self):
        r = self.radio(installed=False)
        conf = self.dir / "rtl_airband.conf"
        conf.write_text("x")
        r.set(conf)
        r.tick()
        r.close()
        self.assertEqual(self.procs, [])
        r.want = (conf, "x", {})
        self.assertEqual(r.state()["state"], "rtl_airband isn't installed")

    def test_calls_go_to_the_outbox_from_both_modes(self):
        from cloudwall.radio.segment import Transmission
        r = self.radio()
        tower = channels.Channel(118_700_000, "Tower", "tower")
        tx = Transmission(tower, 2000.0, samples=tone(8000))
        r.on_call(tx)
        r.spool.mkdir(parents=True)
        (r.spool / "scan_20261129_141502_119000000.mp3").write_bytes(b"ID3mp3")
        (r.spool / "scan_20261129_141503_119000000.mp3.tmp").write_bytes(b"ID3")
        r.labels = {119_000_000: channels.Channel(119_000_000, "Approach", "approach")}
        r._collect()
        got = r.outbox.pending()
        self.assertEqual([(m["channel"], m["type"]) for m, _, _ in got], [("Tower", "wav"), ("Approach", "mp3")])
        self.assertEqual((got[0][0]["start"], got[0][0]["end"]), (2000.0, 2001.0))
        self.assertEqual(got[1][1].read_bytes(), b"ID3mp3")
        self.assertEqual([p.name for p in r.spool.iterdir()], ["scan_20261129_141503_119000000.mp3.tmp"])
        r.outbox.done(got[0])
        self.assertEqual(len(r.outbox.pending()), 1)

    def test_a_broadcast_is_kept_only_when_it_is_all_that_is_heard(self):
        from cloudwall.radio.segment import Transmission
        r = self.radio()
        atis, tower = channels.Channel(120_625_000, "PDX ATIS", "atis"), channels.Channel(118_700_000, "PDX Tower", "tower")
        r.labels = {c.freq: c for c in (atis, tower)}
        r.on_call(Transmission(atis, 2000.0, samples=tone(8000)))
        r.on_call(Transmission(tower, 2001.0, samples=tone(8000)))
        self.assertEqual([m["channel"] for m, _, _ in r.outbox.pending()], ["PDX Tower"])
        r.labels = {atis.freq: atis}
        r.on_call(Transmission(atis, 2010.0, samples=tone(8000)))
        self.assertEqual(len(r.outbox.pending()), 2)

    def test_the_outbox_keeps_to_its_size(self):
        from cloudwall.radio.receive import Outbox
        box = Outbox(self.dir / "out", max_bytes=2500)
        for i in range(5):
            box.put({"freq": 118_700_000, "start": i}, b"x" * 1000)
        self.assertEqual([m["start"] for m, _, _ in box.pending()], [3, 4])


class KeptCalls(unittest.TestCase):
    def test_kept_listed_played_and_forgotten(self):
        import shutil
        import tempfile
        from pathlib import Path
        from cloudwall.memory.calls import Calls
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        now = [time.time()]
        calls = Calls(d / "calls.db", clock=lambda: now[0])
        a = calls.add("Radio Pi", 118_700_000, "Tower", "tower", now[0] - 9 * 86400, now[0] - 9 * 86400 + 3, -20, b"RIFFold")
        b = calls.add("Radio Pi", 118_700_000, "Tower", "tower", now[0] - 60, now[0] - 57, -18.5, b"RIFFnew")
        c = calls.add("Radio Pi", 119_000_000, "Approach", "approach", now[0] - 30, now[0] - 25, None, b"ID3", "mp3")
        self.assertEqual([x["id"] for x in calls.recent()], [c, b, a])
        self.assertEqual([x["id"] for x in calls.recent(after=b)], [c])
        self.assertEqual([x["id"] for x in calls.recent(freq=119_000_000)], [c])
        self.assertEqual(calls.audio(b), (b"RIFFnew", "audio/wav"))
        self.assertEqual(calls.audio(c), (b"ID3", "audio/mpeg"))
        self.assertEqual(calls.activity(now[0] - 3600)[118_700_000][:2], (1, 3.0))
        self.assertEqual(calls.prune(keep_days=7), 1)
        self.assertIsNone(calls.audio(a))
        self.assertEqual(calls.prune(keep_days=7, max_bytes=5), 1)
        self.assertEqual([x["id"] for x in calls.recent()], [c])
        with self.assertRaises(ValueError):
            calls.add("Radio Pi", 1, "", "", 0, 0, None, b"", "ogg")
        atis = [calls.add("Radio Pi", 120_625_000, "ATIS", "atis", now[0] - t, now[0] - t + 8, None, b"RIFF") for t in (900, 300)]
        self.assertEqual(calls.forget(120_625_000, now[0] - 600), 1)            # a broadcast's last ten minutes kept
        self.assertEqual([x["id"] for x in calls.recent(freq=120_625_000)], [atis[1]])


# made up, in OurAirports' layout
AIRPORTS = """\
"id","ident","type","name","latitude_deg","longitude_deg","elevation_ft","continent","iso_country","iso_region","municipality","scheduled_service","gps_code","iata_code","local_code"
1,"KAAA","large_airport","Alpha International",45.05,-122.0,30,"NA","US","US-OR","Alpha","yes","KAAA","AAA","AAA"
2,"KBBB","small_airport","Bravo Field",45.2,-122.1,200,"NA","US","US-OR","Bravo","no","KBBB","","BBB"
3,"KZZZ","medium_airport","Zulu Regional",47.0,-122.0,100,"NA","US","US-WA","Zulu","yes","KZZZ","ZZZ","ZZZ"
4,"KCCC","closed","Charlie (closed)",45.01,-122.01,10,"NA","US","US-OR","Charlie","no","","",""
"""


class Finding(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        from pathlib import Path
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.asked = []

    def fetch(self, url, timeout=12):
        self.asked.append(url)
        if self.offline:
            raise OSError("no network")
        return AIRPORTS if url.endswith("/airports.csv") else TABLE

    offline = False

    def test_near_home_kept_and_refreshed(self):
        from cloudwall.gather.frequencies import Frequencies, KEEP_S
        now = [1e9]
        f = Frequencies(self.dir, fetch=self.fetch, clock=lambda: now[0])
        got, _ = f.near(45.0, -122.0, 30)
        self.assertEqual([a["ident"] for a in got], ["KAAA", "KBBB"])            # Zulu is too far; Charlie closed
        self.assertEqual(got[0]["code"], "AAA")
        self.assertIn({"mhz": "118.7", "type": "TWR", "description": "TWR"}, got[0]["frequencies"])
        f.near(45.0, -122.0, 30)
        self.assertEqual(len(self.asked), 2)                                     # one fetch per file
        f2 = Frequencies(self.dir, fetch=self.fetch, clock=lambda: now[0])
        f2.near(45.0, -122.0, 30)
        self.assertEqual(len(self.asked), 2)
        import os
        for p in self.dir.iterdir():
            os.utime(p, (now[0] - KEEP_S - 1, now[0] - KEEP_S - 1))
        self.offline = True
        self.assertEqual(len(f2.near(45.0, -122.0, 30)[0]), 2)
        with self.assertRaises(OSError):
            Frequencies(self.dir / "empty", fetch=self.fetch).near(45.0, -122.0, 30)

    def test_the_board_lists_them_to_tick(self):
        from cloudwall.app.admin import Admin
        from cloudwall.core import config
        from cloudwall.gather.frequencies import Frequencies
        cfg = config.load(None)
        cfg["home"].update(lat=45.0, lon=-122.0)
        cfg["radio"]["channels"] = ["118.700 AAA Tower"]
        admin = Admin(cfg, [], frequencies=Frequencies(fetch=self.fetch))
        got = admin.route("GET", "radio/nearby", {"nm": ["30"]}, {})
        self.assertEqual([a["code"] for a in got["airports"]], ["AAA", "BBB"])
        aaa = got["airports"][0]["frequencies"]
        self.assertEqual(aaa[0], {"mhz": "118.700", "name": "AAA Tower", "kind": "tower", "about": "TWR", "chosen": True})
        self.assertNotIn("113.000", [f["mhz"] for f in aaa])                     # a VOR isn't airband voice
        self.assertIn("AAA Approach", [f["name"] for f in aaa])
        bbb = [f["mhz"] for f in got["airports"][1]["frequencies"]]
        self.assertIn("124.350", bbb)                                            # shared: listed under each field
        self.assertEqual(next(f["name"] for f in got["airports"][1]["frequencies"] if f["mhz"] == "133.000"), "AAA Approach/Departure")
        self.assertIn("122.800", bbb)

    def test_names_from_ourairports_descriptions(self):
        name = lambda code, t, d: channels.name_for(code, channels.kind_of(t), d)   # noqa: E731
        self.assertEqual(name("VUO", "APP", "PORTLAND APP"), "Portland Approach")
        self.assertEqual(name("VUO", "RDO", "SEATTLE RDO"), "Seattle Radio")
        self.assertEqual(name("VUO", "AAS", "VFR ADVSY SVC"), "VUO VFR Advisory Service")
        self.assertEqual(name("VUO", "CLD", "CLNC DEL"), "VUO Clearance Delivery")
        self.assertEqual(name("VUO", "AWOS", "ASOS"), "VUO ASOS")
        self.assertEqual(name("PDX", "TWR", "TWR"), "PDX Tower")
        self.assertEqual(name("PDX", "TWR", ""), "PDX Tower")
        self.assertEqual(name("PDX", "OPS", "ANG BASE OPS"), "PDX ANG Base Ops")
        self.assertEqual(name("BBB", "APP", "SEA APP"), "SEA Approach")
        self.assertEqual((channels.kind_of("AAS"), channels.kind_of("RDO")), ("approach", "fss"))

    def test_kind_from_a_channels_name(self):
        self.assertEqual(channels.kind_of_name("PDX Tower"), "tower")
        self.assertEqual(channels.kind_of_name("Portland Approach"), "approach")
        self.assertEqual(channels.kind_of_name("AAA APP"), "approach")
        self.assertEqual(channels.kind_of_name("Something"), "other")


class Outlines(unittest.TestCase):
    def test_outline_sparkline_and_paging(self):
        from cloudwall.memory.calls import Calls, PEAKS
        from cloudwall.radio.segment import Transmission
        now = [10_000.0]
        calls = Calls(":memory:", clock=lambda: now[0])
        quiet_then_loud = array.array("f", [0.05] * 4000 + [0.8] * 4000)
        tx = Transmission("x", 9_700.0, samples=quiet_then_loud)
        first = calls.add("Pi", 118_700_000, "Tower", "tower", 9_700.0, 9_701.0, -10.0, tx.wav())
        got = calls.recent()[0]["peaks"]
        self.assertEqual(len(got), PEAKS)
        self.assertLess(got[0], 10)
        self.assertEqual(got[-1], 100)
        mp3 = calls.add("Pi", 121_900_000, "Ground", "ground", 9_900.0, 9_904.0, None, b"ID3", "mp3")
        self.assertIsNone(calls.recent(freq=121_900_000)[0]["peaks"])
        spark = calls.buckets(now[0] - 3600, 300, 12)
        self.assertEqual(spark[118_700_000][11], 1)     # 9,700 s is in the hour's last five minutes, as 9,900 s is
        self.assertEqual(spark[121_900_000][11], 4)
        self.assertEqual([c["id"] for c in calls.recent(before=mp3)], [first])
        self.assertEqual([c["id"] for c in calls.recent(freq=[118_700_000, 121_900_000])], [mp3, first])
        self.assertEqual(calls.last_heard()[121_900_000], 9_904.0)
        self.assertEqual(calls.count(9_800.0), 1)


class StatsTest(unittest.TestCase):
    def test_its_stats_file_read_and_its_hang_said(self):
        from cloudwall.radio import airband
        from cloudwall.sense.station import STALLED_S, radio_findings
        text = ('# HELP channel_activity_counter Loops of output_thread with frequency active.\n'
                '# TYPE channel_activity_counter counter\n'
                'channel_activity_counter{freq="118.700",label="Tower"} 412\n'
                'channel_dbfs_noise_level{freq="118.700",label="Tower"}\t-38.214\n'
                'channel_dbfs_signal_level{freq="118.700",label="Tower"} -21.5\n'
                'channel_squelch_counter{freq="118.700",label="Tower"} 17\n'
                'channel_dbfs_noise_level{freq="119.0",label="Approach"} -40\n'
                'buffer_overflow_count{device="0"} 0\n')
        got = airband.read_stats(text)
        self.assertEqual(got["118.700"], {"active": 412, "noise": -38.2, "signal": -21.5, "opens": 17})
        self.assertEqual(got["119.000"], {"noise": -40.0})
        self.assertEqual(airband.read_stats(""), {})
        r = {"state": "listening", "installed": True, "running": True, "levels_age": 5}
        self.assertEqual([f.code for f in radio_findings(r) if f.code], [])
        r["levels_age"] = STALLED_S + 1
        self.assertEqual([f.code for f in radio_findings(r) if f.code], ["radio.stalled"])

    def test_the_config_asks_for_the_stats_file(self):
        from cloudwall.radio import airband, plan as rp
        p = rp.make_plan([channels.Channel(118_700_000, "Tower", "tower")], [rp.Receiver("rtlsdr", 0, serial="VHF1")])
        self.assertIn('stats_filepath = "/run/cloudwall-station/rtl_airband.stats";',
                      airband.config(p, stats="/run/cloudwall-station/rtl_airband.stats"))
        self.assertNotIn("stats_filepath", airband.config(p))


class KeptWhole(unittest.TestCase):
    """A call is kept with its audio or not at all, once however often it is sent, and its id is never given again."""

    def setUp(self):
        import shutil
        import tempfile
        from pathlib import Path
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.now = [time.time()]

    def calls(self, **kw):
        from cloudwall.memory.calls import Calls
        c = Calls(self.dir / "calls.db", clock=lambda: self.now[0], **kw)
        self.addCleanup(c.close)
        return c

    def add(self, calls, start, freq=118_700_000, audio=b"RIFFaudio"):
        return calls.add("Pi", freq, "Tower", "tower", start, start + 2, -20, audio)

    def test_audio_that_cant_be_written_leaves_no_call(self):
        from pathlib import Path
        from unittest import mock
        (self.dir / "full").write_text("")                # a file where the folder should be: like a full or read-only disk
        calls = self.calls(folder=self.dir / "full" / "calls")
        for _ in range(3):
            with self.assertRaises(OSError):
                self.add(calls, self.now[0])
        self.assertEqual((calls.recent(), calls.size()), ([], 0))
        calls.folder = self.dir / "calls"
        real = Path.write_bytes

        def half(path, data):
            real(path, data[:4])
            raise OSError(28, "No space left on device")
        with mock.patch.object(Path, "write_bytes", half), self.assertRaises(OSError):
            self.add(calls, self.now[0])
        self.assertEqual(calls.recent(), [])
        self.assertEqual([p for p in calls.folder.rglob("*") if p.is_file()], [])
        cid = self.add(calls, self.now[0])
        self.assertEqual([c["id"] for c in calls.recent()], [cid])
        self.assertEqual(calls.audio(cid), (b"RIFFaudio", "audio/wav"))

    def test_the_same_call_sent_again_is_kept_once(self):
        calls = self.calls()
        first = self.add(calls, self.now[0])
        self.assertEqual(self.add(calls, self.now[0]), first)
        self.assertNotEqual(self.add(calls, self.now[0], freq=119_000_000), first)
        self.assertNotEqual(self.add(calls, self.now[0] + 1), first)
        self.assertNotEqual(self.add(calls, self.now[0], audio=b"RIFFlonger"), first)
        self.assertEqual(len(calls.recent()), 4)

    def test_different_audio_or_station_with_same_time_frequency_and_length(self):
        calls = self.calls()
        first = self.add(calls, self.now[0])
        second = self.add(calls, self.now[0], audio=b"RIFFother")
        third = calls.add("Pi 2", 118_700_000, "Tower", "tower", self.now[0], self.now[0] + 2, -20, b"RIFFaudio")
        self.assertEqual(len({first, second, third}), 3)
        self.assertEqual(self.add(calls, self.now[0], audio=b"RIFFother"), second)

    def test_an_id_is_never_given_again(self):
        calls = self.calls()
        seen = max(self.add(calls, self.now[0] - 60 + i) for i in range(5))
        self.now[0] += 8 * 86400                          # the radio quiet past keep_days: every call pruned
        self.assertEqual(calls.prune(7), 5)
        again = self.add(calls, self.now[0])
        self.assertGreater(again, seen)
        self.assertEqual([c["id"] for c in calls.recent(after=seen)], [again])
        atis = self.add(calls, self.now[0] + 30, freq=120_625_000)
        calls.forget(120_625_000, self.now[0] + 60)       # the newest call forgotten
        self.assertGreater(self.add(calls, self.now[0] + 90), atis)

    def test_an_older_file_keeps_its_ids(self):
        import sqlite3
        from cloudwall.memory import calls as kept
        db = sqlite3.connect(self.dir / "calls.db")
        db.row_factory = sqlite3.Row
        kept._calls_v1(db)
        kept._calls_v2(db)
        db.executemany("INSERT INTO calls(id, ts, end, freq, bytes, fmt, file) VALUES(?,?,?,?,?,?,?)",
                       [(i, 1000.0 + i, 1001.0 + i, 118_700_000, 5, "wav", f"19700101/{i}.wav") for i in (3, 7, 9)])
        db.execute("PRAGMA user_version=2")
        db.commit()
        db.close()
        calls = self.calls()
        self.assertEqual(calls.version, 3)
        self.assertEqual([c["id"] for c in calls.recent()], [9, 7, 3])
        self.assertIn("AUTOINCREMENT", calls.db.execute("SELECT sql FROM sqlite_master WHERE name='calls'").fetchone()[0])
        self.assertLessEqual({"calls_ts", "calls_freq"}, {r[0] for r in calls.db.execute("SELECT name FROM sqlite_master WHERE type='index'")})
        calls.db.execute("DELETE FROM calls WHERE id=9")
        calls.db.commit()
        self.assertEqual(self.add(calls, self.now[0]), 10)


class Outbox(unittest.TestCase):
    def test_a_note_being_written_isnt_taken_for_a_broken_one(self):
        import shutil
        import tempfile
        from pathlib import Path
        from unittest import mock
        from cloudwall.radio.receive import Outbox as Box
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        box, seen = Box(d / "out"), []
        (d / "scan.mp3").write_bytes(b"ID3mp3")
        real = Path.write_text

        def slow(path, data, *a, **k):              # the sender looks between the file's opening and its writing
            with path.open("w") as f:
                seen.append(box.pending())
                return f.write(data)
        with mock.patch.object(Path, "write_text", slow):
            box.take(d / "scan.mp3", {"freq": 119_000_000, "start": 1.0, "end": 2.0})
        self.assertIs(Path.write_text, real)
        self.assertEqual(seen, [[]])
        (meta, audio, _), = box.pending()
        self.assertEqual((meta["type"], audio.read_bytes()), ("mp3", b"ID3mp3"))


class CallAudio(unittest.TestCase):
    def test_a_calls_audio_is_kept_by_the_browser_and_other_answers_arent(self):
        import threading
        import urllib.error
        import urllib.request
        from cloudwall.app.admin import Admin
        from cloudwall.core import config
        from cloudwall.memory.calls import Calls
        from cloudwall.serve.server import make_server
        cfg = config.load(None)
        cfg["server"]["host"], cfg["server"]["port"] = "127.0.0.1", 0
        srv = make_server(cfg, None)
        calls = Calls(":memory:")
        srv.admin = Admin(cfg, [], calls=calls)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        cid = calls.add("Pi", 118_700_000, "Tower", "tower", 1000.0, 1002.0, -20, b"RIFFaudio")
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with urllib.request.urlopen(f"{base}/api/radio/calls/{cid}", timeout=5) as r:
            self.assertEqual((r.read(), r.headers.get_all("Cache-Control")), (b"RIFFaudio", ["private, max-age=86400"]))
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"{base}/api/radio/calls/{cid + 1}", timeout=5)
        self.assertEqual((e.exception.code, e.exception.headers.get_all("Cache-Control")), (404, ["no-store"]))


if __name__ == "__main__":
    unittest.main()
