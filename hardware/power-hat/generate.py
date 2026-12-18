#!/usr/bin/env python3
"""AmonaVision power HAT: the mic + buttons pHAT on a full HAT (65 x 56 mm) with a
12 V supply: one 5 V / 4 A converter for the Raspberry Pi (through its 5 V header
pins, with the Pi's own back-power "ideal diode") and one for a USB-C output to the
monitor (5 V, 3 A advertised). Generates the KiCad board from code.

  top:    the Pi's header (2x20 socket underneath), J2 MIC and J3 BUTTONS exactly as on
          the pHAT (hardware/phat-mic-buttons), only moved up to y = 16
  left:   the Pi's 5 V: Q2/Q3 ideal diode next to header pins 2 + 4
  middle: U1 (the Pi's converter) and U2 (the monitor's), side by side, fed by one
          +12V strip
  bottom: J4 12 V jack and J5 USB-C on the bottom edge, the same side as the Pi's
          HDMI ports (all cables leave on one side); the input protection between

The parts and nets come from circuit.py, which schematic.py also reads, and this
script reads the schematic's netlist back for the pin names and no-connect nets,
so board and schematic match (build.py checks it with KiCad's parity check).
Power nets are copper zones (polygons below); GND is poured on both layers.
Normally run through build.py (system python3, KiCad 9's pcbnew module).
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pcbnew
from pcbnew import FromMM, VECTOR2I

import circuit as cc

HERE = Path(__file__).resolve().parent
OUT = HERE / cc.PCB_FILE
FP_DIR = Path("/usr/share/kicad/footprints")
VERSION, VERSION_DATE, SCHEMATIC_FILE = cc.VERSION, cc.VERSION_DATE, cc.SCHEMATIC_FILE
_NS = uuid.UUID("3d0c8e52-9a41-4c7b-8f2e-5b6a1d9e7c30")   # fixed: stable UUIDs between runs


def symbol_uuid(ref: str, unit: int = 1) -> str:
    return str(uuid.uuid5(_NS, f"symbol:{ref}" + (f":{unit}" if unit > 1 else "")))


def schematic_pins() -> dict[tuple[str, str], tuple[str, str, str]]:
    """(ref, pin) -> (net, pin name, pin type), from the schematic's netlist (kicad-cli)."""
    sch = HERE / SCHEMATIC_FILE
    if not sch.exists():
        sys.exit(f"{SCHEMATIC_FILE} missing: run schematic.py first (build.py does)")
    with tempfile.TemporaryDirectory() as tmp:
        net = Path(tmp) / "hat.net"
        p = subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr",
                            "-o", str(net), str(sch)], capture_output=True, text=True)
        if p.returncode != 0:
            sys.exit(f"netlist export failed:\n{p.stdout}{p.stderr}")
        text = net.read_text()
    pins = {}
    for block in re.split(r"\(net \(code ", text)[1:]:
        name = re.search(r'\(name "((?:[^"\\]|\\.)*)"\)', block).group(1)
        for m in re.finditer(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)'
                             r'(?: \(pinfunction "([^"]*)"\))?(?: \(pintype "([^"]*)"\))?', block):
            pins[(m.group(1), m.group(2))] = (name, m.group(3) or "", m.group(4) or "")
    return pins


# --- board ---------------------------------------------------------------------------
W, H, CORNER = 65.0, 56.0, 3.0         # Raspberry Pi HAT, 56.0 with a through-hole socket
HOLE_KEEPOUT = 3.1                     # HAT spec: a 6.2 mm land round each hole, no copper

# --- the Pi header (top view, origin = top-left corner, y down) -----------------------
HDR_X0, ODD_Y, EVEN_Y, PITCH = 8.37, 4.77, 2.23, 2.54


def hdr(pin: int) -> tuple[float, float]:
    col = (pin - 1) // 2
    return (round(HDR_X0 + col * PITCH, 3), ODD_Y if pin % 2 else EVEN_Y)


# --- the pHAT's connectors (moved up from y = 24.5: the logo went to the side) --------
CONN_Y = 16.0
J2_X, J3_X, XH = 22.5, 42.5, 2.5
J2_LABELS = ["3V", "GND", "BCLK", "DOUT", "LRCL", "SEL"]
J3_LABELS = ["PRV", "REC", "PLY", "NXT", "GND"]


def j2(pin: int) -> tuple[float, float]:
    return (J2_X + (pin - 1) * XH, CONN_Y)


def j3(pin: int) -> tuple[float, float]:
    return (J3_X + (pin - 1) * XH, CONN_Y)


# --- placement -----------------------------------------------------------------------------
# (x, y, rotation) of each footprint's origin; for two-pad parts, `pad1` says on which
# side pad 1 must end up (the rotation is then found, not assumed).
U1_AT, U2_AT = (8.5, 33.5), (40.5, 33.5)


