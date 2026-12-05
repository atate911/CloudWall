"""Setting CloudWall up and looking after it (cloudwall/operate/): each command run against a folder
standing in for a machine, so nothing here touches this one."""
import os
import shutil
import socket
import stat
import tempfile
import time
import unittest
from pathlib import Path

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
        self.assertEqual(mode(self.at(inst.CONFIG)), 0o640)                  # it will hold keys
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
        self.at(inst.CONFIG).write_text('[tracking]\nradius_nm = "far"\n')     # broken since it last started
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
        self.assertIn("other.example.com", caddyfile)                       # the owner's own sites are kept
        self.assertEqual(caddyfile.count(f"import {inst.CADDY_SITE}"), 1)
        self.assertIn("reverse_proxy 127.0.0.1:5050", self.at(inst.CADDY_SITE).read_text())
        self.assertTrue(self.at(inst.CADDYFILE + ".before-cloudwall").exists())
        cfg = config.load(self.at(inst.CONFIG))
        self.assertEqual((cfg["server"]["host"], cfg["server"]["address"]), ("127.0.0.1", "sky.example.com"))
        self.assertTrue(cfg["server"]["key"])                               # private, until there is a sign-in
        inst.install(inst.Options("wall", public="sky.example.com"), self.system())
        self.assertEqual(self.at(inst.CADDYFILE).read_text().count("import"), 1)     # not imported twice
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
        self.assertEqual(mode(self.at(inst.PANEL_CONF)), 0o640)              # the key isn't everyone's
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
        self.assertEqual(backup.restore(out, self.cfg, yes=False, say=lambda *a: None), [])    # only says, without --yes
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
        self.assertNotIn("settings.changed", [f.code for f in w.settings()])     # no restart asked for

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
        self.assertEqual(list(w.backups()), [])                              # made: nothing to say, nothing more made
        self.assertEqual(len(list(folder.glob("cloudwall-*.tar.gz"))), 1)
        w.backup_error = "No space left on device"
        self.assertEqual([f.code for f in w.backups()], ["backup.none"])
        cfg["storage"]["backup_days"] = 0                                    # by hand only: said once it is a month old
        w.backup_error = None
        old = time.time() - 40 * 86400
        for p in folder.glob("*.tar.gz"):
            os.utime(p, (old, old))
        self.assertEqual([f.code for f in w.backups()], ["backup.none"])


