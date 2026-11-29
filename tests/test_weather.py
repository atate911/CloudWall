import json
import time
import unittest

import support

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule       # the guard that keeps tests off the network


class WeatherTest(unittest.TestCase):
    def test_decoding(self):
        from cloudwall.gather import weather as W
        self.assertEqual([W.parse_vis(v) for v in ("10+", "1 1/2", "1/4", 6, None)], [10, 1.5, 0.25, 6, None])
        self.assertEqual(W.ceiling([{"cover": "FEW", "base": 900}, {"cover": "BKN", "base": 2100}, {"cover": "OVC", "base": 6000}]), 2100)
        self.assertEqual([W.category(400, 10), W.category(900, 10), W.category(3000, 10), W.category(None, 4), W.category(None, 10)],
                         ["LIFR", "IFR", "MVFR", "MVFR", "VFR"])
        self.assertEqual(W.wx_words("-RA BR"), "light rain, mist")
        self.assertEqual(W.wx_words("+TSRA"), "heavy thunderstorm with rain")
        self.assertEqual(W.wx_words("SHRA"), "rain showers")
        self.assertEqual(W.humidity(9.0, 7.0), 87)
        self.assertAlmostEqual(W.density_altitude(23, 9.0, 1018.7), -836, delta=20)   # cool, high pressure: well below field

    def test_real_shapes(self):
        from cloudwall.gather import weather as W
        m = {"icaoId": "KPDX", "obsTime": 1794890160, "temp": 8.9, "dewp": 6.7, "wdir": 0, "wspd": 0, "visib": "10+",
             "altim": 1018.7, "metarType": "SPECI", "rawOb": "SPECI KPDX ...", "elev": 7, "cover": "BKN", "fltCat": "VFR",
             "clouds": [{"cover": "FEW", "base": 2000}, {"cover": "SCT", "base": 2500}, {"cover": "BKN", "base": 6000}]}
        d = W.decode_metar(m, 23)
        self.assertEqual((d["ceiling"], d["category"], d["altimeter_inhg"], d["visibility"], d["special"]), (6000, "VFR", 30.08, 10, True))
        self.assertEqual([c["oktas"] for c in d["clouds"]], [2, 4, 6])
        t = W.decode_taf({"rawTAF": "TAF", "fcsts": [{"timeFrom": 1, "timeTo": 2, "wdir": "VRB", "wspd": 4, "visib": "6+",
                                                      "clouds": [{"cover": "OVC", "base": 4000}]}]})
        p = t["periods"][0]
        self.assertEqual((p["category"], p["wind"]["variable"], p["visibility"], p["visibility_plus"]), ("VFR", True, 6, True))
        t = W.decode_taf({"issueTime": "2026-11-29T11:40:00.000Z", "fcsts": [{"timeFrom": 1, "timeTo": 2, "visib": 6}]})
        self.assertEqual((t["issued"], t["periods"][0]["visibility_plus"]), (1795952400, False))     # "6SM" is six, not more

    def test_a_passing_group_is_judged_with_what_it_leaves_unsaid(self):
        from cloudwall.gather import weather as W
        # EGLL's, as the service gives it: the TEMPOs name only what differs
        t = W.decode_taf({"fcsts": [
            {"timeFrom": 0, "timeTo": 100, "wdir": 130, "wspd": 10, "visib": "6+", "clouds": [{"cover": "BKN", "base": 800}]},
            {"timeFrom": 10, "timeTo": 50, "fcstChange": "TEMPO", "wdir": 170, "wspd": 16},                # only the wind
            {"timeFrom": 10, "timeTo": 50, "fcstChange": "TEMPO", "probability": 30, "visib": 2.8, "wxString": "DZ"},
            {"timeFrom": 100, "timeTo": 200, "timeBec": 120, "fcstChange": "BECMG", "wdir": 280, "wspd": 5, "visib": "6+",
             "wxString": "NSW", "clouds": [{"cover": "NSC", "base": None}]},
            {"timeFrom": 150, "timeTo": 200, "fcstChange": "PROB", "probability": 30, "visib": 4.35}]})
        self.assertEqual([p["category"] for p in t["periods"]], ["IFR", "IFR", "IFR", "VFR", "MVFR"])
        self.assertEqual((t["periods"][1]["ceiling"], t["periods"][1]["visibility"]), (None, None))     # its own stays its own
        self.assertEqual((t["periods"][3]["becoming_by"], t["periods"][3]["weather"]), (120, ""))

    def test_what_cannot_be_said_is_not_said(self):
        from cloudwall.gather import weather as W
        self.assertIsNone(W.category(None, None))                # no visibility: clear skies alone aren't VFR
        self.assertIsNone(W.category(5000, None))
        self.assertEqual(W.category(400, None), "LIFR")          # but a low ceiling decides by itself
        d = W.decode_metar({"visib": 0.06, "vertVis": 1, "clouds": [{"cover": "OVX", "base": None}]}, 0)
        self.assertEqual((d["ceiling"], d["category"]), (100, "LIFR"))
        # Redmond's "VV002" as the service sends it: 200 ft, not 2
        d = W.decode_metar({"visib": "1/2", "vertVis": 2, "clouds": [{"cover": "OVX", "base": 200}]}, 0)
        self.assertEqual(d["ceiling"], 200)
        self.assertEqual([W.wx_words(w) for w in ("-RADZ", "VCSH", "NSW", "BCFG", "-TSRAGR", "+FC")],
                         ["light rain and drizzle", "nearby showers", "", "patches of fog", "light thunderstorm with rain and hail", "tornado"])
        now = time.time()
        self.assertEqual([W.is_stale(now - 3600, now), W.is_stale(now - 4 * 3600, now), W.is_stale(None, now)], [False, True, True])

    def test_demo(self):
        from cloudwall.gather import weather as W
        short, full = W.demo()
        self.assertEqual(len(full["history"]), 25)
        self.assertTrue(full["taf"]["periods"])
        json.dumps(full)



