"""The free route database is often stale: each route is checked against the position."""
import re
import time

from ..core import geo
from ..reference import aircraft, airlines
from ..reference.seats import seats as seat_estimate

_FLIGHT_NO = re.compile(r"([A-Z0-9]{2})(\d{1,4}[A-Z]?)")
_LETTER = re.compile("[A-Z]")
_N_NUMBER = re.compile(r"N\d[0-9A-Z]{0,4}")


def shown_ident(a):
    """Flight number spaced as on a departure board ("AS 512"), else callsign, reg or hex."""
    f = a.get("flight_no") or (a.get("callsign") or "").strip() or a.get("reg") or a["hex"].upper()
    m = _FLIGHT_NO.fullmatch(f)
    return f"{m[1]} {m[2]}" if m and _LETTER.search(m[1]) else f


def sector(a):
    """"General aviation": no airline or military, and flying under its registration, with no callsign, or for
    a private owner; else None. Never from the drawing shape: a PC-12 is drawn as a light single."""
    if a.get("airline") or (a.get("route") or {}).get("airline") or a.get("military"):
        return None
    plain = lambda s: re.sub(r"[^A-Z0-9]", "", (s or "").upper())
    call = plain(a.get("callsign"))
    if (not call or call == plain(a.get("reg")) or _N_NUMBER.fullmatch(call) or a.get("private_owner")
            or a.get("owner") == "Private"):
        return "General aviation"
    return None


def named(a):
    a["flight_no"] = airlines.flight_number(a.get("callsign"))
    a["ident"] = shown_ident(a)
    code = airlines.code(a.get("callsign"))
    brand = airlines.flies_as(code)
    airline = airlines.name(brand) or airlines.name(code)
    if airline:
        a["airline"] = airline


