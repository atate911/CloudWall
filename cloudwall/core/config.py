import contextlib
import copy
import fcntl
import logging
import math
import os
import re
import shutil
import tempfile
import threading
import tomllib
from pathlib import Path

from . import keys

log = logging.getLogger("cloudwall")


DEFAULTS = {
    "home": {
        # lat/lon: a placeholder
        "name": "Home",
        "lat": 45.5900,
        "lon": -122.4740,
        "elevation_ft": None,
    },
    "airport": {"icao": "auto"},
    "tracking": {
        "radius_nm": 15,
        "overhead_nm": 3.5,
        "max_overhead_alt_ft": 45000,
        "poll_seconds": 5,
        "receiver_seconds": 1,
        "when_idle": "pause",
        "idle_after_seconds": 90,
    },
    "source": {"urls": ["https://opendata.adsb.fi/api/v3/lat/{lat}/lon/{lon}/dist/{radius}",
                        "https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}"],
               "merge": False, "via_station": "auto", "adsblol_key": "", "flyitaly_key": ""},
    # monthly_credits (FR24) and monthly_limit (FlightAware): either name works for either (OPTIONAL)
    "flightradar24": {"api_key": "", "monthly_credits": 0, "safety_margin": 0.15, "billing_day": 1,
                      "daily_limit": 0, "mode": "always",
                      "general_aviation": False, "sandbox": False},
    "flightaware": {"api_key": "", "monthly_limit": 0, "safety_margin": 0.15, "billing_day": 1,
                    "daily_limit": 0, "mode": "always",
                    "general_aviation": False},
    "map": {"style": "dark", "opacity": 0.45, "url": "", "attribution": "", "route": "satellite", "atc": "off", "cache_mb": 2000},
    "logos": {"enabled": True, "url": ""},
    "extras": {"military": True, "military_radius_nm": 40, "military_url": "https://opendata.adsb.fi/api/v2/mil",
               "tfr": True, "tfr_radius_nm": 30, "contrails": True,
               "airports": True, "airports_radius_nm": 100, "forecast_temps": True},
    "kiosk": {"place": "", "view": "card", "radar": "chart", "tracks": True, "range_nm": 0, "density": "simple", "quiet": ""},
    "server": {"host": "0.0.0.0", "port": 5050, "key": "", "link_only": True, "address": ""},
    "storage": {"db_path": "", "cache_dir": "", "backup_days": 1, "keep_days": 365},
    "health": {"notify_url": ""},
    "radio": {"enabled": False, "mode": "parked", "channels": [], "groups": [], "group": "", "picked": [], "gain": 30.0, "squelch": 0,
              "voice_filter": True, "ppm": 0,
              "keep_days": 7},
    "receiver": {"url": "", "coverage_url": "", "station_url": "", "home_url": ""},
}


# sections and "section.key" settings read from the file as saved when used: no restart needed
LIVE = {"receiver", "radio", "health", "kiosk", "storage.backup_days", "storage.keep_days"}


def is_live(section, key=None):
    return section in LIVE or (key is not None and f"{section}.{key}" in LIVE)


class Saved:
    """The file as saved now, for LIVE settings; an unreadable file keeps the last good read."""

    def __init__(self, running):
        self.running, self.stamp, self.read = running, None, None
        self.lock = threading.Lock()

    def cfg(self):
        path = self.running.get("_path")
        if not path:
            return self.running
        with self.lock:
            try:
                st = os.stat(path)
            except OSError:
                return self.read or self.running
            stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
            if stamp != self.stamp:
                try:
                    self.read = load(path)
                except Exception:
                    self.read = self.read or self.running
                self.stamp = stamp
            return self.read

    def section(self, name):
        return self.cfg().get(name) or {}


def without_live(cfg, section):
    return {k: v for k, v in (cfg.get(section) or {}).items() if f"{section}.{k}" not in LIVE}

