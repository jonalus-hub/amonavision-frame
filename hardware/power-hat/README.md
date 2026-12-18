# Power HAT (12 V in, mic + buttons)

The [mic + buttons pHAT](../phat-mic-buttons/) on a full Raspberry Pi HAT, with the frame's power
supply on it: a 12 V adapter goes into the board, and the board powers the Pi through its 5 V header
pins and the monitor through a USB-C socket (5 V, 3 A). The Pi's USB-C and a separate monitor supply
are no longer needed.

| | |
|---|---|
| Size | 65 × 56 mm, 2 layers, 1.6 mm: a Raspberry Pi HAT (Pi 4, also Pi 3 / 5), the four M2.5 holes at the Pi's own positions, 6.2 mm copper-free land round each |
| Input | **J4**: 12 V DC jack, 5.5 × 2.1 mm, centre positive (CUI PJ-063AH, 8 A). Designed for 12 V; works from about 7 V to 18 V |
| Pi | 5.17 V on header pins 2 + 4, up to 4 A (Raspberry Pi Power HAT+ minimum: 3 A at 5.1 V) |
| Monitor | **J5**: USB-C, power only, 5.17 V, up to 4 A; tells the monitor "3 A available" (Rp 10 k on CC1 and CC2) |
| Together | about 30 W out at most: the input fuse holds 3 A at 12 V |
| Connectors | J4 and J5 on the **bottom edge**, the same side as the Pi's HDMI ports, so every cable leaves the frame on one side. They sit above the Pi's own plugs, clear of them |
| Mic, buttons | **J2 MIC**, **J3 BUTTONS**: the pHAT's, same pins, same order, same software settings |
| Fan | **J6 FAN** (since v1.1): JST XH 4, 5 V from the Pi's converter, on / off from GPIO4 (pin 7), as on the pHAT v1.4 |
| Design | KiCad 9, generated from code: parts and nets in [`circuit.py`](circuit.py), board by [`generate.py`](generate.py), schematic by [`schematic.py`](schematic.py), checks and JLCPCB files by [`build.py`](build.py) |
| Checked | KiCad ERC 0. KiCad DRC with the schematic parity check: 0 errors, 0 unconnected, 0 differences, 0 warnings except J4's and J5's own outlines crossing the edge they stand out over ([`fab/drc-report.txt`](fab/drc-report.txt)). The circuit is checked against the Pi pinout and the datasheets by `tests/test_power_hat_pcb.py` |
| Status | **Not built yet.** Design only |

![top](fab/top.png)
![bottom (seen from below)](fab/bottom.png)

## Circuit

[`fab/schematic.pdf`](fab/schematic.pdf) (KiCad: `amonavision-power-hat.kicad_sch`)

![schematic](fab/schematic.png)

```
12 V ─ J4 ─ F1 3 A PTC ─┬─ Q1 (reverse polarity) ─┬─ C1 100 µF ── +12V
                         D1 TVS 18 V                │
                                                    ├─ U1 LMR33640 ── 5.17 V ─ Q2/Q3 ideal diode ─ Pi pins 2 + 4
                                                    └─ U2 LMR33640 ── 5.17 V ─ J5 USB-C (monitor)
```

- **Input protection**:
  - **F1** is a resettable fuse: a short anywhere trips it, and it recovers once the short is gone.
  - **D1** (SMBJ18CA) clamps spikes on the 12 V line to under 30 V. Q1 is rated for 30 V and the converters for 38 V.
  - **Q1** (P-MOSFET, AO4407A) blocks an adapter with the wrong polarity. **D2 + R1** hold its gate.
- **Converters**: two TI LMR33640A (400 kHz, 4 A, synchronous), one per output, so a power spike from the monitor can't reset the Pi.
  - Values are from the datasheet's table for 12 V → 5 V at 400 kHz: 6.8 µH, 4 × 22 µF out, 10 µF + 100 nF in, 100 nF boot, 1 µF VCC.
  - The divider is 100 k / 24 k (JLCPCB basic parts): V<sub>OUT</sub> = 1 V × (1 + 100/24) = **5.17 V**. That's inside the Pi's 5 V ±5 %, and a little over 5.1 V to cover the ideal diode and the header.
- **Ideal diode on the Pi's 5 V** (Raspberry Pi's own back-power protection):
  - P-MOSFET **Q2** with a matched PNP pair **Q3** (BCM857BS) and **R6 47 k / R7 10 k**.
  - Q2 conducts while the HAT's 5 V is the higher one.
  - If the Pi is also plugged into its own USB-C, the pair turns Q2 off and nothing flows back into the HAT. The HAT+ spec requires this of a board that powers the Pi.
