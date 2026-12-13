"""Two quick PLAY presses stop the slideshow on what is on screen.

- No auto-advance while stopped; ← / → still move, and after a slideshow interval
  without a press the frame goes back to the session that was stopped.
- "Slideshow stopped" / "Slideshow resumed" in the middle of the screen for a few
  seconds, with the pause sign / play sign.
- A video stays on its cover: the double press doesn't start it, and stops it if it
  was playing.
- The pause sign bottom-left, where the photo/video badge goes.
- Two more quick presses resume.
- A single press plays / stops, once the double-click window has passed (so the
  first press of a double never starts a video).
- The time on screen while stopped doesn't count for the scoring (dwell).
"""

import time

import pytest

pygame = pytest.importorskip("pygame")
pytest.importorskip("ffpyplayer")

from test_viewer_video import (OTHER, SESSION, W, H, FakeMediaPlayer, _mpv_first_frame, _press,  # noqa: F401,E402
                               make_app, viewer_mod)


def tap(app):
    """One PLAY press: down, then up."""
    app._on_key_down(pygame.K_SPACE)
    app._on_key_up(pygame.K_SPACE)


def double_press(app):
    """Two PLAY presses in a row, well inside the double-click window."""
    tap(app)
    tap(app)


def stop(app):
    double_press(app)
    assert app._slideshow_locked


def settle(app, viewer_mod):
    """Let a single press's double-click window run out, as the main loop does."""
    app._check_play_click(time.monotonic() + viewer_mod.PLAY_DOUBLE_CLICK_SECONDS + 0.01)


def test_a_single_press_plays_only_after_the_window(make_app, viewer_mod):
    app, calls, _ = make_app()
    app._on_key_down(pygame.K_SPACE)
    app._on_key_up(pygame.K_SPACE)
    assert app.state == "WAITING_ACTION" and FakeMediaPlayer.made == [], "not on the release"
    app._check_play_click(time.monotonic() + viewer_mod.PLAY_DOUBLE_CLICK_SECONDS / 2)
    assert app.state == "WAITING_ACTION", "a second press could still come"
    settle(app, viewer_mod)
    assert app.state == "PLAYING"


def test_the_loop_wakes_in_time_for_a_waiting_press(make_app, viewer_mod):
    app, calls, _ = make_app()
    assert app._play_wait_ms() == 1000, "nothing waiting: the usual 1 s"
    tap(app)
    assert 1 <= app._play_wait_ms() <= viewer_mod.PLAY_DOUBLE_CLICK_SECONDS * 1000 + 1
    app._play_click_at -= viewer_mod.PLAY_DOUBLE_CLICK_SECONDS + 1
    assert app._play_wait_ms() == 1


def test_double_press_on_a_video_stops_it_on_its_cover(make_app, viewer_mod):
    app, calls, _ = make_app()
    double_press(app)
    assert app._slideshow_locked and app.state == "WAITING_ACTION"
    assert FakeMediaPlayer.made == [], "the video is not played"
    settle(app, viewer_mod)
    assert app.state == "WAITING_ACTION", "nothing left waiting from the double press"
    assert ("lock", "play", "WAITING_ACTION") in calls


def test_double_press_while_a_video_plays_stops_it(make_app, viewer_mod):
    app, calls, _ = make_app()
    _press(app, pygame.K_SPACE, via_gpio=False)
    assert app.state == "PLAYING"
    double_press(app)
    assert app._slideshow_locked and app.state == "WAITING_ACTION"
    assert FakeMediaPlayer.made[-1].closed and app.video_player is None


def test_double_press_during_an_mpv_video_stops_it(make_app, viewer_mod):
    app, calls, (h,) = make_app("mpv")
    _press(app, pygame.K_SPACE, via_gpio=False)
    _mpv_first_frame(h)
    app._mpv_tick()
    assert app._mpv is not None
    app._gpio_queue.put((pygame.KEYDOWN, pygame.K_SPACE))
    app._gpio_queue.put((pygame.KEYUP, pygame.K_SPACE))
    app._gpio_queue.put((pygame.KEYDOWN, pygame.K_SPACE))
    app._gpio_queue.put((pygame.KEYUP, pygame.K_SPACE))
    app._mpv_tick()
    assert app._slideshow_locked and app.state == "WAITING_ACTION"
    assert (["quit"], None) in h.sent and app._mpv is None


