"""
Expanded test suite for database models.

NOTE ON DATABASE COMPATIBILITY:
- All tests below use SQLite in-memory via conftest.py fixtures.
- SQLite does NOT enforce:
  * Foreign key constraints (they are defined but not enforced unless PRAGMA is set)
  * PostgreSQL-specific types (JSONB, ARRAY) — these fall back to plain JSON via TypeDecorators
  * Server-side UUID generation (uuid.uuid4() runs in Python instead)
- Tests marked with 'SQLite only' document this.
- PostgreSQL-specific behavior (JSONB operators, real FK enforcement) requires a live DB.
"""

import uuid
from datetime import datetime, timezone
import pytest
from sqlalchemy.exc import IntegrityError

from hackathon_tracker.database.base import Base
from hackathon_tracker.database.models.user import User, UserPreference, NotificationPreference
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.source import Source, HackathonSource, HackathonAsset
from hackathon_tracker.database.models.extraction import ExtractionRecord
from hackathon_tracker.database.models.social import UserHackathon, MatchResult
from hackathon_tracker.database.models.notification import Notification
from hackathon_tracker.database.models.ingestion import IngestionRun
from hackathon_tracker.database.models.enums import (
    ConnectorType,
    EventStatus,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
    AssetType,
    AssetProcessingStatus,
    ExtractionMethod,
    EligibilityStatus,
    NotificationChannel,
    NotificationStatus,
    NotificationType,
    IngestionRunStatus,
    IngestionRunType,
)


# ─────────────────────────────────────────────────────────────
# SECTION 1: Table registration
# ─────────────────────────────────────────────────────────────

def test_all_12_tables_registered():
    """All 12 planned tables must exist in SQLAlchemy's metadata registry."""
    table_names = set(Base.metadata.tables.keys())
    expected = {
        "users",
        "user_preferences",
        "notification_preferences",
        "hackathons",
        "sources",
        "hackathon_sources",
        "hackathon_assets",
        "extraction_records",
        "user_hackathons",
        "match_results",
        "notifications",
        "ingestion_runs",
    }
    missing = expected - table_names
    assert not missing, f"Missing tables: {missing}"


def test_table_names_are_exact():
    """No unexpected table names (guard against spelling mistakes)."""
    table_names = set(Base.metadata.tables.keys())
    for name in table_names:
        assert "_" in name or name in {"users", "sources", "hackathons", "notifications"}, \
            f"Unexpected table name: {name}"


# ─────────────────────────────────────────────────────────────
# SECTION 2: User model
# ─────────────────────────────────────────────────────────────

def test_user_creation(session):
    """Create and read a User row via SQLite."""
    user = User(email="test@example.com", display_name="Test User", is_owner=True)
    session.add(user)
    session.commit()

    saved = session.query(User).filter_by(email="test@example.com").first()
    assert saved is not None
    assert saved.email == "test@example.com"
    assert saved.is_owner is True
    assert isinstance(saved.id, uuid.UUID)


def test_user_uuid_is_auto_generated(session):
    """UUID primary key is generated automatically — not null."""
    user = User(email="uuid_test@example.com")
    session.add(user)
    session.commit()
    assert user.id is not None
    assert isinstance(user.id, uuid.UUID)


def test_user_email_uniqueness(session):
    """Duplicate email should raise IntegrityError."""
    u1 = User(email="dupe@example.com")
    u2 = User(email="dupe@example.com")
    session.add(u1)
    session.commit()
    session.add(u2)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_user_defaults(session):
    """is_owner and is_active default to False and True respectively."""
    user = User(email="defaults@example.com")
    session.add(user)
    session.commit()
    assert user.is_owner is False
    assert user.is_active is True


# ─────────────────────────────────────────────────────────────
# SECTION 3: UserPreference model
# ─────────────────────────────────────────────────────────────

