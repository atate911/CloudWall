"""A receiver hears one slice at once (its sample rate less the filter edges); a channel outside
can only be scanned, which misses call starts. Slices are chosen greedily, each adding the most
uncovered worth. A slice's centre is kept off any channel: the receiver's DC spike sits there."""
from dataclasses import dataclass, field

# usable: the clean share of the sample rate; starting values, to check on a waterfall
DEVICES = {
    "rtlsdr": {"sample_rate": 2_400_000, "usable": 0.85, "airband": {"type": "rtlsdr"}},
    "airspy-mini": {"sample_rate": 6_000_000, "usable": 0.85,
                    "airband": {"type": "soapysdr", "device_string": "driver=airspy"}},
    "airspy-r2": {"sample_rate": 10_000_000, "usable": 0.85,
                  "airband": {"type": "soapysdr", "device_string": "driver=airspy"}},
}

# never quiet: heard if a slice takes them in, never scanned, or the scanner would stop on them for good
CONTINUOUS = {"atis", "weather"}

HALF_RASTER = 12_500          # a centre this far off the 25 kHz raster is between channels
DC_CLEAR = 10_000             # and no channel may be closer to it than this


@dataclass(frozen=True)
class Receiver:
    kind: str = "rtlsdr"      # DEVICES key
    index: int = 0            # of that kind, in USB order
    sample_rate: int = 0      # 0: the kind's
    serial: str = ""          # RTL-SDR: names it whatever the USB order

    @property
    def rate(self):
        return self.sample_rate or DEVICES[self.kind]["sample_rate"]

    @property
    def usable(self):
        return int(self.rate * DEVICES[self.kind]["usable"])


@dataclass
class Slice:
    receiver: Receiver
    center: int
    channels: list = field(default_factory=list)

    @property
    def lo(self):
        return self.center - self.receiver.usable // 2

    @property
    def hi(self):
        return self.center + self.receiver.usable // 2

    def covers(self, freq):
        return self.lo <= freq <= self.hi and abs(freq - self.center) >= DC_CLEAR


@dataclass
class Plan:
    slices: list              # best first
    scan: list                # channels no slice covers, most worth first
    scanner: Receiver = None
    unscanned: list = field(default_factory=list)   # CONTINUOUS ones no slice covers

    @property
    def heard(self):
        return [c for s in self.slices for c in s.channels]


def _snap(center):
    """Nearest point between two 25 kHz channels."""
    return round((center - HALF_RASTER) / 25_000) * 25_000 + HALF_RASTER


def best_slice(channels, receiver):
    """Candidates have a channel at their low edge (any better slice slides down until one is),
    centre snapped between channels and nudged 25 kHz if a channel is still on the DC spike."""
    best, best_score = None, 0
    for c in channels:
        for nudge in (0, 25_000, -25_000):
            s = Slice(receiver, _snap(c.freq + receiver.usable // 2) + nudge)
            inside = [ch for ch in channels if s.covers(ch.freq)]
            if any(abs(ch.freq - s.center) < DC_CLEAR for ch in channels if s.lo <= ch.freq <= s.hi):
                continue
            score = sum(ch.worth for ch in inside)
            if score > best_score:
                s.channels, best, best_score = inside, s, score
    return best


def make_plan(channels, receivers, scanner=None):
    """scanner: kept out of `receivers`; with one dongle the caller picks parked or scanning."""
    left = sorted(channels, key=lambda c: c.freq)
    slices = []
    for r in receivers:
        s = best_slice(left, r)
        if s is None:
            break
        slices.append(s)
        taken = {c.freq for c in s.channels}
        left = [c for c in left if c.freq not in taken]
    scan = sorted((c for c in left if c.kind not in CONTINUOUS), key=lambda c: (-c.worth, c.freq))
    if scanner is not None and not scan and left:
        # only never-quiet broadcasts left: the scanner parks on them instead
        return make_plan(channels, [*receivers, scanner])
    return Plan(slices, scan, scanner, [c for c in left if c.kind in CONTINUOUS])


def describe(plan):
    out = []
    for s in plan.slices:
        r = s.receiver
        out.append(f"{r.kind} #{r.index}: {s.lo / 1e6:.3f}-{s.hi / 1e6:.3f} MHz, centre {s.center / 1e6:.4f}, "
                   f"{len(s.channels)} channels heard at once")
        out += [f"    {c.mhz}  {c.name}" for c in s.channels]
    if plan.scan:
        who = f"{plan.scanner.kind} #{plan.scanner.index}" if plan.scanner else "nobody (no receiver left to scan)"
        out.append(f"Scanned by {who}: {len(plan.scan)} channels")
        out += [f"    {c.mhz}  {c.name}" for c in plan.scan]
    if plan.unscanned:
        out.append(f"Not heard (never quiet, so never scanned): {len(plan.unscanned)} channels")
        out += [f"    {c.mhz}  {c.name}" for c in plan.unscanned]
    return "\n".join(out)