class WeatherWordsTest(unittest.TestCase):
    """The words the Weather tab shows, worked out on the server."""
    RUNWAYS = [{"name": "10R/28L", "ends": [[45.59515, -122.62151], [45.58051, -122.5839]]},
               {"name": "10L/28R", "ends": [[45.59654, -122.60006], [45.58343, -122.56644]]},
               {"name": "03/21", "ends": [[45.58241, -122.61686], [45.59406, -122.60026]]}]

    def rep(self, t, cat, ceil, vis=10, wx="", wind=(300, 6), clouds=None):
        return {"time": t, "category": cat, "ceiling": ceil, "visibility": vis, "visibility_plus": vis >= 10, "weather": wx,
                "wind": {"dir": wind[0], "speed": wind[1], "gust": None, "variable": False},
                "clouds": clouds if clouds is not None else ([{"cover": "OVC", "base": ceil}] if ceil else [])}

    def test_a_report_and_a_forecast_period(self):
        from cloudwall.gather import weather_words as WW
        r = WW.report(self.rep(0, "VFR", 9500, wx="light rain", wind=(20, 3)))
        self.assertEqual(r["summary"], "Light rain, overcast at 9,500 ft, 10+ miles visibility, from 020° (NNE) at 3 kt")
        self.assertEqual((r["wind"], r["sky"], r["visibility"]), ("From 020° (NNE) at 3 kt", "Overcast at 9,500 ft", "10+ miles visibility"))
        self.assertEqual(WW.report(self.rep(0, "LIFR", 200, vis=0.5, wind=(0, 0), clouds=[{"cover": "OVX", "base": 200}]))["summary"],
                         "Obscured at 200 ft, ½ mile visibility, calm wind")
        p = {"wind": {"dir": 100, "speed": 12, "gust": 22}, "visibility": 6, "visibility_plus": True, "weather": "light rain showers",
             "clouds": [{"cover": "SCT", "base": 2500}, {"cover": "OVC", "base": 3500}]}
        self.assertEqual(WW.period(p), "100° 12 gusting 22 kt · 6+ miles in light rain showers · scattered 2,500, overcast 3,500")
        self.assertEqual(WW.period({"change": "TEMPO", "visibility": 3, "weather": "light rain", "clouds": []}),
                         "3 miles in light rain")                             # a passing group's silence isn't a clear sky

    def test_each_runways_share_of_the_wind(self):
        from cloudwall.gather import weather_words as WW
        w = WW.runway_winds({"dir": 110, "speed": 9, "gust": 20, "variable": False}, self.RUNWAYS)
        self.assertEqual([e["runway"] for e in w], ["10L/R", "03", "21", "28L/R"])
        self.assertAlmostEqual(w[0]["head"], 8.9, delta=0.2)
        self.assertAlmostEqual(w[-1]["head"], -8.9, delta=0.2)                # a tailwind on 28
        self.assertTrue(w[0]["gust_head"] > w[0]["head"])
        self.assertEqual({e["head"] for e in WW.runway_winds({"dir": None, "speed": 0}, self.RUNWAYS)}, {0})

    def test_the_headline_says_what_changes(self):
        from cloudwall.gather import weather_words as WW
        now = 278 * 3600                                      # 2 PM, UTC
        full = {"now": self.rep(now - 600, "VFR", 6000, clouds=[{"cover": "SCT", "base": 3500}, {"cover": "BKN", "base": 6000}]),
                "taf": {"periods": [
                    {"from": now - 3600, "to": now + 8 * 3600, "change": None, "category": "VFR", "ceiling": 6000, "weather": "",
                     "visibility": 6, "wind": {"dir": 300, "speed": 6}, "clouds": [{"cover": "BKN", "base": 6000}]},
                    {"from": now + 8 * 3600, "to": now + 24 * 3600, "change": "FM", "category": "MVFR", "ceiling": 2500,
                     "weather": "light rain", "visibility": 5, "wind": {"dir": 150, "speed": 10, "gust": 22},
                     "clouds": [{"cover": "BKN", "base": 2500}]}]}}
        h = WW.headline(full, self.RUNWAYS, {"dir": "west", "runways": "28L / 28R"}, "UTC", "PDX", now=now)
        self.assertEqual(h, "VFR, broken at 6,000 ft. MVFR from 10 PM: light rain, broken at 2,500 ft. With the forecast wind from "
                            "the south-southeast from 10 PM, PDX will probably turn round to land on 10L and 10R. Gusts to 22 kt from 10 PM.")
        self.assertNotIn("turn round", WW.headline(full, self.RUNWAYS, None, "UTC", "PDX", now=now))     # landing unknown: no guess

    def test_the_notes_along_the_day(self):
        from cloudwall.gather import weather_words as WW
        now = 1_000_000
        hist = [self.rep(now - h * 3600, cat, ceil, wx=wx) for h, cat, ceil, wx in
                [(20, "MVFR", 2000, ""), (19, "LIFR", 400, ""), (18, "IFR", 600, ""), (15, "VFR", 6000, ""), (6, "VFR", 6000, "light rain")]]
        texts = [n["text"] for n in WW.notes({"history": hist, "taf": {}}, now=now)]
        self.assertEqual(texts, ["LIFR, cloud at 400 ft", "VFR again", "Light rain begins"])      # the worst wins a crowd
        self.assertEqual(WW.clock(43200, "UTC"), "noon")
        self.assertEqual(WW.clock(1795969080, "America/Los_Angeles"), "8:18 AM")



