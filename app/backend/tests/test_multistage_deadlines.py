"""Tests for Milestone 2: Multi-Stage Events, Deadlines, IST Timezone Precision,
Safe Reminder Gating, and Bug 1 Core Schema Contract Fix.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient

from hackathon_tracker.database.base import Base
from hackathon_tracker.database.models.enums import (
    EventStatus,
    FreshnessStatus,
    NotificationChannel,
    NotificationStatus,
    NotificationType,
    ParticipationMode,
    RegistrationStatus,
    StageType,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon, HackathonStage
from hackathon_tracker.database.models.notification import Notification
from hackathon_tracker.database.models.social import UserHackathon
from hackathon_tracker.database.session import get_session
from hackathon_tracker.ingestion.connectors.devfolio import DevfolioConnector
from hackathon_tracker.ingestion.connectors.hackerearth import HackerEarthConnector
from hackathon_tracker.ingestion.connectors.unstop import UnstopConnector
from hackathon_tracker.ingestion.extractors.base import BaseExtractor
from hackathon_tracker.ingestion.models import DeduplicationResult
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer
from hackathon_tracker.ingestion.persistence import IngestionPersister
from hackathon_tracker.ingestion.timezones.ist_timezone import (
    ISTTimezoneEngine,
    format_ist_iso,
    to_ist,
)
from hackathon_tracker.main import app
from hackathon_tracker.schemas.hackathon import (
    FilterOptionsResponse,
    HackathonResponse,
    HackathonStageResponse,
    HackathonSummary,
)
from hackathon_tracker.services.email_provider import ConsoleEmailProvider
from hackathon_tracker.services.notification_service import NotificationService


# ─────────────────────────────────────────────────────────────
# 1. Bug 1 & Core Schema Contract Tests
# ─────────────────────────────────────────────────────────────


def test_hackathon_response_maps_orm_fields_and_preserves_stub_fields(session):
    """HackathonResponse.model_validate(orm) must populate all ORM-mapped fields,
    IST display strings, ordered stages, and safely leave 6 non-ORM stub fields as None."""
    now = datetime(2026, 9, 1, 10, 0, tzinfo=timezone.utc)
    reg_opens = datetime(2026, 9, 5, 4, 30, tzinfo=timezone.utc)
    reg_deadline = datetime(2026, 10, 1, 18, 29, tzinfo=timezone.utc)
    starts_at = datetime(2026, 10, 10, 3, 30, tzinfo=timezone.utc)
    ends_at = datetime(2026, 10, 12, 12, 30, tzinfo=timezone.utc)

    h = Hackathon(
        title="Smart India Hack 2026",
        slug="smart-india-hack-2026",
        description="National innovation hackathon",
        organizer="Ministry of Education",
        event_url="https://sih.gov.in/2026",
        registration_url="https://sih.gov.in/2026/register",
        registration_opens_at=reg_opens,
        registration_deadline=reg_deadline,
        event_starts_at=starts_at,
        event_ends_at=ends_at,
        is_timezone_known=True,
        timezone="Asia/Kolkata",
        participation_mode=ParticipationMode.HYBRID,
        country="India",
        location="Bengaluru, India",
        prize_value_usd=12000.0,
        has_prizes=True,
        min_team_size=2,
        max_team_size=6,
        themes=["AI", "GovTech"],
        technologies=["Python", "React"],
        eligibility_text="Indian undergraduate engineering students",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        freshness_status=FreshnessStatus.VERIFIED.value,
        created_at=now,
    )
    session.add(h)
    session.flush()

    # Add stages intentionally out of order
    stage_2 = HackathonStage(
        hackathon_id=h.id,
        stage_type=StageType.PHYSICAL_FINALE.value,
        name="Grand Finale",
        stage_order=2,
        is_deadline=False,
        starts_at_utc=starts_at,
        ends_at_utc=ends_at,
        original_timezone="Asia/Kolkata",
        display_timezone="Asia/Kolkata",
        is_timezone_known=True,
        confidence=1.0,
        source_name="Devfolio",
    )
    stage_1 = HackathonStage(
        hackathon_id=h.id,
        stage_type=StageType.REGISTRATION.value,
        name="Registration",
        stage_order=1,
        is_deadline=True,
        starts_at_utc=reg_opens,
        ends_at_utc=reg_deadline,
        original_timezone="Asia/Kolkata",
        display_timezone="Asia/Kolkata",
        is_timezone_known=True,
        confidence=0.85,
        source_name="Devfolio",
    )
    session.add_all([stage_2, stage_1])
    session.commit()
    session.refresh(h)

    resp = HackathonResponse.model_validate(h)

    # Mapped fields fixed by Bug 1 move
    assert resp.organizer == "Ministry of Education"
    assert resp.organizer_name == "Ministry of Education"
    assert resp.website_url == "https://sih.gov.in/2026"
    assert resp.registration_opens_at.replace(tzinfo=timezone.utc) == reg_opens
    assert resp.start_date.replace(tzinfo=timezone.utc) == starts_at
    assert resp.end_date.replace(tzinfo=timezone.utc) == ends_at
    assert resp.prize_pool_usd == 12000.0
    assert resp.technologies == ["Python", "React"]
    assert resp.tech_stack == ["Python", "React"]
    assert resp.eligibility_text == "Indian undergraduate engineering students"
    assert resp.eligibility_notes == "Indian undergraduate engineering students"

    # IST display fields populated when is_timezone_known=True
    assert resp.registration_deadline_ist is not None and resp.registration_deadline_ist.endswith("+05:30")
    assert resp.start_date_ist == "2026-10-10T09:00:00+05:30"
    assert resp.end_date_ist == "2026-10-12T18:00:00+05:30"

    # Ordered stages with confidence_level
    assert len(resp.stages) == 2
    assert resp.stages[0].name == "Registration"
    assert resp.stages[0].stage_order == 1
    assert resp.stages[0].confidence_level == "MEDIUM"
    assert resp.stages[0].ends_at_ist is not None and resp.stages[0].ends_at_ist.endswith("+05:30")
    assert resp.stages[1].name == "Grand Finale"
    assert resp.stages[1].stage_order == 2
    assert resp.stages[1].confidence_level == "HIGH"

    # 6 non-ORM stub fields safely default to None
    assert resp.organizer_email is None
    assert resp.banner_url is None
    assert resp.venue_name is None
    assert resp.city is None
    assert resp.state_or_province is None
    assert resp.tags is None


def test_filter_options_response_constructs_without_map_orm_fields():
    """FilterOptionsResponse no longer carries Hackathon map_orm_fields validator."""
    opts = FilterOptionsResponse(
        countries=["India"],
        participation_modes=["online", "hybrid"],
        themes=["AI"],
        technologies=["Python"],
        event_statuses=["upcoming"],
        registration_statuses=["open"],
        total_active_hackathons=5,
    )
    assert opts.countries == ["India"]
    assert opts.total_active_hackathons == 5


def test_hackathon_summary_exposes_card_fields_and_guards_none_tz():
    """HackathonSummary exposes description, min/max team size, has_prizes and guards None is_timezone_known."""
    now = datetime.now(timezone.utc)
    h = Hackathon(
        id=uuid.uuid4(),
        title="Summary Card Hack",
        slug="summary-card-hack",
        description="Build fast APIs",
        organizer="CodeClub",
        event_url="https://codeclub.in/hack",
        event_starts_at=now,
        prize_value_usd=2500.0,
        has_prizes=True,
        min_team_size=1,
        max_team_size=4,
        is_timezone_known=False,
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        created_at=now,
    )
    summary = HackathonSummary.model_validate(h)
    assert summary.description == "Build fast APIs"
    assert summary.organizer_name == "CodeClub"
    assert summary.website_url == "https://codeclub.in/hack"
    assert summary.prize_pool_usd == 2500.0
    assert summary.has_prizes is True
    assert summary.min_team_size == 1
    assert summary.max_team_size == 4
    assert summary.is_timezone_known is False

    # Dict with None is_timezone_known safely defaults to False
    summary_dict = HackathonSummary.model_validate(
        {
            "id": uuid.uuid4(),
            "title": "Dict Card",
            "registration_status": RegistrationStatus.UNKNOWN,
            "event_status": EventStatus.UNKNOWN,
            "is_timezone_known": None,
            "created_at": now,
        }
    )
    assert summary_dict.is_timezone_known is False


# ─────────────────────────────────────────────────────────────
# 2. Multi-Stage ORM & API Endpoints Tests
# ─────────────────────────────────────────────────────────────


def test_hackathon_stage_orm_crud_ordering_and_cascade_delete(session):
    """HackathonStage is registered in Base.metadata, ordered by stage_order, and cascades on delete."""
    assert "hackathon_stages" in Base.metadata.tables

    h = Hackathon(
        title="Cascade Stage Hack",
        slug="cascade-stage-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add(h)
    session.flush()

    s_late = HackathonStage(
        hackathon_id=h.id,
        stage_type=StageType.FINAL_SUBMISSION.value,
        name="Final Code Submission",
        stage_order=3,
        is_deadline=True,
    )
    s_mid = HackathonStage(
        hackathon_id=h.id,
        stage_type=StageType.PPT_SUBMISSION.value,
        name="PPT Submission",
        stage_order=2,
        is_deadline=True,
    )
    s_early = HackathonStage(
        hackathon_id=h.id,
        stage_type=StageType.REGISTRATION.value,
        name="Registration",
        stage_order=1,
        is_deadline=True,
    )
    session.add_all([s_late, s_mid, s_early])
    session.commit()

    session.refresh(h)
    assert [s.stage_order for s in h.stages] == [1, 2, 3]
    assert [s.name for s in h.stages] == [
        "Registration",
        "PPT Submission",
        "Final Code Submission",
    ]

    # Deleting parent Hackathon deletes child stages via ORM cascade
    session.delete(h)
    session.commit()
    assert session.query(HackathonStage).count() == 0


def test_api_hackathon_detail_and_list_endpoints_return_stages_and_mapped_fields(engine, session):
    """GET /api/v1/hackathons and /api/v1/hackathons/{id} expose mapped fields and ordered stages."""
    now = datetime(2026, 10, 1, 10, 0, tzinfo=timezone.utc)
    h = Hackathon(
        title="API Detail Multi-Stage Hack",
        slug="api-detail-multistage-hack",
        description="End-to-end API contract verification",
        organizer="Devfolio Community",
        event_url="https://api-hack.devfolio.co",
        registration_opens_at=now,
        registration_deadline=now + timedelta(days=10),
        event_starts_at=now + timedelta(days=15),
        event_ends_at=now + timedelta(days=17),
        is_timezone_known=True,
        timezone="Asia/Kolkata",
        participation_mode=ParticipationMode.OFFLINE,
        country="India",
        location="Pune, India",
        prize_value_usd=5000.0,
        has_prizes=True,
        min_team_size=2,
        max_team_size=4,
        technologies=["Python", "FastAPI"],
        eligibility_text="Open to college students",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        freshness_status=FreshnessStatus.VERIFIED.value,
        created_at=now,
    )
    session.add(h)
    session.flush()

    session.add(
        HackathonStage(
            hackathon_id=h.id,
            stage_type=StageType.IDEA_SUBMISSION.value,
            name="Idea Submission",
            stage_order=1,
            is_deadline=True,
            ends_at_utc=now + timedelta(days=5),
            original_timezone="Asia/Kolkata",
            is_timezone_known=True,
            confidence=1.0,
            source_name="Devfolio",
        )
    )
    session.commit()

    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app) as client:
            list_res = client.get("/api/v1/hackathons")
            assert list_res.status_code == 200
            list_data = list_res.json()
            assert list_data["total"] == 1
            card = list_data["items"][0]
            assert card["description"] == "End-to-end API contract verification"
            assert card["organizer_name"] == "Devfolio Community"
            assert card["website_url"] == "https://api-hack.devfolio.co"
            assert card["min_team_size"] == 2
            assert card["max_team_size"] == 4
            assert card["has_prizes"] is True

            detail_res = client.get(f"/api/v1/hackathons/{h.id}")
            assert detail_res.status_code == 200
            detail = detail_res.json()
            assert detail["organizer_name"] == "Devfolio Community"
            assert detail["website_url"] == "https://api-hack.devfolio.co"
            assert detail["prize_pool_usd"] == 5000.0
            assert detail["tech_stack"] == ["Python", "FastAPI"]
            assert detail["eligibility_notes"] == "Open to college students"
            assert detail["registration_opens_at"] is not None
            assert detail["start_date_ist"].endswith("+05:30")
            assert len(detail["stages"]) == 1
            assert detail["stages"][0]["stage_type"] == "idea_submission"
            assert detail["stages"][0]["ends_at_ist"].endswith("+05:30")
            assert detail["stages"][0]["confidence_level"] == "HIGH"
    finally:
        app.dependency_overrides.pop(get_session, None)


# ─────────────────────────────────────────────────────────────
# 3. Timezone Engine & IST Display Helpers Tests
# ─────────────────────────────────────────────────────────────


def test_ist_timezone_engine_explicit_ist_utc_global_abbreviations_and_epoch():
    """Verify explicit IST, clean UTC string, EST/PST abbreviations, and Unix epoch parsing."""
    ist_res = ISTTimezoneEngine.normalize("2026-10-10T14:30:00+05:30")
    assert ist_res.is_timezone_known is True
    assert ist_res.source_timezone == "Asia/Kolkata"
    assert ist_res.normalization_method == "EXPLICIT_IST"
    assert ist_res.confidence == 1.0
    assert ist_res.utc_datetime == datetime(2026, 10, 10, 9, 0, tzinfo=timezone.utc)

    utc_res = ISTTimezoneEngine.normalize("2026-10-10T09:00:00Z")
    assert utc_res.is_timezone_known is True
    assert utc_res.source_timezone == "UTC"  # Not "tzutc()"
    assert utc_res.normalization_method == "EXPLICIT_OFFSET"
    assert utc_res.confidence == 1.0

    est_res = ISTTimezoneEngine.normalize("2026-10-10 12:00:00 EST")
    assert est_res.is_timezone_known is True
    assert est_res.utc_datetime == datetime(2026, 10, 10, 17, 0, tzinfo=timezone.utc)
    assert est_res.confidence == 1.0

    epoch_res = ISTTimezoneEngine.normalize("1791622800")
    assert epoch_res.is_timezone_known is True
    assert epoch_res.source_timezone == "UTC"
    assert epoch_res.utc_datetime == datetime(2026, 10, 10, 9, 0, tzinfo=timezone.utc)


def test_ist_timezone_engine_date_only_guard_never_fabricates_midnight_utc():
    """Date-only strings without explicit offset must stay unknown even on IST platforms."""
    res = ISTTimezoneEngine.normalize(
        "2026-08-01",
        default_tz="Asia/Kolkata",
        is_india_verified=True,
        source_platform_guarantees_ist=True,
    )
    assert res.utc_datetime is None
    assert res.is_timezone_known is False
    assert res.normalization_method == "UNKNOWN_FALLBACK"
    assert res.confidence == 0.0
    assert res.original_date_str == "2026-08-01"


def test_ist_display_helpers_and_stage_response_gate_on_is_timezone_known():
    """IST display fields render +05:30 only when is_timezone_known=True, else None."""
    dt_utc = datetime(2026, 10, 10, 9, 0, tzinfo=timezone.utc)
    assert to_ist(dt_utc, is_timezone_known=True).utcoffset() == timedelta(hours=5, minutes=30)
    assert format_ist_iso(dt_utc, is_timezone_known=True) == "2026-10-10T14:30:00+05:30"
    assert to_ist(dt_utc, is_timezone_known=False) is None
    assert format_ist_iso(dt_utc, is_timezone_known=False) is None

    now = datetime.now(timezone.utc)
    known_stage = HackathonStageResponse(
        id=uuid.uuid4(),
        hackathon_id=uuid.uuid4(),
        stage_type=StageType.FINAL_SUBMISSION,
        name="Final Submission",
        stage_order=1,
        is_deadline=True,
        ends_at_utc=dt_utc,
        is_timezone_known=True,
        confidence=0.85,
        created_at=now,
    )
    assert known_stage.ends_at_ist == "2026-10-10T14:30:00+05:30"
    assert known_stage.confidence_level == "MEDIUM"

    unknown_stage = HackathonStageResponse(
        id=uuid.uuid4(),
        hackathon_id=uuid.uuid4(),
        stage_type=StageType.REGISTRATION,
        name="Registration",
        stage_order=1,
        is_deadline=True,
        raw_date_string="2026-08-25",
        ends_at_utc=dt_utc,  # Even if set erroneously, IST output is gated
        is_timezone_known=False,
        confidence=0.0,
        created_at=now,
    )
    assert unknown_stage.ends_at_ist is None
    assert unknown_stage.confidence_level == "UNKNOWN"


# ─────────────────────────────────────────────────────────────
# 4. Connectors, Multi-Stage Ingestion & Re-Ingestion Tests
# ─────────────────────────────────────────────────────────────


def test_unstop_naive_dates_stay_unknown_and_aware_stages_parse_safely():
    """Unstop naive/date-only dates must NEVER assume IST; explicit +05:30 stages parse accurately."""
    connector = UnstopConnector()
    extractor = BaseExtractor()
    normalizer = Normalizer()

    # 1. Naive/date-only Unstop payload
    naive_payload = {
        "data": {
            "data": [
                {
                    "id": 998877,
                    "title": "National Tech Challenge 2026",
                    "seo_url": "competitions/national-tech-challenge-2026",
                    "organisation": {"name": "IIT Bombay"},
                    "regnRequirements": {
                        "start_regn_dt": "2026-08-01",
                        "end_regn_dt": "2026-08-25 18:00:00",
                    },
                    "is_online": True,
                }
            ]
        }
    }
    raw_items = connector.parse_json(naive_payload)
    assert len(raw_items) == 1
    normalized = normalizer.normalize(extractor.extract(raw_items[0]))

    assert normalized.is_timezone_known is False
    assert normalized.registration_deadline is None
    assert normalized.registration_opens_at is None
    assert len(normalized.stages) == 1
    assert normalized.stages[0].is_timezone_known is False
    assert normalized.stages[0].ends_at_utc is None
    assert normalized.stages[0].raw_date_string == "2026-08-25 18:00:00"

    # 2. Explicit timezone & multi-stage Unstop payload
    aware_payload = {
        "data": {
            "data": [
                {
                    "id": 998888,
                    "title": "IIT Delhi FinTech Cup 2026",
                    "seo_url": "competitions/iit-delhi-fintech-2026",
                    "organisation": {"name": "IIT Delhi"},
                    "regnRequirements": {
                        "start_regn_dt": "2026-08-01T09:00:00+05:30",
                        "end_regn_dt": "2026-08-15T23:59:00+05:30",
                    },
                    "stages": [
                        {
                            "stage_name": "PPT Submission Round",
                            "start_date": "2026-08-16T09:00:00+05:30",
                            "end_date": "2026-08-22T23:59:00+05:30",
                        }
                    ],
                    "is_online": False,
                }
            ]
        }
    }
    aware_raw = connector.parse_json(aware_payload)[0]
    aware_norm = normalizer.normalize(extractor.extract(aware_raw))

    assert aware_norm.is_timezone_known is True
    assert aware_norm.registration_opens_at == datetime(2026, 8, 1, 3, 30, tzinfo=timezone.utc)
    assert aware_norm.registration_deadline == datetime(2026, 8, 15, 18, 29, tzinfo=timezone.utc)
    assert len(aware_norm.stages) == 2
    assert aware_norm.stages[0].stage_type == StageType.REGISTRATION
    assert aware_norm.stages[1].stage_type == StageType.PPT_SUBMISSION
    assert aware_norm.stages[1].is_deadline is True
    assert aware_norm.stages[1].is_timezone_known is True


def test_devfolio_multistage_extraction_and_single_deadline_sync():
    """Devfolio multi-stage dates populate ordered stages and sync single-deadline fields."""
    payload = {
        "result": [
            {
                "name": "ETHIndia Devfolio 2026",
                "slug": "ethindia2026",
                "tagline": "Build on Ethereum in Bengaluru",
                "reg_starts_at": "2026-09-01T10:00:00+05:30",
                "reg_ends_at": "2026-10-01T23:59:00+05:30",
                "submissions_open_at": "2026-10-10T09:00:00+05:30",
                "submissions_close_at": "2026-10-12T12:00:00+05:30",
                "starts_at": "2026-10-10T09:00:00+05:30",
                "ends_at": "2026-10-12T18:00:00+05:30",
                "is_online": False,
                "location": "Bengaluru, India",
            }
        ]
    }
    raw = DevfolioConnector().parse_json(payload)[0]
    extracted = BaseExtractor().extract(raw)
    normalized = Normalizer().normalize(extracted)

    assert normalized.is_timezone_known is True
    assert normalized.registration_opens_at == datetime(2026, 9, 1, 4, 30, tzinfo=timezone.utc)
    assert normalized.registration_deadline == datetime(2026, 10, 1, 18, 29, tzinfo=timezone.utc)
    assert normalized.event_starts_at == datetime(2026, 10, 10, 3, 30, tzinfo=timezone.utc)
    assert normalized.event_ends_at == datetime(2026, 10, 12, 12, 30, tzinfo=timezone.utc)

    assert [s.stage_type for s in normalized.stages] == [
        StageType.REGISTRATION,
        StageType.FINAL_SUBMISSION,
        StageType.PHYSICAL_FINALE,
    ]
    assert [s.stage_order for s in normalized.stages] == [1, 2, 3]


def test_hackerearth_tz_false_positive_bug_fixed():
    """Presence of 'utc' substring in description or None start_utc_tz must not force UTC."""
    payload = {
        "response": [
            {
                "id": "he-naive-1",
                "title": "Naive Timezone Challenge",
                "description": "Shortcuts and utc mentions in text should not fabricate tz.",
                "start_utc_tz": None,
                "start_date": "2026-09-01 10:00:00",
                "end_date": "2026-09-10 18:00:00",
            }
        ]
    }
    raw = HackerEarthConnector().parse_json(payload)[0]
    assert raw.raw_dates["timezone"] is None
    normalized = Normalizer().normalize(BaseExtractor().extract(raw))
    assert normalized.is_timezone_known is False
    assert normalized.event_starts_at is None


def test_normalizer_classify_stage_type_handles_non_string_types():
    """Non-string stage type codes (e.g. int 1 or 0) must coerce safely without AttributeError."""
    normalizer = Normalizer()

    assert normalizer.classify_stage_type(1, "Round 1") == StageType.PRELIMINARY_ROUND
    assert normalizer.classify_stage_type(0, "Custom Phase") == StageType.OTHER
    assert normalizer.classify_stage_type(True, None) == StageType.OTHER

    payload = {
        "result": [
            {
                "name": "Numeric Stage Type Hack 2026",
                "slug": "numeric-stage-type-hack-2026",
                "stages": [
                    {
                        "name": "PPT Pitch",
                        "type": 1,
                        "ends_at": "2026-10-05T18:00:00+05:30",
                    },
                    {
                        "name": "Mystery Milestone",
                        "type": 42,
                        "ends_at": "2026-10-08T18:00:00+05:30",
                    },
                ],
                "is_online": True,
            }
        ]
    }
    raw = DevfolioConnector().parse_json(payload)[0]
    normalized = normalizer.normalize(BaseExtractor().extract(raw))

    assert len(normalized.stages) == 2
    assert normalized.stages[0].stage_type == StageType.PPT_SUBMISSION
    assert normalized.stages[1].stage_type == StageType.OTHER


def test_reingestion_stage_matching_and_extension_history(session):
    """Re-ingesting a hackathon with a shifted stage deadline updates the matched stage
    in-place, records extension_history, and marks hackathon.freshness_status == 'changed'."""
    persister = IngestionPersister()
    connector = DevfolioConnector()
    extractor = BaseExtractor()
    normalizer = Normalizer()
    source = persister.get_or_create_source(session, "Devfolio", "https://api.devfolio.co")

    payload_v1 = {
        "result": [
            {
                "name": "BuildForIndia 2026",
                "slug": "buildforindia2026",
                "reg_starts_at": "2026-09-01T10:00:00+05:30",
                "reg_ends_at": "2026-10-01T23:59:00+05:30",
                "submissions_open_at": "2026-10-10T09:00:00+05:30",
                "submissions_close_at": "2026-10-12T12:00:00+05:30",
                "starts_at": "2026-10-10T09:00:00+05:30",
                "ends_at": "2026-10-12T18:00:00+05:30",
                "is_online": False,
                "location": "Bengaluru, India",
            }
        ]
    }
    norm_v1 = normalizer.normalize(extractor.extract(connector.parse_json(payload_v1)[0]))
    h1, is_new_1 = persister.persist(session, norm_v1, DeduplicationResult(is_duplicate=False), source)
    assert is_new_1 is True

    stages_v1 = (
        session.query(HackathonStage)
        .filter_by(hackathon_id=h1.id)
        .order_by(HackathonStage.stage_order.asc())
        .all()
    )
    assert len(stages_v1) == 3
    sub_stage_id = stages_v1[1].id

    # Re-ingest with extended Project Submission deadline
    payload_v2 = {
        "result": [
            {
                **payload_v1["result"][0],
                "submissions_close_at": "2026-10-13T18:00:00+05:30",
            }
        ]
    }
    norm_v2 = normalizer.normalize(extractor.extract(connector.parse_json(payload_v2)[0]))
    h2, is_new_2 = persister.persist(
        session,
        norm_v2,
        DeduplicationResult(is_duplicate=True, existing_hackathon_id=h1.id),
        source,
    )
    assert is_new_2 is False
    assert h2.freshness_status == FreshnessStatus.CHANGED.value

    stages_v2 = (
        session.query(HackathonStage)
        .filter_by(hackathon_id=h1.id)
        .order_by(HackathonStage.stage_order.asc())
        .all()
    )
    assert len(stages_v2) == 3  # No duplicate stages created
    sub_stage = stages_v2[1]
    assert sub_stage.id == sub_stage_id
    assert sub_stage.ends_at_utc.replace(tzinfo=timezone.utc) == datetime(
        2026, 10, 13, 12, 30, tzinfo=timezone.utc
    )
    assert len(sub_stage.extension_history) == 1
    ext = sub_stage.extension_history[0]
    assert ext["old_ends_at_utc"] == "2026-10-12T06:30:00+00:00"
    assert ext["new_ends_at_utc"] == "2026-10-13T12:30:00+00:00"
    assert ext["old_raw"] == "2026-10-12T12:00:00+05:30"
    assert ext["new_raw"] == "2026-10-13T18:00:00+05:30"
    assert ext["source_name"] == "Devfolio"
    assert any(c["field"] == "stage:Project Submission.ends_at_utc" for c in (h2.change_history or []))


# ─────────────────────────────────────────────────────────────
# 5. Safe Reminder Gating Tests
# ─────────────────────────────────────────────────────────────


def test_notification_service_blocks_unsafe_schedule_and_dispatch(session):
    """NotificationService blocks scheduling and cancels dispatch when is_timezone_known=False
    or deadline is None, while still scheduling/dispatching verified deadlines."""
    ConsoleEmailProvider.clear_sent()
    email_provider = ConsoleEmailProvider()
    notif_service = NotificationService(session, email_provider=email_provider)
    owner = notif_service.preferences_service.get_or_create_owner()
    now = datetime.now(timezone.utc)

    # 1. Unverified timezone hackathon (even with deadline populated)
    h_unverified = Hackathon(
        title="Unverified TZ Hack",
        slug="unverified-tz-hack",
        registration_deadline=now + timedelta(days=5),
        is_timezone_known=False,
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    # 2. Missing deadline hackathon (even with is_timezone_known=True)
    h_no_deadline = Hackathon(
        title="Missing Deadline Hack",
        slug="missing-deadline-hack",
        registration_deadline=None,
        is_timezone_known=True,
        registration_status=RegistrationStatus.UNKNOWN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    # 3. Verified hackathon
    h_verified = Hackathon(
        title="Verified Deadline Hack",
        slug="verified-deadline-hack",
        registration_deadline=now + timedelta(days=2),
        is_timezone_known=True,
        timezone="Asia/Kolkata",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add_all([h_unverified, h_no_deadline, h_verified])
    session.flush()

    # Add stages to test stage-level safety helpers
    stage_safe = HackathonStage(
        hackathon_id=h_verified.id,
        stage_type=StageType.PPT_SUBMISSION.value,
        name="PPT Round",
        stage_order=1,
        is_deadline=True,
        ends_at_utc=now + timedelta(days=2),
        is_timezone_known=True,
    )
    stage_unsafe = HackathonStage(
        hackathon_id=h_verified.id,
        stage_type=StageType.FINAL_SUBMISSION.value,
        name="Final Round",
        stage_order=2,
        is_deadline=True,
        ends_at_utc=now + timedelta(days=4),
        is_timezone_known=False,
    )
    stage_non_deadline = HackathonStage(
        hackathon_id=h_verified.id,
        stage_type=StageType.PHYSICAL_FINALE.value,
        name="Finale Window",
        stage_order=3,
        is_deadline=False,
        ends_at_utc=now + timedelta(days=6),
        is_timezone_known=True,
    )
    session.add_all([stage_safe, stage_unsafe, stage_non_deadline])

    # Follow all 3 hackathons
    for h in (h_unverified, h_no_deadline, h_verified):
        session.add(
            UserHackathon(
                user_id=owner.id,
                hackathon_id=h.id,
                is_following=True,
                followed_at=now,
                created_at=now,
            )
        )
    session.commit()
    session.refresh(h_verified)

    # Stage-level safety gating assertions
    assert NotificationService.is_hackathon_deadline_safe(h_unverified) is False
    assert NotificationService.is_hackathon_deadline_safe(h_no_deadline) is False
    assert NotificationService.is_hackathon_deadline_safe(h_verified) is True
    assert NotificationService.is_stage_deadline_safe(stage_safe) is True
    assert NotificationService.is_stage_deadline_safe(stage_unsafe) is False
    assert NotificationService.is_stage_deadline_safe(stage_non_deadline) is False
    schedulable_stages = NotificationService.get_schedulable_stage_deadlines(h_verified)
    assert len(schedulable_stages) == 1
    assert schedulable_stages[0][0].name == "PPT Round"

    # Schedule should skip h_unverified and h_no_deadline, creating only 3 for h_verified
    created = notif_service.schedule_deadline_reminders()
    assert created == 3
    assert session.query(Notification).filter_by(hackathon_id=h_unverified.id).count() == 0
    assert session.query(Notification).filter_by(hackathon_id=h_no_deadline.id).count() == 0
    assert session.query(Notification).filter_by(hackathon_id=h_verified.id).count() == 3

    # Dispatch due notifications for verified hackathon -> sends emails
    sent = notif_service.dispatch_pending_notifications(max_batch=10)
    assert sent >= 2  # 7d and 3d are already due (scheduled_at <= now for deadline in +2d)
    assert len(email_provider.sent_emails) == sent

    # Dispatch-time safety gate: if a pending notification exists for an unverified hackathon,
    # dispatch must CANCEL it and send 0 emails
    ConsoleEmailProvider.clear_sent()
    unsafe_pending = Notification(
        user_id=owner.id,
        hackathon_id=h_unverified.id,
        notification_type=NotificationType.DEADLINE_1D.value,
        channel=NotificationChannel.EMAIL.value,
        scheduled_at=now - timedelta(minutes=5),
        status=NotificationStatus.PENDING.value,
        attempt_count=0,
        payload={"hackathon_title": h_unverified.title, "days_remaining": 1},
    )
    session.add(unsafe_pending)
    session.commit()

    sent_after = notif_service.dispatch_pending_notifications(max_batch=10)
    assert sent_after == 0
    assert len(email_provider.sent_emails) == 0
    session.refresh(unsafe_pending)
    assert unsafe_pending.status == NotificationStatus.CANCELLED.value
    assert "unverified" in (unsafe_pending.last_error or "").lower()
