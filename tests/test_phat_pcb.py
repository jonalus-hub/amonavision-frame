"""hardware/phat-mic-buttons: the committed board, checked without KiCad.

Reads amonavision-phat.kicad_pcb and amonavision-phat.kicad_sch as text and
compares the board's connections with the Raspberry Pi's own 40-pin pinout (an
independent table here, not the generator's), the schematic with the board, and
the JLCPCB files with the board. (build.py also runs KiCad's own ERC and the DRC
schematic parity check; these tests need no KiCad.)
"""

import csv
import re
import zipfile

import pytest

from conftest import PROJECT_ROOT

HW = PROJECT_ROOT / "hardware" / "phat-mic-buttons"
PCB = HW / "amonavision-phat.kicad_pcb"
SCH = HW / "amonavision-phat.kicad_sch"

# Raspberry Pi 40-pin header (physical pin -> function), from the official pinout
PI = {1: "3V3", 2: "5V", 3: "GPIO2", 4: "5V", 5: "GPIO3", 6: "GND", 7: "GPIO4", 8: "GPIO14", 9: "GND",
      10: "GPIO15", 11: "GPIO17", 12: "GPIO18", 13: "GPIO27", 14: "GND", 15: "GPIO22", 16: "GPIO23",
      17: "3V3", 18: "GPIO24", 19: "GPIO10", 20: "GND", 21: "GPIO9", 22: "GPIO25", 23: "GPIO11", 24: "GPIO8",
      25: "GND", 26: "GPIO7", 27: "GPIO0", 28: "GPIO1", 29: "GPIO5", 30: "GND", 31: "GPIO6", 32: "GPIO12",
      33: "GPIO13", 34: "GND", 35: "GPIO19", 36: "GPIO16", 37: "GPIO26", 38: "GPIO20", 39: "GND", 40: "GPIO21"}

# What the frame expects (viewer config.txt [GPIO] + the I2S overlay adau7002-simple)
# Buttons: AmonaVision3's wiring since 2026-12-05, pins 22-28 in a row (GND on pin 20)
WANT = {"I2S_BCLK": "GPIO18", "I2S_WS": "GPIO19", "I2S_DIN": "GPIO20",
        "BTN_PREV": "GPIO25", "BTN_PLAY": "GPIO7", "BTN_REC": "GPIO8", "BTN_NEXT": "GPIO1",
        "FAN_GPIO": "GPIO4"}      # the fan on / off (dtoverlay=gpio-fan,gpiopin=4)


def footprints():
    text = PCB.read_text()
    blocks = re.split(r"\n\t\(footprint ", text)[1:]
    out = {}
    for b in blocks:
        ref = re.search(r'\(property "Reference" "([^"]+)"', b).group(1)
        pads, functions = {}, {}
        for m in re.finditer(r'\(pad "([^"]*)" .*?\n\t\t\)', b, re.S):
            net = re.search(r'\(net \d+ "([^"]*)"\)', m.group(0))
            pads[m.group(1)] = net.group(1) if net else None
            fn = re.search(r'\(pinfunction "([^"]*)"\)', m.group(0))
            functions[m.group(1)] = fn.group(1) if fn else None
        lcsc = re.search(r'\(property "LCSC" "([^"]+)"', b)
        out[ref] = {"pads": pads, "functions": functions, "lcsc": lcsc.group(1) if lcsc else None,
                    "back": '(layer "B.Cu")' in b[:200], "fpid": re.match(r'"([^"]+)"', b).group(1),
                    "value": re.search(r'\(property "Value" "([^"]*)"', b).group(1),
                    "path": re.search(r'\n\t\t\(path "([^"]+)"\)', b).group(1)}
    return out


def unused(net):
    """Pads the schematic marks no-connect sit on KiCad's "unconnected-(...)" nets."""
    return net is None or net.startswith("unconnected-(")


def symbols():
    """Placed schematic symbols (not the library copies): reference -> fields and uuid."""
    text = SCH.read_text()
    out = {}
    for b in re.split(r"\n\t\(symbol \(lib_id ", text)[1:]:
        b = b.split("\n\t)\n", 1)[0]
        fields = dict(re.findall(r'\(property "([^"]+)" "([^"]*)"', b))
        out[fields["Reference"]] = {**fields, "lib_id": re.match(r'"([^"]+)"', b).group(1),
                                    "uuid": re.search(r'\n\t\t\(uuid "([^"]+)"\)', b).group(1)}
    return out