class HazardsTest(unittest.TestCase):
    HOME = {"lat": 45.5958, "lon": -122.6092}

    def test_near_the_airport_most_serious_first(self):
        from cloudwall.gather import hazards as HZ
        out = HZ.near(*HZ.demo(self.HOME), self.HOME["lat"], self.HOME["lon"], 50, fzl="the freezing level (about 5,000 ft)")
        items = out["items"]
        self.assertEqual([h["title"] for h in items],
                         ["Struck by lightning", "Icing: moderate, in cloud and rain", "Low cloud and poor visibility (IFR)", "Light turbulence"])
        self.assertTrue(items[0]["urgent"])
        self.assertEqual(items[0]["detail"], "Airbus A330-300 at 13,500 ft, 35 nm S.")
        self.assertEqual((items[1]["over"], items[1]["source"]), (True, "AIRMET Zulu"))
        self.assertEqual(items[1]["detail"], "From the freezing level (about 5,000 ft) to FL200.")
        self.assertFalse(items[2]["over"])
        self.assertIn("No SIGMETs or center weather advisories", out["clear"])
        self.assertNotIn("No icing advised or reported", out["clear"])
        # out of reach, it isn't there; and unfetched advisories aren't said to be clear
        self.assertEqual(HZ.near(*HZ.demo(self.HOME), 40.0, -110.0, 50)["items"], [])
        self.assertEqual(HZ.near(None, [], self.HOME["lat"], self.HOME["lon"], 50)["clear"], [])

    def test_pilot_reports_in_words(self):
        from cloudwall.gather import hazards as HZ
        lat, lon = self.HOME["lat"], self.HOME["lon"]
        ice = HZ.pirep({"rawOb": "EUG UA /OV EUG100050/TM 1910/FL160/TP E75L/TA M09/IC MOD RIME", "fltLvl": 160, "acType": "E75L",
                        "icgInt1": "MOD", "icgType1": "RIME", "temp": -9, "lat": lat - 1.5, "lon": lon, "obsTime": 0}, lat, lon)
        self.assertEqual((ice["title"], ice["detail"]), ("Moderate rime ice", "Embraer 175 at 16,000 ft, 90 nm S, -9°C outside."))
        tops = HZ.pirep({"rawOb": "EUG UA /OV EUG/TM 0723/FL005/TP B39M/SK OVC005-TOP015", "fltLvl": 5, "acType": "B39M",
                         "lat": lat, "lon": lon, "obsTime": 0}, lat, lon, 23)
        self.assertEqual((tops["title"], tops["detail"]), ("Overcast at 500 ft, tops 1,500 ft", "Boeing 737 MAX 9 on the approach, over the airport."))
        self.assertIsNone(HZ.pirep({"rawOb": "UA /OV SEA/TB NEG/IC NEG", "tbInt1": "NEG", "lat": lat, "lon": lon}, lat, lon))

    def test_an_area_reaches_by_its_nearest_edge(self):
        from cloudwall.gather import hazards as HZ
        square = [[0, 0], [0, 1], [1, 1], [1, 0]]
        self.assertEqual(HZ.reach(square, 0.5, 0.5), (True, 0.0))
        over, nm = HZ.reach(square, 0.5, 1.5)
        self.assertFalse(over)
        self.assertAlmostEqual(nm, 30, delta=1)                     # half a degree of longitude at the equator


