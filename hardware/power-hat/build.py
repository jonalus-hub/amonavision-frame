#!/usr/bin/env python3
"""Generate the power HAT, check it and export everything JLCPCB needs.

    python3 build.py        (system python3 with KiCad 9: pcbnew + kicad-cli)

1. schematic.py writes amonavision-power-hat.kicad_sch (from circuit.py); KiCad ERC must find nothing
   (fab/erc-report.txt).
2. generate.py writes amonavision-power-hat.kicad_pcb (zones filled), taking pin
   names and no-connect nets from the schematic's netlist.
3. KiCad DRC with the schematic parity check: stops on any error, warning,
   unconnected net or board/schematic difference (fab/drc-report.txt).
4. fab/: gerbers + drill (zip for JLCPCB), BOM and CPL in JLCPCB's format,
   the schematic as PDF and PNG, and top/bottom pictures of the board.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pcbnew

import generate
import schematic

HERE = Path(__file__).resolve().parent
PCB = generate.OUT
SCH = schematic.OUT
FAB = HERE / "fab"
LAYERS = "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"


def ensure_font():
    """The wordmark's font (fonts/, SIL OFL) must be known to fontconfig for KiCad to
    draw it; the Gerbers then carry the glyphs as shapes, so the fab needs nothing."""
    have = subprocess.run(["fc-list", ":family=Plus Jakarta Sans:style=Bold"], capture_output=True, text=True).stdout
    if have.strip():
        return
    dest = Path.home() / ".local/share/fonts"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HERE / "fonts" / "PlusJakartaSans-Bold.ttf", dest)
    subprocess.run(["fc-cache", "-f"], capture_output=True)
    print("installed fonts/PlusJakartaSans-Bold.ttf for KiCad")


def ensure_lib_tables():
    """ERC and DRC compare the parts with KiCad's libraries, through the user's global
    library tables; a fresh install has none until the GUI is opened once."""
    cfg = Path.home() / ".config/kicad/9.0"
    cfg.mkdir(parents=True, exist_ok=True)
    for table in ("sym-lib-table", "fp-lib-table"):
        if not (cfg / table).exists():
            shutil.copy2(Path("/usr/share/kicad/template") / table, cfg / table)
            print(f"installed KiCad's default {table}")


def run(*cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        sys.exit(f"{' '.join(cmd[:4])} failed:\n{p.stdout}\n{p.stderr}")
    return p


def erc():
    report = FAB / "erc.json"
    run("kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(report), str(SCH))
    d = json.loads(report.read_text())
    run("kicad-cli", "sch", "erc", "--severity-all", "-o", str(FAB / "erc-report.txt"), str(SCH))
    report.unlink()
    found = [v for sheet in d["sheets"] for v in sheet["violations"]]
    print(f"ERC: {len(found)} violations")
    if found:
        for v in found:
            print("  -", v["severity"], v["type"], v["description"], [i["description"] for i in v["items"]])
        sys.exit("ERC failed")


def overhang(v) -> bool:
    """J4 (12 V jack) and J5 (USB-C) stand out over the bottom edge on purpose, so their
    own silkscreen outline crosses it (the fab clips silkscreen at the outline). That,
    and nothing else, is accepted."""
    descr = [i["description"] for i in v["items"]]
    return (v["type"] == "silk_edge_clearance" and v["severity"] == "warning"
            and any(d.startswith("Segment on Edge.Cuts") for d in descr)
            and all(d.startswith("Segment on Edge.Cuts") or re.match(r"Segment of J[45] on F\.Silkscreen", d)
                    for d in descr))


def drc() -> dict:
    report = FAB / "drc.json"
    args = ("--schematic-parity", "--severity-all")
    run("kicad-cli", "pcb", "drc", "--format", "json", *args, "-o", str(report), str(PCB))
    d = json.loads(report.read_text())
    run("kicad-cli", "pcb", "drc", *args, "-o", str(FAB / "drc-report.txt"), str(PCB))
    report.unlink()
    errors = [v for v in d["violations"] if v["severity"] == "error"]
    expected = [v for v in d["violations"] if overhang(v)]
    warnings = [v for v in d["violations"] if v["severity"] != "error" and v not in expected]
    unconnected = d["unconnected_items"]
    parity = d["schematic_parity"]
    print(f"DRC: {len(errors)} errors, {len(warnings)} warnings, {len(unconnected)} unconnected, "
          f"{len(parity)} differences from the schematic "
          f"(+ {len(expected)} expected: J4/J5's outlines over the bottom edge)")
    if errors or warnings or unconnected or parity:
        for v in errors + warnings + unconnected + parity:
            print("  -", v["severity"], v["type"], [i["description"] for i in v.get("items", [])])
        sys.exit("DRC failed")
    return d


def gerbers():
    g = FAB / "gerbers"
    g.mkdir()
    run("kicad-cli", "pcb", "export", "gerbers", "--layers", LAYERS, "--subtract-soldermask",
        "--no-x2", "--use-drill-file-origin", "-o", str(g) + "/", str(PCB))
    run("kicad-cli", "pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th",
        "--drill-origin", "absolute", "--excellon-units", "mm", "-o", str(g) + "/", str(PCB))
    with zipfile.ZipFile(FAB / "amonavision-power-hat-gerbers.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(g.iterdir()):
            z.write(f, f.name)
    return sorted(f.name for f in g.iterdir())


def bom_and_cpl():
    board = pcbnew.LoadBoard(str(PCB))
    rows = {}
    for fp in board.GetFootprints():
        if not fp.HasFieldByName("LCSC"):
            continue                                    # mounting holes
        lcsc = fp.GetFieldText("LCSC")
        key = (fp.GetValue(), fp.GetFPIDAsString(), lcsc)
        rows.setdefault(key, []).append(fp.GetReference())
    with open(FAB / "bom-jlcpcb.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (value, fpid, lcsc), refs in sorted(rows.items(), key=lambda r: r[1][0]):
            w.writerow([value, ",".join(sorted(refs)), fpid.split(":")[-1], lcsc])

    # CPL: JLCPCB wants each part's centre, not the footprint origin (pin 1 on the
    # connectors), in Gerber coordinates (y up, so the board's y is negated).
    with open(FAB / "cpl-jlcpcb.csv", "w", newline="") as dst:
        w = csv.writer(dst)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for fp in sorted(board.GetFootprints(), key=lambda f: f.GetReference()):
            if not fp.HasFieldByName("LCSC"):
                continue
            xs = [pcbnew.ToMM(p.GetPosition().x) for p in fp.Pads()]
            ys = [pcbnew.ToMM(p.GetPosition().y) for p in fp.Pads()]
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            w.writerow([fp.GetReference(), f"{cx:.3f}mm", f"{-cy:.3f}mm",
                        "Bottom" if fp.IsFlipped() else "Top", f"{fp.GetOrientationDegrees() % 360:.1f}"])


def schematic_files():
    run("kicad-cli", "sch", "export", "pdf", "-o", str(FAB / "schematic.pdf"), str(SCH))
    tmp = FAB / "schematic-svg"
    run("kicad-cli", "sch", "export", "svg", "-o", str(tmp), str(SCH))
    if shutil.which("rsvg-convert"):
        run("rsvg-convert", "-w", "2000", "-b", "white", "-o", str(FAB / "schematic.png"),
            str(tmp / f"{SCH.stem}.svg"))
    shutil.rmtree(tmp)


def pictures():
    for side in ("top", "bottom"):
        svg = FAB / f"{side}.svg"
        layers = ("F.Cu,F.Silkscreen,F.Mask,Edge.Cuts" if side == "top" else
                  "B.Cu,B.Silkscreen,B.Mask,Edge.Cuts")
        args = ["kicad-cli", "pcb", "export", "svg", "--layers", layers, "--page-size-mode", "2",
                "--exclude-drawing-sheet", "-o", str(svg), str(PCB)]
        if side == "bottom":
            args.insert(-3, "--mirror")
        run(*args)
        if shutil.which("rsvg-convert"):
            run("rsvg-convert", "-w", "1300", "-b", "white", "-o", str(FAB / f"{side}.png"), str(svg))
            svg.unlink()


if __name__ == "__main__":
    shutil.rmtree(FAB, ignore_errors=True)
    FAB.mkdir()
    ensure_font()
    ensure_lib_tables()
    SCH.write_text(schematic.build())
    erc()
    generate.build().Save(str(PCB))
    generate.fill_zones(PCB)
    drc()
    files = gerbers()
    bom_and_cpl()
    schematic_files()
    pictures()
    print("fab/:", ", ".join(sorted(p.name for p in FAB.iterdir())))
    print("gerbers:", ", ".join(files))
