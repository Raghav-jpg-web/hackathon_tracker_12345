"""ExtractionRecord model.

Every time we extract structured data from an asset (PDF, image, URL),
we save the results here — including confidence scores and any conflicts found.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hackathon_tracker.database.base import Base, JsonbColumn
from hackathon_tracker.database.models.enums import ExtractionMethod

if TYPE_CHECKING:
    from hackathon_tracker.database.models.hackathon import Hackathon
    from hackathon_tracker.database.models.source import HackathonAsset


class ExtractionRecord(Base):
    """Records one AI or rule-based extraction run against an asset or URL.

    Think of it as a receipt: 'On this date, using this method, we extracted
    these fields from that document, with this confidence.'
    """

    __tablename__ = "extraction_records"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # asset_id is nullable — some extractions run directly on a URL, not a saved file
    asset_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("hackathon_assets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    hackathon_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hackathons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Stored as plain string for cross-database compatibility
    extraction_method: Mapped[str] = mapped_column(Text, nullable=False)
    # The actual data we extracted, stored as a JSON object
    extracted_data: Mapped[dict] = mapped_column(JsonbColumn, nullable=False)
    # How confident the AI was overall (0.0 to 1.0). None means not computed.
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # True if two sources gave different values for the same field
    had_conflicts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conflict_details: Mapped[Optional[dict]] = mapped_column(JsonbColumn, nullable=True)
    # How long the extraction took (useful for performance monitoring)
    processing_time_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # If something went wrong, store the error here
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.utcnow(),
    )

    # Relationships
    asset: Mapped[Optional["HackathonAsset"]] = relationship(
        "HackathonAsset", back_populates="extraction_records"
    )
    hackathon: Mapped["Hackathon"] = relationship(
        "Hackathon", back_populates="extraction_records"
    )

    def __repr__(self) -> str:
        return f"<ExtractionRecord id={self.id} method={self.extraction_method}>"
