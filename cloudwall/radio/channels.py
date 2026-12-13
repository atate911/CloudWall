"""Frequencies are whole Hz throughout (no rounding). An 8.33 kHz channel's name isn't its
frequency: 118.005 is 118.000 MHz on the 8.33 raster, 118.010 is 118.00833, 118.015 is 118.01667."""
import csv
import io
from dataclasses import dataclass

AIRBAND_LO = 118_000_000
AIRBAND_HI = 136_975_000
RASTER_25 = 25_000

# OurAirports' type codes -> kind
KINDS = {
    "TWR": "tower", "TOWER": "tower",
    "GND": "ground", "GROUND": "ground",
    "CLD": "clearance", "DEL": "clearance", "CLNC DEL": "clearance", "PRE TAXI": "clearance",
    "ATIS": "atis", "D-ATIS": "atis",
    "APP": "approach", "A/D": "approach", "APP/DEP": "approach", "A/D/A": "approach", "ARR": "approach", "RADAR": "approach",
    "DEP": "departure",
    "CTR": "center", "CNTR": "center", "ARTCC": "center",
    "CTAF": "ctaf", "MULTICOM": "ctaf",
    "UNIC": "unicom", "UNICOM": "unicom",
    "AWOS": "weather", "ASOS": "weather", "AWIB": "weather",
    "FSS": "fss", "RCO": "fss", "RDO": "fss", "RADIO": "fss",
    "AAS": "approach",            # VFR advisory service, given by approach
}

# when not every channel fits: what an aircraft overhead is likely on, and what is busiest, first
WEIGHTS = {
    "tower": 10, "approach": 8, "departure": 8, "center": 6, "ctaf": 5, "ground": 4,
    "guard": 3, "clearance": 3, "atis": 2, "weather": 2, "unicom": 2, "fss": 1, "other": 1,
}

GUARD = 121_500_000          # emergency, heard everywhere


@dataclass(frozen=True)
class Channel:
    freq: int                  # Hz
    name: str                  # "PDX Tower"
    kind: str = "other"        # WEIGHTS key
    airport: str = ""          # ICAO; empty for guard
    weight: float = 0          # 0: the kind's weight

    @property
    def worth(self):
        return self.weight or WEIGHTS.get(self.kind, 1)

    @property
    def mhz(self):
        return format_mhz(self.freq)


def parse_mhz(text):
    """Also takes 8.33 kHz channel names ('118.005'); ValueError if not airband."""
    khz = round(float(text) * 1000)
    block, step = divmod(khz, 25)
    if step not in (0, 5, 10, 15):
        raise ValueError(f"{text} MHz is not on the 25 kHz or 8.33 kHz raster")
    hz = block * RASTER_25 + (round((step // 5 - 1) * 25_000 / 3) if step else 0)
    if not AIRBAND_LO <= hz <= AIRBAND_HI:
        raise ValueError(f"{text} MHz is outside the airband (118.000-136.975)")
    return hz


def format_mhz(hz):
    """118700000 -> '118.700', 118008333 -> '118.010' (the 8.33 name)."""
    block, rest = divmod(hz, RASTER_25)
    step = (0, 10, 15)[round(rest * 3 / 25_000)]   # 0 on the 25 kHz raster, else the 8.33 name's last digit
    return f"{(block * 25 + step) / 1000:.3f}"


WORDS = {"tower": "Tower", "ground": "Ground", "clearance": "Clearance", "atis": "ATIS", "approach": "Approach",
         "departure": "Departure", "center": "Center", "ctaf": "CTAF", "unicom": "Unicom", "weather": "Weather",
         "fss": "Radio", "guard": "Guard"}


def kind_of(code):
    return KINDS.get((code or "").strip().upper(), "other")


# OurAirports' descriptions are abbreviated ("PORTLAND APP", "CLNC DEL")
SPELT = {"APP": "Approach", "DEP": "Departure", "TWR": "Tower", "GND": "Ground", "CLNC": "Clearance", "DEL": "Delivery",
         "RDO": "Radio", "CTR": "Center", "CNTR": "Center", "ARR": "Arrival", "ADVSY": "Advisory", "SVC": "Service",
         "OPS": "Ops", "UNIC": "Unicom", "UNICOM": "Unicom", "APCH": "Approach", "INFO": "Info", "SOUTH": "South",
         "NORTH": "North", "EAST": "East", "WEST": "West", "MIL": "Military", "FLT": "Flight", "SVCS": "Services"}
KEPT = {"ATIS", "ASOS", "AWOS", "CTAF", "VFR", "IFR", "ANG", "FBO", "UAS", "AFB", "NAS", "USCG"}


def spoken(description):
    def word(w):
        parts = w.split("/")
        return "/".join(p if p.upper() in KEPT else SPELT.get(p.upper(), p.capitalize()) for p in parts)
    return " ".join(word(w) for w in (description or "").split())


def name_for(code, kind, description):
    words = (description or "").split()
    if not words:
        return f"{code} {WORDS.get(kind, 'Radio')}"
    first = words[0].split("/")[0].upper()
    if first == str(code).upper():               # "PDX APP": the field's own code, then what it is
        return f"{code} {spoken(' '.join(words[1:])) or WORDS.get(kind, 'Radio')}"
    # only what the channel is ("TWR", "CLNC DEL", "ATIS"): says nothing of a place
    if first in SPELT or first in KEPT or first in KINDS or first in WORDS or first.lower() in WORDS:
        said = spoken(description)
        generic = {SPELT.get(w.upper(), w.upper()).lower() for w in words} <= {
            "tower", "ground", "clearance", "delivery", "atis", "unicom", "ctaf", "asos", "awos", "approach", "departure"}
        one = generic and len(words) == 1 and first not in KEPT
        return f"{code} {WORDS.get(kind, said) if one else said}"
    if len(first) <= 3 and first.isalpha():      # "SEA APP": a place's code, kept as it is written
        return f"{first} {spoken(' '.join(words[1:]))}".strip()
    return spoken(description)


def kind_of_name(name):
    words = (name or "").lower().split()
    by_word = {w.lower(): k for k, w in WORDS.items()}
    for w in words:
        if w in by_word:
            return by_word[w]
    return next((KINDS[w.upper()] for w in words if w.upper() in KINDS), "other")


def from_ourairports(text, idents):
    """A frequency listed under several fields is kept once, under the first of `idents` to list it."""
    order = {i.upper(): n for n, i in enumerate(idents)}
    rows = []
    for n, r in enumerate(csv.DictReader(io.StringIO(text))):
        ident = r.get("airport_ident", "").upper()
        if ident not in order:
            continue
        try:
            hz = parse_mhz(r["frequency_mhz"])
        except (ValueError, KeyError):
            continue
        rows.append((order[ident], n, hz, ident, r))
    seen, out = set(), []
    for _, _, hz, ident, r in sorted(rows):
        if hz in seen:
            continue
        seen.add(hz)
        kind = kind_of(r.get("type"))
        label = (r.get("description") or "").strip() or kind.title()
        out.append(Channel(hz, f"{ident} {label}", kind, ident))
    return sorted(out, key=lambda c: c.freq)


def with_guard(channels):
    if any(c.freq == GUARD for c in channels):
        return list(channels)
    return sorted([*channels, Channel(GUARD, "Guard", "guard")], key=lambda c: c.freq)
