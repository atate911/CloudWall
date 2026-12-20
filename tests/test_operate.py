import errno
import io
import json
import os
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from cloudwall.app import main as M
from cloudwall.core import config, health, paths, schema
from cloudwall.memory.store import Store
from cloudwall.operate import backup, cli, doctor, install as inst
from cloudwall.operate.system import System


def mode(p):
    return stat.S_IMODE(os.lstat(p).st_mode)


class MachineTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.said = []

    def system(self, dry_run=False):
        return System(self.root, dry_run, say=self.said.append)

    def at(self, p):
        return self.root / p.lstrip("/")


class InstallTest(MachineTest):
    def test_a_wall_is_set_up_with_everything_in_its_place(self):
        s = inst.install(inst.Options("wall"), self.system())
        self.assertTrue(self.at("/opt/cloudwall/current/cloudwall/__init__.py").exists())
        self.assertTrue(os.readlink(self.at("/opt/cloudwall/current")).startswith("releases/"))
        self.assertEqual(self.at(inst.CONFIG).read_text(), schema.starter())
        self.assertEqual(mode(self.at(inst.CONFIG)), 0o640)                  # holds keys
        self.assertEqual(mode(self.at(inst.VAR)), 0o750)
        unit = self.at(inst.UNIT).read_text()
        for line in ("User=cloudwall", "ExecStart=/usr/bin/python3 -m cloudwall", "Restart=always",
                     "ProtectSystem=strict", "Environment=CLOUDWALL_DATA=/var/lib/cloudwall"):
            self.assertIn(line, unit)
        self.assertIn("cloudwall:", self.at("/etc/passwd").read_text())
        self.assertIn("exec /usr/bin/python3 -m cloudwall", self.at(inst.BIN).read_text())
        self.assertIn("run systemctl restart cloudwall", s.done)

    def test_installing_again_changes_nothing(self):
        inst.install(inst.Options("wall"), self.system())
        again = inst.install(inst.Options("wall"), self.system())
        self.assertEqual(again.done, [])

    def test_settings_already_there_are_never_overwritten(self):
        inst.install(inst.Options("wall"), self.system())
        self.at(inst.CONFIG).write_text('[home]\nlat = 44.0\nlon = -121.3\n')
        inst.install(inst.Options("wall"), self.system())
        self.assertIn("44.0", self.at(inst.CONFIG).read_text())

    def test_new_code_is_a_new_release_and_old_ones_are_cleared(self):
        src = self.root / "src" / "cloudwall"
        shutil.copytree(paths.PACKAGE, src, ignore=shutil.ignore_patterns("__pycache__"))
        for n in range(5):
            (src / "edition.py").write_text(f"N = {n}\n")
            s = inst.install(inst.Options("wall", source=src), self.system())
            self.assertIn("run systemctl restart cloudwall", s.done)
            os.utime(self.at("/opt/cloudwall/current").resolve(), (1e9 + n, 1e9 + n))      # each newer than the last
        releases = list(self.at("/opt/cloudwall/releases").iterdir())
        self.assertEqual(len(releases), inst.KEEP_RELEASES)
        current = Path(os.readlink(self.at("/opt/cloudwall/current"))).name
        self.assertIn(current, [r.name for r in releases])
        self.assertIn("N = 4", (self.at("/opt/cloudwall/current") / "cloudwall/edition.py").read_text())

    def test_an_update_doesnt_restart_into_settings_that_wont_start(self):
        src = self.root / "src" / "cloudwall"
        shutil.copytree(paths.PACKAGE, src, ignore=shutil.ignore_patterns("__pycache__"))
        inst.install(inst.Options("wall", source=src), self.system())
        self.at(inst.CONFIG).write_text('[tracking]\nradius_nm = "far"\n')
        (src / "edition.py").write_text("N = 2\n")
        system = self.system()
        with self.assertRaises(SystemExit) as e:
            inst.install(inst.Options("wall", source=src), system)
        self.assertIn("radius_nm", str(e.exception))
        self.assertIn("carries on", str(e.exception))
        self.assertNotIn("run systemctl restart cloudwall", system.done)

    def test_a_dry_run_changes_nothing(self):
        s = inst.install(inst.Options("wall"), self.system(dry_run=True))
        self.assertTrue(s.done)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertTrue(all(line.startswith("would ") for line in self.said))

    def test_on_the_internet_through_caddy(self):
        self.at(inst.CADDYFILE).parent.mkdir(parents=True)
        self.at(inst.CADDYFILE).write_text("other.example.com {\n\trespond hello\n}\n")
        inst.install(inst.Options("wall", public="sky.example.com"), self.system())
        caddyfile = self.at(inst.CADDYFILE).read_text()
        self.assertIn("other.example.com", caddyfile)
        self.assertEqual(caddyfile.count(f"import {inst.CADDY_SITE}"), 1)
        self.assertIn("reverse_proxy 127.0.0.1:5050", self.at(inst.CADDY_SITE).read_text())
        self.assertTrue(self.at(inst.CADDYFILE + ".before-cloudwall").exists())
        cfg = config.load(self.at(inst.CONFIG))
        self.assertEqual((cfg["server"]["host"], cfg["server"]["address"]), ("127.0.0.1", "sky.example.com"))
        self.assertTrue(cfg["server"]["key"])
        inst.install(inst.Options("wall", public="sky.example.com"), self.system())
        self.assertEqual(self.at(inst.CADDYFILE).read_text().count("import"), 1)
        inst.uninstall("wall", system=self.system())
        self.assertNotIn("import", self.at(inst.CADDYFILE).read_text())
        self.assertFalse(self.at(inst.CADDY_SITE).exists())

    def test_uninstall_keeps_settings_and_logbooks_unless_purged(self):
        inst.install(inst.Options("wall"), self.system())
        inst.uninstall("wall", system=self.system())
        self.assertFalse(self.at(inst.UNIT).exists() or self.at(inst.OPT).exists() or self.at(inst.BIN).exists())
        self.assertTrue(self.at(inst.CONFIG).exists() and self.at(inst.VAR).exists())
        inst.uninstall("wall", purge=True, system=self.system())
        self.assertFalse(self.at(inst.ETC).exists() or self.at(inst.VAR).exists())

    def test_a_panel_opens_the_wall_at_login(self):
        inst.install(inst.Options("panel", wall_url="http://wall.local:5050/k/tafo-kemi-luza-nobe/",
                                  desktop_user="pi"), self.system())
        self.assertIn("CLOUDWALL_URL='http://wall.local:5050/k/tafo-kemi-luza-nobe'", self.at(inst.PANEL_CONF).read_text())
        self.assertEqual(mode(self.at(inst.PANEL_CONF)), 0o640)              # holds the key
        autostart = self.at("/home/pi/.config/labwc/autostart")
        self.assertIn(inst.KIOSK_BIN, autostart.read_text())
        inst.install(inst.Options("panel", wall_url="http://wall.local:5050/k/tafo-kemi-luza-nobe/",
                                  desktop_user="pi"), self.system())
        self.assertEqual(autostart.read_text().count(inst.KIOSK_BIN), 1)
        inst.uninstall("panel", desktop_user="pi", system=self.system())
        self.assertNotIn(inst.KIOSK_BIN, autostart.read_text())

    def test_a_panel_on_the_walls_own_machine_finds_its_key(self):
        inst.install(inst.Options("wall"), self.system())
        config.write_setting(self.at(inst.CONFIG), "server", "key", "tafo-kemi-luza-nobe")
        inst.install(inst.Options("panel", desktop_user="pi"), self.system())
        self.assertIn("localhost:5050/k/tafo-kemi-luza-nobe", self.at(inst.PANEL_CONF).read_text())


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = self.dir / "config.toml"
        self.db = self.dir / "data" / "cloudwall.db"
        self.cfg.write_text(f'[home]\nlat = 45.6\nlon = -122.5\n[storage]\ndb_path = "{self.db}"\n')
        self.db.parent.mkdir()
        s = Store(str(self.db))
        s.add_sighting(ts=1.0, day="2026-11-27", hex="a1", callsign="ASA1")
        s.close()
        (self.db.parent / "places.json").write_text("[]")

    def test_a_backup_comes_back_whole(self):
        out = backup.backup(self.cfg, self.dir / "b.tar.gz", say=lambda *a: None)
        self.assertEqual(mode(out), 0o600)
        names = {f["name"] for f in backup.read_manifest(out)["files"]}
        self.assertEqual(names, {"config/config.toml", "data/cloudwall.db", "data/places.json"})
        self.db.unlink()
        self.cfg.write_text(self.cfg.read_text() + "# changed\n")
        self.assertEqual(backup.restore(out, self.cfg, yes=False, say=lambda *a: None), [])
        self.assertFalse(self.db.exists())
        backup.restore(out, self.cfg, yes=True, say=lambda *a: None)
        self.assertNotIn("# changed", self.cfg.read_text())
        self.assertEqual(Store(str(self.db)).count("1"), 1)

    def test_the_owners_password_comes_back_with_a_backup(self):
        from cloudwall.core import keys
        keys.set_password("correct horse battery", self.cfg)
        out = backup.backup(self.cfg, self.dir / "b.tar.gz", say=lambda *a: None)
        self.assertIn("config/owner", {f["name"] for f in backup.read_manifest(out)["files"]})
        (self.dir / "owner").unlink()
        backup.restore(out, self.cfg, yes=True, say=lambda *a: None)
        self.assertTrue(keys.password_matches("correct horse battery", (self.dir / "owner").read_text()))

    def test_backups_in_the_default_folder_are_kept_to_a_few(self):
        folder = backup.default_folder(config.load(self.cfg))
        folder.mkdir()
        for i in range(backup.KEEP + 3):
            (folder / f"cloudwall-old-2026010{i:02d}.tar.gz").write_bytes(b"")
        backup.backup(self.cfg, say=lambda *a: None)
        self.assertEqual(len(list(folder.glob("cloudwall-*.tar.gz"))), backup.KEEP)

    def test_stations_go_in_and_the_radios_calls_stay_out(self):
        (self.db.parent / "stations.json").write_text('{"stations": {}}')
        (self.db.parent / "calls.db").write_bytes(b"")
        out = backup.backup(self.cfg, self.dir / "b.tar.gz", say=lambda *a: None)
        names = {f["name"] for f in backup.read_manifest(out)["files"]}
        self.assertIn("data/stations.json", names)
        self.assertNotIn("data/calls.db", names)

    def test_the_alert_address_and_the_backup_days_work_as_soon_as_saved(self):
        from cloudwall.app.watch import Watch
        w = Watch(config.load(self.cfg), [])
        self.assertEqual(w.notify_url, "")
        config.write_setting(self.cfg, "health", "notify_url", "https://ntfy.example/cw")
        config.write_setting(self.cfg, "storage", "backup_days", 3)
        self.assertEqual(w.notify_url, "https://ntfy.example/cw")
        self.assertEqual(w.saved("storage")["backup_days"], 3)
        self.assertNotIn("settings.changed", [f.code for f in w.settings()])

    def test_the_watcher_makes_the_daily_backup_and_says_when_it_cant(self):
        import time
        from cloudwall.app.watch import Watch
        cfg = config.load(self.cfg)
        w = Watch(cfg, [], data_dir=self.db.parent)
        self.assertEqual([f.code for f in w.backups()], [])                 # the first is being made
        for _ in range(100):
            if not w.backing_up:
                break
            time.sleep(0.05)
        folder = backup.default_folder(cfg)
        self.assertEqual(len(list(folder.glob("cloudwall-*.tar.gz"))), 1)
        self.assertEqual(list(w.backups()), [])
        self.assertEqual(len(list(folder.glob("cloudwall-*.tar.gz"))), 1)
        w.backup_error = "No space left on device"
        self.assertEqual([f.code for f in w.backups()], ["backup.none"])
        cfg["storage"]["backup_days"] = 0                                    # by hand only: said once a month old
        w.backup_error = None
        old = time.time() - 40 * 86400
        for p in folder.glob("*.tar.gz"):
            os.utime(p, (old, old))
        self.assertEqual([f.code for f in w.backups()], ["backup.none"])