def buck_places(n: int, at, first_c: int, first_r: int) -> dict:
    """One converter cell around its IC (datasheet layout: input caps right at VIN/PGND,
    a small SW node, the divider next to FB, the output caps beside the inductor)."""
    x, y = at
    cn = first_c
    p = {
        f"U{n}": (x, y, 0),
        f"C{cn}": (x - 6.45, y - 1.15, "bottom"),      # CIN 10 uF: +12V (pad 1) down, GND up
        f"C{cn + 1}": (x - 4.5, y - 1.15, "bottom"),   # CHF 100 nF
        f"C{cn + 2}": (x + 4.5, y - 1.15, "top"),      # CBOOT: SW (pad 1) up
        f"C{cn + 3}": (x + 5.25, y + 1.1, "left"),     # CVCC
        f"R{first_r + 1}": (x + 5.25, y + 2.6, "left"),  # RFBB (FB on pad 1)
        f"R{first_r}": (x + 5.25, y + 4.1, "left"),      # RFBT
        f"L{n}": (x + 5.0, y - 8.3, "bottom"),         # SW (pad 1) towards the IC
    }
    for i in range(4):
        p[f"C{cn + 4 + i}"] = (x + 11.6, y - 11.3 + 2.35 * i, "left")   # COUT: out on pad 1
    return p


PLACE = {
    **buck_places(1, U1_AT, 2, 2),
    **buck_places(2, U2_AT, 10, 4),
    # the Pi's ideal diode: Q2 sources (pins 1-3, left) on +5V, drains on +5V_BUCK
    "Q2": (6.2, 13.5, 0),
    "Q3": (4.6, 20.5, 180),
    "R7": (6.0, 17.5, "left"),           # gate pull-down (Q2_G on pad 1)
    "R6": (4.6, 23.6, "top"),            # mirror's diode-side load (MIRROR on pad 1)
    "R10": (1.4, 17.4, "top"),           # LED: +5V on pad 1
    "D3": (1.4, 20.6, "bottom"),         # LED: K (pad 1) to GND, at the bottom
    # input: jack, fuse, TVS, reverse-polarity FET, bulk cap
    "J4": (29.0, 44.3, None),            # opening on the bottom edge, its front 0.3 mm over it
    "F1": (19.3, 49.5, "top"),
    "D1": (11.5, 51.5, "left"),
    "Q1": (12.5, 44.0, 270),             # sources (1-3) up to +12V, gate (4) at the left
    "D2": (6.6, 41.6, "left"),           # zener: K (pad 1, +12V) left
    "R1": (6.6, 43.9, "right"),          # gate pull-down: Q1_G (pad 1) towards Q1
    "C1": (28.0, 35.9, "bottom"),        # + (pad 1) down, on the +12V strip
    # USB-C out
    "J5": (51.0, 52.65, 0),              # opening on the bottom edge
    "R8": (47.4, 43.0, "left"),          # CC1 (pad 1) left
    "R9": (55.0, 43.0, "right"),         # CC2 (pad 1) right
    "R11": (55.0, 40.6, "left"),         # LED: +5V_USB (pad 1) left
    "D4": (58.0, 40.6, "right"),         # LED: K (pad 1) right
    # fan: J6 under the mic connector, R12 to its right (GPIO side, pad 1, outwards)
    "J6": (25.5, 25.5, 0),
    "R12": (37.6, 25.5, "right"),
}
FAN_5V_VIA = (18.65, 28.0)           # in U1's output strip; the 5 V runs on the back below J6's pins
FAN_GPIO_Y = 21.0                    # the PWM line's run on the back, below the mic connector
FAN_GPIO_VIA = (39.8, 25.5)

# --- tracks ----------------------------------------------------------------------------------
SIGNAL, POWER = 0.25, 0.5


def l45(start, turn_y, end):
    """Down from start to turn_y, 45 degrees across to end's x, then down to end."""
    (sx, sy), (ex, ey) = start, end
    return [start, (sx, turn_y), (ex, round(turn_y + abs(sx - ex), 3)), end]


WS_VIA = (hdr(35)[0], 12.5)


def button(pin: int, strip_y: float, j3_pin: int) -> list:
    out = (hdr(pin)[0] + PITCH / 2, 3.5)            # out between two odd-row pads
    return [hdr(pin), out, (out[0], strip_y), (j3(j3_pin)[0], strip_y), j3(j3_pin)]


