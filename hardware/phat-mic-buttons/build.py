#!/usr/bin/env python3
"""Generate the pHAT, check it and export everything JLCPCB needs.

    python3 build.py        (system python3 with KiCad 9: pcbnew + kicad-cli)

1. generate.py writes amonavision-phat.kicad_pcb (GND pours filled).
2. KiCad DRC: stops on any error, warning or unconnected net (report in
   fab/drc-report.txt).
3. fab/: gerbers + drill (zip for JLCPCB), BOM and CPL in JLCPCB's format,
   and top/bottom pictures.
"""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pcbnew

import generate

HERE = Path(__file__).resolve().parent
PCB = generate.OUT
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


def run(*cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        sys.exit(f"{' '.join(cmd[:4])} failed:\n{p.stdout}\n{p.stderr}")
    return p


def drc() -> dict:
    report = FAB / "drc.json"
    run("kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "-o", str(report), str(PCB))
    d = json.loads(report.read_text())
    run("kicad-cli", "pcb", "drc", "--severity-all", "-o", str(FAB / "drc-report.txt"), str(PCB))
    report.unlink()
    errors = [v for v in d["violations"] if v["severity"] == "error"]
    warnings = [v for v in d["violations"] if v["severity"] != "error"]
    unconnected = d["unconnected_items"]
    print(f"DRC: {len(errors)} errors, {len(warnings)} warnings, {len(unconnected)} unconnected")
    if errors or warnings or unconnected:
        for v in errors + warnings + unconnected:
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
    with zipfile.ZipFile(FAB / "amonavision-phat-gerbers.zip", "w", zipfile.ZIP_DEFLATED) as z:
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
    generate.build().Save(str(PCB))
    generate.fill_zones(PCB)
    drc()
    files = gerbers()
    bom_and_cpl()
    pictures()
    print("fab/:", ", ".join(sorted(p.name for p in FAB.iterdir())))
    print("gerbers:", ", ".join(files))
