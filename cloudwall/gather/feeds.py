import functools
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
MAIN_RETRY_S = 300
REFUSED_REST_S = 900
LIMITED_REST_S = 600        # a 429 that gave no wait
RESERVE = 0.05              # share of an allowance kept back (feed check, the unexpected)
RELAY_FRESH_S = 30
LAST_HELD_S = 600
MAX_AGE_S = 60              # a fix older isn't shown: readsb lists a lost aircraft about this long


def formatted(url, lat, lon, radius_nm):
    return url.format(lat=f"{lat:.4f}", lon=f"{lon:.4f}", radius=int(radius_nm))


def is_own(url):
    """Your own receiver (LAN or tunnel), not a network."""
    host = urlparse(url or "").hostname or ""
    if host == "localhost" or host.endswith((".local", ".lan", ".home")) or "." not in host:
        return True
    try:
        return ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def allowance(headers):
    """adsb.lol's x-ratelimit-* or IETF RateLimit-* headers -> {"limit", "remaining", "reset_s"} or None."""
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
    if reset is not None and reset > 10 ** 9:              # epoch time, not a wait
        reset = max(0, reset - int(time.time()))
    return {"limit": limit, "remaining": left, "reset_s": reset}


def gap_for(allow):
    if not allow or not allow.get("reset_s"):
        return 0
    left = allow["remaining"] - max(5, int(allow["limit"] * RESERVE))
    return allow["reset_s"] if left <= 0 else allow["reset_s"] / left


def refusal(e, host):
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
    doc, got = get_json_headers(url, timeout=8, headers=headers)
    return doc, allowance(got)


class Resting(Exception):
    """paced: spacing out its allowance, not refused. until: unix time it is next asked."""

    def __init__(self, said, paced=False, until=None):
        super().__init__(said)
        self.paced, self.until = paced, until


class Relay:
    """Feeder-only networks fetched by your receiver's station from your home address: a feed want()s a
    URL, the station is told the wanted URLs in its next report's answer and put()s what it got."""
    WANT_S = 90

    def __init__(self, mode="auto", clock=time.time):
        self.mode = mode
        self.clock = clock
        self.lock = threading.Lock()
        self.wanted = {}
        self.answers = {}
        self.station = None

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
        now = self.clock()
        with self.lock:
            self.station = (station_id, now)
            for url, a in (answers or {}).items():
                if url in self.wanted and isinstance(a, dict) and isinstance(a.get("status"), int):
                    at = a.get("at") if isinstance(a.get("at"), (int, float)) else now
                    self.answers[url] = (min(at, now), a["status"], a.get("allowance"), a.get("doc"))

    def get(self, url, now=None):
        now = self.clock() if now is None else now
        with self.lock:
            got = self.answers.get(url)
        if not got or now - got[0] > RELAY_FRESH_S:
            return None
        return got[1:]


def normalise(a):
    alt = a.get("alt_baro", a.get("alt_geom"))
    on_ground = alt == "ground"
    if not isinstance(alt, (int, float)):
        alt = 0 if on_ground else None
    vrate = a.get("baro_rate", a.get("geom_rate"))
    flags = a.get("dbFlags")
    if not isinstance(flags, int):
        flags = 0
    emergency = a.get("emergency")
    track = a.get("track")
    hexid, flight, modes = a.get("hex"), a.get("flight"), a.get("nav_modes")
    private = bool(flags & 12)              # dbFlags: 1 military, 4 PIA, 8 LADD
    return {
        "hex": hexid.lower() if isinstance(hexid, str) else "",           # "~": not an ICAO address (TIS-B, anonymous)
        "callsign": flight.strip() or None if isinstance(flight, str) else None,
        "reg": a.get("r"),
        "type": a.get("t"),
        "alt": alt,
        "on_ground": on_ground,
        "gs": _num(a.get("gs")),
        "vrate": _num(vrate),
        "lat": _num(a.get("lat")),
        "lon": _num(a.get("lon")),
        "squawk": a.get("squawk"),
        # general, lifeguard, minfuel, nordo, unlawful, downed
        "emergency_status": emergency if emergency not in (None, "none") else None,
        "category": a.get("category"),
        "military": bool(flags & 1),
        "private_owner": private,
        "desc": tidy_type(a.get("desc")),
        "year": _year(a.get("year")),
        "owner_op": None if private else a.get("ownOp"),
        "target_alt": _num(a.get("nav_altitude_mcp") or a.get("nav_altitude_fms")),
        "modes": [m for m in modes if isinstance(m, str)] if isinstance(modes, list) else [],
        "alt_gps": _num(a.get("alt_geom")),
        "track": _num(track if track is not None else a.get("true_heading")),
    }


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _year(v):
    if v is None:
        return None
    try:
        y = int(v)
        return y if 1900 < y <= 2100 else None
    except (TypeError, ValueError):
        return None


