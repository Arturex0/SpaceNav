# The ground station Pi

The ground station's computer is a Raspberry Pi 4. It runs its own Wi-Fi network, so your laptop can reach it in the field with no other network around. The radio modem (and later the antenna tracker) plugs into it by USB. The station service on it records everything the modem hears and serves it to the app and the `spacenav` command over the network.

This guide covers the Pi itself: how it's set up, how to connect to it, and how to keep its software up to date. The station service has its own guide, [ground-station-service.md](ground-station-service.md), and the antenna tracker's design and wiring are in [tracker.md](tracker.md).

## At a glance

| | |
|---|---|
| Hardware | Raspberry Pi 4 Model B, 4 GB |
| System | Raspberry Pi OS Lite, 64-bit (Debian 13 "trixie"), no desktop |
| Name | `spacenav-gs` |
| User | `arturex` (SSH key login; `sudo` works without a password) |
| Its Wi-Fi network | **SpaceNav-GS** (WPA2), the Pi is **192.168.4.1** |
| Wi-Fi password | Saved on the Mac that set it up, in `~/.spacenav/ground-station-wifi.txt` |
| Station service | `spacenav-station`, port **8765**, starts at boot ([ground-station-service.md](ground-station-service.md)) |
| Software | `/opt/spacenav/src` (a copy of this repository), installed in `/opt/spacenav/venv`. `spacenav` and `spacenav-station` are on the PATH. |
| Recordings | `/var/lib/spacenav/recordings/` |
| On its USB | The radio modem, and the antenna tracker's motion controller ([tracker.md](tracker.md)) |
| Station GPS | On the serial port: GPS TX → header pin 10 (GPIO15), GPS RX → pin 8 (GPIO14), 9600 baud, `/dev/serial0` |

## Connecting to it

There are two ways in, and both work at the same time:

- **Ethernet**, at home or in the lab: plug the Pi into a router. It gets an address from that network by DHCP (on the bench it has been `172.30.125.248`). This is also how it reaches the internet for updates.
- **Its own Wi-Fi**, anywhere: join **SpaceNav-GS** from your laptop. Your laptop gets an address `192.168.4.x`, and the Pi is always `192.168.4.1`. When the Pi also has Ethernet with internet, the laptop gets internet through it. In the field it doesn't, which is fine.

To see the Wi-Fi password on the Mac that set the Pi up:

```bash
cat ~/.spacenav/ground-station-wifi.txt
```

### SSH

```bash
ssh spacenav-gs
```

This needs these lines in `~/.ssh/config` on your Mac:

```
Host *
    AddKeysToAgent yes
    UseKeychain yes

Host spacenav-gs
    HostName 172.30.125.248
    User arturex
```

The first two lines keep your key's passphrase in the macOS Keychain, so you don't type it every time. **In the field**, on the Pi's Wi-Fi, use the Wi-Fi address instead:

```bash
ssh arturex@192.168.4.1
```

`spacenav-gs.local` also works on networks that allow it (the Pi announces that name with mDNS/Bonjour).

**Logging in from another computer:** SSH only accepts keys, not passwords. Add that computer's public key to `~/.ssh/authorized_keys` on the Pi (`ssh-copy-id` does it), from a computer that already has access.

## Using the radio through the station

Plug the modem into one of the Pi's USB ports. The station service picks it up within a couple of seconds and starts recording. Then, from your laptop:

