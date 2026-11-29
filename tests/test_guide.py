"""The guide: its Markdown subset, its navigation and files, every link and anchor, the pages made from
the code, the style rules a machine can check, and who may open it."""
import http.client
import re
import unittest

from cloudwall.app import guidebook
from cloudwall.core import config, paths, schema, troubles
from cloudwall.operate import cli
from cloudwall.serve import markdown

import support
from test_admin import Served

setUpModule, tearDownModule = support.setUpModule, support.tearDownModule

REPO = paths.PACKAGE.parent
PAGES = [p for p in guidebook.Guide().nav()[2]]

BANNED = re.compile(r"\b(now|no longer|new|newly|currently|so far|recently|used to|simply|just|easily|of course|"
                    r"obviously|deliberately|seamless\w*|powerful|robust|effortless\w*|we|our|ours)\b|\bby design\b|"
                    r"\bon purpose\b|!|—|–", re.I)
LENGTH = {"overview": (300, 700), "howto": (400, 1000), "deep": (900, 1800)}


def words(text):
    return len(re.findall(r"\S+", text))


def style_problems(text, depth, section=False):
    """What a machine can say is wrong with a page's Markdown (the rest is for a reviewer)."""
    bad = []
    prose = re.sub(r"```.*?```", "", text, flags=re.S)
    prose = re.sub(r"`[^`]*`", "", prose)
    prose = re.sub(r"\*\*[^*]+\*\*|\"[^\"\n]*\"", "", prose)          # what the screen says is quoted, not written
    if not re.search(r"^## Overview$", text, re.M) and not section:
        bad.append("no Overview section")
    for m in BANNED.finditer(prose):
        bad.append(f"banned word or mark: {m.group(0)!r}")
    for para in re.split(r"\n\s*\n", prose):
        if not para.lstrip().startswith(("|", "#", ">", "-", "1.")) and words(para) > 90:
            bad.append(f"a paragraph of {words(para)} words: {para.strip()[:50]}")
    lo, hi = (100, 250) if section else LENGTH[depth]
    n = words(prose)
    if not lo <= n <= hi:
        bad.append(f"{n} words, outside {lo} to {hi}")
    return bad


class MarkdownTest(unittest.TestCase):
    def test_what_it_renders(self):
        r = markdown.render("# T\n\n## Overview\n\nA **bold** and *slanted* and `c<o>de` and [a link](x/y#z).\n\n"
                            "- one\n- two\n  continued\n\n1. a\n2. b\n\n| A | B |\n|---|---|\n| 1 | `a|b` |\n\n"
                            "> **Example.** Hi\n\n```\nx < y\n```\n\n### Named {#custom}\n")
        for want in ("<h1 id=\"t\">T</h1>", "<h2 id=\"overview\">", "<strong>bold</strong>", "<em>slanted</em>",
                     "<code>c&lt;o&gt;de</code>", '<a href="x/y#z">a link</a>', "<li>two continued</li>", "<ol><li>a</li>",
                     "<td><code>a|b</code></td>", "<blockquote><p><strong>Example.</strong> Hi</p></blockquote>",
                     "<pre><code>x &lt; y</code></pre>", '<h3 id="custom">Named</h3>'):
            self.assertIn(want, r.html)
        self.assertEqual([h[1] for h in r.headings], ["t", "overview", "custom"])
        self.assertEqual(r.hrefs, ["x/y#z"])

    def test_a_numbered_list_keeps_its_first_number(self):
        r = markdown.render("3. third\n4. fourth\n\ntext\n\n1. one\n")
        self.assertIn('<ol start="3"><li>third</li><li>fourth</li></ol>', r.html)
        self.assertIn("<ol><li>one</li></ol>", r.html)

    def test_text_is_escaped(self):
        r = markdown.render("A <script>alert(1)</script> & more.")
        self.assertNotIn("<script>", r.html)
        self.assertIn("&amp;", r.html)

    def test_repeated_headings_get_distinct_ids(self):
        r = markdown.render("## Same\n\n## Same\n")
        self.assertEqual([h[1] for h in r.headings], ["same", "same-2"])

    def test_a_resolver_rewrites_addresses(self):
        r = markdown.render("[a](b/c)", lambda href, image=False: "../" + href)
        self.assertIn('href="../b/c"', r.html)

    def test_what_is_not_supported_is_refused(self):
        for bad in ("<div>raw</div>", "---", "##### five", "#nospace", "```\nnever closed", "- a\n  - nested",
                    "| a | b |\n| 1 | 2 |", "| a | b |\n|---|---|\n| 1 |"):
            with self.assertRaises(markdown.MarkdownError, msg=bad):
                markdown.render(bad)


