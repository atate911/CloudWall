import math
import time

from ..core import days, geo

COVER = {"FEW": "few clouds", "SCT": "scattered", "BKN": "broken", "OVC": "overcast", "OVX": "obscured", "VV": "obscured"}
NO_CLOUD = ("SKC", "CLR", "NSC", "NCD", "CAVOK")
RANK = {"VFR": 0, "MVFR": 1, "IFR": 2, "LIFR": 3}
LONG = ["north", "north-northeast", "northeast", "east-northeast", "east", "east-southeast", "southeast", "south-southeast",
        "south", "south-southwest", "southwest", "west-southwest", "west", "west-northwest", "northwest", "north-northwest"]
FRACTION = {0.25: "¼", 0.5: "½", 0.75: "¾"}
NOTE_GAP_S = 2.5 * 3600       # notes closer than this crowd each other: the weightier stays
TAILWIND_KT = 4               # more on the runways in use and the airport turns round
TURN_WIND_KT = 5              # a lighter wind leaves the runways as they are


def cap(text):
    return text[:1].upper() + text[1:] if text else text


def num(v):
    return f"{round(v):,}"


def long_point(deg):
    return LONG[int((deg % 360) / 22.5 + 0.5) % 16]


def miles(v):
    whole, part = int(v), round(v - int(v), 2)
    if part in FRACTION:
        return f"{whole or ''}{FRACTION[part]}"
    return f"{round(v, 1):g}"


def wind(w):
    if not w or w.get("speed") is None:
        return None
    if not w["speed"]:
        return "calm"
    gust = f", gusting {w['gust']}" if w.get("gust") else ""
    if w.get("dir") is None and not w.get("variable"):
        return f"wind {w['speed']} kt{gust}, direction not reported"
    frm = "variable" if w.get("variable") else f"from {w['dir']:03d}° ({geo.compass(w['dir'])})"
    return f"{frm} at {w['speed']} kt{gust}"


def wind_short(w):
    if not w or w.get("speed") is None:
        return None
    if not w["speed"]:
        return "Calm"
    gust = f" gusting {w['gust']}" if w.get("gust") else ""
    if w.get("dir") is None and not w.get("variable"):
        return f"{w['speed']}{gust} kt, direction not reported"
    frm = "Variable" if w.get("variable") else f"{w['dir']:03d}°"
    return f"{frm} {w['speed']}{gust} kt"


def steady(w):
    """The direction a wind holds to, or None: calm, variable or not reported."""
    return None if not w or not w.get("speed") or w.get("variable") or w.get("dir") is None else w["dir"]


def wind_brief(w):
    """For the top bar: 'wind 12G22 kt'."""
    if not w or w.get("speed") is None:
        return "wind not reported"
    if not w["speed"]:
        return "calm"
    gust = f"G{w['gust']}" if w.get("gust") else ""
    if w.get("dir") is None and not w.get("variable"):
        return f"wind {w['speed']}{gust} kt, direction not reported"
    return f"{'variable wind' if w.get('variable') else 'wind'} {w['speed']}{gust} kt"


def sky(rep):
    """A ceiling with no layer at it is vertical visibility: 'sky obscured'. No layers and no clear-sky
    code ('CLR' and the like): nothing was said, so not 'clear'."""
    clouds = rep.get("clouds") or []
    layers = [c for c in clouds if c.get("base") is not None]
    ceil = rep.get("ceiling")
    deck = next((c for c in layers if c["base"] == ceil), None)
    if deck:
        return f"{COVER.get(deck['cover'], deck['cover'])} at {num(deck['base'])} ft"
    if ceil is not None:
        return f"sky obscured at {num(ceil)} ft"
    if layers:
        return f"{COVER.get(layers[0]['cover'], layers[0]['cover'])} at {num(layers[0]['base'])} ft"
    covers = {rep.get("cover")} | {c.get("cover") for c in clouds}
    if covers & {"OVX", "VV"}:
        return "sky obscured"
    return "clear" if covers & set(NO_CLOUD) else "sky not reported"


def visibility(v, plus=False):
    if v is None:
        return None
    if plus or v >= 10:
        return f"{10 if v >= 10 else round(v)}+ miles"
    return f"{miles(v)} mile{'' if v <= 1 else 's'}"


