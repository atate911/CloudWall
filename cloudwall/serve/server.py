import gzip
import hashlib
import json
import logging
import mimetypes
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from ..core import keys, paths
from ..picture import look, viewer
from ..reference import about, airports
from . import access, teslalab

CODE = paths.PACKAGE
WEB = paths.WEB
CODE_CHECK_S = 60
MAX_BODY = 16 * 1024        # bytes
STATION_OWN = re.compile(r"^(?:/k/[^/?#]*)?(/api/stations/st-[0-9a-f]{8}/(?:report|calls|feeds))$")
# API.md's version: raised when a key is removed or changes meaning, not when one is added
API = 1
log = logging.getLogger("cloudwall")
# health before the watcher has looked, or with none
QUIET = {"worst": "ok", "problems": 0, "checked": None, "major": None, "major_title": None, "subtle": None}
# told to a request without the key: that there is one, nothing else
PRIVATE = (b"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>CloudWall</title>"
           b"<body style='font:1.1rem system-ui,sans-serif;margin:18vh auto;max-width:26rem;padding:0 1.5rem;line-height:1.5'>"
           b"<h1 style='font-size:1.4rem'>This CloudWall is private</h1><p>Open it with its own link, the one ending in its key.</p>")


def code_stamp():
    h = hashlib.sha1()
    for f in sorted(CODE.rglob("*.py")):
        try:
            h.update(str(f.relative_to(CODE)).encode() + b"\0" + f.read_bytes())
        except OSError:
            pass
    return h.hexdigest()


class CodeWatch:
    """Pages are read from disk per request but Python only at start: after an update without a
    restart, new pages meet the old server, so screens are told (restart in /api/state)."""

    def __init__(self):
        self.started, self.checked, self.changed = code_stamp(), time.time(), False

    def __call__(self):
        if not self.changed and time.time() - self.checked >= CODE_CHECK_S:
            self.checked = time.time()
            if code_stamp() != self.started:
                self.changed = True
                log.warning("CloudWall's code has changed since it started: restart it to run the new version")
        return self.changed


_files = {}       # (path, gzipped) -> (etag, bytes)


def _static(f, tag, zipped):
    kept = _files.get((f, zipped))
    if not kept or kept[0] != tag:
        data = f.read_bytes()
        kept = _files[(f, zipped)] = (tag, gzip.compress(data, 6) if zipped else data)
    return kept[1]


class _Nowhere:
    def write(self, data):
        return len(data)

    def flush(self):
        pass


