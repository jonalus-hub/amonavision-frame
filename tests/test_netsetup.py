"""Set-up hotspot: shared helpers, .env editing, nmcli/iw/tailscale wrappers, the daemon."""

import json
import re
import os
import stat

import pytest

from app.netsetup import common, envfile
from app.netsetup.common import HOTSPOT_CON, validate_request
from app.netsetup.daemon import (CONNECT_WAIT, MANUAL_IDLE_LIMIT, OFFLINE_GRACE, PORTAL_UNIT,
                                 RETRY_EVERY, Daemon)
from app.netsetup.net import Net, Tailscale, split_terse, wifi_con_name


@pytest.fixture(autouse=True)
def run_dir(tmp_path, monkeypatch):
    d = tmp_path / "run"
    monkeypatch.setattr(common, "RUN_DIR", d)
    return d


# --- common ---------------------------------------------------------------------

def test_wifi_qr_payload_escapes_special_characters():
    assert common.wifi_qr_payload("Casa", "abc12345") == "WIFI:T:WPA;S:Casa;P:abc12345;;"
    assert common.wifi_qr_payload('a;b,c:d"e\\', "p;w") == 'WIFI:T:WPA;S:a\\;b\\,c\\:d\\"e\\\\;P:p\\;w;;'
    assert common.wifi_qr_payload("Open", "") == "WIFI:T:nopass;S:Open;P:;;"


def test_hotspot_name_and_password():
    assert common.hotspot_ssid("dc:a6:32:d2:d7:3d") == "AmonaVision-d73d"
    assert common.hotspot_ssid(None) == "AmonaVision-setup"
    assert common.hotspot_ssid("dc:a6:32:d2:d7:3d", "k7p2") == "AmonaVision-d73d-k7p2"
    tags = {common.new_session_tag() for _ in range(50)}
    assert len(tags) > 45 and all(len(t) == 4 and t.isalnum() for t in tags)
    assert len(common.hotspot_ssid("dc:a6:32:d2:d7:3d", common.new_session_tag()).encode()) <= 32
    pw = common.new_hotspot_password()
    assert len(pw) == 10 and not set(pw) & set("01loI") and pw != common.new_hotspot_password()


@pytest.mark.parametrize("req,code", [
    ({"action": "rm -rf"}, "unknown_action"),
    ({"action": "wifi", "ssid": ""}, "bad_ssid"),
    ({"action": "wifi", "ssid": "x" * 33}, "bad_ssid"),
    ({"action": "wifi", "ssid": "a\nb"}, "bad_ssid"),
    ({"action": "wifi", "ssid": "Casa", "password": "short"}, "bad_password"),
    ({"action": "wifi", "ssid": "Casa", "password": "contraseña1"}, "bad_password"),
    ({"action": "wifi", "ssid": "Casa", "password": "x" * 64}, "bad_password"),
    ({"action": "country", "country": "de"}, "bad_country"),
    ({"action": "country", "country": "DE; reboot"}, "bad_country"),
    ({"action": "tailscale", "authkey": "abc", "hostname": "frame"}, "bad_authkey"),
    ({"action": "tailscale", "authkey": "tskey-auth-abcdef123456", "hostname": "Frame_1"}, "bad_hostname"),
    ({"action": "tailscale", "authkey": "tskey-auth-abc --ssh", "hostname": "frame"}, "bad_authkey"),
])
def test_bad_requests_are_rejected(req, code):
    with pytest.raises(ValueError, match=code):
        validate_request(req)


def test_good_requests_keep_only_known_fields():
    assert validate_request({"action": "wifi", "ssid": 'Casa "Ana"; x', "password": "pa ss;word",
                             "extra": "ignored"}) == \
        {"action": "wifi", "ssid": 'Casa "Ana"; x', "password": "pa ss;word"}
    assert validate_request({"action": "wifi", "ssid": "Open"}) == {"action": "wifi", "ssid": "Open", "password": ""}
    assert validate_request({"action": "tailscale", "authkey": "tskey-auth-kABC123-XYZ",
                             "hostname": "amonavision3"})["hostname"] == "amonavision3"
    assert validate_request({"action": "country", "country": "ES"}) == {"action": "country", "country": "ES"}


