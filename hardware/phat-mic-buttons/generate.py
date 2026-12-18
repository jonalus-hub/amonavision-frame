#!/usr/bin/env python3
"""AmonaVision mic + buttons pHAT — generates the KiCad board from code.

A 65 x 30 mm board (Raspberry Pi Zero size, pHAT) that sits on the Pi's 40-pin
header (Pi Zero or Pi 4) through a 2x20 female socket on its underside, and
gives the frame two latching JST XH connectors:

  J2 MIC, JST XH 6 pins, in the order of the Adafruit I2S MEMS mic breakout's
  header (3V GND BCLK DOUT LRCL SEL), so a straight 6-wire cable fits:
     1 3V   2 GND   3 BCLK (GPIO18)   4 DOUT (GPIO20)   5 LRCL = WS (GPIO19)
     6 SEL, tied to GND -> the mic is the left channel (as on AV3; the breakout
       also pulls SEL down itself)
  J3 BUTTONS, JST XH 5 pins, the buttons on AmonaVision3's pins 22-28 (a row on the
  header's outer side, GND on pin 20), in the header's order:
     1 previous (GPIO25)   2 record (GPIO8)   3 play (GPIO7)   4 next (GPIO1)   5 GND
  J4 FAN, JST XH 4 pins, in a PC fan cable's order (since v1.4):
     1 GND   2 +5V (header pins 2 + 4)   3 tach (not connected)
     4 PWM: GPIO4 (pin 7) through R1 1 k. Used as on / off: the kernel's gpio-fan
       overlay switches it (dtoverlay=gpio-fan,gpiopin=4,...); GPIO18, the only
       hardware PWM near pins 1-4, is the mic's clock.

and four M2.5 holes at the Pi's own positions. No decoupling here: the Adafruit
breakout has 0.1 uF + 1 uF next to the mic. Buttons switch to GND; the Pi's
internal pull-ups (gpiozero) do the rest.

The schematic (schematic.py) is written from the same data, and this script reads
its netlist back for the pin names and the no-connect nets, so the two match.
Normally run through build.py (system python3, KiCad 9's pcbnew module):
schematic, ERC, this board, DRC with the schematic parity check, JLCPCB files.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pcbnew
from pcbnew import FromMM, VECTOR2I

HERE = Path(__file__).resolve().parent
OUT = HERE / "amonavision-phat.kicad_pcb"
FP_DIR = Path("/usr/share/kicad/footprints")
VERSION = "v1.4"
VERSION_DATE = "2026-12-18"     # the schematic's title block; bump with VERSION

# Board <-> schematic link (schematic.py writes the schematic from this same data):
# each footprint's path is "/" + the UUID of its symbol on the schematic's root sheet.
SCHEMATIC_FILE = "amonavision-phat.kicad_sch"
_NS = uuid.UUID("6f1c2d64-5b1e-4f0e-9a7e-0a3c6b1f8e21")   # fixed: stable UUIDs between runs


def symbol_uuid(ref: str) -> str:
    return str(uuid.uuid5(_NS, f"symbol:{ref}"))


def schematic_pins() -> dict[tuple[str, str], tuple[str, str, str]]:
    """(ref, pin) -> (net, pin name, pin type), from the schematic's netlist (kicad-cli).
    The board takes the pin names/types and the schematic's "unconnected-(...)" nets
    from here, and its own nets (below) must agree with it: KiCad's schematic parity
    check (build.py) then finds nothing to update."""
    sch = HERE / SCHEMATIC_FILE
    if not sch.exists():
        sys.exit(f"{SCHEMATIC_FILE} missing: run schematic.py first (build.py does)")
    with tempfile.TemporaryDirectory() as tmp:
        net = Path(tmp) / "phat.net"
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

# --- board -------------------------------------------------------------------------
W, H, CORNER = 65.0, 30.0, 3.0
HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 26.5), (61.5, 26.5)]      # Pi Zero / pHAT, M2.5

# --- Pi header (top view, origin = top-left corner, y down) --------------------------
# Centred between the two top holes (KiCad's Raspberry_Pi_Zero footprint: pin 1 is
# 4.87 mm from the hole along the header); odd pins on the inner row.
HDR_X0, ODD_Y, EVEN_Y, PITCH = 8.37, 4.77, 2.23, 2.54


def hdr(pin: int) -> tuple[float, float]:
    col = (pin - 1) // 2
    return (round(HDR_X0 + col * PITCH, 3), ODD_Y if pin % 2 else EVEN_Y)


PI_NETS = {
    1: "+3V3", 17: "+3V3", 12: "I2S_BCLK", 35: "I2S_WS", 38: "I2S_DIN",   # 1+17 tied, as on the Pi
    2: "+5V", 4: "+5V",               # 5V: the fan's supply (J4), 2+4 tied as on the Pi
    7: "FAN_GPIO",                    # GPIO4: the fan on / off (through R1 to J4)
    22: "BTN_PREV", 24: "BTN_REC", 26: "BTN_PLAY", 28: "BTN_NEXT",   # AV3's wiring (pins 20-28)
    **{p: "GND" for p in (6, 9, 14, 20, 25, 30, 34, 39)},
}

# --- connectors ---------------------------------------------------------------------
CONN_Y = 24.5
J2_X, J2_NETS = 22.5, ["+3V3", "GND", "I2S_BCLK", "I2S_DIN", "I2S_WS", "GND"]   # Adafruit order
J3_X, J3_NETS = 42.5, ["BTN_PREV", "BTN_REC", "BTN_PLAY", "BTN_NEXT", "GND"]   # header order
J2_LABELS = ["3V", "GND", "BCLK", "DOUT", "LRCL", "SEL"]   # the breakout's own pin names
J3_LABELS = ["PRV", "REC", "PLY", "NXT", "GND"]   # 0.8 mm text in a 2.5 mm pitch
# J4 FAN: bottom-left, a row above J2/J3, clear of H3 and of J2's courtyard
J4_X, J4_Y = 5.5, 17.5
J4_NETS = ["GND", "+5V", None, "FAN_PWM"]       # PC fan order: GND, power, tach (unused), PWM
J4_LABELS = ["GND", "5V", "TCH", "PWM"]
R1_AT = (14.45, 13.0)                            # 1 k in the PWM line, pad 1 (GPIO side) up; between
                                                 # the logo's mark and its wordmark, above J4's courtyard
XH = 2.5


def j2(pin: int) -> tuple[float, float]:
    return (J2_X + (pin - 1) * XH, CONN_Y)


def j3(pin: int) -> tuple[float, float]:
    return (J3_X + (pin - 1) * XH, CONN_Y)


def j4(pin: int) -> tuple[float, float]:
    return (J4_X + (pin - 1) * XH, J4_Y)


# --- parts (JLCPCB / LCSC) -------------------------------------------------------------
PARTS = {
    "J1": dict(lib="Connector_PinSocket_2.54mm", fp="PinSocket_2x20_P2.54mm_Vertical",
               value="RPi 40-pin (2x20 female)", lcsc="C50982", side="bottom"),
    "J2": dict(lib="Connector_JST", fp="JST_XH_B6B-XH-A_1x06_P2.50mm_Vertical",
               value="MIC B6B-XH-A", lcsc="C144397", pos=j2(1)),
    "J3": dict(lib="Connector_JST", fp="JST_XH_B5B-XH-A_1x05_P2.50mm_Vertical",
               value="BUTTONS B5B-XH-A", lcsc="C157991", pos=j3(1)),
    "J4": dict(lib="Connector_JST", fp="JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical",
               value="FAN B4B-XH-A", lcsc="C144395", pos=j4(1)),
    "R1": dict(lib="Resistor_SMD", fp="R_0603_1608Metric",
               value="1k", lcsc="C21190", pos=R1_AT, rot=270),
}
R1_NETS = {1: "FAN_GPIO", 2: "FAN_PWM"}

# --- tracks --------------------------------------------------------------------------------
SIGNAL, POWER = 0.25, 0.5


def l45(start, turn_y, end):
    """Down from start to turn_y, 45 degrees across to end's x, then down to end."""
    (sx, sy), (ex, ey) = start, end
    return [start, (sx, turn_y), (ex, round(turn_y + abs(sx - ex), 3)), end]


