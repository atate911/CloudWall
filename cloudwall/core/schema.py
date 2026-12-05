"""Every setting's words for people (label, help, unit, example, cost), for the control board's
forms; config.py keeps the defaults and checks. `secret` settings are written from the board but
never shown back. A test fails if a setting in config.DEFAULTS has no entry here.
"""
from dataclasses import asdict, dataclass

import re

from . import config


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    help: str
    unit: str = ""
    example: str = ""
    secret: bool = False
    advanced: bool = False
    costs: str = ""         # what changing it brings with it, beyond a restart
    page: str = ""          # the board's page it is set on, where that isn't its section's
    by: str = ""            # what chooses it, where that isn't the board ("scanner": the wall's Scanner tab)


@dataclass(frozen=True)
class Section:
    name: str
    label: str
    page: str
    about: str
    settings: tuple


def _s(name, label, page, about, *settings):
    return Section(name, label, page, about, tuple(settings))


S = Setting
SECTIONS = (
    _s("home", "House", "location", "Where the sky is watched from: the board centres on it, and an aircraft over it is logged.",
       S("name", "Name", "What the house is called on the screens and in the menu of places.", example="Home"),
       S("lat", "Latitude", "North of the equator in decimal degrees (negative south). Your house's, to four places is enough.", "°", "45.5900", advanced=True),
       S("lon", "Longitude", "East of Greenwich in decimal degrees (negative west: the Americas).", "°", "-122.4740", advanced=True),
       S("zip", "ZIP code", "Instead of latitude and longitude: the centre of a US ZIP code's area. Used only when lat and lon are left out.", example="98683", advanced=True),
       S("elevation_ft", "Ground elevation", "The ground's height above sea level, for how high aircraft are above the house. Left out: the airport's.", "ft", "100", advanced=True)),
    _s("airport", "Airport", "location", "Arriving and departing labels, the runways in use, landing order and the weather come from it.",
       S("icao", "Airport", "Its ICAO code, or auto for the nearest large airport within 30 nm (else the nearest with airline service).", example="KPDX")),
    _s("tracking", "Tracking", "location", "How far out the board looks, what counts as overhead, and how often the feed is asked.",
       S("radius_nm", "Tracking radius", "How far out the board, the flight card and the logbook look. The radar can be set to look further.", "nm", "15"),
       S("overhead_nm", "Overhead within", "An aircraft closer than this takes over the screen and is logged as a flyover.", "nm", "3.5"),
       S("max_overhead_alt_ft", "Overhead below", "Higher than this, an aircraft passing over isn't counted as overhead.", "ft", "45000"),
       S("poll_seconds", "Ask the feeds every", "How often positions are fetched. The free feeds ask for no less than about 3 seconds.", "s", "5", advanced=True, page="feeds"),
       S("receiver_seconds", "Ask your receiver every", "With your own receiver merged with the public feeds: how often your "
         "receiver is asked. It has no limit of its own, so its aircraft move on the screens as often as this; the public "
         "feeds are still asked only as often as above.", "s", "1", advanced=True, page="feeds"),
       S("when_idle", "With no screen open", "pause: ask only your own receiver, which costs nothing, so the logbook keeps what it hears (with no receiver, ask nothing); log: keep asking the public feed too, every 15 s, so the logbook is complete. No paid lookups or weather either way.", page="feeds"),
       S("idle_after_seconds", "No screen open after", "How long without a screen asking before CloudWall counts as unwatched.", "s", "90", advanced=True, page="feeds")),
    _s("source", "Position feeds", "feeds", "Where positions come from: readsb-style JSON, tried in order, failing over to the next.",
       S("urls", "Feeds", "Addresses with {lat}, {lon} and {radius} filled in, in the order to try. Your own receiver first, with merge on, to combine it with the public feeds.",
         example="http://127.0.0.1:18080/data/aircraft.json"),
       S("merge", "Combine your receiver with the public feeds", "On: the first feed is your receiver, asked every update alongside the public ones, the two combined (your receiver's fresher position where both see an aircraft)."),
       S("via_station", "Ask through your station", "auto: the networks that answer only their feeders are asked by your receiver's station, from your home address, where they know you; all: every public feed is asked that way; off: everything from this machine. Needs your receiver's station joined to this CloudWall (the Stations page)."),
       S("adsblol_key", "adsb.lol key", "A feeder's key from adsb.lol (adsb.lol/request): 7,200 requests a day instead of 500, and its feeders' feed from this machine.", secret=True, advanced=True),
       S("flyitaly_key", "Fly Italy ADSB key", "A key from Fly Italy ADSB, free by email; feeders who switch on its feeder perk may ask far more often.", secret=True, advanced=True)),
    _s("flightradar24", "Flightradar24", "routes", "Accurate live routes for airliners near the house, paid per lookup from a monthly allowance.",
       S("api_key", "API key", "Your Flightradar24 API token. Also taken from CLOUDWALL_FR24_KEY.", secret=True, costs="paid lookups start"),
       S("monthly_credits", "Credits a month", "What your plan includes each month (Explorer: 30000).", "credits", "30000"),
       S("safety_margin", "Held back", "The share of the allowance never used, so the month can't run out.", "share", "0.15", advanced=True),
       S("billing_day", "Plan renews on day", "The day of the month your plan renews (1 to 28).", example="1"),
       S("daily_limit", "Daily cap", "An extra cap per day; 0 for none (without a monthly figure, 300).", "credits", "0", advanced=True),
       S("mode", "When to look up", "always: every airliner heading for the house (recommended); fallback: only when the free route looks wrong.", costs="always spends more"),
       S("general_aviation", "Private aircraft too", "Also look up private aircraft; most have no route.", costs="spends more", advanced=True),
       S("sandbox", "Sandbox", "On with a sandbox token: free, but every route is the same sample data. Never leave on with a real key.", advanced=True)),
    _s("flightaware", "FlightAware", "routes", "The other paid route provider (AeroAPI), billed per lookup. If both have keys, Flightradar24 is used.",
       S("api_key", "API key", "Your AeroAPI key. Also taken from CLOUDWALL_FLIGHTAWARE_KEY.", secret=True, costs="paid lookups start"),
       S("monthly_limit", "Lookups a month", "What your plan allows each month; without one, 30 lookups a day.", "lookups", "0"),
       S("safety_margin", "Held back", "The share of the allowance never used.", "share", "0.15", advanced=True),
       S("billing_day", "Plan renews on day", "The day of the month your plan renews (1 to 28).", example="1"),
       S("daily_limit", "Daily cap", "An extra cap per day; 0 for none.", "lookups", "0", advanced=True),
       S("mode", "When to look up", "always or fallback, as for Flightradar24."),
       S("general_aviation", "Private aircraft too", "Also look up private aircraft.", advanced=True)),
    _s("opensky", "OpenSky Network", "routes", "Free, with an OpenSky account: where a flight took off, from the track OpenSky has of it, "
       "and an airframe's flights of the last two days. Asked only for the aircraft overhead, coming over or followed.",
       S("client_id", "API client ID", "From your OpenSky account page: create an API client there. Also taken from CLOUDWALL_OPENSKY_ID."),
       S("client_secret", "API client secret", "That API client's secret. Also taken from CLOUDWALL_OPENSKY_SECRET.", secret=True,
         costs="OpenSky lookups start"),
       S("daily_limit", "Requests a day", "The most CloudWall asks OpenSky in a day (UTC), whatever its credits allow; 0 for no limit of its own.",
         "requests", "400", advanced=True)),
    _s("map", "Maps", "maps", "The maps under the radar and behind the flight card's route, downloaded once and cached.",
       S("style", "Radar map", "The chart-style radar's map: dark or light grey streets, satellite, osm, an FAA chart (sectional, terminal, ifr-low, ifr-high), or off."),
       S("opacity", "Map strength", "How strongly the map shows under the radar, 0 to 1.", example="0.45"),
       S("route", "Route map", "The map behind the flight card's route: satellite, light, dark, osm, or off for the plain arc."),
       S("atc", "ATC radar chart", "A chart under the ATC-style radar (off: a controller's screen has only its video map)."),
       S("cache_mb", "Map tile cache limit", "The most disk the downloaded tiles may take, all maps together; the oldest go once a day to stay under it.", "MB", "2000", advanced=True, page="backups"),
       S("url", "Other tile service", "Any raster tile service's URL template ({z} {x} {y}); its key stays on the server.", secret=True, advanced=True),
       S("attribution", "Its credit", "The credit that tile service asks for.", advanced=True)),
    _s("logos", "Airline logos", "maps", "Logos on the flight card, downloaded once per airline.",
       S("enabled", "Airline logos", "Fetch and show airline logos."),
       S("url", "Logo source", "Where logos come from ({iata} is the airline's code).", advanced=True)),
    _s("extras", "Radar layers", "maps", "Fetched only while a screen is open.",
       S("military", "Military aircraft", "Military jets nearby that send their altitude but no position."),
       S("military_radius_nm", "Military within", "How far out to list them.", "nm", "40", advanced=True),
       S("military_url", "Military feed", "Where they come from.", advanced=True),
       S("tfr", "Flight restrictions", "Temporary flight restrictions from the FAA, on the radar and the Weather tab."),
       S("tfr_radius_nm", "Restrictions within", "How far out to show them.", "nm", "30", advanced=True),
       S("contrails", "Contrail forecast", "Whether aircraft overhead leave contrails, from upper-air temperature and humidity."),
       S("airports", "Airports around", "The reports and forecasts at the airports nearby, to choose from on the Weather tab's Reports."),
       S("airports_radius_nm", "Airports within", "How far out to show them.", "nm", "100", advanced=True),
       S("forecast_temps", "Temperature forecast", "The next day's temperatures from the GFS weather model, on the Weather tab's chart (an airport's own forecast gives none).")),
    _s("kiosk", "Wall panel", "panel", "The wall panel (/kiosk) has no buttons, so how it looks is set here.",
       S("place", "Place", "Which place it shows: a place's name; empty for the house."),
       S("view", "Layout", "card: the aircraft overhead across the whole screen; radar, map or sky beside it."),
       S("radar", "Radar style", "chart, or atc to draw it like an air traffic control screen."),
       S("tracks", "Tracks", "The selected aircraft's track, and lines to where aircraft will be in a minute."),
       S("range_nm", "Radar range", "0 for the tracking radius, or 20 or 30 to see further.", "nm", "0"),
       S("density", "Labels", "simple names the aircraft that matter; detailed every one."),
       S("quiet", "Quiet hours", "Hours when it shows only a dim clock and what's next, waking for something coming over, an emergency or a tap.", example="23:00-06:30")),
    _s("receiver", "Receiver", "adsb", "Your own ADS-B receiver, its live map and Coverage3D, as the board shows them.",
       S("url", "Its web server", "Where your receiver's web server (tar1090) answers from this machine. Empty: worked out from "
         "the first feed when combining is on (the tunnel's http://127.0.0.1:18080).", example="http://127.0.0.1:18080"),
       S("coverage_url", "Coverage3D", "Where Coverage3D answers from this machine. Empty: beside the receiver's (through the "
         "tunnel, http://127.0.0.1:18090).", example="http://127.0.0.1:18090", advanced=True),
       S("station_url", "Station", "Where the receiver's CloudWall station (its power, temperature, clock, SD card, stick "
         "and feeders) answers from this machine. Empty: beside the receiver's (through the tunnel, http://127.0.0.1:18095).",
         example="http://127.0.0.1:18095", advanced=True),
       S("home_url", "Its address at home", "The receiver's address on your home network (adsb.im's setup page and its own "
         "maps). The board links to these, for use at home; it never opens them to the internet.", example="http://192.168.3.3")),
    _s("radio", "Radio", "radio", "The VHF airband radio. Each station with a stick given to the radio writes RTLSDR-Airband's "
       "config from these, runs it while the radio is set to listen, and sends each call it hears here.",
       S("enabled", "Listen", "On: the sticks given to the radio listen to these channels, and the calls heard are kept "
         "and listed. Each station needs rtl_airband installed."),
       S("mode", "How the sticks listen", "parked: each stick hears the 2 MHz slice holding most of the channels below, all of "
         "them at once; scan: one stick hops through every channel, hearing one at a time."),
       S("channels", "Channels", "One a line: the frequency in MHz, then its name. Tower and approach first; 121.5 (guard) "
         "is added by itself.", example="118.700 PDX Tower"),
       S("groups", "Groups", "Channels heard together, one group a line: its name, then their frequencies. The Scanner tab "
         "makes and chooses them.", example="Towers: 118.700, 123.775", by="scanner"),
       S("group", "Listening to", "The group the sticks listen to, by its name. Empty: the channels picked below, or every channel.", by="scanner"),
       S("picked", "Channels picked", "With no group chosen, the channels the sticks listen to, by frequency: one to stay on "
         "it, several to scan them. Empty: every channel. The Scanner tab picks them.", example="118.700", by="scanner"),
       S("gain", "Gain", "How much the sticks amplify, from 0 to 49.6. Raise it if only nearby aircraft come through; lower "
         "it if calls are full of noise or other stations bleed in.", "dB", "30", advanced=True),
       S("squelch", "Squelch", "How far above the noise a signal must be to be kept as a call, in dB. 0: RTLSDR-Airband's own "
         "(about 9.5). Raise it (12 to 15) if calls are mostly static; lower it if quiet aircraft are missed.", "dB", "0", advanced=True),
       S("voice_filter", "Voice filter", "Each call cut to the band voices use (300 Hz to 3 kHz) before it is kept: less rumble, "
         "hum and hiss. Off: the audio as received."),
       S("ppm", "Frequency correction", "The sticks' own frequency error, in parts per million. 0 for most sticks with a "
         "TCXO; a cheap stick may need 30 to 60, found with a known signal.", "ppm", "0", advanced=True),
       S("keep_days", "Keep calls for", "How long the calls heard are kept here. A busy airport's channels take about 50 MB a day.",
         "days", "7", advanced=True)),
    _s("server", "Network", "access", "Who can reach CloudWall, and how.",
       S("host", "Listen on", "0.0.0.0 for every address (a home network); 127.0.0.1 for this machine only (behind Caddy or a tunnel).", costs="screens may lose it", advanced=True),
       S("port", "Port", "The port screens connect to.", example="5050", costs="every bookmark changes", advanced=True),
       S("key", "Private link", "With a key, CloudWall answers at <address>/k/<key>/: a password in the address. Make one from Access.", secret=True,
         costs="every screen needs the new link"),
       S("link_only", "Only at the private link", "On: with a key, every other address is turned away. Off: the private link is one "
         "more way in, and every other address answers as before, so keep a password on those (Caddy's).", costs="screens may lose it"),
       S("address", "Domain name", "The name Caddy serves it at (cloudwall.example.com), for the links it prints and the address stations join at.", example="cloudwall.example.com")),
    _s("storage", "Storage", "backups", "Where logbooks and caches live. Left empty, the install's own folders.",
       S("db_path", "Logbook file", "The house's logbook; each other place's is beside it.", advanced=True),
       S("cache_dir", "Cache folder", "Where map tiles and logos are kept.", advanced=True),
       S("backup_days", "Back up by itself every", "A backup of the settings, keys, stations and logbooks is made by itself this often, the last 7 kept. 0: only when you make one.",
         "days", "1"),
       S("keep_days", "Keep flyovers for", "Flyovers older than this are deleted from the logbook, a few times a day, and the space given back; 0 keeps them for ever. What counts as new to the house (a first sighting of a type or an airframe) counts only what is kept. The radio's calls have their own limit, on the Radio page.",
         "days", "365")),
    _s("health", "Alerts", "health", "CloudWall checks itself every 30 s; a problem that stops it working can also be sent to you.",
       S("notify_url", "Alert address", "A web address told when a major problem, or a receiver or the radio stopping, starts and ends: an ntfy.sh topic (sent as words), or a webhook (a JSON POST).",
         example="https://ntfy.sh/your-topic", secret=True)),
)

