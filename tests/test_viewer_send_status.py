"""The viewer shows how a voice reply's sending went: a paper plane while it is
being sent, a green check once sent, a red "!" if it failed. Big in the middle of
the screen, or small in the bottom-left corner (config.txt [Overlay]
send_status_corner = True)."""

import configparser

import pytest

from conftest import PROJECT_ROOT

pygame = pytest.importorskip("pygame")

W, H = 1024, 600
PHOTO = (40, 90, 160)


@pytest.fixture
def app(tmp_path):
    import viewer
    viewer.SETTINGS.update(fullscreen=False, window_width=W, window_height=H, send_status_corner=False)
    viewer.DB_PATH = tmp_path / "viewer.db"
    a = viewer.ViewerApp()
    img = pygame.Surface((W, H))
    img.fill(PHOTO)
    a.current_image, a.img_x, a.img_y = img.convert(), 0, 0
    a.current_session = {"id": 1}
    a.state = "WAITING_ACTION"
    yield a
    viewer.SETTINGS["send_status_corner"] = False
    pygame.display.quit()


def show(app, status, corner=False, age=0.0):
    import time
    import viewer
    viewer.SETTINGS["send_status_corner"] = corner
    app.send_status, app.send_status_time = status, time.time() - age
    app.screen.fill(PHOTO)
    app._draw_send_status()
    return app._send_status_box()


def colour(app, x, y):
    return tuple(app.screen.get_at((int(x), int(y)))[:3])


def greenish(c):
    return c[1] > 120 and c[1] > c[0] + 40 and c[1] > c[2] + 40


def test_sent_is_a_green_check_in_the_middle_by_default(app):
    cx, cy, sz = show(app, "sent")
    assert (cx, cy) == (W // 2, H // 2) and sz == app._ui.send_status_size
    assert greenish(colour(app, cx - sz * 0.3, cy)), "green disc"
    assert colour(app, 40, H - 40) == PHOTO, "nothing in the corner"


def test_sending_is_a_paper_plane_on_a_dark_disc(app):
    cx, cy, sz = show(app, "sending")
    inside = [colour(app, cx + dx, cy + dy) for dx in range(-sz // 2 + 3, sz // 2 - 3, 3) for dy in (-sz // 4, 0, sz // 4)]
    assert any(c[0] > 200 and c[1] > 200 and c[2] > 200 for c in inside), "the white plane"
    assert any(sum(c) < 150 for c in inside), "on a dark disc"


def test_error_is_a_red_disc(app):
    cx, cy, sz = show(app, "error")
    c = colour(app, cx - sz * 0.35, cy)
    assert c[0] > 120 and c[1] < 80 and c[2] < 100


@pytest.mark.parametrize("status", ["sending", "sent", "error"])
def test_corner_option_draws_it_small_bottom_left(app, status):
    big = app._ui.send_status_size
    cx, cy, sz = show(app, status, corner=True)
    assert sz < big * 0.6, "small"
    assert cx - sz / 2 > 0 and cx + sz / 2 < W * 0.2, "left"
    assert cy + sz / 2 < H and cy - sz / 2 > H * 0.8, "bottom"
    assert colour(app, W // 2, H // 2) == PHOTO, "the middle stays clear"
    drawn = [colour(app, cx + dx, cy + dy) for dx in range(-sz // 3, sz // 3 + 1, 2) for dy in range(-sz // 3, sz // 3 + 1, 2)]
    assert sum(c != PHOTO for c in drawn) > len(drawn) / 3, "and it is there"


def test_sent_and_error_clear_after_three_seconds_sending_stays(app):
    for status in ("sent", "error"):
        show(app, status, age=3.5)
        assert app.send_status is None
    show(app, "sending", age=60)
    assert app.send_status == "sending", "until the send finishes"


def test_option_in_config_and_dashboard():
    cfg = configparser.ConfigParser()
    cfg.read(PROJECT_ROOT / "config.txt")
    assert cfg.getboolean("Overlay", "send_status_corner") is False, "default: in the middle"
    assert '("Overlay", "send_status_corner", "bool", "checkbox")' in (PROJECT_ROOT / "web" / "app.py").read_text()
    import viewer
    assert viewer._parse_settings(cfg)["send_status_corner"] is False
    cfg["Overlay"]["send_status_corner"] = "True"
    assert viewer._parse_settings(cfg)["send_status_corner"] is True
    del cfg["Overlay"]["send_status_corner"]                 # a frame whose config.txt predates it
    assert viewer._parse_settings(cfg)["send_status_corner"] is False