# Top: buttons + 3V3. Bottom: the I2S lines.
# Tracks from even (outer-row) pins leave between two odd-row pads.
# DOUT (pin 38) runs left at y=9 to J2 pin 4; LRCL (pin 35) must end to its right
# (J2 pin 5), so it starts on top and drops to the bottom below DOUT (via at
# y=12.5) — the two never cross.
# The buttons (pins 22-28, outer row) run right in the strip between the header
# and the logo (nested Ls, y 6-7.5: NEXT, the one going furthest, on top), then
# straight down to J3 between the wordmark (x < 42) and LRCL (x = 51.55). Header
# order = J3 order, so they never cross.
WS_VIA = (hdr(35)[0], 12.5)
FAN_VIA = (hdr(7)[0], 12.2)


def button(pin: int, strip_y: float, j3_pin: int) -> list:
    out = (hdr(pin)[0] + PITCH / 2, 3.5)            # out between two odd-row pads
    return [hdr(pin), out, (out[0], strip_y), (j3(j3_pin)[0], strip_y), j3(j3_pin)]

ROUTES = [
    ("+3V3", "F", POWER, l45(hdr(17), 10.0, j2(1))),
    ("+3V3", "F", POWER, [hdr(1), (hdr(1)[0], 7.0), (hdr(17)[0], 7.0)]),   # pin 1 joins pin 17's track
    # The schematic's Pi symbol stacks pins 1+17 (3V3) and 2+4 (5V) as one pin each, because
    # the Pi joins them; the board joins them too, so it matches. 5V goes nowhere else.
    ("+5V", "F", POWER, [hdr(2), hdr(4)]),
    ("BTN_NEXT", "F", SIGNAL, button(28, 6.0, 4)),
    ("BTN_PLAY", "F", SIGNAL, button(26, 6.5, 3)),
    ("BTN_REC", "F", SIGNAL, button(24, 7.0, 2)),
    ("BTN_PREV", "F", SIGNAL, button(22, 7.5, 1)),
    ("I2S_BCLK", "B", SIGNAL, [hdr(12)] + l45((hdr(12)[0] + 1.27, 3.5), 8.0, j2(3))),
    ("I2S_DIN", "B", SIGNAL, [hdr(38), (hdr(38)[0] + 1.27, 3.5), (hdr(38)[0] + 1.27, 9.0),
                              (37.0, 9.0), (j2(4)[0], 16.0), j2(4)]),
    ("I2S_WS", "F", SIGNAL, [hdr(35), WS_VIA]),
    # Fan: 5 V from pin 2 down the left side (between H1 and pin 1) to J4 pin 2;
    # GPIO4 (pin 7) on the back under the 3V3 track, then R1 and J4 pin 4
    ("+5V", "F", POWER, [hdr(2), (6.9, hdr(2)[1]), (6.9, 15.2), (j4(2)[0], 16.3), j4(2)]),
    ("FAN_GPIO", "B", SIGNAL, [hdr(7), (hdr(7)[0], FAN_VIA[1])]),
    ("FAN_GPIO", "F", SIGNAL, [FAN_VIA, (R1_AT[0], FAN_VIA[1]), (R1_AT[0], R1_AT[1] - 0.825)]),
    ("FAN_PWM", "F", SIGNAL, [(R1_AT[0], R1_AT[1] + 0.825), (R1_AT[0], 15.6),
                              (j4(4)[0], 15.6 + R1_AT[0] - j4(4)[0]), j4(4)]),
    ("I2S_WS", "B", SIGNAL, [WS_VIA, (39.5, WS_VIA[1]), (j2(5)[0], 19.5), j2(5)]),
]
SIGNAL_VIAS = [("I2S_WS", WS_VIA), ("FAN_GPIO", FAN_VIA)]
GND_VIAS = [(5, 14.5), (16, 22.5), (12, 26), (19.5, 8.2), (38.75, 15), (58, 12), (58, 20),   # clear of logo/texts/3V3
            # The bottom plane between the header, BCLK and DOUT is enclosed; it used to reach
            # the rest through pin 25's top side, which the buttons' strip now fences in.
            (32.0, 7.6)]

