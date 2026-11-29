"""The feed check: which networks cover a place well, measured rather than taken on trust. Each is
asked a few times, at the same moments as your own receiver, and what it gave is set beside what your
receiver heard: how many aircraft, how many your receiver didn't have, how old its positions were and
how far they sat from your receiver's.

The station runs it (from your home address, where the networks know you as a feeder, beside its own
decoder) and so does the wall (from its own address, beside your receiver through the tunnel); the
wall judges both (judge) and says which order to use."""
import math
import statistics
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor

from ..core.geo import haversine_nm
from ..core.http import get_json_headers
from ..reference import aggregators
from .feeds import allowance, feed_time

ROUNDS, GAP_S = 6, 10       # an airplanes.live feeder may ask once every 10 s
WORKS = 0.6                 # answered at least this share of the times asked
MAIN_GAP_S = 60             # a feed that can't be asked at least this often all day is a standby only


def ask(url, headers=None):
    """(status, headers, document, seconds) of one request; an HTTP error is an answer, not raised."""
    t0 = time.monotonic()
    try:
        doc, got = get_json_headers(url, timeout=8, headers=headers, max_bytes=8 << 20)
        return 200, got, doc, time.monotonic() - t0
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, None, time.monotonic() - t0
    except urllib.error.URLError as e:
        return str(e.reason) or "no answer", {}, None, time.monotonic() - t0
    except Exception as e:
        return str(e) or type(e).__name__, {}, None, time.monotonic() - t0


def _planes(doc, received, lat, lon, radius):
    """{hex: position} of the aircraft within radius, each with when its position was reported."""
    made, out = feed_time(doc, received), {}
    for a in (doc or {}).get("ac") or (doc or {}).get("aircraft") or []:
        try:
            plat, plon, age = float(a["lat"]), float(a["lon"]), float(a.get("seen_pos", 0) or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if a.get("hex") and haversine_nm(lat, lon, plat, plon) <= radius:
            out[str(a["hex"]).lower()] = {"lat": plat, "lon": plon, "t": made - max(0.0, age),
                                          "gs": a.get("gs"), "track": a.get("track")}
    return out


def _apart_m(p, q):
    """How far p's position is from q's, once p is carried along its track to q's moment."""
    lat, lon, dt = p["lat"], p["lon"], q["t"] - p["t"]
    if isinstance(p.get("gs"), (int, float)) and isinstance(p.get("track"), (int, float)) and abs(dt) < 30:
        nm, tr = p["gs"] * dt / 3600, math.radians(p["track"])
        lat, lon = lat + nm * math.cos(tr) / 60, lon + nm * math.sin(tr) / (60 * math.cos(math.radians(lat)))
    return haversine_nm(lat, lon, q["lat"], q["lon"]) * 1852


def _median(xs, digits=1):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), digits) if xs else None


