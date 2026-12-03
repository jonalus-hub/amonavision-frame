"""Viewer edge cases for the Wi-Fi set-up combo and cards (uses test_viewer_setup's fixtures)."""

import pytest

pygame = pytest.importorskip("pygame")

from test_viewer_setup import STATE, app, requests_sent, set_state, viewer_mod  # noqa: F401,E402


def test_a_lost_release_cannot_fire_the_combo_with_one_button(app):
    # ← was pressed an hour ago and its release got lost (a flaky button board)
    app._held_keys = {pygame.K_LEFT: 1000.0}
    app._setup_key_down(pygame.K_RIGHT)
    right = app._held_keys[pygame.K_RIGHT]
    app._check_setup_combo(right + 30)
    assert requests_sent() == [], "only → was really held"


def test_both_pressed_together_still_works(app):
    app._setup_key_down(pygame.K_LEFT)
    app._setup_key_down(pygame.K_RIGHT)
    app._check_setup_combo(max(app._held_keys.values()) + 10.5)
    assert requests_sent() == ["enter_setup"]


def test_combo_during_an_offline_hotspot_asks_for_the_full_screen_card(app):
    set_state({**STATE, "reason": "offline"})
    app._poll_setup_state()
    app._setup_key_down(pygame.K_LEFT)
    app._setup_key_down(pygame.K_RIGHT)
    app._check_setup_combo(max(app._held_keys.values()) + 11)
    assert requests_sent() == ["enter_setup"]


def test_junk_state_file_is_harmless(app):
    from app.netsetup import common
    common.state_path().parent.mkdir(parents=True, exist_ok=True)
    for text in ("", "[]", "{bad", '{"mode": "hotspot"}', '{"mode": "hotspot", "ssid": 5, "password": ["x"]}'):
        common.state_path().write_text(text)
        app._poll_setup_state()
        app.draw()


def test_combo_uses_a_steady_clock_not_the_wall_clock(app, monkeypatch):
    import viewer
    # NTP jumps the wall clock forward a month while both buttons are tapped: no set-up
    app._setup_key_down(pygame.K_LEFT)
    app._setup_key_down(pygame.K_RIGHT)
    assert abs(app._held_keys[pygame.K_LEFT] - viewer.time.monotonic()) < 5, "stamped on the steady clock"
    monkeypatch.setattr(viewer.time, "time", lambda: 4_000_000_000.0)
    app._check_setup_combo(viewer.time.monotonic())
    assert requests_sent() == []


def test_combo_on_a_frame_without_the_set_up_daemon(app, monkeypatch):
    from app.netsetup import common
    monkeypatch.setattr(common, "RUN_DIR", __import__("pathlib").Path("/proc/no-such-dir"))
    app._setup_key_down(pygame.K_LEFT)
    app._setup_key_down(pygame.K_RIGHT)
    app._check_setup_combo(max(app._held_keys.values()) + 11)
    assert "not available" in app._setup_feedback[0]
