import re
import threading

from ..core import paths

_types = None
_lock = threading.Lock()
NAME, COLON = re.compile(r"[A-Za-z_$][\w$]*"), re.compile(r"\s*:")
OPEN, CLOSE = "{[(", "}])"


def keys_of(js):
    """Top-level keys of `export const types = {...}`; deeper ones are a variant's overrides."""
    start = js.find("export const types = {")
    if start < 0:
        return []
    i, depth, out, n = js.index("{", start) + 1, 0, [], len(js)
    while i < n:
        c = js[i]
        if js.startswith("//", i) or js.startswith("/*", i):
            j = js.find("\n" if js[i + 1] == "/" else "*/", i)
            i = n if j < 0 else j + 1
        elif c in "\"'`":
            end = i + 1
            while end < n and js[end] != c:
                end += 2 if js[end] == "\\" else 1
            if depth == 0 and COLON.match(js, end + 1):
                out.append(js[i + 1:end])
            i = end + 1
        elif c in OPEN:
            depth, i = depth + 1, i + 1
        elif c in CLOSE:
            if depth == 0:
                break
            depth, i = depth - 1, i + 1
        elif (m := NAME.match(js, i)):
            if depth == 0 and COLON.match(js, m.end()):
                out.append(m.group(0))
            i = m.end()
        else:
            i += 1
    return out


def drawn():
    global _types
    with _lock:
        if _types is None:
            _types = {k for f in sorted((paths.WEB / "js" / "profiles").glob("*.js"))
                      for k in keys_of(f.read_text(encoding="utf-8"))}
    return _types
