"""Caddy in front of CloudWall: its site in a Caddyfile, whether that site's password (basic_auth)
covers the private link too, and sparing the link from it, so a screen that can't type a password
(a car's browser, a wall panel) opens CloudWall at its link alone. Caddy is driven, never imported:
its Caddyfile is read and changed as text, and `caddy validate` judges the result.
"""
import re

MATCHER = "@not_private_link"
MATCHER_LINE = f"{MATCHER} not path /k/*"           # CloudWall judges the key under /k/ itself (serve/access.py)
AUTH = re.compile(r"^\s*(basic_?auth)\b(.*)$", re.I)
GUARDS = re.compile(r"^\s*(basic_?auth|forward_auth|authenticate|authorize)\b", re.I)


def _code(line):
    """A line without its comment."""
    return re.sub(r"(^|\s)#.*$", "", line)


def _rows(text):
    """[(line, how deep in braces it starts)]: Caddy puts a block's { last on its line and its } alone."""
    out, depth = [], 0
    for line in text.split("\n"):
        out.append((line, depth))
        for token in _code(line).split():
            depth += 1 if token == "{" else -1 if token == "}" and depth else 0
    return out


def _hands_to(line, port):
    """Is this a reverse_proxy to CloudWall's port with no matcher (every request it sees)?"""
    return re.match(rf"^\s*reverse_proxy\s+(?:https?://)?[\w.\-\[\]:]*:{port}/?\s*(\{{\s*)?$", _code(line)) is not None


def sites(text, port):
    """CloudWall's site blocks: [(first line, last line, plain)] of each top-level block with a
    reverse_proxy to its port; plain when that reverse_proxy is directly in the block."""
    rows, found, start = _rows(text), [], None
    for i, (line, depth) in enumerate(rows):
        code = _code(line).split()
        if depth == 0 and code and code[-1] == "{" and len(code) > 1 and not code[0].startswith("("):
            start = i                   # a site's block (not the global options, nor a snippet)
        elif depth == 1 and code == ["}"] and start is not None:
            inside = range(start + 1, i)
            proxies = [j for j in inside if re.match(rf"^\s*reverse_proxy\b.*:{port}\b", _code(rows[j][0]))]
            if proxies:
                found.append((start, i, any(rows[j][1] == 1 and _hands_to(rows[j][0], port) for j in proxies)))
            start = None
    return found


def _covers(args):
    """Does a basic_auth with these arguments ask for the password at addresses under /k/?"""
    first = (args.split() or ["{"])[0]
    if first.startswith("@"):
        return False                    # a named matcher (ours, or one of the owner's): not judged here
    if first.startswith("/"):
        return "/k/".startswith(first.rstrip("*")) or first.startswith("/k/")
    return True                         # no matcher ("*", a hash algorithm, or straight to its block)


def _opener(rows, i):
    """The line that opens the block line i is directly in."""
    return next(j for j in range(i - 1, -1, -1) if rows[j][1] < rows[i][1])


def _closer(rows, j):
    """The line that closes the block opened at line j."""
    return next((k for k in range(j + 1, len(rows)) if rows[k][1] == rows[j][1] + 1 and _code(rows[k][0]).split() == ["}"]), len(rows) - 1)


def _open_handle(line):
    """A handle that takes whatever no handle more particular does (so `handle /k/*` comes first)."""
    return _code(line).split() in (["handle", "{"], ["handle", "/*", "{"], ["handle", "*", "{"])


def _link_handle(rows, first, last):
    """A `handle /k/*` straight in the site, with no password in it: the link's own way in."""
    for j in range(first + 1, last):
        if rows[j][1] == 1 and _code(rows[j][0]).split() == ["handle", "/k/*", "{"]:
            if not any(AUTH.match(_code(rows[x][0])) for x in range(j + 1, _closer(rows, j))):
                return j
    return None


