"""Logbooks are copied with SQLite's backup API: whole even while CloudWall writes. A restore checks
every file before it changes any, and puts back what was there if one can't go in."""
import gzip
import hashlib
import io
import json
import os
import socket
import sqlite3
import tarfile
import tempfile
import time
import zlib
from pathlib import Path

from .. import __version__
from ..core import config
from ..reference import placing

KEEP = 7
SQLITE = b"SQLite format 3\x00"
ASIDE = ".before-restore"      # what a restore replaced, kept beside it until the next restore


def _files(cfg, config_path):
    """(data folder, [(what, local path, name in the backup)])."""
    db = Path(cfg["storage"]["db_path"] or config.default_db_path()).expanduser()
    out = []
    if config_path and Path(config_path).exists():
        out.append(("settings", Path(config_path), "config/config.toml"))
        for suffix, what in ((".good", "settings (the last that started)"), (".before", "settings (before the last change)")):
            extra = Path(str(config_path) + suffix)
            if extra.exists():
                out.append((what, extra, f"config/config.toml{suffix}"))
        owner = Path(config_path).with_name("owner")
        if owner.exists():
            out.append(("the owner's password (hashed)", owner, "config/owner"))
    panel = Path(config_path).with_name("panel.conf") if config_path else None
    if panel and panel.exists():
        out.append(("the panel's address", panel, "config/panel.conf"))
    if db.parent.exists():
        for f in config.logbook_files(db):         # not calls.db: its audio beside it can be gigabytes
            out.append((f"logbook {f.name}", f, f"data/{f.name}"))
        places = db.parent / "places.json"
        if places.exists():
            out.append(("places set up from a screen", places, "data/places.json"))
        stations = db.parent / "stations.json"
        if stations.exists():
            out.append(("the stations joined, with their keys (hashed)", stations, "data/stations.json"))
    return db.parent, out


def default_folder(cfg):
    db = Path(cfg["storage"]["db_path"] or config.default_db_path()).expanduser()
    return db.parent / "backups"


def _is_sqlite(p):
    with open(p, "rb") as f:
        return f.read(16) == SQLITE


class _Summed:
    """A file read through, its SHA-256 taken on the way."""

    def __init__(self, f):
        self.f, self.sha = f, hashlib.sha256()

    def read(self, n=-1):
        data = self.f.read(n)
        self.sha.update(data)
        return data


def _write(out, manifest, files, say):
    """The manifest goes last, with each file's size and checksum as written."""
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)      # holds keys
    with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar, tempfile.TemporaryDirectory() as tmp:
        for (what, p, name), entry in zip(files, manifest["files"]):
            src = p
            if _is_sqlite(p):
                src = Path(tmp) / p.name
                db = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
                dst = sqlite3.connect(src)
                try:
                    db.backup(dst)
                finally:
                    dst.close()
                    db.close()
            info = tar.gettarinfo(src, name)
            with open(src, "rb") as f:
                body = _Summed(f)
                tar.addfile(info, body)
            entry.update(size=info.size, sha256=body.sha.hexdigest())
            if src != p:
                src.unlink()
            say(f"  {what}: {p}")
        body = json.dumps(manifest, indent=1).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size, info.mtime = len(body), time.time()
        tar.addfile(info, io.BytesIO(body))


def backup(config_path=None, to=None, say=print, cfg=None):
    """cfg: the settings in use, where they differ from the file's (started with --db)."""
    path = config.find(config_path)
    cfg = cfg or config.load(config_path)
    data, files = _files(cfg, path)
    to_file = bool(to) and str(to).endswith(".tar.gz")
    folder = Path(to).parent if to_file else Path(to or default_folder(cfg))
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(to) if to_file else folder / f"cloudwall-{socket.gethostname()}-{stamp}.tar.gz"
    manifest = {"cloudwall": __version__, "made": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "host": socket.gethostname(),
                "files": [{"what": what, "name": name, "from": str(p)} for what, p, name in files]}
    part = out.with_name(out.name + ".part")       # its own name only once whole
    try:
        _write(part, manifest, files, say)
        if os.geteuid() == 0:              # sudo: the folder's owner must read and thin these out
            st = folder.stat()
            os.chown(part, st.st_uid, st.st_gid)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    if not to_file:
        for old in sorted(folder.glob("cloudwall-*.tar.gz"))[:-KEEP]:
            old.unlink()
    say(f"Backup written: {out}")
    return out


def read_manifest(archive):
    with tarfile.open(archive, "r:gz") as tar:
        return json.loads(tar.extractfile("manifest.json").read())


