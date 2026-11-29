"""The weather in words, worked out here so the page only draws: each report and forecast period,
each runway's share of the wind, the headline and the notes along the day."""
import datetime
import math
import time
import zoneinfo

from ..core import geo

COVER = {"FEW": "few clouds", "SCT": "scattered", "BKN": "broken", "OVC": "overcast", "OVX": "obscured", "VV": "obscured"}
NO_CLOUD = ("SKC", "CLR", "NSC", "NCD", "CAVOK")
CATEGORY = {"VFR": "visual flight rules", "MVFR": "marginal visual flight rules", "IFR": "instrument flight rules",
            "LIFR": "low instrument flight rules"}
RANK = {"VFR": 0, "MVFR": 1, "IFR": 2, "LIFR": 3}
LONG = ["north", "north-northeast", "northeast", "east-northeast", "east", "east-southeast", "southeast", "south-southeast",
        "south", "south-southwest", "southwest", "west-southwest", "west", "west-northwest", "northwest", "north-northwest"]
FRACTION = {0.25: "¼", 0.5: "½", 0.75: "¾"}
NOTE_GAP_S = 2.5 * 3600       # notes along the day closer than this crowd each other: the weightier one stays


def cap(text):
    return text[:1].upper() + text[1:] if text else text


def num(v):
    return f"{round(v):,}"


def long_point(deg):
    return LONG[int((deg % 360) / 22.5 + 0.5) % 16]


def miles(v):
    """1.5 -> '1½', 0.25 -> '¼', 7 -> '7'."""
    whole, part = int(v), round(v - int(v), 2)
    if part in FRACTION:
        return f"{whole or ''}{FRACTION[part]}"
    return f"{round(v, 1):g}"


def wind(w):
    """'from 300° (WNW) at 6 kt, gusting 18'; 'calm'; None when the wind isn't given."""
    if not w or w.get("speed") is None:
        return None
    if not w["speed"]:
        return "calm"
    frm = "variable" if w.get("variable") or w.get("dir") is None else f"from {w['dir']:03d}° ({geo.compass(w['dir'])})"
    return f"{frm} at {w['speed']} kt" + (f", gusting {w['gust']}" if w.get("gust") else "")


def wind_short(w):
    """'300° 6 kt', '150° 10 gusting 18 kt', 'Calm'."""
    if not w or w.get("speed") is None:
        return None
    if not w["speed"]:
        return "Calm"
    frm = "Variable" if w.get("variable") or w.get("dir") is None else f"{w['dir']:03d}°"
    gust = f" gusting {w['gust']}" if w.get("gust") else ""
    return f"{frm} {w['speed']}{gust} kt"


def sky(rep):
    """'broken at 6,000 ft'; 'clear'; 'sky obscured at 200 ft' (vertical visibility, no layer)."""
    layers = [c for c in rep.get("clouds") or [] if c.get("base") is not None]
    ceil = rep.get("ceiling")
    deck = next((c for c in layers if c["base"] == ceil), None)
    if deck:
        return f"{COVER.get(deck['cover'], deck['cover'])} at {num(deck['base'])} ft"
    if ceil is not None:
        return f"sky obscured at {num(ceil)} ft"
    if layers:
        return f"{COVER.get(layers[0]['cover'], layers[0]['cover'])} at {num(layers[0]['base'])} ft"
    return "clear"


def visibility(v, plus=False):
    if v is None:
        return None
    if plus or v >= 10:
        return f"{10 if v >= 10 else round(v)}+ miles"
    return f"{miles(v)} mile{'' if v <= 1 else 's'}"


def report(rep):
    """A report's words: its summary and each part, as the tab shows them."""
    w, s, v = wind(rep.get("wind")), sky(rep), visibility(rep.get("visibility"), rep.get("visibility_plus"))
    parts = [rep.get("weather"), s if s != "clear" else "clear skies", v and f"{v} visibility", w if w != "calm" else "calm wind"]
    return {"summary": cap(", ".join(p for p in parts if p)), "wind": cap(w or "wind not given") if w != "calm" else "Calm wind",
            "sky": cap(s if s != "clear" else "clear skies"), "visibility": v and cap(f"{v} visibility")}


def passing(p):
    return p.get("change") in ("TEMPO", "PROB") or bool(p.get("probability"))


def period(p):
    """A forecast period in one line: '150° 10 gusting 18 kt · 5 miles in light rain · broken 2,500, overcast 4,500'.
    A passing group says only what differs, so cloud it doesn't name isn't a clear sky."""
    layers = [f"{COVER.get(c['cover'], c['cover'])} {num(c['base'])}" for c in p.get("clouds") or [] if c.get("base") is not None]
    if layers:
        cloud = ", ".join(layers)
    elif any(c.get("cover") in NO_CLOUD for c in p.get("clouds") or []):
        cloud = "no significant cloud"
    else:
        cloud = None if passing(p) else "clear"
    v = visibility(p.get("visibility"), p.get("visibility_plus"))
    seen = f"{v} in {p['weather']}" if v and p.get("weather") else v or p.get("weather") or None
    bits = [wind_short(p.get("wind")), seen, cloud, "wind shear" if p.get("wind_shear") else None]
    return " · ".join(b for b in bits if b)


