# Architecture

One Python process; one page. Per watched place the server polls a position feed, builds the
board, logs flyovers to SQLite and serves JSON ([API.md](API.md)); the page polls `/api/state`
every 2 s and draws. Desktop, phone and wall panel are the same page with a different layout.

## Server (`cloudwall/`)

Layer ranks (`tests/test_layers.py`; equal ranks don't import each other): `core` 0 < `reference` 1
< `sense`, `gather`, `memory` 2 < `picture`, `radio` 3 < `serve`, `operate` 4 < `app` 5.

| Folder | Holds |
|---|---|
| `core/` | `config` (defaults, `check`, file read/write), `schema` (setting words, `PAGES`), `troubles` (problem catalogue), `health` (Findings; `Monitor` turns them into incidents), `db` (SQLite in WAL, numbered migrations on `user_version`, `cache` table of JSON by kind/key with `prune()`, unreadable file moved aside), `http` (`get_json`/`get_text`), `activity` (`Activity`: when a screen last asked), `keys` (private-link keys), `days` (a place's date and hour, in its airport's zone), `files` (`write_whole`: through a temporary file, synced, renamed), `geo`, `paths`, `logs` |
| `reference/` | Bundled tables: `airports`, `airlines` (`data/airlines.csv`), `aircraft` (`data/types.csv`, `cwt.csv`; `icon()` picks the radar kind), `seats`, `about` (`data/types/` write-ups, read once at start), `aggregators` (networks a receiver can share with), `drawings`; `placing` turns `[home]`, `[airport]`, `[[places]]` into one full config per place |
| `sense/` | `station.py`: a receiver Pi's own checks |
| `gather/` | `feeds` (`Feeds` with failover and rate spacing, `Merged` receiver + public, `Relay` via the station, `normalise()`, military heard), `demo`, `enrich` (`Enricher`), `live` + `flightradar24`/`flightaware` (paid routes; `LiveProvider` holds key, budget, back-off), `shared` (`Shared.once(key, max_age, fetch)`), `weather`, `weather_words` (the Weather tab's words), `explain` (METAR/TAF by group), `tfr`, `contrails`, `area` (airports around), `outlook` (GFS temps), `tiles`/`charts`/`logos` (disk-cached proxies), `feedcheck`, `frequencies` (airband frequencies near home) |
| `memory/` | `store` (`sightings`, logbook queries), `logbook` (which passes are logged, badges), `tracks` (trails, paths, heatmap; kept to 2× tracking radius), `incidents` (`health.db`), `stations` (register of stations), `calls` (radio calls: `calls.db`, `calls/`) |
| `picture/` | `tracker` (feed → board), `details` (airframe, photo, route checked against position, seats, local), `situation` (activity, landing order, notable), `medical` (incl. hospital helipads), `atc` (`/api/type`'s `now`, US rules), `viewer` (which point a screen is measured from, and the place that watches it), `look` (what a phone's Look up shows: what can be seen, likeliest first, and where to look) |
| `radio/` | Airband: `plan`, `airband` (rtl_airband config), `channels`, station side `receive`/`listen`/`segment`, `predict`; its README has the plan |
| `serve/` | `server` (`ThreadingHTTPServer`: API, tile/logo proxies, static page; `API` version), `access` (private link), `auth` (owner sign-in) |
| `operate/` | `cli`; `install`/`system` (idempotent, through a `System` over the real machine or a pretend root: tests, `--root`, `--dry-run`); `upgrade`, `backup`; `doctor`, `survey`, `repair`, `guide` (`doctor --fix`); `privatelink`, `caddy`; `helper` (root helper); `fleet` (`cloudwall types`) |
| `app/` | `main` (start-up; falls back on `config.toml.good`), `place` (`Place`, `Places`, `AnyActivity`), `roads` (`Roads`: temporary in-memory places around cars, not in `Places`), `watch` (health watcher, 30 s; safe repairs, systemd watchdog, `[health] notify_url`), `admin` (control board API, `screen_radio`), `feedboard`, `station`/`station_feeds` (on the station), `report` |

### Per place vs per process

| One per place | One per process (`gather/shared.py`, `app/main.py`) |
|---|---|
| Feed answer, tracker, board | Route/airframe/photo lookups and their cache |
| Logbook DB, heatmap, trails | Paid provider and its budget |
| Contrail and temperature forecasts | Airport weather and airports around (places may share an airport) |
| Followed flights, radar ranges | FAA restrictions, military feed (each place takes its share) |
| `Activity` | Tiles, charts, logos, reference tables |

### One update

1. `Place._poll` fetches within `tracker.fetch_radius()` (twice the tracking radius, or further
   while a screen asks) and calls `Tracker.update(raw, source, idle=..., contrails=...)`.
2. Geometry for each aircraft; split into within the radius and `beyond` (radar and Look up). A
   followed flight missing from the feed is dead-reckoned up to 30 s (`_coast`). Feeds drop fixes over
   60 s old; `Merged` moves a lagging one on to now for display. The logbook, heatmap and emergency
   count go by the fix as reported (`_fixes`), and one given again is no new observation.
3. For the ones that matter (ten nearest, due overhead, emergencies, followed, and what a phone's
   Look up shows or has next) `Details.fill` asks
   the `Enricher`; never blocks (uncached lookups queue and land in a later update). Routes are
   checked with `geo.route_plausible`; a paid route replaces the free one.
4. Under `Tracker.lock`: pick overhead (highest elevation, with hysteresis), `Logbook.record`,
   `Tracks.remember`, guess runway flow (`flow_log`), `situation.describe`, attach tracks, swap in
   the new lists.
5. `GET /api/state` → `Place.state()` with the screen's query (API.md): snapshot measured from its
   pin and viewpoint, plus `look`, weather, restrictions, heard, provider budget; the server adds
   map/chart settings and places.

### Threads and locks

- Per place: poller, weather, extras. Per process: `Enricher`'s two workers, a thread per HTTP
  request, the health watcher, Flightradar24's hourly usage check. All daemon. Constructors start
  nothing and fetch nothing: `Place.start()`, `LiveProvider.start()` do; a removed place's threads end,
  as do a car's (`Roads`) once it is out of it. `Roads.lock` is taken only by a car's request.
- Two poll failures kept apart: feed not answering (a warning as it starts, a note when it answers
  again; screens say offline after 30 s, or after 60 s for one gone quiet without failing, but not
  for a pause while no screen is open) vs failing to build the board (logged with traceback). One
  bad aircraft record is dropped, not the update.
- Shutdown: SIGTERM (`systemctl stop`) becomes a KeyboardInterrupt in the main thread, so
  `serve_forever` ends as for Ctrl-C; `main.close_up` then stops each place's threads (5 s in all)
  and closes every database, leaving no -wal file holding flyovers a copy of the file would miss.
- The store's lock is innermost: `Tracker.lock`, `Enricher.lock`, `LiveProvider.lock` may each be
  held while using the store, never the reverse, and none of the three while holding another.
  `Shared.once` locks per key around the fetch, so concurrent places wait for one answer.
- Aircraft dicts are built outside `Tracker.lock` and never mutated after the swap, so snapshots
  serialise without the lock.

### Rules the code keeps

- **Only while watched:** `Place.state()`/`weather_report()` touch `Activity`; after
  `idle_after_seconds` (90) the poller asks only the receiver (`when_idle = "log"`: public feed every
  15 s too) and weather, extras and paid lookups stop.
- **Paid lookups rationed:** only overhead, imminent or followed; once per flight (45 min) across
  places; counted before sending; never past the day's share of the budget.
- **One home per fact:** an airline is a line in `data/airlines.csv`, a type in `data/types.csv`.
  The page keeps no such tables; records carry shape, length, icon, colours, trouble code.
- **Bounded:** finished flyovers leave the working set, in-memory lookups capped, cache rows
  pruned; the watcher deletes flyovers past `[storage] keep_days` and calls past `[radio] keep_days`
  every 6 h.
- **Requests:** no user accounts on screens; the owner signs in for the board. `POST`/`DELETE
  /api/places` refused cross-site (`Origin`, `Sec-Fetch-Site`); bodies over 16 KB not read.
  Private link: with `[server] key` the server strips `/k/<key>/` and carries on (page URLs are all
  relative; no cookie); any path Caddy would map under `/k/` is judged by the key alone.

### Stored where

| Where | What |
|---|---|
| `cloudwall.db` (first place) | Its `sightings` and heatmap; plus shared lookup cache and the paid provider's daily usage |
| `cloudwall-<id>.db` | Each other place's logbook and heatmap. Each DB records its place (`claim`) and the zone its days are in. Named by `config.logbook_path`; `config.logbook_files` lists them all for backups, `cloudwall types` and the control board |
| `<logbook>-moved-<date>.db` | A logbook claimed over the tracking radius from its home, copied aside whole at start before its history is cleared (`place.take_logbook`) |
| `<file>.before-restore` | What a restore replaced (a logbook with its -wal and -shm), kept until the next restore (`backup.restore`) |
| `places.json` | Places added from a screen |
| `health.db`, `stations.json`, `calls.db` + `calls/` | Incidents, stations, radio calls |
| `tiles/`, `logos/` | Disk caches |
| `localStorage` `cloudwall.*` / `sessionStorage` `cloudwall.pin` | Per-screen settings / the tab's followed flight |

## Page (`cloudwall/web/`)

- `index.html`, `css/` (order: base, card, radar, tabs, desktop, kiosk, extras, weather, phone,
  picture, look, scanner), `js/` (entry `app.js`). Layout is a class on `<html>` (desktop, phone,
  kiosk; `car`, `land` with phone); same modules for all. On a phone `placePanels` (`app.js`) moves
  `#hero` into Look up and `#scope` into Around; `look.css` styles those two tabs, `phone.css` the
  rest. `util.isCar` knows a car's browser; `screen.html` is the device readout.
- `base.css` holds the palette (day/night), the type scale `--fs-xs`..`--fs-3xl` (all sizes but
  kiosk vh and radar SVG units), the segmented control and buttons. B612 for words, B612 Mono for
  codes (callsigns, airports, types, runways, raw reports); sentence case. `admin.css` reuses the hexes.
- Module ranks: `app` → displays (`hero`, `kiosk`, `emergency`, `board`, `logbook`, `places`,
  `weather`, `scope`, `about`, `scanner`, `lookup`, `around`) → shared (`parts`, `plate`, `icons`,
  `map`, `fresh`, `astro`, `sky`, `fx`, `divider`, `here`, `compass`) → `silhouette`, `profiles`,
  `util`.
- Non-obvious modules: `scope` radar + Map view + Sky view (static layer per update, one SVG group
  per aircraft moved every frame; `placeLabels` per update, `giveWay` per frame); `situation`
  (headline, groups, Simple's panel, `renderInto`/`keepFocus`); `profile` side view; `timeline`
  next minutes; `heat` heatmap; `key` the radar's legend; `routemap` card route map (`frame`,
  `pickCities`, `pickRegions`); `fresh` one shared fetch of slow data (≤1/min); `here` device
  location (sent as `at=`; `picture/viewer.py` decides what is measured from it); `compass` phone
  heading; `wxtime`/`wxsky`/`wxreports` Weather tab views; `plate`, `silhouette`, `profiles/`
  aircraft drawings; `divider` resizable dividers.
- Kiosk: nothing under 4% of screen height (`test_the_wall_panel` checks).
- Between updates the page dead-reckons from the feed's time (`status.updated`, not fetch time);
  countdowns use the same clock (`since(state)` in `util.js`).
- Control board: `admin.html`, `admin.css`, `js/admin/` (`pages/` one module per `schema.PAGES` page).

## Where to add things

- **Position source:** class with `name` and `fetch(lat, lon, radius_nm)` returning `normalise()`d
  dicts, in `gather/feeds.py`.
- **Something fetched now and then for a place:** a job in `Place._extras` setting a field, a key
  in `Place.state()`; through `Shared.once` if the same for every place.
- **Flight card field:** `Details.fill`, shown in `hero.js` (`renderFacts`), maybe `kiosk.js`.
- **Any answer key:** a row in API.md (else `tests/test_api.py` fails); removing or redefining one
  also raises `API` in `server.py`.
- **Airline:** a line in `data/airlines.csv`.
- **Aircraft type:** a line in `data/types.csv`, a write-up in `data/types/` (a test requires one)
  and its family in the right `profiles/` file (`tests/test_silhouettes.py` checks they agree). Its
  `icon` column names the radar icon where the shape doesn't; new icon kinds go in `icons.js`.
- **Type write-up:** `data/types/README.md`; `python3 tools/type_notes.py --todo 10` lists the next.
- **Chart layer:** an entry in `charts.FAA_LAYERS`.
- **Shared display wording:** `parts.js`.
- **Setting:** see CLAUDE.md.
- **Folder under `web/` or `data/`:** add it to `pyproject.toml` package data (a test checks).

## Tests

- Split by area; `tests/support.py` blocks network access and fails the run if one is tried.
- `tests/test_browser.py` + `browser_smoke.js`: the page in headless Chromium against the demo
  (needs `npm install --no-save playwright && npx playwright install chromium`; skipped without it,
  except in CI). The only test of display code.
- `tests/test_silhouettes.py`, `test_icons.py` run under Node.
- The demo feed updates every second, the live one every five: check timing against a slower feed.