@dataclass(frozen=True)
class Page:
    id: str
    title: str
    group: str              # the menu's group it is listed under (GROUPS)
    icon: str
    parts: tuple = ()       # the checks' parts whose problems it shows


# The control board's map: its menu's groups and pages, in order. The board draws its menu, titles
# and search from this, and keeps no list of its own.
GROUPS = (("", ""), ("receivers", "Receivers"), ("watching", "Watching"), ("screens", "Screens"), ("upkeep", "Upkeep"))
P = Page
PAGES = (
    P("overview", "Overview", "", "home"),
    P("stations", "Stations", "receivers", "stations", ("receiver", "tunnel")),
    P("adsb", "ADS-B", "receivers", "receiver", ("receiver", "tunnel", "coverage3d")),
    P("radio", "Radio", "receivers", "radio", ("radio",)),
    P("location", "Location", "watching", "places", ("home",)),
    P("feeds", "Feeds", "watching", "feeds", ("feeds",)),
    P("routes", "Routes", "watching", "routes", ("routes",)),
    P("panel", "Wall panel", "screens", "look", ("display",)),
    P("maps", "Radar & maps", "screens", "positions", ("weather",)),
    P("access", "Access", "screens", "access", ("access", "caddy")),
    P("health", "Health", "upkeep", "problems"),
    P("backups", "Backups", "upkeep", "safekeeping", ("storage", "cache", "backup")),
    P("system", "System", "upkeep", "server", ("service", "install", "server", "system", "settings", "files", "clock")),
    P("settings", "All settings", "upkeep", "list"),
)
# a problem shown somewhere other than its part's pages: where its fix is
PROBLEM_PAGES = {"settings.placeholder": ("location",), "display.demo": ("feeds",), "receiver.same-serial": ("stations", "radio")}


