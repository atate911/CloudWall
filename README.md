# CloudWall

A flight status board for the sky over your house. A Raspberry Pi with a colour
touchscreen shows whatever is flying overhead: flight number, airline, origin and
destination, aircraft type, altitude, speed, heading, and where in the sky to look.

No radio hardware needed: positions come from the free [adsb.fi](https://adsb.fi)
community feed (falling back to [adsb.lol](https://adsb.lol)), routes and airframe details from [adsbdb.com](https://www.adsbdb.com),
airframe photos from [planespotters.net](https://www.planespotters.net), weather from aviationweather.gov. Pure Python standard library, no packages to install.

## Screens

Every screen reads the traffic the same way. Each aircraft is coloured by what it is doing,
**arriving** (blue), **departing** (green), **flying locally** (orange: no flight plan, or to and
from a small field) or **passing over** (slate; the four checked to stand out on the radar by day and
night and to stay apart for colour-blind eyes), arrivals are numbered in landing order, and the
selected aircraft wears a magenta ring. Across the top, a headline ("12 aircraft within 15 nm") and
a phrase for each group, led by its icon and count, say what is going on and are the key to the
colours at once: "3 coming in from the east to land on 28L and 28R, about 2 minutes apart",
"2 climbing out to the northwest", "2 F-15s heard, with no position". Simple says them short
("3 landing at PDX", "2 departing") and leaves the rest to the panel beside it.

**The next few minutes.** Beside the headline, what happens next, on one line of time: who comes
over the house, who lands and when, and a medical helicopter reaching its hospital. Simple says the
next three in words, each counting down ("0:25 AS 2162 over the house · 1:40 AS 2162 lands at
PDX"); Detailed draws them along a ten-minute axis that moves with the clock, each a mark in its
colour (an arrival's landing number, the medical cross) and a label. The wall panel says the next
ones across its header, to read from the room. Something new, worth a look or next over the house,
glows once: a soft ring round it on the radar and its rows in the lists, for about three seconds,
then still, with no sound. When the positions are more than 20 seconds old (the feed has stopped, or
CloudWall isn't answering), the traffic fades, the countdowns stop and the header says how old they
are; at a minute the screen clears. A flight a screen follows that the feed leaves out for a moment
is carried on along its track, faded, its card marked "Position estimated".

**Simple or Detailed.** A switch in the header (on a phone, under the headline) sets how much each
screen draws. *Simple* shows what someone in the house wants to know right now: the next aircraft
over the house, the landing queue with a countdown for each, and what's worth a look (a medical
flight and the hospital it's going to, military traffic, a rare type, a balloon or glider, jets heard
with no position). Beside the countdown, a small picture says where to look: the
house, the sky from the horizon to straight up, and a line of sight to the aircraft at the angle to
raise your eyes by, with which way to face in words ("look northwest, low"). Each row of the landing queue has a line along its foot
that runs down with its countdown, ten minutes across, so landings bunched together or far apart
show at a glance. Its radar numbers the
arrivals, names the selected aircraft and anything worth a look, and leaves the rest unlabelled;
when the sky is empty it shows the flight card's quiet-sky slides. *Detailed* adds everything an
enthusiast reads the situation from: the flight card, every aircraft labelled with its altitude
and its runway or destination, a short fading track behind each, the final approach courses ticked
every mile, a list of every aircraft grouped by what it is doing (arrivals with their runway, time
to touchdown and gap to the one ahead), and a side view along the runways showing who is stacked
over whom, with the 3° approach drawn while the selected aircraft is an arrival: heights to scale
up to 6,000 ft, with the rest of the sky pressed together above a double line (so a flight passing at 36,000 ft sits above one at 14,000), each
aircraft tipped the way it is climbing or descending, the cloud layers at their heights, a dotted
line standing over home, and the selected aircraft on a line to the ground under it. To find an
aircraft from one view in another, point at it: on the radar, in the list, on the side view or on
the timeline, it is ringed on the radar and the side view (and named there) and its row is tinted;
a click on it in the side view selects it, as on the radar. On the wall panel the side view is one
of the quiet-sky slides, enlarged to read from the room, and a tap on an aircraft in it brings up
its card. There Simple and Detailed differ only on the radar, when it shows one: Simple names the
aircraft that matter, Detailed labels every one. The desktop starts Detailed, a phone and the
wall panel Simple; each screen remembers its own choice, `?density=simple` or `detailed` sets it
in the address, and `[kiosk] density` sets the wall panel's.

- **Overhead** – a flight card for the aircraft closest to overhead: what it is in the card's
  biggest letters ("Boeing 737-800"), under it the flight number as a departure board shows it
  (with "operated by" for regional partners; the flight is said once, its radio callsign added
  only when that isn't the same number again, and an aircraft with no flight number goes by its
  registration or callsign), and the airline's logo large on the right,
  the route with distance flown and to go, the departure and arrival times under the airports
  and the flight time between them, altitude and climb or descent rate (with the
  altitude the autopilot is heading for, when it reports one), speed, distance and how high up
  to look ("2.3 mi NW, 13° up"), heading,
  and a photo of the airframe beside when it passes the house, its seats,
  registration and build year, and what the autopilot is doing. The two airports stand origin
  on the left and destination on the right, whichever way the flight is going, with "From" and "To"
  over them, so the line between them always fills left to right; on the line between them rides the aircraft itself, its own side elevation in small,
  facing the way it's going, with an arrowhead at the destination's end. The departure time comes from
  a paid route provider (see below); without one, the card shows an estimated arrival only.
  The photo is of that very airframe (planespotters.net files photos by airframe, so a tail
  number that once belonged to another aircraft doesn't bring up its pictures), credited to its
  photographer in its bottom right corner, with a link to the photo's page there.
  A switch in the photo's corner (*Photo*, *Drawing*) puts the type plate in its place: a side
  elevation of the type, drawn to scale over a dimension line with its length. Each screen
  remembers which it was last set to. With no photo, the plate fills the frame. When the map
  leaves no room for more, the frame stands beside the facts, small. A tap on the type's
  name at the head of the card, or on *About this type* in the plate's corner, opens a page on the
  type, written for enthusiasts: for the types over the
  house every day, what they're built from and why they look and fly as they do; for the rare
  visitors, their story; a few facts chosen for each type; its seats and wake category; where this
  airframe's build year falls in the type's production run; and, under a heading each so that
  one isn't read as the other, how often this aircraft has come over the house and how often its
  type has, by how many different aircraft. A type nobody has written about yet still gets its drawing, its seats and
  wake category and what the logbook knows of it. The write-ups are in `cloudwall/data/types/`,
  one file a family, each fact checked against the sources it lists; they are read as CloudWall
  starts, so restart it after changing one.
  Its first line says why it shows this flight ("Overhead now", "Over the house next",
  "Selected"), and the route's codes are joined by a line of how far it has come. On the desktop
  the card fills its column: the route map takes the room the words leave, or, for a flight with
  no route to draw (a light aircraft, a helicopter), the aircraft's drawing does, across the card
  with the facts in a row under it. The map's shape follows the route's: a route running north
  and south gets an upright map beside the facts, in the drawing's place, rather than a short line
  in the middle of a wide strip; one running east and west goes across the card, taking the
  drawing's room too when the card is short; on a phone the map is as tall as its route needs.
  On a short screen the map gives way first, then the drawing. A card with room for only one of
  the two shows the map, and a switch in its corner (*Route*, *Aircraft*) puts the drawing in the
  map's place; each screen remembers how it was last set.
- **Radar / Map / Sky** – beside the card, a radar scope over a street map, the Sky view (a dome
  of the sky above home, looking up: centre straight up, the edge the horizon, with the sun, the
  moon, each aircraft by how high it stands in the sky, and the path the one overhead takes across
  it, with its highest point; on a phone, its Compass switch turns the dome with the phone, so
  the way it faces is at the top and the aircraft sit where they are in the sky in front of you:
  this needs CloudWall opened over HTTPS, as the location does, and the heading is magnetic, a
  few degrees off true north), or the Map view: the
  same flights on an everyday map for anyone, satellite photos with roads and place names (or a
  street map), filling the panel, every aircraft labelled in words ("Delta 178", "to Denver ·
  12,000 ft", "Small plane", "Helicopter"), with home and the airport marked and no rings,
  codes or jargon. The map is turned down so that it sits behind the aircraft, which are white
  on both: the photographs muted and darkened, their roads and names fainter, the street map
  greyed and darkened to match; at night both are darker still, the street map light-on-dark. The radar's own map, a faint
  print of the rivers and roads, stays visible at night too. The wall panel can show it too: `[kiosk] view = "map"`.
  Each aircraft is drawn as its kind, about its size, as flight-tracking maps draw traffic: a light
  aircraft or light twin, a turboprop, a business jet, a regional jet with its engines on the tail,
  an airliner, a heavy with two or four engines, a fighter, a seaplane, a glider, an ultralight, a
  helicopter, a twin-rotor helicopter such as a Chinook, a gyroplane, a tiltrotor, a drone, an
  airship, or a balloon (drawn from the side, upright as it drifts). The kind comes from the
  aircraft's type, or what its description gives away, else what its transponder says it is (its
  ADS-B emitter category), else its wake category; with none of those it is a plain aircraft. A
  Beaver or Caravan on floats shares its type with one on wheels, so it's a seaplane only when its
  description says so. On a small radar, such as the 7.5" kiosk's or a phone's, the icons are
  drawn up to half as large again, so even a light aircraft stays recognizable. (The ATC style
  draws STARS's own targets instead.)
  Each aircraft on the radar shows its altitude in hundreds of feet, with an arrow when it is
  climbing or descending (`035↑`) and a line to where it will be in a minute. Only the selected
  aircraft (the one overhead, or one you tap) shows where it has been, so a busy sky stays
  readable: its whole track since it came in range or took off, as flight-tracking sites draw it,
  in magenta, strongest near the ground and fading with height in steps at 2,000, 5,000, 10,000,
  18,000 and 28,000 ft. CloudWall keeps every aircraft's track, so one you tap shows all of it at
  once. The radar has a compass bezel with bearings, and on the desktop a key in the corner.
  A medical flight carries a white cross on a deep blue square beside its icon (the shape, not
  the blue, sets it apart from the arrivals), on the radar, the Map view, the lists and the
  board, and a MEDICAL tag on its card. CloudWall knows one by its transponder's lifeguard status,
  an air ambulance's operator or callsign (Life Flight Network, Air Methods, MERCY1), or a
  helicopter seen landing at or lifting off from a hospital's helipad. A medical helicopter's
  hospital is named when it's clear: the helipad it's landing at or has just left, or the one it's
  pointed straight at with no other on its line ("heading for Emanuel Hospital, there in about 4
  minutes"; the board counts down to it). Detailed marks the hospital helipads as charts mark
  heliports, an H in a circle; the one in use is drawn in the medical blue with its name, in Simple
  too.
  Labels keep clear of each other, the compass and the edge, and when a busy sky leaves no room,
  the least important go first (an arrival keeps its landing number, in a ring); the map's own
  names (towns, range rings, the airport, airfields) give way instead, fading while an aircraft
  or its label is over them.
  The Radar / Map / Sky switch picks the view (the wall panel's is `[kiosk] view`); an emergency always shows on the radar.
  Along the foot of the radar, Chart / ATC picks its look (ATC draws it as a controller's STARS
  screen; see [The ATC radar](#the-atc-radar)), Tracks turns the tracks and one-minute lines on
  or off, and 15 / 20 / 30 sets the range in nm. Past the tracking radius
  (`[tracking] radius_nm`, 15 nm), aircraft are drawn on the radar only: the board, the flight card,
  the logbook and route lookups stay within it, and the longer range is fetched only while a
  screen shows it.
- **Quiet sky** – when nothing is overhead the card rotates through the next inbound
  aircraft (with its drawing, so you know what to look for), a heatmap of the day's traffic
  (every aircraft's path since midnight, drawn as a sharp line at the screen's own resolution
  over a grey map with the towns named, each pixel coloured by how many flights crossed it: a
  violet thread for a one-off flight, magenta and amber (deep red by day) for the corridors flown
  all day, the busiest marked with its count),
  today's fleet (every type seen since midnight, side by side at true relative size, from a
  Cessna to a 777), the day's records and the last flyover. Tap to skip ahead.
- **Board** – departure-board list of everything airborne in range. Tap a row (or a
  blip on the scope) to pin that aircraft to the flight card; tap the card to release.
  A pin belongs to the screen it was made on: following a flight on your phone leaves the
  wall panel and everyone else's screens showing what's overhead. It holds through a reload
  of the page and lets go when the flight leaves the area. If the feed loses a followed flight
  for a few seconds, as it does with low aircraft, CloudWall carries it on along its track for
  up to half a minute rather than letting go. The chime still sounds for a new aircraft overhead
  while you're following another.
- **Weather** – the weather for watching the aircraft, from aviationweather.gov, in three views that
  each fit a desktop's screen. *Weather*: which way the airport is landing, and a headline in words
  (the weather until it changes, what it changes to, whether the wind will turn the airport round
  to land the other way, gusts); wind, cloud, visibility, temperature, dew point, humidity and the
  altimeter with its trend; a windsock seen from above at the middle of a compass of the runways
  (fully out at 15 kt, swinging in gusts) with the head- and crosswind on each; the last day and the
  next on one clock (which way it landed and will probably land, cloud and the flight category,
  rain, wind and its direction against the runways' headings, temperature and dew point, the
  altimeter), with what changed written along it (move across it to read any hour); the forecast
  in words; the sun and moon; restrictions. *Sky*: a picture of the sky over the airport (the cloud
  at its reported heights, the sun and moon where they are, rain and haze), with a slider and a
  time-lapse through the two days, and an almanac (day length, golden and blue hour, moonrise, the
  next full moon, contrails). *Reports*: the latest report and the forecast explained group by
  group, the day's reports to pick from, a box to paste any METAR or TAF into, and the airports
  around in a list. A compact version joins the quiet-sky rotation.
- **Logbook** – every flyover is logged: a drawn type collection (each type with its count
  and first sighting; a new one is marked on the flight card; tap one for its page), airlines, daily and all-time
  records (highest, lowest, fastest, closest, furthest origin), flyovers by hour. Flyovers are kept
  for a year (`[storage] keep_days`; 0 keeps them for ever), then deleted.

The display switches to its night chart, dim and dark, when the sun sets at your house;
the settings button beside the clock forces it on or off, and turns on `Sound`: a soft chime when an
aircraft comes overhead, with a different one for rare, military or emergency traffic.

Badges mark the interesting ones: `NEW TYPE`, `NEW AIRLINE`, `RARE TYPE`, `HEAVY`,
`HELICOPTER`, `MILITARY`, repeat visitors (`3rd VISIT`) and emergency squawks.

## Install

Needs Linux with systemd and Python 3.11 or later (Raspberry Pi OS Bookworm, Debian 12, Ubuntu
22.04 and later all have it). Nothing else is installed: CloudWall uses Python's own library only.

```sh
git clone https://github.com/atate911/CloudWall.git && cd CloudWall
sudo python3 -m cloudwall install
```

That sets the machine up and starts CloudWall as a service. Set your house in the settings file
it made, then restart:

```sh
sudoedit /etc/cloudwall/config.toml      # [home] lat and lon, or zip
sudo systemctl restart cloudwall
cloudwall doctor                         # checks every part and says what to do about anything wrong
```

Open `http://<this machine>:5050`. Run `install` again whenever you like: it changes only what
isn't so already.

**After an update** (`git pull`): `sudo python3 -m cloudwall upgrade`. It backs up first, puts the
new code in place beside the old and restarts into it, but only once it has checked your settings
start with the new code; if they wouldn't, it says what to change and leaves the running CloudWall
alone. `sudo cloudwall rollback` goes back to the release before.

**The control board:** set the owner's password (`sudo cloudwall owner`), then open
`http://<this machine>:5050/admin`. Every part of CloudWall at a glance, every setting with what it
does, and every problem it finds with what to do, fixable from the page.

**To try it without installing:** `make demo` runs on simulated traffic from the checkout.

| Command | What it does |
|---|---|
| `sudo cloudwall upgrade` | From whatever runs here now to this code, in place: backs up, updates, checks (`rollback` goes back) |
| `sudo cloudwall owner` | Sets the owner's password for the control board (`/admin`) |
| `sudo cloudwall install` | Sets the machine up, or brings it up to date (`--role panel` for a wall panel, `--public NAME` for the internet through Caddy; `--dry-run` says what it would change) |
| `cloudwall doctor` | Checks every part (settings, storage, the service, the feeds, the receiver, the tunnel, Caddy, backups) and, for anything wrong, says what it means, why it usually happens and what to do |
| `sudo cloudwall doctor --fix` | Goes through each problem with you: repairs what it can, asks for what only you know, walks you through the rest |
| `sudo cloudwall backup` | Settings, keys, stations and logbooks into one file (`restore` puts one back). One is made by itself every day (`[storage] backup_days`), the last 7 kept: download one from the Backups page now and then to keep a copy off the machine |
| `cloudwall report` | A report to paste when asking for help, with keys and positions masked |
| `sudo cloudwall types` | Every aircraft type the logbooks have seen, most often first, and what CloudWall lacks for each (its drawing, measurements, wake category, seats, write-up), as JSON (`--to FILE` saves it; the Backups page downloads the same) |
| `sudo cloudwall uninstall` | Takes CloudWall off the machine; settings and logbooks are kept unless `--purge` |

### Where things live

| What | Where |
|---|---|
| Settings | `/etc/cloudwall/config.toml` (and `config.toml.good`, the last copy that started, which CloudWall falls back on if an edit breaks the file) |
| Logbooks | `/var/lib/cloudwall/`: `cloudwall.db` for the house, one more for each extra place (`cloudwall-cabin.db`), `places.json` for places set up on a screen, `health.db` (the incident log), `backups/` |
| Map tiles and logos | `/var/cache/cloudwall/`, downloaded once and kept (tiles a month, within `[map] cache_mb`) |
| The code | `/opt/cloudwall/current`, the release in use (the last three are kept) |
| Port | 5050 (`[server] port`) |

Run from a checkout instead (`make run`, for working on CloudWall), the settings are
`./config.toml` or `~/.config/cloudwall/config.toml` and the logbooks `~/.local/share/cloudwall/`.

## Keeping it healthy

CloudWall checks itself every 30 seconds while it runs, and `cloudwall doctor` checks it from outside.
Both look for problems in two kinds of way:

- **Is it working?** A feed down, the logbook not saving, the disk filling, a settings file
  edited into one that wouldn't start, a part that keeps failing.
- **Is it true?** Problems where the screens look right but aren't: a feed giving the same answer
  over and over (its aircraft frozen), your receiver answering but hearing almost nothing (an
  antenna or SDR fault), positions arriving late, this machine's clock or time zone off, the paid
  provider's sample data taken for real, an old weather report, a house no aircraft ever comes near
  (its position probably wrong).

A problem that stops CloudWall doing its job is said loudly: a red banner on every screen, the wall
panel too; an error in the log; `systemctl status cloudwall`; and, with `[health] notify_url` set
(an [ntfy.sh](https://ntfy.sh) topic, say), on your phone, as does a receiver or the radio
stopping; each is sent once it has lasted two minutes, so one that flickers isn't. One the screens can't show is a chip in
the header. Safe repairs are made at once (trimming the map cache when the disk fills, reopening a
logbook file that stopped saving); systemd restarts CloudWall if it ever hangs. Each problem's start
and end are kept in the incident log.

Every problem CloudWall knows is written up once (`cloudwall/core/troubles.py`): what it means, its
usual causes, and the steps. That is what `doctor`, the screens and the log say.

## Your receivers: stations

CloudWall's **station** puts each machine with antennas on the control board: the Pi with the ADS-B
stick, a Pi with VHF sticks for the radio, or one with both. Joined to the server, it reports every
20 seconds how it is (power supply, temperature, clock, SD card, sticks, decoder, feeders, tunnel); its
problems show on the board, and one that stops it (the station silent, a stick
unplugged, the radio failing) is sent to your alert address once it has lasted two minutes; and what each of its sticks is for
(ADS-B, the VHF radio, or spare) is set on the board's **Stations** page. It reports over HTTPS to
the server's address, the way a browser would: nothing new is opened at home or on the server, and
any number of stations work the same way.

On the Pi, with CloudWall cloned into `~/CloudWall`:

```bash
sudo python3 -m cloudwall install --role station
cloudwall station --check
```

The second says how the Pi stands. Then on the board's **Stations** page press **Make a join code**,
and on the Pi join with it (the page shows the command with the server's address and code filled in):

```bash
sudo cloudwall station join https://<the server> <code>
```

It shows on the Stations page within a minute. Updating a Pi is `git pull` and
`sudo python3 -m cloudwall upgrade`, as on the server; on a Pi it updates the station and nothing else.

**The VHF radio**: give a stick the job VHF radio on the Stations page, set its channels on the
**Radio** page and turn on Listen. The station then runs RTLSDR-Airband for it and sends each call it
hears to the server, where the Radio page lists them to play. RTLSDR-Airband is built on the Pi once,
and two sticks on one Pi need different serial numbers: `cloudwall/radio/README.md` has the steps.

## Locations

Home is set by GPS coordinates, `[home] lat` and `lon` (the default is east Vancouver, WA, under
PDX's 28L/28R final), or by a US ZIP code, `[home] zip = "98683"`, which places it at the centre of
that ZIP code's area. Its airport is the closest major one unless `[airport] icao` names another:
the nearest large airport within 30 nm, else the nearest with airline service, so PDX for anywhere
in Vancouver, Redmond for Bend.

From the airport's code CloudWall fills in the rest from bundled tables: its name, city, position
and elevation, its runways (for the radar, the wind rose and which way it's landing) and the
smaller fields nearby. The tables: airports from airportsdata (MIT licence); small fields it lacks,
such as Pearson Field and Grove Field around Vancouver, in `cloudwall/data/fields.csv`; runways
and which airports have airline service from OurAirports (public domain); ZIP codes from the
Census Bureau's 2025 ZIP code areas (public domain); aircraft types' wake categories, for the
ATC radar's data blocks, from openScope's aircraft data (MIT licence); Class B, C and D airspace
and the VOR and TACAN stations, for the ATC radar's video map, from the FAA's NASR data (public
domain) as packaged by the `@squawk/airspace-data` and `@squawk/navaid-data` npm packages (MIT);
hospital helipads (the US only) from the same NASR data as packaged by `@squawk/airport-data` (MIT),
with the FAA's names tidied, in `cloudwall/data/helipads.csv` (add or rename lines for your area).
`python3 tools/build_data.py` rebuilds them.
For an airport the tables don't cover, give its `iata`, `city`, `lat` and `lon` too.

**More places.** Add a `[[places]]` entry for each, by coordinates or ZIP code:

```toml
[[places]]
name = "Cabin"
zip = "97702"          # or lat = 44.0600 and lon = -121.3100
airport = "KRDM"       # optional: the closest major airport when left out
elevation_ft = 3600    # optional: the airport's when left out
```

On the desktop, the airport code beside "CloudWall" in the header opens a menu of the places.
"Set a location…" there takes a ZIP code or coordinates, shows where that is and the airline
airports near it, and keeps the closest major airport unless you choose another; the screen then
shows the new place. Places set up this way are saved beside the logbook (`places.json`) and can
be removed from the same menu; those in the config file stay. A removed place's logbook stays on
disk: set the same place up again and it carries on in it, while a different place given the
same name starts one of its own. Each screen remembers its own place, so the kiosk can show home
while a laptop shows the cabin.

"Use my location…" in the same menu (and "Use this device's location" in the Set a location box)
asks the browser where the device is and centres the radar there: if a place is already set up
within about a mile, the screen switches to it; otherwise the coordinates are filled in, to choose
the airport and save as above. Browsers give a page its location only over HTTPS or at
`localhost`, so a phone on the house network at `http://<address>:5050` can't use it: reach
CloudWall through whatever serves it over HTTPS (see the private link, below), or type a ZIP code.

The kiosk has no menu: it shows `[kiosk] place` (a place's name, the first when empty), and
`?place=` in the address picks one on any screen.

Each place keeps its own logbook, and its data is fetched only while a screen is showing it. What
isn't particular to a place is fetched once for all of them: a flight in range of two places is
looked up once (and, with a paid route provider, paid for once, from the one budget), two places
with the same airport share its weather, and the FAA's list of flight restrictions is downloaded
once however many places there are. A second place costs a second position feed and little else.

## Seats on board

Each flight card shows its seats, estimated from the operator and aircraft type with a bundled
table (`cloudwall/data/seats.csv`, no lookups or credits). Where an airline flies one layout
the card shows that number ("178 seats"). Where it flies several, it shows the range ("160–172 seats").
For other airlines it shows a typical count for the type ("about 166 seats"). Cargo flights count as
none. The Logbook totals the seats that flew over today and all time. Edit the CSV to add an
airline's layout; rows for a specific airline win over the typical ones.

## Emergencies, military jets, airspace and the sky

- **Emergencies.** An aircraft within range squawking 7700 (emergency), 7600 (radio failure) or
  7500 (hijack code) takes over the screen and turns it red, with an alert sound when sound is on.
  It must hold the code for two updates, so a code set by mistake for a second doesn't trigger it. On the
  desktop, "Hide for this flight" puts it back to normal and the red header chip brings it back; the
  kiosk stays red until the code is cleared.
- **Military jets.** Military aircraft that the network can place show on the radar like any
  other. Many fighters send altitude but no position. When receivers near Portland hear one,
  CloudWall shows "Heard nearby, no position" on the radar and Board, plus an idle slide.
- **Flight restrictions (TFRs).** The FAA's temporary flight restrictions within 30 nm are drawn on the
  radar, listed on the Weather tab with times, altitudes and the full notice, and shown on an idle
  slide while one is active. Drone-only restrictions are listed but don't interrupt the board.
- **Small fields nearby.** Around Vancouver that's Pearson Field, Grove Field in Camas, Troutdale,
  Scappoose and Hillsboro, whichever are within the tracking radius of home. Light aircraft low
  over one are labelled "Landing at Pearson Field" and so on, instead of being taken for PDX
  traffic, and each is drawn on the radar as a sectional chart draws it: a circle with its runways
  inside. Fields the airport table lacks are listed in `cloudwall/data/fields.csv`; add your own
  there, or list them under `[airport] others`.
- **Sun, moon and contrails.** The Weather tab shows first light, sunrise, sunset, last light, the
  moon's phase, rise and set, and a contrail forecast by altitude from the GFS weather model's
  upper-air temperature and humidity, and a flight card
  says when the aircraft is likely leaving a contrail.
- **The airports around, the temperature forecast.** The Weather tab's Reports can show any airport
  within `airports_radius_nm` (100 nm), its day of reports and its forecast explained; and the
  chart's temperatures go on past now from the GFS model, as an airport's forecast gives none.

These use free services (adsb.fi, tfr.faa.gov, aviationweather.gov, api.open-meteo.com) and pause
when no screen is open. Turn any of them off in `[extras]`.

## A wall panel

On the machine with the display (a Pi with a screen, say), as the desktop's user:

```sh
sudo python3 -m cloudwall install --role panel --wall http://<the wall>:5050/k/<key>
```

It opens the board full-screen whenever that user logs in to the desktop. On the wall's own
machine, leave out `--wall`: it finds its own address and key. (A panel set up the old way, with
`deploy/kiosk.sh` in the desktop's autostart, keeps working.)

## Three layouts

| Address | For | What it shows |
|---|---|---|
| `http://<server>:5050/` | A PC or laptop | Everything: Overhead, Board, Weather and Logbook tabs, the radar and sky switch, and the settings menu (sound and night mode). On screens 1200 px wide and up, Detailed adds a live list of every aircraft grouped by what it is doing, with the side view along the runways under it; click a flight to follow it. The arrow on the divider between the radar and the list hides or shows the list, and dragging the divider gives the radar more or less room (double-click it for the usual width); the flight card keeps its size, and each screen remembers its setting. The divider between the flight card and the radar, on any landscape window (Simple's side panel too), sets the card's width the same way: only the radar gives way, the list keeping its width, and each screen remembers it for each layout. On a wide, short window the radar's column keeps to the width of its disc and the card and the list share the rest; when the card is short, its route map moves beside the facts or takes the drawing's room (whichever shows the route bigger), then gives way, then the aircraft drawing does (the facts go into columns), so nothing runs into anything else. Simple on a wide window puts what's worth a look in a third column, past the radar. |
| `http://<server>:5050/` on a phone | A phone in the hand | The same tabs and switches, laid out for a phone. Upright, the page scrolls: the flight card at full width, then a square radar with its switches above and below it, the tabs along the foot and the status line held at the top. The Board becomes a two-line list (flight, route and when it's overhead; airline, type, altitude and speed), and Weather and Logbook stack into one column. Turned sideways, the card and radar sit side by side. Tapping a blip on the radar brings its flight card into view. |
| `http://<server>:5050/kiosk` | A 7.5" or 13.3" wall panel | Made to hang in a room and read from the sofa: one sheet of chart paper with corner marks at the screen's corners, and nothing on it smaller than 4% of the screen's height (about 7 mm on a 13.3" panel), so every word reads from three or four metres away. Across the top, the place, the next thing to happen after the aircraft on the card ("0:45 AS 67 overhead", "1:40 AS 2162 lands") and the clock. Then the aircraft over the house across the whole screen: its flight number beside its airline logo and type, with a photo of that very airframe at the right once one has loaded; where it's going, its own side elevation riding the line between the airports at its place along the way, with when it left, how far it has come and has to go, and when it gets in (with no route, the aircraft drawn beside where it is and which way it's heading); and how high, how fast and how soon it passes overhead (once past, how far away and which way to look). Along the foot, how many aircraft are about and any heard with no position. `[kiosk] view = "radar"` puts the radar beside the card, with only what reads from across the room (the aircraft and their labels, the runways and the compass points), and `"map"` the Map view. When nothing is overhead, the card turns to slides: the next aircraft over the house, the radar (with the card alone, and anything on it) beside what is on it in words, the side view along the runways while anything is landing or taking off (tap an aircraft in it for its card), the weather with a wind rose, the day so far, a flight restriction, fighters heard. An emergency squawk turns the screen red until it is cleared. |

The phone layout is chosen by screen size (up to 700 px wide, or 500 px tall when turned sideways),
so it follows the phone as it turns and also suits a narrow desktop window. `?mode=phone` forces it and
`?mode=desktop` keeps it off.

`?mode=kiosk` on any address does the same as `/kiosk`. The kiosk sizes everything from
the screen's height, so the 1024×600 and 1920×1080 panels look the same.

The kiosk has no buttons, so what it shows is set in the config file:

```toml
[kiosk]
view = "card"      # "card" (the default): the aircraft overhead across the whole screen;
                   # "radar" puts the radar beside it, "map" the Map view
radar = "atc"      # with the radar: "chart" (the default) or "atc"
tracks = true      # the selected aircraft's track, and one-minute lines
range_nm = 30      # 0 for the tracking radius, or 20 or 30
density = "simple" # the radar's labels: "simple" names the aircraft that matter, "detailed" every one
```

The address can override these on any screen: `/kiosk?view=radar&radar=atc&tracks=off&range=20&density=detailed`.

## Watching from outside the house: a private link

The screens need no login: only the owner, signed in on the control board, can set up places or
change settings. On a home network that is as it should be, but put on the internet (to watch from
a car's browser, or a phone away from home) the wall would show anyone who found the address where
the house is, and spend any paid route lookups as they watched. A private
link keeps it yours without a password to type each time: the key is part of the address, so a
bookmark or a favourite carries it.

It works one of two ways:

- **Only at the link** (`sudo cloudwall --private-link only`): every other address is turned away.
  For a wall with nothing else in front of it.
- **At the link, and behind a password** (`sudo cloudwall --private-link also`): the link is one
  more way in. Every other address answers as it did, behind Caddy's password, so a browser that
  can type it still can; the link opens the wall with no password, for a car's browser or a wall
  panel that can't. CloudWall checks the key at the link itself, and Caddy is told to let addresses
  under `/k/` past its password (in CloudWall's site in the Caddyfile, `basic_auth` gets a matcher
  for every other address; the old file is kept as `.before-link`).

(The control board's Access page does the same; from a checkout run with `make run`, use
`.venv/bin/cloudwall` in place of `sudo cloudwall` here and below.) Either makes a key that is easy
to type once on a touchscreen and hard to guess, sixteen lower-case letters in four groups you can
say aloud such as `tafo-kemi-luza-nobe`; writes it into the settings under `[server]`; restarts
CloudWall's service; and prints the links to open, with CloudWall's name on the internet
(`[server] address`) or this machine's address filled in:

```
  Anywhere (a phone, a car's browser):  https://sky.example.com/k/tafo-kemi-luza-nobe/
  A wall panel:                         https://sky.example.com/k/tafo-kemi-luza-nobe/kiosk
```

The link with nothing after it is the full page, as on a PC (a car's screen is wide enough for
it); with `kiosk` after it, the wall panel's page, made to read from across a room. Open each once
on its screen and keep it as a bookmark or favourite. The key works typed with or without its
hyphens, and in capitals or not.

| Command | What it does |
|---|---|
| `cloudwall --private-link` | Shows the links when a key is set; makes one when not |
| `cloudwall --private-link also` | The link as one more way in, past Caddy's password (makes a key if there is none) |
| `cloudwall --private-link only` | The link as the only way in (makes a key if there is none) |
| `cloudwall --private-link new` | A fresh key: the old link stops working at once |
| `cloudwall --private-link off` | Takes the key away: CloudWall answers as it did before the link |

To do it by hand instead: `cloudwall --new-key` prints a key; put it in the config file as
`key = "..."` under `[server]`, with `link_only = false` for the second way, and restart CloudWall.
For Caddy, in CloudWall's site:

```
sky.example.com {
	@not_private_link not path /k/*
	basic_auth @not_private_link {
		...
	}
	reverse_proxy 127.0.0.1:5050
}
```

then `sudo systemctl reload caddy`. `cloudwall doctor` says when Caddy still asks for its password
at the link, and `sudo cloudwall doctor --fix` (or the button on the Access page) makes that change.

A wall panel at home, showing a wall that runs elsewhere (on a server on the internet): on the
panel's machine, with CloudWall's code there, run

    sudo cloudwall install --role panel --wall https://sky.example.com/k/tafo-kemi-luza-nobe

and it opens that wall's kiosk page full-screen whenever its desktop starts. `[kiosk]` in the
wall's settings says what it shows (above), and the Wall panel page of the control board sets it.

What to know:

- **Only at the link, every screen needs it**, the ones at home too. A wall panel on
  CloudWall's own machine finds the key by itself when installed (`cloudwall install --role panel`);
  one on another machine is given the link with `--wall` as above. Any other address, for the page
  or for its data, answers only "This CloudWall is private".
- **At the link and behind a password, nothing else changes**: bookmarks without the key go on
  asking for the password. Turn the link off and the password is all there is again.
- **Nothing expires.** The key travels in the address of everything the page asks for, so there
  is no cookie to be cleared and nothing to sign in to again.
- **Whatever put CloudWall on the internet** (a reverse proxy, a tunnel) should serve it over
  HTTPS, so the key isn't sent in the clear. Only at the link, it no longer needs a password of its
  own for CloudWall's address; at the link and behind a password, it keeps one, and `cloudwall
  doctor` says if it hasn't.
- **Anyone who has the link has CloudWall.** To take it back, run
  `sudo cloudwall --private-link new`: the old link stops working at once. Joined stations carry
  on: they prove who they are with their own keys.
- **A key of your own** must be at least 12 letters and digits (letters, digits and hyphens
  only). Take the key out of the config to go back to an open CloudWall.
- Anything else that reads CloudWall's data (a Home Assistant card, a script) uses the same
  prefix: `/k/<key>/api/state`.

## The ATC radar

The ATC style draws the radar as a terminal controller sees it on STARS, the FAA's terminal
radar display, following its conventions (layouts, symbols, colours and timings as described
by the FAA's STARS documentation and the open-source [vice](https://github.com/mmp/vice) STARS
simulator). Like a real one, it has no chart underneath: a controller's screen is black, with
line maps ("video maps") of what the controller needs on top:

- **The screen** is square. Its range (15, 20 or 30 nm) is from the centre to the edge, as on
  STARS, so the corners reach about 1.4 times as far; the server fetches traffic out to them. A
  compass runs along the edge, a tick every 5° and the bearing every 10°. Range rings are every
  5 nm. The grey video map has the runways, the final approach courses marked every mile, the
  Class B and C airspace around (Portland's Class C, its surface area and five shelves, each
  marked with its ceiling over its floor in hundreds of feet: `40/SFC`, `40/17`), the airport's
  own Class D if it has one, the VOR and TACAN stations (Battle Ground, Columbia, Newberg) as
  hexagons with their identifiers, the river and the small airfields; flight restrictions are
  outlined in yellow. `[map] atc` can still put an FAA chart underneath (below).
- **Targets** are blue (STARS's fused tracks), each with a position symbol on it. A track with
  a flight plan shows the letter of the position that owns it: here **A** for an arrival at the
  airport, **D** for a departure, **C** for the rest (the en route centre's). A track with no
  flight plan (VFR on code 1200) shows **\*** with a limited data block, its altitude; one
  reporting no altitude shows **+** and no block.
- **Full data blocks**, at the end of a leader line, read:

  ```
  ASA512          callsign
  037 17 F        altitude (hundreds of ft), ground speed (tens of kt), rules, wake category
  ```

  The second line takes turns with the aircraft type (`037 B739`) on STARS's clock: two
  seconds of speed, one of type. The rules letter is `V` for VFR; the wake category is the
  FAA's Consolidated Wake Turbulence group, A (super) to I (small). Emergency codes show in
  red above the callsign: `EM` (7700), `RF` (7600), `HJ` (7500). Blocks are green, and white for
  the aircraft this screen tracks, the one overhead. Leaders point north unless that crowds
  another block, then whichever of the eight directions is clear, as a controller would set
  them; blocks to the left of their leader are right-justified against it.
- **History dots** trail the aircraft this screen tracks (only that one, to keep a busy scope
  clear), five of them 4.5 seconds apart (as near as the feed's updates allow) in fading blues,
  and a white **predicted track line** shows a minute ahead of every target. Tracks turns both
  off.
- **The System Status Area**, top left: the status indicator, UTC time with seconds and the
  altimeter setting, `OK/OK/NA`, the range and line length (`15NM PTL: 1.0`), the airport's
  altimeter from its weather report (`PDX 30.02A`), active emergency codes in red, and a general
  information line with the runways in use and the wind.
- The radar's buttons take on the display control bar's look: dark green, lit when on.

## Better routes with a paid provider (optional)

The free route lookup goes by flight number and is often wrong: it only knows the route
a flight number was last seen on, and airlines reuse flight numbers. With a key for the
official [Flightradar24 API](https://fr24api.flightradar24.com) or
[FlightAware AeroAPI](https://www.flightaware.com/commercial/aeroapi/), CloudWall asks
which flight is actually in the air and also shows its arrival time. Add the key to
your config and restart:

```toml
[flightradar24]        # or [flightaware]
api_key = "your-token"
monthly_credits = 30000  # credits your plan includes per billing period (Explorer: 30000)
safety_margin = 0.15   # held back and never used: plans for 85% of the allowance
billing_day = 1        # day of the month your plan renews
mode = "always"        # live routes for every airliner near the house
```

Flightradar24 routes come from its flight-summary endpoint, which costs 1 credit per
flight (the live-positions endpoint costs 8), and include the actual takeoff time;
airport details come from a bundled airport table (airportsdata, MIT licence) rather than
the 50-credit airport endpoint. CloudWall works out each request's cost from Flightradar24's
price list, and checks its total against Flightradar24's own usage report every hour.
Flightradar24 doesn't offer scheduled departure or arrival times, so arrival times shown
are estimates unless the flight has landed.

Lookups are billed, so CloudWall is frugal with them:

- only airliners heading for the house (from about 10 minutes out), overhead, or pinned on a screen are
  looked up, early enough that the right route is on screen when they arrive;
- `mode = "fallback"` saves lookups by asking only when the free route looks wrong;
- each flight is looked up once and remembered for 45 minutes, airports for a year; a lookup
  that fails, or finds only the flight's previous leg (just after takeoff), is tried again
  after five minutes, not on every update;
- each day may use the budget that's left divided by the days left in the billing period, so
  busy days can borrow from quiet ones but the period's total never exceeds the budget; when
  it's reached, routes come from the free database until the plan renews. `daily_limit` adds
  an optional fixed cap per day. The Logbook shows the day's and the period's usage;
- a rejected key or exhausted credits pauses lookups for an hour instead of retrying.

Flightradar24 also offers a free sandbox token for testing: set `sandbox = true`. It
returns fixed sample data, so routes will not match what is overhead.

## Where a flight took off, from OpenSky (optional, free)

With a free [OpenSky Network](https://opensky-network.org) account, CloudWall asks OpenSky for
two things it can't hear itself: where the flight overhead took off (the start of OpenSky's track
of it, when that is on or low over an airport), and an airframe's flights of the last two days
(on the panel a tap on its drawing opens; OpenSky works flights out overnight, so today's appear
tomorrow). A free route that starts somewhere other than where the flight took off is marked
doubtful. Create an API client on your OpenSky account page and add it:

```toml
[opensky]
client_id = "you-api-client"
client_secret = "its secret"
daily_limit = 400      # the most requests a day (UTC), whatever OpenSky's credits allow; 0: no limit of its own
```

Only the aircraft overhead, coming over or followed on a screen are asked about, and only while
a screen is open; each answer is kept half an hour (an airframe's flights six hours). When OpenSky
says the day's credits are used up, CloudWall waits as long as it says.

## What the transponders say

Besides positions, readsb decodes what many transponders answer when ground radars question them,
and CloudWall keeps all of it (`air`, `transponder`, `reception` and `pos_source` on each aircraft,
in API.md): airspeed and Mach, the wind and temperature measured aboard, bank, headings, the
altimeter setting the crew dialled in, how good the position is, and how loud your own receiver
hears it. From those the board works out the wind and temperature aloft by height (`aloft`),
whether aircraft are losing GPS accuracy together as jamming makes them (`gps`), which aircraft are
flying circles (`circling`), and how far your receiver hears today (`hearing`).

## Only while someone is looking

CloudWall makes requests to the flight-data and weather services only while a screen
has the board open (a hidden browser tab doesn't count). After 90 seconds with no screen,
`[tracking] when_idle = "pause"` (the default) stops every request but those to your own
receiver, which cost nothing, so the logbook keeps what it hears (with no receiver, nothing is
asked); `"log"` also keeps checking the public feed every 15 seconds so the logbook stays
complete. Either way, no paid route lookups and no weather requests are made while nobody is
looking. With several places this holds for each: a place no screen is showing asks only your
receiver (or, with `"log"`, makes the slow position check).

## Notes

- Routes are looked up by callsign and are sometimes stale. CloudWall checks each route
  against where the aircraft actually is and greys it out as "route unverified" when
  they disagree.
- `[source] urls` lists position feeds, tried in order with automatic failover. Any
  readsb-style JSON feed works, including your own ADS-B receiver's `aircraft.json`. With
  `merge = true` the first is your receiver, asked every update alongside the public feeds after it,
  and the two are combined: every aircraft either sees, your receiver's fresher position where both
  see one, and every position moved on along its track to the same moment (using each record's
  `seen_pos`), so a public feed running a few seconds behind never pulls an aircraft backwards.
  `deploy/feed-tunnel/` connects a receiver at home to CloudWall on a server elsewhere.
- The public networks differ in who may read them and how often. CloudWall reads the limits each
  reports and spaces its requests out so they last the day, leaves one that refuses alone for a
  while, and goes back to the first (main) feed every few minutes after a standby has stood in.
  Some networks answer only their feeders, known by the internet address the feed comes from
  (airplanes.live since autumn 2026): with `[source] via_station = "auto"` (the default) your
  receiver's station, joined to the wall, asks those for it from your home address. The control
  board's Feeds page lists every network a receiver can share with, says which yours feeds, and
  checks them all, from your home address and from the server, beside your receiver, then
  recommends an order. A feeder's key for adsb.lol (`adsblol_key`) or Fly Italy ADSB
  (`flyitaly_key`) raises their limits.
- The radar sits over a real map (Esri's dark grey basemap by default, at `opacity` 0.45; `[map] style`
  can be `light`, `satellite`, `osm` or `off`, or `url` can point at any raster tile service,
  such as CARTO with your own API key:
  `url = "https://basemaps.cartocdn.com/dark_nolabels/{z}/{x}/{y}.png?key=YOUR_CARTO_KEY"`).
  It can also be one of the FAA's aeronautical charts: `sectional` (the VFR Sectional, with its
  airports, airspace and landmarks), `terminal` (the VFR Terminal Area chart, more detailed,
  where there is one: Portland has one; the Sectional elsewhere), `ifr-low` or `ifr-high`.
  The ATC style can have one too, `[map] atc` (none unless set, as on a real controller's
  screen). CloudWall downloads each tile once, caches it for a
  month next to the logbook, and serves it to the display itself, so the map provider sees
  only your server and an API key never reaches the browser.
- The flight card draws the flight's route on a real map too: the great circle between its
  airports over Esri's satellite imagery, framed to fit the trip (a hop to Seattle, a coast to
  coast, or Tokyo across the date line) with room round each end to show where it lies. Which
  way it's going is drawn in: a ring where it set out from, the flown part in magenta, the
  aircraft where it is now, pointing along the route, the rest dashed to an arrowhead at the
  destination. A bar in the corner says how far across the map is, in nautical miles and miles.
  Country borders, state and province lines and names are drawn over it: the states, provinces
  and countries the route crosses, in faint capitals, and towns and cities of like importance for the map's scale (Natural Earth's own
  ranking, so a town is named only where a map that close would name it), spaced out along the
  route like the stations on a line, then others either side of it to find your way by, each
  named on the side away from the route and never across it. A place of a few thousand people
  is named only where the map would otherwise have almost no names (an ocean, the far north):
  Boise to Portland shows Bend, Salem and Pendleton, not the hamlet the line happens to cross.
  They come from Natural Earth (public domain), bundled in `cloudwall/web/maps/world.json`.
  `[map] route` can be `light`, `dark`, `osm`, or `off` for the plain arc. Its tiles come from
  zoom 0 to 6 only, the one map CloudWall serves for the whole world, cached the same way.
- The charts are the FAA Aeronautical Information Services' own tiled charts (public domain),
  current to the 56-day chart cycle within a month. `cloudwall/gather/charts.py` keeps every map and
  chart in one place and serves each at `/tiles/<layer>/z/x/y`, so a new use for a chart is a
  layer name in the display.
- Runways are drawn from the bundled runway table, with extended centrelines for the main
  direction. A hand-drawn map can add rivers and town names: PDX has one
  (`cloudwall/web/maps/kpdx.json`, approximate), drawn when the real map is off and in the ATC
  style. For another airport, add a file named after its ICAO code.
- Aircraft photos come from planespotters.net and load directly in the browser.
- The side elevations are drawn in the browser from measurements, not stored as pictures. Each
  family (`cloudwall/web/js/profiles/`) records its fuselage outline, flight-deck glazing, doors
  and windows, wing planform, nacelles, wingtip devices, fin and tailplane in metres, taken from
  the manufacturers' airport planning manuals (Boeing ACAPs, Airbus and Embraer planning
  documents) where they exist and from published dimensions and 3-view drawings otherwise;
  each family cites its source. Stretches of a family share one nose and tail, so a 737-900 is
  a longer 737-700, not a scaled one. `silhouette.js` turns a profile into the drawing: the
  wing is projected into side view from its sweep and dihedral, nacelles hang on pylons, and so
  on. To add a type, give it a line in `cloudwall/data/types.csv` (its shape and length) and map
  its ICAO code to a family in the right group file; to add a family, measure it the same way.
  `tests/test_silhouettes.py` checks that every type in the table has
  a profile and draws cleanly (it needs Node).
- Airline logos are fetched by airline code from a public logo service (pics.avs.io) the
  first time each airline appears, cached on disk, and shown on a white tile. Logos are
  the airlines' trademarks, so none are included in this repository; `[logos] enabled =
  false` turns them off, and `url` can point at another source.
- The look is an aeronautical chart laid out like a set of engineering drawings: cool chart
  paper, navy ink, chart blue for traffic and magenta only for the aircraft overhead, switching
  to a night chart after dusk. Panels are framed as drawing sheets with corner marks, type plates
  sit on a drafting grid with their ICAO type designator, the radar carries a compass bezel, and
  the clock shows UTC beside local time. Type is B612, the typeface Airbus designed for cockpit
  displays, bundled under the SIL Open Font License (see `cloudwall/web/fonts/`), so the board
  looks the same on every machine. Words, labels included, are set in B612 in sentence case; B612
  Mono is kept for codes read a character at a time: callsigns, airports, type designators,
  runways and weather reports.
- Airlines are one table, `cloudwall/data/airlines.csv`: the code a callsign starts with, the code
  its flights are sold under (which its logo and flight numbers go by), its name, whether it flies
  freight only, and its livery's colours for the board. Add a line to teach CloudWall an airline.
  An aircraft's airline name comes from its callsign too, so the name, logo and flight number
  always agree (SkyWest's flights as SkyWest's, unless a paid route says whose brand it flies
  under); Horizon, which only ever flies as Alaska, shows as Alaska, "operated by Horizon Air".
- The screens need no login; setting up places and settings is the owner's, signed in on the
  control board. Requests to add or remove places that come from another site's page are refused.
- To watch it from outside the house without a password to type each time, give it a private
  link: see [Watching from outside the house](#watching-from-outside-the-house-a-private-link).
- Anything else on your network can read what the screens read: [API.md](API.md) lists every
  answer, key by key (a Home Assistant card or a widget needs only `/api/state`).
- The logbook notes where each flyover's closest point was and which way it was flying, as well as
  how near, high and fast.
- Tests: `python3 -m unittest discover -s tests` (no network needed; they also run on every pull
  request). The ones that walk the page in a browser need Playwright and are skipped without it:
  `npm install --no-save playwright && npx playwright install chromium`.
  [ARCHITECTURE.md](ARCHITECTURE.md) maps the code.
- CloudWall is released under the MIT licence ([LICENSE](LICENSE)). The bundled tables and the
  typeface keep their own licences, beside them in `cloudwall/data/` and `cloudwall/web/fonts/`.
