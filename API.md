# CloudWall HTTP API

`tests/test_api.py` checks each `<!-- shape: -->` table against what the server sends, both ways
(Present = "always" means in every record). Removing a key or changing its meaning raises `API`
in `serve/server.py` (`api` in the state); adding one doesn't.

- Units: ft, kt, nm, ft/min, degrees true, °C; times unix seconds. `null` = unknown.
- `?place=<id>` on any `/api/...` (default the first place); `?kiosk=1` = the wall panel's place.
- With `[server] key`: everything under `/k/<key>/`, anything else 401. With `link_only = false`
  plain addresses answer too; only a wrong `/k/` key is 401.

## `GET /api/state`

One place's board. Asking marks the place as watched.

| Parameter | Meaning |
|---|---|
| `range` | Radar range, nm (one of `ranges`); the feed is asked that far. Default: tracking radius. |
| `square=1` | ATC square radar: corners reach 1.4×. |
| `reach=` | Multiple of `range` the view reaches (1–3): Map view / chart radar corners, device-centred view. Extra aircraft go in `beyond`. |
| `pin` | `hex` this screen follows: becomes `hero` for this request. |
| `at` | Where this screen is, "lat,lon" (kept to 3 decimals, never stored). Within the tracking radius, the aircraft keys from `dist` to `due`, `hero`, `overhead`, `next` and `emergency` are measured from it, its ground taken to be as high as home's; past it, from home. See `observer`. |
| `was` | With `at`: the `overhead` this screen showed last, kept unless another is 12° higher. |
| `first` | The `hex` this screen shows first of `look`: kept first unless another scores half as high again. |
| `course` | With `at`, while measured from it: the way this screen is travelling (degrees true), sent while it moves, and by a car standing too; `look`'s `where` then says the side ("On your left, about 10° up"). |
| `follow` | With `at`: a car's screen's own token (8 to 20 of 0-9, a-z). It is answered from whichever place watches where it is; outside them all, from a temporary place around it (see `following`), kept in memory until 5 min unasked. Up to 4 cars at once; past that, or with no public feed set, as without it. |
| `show` | The `hex` this screen's Look up shows: sent back whole as `shown`. It and the rest of `look` are looked up (free sources only) while asked. |