def test_submit_request_and_result_ids(run_dir):
    rid = common.submit_request("country", country="DE")
    data = json.loads((run_dir / "requests" / f"{rid}.json").read_text())
    assert data == {"id": rid, "action": "country", "country": "DE"}
    with pytest.raises(ValueError):
        common.submit_request("wifi", ssid="")
    assert common.read_result("../../etc/passwd") is None
    assert common.read_result(rid) is None
    common.write_json(run_dir / "results" / f"{rid}.json", {"ok": True})
    assert common.read_result(rid) == {"ok": True}


# --- .env -------------------------------------------------------------------------

def test_env_update_keeps_everything_else(tmp_path):
    p = tmp_path / ".env"
    p.write_text("# bot\nTELEGRAM_BOT_TOKEN=old\nOTHER=1\nWEB_PASSWORD='x'\nTELEGRAM_BOT_TOKEN=dup\n")
    os.chmod(p, 0o600)
    envfile.update_env(p, {"TELEGRAM_BOT_TOKEN": "123:abc", "TELEGRAM_GROUP_CHAT_ID": "-100123"})
    # plain values stay unquoted: shell scripts grep them (see test_netsetup_edge)
    assert p.read_text() == ('# bot\nTELEGRAM_BOT_TOKEN=123:abc\nOTHER=1\nWEB_PASSWORD=\'x\'\n'
                             'TELEGRAM_GROUP_CHAT_ID=-100123\n')
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_env_values_round_trip_through_dotenv(tmp_path):
    dotenv = pytest.importorskip("dotenv")
    p = tmp_path / ".env"
    tricky = 'pa ss"wo\\rd #1 $HOME'
    envfile.update_env(p, {"WEB_PASSWORD": tricky})
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert dotenv.dotenv_values(p)["WEB_PASSWORD"] == tricky
    assert envfile.has_key(p, "WEB_PASSWORD") and not envfile.has_key(p, "TELEGRAM_BOT_TOKEN")


def test_env_rejects_line_breaks_and_bad_keys(tmp_path):
    with pytest.raises(ValueError):
        envfile.update_env(tmp_path / ".env", {"WEB_PASSWORD": "a\nEVIL=1"})
    with pytest.raises(ValueError):
        envfile.update_env(tmp_path / ".env", {"bad key": "x"})


# --- nmcli / iw / tailscale wrappers ------------------------------------------------

class FakeRunner:
    def __init__(self, answers=None):
        self.calls = []
        self.answers = answers or {}

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        for prefix, ans in self.answers.items():
            if " ".join(argv).startswith(prefix):
                return ans
        return 0, "", ""


def test_split_terse_handles_escaped_colons():
    assert split_terse(r"My\:Net:72:WPA2") == ["My:Net", "72", "WPA2"]
    assert split_terse(r"a\\b:1") == ["a\\b", "1"]


def test_scan_dedupes_and_sorts():
    r = FakeRunner({"nmcli -t -f SSID,SIGNAL,SECURITY": (0, "Casa:40:WPA2\nCasa:80:WPA2\n:90:WPA2\nCafe:55:--\n", "")})
    assert Net(r).scan() == [{"ssid": "Casa", "signal": 80, "secure": True},
                             {"ssid": "Cafe", "signal": 55, "secure": False}]


def test_hotspot_channel_is_1_6_or_11_whichever_is_quietest():
    scan = "nmcli -t -f SSID,SIGNAL,SECURITY,CHAN"
    # AmonaVision3's neighbourhood: NetworkManager alone picked 13 there
    n = Net(FakeRunner({scan: (0, "Casa:90:WPA2:6\n:60:WPA2:5\nVecino:70:WPA2:1\nLejos:20:WPA2:11\n"
                                  "Casa5:95:WPA2:48\n", "")}))
    n.scan()
    assert n.quiet_channel() == 11
    n = Net(FakeRunner({scan: (0, "A:50:WPA2:11\nB:40:WPA2:13\nC:60:WPA2:9\n", "")}))
    n.scan()
    assert n.quiet_channel() == 1
    n = Net(FakeRunner({scan: (0, "", "")}))           # nothing around (or no scan): 6
    n.scan()
    assert n.quiet_channel() == 6
    assert Net(FakeRunner()).quiet_channel() == 6


