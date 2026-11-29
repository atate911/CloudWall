"""A receiver's own state, as the machine it runs on knows it: the Raspberry Pi's power supply and
temperature, its clock, its SD card, the USB sticks, the decoder, the feeders and the tunnel, gathered
so a CloudWall station on the receiver can report them (app/station.py: to the wall it joined, or
served on 127.0.0.1:8095 for the tunnel), and the wall can show and judge them (the control board's
Stations page, its health watcher, alerts), and `cloudwall station --check` and `cloudwall doctor` say them on the
receiver itself.

Two halves, so the wall judges with its own rules whatever version the receiver runs:
  facts(...)     what the machine says, plainly (a dict, the same on any version: FORMAT);
  findings(f)    what those facts mean, as health findings named from core/troubles.py.

Everything is read; nothing is changed. Each source may be missing (not a Pi, no vcgencmd, no
docker access): its fact is None and nothing is said about it.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

from .. import __version__
from ..core import health, paths

FORMAT = 1
PORT = 8095                 # the station's port on the receiver
TUNNEL_OFFSET = 15          # through the tunnel: the receiver's port (18080) + 15 = 18095

# the RTL2832U sticks (the FlightAware Pro Stick and most others), by their USB ids
SDR_IDS = {"0bda:2832", "0bda:2838"}
# services a receiver may run, and what each is
UNITS = {"readsb": "decoder", "dump1090-fa": "decoder", "dump1090-mutability": "decoder", "dump1090": "decoder",
         "piaware": "FlightAware feeder", "fr24feed": "Flightradar24 feeder", "adsbexchange-feed": "ADSBexchange feeder",
         "tar1090": "map", "lighttpd": "web server", "docker": "containers (adsb.im)", "adsb-tunnel": "CloudWall tunnel",
         "coverage3d": "Coverage3D", "cloudwall-station": "CloudWall station",
         "rtl_airband": "VHF radio", "rtl-airband": "VHF radio", "acarsdec": "VHF decoder (ACARS)", "dumpvdl2": "VHF decoder (VDL2)"}
DECODER_URLS = ("http://127.0.0.1:8080/data", "http://127.0.0.1/tar1090/data", "http://127.0.0.1/skyaware/data",
                "http://127.0.0.1/dump1090-fa/data")
DECODER_FILES = ("/run/readsb", "/run/dump1090-fa", "/run/dump1090-mutability", "/run/adsb-feeder-ultrafeeder/readsb")


# the commands run here aren't the service: systemd's notification socket isn't theirs to use
_ENV = {k: v for k, v in os.environ.items() if k != "NOTIFY_SOCKET"}


def _run(cmd):
    try:
        got = subprocess.run(cmd, capture_output=True, text=True, timeout=8, env=_ENV)
        return got.stdout if got.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _read(path):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return None


def _get(url, timeout=4):
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read(4 << 20))
    except Exception:
        return None


def urls(cfg):
    """(the receiver's web server, Coverage3D's, the station's), as reached from this machine, or
    None each: from [receiver] where set, else worked out from the first feed when combining is on
    (through the tunnel the receiver is 127.0.0.1:18080, Coverage3D 18090 and the station 18095; at
    home, the receiver's address on their own ports, 8090 and 8095)."""
    r = cfg.get("receiver") or {}
    url = (r.get("url") or "").rstrip("/")
    src = cfg.get("source") or {}
    if not url and src.get("merge") and src.get("urls"):
        first = src["urls"][0]
        url = first.split("/data/")[0] if "/data/" in first else ""

    def beside(offset, home_port):
        m = re.match(r"^(https?://[^/:]+):(\d+)$", url or "")
        if not m:
            return ""
        return f"{m.group(1)}:{int(m.group(2)) + offset}" if m.group(2) == "18080" else f"{m.group(1)}:{home_port}"
    cov = (r.get("coverage_url") or "").rstrip("/") or beside(10, 8090)
    station = (r.get("station_url") or "").rstrip("/") or beside(TUNNEL_OFFSET, PORT)
    return url or None, cov or None, station or None


# -- what the machine says ---------------------------------------------------------------------------

def _ls(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return None


def sticks(read=_read, ls=_ls):
    """The RTL2832U sticks the kernel sees, with their serial numbers (which name a stick whatever
    USB port or order it comes up in): [{"id", "name", "serial"}], or None if USB can't be read here."""
    names = ls("/sys/bus/usb/devices")
    if names is None:
        return None
    out = []
    for n in names:
        base = f"/sys/bus/usb/devices/{n}"
        vid, pid = (read(f"{base}/idVendor") or "").strip(), (read(f"{base}/idProduct") or "").strip()
        if f"{vid}:{pid}".lower() in SDR_IDS:
            out.append({"id": f"{vid}:{pid}".lower(), "serial": (read(f"{base}/serial") or "").strip() or None,
                        "name": " ".join(x for x in ((read(f"{base}/manufacturer") or "").strip(), (read(f"{base}/product") or "").strip()) if x) or None})
    return out


# The services a decoder sends its data to, by the host it connects to: the names they go by.
SHARED = {"feed1.adsbexchange.com": "ADSBexchange", "feed.adsbexchange.com": "ADSBexchange", "feed.adsb.fi": "adsb.fi",
          "feed.adsb.lol": "adsb.lol", "feed.airplanes.live": "airplanes.live", "feed.adsb.one": "adsb.one",
          "feed.planespotters.net": "Planespotters", "feed.theairtraffic.com": "TheAirTraffic", "feed.adsb.win": "adsb.win",
          "feed.mlat.uk": "MLAT UK", "feed.map.flights": "map.flights", "data.avdelphi.com": "AvDelphi",
          "feed.skydex.online": "Skydex", "feed.flyoverhead.com": "Fly Overhead", "feed.flyrealtraffic.com": "RealTraffic",
          "feed.adsbiq.com": "ADSBiq", "feed.planetrack.ai": "PlaneTrack", "feed.tryflightdeck.com": "FlightDeck",
          "feed.avioadsb.org": "AvioADSB", "skyfeed.hpradar.com": "HPRadar", "adsb.dataero.eu": "Dataero",
          "adsbitalia.it": "ADSB Italia", "dati.flyitalyadsb.com": "Fly Italy ADSB", "in.adsb.lol": "adsb.lol",
          "feed.radarplane.com": "RadarPlane", "feed.hpradar.com": "HPRadar"}
_resolved = {}                  # host -> (when, {addresses})


def _addresses(host, now):
    got = _resolved.get(host)
    if got and now - got[0] < 600:
        return got[1]
    try:
        ips = {ai[4][0] for ai in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)}
    except OSError:
        ips = got[1] if got else set()
    _resolved[host] = (now, ips)
    return ips


def _connections(text):
    """The remote (address, port) of each established connection in /proc/<pid>/net/tcp or tcp6."""
    import ipaddress
    out = set()
    for line in (text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) < 4 or parts[3] != "01":
            continue
        addr, _, port = parts[2].partition(":")
        try:
            raw = bytes.fromhex(addr)
            if len(raw) == 4:
                ip = ipaddress.IPv4Address(raw[::-1])
            else:
                ip = ipaddress.IPv6Address(b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4)))
                ip = ip.ipv4_mapped or ip
            out.add((str(ip), int(port, 16)))
        except ValueError:
            continue
    return out


