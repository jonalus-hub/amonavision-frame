#!/usr/bin/env python3
"""Writes the power HAT's schematic (amonavision-power-hat.kicad_sch) from circuit.py,
the same data the board (generate.py) is built from.

KiCad 9 has no scripting API for schematics, so the file is written directly in
KiCad's S-expression format, with the library symbols copied from KiCad's own
libraries (a derived symbol is flattened onto its parent, as KiCad does). Symbol
UUIDs are derived from the reference designators, and generate.py links each
footprint to its symbol through them, so KiCad's schematic parity check (build.py)
can compare the two.

Every pin gets a short wire ending in a net label or a power symbol; unused pins get
a no-connect flag. Parts are drawn in blocks: input, the Pi's converter and ideal
diode, the monitor's converter and USB-C, the Pi header with the pHAT's connectors.

    python3 schematic.py      (system python3; no KiCad module needed)
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import circuit as cc

HERE = Path(__file__).resolve().parent
OUT = HERE / cc.SCHEMATIC_FILE
LIBS = Path("/usr/share/kicad/symbols")
NS = uuid.UUID("3d0c8e52-9a41-4c7b-8f2e-5b6a1d9e7c30")    # = generate._NS
ROOT_UUID = str(uuid.uuid5(NS, "root-sheet"))
STUB = 2.54
POWER_SYMBOLS = {"GND": "power:GND", "+3V3": "power:+3V3", "+5V": "power:+5V", "+12V": "power:+12V"}
FLAGGED = ["GND", "+3V3", "+5V", "+12V"]        # nets with power-input pins and only passive drivers


def symbol_uuid(ref: str, unit: int = 1) -> str:
    return str(uuid.uuid5(NS, f"symbol:{ref}" + (f":{unit}" if unit > 1 else "")))


def uid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


# --- library symbols ---------------------------------------------------------------------
def _block(text: str, start: int) -> str:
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
                return text[start:i + 1]
        i += 1


def _raw(lib: str, name: str) -> str:
    text = (LIBS / f"{lib}.kicad_sym").read_text()
    return _block(text, text.index(f'\n\t(symbol "{name}"\n') + 1)


_cache: dict[str, str] = {}


def lib_symbol(lib_id: str) -> str:
    """The symbol as the schematic's lib_symbols needs it: named lib:name, and flattened
    onto its parent if it is a derived symbol (properties from the child)."""
    if lib_id in _cache:
        return _cache[lib_id]
    lib, name = lib_id.split(":")
    block = _raw(lib, name)
    m = re.search(r'\(extends "([^"]+)"\)', block)
    if m:
        parent = _raw(lib, m.group(1))
        props = re.findall(r'\n\t\t\(property "[^"]+".*?\n\t\t\)', block, re.S)
        keep = re.sub(r'\n\t\t\(property "[^"]+".*?\n\t\t\)', "", parent, flags=re.S)
        keep = keep.replace(f'(symbol "{m.group(1)}"', f'(symbol "{name}"', 1)
        keep = keep.replace(f'(symbol "{m.group(1)}_', f'(symbol "{name}_')
        head, rest = keep.split("\n", 1)
        block = head + "".join(props) + "\n" + rest
    block = block.replace(f'(symbol "{name}"', f'(symbol "{lib}:{name}"', 1)
    _cache[lib_id] = block
    return block


def pins_of(lib_id: str) -> list[dict]:
    """Every pin: number, unit (0 = all units), connection point (library y up), angle."""
    block = lib_symbol(lib_id)
    out = []
    for sub in re.finditer(r'\(symbol "[^"]*_(\d+)_(\d+)"', block):
        unit = int(sub.group(1))
        body = _block(block, sub.start())
        for m in re.finditer(r'\(pin \w+ \w+\s+\(at ([-\d.]+) ([-\d.]+) (\d+)\).*?\(number "([^"]+)"', body, re.S):
            out.append(dict(number=m.group(4), unit=unit, x=float(m.group(1)), y=float(m.group(2)),
                            angle=int(m.group(3))))
    return out


def units_of(lib_id: str) -> list[int]:
    us = sorted({p["unit"] for p in pins_of(lib_id) if p["unit"] > 0})
    return us or [1]


# --- writer ---------------------------------------------------------------------------------
def q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def fx(v: float) -> str:
    return f"{round(v, 4):g}"


def prop(name, value, at, hide=False, justify=None, angle=0):
    eff = "(effects (font (size 1.27 1.27))"
    if justify:
        eff += f" (justify {justify})"
    if hide:
        eff += " (hide yes)"
    eff += ")"
    return f'\t\t(property {q(name)} {q(value)} (at {fx(at[0])} {fx(at[1])} {angle}) {eff})\n'


class Sheet:
    def __init__(self):
        self.items: list[str] = []
        self.counters = {"#PWR": 0, "#FLG": 0}

    def symbol(self, lib_id, ref, value, at, unit=1, footprint="", lcsc=None, in_bom=True,
               ref_at=None, value_at=None, hide_value=False, hide_ref=False, angle=0):
        power = ref.startswith("#")
        sym_uuid = symbol_uuid(ref, unit) if not power else uid("pwr:" + ref)
        s = [f"\t(symbol (lib_id {q(lib_id)}) (at {fx(at[0])} {fx(at[1])} {angle}) (unit {unit})\n",
             f"\t\t(exclude_from_sim no) (in_bom {'yes' if in_bom else 'no'}) (on_board yes) (dnp no)\n",
             f"\t\t(uuid {q(sym_uuid)})\n",
             prop("Reference", ref, ref_at or (at[0], at[1] - 3), hide=power or hide_ref, justify="left"),
             prop("Value", value, value_at or (at[0], at[1] + 3), hide=hide_value, justify="left"),
             prop("Footprint", footprint, at, hide=True),
             prop("Datasheet", "", at, hide=True),
             prop("Description", "", at, hide=True)]
        if lcsc:
            s.append(prop("LCSC", lcsc, at, hide=True))
        for p in pins_of(lib_id):
            if p["unit"] in (0, unit):
                s.append(f"\t\t(pin {q(p['number'])} (uuid {q(uid(f'pin:{ref}:{unit}:' + p['number']))}))\n")
        s.append(f"\t\t(instances (project {q(cc.PROJECT)} (path {q('/' + ROOT_UUID)} "
                 f"(reference {q(ref)}) (unit {unit}))))\n")
        s.append("\t)\n")
        self.items.append("".join(s))

    def power(self, lib_id, at, below=False, flip=False):
        """A power symbol; `below`: drawn under its pin (GND), `flip`: turned over (a GND
        on a stub going up, a supply on a stub going down)."""
        kind = "#FLG" if lib_id.endswith("PWR_FLAG") else "#PWR"
        self.counters[kind] += 1
        ref = f"{kind}{self.counters[kind]:02d}"
        down = below != flip
        self.symbol(lib_id, ref, lib_id.split(":")[1], at, in_bom=False, angle=180 if flip else 0,
                    value_at=(at[0], at[1] + (3.81 if down else -3.81)))

    def wire(self, a, b):
        self.items.append(f"\t(wire (pts (xy {fx(a[0])} {fx(a[1])}) (xy {fx(b[0])} {fx(b[1])})) "
                          f"(stroke (width 0) (type default)) (uuid {q(uid(f'wire:{a}:{b}'))}))\n")

    def label(self, name, at, direction):
        """A global label at the end of a stub going `direction` (the net keeps its plain name)."""
        angle, just = {"left": (180, "right"), "right": (0, "left"), "up": (90, "left"), "down": (270, "right")}[direction]
        self.items.append(f"\t(global_label {q(name)} (shape bidirectional) (at {fx(at[0])} {fx(at[1])} {angle}) "
                          f"(fields_autoplaced yes) (effects (font (size 1.27 1.27)) (justify {just})) "
                          f"(uuid {q(uid(f'label:{name}:{at}'))})\n"
                          f"\t\t(property \"Intersheetrefs\" \"${{INTERSHEET_REFS}}\" (at {fx(at[0])} {fx(at[1])} 0) "
                          f"(effects (font (size 1.27 1.27)) (hide yes))))\n")

    def no_connect(self, at):
        self.items.append(f"\t(no_connect (at {fx(at[0])} {fx(at[1])}) (uuid {q(uid(f'nc:{at}'))}))\n")

    def text(self, body, at, size=1.27, bold=False):
        b = " (bold yes)" if bold else ""
        self.items.append(f"\t(text {q(body)} (exclude_from_sim no) (at {fx(at[0])} {fx(at[1])} 0) "
                          f"(effects (font (size {size} {size}){b}) (justify left top)) (uuid {q(uid(f'text:{body[:40]}'))}))\n")


DIRS = {0: ("left", (-1, 0)), 180: ("right", (1, 0)), 90: ("down", (0, 1)), 270: ("up", (0, -1))}


def draw_part(sh: Sheet, ref: str, at, unit=1):
    """One symbol (unit), and on each pin a stub ending in its net (or a no-connect)."""
    spec = cc.PARTS[ref]
    lib_id = spec["sym"]
    pins = [p for p in pins_of(lib_id) if p["unit"] in (0, unit)]
    xs = [p["x"] for p in pins] or [0]
    ys = [-p["y"] for p in pins] or [0]
    used = {DIRS[p["angle"]][0] for p in pins}
    if "up" not in used:                     # nothing above: the texts go there
        ref_at = (at[0] + min(xs) + 2.54, at[1] + min(ys) - 7.62)     # clear of a supply symbol
        value_at = (at[0] + min(xs) + 2.54, at[1] + min(ys) - 5.08)   # on the left-most stub
    elif ref == "J1":                        # the Pi header: right of its two supply pins on top
        ref_at = (at[0] + 7.62, at[1] + min(ys) - 5.08)
        value_at = (at[0] + 7.62, at[1] + min(ys) - 2.54)
    else:                                    # beside it, clear of the stubs above
        ref_at = (at[0] + max(xs) + 1.27, at[1] - 1.27)
        value_at = (at[0] + max(xs) + 1.27, at[1] + 1.27)
    sh.symbol(lib_id, ref, spec["value"], at, unit=unit, footprint=spec["fp"], lcsc=spec["lcsc"],
              ref_at=ref_at, value_at=value_at)
    points: dict[tuple, list] = {}
    for p in pins:
        xy = (round(at[0] + p["x"], 2), round(at[1] - p["y"], 2))
        points.setdefault(xy, []).append(p)
    for xy, stacked in points.items():
        nets = {spec["pins"].get(p["number"]) for p in stacked}
        if nets == {None}:
            sh.no_connect(xy)
            continue
        (net,) = nets - {None} if len(nets - {None}) == 1 else (None,)
        if net is None:
            raise SystemExit(f"{ref}: stacked pins {[p['number'] for p in stacked]} on {nets}")
        direction, (dx, dy) = DIRS[stacked[0]["angle"]]
        end = (round(xy[0] + dx * STUB, 2), round(xy[1] + dy * STUB, 2))
        sh.wire(xy, end)
        if net in POWER_SYMBOLS:
            below = net == "GND"
            sh.power(POWER_SYMBOLS[net], end, below=below,
                     flip=(below and direction == "up") or (not below and direction == "down"))
        else:
            sh.label(net, end, direction)


# --- layout (A3, mm, on KiCad's 1.27 mm grid) -------------------------------------------
BLOCKS = [
    ("12 V input: DC jack, resettable fuse, TVS, reverse-polarity P-MOSFET, bulk capacitor",
     (25.4, 38.1), [("J4", 0, 0), ("F1", 38.1, 0), ("D1", 63.5, 0), ("Q1", 99.06, 0), ("D2", 134.62, 0),
                    ("R1", 160.02, 0), ("C1", 185.42, 0)]),
    ("U1: 12 V -> 5.17 V for the Raspberry Pi (LMR33640A, 400 kHz, 4 A)",
     (25.4, 88.9), [("U1", 15.24, 0), ("C2", 63.5, 0), ("C3", 81.28, 0), ("C4", 99.06, 0), ("C5", 116.84, 0),
                    ("L1", 134.62, 0), ("R2", 152.4, 0), ("R3", 170.18, 0), ("C6", 190.5, 0), ("C7", 208.28, 0),
                    ("C8", 226.06, 0), ("C9", 243.84, 0)]),
    ("Ideal diode on the Pi's 5 V (the Raspberry Pi back-power protection): Q2 conducts while the HAT's 5 V\n"
     "is the higher one; with the Pi on its own USB-C, the matched pair Q3 turns Q2 off and nothing flows back",
     (25.4, 139.7), [("Q2", 15.24, 0), ("Q3", 63.5, 0), ("Q3", 109.22, 0, 2), ("R6", 147.32, 0), ("R7", 165.1, 0),
                     ("R10", 190.5, 0), ("D3", 213.36, 0)]),
    ("U2: 12 V -> 5.17 V for the monitor's USB-C (LMR33640A), CC1/CC2 10 k to 5 V = 3 A advertised",
     (25.4, 190.5), [("U2", 15.24, 0), ("C10", 63.5, 0), ("C11", 81.28, 0), ("C12", 99.06, 0), ("C13", 116.84, 0),
                     ("L2", 134.62, 0), ("R4", 152.4, 0), ("R5", 170.18, 0), ("C14", 190.5, 0), ("C15", 208.28, 0),
                     ("C16", 226.06, 0), ("C17", 243.84, 0)]),
    ("USB-C out (power only) and the USB LED",
     (292.1, 132.08), [("J5", 15.24, 0), ("R8", 55.88, 0), ("R9", 73.66, 0), ("R11", 91.44, 0), ("D4", 66.04, 35.56)]),
    ("The pHAT: Raspberry Pi header (2x20 socket under the board), I2S mic, buttons; fan (GPIO4 on/off)",
     (292.1, 38.1), [("J1", 22.86, 0), ("J2", 83.82, -5.08), ("J3", 83.82, 33.02),
                     ("R12", 66.04, 58.42), ("J6", 99.06, 58.42)]),
]


def build() -> str:
    sh = Sheet()
    for title, (bx, by), parts in BLOCKS:
        sh.text(title, (bx, by), 1.5, bold=True)
        for item in parts:
            ref, dx, dy, *unit = item
            spec = cc.PARTS[ref]
            pins = pins_of(spec["sym"])
            top = max(p["y"] for p in pins)
            at = (bx + dx, by + 20.32 + top + dy)
            at = (round(at[0] / 1.27) * 1.27, round(at[1] / 1.27) * 1.27)
            draw_part(sh, ref, at, unit[0] if unit else 1)

    # PWR_FLAGs: nets whose power-input pins see only passive parts (connectors, FETs)
    for i, net in enumerate(FLAGGED):
        x, y = 355.6 + i * 15.24, 228.6
        sh.power("power:PWR_FLAG", (x, y))
        sh.wire((x, y), (x, y + 5.08))
        sh.power(POWER_SYMBOLS[net], (x, y + 5.08), below=net == "GND")
    sh.text("Power flags", (350.52, 215.9), 1.5, bold=True)

    for i in range(1, 5):
        hx = 299.72 + (i - 1) * 10.16
        sh.symbol("Mechanical:MountingHole", f"H{i}", "MountingHole M2.5", (hx, 228.6),
                  footprint="MountingHole:MountingHole_2.7mm_M2.5", in_bom=False,
                  ref_at=(hx, 223.52), hide_value=True)
    sh.text("H1-H4: M2.5 holes at the Pi's\nown positions (HAT spec)", (294.64, 233.68))

    sh.text(f"AmonaVision power HAT {cc.VERSION}", (25.4, 17.78), 2.54, bold=True)
    sh.text("12 V in -> the Raspberry Pi's 5 V (header pins 2 + 4, behind the ideal diode) and a USB-C 5 V 3 A output\n"
            "for the monitor; plus the mic + buttons pHAT (hardware/phat-mic-buttons) unchanged. Board: generate.py\n"
            "(KiCad 9); parts and nets: circuit.py; this schematic: schematic.py, from the same data.",
            (25.4, 22.86))

    libs_needed = {cc.PARTS[r]["sym"] for r in cc.PARTS} | set(POWER_SYMBOLS.values()) | {
        "power:PWR_FLAG", "Mechanical:MountingHole"}
    libs = "".join("\t\t" + lib_symbol(l).strip().replace("\n", "\n\t") + "\n" for l in sorted(libs_needed))
    return (
        "(kicad_sch\n\t(version 20250114)\n\t(generator \"amonavision-schematic.py\")\n\t(generator_version \"9.0\")\n"
        f"\t(uuid {q(ROOT_UUID)})\n\t(paper \"A3\")\n"
        f"\t(title_block (title \"AmonaVision power HAT\") (date {q(cc.VERSION_DATE)}) (rev {q(cc.VERSION)})\n"
        "\t\t(company \"AmonaVision\") (comment 1 \"github.com/jonalus-hub/amonavision-frame - hardware/power-hat\")\n"
        "\t\t(comment 2 \"Generated by schematic.py from circuit.py - edit those, not this file\"))\n"
        f"\t(lib_symbols\n{libs}\t)\n"
        + "".join(sh.items)
        + "\t(sheet_instances (path \"/\" (page \"1\")))\n\t(embedded_fonts no)\n)\n"
    )


if __name__ == "__main__":
    OUT.write_text(build())
    print(f"wrote {OUT.name}")
