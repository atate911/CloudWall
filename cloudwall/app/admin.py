"""The control board's API (/api/admin/...); the server hands every such request here (srv.admin).

Everything but whoami and sign-in is the owner's alone (serve/auth.py). A request naming a host
CloudWall doesn't answer to is refused, and so is one a browser says comes from another site.
"""
import base64
import binascii
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import __version__
from .feedboard import FeedBoard
from ..core import config, keys, logs, paths, schema, troubles
from ..operate import backup as backups, doctor as doc, guide, helper, repair
from ..operate.survey import Machine, installs
from ..operate.system import System
from ..sense import station
from ..serve import auth

log = logging.getLogger("cloudwall.admin")

# Sections only the control board uses: read from the file as saved, so they need no restart.
LIVE = config.LIVE
JOIN_TRIES = 5              # wrong join codes from one address in JOIN_WINDOW_S before it waits
JOIN_WINDOW_S = 300
REPORT_BODY = 256 * 1024    # a station's report: its facts, a few kB
CALL_BODY = 4 * 1024 ** 2   # a radio call: a minute of 8 kHz audio, in base64, is about 1.3 MB
FEEDS_BODY = 8 * 1024 ** 2  # the feeds a station fetched for the wall: a few hundred aircraft each
PRUNE_S = 3600              # old calls are forgotten at most this often
BROADCAST_KEEP_S = 600      # ATIS and the weather, which never stop: only their last ten minutes are kept

log = logging.getLogger("cloudwall")
UNDER_SYSTEMD = bool(os.environ.get("INVOCATION_ID"))


