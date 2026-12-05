"""Position feeds: readsb-style JSON read with failover (Feeds) or together with your own
receiver (Merged), into CloudWall's aircraft shape (normalise); and the military feed's
aircraft heard with no position."""
import ipaddress
import logging
import math
import re
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as WaitedTooLong
from urllib.parse import urlparse

from ..core.geo import haversine_nm
from ..core.http import get_json, get_json_headers
from ..reference import aggregators

log = logging.getLogger("cloudwall.feeds")
MAIN_RETRY_S = 300          # on a standby, the first feed is tried again this often
REFUSED_REST_S = 900        # a feed that refused this machine isn't asked again for this long
LIMITED_REST_S = 600        # nor one that said too many requests without saying how long to wait
RESERVE = 0.05              # of a counted allowance, kept back for the feed check and the unexpected
RELAY_FRESH_S = 30          # a station's answer older than this is no answer
LAST_HELD_S = 600           # while every feed is spacing its requests out, the last answer stands this long


def formatted(url, lat, lon, radius_nm):
    return url.format(lat=f"{lat:.4f}", lon=f"{lon:.4f}", radius=int(radius_nm))


def is_own(url):
    """Is this address your own receiver (at home or through the tunnel), not a network's?"""
    host = urlparse(url or "").hostname or ""
    if host == "localhost" or host.endswith((".local", ".lan", ".home")) or "." not in host:
        return True
    try:
        return ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def allowance(headers):
    """The requests a feed allows, as its answer's headers say (adsb.lol's x-ratelimit-*, or the IETF
    RateLimit-* draft): {"limit", "remaining", "reset_s"}, or None when they say nothing."""
    h = {str(k).lower(): str(v) for k, v in (headers or {}).items()}

    def first(*names):
        for n in names:
            m = re.match(r"\s*(\d+)", h.get(n, ""))
            if m:
                return int(m.group(1))
        return None
    limit, left = first("x-ratelimit-limit", "ratelimit-limit"), first("x-ratelimit-remaining", "ratelimit-remaining")
    if limit is None or left is None:
        return None
    reset = first("x-ratelimit-reset", "ratelimit-reset")
    if reset is not None and reset > 10 ** 9:              # a time, not a wait
        reset = max(0, reset - int(time.time()))
    return {"limit": limit, "remaining": left, "reset_s": reset}


def gap_for(allow):
    """The least time between asks that makes a counted allowance last until it renews (0: no count)."""
    if not allow or not allow.get("reset_s"):
        return 0
    left = allow["remaining"] - max(5, int(allow["limit"] * RESERVE))
    return allow["reset_s"] if left <= 0 else allow["reset_s"] / left


def refusal(e, host):
    """How long to leave a feed alone after an HTTP refusal, and why, in words: (seconds, words) or
    (0, None) for an error that isn't a refusal."""
    agg = aggregators.BY_API.get(host)
    if e.code == 429:
        wait = None
        try:
            wait = int((e.headers or {}).get("Retry-After") or 0) or None
        except (TypeError, ValueError):
            pass
        allow = allowance(e.headers or {})
        wait = wait or (allow or {}).get("reset_s") or LIMITED_REST_S
        return wait, "it says too many requests: left alone until its allowance renews"
    if e.code in (401, 403):
        if agg and agg.access == aggregators.FEEDERS:
            return REFUSED_REST_S, "it answers only the addresses that feed it"
        return REFUSED_REST_S, "it refused this machine"
    return 0, None


def ask(url, headers=None):
    """One feed's answer: (its document, the allowance its headers report, or None). HTTP errors raise."""
    doc, got = get_json_headers(url, timeout=8, headers=headers)
    return doc, allowance(got)


class Resting(Exception):
    """A feed left unasked this time: after a refusal, or (paced) to make its allowance last."""

    def __init__(self, said, paced=False):
        super().__init__(said)
        self.paced = paced


