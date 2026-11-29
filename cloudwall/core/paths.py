"""Where CloudWall's bundled files are; modules take paths from here, not from __file__."""
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent      # this file is in core/
DATA = PACKAGE / "data"            # reference tables
WEB = PACKAGE / "web"              # everything in it is served as it is

_code = None


def code_id():
    """Which code this is, the same on every machine running it: its release's name under
    /opt/cloudwall/releases (version and a fingerprint of the files), or that worked out here."""
    global _code
    if _code is None:
        if PACKAGE.parent.parent.name == "releases":
            _code = PACKAGE.parent.name
        else:
            import hashlib
            from .. import __version__
            h = hashlib.sha256()
            for f in sorted(PACKAGE.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                    h.update(str(f.relative_to(PACKAGE)).encode() + b"\0" + f.read_bytes())
            _code = f"{__version__}-{h.hexdigest()[:10]}"
    return _code
