"""What someone outside is most likely looking at, and where to look for it: a phone's Look up.

Seen: in the air and at least LOW_DEG above the horizon (lower is behind trees and roofs). Ranked by how big
it looks (its length over how far away it is), weighed down near the horizon: a jet 2 nm off comes before a
light single 2 nm further off, and a heavy just over the horizon after both."""
import math

from ..core import geo
from ..gather.weather_words import long_point
from ..reference import aircraft

LOW_DEG = 3            # degrees up: lower is hidden behind trees and roofs
CLEAR_DEG = 15         # degrees up: from here nothing is in the way
UP_DEG = 75            # degrees up: "nearly straight up", where left and right mean nothing
KEEP = 1.5             # a screen's first stays first unless another looks this much bigger
SHOWN = 5              # as many as a screen swipes through
SOUND_FT_S = 1125      # speed of sound near the ground
SOUND_OFF_DEG = 10     # a smaller gap between the sound and the aircraft isn't worth saying
KT_FT_S = geo.FT_PER_NM / 3600
# m: how big these look from the ground (span or envelope), where the drawing's stand-in length would say airliner
SEEN_M = {"glider": 16, "balloon": 18, "airship": 60, "ultralight": 8, "gyro": 7, "drone": 12}


def _up_ft(a, ground_ft):
    return max(0.0, (a.get("alt") or 0) - ground_ft)


def _slant_ft(a, ground_ft):
    return math.hypot(a["dist"] * geo.FT_PER_NM, _up_ft(a, ground_ft))


def score(a, ground_ft=0):
    """How likely this is the one being looked at, or 0 when it can't be seen."""
    if a.get("on_ground") or a.get("elev") is None or a["elev"] < LOW_DEG:
        return 0.0
    drawn = aircraft.shape(a.get("type"), a.get("category"))
    length_m = drawn["length"] if drawn["known"] else SEEN_M.get(a.get("icon")) or drawn["length"]
    size = length_m * 3.28084 / max(_slant_ft(a, ground_ft), 300)
    return size * min(1.0, 0.1 + 0.9 * (a["elev"] - LOW_DEG) / (CLEAR_DEG - LOW_DEG))


def _round5(deg):
    return max(5, int(5 * round(deg / 5)))


# degrees off the way someone is travelling, and what it is called from there
SIDES = ((25, "ahead"), (70, "ahead on your {}"), (115, "on your {}"), (155, "behind you on the {}"), (180, "behind you"))


def course(text):
    """The `course` a screen sends: the way it is travelling, in degrees; None for anything else."""
    try:
        c = float(text)
    except (TypeError, ValueError):
        return None
    # twice: a tiny negative comes back from the first as 360.0
    return c % 360 % 360 if math.isfinite(c) else None


def where(a, travelling=None):
    """"Southwest, about 35° up", "Low in the east, about 5° up", "Nearly straight up". travelling: the
    way the one looking is moving (a car), which then says the side: "On your left, about 10° up"."""
    if a["elev"] >= UP_DEG:
        return "Nearly straight up"
    up = f"about {_round5(a['elev'])}° up"
    if travelling is not None:
        rel = (a["brg"] - travelling + 540) % 360 - 180
        side = next(w for limit, w in SIDES if abs(rel) <= limit).format("right" if rel > 0 else "left")
        return f"{side[0].upper()}{side[1:]}, {'low, ' if a['elev'] < 10 else ''}{up}"
    side = long_point(a["brg"])
    return f"Low in the {side}, {up}" if a["elev"] < 10 else f"{side[0].upper()}{side[1:]}, {up}"


def moving(a):
    """Which way it moves as seen by someone facing it, or None without a track."""
    if a.get("track") is None:
        return None
    if a["elev"] >= UP_DEG:
        return f"heading {long_point(a['track'])}"
    rel = (a["track"] - a["brg"] + 540) % 360 - 180       # 0: straight away from the one looking
    if abs(rel) <= 35:
        return "moving away"
    if abs(rel) >= 145:
        return "coming toward you"
    return "moving right" if rel > 0 else "moving left"


def _vector(a, ground_ft, back_s=0.0):
    """ft east, north and up from the one looking, back_s seconds ago on its present track, speed and climb."""
    east = a["dist"] * math.sin(math.radians(a["brg"])) * geo.FT_PER_NM
    north = a["dist"] * math.cos(math.radians(a["brg"])) * geo.FT_PER_NM
    run = (a.get("gs") or 0) * KT_FT_S * back_s
    track = math.radians(a.get("track") or 0)
    up = _up_ft(a, ground_ft) - (a.get("vrate") or 0) / 60 * back_s
    return east - run * math.sin(track), north - run * math.cos(track), max(0.0, up)


def sound(a, ground_ft=0):
    """Where its sound seems to come from: it left from where the aircraft was a few seconds ago, as far
    back as that place is far off. None while that is too close to where it is now to matter."""
    if a.get("track") is None or not a.get("gs"):
        return None
    late = _slant_ft(a, ground_ft) / SOUND_FT_S
    for _ in range(4):           # each pass moves it about gs/c as far as the last: a few are plenty
        late = math.hypot(*_vector(a, ground_ft, late)) / SOUND_FT_S
    now, then = _vector(a, ground_ft), _vector(a, ground_ft, late)
    dot = sum(p * q for p, q in zip(now, then))
    size = math.hypot(*now) * math.hypot(*then)
    gap = math.degrees(math.acos(max(-1.0, min(1.0, dot / size)))) if size else 0.0
    if late < 3 or gap < SOUND_OFF_DEG:
        return None
    east, north, up = then
    return {"late_s": round(late), "gap_deg": round(gap),
            "brg": round(math.degrees(math.atan2(east, north)) % 360, 1),
            "elev": round(math.degrees(math.atan2(up, math.hypot(east, north))), 1),
            "words": f"Its sound takes {round(late)} s to reach you: look about {_round5(gap)}° ahead of where you hear it."}


def order(crafts, ground_ft=0, first=None, travelling=None):
    """The answer's `look`: up to SHOWN that can be seen, likeliest first. first: the one the screen shows
    first, kept there unless another scores KEEP times higher. travelling: as for where()."""
    seen = sorted(((score(a, ground_ft), a) for a in crafts), key=lambda s: -s[0])
    seen = [(s, a) for s, a in seen if s > 0]
    held = next((i for i, (s, a) in enumerate(seen) if a["hex"] == first), None)
    if held and seen[held][0] * KEEP >= seen[0][0]:
        seen.insert(0, seen.pop(held))
    seen = seen[:SHOWN]
    return [{"hex": a["hex"], "where": where(a, travelling), "moving": moving(a), "sound": sound(a, ground_ft)} for _, a in seen]
