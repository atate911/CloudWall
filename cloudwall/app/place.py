"""A place fetches only while a screen shows it; what isn't particular to one is fetched once (gather/shared.py)."""
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

from ..gather import area, contrails, demo, explain, feeds, outlook, tfr, weather, weather_words
from ..reference import about, aircraft, airports, placing, seats
from ..core import config, files, geo
from ..core.activity import Activity
from ..gather.enrich import Enricher
from ..gather.shared import Shared
from ..memory.store import PLACE_KINDS
from ..picture import atc, look, viewer
from ..picture.tracker import Tracker

log = logging.getLogger("cloudwall")
OWN_DOWN_S = 60             # no screen open: your receiver, once it fails, asked again this often


class Place:
    def __init__(self, cfg, store, source, shared=None, demo=False, named=False):
        self.cfg, self.store, self.source, self.demo = cfg, store, source, demo
        self.id, self.name = cfg["place"]["id"], cfg["place"]["name"]
        self.tag = f"{self.name}: " if named else ""        # log prefix
        self.shared = shared or Shared(Enricher(store, demo=source if demo else None))
        self.tracker = Tracker(cfg, store, self.shared.enricher)
        trk = cfg["tracking"]
        # no screen: "pause" asks only your receiver; "log" also polls the public feed slowly, unbilled, no weather
        self.when_idle = str(trk.get("when_idle", "pause")).lower()
        self.activity = Activity(int(trk.get("idle_after_seconds", 90)))
        if demo:
            self.activity.idle = lambda: False      # demo traffic costs nothing
        self.stopped = threading.Event()
        self.threads = []
        self.restarts = []                          # times a thread tripped and restarted
        self.added = False                          # set up from a screen, not the config file
        self.moved = None                           # where take_logbook set its logbook's earlier history aside
        self.unmoved = None                         # or why it couldn't
        self.weather = None
        self.weather_full = None    # the Weather tab's
        self.tfrs = []
        self.heard = []             # military aircraft heard, with no position
        self.contrails = None
        self.airports = None
        self.temps = None

    def summary(self):
        ap = self.cfg["airport"]
        return {"id": self.id, "name": self.name, "icao": ap["icao"], "iata": ap["iata"], "city": ap.get("city"),
                "zip": self.cfg["home"].get("zip"), "added": self.added,
                # enough for a screen's own location to match a place
                "lat": round(self.cfg["home"]["lat"], 3), "lon": round(self.cfg["home"]["lon"], 3)}

    def state(self, pin=None, range_nm=0, square=False, reach=1.0, at=None, was=None, best=None, first=None, travelling=None,
              show=None):
        """pin: the flight this screen follows. range_nm, square, reach: how far its radar or map looks.
        at: where the screen is (viewer.point), was: what it last showed overhead, best: the place that
        watches there best (viewer.best), first: what it shows first of what can be seen (look.order),
        travelling: the way the screen is moving (look.course), used while measured from it; show: the
        one its Look up shows."""
        self.activity.touch()
        self.tracker.want_range(range_nm, square, reach)
        self.tracker.want_pin(pin)
        live = getattr(self.shared.enricher, "live", None)
        w = self.weather and dict(self.weather, stale=weather.is_stale(self.weather.get("time")))
        seen = None
        if at:
            seen = viewer.observer(self.cfg, self.name, at, best.name if best and best is not self else None)
            seen["place"] = best and best.id
        mine = at if seen and seen["from"] == "you" else None
        snap = self.tracker.snapshot(pin, mine, was, show)
        # past the radius too: a jet 20 nm off at 35,000 ft is 15° up
        seeable = look.order(snap["aircraft"] + snap["beyond"], self.tracker.home.get("elevation_ft", 0), first,
                             travelling if mine else None)
        if show:
            self.tracker.want_look([show] + [s["hex"] for s in seeable])
        return dict(snap, look=seeable, observer=seen, place=self.id, following=False, weather=w, heard=self.heard, tfrs=self.restrictions(),
                    contrails={k: v for k, v in self.contrails.items() if k != "levels"} if self.contrails else None,
                    live_routes=live.status() if live else None)

    def weather_report(self):
        self.activity.touch()
        full = self.weather_full or {}
        stale = weather.is_stale((full.get("now") or {}).get("time")) if full else None
        out = dict(full, stale=stale, contrails=self.contrails, tfrs=self.restrictions())
        if full.get("now"):
            # here: the landing direction is the tracker's, the runways and time zone the place's
            ap, flow = self.cfg["airport"], self.tracker.flow
            winds = weather_words.runway_winds(full["now"].get("wind"), ap.get("runways"))
            out.update(headline=weather_words.headline(full, ap.get("runways"), flow, ap.get("tz"), ap.get("iata") or ap["icao"]),
                       notes=weather_words.notes(full), landing=flow, runway_winds=winds,
                       runway_words=weather_words.runway_words(full["now"].get("wind"), winds, flow),
                       flow={"seen": weather_words.flow_seen(self.tracker.flow_log), "ahead": weather_words.flow_ahead(full, ap.get("runways"), flow)},
                       pressure=weather_words.pressure(full.get("history")))
        ex = self.cfg["extras"]
        out["airports"] = self.airports if ex["airports"] else None
        out["temps"] = self.temps if ex["forecast_temps"] else None
        return out

    def restrictions(self):
        """As of now, not as of the last fetch: ended ones gone, each one's state and words worked out again."""
        return tfr.current(self.tfrs, tz=self.cfg["airport"].get("tz"))

    def explain(self, text):
        self.activity.touch()
        return explain.explain(text, self.cfg["airport"].get("tz"))

    def airport_weather(self, icao):
        self.activity.touch()
        ap = self.cfg["airport"]
        near = {a["icao"]: a for a in self.airports or []}
        if icao != ap["icao"] and icao not in near:
            return None
        if icao == ap["icao"]:
            return self.weather_full or {}
        if self.demo:
            return weather.demo(icao, near[icao]["name"])[1]
        return self.shared.weather(icao)[1] or {}

    def heatmap(self):
        return self.tracker.heatmap()

    def logbook(self):
        lb = self.tracker.logbook
        book = self.store.logbook(lb.day(time.time()), lb.tz)
        for row in book["types"] + book["types_today"] + book["recent"]:
            row.update(aircraft.shape(row.get("type")))
        return book

    def flyovers(self, before=None, before_id=None, limit=50):
        rows, more = self.store.flyovers(before, before_id, limit)
        for row in rows:
            row.update(aircraft.shape(row.get("type")))
        return {"flyovers": rows, "more": more}

    def about_type(self, type_code, hexid=None):
        e = about.entry(type_code) or {}
        return dict(aircraft.shape(type_code), type=type_code,
                    name=e.get("name") or self.store.type_name(type_code), family=e.get("family"),
                    text=e.get("text", []), facts=e.get("facts", []), production=e.get("production"),
                    icon=aircraft.icon(type_code), cwt=aircraft.wake(type_code), seats=seats.seats(None, type_code),
                    seen=self.store.type_seen(type_code), airframe=self.store.airframe_seen(hexid) if hexid else None,
                    now=atc.describe(self.tracker.live(hexid), self.cfg["airport"]) if hexid else None)

    def stop(self):
        self.stopped.set()
        self.activity.touch()                       # wakes the poller if it's waiting for a screen
        self.tracker.flush_logbook()

    def retire(self):
        self.stop()

        def let_go():
            for t in self.threads:
                t.join(timeout=60)
            for close in (getattr(self.source, "close", None), self.store.close):
                if close:
                    try:
                        close()
                    except Exception as e:
                        log.warning("%sclosing up after removal: %s", self.tag, e)
        threading.Thread(target=let_go, daemon=True, name=f"retire-{self.id}").start()

    def _keep_going(self, loop):
        while not self.stopped.is_set():
            try:
                return loop()
            except Exception:
                log.exception("%s%s stopped on an unexpected error: starting it again", self.tag, loop.__name__.strip("_"))
                self.restarts.append(time.time())               # the health watcher counts these
                self.restarts[:] = self.restarts[-20:]
                self.stopped.wait(5)

    def _thread(self, loop, name):
        t = threading.Thread(target=self._keep_going, args=(loop,), daemon=True, name=f"{name}-{self.id}")
        self.threads.append(t)
        t.start()

    def start(self):
        self._thread(self._poll, "poll")
        ap = self.cfg["airport"]
        if self.demo:
            self.weather, self.weather_full = weather.demo(ap["icao"], ap.get("name") or ap.get("city") or ap["icao"])
            self.tfrs, self.contrails = tfr.demo(self.cfg["home"]), contrails.demo()
            self.temps = outlook.demo()
            self.airports = area.demo(ap, ap["icao"], self.cfg["extras"]["airports_radius_nm"])
            now = time.time()
            self.tracker.flow_log = [{"time": now - 30 * 3600, "dir": "west", "runways": "28L / 28R"},
                                     {"time": now - 14 * 3600, "dir": "east", "runways": "10L / 10R"},
                                     {"time": now - 5 * 3600, "dir": "west", "runways": "28L / 28R"}]
            self.heard = demo.demo_heard()
        else:
            self._thread(self._weather, "wx")
            self._thread(self._extras, "extras")

    def _poll(self):
        home, trk, activity, tracker = self.cfg["home"], self.cfg["tracking"], self.activity, self.tracker
        paused = False
        down = None                 # "paced" or "failing" while no positions come: logged as it changes
        while not self.stopped.is_set():
            self.beat = time.monotonic()        # the watcher's sign this loop still turns
            idle = activity.idle()
            # "pause": your own receiver is still asked (free), the public feeds aren't
            own_only = idle and self.when_idle == "pause"
            if own_only and not getattr(self.source, "has_own", False):
                if not paused:
                    log.info("%sno screen open: pausing data requests until one asks again", self.tag)
                    paused = True
                tracker.pause(True)
                activity.sleep(60)
                continue
            tracker.pause(False)
            if own_only != paused:
                log.info("%s%s", self.tag, "no screen open: asking only your receiver until one asks again" if own_only
                         else "screen open: asking the public feeds again")
                paused = own_only
            try:
                raw = self.source.fetch(home["lat"], home["lon"], tracker.fetch_radius(), own_only=True) if own_only \
                    else self.source.fetch(home["lat"], home["lon"], tracker.fetch_radius())
            except Exception as e:
                now_down = "paced" if getattr(e, "paced", False) else "failing"
                if now_down != down:
                    if now_down == "paced":
                        log.info("%sno fresh positions for now: %s", self.tag, e)
                    else:
                        log.warning("%sno position feed is answering (last error: %s)", self.tag, e)
                down = now_down
                tracker.failed(self.source.name, e)
            else:
                if down == "failing":
                    log.info("%sthe position feed is answering again", self.tag)
                down = None
                try:
                    tracker.update(raw, self.source.name, idle=idle, contrails=self.contrails)
                except Exception as e:      # CloudWall's own fault, not the feed's
                    log.exception("%sthe feed answered, but the board couldn't be worked out from it", self.tag)
                    tracker.failed(self.source.name, e)
            every = getattr(self.source, "every", None) or trk["poll_seconds"]
            tracker.every = every
            if self.demo:
                wait = 1
            elif own_only:      # a receiver switched off isn't asked every few seconds all night
                wait = max(trk["poll_seconds"], OWN_DOWN_S) if down else trk["poll_seconds"]
            else:
                wait = max(trk["poll_seconds"], 15) if idle else every
            activity.sleep(wait)

        tracker.flush_logbook()     # an update could still have been in flight at stop()

    def _weather(self):
        fetched = 0.0
        while not self.stopped.is_set():
            if not self.activity.idle() and time.time() - fetched > 300:
                try:
                    short, full = self.shared.weather(self.cfg["airport"]["icao"])
                    if short:
                        self.weather, self.weather_full = short, full
                    fetched = time.time()
                except Exception as e:
                    log.warning("%sweather fetch failed: %s", self.tag, e)
                    fetched = time.time() - 240          # try again in a minute
            time.sleep(5)

    def _extras(self):
        cfg, ex, shared = self.cfg, self.cfg["extras"], self.shared
        jobs = [  # (enabled, every s, name, attribute set, fetch)
            (ex["military"], 60, "military aircraft", "heard",
             lambda: feeds.heard_near(shared.military(ex["military_url"]), cfg["home"], ex["military_radius_nm"])),
            (ex["tfr"], 900, "flight restrictions", "tfrs", lambda: shared.restrictions(cfg["home"], ex["tfr_radius_nm"])),
            (ex["contrails"], 3600, "contrail forecast", "contrails",
             lambda: contrails.fetch(cfg["home"]["lat"], cfg["home"]["lon"])),
            (ex["airports"], 900, "airports around", "airports",
             lambda: shared.airports(cfg["airport"]["icao"], cfg["airport"]["lat"], cfg["airport"]["lon"], ex["airports_radius_nm"])),
            (ex["forecast_temps"], 3600, "temperature forecast", "temps", lambda: outlook.fetch(cfg["home"]["lat"], cfg["home"]["lon"])),
        ]
        due = [0.0] * len(jobs)
        while not self.stopped.is_set():
            for i, (on, every, name, field, fetch) in enumerate(jobs):
                if on and not self.activity.idle() and time.time() >= due[i]:
                    try:
                        setattr(self, field, fetch())
                        due[i] = time.time() + every
                    except Exception as e:
                        log.warning("%s%s fetch failed: %s", self.tag, name, e)
                        due[i] = time.time() + min(every, 120)
            time.sleep(5)


