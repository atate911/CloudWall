# Feeding CloudWall from your own ADS-B receiver

Connects a home receiver (Raspberry Pi with adsb.im / readsb) to CloudWall on a VPS **without
opening any ports at home**. The Pi dials out over SSH and keeps a reverse forward open: the VPS's
`127.0.0.1:18080` leads to the Pi's `127.0.0.1:8080` (tar1090), so CloudWall reads
`http://127.0.0.1:18080/data/aircraft.json`.

```
 Pi (home, behind NAT)                         VPS
  adsb-tunnel.service (user adsbtunnel) ──ssh──▶ sshd :22, account adsbtunnel
  tar1090 127.0.0.1:8080 ◀──── forwarded ─────── 127.0.0.1:18080 ◀── CloudWall
```

| Concern | Handling |
|---|---|
| Ports | None opened at home; none new on the VPS (18080 is on 127.0.0.1 only). |
| Pi key stolen | No shell, no commands, no connections into the VPS; may listen only on `127.0.0.1:18080` (key options, section 3). |
| VPS compromised | Exposes only tar1090's map: not adsb.im's setup page, SSH, or other home devices. |
| Fake VPS | The Pi pins the VPS host key; a change is refused. |
| Privileges | Runs as system user `adsbtunnel`, no login shell. |
| Outages | Reconnects every 15 s; meanwhile CloudWall uses the public feeds. |

## 1. What runs where

**Pi** (nothing in adsb.im changed):

| Thing | Location |
|---|---|
| User `adsbtunnel` | system account, home `/var/lib/adsbtunnel`, no shell |
| Key pair | `/etc/adsb-tunnel/id_ed25519` (600) and `.pub`; never copy the private key |
| Pinned VPS host keys | `/etc/adsb-tunnel/known_hosts` |
| Settings note | `/etc/adsb-tunnel/tunnel.conf` (the unit holds the live values) |
| Service | `/etc/systemd/system/adsb-tunnel.service` |

The service runs:
```
/usr/bin/ssh -F /dev/null -N -i /etc/adsb-tunnel/id_ed25519 -p 22 \
  -o BatchMode=yes -o IdentitiesOnly=yes \
  -o UserKnownHostsFile=/etc/adsb-tunnel/known_hosts -o StrictHostKeyChecking=yes \
  -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
  -o ExitOnForwardFailure=yes -o ConnectTimeout=15 \
  -R 127.0.0.1:18080:127.0.0.1:8080 adsbtunnel@VPS_HOST
```
`-F /dev/null` ignores `/etc/ssh/ssh_config` (some adsb.im images ship `IPQoS 0x00`, which newer
OpenSSH rejects). `ServerAlive…` notices a dead link in ~90 s; `ExitOnForwardFailure` exits (and
systemd retries) if the forward is refused.

**VPS** (no new ports, `sshd_config` untouched):

| Thing | Location |
|---|---|
| Account `adsbtunnel` | system account, home `/var/lib/adsbtunnel`, no shell, no password |
| Authorised key | `/var/lib/adsbtunnel/.ssh/authorized_keys`, with restrictions (section 3) |
| CloudWall | `[source] urls`: the tunnel first, public feeds after |

## 2. Setting it up

Two terminals: **check the prompt before every command**. `pi-tunnel.sh` runs only on the Pi,
`vps-tunnel.sh` only on the VPS; both stop on the wrong machine. Each step prints the next command,
labelled with its machine: copy from there (`…` below differs for you). You need the VPS's
**public** address (what you `ssh` to from home; its own hostname such as `ubuntu` won't resolve
from home); step 2 prints it.

**Step 1, Pi: get the script, make the key**
```bash
curl -fsSLO https://raw.githubusercontent.com/atate911/CloudWall/main/deploy/feed-tunnel/pi-tunnel.sh
sudo bash pi-tunnel.sh keygen
```
Prints the step-2 command with the Pi's public key. GitHub caches downloads up to 5 min.

**Step 2, VPS: authorise the key** (in your CloudWall folder, after `git pull`)
```bash
sudo bash deploy/feed-tunnel/vps-tunnel.sh setup "ssh-ed25519 AAAA…your Pi's key…  adsb-tunnel@yourpi"
```
Paste the whole line from step 1. Creates the account, installs the restricted key, checks sshd
for anything blocking forwarding, prints the host key fingerprint and the step-3 command. Refuses
the example key and a key made on the VPS itself.

**Step 3, Pi: verify, test, start**
```bash
sudo bash pi-tunnel.sh install VPS_PUBLIC_ADDRESS --fingerprint SHA256:…
```
`--port N` if SSH isn't on 22. Checks the local feed and DNS, compares the host key, makes an
8-second test connection (explaining any failure), then installs and starts the service. Without
`--fingerprint` it shows the keys to compare.

