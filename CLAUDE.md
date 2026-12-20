# CloudWall: notes for an AI session

Self-hosted flight-tracking wall display. A Python server polls ADS-B feeds, builds "the board" for
each watched place and serves a no-build web page. `coverage3d/` is a separate program for the
receiver Pi.

## Rules that are decisions, not accidents

- **Python standard library only** at runtime; **no build step** for the page (plain ES modules).
  No new dependencies; `eslint` and `pyflakes` are CI-only.
- **The display only draws.** Anything worked out (categories, words, landing order) is done in
  the server and sent; the page formats it.
- **Missing or old data is said, never shown as nothing.** No flight data isn't an empty sky, an
  unreported wind isn't calm, a restriction with unknown times isn't active.
- **Save, then change memory**, so a failed save changes nothing. Every file is written whole
  through `core/files.write_whole` (`tests/test_files.py` finds one written in place).
- **A place's days and hours are in its own time zone** (`core/days.py`), not the server's.
- **The page redraws under a finger**: a gesture's moves and lift are heard on the window.
- **Layers import downward only** (`tests/test_layers.py`): `core` < `reference` <
  `sense`/`gather`/`memory` < `picture`/`radio` < `serve`/`operate` < `app`; equal ranks don't
  import each other.
- **Owner-facing words are plain sentences** saying what happened and what to do; every known
  problem lives once in `core/troubles.py`.
- **Comments only for** a non-obvious why, units/format, or a constraint. No history, narration or
  restating code. Docs likewise: terse, current state only.

## Where things are

| For | Look in |
|---|---|
| Settings: defaults, types, ranges, file I/O | `cloudwall/core/config.py`; words in `core/schema.py` |
| A place's threads (feed, weather, extras) and state | `cloudwall/app/place.py` |
| Positions into the board | `cloudwall/picture/tracker.py`, `details.py`, `situation.py`; a screen's own viewpoint `viewer.py` |
| Feeds, weather, TFRs, tiles, paid routes | `cloudwall/gather/` |
| Logbook table and queries | `cloudwall/memory/store.py`, `logbook.py` |
| HTTP routes | `cloudwall/serve/server.py`; control board API `cloudwall/app/admin.py` |
| Install, upgrade, doctor, backup, root helper | `cloudwall/operate/` |
| Receiver stations (Pi side; wall's register) | `cloudwall/app/station.py`, `sense/station.py`; `memory/stations.py` |
| VHF airband radio (calls kept in `memory/calls.py`; Scanner tab `web/js/scanner.js`) | `cloudwall/radio/`; its README has the plan |
| Wall page | `cloudwall/web/index.html`, `css/`, `js/` (entry `app.js`; radar `scope.js`) |
| Control board | `cloudwall/web/admin.html`, `admin.css`, `js/admin/` |
| Aircraft side-view drawings (large data) | `cloudwall/web/js/profiles/`; format in `js/profiles.js` |

`ARCHITECTURE.md`: fuller map, threads/locks, where to add things. `ROADMAP.md`: planned stages.

## Things that must stay in step

- **`API.md` is enforced**: `tests/test_api.py` fails if the server sends a key the document
  doesn't list, or the reverse. Change both together.
- **A new setting**: default in `config.DEFAULTS` (or `OPTIONAL`), any range in
  `BETWEEN`/`CHOICES`, words in `schema.py` (a test checks).
- **A new problem code**: an entry in `troubles.CATALOGUE` with steps to fix it.
- **The control board's map is `schema.PAGES`** (groups, pages, which page shows each setting and
  problem); the page draws menu, titles and search from it. A new page needs an entry there and a
  module in `web/js/admin/pages/`; labels and "advanced" are the schema's. Words naming a page
  ("the Feeds page") are checked against it.
- **Logbook schema changes** are numbered migrations in `memory/store.py`.
- **`cloudwall/radio/predict.py` is groundwork** for following an aircraft across frequencies
  (ROADMAP stage 9); keep it.

## Checking a change

```
python3 tools/test.py                                         # whole suite, all cores, ~35 s on 4; no network
CLOUDWALL_BROWSER_TESTS=1 python3 tools/test.py               # plus the page in Chromium
(cd coverage3d && python3 -m unittest discover -s tests)
python3 -m pyflakes cloudwall tests tools coverage3d
npx eslint cloudwall/web/js coverage3d/coverage3d/web           # catches a forgotten import
python3 -m cloudwall --demo --port 5050                       # simulated traffic
```

`python3 -m unittest discover -s tests` is the same suite on one core (what CI runs). Run
independent checks in parallel. After anything under `cloudwall/web/`, run the browser tests:
`node --check` misses a missing import, and a broken module blanks the page. Tests are split by
area; shared helpers and the no-network guard are in `tests/support.py`.

A test that fails now and then is a bug until shown otherwise: find which (the runner's last line
names it) and why before running again. Test data holds still between updates. Reproduce a reported
problem before fixing it, and review a change as a whole before its pull request.

## Not checkable from a cloud session

Install, upgrade, rollback, restore and the root helper act on a real systemd machine: unit tests
use a pretend root, and CI's rehearsal job runs them for real. The receiver Pi and the tunnel only
the owner can check.
