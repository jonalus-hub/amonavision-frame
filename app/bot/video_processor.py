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
# on the A7Z with the frame running: 1080p takes ~2.3 s per second of video,
# 4K HEVC ~6.8 s (2 decoder threads, see below; 83 C, no fan); 10 s per second
# leaves room above that. The timeout still exists for what it was added for:
# a corrupt file that makes ffmpeg hang.
TIMEOUT_BASE_S = 300
TIMEOUT_PER_VIDEO_S = 10
TIMEOUT_UNKNOWN_S = 1800   # duration unreadable: generous, but still bounded

# Decoding more than 1080p with ffmpeg's default threading (one frame per core,
# 8 on the A7Z) keeps many full-size frames in memory: a 4K transcode peaked at
# ~500-600 MB. With the frame running, that filled RAM and swap and the board
# reset (2026-12-11). Measured on the A7Z (4 s of 4K, ffmpeg alone):
#   default             HEVC 597 MB   H.264 505 MB
#   decoder 2 threads        351 MB         347 MB
#   + rc-lookahead=10        298 MB         297 MB   (same speed)
# So above 1080p: 2 decoder threads and a shorter x264 lookahead. 1080p and
# below keep the exact previous command.
DECODE_THREADS_ABOVE_1080P = 2
X264_PARAMS_ABOVE_1080P = "rc-lookahead=10"
_1080P_PIXELS = 1920 * 1088

_DURATION = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
_SIZE = re.compile(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b")


def probe_video(path: str | Path) -> tuple[float | None, tuple[int, int] | None]:
    """(duration s, (width, height)) from `ffmpeg -i` (imageio-ffmpeg ships no
    ffprobe); None for whatever can't be read."""
    try:
        r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    except Exception:
        return None, None
    err = r.stderr.decode("utf-8", errors="replace") if isinstance(r.stderr, bytes) else (r.stderr or "")
    d = _DURATION.search(err)
    duration = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)) if d else None
    v = _SIZE.search(err)
    return duration, ((int(v.group(1)), int(v.group(2))) if v else None)


def video_duration_s(path: str | Path) -> float | None:
    return probe_video(path)[0]


def _above_1080p(size: tuple[int, int] | None) -> bool:
    return bool(size) and size[0] * size[1] > _1080P_PIXELS


def decoder_args(size: tuple[int, int] | None) -> list[str]:
    """Input options for the decoder: fewer threads above 1080p (see above)."""
    return ["-threads", str(DECODE_THREADS_ABOVE_1080P)] if _above_1080p(size) else []


def encoder_args(size: tuple[int, int] | None) -> list[str]:
    """Extra x264 options above 1080p: a shorter lookahead (see above)."""
    return ["-x264-params", X264_PARAMS_ABOVE_1080P] if _above_1080p(size) else []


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

    duration, size = probe_video(input_str)
    timeout = transcode_timeout_s(duration)

    cmd = [
        "nice", "-n", "10",
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", *decoder_args(size), "-i", input_str,
        "-filter_complex", filter_complex,
        "-fpsmax", str(MAX_FPS),
        "-vcodec", "libx264", "-profile:v", "main", "-level", "4.0",
        "-pix_fmt", "yuv420p",
        "-acodec", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-preset", "fast", "-crf", "23", *encoder_args(size),
        "-movflags", "+faststart",
        "-threads", "4",
        output_str
    ]

    logger.info(f"Starting video optimization: {input_str} -> {output_str} "
                f"(duration {duration if duration is None else round(duration, 1)} s, "
                f"size {size}, timeout {timeout} s, big-input options {decoder_args(size) + encoder_args(size) or 'none'})")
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
