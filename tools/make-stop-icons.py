#!/usr/bin/env python3
"""Draws assets/icons/stopped.png and resumed.png: the slideshow's stop state (two pause
bars, the corner sign while stopped and on the "Slideshow stopped" card) and the
resume sign (a play triangle, on the "Slideshow resumed" card). Same style as the rest of
assets/icons: white lines 20 px wide with rounded ends on a 256 x 256 transparent
canvas. Drawn 4x larger and scaled down, for smooth edges.

    python3 tools/make-stop-icons.py [OUT_DIR]      (needs pygame)
"""
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame  # noqa: E402

SIZE, SS, STROKE = 256, 4, 20
WHITE = (255, 255, 255, 255)


def canvas():
    k = SS
    big = pygame.Surface((SIZE * k, SIZE * k), pygame.SRCALPHA)

    def dab(x, y, r=STROKE / 2):
        pygame.draw.circle(big, WHITE, (x * k, y * k), r * k)

    def line(x0, y0, x1, y1):
        n = max(2, int(math.hypot(x1 - x0, y1 - y0) * 2))
        for i in range(n + 1):
            dab(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n)

    return big, line


def save(big, out: Path):
    pygame.image.save(pygame.transform.smoothscale(big, (SIZE, SIZE)), str(out))
    print(f"wrote {out}")


def draw_stopped(out: Path) -> None:
    """Two pause bars, centred: 64..192 wide, 56..200 tall."""
    big, line = canvas()
    for x in (96, 160):
        line(x, 56, x, 200)
    save(big, out)


def draw_resumed(out: Path) -> None:
    """A play triangle outline, pointing right, optically centred."""
    big, line = canvas()
    a, b, c = (84, 52), (206, 128), (84, 204)
    line(*a, *b)
    line(*b, *c)
    line(*c, *a)
    save(big, out)


def main(out_dir: Path) -> None:
    pygame.init()
    draw_stopped(out_dir / "stopped.png")
    draw_resumed(out_dir / "resumed.png")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "assets" / "icons")
