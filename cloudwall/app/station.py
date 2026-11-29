"""`cloudwall station`: a machine with antennas (a Raspberry Pi with an ADS-B stick, VHF sticks, or
both), part of CloudWall. It says how the machine is (sense/station.py: power, temperature, clock,
SD card, the sticks, the decoder, the feeders, the tunnel, the radio's programs), and takes its
settings from the wall, so every receiver is managed from the one control board.

Joining: the board's Stations page makes a code; on the station,
`sudo cloudwall station join https://<the wall> <code>` signs it up and keeps its key in
/etc/cloudwall/station.toml. From then on the service reports to the wall every REPORT_S over
HTTPS (it asks; nothing on the wall reaches in, so it works from behind a home router), and each
answer brings the settings held there for it: its name, what each stick is for (ADS-B, the VHF
radio, or spare), the radio's channels and how to listen. What it can do with them, it does, and
says so in its next report: for the radio, it writes RTLSDR-Airband's config for the sticks given to
it (radio/airband.py) and, while the radio is set to listen, runs rtl_airband from it and sends each
call it hears to the wall (radio/receive.py).

It also answers GET /station.json on 127.0.0.1:8095, for `--check` and for a wall that reaches it
through the feed tunnel instead (pi-tunnel.sh --station). It never changes the system; it says
nothing secret. Installed by `sudo cloudwall install --role station` as cloudwall-station.service.

  cloudwall station --check                    how this receiver is, at a terminal (exit 2: failed)
  cloudwall station --json                     what it reports
  sudo cloudwall station join <wall> <code>    join a wall (--name to name it)
  sudo cloudwall station leave                 stop reporting to it
"""
import argparse
import base64
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .. import __version__
from ..core import health
from ..core.http import post_json
from ..sense import station as sensed
from .station_feeds import StationFeeds, decoder_reader
from .watch import sd_notify

log = logging.getLogger("cloudwall.station")
CACHE_S = 15            # the facts are gathered at most this often, however often they're asked for
REPORT_S = 20           # a joined station reports this often: soon after the scanner is switched, it hears it
SEND_S = 2              # and sends the radio's calls this soon after they're heard
CONF = Path(os.environ.get("CLOUDWALL_STATION", "/etc/cloudwall/station.toml"))
STATE = Path(os.environ.get("CLOUDWALL_DATA", "/var/lib/cloudwall")) / "station"
RUN = Path(os.environ.get("RUNTIME_DIRECTORY", "/run/cloudwall-station"))    # systemd's RAM disk for the service


# -- joining a wall -----------------------------------------------------------------------------------

def read_conf(path=None):
    """{"wall", "id", "key", "name"} from station.toml, or None when this station hasn't joined."""
    import tomllib
    path = Path(path or CONF)
    try:
        got = tomllib.loads(path.read_text()).get("station") or {}
    except (OSError, ValueError):
        return None
    return got if got.get("wall") and got.get("id") and got.get("key") else None


def write_conf(conf, path=None):
    path = Path(path or CONF)
    text = ("# Written by `cloudwall station join`: this station's place on its wall. The key is its\n"
            "# password there: keep this file private (`sudo cloudwall station leave` takes it away).\n[station]\n"
            + "".join(f'{k} = "{str(conf[k]).replace(chr(34), "")}"\n' for k in ("wall", "id", "key", "name") if conf.get(k)))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    if os.geteuid() == 0:                   # the service reads it as the cloudwall group
        try:
            import grp
            os.chown(tmp, 0, grp.getgrnam("cloudwall").gr_gid)
        except KeyError:
            pass
    os.replace(tmp, path)


def at_home(url):
    """Is this address on the home network (where plain http:// is no risk)?"""
    import ipaddress
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost" or host.endswith((".local", ".lan", ".home", ".internal")) or "." not in host:
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def join(wall, code, name=None, post=post_json, conf_path=None):
    """Join `wall` (its address, with its private link's /k/<key> if it has one) with a code from its
    control board. Returns the station's name there."""
    wall = wall.rstrip("/")
    if not wall.startswith(("http://", "https://")):
        raise SystemExit("cloudwall station join: give the wall's address as the control board shows it (https://…)")
    if wall.startswith("http://") and not at_home(wall):
        print("Careful: this address is plain http://, so the station's key and reports cross the internet unencrypted. "
              "Use the wall's https:// address if it has one.", file=sys.stderr)
    try:
        got = json.loads(post(f"{wall}/api/stations/join", {"code": code.strip(), "name": name or socket.gethostname(),
                                                             "host": socket.gethostname()}, timeout=20))
    except Exception as e:
        msg = getattr(e, "read", lambda: b"")()
        try:
            msg = json.loads(msg).get("error") or e
        except ValueError:
            msg = e
        raise SystemExit(f"cloudwall station join: the wall didn't take it: {msg}") from None
    write_conf({"wall": wall, "id": got["id"], "key": got["key"], "name": got.get("name")}, conf_path)
    return got.get("name")


