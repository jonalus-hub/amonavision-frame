"""The Wi-Fi set-up hotspot's systemd units, setup.sh block, captive DNS and watchdog guard."""

import ast
import re
import sys

from conftest import PROJECT_ROOT

SETUP = (PROJECT_ROOT / "setup.sh").read_text()
DAEMON_UNIT = (PROJECT_ROOT / "amonavision-netsetup.service").read_text()
PORTAL_UNIT = (PROJECT_ROOT / "amonavision-setup-portal.service").read_text()
WATCHDOG = (PROJECT_ROOT / "tools" / "bot-watchdog.sh").read_text()


def test_setup_installs_both_units_and_the_captive_dns():
    assert "install_unit amonavision-netsetup.service" in SETUP
    assert "install_unit amonavision-setup-portal.service" in SETUP
    assert "systemctl enable --now amonavision-netsetup.service" in SETUP
    assert "enable --now amonavision-setup-portal" not in SETUP, "the daemon starts the portal"
    assert "/etc/NetworkManager/dnsmasq-shared.d/amonavision-captive.conf" in SETUP
    assert re.search(r"^\s+iw dnsmasq-base \\$", SETUP, re.M)


def test_daemon_runs_as_root_with_system_python_and_its_dirs():
    assert "User=root" in DAEMON_UNIT
    assert "ExecStart=/usr/bin/python3 -m app.netsetup.daemon" in DAEMON_UNIT
    assert "RuntimeDirectory=amonavision-netsetup" in DAEMON_UNIT
    assert "StateDirectory=amonavision-netsetup" in DAEMON_UNIT
    assert "AMONAVISION_APP_GROUP=__APP_USER__" in DAEMON_UNIT
    assert "WantedBy=multi-user.target" in DAEMON_UNIT


def test_portal_is_unprivileged_on_port_80_and_not_enabled_by_itself():
    assert "User=__APP_USER__" in PORTAL_UNIT and "Group=__APP_USER__" in PORTAL_UNIT
    assert "AmbientCapabilities=CAP_NET_BIND_SERVICE" in PORTAL_UNIT
    assert "NoNewPrivileges=yes" in PORTAL_UNIT
    assert "--host 10.42.0.1 --port 80" in PORTAL_UNIT
    assert "[Install]" not in PORTAL_UNIT


def test_daemon_unit_names_match_the_code():
    from app.netsetup import daemon
    assert daemon.PORTAL_UNIT == "amonavision-setup-portal.service"
    assert (PROJECT_ROOT / daemon.PORTAL_UNIT).exists()
    for unit in daemon.APP_UNITS:
        assert (PROJECT_ROOT / unit).exists()


def test_captive_dns_points_at_the_hotspot():
    from app.netsetup.common import HOTSPOT_IP
    conf = (PROJECT_ROOT / "config" / "networkmanager" / "amonavision-captive.conf").read_text()
    assert f"address=/#/{HOTSPOT_IP}" in conf


def test_watchdog_stands_down_during_set_up_before_any_recovery():
    guard = WATCHDOG.index('"mode": "(hotspot|connecting)"')
    for later in ("# ── 4G dongle", "# ── Wi-Fi fallback", "# ── Bot liveness", "# ── Tailscale liveness"):
        assert guard < WATCHDOG.index(later)
    assert "/run/amonavision-netsetup/state.json" in WATCHDOG


def test_daemon_side_uses_only_the_standard_library():
    """It runs with /usr/bin/python3, outside the venv."""
    stdlib = set(sys.stdlib_module_names) | {"app"}
    for name in ("common.py", "net.py", "daemon.py", "envfile.py"):
        tree = ast.parse((PROJECT_ROOT / "app" / "netsetup" / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                mods = [node.module]
            else:
                continue
            for m in mods:
                assert m.split(".")[0] in stdlib, f"{name} imports {m}"
