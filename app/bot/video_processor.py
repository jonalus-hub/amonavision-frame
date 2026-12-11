import re
import subprocess
import logging
import threading
from pathlib import Path
import imageio_ffmpeg

from app import hal

logger = logging.getLogger("AmonaVision.video_processor")

# Only one FFmpeg transcode runs at a time so CPU is not stolen from playback.
_transcode_lock = threading.Semaphore(1)

# The viewer can't show more than ~30 fps on a small board: on the Radxa Cubie
# A7Z a 60 fps clip kept at 60 fps showed only 47 % of its frames (2026-12-11
# benchmark), and it took twice as long to transcode. -fpsmax caps the output
# at this rate without raising slower clips (a 15 fps clip stays 15 fps).
MAX_FPS = 30

# The transcode's hard timeout grows with the clip instead of a fixed 300 s, so
# long videos (from Telegram or any other source) aren't thrown away. Measured
# on the A7Z: 1080p takes ~1.5-1.8 s per second of video, 4K HEVC ~4 s; 6 s per
# second leaves room for the viewer playing at the same time. The timeout still
# exists for what it was added for: a corrupt file that makes ffmpeg hang.
TIMEOUT_BASE_S = 300
TIMEOUT_PER_VIDEO_S = 6
TIMEOUT_UNKNOWN_S = 1800   # duration unreadable: generous, but still bounded

_DURATION = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")


def video_duration_s(path: str | Path) -> float | None:
    """The clip's duration from `ffmpeg -i` (imageio-ffmpeg ships no ffprobe)."""
    try:
        r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    except Exception:
        return None
    err = r.stderr.decode("utf-8", errors="replace") if isinstance(r.stderr, bytes) else (r.stderr or "")
    m = _DURATION.search(err)
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def transcode_timeout_s(duration_s: float | None) -> int:
    if duration_s is None:
        return TIMEOUT_UNKNOWN_S
    return int(round(TIMEOUT_BASE_S + TIMEOUT_PER_VIDEO_S * duration_s))

def optimize_video(input_path: str | Path, output_path: str | Path) -> bool:
    input_str = str(input_path)
    output_str = str(output_path)

    # Canvas from the display profile (lcdwiki-10.1-h: 1280x720). The filtergraph
    # works for any aspect ratio: the background is scaled to cover and cropped,
    # the foreground letterboxed; only the canvas size changes, not the encode.
    TARGET_W, TARGET_H = hal.get_selection().display.video_canvas
    BG_W = TARGET_W // 4   # 320 — blur at 1/4 res, then upscale (16× cheaper)
    BG_H = TARGET_H // 4   # 180
    filter_complex = (
        f"[0:v]scale={BG_W}:{BG_H}:force_original_aspect_ratio=increase,"
        f"crop={BG_W}:{BG_H},boxblur=luma_radius=6,"
        f"scale={TARGET_W}:{TARGET_H}[bg];"
        f"[0:v]scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2"
    )

    cmd = [
        "nice", "-n", "10",
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", input_str,
        "-filter_complex", filter_complex,
        "-fpsmax", str(MAX_FPS),
        "-vcodec", "libx264", "-profile:v", "main", "-level", "4.0",
        "-pix_fmt", "yuv420p",
        "-acodec", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-preset", "fast", "-crf", "23",
        "-movflags", "+faststart",
        "-threads", "4",
        output_str
    ]

    duration = video_duration_s(input_str)
    timeout = transcode_timeout_s(duration)
    logger.info(f"Starting video optimization: {input_str} -> {output_str} "
                f"(duration {duration if duration is None else round(duration, 1)} s, timeout {timeout} s)")
    try:
        with _transcode_lock:
            # Hard timeout: there is only one background worker thread processing
            # this queue (see grouper.py). A single malformed/corrupt video that
            # makes ffmpeg hang would otherwise freeze ALL future photo/video
            # processing forever, since nothing else can run until this returns.
            process = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout
            )

        if process.returncode != 0:
            logger.error(f"FFmpeg failed to process {input_str}: {process.stderr.decode('utf-8', errors='replace')}")
            if Path(output_str).exists():
                Path(output_str).unlink()
            return False

        logger.info(f"Optimization completed successfully: {output_str}")
        return True

    except subprocess.TimeoutExpired:
        logger.error(f"FFmpeg exceeded the {timeout}s timeout processing {input_str} — aborted.")
        if Path(output_str).exists():
            try:
                Path(output_str).unlink()
            except Exception:
                pass
        return False

    except Exception as e:
        logger.exception(f"Exception running FFmpeg on {input_str}: {e}")
        if Path(output_str).exists():
            try:
                Path(output_str).unlink()
            except Exception:
                pass
        return False