@pytest.fixture(scope="module")
def fps():
    if not PCB.exists():
        pytest.skip("board not generated")
    return footprints()


def test_every_signal_lands_on_the_right_pi_pin(fps):
    j1 = fps["J1"]["pads"]
    for net, gpio in WANT.items():
        pins = [int(p) for p, n in j1.items() if n == net]
        assert len(pins) == 1 and PI[pins[0]] == gpio, (net, pins)


def test_power_and_ground(fps):
    j1 = fps["J1"]["pads"]
    assert {PI[int(p)] for p, n in j1.items() if n == "GND"} == {"GND"}
    assert len([p for p, n in j1.items() if n == "GND"]) == 8, "all eight ground pins"
    assert {int(p) for p, n in j1.items() if n == "+3V3"} == {1, 17}, "both 3V3 pins, tied as on the Pi"
    # 5V: pins 2 and 4 (tied, as on the Pi and in KiCad's Pi symbol), only to the fan's supply
    assert {int(p) for p, n in j1.items() if n == "+5V"} == {2, 4}
    assert {(r, p) for r, f in fps.items() for p, n in f["pads"].items() if n == "+5V"} == \
        {("J1", "2"), ("J1", "4"), ("J4", "2")}
    used = {int(p) for p, n in j1.items() if not unused(n)}
    assert 27 not in used, "ID_SD stays free"
    assert j1["28"] == "BTN_NEXT", "ID_SC is only the NEXT button (no HAT EEPROM on this board)"
    assert used == {1, 2, 4, 7, 17, 6, 9, 14, 20, 25, 30, 34, 39, 12, 35, 38, 22, 24, 26, 28}


def test_5v_is_tracks_from_pins_2_and_4_to_the_fan():
    text = PCB.read_text()
    code = re.search(r'\n\t\(net (\d+) "\+5V"\)', text).group(1)
    tracks = [t for t in re.findall(r"\n\t\((?:segment|via|arc)\b.*?\n\t\)", text, re.S)
              if re.search(rf"\(net {code}\)", t)]
    assert tracks and all("(segment" in t and '(layer "F.Cu")' in t for t in tracks), "top-layer tracks only"
    ends = {(round(float(x), 2), round(float(y), 2))
            for t in tracks for x, y in re.findall(r"\((?:start|end) ([\d.]+) ([\d.]+)\)", t)}
    assert {(8.37, 2.23), (10.91, 2.23), (8.0, 17.5)} <= ends   # J1 pads 2 and 4, J4 pad 2
    assert not re.search(rf'\(zone\s+\(net {code}\)', text)


def test_pin_names_on_the_board_agree_with_the_pi_pinout(fps):
    # The pads carry KiCad's Raspberry Pi symbol pin names (from the schematic):
    # every one must name the same function as the independent table above.
    for pin, fn in fps["J1"]["functions"].items():
        assert PI[int(pin)] in fn.replace("~{", "").replace("}", "").split("/"), (pin, fn)


def test_mic_connector_matches_the_adafruit_breakout_header(fps):
    # Adafruit I2S MEMS mic breakout, header order: 3V GND BCLK DOUT LRCL SEL (SEL low = left)
    assert fps["J2"]["pads"] == {"1": "+3V3", "2": "GND", "3": "I2S_BCLK", "4": "I2S_DIN", "5": "I2S_WS", "6": "GND"}


def test_buttons_connector_follows_the_header_order(fps):
    # pins 22, 24, 26, 28 = previous, record, play, next: J3 keeps that order (no crossings)
    assert fps["J3"]["pads"] == {"1": "BTN_PREV", "2": "BTN_REC", "3": "BTN_PLAY", "4": "BTN_NEXT", "5": "GND"}
    j1 = fps["J1"]["pads"]
    assert [j1[str(p)] for p in (22, 24, 26, 28)] == ["BTN_PREV", "BTN_REC", "BTN_PLAY", "BTN_NEXT"]


def test_socket_side_and_no_extra_parts(fps):
    assert fps["J1"]["back"], "the 2x20 socket is on the underside, facing the Pi"
    # the breakout decouples the mic itself (0.1 uF + 1 uF): connectors, and the fan's resistor
    assert {r for r, f in fps.items() if f["lcsc"]} == {"J1", "J2", "J3", "J4", "R1"}


