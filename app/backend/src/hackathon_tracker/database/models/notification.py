"""Notification model.

A notification is a reminder sent (or scheduled to be sent) to the owner —
for example: 'Registration for HackMIT closes in 2 days!'.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hackathon_tracker.database.base import Base, JsonbColumn
from hackathon_tracker.database.models.enums import (
    NotificationChannel,
    NotificationStatus,
    NotificationType,
)

if TYPE_CHECKING:
    from hackathon_tracker.database.models.user import User
    from hackathon_tracker.database.models.hackathon import Hackathon, HackathonStage


class Notification(Base):
    """A single reminder or alert for the owner about a hackathon deadline.

    We use a UniqueConstraint on (user_id, hackathon_id, stage_key, notification_type, channel)
    so we never accidentally send the same stage/channel reminder twice.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "hackathon_id",
            "stage_key",
            "notification_type",
            "channel",
            name="uq_notification_idempotent",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    hackathon_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hackathons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("hackathon_stages.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Non-null key ("": hackathon-level, str(stage_id): stage-level) so SQLite/PG UNIQUE works
    stage_key: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="",
    )
    # Stored as plain string for cross-database compatibility
    notification_type: Mapped[str] = mapped_column(Text, nullable=False)
    channel: Mapped[str] = mapped_column(
        Text, nullable=False, default=NotificationChannel.EMAIL.value
    )
    # When this notification is scheduled to be sent
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    # When it was actually sent (None = not yet sent)
    sent_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=NotificationStatus.PENDING.value, index=True
    )
    # How many times we've tried to send this (for retry logic)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # If the last send attempt failed, store the error message here
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # JSON blob for the actual content to send (subject, body, etc.)
    payload: Mapped[Optional[dict]] = mapped_column(JsonbColumn, nullable=True)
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
    user: Mapped["User"] = relationship("User", back_populates="notifications")
    hackathon: Mapped["Hackathon"] = relationship(
        "Hackathon", back_populates="notifications"
    )
    stage: Mapped[Optional["HackathonStage"]] = relationship("HackathonStage")

    def __repr__(self) -> str:
        return (
            f"<Notification id={self.id} type={self.notification_type} "
            f"status={self.status}>"
        )
