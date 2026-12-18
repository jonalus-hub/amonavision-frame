# Mic + buttons pHAT

A small board that plugs onto the Raspberry Pi's 40-pin header and gives the
frame three latching connectors: one for the I2S MEMS microphone, one for the
four buttons and (since v1.4) one for a fan. It replaces loose Dupont wires and a hand-soldered board. The
phantom button presses of November 2026 came from flux on such a board.

| | |
|---|---|
| Size | 65 × 30 mm, 2 layers, 1.6 mm. The size of a Pi Zero (pHAT): fits a Pi Zero / Zero 2 W and a Pi 4, using the two holes on the header side |
| Mounting | 2×20 female socket on the underside, onto the Pi's header. Four M2.5 holes at the Pi's own positions |
| Connectors | JST XH 2.5 mm, latching |
| Design | KiCad 9 project, generated from code: the board by [`generate.py`](generate.py), the schematic by [`schematic.py`](schematic.py) from the same data. Open `amonavision-phat.kicad_pro` in KiCad to see both (install [`fonts/`](fonts/) first, or the wordmark shows in a fallback font) |
| Logo | The website's header lockup on the top silkscreen: the zigzag "AV" mark with its dot, redrawn from the site's SVG as vector strokes (not a bitmap), and "AmonaVision" in Plus Jakarta Sans Bold (SIL OFL, [`fonts/`](fonts/)), same proportions as the site's header. 27.4 × 4.5 mm |
| Checked | KiCad ERC on the schematic: 0 ([`fab/erc-report.txt`](fab/erc-report.txt)). KiCad DRC with the schematic parity check: 0 errors, 0 warnings, 0 unconnected, 0 differences between board and schematic ([`fab/drc-report.txt`](fab/drc-report.txt)). Connections checked against the Pi pinout by `tests/test_phat_pcb.py` |

![top](fab/top.png)
![bottom (seen from below)](fab/bottom.png)

## Schematic

[`fab/schematic.pdf`](fab/schematic.pdf) (KiCad: `amonavision-phat.kicad_sch`)

![schematic](fab/schematic.png)

J1 uses KiCad's own Raspberry Pi symbol, so every pin shows its GPIO name. That
symbol draws pins 1 + 17 (3V3) and 2 + 4 (5V) as one pin each, because the Pi
joins them. The board joins them too, with two short tracks, so board and
schematic match exactly. 5V goes nowhere else.

## Pinout

**J2 MIC (JST XH 6, B6B-XH-A)**, in the **same order as the header of the
Adafruit I2S MEMS microphone breakout** (3V, GND, BCLK, DOUT, LRCL, SEL), so a
straight 6-wire cable connects them pin for pin:

| J2 | Breakout pin | Pi |
|---|---|---|
| 1 | 3V | 3V3 (pins 1 + 17) |
| 2 | GND | GND |
| 3 | BCLK | GPIO18 / PCM_CLK (pin 12) |
| 4 | DOUT | GPIO20 / PCM_DIN (pin 38) |
| 5 | LRCL | GPIO19 / PCM_FS (pin 35) |
| 6 | SEL | GND on the board → left channel (as on AmonaVision3; the breakout also pulls SEL down) |

No capacitors on this board: the breakout already decouples the mic, with
0.1 µF + 1 µF next to it. That was checked in Adafruit's published schematic
(ICS-43434 version). Its header order is checked there too; if you have the
older SPH0645 version, compare its silkscreen with the table.

**J3 BUTTONS (JST XH 5, B5B-XH-A)**: the pins AmonaVision3's buttons use since
2026-12-05, a row on the header's outer side (pins 20–28), in the header's order.
Each button closes to GND; the Pi's internal pull-ups do the rest.

| J3 | Button | Pi |
|---|---|---|
| 1 | previous ← | GPIO25 (pin 22) |
| 2 | record | GPIO8 (pin 24) |
| 3 | play | GPIO7 (pin 26) |
| 4 | next → | GPIO1 (pin 28) |
| 5 | GND | GND (pin 20, and the board's ground) |

GPIO7 and GPIO8 are SPI0's chip selects: SPI must stay off (it is by default;
no `dtparam=spi=on`). GPIO1 is ID_SC, the clock of a HAT's ID EEPROM: this board
has none, so the Pi's probe for one at boot just finds nothing.

**J4 FAN (JST XH 4, B4B-XH-A, since v1.4)**, in a PC fan cable's order, so a
4-wire fan's cable keeps its order when a JST XH plug is crimped on:

