"""The guide, as the owner reads it: its pages and navigation (cloudwall/guide/), the pages made from the
code (settings, problems, commands), numbers filled in from the code, and the page around each.
Admin.guide serves it to the owner.
"""
import html
import importlib
import json
import mimetypes
import re
from dataclasses import dataclass, field

from ..core import config, paths, schema, troubles
from ..serve import markdown

WHO = {"wall": "At the wall", "board": "At the control board", "terminal": "At a terminal", "all": "Anywhere"}
DEPTH = {"overview": "Overview", "howto": "How-to", "deep": "In depth"}

# the control board's pages by the id the settings schema uses: its menu label and its guide page
BOARD = {"home": ("Overview", "overview"), "stations": ("Stations", "stations"), "receiver": ("ADS-B", "adsb"),
         "radio": ("Radio", "radio"), "positions": ("Feeds", "feeds"), "places": ("Location", "location"),
         "routes": ("Routes", "routes"), "look": ("Display", "display"), "access": ("Access", "access"),
         "safekeeping": ("Backups", "backups"), "health": ("Health", "health"),
         "settings": ("All settings", "all-settings"), "server": ("System", "system")}

# the problem codes' first words, as headings, in the order the page shows them
FAMILIES = {"settings": "The settings file", "storage": "Disk and logbooks", "feeds": "Position feeds",
            "weather": "Weather", "routes": "Routes", "clock": "The clock", "service": "The service",
            "server": "The server", "access": "Who can reach it", "receiver": "The receiver", "radio": "The radio",
            "tunnel": "The tunnel", "caddy": "Caddy", "coverage3d": "Coverage3D", "display": "The display",
            "home": "The house", "backup": "Backups", "cache": "The cache"}

# modules whose constants a page may quote with {=const module.NAME}
CONSTANTS = {"geo": "cloudwall.core.geo", "watch": "cloudwall.app.watch", "station": "cloudwall.app.station", "sensed": "cloudwall.sense.station", "admin": "cloudwall.app.admin",
             "tracker": "cloudwall.picture.tracker", "situation": "cloudwall.picture.situation",
             "details": "cloudwall.picture.details", "feeds": "cloudwall.gather.feeds",
             "stations": "cloudwall.memory.stations", "backup": "cloudwall.operate.backup",
             "install": "cloudwall.operate.install", "auth": "cloudwall.serve.auth"}

_FACT = re.compile(r"\{=(default|const) ([A-Za-z0-9_.]+)(?:\|([a-z]+))?\}")
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*(?:/[a-z0-9]+(?:-[a-z0-9]+)*)*")


class Missing(KeyError):
    pass


@dataclass
class Page:
    slug: str
    title: str
    who: str
    depth: str
    about: str = ""
    status: str = ""             # "stub": not written yet, and has no file
    generated: str = ""          # "settings", "problems" or "commands": made from the code
    sources: list = field(default_factory=list)
    see_also: list = field(default_factory=list)
    children: list = field(default_factory=list)
    parent: object = None

    @property
    def stub(self):
        return self.status == "stub"

    @property
    def file(self):
        """Where its words are, relative to the guide's folder (a page with pages under it is a folder's index)."""
        if self.slug == "index":
            return "index.md"
        return f"{self.slug}/index.md" if self.children else f"{self.slug}.md"


def anchor(code):
    """A problem's heading id on the problems page."""
    return code.replace(".", "-")


def setting_anchor(section, key):
    """A setting's heading id on the settings page."""
    return f"{section}-{key.replace('_', '-')}"


def _number(v):
    return str(int(v)) if float(v) == int(v) else f"{v:g}"


def _fact(kind, name, how):
    if kind == "default":
        section, _, key = name.partition(".")
        try:
            v = config.DEFAULTS[section][key]
        except KeyError:
            raise Missing(f"no default named {name}")
    else:
        mod, _, const = name.partition(".")
        if mod not in CONSTANTS:
            raise Missing(f"no module named {mod} for {name}")
        try:
            v = getattr(importlib.import_module(CONSTANTS[mod]), const)
        except AttributeError:
            raise Missing(f"no constant named {name}")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        if how:
            raise Missing(f"{name} isn't a number, so it can't be shown as {how}")
        return str(v)
    if how == "commas":
        return f"{v:,}"
    if how == "minutes":
        return _number(v / 60)
    if how == "hours":
        return _number(v / 3600)
    if how == "percent":
        return _number(v * 100)
    if how:
        raise Missing(f"don't know how to show {name} as {how}")
    return _number(v)


def facts(text):
    return _FACT.sub(lambda m: _fact(*m.groups()), text)


# -- the pages made from the code --