class LogbookFilesTest(unittest.TestCase):
    """What a backup, `cloudwall types` and the control board count as logbooks: the files CloudWall names."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def kept(self, db_path, others, strangers=()):
        data = self.dir / "data"
        data.mkdir()
        cfg = self.dir / "config.toml"
        cfg.write_text(f'[home]\nlat = 45.6\nlon = -122.5\n[storage]\ndb_path = "{data / db_path}"\n')
        from cloudwall.memory.incidents import Incidents
        from cloudwall.operate import fleet
        for name in (db_path, *[config.logbook_path(data / db_path, pid).name for pid in others], *strangers):
            if name == "health.db":
                Incidents(str(data / name)).close()
                continue
            s = Store(str(data / name))
            s.add_sighting(ts=1.0, day="2026-11-27", hex="a1", callsign="ASA1")
            s.close()
        out = backup.backup(cfg, self.dir / "b.tar.gz", say=lambda *a: None)
        books = [p.name for p in config.logbook_files(data / db_path)]
        self.assertEqual(sorted(f["name"][5:] for f in backup.read_manifest(out)["files"] if f["name"].startswith("data/")), books)
        self.assertEqual(fleet.from_files(config.load(cfg))["flyovers"], 1 + len(others))
        return books

    def test_the_usual_name(self):
        self.assertEqual(self.kept("cloudwall.db", ["cabin"], ["health.db", "calls.db", "unrelated-app.db"]),
                         ["cloudwall-cabin.db", "cloudwall.db", "health.db"])

    def test_a_name_of_its_own(self):
        self.assertEqual(self.kept("home.sqlite", ["cabin"], ["home-cabin.db", "other.sqlite"]),
                         ["home-cabin.sqlite", "home.sqlite"])

    def test_a_name_with_no_extension(self):
        self.assertEqual(self.kept("home", ["cabin"], ["homestead.db", "unrelated-app.db"]), ["home", "home-cabin.db"])

    def test_several_places(self):
        self.assertEqual(self.kept("cloudwall.db", ["cabin", "cabin-2", "boat"], ["cloudwall.db.damaged-20261201-120000"]),
                         ["cloudwall-boat.db", "cloudwall-cabin-2.db", "cloudwall-cabin.db", "cloudwall.db"])


class RestoreTest(unittest.TestCase):
    """A restore checks everything first, and either finishes or leaves things as they were."""

    class Machine(System):
        """A pretend root where systemctl answers as told."""

        def __init__(self, root, stop=0, start=0):
            super().__init__(root, say=lambda *a: None)
            self.codes, self.calls = {"stop": stop, "start": start}, []
            unit = self.path(config.INSTALLED_UNIT)
            unit.parent.mkdir(parents=True, exist_ok=True)
            unit.write_text("")

        def run(self, cmd, check=True, quiet=False):
            self.calls.append(" ".join(cmd))
            code = self.codes.get(cmd[1], 0)
            if isinstance(code, BaseException):
                raise code
            return subprocess.CompletedProcess(cmd, code, "", "")

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = self.dir / "config.toml"
        self.db = self.dir / "data" / "cloudwall.db"
        self.db.parent.mkdir()
        self.cfg.write_text(f'[home]\nlat = 45.6\nlon = -122.5\n[storage]\ndb_path = "{self.db}"\n')
        self.log(self.db, "SNAP", 1)
        (self.db.parent / "places.json").write_text("[]")
        self.snap = backup.backup(self.cfg, self.dir / "snap.tar.gz", say=lambda *a: None)
        # since then: a new line in the settings, and flyovers the running CloudWall hadn't checkpointed
        self.cfg.write_text(self.cfg.read_text() + "# since\n")
        (self.db.parent / "places.json").write_text("[] ")
        self.log(self.db, "SINCE", 20)
        subprocess.run([sys.executable, "-c", f"""