class Relay:
    """Feeds your receiver's station fetches for this CloudWall, from your home address, where the
    networks that answer only their feeders know you. A feed asks for an address (want), the station
    is told the addresses wanted in its next report's answer, fetches each and sends what it got
    (put), and the feed reads the latest (get). `through(host)`: is that network asked this way?"""
    WANT_S = 90                 # an address not wanted for this long is no longer fetched

    def __init__(self, mode="auto", clock=time.time):
        self.mode = mode        # "auto": the networks open only to feeders; "all": every network; "off"
        self.clock = clock
        self.lock = threading.Lock()
        self.wanted = {}        # address -> when last wanted
        self.answers = {}       # address -> (when fetched, status, allowance, document)
        self.station = None     # the station whose answers these are, and when it last sent: (id, time)

    def through(self, host):
        if self.mode == "off" or not host or is_own(f"https://{host}/"):
            return False
        agg = aggregators.BY_API.get(host)
        return self.mode == "all" or bool(agg and agg.access == aggregators.FEEDERS)

    def want(self, url):
        with self.lock:
            self.wanted[url] = self.clock()

    def wanted_now(self):
        now = self.clock()
        with self.lock:
            self.wanted = {u: t for u, t in self.wanted.items() if now - t < self.WANT_S}
            return sorted(self.wanted)

    def put(self, station_id, answers):
        """A station's answers: {address: {"at", "status", "allowance", "doc"}}. Only those wanted are kept."""
        now = self.clock()
        with self.lock:
            self.station = (station_id, now)
            for url, a in (answers or {}).items():
                if url in self.wanted and isinstance(a, dict) and isinstance(a.get("status"), int):
                    at = a.get("at") if isinstance(a.get("at"), (int, float)) else now
                    self.answers[url] = (min(at, now), a["status"], a.get("allowance"), a.get("doc"))

    def get(self, url, now=None):
        """(status, allowance, document) of the station's latest answer for url, if fresh; else None."""
        now = self.clock() if now is None else now
        with self.lock:
            got = self.answers.get(url)
        if not got or now - got[0] > RELAY_FRESH_S:
            return None
        return got[1:]


# readsb's names for what it heard -> CloudWall's, in three groups; each group is null when none was sent
AIR = (("ias", "ias"), ("tas", "tas"), ("mach", "mach"), ("wd", "wind_dir"), ("ws", "wind_kt"), ("oat", "oat_c"),
       ("tat", "tat_c"), ("roll", "roll"), ("track_rate", "turn_rate"), ("mag_heading", "heading_mag"),
       ("true_heading", "heading"), ("nav_heading", "heading_sel"), ("nav_qnh", "qnh_hpa"), ("nav_altitude_fms", "fms_alt"))
TRANSPONDER = (("version", "version"), ("nic", "nic"), ("rc", "rc_m"), ("nac_p", "nac_p"), ("nac_v", "nac_v"), ("sil", "sil"),
               ("gva", "gva"), ("sda", "sda"), ("nic_baro", "nic_baro"))
RECEPTION = (("rssi", "rssi"), ("messages", "messages"), ("seen", "seen_s"), ("r_dst", "dist_nm"), ("r_dir", "dir"))
# readsb's "type": where the position came from
SOURCES = {"adsb_icao": "adsb", "adsb_icao_nt": "adsb", "adsb_other": "adsb", "adsr_icao": "adsr", "adsr_other": "adsr",
           "tisb_icao": "tisb", "tisb_other": "tisb", "tisb_trackfile": "tisb", "adsc": "adsc", "mlat": "mlat",
           "mode_s": "modes", "other": "other"}


def _group(a, names):
    got = {ours: _num(a.get(theirs)) for theirs, ours in names if _num(a.get(theirs)) is not None}
    return got or None


def _transponder(a):
    t = _group(a, TRANSPONDER)
    flags = {k: True for k in ("spi", "alert") if a.get(k) in (1, True)}
    lost = _num(a.get("gpsOkBefore"))           # readsb: its position was good until then, and hasn't been since
    if flags or lost is not None:
        t = dict(t or {}, **flags, **({"gps_lost_at": round(lost / 1000 if lost > 1e11 else lost)} if lost is not None else {}))
    return t