def _placeholder(home):
    return (home["lat"], home["lon"]) == (config.DEFAULTS["home"]["lat"], config.DEFAULTS["home"]["lon"])


def take_logbook(store, pc):
    """Claims store's logbook for the place pc as it starts. One claimed before over the tracking radius
    from pc's home, or at the example's placeholder, holds another place's history: the whole file is
    copied aside first (<name>-moved-<date>.db beside it) and the history cleared from it; with no flyovers
    in it, only its heatmap and claim are cleared. While pc's home is the placeholder, another claim is
    kept: the settings are unfinished or lost, not moved. Returns (the copy's path, or None; why it
    couldn't be set aside, or None)."""
    home, was, aside = pc["home"], store.claimed(), None
    if was and _placeholder(home):
        return None, None
    far = was and geo.haversine_nm(was["lat"], was["lon"], home["lat"], home["lon"])
    if was and store.path != ":memory:" and (_placeholder(was) or far > pc["tracking"]["radius_nm"]):
        if not store.count("1"):
            store.forget(PLACE_KINDS)
        else:
            p, stamp, n = Path(store.path), time.strftime("%Y%m%d"), 1
            aside = p.with_name(f"{p.stem}-moved-{stamp}{p.suffix or '.db'}")
            while aside.exists():
                n += 1
                aside = p.with_name(f"{p.stem}-moved-{stamp}-{n}{p.suffix or '.db'}")
            try:
                store.set_aside(str(aside))
            except (sqlite3.Error, OSError) as e:
                # left unclaimed, so the next start tries again
                why = (f"{pc['place']['name']}: its logbook {p} holds the history of a home {far:.0f} nm away and couldn't "
                       f"be set aside ({e}): this place's flyovers are added to it until it can")
                log.error("%s", why)
                return None, why
            log.warning("%s: its logbook %s held the history of a home %.0f nm away: set aside as %s, and a new one started",
                        pc["place"]["name"], p, far, aside)
    store.claim(home)
    return (str(aside) if aside else None), None


