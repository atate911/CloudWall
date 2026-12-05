"""`cloudwall --private-link [also|only|new|show|off|url]`: makes a key, writes it into the config
file, restarts the service and prints the links. What the key does to requests is serve/access.py's.
"""
import os
import socket
import subprocess

from ..core import config, keys

def write_key(path, key):
    """Set (or, with key "", clear) `[server] key` in the config file at `path`."""
    config.write_setting(path, "server", "key", key)


def lan_address():
    """This machine's home-network address (nothing is sent: a UDP socket only picks its route),
    or its name when it has none."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return socket.gethostname()


def links(key, host, port, address=""):
    """The addresses to open, as [(what, address)]: at its name on the internet when it has one,
    and on the network it listens on unless that is this machine alone."""
    k = f"/k/{key}" if key else ""
    out = []
    if address:
        out += [("Anywhere (a phone, a car's browser)", f"https://{address}{k}/"),
                ("A wall panel", f"https://{address}{k}/kiosk")]
    if host not in ("127.0.0.1", "::1", "localhost"):
        here = lan_address() if host in ("0.0.0.0", "::", "") else host
        out += [("On the home network (a PC, a phone)", f"http://{here}:{port}{k}/"),
                ("The wall panel", f"http://{here}:{port}{k}/kiosk")]
    if not address:
        out.append(("From outside the house", f"https://<your address>{k}/  (through your tunnel or reverse proxy)"))
    return out


def restart_service():
    """True when restarted, False when it isn't a service (or this user isn't root), None when
    systemd isn't there to ask."""
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    try:
        if not os.path.exists("/etc/systemd/system/cloudwall.service") or os.geteuid() != 0:
            return False
        return subprocess.run(["systemctl", "restart", "cloudwall"], timeout=30, **quiet).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None


def spare_from_caddy():
    """Let the link past Caddy's password, when Caddy has one here and this is root. Says what came of it."""
    from . import repair
    from .survey import Machine
    from .system import System
    if not os.path.exists("/etc/caddy/Caddyfile"):
        return None
    if os.geteuid() != 0:
        return "Caddy is here: run this with sudo so that it lets the link past Caddy's password too."
    try:
        said = repair.caddy_link(System(say=lambda *a: None), Machine())
    except RuntimeError as e:
        return f"Caddy still asks for its password at the link: {e}"
    if said:
        return said
    return found_in_caddy()


def found_in_caddy():
    """What Caddy's files say about the link, when nothing in them was changed."""
    from . import caddy
    from . import install as inst
    from .survey import Machine, wall_server
    port = (wall_server(Machine()) or config.DEFAULTS["server"])["port"]
    texts = [t for t in (Machine().read(p) for p in (inst.CADDYFILE, inst.CADDY_SITE)) if t]
    if not any(caddy.sites(t, port) for t in texts):
        return (f"No site in {inst.CADDYFILE} hands requests to port {port}, so Caddy was left as it is. If Caddy asks "
                "for a password at the link, let addresses under /k/ past it by hand (the README's private link section says how).")
    if any(caddy.has_password(t, port) for t in texts):
        return "Caddy already lets the private link past its password."
    if any(caddy.guarded(t, port) for t in texts):
        return ("Caddy keeps strangers from CloudWall with something other than a password (basic_auth), so it was "
                "left as it is: let addresses under /k/ past that by hand.")
    return None


def private_link(path, what):
    """what: "", also, only, new, show, off, or url (prints only the panel's local address; deploy/kiosk.sh asks for it)."""
    try:
        cfg = config.load(path)
    except ValueError as e:
        raise SystemExit(f"cloudwall: {config.find(path)}: {e}")
    s = cfg["server"]
    key, port, host, only = s["key"], s["port"], s["host"], s["link_only"]
    if what == "url":
        print(f"http://localhost:{port}" + (f"/k/{key}" if key else ""))
        return
    file = config.find(path)
    changed = []
    if what in ("new", "off") or (what in ("", "also", "only") and not key):
        if file is None:                         # start one from the example
            file, _ = config.init(path)
        key = keys.new_key() if what != "off" else ""
        changed.append(("key", key))
    if what in ("also", "only") and only != (what == "only"):
        only = what == "only"
        changed.append(("link_only", only))
    for name, value in changed:
        try:
            config.write_setting(file, "server", name, value)
        except (OSError, ValueError) as e:
            raise SystemExit(f"cloudwall: {e}")
    if any(name == "key" for name, _ in changed):
        print(f"{'Private link made' if key else 'Private link taken away'}: [server] key in {file} "
              f"{'set to ' + key if key else 'cleared'}.")
    if any(name == "link_only" for name, _ in changed):
        print(f"[server] link_only in {file} set to {'true' if only else 'false'}.")
    said = spare_from_caddy() if what == "also" else None
    if said:
        print(said)
    if changed:
        restarted = restart_service()
        print("CloudWall's service restarted, so it takes effect now." if restarted
              else "Restart CloudWall (sudo systemctl restart cloudwall) for it to take effect." if restarted is False
              else "Restart CloudWall for it to take effect.")
        if key and what == "new":
            print("Any link made before stops working: open the new one on each screen.")
    if not key:
        print("\nCloudWall is open to whoever can reach it, as on a home network:")
    elif only:
        print(f"\nCloudWall answers only under /k/{key}/. Open these once on each screen and keep them as a\n"
              "bookmark or favourite (the key works typed with or without its hyphens):")
    else:
        print(f"\nCloudWall answers under /k/{key}/ with no password, and at its other addresses as before\n"
              "(behind Caddy's password). Open these once on each screen and keep them as a bookmark or\n"
              "favourite (the key works typed with or without its hyphens):")
    for label, url in links(key, host, port, s["address"]):
        if key or not label.startswith("From outside"):
            print(f"  {label + ':':<38} {url}")
    if key and s["address"]:
        print(f"\nA wall panel elsewhere (a Raspberry Pi at home): on it, run\n"
              f"  sudo cloudwall install --role panel --wall https://{s['address']}/k/{key}")
    elif key:
        print("\nThe wall panel started by deploy/kiosk.sh finds the key by itself.")
