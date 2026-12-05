#!/usr/bin/env python3
"""Draws assets/spinner.png: the start-up wheel (app/bootsplash.py).

Twelve white dots on a ring, like the dot in the logo. The one at 12 o'clock is
the head; the others fade behind it, counter-clockwise, so the wheel reads as
turning clockwise. Drawn 4x larger and scaled down, for smooth edges.

    python3 tools/make-spinner.py      (needs pygame)
"""
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame  # noqa: E402

SIZE, SS = 256, 4                      # final size, supersampling
DOTS, RING, DOT = 12, 0.40, 0.065      # dot count; ring and dot radius as a share of SIZE
FADE_MIN = 0.12                        # the last dot of the tail


def main(out: Path) -> None:
    pygame.init()
    big = pygame.Surface((SIZE * SS, SIZE * SS), pygame.SRCALPHA)
    c = SIZE * SS / 2
    for i in range(DOTS):
        a = -math.pi / 2 - 2 * math.pi * i / DOTS   # i = 0 at 12 o'clock, then counter-clockwise
        alpha = FADE_MIN + (1 - FADE_MIN) * (1 - i / DOTS) ** 1.6
        x, y = c + RING * SIZE * SS * math.cos(a), c + RING * SIZE * SS * math.sin(a)
        pygame.draw.circle(big, (255, 255, 255, round(255 * alpha)), (x, y), DOT * SIZE * SS)
    pygame.image.save(pygame.transform.smoothscale(big, (SIZE, SIZE)), str(out))
    print(f"wrote {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "assets" / "spinner.png")
