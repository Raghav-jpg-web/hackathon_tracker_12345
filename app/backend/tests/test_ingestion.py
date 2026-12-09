"""Tests for the Modular Ingestion Engine."""

from datetime import datetime, timezone
import pytest

from hackathon_tracker.database.models.enums import (
    EventStatus,
    ParticipationMode,
    RegistrationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.ingestion import IngestionRun
from hackathon_tracker.database.models.source import HackathonSource, Source
from hackathon_tracker.ingestion.connectors.mock import MockConnector
from hackathon_tracker.ingestion.deduplication.deduplicator import Deduplicator
from hackathon_tracker.ingestion.extractors.base import BaseExtractor
from hackathon_tracker.ingestion.models import (
    ExtractedHackathon,
    NormalizedHackathon,
    RawHackathon,
    ValidationStatus,
)
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer
from hackathon_tracker.ingestion.orchestrator import IngestionOrchestrator
from hackathon_tracker.ingestion.persistence import IngestionPersister
from hackathon_tracker.ingestion.validation.validator import Validator


# ─────────────────────────────────────────────────────────────
# 1. Fetching Interface & Mock Connector Tests
# ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_mock_connector_fetch_all():
    connector = MockConnector()
    events = await connector.fetch()
    assert len(events) == 4
    assert events[0].source_name == "MockPlatform"
    assert events[0].raw_title == "Global AI Hackathon 2026"


@pytest.mark.asyncio
async def test_mock_connector_fetch_limit():
    connector = MockConnector()
    events = await connector.fetch(limit=2)
    assert len(events) == 2


# ─────────────────────────────────────────────────────────────
# 2. Extractor Tests
# ─────────────────────────────────────────────────────────────

def test_extractor_cleans_html_and_extracts_fields():
    extractor = BaseExtractor()
    raw = RawHackathon(
        source_name="TestPlatform",
        source_url="https://test.local/h1",
        raw_title="  <b>Web3</b> Hackathon \n  ",
        raw_description="<p>Build on <strong>Ethereum</strong> and L2s.</p>",
        raw_dates={"start": "2026-11-01", "deadline": "2026-10-25"},
        raw_location={"city": "Berlin", "country": "Germany", "mode": "in-person"},
        raw_prizes={"pool": "$20,000"},
        raw_eligibility={"min_team": 1, "max_team": 5, "text": "Students only"},
        raw_tags=["Web3", "Crypto"],
    )
    extracted = extractor.extract(raw)
    assert extracted.title == "<b>Web3</b> Hackathon"  # Text extracted
    assert extracted.description == "Build on Ethereum and L2s."  # HTML stripped
    assert extracted.city_str == "Berlin"
    assert extracted.mode_str == "in-person"
    assert extracted.prize_pool_str == "$20,000"
    assert extracted.min_team_size == 1
    assert extracted.max_team_size == 5
    assert extracted.eligibility_text == "Students only"


def test_extractor_preserves_none_values():
    extractor = BaseExtractor()
    raw = RawHackathon(source_name="Test", source_url="https://test.local/h2")
    extracted = extractor.extract(raw)
    assert extracted.title is None
    assert extracted.description is None
    assert extracted.registration_deadline_str is None


# ─────────────────────────────────────────────────────────────
# 3. Normalizer Tests
# ─────────────────────────────────────────────────────────────

def test_normalizer_generates_slug_and_cleans_urls():
    normalizer = Normalizer()
    extracted = ExtractedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/events/ai-jam?utm_source=twitter&ref=share",
        external_id="dev-99",
        title="  AI Vision Jam 2026!  ",
        registration_url="https://devpost.com/register/?utm_campaign=spring#form",
    )
    normalized = normalizer.normalize(extracted)
    assert normalized.title == "AI Vision Jam 2026!"
    assert normalized.slug == "ai-vision-jam-2026-dev-99"
    # Query tracking stripped
    assert normalized.source_url == "https://devpost.com/events/ai-jam?utm_source=twitter&ref=share"
    assert "utm_campaign" not in normalized.registration_url


