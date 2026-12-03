"""Edge cases for the Wi-Fi set-up hotspot, hunted down before it meets a real Pi.

Each test is a way the feature could break on a frame: odd input, odd files,
a command failing half-way, the shell scripts that read .env, the screen.
"""

import json
import os
import subprocess
import time

import pytest

from app.netsetup import common, envfile
from app.netsetup.common import validate_request
from app.netsetup.daemon import Daemon, OFFLINE_GRACE
from app.netsetup.net import Net, run_command

from test_netsetup import FakeNet, FakeRunner, FakeTs, req, state  # noqa: F401  (fixtures/helpers)
from test_netsetup import d, run_dir  # noqa: F401


# --- .env: the shell scripts read it with grep | cut -------------------------------

SHELL_READ = "grep -m1 '^{key}=' \"$1\" | cut -d= -f2- | tr -d '\\r\\n'"   # tools/bot-watchdog.sh etc.


def shell_value(path, key):
    return subprocess.run(["bash", "-c", SHELL_READ.format(key=key), "x", str(path)],
                          capture_output=True, text=True).stdout


def test_token_and_chat_ids_stay_readable_by_the_shell_scripts(tmp_path):
    p = tmp_path / ".env"
    token = "123456789:AAH-x_" + "y" * 30
    envfile.update_env(p, {"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_ADMIN_CHAT_ID": "-1001234567890"})
    assert shell_value(p, "TELEGRAM_BOT_TOKEN") == token
    assert shell_value(p, "TELEGRAM_ADMIN_CHAT_ID") == "-1001234567890"


def test_dotenv_reads_back_any_allowed_password(tmp_path):
    dotenv = pytest.importorskip("dotenv")
    p = tmp_path / ".env"
    for pw in ['simple123', 'pa ss"wo\\rd #1 $HOME', "it's 'quoted'", "tab\there", "ñandú€ 🙂", "#start", "end\\"]:
        envfile.update_env(p, {"WEB_PASSWORD": pw})
        assert dotenv.dotenv_values(p)["WEB_PASSWORD"] == pw, pw


def test_dotenv_interpolation_is_refused_not_silently_changed(tmp_path):
    with pytest.raises(ValueError):
        envfile.update_env(tmp_path / ".env", {"WEB_PASSWORD": "abc${HOME}def"})


def test_crlf_env_file_is_updated_cleanly(tmp_path):
    p = tmp_path / ".env"
    p.write_bytes(b"TELEGRAM_BOT_TOKEN=old\r\nOTHER=1\r\n")
    envfile.update_env(p, {"TELEGRAM_BOT_TOKEN": "123:abc"})
    assert shell_value(p, "TELEGRAM_BOT_TOKEN") == "123:abc" and "OTHER=1" in p.read_text()


# --- validation corners --------------------------------------------------------------

@pytest.mark.parametrize("raw", [None, [], "wifi", 42, {"action": None}, {"action": ["wifi"]}])
def test_non_dict_or_junk_requests_raise_valueerror_only(raw):
    with pytest.raises(ValueError):
        validate_request(raw)


def test_wifi_types_and_lengths():
    assert validate_request({"action": "wifi", "ssid": "x" * 32, "password": "p" * 63})["ssid"] == "x" * 32
    assert validate_request({"action": "wifi", "ssid": "ñ" * 16})            # 32 bytes in UTF-8
    with pytest.raises(ValueError):
        validate_request({"action": "wifi", "ssid": "ñ" * 17})               # 34 bytes
    with pytest.raises(ValueError):
        validate_request({"action": "wifi", "ssid": 123})
    with pytest.raises(ValueError):
        validate_request({"action": "wifi", "ssid": "Casa", "password": 12345678})
    hexkey = "0123456789abcdef" * 4                                          # raw 64-hex PSK
    assert validate_request({"action": "wifi", "ssid": "Casa", "password": hexkey})["password"] == hexkey
    with pytest.raises(ValueError):
        validate_request({"action": "wifi", "ssid": "Casa", "password": "g" * 64})


# --- commands ------------------------------------------------------------------------

def test_command_output_that_is_not_utf8_does_not_crash():
    rc, out, _ = run_command(["bash", "-c", r"printf 'Casa\xff\xfeNet:70:WPA2\n'"])
    assert rc == 0 and out.startswith("Casa")


def test_country_on_a_read_only_boot_partition_fails_cleanly(tmp_path):
    cmd = tmp_path / "boot" / "cmdline.txt"
    cmd.parent.mkdir()
    cmd.write_text("console=tty1 rootwait\n")
    os.chmod(cmd, 0o444)
    os.chmod(cmd.parent, 0o555)
    try:
        ok, msg = Net(FakeRunner()).set_country("ES", cmd)
    finally:
        os.chmod(cmd.parent, 0o755)
    assert ok is False and msg


def test_typed_ssid_not_in_the_scan_is_joined_as_hidden():
    r = FakeRunner()
    Net(r).add_wifi("Escondida", "secret123", hidden=True)
    add = r.calls[-1]
    assert add[add.index("802-11-wireless.hidden") + 1] == "yes"
    Net(r).add_wifi("Visible", "secret123")
    assert "802-11-wireless.hidden" not in r.calls[-1]


