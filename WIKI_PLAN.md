# CloudWall wiki: plan

A plan for building a complete, well-linked help wiki for CloudWall, modelled on what worked in
the screentime-manager wiki (59 pages, ~55,000 words, served inside the app at `/admin-wiki`).

## 1. What worked in screentime-manager, and how it carries over

| What worked there | Why it worked | CloudWall version |
|---|---|---|
| **Pages are Markdown files shipped inside the app**, rendered on request (cached by mtime), public, never showing live secrets | The docs can't drift from the version that's running; no separate site to host | Same: `cloudwall/wiki/*.md`, served by `serve/`. See decision A: no Markdown library is allowed, so we need a small stdlib renderer |
| **One `_nav.json` tree** giving each page a title, an *audience* (parent / administrator / everyone), a *depth* (overview / how-to / deep dive) and `see_also` links | Readers can see at a glance whether a page is for them, and the sidebar, badges and "related" lists all come from one file | Same. Audiences become *owner*, *viewer*, *station operator*, *developer*. Depths unchanged |
| **Every page opens with a plain overview, then gets more specific** | You can stop after the first section or keep going | Page template below makes this a rule |
| **"Every topic is told in full on one page; other pages give it a sentence and a link"** | No contradictions, one place to fix | Same rule, and it matches `troubles.py` ("every known problem lives once") |
| **Section indexes** that explain *why the section exists* and list its children | Orientation before detail | Same |
| **A fixed six-page set for each outside service** (overview, how communication works, setup, capabilities and limits, security and privacy, compatibility and migration), and one page for minor ones | Big integrations get the same questions answered in the same order; small ones aren't padded | Same pattern for the ADS-B feeds, the paid route providers and the receiver/stations; one page each for weather, TFRs, tiles and logos |
| **A glossary** whose terms auto-expand as hover text everywhere, plus links to it on first use | Jargon never blocks a reader | CloudWall has a lot of jargon (ADS-B, METAR, TFR, squawk, readsb, rtl_airband, CWT, WAF...): very worthwhile |
| **A "How do I…?" task index** grouped by goal, deep-linking to anchors | Most readers arrive with a task, not a topic | Same |
| **Site search** across all pages (title matches outrank body matches, snippets, escaped) | Finds a setting name or error message | Same |
| **In-app links**: the Diagnostics page maps each logged problem to a troubleshooting anchor; the Time bank settings page has "How it works" | The app teaches from where you're standing | The strongest fit: `troubles.CATALOGUE` (65 problems) and `schema.py` (every setting) already hold the words, so each can carry a wiki anchor |
| **Tests that guard the wiki**: nav matches files on disk, every internal link and anchor resolves, path traversal is blocked, search behaves, and the config surface is pinned to the operations page | A wiki this size rots without enforcement | Same, plus coverage tests (section 5) |
| **A rule in CLAUDE.md** that a new config key must also be documented | Docs change in the same commit as code | Same, extended |

The one thing to avoid copying: the screentime wiki is almost entirely hand-written, so a
reference like "every setting" has to be kept in step by hand and by a test. CloudWall already
holds that data in code, so the reference parts can be generated at request time (section 4).

## 2. The conceptual picture the wiki should teach

A reader should come away with this model, and the section order follows it:

1. **What it is.** A wall display of the aircraft overhead for one or more watched places. One
   Python process, one web page, a SQLite logbook per place.
2. **The display only draws; the server works everything out.** So the wiki explains
   "what you see" and "why the server decided it" as two views of one thing.
3. **Three machine roles.** *Wall* (the server), *panel* (a screen on the wall, kiosk), *station*
   (the receiver Pi that hears aircraft and the radio). Plus the VPS/private-link arrangement.
4. **Data flows in from outside:** public ADS-B feeds, your own receiver, enrichment lookups, paid
   route providers, weather, restrictions, map tiles. Each has costs, limits and failure modes.
5. **It watches itself and explains itself in plain words:** the health watcher, incidents,
   `doctor`, the problem catalogue.
6. **It is run over time:** install, upgrade, rollback, backup, restore, the root helper.

## 3. Proposed structure (about 65 pages)

Slugs are relative to the wiki root. "Existing source" is where the material lives today, so
nothing is written from nothing and nothing is left behind.

### Start here
- `index`: ways in (understand / run or fix / look up), "locked out or nothing showing? start
  at Troubleshooting", how to read the pages.

