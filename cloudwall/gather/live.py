import calendar
import datetime as dt
import logging
import os
import threading
import time
import urllib.error

from ..core.http import get_json

log = logging.getLogger("cloudwall.live")
YEAR = 365 * 86400
USAGE_KEEP = 70 * 86400      # covers a billing period


def billing_period(today, billing_day):
    """-> (first day, first day of the next period)"""
    def on(year, month):
        return dt.date(year, month, min(billing_day, calendar.monthrange(year, month)[1]))
    start = on(today.year, today.month)
    if start > today:
        y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
        start = on(y, m)
    y, m = (start.year, start.month + 1) if start.month < 12 else (start.year + 1, 1)
    return start, on(y, m)


class NotYet(Exception):
    """Answered (and billed) but only knows the leg before: ask again soon, don't cache as "no route"."""


class LiveProvider:
    name = ""            # config section and cache prefix
    label = ""
    env_key = ""
    unit = "queries"
    default_daily = 30
    max_cost = 1         # the most one route lookup can cost

    def __init__(self, cfg, store):
        c = cfg.get(self.name, {})
        self.key = os.environ.get(self.env_key) or c.get("api_key") or ""
        self.monthly_limit = int(c.get("monthly_credits") or c.get("monthly_limit") or 0)
        self.margin = min(0.9, max(0.0, float(c.get("safety_margin", 0.15))))
        self.billing_day = min(28, max(1, int(c.get("billing_day", 1) or 1)))
        self.daily_cap = int(c.get("daily_limit", 0) or 0) or (0 if self.monthly_limit else self.default_daily)
        self.mode = c.get("mode", "always")
        self.general_aviation = bool(c.get("general_aviation", False))
        self.store = store
        self.lock = threading.Lock()
        self.enabled = bool(self.key)
        self.blocked_until = 0
        self.problem = None
        self.reported = None
        self.activity = None          # place.AnyActivity

    def start(self, activity=None):
        """Constructing makes no requests; this starts a subclass's background work."""
        self.activity = activity

    def headers(self):
        raise NotImplementedError

    def route(self, callsign):
        raise NotImplementedError

    def _today(self):
        return dt.date.today()

    def _day(self, d=None):
        return (d or self._today()).isoformat()

    def _used(self, d):
        return self.store.cache_get(f"{self.name}_usage", self._day(d), USAGE_KEEP)[1] or 0

    def used_today(self):
        return self._used(self._today())

    def budget(self):
        today = self._today()
        start, end = billing_period(today, self.billing_day) if self.monthly_limit else (today - dt.timedelta(days=13), None)
        days = [[self._day(start + dt.timedelta(days=i)), self._used(start + dt.timedelta(days=i))]
                for i in range((today - start).days + 1)]
        out = {"used_today": days[-1][1], "daily_limit": None, "period_used": None,
               "period_budget": None, "monthly_limit": self.monthly_limit or None, "resets": None, "days": days}
        allowance = self.daily_cap or None
        if self.monthly_limit:
            before = sum(n for _, n in days[:-1])
            budget = int(self.monthly_limit * (1 - self.margin))
            days_left = (end - today).days                       # including today
            share = max(0, budget - before) // max(1, days_left)
            allowance = share if allowance is None else min(allowance, share)
            out.update(period_used=before + out["used_today"], period_budget=budget, resets=end.isoformat(),
                       starts=start.isoformat())
        out["daily_limit"] = allowance
        return out

    def available(self, cost=None):
        cost = self.max_cost if cost is None else cost
        if not self.enabled or time.time() < self.blocked_until:
            return False
        b = self.budget()
        if b["period_budget"] is not None and b["period_used"] + cost > b["period_budget"]:
            return False
        return b["daily_limit"] is None or b["used_today"] + cost <= b["daily_limit"]

    def status(self):
        blocked = time.time() < self.blocked_until
        b = self.budget() if self.enabled else {"used_today": 0, "daily_limit": self.daily_cap}
        return {"name": self.name, "label": self.label, "enabled": self.enabled, "mode": self.mode,
                "unit": self.unit, "margin": self.margin, **b, "reported": self.reported,
                "problem": self.problem if blocked else None}

    def _count(self, n, d):
        self.store.cache_put(f"{self.name}_usage", self._day(d), max(0, self._used(d) + n))

    def _call(self, url, cost=None, actual_cost=None):
        """`cost` (the most it can cost) is counted first; actual_cost(data) settles the difference, on the
        day it was counted. None, uncalled, when over budget or backing off."""
        cost = self.max_cost if cost is None else cost
        with self.lock:
            if not self.available(cost):
                return None
            day = self._today()
            self._count(cost, day)     # count first: a request that reaches the provider is billed
        try:
            data = get_json(url, headers=self.headers())
            self.problem = None
            if actual_cost:
                with self.lock:
                    self._count(actual_cost(data) - cost, day)
            return data
        except urllib.error.HTTPError as e:
            if e.code in (401, 402, 403, 429):
                # rejected before any work: not billed
                with self.lock:
                    self._count(-cost, day)
                wait = 60 if e.code == 429 else 3600
                self.problem = {401: "API key rejected", 402: "out of credits", 403: "not allowed on this plan",
                                429: "rate limited"}[e.code]
                self.blocked_until = time.time() + wait
                log.error("%s: %s (HTTP %s); pausing lookups for %d min", self.label, self.problem,
                          e.code, wait // 60)
                return None
            raise
