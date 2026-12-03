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
  J3 BUTTONS, JST XH 5 pins, same order as the frame's button cable:
     1 previous (GPIO6)   2 play (GPIO13)   3 record (GPIO16)   4 next (GPIO26)   5 GND

and four M2.5 holes at the Pi's own positions. No decoupling here: the Adafruit
breakout has 0.1 uF + 1 uF next to the mic. Buttons switch to GND; the Pi's
internal pull-ups (gpiozero) do the rest.

Run with the system python3 (KiCad 9's pcbnew module):  python3 generate.py
Then build.sh checks it (DRC) and exports the JLCPCB files.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pcbnew
from pcbnew import FromMM, VECTOR2I

HERE = Path(__file__).resolve().parent
OUT = HERE / "amonavision-phat.kicad_pcb"
FP_DIR = Path("/usr/share/kicad/footprints")
VERSION = "v1.1"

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
    17: "+3V3", 12: "I2S_BCLK", 35: "I2S_WS", 38: "I2S_DIN",
    31: "BTN_PREV", 33: "BTN_PLAY", 36: "BTN_REC", 37: "BTN_NEXT",
    **{p: "GND" for p in (6, 9, 14, 20, 25, 30, 34, 39)},
}

# --- connectors ---------------------------------------------------------------------
CONN_Y = 24.5
J2_X, J2_NETS = 22.5, ["+3V3", "GND", "I2S_BCLK", "I2S_DIN", "I2S_WS", "GND"]   # Adafruit order
J3_X, J3_NETS = 42.5, ["BTN_PREV", "BTN_PLAY", "BTN_REC", "BTN_NEXT", "GND"]
J2_LABELS = ["3V", "GND", "BCLK", "DOUT", "LRCL", "SEL"]   # the breakout's own pin names
J3_LABELS = ["PRV", "PLY", "REC", "NXT", "GND"]   # 0.8 mm text in a 2.5 mm pitch
XH = 2.5


def j2(pin: int) -> tuple[float, float]:
    return (J2_X + (pin - 1) * XH, CONN_Y)


def j3(pin: int) -> tuple[float, float]:
    return (J3_X + (pin - 1) * XH, CONN_Y)


# --- parts (JLCPCB / LCSC) -------------------------------------------------------------
PARTS = {
    "J1": dict(lib="Connector_PinSocket_2.54mm", fp="PinSocket_2x20_P2.54mm_Vertical",
               value="2x20 female 2.54mm", lcsc="C50982", side="bottom"),
    "J2": dict(lib="Connector_JST", fp="JST_XH_B6B-XH-A_1x06_P2.50mm_Vertical",
               value="B6B-XH-A (MIC)", lcsc="C144397", pos=j2(1)),
    "J3": dict(lib="Connector_JST", fp="JST_XH_B5B-XH-A_1x05_P2.50mm_Vertical",
               value="B5B-XH-A (BUTTONS)", lcsc="C157991", pos=j3(1)),
}

# --- tracks --------------------------------------------------------------------------------
SIGNAL, POWER = 0.25, 0.5


def l45(start, turn_y, end):
    """Down from start to turn_y, 45 degrees across to end's x, then down to end."""
    (sx, sy), (ex, ey) = start, end
    return [start, (sx, turn_y), (ex, round(turn_y + abs(sx - ex), 3)), end]


# Top: buttons + 3V3. Bottom: the I2S lines, which cross under the buttons.
# REC (pin 36) and the I2S lines from even pins leave between two odd-row pads.
# DOUT (pin 38) runs left at y=9 to J2 pin 4; LRCL (pin 35) must end to its right
# (J2 pin 5), so it starts on top, between the PLAY and REC tracks, and drops to
# the bottom below DOUT (via at y=12.5) — the two never cross.
WS_VIA = (hdr(35)[0], 12.5)
ROUTES = [
    ("+3V3", "F", POWER, l45(hdr(17), 10.0, j2(1))),
    ("BTN_PREV", "F", SIGNAL, l45(hdr(31), 12.0, j3(1))),
    ("BTN_PLAY", "F", SIGNAL, l45(hdr(33), 13.0, j3(2))),
    ("BTN_REC", "F", SIGNAL, [hdr(36)] + l45((hdr(36)[0] + 1.27, 3.5), 14.0, j3(3))),
    ("BTN_NEXT", "F", SIGNAL, l45(hdr(37), 15.0, j3(4))),
    ("I2S_BCLK", "B", SIGNAL, [hdr(12)] + l45((hdr(12)[0] + 1.27, 3.5), 8.0, j2(3))),
    ("I2S_DIN", "B", SIGNAL, [hdr(38), (hdr(38)[0] + 1.27, 3.5), (hdr(38)[0] + 1.27, 9.0),
                              (37.0, 9.0), (j2(4)[0], 16.0), j2(4)]),
    ("I2S_WS", "F", SIGNAL, [hdr(35), WS_VIA]),
    ("I2S_WS", "B", SIGNAL, [WS_VIA, (39.5, WS_VIA[1]), (j2(5)[0], 19.5), j2(5)]),
]
SIGNAL_VIAS = [("I2S_WS", WS_VIA)]
GND_VIAS = [(5, 14.5), (16, 22.5), (12, 26), (25, 7.6), (38.75, 15), (58, 12), (58, 20)]   # clear of logo/texts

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


def load(ref, spec):
    fp = pcbnew.FootprintLoad(str(FP_DIR / f"{spec['lib']}.pretty"), spec["fp"])
    if fp is None:
        sys.exit(f"footprint not found: {spec['lib']}:{spec['fp']}")
    fp.SetReference(ref)
    fp.SetValue(spec["value"])
    fp.SetField("LCSC", spec["lcsc"])
    fp.GetFieldByName("LCSC").SetVisible(False)   # for the BOM only, not printed on the board
    fp.Reference().SetVisible(False)     # the board's own labels say what each part is
    return fp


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
    for name in sorted({*PI_NETS.values(), *J2_NETS, *J3_NETS}):
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
        nets[name] = n

    for ref, spec in PARTS.items():
        fp = load(ref, spec)
        if ref == "J1":
            place_header(board, fp)
            for p in fp.Pads():
                name = PI_NETS.get(int(p.GetNumber()))
                if name:
                    p.SetNet(nets[name])
            continue
        fp.SetPosition(mm(*spec["pos"]))
        board.Add(fp)
        if ref == "J2":
            for p in fp.Pads():
                p.SetNet(nets[J2_NETS[int(p.GetNumber()) - 1]])
        elif ref == "J3":
            for p in fp.Pads():
                p.SetNet(nets[J3_NETS[int(p.GetNumber()) - 1]])

    for i, (x, y) in enumerate(HOLES, 1):
        h = pcbnew.FootprintLoad(str(FP_DIR / "MountingHole.pretty"), "MountingHole_2.7mm_M2.5")
        h.SetReference(f"H{i}")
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
    text(board, "1", hdr(1)[0], 7.0, 0.8)
    text(board, "BUTTONS  PRV=GPIO6  PLY=13  REC=16  NXT=26", 32.5, 17.6, 0.8, pcbnew.B_SilkS)
    text(board, "MIC  BCLK=GPIO18  DOUT=20  LRCL=19  SEL=GND", 32.5, 19.2, 0.8, pcbnew.B_SilkS)
    text(board, "JLCJLCJLCJLC", 32.5, 14.0, 0.8, pcbnew.B_SilkS)   # where JLCPCB prints its order number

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
