import json
import time
import unittest

import support

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule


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
        # TEMPOs name only what differs
        t = W.decode_taf({"fcsts": [
            {"timeFrom": 0, "timeTo": 100, "wdir": 130, "wspd": 10, "visib": "6+", "clouds": [{"cover": "BKN", "base": 800}]},
            {"timeFrom": 10, "timeTo": 50, "fcstChange": "TEMPO", "wdir": 170, "wspd": 16},
            {"timeFrom": 10, "timeTo": 50, "fcstChange": "TEMPO", "probability": 30, "visib": 2.8, "wxString": "DZ"},
            {"timeFrom": 100, "timeTo": 200, "timeBec": 120, "fcstChange": "BECMG", "wdir": 280, "wspd": 5, "visib": "6+",
             "wxString": "NSW", "clouds": [{"cover": "NSC", "base": None}]},
            {"timeFrom": 150, "timeTo": 200, "fcstChange": "PROB", "probability": 30, "visib": 4.35}]})
        self.assertEqual([p["category"] for p in t["periods"]], ["IFR", "IFR", "IFR", "VFR", "MVFR"])
        self.assertEqual((t["periods"][1]["ceiling"], t["periods"][1]["visibility"]), (None, None))     # not filled in from the base
        self.assertEqual((t["periods"][3]["becoming_by"], t["periods"][3]["weather"]), (120, ""))

    def test_what_cannot_be_said_is_not_said(self):
        from cloudwall.gather import weather as W
        self.assertIsNone(W.category(None, None))                # no visibility: clear skies alone aren't VFR
        self.assertIsNone(W.category(5000, None))
        self.assertEqual(W.category(400, None), "LIFR")
        d = W.decode_metar({"visib": 0.06, "vertVis": 1, "clouds": [{"cover": "OVX", "base": None}]}, 0)
        self.assertEqual((d["ceiling"], d["category"]), (100, "LIFR"))
        # "VV002" as the service sends it: 200 ft, not 2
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
        self.assertEqual(WW.period({"wind": {"dir": None, "speed": 8, "variable": False}, "clouds": []}), "8 kt, direction not reported · clear")

    def test_each_runways_share_of_the_wind(self):
        from cloudwall.gather import weather_words as WW
        w = WW.runway_winds({"dir": 110, "speed": 9, "gust": 20, "variable": False}, self.RUNWAYS)
        self.assertEqual([e["runway"] for e in w], ["10L/R", "03", "21", "28L/R"])
        self.assertAlmostEqual(w[0]["head"], 8.9, delta=0.2)
        self.assertAlmostEqual(w[-1]["head"], -8.9, delta=0.2)
        self.assertTrue(w[0]["gust_head"] > w[0]["head"])
        self.assertEqual({e["head"] for e in WW.runway_winds({"dir": None, "speed": 0}, self.RUNWAYS)}, {0})

    WINDS = {"calm": {"dir": None, "speed": 0, "gust": None, "variable": False},
             "missing": {"dir": None, "speed": None, "gust": None, "variable": False},
             "vrb3": {"dir": None, "speed": 3, "gust": None, "variable": True},
             "vrb9": {"dir": None, "speed": 9, "gust": None, "variable": True},
             "no direction": {"dir": None, "speed": 8, "gust": 14, "variable": False},
             "fixed": {"dir": 300, "speed": 9, "gust": None, "variable": False},
             "gusting": {"dir": 250, "speed": 12, "gust": 22, "variable": False}}

    def test_the_wind_in_every_state(self):
        from cloudwall.gather import weather_words as WW
        west = {"dir": "west", "runways": "28L / 28R"}
        said = {}
        for name, w in self.WINDS.items():
            winds = WW.runway_winds(w, self.RUNWAYS)
            said[name] = (WW.runway_words(w, winds, west), WW.wind_brief(w), WW.report({"wind": w, "clouds": []})["wind"])
            heads = {e["head"] for e in winds} | {e["cross"] for e in winds}
            if name in ("missing", "vrb3", "vrb9", "no direction"):
                self.assertEqual(heads, {None}, name)                # no steady wind: nothing to split
            elif name == "calm":
                self.assertEqual(heads, {0}, name)
        self.assertEqual(said, {
            "calm": ("Calm.", "calm", "Calm wind"),
            "missing": ("Wind not reported.", "wind not reported", "Wind not reported"),
            "vrb3": ("Variable at 3 kt: no steady crosswind to give.", "variable wind 3 kt", "Variable at 3 kt"),
            "vrb9": ("Variable at 9 kt: no steady crosswind to give.", "variable wind 9 kt", "Variable at 9 kt"),
            "no direction": ("Wind 8 kt, gusting 14, direction not reported: no crosswind to give.", "wind 8G14 kt, direction not reported",
                             "Wind 8 kt, gusting 14, direction not reported"),
            "fixed": ("Straight down 28L/R.", "wind 9 kt", "From 300° (WNW) at 9 kt"),
            "gusting": ("8 kt down 28L/R, 9 across (gusts 17).", "wind 12G22 kt", "From 250° (WSW) at 12 kt, gusting 22")})
        fixed = WW.runway_winds(self.WINDS["fixed"], self.RUNWAYS)
        self.assertEqual(WW.runway_words(self.WINDS["fixed"], fixed, None), "Best into the wind: 28L/R.")     # no landings seen
        self.assertEqual(WW.runway_words(self.WINDS["fixed"], fixed, {"dir": "east", "runways": "10L / 10R"}), "A 9 kt tailwind on 10L/R.")
        self.assertEqual(WW.runway_words(self.WINDS["vrb9"], WW.runway_winds(self.WINDS["vrb9"], self.RUNWAYS), None),
                         "Variable at 9 kt: no steady crosswind to give.")

    def test_the_short_weather_says_the_wind_in_words(self):
        from unittest import mock
        from cloudwall.gather import weather as W
        metar = {"icaoId": "KPDX", "obsTime": 100, "visib": "10+", "cover": "CLR", "clouds": [], "rawOb": "METAR KPDX ..."}
        for wind, words in (({"wdir": None, "wspd": None}, "wind not reported"), ({"wdir": 0, "wspd": 0}, "calm"),
                            ({"wdir": "VRB", "wspd": 3}, "variable wind 3 kt"), ({"wdir": 280, "wspd": 12, "wgst": 22}, "wind 12G22 kt"),
                            ({"wspd": 8}, "wind 8 kt, direction not reported")):
            with mock.patch.object(W, "get_json", side_effect=lambda url: [] if "/taf?" in url else [dict(metar, **wind)]):
                short, full = W.fetch_all("KPDX")
            self.assertEqual(short["wind_words"], words)
        self.assertEqual(W.demo()[0]["wind_words"], "wind 6 kt")

    def test_the_sky_in_every_state(self):
        from cloudwall.gather import weather as W
        from cloudwall.gather import weather_words as WW
        reps = {"sct only": {"cover": "SCT", "clouds": [{"cover": "SCT", "base": 3500}]},
                "vv": {"cover": "OVX", "vertVis": 1, "clouds": [{"cover": "OVX", "base": None}]},
                "obscured, no height": {"cover": "OVX", "clouds": [{"cover": "OVX", "base": None}]},
                "clr": {"cover": "CLR", "clouds": []},
                "cavok": {"cover": "CAVOK", "clouds": []},
                "absent": {"clouds": []}}
        got = {name: (lambda d: (d["ceiling"], d["words"]["sky"], d["words"]["ceiling"]))(W.worded({"now": W.decode_metar(dict(m, visib="10+"), 0), "history": []})["now"])
               for name, m in reps.items()}
        self.assertEqual(got, {"sct only": (None, "Scattered at 3,500 ft", "None"),
                               "vv": (100, "Sky obscured at 100 ft", "100 ft"),
                               "obscured, no height": (None, "Sky obscured", None),
                               "clr": (None, "Clear skies", "None"),
                               "cavok": (None, "Clear skies", "None"),
                               "absent": (None, "Sky not reported", None)})
        self.assertEqual(WW.sky({"clouds": [{"cover": "NSC", "base": None}]}), "clear")     # a forecast's "no significant cloud"
        self.assertEqual(WW.report({"clouds": [], "visibility": 10, "wind": self.WINDS["calm"]})["summary"],
                         "Sky not reported, 10+ miles visibility, calm wind")

    def full(self, now, light=False):
        return {"now": self.rep(now - 600, "VFR", 6000, clouds=[{"cover": "SCT", "base": 3500}, {"cover": "BKN", "base": 6000}]),
                "taf": {"periods": [
                    {"from": now - 3600, "to": now + 8 * 3600, "change": None, "category": "VFR", "ceiling": 6000, "weather": "",
                     "visibility": 6, "wind": {"dir": 300, "speed": 6}, "clouds": [{"cover": "BKN", "base": 6000}]},
                    {"from": now + 8 * 3600, "to": now + 24 * 3600, "change": "FM", "category": "MVFR", "ceiling": 2500,
                     "weather": "light rain", "visibility": 5, "wind": {"dir": 150, "speed": 3 if light else 10, "gust": None if light else 22},
                     "clouds": [{"cover": "BKN", "base": 2500}]}]}}

    def test_the_headline_says_what_changes(self):
        from cloudwall.gather import weather_words as WW
        now = 278 * 3600                                      # 2 PM, UTC
        h = WW.headline(self.full(now), self.RUNWAYS, {"dir": "west", "runways": "28L / 28R"}, "UTC", "PDX", now=now)
        self.assertEqual(h, "Dry until 10 PM, broken at 6,000 ft. Then MVFR, light rain, broken at 2,500 ft, and the wind from the "
                            "south-southeast will probably turn PDX round to land east. Gusts to 22 kt from 10 PM.")
        self.assertNotIn("turn", WW.headline(self.full(now), self.RUNWAYS, None, "UTC", "PDX", now=now))

    def test_which_way_they_will_land(self):
        from cloudwall.gather import weather_words as WW
        now = 278 * 3600
        west = {"dir": "west", "runways": "28L / 28R"}
        got = WW.flow_ahead(self.full(now), self.RUNWAYS, west, now=now)
        self.assertEqual([(s["from"] - now, s["to"] - now, s["dir"], s["runways"]) for s in got],
                         [(0, 8 * 3600, "west", "28L / 28R"), (8 * 3600, 24 * 3600, "east", "10L / 10R")])
        self.assertEqual([s["dir"] for s in WW.flow_ahead(self.full(now, light=True), self.RUNWAYS, west, now=now)], ["west"])  # 3 kt turns nobody
        self.assertEqual(WW.flow_ahead(self.full(now), [], west, now=now), [])
        log = [{"time": now - 30 * 3600, "dir": "west", "runways": "28L / 28R"}, {"time": now - 10 * 3600, "dir": None, "runways": None},
               {"time": now - 6 * 3600, "dir": "east", "runways": "10L / 10R"}]
        self.assertEqual([(s["from"] - now, s["to"] - now, s["dir"]) for s in WW.flow_seen(log, now)],
                         [(-24 * 3600, -10 * 3600, "west"), (-6 * 3600, 0, "east")])         # a day back; the gap left out

    def test_the_barometer(self):
        from cloudwall.gather import weather_words as WW
        hist = [{"time": h * 3600, "altimeter_inhg": v} for h, v in ((0, 30.12), (1, 30.10), (2, 30.09), (3, 30.08))]
        self.assertEqual(WW.pressure(hist), {"change": -0.04, "hours": 3, "words": "falling, 0.04 in 3 h"})
        self.assertEqual(WW.pressure([dict(r, altimeter_inhg=30.0) for r in hist])["words"], "steady")
        self.assertIsNone(WW.pressure(hist[-1:]))

    def test_the_notes_along_the_day(self):
        from cloudwall.gather import weather_words as WW
        now = 1_000_000
        hist = [self.rep(now - h * 3600, cat, ceil, wx=wx) for h, cat, ceil, wx in
                [(20, "MVFR", 2000, ""), (19, "LIFR", 400, ""), (18, "IFR", 600, ""), (15, "VFR", 6000, ""), (6, "VFR", 6000, "light rain")]]
        texts = [n["text"] for n in WW.notes({"history": hist, "taf": {}}, now=now)]
        self.assertEqual(texts, ["LIFR, cloud at 400 ft", "VFR again", "Light rain begins"])      # the worst wins a crowd
        self.assertEqual(WW.clock(43200, "UTC"), "noon")
        self.assertEqual(WW.clock(1795969080, "America/Los_Angeles"), "8:18 AM")



