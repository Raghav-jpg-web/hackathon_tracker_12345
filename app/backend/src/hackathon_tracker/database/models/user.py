"""
Database models: User, UserPreference, NotificationPreference.

What is a database model?
---------------------------
A model is a Python class that represents a database table.
Each attribute of the class maps to one column in the table.
When you create an instance of the class, you are creating one row in the table.

Example:
  user = User(email="owner@example.com", display_name="Project Owner")
  This would create one row in the `users` table.

What is a primary key?
------------------------
Every row in a database table must be uniquely identifiable.
The primary key is the unique ID for each row. We use UUIDs (Universally Unique
Identifiers) — long random strings like "550e8400-e29b-41d4-a716-446655440000".
UUIDs are better than simple integers because they are hard to guess and work
well across distributed systems.

What is a foreign key?
------------------------
A foreign key is a column that references the primary key of another table.
Example: user_preferences.user_id is a foreign key that points to users.id.
This tells the database: "this preference record belongs to that user."
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hackathon_tracker.database.base import Base, StringArrayColumn
from hackathon_tracker.database.models.enums import (
    EducationLevel,
    ExperienceLevel,
    OnlineOfflinePreference,
)


class User(Base):
    """
    Represents a user of the application.

    Initially there is one record here: the owner (you).
    The table is designed to support multiple users later without restructuring.
    Authentication (login/password) is NOT implemented yet.
    """
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_owner: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False,
        comment="True for the initial application owner. False for future public users."
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships — these let us navigate between related records easily
    preference: Mapped["UserPreference"] = relationship(
        "UserPreference", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    notification_preference: Mapped["NotificationPreference"] = relationship(
        "NotificationPreference", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    followed_hackathons: Mapped[list["UserHackathon"]] = relationship(
        "UserHackathon", back_populates="user", cascade="all, delete-orphan"
    )
    match_results: Mapped[list["MatchResult"]] = relationship(
        "MatchResult", back_populates="user", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        "Notification", back_populates="user", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email!r}>"


class UserPreference(Base):
    """
    The owner's personal preferences used for hackathon matching.

    These preferences are compared against hackathon requirements to calculate
    a relevance score and eligibility status.
    """
    __tablename__ = "user_preferences"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )

    # Location preferences
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    preferred_location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    online_offline_preference: Mapped[OnlineOfflinePreference] = mapped_column(
        Enum(OnlineOfflinePreference, name="online_offline_preference_enum"),
        default=OnlineOfflinePreference.ANY,
        nullable=False,
    )

    # Education
    education_level: Mapped[EducationLevel] = mapped_column(
        Enum(EducationLevel, name="education_level_enum"),
        default=EducationLevel.ANY,
        nullable=False,
    )
    degree_field: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Extended Private Student / College Profile (Milestone 3)
    college_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    college_aliases: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)
    institution_category: Mapped[str | None] = mapped_column(String(50), nullable=True)
    branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    academic_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    graduation_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    student_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    indian_resident: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    age: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Skills and interests (stored as JSON arrays for flexibility)
    interests: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)
    technologies: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)
    skills: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)
    themes: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)
    preferred_categories: Mapped[list | None] = mapped_column(StringArrayColumn, nullable=True)

    # Participation preferences
    team_size_min: Mapped[int | None] = mapped_column(nullable=True)
    team_size_max: Mapped[int | None] = mapped_column(nullable=True)
    cross_college_open: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    solo_or_team_preference: Mapped[str | None] = mapped_column(String(32), nullable=True)
    experience_level: Mapped[ExperienceLevel] = mapped_column(
        Enum(ExperienceLevel, name="experience_level_enum"),
        default=ExperienceLevel.ANY,
        nullable=False,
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

    # Relationship back to the user
    user: Mapped["User"] = relationship("User", back_populates="preference")

    def __repr__(self) -> str:
        return f"<UserPreference user_id={self.user_id}>"


class NotificationPreference(Base):
    """
    Controls when and how the owner receives deadline reminder emails.
    """
    __tablename__ = "notification_preferences"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )

    email_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reminder_7_days: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reminder_3_days: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reminder_1_day: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_new_match: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_on_deadline_approach: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    minimum_score_threshold: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    telegram_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    telegram_chat_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="notification_preference")

    def __repr__(self) -> str:
        return f"<NotificationPreference user_id={self.user_id} email={self.email_enabled}>"
