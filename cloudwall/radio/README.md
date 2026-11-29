# The airband radio

Hearing aircraft and ATC through a software-defined radio. The control board's Radio page holds its
channels and how its sticks listen ([radio] in the settings) and shows the plan of what each stick
hears (plan.py); the Stations page gives sticks to it. Each station with a stick given to the radio
writes RTLSDR-Airband's config (airband.py) into /var/lib/cloudwall/station/ and, while the radio is
set to listen, runs rtl_airband from it (receive.py), cuts its audio into calls (listen.py,
segment.py) and sends each call to the wall, which keeps them (memory/calls.py) for the Radio page
to list and play. The wall's own Radio tab, live audio and who's talking come next.

## Setting it up on a station

1. The station's CloudWall: `sudo cloudwall install --role station` (or `sudo cloudwall upgrade` on
   one already set up, so its service gets the `plugdev` group it needs for the stick), then join
   it to the wall from the board's Stations page.
2. rtl_airband, built from source (it has no Raspberry Pi OS package):

   ```bash
   sudo apt install build-essential cmake pkg-config git librtlsdr-dev libmp3lame-dev libshout3-dev libconfig++-dev libfftw3-dev
   ```

   ```bash
   git clone https://github.com/rtl-airband/RTLSDR-Airband.git && cd RTLSDR-Airband && mkdir build && cd build && cmake -DPLATFORM=native -DSOAPYSDR=OFF -DPULSEAUDIO=OFF ../ && make -j4 && sudo make install
   ```

   SoapySDR (for an Airspy) and PulseAudio are left out: a dongle needs neither. Don't enable its
   own `rtl_airband.service`: the station runs it from the config the board makes.
3. On a Pi that also decodes ADS-B, the two sticks need different serial numbers (most leave the
   factory as 00000001), or either program may open the other's. Stop the decoder, unplug the
   ADS-B stick, run `rtl_eeprom -s 00000118` on the radio's, replug both and start the decoder
   again; make sure the decoder is set to its own stick's serial (on adsb.im: Setup, SDR).
4. On the board: Stations, give the radio's stick the job VHF radio; Radio, **Find channels near
   home** lists every airport within 15, 30 or 60 nm with its frequencies (OurAirports' tables,
   fetched by the server and kept a month): tick the ones to hear, or type others in. Then turn
   Listen on.
5. On the wall's own screen, the **Scanner** tab turns it on and off, chooses the group of channels
   it listens to (both towers, tower and ground, or all of them), makes and deletes groups by ticking
   channels, and plays the latest calls. The scanner button beside the settings turns it on or off
   in one tap. Once the board has an owner, these need the owner signed in on that screen. The
   stations report every 20 seconds, so a change is heard within about that. Within a minute the station starts rtl_airband, and calls appear on the Radio
   page a few seconds after each ends. Problems (not installed, the stick taken by another program,
   it keeps stopping) are said there with what to do.

## What the hardware does

Voice ATC is AM, 118.000–136.975 MHz: 19 MHz of band, channels 25 kHz apart in the US. A receiver
digitises one slice of it at a time, as wide as its sample rate less the edges where its filters
roll off:

| Receiver | Slice it hears | Share of the airband | Cost | Notes |
|---|---|---|---|---|
| RTL-SDR dongle | ~2.0 MHz (2.4 MS/s) | ~11% | ~$30 | 8-bit; overloads near strong FM/pager transmitters |
| Two RTL-SDR dongles | 2 × ~2.0 MHz, anywhere | ~21% | ~$60 | two antennas, or one through a splitter |
| Airspy Mini | ~5 MHz (6 MS/s) | ~27% | ~$130 | 12-bit, much better selectivity and dynamic range |
| Airspy R2 | ~8.5 MHz (10 MS/s) | ~45% | ~$200 | the most a Pi 4 can likely demodulate; a Pi 5 to be safe |

Every channel inside a slice can be heard at once: RTLSDR-Airband's *multichannel* mode, with
nothing missed. A channel outside the slice can only be *scanned*: hop to it, listen for a carrier,
move on. Scanning clips the start of each call and misses anything said elsewhere meanwhile.

Two things hold whatever the receiver:

- **One receiver, one program.** The dongle is held by whichever program opened it, so with one
  dongle every use below is a mode, taken in turn, never two at once.
- **Line of sight.** From a house, aircraft in the air come in clearly from far away; the
  controllers' side, transmitted from the airport or a hilltop, may not, and ground, clearance and
  ATIS are often out of reach. What can be heard has to be found out on the roof, not assumed.