def test_normalizer_parses_utc_dates_and_participation_mode():
    normalizer = Normalizer()
    extracted = ExtractedHackathon(
        source_name="Test",
        source_url="https://test.local",
        title="Date Test",
        registration_deadline_str="2026-12-31T23:59:59Z",
        start_date_str="2027-01-05 10:00:00",
        mode_str="remote",
        prize_pool_str="50k USD",
    )
    normalized = normalizer.normalize(extracted)
    assert normalized.registration_deadline.year == 2026
    assert normalized.registration_deadline.tzinfo == timezone.utc
    assert normalized.participation_mode == ParticipationMode.ONLINE
    assert normalized.prize_value_usd == 50000.0
    assert normalized.has_prizes is True


# ─────────────────────────────────────────────────────────────
# 4. Validator Tests
# ─────────────────────────────────────────────────────────────

def test_validator_accepts_valid_complete_record():
    validator = Validator()
    item = NormalizedHackathon(
        source_name="Test",
        source_url="https://test.local",
        title="Complete Hackathon",
        slug="complete-hackathon",
        description="A full-length detailed description of the hackathon event.",
        registration_deadline=datetime(2026, 12, 1, tzinfo=timezone.utc),
        event_starts_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
        event_ends_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
    )
    result = validator.validate(item)
    assert result.status == ValidationStatus.VALID
    assert result.is_acceptable is True
    assert len(result.errors) == 0


def test_validator_accepts_partially_complete_record():
    validator = Validator()
    item = NormalizedHackathon(
        source_name="Test",
        source_url="https://test.local",
        title="Partial Hackathon",
        slug="partial-hackathon",
        # Missing description and dates
    )
    result = validator.validate(item)
    assert result.status == ValidationStatus.PARTIALLY_COMPLETE
    assert result.is_acceptable is True
    assert len(result.warnings) > 0


def test_validator_rejects_invalid_records():
    validator = Validator()

    # Empty title
    item1 = NormalizedHackathon(
        source_name="Test",
        source_url="https://test.local",
        title="   ",
        slug="bad",
    )
    assert validator.validate(item1).status == ValidationStatus.INVALID

    # Contradictory dates (ends before starts)
    item2 = NormalizedHackathon(
        source_name="Test",
        source_url="https://test.local",
        title="Time Traveler Hack",
        slug="time-traveler",
        event_starts_at=datetime(2026, 10, 10, tzinfo=timezone.utc),
        event_ends_at=datetime(2026, 10, 5, tzinfo=timezone.utc),
    )
    assert validator.validate(item2).status == ValidationStatus.INVALID


# ─────────────────────────────────────────────────────────────
# 5. Deduplication Tests
# ─────────────────────────────────────────────────────────────

