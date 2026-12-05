"""The start-up screen, shared by the boot splash and the viewer.

From power-on to the first photo the screen shows the logo (assets/logo.png),
centred on black, and below it an Android-style spinner: a white arc that grows
and shrinks while it turns clockwise (frames in assets/spinner/,
tools/make-spinner.py). Plymouth draws it during the boot
(config/plymouth/amonavision.script, which repeats these numbers;
tests/test_boot_screen.py keeps them in step), then the viewer draws the same
thing in the same place, continuing the animation from Plymouth's clock, so the
hand-over doesn't show.

The hand-over: Plymouth owns the display until the viewer is about to open it.
Right then the viewer asks a root helper (amonavision-splash-release.path) to make
Plymouth let go (plymouth deactivate: it stops drawing and leaves the last frame
up), waits for it, and takes the screen. Asking any earlier would freeze the
wheel for as long as the frame takes to start.
"""

from __future__ import annotations

import logging
import math
import time
from pathlib import Path

logger = logging.getLogger("AmonaVision.bootsplash")

LOGO_MAX_W = 0.55        # the logo: at most this share of the screen's width...
LOGO_MAX_H = 0.40        # ...and of its height, never enlarged, centred
WHEEL_SIZE = 0.065       # the spinner's diameter, share of the screen height
WHEEL_GAP = 0.06         # from the logo's bottom to the spinner's top, share of the height

# The arc (Android's indeterminate spinner): in each cycle its head runs ahead
# until the arc is ARC_MAX long (first half), then its tail catches up until it is
# ARC_MIN long (second half), both eased; the whole turns ARC_SPIN further each
# cycle. Clockwise throughout.
ARC_FRAMES = 48          # assets/spinner/arc-0.png .. arc-47.png, ARC_MIN .. ARC_MAX long
ARC_MIN = 12.0           # degrees
ARC_MAX = 280.0
ARC_CYCLE = 1.333        # seconds per grow + shrink
ARC_SPIN = 72.0          # degrees per cycle

PLYMOUTH_PID = Path("/run/plymouth/pid")
RELEASE_FLAG = Path("/run/amonavision/release-splash")   # amonavision-splash-release.path


def logo_box(screen_w: int, screen_h: int, img_w: int, img_h: int) -> tuple[int, int, int, int]:
    """(x, y, width, height) of the logo on the screen."""
    scale = min(screen_w * LOGO_MAX_W / img_w, screen_h * LOGO_MAX_H / img_h, 1.0)
    w, h = int(img_w * scale), int(img_h * scale)
    return (screen_w - w) // 2, (screen_h - h) // 2, w, h


def wheel_box(screen_w: int, screen_h: int, logo_h: int) -> tuple[float, float, int]:
    """(centre x, centre y, diameter) of the wheel below a logo logo_h tall."""
    d = int(screen_h * WHEEL_SIZE)
    top = (screen_h - logo_h) // 2 + logo_h + int(screen_h * WHEEL_GAP)
    return screen_w / 2, top + d / 2, d


def arc_state(seconds: float) -> tuple[int, float]:
    """(frame, angle) of the spinner `seconds` into the animation: which frame of
    assets/spinner/ (the arc's length), and how far clockwise from 12 o'clock to
    turn it (where its tail is), in degrees."""
    span = ARC_MAX - ARC_MIN
    n = math.floor(seconds / ARC_CYCLE)
    p = seconds / ARC_CYCLE - n
    if p < 0.5:                                    # the head runs ahead
        e = (1 - math.cos(math.pi * p * 2)) / 2
        sweep, tail = ARC_MIN + span * e, n * span
    else:                                          # the tail catches up
        e = (1 - math.cos(math.pi * (p * 2 - 1))) / 2
        sweep, tail = ARC_MAX - span * e, n * span + span * e
    frame = int((sweep - ARC_MIN) / span * (ARC_FRAMES - 1) + 0.5)
    if p >= 0.5:
        # The frames come in steps of a few degrees. While the tail catches up, keep
        # the head exactly where it is and let the (fast) tail take the rounding,
        # or the head would twitch backwards at each step.
        tail += sweep - (ARC_MIN + span * frame / (ARC_FRAMES - 1))
    return frame, (tail + (n + p) * ARC_SPIN) % 360.0


def splash_clock_origin(plymouth_pid: Path = PLYMOUTH_PID) -> float:
    """The time.monotonic() at which the boot splash's animation started (Plymouth's
    start), so the viewer carries on where the splash was instead of jumping; now,
    if Plymouth isn't running (any start after the boot)."""
    import os
    try:
        pid = int(plymouth_pid.read_text().split()[0])
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        started = int(fields[19]) / os.sysconf("SC_CLK_TCK")          # seconds after boot
        return time.monotonic() - (time.clock_gettime(time.CLOCK_BOOTTIME) - started)
    except (OSError, ValueError, IndexError):
        return time.monotonic()


def release_boot_splash(timeout: float = 3.0, flag: Path = RELEASE_FLAG,
                        plymouth_pid: Path = PLYMOUTH_PID) -> bool:
    """Ask the root helper to make Plymouth let go of the display, and wait until it
    has (it deletes the flag). True if Plymouth let go; False if it isn't running
    (any start after the boot) or the helper didn't answer in time."""
    if not plymouth_pid.exists():
        return False
    try:
        flag.touch()
    except OSError as e:
        logger.warning("Boot splash: can't ask for the screen (%s)", e)
        return False
    deadline = time.monotonic() + timeout
    while flag.exists():
        if time.monotonic() > deadline:
            logger.warning("Boot splash: no answer from amonavision-splash-release in %.0f s", timeout)
            flag.unlink(missing_ok=True)
            return False
        time.sleep(0.02)
    logger.info("Boot splash: Plymouth let go of the screen")
    return True
