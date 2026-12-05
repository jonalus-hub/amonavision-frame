"""What the frame's screen shows while the set-up hotspot is up (viewer side, pygame).

- set-up started with the buttons ("manual"): a full-screen card with a QR code
  that joins the hotspot, its name and password, and where the page is;
- hotspot because the frame lost its network ("offline"): the slideshow goes
  on, with a small card in a corner (a grandmother doesn't need a QR code in
  the middle of her photos; whoever comes to fix it does);
- "connecting": a pill while the frame tries a network.

The QR code is the standard WIFI: one; phone cameras offer to join the network.
"""

from __future__ import annotations

import pygame

from .common import HOTSPOT_IP, wifi_qr_payload

try:
    import segno
except ImportError:                       # QR is optional: the text alone still works
    segno = None

WHITE, INK, MUTE, PANEL = (255, 255, 255), (20, 22, 26), (150, 156, 166), (16, 20, 26)
_cache: dict = {}


def qr_surface(payload: str, size: int) -> pygame.Surface | None:
    """A crisp black-on-white QR code at most size x size pixels (whole-pixel modules)."""
    if segno is None or size < 40:
        return None
    key = (payload, size)
    if key in _cache:
        return _cache[key]
    qr = segno.make(payload, error="m")
    matrix = [list(row) for row in qr.matrix]
    quiet = 4                             # the QR spec's quiet zone; the card around it is dark
    n = len(matrix) + 2 * quiet
    module = max(1, size // n)
    surf = pygame.Surface((n * module, n * module))
    surf.fill(WHITE)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                surf.fill(INK, ((x + quiet) * module, (y + quiet) * module, module, module))
    _cache.clear()                        # one code at a time is all the screen shows
    _cache[key] = surf
    return surf


def _text(value) -> str:
    """The state file is written by the daemon, but never trust its types for rendering."""
    return value if isinstance(value, str) else ""


def _blit_lines(screen, lines, x, y, gap):
    for surf in lines:
        screen.blit(surf, (x, y))
        y += surf.get_height() + gap
    return y


def draw_full(screen: pygame.Surface, state: dict, font) -> None:
    """Full-screen set-up card (font(size) -> pygame Font, sizes relative to the screen)."""
    w, h = screen.get_size()
    screen.fill(PANEL)
    ssid, pw = _text(state.get("ssid")), _text(state.get("password"))
    pad = int(min(w, h) * 0.08)
    side = int(min(h * 0.72, w * 0.42))
    if w - 3 * pad - side < w * 0.4:          # narrow or portrait screen: keep room for the text
        side = int(w - 3 * pad - w * 0.4)
    code = qr_surface(wifi_qr_payload(ssid, pw), side) if side >= 80 else None
    text_x = pad
    if code is not None:
        cx = w - pad - code.get_width()
        screen.blit(code, (cx, (h - code.get_height()) // 2))
        text_w = cx - 2 * pad
    else:
        text_w = w - 2 * pad
    text_w = max(text_w, 1)
    big, mid, small = font(max(24, h // 12)), font(max(18, h // 22)), font(max(14, h // 32))
    lines = [big.render("Wi-Fi set-up", True, WHITE)]
    body = [
        (mid, "1. Scan the code with your phone", WHITE),
        (small, "   to join the frame's own Wi-Fi, or join it by hand:", MUTE),
        (mid, f"   {ssid}", WHITE),
        (mid, f"   password  {pw}", WHITE),
        (mid, "2. The set-up page opens by itself", WHITE),
        (small, f"   (or open  http://{HOTSPOT_IP}  in the browser)", MUTE),
    ]
    for f, text, colour in body:
        surf = f.render(text, True, colour)
        if surf.get_width() > text_w:     # long SSIDs: shrink rather than run under the QR code
            surf = pygame.transform.smoothscale(
                surf, (text_w, max(1, int(surf.get_height() * text_w / surf.get_width()))))
        lines.append(surf)
    total = sum(s.get_height() for s in lines) + (len(lines) - 1) * int(h * 0.02)
    _blit_lines(screen, lines, text_x, max(pad, (h - total) // 2), int(h * 0.02))
    # (the frame's default font has no arrow glyphs: they came out as boxes)
    foot = small.render("Hold previous + next for 10 s to leave set-up", True, MUTE)
    screen.blit(foot, (pad, h - pad // 2 - foot.get_height()))


def draw_corner(screen: pygame.Surface, state: dict, font) -> None:
    """Small card bottom-right: the slideshow stays visible."""
    w, h = screen.get_size()
    ssid, pw = _text(state.get("ssid")), _text(state.get("password"))
    margin, pad = int(h * 0.03), int(h * 0.02)
    f = font(max(14, h // 34))
    lines = [f.render("No Wi-Fi — set-up network:", True, MUTE),
             f.render(ssid, True, WHITE), f.render(f"password {pw}", True, WHITE)]
    code = qr_surface(wifi_qr_payload(ssid, pw), int(h * 0.22))
    text_w = max(s.get_width() for s in lines)
    text_h = sum(s.get_height() for s in lines) + 2 * (pad // 2)
    cw = text_w + 2 * pad + ((code.get_width() + pad) if code else 0)
    ch = max(text_h, code.get_height() if code else 0) + 2 * pad
    x, y = w - margin - cw, h - margin - ch
    card = pygame.Surface((cw, ch), pygame.SRCALPHA)
    pygame.draw.rect(card, (0, 0, 0, 190), (0, 0, cw, ch), border_radius=pad)
    screen.blit(card, (x, y))
    tx = x + pad
    if code:
        screen.blit(code, (x + pad, y + (ch - code.get_height()) // 2))
        tx += code.get_width() + pad
    _blit_lines(screen, lines, tx, y + (ch - text_h) // 2, pad // 2)


def draw_connecting(screen: pygame.Surface, font) -> None:
    w, h = screen.get_size()
    f = font(max(18, h // 22))
    txt = f.render("Connecting to Wi-Fi…", True, WHITE)
    pw, ph = txt.get_width() + h // 12, txt.get_height() + h // 30
    pill = pygame.Surface((pw, ph), pygame.SRCALPHA)
    pygame.draw.rect(pill, (0, 0, 0, 170), (0, 0, pw, ph), border_radius=ph // 2)
    x, y = (w - pw) // 2, h - ph - int(h * 0.05)
    screen.blit(pill, (x, y))
    screen.blit(txt, (x + (pw - txt.get_width()) // 2, y + (ph - txt.get_height()) // 2))


def draw(screen: pygame.Surface, state: dict | None, font) -> bool:
    """Draw whatever the set-up state needs; True if it covered the whole screen."""
    if not isinstance(state, dict) or not state:
        return False
    mode = state.get("mode")
    if mode == "hotspot" and state.get("reason") == "manual":
        draw_full(screen, state, font)
        return True
    if mode == "hotspot":
        draw_corner(screen, state, font)
    elif mode == "connecting":
        draw_connecting(screen, font)
    return False