def pages_of(code, part):
    """The pages a problem is shown on (besides Overview and Health, which show them all)."""
    if code in PROBLEM_PAGES:
        return list(PROBLEM_PAGES[code])
    part = (part or "").removeprefix("running: ")
    return [p.id for p in PAGES if part in p.parts]


def board():
    """The map as the board is sent it."""
    return {"groups": [{"id": g, "label": label, "pages": [{"id": p.id, "title": p.title, "icon": p.icon} for p in PAGES if p.group == g]}
                       for g, label in GROUPS],
            "parts": {part: [p.id for p in PAGES if part in p.parts] for p in PAGES for part in p.parts},
            "codes": {code: list(pages) for code, pages in PROBLEM_PAGES.items()}}


def describe(cfg):
    """The schema with this config's values, for the control board: secrets as {"set": bool} only."""
    out = []
    for sec in SECTIONS:
        items = []
        for st in sec.settings:
            default = config.DEFAULTS.get(sec.name, {}).get(st.key)
            value = cfg.get(sec.name, {}).get(st.key, default)
            choices = config.CHOICES.get((sec.name, st.key))
            span = config.BETWEEN.get((sec.name, st.key))
            kind = "secret" if st.secret else "choice" if choices else config.kind_of(sec.name, st.key)
            items.append(dict(asdict(st), kind=kind, choices=list(choices) if choices else None,
                              range=list(span) if span else None,
                              value={"set": bool(value)} if st.secret else value,
                              default=None if st.secret else default,
                              changed=(value != default) if not st.secret else bool(value), page=st.page or sec.page))
        out.append({"name": sec.name, "label": sec.label, "page": sec.page, "about": sec.about, "settings": items})
    return out