class Details:
    def __init__(self, cfg, enricher):
        self.cfg, self.enricher = cfg, enricher

    def fill(self, a, wanted=False, idle=False):
        """wanted: worth a billed lookup. idle: no screen open, so nothing billed."""
        info = self.enricher.aircraft(a["hex"])
        if info:
            a["type_name"] = info.get("type_name")
            # the registry's model ("Vans RV-7A") tells apart variants sharing a type code
            a["model"] = info.get("type_name")
            a["owner"] = info.get("owner")
            a["reg"] = a.get("reg") or info.get("reg")
        pic = self.enricher.photo(a["hex"], a.get("reg"), a.get("type"))
        if pic:
            a["photo"], a["photo_link"], a["photo_by"] = pic["src"], pic["link"], pic["by"]
        # reads better than the database's variant codes
        if a.get("desc"):
            a["type_name"] = a["desc"]
        if a.get("owner_op") and not a.get("owner"):
            a["owner"] = a["owner_op"]
        if a.get("private_owner"):
            a["owner"] = a["owner_op"] = None
        if a.get("year"):
            a["age"] = max(0, time.localtime().tm_year - a["year"])
        free = self.enricher.route(a.get("callsign"))
        a.update(aircraft.shape(a.get("type"), a.get("category")))
        airline = airlines.code(a.get("callsign"))
        # from the callsign, as the logo, colours and flight number are, so they agree; the route
        # database's airline is reliable even when its route isn't
        if airlines.name(airline):
            a["airline"] = airlines.name(airline)
        elif free and free.get("airline"):
            a["airline"] = free["airline"]
        a["airline_iata"] = airlines.iata_for(a.get("callsign"), (free or {}).get("airline_iata"))
        brand = airlines.flies_as(airline)
        if brand and airlines.name(brand):       # e.g. Horizon as Alaska
            a["airline"], a["operated_by"] = airlines.name(brand), airlines.name(airline)
        a["seats"] = seat_estimate(airline, a.get("type"))
        route = self._with_geometry(a, free)
        state, live = self._live_route(a, route, wanted and not idle)
        if live:
            route = live
        elif state == "pending" and getattr(self.enricher.live, "mode", "") == "always":
            # live route is seconds away: don't flash the database's guess
            route = None
            a["route_pending"] = True
        if route:
            a["route"] = route
            self._airline_from_route(a, route)
            iata = self.cfg["airport"]["iata"]
            if route["plausible"]:
                a["local"] = ("arriving" if route["dest"]["iata"] == iata else
                              "departing" if route["origin"]["iata"] == iata else None)
        if not a.get("local"):
            a["local"] = self.infer_local(a)
            a["local_inferred"] = bool(a["local"])
        if a["local"] == "arriving" and not (a.get("route") and a["route"].get("plausible")):
            ap = a.get("local_field") and next(f for f in self.cfg["airport"]["others"]
                                               if f["code"] == a["local_field"]["code"]) or self.cfg["airport"]
            a["landing_est"] = self._eta_estimate(a, geo.haversine_nm(a["lat"], a["lon"], ap["lat"], ap["lon"]))
        r = a.get("route")
        a["flight_no"] = (r["flight"] if r and r.get("plausible") and r.get("source") else None) \
            or airlines.flight_number(a.get("callsign")) or (r["flight"] if r and r.get("plausible") else None)
        a["ident"] = shown_ident(a)
        a["sector"] = sector(a)

    def _airline_from_route(self, a, route):
        """A regional partner: show the airline you'd book, and the operator."""
        painted, operating = route.get("painted_as"), route.get("operating_as")
        if painted and operating and painted != operating:
            a["airline_iata"] = airlines.iata_for(painted + "1") or a.get("airline_iata")
            a["airline"] = airlines.name(painted) or a.get("airline")
            a["operated_by"] = airlines.name(operating) or operating

    def infer_local(self, a):
        ap = self.cfg["airport"]
        if (a["on_ground"] or a["alt"] is None or a["alt"] - (ap.get("elevation_ft") or 0) > 6000 or a.get("track") is None
                or a.get("category") == "A7"):
            return None
        d = geo.haversine_nm(a["lat"], a["lon"], ap["lat"], ap["lon"])
        field = self._small_field(a, d)
        if field:
            return field
        if d > 18:
            return None
        to_ap = geo.bearing_deg(a["lat"], a["lon"], ap["lat"], ap["lon"])
        off = abs((a["track"] - to_ap + 180) % 360 - 180)          # 0 = heading straight at it
        v = a.get("vrate") or 0
        if v < -300 and (off < 35 or d < 2.5):
            return "arriving"
        if v > 300 and off > 120:
            return "departing"
        return None

    def _small_field(self, a, d_main):
        """Light aircraft low over a nearby small field are its, not the big airport's."""
        if airlines.code(a.get("callsign")) or a.get("category") in ("A3", "A4", "A5"):
            return None
        for f in self.cfg["airport"].get("others") or []:
            d = geo.haversine_nm(a["lat"], a["lon"], f["lat"], f["lon"])
            if d > 3 or d > d_main or a["alt"] - f.get("elevation_ft", 0) > 2000:
                continue
            v = a.get("vrate") or 0
            a["local_field"] = {"code": f["code"], "name": f["name"], "city": f.get("city")}
            return "arriving" if v < -300 else "departing" if v > 300 else "local"
        return None

    def _with_geometry(self, a, route):
        """Adds flown_nm, left_nm, progress, eta_est and plausible (route vs position)."""
        if not route:
            return None
        ap = self.cfg["airport"]
        route = dict(route, origin=dict(route["origin"]), dest=dict(route["dest"]))
        for end in (route["origin"], route["dest"]):
            if end.get("iata") in (ap["iata"], ap["icao"]):
                end["iata"] = ap["iata"]
                if end.get("lat") is None:
                    end["lat"], end["lon"] = ap["lat"], ap["lon"]
                end["city"] = end.get("city") or ap.get("city")
        o, d = route["origin"], route["dest"]
        if o.get("lat") is None or d.get("lat") is None:
            # no far-end coordinates: trust a paid route as-is
            if not route.get("source"):
                return None
            pct = route.get("progress_percent")
            left = (geo.haversine_nm(a["lat"], a["lon"], d["lat"], d["lon"]) if d.get("lat") is not None else None)
            return dict(route, flown_nm=None, left_nm=left, plausible=True,
                        progress=pct / 100 if pct is not None else None, eta_est=self._eta_estimate(a, left))
        flown = geo.haversine_nm(o["lat"], o["lon"], a["lat"], a["lon"])
        left = geo.haversine_nm(a["lat"], a["lon"], d["lat"], d["lon"])
        plausible = geo.route_plausible(o["lat"], o["lon"], d["lat"], d["lon"], a["lat"], a["lon"])
        # low near the local airport, yet the route doesn't touch it: stale
        if (ap["iata"] not in (o["iata"], d["iata"]) and a["alt"] is not None and a["alt"] - (ap.get("elevation_ft") or 0) < 7000
                and geo.haversine_nm(ap["lat"], ap["lon"], a["lat"], a["lon"]) < 20):
            plausible = False
        return dict(route, flown_nm=flown, left_nm=left, progress=flown / max(flown + left, 1),
                    plausible=plausible, eta_est=self._eta_estimate(a, left))

    def _eta_estimate(self, a, left_nm):
        """Unix time; minutes added for the slower approach."""
        gs = a.get("gs") or 0
        if a["on_ground"] or gs < 80 or left_nm is None:
            return None
        return time.time() + left_nm / gs * 3600 * 1.08 + (180 if left_nm < 60 else 600)

    def _live_route(self, a, free_route, fetch):
        """(state, route) like Enricher.live_route; billed, so fetched only if fetch."""
        fa = getattr(self.enricher, "live", None)
        if not fa or not fa.enabled:
            return "n/a", None
        needed = fa.mode == "always" or not (free_route and free_route["plausible"])
        state, live = self.enricher.live_route(a.get("callsign"), fetch=fetch and needed and not a["on_ground"])
        if live:
            live = self._with_geometry(a, dict(live, airline=(free_route or {}).get("airline")))
        return state, live
