"""hardware/power-hat: the committed board, checked without KiCad.

Reads amonavision-power-hat.kicad_pcb / .kicad_sch as text and checks the circuit
against independent expectations: the Raspberry Pi's 40-pin pinout, the Pi's
back-power "ideal diode", the input protection, each converter's wiring and
output voltage, the USB-C power-only output, and the JLCPCB files against the
board. (build.py also runs KiCad's own ERC and the DRC schematic parity check.)
"""

import csv
import re
import zipfile

import pytest

from conftest import PROJECT_ROOT

HW = PROJECT_ROOT / "hardware" / "power-hat"
PCB = HW / "amonavision-power-hat.kicad_pcb"
SCH = HW / "amonavision-power-hat.kicad_sch"

# Raspberry Pi 40-pin header (physical pin -> function), from the official pinout
PI = {1: "3V3", 2: "5V", 3: "GPIO2", 4: "5V", 5: "GPIO3", 6: "GND", 7: "GPIO4", 8: "GPIO14", 9: "GND",
      10: "GPIO15", 11: "GPIO17", 12: "GPIO18", 13: "GPIO27", 14: "GND", 15: "GPIO22", 16: "GPIO23",
      17: "3V3", 18: "GPIO24", 19: "GPIO10", 20: "GND", 21: "GPIO9", 22: "GPIO25", 23: "GPIO11", 24: "GPIO8",
      25: "GND", 26: "GPIO7", 27: "GPIO0", 28: "GPIO1", 29: "GPIO5", 30: "GND", 31: "GPIO6", 32: "GPIO12",
      33: "GPIO13", 34: "GND", 35: "GPIO19", 36: "GPIO16", 37: "GPIO26", 38: "GPIO20", 39: "GND", 40: "GPIO21"}

# The pHAT's signals, unchanged (viewer config.txt [GPIO] + the adau7002-simple overlay)
WANT = {"I2S_BCLK": "GPIO18", "I2S_WS": "GPIO19", "I2S_DIN": "GPIO20",
        "BTN_PREV": "GPIO25", "BTN_PLAY": "GPIO7", "BTN_REC": "GPIO8", "BTN_NEXT": "GPIO1"}

OHMS = {"1k": 1e3, "10k": 10e3, "24k": 24e3, "47k": 47e3, "100k": 100e3}


def footprints():
    text = PCB.read_text()
    out = {}
    for b in re.split(r"\n\t\(footprint ", text)[1:]:
        ref = re.search(r'\(property "Reference" "([^"]+)"', b).group(1)
        pads = {}
        for m in re.finditer(r'\(pad "([^"]*)" .*?\n\t\t\)', b, re.S):
            net = re.search(r'\(net \d+ "([^"]*)"\)', m.group(0))
            if m.group(1):
                pads[m.group(1)] = net.group(1) if net else None
        lcsc = re.search(r'\(property "LCSC" "([^"]+)"', b)
        at = re.search(r'\n\t\t\(at ([-\d.]+) ([-\d.]+)', b)
        out[ref] = {"pads": pads, "lcsc": lcsc.group(1) if lcsc else None,
                    "back": '(layer "B.Cu")' in b[:200], "fpid": re.match(r'"([^"]+)"', b).group(1),
                    "value": re.search(r'\(property "Value" "([^"]*)"', b).group(1),
                    "path": re.search(r'\n\t\t\(path "([^"]+)"\)', b).group(1),
                    "at": (float(at.group(1)), float(at.group(2)))}
    return out


def unused(net):
    return net is None or net.startswith("unconnected-(")


def symbols():
    """Placed schematic symbols: reference -> fields, lib_id and the uuid of each unit."""
    text = SCH.read_text()
    out = {}
    for b in re.split(r"\n\t\(symbol \(lib_id ", text)[1:]:
        b = b.split("\n\t)\n", 1)[0]
        fields = dict(re.findall(r'\(property "([^"]+)" "([^"]*)"', b))
        unit = int(re.search(r"\(unit (\d+)\)", b).group(1))
        entry = out.setdefault(fields["Reference"], {**fields, "lib_id": re.match(r'"([^"]+)"', b).group(1),
                                                     "uuids": {}})
        entry["uuids"][unit] = re.search(r'\n\t\t\(uuid "([^"]+)"\)', b).group(1)
    return out


