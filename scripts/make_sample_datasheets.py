"""Generate fictional sample datasheets in layouts the original 20 PDFs don't use (for testing uploads).

    python scripts/make_sample_datasheets.py samples/new_vendor_datasheets

All vendors and products are fictional and every PDF is marked as a synthetic sample.
"""
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT = "Helvetica"
for cand in ("/usr/share/fonts/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
    if Path(cand).exists():
        pdfmetrics.registerFont(TTFont("Uni", cand))
        FONT = "Uni"
        break
SS = getSampleStyleSheet()
NOTE = "SAMPLE — fictional vendor and product, generated for testing the catalog upload. Not a real datasheet."


def grid(data, header=True):
    t = Table(data, colWidths=[180, 260] if len(data[0]) == 2 else None)
    style = [("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("FONTNAME", (0, 0), (-1, -1), FONT)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dde3ea")))
    t.setStyle(TableStyle(style))
    return t


def zeta(out):
    rows = [["Parameter", "Value"],
            ["Compute", ""], ["Product Type", "Fanless Edge AI Box PC"], ["Vendor", "Zeta Systems"],
            ["AI Performance", "100 TOPS"], ["RAM", "16 GB"], ["Storage", "64 GB"],
            ["Interfaces", ""], ["LAN Ports", "2"], ["PoE", "Yes"], ["PoE Port Count", "2"], ["CAN Bus", "Yes"],
            ["USB", "4"], ["Video Decode", "4x 4K30 H.265"],
            ["Power & Environment", ""], ["Input Voltage", "9–36 V"], ["Max Power Draw", "35 W"],
            ["Operating Temperature", "-30 to 70 °C"], ["Cooling Method", "Fanless"], ["Ingress Protection", "IP65"],
            ["MTBF", "150,000 hours"], ["Status", "Active"]]
    doc = SimpleDocTemplate(str(out), pagesize=A4)
    doc.build([Paragraph("Zeta EdgeBox Z500", SS["Title"]), Paragraph(NOTE, SS["Italic"]),
               Paragraph("Rugged fanless edge AI computer for outdoor video analytics.", SS["Normal"]), Spacer(1, 10),
               grid(rows)])


def kappa(out):
    p1 = [["Model", "Kappa Vision K2"], ["Vendor", "Kappa Vision"], ["Device Category", "Embedded Computer"],
          ["Memory", "8 GB"], ["Ethernet Ports", "1"]]
    p2 = [["Power Input", "12-24 V"], ["Max Operating Temp (device)", "55 °C"], ["Min Operating Temp (device)", "0 °C"],
          ["MIPI Camera Inputs", "4"], ["Warranty", "3 years"], ["Weight", "480 g"]]
    doc = SimpleDocTemplate(str(out), pagesize=A4)
    doc.build([Paragraph("Kappa Vision K2", SS["Title"]), Paragraph(NOTE, SS["Italic"]),
               Paragraph("Compact vision controller for factory inspection.", SS["Normal"]), Spacer(1, 10),
               grid(p1, header=False), PageBreak(), grid(p2, header=False)])


def omega(out):
    lines = ["Vendor: Omega Robotics", "Product Type: Smart camera system", "AI Performance: 6 TOPS",
             "RAM: 4 GB", "Input Voltage: 12-24 V", "Max Power Draw: 9 W", "Operating Temperature: -10 to 50 °C",
             "LAN Ports: 1", "Ingress Protection: IP67", "Sensor: 5 MP global shutter"]
    doc = SimpleDocTemplate(str(out), pagesize=A4)
    doc.build([Paragraph("Omega SmartCam O1", SS["Title"]), Paragraph(NOTE, SS["Italic"]),
               Paragraph("Self-contained AI camera.", SS["Normal"]), Spacer(1, 10)]
              + [Paragraph(l, SS["Normal"]) for l in lines])


def delta_scanned(out):
    c = canvas.Canvas(str(out), pagesize=A4)  # shapes only: no text layer, like a scanned page
    c.setFillColor(colors.HexColor("#ccd5df"))
    for i in range(12):
        c.rect(60, 760 - i * 40, 470, 22, fill=1, stroke=0)
    c.save()


def main(folder):
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    zeta(out / "SAMPLE_Zeta_EdgeBox_Z500.pdf")
    kappa(out / "SAMPLE_Kappa_Vision_K2.pdf")
    omega(out / "SAMPLE_Omega_SmartCam_O1.pdf")
    delta_scanned(out / "SAMPLE_Delta_Scan_D9_scanned.pdf")
    print("wrote 4 sample datasheets to", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples/new_vendor_datasheets")