**Step 4, VPS: check data arrives**
```bash
bash deploy/feed-tunnel/vps-tunnel.sh test
```
Expect e.g. `[OK] 27 aircraft, 26 with positions, data 0s old`.

**Step 5, VPS: point CloudWall at it.** Control board (`/admin`) → **Feeds**: add
`http://127.0.0.1:18080/data/aircraft.json` first, combined with the public feeds; restart when
asked. Result:
```toml
[source]
urls = [
  "http://127.0.0.1:18080/data/aircraft.json",
  "https://opendata.adsb.fi/api/v3/lat/{lat}/lon/{lon}/dist/{radius}",
  "https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}",
]
merge = true
```
`cloudwall doctor` then checks the receiver through the tunnel; the running server watches that it
is up and believable (not frozen, deaf or lagging). CloudWall filters to `radius_nm` itself.

**`merge = true`:** every update asks the receiver (first URL) and the public feeds (the rest still
fail over in order); every aircraft either sees is shown; where both see one, the fresher position
wins and missing details are filled from the other; positions are moved along track to the update
time using `seen_pos` (max 15 s, not on the ground) so nothing jumps backwards; positions over a
minute old are dropped; either source down, the other carries on (the feed name on screen shows
which answered, e.g. `127.0.0.1 + opendata.adsb.fi`). Without it the list is only a failover order.

## 3. The key's restrictions

In the VPS's `/var/lib/adsbtunnel/.ssh/authorized_keys`:
```
restrict,port-forwarding,permitlisten="127.0.0.1:18080",permitopen="127.0.0.1:9" ssh-ed25519 AAAA… adsb-tunnel@yourpi
```
| Option | Effect |
|---|---|
| `restrict` | No shell, terminal, agent/X11 or port forwarding. |
| `port-forwarding` | Re-enables forwarding so the next options can limit it. |
| `permitlisten="127.0.0.1:18080"` | The only remote listen allowed, loopback only (OpenSSH 7.8+). |
| `permitopen="127.0.0.1:9"` | `-L` from the Pi only to unused port 9, so the key can't reach VPS localhost services. |

The account's shell is `nologin` too.

## 4. Checking it

| Where | Command | Expect |
|---|---|---|
| Pi | `sudo bash pi-tunnel.sh status` | "service is running", log without errors |
| Pi | `journalctl -u adsb-tunnel -f` | Quiet when healthy |
| VPS | `bash deploy/feed-tunnel/vps-tunnel.sh status` | Account exists, 18080 listening, aircraft count |
| VPS | `curl -s http://127.0.0.1:18080/data/receiver.json` | Receiver details (`lat`, `lon`, `version`) |
| VPS | `journalctl -u cloudwall -n 30` | Feed messages; feed name on screen shows `127.0.0.1` |

## 5. Changing things

