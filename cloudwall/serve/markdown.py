"""The guide's Markdown: a fixed subset, standard library only. Anything outside it raises
MarkdownError, so a page can't quietly render wrongly.

Supported: headings (# to ####, with an optional {#id}), paragraphs, **bold**, *italic*, `code`,
[links](address), ![images](address), "- " and "1. " lists, tables, fenced code, "> " quotes.
"""
import html
import re
from dataclasses import dataclass, field


class MarkdownError(ValueError):
    pass


@dataclass
class Rendered:
    html: str = ""
    headings: list = field(default_factory=list)      # (level, id, text)
    hrefs: list = field(default_factory=list)         # every link and image address, as written


def slug(text):
    """A heading's id: lower case, letters and digits, single hyphens."""
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"<[^>]+>|[`*]", "", text).lower()).strip("-") or "section"


_INLINE = re.compile(
    r"`([^`]+)`"
    r"|!\[([^\]]*)\]\(([^)\s]+)\)"
    r"|\[([^\]]+)\]\(([^)\s]+)\)"
    r"|\*\*(?!\s)(.+?)(?<!\s)\*\*"
    r"|\*(?!\s)(.+?)(?<!\s)\*")
_HEADING = re.compile(r"^(#{1,4}) +(.+?)(?: +\{#([a-z0-9][a-z0-9-]*)\})?\s*$")
_ITEM = re.compile(r"^(?:(-)|(\d+)\.) +(.*)$")
_RULE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,}|={3,})\s*$")


def _external(href):
    return href.startswith(("http://", "https://", "mailto:"))


def inline(text, resolve=None, hrefs=None, in_link=False):
    resolve = resolve or (lambda href, image=False: href)
    out, at = [], 0
    for m in _INLINE.finditer(text):
        out.append(html.escape(text[at:m.start()], quote=False))
        at = m.end()
        code, alt, src, label, href, bold, em = m.groups()
        if code is not None:
            out.append(f"<code>{html.escape(code, quote=False)}</code>")
        elif src is not None:
            if hrefs is not None:
                hrefs.append(src)
            out.append(f'<img src="{html.escape(resolve(src, True))}" alt="{html.escape(alt)}" loading="lazy">')
        elif href is not None:
            if in_link:
                raise MarkdownError(f"a link inside a link: {text[:60]}")
            if hrefs is not None:
                hrefs.append(href)
            rel = ' rel="noopener"' if _external(href) else ""
            out.append(f'<a href="{html.escape(resolve(href))}"{rel}>{inline(label, resolve, hrefs, True)}</a>')
        elif bold is not None:
            out.append(f"<strong>{inline(bold, resolve, hrefs, in_link)}</strong>")
        else:
            out.append(f"<em>{inline(em, resolve, hrefs, in_link)}</em>")
    out.append(html.escape(text[at:], quote=False))
    return "".join(out)


def _cells(line):
    line = line.strip()
    if not (line.startswith("|") and line.endswith("|")):
        raise MarkdownError(f"a table row must start and end with |: {line[:60]}")
    parts, cur, code = [], "", False
    for ch in line[1:-1]:
        if ch == "`":
            code = not code
        if ch == "|" and not code:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return parts


def render(text, resolve=None):
    out = Rendered()
    seen = {}

    def heading_id(level, title, given):
        base = given or slug(title)
        n = seen.get(base, 0) + 1
        seen[base] = n
        return base if n == 1 else f"{base}-{n}"

    def blocks(lines):
        parts, i = [], 0
        para = []

        def flush():
            if para:
                parts.append("<p>" + inline(" ".join(para), resolve, out.hrefs) + "</p>")
                para.clear()

        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                flush(); i += 1; continue
            if stripped.startswith("```"):
                flush()
                j = i + 1
                while j < len(lines) and not lines[j].strip().startswith("```"):
                    j += 1
                if j >= len(lines):
                    raise MarkdownError("a code block is never closed")
                parts.append("<pre><code>" + html.escape("\n".join(lines[i + 1:j]), quote=False) + "</code></pre>")
                i = j + 1; continue
            if stripped.startswith("#"):
                flush()
                m = _HEADING.match(stripped)
                if not m:
                    raise MarkdownError(f"a heading is # to ####, then a space: {stripped[:60]}")
                level, title, given = len(m.group(1)), m.group(2), m.group(3)
                hid = heading_id(level, title, given)
                out.headings.append((level, hid, re.sub(r"[`*]", "", title)))
                parts.append(f'<h{level} id="{hid}">{inline(title, resolve, out.hrefs)}</h{level}>')
                i += 1; continue
            if stripped.startswith("|"):
                flush()
                j = i
                while j < len(lines) and lines[j].strip().startswith("|"):
                    j += 1
                rows = [_cells(r) for r in lines[i:j]]
                if len(rows) < 2 or not all(re.fullmatch(r":?-{3,}:?", c) for c in rows[1]):
                    raise MarkdownError(f"a table needs a header row and a |---| row: {lines[i][:60]}")
                width = len(rows[0])
                if any(len(r) != width for r in rows):
                    raise MarkdownError(f"a table row has the wrong number of cells: {lines[i][:60]}")
                head = "".join(f"<th>{inline(c, resolve, out.hrefs)}</th>" for c in rows[0])
                body = "".join("<tr>" + "".join(f"<td>{inline(c, resolve, out.hrefs)}</td>" for c in r) + "</tr>" for r in rows[2:])
                parts.append(f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
                i = j; continue
            if stripped.startswith(">"):
                flush()
                j = i
                while j < len(lines) and lines[j].strip().startswith(">"):
                    j += 1
                inner = [re.sub(r"^\s*> ?", "", r) for r in lines[i:j]]
                parts.append("<blockquote>" + blocks(inner) + "</blockquote>")
                i = j; continue
            if _ITEM.match(line):
                flush()
                ordered = bool(_ITEM.match(line).group(2))
                items, j = [], i
                while j < len(lines):
                    m = _ITEM.match(lines[j])
                    if m and bool(m.group(2)) == ordered:
                        items.append([m.group(3)])
                        j += 1
                    elif lines[j].startswith("  ") and lines[j].strip() and items:
                        if _ITEM.match(lines[j].strip()):
                            raise MarkdownError(f"lists don't nest: {lines[j].strip()[:60]}")
                        items[-1].append(lines[j].strip())
                        j += 1
                    else:
                        break
                tag = "ol" if ordered else "ul"
                first = int(_ITEM.match(line).group(2)) if ordered else 1
                start = f' start="{first}"' if first != 1 else ""
                parts.append(f"<{tag}{start}>" + "".join(f"<li>{inline(' '.join(it), resolve, out.hrefs)}</li>" for it in items) + f"</{tag}>")
                i = j; continue
            if re.match(r"^\s+(?:-|\d+\.) ", line):
                raise MarkdownError(f"lists don't nest: {stripped[:60]}")
            if stripped.startswith("<") or _RULE.match(stripped):
                raise MarkdownError(f"not supported (raw HTML or a rule): {stripped[:60]}")
            para.append(stripped)
            i += 1
        flush()
        return "".join(parts)

    out.html = blocks(text.split("\n"))
    return out
