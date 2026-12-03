"""The set-up daemon (amonavision-netsetup.service, root): Wi-Fi hotspot + applying settings.

Ported from the idea of maker-community/PiWiFiAP (MIT): when the frame has no
network, it opens its own Wi-Fi hotspot with a set-up page. Here:

- normal: if no uplink (Wi-Fi, Ethernet, modem) for OFFLINE_GRACE (3 min), or
  on an "enter_setup" request (both arrow buttons held 10 s), open the hotspot
  "AmonaVision-xxxx" with a fresh random password and start the set-up portal.
  The viewer shows the name, password and a QR code on screen.
- hotspot (reason "offline"): every RETRY_EVERY (5 min), when nobody is
  connected to the hotspot, drop it and try the saved networks — the router may
  just have restarted. Back to normal as soon as one works.
- hotspot (reason "manual"): stays up until "exit_setup", a working Wi-Fi, or
  MANUAL_IDLE_LIMIT (20 min) with nobody connected.
- requests from the portal/viewer: save + join a Wi-Fi (deleted again if it
  can't join, and the hotspot comes back), the Wi-Fi country, Tailscale (applied
  at once if online, otherwise kept and applied as soon as the frame is online),
  restart the app after the bot settings or panel password changed.

Run: python3 -m app.netsetup.daemon   (standard library only)
"""

from __future__ import annotations

import grp
import logging
import os
import time
from pathlib import Path

from . import common
from .common import HOTSPOT_IP, HOTSPOT_URL
from .net import Net, Tailscale, run_command

log = logging.getLogger("amonavision.netsetup")

OFFLINE_GRACE = 180
RETRY_EVERY = 300
CONNECT_WAIT = 45
MANUAL_IDLE_LIMIT = 20 * 60
TICK = 2.0
TAILSCALE_REFRESH = 60
PORTAL_UNIT = "amonavision-setup-portal.service"
APP_UNITS = ("amonavision.service", "amonavision-web.service")
MAX_REQUEST_BYTES = 4096
# systemd StateDirectory; overridable for a dry run without root
STATE_DIR = Path(os.environ.get("AMONAVISION_NETSETUP_STATE", "/var/lib/amonavision-netsetup"))


