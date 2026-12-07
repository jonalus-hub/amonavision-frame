"""Holding PLAY for 5 s locks the slideshow on what is on screen.

- No auto-advance while locked; ← / → still move, and after a slideshow interval
  without a press the frame goes back to the session that was locked.
- "Slideshow locked" / "Slideshow unlocked" in the middle of the screen for a few
  seconds, with the padlock closed / open.
- A video stays on its cover: the long press doesn't start it, and stops it if it
  was playing.
- A padlock bottom-left, where the photo/video badge goes.
- Holding PLAY again unlocks.
- A short press still plays / stops, on release.
- The time on screen while locked doesn't count for the scoring (dwell).
"""

import time

import pytest

pygame = pytest.importorskip("pygame")
pytest.importorskip("ffpyplayer")

from test_viewer_video import (OTHER, SESSION, W, H, FakeMediaPlayer, _mpv_first_frame, _press,  # noqa: F401,E402
                               make_app, viewer_mod)


def hold_play(app, seconds, gpio=False):
    """PLAY down, then the main loop's check `seconds` later (no release yet)."""
    if gpio:
        app._gpio_queue.put((pygame.KEYDOWN, pygame.K_SPACE))
        app._mpv_tick()
    else:
        app._on_key_down(pygame.K_SPACE)
    app._check_play_hold(app._play_down_since + seconds)


def release_play(app):
    app._on_key_up(pygame.K_SPACE)


def test_short_press_plays_on_release(make_app):
    app, calls, _ = make_app()
    app._on_key_down(pygame.K_SPACE)
    assert app.state == "WAITING_ACTION" and FakeMediaPlayer.made == [], "nothing on the way down"
    release_play(app)
    assert app.state == "PLAYING"


def test_holding_play_on_a_video_locks_it_on_its_cover(make_app, viewer_mod):
    app, calls, _ = make_app()
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS - 0.1)
    assert not app._slideshow_locked
    app._check_play_hold(app._play_down_since + viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    assert app._slideshow_locked and ("lock", "play", "WAITING_ACTION") in calls
    release_play(app)
    assert app.state == "WAITING_ACTION" and FakeMediaPlayer.made == [], "the video is not played"
    app._check_play_hold(time.monotonic() + 60)
    assert app._slideshow_locked, "one toggle per press"


def test_holding_play_while_a_video_plays_stops_it_and_locks(make_app, viewer_mod):
    app, calls, _ = make_app()
    _press(app, pygame.K_SPACE, via_gpio=False)
    assert app.state == "PLAYING"
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    assert app._slideshow_locked and app.state == "WAITING_ACTION"
    assert FakeMediaPlayer.made[-1].closed and app.video_player is None
    release_play(app)
    assert app.state == "WAITING_ACTION", "the release doesn't start it again"


def test_holding_play_during_an_mpv_video_stops_it_and_locks(make_app, viewer_mod):
    app, calls, (h,) = make_app("mpv")
    _press(app, pygame.K_SPACE, via_gpio=False)
    _mpv_first_frame(h)
    app._mpv_tick()
    assert app._mpv is not None
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1, gpio=True)
    assert app._slideshow_locked and app.state == "WAITING_ACTION"
    assert (["quit"], None) in h.sent and app._mpv is None


def test_holding_again_unlocks_and_the_slideshow_moves_on(make_app, viewer_mod):
    app, calls, _ = make_app()
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    release_play(app)
    assert app._slideshow_locked
    later = time.time() + 3600
    assert not app._auto_advance_due(later), "no auto-advance while locked"
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    release_play(app)
    assert not app._slideshow_locked and ("unlock", "play", "WAITING_ACTION") in calls
    assert not app._auto_advance_due(time.time() + 1), "a whole interval after unlocking"
    assert app._auto_advance_due(time.time() + app.slideshow_interval + 1)


@pytest.fixture
def photo_session(tmp_path):
    """The locked session as the database gives it back: a photo with a real file."""
    img = tmp_path / "locked.png"
    surf = pygame.Surface((80, 60))
    surf.fill((200, 40, 40))
    pygame.image.save(surf, str(img))
    return {"id": 1, "type": "PHOTO", "status": "READ",
            "files": [{"file_path": str(img), "file_type": "IMAGE"}]}


def lock(app, viewer_mod):
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    release_play(app)
    assert app._slideshow_locked


def test_arrows_move_then_it_goes_back_to_the_locked_session(make_app, viewer_mod, photo_session):
    app, calls, _ = make_app()
    asked = []
    app.db.get_session_by_id = lambda sid: asked.append(sid) or dict(photo_session)
    lock(app, viewer_mod)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert app.current_session["id"] == OTHER["id"] and ("revisit", OTHER["id"]) in calls
    assert app._slideshow_locked and not app._auto_advance_due(time.time() + 3600)
    # it stays where the arrows took it for a whole interval after the last press...
    moved_at = app.slide_start_time
    assert not app._lock_return_due(moved_at + app.slideshow_interval - 1)
    # ...then goes back, by itself, to the session that was locked
    assert app._lock_return_due(moved_at + app.slideshow_interval + 1)
    app._return_to_locked_session()
    assert asked == [1], "read back from the database (current data)"
    assert app.current_session["id"] == 1 and app.current_image is not None
    assert app._slideshow_locked and app.state == "WAITING_ACTION"
    assert not app._lock_return_due(time.time() + 3600), "already there: nothing to do"
    assert not app._auto_advance_due(time.time() + 3600)


def test_no_going_back_while_something_plays(make_app, viewer_mod):
    app, calls, _ = make_app()
    lock(app, viewer_mod)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app.state = "PLAYING"                 # e.g. the voice note of the session arrowed to
    assert not app._lock_return_due(time.time() + 3600)


