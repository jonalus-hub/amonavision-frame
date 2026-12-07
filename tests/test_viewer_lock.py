"""Holding PLAY for 5 s locks the slideshow on what is on screen.

- No auto-advance while locked; ← / → still move, and the lock goes along.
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

from test_viewer_video import (OTHER, FakeMediaPlayer, _mpv_first_frame, _press, make_app,  # noqa: F401,E402
                               viewer_mod)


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


def test_arrows_still_move_and_the_lock_goes_along(make_app, viewer_mod):
    app, calls, _ = make_app()
    hold_play(app, viewer_mod.PLAY_LOCK_SECONDS + 0.1)
    release_play(app)
    _press(app, pygame.K_RIGHT, via_gpio=False)
    assert app.current_session["id"] == OTHER["id"] and ("revisit", OTHER["id"]) in calls
    assert app._slideshow_locked and not app._auto_advance_due(time.time() + 3600)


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