# -- reporting, and taking the settings -----------------------------------------------------------------

def apply(desired, facts, state=None, radio=None):
    """What this station does with its settings from the wall, said back in its next report. Only
    what's safe and in its own folder: the radio's config, written for the sticks given to it, and
    rtl_airband run from it (by `radio`, a radio.receive.Radio) while the radio is set to listen."""
    state = Path(state or STATE)
    jobs = desired.get("jobs") or {}
    # each stick as the wall names it: by its serial number, or by its USB id when it has none
    sticks = [s.get("serial") or s.get("id") for s in (facts or {}).get("sdr") or []]
    applied = {"name": desired.get("name"), "jobs": {k: v for k, v in jobs.items() if k in sticks}}
    runner, radio = radio, desired.get("radio") or {}
    vhf = [(i, key) for i, key in enumerate(sticks) if key and jobs.get(key) == "vhf"]
    if not vhf and "vhf" in jobs.values():
        applied["radio"] = {"state": "the stick given to the radio isn't plugged in"}
    elif not vhf:
        applied["radio"] = {"state": "none of this station's sticks is given to the radio"}
    elif not radio.get("channels"):
        applied["radio"] = {"state": "the radio has no channels set"}
    else:
        from ..radio import airband, channels as ch, plan as rp
        chans = [ch.Channel(int(hz), str(name), str(kind)) for hz, name, kind in radio["channels"]]
        # a stick with a serial number is named by it; one without, by where USB finds it
        serials = {s.get("serial") for s in facts.get("sdr") or [] if s.get("serial")}
        receivers = [rp.Receiver("rtlsdr", i, serial=key if key in serials else "") for i, key in vhf]
        scanner = None
        if radio.get("mode") == "scan":
            scanner, receivers = receivers[-1], receivers[:-1]
        p = rp.make_plan(chans, receivers, scanner)
        if not p.slices and not (p.scan and p.scanner):
            applied["radio"] = {"state": "none of these channels can be heard by the sticks given to the radio"}
            if runner is not None:
                runner.set(None)
            return applied
        gain = radio.get("gain")
        squelch = float(radio.get("squelch") or 0)
        stats = str(RUN / "rtl_airband.stats") if RUN.is_dir() else None       # a RAM disk: written every few seconds
        text = airband.config(p, gain=float(gain) if gain else None, correction=int(radio.get("ppm") or 0),
                              spool=str(state / "radio" / "spool"), pidfile=str(state / "rtl_airband.pid"),
                              squelch_snr=squelch if squelch > 0 else None, stats=stats)
        path = state / "rtl_airband.conf"
        try:
            state.mkdir(parents=True, exist_ok=True)
            if not path.exists() or path.read_text() != text:
                path.write_text(text)
            applied["radio"] = {"state": "ready, and off", "config": str(path), "heard": len(p.heard), "scanned": len(p.scan)}
            if radio.get("enabled") and runner is not None:
                runner.set(path, airband.ports(p), chans, voice_filter=radio.get("voice_filter", True) is not False, stats=stats)
                applied["radio"].update(runner.state())
            elif runner is not None:
                runner.set(None)
            return applied
        except OSError as e:
            applied["radio"] = {"state": f"couldn't write its config: {e}"}
    if runner is not None:
        runner.set(None)
    return applied