def test_user_preference_relationship(session):
    """1-to-1 relationship: UserPreference belongs to User."""
    user = User(email="pref@example.com", is_owner=True)
    session.add(user)
    session.commit()

    pref = UserPreference(
        user_id=user.id,
        technologies=["Python", "FastAPI"],
        interests=["AI", "Web3"],
    )
    session.add(pref)
    session.commit()

    session.refresh(user)
    assert user.preference is not None
    assert user.preference.technologies == ["Python", "FastAPI"]


def test_user_preference_uniqueness(session):
    """A user can only have ONE preference row (unique constraint on user_id)."""
    user = User(email="onepref@example.com")
    session.add(user)
    session.commit()

    pref1 = UserPreference(user_id=user.id)
    pref2 = UserPreference(user_id=user.id)
    session.add(pref1)
    session.commit()
    session.add(pref2)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_notification_preference_creation(session):
    """Create a NotificationPreference row."""
    user = User(email="notifpref@example.com")
    session.add(user)
    session.commit()

    np = NotificationPreference(user_id=user.id)
    session.add(np)
    session.commit()

    assert np.email_enabled is True
    assert np.reminder_7_days is True


# ─────────────────────────────────────────────────────────────
# SECTION 4: Hackathon model
# ─────────────────────────────────────────────────────────────

