"""The repairs CloudWall knows, by name (troubles.CATALOGUE names them), for `cloudwall doctor --fix`.

A repair only puts things back as CloudWall would have set them up. Nothing is deleted that can't
be downloaded again; anything that would change what someone else relies on is left to the owner.
"""
import os
from pathlib import Path

from ..core import config
from . import caddy
from . import install as inst
from .survey import installs, wall_server

TUNNEL_KEEPALIVE = "/etc/ssh/sshd_config.d/cloudwall-tunnel.conf"
TUNNEL_KEEPALIVE_TEXT = """# Written by `cloudwall doctor --fix`: check the receiver's tunnel is alive every 30 s, so a dropped
# one lets go of its port within 90 s and the receiver can connect again.
Match User adsbtunnel
    ClientAliveInterval 30
    ClientAliveCountMax 3
"""


def chmod_config(system, machine):
    done = []
    for i in installs(machine):
        cfg = i.get("config")
        if not cfg:
            continue
        for p in (cfg, f"{cfg}.good", f"{cfg}.before"):
            path = system.path(p)
            if path.exists() and path.stat().st_mode & 0o004:
                system._mode(p, path.stat().st_mode & 0o770)
                done.append(p)
    return f"made {', '.join(done)} unreadable by other accounts" if done else None


def fix_ownership(system, machine):
    if not system.real:
        return None
    system.run(["chown", "-R", f"{inst.USER}:{inst.USER}", inst.VAR, inst.CACHE])
    if system.exists(inst.CONFIG):
        system.chown(inst.CONFIG, inst.USER, inst.USER)
    return f"gave {inst.VAR}, {inst.CACHE} and the settings back to {inst.USER}"


def trim_cache(system, machine):
    from ..gather import tiles
    try:
        cfg = config.load(None)
    except Exception:                  # a broken settings file: trim anyway
        import copy
        cfg = copy.deepcopy(config.DEFAULTS)
    done = []
    for folder in {Path(inst.CACHE) / "tiles", config.cache_dir(cfg, str(config.default_db_path())) / "tiles"}:
        path = system.path(str(folder))
        if path.is_dir():
            removed, kept = tiles.sweep(path, cfg["map"]["cache_mb"] * 1e6 * 0.5 or 500e6)
            done.append(f"{folder}: {removed} files removed, {kept / 1e6:.0f} MB kept")
    return "; ".join(done) or None


def restart_service(system, machine):
    system.run(["systemctl", "restart", "cloudwall"])
    return "restarted cloudwall.service"


def enable_service(system, machine):
    system.run(["systemctl", "enable", "cloudwall"])
    return "cloudwall.service now starts at boot"


def tunnel_keepalive(system, machine):
    if system.write(TUNNEL_KEEPALIVE, TUNNEL_KEEPALIVE_TEXT, mode=0o644):
        got = system.ask(["sshd", "-t"])
        if got is not None and got.returncode != 0:          # never leave SSH unable to restart
            system.remove(TUNNEL_KEEPALIVE)
            raise RuntimeError("sshd refused the keepalive, so it was taken out again: " + (got.stderr or "").strip())
        system.run(["systemctl", "reload", "ssh"], check=False)
        return f"added a keepalive for the tunnel's account ({TUNNEL_KEEPALIVE})"
    return None


def caddy_link(system, machine):
    """Spare the private link from Caddy's password: CloudWall judges the key under /k/ itself."""
    port = (wall_server(machine) or config.DEFAULTS["server"])["port"]
    changed = []
    for p in (inst.CADDYFILE, inst.CADDY_SITE):
        text = system.read(p)
        if text is None:
            continue
        try:
            new = caddy.let_link_past(text, port)
        except ValueError as e:
            raise RuntimeError(f"{e}, so it was left as it is: make the change by hand (cloudwall doctor says how)") from None
        if new != text:
            st = system.path(p).stat()
            system.write(f"{p}.before-link", text, mode=st.st_mode & 0o777)
            system.write(p, new, mode=st.st_mode & 0o777)
            if system.real and not system.dry_run:            # Caddy may read it as its group
                os.chown(system.path(p), st.st_uid, st.st_gid)
            changed.append((p, text, st))
    if not changed:
        return None
    got = system.ask(["caddy", "validate", "--config", inst.CADDYFILE, "--adapter", "caddyfile"])
    if got is not None and got.returncode != 0:
        for p, text, st in changed:                            # never leave Caddy unable to reload
            system.write(p, text, mode=st.st_mode & 0o777)
            if system.real and not system.dry_run:
                os.chown(system.path(p), st.st_uid, st.st_gid)
        raise RuntimeError("Caddy refused the change, so the Caddyfile was put back as it was: " + (got.stderr or got.stdout).strip())
    reloaded = system.run(["systemctl", "reload", "caddy"], check=False)
    files = f"{', '.join(p for p, _, _ in changed)}; as it was: .before-link"
    if reloaded.returncode != 0:
        return (f"the Caddyfile now lets the private link past its password ({files}), but Caddy didn't reload: "
                f"run `sudo systemctl reload caddy` (it said: {(reloaded.stderr or reloaded.stdout or '').strip() or 'nothing'})")
    return f"Caddy lets the private link past its password now, and asks for it everywhere else ({files})"


def reopen_store(system, machine):
    return None                     # the running CloudWall's own repair (app/watch.py)


# name -> (what it does, needs root, function(system, machine) -> what was done or None)
REPAIRS = {
    "chmod-config": ("make the settings unreadable by other accounts", False, chmod_config),
    "fix-ownership": ("give CloudWall's files back to its service's user", True, fix_ownership),
    "trim-cache": ("trim the map tile cache", False, trim_cache),
    "restart-service": ("restart the CloudWall service", True, restart_service),
    "enable-service": ("start the CloudWall service at boot", True, enable_service),
    "tunnel-keepalive": ("add a keepalive for the receiver's tunnel to this server's SSH", True, tunnel_keepalive),
    "caddy-link": ("let the private link past Caddy's password", True, caddy_link),
    "reopen-store": ("reopen a logbook file that can't be written", False, reopen_store),
}


def fix(findings, system, machine, say=print):
    """Make the repairs the findings call for, once each. Returns [(name, what was done or why not)]."""
    out, seen = [], set()
    for f in findings:
        name = f.repair
        if not name or name in seen or f.state not in ("warn", "fail"):
            continue
        seen.add(name)
        words, root, fn = REPAIRS[name]
        if root and system.real and os.geteuid() != 0 and not system.dry_run:
            out.append((name, f"not made: it needs sudo ({words})"))
            continue
        say(f"Repairing: {words} ...")
        try:
            out.append((name, fn(system, machine) or "nothing needed doing"))
        except Exception as e:
            out.append((name, f"failed: {e}"))
        say(f"  {out[-1][1]}")
    return out