def _shown(v):
    if v is None:
        return "not set"
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, (int, float)):
        return _number(v)
    if isinstance(v, (list, tuple)):
        return ", ".join(f"`{x}`" for x in v) if v else "none"
    return f"`{v}`" if v != "" else "empty"


def settings_page():
    out = ["# Every setting", "", "## Overview", "",
           "Every setting CloudWall has, with its words, its default, what it accepts and what changing it costs. "
           "This page is made from the code, so it is always the list the control board shows.", "",
           "Each setting lives in the settings file under the section named in its heading, and has a place on "
           "the control board. Settings in the Receiver and Radio sections take effect as soon as they are saved. "
           "Every other change takes effect when CloudWall restarts.", ""]
    for sec in schema.SECTIONS:
        label, page = BOARD.get(sec.page, (sec.page, ""))
        out += [f"## {sec.label} {{#{sec.name}}}", "", sec.about, "",
                f"Settings file section: `[{sec.name}]`. On the control board: [{label}](control-board/{page}).", ""]
        for s in sec.settings:
            out += [f"### {s.label} {{#{setting_anchor(sec.name, s.key)}}}", "", s.help, ""]
            facts_ = [f"In the settings file: `[{sec.name}] {s.key}`"]
            default = None
            try:
                default = config.DEFAULTS[sec.name][s.key]
                facts_.append(f"Default: {_shown(default)}")
            except KeyError:
                facts_.append("No default: it is left out until set")
            if (sec.name, s.key) in config.CHOICES:
                facts_.append("One of: " + ", ".join(f"`{c}`" for c in config.CHOICES[(sec.name, s.key)]))
            if (sec.name, s.key) in config.BETWEEN:
                lo, hi = config.BETWEEN[(sec.name, s.key)]
                facts_.append(f"From {_number(lo)} to {_number(hi)}")
            if s.key in config.MORE_THAN_ZERO.get(sec.name, ()):
                facts_.append("More than 0")
            if (sec.name, s.key) in config.WHOLE:
                facts_.append("A whole number")
            if s.unit:
                facts_.append(f"Unit: {s.unit}")
            if s.example and s.example != str(default):
                facts_.append(f"For example: `{s.example}`")
            if s.secret:
                facts_.append("Secret: it can be saved from the control board and is never shown back")
            if s.advanced:
                facts_.append("Advanced: shown under Advanced on its page")
            if s.costs:
                facts_.append(f"Changing it: {s.costs}")
            out += [f"- {f}" for f in facts_] + [""]
    return "\n".join(out)


def problems_page():
    by = {}
    for code, t in troubles.CATALOGUE.items():
        by.setdefault(code.partition(".")[0], []).append((code, t))
    out = ["# Every problem", "", "## Overview", "",
           "Every problem CloudWall recognizes, with what it means, the usual causes and what to do. "
           "This page is made from the code, so it matches what the control board and `cloudwall doctor` say.", "",
           "A problem that stops CloudWall's main job is called major, and CloudWall says it loudly. A problem "
           "marked as one where the screens look right says that what they show may be false. "
           "Each problem has a code, shown on its card, and the code is its link: this page's address followed "
           "by the code with its dot as a hyphen.", ""]
    for fam, label in FAMILIES.items():
        rows = by.pop(fam, [])
        if not rows:
            continue
        out += [f"## {label} {{#{fam}}}", ""]
        for code, t in rows:
            out += [f"### {t.title[:1].upper()}{t.title[1:]} {{#{anchor(code)}}}", "", f"Code: `{code}`.", "", t.means, ""]
            notes = []
            if t.major:
                notes.append("It stops CloudWall's main job.")
            if t.subtle:
                notes.append("The screens look right while showing something false.")
            if t.auto:
                notes.append("CloudWall repairs this by itself.")
            elif t.repair:
                notes.append("`cloudwall doctor --fix` can repair this.")
            if notes:
                out += [" ".join(notes), ""]
            if t.causes:
                out += ["Usually because:", ""] + [f"- {c}" for c in t.causes] + [""]
            if t.steps:
                out += ["What to do:", ""] + [f"{i}. {s}" for i, s in enumerate(t.steps, 1)] + [""]
    if by:
        raise Missing("problem codes with no family heading: " + ", ".join(by))
    return "\n".join(out)


def _helptext(parser, action):
    try:
        text = parser._get_formatter()._expand_help(action)
    except Exception:
        text = action.help or ""
    return text.replace("|", "/").replace("\n", " ").strip()


def _argument_rows(parser):
    import argparse
    rows = []
    for a in parser._actions:
        if a.help is argparse.SUPPRESS or isinstance(a, (argparse._HelpAction, argparse._SubParsersAction, argparse._VersionAction)):
            if isinstance(a, argparse._VersionAction):
                rows.append(("`--version`", "Print the version and exit."))
            continue
        if a.option_strings:
            name = ", ".join(a.option_strings)
            if a.nargs != 0:
                name += " " + (a.metavar or a.dest.upper())
        else:
            name = a.metavar or a.dest
            if a.choices:
                name = "{" + ", ".join(a.choices) + "}"
        rows.append((f"`{name}`", _helptext(parser, a)))
    return rows


