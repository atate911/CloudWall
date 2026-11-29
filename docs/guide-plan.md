# The CloudWall guide: plan

## Context

CloudWall has no documentation inside the app. Nothing on the wall or the control board links to
any; the README (about 8,800 words) holds feature descriptions found nowhere else, misses whole
features (the Scanner tab, kiosk quiet hours, most of the control board), and in places disagrees
with the code. The owner built a wiki for screentime-manager (60 pages, 55,000 words) that worked
very well and wants the same for CloudWall: planned first, organized so nothing is missed, each
page with the right scope and depth, and with real care over quality and tone of writing.
Screentime is an example of scope, tone and what works, not a template.

Decisions already made by the owner:

- **Voice:** CloudWall's plain voice, plus worked examples and a short reasoning section where a
  design choice matters.
- **Quality gate:** a written style guide and three finished sample pages, reviewed by the owner,
  before the bulk is written.
- **Access:** owner only, behind the control board's sign-in.
- **README:** slimmed once the guide covers it; the guide is the one home for each fact.
- **Spelling:** American English throughout the guide (color, center, gray). Where a screen's own
  words are British, the guide quotes them exactly inside bold or quotation marks.

## Status

Steps 0 and 1 are done: the plan, the style guide and the corrections; then the engine, the layout,
the navigation with all 77 pages as titled stubs, the three generated pages (every setting, every
problem, the command line) and the tests. Step 2, the three calibration pages, is written and has
passed an accuracy review by a fresh reader; it waits for the owner's review before the style
guide is revised and step 3 starts.

## What the research found

**Why the screentime wiki reads well.** It was written to explicit rules (in its
`docs/EXTENDING.md` and `docs/BRANDING.md`), edited in two passes, and guarded by tests. Its best
page, `model/time-bank.md`, averages 19 words a sentence with no code identifiers. The habits worth
keeping: one organizing idea per page stated in the first sentence; overview first, then detail;
each fact has one home and everything else links to it; worked examples with real numbers; limits
stated flatly; reasoning given as "the choice, and the failure it avoids"; exact on-screen labels;
symptoms written the way the reader would say them.

