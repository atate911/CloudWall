# Coverage3D

3D antenna-coverage map for a readsb / adsb.im receiver. Samples decoded aircraft into SQLite,
bins coverage by **bearing, distance and altitude**, and serves a rotatable map on port 8090.
Python standard library only (3.11+), one process (sampler thread + web server). Only *reads*
readsb's output; never touches the adsb.im containers.

## Try it (no receiver)

```bash
cd coverage3d
python3 -m coverage3d --demo --port 8090
```

Open <http://localhost:8090/>. `--demo` writes 7 days of synthetic traffic (a blocked sector, and
an antenna move three days ago for Compare) into `./coverage3d-demo.db`; the real database is untouched.

## Install on the Pi

```bash
git clone <this repo> && cd <repo>/coverage3d
ss -ltn | grep -w 8090 || echo "8090 is free"
sudo ./install.sh              # --airports also downloads the OurAirports list
```

Idempotent (rerun to update). Creates user `coverage3d`, `/opt/coverage3d` (code + venv),
`/var/lib/coverage3d` (database), `/etc/coverage3d/config.toml` (kept; new defaults go to
`config.toml.new`) and `coverage3d.service`, then starts it; refuses if the port is taken.

```bash
journalctl -u coverage3d -f
sudoedit /etc/coverage3d/config.toml
sudo systemctl restart coverage3d
```

Open `http://<the Pi>:8090/` on the LAN. Never forward port 8090 to the internet (no login).

