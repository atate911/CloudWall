import logging
import os
import shutil
import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from .. import __version__
from ..core import config, health, paths
from ..core.health import OK
from ..core import http
from ..gather import tiles, weather

log = logging.getLogger("cloudwall.health")
WATCH_S = 30
DOWN_AFTER_S = 120          # a blip isn't a problem
NO_POSITIONS_S = 120
WEATHER_GRACE_S = 900
DEAF_CHECKS = 10            # checks in a row of a receiver hearing almost nothing
FROZEN_ANSWERS = 3          # identical answers in a row, with aircraft moving
SKEW_S = 15
LAG_S = 8
WEATHER_STALE_S = 3 * 3600
SUSPECT_AFTER_S = 3 * 3600  # traffic before "none came near" means anything
SUSPECT_NM = 8
STATION_S = 120             # its findings stand between
STATION_SILENT_S = 300
BACKUP_RETRY_S = 3600
FORGET_EVERY_S = 6 * 3600
ALERT_HOLD_S = 120          # one that flickers isn't sent


def sd_notify(message):
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(message.encode())
        return True
    except OSError:
        return False


class Watch:
    def __init__(self, cfg, places, provider=None, demo=False, code_changed=None, incidents=None,
                 data_dir=None, cache_dir=None, clock=time.time, stations=None):
        self.cfg, self.places, self.provider, self.demo = cfg, places, provider, demo
        self.stations = stations
        self.code_changed = code_changed
        self.data_dir = Path(data_dir) if data_dir else None
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.clock = clock
        self.monitor = health.Monitor(incidents, clock)
        self.started = clock()
        path = cfg.get("_path")
        self.config_path = Path(path) if path else None
        self.config_stamp = self._stamp()
        self.deaf = {}              # place id -> checks running
        self.watched_since = {}     # place id -> when a screen (or "log") began keeping it fetching
        self.shown_since = {}       # place id -> when a screen began showing it (weather is fetched only then)
        self.storage_failures = {}  # place id -> checks running
        self._saved = config.Saved(cfg)
        self.alerted = set()        # keys whose start was sent
        self.stopped = threading.Event()
        self.station_at, self.station_found, self.station_seen = 0, [], False
        self.backup_tried, self.backup_error, self.backing_up = 0, None, False
        self.calls = None           # memory/calls.py's; set by main
        self.forgot_at = time.time() - FORGET_EVERY_S + 600       # the first deletion ten minutes in

    def saved(self, section):
        """Re-read when the file changes, for the settings used as saved."""
        return self._saved.section(section)

    @property
    def notify_url(self):
        return self.saved("health").get("notify_url") or ""

    def _stamp(self):
        try:
            st = self.config_path.stat()
            return (st.st_mtime, st.st_size)
        except (AttributeError, OSError):
            return None

    def checks(self):
        out = []
        for part, fn in (("settings", self.settings), ("storage", self.storage), ("service", self.service),
                         ("routes", self.routes), ("clock", self.timezone), ("receiver", self.station),
                         ("backup", self.backups), ("storage", self.forget_old)):
            out += health.run(None, [(part, lambda _ctx, fn=fn: fn())])
        for place in list(self.places):
            out += health.run(None, [("feeds", lambda _ctx, p=place: self.feeds(p))])
        return out

    def settings(self):
        for problem in self.cfg.get("_problems", []):
            code = "settings.broken" if "can't be used" in problem else "settings.ignored"
            yield health.trouble(code, problem)
        home = self.cfg["home"]
        if (home.get("lat"), home.get("lon")) == (config.DEFAULTS["home"]["lat"], config.DEFAULTS["home"]["lon"]) and not self.demo:
            yield health.trouble("settings.placeholder")
        stamp = self._stamp()
        if stamp and stamp != self.config_stamp:
            try:
                saved = config.load(self.config_path)
                # a change only to what is read as saved needs no restart
                if all(config.without_live(saved, s) == config.without_live(self.cfg, s) for s in config.DEFAULTS if s not in config.LIVE):
                    self.config_stamp = stamp
                else:
                    yield health.trouble("settings.changed", f"{self.config_path} changed since CloudWall started")
            except Exception as e:
                yield health.trouble("settings.changed-broken", f"{self.config_path} was changed and can't be used: {e}")
        if self.demo:
            yield health.trouble("display.demo", "CloudWall was started with --demo: every aircraft is simulated")

    def station(self):
        """Joined stations report every 20 s. Without any, one the tunnel carries is asked every STATION_S:
        one that answered before and stops is a problem, one never set up isn't."""
        from ..sense import station
        joined = self.stations.all() if self.stations else []
        if joined:
            out = []
            for st in joined:
                last = st.get("seen") or st.get("joined") or 0
                if self.clock() - last > STATION_SILENT_S:
                    found = [health.trouble("receiver.station-down", f"{st['name']} hasn't reported "
                                            + (f"for {(self.clock() - st['seen']) / 60:.0f} min" if st.get("seen") else "since it joined"))]
                elif st.get("facts"):                   # joined: a station, whatever it has
                    found = [f for f in station.findings(st["facts"], now=self.clock(), jobs=st["desired"].get("jobs"),
                                                         radio=(st.get("applied") or {}).get("radio"),
                                                         wall_code=paths.code_id(), skew=st.get("skew")) if f.state != OK]
                    if len(joined) > 1:
                        for f in found:
                            f.summary = f"{st['name']}: {f.summary}"
                else:
                    found = []
                for f in found:
                    f.where = st.get("id")
                out += found
            return out
        _, _, url = station.urls(self.cfg)
        if not url or self.demo:
            return []
        if self.clock() - self.station_at >= STATION_S:
            self.station_at = self.clock()
            try:
                from ..core.http import get_json
                facts = get_json(f"{url}/station.json", timeout=6)
                self.station_seen = True
                self.station_found = [f for f in station.findings(facts, now=self.clock()) if f.state != OK]
            except Exception as e:
                self.station_found = [health.trouble("receiver.station-down", f"the receiver's station at {url} isn't answering: {e}")] \
                    if self.station_seen else []
        return self.station_found

    def storage(self):
        if self.data_dir and self.data_dir.exists():
            free = shutil.disk_usage(self.data_dir).free
            if free < 200e6:
                yield health.trouble("storage.full", f"{free / 1e6:.0f} MB free where the logbooks are")
            elif free < 1e9:
                yield health.trouble("storage.low", f"{free / 1e9:.2f} GB free where the logbooks are")
        for place in list(self.places):
            if getattr(place, "moved", None):
                yield health.trouble("place.moved", f"{place.name}: the history logged for another home was set aside as "
                                                    f"{place.moved}, and its logbook {place.store.path} started again")
            if getattr(place, "unmoved", None):
                yield health.trouble("place.not-set-aside", place.unmoved)
            err = place.tracker.storage_error
            n = self.storage_failures[place.id] = self.storage_failures.get(place.id, 0) + 1 if err else 0
            if err:
                yield health.trouble("storage.failing", f"{place.name}: {err}" + (f" ({n} checks running)" if n > 1 else ""))

    def backups(self):
        """Made in a thread: it can take a minute."""
        if self.demo or not self.data_dir:
            return
        from ..operate import backup
        days = self.saved("storage").get("backup_days", 1)
        folder = backup.default_folder(self.cfg)
        newest = max((p.stat().st_mtime for p in folder.glob("cloudwall-*.tar.gz")), default=None) if folder.is_dir() else None
        age = time.time() - newest if newest else None
        if days and (age is None or age > days * 86400 - 600) and not self.backing_up and time.time() - self.backup_tried > BACKUP_RETRY_S:
            self.backup_tried, self.backing_up = time.time(), True

            def make():
                try:
                    backup.backup(self.cfg.get("_path"), say=lambda *a: None, cfg=self.cfg)
                    self.backup_error = None
                except Exception as e:
                    self.backup_error = str(e)
                    log.warning("the daily backup failed: %s", e)
                finally:
                    self.backing_up = False
            threading.Thread(target=make, daemon=True, name="backup").start()
        if self.backup_error:
            yield health.trouble("backup.none", f"the daily backup failed: {self.backup_error}")
        elif age is None and not (days and self.backing_up):
            yield health.trouble("backup.none", "no backup has been made")
        elif age is not None and age > max(days + 2, 30 if not days else 0) * 86400:
            yield health.trouble("backup.none", f"the newest backup is {age / 86400:.0f} days old")

    def forget_old(self):
        now = time.time()
        if self.demo or now - self.forgot_at < FORGET_EVERY_S:
            return
        self.forgot_at = now
        days = self.saved("storage").get("keep_days", 365)
        if days:
            for place in [p for p in list(self.places) if getattr(p, "store", None) is not None]:
                gone = place.store.forget_before(now - days * 86400)
                if gone:
                    log.info("%s: %d flyovers older than %d days deleted from the logbook", place.name, gone, days)
        if self.calls is not None:
            keep = int(self.saved("radio").get("keep_days") or 7)
            gone = self.calls.prune(keep)
            if gone:
                log.info("%d radio calls older than %d days deleted", gone, keep)
        yield from ()

    def service(self):
        if self.code_changed and self.code_changed():
            yield health.trouble("service.restart-needed")
        now = self.clock()
        for place in list(self.places):
            recent = [t for t in getattr(place, "restarts", []) if now - t < 3600]
            if len(recent) >= 3:
                yield health.trouble("service.crashing", f"{place.name}: a thread was restarted {len(recent)} times in the last hour")

    def routes(self):
        p = self.provider
        if not p or not getattr(p, "enabled", False):
            return
        if getattr(p, "sandbox", False):
            yield health.trouble("routes.sandbox")
        st = p.status()
        if st.get("problem"):
            yield health.trouble("routes.key-rejected", f"{p.label}: {st['problem']}")
        if st.get("period_budget") and st.get("period_used", 0) >= 0.95 * st["period_budget"]:
            yield health.trouble("routes.budget-low", f"{p.label}: {st['period_used']} of this period's "
                                 f"{st['period_budget']} {p.unit} used; the plan renews {st.get('resets')}")

    def timezone(self):
        home = self.cfg["home"]
        if self.demo or "lon" not in home:
            return
        here = time.localtime().tm_gmtoff / 3600
        expected = home["lon"] / 15                    # solar time: real zones are within ~2 h
        if abs(here - expected) > 2.5:
            yield health.trouble("clock.timezone", f"this machine's clock is UTC{here:+.0f}, the house is near UTC{expected:+.0f}")

    def feeds(self, place):
        now = self.clock()
        shown = not place.activity.idle()
        watched = shown or place.when_idle == "log"
        for since, on in ((self.watched_since, watched), (self.shown_since, shown)):
            if on:
                since.setdefault(place.id, now)
            else:
                since.pop(place.id, None)
        st = place.tracker.status
        # just after an idle pause the last positions are hours old: no fault
        fetching = now - max(self.watched_since.get(place.id, now), self.started)
        showing = now - max(self.shown_since.get(place.id, now), self.started)
        since = max(st.get("updated") or 0, self.watched_since.get(place.id, now), self.started)
        if watched and not self.demo and fetching > NO_POSITIONS_S and now - since > NO_POSITIONS_S:
            yield health.trouble("feeds.no-positions", f"{place.name}: no positions for {now - since:.0f} s"
                                 + (f" ({st['error']})" if st.get("error") else ""))
        # asked every 5 min while a screen is open
        w = place.weather
        if shown and not self.demo and showing > WEATHER_GRACE_S and (not w or weather.is_stale(w.get("time"), now)):
            yield health.trouble("weather.old", f"{place.name}: " + (
                f"the last report from {w.get('station') or 'the airport'} is {(now - w['time']) / 3600:.0f} h old" if w and w.get("time")
                else f"no weather report for {place.cfg['airport'].get('icao') or 'the airport'} has come"), part="feeds")
        parts = getattr(place.source, "parts", {}) or {}
        merged = "the public feed" in parts
        for label, feed in parts.items():
            v = feed.vitals
            mine = label == "your receiver"
            if v.down_since and now - v.down_since > DOWN_AFTER_S:
                code = "feeds.receiver-down" if mine and merged else "feeds.public-down"
                yield health.trouble(code, f"{place.name}: {label} hasn't answered for {(now - v.down_since) / 60:.0f} min ({v.error})",
                                     part="receiver" if mine and merged else "feeds")
                continue
            if v.ok_at is None or now - v.ok_at > DOWN_AFTER_S:
                continue
            if v.same >= FROZEN_ANSWERS:
                yield health.trouble("feeds.frozen", f"{place.name}: {label} ({v.host}) gave the same {v.count} aircraft "
                                     f"{v.same + 1} times running, {v.moving} of them moving")
            if v.skew_s is not None and abs(v.skew_s) > SKEW_S:
                yield health.trouble("clock.skew", f"{place.name}: {label}'s clock is {v.skew_s:+.0f} s from this machine's")
            if mine and merged and v.lag_s is not None and v.lag_s > LAG_S:
                yield health.trouble("receiver.lagging", f"{place.name}: your receiver's positions are {v.lag_s:.0f} s old on arrival")
        for feed in parts.values():
            for url, st in (getattr(feed, "state", None) or {}).items():
                if st.get("refused") in (401, 403) and st.get("via") != "station" and (st.get("rest_until") or 0) > now:
                    host = urlparse(url).hostname or url
                    yield health.trouble("feeds.refused", f"{place.name}: {host} refuses this server: {st.get('why') or 'it said no'}",
                                         part="feeds")
        if merged:
            rx, pub = parts["your receiver"].vitals, parts["the public feed"].vitals
            # unwatched, the public feed isn't asked: its count means nothing then
            deaf = rx.ok_at and pub.ok_at and now - rx.ok_at < DOWN_AFTER_S and now - pub.ok_at < DOWN_AFTER_S \
                and pub.count >= 8 and rx.count < max(1, 0.1 * pub.count)
            n = self.deaf[place.id] = self.deaf.get(place.id, 0) + 1 if deaf else 0
            if n >= DEAF_CHECKS:
                yield health.trouble("receiver.deaf", f"{place.name}: your receiver has {rx.count} aircraft, the public feed "
                                     f"{pub.count}, for {n * WATCH_S / 60:.0f} min", part="receiver")
        tv = place.tracker.vitals
        if (not self.demo and now - tv["since"] > SUSPECT_AFTER_S and tv["aircraft"] > 500
                and (tv["closest_nm"] or 0) > max(SUSPECT_NM, 2 * place.cfg["tracking"]["overhead_nm"])):
            yield health.trouble("home.suspect", f"{place.name}: {tv['aircraft']} aircraft-updates over "
                                 f"{(now - tv['since']) / 3600:.0f} h, the closest {tv['closest_nm']:.0f} nm away")
        w = place.weather or {}
        t = w.get("time")
        if shown and showing > WEATHER_GRACE_S and isinstance(t, (int, float)) and not self.demo and now - t > WEATHER_STALE_S:
            yield health.trouble("weather.stale", f"{place.name}: the latest report is {(now - t) / 3600:.0f} h old")

    def repair(self, finding):
        """What was done, in words, or None."""
        if finding.code in ("storage.full", "storage.low", "cache.over") and self.cache_dir:
            limit = self.cfg["map"]["cache_mb"] * 1e6
            target = limit * (0.25 if finding.code == "storage.full" else 0.5) if limit else 500e6
            removed, kept = tiles.sweep(self.cache_dir / "tiles", target)
            said = [f"trimmed the map cache: {removed} files removed, {kept / 1e6:.0f} MB kept"] if removed else []
            calls = self.calls
            if calls is not None and finding.code != "cache.over":
                size = calls.size()
                if size > 50e6:             # oldest first
                    gone = calls.prune(int(self.cfg.get("radio", {}).get("keep_days") or 7),
                                       max_bytes=int(size * (0.5 if finding.code == "storage.full" else 0.75)))
                    if gone:
                        said.append(f"removed the oldest {gone} radio calls")
            return "; ".join(said) or None
        if finding.code == "storage.failing":
            for place in list(self.places):
                if place.tracker.storage_error and self.storage_failures.get(place.id, 0) >= 3:
                    place.store.reopen()
                    self.storage_failures[place.id] = 0
                    return f"{place.name}: reopened its logbook file"
        return None

    def check_once(self):
        findings = self.checks()
        changes = self.monitor.observe(findings)
        for f in self.monitor.last:
            if f.auto and f.state != OK:
                try:
                    done = self.repair(f)
                    if done:
                        log.warning("repaired: %s", done)
                except Exception as e:
                    log.warning("the repair for %s failed: %s", f.code, e)
        self.alerts(changes)
        majors = self.monitor.majors()
        sd_notify("STATUS=" + (f"PROBLEM: {majors[0].summary}" if majors else
                               f"{len(self.monitor.open)} thing(s) worth a look (cloudwall doctor)" if self.monitor.open
                               else "all well"))
        return changes

    def alive(self):
        """Gates the systemd watchdog ping: a fault in a check is no reason to be restarted."""
        now = time.monotonic()
        for p in list(self.places):
            if not all(t.is_alive() for t in p.threads[:1]):
                return False
            beat = getattr(p, "beat", None)       # None: not started yet
            if p.threads and beat is not None and now - beat > 3 * p.cfg["tracking"]["poll_seconds"] + 300:
                return False
        return True

    def alerts(self, changes):
        """An end is sent only if its start was."""
        if not self.notify_url:
            return
        for what, f in changes:
            if what == "ended" and f.key in self.alerted:
                self.alerted.discard(f.key)
                self._notify("ended", f)
        now = self.monitor.clock()
        for key, (f, since, _) in list(self.monitor.open.items()):
            if (f.major or f.alert) and key not in self.alerted and now - since >= ALERT_HOLD_S:
                self.alerted.add(key)
                self._notify("started", f)

    def _notify(self, what, f):
        body = {"cloudwall": __version__, "host": socket.gethostname(), "event": what, "major": f.major,
                "title": f.summary, "means": f.detail, "steps": f.steps, "code": f.code}
        try:
            http.post_alert(self.notify_url, body, timeout=10)
        except Exception as e:
            log.warning("the alert to [health] notify_url couldn't be sent: %s", e)

    def run(self):
        while not self.stopped.wait(WATCH_S):
            try:
                self.check_once()
            except Exception:
                log.exception("the health watcher's check failed: carrying on")
            if self.alive():
                sd_notify("WATCHDOG=1")

    def start(self):
        try:
            self.check_once()
        except Exception:
            log.exception("the health watcher's first check failed: carrying on")
        threading.Thread(target=self.run, daemon=True, name="health").start()

    def report(self):
        return self.monitor.report()
