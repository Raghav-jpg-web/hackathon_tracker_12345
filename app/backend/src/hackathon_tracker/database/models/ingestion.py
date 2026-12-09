"""IngestionRun model.

An ingestion run is one scheduled scraping job.
Every time our background worker fetches hackathons from a source
(or all sources), we create a row here to track what happened.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hackathon_tracker.database.base import Base, JsonbColumn
from hackathon_tracker.database.models.enums import IngestionRunStatus, IngestionRunType

if TYPE_CHECKING:
    from hackathon_tracker.database.models.source import Source


class IngestionRun(Base):
    """One scheduled execution of the data-fetching pipeline.

    Example: 'On 2024-01-15 at 03:00 UTC, we fetched Devpost — found 42 new
    hackathons, updated 7, and skipped 3 duplicates.'
    """

    __tablename__ = "ingestion_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # None here means this was an 'all sources' run (not tied to one source)
    source_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Stored as plain string for cross-database compatibility
    run_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=IngestionRunStatus.RUNNING.value,
        index=True,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
    )
    # None until the job finishes
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Counters — how many events were affected
    events_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_duplicate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # If the entire run failed, store why
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Extra info about the run (e.g. which pages were fetched, rate-limit hits)
    run_metadata: Mapped[Optional[dict]] = mapped_column(
        JsonbColumn, nullable=True, name="metadata"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
    )

    # Relationships
    source: Mapped[Optional["Source"]] = relationship(
        "Source", back_populates="ingestion_runs"
    )

    def __repr__(self) -> str:
        return (
            f"<IngestionRun id={self.id} type={self.run_type} status={self.status}>"
        )
