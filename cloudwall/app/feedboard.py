"""The control board's Feeds page, worked out here: every network a receiver can share with, which of
them yours sends to and how each would be asked; the feed check (gather/feedcheck.py), run by your
receiver's station from your home address and by this server from its own, and the order it
recommends; and what the station fetches for this wall (gather/feeds.Relay)."""
import logging
import threading
import time
from urllib.parse import urlsplit

from ..core import config
from ..core.http import get_json
from ..gather import feedcheck, feeds
from ..reference import aggregators

log = logging.getLogger("cloudwall.feedboard")
PICKUP_S = 90               # a station that hasn't taken the check by then won't
SPARE_S = 120               # beyond its rounds, the longest a check may take
DECODERS = ("readsb", "dump1090-fa", "dump1090-mutability")


def access_said(a, fed=None, keyed=False):
    """Who may read a network, in words, as it stands for you."""
    if a.access == aggregators.OPEN:
        return "Open to anyone" + (": your key raises its limit" if keyed else "")
    if a.access == aggregators.FEEDERS:
        if keyed:
            return "Open to its feeders: your key lets this server ask it directly"
        return "Open only to its feeders" + (": your receiver feeds it, so your station can ask it for this wall" if fed
                                             else ": your receiver doesn't feed it" if fed is False and a.feeds else "")
    if a.access == aggregators.KEY:
        return "Needs a key" + (": yours is set" if keyed else ", free for the asking")
    return {aggregators.PAID: "Paid only", aggregators.CLOSED: "Shut down"}.get(a.access, "Nothing a wall can read")


def limits_said(a, keyed=False):
    if a.access not in aggregators.READABLE:
        return ""
    if keyed and a.key_gives:
        return a.key_gives
    bits = []
    if a.per_day:
        bits.append(f"{a.per_day:,} requests a day for each address without a key")
    if a.gap_s == 1:
        bits.append("one request a second")
    elif a.gap_s:
        bits.append(f"one request every {a.gap_s:.0f} s at most")
    return "; ".join(bits).capitalize() if bits else "No limit published"


