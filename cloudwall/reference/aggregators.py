"""Published terms change: the feed check measures each network rather than trusting this list."""
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

# who may read it: anyone; its feeders (by home address or a feeder's key); anyone with a free key;
# paying customers; nobody (no API); shut down
OPEN, FEEDERS, KEY, PAID, NONE, CLOSED = "open", "feeders", "key", "paid", "none", "closed"
READABLE = (OPEN, FEEDERS, KEY)


@dataclass(frozen=True)
class Aggregator:
    id: str
    name: str
    site: str
    feeds: tuple = ()           # hosts a receiver's decoder sends to
    url: str = ""               # {radius} nm of {lat}, {lon}; readsb's or ADSBexchange's shape
    access: str = NONE
    gap_s: float = 0            # least time between requests from one address
    per_day: int = 0            # per address without a key (0: not counted)
    max_radius: int = 250       # nm
    key_setting: str = ""       # the [source] setting holding its key
    key_header: str = ""
    key_page: str = ""
    key_gives: str = ""
    me: str = ""                # lists the feeders it sees connected from the asking address
    terms: str = ""
    about: str = ""

    @property
    def host(self):
        return urlsplit(self.url).hostname if self.url else None

    def gap_for(self, keyed=False):
        return max(self.gap_s, 0 if keyed or not self.per_day else 86400 / self.per_day)