class ExplainTest(unittest.TestCase):
    NOW = 1795988000                                          # Sunday 29 November 2026, 12:13 PM in Portland

    def meanings(self, text, tz="America/Los_Angeles"):
        from cloudwall.gather import explain
        got = explain.explain(text, tz, self.NOW)
        return got and {g["text"]: (g["meaning"], g["part"]) for g in got["groups"]}

    def test_a_report(self):
        m = self.meanings("METAR KPDX 291953Z 30006KT 1 1/2SM -RA BR VCSH BKN014 OVC025CB 07/M01 A3002 RMK AO2 PK WND 32025/1915 "
                          "SLP166 T00671006 57014 RAB05E30 $")
        self.assertEqual(m["KPDX"][0], "Portland International Airport")
        self.assertEqual(m["291953Z"][0], "Made Sun 11:53 AM (19:53 UTC on the 29th)")
        self.assertEqual(m["30006KT"][0], "Wind from 300° (WNW) at 6 kt")
        self.assertEqual(m["1 1/2SM"][0], "Visibility 1½ miles")
        self.assertEqual((m["-RA"][0], m["VCSH"][0]), ("Light rain", "Showers nearby"))
        self.assertEqual(m["OVC025CB"][0], "Overcast at 2,500 ft, thunderstorm cloud: a ceiling")
        self.assertEqual(m["07/M01"][0], "Temperature 7 °C (45 °F), dew point -1 °C (30 °F)")
        self.assertEqual(m["A3002"][0], "Altimeter 30.02 inHg")
        self.assertEqual(m["PK WND 32025/1915"], ("Strongest gust in the last hour: 25 kt from 320°, at :15", "remarks"))
        self.assertEqual(m["57014"][0], "Pressure over the last 3 hours: falling steadily, by 1.4 hPa")
        self.assertEqual(m["T00671006"][0], "Temperature 6.7 °C, dew point -0.6 °C, to the tenth")
        self.assertEqual(m["RAB05E30"][0], "Rain began at :05 and ended at :30")

    def test_a_forecast(self):
        m = self.meanings("TAF AMD KPDX 291920Z 2918/3024 30006KT P6SM BKN060 FM300400 15010G18KT 5SM -RA BKN025 "
                          "TEMPO 3006/3010 3SM RA PROB30 TEMPO 3012/3014 2SM BR BECMG 3020/3022 18008KT WS020/24040KT")
        self.assertEqual(m["2918/3024"][0], "For Sun 10 AM to Mon 4 PM")            # "24": the end of the 30th
        self.assertEqual(m[""], ("To begin with", "change"))
        self.assertEqual(m["FM300400"], ("From Sun 8 PM", "change"))
        self.assertEqual(m["TEMPO 3006/3010"], ("At times, Sun 10 PM to Mon 2 AM", "change"))
        self.assertEqual(m["PROB30 TEMPO 3012/3014"][0], "A 30% chance at times, Mon 4 AM to Mon 6 AM")
        self.assertEqual(m["BECMG 3020/3022"][0], "Becoming, between Mon noon and Mon 2 PM")
        self.assertEqual(m["WS020/24040KT"][0], "Wind shear: at 2,000 ft, the wind is from 240° at 40 kt")

    def test_another_airport_in_its_own_time_and_nonsense(self):
        m = self.meanings("EGLL 292020Z 24015KT 9999 FEW030 09/04 Q1012 NOSIG")
        self.assertEqual(m["292020Z"][0], "Made Sun 8:20 PM (20:20 UTC on the 29th)")     # London's clock, not Portland's
        self.assertEqual((m["9999"][0], m["Q1012"][0]), ("Visibility 10 km or more", "Pressure 1012 hPa"))
        self.assertIsNone(self.meanings("hello world, how are you"))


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