def find(section, key):
    for sec in SECTIONS:
        if sec.name == section:
            for st in sec.settings:
                if st.key == key:
                    return st
    return None


def starter():
    """The settings file a new CloudWall starts with: every setting at its default with what it
    does beside it, made from SECTIONS and config.DEFAULTS so it can't fall out of step with them.
    Settings with no default (and secrets) are written commented out, with an example."""
    out = ["# CloudWall settings. Every setting is optional: what is written here is the default.",
           "# The control board (/admin) changes these and explains each; restart CloudWall after editing by hand.", ""]
    for sec in SECTIONS:
        out.append(f"[{sec.name}]".ljust(23) + f"# {sec.about}")
        for st in sec.settings:
            default = config.DEFAULTS.get(sec.name, {}).get(st.key)
            words = st.help + (f" ({st.unit})" if st.unit else "")
            if isinstance(default, list):
                out += [f"{st.key} = [".ljust(23) + f"# {words}"] + [f"  {config._toml_value(v)}," for v in default] + ["]"]
            elif default is None or st.secret:
                shown = st.example if st.example else ""
                value = shown if re.fullmatch(r"-?[\d.]+|true|false", shown) else config._toml_value(shown)
                out.append(f"# {st.key} = {value}".ljust(23) + f"# {words}")
            else:
                out.append(f"{st.key} = {config._toml_value(default)}".ljust(23) + f"# {words}")
        out += NOTES.get(sec.name, []) + [""]
    return "\n".join(out)


# what a section may hold beyond its settings, said where a reader of the file would look
NOTES = {
    "airport": ["# Only for an airport CloudWall's tables don't have: iata, city, lat, lon. Smaller fields",
                "# nearby come from the tables too; to name your own, one [[airport.others]] each, with",
                "# code, name, city, lat, lon and elevation_ft."],
    "tracking": ["", "# More places to watch, such as a cabin (the desktop's menu adds them too): one [[places]] each,",
                 "# with a name and lat and lon, or a zip; its airport is chosen as [airport]'s is unless given."],
}
