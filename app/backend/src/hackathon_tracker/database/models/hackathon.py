"""
Database model: Hackathon.

This is the central table of the entire application.
Every collected event ends up here after normalization and deduplication.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hackathon_tracker.database.base import Base, JsonbColumn, StringArrayColumn
from hackathon_tracker.database.models.enums import (
    EventStatus,
    FreshnessStatus,
    ParticipationMode,
    RegistrationStatus,
    StageType,
    VerificationStatus,
)


class Hackathon(Base):
    """
    A hackathon event record.

    Important design notes:
    - Many fields are nullable because real-world data is often incomplete.
    - We NEVER invent values for missing fields — unknown stays null.
    - Multiple sources may list the same event (tracked via HackathonSource).
    - Verification status tracks our confidence in the data quality.
    """
    __tablename__ = "hackathons"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    # ---- Basic Information ----
    title: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(600), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    organizer: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    # ---- URLs ----
    registration_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    event_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    # ---- Important Dates ----
    registration_opens_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    registration_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    event_starts_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    event_ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ---- Timezone & Date Provenance ----
    # True only when timezone is verified and UTC conversion is authoritative
    is_timezone_known: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # Source timezone name if provided by source metadata (e.g. 'America/New_York', 'UTC')
    timezone: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )
    # Original raw unparsed date strings from the source (e.g. {'start_date_raw': 'Nov 6th - 8th'})
    raw_dates: Mapped[dict | None] = mapped_column(
        JsonbColumn, nullable=True
    )

    # ---- Location ----
    country: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    state_or_province: Mapped[str | None] = mapped_column(String(120), nullable=True)
    india_relevance_category: Mapped[str] = mapped_column(
        String(32), default="UNKNOWN", nullable=False, index=True
    )
    is_india_based: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_india_accessible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    geo_confidence: Mapped[str | None] = mapped_column(String(16), nullable=True)
    geo_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    participation_mode: Mapped[ParticipationMode] = mapped_column(
        Enum(ParticipationMode, name="participation_mode_enum"),
        default=ParticipationMode.UNKNOWN,
        nullable=False,
        index=True,
    )

    # ---- Content Tags ----
    # Lists of theme/technology tags. e.g., ["AI", "Climate", "Healthcare"]
    themes: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)
    technologies: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)

    # ---- Eligibility ----
    # Raw eligibility text from the source (unparsed, for reference)
    eligibility_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Structured eligibility rules as JSON (parsed where possible)
    education_restrictions: Mapped[dict | None] = mapped_column(JsonbColumn, nullable=True)
    min_team_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_team_size: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # ---- Prizes ----
    prize_pool_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    prize_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    prize_currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    prize_amount_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    prize_value_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    prize_usd_is_estimated: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    prize_breakdown: Mapped[dict | None] = mapped_column(JsonbColumn, nullable=True)
    has_prizes: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # ---- Status ----
    registration_status: Mapped[RegistrationStatus] = mapped_column(
        Enum(RegistrationStatus, name="registration_status_enum"),
        default=RegistrationStatus.UNKNOWN,
        nullable=False,
        index=True,
    )
    event_status: Mapped[EventStatus] = mapped_column(
        Enum(EventStatus, name="event_status_enum"),
        default=EventStatus.UNKNOWN,
        nullable=False,
    )

    # ---- Data Quality & Freshness ----
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, name="verification_status_enum"),
        default=VerificationStatus.UNVERIFIED,
        nullable=False,
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    freshness_status: Mapped[str] = mapped_column(
        String(50),
        default=FreshnessStatus.POSSIBLY_OUTDATED.value,
        nullable=False,
        index=True,
    )
    stale_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    unavailable_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    change_history: Mapped[list | None] = mapped_column(JsonbColumn, nullable=True)
    original_source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    # Timestamps
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # ---- Relationships ----
    sources: Mapped[list["HackathonSource"]] = relationship(
        "HackathonSource", back_populates="hackathon", cascade="all, delete-orphan"
    )
    assets: Mapped[list["HackathonAsset"]] = relationship(
        "HackathonAsset", back_populates="hackathon", cascade="all, delete-orphan"
    )
    followers: Mapped[list["UserHackathon"]] = relationship(
        "UserHackathon", back_populates="hackathon", cascade="all, delete-orphan"
    )
    match_results: Mapped[list["MatchResult"]] = relationship(
        "MatchResult", back_populates="hackathon", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        "Notification", back_populates="hackathon", cascade="all, delete-orphan"
    )
    extraction_records: Mapped[list["ExtractionRecord"]] = relationship(
        "ExtractionRecord", back_populates="hackathon"
    )
    stages: Mapped[list["HackathonStage"]] = relationship(
        "HackathonStage",
        back_populates="hackathon",
        cascade="all, delete-orphan",
        order_by="HackathonStage.stage_order.asc()",
    )

    # ---- Table-level indexes for common queries ----
    __table_args__ = (
        Index("ix_hackathons_registration_deadline_status",
              "registration_deadline", "registration_status"),
        Index("ix_hackathons_country_mode", "country", "participation_mode"),
    )

    def __repr__(self) -> str:
        return f"<Hackathon id={self.id} title={self.title!r}>"


class HackathonStage(Base):
    """A distinct stage or deadline within a multi-stage hackathon event."""

    __tablename__ = "hackathon_stages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    hackathon_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hackathons.id", ondelete="CASCADE"), nullable=False, index=True
    )

    stage_type: Mapped[str] = mapped_column(
        String(50), default=StageType.OTHER.value, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_deadline: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    raw_date_string: Mapped[str | None] = mapped_column(Text, nullable=True)
    starts_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    ends_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    original_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_timezone: Mapped[str] = mapped_column(
        String(64), default="Asia/Kolkata", nullable=False
    )
    is_timezone_known: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    extension_history: Mapped[list | None] = mapped_column(JsonbColumn, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    hackathon: Mapped["Hackathon"] = relationship("Hackathon", back_populates="stages")

    __table_args__ = (
        Index("ix_hackathon_stages_hackathon_order", "hackathon_id", "stage_order"),
    )

    def __repr__(self) -> str:
        return f"<HackathonStage id={self.id} name={self.name!r} type={self.stage_type!r}>"