# --- logo: the website's header mark (jonalus-hub/amonavision-web, index.html) ---------
# A zigzag "AV" stroke with round caps/joins and a dot inside the A, in a
# 1660 x 1150 viewBox; next to it the "AmonaVision" wordmark in Plus Jakarta Sans
# Bold, laid out like the site's header (mark 28 px tall, 12 px gap, text 18.4 px).
LOGO_VIEWBOX = (100, 330, 1660, 1150)
LOGO_LINE = [(163, 1406), (696, 400), (1220, 1416), (1690, 408)]
LOGO_STROKE = 96
LOGO_DOT = (696, 1112, 89)
LOGO_X, LOGO_CY, LOGO_H = 7.0, 11.0, 4.5          # left edge, vertical centre, height (mm)
WORDMARK_FONT = "Plus Jakarta Sans"                # fonts/PlusJakartaSans-Bold.ttf (SIL OFL)


# ------------------------------------------------------------------------------------------
def mm(x, y) -> VECTOR2I:
    return VECTOR2I(FromMM(x), FromMM(y))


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
    k = r * (1 - 0.70710678)          # mid-point of each corner arc
    arcs = [((0, r), (k, k), (r, 0)), ((W - r, 0), (W - k, k), (W, r)),
            ((W, H - r), (W - k, H - k), (W - r, H)), ((r, H), (k, H - k), (0, H - r))]
    for a, m_, b in arcs:
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_ARC)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(FromMM(0.1))
        s.SetArcGeometry(mm(*a), mm(*m_), mm(*b))
        board.Add(s)