def report(rep):
    """ceiling: 'None' only when the sky was reported without one."""
    w, s, v = wind(rep.get("wind")), sky(rep), visibility(rep.get("visibility"), rep.get("visibility_plus"))
    parts = [rep.get("weather"), s if s != "clear" else "clear skies", v and f"{v} visibility", w if w != "calm" else "calm wind"]
    ceil = rep.get("ceiling")
    if ceil is not None:
        ceiling = f"{num(ceil)} ft"
    else:
        ceiling = None if s in ("sky not reported", "sky obscured") else "None"
    return {"summary": cap(", ".join(p for p in parts if p)), "wind": cap(w or "wind not reported") if w != "calm" else "Calm wind",
            "sky": cap(s if s != "clear" else "clear skies"), "visibility": v and cap(f"{v} visibility"), "ceiling": ceiling}


def passing(p):
    return p.get("change") in ("TEMPO", "PROB") or bool(p.get("probability"))


def period(p):
    """A passing group says only what differs, so cloud it doesn't name isn't a clear sky."""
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


def directions(runways):
    """Parallels together; heading true."""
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
    """head < 0: tailwind. Calm: 0; variable or not reported: None, there being nothing steady to split."""
    ways = directions(runways)
    if not ways or steady(w) is None:
        calm = 0 if w and w.get("speed") == 0 else None
        return [{"runway": joined(d["names"]), "names": sorted(d["names"]), "heading": round(d["heading"]),
                 "head": calm, "cross": calm, "side": None, "gust_head": None, "gust_cross": None} for d in ways]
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


def kt(v):
    """Rounded as the page rounds the table beside it (half up)."""
    return math.floor(v + 0.5)


def runway_words(w, winds, flow):
    """The caption over the runways' table: 'Straight down 28L/R.'"""
    if not w or w.get("speed") is None:
        return "Wind not reported."
    if not w["speed"]:
        return "Calm."
    if steady(w) is None:
        gust = f", gusting {w['gust']}" if w.get("gust") else ""
        if not w.get("variable"):
            return f"Wind {w['speed']} kt{gust}, direction not reported: no crosswind to give."
        return f"Variable at {w['speed']} kt{gust}: no steady crosswind to give."
    using = _in_use(flow)
    mine = next((r for r in winds if set(r["names"]) & set(using)), None)
    if not mine:
        return f"Best into the wind: {winds[0]['runway']}." if winds else ""
    head, cross = kt(mine["head"]), kt(mine["cross"])
    if head < 0:
        return f"A {-head} kt tailwind on {mine['runway']}{f', {cross} across' if cross else ''}."
    if cross <= 1:
        return f"Straight down {mine['runway']}."
    gusts = f" (gusts {kt(mine['gust_cross'])})" if mine["gust_cross"] else ""
    return f"{head} kt down {mine['runway']}, {cross} across{gusts}."


def clock(t, tz):
    d = days.local(t, tz)
    if d.tm_min == 0 and d.tm_hour in (0, 12):
        return "midnight" if d.tm_hour == 0 else "noon"
    return f"{(d.tm_hour % 12) or 12}{f':{d.tm_min:02d}' if d.tm_min else ''} {'AM' if d.tm_hour < 12 else 'PM'}"


def _in_use(flow):
    return [n.strip() for n in (flow or {}).get("runways", "").split("/") if n.strip()]


def landing_word(heading):
    """As the tracker says it: 'west'."""
    return ("north", "east", "south", "west")[round(heading / 90) % 4]


def flow_ahead(full, runways, flow, now=None):
    now = now or time.time()
    ways = directions(runways)
    if not ways:
        return []
    using = set(_in_use(flow))
    cur = next((d for d in ways if set(d["names"]) & using), None)
    out = []
    for p in (full.get("taf") or {}).get("periods") or []:
        if passing(p) or (p.get("to") or 0) <= now:
            continue
        w = p.get("wind") or {}
        if (w.get("speed") or 0) >= TURN_WIND_KT and w.get("dir") is not None and not w.get("variable"):
            winds = runway_winds(w, runways)
            mine = cur and next((e for e in winds if set(e["names"]) == set(cur["names"])), None)
            if mine is None or (mine["head"] < -TAILWIND_KT and winds[0]["head"] > 0):
                cur = next(d for d in ways if sorted(d["names"]) == winds[0]["names"])
        if cur is None:
            continue
        seg = {"from": max(p["from"], now), "to": p["to"], "dir": landing_word(cur["heading"]), "runways": " / ".join(sorted(cur["names"]))}
        if out and (out[-1]["dir"], out[-1]["runways"]) == (seg["dir"], seg["runways"]) and out[-1]["to"] >= seg["from"] - 60:
            out[-1]["to"] = seg["to"]
        else:
            out.append(seg)
    return out


