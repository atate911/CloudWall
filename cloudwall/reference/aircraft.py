import csv
import functools
import re
import threading

from ..core import paths

_DATA = paths.DATA
_types = None
_cwt = None
_lock = threading.Lock()

# (shape, length m) for a type not in the table: by emitter category, then wake category, then ANY
BY_CATEGORY = {"A1": ("piston", 8), "A2": ("bizjet", 16), "A3": ("narrow", 38), "A4": ("narrow", 47),
               "A5": ("wide", 62), "A6": ("fighter", 19), "A7": ("heli", 12)}
BY_WAKE = {"A": ("wide", 70), "B": ("wide", 64), "C": ("wide", 55), "D": ("wide", 50), "E": ("narrow", 47),
           "F": ("narrow", 38), "G": ("regional", 28), "H": ("bizjet", 16), "I": ("piston", 9)}
ANY = ("narrow", 36)
# m, typical: the length guessed for the table's shape when the category or wake suggests another
TYPICAL_M = {"piston": 9, "heli": 12, "fighter": 19, "bizjet": 16, "turboprop": 22, "regional": 28, "narrow": 38,
             "wide": 62, "quad": 70}
# a stand-in drawing for a table row with an icon but no shape
SHAPE_OF_ICON = {"twin": "piston", "seaplane": "piston", "heli": "heli", "tandem": "heli", "tiltrotor": "turboprop"}


def _rows(name):
    with open(_DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(line for line in f if not line.startswith("#")))


def _table():
    global _types
    with _lock:
        if _types is None:
            _types = {r["type"]: r for r in _rows("types.csv")}
    return _types


def _category(type_code, category):
    """A6 ("high performance") is set by mistake in some small aircraft's transponders: it counts only
    for a type the wake table lacks."""
    if category == "A6" and type_code and wake(type_code):
        return None
    return category


def shape(type_code, category=None):
    """The drawing: shape picks a stand-in where the type has no drawing of its own, so it says nothing of
    propulsion. known: shape and length both the table row's own; else one is a stand-in or a guess."""
    category = _category(type_code, category)
    t = _table().get(str(type_code or "").upper()) or {}
    kind = t.get("shape") or SHAPE_OF_ICON.get(t.get("icon"))
    if kind and t.get("length_m"):
        return {"shape": kind, "length": float(t["length_m"]), "known": bool(t.get("shape"))}
    guess, length = BY_CATEGORY.get(category) or BY_WAKE.get(wake(type_code)) or ANY
    if kind and kind != guess:
        guess, length = kind, TYPICAL_M[kind]
    return {"shape": guess, "length": length, "known": False}


def rare(type_code):
    return bool((_table().get(str(type_code or "").upper()) or {}).get("rare"))


def wake(type_code):
    """FAA wake category: A (super) to I (small)."""
    global _cwt
    with _lock:
        if _cwt is None:
            _cwt = {r["type"]: r["cwt"] for r in _rows("cwt.csv")}
    return _cwt.get(str(type_code or "").upper())


# order matters: a hang glider is an ultralight, not a glider
ICON_WORDS = [(kind, re.compile(words, re.I)) for kind, words in (
    ("balloon", r"balloon|\bcameron\b|lindstrand|ultramagic|kubicek|thunder (and|&) colt"),
    ("airship", r"airship|blimp|zeppelin"),
    ("ultralight", r"ultra-?light|microlight|\btrike\b|paramotor|powered parachute|paraglider|hang ?glider|weight.shift"),
    ("glider", r"glider|sailplane|schleicher|schempp|\bstemme\b|jonker"),
    ("gyro", r"gyro(plane|copter)?\b|autogiro|autogyro|\bcalidus\b|\bcavalon\b|\bmagni\b"),
    ("tiltrotor", r"osprey|tilt.?rotor|\baw ?609\b|bell 609"),
    ("tandem", r"chinook|sea knight|\bch-4[67]|vertol|tandem"),
    ("drone", r"unmanned|\bua[sv]\b|drone|reaper|predator|global hawk|triton|scaneagle"),
    ("seaplane", r"seaplane|float ?plane|\bfloats\b|amphib|flying boat|catalina|canadair cl-?[24]15|\bicon a5\b|water ?bomber"),
)]
HELI_WORDS = re.compile(r"helicopter|copter|robinson|sikorsky|agusta|enstrom|schweizer|guimbal|kaman|\bbell [245]\d\d"
                        r"|\baw ?1\d\d\b|\b[acmhu]h-\d", re.I)
ICON_OF_SHAPE = {"piston": "light", "turboprop": "turboprop", "bizjet": "bizjet", "regional": "regional",
                 "narrow": "airliner", "wide": "heavy", "quad": "quad", "heli": "heli", "fighter": "fighter"}
# B3 (parachutists) and B7 (space vehicles) are left plain
ICON_OF_CATEGORY = {"A1": "light", "A2": "bizjet", "A3": "airliner", "A4": "airliner", "A5": "heavy", "A6": "fighter",
                    "A7": "heli", "B1": "glider", "B2": "balloon", "B4": "ultralight", "B6": "drone"}
ICON_OF_WAKE = {"A": "heavy", "B": "heavy", "C": "heavy", "D": "heavy", "E": "airliner", "F": "airliner",
                "G": "airliner", "H": "bizjet", "I": "light"}


def icon(type_code, desc=None, category=None):
    """The radar's icon. Description words come before the type's shape: a floatplane shares its type
    with one on wheels."""
    if all(v is None or type(v) is str for v in (type_code, desc, category)):
        return _icon(type_code, desc, category)
    return _icon.__wrapped__(type_code, desc, category)


@functools.lru_cache(maxsize=4096)
def _icon(type_code, desc, category):
    code, desc = str(type_code or "").upper(), desc or ""
    t = _table().get(code) or {}
    if t.get("icon"):
        return t["icon"]
    for kind, words in ICON_WORDS:
        if desc and words.search(desc):
            return kind
    if t.get("shape"):
        return ICON_OF_SHAPE.get(t["shape"])
    if HELI_WORDS.search(desc):
        return "heli"
    return ICON_OF_CATEGORY.get(_category(code, category)) or ICON_OF_WAKE.get(wake(code))
