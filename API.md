# What CloudWall's server answers

Everything a screen draws comes from a handful of JSON answers. CloudWall's own page reads them,
and so can anything else on your network: a Home Assistant card, a widget, a script. This is what
is in each, key by key.

`tests/test_api.py` reads the tables below and checks them against what the server really sends:
a key added, dropped or renamed in the code fails the tests until this file says so. So the tables
are what the server does, not what it once did.

**A private link.** With `[server] key` set (see the README), every address below is under
`/k/<key>/` (`/k/<key>/api/state`), and a request anywhere else is answered 401 and nothing more.
With `[server] link_only = false` as well, the plain addresses answer too (behind whatever password
is in front of CloudWall), and only an address under `/k/` with the wrong key is answered 401.

**What can change.** A key may be added at any time, so ignore the ones you don't know. Taking a
key away, or changing what one means, raises `api` in `/api/state` (it is `1` now).

**Units.** Altitudes are feet, speeds knots, distances nautical miles, rates of climb feet a
minute, bearings and tracks degrees true, temperatures °C, times seconds since 1970 (UTC).
`null` means not known.

**Which place.** Every `/api/...` request can carry `?place=<id>` (the ids are in `places`
below); without it the answer is for the first place. `?kiosk=1` instead asks for the place the
wall panel is set to show.

## `GET /api/state`

The board as it stands, for one place. Asking counts as a screen looking at that place: its data
is fetched only while something asks (see "Only while someone is looking" in the README).

| Parameter | Meaning |
|---|---|
| `range` | How far out the asker's radar shows, in nm (one of `ranges`). The feed is asked that far while something keeps asking; left out, the tracking radius. |
| `square=1` | The radar is the ATC style's square, whose corners reach 1.4 times as far. |
| `reach=` | How many times `range` the view reaches from home (1 to 3): the corners of the Map view or the chart radar, each a rectangle the shape of its panel, and further for a view centred on the device away from home. Aircraft out there come in `beyond`. |
| `pin` | The `hex` of a flight this screen follows: it takes `hero` for this request only. |