@pytest.fixture(scope="module")
def fps():
    if not PCB.exists():
        pytest.skip("board not generated")
    return footprints()


def on(fps, net):
    """Every (ref, pad) on a net."""
    return {(ref, p) for ref, f in fps.items() for p, n in f["pads"].items() if n == net}


def two_pin(fps, ref):
    return set(fps[ref]["pads"].values())


# --- the Pi's header: the pHAT's signals, plus 5 V in -------------------------------------
def test_every_signal_lands_on_the_right_pi_pin(fps):
    j1 = fps["J1"]["pads"]
    for net, gpio in WANT.items():
        pins = [int(p) for p, n in j1.items() if n == net]
        assert len(pins) == 1 and PI[pins[0]] == gpio, (net, pins)


def test_header_power_pins(fps):
    j1 = fps["J1"]["pads"]
    assert {int(p) for p, n in j1.items() if n == "GND"} == {6, 9, 14, 20, 25, 30, 34, 39}
    assert {int(p) for p, n in j1.items() if n == "+3V3"} == {1, 17}
    assert {int(p) for p, n in j1.items() if n == "+5V"} == {2, 4}, "the HAT feeds the Pi on both 5 V pins"
    assert j1["27"] is None or unused(j1["27"]), "ID_SD stays free"
    assert fps["J1"]["back"], "the 2x20 socket is on the underside, facing the Pi"
    assert fps["J2"]["pads"] == {"1": "+3V3", "2": "GND", "3": "I2S_BCLK", "4": "I2S_DIN", "5": "I2S_WS", "6": "GND"}
    assert fps["J3"]["pads"] == {"1": "BTN_PREV", "2": "BTN_REC", "3": "BTN_PLAY", "4": "BTN_NEXT", "5": "GND"}


# --- the Pi's 5 V: only through the ideal diode --------------------------------------------
def test_pi_5v_comes_only_through_the_ideal_diode(fps):
    # Raspberry Pi back-power protection: P-MOSFET drain on the HAT's supply, source on
    # the Pi's 5 V; a matched PNP pair (diode-connected on the HAT side) holds its gate
    # off whenever the Pi's side is the higher one (the Pi also on its own USB-C).
    assert on(fps, "+5V") == {("J1", "2"), ("J1", "4"), ("Q2", "1"), ("Q2", "2"), ("Q2", "3"),
                              ("Q3", "4"), ("R10", "1")}
    q2, q3 = fps["Q2"]["pads"], fps["Q3"]["pads"]
    assert {q2[p] for p in "5678"} == {"+5V_BUCK"} and q2["4"] == "Q2_G"
    assert q3 == {"1": "+5V_BUCK", "2": "MIRROR", "6": "MIRROR", "5": "MIRROR", "4": "+5V", "3": "Q2_G"}
    assert two_pin(fps, "R6") == {"MIRROR", "GND"} and OHMS[fps["R6"]["value"]] == 47e3
    assert two_pin(fps, "R7") == {"Q2_G", "GND"} and OHMS[fps["R7"]["value"]] == 10e3
    assert "matched" in fps["Q3"]["value"] and fps["Q2"]["value"] == "AO4407A"


# --- the fan (v1.1) --------------------------------------------------------------------------------
def test_fan_connector(fps):
    # A PC fan cable's order: GND, power, tach (unused), PWM. Power from the Pi's converter,
    # PWM from GPIO4 (on / off, the kernel's gpio-fan overlay) through 1 k.
    j6 = fps["J6"]["pads"]
    assert (j6["1"], j6["2"], j6["4"]) == ("GND", "+5V_BUCK", "FAN_PWM") and unused(j6["3"])
    assert two_pin(fps, "R12") == {"FAN_GPIO", "FAN_PWM"} and OHMS[fps["R12"]["value"]] == 1e3
    j1 = fps["J1"]["pads"]
    assert [PI[int(p)] for p, n in j1.items() if n == "FAN_GPIO"] == ["GPIO4"]
    assert on(fps, "FAN_GPIO") == {("J1", "7"), ("R12", "1")}


