"""PDF text-layer and RapidOCR extraction for uploaded bills."""
from __future__ import annotations

import hashlib
import io
import sys
from typing import Any

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = 40_000_000

MIME_EXT = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpg",
}

_ocr_engine: Any = None


def sniff_mime(raw: bytes) -> str | None:
    """Detect supported file types from magic bytes (ignores filename extension)."""
    if raw.startswith(b"%PDF-"):
        return "application/pdf"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def sha256_hex(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr import RapidOCR
        _ocr_engine = RapidOCR()
    return _ocr_engine


def _run_rapidocr(img: Image.Image, page_num: int) -> list[dict[str, Any]]:
    engine = _get_ocr()
    rgb = img.convert("RGB")
    res = engine(np.array(rgb))
    tokens: list[dict[str, Any]] = []

    if res is None:
        return tokens

    # RapidOCR >= 3.x returns a RapidOCROutput object with .boxes, .txts, .scores
    if hasattr(res, "txts") and hasattr(res, "scores"):
        txts = res.txts or []
        scores = res.scores or []
        boxes = getattr(res, "boxes", None)
        for idx, text in enumerate(txts):
            clean = str(text).strip()
            if not clean:
                continue
            score = float(scores[idx]) if idx < len(scores) else 0.0
            bbox = boxes[idx].tolist() if boxes is not None and idx < len(boxes) and hasattr(boxes[idx], "tolist") else (
                boxes[idx] if boxes is not None and idx < len(boxes) else None
            )
            tokens.append({"page": page_num, "text": clean, "score": round(score, 4), "bbox": bbox, "source": "ocr"})
        return tokens

    # Legacy tuple/list fallback: ([(bbox, text, score), ...], elapse) or [(bbox, text, score), ...]
    items = res[0] if isinstance(res, tuple) else res
    if isinstance(items, list):
        for item in items:
            if len(item) >= 3:
                bbox, text, score = item[0], item[1], item[2]
                clean = str(text).strip()
                if clean:
                    tokens.append({
                        "page": page_num,
                        "text": clean,
                        "score": round(float(score), 4),
                        "bbox": bbox.tolist() if hasattr(bbox, "tolist") else bbox,
                        "source": "ocr",
                    })
    return tokens


def extract_tokens(raw: bytes, mime_type: str, max_pages: int = 10) -> tuple[list[dict[str, Any]], str, int]:
    """Extract text tokens from a PDF or image. Returns (tokens, method, page_count)."""
    if mime_type in ("image/png", "image/jpeg"):
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            tokens = _run_rapidocr(img, page_num=1)
        return tokens, "ocr", 1

    if mime_type != "application/pdf":
        raise ValueError(f"Unsupported mime type: {mime_type}")

    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(raw)
    try:
        page_count = len(doc)
        if page_count == 0:
            raise ValueError("PDF has no pages")
        if page_count > max_pages:
            raise ValueError(f"PDF has {page_count} pages (limit {max_pages})")

        tokens: list[dict[str, Any]] = []
        used_text = False
        used_ocr = False

        for i in range(page_count):
            page = doc[i]
            textpage = page.get_textpage()
            raw_text = textpage.get_text_range() or ""
            stripped = raw_text.strip()
            if len(stripped) >= 30:
                used_text = True
                for line in stripped.splitlines():
                    clean = line.strip()
                    if clean:
                        tokens.append({"page": i + 1, "text": clean, "score": 1.0, "bbox": None, "source": "text_layer"})
            else:
                used_ocr = True
                bitmap = page.render(scale=200 / 72)
                pil_img = bitmap.to_pil()
                tokens.extend(_run_rapidocr(pil_img, page_num=i + 1))

        if used_text and used_ocr:
            method = "mixed"
        elif used_ocr:
            method = "ocr"
        else:
            method = "text_layer"
        return tokens, method, page_count
    finally:
        doc.close()


def group_lines(tokens: list[dict[str, Any]], y_tol: float = 12.0) -> list[str]:
    """Group tokens into reading-order lines by page and vertical overlap."""
    if not tokens:
        return []

    by_page: dict[int, list[dict[str, Any]]] = {}
    for tok in tokens:
        by_page.setdefault(int(tok.get("page", 1)), []).append(tok)

    lines: list[str] = []
    for page_num in sorted(by_page):
        page_toks = by_page[page_num]
        if all(t.get("source") == "text_layer" and t.get("bbox") is None for t in page_toks):
            lines.extend(t["text"] for t in page_toks if t.get("text"))
            continue

        positioned: list[tuple[float, float, str]] = []
        fallback: list[str] = []
        for t in page_toks:
            bbox = t.get("bbox")
            if isinstance(bbox, list) and len(bbox) >= 4 and isinstance(bbox[0], (list, tuple)):
                ys = [pt[1] for pt in bbox]
                xs = [pt[0] for pt in bbox]
                positioned.append((sum(ys) / len(ys), min(xs), t["text"]))
            else:
                fallback.append(t["text"])

        positioned.sort(key=lambda item: (item[0], item[1]))
        current_row: list[tuple[float, float, str]] = []
        for item in positioned:
            if not current_row or abs(item[0] - current_row[0][0]) <= y_tol:
                current_row.append(item)
            else:
                current_row.sort(key=lambda r: r[1])
                lines.append(" ".join(r[2] for r in current_row))
                current_row = [item]
        if current_row:
            current_row.sort(key=lambda r: r[1])
            lines.append(" ".join(r[2] for r in current_row))
        lines.extend(fallback)

    return lines


def render_page_png(raw: bytes, mime_type: str, page_num: int = 1) -> bytes:
    """Render a PDF page or image as PNG bytes for the review viewer."""
    if mime_type in ("image/png", "image/jpeg"):
        with Image.open(io.BytesIO(raw)) as img:
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="PNG")
            return buf.getvalue()

    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(raw)
    try:
        if page_num < 1 or page_num > len(doc):
            raise ValueError(f"Page {page_num} out of range (1..{len(doc)})")
        bitmap = doc[page_num - 1].render(scale=150 / 72)
        pil_img = bitmap.to_pil()
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        return buf.getvalue()
    finally:
        doc.close()


if __name__ == "__main__":
    if "--warmup" in sys.argv:
        _get_ocr()
        print("RapidOCR models warmed up.")
