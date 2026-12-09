"""Common data structures and pipeline models for the ingestion engine.

These models represent hackathon records as they transition across the pipeline:
RawHackathon -> ExtractedHackathon -> NormalizedHackathon -> Validated -> Persisted.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field

from hackathon_tracker.database.models.enums import (
    EventStatus,
    ParticipationMode,
    RegistrationStatus,
    StageType,
    VerificationStatus,
)


class NormalizedStage(BaseModel):
    """Clean, type-safe normalized stage or deadline within a hackathon."""

    model_config = ConfigDict(extra="ignore")

    stage_type: StageType = StageType.OTHER
    name: str
    stage_order: int = 0
    is_deadline: bool = False
    raw_date_string: Optional[str] = None
    starts_at_utc: Optional[datetime] = None
    ends_at_utc: Optional[datetime] = None
    original_timezone: Optional[str] = None
    display_timezone: str = "Asia/Kolkata"
    is_timezone_known: bool = False
    confidence: Optional[float] = None
    source_name: Optional[str] = None


class RawHackathon(BaseModel):
    """Raw, un-normalized hackathon information directly from a source."""

    model_config = ConfigDict(extra="ignore")

    source_name: str
    source_url: str
    external_id: Optional[str] = None

    raw_title: Optional[str] = None
    raw_description: Optional[str] = None
    raw_organizer: Optional[str] = None
    raw_registration_url: Optional[str] = None
    raw_event_url: Optional[str] = None

    # Flexible raw containers
    raw_dates: Optional[Dict[str, Any]] = None
    raw_stages: List[Dict[str, Any]] = Field(default_factory=list)
    raw_location: Optional[Dict[str, Any] | str] = None
    raw_eligibility: Optional[Dict[str, Any] | str] = None
    raw_prizes: Optional[Dict[str, Any] | str] = None
    raw_tags: Optional[List[str]] = None

    # Full raw response payload and extra metadata for audit / extraction provenance
    metadata: Dict[str, Any] = Field(default_factory=dict)
    raw_payload: Optional[Dict[str, Any]] = None


class ExtractedHackathon(BaseModel):
    """Structured fields parsed out from raw HTML / JSON representations."""

    model_config = ConfigDict(extra="ignore")

    source_name: str
    source_url: str
    external_id: Optional[str] = None

    title: Optional[str] = None
    description: Optional[str] = None
    organizer: Optional[str] = None
    registration_url: Optional[str] = None
    event_url: Optional[str] = None

    # Extracted string dates before standard normalization
    registration_opens_at_str: Optional[str] = None
    registration_deadline_str: Optional[str] = None
    start_date_str: Optional[str] = None
    end_date_str: Optional[str] = None
    source_timezone: Optional[str] = None
    stages: List[Dict[str, Any]] = Field(default_factory=list)

    # Raw location info
    city_str: Optional[str] = None
    country_str: Optional[str] = None
    mode_str: Optional[str] = None

    # Raw prize info
    prize_pool_str: Optional[str] = None
    prize_description: Optional[str] = None

    # Eligibility & team size
    min_team_size: Optional[int] = None
    max_team_size: Optional[int] = None
    eligibility_text: Optional[str] = None

    # Tags
    themes: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)

    raw_data: Dict[str, Any] = Field(default_factory=dict)


class NormalizedHackathon(BaseModel):
    """Clean, type-safe, normalized hackathon representation ready for validation and persistence."""

    model_config = ConfigDict(extra="ignore")

    source_name: str
    source_url: str
    external_id: Optional[str] = None

    title: str
    slug: str
    description: Optional[str] = None
    organizer: Optional[str] = None
    registration_url: Optional[str] = None
    event_url: Optional[str] = None

    # UTC-normalized datetimes
    registration_opens_at: Optional[datetime] = None
    registration_deadline: Optional[datetime] = None
    event_starts_at: Optional[datetime] = None
    event_ends_at: Optional[datetime] = None

    # Timezone provenance tracking
    is_timezone_known: bool = False
    source_timezone: Optional[str] = None
    original_dates: Dict[str, Optional[str]] = Field(default_factory=dict)
    stages: List[NormalizedStage] = Field(default_factory=list)

    # Location
    country: Optional[str] = None
    location: Optional[str] = None
    city: Optional[str] = None
    state_or_province: Optional[str] = None
    india_relevance_category: str = "UNKNOWN"
    is_india_based: bool = False
    is_india_accessible: bool = False
    geo_confidence: Optional[str] = None
    geo_evidence: Optional[str] = None
    participation_mode: ParticipationMode = ParticipationMode.UNKNOWN

    # Prizes
    prize_pool_raw: Optional[str] = None
    prize_currency: Optional[str] = None
    prize_amount_inr: Optional[float] = None
    prize_value_usd: Optional[float] = None
    prize_usd_is_estimated: bool = False
    prize_breakdown: Optional[Dict[str, Any]] = None
    prize_description: Optional[str] = None
    has_prizes: Optional[bool] = None

    # Team & Eligibility
    min_team_size: Optional[int] = None
    max_team_size: Optional[int] = None
    eligibility_text: Optional[str] = None
    education_restrictions: Optional[Dict[str, Any]] = None

    # Status
    registration_status: RegistrationStatus = RegistrationStatus.UNKNOWN
    event_status: EventStatus = EventStatus.UPCOMING
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED

    # Tags
    themes: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)

    # Provenance
    raw_data: Dict[str, Any] = Field(default_factory=dict)


class ValidationStatus(str, enum.Enum):
    VALID = "valid"
    PARTIALLY_COMPLETE = "partially_complete"
    INVALID = "invalid"


class ValidationResult(BaseModel):
    """Outcome of validating a normalized hackathon record."""

    model_config = ConfigDict(extra="ignore")

    status: ValidationStatus
    data: Optional[NormalizedHackathon] = None
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)

    @property
    def is_acceptable(self) -> bool:
        """Records that are VALID or PARTIALLY_COMPLETE can be persisted."""
        return self.status in {ValidationStatus.VALID, ValidationStatus.PARTIALLY_COMPLETE}


class DeduplicationResult(BaseModel):
    """Result of searching for existing duplicates."""

    model_config = ConfigDict(extra="ignore")

    is_duplicate: bool
    existing_hackathon_id: Optional[uuid.UUID] = None
    confidence: float = 0.0
    match_strategy: str = "none"  # "external_id", "exact_url", "fuzzy_title", "none"
    is_ambiguous: bool = False
    details: Optional[str] = None


class IngestionSummary(BaseModel):
    """Structured report produced at the end of an ingestion pipeline run."""

    model_config = ConfigDict(extra="ignore")

    run_id: Optional[uuid.UUID] = None
    source_name: str
    status: str = "completed"
    records_fetched: int = 0
    records_extracted: int = 0
    records_validated: int = 0
    records_rejected: int = 0
    records_duplicate: int = 0
    records_created: int = 0
    records_updated: int = 0
    errors: List[str] = Field(default_factory=list)