class Reporter:
    """Reports to the wall every REPORT_S, and takes the settings each answer brings."""

    def __init__(self, conf, station, post=post_json, state=None, radio=None, feeds=None):
        self.conf, self.station, self.post, self.state = conf, station, post, Path(state or STATE)
        self.radio = radio
        self.applied, self.last_error = None, None
        self.stopped = threading.Event()
        self.nudged = threading.Event()     # report now, not in REPORT_S (a feed check just ended)
        self.feeds = feeds or StationFeeds(conf, post, decoder=decoder_reader(station))
        self.feeds.on_check = self.nudged.set
        self.send_error = None
        self.saved = None           # desired.json as last written
        self.beat = time.monotonic()    # the reporting loop's last turn: the watchdog's sign of life

    def resume(self):
        """Started with the wall out of reach (a power cut that took the internet too): the radio goes on
        from the settings it last had, its calls kept in the outbox until they can be sent."""
        try:
            desired = json.loads((self.state / "desired.json").read_text())
        except (OSError, ValueError):
            return False
        self.applied = apply(desired, self.station.facts(), self.state, self.radio)
        log.info("the wall isn't answering: going on with the settings it last gave")
        return True

    def report_once(self):
        facts = self.station.facts()
        applied = dict(self.applied or {}, feeds=self.feeds.said())      # "feeds": the wall knows it can ask for them
        got = json.loads(self.post(f"{self.conf['wall']}/api/stations/{self.conf['id']}/report",
                                   {"facts": facts, "applied": applied, "sent": time.time()}, timeout=20,
                                   headers={"Authorization": f"Bearer {self.conf['key']}"}, limit=1 << 20))
        desired = got.get("desired") or {}
        text = json.dumps(desired, indent=1)
        path = self.state / "desired.json"
        try:
            if self.saved is None and path.exists():
                self.saved = path.read_text()
            if text != self.saved:              # an SD card: written when it changes, not every report
                self.state.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                self.saved = text
        except OSError:
            pass
        self.applied = apply(desired, facts, self.state, self.radio)
        self.feeds.take(desired.get("feeds"))
        if self.last_error:
            log.info("reporting to %s again", self.conf["wall"])
        self.last_error = None
        return desired

    def run(self):
        while True:
            self.beat = time.monotonic()
            try:
                self.report_once()
            except Exception as e:              # the wall away, or this station taken off it: said once, tried again
                said = str(getattr(e, "code", "") or e)
                if said != self.last_error:
                    log.warning("couldn't report to %s: %s", self.conf["wall"], e)
                self.last_error = said
                if self.applied is None:
                    try:
                        self.resume()
                    except Exception:
                        log.exception("going on with the last settings failed")
            if self.stopped.is_set():
                return
            self.nudged.wait(REPORT_S)
            self.nudged.clear()
            if self.stopped.is_set():
                return

    def send_calls(self):
        """Send the radio's calls waiting in its outbox to the wall, oldest first. How many went."""
        if self.radio is None:
            return 0
        sent = 0
        for item in self.radio.outbox.pending():
            meta, audio, _ = item
            body = {**meta, "audio": base64.b64encode(audio.read_bytes()).decode()}
            try:
                self.post(f"{self.conf['wall']}/api/stations/{self.conf['id']}/calls", body, timeout=30,
                          headers={"Authorization": f"Bearer {self.conf['key']}"})
            except Exception as e:
                code = getattr(e, "code", None)
                if code in (400, 413):          # one the wall will never take: not kept to block the rest
                    log.warning("the wall refused a call (%s): dropped", e)
                    self.radio.outbox.done(item)
                    continue
                said = str(code or e)
                if said != self.send_error:
                    log.warning("couldn't send calls to %s: %s", self.conf["wall"], e)
                self.send_error = said
                return sent
            self.radio.outbox.done(item)
            self.send_error = None
            sent += 1
        return sent

    def run_sending(self):
        while not self.stopped.wait(SEND_S):
            try:
                self.send_calls()
            except Exception:
                log.exception("sending the radio's calls failed")

    def alive(self):
        """Is the reporting loop still turning? (A report can take its 20 s timeout, then the wait.)"""
        return time.monotonic() - self.beat < 3 * REPORT_S + 60

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="report").start()
        if self.radio is not None:
            threading.Thread(target=self.run_sending, daemon=True, name="send-calls").start()


class Station:
    def __init__(self, gather=sensed.facts):
        self.gather = gather
        self.lock = threading.Lock()
        self.cached = (0, None)

    def facts(self):
        with self.lock:
            at, f = self.cached
            if f is None or time.time() - at > CACHE_S:
                f = self.gather()
                self.cached = (time.time(), f)
            return f


