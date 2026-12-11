"""Photo / video pre-processing canvases per display profile."""
import importlib
import json
import subprocess

import numpy as np
import pytest

from conftest import DISPLAY_IDS, PROJECT_ROOT, _clear_caches


@pytest.fixture
def media(device_conf, monkeypatch, tmp_path):
    """(processor, video_processor) reloaded for a display profile."""
    def load(display_id):
        device_conf(f"[device]\ndisplay = {display_id}\n")
        from app.bot import processor, video_processor
        return importlib.reload(processor), importlib.reload(video_processor)
    yield load
    # back to the defaults for later tests
    monkeypatch.setenv("AMONAVISION_DEVICE_CONF", str(tmp_path / "no-device.conf"))
    _clear_caches()
    from app.bot import processor
    importlib.reload(processor)


def _ffmpeg_cmd(video_processor, monkeypatch):
    captured = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = list(cmd)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(video_processor.subprocess, "run", fake_run)
    assert video_processor.optimize_video("in.mp4", "out.mp4")
    cmd = captured["cmd"]
    cmd[3] = "<ffmpeg>"
    return cmd


def test_lcdwiki_ffmpeg_command_unchanged(media, monkeypatch):
    _, video_processor = media("lcdwiki-10.1-h")
    expected = json.loads((PROJECT_ROOT / "tests/fixtures/ffmpeg_cmd_lcdwiki-10.1-h.json").read_text())["cmd"]
    assert _ffmpeg_cmd(video_processor, monkeypatch) == expected


@pytest.mark.parametrize("display_id", DISPLAY_IDS)
def test_only_the_canvas_changes(media, monkeypatch, display_id):
    """Encoder settings are identical for every display; only scale/crop sizes differ."""
    from app.hal import profiles
    _, video_processor = media(display_id)
    cmd = _ffmpeg_cmd(video_processor, monkeypatch)
    expected = json.loads((PROJECT_ROOT / "tests/fixtures/ffmpeg_cmd_lcdwiki-10.1-h.json").read_text())["cmd"]
    i = cmd.index("-filter_complex")
    assert cmd[:i] == expected[:i] and cmd[i + 2:] == expected[i + 2:]
    w, h = profiles.load_profile("display", display_id).video_canvas
    assert f"scale={w}:{h}[bg]" in cmd[i + 1]
    assert f"crop={w // 4}:{h // 4}" in cmd[i + 1]


@pytest.mark.parametrize("display_id", DISPLAY_IDS)
@pytest.mark.parametrize("src_size", [(4000, 3000), (1080, 1920), (3000, 800), (640, 640)])
def test_photos_fill_the_canvas(media, tmp_path, display_id, src_size):
    import cv2
    from app.hal import profiles
    processor, _ = media(display_id)
    w, h = src_size
    img = np.zeros((h, w, 3), np.uint8)
    img[:, : w // 2] = (200, 120, 40)
    cv2.imwrite(str(tmp_path / "in.png"), img)
    processor.process_image_sync(tmp_path / "in.png", tmp_path / "out.png")
    out = cv2.imread(str(tmp_path / "out.png"))
    cw, ch = profiles.load_profile("display", display_id).image_canvas
    assert out.shape[:2] == (ch, cw)


def _clip(path, fps, seconds=1):
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi",
                    "-i", f"testsrc=size=320x240:rate={fps}:duration={seconds}",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _fps_of(path):
    import imageio_ffmpeg
    err = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True).stderr
    import re
    return float(re.search(r"([\d.]+) fps", err).group(1))


@pytest.mark.parametrize("src_fps,out_fps", [(60, 30), (30, 30), (15, 15)])
def test_transcode_caps_at_30_fps_without_raising_slower_clips(media, tmp_path, src_fps, out_fps):
    """A 60 fps clip showed only 47 % of its frames on the Radxa A7Z: the bot
    caps the output at 30 fps; a 15 fps clip is not padded up to 30."""
    _, video_processor = media("lcdwiki-10.1-h")
    src = _clip(tmp_path / f"in{src_fps}.mp4", src_fps)
    out = tmp_path / f"out{src_fps}.mp4"
    assert video_processor.optimize_video(src, out)
    assert _fps_of(out) == out_fps


def test_transcode_timeout_grows_with_the_clip(media, tmp_path):
    """No fixed 300 s: a 60 s 1080p clip already needs ~110 s on the A7Z, so
    a few minutes of video from any source would have been discarded."""
    _, vp = media("lcdwiki-10.1-h")
    assert vp.transcode_timeout_s(0) == 300
    assert vp.transcode_timeout_s(60) == 900
    assert vp.transcode_timeout_s(600) == 6300            # a 10-minute video
    # 4K HEVC took 6.8 s per second of video on the A7Z with the frame running
    assert vp.transcode_timeout_s(300) > 300 * 6.8
    assert vp.transcode_timeout_s(None) == vp.TIMEOUT_UNKNOWN_S
    assert vp.video_duration_s(_clip(tmp_path / "two.mp4", 30, seconds=2)) == pytest.approx(2.0, abs=0.1)
    assert vp.video_duration_s(tmp_path / "missing.mp4") is None


@pytest.mark.parametrize("size,threads", [((3840, 2160), ["-threads", "2"]), ((2560, 1440), ["-threads", "2"]),
                                          ((1920, 1080), []), ((1080, 1920), []), (None, [])])
def test_big_inputs_get_fewer_decoder_threads_and_a_shorter_lookahead(media, monkeypatch, size, threads):
    """A 4K transcode with default decoder threading peaked at 568 MB and, with the
    frame running, made the Radxa A7Z reset (2026-12-11)."""
    _, vp = media("lcdwiki-10.1-h")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(list(cmd))
        probe = (f"  Duration: 00:00:10.00, start: 0.0\n    Stream #0:0: Video: hevc (Main) (hvc1 / 0x31637668), "
                 f"yuv420p, {size[0]}x{size[1]} [SAR 1:1 DAR 16:9], 30 fps\n") if size else ""
        return subprocess.CompletedProcess(cmd, 0, b"", probe.encode())

    monkeypatch.setattr(vp.subprocess, "run", fake_run)
    assert vp.optimize_video("in.mp4", "out.mp4")
    cmd = calls[-1]
    i = cmd.index("-i")
    assert cmd[cmd.index("-y") + 1:i] == threads     # input (decoder) options only
    assert cmd[-3:-1] == ["-threads", "4"]            # the encoder's threads are unchanged
    big = bool(threads)
    assert ("-x264-params" in cmd) is big             # shorter lookahead only above 1080p
    if big:
        assert cmd[cmd.index("-x264-params") + 1] == "rc-lookahead=10"
