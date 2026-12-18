#!/usr/bin/env python3
"""Writes the pHAT's schematic (amonavision-phat.kicad_sch) from the same data as
the board (generate.py): parts, values, footprints, LCSC numbers and nets.

KiCad 9 has no scripting API for schematics, so the file is written directly in
KiCad's S-expression format, with the library symbols copied from KiCad's own
libraries. Symbol UUIDs are derived from the reference designators, and
generate.py links each footprint to its symbol through them, so KiCad's
"schematic parity" check (build.py) can compare the two.

Every pin the board uses gets a short wire and a net label (or a power symbol),
and every pin it doesn't use gets a no-connect flag.

    python3 schematic.py      (system python3; no KiCad module needed)
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import generate as g

HERE = Path(__file__).resolve().parent
OUT = HERE / g.SCHEMATIC_FILE
LIBS = Path("/usr/share/kicad/symbols")
PROJECT = "amonavision-phat"
NS = g._NS                                    # same namespace as the board's links
ROOT_UUID = str(uuid.uuid5(NS, "root-sheet"))
symbol_uuid = g.symbol_uuid                   # footprint path on the board = "/" + this


def uid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


# --- library symbols ------------------------------------------------------------------
def extract_symbol(lib_file: Path, name: str) -> str:
    """The text of one top-level symbol from a .kicad_sym library, renamed lib:name."""
    text = lib_file.read_text()
    start = text.index(f'\n\t(symbol "{name}"\n') + 1
    depth, i, in_str = 0, start, False
    while True:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = text[start:i + 1]
    lib = lib_file.stem
    return block.replace(f'(symbol "{name}"', f'(symbol "{lib}:{name}"', 1)


LIB_SYMBOLS = {
    "Connector:Raspberry_Pi_2_3": (LIBS / "Connector.kicad_sym", "Raspberry_Pi_2_3"),
    "Connector_Generic:Conn_01x06": (LIBS / "Connector_Generic.kicad_sym", "Conn_01x06"),
    "Connector_Generic:Conn_01x05": (LIBS / "Connector_Generic.kicad_sym", "Conn_01x05"),
    "Connector_Generic:Conn_01x04": (LIBS / "Connector_Generic.kicad_sym", "Conn_01x04"),
    "Device:R": (LIBS / "Device.kicad_sym", "R"),
    "Mechanical:MountingHole": (LIBS / "Mechanical.kicad_sym", "MountingHole"),
    "power:+3V3": (LIBS / "power.kicad_sym", "+3V3"),
    "power:+5V": (LIBS / "power.kicad_sym", "+5V"),
    "power:GND": (LIBS / "power.kicad_sym", "GND"),
    "power:PWR_FLAG": (LIBS / "power.kicad_sym", "PWR_FLAG"),
}


def pin_points(lib_id: str) -> dict[str, tuple[float, float]]:
    """Pin number -> connection point, relative to the symbol (library y is up)."""
    block = extract_symbol(*LIB_SYMBOLS[lib_id])
    pins = {}
    for m in re.finditer(r'\(pin \w+ \w+\s+\(at ([-\d.]+) ([-\d.]+) [-\d.]+\).*?\(number "([^"]+)"', block, re.S):
        pins[m.group(3)] = (float(m.group(1)), float(m.group(2)))
    return pins


# --- layout (mm, on KiCad's 1.27 mm grid; schematic y is down) ---------------------------
J1_AT = (101.6, 101.6)
J2_AT = (190.5, 88.9)
J3_AT = (190.5, 127.0)
J4_AT = (91.44, 152.4)
R1_AT = (45.72, 152.4)
STUB = 5.08


def pin_xy(at, lib_id, number):
    px, py = pin_points(lib_id)[number]
    return (round(at[0] + px, 2), round(at[1] - py, 2))


# --- writer ---------------------------------------------------------------------------------
def q(s: str) -> str:
    """A KiCad string: backslash, quote and line breaks escaped."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def fx(v: float) -> str:
    return f"{round(v, 4):g}"


def prop(name, value, at, hide=False, justify=None):
    eff = "(effects (font (size 1.27 1.27))"
    if justify:
        eff += f" (justify {justify})"
    if hide:
        eff += " (hide yes)"
    eff += ")"
    return f'\t\t(property {q(name)} {q(value)} (at {fx(at[0])} {fx(at[1])} 0) {eff})\n'