import os, sys; sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})
from cloudwall.memory.store import Store
s = Store({str(self.db)!r})
for i in range(30): s.add_sighting(ts=200.0 + i, day="2026-12-14", hex=f"c{{i:05x}}", callsign="LIVE")
os._exit(0)"""], check=True)
        self.assertTrue(Path(f"{self.db}-wal").exists())

    @staticmethod
    def log(db, callsign, n):
        s = Store(str(db))
        for i in range(n):
            s.add_sighting(ts=100.0 + i, day="2026-12-01", hex=f"{callsign[:1].lower()}{i:05x}", callsign=callsign)
        s.close()

    def unchanged(self):
        self.assertTrue(self.cfg.read_text().endswith("# since\n"))
        self.assertEqual((self.db.parent / "places.json").read_text(), "[] ")
        s = Store(str(self.db))
        self.addCleanup(s.close)
        self.assertEqual((s.count("callsign='SNAP'"), s.count("callsign='SINCE'"), s.count("callsign='LIVE'")), (1, 20, 30))
        self.assertEqual([p.name for p in self.dir.rglob("*.restoring")], [])

    def restore(self, machine=None, archive=None):
        said = []
        try:
            return backup.restore(archive or self.snap, self.cfg, yes=True, system=machine, say=said.append)
        finally:
            self.said = said

    def test_it_comes_back_and_what_it_replaced_is_kept_beside_it(self):
        m = self.Machine(self.dir / "root")
        self.assertEqual(self.restore(m), [self.cfg, self.db, self.db.parent / "places.json"])
        self.assertEqual(m.calls, ["systemctl stop cloudwall", "systemctl start cloudwall"])
        self.assertNotIn("# since", self.cfg.read_text())
        s = Store(str(self.db))
        self.addCleanup(s.close)
        self.assertEqual(s.count("1"), 1)
        old = Store(f"{self.db}{backup.ASIDE}")         # with its -wal beside it: nothing it held is lost
        self.addCleanup(old.close)
        self.assertEqual(old.count("1"), 51)
        self.assertIn("CloudWall started again", self.said[-1])
        self.assertIn(f"What they replaced is kept beside each as <name>{backup.ASIDE} until the next restore replaces it: "
                      f"{self.cfg}, {self.db}, {self.db.parent / 'places.json'}.", self.said[-1])

    def test_a_service_that_wont_stop_is_left_as_it_was(self):
        m = self.Machine(self.dir / "root", stop=1)
        with self.assertRaisesRegex(SystemExit, "wouldn't stop, so nothing was changed"):
            self.restore(m)
        self.assertEqual(m.calls, ["systemctl stop cloudwall", "systemctl start cloudwall"])      # if it did stop after all
        self.unchanged()

    def test_stopped_while_the_service_stops_it_is_started_again(self):
        m = self.Machine(self.dir / "root", stop=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.restore(m)
        self.assertEqual(m.calls, ["systemctl stop cloudwall", "systemctl start cloudwall"])
        self.unchanged()

    def test_stopped_part_way_every_file_is_put_back(self):
        real, n = os.replace, []

        def interrupted(src, dst):
            if str(src).endswith(".restoring"):
                n.append(src)
                if len(n) == 3:
                    raise KeyboardInterrupt
            return real(src, dst)
        m = self.Machine(self.dir / "root")
        with mock.patch.object(backup.os, "replace", interrupted), self.assertRaises(KeyboardInterrupt):
            self.restore(m)
        self.assertEqual(m.calls, ["systemctl stop cloudwall", "systemctl start cloudwall"])
        self.assertTrue(Path(f"{self.db}-wal").exists())
        self.unchanged()

    def test_a_damaged_backup_changes_nothing(self):
        raw = self.snap.read_bytes()
        flipped = self.dir / "flipped.tar.gz"
        flipped.write_bytes(raw[:len(raw) // 2] + bytes([raw[len(raw) // 2] ^ 0xFF]) + raw[len(raw) // 2 + 1:])

        def remade(name, change):
            """The backup made again, whole as an archive, with one member changed in it."""
            out = self.dir / name
            with tarfile.open(self.snap, "r:gz") as src, tarfile.open(out, "w:gz") as dst:
                manifest = json.loads(src.extractfile("manifest.json").read())
                members = {m.name: src.extractfile(m).read() for m in src if m.name != "manifest.json"}
                change(manifest, members)
                for n, data in [("manifest.json", json.dumps(manifest).encode()), *members.items()]:
                    info = tarfile.TarInfo(n)
                    info.size = len(data)
                    dst.addfile(info, io.BytesIO(data))
            return out

        def bad_page(manifest, members):
            db = bytearray(members["data/cloudwall.db"])
            db[8192:8200] = b"\xff" * 8                   # the third page's header
            members["data/cloudwall.db"] = bytes(db)
        before = lambda manifest, members: [f.pop(k) for f in manifest["files"] for k in ("size", "sha256")]     # an older backup's list
        cases = {flipped: "can't be read",
                 remade("checksum.tar.gz", bad_page): "checksum differs",
                 remade("old.tar.gz", lambda m, ms: (before(m, ms), bad_page(m, ms))): "logbook data/cloudwall.db in it isn't sound",
                 remade("short.tar.gz", lambda m, ms: ms.update({"data/places.json": b"["})): "is 1 bytes, but was 2"}
        for archive, why in cases.items():
            m = self.Machine(self.dir / "root")
            with self.assertRaisesRegex(SystemExit, why, msg=archive.name):
                self.restore(m, archive)
            self.assertEqual(m.calls, [])
            self.unchanged()

    def test_a_disk_that_fills_while_the_files_are_written_changes_nothing(self):
        real, n = os.open, []

        def full(p, *a, **kw):
            if str(p).endswith(".restoring"):
                n.append(p)
                if len(n) == 3:
                    raise OSError(errno.ENOSPC, "No space left on device")
            return real(p, *a, **kw)
        m = self.Machine(self.dir / "root")
        with mock.patch.object(backup.os, "open", full), self.assertRaisesRegex(SystemExit, "No space left on device.*nothing was changed"):
            self.restore(m)
        self.assertEqual(m.calls, [])
        self.unchanged()

    def test_a_disk_error_part_way_puts_every_file_back(self):
        real, n = os.replace, []

        def failing(src, dst):
            if str(src).endswith(".restoring"):
                n.append(src)
                if len(n) == 3:
                    raise OSError(errno.EIO, "Input/output error")
            return real(src, dst)
        m = self.Machine(self.dir / "root")
        with mock.patch.object(backup.os, "replace", failing), \
                self.assertRaisesRegex(SystemExit, "Input/output error.*put back as it was, so nothing was changed"):
            self.restore(m)
        self.assertEqual(m.calls, ["systemctl stop cloudwall", "systemctl start cloudwall"])
        self.assertTrue(Path(f"{self.db}-wal").exists())
        self.unchanged()

    def test_a_service_that_wont_start_again_is_said(self):
        m = self.Machine(self.dir / "root", start=1)
        with self.assertRaisesRegex(SystemExit, "files are back, but CloudWall didn't start again"):
            self.restore(m)
        self.assertEqual(m.calls, ["systemctl stop cloudwall", "systemctl start cloudwall"])
        self.assertNotIn("# since", self.cfg.read_text())

    def test_restore_uses_the_same_fallback_as_startup_or_stops(self):
        cfg = config.load(self.cfg)
        good = Path(f"{self.cfg}.good")
        good.write_text(self.cfg.read_text())
        self.cfg.write_text("[home]\nlat = 33\n")
        archive = backup.backup(self.cfg, self.dir / "fallback.tar.gz", cfg=cfg, say=lambda *a: None)
        self.assertIn(self.db, self.restore(archive=archive))
        good.write_text("broken")
        archive = backup.backup(self.cfg, self.dir / "broken.tar.gz", cfg=cfg, say=lambda *a: None)
        m = self.Machine(self.dir / "root")
        with self.assertRaisesRegex(SystemExit, "cannot determine the data folder"):
            self.restore(m, archive)
        self.assertEqual(m.calls, [])

    def test_the_logbooks_go_where_the_restored_settings_keep_them(self):
        moved = self.dir / "moved" / "cloudwall.db"
        moved.parent.mkdir()
        self.cfg.write_text(f'[home]\nlat = 45.6\nlon = -122.5\n[storage]\ndb_path = "{moved}"\n')
        shutil.rmtree(self.db.parent)                   # a new disk
        self.restore()
        self.assertIn(f"  the data folder, as its settings give it: {self.db.parent}", self.said)
        after = config.load(self.cfg)["storage"]["db_path"]
        self.assertEqual(after, str(self.db))
        s = Store(after)
        self.addCleanup(s.close)
        self.assertEqual(s.count("1"), 1)
        self.assertEqual(list(moved.parent.iterdir()), [])


class StopTest(unittest.TestCase):
    """`systemctl stop` (SIGTERM) closes every logbook: a -wal file left holding flyovers is lost to a restore."""

    def test_a_closed_logbook_keeps_everything_in_its_own_file(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d, "cloudwall.db")
            s = Store(str(db))
            reader = sqlite3.connect(db)           # still reading: the store's close isn't the last, which SQLite tidies
            reader.execute("SELECT 1 FROM cache").fetchall()
            for i in range(20):
                s.add_sighting(ts=1.0 + i, day="2026-12-14", hex=f"a{i:05x}", callsign="LIVE")
            s.close()
            shutil.copy(db, Path(d, "copy.db"))
            reader.close()
            self.assertEqual(Store(str(Path(d, "copy.db"))).count("1"), 20)

    def test_sigterm_ends_the_server_and_every_place_and_logbook_is_closed(self):

        class Place:
            def __init__(self, store):
                self.store, self.stopped = store, threading.Event()
                self.threads = [threading.Thread(target=self.stopped.wait, daemon=True)]
                self.threads[0].start()

            def stop(self):
                self.stopped.set()

        closed = []

        class Book:
            def __init__(self, name):
                self.path, self.close = name, lambda: closed.append(name)
        shared = Book("cloudwall.db")
        places = [Place(shared), Place(shared), Place(Book("cloudwall-cabin.db"))]
        was = signal.signal(signal.SIGTERM, M._stop)
        self.addCleanup(signal.signal, signal.SIGTERM, was)
        with self.assertRaises(KeyboardInterrupt):
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(5)
        M.close_up(places, [Book("health.db"), Book("calls.db")])
        self.assertTrue(all(not t.is_alive() for p in places for t in p.threads))
        self.assertEqual(closed, ["cloudwall.db", "cloudwall-cabin.db", "health.db", "calls.db"])


class FindTest(unittest.TestCase):
    def test_on_an_installed_machine_the_installed_settings_are_read_from_anywhere(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            installed, unit = Path(d, "etc-config.toml"), Path(d, "cloudwall.service")
            installed.write_text("[tracking]\nradius_nm = 20\n")
            old = Path(d, "checkout")
            old.mkdir()
            (old / "config.toml").write_text("[tracking]\nradius_nm = 9\n")
            cwd = os.getcwd()
            os.chdir(old)
            try:
                with mock.patch.object(config, "INSTALLED", installed), mock.patch.object(config, "INSTALLED_UNIT", unit):
                    self.assertEqual(config.find(), Path("config.toml"))
                    unit.write_text("[Service]\n")
                    self.assertEqual(config.find(), installed)
            finally:
                os.chdir(cwd)


class DoctorTest(unittest.TestCase):
    def test_a_broken_settings_file_is_named_and_the_rest_still_checked(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            p.write_text('[tracking]\nradius_nm = "far"\n')
            found, worst = doctor.doctor(p, offline=True)
        self.assertEqual(worst, health.FAIL)
        [bad] = [f for f in found if f.part == "settings"]
        self.assertIn("radius_nm", bad.summary)
        self.assertTrue(bad.detail and bad.fix)
        self.assertTrue(any(f.part == "storage" for f in found))

    def test_a_cloudwall_woken_by_the_asking_isnt_called_offline(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        asked = []

        class Wall(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                asked.append(self.path)
                woke = len(asked) >= 2                                   # positions by the second ask
                body = json.dumps({"status": {"ok": woke, "updated": time.time() if woke else 0,
                                              "source": "opendata.adsb.fi", "error": None}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Wall)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            p.write_text(f"[server]\nport = {srv.server_address[1]}\n")
            found = list(doctor.server(doctor.Context(p, offline=True)))
        self.assertEqual([(f.part, f.state) for f in found], [("server", health.OK)])
        self.assertGreaterEqual(len(asked), 2)

    def test_a_check_that_breaks_is_a_finding_not_a_crash(self):
        def broken(ctx):
            raise RuntimeError("oops")
        found = health.run(None, [("radio", broken)])
        self.assertEqual((found[0].part, found[0].state), ("radio", health.FAIL))

    def test_every_warning_says_what_to_do(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            p.write_text("")
            found, _ = doctor.doctor(p, offline=True)
        for f in found:
            if f.state in (health.WARN, health.FAIL):
                self.assertTrue(f.detail and f.fix, f)


class ReportTest(unittest.TestCase):
    def test_keys_and_positions_are_masked(self):
        text = cli.mask('[home]\nlat = 45.636284\nlon = -122.677496\n[server]\nkey = "tafo-kemi-luza-nobe"\n'
                        '[flightradar24]\napi_key = "abc123"\n[map]\nurl = "https://x/?key=K"\n')
        for secret in ("tafo", "abc123", "key=K", "636284", "677496"):
            self.assertNotIn(secret, text)
        self.assertIn("lat = 45.63", text)


class SurveyTest(MachineTest):

    def write(self, p, text, mode=0o644):
        path = self.at(p)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.chmod(path, mode)

    def a_server(self):
        """Settings holding the key readable by all; the tunnel's sshd with no keepalive."""
        inst.install(inst.Options("wall"), self.system())
        self.write(inst.CONFIG, '[server]\nkey = "tafo-kemi-luza-nobe"\n')
        self.write("/etc/passwd", "root:x:0:0::/root:/bin/bash\n"
                                  "adsbtunnel:x:998:998::/var/lib/adsbtunnel:/usr/sbin/nologin\n")
        self.write("/var/lib/adsbtunnel/.ssh/authorized_keys",
                   'restrict,port-forwarding,permitlisten="127.0.0.1:18080",permitopen="127.0.0.1:9" ssh-ed25519 AAAA pi\n')
        self.write("/etc/ssh/sshd_config", "PasswordAuthentication no\n")

    def journal(self, cmd):
        import subprocess
        if cmd[0] == "journalctl":
            return subprocess.CompletedProcess(cmd, 0, "CloudWall 0.1.0 on http://0.0.0.0:5050\n"
                                               "private: answering only under /k/tafo-kemi-luza-nobe/ (the wall panel at ...)\n", "")
        return None

    def survey(self, ask=None):
        from cloudwall.operate.survey import Machine, survey
        found = survey(Machine(self.root, ask=ask or (lambda cmd: None)))
        return found, {f.code for f in found if f.code}

    def test_a_server_is_seen_for_what_it_is(self):
        self.a_server()
        found, codes = self.survey(self.journal)
        for code in ("settings.readable", "tunnel.no-keepalive", "access.key-in-log"):
            self.assertIn(code, codes)
        self.assertNotIn("tunnel.unrestricted", codes)

    def test_doctor_fix_repairs_what_is_safe(self):
        from cloudwall.operate import repair
        from cloudwall.operate.survey import Machine
        self.a_server()
        found, _ = self.survey()
        repair.fix(found, self.system(), Machine(self.root, ask=lambda cmd: None), say=lambda *a: None)
        self.assertEqual(mode(self.at(inst.CONFIG)), 0o640)
        self.assertIn("Match User adsbtunnel", self.at(repair.TUNNEL_KEEPALIVE).read_text())
        _, codes = self.survey()
        self.assertFalse({"settings.readable", "tunnel.no-keepalive"} & codes)

    def test_a_tunnel_key_that_lost_its_restrictions(self):
        self.a_server()
        self.write("/var/lib/adsbtunnel/.ssh/authorized_keys", "ssh-ed25519 AAAA pi\n")
        _, codes = self.survey()
        self.assertIn("tunnel.unrestricted", codes)

    def test_caddy_with_its_password_commented_out(self):
        self.write("/etc/caddy/Caddyfile", "sky.example.com {\n\t# basic_auth {\n\t#   me hash\n\t# }\n\treverse_proxy localhost:5050\n}\n")
        _, codes = self.survey()
        self.assertIn("caddy.auth-removed", codes)

    CADDY = "sky.example.com {\n\tbasic_auth {\n\t\tme $2a$14$hash\n\t}\n\treverse_proxy 127.0.0.1:5050\n}\n"

    def test_caddys_password_and_the_private_link(self):
        from cloudwall.operate import repair
        from cloudwall.operate.survey import Machine
        inst.install(inst.Options("wall"), self.system())
        self.write(inst.CONFIG, '[server]\nhost = "127.0.0.1"\nkey = "tafo-kemi-luza-nobe"\nlink_only = false\n', 0o640)
        self.write(inst.CADDYFILE, self.CADDY)
        found, codes = self.survey()
        self.assertIn("caddy.link-asks-password", codes)
        self.assertNotIn("caddy.open", codes)
        repair.fix(found, self.system(), Machine(self.root, ask=lambda cmd: None), say=lambda *a: None)
        self.assertEqual(self.at(inst.CADDYFILE).read_text(),
                         "sky.example.com {\n\t@not_private_link not path /k/*\n\tbasic_auth @not_private_link {\n"
                         "\t\tme $2a$14$hash\n\t}\n\treverse_proxy 127.0.0.1:5050\n}\n")
        self.assertEqual(self.at(inst.CADDYFILE + ".before-link").read_text(), self.CADDY)
        _, codes = self.survey()
        self.assertFalse({"caddy.link-asks-password", "caddy.open"} & codes)
        # no password, and not link-only: open to anyone
        self.write(inst.CADDYFILE, "sky.example.com {\n\treverse_proxy 127.0.0.1:5050\n}\n")
        _, codes = self.survey()
        self.assertIn("caddy.open", codes)
        self.write(inst.CONFIG, '[server]\nhost = "127.0.0.1"\nkey = "tafo-kemi-luza-nobe"\n', 0o640)     # link-only
        _, codes = self.survey()
        self.assertNotIn("caddy.open", codes)

    def test_the_receivers_extras(self):
        self.write("/etc/systemd/system/coverage3d.service", "[Service]\n")
        _, codes = self.survey()
        self.assertIn("coverage3d.separate", codes)

    def test_a_machine_with_nothing_set_up(self):
        found, codes = self.survey()
        self.assertEqual(codes, set())
        self.assertTrue(any(f.part == "install" and f.state == "off" for f in found))


