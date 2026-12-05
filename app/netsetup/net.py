"""NetworkManager (nmcli), iw and tailscale, for the set-up daemon (runs as root).

Every command is an argument list run without a shell, so an SSID or password
with quotes, spaces or `;` is just data. (PiWiFiAP, which this is ported from,
built "sudo nmcli ..." strings by hand.)
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Callable

from .common import HOTSPOT_CON, HOTSPOT_IP, WIFI_CON_PREFIX

Runner = Callable[[list, float], tuple]     # (argv, timeout) -> (returncode, stdout, stderr)

UPLINK_TYPES = ("802-11-wireless", "802-3-ethernet", "gsm", "cdma", "bluetooth")
# The non-overlapping 2.4 GHz channels; every device scans these (on a tie: 6 first)
HOTSPOT_CHANNELS = (6, 1, 11)


def run_command(argv: list, timeout: float = 30.0) -> tuple:
    try:
        # errors="replace": a neighbour's SSID needn't be valid UTF-8, and a decode
        # error here would stop the scan, and with it the hotspot, for good
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"{argv[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{argv[0]}: timed out after {timeout:g} s"
    except OSError as e:
        return 126, "", f"{argv[0]}: {e}"


def split_terse(line: str) -> list[str]:
    """One line of `nmcli -t` output: fields split on ':' that isn't escaped as '\\:'."""
    fields, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