def test_deduplicator_exact_match_by_url(session):
    existing = Hackathon(
        title="Existing Hackathon",
        slug="existing-hackathon",
        registration_url="https://unique.local/reg",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add(existing)
    session.commit()

    dedup = Deduplicator()
    incoming = NormalizedHackathon(
        source_name="SourceB",
        source_url="https://other.local",
        title="Another Title But Same Registration",
        slug="another-title",
        registration_url="https://unique.local/reg",
    )
    res = dedup.find_duplicate(incoming, session)
    assert res.is_duplicate is True
    assert res.existing_hackathon_id == existing.id
    assert res.match_strategy == "exact_url"


def test_deduplicator_fuzzy_title_match(session):
    existing = Hackathon(
        title="ETHGlobal Bangkok 2026",
        slug="ethglobal-bangkok-2026",
        organizer="ETHGlobal",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        participation_mode=ParticipationMode.OFFLINE,
    )
    session.add(existing)
    session.commit()

    dedup = Deduplicator()
    incoming = NormalizedHackathon(
        source_name="Devfolio",
        source_url="https://devfolio.co/ethglobal-bkk",
        title="ETHGlobal Bangkok (2026 Edition)",
        slug="ethglobal-bangkok-2026-edition",
        organizer="ETHGlobal",
    )
    res = dedup.find_duplicate(incoming, session)
    assert res.is_duplicate is True
    assert res.existing_hackathon_id == existing.id
    assert res.confidence >= 0.90


def test_deduplicator_flags_ambiguous_without_automerge(session):
    existing = Hackathon(
        title="AI Hackathon Winter",
        slug="ai-hackathon-winter",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add(existing)
    session.commit()

    dedup = Deduplicator()
    # Similar but distinct title
    incoming = NormalizedHackathon(
        source_name="MLH",
        source_url="https://mlh.io/winter-hack",
        title="AI Hackathon Spring",
        slug="ai-hackathon-spring",
    )
    res = dedup.find_duplicate(incoming, session)
    # Ambiguous match is flagged but NOT marked as duplicate
    assert res.is_duplicate is False
    assert res.is_ambiguous is True


# ─────────────────────────────────────────────────────────────
# 6. Database Persistence Tests
# ─────────────────────────────────────────────────────────────

def test_persistence_creates_and_links_source(session):
    persister = IngestionPersister()
    source = persister.get_or_create_source(session, "Devpost", "https://devpost.com")

    item = NormalizedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/events/persist-test",
        external_id="dp-777",
        title="Persistence Test Hackathon",
        slug="persistence-test-hackathon",
        description="Testing persistence service.",
    )
    from hackathon_tracker.ingestion.models import DeduplicationResult
    dedup = DeduplicationResult(is_duplicate=False)

    hackathon, is_new = persister.persist(session, item, dedup, source)
    assert is_new is True
    assert hackathon.id is not None

    # Verify HackathonSource row exists
    hs = session.query(HackathonSource).filter_by(hackathon_id=hackathon.id, source_id=source.id).first()
    assert hs is not None
    assert hs.external_id == "dp-777"


def test_persistence_enriches_duplicate_without_overwriting(session):
    persister = IngestionPersister()
    source1 = persister.get_or_create_source(session, "SourceA")
    source2 = persister.get_or_create_source(session, "SourceB")

    # Insert original hackathon
    item1 = NormalizedHackathon(
        source_name="SourceA",
        source_url="https://source-a.com/h",
        title="Enrichment Hackathon",
        slug="enrichment-hackathon",
        description="Original description",
        country=None,  # missing country
    )
    from hackathon_tracker.ingestion.models import DeduplicationResult
    h, _ = persister.persist(session, item1, DeduplicationResult(is_duplicate=False), source1)

    # Secondary source provides country
    item2 = NormalizedHackathon(
        source_name="SourceB",
        source_url="https://source-b.com/h",
        title="Enrichment Hackathon",
        slug="enrichment-hackathon",
        description=None,  # does not overwrite original description
        country="Japan",
    )
    dedup_hit = DeduplicationResult(is_duplicate=True, existing_hackathon_id=h.id)
    updated_h, is_new = persister.persist(session, item2, dedup_hit, source2)

    assert is_new is False
    assert updated_h.description == "Original description"  # preserved
    assert updated_h.country == "Japan"  # enriched!

    # Both sources now linked
    links = session.query(HackathonSource).filter_by(hackathon_id=h.id).all()
    assert len(links) == 2


# ─────────────────────────────────────────────────────────────
# 7. Ingestion Orchestrator End-to-End Tests
# ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_orchestrator_pipeline_execution(session):
    connector = MockConnector()
    orchestrator = IngestionOrchestrator()

    summary = await orchestrator.run(connector, session)

    assert summary.status == "completed"
    assert summary.records_fetched == 4
    assert summary.records_extracted == 4
    # 3 valid/partial, 1 rejected (empty title)
    assert summary.records_rejected == 1
    assert summary.records_validated == 3
    # 2 created, 1 duplicate
    assert summary.records_created == 2
    assert summary.records_updated == 1
    assert summary.records_duplicate == 1

    # IngestionRun record verified
    run_record = session.query(IngestionRun).filter_by(id=summary.run_id).first()
    assert run_record is not None
    assert run_record.status == "completed"
    assert run_record.events_fetched == 4
    assert run_record.events_created == 2


@pytest.mark.asyncio
async def test_orchestrator_handles_connector_failure(session):
    class FailingConnector(MockConnector):
        async def fetch(self, limit=None):
            raise ConnectionError("Upstream API server exploded")

    connector = FailingConnector(name="FlakyPlatform")
    orchestrator = IngestionOrchestrator()

    summary = await orchestrator.run(connector, session)
    assert summary.status == "failed"
    assert "Upstream API server exploded" in summary.errors[0]

    run_record = session.query(IngestionRun).filter_by(id=summary.run_id).first()
    assert run_record.status == "failed"
    assert "Upstream API server exploded" in run_record.error_message