def commands_page():
    import argparse
    from ..operate import cli
    from . import main, station
    out = ["# The command line", "", "## Overview", "",
           "Every command and option CloudWall takes. This page is made from the code, so it is always "
           "what the commands accept.", "",
           "Plain `cloudwall` runs CloudWall. The commands below set it up and look after it; most need `sudo`, "
           "and each takes `--help`.", ""]

    def section(title, ident, p, text=None):
        usage = " ".join(p.format_usage().replace("usage: ", "").split())
        out.extend([f"## {title} {{#{ident}}}", "", text or (p.description or "").strip(), "",
                    "```", usage, "```", ""])
        rows = _argument_rows(p)
        if rows:
            out.extend(["| Option | What it does |", "|---|---|"] + [f"| {a} | {b} |" for a, b in rows] + [""])

    section("cloudwall", "cloudwall", main.parser())
    parser = cli.parser()
    subs = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help for c in subs._choices_actions}
    for name, p in subs.choices.items():
        if name not in helps:           # hidden: the root helper
            continue
        section(f"cloudwall {name}", name, p, text=(p.description or helps[name]).strip())
    section("cloudwall station", "station", station.parser())
    return "\n".join(out)


GENERATED = {"settings": settings_page, "problems": problems_page, "commands": commands_page}


# -- the guide --

