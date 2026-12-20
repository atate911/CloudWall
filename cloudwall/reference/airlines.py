import csv
import re
import threading

from ..core import paths

_TABLE = paths.DATA / "airlines.csv"
_airlines = None
_lock = threading.Lock()

CALLSIGN = re.compile(r"^([A-Z]{3})\d")
SCHEDULED = re.compile(r"^[A-Z]{3}\d[0-9A-Z]{0,4}$")       # the only kind a route can be looked up for
NUMBER = re.compile(r"^([A-Z]{3})0*(\d{1,4}[A-Z]?)$")
IATA = re.compile(r"^[A-Z0-9]{2}$")
BOARD = re.compile(r"([A-Z0-9]{2})(\d{1,4}[A-Z]?)")       # a flight number: IATA code, number
SAME_AS = {"QX": "AS"}      # IATA: brands with no logo of their own
# ICAO: airlines that only ever fly as another (unlike SkyWest, flying for several)
FLIES_AS = {"QXE": "ASA"}


def _table():
    global _airlines
    with _lock:
        if _airlines is None:
            with open(_TABLE, newline="", encoding="utf-8") as f:
                _airlines = {r["icao"]: r for r in csv.DictReader(line for line in f if not line.startswith("#"))}
    return _airlines


def code(callsign):
    m = CALLSIGN.match(callsign or "")
    return m.group(1) if m else None


def scheduled(callsign):
    return bool(SCHEDULED.match(callsign or ""))


def name(icao):
    return (_table().get(icao) or {}).get("name") or None


def flies_as(icao):
    return FLIES_AS.get(icao or "")


def cargo(icao):
    return bool((_table().get(icao) or {}).get("cargo"))


def colors(callsign):
    a = _table().get(code(callsign))
    return [a["color"], a["accent"]] if a and a["color"] else None


def _iata(icao):
    """'' where known to have none ("-"), None where the table doesn't say."""
    a = _table().get(icao)
    return None if not a or not a["iata"] else "" if a["iata"] == "-" else a["iata"]


def iata_for(callsign, route_iata=None):
    """route_iata (the route database's) is trusted only for an airline callsign the table doesn't know."""
    icao = code(callsign)
    found = _iata(icao) if icao else None
    if found is None:
        found = route_iata if icao else None
    found = SAME_AS.get(found or "", found)
    return found if found and IATA.match(found) else None


def ident(flight, callsign=None, reg=None, hexid=""):
    """The name to show: a flight number spaced as on a departure board ("AS 512"), else the callsign,
    registration or address as sent. Only a flight number is spaced: N7123 and JA8089 are registrations."""
    m = BOARD.fullmatch(flight or "")
    if m and re.search("[A-Z]", m[1]):
        return f"{m[1]} {m[2]}"
    return flight or (callsign or "").strip() or reg or (hexid or "").upper()


def flight_number(callsign):
    """'ASA508' -> 'AS508'"""
    m = NUMBER.match(callsign or "")
    found = _iata(m.group(1)) if m else None
    return f"{found}{m.group(2)}" if found else None
