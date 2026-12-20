import contextlib
import io
import json
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from cloudwall.memory.store import Store
from cloudwall.operate import cli, fleet
from cloudwall.reference import drawings

import support

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule

DAY = 86400


def row(type_code, name=None, hexid="a1", airline=None, ts=0.0, day=None):
    return {"type": type_code, "type_name": name, "model": None, "hex": hexid,
            "airline_icao": airline and airline[0], "airline": airline and airline[1], "ts": ts,
            "day": day or time.strftime("%Y-%m-%d", time.localtime(ts))}


class ExportTest(unittest.TestCase):
    def test_types_are_counted_most_seen_first_with_what_is_missing(self):
        now = time.time()
        asa, qxe = ("ASA", "Alaska Airlines"), ("QXE", "Horizon Air")
        house = [row("B738", "Boeing 737-800", f"b{i % 4}", asa, now - i * DAY) for i in range(6)]
        house += [row("E75L", "Embraer 175", "e1", qxe, now), row("e75l", "Embraer 175", "e2", qxe, now)]
        cabin = [row("ZZ9Q", "Something new", "z1", ts=now), row(None, "Vans RV-15"), row(None, "Vans RV-15"), row("", None)]
        got = fleet.export([("Home", house), ("Cabin", cabin)])
        self.assertEqual((got["flyovers"], got["with_type"], got["types"]), (12, 9, 3))
        self.assertEqual(got["logbooks"], ["Home", "Cabin"])
        self.assertEqual([t["type"] for t in got["seen"]], ["B738", "E75L", "ZZ9Q"])     # codes taken as upper case
        b738 = got["seen"][0]
        self.assertEqual((b738["flyovers"], b738["airframes"], b738["percent"]), (6, 4, 66.67))
        self.assertEqual(b738["airlines"], [{"icao": "ASA", "name": "Alaska Airlines", "flyovers": 6}])
        self.assertEqual(b738["last"], time.strftime("%Y-%m-%d", time.localtime(now)))
        self.assertEqual(b738["missing"], [])
        self.assertTrue(b738["cloudwall"]["drawing"] and b738["cloudwall"]["measurements"])
        new = got["seen"][2]
        self.assertEqual(new["missing"], ["drawing", "measurements", "wake", "seats", "write_up"])
        self.assertEqual(new["cloudwall"]["shape"], "narrow")
        self.assertEqual(got["types_missing"]["drawing"], ["ZZ9Q"])
        self.assertEqual(got["covered_percent"]["drawing"], round(100 * 8 / 9, 1))
        self.assertEqual(got["without_type"], [{"name": "Vans RV-15", "flyovers": 2}, {"name": "(nothing known)", "flyovers": 1}])

    def test_dates_are_each_flyovers_own_day(self):
        support.host_zone(self, "America/Los_Angeles")
        ts = 1797139800.0                       # 00:30 on 13 December 2026 in Florida, the 12th here
        got = fleet.export([("Florida", [row("B738", ts=ts, day="2026-12-13"), row("B738", ts=ts - DAY, day="2026-12-12")])])
        self.assertEqual((got["seen"][0]["first"], got["seen"][0]["last"]), ("2026-12-12", "2026-12-13"))

    def test_an_empty_logbook(self):
        got = fleet.export([])
        self.assertEqual((got["flyovers"], got["seen"], got["covered_percent"]["drawing"]), (0, [], None))


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = self.dir / "config.toml"
        self.cfg.write_text(f'[storage]\ndb_path = "{self.dir}/cloudwall.db"\n')
        for name, types in (("cloudwall.db", ["B738", "B738", "C172"]), ("cloudwall-cabin.db", ["C172"])):
            s = Store(str(self.dir / name))
            for i, t in enumerate(types):
                s.add_sighting(ts=time.time() - i, day="2026-12-04", hex=f"h{i}", type=t, type_name=None)
            s.close()
        sqlite3.connect(self.dir / "calls.db").execute("CREATE TABLE calls(id INTEGER)").connection.close()

    def test_printed_from_every_logbook(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["types", "--config", str(self.cfg)])
        got = json.loads(out.getvalue())
        self.assertEqual(sorted(got["logbooks"]), ["cloudwall-cabin.db", "cloudwall.db"])   # calls.db keeps no flyovers
        self.assertEqual([(t["type"], t["flyovers"]) for t in got["seen"]], [("B738", 2), ("C172", 2)])

    def test_written_to_a_file(self):
        to, said = self.dir / "types.json", io.StringIO()
        with contextlib.redirect_stdout(said):
            cli.main(["types", "--config", str(self.cfg), "--to", str(to)])
        self.assertEqual(json.loads(to.read_text())["flyovers"], 4)
        self.assertIn("4 flyovers of 2 types", said.getvalue())


class DrawingsTest(unittest.TestCase):
    def test_only_the_top_level_keys_are_types(self):
        js = ('const x = { NOPE: 1 };\nexport const types = {\n  // A0: "not this"\n  A1: "a", B2: ["b", { lower: 1, C3: 2 }],\n'
              '  "D4": "d", E5: pick({ F6: 1 }), /* G7: 1 */ H8: (n) => (n ? "h" : "i"),\n};\nconst after = { Z9: 1 };')
        self.assertEqual(drawings.keys_of(js), ["A1", "B2", "D4", "E5", "H8"])
        self.assertEqual(drawings.keys_of("nothing here"), [])
        self.assertEqual(drawings.keys_of("export const types = { A1: 1, /* never closed"), ["A1"])

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_the_same_types_as_the_page_draws(self):
        web = Path(drawings.paths.WEB / "js" / "profiles.js").as_uri()
        script = f'const {{ knownTypes }} = await import("{web}"); console.log(JSON.stringify(knownTypes()));'
        out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=True)
        self.assertEqual(drawings.drawn(), set(json.loads(out.stdout)))


if __name__ == "__main__":
    unittest.main()