class FindTest(unittest.TestCase):
    def test_on_an_installed_machine_the_installed_settings_are_read_from_anywhere(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            installed, unit = Path(d, "etc-config.toml"), Path(d, "cloudwall.service")
            installed.write_text("[tracking]\nradius_nm = 20\n")
            old = Path(d, "checkout")
            old.mkdir()
            (old / "config.toml").write_text("[tracking]\nradius_nm = 9\n")      # left behind by a migration
            cwd = os.getcwd()
            os.chdir(old)
            try:
                with mock.patch.object(config, "INSTALLED", installed), mock.patch.object(config, "INSTALLED_UNIT", unit):
                    self.assertEqual(config.find(), Path("config.toml"))    # not installed: the checkout's
                    unit.write_text("[Service]\n")
                    self.assertEqual(config.find(), installed)              # installed: the system's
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
        self.assertTrue(bad.detail and bad.fix)                             # says what it means and what to do
        self.assertTrue(any(f.part == "storage" for f in found))

    def test_a_cloudwall_woken_by_the_asking_isnt_called_offline(self):
        """A CloudWall paused with no screen open (or just started) has no positions at the moment
        doctor first asks; the asking wakes it. doctor waits for it, rather than say it is offline."""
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


if __name__ == "__main__":
    unittest.main()


class SurveyTest(MachineTest):
    """Machines as they might really be: set up one way or another, or several, half-working."""

    def write(self, p, text, mode=0o644):
        path = self.at(p)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.chmod(path, mode)

    def a_server(self):
        """A server with something wrong in each corner: settings holding the key and readable by
        all, and the tunnel's server end with no keepalive."""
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
        self.assertNotIn("tunnel.unrestricted", codes)                   # its key kept its restrictions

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
        """At the link and behind a password: Caddy's password must spare /k/, and the repair makes it so."""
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
        # no password at all, and the link isn't the only way in: open to anyone
        self.write(inst.CADDYFILE, "sky.example.com {\n\treverse_proxy 127.0.0.1:5050\n}\n")
        _, codes = self.survey()
        self.assertIn("caddy.open", codes)
        self.write(inst.CONFIG, '[server]\nhost = "127.0.0.1"\nkey = "tafo-kemi-luza-nobe"\n', 0o640)     # only at the link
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
        self.assertIn("files.example.com {\n\tbasic_auth {\n", new)          # another site's password is its own
        self.assertEqual(new.count("@not_private_link"), 2)
        self.assertFalse(caddy.password_covers_link(new, 5050))
        self.assertEqual(caddy.let_link_past(new, 5050), new)               # once is enough
        self.assertTrue(caddy.guarded(new, 5050))
        self.assertIsNone(caddy.guarded(text, 5051))                        # no site for that port
        # laid out another way: said, not changed (a route keeps its order; a handle with a matcher, or one
        # that goes elsewhere, isn't where every other address goes to CloudWall; a password on the link alone)
        for hand in ("sky.example.com {\n\troute {\n\t\tbasic_auth {\n\t\t\tme hash\n\t\t}\n\t\treverse_proxy :5050\n\t}\n}\n",
                     "sky.example.com {\n\thandle /wall/* {\n\t\tbasic_auth {\n\t\t\tme hash\n\t\t}\n\t\treverse_proxy :5050\n\t}\n}\n",
                     "sky.example.com {\n\thandle /api/* {\n\t\treverse_proxy :5050\n\t}\n\thandle {\n\t\tbasic_auth {\n"
                     "\t\t\tme hash\n\t\t}\n\t\tfile_server\n\t}\n}\n",
                     "sky.example.com {\n\tbasic_auth /k/* {\n\t\tme hash\n\t}\n\treverse_proxy :5050\n}\n"):
            self.assertTrue(caddy.password_covers_link(hand, 5050), hand)
            with self.assertRaises(ValueError):
                caddy.let_link_past(hand, 5050)
        some = "sky.example.com {\n\tbasic_auth /admin* {\n\t\tme hash\n\t}\n\treverse_proxy :5050\n}\n"
        self.assertFalse(caddy.password_covers_link(some, 5050))
        self.assertEqual(caddy.let_link_past(some, 5050), some)
        self.assertFalse(caddy.guarded("sky.example.com {\n\t# basic_auth {\n\treverse_proxy :5050\n}\n", 5050))
        self.assertIsNone(caddy.guarded("sky.example.com {\n\timport auth\n\treverse_proxy :5050\n}\n", 5050))

    def test_a_password_inside_a_handle_gets_a_handle_for_the_link_beside_it(self):
        """The password in an open handle, the stations given their own (as one owner's Caddyfile has it)."""
        from cloudwall.operate import caddy
        text = ("# CloudWall flight board\nsky.example.com {\n    encode zstd gzip\n\n"
                "    handle /api/stations/* {\n         reverse_proxy 127.0.0.1:5050\n    }\n\n"
                "    handle {\n        basic_auth {\n            one $2a$14$hash\n            two $2a$14$hash\n        }\n"
                "        reverse_proxy 127.0.0.1:5050 {\n            header_up X-Real-IP {remote_host}\n        }\n    }\n}\n")
        self.assertTrue(caddy.password_covers_link(text, 5050))
        new = caddy.let_link_past(text, 5050)
        self.assertEqual(new, text.replace("    handle {\n", "    # the private link: CloudWall checks its key itself, so no password here\n"
                                                         "    handle /k/* {\n        reverse_proxy 127.0.0.1:5050 {\n"
                                                         "            header_up X-Real-IP {remote_host}\n        }\n    }\n\n    handle {\n"))
        self.assertFalse(caddy.password_covers_link(new, 5050))
        self.assertEqual(caddy.let_link_past(new, 5050), new)               # once is enough
        self.assertTrue(caddy.has_password(new, 5050) and caddy.guarded(new, 5050))
        # a handle for the link with a password of its own spares nothing
        locked = new.replace("    handle /k/* {\n", "    handle /k/* {\n        basic_auth {\n            one $2a$14$hash\n        }\n")
        self.assertTrue(caddy.password_covers_link(locked, 5050))


class UpgradeTest(unittest.TestCase):
    """A CloudWall that ran must go on running after an update, whatever its settings say."""

    def test_settings_the_old_version_took_still_start(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            p.write_text('[flightradar24]\nmode = "Always"\n[map]\nstyle = "Dark"\n[kiosk]\nview = "radr"\n')
            with self.assertLogs("cloudwall", "WARNING"):
                cfg = config.load(p)
        self.assertEqual((cfg["flightradar24"]["mode"], cfg["map"]["style"], cfg["kiosk"]["view"]), ("always", "dark", "card"))
        self.assertEqual(len(cfg["_problems"]), 1)                       # the one it couldn't use is said

    def test_a_broken_file_falls_back_to_the_last_that_started(self):
        from cloudwall.app import main as M
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "config.toml")
            p.write_text("[tracking]\nradius_nm = 20\n")
            M.keep_good(str(p))
            p.write_text('[tracking]\nradius_nm = "far"\n')                 # an edit gone wrong
            with self.assertLogs("cloudwall", "ERROR"):
                cfg, fallback = M.load_settings(str(p))
            self.assertTrue(fallback)
            self.assertEqual(cfg["tracking"]["radius_nm"], 20)
            self.assertIn("can't be used", cfg["_problems"][0])
            Path(f"{p}.good").unlink()
            with self.assertRaises(SystemExit):                          # nothing to fall back on: stops, naming it
                M.load_settings(str(p))


class GuideTest(unittest.TestCase):
    """`cloudwall doctor --fix` with the owner: explain, offer, ask, walk through, check again."""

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
        self.assertTrue(any("isn't a US ZIP code" in s for s in io.said))   # a wrong answer is said, and asked again
        cfg = config.load(self.cfg)
        self.assertAlmostEqual(cfg["home"]["lat"], 44.0, delta=0.3)          # Bend, Oregon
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
        self.assertEqual(inst.rollback(self.system()), second)                      # and forward again
