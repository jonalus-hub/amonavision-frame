"""Small overlays of the viewer:
- how a voice reply's sending went, in the middle of the screen: a paper plane
  while it is being sent, a green check once sent, a red "!" if it failed;
- optionally (config.txt [Overlay] media_badge = True) a small photo or video
  icon in the bottom-left corner, saying what the session on screen is."""

import configparser
import time

import pytest

from conftest import PROJECT_ROOT

pygame = pytest.importorskip("pygame")

W, H = 1024, 600
PHOTO = (40, 90, 160)


@pytest.fixture
def app(tmp_path):
    import viewer
    viewer.SETTINGS.update(fullscreen=False, window_width=W, window_height=H, media_badge=False)
    viewer.DB_PATH = tmp_path / "viewer.db"
    a = viewer.ViewerApp()
    img = pygame.Surface((W, H))
    img.fill(PHOTO)
    a.current_image, a.img_x, a.img_y = img.convert(), 0, 0
    a.current_session = {"id": 1}
    a.state = "WAITING_ACTION"
    yield a
    viewer.SETTINGS["media_badge"] = False
    pygame.display.quit()


def colour(app, x, y):
    return tuple(app.screen.get_at((int(x), int(y)))[:3])


# --- voice reply status ------------------------------------------------------------
def show(app, status, age=0.0):
    app.send_status, app.send_status_time = status, time.time() - age
    app.screen.fill(PHOTO)
    app._draw_send_status()
    return W // 2, H // 2, app._ui.send_status_size


def test_sent_is_a_green_check_in_the_middle(app):
    cx, cy, sz = show(app, "sent")
    c = colour(app, cx - sz * 0.3, cy)
    assert c[1] > 120 and c[1] > c[0] + 40 and c[1] > c[2] + 40, "green disc"
    assert colour(app, 40, H - 40) == PHOTO, "nothing in the corner"


def test_sending_is_a_paper_plane_on_a_dark_disc(app):
    cx, cy, sz = show(app, "sending")
    inside = [colour(app, cx + dx, cy + dy) for dx in range(-sz // 2 + 3, sz // 2 - 3, 3) for dy in (-sz // 4, 0, sz // 4)]
    assert any(min(c) > 120 for c in inside), "the white plane (it fades in and out: at least 150/255)"
    assert any(sum(c) < 150 for c in inside), "on a dark disc"


def test_error_is_a_red_disc(app):
    cx, cy, sz = show(app, "error")
    c = colour(app, cx - sz * 0.35, cy)
    assert c[0] > 120 and c[1] < 80 and c[2] < 100


def test_sent_and_error_clear_after_three_seconds_sending_stays(app):
    for status in ("sent", "error"):
        show(app, status, age=3.5)
        assert app.send_status is None
    show(app, "sending", age=60)
    assert app.send_status == "sending", "until the send finishes"


# --- photo / video badge --------------------------------------------------------------
def badge(app, video, enabled=True, state="WAITING_ACTION"):
    import viewer
    viewer.SETTINGS["media_badge"] = enabled
    app.video_path = "clip.mp4" if video else None
    app.state = state
    app.screen.fill(PHOTO)
    app._draw_media_badge()
    ui = app._ui
    x, y = ui.media_badge_margin, H - ui.media_badge_margin - ui.media_badge_size
    return [colour(app, x + dx, y + dy) for dx in range(0, ui.media_badge_size, 2) for dy in range(0, ui.media_badge_size, 2)]


def test_badge_is_off_by_default(app):
    assert all(c == PHOTO for c in badge(app, video=False, enabled=False))
    assert all(c == PHOTO for c in badge(app, video=True, enabled=False))


def test_badge_shows_a_photo_or_a_video_icon_bottom_left(app):
    photo, video = badge(app, video=False), badge(app, video=True)
    for px in (photo, video):
        assert any(sum(c) < 200 for c in px), "dark disc"
        assert any(min(c) > 200 for c in px), "white icon"
    assert photo != video, "different icons"
    assert colour(app, W // 2, H // 2) == PHOTO and colour(app, W - 30, H - 30) == PHOTO, "only in that corner"
    ui = app._ui
    assert ui.media_badge_size < 0.1 * H, "small"


def test_badge_needs_a_session_on_screen(app):
    app.current_session = None
    assert all(c == PHOTO for c in badge(app, video=False))


def test_badge_in_the_frames_drawing_only_with_a_session_state(app):
    import viewer
    viewer.SETTINGS["media_badge"] = True
    app.video_path = None
    corner = (app._ui.media_badge_margin + app._ui.media_badge_size // 2,
              H - app._ui.media_badge_margin - app._ui.media_badge_size // 2)
    app.state = "WAITING_ACTION"
    app.draw()
    assert colour(app, *corner) != PHOTO
    app.state, app.last_viewed_image = "IDLE", None
    app.draw()
    assert app.screen.get_at(corner)[:3] == (0, 0, 0), "no badge on the idle screen"


def test_option_in_config_and_dashboard():
    import viewer
    cfg = configparser.ConfigParser()
    cfg.read(PROJECT_ROOT / "config.txt")
    assert cfg.getboolean("Overlay", "media_badge") is False, "default: off"
    assert '("Overlay", "media_badge", "bool", "checkbox")' in (PROJECT_ROOT / "web" / "app.py").read_text()
    assert viewer._parse_settings(cfg)["media_badge"] is False
    cfg["Overlay"]["media_badge"] = "True"
    assert viewer._parse_settings(cfg)["media_badge"] is True
    del cfg["Overlay"]["media_badge"]                     # a frame whose config.txt predates it
    assert viewer._parse_settings(cfg)["media_badge"] is False
    assert "send_status_corner" not in (PROJECT_ROOT / "config.txt").read_text()