class FeedBoard:
    def __init__(self, admin, relay=None, clock=time.time, start=None):
        self.admin, self.relay, self.clock = admin, relay, clock
        self.start_thread = start or (lambda fn: threading.Thread(target=fn, daemon=True, name="feed-check").start())
        self.lock = threading.Lock()
        self.check = None

    # -- which station, and what it feeds --
    def home_station(self):
        """The joined station with the ADS-B decoder: the one that feeds the networks, from your home address."""
        for st in (self.admin.stations.all() if self.admin.stations else []):
            f = st.get("facts") or {}
            if f.get("decoder") or any(u in (f.get("units") or {}) for u in DECODERS):
                return st
        return None

    @staticmethod
    def fed(st):
        """{aggregator id: connected (True, False, or None where it can't be seen)} for the networks
        the station's decoder sends to, and the feeders' own programs (piaware, fr24feed)."""
        seen = {}
        f = (st or {}).get("facts") or {}
        for s in f.get("sharing") or []:
            agg = aggregators.BY_FEED.get(s.get("host"))
            if agg and s.get("kind") == "feed":
                seen.setdefault(agg.id, []).append(s.get("connected"))
        for name, fd in (f.get("feeders") or {}).items():
            if name in aggregators.BY_ID:
                seen.setdefault(name, []).append((fd or {}).get("connected"))
        return {k: True if True in v else False if False in v else None for k, v in seen.items()}

    def _source(self):
        return self.admin.saved().get("source") or {}

    def _keyed(self):
        src = self._source()
        return {a.id for a in aggregators.CATALOGUE if a.key_setting and src.get(a.key_setting)}

    def _public(self):
        src = self._source()
        urls = list(src.get("urls") or [])
        return urls[1:] if src.get("merge") and len(urls) > 1 else [u for u in urls if not feeds.is_own(u)]

    # -- the station's side --
    def desired(self, sid):
        """What the station fetches for this wall, in its report's answer: the addresses wanted through
        it, and the check asked of it."""
        home = self.home_station()
        if not home or home["id"] != sid:
            return {}
        out = {}
        if self.relay is not None:
            urls = [u for u in self.relay.wanted_now() if aggregators.asked_by_station(u)]
            if urls:
                out["fetch"] = {"urls": urls, "every": self.admin.cfg["tracking"]["poll_seconds"]}
        with self.lock:
            c = self.check
            if c and c["station"] == sid and c["home"] is None and not c["home_error"]:
                out["check"] = c["job"]
        return out

    def took(self, sid, applied):
        """A station's report: what it says of the check asked of it."""
        said = ((applied or {}).get("feeds") or {}).get("check")
        with self.lock:
            c = self.check
            if not c or c["station"] != sid or not isinstance(said, dict) or said.get("id") != c["id"]:
                return
            c["home_seen"] = self.clock()
            c["home_progress"] = [said.get("round"), said.get("of")]
            if said.get("error"):
                c["home_error"] = str(said["error"])[:300]
            if isinstance(said.get("result"), dict):
                c["home"] = said["result"]
            self._judge()

    def answers(self, sid, body):
        """The answers a station fetched for this wall."""
        home = self.home_station()
        if self.relay is None or not home or home["id"] != sid:
            raise ValueError("this station isn't the one asked to fetch feeds for this wall")
        self.relay.put(sid, body.get("answers"))
        return {"ok": True}

    # -- the check --
    def start(self):
        now = self.clock()
        with self.lock:
            if self.check and self.check["state"] == "running" and now - self.check["started"] < self._longest():
                raise ValueError("A check is already running: it takes about a minute")
        place = self.admin.places.first
        home_cfg, radius = place.cfg["home"], place.cfg["tracking"]["radius_nm"]
        job = {"id": f"fc-{int(now)}", "lat": round(home_cfg["lat"], 4), "lon": round(home_cfg["lon"], 4), "radius": int(radius),
               "rounds": feedcheck.ROUNDS, "gap": feedcheck.GAP_S,
               "feeds": [{"id": a.id, "url": a.url} for a in aggregators.CATALOGUE if a.url and a.access in aggregators.READABLE],
               "me": [{"id": a.id, "url": a.me} for a in aggregators.CATALOGUE if a.me]}
        st = self.home_station()
        with self.lock:
            self.check = {"id": job["id"], "job": job, "started": now, "finished": None, "state": "running",
                          "station": st["id"] if st else None, "station_name": st["name"] if st else None,
                          "home": None, "here": None, "home_seen": None, "home_progress": None, "here_progress": None,
                          "home_error": None if st else "no station of yours reports to this CloudWall, so nothing was asked from your home address",
                          "here_error": None, "judged": None}
        self.start_thread(lambda: self._run_here(job))
        return {"ok": True, "check": self.view(), "said": "Checking the feeds: about a minute"}

    def _run_here(self, job):
        """This server's own check, with the keys set here and any feed of your own in the list."""
        src = self._source()
        keyed = {a.host: {a.key_header: src[a.key_setting]} for a in aggregators.CATALOGUE
                 if a.url and a.key_setting and src.get(a.key_setting)}
        mine = dict(job, feeds=[dict(f, headers=keyed.get(aggregators.BY_ID[f["id"]].host)) for f in job["feeds"]]
                    + [{"id": urlsplit(u).hostname or u, "url": u} for u in self._public() if not aggregators.by_url(u)])
        urls = src.get("urls") or []
        rx = urls[0] if src.get("merge") and urls and feeds.is_own(urls[0]) else None

        def progress(r, n):
            with self.lock:
                if self.check and self.check["id"] == job["id"]:
                    self.check["here_progress"] = [r + 1, n]
        try:
            got = feedcheck.run(mine, local=(lambda: get_json(rx, timeout=6)) if rx else None, progress=progress)
        except Exception as e:
            log.exception("the feed check failed")
            got, error = None, f"the check failed here: {e}"
        else:
            error = None
        with self.lock:
            if self.check and self.check["id"] == job["id"]:
                self.check["here"], self.check["here_error"] = got, error
                self._judge()

    def _longest(self):
        return feedcheck.ROUNDS * feedcheck.GAP_S + SPARE_S

    def _judge(self):
        """Under the lock: once both sides are in (or given up on), the judgement."""
        c, now = self.check, self.clock()
        if c["home"] is None and not c["home_error"]:
            if c["home_seen"] is None and now - c["started"] > PICKUP_S:
                c["home_error"] = (f"{c['station_name']} didn't take the check within {PICKUP_S} s: it may be offline, or "
                                   "running an older CloudWall (run `sudo cloudwall upgrade` on the receiver)")
            elif now - c["started"] > self._longest() + PICKUP_S:
                c["home_error"] = f"{c['station_name']} didn't finish the check"
        if c["here"] is None and not c["here_error"] and now - c["started"] > self._longest() + PICKUP_S:
            c["here_error"] = "this server's check didn't finish"
        if c["judged"] is None and (c["home"] is not None or c["home_error"]) and (c["here"] is not None or c["here_error"]):
            c["judged"] = feedcheck.judge(c["home"], c["here"], fed=self.fed(self.home_station()), keyed=self._keyed(),
                                          poll_s=self.admin.cfg["tracking"]["poll_seconds"],
                                          station=c["station"] is not None and c["home"] is not None, listed=self._public())
            c["state"], c["finished"] = "done", now

    def view(self):
        """The check as the board shows it, or None before the first."""
        with self.lock:
            c = self.check
            if not c:
                return None
            if c["state"] == "running":
                self._judge()
            return {k: c[k] for k in ("id", "state", "started", "finished", "station_name", "home_progress", "here_progress",
                                      "home_error", "here_error", "judged")}

    def use(self):
        """Put the check's recommended order in [source] urls, after your receiver, and how to ask them."""
        with self.lock:
            judged = (self.check or {}).get("judged")
        if not judged or not judged["order"]:
            raise ValueError("Run the check first: there is no recommended order yet")
        src = self._source()
        urls = list(src.get("urls") or [])
        mine = [urls[0]] if src.get("merge") and urls and feeds.is_own(urls[0]) else []
        path = self.admin._settings_file()
        config.write_setting(path, "source", "urls", mine + judged["order"])
        if any(r["how"] == "station" for r in judged["rows"] if r["url"] in judged["order"]):
            config.write_setting(path, "source", "via_station", judged["via_station"])
        return {"ok": True, "restart": True,
                "said": "The recommended order is saved. Restart CloudWall for it to take effect."}

    # -- the page --
    def _states(self):
        """{address: what it's doing now} from the first place's running feeds."""
        out = {}
        try:
            parts = getattr(self.admin.places.first.source, "parts", {}) or {}
        except StopIteration:
            return out
        for label, f in parts.items():
            if not f or not getattr(f, "state", None):
                continue
            for i, (url, st) in enumerate(f.state.items()):
                now = self.clock()
                if i == f.current and st.get("ok_at") and now - st["ok_at"] < 120:
                    said = "in use" + (", through your station" if st.get("via") == "station" else "")
                    kind = "ok"
                elif st.get("refused"):
                    said, kind = st.get("why") or f"refused (HTTP {st['refused']})", "fail"
                elif st.get("rest_until", 0) > now:
                    said, kind = st.get("why") or "resting", "idle"
                elif st.get("error"):
                    said, kind = f"not answering: {st['error']}", "fail"
                else:
                    said, kind = "standing by: used if the one before it stops", "idle"
                allow = st.get("allowance")
                if allow and allow.get("limit"):
                    said += f" ({allow['remaining']:,} of its {allow['limit']:,} requests left today)"
                out[url] = {"kind": kind, "said": said, "label": label}
        return out

    def page(self):
        src = self._source()
        home = self.home_station()
        fed, keyed, listed = self.fed(home), self._keyed(), list(src.get("urls") or [])
        via = src.get("via_station") or "auto"
        states = self._states()
        rows = []
        for a in aggregators.CATALOGUE:
            key = a.id in keyed or aggregators.FED_BY.get(a.id) in keyed
            feeding = fed.get(aggregators.FED_BY.get(a.id, a.id))
            through = bool(self.relay) and a.url and not key and (via == "all" or (via == "auto" and a.access == aggregators.FEEDERS))
            rows.append({
                "id": a.id, "name": a.name, "site": a.site, "about": a.about, "terms": a.terms, "url": a.url or None,
                "access": a.access, "readable": a.access in aggregators.READABLE, "fed": feeding,
                "access_said": access_said(a, feeding, key), "limits_said": limits_said(a, key),
                "key": {"setting": f"source.{a.key_setting}", "set": key, "page": a.key_page, "gives": a.key_gives}
                if a.key_setting else None,
                "asked": None if not a.url else "this server" if not through else "your station" if home
                else "this server, as no station of yours reports here to ask from your home address",
                "listed": listed.index(a.url) if a.url in listed else None,
                "state": states.get(a.url)})
        rank = {access: i for i, access in enumerate(aggregators.READABLE)}
        rows.sort(key=lambda r: (rank.get(r["access"], 9), r["listed"] is None, r["fed"] is None, r["name"].lower()))
        station = None
        if home:
            ready = "feeds" in (home.get("applied") or {})
            station = {"id": home["id"], "name": home["name"], "seen": home.get("seen"), "ready": ready,
                       "feeds": sorted(k for k, v in fed.items() if v), "feeds_off": sorted(k for k, v in fed.items() if v is False),
                       "said": f"{home['name']} feeds {sum(1 for v in fed.values() if v)} of these networks"
                               + ("" if ready else "; it runs an older CloudWall, so it can't check or fetch feeds yet: "
                                                   "run `sudo cloudwall upgrade` on the receiver")}
        closed = [r["name"] for r in rows if r["access"] == aggregators.CLOSED and r["fed"] is not None]
        return {"rows": rows, "station": station, "via_station": via, "merge": bool(src.get("merge")),
                "states": {u: s for u, s in states.items() if not aggregators.by_url(u)},
                "check": self.view(),
                "notes": [f"Your receiver still sends to {n}, which has shut down: take it out of your feeder's settings." for n in closed]}