# settings with no default ([airport] isn't checked by name)
NUMBER = (int, float)
OPTIONAL = {
    "home": {"zip": (str, int), "elevation_ft": NUMBER},
    "source": {"url": str},
    "flightradar24": {"monthly_limit": NUMBER},
    "flightaware": {"monthly_credits": NUMBER},
    "map": {"atc": str},
}
CHOICES = {
    ("kiosk", "view"): ("card", "radar", "map", "sky"),
    ("kiosk", "radar"): ("chart", "atc"),
    ("kiosk", "density"): ("simple", "detailed"),
    ("tracking", "when_idle"): ("pause", "log"),
    ("source", "via_station"): ("auto", "all", "off"),
    ("radio", "mode"): ("parked", "scan"),
    ("flightradar24", "mode"): ("always", "fallback"),
    ("flightaware", "mode"): ("always", "fallback"),
    ("map", "style"): ("dark", "light", "satellite", "streets", "osm", "sectional", "terminal", "ifr-low", "ifr-high",
                       "custom", "off"),
    ("map", "route"): ("satellite", "dark", "light", "streets", "osm", "off"),
    ("map", "atc"): ("off", "ifr-low", "ifr-high", "sectional", "terminal"),
}
BETWEEN = {("map", "opacity"): (0, 1), ("storage", "backup_days"): (0, 30), ("storage", "keep_days"): (0, 3650), ("kiosk", "range_nm"): (0, 30), ("map", "cache_mb"): (0, 10 ** 6),
           ("flightradar24", "safety_margin"): (0, 0.9), ("flightaware", "safety_margin"): (0, 0.9),
           ("flightradar24", "billing_day"): (1, 28), ("flightaware", "billing_day"): (1, 28),
           ("home", "lat"): (-90, 90), ("home", "lon"): (-180, 180),
           # the free feeds allow about one request a second and reach 250 nm
           ("tracking", "poll_seconds"): (1, 3600), ("tracking", "radius_nm"): (1, 250),
           ("tracking", "receiver_seconds"): (0.5, 60),
           ("tracking", "idle_after_seconds"): (10, 86400),
           ("flightradar24", "monthly_credits"): (0, 10 ** 9), ("flightradar24", "monthly_limit"): (0, 10 ** 9),
           ("flightradar24", "daily_limit"): (0, 10 ** 9), ("flightaware", "monthly_limit"): (0, 10 ** 9),
           ("flightaware", "monthly_credits"): (0, 10 ** 9), ("flightaware", "daily_limit"): (0, 10 ** 9),
           ("extras", "military_radius_nm"): (0, 250), ("extras", "tfr_radius_nm"): (0, 250),
           ("extras", "airports_radius_nm"): (10, 150),
           ("radio", "gain"): (0, 49.6), ("radio", "squelch"): (0, 40), ("radio", "ppm"): (-200, 200), ("radio", "keep_days"): (1, 365)}
WHOLE = {("flightradar24", "billing_day"), ("flightaware", "billing_day"), ("radio", "ppm"), ("radio", "keep_days"),
         ("storage", "keep_days")}
MORE_THAN_ZERO = {"tracking": ("radius_nm", "overhead_nm", "max_overhead_alt_ft", "poll_seconds", "idle_after_seconds")}


_said = set()
_reading = [None]           # the file being read: each warning once per file


def _warn(fmt, *args):
    text = fmt % args if args else fmt
    key = (_reading[0], text)
    if _reading[0] is None or key not in _said:
        _said.add(key)
        log.warning("%s", text)


def _fits(v, want):
    """bools aren't numbers here."""
    kinds = want if isinstance(want, tuple) else (want,)
    return isinstance(v, kinds) and (bool in kinds or not isinstance(v, bool))


# MHz (118.000 to 136.975), then a name
CHANNEL = re.compile(r"^\s*1(1[89]|2\d|3[0-6])\.\d{1,3}(\s+\S.*)?$")
# "Towers: 118.700, 123.775"
_MHZ = r"1(1[89]|2\d|3[0-6])\.\d{1,3}"
GROUP = re.compile(rf"^\s*[^:]{{1,40}}:\s*{_MHZ}(\s*,\s*{_MHZ})*\s*$")