def test_daemon_joins_a_typed_network_as_hidden_and_a_listed_one_as_visible(d):
    from test_netsetup import go_offline_into_hotspot
    go_offline_into_hotspot(d)                     # the scan found "Casa"
    req("wifi", ssid="Casa", password="secret123")
    d.tick()
    req("enter_setup")
    d.tick()
    req("wifi", ssid="Escondida", password="secret123")
    d.tick()
    adds = [e for e in d.fnet.log if isinstance(e, tuple) and e[0] == "add_wifi"]
    assert adds == [("add_wifi", "Casa", "secret123", False), ("add_wifi", "Escondida", "secret123", True)]


def test_hotspot_switches_the_wifi_radio_on_first():
    r = FakeRunner()
    Net(r).start_hotspot("AmonaVision-1", "abcd2345ef")
    assert ["nmcli", "radio", "wifi", "on"] in r.calls
    assert r.calls.index(["nmcli", "radio", "wifi", "on"]) < next(
        i for i, c in enumerate(r.calls) if c[:3] == ["nmcli", "connection", "add"])


# --- daemon robustness ---------------------------------------------------------------

def test_a_directory_in_requests_does_not_jam_the_daemon(d, run_dir):
    (run_dir / "requests" / "123-junk.json").mkdir()
    rid = req("country", country="ES")
    d.tick()
    d.tick()
    assert common.read_result(rid)["ok"] and state()["mode"] == "normal"


def test_an_exception_while_joining_never_leaves_the_frame_stuck_connecting(d):
    from test_netsetup import go_offline_into_hotspot
    go_offline_into_hotspot(d)

    def boom(name, wait):
        raise OSError("nmcli died")
    d.fnet.connect = boom
    req("wifi", ssid="Nueva", password="secret123")
    d.tick()                       # the error happens here (logged by main's loop)
    d.tick()                       # and the next tick puts things right
    assert state()["mode"] in ("hotspot", "normal")
    assert state()["mode"] == "hotspot" and d.fnet.hotspot


def test_hotspot_that_dies_and_cannot_restart_backs_off(d):
    from test_netsetup import go_offline_into_hotspot
    go_offline_into_hotspot(d)
    d.fnet.hotspot = False
    d.fnet.hotspot_fails = True
    starts = sum(1 for e in d.fnet.log if isinstance(e, tuple) and e[0] == "start_hotspot")
    for _ in range(5):
        d.tick()
    assert sum(1 for e in d.fnet.log if isinstance(e, tuple) and e[0] == "start_hotspot") == starts + 1
    assert state()["mode"] == "normal"


def test_buttons_during_an_offline_hotspot_switch_it_to_full_screen(d):
    from test_netsetup import go_offline_into_hotspot
    go_offline_into_hotspot(d)
    req("enter_setup")
    d.tick()
    assert state()["mode"] == "hotspot" and state()["reason"] == "manual"


def test_stale_requests_from_before_a_restart_are_dropped(d, run_dir):
    rid = req("enter_setup")
    old = time.time() - 600
    os.utime(run_dir / "requests" / f"{rid}.json", (old, old))
    d.tick()
    assert state()["mode"] == "normal" and common.read_result(rid)["code"] == "expired"


def test_old_results_are_pruned(d, run_dir):
    old = run_dir / "results" / "1000000000000000000-deadbeef.json"
    common.write_json(old, {"ok": True})
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    d.tick()
    assert not old.exists()


