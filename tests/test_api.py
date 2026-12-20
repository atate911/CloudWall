import json
import re
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cloudwall.core import config
from cloudwall.gather import contrails, demo, feeds, weather
from cloudwall.reference import placing
from cloudwall.app.place import Place, Places
from cloudwall.serve.server import API, make_server
from cloudwall.memory.store import Store
from cloudwall.gather.tfr import TFRs
from cloudwall.picture.tracker import Tracker

DOC = Path(__file__).resolve().parent.parent / "API.md"


def shape(name):
    """{key: always?} from API.md's table under <!-- shape: name -->."""
    text = DOC.read_text(encoding="utf-8")
    rows, started = {}, False
    for line in text[text.index(f"<!-- shape: {name} -->"):].splitlines()[1:]:
        if line.startswith("|"):
            started = True
            m = re.match(r"\| `(\w+)` \| ([^|]+) \|", line)
            if m:
                rows[m.group(1)] = m.group(2).strip() == "always"
        elif started:
            break
    return rows


def plane(hexid, callsign, north_nm, east_nm=0.0, **more):
    home = config.DEFAULTS["home"]
    return dict(feeds.normalise({"hex": hexid, "flight": callsign, "t": "B739", "alt_baro": 3000, "gs": 180, "track": 280,
                                   "baro_rate": -700, "lat": home["lat"] + north_nm / 60, "lon": home["lon"] + east_nm / 42,
                                   "squawk": "1234", "category": "A3"}), **more)


def fr24_route():
    from cloudwall.gather import flightradar24, live
    row = {"flight": "AS3400", "callsign": "SKW3400", "operating_as": "SKW", "painted_as": "ASA", "orig_icao": "KSFO",
           "dest_icao": "KPDX", "datetime_takeoff": "2026-11-17T02:41:09", "datetime_landed": None, "flight_ended": False}
    return _provider_route(flightradar24.Flightradar24, "flightradar24", {"data": [row]}, "SKW3400", live)


def flightaware_route():
    from cloudwall.gather import flightaware, live
    end = lambda c: {"code": "K" + c, "code_icao": "K" + c, "code_iata": c, "name": c, "city": c}
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    flight = {"ident": "DAL178", "ident_iata": "DL178", "origin": end("SEA"), "destination": end("PDX"), "scheduled_off": now,
              "actual_off": now, "actual_on": None, "estimated_in": now, "arrival_delay": 60, "status": "En Route",
              "progress_percent": 80, "route_distance": 130, "cancelled": False}
    return _provider_route(flightaware.FlightAware, "flightaware", {"flights": [flight]}, "DAL178", live)


def _provider_route(cls, section, answer, callsign, live):
    cfg = config.load()
    cfg[section] = dict(cfg[section], api_key="key", sandbox=True)
    real, live.get_json = live.get_json, lambda url, timeout=0, headers=None: answer
    try:
        return cls(cfg, Store(":memory:")).route(callsign)
    finally:
        live.get_json = real


class Lookups:
    FREE = {"flight": "DL178", "airline": "Delta Air Lines", "airline_iata": "DL",
            "origin": {"iata": "SEA", "city": "Seattle", "name": "Seattle-Tacoma", "country": "United States", "lat": 47.449, "lon": -122.309},
            "dest": {"iata": "PDX", "city": "Portland", "name": "Portland Intl", "country": "United States", "lat": 45.5887, "lon": -122.5975}}

    class live:
        enabled, mode = True, "always"

    def __init__(self):
        self.paid = {"SKW3400": fr24_route(), "DAL178": flightaware_route()}

    def aircraft(self, hexid):
        return {"type_name": "Boeing 737-990ER", "reg": "N461AS", "owner": "Alaska Airlines"} if hexid == "a1" else None

    def photo(self, hexid, reg=None, icao_type=None):
        return {"src": "https://t.plnspttrs.net/1.jpg", "link": "https://www.planespotters.net/photo/1", "by": "A. Spotter"} \
            if hexid == "a1" else None

    def route(self, callsign):
        return self.FREE if callsign in ("DAL178", "DAL99") else None

    def live_route(self, callsign, fetch):
        if callsign in self.paid:
            return "done", self.paid[callsign]
        return ("pending", None) if callsign == "UAL99" else ("skipped", None)


