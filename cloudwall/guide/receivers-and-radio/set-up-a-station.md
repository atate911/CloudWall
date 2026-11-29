# Setting up a station

## Overview

A station is CloudWall on a machine with antennas, reporting to your wall. Setting one up takes four steps: install the station role on the machine, make a join code on the control board, join the wall with the code, and give each USB stick its job.

This page covers setting up one station. What a station is, and what it reports, is on [Stations](receivers-and-radio/stations). The board's own page for them is [Stations on the control board](control-board/stations). Setting up the radio, once a stick has been given to it, is on [Setting up the radio](receivers-and-radio/set-up-the-radio).

## Before you start

You need four things:

- A Linux machine with systemd and the antennas attached. A Raspberry Pi is the usual one. The installer needs `/usr/bin/python3` to be version 3.11 or later.
- CloudWall's code on it. On a fresh machine, run `git clone https://github.com/atate911/CloudWall.git ~/CloudWall`.
- The wall running, with the control board open and you signed in as the owner.
- A network path from the machine to the wall's address. The station opens the connection itself, so no port needs opening at home or on the server.

## Install the station role

1. On the machine, go to the code and install the station role:

```
cd ~/CloudWall
sudo python3 -m cloudwall install --role station
```

This puts the `cloudwall` command on the machine and starts a service named `cloudwall-station`. The service answers only on port {=const sensed.PORT} of the machine itself, and sends its reports out to the wall.

2. Check the machine:

```
cloudwall station --check
```

It starts with "Not joined to a wall" (once joined, "Joined to" and the wall's address). If it finds no stick, decoder or feeders, it says "Nothing to say" and stops. Otherwise it says how the machine stands: power, temperature, clock, SD card, sticks, decoder, feeders and tunnel. It exits with status 2 if something has failed.

## Make a join code

3. On the control board, open **Stations** and press **Make a join code**.

The page shows a code that looks like `cw-1a2b-3c4d`, with the words "works once, until" and a time. The code works once and lasts {=const stations.CODE_S|minutes} minutes. The page also shows the join command with the wall's address and the code already filled in.

## Join the wall

4. On the machine, join with the code:

```
sudo cloudwall station join https://<the wall's address> cw-1a2b-3c4d
```

Use the address you reach the control board at, without `/admin`. If the wall has a private link, the address ends with `/k/<key>`. Add `--name` to give the station a name; without it, the station uses the machine's host name.

When it works, the command prints "Joined, as" and the name, and says the station reports every {=const station.REPORT_S} seconds. The wall gives the station a key of its own, which the station keeps in `/etc/cloudwall/station.toml`. The join code is used up.

## Give each stick its job

5. On the control board, find the station under **Stations**. For each USB stick listed under **Sticks**, choose **ADS-B**, **VHF radio** or **Spare**.

A stick the wall has not seen before starts as ADS-B if the machine runs an ADS-B decoder and no stick has that job yet. Otherwise it starts as Spare. Next to each stick, the page says "taken at its next report" until the station has picked up the choice, and "in use" afterwards.

Two sticks on one machine need different serial numbers, because the wall tells sticks apart by serial. If two share one, the board raises [Two of the receiver's sticks have the same serial number](reference/every-problem#receiver-same-serial).

## Check that it worked

- The station is listed under **Stations** with its machine's condition, and its name is the one you gave.
- No problem card appears for it, and no row called **Reporting** does either. That row appears only when the station has not reported for {=const watch.STATION_SILENT_S|minutes} minutes, and says how long.
- On the machine, `cloudwall station --check` begins "Joined to" and the wall's address.
- On the machine, `systemctl status cloudwall-station` says the service is active.

## If something goes wrong

| What you see | What it means |
|---|---|
| "the wall didn't take it", then "that join code isn't known, or has run out" | The code was used, mistyped or older than {=const stations.CODE_S|minutes} minutes. Make another. |
| "too many wrong join codes: wait a few minutes" | {=const admin.JOIN_TRIES} wrong codes came from one address within {=const admin.JOIN_WINDOW_S|minutes} minutes. The wall refuses further attempts, even with a right code, until some of those age out. |
| **Reporting** says "Hasn't reported yet" or "Silent for" | The wall hasn't heard from the station for {=const watch.STATION_SILENT_S|minutes} minutes. See [The receiver's CloudWall station isn't answering](reference/every-problem#receiver-station-down). |
| **Sticks** says "None found on this machine" | See [No receiver stick on the receiver's USB](reference/every-problem#receiver-no-sdr). |

## Taking a station off

To stop a station reporting, run `sudo cloudwall station leave` on the machine. Then open the station's **Advanced** section on the control board and press **Take it off this wall**, so the wall forgets it too. A station left running after that is refused when it reports.
