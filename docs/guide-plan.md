# The CloudWall guide: a plan

A wiki-style guide to CloudWall, served by CloudWall itself, linked from the screens, the control
board and the terminal. This is the plan to build it from; it is meant to be edited as decisions
are made and sections are finished.

## What we take from the screentime-manager guide, and what we don't

Screentime-manager's guide (60 pages, about 55,000 words, `app/screentime/wiki/`) is the example
for scope, tone and what works. It is not a template: CloudWall has different readers, a different
shape, and a rule the other app didn't have (standard library only).

**What worked there, and carries over:**

- **Every page opens with a plain overview, then gets more specific.** A reader can stop after the
  first section or read on for the detail and the reasoning. This is the single most important
  habit.
- **Each topic is told in full on exactly one page.** Other pages give it a sentence and a link.
  This is what kept 60 pages from contradicting each other.
- **Section index pages are short and connect the nouns.** "The pieces" ties child, budget,
  device, session, bank and request together in one paragraph, then lists the pages. The reader
  gets the conceptual picture before the detail.
- **Worked examples use real numbers.** The time-bank page shows what 40 minutes saved at ×1.25
  becomes on each night, rather than describing compounding in the abstract.
- **Several ways in:** read inward for understanding, operator material for running and fixing,
  plus a glossary and a "How do I…?" task index for looking things up.
- **The app links into the guide at the moment someone needs it.** A logged problem maps to a
  troubleshooting anchor; a settings shelf has "How it works"; the login shows a recovery link
  after two wrong PINs.
- **It is public.** A parent who is locked out can still reach the recovery page.
- **Tests keep it whole:** the nav file matches the files on disk, and every internal link and
  `#anchor` resolves.
- **It was built in phases:** first the engine, the skeleton and the few pages that matter most,
  then the content section by section.

**What went less well, and what we'll do instead:**

- **Drift.** Screentime needed a full accuracy pass across 53 pages (schema version, job count,
  renamed panels, a wrong CSRF description) and a second editorial pass for UI labels that no longer
  matched. CloudWall already keeps its facts as data: every problem in `core/troubles.py`, every
  setting's words in `core/schema.py`, the commands in `operate/cli.py`. **The reference pages
  should be generated from those at request time, not copied by hand,** so they can't drift. The
  hand-written pages explain and link to them.
- **Changelog narration** ("now does X", "no longer Y") crept in and had to be rewritten. The guide
  describes how things are, never how they changed. History belongs in git and ROADMAP.
- **Two audiences that blurred.** Screentime's "parent" and "sysadmin" badges were often the same
  person. CloudWall's split is clearer (see below), so the badges should mean something.

## Who reads it

1. **Anyone looking at the screens.** Someone in the house, or a guest, who wants to know what a
   colour, a number, a ring or a fading aircraft means. No terminal, no settings. Short pages,
   lots of pictures.
2. **The owner, at the control board.** Sets places, feeds, maps, the radio, the private link.
   Wants to know what a setting does, what it costs, and what to do about a problem card.
3. **The owner, at a terminal.** Installs, upgrades, restores, runs `cloudwall doctor`, sets up a
   receiver Pi or the radio. Comfortable with `sudo`, not necessarily with Python.

Developers (and AI sessions) keep `ARCHITECTURE.md`, `API.md`, `ROADMAP.md` and `CLAUDE.md`. The
guide links to them from one map page and does not repeat them.

Each page carries two tags in the nav file: **who** (`screens`, `owner`, `terminal`) and **depth**
(`overview`, `howto`, `deep`), shown as small badges.

## How the pieces fit: the guide's spine

The sections follow how CloudWall actually works, so reading them in order builds the right
picture:

