"""A METAR or TAF explained group by group, for the Weather tab's Reports view and anyone who pastes
one in: each group as written and what it means, in plain words."""
import calendar
import datetime
import re
import time
import zoneinfo

from ..core import geo
from ..reference import airports
from .weather_words import clock, num

WX = {"DZ": "drizzle", "RA": "rain", "SN": "snow", "SG": "snow grains", "IC": "ice crystals", "PL": "ice pellets", "GR": "hail",
      "GS": "small hail", "UP": "unknown precipitation", "BR": "mist", "FG": "fog", "FU": "smoke", "VA": "volcanic ash", "DU": "dust",
      "SA": "sand", "HZ": "haze", "PY": "spray", "PO": "dust whirls", "SQ": "squalls", "FC": "funnel cloud", "SS": "sandstorm",
      "DS": "duststorm"}
DESC = {"MI": "shallow", "PR": "partial", "BC": "patches of", "DR": "low drifting", "BL": "blowing", "SH": "showers of",
        "TS": "thunderstorm with", "FZ": "freezing"}
COVER = {"FEW": "Few clouds", "SCT": "Scattered cloud", "BKN": "Broken cloud", "OVC": "Overcast"}
TEND = ["rising, then falling", "rising, then steady", "rising steadily", "falling or steady, then rising", "steady",
        "falling, then rising", "falling, then steady", "falling steadily", "steady or rising, then falling"]
WX_RE = re.compile(r"^(-|\+|VC)?(MI|PR|BC|DR|BL|SH|TS|FZ)?((?:DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|PO|SQ|FC|SS|DS)*)$")
CHANGE = re.compile(r"^(FM\d{6}|TEMPO|BECMG|PROB\d{2}|NOSIG)$")


def _stamp(dd, hh, mm, now):
    """Seconds for day-of-month dd at hh:mm UTC: the month that puts it nearest now."""
    t = time.gmtime(now)
    best, extra = None, 0
    if hh == 24:                         # "3024": the end of the 30th
        hh, extra = 0, 86400
    for dm in (-1, 0, 1):
        y, m = t.tm_year, t.tm_mon + dm
        if m < 1:
            y, m = y - 1, 12
        elif m > 12:
            y, m = y + 1, 1
        if dd > calendar.monthrange(y, m)[1]:
            continue
        s = calendar.timegm((y, m, dd, hh, mm, 0)) + extra
        if best is None or abs(s - now) < abs(best - now):
            best = s
    return best


def _when(s, tz):
    """'Sun 11:53 AM', in the airport's time zone (the server's when it has none)."""
    try:
        zone = zoneinfo.ZoneInfo(tz) if tz else None
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        zone = None
    d = datetime.datetime.fromtimestamp(s, zone) if zone else datetime.datetime.fromtimestamp(s)
    return f"{d.strftime('%a')} {clock(s, tz).replace('midnight', '12 AM')}"              # ("Mon midnight" could be either end of Monday)