| Change | Do |
|---|---|
| VPS address or SSH port changed | Pi: `sudo bash pi-tunnel.sh install NEW_HOST [--port N] --fingerprint …` (fingerprint from rerunning `setup` with the same key, or `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the VPS). Key unchanged. |
| New or reinstalled VPS | Host key changes (Pi refuses, correctly): steps 2–5 on the new VPS, step 3 on the Pi. |
| Pi re-flashed or replaced | Steps 1–3; `setup` replaces the old key (backing up `authorized_keys`). |
| Port other than 18080 | Same `--remote-port N` to `vps-tunnel.sh setup` and `pi-tunnel.sh install`; update the URL on the Feeds page. |
| Rotate the key | Pi: `sudo rm /etc/adsb-tunnel/id_ed25519*`, `sudo bash pi-tunnel.sh keygen`; step 2 with the new key; `sudo bash pi-tunnel.sh restart`. |
| Receiver only, public as backup | `merge = false` in `[source]`; restart CloudWall. |
| Public only, receiver as backup | `merge = false`, tunnel URL below the public feeds (with `merge = true` the receiver must be first). |
| Also carry Coverage3D or the station (a joined station needs no tunnel; this is for reaching it through one) | `--coverage` (VPS 18090 → Pi 8090) and/or `--station` (18095 → 8095) on both: `sudo bash deploy/feed-tunnel/vps-tunnel.sh setup "<the Pi's key>" --coverage --station` first, then `sudo bash pi-tunnel.sh install VPS_HOST --coverage --station`. |
| Forward another Pi port by hand | Add `-R 127.0.0.1:18100:127.0.0.1:8100` to the unit's `ExecStart` and `permitlisten="127.0.0.1:18100"` to the key's options; `sudo systemctl daemon-reload && sudo systemctl restart adsb-tunnel`. |

## 6. Removing it

1. Feeds page: remove the receiver.
2. VPS: `sudo bash deploy/feed-tunnel/vps-tunnel.sh remove` (account and key).
3. Pi: `sudo bash pi-tunnel.sh uninstall --purge` (service, key, settings, user).

Pause instead: Pi `sudo systemctl disable --now adsb-tunnel` (CloudWall falls back to public feeds);
resume with `sudo systemctl enable --now adsb-tunnel`.

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| keygen: "doesn't look like the ADS-B receiver", or `setup` refuses a key ending `adsb-tunnel@<VPS name>` | `pi-tunnel.sh keygen` run on the VPS | VPS: `sudo bash deploy/feed-tunnel/pi-tunnel.sh uninstall --purge` (keeps the VPS's own `adsbtunnel` account); then step 1 on the Pi |
| setup: "that's the example from the instructions, not a real key" | Example key pasted | Paste the whole line step 1 printed |
| install: "this Pi can't look up 'ubuntu'" | VPS's own hostname used | Use the public IP or domain that `setup` printed |
| `pi-tunnel.sh: No such file or directory`, or "not a receiver" | Step-3 line run on the VPS | Run it on the Pi; each "NEXT:" line names the machine |
| `Bad IPQoS value` / `terminating, 1 bad configuration options` | Old `pi-tunnel.sh` reading a bad `/etc/ssh/ssh_config` line | Download `pi-tunnel.sh` again and rerun `install`. To fix other ssh commands: `sudo sed -i.bak 's/^\(\s*IPQoS\s.*\)/# \1/' /etc/ssh/ssh_config` |
| `Host key verification failed` (Pi log) | VPS host key changed, or wrong host | Confirm the new fingerprint on the VPS; rerun `pi-tunnel.sh install … --fingerprint …` |
| `Permission denied (publickey)` | Key not authorised, wrong account, or `AllowUsers`/`AllowGroups` | Rerun `deploy/feed-tunnel/vps-tunnel.sh setup "<key>"`, read its warnings; `sudo tail /var/log/auth.log` on the VPS |
| `remote port forwarding failed for listen port 18080` (or 18090, 18095) | Running tunnel holds it (old `pi-tunnel.sh`); `setup` lacked `--coverage`/`--station`; `--remote-port` mismatch; dead session holding it | Current `pi-tunnel.sh` and rerun install; rerun `vps-tunnel.sh setup` with install's flags; same `--remote-port` everywhere; `sudo ss -tlnp \| grep 180` on the VPS |
| `Connection timed out` / `No route to host` / "no SSH answer" | VPS down, wrong host/port, or a firewall (server or provider panel, e.g. IONOS Cloud Panel → Network → Firewall Policies) | `ssh -p PORT you@VPS_HOST` from home; allow TCP 22 (or your port) from your home IP |
| `test` on the VPS: nothing on 18080 | Tunnel not connected | `sudo bash pi-tunnel.sh status` on the Pi |
| `test` works, data stale | Pi decoder stopped | `sudo docker ps` on the Pi; the adsb.im page |
| CloudWall still shows only `opendata.adsb.fi` | URL not added, not restarted, or tunnel down | Feeds page; `bash deploy/feed-tunnel/vps-tunnel.sh test`; `journalctl -u cloudwall` |
| Fewer aircraft than expected, feed name only `127.0.0.1` | `merge = true` missing, or public feed not answering | `[source]` in `config.toml`; `journalctl -u cloudwall` |

## 8. By hand (what the scripts do)

**Pi:**
```bash
sudo useradd --system --create-home --home-dir /var/lib/adsbtunnel --shell /usr/sbin/nologin adsbtunnel
sudo install -d -m 750 -o root -g adsbtunnel /etc/adsb-tunnel
sudo ssh-keygen -t ed25519 -N "" -C "adsb-tunnel@$(hostname)" -f /etc/adsb-tunnel/id_ed25519
sudo chown adsbtunnel: /etc/adsb-tunnel/id_ed25519*
ssh-keyscan -p 22 VPS_HOST | sudo tee /etc/adsb-tunnel/known_hosts     # then compare: ssh-keygen -lf /etc/adsb-tunnel/known_hosts
```
Then `/etc/systemd/system/adsb-tunnel.service` with `User=adsbtunnel`, the `ExecStart` from
section 1, `Restart=always`, `RestartSec=15`; `sudo systemctl enable --now adsb-tunnel`.

**VPS:**
```bash
sudo useradd --system --create-home --home-dir /var/lib/adsbtunnel --shell /usr/sbin/nologin adsbtunnel
sudo usermod -p '*' adsbtunnel
sudo install -d -m 700 -o adsbtunnel -g adsbtunnel /var/lib/adsbtunnel/.ssh
# the line from section 3 in /var/lib/adsbtunnel/.ssh/authorized_keys, owned by adsbtunnel, mode 600
```
Then the URL first in `[source] urls` with `merge = true`, and `sudo systemctl restart cloudwall`.