> The **sky** is reported by **feeds** (a public aggregator, or the owner's own **receivers**).
> The **server** keeps a **board** for each watched **place**: it tracks every aircraft, works out
> what each is doing, in which order they land, and the words for it. The **screens** only draw
> what the server sends. The **owner** shapes all of it through the **control board** or the
> **settings file**, and CloudWall **runs** as a service on a machine that checks itself, backs
> itself up and says what's wrong in plain words.

## The sections and their pages

About 55 pages. Numbers are a target length in words, to keep scope honest: overview pages
300–700, how-to 500–1,200, deep dives 1,000–2,000. A page that wants to be longer is two pages.

### 1. Start here (`index`)
What CloudWall is, the ways in, and "something's wrong right now? go to *Fixing problems*". (300)

### 2. Reading the screens (who: screens)
The page people will reach most from the wall itself.

| Page | Covers |
|---|---|
| What the colours mean | Arriving, departing, local, passing; the magenta ring; landing numbers; why these four colours (day, night, colour-blind) |
| The headline and the phrases | "12 aircraft within 15 nm", the group phrases, Simple's short form |
| The next few minutes | The time line: over the house, landings, a medical flight reaching its hospital |
| Simple or Detailed | What each draws, and who each is for |
| The three layouts | Each layout, with a screenshot |
| The radar | `scope.js`: range rings, runways, trails, the layers |
| An aircraft's card | Route, type, side-view drawing, where to look in the sky |
| Worth a look | Emergencies, military, rare types, balloons, jets heard with no position, flight restrictions |
| Weather and runways | The airport's weather, runways in use |
| The logbook | What is logged, flyovers, a type's sightings |
| When it looks wrong | Fading (stale positions), cleared screen, "Position estimated", demo mode |
| The wall panel | `/kiosk`: no buttons, reading from across the room |

### 3. How it works (who: owner; mostly overview and deep)
The conceptual section: what the server works out, in words an owner can follow.

| Page | Covers |
|---|---|
| The big picture | One update, start to finish, at owner level (with a diagram) |
| Places | A house, an airport, more than one place; what belongs to a place and what to the whole process |
| Where positions come from | Feeds, the order they're tried, failing over, your own receiver vs. public |
| How an aircraft is understood | Category, landing order, the words: how the server decides, and its limits |
| Routes: free and paid | What free sources know, what Flightradar24/FlightAware add, the monthly allowance |
| Only while someone is looking | What runs all the time, and what only while a screen is open |
| What is kept | Logbook, caches, tiles, logos; where, how big, for how long |

### 4. Receivers, stations and the radio (who: owner/terminal)

| Page | Covers |
|---|---|
| Your own receiver | Why have one, what the board shows from it |
| Stations | What a station is, joining one to the wall, the wall's register |
| Setting up a station on a Pi | Step by step (howto) |
| Keeping a receiver healthy | Undervoltage, throttling, heat, a deaf or lagging receiver |
| Coverage3D | What it records, reading its page, installing it on the Pi |
| The airband radio | What it does today, hardware (one dongle, two, an Airspy), setting it up, channels, what is planned |

### 5. The control board (who: owner; howto)
One page per control-board page, in the order of its menu (Home, Places, Positions, Routes, Look,
Receiver, Radio, Stations, Access, Safekeeping, Health, Server, Settings). Each says what the page
is for, walks through it, and links each setting group to its entry in *Every setting*. Labels are
the board's exact words.

### 6. Running it (who: terminal)

| Page | Covers |
|---|---|
| Installing | What install does to the machine, step by step |
| The settings file | Where it is, how it's read, `.good` and `.before`, editing safely |
| Upgrading and rolling back | |
| Backing up and restoring | |
| Fixing problems | `cloudwall doctor`, `--fix`, problem cards, the symptom runbook, `cloudwall report` |
| The root helper | What it may do and why it exists |
| A private link, and watching from outside | The key in the address, the tunnel, Caddy |
| Alerts | What is sent, when, and where |
| Storage and caches | Disk use, the cache limit, moving storage |
| Taking it off | Uninstall, and what's left behind |

### 7. Reference (generated where possible)

| Page | Source |
|---|---|
| Every setting | **Generated** from `schema.SECTIONS` + `config.DEFAULTS`/`BETWEEN`/`CHOICES`: label, help, default, range, cost, `[section] key`, the control-board page |
| Every problem | **Generated** from `troubles.CATALOGUE`: title, what it means, causes, steps, one anchor per code |
| The command line | **Generated** from the argparse tree in `operate/cli.py`, plus hand-written examples |
| Glossary | Hand-written: ADS-B, readsb, nm, squawk, TFR, METAR, MLAT, station, place, board, feed... |
| How do I…? | Hand-written task index, grouped by goal |
| For developers | A map to ARCHITECTURE, API, ROADMAP, CLAUDE and the tests |

## The anatomy of a page

```
# Title

## Overview
Two to four paragraphs: what it is, why it exists, where you meet it. Enough to stop here.

## (The body)
More specific as it goes. Worked examples with real numbers. Screens' exact labels in bold.
A screenshot where a picture is quicker than words.

## When it goes wrong          (where relevant)
Links to the problems in *Every problem* by code, never a copy of their steps.

## Related                     (only if the nav's see_also isn't enough)
```

Tone is CloudWall's existing one: plain present-tense sentences saying what happens and what to
do. The guide is where the "why" goes. CLAUDE.md keeps comments short and code free of rationale,
so the reasoning behind a choice (why four colours, why failover in that order) belongs here.

## The engine (CloudWall's constraints shape it)

- **No `markdown` package.** Standard library only, so a small renderer for a fixed subset:
  headings with ids, paragraphs, bold/italic/code, links, lists, tables, fenced code, images.
  A test fails if a page uses Markdown outside the subset. It sits in `serve/` (it only formats).
- **Content** in `cloudwall/guide/` as `.md` files plus `_nav.json` (title, who, depth,
  `see_also`). Generated pages are Python functions in the same tree, registered by slug.
- **Route** `/guide/...`. It's served like the screens: no login, behind the private-link key
  when one is set. It shows no settings values, keys or positions.
- **Page chrome** in plain HTML/CSS/ES modules with the screens' fonts and colours, light and dark.
  No build step.
- **Search**, later: a small server-side index (all terms must match, title matches rank first).
- **Screenshots** made by a tool from `--demo` with the Chromium the browser tests already use
  (`tools/guide_shots.py`), so pictures are refreshed instead of left to go stale.

## Links from the app into the guide

This is where the guide becomes part of the product, not a side document:

- **Problem cards** on the control board and in `cloudwall doctor` output link to
  `/guide/reference/problems#<code>`. Because the page is generated from the catalogue, every
  code has an anchor (a test pins it).
- **Each setting's ⓘ help** gets "More in the guide", linking to the control-board page's guide
  entry and to *Every setting*.
- **The wall**: the colour key and "About" link to *Reading the screens*. On the kiosk there is no
  link; the board can show a QR code or the address.
- **The terminal**: `cloudwall doctor`, `install` and `upgrade` end with the guide's address on this
  machine.
- **The control board's menu** gets a Guide entry.

## Tests that keep it whole

- `_nav.json` and the files on disk match, and every page is in the nav.
- Every internal link and `#anchor` resolves, generated pages included.
- Every problem code and every settings section has an anchor, and every problem card's link
  points at one.
- Pages use only the supported Markdown subset.
- The route is reachable without a login, refuses path traversal, and 404s inside the chrome.
- (Possible) Bold UI labels in control-board pages exist in `schema.py` or the board's words, which
  is the drift screentime's editorial pass found by hand.

## How we write each section

Write from the code, not from the README. For each section:

1. **Fact sheet.** Read the modules that section covers and list what is true: behaviours, numbers,
   limits, labels, problem codes. This is where errors get caught before they're written up.
2. **Outline** each page against the anatomy above; agree scope (what's on this page, what's a link).
3. **Write.** Overview first, then the body.
4. **Check** against `--demo` and screenshots, then run the tests.
5. **Link** the app's matching surfaces to the new pages in the same change.

Then a standing rule for CLAUDE.md: **a change in behaviour updates its guide page in the same
commit**, the way `API.md` is kept in step today.

## Phases

1. **Engine and skeleton.** Renderer, route, chrome, nav, the tests above, *Start here*, and empty
   section indexes. The two generated pages (*Every setting*, *Every problem*) and the command
   line. One finished page per depth to set the bar: *What the colours mean* (overview),
   *Setting up a station on a Pi* (howto), *The big picture* (deep).
2. **Links from the app.** Problem cards, setting help, doctor output, the menu entry.
3. **Content, in order of who needs it most:** Reading the screens, then Fixing problems and the
   rest of Running it, then the control board, How it works, and Receivers/stations/radio.
4. **Ways in:** glossary, How do I…?, search, screenshots tool.
5. **Fold the README in.** The README's feature prose (about 600 lines) moves into the guide; the
   README keeps what CloudWall is, a quick install and a link.
6. **Accuracy pass** before each release, helped by the generated pages and tests.

## Decisions to make

- **Name and address:** "Guide" at `/guide` (proposed).
- **Public:** served like the screens, with no login (proposed). It holds nothing private.
- **README:** slim it once the guide covers it (proposed), or keep both.
- **Coverage3D:** a section of this guide (proposed), or its own docs on its own page.
- **Screenshots in the repo:** PNGs add weight; WebP at modest size, regenerated by the tool.