def _ord(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _span(tok, tz, now):
    m = re.fullmatch(r"(\d{2})(\d{2})/(\d{2})(\d{2})", tok)
    return m and f"{_when(_stamp(int(m[1]), int(m[2]), 0, now), tz)} to {_when(_stamp(int(m[3]), int(m[4]), 0, now), tz)}"


def _temp(code):
    return -int(code[1:]) if code.startswith("M") else int(code)


def _f(c):
    return round(c * 9 / 5 + 32)


def _miles(v):
    whole, part = int(v), v - int(v)
    frac = {0.25: "¼", 0.5: "½", 0.75: "¾"}.get(round(part, 2))
    return f"{whole or ''}{frac}" if frac else f"{v:g}"


def body(tok, tz, now):
    """What one group of a report or forecast's body means, or None when it isn't one this knows."""
    if tok in ("METAR", "SPECI"):
        return "A routine report, sent every hour" if tok == "METAR" else "A special report, sent because something changed"
    if tok == "AUTO":
        return "Made by the station alone, with no observer"
    if tok == "COR":
        return "A correction of one sent earlier"
    if tok == "NIL":
        return "Nothing reported"
    if tok == "CAVOK":
        return "Ceiling and visibility OK: 10 km or more, no cloud below 5,000 ft, no weather to speak of"
    if (m := re.fullmatch(r"(\d{2})(\d{2})(\d{2})Z", tok)):
        s = _stamp(int(m[1]), int(m[2]), int(m[3]), now)
        return s and f"Made {_when(s, tz)} ({m[2]}:{m[3]} UTC on the {_ord(int(m[1]))})"
    if (m := re.fullmatch(r"(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)", tok)):
        unit = "kt" if m[4] == "KT" else "m/s"
        if m[1] == "000" and int(m[2]) == 0:
            return "Calm"
        frm = "variable" if m[1] == "VRB" else f"from {int(m[1])}° ({geo.compass(int(m[1]))})"
        return f"Wind {frm} at {int(m[2])} {unit}" + (f", gusting {int(m[3])}" if m[3] else "")
    if (m := re.fullmatch(r"(\d{3})V(\d{3})", tok)):
        return f"The wind's direction varying between {int(m[1])}° and {int(m[2])}°"
    if (m := re.fullmatch(r"(P|M)?(?:(\d+) )?(\d+(?:/\d+)?)SM", tok)):
        whole = int(m[2] or 0)
        n, d = (m[3].split("/") + ["1"])[:2]
        v = whole + int(n) / int(d)
        if m[1] == "P":
            return f"Visibility more than {_miles(v)} miles"
        if m[1] == "M":
            return f"Visibility less than {_miles(v)} mile"
        return f"Visibility {_miles(v)} mile{'' if v <= 1 else 's'}"
    if (m := re.fullmatch(r"(\d{4})(NDV)?", tok)):
        v = int(m[1])
        return "Visibility 10 km or more" if v == 9999 else f"Visibility {num(v)} metres"
    if (m := re.fullmatch(r"R(\d{2}[LCR]?)/([PM]?)(\d{4})(?:V([PM]?)(\d{4}))?(FT)?(?:/?([UDN]))?", tok)):
        unit = "ft" if m[6] else "m"
        seen = f"{num(int(m[3]))} {unit}" if not m[4] and not m[5] else f"{num(int(m[3]))} to {num(int(m[5]))} {unit}"
        trend = {"U": ", getting better", "D": ", getting worse", "N": ", no change"}.get(m[7], "")
        return f"Runway {m[1]}: {'more than ' if m[2] == 'P' else 'less than ' if m[2] == 'M' else ''}{seen} can be seen along it{trend}"
    if (m := re.fullmatch(r"(FEW|SCT|BKN|OVC)(\d{3})(CB|TCU)?", tok)):
        ceil = ": a ceiling" if m[1] in ("BKN", "OVC") else ""
        kind = {"CB": ", thunderstorm cloud", "TCU": ", towering cumulus"}.get(m[3], "")
        return f"{COVER[m[1]]} at {num(int(m[2]) * 100)} ft{kind}{ceil}"
    if (m := re.fullmatch(r"VV(\d{3})", tok)):
        return f"Sky hidden; seen up to {num(int(m[1]) * 100)} ft: a ceiling"
    if tok in ("CLR", "SKC"):
        return "No cloud" + (" below 12,000 ft (the most the station can see)" if tok == "CLR" else "")
    if tok in ("NSC", "NCD"):
        return "No cloud to speak of"
    if tok == "NSW":
        return "The weather ends"
    if (m := re.fullmatch(r"(M?\d{2})/(M?\d{2})?", tok)):
        t, d = _temp(m[1]), _temp(m[2]) if m[2] else None
        return f"Temperature {t} °C ({_f(t)} °F)" + (f", dew point {d} °C ({_f(d)} °F)" if d is not None else "")
    if (m := re.fullmatch(r"A(\d{4})", tok)):
        return f"Altimeter {int(m[1]) / 100:.2f} inHg"
    if (m := re.fullmatch(r"Q(\d{4})", tok)):
        return f"Pressure {int(m[1])} hPa"
    if (m := re.fullmatch(r"QNH(\d{4})INS", tok)):
        return f"Lowest altimeter {int(m[1]) / 100:.2f} inHg"
    if (m := re.fullmatch(r"WS(\d{3})/(\d{3})(\d{2,3})KT", tok)):
        return f"Wind shear: at {num(int(m[1]) * 100)} ft, the wind is from {int(m[2])}° at {int(m[3])} kt"
    if (m := re.fullmatch(r"T([XN])(M?\d{2})/(\d{2})(\d{2})Z", tok)):
        s = _stamp(int(m[3]), int(m[4]), 0, now)
        return f"{'Highest' if m[1] == 'X' else 'Lowest'} temperature {_temp(m[2])} °C, {_when(s, tz)}"
    if (m := WX_RE.fullmatch(tok)) and (m[2] or m[3]):
        what = " and ".join(WX[c] for c in re.findall("..", m[3]))
        desc = DESC.get(m[2] or "", "")
        if desc and not what:
            desc = desc.replace(" of", "").replace(" with", "")
        words = " ".join(w for w in (desc, what) if w)
        words = {"-": "light ", "+": "heavy "}.get(m[1], "") + words
        return words[:1].upper() + words[1:] + (" nearby" if m[1] == "VC" else "")
    return None


def remark(tok, tz, now):
    """What one group of a report's remarks means, or None."""
    simple = {"AO1": "The station can't tell rain from snow", "AO2": "The station can tell rain from snow",
              "SLPNO": "Sea-level pressure not available", "PRESRR": "The pressure is rising fast", "PRESFR": "The pressure is falling fast",
              "TSNO": "Thunderstorm sensor out", "PWINO": "Weather sensor out", "PNO": "Rain gauge out", "FZRANO": "Freezing rain sensor out",
              "RVRNO": "Runway visibility not available", "$": "The station needs maintenance", "FROPA": "A front passed",
              "NOSPECI": "No special reports from this station"}
    if tok in simple:
        return simple[tok]
    if (m := re.fullmatch(r"SLP(\d{3})", tok)):
        v = int(m[1]) / 10
        return f"Sea-level pressure {1000 + v if v < 50 else 900 + v:.1f} hPa"
    if (m := re.fullmatch(r"T([01])(\d{3})([01])(\d{3})", tok)):
        t, d = (-1 if m[1] == "1" else 1) * int(m[2]) / 10, (-1 if m[3] == "1" else 1) * int(m[4]) / 10
        return f"Temperature {t:.1f} °C, dew point {d:.1f} °C, to the tenth"
    if (m := re.fullmatch(r"([12])([01])(\d{3})", tok)):
        v = (-1 if m[2] == "1" else 1) * int(m[3]) / 10
        return f"{'Highest' if m[1] == '1' else 'Lowest'} temperature in the last 6 hours: {v:.1f} °C"
    if (m := re.fullmatch(r"4([01])(\d{3})([01])(\d{3})", tok)):
        hi, lo = (-1 if m[1] == "1" else 1) * int(m[2]) / 10, (-1 if m[3] == "1" else 1) * int(m[4]) / 10
        return f"In the last 24 hours, highest {hi:.1f} °C, lowest {lo:.1f} °C"
    if (m := re.fullmatch(r"5([0-8])(\d{3})", tok)):
        return f"Pressure over the last 3 hours: {TEND[int(m[1])]}, by {int(m[2]) / 10:.1f} hPa"
    if (m := re.fullmatch(r"P(\d{4})", tok)):
        return f"Rain in the last hour: {int(m[1]) / 100:.2f} in" if int(m[1]) else "A trace of rain in the last hour"
    if (m := re.fullmatch(r"6(\d{4}|////)", tok)):
        return f"Rain in the last 3 or 6 hours: {int(m[1]) / 100:.2f} in" if m[1] != "////" else "Rain in the last 3 or 6 hours: not measured"
    if (m := re.fullmatch(r"7(\d{4})", tok)):
        return f"Rain in the last 24 hours: {int(m[1]) / 100:.2f} in"
    if (m := re.fullmatch(r"((?:[A-Z]{2})+?)((?:[BE]\d{2,4})+)", tok)) and all(c in WX or c in DESC for c in re.findall("..", m[1])):
        what = " ".join(DESC.get(c, WX.get(c, c)) for c in re.findall("..", m[1])).replace(" of", "").replace(" with", "")
        times = [f"{'began' if e[0] == 'B' else 'ended'} at {e[1:][-4:-2] + ':' if len(e) > 3 else ':'}{e[-2:]}" for e in re.findall(r"[BE]\d{2,4}", m[2])]
        return f"{what[:1].upper() + what[1:]} {' and '.join(times)}"
    return None


def explain(text, tz=None, now=None):
    """{kind: "metar" or "taf", station, name, groups: [{text, meaning, part}]}: part is "body",
    "remarks" or "change" (a forecast's change, which the page shows as a heading); meaning is None
    for a group this doesn't know. None when the text is neither."""
    now = now or time.time()
    toks = re.sub(r"[=\s]+", " ", (text or "").upper()).strip().split(" ")
    toks = [t for t in toks if t]
    if not toks:
        return None
    # "1 1/2SM": two tokens, one visibility
    merged = []
    for t in toks:
        if merged and re.fullmatch(r"\d", merged[-1]) and re.fullmatch(r"[PM]?\d/\dSM", t):
            merged[-1] += " " + t
        else:
            merged.append(t)
    toks = merged
    kind = "taf" if toks[0] == "TAF" else "metar"
    station = next((t for t in toks[:3] if re.fullmatch(r"[A-Z][A-Z0-9]{3}", t) and t not in ("TAF", "AUTO", "SPECI", "METAR")), None)
    rec = airports.lookup(station) if station else None
    tz = (rec or {}).get("tz") or tz                 # another airport's times in its own zone
    groups, part, i, valid_seen = [], "body", 0, False

    def add(t, meaning, p=None):
        groups.append({"text": t, "meaning": meaning, "part": p or part})

    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if t == "RMK":
            part = "remarks"
            add(t, "Remarks follow, for the record")
        elif t == station and len(groups) < 3:
            add(t, rec["name"] if rec and rec.get("name") else f"Station {t}")
        elif kind == "taf" and t == "TAF":
            add(t, "An airport forecast, for about 5 miles round the airport")
        elif kind == "taf" and t in ("AMD", "COR"):
            add(t, "Amended: sent again with changes" if t == "AMD" else "A correction")
        elif kind == "taf" and not valid_seen and re.fullmatch(r"\d{4}/\d{4}", t):
            valid_seen = True
            add(t, f"For {_span(t, tz, now)}")
            add("", "To begin with", "change")
        elif part != "remarks" and CHANGE.fullmatch(t):
            if t.startswith("FM"):
                s = _stamp(int(t[2:4]), int(t[4:6]), int(t[6:8]), now)
                add(t, f"From {_when(s, tz)}", "change")
            elif t == "NOSIG":
                add(t, "No change expected in the next two hours", "change")
            else:
                words = {"TEMPO": "At times", "BECMG": "Becoming"}.get(t) or f"A {t[4:]}% chance"
                if t.startswith("PROB") and nxt == "TEMPO":
                    t, words, i = f"{t} TEMPO", f"{words} at times", i + 1
                    nxt = toks[i + 1] if i + 1 < len(toks) else ""
                span = _span(nxt, tz, now)
                if span:
                    t, i = f"{t} {nxt}", i + 1
                    words = f"{words}, {span}" if not words.startswith("Becoming") else f"Becoming, between {span.replace(' to ', ' and ')}"
                add(t, words, "change")
        elif part == "remarks" and t == "PK" and nxt == "WND" and i + 2 < len(toks):
            m = re.fullmatch(r"(\d{3})(\d{2,3})/(\d{2})?(\d{2})", toks[i + 2])
            add(f"PK WND {toks[i + 2]}", m and f"Strongest gust in the last hour: {int(m[2])} kt from {int(m[1])}°, at :{m[4]}")
            i += 2
        elif part == "remarks" and t == "WSHFT" and re.fullmatch(r"\d{2,4}", nxt):
            add(f"WSHFT {nxt}", f"The wind shifted at {nxt[:-2] + ':' + nxt[-2:] + ' UTC' if len(nxt) > 2 else ':' + nxt}")
            i += 1
        else:
            add(t, remark(t, tz, now) if part == "remarks" else body(t, tz, now))
        i += 1
    if sum(1 for g in groups if g["meaning"]) < 2:
        return None
    return {"kind": kind, "station": station, "name": rec["name"] if rec else None, "groups": groups}