class AirportsAroundTest(unittest.TestCase):
    def test_reports_and_forecasts_nearest_first(self):
        from unittest import mock
        from cloudwall.gather import area
        metars = [{"icaoId": "KTTD", "name": "Portland/Troutdale Arpt, OR, US", "lat": 45.55, "lon": -122.40, "obsTime": 100, "elev": 11,
                   "visib": "10+", "wdir": 80, "wspd": 17, "wgst": 27, "clouds": [{"cover": "BKN", "base": 9000}], "temp": 9, "dewp": 4},
                  {"icaoId": "KSLE", "name": "Salem Muni, OR, US", "lat": 44.91, "lon": -123.00, "obsTime": 100, "elev": 65,
                   "visib": 4, "wxString": "BR", "clouds": [{"cover": "BKN", "base": 800}], "temp": 6, "dewp": 6},
                  {"icaoId": "KPDX", "name": "Portland Intl", "lat": 45.59, "lon": -122.6, "obsTime": 100},           # the place's own
                  {"icaoId": "KBLI", "name": "Far away", "lat": 48.8, "lon": -122.5, "obsTime": 100}]
        tafs = [{"icaoId": "KSLE", "issueTime": "2026-11-29T11:30:00Z", "fcsts": [{"timeFrom": 0, "timeTo": 50, "visib": 4, "clouds": []}]}]
        with mock.patch.object(area, "get_list", side_effect=lambda url: tafs if "/taf?" in url else metars):
            got = area.fetch("KPDX", 45.5958, -122.6092, 100)
        self.assertEqual([(a["icao"], a["name"], a["category"]) for a in got], [("KTTD", "Portland/Troutdale", "VFR"), ("KSLE", "Salem", "IFR")])
        self.assertIsNone(got[0]["forecast"])
        self.assertEqual(got[1]["forecast"][0]["category"], "MVFR")
        self.assertEqual(got[1]["summary"], "Mist, broken at 800 ft, 4 miles visibility")

    def test_demo(self):
        from cloudwall.gather import area
        got = area.demo({"lat": 45.5958, "lon": -122.6092}, "KPDX")
        self.assertTrue(got and all(a["icao"] != "KPDX" for a in got))
        json.dumps(got)