def check(section, values, problems=None):
    """Raises ValueError on a wrong type; an unknown name only warns. True if the section is taken
    in. A bad word or range raises too, unless `problems` is a list (reading to run): then it is
    dropped from values (default applies) and noted, so a stricter update never stops a working
    CloudWall. Lower-cases CHOICES words in place."""
    if section == "places":
        if not isinstance(values, list) or not all(isinstance(v, dict) for v in values):
            raise ValueError("places must be [[places]] sections, one for each place")
        return True
    if section not in DEFAULTS:
        if isinstance(values, dict):
            _warn("config: [%s] isn't a section CloudWall knows: left out", section)
        else:
            _warn("config: %s is set outside any section (settings go under a [section] heading): left out", section)
        return False
    if not isinstance(values, dict):
        raise ValueError(f"{section} must be a section: write [{section}] and its settings on the lines under it")
    if section == "airport":
        return True
    for key, v in values.items():
        default = DEFAULTS[section].get(key)
        want = OPTIONAL.get(section, {}).get(key)
        if want is None and default is not None:
            want = type(default) if isinstance(default, bool) or not isinstance(default, NUMBER) else NUMBER
        if want is None:
            _warn("config: [%s] %s isn't a setting CloudWall knows (a typo?): it has no effect", section, key)
            continue
        if not _fits(v, want):
            words = {bool: "true or false", str: "text in quotes", list: "a list", NUMBER: "a number"}.get(want, "text or a number")
            raise ValueError(f"[{section}] {key} must be {words}, not {v!r}")
        if isinstance(v, float) and not math.isfinite(v):
            raise ValueError(f"[{section}] {key} must be a number, not {v!r}")
        if key in MORE_THAN_ZERO.get(section, ()) and v <= 0:
            raise ValueError(f"[{section}] {key} must be more than 0, not {v!r}")
    for key, v in list(values.items()):
        words = CHOICES.get((section, key))
        wrong = None
        if words and isinstance(v, str) and v.lower() in words:
            values[key] = v.lower()
        elif words:
            listed = ", ".join(f'"{w}"' for w in words[:-1]) + f' or "{words[-1]}"'
            wrong = f"[{section}] {key} must be {listed}, not {v!r}"
        span = BETWEEN.get((section, key))
        if span and isinstance(v, NUMBER) and not span[0] <= v <= span[1]:
            wrong = f"[{section}] {key} must be from {span[0]} to {span[1]}, not {v!r}"
        if (section, key) in WHOLE and isinstance(v, float) and v != int(v):
            wrong = f"[{section}] {key} must be a whole number, not {v!r}"
        if wrong and problems is None:
            raise ValueError(wrong)
        if wrong:
            del values[key]
            problems.append(f"{wrong}: left out, so it is {DEFAULTS[section].get(key)!r}, the default")
    if section == "kiosk" and not re.fullmatch(r"\s*|\s*([01]?\d|2[0-3]):[0-5]\d\s*-\s*([01]?\d|2[0-3]):[0-5]\d\s*", str(values.get("quiet", ""))):
        raise ValueError(f'[kiosk] quiet must be a span of hours like "23:00-06:30", or "" for none, not {values["quiet"]!r}')
    if section == "server" and "port" in values and not (isinstance(values["port"], int) and 0 < values["port"] < 65536):
        raise ValueError(f"[server] port must be a whole number from 1 to 65535, not {values['port']!r}")
    if section == "server" and keys.problem(values.get("key", "")):
        raise ValueError(f"[server] key {keys.problem(values['key'])}")
    if section == "radio" and "channels" in values:
        bad = [c for c in values["channels"] if not isinstance(c, str) or not CHANNEL.match(c)]
        if bad:
            raise ValueError(f'[radio] channels are written as their frequency in MHz, then their name ("118.700 PDX Tower"), not {bad[0]!r}')
    if section == "radio" and "picked" in values:
        bad = [m for m in values["picked"] if not isinstance(m, str) or not re.fullmatch(rf"\s*{_MHZ}\s*", m)]
        if bad:
            raise ValueError(f'[radio] picked is a list of frequencies in MHz ("118.700"), not {bad[0]!r}')
    if section == "radio" and "groups" in values:
        bad = [g for g in values["groups"] if not isinstance(g, str) or not GROUP.match(g)]
        if bad:
            raise ValueError(f'[radio] groups are written as a name, then their frequencies ("Towers: 118.700, 123.775"), not {bad[0]!r}')
    if section == "source" and "urls" in values and not (values["urls"] and all(isinstance(u, str) for u in values["urls"])):
        raise ValueError("[source] urls must be a list of at least one address, each in quotes")
    return True


