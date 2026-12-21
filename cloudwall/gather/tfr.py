import logging
import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from ..core import days, geo
from ..core.http import get_json, get_text
from .weather_words import clock

log = logging.getLogger(__name__)

SHAPES = ("https://tfr.faa.gov/geoserver/TFR/ows?service=WFS&version=1.1.0&request=GetFeature"
          "&typeName=TFR:V_TFR_LOC&maxFeatures=500&outputFormat=application/json&srsname=EPSG:4326")
DETAIL = "https://tfr.faa.gov/download/detail_{id}.xml"

KINDS = {
    "91.137": "Disaster or hazard area (often a wildfire)",
    "91.138": "Disaster area",
    "91.139": "Emergency air traffic rules",
    "91.141": "VIP movement (usually the President or Vice President)",
    "91.143": "Space launch or recovery",
    "91.144": "Abnormally high air pressure",
    "91.145": "Air show or major sporting event",
    "99.7": "Security",
    # 49 U.S.C. 44812: other aircraft are not affected
    "44812": "Drones kept clear of a public event",
}
DRONES_ONLY = {"44812"}
REFS = {"HEI": "above ground", "ALT": "", "STD": ""}
# the notice's period, closing its text (UTC, YYMMDDHHMM): many already in force have no start in the fields
PERIOD = re.compile(r"\b(\d{10})-(\d{10}|PERM)\b")


def _dist_to_ring(home, ring):
    """nm; 0 inside."""
    pts = [geo.local_xy(home["lat"], home["lon"], lat, lon) for lon, lat in ring]
    inside, best = False, float("inf")
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > 0) != (y2 > 0) and 0 < (x2 - x1) * (0 - y1) / (y2 - y1) + x1:
            inside = not inside
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        best = min(best, math.hypot(x1 + t * dx, y1 + t * dy))
    return 0.0 if inside else best


def _rings(geom):
    kind = (geom or {}).get("type")
    if kind == "Polygon":
        return [geom["coordinates"][0]]
    if kind == "MultiPolygon":
        return [p[0] for p in geom["coordinates"]]
    return []


def _rule(code):
    """'91.137(a)(1)' -> '91.137'."""
    m = re.match(r"\d+(\.\d+)?", code or "")
    return m.group(0) if m else code


# a date ("261121 ") or an office's reference ("2026-44812-CSA-0138 ", "26-#127-ESA-") before the name
NAME_PREFIX = re.compile(r"^(\d{6}(-\d{6})?\s+|\d{4}-\d{5}-[A-Z]{2,4}-\d{2,5}\s+|\d{2}-#\d+-[A-Z]{2,4}-)")


def title_place(title):
    """'Key West, FL, Tuesday, May 6, 2025 Local' -> 'Key West, FL'."""
    return re.split(r",\s+(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day\b", title or "")[0].strip()