# ---------- runways ----------
def directions(runways):
    """Each way an aircraft can land, parallels together: [{names, heading}], heading true."""
    out = {}
    for r in runways or []:
        (lat1, lon1), (lat2, lon2) = r["ends"]
        first, second = r["name"].split("/")
        h = geo.bearing_deg(lat1, lon1, lat2, lon2)
        for name, hdg in ((first, h), (second, (h + 180) % 360)):
            e = out.setdefault(round(hdg / 10) % 36, {"names": [], "heading": hdg})
            e["names"].append(name)
    return list(out.values())


def joined(names):
    """['28L', '28R'] -> '28L/R'."""
    names = sorted(names)
    if len(names) > 1 and all(n[:-1] == names[0][:-1] for n in names):
        return names[0][:-1] + names[0][-1] + "".join("/" + n[-1] for n in names[1:])
    return " and ".join(names)


def runway_winds(w, runways):
    """Each landing direction's headwind (negative: tailwind) and crosswind, the most headwind first."""
    ways = directions(runways)
    if not ways or not w or not w.get("speed") or w.get("variable") or w.get("dir") is None:
        return [{"runway": joined(d["names"]), "names": sorted(d["names"]), "heading": round(d["heading"]),
                 "head": 0, "cross": 0, "side": None, "gust_head": None, "gust_cross": None} for d in ways]
    out = []
    for d in ways:
        diff = (w["dir"] - d["heading"] + 540) % 360 - 180
        c, s = math.cos(math.radians(diff)), math.sin(math.radians(diff))
        g = w.get("gust")
        out.append({"runway": joined(d["names"]), "names": sorted(d["names"]), "heading": round(d["heading"]),
                    "head": round(w["speed"] * c, 1), "cross": round(abs(w["speed"] * s), 1),
                    "side": None if abs(w["speed"] * s) < 0.5 else ("right" if diff > 0 else "left"),
                    "gust_head": round(g * c, 1) if g else None, "gust_cross": round(abs(g * s), 1) if g else None})
    return sorted(out, key=lambda e: -e["head"])


# ---------- the headline and the notes along the day ----------
def clock(t, tz):
    """'4:18 AM', 'noon', 'midnight', in the airport's time zone."""
    try:
        zone = zoneinfo.ZoneInfo(tz) if tz else None
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        zone = None
    d = time.localtime(t) if zone is None else datetime.datetime.fromtimestamp(t, zone).timetuple()
    if d.tm_min == 0 and d.tm_hour in (0, 12):
        return "midnight" if d.tm_hour == 0 else "noon"
    return f"{(d.tm_hour % 12) or 12}{f':{d.tm_min:02d}' if d.tm_min else ''} {'AM' if d.tm_hour < 12 else 'PM'}"


def _in_use(flow):
    return [n.strip() for n in (flow or {}).get("runways", "").split("/") if n.strip()]


def headline(full, runways=None, flow=None, tz=None, name="The airport", now=None):
    """Two or three sentences: what it's like, then what the forecast changes and what that means."""
    now = now or time.time()
    rep, taf = full["now"], full.get("taf") or {}
    cat, wx, s = rep.get("category"), rep.get("weather"), sky(rep)
    sky_now = "clear" if s == "clear" else s
    out = [f"{cat} in {wx}, {sky_now}." if cat and wx else f"{cat}, {sky_now}." if cat else f"{cap(wx)}, {sky_now}." if wx else f"{cap(sky_now)}."]
    base = [p for p in taf.get("periods") or [] if not passing(p) and (p.get("to") or 0) > now]
    ahead = [p for p in base if (p.get("from") or 0) > now]
    change = None
    for p in ahead:
        lower = p.get("ceiling") is not None and (rep.get("ceiling") is None or p["ceiling"] < 0.7 * rep["ceiling"])
        if (p.get("category") and p["category"] != cat) or (p.get("weather") and p["weather"] != wx) or lower:
            change = p
            break
    if change:
        bits = [b for b in (change.get("weather"), sky(change) if change.get("ceiling") is not None else None) if b]
        lead = f"{change['category']} from {clock(change['from'], tz)}" if change.get("category") and change["category"] != cat \
            else f"From {clock(change['from'], tz)}"
        out.append(f"{lead}{': ' + ', '.join(bits) if bits else ''}.")
        worse = [p for p in taf.get("periods") or [] if passing(p) and RANK.get(p.get("category"), -1) > RANK.get(change.get("category"), 0)
                 and (p.get("to") or 0) > now]
        if worse:
            out[-1] = out[-1][:-1] + f", at times {worse[0]['category']}."
    using = _in_use(flow)
    ways = directions(runways)
    if using and ways:
        for p in base:                         # (the period in force too: its wind may already turn them)
            w = p.get("wind") or {}
            if not w.get("speed") or w.get("speed") < 5 or w.get("dir") is None:
                continue
            winds = runway_winds(w, runways)
            mine = next((e for e in winds if set(e["names"]) & set(using)), None)
            best = winds[0]
            if mine and mine["head"] < -4 and best is not mine and best["head"] > 0:
                when = "" if p["from"] <= now else f" from {clock(p['from'], tz)}"
                out.append(f"With the forecast wind from the {long_point(w['dir'])}{when}, {name} will probably "
                           f"turn round to land on {' and '.join(best['names'])}.")
                break
    gust = next((p for p in taf.get("periods") or [] if (p.get("to") or 0) > now and ((p.get("wind") or {}).get("gust") or 0) >= 20), None)
    if gust and len(out) < 4:
        out.append(f"Gusts to {gust['wind']['gust']} kt {'now' if gust['from'] <= now else 'from ' + clock(gust['from'], tz)}.")
    return " ".join(out)


