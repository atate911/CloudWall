"""RTLSDR-Airband's config, written from a plan.

RTLSDR-Airband (github.com/rtl-airband/RTLSDR-Airband) does the radio work CloudWall cannot in pure
Python: it reads the receiver's samples, demodulates every channel in a slice as AM, applies the
squelch, and hands out audio. CloudWall writes its config and reads what it hands out:

  * a slice heard at once ("multichannel"): each channel's audio as a UDP stream to a port of its
    own on this machine, sent only while the squelch is open, so a gap is the end of a call;
  * a list scanned ("scan"): one stream can't say which frequency it came from, so instead each
    call is written to a file of its own whose name carries the frequency, for CloudWall to pick up.

Checked against RTLSDR-Airband 5.0's wiki and config.cpp: a channel's frequency in whole hertz is read
as hertz (a decimal as MHz); `sample_rate` is written in MHz, as its examples are; an RTL-SDR must be
given a `gain`. The UDP audio is mono native float32 at 8 kHz (16 kHz if it was built with NFM). A
file output is MP3 only, named <template>_<YYYYMMDD_HHMMSS UTC>_<Hz>.mp3, written as .tmp until whole.
"""
import calendar
import re
import time

from .plan import DEVICES

BASE_PORT = 6001
DEFAULT_GAIN = 30.0         # dB, of the dongle's 0-49.6: a starting point for an outdoor airband antenna
SCAN_TEMPLATE = "scan"
SCAN_FILE = re.compile(rf"{SCAN_TEMPLATE}_(\d{{8}})_(\d{{6}})_(\d+)\.mp3")


def _value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, (list, tuple)):
        return "( " + ", ".join(_value(x) for x in v) + " )"
    return str(v)


def _group(d, indent):
    pad = "  " * indent
    lines = []
    for k, v in d.items():
        if isinstance(v, dict):
            lines += [f"{pad}{k}: {{", *_group(v, indent + 1), f"{pad}}};"]
        elif isinstance(v, list) and v and isinstance(v[0], dict):
            items = [f"{pad}  {{\n" + "\n".join(_group(x, indent + 2)) + f"\n{pad}  }}" for x in v]
            lines += [f"{pad}{k}: (", ",\n".join(items), f"{pad});"]
        else:
            lines.append(f"{pad}{k} = {_value(v)};")
    return lines


def _device(receiver, gain, correction):
    d = dict(DEVICES[receiver.kind]["airband"])
    if d["type"] == "rtlsdr":
        if receiver.serial:
            d["serial"] = receiver.serial       # two dongles of one make: set apart by rtl_eeprom -s
        else:
            d["index"] = receiver.index
    d["sample_rate"] = receiver.rate / 1e6
    if gain is not None:
        d["gain"] = gain
    elif d["type"] == "rtlsdr":
        d["gain"] = DEFAULT_GAIN
    if correction:
        d["correction"] = correction          # the dongle's frequency error, in ppm
    return d


def ports(plan, base=BASE_PORT):
    """{port: channel} for every channel heard at once, in the order the config gives them."""
    return {base + i: c for i, c in enumerate(plan.heard)}


def scan_file(name):
    """(start, freq) of a scan call's file name (its time is UTC), or None for another file."""
    m = SCAN_FILE.fullmatch(name)
    if not m:
        return None
    return calendar.timegm(time.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")), int(m.group(3))


def config(plan, gain=None, correction=0, base_port=BASE_PORT, spool="/var/lib/cloudwall/radio",
           squelch_snr=None, pidfile=None, stats=None):
    """The whole config file for `plan`, as text.

    `gain`: a number (dB) or, for an Airspy, a SoapySDR gain string; None: DEFAULT_GAIN for an RTL-SDR
    (which must have one), the device's own for an Airspy.
    `squelch_snr`: the signal-to-noise ratio (dB) that opens the squelch; None, RTLSDR-Airband's own.
    `stats`: where it writes each channel's levels and counts every few seconds (best in /run: a RAM disk)."""
    devices, port = [], base_port
    for s in plan.slices:
        d = _device(s.receiver, gain, correction)
        d["mode"] = "multichannel"
        d["centerfreq"] = s.center
        chans = []
        for c in s.channels:
            ch = {"freq": c.freq, "label": c.name, "outputs": [
                {"type": "udp_stream", "dest_address": "127.0.0.1", "dest_port": port, "continuous": False}]}
            if squelch_snr is not None:
                ch["squelch_snr_threshold"] = squelch_snr
            chans.append(ch)
            port += 1
        d["channels"] = chans
        devices.append(d)
    if plan.scan and plan.scanner:
        d = _device(plan.scanner, gain, correction)
        d["mode"] = "scan"
        ch = {"freqs": [c.freq for c in plan.scan], "labels": [c.name for c in plan.scan], "outputs": [
            {"type": "file", "directory": spool, "filename_template": SCAN_TEMPLATE,
             "split_on_transmission": True, "include_freq": True}]}
        if squelch_snr is not None:
            ch["squelch_snr_threshold"] = squelch_snr
        d["channels"] = [ch]
        devices.append(d)
    head = ["# Written by CloudWall from its radio plan; changes here are lost when it is written again.",
            "# Run with: rtl_airband -F -e -c <this file>"]
    top = {"pidfile": pidfile} if pidfile else {}
    if stats:
        top["stats_filepath"] = stats
    return "\n".join(head + _group({**top, "devices": devices}, 0)) + "\n"


STAT = re.compile(r'^channel_(\w+)\{([^}]*)\}\s+(\S+)', re.M)


def read_stats(text):
    """RTLSDR-Airband's stats file (Prometheus' text format) as each channel's figures, by its MHz:
    {"118.700": {"noise": dBFS, "signal": dBFS, "opens": squelch opened since it started, ...}}."""
    out = {}
    names = {"dbfs_noise_level": "noise", "dbfs_signal_level": "signal", "squelch_counter": "opens",
             "activity_counter": "active", "flappy_counter": "flappy"}
    for name, labels, value in STAT.findall(text or ""):
        key = names.get(name)
        freq = re.search(r'freq="([\d.]+)"', labels)
        if not key or not freq:
            continue
        try:
            v = float(value)
        except ValueError:
            continue
        mhz = f"{float(freq.group(1)):.3f}"
        out.setdefault(mhz, {})[key] = round(v, 1) if key in ("noise", "signal") else int(v)
    return out
