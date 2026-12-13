"""Modules take bundled-file paths from here, not from __file__."""
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
DATA = PACKAGE / "data"
WEB = PACKAGE / "web"              # all served as-is

_code = None


def code_id():
    """Same on every machine running this code: version + fingerprint of the files."""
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
