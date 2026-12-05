# Wi-Fi set-up hotspot

A frame that has no network (new home, new router, changed Wi-Fi password) can
be set up from a phone, with no keyboard, SSH or SD card involved. The frame
opens its own Wi-Fi network with a set-up page for:

- the **Wi-Fi network** it should join (picked from a scan, or typed in),
- the **Wi-Fi country** (which channels are allowed),
- the **Telegram bot**: token, family group ID, admin chat ID,
- **Tailscale**: auth key and machine name,
- the **dashboard password** (`WEB_PASSWORD`).

Credits: the idea and the flow come from
[maker-community/PiWiFiAP](https://github.com/maker-community/PiWiFiAP) (MIT License,
© 2025 GreenShade Zhang). PiWiFiAP is a .NET app; this is a Python
re-implementation for AmonaVision, with no code copied.

## When it opens

| How | What happens |
|---|---|
| **No uplink for 3 min** (no Wi-Fi, no Ethernet, no modem) | Hotspot opens. The slideshow goes on, with a small card in the bottom-right corner showing the hotspot name, its password and a small QR code. Every 5 min, when nobody is connected to the hotspot, the frame drops it and tries its saved networks, in case the router had only restarted. It goes back to normal as soon as one works. |
| **Previous + next held together for 10 s** | Hotspot opens and the screen shows a full-screen card: a large QR code, the name, the password and the page address. The other buttons are ignored while it is shown. Holding the same two buttons 10 s again leaves set-up. After 20 min with nobody connected it closes by itself. |

"No uplink" means no network connection at all. A router whose internet is
down is no reason to open the hotspot.

## Using it

1. Scan the QR code on the frame with the phone's camera: it offers to join
   `AmonaVision-xxxx-yyyy` (xxxx: the last 4 hex digits of the frame's Wi-Fi MAC;
   yyyy: new each time the set-up opens). Or join it by hand with the password shown
   on the screen. A new random password is made each time the set-up opens, and the
   new name with it: a phone that joined an earlier time keeps that network saved
   with the old password, and under the same name it wouldn't join the new one.
   The hotspot uses channel 1, 6 or 11 (the quietest), which every phone sees.
2. The phone shows its "sign in to network" prompt and opens the set-up page. If it
   doesn't, open `http://10.42.0.1/`.
3. Choose the Wi-Fi network, type its password, **Save and connect**. The hotspot
   goes away while the frame tries:
   - it joins → back to the slideshow, with "Connected to <network>" on the
     screen for a few seconds (also when set-up is left another way: the
     network it is on, or "Not connected to any Wi-Fi");
   - wrong password / out of range → that network is forgotten again, and the
     hotspot comes back within a minute with the **same** password. Join it
     again; the page shows the error.
4. Bot settings and the dashboard password are written to `.env`, and the frame
   restarts (a few seconds). Empty fields keep their current value. Secrets that
   are already set are never shown, only "set" / "not set".
5. Tailscale: if the frame has no internet at that moment (the usual case on the
   hotspot), the key is kept (root-only, `/var/lib/amonavision-netsetup/`) and
   applied once, as soon as the frame is online. It runs
   `tailscale up --reset --authkey=… --hostname=… --ssh --accept-dns=false`, the
   same flags as `setup.sh`.

The page is in Spanish, English or German, following the phone's language.

## How it is built

```
viewer (app user) ──┐  requests/<id>.json            ┌──> nmcli / iw / tailscale / systemctl
set-up page (app) ──┼──────────────────────────────> │  amonavision-netsetup (root)
                    └── state.json, results/ <────── │  app/netsetup/daemon.py
```

| Piece | What |
|---|---|
| `app/netsetup/daemon.py` + `amonavision-netsetup.service` | Root, system python3, standard library only. Watches the uplink, runs the hotspot (`ipv4.method shared` on `10.42.0.1/24`, WPA2, PMF off for phones that won't join a Pi otherwise), applies Wi-Fi / country / Tailscale, restarts the app. |
| `app/netsetup/net.py` | `nmcli`, `iw`, `tailscale` as argument lists, never through a shell. An SSID or password with quotes or `;` is just data. |
| `app/netsetup/common.py` | `/run/amonavision-netsetup/`: `state.json` (daemon → others), `requests/` (others → daemon, group-writable), `results/`. Every request is validated again by the daemon before it acts. |
| `web/setup_portal.py` + `amonavision-setup-portal.service` | The page, as the app user, on port 80 with only `CAP_NET_BIND_SERVICE`. Not enabled at boot: the daemon starts it with the hotspot. Any other URL redirects to it (captive portal); CSRF token per session; no external files. |
| `config/networkmanager/amonavision-captive.conf` | NetworkManager's dnsmasq answers every name with `10.42.0.1` on the hotspot, so phones open the page by themselves. |
| `app/netsetup/screen.py` | What the frame's screen shows (QR code via `segno`, pure Python). |
| `tools/bot-watchdog.sh` | Stands down while set-up is active, so there is no Wi-Fi re-activation, restart or reboot escalation mid-set-up. |

Logs: `journalctl -u amonavision-netsetup -u amonavision-setup-portal`.
Current state: `sudo cat /run/amonavision-netsetup/state.json`.

## Testing on the canary

Install with `setup.sh`, or by hand: copy the code, install the two units with
`install_unit` and the captive config, `sudo apt install iw dnsmasq-base`,
`venv/bin/pip install segno`, then `sudo systemctl enable --now amonavision-netsetup`.

1. **Manual open:** hold previous + next 10 s → full-screen card. The phone joins
   by QR code and the "sign in" page opens. Hold again 10 s → back to the slideshow.
2. **Wrong Wi-Fi password** → hotspot back within ~1 min, same password, error
   on the page. `nmcli connection show` does not keep the bad network.
3. **Right Wi-Fi password** → frame joins, hotspot gone, slideshow back.
4. **Router off for 4 min** → corner card. Router back on → within 5 min the frame
   rejoins by itself, unless a phone is connected to the hotspot.
5. **Bot settings / dashboard password** → `.env` updated in place (other keys,
   comments and `0600` kept), the frame and the dashboard restart, and the new
   password works on `:8080`.
6. **Tailscale key while on the hotspot** → "pending". After the frame rejoins
   its Wi-Fi it shows up in the tailnet with that name.
7. **Wi-Fi country** → `iw reg get` shows it; `cmdline.txt` has
   `cfg80211.ieee80211_regdom=XX` (backup `cmdline.txt.bak-netsetup`).
8. **Watchdog:** while the hotspot is up, `journalctl -t amonavision-watchdog`
   shows no actions.
9. **Phones:** at least one Android and one iPhone. Check that both join, the
   sign-in prompt appears, and the page is readable.

Not verified without the hardware: whether the Pi's `brcmfmac` hotspot settings
(band `bg`, WPA2-CCMP, PMF off) suit every phone; how long it takes to switch
between hotspot and client mode; the captive prompt on each phone OS.
