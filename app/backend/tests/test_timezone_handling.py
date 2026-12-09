"""Focused test suite for timezone correctness, NULL storage of unknown timezones,
raw date preservation, and preventing unverified UTC calculations.
"""

from datetime import datetime, timedelta, timezone
import pytest

from hackathon_tracker.database.models.enums import (
    ConnectorType,
    EventStatus,
    ParticipationMode,
    RegistrationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.source import Source
from hackathon_tracker.ingestion.extractors.base import BaseExtractor
from hackathon_tracker.ingestion.models import DeduplicationResult, ExtractedHackathon, RawHackathon, NormalizedHackathon
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer
from hackathon_tracker.ingestion.persistence import IngestionPersister


# ─────────────────────────────────────────────────────────────
# 1. Known UTC Timestamps (with 'Z' suffix)
# ─────────────────────────────────────────────────────────────

def test_known_utc_timestamps():
    """Dates with explicit 'Z' UTC indicator must convert to UTC and set is_timezone_known=True."""
    normalizer = Normalizer()
    extracted = ExtractedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/utc-hack",
        title="UTC Hackathon",
        registration_deadline_str="2026-12-31T23:59:59Z",
        start_date_str="2027-01-05T10:00:00Z",
    )
    normalized = normalizer.normalize(extracted)

    assert normalized.is_timezone_known is True
    assert normalized.registration_deadline is not None
    assert normalized.registration_deadline == datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    assert normalized.event_starts_at == datetime(2027, 1, 5, 10, 0, 0, tzinfo=timezone.utc)


# ─────────────────────────────────────────────────────────────
# 2. Explicit Timezone Offsets (e.g. +05:30, -04:00)
# ─────────────────────────────────────────────────────────────

def test_explicit_timezone_offsets():
    """Dates containing explicit numeric offsets must convert accurately to UTC."""
    normalizer = Normalizer()
    # 14:30:00 at UTC+05:30 is 09:00:00 UTC
    extracted = ExtractedHackathon(
        source_name="Unstop",
        source_url="https://unstop.com/ist-hack",
        title="India Tech Hackathon",
        registration_deadline_str="2026-10-15T14:30:00+05:30",
    )
    normalized = normalizer.normalize(extracted)

    assert normalized.is_timezone_known is True
    assert normalized.registration_deadline is not None
    assert normalized.registration_deadline == datetime(2026, 10, 15, 9, 0, 0, tzinfo=timezone.utc)
    assert normalized.original_dates["registration_deadline_raw"] == "2026-10-15T14:30:00+05:30"


# ─────────────────────────────────────────────────────────────
# 3. Timezone Supplied by Source Metadata
# ─────────────────────────────────────────────────────────────

def test_timezone_supplied_by_source_metadata():
    """Dates without in-string offset but with source_timezone (e.g. America/New_York)
    must be localized and converted to UTC."""
    normalizer = Normalizer()
    # 09:00:00 EDT (UTC-4) in October is 13:00:00 UTC
    extracted = ExtractedHackathon(
        source_name="MLH",
        source_url="https://mlh.io/events/ny-hack",
        title="New York Hackathon",
        start_date_str="2026-10-15 09:00:00",
        source_timezone="America/New_York",
    )
    normalized = normalizer.normalize(extracted)

    assert normalized.is_timezone_known is True
    assert normalized.source_timezone == "America/New_York"
    assert normalized.event_starts_at is not None
    assert normalized.event_starts_at == datetime(2026, 10, 15, 13, 0, 0, tzinfo=timezone.utc)
    assert normalized.original_dates["start_date_raw"] == "2026-10-15 09:00:00"


# ─────────────────────────────────────────────────────────────
# 4. Dates Without Timezone Information
# ─────────────────────────────────────────────────────────────

def test_dates_without_timezone_information():
    """Dates with no timezone info must NOT have a fabricated UTC timezone attached,
    must NOT be treated as authoritative UTC instants, and must store UTC timestamps as NULL."""
    normalizer = Normalizer()
    extracted = ExtractedHackathon(
        source_name="Manual",
        source_url="https://example.com/naive",
        title="Naive Local Hackathon",
        registration_deadline_str="2026-11-20 18:00:00",
        start_date_str="2026-11-22 10:00:00",
        end_date_str="2026-11-24 17:00:00",
        source_timezone=None,
    )
    normalized = normalizer.normalize(extracted)

    # 1. Must remain explicitly unknown
    assert normalized.is_timezone_known is False
    assert normalized.source_timezone is None

    # 2. UTC fields MUST be None (NULL in database) to prevent fake UTC timestamps
    assert normalized.registration_deadline is None
    assert normalized.event_starts_at is None
    assert normalized.event_ends_at is None

    # 3. Original raw date strings MUST be preserved verbatim
    assert normalized.original_dates["registration_deadline_raw"] == "2026-11-20 18:00:00"
    assert normalized.original_dates["start_date_raw"] == "2026-11-22 10:00:00"
    assert normalized.original_dates["end_date_raw"] == "2026-11-24 17:00:00"