<!-- shape: state -->
| Key | Present | What it is |
|---|---|---|
| `api` | always | The version of this shape: `1`. |
| `now` | always | The server's clock when it answered. |
| `status` | always | The position feed: `source` (its host), `ok`, `updated` (when positions were last received), `error` (the last failure's words, or null), `storage` (why the logbook or heatmap couldn't be saved on the last update, or null: the board carries on without them) and `every` (seconds between updates: a screen asks about as often). |
| `place` | always | The id of the place this answer is for. |
| `places` | always | Every place being watched: `id`, `name`, `icao`, `iata`, `city`, `zip`, `lat` and `lon` (to three decimals, a few hundred feet, so a screen using its own location can find a place already there), and `added` (true if it was set up from a screen, and so can be removed). |
| `home` | always | The place itself: `name`, `lat`, `lon`, `elevation_ft` (and `zip` if it was set by one). |
| `airport` | always | Its airport: `icao`, `iata`, `name`, `city`, `lat`, `lon`, `elevation_ft`, `tz` (its IANA time zone, "America/Los_Angeles": the house's, which the screens' clocks keep; or null); `runways` (each `name`, `ends` as two `[lat, lon]`, `length_ft`); `others`, the small fields nearby (`code`, `icao`, `name`, `city`, `lat`, `lon`, `elevation_ft`, `runways`); `airspace` (Class B, C and its own D: `id`, `class`, `floor`, `ceiling`, `label`, `rings`); `navaids` (`ident`, `name`, `type`, `lat`, `lon`); `helipads`, the hospital helipads out past the radar's longest range (`code`, `name`, `short`, `city`, `lat`, `lon`, `elevation_ft`; the US only). |
| `tracking` | always | The `[tracking]` settings in force: `radius_nm`, `overhead_nm`, `max_overhead_alt_ft`, `poll_seconds`, `receiver_seconds`, `when_idle`, `idle_after_seconds`. |
| `ranges` | always | The ranges a radar can ask for, in nm: the tracking radius, then the longer ones. |
| `kiosk` | always | The `[kiosk]` settings as saved (a change from the control board is here at the next poll, with no restart): `place`, `view` (`card`, `radar`, `map` or `sky`), `radar`, `tracks`, `range_nm`, `density` (`simple` or `detailed`), `quiet` (the panel's quiet hours, "23:00-06:30", or ""). |
| `aircraft` | always | Every aircraft within the tracking radius, nearest first: [aircraft](#an-aircraft). |
| `beyond` | always | Aircraft in the air past the tracking radius, there only while a screen asks to see past it (a longer `range`, or `square` or `reach`). They are for the radar alone: never looked up, never on the card. |
| `hero` | always | The aircraft on the flight card: the one this screen follows, else the one overhead; else null. An [aircraft](#an-aircraft) with its track. |
| `overhead` | always | The `hex` of the aircraft overhead, whatever this screen follows; or null. |
| `pinned` | always | The `hex` asked for with `pin`, if it is within the tracking radius; else null (it has left: stop asking). |
| `next` | always | With no `hero`: the aircraft due overhead soonest, or null. |
| `emergency` | always | Aircraft squawking 7500, 7600 or 7700 for two updates running, nearest first. |
| `flow` | always | Which way the airport is landing, from recent arrivals: `dir` ("west"), `label` ("West flow"), `runways` ("28L / 28R"). Null until one has been seen, and after an hour without. |
| `trail_s` | always | Seconds between positions in a `trail`, as the feed is actually answering. |
| `today` | always | Flyovers logged today. |
| `seats_today` | always | The seats estimated to have been on them. |
| `weather` | always | The airport's latest report in short, or null: `station`, `raw`, `time` (when it was observed), `stale` (true when that is over 2.5 hours ago: it says how things were), `category`, `temp_c`, `wind_dir`, `wind_kt`, `gust_kt`, `visibility`, `cover`, `clouds`. |
| `tfrs` | always | Flight restrictions nearby: [a restriction](#a-flight-restriction). |
| `heard` | always | Military aircraft heard nearby that send no position: an aircraft's [feed keys](#from-the-feed) with `lat` and `lon` null, plus `rough_nm`, how far the receiver that heard it is. |
| `contrails` | always | The contrail forecast in short, or null: `summary`, `persistent` and `short` (each `[from_ft, to_ft]` or null), `at`, `source`. |
| `live_routes` | always | The paid route provider's state, or null without one: `name`, `label`, `enabled`, `mode`, `unit`, `margin`, `used_today`, `daily_limit`, `period_used`, `period_budget`, `monthly_limit`, `resets`, `reported`, `problem`. |
| `basemap` | always | The radar's map: `enabled`, `style`, `attribution`, `opacity`, `zooms`, `reach_nm` (how far from home its tiles are served). |
| `charts` | always | The chart layers the server can serve as tiles: `map`, `atc` (or null) and `layers` by name, among them `world`, the flight card's route map, served everywhere at zooms 0 to 6 (absent when `[map] route` is off). |
| `logos` | always | Whether airline logos are served at `/logos/<IATA>`. |
| `aloft` | always | The wind and temperature aloft as the aircraft measured them in the last half hour (their `air`), or null when none reported any: `bands` (each 3,000 ft deep, lowest first: `ft` (its middle), `wind_dir`, `wind_kt` (the aircraft's winds averaged as arrows), `temp_c`, `isa_c` (how much warmer than the standard atmosphere, negative colder), `n` (aircraft), `at` (the latest report)), `aircraft` (how many reported) and `words` (the strongest wind and the temperature high up, in sentences). |
| `gps` | always | Whether aircraft nearby are losing their GPS accuracy, as jamming makes them: over the last ten minutes, `degraded` (aircraft in range whose position has fallen below GPS's accuracy after being good, or that readsb marks so), `of` (aircraft judged), `likely` (true when enough have, together, that interference is the likely cause), `hexes` (those aircraft) and `words` (or null when none has); null with no aircraft to judge by. |
| `hearing` | always | How far your own receiver hears, or null when it isn't one of the feeds: `heard` (aircraft it hears now), `mlat` and `tisb` (of those, placed by multilateration or relayed from radar), `furthest_nm` (the furthest it hears itself now) and `record` (today's furthest: `dist_nm`, `dir`, `hex`, `ident`, `type`, `alt`, `at`; or null). |
| `restart` | always | True when the server's code has changed on disk since it started: it wants restarting. |
| `started` | always | When this server started (unix seconds). A page that sees it change loads itself again, to run the page that came with the new server. |
| `health` | always | How CloudWall's own check of itself stands (`/api/health` has it in full): `worst` ("ok", "warn" or "fail"), `problems` (how many open), `checked` (when it last looked, or null before it has), `major` (the summary of a problem that stops CloudWall doing its job, or null: every screen says it), `major_title` (that problem in a few words) and `subtle` (the title of a problem the screens don't show, where what they show looks right but isn't, such as a frozen feed or a deaf receiver; or null). |

### An aircraft

One record for each aircraft, built up in three steps. Every record has the first two groups.

#### From the feed

<!-- shape: aircraft.feed -->
| Key | Present | What it is |
|---|---|---|
| `hex` | always | Its ICAO 24-bit address, lower case: what identifies it. |
| `callsign` | always | What it is transmitting ("ASA512", "N751SP"), or null. |
| `reg` | always | Its registration, or null. (Filled in from the airframe lookup when the feed has none.) |
| `type` | always | Its ICAO type designator ("B739"), or null. |
| `desc` | always | The feed's description of the type ("Boeing 737-990ER"), or null. |
| `category` | always | Its ADS-B emitter category ("A3"), or null. |
| `alt` | always | Barometric altitude; 0 when it says it is on the ground. |
| `alt_gps` | always | Geometric altitude. |
| `on_ground` | always | True on the ground: by its own word, or because it is slow at about field level. |
| `gs` | always | Ground speed. |
| `track` | always | The way it is going over the ground (its heading, where the feed has only that). |
| `vrate` | always | Rate of climb; negative descending. |
| `lat` | always | Latitude. |
| `lon` | always | Longitude. |
| `squawk` | always | Its transponder code, as text ("1200"). |
| `emergency_status` | always | The transponder's own emergency status when it sends one ("general", "nordo", "unlawful", ...), or null. |
| `military` | always | True for a military aircraft. |
| `private_owner` | always | True when the owner has asked not to be identified (LADD, PIA): `owner` is then null. |
| `year` | always | The year it was built. |
| `owner_op` | always | Its owner or operator, as the feed has it. |
| `target_alt` | always | The altitude selected on its autopilot. |
| `modes` | always | What its autopilot says it is doing: any of "autopilot", "approach", "lnav", "vnav", "althold", "tcas". |
| `air` | always | What its own instruments say, from the transponder's replies to radar interrogations (mostly airliners and bizjets), or null when it sent none: any of `ias` and `tas` (indicated and true airspeed), `mach`, `wind_dir` and `wind_kt` (the wind it is flying in, as worked out aboard: the way it blows from), `oat_c` (outside air temperature), `tat_c` (total air temperature, warmed by its speed), `roll` (degrees of bank, negative left), `turn_rate` (degrees a second), `heading` and `heading_mag` (where its nose points, true and magnetic), `heading_sel` (the heading selected on its autopilot), `qnh_hpa` (the altimeter setting its crew dialled in), `fms_alt` (the altitude its flight computer is flying to). |
| `transponder` | always | How good its transponder says its position is, or null: any of `version` (its ADS-B version, 0 to 2), `nic` (integrity, 0 to 11: 8 or more is a GPS fix to within 0.1 nm), `rc_m` (that containment radius, metres), `nac_p` (position accuracy, 0 to 11: 8 or more is within 93 m, 10 within 10 m), `nac_v` (velocity accuracy), `sil` (0 to 3, the chance the integrity is wrong), `gva`, `sda`, `nic_baro` (whether its pressure altitude is cross-checked); `spi` (true while its pilot presses IDENT, as a controller asks), `alert` (true just after its squawk was changed), `gps_lost_at` (when its position was last good, while it has lost GPS accuracy since). |
| `reception` | always | How your own receiver hears it, or null when your receiver didn't (or isn't one of the feeds): `rssi` (signal strength in dBFS, 0 the loudest), `messages` (heard since it came in range), `seen_s` (seconds since its last message), `dist_nm` and `dir` (how far and which way from the receiver). |
| `pos_source` | always | How its position was found: "adsb" (sent by itself from GPS), "mlat" (worked out from when several receivers heard it), "tisb" (relayed from ground radar), "adsr" (relayed from the other ADS-B frequency), "adsc" (by satellite), "modes" or "other"; null when the feed doesn't say. |

#### Worked out for every aircraft

<!-- shape: aircraft.derived -->
| Key | Present | What it is |
|---|---|---|
| `dist` | always | How far it is from home. |
| `brg` | always | Its bearing from home. |
| `compass` | always | That bearing as one of sixteen points ("NNW"). |
| `elev` | always | How high above the horizon to look for it, in degrees; null without an altitude. |
| `cpa_s` | always | Seconds until it is closest to home, if it holds its track and speed; 0 when it is already going away. |
| `cpa_nm` | always | How close that will be. |
| `phase` | always | "ground", "climbing", "descending" or "level". |
| `cwt` | always | Its type's wake category, "A" (super) to "I" (small), or null. |
| `flight_no` | always | Its flight number as a departure board shows it ("AS512"), or null: from its route once looked up, else from its callsign. |
| `ident` | always | The name every view gives it: `flight_no` spaced as a board shows it ("AS 512"), else its callsign, registration or hex. |
| `airline` | for an airline's flight | The airline's name: the one a passenger would book with (from its callsign, until it is looked up). |
| `emergency` | always | The badge for a trouble code it is showing ("EMERGENCY 7700"), or null. |
| `spc` | with a trouble code | The code itself: "7500", "7600" or "7700", by its squawk or its transponder's status. |
| `icon` | when its kind is known | Which kind of traffic the radar draws it as: "light", "twin", "turboprop", "bizjet", "regional", "airliner", "heavy", "quad", "fighter", "heli", "tandem", "tiltrotor", "gyro", "glider", "seaplane", "ultralight", "drone", "airship" or "balloon". An aircraft nothing identifies (no type, description, airline or emitter category) is drawn as a "fighter" once it flies faster than the FAA allows below 10,000 feet (250 knots, allowing for height and wind from its ground speed), and for half an hour after. |
| `colors` | for an airline CloudWall has colours for | Its livery: `[main, accent]`, each "#rrggbb". |
| `contrail` | in the air, within the tracking radius | "persistent" or "short" if it is likely leaving a contrail, else null. |
| `activity` | in the air | What it is doing: "arr" (arriving at the place's airport), "dep" (departing it), "loc" (flying locally: no flight plan, or to and from a small field nearby) or "pass" (passing over). Every screen colours it by this. |
| `notable` | when it is worth a look | Why: "emergency", "medical", "military", "rare" (a rare type) or "unusual" (a balloon, airship, glider, gyrocopter or twin-rotor helicopter). |
| `medical` | for a medical flight | True: its transponder's lifeguard status, an air ambulance's operator or callsign, or a helicopter landing at or lifting off from a hospital's helipad (one with nothing medical in its name must be seen right at the helipad on two updates running). |
| `hospital` | when a helicopter's hospital is clear | The helipad it is landing at, has just lifted off from or (a medical one) is heading for: `code`, `name`, `short`, `city`, `lat`, `lon`, `state` ("landing", "left" or "heading"), `dist_nm`, and `eta_s` (seconds to get there, from `now`) unless it has left. |
| `tail` | in the air | Its last four minutes as reported, `[lat, lon, alt]` oldest first (`alt` in feet, or null), at most 24 points evenly thinned: the side view's path in height, and (its newest half) the radar's short track behind it. |
| `coasting` | while the feed has lost it | A followed flight the feed left out is carried on along its track for up to 30 s: since when. Its position is then an estimate. |

#### Looked up, for the aircraft that matter

The ten nearest, any due overhead within ten minutes, any a screen follows and any in an emergency
are looked up; the rest have none of these keys. A lookup never holds an answer up, so its result
appears a few seconds after the aircraft does.

<!-- shape: aircraft.details -->
| Key | Present | What it is |
|---|---|---|
| `shape` | always | Its type's broad shape, for its drawing: "piston", "heli", "turboprop", "bizjet", "regional", "narrow", "wide", "quad" or "fighter". |
| `length` | always | Its type's overall length in metres. |
| `known` | always | False when `shape` and `length` are a guess from its emitter category (or, for one taken for a fighter, its speed), not from the table of types. |
| `airline_iata` | always | The code its airline's logo is served under (`/logos/AS`), or null. |
| `seats` | always | Seats on board, estimated: `n`, `lo`, `hi` and `basis` ("airline", "type" or "cargo"); or null. |
| `local` | always | "arriving" at or "departing" the place's airport or a small field nearby, "local" (low over a small field), or null. An aircraft that isn't looked up gets it too, from how it is flying near the airport. |
| `local_inferred` | when `local` isn't from its route | True if `local` was made out from how it is flying; false if there was nothing to go on. |
| `local_field` | at a small field | The field: `code`, `name`, `city`. |
| `landing_est` | arriving with no believable route | When it should land. |
| `type_name` | when anything names the type | The type in words ("Boeing 737-990ER"). |
| `model` | once its airframe is found | The registry's name for the model, which tells variants apart. |
| `owner` | once its airframe is found, or the feed names one | Its registered owner; null for a `private_owner`. |
| `age` | when its year is known | Years since it was built. |
| `operated_by` | when another airline flies it | The airline operating the flight for `airline`. |
| `photo` | once a credited photo is found | A photo of this airframe: its address. |
| `photo_link` | with `photo` | The photo's page at planespotters.net. |
| `photo_by` | with `photo` | Its photographer. A photo must be shown with this credit and that link. |
| `route` | once a route is found | [A route](#a-route). |
| `takeoff` | in the air, once OpenSky says where it took off | The airport its flight left from, from the start of the OpenSky Network's track of it (needs `[opensky]` set up): `code`, `icao`, `iata`, `name`, `city`, `lat`, `lon`, and `at` (when it was first heard there). A free route that starts elsewhere is marked not `plausible`. |
| `route_pending` | while a paid route is on its way | True: the free route, which may be out of date, is held back for the second or two it takes. |

#### Only sometimes

<!-- shape: aircraft.other -->
| Key | Present | What it is |
|---|---|---|
| `circling` | once it has flown a full circle in the last ten minutes | `turns` (whole circles in that time) and `dir` ("left" or "right"): holding, orbiting, sightseeing or training. |
| `heard_by` | with your receiver merged in | "receiver" when your own receiver heard it in the last minute, else "public" (only the public feed had it). |
| `badges` | once it has come overhead | What is notable about the flyover: "NEW TYPE", "NEW AIRLINE", "RARE TYPE", "HEAVY", "HELICOPTER", "MILITARY", "MEDICAL", "3rd VISIT", an emergency. |
| `emergency_code` | in `emergency` | "7500", "7600" or "7700". |
| `emergency_title` | in `emergency` | "Emergency", "Radio failure" or "Hijack code". |
| `emergency_meaning` | in `emergency` | A sentence on what the code means. |
| `emergency_since` | in `emergency` | When it was first seen showing the code. |
| `seq` | arriving at the place's airport | Its place in the landing order, from 1. |
| `rwy` | with `seq` | The runway it is lining up for: one in use when the flow is known, else the one whose approach suits it best. |
| `lands_s` | with `seq` | Seconds until it lands, about: along the final approach when it is on it, else by way of joining it 6 nm out. |
| `gap_s` | with `seq` | Seconds after the one ahead of it lands; null for the first. |
| `path` | on `hero` | Where it has been since it came in range: `[lat, lon, altitude in hundreds of feet]`, a point each time it moved 0.15 nm or 300 ft. |
| `trail` | on `hero` | Its last positions as reported, `[lat, lon, alt]` as in `tail`, `trail_s` apart. |

### A route

<!-- shape: route -->
| Key | Present | What it is |
|---|---|---|
| `flight` | always | The flight number ("AS512"). |
| `airline` | always | The airline's name, or null. |
| `origin` | always | Where it left: `iata`, `city`, `name`, `lat`, `lon` (any may be null). |
| `dest` | always | Where it is going, likewise. |
| `plausible` | always | False when the route doesn't fit where the aircraft is: the database is out of date for this flight number. Show such a route as doubtful, or not at all. |
| `flown_nm` | always | Distance from the origin. |
| `left_nm` | always | Distance to the destination. |
| `progress` | always | How far along it is, 0 to 1; null when an end's position isn't known. |
| `eta_est` | always | CloudWall's own estimate of when it lands, from distance and speed; null on the ground or too slow to say. |
| `airline_iata` | from the free database | The airline's code. |
| `source` | from a paid provider | "flightradar24" or "flightaware": the route is of the flight actually in the air. |
| `source_label` | from a paid provider | The provider's name for showing. |
| `departed` | from a paid provider | When it took off. |
| `eta` | from a paid provider | When the provider expects it in (FlightAware), else null. |
| `landed` | from Flightradar24 | When it landed, else null. |
| `arrival_delay_s` | from a paid provider | How late it is running (FlightAware), else null. |
| `status` | from a paid provider | The provider's words for its state (FlightAware), else null. |
| `progress_percent` | from a paid provider | The provider's own figure (FlightAware), else null. |
| `route_nm` | from a paid provider | The length of the route (FlightAware), else null. |
| `operating_as` | from Flightradar24 | The airline flying it, by ICAO code. |
| `painted_as` | from Flightradar24 | The airline it is flown for. |

### A flight restriction

<!-- shape: tfr -->
| Key | Present | What it is |
|---|---|---|
| `id` | always | Its NOTAM number ("6/7769"). |
| `name` | always | What it is called, or where it is. |
| `kind` | always | What kind, in words ("Security", "Space launch or recovery"). |
| `dist_nm` | always | How far its nearest edge is from home; 0 inside it. |
| `shapes` | always | Its outlines: each a list of `[lat, lon]`. |
| `active` | always | True if it is in force now, false if it starts later. |
| `title` | always | Its title in the FAA's list. |
| `modified` | always | When the FAA last changed it, as the FAA writes it. |
| `code` | once its notice is read | The regulation it is issued under ("99.7", "91.137(a)(1)", "44812"). |
| `drones_only` | once its notice is read | True when it restricts unmanned aircraft only. |
| `start` | once its notice is read | When it begins, or null. |
| `end` | once its notice is read | When it ends, or null. |
| `floor` | once its notice is read | Its lower limit: `ft` and `text` ("the surface"); or null. |
| `ceiling` | once its notice is read | Its upper limit, likewise. |
| `text` | once its notice is read | The notice in full. |

## `GET /api/weather`

The airport's weather in full, with which way it lands through the day, the contrail forecast level
by level and the restrictions again. Asking counts as a screen looking. Empty of weather until the
first report has arrived.

<!-- shape: weather -->
| Key | Present | What it is |
|---|---|---|
| `station` | once a report has arrived | The airport's ICAO code. |
| `name` | once a report has arrived | The station's name. |
| `elevation_ft` | once a report has arrived | Its elevation. |
| `fetched` | once a report has arrived | When this was fetched. |
| `now` | once a report has arrived | The latest [report](#a-weather-report). |
| `history` | once a report has arrived | The last 24 hours of reports, oldest first. |
| `taf` | once a report has arrived | The forecast, or null: `raw`, `issued` (when, in seconds), `from`, `to` and `periods` (each `from`, `to`, `change`, `becoming_by` (when a BECMG change is complete), `probability`, `wind`, `visibility`, `visibility_plus` (true when that is "more than"), `clouds`, `ceiling`, `category`, `weather`, `wind_shear`, `words`). |
| `stale` | always | True when the latest report is over 2.5 hours old; null before the first. |
| `headline` | once a report has arrived | Two to four sentences: the weather until the forecast changes it, what it changes to, whether the wind will turn the airport round to land the other way, gusts to come. |
| `notes` | once a report has arrived | What changed over the last day and what the forecast changes next, a few hours apart: each `time`, `text` ("LIFR, cloud at 400 ft", "Light rain begins"), `forecast` (true for one still to come). |
| `landing` | once a report has arrived | The way the airport is landing, as `flow` in the state, or null. |
| `flow` | once a report has arrived | Which way it landed and will probably land: `seen`, as CloudWall saw arrivals over the last day, and `ahead`, as the forecast wind would have it (the runways in use hold until a period gives them more than 4 kt of tailwind and another way a headwind); each a list of `from`, `to`, `dir` ("west"), `runways` ("28L / 28R"). Gaps where nothing was seen landing are left out. |
| `pressure` | once a report has arrived | The altimeter's change over about three hours, or null: `change` (inches; negative is falling), `hours`, `words` ("falling, 0.04 in 3 h", "steady"). |
| `runway_winds` | once a report has arrived | Each landing direction with the wind now, most headwind first: `runway` ("28L/R"), `names`, `heading` (true), `head` (knots; negative is a tailwind), `cross`, `side` ("left", "right" or null), `gust_head`, `gust_cross` (or null). |
| `contrails` | always | The forecast in full, or null: as `contrails` in the state, plus `levels` (each `hpa`, `ft`, `temp_c`, `rhi`, `threshold_c`, `state`). |
| `tfrs` | always | As `tfrs` in the state. |
| `airports` | always | The airports around, nearest first (the Reports view's list; `GET /api/airport` gives one's day in full), or null when off or not fetched yet: each `icao`, `name`, `lat`, `lon`, `nm`, `bearing`, `time`, `category`, `wind`, `visibility`, `visibility_plus`, `ceiling`, `weather`, `temp_c`, `dew_c`, `raw`, `summary` (in words), `forecast` (its periods' `from`, `to`, `category`, `change`, `probability`; null for an airport with no forecast). |
| `aloft` | always | As `aloft` in the state. |
| `temps` | always | The next day's temperatures at the house from the GFS model (the airport's forecast gives none), or null when off or not fetched yet: `at`, `temps` (each hour: `time`, `temp_c`), `source`. |

### A weather report

<!-- shape: metar -->
| Key | Present | What it is |
|---|---|---|
| `time` | always | When it was observed. |
| `raw` | always | The METAR as issued. |
| `special` | always | True for a special report (SPECI). |
| `category` | always | "VFR", "MVFR", "IFR" or "LIFR"; null when the report has no visibility and its cloud alone doesn't decide. |
| `wind` | always | `dir` (degrees, or null when variable or calm), `variable`, `speed` and `gust` in knots. |
| `visibility` | always | Statute miles. |
| `visibility_plus` | always | True when that is "more than". |
| `clouds` | always | Each layer: `cover` ("FEW", "SCT", "BKN", "OVC"), `base` in feet, `oktas`. |
| `ceiling` | always | The lowest broken or overcast layer's base, or null. |
| `cover` | always | The sky's overall cover. |
| `temp_c` | always | Temperature; null when the sensor is out. |
| `dew_c` | always | Dew point. |
| `humidity` | always | Relative humidity, per cent. |
| `altimeter_inhg` | always | Altimeter setting in inches of mercury. |
| `altimeter_hpa` | always | And in hectopascals. |
| `density_alt` | always | Density altitude at the field. |
| `weather` | always | The weather in words ("light rain, mist"); empty when there is none. |
| `weather_raw` | always | As coded ("-RA BR"), or null. |
| `words` | always | The report in words: `summary`, `wind`, `sky`, `visibility`. |

## `GET /api/logbook`

<!-- shape: logbook -->
| Key | Present | What it is |
|---|---|---|
| `today` | always | Flyovers logged today. |
| `total` | always | And in all. |
| `seats_today` | always | `seats` (the estimate's sum), `known` (flyovers it covers), `flights`. |
| `seats_total` | always | The same, for all time. |
| `types` | always | Each type ever logged, most seen first: `type`, `name`, `model`, `n`, `first`, and its `shape`, `length` and `known` as on an aircraft. |
| `types_today` | always | Today's, likewise (without `first`). |
| `airlines` | always | Each airline logged: `icao`, `name`, `n`. |
| `hours` | always | Today's flyovers by hour of the day: `hour`, `n`. |
| `records_today` | always | Today's `highest`, `lowest`, `fastest`, `closest` and `furthest_origin`: each `value`, `callsign`, `flight`, `type`, `origin`, `dest`, `ts`; or null. |
| `records_all` | always | The same, for all time. |
| `recent` | always | The last 40 flyovers, newest first: [a flyover](#a-flyover). |

## `GET /api/logbook/flyovers`

The logbook's flyovers a page at a time, newest first, for going further back than `recent`:
`before` (a time in seconds: only flyovers older than it; leave it out for the newest) and
`limit` (1 to 200, 50 if not given).

<!-- shape: flyovers -->
| Key | Present | What it is |
|---|---|---|
| `flyovers` | always | Up to `limit` of them, newest first: [a flyover](#a-flyover). |
| `more` | always | Whether there are older ones (ask again with `before` set to the last one's `ts`). |

### A flyover

One for each pass overhead, however long it took.

<!-- shape: flyover -->
| Key | Present | What it is |
|---|---|---|
| `id` | always | Its number in the logbook. |
| `ts` | always | When it came overhead. |
| `day` | always | That day, local time ("2026-11-19"). |
| `hex` | always | The aircraft. |
| `callsign` | always | What it was transmitting. |
| `reg` | always | Its registration. |
| `type` | always | Its type designator. |
| `type_name` | always | The type in words. |
| `model` | always | The registry's name for the model. |
| `airline_icao` | always | Its airline's ICAO code, for an airline's flight. |
| `airline` | always | The airline's name. |
| `flight` | always | Its flight number. |
| `origin` | always | Where it came from, by code: filled in once a believable route is known. |
| `dest` | always | Where it was going. |
| `origin_nm` | always | How far away the origin is. |
| `min_dist_nm` | always | How close it came. |
| `alt_ft` | always | Its altitude at that closest point. |
| `gs` | always | Its ground speed there. |
| `lat` | always | Where that point was; null in entries from before this was kept. |
| `lon` | always | Likewise. |
| `track` | always | Which way it was flying there. |
| `vrate` | always | Its rate of climb there. |
| `seats` | always | Seats on board, estimated. |
| `badges` | always | What was notable about it, as on an aircraft. |
| `photo` | always | A photo of the airframe, if one was found. |
| `photo_by` | always | Its photographer. |
| `photo_link` | always | Its page. |
| `shape` | always | Its type's shape, as on an aircraft. |
| `length` | always | Its type's length. |
| `known` | always | Whether those are from the table of types. |

## `GET /api/type`

About one aircraft type, for the panel a tap on its drawing opens: its write-up and the facts chosen
for it (from `cloudwall/data/types/`; empty for a type nobody has written about yet), what is needed
to draw it, and what this place's logbook knows of it.

| Parameter | Meaning |
|---|---|
| `type` | Its ICAO type designator ("B39M"). 400 with `error` if it isn't one. |
| `hex` | Optional: the airframe tapped, for `airframe`. |

<!-- shape: type -->
| Key | Present | What it is |
|---|---|---|
| `type` | always | The type designator, upper case. |
| `name` | always | Its name ("Boeing 737 MAX 9"): the write-up's, else the one it was last logged under; or null. |
| `family` | always | The family the write-up covers ("Boeing 737 MAX"), or null without one. |
| `text` | always | The write-up, as paragraphs of plain text; empty without one. |
| `facts` | always | The facts chosen for the type, in order: each `[label, value]`, both text ("Range", "6,570 km"). |
| `production` | always | The years it was delivered, `[first, last]`, last null while it is still built; or null. |
| `shape` | always | Its shape, as on an aircraft. |
| `length` | always | Its length. |
| `known` | always | Whether those are from the table of types. |
| `icon` | always | The kind of traffic the radar draws it as, as on an aircraft, or null. |
| `cwt` | always | Its wake category, as on an aircraft, or null. |
| `seats` | always | Its usual seats in North America, as `seats` on an aircraft (with `basis` "type"), or null. |
| `seen` | always | The type in this place's logbook: [its sightings](#a-types-sightings). |
| `airframe` | always | With `hex`: that airframe in the logbook, `n` (times it has come over) and `first` (when first, or null), and `flights`, its flights of the last two days as the OpenSky Network has them, newest first (each `callsign`, `from` and `to` (each `icao`, `iata`, `name`, `city`, or null where OpenSky couldn't tell), `left`, `arrived`; OpenSky works flights out overnight, so today's appear tomorrow), or null without `[opensky]` set up or until they have been fetched (ask again in a few seconds). Without `hex`, null. |
| `now` | always | With `hex`, while that aircraft is in the air here: [what it is doing in the air traffic system](#what-a-flight-is-doing-in-the-air-traffic-system). Otherwise null. |

### What a flight is doing in the air traffic system

Worked out from where it is, how high, and its squawk code, by US rules, not heard on the radio;
and from what its transponder says of itself. Each is a plain sentence, or null where it can't be said.

<!-- shape: type.now -->
| Key | Present | What it is |
|---|---|---|
| `doing` | always | The procedure, as a controller would see it ("On final approach to 28R, 4.0 nm out, on the 3° glide path"). |
| `talking` | always | Who it is probably talking to, said as a guess ("Probably Portland Tower"). |
| `airspace` | always | The class of airspace it is in, and what that means for it. |
| `squawk` | always | Its squawk code and what the code means, or null without one. |
| `flying` | always | Its airspeeds and Mach, where its nose points (and how far that is off its track, into the wind) and its bank, from its own `air`; or null when it sent none. |
| `outside` | always | The temperature outside it against the standard atmosphere's, and the wind it is flying in, with the headwind or tailwind it makes; or null. |
| `altimeter` | always | The altimeter setting its crew dialled in, and whether that is standard pressure or the same as the airport's report; or null. |
| `position` | always | How its position is found and how good it is (GPS and to within how far, multilateration, relayed from radar), whether it has lost its GPS accuracy, and whether its pilot is pressing IDENT; or null when the feed doesn't say. |
| `heard` | always | How your own receiver hears it: how strongly, how far away and which way, and how many messages; or null when your receiver doesn't. |
| `circling` | always | How many full circles it has flown in the last ten minutes, and which way; or null when none. |
| `took_off` | always | Where it took off and how long ago, as the OpenSky Network tracked it; or null when that isn't known. |

### A type's sightings

<!-- shape: type.seen -->
| Key | Present | What it is |
|---|---|---|
| `n` | always | Flyovers of the type logged. |
| `of` | always | Flyovers of every type logged. |
| `first` | always | When it was first logged, or null. |
| `last` | always | And last. |
| `airframes` | always | How many different airframes. |
| `rank` | always | Its place among the types logged by flyovers, 1 the most often (equal counts share a place); null if never logged. |
| `types` | always | How many types have been logged. |
| `airlines` | always | The airlines that have flown it over most, at most three: `icao`, `name`, `n`. |

## `GET /api/radio`

The VHF radio's scanner, for the Scanner tab and the scanner button: on or off, the group of
channels it listens to, its channels with the last hour's calls, and the latest calls heard.
`POST /api/radio` changes it, with a JSON body of any of `on` (true or false), `group` (a group's
name, or "" for every channel; it clears `picked`), `picked` (channels chosen by hand, by frequency:
one to stay on it, several to scan them; it clears `group`) and `groups` (all of them, each
`{"name", "channels": ["118.700", ...]}`); it answers as GET does. Refused (403) from another site's page, and, once the control
board has an owner, unless the owner is signed in. `GET /api/radio/calls/<id>` is a call's audio
(a WAV, or an MP3 from the scan).

| Parameter | Meaning |
|---|---|
| `after` | Only calls newer than this id: a screen listening asks every few seconds for what is new. |
| `before` | Only calls older than this id: the next page back. |
| `freq` | Only one channel's calls ("118.700"). |
| `since` | Only calls that began after this time (seconds since the epoch): the last hour's, for its lanes. |
| `limit` | At most this many calls (40 if not given; 200 at most, 500 with `since`). |

<!-- shape: radio -->
| Key | Present | What it is |
|---|---|---|
| `set_up` | always | Whether the radio has any channels (on the control board's Radio page). |
| `on` | always | Whether the stations are set to listen. |
| `mode` | always | "parked" (each stick hears a slice of the band at once) or "scan". |
| `group` | always | The group listened to, or "" for none. |
| `picked` | always | With no group, the channels chosen by hand by frequency ("118.700"): one is stayed on, several are scanned. Empty with a group, and for every channel. |
| `groups` | always | Each group: `name`, and `channels`, their frequencies ("118.700"). |
| `channels` | always | Every channel: [a channel](#a-channel). |
| `stations` | always | Each station with a stick given to the radio: `station` (its name), `state` (its words for its radio), `running`. |
| `calls` | always | The latest calls, newest first, at most 40 (or as asked): [a call](#a-call). |
| `today` | always | Calls heard since midnight. |
| `aircraft` | always | The aircraft in range with a callsign and the channels they are probably on, of those listened to, most likely first (radio/predict.py: from where each is and what it is doing): `hex`, `callsign`, `mhz` (a list). A guess, not a fact: nothing says what frequency an aircraft is tuned to. |
| `now` | always | The server's time, for "last heard" on a screen whose clock is off. |
| `slices` | always | The part of the band each stick given to the radio hears at once (parked): `lo`, `hi` (Hz) and `station`. Empty with no stick. |
| `map` | always | Where the channels are, for drawing them as places: `home` (`lat`, `lon`), `main` (the place's airport's code), `airports` (by code: `name`, `lat`, `lon`, `runways`, each its two ends `[lat, lon]`) and `of` (each channel's airport code by frequency, or null). A channel belongs to the airport its name begins with ("PDX Tower"); one naming none ("Portland Approach") to the place's own. |
| `may_change` | always | Whether this screen may change the scanner. |

### A channel

<!-- shape: radio.channel -->
| Key | Present | What it is |
|---|---|---|
| `mhz` | always | Its frequency, as said ("118.700"). |
| `name` | always | Its name ("PDX Tower"). |
| `kind` | always | "tower", "ground", "approach", "departure", "center", "clearance", "atis", "ctaf", "unicom", "weather", "guard" or "other". |
| `listening` | always | Whether it is in the group listened to. |
| `calls` | always | Calls heard on it in the last hour. |
| `last` | always | When its last call ended (ever), or null. |
| `spark` | always | Its last hour in twelve five-minute spans, oldest first: the seconds of talk in each. |
| `likely` | always | The callsigns of the aircraft probably on it now (each counted on its most likely channel only). |

### A call

<!-- shape: radio.call -->
| Key | Present | What it is |
|---|---|---|
| `id` | always | Its number, for its audio. |
| `ts` | always | When it began. |
| `end` | always | When it ended. |
| `mhz` | always | Its channel's frequency. |
| `channel` | always | Its channel's name. |
| `station` | always | The station that heard it. |
| `kind` | always | Its channel's kind, as on a channel. |
| `level` | always | How loud it was, in dB below full scale; null for the scan's MP3s. |
| `peaks` | always | Its outline: its loudness in 48 steps along it, each 0 to 100; null for the scan's MP3s. |

## The rest

| Request | Answer |
|---|---|
| `GET /api/health` | CloudWall's check of itself in full, every 30 s (app/watch.py): what `health` in the state says, plus `open`, each problem now open as a finding with `since` and `seen` (how many checks running), and `findings`, everything the last check found. A finding: `part`, `state`, `summary`, `detail` (what it means), `fix`, `code` (the known problem, in core/troubles.py), `major`, `subtle` (looks right on the screens but isn't), `steps`, `causes`, `repair`, `auto`, `alert` (sent to the alert address though not major: a receiver or the radio stopped) and `where` (which one, such as a station's id, or null). |
| `GET /api/heat` | Today's traffic out to twice the tracking radius, as lines: `radius_nm` (how far out lines are kept), `aircraft` (how many flew within it today), `unit` (100: coordinates are in hundredths of a nm), and `paths`, each one flight's line as a flat list `[x0, y0, x1, y1, ...]`, east and north of home, and `alts` beside them, each line's height at each point in hundreds of feet (null where unknown; a whole line null when none is), simplified to the points it needs to stay within 0.02 nm of where it went. A gap in the feed of over 90 seconds or 3 nm ends one line and starts another. The page draws them at its screen's own resolution, each pixel coloured by how many flights crossed it. |
| `GET /api/decode?text=` | A METAR or TAF explained group by group: `kind` ("metar" or "taf"), `station`, `name`, and `groups`, each `text` as written ("30006KT"), `meaning` in words ("Wind from 300° (WNW) at 6 kt"; null for a group it doesn't know) and `part` ("body", "remarks", or "change" for a forecast's change, such as "FM300400": "From Sun 8 PM"). Times are in the station's own time zone. 400 with `error` when the text isn't a report. |
| `GET /api/airport?icao=` | One of the airports around (`airports` in the weather), or the place's own: its last day of reports and its forecast, as `station`, `name`, `elevation_ft`, `fetched`, `now`, `history` and `taf` in the weather. 404 with `error` for an airport that isn't one of them or has sent nothing in the last day; 502 when the weather service didn't answer. |
| `GET /api/locate?q=` | Where a US ZIP code ("98683") or coordinates ("45.63, -122.66") are: `lat`, `lon`, `zip`; `auto`, the airport CloudWall would choose; and `airports`, the airline airports nearest (`icao`, `iata`, `name`, `city`, `size`, `dist_nm`). 400 with `error` when it is neither. |
| `POST /api/places` | Set up a place: a JSON body with `q` (as for locate), and optionally `name` and `airport` (an ICAO code; "auto" when left out). Answers `place`, its summary as in `places`; 400 with `error` in words fit to show. Refused (403) from another site's page, and, once there is an owner, from anyone not signed in as the owner: then with `sign_in` true, and the page asks for the password (`POST /api/admin/signin`) and tries again. |
| `DELETE /api/places?id=` | Remove a place set up that way (not one from the config file). Answers `places`. |
| `GET /tiles/<layer>/<z>/<x>/<y>` | A map or chart tile around a watched place, cached; `/tiles/<z>/<x>/<y>` is the radar's own map. 404 outside the area or where the layer has none. |
| `GET /logos/<IATA>` | An airline's logo as a PNG, cached; 404 when there isn't one. |

## The control board's API

`/api/admin/...` is the control board's (`/admin`, app/admin.py). Everything but `whoami`, `signin`
and `signout` is the owner's alone: with an owner password set (`sudo cloudwall owner`), a session
from `signin`; without one, a request from the machine itself and not through a proxy. A request
naming a host CloudWall doesn't answer to is refused (403), and so is a change a browser says comes
from another site. It may change between versions without notice: the board and the server are one
release.

| Request | Answer |
|---|---|
| `GET whoami` | `role` ("owner" or "viewer"), `owner_set`, `local`, `version`, `demo`. |
| `POST signin` / `signout` | `{"password"}`: sets (or clears) the session cookie. A wrong password is 403; five wrong in five minutes from one address and it waits. A session ends when the password is changed. |
| `GET overview` | Everything at a glance: the health report, recent incidents, each place's status, feeds' vitals and what its aircraft say (`air`: `aloft`, `gps`, `hearing`), the paid provider, OpenSky (`opensky`: `enabled`, `used_today`, `daily_limit`, `remaining`, `problem`), storage, how CloudWall is installed here. |
| `GET settings`, `POST settings` | Every setting with its words, kind, allowed values, value (secrets as `{"set"}` only) and default, as in the file and as running; `{"section", "key", "value"}` saves one, checked as the file is (`"value": null` takes it out of the file). |
| `POST tidy` | `{"action": "move" / "remove", ...}`: puts a setting written under the wrong heading where it belongs, or takes out one CloudWall doesn't know. |
| `GET receiver`, `POST alert-test` | Your own receiver's health, read from its files; send a test message to `[health] notify_url`. |
| `GET health`, `incidents`, `doctor`, `catalogue`, `log` | CloudWall's check of itself; the incident log; doctor's checks of the whole machine (`?fresh=1` runs them again); every known problem; the last lines of the log (`?level=warning`). |
| `POST fix`, `POST repair` | `{"code", "name", "value"}` answers a problem's question (as `doctor --fix` asks it); `{"name"}` makes a repair. One that needs root is filed with the root helper and answers `request`, whose result is at `GET requests/<id>`. |
| `GET backups`, `POST backups`, `GET backups/<name>` | The backups kept; make one; download one. |
| `GET feeds`, `POST feeds/check`, `POST feeds/use` | The Feeds page (app/feedboard.py): every network a receiver can share with (`rows`: who may read it and how, its limits and terms in words, whether your receiver feeds it, its place in `[source] urls` and what it is doing now), your receiver's `station`, and the feed `check`; start the check (your station asks every network from your home address while this server asks from its own, about a minute); put its recommended order in `[source] urls`. |
| `POST private-link`, `POST password`, `POST restart` | `{"action": "new" / "off" / "show"}`; the owner's new password; restart (under systemd). |

An admin call without the owner's session answers 401, with `whoami`'s fields beside the `error`. The
owner alone also gets `GET /receiver/...` and `GET /coverage/...`: the receiver's live map and
Coverage3D, passed through from `[receiver] url` and `coverage_url`.

