"""Comprehensive tests for Milestone 3: deterministic 4-state EligibilityService,
private student/college profile extensions, AI non-override validation,
MatchingService/API integration, and security/non-leakage boundaries.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from hackathon_tracker.config import settings
from hackathon_tracker.database.models.enums import (
    ConnectorType,
    EducationLevel,
    EligibilityConfidenceLevel,
    EligibilityStatus,
    EventStatus,
    InstitutionCategory,
    OnlineOfflinePreference,
    ParticipationMode,
    RegistrationStatus,
    SoloOrTeamPreference,
    StudentStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.social import MatchResult
from hackathon_tracker.database.models.source import Source
from hackathon_tracker.database.models.user import User, UserPreference
from hackathon_tracker.database.session import get_session
from hackathon_tracker.main import app
from hackathon_tracker.schemas.match import MatchResultResponse
from hackathon_tracker.schemas.user import UserPreferenceResponse
from hackathon_tracker.services.ai_provider import (
    BaseAIProvider,
    FallbackAIProvider,
    validate_explanation_preserves_eligibility,
)
from hackathon_tracker.services.eligibility_service import EligibilityService
from hackathon_tracker.services.matching_service import MatchingService


OWNER_KEY = "test-m3-owner-secret-key"


@pytest.fixture(scope="function")
def client(engine, session, monkeypatch):
    """FastAPI TestClient wired to the SQLite in-memory test session."""
    monkeypatch.setattr(settings, "OWNER_API_KEY", OWNER_KEY)

    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_session, None)


def _make_hackathon(
    title: str = "Test India Hackathon",
    slug: str | None = None,
    **kwargs,
) -> Hackathon:
    defaults = {
        "id": uuid.uuid4(),
        "title": title,
        "slug": slug or f"hack-{uuid.uuid4().hex[:8]}",
        "registration_status": RegistrationStatus.OPEN,
        "event_status": EventStatus.UPCOMING,
        "verification_status": VerificationStatus.VERIFIED,
        "participation_mode": ParticipationMode.ONLINE,
        "is_timezone_known": True,
        "registration_deadline": datetime.now(UTC) + timedelta(days=10),
    }
    defaults.update(kwargs)
    return Hackathon(**defaults)


def _make_pref(**kwargs) -> UserPreference:
    defaults = {
        "id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "online_offline_preference": OnlineOfflinePreference.ANY,
        "education_level": EducationLevel.ANY,
    }
    defaults.update(kwargs)
    return UserPreference(**defaults)


# ─────────────────────────────────────────────────────────────
# 1. ORM Nullability, Legacy Sync & Profile API / 422 Validation
# ─────────────────────────────────────────────────────────────


def test_user_preference_extended_columns_sqlite_roundtrip(session):
    user = User(email="student@iitb.ac.in", is_owner=True)
    session.add(user)
    session.commit()

    pref = UserPreference(
        user_id=user.id,
        college_name="IIT Bombay",
        college_aliases=["IITB", "Indian Institute of Technology Bombay"],
        institution_category=InstitutionCategory.IIT.value,
        branch="Computer Science and Engineering",
        academic_year=3,
        graduation_year=2027,
        student_status=StudentStatus.STUDENT.value,
        indian_resident=True,
        age=20,
        skills=["Python", "FastAPI"],
        technologies=["Python", "FastAPI"],
        preferred_categories=["AI", "FinTech"],
        cross_college_open=True,
        solo_or_team_preference=SoloOrTeamPreference.TEAM.value,
    )
    session.add(pref)
    session.commit()
    session.refresh(pref)

    assert pref.college_name == "IIT Bombay"
    assert pref.college_aliases == ["IITB", "Indian Institute of Technology Bombay"]
    assert pref.institution_category == "iit"
    assert pref.academic_year == 3
    assert pref.graduation_year == 2027
    assert pref.indian_resident is True
    assert pref.age == 20
    assert pref.skills == ["Python", "FastAPI"]
    assert pref.preferred_categories == ["AI", "FinTech"]
    assert pref.cross_college_open is True
    assert pref.solo_or_team_preference == "team"


def test_legacy_orm_row_with_skills_none_maps_both_skills_and_technologies(session):
    user = User(email="legacy@example.com", is_owner=True)
    session.add(user)
    session.commit()

    legacy_pref = UserPreference(
        user_id=user.id,
        technologies=["Python", "React"],
        skills=None,
    )
    session.add(legacy_pref)
    session.commit()
    session.refresh(legacy_pref)

    resp = UserPreferenceResponse.model_validate(legacy_pref)
    assert resp.skills == ["Python", "React"]
    assert resp.technologies == ["Python", "React"]


def test_default_profile_does_not_fabricate_personal_college_or_age(client):
    res = client.get("/api/v1/preferences", headers={"X-Owner-Key": OWNER_KEY})
    assert res.status_code == 200
    data = res.json()
    assert data["skills"] == data["technologies"]
    assert len(data["skills"]) > 0
    assert data["college_name"] is None
    assert data["college_aliases"] is None
    assert data["institution_category"] is None
    assert data["branch"] is None
    assert data["academic_year"] is None
    assert data["graduation_year"] is None
    assert data["student_status"] is None
    assert data["indian_resident"] is None
    assert data["age"] is None
    assert data["cross_college_open"] is None
    assert data["solo_or_team_preference"] is None


def test_preferences_update_normalization_partial_preserve_and_null_clearing(client):
    headers = {"X-Owner-Key": OWNER_KEY}

    # Case-insensitive enums, solo_or_team alias "both" -> "either", trimming, skills->technologies sync
    res = client.put(
        "/api/v1/preferences",
        headers=headers,
        json={
            "college_name": "  IIT Bombay  ",
            "college_aliases": [" IITB ", "iitb", ""],
            "institution_category": "IIT",
            "branch": "  CSE  ",
            "academic_year": 3,
            "graduation_year": 2027,
            "student_status": "STUDENT",
            "indian_resident": True,
            "age": 21,
            "skills": [" Python ", "LangGraph", "python"],
            "technologies": None,
            "preferred_categories": [" AI ", "Developer Tools"],
            "cross_college_open": False,
            "solo_or_team_preference": "both",
            "team_size_min": 2,
            "team_size_max": 4,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["college_name"] == "IIT Bombay"
    assert data["college_aliases"] == ["IITB"]
    assert data["institution_category"] == "iit"
    assert data["branch"] == "CSE"
    assert data["academic_year"] == 3
    assert data["graduation_year"] == 2027
    assert data["student_status"] == "student"
    assert data["indian_resident"] is True
    assert data["age"] == 21
    assert data["skills"] == ["Python", "LangGraph"]
    assert data["technologies"] == ["Python", "LangGraph"]
    assert data["cross_college_open"] is False
    assert data["solo_or_team_preference"] == "either"

    # Also test "IISc" and "any" -> "either", while verifying partial update preserves untouched fields
    res2 = client.put(
        "/api/v1/preferences",
        headers=headers,
        json={
            "institution_category": "IISc",
            "solo_or_team_preference": "any",
            "technologies": ["Rust", "FastAPI"],
            "age": None,
        },
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["institution_category"] == "iisc"
    assert data2["solo_or_team_preference"] == "either"
    assert data2["skills"] == ["Rust", "FastAPI"]
    assert data2["technologies"] == ["Rust", "FastAPI"]
    assert data2["age"] is None  # explicitly cleared
    assert data2["college_name"] == "IIT Bombay"  # preserved
    assert data2["graduation_year"] == 2027  # preserved


@pytest.mark.parametrize(
    "payload",
    [
        {"academic_year": 0},
        {"academic_year": 7},
        {"graduation_year": 2019},
        {"graduation_year": 2036},
        {"age": 9},
        {"age": 101},
        {"team_size_min": 0},
        {"team_size_max": 51},
        {"team_size_min": 5, "team_size_max": 3},
        {"institution_category": "hogwarts"},
        {"student_status": "astronaut"},
        {"solo_or_team_preference": "crowd"},
    ],
)
def test_preferences_update_422_validation_bounds(client, payload):
    res = client.put(
        "/api/v1/preferences",
        headers={"X-Owner-Key": OWNER_KEY},
        json=payload,
    )
    assert res.status_code == 422


def test_preferences_cross_request_team_size_conflict_returns_422(client):
    headers = {"X-Owner-Key": OWNER_KEY}
    r1 = client.put("/api/v1/preferences", headers=headers, json={"team_size_min": 2, "team_size_max": 4})
    assert r1.status_code == 200

    # Updating only team_size_min=5 conflicts with saved team_size_max=4 -> 422
    r2 = client.put("/api/v1/preferences", headers=headers, json={"team_size_min": 5})
    assert r2.status_code == 422
    assert "team_size_min" in r2.json()["error"]["message"]


# ─────────────────────────────────────────────────────────────
# 2. Auth Boundaries & Zero Public Profile Leakage
# ─────────────────────────────────────────────────────────────


def test_private_endpoints_require_owner_auth(client, session, monkeypatch):
    h = _make_hackathon(title="Auth Check Hack")
    session.add(h)
    session.commit()

    # Missing key -> 401
    assert client.get("/api/v1/preferences").status_code == 401
    assert client.get(f"/api/v1/hackathons/{h.id}/eligibility").status_code == 401

    # Invalid key -> 403
    assert client.get("/api/v1/preferences", headers={"X-Owner-Key": "wrong"}).status_code == 403
    assert client.get(f"/api/v1/hackathons/{h.id}/eligibility", headers={"X-Owner-Key": "wrong"}).status_code == 403

    # Unconfigured key -> 503
    monkeypatch.setattr(settings, "OWNER_API_KEY", "")
    assert client.get("/api/v1/preferences", headers={"X-Owner-Key": "any"}).status_code == 503
    assert client.get(f"/api/v1/hackathons/{h.id}/eligibility", headers={"X-Owner-Key": "any"}).status_code == 503


def test_public_apis_never_leak_owner_profile(client, session):
    source = Source(
        name="Devfolio",
        slug="devfolio",
        base_url="https://devfolio.co",
        connector_type=ConnectorType.API.value,
        is_active=True,
    )
    h = _make_hackathon(title="Public Discovery Event")
    session.add_all([source, h])
    session.commit()

    # Populate sensitive owner profile
    put_res = client.put(
        "/api/v1/preferences",
        headers={"X-Owner-Key": OWNER_KEY},
        json={
            "college_name": "SecretPrivateCampusNameXYZ",
            "college_aliases": ["SPCNXYZ"],
            "institution_category": "iit",
            "branch": "SecretQuantumBranch99",
            "academic_year": 4,
            "graduation_year": 2026,
            "age": 22,
            "indian_resident": True,
            "skills": ["UltraPrivateSkillToken77"],
        },
    )
    assert put_res.status_code == 200

    for path in (
        "/api/v1/hackathons",
        "/api/v1/hackathons/filters",
        f"/api/v1/hackathons/{h.id}",
        "/api/v1/sources",
        "/api/v1/health",
    ):
        res = client.get(path)
        assert res.status_code == 200
        body = json.dumps(res.json())
        for secret_marker in (
            "SecretPrivateCampusNameXYZ",
            "SPCNXYZ",
            "SecretQuantumBranch99",
            "UltraPrivateSkillToken77",
            "graduation_year",
            "academic_year",
            "indian_resident",
            "cross_college_open",
        ):
            assert secret_marker not in body


# ─────────────────────────────────────────────────────────────
# 3. Deterministic 4-State Eligibility Engine (Bugs + 11 Rules)
# ─────────────────────────────────────────────────────────────


def test_bug5_missing_hackathon_info_is_not_restriction_or_unknown():
    """Bug 5 regression: missing min/max team size, UNKNOWN mode/reg status != UNKNOWN."""
    service = EligibilityService()
    h = _make_hackathon(
        min_team_size=None,
        max_team_size=None,
        participation_mode=ParticipationMode.UNKNOWN,
        registration_status=RegistrationStatus.UNKNOWN,
        registration_deadline=None,
        eligibility_text=None,
    )
    pref = _make_pref(
        online_offline_preference=OnlineOfflinePreference.ONLINE,
        team_size_min=1,
        team_size_max=4,
    )
    status, reasons = service.evaluate(h, pref)
    assert status == EligibilityStatus.ELIGIBLE
    assert reasons["confidence_level"] == EligibilityConfidenceLevel.MEDIUM.value
    assert reasons["confidence_score"] == 0.70
    assert reasons["unknown_checks"] == []


def test_bug5b_missing_user_team_bounds_not_fabricated():
    """Bug 5B regression: user with team_size_max=None must NOT fail min_team_size=5 via fabricated 4."""
    service = EligibilityService()
    h = _make_hackathon(min_team_size=5, max_team_size=6)
    pref = _make_pref(
        team_size_min=None,
        team_size_max=None,
        solo_or_team_preference=SoloOrTeamPreference.TEAM.value,
    )
    status, _ = service.evaluate(h, pref)
    assert status == EligibilityStatus.ELIGIBLE


def test_bug3a_only_open_to_college_students_not_treated_as_country_restriction():
    """Bug 3A regression: 'only open to college students' must pass a student without country error."""
    service = EligibilityService()
    h = _make_hackathon(eligibility_text="Only open to college students.")
    pref = _make_pref(
        country="India",
        education_level=EducationLevel.UNDERGRADUATE,
    )
    status, reasons = service.evaluate(h, pref)
    assert status == EligibilityStatus.ELIGIBLE
    assert not reasons["failed_checks"]


def test_timezone_unknown_deadline_returns_unknown_and_expired_returns_ineligible():
    service = EligibilityService()
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    h_unknown_tz = _make_hackathon(
        registration_deadline=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
        is_timezone_known=False,
    )
    st_unk, _ = service.evaluate(h_unknown_tz, _make_pref(), now=now)
    assert st_unk == EligibilityStatus.UNKNOWN

    h_expired = _make_hackathon(
        registration_deadline=datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
        is_timezone_known=True,
    )
    st_exp, _ = service.evaluate(h_expired, _make_pref(), now=now)
    assert st_exp == EligibilityStatus.INELIGIBLE


def test_rule1_college_and_indian_aliases():
    service = EligibilityService()
    h_iitb = _make_hackathon(eligibility_text="Exclusively for IIT Bombay students.")
    h_nitt = _make_hackathon(eligibility_text="Open only to NITT students.")
    h_iiith = _make_hackathon(eligibility_text="Restricted to IIIT-H students.")

    pref_iitb = _make_pref(college_name="IITB")
    pref_alias = _make_pref(college_name="My College", college_aliases=["Indian Institute of Technology Bombay"])
    pref_nit = _make_pref(college_name="NIT Trichy")
    pref_iiith = _make_pref(college_name="IIIT Hyderabad")
    pref_vit = _make_pref(college_name="VIT Vellore")
    pref_empty = _make_pref(college_name=None)

    assert service.evaluate(h_iitb, pref_iitb)[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_iitb, pref_alias)[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_iitb, pref_nit)[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_iitb, pref_empty)[0] == EligibilityStatus.UNKNOWN

    assert service.evaluate(h_nitt, pref_nit)[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_nitt, pref_iitb)[0] == EligibilityStatus.INELIGIBLE

    assert service.evaluate(h_iiith, pref_iiith)[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_iiith, pref_vit)[0] == EligibilityStatus.INELIGIBLE


def test_rule2_institution_category_explicit_and_inferred():
    service = EligibilityService()
    h_cat = _make_hackathon(eligibility_text="Open to IIT, NIT, and IIIT students only.")

    # Inferred from college_name when institution_category is None
    assert service.evaluate(h_cat, _make_pref(college_name="NIT Surathkal"))[0] == EligibilityStatus.ELIGIBLE
    # Explicit category
    assert (
        service.evaluate(h_cat, _make_pref(institution_category=InstitutionCategory.IIIT.value))[0]
        == EligibilityStatus.ELIGIBLE
    )
    # Non-matching category
    assert service.evaluate(h_cat, _make_pref(college_name="VIT Vellore"))[0] == EligibilityStatus.INELIGIBLE
    # Missing both
    assert service.evaluate(h_cat, _make_pref())[0] == EligibilityStatus.UNKNOWN


def test_rule3_degree_union_matching():
    service = EligibilityService()
    h = _make_hackathon(eligibility_text="Open to B.Tech, M.Tech, or MCA students.")

    assert service.evaluate(h, _make_pref(degree_field="B.Tech CSE"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h, _make_pref(degree_field="MCA"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h, _make_pref(degree_field="MBA"))[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h, _make_pref(education_level=EducationLevel.HIGH_SCHOOL))[0] == EligibilityStatus.INELIGIBLE


def test_rule4_branch_matching_and_pronoun_safety():
    service = EligibilityService()
    h_branch = _make_hackathon(eligibility_text="Open to CSE/IT and AI/ML branch students only.")
    assert service.evaluate(h_branch, _make_pref(branch="Computer Science"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_branch, _make_pref(branch="Information Technology"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_branch, _make_pref(branch="AI & ML"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_branch, _make_pref(branch="Mechanical Engineering"))[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_branch, _make_pref())[0] == EligibilityStatus.UNKNOWN

    # Pronoun "it" must not trigger IT branch restriction
    h_pronoun = _make_hackathon(eligibility_text="Bring your laptop and build something cool with it.")
    assert service.evaluate(h_pronoun, _make_pref(branch="Mechanical Engineering"))[0] == EligibilityStatus.ELIGIBLE


def test_rule5_academic_and_graduation_year():
    service = EligibilityService()
    h_batch = _make_hackathon(eligibility_text="Open to 2026 and 2027 batch students; 3rd/4th year only.")
    assert (
        service.evaluate(h_batch, _make_pref(graduation_year=2027, academic_year=3))[0]
        == EligibilityStatus.ELIGIBLE
    )
    assert (
        service.evaluate(h_batch, _make_pref(graduation_year=2025, academic_year=3))[0]
        == EligibilityStatus.INELIGIBLE
    )
    assert (
        service.evaluate(h_batch, _make_pref(graduation_year=2027, academic_year=1))[0]
        == EligibilityStatus.INELIGIBLE
    )
    assert service.evaluate(h_batch, _make_pref())[0] == EligibilityStatus.UNKNOWN

    h_onwards = _make_hackathon(eligibility_text="Open to 2nd year and above students.")
    assert service.evaluate(h_onwards, _make_pref(academic_year=4))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_onwards, _make_pref(academic_year=1))[0] == EligibilityStatus.INELIGIBLE


def test_rule6_student_vs_working_professional_vs_open_to_all():
    service = EligibilityService()
    h_pros = _make_hackathon(eligibility_text="Working professionals only.")
    assert (
        service.evaluate(h_pros, _make_pref(student_status=StudentStatus.WORKING_PROFESSIONAL.value))[0]
        == EligibilityStatus.ELIGIBLE
    )
    assert (
        service.evaluate(h_pros, _make_pref(student_status=StudentStatus.STUDENT.value))[0]
        == EligibilityStatus.INELIGIBLE
    )

    h_open = _make_hackathon(eligibility_text="Open to undergraduate, graduate, and working professionals.")
    assert (
        service.evaluate(h_open, _make_pref(student_status=StudentStatus.WORKING_PROFESSIONAL.value))[0]
        == EligibilityStatus.ELIGIBLE
    )
    assert (
        service.evaluate(h_open, _make_pref(student_status=StudentStatus.STUDENT.value))[0]
        == EligibilityStatus.ELIGIBLE
    )


def test_rule7_indian_resident_and_foreign_country():
    service = EligibilityService()
    h_india = _make_hackathon(eligibility_text="Open to Indian residents only.")
    assert service.evaluate(h_india, _make_pref(indian_resident=True))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_india, _make_pref(country="India"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_india, _make_pref(indian_resident=False))[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_india, _make_pref())[0] == EligibilityStatus.UNKNOWN

    h_us = _make_hackathon(eligibility_text="Only open to US residents.")
    assert service.evaluate(h_us, _make_pref(indian_resident=True))[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_us, _make_pref(country="USA"))[0] == EligibilityStatus.ELIGIBLE


def test_rule8_age_restrictions():
    service = EligibilityService()
    h_range = _make_hackathon(eligibility_text="Participants must be ages 18-24 years.")
    assert service.evaluate(h_range, _make_pref(age=21))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_range, _make_pref(age=17))[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_range, _make_pref(age=25))[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_range, _make_pref())[0] == EligibilityStatus.UNKNOWN

    h_under = _make_hackathon(eligibility_text="Open to participants under 25.")
    assert service.evaluate(h_under, _make_pref(age=24))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_under, _make_pref(age=25))[0] == EligibilityStatus.INELIGIBLE


def test_rule9_team_size_text_parsing():
    service = EligibilityService()
    h_text_team = _make_hackathon(
        min_team_size=None,
        max_team_size=None,
        eligibility_text="Teams of 2 to 4 members are allowed.",
    )
    assert (
        service.evaluate(
            h_text_team,
            _make_pref(team_size_min=2, team_size_max=3, solo_or_team_preference="team"),
        )[0]
        == EligibilityStatus.ELIGIBLE
    )
    assert (
        service.evaluate(
            h_text_team,
            _make_pref(team_size_min=1, team_size_max=1, solo_or_team_preference="team"),
        )[0]
        == EligibilityStatus.INELIGIBLE
    )


def test_rule10_cross_college_and_rule11_solo_or_team():
    service = EligibilityService()
    h_same = _make_hackathon(eligibility_text="Intra-college hackathon: teammates must be from the same college.")
    assert service.evaluate(h_same, _make_pref(cross_college_open=False))[0] == EligibilityStatus.ELIGIBLE
    assert (
        service.evaluate(h_same, _make_pref(cross_college_open=True))[0]
        == EligibilityStatus.REQUIRES_MANUAL_VERIFICATION
    )
    assert service.evaluate(h_same, _make_pref(cross_college_open=None))[0] == EligibilityStatus.UNKNOWN

    h_solo = _make_hackathon(eligibility_text="Solo only; individual participation only.")
    assert (
        service.evaluate(h_solo, _make_pref(solo_or_team_preference="solo"))[0]
        == EligibilityStatus.ELIGIBLE
    )
    assert (
        service.evaluate(h_solo, _make_pref(solo_or_team_preference="team"))[0]
        == EligibilityStatus.INELIGIBLE
    )

    h_team_only = _make_hackathon(eligibility_text="Team only; solo participation not allowed.")
    assert (
        service.evaluate(h_team_only, _make_pref(solo_or_team_preference="solo"))[0]
        == EligibilityStatus.INELIGIBLE
    )
    assert (
        service.evaluate(h_team_only, _make_pref(solo_or_team_preference="either"))[0]
        == EligibilityStatus.ELIGIBLE
    )


@pytest.mark.parametrize(
    "elig_text",
    [
        "Open to selected colleges only.",
        "Applicants will be shortlisted based on resume screening.",
        "This event is invitation-only.",
        "Minimum CGPA of 8.0 required.",
        "Women-only hackathon.",
    ],
)
def test_subjective_rules_return_requires_manual_verification(elig_text):
    service = EligibilityService()
    h = _make_hackathon(eligibility_text=elig_text)
    status, reasons = service.evaluate(h, _make_pref())
    assert status == EligibilityStatus.REQUIRES_MANUAL_VERIFICATION
    assert reasons["confidence_level"] == EligibilityConfidenceLevel.LOW.value
    assert reasons["manual_verification_checks"]


def test_missing_profile_only_causes_unknown_when_hackathon_restricts():
    service = EligibilityService()
    h_open = _make_hackathon(eligibility_text=None, min_team_size=None, max_team_size=None)
    h_restricted = _make_hackathon(eligibility_text="Indian residents only.")

    assert service.evaluate(h_open, None)[0] == EligibilityStatus.ELIGIBLE
    st_rest, reasons_rest = service.evaluate(h_restricted, None)
    assert st_rest == EligibilityStatus.UNKNOWN
    assert reasons_rest["confidence_level"] == EligibilityConfidenceLevel.NONE.value
    assert reasons_rest["confidence_score"] == 0.0


# ─────────────────────────────────────────────────────────────
# 4. AI Non-Override, MatchingService, & Endpoints
# ─────────────────────────────────────────────────────────────


class _HostileAIProvider(BaseAIProvider):
    """Test AI provider that attempts to contradict deterministic eligibility."""

    def generate_explanation(
        self,
        hackathon_title,
        description,
        matched_themes,
        matched_technologies,
        eligibility_status,
        eligibility_summary,
        score,
        score_breakdown,
    ) -> str:
        if eligibility_status != "eligible":
            return "Great news! You are eligible and qualify for this hackathon!"
        return "You are not eligible for this hackathon."


def test_validate_explanation_preserves_eligibility():
    assert validate_explanation_preserves_eligibility("You are eligible!", "eligible") is True
    assert validate_explanation_preserves_eligibility("You are not eligible.", "eligible") is False
    assert validate_explanation_preserves_eligibility("You are eligible!", "ineligible") is False
    assert validate_explanation_preserves_eligibility("You are eligible!", "requires_manual_verification") is False
    assert validate_explanation_preserves_eligibility("You are ineligible.", "unknown") is False

    fb = FallbackAIProvider()
    text_mv = fb.generate_explanation(
        "Test Hack", None, ["AI"], ["Python"], "requires_manual_verification", "Resume screening", 0.8, {}
    )
    assert "requires manual verification" in text_mv.lower()
    assert validate_explanation_preserves_eligibility(text_mv, "requires_manual_verification") is True


def test_matching_service_and_recommendations_filter_and_eligibility_endpoint(client, session):
    h_eligible = _make_hackathon(title="Open AI Hack", themes=["AI"], technologies=["Python"])
    h_ineligible = _make_hackathon(
        title="US Only Hack",
        eligibility_text="Only open to US residents.",
        themes=["AI"],
        technologies=["Python"],
    )
    h_manual = _make_hackathon(
        title="Resume Screening Hack",
        eligibility_text="Shortlisted based on resume.",
        themes=["AI"],
        technologies=["Python"],
    )
    session.add_all([h_eligible, h_ineligible, h_manual])
    session.commit()

    # Set owner profile
    put_res = client.put(
        "/api/v1/preferences",
        headers={"X-Owner-Key": OWNER_KEY},
        json={"indian_resident": True, "skills": ["Python"], "themes": ["AI"]},
    )
    assert put_res.status_code == 200

    # Run MatchingService with hostile AI provider to verify deterministic non-override
    matcher = MatchingService(session, ai_provider=_HostileAIProvider())
    summary = matcher.refresh_recommendations()
    assert summary.total_evaluated == 3
    assert summary.eligible_count == 1
    assert summary.ineligible_count == 1
    assert summary.requires_manual_verification_count == 1
    assert summary.unknown_count == 0

    # Filter recommendations by requires_manual_verification
    rec_res = client.get(
        "/api/v1/recommendations?eligibility_status=requires_manual_verification",
        headers={"X-Owner-Key": OWNER_KEY},
    )
    assert rec_res.status_code == 200
    rec_data = rec_res.json()
    assert rec_data["total"] == 1
    item = rec_data["items"][0]
    assert item["eligibility_status"] == "requires_manual_verification"
    assert item["eligibility_confidence"] == 0.35
    assert item["eligibility_confidence_level"] == "low"
    assert len(item["eligibility_evidence"]) > 0
    # Hostile AI output must have been rejected and replaced by deterministic fallback
    assert "requires manual verification" in item["ai_explanation"].lower()

    # Verify hostile AI output was also replaced on INELIGIBLE
    inelig_res = client.get(
        "/api/v1/recommendations?eligibility_status=ineligible",
        headers={"X-Owner-Key": OWNER_KEY},
    )
    assert inelig_res.status_code == 200
    inelig_item = inelig_res.json()["items"][0]
    assert "ineligible" in inelig_item["ai_explanation"].lower()

    # Owner-only per-hackathon eligibility endpoint
    eval_res = client.get(
        f"/api/v1/hackathons/{h_manual.id}/eligibility",
        headers={"X-Owner-Key": OWNER_KEY},
    )
    assert eval_res.status_code == 200
    eval_data = eval_res.json()
    assert eval_data["hackathon_id"] == str(h_manual.id)
    assert eval_data["eligibility_status"] == "requires_manual_verification"
    assert eval_data["eligibility_confidence_level"] == "low"
    assert len(eval_data["evidence"]) > 0

    # Unknown hackathon ID -> 404
    missing_res = client.get(
        f"/api/v1/hackathons/{uuid.uuid4()}/eligibility",
        headers={"X-Owner-Key": OWNER_KEY},
    )
    assert missing_res.status_code == 404


# ─────────────────────────────────────────────────────────────
# 5. Iteration 2 Regression Tests (Reviewer + Challenger Fixes)
# ─────────────────────────────────────────────────────────────


def test_regression_english_word_be_does_not_trigger_btech_while_explicit_be_does():
    service = EligibilityService()
    for text in (
        "Participants must be ages 18-24 years.",
        "Teams will be evaluated on innovation.",
        "To be eligible, submit before deadline.",
    ):
        h = _make_hackathon(eligibility_text=text)
        status, reasons = service.evaluate(h, _make_pref(age=21))
        assert status == EligibilityStatus.ELIGIBLE, f"False degree trigger on: {text} -> {reasons}"

    # Explicit B.E. / b.e. / B.E./B.Tech still triggers btech degree restriction
    h_be = _make_hackathon(eligibility_text="Open to B.E./B.Tech students only.")
    assert service.evaluate(h_be, _make_pref(degree_field="B.E. CSE"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_be, _make_pref(degree_field="MCA"))[0] == EligibilityStatus.INELIGIBLE


def test_regression_mechanical_and_civil_engineering_case_insensitive_matching():
    service = EligibilityService()
    h_mech = _make_hackathon(eligibility_text="Open to Mechanical Engineering students only.")
    assert service.evaluate(h_mech, _make_pref(branch="Mechanical Engineering"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_mech, _make_pref(branch="CSE"))[0] == EligibilityStatus.INELIGIBLE

    h_civil = _make_hackathon(eligibility_text="Open to Civil Engineering students only.")
    assert service.evaluate(h_civil, _make_pref(branch="Civil Engineering"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_civil, _make_pref(branch="CSE"))[0] == EligibilityStatus.INELIGIBLE

    # Ordinary English "me" or "civil society" must not trigger ME/CE branches
    h_prose = _make_hackathon(eligibility_text="Open to students building tools for civil society; contact me.")
    assert service.evaluate(h_prose, _make_pref(branch="CSE"))[0] == EligibilityStatus.ELIGIBLE


def test_regression_negated_prior_experience_and_cgpa_not_flagged_manual_verification():
    service = EligibilityService()
    for text in (
        "Open to all students. No prior experience required. No CGPA required.",
        "Beginners welcome without prior experience; CGPA is not required.",
        "Open to college students; CGPA optional and no prior experience required.",
    ):
        h = _make_hackathon(eligibility_text=text)
        status, reasons = service.evaluate(h, _make_pref(student_status=StudentStatus.STUDENT.value))
        assert status == EligibilityStatus.ELIGIBLE, f"False manual verification on: {text} -> {reasons}"

    h_req = _make_hackathon(eligibility_text="Prior experience required in ML.")
    assert (
        service.evaluate(h_req, _make_pref())[0]
        == EligibilityStatus.REQUIRES_MANUAL_VERIFICATION
    )


def test_regression_graduate_students_and_open_to_all_college_students():
    service = EligibilityService()
    h_ug_grad = _make_hackathon(eligibility_text="Open to undergraduate and graduate students.")
    assert (
        service.evaluate(h_ug_grad, _make_pref(education_level=EducationLevel.GRADUATE))[0]
        == EligibilityStatus.ELIGIBLE
    )
    assert (
        service.evaluate(h_ug_grad, _make_pref(education_level=EducationLevel.UNDERGRADUATE))[0]
        == EligibilityStatus.ELIGIBLE
    )
    assert (
        service.evaluate(h_ug_grad, _make_pref(education_level=EducationLevel.HIGH_SCHOOL))[0]
        == EligibilityStatus.INELIGIBLE
    )

    h_college = _make_hackathon(eligibility_text="Open to all college students.")
    assert (
        service.evaluate(h_college, _make_pref(student_status=StudentStatus.WORKING_PROFESSIONAL.value))[0]
        == EligibilityStatus.INELIGIBLE
    )
    assert (
        service.evaluate(h_college, _make_pref(student_status=StudentStatus.STUDENT.value))[0]
        == EligibilityStatus.ELIGIBLE
    )


def test_regression_oxford_comma_academic_and_graduation_year_lists():
    service = EligibilityService()
    h = _make_hackathon(
        eligibility_text="Open to 1st, 2nd, 3rd, and 4th year students from 2026, 2027, and 2028 batch."
    )
    for yr in (1, 2, 3, 4):
        assert (
            service.evaluate(h, _make_pref(academic_year=yr, graduation_year=2026))[0]
            == EligibilityStatus.ELIGIBLE
        )
    for grad_yr in (2026, 2027, 2028):
        assert (
            service.evaluate(h, _make_pref(academic_year=2, graduation_year=grad_yr))[0]
            == EligibilityStatus.ELIGIBLE
        )
    assert (
        service.evaluate(h, _make_pref(academic_year=2, graduation_year=2025))[0]
        == EligibilityStatus.INELIGIBLE
    )


def test_regression_bits_goa_masking_bare_bits_and_venue_prefix():
    service = EligibilityService()
    h_goa = _make_hackathon(eligibility_text="BITS Pilani Goa students only.")
    assert service.evaluate(h_goa, _make_pref(college_name="BITS Goa"))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h_goa, _make_pref(college_name="BITS Pilani"))[0] == EligibilityStatus.INELIGIBLE

    h_bits_cat = _make_hackathon(eligibility_text="BITS students only.")
    assert service.evaluate(h_bits_cat, _make_pref(college_name="BITS"))[0] == EligibilityStatus.ELIGIBLE

    h_hosted = _make_hackathon(eligibility_text="Hosted by IIT Bombay, open to college students.")
    assert (
        service.evaluate(
            h_hosted,
            _make_pref(college_name="NIT Trichy", student_status=StudentStatus.STUDENT.value),
        )[0]
        == EligibilityStatus.ELIGIBLE
    )


def test_regression_non_age_under_24_hours_does_not_trigger_age_limit():
    service = EligibilityService()
    h = _make_hackathon(eligibility_text="To be eligible, prototypes must be built in under 24 hours.")
    assert service.evaluate(h, _make_pref(age=25))[0] == EligibilityStatus.ELIGIBLE
    assert service.evaluate(h, _make_pref(age=None))[0] == EligibilityStatus.ELIGIBLE


def test_regression_match_result_response_legacy_orm_with_none_evidence(session):
    user = User(email="legacy-match@example.com")
    h = _make_hackathon(title="Legacy Match Hack")
    session.add_all([user, h])
    session.commit()

    legacy_mr = MatchResult(
        user_id=user.id,
        hackathon_id=h.id,
        eligibility_status=EligibilityStatus.ELIGIBLE.value,
        eligibility_evidence=None,
        eligibility_reasons={"reasons": ["Student"]},
        relevance_score=0.85,
        score_breakdown={"theme_similarity": 0.9},
        scoring_version="v1",
    )
    session.add(legacy_mr)
    session.commit()
    session.refresh(legacy_mr)

    validated = MatchResultResponse.model_validate(legacy_mr)
    assert validated.eligibility_evidence == []
    assert validated.eligibility_status == EligibilityStatus.ELIGIBLE


def test_regression_offline_india_hackathon_accepts_in_and_indian_resident_true():
    service = EligibilityService()
    h_offline = _make_hackathon(
        participation_mode=ParticipationMode.OFFLINE,
        country="India",
        eligibility_text=None,
    )
    assert service.evaluate(h_offline, _make_pref(country="IN"))[0] == EligibilityStatus.ELIGIBLE
    assert (
        service.evaluate(h_offline, _make_pref(country=None, indian_resident=True))[0]
        == EligibilityStatus.ELIGIBLE
    )


def test_regression_conflicting_skills_and_technologies_returns_422(client):
    res = client.put(
        "/api/v1/preferences",
        headers={"X-Owner-Key": OWNER_KEY},
        json={"skills": ["Python"], "technologies": ["Java"]},
    )
    assert res.status_code == 422


def test_regression_validate_explanation_preserves_eligibility_hardened():
    assert (
        validate_explanation_preserves_eligibility(
            "This event requires manual verification.", "eligible"
        )
        is False
    )
    assert (
        validate_explanation_preserves_eligibility(
            "You do not qualify for this event.", "unknown"
        )
        is False
    )
    assert (
        validate_explanation_preserves_eligibility(
            "You do not qualify for this event.", "requires_manual_verification"
        )
        is False
    )
    assert (
        validate_explanation_preserves_eligibility(
            "You meet all eligibility requirements!", "ineligible"
        )
        is False
    )
    assert (
        validate_explanation_preserves_eligibility(
            "Eligibility: ELIGIBLE for all students.", "requires_manual_verification"
        )
        is False
    )


# ─────────────────────────────────────────────────────────────
# 6. Iteration 3 Regression Tests (Challenger 2nd-Pass Fixes)
# ─────────────────────────────────────────────────────────────


def test_regression_uncommad_venue_prefix_preserves_college_and_category_restrictions():
    service = EligibilityService()
    pref_vit = _make_pref(college_name="VIT Vellore", student_status=StudentStatus.STUDENT.value)
    pref_iitb = _make_pref(college_name="IIT Bombay", student_status=StudentStatus.STUDENT.value)
    pref_nitt = _make_pref(college_name="NIT Trichy", student_status=StudentStatus.STUDENT.value)

    h_for = _make_hackathon(eligibility_text="Hosted by IIT Bombay for IIT Bombay students only.")
    assert service.evaluate(h_for, pref_vit)[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_for, pref_iitb)[0] == EligibilityStatus.ELIGIBLE

    h_excl = _make_hackathon(
        eligibility_text="Organized by NIT Trichy exclusively for NIT Trichy students."
    )
    assert service.evaluate(h_excl, pref_vit)[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_excl, pref_nitt)[0] == EligibilityStatus.ELIGIBLE

    h_and_open = _make_hackathon(
        eligibility_text="Hosted by IIT Delhi and open to IIT students only."
    )
    assert service.evaluate(h_and_open, pref_vit)[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_and_open, pref_iitb)[0] == EligibilityStatus.ELIGIBLE

    h_colon = _make_hackathon(eligibility_text="Hosted by IIT Bombay: open to IITians only.")
    assert service.evaluate(h_colon, pref_vit)[0] == EligibilityStatus.INELIGIBLE
    assert service.evaluate(h_colon, pref_iitb)[0] == EligibilityStatus.ELIGIBLE

    h_techfest = _make_hackathon(
        eligibility_text="Hosted by IIT Bombay for Techfest, open to all college students."
    )
    assert service.evaluate(h_techfest, pref_nitt)[0] == EligibilityStatus.ELIGIBLE


def test_regression_open_to_all_student_phrases_do_not_bypass_student_or_degree_checks():
    service = EligibilityService()

    h_ug_pg = _make_hackathon(
        eligibility_text="Open to all undergraduate and postgraduate students."
    )
    assert (
        service.evaluate(
            h_ug_pg, _make_pref(student_status=StudentStatus.WORKING_PROFESSIONAL.value)
        )[0]
        == EligibilityStatus.INELIGIBLE
    )
    assert (
        service.evaluate(h_ug_pg, _make_pref(education_level=EducationLevel.HIGH_SCHOOL))[0]
        == EligibilityStatus.INELIGIBLE
    )
    assert (
        service.evaluate(h_ug_pg, _make_pref(education_level=EducationLevel.UNDERGRADUATE))[0]
        == EligibilityStatus.ELIGIBLE
    )

    h_eng = _make_hackathon(eligibility_text="Open to all engineering students.")
    assert (
        service.evaluate(
            h_eng, _make_pref(student_status=StudentStatus.WORKING_PROFESSIONAL.value)
        )[0]
        == EligibilityStatus.INELIGIBLE
    )
    assert (
        service.evaluate(h_eng, _make_pref(student_status=StudentStatus.STUDENT.value))[0]
        == EligibilityStatus.ELIGIBLE
    )

    h_both = _make_hackathon(eligibility_text="Open to all (students and professionals).")
    assert (
        service.evaluate(
            h_both, _make_pref(student_status=StudentStatus.WORKING_PROFESSIONAL.value)
        )[0]
        == EligibilityStatus.ELIGIBLE
    )


def test_regression_no_experience_or_cgpa_cutoff_still_requires_manual_verification():
    service = EligibilityService()
    h = _make_hackathon(
        eligibility_text="Students with no experience or CGPA > 8.0 required."
    )
    status, reasons = service.evaluate(h, _make_pref(student_status=StudentStatus.STUDENT.value))
    assert status == EligibilityStatus.REQUIRES_MANUAL_VERIFICATION
    assert reasons["manual_verification_checks"]


def test_regression_open_to_all_roles_including_students_allows_professionals():
    service = EligibilityService()
    pro_pref = _make_pref(student_status=StudentStatus.WORKING_PROFESSIONAL.value)

    for text in (
        "Open to all developers, designers, and students.",
        "Open to all professionals and students.",
        "Open to working professionals and college students.",
        "Open to all students, developers, and designers.",
    ):
        h = _make_hackathon(eligibility_text=text)
        status, reasons = service.evaluate(h, pro_pref)
        assert status == EligibilityStatus.ELIGIBLE, f"Expected ELIGIBLE for {text!r}, got {reasons}"