def test_hotspot_gets_the_channel_it_is_given():
    r = FakeRunner()
    Net(r).start_hotspot("AmonaVision-d73d-k7p2", "abcd2345ef", channel=11)
    add = next(c for c in r.calls if c[:3] == ["nmcli", "connection", "add"])
    assert add[add.index("802-11-wireless.channel") + 1] == "11"
    assert add[add.index("802-11-wireless.band") + 1] == "bg"
    r = FakeRunner()
    Net(r).start_hotspot("AmonaVision-d73d-k7p2", "abcd2345ef")
    assert "802-11-wireless.channel" not in next(c for c in r.calls if c[:3] == ["nmcli", "connection", "add"])


def test_current_ssid_is_the_wifi_in_use_not_the_hotspot():
    act = "nmcli -t -f NAME,TYPE,DEVICE connection show --active"
    r = FakeRunner({act: (0, f"{HOTSPOT_CON}:802-11-wireless:wlan0\n", "")})
    assert Net(r).current_ssid() is None
    r = FakeRunner({act: (0, "tailscale0:tun:tailscale0\namonavision-wifi-Pixel_6581-b138ca:802-11-wireless:wlan0\n", ""),
                    "nmcli -g 802-11-wireless.ssid connection show amonavision-wifi-Pixel_6581": (0, "Pixel_6581\n", "")})
    assert Net(r).current_ssid() == "Pixel_6581"
    assert Net(FakeRunner({act: (0, "eth0-physical:802-3-ethernet:eth0\n", "")})).current_ssid() is None


def test_online_ignores_the_hotspot_and_loopback():
    act = "nmcli -t -f NAME,TYPE,DEVICE connection show --active"
    assert not Net(FakeRunner({act: (0, f"{HOTSPOT_CON}:802-11-wireless:wlan0\nlo:loopback:lo\n", "")})).online()
    assert Net(FakeRunner({act: (0, "tailscale0:tun:tailscale0\neth0-physical:802-3-ethernet:eth0\n", "")})).online()
    assert not Net(FakeRunner({act: (0, "tailscale0:tun:tailscale0\n", "")})).online()


def test_hotspot_command_passes_values_as_separate_arguments():
    r = FakeRunner()
    ok, _ = Net(r).start_hotspot("AmonaVision-d73d", 'pw"; reboot')
    assert ok
    add = next(c for c in r.calls if c[:3] == ["nmcli", "connection", "add"])
    assert add[add.index("wifi-sec.psk") + 1] == 'pw"; reboot'
    assert "ap" in add and "shared" in add and "10.42.0.1/24" in add
    assert r.calls[-1][-1] == HOTSPOT_CON


def test_add_wifi_open_and_secured():
    r = FakeRunner()
    ok, name = Net(r).add_wifi("Casa de Ana", "secret123")
    assert ok and name == wifi_con_name("Casa de Ana") and name.startswith("amonavision-wifi-Casa-de-Ana-")
    add = r.calls[-1]
    assert add[add.index("ssid") + 1] == "Casa de Ana" and "secret123" in add
    Net(r).add_wifi("Cafe", "")
    assert "wifi-sec.psk" not in r.calls[-1]


def test_set_country_now_and_at_boot(tmp_path):
    cmd = tmp_path / "cmdline.txt"
    cmd.write_text("console=tty1 root=PARTUUID=1-02 cfg80211.ieee80211_regdom=DE rootwait\n")
    r = FakeRunner()
    assert Net(r).set_country("ES", cmd) == (True, "")
    assert ["iw", "reg", "set", "ES"] in r.calls
    assert cmd.read_text() == "console=tty1 root=PARTUUID=1-02 cfg80211.ieee80211_regdom=ES rootwait\n"
    assert (tmp_path / "cmdline.txt.bak-netsetup").read_text().endswith("regdom=DE rootwait\n")
    cmd.write_text("console=tty1 rootwait\n")
    Net(r).set_country("FR", cmd)
    assert cmd.read_text() == "console=tty1 rootwait cfg80211.ieee80211_regdom=FR\n"