def run(job, local=None, asker=None, sleep=time.sleep, clock=time.time, progress=None, allowed=None):
    """Measure job["feeds"] ([{"id", "url", "headers"?}], url with {lat} {lon} {radius}) around job's
    lat, lon and radius, job["rounds"] times job["gap"] seconds apart, beside `local` (a function
    giving your receiver's aircraft.json document, or None). `allowed`: which addresses may be asked
    (the station's own rule). What a refusing feed is asked stops after its second refusal."""
    asker = asker or ask
    lat, lon, radius = float(job["lat"]), float(job["lon"]), int(job["radius"])
    rounds, gap = int(job.get("rounds") or ROUNDS), float(job.get("gap") or GAP_S)
    feeds = [f for f in job.get("feeds") or [] if isinstance(f, dict) and isinstance(f.get("url"), str)
             and (not allowed or allowed(_url(f, lat, lon, radius)))]
    seen = {f["id"]: {"asked": 0, "answered": 0, "refused": {}, "error": None, "reply": [], "count": [], "adds": [],
                      "age": [], "apart": [], "allowance": None} for f in feeds}
    mine = {"answered": 0, "count": [], "age": [], "error": None}
    around = []
    started = clock()
    with ThreadPoolExecutor(max_workers=len(feeds) + 1) as pool:
        for r in range(rounds):
            if progress:
                progress(r, rounds)
            live = [f for f in feeds if sum(seen[f["id"]]["refused"].values()) < 2]
            jobs = {f["id"]: pool.submit(asker, _url(f, lat, lon, radius), f.get("headers")) for f in live}
            own = pool.submit(local) if local else None
            here = None
            if own is not None:
                try:
                    doc = own.result(timeout=15)
                    here = _planes(doc, clock(), lat, lon, radius)
                    mine["answered"] += 1
                    mine["count"].append(len(here))
                    mine["age"].append(_median([clock() - p["t"] for p in here.values()]))
                except Exception as e:
                    mine["error"] = str(e) or type(e).__name__
            union = set(here or ())
            for fid, fut in jobs.items():
                status, headers, doc, secs = fut.result()
                s = seen[fid]
                s["asked"] += 1
                s["allowance"] = allowance(headers) or s["allowance"]
                if status != 200 or not isinstance(doc, dict):
                    if isinstance(status, int):
                        s["refused"][str(status)] = s["refused"].get(str(status), 0) + (status in (401, 403, 429))
                        s["error"] = f"HTTP {status}"
                    else:
                        s["error"] = status if status != 200 else "no aircraft list in its answer"
                    continue
                planes = _planes(doc, clock(), lat, lon, radius)
                s["answered"] += 1
                s["reply"].append(secs)
                s["count"].append(len(planes))
                s["age"].append(_median([clock() - p["t"] for p in planes.values()]))
                union |= set(planes)
                if here is not None:
                    s["adds"].append(len(set(planes) - set(here)))
                    s["apart"].append(_median([_apart_m(planes[h], here[h]) for h in set(planes) & set(here)], 0))
            around.append(len(union))
            if r < rounds - 1:
                sleep(gap)
    me = {}
    for m in job.get("me") or []:
        if allowed and not allowed(m["url"]):
            continue
        status, _, doc, _ = asker(m["url"], None)
        clients = (doc or {}).get("clients") if isinstance(doc, dict) else None
        me[m["id"]] = {"beast": len(clients.get("beast") or []), "mlat": len(clients.get("mlat") or [])} \
            if isinstance(clients, dict) else {"error": f"HTTP {status}" if isinstance(status, int) else status}
    return {"id": job.get("id"), "started": started, "finished": clock(), "rounds": rounds, "radius": radius,
            "around": _median(around, 0),
            "receiver": None if local is None else {"answered": mine["answered"], "aircraft": _median(mine["count"], 0),
                                                     "age_s": _median(mine["age"]), "error": mine["error"]},
            "feeds": {fid: {"asked": s["asked"], "answered": s["answered"], "refused": {k: v for k, v in s["refused"].items() if v},
                            "error": s["error"], "reply_s": _median(s["reply"], 2), "aircraft": _median(s["count"], 0),
                            "adds": _median(s["adds"], 0), "age_s": _median(s["age"]), "apart_m": _median(s["apart"], 0),
                            "allowance": s["allowance"]} for fid, s in seen.items()},
            "me": me}


def _url(f, lat, lon, radius):
    agg = aggregators.by_url(f["url"])
    return f["url"].format(lat=f"{lat:.4f}", lon=f"{lon:.4f}", radius=min(radius, agg.max_radius) if agg else radius)


# -- the wall's judgement ---------------------------------------------------------------------------

def _works(m):
    return bool(m and m["asked"] and m["answered"] >= max(1, math.ceil(WORKS * m["asked"])))


def _why_not(m, agg, where):
    """Why a feed didn't work from `where` ("your home address", "this server"), in words."""
    if not m or not m["asked"]:
        return None
    codes = m.get("refused") or {}
    if "429" in codes:
        return f"it said too many requests from {where}"
    if "401" in codes or "403" in codes:
        if agg and agg.access == aggregators.FEEDERS:
            return f"it refused {where}, which it doesn't know as a feeder's"
        if agg and agg.access == aggregators.KEY:
            return f"it refused {where}: it needs a key"
        return f"it refused {where}"
    if m.get("error") == "HTTP 404":
        return "nothing answers at its address (it may have moved)"
    if m.get("answered"):
        return f"it answered only {m['answered']} of {m['asked']} times from {where}"
    return f"it didn't answer from {where} ({m.get('error') or 'no reason given'})"


def _said(m):
    """What a feed gave, in words."""
    bits = [f"{m['aircraft']:.0f} aircraft"]
    if m.get("adds") is not None:
        bits.append(f"{m['adds']:.0f} your receiver didn't have")
    if m.get("age_s") is not None:
        bits.append(f"positions {m['age_s']:.1f} s old")
    if m.get("apart_m") is not None:
        bits.append(f"within {m['apart_m']:.0f} m of your receiver's")
    return ", ".join(bits)


