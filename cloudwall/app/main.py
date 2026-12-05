"""Start-up (`cloudwall`): reads the settings, builds the stores, shared services, places and the
HTTP server, and joins them together."""
import argparse
import logging
import os
import sys
import time
from pathlib import Path

from .. import __version__
from ..core import config, keys, logs
from ..gather import demo, feeds
from ..operate import cli, privatelink
from ..reference import aggregators, placing
from ..gather.flightaware import FlightAware
from ..gather.flightradar24 import Flightradar24
from ..gather.opensky import OpenSky
from ..serve.server import make_server
from ..gather.logos import Logos
from .place import AnyActivity, Place, Places
from .admin import Admin
from .watch import Watch, sd_notify
from ..memory.incidents import Incidents
from ..gather.charts import Charts
from ..gather.tiles import keep_tidy
from ..gather.enrich import KINDS, Enricher
from ..gather.shared import Shared
from ..core.db import another_places
from ..memory.store import Store

log = logging.getLogger("cloudwall")


def load_settings(path):
    """(cfg, from_good): the file's settings, or, when it can't be used, the last copy that started
    (<file>.good), said loudly. Without such a copy, exits naming the mistake."""
    try:
        cfg = config.load(path)
        placing.places(cfg)                    # a place it can't work out is a mistake in the file too
        return cfg, False
    except (ValueError, OSError) as e:         # TOML's own errors are ValueErrors too
        file = config.find(path)
        good = Path(f"{file}.good") if file else None
        if not good or not good.exists():
            raise SystemExit(f"cloudwall: {file}: {e}")
        cfg = config.load(good)
        cfg["_path"] = str(file)               # the file to mend, not the copy
        cfg["_problems"].insert(0, f"{file} can't be used ({e}): running on the last settings that started, {good}")
        log.error("config: %s", cfg["_problems"][0])
        return cfg, True


def keep_good(path):
    """A copy of a settings file that started, beside it, as <file>.good."""
    if not path:
        return
    try:
        p, good = Path(path), Path(f"{path}.good")
        if not good.exists() or good.read_bytes() != p.read_bytes():
            tmp = good.with_name(good.name + ".tmp")
            tmp.write_bytes(p.read_bytes())
            os.chmod(tmp, p.stat().st_mode & 0o770)
            tmp.replace(good)
    except OSError as e:
        log.info("config: couldn't keep a copy of the settings that started (%s)", e)