class AloftTest(unittest.TestCase):
    def test_the_models_levels(self):
        from cloudwall.gather import aloft
        h = {"time": ["2026-11-29T12:00", "2026-11-29T13:00"], "freezing_level_height": [1890.0, 1950.0]}
        for p, z, d, kt, t in ((850, 1500, 150, 28, 0.4), (300, 9150, 230, 104, -46.2)):
            for v, val in (("geopotential_height", z), ("wind_direction", d), ("wind_speed", kt), ("temperature", t)):
                h[f"{v}_{p}hPa"] = [val, val]
        h["temperature_500hPa"] = [None, None]                     # a level the model leaves out
        got = aloft.parse({"hourly": h}, now=1795953600 + 600)
        self.assertEqual([(l["ft"], l["dir"], l["kt"]) for l in got["levels"]], [(4900, 150, 28), (30000, 230, 104)])
        self.assertEqual((got["freezing_ft"], len(got["freezing"])), (6200, 2))


class TFRTest(unittest.TestCase):
    XML = """<XNOTAM-Update><Group><Add><Not><NotUid><txtLocalName>261121 Parade Portland, OR DHS - UAS Only</txtLocalName></NotUid>
      <dateEffective>2026-11-21T21:00:00</dateEffective><dateExpire>2026-11-22T04:59:00</dateExpire>
      <TfrNot><codeType>99.7</codeType><TFRAreaGroup><aseTFRArea><codeDistVerUpper>HEI</codeDistVerUpper><valDistVerUpper>400</valDistVerUpper>
      <uomDistVerUpper>FT</uomDistVerUpper><codeDistVerLower>HEI</codeDistVerLower><valDistVerLower>0</valDistVerLower><uomDistVerLower>FT</uomDistVerLower>
      </aseTFRArea></TFRAreaGroup></TfrNot><txtDescrUSNS>FULL TEXT</txtDescrUSNS></Not></Add></Group></XNOTAM-Update>"""

    def test_parse_detail(self):
        from cloudwall.gather.tfr import parse_detail
        d = parse_detail(self.XML)
        self.assertEqual(d["name"], "Parade Portland, OR DHS - UAS Only")
        self.assertTrue(d["drones_only"])
        self.assertEqual(d["kind"], "Security")
        self.assertEqual((d["floor"]["text"], d["ceiling"]["text"]), ("the surface", "400 ft above ground"))
        self.assertEqual(d["end"] - d["start"], 7 * 3600 + 59 * 60)

    def test_nearby_only_and_cached(self):
        from cloudwall.gather.tfr import TFRs
        home = {"lat": 45.59, "lon": -122.47}
        square = lambda lat, lon, r: {"type": "Polygon", "coordinates": [[[lon - r, lat - r], [lon + r, lat - r], [lon + r, lat + r], [lon - r, lat + r], [lon - r, lat - r]]]}
        shapes = {"features": [
            {"properties": {"NOTAM_KEY": "6/1111-1-FDC-F", "LAST_MODIFICATION_DATETIME": "1"}, "geometry": square(45.59, -122.47, 0.05)},
            {"properties": {"NOTAM_KEY": "6/2222-1-FDC-F", "LAST_MODIFICATION_DATETIME": "1"}, "geometry": square(38.9, -77.0, 0.1)}]}
        texts = []
        lists = []
        t = TFRs(fetch_json=lambda url, timeout: lists.append(url) or shapes, fetch_text=lambda url, timeout: texts.append(url) or self.XML)
        out = t.near(t.fetch(), home, 30, now=1e9)
        self.assertEqual([x["id"] for x in out], ["6/1111"])
        self.assertEqual(out[0]["dist_nm"], 0.0)                     # home is inside it
        t.near(t.fetch(), home, 30, now=1e9)
        self.assertEqual(len(texts), 1)
        # the one list serves every place: another, by Washington, takes its own share of it
        self.assertEqual([x["id"] for x in t.near(shapes["features"], {"lat": 38.9, "lon": -77.0}, 30, now=1e9)], ["6/2222"])
        self.assertEqual(len(lists), 2)

    def test_the_records_the_faa_issues_now(self):
        """A paragraph after the regulation, drone restrictions under 49 U.S.C. 44812 with the
        requesting office's reference before the name, and records named only by their number."""
        from cloudwall.gather.tfr import TFRs, parse_detail
        drones = parse_detail(self.XML.replace("261121 Parade Portland, OR DHS - UAS Only", "2026-44812-CSA-0138 MDW Mag Mile Lights")
                              .replace("99.7", "44812"))
        self.assertEqual((drones["name"], drones["drones_only"]), ("MDW Mag Mile Lights", True))
        fire = self.XML.replace("261121 Parade Portland, OR DHS - UAS Only", "6/1111").replace("99.7", "91.137(a)(1)")
        self.assertEqual((parse_detail(fire)["kind"], parse_detail(fire)["drones_only"]),
                         ("Disaster or hazard area (often a wildfire)", False))
        ring = [[-122.5, 45.5], [-122.4, 45.5], [-122.4, 45.7], [-122.5, 45.7], [-122.5, 45.5]]
        shapes = {"features": [
            {"properties": {"NOTAM_KEY": "6/1111-1-FDC-F", "TITLE": "Camas, WA, Saturday, November 21, 2026 Local"},
             "geometry": {"type": "Polygon", "coordinates": [ring]}},
            {"properties": {"NOTAM_KEY": "6/3333-1-FDC-F"}, "geometry": None}]}       # no shape: left out, not an error
        t = TFRs(fetch_json=lambda url, timeout: shapes, fetch_text=lambda url, timeout: fire)
        near = t.near(t.fetch(), {"lat": 45.59, "lon": -122.47}, 30, now=1e9)
        self.assertEqual([(x["id"], x["name"]) for x in near], [("6/1111", "Camas, WA")])