def judge(home, here, fed=None, keyed=(), poll_s=5, station=False, listed=()):
    """Both checks set side by side, each network judged and an order recommended. home: the station's
    result (from your home address) or None; here: the wall's own. fed: {aggregator id: connected}
    for the networks your receiver sends to; keyed: the ids with a key set here; station: is a station
    there to ask through; listed: the public feed addresses in use now. Returns
    {"rows": [...], "order": [urls], "via_station", "said"}."""
    fed, rows = fed or {}, []
    ids = list(dict.fromkeys([*(home or {}).get("feeds", {}), *(here or {}).get("feeds", {})]))
    for fid in ids:
        agg = aggregators.BY_ID.get(fid)
        h, w = (home or {}).get("feeds", {}).get(fid), (here or {}).get("feeds", {}).get(fid)
        key = fid in keyed or aggregators.FED_BY.get(fid) in keyed
        how = "here" if _works(w) else "station" if _works(h) and station and not key else None
        m = (h if _works(h) else w) if how else (h or w)
        allow = (m or {}).get("allowance")
        gap = max(agg.gap_for(key) if agg else 0, 86400 / allow["limit"] if allow and allow.get("limit") else 0,
                  poll_s)
        feeds_it = fed.get(aggregators.FED_BY.get(fid, fid))
        row = {"id": fid, "name": agg.name if agg else fid, "url": agg.url if agg else fid, "fed": feeds_it,
               "how": how, "home": h, "here": w, "gap_s": round(gap), "score": None, "verdict": "no"}
        if how:
            row["score"] = (m.get("adds") or 0, -(m.get("age_s") or 99), -(m.get("apart_m") or 9999))
            row["verdict"] = "main" if gap <= MAIN_GAP_S else "standby"
            through = " through your station" if how == "station" else ""
            pace = "" if gap <= poll_s else f"; asked every {gap:.0f} s" if gap < 120 else f"; its limits allow one request every {gap / 60:.0f} min, so only as a standby"
            row["say"] = f"{_said(m)}{through}{pace}."
        else:
            reasons = [x for x in (_why_not(h, agg, "your home address"), _why_not(w, agg, "this server")) if x]
            row["say"] = ("; ".join(reasons) or "not asked") + "."
        rows.append(row)
    usable = sorted((r for r in rows if r["how"]), key=lambda r: (r["verdict"] != "main", tuple(-x for x in r["score"])))
    chosen = usable[:3]
    for i, r in enumerate(chosen):
        r["verdict"] = "main" if i == 0 and r["verdict"] == "main" else "standby"
    for r in rows:
        if r["how"] and r not in chosen:
            r["verdict"] = "spare"
    # an open network that answers only from home is asked through the station too
    via = "all" if any(r["how"] == "station" and aggregators.BY_ID.get(r["id"]) and
                       aggregators.BY_ID[r["id"]].access != aggregators.FEEDERS for r in chosen) else "auto"
    order = [r["url"] for r in chosen]
    if not chosen:
        said = "None of the networks answered well enough to use, so keep the feeds you have."
    else:
        named = [r["name"] + (" (through your station)" if r["how"] == "station" else "") for r in chosen]
        said = f"Use {named[0]} as the main feed" + (f", with {' then '.join(named[1:])} standing by." if len(named) > 1 else ".")
        if order == list(listed):
            said += " That's the order you have now."
    notes = []
    for fid in sorted(set((home or {}).get("me") or {}) | set((here or {}).get("me") or {})):
        name = aggregators.BY_ID[fid].name if fid in aggregators.BY_ID else fid
        h, w = ((home or {}).get("me") or {}).get(fid) or {}, ((here or {}).get("me") or {}).get(fid) or {}
        if h.get("beast"):
            notes.append(f"{name} sees your receiver feeding it from your home address"
                         + (", and no feeder at this server's, so what this server asks counts as a stranger's." if "beast" in w and not w["beast"] else "."))
        elif "beast" in h:
            notes.append(f"{name} sees no feeder at your home address: if your receiver sends to it, that feed may be down.")
        elif w.get("beast"):
            notes.append(f"{name} sees a feeder at this server's address.")
    rank = {"main": 0, "standby": 1, "spare": 2, "no": 3}
    rows.sort(key=lambda r: (rank[r["verdict"]], -(r["score"] or (0,))[0], r["name"].lower()))
    return {"rows": rows, "order": order, "via_station": via, "said": said, "notes": notes,
            "around": (home or here or {}).get("around"),
            "receiver": (home or {}).get("receiver") or (here or {}).get("receiver"),
            "me": {"home": (home or {}).get("me"), "here": (here or {}).get("me")}}