class CaddyTest(unittest.TestCase):
    def test_the_password_spares_the_link_and_nothing_else(self):
        from cloudwall.operate import caddy
        text = ("{\n\temail owner@example.com\n}\n\n(common) {\n\tencode gzip\n}\n\n"
                "files.example.com {\n\tbasic_auth {\n\t\tme hash\n\t}\n\tfile_server\n}\n\n"
                "sky.example.com {  # the wall\n\timport common\n\tbasicauth /* bcrypt Wall {\n\t\tme hash\n\t}\n"
                "\treverse_proxy localhost:5050 {\n\t\theader_up X-Real-IP {remote_host}\n\t}\n}\n")
        self.assertTrue(caddy.password_covers_link(text, 5050))
        new = caddy.let_link_past(text, 5050)
        self.assertIn("\t@not_private_link not path /k/*\n\tbasicauth @not_private_link bcrypt Wall {\n", new)
        self.assertIn("files.example.com {\n\tbasic_auth {\n", new)
        self.assertEqual(new.count("@not_private_link"), 2)
        self.assertFalse(caddy.password_covers_link(new, 5050))
        self.assertEqual(caddy.let_link_past(new, 5050), new)
        self.assertTrue(caddy.guarded(new, 5050))
        self.assertIsNone(caddy.guarded(text, 5051))
        # laid out by hand: said, not changed
        for hand in ("sky.example.com {\n\thandle {\n\t\tbasic_auth {\n\t\t\tme hash\n\t\t}\n\t\treverse_proxy :5050\n\t}\n}\n",
                     "sky.example.com {\n\tbasic_auth /k/* {\n\t\tme hash\n\t}\n\treverse_proxy :5050\n}\n"):
            self.assertTrue(caddy.password_covers_link(hand, 5050), hand)
            with self.assertRaises(ValueError):
                caddy.let_link_past(hand, 5050)
        some = "sky.example.com {\n\tbasic_auth /admin* {\n\t\tme hash\n\t}\n\treverse_proxy :5050\n}\n"
        self.assertFalse(caddy.password_covers_link(some, 5050))
        self.assertEqual(caddy.let_link_past(some, 5050), some)
        self.assertFalse(caddy.guarded("sky.example.com {\n\t# basic_auth {\n\treverse_proxy :5050\n}\n", 5050))
        self.assertIsNone(caddy.guarded("sky.example.com {\n\timport auth\n\treverse_proxy :5050\n}\n", 5050))


