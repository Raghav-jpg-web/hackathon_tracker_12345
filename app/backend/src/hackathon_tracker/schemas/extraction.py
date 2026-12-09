"""Pydantic schemas for ExtractionRecord."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from hackathon_tracker.database.models.enums import ExtractionMethod
from hackathon_tracker.schemas.common import AppBaseModel, UUIDType


class ExtractionRecordResponse(AppBaseModel):
    id: UUIDType
    asset_id: Optional[UUIDType] = None
    hackathon_id: UUIDType
    extraction_method: ExtractionMethod
    extracted_data: dict
    confidence_score: Optional[float] = None
    had_conflicts: bool = False
    conflict_details: Optional[dict] = None
    processing_time_ms: Optional[int] = None
    error_message: Optional[str] = None
    created_at: datetime
