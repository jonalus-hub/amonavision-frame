"""The set-up portal (web/setup_portal.py) with Flask's test client."""

import json
import re

import pytest

pytest.importorskip("flask")

from app.netsetup import common  # noqa: E402
from web.setup_portal import create_app  # noqa: E402

TOKEN = "123456789:AAH" + "x" * 32


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RUN_DIR", tmp_path / "run")
    common.write_json(common.state_path(), {
        "mode": "hotspot", "reason": "offline", "ssid": "AmonaVision-d73d", "password": "abcd2345ef",
        "scan": [{"ssid": "Casa <b>Ana</b>", "signal": 72, "secure": True},
                 {"ssid": "Cafe", "signal": 40, "secure": False}],
        "saved": ["Casa vieja"], "last_result": None,
        "tailscale": {"state": "NeedsLogin", "ip": None, "hostname": "amonavision3", "pending": False}})
    (tmp_path / ".env").write_text(f'TELEGRAM_BOT_TOKEN="{TOKEN}"\nWEB_PASSWORD="old-secret-pw"\n')
    return tmp_path


@pytest.fixture
def client(env):
    return create_app(env).test_client()


def csrf(client, lang="es"):
    html = client.get("/", headers={"Accept-Language": lang}).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1), html


def requests_sent():
    d = common.requests_dir()
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))] if d.exists() else []


def test_page_lists_networks_and_never_shows_secrets(client):
    _, html = csrf(client)
    assert "Configurar AmonaVision" in html
    assert "Casa &lt;b&gt;Ana&lt;/b&gt; · 72%" in html and "<b>Ana</b>" not in html
    assert "Casa vieja" in html and 'value="amonavision3"' in html
    assert TOKEN not in html and "old-secret-pw" not in html
    assert html.count("configurado") >= 2
    assert "http://" not in html.split("<main>")[0], "no external files in <head>"


def test_language_follows_the_phone(client):
    assert "Set up AmonaVision" in csrf(client, "en-GB,en;q=0.9")[1]
    assert "AmonaVision einrichten" in csrf(client, "de-DE")[1]


def test_posts_without_the_csrf_token_do_nothing(client, env):
    r = client.post("/wifi", data={"ssid": "Casa", "password": "secret123"})
    assert r.status_code == 303 and requests_sent() == []
    client.post("/bot", data={"group": "-1001234567"})
    assert "-1001234567" not in (env / ".env").read_text()


def test_wifi_from_the_list_or_typed(client):
    tok, _ = csrf(client)
    r = client.post("/wifi", data={"csrf": tok, "ssid": "Cafe", "ssid_other": "", "password": ""})
    assert "Conectando" in r.get_data(as_text=True) and "AmonaVision-d73d" in r.get_data(as_text=True)
    client.post("/wifi", data={"csrf": tok, "ssid": "Cafe", "ssid_other": 'Mi "red"', "password": "pass;word1"})
    sent = requests_sent()
    assert [(q["action"], q["ssid"], q["password"]) for q in sent] == \
        [("wifi", "Cafe", ""), ("wifi", 'Mi "red"', "pass;word1")]


def test_bad_wifi_password_is_explained_and_not_sent(client):
    tok, _ = csrf(client)
    r = client.post("/wifi", data={"csrf": tok, "ssid": "Casa", "password": "corta"}, follow_redirects=True)
    assert "entre 8 y 63" in r.get_data(as_text=True) and requests_sent() == []


def test_bot_settings_go_to_env_and_restart_the_frame(client, env):
    tok, _ = csrf(client)
    new = "987654321:BBH" + "y" * 32
    r = client.post("/bot", data={"csrf": tok, "token": new, "group": "-1009876543210", "admin": ""},
                    follow_redirects=True)
    text = (env / ".env").read_text()
    assert f'TELEGRAM_BOT_TOKEN="{new}"' in text and 'TELEGRAM_GROUP_CHAT_ID="-1009876543210"' in text
    assert 'WEB_PASSWORD="old-secret-pw"' in text, "other keys untouched"
    assert [q["action"] for q in requests_sent()] == ["restart_app"]
    assert "reiniciando" in r.get_data(as_text=True) and new not in r.get_data(as_text=True)


@pytest.mark.parametrize("data,msg", [
    ({"token": "not-a-token"}, "no parece válido"),
    ({"group": "family"}, "son números"),
    ({}, "No has cambiado nada"),
])
def test_bad_bot_settings_change_nothing(client, env, data, msg):
    tok, _ = csrf(client)
    before = (env / ".env").read_text()
    r = client.post("/bot", data={"csrf": tok, **data}, follow_redirects=True)
    assert msg in r.get_data(as_text=True)
    assert (env / ".env").read_text() == before and requests_sent() == []


def test_panel_password(client, env):
    tok, _ = csrf(client)
    assert "demasiado corta" in client.post("/panel", data={"csrf": tok, "web_password": "short",
                                                             "web_password2": "short"},
                                            follow_redirects=True).get_data(as_text=True)
    assert "no coinciden" in client.post("/panel", data={"csrf": tok, "web_password": "longenough1",
                                                          "web_password2": "longenough2"},
                                         follow_redirects=True).get_data(as_text=True)
    client.post("/panel", data={"csrf": tok, "web_password": 'new "pw" #1', "web_password2": 'new "pw" #1'})
    assert 'WEB_PASSWORD="new \\"pw\\" #1"' in (env / ".env").read_text()
    assert [q["action"] for q in requests_sent()] == ["restart_app"]


def test_tailscale_and_country_requests(client):
    tok, _ = csrf(client)
    assert "tskey-" in client.post("/tailscale", data={"csrf": tok, "authkey": "abc", "hostname": "x"},
                                   follow_redirects=True).get_data(as_text=True)
    client.post("/tailscale", data={"csrf": tok, "authkey": "tskey-auth-k123ABC-def", "hostname": "AmonaVision3"})
    client.post("/country", data={"csrf": tok, "country": "es"})
    assert [(q["action"], q.get("hostname") or q.get("country")) for q in requests_sent()] == \
        [("tailscale", "amonavision3"), ("country", "ES")]


def test_exit(client):
    tok, _ = csrf(client)
    assert "Saliendo" in client.post("/exit", data={"csrf": tok}).get_data(as_text=True)
    assert [q["action"] for q in requests_sent()] == ["exit_setup"]


@pytest.mark.parametrize("path", ["/generate_204", "/hotspot-detect.html", "/connecttest.txt", "/x/y"])
def test_captive_portal_redirects_everything_else(client, path):
    r = client.get(path)
    assert r.status_code == 302 and r.headers["Location"] == "http://10.42.0.1/"


def test_daemon_result_is_shown_once(client):
    st = common.read_state()
    st["last_result"] = {"action": "wifi", "ok": False, "code": "no_connect", "ssid": "Casa", "at": 5}
    common.write_json(common.state_path(), st)
    first = csrf(client)[1]
    assert "No se pudo conectar a «Casa»" in first
    assert "No se pudo conectar" not in csrf(client)[1]


def test_runs_as_a_script_like_the_unit_does():
    """`python web/setup_portal.py` must import the app/ package, not web/app.py (the dashboard)."""
    import subprocess
    import sys
    from conftest import PROJECT_ROOT
    p = subprocess.run([sys.executable, "web/setup_portal.py", "--help"], cwd=PROJECT_ROOT,
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    assert "--port" in p.stdout
