# SBC: `radxa-cubie-a7z` — Radxa Cubie A7Z (Allwinner A733)

**Status: display verified on a real screen; frame hardware not wired yet.**
Profile: `profiles/sbc/radxa-cubie-a7z.yaml` · Code: `app/hal/sbc_radxa.py` · Display profile used: `profiles/display/generic-monitor.yaml`

Brought up on 2026-12-06 with Radxa's minimal **Debian 13 (trixie) CLI** image
and a 2560x1080 monitor on the board's DisplayPort output (USB-C). `setup.sh`
runs clean on it, and the viewer shows the start-up screen, photos, video
covers and the slideshow on the monitor, started by `amonavision.service` at
boot like on the Pi. Buttons, microphone, fan and hardware video decoding are
still to do (see the end of this page).

| Item | Value | Status |
|---|---|---|
| Board model (`/proc/device-tree/model`) | `Radxa Cubie A7Z` | verified |
| Device-tree compatible | `radxa,cubie-a7z radxa,a733 allwinner,sun60i-a733` | verified |
| CPU / RAM | 8 cores, **896 MB RAM** | verified |
| Boot | U-Boot/extlinux (`/boot/extlinux`, `uEnv.txt`) — no `config.txt` | verified |
| Display driver / card | `sunxi-drm`, `/dev/dri/card0` | verified |
| Connector used | `DP-1` (USB-C DisplayPort); `HDMI-A-1` present, not tested | verified |
| GPU | PowerVR (`pvrsrvkm`) — **not used**: software rendering (Mesa llvmpipe) | verified |
| Python wheels (pygame-ce, ffpyplayer, opencv, numpy…) | all aarch64/cp313 wheels, nothing compiles | verified |

## Setting a board up from scratch

1. **Flash the CLI image, not the desktop one.** The KDE desktop image leaves
   ~20 MB free out of 896 MB and the board thrashes swap (load 13, SSH
   unusable). Use Radxa's Debian 13 CLI image for the Cubie A7Z.
