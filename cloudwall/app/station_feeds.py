"""What a station fetches for its wall from your home address, where the networks know you as a
feeder: the feeds the wall wants through it (sent back every few seconds), and the feed check
(gather/feedcheck.py) when the board asks for one. Only the networks' own read addresses are ever
fetched (reference/aggregators.asked_by_station), so nothing a wall names can reach into the home
network or anywhere else."""
import json
import logging
import threading
import time
from pathlib import Path

from ..core.http import get_json
from ..gather import feedcheck, feeds
from ..reference import aggregators

log = logging.getLogger("cloudwall.station")
LEAST_EVERY_S = 2           # however often the wall asks, a feed is fetched no oftener than this
MOST_URLS = 20
MOST_ROUNDS, LEAST_GAP_S = 10, 5


def decoder_reader(station):
    """A function reading this station's own decoder (its aircraft.json), wherever sense found it."""
    def read():
        where = ((station.facts() or {}).get("decoder") or {}).get("where")
        if not where:
            raise ValueError("no decoder was found on this station")
        if str(where).startswith("http"):
            return get_json(f"{where}/aircraft.json", timeout=5)
        return json.loads(Path(where, "aircraft.json").read_text())
    return read


class StationFeeds:
    def __init__(self, conf, post, decoder=None, asker=None, clock=time.time, start=None):
        self.conf, self.post, self.decoder, self.clock = conf, post, decoder, clock
        self.asker = asker or (lambda url, headers=None: feedcheck.ask(url, headers))
        self.start = start or (lambda fn, name: threading.Thread(target=fn, daemon=True, name=name).start())
        self.lock = threading.Lock()
        self.urls, self.every = [], 5.0
        self.next_at = {}           # address -> when it may be fetched again
        self.check = None           # what's said of the latest check: {"id", "round", "of", "result" or "error"}
        self.done = set()           # the checks already taken
        self.error = None
        self.fetching = False
        self.on_check = None        # called when a check ends (the reporter reports at once)

    def take(self, wanted):
        """The wall's wishes, from a report's answer: {"fetch": {"urls", "every"}, "check": job}."""
        wanted = wanted if isinstance(wanted, dict) else {}
        fetch = wanted.get("fetch") if isinstance(wanted.get("fetch"), dict) else {}
        urls = [u for u in fetch.get("urls") or [] if isinstance(u, str) and aggregators.asked_by_station(u)][:MOST_URLS]
        try:
            every = max(LEAST_EVERY_S, float(fetch.get("every") or 5))
        except (TypeError, ValueError):
            every = 5.0
        with self.lock:
            self.urls, self.every = urls, every
            begin = urls and not self.fetching
            self.fetching = self.fetching or bool(urls)
        if begin:
            self.start(self.run_fetching, "fetch-feeds")
        job = wanted.get("check")
        if isinstance(job, dict) and job.get("id") and job["id"] not in self.done:
            self.done.add(job["id"])
            self.start(lambda: self.run_check(job), "feed-check")

    def said(self):
        """For the next report (its applied["feeds"]): that this station fetches feeds, and the check."""
        with self.lock:
            return {"fetching": len(self.urls), "check": dict(self.check) if self.check else None, "error": self.error}

    # -- the feeds the wall wants through this station --
    def fetch_once(self):
        now = self.clock()
        with self.lock:
            urls, every = list(self.urls), self.every
        answers = {}
        for url in urls:
            if now < self.next_at.get(url, 0):
                continue
            status, headers, doc, _ = self.asker(url, None)
            agg, allow = aggregators.by_url(url), feeds.allowance(headers)
            gap = max(every, agg.gap_s if agg else 0, feeds.gap_for(allow))
            if status == 429:
                try:
                    gap = max(gap, int(headers.get("retry-after") or 0) or (allow or {}).get("reset_s") or feeds.LIMITED_REST_S)
                except (TypeError, ValueError):
                    gap = max(gap, feeds.LIMITED_REST_S)
            elif status in (401, 403):
                gap = max(gap, feeds.REFUSED_REST_S)
            self.next_at[url] = now + gap
            if isinstance(status, int):     # a network error isn't an answer: the wall falls back on its own
                answers[url] = {"at": now, "status": status, "allowance": allow, "doc": doc if status == 200 else None}
        if answers:
            self.post(f"{self.conf['wall']}/api/stations/{self.conf['id']}/feeds", {"answers": answers}, timeout=15,
                      headers={"Authorization": f"Bearer {self.conf['key']}"})
        return answers

    def run_fetching(self):
        while True:
            try:
                self.fetch_once()
                if self.error:
                    log.info("sending feeds to the wall again")
                self.error = None
            except Exception as e:
                if str(e) != self.error:
                    log.warning("couldn't send the feeds the wall asked for: %s", e)
                self.error = str(e)
            with self.lock:
                wait = self.every if self.urls else 10
            time.sleep(wait)

    # -- the feed check --
    def run_check(self, job):
        try:
            job = dict(job, rounds=min(int(job.get("rounds") or feedcheck.ROUNDS), MOST_ROUNDS),
                       gap=max(float(job.get("gap") or feedcheck.GAP_S), LEAST_GAP_S))
        except (TypeError, ValueError):
            job = dict(job, rounds=feedcheck.ROUNDS, gap=feedcheck.GAP_S)

        def progress(r, n):
            with self.lock:
                self.check = {"id": job["id"], "round": r + 1, "of": n}
        log.info("checking the feeds for the wall (%s)", job["id"])
        try:
            got = feedcheck.run(job, local=self.decoder, asker=self.asker, progress=progress,
                                allowed=aggregators.asked_by_station)
            said = {"id": job["id"], "round": got["rounds"], "of": got["rounds"], "result": got}
        except Exception as e:
            log.exception("the feed check failed")
            said = {"id": job["id"], "error": f"the check failed on the station: {e}"}
        with self.lock:
            self.check = said
        if self.on_check:
            self.on_check()
