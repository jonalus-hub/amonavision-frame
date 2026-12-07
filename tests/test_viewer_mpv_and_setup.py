"""mpv video + Wi-Fi set-up together (both features meet in viewer._on_key_down)."""

import pytest

pygame = pytest.importorskip("pygame")
pytest.importorskip("ffpyplayer")

from app.netsetup import common  # noqa: E402
from test_viewer_video import _mpv_first_frame, _press, make_app, viewer_mod  # noqa: F401,E402


def test_combo_pressed_during_an_mpv_video_still_opens_set_up(make_app, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RUN_DIR", tmp_path / "netsetup")
    app, calls, (h,) = make_app("mpv")
    app._handoff.driver = "kmsdrm"
    _press(app, pygame.K_SPACE, via_gpio=False)
    _mpv_first_frame(h)
    app._mpv_tick()
    # both arrows through the GPIO queue, as on the frame while mpv owns the screen
    app._gpio_queue.put((pygame.KEYDOWN, pygame.K_LEFT))
    app._mpv_tick()                                 # ← stops mpv (as always) and is tracked
    app._on_key_down(pygame.K_RIGHT)
    assert set(app._held_keys) == {pygame.K_LEFT, pygame.K_RIGHT}
    assert app._mpv is None and pygame.display.get_init()
    app._check_setup_combo(max(app._held_keys.values()) + 10.5)
    reqs = [p.name for p in common.requests_dir().glob("*.json")]
    assert len(reqs) == 1 and "Opening" in app._setup_feedback[0]


def test_full_screen_set_up_swallows_play_so_no_mpv_starts(make_app, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RUN_DIR", tmp_path / "netsetup")
    app, calls, (h,) = make_app("mpv")
    common.write_json(common.state_path(), {"mode": "hotspot", "reason": "manual",
                                            "ssid": "AmonaVision-1", "password": "abcd2345ef"})
    app._poll_setup_state()
    _press(app, pygame.K_SPACE, via_gpio=False)
    assert h.cmds == [] and app.state == "WAITING_ACTION" and calls == []
