"""Generate 5 dummy invoice PDFs in data_gen/ocr/ for testing text-layer and RapidOCR extraction."""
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

    print(f"Generated 5 dummy invoice PDFs in {OUT_DIR}")


if __name__ == "__main__":
    main()