class Guide:
    def __init__(self, root=None):
        self.root = paths.GUIDE if root is None else root
        self._nav = (None, None)

    def nav(self):
        """(top-level pages, every page by slug, every page in reading order); read again if the file changed."""
        f = self.root / "_nav.json"
        stamp = f.stat().st_mtime_ns
        if self._nav[0] != stamp:
            by, order = {}, []

            def build(node, parent):
                page = Page(**{k: v for k, v in node.items() if k != "children"}, parent=parent)
                by[page.slug] = page
                order.append(page)
                page.children = [build(c, page) for c in node.get("children", [])]
                return page
            top = [build(n, None) for n in json.loads(f.read_text())["tree"]]
            self._nav = (stamp, (top, by, order))
        return self._nav[1]

    def page(self, slug):
        return self.nav()[1].get(slug)

    def text(self, page):
        """The page's Markdown with its numbers filled in, or None if it isn't written."""
        if page.generated:
            return GENERATED[page.generated]()
        if page.stub:
            return None
        return facts((self.root / page.file).read_text())

    def render(self, page):
        text = self.text(page)
        return markdown.render(text, resolver(page.slug)) if text is not None else None

    # -- answering a request --
    def serve(self, path):
        """(status, content type, body, extra headers) for a path below /guide."""
        rest = path[len("/guide/"):] if path.startswith("/guide/") else ""
        if rest == "_style.css":
            return 200, "text/css; charset=utf-8", (self.root / "_style.css").read_bytes(), {}
        if rest.startswith("img/"):
            return self._image(rest)
        if rest.endswith("/"):
            return 308, "text/plain", b"", {"Location": "../" + rest.rstrip("/").rsplit("/", 1)[-1]}
        slug = rest or "index"
        page = self.page(slug) if _SLUG.fullmatch(slug) else None
        if page is None:
            return 404, "text/html; charset=utf-8", self.chrome_error(rest.count("/")).encode(), {}
        return 200, "text/html; charset=utf-8", self.chrome(page).encode(), {}

    def _image(self, rest):
        f = (self.root / rest).resolve()
        if (self.root / "img").resolve() not in f.parents or not f.is_file():
            return 404, "text/html; charset=utf-8", self.chrome_error(rest.count("/")).encode(), {}
        return 200, mimetypes.guess_type(f.name)[0] or "application/octet-stream", f.read_bytes(), {}

    def chrome_error(self, depth=0):
        root, up = "../" * depth or "./", "../" * (depth + 1)
        return self._document("Not found", root, up, self._side(None, root),
                              '<article class="g-prose"><h1>That page isn\'t in the guide</h1>'
                              '<p>It may have moved, or the link may be old. The sidebar lists every page.</p></article>')

    def chrome(self, page):
        top, by, order = self.nav()
        root = "../" * page.slug.count("/") or "./"
        up = "../" * (page.slug.count("/") + 1)
        r = self.render(page)
        i = order.index(page)
        body = []
        crumbs = [f'<a href="{root}">Guide</a>'] + [f'<a href="{root}{p.slug}">{html.escape(p.title)}</a>' for p in _ancestors(page)]
        body.append(f'<nav class="g-crumbs" aria-label="Where this page is">{" › ".join(crumbs)}</nav>')
        if page.slug != "index":
            body.append(f'<p class="g-badges"><span class="badge who-{page.who}">{WHO[page.who]}</span> '
                        f'<span class="badge">{DEPTH[page.depth]}</span></p>')
        if r is None:
            body.append(self._stub(page, root))
        else:
            body.append(f'<article class="g-prose">{r.html}</article>')
            toc = [(lv, i_, t) for lv, i_, t in r.headings if lv in (2, 3)]
            if len(toc) >= 4:
                items = "".join(f'<li class="l{lv}"><a href="#{i_}">{html.escape(t)}</a></li>' for lv, i_, t in toc)
                body.insert(2, f'<details class="g-toc"><summary>On this page</summary><ul>{items}</ul></details>')
        if page.see_also:
            links = "".join(f'<li><a href="{root}{s}">{html.escape(by[s].title)}</a></li>' for s in page.see_also if s in by)
            body.append(f'<aside class="g-see"><h2>See also</h2><ul>{links}</ul></aside>')
        prev, nxt = (order[i - 1] if i else None), (order[i + 1] if i + 1 < len(order) else None)
        left = (f'<a class="prev" href="{root if prev.slug == "index" else root + prev.slug}">'
                f'<span>Previous</span>{html.escape(prev.title)}</a>') if prev else "<span></span>"
        right = (f'<a class="next" href="{root}{nxt.slug}"><span>Next</span>{html.escape(nxt.title)}</a>') if nxt else "<span></span>"
        pn = left + right
        body.append(f'<nav class="g-pn" aria-label="Previous and next page">{pn}</nav>')
        return self._document(page.title, root, up, self._side(page, root), "".join(body))

    def _stub(self, page, root):
        out = ['<article class="g-prose">', f"<h1>{html.escape(page.title)}</h1>",
               '<p class="g-stub">This page is not written yet.</p>', f"<p>{html.escape(page.about)}</p>"]
        if page.children:
            out.append("<ul class=\"g-children\">" + "".join(
                f'<li><a href="{root}{c.slug}">{html.escape(c.title)}</a> <span>{html.escape(c.about)}</span></li>' for c in page.children) + "</ul>")
        out.append("</article>")
        return "".join(out)

    def _side(self, current, root):
        top = self.nav()[0]

        def link(p):
            href = root if p.slug == "index" else f"{root}{p.slug}"
            cls = ' class="stub"' if p.stub else ""
            cur = ' aria-current="page"' if p is current else ""
            return f'<a href="{href}"{cls}{cur}>{html.escape(p.title)}</a>'
        items = []
        for p in top:
            if not p.children:
                items.append(f"<li>{link(p)}</li>")
                continue
            open_ = " open" if current is not None and (current is p or _ancestors(current)[:1] == [p]) else ""
            kids = "".join(f"<li>{link(c)}</li>" for c in p.children)
            items.append(f'<li><details{open_}><summary>{link(p)}</summary><ul>{kids}</ul></details></li>')
        return f'<ul class="g-tree">{"".join(items)}</ul>'

    def _document(self, title, root, up, side, main):
        return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>{html.escape(title)} · CloudWall guide</title>'
                f'<link rel="stylesheet" href="{root}_style.css">'
                f'<link rel="icon" href="{up}favicon.svg" type="image/svg+xml"></head><body>'
                f'<input type="checkbox" id="g-menu" class="sr"><div class="g-frame">'
                f'<aside class="g-side"><a class="g-brand" href="{root}">CloudWall guide</a>{side}'
                f'<p class="g-out"><a href="{up}admin">Back to the control board</a> · <a href="{up}">The wall</a></p></aside>'
                f'<main class="g-main"><label for="g-menu" class="g-menubtn">Contents</label>{main}</main>'
                f'</div></body></html>')


def _ancestors(page):
    out = []
    p = page.parent
    while p is not None:
        out.insert(0, p)
        p = p.parent
    return out


def resolver(slug):
    """Turns the addresses written in a page into ones relative to where the page is served, so they work
    under a private link and behind a proxy."""
    depth = slug.count("/")
    root = "../" * depth or "./"
    up = "../" * (depth + 1)

    def resolve(href, image=False):
        if image:
            return root + href
        if href.startswith(("http://", "https://", "mailto:", "#")):
            return href
        if href.startswith("board:"):
            return up + "admin" + (f"#{href[6:]}" if href[6:] else "")
        if href.startswith("wall:"):
            return up + href[5:]
        path, _, frag = href.partition("#")
        return (root if path == "index" else root + path) + (f"#{frag}" if frag else "")
    return resolve