def test_fan_connector(fps):
    # A PC fan cable's order: GND, power, tach (unused), PWM; PWM from GPIO4 through 1 k
    j4 = fps["J4"]["pads"]
    assert (j4["1"], j4["2"], j4["4"]) == ("GND", "+5V", "FAN_PWM") and unused(j4["3"])
    assert set(fps["R1"]["pads"].values()) == {"FAN_GPIO", "FAN_PWM"} and fps["R1"]["value"] == "1k"
    assert PI[[int(p) for p, n in fps["J1"]["pads"].items() if n == "FAN_GPIO"][0]] == "GPIO4"


def test_jlcpcb_files_match_the_board(fps):
    bom = list(csv.DictReader(open(HW / "fab" / "bom-jlcpcb.csv")))
    assert {r["Designator"]: r["LCSC Part #"] for r in bom} == \
        {ref: f["lcsc"] for ref, f in fps.items() if f["lcsc"]}
    cpl = {r["Designator"]: r for r in csv.DictReader(open(HW / "fab" / "cpl-jlcpcb.csv"))}
    assert set(cpl) == {r["Designator"] for r in bom}
    assert cpl["J1"]["Layer"] == "Bottom" and (cpl["J1"]["Mid X"], cpl["J1"]["Mid Y"]) == ("32.500mm", "-3.500mm")
    names = zipfile.ZipFile(HW / "fab" / "amonavision-phat-gerbers.zip").namelist()
    for layer in ("F_Cu", "B_Cu", "F_Mask", "B_Mask", "F_Silkscreen", "B_Silkscreen", "Edge_Cuts", "PTH.drl", "NPTH.drl"):
        assert any(layer in n for n in names), layer


def test_drc_and_erc_reports_are_clean():
    report = (HW / "fab" / "drc-report.txt").read_text()
    assert "Found 0 DRC violations" in report and "Found 0 unconnected pads" in report
    assert "Found 0 Footprint errors" in report        # includes the schematic parity check
    erc = (HW / "fab" / "erc-report.txt").read_text()
    assert "ERC messages: 0  Errors 0  Warnings 0" in erc


def test_schematic_has_every_part_of_the_board_linked(fps):
    syms = symbols()
    parts = {r: s for r, s in syms.items() if not r.startswith("#")}
    assert set(parts) == set(fps) == {"J1", "J2", "J3", "J4", "R1", "H1", "H2", "H3", "H4"}
    for ref, fp in fps.items():
        sym = parts[ref]
        assert fp["path"] == "/" + sym["uuid"], f"{ref}: board footprint not linked to its symbol"
        assert sym["Footprint"] == fp["fpid"] and sym["Value"] == fp["value"], ref
        assert sym.get("LCSC") == fp["lcsc"], ref
    assert parts["J1"]["lib_id"] == "Connector:Raspberry_Pi_2_3"
    assert {s["Value"] for r, s in syms.items() if r.startswith("#PWR")} == {"+3V3", "+5V", "GND"}


def test_schematic_labels_are_the_boards_signal_nets(fps):
    labels = re.findall(r'\(global_label "([^"]+)"', SCH.read_text())
    signals = {n for f in fps.values() for n in f["pads"].values()
               if not unused(n) and n not in ("GND", "+3V3", "+5V")}
    assert set(labels) == signals == set(WANT) | {"FAN_PWM"}
    assert all(labels.count(n) == 2 for n in signals), "each signal: two labels (J1 + J2/J3/R1, or R1 + J4)"


def test_website_logo_is_on_the_top_silkscreen():
    text = PCB.read_text()
    word = re.search(r'\(gr_text "AmonaVision".*?\n\t\)', text, re.S).group(0)
    assert '(layer "F.SilkS")' in word and '(face "Plus Jakarta Sans")' in word and "(bold yes)" in word
    # the mark: three stroke segments + the filled dot, on the top silkscreen
    segs = re.findall(r'\(gr_line\s+\(start [^)]*\)\s+\(end [^)]*\)\s+\(stroke\s+\(width ([\d.]+)\).*?\(layer "F.SilkS"\)', text, re.S)
    assert sum(1 for w in segs if abs(float(w) - 0.3756) < 0.01) == 3
    assert re.search(r'\(gr_circle.*?\(fill yes\).*?\(layer "F.SilkS"\)', text, re.S)
    assert (HW / "fonts" / "PlusJakartaSans-Bold.ttf").exists() and (HW / "fonts" / "OFL.txt").exists()
