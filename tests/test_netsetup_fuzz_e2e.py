"""Random inputs against the .env writer and the request validator, and the daemon +
portal working together over the same run directory (as on the frame)."""

import json
import random
import re

import pytest

from app.netsetup import common, envfile
from app.netsetup.common import validate_request
from app.netsetup.daemon import OFFLINE_GRACE

from test_netsetup import FakeNet, FakeTs, d, run_dir, state  # noqa: F401
from test_netsetup_edge import shell_value

NASTY = list("aZ09 _-:.,@+/=%#$'\"\\`{}()[]!?;&|<>*~^\t") + ["ñ", "€", "🙂", "${", "\\\"", "''", "#!"]


def _random_value(rng):
    return "".join(rng.choice(NASTY) for _ in range(rng.randint(0, 24)))


def test_env_values_survive_dotenv_and_the_shell_scripts(tmp_path):
    dotenv = pytest.importorskip("dotenv")
    rng = random.Random(1234)
    p = tmp_path / ".env"
    p.write_text("# keep me\nOTHER=1\n")
    checked = refused = 0
    for _ in range(1500):
        value = _random_value(rng)
        try:
            envfile.update_env(p, {"WEB_PASSWORD": value, "TELEGRAM_ADMIN_CHAT_ID": str(rng.randint(-10**12, 10**12))})
        except ValueError:
            assert "${" in value
            refused += 1
            continue
        got = dotenv.dotenv_values(p)
        assert got["WEB_PASSWORD"] == value, repr(value)
        assert got["OTHER"] == "1"
        checked += 1
    assert checked > 1000 and refused > 0
    assert p.read_text().startswith("# keep me\n")
    admin = dotenv.dotenv_values(p)["TELEGRAM_ADMIN_CHAT_ID"]
    assert shell_value(p, "TELEGRAM_ADMIN_CHAT_ID") == admin


def test_validator_only_ever_raises_valueerror():
    rng = random.Random(99)
    pool = [None, 0, 1, -1, 3.5, True, "", "x", "DE", "tskey-auth-abc12345", "x" * 40, [], {}, ["wifi"],
            "wifi", "country", "tailscale", "enter_setup", _random_value(rng)]
    keys = ["action", "ssid", "password", "country", "authkey", "hostname", "id"]
    ok = 0
    for _ in range(4000):
        req = {k: rng.choice(pool + [_random_value(rng)]) for k in rng.sample(keys, rng.randint(0, len(keys)))}
        if rng.random() < 0.5:
            req["action"] = rng.choice(common.ACTIONS)
        try:
            out = validate_request(req)
        except ValueError:
            continue
        ok += 1
        assert out["action"] in common.ACTIONS
        for v in out.values():
            assert isinstance(v, str)
    assert ok > 100


# --- daemon + portal together -------------------------------------------------------------

flask = pytest.importorskip("flask")


def _tok(client):
    return re.search(r'name="csrf" value="([^"]+)"', client.get("/").get_data(as_text=True)).group(1)


def test_a_whole_set_up_session(d, tmp_path):
    from web.setup_portal import create_app
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=old\n")
    client = create_app(tmp_path).test_client()

    # 1. Router gone for 3 min: hotspot, and the page lists what the scan found
    d.fnet.up = False
    d.tick()
    d.t[0] += OFFLINE_GRACE
    d.tick()
    assert state()["mode"] == "hotspot"
    assert ">Casa · 70%" in client.get("/").get_data(as_text=True)

    # 2. Wrong Wi-Fi password: the page says so once the hotspot is back
    d.fnet.connect_ok = False
    client.post("/wifi", data={"csrf": _tok(client), "ssid": "Casa", "password": "wrongpass1"})
    d.tick()
    assert state()["mode"] == "hotspot"
    assert "No se pudo conectar a «Casa»" in client.get("/").get_data(as_text=True)

    # 3. New bot token: .env written, the frame restarted by the daemon
    token = "111222333:AAH" + "z" * 32
    client.post("/bot", data={"csrf": _tok(client), "token": token})
    d.tick()
    assert f"TELEGRAM_BOT_TOKEN={token}" in (tmp_path / ".env").read_text()
    assert ("restart", "amonavision.service") in d.sysctl

    # 4. Tailscale while offline: pending, shown as such
    client.post("/tailscale", data={"csrf": _tok(client), "authkey": "tskey-auth-k1234567", "hostname": "frame"})
    d.tick()
    assert "pendiente" in client.get("/").get_data(as_text=True)

    # 5. Right password: online, hotspot and portal gone, Tailscale applied
    d.fnet.connect_ok = True
    client.post("/wifi", data={"csrf": _tok(client), "ssid": "Casa", "password": "rightpass1"})
    d.tick()
    d.tick()
    assert state()["mode"] == "normal" and not d.fnet.hotspot
    assert ("stop", "amonavision-setup-portal.service") in d.sysctl
    assert d.fts.ups == [("tskey-auth-k1234567", "frame")]
    assert state()["password"] is None, "the hotspot password is not left in the state"
    assert not list(common.requests_dir().glob("*.json"))
    assert all(json.loads(p.read_text()).get("id") for p in common.results_dir().glob("*.json"))
