#!/usr/bin/env python3
"""Draws assets/spinner/arc-<i>.png: the frames of the start-up wheel (app/bootsplash.py).

An Android-style indeterminate spinner: a white arc with rounded ends that grows
and shrinks while it turns. Frame i is the arc ARC_FRAMES long steps from
ARC_MIN to ARC_MAX degrees, starting at 12 o'clock (its tail) and running
clockwise to its head. The viewer and the boot splash pick the frame for the
arc's length and rotate it to where its tail is. Drawn 4x larger and scaled
down, for smooth edges.

    python3 tools/make-spinner.py      (needs pygame)
"""
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pygame  # noqa: E402

from app.bootsplash import ARC_FRAMES, ARC_MAX, ARC_MIN  # noqa: E402

SIZE, SS = 160, 4             # final size, supersampling
STROKE = 0.09                 # line width, share of SIZE (about Android's 4 dp on 48 dp)
RADIUS = 0.5 - STROKE / 2 - 0.02


def frame(sweep: float) -> pygame.Surface:
    big = pygame.Surface((SIZE * SS, SIZE * SS), pygame.SRCALPHA)
    c, r, w = SIZE * SS / 2, RADIUS * SIZE * SS, STROKE * SIZE * SS / 2
    steps = max(2, int(sweep * 4))
    for k in range(steps + 1):                  # round dabs along the arc: rounded ends
        a = math.radians(sweep * k / steps)      # 0 = 12 o'clock, clockwise
        pygame.draw.circle(big, (255, 255, 255, 255), (c + r * math.sin(a), c - r * math.cos(a)), w)
    return pygame.transform.smoothscale(big, (SIZE, SIZE))


def main(out_dir: Path) -> None:
    pygame.init()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("arc-*.png"):
        old.unlink()
    for i in range(ARC_FRAMES):
        pygame.image.save(frame(ARC_MIN + (ARC_MAX - ARC_MIN) * i / (ARC_FRAMES - 1)), str(out_dir / f"arc-{i}.png"))
    print(f"wrote {ARC_FRAMES} frames to {out_dir}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "assets" / "spinner")
