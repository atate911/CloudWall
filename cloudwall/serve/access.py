"""A private link: with `[server] key` set, CloudWall answers under /k/<key>/, and with
`link_only` there alone. Without link_only the link is one more way in: whatever is in front
(Caddy's password) guards every other address and lets /k/ through for the key to judge.

Every address the page asks for is relative, so each carries the key too, with no cookie.
Keys are made and judged in core/keys.py.
"""
import hmac
import posixpath
import re
from urllib.parse import unquote

from ..core.keys import tidy


def link_like(path):
    """Would a proxy that matches paths cleaned (Caddy: unescaped, either case, slashes merged,
    dot segments resolved) take this for an address under /k/? Then only the key admits it, or
    a crafted path could pass a password that spares the link and not be judged as one here."""
    p = re.sub(r"/+", "/", unquote(path.split("?", 1)[0]).lower())
    p = posixpath.normpath(p) if p else p
    return p == "/k" or p.startswith("/k/")


def admit(path, key, only=True):
    """For `path` and the (tidied) key: ("in", path without the prefix), ("slash", redirect target:
    the key's address needs its closing slash for relative addresses), or ("out", None). With
    only False, an address that isn't the link's comes in as it is."""
    m = re.match(r"^/k/([^/?#]*)(.*)$", path, re.S | re.I)
    if not m or not hmac.compare_digest(tidy(m.group(1)).encode(), key.encode()):
        return ("in", path) if not only and not link_like(path) else ("out", None)
    rest = m.group(2)
    if not rest.startswith("/"):
        return "slash", f"{m.group(1)}/{rest}"          # relative, so it works behind a proxy's prefix too
    return "in", rest