# The pHAT's routes (connectors now at y = 16): buttons + 3V3 on top, I2S below
TOP_ROUTES = [
    ("+3V3", "F", POWER, l45(hdr(17), 9.5, j2(1))),
    ("+3V3", "F", POWER, [hdr(1), (hdr(1)[0], 7.0), (hdr(17)[0], 7.0)]),
    ("+5V", "F", 1.0, [hdr(2), hdr(4)]),
    ("BTN_NEXT", "F", SIGNAL, button(28, 6.0, 4)),
    ("BTN_PLAY", "F", SIGNAL, button(26, 6.5, 3)),
    ("BTN_REC", "F", SIGNAL, button(24, 7.0, 2)),
    ("BTN_PREV", "F", SIGNAL, button(22, 7.5, 1)),
    ("I2S_BCLK", "B", SIGNAL, [hdr(12)] + l45((hdr(12)[0] + 1.27, 3.5), 8.0, j2(3))),
    ("I2S_DIN", "B", SIGNAL, [hdr(38), (hdr(38)[0] + 1.27, 3.5), (hdr(38)[0] + 1.27, 9.0),
                              (37.0, 9.0), (j2(4)[0], CONN_Y), j2(4)]),
    ("I2S_WS", "F", SIGNAL, [hdr(35), WS_VIA]),
    ("I2S_WS", "B", SIGNAL, [WS_VIA, (36.0, WS_VIA[1]), j2(5)]),
]
SIGNAL_VIAS = [("I2S_WS", WS_VIA)]


# --- logo (the website's header mark + wordmark), now along the right edge -------------------
LOGO_VIEWBOX = (100, 330, 1660, 1150)
LOGO_LINE = [(163, 1406), (696, 400), (1220, 1416), (1690, 408)]
LOGO_STROKE = 96
LOGO_DOT = (696, 1112, 89)
LOGO_H = 4.0
LOGO_START = (60.8, 37.8)          # reads bottom-to-top along the right edge
WORDMARK_FONT = "Plus Jakarta Sans"


# ------------------------------------------------------------------------------------------
def mm(x, y) -> VECTOR2I:
    return VECTOR2I(FromMM(x), FromMM(y))


def to_mm(v) -> tuple[float, float]:
    return (round(pcbnew.ToMM(v.x), 4), round(pcbnew.ToMM(v.y), 4))


def add_outline(board):
    r = CORNER
    segs = [((r, 0), (W - r, 0)), ((W, r), (W, H - r)), ((W - r, H), (r, H)), ((0, H - r), (0, r))]
    for a, b in segs:
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(FromMM(0.1))
        s.SetStart(mm(*a))
        s.SetEnd(mm(*b))
        board.Add(s)
    k = r * (1 - 0.70710678)
    arcs = [((0, r), (k, k), (r, 0)), ((W - r, 0), (W - k, k), (W, r)),
            ((W, H - r), (W - k, H - k), (W - r, H)), ((r, H), (k, H - k), (0, H - r))]
    for a, m_, b in arcs:
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_ARC)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(FromMM(0.1))
        s.SetArcGeometry(mm(*a), mm(*m_), mm(*b))
        board.Add(s)


def footprint(lib_fp: str):
    lib, name = lib_fp.split(":")
    fp = pcbnew.FootprintLoad(str(FP_DIR / f"{lib}.pretty"), name)
    if fp is None:
        sys.exit(f"footprint not found: {lib_fp}")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def link(fp, ref):
    """Tie the footprint to its schematic symbol (KiCad's schematic parity check)."""
    fp.SetPath(pcbnew.KIID_PATH("/" + symbol_uuid(ref)))
    fp.SetSheetfile(SCHEMATIC_FILE)
    fp.SetSheetname("/")


def pad_xy(fp, number) -> tuple[float, float]:
    return to_mm(next(p for p in fp.Pads() if p.GetNumber() == number).GetPosition())


def place(fp, x, y, how):
    """Rotation given (a number), or found so pad 1 lands on the side `how` names."""
    fp.SetPosition(mm(x, y))
    if how is None or isinstance(how, (int, float)):
        fp.SetOrientationDegrees(how or 0)
        return
    for rot in (0, 90, 180, 270):
        fp.SetOrientationDegrees(rot)
        (x1, y1), (x2, y2) = pad_xy(fp, "1"), pad_xy(fp, "2")
        if {"left": x1 < x2 - 0.1, "right": x1 > x2 + 0.1,
                "top": y1 < y2 - 0.1, "bottom": y1 > y2 + 0.1}[how]:
            return
    sys.exit(f"{fp.GetReference()}: no rotation puts pad 1 {how}")