2. **Network without a screen.** On the first boot the board needs a network.
   Either plug Ethernet, log in on the console and run
   `sudo nmcli dev wifi connect "<SSID>" password "<PSK>"`, or write a
   NetworkManager profile before the first boot: mount the SD card's `rootfs`
   partition (ext4: a Linux machine, Windows can't) and create
   `etc/NetworkManager/system-connections/<name>.nmconnection`
   (`[connection] type=wifi autoconnect=true`, `[wifi] ssid=…`,
   `[wifi-security] key-mgmt=wpa-psk psk=…`, a `uuid=` from
   `/proc/sys/kernel/random/uuid`), owned by root, mode `600`. An SSH key can
   go into `home/radxa/.ssh/authorized_keys` (uid/gid 1000, mode `600`) the
   same way. The minimal image has no console keyboard tools (`kbd`), so a
   non-US layout can't be set before `apt install kbd console-setup`.
3. **Log in** as `radxa` (default password `radxa` — change it with `passwd`).
4. **Get the code from GitHub** (the image has no `git`; the repository is
   public):
   ```bash
   mkdir -p ~/AmonaVision
   curl -L https://codeload.github.com/jonalus-hub/amonavision-frame/tar.gz/refs/heads/develop \
     | tar -xz --strip-components=1 -C ~/AmonaVision
   ```
5. **Pick the hardware** in `~/AmonaVision/device.conf`:
   ```ini
   [device]
   sbc = radxa-cubie-a7z
   display = generic-monitor
   net = wifi
   fan = none
   ```
6. **Secrets**: copy `.env.example` to `.env` and fill in the Telegram bot
   token, chat ids, `WEB_PASSWORD` and `SAMBA_PASSWORD`. Without `.env` the
   viewer still runs; the bot and the dashboard don't.
7. **Provision**: `sudo bash ~/AmonaVision/setup.sh` (about 6 min the first
   time). It recognises the board (`Board: Radxa Cubie A7Z (platform=radxa,
   id=radxa-cubie-a7z, rpi=0)` in the banner) and skips every Raspberry Pi
   firmware step (config.txt, cmdline.txt, overlays, boot splash, panel EDID).
   Without `--tailscale-key` the board is reachable on the LAN only, which is
   fine: the liveness watchdog leaves a Tailscale that was never linked alone
   (until 2026-12-06 it rebooted such a frame every 2 h).
8. **Reboot** (`sudo reboot`). `amonavision.service` starts the frame on the
   monitor.

**Updating later**: run the same `curl … | tar -xz` over the existing folder
(it replaces the project files and keeps `venv/`, `app/db/`, `app/media/`,
`device.conf` and `.env`), then `sync` before anyone unplugs the board, and
`sudo systemctl restart amonavision`. Re-run `setup.sh` when it changed.

## What is different from the Pi, and why

**The vendor GL driver can't drive this display.** The image ships the PowerVR
driver's `libEGL`/`libgbm` in `/usr/local/lib`, ahead of Mesa's. With them,
SDL fails at start-up: `Can't window GBM/EGL surfaces on window creation`. The
profile's `viewer_env` makes `launch.sh` load Mesa's EGL/GBM instead and render
in software:

```yaml
viewer_env:
  LD_LIBRARY_PATH: /usr/lib/aarch64-linux-gnu
  __EGL_VENDOR_LIBRARY_FILENAMES: /usr/share/glvnd/egl_vendor.d/50_mesa.json
  LIBGL_ALWAYS_SOFTWARE: "1"
  GALLIUM_DRIVER: llvmpipe
```

**A console held the screen.** The image runs `kmscon` (a KMS terminal) on
tty1 as its `autovt@`/getty. It is the DRM master of the display, so every page
flip of the viewer fails with `Could not queue pageflip: -13` and the screen
never changes. `setup.sh` (Step 9a) disables and masks `kmsconvt@tty1.service`
and `getty@tty1.service`; SSH, and the consoles on Ctrl+Alt+F2 and up, still
work.

**DisplayPort, not HDMI.** The monitor is on `DP-1`. `generic-monitor` leaves
the connector unset on purpose: `hdmi_connector: auto` only scans HDMI ports
and would make `launch.sh` wait 20 s at every start. The DRM card is found by
the HAL (the card that has connectors, `card0` here), not the Pi's fixed `1`.

**Generic audio/video values.** `sbc_radxa.py` uses SDL mixer defaults (48 kHz,
4096-sample buffer) and software H.264 decoding (libavcodec) where the profile
has no tuned value. Thermal, fan, watchdog and buttons are not implemented
(buttons report "unavailable" and the frame runs without them).

**Packages.** `python3-lgpio` isn't in this image's repositories; `setup.sh`
installs such optional packages one by one and skips what's missing.

## Checking the real screen remotely

`ffmpeg` can read what is being scanned out to the monitor (run as root while
the frame runs; the picture is the monitor's resolution):

```bash
sudo ffmpeg -y -device /dev/dri/card0 -f kmsgrab -i - -frames:v 1 \
     -vf 'hwdownload,format=bgr0' /tmp/screen.png
```

## Not done yet

| Item | Status |
|---|---|
| Buttons: header pins, gpiochip lines, GPIO library on sun60i | TODO |
| Microphone (USB or I2S) and recording | TODO |
| Audio out: PipeWire sink of the DP/HDMI port (`hdmi_sink_pattern`) | TODO — at start-up `launch.sh` can't find the Pi's sink name and restarts WirePlumber twice |
| Video playback speed in software; hardware H.264 decoder | TODO — only covers seen so far (playing needs a button) |
| Hardware GL with the PowerVR driver instead of llvmpipe | TODO |
| Thermal zone, fan, watchdog, USB power switching | TODO |
| `HDMI-A-1` output | not tested |