def normalise(a, own=True):
    """Convert a readsb/adsb.lol aircraft record to CloudWall's shape. own: from your receiver, whose
    signal strength and message counts are kept (a network's would be its receivers', not yours)."""
    alt = a.get("alt_baro", a.get("alt_geom"))
    on_ground = alt == "ground"
    if not isinstance(alt, (int, float)):
        alt = 0 if on_ground else None
    vrate = a.get("baro_rate", a.get("geom_rate"))
    flags = a.get("dbFlags") if isinstance(a.get("dbFlags"), int) else 0
    return {
        "hex": (a.get("hex") or "").lstrip("~").lower(),
        "callsign": (a.get("flight") or "").strip() or None,
        "reg": a.get("r"),
        "type": a.get("t"),
        "alt": alt,
        "on_ground": on_ground,
        "gs": _num(a.get("gs")),          # a number or None: a feed's odd value mustn't reach the sums
        "vrate": _num(vrate),
        "lat": _num(a.get("lat")),
        "lon": _num(a.get("lon")),
        "squawk": a.get("squawk"),
        # general, lifeguard, minfuel, nordo, unlawful, downed
        "emergency_status": a.get("emergency") if a.get("emergency") not in (None, "none") else None,
        "category": a.get("category"),
        "military": bool(flags & 1),
        # LADD, PIA: the owner asked not to be identified
        "private_owner": bool(flags & 12),
        "desc": tidy_type(a.get("desc")),
        "year": _year(a.get("year")),
        "owner_op": a.get("ownOp"),
        "target_alt": _num(a.get("nav_altitude_mcp") or a.get("nav_altitude_fms")),
        "modes": [m for m in a.get("nav_modes") or [] if isinstance(m, str)],
        "alt_gps": _num(a.get("alt_geom")),
        "track": _num(a.get("track") if a.get("track") is not None else a.get("true_heading")),
        "air": _group(a, AIR),
        "transponder": _transponder(a),
        "reception": _group(a, RECEPTION) if own else None,
        "pos_source": SOURCES.get(a.get("type")) if isinstance(a.get("type"), str) else None,
    }


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _year(v):
    try:
        y = int(v)
        return y if 1900 < y <= 2100 else None
    except (TypeError, ValueError):
        return None


KEEP_UPPER = {"MAX", "NG", "ER", "LR", "SR", "XR", "ATR", "CRJ", "EMB", "ERJ", "MD", "DC", "II", "III", "IV",
              "SP", "XL", "XLS", "CJ", "CJ2", "CJ3", "CJ4", "LX", "GX", "EX", "BBJ", "TBM", "PC", "DHC", "RJ",
              "ACJ", "NEO", "CEO", "STOL", "VTOL", "AS", "EC", "SA", "AW", "UH", "CH", "KC", "C", "F", "G", "B", "A"}


def tidy_type(desc):
    """'BOEING 737 MAX 8' -> 'Boeing 737 MAX 8'; mixed case is left alone."""
    if not desc or not isinstance(desc, str):
        return None
    if desc != desc.upper():
        return desc
    words = []
    for w in desc.split():
        if any(ch.isdigit() for ch in w) or w in KEEP_UPPER or len(w) <= 2:
            words.append(w)
        else:
            words.append(w[0] + w[1:].lower())
    return " ".join(words)