def place_header(board, fp):
    """Bottom side, every pad over the Pi pin with its number (checked, not assumed)."""
    board.Add(fp)
    target = {str(p): hdr(p) for p in range(1, 41)}
    for flip in (True, False):
        for rot in (0, 90, 180, 270):
            fp.SetOrientationDegrees(0)
            fp.SetPosition(mm(0, 0))
            if fp.IsFlipped() != flip:
                fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
            fp.SetOrientationDegrees(rot)
            p1 = next(p for p in fp.Pads() if p.GetNumber() == "1").GetPosition()
            fp.Move(mm(*target["1"]) - p1)
            if all(abs(pcbnew.ToMM(p.GetPosition().x) - target[p.GetNumber()][0]) < 1e-3
                   and abs(pcbnew.ToMM(p.GetPosition().y) - target[p.GetNumber()][1]) < 1e-3
                   for p in fp.Pads()):
                if flip:
                    return
    sys.exit("no orientation of the 2x20 socket matches the Pi header")


def place_jack(fp, x, y):
    """J4 with the plug's opening on the bottom edge: the sleeve pin (2) below the
    centre pin (1) (PJ-063AH: centre pin at the back, the front 12 mm in front of it)."""
    for rot in (0, 90, 180, 270):
        fp.SetOrientationDegrees(rot)
        fp.SetPosition(mm(x, y))
        (x1, y1), (x2, y2) = pad_xy(fp, "1"), pad_xy(fp, "2")
        if abs(x1 - x2) < 0.01 and y2 > y1:
            return
    sys.exit("no rotation of J4 opens downwards")


def text(board, s, x, y, size, layer=pcbnew.F_SilkS, bold=False, width=None, angle=0, justify=None):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetPosition(mm(x, y))
    t.SetLayer(layer)
    t.SetTextSize(mm(width or size, size))
    t.SetTextThickness(FromMM(max(0.12, size * (0.2 if bold else 0.15))))
    if angle:
        t.SetTextAngleDegrees(angle)
    if justify == "left":
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    if layer == pcbnew.B_SilkS:
        t.SetMirrored(True)
    board.Add(t)
    return t


def add_logo(board):
    """The mark and the wordmark, rotated 90 degrees: read from the bottom up along the
    right edge (the middle of the board is the power section now)."""
    vx, vy, vw, vh = LOGO_VIEWBOX
    k = LOGO_H / vh
    sx, sy = LOGO_START          # the mark's left end (in reading direction) on the centre line

    def pt(u, v):
        along = (u - vx) * k                 # reading direction: up the board
        across = (v - vy) * k - LOGO_H / 2   # below the text line -> to the right
        return mm(sx + across, sy - along)

    for a, b in zip(LOGO_LINE, LOGO_LINE[1:]):
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetLayer(pcbnew.F_SilkS)
        seg.SetWidth(FromMM(LOGO_STROKE * k))
        seg.SetStart(pt(*a))
        seg.SetEnd(pt(*b))
        board.Add(seg)
    cu, cv, r = LOGO_DOT
    dot = pcbnew.PCB_SHAPE(board)
    dot.SetShape(pcbnew.SHAPE_T_CIRCLE)
    dot.SetLayer(pcbnew.F_SilkS)
    dot.SetFilled(True)
    dot.SetWidth(0)
    dot.SetCenter(pt(cu, cv))
    dot.SetEnd(pt(cu + r, cv))
    board.Add(dot)

    px = LOGO_H / 28
    t = pcbnew.PCB_TEXT(board)
    t.SetText("AmonaVision")
    t.SetLayer(pcbnew.F_SilkS)
    t.SetUnresolvedFontName(WORDMARK_FONT)
    t.SetBold(True)
    if not t.ResolveFont(None) or t.GetFontName() != WORDMARK_FONT:
        sys.exit(f"font '{WORDMARK_FONT}' not installed — see fonts/ (build.py installs it)")
    t.SetTextSize(mm(18.4 * px, 18.4 * px))
    t.SetTextAngleDegrees(90)
    t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    t.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
    t.SetPosition(mm(sx, sy - (vw * k + 12 * px)))
    board.Add(t)


# --- copper zones --------------------------------------------------------------------------
def cell(at, pts):
    return [(round(at[0] + x, 3), round(at[1] + y, 3)) for x, y in pts]


def buck_zones(n, at, out):
    """SW node and output copper of one converter (its +12V side is in PLUS12)."""
    return [
        (f"SW{n}", "F", cell(at, [(1.7, -6.6), (8.95, -6.6), (8.95, -4.2), (5.15, -4.2),
                                  (5.15, -1.42), (1.7, -1.42)])),
        (out, "F", cell(at, [(1.0, -12.5), (10.9, -12.5), (10.9, -3.2), (9.5, -3.2),
                             (9.5, -9.75), (1.0, -9.75)])),
    ]


