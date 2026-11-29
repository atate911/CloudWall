"""`sudo cloudwall install --role wall|station|panel`: idempotent set-up; changes only what isn't so already.

Code goes in /opt/cloudwall/releases/<version>-<id>/, with /opt/cloudwall/current a symlink to the
release in use. A wall serves the screens (cloudwall.service); a station is a receiver's own
CloudWall reporting it to the wall (cloudwall-station.service, app/station.py); a panel is a screen.
A machine may be more than one. Each role (ROLES) is a list of steps on a System (system.py), so
tests can run it against a folder instead of a machine.
"""
import os
import shutil
import sys
from pathlib import Path

from .. import __version__
from ..core import config, keys, paths, schema
from .system import System, tree_hash

OPT = "/opt/cloudwall"
ETC = "/etc/cloudwall"
VAR = "/var/lib/cloudwall"
CACHE = "/var/cache/cloudwall"
HELPER_VAR = "/var/lib/cloudwall-helper"    # root's own (operate/helper.py)
CONFIG = f"{ETC}/config.toml"
PANEL_CONF = f"{ETC}/panel.conf"
BIN = "/usr/local/bin/cloudwall"
KIOSK_BIN = "/usr/local/bin/cloudwall-kiosk"
UNIT = "/etc/systemd/system/cloudwall.service"
STATION_UNIT = "/etc/systemd/system/cloudwall-station.service"
CADDY_SITE = "/etc/caddy/cloudwall.caddy"
CADDYFILE = "/etc/caddy/Caddyfile"
USER = "cloudwall"
PYTHON = "/usr/bin/python3"
KEEP_RELEASES = 3

ENV = {"PYTHONPATH": f"{OPT}/current", "CLOUDWALL_CONFIG": CONFIG, "CLOUDWALL_DATA": VAR,
       "CLOUDWALL_CACHE": CACHE, "PYTHONDONTWRITEBYTECODE": "1"}

UNIT_TEXT = f"""# Written by `cloudwall install`: changes here are replaced on the next install.
[Unit]
Description=CloudWall flight board (wall)
After=network-online.target
Wants=network-online.target
# never stop trying: a wall that gave up would need someone at a keyboard
StartLimitIntervalSec=0

[Service]
# notify: CloudWall says when it is answering, its status line (`systemctl status cloudwall` shows a
# problem that stops it working) and a watchdog ping every 30 s while it works: if it hangs, systemd
# restarts it within two minutes rather than leave a frozen board
Type=notify
NotifyAccess=main
WatchdogSec=120
TimeoutStartSec=180
User={USER}
Group={USER}
{chr(10).join(f"Environment={k}={v}" for k, v in ENV.items())}
WorkingDirectory={VAR}
ExecStart={PYTHON} -m cloudwall
Restart=always
RestartSec=5
UMask=0027
# what it may touch: its own folders, and its settings (which Setup rewrites)
ProtectSystem=strict
ReadWritePaths={VAR} {CACHE} {ETC} -{HELPER_VAR}/requests
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=yes
RestrictRealtime=yes
LockPersonality=yes
SystemCallArchitectures=native
MemoryMax=1G

[Install]
WantedBy=multi-user.target
"""

COMMAND_TEXT = f"""#!/bin/sh
# Written by `cloudwall install`: the cloudwall command, run with the installed code and settings.
{chr(10).join(f"export {k}={v}" for k, v in ENV.items())}
exec {PYTHON} -m cloudwall "$@"
"""

KIOSK_TEXT = f"""#!/bin/sh
# Written by `cloudwall install --role panel`: CloudWall full-screen on this machine's display,
# started from the desktop's autostart. The address it opens is in {PANEL_CONF}.
. {PANEL_CONF}
URL=${{CLOUDWALL_URL:-http://localhost:5050}}
until curl -sf "$URL/api/state" >/dev/null; do sleep 2; done
BROWSER=$(command -v chromium || command -v chromium-browser)
exec "$BROWSER" --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble \\
  --overscroll-history-navigation=0 --disable-pinch --autoplay-policy=no-user-gesture-required "$URL/kiosk"
"""