| J4 | Fan wire | Pi |
|---|---|---|
| 1 | GND (black) | GND |
| 2 | +5 V (red / yellow) | 5 V (pins 2 + 4) |
| 3 | tach (green) | not connected |
| 4 | PWM (blue) | GPIO4 (pin 7) through R1 1 kΩ |

The fan is switched **on / off**: GPIO18, the only hardware PWM near pins 1-4, is
the mic's clock. The kernel does it by temperature (`gpio-fan` overlay, below), and
GPIO4 high = full speed. With PWM low, many fans drop to their minimum speed rather
than stopping; it depends on the fan. R1 limits the small current from the fan's
own pull-up (often to 5 V) into the 3.3 V GPIO.

Unused: ID_SD (pin 27), SPI, I2C and UART.

## Frame settings for this board

`config.txt` in the app directory (`[GPIO]`, BCM numbers), exactly what
AmonaVision3 has had since 2026-12-05, so the board drops in without changes:

```ini
[GPIO]
pin_previous = 25
pin_play_pause = 7
pin_record = 8
pin_next = 1
```

And in `/boot/firmware/config.txt` (as on AmonaVision3 since 2026-11-19), for the mic:

```ini
dtparam=i2s=on
dtoverlay=adau7002-simple
```

GPIO18 is the mic's clock: no PWM fan overlay on it (`dtoverlay=pwm,pin=18`). The
fan instead (as on AmonaVision3 since 2026-12-18): on at 65 °C, off below 64 °C:

```ini
dtoverlay=gpio-fan,gpiopin=4,temp=65000,hyst=1000
```

## Ordering at JLCPCB (assembled)

1. **PCB:** upload [`fab/amonavision-phat-gerbers.zip`](fab/amonavision-phat-gerbers.zip). The defaults are fine
   (2 layers, 1.6 mm, any colour). Minimum order: 5 boards.
2. Switch on **PCB Assembly**, "Standard" (needed for through-hole parts and parts
   on both sides). Assembly side: **both**, since the 2×20 socket is on the bottom.
   Quantity: 2 or more.
3. Upload [`fab/bom-jlcpcb.csv`](fab/bom-jlcpcb.csv) and [`fab/cpl-jlcpcb.csv`](fab/cpl-jlcpcb.csv):

   | Ref | Part | LCSC |
   |---|---|---|
   | J1 | 2×20 female header, 2.54 mm, through-hole (bottom) | C50982 (alternatives: C2685093, C429949) |
   | J2 | JST B6B-XH-A | C144397 |
   | J3 | JST B5B-XH-A | C157991 |
   | J4 | JST B4B-XH-A (fan) | C144395 |
   | R1 | 1 kΩ 0603 | C21190 |

4. In JLCPCB's **placement preview**, check that each part sits on its pads: the
   JST latch faces the board edge, and pin 1 of J1 is next to the "1" printed
   near the header. Rotate a part there if it is off. The CPL gives part centres
   and KiCad rotations, which JLCPCB occasionally reads differently for
   connectors.
5. If J1's part is out of stock, pick one of the alternatives in the BOM step.
   They are the same 2×20 through-hole socket.

For the cables you need JST XH housings (XHP-6, XHP-5) with crimped contacts, or
ready-made "JST XH 2.5 mm" cables cut to length.

## Changing the board

Everything comes from `generate.py`: parts, positions, nets, tracks, texts, the
logo. `schematic.py` draws the schematic from the same data, and the board reads
the schematic's netlist back (pin names, no-connect nets), so the two can't drift
apart: build.py stops if they differ. Change the code, then rebuild and check:

```bash
sudo apt install --no-install-recommends kicad kicad-footprints   # KiCad 9
python3 build.py        # schematic + ERC, board + DRC + parity (fails on anything), fab/ files
python -m pytest tests/test_phat_pcb.py
```

## Not checked yet (needs the boards in hand)

- Fit on a Pi 4 with a heatsink or fan: the pHAT covers the top 30 mm of the
  board, close to the SoC, about 11 mm above the Pi.
- JLCPCB's reading of the CPL rotations for the JST and the bottom socket (step 4).
- The buzz in the recordings: the software cleanup (voice_cleanup) handles it.
  A digital MEMS mic rejects supply ripple well, so it probably isn't coming in
  through the 3V3.

The font in `fonts/` is a static Bold instance of the website's variable Plus
Jakarta Sans (weight 700, overlapping contours merged). Without the merge,
KiCad's DRC reads the overlaps as hairline strokes and flags the text as too
thin to print.