CATALOGUE = (
    Aggregator(
        "adsb.fi", "adsb.fi", "https://adsb.fi", ("feed.adsb.fi",),
        url="https://opendata.adsb.fi/api/v3/lat/{lat}/lon/{lon}/dist/{radius}", access=OPEN, gap_s=1,
        terms="Personal, non-commercial use, crediting adsb.fi with a link.",
        about="A community network run from Finland since 2023. Anyone may read it, one request a second. "
              "Refusals count against that limit, so CloudWall leaves it alone for a while after one."),
    Aggregator(
        "adsb.lol", "adsb.lol", "https://adsb.lol", ("feed.adsb.lol", "in.adsb.lol"),
        url="https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}", access=OPEN, per_day=500,
        key_setting="adsblol_key", key_header="x-api-key", key_page="https://www.adsb.lol/request",
        key_gives="A feeder's key allows 7,200 requests a day here (one every 12 seconds), and opens adsb.lol's "
                  "feeders' API from anywhere.",
        me="https://api.adsb.lol/0/me",
        terms="Open data under the ODbL: credit adsb.lol.",
        about="A community network that publishes its data openly. Without a key each address may make 500 "
              "requests a day: enough for a standby, not a main feed. CloudWall spaces its requests out to "
              "make them last the day."),
    Aggregator(
        "adsb.lol-feeders", "adsb.lol for feeders", "https://adsb.lol", (),
        url="https://re-api.adsb.lol/?circle={lat},{lon},{radius}", access=FEEDERS,
        key_setting="adsblol_key", key_header="x-api-key", key_page="https://www.adsb.lol/request",
        key_gives="With your feeder key it answers this machine directly, without going through your station.",
        terms="Open data under the ODbL: credit adsb.lol.",
        about="adsb.lol's own fast feed, open to feeders only: from your home address (so through your "
              "station), or with a feeder's key from anywhere. It publishes no limit, but takes away the key "
              "of anyone who keeps being told they asked too often."),
    Aggregator(
        "airplanes.live", "airplanes.live", "https://airplanes.live", ("feed.airplanes.live",),
        url="https://api.airplanes.live/v2/point/{lat}/{lon}/{radius}", access=FEEDERS, gap_s=10,
        terms="Personal, non-commercial use.",
        about="A community network that has answered only the addresses that feed it since autumn 2026. Its "
              "last published limit for feeders was one request every 10 seconds. A wall away from home reads "
              "it through your station, which asks from your home address."),
    Aggregator(
        "flyitalyadsb", "Fly Italy ADSB", "https://flyitalyadsb.com", ("dati.flyitalyadsb.com",),
        url="https://api.flyitalyadsb.com/api/aircraft/v2/lat/{lat}/lon/{lon}/dist/{radius}", access=KEY,
        gap_s=9, max_radius=270, key_setting="flyitaly_key", key_header="X-Api-Key",
        key_page="https://flyitalyadsb.com",
        key_gives="A free key allows about one request every 9 seconds all month. Feeders who switch on the "
                  "feeder perk on their account's My API page get far more.",
        terms="Credit Fly Italy ADSB (CC BY-SA 4.0); the feeder perk is for non-commercial use.",
        about="An Italian community network with worldwide coverage. It needs a free key, asked for by email."),
    Aggregator(
        "adsbiq", "ADSBiq", "https://adsbiq.com", ("feed.adsbiq.com",),
        url="https://api.adsbiq.com/v2/lat/{lat}/lon/{lon}/dist/{radius}", access=FEEDERS,
        about="Recognises a feeder's home address by itself; its limits aren't published, and this address "
              "for it is read from its documentation without being confirmed. The check says whether it answers."),
    Aggregator(
        "avioadsb", "AvioADSB", "https://avioadsb.org", ("feed.avioadsb.org",),
        url="https://avioadsb.org/v1/point/{lat}/{lon}/{radius}", access=OPEN, gap_s=10, per_day=100, max_radius=100,
        terms="Credit AvioADSB (CC BY-NC 4.0); non-commercial.",
        about="Allows 100 requests a day without an account, and 10,000 a month with a contributor's key: "
              "too few for a wall, even as a standby."),
    Aggregator(
        "adsbexchange", "ADSBexchange", "https://www.adsbexchange.com", ("feed1.adsbexchange.com", "feed.adsbexchange.com"),
        access=PAID,
        about="The oldest unfiltered network, owned by JETNET since 2023. Its API is sold by subscription "
              "(about $10 a month for 10,000 requests); feeding it no longer opens it."),
    Aggregator("adsb.one", "adsb.one", "https://adsb.one", ("feed.adsb.one",), access=CLOSED,
               about="Shut down in 2026. If your receiver still sends to it, take it out of your feeder's settings."),
    Aggregator("theairtraffic", "TheAirTraffic", "https://theairtraffic.com", ("feed.theairtraffic.com",),
               about="Its terms say its data isn't a public API; it has one for users it approves."),
    Aggregator("planespotters", "Planespotters", "https://www.planespotters.net", ("feed.planespotters.net",),
               about="Feeding it adds to its live map; its API gives photos (CloudWall shows them), not positions."),
    Aggregator("realtraffic", "RealTraffic", "https://rtweb.flyrealtraffic.com", ("feed.flyrealtraffic.com",), access=PAID,
               about="Live traffic for flight simulators, by subscription; feeders get it free in the simulator."),
    Aggregator("mlat.uk", "MLAT UK", "https://adsb.oarc.uk", ("feed.mlat.uk",),
               about="Works out positions for aircraft without ADS-B by timing (multilateration); no feed to read."),
    Aggregator("avdelphi", "AvDelphi", "https://www.avdelphi.com", ("data.avdelphi.com",)),
    Aggregator("adsb.win", "adsb.win", "https://adsb.win", ("feed.adsb.win",)),
    Aggregator("map.flights", "map.flights", "https://map.flights", ("feed.map.flights",)),
    Aggregator("skydex", "Skydex", "https://skydex.online", ("feed.skydex.online",)),
    Aggregator("flyoverhead", "Fly Overhead", "https://flyoverhead.com", ("feed.flyoverhead.com",)),
    Aggregator("planetrack", "PlaneTrack", "https://planetrack.ai", ("feed.planetrack.ai",)),
    Aggregator("flightdeck", "FlightDeck", "https://tryflightdeck.com", ("feed.tryflightdeck.com",)),
    Aggregator("hpradar", "HPRadar", "https://hpradar.com", ("skyfeed.hpradar.com", "feed.hpradar.com")),
    Aggregator("dataero", "Dataero", "https://dataero.eu", ("adsb.dataero.eu",)),
    Aggregator("adsbitalia", "ADSB Italia", "https://adsbitalia.it", ("adsbitalia.it",)),
    Aggregator("radarplane", "RadarPlane", "https://radarplane.com", ("feed.radarplane.com",)),
    Aggregator("flightaware", "FlightAware", "https://flightaware.com", access=PAID,
               about="Feeders get a free Enterprise account on its website and $10 a month of its paid AeroAPI, "
                     "which CloudWall can use for routes (the Routes page); it sells no feed to poll."),
    Aggregator("flightradar24", "Flightradar24", "https://www.flightradar24.com", access=PAID,
               about="Feeders get a free Business account on its website. Its API is paid in credits; CloudWall "
                     "uses it for routes (the Routes page), not positions, which your receiver gives free."),
    Aggregator("opensky", "OpenSky Network", "https://opensky-network.org", access=NONE,
               about="A research network whose free API answers in its own shape, not readsb's, so CloudWall "
                     "can't use it as a feed."),
)
BY_ID = {a.id: a for a in CATALOGUE}
BY_FEED = {host: a for a in CATALOGUE for host in a.feeds}
BY_API = {a.host: a for a in CATALOGUE if a.url}
SHARED = {host: a.name for host, a in BY_FEED.items()}
# adsb.lol's feeders read its feeders' feed too
FED_BY = {"adsb.lol-feeders": "adsb.lol"}


def by_url(url):
    return BY_API.get(urlsplit(url or "").hostname or "")


def _pattern(template):
    number = r"-?\d{1,3}(?:\.\d{1,6})?"
    out = re.escape(template)
    for name, what in (("lat", number), ("lon", number), ("radius", r"\d{1,3}")):
        out = out.replace(re.escape("{" + name + "}"), what)
    return re.compile(out)


_READ = [_pattern(a.url) for a in CATALOGUE if a.url and a.access in READABLE]
_ME = {a.me for a in CATALOGUE if a.me}


def asked_by_station(url):
    """Only these networks' own read addresses, exactly as templated: a station fetches from the owner's
    home address, so nothing else may be named to it."""
    if not isinstance(url, str):
        return False
    return url in _ME or any(p.fullmatch(url) for p in _READ)