def wifi_con_name(ssid: str) -> str:
    """A NetworkManager connection name for an SSID: readable, unique, no odd characters."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", ssid).strip("-")[:20] or "net"
    return f"{WIFI_CON_PREFIX}{slug}-{hashlib.sha1(ssid.encode()).hexdigest()[:6]}"


class Net:
    def __init__(self, run: Runner = run_command, iface: str = "wlan0",
                 sys_net: Path = Path("/sys/class/net")):
        self.run = run
        self.iface = iface
        self.sys_net = sys_net
        self.channel_use: list[tuple[int, int]] = []   # (channel, signal) from the last scan

    def _nmcli(self, *args, timeout: float = 30.0) -> tuple:
        return self.run(["nmcli", *args], timeout)

    # --- what is up -----------------------------------------------------------
    def active_connections(self) -> list[dict]:
        rc, out, _ = self._nmcli("-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active")
        if rc != 0:
            return []
        rows = []
        for line in out.splitlines():
            f = split_terse(line)
            if len(f) >= 3:
                rows.append({"name": f[0], "type": f[1], "device": f[2]})
        return rows

    def online(self) -> bool:
        """An uplink is up: Wi-Fi (not our hotspot), Ethernet or a modem.

        Deliberately "connected to a network", not "internet works": a router
        whose internet is down is no reason to turn the frame into a hotspot.
        """
        return any(c["type"] in UPLINK_TYPES and c["name"] != HOTSPOT_CON and c["device"]
                   for c in self.active_connections())

    def hotspot_active(self) -> bool:
        return any(c["name"] == HOTSPOT_CON for c in self.active_connections())

    def wifi_mac(self) -> str | None:
        try:
            return (self.sys_net / self.iface / "address").read_text().strip()
        except OSError:
            return None

    def stations(self) -> int:
        """Phones connected to the hotspot right now."""
        rc, out, _ = self.run(["iw", "dev", self.iface, "station", "dump"], 10)
        return sum(1 for line in out.splitlines() if line.startswith("Station")) if rc == 0 else 0

    # --- Wi-Fi networks ---------------------------------------------------------
    def scan(self) -> list[dict]:
        """Networks in range, strongest first, one entry per SSID."""
        rc, out, _ = self._nmcli("-t", "-f", "SSID,SIGNAL,SECURITY,CHAN", "device", "wifi", "list",
                                 "ifname", self.iface, "--rescan", "yes", timeout=30)
        self.channel_use = []
        if rc != 0:
            return []
        best: dict[str, dict] = {}
        for line in out.splitlines():
            f = split_terse(line)
            if len(f) < 3:
                continue
            try:
                signal = int(f[1])
            except ValueError:
                signal = 0
            if len(f) >= 4 and f[3].isdigit():
                self.channel_use.append((int(f[3]), signal))     # hidden networks count too
            if not f[0]:
                continue
            entry = {"ssid": f[0], "signal": signal, "secure": f[2] not in ("", "--")}
            if f[0] not in best or signal > best[f[0]]["signal"]:
                best[f[0]] = entry
        return sorted(best.values(), key=lambda e: -e["signal"])

    def quiet_channel(self) -> int:
        """The hotspot's channel: 1, 6 or 11, whichever has the least Wi-Fi around it in
        the last scan (6 on a tie). Left to itself, NetworkManager picked 13 on
        AmonaVision3; that is legal in Europe, but many phones and laptops (set for the
        US, older ones) never look there."""
        def load(c: int) -> int:
            return sum(max(sig, 1) for ch, sig in self.channel_use if ch <= 14 and abs(ch - c) <= 4)
        return min(HOTSPOT_CHANNELS, key=load)

    def saved_wifi(self) -> list[dict]:
        """Wi-Fi networks NetworkManager knows (not the hotspot)."""
        rc, out, _ = self._nmcli("-t", "-f", "NAME,TYPE", "connection", "show")
        if rc != 0:
            return []
        nets = []
        for line in out.splitlines():
            f = split_terse(line)
            if len(f) < 2 or f[1] != "802-11-wireless" or f[0] == HOTSPOT_CON:
                continue
            rc2, ssid, _ = self._nmcli("-g", "802-11-wireless.ssid", "connection", "show", f[0])
            nets.append({"name": f[0], "ssid": ssid.strip() if rc2 == 0 else ""})
        return nets

    def current_ssid(self) -> str | None:
        """The Wi-Fi network the frame is on (not its own hotspot), or None."""
        for c in self.active_connections():
            if c["type"] == "802-11-wireless" and c["name"] != HOTSPOT_CON and c["device"]:
                rc, ssid, _ = self._nmcli("-g", "802-11-wireless.ssid", "connection", "show", c["name"])
                if rc == 0 and ssid.strip():
                    return ssid.strip()
        return None

    def add_wifi(self, ssid: str, password: str, hidden: bool = False) -> tuple[bool, str]:
        """Save a Wi-Fi network (replacing one the portal saved before for the same SSID).

        hidden: the network wasn't in the scan (typed by hand) — NetworkManager only
        finds a network that doesn't broadcast its name if it probes for it."""
        name = wifi_con_name(ssid)
        self._nmcli("connection", "delete", name)
        args = ["connection", "add", "type", "wifi", "ifname", self.iface, "con-name", name,
                "ssid", ssid, "connection.autoconnect", "yes",
                "connection.autoconnect-priority", "20", "802-11-wireless.powersave", "2"]
        if hidden:
            args += ["802-11-wireless.hidden", "yes"]
        if password:
            args += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password]
        rc, _, err = self._nmcli(*args)
        return rc == 0, name if rc == 0 else err.strip()

    def delete_connection(self, name: str) -> None:
        self._nmcli("connection", "delete", name)

    def connect(self, name: str, wait: int = 45) -> bool:
        rc, _, _ = self._nmcli("--wait", str(wait), "connection", "up", name, timeout=wait + 15)
        return rc == 0

    def connect_any(self, wait: int = 45) -> bool:
        """Let NetworkManager join whichever saved network is in range."""
        self._nmcli("device", "set", self.iface, "autoconnect", "yes")
        rc, _, _ = self._nmcli("--wait", str(wait), "device", "connect", self.iface, timeout=wait + 15)
        return rc == 0 and self.online()

    # --- the hotspot ------------------------------------------------------------
    def start_hotspot(self, ssid: str, password: str, channel: int | None = None) -> tuple[bool, str]:
        self._nmcli("radio", "wifi", "on")         # someone may have switched Wi-Fi off
        self._nmcli("connection", "delete", HOTSPOT_CON)
        rc, _, err = self._nmcli(
            "connection", "add", "type", "wifi", "ifname", self.iface, "con-name", HOTSPOT_CON,
            "ssid", ssid, "autoconnect", "no",
            "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
            *(("802-11-wireless.channel", str(channel)) if channel else ()),
            "ipv4.method", "shared", "ipv4.addresses", f"{HOTSPOT_IP}/24", "ipv6.method", "disabled",
            "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password,
            "wifi-sec.proto", "rsn", "wifi-sec.pairwise", "ccmp", "wifi-sec.group", "ccmp",
            # Some phones won't join a Pi (brcmfmac) hotspot with PMF negotiated
            "wifi-sec.pmf", "disable")
        if rc != 0:
            return False, err.strip()
        rc, _, err = self._nmcli("--wait", "20", "connection", "up", HOTSPOT_CON, timeout=35)
        return rc == 0, err.strip()

    def stop_hotspot(self) -> None:
        self._nmcli("connection", "down", HOTSPOT_CON)
        self._nmcli("connection", "delete", HOTSPOT_CON)

    # --- regulatory country -------------------------------------------------------
    def set_country(self, cc: str, cmdline: Path = Path("/boot/firmware/cmdline.txt")) -> tuple[bool, str]:
        """Now (iw reg set) and from the next boot on (cfg80211.ieee80211_regdom= in cmdline.txt)."""
        rc, _, err = self.run(["iw", "reg", "set", cc], 10)
        if rc != 0:
            return False, err.strip() or "iw reg set failed"
        try:
            text = cmdline.read_text()
        except OSError as e:
            return False, f"cmdline.txt: {e}"
        line = text.strip().splitlines()[0] if text.strip() else ""
        opt = f"cfg80211.ieee80211_regdom={cc}"
        if re.search(r"cfg80211\.ieee80211_regdom=\S+", line):
            new = re.sub(r"cfg80211\.ieee80211_regdom=\S+", opt, line)
        else:
            new = f"{line} {opt}".strip()
        if new != line:
            backup = cmdline.with_name(cmdline.name + ".bak-netsetup")
            try:
                if not backup.exists():
                    backup.write_text(text)
                cmdline.write_text(new + "\n")
            except OSError as e:          # read-only boot partition (overlay), full card…
                return False, f"set for now, but not saved for the next boot: {e.strerror or e}"
        return True, ""


class Tailscale:
    def __init__(self, run: Runner = run_command):
        self.run = run

    def up(self, authkey: str, hostname: str) -> tuple[bool, str]:
        """Same flags as setup.sh: SSH on, MagicDNS off (it breaks the Pi's DNS)."""
        rc, out, err = self.run(["tailscale", "up", "--reset", f"--authkey={authkey}",
                                 f"--hostname={hostname}", "--ssh", "--accept-dns=false"], 90)
        msg = (err or out).strip().replace(authkey, "tskey-…")
        return rc == 0, msg

    def status(self) -> dict:
        rc, out, _ = self.run(["tailscale", "status", "--json"], 15)
        if rc != 0:
            return {"installed": rc != 127, "state": None, "ip": None, "hostname": None}
        try:
            data = json.loads(out)
        except ValueError:
            return {"installed": True, "state": None, "ip": None, "hostname": None}
        me = data.get("Self") or {}
        ips = [ip for ip in me.get("TailscaleIPs") or [] if "." in ip]
        return {"installed": True, "state": data.get("BackendState"), "ip": ips[0] if ips else None,
                "hostname": me.get("HostName")}