# ─────────────────────────────────────────────────────────────
# 5. Database Persistence and Retrieval of Unknown-Timezone Dates
# ─────────────────────────────────────────────────────────────

def test_persistence_and_retrieval_of_unknown_timezone_dates(session):
    """Verify that an unknown-timezone hackathon is persisted with NULL UTC fields,
    is_timezone_known=False, and preserved raw_dates."""
    source = Source(
        name="Local Source",
        slug="local-source",
        base_url="https://local.test",
        connector_type=ConnectorType.API,
        is_active=True,
    )
    session.add(source)
    session.commit()

    normalizer = Normalizer()
    extracted = ExtractedHackathon(
        source_name="Local Source",
        source_url="https://local.test/event-1",
        title="Bangalore Local Hackathon",
        registration_deadline_str="2026-12-01 23:59:00",
        start_date_str="2026-12-05 09:00:00",
    )
    normalized = normalizer.normalize(extracted)

    persister = IngestionPersister()
    dedup = DeduplicationResult(is_duplicate=False)
    hackathon, is_new = persister.persist(session, normalized, dedup, source)
    assert is_new is True

    # Retrieve from DB to verify persistence fidelity
    retrieved = session.query(Hackathon).filter_by(id=hackathon.id).first()
    assert retrieved is not None

    # UTC fields are NULL in the database
    assert retrieved.registration_deadline is None
    assert retrieved.event_starts_at is None
    assert retrieved.is_timezone_known is False
    assert retrieved.timezone is None

    # Raw dates are intact directly on the Hackathon record and HackathonSource
    assert retrieved.raw_dates is not None
    assert retrieved.raw_dates["registration_deadline_raw"] == "2026-12-01 23:59:00"
    assert retrieved.raw_dates["start_date_raw"] == "2026-12-05 09:00:00"

    hs = retrieved.sources[0]
    assert hs.raw_data["original_dates"]["registration_deadline_raw"] == "2026-12-01 23:59:00"
    assert hs.raw_data["is_timezone_known"] is False


# ─────────────────────────────────────────────────────────────
# 6. Ensuring Unknown-Timezone Cannot Trigger Reliable UTC Queries
# ─────────────────────────────────────────────────────────────

def test_unknown_timezone_cannot_trigger_utc_deadline_calculations(session):
    """Ensure that deadline calculation queries (e.g. reminders due in 3 days)
    NEVER match an unknown-timezone event where UTC instant is unverified."""
    source = Source(
        name="Event Source",
        slug="event-source",
        base_url="https://events.test",
        connector_type=ConnectorType.API,
        is_active=True,
    )
    session.add(source)
    session.commit()

    normalizer = Normalizer()
    persister = IngestionPersister()
    now_utc = datetime.now(timezone.utc)

    # Event A: Known UTC deadline 2 days from now
    known_deadline_str = (now_utc + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    extracted_known = ExtractedHackathon(
        source_name="Event Source",
        source_url="https://events.test/known-hack",
        title="Known Deadline Hackathon",
        registration_deadline_str=known_deadline_str,
    )
    norm_known = normalizer.normalize(extracted_known)
    dedup_known = DeduplicationResult(is_duplicate=False)
    hack_known, _ = persister.persist(session, norm_known, dedup_known, source)

    # Event B: Naive date string (e.g. "Tomorrow 18:00") with unknown timezone
    extracted_unknown = ExtractedHackathon(
        source_name="Event Source",
        source_url="https://events.test/unknown-hack",
        title="Unknown Deadline Hackathon",
        registration_deadline_str="2026-12-01 18:00:00",
    )
    norm_unknown = normalizer.normalize(extracted_unknown)
    dedup_unknown = DeduplicationResult(is_duplicate=False)
    hack_unknown, _ = persister.persist(session, norm_unknown, dedup_unknown, source)

    # Query for hackathons with deadline within 3 days from now
    target_cutoff = now_utc + timedelta(days=3)
    matching_hackathons = (
        session.query(Hackathon)
        .filter(
            Hackathon.registration_deadline.isnot(None),
            Hackathon.registration_deadline <= target_cutoff,
            Hackathon.is_timezone_known.is_(True),
        )
        .all()
    )

    matching_ids = [h.id for h in matching_hackathons]
    assert hack_known.id in matching_ids
    assert hack_unknown.id not in matching_ids
    assert hack_unknown.registration_deadline is None
