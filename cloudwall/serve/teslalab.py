"""An experiment, to be removed: keeps what /tesla-lab.html finds in a car, so it can be read elsewhere.

In memory only: a restart forgets it. Reports hold no positions."""
import re
import threading
import time

KEEP = 10
MAX_REPORT = 512 * 1024     # bytes
RUN = re.compile(r"[0-9a-z]{6,20}")
# shown whole; any other header is only named (cookies, addresses)
SHOWN = re.compile(r"(user-agent|accept-language|accept-encoding|save-data|dnt|x-requested-with|sec-ch-.*|sec-gpc)", re.I)

_lock = threading.Lock()
_reports = {}               # run -> report, oldest first


def _headers(request):
    return {"shown": {k: v for k, v in request.headers.items() if SHOWN.fullmatch(k)},
            "others": sorted({k for k in request.headers.keys() if not SHOWN.fullmatch(k)})}


def get(request):
    with _lock:
        reports = list(reversed(_reports.values()))
    return request._send(200, {"headers": _headers(request), "reports": reports})


def post(request):
    if request._foreign():
        return request._send(403, {"error": "Reports are only taken from CloudWall's own page"})
    body = request._body(MAX_REPORT)
    if not body or not RUN.fullmatch(str(body.get("run") or "")):
        return request._send(400, {"error": "That isn't a lab report, or it is too long"})
    report = dict(body, received=int(time.time()), headers=_headers(request))
    with _lock:
        _reports.pop(body["run"], None)
        _reports[body["run"]] = report
        while len(_reports) > KEEP:
            _reports.pop(next(iter(_reports)))
    return request._send(200, {"ok": True})