def _thin(ring, n=72):
    step = max(1, len(ring) // n)
    return [[round(lat, 5), round(lon, 5)] for lon, lat in ring[::step]]


def _when(text):
    text = (text or "").strip()
    if not text:
        return None
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


def _stamp(text):
    """'2601051617' -> s; None if it isn't a time."""
    try:
        return datetime.strptime(text, "%y%m%d%H%M").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _coord(text):
    """'26.36436885N' -> 26.36436885, '080.2875W' -> -80.2875; None if unreadable."""
    text = (text or "").strip()
    try:
        v = float(text[:-1])
    except ValueError:
        return None
    return {"N": v, "E": v, "S": -v, "W": -v}.get(text[-1:])


def _alt(ref, val, uom):
    try:
        v = int(float(val))
    except (TypeError, ValueError):
        return None
    if ref == "STD" or uom == "FL":
        return {"ft": v * 100, "text": f"FL{v:03d}"}
    if v == 0 and ref == "HEI":
        return {"ft": 0, "text": "the surface"}
    return {"ft": v, "text": f"{v:,} ft" + (f" {REFS[ref]}" if REFS.get(ref) else "")}


def parse_detail(xml):
    """Each area keeps its own limits, times and outline (ring: [lon, lat]), for a place to take the nearest."""
    root = ET.fromstring(xml)
    t = lambda path: (root.findtext(path) or "").strip() or None
    text = t(".//txtDescrUSNS")
    period = PERIOD.findall(text or "")
    first, last = period[-1] if period else (None, None)
    start = _when(t(".//Not/dateEffective")) or (first and _stamp(first)) or None
    end = _when(t(".//Not/dateExpire")) or (last and last != "PERM" and _stamp(last)) or None
    areas = []
    for group in root.iter("TFRAreaGroup"):
        area = group.find("aseTFRArea")
        if area is None:
            continue
        ring = [[_coord(v.findtext("geoLong")), _coord(v.findtext("geoLat"))] for v in group.findall("abdMergedArea/Avx")]
        areas.append({
            "floor": _alt(area.findtext("codeDistVerLower"), area.findtext("valDistVerLower"), area.findtext("uomDistVerLower")),
            "ceiling": _alt(area.findtext("codeDistVerUpper"), area.findtext("valDistVerUpper"), area.findtext("uomDistVerUpper")),
            "start": _when(area.findtext("ScheduleGroup/dateEffective")) or start,
            "end": _when(area.findtext("ScheduleGroup/dateExpire")) or end,
            "set_hours": area.findtext("isScheduledTfrArea") == "TRUE",           # only at the hours its text gives
            "ring": [p for p in ring if None not in p],
        })
    name = t(".//NotUid/txtLocalName") or ""
    name = NAME_PREFIX.sub("", name)
    code = t(".//TfrNot/codeType")
    return {
        "name": name,
        "kind": KINDS.get(_rule(code), "Flight restriction"),
        "code": code,
        "drones_only": "UAS ONLY" in name.upper() or "UAS-ONLY" in name.upper() or _rule(code) in DRONES_ONLY,
        "start": start,
        "end": end,
        "areas": areas,
        "text": text,
    }


def _areas(detail, home, radius_nm):
    """Each area within radius_nm with its own limits and times, for current() to choose from on each read:
    the nearest can end between FAA polls. With no outlines to tell them apart, the lowest floor to the
    highest ceiling, over the notice's times."""
    areas = detail["areas"]
    limits = lambda a: {k: a[k] for k in ("floor", "ceiling", "start", "end", "set_hours")}
    placed = [(a, _dist_to_ring(home, a["ring"])) for a in areas if len(a["ring"]) >= 3]
    near = [(a, d) for a, d in placed if d <= radius_nm]
    for a, d in near:
        yield dict(limits(a), dist_nm=round(d, 1), shapes=[_thin(a["ring"])])
    if near:
        return
    if placed or len(areas) == 1:
        # the map's outline is in range though the notice's own aren't: its nearest area, on the map's outline
        yield limits(min(placed, key=lambda p: p[1])[0] if placed else areas[0])
        return
    lows, highs = [a["floor"] for a in areas if a["floor"]], [a["ceiling"] for a in areas if a["ceiling"]]
    yield {"floor": min(lows, key=lambda a: a["ft"]) if lows else None, "ceiling": max(highs, key=lambda a: a["ft"]) if highs else None,
           "start": detail["start"], "end": detail["end"], "set_hours": any(a["set_hours"] for a in areas)}


def _at(t, now, tz):
    """'5 PM' today, 'Tue 5 PM' this week, else 'Dec 12' ('Jan 1, 2027' another year)."""
    zone = days.zone(tz)
    d, n = datetime.fromtimestamp(t, zone), datetime.fromtimestamp(now, zone)
    ahead = (d.date() - n.date()).days
    if ahead == 0:
        return clock(t, tz)
    if 0 < ahead < 7:
        return f"{d.strftime('%a')} {clock(t, tz).replace('midnight', '12 AM')}"     # "Thu midnight" is ambiguous
    return f"{d.strftime('%b')} {d.day}" + (f", {d.year}" if d.year != n.year else "")


def _said(t, now, tz):
    start, end = t.get("start"), t.get("end")
    if start is None:
        return "Times not known"
    if t.get("set_hours"):
        if start <= now:
            return f"At set hours until {_at(end, now, tz)}" if end else "At set hours, until further notice"
        return f"At set hours, {_at(start, now, tz)} to {_at(end, now, tz)}" if end else f"At set hours from {_at(start, now, tz)}"
    if start <= now:
        return f"Active until {_at(end, now, tz)}" if end else "Active until further notice"
    return f"{_at(start, now, tz)} to {_at(end, now, tz)}" if end else f"From {_at(start, now, tz)}"


def current(found, now=None, tz=None):
    """As of now, worked out again whenever the board is read: those ended are left out. active: true, false
    (later) or None (times not known, or in force only at set hours); when: in words."""
    now = time.time() if now is None else now
    groups = {}
    for t in found:
        start, end = t.get("start"), t.get("end")
        if end is not None and end <= now:
            continue
        begun = start is not None and start <= now
        active = None if start is None or (begun and t.get("set_hours")) else begun
        groups.setdefault(t["id"], []).append(dict(t, active=active))
    out = []
    for areas in groups.values():
        # the nearest active area's limits and times, with the outlines of every area in the same state
        t = min(areas, key=lambda a: (a["active"] is not True, a["dist_nm"]))
        if len(areas) > 1:
            t["shapes"] = [ring for a in areas if a["active"] == t["active"] for ring in a["shapes"]]
        out.append(dict(t, when=_said(t, now, tz)))
    out.sort(key=lambda t: (t["active"] is not True, t["dist_nm"]))
    return out


def measured(found, at):
    """current()'s restrictions with their distances from `at`."""
    out = [dict(t, dist_nm=round(min(_dist_to_ring(at, [(lon, lat) for lat, lon in r]) for r in t["shapes"]), 1)) if t.get("shapes") else t for t in found]
    return sorted(out, key=lambda t: (t["active"] is not True, t["dist_nm"]))


class TFRs:

    def __init__(self, fetch_json=get_json, fetch_text=get_text):
        self.fetch_json, self.fetch_text = fetch_json, fetch_text
        self.details = {}

    def fetch(self):
        features = (self.fetch_json(SHAPES, timeout=30) or {}).get("features") or []
        listed = {((f.get("properties") or {}).get("NOTAM_KEY") or "").split("-")[0] for f in features}
        if features:
            self.details = {nid: d for nid, d in list(self.details.items()) if nid in listed}
        return features

    def near(self, features, home, radius_nm=30, now=None, tz=None):
        return current(self.candidates(features, home, radius_nm), now, tz)

    def candidates(self, features, home, radius_nm):
        """All nearby areas, with their own schedules, for current() on each read."""
        found = {}
        for f in features:
            p = f.get("properties") or {}
            key = p.get("NOTAM_KEY") or ""
            rings = _rings(f.get("geometry") or {})
            if not key or not rings:
                continue
            d = min(_dist_to_ring(home, r) for r in rings)
            if d > radius_nm:
                continue
            nid = key.split("-")[0]                      # "6/8034-1-FDC-F" -> "6/8034"
            t = found.setdefault(nid, {"id": nid, "dist_nm": d, "shapes": [], "title": p.get("TITLE"),
                                       "modified": p.get("LAST_MODIFICATION_DATETIME")})
            t["dist_nm"] = round(min(t["dist_nm"], d), 1)
            t["shapes"] += [_thin(r) for r in rings]
        out = []
        for nid, t in found.items():
            cached = self.details.get(nid)
            if not cached or cached[0] != t["modified"]:
                try:
                    cached = self.details[nid] = (t["modified"], parse_detail(
                        self.fetch_text(DETAIL.format(id=nid.replace("/", "_")), timeout=20)))
                except Exception as e:                       # shapes alone are still worth showing; no times
                    log.warning("TFR %s details failed: %s", nid, e)
                    cached = (None, {"name": title_place(t["title"]) or t["title"], "kind": "Flight restriction"})
            t = dict(t, **{k: v for k, v in cached[1].items() if k != "areas"})
            if not t.get("name") or t["name"] == nid:      # many records are named only by their number
                t["name"] = title_place(t["title"]) or t.get("name")
            if "areas" in cached[1]:
                out.extend(dict(t, **a) for a in _areas(cached[1], home, radius_nm))
            else:
                out.append(t)
        return out


def demo(home):
    lat, lon, r = home["lat"] + 0.06, home["lon"] - 0.12, 3 / 60
    ring = [[round(lat + r * math.cos(a), 5), round(lon + r * math.sin(a) / math.cos(math.radians(lat)), 5)]
            for a in (i * math.pi / 18 for i in range(36))]
    now = time.time()
    return [{"id": "6/0001", "dist_nm": 5.2, "shapes": [ring], "name": "Stadium event, Portland (demo)",
             "kind": KINDS["99.7"], "code": "99.7", "drones_only": False, "set_hours": False,
             "start": now - 3600, "end": now + 3 * 3600,
             "floor": {"ft": 0, "text": "the surface"}, "ceiling": {"ft": 3000, "text": "3,000 ft above ground"},
             "text": "DEMO. NO AIRCRAFT OPERATIONS WITHIN 3NM UP TO AND INCLUDING 3000FT AGL."}]
