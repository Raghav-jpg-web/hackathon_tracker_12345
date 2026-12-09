"""Pydantic schemas for Hackathon objects.

Three levels of detail:
- HackathonCreate   : what you send when creating a hackathon (input)
- HackathonUpdate   : what you send when updating (all optional)
- HackathonSummary  : compact card view (for list pages)
- HackathonResponse : full detail view (for a single hackathon page)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import Field, field_validator, model_validator

from hackathon_tracker.database.models.enums import (
    EventStatus,
    FreshnessStatus,
    IndiaRelevanceCategory,
    ParticipationMode,
    RegistrationStatus,
    StageType,
    VerificationStatus,
)
from hackathon_tracker.ingestion.timezones.ist_timezone import format_ist_iso
from hackathon_tracker.schemas.common import AppBaseModel, StrictInputModel, UUIDType
from hackathon_tracker.schemas.source import HackathonSourceResponse


class RegistrationFeeInfo(AppBaseModel):
    """Structured registration/entry fee extracted separately from prizes."""

    is_free: Optional[bool] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    raw_text: Optional[str] = None


class PrizeBreakdown(AppBaseModel):
    """Structured prize, reward, and registration fee breakdown."""

    total_prize_pool: Optional[dict[str, Any]] = None
    per_winner_prize: list[dict[str, Any]] = Field(default_factory=list)
    category_prizes: list[dict[str, Any]] = Field(default_factory=list)
    cash_rewards: list[str] = Field(default_factory=list)
    non_cash_rewards: list[str] = Field(default_factory=list)
    scholarships_or_internships: list[str] = Field(default_factory=list)
    registration_fee: Optional[RegistrationFeeInfo] = None


class HackathonCreate(StrictInputModel):
    """Fields required to create a new hackathon record.

    StrictInputModel means extra unknown fields will cause a validation error.
    """

    title: str = Field(..., min_length=1, max_length=500)
    description: Optional[str] = None
    organizer_name: Optional[str] = None
    website_url: Optional[str] = None

    # Date/time fields — all optional since we might not know them yet
    registration_deadline: Optional[datetime] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None

    # Location
    participation_mode: Optional[ParticipationMode] = None
    city: Optional[str] = None
    country: Optional[str] = None

    # Money / prizes
    prize_pool_usd: Optional[float] = None
    max_team_size: Optional[int] = None
    min_team_size: Optional[int] = None

    # Status
    registration_status: RegistrationStatus = RegistrationStatus.UNKNOWN
    event_status: EventStatus = EventStatus.UPCOMING

    @field_validator("title")
    @classmethod
    def title_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("title cannot be blank")
        return v.strip()


class HackathonUpdate(AppBaseModel):
    """Fields you can update on an existing hackathon (all optional = PATCH style).

    Why all optional?
    Because with PATCH requests, the caller only sends the fields they want to change.
    Fields not sent stay as they were.
    """

    title: Optional[str] = None
    description: Optional[str] = None
    organizer_name: Optional[str] = None
    website_url: Optional[str] = None
    registration_deadline: Optional[datetime] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    participation_mode: Optional[ParticipationMode] = None
    city: Optional[str] = None
    country: Optional[str] = None
    prize_pool_usd: Optional[float] = None
    max_team_size: Optional[int] = None
    min_team_size: Optional[int] = None
    registration_status: Optional[RegistrationStatus] = None
    event_status: Optional[EventStatus] = None
    verification_status: Optional[VerificationStatus] = None


class HackathonSummary(AppBaseModel):
    """Compact hackathon card — used in list / search results.

    Only the most important fields shown here to keep API responses small.
    """

    id: UUIDType
    title: str
    slug: Optional[str] = None
    description: Optional[str] = None
    organizer_name: Optional[str] = None
    website_url: Optional[str] = None
    registration_deadline: Optional[datetime] = None
    start_date: Optional[datetime] = None
    participation_mode: Optional[ParticipationMode] = None
    country: Optional[str] = None
    location: Optional[str] = None
    city: Optional[str] = None
    state_or_province: Optional[str] = None
    india_relevance_category: IndiaRelevanceCategory = IndiaRelevanceCategory.UNKNOWN
    is_india_based: bool = False
    is_india_accessible: bool = False
    prize_pool_raw: Optional[str] = None
    prize_currency: Optional[str] = None
    prize_amount_inr: Optional[float] = None
    prize_pool_usd: Optional[float] = None
    prize_usd_is_estimated: bool = False
    prize_breakdown: Optional[PrizeBreakdown] = None
    has_prizes: Optional[bool] = None
    min_team_size: Optional[int] = None
    max_team_size: Optional[int] = None
    is_timezone_known: bool = False
    timezone: Optional[str] = None
    raw_dates: Optional[dict] = None
    themes: Optional[list[str]] = None
    technologies: Optional[list[str]] = None
    registration_status: RegistrationStatus
    event_status: EventStatus
    verification_status: Optional[VerificationStatus] = None
    freshness_status: Optional[FreshnessStatus] = None
    last_verified_at: Optional[datetime] = None
    original_source_url: Optional[str] = None
    created_at: datetime

    @model_validator(mode="before")
    @classmethod
    def map_orm_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            mapped = dict(data)
            if "organizer" in mapped and "organizer_name" not in mapped:
                mapped["organizer_name"] = mapped["organizer"]
            if "event_url" in mapped and "website_url" not in mapped:
                mapped["website_url"] = mapped["event_url"]
            if "event_starts_at" in mapped and "start_date" not in mapped:
                mapped["start_date"] = mapped["event_starts_at"]
            if "prize_value_usd" in mapped and "prize_pool_usd" not in mapped:
                mapped["prize_pool_usd"] = mapped["prize_value_usd"]
            if mapped.get("is_timezone_known") is None:
                mapped["is_timezone_known"] = False
            if not mapped.get("india_relevance_category"):
                mapped["india_relevance_category"] = IndiaRelevanceCategory.UNKNOWN.value
            if mapped.get("is_india_based") is None:
                mapped["is_india_based"] = False
            if mapped.get("is_india_accessible") is None:
                mapped["is_india_accessible"] = False
            if mapped.get("prize_usd_is_estimated") is None:
                mapped["prize_usd_is_estimated"] = False
            return mapped
        # Handle ORM model instance
        res: dict[str, Any] = {}
        for k in cls.model_fields.keys():
            if hasattr(data, k):
                res[k] = getattr(data, k)
        if getattr(data, "organizer", None) is not None:
            res["organizer_name"] = data.organizer
        if getattr(data, "event_url", None) is not None:
            res["website_url"] = data.event_url
        if getattr(data, "event_starts_at", None) is not None:
            res["start_date"] = data.event_starts_at
        if getattr(data, "prize_value_usd", None) is not None:
            res["prize_pool_usd"] = data.prize_value_usd
        if res.get("is_timezone_known") is None:
            res["is_timezone_known"] = False
        if not res.get("india_relevance_category"):
            res["india_relevance_category"] = IndiaRelevanceCategory.UNKNOWN.value
        if res.get("is_india_based") is None:
            res["is_india_based"] = False
        if res.get("is_india_accessible") is None:
            res["is_india_accessible"] = False
        if res.get("prize_usd_is_estimated") is None:
            res["prize_usd_is_estimated"] = False
        return res


class HackathonStageResponse(AppBaseModel):
    """Structured stage or deadline within a multi-stage hackathon event."""

    id: UUIDType
    hackathon_id: UUIDType
    stage_type: StageType
    name: str
    stage_order: int = 0
    is_deadline: bool = False
    raw_date_string: Optional[str] = None
    starts_at_utc: Optional[datetime] = None
    ends_at_utc: Optional[datetime] = None
    starts_at_ist: Optional[str] = None
    ends_at_ist: Optional[str] = None
    original_timezone: Optional[str] = None
    display_timezone: str = "Asia/Kolkata"
    is_timezone_known: bool = False
    confidence: Optional[float] = None
    confidence_level: str = "UNKNOWN"
    source_name: Optional[str] = None
    extension_history: Optional[list[dict[str, Any]]] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    @model_validator(mode="before")
    @classmethod
    def guard_stage_defaults(cls, data: Any) -> Any:
        if isinstance(data, dict):
            mapped = dict(data)
        else:
            mapped = {k: getattr(data, k) for k in cls.model_fields.keys() if hasattr(data, k)}
        if mapped.get("is_timezone_known") is None:
            mapped["is_timezone_known"] = False
        if mapped.get("is_deadline") is None:
            mapped["is_deadline"] = False
        if mapped.get("stage_order") is None:
            mapped["stage_order"] = 0
        if mapped.get("display_timezone") is None:
            mapped["display_timezone"] = "Asia/Kolkata"
        return mapped

    @model_validator(mode="after")
    def compute_ist_and_confidence(self) -> "HackathonStageResponse":
        self.starts_at_ist = format_ist_iso(
            self.starts_at_utc, is_timezone_known=self.is_timezone_known
        )
        self.ends_at_ist = format_ist_iso(
            self.ends_at_utc, is_timezone_known=self.is_timezone_known
        )
        if self.confidence is None or self.confidence <= 0.0:
            self.confidence_level = "UNKNOWN"
        elif self.confidence >= 0.9:
            self.confidence_level = "HIGH"
        elif self.confidence >= 0.7:
            self.confidence_level = "MEDIUM"
        else:
            self.confidence_level = "LOW"
        return self


class HackathonResponse(AppBaseModel):
    """Full hackathon detail — returned when viewing a single hackathon page."""

    id: UUIDType
    title: str
    slug: Optional[str] = None
    description: Optional[str] = None
    organizer: Optional[str] = None
    organizer_name: Optional[str] = None
    organizer_email: Optional[str] = None
    website_url: Optional[str] = None
    banner_url: Optional[str] = None

    registration_opens_at: Optional[datetime] = None
    registration_deadline: Optional[datetime] = None
    registration_deadline_ist: Optional[str] = None
    registration_url: Optional[str] = None
    start_date: Optional[datetime] = None
    start_date_ist: Optional[str] = None
    end_date: Optional[datetime] = None
    end_date_ist: Optional[str] = None

    participation_mode: Optional[ParticipationMode] = None
    venue_name: Optional[str] = None
    location: Optional[str] = None
    city: Optional[str] = None
    state_or_province: Optional[str] = None
    country: Optional[str] = None
    india_relevance_category: IndiaRelevanceCategory = IndiaRelevanceCategory.UNKNOWN
    is_india_based: bool = False
    is_india_accessible: bool = False
    geo_confidence: Optional[str] = None
    geo_evidence: Optional[str] = None
    timezone: Optional[str] = None
    is_timezone_known: bool = False
    raw_dates: Optional[dict] = None

    prize_pool_raw: Optional[str] = None
    prize_currency: Optional[str] = None
    prize_amount_inr: Optional[float] = None
    prize_pool_usd: Optional[float] = None
    prize_usd_is_estimated: bool = False
    prize_breakdown: Optional[PrizeBreakdown] = None
    prize_description: Optional[str] = None
    has_prizes: Optional[bool] = None
    max_team_size: Optional[int] = None
    min_team_size: Optional[int] = None

    registration_status: RegistrationStatus
    event_status: EventStatus
    verification_status: VerificationStatus

    tags: Optional[list[str]] = None
    themes: Optional[list[str]] = None
    technologies: Optional[list[str]] = None
    tech_stack: Optional[list[str]] = None
    eligibility_notes: Optional[str] = None
    eligibility_text: Optional[str] = None
    education_restrictions: Optional[dict] = None

    last_verified_at: Optional[datetime] = None
    source_updated_at: Optional[datetime] = None
    freshness_status: Optional[FreshnessStatus] = None
    stale_reason: Optional[str] = None
    unavailable_since: Optional[datetime] = None
    change_history: Optional[list[dict[str, Any]]] = None
    original_source_url: Optional[str] = None
    sources: list[HackathonSourceResponse] = Field(default_factory=list)
    stages: list[HackathonStageResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: Optional[datetime] = None

    @model_validator(mode="before")
    @classmethod
    def map_orm_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            mapped = dict(data)
            if "organizer" in mapped and "organizer_name" not in mapped:
                mapped["organizer_name"] = mapped["organizer"]
            if "organizer_name" in mapped and "organizer" not in mapped:
                mapped["organizer"] = mapped["organizer_name"]
            if "event_url" in mapped and "website_url" not in mapped:
                mapped["website_url"] = mapped["event_url"]
            if "event_starts_at" in mapped and "start_date" not in mapped:
                mapped["start_date"] = mapped["event_starts_at"]
            if "event_ends_at" in mapped and "end_date" not in mapped:
                mapped["end_date"] = mapped["event_ends_at"]
            if "prize_value_usd" in mapped and "prize_pool_usd" not in mapped:
                mapped["prize_pool_usd"] = mapped["prize_value_usd"]
            if "technologies" in mapped and "tech_stack" not in mapped:
                mapped["tech_stack"] = mapped["technologies"]
            if "tech_stack" in mapped and "technologies" not in mapped:
                mapped["technologies"] = mapped["tech_stack"]
            if "eligibility_text" in mapped and "eligibility_notes" not in mapped:
                mapped["eligibility_notes"] = mapped["eligibility_text"]
            if "eligibility_notes" in mapped and "eligibility_text" not in mapped:
                mapped["eligibility_text"] = mapped["eligibility_notes"]
            if mapped.get("is_timezone_known") is None:
                mapped["is_timezone_known"] = False
            if not mapped.get("india_relevance_category"):
                mapped["india_relevance_category"] = IndiaRelevanceCategory.UNKNOWN.value
            if mapped.get("is_india_based") is None:
                mapped["is_india_based"] = False
            if mapped.get("is_india_accessible") is None:
                mapped["is_india_accessible"] = False
            if mapped.get("prize_usd_is_estimated") is None:
                mapped["prize_usd_is_estimated"] = False
            return mapped
        # Handle ORM model instance
        res: dict[str, Any] = {}
        for k in cls.model_fields.keys():
            if hasattr(data, k):
                res[k] = getattr(data, k)
        if getattr(data, "organizer", None) is not None:
            res["organizer_name"] = data.organizer
            res["organizer"] = data.organizer
        if getattr(data, "event_url", None) is not None:
            res["website_url"] = data.event_url
        if getattr(data, "event_starts_at", None) is not None:
            res["start_date"] = data.event_starts_at
        if getattr(data, "event_ends_at", None) is not None:
            res["end_date"] = data.event_ends_at
        if getattr(data, "prize_value_usd", None) is not None:
            res["prize_pool_usd"] = data.prize_value_usd
        if getattr(data, "technologies", None) is not None:
            res["tech_stack"] = data.technologies
            res["technologies"] = data.technologies
        if getattr(data, "eligibility_text", None) is not None:
            res["eligibility_notes"] = data.eligibility_text
            res["eligibility_text"] = data.eligibility_text
        if res.get("is_timezone_known") is None:
            res["is_timezone_known"] = False
        if not res.get("india_relevance_category"):
            res["india_relevance_category"] = IndiaRelevanceCategory.UNKNOWN.value
        if res.get("is_india_based") is None:
            res["is_india_based"] = False
        if res.get("is_india_accessible") is None:
            res["is_india_accessible"] = False
        if res.get("prize_usd_is_estimated") is None:
            res["prize_usd_is_estimated"] = False
        return res

    @model_validator(mode="after")
    def compute_ist_and_order_stages(self) -> "HackathonResponse":
        self.registration_deadline_ist = format_ist_iso(
            self.registration_deadline, is_timezone_known=self.is_timezone_known
        )
        self.start_date_ist = format_ist_iso(
            self.start_date, is_timezone_known=self.is_timezone_known
        )
        self.end_date_ist = format_ist_iso(
            self.end_date, is_timezone_known=self.is_timezone_known
        )
        if self.stages:
            self.stages = sorted(self.stages, key=lambda s: s.stage_order)
        return self


class FilterOptionsResponse(AppBaseModel):
    """Available discovery filter options dynamically aggregated from database."""

    countries: list[str] = Field(default_factory=list)
    india_relevance_categories: list[str] = Field(default_factory=list)
    participation_modes: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    event_statuses: list[str] = Field(default_factory=list)
    registration_statuses: list[str] = Field(default_factory=list)
    total_active_hackathons: int = 0
