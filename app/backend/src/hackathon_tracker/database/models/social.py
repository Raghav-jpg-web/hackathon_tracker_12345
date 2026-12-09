"""UserHackathon and MatchResult models.

UserHackathon — the owner bookmarks / follows a hackathon
MatchResult   — AI-computed eligibility and relevance score for a hackathon
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hackathon_tracker.database.base import Base, JsonbColumn

if TYPE_CHECKING:
    from hackathon_tracker.database.models.hackathon import Hackathon
    from hackathon_tracker.database.models.user import User


class UserHackathon(Base):
    """The owner explicitly follows or saves a hackathon.

    Think of it like a bookmark — the owner says 'I'm interested in this one'.
    """

    __tablename__ = "user_hackathons"
    __table_args__ = (
        UniqueConstraint("user_id", "hackathon_id", name="uq_user_hackathon"),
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
    is_following: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Optional personal notes from the owner about this hackathon
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    followed_at: Mapped[datetime] = mapped_column(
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
    user: Mapped["User"] = relationship("User", back_populates="followed_hackathons")
    hackathon: Mapped["Hackathon"] = relationship(
        "Hackathon", back_populates="followers"
    )

    def __repr__(self) -> str:
        return f"<UserHackathon user={self.user_id} hackathon={self.hackathon_id}>"


class MatchResult(Base):
    """AI-computed eligibility and relevance score for a hackathon.

    Every time the AI engine scores a hackathon against the owner's profile,
    we save the full breakdown here — so we can explain why a hackathon was
    ranked high or low.
    """

    __tablename__ = "match_results"
    __table_args__ = (
        UniqueConstraint("user_id", "hackathon_id", name="uq_match_result"),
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
    # Stored as a plain string for cross-database compatibility
    eligibility_status: Mapped[str] = mapped_column(Text, nullable=False)
    # Deterministic confidence score (0.0..1.0) and tier ("high" | "medium" | "low" | "none")
    eligibility_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    eligibility_confidence_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # List of structured evidence items evaluating individual eligibility criteria
    eligibility_evidence: Mapped[list | None] = mapped_column(JsonbColumn, nullable=True)
    # List of reasons why the user is or isn't eligible (JSON object/array)
    eligibility_reasons: Mapped[dict] = mapped_column(JsonbColumn, nullable=False)
    # Score between 0.0 (irrelevant) and 1.0 (perfect match)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False)
    # Detailed breakdown: {"skill_match": 0.8, "prize_relevance": 0.6, ...}
    score_breakdown: Mapped[dict] = mapped_column(JsonbColumn, nullable=False)
    # Plain-English explanation from the AI ("This hackathon matches your ML skills...")
    ai_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Topics/themes the AI identified: ["machine learning", "open source"]
    ai_themes: Mapped[dict | None] = mapped_column(JsonbColumn, nullable=True)
    # Version tag of the scoring algorithm used (for reproducibility)
    scoring_version: Mapped[str] = mapped_column(Text, nullable=False, default="v1")
    computed_at: Mapped[datetime] = mapped_column(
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
    user: Mapped["User"] = relationship("User", back_populates="match_results")
    hackathon: Mapped["Hackathon"] = relationship(
        "Hackathon", back_populates="match_results"
    )

    def __repr__(self) -> str:
        return (
            f"<MatchResult user={self.user_id} hackathon={self.hackathon_id} "
            f"score={self.relevance_score}>"
        )