class Feeds:
    """readsb-style JSON feeds tried in order: on failure it moves to the next and stays there, trying
    the first (your main feed) again every MAIN_RETRY_S. A feed that refuses this machine is left alone
    a while, and one that counts requests is asked no oftener than its allowance lasts the day. With a
    `relay`, the networks it names are read as your receiver's station fetched them."""

    def __init__(self, urls, quiet=False, relay=None, keys=None, pace_s=5):
        self.urls = list(urls)
        self.current = 0
        self.name = self._host(self.urls[0])
        self.quiet = quiet          # the caller reports failures itself (Merged)
        self.relay = relay
        self.keys = keys or {}      # host -> the headers carrying its key
        self.pace_s = pace_s        # how often this feed is asked when nothing slows it
        self.vitals = Vitals()
        self.parts = {"the position feed": self}      # Merged has two
        # each address's own state, for the Feeds page: resting until, why, how it was last asked
        self.state = {u: {"rest_until": 0, "why": None, "refused": None, "allowance": None, "via": None,
                          "ok_at": None, "error": None} for u in self.urls}
        self.moved_at = None        # when it moved off the first feed (None while on it)
        self.last_placed = None     # (its last answer's positions, when it came)

    @staticmethod
    def _host(url):
        return urlparse(url).hostname or url

    def fetch(self, lat, lon, radius_nm):
        return [n for n, _ in self.fetch_timed(lat, lon, radius_nm)]

    def fetch_timed(self, lat, lon, radius_nm, clock=time.time):
        """As fetch, with when each position was reported: [(aircraft, unix time), ...]."""
        now, last, failed = clock(), None, False
        start = self.current
        if start and self.moved_at is not None and now - self.moved_at >= MAIN_RETRY_S:
            start, self.moved_at = 0, now
        for step in range(len(self.urls)):
            i = (start + step) % len(self.urls)
            try:
                data = self._ask(self.urls[i], lat, lon, radius_nm, now)
                if not isinstance(data, dict):     # JSON that isn't a feed's
                    raise ValueError("no aircraft list in its answer")
            except Resting as e:
                last, failed = last or e, failed or not e.paced
                continue
            except Exception as e:
                self.state[self.urls[i]]["error"] = str(e)
                if not self.quiet:
                    log.warning("feed %s failed: %s", self._host(self.urls[i]), e)
                last, failed = e, True
                continue
            if i != self.current:
                log.info("switched position feed to %s", self._host(self.urls[i]))
                self.moved_at = now if i else None
            self.current, self.name = i, self._host(self.urls[i])
            received = clock()
            placed = placed_with_times(data, received, own=is_own(self.urls[i]))
            self.vitals.answered(data, placed, received, self.name, near=(lat, lon, radius_nm))
            self.vitals.via = self.state[self.urls[i]]["via"]
            self.last_placed = (placed, received)
            return placed
        if not failed and self.last_placed and now - self.last_placed[1] < LAST_HELD_S:
            return self.last_placed[0]  # every feed spacing its requests out: the last answer stands, as a slower poll
        self.vitals.failed(last, clock())
        raise last

    def _ask(self, raw, lat, lon, radius_nm, now):
        st, host = self.state[raw], self._host(raw)
        agg = aggregators.BY_API.get(host)
        url = formatted(raw, lat, lon, min(radius_nm, agg.max_radius) if agg else radius_nm)
        if self.relay is not None and host not in self.keys and self.relay.through(host):
            self.relay.want(url)
            got = self.relay.get(url, now)
            if got is not None:
                status, allow, doc = got
                st.update(via="station", allowance=allow)
                if status != 200:
                    said = ("it refused your station too, so it doesn't know your home address as a feeder's"
                            if status in (401, 403) else "it told your station it asked too often" if status == 429
                            else f"it answered your station with HTTP {status}")
                    st.update(refused=status, why=said)
                    raise ValueError(said)
                st.update(refused=None, error=None, ok_at=now, why=None)
                return doc
        if now < st["rest_until"]:
            raise Resting(f"{host}: {st['why']}", paced=st["refused"] is None)
        st["via"] = None
        try:
            doc, allow = ask(url, self.keys.get(host))
        except urllib.error.HTTPError as e:
            rest, why = refusal(e, host)
            if rest:
                st.update(rest_until=now + rest, why=why, refused=e.code)
            raise
        st.update(allowance=allow, refused=None, error=None, ok_at=now, why=None)
        gap = max(gap_for(allow), agg.gap_s if agg else 0)
        if gap > self.pace_s:
            why = (f"asked every {gap / 60:.0f} min so its {allow['limit']} requests a day last" if allow and gap >= 60
                   else f"asked no oftener than every {gap:.0f} s, as its limits allow")
            st.update(rest_until=now + gap, why=why)
        return doc