def test_tailscale_up_hides_the_key_and_status_parses():
    r = FakeRunner({"tailscale up": (1, "", "invalid key tskey-auth-SECRET123\n"),
                    "tailscale status": (0, json.dumps({"BackendState": "Running", "Self": {
                        "HostName": "amonavision3", "TailscaleIPs": ["100.1.2.3", "fd7a::1"]}}), "")})
    ok, msg = Tailscale(r).up("tskey-auth-SECRET123", "amonavision3")
    assert not ok and "SECRET" not in msg
    assert r.calls[0][:3] == ["tailscale", "up", "--reset"] and "--accept-dns=false" in r.calls[0]
    assert Tailscale(r).status() == {"installed": True, "state": "Running", "ip": "100.1.2.3",
                                     "hostname": "amonavision3"}


# --- the daemon -----------------------------------------------------------------------

class FakeNet:
    def __init__(self):
        self.up = True
        self.hotspot = False
        self.hotspot_fails = False
        self.station_count = 0
        self.saved = [{"name": "wifi-home", "ssid": "Casa"}]
        self.connect_ok = True
        self.connect_any_ok = False
        self.current = "Casa"                       # the Wi-Fi the frame is on when online
        self.log = []

    def current_ssid(self):
        return self.current if self.online() else None

    def online(self):
        return self.up and not self.hotspot

    def hotspot_active(self):
        return self.hotspot

    def wifi_mac(self):
        return "dc:a6:32:d2:d7:3d"

    def stations(self):
        return self.station_count

    def scan(self):
        self.log.append("scan")
        return [{"ssid": "Casa", "signal": 70, "secure": True}]

    def saved_wifi(self):
        return self.saved

    def quiet_channel(self):
        return 11

    def start_hotspot(self, ssid, pw, channel=None):
        self.log.append(("start_hotspot", ssid, pw))
        self.channel = channel
        if self.hotspot_fails:
            return False, "no AP mode"
        self.hotspot = True
        return True, ""

    def stop_hotspot(self):
        self.log.append("stop_hotspot")
        self.hotspot = False

    def add_wifi(self, ssid, pw, hidden=False):
        self.log.append(("add_wifi", ssid, pw, hidden))
        return True, f"con-{ssid}"

    def connect(self, name, wait):
        self.log.append(("connect", name, wait))
        if self.connect_ok:
            self.up = True
            self.current = name.removeprefix("con-")
        return self.connect_ok

    def connect_any(self, wait):
        self.log.append("connect_any")
        if self.connect_any_ok:
            self.up = True
        return self.connect_any_ok

    def delete_connection(self, name):
        self.log.append(("delete", name))

    def set_country(self, cc):
        self.log.append(("country", cc))
        return True, ""


class FakeTs:
    def __init__(self):
        self.ups = []
        self.ok = True

    def up(self, key, host):
        self.ups.append((key, host))
        return self.ok, "" if self.ok else "bad key"

    def status(self):
        return {"installed": True, "state": "Running" if self.ok else "NeedsLogin", "ip": None, "hostname": None}


@pytest.fixture
def d(tmp_path):
    t = [0.0]
    net, ts, sysctl = FakeNet(), FakeTs(), []
    daemon = Daemon(net, ts, systemctl=lambda *a: (sysctl.append(a), (0, "", ""))[1],
                    clock=lambda: t[0], wall=lambda: 1_800_000_000 + t[0],
                    pending_path=tmp_path / "state" / "ts-pending.json")
    daemon.prepare_dirs()
    daemon.t, daemon.fnet, daemon.fts, daemon.sysctl = t, net, ts, sysctl
    return daemon


def state():
    return common.read_state()


def req(action, **kw):
    return common.submit_request(action, **kw)


def go_offline_into_hotspot(d):
    d.fnet.up = False
    d.tick()
    d.t[0] += OFFLINE_GRACE
    d.tick()


def test_online_frame_stays_normal(d):
    d.tick()
    assert state()["mode"] == "normal" and state()["password"] is None and not d.fnet.hotspot


