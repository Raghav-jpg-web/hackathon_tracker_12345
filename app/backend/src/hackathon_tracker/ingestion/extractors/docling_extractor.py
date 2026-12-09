"""Docling and OCR document/image extractor.

Extracts structured hackathon information from PDFs, scanned documents, posters,
and images. Converts document text into structured fields:
- Title
- Registration deadline
- Event dates
- Location and participation mode
- Eligibility and team sizes
- Prizes and registration URL

Uses Docling (IBM Document Converter) when available, with OCR support for images
and scanned PDFs.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
import uuid

from hackathon_tracker.database.models.enums import ExtractionMethod, ParticipationMode
from hackathon_tracker.ingestion.models import ExtractedHackathon, NormalizedHackathon
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer

logger = logging.getLogger(__name__)


class DoclingDocumentExtractor:
    """Extracts structured hackathon fields from documents (PDF) and images (PNG, JPEG, WEBP)."""

    def __init__(self, use_ocr: bool = True):
        self.use_ocr = use_ocr
        self._normalizer = Normalizer()
        self._docling_available = self._check_docling_available()

    @staticmethod
    def _check_docling_available() -> bool:
        """Checks if docling package is installed and importable."""
        try:
            import docling
            return True
        except ImportError:
            return False

    @property
    def is_docling_available(self) -> bool:
        return self._docling_available

    def extract_from_file(
        self,
        file_path: Union[str, Path],
        source_url: str = "",
        external_id: Optional[str] = None,
        source_name: str = "DoclingDocumentExtractor",
    ) -> Tuple[ExtractedHackathon, float, str]:
        """Extracts hackathon information from a local document or image file.

        Returns:
            Tuple[ExtractedHackathon, float, str]:
                (extracted_data, confidence_score, raw_extracted_text)
        """
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Document file not found at '{path}'.")

        raw_text = self._convert_to_markdown_or_text(path)
        extracted, confidence = self._parse_document_text(
            text=raw_text,
            source_url=source_url or f"file:///{path.name}",
            external_id=external_id,
            source_name=source_name,
        )
        return extracted, confidence, raw_text

    def _convert_to_markdown_or_text(self, file_path: Path) -> str:
        """Converts document to text using Docling if available, falling back to lightweight readers."""
        suffix = file_path.suffix.lower()

        # 1. Use Docling when installed
        if self._docling_available:
            try:
                from docling.document_converter import DocumentConverter, PdfFormatOption
                from docling.datamodel.pipeline_options import PdfPipelineOptions

                pipeline_options = PdfPipelineOptions()
                pipeline_options.do_ocr = self.use_ocr

                converter = DocumentConverter(
                    format_options={
                        "pdf": PdfFormatOption(pipeline_options=pipeline_options)
                    }
                )
                conv_res = converter.convert(str(file_path))
                doc = conv_res.document
                markdown_text = doc.export_to_markdown()
                if markdown_text and markdown_text.strip():
                    return markdown_text.strip()
            except Exception as err:
                logger.warning("Docling conversion failed on %s: %s. Attempting fallback.", file_path, err)

        # 2. For image formats (PNG, JPG, JPEG, WEBP), run direct OCR
        if suffix in (".png", ".jpg", ".jpeg", ".webp") and self.use_ocr:
            try:
                from rapidocr import RapidOCR
                import numpy as np
                from PIL import Image

                ocr = RapidOCR()
                with Image.open(file_path) as img:
                    img_arr = np.array(img.convert("RGB"))
                res = ocr(img_arr)
                if hasattr(res, "txts") and res.txts:
                    return "\n".join(res.txts).strip()
                elif hasattr(res, "to_markdown"):
                    return res.to_markdown().strip()
            except Exception as err:
                logger.warning("OCR image extraction failed on %s: %s", file_path, err)

        # 3. Lightweight PDF fallback via pypdfium2 if available
        if suffix == ".pdf":
            try:
                import pypdfium2 as pdfium
                pdf = pdfium.PdfDocument(str(file_path))
                try:
                    pages_text = []
                    for page in pdf:
                        textpage = page.get_textpage()
                        pages_text.append(textpage.get_text_range())
                    combined = "\n".join(pages_text).strip()
                    if combined:
                        return combined
                finally:
                    pdf.close()
            except Exception as err:
                logger.debug("pypdfium2 fallback error: %s", err)

        # 4. Read plain text or utf-8 decodable files
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read().strip()
                if len(content) > 10:
                    return content
        except Exception:
            pass

        return ""

    def _parse_document_text(
        self,
        text: str,
        source_url: str,
        external_id: Optional[str] = None,
        source_name: str = "DoclingDocumentExtractor",
    ) -> Tuple[ExtractedHackathon, float]:
        """Parses raw text/markdown into structured ExtractedHackathon fields."""
        if not text or not text.strip():
            return (
                ExtractedHackathon(
                    source_name=source_name,
                    source_url=source_url,
                    external_id=external_id,
                ),
                0.0,
            )

        lines = [line.strip() for line in text.splitlines() if line.strip()]

        # 1. Title Extraction
        title = None
        for line in lines[:10]:
            clean_l = re.sub(r"^[#*\s-]+", "", line).strip()
            # Look for line indicating hackathon title
            if any(term in clean_l.lower() for term in ["hackathon", "challenge", "jam", "sprint", "bounty"]):
                title = clean_l
                break
        if not title and lines:
            title = re.sub(r"^[#*\s-]+", "", lines[0]).strip()

        # 2. Registration Deadline
        deadline_str = None
        dl_match = re.search(
            r"(?:registration\s+deadline|deadline|register\s+by|submissions?\s+close)\s*[:\-]?\s*([A-Za-z0-9,:\s\-\+/]+?)(?:\.|\n|$)",
            text,
            re.IGNORECASE,
        )
        if dl_match:
            candidate = dl_match.group(1).strip()
            if len(candidate) < 60:
                deadline_str = candidate

        # 3. Start Date & End Date
        start_str = None
        end_str = None
        dates_match = re.search(
            r"(?:dates?|event\s+dates?|when)\s*[:\-]?\s*([A-Za-z0-9,\s]+)\s*(?:-|to|until)\s*([A-Za-z0-9,\s]+?)(?:\.|\n|$)",
            text,
            re.IGNORECASE,
        )
        if dates_match:
            start_str = dates_match.group(1).strip()
            end_str = dates_match.group(2).strip()
        else:
            start_m = re.search(r"(?:starts?|starts\s+at)\s*[:\-]?\s*([A-Za-z0-9,:\s\-\+/]+?)(?:\.|\n|$)", text, re.IGNORECASE)
            if start_m:
                start_str = start_m.group(1).strip()

        # 4. Mode & Location
        mode_str = None
        city_str = None
        country_str = None
        lower_text = text.lower()
        if "online" in lower_text or "virtual" in lower_text or "remote" in lower_text:
            mode_str = "online"
        elif "in-person" in lower_text or "in person" in lower_text or "offline" in lower_text or "on-site" in lower_text:
            mode_str = "offline"
        elif "hybrid" in lower_text:
            mode_str = "hybrid"

        loc_match = re.search(r"(?:venue|location|where)\s*[:\-]?\s*([^\n\r\.]+?)(?:\.|\n|$)", text, re.IGNORECASE)
        if loc_match:
            loc_val = loc_match.group(1).strip()
            # Strip parenthetical notes like (In-Person) or (Online)
            loc_clean = re.sub(r"\([^\)]*\)", "", loc_val).strip()
            if loc_clean.lower() in ("online", "virtual", "remote"):
                mode_str = "online"
            else:
                parts = [p.strip() for p in loc_clean.split(",") if p.strip()]
                if len(parts) >= 2:
                    city_str = parts[0]
                    country_str = parts[-1]
                elif parts:
                    city_str = parts[0]

        # 5. Team Size
        min_team = None
        max_team = None
        team_match = re.search(
            r"(?:team\s+size|teams?)\s*[:\-]?\s*(?:(?:of|up to|maximum)?\s*(\d+))(?:\s*(?:to|-)\s*(\d+))?",
            text,
            re.IGNORECASE,
        )
        if team_match:
            t1 = int(team_match.group(1)) if team_match.group(1) else None
            t2 = int(team_match.group(2)) if team_match.group(2) else None
            if t1 and t2:
                min_team = min(t1, t2)
                max_team = max(t1, t2)
            elif t1:
                max_team = t1
                min_team = 1

        # 6. Prizes
        prize_pool_str = None
        prize_match = re.search(
            r"(?:prizes?|prize\s+pool|cash\s+prizes?|total\s+prizes?|awards?)\s*[:\-]?\s*(\$?\s*[\d,]+(?:\s*[kK])?(?:\s*USD|\s*INR|\s*EUR)?(?:\s*in\s+prizes)?)",
            text,
            re.IGNORECASE,
        )
        if prize_match:
            prize_pool_str = prize_match.group(1).strip()

        # 7. Registration URL
        reg_url = None
        url_match = re.search(r"(?:register\s+(?:here|at)|website|link)\s*[:\-]?\s*(https?://[^\s\)]+)", text, re.IGNORECASE)
        if url_match:
            reg_url = url_match.group(1).strip()

        # 8. Eligibility Text
        eligibility_text = None
        elig_match = re.search(
            r"(?:eligibility|who\s+can\s+apply|requirements?)\s*[:\-]?\s*([^\n\r]+)",
            text,
            re.IGNORECASE,
        )
        if elig_match:
            eligibility_text = elig_match.group(1).strip()

        # 9. Confidence Calculation
        score_points = 0.0
        if title:
            score_points += 0.3
        if deadline_str or start_str:
            score_points += 0.25
        if mode_str:
            score_points += 0.15
        if prize_pool_str:
            score_points += 0.15
        if reg_url:
            score_points += 0.15

        confidence = round(min(1.0, score_points), 2)

        extracted = ExtractedHackathon(
            source_name=source_name,
            source_url=source_url,
            external_id=external_id,
            title=title,
            description=text[:500] if len(text) > 20 else None,
            registration_url=reg_url,
            event_url=reg_url or source_url,
            registration_deadline_str=deadline_str,
            start_date_str=start_str,
            end_date_str=end_str,
            mode_str=mode_str,
            city_str=city_str,
            country_str=country_str,
            prize_pool_str=prize_pool_str,
            min_team_size=min_team,
            max_team_size=max_team,
            eligibility_text=eligibility_text,
        )

        return extracted, confidence