def station_unit_text(groups):
    return f"""# Written by `cloudwall install --role station`: changes here are replaced on the next install.
[Unit]
Description=CloudWall station (this receiver's state, for the wall)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=notify
NotifyAccess=main
User={USER}
Group={USER}
# video: the Pi's firmware (vcgencmd), for its power supply and temperature; plugdev: the USB sticks,
# for the rtl_airband it runs for the radio
{"SupplementaryGroups=" + " ".join(groups) if groups else "# (no video or plugdev group here)"}
ExecStart={BIN} station
Restart=always
RestartSec=10
# restarted if its reporting stops turning (it tells systemd every 30 s while it does)
WatchdogSec=300
# it changes nothing on the system: only its own folder (the radio's config and calls) may be written;
# it answers on 127.0.0.1 only, and reports to its wall over HTTPS
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths={VAR}
# /run/cloudwall-station: rtl_airband's levels, written every few seconds, kept off the SD card
RuntimeDirectory=cloudwall-station
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
# AF_NETLINK: the USB library rtl_airband uses finds the sticks through it, and sees none without it
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK

[Install]
WantedBy=multi-user.target
"""


def caddy_site(name, port):
    return (f"# Written by `cloudwall install --public {name}`: CloudWall on the internet, over HTTPS.\n"
            f"{name} {{\n\tencode gzip\n\treverse_proxy 127.0.0.1:{port}\n}}\n")


class Options:
    def __init__(self, role="wall", public=None, wall_url=None, desktop_user=None, source=None, start=True):
        self.role = role
        self.public = public                # (wall) a name on the internet: Caddy in front
        self.wall_url = wall_url            # (panel) the wall it shows
        self.desktop_user = desktop_user
        self.source = Path(source or paths.PACKAGE)
        self.start = start                  # start (or restart) the service when done


# -- the wall --