def test_hotspot_after_three_minutes_offline(d):
    d.fnet.up = False
    d.tick()
    d.t[0] += OFFLINE_GRACE - 1
    d.tick()
    assert state()["mode"] == "normal"
    d.t[0] += 1
    d.tick()
    s = state()
    assert s["mode"] == "hotspot" and s["reason"] == "offline"
    assert re.fullmatch(r"AmonaVision-d73d-[a-z2-9]{4}", s["ssid"]) and d.fnet.channel == 11
    assert len(s["password"]) == 10 and s["url"] == "http://10.42.0.1/"
    assert s["scan"][0]["ssid"] == "Casa" and d.fnet.log[0] == "scan", "scan before the radio is taken"
    assert ("start", PORTAL_UNIT) in d.sysctl


def test_offline_hotspot_retries_saved_networks_every_5_min_when_nobody_is_connected(d):
    go_offline_into_hotspot(d)
    pw, ssid = state()["password"], state()["ssid"]
    d.t[0] += RETRY_EVERY
    d.fnet.station_count = 1                        # someone is configuring: don't pull the rug
    d.tick()
    assert "connect_any" not in d.fnet.log
    d.fnet.station_count = 0
    d.t[0] += RETRY_EVERY
    d.tick()                                        # router still down: hotspot comes back, same password
    assert d.fnet.log.count("connect_any") == 1 and state()["mode"] == "hotspot"
    assert state()["password"] == pw and state()["ssid"] == ssid, "same network all session"
    d.fnet.connect_any_ok = True
    d.t[0] += RETRY_EVERY
    d.tick()
    assert state()["mode"] == "normal" and ("stop", PORTAL_UNIT) in d.sysctl


def test_wifi_from_the_portal_joins_and_leaves_the_hotspot(d):
    d.tick()
    assert state()["back"] is None, "nothing to announce when the frame starts normally"
    go_offline_into_hotspot(d)
    rid = req("wifi", ssid="Nueva", password="secret123")
    d.tick()
    assert ("connect", "con-Nueva", CONNECT_WAIT) in d.fnet.log
    assert state()["mode"] == "normal"
    assert common.read_result(rid)["code"] == "connected"
    # what the frame's screen announces ("Connected to Nueva")
    assert state()["back"] | {"at": 0} == {"online": True, "ssid": "Nueva", "at": 0}
    back = state()["back"]
    d.t[0] += 60
    d.tick()
    assert state()["back"] == back, "only the moment set-up ends, not every tick"


def test_leaving_set_up_with_no_network_says_so(d):
    req("enter_setup")
    d.tick()
    d.fnet.up = False                                # the router went away meanwhile
    req("exit_setup")
    d.tick()
    assert state()["mode"] == "normal" and state()["back"]["online"] is False
    assert state()["back"]["ssid"] is None


def test_wrong_wifi_password_is_forgotten_and_the_hotspot_returns(d):
    go_offline_into_hotspot(d)
    pw = state()["password"]
    d.fnet.connect_ok = False
    rid = req("wifi", ssid="Nueva", password="wrongpass")
    d.tick()
    assert ("delete", "con-Nueva") in d.fnet.log
    assert common.read_result(rid) | {"at": 0} == {"id": rid, "action": "wifi", "ok": False,
                                                    "code": "no_connect", "ssid": "Nueva", "at": 0}
    assert state()["mode"] == "hotspot" and state()["password"] == pw
    assert state()["last_result"]["code"] == "no_connect"


def test_every_set_up_session_is_a_new_network_to_the_phone(d):
    # AmonaVision3, 2026-12-05: the 2nd opening under the same name, with a new password,
    # got no connection attempt from the phone that had joined the 1st
    seen = []
    for _ in range(3):
        req("enter_setup")
        d.tick()
        s = state()
        assert s["mode"] == "hotspot"
        seen.append((s["ssid"], s["password"]))
        req("exit_setup")
        d.tick()
        assert state()["mode"] == "normal"
    assert len({ssid for ssid, _ in seen}) == 3 and len({pw for _, pw in seen}) == 3
    assert all(ssid.startswith("AmonaVision-d73d-") for ssid, _ in seen)