<!-- shape: state -->
| Key | Present | What it is |
|---|---|---|
| `api` | always | Shape version. |
| `now` | always | Server clock. |
| `status` | always | Position feed: `source` (host), `ok` (false too once the last positions are over 60 s old: the board is cleared then), `updated` (last positions), `error` (last failure, "no positions for N s" for a feed gone quiet without one, or null), `storage` (why the logbook/heatmap save failed last update, or null), `every` (s between updates). |
| `place` | always | This answer's place id. |
| `following` | always | True from a temporary place around a car: its `place` starts with "~" and isn't in `places`, but the other routes take it (the logbook they give is the first place's); `home` is only its middle, `tfrs`' distances are from the car, and nothing is logged. |
| `observer` | always | With `at`, else null: `lat`, `lon` (as used), `from_home_nm`, `from` ("you" within the tracking radius, else "home": what this answer is measured from), `words` (a sentence when near the radius's edge or past it, else null), `place` (the id of the place that watches there best: inside before edge, then the nearest home, this one staying unless another's is 1 nm nearer; null when none does). |
| `places` | always | Every place: `id`, `name`, `icao`, `iata`, `city`, `zip`, `lat` and `lon` (3 decimals), `added` (set up from a screen; removable). |
| `home` | always | `name`, `lat`, `lon`, `elevation_ft`, `zip` (if set by one). |
| `airport` | always | `icao`, `iata`, `name`, `city`, `lat`, `lon`, `elevation_ft`, `tz` (IANA; the screens' clock zone; or null); `runways` (`name`, `ends` as two `[lat, lon]`, `length_ft`); `others`, small fields (`code`, `icao`, `name`, `city`, `lat`, `lon`, `elevation_ft`, `runways`); `airspace`, class B/C/own D (`id`, `class`, `floor`, `ceiling`, `label`, `rings`); `navaids` (`ident`, `name`, `type`, `lat`, `lon`); `helipads`, hospital helipads past the longest range, US only (`code`, `name`, `short`, `city`, `lat`, `lon`, `elevation_ft`). |
| `tracking` | always | `[tracking]` in force: `radius_nm`, `overhead_nm`, `max_overhead_alt_ft`, `poll_seconds`, `receiver_seconds`, `when_idle`, `idle_after_seconds`. |
| `ranges` | always | Radar ranges, nm: tracking radius, then longer. |
| `kiosk` | always | `[kiosk]` as saved (board changes arrive next poll): `place`, `view` (`card`, `radar`, `map`, `sky`), `radar`, `tracks`, `range_nm`, `density` (`simple`, `detailed`), `quiet` ("23:00-06:30" or ""). |
| `aircraft` | always | Within the tracking radius, nearest first: [aircraft](#an-aircraft). |
| `beyond` | always | Airborne past the tracking radius, as far as the feed is asked (twice the radius, farther while a longer `range`, `square` or `reach` asks). Looked up only while `show` asks. |
| `hero` | always | Card aircraft: the followed one, else overhead, else null; with its track. |
| `overhead` | always | `hex` overhead regardless of pin, or null. |
| `pinned` | always | The `pin` if within the tracking radius, else null (stop asking). |
| `shown` | always | With `show`: that one of `aircraft` or `beyond`, with its track as `hero` has; else, or once gone, null. |
| `headline` | always | The radar's summary line: "AS 512 is squawking 7700: emergency", else "No flight data" (the feed failing, nothing airborne in `aircraft`), "Nothing on the radar within 15 nm", "A quiet spell: three aircraft within 15 nm" (one to four in the air), or "12 aircraft within 15 nm". |
| `look` | always | What can be seen, from where distances are measured, of `aircraft` and `beyond`, likeliest to be the one they're looking at first, up to 5: in the air, 3° or more up, ranked by how big it looks (length, or span for gliders and the like, over slant range), less below 15° up. Each: `hex`, `where` ("Southwest, about 35° up", "Low in the east, about 5° up", "Nearly straight up"), `moving` ("moving left", "moving right", "moving away", "coming toward you", or "heading north" nearly straight up; null with no track), `sound` (where its sound seems to come from: `brg`, `elev`, `words`; null when it takes under 3 s to arrive or comes from within 10° of it). |
| `next` | always | With no `hero`: soonest due overhead within 10 min, judged at closest approach as a flyover is logged (within `overhead_nm`, at or below `max_overhead_alt_ft`, 2° up or more), or null. |
| `emergency` | always | Squawking 7500/7600/7700 in two reports running, each a new fix, nearest first. |
| `flow` | always | Landing direction from arrivals lined up on final (short of the threshold, within 1.5 nm of the centreline and 10 nm); a new one takes two sightings within 3 min, and more arrivals than any other way: `dir` ("west"), `label` ("West flow"), `runways` ("28L / 28R"). Null until seen, and after an hour without. |
| `trail_s` | always | s between `trail` points, as the feed answers. |
| `today` | always | Flyovers logged today. |
| `seats_today` | always | Estimated seats on them. |
| `weather` | always | Latest report in short, or null: `station`, `raw`, `time`, `stale` (over 2.5 h old), `category`, `temp_c`, `wind_dir`, `wind_kt`, `gust_kt`, `wind_words` ("wind 12G22 kt", "calm", "wind not reported"), `visibility`, `cover`, `clouds`. |
| `tfrs` | always | [Restrictions](#a-flight-restriction) nearby. |
| `heard` | always | Military heard with no position: [feed keys](#from-the-feed), `lat`/`lon` null, plus `rough_nm` (distance to the receiver that heard it). |
| `contrails` | always | Short forecast or null: `summary`, `persistent` and `short` (each `[from_ft, to_ft]` or null), `at`, `source`. |
| `live_routes` | always | Paid provider state, or null: `name`, `label`, `enabled`, `mode`, `unit`, `margin`, `used_today`, `daily_limit`, `period_used`, `period_budget`, `monthly_limit`, `resets`, `reported`, `problem`. |
| `basemap` | always | Radar map: `enabled`, `style`, `attribution`, `opacity`, `zooms`, `reach_nm` (tile radius from home). |
| `charts` | always | Tile layers: `map`, `atc` (or null), `layers` by name incl. `world` (route map, zooms 0–6 everywhere; absent when `[map] route` is off). |
| `logos` | always | Logos served at `/logos/<IATA>`. |
| `restart` | always | Code changed on disk since start. |
| `started` | always | Server start time; the page reloads when it changes. |
| `health` | always | Self-check summary (full: `/api/health`): `worst` ("ok"/"warn"/"fail"), `problems` (open count), `checked` (or null), `major` (summary of a job-stopping problem or null; every screen shows it), `major_title`, `subtle` (title of a looks-right-but-isn't problem, or null). |

### An aircraft

Every record has the first two groups.

#### From the feed

<!-- shape: aircraft.feed -->
| Key | Present | What it is |
|---|---|---|
| `hex` | always | ICAO 24-bit address, lower case; the id. `~` first: an address that isn't ICAO's (TIS-B, anonymous), not the aircraft with those digits alone; no registry or photo for it. |
| `callsign` | always | As transmitted, or null. |
| `reg` | always | Registration (from the airframe lookup if the feed lacks it), or null. |
| `type` | always | ICAO type designator, or null. |
| `desc` | always | Feed's type description, or null. |
| `category` | always | ADS-B emitter category ("A3"), or null. |
| `alt` | always | Barometric; 0 when on the ground. |
| `alt_gps` | always | Geometric. |
| `on_ground` | always | Says so, or slow at about field level. |
| `gs` | always | Ground speed. |
| `track` | always | Ground track (heading if that's all the feed has). |
| `vrate` | always | Negative descending. |
| `lat` | always | |
| `lon` | always | |
| `squawk` | always | Text ("1200"). |
| `emergency_status` | always | Transponder emergency status ("general", "nordo", "unlawful", ...), or null. |
| `military` | always | |
| `private_owner` | always | LADD/PIA, from any feed: `owner` and `owner_op` are then null. |
| `year` | always | Build year. |
| `owner_op` | always | Owner/operator per the feed; null for `private_owner`. |
| `target_alt` | always | Autopilot selected altitude. |
| `modes` | always | Autopilot modes: any of "autopilot", "approach", "lnav", "vnav", "althold", "tcas". |

#### Worked out for every aircraft

<!-- shape: aircraft.derived -->
| Key | Present | What it is |
|---|---|---|
| `dist` | always | From home, or from the screen's `at` (see `observer.from`). |
| `brg` | always | Bearing, from the same point as `dist`. |
| `compass` | always | 16-point ("NNW"). |
| `elev` | always | Elevation angle, degrees; null without altitude. |
| `cpa_s` | always | s to closest approach on current track/speed; 0 when receding. |
| `cpa_nm` | always | Closest approach distance. |
| `cpa_at` | always | When closest: the positions' time plus `cpa_s`. |
| `due` | always | Overhead within 10 min, judged as `next` is. |
| `phase` | always | "ground", "climbing", "descending", "level". |
| `cwt` | always | Wake category "A" (super) to "I" (small), or null. |
| `flight_no` | always | Board-style ("AS512"), from the route else the callsign; or null. |
| `ident` | always | Display name: `flight_no` spaced ("AS 512"), else callsign or reg as sent (a registration such as N7123 is never spaced), else hex in upper case. |
| `airline` | airline flight | Marketing airline's name (from the callsign until looked up). |
| `emergency` | always | Badge for a trouble code ("EMERGENCY 7700"), or null. |
| `spc` | with a trouble code | "7500", "7600" or "7700", by squawk or transponder status. |
| `icon` | kind known | Radar icon: "light", "twin", "turboprop", "bizjet", "regional", "airliner", "heavy", "quad", "fighter", "heli", "tandem", "tiltrotor", "gyro", "glider", "seaplane", "ultralight", "drone", "airship", "balloon". Unidentified aircraft become "fighter" once faster than 250 kt below 10,000 ft (allowing for wind/height), for 30 min. |
| `colors` | airline with known colours | `[main, accent]`, "#rrggbb". |
| `contrail` | airborne, within radius | "persistent", "short" or null. |
| `activity` | in the air | "arr", "dep" (the place's airport), "loc" (no flight plan, or a small field) or "pass". Screens colour by it. |
| `notable` | worth a look | "emergency", "medical", "military", "rare" or "unusual" (balloon, airship, glider, gyro, twin-rotor). |
| `medical` | medical flight | True: lifeguard status, air-ambulance operator/callsign, or a helicopter at a hospital helipad (a non-medical-named one needs two updates right at the pad). |
| `hospital` | helicopter's hospital clear | `code`, `name`, `short`, `city`, `lat`, `lon`, `state` ("landing", "left", "heading"), `dist_nm`, `eta_s` (from `now`; not when left). |
| `tail` | in the air | Last 4 min, `[lat, lon, alt]` oldest first (`alt` ft or null), ≤24 points evenly thinned; the radar draws the newest half. |
| `coasting` | feed lost it | Followed flight carried on its track up to 30 s: since when (position estimated). |

#### Looked up, for the aircraft that matter

Ten nearest, any due overhead within 10 min, any followed, any in emergency; others lack these
keys. Lookups never block, so results arrive a few updates later.

<!-- shape: aircraft.details -->
| Key | Present | What it is |
|---|---|---|
| `shape` | always | Drawing shape, for a stand-in where the type has no drawing; not propulsion ("piston" is a light single): "piston", "heli", "turboprop", "bizjet", "regional", "narrow", "wide", "quad", "fighter". |
| `length` | always | Type length, m. |
| `known` | always | True only when `shape` and `length` are both the type table's own; false when either is a stand-in or a guess (from the type's icon, emitter category, wake category or speed). |
| `airline_iata` | always | Logo code (`/logos/AS`), or null. |
| `sector` | always | "General aviation" when no airline or military and flying under its registration (or an N-number callsign), for a private owner, or light (emitter category A1, A7, B1, B2, B4) with no callsign; else null. |
| `seats` | always | Estimate `n`, `lo`, `hi`, `basis` ("airline", "type", "cargo"); or null. |
| `local` | always | "arriving"/"departing" the airport or a small field, "local" (low over a small field), or null. Also set without a lookup, from how it flies. |
| `local_inferred` | `local` not from route | True if inferred from flight; false if nothing to go on. |
| `local_field` | at a small field | `code`, `name`, `city`. |
| `landing_est` | arriving, no believable route | Expected landing time. |
| `type_name` | type named | "Boeing 737-990ER". |
| `model` | airframe found | Registry model name (tells variants apart). |
| `owner` | airframe found, or feed names one | Registered owner; null for `private_owner`. |
| `age` | year known | Years. |
| `operated_by` | operated by another | Operating airline for `airline`. |
| `photo` | credited photo found | Photo URL of this airframe. |
| `photo_link` | with `photo` | Its planespotters.net page. |
| `photo_by` | with `photo` | Photographer; must be shown with the link. |
| `route` | route found | [A route](#a-route). |
| `route_pending` | paid route pending | Free route held back meanwhile. |

#### Only sometimes

<!-- shape: aircraft.other -->
| Key | Present | What it is |
|---|---|---|
| `heard_by` | receiver merged in | "receiver" (heard in the last minute) or "public". |
| `badges` | has come overhead | "NEW TYPE", "NEW AIRLINE", "RARE TYPE", "HEAVY", "HELICOPTER", "MILITARY", "MEDICAL", "3rd VISIT", an emergency. |
| `emergency_code` | in `emergency` | "7500", "7600", "7700". |
| `emergency_title` | in `emergency` | "Emergency", "Radio failure", "Hijack code". |
| `emergency_meaning` | in `emergency` | A sentence. |
| `emergency_since` | in `emergency` | First seen with the code. |
| `seq` | arriving at the airport | Landing order from 1. |
| `rwy` | with `seq` | Runway: one in use if flow known, else the best-suited approach. |
| `lands_s` | with `seq` | s to landing, along final or via joining it 6 nm out. |
| `gap_s` | with `seq` | s after the one ahead lands; null for the first. |
| `path` | on `hero` | Since in range: `[lat, lon, altitude in hundreds of ft]`, a point per 0.15 nm or 300 ft moved. |
| `trail` | on `hero` | Last positions `[lat, lon, alt]` as `tail`, `trail_s` apart. |
| `passes` | on `hero` and `next` | Where it passes nearest, climbing or descending as now: "straight overhead, at 2,100 ft" (within 0.3 nm) or "3.3 nm to the north, about 12° up, at 4,500 ft"; null once past. |

### A route

<!-- shape: route -->
| Key | Present | What it is |
|---|---|---|
| `flight` | always | "AS512". |
| `airline` | always | Name, or null. |
| `origin` | always | `iata`, `city`, `name`, `lat`, `lon` (any may be null). |
| `dest` | always | Likewise. |
| `plausible` | always | False when it doesn't fit the aircraft's position (stale database): show as doubtful or not at all. |
| `flown_nm` | always | From origin. |
| `left_nm` | always | To destination. |
| `progress` | always | 0–1; null when an end's position is unknown. |
| `eta_est` | always | Own landing estimate from distance/speed; null on the ground or too slow. |
| `airline_iata` | free database | |
| `source` | paid provider | "flightradar24" or "flightaware": the flight actually airborne. |
| `source_label` | paid provider | Display name. |
| `departed` | paid provider | Takeoff time. |
| `eta` | paid provider | Provider ETA (FlightAware), else null. |
| `landed` | Flightradar24 | Landing time, else null. |
| `arrival_delay_s` | paid provider | FlightAware, else null. |
| `status` | paid provider | Provider's words (FlightAware), else null. |
| `progress_percent` | paid provider | FlightAware, else null. |
| `route_nm` | paid provider | FlightAware, else null. |
| `operating_as` | Flightradar24 | Operating airline, ICAO. |
| `painted_as` | Flightradar24 | Brand airline. |

### A flight restriction

<!-- shape: tfr -->
| Key | Present | What it is |
|---|---|---|
| `id` | always | NOTAM number ("6/7769"). |
| `name` | always | Name or place. |
| `kind` | always | In words ("Security"). |
| `dist_nm` | always | From home to the edge of the area shown (the nearest in force, else the nearest); 0 inside. |
| `shapes` | always | Outlines, each a list of `[lat, lon]`: of every area in the same state as that one. |
| `active` | always | In force now, as of the answer: true, false (later) or null (times not known, or only at set hours). Ended ones are left out. |
| `when` | always | In words: "Active until 5 PM", "Sat 9 PM to Sun 4:59 AM", "At set hours until Thu 12:45 AM", "Times not known". |
| `title` | always | FAA list title. |
| `modified` | always | FAA's last change, as the FAA writes it. |
| `code` | notice read | Regulation ("99.7", "91.137(a)(1)", "44812"). |
| `drones_only` | notice read | Unmanned aircraft only. |
| `start` | notice read | Of the nearest active area, otherwise the nearest unexpired area (the notice's fields, else its text); or null. |
| `end` | notice read | Likewise; null until further notice. |
| `set_hours` | notice read | That area is in force only at hours of the day its text gives. |
| `floor` | notice read | That area's: `ft` and `text` ("the surface"); or null. |
| `ceiling` | notice read | Likewise. |
| `text` | notice read | Full notice. |

## `GET /api/weather`

Full airport weather. Marks the place as watched. Only the "always" keys before the first report.

<!-- shape: weather -->
| Key | Present | What it is |
|---|---|---|
| `station` | after first report | ICAO. |
| `name` | after first report | Station name. |
| `elevation_ft` | after first report | |
| `fetched` | after first report | |
| `now` | after first report | Latest [report](#a-weather-report). |
| `history` | after first report | Last 24 h of reports, oldest first. |
| `taf` | after first report | Or null: `raw`, `issued` (s), `from`, `to`, `periods` (each `from`, `to`, `change`, `becoming_by` (BECMG complete), `probability`, `wind`, `visibility`, `visibility_plus` ("more than"), `clouds`, `ceiling`, `category`, `weather`, `wind_shear`, `words`). |
| `stale` | always | Latest report over 2.5 h old; null before the first. |
| `headline` | after first report | 2–4 sentences: weather until the forecast changes it, the change, a runway turn-round, gusts. |
| `notes` | after first report | Changes over the last day and next in the forecast: `time`, `text`, `forecast` (true if still to come). |
| `landing` | after first report | As `flow` in the state, or null. |
| `flow` | after first report | `seen` (arrivals over the last day) and `ahead` (forecast wind: runways hold until a period gives >4 kt tailwind and another way a headwind); each a list of `from`, `to`, `dir`, `runways`. Unseen gaps omitted. |
| `pressure` | after first report | Altimeter change over ~3 h, or null: `change` (inHg, negative falling), `hours`, `words`. |
| `runway_winds` | after first report | Per landing direction, most headwind first: `runway` ("28L/R"), `names`, `heading` (true), `head` (kt, negative tailwind; 0 calm, null with no steady wind or none reported), `cross` (likewise), `side` ("left"/"right"/null), `gust_head`, `gust_cross` (or null). |
| `runway_words` | after first report | Caption for them: "Straight down 28L/R.", "Variable at 9 kt: no steady crosswind to give.", "Wind not reported." |
| `contrails` | always | Full forecast or null: as in the state plus `levels` (`hpa`, `ft`, `temp_c`, `rhi`, `threshold_c`, `state`). |
| `tfrs` | always | As in the state. |
| `airports` | always | Airports around, nearest first, or null (off / not fetched): `icao`, `name`, `lat`, `lon`, `nm`, `bearing`, `time`, `category`, `wind`, `visibility`, `visibility_plus`, `ceiling`, `weather`, `temp_c`, `dew_c`, `raw`, `summary`, `forecast` (periods' `from`, `to`, `category`, `change`, `probability`; null without a TAF). |
| `temps` | always | Next day's GFS temperatures at home, or null: `at`, `temps` (`time`, `temp_c` hourly), `source`. |

### A weather report

<!-- shape: metar -->
| Key | Present | What it is |
|---|---|---|
| `time` | always | Observed. |
| `raw` | always | METAR as issued. |
| `special` | always | SPECI. |
| `category` | always | "VFR", "MVFR", "IFR", "LIFR"; null when undecidable. |
| `wind` | always | `dir` (null variable/calm), `variable`, `speed`, `gust` (kt). |
| `visibility` | always | Statute miles. |
| `visibility_plus` | always | "More than". |
| `clouds` | always | Layers: `cover` ("FEW".."OVC"), `base` ft, `oktas`. |
| `ceiling` | always | Lowest BKN/OVC base, or vertical visibility; or null. |
| `cover` | always | Overall sky cover. |
| `temp_c` | always | Null when the sensor is out. |
| `dew_c` | always | |
| `humidity` | always | %. |
| `altimeter_inhg` | always | |
| `altimeter_hpa` | always | |
| `density_alt` | always | At the field. |
| `weather` | always | In words ("light rain, mist"); empty if none. |
| `weather_raw` | always | Coded ("-RA BR"), or null. |
| `words` | always | `summary`, `wind`, `sky` ("Sky not reported" with no layers and no clear-sky code), `visibility`, `ceiling` ("2,500 ft"; "None" when the sky was reported without one; else null). |

## `GET /api/logbook`

<!-- shape: logbook -->
| Key | Present | What it is |
|---|---|---|
| `today` | always | Flyovers today (the place's day, in its airport's time zone). |
| `total` | always | Every flyover kept. |
| `kept_since` | always | When the oldest kept flyover was (s), or null if none. |
| `keep_days` | always | Days flyovers are kept (`[storage] keep_days`); 0: all of them. |
| `seats_today` | always | `seats` (sum), `known` (flyovers covered), `flights`. |
| `seats_total` | always | Same, every flyover kept. |
| `types` | always | Each type logged, most first: `type`, `name`, `model` (both from its newest flyover with either), `n`, `first`, `shape`, `length`, `known`. |
| `types_today` | always | Today's, without `first`. |
| `airlines` | always | `icao`, `name`, `n`. |
| `hours` | always | Today by the place's hour: `hour`, `n`. |
| `records_today` | always | `highest`, `lowest`, `fastest`, `closest`, `furthest_origin`: each `value`, `callsign`, `flight`, `ident` (as a flyover's), `type`, `origin`, `dest`, `ts`; or null. |
| `records_all` | always | Same, every flyover kept. |
| `recent` | always | Last 40, newest first (by `ts`, then `id`): [flyovers](#a-flyover). |

## `GET /api/logbook/flyovers`

Paged, newest first (by `ts`, then `id`): `before` (s) and `before_id` (only those that follow that
flyover; without it, only those older than `before`), and `limit` (1–200, default 50).

<!-- shape: flyovers -->
| Key | Present | What it is |
|---|---|---|
| `flyovers` | always | Up to `limit`: [flyovers](#a-flyover). |
| `more` | always | Older ones exist (next `before` = last `ts`, `before_id` = last `id`). |

### A flyover

One per pass overhead.

<!-- shape: flyover -->
| Key | Present | What it is |
|---|---|---|
| `id` | always | |
| `ts` | always | When overhead. |
| `last_ts` | always | When last seen, to the minute; null in old entries. |
| `day` | always | The place's date ("2026-11-19"), in its airport's time zone. |
| `hex` | always | |
| `callsign` | always | |
| `reg` | always | |
| `type` | always | |
| `type_name` | always | |
| `model` | always | |
| `airline_icao` | always | |
| `airline` | always | |
| `flight` | always | The flight number the card showed ("AS2162", though Horizon's own is QX2162); null when there was none, or in old entries without a route. |
| `ident` | always | Display name, as the board's: `flight` spaced ("AS 2162"), else callsign or reg, else hex in upper case. |
| `origin` | always | Code, once a believable route is known. |
| `dest` | always | |
| `origin_nm` | always | Distance to the origin. |
| `min_dist_nm` | always | Closest approach. |
| `alt_ft` | always | At closest approach. |
| `gs` | always | There. |
| `lat` | always | Closest point; null in old entries. |
| `lon` | always | |
| `track` | always | There. |
| `vrate` | always | There. |
| `seats` | always | Estimate. |
| `badges` | always | As on an aircraft. |
| `photo` | always | |
| `photo_by` | always | |
| `photo_link` | always | |
| `shape` | always | As on an aircraft. |
| `length` | always | |
| `known` | always | |

## `GET /api/type`

One type: write-up and facts (`cloudwall/data/types/`; empty if none), drawing data, and this
place's logbook. Params: `type` (ICAO designator; 400 with `error` if not one), optional `hex`
(the airframe, for `airframe` and `now`).

<!-- shape: type -->
| Key | Present | What it is |
|---|---|---|
| `type` | always | Upper case. |
| `name` | always | The write-up's, else last logged; or null. |
| `family` | always | Write-up family, or null. |
| `text` | always | Paragraphs; empty without a write-up. |
| `facts` | always | Ordered `[label, value]` text pairs. |
| `production` | always | `[first, last]` delivery years, last null while built; or null. |
| `shape` | always | As on an aircraft. |
| `length` | always | |
| `known` | always | |
| `icon` | always | As on an aircraft, or null. |
| `cwt` | always | Or null. |
| `seats` | always | Usual North American seats (`basis` "type"), or null. |
| `seen` | always | [Logbook sightings](#a-types-sightings). |
| `airframe` | always | With `hex`: `n` (times over), `first` (or null). Else null. |
| `now` | always | With `hex`, while airborne here: [ATC situation](#what-a-flight-is-doing-in-the-air-traffic-system). Else null. |

### What a flight is doing in the air traffic system

Inferred from position, height and squawk by US rules. Each a sentence, or null.

<!-- shape: type.now -->
| Key | Present | What it is |
|---|---|---|
| `doing` | always | Procedure ("On final approach to 28R, 4.0 nm out, on the 3° glide path"). |
| `talking` | always | Guessed controller ("Probably Portland Tower"). |
| `airspace` | always | Airspace class and its meaning. |
| `squawk` | always | Code and meaning, or null. |

### A type's sightings

<!-- shape: type.seen -->
| Key | Present | What it is |
|---|---|---|
| `n` | always | Flyovers of the type. |
| `of` | always | Flyovers of all types. |
| `first` | always | Or null. |
| `last` | always | |
| `airframes` | always | Distinct airframes. |
| `rank` | always | By flyovers, 1 = most (ties share); null if never. |
| `types` | always | Types logged. |
| `airlines` | always | Top 3 airlines flying it: `icao`, `name`, `n`. |

## `GET /api/radio`

The scanner (Scanner tab and button). `POST /api/radio` with JSON of any of `on`, `group` (name,
or "" for all; clears `picked`), `picked` (frequencies: one to stay on, several to scan; clears
`group`), `groups` (all, each `{"name", "channels": ["118.700", ...]}`); answers as GET. POST is
403 from another site's page, and, once an owner exists, unless signed in.
`GET /api/radio/calls/<id>`: the audio (WAV, or MP3 from scan).

| Parameter | Meaning |
|---|---|
| `after` | Calls with a newer id. |
| `before` | Calls with an older id (paging). |
| `freq` | One channel ("118.700"). |
| `since` | Calls begun after this time (s). |
| `limit` | Default 40; max 200, 500 with `since`. |

<!-- shape: radio -->
| Key | Present | What it is |
|---|---|---|
| `set_up` | always | Any channels configured. |
| `on` | always | Stations set to listen. |
| `mode` | always | "parked" (each stick hears a slice) or "scan". |
| `group` | always | Group listened to, or "". |
| `picked` | always | With no group, hand-picked frequencies (one = stay, several = scan). Empty otherwise. |
| `groups` | always | `name`, `channels` (frequencies). |
| `channels` | always | [Channels](#a-channel). |
| `stations` | always | Stations with a radio stick: `station` (name), `state` (words), `running`. |
| `calls` | always | Latest, newest first, ≤40 or as asked: [calls](#a-call). |
| `today` | always | Calls since midnight. |
| `aircraft` | always | In-range aircraft with a callsign and their probable channels among those listened to, likeliest first (radio/predict.py): `hex`, `callsign`, `mhz` (list). A guess. |
| `now` | always | Server time. |
| `slices` | always | Each radio stick's parked slice: `lo`, `hi` (Hz), `station`. Empty with no stick. |
| `map` | always | `home` (`lat`, `lon`), `main` (place's airport code), `airports` (by code: `name`, `lat`, `lon`, `runways` as two `[lat, lon]` ends), `of` (channel's airport code by frequency, or null). A channel belongs to the airport its name begins with ("PDX Tower"), else the place's own. |
| `may_change` | always | This screen may change the scanner. |

### A channel

<!-- shape: radio.channel -->
| Key | Present | What it is |
|---|---|---|
| `mhz` | always | "118.700". |
| `name` | always | "PDX Tower". |
| `kind` | always | "tower", "ground", "approach", "departure", "center", "clearance", "atis", "ctaf", "unicom", "weather", "guard", "other". |
| `listening` | always | In the group listened to. |
| `calls` | always | Calls in the last hour. |
| `last` | always | Last call's end (ever), or null. |
| `spark` | always | Last hour as 12 five-minute spans, oldest first: seconds of talk each. |
| `likely` | always | Callsigns probably on it now (each on its likeliest channel only). |

### A call

<!-- shape: radio.call -->
| Key | Present | What it is |
|---|---|---|
| `id` | always | For its audio. |
| `ts` | always | Start. |
| `end` | always | End. |
| `mhz` | always | |
| `channel` | always | Channel name. |
| `station` | always | Station that heard it. |
| `kind` | always | Channel kind. |
| `level` | always | dBFS; null for scan MP3s. |
| `peaks` | always | Loudness in 48 steps, 0–100; null for scan MP3s. |

## The rest

| Request | Answer |
|---|---|
| `GET /api/health` | Full self-check (app/watch.py, every 30 s): the state's `health` plus `open` (open findings with `since`, `seen` = checks running) and `findings` (last check). A finding: `part`, `state`, `summary`, `detail`, `fix`, `code` (core/troubles.py), `major`, `subtle`, `steps`, `causes`, `repair`, `auto`, `alert` (sent though not major), `where` (e.g. a station id, or null). |
| `GET /api/heat` | Today's tracks to twice the tracking radius: `radius_nm`, `aircraft` (count), `unit` (100: coords in 1/100 nm), `paths` (flat `[x0, y0, x1, y1, ...]` east/north of home, simplified to 0.02 nm), `alts` (per point, hundreds of ft or null; a whole line null if none). A gap over 90 s or 3 nm starts a new line. |
| `GET /api/decode?text=` | METAR/TAF by group: `kind` ("metar"/"taf"), `station`, `name`, `groups` (`text`, `meaning` or null, `part`: "body", "remarks", "change"). Station-local times. 400 with `error` if not a report. |
| `GET /api/airport?icao=` | One of `airports` (or the place's own): `station`, `name`, `elevation_ft`, `fetched`, `now`, `history`, `taf` as in the weather. 404 with `error` if not one or silent for a day; 502 if the service didn't answer. |
| `GET /api/locate?q=` | ZIP or "lat, lon": `lat`, `lon`, `zip`, `auto` (the airport it would choose), `airports` (nearest airline airports: `icao`, `iata`, `name`, `city`, `size`, `dist_nm`). 400 with `error` otherwise. |
| `POST /api/places` | JSON `q` (as locate), optional `name`, `airport` (ICAO; default "auto"). Answers `place` (as in `places`); 400 with `error` fit to show. 403 from another site's page; once there is an owner, 403 with `sign_in` true unless signed in (`POST /api/admin/signin`). |
| `DELETE /api/places?id=` | Removes a screen-added place. Answers `places`. |
| `GET /tiles/<layer>/<z>/<x>/<y>` | Cached tile near a watched place; `/tiles/<z>/<x>/<y>` is the radar's map. 404 outside the area. |
| `GET /logos/<IATA>` | Cached PNG; 404 if none. |

## Control board API (`/api/admin/...`, app/admin.py)

Owner only except `whoami`, `signin`, `signout`: a `signin` session once a password is set
(`sudo cloudwall owner`), else a request from the machine itself, not via a proxy. 403 for an
unknown Host or a cross-site change; 401 without the session (with `whoami`'s fields beside
`error`). Unversioned: board and server ship together. The owner also gets `GET /receiver/...`
and `/coverage/...`, proxied from `[receiver] url` and `coverage_url`.

| Request | Answer |
|---|---|
| `GET whoami` | `role` ("owner"/"viewer"), `owner_set`, `local`, `version`, `demo`. |
| `POST signin` / `signout` | `{"password"}`: sets/clears the session cookie. Wrong: 403; 5 wrong in 5 min from one address and it waits. Password change ends sessions. |
| `GET overview` | Health, recent incidents, each place's status and feeds, paid provider, storage, install. |
| `GET settings`, `POST settings` | Every setting with words, kind, allowed values, value (secrets `{"set"}` only), default, file vs running; `{"section", "key", "value"}` saves one (`null` removes it from the file). `[home]` lat and lon go together: a change leaving only one in the file is refused; `"lon"` (or `"lat"`) beside the value saves both. |
| `POST tidy` | `{"action": "move" / "remove", ...}`: moves a misplaced setting or removes an unknown one. |
| `GET receiver`, `POST alert-test` | Receiver health from its files; test message to `[health] notify_url`. |
| `GET health`, `incidents`, `doctor`, `catalogue`, `log` | Self-check; incident log; doctor (`?fresh=1` reruns); known problems; log tail (`?level=warning`). |
| `POST fix`, `POST repair` | `{"code", "name", "value"}` answers a problem's question; `{"name"}` runs a repair. Root-needing ones go to the root helper and answer `request` (result at `GET requests/<id>`). |
| `GET backups`, `POST backups`, `GET backups/<name>` | List; make; download. |
| `GET feeds`, `POST feeds/check`, `POST feeds/use` | Feeds page (app/feedboard.py): `rows` (each network: access, limits, terms, whether fed, place in `[source] urls`, current state), `station`, `check`; start the check (~1 min, from home and server); apply its order to `[source] urls`. |
| `POST private-link`, `POST password`, `POST restart` | `{"action": "new" / "off" / "show"}`; new owner password; restart (systemd). |