def _cause(rep):
    """What sets a low category: the ceiling or the visibility."""
    ceil, vis = rep.get("ceiling"), rep.get("visibility")
    by_ceiling = ceil is not None and (vis is None or (ceil < 500) or (ceil < 1000 and vis >= 1) or (ceil <= 3000 and vis >= 3))
    if by_ceiling:
        return f"cloud at {num(ceil)} ft"
    return f"{visibility(vis)} visibility" if vis is not None else ""


def notes(full, now=None):
    """What changed through the day and what the forecast changes next: [{time, text, forecast}]."""
    now = now or time.time()
    found = []                                    # (time, weight, text, forecast)

    def compare(prev, cur, t, forecast):
        pc, cc = prev.get("category"), cur.get("category")
        if cc and pc and cc != pc:
            better = RANK[cc] < RANK[pc]
            if better:
                text = f"{cc} again" if cc == "VFR" else f"{cc}, cloud lifts to {num(cur['ceiling'])} ft" if cur.get("ceiling") else cc
            else:
                cause = _cause(cur)
                text = f"{cc}{', ' + cause if cause else ''}"
            found.append((t, (3 if cc == "VFR" else 2.5) if better else 4 + RANK[cc], text, forecast))     # the worst of the day weighs most
        elif (cur.get("ceiling") or 1e9) < 5000 and (cur.get("ceiling") or 1e9) < 0.6 * (prev.get("ceiling") or 1e9):
            found.append((t, 2, f"Cloud lowers to {num(cur['ceiling'])} ft", forecast))
        pw, cw = prev.get("weather") or "", cur.get("weather") or ""
        if cw and not pw:
            found.append((t, 2, f"{cap(cw)} begins", forecast))
        elif pw and not cw:
            found.append((t, 1, f"{cap(pw.split(',')[0])} ends", forecast))
        a, b = prev.get("wind") or {}, cur.get("wind") or {}
        if (b.get("speed") or 0) >= 6 and a.get("dir") is not None and b.get("dir") is not None and (a.get("speed") or 0) >= 3:
            turn = abs((b["dir"] - a["dir"] + 180) % 360 - 180)
            if turn >= 60:
                found.append((t, 2, f"Wind turns {long_point(b['dir'])}, {b['speed']} kt", forecast))
        if (b.get("gust") or 0) >= 18 and not a.get("gust"):
            found.append((t, 1, f"Gusts {b['gust']} kt", forecast))

    hist = [r for r in full.get("history") or [] if r["time"] >= now - 86400 - 3600]
    for prev, cur in zip(hist, hist[1:]):
        if cur["time"] >= now - 86400:
            compare(prev, cur, cur["time"], False)
    taf = full.get("taf") or {}
    base = [p for p in taf.get("periods") or [] if not passing(p) and (p.get("to") or 0) > now]
    last = hist[-1] if hist else None
    for p in base:
        if (p.get("from") or 0) <= now:
            last = p if last is None else last
            continue
        if last is not None:
            compare(last, p, p["from"], True)
        last = p
    found.sort(key=lambda n: (n[0], -n[1]))
    kept = []
    for n in sorted(found, key=lambda n: -n[1]):            # the weightier first, then whatever has room
        if all(abs(n[0] - k[0]) >= NOTE_GAP_S for k in kept):
            kept.append(n)
    return [{"time": t, "text": text, "forecast": fc} for t, _, text, fc in sorted(kept)]