def _xdg(var, fallback):
    return Path(os.environ.get(var) or Path.home() / fallback) / "cloudwall"


def user_config_path():
    return _xdg("XDG_CONFIG_HOME", ".config") / "config.toml"


def data_dir():
    return Path(os.environ["CLOUDWALL_DATA"]) if os.environ.get("CLOUDWALL_DATA") else _xdg("XDG_DATA_HOME", ".local/share")


def default_db_path():
    return data_dir() / "cloudwall.db"


def logbook_path(db, pid):
    """A place's logbook other than the first's (db), beside it."""
    p = Path(db)
    return p.with_name(f"{p.stem}-{pid}{p.suffix or '.db'}")


def logbook_files(db):
    """The SQLite files kept beside the first place's logbook (db): it, every other place's by
    logbook_path's naming (a removed place's too: it may come back), the <logbook>-moved-<date> copies
    a moved home's history was set aside in, and health.db. Not calls.db, nor another program's."""
    db = Path(db).expanduser()
    if not db.parent.is_dir():
        return []
    other = re.compile(rf"{re.escape(db.stem)}-[a-z0-9]+(-[a-z0-9]+)*{re.escape(db.suffix or '.db')}")
    return sorted(f for f in db.parent.iterdir() if f.name != "calls.db" and f.is_file()
                  and (f.name in (db.name, "health.db") or other.fullmatch(f.name)))


def cache_dir(cfg, db):
    if os.environ.get("CLOUDWALL_CACHE"):
        return Path(os.environ["CLOUDWALL_CACHE"])
    if cfg["storage"].get("cache_dir"):
        return Path(cfg["storage"]["cache_dir"]).expanduser()
    return Path(db).parent if db != ":memory:" else data_dir()


INSTALLED = Path("/etc/cloudwall/config.toml")
INSTALLED_UNIT = Path("/etc/systemd/system/cloudwall.service")


def find(path=None):
    """The system install's file goes ahead of ./config.toml: a checkout keeps a stale one."""
    if path:
        return Path(path)
    if os.environ.get("CLOUDWALL_CONFIG"):
        return Path(os.environ["CLOUDWALL_CONFIG"])
    if INSTALLED_UNIT.exists() and INSTALLED.exists():
        return INSTALLED
    for p in (Path("config.toml"), user_config_path()):
        if p.exists():
            return p
    return None


def load(path=None):
    cfg = copy.deepcopy(DEFAULTS)
    path = find(path)
    if path and not path.exists():
        raise ValueError("no such file (cloudwall --init-config writes one to start from)")
    problems = []
    _reading[0] = str(Path(path).resolve()) if path else None
    if path:
        with open(path, "rb") as f:
            for section, values in tomllib.load(f).items():
                if section == "home" and isinstance(values, dict) and len({"lat", "lon"} & values.keys()) == 1:
                    given, missing = ("lat", "lon") if "lat" in values else ("lon", "lat")
                    raise ValueError(f"[home] has {given} but no {missing}: give both, or neither to place the house "
                                     "by its ZIP code")
                if not check(section, values, problems):
                    continue
                if section == "places":
                    cfg["places"] = [dict(v) for v in values] if isinstance(values, list) else []
                elif section == "airport" and "icao" in values:
                    cfg["airport"] = dict(values)    # no defaults carry over
                elif section == "home" and "zip" in values and "lat" not in values and "lon" not in values:
                    cfg["home"] = dict(values, name=values.get("name", "Home"))   # by ZIP, not the placeholder
                elif section == "home" and "zip" in values:
                    _warn("config: [home] gives both zip and lat/lon: lat/lon are used and the ZIP code "
                                "ignored (take out lat and lon to be placed by the ZIP code)")
                    cfg["home"].update(values)
                else:
                    cfg.setdefault(section, {}).update(values)
    src = cfg["source"]
    if src.get("url"):                      # legacy single-feed setting: tried first
        src["urls"] = [src["url"]] + [u for u in src["urls"] if u != src["url"]]
    cfg["_path"] = str(path) if path else None
    cfg["_problems"] = problems
    for p in problems:
        _warn("config: %s", p)
    return cfg