## What to do with one antenna and one dongle, in order

1. **Hear one slice at once.** `plan.py` picks the 2 MHz slice holding the most worth of the home
   airport's channels (tower and approach first, then centre, CTAF, ground, guard, clearance, ATIS),
   keeping the dongle's DC spike off every channel. `airband.py` writes RTLSDR-Airband's config for
   it; each channel's audio arrives on a UDP port of its own, only while its squelch is open.
2. **A log of calls.** `segment.py` cuts each channel's audio into calls at the gaps (start, end,
   level, WAV); `listen.py` runs it on the UDP streams. This is the transmission log the Radio tab
   will show, and what a screen will play. Cheap on a Pi, useful at once, and everything after
   builds on it.
3. **Or scan instead.** For a home airport whose channels are spread over more than 2 MHz, the
   alternative mode: one dongle scanning the whole list, each call written to its own file named
   with its frequency. The choice (parked on the busiest slice, or scanning everything) is a
   setting, and can be switched at a whim.
4. **Guess the channel of an aircraft.** `predict.py`: from where it is and what it is doing, which
   kind of channel it is probably on (ground, tower, approach, departure, centre, CTAF). In parked
   mode it chooses what a screen plays when an aircraft is selected; in scan mode it gives that
   channel priority. This is the first, roughest form of *following* an aircraft.
5. **Who's talking.** Transcribe each call (Whisper; whisper.cpp's small models on a Pi 5, or sent
   to a bigger computer in the house) and match the callsign heard against the dozen aircraft on the
   radar. With so few to choose from, a fuzzy match is enough. Then the radar rings the aircraft
   talking, and the transcript appears on its card and the wall panel.
6. **Learn the sectors.** Each matched call is a fact: this aircraft, here, at this height, on this
   channel. A few days of them map which approach or departure frequency covers which direction and
   height, replacing step 4's rules with what is really so here. Handoffs heard ("contact Portland
   Tower one one eight point seven") name the next channel outright: true following.
7. **Other uses of the same dongle and antenna, as modes taken in turn:**
   - **ACARS / VDL2** (129–137 MHz, the same antenna): airliners' text messages, with gate and
     takeoff times and tail-to-flight pairings that could check or fill in the routes. Needs its
     own decoder (acarsdec, dumpvdl2) holding the dongle, so it is a mode, not a channel.
   - **NOAA Weather Radio** (162.400–162.550 MHz FM, the same antenna): the local forecast and
     warnings, for the Weather tab.
   - **Discovery:** sweep the band for a day, log where carriers appear and how often, and suggest
     the channel list from what is really heard here, not just what is published.

Not for this antenna: ADS-B on 1090 MHz (its own antenna, and a dongle to itself) and military UHF
(225–400 MHz AM, which would hear the jets the board now lists as "heard, with no position"; a
VHF airband antenna is poor there).

## What a second dongle adds

- **Two slices at once.** `make_plan` gives the second dongle the slice adding most of what the first
  leaves out. For most airports tower and approach go on one, ground, ATIS and centre on the other.
- **Or one parked, one scanning** (`--scan`): the busiest slice heard in full, the rest scanned.
- **Or one parked, one on another job** at the same time: ACARS/VDL2 all day, or ADS-B on 1090
  MHz with its own antenna, which makes positions CloudWall's own (no feed, a second's lag) and
  lets it hear what the feeds filter out.
- A splitter feeds both from the one antenna (with a few dB lost), so a second antenna isn't needed
  for airband.
- Two dongles of the same make come with the same serial number, so which is which can change at
  every boot. Give each its own with `rtl_eeprom -d 1 -s 00000102` (one plugged in at a time), and
  name them by it: `--receiver rtlsdr:00000101 --receiver rtlsdr:00000102`.

RTLSDR-Airband's scan mode hops one channel at a time, not one slice at a time: each hop checks a
single frequency (a few tens of milliseconds), so a long scan list is slow to get round. Hopping
whole slices, hearing everything in each while it is there, would need a demodulator of CloudWall's
own; worth doing only if the channel-at-a-time scan proves too slow.

## What an Airspy adds

- **A slice big enough for an airport.** An Airspy R2's 8.5 MHz usually holds all of a large
  airport's tower, ground, clearance, ATIS and nearest approach channels: the scanner becomes a
  receiver that misses nothing that matters here.
- **Better reception of the same signals:** 12 bits and real filtering, so weak aircraft beside a
  strong local transmitter come through, where a dongle overloads.