class Places:
    """The config file's places, then those set up from a screen (saved to saved_path, removable).
    elsewhere(id, home): is the logbook on disk under that id another place's? Such ids aren't reused."""
    LIMIT = 12

    def __init__(self, cfg, make, saved_path=None, elsewhere=None):
        self.cfg, self.make, self.saved_path = cfg, make, Path(saved_path) if saved_path else None
        self.elsewhere = elsewhere or (lambda pid, home: False)
        self.saved = config.Saved(cfg)
        self.lock = threading.Lock()
        self.roads = None           # roads.Roads: the temporary places around cars; set by main
        self.places = {}            # id -> Place, in order
        self.added = {}             # id -> its saved entry
        self.on_change = None

    def __iter__(self):
        return iter(list(self.places.values()))

    def __len__(self):
        return len(self.places)

    def __getitem__(self, pid):
        return self.places[pid]

    @property
    def first(self):
        return next(iter(self.places.values()))

    def get(self, pid):
        return self.places.get(pid)

    def kiosk(self):
        return self.places[placing.kiosk_place({"kiosk": self.saved.section("kiosk")}, [p.cfg for p in self])]

    def summaries(self):
        return [p.summary() for p in self]

    def add_config(self, pc):
        place = self.make(pc)
        self.places[place.id] = place
        return place

    def load_saved(self):
        if not self.saved_path or not self.saved_path.exists():
            return
        try:
            saved = json.loads(self.saved_path.read_text())
        except (OSError, ValueError) as e:
            log.warning("couldn't read %s: %s", self.saved_path, e)
            return
        if not isinstance(saved, list):
            log.warning("%s isn't a list of places: left alone", self.saved_path)
            return
        renumbered = False
        for e in saved:
            if not isinstance(e, dict):
                continue
            try:
                place = self.add(e, save=False, pid=e.get("id"))
                renumbered = renumbered or place.id != e.get("id")
            except ValueError as err:
                log.warning("saved place %s left out: %s", e.get("name"), err)
        if renumbered:      # an id missing, or one the config file took
            with self.lock:
                self._save()

    def add(self, e, save=True, pid=None):
        """e: {name, lat, lon, zip, airport ("auto" or ICAO)}; raises ValueError for the screen. pid: a
        saved place's id, kept since its logbook file and screens' choices are named by it."""
        with self.lock:
            if len(self.places) >= self.LIMIT:
                raise ValueError(f"CloudWall watches up to {self.LIMIT} places: remove one first")
            home, ap = placing.entry(e, "That place")
            if str(ap.get("icao", "auto")).lower() != "auto" and not airports.lookup(ap["icao"]):
                raise ValueError(f"{ap['icao'].upper()} isn't an airport CloudWall knows")
            if not (isinstance(pid, str) and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", pid) and pid not in self.places):
                # skip ids whose leftover logbook is another place's
                pid = placing.unique_id(home["name"], self.places, lambda i: self.elsewhere(i, home))
            place = self.make(placing.place_config(self.cfg, pid, home, ap))
            place.added = True
            entry = {"id": pid, "name": home["name"], "lat": home["lat"], "lon": home["lon"], "zip": home.get("zip"),
                     "airport": "auto" if str(ap.get("icao", "auto")).lower() == "auto" else ap["icao"].upper()}
            if save:
                try:
                    self._save({**self.added, pid: entry})
                except OSError as err:
                    place.retire()
                    raise _unsaved(err) from None
            self.places[pid] = place
            self.added[pid] = entry
        place.start()
        log.info("place %s added: %s, airport %s", pid, place.name, place.cfg["airport"]["icao"])
        if self.on_change:
            self.on_change()
        return place

    def remove(self, pid):
        """Its logbook stays on disk."""
        with self.lock:
            if pid not in self.added:
                raise ValueError("Only places set up from a screen can be removed here; the config file's stay")
            try:
                self._save({k: v for k, v in self.added.items() if k != pid})
            except OSError as err:
                raise _unsaved(err) from None
            place = self.places.pop(pid)
            del self.added[pid]
        place.retire()          # safe: the first place, whose store others share, can't be removed
        log.info("place %s removed", pid)
        if self.on_change:
            self.on_change()

    def _save(self, added=None):
        if not self.saved_path:
            return
        files.write_whole(self.saved_path, json.dumps(list((self.added if added is None else added).values()), indent=1))


def _unsaved(e):
    return ValueError(f"Couldn't save the list of places ({e.strerror or e}): nothing changed.")


class AnyActivity:

    def __init__(self, places):
        self.places = places

    def idle(self):
        return all(p.activity.idle() for p in [*self.places, *(self.places.roads or ())])