def lan_address():
    """This machine's address on the home network ("192.168.1.23"), or None. Nothing is sent: a UDP
    socket "connected" to an outside address only says which of its addresses it would use."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        return ip if ip and not ip.startswith("127.") else None
    except OSError:
        return None


def sharing(read=_read, ls=_ls, now=time.time, resolve=None):
    """Every service the decoder sends its data to, and each MLAT server: [{"name", "host", "kind" ("feed"
    or "mlat"), "connected" (True, False, or None where its connections can't be seen)}], from the
    processes' own command lines (readsb's --net-connector, mlat-client's --server). None when no
    decoder is found. FlightAware and Flightradar24, which run their own clients, are the feeders'."""
    resolve = resolve or (lambda h: _addresses(h, now()))
    conns, sync = {}, {}
    for pid in ls("/proc") or []:
        if not pid.isdigit():
            continue
        cmd = (read(f"/proc/{pid}/cmdline") or "").split("\0")
        prog = os.path.basename(cmd[0]) if cmd and cmd[0] else ""
        targets = []
        if prog in ("readsb", "dump1090-fa", "dump1090"):
            for arg in cmd:
                if arg.startswith("--net-connector="):
                    host, _, rest = arg.split("=", 1)[1].partition(",")
                    port = rest.split(",")[0]
                    if host not in ("127.0.0.1", "localhost") and port.isdigit():
                        targets.append(("feed", host, int(port)))
        elif "mlat-client" in prog or (prog.startswith("python") and any("mlat-client" in a for a in cmd[:3])):
            for i, arg in enumerate(cmd):
                server = cmd[i + 1] if arg == "--server" and i + 1 < len(cmd) else arg[9:] if arg.startswith("--server=") else ""
                host, _, port = server.partition(":")
                if port.isdigit():
                    targets.append(("mlat", host, int(port)))
            sync[pid] = _mlat_sync(cmd, pid, read, now())
        if not targets:
            continue
        net = None
        for name in ("tcp", "tcp6"):
            text = read(f"/proc/{pid}/net/{name}")
            if text is not None:
                net = (net or set()) | _connections(text)
        for kind, host, port in targets:
            connected = None if net is None else any(p == port and ip in resolve(host) for ip, p in net)
            key = (kind, host)
            if key not in conns or connected:
                conns[key] = {"name": SHARED.get(host, host), "host": host, "kind": kind, "connected": connected}
                if kind == "mlat" and sync.get(pid):
                    conns[key].update(sync[pid])
    if not conns:
        return None
    return sorted(conns.values(), key=lambda s: (s["kind"] != "feed", s["name"].lower()))


AUTOGAIN_DIRS = ("/opt/adsb/ultrafeeder/globe_history/autogain", "/opt/adsb/ultrafeeder/autogain")
ENV_FILES = ("/opt/adsb/config/.env", "/opt/adsb/.env")


def gain_control(read=_read, ls=_ls):
    """Whether the ADS-B gain is set by the decoder itself: {"auto": True, False or None (can't be seen),
    "how": its words, "set": the setting as given}. From readsb's own command line (--gain auto, or its
    adaptive options), adsb.im's settings file (READSB_GAIN=autogain), or ultrafeeder's autogain state."""
    for pid in ls("/proc") or []:
        if not pid.isdigit():
            continue
        cmd = (read(f"/proc/{pid}/cmdline") or "").split("\0")
        if not cmd or os.path.basename(cmd[0]) not in ("readsb", "dump1090-fa", "dump1090"):
            continue
        gain = next((cmd[i + 1] if a == "--gain" and i + 1 < len(cmd) else a[7:] for i, a in enumerate(cmd)
                     if a == "--gain" or a.startswith("--gain=")), None)
        if any(a.startswith("--adaptive") for a in cmd) or (gain or "").lower().startswith("auto"):
            return {"auto": True, "how": "the decoder's adaptive gain", "set": gain}
        if gain in ("-10", "agc"):
            return {"auto": True, "how": "the stick's own AGC", "set": gain}
        break
    for path in ENV_FILES:
        m = re.search(r"^\s*(?:FEEDER_)?READSB_GAIN\s*=\s*['\"]?([^'\"\s#]+)", read(path) or "", re.M)
        if m:
            auto = m.group(1).lower().startswith("auto")
            return {"auto": auto, "how": "adsb.im's autogain" if auto else "a fixed gain in adsb.im", "set": m.group(1)}
    if any(ls(d) for d in AUTOGAIN_DIRS):
        return {"auto": True, "how": "adsb.im's autogain", "set": "autogain"}
    return {"auto": None, "how": None, "set": None}


def _mlat_sync(cmd, pid, read, now):
    """How an mlat-client is synced, from the file it writes with --stats-json (read through its process,
    where it runs in a container): {"peers": n, "synced": bool}, or None where it can't be read."""
    path = next((cmd[i + 1] if a == "--stats-json" and i + 1 < len(cmd) else a[13:] for i, a in enumerate(cmd)
                 if a == "--stats-json" or a.startswith("--stats-json=")), None)
    if not path:
        return None
    for where in (f"/proc/{pid}/root{path}", path):
        try:
            st = json.loads(read(where) or "")
        except ValueError:
            continue
        if not isinstance(st, dict) or (st.get("now") and now - st["now"] > 300):
            continue
        peers = st.get("peer_count")
        return {"peers": peers, "synced": bool(peers) and not st.get("bad_sync_timeout")}
    return None


ADSBIM_VERSION = ("/opt/adsb/adsb.im.version", "/opt/adsb/feeder-image.version")
ADSBIM_RELEASES = "https://api.github.com/repos/dirkhh/adsb-feeder-image/releases/latest"
_latest = [0, None]         # [when asked, adsb.im's newest release]: asked once a day


def _version(v):
    m = re.search(r"(\d+(?:\.\d+)+)", v or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def adsbim(read=_read, get=_get, now=time.time):
    """adsb.im's version here and its newest release: {"version", "latest", "update"}, or None if it isn't adsb.im."""
    version = next((v.strip() for v in (read(p) for p in ADSBIM_VERSION) if v and v.strip()), None)
    if not version:
        return None
    if now() - _latest[0] > 86400:
        _latest[0] = now()
        got = get(ADSBIM_RELEASES)
        if isinstance(got, dict) and got.get("tag_name"):
            _latest[1] = got["tag_name"]
    here, newest = _version(version), _version(_latest[1])
    return {"version": version, "latest": _latest[1], "update": bool(here and newest and newest > here)}


def facts(run=_run, read=_read, get=_get, disk=shutil.disk_usage, exists=os.path.exists, now=time.time, ls=_ls,
          which=shutil.which):
    """Everything the receiver's machine says about itself, read-only, in plain values."""
    f = {"format": FORMAT, "cloudwall": __version__, "code": paths.code_id(), "host": socket.gethostname(), "checked": now(),
         "lan": lan_address()}
    model = (read("/proc/device-tree/model") or "").replace("\0", "").strip()
    f["board"] = model or None
    osr = read("/etc/os-release") or ""
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', osr, re.M)
    f["os"] = m.group(1) if m else None
    f["image"] = ("adsb.im" if exists("/opt/adsb") or exists("/opt/adsb-feeder")
                  else "PiAware" if exists("/boot/piaware-config.txt") or exists("/boot/firmware/piaware-config.txt")
                  else "Pi24" if exists("/etc/fr24feed.ini") else None)
    up = (read("/proc/uptime") or "").split()
    f["uptime_s"] = float(up[0]) if up else None
    la = (read("/proc/loadavg") or "").split()
    f["load"] = [float(x) for x in la[:3]] if len(la) >= 3 else None
    f["cpus"] = os.cpu_count()
    mem = read("/proc/meminfo") or ""
    kb = {k: int(v) * 1024 for k, v in re.findall(r"^(MemTotal|MemAvailable):\s+(\d+)", mem, re.M)}
    f["memory"] = {"total": kb.get("MemTotal"), "available": kb.get("MemAvailable")} if kb else None
    try:
        u = disk("/")
        f["disk"] = {"total": u.total, "free": u.free}
    except OSError:
        f["disk"] = None
    # an SD card wearing out: the kernel's count of filesystem errors, and / turned read-only to save it
    # the system's own mounts (PID 1's): the station's service sees / read-only in its own sandbox
    # (ProtectSystem=strict), so its /proc/mounts would always say so; unreadable, it isn't judged
    roots = [line.split() for line in (read("/proc/1/mounts") or "").splitlines() if line.split()[1:2] == ["/"]]
    root = roots[-1] if roots else None         # the last mounted on / is the one in use
    f["root_readonly"] = "ro" in root[3].split(",") if root and len(root) > 3 else None
    errors = [read(f"/sys/fs/ext4/{d}/errors_count") for d in (ls("/sys/fs/ext4") or []) if d != "features"]
    counted = [int(e) for e in errors if e and e.strip().isdigit()]
    f["fs_errors"] = sum(counted) if counted else None

    # power and heat: vcgencmd where it answers, else the firmware's and the kernel's own files
    thr = run(["vcgencmd", "get_throttled"]) or read("/sys/devices/platform/soc/soc:firmware/get_throttled")
    m = re.search(r"(?:throttled=)?((?:0x)?[0-9a-fA-F]+)\s*$", (thr or "").strip())
    f["throttled"] = int(m.group(1), 16) if m else None          # always hexadecimal, with 0x or without
    temp = run(["vcgencmd", "measure_temp"])
    m = re.search(r"([\d.]+)", temp or "")
    if m:
        f["temp_c"] = float(m.group(1))
    else:
        t = (read("/sys/class/thermal/thermal_zone0/temp") or "").strip()
        f["temp_c"] = round(int(t) / 1000, 1) if t.isdigit() else None

    sync = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
    f["clock_synced"] = None if sync is None else sync.strip() == "yes"

    f["sdr"] = sticks(read, ls)
    if not f["sdr"]:                        # no sysfs to read (or nothing in it): lsusb, without serials
        usb = run(["lsusb"])
        if usb is not None:
            f["sdr"] = [{"id": m.group(1).lower(), "name": m.group(2).strip(), "serial": None}
                        for m in re.finditer(r"ID ([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\s*(.*)", usb) if m.group(1).lower() in SDR_IDS]
    # the VHF radio's programs, where installed (the station runs rtl_airband itself while the radio listens)
    f["radio"] = {name: bool(which(name)) for name in ("rtl_airband", "acarsdec", "dumpvdl2")}
    mods = read("/proc/modules")
    f["dvb_driver"] = None if mods is None else bool(re.search(r"^dvb_usb_rtl28xxu\b", mods, re.M))

    units = {}
    for name in UNITS:
        got = run(["systemctl", "show", "-p", "LoadState", "-p", "ActiveState", name])
        if not got:
            continue
        kv = dict(line.split("=", 1) for line in got.splitlines() if "=" in line)
        if kv.get("LoadState") == "loaded":
            units[name] = kv.get("ActiveState", "unknown")
    f["units"] = units
    ps = run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Status}}"])
    f["containers"] = None if ps is None else dict(l.split("\t", 1) for l in ps.splitlines() if "\t" in l)

    # the decoder's own data: is it there, and is it moving on?
    f["decoder"] = None
    for base in DECODER_URLS:
        ac = get(f"{base}/aircraft.json")
        if isinstance(ac, dict) and "now" in ac:
            st = get(f"{base}/stats.json") or {}
            f["decoder"] = _decoder(base, ac, st)
            break
    if f["decoder"] is None:
        for folder in DECODER_FILES:
            text = read(f"{folder}/aircraft.json")
            if text:
                try:
                    ac = json.loads(text)
                    st = json.loads(read(f"{folder}/stats.json") or "{}")
                    f["decoder"] = _decoder(folder, ac, st)
                    break
                except ValueError:
                    continue

    # the feeders: FlightAware's piaware, and Flightradar24's fr24feed (a package or adsb.im's container)
    feeders = {}
    pa = read("/run/piaware/status.json")
    if pa:
        try:
            pj = json.loads(pa)
            adept = pj.get("adept") or {}
            feeders["flightaware"] = {"connected": adept.get("status") == "green", "detail": adept.get("message") or ""}
        except ValueError:
            pass
    fr = get("http://127.0.0.1:8754/monitor.json")
    if isinstance(fr, dict) and fr:
        feeders["flightradar24"] = {"connected": str(fr.get("feed_status", "")).lower() == "connected",
                                    "detail": " ".join(str(x) for x in (fr.get("feed_status"), fr.get("feed_alias")) if x)}
    f["feeders"] = feeders
    f["sharing"] = sharing(read, ls)
    f["gain_control"] = gain_control(read, ls)
    f["adsbim"] = adsbim(read, get, now) if f.get("image") == "adsb.im" else None
    return f


def _decoder(where, ac, st):
    last = st.get("last1min") or {}
    local = (st.get("last15min") or {}).get("local") or {}
    done, dropped = local.get("samples_processed") or 0, (local.get("samples_dropped") or 0) + (local.get("samples_lost") or 0)
    craft = ac.get("aircraft") or []
    return {"where": where, "now": ac.get("now"), "aircraft": len(craft),
            "with_pos": sum(1 for a in craft if "lat" in a),
            # placed by MLAT (timing at several receivers): the sign MLAT works, whichever service it is with
            "mlat": sum(1 for a in craft if "lat" in a and (a.get("type") == "mlat" or "lat" in (a.get("mlat") or []))),
            "messages": ac.get("messages"), "messages_min": last.get("messages"),
            "gain_db": st.get("gain_db"),
            # samples the machine couldn't keep up with (USB or CPU), the last 15 minutes
            "dropped_pct": round(100 * dropped / (done + dropped), 2) if done + dropped else None}


# -- what it means ---------------------------------------------------------------------------------------

def is_receiver(f):
    """Does this machine look like a receiver: a stick, a decoder, a feeder, or a receiver's image?"""
    return bool(f and (f.get("sdr") or f.get("decoder") or f.get("feeders") or f.get("image")
                       or any(UNITS.get(n) in ("decoder", "FlightAware feeder", "Flightradar24 feeder") for n in f.get("units") or {})))


def adsb(f, jobs=None):
    """Is this machine meant to decode ADS-B: a stick given to it, a decoder installed, or an ADS-B
    receiver's image? (A Pi with only the VHF radio isn't.)"""
    return bool("adsb" in (jobs or {}).values() or f.get("image")
                or any(UNITS.get(n) == "decoder" for n in f.get("units") or {}))


def findings(f, now=None, jobs=None, radio=None, wall_code=None, skew=None):
    """Health findings from a receiver's facts (part "receiver"): a problem for each thing wrong,
    named from the catalogue, and a line for each thing checked and found well. `jobs`: what each
    of its sticks is for, where the wall says (a machine for the radio alone needs no decoder);
    `radio`: what the station said of its radio (app/station.py's apply); `wall_code`: the code the
    wall runs (core/paths.code_id), which a station's should match; `skew`: seconds its clock is ahead
    of the wall's (behind: negative)."""
    if not f:
        return []
    now = now or f.get("checked") or time.time()
    out = []
    host = f.get("host") or "the receiver"
    thr = f.get("throttled")
    if thr is not None:
        if thr & 0x1:
            out.append(health.trouble("receiver.undervoltage", f"{host}: under-voltage now (get_throttled={thr:#x})", state=health.FAIL))
        elif thr & 0x10000:
            out.append(health.trouble("receiver.undervoltage", f"{host}: under-voltage has happened since it started (get_throttled={thr:#x})"))
        else:
            out.append(health.ok("receiver", "power supply: no under-voltage since it started"))
        if thr & 0x4:
            out.append(health.trouble("receiver.throttled", f"{host} is slowing itself down now (heat or power)"))
    t = f.get("temp_c")
    if t is not None:
        out.append(health.trouble("receiver.hot", f"{host} is at {t:.0f} °C") if t >= 80 else health.ok("receiver", f"temperature {t:.0f} °C"))
    if skew is not None and abs(skew) > SKEW_S:
        out.append(health.trouble("receiver.clock-off", f"{host}'s clock is {_span(abs(skew))} "
                                  + ("ahead of" if skew > 0 else "behind") + " the wall's"))
    if f.get("clock_synced") is False:
        out.append(health.trouble("receiver.clock", f"{host}'s clock isn't synchronised"))
    elif f.get("clock_synced"):
        out.append(health.ok("receiver", "clock synchronised"))
    d = f.get("disk")
    if d and d.get("total"):
        used = 100 * (1 - d["free"] / d["total"])
        if used >= 90:
            out.append(health.trouble("receiver.disk", f"{host}'s SD card is {used:.0f}% full",
                                      state=health.FAIL if used >= 97 else health.WARN))
        else:
            out.append(health.ok("receiver", f"SD card {used:.0f}% used"))
    if f.get("root_readonly") or f.get("fs_errors"):
        out.append(health.trouble("receiver.sd-failing", f"{host}: " + ("its SD card was turned read-only" if f.get("root_readonly")
                                  else f"{f['fs_errors']} filesystem errors on its SD card"),
                                  state=health.FAIL if f.get("root_readonly") else health.WARN))
    sdr = f.get("sdr")
    if sdr is not None:
        if not sdr:
            out.append(health.trouble("receiver.no-sdr", f"no USB receiver stick on {host}"))
        else:
            out.append(health.ok("receiver", "USB stick: " + ", ".join(str(s.get("name") or s.get("serial") or s.get("id") or "?") for s in sdr)))
        serials = [s.get("serial") for s in sdr if s.get("serial")]
        here = {s.get("serial") or s.get("id") for s in sdr}
        for key, job in (jobs or {}).items() if sdr else ():
            if job in ("adsb", "vhf") and key not in here:
                out.append(health.trouble("receiver.stick-missing", f"{host}: the stick given to "
                                          + ("ADS-B" if job == "adsb" else "the VHF radio") + f" ({key}) isn't plugged in"))
        twice = sorted({x for x in serials if serials.count(x) > 1})
        if twice:
            out.append(health.trouble("receiver.same-serial", f"{host}: {len(serials)} sticks, serial {', '.join(twice)} more than once"))
    if f.get("dvb_driver"):
        out.append(health.trouble("receiver.dvb-driver"))
    units = f.get("units") or {}
    dec = f.get("decoder")
    # a unit that failed; or, with no decoder answering, a decoder's unit that isn't running (one left
    # installed but stopped, when another answers, is no problem)
    failed = [n for n, s in units.items() if s == "failed" or (dec is None and s != "active" and UNITS.get(n) == "decoder")]
    if failed:
        out.append(health.trouble("receiver.service-failed", f"{host}: " + ", ".join(f"{n} ({UNITS.get(n, '')}) is {units[n]}" for n in failed)))
    if dec is None and adsb(f, jobs):
        out.append(health.trouble("receiver.no-decoder", f"{host}: no decoder's data found"))
    elif dec:
        age = now - dec["now"] if dec.get("now") else None
        if age is not None and age > 60:
            out.append(health.trouble("receiver.decoder-stuck", f"{host}: the decoder's data is {age / 60:.0f} min old"))
        else:
            out.append(health.ok("receiver", f"decoder answering: {dec['aircraft']} aircraft, {dec['with_pos']} with a position"))
        if (dec.get("dropped_pct") or 0) >= DROPPED_PCT:
            out.append(health.trouble("receiver.dropping", f"{host}: {dec['dropped_pct']:.1f}% of what the stick heard was dropped in the last 15 minutes"))
    for name, fd in (f.get("feeders") or {}).items():
        label = {"flightaware": "FlightAware", "flightradar24": "Flightradar24"}.get(name, name)
        out.append(health.ok("receiver", f"{label}: connected") if fd.get("connected")
                   else health.trouble("receiver.feeder-down", f"{label} isn't connected: {fd.get('detail') or 'no connection'}"))
    tun = units.get("adsb-tunnel")
    if tun and tun != "active":
        out.append(health.trouble("tunnel.down", f"adsb-tunnel.service on {host} is {tun}"))
    out += radio_findings(radio, host)
    if wall_code and f.get("code") != wall_code:
        out.append(health.trouble("receiver.other-code", f"{host} runs CloudWall {f.get('code') or 'from before this was reported'}; the wall runs {wall_code}"))
    return out


DROPPED_PCT = 1      # of the stick's samples not kept up with: reception is patchy before it looks it
SKEW_S = 90           # a station's clock this far off the wall's stamps its calls at the wrong time
STALLED_S = 180      # rtl_airband writes its levels every few seconds: this long without, it has hung
BUSY = ("usb_claim_interface", "resource busy", "failed to open rtlsdr", "device or resource busy", "unable to open")


def radio_findings(r, host="the station"):
    """What a station said of its radio, as findings: only while it is set to listen."""
    if not r or r.get("state") in (None, "off") or "running" not in r:
        return []
    said = " ".join(r.get("log") or []).lower()
    if not r.get("installed"):
        return [health.trouble("radio.not-installed", f"{host}: rtl_airband not found")]
    if not r.get("running") and re.search(r"async read failed|all receivers failed", said):
        return [health.trouble("radio.stick-gone", f"{host}: the radio's stick stopped answering")]
    if not r.get("running") and re.search(r"serial number \S+ not found|no supported devices", said):
        line = next(l for l in reversed(r["log"]) if re.search(r"not found|no supported devices", l.lower()))
        return [health.trouble("radio.stick-not-found", f"{host}: {line}")]
    if not r.get("running") and any(b in said for b in BUSY):
        return [health.trouble("radio.stick-busy", f"{host}: {next(l for l in reversed(r['log']) if any(b in l.lower() for b in BUSY))}")]
    if not r.get("running") and r.get("stops"):
        last = (r.get("log") or ["it said nothing"])[-1]
        return [health.trouble("radio.failing", f"{host}: stopped {r['stops']} times; last said: {last}")]
    out = []
    if r.get("running") and (r.get("levels_age") or 0) > STALLED_S:
        out.append(health.trouble("radio.stalled", f"{host}: rtl_airband runs, but last said how its channels are {r['levels_age'] // 60} min ago"))
    if (r.get("waiting") or 0) >= 20:
        out.append(health.trouble("radio.not-sending", f"{host}: {r['waiting']} calls waiting to be sent"))
    if r.get("running"):
        out.append(health.ok("receiver", f"radio listening: {r.get('calls') or 0} calls heard since it started"))
    return out


def _span(s):
    return f"{s:.0f} s" if s < 120 else f"{s / 60:.0f} min" if s < 7200 else f"{s / 3600:.1f} h" if s < 172800 else f"{s / 86400:.0f} days"
