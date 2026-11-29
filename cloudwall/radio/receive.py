"""The radio running on a station: rtl_airband kept going from the config the station writes, its calls
cut out and kept in an outbox until the wall has them.

  * multichannel: each channel's audio comes as UDP (listen.py), cut into calls (segment.py), kept
    as WAV;
  * scan: rtl_airband writes each call as an MP3 named with its frequency into the spool; each one
    finished (no longer .tmp) is moved into the outbox as it is.

The outbox is a folder (a call is <n>.json and <n>.wav or .mp3), so calls heard while the wall is
away are sent when it is back, and it is kept under OUTBOX_BYTES: the oldest go first.
"""
import collections
import json
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from . import airband
from .channels import format_mhz
from .listen import listen
from .plan import CONTINUOUS
from .segment import voice_band

log = logging.getLogger("cloudwall.radio")
PROGRAM = "rtl_airband"
OUTBOX_BYTES = 200 * 1024 ** 2
BACKOFF_S = (5, 15, 60, 300)     # waits before starting it again after it stops by itself
HEALTHY_S = 600                  # running this long, its earlier stops are forgotten (one glitch a week isn't "keeps stopping")


class Outbox:
    def __init__(self, folder, max_bytes=OUTBOX_BYTES):
        self.folder, self.max_bytes = Path(folder), max_bytes
        self.lock = threading.Lock()

    def put(self, meta, audio, kind="wav"):
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            name = f"{time.time_ns()}"
            (self.folder / f"{name}.{kind}").write_bytes(audio)
            (self.folder / f"{name}.json.tmp").write_text(json.dumps({**meta, "type": kind}))
            os.replace(self.folder / f"{name}.json.tmp", self.folder / f"{name}.json")
            self._trim()

    def take(self, path, meta, kind="mp3"):
        """A finished file moved in as it is."""
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            name = f"{time.time_ns()}"
            shutil.move(str(path), self.folder / f"{name}.{kind}")
            (self.folder / f"{name}.json").write_text(json.dumps({**meta, "type": kind}))
            self._trim()

    def pending(self):
        """[(meta, audio path, json path)], oldest first."""
        try:
            names = sorted(p for p in self.folder.glob("*.json"))
        except OSError:
            return []
        out = []
        for j in names:
            try:
                meta = json.loads(j.read_text())
            except (OSError, ValueError):
                j.unlink(missing_ok=True)
                continue
            audio = j.with_suffix("." + meta.get("type", "wav"))
            if audio.exists():
                out.append((meta, audio, j))
            else:
                j.unlink(missing_ok=True)
        return out

    def done(self, item):
        _, audio, j = item
        j.unlink(missing_ok=True)
        audio.unlink(missing_ok=True)

    def size(self):
        try:
            return sum(p.stat().st_size for p in self.folder.iterdir())
        except OSError:
            return 0

    def _trim(self):
        files = sorted(self.folder.iterdir())
        total = sum(p.stat().st_size for p in files)
        for p in files:
            if total <= self.max_bytes:
                break
            if p.suffix != ".json":
                total -= p.stat().st_size
                p.unlink(missing_ok=True)
                p.with_suffix(".json").unlink(missing_ok=True)


