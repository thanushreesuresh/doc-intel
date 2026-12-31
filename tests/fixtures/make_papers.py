"""Regenerate invented papers. Physical page 4 has printed label 2."""
from pathlib import Path
from io import BytesIO
from PIL import Image, ImageDraw
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader

ROOT = Path(__file__).parent


def trial():
    pdf = Canvas(str(ROOT / "trial.pdf"), invariant=1)
    for title, detail in [
        ("Trial protocol", "Latency study using a synthetic workload."),
        ("Methods", "Two groups completed a week 8 assessment."),
    ]:
        pdf.drawString(60, 750, title)
        pdf.drawString(60, 720, detail)
        pdf.showPage()
    image = Image.new("RGB", (1000, 180), "white")
    ImageDraw.Draw(image).text((35, 50), "Scanned note: both groups used identical clocks.", fill="black", font_size=32)
    buf = BytesIO()
    image.save(buf, format="PNG")
    pdf.drawImage(ImageReader(buf), 60, 600, width=480, height=86)
    pdf.showPage()
    from reportlab.platypus import Table, TableStyle
    table = Table([["Group", "Visit", "Median latency (ms)"], ["Group A", "Week 8", "140"], ["Group B", "Week 8", "120"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black")]))
    table.wrapOn(pdf, 500, 700)
    table.drawOn(pdf, 60, 620)
    pdf.drawString(60, 740, "Results")
    pdf.drawString(290, 40, "2")
    pdf.save()


def comparison():
    pdf = Canvas(str(ROOT / "comparison.pdf"), invariant=1)
    pdf.drawString(40, 745, "Replication")
    pdf.drawString(40, 720, "A second team studied Group B.")
    pdf.drawString(320, 745, "Findings")
    pdf.drawString(320, 720, "Week 8 median latency was 175 ms.")
    pdf.save()


if __name__ == "__main__":
    trial()
    comparison()
