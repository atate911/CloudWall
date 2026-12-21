import argparse
import logging
import signal
import sys
import time
from pathlib import Path

from .. import __version__
from ..core import config, files, keys, logs
from ..gather import demo, feeds
from ..operate import cli, privatelink
from ..reference import aggregators, placing
from ..gather.flightaware import FlightAware
from ..gather.flightradar24 import Flightradar24
from ..serve.server import make_server
from ..gather.logos import Logos
from .place import AnyActivity, Place, Places, take_logbook
from .roads import Road, Roads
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
    """(cfg, from_good): falls back to <file>.good, the last copy that started."""
    try:
        cfg = config.load(path)
        placing.places(cfg)                    # an unworkable place is a mistake in the file too
        return cfg, False
    except (ValueError, OSError) as e:         # TOML's own errors are ValueErrors too
        file = config.find(path)
        good = Path(f"{file}.good") if file else None
        if not good or not good.exists():
            raise SystemExit(f"cloudwall: {file}: {e}")
        try:
            cfg = config.load(good)
        except (ValueError, OSError):
            raise SystemExit(f"cloudwall: {file}: {e}") from None
        cfg["_path"] = str(file)               # the file to mend, not the copy
        cfg["_problems"].insert(0, f"{file} can't be used ({e}): running on the last settings that started, {good}")
        log.error("config: %s", cfg["_problems"][0])
        return cfg, True


def keep_good(path):
    if not path:
        return
    try:
        p, good = Path(path), Path(f"{path}.good")
        if not good.exists() or good.read_bytes() != p.read_bytes():
            files.write_whole(good, p.read_bytes(), p.stat().st_mode & 0o770)
    except OSError as e:
        log.info("config: couldn't keep a copy of the settings that started (%s)", e)


def close_up(places, books):
    """Each place's threads stopped, then every database closed: a closed logbook leaves no -wal file
    holding flyovers that a copy or a restore of the file alone would miss."""
    for p in places:
        p.stop()
    until = time.monotonic() + 5
    for p in places:
        for t in p.threads:
            t.join(max(0, until - time.monotonic()))
    for book in {id(b): b for b in [p.store for p in places] + list(books)}.values():
        try:
            book.close()
        except Exception as e:
            log.warning("couldn't close %s: %s", book.path, e)


def _stop(signum, frame):
    raise KeyboardInterrupt        # in the main thread: serve_forever ends, and main closes up as for Ctrl-C


