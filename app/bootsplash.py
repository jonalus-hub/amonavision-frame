"""The start-up screen, shared by the boot splash and the viewer.

From power-on to the first photo the screen shows the logo (assets/logo.png),
centred on black, and below it a wheel of dots (assets/spinner.png) turning
clockwise. Plymouth draws it during the boot (config/plymouth/amonavision.script,
which repeats these numbers; tests/test_boot_screen.py keeps them in step), then
the viewer draws the same thing in the same place, so the hand-over doesn't show.

The hand-over: Plymouth owns the display until the viewer is about to open it.
Right then the viewer asks a root helper (amonavision-splash-release.path) to make
Plymouth let go (plymouth deactivate: it stops drawing and leaves the last frame
up), waits for it, and takes the screen. Asking any earlier would freeze the
wheel for as long as the frame takes to start.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

logger = logging.getLogger("AmonaVision.bootsplash")

LOGO_MAX_W = 0.55        # the logo: at most this share of the screen's width...
LOGO_MAX_H = 0.40        # ...and of its height, never enlarged, centred
WHEEL_SIZE = 0.065       # the wheel's diameter, share of the screen height
WHEEL_GAP = 0.06         # from the logo's bottom to the wheel's top, share of the height
WHEEL_DEG_PER_S = 300.0  # clockwise; one turn in 1.2 s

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


def wheel_angle(seconds: float) -> float:
    """Clockwise angle of the wheel, in degrees, after `seconds`."""
    return (seconds * WHEEL_DEG_PER_S) % 360.0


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