class ContrailTest(unittest.TestCase):
    def test_schmidt_appleman(self):
        from cloudwall.gather.contrails import level, for_altitude
        self.assertEqual(level(250, -30, 100, 10400)["state"], "none")          # too warm at any humidity
        self.assertEqual(level(250, -55, 20, 10400)["state"], "short")          # cold but dry: forms, fades
        self.assertEqual(level(250, -55, 110, 10400)["state"], "persistent")    # ice-saturated: lingers
        c = {"levels": [level(250, -55, 110, 10400)]}
        self.assertEqual(for_altitude(c, 34000), "persistent")
        self.assertIsNone(for_altitude(c, 12000))

    @unittest.skipUnless(hasattr(time, "tzset"), "needs tzset")
    def test_the_forecast_hours_are_utc(self):
        import os
        from cloudwall.gather import contrails
        hours = {"time": [f"2026-07-15T{h:02d}:00" for h in range(24)]}
        for p in contrails.LEVELS:                                      # each hour a degree colder, to tell them apart
            hours.update({f"temperature_{p}hPa": [-30.0 - h for h in range(24)], f"relative_humidity_{p}hPa": [50] * 24,
                          f"geopotential_height_{p}hPa": [10000] * 24})
        real, tz = contrails.get_json, os.environ.get("TZ")
        contrails.get_json = lambda url, timeout=0: {"hourly": hours}
        os.environ["TZ"] = "America/Los_Angeles"                        # in July its clock is on daylight time
        time.tzset()
        try:
            noon = 1784116800                                           # 2026-07-15 12:00 UTC
            c = contrails.fetch(45.6, -122.5, now=noon + 600)
            self.assertEqual((c["at"], c["levels"][0]["temp_c"]), (noon, -42.0))     # the 12:00 hour, not 13:00's
        finally:
            contrails.get_json = real
            os.environ.pop("TZ", None) if tz is None else os.environ.update(TZ=tz)
            time.tzset()


if __name__ == "__main__":
    unittest.main()