def main():
    if sys.argv[1:2] == ["station"]:
        from .station import main as station_main
        station_main(sys.argv[2:])
        return
    if cli.is_command(sys.argv[1:]):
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
    logs.attach()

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
    # _cli: the control board mustn't take these for saved settings awaiting restart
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
    if args.db and db != ":memory:":           # so the control board's storage and backups use these logbooks
        cfg["storage"]["db_path"] = db
        cfg.setdefault("_cli", []).append("storage.db_path")

    first_id = place_cfgs[0]["place"]["id"]

    def db_for(pid):
        return db if db == ":memory:" or pid == first_id else str(config.logbook_path(db, pid))

    store0 = Store(db_for(first_id))
    tiles_dir = config.cache_dir(cfg, db) / "tiles"
    charts = Charts(cfg, tiles_dir)
    keep_tidy(tiles_dir, cfg["map"]["cache_mb"])
    logos = Logos(cfg, tiles_dir.parent / "logos")
    # shared, in the first place's file: one paid provider and budget, one lookup cache
    providers = [Flightradar24(cfg, store0), FlightAware(cfg, store0)]
    fa = next((p for p in providers if p.enabled), None)    # first one with a key wins
    shared = Shared(Enricher(store0, demo=demo.Demo() if args.demo else None, live=fa))
    named = len(place_cfgs) > 1 or not args.demo   # place names in the log

    src = cfg["source"]
    relay = feeds.Relay(src.get("via_station") or "auto")
    feed_keys = {a.host: {a.key_header: src[a.key_setting]} for a in aggregators.CATALOGUE
                 if a.url and a.key_setting and src.get(a.key_setting)}

    def make_place(pc):
        pid = pc["place"]["id"]
        store = store0 if pid == first_id else Store(db_for(pid))
        moved, unmoved = take_logbook(store, pc)
        if store is not store0:
            store.forget(KINDS)            # stale lookups: they live in store0
        if args.demo:
            source = demo.Demo()
        elif src.get("merge") and len(src["urls"]) > 1:
            source = feeds.Merged(src["urls"], every=cfg["tracking"]["receiver_seconds"],
                                  public_every=cfg["tracking"]["poll_seconds"], relay=relay, keys=feed_keys)
        else:
            source = feeds.Feeds(src["urls"], relay=relay, keys=feed_keys, pace_s=cfg["tracking"]["poll_seconds"])
        place = Place(pc, store, source, shared, demo=args.demo, named=named)
        place.moved, place.unmoved = moved, unmoved
        return place

    places = Places(cfg, make_place, None if db == ":memory:" else Path(db).with_name("places.json"),
                    elsewhere=lambda pid, home: db != ":memory:" and another_places(db_for(pid), home))
    for pc in place_cfgs:
        places.add_config(pc)
    places.load_saved()

    # your own receiver, or a feed whose address names no place, hears nothing around a car
    public = [u for u in src["urls"] if not feeds.is_own(u) and "{lat}" in u]

    def make_road(pc, base):
        source = demo.Demo() if args.demo else feeds.Feeds(public, relay=relay, keys=feed_keys, pace_s=cfg["tracking"]["poll_seconds"])
        return Road(pc, Store(":memory:"), source, shared, base, demo=args.demo)

    places.roads = Roads(cfg, places, make_road if public or args.demo else None)

    def map_around_every_place():
        charts.homes = [p.cfg["home"] for p in [*places, *places.roads]]
    map_around_every_place()
    places.on_change = places.roads.on_change = map_around_every_place
    for place in places:
        if not place.added:            # saved ones started as they were added
            place.start()
    if fa and not args.demo:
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
    log.info("radar map: %s; ATC radar chart: %s (cached in %s)", charts.map.style if charts.map.enabled else "off",
             charts.atc.style if charts.atc else "off", tiles_dir)
    log.info("config: %s", cfg["_path"] or "built-in defaults")
    if cfg["server"]["key"]:
        # never log the key: logs are read by more people and kept longer
        log.info("private link: answering %s (cloudwall --private-link show prints the links)",
                 "only under /k/<key>/" if cfg["server"]["link_only"] else
                 "under /k/<key>/ and at every other address too (keep a password in front of those)")
    incidents = Incidents(":memory:" if db == ":memory:" else str(Path(db).with_name("health.db")))
    incidents.close_all(time.time())
    from ..memory.stations import Stations
    stations = Stations(None if db == ":memory:" else Path(db).with_name("stations.json"))
    watch = Watch(cfg, places, fa, demo=args.demo, code_changed=server.code_changed, incidents=incidents,
                  data_dir=None if db == ":memory:" else Path(db).parent, cache_dir=tiles_dir.parent, stations=stations)
    server.watch = watch
    from ..memory.calls import Calls
    calls = Calls(":memory:" if db == ":memory:" else str(Path(db).with_name("calls.db")))
    watch.calls = calls
    from ..gather.frequencies import Frequencies
    frequencies = Frequencies(tiles_dir.parent / "frequencies")
    server.admin = Admin(cfg, places, watch, store0, incidents, fa, demo=args.demo, stations=stations, calls=calls,
                         frequencies=frequencies, relay=relay)
    watch.start()
    sd_notify("READY=1")                   # systemd Type=notify
    signal.signal(signal.SIGTERM, _stop)   # systemctl stop
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        watch.stopped.set()
        close_up([*places, *places.roads], [incidents, calls])
        server.server_close()


if __name__ == "__main__":
    main()