def test_two_more_presses_resume_and_the_slideshow_moves_on(make_app, viewer_mod):
    app, calls, _ = make_app()
    stop(app)
    assert not app._auto_advance_due(time.time() + 3600), "no auto-advance while stopped"
    double_press(app)
    assert not app._slideshow_locked and ("unlock", "play", "WAITING_ACTION") in calls
    assert not app._auto_advance_due(time.time() + 1), "a whole interval after resuming"
    assert app._auto_advance_due(time.time() + app.slideshow_interval + 1)


def test_presses_further_apart_than_the_window_are_not_a_double(make_app, viewer_mod):
    app, calls, _ = make_app()
    tap(app)
    app._play_click_at -= viewer_mod.PLAY_DOUBLE_CLICK_SECONDS + 0.1   # the first one was long ago
    tap(app)
    assert not app._slideshow_locked, "two singles, not a stop"
    assert app._play_click_at is not None, "the second one is waiting for its own window"


def test_a_third_press_after_a_double_starts_a_new_count(make_app, viewer_mod):
    app, calls, _ = make_app()
    stop(app)                             # stopped
    double_press(app)                     # resumed
    tap(app)                              # a lone press after that: a single again
    assert not app._slideshow_locked and app._play_click_at is not None


@pytest.fixture
def photo_session(tmp_path):
    """The stopped session as the database gives it back: a photo with a real file."""
    img = tmp_path / "stopped.png"
    surf = pygame.Surface((80, 60))
    surf.fill((200, 40, 40))
    pygame.image.save(surf, str(img))
    return {"id": 1, "type": "PHOTO", "status": "READ",
            "files": [{"file_path": str(img), "file_type": "IMAGE"}]}


def test_arrows_move_then_it_goes_back_to_the_stopped_session(make_app, viewer_mod, photo_session):
    app, calls, _ = make_app()
    asked = []
    app.db.get_session_by_id = lambda sid: asked.append(sid) or dict(photo_session)
    stop(app)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert app.current_session["id"] == OTHER["id"] and ("revisit", OTHER["id"]) in calls
    assert app._slideshow_locked and not app._auto_advance_due(time.time() + 3600)
    moved_at = app.slide_start_time
    assert not app._lock_return_due(moved_at + app.slideshow_interval - 1)
    assert app._lock_return_due(moved_at + app.slideshow_interval + 1)
    app._return_to_locked_session()
    assert asked == [1], "read back from the database (current data)"
    assert app.current_session["id"] == 1 and app.current_image is not None
    assert app._slideshow_locked and app.state == "WAITING_ACTION"
    assert not app._lock_return_due(time.time() + 3600), "already there: nothing to do"
    assert not app._auto_advance_due(time.time() + 3600)


def test_no_going_back_while_something_plays(make_app, viewer_mod):
    app, calls, _ = make_app()
    stop(app)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app.state = "PLAYING"                 # e.g. the voice note of the session arrowed to
    assert not app._lock_return_due(time.time() + 3600)


def test_arrowing_back_to_the_stopped_session_by_hand(make_app, viewer_mod):
    app, calls, _ = make_app()
    stop(app)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app.load_session(dict(SESSION))       # ← back to the stopped one
    assert app.current_session["id"] == SESSION["id"]
    assert not app._lock_return_due(time.time() + 3600)


def test_stopped_session_deleted_meanwhile_resumes_where_it_is(make_app, viewer_mod):
    app, calls, _ = make_app()
    app.db.get_session_by_id = lambda sid: None
    stop(app)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app._return_to_locked_session()
    assert not app._slideshow_locked and app.current_session["id"] == OTHER["id"]
    assert app._stop_notice[0] is False, "says it resumed"
    assert app._auto_advance_due(time.time() + app.slideshow_interval + 1), "the slideshow goes on"


def test_a_db_error_keeps_it_stopped_and_tries_again_later(make_app, viewer_mod):
    app, calls, _ = make_app()

    def boom(sid):
        raise RuntimeError("database is locked")
    app.db.get_session_by_id = boom
    stop(app)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app.slide_start_time -= app.slideshow_interval + 1
    app._return_to_locked_session()
    assert app._slideshow_locked and app.current_session["id"] == OTHER["id"]
    assert not app._lock_return_due(time.time() + 1), "a whole interval before the next try"
    assert app._lock_return_due(time.time() + app.slideshow_interval + 1)


