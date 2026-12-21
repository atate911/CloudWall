import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SMOKE = Path(__file__).with_name("browser_smoke.js")
REQUIRED = os.environ.get("CLOUDWALL_BROWSER_TESTS") == "1"


def missing():
    if not shutil.which("node"):
        return "needs Node"
    found = subprocess.run(["node", "-e", "require.resolve('playwright')"], capture_output=True, cwd=ROOT)
    return None if found.returncode == 0 else "needs Playwright: npm install --no-save playwright && npx playwright install chromium"


class BrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = missing()
        if why and not REQUIRED:
            raise unittest.SkipTest(why)
        if why:
            raise AssertionError(f"CLOUDWALL_BROWSER_TESTS=1, but this {why}")
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        folder = Path(cls.folder.name)
        # nothing to fetch; [map] when_idle is a deliberate stray for the control board to move; a second place
        # (by the same airport: its map is the one there is)
        (folder / "config.toml").write_text('[map]\nstyle = "off"\nroute = "off"\nwhen_idle = "log"\n[logos]\nenabled = false\n'
                                            '[[places]]\nname = "Vancouver"\nlat = 45.64\nlon = -122.66\nairport = "KPDX"\n')
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.log = open(folder / "server.log", "w+")
        cls.addClassCleanup(cls.log.close)
        cls.server = subprocess.Popen(
            [sys.executable, "-m", "cloudwall", "--demo", "--config", str(folder / "config.toml"), "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, stdout=cls.log, stderr=subprocess.STDOUT, env=dict(os.environ, XDG_DATA_HOME=str(folder)))
        cls.addClassCleanup(cls.stop)
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                with urllib.request.urlopen(base + "/api/state", timeout=2) as answer:
                    if json.loads(answer.read())["aircraft"]:
                        break
            except OSError:
                pass
            time.sleep(0.2)
        else:
            raise AssertionError("the demo server didn't start:\n" + cls.server_log())
        run = subprocess.run(["node", str(SMOKE), base], capture_output=True, text=True, timeout=240, cwd=ROOT)
        if run.returncode:
            raise AssertionError(f"the browser couldn't be driven:\n{run.stderr[-3000:]}")
        cls.report = json.loads(run.stdout)

    @classmethod
    def stop(cls):
        cls.server.terminate()
        try:
            cls.server.wait(5)
        except subprocess.TimeoutExpired:
            cls.server.kill()

    @classmethod
    def server_log(cls):
        cls.log.flush()
        cls.log.seek(0)
        return cls.log.read()

    def scenario(self, name):
        found = self.report[name]
        self.assertEqual(found["errors"], [], f"{name}: errors in the browser: {found['errors']}")
        return found

    def test_the_desktop_and_each_of_its_tabs(self):
        d = self.scenario("desktop")
        self.assertIn("desk", d["layout"])
        self.assertTrue(d["place"] and d["clock"])
        self.assertRegex(d["card"], "hero-card|idle-card")
        self.assertGreaterEqual(d["onScope"], 1)
        self.assertGreaterEqual(d["nearby"], 1)
        self.assertRegex(d["strip"], r"aircraft within|Nothing in the air")
        self.assertGreaterEqual(d["groups"], 1)
        self.assertEqual(d["profile"], 1)                                    # the side view
        self.assertGreaterEqual(d["phrases"], 1)
        self.assertTrue(d["stripFits"])
        med = d["medical"]
        self.assertEqual((med["badges"], len(med["named"]), med["listed"]), (1, 1, 1))
        self.assertEqual(med["helipads"], 1)                                 # only the helipad it's heading to
        self.assertTrue(d["medicalNote"] and d["medicalNote"][0].startswith("A medical helicopter heading for"))
        self.assertEqual(d["focus"], {"same": True, "redrawn": True})
        self.assertTrue(d["simple"]["side"] and d["simple"]["radar"])
        self.assertGreaterEqual(d["boardRows"], 1)
        self.assertGreaterEqual(d["heardRows"], 2)                           # the heading and the demo's fighters
        wx = d["weather"]
        self.assertTrue(wx["headline"])
        self.assertRegex(wx["landing"], r"^Landing (west|east|north|south)$")
        self.assertEqual((wx["figures"], wx["days"], wx["rose"], wx["rows"]), (7, 1, 1, 7))   # landing, cloud, rain, wind, from, temperature, altimeter
        self.assertGreaterEqual(wx["flows"], 3)                              # the demo's day: west, east, west, and the forecast's turn
        self.assertGreaterEqual(wx["forecast"], 1)
        self.assertGreaterEqual(wx["restrictions"], 1)
        self.assertTrue(wx["readout"].startswith("Forecast for"), wx["readout"])
        sk = d["sky"]
        self.assertEqual((sk["picture"], sk["moved"], sk["forecast"]), (1, True, True))
        self.assertGreaterEqual(sk["almanac"], 9)
        rp = d["reports"]
        self.assertGreaterEqual(rp["groups"], 10)
        self.assertGreaterEqual(rp["forecast"], 3)
        self.assertGreaterEqual(rp["history"], 20)
        self.assertGreaterEqual(rp["airports"], 3)
        self.assertEqual(rp["ladder"], 1)
        self.assertEqual((d["logbook"]["stats"], d["logbook"]["hours"]), (6, 24))
        self.assertRegex(d["logbook"]["kept"][2], r"^Flyovers since \w")         # kept 365 days: not "all time"
        self.assertIn("No channels yet", d["scanner"]["said"])
        self.assertTrue(d["scanner"]["button"])
        self.assertEqual(d["scanner"]["band"], 1)

    def test_the_weather_page_says_what_the_server_says(self):
        w = self.scenario("weatherWords")
        self.assertEqual(w["caption"], "Variable at 9 kt: no steady crosswind to give.")
        self.assertNotIn("Straight down", w["figure"])
        self.assertTrue(w["cells"] and set(w["cells"]) == {"–"}, w["cells"])          # no steady wind: no head or cross to give
        self.assertEqual(w["wind"], ["9 kt", "Variable at 9 kt"])
        self.assertEqual(w["ceiling"], ["–", "Sky not reported"])
        self.assertIn("wind not reported", w["header"])
        self.assertNotIn("calm", w["header"])
        self.assertIn("Times not known", w["tfr"])
        self.assertEqual((w["active"], w["chip"]), (0, True))
        self.assertEqual(w["from"], "–")                                     # a speed with no direction isn't "Variable"

    def test_a_wind_with_no_direction_is_said_as_the_server_says(self):
        words = self.scenario("windUnsaid")["words"]
        self.assertIn("wind 8 kt, direction not reported", words)
        self.assertNotIn("from the", words)

    def test_following_a_flight_and_letting_it_go(self):
        f = self.scenario("follow")
        self.assertEqual((f["view"], f["followed"], f["released"]), ("now", f["picked"], True))
        self.assertGreaterEqual(f["track"], 1)
        ab = f["about"]
        self.assertTrue(ab["type"] and ab["name"] and ab["pinned"])
        self.assertGreaterEqual(ab["lines"], 1)

    def test_the_divider_beside_the_card(self):
        d = self.scenario("cardDivider")
        b, a = d["before"], d["after"]
        self.assertAlmostEqual(a["hero"] - b["hero"], 100, delta=3)
        self.assertAlmostEqual(b["scope"] - a["scope"], 100, delta=3)
        self.assertAlmostEqual(a["mini-board"], b["mini-board"], delta=2)
        self.assertAlmostEqual(d["reloaded"]["hero"], a["hero"], delta=2)
        self.assertAlmostEqual(d["reset"]["hero"], b["hero"], delta=3)
        self.assertTrue(d["toolsFit"])
        for later in ("heated", "back"):                                     # after another tab, the Map view, the heatmap
            self.assertRegex(d[later]["leftW"], r"^\d+(\.\d+)?%$", later)
            self.assertAlmostEqual(d[later]["hero"], d["set"]["hero"], delta=3, msg=later)
            self.assertGreater(d[later]["strip"], d[later]["row"] * 0.9, later)
        self.assertGreaterEqual(d["least"], 23.9)                            # kept from a wider window: never under 24rem

    def test_the_radars_switches_the_night_chart_and_the_place_menu(self):
        c = self.scenario("controls")
        self.assertTrue(c["icons"])
        self.assertGreaterEqual(c["ranges"], 2)
        self.assertIn("atc", c["atc"]["scope"])
        self.assertGreaterEqual(c["atc"]["status"], 3)
        self.assertGreaterEqual(c["atc"]["blocks"], 1)
        self.assertEqual(c["buttons"], ["radar", "map", "sky"])
        self.assertEqual(c["sky"]["box"], "-112 -112 224 224")
        self.assertEqual(c["sky"]["tiles"], 0)
        self.assertEqual(c["sky"]["tools"], "none")
        self.assertIn("straight up", c["sky"]["legend"])
        m = c["map"]
        self.assertEqual(m["layers"], ["places", "roads", "sat"])
        self.assertEqual(c["streets"], ["streets"])
        self.assertEqual(c["heat"], {"pressed": "true", "drawn": 1})
        self.assertTrue(c["byHeight"])
        self.assertTrue(m["names"] and all(" " in n or n.isalpha() for n in m["names"]))
        self.assertTrue(any(line.endswith(" ft") for line in m["lines"]))
        self.assertNotEqual(m["box"], "-112 -112 224 224")
        self.assertEqual(m["home"], 1)
        self.assertRegex(m["note"], r"within [\d.]+ nm of home")
        self.assertTrue(c["backToRadar"])
        self.assertTrue(c["radarFills"])
        self.assertIn("Its height in feet, under it: ↑ climbing, ↓ descending", c["key"])
        self.assertTrue(c["keyClosed"])
        self.assertTrue(c["nightChanges"])
        self.assertEqual(sorted(c["nightPressed"]), ["auto", "sound-off"])
        self.assertTrue(c["settingsCloses"])
        self.assertGreaterEqual(c["places"], 1)
        self.assertIn("98683", c["located"]["where"])
        self.assertGreaterEqual(c["located"]["airports"], 2)

    def test_the_route_on_a_map(self):
        m = self.scenario("routeMap")
        self.assertGreaterEqual(m["tiles"], 2)
        self.assertTrue(all(0 <= z <= 6 for z in m["zooms"]))                # the world layer's zooms only
        d = m["drawn"]
        self.assertGreaterEqual(d["height"], 100)
        self.assertGreater(d["done"], 10)
        self.assertGreater(d["todo"], d["done"])
        self.assertTrue(d["craftInside"])
        self.assertEqual((d["codes"], d["credit"]), (["HND", "PDX"], "Test imagery"))
        self.assertGreater(d["borders"], 5)
        self.assertGreaterEqual(len(d["cities"]), 2)
        self.assertNotIn("Tokyo", d["cities"])                               # HND already names it
        self.assertTrue(set(d["regions"]) & {"JAPAN", "CANADA", "UNITED STATES"}, d["regions"])
        self.assertRegex(d["scale"], r"^[\d,]+ nm[\d,]+ mi$")
        self.assertTrue(d["arrowAt"] and d["turned"])

    def test_the_cards_print_the_servers_words(self):
        c = self.scenario("cardWords")
        self.assertEqual(c["next"], "Passes 3.3 nm to the east, about 17° up, at 6,000 ft and level")
        self.assertRegex(c["overhead"], r"^at \d{1,2}:\d\d( [AP]M)?, straight overhead, at 2,100 ft$")
        self.assertEqual(c["line"], "General aviation")

    def test_the_cards_head_its_airports_and_its_switch(self):
        c = self.scenario("cardHead")
        east, west = c["east"], c["west"]
        self.assertEqual((east["head"], east["about"], east["flight"], east["sub"]), ("Boeing 737-800", "B738", "DL 178", ""))
        self.assertNotIn("Aircraft", east["facts"])
        self.assertEqual((east["doing"], west["doing"]), ("Climbing out of PDX", "Landing second at PDX, on 28L"))
        self.assertEqual(west["sub"], "DAL21K")
        # origin left, destination right, whichever way it flies on the map
        self.assertEqual((east["airports"], east["rev"]), (["From PDX", "To JFK"], False))
        self.assertEqual((west["airports"], west["rev"]), (["From JFK", "To PDX"], False))
        self.assertEqual((east["rider"], west["rider"]), (1, 1))
        private = c["private"]
        self.assertEqual((private["head"], private["flight"]), ("Boeing 737-800", "N3765"))
        self.assertNotIn("Registration", private["facts"])
        self.assertEqual((c["untyped"]["head"], c["untyped"]["about"], c["untyped"]["flight"]), ("DL 178", None, None))
        for name in ("east", "west", "private", "untyped"):
            self.assertLessEqual(c[name]["overflow"], 1, name)
        self.assertTrue(c["switchAt"], "no window height at which the card showed its switch")
        one, drawing, back = c["one"], c["drawing"], c["back"]
        self.assertEqual((one["toggle"], one["map"], one["drawing"], one["on"]), (True, True, False, "map"))
        self.assertEqual((drawing["toggle"], drawing["map"], drawing["drawing"], drawing["on"]), (True, False, True, "plate"))
        self.assertEqual((back["map"], back["drawing"], back["on"]), (True, False, "map"))
        self.assertLessEqual(max(one["overflow"], drawing["overflow"]), 1)
        self.assertEqual(c["panel"]["title"], "Boeing 737-800")
        self.assertRegex(c["panel"]["heads"][0], "^This aircraft")
        self.assertGreaterEqual(c["panel"]["lines"], 1)
        self.assertEqual(c["panel"]["now"][:2], ["Doing", "Talking to"])

    def test_the_route_maps_shape_follows_the_route(self):
        m = self.scenario("routeShape")
        n, e = m["north"], m["east"]
        self.assertTrue(n["beside"] and n["h"] >= 0.9 * n["w"])             # north-south: upright (or nearly, under a tall head)
        self.assertGreaterEqual(n["fillH"], 0.6)
        self.assertTrue(not e["beside"] and e["w"] >= 2 * e["h"])
        self.assertGreaterEqual(e["fillW"], 0.6)
        self.assertGreater(m["phoneNorth"]["h"], m["phoneEast"]["h"] + 60)
        self.assertGreaterEqual(m["phoneNorth"]["fillH"], 0.6)
        for k in ("north", "east", "phoneNorth", "phoneEast", "boise"):
            v = m[k]
            self.assertGreaterEqual(v["places"], 1, k)
            self.assertEqual((v["clash"], v["outside"]), (0, 0), k)
        # well-known places, not a hamlet the line crosses; states by name
        b = m["boise"]
        self.assertNotIn("John Day", b["names"])
        self.assertTrue(set(b["names"]) & {"Bend", "Salem", "Pendleton", "Eugene"}, b["names"])
        self.assertIn("OREGON", b["regions"])

    def test_the_wall_panel(self):
        k = self.scenario("kiosk")
        self.assertIn("kiosk", k["layout"])
        self.assertEqual((k["simple"], k["card"], k["tabsShown"]), (True, 1, False))
        self.assertEqual((k["scopeShown"], k["radarDrawn"]), (False, 0))
        self.assertRegex(k["caption"][0], r"aircraft within \d+ nm|Nothing on the radar|quiet spell")
        self.assertTrue(any("heard" in c for c in k["caption"][1:]))
        # fractions of screen height: readable across the room
        for s in (k["smallest"], k["detailedSmallest"]):
            self.assertGreaterEqual(s["html"], 0.0395, s["where"])
            self.assertGreaterEqual(s["radar"], 0.034)
        self.assertEqual((k["detailedCard"], k["queue"]), (1, 0))
        self.assertEqual(k["labelsInside"], [])
        self.assertTrue(k["routeCraft"] and k["routeCraft"]["inside"] and 0.2 < k["routeCraft"]["share"] < 0.7, k["routeCraft"])
        self.assertNotIn("map", k["scope"])
        self.assertGreaterEqual(k["onScope"], 1)

    def test_the_next_minutes_old_data_and_quiet_hours(self):
        g = self.scenario("glance")
        self.assertGreaterEqual(g["axis"]["marks"], 1)
        self.assertTrue(g["axis"]["inside"])
        self.assertTrue(1 <= len(g["line"]) <= 3 and all(any(w in e for w in ("lands", "over the house", " at ")) for e in g["line"]))
        self.assertGreaterEqual(g["kioskLine"], 1)
        self.assertEqual((g["old"]["stale"], g["old"]["stopped"]), (True, True))
        self.assertRegex(g["old"]["note"], r"Not updating: positions \d+ s old")
        self.assertRegex(g["estimated"]["chip"], r"Position estimated: last report \d+ s ago")
        self.assertTrue(g["estimated"]["faded"])
        self.assertEqual((g["hushed"], g["woken"]), (True, True))

    def test_a_wide_short_window(self):
        w = self.scenario("wide")
        self.assertEqual((w["card"]["overlaps"], w["card"]["inside"]), ([], True))
        self.assertLessEqual(w["card"]["slack"], 4)
        self.assertLess(w["radar"], 80)
        self.assertTrue(w["simple"]["notes"] and w["simple"]["rows"] >= 1)

    def test_the_wall_panel_on_the_map(self):
        self.assertGreaterEqual(self.scenario("kioskMap")["onMap"], 1)

    def test_a_phone(self):
        p = self.scenario("phone")
        self.assertIn("phone", p["layout"])
        self.assertEqual(p["tabs"], ["look", "around", "log", "scan"])
        for size, f in p["fit"].items():
            self.assertTrue(f["lookFits"] and f["more"], (size, f))
            self.assertLessEqual(f["over"], 1, (size, f))                      # Around without scrolling
            self.assertGreaterEqual(f["radar"], 200, (size, f))
        first = p["first"]
        self.assertEqual(first["view"], "look")
        self.assertTrue(first["flight"] and first["type"] and first["where"], first)
        self.assertGreaterEqual(first["n"], 2)
        self.assertNotEqual(p["stepped"]["flight"], first["flight"])
        self.assertEqual(p["stepped"]["on"], 1)
        self.assertEqual(p["boardTab"], "around")                              # the board is reached from Around
        self.assertGreaterEqual(p["boardRows"], 1)
        self.assertEqual(p["picked"]["view"], "look")
        self.assertTrue(p["picked"]["shown"], p["picked"])                     # Look up shows the one tapped
        self.assertGreater(p["picked"]["card"], 200)
        self.assertEqual(p["picked"]["around"], "Following")
        self.assertEqual(p["none"], "Nothing you'd see right now")

    def test_a_pinch_zooms_a_phones_radar(self):
        z = self.scenario("pinch")
        self.assertEqual((z["in"]["range"], z["in"]["on"]), ("3", "3"))
        self.assertEqual(z["in"]["rings"], 3)                                 # 1, 2 and 3 nm
        self.assertEqual(z["out"]["range"], "15")
        self.assertEqual((z["in"]["scale"], z["out"]["scale"]), (1, 1))
        self.assertGreater(z["redrawn"], 0)
        self.assertEqual(z["after"]["range"], "3")                            # fingers lifted off a redrawn radar aren't kept

    def test_a_cars_screen_says_where_to_look_from_the_way_it_is_going(self):
        c = self.scenario("car")
        self.assertIn("car", c["layout"].split())
        self.assertIn("land", c["layout"].split())
        self.assertIn("90", c["course"])
        self.assertEqual(c["expiry"], {"cached": None, "quiet": {"asked": 2, "placed": True}, "soon": {"asked": 2, "placed": True},
                                       "lost": {"asked": 3, "placed": False}, "finding": True, "recovered": True,
                                       "parked": {"slow": 180, "placed": True, "points": 182}, "tunnel": {"stale": None, "placed": False}})
        self.assertRegex(c["where"], r"^(Ahead|On your (left|right)|Ahead on your (left|right)|Behind you( on the (left|right))?|Nearly straight up)")
        self.assertEqual(c["ahead"], 1)
        self.assertFalse(c["compass"])
        self.assertTrue(c["mark"])                                            # says it knows it's a Tesla
        self.assertEqual(c["sky"], "Facing E, 090°")
        self.assertFalse(c["skyCompass"])                                     # nothing to turn with but the car

    def test_a_car_is_followed_out_of_every_place_and_home_again(self):
        f = self.scenario("followCar")
        self.assertEqual((f["home"]["following"], f["home"]["from"]), (False, "you"))
        self.assertEqual({k: f["away"][k] for k in ("following", "from", "aircraft", "places")},
                         {"following": True, "from": "you", "aircraft": True, "places": 2})     # not one of the places
        self.assertRegex(f["away"]["place"], r"^~")
        self.assertEqual((f["homeMarks"], f["note"]), (0, ""))
        self.assertEqual(f["logbookFrom"], [f["away"]["place"]])
        self.assertEqual(f["menu"], {"checked": "true", "words": "The sky around the car, wherever it goes"})
        self.assertEqual((f["back"]["place"], f["back"]["following"]), (f["home"]["place"], False))
        self.assertNotIn("Around", f["station"])
        self.assertEqual(f["loads"], 1)                                       # the page never starts over

    def test_look_up_by_touch_and_through_an_emergency(self):
        u = self.scenario("lookUp")
        self.assertEqual(u["swiped"], {"on": 1, "changed": True})
        self.assertEqual(u["back"], 0)
        self.assertEqual(u["redrawn"], 1)                                     # redrawn under the finger, the swipe still counts
        self.assertEqual(u["about"]["asked"], u["about"]["shown"])            # About is of the one on screen
        e = u["emergency"]
        self.assertEqual((e["words"], e["pager"]), ("Squawk 7700: Emergency", "Emergency: swipe for the rest"))
        self.assertEqual(e["card"], {"emergency": 0, "flight": 1, "hides": 1})     # said once; below it, its flight data
        self.assertRegex(e["aside"]["pager"], r"^1 of \d+ in view$")
        self.assertFalse(e["aside"]["red"])
        self.assertEqual(e["aside"]["on"], 1)                                 # stepping works once it's aside
        self.assertTrue(e["hidden"])
        self.assertTrue(u["logo"])                                            # the first's slow logo isn't on the second
        self.assertLessEqual(u["long"]["first"], u["long"]["more"] + 1, u["long"])
        self.assertGreater(u["long"]["photo"], 100, u["long"])

    def test_the_wall_panel_isnt_zoomed_by_two_fingers(self):
        k = self.scenario("kioskPinch")
        self.assertEqual((k["stored"], k["address"]), (None, "30"))
        self.assertEqual(set(k["ranges"]), {"30"})

    def test_the_tab_lit_after_a_window_turns_into_a_phones(self):
        t = self.scenario("resizeTabs")
        self.assertFalse(t["mark"])                                           # a car's screen only
        self.assertEqual((t["desktop"], t["phone"], t["back"]), (["board"], ["around"], ["board"]))

    def test_the_screen_readout(self):
        r = self.scenario("screen")
        self.assertEqual(r["heads"], ["Screen", "Browser", "Location", "Compass"])
        self.assertEqual(r["car"], "no")                                     # a phone isn't taken for a car

    def test_the_sky_view_turns_with_a_phones_compass(self):
        c = self.scenario("compass")
        self.assertIn("Sky view from home", c["before"])
        self.assertEqual(c["after"], "Facing ENE, 060°")
        self.assertEqual(c["north"], -60)
        self.assertTrue(c["off"])

    def test_a_phone_centres_on_where_it_is(self):
        c = self.scenario("centre")
        self.assertEqual(c["pressed"], "true")
        self.assertRegex(c["legend"], r"nm around you")
        self.assertAlmostEqual(c["homeX"], -20, delta=0.2)                   # home, 3 nm west at 15 nm a side
        self.assertNotRegex(c["words"], r"(?i)over the house|of home")       # measured from the phone, said so
        self.assertNotRegex(c["offLegend"], r"around you")
        self.assertEqual(c["offPressed"], "false")
        self.assertRegex(c["far"]["note"], r"^You're 500 nm from Home, past the 15 nm it watches, so this is Home's sky\. .*Add a place here")
        self.assertFalse(c["far"]["me"])

    def test_a_phone_follows_the_place_that_watches_where_it_is(self):
        f = self.scenario("followPlace")
        self.assertTrue(f["asked"] and all(a is None or re.fullmatch(r"-?\d+\.\d{3},-?\d+\.\d{3}", a) for a in f["asked"]), f["asked"])
        self.assertEqual(f["followed"]["station"], "Vancouver · KPDX")
        self.assertEqual(f["followed"]["by"], "auto")
        self.assertEqual((f["followed"]["seen"]["from"], f["followed"]["seen"]["words"], f["followed"]["seen"]["place"]), ("you", None, "vancouver"))
        self.assertEqual(f["menu"], {"follow": "true", "checked": 1})
        # chosen by hand, it stays, and says which place watches here
        self.assertNotIn("Vancouver", f["byHand"]["station"])
        self.assertEqual(f["byHand"]["by"], "hand")
        self.assertRegex(f["byHand"]["note"], r"^You're 1[34] nm from Home, near the edge of the 15 nm it watches, so aircraft past you to the "
                                             r"north(west)? may be missing\. Vancouver watches where you are")
        self.assertEqual(f["again"], "Vancouver · KPDX")
        self.assertEqual(f["auto"], "auto")

    def test_a_phone_follows_only_when_it_safely_can(self):
        f = self.scenario("followEdges")
        # a place kept from before is taken as chosen; storage that refuses the switch doesn't reload over and over
        for case in ("kept", "blocked"):
            self.assertNotIn("Vancouver", f[case]["station"], case)
            self.assertEqual(f[case]["loads"], 1, case)
        self.assertEqual(f["rough"], "This device can only tell roughly where it is, so distances here are from home.")
        self.assertEqual(f["tapped"], "")

    def test_the_owners_password_is_asked_for_in_the_dialog(self):
        o = self.scenario("ownerPlace")
        self.assertFalse(o["before"])
        self.assertTrue(o["open"])
        self.assertEqual(o["button"], "Sign in and show this place")
        self.assertEqual(o["wrong"], "That isn't the owner's password")
        self.assertEqual(o["asked"], ["places", "wrong", "signin", "places"])
        self.assertEqual(o["place"], "cabin")

    def test_the_quiet_sky_slides(self):
        q = self.scenario("quiet")
        # next flight or quiet sky, fighters heard, restriction, weather
        self.assertGreaterEqual(len(q["desktop"]), 4, q["desktop"])
        self.assertGreaterEqual(len(q["kiosk"]), 4, q["kiosk"])
        r = q["radarSlide"]
        self.assertTrue(r["seen"] and r["shown"] and r["drawn"] >= 1, r)
        self.assertRegex(r["words"], r"aircraft within \d+ nm|quiet spell")
        self.assertTrue(r["hiddenAfter"])
        s = q["sideSlide"]
        self.assertTrue(s["seen"] and s["craft"] and s["fits"] and s.get("tapped"), s)

    def test_an_emergency_takes_the_screen(self):
        e = self.scenario("emergency")
        self.assertEqual((e["red"], e["title"], e["hidden"]), (True, "Emergency", True))
        self.assertIn("7700", e["chip"])
        self.assertIn("EM", e["onRadar"])

    def test_the_scanner_catches_up_and_fills_in_below(self):
        s = self.scenario("scannerCatchUp")
        self.assertEqual(s["caughtUp"], 100)                   # a full page starts the list again
        self.assertEqual(s["missing"], 0)                      # "Show earlier calls" pages down through the rest

    def test_an_offset_across_the_date_line_goes_the_short_way(self):
        self.assertAlmostEqual(self.scenario("dateLine")["x"], 1.2, places=3)

    def test_the_page_says_when_the_server_is_gone(self):
        o = self.scenario("offline")
        self.assertFalse(o["chipBefore"])
        self.assertIn("offline", o["chipAfter"])
        self.assertTrue(o["chipStays"])

    def test_the_wall_panel_never_passes_missing_data_off_as_an_empty_sky(self):
        o = self.scenario("kioskOffline")
        self.assertEqual(o["cold"], {"early": None, "late": "CloudWall isn't answering"})   # nothing answered since it opened: said after 10 s
        lost = o["lost"]                                                     # lost after traffic: said at once; a minute on, the positions go
        self.assertEqual((lost["soon"], lost["note"]), ("CloudWall isn't answering",) * 2)
        self.assertRegex(o["failed"]["note"], r"^Flight data offline for \d+ s$")
        for case in ("lost", "failed"):
            self.assertNotIn("Nothing on the radar", o[case]["caption"], case)
            self.assertIn("No flight data", o[case]["slides"], case)
            self.assertNotIn("Quiet skies", o[case]["slides"], case)
        e = o["empty"]                                                       # a healthy empty sky: said, with no note
        self.assertIsNone(e["note"])
        self.assertIn("Nothing on the radar", e["caption"])
        self.assertIn("Quiet skies", e["slides"])

    def test_every_screen_says_when_no_flight_data_comes(self):
        n = self.scenario("noFlightData")
        for screen in ("desktop", "look", "around", "board"):
            self.assertEqual(n[screen], "No flight data", screen)

    def test_changing_place_from_a_tab_and_losing_one(self):
        p = self.scenario("places")
        self.assertEqual(p["picked"], {"station": "Vancouver · KPDX", "view": "log", "stored": "vancouver"})
        self.assertEqual(p["gone"], {"station": "Home · KPDX", "reloads": 1, "stored": ""})

    def test_opened_at_an_address(self):
        a = self.scenario("addresses")
        self.assertNotEqual(a["log"]["house"], a["log"]["here"])
        self.assertEqual(a["log"]["shown"], a["log"]["house"])               # the house's zone from the first draw
        self.assertEqual(a["malformed"], "board")                             # "#%" breaks nothing: the address still moves between tabs

    def test_an_airline_name_beside_the_radar(self):
        self.assertEqual(self.scenario("kioskName"), {"cut": False, "fits": True, "errors": []})

    def test_the_server_had_nothing_to_complain_of(self):
        log = self.server_log()
        self.assertNotIn("Traceback", log)
        self.assertNotRegex(log, r"(?m)^\S+ \S+ \S+ .*(failed|couldn't)")

    def test_the_control_board(self):
        a = self.scenario("admin")
        self.assertEqual(a["nodes"], 9)                                     # the overview's picture: the sky and every part
        self.assertEqual(a["rail"], ["overview", "stations", "adsb", "radio", "location", "feeds", "routes", "panel", "maps", "access",
                                     "health", "backups", "system", "settings"])
        self.assertIn("feeds", a["railMarked"])
        self.assertGreaterEqual(a["troubles"], 1)
        for page in ("feeds", "location", "panel", "maps", "access", "backups", "health", "settings", "radio"):
            self.assertGreaterEqual(a["pages"][page], 1, page)
        f = a["feeds"]
        self.assertGreaterEqual(f["networks"], 20)
        self.assertGreaterEqual(f["readable"], 5)
        self.assertTrue(f["explained"])
        self.assertEqual(f["check"], "Run the check")
        self.assertEqual(f["keys"], 3)                                      # adsb.lol's key (on its two cards) and Fly Italy's
        self.assertEqual(a["views"], ["#health/problems false", "#health/alerts true", "#health/history false", "#health/known false"])
        self.assertIn("No calls heard yet", a["callLog"])
        self.assertEqual(float(a["radiusAfter"]), float(a["radiusBefore"]) + 1)   # two steps of half a mile on the ring
        self.assertIn("tracking radius", a["dock"])                         # waiting for a restart
        self.assertEqual(a["firsts"], {"radar & maps": "Radar & maps", "radio: channels": "Radio: Channels", "back up now": "Back up now",
                                       "domain name": "Domain name"})      # search: a page, a part of one, a button, a setting
        self.assertEqual(a["found"], "#panel/kiosk.quiet")
        self.assertEqual(a["old"], "#backups")
        self.assertEqual(a["lost"], [])
        self.assertEqual(a["renamed"], [])
        r = a["review"]
        self.assertGreaterEqual(r["rows"], 60)
        self.assertIn(f"{float(a['radiusAfter']):g} nm around it", r["said"])
        self.assertEqual(r["strays"], ["[map] when_idle"])
        self.assertEqual(r["straysAfter"], 0)
        self.assertEqual(len(r["dock"]), 2)
        self.assertEqual(r["dockAfterUndo"], 1)
        self.assertTrue(r["explained"])


if __name__ == "__main__":
    unittest.main()