def main():
    if sys.argv[1:2] == ["station"]:          # cloudwall station: a receiver's own state, for the wall
        from .station import main as station_main
        station_main(sys.argv[2:])
        return
    if cli.is_command(sys.argv[1:]):          # cloudwall install | doctor | backup | ...
        cli.main(sys.argv[1:])
        return
    ap = argparse.ArgumentParser(prog="cloudwall", description="Flight board for the sky over your house",
                                 epilog="Setting up and looking after it: cloudwall {%s} --help" % ",".join(cli.COMMANDS + ("station",)))
    ap.add_argument("--config", help="path to config.toml (default: ./config.toml if present)")
    ap.add_argument("--demo", action="store_true", help="simulated traffic, no network needed")
    ap.add_argument("--host", help="address to listen on (default 0.0.0.0)")
    ap.add_argument("--port", type=int, help="port to listen on (default 5050)")
    ap.add_argument("--db", help="override the logbook database path")
    ap.add_argument("--new-key", action="store_true",
                    help="print a fresh key for a private link and exit (--private-link sets one up for you)")
    ap.add_argument("--private-link", nargs="?", const="", choices=["", "also", "only", "new", "show", "off", "url"],
                    metavar="also|only|new|show|off|url",
                    help="set up a private link, to reach CloudWall from outside the house: makes a key and writes it "
                         "into the config file, restarts the service if it runs as one, and prints the links to open "
                         "(with no word: shows the link if there is one, makes one if not). also: the link is one more "
                         "way in, every other address keeps answering behind Caddy's password, and Caddy lets the link "
                         "past it; only: the link is the only way in; new: a fresh key, ending the old link; off: no "
                         "link, as on a home network")
    ap.add_argument("--init-config", action="store_true",
                    help="write a starter config file (to --config, or the user config dir) and exit")
    ap.add_argument("--version", action="version", version=f"cloudwall {__version__}")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logs.attach()                          # for the control board's System page

    if args.new_key:
        key = keys.new_key()
        print(f'{key}\n\nPut it in the config file, under [server]:\n\n    key = "{key}"\n\n'
              f"and restart CloudWall. It then answers only at  <its address>/k/{key}/  (the wall panel at\n"
              f".../k/{key}/kiosk): open that once on each screen and keep it as a bookmark or favourite.\n"
              f"(`cloudwall --private-link` does all of that for you.)")
        return
    if args.private_link is not None:
        privatelink.private_link(args.config, args.private_link)
        return
    if args.init_config:
        path, created = config.init(args.config)
        print(f"{'Wrote' if created else 'Already exists, left unchanged:'} {path}")
        return

    cfg, from_good = load_settings(args.config)
    # the command line wins over the file; _cli tells the control board it isn't a saved setting awaiting restart
    if args.host:
        cfg["server"]["host"] = args.host
        cfg.setdefault("_cli", []).append("server.host")
    if args.port:
        cfg["server"]["port"] = args.port
        cfg.setdefault("_cli", []).append("server.port")
    try:
        place_cfgs = placing.places(cfg)
    except ValueError as e:
        raise SystemExit(f"cloudwall: {e}")
    db = args.db or (":memory:" if args.demo else cfg["storage"]["db_path"] or config.default_db_path())
    if db != ":memory:":
        Path(db).expanduser().parent.mkdir(parents=True, exist_ok=True)
        db = str(Path(db).expanduser())
    if args.db and db != ":memory:":           # so the control board's storage and backups are of these logbooks
        cfg["storage"]["db_path"] = db
        cfg.setdefault("_cli", []).append("storage.db_path")

    first_id = place_cfgs[0]["place"]["id"]

    def db_for(pid):
        """The first place keeps the logbook it always had; each other place gets its own beside it."""
        if db == ":memory:" or pid == first_id:
            return db
        p = Path(db)
        return str(p.with_name(f"{p.stem}-{pid}{p.suffix or '.db'}"))

    store0 = Store(db_for(first_id))
    tiles_dir = config.cache_dir(cfg, db) / "tiles"
    charts = Charts(cfg, tiles_dir)
    keep_tidy(tiles_dir, cfg["map"]["cache_mb"])
    logos = Logos(cfg, tiles_dir.parent / "logos")
    # shared by every place, kept in the first place's file: one paid provider and budget, one lookup cache
    providers = [Flightradar24(cfg, store0), FlightAware(cfg, store0)]
    fa = next((p for p in providers if p.enabled), None)    # first one with a key wins
    opensky = OpenSky(cfg)
    shared = Shared(Enricher(store0, demo=demo.Demo() if args.demo else None, live=fa, opensky=opensky))
    named = len(place_cfgs) > 1 or not args.demo   # place names in the log

    # the networks your receiver's station asks for this wall (gather/feeds.Relay), and the keys set for any
    src = cfg["source"]
    relay = feeds.Relay(src.get("via_station") or "auto")
    feed_keys = {a.host: {a.key_header: src[a.key_setting]} for a in aggregators.CATALOGUE
                 if a.url and a.key_setting and src.get(a.key_setting)}

    def make_place(pc):
        pid = pc["place"]["id"]
        store = store0 if pid == first_id else Store(db_for(pid))
        store.claim(pc["home"])
        if store is not store0:
            store.forget(KINDS)            # lookups from when each place kept its own
        if args.demo:
            source = demo.Demo()
        elif src.get("merge") and len(src["urls"]) > 1:
            # your receiver every receiver_seconds; the public feeds no oftener than poll_seconds
            source = feeds.Merged(src["urls"], every=cfg["tracking"]["receiver_seconds"],
                                  public_every=cfg["tracking"]["poll_seconds"], relay=relay, keys=feed_keys)
        else:
            source = feeds.Feeds(src["urls"], relay=relay, keys=feed_keys, pace_s=cfg["tracking"]["poll_seconds"])
        return Place(pc, store, source, shared, demo=args.demo, named=named)

    # screen-added places are saved beside the logbook; a new one never gets an id whose leftover logbook is another place's
    places = Places(cfg, make_place, None if db == ":memory:" else Path(db).with_name("places.json"),
                    elsewhere=lambda pid, home: db != ":memory:" and another_places(db_for(pid), home))
    for pc in place_cfgs:
        places.add_config(pc)
    places.load_saved()

    def map_around_every_place():
        charts.homes = [p.cfg["home"] for p in places]
    map_around_every_place()
    places.on_change = map_around_every_place
    for place in places:
        if not place.added:            # saved ones started as they were added
            place.start()
    if fa:
        fa.start(AnyActivity(places))
    server = make_server(cfg, places, charts, logos)
    if not from_good and not args.demo:
        keep_good(cfg["_path"])
    log.info("CloudWall %s on http://%s:%s (source: %s)", __version__, cfg["server"]["host"], cfg["server"]["port"],
             places.first.source.name)
    for place in places:
        log.info("place %s: %s, airport %s | logbook: %s", place.id, place.name, place.cfg["airport"]["icao"],
                 db_for(place.id))
    if fa and not args.demo:
        b = fa.budget()
        log.info("live routes: %s (%s mode) - %s", fa.label, fa.mode,
                 f"{b['period_used']} of {b['period_budget']} {fa.unit} used this billing period "
                 f"({fa.margin:.0%} of {fa.monthly_limit} held back), today's allowance {b['daily_limit']}"
                 if b["period_budget"] is not None else f"up to {b['daily_limit']} {fa.unit} a day")
    else:
        log.info("live routes: off (free route database only)")
    log.info("OpenSky: %s", f"on, up to {opensky.daily_limit or 'its credits'} requests a day" if opensky.enabled
             else "off (no API client set)")
    log.info("radar map: %s; ATC radar chart: %s (cached in %s)", charts.map.style if charts.map.enabled else "off",
             charts.atc.style if charts.atc else "off", tiles_dir)
    log.info("config: %s", cfg["_path"] or "built-in defaults")
    if cfg["server"]["key"]:
        # the key itself is not logged: logs are read by more people and kept longer than the config
        log.info("private link: answering %s (cloudwall --private-link show prints the links)",
                 "only under /k/<key>/" if cfg["server"]["link_only"] else
                 "under /k/<key>/ and at every other address too (keep a password in front of those)")
    incidents = Incidents(":memory:" if db == ":memory:" else str(Path(db).with_name("health.db")))
    incidents.close_all(time.time())
    # the stations joined to this wall (memory/stations.py): the machines with antennas, reporting in
    from ..memory.stations import Stations
    stations = Stations(None if db == ":memory:" else Path(db).with_name("stations.json"))
    watch = Watch(cfg, places, fa, demo=args.demo, code_changed=server.code_changed, incidents=incidents,
                  data_dir=None if db == ":memory:" else Path(db).parent, cache_dir=tiles_dir.parent, stations=stations,
                  opensky=opensky)
    server.watch = watch
    # the radio's calls, as the stations send them (memory/calls.py)
    from ..memory.calls import Calls
    calls = Calls(":memory:" if db == ":memory:" else str(Path(db).with_name("calls.db")))
    watch.calls = calls
    # the frequencies of the airports nearby, for choosing the radio's channels (gather/frequencies.py)
    from ..gather.frequencies import Frequencies
    frequencies = Frequencies(tiles_dir.parent / "frequencies")
    server.admin = Admin(cfg, places, watch, store0, incidents, fa, demo=args.demo, stations=stations, calls=calls,
                         frequencies=frequencies, relay=relay, opensky=opensky)
    watch.start()
    sd_notify("READY=1")                   # systemd Type=notify
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