class Sheet:
    def __init__(self):
        self.items: list[str] = []
        self.counters = {"#PWR": 0, "#FLG": 0}

    def symbol(self, lib_id, ref, value, at, footprint="", lcsc=None, datasheet="", in_bom=True,
               ref_at=None, value_at=None, hide_value=False, ref_justify=None, value_justify=None):
        pins = pin_points(lib_id)
        power = ref.startswith("#")
        s = [f"\t(symbol (lib_id {q(lib_id)}) (at {fx(at[0])} {fx(at[1])} 0) (unit 1)\n",
             f"\t\t(exclude_from_sim no) (in_bom {'yes' if in_bom else 'no'}) (on_board yes) (dnp no)\n",
             f"\t\t(uuid {q(symbol_uuid(ref) if not power else uid('pwr:' + ref))})\n",
             prop("Reference", ref, ref_at or (at[0], at[1] - 3), hide=power, justify=ref_justify),
             prop("Value", value, value_at or (at[0], at[1] + 3), hide=hide_value, justify=value_justify),
             prop("Footprint", footprint, at, hide=True),
             prop("Datasheet", datasheet, at, hide=True),
             prop("Description", "", at, hide=True)]
        if lcsc:
            s.append(prop("LCSC", lcsc, at, hide=True))
        for n in pins:
            s.append(f"\t\t(pin {q(n)} (uuid {q(uid(f'pin:{ref}:{n}'))}))\n")
        s.append(f"\t\t(instances (project {q(PROJECT)} (path {q('/' + ROOT_UUID)} (reference {q(ref)}) (unit 1))))\n")
        s.append("\t)\n")
        self.items.append("".join(s))

    def power(self, lib_id, at):
        kind = "#FLG" if lib_id.endswith("PWR_FLAG") else "#PWR"
        self.counters[kind] += 1
        ref = f"{kind}{self.counters[kind]:02d}"
        value = lib_id.split(":")[1]
        below = lib_id.endswith("GND")
        self.symbol(lib_id, ref, value, at, in_bom=False,
                    value_at=(at[0], at[1] + (3.81 if below else -3.81)))

    def wire(self, a, b):
        self.items.append(f"\t(wire (pts (xy {fx(a[0])} {fx(a[1])}) (xy {fx(b[0])} {fx(b[1])})) "
                          f"(stroke (width 0) (type default)) (uuid {q(uid(f'wire:{a}:{b}'))}))\n")

    def label(self, name, at, left):
        """A global label: the net keeps its plain name (I2S_BCLK, not /I2S_BCLK), as on the board."""
        angle, just = (180, "right") if left else (0, "left")
        self.items.append(f"\t(global_label {q(name)} (shape bidirectional) (at {fx(at[0])} {fx(at[1])} {angle}) "
                          f"(fields_autoplaced yes) (effects (font (size 1.27 1.27)) (justify {just})) "
                          f"(uuid {q(uid(f'label:{name}:{at}'))})\n"
                          f"\t\t(property \"Intersheetrefs\" \"${{INTERSHEET_REFS}}\" (at {fx(at[0])} {fx(at[1])} 0) "
                          f"(effects (font (size 1.27 1.27)) (hide yes))))\n")

    def junction(self, at):
        self.items.append(f"\t(junction (at {fx(at[0])} {fx(at[1])}) (diameter 0) (color 0 0 0 0) "
                          f"(uuid {q(uid(f'junction:{at}'))}))\n")

    def no_connect(self, at):
        self.items.append(f"\t(no_connect (at {fx(at[0])} {fx(at[1])}) (uuid {q(uid(f'nc:{at}'))}))\n")

    def text(self, body, at, size=1.27, bold=False):
        b = " (bold yes)" if bold else ""
        self.items.append(f"\t(text {q(body)} (exclude_from_sim no) (at {fx(at[0])} {fx(at[1])} 0) "
                          f"(effects (font (size {size} {size}){b}) (justify left top)) (uuid {q(uid(f'text:{body[:40]}'))}))\n")


def net_out(sheet, pin, net, left):
    """A stub from the pin, ending in a label, or in a power symbol for 3V3/GND."""
    end = (pin[0] - STUB, pin[1]) if left else (pin[0] + STUB, pin[1])
    sheet.wire(pin, end)
    if net == "GND":
        sheet.power("power:GND", end)
    elif net in ("+3V3", "+5V"):
        sheet.power(f"power:{net}", end)
    else:
        sheet.label(net, end, left)