- **USB-C**: power only (no data pins connected). CC1 and CC2 are pulled up with 10 k to 5 V, which is how a USB-C source says "3 A". VBUS is always on, with no attach detection; that's fine for a cable that stays plugged into the monitor.
- **LEDs**: D3 lights with the Pi's 5 V, D4 with the USB-C's.

## Layout

- Each converter follows the datasheet's layout guidelines:
  - input capacitors right at VIN/PGND;
  - a small switch node;
  - the feedback divider next to FB, with its sense line kept away from the switch node;
  - the IC's thermal pad joined to the bottom ground plane by vias.
- The power nets are copper areas on the top layer. The bottom layer is almost a solid ground plane: only the I2S lines, the two CC lines and the Pi's 5 V next to header pin 1 cross it.
- **The Pi's 5 V** has to pass between mounting hole H1 (its copper-free land) and header pin 1. It does so on both layers. The narrowest point is 0.73 mm per layer for about 1 mm, then it widens.
- About 1.5 W of heat per converter at 3 A. 1 oz copper is enough. With 2 oz (an option at JLCPCB) they run cooler at full load.

## Pinout

The 40-pin header, **J2 MIC** and **J3 BUTTONS** are exactly as on the pHAT; see [its README](../phat-mic-buttons/README.md#pinout). The only addition on the header is 5 V on pins 2 + 4, which is now an output of this board.

- **J2 MIC**: 3V, GND, BCLK (GPIO18), DOUT (GPIO20), LRCL (GPIO19), SEL (GND).
- **J3 BUTTONS**: previous (GPIO25), record (GPIO8), play (GPIO7), next (GPIO1), GND.

**J6 FAN** (JST XH 4, B4B-XH-A), a PC fan cable's order, the same as the pHAT's J4.
Its 5 V comes from U1, the Pi's converter (+5V_BUCK), so the fan never loads the ideal diode:

| J6 | Fan wire | Pi |
|---|---|---|
| 1 | GND (black) | GND |
| 2 | +5 V (red / yellow) | +5V_BUCK (U1) |
| 3 | tach (green) | not connected |
| 4 | PWM (blue) | GPIO4 (pin 7) through R12 1 kΩ |

On / off only (GPIO18, the hardware PWM, is the mic's clock): see Frame settings.

No HAT EEPROM: pin 28 (ID_SC) is the NEXT button, as on the pHAT. So this is a "HAT-shaped board", not an official HAT+. The Pi just finds no EEPROM at boot.

## Frame settings

Same as the pHAT: no software changes. App `config.txt`:

```ini
[GPIO]
pin_previous = 25
pin_play_pause = 7
pin_record = 8
pin_next = 1
```

and in `/boot/firmware/config.txt`: `dtparam=i2s=on` and `dtoverlay=adau7002-simple`, with no PWM fan overlay on GPIO18. The fan on J6, on at 65 °C and off below 64 °C:

```ini
dtoverlay=gpio-fan,gpiopin=4,temp=65000,hyst=1000
```

## Ordering at JLCPCB (assembled)

1. **PCB**: upload [`fab/amonavision-power-hat-gerbers.zip`](fab/amonavision-power-hat-gerbers.zip). 2 layers, 1.6 mm; 1 oz is fine (2 oz optional, see Layout).
2. **PCB Assembly**: "Standard", assembly side **both** (the 2×20 socket goes underneath).
3. Upload [`fab/bom-jlcpcb.csv`](fab/bom-jlcpcb.csv) and [`fab/cpl-jlcpcb.csv`](fab/cpl-jlcpcb.csv). Every part has its LCSC number. The converters, inductors, jack, fuse, TVS and transistors are "extended" parts, each with JLCPCB's small set-up fee.
4. In the **placement preview**, check:
   - **pin 1** of U1/U2 (LMR33640), Q1/Q2 (SO-8) and Q3 (SOT-363);
   - the **cathode** of D2 and of the LEDs;
   - the **+** of C1;
   - that J4 and J5 open towards the bottom edge.

   Rotate a part there if it is off: the CPL gives KiCad's rotations, which JLCPCB occasionally reads differently.
5. Stock to watch: the inductor (MNR8040T6R8MT, C18222112) and the jack (PJ-063AH, C22434582) have a few hundred. Equivalent 8 × 8 mm 6.8 µH inductors rated ≥ 4.5 A fit the same footprint.

**First power-up** (before plugging in a Pi):
- 12 V on J4: both LEDs on, about 5.17 V on header pin 2 and on the USB-C.
- Then with the Pi.

## Changing the board

Edit `circuit.py` (parts, values, nets) or `generate.py` (placement, copper, texts), then run

    python3 build.py        (system python3 with KiCad 9: pcbnew + kicad-cli)

It writes the schematic, runs ERC, builds the board, runs DRC with the schematic parity check (it stops on anything unexpected), and exports everything in `fab/`.