def make_server(host, port, station):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"CloudWallStation/{__version__}"

        def log_message(self, fmt, *args):
            log.debug("%s " + fmt, self.client_address[0], *args)

        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/station.json":
                try:
                    return self._send(200, station.facts())
                except Exception as e:                 # a fact that failed in itself: said, not a crash
                    log.exception("gathering the receiver's state failed")
                    return self._send(500, {"error": str(e)})
            if path == "/healthz":
                return self._send(200, {"ok": True, "cloudwall": __version__})
            return self._send(404, {"error": "not found: /station.json"})

        def do_POST(self):
            self._send(405, {"error": "the station only reads"})

        do_PUT = do_DELETE = do_POST
    return ThreadingHTTPServer((host, port), Handler)


def main(argv):
    ap = argparse.ArgumentParser(prog="cloudwall station",
                                 description="This machine with antennas: how it is (power, temperature, clock, SD card, "
                                             "sticks, decoder, feeders, tunnel), and its place on a wall's control board.")
    ap.add_argument("action", nargs="?", choices=("join", "leave"), help="join a wall, or leave the one joined")
    ap.add_argument("wall", nargs="?", help="(join) the wall's address, as the control board shows it")
    ap.add_argument("code", nargs="?", help="(join) the code the control board's Stations page made")
    ap.add_argument("--name", help="(join) what the board calls this station (default: its hostname)")
    ap.add_argument("--check", action="store_true", help="say how this receiver stands, and exit")
    ap.add_argument("--json", action="store_true", help="print what the station reports, and exit")
    ap.add_argument("--host", default="127.0.0.1", help="where to answer (default: this machine only)")
    ap.add_argument("--port", type=int, default=sensed.PORT, help=f"(default {sensed.PORT})")
    args = ap.parse_args(argv)
    if args.action in ("join", "leave") and os.geteuid() != 0:
        raise SystemExit(f"cloudwall station {args.action} changes this machine's settings: run it with sudo")
    if args.action == "join":
        if not (args.wall and args.code):
            raise SystemExit("cloudwall station join <the wall's address> <the code from its Stations page>")
        name = join(args.wall, args.code, args.name)
        print(f"Joined, as {name}. It reports to {args.wall.rstrip('/')} every 20 seconds; its settings are on the "
              "control board's Stations page.")
        subprocess.run(["systemctl", "try-restart", "cloudwall-station"], check=False, capture_output=True)
        return
    if args.action == "leave":
        conf = read_conf()
        if CONF.exists():
            CONF.unlink()
        subprocess.run(["systemctl", "try-restart", "cloudwall-station"], check=False, capture_output=True)
        print(f"Left {conf['wall']}: it no longer reports there (take it off the wall's Stations page too)." if conf
              else "This station hadn't joined a wall.")
        return
    if args.json:
        print(json.dumps(sensed.facts(), indent=1))
        return
    if args.check:
        f = sensed.facts()
        found = sensed.findings(f) if sensed.is_receiver(f) else []
        conf = read_conf()
        print(f"Joined to {conf['wall']} as {conf.get('name') or conf['id']}.\n" if conf else
              "Not joined to a wall (`sudo cloudwall station join <wall> <code>`).\n")
        if not found:
            print("Nothing to say: this doesn't look like a receiver (no stick, decoder or feeders found).")
            return
        print(health.render(found))
        worst = health.worst(found)
        print({"ok": "\nThe receiver is well.", "warn": "\nWorking, with something worth a look above.",
               "fail": "\nSomething above needs fixing."}.get(worst, ""))
        sys.exit(2 if worst == health.FAIL else 0)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    st = Station()
    srv = make_server(args.host, args.port, st)
    log.info("CloudWall station %s answering on http://%s:%d/station.json", __version__, args.host, args.port)
    conf = read_conf()
    reporter = None
    if conf:
        log.info("reporting to %s as %s", conf["wall"], conf.get("name") or conf["id"])
        from ..radio.receive import Radio
        reporter = Reporter(conf, st, radio=Radio(STATE))
        reporter.start()
    else:
        log.info("not joined to a wall: `sudo cloudwall station join <wall> <code>` (the wall's Stations page makes the code)")
    sd_notify("READY=1")

    def watchdog():         # systemd restarts the station if these stop (WatchdogSec in its unit)
        while True:
            if reporter is None or reporter.alive():
                sd_notify("WATCHDOG=1")
            time.sleep(30)
    threading.Thread(target=watchdog, daemon=True, name="watchdog").start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