def footprint(lib, name):
    fp = pcbnew.FootprintLoad(str(FP_DIR / f"{lib}.pretty"), name)
    if fp is None:
        sys.exit(f"footprint not found: {lib}:{name}")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))    # "lib:name", as the schematic symbol gives it
    return fp


def load(ref, spec):
    fp = footprint(spec["lib"], spec["fp"])
    fp.SetReference(ref)
    fp.SetValue(spec["value"])
    fp.SetField("LCSC", spec["lcsc"])
    fp.GetFieldByName("LCSC").SetVisible(False)   # for the BOM only, not printed on the board
    fp.Reference().SetVisible(False)     # the board's own labels say what each part is
    link(fp, ref)
    return fp


def link(fp, ref):
    """Tie the footprint to its schematic symbol (KiCad's schematic parity check)."""
    fp.SetPath(pcbnew.KIID_PATH("/" + symbol_uuid(ref)))
    fp.SetSheetfile(SCHEMATIC_FILE)
    fp.SetSheetname("/")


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


def text(board, s, x, y, size, layer=pcbnew.F_SilkS, bold=False, width=None):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetPosition(mm(x, y))
    t.SetLayer(layer)
    t.SetTextSize(mm(width or size, size))
    t.SetTextThickness(FromMM(max(0.12, size * (0.2 if bold else 0.15))))
    if layer == pcbnew.B_SilkS:
        t.SetMirrored(True)
    board.Add(t)


def add_logo(board):
    """The mark, drawn exactly: segments (KiCad's round ends make the round joins)
    and a filled dot; then the wordmark, left-aligned and centred on the mark."""
    vx, vy, vw, vh = LOGO_VIEWBOX
    k = LOGO_H / vh
    top = LOGO_CY - LOGO_H / 2

    def pt(u, v):
        return mm(LOGO_X + (u - vx) * k, top + (v - vy) * k)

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

    px = LOGO_H / 28                                   # one "px" of the site's header
    t = pcbnew.PCB_TEXT(board)
    t.SetText("AmonaVision")
    t.SetLayer(pcbnew.F_SilkS)
    t.SetUnresolvedFontName(WORDMARK_FONT)
    t.SetBold(True)
    if not t.ResolveFont(None) or t.GetFontName() != WORDMARK_FONT:   # via fontconfig
        sys.exit(f"font '{WORDMARK_FONT}' not installed — see fonts/ (build.py installs it)")
    t.SetTextSize(mm(18.4 * px, 18.4 * px))
    t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    t.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
    t.SetPosition(mm(LOGO_X + vw * k + 12 * px, LOGO_CY))
    board.Add(t)
    return LOGO_X + vw * k + 12 * px                   # where the wordmark starts


def zone(board, net, layer):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(net)
    z.SetLocalClearance(FromMM(0.3))
    z.SetMinThickness(FromMM(0.25))
    z.SetThermalReliefGap(FromMM(0.3))
    z.SetThermalReliefSpokeWidth(FromMM(0.4))
    o = z.Outline()
    o.NewOutline()
    for x, y in ((0.3, 0.3), (W - 0.3, 0.3), (W - 0.3, H - 0.3), (0.3, H - 0.3)):
        o.Append(FromMM(x), FromMM(y))
    board.Add(z)
    return z


