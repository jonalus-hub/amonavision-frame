"""The power HAT's circuit: every part, its symbol, footprint, LCSC number and the net
on each pin. generate.py (the board) and schematic.py (the schematic) both read it.

The mic + buttons part is the pHAT's (hardware/phat-mic-buttons), unchanged. Added:

  12 V in (J4, CUI PJ-063AH DC jack 5.5 x 2.1 mm, centre +, 8 A)
    -> F1 resettable fuse (3 A hold, 33 V) -> D1 TVS (18 V, clamps at 29 V)
    -> Q1 reverse-polarity P-MOSFET (D2 + R1 hold its gate) -> +12V, C1 bulk 100 uF
  +12V -> U1 LMR33640A buck (400 kHz, 4 A) -> +5V_BUCK 5.17 V
       -> Q2 + Q3 + R6/R7: "ideal diode" (the Raspberry Pi's own back-power
          protection circuit: P-MOSFET + matched PNP pair) -> +5V, the Pi's 5 V pins 2 + 4.
          With the Pi also on its USB-C, nothing flows back into the HAT.
  +12V -> U2 LMR33640A buck -> +5V_USB -> J5 USB-C (power only), CC1/CC2 pulled up
          with 10 k = "3 A available" for the monitor.
  D3 / D4: green LEDs on +5V and +5V_USB.
  J6 FAN (v1.1): JST XH 4, a PC fan cable's order: 1 GND, 2 +5V_BUCK, 3 tach (not
          connected), 4 PWM from GPIO4 (pin 7) through R12 1 k, used as on / off by the
          kernel (dtoverlay=gpio-fan,gpiopin=4,...): GPIO18, the hardware PWM, is the mic's clock.

Values from the LMR33640 datasheet (SNVSB99C, Table 9-2, 12 V in, 5 V out, 400 kHz):
6.8 uH, 4 x 22 uF out, 10 uF + 100 nF in, 100 nF boot, 1 uF VCC, RFBT 100 k.
RFBB 24 k (a JLCPCB basic part) instead of 24.9 k: VOUT = 1 V x (1 + 100/24) = 5.17 V,
inside the Pi's 5 V +-5 % and a little over 5.1 V to cover the ideal diode and the
header's drop.
"""

from __future__ import annotations

VERSION = "v1.1"
VERSION_DATE = "2026-12-18"
PROJECT = "amonavision-power-hat"
SCHEMATIC_FILE = f"{PROJECT}.kicad_sch"
PCB_FILE = f"{PROJECT}.kicad_pcb"

# --- the Pi's 40-pin header (as on the pHAT; 5 V now carries the HAT's supply) -------
PI_NETS = {
    1: "+3V3", 17: "+3V3", 12: "I2S_BCLK", 35: "I2S_WS", 38: "I2S_DIN",
    2: "+5V", 4: "+5V",
    7: "FAN_GPIO",                     # GPIO4: the fan on / off (R12 -> J6)
    22: "BTN_PREV", 24: "BTN_REC", 26: "BTN_PLAY", 28: "BTN_NEXT",
    **{p: "GND" for p in (6, 9, 14, 20, 25, 30, 34, 39)},
}
J2_NETS = ["+3V3", "GND", "I2S_BCLK", "I2S_DIN", "I2S_WS", "GND"]     # Adafruit I2S mic order
J3_NETS = ["BTN_PREV", "BTN_REC", "BTN_PLAY", "BTN_NEXT", "GND"]

NC = None        # a pin left unconnected (no-connect flag on the schematic)

R0603 = "Resistor_SMD:R_0603_1608Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
C1206 = "Capacitor_SMD:C_1206_3216Metric"


def r(value, lcsc, a, b):
    return dict(sym="Device:R", fp=R0603, value=value, lcsc=lcsc, pins={"1": a, "2": b})


def c(value, lcsc, a, b, fp=C0603):
    return dict(sym="Device:C", fp=fp, value=value, lcsc=lcsc, pins={"1": a, "2": b})


