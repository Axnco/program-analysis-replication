"""Render the exploratory E1 threshold panels from the checked batch with ReportLab."""
import csv
import hashlib
import json
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

BATCH = Path(__file__).resolve().parents[3] / "runs/review_v1/E1/scan_001"
FONTS = Path("/System/Library/Fonts")
INK, MUTED, TEAL, RUST = "#16354A", "#455F70", "#005E55", "#9B3519"
WIDTH, HEIGHT = 248, 131
DELTAS = range(8)


def read_rows():
    source = BATCH / "by_delta.csv"
    manifest = json.loads((BATCH / "manifest.json").read_text())
    if (manifest["status"] != "passed" or
            hashlib.sha256(source.read_bytes()).hexdigest() != manifest["tables_sha256"][source.name]):
        raise ValueError("E1 aggregate does not match the verified batch")
    with source.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    data = {(int(r["b"]), int(r["delta"])): r for r in rows}
    if len(rows) != 16 or set(data) != {(b, d) for b in (1, 4) for d in DELTAS}:
        raise ValueError("incomplete or duplicated E1 keys")
    if any(r["eligible"] != r["planned"] or r["eligible"] != "18" for r in rows):
        raise ValueError("the planned and eligible denominators must both equal 18")
    return data


def render():
    data = read_rows()
    for name, suffix in [("b", " Bold"), ("r", "")]:
        registerFont(TTFont(name, str(FONTS / "Supplemental" / f"Arial{suffix}.ttf")))
    output = BATCH / "thresholds.pdf"
    pdf = Canvas(str(output), pagesize=(WIDTH, HEIGHT), invariant=True)
    pdf.setTitle("E1 composition-only false positives and tolerance increments")
    pdf.setLineJoin(1)

    def text(x, y, value, face="r", size=8, color=INK, align="center"):
        pdf.setFont(face, size)
        pdf.setFillColor(HexColor(color))
        draw = {"center": pdf.drawCentredString, "left": pdf.drawString,
                "right": pdf.drawRightString}
        draw[align](x, y, str(value))

    def line(x1, y1, x2, y2, color, width):
        pdf.setStrokeColor(HexColor(color))
        pdf.setLineWidth(width)
        pdf.line(x1, y1, x2, y2)

    def observed(x, y):
        pdf.setStrokeColor(HexColor(RUST))
        pdf.setFillColor(HexColor("#FFFFFF"))
        pdf.setLineWidth(1.12)
        pdf.circle(x, y, 2.35, stroke=1, fill=1)

    text(1, 122, "Composition-only false positives", "b", 8.5, align="left")
    text(1, 111, "18 eligible quadruples per point", color=MUTED, align="left")
    line(145, 118, 158, 118, TEAL, 1.35)
    text(161, 115, "Predicted", align="left")
    observed(205, 118)
    text(211, 115, "Observed", align="left")

    def x(d):
        return 35 + 29.5*d

    for b, base in ((1, 68), (4, 26)):
        pred = [int(data[b, d]["predicted"]) for d in DELTAS]
        hits = [int(data[b, d]["hits"]) for d in DELTAS]
        if not all(0 <= n <= 12 for n in pred + hits):
            raise ValueError("counts outside y-axis range")
        text(7, base+11.8, f"B{b}", "b", 9)
        for n in (0, 6, 12):
            y = base + 2.4*n
            text(26, y-2.7, n, "r", 7.8, MUTED, "right")
            line(x(0)-3, y, x(7)+3, y, "#C6D5DA", 0.48)
        # Strict integer threshold. The new level begins at d itself.
        path = pdf.beginPath()
        path.moveTo(x(0), base + 2.4*pred[0])
        for d in range(1, 8):
            path.lineTo(x(d), base + 2.4*pred[d-1])
            if pred[d] != pred[d-1]:
                path.lineTo(x(d), base + 2.4*pred[d])
        pdf.setStrokeColor(HexColor(TEAL))
        pdf.setLineWidth(1.35)
        pdf.drawPath(path)
        for d in DELTAS:
            observed(x(d), base + 2.4*hits[d])
        first_clear = hits.index(0)
        text(x(first_clear)+5, base+5.6, f"δ = {first_clear}", "b", 8, RUST, "left")
        print(f"B{b} predicted={pred} observed={hits} first_clear={first_clear}")
    for d in DELTAS:
        text(x(d), 14, d, "r", 8, MUTED)
    center = (x(0)+x(7))/2
    text(center, 2, "Tolerance increment δ", "r", 8.5)
    pdf.save()
    print(f"{output.name} {WIDTH} x {HEIGHT} pt, sha256={hashlib.sha256(output.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    render()