# --- 12 V in ------------------------------------------------------------------------------------
def test_input_protection_chain(fps):
    assert fps["J4"]["pads"] == {"1": "+12V_IN", "2": "GND", "MP": "GND"}, "centre pin positive"
    assert two_pin(fps, "F1") == {"+12V_IN", "+12V_F"}, "the fuse first"
    assert two_pin(fps, "D1") == {"+12V_F", "GND"} and fps["D1"]["value"] == "SMBJ18CA"
    q1 = fps["Q1"]["pads"]
    # reverse polarity: drain to the input, source to the load (body diode conducts forward)
    assert {q1[p] for p in "5678"} == {"+12V_F"} and {q1[p] for p in "123"} == {"+12V"} and q1["4"] == "Q1_G"
    assert fps["D2"]["pads"] == {"1": "+12V", "2": "Q1_G"}, "zener: cathode at the source, clamps VGS"
    assert two_pin(fps, "R1") == {"Q1_G", "GND"}
    assert fps["C1"]["pads"] == {"1": "+12V", "2": "GND"}, "bulk cap: + on +12V"
    assert on(fps, "+12V_IN") == {("J4", "1"), ("F1", "1")}


# --- the two converters ---------------------------------------------------------------------
@pytest.mark.parametrize("n, out, rt, rb, caps", [
    (1, "+5V_BUCK", "R2", "R3", ["C6", "C7", "C8", "C9"]),
    (2, "+5V_USB", "R4", "R5", ["C14", "C15", "C16", "C17"]),
])
def test_converter(fps, n, out, rt, rb, caps):
    u = fps[f"U{n}"]["pads"]
    # LMR33640 DDA: 1 PGND, 2 VIN, 3 EN, 4 PG, 5 FB, 6 VCC, 7 BOOT, 8 SW, 9 pad (AGND)
    assert u["1"] == u["9"] == "GND" and u["2"] == u["3"] == "+12V", "EN on VIN: always on"
    assert unused(u["4"])
    assert two_pin(fps, f"L{n}") == {u["8"], out}
    assert fps[f"L{n}"]["value"].startswith("6.8uH")
    assert two_pin(fps, rt) == {u["5"], out} and two_pin(fps, rb) == {u["5"], "GND"}
    vout = 1.0 * (1 + OHMS[fps[rt]["value"]] / OHMS[fps[rb]["value"]])      # VREF = 1 V
    assert 5.05 <= vout <= 5.25, vout                 # the Pi: 5 V +-5 %, a little over 5.1 V
    for c in caps:
        assert two_pin(fps, c) == {out, "GND"} and fps[c]["value"].startswith("22uF")
    cboot = [r for r, f in fps.items() if set(f["pads"].values()) == {u["7"], u["8"]}]
    cvcc = [r for r, f in fps.items() if set(f["pads"].values()) == {u["6"], "GND"}]
    assert len(cboot) == 1 and fps[cboot[0]]["value"].startswith("100nF")
    assert len(cvcc) == 1 and fps[cvcc[0]]["value"].startswith("1uF")
    cin = [r for r, f in fps.items() if r.startswith("C") and set(f["pads"].values()) == {"+12V", "GND"}]
    assert {fps[r]["value"] for r in cin} >= {"10uF 50V", "100nF 50V"}


# --- USB-C to the monitor ----------------------------------------------------------------------
def test_usb_c_is_power_only_with_3a_advertised(fps):
    j5 = fps["J5"]["pads"]
    assert {j5[p] for p in ("A4", "A9", "B4", "B9")} == {"+5V_USB"}
    assert {j5[p] for p in ("A1", "A12", "B1", "B12", "S1")} == {"GND"}
    assert all(unused(j5[p]) for p in ("A6", "A7", "B6", "B7", "A8", "B8")), "no data"
    for cc, r in (("A5", "R8"), ("B5", "R9")):
        # Rp to 5 V: 10 k = 3.0 A, 22 k = 1.5 A, 56 k = default USB power (USB Type-C spec)
        assert two_pin(fps, r) == {j5[cc], "+5V_USB"} and OHMS[fps[r]["value"]] == 10e3
    assert not ({ref for ref, _ in on(fps, "+5V_USB")} & {"J1", "Q2", "Q3"}), "the monitor's 5 V stays off the Pi's"


