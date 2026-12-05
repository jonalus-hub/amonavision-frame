"""The viewer while the Wi-Fi set-up hotspot is up: screen cards, buttons, the combo."""

import json
from pathlib import Path

import pytest

pygame = pytest.importorskip("pygame")

from app.netsetup import common, screen  # noqa: E402

W, H = 1024, 600
PHOTO = (40, 90, 160)
STATE = {"mode": "hotspot", "reason": "manual", "ssid": "AmonaVision-d73d", "password": "abcd2345ef",
         "scan": [], "saved": [], "tailscale": {}}


class StubCache:
    cache_dir = Path("/nonexistent-cache")

    def __init__(self, *a, **k):
        pass

    def get_path(self, p):
        return Path(p)

    def prefetch_session(self, *a, **k):
        pass

    def cleanup(self):
        pass


@pytest.fixture(scope="module")
def viewer_mod(tmp_path_factory):
    import viewer
    viewer.SETTINGS.update(fullscreen=False, window_width=W, window_height=H)
    viewer.DB_PATH = tmp_path_factory.mktemp("db") / "viewer.db"
    viewer.PrefetchCache = StubCache
    return viewer


@pytest.fixture
def app(viewer_mod, tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RUN_DIR", tmp_path / "run")
    a = viewer_mod.ViewerApp()
    img = pygame.Surface((W, H))
    img.fill(PHOTO)
    a.current_image, a.img_x, a.img_y = img.convert(), 0, 0
    a.current_session = {"id": 1}
    a.state = "WAITING_ACTION"
    yield a
    pygame.display.quit()


def set_state(st):
    common.write_json(common.state_path(), st)


def requests_sent():
    d = common.requests_dir()
    return [json.loads(p.read_text())["action"] for p in sorted(d.glob("*.json"))] if d.exists() else []


def test_no_daemon_means_nothing_on_screen(app):
    app._poll_setup_state()
    app.draw()
    assert app._setup_state is None and app.screen.get_at((W // 2, H // 2))[:3] == PHOTO


def test_manual_set_up_covers_the_screen_with_a_qr_code(app):
    set_state(STATE)
    app._poll_setup_state()
    app.draw()
    assert app.screen.get_at((10, 10))[:3] == screen.PANEL
    whites = sum(app.screen.get_at((x, H // 2))[:3] == screen.WHITE for x in range(W // 2, W))
    assert whites > 50, "QR code on the right half"


def test_offline_hotspot_keeps_the_slideshow_with_a_corner_card(app):
    set_state({**STATE, "reason": "offline"})
    app._poll_setup_state()
    app.draw()
    assert app.screen.get_at((W // 2, H // 2))[:3] == PHOTO
    assert app.screen.get_at((W - 40, H - 40))[:3] != PHOTO


def test_connecting_pill(app):
    set_state({**STATE, "mode": "connecting"})
    app._poll_setup_state()
    app.draw()
    assert app.screen.get_at((W // 2, H // 2))[:3] == PHOTO
    assert app.screen.get_at((W // 2, int(H * 0.9)))[:3] != PHOTO


def test_normal_state_is_ignored_and_changes_trigger_a_redraw(app):
    set_state({"mode": "normal", "ssid": None})
    app._poll_setup_state()
    assert app._setup_state is None
    app._needs_redraw = False
    set_state(STATE)
    app._poll_setup_state()
    assert app._needs_redraw and app._setup_state["ssid"] == "AmonaVision-d73d"


def test_end_of_set_up_says_which_network_the_frame_is_on(app, viewer_mod):
    import time
    set_state({**STATE, "mode": "connecting"})
    app._poll_setup_state()
    set_state({"mode": "normal", "back": {"online": True, "ssid": "Pixel_6581", "at": int(time.time())}})
    app._poll_setup_state()
    text, until = app._setup_feedback
    assert text == "Connected to Pixel_6581"
    assert until - time.time() == pytest.approx(viewer_mod.SETUP_CONNECTED_SECONDS, abs=1)
    app.draw()
    assert app.screen.get_at((W // 2, H // 2))[:3] != PHOTO, "the message is on screen"


def test_end_of_set_up_without_network_and_stale_notes(app):
    import time
    set_state(STATE)
    app._poll_setup_state()
    set_state({"mode": "normal", "back": {"online": False, "ssid": None, "at": int(time.time())}})
    app._poll_setup_state()
    assert app._setup_feedback[0] == "Not connected to any Wi-Fi"
    app._setup_feedback = None
    # the viewer starts while the daemon's note is from an older set-up: nothing to say
    set_state({"mode": "normal", "back": {"online": True, "ssid": "Casa", "at": int(time.time()) - 3600}})
    app._poll_setup_state()
    assert app._setup_feedback is None
    set_state(STATE)
    app._poll_setup_state()
    set_state({"mode": "normal", "back": {"online": True, "ssid": "Casa", "at": int(time.time()) - 3600}})
    app._poll_setup_state()
    assert app._setup_feedback is None
    set_state(STATE)
    app._poll_setup_state()
    set_state({"mode": "unknown"})                     # daemon stopped: no note at all
    app._poll_setup_state()
    assert app._setup_feedback is None


def test_buttons_are_swallowed_only_by_the_full_screen_card(app):
    assert app._setup_key_down(pygame.K_SPACE) is False
    set_state({**STATE, "reason": "offline"})
    app._poll_setup_state()
    assert app._setup_key_down(pygame.K_SPACE) is False
    set_state(STATE)
    app._poll_setup_state()
    assert app._setup_key_down(pygame.K_SPACE) is True


def test_holding_both_arrows_10_s_opens_then_closes_set_up(app):
    t0 = 1000.0
    app._held_keys = {pygame.K_LEFT: t0, pygame.K_RIGHT: t0 + 0.3}
    app._check_setup_combo(t0 + 9)
    assert requests_sent() == []
    app._check_setup_combo(t0 + 10.4)
    app._check_setup_combo(t0 + 15)                      # still held: only once
    assert requests_sent() == ["enter_setup"]
    assert "Opening" in app._setup_feedback[0]
    app._setup_key_up(pygame.K_LEFT)
    app._setup_key_up(pygame.K_RIGHT)
    assert app._setup_combo_fired is False
    set_state(STATE)
    app._poll_setup_state()
    app._setup_key_down(pygame.K_LEFT)
    app._setup_key_down(pygame.K_RIGHT)
    now = max(app._held_keys.values())
    app._check_setup_combo(now + 11)
    assert requests_sent()[-1] == "exit_setup"


def test_one_arrow_alone_does_nothing(app):
    app._held_keys = {pygame.K_LEFT: 0.0}
    app._check_setup_combo(100.0)
    assert requests_sent() == [] and not app._setup_combo_fired


@pytest.mark.parametrize("size", [(1024, 600), (1920, 1280), (800, 480)])
def test_cards_fit_any_screen_even_with_a_long_ssid(size):
    surf = pygame.Surface(size)
    st = {**STATE, "ssid": "AmonaVision-" + "x" * 20}
    for reason in ("manual", "offline"):
        screen.draw(surf, {**st, "reason": reason}, lambda s: pygame.font.SysFont(None, s))
    screen.draw(surf, {**st, "mode": "connecting"}, lambda s: pygame.font.SysFont(None, s))


def test_qr_code_is_square_and_within_size():
    pytest.importorskip("segno")
    q = screen.qr_surface(common.wifi_qr_payload("AmonaVision-d73d", "abcd2345ef"), 300)
    assert q.get_width() == q.get_height() <= 300 and q.get_width() >= 150
