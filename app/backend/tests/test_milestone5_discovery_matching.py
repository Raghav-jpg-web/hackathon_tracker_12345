"""Milestone 5 Tests: Public Discovery API, Owner Personalization, Eligibility, and AI Matching.

Covers:
- Step 5A: Public Hackathon Discovery (list, search, filters, pagination, sorting, detail, dynamic filter choices)
- Step 5B: Owner Personalization (authentication, retrieve & update preferences)
- Step 5B: Eligibility Engine (deterministic ELIGIBLE, INELIGIBLE, UNKNOWN rules, timezone protections)
- Step 5B: Relevance Scoring and Explanations
- Step 5B: Recommendation endpoints (/recommendations, /recommendations/refresh, /recommendations/{id})
- AI integration safety and fallback handling
"""

from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from hackathon_tracker.core.security import verify_owner_api_key
from hackathon_tracker.database.models.enums import (
    EducationLevel,
    EligibilityStatus,
    EventStatus,
    ExperienceLevel,
    OnlineOfflinePreference,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.social import MatchResult
from hackathon_tracker.database.models.user import User, UserPreference
from hackathon_tracker.main import app
from hackathon_tracker.services.ai_provider import FallbackAIProvider, OpenAIProvider
from hackathon_tracker.services.eligibility_service import EligibilityService
from hackathon_tracker.services.matching_service import MatchingService


@pytest.fixture
def client(session: Session):
    """TestClient that uses the test database session."""
    from hackathon_tracker.database.session import get_session
    def override_session():
        yield session
    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers():
    """Valid owner authentication headers."""
    from hackathon_tracker.config import settings
    # Ensure test environment has an owner key
    if not settings.OWNER_API_KEY:
        settings.OWNER_API_KEY = "test-owner-secret-key-12345"
    return {"X-Owner-Key": settings.OWNER_API_KEY}


# ─────────────────────────────────────────────────────────────
# 1. Step 5A: Public Discovery API Tests
# ─────────────────────────────────────────────────────────────

def test_public_hackathons_list_empty(client: TestClient):
    """GET /api/v1/hackathons returns empty paginated response when no records exist."""
    res = client.get("/api/v1/hackathons")
    assert res.status_code == 200
    data = res.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert data["page"] == 1


def test_public_hackathons_search_filter_pagination(client: TestClient, session: Session):
    """Verifies keyword search, multi-criteria filtering, sorting, and pagination."""
    now = datetime.now(timezone.utc)

    h1 = Hackathon(
        id=uuid.uuid4(),
        title="Global AI Agents Hackathon",
        slug="global-ai-agents-hackathon",
        description="Build multi-agent workflows with Python and FastAPI",
        organizer="AI Frontier Labs",
        country="India",
        location="Bangalore",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        registration_deadline=now + timedelta(days=10),
        is_timezone_known=True,
        themes=["AI", "Agents"],
        technologies=["Python", "FastAPI"],
        min_team_size=1,
        max_team_size=4,
    )
    h2 = Hackathon(
        id=uuid.uuid4(),
        title="Web3 Climate Summit",
        slug="web3-climate-summit",
        description="Decentralized environmental solutions",
        organizer="Green Chain",
        country="Germany",
        location="Berlin",
        participation_mode=ParticipationMode.OFFLINE,
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        registration_deadline=now + timedelta(days=5),
        is_timezone_known=True,
        themes=["Climate", "Web3"],
        technologies=["Solidity", "TypeScript"],
        min_team_size=2,
        max_team_size=5,
    )
    h3_unverified = Hackathon(
        id=uuid.uuid4(),
        title="Spam Fake Hackathon",
        slug="spam-fake-hackathon",
        verification_status=VerificationStatus.UNVERIFIED,
        min_team_size=3,
        max_team_size=5,
    )

    session.add_all([h1, h2, h3_unverified])
    session.commit()

    # 1. Search keyword 'Agents'
    res = client.get("/api/v1/hackathons?q=Agents")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "Global AI Agents Hackathon"

    # 2. Filter by verification status (verified only)
    res = client.get("/api/v1/hackathons?verification_status=verified")
    assert res.status_code == 200
    assert res.json()["total"] == 2  # h3_unverified excluded

    # 3. Filter by country and mode
    res = client.get("/api/v1/hackathons?country=India&participation_mode=online")
    assert res.status_code == 200
    assert res.json()["total"] == 1
    assert res.json()["items"][0]["country"] == "India"

    # 4. Filter by team size: solo allowed (size 1)
    res = client.get("/api/v1/hackathons?team_size=1")
    assert res.status_code == 200
    assert res.json()["total"] == 1
    assert res.json()["items"][0]["title"] == "Global AI Agents Hackathon"

    # 5. Sorting by nearest deadline (h2 deadline is +5 days, h1 is +10 days)
    res = client.get("/api/v1/hackathons?verification_status=verified&sort_by=deadline_asc")
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 2
    assert items[0]["title"] == "Web3 Climate Summit"
    assert items[1]["title"] == "Global AI Agents Hackathon"

    # 6. Pagination
    res = client.get("/api/v1/hackathons?verification_status=verified&page=1&page_size=1")
    assert res.status_code == 200
    paged = res.json()
    assert len(paged["items"]) == 1
    assert paged["total"] == 2
    assert paged["total_pages"] == 2


def test_public_hackathon_detail_and_404(client: TestClient, session: Session):
    """GET /api/v1/hackathons/{id} returns details or 404 for missing records."""
    h_id = uuid.uuid4()
    h = Hackathon(
        id=h_id,
        title="San Francisco AI Cup",
        slug="sf-ai-cup",
        description="Premier AI competition",
        organizer="SF Tech",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
    )
    session.add(h)
    session.commit()

    # Valid ID lookup
    res = client.get(f"/api/v1/hackathons/{h_id}")
    assert res.status_code == 200
    data = res.json()
    assert data["title"] == "San Francisco AI Cup"
    assert data["id"] == str(h_id)

    # Missing ID returns 404
    missing_id = uuid.uuid4()
    res_404 = client.get(f"/api/v1/hackathons/{missing_id}")
    assert res_404.status_code == 404
    assert "was not found" in res_404.json()["error"]["message"]

    # Malformed UUID returns 422
    res_422 = client.get("/api/v1/hackathons/invalid-uuid-string")
    assert res_422.status_code == 422


def test_public_filter_options_endpoint(client: TestClient, session: Session):
    """GET /api/v1/hackathons/filters returns dynamically aggregated filter lists."""
    h = Hackathon(
        id=uuid.uuid4(),
        title="Tokyo Robotics Challenge",
        slug="tokyo-robotics-challenge",
        country="Japan",
        participation_mode=ParticipationMode.OFFLINE,
        event_status=EventStatus.UPCOMING,
        registration_status=RegistrationStatus.OPEN,
        verification_status=VerificationStatus.VERIFIED,
        themes=["Robotics", "Hardware"],
        technologies=["C++", "ROS"],
    )
    session.add(h)
    session.commit()

    res = client.get("/api/v1/hackathons/filters")
    assert res.status_code == 200
    data = res.json()
    assert "Japan" in data["countries"]
    assert "offline" in data["participation_modes"]
    assert "Robotics" in data["themes"]
    assert "C++" in data["technologies"]
    assert data["total_active_hackathons"] >= 1


# ─────────────────────────────────────────────────────────────
# 2. Step 5B: Owner Personalization Tests
# ─────────────────────────────────────────────────────────────

def test_preferences_requires_owner_authentication(client: TestClient, auth_headers: dict):
    """Owner preferences endpoints must fail without valid credentials."""
    # Unauthenticated GET
    res_get = client.get("/api/v1/preferences")
    assert res_get.status_code == 401

    # Invalid credential returns 403 Forbidden
    res_invalid = client.get("/api/v1/preferences", headers={"X-Owner-Key": "wrong-secret"})
    assert res_invalid.status_code == 403

    # Unauthenticated PUT
    res_put = client.put("/api/v1/preferences", json={"country": "India"})
    assert res_put.status_code == 401


def test_preferences_get_and_update(client: TestClient, auth_headers: dict):
    """Owner can retrieve and update preferences."""
    # 1. Initial GET creates default profile
    res_get = client.get("/api/v1/preferences", headers=auth_headers)
    assert res_get.status_code == 200
    initial_pref = res_get.json()
    assert "user_id" in initial_pref

    # 2. PUT updates fields
    payload = {
        "country": "Singapore",
        "preferred_location": "Central",
        "education_level": "graduate",
        "degree_field": "Artificial Intelligence",
        "skills": ["Python", "PyTorch", "Rust"],
        "themes": ["AI", "Security"],
        "online_offline_preference": "online",
        "team_size_min": 1,
        "team_size_max": 3,
        "experience_level": "advanced",
    }
    res_put = client.put("/api/v1/preferences", json=payload, headers=auth_headers)
    assert res_put.status_code == 200
    updated = res_put.json()
    assert updated["country"] == "Singapore"
    assert updated["education_level"] == "graduate"
    assert "Rust" in updated["technologies"]
    assert updated["online_offline_preference"] == "online"
    assert updated["team_size_max"] == 3


# ─────────────────────────────────────────────────────────────
# 3. Step 5B: Eligibility Engine Tests
# ─────────────────────────────────────────────────────────────

def test_eligibility_closed_registration():
    """A closed hackathon is strictly INELIGIBLE."""
    evaluator = EligibilityService()
    h = Hackathon(
        id=uuid.uuid4(),
        title="Expired Event",
        slug="expired-event",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.CLOSED,
        verification_status=VerificationStatus.VERIFIED,
    )
    status, reasons = evaluator.evaluate(h, preference=None)
    assert status == EligibilityStatus.INELIGIBLE
    assert any("closed" in f.lower() for f in reasons["failed_checks"])


def test_eligibility_passed_utc_deadline():
    """A hackathon with verified UTC deadline in the past is strictly INELIGIBLE."""
    evaluator = EligibilityService()
    past_time = datetime.now(timezone.utc) - timedelta(days=2)
    h = Hackathon(
        id=uuid.uuid4(),
        title="Past Deadline Event",
        slug="past-deadline-event",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        registration_deadline=past_time,
        is_timezone_known=True,  # Authoritative UTC
        verification_status=VerificationStatus.VERIFIED,
    )
    status, reasons = evaluator.evaluate(h, preference=None)
    assert status == EligibilityStatus.INELIGIBLE
    assert any("passed" in f.lower() for f in reasons["failed_checks"])


def test_eligibility_unknown_timezone_deadline_stays_unknown():
    """An unverified timezone deadline must NEVER fabricate an authoritative decision."""
    evaluator = EligibilityService()
    arbitrary_time = datetime.now(timezone.utc) - timedelta(hours=1)
    h = Hackathon(
        id=uuid.uuid4(),
        title="Unverified Timezone Event",
        slug="unverified-timezone-event",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        registration_deadline=arbitrary_time,
        is_timezone_known=False,  # Unverified timezone
        verification_status=VerificationStatus.VERIFIED,
    )
    status, reasons = evaluator.evaluate(h, preference=None)
    # Must be UNKNOWN, never INELIGIBLE or ELIGIBLE
    assert status == EligibilityStatus.UNKNOWN
    assert any("timezone is unknown" in u.lower() for u in reasons["unknown_checks"])


def test_eligibility_mode_and_education_rules():
    """Verifies strict format and student level eligibility checking."""
    evaluator = EligibilityService()

    pref = UserPreference(
        user_id=uuid.uuid4(),
        country="India",
        online_offline_preference=OnlineOfflinePreference.ONLINE,
        education_level=EducationLevel.OTHER,
        team_size_min=1,
        team_size_max=2,
    )

    # 1. Hackathon is strictly offline -> user wants online only -> INELIGIBLE
    h_offline = Hackathon(
        id=uuid.uuid4(),
        title="Offline Paris Hackathon",
        slug="offline-paris",
        participation_mode=ParticipationMode.OFFLINE,
        registration_status=RegistrationStatus.OPEN,
        verification_status=VerificationStatus.VERIFIED,
    )
    status_mode, reasons_mode = evaluator.evaluate(h_offline, pref)
    assert status_mode == EligibilityStatus.INELIGIBLE
    assert any("prefers online only" in f for f in reasons_mode["failed_checks"])

    # 2. Hackathon is for college students only -> user is working professional -> INELIGIBLE
    h_college = Hackathon(
        id=uuid.uuid4(),
        title="University Hackathon",
        slug="university-hackathon",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        eligibility_text="Open to college and university students only.",
        verification_status=VerificationStatus.VERIFIED,
    )
    status_edu, reasons_edu = evaluator.evaluate(h_college, pref)
    assert status_edu == EligibilityStatus.INELIGIBLE
    assert any("university/college students only" in f for f in reasons_edu["failed_checks"])


def test_eligibility_fully_eligible_case():
    """When all known criteria are satisfied, status is ELIGIBLE."""
    evaluator = EligibilityService()
    now = datetime.now(timezone.utc)

    pref = UserPreference(
        user_id=uuid.uuid4(),
        country="India",
        online_offline_preference=OnlineOfflinePreference.ONLINE,
        education_level=EducationLevel.UNDERGRADUATE,
        team_size_min=1,
        team_size_max=4,
    )

    h_open = Hackathon(
        id=uuid.uuid4(),
        title="Open Global AI Hack",
        slug="open-global-ai-hack",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        registration_deadline=now + timedelta(days=20),
        is_timezone_known=True,
        min_team_size=1,
        max_team_size=4,
        eligibility_text="Open to all undergraduate students worldwide.",
        verification_status=VerificationStatus.VERIFIED,
    )
    status, reasons = evaluator.evaluate(h_open, pref)
    assert status == EligibilityStatus.ELIGIBLE
    assert len(reasons["failed_checks"]) == 0
    assert len(reasons["unknown_checks"]) == 0


# ─────────────────────────────────────────────────────────────
# 4. Step 5B: Relevance Scoring and Recommendations Endpoints
# ─────────────────────────────────────────────────────────────

def test_recommendations_workflow(client: TestClient, session: Session, auth_headers: dict):
    """Full recommendation workflow: refresh calculation, listing with scores, and detail view."""
    now = datetime.now(timezone.utc)

    # 1. Set owner preferences
    client.put(
        "/api/v1/preferences",
        json={
            "country": "India",
            "skills": ["Python", "FastAPI", "Machine Learning"],
            "themes": ["AI", "Healthcare"],
            "online_offline_preference": "online",
            "education_level": "undergraduate",
            "team_size_min": 1,
            "team_size_max": 4,
        },
        headers=auth_headers,
    )

    # 2. Create sample hackathons in DB
    h_strong = Hackathon(
        id=uuid.uuid4(),
        title="AI Healthcare Summit Hack",
        slug="ai-healthcare-summit",
        description="Build machine learning medical diagnostics",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        registration_deadline=now + timedelta(days=15),
        is_timezone_known=True,
        themes=["AI", "Healthcare"],
        technologies=["Python", "FastAPI"],
        min_team_size=1,
        max_team_size=4,
        verification_status=VerificationStatus.VERIFIED,
    )
    h_weak = Hackathon(
        id=uuid.uuid4(),
        title="Gaming Unity Jam",
        slug="gaming-unity-jam",
        description="Create 3D games with C# and Unity",
        participation_mode=ParticipationMode.OFFLINE,
        registration_status=RegistrationStatus.OPEN,
        registration_deadline=now + timedelta(days=10),
        is_timezone_known=True,
        themes=["Gaming"],
        technologies=["C#", "Unity"],
        min_team_size=2,
        max_team_size=5,
        verification_status=VerificationStatus.VERIFIED,
    )

    session.add_all([h_strong, h_weak])
    session.commit()

    # 3. POST /api/v1/recommendations/refresh
    res_refresh = client.post("/api/v1/recommendations/refresh", headers=auth_headers)
    assert res_refresh.status_code == 200
    refresh_data = res_refresh.json()
    assert refresh_data["total_evaluated"] >= 2
    assert refresh_data["matches_created_or_updated"] >= 2

    # 4. GET /api/v1/recommendations (sorted by score_desc)
    res_list = client.get("/api/v1/recommendations?sort_by=score_desc", headers=auth_headers)
    assert res_list.status_code == 200
    recs = res_list.json()["items"]
    assert len(recs) >= 2

    # h_strong matches AI + Healthcare + Python + FastAPI => highest score
    top_match = recs[0]
    assert top_match["hackathon"]["title"] == "AI Healthcare Summit Hack"
    assert top_match["relevance_score"] >= 0.75
    assert top_match["eligibility_status"] == "eligible"
    assert top_match["ai_explanation"] is not None
    assert "score_breakdown" in top_match

    # 5. GET /api/v1/recommendations/{id}
    rec_id = top_match["id"]
    res_detail = client.get(f"/api/v1/recommendations/{rec_id}", headers=auth_headers)
    assert res_detail.status_code == 200
    assert res_detail.json()["id"] == rec_id

    # 6. Missing recommendation ID returns 404
    res_missing = client.get(f"/api/v1/recommendations/{uuid.uuid4()}", headers=auth_headers)
    assert res_missing.status_code == 404


def test_ai_fallback_provider():
    """FallbackAIProvider generates clear explanation without network or external dependencies."""
    provider = FallbackAIProvider()
    explanation = provider.generate_explanation(
        hackathon_title="Global AI Challenge",
        description="Test description",
        matched_themes=["AI", "Developer Tools"],
        matched_technologies=["Python", "FastAPI"],
        eligibility_status="eligible",
        eligibility_summary="Meets all requirements.",
        score=0.88,
        score_breakdown={"theme_similarity": 0.9, "tech_similarity": 0.9},
    )
    assert "Global AI Challenge" in explanation
    assert "88%" in explanation
    assert "ELIGIBLE" in explanation
    assert "Python" in explanation