class OutlookTest(unittest.TestCase):
    def test_the_models_temperatures(self):
        from cloudwall.gather import outlook
        h = {"time": ["2026-11-29T18:00", "2026-11-29T19:00", "2026-11-29T20:00", "2026-12-01T12:00"], "temperature_2m": [6.0, None, 7.25, 3.0]}
        got = outlook.parse({"hourly": h}, now=1795975200 + 1800)          # 18:30 UTC
        self.assertEqual([(t["time"] - 1795975200, t["temp_c"]) for t in got["temps"]], [(0, 6.0), (7200, 7.2)])   # none past 30 h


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
        self.assertEqual((d["areas"][0]["floor"]["text"], d["areas"][0]["ceiling"]["text"]), ("the surface", "400 ft above ground"))
        self.assertEqual(d["end"] - d["start"], 7 * 3600 + 59 * 60)

    HOME = {"lat": 45.59, "lon": -122.47}
    SQUARE = {"type": "Polygon", "coordinates": [[[-122.52, 45.54], [-122.42, 45.54], [-122.42, 45.64], [-122.52, 45.64], [-122.52, 45.54]]]}

    def near(self, xml, now, home=None, fail=False):
        from cloudwall.gather import tfr

        def text(url, timeout):
            if fail:
                raise OSError("the FAA's site didn't answer")
            return xml
        t = tfr.TFRs(fetch_json=lambda url, timeout: {"features": [
            {"properties": {"NOTAM_KEY": "6/1111-1-FDC-F", "TITLE": "Portland, OR", "LAST_MODIFICATION_DATETIME": "1"}, "geometry": self.SQUARE}]},
            fetch_text=text)
        return tfr.current(t.near(t.fetch(), home or self.HOME, 30, now=now), now, "UTC")

    def test_times_not_known_are_not_called_active(self):
        now = 1795000000                                                     # 2026-11-18
        undated = self.XML.replace("<dateEffective>2026-11-21T21:00:00</dateEffective><dateExpire>2026-11-22T04:59:00</dateExpire>", "")
        for why, xml, fail in (("the notice didn't come", self.XML, True), ("no times in it", undated, False)):
            got = self.near(xml, now, fail=fail)
            self.assertEqual([(t["active"], t["when"]) for t in got], [(None, "Times not known")], why)
        # in force already: the FAA leaves the start out of the fields but not the text (UTC, YYMMDDHHMM)
        begun = undated.replace("FULL TEXT", "FULL TEXT 2611050100-2701010559")
        self.assertEqual([(t["active"], t["when"]) for t in self.near(begun, now)], [(True, "Active until Jan 1, 2027")])
        perm = undated.replace("FULL TEXT", "FULL TEXT 2409032030-PERM")
        self.assertEqual([(t["active"], t["when"]) for t in self.near(perm, now)], [(True, "Active until further notice")])
        later = self.near(self.XML, now)[0]
        self.assertEqual((later["active"], later["when"]), (False, "Sat 9 PM to Sun 4:59 AM"))

    def test_the_state_is_worked_out_when_the_board_is_read(self):
        from cloudwall.app.place import Place
        from cloudwall.core import config
        from cloudwall.gather import demo, tfr
        from cloudwall.memory.store import Store
        from cloudwall.reference import placing
        found = self.near(self.XML, 1795000000)
        start, end = found[0]["start"], found[0]["end"]
        self.assertEqual([t["active"] for t in tfr.current(found, start + 60, "UTC")], [True])
        self.assertEqual(tfr.current(found, end + 60, "UTC"), [])                       # ended between fetches: gone
        place = Place(placing.places(config.load())[0], Store(":memory:"), demo.Demo(), demo=True)
        now = time.time()
        place.tfrs = [dict(found[0], start=now - 60, end=now + 3600), dict(found[0], id="6/2222", start=now - 7200, end=now - 60)]
        for read in (place.state()["tfrs"], place.weather_report()["tfrs"]):
            self.assertEqual([(t["id"], t["active"]) for t in read], [("6/1111", True)])
        self.assertFalse(place.tfrs[0]["active"])                                     # as fetched, not changed in place

    @staticmethod
    def area(name, lower, upper, start, lat, lon, scheduled=False, r=0.05):
        ring = "".join(f"<Avx><geoLat>{abs(y):.4f}{'N' if y >= 0 else 'S'}</geoLat><geoLong>{abs(x):08.4f}{'E' if x >= 0 else 'W'}</geoLong></Avx>"
                       for y, x in ((lat - r, lon - r), (lat - r, lon + r), (lat + r, lon + r), (lat + r, lon - r)))
        alt = lambda which, a: (f"<codeDistVer{which}>{a[0]}</codeDistVer{which}><valDistVer{which}>{a[1]}</valDistVer{which}>"
                                f"<uomDistVer{which}>{a[2]}</uomDistVer{which}>")
        return (f"<TFRAreaGroup><aseTFRArea><txtName>{name}</txtName>{alt('Upper', upper)}{alt('Lower', lower)}"
                f"<isScheduledTfrArea>{'TRUE' if scheduled else 'FALSE'}</isScheduledTfrArea><ScheduleGroup><dateEffective>{start}</dateEffective>"
                f"<dateExpire>2026-12-17T00:45:00</dateExpire></ScheduleGroup></aseTFRArea><abdMergedArea>{ring}</abdMergedArea></TFRAreaGroup>")

    def test_each_area_has_its_own_limits_and_times(self):
        areas = (self.area("Area A", ("HEI", 0, "FT"), ("ALT", 3000, "FT"), "2026-12-16T03:00:00", 45.59, -122.47)
                 + self.area("Area B", ("HEI", 1000, "FT"), ("ALT", 430, "FL"), "2026-12-16T00:45:00", 45.59, -122.0, r=0.2))
        xml = self.XML.replace('<TFRAreaGroup>', '').replace('</TFRAreaGroup>', '')
        xml = xml[:xml.index("<aseTFRArea>")] + areas + xml[xml.index("</aseTFRArea>") + len("</aseTFRArea>"):]
        now = 1795000000
        here = self.near(xml, now)[0]
        self.assertEqual((here["floor"]["text"], here["ceiling"]["text"], here["start"]), ("the surface", "3,000 ft", 1797390000))
        there = self.near(xml, now, home={"lat": 45.59, "lon": -122.0})[0]
        self.assertEqual((there["floor"]["text"], there["ceiling"]["text"], there["start"]), ("1,000 ft above ground", "FL430", 1797381900))

    def test_active_area_survives_a_nearer_areas_start_and_expiry_between_polls(self):
        from cloudwall.gather import tfr
        a = self.area("A", ("HEI", 0, "FT"), ("ALT", 3000, "FT"), "2026-12-16T03:00:00", 45.59, -122.47)
        b = self.area("B", ("HEI", 0, "FT"), ("ALT", 5000, "FT"), "2026-12-16T00:45:00", 45.59, -122.0)
        xml = self.XML[:self.XML.index("<TFRAreaGroup>")] + a.replace("17T00:45", "16T03:05") + b + self.XML[self.XML.index("</TfrNot>"):]
        feed = tfr.TFRs(fetch_text=lambda url, timeout: xml)
        features = [{"properties": {"NOTAM_KEY": "6/1111-1-FDC-F"}, "geometry": self.SQUARE}]
        found = feed.candidates(features, self.HOME, 30)
        for offset, ceiling in [(-60, 5000), (0, 3000), (300, 5000)]:
            [notice] = tfr.current(found, 1797390000 + offset, "UTC")
            self.assertTrue(notice["active"])
            self.assertEqual(notice["ceiling"]["ft"], ceiling)
            self.assertEqual(notice["dist_nm"] == 0, ceiling == 3000)
            self.assertEqual(len(notice["shapes"]), 2 if offset == 0 else 1)
            self.assertEqual(notice["shapes"][0][0][1], -122.52 if ceiling == 3000 else -122.05)
        self.assertEqual(tfr.current(found, 1797390000 + 86400, "UTC"), [])

    def test_a_notice_on_the_map_stays_when_its_own_areas_are_just_out_of_range(self):
        far = self.area("A", ("HEI", 0, "FT"), ("ALT", 3000, "FT"), "2026-12-16T03:00:00", 45.59, -121.0)
        xml = self.XML[:self.XML.index("<TFRAreaGroup>")] + far + self.XML[self.XML.index("</TfrNot>"):]
        [notice] = self.near(xml, 1795000000)
        self.assertEqual((notice["ceiling"]["ft"], notice["start"], notice["dist_nm"]), (3000, 1797390000, 0))
        self.assertEqual(notice["shapes"][0][0][1], -122.52)                      # the map's outline, which is in range

    def test_an_area_in_force_at_set_hours_is_not_called_active(self):
        xml = self.XML.replace('<TFRAreaGroup>', '').replace('</TFRAreaGroup>', '')
        area = self.area("Area A", ("HEI", 0, "FT"), ("HEI", 7000, "FT"), "2026-12-12T13:00:00", 45.59, -122.47, scheduled=True)
        xml = xml[:xml.index("<aseTFRArea>")] + area + xml[xml.index("</aseTFRArea>") + len("</aseTFRArea>"):]
        during, before = 1797300000, 1795000000                              # 2026-12-15 and 2026-11-18
        self.assertEqual([(t["active"], t["when"]) for t in self.near(xml, during)], [(None, "At set hours until Thu 12:45 AM")])
        self.assertEqual([(t["active"], t["when"]) for t in self.near(xml, before)], [(False, "At set hours, Dec 12 to Dec 17")])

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
        self.assertEqual([x["id"] for x in t.near(shapes["features"], {"lat": 38.9, "lon": -77.0}, 30, now=1e9)], ["6/2222"])
        self.assertEqual(len(lists), 2)

    def test_the_records_the_faa_issues_now(self):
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
            {"properties": {"NOTAM_KEY": "6/3333-1-FDC-F"}, "geometry": None}]}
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