class NavTest(unittest.TestCase):
    def setUp(self):
        self.guide = guidebook.Guide()
        self.top, self.by, self.order = self.guide.nav()

    def test_files_and_pages_match(self):
        """A page that is written has its file, one that isn't has none, and no file is outside the navigation."""
        want = set()
        for p in self.order:
            exists = (paths.GUIDE / p.file).is_file()
            if p.stub or p.generated:
                self.assertFalse(exists, f"{p.slug} is marked not written (or made from code) but has {p.file}")
            else:
                self.assertTrue(exists, f"{p.slug} has no {p.file}")
                want.add(p.file)
        have = {str(f.relative_to(paths.GUIDE)) for f in paths.GUIDE.rglob("*.md")}
        self.assertEqual(have, want, "files in cloudwall/guide/ that no page names")

    def test_every_page_is_described(self):
        for p in self.order:
            self.assertIn(p.who, guidebook.WHO, p.slug)
            self.assertIn(p.depth, guidebook.DEPTH, p.slug)
            self.assertIn(p.status, ("", "stub"), p.slug)
            self.assertTrue(p.about.strip(), f"{p.slug} has no scope sentence")
            self.assertFalse(p.generated and p.stub, p.slug)
            if p.generated:
                self.assertIn(p.generated, guidebook.GENERATED, p.slug)
            self.assertRegex(p.slug, guidebook._SLUG, p.slug)
            self.assertTrue(p.slug == "index" or p.slug.split("/")[-1] in p.file, p.slug)

    def test_slugs_follow_the_tree(self):
        self.assertEqual(len(self.by), len(self.order), "a slug is used twice")
        for p in self.order:
            if p.parent is not None:
                self.assertTrue(p.slug.startswith(p.parent.slug + "/"), p.slug)

    def test_see_also_and_sources_exist(self):
        for p in self.order:
            for s in p.see_also:
                self.assertIn(s, self.by, f"{p.slug} points at {s}")
            for s in p.sources:
                self.assertTrue((REPO / s).exists(), f"{p.slug} names {s}")


class LinksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = guidebook.Guide()
        cls.by = cls.guide.nav()[1]
        cls.rendered = {p.slug: cls.guide.render(p) for p in cls.by.values()}

    def ids(self, slug):
        r = self.rendered[slug]
        return {h[1] for h in r.headings} if r else set()

    def test_every_link_and_anchor_resolves(self):
        for slug, r in self.rendered.items():
            if r is None:
                continue
            here = {h[1] for h in r.headings}
            for href in r.hrefs:
                if href.startswith(("http://", "https://", "mailto:", "board:", "wall:")):
                    continue
                path, _, frag = href.partition("#")
                if not path:
                    self.assertIn(frag, here, f"{slug}: #{frag}")
                    continue
                self.assertIn(path, self.by, f"{slug} links to {href}")
                if frag and not self.by[path].stub:
                    self.assertIn(frag, self.ids(path), f"{slug} links to {href}")

    def test_pages_render_for_their_depth(self):
        for p in self.by.values():
            html = self.guide.chrome(p)
            self.assertIn("<title>", html)
            self.assertIn('href="' + ("../" * p.slug.count("/") or "./") + '_style.css"', html, p.slug)


class MadeFromCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = guidebook.Guide()
        by = cls.guide.nav()[1]
        cls.ids = {name: {h[1] for h in cls.guide.render(by[slug]).headings}
                   for name, slug in (("settings", "reference/every-setting"), ("problems", "reference/every-problem"),
                                      ("commands", "reference/command-line"))}

    def test_every_setting_has_its_place(self):
        for sec in schema.SECTIONS:
            self.assertIn(sec.name, self.ids["settings"])
            self.assertIn(sec.page, guidebook.BOARD, f"[{sec.name}] is on a board page the guide doesn't know")
            for s in sec.settings:
                self.assertIn(guidebook.setting_anchor(sec.name, s.key), self.ids["settings"])

    def test_every_problem_has_its_place(self):
        for code in troubles.CATALOGUE:
            self.assertIn(guidebook.anchor(code), self.ids["problems"], code)
            self.assertIn(code.partition(".")[0], guidebook.FAMILIES, code)

    def test_every_command_has_its_place(self):
        for name in cli.COMMANDS:
            if name != "helper":
                self.assertIn(name, self.ids["commands"], name)
        self.assertTrue({"cloudwall", "station"} <= self.ids["commands"])

    def test_the_boards_page_names_are_the_boards(self):
        js = (paths.WEB / "js/admin/core.js").read_text()
        for label, _ in guidebook.BOARD.values():
            self.assertIn(label, js, f"the control board has no page called {label}")

    def test_every_board_page_has_a_guide_page(self):
        by = guidebook.Guide().nav()[1]
        for _, slug in guidebook.BOARD.values():
            self.assertIn("control-board/" + slug, by)


class FactsTest(unittest.TestCase):
    def test_numbers_come_from_the_code(self):
        d = config.DEFAULTS
        self.assertEqual(guidebook.facts("{=default tracking.radius_nm}"), str(d["tracking"]["radius_nm"]))
        self.assertEqual(guidebook.facts("{=default tracking.max_overhead_alt_ft|commas}"), f"{d['tracking']['max_overhead_alt_ft']:,}")
        self.assertEqual(guidebook.facts("{=const watch.DOWN_AFTER_S|minutes}"), "2")
        self.assertEqual(guidebook.facts("{=default flightradar24.safety_margin|percent}"), "15")

    def test_an_unknown_name_is_an_error(self):
        for bad in ("{=default nope.nothing}", "{=const nowhere.X}", "{=const watch.NOT_THERE}", "{=default home.name|commas}",
                    "{=default tracking.radius_nm|nohow}"):
            with self.assertRaises(guidebook.Missing, msg=bad):
                guidebook.facts(bad)


class LabelsTest(unittest.TestCase):
    """What a page puts in bold is what a screen says, word for word: when a screen's words change, the
    page that quotes them fails until it agrees."""

    @classmethod
    def setUpClass(cls):
        web = paths.WEB
        cls.wall = "".join(f.read_text() for f in [web / "index.html", *web.glob("js/*.js"), *web.glob("css/*.css")])
        cls.every = cls.wall + "".join(f.read_text() for f in [web / "admin.html", *web.glob("js/admin/**/*.js")]) \
            + (paths.PACKAGE / "core" / "schema.py").read_text()

    def test_bold_is_what_the_screen_says(self):
        guide = guidebook.Guide()
        seen = 0
        for p in guide.nav()[2]:
            if p.stub or p.generated:
                continue
            for phrase in re.findall(r"\*\*([^*]+)\*\*", guide.text(p)):
                if phrase.rstrip(".") == "Example":
                    continue
                seen += 1
                self.assertTrue(phrase in (self.wall if p.who == "wall" else self.every),
                                f"{p.slug}: **{phrase}** isn't on any screen")
        self.assertGreater(seen, 0)


