"""The set-up daemon (amonavision-netsetup.service, root): Wi-Fi hotspot + applying settings.

Ported from the idea of maker-community/PiWiFiAP (MIT): when the frame has no
network, it opens its own Wi-Fi hotspot with a set-up page. Here:

- normal: if no uplink (Wi-Fi, Ethernet, modem) for OFFLINE_GRACE (3 min), or
  on an "enter_setup" request (both arrow buttons held 10 s), open the hotspot
  "AmonaVision-xxxx-yyyy" (yyyy new each time) with a fresh random password and start the set-up portal.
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
MAX_REQUEST_AGE = 300           # older requests were queued while the daemon was down
RESULT_MAX_AGE = 3600
TAILSCALE_ATTEMPTS = 5
TAILSCALE_RETRY_S = 60
MAX_SCAN = 40                   # strongest networks shown on the page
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
        self.channel: int | None = None
        # Where the frame ended up the last time it left set-up (shown on its screen:
        # "Connected to <network>"), and the mode last written, to notice that moment
        self.back: dict | None = None
        self._written_mode: str | None = None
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
        self.resume_setup = False             # bring the hotspot back if a join is cut short
        self.last_prune = float("-inf")

    # ------------------------------------------------------------------
    def _gid(self) -> int | None:
        if not self.app_group or os.geteuid() != 0:
            return None
        try:
            return grp.getgrnam(self.app_group).gr_gid
        except KeyError:
            return None

    def prepare_dirs(self) -> None:
        gid = self._gid()
        if self.app_group and gid is None and os.geteuid() == 0:
            log.warning("group %s not found; request dir stays root-only", self.app_group)
        for path, mode in ((common.RUN_DIR, 0o750), (common.requests_dir(), 0o2770),
                           (common.results_dir(), 0o750)):
            path.mkdir(parents=True, exist_ok=True)
            if gid is not None:
                os.chown(path, 0, gid)
            os.chmod(path, mode)

    def write_state(self) -> None:
        in_setup = self.mode != "normal"
        if not in_setup and self._written_mode not in (None, "normal"):
            online = self.net.online()
            self.back = {"online": online, "ssid": self.net.current_ssid() if online else None,
                         "at": int(self.wall())}
            log.info("left set-up: %s", f"on {self.back['ssid'] or 'a network'}" if online else "no network")
        self._written_mode = self.mode
        state = {
            "mode": self.mode, "reason": self.reason,
            "ssid": self.ssid if in_setup else None,
            "password": self.password if in_setup else None,
            "ip": HOTSPOT_IP, "url": HOTSPOT_URL,
            "scan": self.scan, "saved": [n["ssid"] for n in self.net.saved_wifi()] if in_setup else [],
            "last_result": self.last_result,
            "back": self.back,
            "tailscale": {**self.tailscale, "pending": self.pending_path.exists(),
                          "error": self.tailscale_error},
            "updated": int(self.wall()),
        }
        common.write_json(common.state_path(), state, mode=0o640, gid=self._gid())

    def _result(self, rid: str | None, action: str, ok: bool, code: str, **extra) -> None:
        self.last_result = {"action": action, "ok": ok, "code": code, "at": int(self.wall()), **extra}
        if rid:
            common.write_json(common.results_dir() / f"{rid}.json", {"id": rid, **self.last_result},
                              gid=self._gid())
        log.info("%s: %s (%s)%s", action, "ok" if ok else "failed", code,
                 f" {extra}" if extra else "")

    # ------------------------------------------------------------------
    def tick(self) -> None:
        self.handle_requests()
        now = self.clock()
        if self.mode == "connecting":
            # Only left over if something failed half-way through a join/retry
            self.recover_from_connecting()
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
                self.mode, self.reason = "normal", None
            elif not self.net.hotspot_active():
                log.warning("hotspot went down — starting it again")
                if not self.start_hotspot():
                    self.give_up_hotspot()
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
        self.scan = self.net.scan()[:MAX_SCAN]   # before the hotspot takes the radio
        self.channel = self.net.quiet_channel()
        # A new name each session: a phone that joined an earlier one won't get stuck
        # on that session's password (common.hotspot_ssid). Within the session (retries,
        # restarts) name and password stay the same.
        self.ssid = common.hotspot_ssid(self.net.wifi_mac(), common.new_session_tag())
        self.password = common.new_hotspot_password()
        self.last_retry = self.clock()
        if not self.start_hotspot():
            self.give_up_hotspot()

    def start_hotspot(self) -> bool:
        ok, err = self.net.start_hotspot(self.ssid, self.password, channel=self.channel)
        if not ok:
            log.error("could not start the hotspot: %s", err)
            return False
        self.mode = "hotspot"
        self.hotspot_since = self.last_client = self.clock()
        self.systemctl("start", PORTAL_UNIT)
        log.info("hotspot %s up (%s) on channel %s, portal at %s", self.ssid, self.reason,
                 self.channel or "auto", HOTSPOT_URL)
        return True

    def give_up_hotspot(self) -> None:
        """The hotspot won't start: back to normal and try again after another grace period
        (rather than every 2 s)."""
        self.systemctl("stop", PORTAL_UNIT)
        self.net.stop_hotspot()
        self.mode, self.reason = "normal", None
        self.offline_since = self.clock()

    def leave_hotspot(self) -> None:
        self.systemctl("stop", PORTAL_UNIT)
        self.net.stop_hotspot()

    def recover_from_connecting(self) -> None:
        if self.net.online():
            self.mode, self.reason, self.offline_since = "normal", None, None
        elif self.resume_setup and self.ssid and self.password:
            log.warning("a connection attempt was cut short — bringing the hotspot back")
            if not self.start_hotspot():
                self.give_up_hotspot()
        else:
            self.mode, self.reason = "normal", None
        self.resume_setup = False

    def retry_saved_networks(self) -> None:
        log.info("trying the saved Wi-Fi networks")
        self.mode, self.resume_setup = "connecting", True
        self.write_state()
        self.leave_hotspot()
        if self.net.connect_any(CONNECT_WAIT):
            log.info("back online")
            self.mode, self.reason, self.offline_since = "normal", None, None
        else:
            self.last_retry = self.clock()
            if not self.start_hotspot():
                self.give_up_hotspot()
        self.resume_setup = False

    def exit_setup(self, rid: str | None) -> None:
        if self.mode != "normal":
            self.leave_hotspot()
            self.net.connect_any(CONNECT_WAIT)
        self.mode, self.reason, self.offline_since = "normal", None, None
        self._result(rid, "exit_setup", True, "left")

    # --- requests -----------------------------------------------------------------
    def handle_requests(self) -> None:
        self.prune_results()
        try:
            files = sorted(common.requests_dir().glob("*.json"))
        except OSError:
            return
        for path in files:
            raw, age = None, 0.0
            try:
                if path.is_symlink() or not path.is_file():
                    # Not ours to read: drop it if we can, skip it either way
                    if path.is_symlink():
                        path.unlink(missing_ok=True)
                    elif path.is_dir():
                        try:
                            path.rmdir()
                        except OSError:
                            pass
                    continue
                st = path.stat()
                age = time.time() - st.st_mtime       # file times are real time
                if st.st_size <= MAX_REQUEST_BYTES:
                    raw = common.read_json(path)
                path.unlink(missing_ok=True)
            except OSError as e:
                log.warning("skipping request %s: %s", path.name, e)
                continue
            rid = raw.get("id") if raw else None
            rid = rid if isinstance(rid, str) and common.REQUEST_ID.fullmatch(rid) else None
            if age > MAX_REQUEST_AGE:
                # Queued while this daemon was down: nobody is waiting for it any more
                self._result(rid, str((raw or {}).get("action")), False, "expired")
                continue
            try:
                req = common.validate_request(raw or {})
            except ValueError as e:
                self._result(rid, str((raw or {}).get("action")), False, str(e))
                continue
            try:
                self.dispatch(rid, req)
            except Exception:
                log.exception("request %s failed", req["action"])
                self._result(rid, req["action"], False, "error")

    def prune_results(self) -> None:
        now = time.time()                          # file times are real time
        if now - self.last_prune < 60:
            return
        self.last_prune = now
        old = [*common.results_dir().glob("*.json"), *common.results_dir().glob(".tmp-*"),
               *common.requests_dir().glob(".tmp-*")]       # temp files a crashed writer left
        for p in old:
            try:
                if now - p.stat().st_mtime > RESULT_MAX_AGE:
                    p.unlink(missing_ok=True)
            except OSError:
                pass

    def dispatch(self, rid: str | None, req: dict) -> None:
        action = req["action"]
        if action == "enter_setup":
            if self.mode == "normal":
                self.enter_hotspot("manual")
            elif self.mode == "hotspot" and self.reason != "manual":
                # Someone came to fix it: same hotspot, but the full-screen card now
                self.reason = "manual"
                self.hotspot_since = self.last_client = self.clock()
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
            # The frame first: the dashboard is optional (it may not be installed)
            rc, _, err = self.systemctl("restart", APP_UNITS[0])
            for unit in APP_UNITS[1:]:
                self.systemctl("restart", unit)
            self._result(rid, action, rc == 0, "restarted" if rc == 0 else "failed",
                         **({} if rc == 0 else {"error": err.strip()}))

    def join_wifi(self, rid: str | None, ssid: str, password: str) -> None:
        hidden = bool(self.scan) and ssid not in {n.get("ssid") for n in self.scan}
        ok, name = self.net.add_wifi(ssid, password, hidden=hidden)
        if not ok:
            self._result(rid, "wifi", False, "save_failed", ssid=ssid, error=name)
            return
        was_setup = self.mode != "normal"
        self.mode, self.resume_setup = "connecting", was_setup
        self.write_state()
        if was_setup:
            self.leave_hotspot()
        if self.net.connect(name, CONNECT_WAIT):
            self.mode, self.reason, self.offline_since = "normal", None, None
            self.resume_setup = False
            self._result(rid, "wifi", True, "connected", ssid=ssid)
            return
        self.net.delete_connection(name)       # wrong password / out of range: don't keep retrying it
        self._result(rid, "wifi", False, "no_connect", ssid=ssid)
        self.mode, self.resume_setup = "normal", False
        if was_setup:
            self.last_retry = self.clock()
            if not self.start_hotspot():
                self.give_up_hotspot()

    def request_tailscale(self, rid: str | None, authkey: str, hostname: str) -> None:
        if self.mode == "normal" and self.net.online():
            ok, msg = self.ts.up(authkey, hostname)
            self.tailscale = self.ts.status()
            self.tailscale_error = None if ok else msg
            self._result(rid, "tailscale", ok, "connected" if ok else "failed", hostname=hostname,
                         **({} if ok else {"error": msg}))
            return
        common.write_json(self.pending_path, {"authkey": authkey, "hostname": hostname,
                                              "attempts": 0, "next_at": 0}, mode=0o600)
        self._result(rid, "tailscale", True, "pending", hostname=hostname)

    def apply_pending_tailscale(self) -> None:
        """Up to TAILSCALE_ATTEMPTS tries, TAILSCALE_RETRY_S apart: right after the Wi-Fi
        comes back, DNS or the internet may not be there yet."""
        data = common.read_json(self.pending_path)
        if not data:
            return
        wait = float(data.get("next_at") or 0) - self.wall()
        if 0 < wait <= 2 * TAILSCALE_RETRY_S:       # a far-future time means the clock went back
            return
        ok, msg = self.ts.up(str(data.get("authkey", "")), str(data.get("hostname", "")))
        self.tailscale = self.ts.status()
        self.tailscale_checked = self.clock()
        self.tailscale_error = None if ok else msg
        attempts = int(data.get("attempts") or 0) + 1
        if ok or attempts >= TAILSCALE_ATTEMPTS:
            self.pending_path.unlink(missing_ok=True)
            log.info("pending Tailscale settings: %s", "applied" if ok else f"given up after {attempts} tries: {msg}")
        else:
            common.write_json(self.pending_path, {**data, "attempts": attempts,
                                                  "next_at": self.wall() + TAILSCALE_RETRY_S}, mode=0o600)
            log.info("pending Tailscale settings: try %d failed (%s), again in %d s",
                     attempts, msg, TAILSCALE_RETRY_S)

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
