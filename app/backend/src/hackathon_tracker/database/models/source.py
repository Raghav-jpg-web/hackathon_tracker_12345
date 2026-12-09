"""Source, HackathonSource, and HackathonAsset models.

Source          — where we scrape data from (e.g. Devpost, Devfolio)
HackathonSource — links a hackathon to the source it was found on
HackathonAsset  — a file or image attached to a hackathon (poster, PDF, etc.)
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hackathon_tracker.database.base import Base, JsonbColumn
from hackathon_tracker.database.models.enums import (
    AssetProcessingStatus,
    AssetType,
    ConnectorType,
    SourceHealthStatus,
)

if TYPE_CHECKING:
    from hackathon_tracker.database.models.hackathon import Hackathon
    from hackathon_tracker.database.models.extraction import ExtractionRecord
    from hackathon_tracker.database.models.ingestion import IngestionRun


class Source(Base):
    """A data source we pull hackathon listings from (e.g. Devpost, MLH)."""

    __tablename__ = "sources"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    connector_type: Mapped[ConnectorType] = mapped_column(
        String(50), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    health_status: Mapped[str] = mapped_column(
        String(50),
        default=SourceHealthStatus.UNKNOWN.value,
        nullable=False,
    )
    last_success_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_failure_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    last_http_status: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_metadata: Mapped[Optional[dict]] = mapped_column(
        JsonbColumn, nullable=True, name="metadata"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
        onupdate=lambda: datetime.utcnow(),
    )

    # Relationships
    hackathon_sources: Mapped[list["HackathonSource"]] = relationship(
        "HackathonSource", back_populates="source", cascade="all, delete-orphan"
    )
    ingestion_runs: Mapped[list["IngestionRun"]] = relationship(
        "IngestionRun", back_populates="source"
    )

    def __repr__(self) -> str:
        return f"<Source id={self.id} slug={self.slug!r}>"


class HackathonSource(Base):
    """Links a Hackathon to the Source it was discovered on.

    One hackathon can appear on multiple sources (Devpost AND Devfolio),
    so this is a many-to-many join table with extra data.
    """

    __tablename__ = "hackathon_sources"
    __table_args__ = (
        UniqueConstraint("hackathon_id", "source_id", "external_id", name="uq_hackathon_source_external"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )
    hackathon_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hackathons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The ID assigned by the source platform (e.g. Devpost's internal event ID)
    external_id: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, index=True
    )
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Raw JSON data as returned by the source before normalization
    raw_data: Mapped[Optional[dict]] = mapped_column(JsonbColumn, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
    )

    # Relationships
    hackathon: Mapped["Hackathon"] = relationship("Hackathon", back_populates="sources")
    source: Mapped["Source"] = relationship("Source", back_populates="hackathon_sources")

    def __repr__(self) -> str:
        return f"<HackathonSource hackathon_id={self.hackathon_id} source_id={self.source_id}>"


class HackathonAsset(Base):
    """A file or image attached to a hackathon — poster, PDF rules, banner, etc."""

    __tablename__ = "hackathon_assets"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )
    hackathon_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hackathons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    asset_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    # Where we stored the file in our own storage (Supabase Storage bucket path)
    storage_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mime_type: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_processed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=AssetProcessingStatus.PENDING.value
    )
    asset_metadata: Mapped[Optional[dict]] = mapped_column(
        JsonbColumn, nullable=True, name="metadata"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
        onupdate=lambda: datetime.utcnow(),
    )

    # Relationships
    hackathon: Mapped["Hackathon"] = relationship("Hackathon", back_populates="assets")
    extraction_records: Mapped[list["ExtractionRecord"]] = relationship(
        "ExtractionRecord", back_populates="asset", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<HackathonAsset id={self.id} type={self.asset_type}>"
