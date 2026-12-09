"""Tests for Milestone 1: Data Freshness, Source Health, SSRF/Retry, and Ingestion Fixes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import socket
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest

from hackathon_tracker.config import settings
from hackathon_tracker.database.models.enums import (
    AssetProcessingStatus,
    AssetType,
    ConnectorType,
    EventStatus,
    FreshnessStatus,
    IngestionRunStatus,
    ParticipationMode,
    RegistrationStatus,
    SourceHealthStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.ingestion import IngestionRun
from hackathon_tracker.database.models.source import HackathonAsset, HackathonSource, Source
from hackathon_tracker.database.session import get_session
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.connectors.hackerearth import HackerEarthConnector
from hackathon_tracker.ingestion.connectors.mlh import MLHConnector
from hackathon_tracker.ingestion.connectors.mock import MockConnector
from hackathon_tracker.ingestion.documents.security import SSRFProtectionError
from hackathon_tracker.ingestion.documents.service import DocumentProcessingService
from hackathon_tracker.ingestion.models import (
    DeduplicationResult,
    ExtractedHackathon,
    NormalizedHackathon,
    RawHackathon,
)
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer
from hackathon_tracker.ingestion.orchestrator import IngestionOrchestrator
from hackathon_tracker.ingestion.persistence import IngestionPersister
from hackathon_tracker.main import app
from hackathon_tracker.services.freshness_service import FreshnessVerificationService
from hackathon_tracker.worker import HackathonWorker


class _TestConnector(BaseConnector):
    """Concrete connector for testing BaseConnector HTTP/SSRF/retry behavior."""

    async def fetch(self, limit=None):
        return []


# ─────────────────────────────────────────────────────────────
# 1. IngestionRun.run_metadata & Geo Filtering (INDIA_ACCESSIBLE vs UNKNOWN)
# ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_persists_run_metadata_and_india_relevance(session):
    """Completed runs persist run_metadata, retain INDIA_ACCESSIBLE, and skip new UNKNOWN offline events."""
    events = [
        # Online -> INDIA_ACCESSIBLE (retained)
        RawHackathon(
            source_name="TestFeed",
            source_url="https://feed.example/1",
            external_id="online-1",
            raw_title="Global Online AI Hack",
            raw_location="online",
            raw_dates={"deadline": "2027-05-01T12:00:00Z"},
        ),
        # Offline in Germany -> UNKNOWN (skipped as non-India)
        RawHackathon(
            source_name="TestFeed",
            source_url="https://feed.example/2",
            external_id="berlin-2",
            raw_title="Berlin Local Hardware Hack",
            raw_location={"city": "Berlin", "country": "Germany", "mode": "offline"},
            raw_dates={"deadline": "2027-05-02T12:00:00Z"},
        ),
        # Physically in India -> INDIA_BASED (retained)
        RawHackathon(
            source_name="TestFeed",
            source_url="https://feed.example/3",
            external_id="blr-3",
            raw_title="Bengaluru Buildathon",
            raw_location={"city": "Bengaluru", "country": "India", "mode": "offline"},
            raw_dates={"deadline": "2027-05-03T12:00:00Z"},
        ),
    ]
    connector = MockConnector(name="TestFeed", preset_events=events)
    orchestrator = IngestionOrchestrator()

    summary = await orchestrator.run(connector, session)

    assert summary.status == "completed"
    assert summary.records_fetched == 3
    assert summary.records_created == 2

    run_record = session.query(IngestionRun).filter_by(id=summary.run_id).first()
    assert run_record is not None
    assert run_record.status == IngestionRunStatus.COMPLETED.value
    assert run_record.run_metadata is not None
    assert run_record.run_metadata["records_discovered"] == 3
    assert run_record.run_metadata["records_created"] == 2
    assert run_record.run_metadata["records_skipped_non_india"] == 1

    titles = {h.title for h in session.query(Hackathon).all()}
    assert titles == {"Global Online AI Hack", "Bengaluru Buildathon"}


@pytest.mark.asyncio
async def test_orchestrator_persists_run_metadata_on_failure_and_preserves_data(session):
    """Failing runs persist run_metadata, update Source health, and never delete existing hackathons."""
    persister = IngestionPersister()
    source = persister.get_or_create_source(session, "GuardedPlatform", "https://guarded.example")
    existing = Hackathon(
        title="Existing Preserved Hack",
        slug="existing-preserved-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.UNVERIFIED,
        participation_mode=ParticipationMode.ONLINE,
        freshness_status=FreshnessStatus.VERIFIED.value,
    )
    session.add(existing)
    session.flush()
    session.add(HackathonSource(hackathon_id=existing.id, source_id=source.id, external_id="g-1"))
    session.commit()

    class BlockedConnector(MockConnector):
        async def fetch(self, limit=None):
            req = httpx.Request("GET", self.base_url)
            resp = httpx.Response(403, request=req)
            raise PermissionError("Blocked by Cloudflare WAF") from httpx.HTTPStatusError(
                "403 Forbidden", request=req, response=resp
            )

    connector = BlockedConnector(name="GuardedPlatform", base_url="https://guarded.example")
    summary = await IngestionOrchestrator().run(connector, session)

    assert summary.status == "failed"
    run_record = session.query(IngestionRun).filter_by(id=summary.run_id).first()
    assert run_record is not None
    assert run_record.status == IngestionRunStatus.FAILED.value
    assert run_record.run_metadata is not None
    assert run_record.run_metadata["error_type"] == "PermissionError"
    assert run_record.run_metadata["http_status"] == 403

    session.refresh(source)
    assert source.is_active is True
    assert source.health_status == SourceHealthStatus.BLOCKED.value
    assert source.consecutive_failures == 1
    assert source.last_http_status == 403
    assert session.query(Hackathon).filter_by(id=existing.id).first() is not None


def test_normalizer_marks_completed_when_only_end_date_is_past():
    """Normalizer marks EventStatus.COMPLETED when end_date < now even if start_date is None."""
    normalizer = Normalizer()
    extracted = ExtractedHackathon(
        source_name="Test",
        source_url="https://example.org/h1",
        title="Past End Date Only",
        end_date_str="2020-01-10T12:00:00Z",
    )
    normalized = normalizer.normalize(extracted)
    assert normalized.event_starts_at is None
    assert normalized.event_status == EventStatus.COMPLETED


# ─────────────────────────────────────────────────────────────
# 2. Change Detection & Old Value Preservation
# ─────────────────────────────────────────────────────────────


def test_persistence_records_change_history_and_preserves_none_fields(session):
    """Updating an existing hackathon records old/new values in change_history without null overwrites."""
    persister = IngestionPersister()
    source = persister.get_or_create_source(session, "Devpost", "https://devpost.com")

    old_deadline = datetime(2027, 6, 1, 18, 0, tzinfo=timezone.utc)
    new_deadline = datetime(2027, 6, 15, 18, 0, tzinfo=timezone.utc)

    item1 = NormalizedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/hackathons",
        external_id="dp-1",
        title="India AI Challenge",
        slug="india-ai-challenge",
        description="Initial detailed description.",
        event_url="https://india-ai.devpost.com",
        registration_deadline=old_deadline,
        is_timezone_known=True,
        prize_value_usd=5000.0,
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
    )
    hackathon, is_new = persister.persist(
        session, item1, DeduplicationResult(is_duplicate=False), source
    )
    assert is_new is True
    assert hackathon.freshness_status == FreshnessStatus.VERIFIED.value
    assert hackathon.original_source_url == "https://india-ai.devpost.com"
    assert hackathon.last_verified_at is not None

    # Re-ingest identical item -> no spurious change_history in SQLite (naive vs aware check)
    dedup = DeduplicationResult(is_duplicate=True, existing_hackathon_id=hackathon.id)
    unchanged_h, is_new_2 = persister.persist(session, item1, dedup, source)
    assert is_new_2 is False
    assert unchanged_h.freshness_status == FreshnessStatus.VERIFIED.value
    assert unchanged_h.change_history == []

    # Re-ingest with deadline extension + prize change, but description=None
    item2 = NormalizedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/hackathons",
        external_id="dp-1",
        title="India AI Challenge",
        slug="india-ai-challenge",
        description=None,  # Must NOT overwrite existing description
        event_url="https://india-ai.devpost.com",
        registration_deadline=new_deadline,
        is_timezone_known=True,
        prize_value_usd=10000.0,
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
    )
    changed_h, _ = persister.persist(session, item2, dedup, source)

    assert changed_h.description == "Initial detailed description."
    assert changed_h.prize_value_usd == 10000.0
    assert changed_h.freshness_status == FreshnessStatus.CHANGED.value
    assert changed_h.source_updated_at is not None
    assert len(changed_h.change_history) == 2

    fields_changed = {entry["field"]: entry for entry in changed_h.change_history}
    assert fields_changed["prize_value_usd"]["old_value"] == 5000.0
    assert fields_changed["prize_value_usd"]["new_value"] == 10000.0
    assert fields_changed["registration_deadline"]["old_value"] == old_deadline.isoformat()
    assert fields_changed["registration_deadline"]["new_value"] == new_deadline.isoformat()


def test_persistence_raw_dates_preserves_existing_values_when_secondary_has_none(session):
    """Secondary source omitting date fields (None) must not overwrite existing raw_dates strings."""
    persister = IngestionPersister()
    primary = persister.get_or_create_source(session, "Devfolio", "https://devfolio.co")
    secondary = persister.get_or_create_source(session, "Devpost", "https://devpost.com")

    item1 = NormalizedHackathon(
        source_name="Devfolio",
        source_url="https://devfolio.co/hackathons",
        external_id="df-raw-1",
        title="Raw Dates Preservation Hack",
        slug="raw-dates-preservation-hack",
        event_url="https://raw-dates.devfolio.co",
        original_dates={
            "start_date_raw": "2027-07-01 09:00 IST",
            "deadline_raw": "2027-06-25 23:59 IST",
        },
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
    )
    hackathon, is_new = persister.persist(
        session, item1, DeduplicationResult(is_duplicate=False), primary
    )
    assert is_new is True
    assert hackathon.raw_dates == {
        "start_date_raw": "2027-07-01 09:00 IST",
        "deadline_raw": "2027-06-25 23:59 IST",
    }

    dedup = DeduplicationResult(is_duplicate=True, existing_hackathon_id=hackathon.id)
    item2 = NormalizedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/hackathons",
        external_id="dp-raw-1",
        title="Raw Dates Preservation Hack",
        slug="raw-dates-preservation-hack",
        event_url="https://raw-dates.devfolio.co",
        original_dates={
            "start_date_raw": None,
            "deadline_raw": None,
            "end_date_raw": "2027-07-03 18:00 UTC",
        },
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
    )
    updated, is_new_2 = persister.persist(session, item2, dedup, secondary)
    assert is_new_2 is False
    assert updated.raw_dates == {
        "start_date_raw": "2027-07-01 09:00 IST",
        "deadline_raw": "2027-06-25 23:59 IST",
        "end_date_raw": "2027-07-03 18:00 UTC",
    }

    item3 = NormalizedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/hackathons",
        external_id="dp-raw-1",
        title="Raw Dates Preservation Hack",
        slug="raw-dates-preservation-hack",
        event_url="https://raw-dates.devfolio.co",
        original_dates={"start_date_raw": None, "deadline_raw": None},
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
    )
    unchanged, _ = persister.persist(session, item3, dedup, secondary)
    assert unchanged.raw_dates == {
        "start_date_raw": "2027-07-01 09:00 IST",
        "deadline_raw": "2027-06-25 23:59 IST",
        "end_date_raw": "2027-07-03 18:00 UTC",
    }


@pytest.mark.asyncio
async def test_orchestrator_rolls_back_session_on_per_record_db_error(session, monkeypatch):
    """A DB IntegrityError on one record rolls back only that transaction without poisoning the Session."""
    events = [
        RawHackathon(
            source_name="RollbackFeed",
            source_url="https://rollback.example/1",
            external_id="bad-1",
            raw_title="Failing First Hack",
            raw_location="online",
            raw_dates={"deadline": "2027-08-01T12:00:00Z"},
        ),
        RawHackathon(
            source_name="RollbackFeed",
            source_url="https://rollback.example/2",
            external_id="good-2",
            raw_title="Valid Second Hack",
            raw_location="online",
            raw_dates={"deadline": "2027-08-05T12:00:00Z"},
        ),
    ]
    connector = MockConnector(name="RollbackFeed", preset_events=events)
    orchestrator = IngestionOrchestrator()
    orig_persist = orchestrator.persister.persist
    calls = {"count": 0}

    def flaky_persist(db, item, dedup_result, source):
        calls["count"] += 1
        if calls["count"] == 1:
            # Trigger a genuine SQLAlchemy IntegrityError + PendingRollbackError state
            db.add(Hackathon(title="Invalid Null Slug", slug=None))  # type: ignore[arg-type]
            db.flush()
        return orig_persist(db, item, dedup_result, source)

    monkeypatch.setattr(orchestrator.persister, "persist", flaky_persist)

    summary = await orchestrator.run(connector, session)

    assert summary.status == "completed"
    assert summary.records_created == 1
    assert len(summary.errors) == 1

    run_record = session.query(IngestionRun).filter_by(id=summary.run_id).first()
    assert run_record is not None
    assert run_record.status == IngestionRunStatus.PARTIAL.value
    assert session.query(Hackathon).filter_by(title="Valid Second Hack").first() is not None
    source = session.query(Source).filter_by(name="RollbackFeed").first()
    assert source is not None
    assert source.health_status == SourceHealthStatus.HEALTHY.value


# ─────────────────────────────────────────────────────────────
# 3. Freshness Service: Reg-Closed vs Expired, Stale, Source Health & Omission
# ─────────────────────────────────────────────────────────────


def test_freshness_distinguishes_reg_closed_from_expired_and_detects_stale(session):
    """Registration-closed active events are NOT marked EXPIRED; ended and stale events are flagged."""
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    # 1. Registration closed, event still ongoing/upcoming in future -> CLOSED, not EXPIRED
    h_reg_closed = Hackathon(
        title="Reg Closed Active Event",
        slug="reg-closed-active",
        registration_deadline=now - timedelta(days=1),
        event_starts_at=now + timedelta(days=1),
        event_ends_at=now + timedelta(days=3),
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        freshness_status=FreshnessStatus.VERIFIED.value,
        last_verified_at=now - timedelta(hours=1),
    )

    # 2. Event ended -> COMPLETED & EXPIRED
    h_ended = Hackathon(
        title="Ended Event",
        slug="ended-event",
        registration_deadline=now - timedelta(days=5),
        event_starts_at=now - timedelta(days=3),
        event_ends_at=now - timedelta(days=1),
        registration_status=RegistrationStatus.CLOSED,
        event_status=EventStatus.ONGOING,
        verification_status=VerificationStatus.VERIFIED,
        freshness_status=FreshnessStatus.VERIFIED.value,
        last_verified_at=now - timedelta(hours=1),
    )

    # 3. Active event not verified within VERIFICATION_INTERVAL_HOURS -> POSSIBLY_OUTDATED + STALE
    h_stale = Hackathon(
        title="Stale Active Event",
        slug="stale-active-event",
        registration_deadline=now + timedelta(days=10),
        event_ends_at=now + timedelta(days=12),
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        freshness_status=FreshnessStatus.VERIFIED.value,
        last_verified_at=now - timedelta(hours=settings.VERIFICATION_INTERVAL_HOURS + 2),
    )

    session.add_all([h_reg_closed, h_ended, h_stale])
    session.commit()

    stats = FreshnessVerificationService(session).refresh_freshness_states(now=now)
    assert stats["marked_reg_closed"] == 1
    assert stats["marked_expired"] == 1
    assert stats["marked_stale"] == 1

    session.refresh(h_reg_closed)
    session.refresh(h_ended)
    session.refresh(h_stale)

    assert h_reg_closed.registration_status == RegistrationStatus.CLOSED
    assert h_reg_closed.freshness_status == FreshnessStatus.VERIFIED.value

    assert h_ended.event_status == EventStatus.COMPLETED
    assert h_ended.freshness_status == FreshnessStatus.EXPIRED.value

    assert h_stale.freshness_status == FreshnessStatus.POSSIBLY_OUTDATED.value
    assert h_stale.verification_status == VerificationStatus.STALE
    assert h_stale.stale_reason is not None


def test_source_health_transitions_and_missing_listing_unavailability(session):
    """Source health tracks 429/5xx/empty without deleting rows; full non-empty run flags omissions."""
    persister = IngestionPersister()
    source = persister.get_or_create_source(session, "MLH", "https://mlh.io")
    service = FreshnessVerificationService(session)

    # 429 -> DEGRADED
    service.record_source_failure(source, error="Rate limited", http_status=429)
    assert source.health_status == SourceHealthStatus.DEGRADED.value
    assert source.consecutive_failures == 1
    assert source.is_active is True

    # 503 -> FAILING
    service.record_source_failure(source, error="Service unavailable", http_status=503)
    assert source.health_status == SourceHealthStatus.FAILING.value
    assert source.consecutive_failures == 2

    # Empty 200 -> DEGRADED (consecutive_failures reset)
    service.record_source_success(source, http_status=200, fetched_count=0)
    assert source.health_status == SourceHealthStatus.DEGRADED.value
    assert source.consecutive_failures == 0

    # Non-empty 200 -> HEALTHY
    service.record_source_success(source, http_status=200, fetched_count=5)
    assert source.health_status == SourceHealthStatus.HEALTHY.value

    # Missing listing tracking (non-deletion)
    h_seen = Hackathon(
        title="Seen Event",
        slug="seen-event",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        freshness_status=FreshnessStatus.VERIFIED.value,
    )
    h_missing = Hackathon(
        title="Omitted Event",
        slug="omitted-event",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        freshness_status=FreshnessStatus.VERIFIED.value,
    )
    session.add_all([h_seen, h_missing])
    session.flush()
    session.add_all(
        [
            HackathonSource(hackathon_id=h_seen.id, source_id=source.id, external_id="1"),
            HackathonSource(hackathon_id=h_missing.id, source_id=source.id, external_id="2"),
        ]
    )
    session.commit()

    marked = service.mark_missing_listings_unavailable(source.id, {h_seen.id})
    assert marked == 1
    session.refresh(h_missing)
    session.refresh(h_seen)
    assert h_missing.freshness_status == FreshnessStatus.UNAVAILABLE.value
    assert h_missing.unavailable_since is not None
    assert h_seen.freshness_status == FreshnessStatus.VERIFIED.value


# ─────────────────────────────────────────────────────────────
# 4. BaseConnector SSRF Blocking & Polite Retry + MLH Failure Propagation
# ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_connector_ssrf_blocks_private_loopback_metadata_and_redirects():
    """BaseConnector blocks private/loopback/metadata URLs, non-HTTP schemes, and private redirects."""
    connector = _TestConnector(name="Test", base_url="https://93.184.216.34")

    for bad_url in [
        "http://127.0.0.1:8000/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/secret",
        "http://localhost/health",
        "file:///etc/passwd",
    ]:
        with pytest.raises(SSRFProtectionError):
            await connector.fetch_url_with_retry(bad_url)

    # Redirect from public IP -> loopback IP must be blocked
    def redirect_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:9000/internal"})

    ssrf_redirect_connector = _TestConnector(
        name="TestRedirect",
        base_url="https://93.184.216.34",
        transport=httpx.MockTransport(redirect_handler),
    )
    with pytest.raises(SSRFProtectionError):
        await ssrf_redirect_connector.fetch_url_with_retry("https://93.184.216.34/start")


@pytest.mark.asyncio
async def test_connector_retries_429_and_503_and_does_not_retry_403(monkeypatch):
    """BaseConnector retries 429 (with Retry-After) and 503, but fails immediately on 403."""
    # Patch DNS for test domain
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port=None, *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
        ],
    )

    attempts = {"count": 0}

    def retry_handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, request=request)
        if attempts["count"] == 2:
            return httpx.Response(503, headers={"Retry-After": "0"}, request=request)
        return httpx.Response(200, json={"ok": True}, request=request)

    conn = _TestConnector(
        name="RetryConn",
        base_url="https://api.example.com",
        max_retries=3,
        transport=httpx.MockTransport(retry_handler),
    )
    resp = await conn.fetch_url_with_retry("https://api.example.com/events")
    assert resp.status_code == 200
    assert attempts["count"] == 3

    # 403 must NOT be retried
    forbidden_attempts = {"count": 0}

    def forbidden_handler(request: httpx.Request) -> httpx.Response:
        forbidden_attempts["count"] += 1
        return httpx.Response(403, request=request)

    forbidden_conn = _TestConnector(
        name="ForbiddenConn",
        base_url="https://api.example.com",
        max_retries=3,
        transport=httpx.MockTransport(forbidden_handler),
    )
    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await forbidden_conn.fetch_url_with_retry("https://api.example.com/protected")
    assert exc_info.value.response.status_code == 403
    assert forbidden_attempts["count"] == 1


@pytest.mark.asyncio
async def test_mlh_connector_raises_when_all_candidates_fail():
    """MLHConnector raises HTTPError instead of returning [] when every candidate URL fails."""
    connector = MLHConnector()
    req = httpx.Request("GET", "https://mlh.io/events")
    err = httpx.HTTPStatusError("503 Service Unavailable", request=req, response=httpx.Response(503, request=req))
    connector.fetch_url_with_retry = AsyncMock(side_effect=err)

    with pytest.raises(httpx.HTTPError):
        await connector.fetch()


@pytest.mark.asyncio
async def test_hackerearth_pagination_raises_on_page2_errors_and_breaks_on_404(session, monkeypatch):
    """HackerEarthConnector breaks only on page>=2 HTTP 404 and raises on 503/429/403/timeout."""
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port=None, *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
        ],
    )

    page1_payload = {
        "response": [
            {
                "id": "he-p1",
                "title": "HackerEarth Page 1 AI Hack",
                "url": "/challenges/hackathon/he-p1/",
                "company": "HackerEarth",
                "start_utc_tz": "2027-08-01T00:00:00Z",
                "end_utc_tz": "2027-08-10T23:59:59Z",
                "time_zone": "UTC",
                "is_online": True,
            }
        ]
    }

    def _make_connector(page2_status: int | Exception) -> HackerEarthConnector:
        def handler(request: httpx.Request) -> httpx.Response:
            page_num = request.url.params.get("page")
            if page_num == "1":
                return httpx.Response(200, json=page1_payload, request=request)
            if isinstance(page2_status, Exception):
                raise page2_status
            return httpx.Response(page2_status, request=request)

        conn = HackerEarthConnector(max_retries=1, max_pages=5)
        conn._transport = httpx.MockTransport(handler)
        return conn

    # 503, 429, 403 on page 2 MUST raise
    for status_code in (503, 429, 403):
        conn = _make_connector(status_code)
        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await conn.fetch()
        assert exc_info.value.response.status_code == status_code

    # TimeoutException on page 2 MUST raise
    timeout_conn = _make_connector(httpx.ReadTimeout("Page 2 timed out"))
    with pytest.raises(httpx.TimeoutException):
        await timeout_conn.fetch()

    # 404 on page 2 cleanly ends pagination and returns page 1 items
    conn_404 = _make_connector(404)
    items = await conn_404.fetch()
    assert len(items) == 1
    assert items[0].external_id == "he-p1"

    # Orchestrator integration: page-2 503 records failure & does NOT mark page-2 event UNAVAILABLE;
    # page-2 404 completes full run & marks omitted page-2 event UNAVAILABLE.
    source = IngestionPersister().get_or_create_source(
        session, "HackerEarth", HackerEarthConnector.DEFAULT_API_URL
    )
    existing_p2 = Hackathon(
        title="HackerEarth Page 2 Hack",
        slug="hackerearth-page-2-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        participation_mode=ParticipationMode.ONLINE,
        freshness_status=FreshnessStatus.VERIFIED.value,
    )
    session.add(existing_p2)
    session.flush()
    session.add(
        HackathonSource(hackathon_id=existing_p2.id, source_id=source.id, external_id="he-p2")
    )
    session.commit()

    summary_503 = await IngestionOrchestrator().run(_make_connector(503), session, limit=None)
    assert summary_503.status == "failed"
    session.refresh(existing_p2)
    session.refresh(source)
    assert existing_p2.freshness_status == FreshnessStatus.VERIFIED.value
    assert source.last_http_status == 503
    assert source.health_status == SourceHealthStatus.FAILING.value

    summary_404 = await IngestionOrchestrator().run(_make_connector(404), session, limit=None)
    assert summary_404.status == "completed"
    session.refresh(existing_p2)
    assert existing_p2.freshness_status == FreshnessStatus.UNAVAILABLE.value


# ─────────────────────────────────────────────────────────────
# 5. Worker Fixes (DocumentProcessingService + Verification Job)
# ─────────────────────────────────────────────────────────────


def test_worker_document_extraction_and_verification_cycle_and_jobs(session, monkeypatch):
    """Worker invokes DocumentProcessingService.process_asset(db, asset.id) and schedules verification."""
    hackathon = Hackathon(
        title="Worker Asset Hack",
        slug="worker-asset-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        last_verified_at=datetime.now(timezone.utc) - timedelta(hours=settings.VERIFICATION_INTERVAL_HOURS + 5),
        freshness_status=FreshnessStatus.VERIFIED.value,
    )
    session.add(hackathon)
    session.flush()

    asset = HackathonAsset(
        hackathon_id=hackathon.id,
        asset_type=AssetType.POSTER.value,
        source_url="https://example.com/poster.png",
        processing_status=AssetProcessingStatus.PENDING.value,
    )
    session.add(asset)
    session.commit()

    called_with = []

    def fake_process_asset(self, db, asset_id):
        called_with.append((db, asset_id))
        return None

    monkeypatch.setattr(DocumentProcessingService, "process_asset", fake_process_asset)

    worker = HackathonWorker()
    doc_summary = worker.run_document_extraction_cycle(session=session)
    assert doc_summary == {"processed": 1, "failed": 0}
    assert called_with == [(session, asset.id)]

    ver_summary = worker.run_verification_cycle(session=session)
    assert ver_summary["marked_stale"] == 1
    session.refresh(hackathon)
    assert hackathon.freshness_status == FreshnessStatus.POSSIBLY_OUTDATED.value

    worker.register_jobs()
    try:
        job = worker.scheduler.get_job("job_freshness_verification")
        assert job is not None
        expected_interval = timedelta(hours=max(settings.VERIFICATION_INTERVAL_HOURS, 1))
        assert job.trigger.interval == expected_interval
    finally:
        worker.scheduler.remove_all_jobs()


# ─────────────────────────────────────────────────────────────
# 6. API Exposure for Freshness, Provenance & Source Health
# ─────────────────────────────────────────────────────────────


def test_api_exposes_freshness_provenance_and_source_health(session):
    """GET /hackathons, /hackathons/{id}, and /sources expose M1 additive fields and freshness filter."""
    now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    source = Source(
        name="Devfolio",
        slug="devfolio",
        base_url="https://api.devfolio.co/api/hackathons",
        connector_type=ConnectorType.API.value,
        is_active=True,
        health_status=SourceHealthStatus.BLOCKED.value,
        last_failure_at=now,
        consecutive_failures=2,
        last_http_status=403,
        last_error="Cloudflare WAF",
    )
    session.add(source)
    session.flush()

    h_changed = Hackathon(
        title="Changed Freshness Hack",
        slug="changed-freshness-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.VERIFIED,
        freshness_status=FreshnessStatus.CHANGED.value,
        last_verified_at=now,
        source_updated_at=now,
        original_source_url="https://changed.devfolio.co",
        change_history=[
            {
                "changed_at": now.isoformat(),
                "field": "prize_value_usd",
                "old_value": 1000.0,
                "new_value": 2000.0,
                "source": "devfolio",
            }
        ],
    )
    h_stale = Hackathon(
        title="Outdated Hack",
        slug="outdated-hack",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        verification_status=VerificationStatus.STALE,
        freshness_status=FreshnessStatus.POSSIBLY_OUTDATED.value,
        stale_reason="Not re-verified within 6h verification interval.",
        original_source_url="https://outdated.devfolio.co",
    )
    session.add_all([h_changed, h_stale])
    session.flush()
    session.add(
        HackathonSource(
            hackathon_id=h_changed.id,
            source_id=source.id,
            external_id="df-1",
            source_url="https://api.devfolio.co/api/hackathons",
        )
    )
    session.commit()

    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app) as client:
            # 1. Sources endpoint exposes health fields
            src_resp = client.get("/api/v1/sources")
            assert src_resp.status_code == 200
            src_data = src_resp.json()
            assert len(src_data) == 1
            assert src_data[0]["health_status"] == "blocked"
            assert src_data[0]["consecutive_failures"] == 2
            assert src_data[0]["last_http_status"] == 403
            assert src_data[0]["last_error"] == "Cloudflare WAF"

            # 2. Hackathons list exposes freshness fields & supports freshness_status filter
            list_resp = client.get("/api/v1/hackathons", params={"freshness_status": "changed"})
            assert list_resp.status_code == 200
            list_data = list_resp.json()
            assert list_data["total"] == 1
            assert list_data["items"][0]["id"] == str(h_changed.id)
            assert list_data["items"][0]["freshness_status"] == "changed"
            assert list_data["items"][0]["original_source_url"] == "https://changed.devfolio.co"
            assert list_data["items"][0]["last_verified_at"] is not None

            # 3. Hackathon detail exposes full M1 freshness, change_history, and sources
            detail_resp = client.get(f"/api/v1/hackathons/{h_changed.id}")
            assert detail_resp.status_code == 200
            detail_data = detail_resp.json()
            assert detail_data["freshness_status"] == "changed"
            assert detail_data["original_source_url"] == "https://changed.devfolio.co"
            assert detail_data["source_updated_at"] is not None
            assert len(detail_data["change_history"]) == 1
            assert detail_data["change_history"][0]["field"] == "prize_value_usd"
            assert len(detail_data["sources"]) == 1
            assert detail_data["sources"][0]["external_id"] == "df-1"
    finally:
        app.dependency_overrides.pop(get_session, None)
