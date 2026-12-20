from dataclasses import dataclass


@dataclass(frozen=True)
class Ask:
    """kind: "place" (ZIP, or lat, lon), "secret", "port", "timezone", "yes", "choice" or "text"."""
    name: str
    question: str
    kind: str = "text"
    example: str = ""


@dataclass(frozen=True)
class Trouble:
    title: str
    means: str
    causes: tuple = ()          # most likely first
    steps: tuple = ()
    major: bool = False         # stops the main job (the sky, the logbook): said loudly
    repair: str = None          # operate/repair.py name
    auto: bool = False          # repaired without asking; else by `cloudwall doctor --fix`
    subtle: bool = False        # the screens look right while showing something false
    alert: bool = False         # not major, but sent to [health] notify_url
    asks: tuple = ()            # Ask


def _t(title, means, causes=(), steps=(), **kw):
    if "asks" in kw:
        kw["asks"] = tuple(kw["asks"])
    return Trouble(title, means, tuple(causes), tuple(steps), **kw)


CATALOGUE = {
    "settings.broken": _t(
        "the settings file can't be used",
        "CloudWall is running on the last settings that started, or not at all: changes made since aren't in use.",
        ["a mistake made while editing it (a missing quote, text where a number goes)",
         "a setting this version of CloudWall no longer takes"],
        ["Run `cloudwall doctor`: it names the line and the setting.",
         "Correct it in the settings file (`sudoedit /etc/cloudwall/config.toml` on an install).",
         "Or undo the edit: copy config.toml.good back over config.toml.",
         "Restart CloudWall: `sudo systemctl restart cloudwall`."], major=True,
        asks=[Ask("restore", "Put back the last settings that started? (your edit is kept as config.toml.before)", "yes")]),
    "settings.ignored": _t(
        "a setting was left out",
        "CloudWall runs, with that setting at its default instead of what the file says.",
        ["a word it doesn't know (a typo), or a number out of range"],
        ["Change it to one of the values named, and restart CloudWall."],
        asks=[Ask("value", "What should it be? (one of the values named)", "choice")]),
    "settings.placeholder": _t(
        "the house's position is still the example's",
        "The board shows the sky over Vancouver, WA, not over your house.",
        ["the settings file was started from the example and [home] never set"],
        ["On the control board's Location page, put in the house's ZIP code or its latitude and longitude."],
        asks=[Ask("home", "Where is the house? A US ZIP code, or its latitude and longitude", "place", "98683, or 45.59, -122.47")]),
    "settings.readable": _t(
        "the settings file holds keys and anyone on this machine can read it",
        "Another account here could copy the private link or the paid provider's key.",
        ["it was made before CloudWall wrote its files readable by their owner only"],
        ["`cloudwall doctor --fix`, or `chmod o-r` the file."], repair="chmod-config"),
    "settings.changed": _t(
        "the settings file changed and isn't in use yet",
        "The new settings take effect when CloudWall restarts.",
        ["the file was edited while CloudWall was running"],
        ["Restart CloudWall when it suits: from the control board (the bar along the bottom lists what is waiting), "
         "or `sudo systemctl restart cloudwall`."]),
    "settings.changed-broken": _t(
        "the settings file was changed and the change can't be used",
        "CloudWall goes on with the settings it started with, but would not start again with this file.",
        ["a mistake made while editing it"],
        ["Correct what `cloudwall doctor` names before CloudWall next restarts (or a power cut restarts it).",
         "Or copy config.toml.good back over config.toml to undo the edit."], major=True),

    "storage.full": _t(
        "the disk is full",
        "Flyovers and the heatmap aren't being saved, and other programs on this machine may fail too.",
        ["old backups, logs or downloads", "the map tile cache set larger than the disk"],
        ["See what is big: `sudo du -xh / | sort -h | tail -20`.",
         "Old backups: /var/lib/cloudwall/backups (the last 7 are kept).",
         "Lower [map] cache_mb; CloudWall trims the tiles to it itself.",
         "System logs: `sudo journalctl --vacuum-size=200M`."], major=True, repair="trim-cache", auto=True),
    "storage.low": _t(
        "the disk is nearly full",
        "Nothing is lost yet; at this rate it soon will be.",
        ["old backups, logs or downloads"],
        ["Free some space before it runs out (see `cloudwall help storage`)."], repair="trim-cache", auto=True),
    "storage.failing": _t(
        "the logbook can't be saved",
        "The board carries on, but flyovers and the heatmap are lost while this lasts.",
        ["the disk is full", "the logbook's file or folder isn't the service's to write",
         "the file is damaged"],
        ["Run `cloudwall doctor`: it says which.", "`cloudwall doctor --fix` gives the files back to the service."],
        major=True, repair="reopen-store", auto=True),
    "storage.unwritable": _t(
        "CloudWall's files aren't the service's to write",
        "Logbooks, the heatmap and settings changes can't be saved.",
        ["files copied in or restored as root", "a folder made by hand"],
        ["`sudo cloudwall doctor --fix` gives them back to the service's user."], major=True, repair="fix-ownership"),
    "storage.damaged": _t(
        "a logbook file is damaged",
        "CloudWall moves it aside and starts a new one when it next starts; the old one is kept beside it.",
        ["a power cut or a full disk while it was being written"],
        ["Restore the latest backup: `cloudwall restore <file> --yes`.",
         "Or keep the fresh start; the damaged file stays as <name>.damaged-<time> for recovery by hand."]),
    "storage.set-aside": _t(
        "a damaged logbook was set aside and a new one started",
        "The logbook's history is in the file set aside, not on the screens.",
        ["a power cut or a full disk while it was being written"],
        ["Restore the latest backup (`cloudwall restore <file> --yes`) to get the history back."]),
    "place.moved": _t(
        "a place's logbook held another home's history: it was set aside and the logbook started again",
        "That place's flyovers, records and heatmap start again; the earlier history is kept whole in the file set aside, "
        "which backups include.",
        ["its home was moved further than the tracking radius", "a place was given the name of one removed before",
         "the logbook was started at the example's position, before the house was placed"],
        ["If the house really moved, nothing needs doing: the old history stays in that file.",
         "If the home was changed by mistake, put it back: set the home back where it was (the Location page, or the "
         "settings file for another place), stop CloudWall (`sudo systemctl stop cloudwall`), move the file set aside "
         "back over the logbook named (`sudo mv <file set aside> <logbook>`, and delete the logbook's -wal and -shm "
         "files if any are left), then start it (`sudo systemctl start cloudwall`)."]),
    "place.not-set-aside": _t(
        "a place's logbook holds another home's history and couldn't be set aside",
        "That place's flyovers are added to the other home's history, so its records and counts mix the two.",
        ["the disk is full", "the logbook's folder isn't the service's to write"],
        ["Free some disk space, or give the logbook's folder back to the service (`sudo cloudwall doctor --fix`).",
         "Then restart CloudWall (`sudo systemctl restart cloudwall`): the history is set aside as it starts."]),

    "feeds.no-positions": _t(
        "no positions are arriving",
        "The screens show no aircraft: the board is offline.",
        ["every feed is failing (this machine's internet, or the feeds themselves)",
         "your receiver and the tunnel to it are down, with no public feed to fall back on"],
        ["Run `cloudwall doctor`: it tries each feed and says which answer.",
         "Check this machine reaches the internet: `curl -sI https://opendata.adsb.fi`.",
         "If only your receiver is in [source] urls, add a public feed after it."], major=True),
    "feeds.receiver-down": _t(
        "your receiver isn't answering",
        "CloudWall carries on with the public feeds, a few seconds behind and without what only your receiver hears.",
        ["the receiver is off or its decoder has stopped", "the tunnel from the receiver is down",
         "the receiver's address changed"],
        ["On the receiver: its own page (adsb.im's, at its address) says whether its decoder is running.",
         "The tunnel: `systemctl status adsb-tunnel` on the receiver, `bash deploy/feed-tunnel/vps-tunnel.sh status` here.",
         "Then `cloudwall doctor` here."]),
    "feeds.refused": _t(
        "a public feed refuses this server",
        "CloudWall leaves it alone for a while and uses the next feed in the list.",
        ["the network answers only the addresses that feed it (airplanes.live, since autumn 2026)",
         "it needs a key", "it has stopped answering this server's address"],
        ["On the Feeds page, run the check: it asks every network from your home address too, and says which to use and how.",
         "A network open only to its feeders is read through your receiver's station: join that station to this CloudWall "
         "on the Stations page, and leave [source] via_station on auto.",
         "Or take the feed off the list on the Feeds page."]),
    "feeds.public-down": _t(
        "a public feed isn't answering",
        "CloudWall moves on to the next feed in [source] urls.",
        ["the community feed is down or has changed its address"],
        ["Usually passes within the hour.", "If it lasts a day, take it out on the control board's Feeds page."]),
    "weather.old": _t(
        "the airport's weather isn't arriving",
        "The screens mark the last report as old, and the flight category and wind on them say how it was, not how it is.",
        ["aviationweather.gov is out of reach or having trouble", "the airport's station has stopped reporting",
         "the airport has no weather station (a small field)"],
        ["It usually comes back by itself: CloudWall asks again every few minutes.",
         "If it never has any, set [airport] icao to a nearby airport that reports weather."]),
    "feeds.stale": _t(
        "a feed answers with old data",
        "Its web server is up but its decoder has stopped, so its aircraft are frozen or missing.",
        ["the receiver's decoder (readsb) stopped or lost its SDR"],
        ["On the receiver: its own page (adsb.im's) names a stopped container.",
         "Restarting the receiver usually brings it back."]),

    "routes.key-rejected": _t(
        "the paid route provider refuses the key",
        "Routes come from the free database meanwhile, which is sometimes wrong.",
        ["the key was changed or revoked", "the subscription ended"],
        ["Check the key in your Flightradar24 / FlightAware account.",
         "Put the new key in on the control board's Routes page (it says if CloudWall needs a restart)."],
        asks=[Ask("key", "The new key, from your account (typed unseen; Enter leaves it as it is)", "secret")]),
    "routes.budget-low": _t(
        "the paid lookups will run out before the plan renews",
        "When they do, routes come from the free database until the plan renews.",
        ["more traffic than the budget was set for", "a smaller plan"],
        ["On the control board's Routes page, hold back more of the allowance, or choose \"Only when the free route looks wrong\"."]),

    "clock.unsynced": _t(
        "the clock isn't synchronised",
        "Positions are timed by the clock: a wrong one makes aircraft jump, or look stale and vanish.",
        ["no time server reachable", "time sync turned off"],
        ["`sudo timedatectl set-ntp true`.", "Check this machine reaches the internet."]),
    "clock.skew": _t(
        "this machine's clock and a feed's disagree",
        "Aircraft from that feed are placed a few seconds wrong, or dropped as stale.",
        ["this machine's clock (or the receiver's) is off"],
        ["`timedatectl` on each machine; `sudo timedatectl set-ntp true` where it isn't synchronised."]),

    "service.down": _t(
        "the CloudWall service isn't running",
        "No screen gets anything.",
        ["it failed at start (see its log)", "it was stopped by hand"],
        ["See why: `journalctl -u cloudwall -n 50`.", "Fix what it says, then `sudo systemctl restart cloudwall`."],
        major=True, repair="restart-service"),
    "service.disabled": _t(
        "the CloudWall service won't start at boot",
        "After a reboot or a power cut the board stays dark until someone starts it.",
        ["it was disabled by hand"],
        ["`sudo systemctl enable cloudwall`."], repair="enable-service"),
    "service.restart-needed": _t(
        "CloudWall's code was updated but the old version is still running",
        "Screens load the new pages from the old server, so anything new doesn't work yet.",
        ["an update (`git pull`, or new files) without a restart"],
        ["`sudo cloudwall install` (from the new code), or `sudo systemctl restart cloudwall`."]),
    "service.crashing": _t(
        "part of CloudWall keeps failing and being restarted",
        "It recovers each time, but something in it is wrong.",
        ["a fault in CloudWall, or data it didn't expect"],
        ["`cloudwall report` and the log (`journalctl -u cloudwall -n 200`) show where: report it with those."]),
    "server.port-taken": _t(
        "another program has CloudWall's port",
        "CloudWall can't answer the screens.",
        ["another program on the same port"],
        ["See which: `sudo ss -ltnp | grep :5050`.", "Stop it, or move CloudWall to another [server] port."],
        major=True,
        asks=[Ask("port", "A port for CloudWall instead (screens and bookmarks will need it too)", "port", "5051")]),
    "server.not-answering": _t(
        "nothing answers on CloudWall's port",
        "The screens can't reach it.",
        ["CloudWall isn't running", "it is on another port"],
        ["Start it (`sudo systemctl start cloudwall`), and check [server] port."]),

    "access.open": _t(
        "CloudWall is on the internet with nothing to keep strangers out",
        "Anyone who finds the address can watch, add places and spend paid lookups.",
        ["it listens on every address with no private link, on a machine reachable from the internet",
         "the private link isn't the only way in, and the port can be reached without going through Caddy"],
        ["On the control board's Access page, make a private link that is the only way in (or `sudo cloudwall --private-link only`).",
         "Or, on the same page, have it answer this machine only, so only Caddy reaches it."]),
    "access.key-in-log": _t(
        "the private link's key is in the service's old log",
        "Older CloudWall wrote it at every start; anyone who can read the log has the link.",
        ["a CloudWall from before the key was kept out of the log"],
        ["Make a new key: `sudo cloudwall --private-link new` (open the new link on each screen).",
         "Optionally clear old logs: `sudo journalctl --rotate --vacuum-time=1s`."],
        asks=[Ask("rotate", "Make a new private link now? Every screen will need the new link", "yes")]),
    "receiver.moved": _t(
        "the receiver says it is somewhere else",
        "Distances and directions from your receiver's data are worked out from the wrong place.",
        ["the receiver's location was set wrongly (or [home] was)"],
        ["Check the location in adsb.im's setup page against [home]."]),
    "receiver.undervoltage": _t(
        "the receiver's power supply is too weak",
        "The Pi's voltage has dropped: the USB stick can drop out, the SD card can be corrupted, and reception comes and goes.",
        ["a phone charger or a thin USB cable instead of the Pi's own power supply",
         "the receiver stick (a Pro Stick draws real current) and other USB devices on top"],
        ["Use the official Raspberry Pi power supply for its model, plugged straight in.",
         "Use a powered USB hub for anything else on USB.",
         "Then reboot the receiver: under-voltage since it started is only cleared by a restart."]),
    "receiver.throttled": _t(
        "the receiver is slowing itself down",
        "The Pi is running slower than it should to protect itself, from heat or a weak power supply: it may miss messages.",
        ["too hot (no airflow, a closed case in the sun)", "a weak power supply"],
        ["Check its temperature and power on this page.", "Give it airflow, a heatsink, or a case with a fan."]),
    "receiver.hot": _t(
        "the receiver is running hot",
        "Above 80 °C the Pi slows itself down, and a stick that gets hot drifts and hears less.",
        ["a closed case, in the sun or an attic", "no heatsink or fan"],
        ["Move it somewhere cooler or shaded, or give it a heatsink or a fan."]),
    "receiver.clock": _t(
        "the receiver's clock isn't synchronised",
        "Positions look normal, but MLAT (aircraft placed by timing, without ADS-B) needs an accurate clock: they can be wrong or missing.",
        ["no network time service running", "the network blocks NTP (UDP port 123)"],
        ["On the receiver: `timedatectl` (it should say \"System clock synchronized: yes\").",
         "`sudo timedatectl set-ntp true`, then wait a few minutes."], subtle=True),
    "receiver.sd-failing": _t(
        "a station's SD card is failing",
        "Linux found errors on the card (or turned it read-only to protect it): the station can stop working at any "
        "time, and the card may not start again.",
        ["SD cards wear out with writing", "a weak power supply or pulling the power while it was writing"],
        ["Back up what you want from it now, and get a new, good card (a known brand, \"high endurance\" if you can).",
         "Install the receiver's image on it, then CloudWall and the station again, and join it to the wall.",
         "Use the Pi's own power supply, and shut it down (`sudo poweroff`) before pulling the power."], alert=True),
    "receiver.dropping": _t(
        "the receiver can't keep up with its stick",
        "The decoder is dropping part of what the stick hears, so messages are lost: aircraft flicker, and far ones go missing.",
        ["the Pi is too busy (too many feeders or other programs, or slowed down by heat or power)",
         "a USB problem: a long or poor cable, a hub without its own power, or the stick on the same bus as a busy device"],
        ["On the Stations page check the Pi's load, temperature and power.",
         "Plug the stick straight into the Pi (a USB 2 port on a Pi 4) or into a powered hub, with a short cable.",
         "If it goes on, turn off feeders you don't need in adsb.im, or use a faster Pi."]),
    "receiver.clock-off": _t(
        "a station's clock is wrong",
        "The radio's calls are stamped with the station's clock, so they are filed at the wrong time (or kept too long, "
        "or deleted too soon), and MLAT can be wrong.",
        ["no network time service running (a Pi has no clock of its own when off)", "the network blocks NTP (UDP port 123)"],
        ["On the station: `timedatectl` (it should say \"System clock synchronized: yes\").",
         "`sudo timedatectl set-ntp true`, then wait a few minutes; it is said here when it is right again."]),
    "receiver.disk": _t(
        "the receiver's SD card is nearly full",
        "When it fills, the decoder and the feeders can stop, and the card can be corrupted.",
        ["logs that grew (often from a feeder failing over and over)", "old images or files left behind"],
        ["On the receiver: `sudo journalctl --vacuum-size=100M` and `df -h /`.",
         "adsb.im: its setup page's System tab can clear its logs."]),
    "receiver.no-sdr": _t(
        "no receiver stick on the receiver's USB",
        "Without the USB stick there's nothing to hear: no positions come from your receiver.",
        ["the stick came loose or failed", "a weak power supply made it drop out"],
        ["Check the stick is firmly in, and that the Pi's power supply is the right one.",
         "Unplug it and plug it back in, then restart the decoder (or the receiver)."], alert=True),
    "receiver.stick-missing": _t(
        "a stick given a job isn't plugged in",
        "The station doesn't see the stick the Stations page gave that job, so what it was for (ADS-B or the radio) has stopped.",
        ["it came loose, or its cable was knocked", "it lost power: two sticks on one Pi can be more than its USB gives",
         "it was swapped for another stick, which has a different serial number"],
        ["Check the stick is firmly in; the station picks it up again within a minute.",
         "If you swapped sticks, give the new one its job on the board's Stations page.",
         "If it drops out with nobody touching it, give the sticks a powered USB hub."], alert=True),
    "receiver.other-code": _t(
        "a station runs other code than the wall",
        "A station on older code may not do what the board asks of it (a setting it doesn't know is left undone), "
        "and its problems may be said wrongly.",
        ["the wall was upgraded and the station wasn't (each machine is upgraded on its own)"],
        ["On the station: `cd ~/CloudWall && git pull`, then `sudo cloudwall upgrade`.",
         "It reports the new code within a minute; `sudo cloudwall rollback` goes back if it misbehaves."]),
    "receiver.dvb-driver": _t(
        "the TV-tuner driver can take the receiver stick",
        "Linux's own TV driver may grab the stick before the decoder does; then the decoder hears nothing.",
        ["the driver isn't blacklisted on this system"],
        ["On the receiver: `echo blacklist dvb_usb_rtl28xxu | sudo tee /etc/modprobe.d/rtl-sdr-blacklist.conf`, then reboot."]),
    "receiver.same-serial": _t(
        "two of the receiver's sticks have the same serial number",
        "Sticks are told apart by their serial numbers, so with two the same the board can't give one to ADS-B and the "
        "other to the radio, and either program may open the wrong one.",
        ["most sticks leave the factory with serial 00000001"],
        ["On the receiver, stop what uses the sticks (the decoder: `sudo systemctl stop readsb`, or on adsb.im its "
         "containers), and unplug every stick but the one for the radio.",
         "Give it its own serial: `rtl_eeprom -s 00000118`, answer y, then unplug it and plug it back in.",
         "Plug the others back in and start the decoder again; on the Stations page give the stick 00000118 to VHF radio."]),
    "radio.not-installed": _t(
        "rtl_airband isn't installed on the station",
        "The radio is set to listen, but the program that hears it isn't on the station, so nothing is heard.",
        ["it hasn't been built yet: it comes as source code, not a package"],
        ["On the station: `sudo apt install build-essential cmake pkg-config git librtlsdr-dev libmp3lame-dev "
         "libshout3-dev libconfig++-dev libfftw3-dev`.",
         "Then `git clone https://github.com/rtl-airband/RTLSDR-Airband.git && cd RTLSDR-Airband && mkdir build && cd build "
         "&& cmake -DPLATFORM=native -DSOAPYSDR=OFF -DPULSEAUDIO=OFF ../ && make -j4 && sudo make install`.",
         "Don't enable its own rtl_airband.service: the station runs it from the config the board makes. It is found "
         "within a minute."]),
    "radio.stick-gone": _t(
        "the radio's stick stopped answering",
        "rtl_airband lost the stick given to the radio while it was listening, so nothing is heard.",
        ["it was unplugged, or its cable knocked", "it lost power: two sticks on one Pi can be more than its USB gives"],
        ["Check the stick is in. On the station, `rtl_test -t` should list it by its serial; the station starts the "
         "radio again by itself once it is back.",
         "If it drops out again with nobody touching it, give the sticks a powered USB hub."], alert=True),
    "radio.stick-not-found": _t(
        "rtl_airband can't find the radio's stick",
        "The station's rtl_airband doesn't see the stick given to the radio, so nothing is heard.",
        ["the station's service isn't allowed to open USB sticks (it reads a stick's serial number by opening it)",
         "the stick's serial number changed, or it came loose"],
        ["On the station, see what the service can see, as its user with its plugdev group: "
         "`sudo -u cloudwall -g plugdev rtl_test -t`. If it can't open the sticks, it isn't allowed to.",
         "Give it the stick: `sudo cp ~/rtl-sdr-blog/rtl-sdr.rules /etc/udev/rules.d/ && sudo udevadm control --reload && "
         "sudo udevadm trigger`, then `sudo cloudwall upgrade` (so its service has the plugdev group) and "
         "`sudo systemctl restart cloudwall-station`.",
         "If the serial number changed, give the stick its job again on the board's Stations page."], alert=True),
    "radio.stick-busy": _t(
        "another program has the radio's stick",
        "rtl_airband couldn't open the stick given to the radio, so nothing is heard.",
        ["the ADS-B decoder opened it (it takes the first stick it finds unless told which serial to use)",
         "rtl_airband's own service, or another SDR program, is running", "Linux's TV-tuner driver took it"],
        ["Make sure the decoder is set to its own stick's serial (on adsb.im: Setup, SDR), and that the two serials differ.",
         "On the station: `systemctl status rtl_airband` (stop and disable it if it runs), and check nothing else uses the stick.",
         "If the TV driver took it: `echo blacklist dvb_usb_rtl28xxu | sudo tee /etc/modprobe.d/rtl-sdr-blacklist.conf`, then reboot."], alert=True),
    "radio.failing": _t(
        "rtl_airband keeps stopping",
        "The radio starts and stops again, so few or no calls are heard.",
        ["the stick given to it is missing or failing", "its config has something this version of rtl_airband doesn't take",
         "the station can't reach the USB stick (its service lacks the plugdev group)"],
        ["The last lines it said are on the Radio page; `journalctl -u cloudwall-station -n 50` on the station has more.",
         "Upgrade the station (`sudo cloudwall upgrade`) so its service has the plugdev group, and check the stick is in."], alert=True),
    "radio.stalled": _t(
        "rtl_airband has hung",
        "It is still running, so nothing looks wrong, but it has stopped working through what the stick hears: nothing is heard.",
        ["the stick stopped delivering samples (a USB glitch, or a weak power supply)", "rtl_airband itself hung"],
        ["Restart the station: `sudo systemctl restart cloudwall-station` (it starts rtl_airband again).",
         "If it happens again, give the sticks a powered USB hub, and check the Pi's power on the Stations page."],
        subtle=True, alert=True),
    "radio.not-sending": _t(
        "the station's calls aren't reaching the wall",
        "Calls are being heard but kept on the station: they appear here when it can send them again.",
        ["the station can't reach the wall", "the wall refuses them (it runs without a logbook folder)"],
        ["On the station: `journalctl -u cloudwall-station -n 30` says why."], alert=True),
    "receiver.service-failed": _t(
        "a service on the receiver has stopped",
        "The decoder or a feeder isn't running: your receiver's positions, or its data sharing, stop with it.",
        ["it crashed and gave up restarting", "the stick it needs is missing"],
        ["On the receiver: `systemctl status <the service>` and `journalctl -u <the service> -n 50`.",
         "Restart it: `sudo systemctl restart <the service>` (adsb.im: its setup page restarts its containers)."], alert=True),
    "receiver.no-decoder": _t(
        "no decoder's data on the receiver",
        "Nothing decodes what the stick hears: no positions come from your receiver.",
        ["the decoder (readsb, dump1090-fa, or adsb.im's ultrafeeder) isn't running", "adsb.im's set-up wasn't finished"],
        ["The control board's Stations page shows which of the receiver's services are running.",
         "On the receiver: `systemctl status readsb` (or dump1090-fa); adsb.im: `sudo docker ps` should list ultrafeeder.",
         "adsb.im: open its setup page at home and finish or restart it."], alert=True),
    "receiver.decoder-stuck": _t(
        "the receiver's decoder has stopped updating",
        "Its web server still answers, so it looks alive, but the aircraft in its data are old.",
        ["the decoder hung", "the stick stopped delivering samples"],
        ["Restart the decoder: `sudo systemctl restart readsb` (or dump1090-fa; adsb.im: `sudo docker restart ultrafeeder`)."],
        subtle=True, alert=True),
    "receiver.feeder-down": _t(
        "a feeder on the receiver isn't connected",
        "Your receiver's data isn't reaching that site: its statistics stop, and so may the free account it gives you.",
        ["the receiver's internet is down", "the feeder's key or account was changed", "the feeder's service stopped"],
        ["On the receiver: `piaware-status` (FlightAware) or `fr24feed-status` (Flightradar24).",
         "adsb.im: its setup page shows each feeder's state."]),
    "receiver.station-down": _t(
        "the receiver's CloudWall station isn't answering",
        "This page can't see the receiver's power, temperature, clock, SD card, stick or feeders any more.",
        ["the receiver is off, or its internet is down", "the station's service stopped",
         "the wall refuses its reports (its key was changed, or a proxy's password covers its address)",
         "the tunnel no longer carries its port (a station read through the tunnel)"],
        ["On the receiver: `systemctl status cloudwall-station` and `journalctl -u cloudwall-station -n 30` say why.",
         "If it says 401: join it again (`sudo cloudwall station join <wall> <code>`, the code from the Stations page); "
         "behind Caddy, keep its password off /api/stations/*.",
         "Read through the tunnel? On the receiver: `sudo bash deploy/feed-tunnel/pi-tunnel.sh status`."], alert=True),
    "tunnel.down": _t(
        "the tunnel from the receiver is down",
        "CloudWall here gets only the public feeds.",
        ["the receiver or its internet is down", "the tunnel's service on the receiver stopped",
         "this server's SSH host key or address changed"],
        ["On the receiver: `systemctl status adsb-tunnel` and `journalctl -u adsb-tunnel -n 30`.",
         "Here: `bash deploy/feed-tunnel/vps-tunnel.sh status`."]),
    "tunnel.unrestricted": _t(
        "the tunnel's key isn't restricted",
        "If the receiver's key were stolen it could do more on this server than open the one port.",
        ["authorized_keys was edited by hand (the old Coverage3D notes said to)"],
        ["Run `sudo bash deploy/feed-tunnel/vps-tunnel.sh setup \"<the receiver's key>\"` again: it writes the restrictions back."]),
    "tunnel.no-keepalive": _t(
        "a dropped tunnel can hold its port for minutes",
        "After a drop the receiver can't reconnect until the dead session times out.",
        ["this server's SSH doesn't check the tunnel's sessions are alive"],
        ["`sudo cloudwall doctor --fix` adds a keepalive for the tunnel's account."], repair="tunnel-keepalive"),
    "caddy.auth-removed": _t(
        "Caddy's password for CloudWall was commented out",
        "The private link is all that keeps CloudWall private on the internet.",
        ["an early `--public` set-up did this on purpose"],
        ["Keep the private link (it is checked here), or put basic_auth back in the Caddyfile."]),
    "caddy.link-asks-password": _t(
        "Caddy asks for its password at the private link too",
        "A screen opened at the private link (a car's browser, a wall panel) still has to type Caddy's password, "
        "and a wall panel can't.",
        ["Caddy's password covers every address, and the private link was made after it"],
        ["`sudo cloudwall doctor --fix` lets addresses under /k/ past Caddy's password: CloudWall checks their key "
         "itself, and every other address still asks for the password.",
         "Or by hand, in CloudWall's site in the Caddyfile: add the line `@not_private_link not path /k/*`, change "
         "`basic_auth {` to `basic_auth @not_private_link {`, then `sudo systemctl reload caddy`."],
        repair="caddy-link"),
    "caddy.open": _t(
        "CloudWall is on the internet with nothing to keep strangers out",
        "Anyone who finds the address can watch, add places and spend paid lookups.",
        ["Caddy asks for no password, and CloudWall answers at more than its private link"],
        ["On the control board's Access page, have the wall answer only at its private link "
         "(or `sudo cloudwall --private-link only`).",
         "Or give CloudWall's site in the Caddyfile a password (basic_auth), then `sudo systemctl reload caddy`."]),
    "caddy.down": _t(
        "Caddy isn't running",
        "CloudWall's address on the internet doesn't answer.",
        ["it failed to start (often a mistake in the Caddyfile)"],
        ["`sudo caddy validate --config /etc/caddy/Caddyfile`, then `sudo systemctl restart caddy`."], major=True),
    "coverage3d.separate": _t(
        "Coverage3D is installed as a program of its own",
        "It works, but is set up and updated apart from CloudWall.",
        ["it was installed from its own branch before it was folded in"],
        ["Leave it for now: it is folded into CloudWall in a later stage (ROADMAP.md)."]),

    "feeds.frozen": _t(
        "a feed keeps giving the same answer",
        "Its aircraft look fine but have stopped moving or updating: what the screens show is old.",
        ["the receiver's decoder hung while its web server goes on", "a proxy or cache in between serving a stored copy"],
        ["Restart the receiver's decoder (or the receiver)."],
        subtle=True),
    "receiver.deaf": _t(
        "your receiver answers but hears almost nothing",
        "It is up and answering, so nothing looks wrong, but the aircraft on the screens come from the public feeds alone.",
        ["the antenna or its cable is disconnected or damaged", "the SDR failed or its gain is set far too low",
         "the receiver is set to a frequency other than 1090 MHz"],
        ["The control board's ADS-B page shows its message rate and signal.",
         "Check the antenna's cable at both ends.", "Unplug the SDR and plug it back in, then restart the receiver."],
        subtle=True, alert=True),
    "receiver.lagging": _t(
        "your receiver's positions are old by the time they arrive",
        "Aircraft from your receiver are drawn where they were seconds ago.",
        ["the link from the receiver is slow or congested", "the receiver is overloaded"],
        ["`cloudwall doctor` times the receiver's answers.", "On the receiver: check its CPU load (`uptime`)."],
        subtle=True),
    "clock.timezone": _t(
        "this machine's time zone isn't the house's",
        "The logbook's days, today's count and the wall panel's quiet hours follow this machine's clock, not the house's.",
        ["a server (a VPS) set to UTC"],
        ["Set the house's time zone: `sudo timedatectl set-timezone America/Los_Angeles` (yours), then restart CloudWall."],
        subtle=True,
        asks=[Ask("zone", "The house's time zone", "timezone", "America/Los_Angeles")]),
    "routes.sandbox": _t(
        "the paid routes are sample data",
        "Origins and destinations on the flight card look real but are Flightradar24's fixed examples.",
        ["[flightradar24] sandbox = true was left on after trying it out"],
        ["On the control board's Routes page, open the advanced settings and turn Sandbox off (with your real key in)."], subtle=True),
    "display.demo": _t(
        "the screens show simulated traffic",
        "Every aircraft on the screens is made up.",
        ["CloudWall was started with --demo"],
        ["Start it without --demo (check the service's command: `systemctl cat cloudwall`)."], subtle=True),
    "weather.stale": _t(
        "the airport's weather report is old",
        "The weather shown looks current but is hours old.",
        ["the airport stopped sending reports", "fetching them keeps failing"],
        ["Usually passes; if it lasts, check [airport] is an airport that reports weather."], subtle=True),
    "home.suspect": _t(
        "no aircraft ever comes close to the house",
        "Hours of traffic, and none passed near: the house's position is probably wrong, so nothing is ever overhead or logged.",
        ["[home] lat/lon swapped, mistyped, or left as the example's"],
        ["Check the house on the control board's Location page against a map: in North America the latitude is "
         "positive and the longitude negative.", "Put it right there."],
        subtle=True),

    "backup.none": _t(
        "there is no recent backup",
        "If this machine's disk failed, the logbooks and settings would be gone.",
        ["the daily backup is turned off ([storage] backup_days = 0)", "the daily backup is failing (the disk is full, or its folder isn't writable)"],
        ["On the control board's Backups page, Back up now (and turn the daily backup on if it is off).",
         "Download one now and then, to keep a copy off this machine."],
        asks=[Ask("backup", "Make a backup now?", "yes")]),
    "cache.over": _t(
        "the map cache is over its limit",
        "It is trimmed once a day; well over means the trimming isn't running.",
        ["the trimming failed (see the log)"],
        ["`cloudwall doctor --fix` trims it now."], repair="trim-cache", auto=True),
}
