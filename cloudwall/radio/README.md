# Airband radio

`[radio]` settings and the board's Radio page hold the channels and how sticks listen; the Stations
page gives sticks to the radio. Each such station writes RTLSDR-Airband's config (`airband.py`,
from `plan.py`) into `/var/lib/cloudwall/station/`, runs rtl_airband while `[radio] enabled`
(`receive.py`), cuts audio into calls (`listen.py`, `segment.py`) and POSTs each to the wall, which
keeps them (`memory/calls.py`) for the Radio page and the wall's Scanner tab (`/api/radio`,
`web/js/scanner.js`).

```
station: receiver ─▶ rtl_airband (config from airband.py/plan.py)
           multichannel: each channel's audio as UDP to 127.0.0.1:6001…; scan: an MP3 per call in the spool
         ─▶ listen.py ─▶ segment.py ─▶ call (WAV or MP3) ─▶ outbox ─HTTPS, station key─▶
wall:    POST /api/stations/<id>/calls ─▶ memory/calls.py (calls.db, calls/)
         ─▶ Radio page; /api/radio (Scanner tab, predict.py on the place's aircraft)
```

rtl_airband does the DSP in C (Python can't keep up with MS/s); CloudWall handles everything from
the audio on, stdlib only.

## Setting up a station

1. `sudo cloudwall install --role station` (or `sudo cloudwall upgrade` on an existing one, which
   gives its service the `plugdev` group); join it from the board's Stations page.
2. Build rtl_airband (no Raspberry Pi OS package):

   ```bash
   sudo apt install build-essential cmake pkg-config git librtlsdr-dev libmp3lame-dev libshout3-dev libconfig++-dev libfftw3-dev
   ```

   ```bash
   git clone https://github.com/rtl-airband/RTLSDR-Airband.git && cd RTLSDR-Airband && mkdir build && cd build && cmake -DPLATFORM=native -DSOAPYSDR=OFF -DPULSEAUDIO=OFF ../ && make -j4 && sudo make install
   ```

   Don't enable its own `rtl_airband.service`: the station runs it.
3. With an ADS-B stick on the same Pi, give the sticks different serials (most ship as 00000001):
   stop the decoder, unplug the ADS-B stick, `rtl_eeprom -s 00000118` on the radio's, replug both,
   start the decoder, and make sure the decoder is set to its own serial (adsb.im: Setup, SDR).
4. Board: Stations, give the stick the job VHF radio; Radio, **Find channels near home** (OurAirports
   frequencies within 15/30/60 nm, kept a month), tick or type channels; turn Listen on.
5. The wall's **Scanner** tab and scanner button turn it on/off and pick groups; once there is an
   owner, that screen must be signed in. Stations report every 20 s; rtl_airband starts within a
   minute; problems show on the Radio page.

## Hardware facts

AM voice, 118.000–136.975 MHz, 25 kHz channels (US). A receiver hears one slice at once:

| Receiver | Slice | Share of band | Notes |
|---|---|---|---|
| RTL-SDR | ~2.0 MHz (2.4 MS/s) | ~11% | 8-bit; overloads near strong FM/pager sites |
| Two RTL-SDRs | 2 × ~2.0 MHz | ~21% | splitter or two antennas |
| Airspy Mini | ~5 MHz (6 MS/s) | ~27% | 12-bit, better selectivity |
| Airspy R2 | ~8.5 MHz (10 MS/s) | ~45% | Pi 5 (Pi 4 at 6 MS/s); via SoapySDR (`--receiver airspy-r2`) |

- In a slice, every channel is heard at once (multichannel). Outside it, only scanned: hop, check
  carrier, move on; clips call starts and misses others. rtl_airband scans one channel per hop.
- One program holds a dongle: with one dongle, other uses (ACARS, NOAA) are modes taken in turn.
- Aircraft come in from far away; controllers (ground, clearance, ATIS) may be out of reach from a
  house. Find out on the roof.
- Same-make dongles share a serial: set each (`rtl_eeprom -d 1 -s 00000102`, one plugged in) and
  name them (`--receiver rtlsdr:00000101 --receiver rtlsdr:00000102`).
- Two dongles: `make_plan` gives the second the slice adding most; or one parked, one scanning
  (`--scan`); or the second on ACARS/VDL2 or ADS-B.

## The plan, in order

Built:

1. `plan.py` picks the 2 MHz slice holding the most worth of the home airport's channels (tower,
   approach, then centre, CTAF, ground, guard, clearance, ATIS), keeping the DC spike off every
   channel; `airband.py` writes the config; each channel's audio on its own UDP port while squelch is open.
2. `segment.py` cuts calls at gaps (start, end, level, WAV); `listen.py` runs it on the streams.
   The call log everything else builds on.
3. Scan mode (`[radio] mode = "scan"`): one dongle scanning the list, one file per call.
4. `predict.py`: from position and phase, the kind of channel an aircraft is probably on. Feeds
   `/api/radio`'s `aircraft` and each channel's `likely`.

Next:

5. **Live audio:** the station streams each call's audio while open (≈0.5 s pieces, on its existing
   connection to the wall); the wall passes them to listening screens (a long-held answer each).
   Kept calls unchanged.
6. **The flight card:** "probably on PDX Tower 118.700", tap to listen.
7. **Who's talking:** transcribe each call (Whisper; whisper.cpp small models on a Pi 5, or a
   bigger machine in the house), fuzzy-match the callsign against the dozen aircraft on the radar;
   ring the talker, show the transcript on its card and the wall panel.
8. **Learn the sectors:** matched calls (aircraft, position, height, channel) map which frequency
   covers which direction and height, replacing step 4's rules; heard handoffs ("contact Portland
   Tower one one eight point seven") name the next channel: true following.
9. **FAA NASR frequencies** for US airports in Find channels; OurAirports for the rest.
10. **Discovery:** sweep the band for a day, suggest the channels really heard here.
11. **Other modes** on the same antenna: ACARS/VDL2 (129–137 MHz; acarsdec, dumpvdl2: gate and
    takeoff times, tail-to-flight pairs to check routes), NOAA Weather Radio (162.400–162.550 MHz
    FM). Not this antenna: ADS-B 1090 MHz, military UHF (225–400 MHz).

## Trying it by hand

With rtl_airband installed and OurAirports'
[airport-frequencies.csv](https://davidmegginson.github.io/ourairports-data/airport-frequencies.csv):

```bash
python3 -m cloudwall.radio plan KPDX KVUO --frequencies airport-frequencies.csv --config rtl_airband.conf
```

```bash
rtl_airband -F -e -c rtl_airband.conf
```

```bash
python3 -m cloudwall.radio listen KPDX KVUO --frequencies airport-frequencies.csv --save calls/
```

`listen` makes the same plan as `plan`, so ports match; prints a line per call.

## Unverified on real hardware

- Config written from rtl_airband 5.0's wiki and config.cpp (RTL-SDR needs a gain; sample rate in
  MHz; UDP audio 8 kHz mono float32, 16 kHz if built with NFM; scan files
  `<template>_<UTC time>_<Hz>.mp3`). Unseen: that it starts from it, and its log words when another
  program holds the stick (`sense/station.py` `BUSY` looks for `usb_claim_interface` and similar).
- Clean share of each slice (taken as 85%), antenna gain, `--ppm`, squelch gap widths, which home
  channels are audible at all.