def hole_arc(cx, cy, r, a0, a1, steps=16):
    return [(round(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)), 3),
             round(cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)), 3)) for i in range(steps + 1)]


_R5V = HOLE_KEEPOUT + 0.02    # the Pi's 5 V hugs H1's land: up round its right side...
_A_TOP = math.degrees(math.asin(max(-1.0, (0.35 - 3.5) / _R5V)))   # ...to the top edge clearance
PLUS5V_CORRIDOR = ([(0.9, 15.3), (0.9, 6.8), (3.5, 6.8)]
                   + hole_arc(3.5, 3.5, _R5V, 88, _A_TOP)
                   + [(12.2, 0.35), (12.2, 3.45), (7.35, 3.45), (7.35, 7.6), (5.0, 7.6),
                      (5.0, 14.6), (2.2, 14.6), (2.2, 15.3)])
PLUS12 = [(0.9, 32.3), (6.75, 32.3), (6.75, 38.4), (32.9, 38.4), (32.9, 32.3), (38.75, 32.3),
          (38.75, 40.4), (15.3, 40.4), (15.3, 42.6), (11.2, 42.6), (11.2, 40.4), (5.8, 40.4),
          (5.8, 42.4), (0.9, 42.4)]
ZONES = [
    # (net, layer, outline) — power copper, above the GND pours
    ("+12V", "F", PLUS12),
    ("+12V_F", "F", [(7.0, 45.0), (15.6, 45.0), (15.6, 48.3), (22.4, 48.3), (22.4, 55.6), (7.0, 55.6)]),
    *buck_zones(1, U1_AT, "+5V_BUCK"),
    *buck_zones(2, U2_AT, "+5V_USB"),
    # U1's output up to the ideal diode's drains
    ("+5V_BUCK", "F", [(7.6, 7.8), (19.4, 7.8), (19.4, 30.3), (17.9, 30.3), (17.9, 23.75),
                       (9.4, 23.75), (9.4, 22.0), (7.6, 22.0)]),
    # U2's output down to the USB-C (the VBUS pads take tracks from the bar)
    ("+5V_USB", "F", [(49.95, 30.3), (51.35, 30.3), (51.35, 30.8), (53.15, 30.8), (53.15, 44.9),
                      (54.1, 44.9), (54.1, 45.7), (47.9, 45.7), (47.9, 44.9), (49.95, 44.9)]),
    # the Pi's 5 V: from Q2's sources, round H1, to header pins 2 + 4 (both layers)
    ("+5V", "F", PLUS5V_CORRIDOR),
    ("+5V", "B", [p for p in PLUS5V_CORRIDOR if p[1] <= 8.4] + [(5.0, 8.4), (0.9, 8.4)]),
]
PLUS5V_VIAS = [(1.8, 7.7), (3.3, 7.7), (4.4, 7.7)]   # tie the two layers' +5V together


def buck_tracks(n, at, cn, rn, out):
    """The small signals of one cell, from pad to pad."""
    x, y = at
    return [
        (f"FB{n}", "F", SIGNAL, [("U", "5"), ("R", rn + 1, "1"), ("R", rn, "1")]),
        (f"VCC{n}", "F", SIGNAL, [("U", "6"), ("C", cn + 3, "1")]),
        (f"BOOT{n}", "F", SIGNAL, [("U", "7"), ("C", cn + 2, "2")]),
        ("+12V", "F", SIGNAL, [("U", "2"), ("U", "3")]),             # EN on VIN
        (out, "F", SIGNAL, [("R", rn, "2"), (x + 10.2, y + 4.1), (x + 10.2, y - 3.25)]),   # sense
    ]


def buck_vias(at):
    """GND stitching next to each cell's ground pads (the IC's pad has its own vias)."""
    x, y = at
    pts = [(-6.45, -3.6), (-4.5, -3.0), (-3.0, -3.1), (7.1, 1.1), (7.1, 2.6), (-0.3, 3.1), (1.1, 3.1)]
    pts += [(14.3, -11.3 + 2.35 * i) for i in range(4)]
    return [(round(x + dx, 3), round(y + dy, 3)) for dx, dy in pts]


GND_VIAS = [
    # the pHAT's (those clear of the power section)
    (19.5, 8.2), (32.0, 7.6), (38.75, 13.5), (58.0, 12.0),
    # around the power section
    *buck_vias(U1_AT), *buck_vias(U2_AT),
    (6.9, 18.8), (4.6, 25.4), (1.4, 22.6), (4.6, 43.9), (14.6, 53.0), (14.6, 50.0),
    (26.0, 31.2), (30.0, 31.2), (22.5, 32.5), (23.5, 47.5), (31.0, 49.0), (60.0, 40.6),
    (2.0, 26.0), (5.0, 26.0), (2.0, 29.0), (5.0, 29.0), (24.0, 29.3), (34.6, 28.6),
    (36.0, 44.0), (42.0, 44.0), (44.0, 40.0), (57.5, 25.0), (57.5, 31.0),
]