def _settings_after(archive, manifest, config_path):
    """The settings as they will be once restored: they say where the data folder is. Falls back as
    app/main.load_settings does, which this layer can't import."""
    names = {f["name"] for f in manifest["files"]}
    try:
        with tarfile.open(archive, "r:gz") as tar, tempfile.TemporaryDirectory() as tmp:
            path = config_path
            if "config/config.toml" in names:
                path = Path(tmp) / "config.toml"
                for name in ("config/config.toml", "config/config.toml.good"):
                    if name in names:
                        (path.parent / Path(name).name).write_bytes(tar.extractfile(name).read())
            try:
                cfg = config.load(path)
                placing.places(cfg)     # startup also falls back if a place cannot be resolved
            except (ValueError, OSError):
                primary = config.find(path)
                if not primary or not Path(f"{primary}.good").is_file():
                    raise
                cfg = config.load(f"{primary}.good")
                placing.places(cfg)
            return cfg
    except (ValueError, OSError, KeyError, tarfile.TarError, EOFError, zlib.error) as e:
        raise SystemExit(f"cloudwall restore: cannot determine the data folder ({e}). Nothing was changed.") from None


def _quick_check(p):
    """None if SQLite finds the file sound, else what it found."""
    try:
        con = sqlite3.connect(Path(p).resolve().as_uri() + "?immutable=1", uri=True)
        try:
            got = [r[0] for r in con.execute("PRAGMA quick_check").fetchall()]
        finally:
            con.close()
    except sqlite3.Error as e:
        return str(e)
    return None if got == ["ok"] else "; ".join(got[:3])


def _damaged(why):
    return SystemExit(f"cloudwall restore: {why}. The backup is damaged, so nothing was changed: try an older one.")


def _stage(archive, manifest, plan, system):
    """Each file written beside its target as <name>.restoring and checked: [(target, staged file)].
    Raises SystemExit, with the staged files removed, unless every one is whole. system: given when
    a new file is the service's."""
    try:
        with gzip.open(archive) as whole:          # the archive's own checksum covers every byte
            while whole.read(1 << 20):
                pass
    except (OSError, EOFError, zlib.error) as e:
        raise _damaged(f"{archive} can't be read to its end ({e})") from None
    listed = {f["name"]: f for f in manifest["files"]}
    staged = []
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for what, name, target in plan:
                tmp = target.with_name(target.name + ".restoring")
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    staged.append((target, tmp))
                    src = tar.extractfile(name)
                    if src is None:
                        raise KeyError(name)
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
                    with os.fdopen(fd, "wb") as f, src:
                        body = _Summed(src)
                        for block in iter(lambda: body.read(1 << 20), b""):
                            f.write(block)
                    # a replaced file keeps owner and mode (panel.conf is the desktop user's); a new one is the service's
                    was = target.stat() if target.exists() else None
                    if was:
                        os.chmod(tmp, was.st_mode & 0o777)
                        if os.geteuid() == 0:
                            os.chown(tmp, was.st_uid, was.st_gid)
                    elif system:
                        system.chown(str(tmp), "cloudwall", "cloudwall")
                except KeyError:
                    raise _damaged(f"{name} is in its list of files but not in it") from None
                except (tarfile.TarError, EOFError, zlib.error) as e:
                    raise _damaged(f"{name} can't be read from it ({e})") from None
                except OSError as e:
                    raise SystemExit(f"cloudwall restore: couldn't write {tmp} ({e.strerror or e}), so nothing was changed") from None
                want, size = listed.get(name, {}), tmp.stat().st_size
                if want.get("size", size) != size:
                    raise _damaged(f"{name} is {size} bytes, but was {want['size']} when backed up")
                if want.get("sha256", body.sha.hexdigest()) != body.sha.hexdigest():
                    raise _damaged(f"{name} isn't as it was backed up (its checksum differs)")
                if what.startswith("logbook") or _is_sqlite(tmp):
                    problem = _quick_check(tmp)
                    if problem:
                        raise _damaged(f"the logbook {name} in it isn't sound ({problem})")
    except BaseException:
        for _, tmp in staged:
            tmp.unlink(missing_ok=True)
        raise
    return staged