def buck(n: int, out: str, first_c: int, first_r: int) -> dict:
    """One LMR33640A converter: +12V -> out (5.17 V, up to 4 A)."""
    sw, boot, fb, vcc = f"SW{n}", f"BOOT{n}", f"FB{n}", f"VCC{n}"
    cn = first_c
    parts = {
        f"U{n}": dict(sym="Regulator_Switching:LMR33640ADDA",
                      fp="Package_SO:Texas_HSOP-8-1EP_3.9x4.9mm_P1.27mm_ThermalVias",
                      value="LMR33640ADDAR", lcsc="C2836966",
                      pins={"1": "GND", "2": "+12V", "3": "+12V", "4": NC, "5": fb, "6": vcc,
                            "7": boot, "8": sw, "9": "GND"}),
        f"L{n}": dict(sym="Device:L", fp="Inductor_SMD:L_Taiyo-Yuden_NR-80xx", value="6.8uH 4.5A",
                      lcsc="C18222112", pins={"1": sw, "2": out}),
        f"C{cn}": c("10uF 50V", "C13585", "+12V", "GND", C1206),            # CIN
        f"C{cn + 1}": c("100nF 50V", "C14663", "+12V", "GND"),               # CHF
        f"C{cn + 2}": c("100nF 50V", "C14663", sw, boot),                    # CBOOT
        f"C{cn + 3}": c("1uF 50V", "C15849", vcc, "GND"),                    # CVCC
        f"R{first_r}": r("100k", "C25803", fb, out),                         # RFBT
        f"R{first_r + 1}": r("24k", "C23352", fb, "GND"),                    # RFBB
    }
    for i in range(4):                                                       # COUT 4 x 22 uF
        parts[f"C{cn + 4 + i}"] = c("22uF 25V", "C12891", out, "GND", C1206)
    return parts