### Overview: the big picture (owner, overview)
- `overview/what-it-is`: what CloudWall is and isn't, who it's for, the stance (stdlib only, no
  build, display only draws, plain words). Source: README top, CLAUDE.md decisions.
- `overview/how-its-built`: one process, threads per place, SQLite, the page. Source: ARCHITECTURE.
- `overview/layers-and-flow`: the layers and one update start to finish. Source: ARCHITECTURE.
- `overview/places-and-the-process`: what belongs to a place and what is shared. Source: ARCHITECTURE.
- `overview/machines-and-roles`: wall, panel, station, VPS, and how they connect.
- `overview/free-paid-and-only-while-watched`: the three classes of work, and what costs money.

### The wall page: what you see (owner/viewer, overview + how-to)
- `screens/index`, then one page each: `the-board` (hero, now overhead), `the-radar` (scope and
  ATC radar), `flight-card`, `map-and-layers`, `logbook-and-heatmap`, `weather-and-sky`,
  `emergencies-military-airspace`, `seats-and-aircraft-notes` (profiles, `about`), `three-layouts`,
  `wall-panel-and-kiosk`, `scanner` (radio on the wall page). Source: README "Screens", web/js.

### How it thinks: from positions to the board (owner, deep)
- `picture/index`, `tracker`, `details` (route, airframe, photo, arriving/leaving), `situation`
  (arrivals, landing order, what's worth a look), `medical-flights`, `logbook-rules` (what counts as
  a flyover and the badges), `tracks-and-heatmap`. Source: ARCHITECTURE, picture/ and memory/.

### Data in: what it touches (the six-page pattern where earned)
- `sources/index`.
- **ADS-B feeds** (six pages): public feeds and failover, your receiver, merging, how to choose.
- **Paid route providers** (six pages: Flightradar24, FlightAware): budget, back-off, privacy.
- **Receiver and stations** (six pages): the Pi, adsb.im, `install --role station`, joining,
  the feed tunnel, coverage3d, what each stick is for.
- One page each: `weather` (METAR/TAF, contrails), `restrictions` (TFRs), `tiles-charts-logos`,
  `enrichment-lookups` (adsbdb, planespotters), `bundled-data` (airports, airlines, types, CWT).

### Radio (owner, deep)
- `radio/index`, `hardware`, `setup-on-a-station`, `scanner-and-channels`, `calls-and-playback`,
  `following-an-aircraft` (marked planned, with the ROADMAP stage). Source: `radio/README.md`.

### The control board (owner, how-to)
- `board/index`, `signing-in`, then one page per `/admin` page: `home`, `places`, `positions`,
  `look`, `routes`, `receiver`, `stations`, `radio`, `health`, `access`, `server`,
  `safekeeping`, `settings`. Source: `web/js/admin/pages/`, `schema.PAGES`.

### Running it over time (owner/administrator, how-to)
- `operations/index`, `install`, `the-config-file`, `upgrade-and-rollback`, `backup-and-restore`,
  `doctor-and-report`, `health-watcher-and-incidents`, `troubleshooting` (all 65 problems,
  anchored by code), `private-link-and-caddy`, `systemd-and-the-root-helper`,
  `rebuild-from-scratch` (the rebuild inventory from the ROADMAP), `command-line`.

### Security and privacy (everyone → administrator)
- `security/model`, `owner-and-viewers`, `private-link-keys`, `what-leaves-the-house`,
  `data-and-retention`, `hardening-and-uninstall`.

### Reference
- `reference/glossary`, `reference/tasks` ("How do I…?"), `reference/settings` (generated),
  `reference/problems` (generated index into troubleshooting), `reference/commands`,
  `reference/files-and-folders`, `reference/dev-docs` (maps to API.md, ARCHITECTURE.md, the
  READMEs), `reference/extending` (adding a sensor, source, view or worker: ROADMAP stage 10).

## 4. Scope and depth rules

- **Page template:** one-paragraph plain overview; then *what you'll see / do*; then *how it
  works*; then *edge cases and limits*; then *see also*. A reader can stop after the overview.
- **Depth tag per page** (`overview`, `howto`, `deep`) and **audience tag** (`owner`, `viewer`,
  `operator`, `developer`); both shown as badges and used in search.
- **Length:** overviews 150-500 words, normal pages 500-2000, deep dives up to about 2500. Over
  that, split the page.