def build() -> pcbnew.BOARD:
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(2)
    ds = board.GetDesignSettings()
    ds.m_TrackMinWidth = FromMM(0.15)
    ds.m_MinClearance = FromMM(0.2)
    ds.m_CopperEdgeClearance = FromMM(0.3)
    ds.m_ViasMinSize = FromMM(0.5)
    ds.m_MinThroughDrill = FromMM(0.3)
    ds.m_TentViasFront = True              # vias under solder mask (JLCPCB's default too)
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

    for name in sorted({*PI_NETS.values(), *J2_NETS, *J3_NETS, *R1_NETS.values()} - {None}):
        net(name)

    sch = schematic_pins()
    for ref, spec in PARTS.items():
        fp = load(ref, spec)
        if ref == "J1":
            place_header(board, fp)
        else:
            fp.SetPosition(mm(*spec["pos"]))
            fp.SetOrientationDegrees(spec.get("rot", 0))
            board.Add(fp)
        ours = {"J1": lambda n: PI_NETS.get(n), "J2": lambda n: J2_NETS[n - 1], "J3": lambda n: J3_NETS[n - 1],
                "J4": lambda n: J4_NETS[n - 1], "R1": lambda n: R1_NETS[n]}[ref]
        for p in fp.Pads():
            name = ours(int(p.GetNumber()))
            sch_net, function, pintype = sch[(ref, p.GetNumber())]
            if name is None:                     # unused: the schematic's no-connect net
                if not sch_net.startswith("unconnected-("):
                    sys.exit(f"{ref} pin {p.GetNumber()}: unused here, but on {sch_net} in the schematic")
                name = sch_net
            elif name != sch_net:
                sys.exit(f"{ref} pin {p.GetNumber()}: {name} here, {sch_net} in the schematic")
            p.SetNet(net(name))
            p.SetPinFunction(function)
            p.SetPinType(pintype)

    for i, (x, y) in enumerate(HOLES, 1):
        h = footprint("MountingHole", "MountingHole_2.7mm_M2.5")
        h.SetReference(f"H{i}")
        h.SetValue("MountingHole M2.5")
        link(h, f"H{i}")
        h.SetPosition(mm(x, y))
        h.Reference().SetVisible(False)
        board.Add(h)

    for net, side, width, pts in ROUTES:
        layer = pcbnew.F_Cu if side == "F" else pcbnew.B_Cu
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            t = pcbnew.PCB_TRACK(board)
            t.SetStart(mm(*a))
            t.SetEnd(mm(*b))
            t.SetWidth(FromMM(width))
            t.SetLayer(layer)
            t.SetNet(nets[net])
            board.Add(t)
    for net, (x, y) in [("GND", p) for p in GND_VIAS] + SIGNAL_VIAS:
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(mm(x, y))
        v.SetWidth(pcbnew.F_Cu, FromMM(0.6))   # KiCad 9: per-layer padstack (one size here)
        v.SetDrill(FromMM(0.3))
        v.SetNet(nets[net])
        board.Add(v)

    # Silkscreen: what plugs where, readable without the docs
    word_x = add_logo(board)
    sub = pcbnew.PCB_TEXT(board)
    sub.SetText(f"mic + buttons pHAT {VERSION}")
    sub.SetLayer(pcbnew.F_SilkS)
    sub.SetTextSize(mm(0.8, 0.8))
    sub.SetTextThickness(FromMM(0.12))
    sub.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    sub.SetPosition(mm(word_x, 14.6))
    board.Add(sub)
    text(board, "MIC I2S", J2_X + 2.5 * XH, 20.8, 0.8, bold=True)
    text(board, "BUTTONS", J3_X + 2.0 * XH, 20.8, 0.8, bold=True)
    for i, lab in enumerate(J2_LABELS, 1):
        text(board, lab, j2(i)[0], 29.1, 0.8, width=0.55)     # 4 letters in a 2.5 mm pitch
    for i, lab in enumerate(J3_LABELS, 1):
        text(board, lab, j3(i)[0], 29.1, 0.8)
    text(board, "1", hdr(1)[0] + PITCH / 2, 6.2, 0.8)  # beside pin 1: the fan's 5 V runs on its left
    text(board, "FAN", j4(4)[0] + 4.4, J4_Y, 0.8, bold=True)
    for i, lab in enumerate(J4_LABELS, 1):
        text(board, lab, j4(i)[0], J4_Y + 4.6, 0.8, width=0.55)
    text(board, "BUTTONS  PRV=GPIO25  REC=8  PLY=7  NXT=1", 32.5, 17.6, 0.8, pcbnew.B_SilkS)
    text(board, "MIC  BCLK=GPIO18  DOUT=20  LRCL=19  SEL=GND", 32.5, 19.2, 0.8, pcbnew.B_SilkS)
    text(board, "JLCJLCJLCJLC", 32.5, 14.0, 0.8, pcbnew.B_SilkS)
    text(board, "FAN  5V  GND  PWM=GPIO4 (pin 7) via 1k, on/off", 32.5, 20.8, 0.8, pcbnew.B_SilkS)   # where JLCPCB prints its order number

    zone(board, nets["GND"], pcbnew.F_Cu)
    zone(board, nets["GND"], pcbnew.B_Cu)
    return board


def fill_zones(path: Path) -> pcbnew.BOARD:
    """Fill the GND pours. (Filling a board built in memory crashes pcbnew 9.0's
    scripting; a board loaded from its file, with connectivity built, is fine.)"""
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
