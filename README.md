# CloudWall

A flight status board for the sky over your house: on a wall panel, desktop or phone, what is
flying overhead (flight, airline, route, type, altitude, speed, where to look), the traffic around,
the airport's weather and a logbook. No radio needed: positions from [adsb.fi](https://adsb.fi)
(falling back to [adsb.lol](https://adsb.lol)), routes and airframes from
[adsbdb.com](https://www.adsbdb.com), photos from [planespotters.net](https://www.planespotters.net),
weather from aviationweather.gov. Python standard library only.

## Screens

- `http://<server>:5050/`: desktop, or the phone layout on screens up to 700 px wide (500 px tall
  sideways). `/kiosk`: the wall panel, sized from the screen's height, readable across a room.
  `?mode=phone|desktop|kiosk|car` forces a layout, `?place=` a place, `?density=simple|detailed` the
  detail.
- Tabs: Overhead (flight card beside a Radar / Map / Sky view), Board, Weather, Logbook, and
  Scanner with the radio. A phone has Look up, Around, Logbook and Scanner. Look up opens on the
  aircraft you're most likely looking at: where along the horizon, its photo, type and journey on the
  first screen, its flight data below it; swipe for the others in view. Around fits one screen: the
  radar, what's landing and worth a look, with the board and weather a tap away. Aircraft are
  coloured arriving (blue), departing (green), local (orange), passing (slate). Simple shows what
  someone in the house wants; Detailed adds labels, tracks, the traffic list and the side view.
- Tap a row or blip to follow that flight on this screen only; tap the card to release. Pinch
  the radar or map (or a trackpad's pinch) to zoom, down to 2 nm.
- Night chart after sunset; the settings button by the clock forces it and turns on sound.
- 7500/7600/7700 held for two updates turns the screen red.
- Positions over 20 s old fade and stop the countdowns; at a minute the screen clears.
- A car's screen (a Tesla's browser, or `?mode=car`; `?mode=desktop` if taken for one wrongly) gets the phone's tabs, larger, and
  a small Tesla logo by the clock to say it was recognised. Moving (a car,
  or a phone in one), where to look is said from the way it's going ("On your left, about 10° up"),
  and the Look up strip and Sky view turn with it.
- A car's screen is followed: past every place you watch, it shows the sky around the car, with the
  nearest airport's weather, from the public feeds in `[source] urls` (your own receiver can't hear
  there). Nothing is logged on the way; the Log tab stays home's. Choosing a place in the menu stops
  it, "Where I am" starts it again. Up to 4 cars at once.
- `/screen.html` shows what a device's browser says of itself (size, location, compass): open it on
  a phone or a car's screen to see what CloudWall can use there.
- `/tesla-lab.html` (an experiment, opened from the settings button or the
  Tesla logo) tries everything a Tesla's browser offers
  and logs a drive. Reports are kept until CloudWall restarts; read them on the same page elsewhere.

## Install

Linux with systemd and Python 3.11+ (Raspberry Pi OS Bookworm, Debian 12, Ubuntu 22.04 and later).

```sh
git clone https://github.com/atate911/CloudWall.git && cd CloudWall
sudo python3 -m cloudwall install
sudoedit /etc/cloudwall/config.toml      # [home] lat and lon, or zip
sudo systemctl restart cloudwall
cloudwall doctor
```

Open `http://<this machine>:5050`. `install` is safe to rerun: it changes only what isn't so already.

- **Update:** `git pull`, then `sudo python3 -m cloudwall upgrade`: backs up, installs the new
  release beside the old, and restarts only if your settings start with it (else says what to
  change). `sudo cloudwall rollback` returns to the previous release.
- **Control board:** `sudo cloudwall owner` sets the password; open `http://<this machine>:5050/admin`
  for every part's state, every setting, and every problem with its fix.
- **Try without installing:** `make demo` (simulated traffic).

| Command | Does |
|---|---|
| `sudo cloudwall install` | Set up or bring up to date (`--role panel` / `--role station`, `--public NAME` for the internet through Caddy, `--dry-run`) |
| `sudo cloudwall upgrade` / `rollback` | Update in place / go back |
| `sudo cloudwall owner` | Control board password |
| `cloudwall doctor` | Check every part; for each problem, what it means and what to do |
| `sudo cloudwall doctor --fix` | Repair what it can, ask what only you know, walk you through the rest |
| `sudo cloudwall backup` / `restore FILE --yes` | Settings, keys, stations and logbooks in one file. Daily automatic (`[storage] backup_days`), last 7 kept; download one from the Backups page now and then. A restore checks the archive first, stops and starts the service, and keeps each file it replaced as `<name>.before-restore` until the next restore |
| `cloudwall report` | A report to paste when asking for help (keys and positions masked) |
| `sudo cloudwall types` | Types the logbooks have seen and what CloudWall lacks for each, as JSON (`--to FILE`) |
| `sudo cloudwall uninstall` | Remove; settings and logbooks kept unless `--purge` |

### Where things live

| What | Where |
|---|---|
| Settings | `/etc/cloudwall/config.toml`; `config.toml.good` is the last copy that started, used if an edit breaks the file |
| Logbooks | `/var/lib/cloudwall/`: `cloudwall.db` (home), `cloudwall-<id>.db` per extra place, `*-moved-*.db` (a moved home's history), `places.json`, `health.db`, `backups/` |
| Tiles, logos | `/var/cache/cloudwall/` (`[map] cache_mb`) |
| Code | `/opt/cloudwall/current` (last three releases kept) |
| Port | 5050 (`[server] port`) |

From a checkout (`make run`): settings `./config.toml` or `~/.config/cloudwall/config.toml`, logbooks
`~/.local/share/cloudwall/`, and `.venv/bin/cloudwall` in place of `sudo cloudwall`.

## Keeping it healthy

CloudWall checks itself every 30 s; `cloudwall doctor` checks from outside. Both look for parts not
working (feed down, logbook not saving, disk filling, a settings edit that wouldn't start) and for
screens that look right but aren't (a frozen feed, a deaf receiver, late positions, clock or time
zone off, sample data, an old weather report, a house nothing comes near).

- A problem that stops the main job: red banner on every screen, the log, `systemctl status
  cloudwall`, and, with `[health] notify_url` (e.g. an [ntfy.sh](https://ntfy.sh) topic), your
  phone, once it has lasted two minutes (also for a station or the radio stopping). Others: a chip
  in the header.
- Safe repairs happen by themselves; systemd restarts a hung CloudWall. Starts and ends go in the
  incident log.
- Something wrong: `cloudwall doctor`, then `sudo cloudwall doctor --fix`; `journalctl -u cloudwall`;
  `sudo cloudwall rollback` after a bad update; `cloudwall report` to ask for help.
- Flyovers are kept `[storage] keep_days` (365; 0 = forever).

## Your receivers: stations

A station puts a machine with antennas (ADS-B stick, VHF sticks, or both) on the control board: it
reports power, temperature, clock, SD card, sticks, decoder, feeders and tunnel every 20 s over
HTTPS to the server (nothing opened at home), and its problems alert like the server's. On the Pi,
with CloudWall cloned into `~/CloudWall`:

```bash
sudo python3 -m cloudwall install --role station
cloudwall station --check
```

On the board's **Stations** page press **Make a join code**; it shows the command to run on the Pi:

```bash
sudo cloudwall station join https://<the server> <code>
```

Update a Pi like the server (`git pull`, `sudo python3 -m cloudwall upgrade`). The Stations page
sets each stick's job (ADS-B, VHF radio, spare).

- **Your receiver's positions** on a server elsewhere: `deploy/feed-tunnel/README.md`.
- **VHF radio:** give a stick the job VHF radio, set channels on the **Radio** page, turn on Listen;
  calls are kept and played on the Radio page and the Scanner tab. Building rtl_airband and
  setting stick serials: `cloudwall/radio/README.md`.

## Locations

- `[home] lat` and `lon`, or `zip = "98683"` (the ZIP area's centre). The airport is the nearest
  large one within 30 nm, else the nearest with airline service, unless `[airport] icao` names one.
  For an airport the bundled tables lack, also give its `iata`, `city`, `lat` and `lon`.
- Small fields nearby (labelled "Landing at Pearson Field" and drawn on the radar): add missing
  ones to `cloudwall/data/fields.csv` or `[airport] others`. Hospital helipads (US):
  `cloudwall/data/helipads.csv`. `python3 tools/build_data.py` rebuilds the generated tables.
- More places, each with its own logbook:

  ```toml
  [[places]]
  name = "Cabin"
  zip = "97702"          # or lat = 44.0600 and lon = -121.3100
  airport = "KRDM"       # optional
  elevation_ft = 3600    # optional
  ```

- On the desktop the airport code in the header opens the places menu: "Set a location…" (ZIP or
  coordinates) adds one, saved in `places.json` and removable there; a removed place's logbook
  stays on disk and resumes if set up again. "Add a place here…" needs HTTPS (or `localhost`).
  Each screen remembers its own place; the kiosk shows `[kiosk] place` (first when empty).
- A phone measures from where it is (over HTTPS, or `localhost`; the position goes to the server
  rounded to about 100 m and isn't stored): within a place's radius, distances, times and what is
  overhead are its own; past it, the place's home, with a note. It moves to the place that watches
  where it is unless one was picked in the menu ("Where I am" goes back), and only while the screen
  is left alone. The radar's Me button turns it off; on the desktop it is off until pressed. The
  logbook stays the place's.
- A place is fetched for only while a screen shows it; a second place costs a second position
  feed, and shared lookups (routes, paid routes, airport weather, restrictions) happen once.
- Moving a place's home further than its tracking radius starts its logbook afresh at the next
  start. The old one is kept whole beside it as `<logbook>-moved-<date>.db` (backups include it),
  and the control board says how to put it back.

## A wall panel

On the machine with the display, as the desktop's user:

```sh
sudo python3 -m cloudwall install --role panel --wall http://<the wall>:5050/k/<key>
```

It opens the kiosk full-screen at each desktop login. On the wall's own machine leave out `--wall`
(it finds its address and key). `deploy/kiosk.sh` in the desktop's autostart also still works.

The kiosk has no buttons; set it on the board's Wall panel page or in the file:

```toml
[kiosk]
view = "card"      # "card" (default), "radar" or "map" beside it, or "sky"
radar = "atc"      # "chart" (default) or "atc"
tracks = true      # selected aircraft's track and one-minute lines
range_nm = 30      # 0 = tracking radius, or 20 or 30
density = "simple" # "simple" names the aircraft that matter, "detailed" every one
quiet = ""         # quiet hours, "23:00-06:30"
```

Any screen's address can override: `/kiosk?view=radar&radar=atc&tracks=off&range=20&density=detailed`.

## Watching from outside the house: a private link

On the internet, anyone with the address would see where the house is and spend paid lookups. A
private link puts a key in the address (so a bookmark carries it; no cookie, nothing expires):

| Command | Does |
|---|---|
| `sudo cloudwall --private-link` | Show the links, or make a key if none |
| `sudo cloudwall --private-link only` | The link is the only way in; every other address answers "This CloudWall is private" |
| `sudo cloudwall --private-link also` | The link is one more way in, past Caddy's password; other addresses keep the password |
| `sudo cloudwall --private-link new` | Fresh key; the old link stops at once (stations carry on with their own keys) |
| `sudo cloudwall --private-link off` | No key |

Each writes `key` (and `link_only`) under `[server]`, restarts, and prints the links, using
`[server] address` or this machine's address:

```
  Anywhere (a phone, a car's browser):  https://sky.example.com/k/tafo-kemi-luza-nobe/
  A wall panel:                         https://sky.example.com/k/tafo-kemi-luza-nobe/kiosk
```

The board's Access page does the same. Keys work with or without hyphens, in any case.

- **only:** every screen needs the link, home ones too (a panel on the same machine finds it at
  install; others get it with `--wall`). Other programs use the same prefix: `/k/<key>/api/state`.
- **also:** Caddy must let `/k/` past its `basic_auth`; `also` edits CloudWall's site in the
  Caddyfile (old file kept as `.before-link`), and `cloudwall doctor --fix` or the Access page
  repairs it. By hand:

  ```
  sky.example.com {
  	@not_private_link not path /k/*
  	basic_auth @not_private_link {
  		...
  	}
  	reverse_proxy 127.0.0.1:5050
  }
  ```

  then `sudo systemctl reload caddy`.
- By hand: `cloudwall --new-key` prints a key; put `key = "..."` under `[server]` (`link_only =
  false` for "also") and restart. Your own key: at least 12 letters and digits (hyphens allowed).
- Serve it over HTTPS (reverse proxy or tunnel) so the key isn't sent in the clear.

A panel at home showing a wall elsewhere:

    sudo cloudwall install --role panel --wall https://sky.example.com/k/tafo-kemi-luza-nobe

## Better routes with a paid provider (optional)

The free lookup goes by flight number and is often stale. With a
[Flightradar24 API](https://fr24api.flightradar24.com) or
[FlightAware AeroAPI](https://www.flightaware.com/commercial/aeroapi/) key, CloudWall gets the flight
actually airborne, with departure and arrival times. Add and restart:

```toml
[flightradar24]        # or [flightaware]
api_key = "your-token"
monthly_credits = 30000  # credits per billing period (Explorer: 30000)
safety_margin = 0.15   # held back: plans for 85% of the allowance
billing_day = 1        # day of the month the plan renews
mode = "always"        # or "fallback": only when the free route looks wrong
```

- Looked up: airliners overhead, due within about 10 minutes, or followed; each flight once per 45
  minutes (failures and previous legs retried after 5 minutes); airports from a bundled table.
- Each day may spend the remaining budget divided by the days left; `daily_limit` adds a fixed cap;
  past it, free routes until renewal. The Logbook shows usage. A rejected key or exhausted credits
  pauses lookups for an hour.
- Flightradar24: flight summary, 1 credit per flight; usage checked against its report hourly; no
  scheduled times, so arrivals are estimates. `sandbox = true` uses its free test token (fixed
  sample data).

## Only while someone is looking

Requests are made only while a screen shows the board (a hidden tab doesn't count). After 90 s
with none, `[tracking] when_idle = "pause"` (default) asks only your own receiver (once a minute
while it doesn't answer); `"log"` also asks the public feed every 15 s so the logbook stays
complete. No weather or paid lookups while nobody looks. Per place.

## Feeds, maps and data

- `[source] urls`: readsb-style JSON feeds in failover order, including your receiver's
  `aircraft.json`. `merge = true`: the first (your receiver) asked every update alongside the
  public ones and combined, positions brought to the same moment by `seen_pos`. Requests are
  spaced to each network's limits; a refusing one rests; the main feed is retried every few minutes.
  Networks that answer only their feeders are asked by your station from home
  (`via_station = "auto"`). The board's Feeds page checks every network and recommends an order.
  `adsblol_key`, `flyitaly_key` raise those networks' limits.
- `[map] style`: `dark` (default), `light`, `satellite`, `streets`, `osm`, the FAA charts
  `sectional`, `terminal`, `ifr-low`, `ifr-high`, `custom` (with `url`, any `{z}/{x}/{y}` tile
  service), or `off`; `opacity` (0.45). `[map] atc`: a chart under the ATC style (off by default).
  `[map] route`: the card's route map (`satellite` default, `off` for a plain arc). Tiles are
  fetched and cached by the server, so keys never reach the browser.
- `[logos] enabled = false` turns off airline logos (pics.avs.io; `url` for another source).
- `[extras]` turns off the military, TFR, contrail, airports-around and temperature-forecast fetches.
- Routes that don't fit the aircraft's position are shown as "route unverified".
- Editable tables: airlines in `cloudwall/data/airlines.csv` (codes, name, freight-only, colours),
  seats in `cloudwall/data/seats.csv` (airline rows beat type rows), types in
  `cloudwall/data/types.csv` with write-ups in `cloudwall/data/types/` (restart after a change) and
  drawings in `cloudwall/web/js/profiles/`. A hand-drawn map per airport:
  `cloudwall/web/maps/<ICAO>.json` (`kpdx.json`).
- Other programs (a Home Assistant card) can read the same JSON: [API.md](API.md).

## Development

`python3 tools/test.py` (or `python3 -m unittest discover -s tests`); browser tests need
`npm install --no-save playwright && npx playwright install chromium`. [ARCHITECTURE.md](ARCHITECTURE.md)
maps the code.

MIT licence ([LICENSE](LICENSE)); bundled tables and fonts keep their own licences, beside them in
`cloudwall/data/` and `cloudwall/web/fonts/`. Data: airports from airportsdata (MIT); runways and
airline service from OurAirports, ZIP areas from the Census Bureau (2025), world map from Natural
Earth (public domain); wake categories from openScope (MIT); airspace, navaids and helipads from
FAA NASR via `@squawk/airspace-data`, `navaid-data`, `airport-data` (MIT); B612 (SIL OFL).