def _auths(rows, first, last):
    """The site's password lines that ask for it under /k/: spared by no matcher, nor by a
    `handle /k/*` beside the open handle they are in."""
    spared = _link_handle(rows, first, last) is not None
    return [i for i in range(first + 1, last) if (m := AUTH.match(_code(rows[i][0]))) and _covers(m.group(2))
            and not (spared and rows[i][1] == 2 and _open_handle(rows[_opener(rows, i)][0]))]


def password_covers_link(text, port):
    """Does Caddy ask for its password at CloudWall's private link?"""
    rows = _rows(text)
    return any(_auths(rows, first, last) for first, last, _ in sites(text, port))


def has_password(text, port):
    """Is there a basic_auth anywhere in CloudWall's site?"""
    rows = _rows(text)
    return any(AUTH.match(_code(rows[i][0])) for first, last, _ in sites(text, port) for i in range(first + 1, last))


def guarded(text, port):
    """Does something in Caddy keep strangers from CloudWall (a password, or another sign-in)?
    None when it can't be told from here (no site found, or one that imports its rules)."""
    rows, found = _rows(text), sites(text, port)
    if not found:
        return None
    for first, last, _ in found:
        lines = [_code(rows[i][0]) for i in range(first + 1, last)]
        if not any(GUARDS.match(l) for l in lines):
            return None if any(re.match(r"^\s*import\b", l) for l in lines) else False
    return True


def let_link_past(text, port):
    """The Caddyfile with CloudWall's password sparing addresses under /k/, or the same text when
    nothing needs it. A password straight in the site gets a matcher for every other address; one
    in an open `handle { }` (beside, say, the stations' own) gets a `handle /k/*` beside it that
    goes to CloudWall as that one does. Raises ValueError for any other layout, which is left to
    the owner (a password on some paths only, or inside a route or a handle with a matcher)."""
    rows = _rows(text)
    lines = [line for line, _ in rows]
    for first, last, plain in reversed(sites(text, port)):
        auths = _auths(rows, first, last)
        if not auths:
            continue
        adds = []                           # (where, lines put in ahead of it)
        top = [i for i in auths if rows[i][1] == 1]
        if top and not plain:
            raise ValueError("its password is for the whole site, and CloudWall is reached inside a handle or route")
        for i in top:
            m = re.match(r"^(\s*basic_?auth)(\s+(?:\*|/\*)(?=\s|$))?(.*)$", lines[i], re.I)
            if m.group(3).split() and m.group(3).split()[0].startswith("/"):
                raise ValueError(f"its password is for some paths only ({lines[i].strip()})")
            lines[i] = f"{m.group(1)} {MATCHER}{m.group(3)}"
        if top and not any(_code(lines[j]).split()[:1] == [MATCHER] for j in range(first + 1, last)):
            adds.append((top[0], [re.match(r"\s*", lines[top[0]]).group(0) + MATCHER_LINE]))
        nested = [i for i in auths if rows[i][1] != 1]
        for i in nested:
            j = _opener(rows, i)
            if rows[i][1] != 2 or not _open_handle(rows[j][0]):
                raise ValueError(f"its password is inside a block this doesn't change ({lines[j].strip()})")
            proxy = next((x for x in range(j + 1, _closer(rows, j)) if rows[x][1] == 2 and _hands_to(rows[x][0], port)), None)
            if proxy is None:
                raise ValueError(f"the block with its password ({lines[j].strip()}) doesn't go straight to CloudWall")
        if nested:
            j = _opener(rows, nested[0])
            proxy = next(x for x in range(j + 1, _closer(rows, j)) if rows[x][1] == 2 and _hands_to(rows[x][0], port))
            upto = _closer(rows, proxy) if _code(lines[proxy]).split()[-1] == "{" else proxy
            pad = re.match(r"\s*", lines[j]).group(0)
            adds.append((j, [f"{pad}# the private link: CloudWall checks its key itself, so no password here",
                             f"{pad}handle /k/* {{", *lines[proxy:upto + 1], f"{pad}}}", ""]))
        for at, new in sorted(adds, reverse=True):
            lines[at:at] = new
    return "\n".join(lines)
