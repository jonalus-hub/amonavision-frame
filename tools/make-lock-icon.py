#!/usr/bin/env python3
"""Draws assets/icons/lock.png: the padlock shown bottom-left while the slideshow is
locked (hold PLAY). Same style as the rest of assets/icons: white lines 20 px wide
with rounded ends on a 256 x 256 transparent canvas. Drawn 4x larger and scaled
down, for smooth edges.

    python3 tools/make-lock-icon.py      (needs pygame)
"""
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame  # noqa: E402

SIZE, SS, STROKE = 256, 4, 20
WHITE = (255, 255, 255, 255)


def main(out: Path) -> None:
    pygame.init()
    k = SS
    big = pygame.Surface((SIZE * k, SIZE * k), pygame.SRCALPHA)

    def dab(x, y, r=STROKE / 2):
        pygame.draw.circle(big, WHITE, (x * k, y * k), r * k)

    def line(x0, y0, x1, y1):
        n = max(2, int(math.hypot(x1 - x0, y1 - y0) * 2))
        for i in range(n + 1):
            dab(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n)

    # Body: a rounded rectangle, the line centred on x 52..204, y 116..228
    left, top, right, bottom, radius = 52, 116, 204, 228, 22
    outer = pygame.Rect((left - STROKE / 2) * k, (top - STROKE / 2) * k,
                        (right - left + STROKE) * k, (bottom - top + STROKE) * k)
    pygame.draw.rect(big, WHITE, outer, width=STROKE * k, border_radius=int((radius + STROKE / 2) * k))
    # Shackle: two legs and a half circle over the top
    cx, cy, r = 128, 84, 46
    line(cx - r, top, cx - r, cy)
    line(cx + r, top, cx + r, cy)
    for i in range(181):
        a = math.radians(180 + i)
        dab(cx + r * math.cos(a), cy + r * math.sin(a))
    # Keyhole
    pygame.draw.circle(big, WHITE, (128 * k, 162 * k), 15 * k)
    for i in range(41):
        pygame.draw.circle(big, WHITE, (128 * k, (162 + i * 0.75) * k), 6 * k)

    pygame.image.save(pygame.transform.smoothscale(big, (SIZE, SIZE)), str(out))
    print(f"wrote {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "assets" / "icons" / "lock.png")
