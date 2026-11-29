# CloudWall roadmap

The plan for making CloudWall and what grew around it one system: one program, one install, one
settings interface, one data layout on both machines; layers with defined seams so new radios,
decoders and AI processing plug in; fault-tolerant; explained to its owner in plain words.

Owner's decisions: server on the VPS, receiver at home; two access levels (owner, viewers); room
for more radios/decoders and transcripts/AI; help built in. Kept: Python standard library only; no
build step in the page; the display only draws; external programs (adsb.im, rtl_airband, ssh,
Caddy) are driven and supervised, never imported.

## Done

Stages 0 to 5b: the fixes in place, the seams, every module in its layer's folder
(ARCHITECTURE.md), `cloudwall install/upgrade/rollback/uninstall/doctor/backup/restore/report`,
the health watcher and problem catalogue, owner sign-in, the root helper, the settings schema and
the control board at `/admin`.

Stage 7, first parts: a receiver's own CloudWall (`install --role station`, `cloudwall station
[--check]`, `sense/station.py`) reports its power, temperature, clock, SD card, sticks, decoder,
feeders and tunnel; any number of stations join the wall with a code from the board (`cloudwall
station join`) and report every minute over HTTPS with their own keys (`memory/stations.py`); the
board's Stations page sets what each stick is for (ADS-B, VHF radio, spare). The VHF radio's
hooks: `[radio]` settings, the Radio page (channels, parked or scan, the plan of what each stick
hears), and each station writes RTLSDR-Airband's config for its radio sticks.

Stage 9, first part: the stations run rtl_airband from that config while `[radio] enabled`, cut the
audio into calls and send them to the wall, which keeps them (`memory/calls.py`, `[radio] keep_days`);
the board's Radio page lists them to play, with each channel's last hour and each station's radio.

The Weather tab as a local aviation weather report: the weather now with the last 24 hours and
the forecast on one clock, and the airports around, the advisories and pilot reports, and the air
aloft, each view fitting a desktop's screen; its words written on the server
(`gather/weather_words.py`, `hazards.py`). Still to come there: the forecast office's discussion
(its aviation section, as written), and a window on the sky for the wall panel's weather slide.

Removed since, to be rebuilt if wanted (commit 800894c is the last with them): the receiver-side
helper scripts (`tools/adsb_check.sh`, `feeder_report.sh`, `coverage3d_facts.sh`,
`sharing_guide.py`; `sense/station.py` now does their checks) and the one-time move from the old
per-user setup.

## To do

6. **Settings:** the config file generated from the schema (each setting's help as its comment),
   secrets in a 0600 file of their own, guided set-ups with a live check at each step (first run,
   pair a receiver, share data, go public), a glossary, a handbook for routine administration
   (one source for a Help tab and `cloudwall help <topic>`).
7. **Station**, what is left: the station serving positions itself (one raw readsb reader keeping
   `rssi`, `nac_p`, `seen_pos`, `alt_geom` and the source type; no recording until the Pi's clock is
   synchronised), so the tunnel isn't needed for positions; one `[station]` (position, ground
   elevation, antenna height), which `[home]` may point at; sharing set up as an on-demand owner
   tool with a one-time token, never a standing root web server. A second receiver is expected
   (the owner plans one): a 978 MHz UAT stick (dump978, as adsb.im runs it) reported like the 1090
   decoder, its traffic merged, and a feeder that keeps restarting counted, not just seen connected.
8. **Coverage** folded in: sampling on the station, `coverage.db`, store-and-forward over the
   link; `coverage3d/` and its installer deleted.
9. **Radio** (`cloudwall/radio`, incubating: its README has the plan in order). Two goals: a
   scanner (park a stick on the busiest slice of the airband and hear every channel in it, or scan
   the channel list; `plan.py` and `airband.py` already write either), and following an aircraft
   across frequencies (`predict.py` guesses its channel from where it is and what it's doing;
   transcripts then teach the real sectors, and a heard handoff names the next channel). Done: the
   stations run rtl_airband and send their calls, kept on the wall; `/api/radio` and the wall's
   Scanner tab (groups, picked channels, the call timeline, the likely aircraft marked on the radar).
   Next: live audio (an Icecast stream from rtl_airband); then transcription
   through a work queue that is a table (`WHERE transcript IS NULL`), callsign matching, and a
   Sensor interface (start, stop, health, settings) that UAT, ACARS/VDL2 and NOAA then follow.
10. **Docs** rewritten around the new shape, with an extension guide (adding a sensor, source,
    view or worker).

Work is in three classes: sensing (own receiver, coverage, radio) always runs; free gathering
(public feed, routes, weather) runs while watched, and slowly when not, so the logbook stays
complete; paid lookups run only while watched. Each machine is to keep a copy of the other's
backup through the link, with a written rebuild inventory for what a backup cannot hold (adsb.im's
own backup, SDR serials, DNS, firewall, panel autostart).

## Verification

- `python3 -m unittest discover -s tests` green at every stage; `cloudwall --demo` plus the
  browser smoke test after anything under `web/`.
- On the real machines (not possible from a cloud session; the owner runs these):
  `cloudwall doctor` on both after a stage, then a rebuild drill: backup, fresh install, restore.