**Where it slipped, so we design against it:** facts that drifted (counts, versions, renamed
pages); "now / no longer" narration; near-duplicate passages on sibling pages; a five-page
template forced onto a thin topic; one word used for three things; internal design words ("hero
card", "shelf") in reader copy; table cells grown into paragraphs; two see-also mechanisms; tic
words ("deliberately", "by design", "simply").

**What CloudWall gives us that screentime lacked:** its facts already live as data
(`core/troubles.py`: 65 problems with causes and steps; `core/schema.py` + `core/config.py`: every
setting's words, default and range; `operate/cli.py`: the commands). Reference pages can be
generated, and numbers in prose can be pulled from the code.

**Things in the existing docs that the code contradicts** (fix in step one; never write guide
pages from the README): stations report every 20 s, not every minute; ARCHITECTURE says owner
sign-in is "planned"; `storage.low` cites a `cloudwall help storage` command that doesn't exist;
`receiver.no-decoder` cites a removed `tools/adsb_check.sh`; `receiver.moved` is never raised; the
README says "route unverified" where the screen says "Listed route doesn't match where it's flying".

## The reader

One reader in three situations. Each page is tagged with one, shown as a badge:

- **At the wall**: the owner learning what the screens say, and able to explain them to the house.
- **At the control board**: choosing settings, reading a problem card.
- **At a terminal**: installing, upgrading, setting up a Pi. Comfortable with `sudo`, not with Python.

And a depth: **Overview**, **How-to**, or **In depth**. Developers keep ARCHITECTURE.md, API.md,
ROADMAP.md and CLAUDE.md; one guide page maps to them.

## The writing standard (becomes `docs/guide-style.md`)

**Voice**
- Plain present-tense sentences. "CloudWall" is the subject; "you" is the owner. No "we".
- Aim for 20 words a sentence or fewer, 90 words a paragraph or fewer.
- Say what happens and what it means for the house in the same paragraph. A mechanism with no
  consequence is cut.
- Describe how things are. Never "now", "no longer", "new", "currently", "so far".
- No marketing words, no exclamation marks, no "Note:" or "Tip:" boxes, no "simply", "just",
  "deliberately", "by design". A warning is an ordinary sentence with its reason attached.
- Warmth comes from exact, concrete detail. No jokes for their own sake.

**Words**
- One word per thing, from a fixed list kept in the style guide: wall, wall panel, control board,
  place, feed, station, stick, flight card, overhead, flyover, worth a look, private link, owner.
- Never the code's internal names in prose (hero, kiosk, scope, density, hush, coasting). The
  reader's word is the one on the screen.
- **Bold means "these exact words are on the screen"** and nothing else. Italics for emphasis.
  Quotation marks for sentences the screen says. `Code` for things typed or found in the settings
  file, and only on control-board and terminal pages.
- A term a newcomer wouldn't know links to the glossary the first time it appears on each page.

**Page shape**
1. `# Title`: a plain noun phrase, the same words as the nav.
2. `## Overview`: first sentence states the page's one idea. Second paragraph says what the page
   covers and which page owns each neighboring topic. A reader can stop here.
3. Body sections in the order the reader meets things (screen order, or cause then effect). Each
   opens with a sentence that summarizes it.
4. `## When it looks wrong`, where relevant: symptoms in the reader's words, each linking to its
   entry in *Every problem* by code. Steps are never copied.
5. `## Why it works this way`, only where a real choice was made: two to four short paragraphs,
   each "the choice, and what would go wrong otherwise".
6. Nothing after that: see-also comes from the nav file only.

**Devices**
- Every rule with numbers gets a worked example with real ones, in a blockquote starting
  **Example.**
- Tables only for short parallel facts; a cell over about 25 words becomes prose.
- Limits get their own plain statement ("CloudWall can't see an aircraft that sends no position").
- Procedures are numbered steps, one action each, ending with how to check it worked.
- A fact has one home. Elsewhere it is one sentence and a link.
- Numbers that come from the code are written as `{=name}` and filled in from the code (below).

**Length:** section index 100–250 words; overview 300–700; how-to 400–1,000; in depth 900–1,800.
A page that needs more is two pages. A page that can't reach 250 is a section of another.

**Three calibration pages** set the bar and are named in the style guide as the examples to match:
*What the colors and marks mean* (at the wall, overview), *Setting up a station* (terminal,
how-to), *What each aircraft is doing* (in depth, with worked examples and a reasoning section).

## The pages (about 75)

Section titles are plain phrases. Each section has a short index page that ties its ideas together
in one paragraph, then lists its pages.

**Start here.** What CloudWall is and isn't, the ways in, where to go when something is wrong.

**1. Reading the wall** (at the wall)
1. What the colors and marks mean
2. The headline and the next ten minutes
3. Simple and Detailed
4. Desktop, phone and wall panel (incl. quiet hours)
5. The radar: Chart style (layers, key, tracks, range, labels)
6. The radar: ATC style
7. The Map and Sky views (incl. the phone compass)
8. The flight card (why this aircraft, route states, figures, photo and drawing, following a flight)
9. About a type (the dialog)
10. The side view along the runways
11. Worth a look: emergencies, medical flights, military, rare types
12. When the sky is quiet (the slides)
13. The Board tab
14. The Weather tab (incl. contrails, flight restrictions, sun and moon)
15. The Logbook tab
16. The Scanner tab
17. Places on a screen (the menu, Set a location)
18. When a screen looks wrong (faded, cleared, "Position estimated", the red banner, the chips)

**2. How it works** (control board; mostly in depth) — owns the facts the other sections link to
1. The big picture: one update, start to finish
2. Places
3. Where positions come from (feeds, the order, combining, the real timings)
4. What each aircraft is doing (arriving, departing, local, passing; runways in use; landing order)
5. Overhead, and what goes in the logbook (passes, badges, seats)
6. Routes: free, checked, and paid (the distrust rule; the allowance arithmetic, worked)
7. Only while someone is looking
8. How CloudWall checks itself (every 30 s; "stopped" vs "looks right, isn't"; self-repairs; history)
9. What is kept, and for how long
10. Who can open what (screens, private link, owner, stations)
11. Where the data comes from (sources and licences)

**3. Receivers and the radio** (terminal and control board)
1. Your own receiver, and reading its reception
2. Stations: what they are and what they report
3. Setting up a station
4. The tunnel from the receiver
5. Keeping a receiver healthy
6. Coverage3D
7. The airband radio: what it hears and with what hardware
8. Setting up the radio (sticks, channels, groups, parked or scan)

**4. The control board** (control board; how-to) — tours that link to sections 2 and 3 for the why
- Using the board (sign-in, search, how a setting is changed, the restart bar, problem cards)
- One page for each menu entry, under its exact label: Overview, Stations, ADS-B, Radio, Feeds,
  Location, Routes, Display, Access, Backups, Health, All settings, System

**5. Running it** (terminal)
1. Installing
2. A wall panel on its own screen
3. The settings file
4. Upgrading and going back
5. Backing up and restoring
6. Fixing problems (`cloudwall doctor`, `--fix`, the report, a symptom table)
7. The root helper
8. Watching from outside the house (private link, a domain name, Caddy)
9. Alerts on your phone
10. The owner's password
11. Taking CloudWall off a machine
12. Changing the built-in tables (seats, airlines, small fields, helipads, type write-ups, drawings)

**6. Reference**
- Every setting (generated) · Every problem (generated) · The command line (generated, plus examples)
- Addresses and what can be added to them (`/kiosk`, `?mode=`, `?view=`...)
- Glossary in three tiers: CloudWall's own words; aviation; radio, receiver and machine
- How do I…? (task index in the reader's words, deep-linked)
- For developers (map to ARCHITECTURE, API, ROADMAP, CLAUDE)

Each page's entry in the nav file records: title, who, depth, see-also, and **sources** (the code
files it describes). Sources drive the fact-gathering and the later accuracy checks.

## The engine

Owner-only means the guide is served through the control board's code, like the receiver relay.

- **Content:** `cloudwall/guide/` holds `.md` pages, `_nav.json` and images (no Python, so the
  layer test is untouched). Add `GUIDE` to `cloudwall/core/paths.py`; add the patterns to
  `pyproject.toml` package-data (`PackagingTest` in `tests/test_server.py` enforces it).
- **Renderer:** `cloudwall/serve/markdown.py`, standard library only (`html.escape`). A fixed
  subset: headings with ids (and optional `{#id}`), paragraphs, bold, italic, code, links, images,
  lists, tables, fenced code, blockquotes. Anything else fails a test.
- **Pages and generated reference:** `cloudwall/app/guidebook.py` (app layer, so it may import
  `core.troubles`, `core.schema`, `core.config` and `operate.cli`). It loads the nav, renders a
  page into the chrome, builds the three generated pages, and fills `{=name}` values from a table
  of named facts read from the code (setting defaults and ranges, and constants such as
  `watch.DOWN_AFTER_S`). An unknown name fails a test.
- **Route:** in `cloudwall/serve/server.py` `do_GET`, before the static-file block: `/guide`
  redirects relatively to `guide/`; `/guide/...` goes to `srv.admin`, checked the way
  `admin.relay` is (`cloudwall/app/admin.py`), answering "Sign in on the control board first" with
  a link otherwise. All links are written relative to depth so they work under `/k/<key>/` and
  behind Caddy.
- **Chrome:** plain HTML and one stylesheet using the control board's colors and fonts, light and
  dark. Sidebar from the nav, breadcrumbs, who/depth badges, "On this page", previous and next
  within a section, see-also, "Back to the control board". Works without JavaScript.
- **Later:** search (server-side; every word must match; titles rank first), and
  `tools/guide_shots.py`, which starts `--demo` the way `tests/test_browser.py` does and takes
  screenshots at the sizes in `tests/browser_smoke.js`, so pictures are regenerated, not hand-kept.

## Links from the app

All slugs the page scripts use live in one map, `cloudwall/web/js/admin/guide.js`, so a test can
check every one.

- Control board rail footer: **Guide** (`admin.html`).
- Each board page's heading: a link to its guide page (`web/js/admin/parts.js` `head()`).
- Each setting's help: "More in the guide" (`web/js/admin/controls.js` `fillHelp()`).
- Each problem card, and Health's "Known problems": a link to that code in *Every problem*
  (`parts.js` `trouble()`, `pages/health.js`).
- The board's search: guide pages appear among the results (`finder.js`).
- The wall's settings menu: a **Guide** row (`index.html`, `app.js`); it asks for sign-in.
- The terminal: `cloudwall doctor` and `install` end with the guide's address.
- Problem steps that name missing commands are corrected to point at the guide.

## Tests (`tests/test_guide.py`)

- Nav and files match; every page is in the nav; every nav source file exists.
- Every internal link and anchor resolves, generated pages included.
- Every problem code and settings section has an anchor; every slug in `guide.js` resolves.
- Only the supported Markdown subset is used; every `{=name}` is known.
- The guide answers only for the owner, refuses path traversal, and works under the private link.
- Style checks a machine can do: banned words ("now", "no longer", "simply", "we "...), paragraphs
  over 90 words, a page without `## Overview`, page length outside its depth's range.
- On control-board pages, every bold phrase appears verbatim in the board's words
  (`schema.py`, `web/js/admin/`, `admin.html`); on wall pages, in `index.html` or `web/js/`.
- `tools/guide_check.py` (not a test): lists pages whose source files changed after the page did.

## How each section gets written

1. **Fact sheet** from the section's source files: behaviors, numbers, limits, exact labels,
   problem codes. Written from the code, never from the README.
2. **Outline for the owner:** each page's title, its one-sentence idea, its headings, and what it
   leaves to other pages. Agreed before any prose.
3. **Draft**, to the style guide and against the three calibration pages.
4. **Accuracy review** by a fresh reader given only the page and the code.
5. **Editorial review** against the style guide; read aloud for rhythm.
6. **Check in the app** against `--demo`; tests; then link the app's surfaces to the new pages.
7. **Owner reads the section.** Corrections that are really rules go back into the style guide.

## Order of work

| Step | What | Gate |
|---|---|---|
| 0 | This plan into `docs/guide-plan.md`; `docs/guide-style.md`; fix the doc/code mismatches listed above | |
| 1 | Engine, chrome, nav with all ~75 pages as titled stubs, the three generated pages, tests | Owner looks at the skeleton |
| 2 | The three calibration pages | **Owner reviews; style guide revised** |
| 3 | Links from the app | |
| 4 | Section 2, How it works (owns the facts) | Owner reads each section |
| 5 | Section 1, Reading the wall | " |
| 6 | Section 5, Running it | " |
| 7 | Section 3, Receivers and the radio | " |
| 8 | Section 4, The control board | " |
| 9 | Glossary (grown throughout) and How do I…? finished; search; screenshots | |
| 10 | README slimmed; ARCHITECTURE and CLAUDE.md updated, with the rule "a change in behavior updates its guide page in the same commit" | |

Each step is its own commit or small run of commits on `claude/sleepy-bardeen-2gznnv`.

## Checking the work

- `python3 -m unittest discover -s tests` (includes `test_guide.py`, `test_layers.py`, packaging).
- `CLOUDWALL_BROWSER_TESTS=1 python3 -m unittest discover -s tests` after touching `cloudwall/web/`.
- `python3 -m pyflakes cloudwall tests tools` and `npx eslint cloudwall/web/js`.
- `python3 -m cloudwall --demo --port 5050`, then open `/guide/` on the machine itself (local
  counts as the owner when no password is set): walk the sidebar, follow links from a problem card
  and a setting's help, try it under a private link, in light and dark, at phone width.
- For each written page: the accuracy review's findings are resolved, and the owner has read it.
