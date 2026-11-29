"""What is known of an aircraft beyond its position: airframe, photo, airline, seats, route, and
whether it is arriving or leaving. The free route database is often stale, so each route is
checked against the aircraft's position; a paid route replaces it; with neither, how it flies
near the airport decides.
"""
import time

from ..core import geo
from ..reference import aircraft, airlines
from ..reference.seats import seats as seat_estimate

NEAR_NM = 18                # with no route to go by, an aircraft this near the airport may be arriving or leaving
NEAR_CEILING_FT = 6000      # ...if it is no higher than this above the field
STEEP_FPM = 300             # climbing or descending faster than this counts as doing so
TOWARD_DEG = 35             # pointing within this of the airport is heading for it
CLOSE_NM = 2.5              # a descent this close to the airport is an arrival whatever its heading
AWAY_DEG = 120              # pointing further than this from the airport is leaving it
FIELD_NM = 3                # light aircraft this close to a small field, and nearer it than the airport, are its
FIELD_CEILING_FT = 2000     # ...no higher than this above it
STALE_CEILING_FT = 7000     # a route that misses the airport is doubted this low above it
STALE_NM = 20               # ...and this near it


class Details:
    def __init__(self, cfg, enricher):
        self.cfg, self.enricher = cfg, enricher

    def fill(self, a, wanted=False, idle=False):
        """Add what is known of this aircraft to its record. wanted: worth a billed lookup.
        idle: no screen is open, so nothing is paid for."""
        info = self.enricher.aircraft(a["hex"])
        if info:
            a["type_name"] = info.get("type_name")
            # the registry's model ("Vans RV-7A") tells variants apart that share a type code
            a["model"] = info.get("type_name")
            a["owner"] = info.get("owner")
            a["reg"] = a.get("reg") or info.get("reg")
        pic = self.enricher.photo(a["hex"], a.get("reg"), a.get("type"))
        if pic:
            a["photo"], a["photo_link"], a["photo_by"] = pic["src"], pic["link"], pic["by"]
        # the feed's description reads better than the database's variant codes
        if a.get("desc"):
            a["type_name"] = a["desc"]
        if a.get("owner_op") and not a.get("owner"):
            a["owner"] = a["owner_op"]
        if a.get("private_owner"):
            a["owner"] = None                     # owner asked not to be identified
        if a.get("year"):
            a["age"] = max(0, time.localtime().tm_year - a["year"])
        free = self.enricher.route(a.get("callsign"))
        a.update(aircraft.shape(a.get("type"), a.get("category")))
        airline = airlines.code(a.get("callsign"))
        # the name comes from the callsign, as the logo, colours and flight number do, so they
        # agree; else the route database's (reliable even when its route isn't)
        if airlines.name(airline):
            a["airline"] = airlines.name(airline)
        elif free and free.get("airline"):
            a["airline"] = free["airline"]
        a["airline_iata"] = airlines.iata_for(a.get("callsign"), (free or {}).get("airline_iata"))
        brand = airlines.flies_as(airline)
        if brand and airlines.name(brand):       # Horizon flies as Alaska
            a["airline"], a["operated_by"] = airlines.name(brand), airlines.name(airline)
        a["seats"] = seat_estimate(airline, a.get("type"))
        route = self._with_geometry(a, free)
        state, live = self._live_route(a, route, wanted and not idle)
        if live:
            route = live
        elif state == "pending" and getattr(self.enricher.live, "mode", "") == "always":
            # the live route is a second or two away: don't flash the database's guess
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

    def _airline_from_route(self, a, route):
        """A regional partner flying for a bigger airline: show the airline you'd book, and who operates it."""
        painted, operating = route.get("painted_as"), route.get("operating_as")
        if painted and operating and painted != operating:
            a["airline_iata"] = airlines.iata_for(painted + "1") or a.get("airline_iata")
            a["airline"] = airlines.name(painted) or a.get("airline")
            a["operated_by"] = airlines.name(operating) or operating

    def infer_local(self, a):
        """"arriving", "departing", "local" or None, from how the aircraft flies near the airport."""
        ap = self.cfg["airport"]
        if (a["on_ground"] or a["alt"] is None or a["alt"] - (ap.get("elevation_ft") or 0) > NEAR_CEILING_FT or a.get("track") is None
                or a.get("category") == "A7"):
            return None
        d = geo.haversine_nm(a["lat"], a["lon"], ap["lat"], ap["lon"])
        field = self._small_field(a, d)
        if field:
            return field
        if d > NEAR_NM:
            return None
        to_ap = geo.bearing_deg(a["lat"], a["lon"], ap["lat"], ap["lon"])
        off = abs((a["track"] - to_ap + 180) % 360 - 180)          # 0 = heading straight at it
        v = a.get("vrate") or 0
        if v < -STEEP_FPM and (off < TOWARD_DEG or d < CLOSE_NM):
            return "arriving"
        if v > STEEP_FPM and off > AWAY_DEG:
            return "departing"
        return None

    def _small_field(self, a, d_main):
        """Light aircraft low over a small field nearby are its, not the big airport's; sets local_field."""
        if airlines.code(a.get("callsign")) or a.get("category") in ("A3", "A4", "A5"):
            return None
        for f in self.cfg["airport"].get("others") or []:
            d = geo.haversine_nm(a["lat"], a["lon"], f["lat"], f["lon"])
            if d > FIELD_NM or d > d_main or a["alt"] - f.get("elevation_ft", 0) > FIELD_CEILING_FT:
                continue
            v = a.get("vrate") or 0
            a["local_field"] = {"code": f["code"], "name": f["name"], "city": f.get("city")}
            return "arriving" if v < -STEEP_FPM else "departing" if v > STEEP_FPM else "local"
        return None

    def _with_geometry(self, a, route):
        """Add distance flown/left, progress, eta_est and `plausible` (the route against the position)."""
        if not route:
            return None
        ap = self.cfg["airport"]
        # the local airport's position and city are known, whatever the provider sent
        route = dict(route, origin=dict(route["origin"]), dest=dict(route["dest"]))
        for end in (route["origin"], route["dest"]):
            if end.get("iata") in (ap["iata"], ap["icao"]):
                end["iata"] = ap["iata"]
                if end.get("lat") is None:
                    end["lat"], end["lon"] = ap["lat"], ap["lon"]
                end["city"] = end.get("city") or ap.get("city")
        o, d = route["origin"], route["dest"]
        if o.get("lat") is None or d.get("lat") is None:
            # no coordinates for the far end: trust a paid route as-is, without a distance flown
            if not route.get("source"):
                return None
            pct = route.get("progress_percent")
            left = (geo.haversine_nm(a["lat"], a["lon"], d["lat"], d["lon"]) if d.get("lat") is not None else None)
            return dict(route, flown_nm=None, left_nm=left, plausible=True,
                        progress=pct / 100 if pct is not None else None, eta_est=self._eta_estimate(a, left))
        flown = geo.haversine_nm(o["lat"], o["lon"], a["lat"], a["lon"])
        left = geo.haversine_nm(a["lat"], a["lon"], d["lat"], d["lon"])
        plausible = geo.route_plausible(o["lat"], o["lon"], d["lat"], d["lon"], a["lat"], a["lon"])
        # low and close to the local airport, yet the route doesn't touch it: the database is stale
        if (ap["iata"] not in (o["iata"], d["iata"]) and a["alt"] is not None and a["alt"] - (ap.get("elevation_ft") or 0) < STALE_CEILING_FT
                and geo.haversine_nm(ap["lat"], ap["lon"], a["lat"], a["lon"]) < STALE_NM):
            plausible = False
        return dict(route, flown_nm=flown, left_nm=left, progress=flown / max(flown + left, 1),
                    plausible=plausible, eta_est=self._eta_estimate(a, left))

    def _eta_estimate(self, a, left_nm):
        """Rough landing time (unix) from distance and ground speed, with minutes added for the
        slower approach; None on the ground or under 80 kt."""
        gs = a.get("gs") or 0
        if a["on_ground"] or gs < 80 or left_nm is None:
            return None
        return time.time() + left_nm / gs * 3600 * 1.08 + (180 if left_nm < 60 else 600)

    def _live_route(self, a, free_route, fetch):
        """The paid provider's route, as (state, route) like Enricher.live_route. Billed: looked
        up only when the tracker says the aircraft matters (fetch)."""
        fa = getattr(self.enricher, "live", None)
        if not fa or not fa.enabled:
            return "n/a", None
        needed = fa.mode == "always" or not (free_route and free_route["plausible"])
        state, live = self.enricher.live_route(a.get("callsign"), fetch=fetch and needed and not a["on_ground"])
        if live:
            live = self._with_geometry(a, dict(live, airline=(free_route or {}).get("airline")))
        return state, live
