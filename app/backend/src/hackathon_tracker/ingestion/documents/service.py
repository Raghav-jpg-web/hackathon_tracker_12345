"""Document processing service.

Orchestrates document/image asset retrieval, safe file validation, Docling/OCR extraction,
duplicate asset detection, conflict detection against existing verified hackathon records,
and audit record persistence.

Decoupled from FastAPI request cycles for execution by background workers.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Dict, Optional, Tuple
import uuid

from sqlalchemy.orm import Session

from hackathon_tracker.database.models.enums import (
    AssetProcessingStatus,
    AssetType,
    ExtractionMethod,
    VerificationStatus,
)
from hackathon_tracker.database.models.extraction import ExtractionRecord
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.source import HackathonAsset
from hackathon_tracker.ingestion.documents.security import (
    compute_sha256,
    safe_fetch_asset,
    validate_file_signature,
    DEFAULT_MAX_FILE_SIZE_BYTES,
    FileTooLargeError,
    InvalidFileSignatureError,
    SSRFProtectionError,
)
from hackathon_tracker.ingestion.extractors.docling_extractor import DoclingDocumentExtractor
from hackathon_tracker.ingestion.models import ExtractedHackathon, NormalizedHackathon
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer

logger = logging.getLogger(__name__)


class DocumentProcessingService:
    """Service orchestrating asset processing, Docling extraction, and conflict tracking."""

    def __init__(
        self,
        extractor: Optional[DoclingDocumentExtractor] = None,
        max_file_size_bytes: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    ):
        self.extractor = extractor or DoclingDocumentExtractor()
        self.normalizer = Normalizer()
        self.max_file_size_bytes = max_file_size_bytes

    def process_asset(
        self,
        db: Session,
        asset_id: uuid.UUID,
    ) -> ExtractionRecord:
        """Processes an existing HackathonAsset in the database."""
        asset = db.query(HackathonAsset).filter_by(id=asset_id).first()
        if not asset:
            raise ValueError(f"HackathonAsset with ID {asset_id} not found.")

        hackathon = db.query(Hackathon).filter_by(id=asset.hackathon_id).first()
        if not hackathon:
            raise ValueError(f"Parent Hackathon with ID {asset.hackathon_id} not found.")

        # Check if asset was already processed (avoid duplicate processing)
        if asset.is_processed and asset.processing_status == AssetProcessingStatus.COMPLETED.value:
            existing_record = (
                db.query(ExtractionRecord)
                .filter_by(asset_id=asset.id)
                .order_by(ExtractionRecord.created_at.desc())
                .first()
            )
            if existing_record:
                logger.info("Asset %s was already processed. Skipping re-processing.", asset.id)
                return existing_record

        asset.processing_status = AssetProcessingStatus.PROCESSING.value
        db.commit()

        start_time = time.perf_counter()
        temp_file_path: Optional[Path] = None

        try:
            # 1. Fetch or load content
            content: bytes
            mime_type: str
            file_hash: str

            if asset.storage_path and os.path.exists(asset.storage_path):
                with open(asset.storage_path, "rb") as f:
                    content = f.read()
                if len(content) > self.max_file_size_bytes:
                    raise FileTooLargeError(f"Local asset exceeds size limit ({len(content)} bytes).")
                mime_type = validate_file_signature(content)
                file_hash = compute_sha256(content)
            elif asset.source_url:
                # Safely download over HTTP with SSRF protection
                import asyncio
                content, mime_type, file_hash = asyncio.run(
                    safe_fetch_asset(asset.source_url, max_size_bytes=self.max_file_size_bytes)
                )
            else:
                raise ValueError("Asset has neither storage_path nor source_url.")

            # 2. Check for duplicate unchanged asset by hash
            existing_asset_with_same_hash = (
                db.query(HackathonAsset)
                .filter(
                    HackathonAsset.hackathon_id == hackathon.id,
                    HackathonAsset.is_processed.is_(True),
                    HackathonAsset.id != asset.id,
                )
                .all()
            )
            for prev_asset in existing_asset_with_same_hash:
                meta = prev_asset.asset_metadata or {}
                if meta.get("sha256_hash") == file_hash:
                    logger.info("Identical unchanged asset content hash (%s) detected. Skipping duplicate.", file_hash)
                    asset.is_processed = True
                    asset.processing_status = AssetProcessingStatus.SKIPPED.value
                    asset.file_size_bytes = len(content)
                    asset.mime_type = mime_type
                    asset.asset_metadata = {**(asset.asset_metadata or {}), "sha256_hash": file_hash, "skipped_reason": "duplicate_hash"}
                    db.commit()

                    rec = ExtractionRecord(
                        asset_id=asset.id,
                        hackathon_id=hackathon.id,
                        extraction_method=ExtractionMethod.DOCLING.value,
                        extracted_data={"status": "skipped", "reason": "duplicate_unchanged_asset"},
                        confidence_score=1.0,
                        had_conflicts=False,
                        processing_time_ms=int((time.perf_counter() - start_time) * 1000),
                    )
                    db.add(rec)
                    db.commit()
                    return rec

            # 3. Save to safe temporary file for Docling/OCR extraction
            suffix = ".pdf" if mime_type == "application/pdf" else ".png"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(content)
                temp_file_path = Path(tmp.name)

            # 4. Perform extraction
            extracted, confidence, _ = self.extractor.extract_from_file(
                temp_file_path,
                source_url=asset.source_url or "",
                source_name=f"Asset:{asset.id}",
            )

            # 5. Normalize and Detect Conflicts
            normalized = self.normalizer.normalize(extracted)
            had_conflicts, conflict_details = self._detect_conflicts(hackathon, normalized)

            # 6. Safe field enrichment (only enrich non-conflicting missing fields)
            self._enrich_hackathon_fields(hackathon, normalized, had_conflicts)

            elapsed_ms = int((time.perf_counter() - start_time) * 1000)

            # 7. Update Asset Status & Metadata
            asset.is_processed = True
            asset.processing_status = AssetProcessingStatus.COMPLETED.value
            asset.mime_type = mime_type
            asset.file_size_bytes = len(content)
            asset.asset_metadata = {
                **(asset.asset_metadata or {}),
                "sha256_hash": file_hash,
                "confidence_score": confidence,
            }

            # 8. Record Extraction Audit Receipt
            extraction_record = ExtractionRecord(
                asset_id=asset.id,
                hackathon_id=hackathon.id,
                extraction_method=ExtractionMethod.DOCLING.value,
                extracted_data=extracted.model_dump(mode="json"),
                confidence_score=confidence,
                had_conflicts=had_conflicts,
                conflict_details=conflict_details if had_conflicts else None,
                processing_time_ms=elapsed_ms,
            )
            db.add(extraction_record)
            db.commit()

            return extraction_record

        except Exception as err:
            logger.error("Failed processing asset %s: %s", asset.id, err)
            asset.processing_status = AssetProcessingStatus.FAILED.value
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            rec = ExtractionRecord(
                asset_id=asset.id,
                hackathon_id=hackathon.id,
                extraction_method=ExtractionMethod.DOCLING.value,
                extracted_data={},
                confidence_score=0.0,
                had_conflicts=False,
                error_message=str(err),
                processing_time_ms=elapsed_ms,
            )
            db.add(rec)
            db.commit()
            raise
        finally:
            # Clean up safe temporary file
            if temp_file_path and temp_file_path.exists():
                try:
                    temp_file_path.unlink()
                except OSError:
                    pass

    def _detect_conflicts(
        self,
        hackathon: Hackathon,
        extracted: NormalizedHackathon,
    ) -> Tuple[bool, Dict[str, Any]]:
        """Compares extracted fields against existing hackathon data.

        Returns:
            Tuple[bool, Dict[str, Any]]: (had_conflicts, conflict_details)
        """
        conflicts: Dict[str, Any] = {}

        # 1. Registration Deadline Conflict
        if (
            hackathon.registration_deadline
            and extracted.registration_deadline
            and hackathon.registration_deadline != extracted.registration_deadline
        ):
            conflicts["registration_deadline"] = {
                "existing": hackathon.registration_deadline.isoformat(),
                "extracted": extracted.registration_deadline.isoformat(),
            }

        # 2. Event Start Date Conflict
        if (
            hackathon.event_starts_at
            and extracted.event_starts_at
            and hackathon.event_starts_at != extracted.event_starts_at
        ):
            conflicts["event_starts_at"] = {
                "existing": hackathon.event_starts_at.isoformat(),
                "extracted": extracted.event_starts_at.isoformat(),
            }

        # 3. Participation Mode Conflict (only if existing is known and differs)
        if (
            hackathon.participation_mode
            and hackathon.participation_mode.value != "unknown"
            and extracted.participation_mode
            and extracted.participation_mode.value != "unknown"
            and hackathon.participation_mode != extracted.participation_mode
        ):
            conflicts["participation_mode"] = {
                "existing": hackathon.participation_mode.value,
                "extracted": extracted.participation_mode.value,
            }

        # 4. Major Prize Pool Conflict
        if (
            hackathon.prize_value_usd
            and extracted.prize_value_usd
            and abs(hackathon.prize_value_usd - extracted.prize_value_usd) > 100.0
        ):
            conflicts["prize_value_usd"] = {
                "existing": hackathon.prize_value_usd,
                "extracted": extracted.prize_value_usd,
            }

        had_conflicts = bool(conflicts)
        if had_conflicts:
            hackathon.verification_status = VerificationStatus.CONFLICTED

        return had_conflicts, conflicts

    def _enrich_hackathon_fields(
        self,
        hackathon: Hackathon,
        extracted: NormalizedHackathon,
        had_conflicts: bool,
    ) -> None:
        """Safely enriches missing fields without overwriting verified conflicting data."""
        if not hackathon.description and extracted.description:
            hackathon.description = extracted.description

        if not hackathon.eligibility_text and extracted.eligibility_text:
            hackathon.eligibility_text = extracted.eligibility_text

        if not hackathon.min_team_size and extracted.min_team_size:
            hackathon.min_team_size = extracted.min_team_size

        if not hackathon.max_team_size and extracted.max_team_size:
            hackathon.max_team_size = extracted.max_team_size

        if not hackathon.prize_pool_raw and extracted.prize_pool_raw:
            hackathon.prize_pool_raw = extracted.prize_pool_raw

        if not hackathon.prize_currency and extracted.prize_currency:
            hackathon.prize_currency = extracted.prize_currency

        if not hackathon.prize_amount_inr and extracted.prize_amount_inr:
            hackathon.prize_amount_inr = extracted.prize_amount_inr
            if extracted.prize_usd_is_estimated:
                hackathon.prize_usd_is_estimated = True

        if not hackathon.prize_value_usd and extracted.prize_value_usd:
            hackathon.prize_value_usd = extracted.prize_value_usd
            hackathon.prize_usd_is_estimated = bool(extracted.prize_usd_is_estimated)

        if not hackathon.prize_description and extracted.prize_description:
            hackathon.prize_description = extracted.prize_description

        if not hackathon.prize_breakdown and extracted.prize_breakdown:
            hackathon.prize_breakdown = extracted.prize_breakdown

        if hackathon.has_prizes is None and extracted.has_prizes is not None:
            hackathon.has_prizes = extracted.has_prizes

        if not hackathon.city and extracted.city:
            hackathon.city = extracted.city

        if not hackathon.state_or_province and extracted.state_or_province:
            hackathon.state_or_province = extracted.state_or_province

        if (not hackathon.india_relevance_category or hackathon.india_relevance_category == "UNKNOWN") and extracted.india_relevance_category != "UNKNOWN":
            hackathon.india_relevance_category = extracted.india_relevance_category
            hackathon.is_india_based = bool(extracted.is_india_based)
            hackathon.is_india_accessible = bool(extracted.is_india_accessible)
            if not hackathon.geo_confidence and extracted.geo_confidence:
                hackathon.geo_confidence = extracted.geo_confidence
            if not hackathon.geo_evidence and extracted.geo_evidence:
                hackathon.geo_evidence = extracted.geo_evidence

        # Enrich dates ONLY if not in conflict and existing was None
        if not hackathon.registration_deadline and extracted.registration_deadline:
            hackathon.registration_deadline = extracted.registration_deadline
            hackathon.is_timezone_known = extracted.is_timezone_known

        if not hackathon.event_starts_at and extracted.event_starts_at:
            hackathon.event_starts_at = extracted.event_starts_at

        if not hackathon.event_ends_at and extracted.event_ends_at:
            hackathon.event_ends_at = extracted.event_ends_at

        # Enrich raw_dates provenance
        if extracted.original_dates:
            hackathon.raw_dates = {**(hackathon.raw_dates or {}), **extracted.original_dates}