KEEP_UPPER = {"MAX", "NG", "ER", "LR", "SR", "XR", "ATR", "CRJ", "EMB", "ERJ", "MD", "DC", "II", "III", "IV",
              "SP", "XL", "XLS", "CJ", "CJ2", "CJ3", "CJ4", "LX", "GX", "EX", "BBJ", "TBM", "PC", "DHC", "RJ",
              "ACJ", "NEO", "CEO", "STOL", "VTOL", "AS", "EC", "SA", "AW", "UH", "CH", "KC", "C", "F", "G", "B", "A"}


def tidy_type(desc):
    """'BOEING 737 MAX 8' -> 'Boeing 737 MAX 8'"""
    return _tidy(desc) if desc and isinstance(desc, str) else None


@functools.lru_cache(maxsize=4096)
def _tidy(desc):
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

    def __init__(self, urls, quiet=False, relay=None, keys=None, pace_s=5):
        self.urls = list(urls)
        self.current = 0
        self.name = self._host(self.urls[0])
        self.quiet = quiet          # Merged logs failures itself
        self.relay = relay
        self.keys = keys or {}      # host -> headers carrying its key
        self.pace_s = pace_s
        self.vitals = Vitals()
        self.parts = {"the position feed": self}
        self.state = {u: {"rest_until": 0, "why": None, "refused": None, "allowance": None, "via": None,
                          "ok_at": None, "error": None} for u in self.urls}
        self.moved_at = None
        self.last_placed = None
        self.holding = None         # every feed resting: the first one's Resting, while its last answer is given again
        self.own = {u for u in self.urls if is_own(u)}
        self.has_own = bool(self.own)

    @staticmethod
    def _host(url):
        return urlparse(url).hostname or url

    def fetch(self, lat, lon, radius_nm, own_only=False, clock=time.time):
        """Fixes up to MAX_AGE_S old, each a copy. An answer held while every feed rests is given again until
        nothing in it is that fresh (an empty one: until it is that old); then a paced Resting says when the feed
        is next asked."""
        placed = self.fetch_timed(lat, lon, radius_nm, clock=clock, own_only=own_only)
        now, e = clock(), self.holding
        if e and now - max((at for _, at in placed), default=self.last_placed[1]) > MAX_AGE_S:
            raise Resting(f"{e}; nothing newer until it is next asked"
                          + (f", in {max(0, e.until - now):.0f} s" if e.until else ""), paced=True, until=e.until)
        return [dict(n) for n, at in placed if now - at <= MAX_AGE_S]

    def fetch_timed(self, lat, lon, radius_nm, clock=time.time, own_only=False):
        """[(aircraft, unix time of its position)]. own_only: your own receivers alone (they cost nothing)."""
        now, last, failed = clock(), None, False
        if own_only and not self.own:
            raise LookupError("none of the position feeds is your own receiver")
        start = self.current
        if start and self.moved_at is not None and now - self.moved_at >= MAIN_RETRY_S:
            start, self.moved_at = 0, now
        for step in range(len(self.urls)):
            i = (start + step) % len(self.urls)
            if own_only and self.urls[i] not in self.own:
                continue
            try:
                data = self._ask(self.urls[i], lat, lon, radius_nm, now)
                if rows(data) is None:
                    raise ValueError("no aircraft list in its answer")
                received = clock()
                placed = placed_with_times(data, received)
                self.vitals.answered(data, placed, received, self._host(self.urls[i]), near=(lat, lon, radius_nm))
            except Resting as e:
                last, failed = last or e, failed or not e.paced
                continue
            except Exception as e:
                self.state[self.urls[i]]["error"] = str(e)
                if not self.quiet and not own_only:         # own_only: the place's loop says when it stops answering
                    log.warning("feed %s failed: %s", self._host(self.urls[i]), e)
                last, failed = e, True
                continue
            if i != self.current:
                log.info("switched position feed to %s", self._host(self.urls[i]))
                self.moved_at = now if i else None
            self.current, self.name = i, self._host(self.urls[i])
            self.vitals.via = self.state[self.urls[i]]["via"]
            self.last_placed, self.holding = (placed, received), None
            return placed
        if not failed and self.last_placed and now - self.last_placed[1] < LAST_HELD_S:
            self.holding = last
            return self.last_placed[0]  # every feed paced: the last answer stands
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
            raise Resting(f"{host}: {st['why']}", paced=st["refused"] is None, until=st["rest_until"])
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

    def __init__(self):
        self.ok_at = None
        self.failed_at = None
        self.error = None
        self.down_since = None
        self.count = 0
        self.moving = 0
        self.same = 0
        self.skew_s = None
        self.lag_s = None
        self.host = None
        self.via = None
        self._signature = None

    def answered(self, data, placed, received, host, near=None):
        """near (lat, lon, nm): lag judged only within it, as readsb lists a distant aircraft for up to a
        minute after its last position."""
        self.ok_at, self.down_since, self.error, self.host = received, None, None, host
        self.count = len(placed)
        self.moving = sum(1 for a, _ in placed if (a.get("gs") or 0) > 50)
        # Frozen = the same "now" stamp again. Unchanged positions aren't (a decoder holds a lost aircraft
        # up to a minute), so only a feed with no stamp is judged by positions, with several moving.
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
        listed = [a for a in rows(data) or []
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
    """readsb's "now" is s, the community APIs' ms; `received` if absent or over 5 min off."""
    now = (data or {}).get("now")
    if isinstance(now, (int, float)) and not isinstance(now, bool):
        now = now / 1000 if now > 1e11 else now
        if abs(now - received) < 300:
            return now
    return received


def rows(data):
    """A feed answer's aircraft records ("ac" from the community APIs, "aircraft" from readsb), or None
    with neither list, as in an error object. An empty list is an empty sky."""
    if isinstance(data, dict):
        for key in ("ac", "aircraft"):
            if isinstance(data.get(key), list):
                records = [a for a in data[key] if isinstance(a, dict)]
                # judged by addresses, not positions: a receiver lists aircraft it hears before it can place them
                if not data[key] or any(isinstance(a.get("hex"), str) and a["hex"].strip() for a in records):
                    return records
    return None


def placed_with_times(data, received):
    made, out = feed_time(data, received), []
    for a in rows(data) or []:
        if _num(a.get("lat")) is None or _num(a.get("lon")) is None:
            continue
        n = normalise(a)
        if n["hex"]:
            age = _num(a.get("seen_pos"))
            out.append((n, made - max(0.0, age) if age is not None else made))
    return out


MERGE_WAIT_S = 25
MERGE_PROJECT_MAX_S = 15


def project(a, seconds):
    seconds = min(seconds, MERGE_PROJECT_MAX_S)
    if seconds <= 0.05 or a["on_ground"] or not a.get("gs") or a.get("track") is None:
        return a
    nm, track = a["gs"] * seconds / 3600, math.radians(a["track"])
    return dict(a, lat=a["lat"] + nm * math.cos(track) / 60,
                lon=a["lon"] + nm * math.sin(track) / (60 * math.cos(math.radians(a["lat"]))))


class Merged:

    def __init__(self, urls, clock=time.time, every=None, public_every=0, relay=None, keys=None):
        self.receiver = Feeds(urls[:1], quiet=True)
        self.public = Feeds(urls[1:], relay=relay, keys=keys, pace_s=public_every or 5) if len(urls) > 1 else None
        self.parts = {"your receiver": self.receiver, "the public feed": self.public} if self.public \
            else {"your receiver": self.receiver}
        self.has_own = self.receiver.has_own
        self.clock = clock
        self.every, self.public_every = every, public_every
        self.public_got = (None, None)
        self.name = " + ".join(f.name for f in (self.receiver, self.public) if f)
        self.last = {}
        self.down = set()
        # four, not two: a feed hung past MERGE_WAIT_S still holds its worker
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

    def fetch(self, lat, lon, radius_nm, own_only=False):
        public = not own_only
        jobs = [(self.receiver, "your receiver")] + ([(self.public, "the public feed")] if self.public and public else [])
        asked_at, kept = self.public_got
        ask_public = self.public is not None and public and (asked_at is None or self.clock() - asked_at >= self.public_every)
        futures = [self.pool.submit(self._ask, f, lat, lon, radius_nm, label) if f is self.receiver or ask_public else None
                   for f, label in jobs]
        answers = [self._answer(fu, label, feed) if fu is not None else (kept, None) for fu, (feed, label) in zip(futures, jobs)]
        if ask_public:
            got = answers[1][0]
            self.public_got = (self.clock(), got if got is not None else kept)
        now = self.clock()
        if all(got is None for got, _ in answers):
            raise answers[0][1]
        self.name = " + ".join(f.name for (f, _), (got, _) in zip(jobs, answers) if got is not None)

        offers = {}
        for rank, (got, _) in enumerate(answers):
            for a, at in got or ():
                at = min(at, now)
                if now - at <= MAX_AGE_S:
                    offers.setdefault(a["hex"], []).append((at, rank, a))

        out = []
        for hexid, offered in offers.items():
            offered.sort(key=lambda o: (-o[0], o[1]))        # newest first; your receiver (rank 0) wins a tie
            at, _, best = offered[0]
            prev = self.last.get(hexid)
            if prev and prev[0] > at:                        # never go back
                at, best = prev
            filled = dict(best)
            for _, _, other in offered:
                if other is best:
                    continue
                for k, v in other.items():
                    if filled.get(k) in (None, [], "") and v not in (None, [], ""):
                        filled[k] = v
                for flag in ("military", "private_owner"):
                    if other.get(flag):
                        filled[flag] = True
            if filled["private_owner"]:
                filled["owner_op"] = None
            filled["heard_by"] = "receiver" if any(rank == 0 for _, rank, _ in offered) else "public"
            self.last[hexid] = (at, filled)
            # a copy: callers mutate it. Moved on to now for display; "measured" is (lat, lon) as reported.
            out.append(dict(project(filled, now - at), measured=(filled["lat"], filled["lon"])))
        self.last = {h: v for h, v in self.last.items() if now - v[0] <= MAX_AGE_S}
        return out


def military_unplaced(url="https://opendata.adsb.fi/api/v2/mil"):
    """Worldwide, heard without a position: altitude only; rr_lat/rr_lon is the hearing receiver's rough place."""
    data = get_json(url, timeout=10)
    return [a for a in (data or {}).get("ac") or []
            if a.get("lat") is None and a.get("rr_lat") is not None and a.get("rr_lon") is not None
            and (a.get("seen") or 0) <= 90]


def heard_near(unplaced, home, radius_nm):
    out = []
    for a in unplaced:
        d = haversine_nm(home["lat"], home["lon"], a["rr_lat"], a["rr_lon"])
        if d <= radius_nm:
            n = normalise(a)
            n.update(rough_nm=round(d), lat=None, lon=None)
            out.append(n)
    return out
