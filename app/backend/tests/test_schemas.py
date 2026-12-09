"""
Expanded Pydantic v2 schema tests.

Tests cover:
- Required field validation
- Optional / PATCH-style update schemas
- Enum field validation
- Extra field rejection
- Pagination schema behaviour
- Notification schema defaults
- MatchResult schema
"""

import uuid
from datetime import datetime, timezone
import pytest
from pydantic import ValidationError

from hackathon_tracker.schemas.hackathon import (
    HackathonCreate,
    HackathonResponse,
    HackathonSummary,
    HackathonUpdate,
)
from hackathon_tracker.schemas.user import (
    UserPreferenceCreate,
    UserPreferenceResponse,
    UserPreferenceUpdate,
    UserResponse,
)
from hackathon_tracker.schemas.notification import (
    NotificationPreferenceUpdate,
    NotificationPreferenceResponse,
    NotificationResponse,
)
from hackathon_tracker.schemas.match import MatchResultResponse, UserHackathonResponse
from hackathon_tracker.schemas.source import SourceCreate, SourceResponse
from hackathon_tracker.schemas.common import PagedResponse, PageParams
from hackathon_tracker.database.models.enums import (
    ConnectorType,
    EligibilityStatus,
    EventStatus,
    NotificationChannel,
    NotificationStatus,
    NotificationType,
    OnlineOfflinePreference,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
)


# ─────────────────────────────────────────────────────────────
# SECTION A: HackathonCreate
# ─────────────────────────────────────────────────────────────

def test_hackathon_create_valid():
    schema = HackathonCreate(
        title="OpenAI Summer Hackathon",
        description="Build innovative agents",
        participation_mode=ParticipationMode.ONLINE,
        prize_pool_usd=50000.0,
    )
    assert schema.title == "OpenAI Summer Hackathon"
    assert schema.registration_status == RegistrationStatus.UNKNOWN  # default


def test_hackathon_create_strips_title_whitespace():
    schema = HackathonCreate(title="  Trimmed Title  ")
    assert schema.title == "Trimmed Title"


def test_hackathon_create_empty_title_fails():
    with pytest.raises(ValidationError):
        HackathonCreate(title="   ")


def test_hackathon_create_missing_title_fails():
    with pytest.raises(ValidationError):
        HackathonCreate()


def test_hackathon_create_forbids_extra_fields():
    with pytest.raises(ValidationError):
        HackathonCreate(title="Valid Title", malicious_extra_field="fail")


def test_hackathon_create_datetime_field():
    schema = HackathonCreate(
        title="Dated Hack",
        registration_deadline=datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc),
    )
    assert schema.registration_deadline.year == 2026


# ─────────────────────────────────────────────────────────────
# SECTION B: HackathonUpdate
# ─────────────────────────────────────────────────────────────

def test_hackathon_update_all_optional():
    update = HackathonUpdate()
    assert update.title is None
    assert update.prize_pool_usd is None
    assert update.country is None


def test_hackathon_update_partial():
    update = HackathonUpdate(title="New Title", country="India")
    assert update.title == "New Title"
    assert update.country == "India"
    assert update.prize_pool_usd is None  # untouched fields remain None


# ─────────────────────────────────────────────────────────────
# SECTION C: HackathonSummary
# ─────────────────────────────────────────────────────────────

def test_hackathon_summary_schema():
    summary = HackathonSummary(
        id=uuid.uuid4(),
        title="Hackathon Summary Card",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        created_at=datetime.now(timezone.utc),
    )
    assert summary.title == "Hackathon Summary Card"
    assert summary.organizer_name is None


# ─────────────────────────────────────────────────────────────
# SECTION D: UserPreference schemas
# ─────────────────────────────────────────────────────────────

def test_user_preference_create_valid():
    pref = UserPreferenceCreate(
        skills=["Python", "FastAPI"],
        interests=["AI"],
        location_preference=OnlineOfflinePreference.ONLINE,
    )
    assert pref.skills == ["Python", "FastAPI"]
    assert pref.location_preference == OnlineOfflinePreference.ONLINE


def test_user_preference_create_empty_defaults():
    pref = UserPreferenceCreate()
    assert pref.skills == []
    assert pref.interests == []
    assert pref.education_level is None


def test_user_preference_create_forbids_extra():
    with pytest.raises(ValidationError):
        UserPreferenceCreate(unknown_key="bad")


def test_user_preference_update_all_optional():
    update = UserPreferenceUpdate()
    assert update.skills is None
    assert update.min_prize_pool_usd is None


# ─────────────────────────────────────────────────────────────
# SECTION E: NotificationPreference schemas
# ─────────────────────────────────────────────────────────────

def test_notification_preference_response_defaults():
    resp = NotificationPreferenceResponse(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        email_enabled=True,
        reminder_days_before=[7, 3, 1],
        notify_on_new_match=True,
        notify_on_deadline_approach=True,
        minimum_score_threshold=0.5,
        created_at=datetime.now(timezone.utc),
    )
    assert resp.email_enabled is True
    assert 7 in resp.reminder_days_before


def test_notification_preference_update_partial():
    update = NotificationPreferenceUpdate(email_enabled=False)
    assert update.email_enabled is False
    assert update.minimum_score_threshold is None


# ─────────────────────────────────────────────────────────────
# SECTION F: MatchResult schema
# ─────────────────────────────────────────────────────────────

def test_match_result_response_valid():
    mr = MatchResultResponse(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        hackathon_id=uuid.uuid4(),
        eligibility_status=EligibilityStatus.ELIGIBLE,
        eligibility_reasons={"reasons": ["Student"]},
        relevance_score=0.87,
        score_breakdown={"skill_match": 0.9},
        scoring_version="v1",
        computed_at=datetime.now(timezone.utc),
        created_at=datetime.now(timezone.utc),
    )
    assert mr.relevance_score == 0.87
    assert mr.ai_explanation is None


# ─────────────────────────────────────────────────────────────
# SECTION G: Pagination schemas
# ─────────────────────────────────────────────────────────────

def test_page_params_defaults():
    params = PageParams()
    assert params.page == 1
    assert params.page_size == 20


def test_paged_response_construction():
    items = [{"id": str(uuid.uuid4()), "title": f"Hack {i}"} for i in range(5)]
    paged = PagedResponse(items=items, total=50, page=1, page_size=5, total_pages=10)
    assert len(paged.items) == 5
    assert paged.total == 50
    assert paged.total_pages == 10


# ─────────────────────────────────────────────────────────────
# SECTION H: Source schemas
# ─────────────────────────────────────────────────────────────

def test_source_create_valid():
    s = SourceCreate(
        name="Devpost",
        slug="devpost",
        base_url="https://devpost.com",
        connector_type=ConnectorType.HTML,
    )
    assert s.name == "Devpost"
    assert s.is_active is True  # default


def test_source_create_forbids_extra():
    with pytest.raises(ValidationError):
        SourceCreate(
            name="Devpost",
            slug="devpost",
            base_url="https://devpost.com",
            connector_type=ConnectorType.HTML,
            evil_field="injected",
        )