def test_arrowing_back_to_the_locked_session_by_hand(make_app, viewer_mod):
    app, calls, _ = make_app()
    lock(app, viewer_mod)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app.load_session(dict(SESSION))       # ← back to the locked one
    assert app.current_session["id"] == SESSION["id"]
    assert not app._lock_return_due(time.time() + 3600)


def test_locked_session_deleted_meanwhile_unlocks_where_it_is(make_app, viewer_mod):
    app, calls, _ = make_app()
    app.db.get_session_by_id = lambda sid: None
    lock(app, viewer_mod)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app._return_to_locked_session()
    assert not app._slideshow_locked and app.current_session["id"] == OTHER["id"]
    assert app._lock_notice[0] is False, "says it unlocked"
    assert app._auto_advance_due(time.time() + app.slideshow_interval + 1), "the slideshow goes on"


def test_a_db_error_keeps_it_locked_and_tries_again_later(make_app, viewer_mod):
    app, calls, _ = make_app()

    def boom(sid):
        raise RuntimeError("database is locked")
    app.db.get_session_by_id = boom
    lock(app, viewer_mod)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    app.slide_start_time -= app.slideshow_interval + 1
    app._return_to_locked_session()
    assert app._slideshow_locked and app.current_session["id"] == OTHER["id"]
    assert not app._lock_return_due(time.time() + 1), "a whole interval before the next try"
    assert app._lock_return_due(time.time() + app.slideshow_interval + 1)


def test_locked_session_whose_file_is_gone_unlocks_and_moves_on(make_app, viewer_mod):
    app, calls, _ = make_app()
    app.db.get_session_by_id = lambda sid: {"id": 1, "type": "PHOTO", "status": "READ",
                                           "files": [{"file_path": "/nonexistent/x.jpg", "file_type": "IMAGE"}]}
    shown = []
    app.load_next_valid_session = lambda: shown.append("next") or app.load_session(dict(OTHER))
    lock(app, viewer_mod)
    app.current_session = dict(OTHER)     # arrowed away
    app._return_to_locked_session()
    assert ("delete", 1) in calls and not app._slideshow_locked and shown == ["next"]


def _centre(app):
    box = pygame.Rect(W // 2 - 60, H // 2 - 60, 120, 120)
    app.current_image.fill((90, 140, 200))
    app.draw()
    return pygame.image.tobytes(app.screen.subsurface(box), "RGB")


def test_lock_and_unlock_say_so_in_the_middle(make_app, viewer_mod):
    app, calls, _ = make_app()
    plain = _centre(app)
    lock(app, viewer_mod)
    assert app._lock_notice[0] is True
    assert app._lock_notice[1] == pytest.approx(time.time() + viewer_mod.LOCK_NOTICE_SECONDS, abs=1)
    locked = _centre(app)
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    release_play(app)
    assert app._lock_notice[0] is False
    unlocked = _centre(app)
    assert len({plain, locked, unlocked}) == 3, "a card in the middle, a different one each way"


def test_the_notice_goes_away_after_a_few_seconds(make_app, viewer_mod):
    app, calls, _ = make_app()
    plain = _centre(app)
    lock(app, viewer_mod)
    app._check_play_hold(time.monotonic())
    assert app._lock_notice is not None, "still showing"
    app._lock_notice = (True, time.time() - 0.1)     # its time is up
    app._needs_redraw = False
    app._check_play_hold(time.monotonic())
    assert app._lock_notice is None and app._needs_redraw
    assert _centre(app) == plain


def test_the_notice_fits_the_text(make_app, viewer_mod):
    app, calls, _ = make_app()
    ui = app._ui
    font = app._get_font(ui.lock_notice_font)
    assert font.size("Slideshow unlocked")[0] + 2 * ui.lock_notice_pad < W


def test_locked_time_doesnt_count_for_the_scoring(make_app, viewer_mod):
    app, calls, _ = make_app()
    shown = []
    app.db.record_shown = lambda sid, dwell: shown.append((sid, round(dwell)))
    now = time.time()
    app._session_display_start = now - 100          # 40 s on screen, then 60 s locked
    app._slideshow_locked, app._locked_since = True, now - 60
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert shown == [(1, 40)]
    # the next session came on locked: none of its time counts
    shown.clear()
    app._session_display_start -= 50
    app._locked_since -= 50
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert shown == []
    # unlocked part way: only the unlocked part counts
    app._session_display_start = time.time() - 30
    app._locked_since = time.time() - 30
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)   # unlock now: 30 s locked
    release_play(app)
    app._session_display_start -= 20                    # ...then 20 s unlocked
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert shown == [(OTHER["id"], 20)]


def test_a_lost_release_is_not_a_long_press(make_app, viewer_mod, monkeypatch):
    app, calls, _ = make_app()
    app._play_pin = 7
    monkeypatch.setattr(viewer_mod.HW.buttons, "is_pressed", lambda pin: False)
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    assert not app._slideshow_locked and app._play_down_since is None
    monkeypatch.setattr(viewer_mod.HW.buttons, "is_pressed", lambda pin: True)
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    assert app._slideshow_locked


def test_padlock_bottom_left_instead_of_the_media_badge(make_app, viewer_mod, monkeypatch):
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
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    release_play(app)
    padlock = corner()
    monkeypatch.setitem(viewer_mod.SETTINGS, "media_badge", False)
    assert corner() == padlock, "the padlock shows with or without the photo/video badge"
    assert len({plain, video_icon, padlock}) == 3


def test_no_session_left_unlocks(make_app, viewer_mod):
    app, calls, _ = make_app()
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    release_play(app)
    app.load_session(None)
    assert app.state == "IDLE" and not app._slideshow_locked