def test_stopped_session_whose_file_is_gone_resumes_and_moves_on(make_app, viewer_mod):
    app, calls, _ = make_app()
    app.db.get_session_by_id = lambda sid: {"id": 1, "type": "PHOTO", "status": "READ",
                                           "files": [{"file_path": "/nonexistent/x.jpg", "file_type": "IMAGE"}]}
    shown = []
    app.load_next_valid_session = lambda: shown.append("next") or app.load_session(dict(OTHER))
    stop(app)
    app.current_session = dict(OTHER)     # arrowed away
    app._return_to_locked_session()
    assert ("delete", 1) in calls and not app._slideshow_locked and shown == ["next"]


def _centre(app):
    box = pygame.Rect(W // 2 - 60, H // 2 - 60, 120, 120)
    app.current_image.fill((90, 140, 200))
    app.draw()
    return pygame.image.tobytes(app.screen.subsurface(box), "RGB")


def test_stop_and_resume_say_so_in_the_middle(make_app, viewer_mod):
    app, calls, _ = make_app()
    plain = _centre(app)
    stop(app)
    assert app._stop_notice[0] is True
    assert app._stop_notice[1] == pytest.approx(time.time() + viewer_mod.STOP_NOTICE_SECONDS, abs=1)
    stopped = _centre(app)
    double_press(app)
    assert app._stop_notice[0] is False
    resumed = _centre(app)
    assert len({plain, stopped, resumed}) == 3, "a card in the middle, a different one each way"


def test_the_notice_goes_away_after_a_few_seconds(make_app, viewer_mod):
    app, calls, _ = make_app()
    plain = _centre(app)
    stop(app)
    settle(app, viewer_mod)
    assert app._stop_notice is not None, "still showing"
    app._stop_notice = (True, time.time() - 0.1)     # its time is up
    app._needs_redraw = False
    app._check_play_click(time.monotonic())
    assert app._stop_notice is None and app._needs_redraw
    assert _centre(app) == plain


def test_the_notice_fits_the_text(make_app, viewer_mod):
    app, calls, _ = make_app()
    ui = app._ui
    font = app._get_font(ui.stop_notice_font)
    assert font.size("Slideshow resumed")[0] + 2 * ui.stop_notice_pad < W
    assert font.size("Slideshow stopped")[0] + 2 * ui.stop_notice_pad < W


def test_stopped_time_doesnt_count_for_the_scoring(make_app, viewer_mod):
    app, calls, _ = make_app()
    shown = []
    app.db.record_shown = lambda sid, dwell: shown.append((sid, round(dwell)))
    now = time.time()
    app._session_display_start = now - 100          # 40 s on screen, then 60 s stopped
    app._slideshow_locked, app._locked_since = True, now - 60
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert shown == [(1, 40)]
    shown.clear()
    app._session_display_start -= 50                # the next session came on stopped too
    app._locked_since -= 50
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert shown == []
    app._session_display_start = time.time() - 30   # resumed part way: only the running part counts
    app._locked_since = time.time() - 30
    double_press(app)                               # 30 s stopped, then resumed
    app._session_display_start -= 20                # ...then 20 s running
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert shown == [(OTHER["id"], 20)]


def test_pause_sign_bottom_left_instead_of_the_media_badge(make_app, viewer_mod, monkeypatch):
    app, calls, _ = make_app()
    ui = app._ui
    d, m = ui.media_badge_size, ui.media_badge_margin
    box = pygame.Rect(m, app.h - m - d, d, d)

    def corner():
        app.current_image.fill((90, 140, 200))
        app.draw()
        return pygame.image.tobytes(app.screen.subsurface(box), "RGB")

    monkeypatch.setitem(viewer_mod.SETTINGS, "media_badge", False)
    plain = corner()
    monkeypatch.setitem(viewer_mod.SETTINGS, "media_badge", True)
    video_icon = corner()
    stop(app)
    settle(app, viewer_mod)
    pause = corner()
    monkeypatch.setitem(viewer_mod.SETTINGS, "media_badge", False)
    assert corner() == pause, "the pause sign shows with or without the photo/video badge"
    assert len({plain, video_icon, pause}) == 3


def test_no_session_left_stops_nothing(make_app, viewer_mod):
    app, calls, _ = make_app()
    stop(app)
    app.load_session(None)
    assert app.state == "IDLE" and not app._slideshow_locked
