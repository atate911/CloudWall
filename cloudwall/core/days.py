"""A place's calendar: the date and hour of a unix time in the place's IANA zone (its airport's tz), or
in this machine's zone when it has none or the zone data is missing."""
import datetime
import functools
import time
import zoneinfo


@functools.lru_cache(maxsize=None)
def _zone(tz):
    try:
        return zoneinfo.ZoneInfo(tz) if tz else None
    except (KeyError, ValueError, OSError):        # ZoneInfoNotFoundError is a KeyError
        return None


def in_use(tz):
    """The zone days are worked out in: tz, or "" for this machine's."""
    return tz if _zone(tz) else ""


def _local(ts, tz):
    zone = _zone(tz)
    return datetime.datetime.fromtimestamp(ts, zone).timetuple() if zone else time.localtime(ts)


def day(ts, tz):
    """As "2026-12-14"."""
    return time.strftime("%Y-%m-%d", _local(ts, tz))


def hour(ts, tz):
    return _local(ts, tz).tm_hour
