"""Files written whole: a reader, a crash or a power cut finds the old file or the new one, never part.

Everything CloudWall writes goes through write_whole (tests/test_files.py checks)."""
import os
import secrets
from pathlib import Path


def write_whole(path, data, mode=None, owner=None, sync=True, exclusive=False):
    """data: str (UTF-8) or bytes. mode: the file's permissions; None, as the umask allows.
    owner: (uid, gid) to give it, -1 for either to leave it; only root can. sync: on the disk before it
    replaces the old one (settings and state; a cache needn't wait). exclusive: only if there's none
    there yet, never written over and never through a link (FileExistsError)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # a name of its own: two writers of one file never share a temporary file
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666 if mode is None else 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data.encode() if isinstance(data, str) else data)
            if sync:
                f.flush()
                os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        if owner is not None:
            os.chown(tmp, *owner)
        if exclusive:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
        if sync:
            _sync_dir(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def _sync_dir(folder):
    """The rename itself on the disk."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