PARTS: dict[str, dict] = {
    # The Pi's header and the pHAT's connectors
    "J1": dict(sym="Connector:Raspberry_Pi_2_3", fp="Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical",
               value="RPi 40-pin (2x20 female)", lcsc="C50982",
               pins={str(p): PI_NETS.get(p, NC) for p in range(1, 41)}),
    "J2": dict(sym="Connector_Generic:Conn_01x06", fp="Connector_JST:JST_XH_B6B-XH-A_1x06_P2.50mm_Vertical",
               value="MIC B6B-XH-A", lcsc="C144397", pins={str(i + 1): n for i, n in enumerate(J2_NETS)}),
    "J3": dict(sym="Connector_Generic:Conn_01x05", fp="Connector_JST:JST_XH_B5B-XH-A_1x05_P2.50mm_Vertical",
               value="BUTTONS B5B-XH-A", lcsc="C157991", pins={str(i + 1): n for i, n in enumerate(J3_NETS)}),

    # 12 V in and its protection
    "J4": dict(sym="Connector:Barrel_Jack_MountingPin", fp="Connector_BarrelJack:BarrelJack_CUI_PJ-063AH_Horizontal",
               value="12V IN PJ-063AH 5.5x2.1 8A", lcsc="C22434582", pins={"1": "+12V_IN", "2": "GND", "MP": "GND"}),
    "F1": dict(sym="Device:Polyfuse", fp="Fuse:Fuse_2920_7451Metric", value="PTC 3A 33V",
               lcsc="C2943634", pins={"1": "+12V_IN", "2": "+12V_F"}),
    "D1": dict(sym="Device:D_TVS", fp="Diode_SMD:D_SMB", value="SMBJ18CA", lcsc="C2938922",
               pins={"1": "+12V_F", "2": "GND"}),
    "Q1": dict(sym="Transistor_FET:IRF7404", fp="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", value="AO4407A",
               lcsc="C16072", pins={"1": "+12V", "2": "+12V", "3": "+12V", "4": "Q1_G",
                                    "5": "+12V_F", "6": "+12V_F", "7": "+12V_F", "8": "+12V_F"}),
    "D2": dict(sym="Device:D_Zener", fp="Diode_SMD:D_SOD-123", value="BZT52C15", lcsc="C19077412",
               pins={"1": "+12V", "2": "Q1_G"}),                            # K at the source
    "R1": r("100k", "C25803", "Q1_G", "GND"),
    "C1": dict(sym="Device:C_Polarized", fp="Capacitor_SMD:CP_Elec_6.3x7.7", value="100uF 35V",
               lcsc="C72478", pins={"1": "+12V", "2": "GND"}),

    # Two converters
    **buck(1, "+5V_BUCK", first_c=2, first_r=2),      # U1 L1 C2-C9 R2 R3 -> the Pi
    **buck(2, "+5V_USB", first_c=10, first_r=4),      # U2 L2 C10-C17 R4 R5 -> the monitor

    # Ideal diode on the Pi's 5 V (the Raspberry Pi back-power circuit)
    "Q2": dict(sym="Transistor_FET:IRF7404", fp="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", value="AO4407A",
               lcsc="C16072", pins={"1": "+5V", "2": "+5V", "3": "+5V", "4": "Q2_G",
                                    "5": "+5V_BUCK", "6": "+5V_BUCK", "7": "+5V_BUCK", "8": "+5V_BUCK"}),
    "Q3": dict(sym="Transistor_BJT:Q_Dual_PNP_PNP_E1B1C2E2B2C1", fp="Package_TO_SOT_SMD:SOT-363_SC-70-6",
               value="BCM857BS (matched)", lcsc="C105887",
               pins={"1": "+5V_BUCK", "2": "MIRROR", "6": "MIRROR",      # E1 B1 C1: diode-connected, HAT side
                     "4": "+5V", "5": "MIRROR", "3": "Q2_G"}),          # E2 B2 C2: Pi side, drives the gate
    "R6": r("47k", "C25819", "MIRROR", "GND"),
    "R7": r("10k", "C25804", "Q2_G", "GND"),

    # USB-C out to the monitor: 5 V only, 3 A advertised (Rp = 10 k to 5 V on CC1 and CC2)
    "J5": dict(sym="Connector:USB_C_Receptacle_USB2.0_16P", fp="Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
               value="USB-C 5V 3A OUT TYPE-C-31-M-12", lcsc="C165948",
               pins={"A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "S1": "GND",
                     "A4": "+5V_USB", "A9": "+5V_USB", "B4": "+5V_USB", "B9": "+5V_USB",
                     "A5": "CC1", "B5": "CC2",
                     "A6": NC, "A7": NC, "B6": NC, "B7": NC, "A8": NC, "B8": NC}),
    "R8": r("10k", "C25804", "CC1", "+5V_USB"),
    "R9": r("10k", "C25804", "CC2", "+5V_USB"),

    # Power LEDs
    "R10": r("1k", "C21190", "+5V", "LED_PI"),
    "D3": dict(sym="Device:LED", fp="LED_SMD:LED_0603_1608Metric", value="green", lcsc="C965804",
               pins={"1": "GND", "2": "LED_PI"}),
    "R11": r("1k", "C21190", "+5V_USB", "LED_USB"),
    "D4": dict(sym="Device:LED", fp="LED_SMD:LED_0603_1608Metric", value="green", lcsc="C965804",
               pins={"1": "GND", "2": "LED_USB"}),

    # Fan: 5 V from the Pi's converter, on / off from GPIO4
    "J6": dict(sym="Connector_Generic:Conn_01x04", fp="Connector_JST:JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical",
               value="FAN B4B-XH-A", lcsc="C144395", pins={"1": "GND", "2": "+5V_BUCK", "3": NC, "4": "FAN_PWM"}),
    "R12": r("1k", "C21190", "FAN_GPIO", "FAN_PWM"),
}

HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]     # Raspberry Pi HAT, M2.5