TFR_XML = """<XNOTAM-Update><Group><Add><Not><NotUid><txtLocalName>Parade Portland, OR</txtLocalName></NotUid>
  <dateEffective>2026-11-21T21:00:00</dateEffective><dateExpire>2026-11-22T04:59:00</dateExpire>
  <TfrNot><codeType>99.7</codeType><TFRAreaGroup><aseTFRArea><codeDistVerUpper>HEI</codeDistVerUpper><valDistVerUpper>400</valDistVerUpper>
  <uomDistVerUpper>FT</uomDistVerUpper><codeDistVerLower>HEI</codeDistVerLower><valDistVerLower>0</valDistVerLower><uomDistVerLower>FT</uomDistVerLower>
  </aseTFRArea></TFRAreaGroup></TfrNot><txtDescrUSNS>FULL TEXT</txtDescrUSNS></Not></Add></Group></XNOTAM-Update>"""


def restrictions(home):
    ring = [[home["lon"] - 0.05, home["lat"] - 0.05], [home["lon"] + 0.05, home["lat"] - 0.05],
            [home["lon"] + 0.05, home["lat"] + 0.05], [home["lon"] - 0.05, home["lat"] + 0.05]]
    feed = TFRs(fetch_json=lambda url, timeout: {"features": [
        {"properties": {"NOTAM_KEY": "6/1111-1-FDC-F", "TITLE": "Portland, OR", "LAST_MODIFICATION_DATETIME": "1"},
         "geometry": {"type": "Polygon", "coordinates": [ring]}}]}, fetch_text=lambda url, timeout: TFR_XML)
    return feed.near(feed.fetch(), home, 30, now=1e9)