class Vitals:
    """Whether a feed's answers are believable (frozen, clock skew, old positions), for the
    health watcher (app/watch.py)."""

    def __init__(self):
        self.ok_at = None
        self.failed_at = None
        self.error = None
        self.down_since = None      # None while it answers
        self.count = 0              # aircraft with a position in its last answer
        self.moving = 0             # of which over 50 kt
        self.same = 0               # answers in a row identical to the one before
        self.skew_s = None          # its clock less ours (measured here: feed_time ignores a clock over 5 min off)
        self.lag_s = None           # the median age of its positions on arrival
        self.host = None
        self.via = None             # "station": its last answer came through your receiver's station
        self._signature = None

    def answered(self, data, placed, received, host, near=None):
        """A feed's answer, for its vitals. `near` (lat, lon, radius_nm): its positions' age on arrival
        is judged by the aircraft within it only, as readsb lists a distant aircraft heard now and then
        for up to a minute after its last position: those say how far it hears, not how late."""
        self.ok_at, self.down_since, self.error, self.host = received, None, None, host
        self.count = len(placed)
        self.moving = sum(1 for a, _ in placed if (a.get("gs") or 0) > 50)
        # Frozen = the same "now" stamp again. An unchanged position is no sign (a decoder lists a
        # lost aircraft at its last position for up to a minute), so only a feed with no stamp is
        # judged by its positions, and then only with several aircraft moving.
        now = (data or {}).get("now")
        if isinstance(now, (int, float)) and not isinstance(now, bool):
            signature = ("now", now)
        elif self.moving >= 3:
            signature = hash(tuple(sorted((a["hex"], round(a["lat"], 5), round(a["lon"], 5)) for a, _ in placed)))
        else:
            signature = None
        self.same = self.same + 1 if signature is not None and signature == self._signature else 0
        self._signature = signature
        if isinstance(now, (int, float)) and not isinstance(now, bool):
            self.skew_s = round((now / 1000 if now > 1e11 else now) - received, 1)
        listed = [a for a in (data or {}).get("ac") or (data or {}).get("aircraft") or []
                  if _num(a.get("seen_pos")) is not None and _num(a.get("lat")) is not None and _num(a.get("lon")) is not None]
        if near:
            lat, lon, radius = near
            listed = [a for a in listed if haversine_nm(lat, lon, _num(a["lat"]), _num(a["lon"])) <= radius]
        ages = sorted(_num(a["seen_pos"]) for a in listed)
        self.lag_s = ages[len(ages) // 2] if len(ages) >= (3 if near else 1) else None

    def failed(self, error, at):
        self.failed_at, self.error = at, str(error)
        self.down_since = self.down_since or at


def feed_time(data, received):
    """When a feed's answer was made, unix seconds (readsb gives seconds, the community APIs
    milliseconds); `received` if it gives no time or one over 5 min from our clock."""
    now = (data or {}).get("now")
    if isinstance(now, (int, float)) and not isinstance(now, bool):
        now = now / 1000 if now > 1e11 else now
        if abs(now - received) < 300:
            return now
    return received


def placed_with_times(data, received, own=True):
    """[(aircraft, time its position was reported)] for those with a position: the answer's time
    less seen_pos. own: the answer is your receiver's (normalise)."""
    made, out = feed_time(data, received), []
    for a in (data or {}).get("ac") or (data or {}).get("aircraft") or []:
        n = normalise(a, own)
        if n["hex"] and n["lat"] is not None and n["lon"] is not None:
            age = _num(a.get("seen_pos"))
            out.append((n, made - max(0.0, age) if age is not None else made))
    return out


MERGE_MAX_AGE_S = 60        # older positions are left out, as readsb itself drops them
MERGE_WAIT_S = 25           # the longest an update waits for either side
MERGE_PROJECT_MAX_S = 15    # carry a position along its track for at most this long


def project(a, seconds):
    """The aircraft moved on along its track at its ground speed for `seconds` (capped; flat-earth)."""
    seconds = min(seconds, MERGE_PROJECT_MAX_S)
    if seconds <= 0.05 or a["on_ground"] or not a.get("gs") or a.get("track") is None:
        return a
    nm, track = a["gs"] * seconds / 3600, math.radians(a["track"])
    return dict(a, lat=a["lat"] + nm * math.cos(track) / 60,
                lon=a["lon"] + nm * math.sin(track) / (60 * math.cos(math.radians(a["lat"]))))


class Merged:
    """urls[0] (your receiver) and the public feeds asked at once. An aircraft both have takes the
    more recent position, with missing details filled from the other. Every position is projected
    along its track to the moment of the update (the two run at different delays), and an aircraft
    never goes back: a report older than the one used last time loses to it.

    Your receiver is asked every `every` seconds; the public feeds, which ask for no more than one
    request every few seconds, only every `public_every`: in between, their last answer stands in,
    each position carried on along its track.
    """

    def __init__(self, urls, clock=time.time, every=None, public_every=0, relay=None, keys=None):
        self.receiver = Feeds(urls[:1], quiet=True)
        self.public = Feeds(urls[1:], relay=relay, keys=keys, pace_s=public_every or 5) if len(urls) > 1 else None
        self.parts = {"your receiver": self.receiver, "the public feed": self.public} if self.public \
            else {"your receiver": self.receiver}
        self.clock = clock
        self.every, self.public_every = every, public_every
        self.public_got = (None, None)       # (when the public feeds were last asked, their answer)
        self.name = " + ".join(f.name for f in (self.receiver, self.public) if f)
        self.last = {}               # hex -> (time of the position used last, that record)
        self.down = set()            # feeds known to be failing, so each is logged once
        # four, not two: a feed that hangs past MERGE_WAIT_S still holds its worker
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="feed")

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _answer(self, future, label, feed):
        try:
            return future.result(timeout=MERGE_WAIT_S)
        except WaitedTooLong:
            e = TimeoutError(f"no answer in {MERGE_WAIT_S} s")
            feed.vitals.failed(e, self.clock())
            if label not in self.down:
                self.down.add(label)
                log.warning("merged feeds: %s isn't answering (%s); carrying on with the other", label, e)
            return None, e

    def _ask(self, feed, lat, lon, radius_nm, label):
        try:
            got = feed.fetch_timed(lat, lon, radius_nm, self.clock)
        except Exception as e:
            if label not in self.down:
                self.down.add(label)
                log.warning("merged feeds: %s isn't answering (%s); carrying on with the other", label, e)
            return None, e
        if label in self.down:
            self.down.discard(label)
            log.info("merged feeds: %s is answering again", label)
        return got, None

    def fetch(self, lat, lon, radius_nm, public=True):
        """public=False: your receiver alone (nobody watching: it costs nothing, the public feeds do)."""
        jobs = [(self.receiver, "your receiver")] + ([(self.public, "the public feed")] if self.public and public else [])
        asked_at, kept = self.public_got
        ask_public = self.public is not None and public and (asked_at is None or self.clock() - asked_at >= self.public_every)
        futures = [self.pool.submit(self._ask, f, lat, lon, radius_nm, label) if f is self.receiver or ask_public else None
                   for f, label in jobs]
        answers = [self._answer(fu, label, feed) if fu is not None else (kept, None) for fu, (feed, label) in zip(futures, jobs)]
        if ask_public:                       # asked again only after public_every, whether or not it answered
            got = answers[1][0]
            self.public_got = (self.clock(), got if got is not None else kept)
        now = self.clock()
        if all(got is None for got, _ in answers):
            raise answers[0][1]
        self.name = " + ".join(f.name for (f, _), (got, _) in zip(jobs, answers) if got is not None)

        offers = {}                  # hex -> [(position time, rank, record)], rank 0 = your receiver
        for rank, (got, _) in enumerate(answers):
            for a, at in got or ():
                at = min(at, now)    # a clock a little ahead mustn't make a report look newer than now
                if now - at <= MERGE_MAX_AGE_S:
                    offers.setdefault(a["hex"], []).append((at, rank, a))

        out = []
        for hexid, offered in offers.items():
            offered.sort(key=lambda o: (-o[0], o[1]))        # newest first; your receiver wins a tie
            at, _, best = offered[0]
            prev = self.last.get(hexid)
            if prev and prev[0] > at:                        # nothing newer than last time: don't go back
                at, best = prev
            filled = dict(best)
            for _, _, other in offered:
                for k, v in other.items():
                    if filled.get(k) in (None, [], "") and v not in (None, [], ""):
                        filled[k] = v
                if other.get("military"):
                    filled["military"] = True
            # your receiver among those that heard it: the card says so
            filled["heard_by"] = "receiver" if any(rank == 0 for _, rank, _ in offered) else "public"
            self.last[hexid] = (at, filled)
            out.append(dict(project(filled, now - at)))      # a copy: downstream changes stay out of `last`
        self.last = {h: v for h, v in self.last.items() if now - v[0] <= MERGE_MAX_AGE_S}
        return out


def military_unplaced(url="https://opendata.adsb.fi/api/v2/mil"):
    """Raw records of military aircraft heard without a position, worldwide: they send altitude
    only, and the feed gives the rough location of the receiver that heard them (rr_lat/rr_lon).
    One request serves every place (shared.py)."""
    data = get_json(url, timeout=10)
    return [a for a in (data or {}).get("ac") or []
            if a.get("lat") is None and a.get("rr_lat") is not None and a.get("rr_lon") is not None
            and (a.get("seen") or 0) <= 90]


def heard_near(unplaced, home, radius_nm):
    """Those of military_unplaced's aircraft heard by a receiver within radius_nm of home."""
    out = []
    for a in unplaced:
        d = haversine_nm(home["lat"], home["lon"], a["rr_lat"], a["rr_lon"])
        if d <= radius_nm:
            n = normalise(a, own=False)
            n.update(rough_nm=round(d), lat=None, lon=None)
            out.append(n)
    return out