def test_manual_set_up_by_buttons_and_idle_exit(d):
    req("enter_setup")
    d.tick()
    assert state()["mode"] == "hotspot" and state()["reason"] == "manual"
    d.t[0] += RETRY_EVERY * 2
    d.tick()
    assert "connect_any" not in d.fnet.log, "manual mode doesn't retry on its own"
    d.t[0] += MANUAL_IDLE_LIMIT
    d.tick()
    assert state()["mode"] == "normal" and "connect_any" in d.fnet.log


def test_exit_setup_request(d):
    req("enter_setup")
    d.tick()
    rid = req("exit_setup")
    d.tick()
    assert state()["mode"] == "normal" and not d.fnet.hotspot and common.read_result(rid)["ok"]


def test_ethernet_coming_back_ends_the_offline_hotspot(d):
    go_offline_into_hotspot(d)
    d.fnet.online = lambda: True
    d.tick()
    assert state()["mode"] == "normal" and not d.fnet.hotspot


def test_hotspot_that_cannot_start_retries_after_another_grace(d):
    d.fnet.hotspot_fails = True
    go_offline_into_hotspot(d)
    assert state()["mode"] == "normal"
    starts = [e for e in d.fnet.log if e[0] == "start_hotspot"]
    d.t[0] += OFFLINE_GRACE - 1
    d.tick()
    assert [e for e in d.fnet.log if e[0] == "start_hotspot"] == starts
    d.t[0] += 1
    d.tick()
    assert len([e for e in d.fnet.log if e[0] == "start_hotspot"]) == 2


def test_tailscale_offline_is_kept_and_applied_once_online(d):
    go_offline_into_hotspot(d)
    rid = req("tailscale", authkey="tskey-auth-abc123XYZ", hostname="amonavision3")
    d.tick()
    assert common.read_result(rid)["code"] == "pending" and d.fts.ups == []
    assert stat.S_IMODE(d.pending_path.stat().st_mode) == 0o600
    assert state()["tailscale"]["pending"] is True
    d.fnet.connect_any_ok = True
    d.t[0] += RETRY_EVERY
    d.tick()                       # back online
    d.tick()                       # applied
    assert d.fts.ups == [("tskey-auth-abc123XYZ", "amonavision3")] and not d.pending_path.exists()


def test_failed_pending_tailscale_is_not_retried_forever(d):
    d.fts.ok = False
    d.fnet.up = False
    req("tailscale", authkey="tskey-auth-abc123XYZ", hostname="frame")
    d.tick()
    d.fnet.up = True
    for _ in range(3):
        d.tick()
    assert len(d.fts.ups) == 1 and state()["tailscale"]["error"] == "bad key"


def test_tailscale_online_is_applied_at_once(d):
    rid = req("tailscale", authkey="tskey-auth-abc123XYZ", hostname="frame")
    d.tick()
    assert common.read_result(rid)["code"] == "connected" and len(d.fts.ups) == 1


def test_country_and_restart(d):
    req("country", country="ES")
    req("restart_app")
    d.tick()
    assert ("country", "ES") in d.fnet.log
    assert ("restart", "amonavision.service") in d.sysctl and ("restart", "amonavision-web.service") in d.sysctl


def test_bad_and_odd_request_files_run_nothing(d, run_dir):
    reqs = run_dir / "requests"
    common.write_json(reqs / "1700000000000-deadbeef.json",
                      {"id": "1700000000000-deadbeef", "action": "wifi", "ssid": "", "password": ""})
    (reqs / "2-big.json").write_text(json.dumps({"action": "exit_setup", "pad": "x" * 5000}))
    (run_dir / "elsewhere.json").write_text(json.dumps({"action": "enter_setup"}))
    (reqs / "3-link.json").symlink_to(run_dir / "elsewhere.json")
    d.tick()
    assert list(reqs.iterdir()) == []
    assert common.read_result("1700000000000-deadbeef")["code"] == "bad_ssid"
    assert state()["mode"] == "normal" and not any(isinstance(e, tuple) for e in d.fnet.log)


def test_requests_keep_their_order_even_within_one_millisecond(run_dir):
    ids = [common.submit_request(a) for a in ("enter_setup", "restart_app", "exit_setup") * 5]
    assert sorted(ids) == ids