def kind_of(section, key):
    default = DEFAULTS.get(section, {}).get(key)
    if isinstance(default, bool):
        return "bool"
    if isinstance(default, (int, float)):
        return "number"
    if isinstance(default, list):
        return "list"
    want = OPTIONAL.get(section, {}).get(key)
    if want is not None:
        kinds = want if isinstance(want, tuple) else (want,)
        if str in kinds:
            return "text"
        if int in kinds or float in kinds:
            return "number"
    return "text"


def _toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    raise ValueError(f"can't write {v!r} into the config")


def _setting_end(lines, at, end):
    """A list may run over several lines."""
    for stop in range(at, end):
        try:
            tomllib.loads("\n".join(lines[at:stop + 1]))
            return stop
        except tomllib.TOMLDecodeError:
            pass
    return at


_saving = threading.Lock()


@contextlib.contextmanager
def _one_save_at_a_time(path):
    """Held across a save's read, change and write, by the server's threads and the command line alike."""
    lock = path.with_name(path.name + ".lock")
    with _saving:
        fd = os.open(lock, os.O_RDONLY | os.O_CREAT, 0o600)
        try:
            if os.geteuid() == 0 and path.exists():     # root's lock mustn't shut the service out
                st = path.stat()
                os.fchown(fd, st.st_uid, st.st_gid)
                os.fchmod(fd, st.st_mode & 0o660)
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _replace(path, new, st):
    """Atomic, through a temp file of its own; keeps the file's owner and its mode, less others'."""
    mode = (st.st_mode & 0o770) if st else 0o600
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(new)
        os.chmod(tmp, mode)
        if st and os.geteuid() == 0:         # root rewriting the service's file: it stays the service's
            os.chown(tmp, st.st_uid, st.st_gid)
        if st:
            shutil.copy2(path, path.with_name(path.name + ".before"))
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_setting(path, section, key, value):
    """Keeps every other line and comment. Writes only if the result parses, gives the value and
    passes check(). Atomic, owner/group-only (may hold keys); old file kept as .before."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _one_save_at_a_time(path):
        text = path.read_text() if path.exists() else ""
        _replace(path, _with_setting(path, text, section, key, value), path.stat() if path.exists() else None)


def _with_setting(path, text, section, key, value):
    lines = text.splitlines()
    line = f"{key} = {_toml_value(value)}"
    is_key = re.compile(rf"^\s*{re.escape(key)}\s*=")
    is_section = re.compile(r"^\s*\[")
    head = next((i for i, l in enumerate(lines) if re.match(rf"^\s*\[{re.escape(section)}\]\s*(#.*)?$", l)), None)
    if head is None:
        lines += ([""] if lines and lines[-1].strip() else []) + [f"[{section}]", line]
    else:
        end = next((i for i in range(head + 1, len(lines)) if is_section.match(lines[i])), len(lines))
        at = next((i for i in range(head + 1, end) if is_key.match(lines[i])), None)
        if at is not None:
            stop = _setting_end(lines, at, end)
            m = re.match(r'^\s*[\w-]+\s*=\s*(?:"(?:[^"\\]|\\.)*"|[^#"]*?)(\s+#.*)?$', lines[at]) if stop == at else None
            lines[at:stop + 1] = [line + (m.group(1) or "" if m else "")]
        else:
            # after the last setting, ahead of the next section's leading comments
            last = max((i for i in range(head, end) if lines[i].strip() and not lines[i].lstrip().startswith("#")), default=head)
            lines.insert(last + 1, line)
    new = "\n".join(lines) + "\n"
    try:
        got = tomllib.loads(new)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"{path} would no longer read as TOML: {e}") from None
    if got.get(section, {}).get(key) != value:
        raise ValueError(f"{path}: couldn't set [{section}] {key} (it reads {got.get(section, {}).get(key)!r})")
    # only the setting written is checked strictly: a tolerated bad word elsewhere mustn't refuse this one
    check(section, {k: v for k, v in got[section].items() if k == key or (section, k) not in CHOICES and (section, k) not in BETWEEN})
    return new


HALF_HOME = ("Latitude and longitude are saved together: use Move it on the map to give both, or take both out to "
             "place the house by its ZIP code")


def write_home(path, given):
    """given: [home] "lat" and "lon", or one of them, each a number or None (taken out); one not given stays as
    the file has it. Both are written in one change of the file, as half a home won't start (load)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _one_save_at_a_time(path):
        text = path.read_text() if path.exists() else ""
        home = tomllib.loads(text).get("home") or {}
        want = {k: given[k] if k in given else home.get(k) for k in ("lat", "lon")}
        if (want["lat"] is None) != (want["lon"] is None):
            raise ValueError(HALF_HOME)
        if want["lat"] is not None:
            check("home", dict(want))
        new = text
        for key, value in want.items():
            if value is not None:
                new = _with_setting(path, new, "home", key, value)
            elif key in home:
                new = _without_setting(path, new, "home", key)
        if new != text:
            _replace(path, new, path.stat() if path.exists() else None)