def _swap(staged):
    """Each current file, with a logbook's -wal and -shm, renamed <name>.before-restore, and the
    restored one renamed into its place. If one fails, or the restore is stopped part way, every file is
    put back as it was. Returns (targets, those whose earlier file is kept as <name>.before-restore)."""
    done = []          # [target, staged file, suffixes set aside, restored one in place]
    try:
        for target, tmp in staged:
            step = [target, tmp, [], False]
            done.append(step)
            for suffix in ("", "-wal", "-shm"):      # a previous restore's: never mixed with this one's
                Path(f"{target}{ASIDE}{suffix}").unlink(missing_ok=True)
            for suffix in ("", "-wal", "-shm"):
                if os.path.lexists(f"{target}{suffix}"):
                    os.replace(f"{target}{suffix}", f"{target}{ASIDE}{suffix}")
                    step[2].append(suffix)
            os.replace(tmp, target)
            step[3] = True
    except BaseException as e:            # Ctrl-C too
        stuck = []
        for target, tmp, aside, placed in reversed(done):
            try:
                if placed:
                    os.replace(target, tmp)
                for suffix in aside:
                    os.replace(f"{target}{ASIDE}{suffix}", f"{target}{suffix}")
            except OSError:
                stuck.append(str(target))
        if not stuck and not isinstance(e, OSError):
            raise
        why = f"couldn't put {done[-1][0]} in place ({e.strerror or e})" if isinstance(e, OSError) else "was stopped part way"
        raise SystemExit(f"cloudwall restore: {why}. "
                         + (f"These couldn't be put back as they were: {', '.join(stuck)}. Each is beside its "
                            f"{ASIDE} copy: rename that back by hand." if stuck
                            else "Every file was put back as it was, so nothing was changed.")) from None
    return [target for target, _ in staged], [target for target, _, aside, _ in done if "" in aside]


def restore(archive, config_path=None, yes=False, system=None, say=print):
    if not Path(archive).is_file():
        raise SystemExit(f"cloudwall restore: there's no file {archive}")
    try:
        manifest = read_manifest(archive)
    except (OSError, EOFError, zlib.error, tarfile.TarError, KeyError, ValueError) as e:
        raise _damaged(f"{archive} can't be read ({e})") from None
    path = config.find(config_path) or config.user_config_path()
    cfg = _settings_after(archive, manifest, config_path)
    db = Path(cfg["storage"]["db_path"] or config.default_db_path()).expanduser()
    where = {"config/config.toml": Path(path), "config/config.toml.good": Path(str(path) + ".good"),
             "config/config.toml.before": Path(str(path) + ".before"), "config/owner": Path(path).with_name("owner"),
             "config/panel.conf": Path(path).with_name("panel.conf")}
    plan = []
    for f in manifest["files"]:
        name = f["name"]
        target = where.get(name) or (db.parent / Path(name).name if name.startswith("data/") else None)
        if target is None or Path(name).name in ("..", "") or "/" in Path(name).name:
            continue
        plan.append((f["what"], name, target))
    say(f"Backup of {manifest['host']}, made {manifest['made']} by CloudWall {manifest['cloudwall']}:")
    say(f"  the data folder, as its settings give it: {db.parent}")
    for what, name, target in plan:
        say(f"  {what} -> {target}" + ("  (replaces the file there)" if target.exists() else ""))
    if not yes:
        say("Nothing changed. Run again with --yes to restore these.")
        return []
    installed = system is not None and system.exists(config.INSTALLED_UNIT)
    if installed and system.real and os.geteuid() != 0:
        raise SystemExit("cloudwall restore puts the installed service's files back: run it with sudo")
    staged = _stage(archive, manifest, plan, system if installed else None)
    stopped = swapped = False
    started = None
    try:
        if installed:
            stopped = True              # whatever happens once it's asked to stop, it is started again
            if system.run(["systemctl", "stop", "cloudwall"], check=False).returncode != 0:
                raise SystemExit("cloudwall restore: the service wouldn't stop, so nothing was changed. "
                                 "`sudo systemctl status cloudwall` says why.")
        written, kept = _swap(staged)
        swapped = True
    finally:
        for _, tmp in staged:
            tmp.unlink(missing_ok=True)
        if stopped:
            started = system.run(["systemctl", "start", "cloudwall"], check=False).returncode == 0
            if not started and not swapped:
                say("CloudWall didn't start again either: `sudo systemctl status cloudwall` says why.")
    aside = (f" What they replaced is kept beside each as <name>{ASIDE} until the next restore replaces it: "
             f"{', '.join(str(k) for k in kept)}.") if kept else ""
    if started is False:
        raise SystemExit(f"cloudwall restore: the {len(written)} files are back, but CloudWall didn't start again with "
                         f"them. `sudo systemctl status cloudwall` and `sudo journalctl -u cloudwall` say why.{aside}")
    say(f"Restored {len(written)} files." + (" CloudWall started again with them." if installed else " Restart CloudWall to use them.")
        + aside)
    return written