- **The app:** pick **ground station · 192.168.4.1** in the Device list and press **Connect** ([app.md](app.md#connecting-to-a-ground-station))
- **The command line:** add `--station 192.168.4.1`, e.g. `spacenav monitor --station 192.168.4.1` ([spacenav-cli.md](spacenav-cli.md#through-a-ground-station))

Commands are accepted from the station's own Wi-Fi network. Over Ethernet you can watch, or command through an SSH tunnel ([ground-station-service.md](ground-station-service.md#who-may-send-commands)).

**On the Pi itself**, the `spacenav` tools work through the station too: `spacenav monitor --station localhost`. To use the modem directly instead, stop the service first (`sudo systemctl stop spacenav-station`), since only one program can hold the modem.

SpaceNav boards plugged into the Pi also get fixed names, whichever USB port they're in:

```
/dev/spacenav/modem-link      /dev/spacenav/modem-console
/dev/spacenav/flight-link     /dev/spacenav/flight-console
/dev/spacenav/handheld-link   /dev/spacenav/handheld-console
/dev/spacenav/tracker-link    /dev/spacenav/tracker-console
```

## Flashing boards on the Pi

Boards plugged into the Pi (the tracker, the modem, or a flight computer for testing) are flashed from your Mac. Build first (`cmake --build build`), then:

```bash
tools/gs_flash.sh tracker
```

Use `flight`, `modem` or `handheld` for the others. The script:
- reboots the board into its bootloader over its USB link
- copies the firmware onto the RPI-RP2 drive the Pi sees
- waits for the board to come back

For the modem it pauses the station service meanwhile. A board without SpaceNav firmware needs its BOOTSEL button held while it's plugged in.

## Updating the software on the Pi

The Pi has a copy of this repository, not a git clone. After changing code on your Mac, push it to the Pi with:

```bash
tools/gs_sync.sh
```

This copies the repository to `/opt/spacenav/src` (without build output, virtual environments, git data or flight logs), reinstalls the ground package in `/opt/spacenav/venv`, then runs `ground/deploy/install.sh` as root. That script:
- installs the service, its account and its mDNS announcement
- installs the default settings and fixes the key's permissions, but never overwrites existing settings or the key
- restarts the service, and prints its status and last log lines

Pass a different SSH host as the argument if needed, e.g. `tools/gs_sync.sh arturex@192.168.4.1` in the field.

**No internet needed for code updates.** The station runs straight from the copied code, so the update works from SpaceNav-GS (which has no internet): join it with your Mac, run `tools/gs_sync.sh arturex@192.168.4.1`, then switch back. It prints "code updated … no pip needed". Only when `ground/pyproject.toml` changes (new Python dependencies) does the Pi need internet once, over Ethernet; the script says so if that's the case.

Once the repository is committed and on GitHub, the Pi can use `git clone` and `git pull` instead.

## What was set up, and why

| Change | Why |
|---|---|
| The Wi-Fi network **SpaceNav-GS**: NetworkManager connection `spacenav-ap`. 2.4 GHz, channel 6, WPA2. Starts at boot. The Pi hands out addresses (DHCP). | So a laptop can connect in the field. 2.4 GHz reaches further than 5 GHz. |
| The old Wi-Fi client connection (`preconfigured`, EagleNet) is kept but no longer starts by itself | The Pi's Wi-Fi chip can't easily be an access point and a client at once |
| ModemManager is turned off | It sends phone-modem commands to every new USB serial device, which would interfere with SpaceNav boards |
| USB rule `/etc/udev/rules.d/60-spacenav.rules` | Fixed `/dev/spacenav/...` names. ModemManager is told to leave SpaceNav boards alone even if it's turned back on. |
| Name changed from `raspi` to `spacenav-gs`. `/etc/cloud/cloud.cfg.d/99-spacenav-hostname.cfg` stops cloud-init (the first-boot setup tool) changing it back. | Matches the project |
| System fully updated (kernel 6.18), plus `iw`, `rfkill`, `rsync`, `i2c-tools` | |
| The station service `spacenav-station`. It runs as the no-login account `spacenav` (in the `dialout` group). Settings and key are in `/etc/spacenav/`, data in `/var/lib/spacenav/`. It's announced on the network as `_spacenav._tcp`. | See [ground-station-service.md](ground-station-service.md). `arturex` is in the `spacenav` group, so it can read the recordings. |
| SPI, I2C and the hardware serial port stay enabled in `/boot/firmware/config.txt` | They were on for the earlier Adafruit radio/stepper setup. They're harmless, and may be useful later. |

### The earlier setup

The previous ground-station work was moved, not deleted, to `~/archive/pre-spacenav-2026-11-11/` on the Pi:

- `GroundStation/`: the earlier project (github.com/Arturex0/GroundStation), including an uncommitted change to `RaspberryPI/data_processing.py`
- `PyTmcStepper/`: a copy of the TMC2209 stepper driver library
- `user-python-packages/`: what was in `~/.local/lib/python3.13`: Adafruit Blinka, the RFM9x driver, the TMC2209 package, pyserial, RPi.GPIO and others installed with `pip --user`

`README.txt` in that folder explains how to restore any of it.

## Changing the Wi-Fi setup

All of these run on the Pi (over SSH).

**Change the Wi-Fi password** (8 to 63 characters). Then update `~/.spacenav/ground-station-wifi.txt` on your Mac and rejoin the network:

```bash
sudo nmcli con mod spacenav-ap wifi-sec.psk 'new-password-here'
```

```bash
sudo nmcli con up spacenav-ap
```

**Change the channel**, if channel 6 is crowded where you are (1, 6 and 11 don't overlap):

```bash
sudo nmcli con mod spacenav-ap 802-11-wireless.channel 11
```

```bash
sudo nmcli con up spacenav-ap
```

**Use the Wi-Fi as a normal client again** (to join EagleNet instead of running the access point):

```bash
sudo nmcli con up preconfigured
```

That lasts until the next reboot, when the access point starts again. To go back right away: `sudo nmcli con up spacenav-ap`.

## Things to know

- **The Pi has no clock battery.** Without internet it can't set its clock, and starts from roughly when it was last shut down. The station service sets it from its GPS, or from the app when a laptop on the station's Wi-Fi connects ([ground-station-service.md](ground-station-service.md#the-clock)). Until then, timestamps it records can be wrong.
- **Shut it down properly** when you can (`sudo poweroff`, then wait for the green light to stop flashing). Pulling the power during a write can corrupt the SD card.
- **Locked out?** Plug in Ethernet, or a keyboard and screen, and log in as `arturex`. The access point never affects Ethernet.

## Troubleshooting

| Problem | What to do |
|---|---|
| SpaceNav-GS doesn't appear on your laptop | Give the Pi a minute after power-up. Over Ethernet, check `nmcli con show --active` lists `spacenav-ap`. If not, run `sudo nmcli con up spacenav-ap` and read its error. |
| Joined the network, but `ssh arturex@192.168.4.1` times out | Check the laptop got a `192.168.4.x` address. Some laptops stay on a remembered network instead. |
| `Permission denied (publickey)` | The key isn't loaded: run `ssh-add --apple-use-keychain ~/.ssh/id_ed25519`. Or this computer's key was never added to the Pi. |
| `spacenav ports` on the Pi shows nothing | Check `lsusb` lists the board (vendor `cafe`). Try another cable. Check `ls -l /dev/spacenav/`. |