def build() -> pcbnew.BOARD:
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(2)
    ds = board.GetDesignSettings()
    ds.m_TrackMinWidth = FromMM(0.15)
    ds.m_MinClearance = FromMM(0.2)
    ds.m_CopperEdgeClearance = FromMM(0.3)
    ds.m_ViasMinSize = FromMM(0.5)
    ds.m_MinThroughDrill = FromMM(0.3)
    ds.m_TentViasFront = True
    ds.m_TentViasBack = True
    nc = ds.m_NetSettings.GetDefaultNetclass()
    nc.SetClearance(FromMM(0.2))
    nc.SetTrackWidth(FromMM(SIGNAL))
    nc.SetViaDiameter(FromMM(0.6))
    nc.SetViaDrill(FromMM(0.3))

    add_outline(board)
    nets = {}

    def net(name):
        if name not in nets:
            nets[name] = pcbnew.NETINFO_ITEM(board, name)
            board.Add(nets[name])
        return nets[name]

    sch = schematic_pins()
    fps = {}
    for ref, spec in cc.PARTS.items():
        fp = footprint(spec["fp"])
        fp.SetReference(ref)
        fp.SetValue(spec["value"])
        fp.SetField("LCSC", spec["lcsc"])
        fp.GetFieldByName("LCSC").SetVisible(False)
        fp.Reference().SetVisible(False)
        link(fp, ref)
        if ref == "J1":
            place_header(board, fp)
        else:
            if ref in ("J2", "J3"):
                fp.SetPosition(mm(*(j2(1) if ref == "J2" else j3(1))))
            elif ref == "J4":
                place_jack(fp, *PLACE["J4"][:2])
            else:
                place(fp, *PLACE[ref])
            board.Add(fp)
        fps[ref] = fp
        for p in fp.Pads():
            num = p.GetNumber()
            if num == "":
                continue                            # paste-only pads (the IC's thermal pad)
            name = spec["pins"].get(num)
            sch_net, function, pintype = sch[(ref, num)]
            if name is None:
                if not sch_net.startswith("unconnected-("):
                    sys.exit(f"{ref} pin {num}: unused here, but on {sch_net} in the schematic")
                name = sch_net
            elif name != sch_net:
                sys.exit(f"{ref} pin {num}: {name} here, {sch_net} in the schematic")
            p.SetNet(net(name))
            p.SetPinFunction(function)
            p.SetPinType(pintype)

    for i, (x, y) in enumerate(cc.HOLES, 1):
        h = footprint("MountingHole:MountingHole_2.7mm_M2.5")
        h.SetReference(f"H{i}")
        h.SetValue("MountingHole M2.5")
        link(h, f"H{i}")
        h.SetPosition(mm(x, y))
        h.Reference().SetVisible(False)
        board.Add(h)

    def add_track(netname, side, width, pts):
        layer = pcbnew.F_Cu if side == "F" else pcbnew.B_Cu
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            t = pcbnew.PCB_TRACK(board)
            t.SetStart(mm(*a))
            t.SetEnd(mm(*b))
            t.SetWidth(FromMM(width))
            t.SetLayer(layer)
            t.SetNet(net(netname))
            board.Add(t)

    def add_via(netname, x, y, size=0.6, drill=0.3):
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(mm(x, y))
        v.SetWidth(pcbnew.F_Cu, FromMM(size))
        v.SetDrill(FromMM(drill))
        v.SetNet(net(netname))
        board.Add(v)

    def P(ref, pad):
        return pad_xy(fps[ref], pad)

    for route in TOP_ROUTES:
        add_track(*route)
    for name, (x, y) in SIGNAL_VIAS:
        add_via(name, x, y)

    # Converter cells: the small signals, pad to pad
    for n, at, cn, rn, out in ((1, U1_AT, 2, 2, "+5V_BUCK"), (2, U2_AT, 10, 4, "+5V_USB")):
        for netname, side, width, pts in buck_tracks(n, at, cn, rn, out):
            xy = []
            for p in pts:
                if p[0] == "U":
                    xy.append(P(f"U{n}", p[1]))
                elif p[0] in ("R", "C"):
                    xy.append(P(f"{p[0]}{p[1]}", p[2]))
                else:
                    xy.append(p)
            add_track(netname, side, width, xy)

    # Ideal diode: mirror pair, gate, LED
    g, c2, r7 = P("Q2", "4"), P("Q3", "3"), P("R7", "1")
    add_track("Q2_G", "F", SIGNAL, [g, (r7[0], g[1] + 0.9), r7, (r7[0], c2[1] - 0.6), c2])
    add_track("MIRROR", "F", SIGNAL, [P("Q3", "2"), P("Q3", "5"), P("Q3", "6")])
    q3c1, r6 = P("Q3", "6"), P("R6", "1")
    add_track("MIRROR", "F", SIGNAL, [q3c1, (q3c1[0], r6[1] - 0.8), r6])
    add_track("+5V_BUCK", "F", 0.3, [P("Q3", "1"), (8.0, P("Q3", "1")[1])])
    e2, r10 = P("Q3", "4"), P("R10", "1")                # E2 (Pi side) to +5V, through R10's pad
    add_track("+5V", "F", 0.3, [e2, (2.45, e2[1]), (2.45, r10[1]), r10])
    add_track("+5V", "F", 0.3, [r10, (r10[0], 15.0)])
    add_track("LED_PI", "F", SIGNAL, [P("R10", "2"), P("D3", "2")])

    # Input: jack -> fuse (the rest is zones), gate network
    add_track("+12V_IN", "F", 1.5, [P("J4", "1"), (P("F1", "1")[0], P("J4", "1")[1]), P("F1", "1")])
    q1g = P("Q1", "4")
    add_track("Q1_G", "F", SIGNAL, [P("D2", "2"), (q1g[0], P("D2", "2")[1]), q1g])
    r1 = P("R1", "1")
    add_track("Q1_G", "F", SIGNAL, [r1, (P("D2", "2")[0], r1[1]), P("D2", "2")])
    add_track("GND", "F", SIGNAL, [P("R1", "2"), (4.6, P("R1", "2")[1])])
    add_track("+12V", "F", SIGNAL, [P("D2", "1"), (P("D2", "1")[0], 41.0)])

    # USB-C: VBUS from the bar; CC on the back to the 10 k pull-ups; LED
    for vbus in ("A4", "A9"):
        x, y = P("J5", vbus)
        add_track("+5V_USB", "F", 0.6, [(x, 45.3), (x, y)])
    for cc_pin, via, r in (("A5", (49.75, 46.8), "R8"), ("B5", (52.55, 46.9), "R9")):
        x, y = P("J5", cc_pin)
        rx, ry = P(r, "1")
        top = (rx, ry + 0.9)
        add_track(f"CC{cc_pin[0] == 'A' and 1 or 2}", "F", 0.2, [(x, y), (x, y - 0.9), via])
        add_track(f"CC{cc_pin[0] == 'A' and 1 or 2}", "B", 0.25, [via, (via[0], top[1]), top])
        add_track(f"CC{cc_pin[0] == 'A' and 1 or 2}", "F", 0.25, [top, (rx, ry)])
        add_via(f"CC{cc_pin[0] == 'A' and 1 or 2}", *via)
        add_via(f"CC{cc_pin[0] == 'A' and 1 or 2}", *top)
    for r in ("R8", "R9", "R11"):
        x, y = P(r, "2" if r != "R11" else "1")
        add_track("+5V_USB", "F", 0.4, [(x, y), (51.8, y)])
    add_track("LED_USB", "F", SIGNAL, [P("R11", "2"), P("D4", "2")])
    add_track("GND", "F", SIGNAL, [P("D4", "1"), (60.0, 40.6)])
    for gnd in ("A1", "B1"):                      # the GND pins, out to the shell legs
        x, y = P("J5", gnd)
        add_track("GND", "F", 0.5, [(x, y), (x + (-1.0 if x < 51 else 1.0), y)])

    # Fan: 5 V on the back from U1's output strip; GPIO4 on the back under the mic connector
    j6p2, j6p4 = P("J6", "2"), P("J6", "4")
    add_via("+5V_BUCK", *FAN_5V_VIA)
    add_track("+5V_BUCK", "B", POWER, [FAN_5V_VIA, (j6p2[0] - 0.7, FAN_5V_VIA[1]),
                                       (j6p2[0], FAN_5V_VIA[1] - 0.7), j6p2])
    g7 = hdr(7)
    add_track("FAN_GPIO", "B", SIGNAL, [g7, (g7[0], FAN_GPIO_Y), (FAN_GPIO_VIA[0], FAN_GPIO_Y), FAN_GPIO_VIA])
    add_via("FAN_GPIO", *FAN_GPIO_VIA)
    add_track("FAN_GPIO", "F", SIGNAL, [FAN_GPIO_VIA, P("R12", "1")])
    add_track("FAN_PWM", "F", SIGNAL, [P("R12", "2"), j6p4])

    for x, y in GND_VIAS:
        add_via("GND", x, y)
    for x, y in PLUS5V_VIAS:
        add_via("+5V", x, y)

    # Silkscreen
    add_logo(board)
    text(board, f"power HAT {VERSION}", 56.9, 23.0, 0.8, angle=90)
    text(board, "MIC I2S", J2_X + 2.5 * XH, CONN_Y - 3.6, 0.8, bold=True)
    text(board, "BUTTONS", J3_X + 2.0 * XH, CONN_Y - 3.6, 0.8, bold=True)
    for i, lab in enumerate(J2_LABELS, 1):
        text(board, lab, j2(i)[0], CONN_Y + 4.6, 0.8, width=0.55)
    for i, lab in enumerate(J3_LABELS, 1):
        text(board, lab, j3(i)[0], CONN_Y + 4.6, 0.8)
    text(board, "1", hdr(1)[0] - 2.0, 6.4, 0.8)
    text(board, "12V IN", 40.3, 48.9, 1.0, bold=True)
    text(board, "+ centre", 40.3, 50.5, 0.8)
    text(board, "3A max", 40.3, 51.8, 0.8)
    text(board, "USB-C 5V 3A", 59.0, 45.4, 0.8, bold=True)
    text(board, "monitor", 59.0, 46.7, 0.8)
    text(board, "PI", 1.4, 24.0, 0.8)
    text(board, "USB", 58.0, 39.1, 0.8)
    text(board, "Pi 5V", 13.0, 9.6, 0.8, bold=True)
    text(board, "FAN", 37.6, 27.6, 0.8, bold=True)
    for i, lab in enumerate(["GND", "5V", "TCH", "PWM"], 1):     # just under J6, clear of U2's input cap
        text(board, lab, P("J6", str(i))[0], 29.75, 0.8, width=0.55)
    text(board, "BUTTONS  PRV=GPIO25  REC=8  PLY=7  NXT=1", 32.5, 35.0, 0.8, pcbnew.B_SilkS)
    text(board, "MIC  BCLK=GPIO18  DOUT=20  LRCL=19  SEL=GND", 32.5, 36.6, 0.8, pcbnew.B_SilkS)
    text(board, "12V IN -> PI 5V (pins 2+4, ideal diode) + USB-C 5V 3A", 32.5, 38.2, 0.8, pcbnew.B_SilkS)
    text(board, "JLCJLCJLCJLC", 32.5, 21.6, 0.8, pcbnew.B_SilkS)
    text(board, "FAN  5V  GND  PWM=GPIO4 (pin 7) via 1k, on/off", 32.5, 39.8, 0.8, pcbnew.B_SilkS)

    # Copper: power zones, then GND everywhere else on both layers
    for name, side, pts in ZONES:
        zone(board, net(name), pcbnew.F_Cu if side == "F" else pcbnew.B_Cu, pts, priority=1,
             clearance=0.2 if name == "+5V" else 0.3)
    for x, y in cc.HOLES:                       # the holes' lands: no copper on either layer
        keepout(board, hole_arc(x, y, HOLE_KEEPOUT, 0, 360, 36)[:-1])
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        zone(board, net("GND"), layer, [(0.3, 0.3), (W - 0.3, 0.3), (W - 0.3, H - 0.3), (0.3, H - 0.3)],
             priority=0)
    return board