- First start with an empty database imports tar1090's recent history (below).
- After moving the antenna: set `antenna_height_m` (and adsb.im's `FEEDER_ALT_M`), restart, then
  **Filters → Compare** the dates before and after.

## Configuration

`/etc/coverage3d/config.toml`; every setting is commented in
[`config.example.toml`](config.example.toml). A second receiver (e.g. 978 MHz) is another `[[source]]`.

## What is recorded

Every 2 s from `http://127.0.0.1:8080/data/aircraft.json`, else
`/run/adsb-feeder-ultrafeeder/readsb/aircraft.json`. A position is kept only if:

| Rule | Setting |
|---|---|
| `type` `adsb_icao`, `adsb_icao_nt`, `adsb_other` (source *ADS-B*); `mlat` its own source; `uat` as *978* | `record_mlat` |
| Rejected: `adsr_*`, `tisb_*`, `mode_s` (counted only), `unknown`, anything else | |
| lat/lon present, `seen_pos` < 2 s | `max_seen_pos_s` |
| `nac_p` ≥ 5 when present | `min_nac_p` |
| Not a repeat of the previous poll's point | |
| ≤ 400 nm; altitude −1,500 to 60,000 ft | `max_distance_nm`, `min_alt_ft`, `max_alt_ft` |
| No jump implying > 1,000 kt | `max_speed_kt` |

- Per point: time, hex, source, lat/lon (×1e5 ints), `alt_baro`, `alt_geom`, altitude used, ground
  flag, RSSI, distance, bearing, elevation (4/3-earth). Callsigns in a separate `aircraft` table.
  WAL mode. Raw points kept `retention_days` (30); per-day aggregates forever.
- Altitude: `alt_geom` when present, else `alt_baro` (baro differs by a few hundred ft); ground
  traffic is set to station elevation in a *ground* band.
- Bins: sector (5°) × band (2,500 ft to 45,000 ft, top open): count, max and p95 distance, median
  and weakest RSSI, first/last seen. Percentiles from 1 nm / 1 dB histograms (±0.5). Bins under
  `min_points_per_bin` (3) not drawn.
- Daily aggregates are stored at the resolution then in force (`sector_deg`/`band_ft`/`max_alt_ft`);
  after a change, days past the raw window aren't available at the new one.

## The page

Tiers per altitude band as wide as the p95 (or max) range by bearing; vertical exaggeration
(default 5×, terrain 1×); 2D/3D, orbit; 50 nm geodesic rings; hover for distance/bearing/nearest
place; ghost rings = radio horizon `1.23 × (√h_antenna_ft + √h_ft)` nm; Insights tab (vertical
coverage, polar plots, stats); Filters (time range, Compare A/B, source, p95/max, sector and band
size); readsb's `outline.json` overlay. Settings in localStorage.

Basemaps: OpenFreeMap (Liberty default, Bright, Positron), Esri Topographic/Street/Satellite +
labels/Dark + labels, *Offline* with `offline_tiles_dir`; terrain from AWS Terrarium. Coverage
draws beneath basemap labels (deck.gl interleaved with MapLibre). The *viewing browser* needs
internet (MapLibre 4.7.1, deck.gl 9.0.38 from CDNs, tiles, fonts); without the fonts, ring and
airport labels can't draw.

## API

All `GET` JSON. Times: unix seconds or `YYYY-MM-DD`; `last=<seconds>` means up to now.

| Endpoint | |
|---|---|
| `/api/station` | Position, ground elevation, antenna height and altitude |
| `/api/config` | Version, demo, station, coverage settings, web settings, offline tiles, time bounds, sources |
| `/api/coverage?from=&to=&last=&bands=2500&sector=5&stat=p95&source=adsb,mlat&min=3` | Bins per band and sector (cached 60 s) |
| `/api/compare?a_from=&a_to=&b_from=&b_to=` | Two coverage results |
| `/api/points?from=&to=&limit=100000&source=` | Down-sampled raw points as columns |
| `/api/vertical`, `/api/live`, `/api/stats`, `/api/outline`, `/api/reference`, `/api/aircraft?hex=` | Plots, live aircraft, stats, readsb outline, places, callsign lookup |

## Importing history

Automatic on first start (`backfill_on_start`); by hand:

```bash
sudo -u coverage3d /opt/coverage3d/venv/bin/python -m coverage3d --config /etc/coverage3d/config.toml \
    --import /run/adsb-feeder-ultrafeeder/tar1090/
```

Reads aircraft.json-layout files only (`history_*.json`, plain or gzipped; any gz/json with `now`
and a list of aircraft objects), de-duplicated, recomputed against the current station position.
Points on a day whose raw points have expired (kept only as daily totals) are left out and counted
(`on_archived_days`): that day can't be rebuilt with them.
tar1090's `chunk_*.gz` (positional arrays, column order unverified) are skipped with a warning:
inspect with `zcat chunk_*.gz | head -c 2000` and extend `importer._snapshots_from`.
`/opt/adsb/config/ultrafeeder/globe_history` has no importer yet.

## Offline basemap (unverified)

If adsb.im's `/usr/local/share/osm_tiles_offline` is a plain `{z}/{x}/{y}.png` tree, set
`offline_tiles_dir` to it (readable by `coverage3d`); served at `/tiles/{z}/{x}/{y}.png`. Vector,
mbtiles and pmtiles aren't supported.

## Viewing from outside

Through CloudWall's feed tunnel: `--coverage` on both scripts (`deploy/feed-tunnel/README.md`)
forwards the VPS's `127.0.0.1:18090` to the Pi's 8090; reach it with e.g.
`ssh -L 8090:127.0.0.1:18090 you@vps`, then `http://localhost:8090`. Keep the VPS side on
127.0.0.1 and put your own authentication in front of anything public. For tunnel-only access set
`bind = "127.0.0.1"`.

## Troubleshooting

| Symptom | Check |
|---|---|
| Page empty / "readsb feed unavailable" | `journalctl -u coverage3d`; `curl -s localhost:8080/data/aircraft.json \| head -c 200` |
| Warning "receiver.json position … from the configured true position" | The decoder's station position is wrong: fix it in adsb.im (distances use receiver.json unless `position_source = "config"`) |
| Warning about FEEDER_ALT_M | Set `antenna_height_m` so ground + antenna is the real height |
| Coverage too small at first | It fills as aircraft pass; wait a day or two, or widen the time range |
| Noisy bins | Raise `min_points_per_bin`, or 10° sectors / 5,000 ft bands in Filters |
| No ring/airport labels | Browser can't reach `tiles.openfreemap.org` (fonts) |
| Nothing under the layers | Browser can't reach the basemap; pick another |
| Port in use | `ss -ltn`; change `[server] port` |
| Slow on a phone | Untick *Point cloud* (the heavy work is in the browser) |

## Tests

```bash
cd coverage3d && python3 -m unittest discover -s tests
```

## Limits

- Install script, systemd unit, live readsb feed, OpenFreeMap styles/fonts and Esri tiles weren't
  exercised against the real services.
- Compare needs both ranges to overlap stored data.
- Layers sit at sea-level-referenced altitude while terrain is 1×, so at high exaggeration the
  stack floats above the mountains by design.