- **One home per fact.** Everything else gives it a sentence and a link. Nothing a setting or a
  problem says is copied; it is pulled from `schema.py` / `troubles.py`.
- **Words match the app.** Where the wiki names a setting, a page or a problem, it uses the
  words shown on the control board, so a reader can search for what they see.
- **Generated reference, written explanation.** Settings and problems are rendered from
  `schema.py` and `troubles.py` at request time, so they cannot drift; the explanatory pages
  (when to change it, what it means) are hand-written and link to the generated entry.
- **Honest about what is planned.** Radio following, Settings generation and station-serves-positions
  are marked *planned* with the ROADMAP stage, and a page says so at the top.
- **Comments rule respected:** this is the reader-facing home for explanation; code comments
  stay short.

## 5. How nothing gets missed: the coverage matrix and its tests

Start by writing an inventory file (`tools/` script output, checked in) that lists every item
needing a home, then tests keep it true:

| Inventory | Source of truth | Test |
|---|---|---|
| Every setting (15 sections, ~90 keys) | `config.DEFAULTS`, `schema.py` | Each has an anchor in `reference/settings`, plus a "when to change it" mention on at least one hand-written page |
| Every problem code (65) | `troubles.CATALOGUE` | Each has a troubleshooting anchor; the Health page and `doctor` link to it |
| Every CLI command (`install`, `upgrade`, `rollback`, `uninstall`, `doctor`, `backup`, `restore`, `report`, `owner`, `station ...`) | `operate/cli.py` | Each appears on the command-line page |
| Every control board page (13) | `schema.PAGES`, `web/js/admin/pages/` | One wiki page each, with the board's own name |
| Every module in the ARCHITECTURE table | `ARCHITECTURE.md` | Each is mentioned in at least one wiki page or the dev-docs page |
| Every API route | `API.md` (already pinned) | Dev-docs page links to it; no duplication |
| Every wiki link and anchor | the pages | Internal links and anchors resolve (as in screentime-manager) |
| Nav matches files | `_nav.json` and disk | Same as screentime-manager |

## 6. Linking the wiki into the app

- Control board: each page gets a quiet "Help" link to its wiki page; each setting's help text
  gets "More" to its anchor; each Health/Incident row links to its troubleshooting anchor.
- Wall page: a small "About this display" entry (and the scanner and layout controls) linking to
  the matching screen page.
- CLI: `cloudwall doctor` and `report` print the wiki address of each problem's page.
- README: shrinks to what it is, install in one screen, and a link to the wiki. README sections
  move into the wiki as their pages are written; none are left duplicated.
- Links are written relative, so they work behind the private link's `/k/<key>/` prefix.

## 7. Build order

0. **Foundation:** the renderer (a small stdlib Markdown subset: headings with ids, paragraphs,
   lists, tables, fenced code, links, emphasis, abbreviations), the route, `_nav.json`, sidebar
   and badges, search, glossary hover text, and the tests that guard them. Layer: `serve/`.
1. **Skeleton:** every page in the structure as a stub with title, audience, depth and a
   one-line purpose; the coverage inventory; the tests passing against stubs. This fixes the map
   before any prose is written.
2. **Overview, then the wall page and the control board** (what people meet first), moving
   README content as each page is written.
3. **How it thinks, and data in**, then **radio**, written from the code, not the old docs alone.
4. **Running it, then security**, ending with troubleshooting (all 65 problems).
5. **Reference:** glossary (grown as pages are written), task index (written last, when all
   anchors exist), generated settings and problems, extending guide.
6. **Link into the app**, then thin the README.
7. A read-through pass: every page against its code, and every claim marked planned checked
   against the ROADMAP.

Each step ends with the full test suite green, and each wiki page lands in the same commit as
any code change it describes (a CLAUDE.md rule to add).

## 8. Decisions to confirm

- **A. Renderer:** write a small stdlib Markdown renderer (recommended; keeps the "standard
  library only" rule) rather than pre-rendering HTML with a dev tool.
- **B. Home:** `cloudwall/wiki/` inside the package, served at `/help` (recommended), rather
  than `docs/`.
- **C. Who can read it:** open to anyone who can reach the wall (as in screentime-manager), and
  behind the private-link key where one is set. The pages never show live settings or keys.
- **D. Audience:** one wiki for owners first, with administrator and developer pages tagged, not
  separate wikis.
- **E. Depth of the radio and "planned" parts:** document what runs today; give planned work a
  short page that states what is and isn't built.