class UpgradeTest(unittest.TestCase):

    def test_settings_the_old_version_took_still_start(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            p.write_text('[flightradar24]\nmode = "Always"\n[map]\nstyle = "Dark"\n[kiosk]\nview = "radr"\n')
            with self.assertLogs("cloudwall", "WARNING"):
                cfg = config.load(p)
        self.assertEqual((cfg["flightradar24"]["mode"], cfg["map"]["style"], cfg["kiosk"]["view"]), ("always", "dark", "card"))
        self.assertEqual(len(cfg["_problems"]), 1)

    def test_a_broken_file_falls_back_to_the_last_that_started(self):
        from cloudwall.app import main as M
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            p.write_text("[tracking]\nradius_nm = 20\n")
            M.keep_good(str(p))
            p.write_text('[tracking]\nradius_nm = "far"\n')
            with self.assertLogs("cloudwall", "ERROR"):
                cfg, fallback = M.load_settings(str(p))
            self.assertTrue(fallback)
            self.assertEqual(cfg["tracking"]["radius_nm"], 20)
            self.assertIn("can't be used", cfg["_problems"][0])
            Path(f"{p}.good").unlink()
            with self.assertRaises(SystemExit):
                M.load_settings(str(p))


class GuideTest(unittest.TestCase):

    class Script:
        def __init__(self, *replies):
            self.replies, self.said = list(replies), []

        def say(self, text=""):
            self.said.append(text)

        def ask(self, question, secret=False):
            self.said.append(question)
            return self.replies.pop(0)

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = self.dir / "config.toml"
        self.cfg.write_text("[home]\nlat = 45.59\nlon = -122.474\n")      # the placeholder
        os.chmod(self.cfg, 0o600)
        self.ctx = doctor.Context(self.cfg, offline=True)

    def walk(self, findings, io, recheck=lambda: []):
        from cloudwall.operate import guide
        from cloudwall.operate.survey import Machine
        return guide.walk(findings, io, self.ctx, System(self.dir / "root", say=lambda *a: None),
                          Machine(self.dir / "root", ask=lambda c: None), recheck)

    def test_the_house_is_asked_for_checked_and_written(self):
        io = self.Script("somewhere", "97702")
        out = self.walk([health.trouble("settings.placeholder")], io)
        self.assertTrue(any("isn't a US ZIP code" in s for s in io.said))
        cfg = config.load(self.cfg)
        self.assertAlmostEqual(cfg["home"]["lat"], 44.0, delta=0.3)
        self.assertIn("[home] set to", out[0][1])

    def test_a_problem_only_the_owner_can_fix_is_walked_through_and_checked(self):
        io = self.Script("", "c")
        down = health.trouble("feeds.receiver-down", "your receiver didn't answer")
        out = self.walk([down], io, recheck=lambda: [])
        self.assertEqual(out, [("feeds.receiver-down", "fixed")])
        self.assertTrue(any(s.startswith("   1. ") for s in io.said) and any("it's gone" in s for s in io.said))

    def test_a_repair_is_offered_and_made(self):
        f = health.trouble("storage.low", "0.8 GB free")
        io = self.Script("y")
        out = self.walk([f], io)
        self.assertIn("CloudWall can trim the map tile cache", " ".join(io.said))
        self.assertTrue(out[0][1])

    def test_q_stops(self):
        io = self.Script("q")
        out = self.walk([health.trouble("settings.placeholder"), health.trouble("backup.none")], io)
        self.assertEqual(out, [])

    def test_a_new_port_must_be_free(self):
        from cloudwall.operate import guide
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            taken = s.getsockname()[1]
            with self.assertRaises(guide.Answered):
                guide.answer("server.port-taken", "port", str(taken), self.ctx)
        with self.assertRaises(guide.Answered):
            guide.answer("server.port-taken", "port", "80", self.ctx)


class UpgradeInPlaceTest(MachineTest):
    def test_an_installed_server_is_backed_up_then_updated(self):
        inst.install(inst.Options("wall"), self.system())
        self.at(inst.CONFIG).write_text('[home]\nlat = 44.06\nlon = -121.31\n')
        s = Store(str(self.at(f"{inst.VAR}/cloudwall.db")))
        s.add_sighting(ts=1.0, day="2026-11-27", hex="a1", callsign="ASA1")
        s.close()
        from cloudwall.operate.upgrade import upgrade
        upgrade(self.system(), say=self.said.append)
        self.assertTrue(any("Backed up first" in s for s in self.said))
        self.assertTrue(list(self.at(f"{inst.VAR}/backups").glob("cloudwall-*.tar.gz")))

    def test_settings_that_wouldnt_start_stop_the_upgrade_before_it_begins(self):
        inst.install(inst.Options("wall"), self.system())
        self.at(inst.CONFIG).write_text('[tracking]\nradius_nm = "far"\n')
        from cloudwall.operate.upgrade import upgrade
        system = self.system()
        with self.assertRaises(SystemExit) as e:
            upgrade(system, say=self.said.append)
        self.assertIn("nothing was changed", str(e.exception))
        self.assertEqual(system.done, [])

    def test_again_and_back(self):
        src = self.root / "src" / "cloudwall"
        shutil.copytree(paths.PACKAGE, src, ignore=shutil.ignore_patterns("__pycache__"))
        inst.install(inst.Options("wall", source=src), self.system())
        first = os.readlink(self.at("/opt/cloudwall/current"))
        (src / "edition.py").write_text("N = 2\n")
        inst.install(inst.Options("wall", source=src), self.system())
        second = os.readlink(self.at("/opt/cloudwall/current"))
        self.assertNotEqual(first, second)
        self.assertEqual(inst.rollback(self.system()), first)
        self.assertEqual(os.readlink(self.at("/opt/cloudwall/current")), first)
        self.assertEqual(inst.rollback(self.system()), second)


if __name__ == "__main__":
    unittest.main()