def test_state_file_gets_its_group_before_it_is_visible(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(os, "chown", lambda p, u, g: seen.append(str(p)))
    common.write_json(tmp_path / "state.json", {"mode": "normal"}, gid=os.getgid())
    assert seen and ".tmp-" in seen[0], "chown the temp file, then rename it into place"


def test_pending_tailscale_retries_a_few_times_then_gives_up(d):
    d.fts.ok = False
    d.fnet.up = False
    req("tailscale", authkey="tskey-auth-abc123XYZ", hostname="frame")
    d.tick()
    d.fnet.up = True
    for _ in range(20):
        d.t[0] += 61
        d.tick()
    assert 2 <= len(d.fts.ups) <= 5 and not d.pending_path.exists()
    d.fts.ok = True
    d.fts.ups.clear()
    d.fnet.up = False
    req("tailscale", authkey="tskey-auth-abc123XYZ", hostname="frame")
    d.tick()
    d.fnet.up = True
    for _ in range(5):
        d.t[0] += 61
        d.tick()
    assert len(d.fts.ups) == 1, "stops after the first success"


def test_restart_app_restarts_the_frame_even_without_a_dashboard(d):
    calls = []

    def sysctl(*a):
        calls.append(a)
        return (5, "", "Unit amonavision-web.service not found.") if "amonavision-web.service" in a else (0, "", "")
    d.systemctl = sysctl
    rid = req("restart_app")
    d.tick()
    assert ("restart", "amonavision.service") in calls and common.read_result(rid)["ok"]


# --- portal ---------------------------------------------------------------------------

flask = pytest.importorskip("flask")


@pytest.fixture
def portal(tmp_path, monkeypatch):
    from web.setup_portal import create_app
    monkeypatch.setattr(common, "RUN_DIR", tmp_path / "run")
    (tmp_path / ".env").write_text("")
    return create_app(tmp_path).test_client(), tmp_path


def _tok(client):
    import re
    return re.search(r'name="csrf" value="([^"]+)"', client.get("/").get_data(as_text=True)).group(1)


def test_portal_with_no_or_broken_state_still_renders(portal):
    client, _ = portal
    assert client.get("/").status_code == 200
    common.state_path().parent.mkdir(parents=True, exist_ok=True)
    common.state_path().write_text("{not json")
    assert client.get("/").status_code == 200
    common.write_json(common.state_path(), {"mode": "hotspot", "scan": [{"weird": 1}, "x", None],
                                            "saved": "notalist", "tailscale": "nope", "last_result": "x"})
    assert client.get("/").status_code == 200


def test_non_ascii_csrf_token_is_a_rejection_not_a_crash(portal):
    client, _ = portal
    _tok(client)
    r = client.post("/country", data={"csrf": "ñ🙂", "country": "ES"})
    assert r.status_code == 303


def test_huge_post_is_refused(portal):
    client, _ = portal
    r = client.post("/wifi", data={"csrf": _tok(client), "ssid": "x", "password": "p" * 2_000_000})
    assert r.status_code in (303, 413)
    assert not list(common.requests_dir().glob("*.json")) if common.requests_dir().exists() else True


def test_ssid_from_the_list_keeps_its_spaces_and_braces(portal):
    client, _ = portal
    tok = _tok(client)
    client.post("/wifi", data={"csrf": tok, "ssid": " Casa {0} ", "ssid_other": "", "password": ""})
    sent = [json.loads(p.read_text()) for p in common.requests_dir().glob("*.json")]
    assert sent[0]["ssid"] == " Casa {0} "


def test_panel_password_with_interpolation_is_explained(portal):
    client, env = portal
    tok = _tok(client)
    r = client.post("/panel", data={"csrf": tok, "web_password": "abc${HOME}xyz", "web_password2": "abc${HOME}xyz"},
                    follow_redirects=True)
    assert "${" in r.get_data(as_text=True) and "WEB_PASSWORD" not in env.joinpath(".env").read_text()


# --- viewer ---------------------------------------------------------------------------

pygame = pytest.importorskip("pygame")


@pytest.mark.parametrize("size", [(400, 1200), (320, 240), (2560, 1440), (1280, 1280)])
def test_set_up_cards_survive_odd_screens(size):
    from app.netsetup import screen
    surf = pygame.Surface(size)
    pygame.font.init()
    font = lambda s: pygame.font.SysFont(None, s)  # noqa: E731
    for st in ({"mode": "hotspot", "reason": "manual", "ssid": "AmonaVision-d73d", "password": "abcd2345ef"},
               {"mode": "hotspot", "reason": "offline", "ssid": None, "password": None},
               {"mode": "hotspot", "reason": "manual", "ssid": "Ñandú 🙂 " * 3, "password": "x" * 10},
               {"mode": "connecting"}, {"mode": "weird"}, {}):
        screen.draw(surf, st, font)


# --- round 2: clocks, permissions, sizes --------------------------------------------

def test_pending_tailscale_is_not_frozen_by_a_clock_jumping_back(d):
    common.write_json(d.pending_path, {"authkey": "tskey-auth-abc123XYZ", "hostname": "frame",
                                       "attempts": 1, "next_at": d.wall() + 10 * 86400})
    d.tick()                                       # next_at absurdly far: the clock went back
    assert len(d.fts.ups) == 1


def test_scan_list_is_capped(d):
    d.fnet.scan = lambda: [{"ssid": f"net{i}", "signal": 100 - i % 100, "secure": True} for i in range(300)]
    from test_netsetup import go_offline_into_hotspot
    go_offline_into_hotspot(d)
    assert len(state()["scan"]) <= 40


def test_leftover_temp_files_are_cleaned(d, run_dir):
    tmp = run_dir / "requests" / ".tmp-abc"
    tmp.write_text("{}")
    os.utime(tmp, (time.time() - 7200, time.time() - 7200))
    d.tick()
    assert not tmp.exists()


def test_portal_cannot_write_requests_shows_an_error_not_a_500(portal):
    client, _ = portal
    common.requests_dir().mkdir(parents=True, exist_ok=True)
    os.chmod(common.requests_dir(), 0o555)
    try:
        r = client.post("/country", data={"csrf": _tok(client), "country": "ES"}, follow_redirects=True)
    finally:
        os.chmod(common.requests_dir(), 0o755)
    assert r.status_code == 200 and "No se pudo" in r.get_data(as_text=True)


def test_wait_page_escapes_the_ssid(portal):
    client, _ = portal
    r = client.post("/wifi", data={"csrf": _tok(client), "ssid": "", "ssid_other": "<script>x</script>",
                                   "password": ""})
    html = r.get_data(as_text=True)
    assert "<script>x" not in html and "&lt;script&gt;x" in html
