"""A place's calendar: the date and hour of a unix time in the place's IANA zone (its airport's tz), or
in this machine's zone when it has none or the zone data is missing."""
import datetime
import functools
import time
import zoneinfo


@functools.lru_cache(maxsize=None)
def zone(tz):
    """tz's ZoneInfo, or None for this machine's (no tz, or one this machine doesn't know)."""
    try:
        return zoneinfo.ZoneInfo(tz) if tz else None
    except (KeyError, ValueError, OSError):        # ZoneInfoNotFoundError is a KeyError
        return None


def in_use(tz):
    """The zone days are worked out in: tz, or "" for this machine's."""
    return tz if zone(tz) else ""


def local(ts, tz):
    """A time.struct_time."""
    z = zone(tz)
    return datetime.datetime.fromtimestamp(ts, z).timetuple() if z else time.localtime(ts)


def day(ts, tz):
    """As "2026-12-14"."""
    return time.strftime("%Y-%m-%d", local(ts, tz))


def hour(ts, tz):
    return local(ts, tz).tm_hour