def make_server(cfg, places, charts=None, logos=None):
    """places: a place.Places."""

    code_changed = CodeWatch()
    started = int(time.time())
    key = keys.tidy(cfg["server"].get("key"))
    link_only = cfg["server"].get("link_only", True)
    display = {"basemap": charts.map.info() if charts else None, "charts": charts.info() if charts else None,
               "logos": bool(logos and logos.enabled)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def handle_one_request(self):
            # a screen gone mid-answer: nothing to log
            try:
                super().handle_one_request()
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def _send(self, code, body, ctype="application/json", headers=None):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            headers = {"Cache-Control": "no-store", **(headers or {})}
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _redirect(self, to):
            query = urlsplit(self.path).query
            self.send_response(308)
            self.send_header("Location", to + (f"?{query}" if query else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _admin(self, method):
            path = self.path.split("?")[0]
            if path.startswith("/api/stations/") and method == "POST":
                if srv.admin is None:
                    self._send(404, {"error": "stations aren't taken here"})
                else:
                    srv.admin.stations_api(self, path)
                return True
            if path.startswith("/api/radio") and method in ("GET", "POST"):
                if srv.admin is None:
                    self._send(404, {"error": "the radio isn't running here"})
                else:
                    srv.admin.screen_radio(self, method, path)
                return True
            if not path.startswith("/api/admin/"):
                return False
            if srv.admin is None:
                self._send(404, {"error": "the control board isn't running"})
            else:
                srv.admin.handle(self, method, path)
            return True

        def _admitted(self):
            """Every request method must come through here first."""
            if not key:
                return True
            own = STATION_OWN.match(self.path)
            if own and self.command == "POST":
                self.path = own.group(1)        # its own key admits it: a new link mustn't cut off every station
                return True
            how, to = access.admit(self.path, key, link_only)
            if how == "in":
                self.path = to
                return True
            if how == "slash":
                self.send_response(308)
                self.send_header("Location", to)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
            self._send(401, PRIVATE, "text/html; charset=utf-8")
            return False

        def _place(self, q):
            pid = (q.get("place") or [""])[0]
            return places.get(pid) or (places.roads and places.roads.get(pid)) or (places.kiosk() if q.get("kiosk") else places.first)

        def _body(self, limit=MAX_BODY):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 <= n <= limit:
                    return None
                body = json.loads(self.rfile.read(n) or b"{}")
                return body if isinstance(body, dict) else None
            except ValueError:
                return None

        def _foreign(self):
            """CSRF guard: screens need no login. Our page's Origin names this server; curl names none."""
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return True
            origin = self.headers.get("Origin")
            if not origin:
                return False
            ours = {self.headers.get("Host"), self.headers.get("X-Forwarded-Host")}
            return urlsplit(origin).netloc not in ours

        def do_GET(self):
            if not self._admitted() or self._admin("GET"):
                return
            path = self.path.split("?")[0]
            if path in ("/receiver", "/coverage"):
                return self._redirect(path.lstrip("/") + "/")
            if path.startswith(("/receiver/", "/coverage/")):
                if srv.admin is None:
                    return self._send(404, {"error": "not found"})
                return srv.admin.relay(self, path)
            q = parse_qs(urlsplit(self.path).query)
            if path == "/api/locate":
                return self._locate((q.get("q") or [""])[0])
            if path == "/api/tesla-lab":
                return teslalab.get(self)
            place = self._place(q)
            if path == "/api/state":
                try:
                    nm = int(q.get("range", ["0"])[0])
                except ValueError:
                    nm = 0
                pin = q.get("pin", [None])[0]
                try:
                    reach = float(q.get("reach", ["1"])[0])
                except ValueError:
                    reach = 1.0
                reach = reach if reach == reach else 1.0                 # not NaN
                at = viewer.point(q.get("at", [""])[0])
                best = at and viewer.best(places, at, place)
                was, first, show, course = (q.get(k, [None])[0] for k in ("was", "first", "show", "course"))
                course, coming = look.course(course), False
                if places.roads and q.get("follow"):
                    road, coming = places.roads.follow(q["follow"][0], at, course)
                    if road:
                        place = best = road
                seen = place.state(pin, nm, q.get("square") == ["1"], reach, at=at, was=was, best=best, first=first,
                                   travelling=course, show=show)
                if coming and not seen["following"] and seen["observer"]:
                    seen["observer"]["words"] = "Finding the aircraft around you…"
                return self._send(200, dict(seen, **display, api=API,
                                            kiosk=places.saved.section("kiosk"), places=places.summaries(), restart=code_changed(), started=started,
                                            health=srv.watch.monitor.summary() if srv.watch else QUIET))
            if path == "/api/health":
                return self._send(200, srv.watch.report() if srv.watch else dict(QUIET, open=[], findings=[]))
            if path == "/api/weather":
                return self._send(200, place.weather_report())
            if path == "/api/decode":
                text = (q.get("text") or [""])[0]
                got = place.explain(text) if 0 < len(text) <= 4000 else None
                return self._send(200, got) if got else self._send(400, {"error": "Paste a METAR or TAF, as the airport sent it."})
            if path == "/api/airport":
                icao = (q.get("icao") or [""])[0].strip().upper()
                try:
                    got = place.airport_weather(icao) if re.fullmatch(r"[A-Z0-9]{3,4}", icao) else None
                except Exception:
                    return self._send(502, {"error": f"The weather service didn't answer for {icao}; try again in a minute."})
                if got is None:
                    return self._send(404, {"error": f"{icao or 'That'} isn't one of the airports around."})
                return self._send(200, got) if got.get("now") else self._send(404, {"error": f"No reports from {icao} in the last day."})
            if path == "/api/heat":
                return self._send(200, place.heatmap())
            if path == "/api/logbook":
                return self._send(200, dict(place.logbook(), keep_days=places.saved.section("storage").get("keep_days")))
            if path == "/api/logbook/flyovers":
                try:
                    before = float(q["before"][0]) if q.get("before") else None
                    before_id = int(q["before_id"][0]) if q.get("before_id") else None
                    limit = min(200, max(1, int((q.get("limit") or ["50"])[0])))
                except ValueError:
                    return self._send(400, {"error": "before is a time (seconds); before_id and limit are numbers"})
                return self._send(200, place.flyovers(before, before_id, limit))
            if path == "/api/type":
                code = (q.get("type") or [""])[0].strip().upper()
                hexid = (q.get("hex") or [""])[0].strip().lower()
                if not about.CODE.match(code):
                    return self._send(400, {"error": "type must be an ICAO type designator, such as B39M"})
                return self._send(200, place.about_type(code, hexid if re.fullmatch(r"~?[0-9a-f]{1,8}", hexid) else None))
            if path.startswith("/tiles/"):
                return self._tile(path)
            if path.startswith("/logos/"):
                data = logos.get(path[7:].upper()) if logos else None
                if not data:
                    return self._send(404, {"error": "no logo"})
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=604800")
                self.end_headers()
                return self.wfile.write(data)
            if path in ("/kiosk/", "/admin/"):
                # the slash would break the page's relative addresses; relative, for /k/<key>/ and proxies
                return self._redirect("../" + path.strip("/"))
            if path.rstrip("/") == "/kiosk":
                path = "/index.html"                  # the script switches to kiosk mode
            elif path.rstrip("/") == "/admin":
                path = "/admin.html"
            try:
                f = (WEB / (path.lstrip("/") or "index.html")).resolve()
                found = WEB in f.parents and f.is_file()
            except (OSError, ValueError):             # a name too long, or with a NUL in it
                found = False
            if not found:
                return self._send(404, {"error": "not found"})
            # no-cache: a reload costs a 304 per file; text gzipped
            st = f.stat()
            tag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            small = ctype.startswith("text/") or ctype.split(";")[0] in ("application/json", "image/svg+xml", "application/javascript")
            zipped = small and "gzip" in (self.headers.get("Accept-Encoding") or "")
            self.send_response(304 if self.headers.get("If-None-Match") == tag else 200)
            self.send_header("ETag", tag)
            self.send_header("Cache-Control", "no-cache")
            if small:
                self.send_header("Vary", "Accept-Encoding")
            if self.headers.get("If-None-Match") == tag:
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            body = _static(f, tag, zipped)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if zipped:
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(body)

        def _locate(self, text):
            loc = airports.locate(text)
            if not loc:
                return self._send(400, {"error": "Type a US ZIP code (98683) or coordinates (45.63, -122.66)"})
            near = airports.airline_nearby(loc["lat"], loc["lon"])
            return self._send(200, dict(loc, auto=airports.pick_airport(loc["lat"], loc["lon"]), airports=[
                {k: a[k] for k in ("icao", "iata", "name", "city", "size", "dist_nm")} for a in near]))

        def _tile(self, path):
            """/tiles/<layer>/z/x/y for a chart layer, /tiles/z/x/y for the radar's map."""
            parts = path.split("/")[2:]
            layer = parts.pop(0) if len(parts) == 4 else "map"
            if not charts or len(parts) != 3 or not all(p.isdigit() for p in parts):
                return self._send(404, {"error": "no such tile"})
            got = charts.get(layer, *map(int, parts))
            if not got:
                return self._send(404, {"error": "no such tile"})
            data, ctype = got
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=604800")
            self.end_headers()
            self.wfile.write(data)

        def end_headers(self):
            super().end_headers()
            if self.command == "HEAD":                # discard the body
                self.wfile = _Nowhere()

        def do_HEAD(self):
            real = self.wfile
            try:
                self.do_GET()
            finally:
                self.wfile = real

        def do_POST(self):
            if not self._admitted() or self._admin("POST"):
                return
            path = self.path.split("?")[0]
            if path == "/api/tesla-lab":
                return teslalab.post(self)
            if path != "/api/places":
                return self._send(404, {"error": "not found"})
            if self._foreign():
                return self._send(403, {"error": "Places can only be changed from CloudWall's own page"})
            if srv.admin is not None and not srv.admin.may_change(self):
                return self._send(403, {"error": "Only the owner can set up places: type the owner's password to go on", "sign_in": True})
            body = self._body()
            if body is None:
                return self._send(400, {"error": "bad json"})
            loc = airports.locate(body.get("q") or "")
            if not loc:
                return self._send(400, {"error": "Type a US ZIP code (98683) or coordinates (45.63, -122.66)"})
            try:
                place = places.add({"name": str(body.get("name") or "").strip()[:40], **loc,
                                    "airport": str(body.get("airport") or "auto").strip()})
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            return self._send(200, {"place": place.summary()})

        def do_DELETE(self):
            if not self._admitted() or self._admin("DELETE"):
                return
            q = parse_qs(urlsplit(self.path).query)
            if self.path.split("?")[0] != "/api/places":
                return self._send(404, {"error": "not found"})
            if self._foreign():
                return self._send(403, {"error": "Places can only be changed from CloudWall's own page"})
            if srv.admin is not None and not srv.admin.may_change(self):
                return self._send(403, {"error": "Only the owner can remove places: sign in on the control board (/admin)"})
            try:
                places.remove((q.get("id") or [""])[0])
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            return self._send(200, {"places": places.summaries()})

    s = cfg["server"]
    srv = ThreadingHTTPServer((s["host"], s["port"]), Handler)
    srv.watch = None                    # app/watch.py's Watch; set by main
    srv.admin = None                    # app/admin.py's Admin; likewise
    srv.code_changed = code_changed
    return srv