class Daemon:
    def __init__(self, net: Net, tailscale: Tailscale, *, systemctl=None,
                 clock=time.monotonic, wall=time.time,
                 pending_path: Path = STATE_DIR / "tailscale-pending.json",
                 app_group: str | None = None):
        self.net = net
        self.ts = tailscale
        self.systemctl = systemctl or (lambda *a: run_command(["systemctl", *a], 90))
        self.clock = clock
        self.wall = wall
        self.pending_path = pending_path
        self.app_group = app_group
        self.mode = "normal"
        self.reason: str | None = None
        self.ssid: str | None = None
        self.password: str | None = None
        self.scan: list = []
        self.offline_since: float | None = None
        self.hotspot_since = 0.0
        self.last_retry = 0.0
        self.last_client = 0.0
        self.last_result: dict | None = None
        self.tailscale: dict = {}
        self.tailscale_checked = float("-inf")
        self.tailscale_error: str | None = None

    # ------------------------------------------------------------------
    def prepare_dirs(self) -> None:
        gid = None
        if self.app_group:
            try:
                gid = grp.getgrnam(self.app_group).gr_gid
            except KeyError:
                log.warning("group %s not found; request dir stays root-only", self.app_group)
        for path, mode in ((common.RUN_DIR, 0o750), (common.requests_dir(), 0o2770),
                           (common.results_dir(), 0o750)):
            path.mkdir(parents=True, exist_ok=True)
            if gid is not None and os.geteuid() == 0:
                os.chown(path, 0, gid)
            os.chmod(path, mode)

    def write_state(self) -> None:
        state = {
            "mode": self.mode, "reason": self.reason,
            "ssid": self.ssid if self.mode != "normal" else None,
            "password": self.password if self.mode != "normal" else None,
            "ip": HOTSPOT_IP, "url": HOTSPOT_URL,
            "scan": self.scan, "saved": [n["ssid"] for n in self.net.saved_wifi()] if self.mode != "normal" else [],
            "last_result": self.last_result,
            "tailscale": {**self.tailscale, "pending": self.pending_path.exists(),
                          "error": self.tailscale_error},
            "updated": int(self.wall()),
        }
        common.write_json(common.state_path(), state, mode=0o640)
        self._chown(common.state_path())

    def _chown(self, path: Path) -> None:
        if self.app_group and os.geteuid() == 0:
            try:
                os.chown(path, 0, grp.getgrnam(self.app_group).gr_gid)
            except (KeyError, OSError):
                pass

    def _result(self, rid: str | None, action: str, ok: bool, code: str, **extra) -> None:
        self.last_result = {"action": action, "ok": ok, "code": code, "at": int(self.wall()), **extra}
        if rid:
            common.write_json(common.results_dir() / f"{rid}.json", {"id": rid, **self.last_result})
            self._chown(common.results_dir() / f"{rid}.json")
        log.info("%s: %s (%s)%s", action, "ok" if ok else "failed", code,
                 f" {extra}" if extra else "")

    # ------------------------------------------------------------------
    def tick(self) -> None:
        self.handle_requests()
        now = self.clock()
        if self.mode == "normal":
            if self.net.online():
                self.offline_since = None
                self.apply_pending_tailscale()
                if now - self.tailscale_checked >= TAILSCALE_REFRESH:
                    self.tailscale_checked = now
                    self.tailscale = self.ts.status()
            else:
                if self.offline_since is None:
                    self.offline_since = now
                    log.info("no network — hotspot in %d s unless it comes back", OFFLINE_GRACE)
                elif now - self.offline_since >= OFFLINE_GRACE:
                    self.enter_hotspot("offline")
        elif self.mode == "hotspot":
            stations = self.net.stations()
            if stations:
                self.last_client = now
            if self.reason == "offline" and self.net.online():
                log.info("an uplink came back (Ethernet/modem) — leaving the hotspot")
                self.leave_hotspot()
                self.mode = "normal"
            elif not self.net.hotspot_active():
                log.warning("hotspot went down — starting it again")
                self.start_hotspot()
            elif (self.reason == "offline" and stations == 0
                  and now - self.last_retry >= RETRY_EVERY and self.net.saved_wifi()):
                self.retry_saved_networks()
            elif (self.reason == "manual"
                  and now - max(self.hotspot_since, self.last_client) >= MANUAL_IDLE_LIMIT):
                log.info("set-up mode idle for %d min — leaving it", MANUAL_IDLE_LIMIT // 60)
                self.exit_setup(None)
        self.write_state()

    # --- hotspot -----------------------------------------------------------------
    def enter_hotspot(self, reason: str) -> None:
        self.reason = reason
        self.scan = self.net.scan()           # before the hotspot takes the radio
        self.ssid = common.hotspot_ssid(self.net.wifi_mac())
        self.password = common.new_hotspot_password()
        self.last_retry = self.clock()
        if not self.start_hotspot():
            self.mode = "normal"
            self.offline_since = self.clock()     # try again after another grace period
            self.reason = None

    def start_hotspot(self) -> bool:
        ok, err = self.net.start_hotspot(self.ssid, self.password)
        if not ok:
            log.error("could not start the hotspot: %s", err)
            return False
        self.mode = "hotspot"
        self.hotspot_since = self.last_client = self.clock()
        self.systemctl("start", PORTAL_UNIT)
        log.info("hotspot %s up (%s), portal at %s", self.ssid, self.reason, HOTSPOT_URL)
        return True

    def leave_hotspot(self) -> None:
        self.systemctl("stop", PORTAL_UNIT)
        self.net.stop_hotspot()

    def retry_saved_networks(self) -> None:
        log.info("trying the saved Wi-Fi networks")
        self.mode = "connecting"
        self.write_state()
        self.leave_hotspot()
        if self.net.connect_any(CONNECT_WAIT):
            log.info("back online")
            self.mode, self.reason, self.offline_since = "normal", None, None
        else:
            self.last_retry = self.clock()
            if not self.start_hotspot():
                self.mode = "normal"
                self.offline_since = self.clock()

    def exit_setup(self, rid: str | None) -> None:
        if self.mode != "normal":
            self.leave_hotspot()
            self.net.connect_any(CONNECT_WAIT)
        self.mode, self.reason, self.offline_since = "normal", None, None
        self._result(rid, "exit_setup", True, "left")

    # --- requests -----------------------------------------------------------------
    def handle_requests(self) -> None:
        try:
            files = sorted(common.requests_dir().glob("*.json"))
        except OSError:
            return
        for path in files:
            raw = None
            try:
                if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_REQUEST_BYTES:
                    raw = common.read_json(path)
            finally:
                path.unlink(missing_ok=True)
            rid = raw.get("id") if raw else None
            rid = rid if isinstance(rid, str) and common.REQUEST_ID.fullmatch(rid) else None
            try:
                req = common.validate_request(raw or {})
            except ValueError as e:
                self._result(rid, str((raw or {}).get("action")), False, str(e))
                continue
            self.dispatch(rid, req)

    def dispatch(self, rid: str | None, req: dict) -> None:
        action = req["action"]
        if action == "enter_setup":
            if self.mode == "normal":
                self.enter_hotspot("manual")
            self._result(rid, action, self.mode == "hotspot", "hotspot" if self.mode == "hotspot" else "failed")
        elif action == "exit_setup":
            self.exit_setup(rid)
        elif action == "wifi":
            self.join_wifi(rid, req["ssid"], req["password"])
        elif action == "country":
            ok, err = self.net.set_country(req["country"])
            self._result(rid, action, ok, "saved" if ok else "failed", country=req["country"],
                         **({"error": err} if err else {}))
        elif action == "tailscale":
            self.request_tailscale(rid, req["authkey"], req["hostname"])
        elif action == "restart_app":
            rc, _, err = self.systemctl("restart", *APP_UNITS)
            self._result(rid, action, rc == 0, "restarted" if rc == 0 else "failed")

    def join_wifi(self, rid: str | None, ssid: str, password: str) -> None:
        ok, name = self.net.add_wifi(ssid, password)
        if not ok:
            self._result(rid, "wifi", False, "save_failed", ssid=ssid, error=name)
            return
        was_setup = self.mode != "normal"
        self.mode = "connecting"
        self.write_state()
        if was_setup:
            self.leave_hotspot()
        if self.net.connect(name, CONNECT_WAIT):
            self.mode, self.reason, self.offline_since = "normal", None, None
            self._result(rid, "wifi", True, "connected", ssid=ssid)
            return
        self.net.delete_connection(name)       # wrong password / out of range: don't keep retrying it
        self._result(rid, "wifi", False, "no_connect", ssid=ssid)
        self.mode = "normal"
        if was_setup:
            self.last_retry = self.clock()
            if not self.start_hotspot():
                self.offline_since = self.clock()

    def request_tailscale(self, rid: str | None, authkey: str, hostname: str) -> None:
        if self.mode == "normal" and self.net.online():
            ok, msg = self.ts.up(authkey, hostname)
            self.tailscale = self.ts.status()
            self.tailscale_error = None if ok else msg
            self._result(rid, "tailscale", ok, "connected" if ok else "failed", hostname=hostname,
                         **({} if ok else {"error": msg}))
            return
        common.write_json(self.pending_path, {"authkey": authkey, "hostname": hostname}, mode=0o600)
        self._result(rid, "tailscale", True, "pending", hostname=hostname)

    def apply_pending_tailscale(self) -> None:
        data = common.read_json(self.pending_path)
        if not data:
            return
        self.pending_path.unlink(missing_ok=True)       # one attempt per request
        ok, msg = self.ts.up(data.get("authkey", ""), data.get("hostname", ""))
        self.tailscale = self.ts.status()
        self.tailscale_checked = self.clock()
        self.tailscale_error = None if ok else msg
        log.info("pending Tailscale settings applied: %s", "ok" if ok else msg)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    d = Daemon(Net(), Tailscale(), app_group=os.environ.get("AMONAVISION_APP_GROUP"))
    d.prepare_dirs()
    d.pending_path.parent.mkdir(parents=True, exist_ok=True)
    if d.net.hotspot_active():          # left over from a crash or a restart of this service
        d.leave_hotspot()
    log.info("set-up daemon started (hotspot after %d s offline)", OFFLINE_GRACE)
    while True:
        try:
            d.tick()
        except Exception:
            log.exception("tick failed")
        time.sleep(TICK)


if __name__ == "__main__":
    main()
