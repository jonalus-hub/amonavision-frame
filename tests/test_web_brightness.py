"""Brightness: the shared rules (app/brightness.py) and the dashboard's /brightness page
(web/app.py, with Flask's test client), down to the viewer applying what it saves."""

import base64
import importlib
import json

import pytest

from app import brightness

PASSWORD = "test-dashboard-pw"


# --- the rules -------------------------------------------------------------------------------
def test_defaults_when_there_is_no_file(tmp_path):
    assert brightness.load(tmp_path / "missing.json") == brightness.DEFAULTS
    (tmp_path / "bad.json").write_text("{not json")
    assert brightness.load(tmp_path / "bad.json") == brightness.DEFAULTS


def test_save_is_atomic_and_round_trips(tmp_path):
    f = tmp_path / "brightness.json"
    data = {**brightness.DEFAULTS, "level": 35}
    brightness.save(data, f)
    assert brightness.load(f) == data
    assert not (tmp_path / "brightness.json.tmp").exists(), "written to a temporary file, then renamed"


@pytest.mark.parametrize("hhmm, level", [("06:59", 20), ("07:00", 90), ("12:00", 90), ("21:59", 90),
                                         ("22:00", 20), ("23:59", 20), ("00:00", 20)])
def test_auto_follows_day_and_night(hhmm, level):
    data = {**brightness.DEFAULTS, "auto": True, "day_level": 90, "night_level": 20}
    assert brightness.level_at(data, hhmm) == level


def test_manual_ignores_the_clock_and_levels_are_clamped():
    assert brightness.level_at({**brightness.DEFAULTS, "level": 55}, "23:00") == 55
    assert brightness.level_at({**brightness.DEFAULTS, "level": 140}, "12:00") == 100
    assert brightness.level_at({**brightness.DEFAULTS, "level": -5}, "12:00") == 0


@pytest.mark.parametrize("value, ok", [("07:00", True), ("23:59", True), ("00:00", True), ("24:00", False),
                                       ("7:00", False), ("07:60", False), ("", False), ("noon", False)])
def test_valid_time(value, ok):
    assert brightness.valid_time(value) is ok


# --- the dashboard page ----------------------------------------------------------------------------
@pytest.fixture
def web(tmp_path, monkeypatch):
    pytest.importorskip("flask")
    monkeypatch.setenv("WEB_PASSWORD", PASSWORD)
    mod = importlib.import_module("web.app")
    monkeypatch.setattr(mod, "BRIGHTNESS_FILE", tmp_path / "brightness.json")
    mod.app.config["TESTING"] = True
    return mod


def auth(password=PASSWORD):
    return {"Authorization": "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()}


def saved(web):
    return json.loads(web.BRIGHTNESS_FILE.read_text())


def test_page_needs_the_password(web):
    c = web.app.test_client()
    assert c.get("/brightness").status_code == 401
    assert c.get("/brightness", headers=auth("wrong")).status_code == 401
    assert c.post("/brightness", data={"mode": "manual", "level": "10"}).status_code == 401
    assert not web.BRIGHTNESS_FILE.exists(), "nothing written without the password"


def test_page_shows_the_current_settings(web):
    brightness.save({**brightness.DEFAULTS, "level": 42}, web.BRIGHTNESS_FILE)
    html = web.app.test_client().get("/brightness", headers=auth()).get_data(as_text=True)
    assert "42&nbsp;%" in html and 'name="level" min="0" max="100" step="1" value="42"' in html
    assert 'href="/brightness" class="on"' in html, "in the menu, highlighted"


def test_manual_level_is_saved(web):
    c = web.app.test_client()
    r = c.post("/brightness", data={"mode": "manual", "level": "35"}, headers=auth(), follow_redirects=True)
    assert r.status_code == 200 and "Brightness saved: 35 % now" in r.get_data(as_text=True)
    assert saved(web)["auto"] is False and saved(web)["level"] == 35


def test_automatic_settings_are_saved(web):
    c = web.app.test_client()
    form = {"mode": "auto", "level": "80", "day_level": "90", "night_level": "15",
            "day_start": "06:30", "night_start": "21:45"}
    c.post("/brightness", data=form, headers=auth())
    assert saved(web) == {**brightness.DEFAULTS, "auto": True, "level": 80, "day_level": 90,
                          "night_level": 15, "day_start": "06:30", "night_start": "21:45"}


def test_bad_values_change_nothing(web):
    brightness.save({**brightness.DEFAULTS, "level": 60}, web.BRIGHTNESS_FILE)
    c = web.app.test_client()
    for form in ({"mode": "manual", "level": "150"}, {"mode": "manual", "level": "abc"},
                 {"mode": "auto", "day_start": "25:00", "night_start": "22:00"},
                 {"mode": "auto", "day_start": "08:00", "night_start": "08:00"},
                 {"mode": "sideways", "level": "10"}):
        r = c.post("/brightness", data=form, headers=auth(), follow_redirects=True)
        assert 'class="flash error"' in r.get_data(as_text=True), form
        assert saved(web)["level"] == 60 and saved(web)["auto"] is False, form


def test_other_settings_in_the_file_are_kept(web):
    brightness.save({**brightness.DEFAULTS, "night_level": 5, "extra": "kept"}, web.BRIGHTNESS_FILE)
    web.app.test_client().post("/brightness", data={"mode": "manual", "level": "70"}, headers=auth())
    assert saved(web)["night_level"] == 5 and saved(web)["extra"] == "kept" and saved(web)["level"] == 70


def test_the_viewer_applies_what_the_page_saves(web, tmp_path):
    """The page and the viewer agree on the file and its meaning."""
    pygame = pytest.importorskip("pygame")
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    web.app.test_client().post("/brightness", data={"mode": "manual", "level": "30"}, headers=auth())

    class Viewer:          # just the brightness part of ViewerApp, on the page's file
        _brightness = 100
        _brightness_mtime = 0.0
        _brightness_data = None
        _needs_redraw = False

    import viewer
    v = Viewer()
    v._brightness_file = web.BRIGHTNESS_FILE
    pygame.display.init()
    v._dim_overlay = pygame.Surface((4, 4))
    viewer.ViewerApp._update_brightness(v)
    assert v._brightness == 30 and v._dim_overlay.get_alpha() == int((1 - 0.30) * 255)
    viewer.ViewerApp._update_brightness(v)
    assert v._brightness == 30, "and it stays (the brightness fix)"
