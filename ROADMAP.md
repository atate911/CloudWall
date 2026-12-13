# Roadmap

Planned work. Stage numbers are cited elsewhere; keep them. Fixed: server on the VPS, receiver at
home; two access levels (owner, viewers); external programs (adsb.im, rtl_airband, ssh, Caddy)
driven and supervised, never imported.

6. **Settings:** config file generated from the schema (help as comments); secrets in their own
   0600 file; guided set-ups with a live check per step (first run, pair a receiver, share data, go
   public); a glossary; an admin handbook (one source for a Help tab and `cloudwall help <topic>`).
7. **Station**, remaining: the station serves positions itself (a raw readsb reader keeping `rssi`,
   `nac_p`, `seen_pos`, `alt_geom`, source type; no recording until the Pi's clock is synced), so
   the tunnel isn't needed; one `[station]` (position, ground elevation, antenna height) that
   `[home]` may point at; sharing as an on-demand owner tool with a one-time token, never a standing
   root web server. A second receiver: 978 MHz UAT (dump978, as adsb.im runs it) reported like the
   1090 decoder, traffic merged; a feeder that keeps restarting counted, not just seen connected.
8. **Coverage** folded in: sampling on the station, `coverage.db`, store-and-forward over the link;
   then `coverage3d/` and its installer deleted.
9. **Radio** (`cloudwall/radio`; order in its README): live audio; the probable channel
   (`predict.py`) on the flight card; transcription through a work queue that is a table
   (`WHERE transcript IS NULL`) and callsign matching; sectors learnt from matched calls and heard
   handoffs, i.e. following an aircraft across frequencies; a Sensor interface (start, stop,
   health, settings) that UAT, ACARS/VDL2 and NOAA then follow.
10. **Docs:** an extension guide (adding a sensor, source, view or worker).

Also:

- Weather tab: the forecast office's discussion (its aviation section, as written); the Sky
  picture on the wall panel's weather slide.
- Work classes: sensing (receiver, coverage, radio) always runs; free gathering (public feed,
  routes, weather) while watched, slowly when not, so the logbook stays complete; paid lookups only
  while watched.
- Each machine keeps a copy of the other's backup over the link, plus a written rebuild inventory
  for what a backup can't hold (adsb.im's backup, SDR serials, DNS, firewall, panel autostart).