- **The cost is CPU:** demodulating 10 MS/s is the heaviest job here; a Pi 5, or a Pi 4 at the lower
  rate (6 MS/s, about 5 MHz). RTLSDR-Airband drives it through SoapySDR; the config this package
  writes already covers it (`--receiver airspy-r2`).
- With an Airspy for airband, the dongle is free for ADS-B, ACARS or NOAA weather all the time.

## How it fits together

```
 on the station (receive.py keeps rtl_airband running while the radio listens)
  receiver ──▶ rtl_airband (config written by airband.py from plan.py's plan)
                 │ multichannel: each channel's audio, UDP to 127.0.0.1:6001…
                 │ scan:         each call an MP3 named with its frequency, in the spool
                 ▼
               listen.py ──▶ segment.py ──▶ a call (WAV, or the scan's MP3) ──▶ the outbox
                                                                                  │ HTTPS, the station's key
 on the wall                                                                      ▼
               memory/calls.py (calls.db, calls/) ◀── POST /api/stations/<id>/calls
                 │──▶ the board's Radio page: the call log, played
                 │──▶ (to come) /api/radio, the wall's Radio tab, live audio
                 └──▶ (to come) transcription, predict.py, matching to the tracker's aircraft
```

RTLSDR-Airband does the radio work, in C, because pure Python can't keep up with millions of
samples a second; CloudWall stays standard-library only and does everything from the audio on.

## Trying it by hand

Without the station, with RTLSDR-Airband built and installed, and OurAirports'
[airport-frequencies.csv](https://davidmegginson.github.io/ourairports-data/airport-frequencies.csv)
downloaded:

```bash
python3 -m cloudwall.radio plan KPDX KVUO --frequencies airport-frequencies.csv --config rtl_airband.conf
```

```bash
rtl_airband -F -e -c rtl_airband.conf
```

```bash
python3 -m cloudwall.radio listen KPDX KVUO --frequencies airport-frequencies.csv --save calls/
```

`listen` makes the same plan as `plan`, so the ports match, and prints a line a call.

## To find out on the real hardware

- RTLSDR-Airband's options were checked against version 5.0's wiki and config.cpp (an RTL-SDR must
  have a gain; the sample rate is written in MHz; UDP audio is 8 kHz mono float32, 16 kHz if it was
  built with NFM; the scan's files are MP3s named <template>_<UTC time>_<Hz>.mp3). Still to see on
  the real thing: that it starts from the config as written, and the words it logs when another
  program has the stick (receive.py's findings look for `usb_claim_interface` and the like).
- The clean share of each receiver's slice (taken as 85%) and the gain that suits the antenna.
- The dongle's frequency error (`--ppm`), and how wide the squelch gaps between calls really are.
- Which of the home airport's channels can be heard from the house at all.

## Then, in the app

Done: the stations run rtl_airband and send their calls; the wall keeps them (`calls.db`, audio in
`calls/`, [radio] keep_days, each WAV's outline in 48 steps) and the board's Radio page lists and
plays them. The wall page's **Scanner** tab (`web/js/scanner.js`, from `/api/radio`):

- **Listen**: the screen plays each call as it comes in, in order, a few seconds after it ends,
  asking for what's new every 2 seconds. Volume and muted channels are the screen's own.
- **The channels listened to**, each a tile: its light (green after a call, magenta while one of its
  calls plays), when it was last heard, its last hour in five-minute bars, and the aircraft probably
  on it now (`predict.py`, run by the server on the place's aircraft). A tap shows only its calls.
- **The aircraft on the flight card** and the channel it is probably on, to listen to it alone.
- **The log**: filtered by channel, each call with its outline and level, played or saved, paged back.
- **What it listens to**, folded away: every channel, a group, or channels picked by hand.

Next, in order:

1. **Live audio.** Calls reach the wall whole, so Listen is a few seconds behind. To hear them as
   they are said, the station would send each call's audio while it is still open (in pieces of
   about half a second, on the connection it already makes to the wall) and the wall would pass them
   to screens listening (a long-held answer per screen). The calls kept stay as they are.
2. **The flight card**: "probably on PDX Tower 118.700" under an aircraft, with a tap to listen.
3. **Who's talking** (stage 5 above): transcription and the callsign heard, matched to the radar.
4. **The FAA's NASR frequencies** for US airports in Find channels, OurAirports kept for the rest.
5. **Discovery**: a sweep of the band, suggesting the channels really heard from the house.