def keepout(board, pts):
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    layers = pcbnew.LSET()
    layers.AddLayer(pcbnew.F_Cu)
    layers.AddLayer(pcbnew.B_Cu)
    z.SetLayerSet(layers)
    z.SetDoNotAllowCopperPour(True)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(True)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    o = z.Outline()
    o.NewOutline()
    for x, y in pts:
        o.Append(FromMM(x), FromMM(y))
    board.Add(z)


def zone(board, net, layer, pts, priority, clearance=0.3):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(net)
    z.SetAssignedPriority(priority)
    z.SetLocalClearance(FromMM(clearance))
    z.SetMinThickness(FromMM(0.25))
    z.SetThermalReliefGap(FromMM(0.3))
    z.SetThermalReliefSpokeWidth(FromMM(0.5))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)   # power copper: solid onto the pads
    o = z.Outline()
    o.NewOutline()
    for x, y in pts:
        o.Append(FromMM(x), FromMM(y))
    board.Add(z)
    return z


def fill_zones(path: Path) -> pcbnew.BOARD:
    board = pcbnew.LoadBoard(str(path))
    board.BuildConnectivity()
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.Save(str(path))
    return board


if __name__ == "__main__":
    build().Save(str(OUT))
    b = fill_zones(OUT)
    print(f"wrote {OUT.name}: {len(list(b.GetFootprints()))} footprints, "
          f"{len(list(b.GetTracks()))} tracks/vias, {b.GetNetCount() - 1} nets")
