"""Smoke test for real Docling and OCR document/image extraction.

Generates real, valid test assets and runs actual Docling + OCR models:
1. A real PNG poster image with drawn text (testing actual OCR extraction).
2. A real valid PDF document with text (testing Docling PDF parsing).
"""

from pathlib import Path
import tempfile
from PIL import Image, ImageDraw

from hackathon_tracker.ingestion.extractors.docling_extractor import DoclingDocumentExtractor


def create_test_image(path: Path) -> None:
    # 400x200 RGB image with white background and black text
    img = Image.new("RGB", (500, 250), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    lines = [
        "Global AI Hackathon 2026",
        "Registration Deadline: 2026-12-15",
        "Event Dates: 2026-12-20 to 2026-12-22",
        "Mode: Online",
        "Prizes: $50,000",
        "Team Size: 2 to 4 members",
    ]
    y = 20
    for line in lines:
        draw.text((20, y), line, fill=(0, 0, 0))
        y += 35
    img.save(path, format="PNG")


def create_test_pdf(path: Path) -> None:
    # Minimal standard conforming PDF 1.4 with text content
    pdf_content = (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        b"4 0 obj\n<< /Length 170 >>\nstream\n"
        b"BT\n"
        b"/F1 16 Tf\n"
        b"50 720 Td\n(CyberDefend Hackathon 2026) Tj\n"
        b"0 -30 Td\n(Registration Deadline: 2026-11-25) Tj\n"
        b"0 -30 Td\n(Event Dates: 2026-12-01 to 2026-12-03) Tj\n"
        b"0 -30 Td\n(Mode: In-Person in San Francisco) Tj\n"
        b"0 -30 Td\n(Prizes: $100,000) Tj\n"
        b"ET\n"
        b"endstream\nendobj\n"
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
        b"xref\n0 6\n"
        b"0000000000 65535 f \n"
        b"0000000009 00000 n \n"
        b"0000000058 00000 n \n"
        b"0000000115 00000 n \n"
        b"0000000228 00000 n \n"
        b"0000000449 00000 n \n"
        b"trailer\n<< /Size 6 /Root 1 0 R >>\n"
        b"startxref\n525\n%%EOF\n"
    )
    path.write_bytes(pdf_content)


def main():
    extractor = DoclingDocumentExtractor(use_ocr=True)
    print(f"Docling available in environment: {extractor.is_docling_available}")
    assert extractor.is_docling_available, "Docling must be installed for live verification!"

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        img_file = tmp_path / "test_poster.png"
        pdf_file = tmp_path / "test_document.pdf"

        create_test_image(img_file)
        create_test_pdf(pdf_file)

        print("\n--- 1. Testing Real PDF Parsing via Docling ---")
        pdf_extracted, pdf_conf, pdf_raw = extractor.extract_from_file(
            pdf_file,
            source_url="https://example.com/test_document.pdf",
        )
        print("PDF Extracted Title:", pdf_extracted.title)
        print("PDF Extracted Mode:", pdf_extracted.mode_str)
        print("PDF Extracted Prize Pool:", pdf_extracted.prize_pool_str)
        print("PDF Confidence Score:", pdf_conf)
        print("PDF Raw Text Length:", len(pdf_raw))
        print("PDF Raw Text Preview:", repr(pdf_raw[:120]))

        assert pdf_extracted.title is not None, "PDF title extraction failed"
        assert len(pdf_raw) > 0, "PDF raw text is empty"

        print("\n--- 2. Testing Real Image OCR via Docling ---")
        img_extracted, img_conf, img_raw = extractor.extract_from_file(
            img_file,
            source_url="https://example.com/test_poster.png",
        )
        print("Image Extracted Title:", img_extracted.title)
        print("Image Extracted Mode:", img_extracted.mode_str)
        print("Image Extracted Prize Pool:", img_extracted.prize_pool_str)
        print("Image Confidence Score:", img_conf)
        print("Image Raw Text Length:", len(img_raw))
        print("Image Raw Text Preview:", repr(img_raw[:120]))

        assert len(img_raw) > 0, "Image OCR returned empty text"

        print("\n[SUCCESS] Real PDF and Image OCR tests completed successfully!")


if __name__ == "__main__":
    main()