class Admin:
    def __init__(self, cfg, places, watch=None, store=None, incidents=None, provider=None, demo=False, stations=None, calls=None,
                 frequencies=None, relay=None, opensky=None):
        self.cfg, self.places, self.watch, self.incidents = cfg, places, watch, incidents
        self.opensky = opensky
        self.feeds = FeedBoard(self, relay)
        self.stations, self.calls, self.frequencies = stations, calls, frequencies
        self.pruned = 0
        self.join_tries = {}          # address -> [times of wrong join codes]
        self.provider, self.demo = provider, demo
        self.owner = auth.Owner(cfg, store)
        self.reader = config.Saved(cfg)
        self.started = time.time()
        self.doctor_cache = (0, None)
        self.lock = threading.Lock()

    # -- who may --
    @staticmethod
    def proxied(h):
        return any(h.headers.get(k) for k in ("X-Forwarded-For", "X-Real-IP", "Forwarded"))

    @staticmethod
    def _visitor(h):
        """Whose wrong passwords these count as: behind a local proxy (Caddy), the visitor it names,
        else everyone would be one address and a stranger's guesses would lock the owner out."""
        address = h.client_address[0]
        said = (h.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
        return said if said and auth.is_local(address) else address

    def role(self, h):
        return self.owner.role(auth.cookies_of(h.headers.get("Cookie")), h.client_address[0], self.proxied(h))

    def may_change(self, h):
        """For the screens' own changes (places): anyone until there is an owner, then the owner."""
        return not self.owner.exists() or self.role(h) == "owner"

    def _secure(self, h):
        return h.headers.get("X-Forwarded-Proto") == "https"

    # -- the API --
    def handle(self, h, method, path):
        q = parse_qs(urlsplit(h.path).query)
        name = path[len("/api/admin/"):].strip("/")
        if not self.owner.host_ok(h.headers.get("Host"), self.proxied(h)):
            return h._send(403, {"error": "The control board answers only to this machine's own names and addresses "
                                          "(or through a proxy such as Caddy). Open it by the machine's address, or set "
                                          "[server] address to the name you use."})
        if method != "GET" and h._foreign():
            return h._send(403, {"error": "Only CloudWall's own page can do that"})
        if name == "whoami":
            return h._send(200, self.whoami(h))
        if name == "signin" and method == "POST":
            body = h._body() or {}
            try:
                token = self.owner.sign_in(str(body.get("password") or ""), self._visitor(h))
            except ValueError as e:
                time.sleep(0.5)
                return h._send(403, {"error": str(e)})
            return h._send(200, {"ok": True}, headers={"Set-Cookie": auth.cookie_header(token, self._secure(h))})
        if name == "signout" and method == "POST":
            self.owner.sign_out(auth.cookies_of(h.headers.get("Cookie")).get(auth.COOKIE))
            return h._send(200, {"ok": True}, headers={"Set-Cookie": auth.cookie_header("", self._secure(h), clear=True)})
        if self.role(h) != "owner":
            return h._send(401, {"error": "Sign in as the owner first", **self.whoami(h)})
        body = h._body() if method in ("POST", "DELETE") else {}
        if body is None:
            return h._send(400, {"error": "bad json"})
        try:
            got = self.route(method, name, q, body or {})
        except (guide.Answered, ValueError, PermissionError) as e:
            return h._send(400, {"error": str(e)})
        except Exception as e:                 # still answered, not a dropped connection
            log.exception("admin: %s %s failed", method, name)
            return h._send(400 if isinstance(e, (KeyError, TypeError)) else 500, {"error": f"That didn't work ({type(e).__name__}: {e})"})
        if method == "POST" and name == "password":      # sessions were the old password's: keep this one
            self.owner.carry_over(auth.cookies_of(h.headers.get("Cookie")).get(auth.COOKIE))
        if isinstance(got, tuple) and got[0] == "file":
            _, data, ctype, filename = got
            return h._send(200, data, ctype, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
        if isinstance(got, tuple) and got[0] == "audio":
            return h._send(200, got[1], got[2], headers={"Cache-Control": "private, max-age=86400"})
        if isinstance(got, tuple) and got[0] == "restart":
            h._send(200, got[1])
            threading.Timer(0.6, os._exit, [0]).start()        # systemd starts it again (Restart=always)
            return None
        return h._send(200 if got is not None else 404, got if got is not None else {"error": "not found"})

    def route(self, method, name, q, body):
        get = method == "GET"
        if get and name == "overview":
            return self.overview()
        if get and name == "settings":
            return self.settings()
        if method == "POST" and name == "settings":
            return self.set_setting(body)
        if method == "POST" and name == "tidy":
            return self.tidy(body)
        if get and name == "health":
            return self.watch.report() if self.watch else {"open": [], "findings": []}
        if get and name == "incidents":
            return {"incidents": self.incidents.recent(200) if self.incidents else []}
        if get and name == "doctor":
            return self.run_doctor(fresh=q.get("fresh") == ["1"])
        if get and name == "log":
            return {"lines": logs.RECENT.since(int((q.get("after") or ["0"])[0] or 0), (q.get("level") or [None])[0])}
        if get and name == "report":
            from . import report
            return {"text": report.text(self)}
        if get and name == "catalogue":
            return {"troubles": {code: {"title": t.title, "means": t.means, "causes": list(t.causes), "steps": list(t.steps),
                                        "major": t.major, "subtle": t.subtle, "repair": t.repair, "auto": t.auto,
                                        "asks": [a.__dict__ for a in t.asks]} for code, t in troubles.CATALOGUE.items()},
                    "repairs": {k: {"does": v[0], "root": v[1]} for k, v in repair.REPAIRS.items()},
                    "board": schema.board()}
        if method == "POST" and name == "fix":
            return self.fix(body)
        if method == "POST" and name == "repair":
            return self.repair(body)
        if get and name.startswith("requests/"):
            return helper.result(name.split("/", 1)[1])
        if method == "POST" and name == "restart":
            if not UNDER_SYSTEMD:
                raise ValueError("CloudWall isn't running as a service here, so it can't start itself again: restart it by hand")
            return ("restart", {"ok": True, "said": "CloudWall is restarting: the page reconnects in a few seconds"})
        if get and name == "backups":
            return self.list_backups()
        if method == "POST" and name == "backups":
            out = backups.backup(self.cfg.get("_path"), say=lambda *a: None, cfg=self.cfg)
            return {"ok": True, "said": f"backup written: {out.name}", "name": out.name}
        if get and name.startswith("backups/"):
            return self.download_backup(name.split("/", 1)[1])
        if get and name == "types":
            return self.types_seen()
        if method == "POST" and name == "private-link":
            return self.private_link(body)
        if method == "POST" and name == "password":
            keys.set_password(str(body.get("password") or ""), self.cfg.get("_path"))
            return {"ok": True, "said": "the owner's password is changed; anyone else signed in is signed out"}
        if get and name == "receiver":
            return self.receiver()
        if get and name == "stations":
            return self.stations_list()
        if name.startswith("stations/") and self.stations is None:
            raise ValueError("stations aren't taken by this CloudWall (it runs without a logbook folder)")
        if method == "POST" and name == "stations/code":
            code, until = self.stations.code()
            return {"code": code, "until": until}
        if name.startswith("stations/st-") and method in ("POST", "DELETE"):
            sid = name.split("/", 1)[1]
            if method == "DELETE":
                self.stations.remove(sid)
                return {"ok": True, "said": "The station is taken off: it stops reporting here (on it: `sudo cloudwall station leave`)"}
            got = self.stations.update(sid, name=body.get("name"), jobs=body.get("jobs"))
            return {"ok": True, "station": got, "said": "Saved: the station takes it at its next report, within a minute"}
        if get and name == "radio/plan":
            return self.radio_plan()
        if get and name == "radio/calls":
            return self.radio_calls(q)
        if get and name == "radio/nearby":
            return self.radio_nearby(q)
        m = re.fullmatch(r"radio/calls/(\d+)", name)
        if get and m:
            got = self.calls.audio(int(m.group(1))) if self.calls else None
            return ("audio", *got) if got else None
        if method == "POST" and name == "alert-test":
            return self.alert_test()
        if get and name == "feeds":
            return self.feeds.page()
        if method == "POST" and name == "feeds/check":
            return self.feeds.start()
        if method == "POST" and name == "feeds/use":
            return self.feeds.use()
        return None

    def alert_test(self):
        from ..core import http
        url = (self.saved().get("health") or {}).get("notify_url")      # as saved: test it before restarting
        if not url:
            raise ValueError("No alert address is saved yet")
        try:
            http.post_alert(url, {"cloudwall": __version__, "event": "test", "major": False,
                            "title": "A test alert from CloudWall's control board",
                            "means": "If this reached you, problems that stop CloudWall working will too."}, timeout=10)
        except Exception as e:
            raise ValueError(f"The alert address didn't take it: {e}") from None
        return {"ok": True, "said": "Test alert sent: it should reach you within a few seconds"}

    # -- the stations: the machines with antennas ------------------------------------------------
    def stations_api(self, h, path):
        """What a station asks of the wall: to join (with a code from the board), and to report
        (with its own key), each report answered with the settings held here for it."""
        if self.stations is None:
            return h._send(404, {"error": "stations aren't taken here"})
        body = h._body(CALL_BODY if path.endswith("/calls") else FEEDS_BODY if path.endswith("/feeds") else REPORT_BODY)
        if body is None:
            return h._send(400, {"error": "bad json"})
        # who asked: behind Caddy (on this machine), the address it passes on; anyone else's own address,
        # since anyone could write the header
        addr = h.client_address[0]
        if auth.is_local(addr) and self.proxied(h):
            addr = (h.headers.get("X-Forwarded-For") or addr).split(",")[0].strip()
        rest = path[len("/api/stations/"):].strip("/")
        if rest == "join":
            now = time.time()
            tries = [t for t in self.join_tries.get(addr, []) if now - t < JOIN_WINDOW_S]
            if len(tries) >= JOIN_TRIES:
                return h._send(429, {"error": "too many wrong join codes: wait a few minutes"})
            try:
                sid, key = self.stations.join(body.get("code"), body.get("name"), body.get("host"))
            except ValueError as e:
                self.join_tries[addr] = tries + [now]
                time.sleep(0.5)
                return h._send(403, {"error": str(e)})
            st = self.stations.public(sid)
            log.info("station %s (%s) joined from %s", st["name"], sid, addr)
            return h._send(200, {"id": sid, "key": key, "name": st["name"]})
        m = re.fullmatch(r"(st-[0-9a-f]{8})/(report|calls|feeds)", rest)
        if not m:
            return h._send(404, {"error": "not found"})
        auth_head = h.headers.get("Authorization") or ""
        key = auth_head[7:] if auth_head.startswith("Bearer ") else ""
        if not self.stations.authorized(m.group(1), key):
            time.sleep(0.5)
            return h._send(401, {"error": "this station isn't joined here (or its key was changed): join it again"})
        if m.group(2) == "calls":
            try:
                cid = self.take_call(m.group(1), body)
            except ValueError as e:
                return h._send(400, {"error": str(e)})
            return h._send(200, {"id": cid})
        if m.group(2) == "feeds":
            try:
                return h._send(200, self.feeds.answers(m.group(1), body))
            except ValueError as e:
                return h._send(409, {"error": str(e)})
        desired = self.stations.report(m.group(1), body.get("facts"), body.get("applied"), addr, body.get("sent"))
        desired["radio"] = self.radio_desired()
        self.feeds.took(m.group(1), body.get("applied"))
        desired["feeds"] = self.feeds.desired(m.group(1))
        return h._send(200, {"desired": desired})

    def take_call(self, sid, body):
        """A call a station heard: kept with its audio. Returns its id."""
        if self.calls is None:
            raise ValueError("calls aren't kept by this CloudWall (it runs without a logbook folder)")
        kind = body.get("type")
        try:
            audio = base64.b64decode(str(body.get("audio") or ""), validate=True)
            freq, start = int(body["freq"]), float(body["start"])
            end = float(body.get("end") or start)
            level = body.get("level")
            level = None if level is None else float(level)
        except (KeyError, TypeError, ValueError, binascii.Error):
            raise ValueError("a call is its freq, start, end, level, type and audio (base64)") from None
        if kind not in ("wav", "mp3") or not audio:
            raise ValueError("a call's audio is a WAV or an MP3")
        if kind == "wav" and audio[:4] != b"RIFF":
            raise ValueError("that isn't a WAV")
        st = self.stations.public(sid)
        cid = self.calls.add(st["name"] if st else sid, freq, body.get("channel") or "", body.get("kind") or "other",
                             start, max(start, end), level, audio, kind)
        if str(body.get("kind")) in ("atis", "weather"):     # a broadcast: its last ten minutes are enough
            self.calls.forget(freq, time.time() - BROADCAST_KEEP_S)
        if time.time() - self.pruned > PRUNE_S:
            self.pruned = time.time()
            self.calls.prune(int((self.saved().get("radio") or {}).get("keep_days") or 7))
        return cid

    def stations_list(self):
        if self.stations is None:
            return {"stations": [], "taken": False}
        out = []
        for st in self.stations.all():
            st["findings"] = [f.to_dict() for f in station.findings(st.get("facts"), now=time.time(), jobs=st["desired"].get("jobs"),
                                                             radio=(st.get("applied") or {}).get("radio"),
                                                             wall_code=paths.code_id(), skew=st.get("skew"))] \
                if st.get("facts") else []
            out.append(st)
        return {"stations": out, "taken": True, "now": time.time(), "code": paths.code_id()}

    # -- the radio (VHF): its settings, its plan, and the calls the stations send ----------------
    def radio_channels(self):
        from ..radio import channels as ch
        out = []
        for line in (self.saved().get("radio") or {}).get("channels") or []:
            mhz, _, name = str(line).strip().partition(" ")
            try:
                hz = ch.parse_mhz(mhz)
            except ValueError:
                continue
            words = name.strip() or f"{mhz} MHz"
            out.append(ch.Channel(hz, words, ch.kind_of_name(words)))
        return ch.with_guard(out) if out else []

    def radio_groups(self):
        """[(name, [Channel])]: each group of channels heard together, as the settings write them."""
        from ..radio import channels as ch
        known = {c.freq: c for c in self.radio_channels()}
        out = []
        for line in (self.saved().get("radio") or {}).get("groups") or []:
            name, _, freqs = str(line).partition(":")
            chans = []
            for mhz in freqs.split(","):
                try:
                    hz = ch.parse_mhz(mhz.strip())
                except ValueError:
                    continue
                c = known.get(hz) or ch.Channel(hz, f"{ch.format_mhz(hz)} MHz")
                if c not in chans:
                    chans.append(c)
            if name.strip() and chans:
                out.append((name.strip(), chans))
        return out

    def radio_group(self):
        """The active group's name, or "" for every channel (also when the group named is gone)."""
        want = str((self.saved().get("radio") or {}).get("group") or "").strip()
        return want if any(n == want for n, _ in self.radio_groups()) else ""

    def radio_picked(self):
        """The channels picked by hand (with no group chosen), as Channels; [] for none."""
        from ..radio import channels as ch
        known = {c.freq: c for c in self.radio_channels()}
        out = []
        for mhz in (self.saved().get("radio") or {}).get("picked") or []:
            try:
                hz = ch.parse_mhz(str(mhz).strip())
            except ValueError:
                continue
            c = known.get(hz) or ch.Channel(hz, f"{ch.format_mhz(hz)} MHz")
            if c not in out:
                out.append(c)
        return out

    def radio_listening(self):
        """The channels the sticks listen to: the active group's, else those picked, else all of them."""
        group = self.radio_group()
        if group:
            return next(chans for n, chans in self.radio_groups() if n == group)
        return self.radio_picked() or self.radio_channels()

    def radio_desired(self):
        """The radio's settings as a station takes them: its channels in hertz, and how to listen."""
        r = self.saved().get("radio") or {}
        return {"enabled": bool(r.get("enabled")), "mode": r.get("mode", "parked"), "gain": r.get("gain"),
                "ppm": r.get("ppm", 0), "squelch": r.get("squelch", 0), "voice_filter": r.get("voice_filter", True),
                "channels": [[c.freq, c.name, c.kind] for c in self.radio_listening()]}

    # -- the scanner, as the screens see it and change it (/api/radio) ---------------------------
    def screen_radio(self, h, method, path):
        """GET /api/radio: the scanner (on or off, its groups, its channels, the latest calls); POST: turn it
        on or off, choose a group, or set the groups, by whoever may change places; GET
        /api/radio/calls/<id>: a call's audio."""
        m = re.fullmatch(r"/api/radio/calls/(\d+)", path)
        if m and method == "GET":
            got = self.calls.audio(int(m.group(1))) if self.calls else None
            if not got:
                return h._send(404, {"error": "no such call"})
            return h._send(200, got[0], got[1], headers={"Cache-Control": "private, max-age=86400"})
        if path != "/api/radio" or method not in ("GET", "POST"):
            return h._send(404, {"error": "not found"})
        if method == "POST":
            if h._foreign():
                return h._send(403, {"error": "The scanner can only be changed from CloudWall's own page"})
            if not self.may_change(h):
                return h._send(403, {"error": "Only the owner can change the scanner: sign in on the control board (/admin)"})
            body = h._body()
            if body is None:
                return h._send(400, {"error": "bad json"})
            try:
                self.scanner_set(body)
            except ValueError as e:
                return h._send(400, {"error": str(e)})
        return h._send(200, self.scanner(may_change=self.may_change(h), q=parse_qs(urlsplit(h.path).query)))

    def scanner_set(self, body):
        from ..radio import channels as ch
        if "groups" in body:
            lines = []
            for g in body["groups"] if isinstance(body["groups"], list) else []:
                name = re.sub(r"[:\n]", " ", str((g or {}).get("name") or "")).strip()[:40]
                mhz = []
                for f in (g or {}).get("channels") or []:
                    try:
                        mhz.append(ch.format_mhz(ch.parse_mhz(str(f))))
                    except ValueError:
                        raise ValueError(f"{f} isn't an airband frequency") from None
                if not name or not mhz:
                    raise ValueError("a group needs a name and at least one channel")
                lines.append(f"{name}: {', '.join(dict.fromkeys(mhz))}")
            self.set_setting({"section": "radio", "key": "groups", "value": lines})
        if "group" in body:                  # a group, or every channel: what was picked by hand goes
            group = str(body["group"] or "").strip()
            if group and group not in [n for n, _ in self.radio_groups()]:
                raise ValueError(f"there's no group called {group}")
            self.set_setting({"section": "radio", "key": "group", "value": group})
            self.set_setting({"section": "radio", "key": "picked", "value": []})
        if "picked" in body:                 # channels picked by hand: one to stay on it, several to scan them
            picked = []
            for f in body["picked"] if isinstance(body["picked"], list) else []:
                try:
                    picked.append(ch.format_mhz(ch.parse_mhz(str(f))))
                except ValueError:
                    raise ValueError(f"{f} isn't an airband frequency") from None
            self.set_setting({"section": "radio", "key": "picked", "value": list(dict.fromkeys(picked))})
            self.set_setting({"section": "radio", "key": "group", "value": ""})
        if "on" in body:
            if body["on"] and not self.radio_channels():
                raise ValueError("The scanner has no channels yet: add them on the control board's Radio page")
            self.set_setting({"section": "radio", "key": "enabled", "value": bool(body["on"])})

    SPARK_STEP, SPARK_N = 300, 12            # each channel's last hour, in five-minute spans

    def scanner(self, may_change=False, q=None):
        """The scanner for the screens. `q` (the query): `after` (only calls newer than that id: a screen
        listening asks every few seconds), `before` (older than: the next page), `freq` (one channel's,
        in MHz), `since` (a time: the last hour's, for its lanes), `limit`."""
        from ..radio.channels import format_mhz, parse_mhz
        q = q or {}

        def num(k, default=0):
            try:
                return int(float((q.get(k) or [default])[0]))
            except ValueError:
                return default
        freq = None
        if (q.get("freq") or [""])[0]:
            try:
                freq = parse_mhz((q.get("freq") or [""])[0])
            except ValueError:
                freq = None
        r = self.saved().get("radio") or {}
        now = time.time()
        listening = self.radio_listening()
        heard_at = {c.freq for c in listening}
        start = now - self.SPARK_STEP * self.SPARK_N
        hour = self.calls.activity(now - 3600) if self.calls else {}
        spark = self.calls.buckets(start, self.SPARK_STEP, self.SPARK_N) if self.calls else {}
        last = self.calls.last_heard() if self.calls else {}
        since = num("since")
        calls = self.calls.recent(limit=min(500 if since else 200, num("limit", 40)), after=num("after"), before=num("before"),
                                  freq=freq, since=since or None) \
            if self.calls else []
        midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
        stations = []
        for st in (self.stations.all() if self.stations else []):
            got = (st.get("applied") or {}).get("radio")
            if got and "vhf" in (st["desired"].get("jobs") or {}).values():
                stations.append({"station": st["name"], "state": got.get("state"), "running": bool(got.get("running"))})
        likely = self.scanner_likely(listening)
        on_it = {}
        for a in likely:
            for m in a["mhz"][:1]:
                on_it.setdefault(m, []).append(a["callsign"])
        return {"set_up": bool(self.radio_channels()), "on": bool(r.get("enabled")), "mode": r.get("mode", "parked"),
                "group": self.radio_group(), "may_change": may_change,
                "picked": [] if self.radio_group() else [format_mhz(c.freq) for c in self.radio_picked()],
                "groups": [{"name": n, "channels": [format_mhz(c.freq) for c in chans]} for n, chans in self.radio_groups()],
                "channels": [{"mhz": format_mhz(c.freq), "name": c.name, "kind": c.kind, "listening": c.freq in heard_at,
                              "calls": hour.get(c.freq, (0, 0, None))[0], "last": last.get(c.freq),
                              "spark": spark.get(c.freq, [0] * self.SPARK_N), "likely": on_it.get(format_mhz(c.freq), [])}
                             for c in self.radio_channels()],
                "stations": stations, "today": self.calls.count(midnight) if self.calls else 0,
                "aircraft": likely, "now": now,
                "slices": [{"lo": s["lo"], "hi": s["hi"], "station": s["station"]} for s in self.radio_plan()["slices"]],
                "map": self.scanner_map(self.radio_channels()),
                "calls": [{"id": c["id"], "ts": c["ts"], "end": c["end"], "mhz": format_mhz(c["freq"]), "channel": c["channel"],
                           "kind": c["kind"], "station": c["station"], "level": c["level"], "peaks": c["peaks"]} for c in calls]}

    def scanner_map(self, chans):
        """Where the channels are, for the Scanner's airspace: {"home", "main" (the place's airport's code),
        "airports": {code: {name, lat, lon, runways: [[[lat, lon], [lat, lon]], ...]}}, "of": {mhz: code}}.
        A channel belongs to the airport its name begins with ("PDX Tower"); one that names none (a
        "Portland Approach") to the place's own airport."""
        from ..radio.channels import format_mhz
        from ..reference import airports as ap
        place = self.places.first if self.places else None
        cfg = getattr(place, "cfg", None) or self.cfg
        home, own = cfg.get("home") or {}, cfg.get("airport") or {}
        main = own.get("iata") or own.get("icao") or ""
        found, of = {}, {}

        def add(code, rec):
            if code not in found and rec and rec.get("lat") is not None:
                icao = rec.get("icao") or ""
                found[code] = {"name": rec.get("name") or code, "lat": rec["lat"], "lon": rec["lon"],
                               "runways": [r["ends"] for r in (ap.runways(icao) if icao else [])][:6]}
        if main:
            add(main, own)
        for c in chans:
            first = c.name.split()[0].upper() if c.name.split() else ""
            rec = ap.lookup(first) if 2 < len(first) <= 4 and first.isalnum() else None
            code = (rec.get("iata") or rec.get("code") or first) if rec else main
            if c.kind in ("approach", "departure", "center"):
                code = main                    # they serve the area, whichever field's name they carry
            elif rec:
                add(code, rec)
            of[format_mhz(c.freq)] = code if code in found else None
        return {"home": {"lat": home.get("lat"), "lon": home.get("lon")}, "main": main, "airports": found, "of": of}

    def scanner_likely(self, listening):
        """The aircraft in range and the channels they are probably on (radio/predict.py), of those listened
        to, most likely first: [{"hex", "callsign", "mhz": [...]}]. Only aircraft with a callsign, and only
        the first place's: the one the stations' radio is for."""
        from ..radio import predict
        from ..radio.channels import format_mhz
        place = self.places.first if self.places else None
        tracker = getattr(place, "tracker", None)
        if tracker is None or not listening:
            return []
        airport = (getattr(place, "cfg", None) or {}).get("airport") or {}
        if airport.get("lat") is None:
            return []
        with tracker.lock:
            aircraft = [dict(a) for a in tracker.aircraft]
        towered = any(c.kind == "tower" for c in listening)
        out = []
        for a in aircraft:
            if not a.get("callsign") or a.get("lat") is None:
                continue
            a["local"] = {"arr": "arriving", "dep": "departing"}.get(a.get("activity"))
            got = predict.likely_channels(a, airport, listening, towered=towered)
            if got:
                out.append({"hex": a["hex"], "callsign": a["callsign"].strip(), "mhz": [format_mhz(c.freq) for c in got[:3]]})
        return out

    def radio_nearby(self, q):
        """The airband frequencies of the airports near home (gather/frequencies.py), each with the name
        it would be given and whether it is among the radio's channels already."""
        from ..radio import channels as ch
        if self.frequencies is None:
            raise ValueError("finding frequencies isn't available in this CloudWall")
        try:
            radius = min(100.0, max(5.0, float((q.get("nm") or [30])[0])))
        except ValueError:
            radius = 30.0
        home = self.saved().get("home") or self.cfg["home"]
        lat, lon = home.get("lat"), home.get("lon")
        if lat is None or lon is None:
            lat, lon = self.cfg["home"]["lat"], self.cfg["home"]["lon"]
        try:
            airports, when = self.frequencies.near(float(lat), float(lon), radius)
        except Exception as e:
            raise ValueError(f"Couldn't get the list of frequencies from OurAirports: {e}") from None
        chosen = {c.freq for c in self.radio_channels()}
        out = []
        for a in airports:
            rows, here = [], set()
            for f in a["frequencies"]:
                try:
                    hz = ch.parse_mhz(f["mhz"])
                except (ValueError, TypeError):
                    continue                     # not airband voice: a VOR, a military UHF channel
                if hz in here:
                    continue
                here.add(hz)
                # an approach shared by several fields is shown under each: it is theirs, named for its facility
                kind = ch.kind_of(f["type"])
                rows.append({"mhz": ch.format_mhz(hz), "name": ch.name_for(a["code"], kind, f["description"]), "kind": kind,
                             "about": f["description"] or f["type"], "chosen": hz in chosen})
            if rows:
                rows.sort(key=lambda r: (-ch.WEIGHTS.get(r["kind"], 1), r["mhz"]))
                out.append({"code": a["code"], "name": a["name"], "nm": a["nm"], "type": a["type"], "frequencies": rows})
        return {"nm": radius, "home": {"lat": lat, "lon": lon}, "fetched": when, "airports": out}

    def radio_calls(self, q):
        """The latest calls (after id `after`), the last hour's activity on each channel, and how the
        radio is on each station with a stick given to it."""
        def one(k, default=0):
            try:
                return float((q.get(k) or [default])[0])
            except ValueError:
                return default
        now = time.time()
        calls = self.calls.recent(limit=int(min(200, one("limit", 50))), after=int(one("after")),
                                  freq=int(one("freq")) or None) if self.calls else []
        hour = self.calls.activity(now - 3600) if self.calls else {}
        from ..radio.channels import format_mhz
        for c in calls:
            c["mhz"] = format_mhz(c["freq"])
        on = []
        for st in (self.stations.all() if self.stations else []):
            r = (st.get("applied") or {}).get("radio")
            if r and "vhf" in (st["desired"].get("jobs") or {}).values():
                on.append({"station": st["name"], "seen": st.get("seen"), **{k: r.get(k) for k in
                           ("state", "running", "since", "calls", "last_call", "waiting", "log", "installed", "stops",
                            "levels", "levels_age")}})
        return {"kept": self.calls is not None, "now": now, "calls": calls, "stations": on,
                "hour": [{"mhz": format_mhz(f), "freq": f, "calls": n, "seconds": round(sec), "last": last}
                         for f, (n, sec, last) in sorted(hour.items())]}

    def radio_plan(self):
        """Which channels each stick given to the radio would hear at once (radio/plan.py), and
        what's left to scan: worked out here from the settings, as the stations will."""
        from ..radio import plan as rp
        chans = self.radio_listening()
        sticks = self.stations.vhf() if self.stations else []
        receivers = [rp.Receiver("rtlsdr", i, serial=serial) for i, (_, serial) in enumerate(sticks)]
        mode = (self.saved().get("radio") or {}).get("mode", "parked")
        scanner = None
        if mode == "scan" and receivers:
            scanner, receivers = receivers[-1], receivers[:-1]
        p = rp.make_plan(chans, receivers, scanner) if chans else None
        where = {serial: st["name"] for st, serial in sticks}
        return {"channels": [{"mhz": c.mhz, "name": c.name, "kind": c.kind} for c in chans],
                "listening": {"group": self.radio_group() or "", "picked": len(self.radio_picked()),
                              "of": len(self.radio_channels()), "groups": [n for n, _ in self.radio_groups()]},
                "sticks": [{"station": st["name"], "serial": serial} for st, serial in sticks], "mode": mode,
                "slices": [{"station": where.get(s.receiver.serial), "serial": s.receiver.serial, "lo": s.lo, "hi": s.hi,
                            "center": s.center, "channels": [{"mhz": c.mhz, "name": c.name} for c in s.channels]}
                           for s in (p.slices if p else [])],
                "scan": [{"mhz": c.mhz, "name": c.name} for c in (p.scan if p else [])],
                "scanner": {"station": where.get(p.scanner.serial), "serial": p.scanner.serial} if p and p.scanner else None,
                "unheard": [{"mhz": c.mhz, "name": c.name} for c in (p.unscanned if p else [])]}

    # -- your receiver ---------------------------------------------------------------------------
    def saved(self):
        """The settings as saved (not as running), for what is used as saved (config.LIVE)."""
        return self.reader.cfg()

    def receiver_urls(self, cfg=None):
        """(the receiver's web server, Coverage3D's), as reached from this machine, or None each."""
        url, cov, _ = station.urls(cfg or self.saved())
        return url, cov

    def station_home(self):
        """The ADS-B receiver's address on the home network, as its station says (its own `lan` fact): the
        address its adsb.im pages answer at from home, when [receiver] home_url isn't set. Or None."""
        for st in (self.stations.all() if self.stations else []):
            f = st.get("facts") or {}
            if f.get("lan") and ("adsb" in (st["desired"].get("jobs") or {}).values() or f.get("decoder") or f.get("image")):
                return f"http://{f['lan']}"
        return None

    def receiver(self):
        """How the receiver is doing, from its own receiver.json, stats.json and outline.json."""
        from ..core.http import get_json
        url, cov = self.receiver_urls()
        out = {"url": url, "coverage_url": cov, "home_url": (self.saved().get("receiver") or {}).get("home_url") or self.station_home(),
               "reachable": False, "coverage": False}
        if not url:
            return out
        try:
            rec = get_json(f"{url}/data/receiver.json", timeout=8) or {}
            stats = get_json(f"{url}/data/stats.json", timeout=8) or {}
            out["reachable"] = True
        except Exception as e:
            out["error"] = str(e)
            out.update(self.station())          # the station can say why, when the receiver can't
            return out
        try:
            outline = get_json(f"{url}/data/outline.json", timeout=8) or {}
        except Exception:
            outline = {}
        out["receiver"] = {"lat": rec.get("lat"), "lon": rec.get("lon"), "version": rec.get("version")}
        out["now"] = stats.get("now")
        out["gain_db"] = stats.get("gain_db")
        out["ppm"] = stats.get("estimated_ppm")
        out["with_pos"] = stats.get("aircraft_with_pos")
        out["without_pos"] = stats.get("aircraft_without_pos")
        out["by_type"] = {k: v for k, v in (stats.get("aircraft_count_by_type") or {}).items() if v}
        for span, secs in (("last1min", 60), ("last15min", 900)):
            p = stats.get(span) or {}
            local = p.get("local") or {}
            accepted = sum(local.get("accepted") or [0])
            out[span] = {"messages_s": round((p.get("messages") or 0) / secs, 1), "signal": local.get("signal"),
                         "noise": local.get("noise"), "peak": local.get("peak_signal"),
                         "strong_pct": round(100 * (local.get("strong_signals") or 0) / accepted, 1) if accepted else None,
                         "max_nm": round((p.get("max_distance") or 0) / 1852, 1) if p.get("max_distance") else None}
        pts = (((outline.get("actualRange") or {}).get("last24h") or {}).get("points")) or outline.get("points") or []
        out["outline"] = [[round(p[0], 4), round(p[1], 4)] for p in pts
                          if isinstance(p, list) and len(p) >= 2 and all(isinstance(x, (int, float)) for x in p[:2])][:720]
        if cov:
            try:
                got = get_json(f"{cov}/healthz", timeout=4)
                out["coverage"] = got is not None
            except Exception:
                out["coverage"] = False
        out.update(self.station())
        return out

    def station(self):
        """The receiver's CloudWall station: what its machine says (sense/station.py), and what this
        CloudWall makes of it."""
        from ..core.http import get_json
        for st in (self.stations.all() if self.stations else []):           # a joined station with the decoder
            f = st.get("facts") or {}
            if f.get("decoder") or (f.get("units") or {}).get("readsb"):
                return {"station_url": None, "station": f, "station_name": st["name"], "station_id": st["id"],
                        "station_findings": [x.to_dict() for x in station.findings(f, now=time.time())]}
        _, _, url = station.urls(self.saved())
        out = {"station_url": url, "station": None, "station_findings": []}
        if not url:
            return out
        try:
            facts = get_json(f"{url}/station.json", timeout=6)
        except Exception as e:
            out["station_error"] = str(e)
            return out
        if isinstance(facts, dict) and facts.get("format"):
            out["station"] = facts
            out["station_findings"] = [f.to_dict() for f in station.findings(facts, now=time.time())]
        return out

    def relay(self, h, path):
        """/receiver/... and /coverage/..., relayed for the owner. Only GET; only below the address
        set; nothing of the board's own (its cookie) passed on."""
        from ..core.http import relay
        if not self.owner.host_ok(h.headers.get("Host"), self.proxied(h)):
            return h._send(403, {"error": "The control board answers only to this machine's own names and addresses"})
        if self.role(h) != "owner":
            return h._send(401, b"<!doctype html><meta charset=utf-8><p style='font:1rem sans-serif;margin:2rem'>"
                                b"Sign in on the control board first.</p>", "text/html; charset=utf-8")
        which, _, rest = path.lstrip("/").partition("/")
        url, cov = self.receiver_urls()
        base = url if which == "receiver" else cov
        if not base:
            return h._send(404, {"error": f"no {which} is set up: see the control board's ADS-B page"})
        query = urlsplit(h.path).query
        if ".." in rest.split("/") or "://" in rest or rest.startswith("/"):
            return h._send(400, {"error": "not a path"})
        try:
            status, back, data = relay(f"{base}/{rest}" + (f"?{query}" if query else ""), h.headers)
        except Exception as e:
            return h._send(502, {"error": f"the {which} didn't answer: {e}"})
        h.send_response(status)
        for k, v in back.items():
            h.send_header(k, v)
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    # -- what the board shows --
    def whoami(self, h):
        return {"role": self.role(h), "owner_set": self.owner.exists(), "local": auth.is_local(h.client_address[0]),
                "version": __version__, "demo": self.demo}

    def overview(self):
        now = time.time()
        places = []
        for p in list(self.places):
            st = p.tracker.status
            feeds = {}
            for label, f in (getattr(p.source, "parts", {}) or {}).items():
                v = f.vitals
                feeds[label] = {"host": v.host, "ok_at": v.ok_at, "down_since": v.down_since, "error": v.error,
                                "count": v.count, "moving": v.moving, "skew_s": v.skew_s, "lag_s": v.lag_s, "same": v.same}
            places.append({"id": p.id, "name": p.name, "airport": p.cfg["airport"].get("icao"), "added": p.added,
                           "status": st, "aircraft": len(p.tracker.aircraft), "beyond": len(p.tracker.beyond),
                           "today": p.tracker.today[0], "watched": not p.activity.idle(), "feeds": feeds,
                           "vitals": p.tracker.vitals, "restarts": len([t for t in p.restarts if now - t < 86400]),
                           "weather_at": (p.weather or {}).get("time"), "air": p.tracker.air_summary})
        path = self.cfg.get("_path")
        data = Path(self.cfg["storage"]["db_path"] or config.default_db_path()).expanduser().parent
        disk = None
        try:
            import shutil
            u = shutil.disk_usage(data)
            disk = {"free": u.free, "total": u.total}
        except OSError:
            pass
        files = {f.name: f.stat().st_size for f in data.glob("*.db") if f.name != "calls.db"} if data.is_dir() else {}
        return {"version": __version__, "started": self.started, "now": now, "under_systemd": UNDER_SYSTEMD,
                "demo": self.demo, "settings_file": path, "settings_problems": self.cfg.get("_problems", []),
                "health": self.watch.report() if self.watch else None,
                "incidents": self.incidents.recent(20) if self.incidents else [],
                "places": places, "provider": self.provider.status() if self.provider and self.provider.enabled else None,
                "opensky": self.opensky.status() if self.opensky else None,
                "storage": {"folder": str(data), "disk": disk, "files": files, "cache": self.cache_size(),
                            "calls": self.calls.size() if self.calls else 0,
                            "last_backup": self.last_backup()}, "helper": helper.available(),
                "installs": installs(Machine()), "private_link": bool(self.cfg["server"]["key"]),
                "home": {k: self.cfg["home"].get(k) for k in ("name", "lat", "lon")},
                "tracking": {k: self.cfg["tracking"][k] for k in ("radius_nm", "overhead_nm", "when_idle")},
                "map": {"style": self.cfg["map"]["style"], "cache_mb": self.cfg["map"]["cache_mb"]},
                "alerts": bool(self.cfg.get("health", {}).get("notify_url")),
                "address": self.cfg["server"].get("address") or None, "checklist": self.checklist()}

    def checklist(self):
        """The few things every wall should have done once, each done or not, with the page that does it."""
        saved = self.saved()
        home = saved.get("home") or {}
        placeholder = (home.get("lat"), home.get("lon")) == (config.DEFAULTS["home"]["lat"], config.DEFAULTS["home"]["lon"])
        rec = saved.get("receiver") or {}
        receiver = bool(self.stations and self.stations.all()) or bool(rec.get("url")) or any(
            "18080" in u or "127.0.0.1" in u or "localhost" in u for u in (saved.get("source") or {}).get("urls") or [])
        last = self.last_backup()
        days = (saved.get("storage") or {}).get("backup_days", 1)
        server = saved.get("server") or {}
        return [
            {"id": "home", "done": not placeholder, "page": "location", "title": "Put the house where it is",
             "why": "The board, the overhead circle and the logbook are all worked out from it."},
            {"id": "receiver", "done": receiver, "page": "stations", "title": "Add your own receiver",
             "why": "Optional, but your own antenna sees aircraft every second, and the ones the public feeds miss."},
            {"id": "alerts", "done": bool((saved.get("health") or {}).get("notify_url")), "page": "health", "title": "Get alerts on your phone",
             "why": "So you hear when something stops working, not when you next look."},
            {"id": "backup", "done": bool(days) and bool(last) and time.time() - last < (days + 2) * 86400, "page": "backups",
             "title": "Keep backups", "why": "The logbooks and keys can't be downloaded again if the disk fails."},
            {"id": "access", "done": bool(server.get("key")) or server.get("host") in ("127.0.0.1", "localhost"), "page": "access",
             "title": "Keep the wall private", "why": "A private link, or answering this machine only behind Caddy, keeps strangers out."},
        ]

    def cache_size(self):
        """The map tiles' and logos' size on disk (cached ten minutes: it walks a folder)."""
        at, size = getattr(self, "_cache_size", (0, None))
        if time.time() - at > 600:
            folder = config.cache_dir(self.cfg, str(self.cfg["storage"]["db_path"] or config.default_db_path()))
            size = 0
            for sub in ("tiles", "logos"):
                for root, _, names in os.walk(folder / sub):
                    for n in names:
                        try:
                            size += os.path.getsize(os.path.join(root, n))
                        except OSError:
                            pass
            self._cache_size = (time.time(), size)
        return size

    def last_backup(self):
        folder = backups.default_folder(self.cfg)
        times = [p.stat().st_mtime for p in folder.glob("cloudwall-*.tar.gz")] if folder.is_dir() else []
        return max(times) if times else None

    def settings(self):
        """Every setting as saved, each with what CloudWall is running with and whether it waits for a restart."""
        path = self.cfg.get("_path")
        on_disk = config.load(path) if path else self.cfg
        running = {s["name"]: {st["key"]: st["value"] for st in s["settings"]} for s in schema.describe(self.cfg)}
        cli = self.cfg.get("_cli", [])
        sections = schema.describe(on_disk)
        for s in sections:
            for st in s["settings"]:
                name, key = s["name"], st["key"]
                default = config.DEFAULTS.get(name, {}).get(key)
                # used as saved, or given on the command line (not the file's to change): nothing waits
                st["live"] = config.is_live(name, key)
                asis = st["live"] or f"{name}.{key}" in cli
                # the raw values, so a secret replaced by another still waits
                st["waiting"] = not asis and on_disk.get(name, {}).get(key, default) != self.cfg.get(name, {}).get(key, default)
                st["running"] = st["value"] if asis else running[name][key]
        return {"file": path, "sections": sections,
                "strays": [dict(x, value=x["value"] if not re.search(r"key|token|password|secret|url", x["key"]) else "(hidden)")
                           for x in config.strays(path)] if path else [],
                "left_out": on_disk.get("_problems", [])}

    def tidy(self, body):
        """Move a stray settings line under the heading it belongs to (unless set there), or remove it."""
        path = self.cfg.get("_path")
        section, key, action = str(body.get("section") or ""), str(body.get("key") or ""), body.get("action")
        stray = next((x for x in config.strays(path) if x["section"] == section and x["key"] == key), None) if path else None
        if not stray:
            raise ValueError(f"[{section}] {key} isn't a stray line in the settings file")
        if action == "move":
            home = stray["belongs"]
            if not home:
                raise ValueError(f"{key} isn't a setting of any one section: it can only be taken out")
            here = config.load(path)
            import tomllib
            with open(path, "rb") as f:
                already = key in tomllib.load(f).get(home, {})
            if already:
                config.remove_setting(path, section, key)
                return {"ok": True, "said": f"[{home}] {key} was already set (to {here[home][key]!r}): the stray line under [{section}] is taken out",
                        "restart": True}
            config.write_setting(path, home, key, stray["value"])
            config.remove_setting(path, section, key)
            return {"ok": True, "said": f"{key} moved from [{section}] to [{home}]. Restart CloudWall for it to take effect.", "restart": True}
        if action == "remove":
            config.remove_setting(path, section, key)
            return {"ok": True, "said": f"[{section}] {key} taken out of the settings file (it did nothing)"}
        raise ValueError("action must be move or remove")

    def _settings_file(self):
        """The settings file changes go to: the one started from, else the user's own, begun now."""
        if not self.cfg.get("_path"):
            path = str(config.user_config_path())
            config.init(path)
            self.cfg["_path"] = path
        return self.cfg["_path"]

    def set_setting(self, body):
        section, key = str(body.get("section") or ""), str(body.get("key") or "")
        st = schema.find(section, key)
        if not st:
            raise ValueError(f"[{section}] {key} isn't a setting")
        path = self._settings_file()
        value = body.get("value")
        if value is None:                  # back to not set at all
            config.remove_setting(path, section, key)
            return {"ok": True, "said": f"{st.label} is no longer set"} if config.is_live(section, key) else \
                {"ok": True, "said": f"{st.label} is no longer set. Restart CloudWall for it to take effect.", "restart": True}
        kind = config.kind_of(section, key)
        if kind == "bool":
            value = value in (True, "true", "on", "1", 1)
        elif kind == "number" and isinstance(value, str):
            try:
                value = float(value) if "." in value or "e" in value.lower() else int(value)
            except ValueError:
                raise ValueError(f"{st.label} must be a number") from None
        elif kind == "list" and isinstance(value, str):
            value = [v.strip() for v in value.splitlines() if v.strip()]
        if key == "key" and section == "server" and value and keys.problem(value):
            raise ValueError(f"the key {keys.problem(value)}")
        config.write_setting(path, section, key, value)
        if config.is_live(section, key):
            return {"ok": True, "said": f"{st.label} saved"}
        return {"ok": True, "said": f"{st.label} saved. Restart CloudWall for it to take effect."
                + (f" Note: {st.costs}." if st.costs else ""), "restart": True}

    def run_doctor(self, fresh=False):
        """doctor's findings (cached a minute: it asks the feeds)."""
        with self.lock:
            at, found = self.doctor_cache
            if fresh or not found or time.time() - at > 60:
                found, _ = doc.doctor(self.cfg.get("_path"), offline=False, ask=System().ask)
                self.doctor_cache = (time.time(), found)
        return {"checked": self.doctor_cache[0], "findings": [f.to_dict() for f in found]}

    def fix(self, body):
        code, name, value = body.get("code"), body.get("name"), body.get("value")
        if code not in troubles.CATALOGUE:
            raise ValueError("no such problem")
        finding = next((f for f in (self.watch.monitor.last if self.watch else []) if f.code == code), None)
        if finding is None and body.get("summary"):
            from ..core.health import trouble
            finding = trouble(code, str(body["summary"]))
        if code == "clock.timezone":                 # needs root: through the helper
            zone = helper._zone({"zone": value})     # raises ValueError if it isn't one
            if not helper.available():
                raise ValueError(f"Set it at the machine: sudo timedatectl set-timezone {zone}")
            return {"ok": True, "request": helper.ask("set-timezone", {"zone": zone}), "said": "asked the root helper"}
        said = guide.answer(code, name, value, doc.Context(self.cfg.get("_path"), True), None, Machine(), finding)
        return {"ok": True, "said": said or "left as it was"}

    def repair(self, body):
        name = body.get("name")
        if name not in repair.REPAIRS:
            raise ValueError("no such repair")
        words, root, fn = repair.REPAIRS[name]
        if name in ("reopen-store", "trim-cache") and self.watch:
            from ..core.health import trouble
            code = {"reopen-store": "storage.failing", "trim-cache": "storage.low"}[name]
            said = self.watch.repair(trouble(code)) if name == "trim-cache" else None
            if name == "reopen-store":
                for p in list(self.places):
                    p.store.reopen()
                said = "reopened every logbook file"
            return {"ok": True, "said": said or "nothing needed doing"}
        if name == "restart-service":
            raise ValueError("use Restart on the control board's System page")
        if root:
            if name not in helper.ALLOWED:
                raise ValueError(f"{words}: do this at the machine (`sudo cloudwall doctor --fix`)")
            if not helper.available():
                raise ValueError(f"{words} needs root, and the root helper isn't installed: run `sudo cloudwall install`")
            return {"ok": True, "request": helper.ask(name), "said": "asked the root helper"}
        return {"ok": True, "said": fn(System(say=lambda *a: None), Machine()) or "nothing needed doing"}

    def list_backups(self):
        folder = backups.default_folder(self.cfg)
        items = sorted(folder.glob("cloudwall-*.tar.gz"), reverse=True) if folder.is_dir() else []
        return {"folder": str(folder), "backups": [{"name": p.name, "size": p.stat().st_size, "made": p.stat().st_mtime}
                                                   for p in items]}

    def download_backup(self, name):
        if not re.fullmatch(r"cloudwall-[A-Za-z0-9._-]+\.tar\.gz", name):
            return None
        p = backups.default_folder(self.cfg) / name
        return ("file", p.read_bytes(), "application/gzip", name) if p.is_file() else None

    def types_seen(self):
        """The aircraft types every place's logbook has seen, as `cloudwall types` gives them, as a file."""
        from ..operate import fleet
        got = fleet.export([(p.name, p.store.query(fleet.ROWS)) for p in list(self.places)])
        return ("file", (json.dumps(got, indent=1, ensure_ascii=False) + "\n").encode(), "application/json",
                f"cloudwall-types-{time.strftime('%Y-%m-%d')}.json")

    def private_link(self, body):
        action = body.get("action")
        if action == "new":
            key = keys.new_key()
            config.write_setting(self._settings_file(), "server", "key", key)
            return {"ok": True, "key": key, "said": "A new private link is saved. Restart CloudWall, then open the new link on each screen.",
                    "restart": True}
        if action == "off":
            config.write_setting(self._settings_file(), "server", "key", "")
            return {"ok": True, "said": "The private link is taken away (after a restart CloudWall is open to whoever can reach it).",
                    "restart": True}
        if action == "show":
            return {"ok": True, "key": self.cfg["server"]["key"] or None}
        raise ValueError("new, off or show")

