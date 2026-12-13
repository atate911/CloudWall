"""With `[server] key`, answers under /k/<key>/ (with `link_only`, only there). Otherwise the proxy's
password guards every other address and lets /k/ through for the key to judge. The page's addresses
are relative, so each carries the key; no cookie."""
import hmac
import posixpath
import re
from urllib.parse import unquote

from ..core.keys import tidy


def link_like(path):
    """Would a proxy matching cleaned paths (Caddy: unescaped, any case, slashes merged, dot segments
    resolved) see /k/? Then only the key admits it, else a crafted path skips both checks."""
    p = re.sub(r"/+", "/", unquote(path.split("?", 1)[0]).lower())
    p = posixpath.normpath(p) if p else p
    return p == "/k" or p.startswith("/k/")


def admit(path, key, only=True):
    """("in", path without the prefix), ("slash", redirect target: relative addresses need the
    closing slash) or ("out", None). only False: an address that isn't the link's comes in as is."""
    m = re.match(r"^/k/([^/?#]*)(.*)$", path, re.S | re.I)
    if not m or not hmac.compare_digest(tidy(m.group(1)).encode(), key.encode()):
        return ("in", path) if not only and not link_like(path) else ("out", None)
    rest = m.group(2)
    if not rest.startswith("/"):
        return "slash", f"{m.group(1)}/{rest}"          # relative, so it works behind a proxy's prefix too
    return "in", rest