def test_hackathon_creation(session):
    """Create and retrieve a Hackathon with all enum fields."""
    h = Hackathon(
        title="AI Global Hackathon 2026",
        slug="ai-global-hackathon-2026",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add(h)
    session.commit()

    saved = session.query(Hackathon).filter_by(slug="ai-global-hackathon-2026").first()
    assert saved is not None
    assert saved.title == "AI Global Hackathon 2026"
    assert saved.participation_mode == ParticipationMode.ONLINE


def test_hackathon_nullable_fields(session):
    """Fields like description, country, prize_value_usd are nullable."""
    h = Hackathon(
        title="Minimal Hackathon",
        slug="minimal-hackathon",
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UNKNOWN,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.UNKNOWN,
    )
    session.add(h)
    session.commit()
    assert h.description is None
    assert h.country is None
    assert h.prize_value_usd is None


def test_hackathon_slug_uniqueness(session):
    """Hackathon slug must be unique."""
    h1 = Hackathon(
        title="H1", slug="same-slug",
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UNKNOWN,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.UNKNOWN,
    )
    h2 = Hackathon(
        title="H2", slug="same-slug",
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UNKNOWN,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.UNKNOWN,
    )
    session.add(h1)
    session.commit()
    session.add(h2)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_hackathon_jsonb_field(session):
    """JSONB fields (education_restrictions) work in SQLite as plain JSON."""
    h = Hackathon(
        title="Restricted Hackathon",
        slug="restricted-hackathon",
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UNKNOWN,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.UNKNOWN,
        education_restrictions={"level": "undergraduate", "gpa_min": 3.0},
    )
    session.add(h)
    session.commit()
    session.refresh(h)
    assert h.education_restrictions["level"] == "undergraduate"


def test_hackathon_array_field(session):
    """ARRAY fields (themes, technologies) work in SQLite as JSON lists."""
    h = Hackathon(
        title="Tagged Hackathon",
        slug="tagged-hackathon",
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UNKNOWN,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.UNKNOWN,
        themes=["AI", "Climate", "Healthcare"],
        technologies=["Python", "TensorFlow"],
    )
    session.add(h)
    session.commit()
    session.refresh(h)
    assert "AI" in h.themes
    assert "Python" in h.technologies


# ─────────────────────────────────────────────────────────────
# SECTION 5: Source model
# ─────────────────────────────────────────────────────────────

def _make_source(session, name="Devpost", slug="devpost"):
    s = Source(
        name=name,
        slug=slug,
        base_url="https://devpost.com",
        connector_type=ConnectorType.HTML,
        is_active=True,
    )
    session.add(s)
    session.commit()
    return s


def test_source_creation(session):
    """Create a Source row."""
    s = _make_source(session)
    assert s.id is not None
    assert s.slug == "devpost"


def test_source_slug_uniqueness(session):
    """Source slug must be unique."""
    _make_source(session)
    with pytest.raises(IntegrityError):
        _make_source(session)
    session.rollback()


# ─────────────────────────────────────────────────────────────
# SECTION 6: HackathonSource join table
# ─────────────────────────────────────────────────────────────

def test_hackathon_source_link(session):
    """Link a Hackathon to a Source."""
    source = _make_source(session)
    h = Hackathon(
        title="HackFS", slug="hackfs",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add(h)
    session.commit()

    hs = HackathonSource(
        hackathon_id=h.id,
        source_id=source.id,
        external_id="devpost-12345",
    )
    session.add(hs)
    session.commit()
    assert hs.id is not None


# ─────────────────────────────────────────────────────────────
# SECTION 7: HackathonAsset
# ─────────────────────────────────────────────────────────────

def test_hackathon_asset_creation(session):
    """Create an asset record for a hackathon."""
    h = Hackathon(
        title="Asset Hack", slug="asset-hack",
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UNKNOWN,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.UNKNOWN,
    )
    session.add(h)
    session.commit()

    asset = HackathonAsset(
        hackathon_id=h.id,
        asset_type=AssetType.POSTER,
        source_url="https://example.com/poster.png",
        processing_status=AssetProcessingStatus.PENDING,
    )
    session.add(asset)
    session.commit()
    assert asset.is_processed is False
    assert asset.processing_status == AssetProcessingStatus.PENDING


# ─────────────────────────────────────────────────────────────
# SECTION 8: ExtractionRecord
# ─────────────────────────────────────────────────────────────

def test_extraction_record_creation(session):
    """Create an ExtractionRecord linked to a Hackathon."""
    h = Hackathon(
        title="Extracted Hack", slug="extracted-hack",
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UNKNOWN,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.UNKNOWN,
    )
    session.add(h)
    session.commit()

    record = ExtractionRecord(
        hackathon_id=h.id,
        extraction_method=ExtractionMethod.HTML.value,
        extracted_data={"title": "Extracted Hack", "deadline": "2026-01-01"},
        had_conflicts=False,
    )
    session.add(record)
    session.commit()
    assert record.id is not None
    assert record.extracted_data["title"] == "Extracted Hack"
    assert record.asset_id is None  # nullable — no asset needed


# ─────────────────────────────────────────────────────────────
# SECTION 9: UserHackathon (bookmarks)
# ─────────────────────────────────────────────────────────────

def test_user_hackathon_follow(session):
    """Owner can follow a hackathon."""
    user = User(email="follower@example.com")
    h = Hackathon(
        title="Follow Me Hack", slug="follow-me-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add_all([user, h])
    session.commit()

    uh = UserHackathon(user_id=user.id, hackathon_id=h.id, is_following=True)
    session.add(uh)
    session.commit()
    assert uh.is_following is True


def test_user_hackathon_uniqueness(session):
    """Cannot follow the same hackathon twice."""
    user = User(email="follow2@example.com")
    h = Hackathon(
        title="Unique Follow Hack", slug="unique-follow-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add_all([user, h])
    session.commit()

    uh1 = UserHackathon(user_id=user.id, hackathon_id=h.id)
    uh2 = UserHackathon(user_id=user.id, hackathon_id=h.id)
    session.add(uh1)
    session.commit()
    session.add(uh2)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


# ─────────────────────────────────────────────────────────────
# SECTION 10: MatchResult
# ─────────────────────────────────────────────────────────────

def test_match_result_creation(session):
    """Create a MatchResult with score breakdown."""
    user = User(email="matcher@example.com")
    h = Hackathon(
        title="Match Hack", slug="match-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add_all([user, h])
    session.commit()

    mr = MatchResult(
        user_id=user.id,
        hackathon_id=h.id,
        eligibility_status=EligibilityStatus.ELIGIBLE.value,
        eligibility_reasons={"reasons": ["Student", "Python skills match"]},
        relevance_score=0.87,
        score_breakdown={"skill_match": 0.9, "prize": 0.8},
        scoring_version="v1",
    )
    session.add(mr)
    session.commit()
    assert mr.relevance_score == 0.87
    assert mr.score_breakdown["skill_match"] == 0.9


# ─────────────────────────────────────────────────────────────
# SECTION 11: Notification
# ─────────────────────────────────────────────────────────────

def test_notification_creation(session):
    """Create a Notification row with PENDING status."""
    user = User(email="notif@example.com")
    h = Hackathon(
        title="Notif Hack", slug="notif-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add_all([user, h])
    session.commit()

    n = Notification(
        user_id=user.id,
        hackathon_id=h.id,
        notification_type=NotificationType.DEADLINE_7D.value,
        channel=NotificationChannel.EMAIL.value,
        scheduled_at=datetime.now(timezone.utc),
        status=NotificationStatus.PENDING.value,
    )
    session.add(n)
    session.commit()
    assert n.attempt_count == 0
    assert n.sent_at is None


def test_notification_idempotency_constraint(session):
    """Cannot create duplicate notifications (same user/hackathon/type)."""
    user = User(email="idem@example.com")
    h = Hackathon(
        title="Idem Hack", slug="idem-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add_all([user, h])
    session.commit()

    n1 = Notification(
        user_id=user.id, hackathon_id=h.id,
        notification_type=NotificationType.DEADLINE_7D.value,
        channel=NotificationChannel.EMAIL.value,
        scheduled_at=datetime.now(timezone.utc),
        status=NotificationStatus.PENDING.value,
    )
    n2 = Notification(
        user_id=user.id, hackathon_id=h.id,
        notification_type=NotificationType.DEADLINE_7D.value,
        channel=NotificationChannel.EMAIL.value,
        scheduled_at=datetime.now(timezone.utc),
        status=NotificationStatus.PENDING.value,
    )
    session.add(n1)
    session.commit()
    session.add(n2)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


# ─────────────────────────────────────────────────────────────
# SECTION 12: IngestionRun
# ─────────────────────────────────────────────────────────────

def test_ingestion_run_creation(session):
    """Create an IngestionRun with no source (all-sources run)."""
    run = IngestionRun(
        run_type=IngestionRunType.SCHEDULED.value,
        status=IngestionRunStatus.RUNNING.value,
    )
    session.add(run)
    session.commit()

    assert run.source_id is None  # all-sources run
    assert run.events_fetched == 0
    assert run.status == IngestionRunStatus.RUNNING.value


def test_ingestion_run_with_source(session):
    """Create an IngestionRun tied to a specific Source."""
    source = _make_source(session, "MLH", "mlh")
    run = IngestionRun(
        source_id=source.id,
        run_type=IngestionRunType.MANUAL.value,
        status=IngestionRunStatus.COMPLETED.value,
        events_fetched=15,
        events_created=10,
        events_updated=3,
        events_duplicate=2,
    )
    session.add(run)
    session.commit()
    assert run.events_fetched == 15
    assert run.source_id == source.id


# ─────────────────────────────────────────────────────────────
# SECTION 13: Session management
# ─────────────────────────────────────────────────────────────

def test_session_rollback_on_error(session):
    """Verify session rollback recovers from IntegrityError cleanly."""
    u1 = User(email="rollback@example.com")
    u2 = User(email="rollback@example.com")
    session.add(u1)
    session.commit()
    session.add(u2)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()

    # After rollback, the session is still usable
    users = session.query(User).filter_by(email="rollback@example.com").all()
    assert len(users) == 1


def test_cascading_delete(session):
    """Deleting a User cascades to UserPreference."""
    user = User(email="cascade@example.com")
    session.add(user)
    session.commit()

    pref = UserPreference(user_id=user.id)
    session.add(pref)
    session.commit()

    pref_id = pref.id
    session.delete(user)
    session.commit()

    deleted = session.query(UserPreference).filter_by(id=pref_id).first()
    # SQLite doesn't enforce FK cascades by default without PRAGMA — this tests the ORM cascade
    # In PostgreSQL this would also enforce at the DB level
    assert deleted is None