def check_python(system):
    """The service runs PYTHON: it must be 3.11 or later (tomllib)."""
    got = system.ask([PYTHON, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"])
    if got is None:                          # not the real machine: the running Python stands in
        version = sys.version_info[:2]
    elif got.returncode != 0:
        raise SystemExit(f"cloudwall install: {PYTHON} isn't there: install Python 3.11 or later (apt install python3)")
    else:
        version = tuple(int(x) for x in got.stdout.strip().split("."))
    if version < (3, 11):
        raise SystemExit(f"cloudwall install: {PYTHON} is Python {version[0]}.{version[1]}; CloudWall needs 3.11 or later")


def put_release(system, source):
    """Copy the code to its release folder, switch `current` to it, prune old releases. True if
    the code in use changed."""
    rid = f"{__version__}-{tree_hash(source)[:10]}"
    folder = f"{OPT}/releases/{rid}"
    if not system.exists(f"{folder}/cloudwall/__init__.py"):
        # copied as .part and renamed when whole: a copy cut short is never taken for a release
        system.remove(f"{folder}.part")
        system.copy_tree(source, f"{folder}.part/cloudwall")
        system.run([PYTHON, "-m", "compileall", "-q", system.path(f"{folder}.part").as_posix()], check=False, quiet=True)
        system.remove(folder)
        system.rename(f"{folder}.part", folder)
    link = system.path(f"{OPT}/current")
    before = os.readlink(link) if link.is_symlink() else None
    changed = system.symlink(f"releases/{rid}", f"{OPT}/current")     # relative: right under any root
    if changed and before:                     # what `cloudwall rollback` goes back to
        system.write(f"{OPT}/previous", before + "\n")
    releases = sorted(system.path(f"{OPT}/releases").iterdir(), key=lambda p: p.stat().st_mtime) \
        if system.path(f"{OPT}/releases").is_dir() else []
    kept = system.path(f"{OPT}/previous")          # never pruned: rollback's way back
    keep = {rid, Path(before).name if before else None,
            Path(kept.read_text().strip()).name if kept.is_file() else None}
    for old in [r for r in releases if r.name not in keep][:-(KEEP_RELEASES - 2) or None]:
        system.remove(f"{OPT}/releases/{old.name}")
    return changed


def rollback(system):
    """Back to the release in use before the last update. Returns the release now in use."""
    previous = (system.read(f"{OPT}/previous") or "").strip()
    if not previous or not system.exists(f"{OPT}/{previous}/cloudwall/__init__.py"):
        raise SystemExit("cloudwall rollback: there is no earlier release kept to go back to")
    link = system.path(f"{OPT}/current")
    now = os.readlink(link) if link.is_symlink() else None
    system.symlink(previous, f"{OPT}/current")
    if now:
        system.write(f"{OPT}/previous", now + "\n")
    for unit, name in ((UNIT, "cloudwall"), (STATION_UNIT, "cloudwall-station")):
        if system.exists(unit):
            system.run(["systemctl", "restart", name])
    return previous


def put_config(system):
    """The settings file: started from the example when there is none; never overwritten."""
    if not system.exists(CONFIG):
        system.write(CONFIG, schema.starter(), mode=0o640, owner=USER, group=USER)
    else:
        system.chown(CONFIG, USER, USER)
        system._mode(CONFIG, 0o640)


def make_public(system, name, port):
    """CloudWall on the internet at `name`, through Caddy: a site file imported by the Caddyfile,
    CloudWall listening only for Caddy, and a private link."""
    # Caddy first, settings after: a CloudWall listening only for a Caddy that isn't there is unreachable
    if system.real and not shutil.which("caddy"):
        raise SystemExit("cloudwall install: --public needs Caddy, and there is no `caddy` on this machine. "
                         "Install it (https://caddyserver.com/docs/install), then run this again. Nothing was changed.")
    system.write(CADDY_SITE, caddy_site(name, port))
    line = f"import {CADDY_SITE}"
    current = system.read(CADDYFILE)
    if current is None:
        system.write(CADDYFILE, line + "\n")
    elif line not in current.splitlines():
        if not system.exists(CADDYFILE + ".before-cloudwall"):
            system.write(CADDYFILE + ".before-cloudwall", current)
        system.write(CADDYFILE, current.rstrip("\n") + f"\n\n{line}\n")
    got = system.ask(["caddy", "validate", "--config", CADDYFILE, "--adapter", "caddyfile"])
    if got is not None and got.returncode != 0:
        if current is not None and not system.dry_run:
            system.write(CADDYFILE, current)
        elif current is None:
            system.remove(CADDYFILE)
        system.remove(CADDY_SITE)
        raise SystemExit("cloudwall install: Caddy refused the new site, so the Caddyfile was put back as it was:\n"
                         + (got.stderr or got.stdout).strip()
                         + f"\n(If the Caddyfile already has a site for {name}, take that out first.)")
    cfg_path = system.path(CONFIG)
    cfg = config.load(cfg_path) if cfg_path.exists() else config.load(None)
    if not cfg["server"]["key"]:
        key = keys.new_key()
        system._did("make a private link (CloudWall on the internet needs one)")
        if not system.dry_run:
            config.write_setting(cfg_path, "server", "key", key)
    if cfg["server"]["host"] != "127.0.0.1":
        system._did("have CloudWall listen only for Caddy ([server] host = \"127.0.0.1\")")
        if not system.dry_run:
            config.write_setting(cfg_path, "server", "host", "127.0.0.1")
    if not system.dry_run:
        config.write_setting(cfg_path, "server", "address", name)
    system.run(["systemctl", "reload-or-restart", "caddy"], check=False)


def preflight(system, path=None, what=None):
    """Before restarting into new code: would the settings start with it? If not, exits saying
    what to change, leaving the running CloudWall running. path: a settings file other than the
    installed one."""
    from ..reference import placing
    path = Path(path) if path else system.path(CONFIG)
    if not path.exists():
        return
    try:
        cfg = config.load(path)
        placing.places(cfg)
    except Exception as e:
        what = what or "the new code is in place, but CloudWall wasn't restarted into it"
        raise SystemExit(f"cloudwall: {what}:\n"
                         f"  {path}: {e}\n"
                         f"Correct that (sudoedit {path}), then run the command again. The CloudWall running now "
                         f"carries on until then.")
    for p in cfg.get("_problems", []):
        system.say(f"note: {p}")


def start_service(system, restart=True):
    """Start (or restart) the service; exits with the end of its log if it didn't come up."""
    got = system.run(["systemctl", "restart" if restart else "start", "cloudwall"], check=False)
    if got.returncode == 0:
        return True
    log = system.ask(["journalctl", "-u", "cloudwall", "-n", "15", "--no-pager", "-o", "cat"])
    raise SystemExit("cloudwall: CloudWall's service didn't start. The end of its log:\n"
                     + "\n".join("  " + l for l in ((log.stdout if log else "") or "(no log)").strip().splitlines()[-15:])
                     + "\nFix what it says and run `sudo systemctl restart cloudwall`, or go back to the release "
                       "before: `sudo cloudwall rollback`. `cloudwall doctor` says more.")


def wall(system, opts):
    check_python(system)
    system.add_system_user(USER, VAR)
    system.mkdir(OPT, 0o755)
    system.mkdir(f"{OPT}/releases", 0o755)
    # 771: the service rewrites its settings, so the group may write; others may only pass through
    # (to a panel's panel.conf) and list nothing
    system.mkdir(ETC, 0o771, "root", USER)
    system.mkdir(VAR, 0o750, USER, USER)
    system.mkdir(f"{VAR}/backups", 0o750, USER, USER)
    system.mkdir(CACHE, 0o750, USER, USER)
    code = put_release(system, opts.source)
    put_config(system)
    system.write(BIN, COMMAND_TEXT, mode=0o755)
    unit = system.write(UNIT, UNIT_TEXT)
    from . import helper
    helper.install_units(system)
    if opts.public:
        port = config.load(system.path(CONFIG))["server"]["port"] if system.exists(CONFIG) else 5050
        make_public(system, opts.public, port)
    if unit:
        system.run(["systemctl", "daemon-reload"])
    enabled = system.ask(["systemctl", "is-enabled", "cloudwall"])
    if unit or (enabled is not None and enabled.stdout.strip() != "enabled"):
        system.run(["systemctl", "enable", "cloudwall"], check=False)
    # a restart is owed if something changed now, or on an earlier run that stopped before restarting
    owed = f"{OPT}/restart-owed"
    if code or unit or opts.public:
        system.write(owed, "the service has yet to restart into what `cloudwall install` put in place\n")
    if opts.start and system.exists(owed):
        preflight(system)
    if opts.start:
        if system.exists(owed):
            start_service(system)
            system.remove(owed)
        else:
            active = system.ask(["systemctl", "is-active", "cloudwall"])
            if active is not None and active.stdout.strip() != "active":
                start_service(system, restart=False)


def unwall(system, purge=False):
    from . import helper
    helper.remove_units(system)
    system.run(["systemctl", "disable", "--now", "cloudwall"], check=False)
    system.remove(UNIT)
    system.run(["systemctl", "daemon-reload"], check=False)
    system.remove(BIN)
    system.remove(OPT)
    if system.exists(CADDY_SITE):
        system.remove(CADDY_SITE)
        current = system.read(CADDYFILE) or ""
        kept = "\n".join(l for l in current.splitlines() if l.strip() != f"import {CADDY_SITE}")
        system.write(CADDYFILE, kept.rstrip("\n") + "\n")
        system.run(["systemctl", "reload-or-restart", "caddy"], check=False)
    if purge:
        for p in (ETC, VAR, CACHE):
            system.remove(p)
        if system.user_exists(USER):
            system.run(["userdel", USER], check=False)


# -- a station: on a receiver ----------------------------------------------------------------

def station(system, opts):
    """A receiver's own CloudWall: the code (as a wall has it), and cloudwall-station.service
    answering on 127.0.0.1:8095. Needs no settings."""
    check_python(system)
    system.add_system_user(USER, VAR)
    system.mkdir(OPT, 0o755)
    system.mkdir(f"{OPT}/releases", 0o755)
    system.mkdir(ETC, 0o771, "root", USER)            # station.toml, written by `cloudwall station join`
    system.mkdir(VAR, 0o750, USER, USER)              # the station's own folder: what it keeps between reports
    code = put_release(system, opts.source)
    system.write(BIN, COMMAND_TEXT, mode=0o755)
    groups = []
    for g in ("video", "plugdev"):
        got = system.ask(["getent", "group", g])
        if (got is not None and got.returncode == 0) or not system.real:
            groups.append(g)
    unit = system.write(STATION_UNIT, station_unit_text(groups))
    if unit:
        system.run(["systemctl", "daemon-reload"])
    enabled = system.ask(["systemctl", "is-enabled", "cloudwall-station"])
    if unit or (enabled is not None and enabled.stdout.strip() != "enabled"):
        system.run(["systemctl", "enable", "cloudwall-station"], check=False)
    if opts.start:
        active = system.ask(["systemctl", "is-active", "cloudwall-station"])
        if code or unit or (active is not None and active.stdout.strip() != "active"):
            got = system.run(["systemctl", "restart", "cloudwall-station"], check=False)
            if got.returncode != 0:
                log = system.ask(["journalctl", "-u", "cloudwall-station", "-n", "15", "--no-pager", "-o", "cat"])
                raise SystemExit("cloudwall: the station didn't start. The end of its log:\n"
                                 + "\n".join("  " + l for l in ((log.stdout if log else "") or "(no log)").strip().splitlines()[-15:]))
    if system.exists(f"{ETC}/station.toml"):
        system.say("The station is running, joined to its wall: it reports there within a minute. "
                   "`cloudwall station --check` says how this machine is.")
    else:
        system.say("The station is running: `cloudwall station --check` says how this machine is. To manage it from the "
                   "wall's control board, join it there: make a code on the board's Stations page, then "
                   "`sudo cloudwall station join <the wall's address> <code>`.")


def unstation(system, purge=False):
    system.run(["systemctl", "disable", "--now", "cloudwall-station"], check=False)
    system.remove(STATION_UNIT)
    system.run(["systemctl", "daemon-reload"], check=False)
    if not system.exists(UNIT):                 # no wall here either: the code and the command go too
        system.remove(BIN)
        system.remove(OPT)
        if purge and system.user_exists(USER):
            system.run(["userdel", USER], check=False)


# -- a panel ----------------------------------------------------------------------------------

def panel(system, opts):
    user = opts.desktop_user or os.environ.get("SUDO_USER")
    if not user or user == "root":
        raise SystemExit("cloudwall install --role panel: say whose desktop shows it: --desktop-user <name>")
    if system.real and system.ask(["id", "-u", user]).returncode != 0:
        raise SystemExit(f"cloudwall install --role panel: there is no user {user!r} on this machine")
    url = (opts.wall_url or "").rstrip("/")
    if not url:                                   # a wall on this machine, with its key
        cfg = config.load(system.path(CONFIG)) if system.exists(CONFIG) else config.load(None)
        url = f"http://localhost:{cfg['server']['port']}" + (f"/k/{cfg['server']['key']}" if cfg["server"]["key"] else "")
    system.mkdir(ETC, None if system.exists(ETC) else 0o771)
    # the address may carry the private link's key: readable by the desktop's user, not everyone
    system.write(PANEL_CONF, f"CLOUDWALL_URL='{url}'\n", mode=0o640, owner="root", group=user)
    system.write(KIOSK_BIN, KIOSK_TEXT, mode=0o755)
    home = Path(os.path.expanduser(f"~{user}")) if system.real else Path(f"/home/{user}")
    autostart = f"{home}/.config/labwc/autostart"
    for folder in (f"{home}/.config", f"{home}/.config/labwc"):      # the user's own, not root's
        if not system.exists(folder):
            system.mkdir(folder, 0o755, user, user)
    current = system.read(autostart) or ""
    if KIOSK_BIN not in current:
        system.write(autostart, current + ("" if current.endswith("\n") or not current else "\n") + f"{KIOSK_BIN} &\n",
                     mode=0o644, owner=user, group=user)
    system.say(f"The panel opens {url}/kiosk when {user} next logs in to the desktop.")


def unpanel(system, desktop_user=None):
    system.remove(KIOSK_BIN)
    system.remove(PANEL_CONF)
    user = desktop_user or os.environ.get("SUDO_USER")
    if user:
        home = Path(system.ask(["getent", "passwd", user]).stdout.split(":")[5]) if system.real else Path(f"/home/{user}")
        autostart = f"{home}/.config/labwc/autostart"
        current = system.read(autostart)
        if current and KIOSK_BIN in current:
            system.write(autostart, "".join(l for l in current.splitlines(True) if KIOSK_BIN not in l))


ROLES = {"wall": (wall, unwall), "station": (station, unstation), "panel": (panel, unpanel)}


def install(opts, system=None):
    system = system or System()
    if system.real and os.geteuid() != 0 and not system.dry_run:
        raise SystemExit("cloudwall install changes the system: run it with sudo")
    ROLES[opts.role][0](system, opts)
    return system


def uninstall(role, purge=False, desktop_user=None, system=None):
    system = system or System()
    if system.real and os.geteuid() != 0 and not system.dry_run:
        raise SystemExit("cloudwall uninstall changes the system: run it with sudo")
    if role == "panel":
        unpanel(system, desktop_user)
    elif role == "station":
        unstation(system, purge)
    else:
        unwall(system, purge)
    return system