# too plain to say where a stray setting belongs
GENERIC = {"name", "enabled", "url", "urls", "key", "host", "port", "mode", "style", "path"}


def known(section, key):
    if section == "airport":
        return True
    return key in DEFAULTS.get(section, {}) or key in OPTIONAL.get(section, {})


def strays(path):
    """Settings that do nothing: [{section, key, value, belongs}]; belongs: the one section
    that has that name, else None."""
    path = Path(path) if path else None
    if not path or not path.exists():
        return []
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return []
    out = []
    for section, values in data.items():
        if section == "places" or not isinstance(values, dict):
            continue
        for key, v in values.items():
            if section in DEFAULTS and known(section, key):
                continue
            homes = [sec for sec in DEFAULTS if sec not in ("airport", "places") and known(sec, key)]
            out.append({"section": section, "key": key, "value": v,
                        "belongs": homes[0] if len(homes) == 1 and key not in GENERIC else None})
    return out


def remove_setting(path, section, key):
    path = Path(path)
    with _one_save_at_a_time(path):
        _replace(path, _without_setting(path, path.read_text(), section, key), path.stat())


def _without_setting(path, text, section, key):
    lines = text.splitlines()
    head = next((i for i, l in enumerate(lines) if re.match(rf"^\s*\[{re.escape(section)}\]\s*(#.*)?$", l)), None)
    if head is None:
        raise ValueError(f"there's no [{section}] in {path}")
    end = next((i for i in range(head + 1, len(lines)) if re.match(r"^\s*\[", lines[i])), len(lines))
    at = next((i for i in range(head + 1, end) if re.match(rf"^\s*{re.escape(key)}\s*=", lines[i])), None)
    if at is None:
        raise ValueError(f"[{section}] {key} isn't in {path}")
    stop = _setting_end(lines, at, end)
    del lines[at:stop + 1]
    end -= stop + 1 - at
    if not any(lines[i].strip() and not lines[i].lstrip().startswith("#") for i in range(head + 1, end)):
        del lines[head:end]
    new = "\n".join(lines).rstrip("\n") + "\n"
    try:
        got = tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        raise ValueError(f"[{section}] {key} runs over several lines: take it out of {path} by hand") from None
    if key in got.get(section, {}):
        raise ValueError(f"[{section}] {key} is set twice in {path}: take it out by hand")
    return new


def init(path=None):
    path = Path(path) if path else user_config_path()
    if path.exists():
        return path, False
    path.parent.mkdir(parents=True, exist_ok=True)
    from . import schema             # lazy: schema imports this module
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)      # will hold keys
    with os.fdopen(fd, "w") as f:
        f.write(schema.starter())
    return path, True