class ShapeTest(unittest.TestCase):
    maxDiff = None

    def held(self, name, records, always=None):
        doc, seen = shape(name), set()
        self.assertTrue(doc, f"no table for {name} in API.md")
        for r in records:
            seen |= set(r)
            self.assertEqual(set(r) - set(doc), set(), f"{name}: sent, but not in API.md")
        for r in records if always is None else always:
            self.assertEqual({k for k, must in doc.items() if must} - set(r), set(), f"{name}: API.md says always, but missing")
        self.assertEqual(set(doc) - seen, set(), f"{name}: in API.md, but nothing sent it")

    @classmethod
    def setUpClass(cls):
        cfg = placing.places(config.load())[0]
        field = cfg["airport"]["others"][0]
        home = cfg["home"]
        t = cls.tracker = Tracker(cfg, Store(":memory:"), Lookups())
        forecast = contrails.demo()
        at_field = dict(plane("a3", "N733NV", 0, gs=90, vrate=-500, category="A1", alt=field["elevation_ft"] + 800),
                        lat=field["lat"] + 0.005, lon=field["lon"], type="C172")
        pad = cfg["airport"]["helipads"][0]
        to_hospital = dict(plane("a8", "LIFE7", 0, gs=80, vrate=-600, track=180, category="A7", type="EC35",
                                 alt=pad["elevation_ft"] + 600), lat=pad["lat"] + 0.012, lon=pad["lon"])
        traffic = [
            plane("a1", "SKW3400", 1.0, year=2015, heard_by="receiver"),   # overhead: paid route, photo, heard by the receiver
            plane("a2", "UAL99", 6.0),                          # paid route still being looked up
            at_field,
            plane("a4", "N999EM", 5.0, squawk="7700"),
            plane("a5", "DAL178", 7.0),                         # the other paid provider; followed, then lost
            plane("a6", "DAL99", 8.0),                          # free route only
            plane("a7", "FDX12", 28.0),                         # past the tracking radius
            to_hospital,
        ]
        t.want_range(30)
        t.want_pin("a5")
        for i in range(2):                                      # an emergency takes two reports, of new fixes, to count
            t.update([dict(a, alt=a["alt"] + 100 * i) if a["hex"] == "a4" else dict(a) for a in traffic], "test", contrails=forecast)
        t.status["updated"] -= 5                                # 5 s on, the feed drops the followed one
        t.want_pin("a5")
        t.update([dict(a) for a in traffic if a["hex"] != "a5"], "test", contrails=forecast)
        cls.snapshot = t.snapshot("a5")
        cls.home = home

    def test_an_aircraft(self):
        s = self.snapshot
        near, far, hero = s["aircraft"], s["beyond"], s["hero"]
        self.assertEqual(([a["hex"] for a in far], hero["hex"], len(near)), (["a7"], "a5", 7))
        life = next(a for a in near if a["hex"] == "a8")
        self.assertEqual((life["medical"], life["hospital"]["state"]), (True, "landing"))
        feed, derived, details, other = (shape("aircraft." + part) for part in ("feed", "derived", "details", "other"))
        documented = set(feed) | set(derived) | set(details) | set(other)
        seen = set()
        for a in near + far + [hero] + s["emergency"]:
            seen |= set(a)
            self.assertEqual(set(a) - documented, set(), "an aircraft's key that API.md doesn't have")
            for part in (feed, derived):
                self.assertEqual({k for k, must in part.items() if must} - set(a), set())
        for a in near:
            self.assertEqual({k for k, must in details.items() if must} - set(a), set())
        self.assertEqual(set(far[0]) & set(details), set())
        self.assertEqual(documented - seen, set(), "in API.md, but no aircraft here had it")
        self.assertEqual(sum(map(len, (feed, derived, details, other))), len(documented))

    def test_a_route(self):
        routes = [a["route"] for a in self.snapshot["aircraft"] if a.get("route")]
        self.assertEqual(sorted(r.get("source") or "free" for r in routes), ["flightaware", "flightradar24", "free"])
        self.held("route", routes)

    def test_military_heard(self):
        heard = feeds.heard_near([{"hex": "ae0001", "t": "F15", "alt_baro": 15000, "rr_lat": self.home["lat"],
                                     "rr_lon": self.home["lon"], "dbFlags": 1}], self.home, 40)
        self.assertEqual(set(heard[0]), set(shape("aircraft.feed")) | {"rough_nm"})
        self.assertEqual(set(demo.demo_heard()[0]), set(heard[0]))

    def test_every_source_gives_the_same_record(self):
        simulated = demo.Demo().fetch(self.home["lat"], self.home["lon"], 15)[0]
        self.assertEqual(set(simulated), set(shape("aircraft.feed")))
        self.assertEqual(set(feeds.normalise({"hex": "a1"})), set(shape("aircraft.feed")))

    def test_a_flight_restriction(self):
        found = restrictions(self.home)
        self.held("tfr", found)

    def test_a_weather_report(self):
        short, full = weather.demo("KPDX", "Portland")
        self.held("metar", [full["now"]] + full["history"])
        # `stale` is added when the state is made
        self.assertEqual(set(short) | {"stale"}, set(re.findall(r"`(\w+)`", self._row("state", "weather"))) - {"weather"})

    def _row(self, table, key):
        text = DOC.read_text(encoding="utf-8")
        return re.search(rf"^\| `{key}` \|.*$", text[text.index(f"<!-- shape: {table} -->"):], re.M).group(0)

    def serve(self):
        cfg = config.load()
        cfg["server"]["host"], cfg["server"]["port"] = "127.0.0.1", 0

        def make(pc):
            place = Place(pc, Store(":memory:"), demo.Demo(), demo=True)
            place.tracker = self.tracker
            place.store = self.tracker.store
            place.weather, place.weather_full = weather.demo("KPDX", "Portland")
            place.tfrs, place.contrails, place.heard = restrictions(pc["home"]), contrails.demo(), demo.demo_heard()
            return place
        places = Places(cfg, make, None)
        for pc in placing.places(cfg):
            places.add_config(pc)
        srv = make_server(cfg, places)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        def get(path):
            with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}{path}", timeout=5) as answer:
                return json.loads(answer.read())
        return get

    def test_the_state(self):
        get = self.serve()
        state = get("/api/state?pin=a5&range=30")
        self.held("state", [state])
        self.assertEqual((state["api"], API), (1, 1))
        for key in ("status", "home", "tracking", "kiosk", "flow", "contrails", "basemap"):
            if state[key] is not None:
                named = set(re.findall(r"`(\w+)`", self._row("state", key))) - {key, "tracking"}
                self.assertEqual(set(state[key]) - named, set(), f"{key}: a key API.md doesn't name")
        self.assertEqual(set(state["places"][0]), set(re.findall(r"`(\w+)`", self._row("state", "places"))) - {"places"})
        seen = get("/api/state?at=45.6,-122.5")["observer"]
        self.assertEqual(set(seen), set(re.findall(r"`(\w+)`", self._row("state", "observer"))) - {"observer", "at"})
        named = set(re.findall(r"`(\w+)`", self._row("state", "look"))) - {"look", "at", "aircraft", "beyond"}
        sent = set()
        self.assertTrue(state["look"])
        for one in state["look"]:
            sent |= set(one) | set(one["sound"] or {})
        self.assertEqual(sent, named, "look: API.md and what is sent differ")
        shown = get("/api/state?show=a1")["shown"]
        self.assertEqual(shown["hex"], "a1")
        self.assertTrue({"path", "trail", "passes"} <= set(shown))

    def test_the_weather(self):
        get = self.serve()
        self.held("weather", [get("/api/weather")])

    def test_a_report_explained_and_an_airport_around(self):
        get = self.serve()
        got = get("/api/decode?text=" + urllib.parse.quote("METAR KPDX 291953Z 30006KT 10SM BKN060 07/03 A3002"))
        self.assertEqual((got["kind"], got["groups"][3]["meaning"]), ("metar", "Wind from 300° (WNW) at 6 kt"))
        self.assertEqual(set(got["groups"][0]), {"text", "meaning", "part"})
        self.assertEqual(get("/api/airport?icao=KPDX")["station"], "KPDX")
        for path, code in (("/api/airport?icao=KJFK", 404), ("/api/decode?text=hello", 400)):
            with self.assertRaises(urllib.error.HTTPError) as e:
                get(path)
            self.assertEqual(e.exception.code, code)

    def test_the_logbook(self):
        get = self.serve()
        book = get("/api/logbook")
        self.held("logbook", [book])
        self.assertGreaterEqual(len(book["recent"]), 1)
        self.assertEqual((book["keep_days"], book["kept_since"]), (365, min(f["ts"] for f in book["recent"])))
        self.held("flyover", book["recent"])
        self.assertEqual(book["recent"][0]["track"], 280)
        page = get("/api/logbook/flyovers?limit=1")
        self.held("flyovers", [page])
        self.held("flyover", page["flyovers"])
        self.assertEqual(page["flyovers"][0]["id"], book["recent"][0]["id"])
        older = get(f"/api/logbook/flyovers?before={page['flyovers'][0]['ts']}")
        self.assertFalse(older["more"])
        self.assertTrue(all(f["ts"] < page["flyovers"][0]["ts"] for f in older["flyovers"]))
        self.assertEqual(get(f"/api/logbook/flyovers?before={page['flyovers'][0]['ts']}&before_id=1")["flyovers"], [])
        with self.assertRaises(urllib.error.HTTPError) as e:
            get("/api/logbook/flyovers?before=1&before_id=x")
        self.assertEqual(e.exception.code, 400)

    def test_a_type(self):
        get = self.serve()
        logged = get("/api/type?type=b739&hex=a1")
        unwritten = get("/api/type?type=ZZZZ")
        self.held("type", [logged, unwritten])
        self.held("type.seen", [logged["seen"], unwritten["seen"]])
        self.held("type.now", [logged["now"]])
        self.assertIsNone(unwritten["now"])
        self.assertTrue(logged["now"]["doing"] and logged["now"]["talking"].startswith("Probably"))
        self.assertEqual((logged["type"], logged["name"], logged["family"], logged["seen"]["rank"], logged["airframe"]["n"]),
                         ("B739", "Boeing 737-900", "Boeing 737 Next Generation", 1, 1))
        self.assertTrue(logged["text"] and logged["facts"] and logged["production"])
        self.assertEqual((unwritten["name"], unwritten["family"], unwritten["text"], unwritten["facts"], unwritten["production"],
                          unwritten["airframe"], unwritten["seen"]["n"]), (None, None, [], [], None, None, 0))

    def test_the_scanner(self):
        import shutil
        import tempfile
        from cloudwall.app.admin import Admin
        from cloudwall.memory.calls import Calls
        from cloudwall.memory.stations import Stations
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        path = str(d / "config.toml")
        config.init(path)
        config.write_setting(path, "radio", "channels", ["118.700 PDX Tower", "123.775 PDX Tower South", "121.900 PDX Ground"])
        cfg = config.load(path)
        cfg["server"]["host"], cfg["server"]["port"] = "127.0.0.1", 0
        places = Places(cfg, lambda pc: Place(pc, Store(":memory:"), demo.Demo(), demo=True), None)
        for pc in placing.places(cfg):
            places.add_config(pc)
        stations = Stations(d / "stations.json")
        sid, _ = stations.join(stations.code()[0], name="Radio Pi")
        stations.update(sid, jobs={"00000001": "vhf"})
        stations.report(sid, {"sdr": [{"id": "0bda:2838", "serial": "00000001"}]},
                        {"radio": {"state": "listening", "running": True}})
        calls = Calls(":memory:")
        cid = calls.add("Radio Pi", 118_700_000, "PDX Tower", "tower", time.time() - 20, time.time() - 15, -12.0, b"RIFF....WAVE")
        srv = make_server(cfg, places)
        srv.admin = Admin(cfg, places, stations=stations, calls=calls)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def ask(body=None):
            req = urllib.request.Request(base + "/api/radio", data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
            with urllib.request.urlopen(req, timeout=5) as answer:
                return json.loads(answer.read())
        first = ask()
        self.assertEqual((first["on"], first["group"], first["groups"], first["may_change"]), (False, "", [], True))
        towers = ask({"groups": [{"name": "Towers", "channels": ["118.700", "123.775"]}], "group": "Towers", "on": True})
        self.assertEqual((towers["on"], towers["group"]), (True, "Towers"))
        self.assertEqual([c["mhz"] for c in towers["channels"] if c["listening"]], ["118.700", "123.775"])
        self.assertEqual(srv.admin.radio_desired()["channels"], [[118700000, "PDX Tower", "tower"], [123775000, "PDX Tower South", "tower"]])
        self.held("radio", [first, towers])
        self.held("radio.channel", towers["channels"])
        self.held("radio.call", towers["calls"])
        with urllib.request.urlopen(f"{base}/api/radio/calls/{cid}", timeout=5) as answer:
            self.assertEqual((answer.read(), answer.headers["Content-Type"]), (b"RIFF....WAVE", "audio/wav"))
        with self.assertRaises(urllib.error.HTTPError) as no:
            ask({"group": "Nothing like it"})
        self.assertEqual(no.exception.code, 400)
        one = ask({"picked": ["121.900"]})
        self.assertEqual((one["group"], one["picked"]), ("", ["121.900"]))
        self.assertEqual(srv.admin.radio_desired()["channels"], [[121900000, "PDX Ground", "ground"]])
        two = ask({"picked": ["121.900", "118.7"]})
        self.assertEqual([c["mhz"] for c in two["channels"] if c["listening"]], ["118.700", "121.900"])
        self.assertEqual(ask({"group": "Towers"})["picked"], [])
        self.assertEqual(ask({"picked": ["121.900"]})["group"], "")
        everything = ask({"group": ""})
        self.assertEqual((everything["group"], everything["picked"]), ("", []))
        self.assertEqual(everything["today"], 1)
        self.assertEqual(len(everything["channels"][0]["spark"]), 12)
        place = places.first
        with place.tracker.lock:
            place.tracker.aircraft = [plane("b1", "ASA512 ", 2.0, alt=1500, activity="arr"),
                                      dict(plane("b2", "N123", 0.5, alt=0, on_ground=True),
                                           lat=place.cfg["airport"]["lat"], lon=place.cfg["airport"]["lon"])]
        seen = {a["callsign"]: a["mhz"] for a in ask()["aircraft"]}
        self.assertEqual(seen["N123"][0], "121.900")
        self.assertIn(seen["ASA512"][0], ("118.700", "123.775"))
        tower = next(c for c in ask()["channels"] if c["mhz"] == seen["ASA512"][0])
        self.assertIn("ASA512", tower["likely"])
        with urllib.request.urlopen(f"{base}/api/radio?before={cid + 1}&freq=118.700", timeout=5) as answer:
            self.assertEqual([c["id"] for c in json.loads(answer.read())["calls"]], [cid])
        self.assertEqual(len(srv.admin.radio_desired()["channels"]), 4)          # all three, and guard
        self.assertTrue(everything["on"])


if __name__ == "__main__":
    unittest.main()