# --- mechanics ------------------------------------------------------------------------------------
def test_hat_outline_holes_and_edge_connectors(fps):
    text = PCB.read_text()
    xs, ys = [], []
    for m in re.finditer(r'\(gr_(?:line|arc)\s+\(start ([-\d.]+) ([-\d.]+)\).*?\(end ([-\d.]+) ([-\d.]+)\).*?\(layer "Edge.Cuts"\)', text, re.S):
        xs += [float(m.group(1)), float(m.group(3))]
        ys += [float(m.group(2)), float(m.group(4))]
    assert (min(xs), max(xs), min(ys), max(ys)) == (0.0, 65.0, 0.0, 56.0), "Raspberry Pi HAT 65 x 56 mm"
    assert sorted(fps[f"H{i}"]["at"] for i in range(1, 5)) == [(3.5, 3.5), (3.5, 52.5), (61.5, 3.5), (61.5, 52.5)]
    assert len(re.findall(r"\(keepout", text)) == 4, "the four holes' lands stay free of copper"
    # both plugs go in from the bottom edge (the side of the Pi's HDMI ports)
    assert fps["J4"]["at"][1] > 40 and fps["J5"]["at"][1] > 50


# --- the files ----------------------------------------------------------------------------------
def test_jlcpcb_files_match_the_board(fps):
    bom = list(csv.DictReader(open(HW / "fab" / "bom-jlcpcb.csv")))
    by_ref = {ref: row["LCSC Part #"] for row in bom for ref in row["Designator"].split(",")}
    assert by_ref == {ref: f["lcsc"] for ref, f in fps.items() if f["lcsc"]}
    cpl = {r["Designator"]: r for r in csv.DictReader(open(HW / "fab" / "cpl-jlcpcb.csv"))}
    assert set(cpl) == set(by_ref)
    assert cpl["J1"]["Layer"] == "Bottom" and (cpl["J1"]["Mid X"], cpl["J1"]["Mid Y"]) == ("32.500mm", "-3.500mm")
    assert all(cpl[r]["Layer"] == "Top" for r in cpl if r != "J1")
    names = zipfile.ZipFile(HW / "fab" / "amonavision-power-hat-gerbers.zip").namelist()
    for layer in ("F_Cu", "B_Cu", "F_Mask", "B_Mask", "F_Silkscreen", "B_Silkscreen", "Edge_Cuts", "PTH.drl", "NPTH.drl"):
        assert any(layer in n for n in names), layer


def test_drc_and_erc_reports_are_clean():
    report = (HW / "fab" / "drc-report.txt").read_text()
    assert "Found 0 unconnected pads" in report and "Found 0 Footprint errors" in report
    # the only DRC items: J4/J5's outlines crossing the bottom edge they stand out over
    found = re.findall(r"\n\[([a-z_]+)\]: (.*)", report)
    assert found and {t for t, _ in found} == {"silk_edge_clearance"}
    items = re.findall(r"\n    @\([^)]*\): (.*)", report)
    assert {i for i in items if not i.startswith("Segment on Edge.Cuts")} <= \
        {"Segment of J4 on F.Silkscreen", "Segment of J5 on F.Silkscreen"}
    erc = (HW / "fab" / "erc-report.txt").read_text()
    assert "ERC messages: 0  Errors 0  Warnings 0" in erc


def test_schematic_has_every_part_of_the_board_linked(fps):
    syms = symbols()
    parts = {r: s for r, s in syms.items() if not r.startswith("#")}
    assert set(parts) == set(fps)
    for ref, fp in fps.items():
        sym = parts[ref]
        assert fp["path"] == "/" + sym["uuids"][1], f"{ref}: board footprint not linked to its symbol"
        assert sym["Footprint"] == fp["fpid"] and sym["Value"] == fp["value"], ref
        assert sym.get("LCSC") == fp["lcsc"], ref
    assert set(parts["Q3"]["uuids"]) == {1, 2}, "both halves of the matched pair are drawn"
    labels = set(re.findall(r'\(global_label "([^"]+)"', SCH.read_text()))
    nets = {n for f in fps.values() for n in f["pads"].values() if not unused(n)}
    assert labels == nets - {"GND", "+3V3", "+5V", "+12V"}


def test_website_logo_is_on_the_top_silkscreen():
    text = PCB.read_text()
    word = re.search(r'\(gr_text "AmonaVision".*?\n\t\)', text, re.S).group(0)
    assert '(layer "F.SilkS")' in word and '(face "Plus Jakarta Sans")' in word and "(bold yes)" in word
    assert re.search(r'\(gr_circle.*?\(fill yes\).*?\(layer "F.SilkS"\)', text, re.S)
    assert (HW / "fonts" / "PlusJakartaSans-Bold.ttf").exists() and (HW / "fonts" / "OFL.txt").exists()