def flow_seen(log, now=None, since=None):
    """log: the tracker's record of each change of landing direction."""
    now = now or time.time()
    since = since if since is not None else now - 86400
    out = []
    for i, e in enumerate(log or []):
        end = log[i + 1]["time"] if i + 1 < len(log) else now
        if e.get("dir") and end > since:
            out.append({"from": max(e["time"], since), "to": end, "dir": e["dir"], "runways": e["runways"]})
    return out


def pressure(history):
    reps = [r for r in history or [] if r.get("altimeter_inhg") is not None]
    if len(reps) < 2:
        return None
    last = reps[-1]
    past = min(reps[:-1], key=lambda r: abs(last["time"] - r["time"] - 3 * 3600))
    hours = (last["time"] - past["time"]) / 3600
    if not 1.5 <= hours <= 4.5:
        return None
    d = round(last["altimeter_inhg"] - past["altimeter_inhg"], 2)
    words = "steady" if abs(d) < 0.02 else f"{'rising' if d > 0 else 'falling'}, {abs(d):.2f} in {round(hours)} h"
    return {"change": d, "hours": round(hours), "words": words}


def headline(full, runways=None, flow=None, tz=None, name="The airport", now=None):
    now = now or time.time()
    rep, taf = full["now"], full.get("taf") or {}
    cat, wx, s = rep.get("category"), rep.get("weather"), sky(rep)
    sky_now = "clear skies" if s == "clear" else s
    base = [p for p in taf.get("periods") or [] if not passing(p) and (p.get("to") or 0) > now]
    change = None
    for p in base:
        if (p.get("from") or 0) <= now:
            continue
        lower = p.get("ceiling") is not None and (rep.get("ceiling") is None or p["ceiling"] < 0.7 * rep["ceiling"])
        if (p.get("category") and p["category"] != cat) or (p.get("weather") or "") != (wx or "") or lower:
            change = p
            break
    now_words = cap(wx) if wx else "Dry"
    if change:
        out = [f"{now_words} until {clock(change['from'], tz)}, {sky_now}."]
        later = sky(change)
        bits = [change["category"] if change.get("category") and change["category"] != cat else None,
                change.get("weather") or ("dry" if wx else None), "clear skies" if later == "clear" else later]
        then = f"Then {', '.join(b for b in bits if b)}"
        worse = [p for p in taf.get("periods") or [] if passing(p) and RANK.get(p.get("category"), -1) > RANK.get(change.get("category"), 0)
                 and (p.get("to") or 0) > now]
        if worse:
            then += f", at times {worse[0]['category']}"
    else:
        out = [f"{now_words}, {sky_now}{', and no change in the forecast' if base else ''}."]
        then = None
    using = _in_use(flow)
    turn = None
    if using:
        mine = landing_word(next((d["heading"] for d in directions(runways) if set(d["names"]) & set(using)), 0))
        turn = next((seg for seg in flow_ahead(full, runways, flow, now) if seg["dir"] != mine), None)
    if turn:
        w = next((p.get("wind") for p in base if p["from"] <= turn["from"] < p["to"]), None) or {}
        why = f"the wind from the {long_point(w['dir'])}" if w.get("dir") is not None else "the forecast wind"
        if then and abs(turn["from"] - change["from"]) <= 5400:
            then += f", and {why} will probably turn {name} round to land {turn['dir']}"
        else:
            when = "soon" if turn["from"] <= now else f"from about {clock(turn['from'], tz)}"
            turn = f"With {why}, {name} will probably turn round to land {turn['dir']} {when}."
    if then:
        out.append(then + ".")
    if isinstance(turn, str):
        out.append(turn)
    gust = next((p for p in taf.get("periods") or [] if (p.get("to") or 0) > now and ((p.get("wind") or {}).get("gust") or 0) >= 20), None)
    if gust and len(out) < 4:
        out.append(f"Gusts to {gust['wind']['gust']} kt {'now' if gust['from'] <= now else 'from ' + clock(gust['from'], tz)}.")
    return " ".join(out)


def _cause(rep):
    ceil, vis = rep.get("ceiling"), rep.get("visibility")
    by_ceiling = ceil is not None and (vis is None or (ceil < 500) or (ceil < 1000 and vis >= 1) or (ceil <= 3000 and vis >= 3))
    if by_ceiling:
        return f"cloud at {num(ceil)} ft"
    return f"{visibility(vis)} visibility" if vis is not None else ""


def notes(full, now=None):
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
            found.append((t, (3 if cc == "VFR" else 2.5) if better else 4 + RANK[cc], text, forecast))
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
    for n in sorted(found, key=lambda n: -n[1]):
        if all(abs(n[0] - k[0]) >= NOTE_GAP_S for k in kept):
            kept.append(n)
    return [{"time": t, "text": text, "forecast": fc} for t, _, text, fc in sorted(kept)]