class StyleTest(unittest.TestCase):
    def test_written_pages_follow_the_style(self):
        guide = guidebook.Guide()
        for p in guide.nav()[2]:
            if p.stub or p.generated:
                continue
            self.assertEqual(style_problems(guide.text(p), p.depth, section=bool(p.children)), [], p.slug)

    def test_the_checker_catches_what_it_should(self):
        page = "# T\n\n## Overview\n\n" + "It is simply new, and we like it! " * 3 + "\n\n" + "word " * 100 + "\n"
        bad = " ".join(style_problems(page, "overview"))
        for want in ("simply", "new", "we", "!", "a paragraph of", "words, outside"):
            self.assertIn(want, bad)
        self.assertIn("no Overview", " ".join(style_problems("# T\n\nText.\n", "overview")))
        plain = "\n\n".join(["A plain sentence about the house. " * 8] * 7)
        self.assertEqual(style_problems("# T\n\n## Overview\n\n" + plain, "overview"), [])
        self.assertEqual(style_problems('# T\n\n## Overview\n\nThe chip says "New type" and **Just passed**.\n\n' + plain, "overview"), [])


class ServeTest(Served):
    def fetch(self, path, headers=None):
        host, _, port = self.base.removeprefix("http://").partition(":")
        c = http.client.HTTPConnection(host, int(port), timeout=10)
        h = dict(headers or {})
        if self.cookie:
            h["Cookie"] = self.cookie
        c.request("GET", path, headers=h)
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, dict(r.getheaders()), body

    def test_this_machine_may_read_it_until_there_is_an_owner(self):
        self.serve()
        code, headers, body = self.fetch("/guide/")
        self.assertEqual(code, 200)
        self.assertIn(b"Start here", body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(self.fetch("/guide/_style.css")[0], 200)
        self.assertEqual(self.fetch("/guide/reading-the-wall")[0], 200)
        self.assertEqual(self.fetch("/guide/reference/every-problem")[0], 200)

    def test_a_visitor_is_sent_to_sign_in(self):
        self.serve()
        code, _, body = self.fetch("/guide/reading-the-wall/colors-and-marks", {"X-Forwarded-For": "203.0.113.9"})
        self.assertEqual(code, 401)
        self.assertIn(b"../../admin", body)
        self.assertNotIn(b"Start here", body)

    def test_with_an_owner_only_the_owner(self):
        self.serve(owner="correct horse battery")
        self.assertEqual(self.fetch("/guide/")[0], 401)
        self.assertEqual(self.fetch("/guide/_style.css")[0], 401)
        self.call("/api/admin/signin", {"password": "correct horse battery"})
        self.assertEqual(self.fetch("/guide/")[0], 200)

    def test_addresses(self):
        self.serve()
        code, headers, _ = self.fetch("/guide")
        self.assertEqual((code, headers["Location"]), (308, "guide/"))
        code, headers, _ = self.fetch("/guide/reading-the-wall/")
        self.assertEqual((code, headers["Location"]), (308, "../reading-the-wall"))
        code, _, body = self.fetch("/guide/no/such/page")
        self.assertEqual(code, 404)
        self.assertIn(b"isn't in the guide", body)
        self.assertIn(b'href="../../_style.css"', body)

    def test_nothing_outside_the_guide_is_served(self):
        self.serve()
        for path in ("/guide/img/../_nav.json", "/guide/img/%2e%2e/_nav.json", "/guide/img/../../__init__.py",
                     "/guide/_nav.json", "/guide/index.md", "/guide/../admin.html"):
            code, _, body = self.fetch(path)
            self.assertNotEqual(code, 200, path)
            self.assertNotIn(b'"tree"', body, path)

    def test_under_a_private_link_its_addresses_still_work(self):
        self.cfg_path.write_text(self.cfg_path.read_text() + '[server]\nkey = "tafo-kemi-luza-nobe"\n')
        self.serve()
        self.assertEqual(self.fetch("/guide/")[0], 401)
        code, _, body = self.fetch("/k/tafo-kemi-luza-nobe/guide/reading-the-wall")
        self.assertEqual(code, 200)
        self.assertIn(b'href="./_style.css"', body)
        self.assertIn(b'href="../admin"', body)
        self.assertEqual(self.fetch("/k/tafo-kemi-luza-nobe/guide")[1]["Location"], "guide/")


if __name__ == "__main__":
    unittest.main()
