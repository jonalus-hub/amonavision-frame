"""Shared by the set-up daemon (root), the set-up portal and the viewer.

Standard library only: the daemon runs with the system python3, not the venv.

How the pieces talk (the same "the app asks, root acts" pattern as /reboot):

    /run/amonavision-netsetup/           (systemd RuntimeDirectory, root:<app group> 0750)
        state.json      written by the daemon: mode, hotspot name/password, scan, results
        requests/       <id>.json written by the portal / viewer (app user), read by the daemon
        results/        <id>.json written by the daemon for the portal

Everything that arrives in requests/ is validated again here before root acts on
it (validate_request), so a bad or hostile request can't run anything.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path

RUN_DIR = Path(os.environ.get("AMONAVISION_NETSETUP_DIR", "/run/amonavision-netsetup"))

HOTSPOT_CON = "amonavision-setup"           # NetworkManager connection name of the hotspot
HOTSPOT_IP = "10.42.0.1"
HOTSPOT_URL = f"http://{HOTSPOT_IP}/"
WIFI_CON_PREFIX = "amonavision-wifi-"       # connections added from the portal

ACTIONS = ("enter_setup", "exit_setup", "wifi", "country", "tailscale", "restart_app")

# Letters and digits that can't be confused when read off a screen (no 0/O, 1/l/I)
_PW_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"


def state_path() -> Path:
    return RUN_DIR / "state.json"


def requests_dir() -> Path:
    return RUN_DIR / "requests"


def results_dir() -> Path:
    return RUN_DIR / "results"


def new_hotspot_password(length: int = 10) -> str:
    return "".join(secrets.choice(_PW_ALPHABET) for _ in range(length))


def new_session_tag(length: int = 4) -> str:
    return "".join(secrets.choice(_PW_ALPHABET) for _ in range(length))


def hotspot_ssid(mac: str | None, tag: str | None = None) -> str:
    """AmonaVision-1a2b-k7p2: the last two bytes of the Wi-Fi MAC (which frame), then a
    tag that is new for every set-up session (new_session_tag).

    Why the tag: a phone that joined an earlier session keeps that network saved, with
    that session's password, and Android marks it "no internet". Under the same name,
    the next session's network (new password) is then never joined: on AmonaVision3
    the second opening got no connection attempt at all, not even a wrong-password one
    (2026-12-05). A new name is a new network to the phone, like the first time.
    """
    tail = re.sub(r"[^0-9a-f]", "", (mac or "").lower())[-4:]
    base = f"AmonaVision-{tail or 'setup'}"
    return f"{base}-{tag}" if tag else base


def wifi_qr_payload(ssid: str, password: str) -> str:
    """The text of a "join this Wi-Fi" QR code (phones' camera apps understand it)."""
    def esc(s: str) -> str:
        return re.sub(r'([\\;,:"])', r"\\\1", s)
    sec = "WPA" if password else "nopass"
    return f"WIFI:T:{sec};S:{esc(ssid)};P:{esc(password)};;"


# --- atomic JSON files ------------------------------------------------------

def write_json(path: Path, data: dict, mode: int = 0o640, gid: int | None = None) -> None:
    """Write atomically. With gid, the file has its group *before* it appears, so
    a reader in that group never finds a root-only state file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, mode)
        if gid is not None:
            os.chown(tmp, -1, gid)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_state() -> dict:
    """The daemon's state; {"mode": "unknown"} if it isn't running."""
    return read_json(state_path()) or {"mode": "unknown"}


def setup_active(state: dict | None = None) -> bool:
    state = read_state() if state is None else state
    return state.get("mode") in ("hotspot", "connecting")


# --- requests ---------------------------------------------------------------

def submit_request(action: str, **data) -> str:
    """Queue a request for the daemon; returns its id (to look up the result)."""
    clean = validate_request({"action": action, **data})
    # Nanoseconds first: the daemon handles requests in file-name order, so two
    # sent in the same millisecond (e.g. save + restart) keep their order
    rid = f"{time.time_ns()}-{secrets.token_hex(4)}"
    write_json(requests_dir() / f"{rid}.json", {"id": rid, **clean}, mode=0o660)
    return rid


REQUEST_ID = re.compile(r"[0-9]{10,20}-[0-9a-f]{8}")


def read_result(rid: str) -> dict | None:
    if not REQUEST_ID.fullmatch(rid or ""):
        return None
    return read_json(results_dir() / f"{rid}.json")


_SSID_MAX = 32
_HEX_PSK = re.compile(r"[0-9A-Fa-f]{64}")
_TAILSCALE_KEY = re.compile(r"tskey-[A-Za-z0-9_-]{8,200}")
_HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_COUNTRY = re.compile(r"[A-Z]{2}")


def validate_request(req: dict) -> dict:
    """The fields of a request, checked; raises ValueError("<code>") if anything is off."""
    if not isinstance(req, dict):
        raise ValueError("bad_request")
    action = req.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError("unknown_action")
    out: dict = {"action": action}
    if action == "wifi":
        ssid = req.get("ssid")
        password = req.get("password", "")
        password = "" if password is None else password
        if not isinstance(ssid, str) or not ssid or len(ssid.encode()) > _SSID_MAX:
            raise ValueError("bad_ssid")
        if any(ord(c) < 32 for c in ssid):
            raise ValueError("bad_ssid")
        if not isinstance(password, str):
            raise ValueError("bad_password")
        if password and not (_HEX_PSK.fullmatch(password) or (
                8 <= len(password) <= 63 and all(32 <= ord(c) < 127 for c in password))):
            raise ValueError("bad_password")       # WPA2: 8-63 printable ASCII, or a 64-hex key
        out.update(ssid=ssid, password=password)
    elif action == "country":
        cc = req.get("country")
        if not isinstance(cc, str) or not _COUNTRY.fullmatch(cc):
            raise ValueError("bad_country")
        out["country"] = cc
    elif action == "tailscale":
        key = req.get("authkey")
        host = req.get("hostname")
        if not isinstance(key, str) or not _TAILSCALE_KEY.fullmatch(key):
            raise ValueError("bad_authkey")
        if not isinstance(host, str) or not _HOSTNAME.fullmatch(host):
            raise ValueError("bad_hostname")
        out.update(authkey=key, hostname=host)
    return out