class Radio:
    """rtl_airband, its listener and the scan spool, kept as the station's settings say. `set()` is
    called with each report's settings; `state()` is what the station says back about it."""

    def __init__(self, state_dir, program=PROGRAM, which=shutil.which, popen=subprocess.Popen, clock=time.time):
        self.dir = Path(state_dir)
        self.outbox = Outbox(self.dir / "radio" / "outbox")
        self.spool = self.dir / "radio" / "spool"
        self.program, self.which, self.popen, self.clock = program, which, popen, clock
        self.lock = threading.Lock()
        self.want = None                 # (config path, its text, {port: channel}) while it should run
        self.labels = {}                 # freq -> Channel, for naming the scan's calls
        self.voice_filter = True
        self.proc = None
        self.started = None
        self.stats = None                # rtl_airband's stats file (set)
        self.stops = 0                   # times it stopped by itself since it was last set going
        self.next_try = 0
        self.lines = collections.deque(maxlen=20)
        self.calls = 0
        self.last_call = None
        self.listening = None            # (ports, stop event, thread)
        self.stopped = threading.Event()
        self.thread = None

    # -- the settings ---------------------------------------------------------------------------------
    def set(self, conf=None, ports=None, channels=(), voice_filter=True, stats=None):
        """Run from `conf` (its path) with these UDP `ports` ({port: Channel}); None to stop. `channels`:
        all of them, for naming the scan's calls. `voice_filter`: each call cut to the voice band.
        `stats`: the file its config has it write each channel's levels to."""
        self.voice_filter = voice_filter
        self.stats = Path(stats) if stats else None
        with self.lock:
            self.labels = {c.freq: c for c in channels}
            if conf is None:
                self.want = None
            else:
                text = Path(conf).read_text()
                if self.want is None or self.want[1] != text:
                    self.stops, self.next_try = 0, 0
                self.want = (Path(conf), text, dict(ports or {}))
        if self.thread is None and conf is not None:
            self.thread = threading.Thread(target=self.run, daemon=True, name="radio")
            self.thread.start()
        if conf is None:
            self.tick()

    def run(self):
        while not self.stopped.wait(1):
            try:
                self.tick()
            except Exception:
                log.exception("the radio's keeper failed; trying again")

    def close(self):
        self.stopped.set()
        self.set(None)

    # -- keeping it going -----------------------------------------------------------------------------
    def tick(self):
        with self.lock:
            want = self.want
            proc = self.proc
            if proc is not None and proc.poll() is not None:
                code = proc.returncode
                self.proc = None
                if self.clock() - (self.started or 0) >= HEALTHY_S:
                    self.stops = 0
                self.stops += 1
                self.next_try = self.clock() + BACKOFF_S[min(self.stops, len(BACKOFF_S)) - 1]
                log.warning("rtl_airband stopped (exit %s); starting it again in %d s", code, self.next_try - self.clock())
                proc = None
            if proc is not None and self.stops and self.clock() - (self.started or 0) >= HEALTHY_S:
                self.stops = 0
            if proc is not None and (want is None or getattr(proc, "conf_text", None) != want[1]):
                self._stop()
                proc = None
            if proc is None and want is not None and self.clock() >= self.next_try and self.which(self.program):
                self._start(want)
        self._listen(want[2] if want else {})
        self._collect()

    def _start(self, want):
        conf, text, _ = want
        self.spool.mkdir(parents=True, exist_ok=True)
        log.info("starting rtl_airband with %s", conf)
        try:
            proc = self.popen([self.which(self.program), "-F", "-e", "-c", str(conf)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                              start_new_session=True)
        except OSError as e:
            self.lines.append(f"couldn't start it: {e}")
            self.stops += 1
            self.next_try = self.clock() + BACKOFF_S[min(self.stops, len(BACKOFF_S)) - 1]
            return
        proc.conf_text = text
        self.proc, self.started = proc, self.clock()
        if proc.stdout is not None:
            threading.Thread(target=self._read_log, args=(proc,), daemon=True, name="rtl_airband-log").start()

    def _read_log(self, proc):
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                self.lines.append(line)
                log.info("rtl_airband: %s", line)

    def _stop(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        log.info("stopping rtl_airband")
        try:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        except OSError:
            pass

    def _listen(self, ports):
        if self.listening and self.listening[0] == ports:
            return
        if self.listening:
            self.listening[1].set()
            self.listening[2].join(timeout=5)
            self.listening = None
        if ports:
            stop = threading.Event()
            t = threading.Thread(target=self._hear, args=(ports, stop), daemon=True, name="radio-listen")
            t.start()
            self.listening = (ports, stop, t)

    def _hear(self, ports, stop):
        try:
            listen(ports, self.on_call, stop)
        except OSError as e:
            self.lines.append(f"couldn't hear its audio on UDP {min(ports)}-{max(ports)}: {e}")
            log.warning("the radio's listener couldn't start: %s", e)

    def on_call(self, tx):
        c = tx.channel
        # ATIS and the weather never stop: with other channels to hear they would bury them (and send
        # 1.5 GB a day), so they are kept only when they are all that is listened to
        if c.kind in CONTINUOUS and any(k.kind not in CONTINUOUS for k in self.labels.values()):
            return
        if self.voice_filter:
            tx.samples = voice_band(tx.samples, tx.rate)
        self.outbox.put({"freq": c.freq, "channel": c.name, "kind": c.kind, "start": tx.start,
                         "end": tx.start + tx.duration, "level": round(tx.level_db, 1)}, tx.wav())
        self.calls += 1
        self.last_call = tx.start

    def _collect(self):
        """Move the scan's finished calls from the spool into the outbox."""
        try:
            names = [p for p in self.spool.iterdir() if p.suffix == ".mp3"]
        except OSError:
            return
        labels = self.labels
        for p in names:
            got = airband.scan_file(p.name)
            if not got:
                continue
            start, freq = got
            c = labels.get(freq)
            try:
                end = p.stat().st_mtime
                self.outbox.take(p, {"freq": freq, "channel": c.name if c else f"{format_mhz(freq)} MHz",
                                     "kind": c.kind if c else "other", "start": start, "end": max(start, end), "level": None})
            except OSError:
                continue
            self.calls += 1
            self.last_call = start

    # -- what it says ---------------------------------------------------------------------------------
    def state(self):
        with self.lock:
            running = self.proc is not None and self.proc.poll() is None
            installed = bool(self.which(self.program))
            if self.want is None:
                said = "off"
            elif not installed:
                said = "rtl_airband isn't installed"
            elif running:
                said = "listening"
            else:
                said = "rtl_airband keeps stopping" if self.stops else "starting"
            out = {"state": said, "installed": installed, "running": running,
                   "since": self.started if running else None, "stops": self.stops,
                   "calls": self.calls, "last_call": self.last_call,
                   "waiting": len(self.outbox.pending()), "log": list(self.lines)[-8:]}
        stats = self.stats
        if running and stats is not None:
            try:
                out["levels_age"] = round(time.time() - stats.stat().st_mtime)
                out["levels"] = airband.read_stats(stats.read_text())
            except OSError:
                pass                # not written yet, or no RAM disk for it on an older install
        return out