def build() -> str:
    sh = Sheet()
    p = g.PARTS

    # J1: the Pi's 40-pin header (2x20 socket on the board's underside)
    pi = "Connector:Raspberry_Pi_2_3"
    x, y = J1_AT
    sh.symbol(pi, "J1", p["J1"]["value"], J1_AT, f'{p["J1"]["lib"]}:{p["J1"]["fp"]}', p["J1"]["lcsc"],
              ref_at=(x + 17.78, y - 31.75), value_at=(x - 2.54, y + 35.56),
              ref_justify="right bottom", value_justify="right")
    positions = {}
    for n in range(1, 41):
        positions.setdefault(pin_xy(J1_AT, pi, str(n)), []).append(n)
    for xy, numbers in positions.items():                  # stacked pins share a point
        nets = {g.PI_NETS[n] for n in numbers if n in g.PI_NETS}
        if not nets:
            sh.no_connect(xy)
            continue
        (net,) = nets                                      # stacked pins agree (checked here)
        if net in ("+3V3", "+5V"):          # top: the supply, its PWR_FLAG to the outside
            top = (xy[0], xy[1] - STUB)
            flag = (top[0] + (10.16 if xy[0] > x else -10.16), top[1])
            sh.wire(xy, top)
            sh.power(f"power:{net}", top)
            sh.wire(top, flag)
            sh.power("power:PWR_FLAG", flag)
        elif net == "GND":                  # bottom: GND, its PWR_FLAG to the right
            bottom = (xy[0], xy[1] + STUB)
            flag = (bottom[0] + 7.62, bottom[1])
            sh.wire(xy, bottom)
            sh.power("power:GND", bottom)
            sh.wire(bottom, flag)
            sh.power("power:PWR_FLAG", flag)
        else:
            net_out(sh, xy, net, left=xy[0] < J1_AT[0])

    # J2 MIC and J3 BUTTONS
    for ref, at, lib_id, nets in (("J2", J2_AT, "Connector_Generic:Conn_01x06", g.J2_NETS),
                                  ("J3", J3_AT, "Connector_Generic:Conn_01x05", g.J3_NETS)):
        pins = [pin_xy(at, lib_id, str(i)) for i in range(1, len(nets) + 1)]
        sh.symbol(lib_id, ref, p[ref]["value"], at, f'{p[ref]["lib"]}:{p[ref]["fp"]}', p[ref]["lcsc"],
                  ref_at=(at[0], pins[0][1] - 3.81), value_at=(at[0] + 3.81, (pins[0][1] + pins[-1][1]) / 2),
                  value_justify="left")
        grounds = [i for i, n in enumerate(nets) if n == "GND"]
        if len(grounds) > 1:
            # J2 has GND on pins 2 and 6: one rail left of the signal labels, one GND symbol
            rail = at[0] - 27.94
            last = pins[grounds[-1]]
            for i in grounds:
                sh.wire(pins[i], (rail, pins[i][1]))
            sh.wire((rail, pins[grounds[0]][1]), (rail, last[1]))
            sh.wire((rail, last[1]), (rail, last[1] + 2.54))
            sh.junction((rail, last[1]))
            sh.power("power:GND", (rail, last[1] + 2.54))
        for i, net in enumerate(nets):
            if not (net == "GND" and len(grounds) > 1):
                net_out(sh, pins[i], net, left=True)

    # J4 FAN and R1: GPIO4 -> 1 k -> the fan's PWM wire; 5 V and GND from the header
    j4_id = "Connector_Generic:Conn_01x04"
    pins = [pin_xy(J4_AT, j4_id, str(i)) for i in range(1, 5)]
    sh.symbol(j4_id, "J4", p["J4"]["value"], J4_AT, f'{p["J4"]["lib"]}:{p["J4"]["fp"]}', p["J4"]["lcsc"],
              ref_at=(J4_AT[0], pins[0][1] - 3.81), value_at=(J4_AT[0] + 3.81, (pins[0][1] + pins[-1][1]) / 2),
              value_justify="left")
    for i, net in enumerate(g.J4_NETS):
        if net is None:
            sh.no_connect(pins[i])
        else:
            net_out(sh, pins[i], net, left=True)
    r_id = "Device:R"
    sh.symbol(r_id, "R1", p["R1"]["value"], R1_AT, f'{p["R1"]["lib"]}:{p["R1"]["fp"]}', p["R1"]["lcsc"],
              ref_at=(R1_AT[0] + 2.54, R1_AT[1] - 1.27), value_at=(R1_AT[0] + 2.54, R1_AT[1] + 1.27),
              ref_justify="left", value_justify="left")
    top, bottom = pin_xy(R1_AT, r_id, "1"), pin_xy(R1_AT, r_id, "2")
    sh.wire(top, (top[0], top[1] - STUB))
    sh.label(g.R1_NETS[1], (top[0], top[1] - STUB), left=False)
    sh.wire(bottom, (bottom[0], bottom[1] + STUB))
    sh.label(g.R1_NETS[2], (bottom[0], bottom[1] + STUB), left=False)
    sh.text("J4 FAN (since v1.4): a PC fan cable's order (GND, +5V, tach, PWM).\n"
            "5 V from header pins 2 + 4; tach not used. PWM from GPIO4 (pin 7)\n"
            "through R1 1 k, used as on / off by the kernel:\n"
            "  dtoverlay=gpio-fan,gpiopin=4,temp=65000,hyst=1000\n"
            "(GPIO18, the hardware PWM near pins 1-4, is the mic's clock)",
            (25.4, 134.62))

    # Mounting holes (no pins; on the board as H1-H4)
    for i in range(1, 5):
        hx = 139.7 + (i - 1) * 10.16
        sh.symbol("Mechanical:MountingHole", f"H{i}", "MountingHole M2.5", (hx, 157.48),
                  "MountingHole:MountingHole_2.7mm_M2.5", in_bom=False, ref_at=(hx, 152.4), hide_value=True)
    sh.text("H1-H4: M2.5 holes at the Pi's own positions", (134.62, 162.56))

    # Notes: what the board is for and the frame settings it needs
    sh.text(f"AmonaVision mic + buttons pHAT {g.VERSION}", (25.4, 25.4), 2.54, bold=True)
    sh.text("Plugs onto the Raspberry Pi's 40-pin header (Pi Zero / Zero 2 W / Pi 4) with a 2x20 female\n"
            "socket on its underside. Board: generate.py (KiCad 9). This schematic: schematic.py, from the same data.",
            (25.4, 30.48))
    sh.text("J2 MIC: same order as the Adafruit I2S MEMS mic breakout header\n"
            "(3V GND BCLK DOUT LRCL SEL) - a straight 6-wire cable fits.\n"
            "SEL to GND = left channel. The breakout has its own\n"
            "0.1 uF + 1 uF decoupling, so there are no caps here.\n"
            "Pi: /boot/firmware/config.txt\n"
            "  dtparam=i2s=on\n  dtoverlay=adau7002-simple",
            (203.2, 63.5))
    sh.text("J3 BUTTONS: AmonaVision3's buttons, pins 22-28 in a row (header order).\n"
            "Each button closes to GND; the Pi's internal\n"
            "pull-ups (gpiozero) do the rest.\n"
            "App config.txt [GPIO] (BCM):\n"
            "  pin_previous=25  pin_play_pause=7\n  pin_record=8  pin_next=1\n"
            "SPI must stay off (GPIO7/8 are its CE pins).",
            (203.2, 104.14))
    sh.text("J1: KiCad's Pi symbol shows pins 1+17 (3V3) and 2+4 (5V) as one pin each, since the Pi joins them.\n"
            "The board joins them too, with short tracks. 5V goes only to the fan (J4).\n"
            "SPI, I2C and UART are not used. Pin 28 (ID_SC) is the NEXT button: this board\n"
            "has no HAT EEPROM, so the Pi's probe for one just finds nothing.",
            (25.4, 172.72))

    libs = "".join("\t\t" + extract_symbol(*src).strip().replace("\n", "\n\t") + "\n"
                   for src in LIB_SYMBOLS.values())
    return (
        "(kicad_sch\n\t(version 20250114)\n\t(generator \"amonavision-schematic.py\")\n\t(generator_version \"9.0\")\n"
        f"\t(uuid {q(ROOT_UUID)})\n\t(paper \"A4\")\n"
        f"\t(title_block (title \"AmonaVision mic + buttons pHAT\") (date {q(g.VERSION_DATE)}) (rev {q(g.VERSION)})\n"
        "\t\t(company \"AmonaVision\") (comment 1 \"github.com/jonalus-hub/amonavision-frame - hardware/phat-mic-buttons\")\n"
        "\t\t(comment 2 \"Generated by schematic.py from generate.py - edit those, not this file\"))\n"
        f"\t(lib_symbols\n{libs}\t)\n"
        + "".join(sh.items)
        + "\t(sheet_instances (path \"/\" (page \"1\")))\n\t(embedded_fonts no)\n)\n"
    )


if __name__ == "__main__":
    OUT.write_text(build())
    print(f"wrote {OUT.name}")
