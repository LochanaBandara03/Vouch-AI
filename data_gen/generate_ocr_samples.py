"""Generate 10 dummy invoice PDFs in data_gen/ocr/ for testing text-layer and RapidOCR extraction."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

OUT_DIR = Path(__file__).resolve().parent / "ocr"


def _write_text_pdf(path: Path, title: str, lines: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 790, title)
    c.setFont("Helvetica", 11)
    y = 755
    for line in lines:
        if line == "---":
            c.line(50, y + 6, 540, y + 6)
            y -= 14
            continue
        c.drawString(50, y, line)
        y -= 20
    c.save()


def _write_pages_pdf(path: Path, title: str, pages: list[list[str]]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    for lines in pages:
        c.setFont("Helvetica-Bold", 16)
        c.drawString(50, 790, title)
        c.setFont("Helvetica", 11)
        y = 755
        for line in lines:
            if line == "---":
                c.line(50, y + 6, 540, y + 6)
                y -= 14
                continue
            c.drawString(50, y, line)
            y -= 20
        c.showPage()
    c.save()


def _write_scanned_pdf(path: Path, title: str, lines: list[str], *, rotate_deg: float = 0.0, blur: float = 0.0) -> None:
    img = Image.new("RGB", (1240, 1754), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((80, 90), title, fill="black")
    y = 160
    for line in lines:
        if line != "---":
            draw.text((80, y), line, fill="black")
        y += 42
    if rotate_deg:
        img = img.rotate(rotate_deg, fillcolor="white", expand=False)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    buf.seek(0)

    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(ImageReader(buf), 0, 0, width=A4[0], height=A4[1])
    c.save()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Clean text-layer PDF (USD)
    _write_text_pdf(
        OUT_DIR / "invoice_01_text_layer_clean.pdf",
        "Apex Cloud Services Ltd",
        [
            "Tax ID: US-94-3312098",
            "Invoice No: INV-2026-0101",
            "Date: 2026-10-12",
            "Due Date: 2026-11-11",
            "PO Ref: PO00101",
            "Currency: USD",
            "---",
            "Cloud Compute Cluster 10 120.00 1200.00",
            "Managed Postgres Hosting 1 300.00 300.00",
            "---",
            "Subtotal: 1500.00",
            "Tax (10%): 150.00",
            "Total: 1650.00",
            "IBAN: DE89370400440532013000",
            "SWIFT: COBADEFFXXX",
        ],
    )

    # 2. Scanned image-only PDF (exercises RapidOCR)
    _write_scanned_pdf(
        OUT_DIR / "invoice_02_scanned_image.pdf",
        "Nordic Freight & Logistics",
        [
            "INVOICE",
            "Invoice No: INV-2026-0204",
            "Date: 2026-10-18",
            "PO Ref: PO00204",
            "Currency: USD",
            "Freight Container Shipping 2 450.00 900.00",
            "Subtotal: 900.00",
            "VAT 10%: 90.00",
            "Total: 990.00",
            "Bank Account: ACCT-88412099",
        ],
    )

    # 3. European formatting (EUR)
    _write_text_pdf(
        OUT_DIR / "invoice_03_european_eur.pdf",
        "Bavaria Precision GmbH",
        [
            "VAT Reg: DE298374651",
            "Invoice Number: RE-2026-0309",
            "Date: 2026-10-22",
            "Due Date: 2026-11-21",
            "Purchase Order: PO00309",
            "Currency: EUR",
            "---",
            "Industrial Sensor Kit 5 250,00 1.250,00",
            "---",
            "Subtotal: 1.250,00",
            "VAT 20%: 250,00",
            "Total: 1.500,00",
            "IBAN: DE89370400440532013000",
        ],
    )

    # 4. Degraded / slightly rotated scanned PDF (exercises RapidOCR on imperfect scan)
    _write_scanned_pdf(
        OUT_DIR / "invoice_04_scanned_skewed.pdf",
        "Meridian Office Equipment",
        [
            "Invoice No: INV-2026-0415",
            "Date: 2026-10-28",
            "PO Ref: PO00415",
            "Currency: GBP",
            "Ergonomic Desk Chairs 4 200.00 800.00",
            "Subtotal: 800.00",
            "VAT 20%: 160.00",
            "Total: 960.00",
        ],
        rotate_deg=1.5,
        blur=0.6,
    )

    # 5. Intentional math mismatch (triggers blocking validation check in UI)
    _write_text_pdf(
        OUT_DIR / "invoice_05_math_mismatch.pdf",
        "Summit Security Consulting",
        [
            "Invoice No: INV-2026-0520",
            "Date: 2026-11-02",
            "PO Ref: PO00520",
            "Currency: USD",
            "---",
            "Penetration Testing Engagement 1 500.00 500.00",
            "---",
            "Subtotal: 500.00",
            "Tax (10%): 50.00",
            "Total: 600.00",
        ],
    )

    # 6-10: layouts the parser was not written around (all companies and numbers are invented)

    # 6. Buyer block first, vendor named by a label lower down
    _write_text_pdf(
        OUT_DIR / "invoice_06_vendor_not_at_top.pdf",
        "TAX INVOICE",
        [
            "Original for recipient",
            "Bill To: Ceylon Retail Holdings PLC",
            "45 Galle Road, Colombo 03",
            "Supplier: Lanka Office Supplies (Pvt) Ltd",
            "TIN: 114567890",
            "Invoice No: LOS/2026/0611",
            "Date: 2026-11-05",
            "PO Number: PO00611",
            "Currency: USD",
            "---",
            "A4 Paper Cartons 20 18.50 370.00",
            "Toner Cartridges 4 65.00 260.00",
            "---",
            "Sub Total: 630.00",
            "VAT 18%: 113.40",
            "Total Amount: 743.40",
        ],
    )

    # 7. Different labels and a written-out date
    _write_text_pdf(
        OUT_DIR / "invoice_07_other_labels.pdf",
        "Harbourline Marine Services",
        [
            "Reference: HMS-7734",
            "Invoice Date: 14 November 2026",
            "Payment Due: 14 December 2026",
            "Order Number: PO00714",
            "All amounts in SGD",
            "---",
            "Hull Inspection 1 2,400.00 2,400.00",
            "Dockside Labour 16 75.00 1,200.00",
            "---",
            "Net Amount 3,600.00",
            "Sales Tax 324.00",
            "Amount Payable 3,924.00",
        ],
    )

    # 8. Table with item codes, units and a tax column
    _write_text_pdf(
        OUT_DIR / "invoice_08_extra_columns.pdf",
        "Castlegate Electrical Ltd",
        [
            "VAT No: GB123456789",
            "Invoice Number: CE-90881",
            "Date: 2026-11-09",
            "PO Ref: PO00808",
            "---",
            "Code Description Qty Unit Price VAT Amount",
            "EL-100 Circuit Breaker 32A 12 pcs £14.25 20% £171.00",
            "EL-205 Copper Cable 3 roll £88.00 20% £264.00",
            "---",
            "Subtotal £435.00",
            "VAT £87.00",
            "Total Due £522.00",
        ],
    )

    # 9. Two pages: items first, totals on page 2
    _write_pages_pdf(
        OUT_DIR / "invoice_09_two_pages.pdf",
        "Orion Data Centres Inc",
        [
            [
                "Invoice No: ODC-2026-0917",
                "Date: 2026-11-12",
                "PO Ref: PO00917",
                "Currency: USD",
                "---",
                "Rack Rental November 4 900.00 3600.00",
                "Power Usage kWh 1200 0.25 300.00",
                "Page Total 3900.00",
                "Page 1 of 2",
            ],
            [
                "Remote Hands Support 5 80.00 400.00",
                "---",
                "Subtotal: 4300.00",
                "Tax: 430.00",
                "Total: 4730.00",
                "Page 2 of 2",
            ],
        ],
    )

    # 10. Two fields on one line, currency in the total label, ambiguous date
    _write_text_pdf(
        OUT_DIR / "invoice_10_compact_header.pdf",
        "Greenfield Catering Co",
        [
            "Invoice # GC-5521    Date: 03/11/2026",
            "Your PO: PO01021    Terms: 30 days",
            "---",
            "Staff Lunch Service 60 14.00 840.00",
            "Beverage Station 2 120.00 240.00",
            "---",
            "Total before tax 1,080.00",
            "Service Tax (8%) 86.40",
            "Balance Due (USD) 1,166.40",
            "Account Number: 0098213455",
        ],
    )

    print(f"Generated 10 dummy invoice PDFs in {OUT_DIR}")


if __name__ == "__main__":
    main()
