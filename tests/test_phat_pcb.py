"""hardware/phat-mic-buttons: the committed board, checked without KiCad.

Reads amonavision-phat.kicad_pcb as text and compares its connections with the
Raspberry Pi's own 40-pin pinout (an independent table here, not the generator's),
and the JLCPCB files with the board.
"""

import csv
import re
import zipfile

import pytest

from conftest import PROJECT_ROOT

HW = PROJECT_ROOT / "hardware" / "phat-mic-buttons"
PCB = HW / "amonavision-phat.kicad_pcb"

# Raspberry Pi 40-pin header (physical pin -> function), from the official pinout
PI = {1: "3V3", 2: "5V", 3: "GPIO2", 4: "5V", 5: "GPIO3", 6: "GND", 7: "GPIO4", 8: "GPIO14", 9: "GND",
      10: "GPIO15", 11: "GPIO17", 12: "GPIO18", 13: "GPIO27", 14: "GND", 15: "GPIO22", 16: "GPIO23",
      17: "3V3", 18: "GPIO24", 19: "GPIO10", 20: "GND", 21: "GPIO9", 22: "GPIO25", 23: "GPIO11", 24: "GPIO8",
      25: "GND", 26: "GPIO7", 27: "GPIO0", 28: "GPIO1", 29: "GPIO5", 30: "GND", 31: "GPIO6", 32: "GPIO12",
      33: "GPIO13", 34: "GND", 35: "GPIO19", 36: "GPIO16", 37: "GPIO26", 38: "GPIO20", 39: "GND", 40: "GPIO21"}

# What the frame expects (viewer config.txt [GPIO] + the I2S overlay adau7002-simple)
WANT = {"I2S_BCLK": "GPIO18", "I2S_WS": "GPIO19", "I2S_DIN": "GPIO20",
        "BTN_PREV": "GPIO6", "BTN_PLAY": "GPIO13", "BTN_REC": "GPIO16", "BTN_NEXT": "GPIO26"}


def footprints():
    text = PCB.read_text()
    blocks = re.split(r"\n\t\(footprint ", text)[1:]
    out = {}
    for b in blocks:
        ref = re.search(r'\(property "Reference" "([^"]+)"', b).group(1)
        pads = {}
        for m in re.finditer(r'\(pad "([^"]*)" .*?\n\t\t\)', b, re.S):
            net = re.search(r'\(net \d+ "([^"]*)"\)', m.group(0))
            pads[m.group(1)] = net.group(1) if net else None
        lcsc = re.search(r'\(property "LCSC" "([^"]+)"', b)
        out[ref] = {"pads": pads, "lcsc": lcsc.group(1) if lcsc else None, "back": '(layer "B.Cu")' in b[:200]}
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
    assert [PI[int(p)] for p, n in j1.items() if n == "+3V3"] == ["3V3"]
    assert j1["2"] is None and j1["4"] is None, "5 V is never used"
    used = {int(p) for p, n in j1.items() if n}
    assert not used & {27, 28}, "the HAT EEPROM pins stay free"


def test_mic_connector_matches_the_adafruit_breakout_header(fps):
    # Adafruit I2S MEMS mic breakout, header order: 3V GND BCLK DOUT LRCL SEL (SEL low = left)
    assert fps["J2"]["pads"] == {"1": "+3V3", "2": "GND", "3": "I2S_BCLK", "4": "I2S_DIN", "5": "I2S_WS", "6": "GND"}


def test_buttons_connector_keeps_the_frames_cable_order(fps):
    assert fps["J3"]["pads"] == {"1": "BTN_PREV", "2": "BTN_PLAY", "3": "BTN_REC", "4": "BTN_NEXT", "5": "GND"}


def test_socket_side_and_no_extra_parts(fps):
    assert fps["J1"]["back"], "the 2x20 socket is on the underside, facing the Pi"
    # the breakout decouples the mic itself (0.1 uF + 1 uF): only connectors here
    assert {r for r, f in fps.items() if f["lcsc"]} == {"J1", "J2", "J3"}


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


def test_drc_report_is_clean():
    report = (HW / "fab" / "drc-report.txt").read_text()
    assert "Found 0 DRC violations" in report and "Found 0 unconnected pads" in report


def test_website_logo_is_on_the_top_silkscreen():
    text = PCB.read_text()
    word = re.search(r'\(gr_text "AmonaVision".*?\n\t\)', text, re.S).group(0)
    assert '(layer "F.SilkS")' in word and '(face "Plus Jakarta Sans")' in word and "(bold yes)" in word
    # the mark: three stroke segments + the filled dot, on the top silkscreen
    segs = re.findall(r'\(gr_line\s+\(start [^)]*\)\s+\(end [^)]*\)\s+\(stroke\s+\(width ([\d.]+)\).*?\(layer "F.SilkS"\)', text, re.S)
    assert sum(1 for w in segs if abs(float(w) - 0.3756) < 0.01) == 3
    assert re.search(r'\(gr_circle.*?\(fill yes\).*?\(layer "F.SilkS"\)', text, re.S)
    assert (HW / "fonts" / "PlusJakartaSans-Bold.ttf").exists() and (HW / "fonts" / "OFL.txt").exists()
