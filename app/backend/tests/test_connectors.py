"""Tests for platform connectors, timezone verification, and multi-factor deduplication."""

from datetime import datetime, timezone
import pytest
from unittest.mock import AsyncMock, patch
import httpx

from hackathon_tracker.database.models.enums import EventStatus, ParticipationMode, RegistrationStatus
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.ingestion.connectors import (
    DevfolioConnector,
    DevpostConnector,
    DoraHacksConnector,
    HackerEarthConnector,
    MLHConnector,
    UnstopConnector,
)
from hackathon_tracker.ingestion.deduplication.deduplicator import Deduplicator
from hackathon_tracker.ingestion.extractors.base import BaseExtractor
from hackathon_tracker.ingestion.models import RawHackathon, NormalizedHackathon
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer


# ─────────────────────────────────────────────────────────────
# 1. MLH Connector Tests
# ─────────────────────────────────────────────────────────────

SAMPLE_MLH_HTML = """
<html>
<body>
  <div class="event-wrapper">
    <a class="event-link" href="https://mlh.io/events/hack-princeton-2026">
      <h3 class="event-name">HackPrinceton 2026</h3>
    </a>
    <p class="event-date">Nov 6th - 8th</p>
    <div class="event-location">Princeton, NJ</div>
  </div>
  <div class="event-wrapper">
    <a class="event-link" href="/events/global-hack-week">
      <h3 class="event-name">Global Hack Week</h3>
    </a>
    <p class="event-date">Dec 1st - 7th</p>
    <div class="event-location">Digital</div>
    <div class="event-hybrid-notes">Digital Only</div>
  </div>
</body>
</html>
"""


def test_mlh_connector_parse_html():
    connector = MLHConnector()
    items = connector.parse_html(SAMPLE_MLH_HTML)
    assert len(items) == 2

    # First event (In-person)
    assert items[0].raw_title == "HackPrinceton 2026"
    assert items[0].external_id == "hack-princeton-2026"
    assert items[0].raw_event_url == "https://mlh.io/events/hack-princeton-2026"
    assert items[0].raw_location["city"] == "Princeton"
    assert items[0].raw_location["country"] == "NJ"
    assert items[0].raw_location["mode"] == "offline"

    # Second event (Online)
    assert items[1].raw_title == "Global Hack Week"
    assert items[1].external_id == "global-hack-week"
    assert items[1].raw_event_url == "https://mlh.io/events/global-hack-week"
    assert items[1].raw_location["mode"] == "online"


def test_mlh_connector_limit_and_empty():
    connector = MLHConnector()
    assert len(connector.parse_html(SAMPLE_MLH_HTML, limit=1)) == 1
    assert connector.parse_html("<html><body><div>No events</div></body></html>") == []


@pytest.mark.asyncio
async def test_mlh_connector_fetch_with_mock():
    connector = MLHConnector()
    mock_resp = httpx.Response(200, text=SAMPLE_MLH_HTML, request=httpx.Request("GET", connector.base_url))
    with patch.object(connector, "fetch_url_with_retry", AsyncMock(return_value=mock_resp)):
        items = await connector.fetch()
        assert len(items) == 2


# ─────────────────────────────────────────────────────────────
# 2. Devpost Connector Tests
# ─────────────────────────────────────────────────────────────

SAMPLE_DEVPOST_HTML = """
<html>
<body>
  <div class="hackathon-tile">
    <a class="clearfix" href="https://gemini-sprint.devpost.com/">
      <div class="main-content">
        <h3>Google Gemini Developer Sprint</h3>
        <span class="submission-period">About 1 month left</span>
        <span class="prize-amount">$100,000</span>
        <span class="info-with-icon">Online</span>
        <span class="theme-label">AI/ML</span>
        <span class="theme-label">Productivity</span>
      </div>
    </a>
  </div>
</body>
</html>
"""


def test_devpost_connector_parse_html():
    connector = DevpostConnector()
    items = connector.parse_html(SAMPLE_DEVPOST_HTML)
    assert len(items) == 1
    item = items[0]
    assert item.raw_title == "Google Gemini Developer Sprint"
    assert item.external_id == "gemini-sprint"
    assert item.raw_event_url == "https://gemini-sprint.devpost.com/"
    assert item.raw_prizes["pool"] == "$100,000"
    assert item.raw_location["mode"] == "online"
    assert "AI/ML" in item.raw_tags


def test_devpost_connector_empty():
    connector = DevpostConnector()
    assert connector.parse_html("<html><body>Empty</body></html>") == []


# ─────────────────────────────────────────────────────────────
# 3. HackerEarth Connector Tests
# ─────────────────────────────────────────────────────────────

SAMPLE_HACKEREARTH_JSON = {
    "response": [
        {
            "id": "ai-agents-challenge-2026",
            "title": "Autonomous Agents Challenge 2026",
            "description": "Build next-generation multi-agent systems.",
            "url": "https://www.hackerearth.com/challenges/hackathon/autonomous-agents-2026/",
            "company": "Anthropic Community",
            "start_utc_tz": "2026-06-01T00:00:00Z",
            "end_utc_tz": "2026-06-20T23:59:59Z",
            "time_zone": "UTC",
            "is_online": True,
            "tags": ["AI", "Agents"],
        }
    ]
}


def test_hackerearth_connector_parse_json():
    connector = HackerEarthConnector()
    items = connector.parse_json(SAMPLE_HACKEREARTH_JSON)
    assert len(items) == 1
    item = items[0]
    assert item.raw_title == "Autonomous Agents Challenge 2026"
    assert item.external_id == "ai-agents-challenge-2026"
    assert item.raw_organizer == "Anthropic Community"
    assert item.raw_dates["start_date"] == "2026-06-01T00:00:00Z"
    assert item.raw_dates["timezone"] == "UTC"
    assert item.raw_location["mode"] == "online"


def test_hackerearth_connector_empty():
    connector = HackerEarthConnector()
    assert connector.parse_json({}) == []
    assert connector.parse_json([]) == []


# ─────────────────────────────────────────────────────────────
# 4. DoraHacks Connector Tests
# ─────────────────────────────────────────────────────────────

SAMPLE_DORAHACKS_JSON = {
    "data": {
        "list": [
            {
                "id": "dorahacks-web3-grant",
                "name": "Decentralized AI Hackathon",
                "summary": "Hack for trustless autonomous computation",
                "start_time": "2026-07-01T00:00:00Z",
                "end_time": "2026-07-15T23:59:59Z",
                "reward": "$80,000",
                "organizer": "DoraHacks Foundation",
                "tags": ["web3", "ai"],
            }
        ]
    }
}


def test_dorahacks_connector_parse_json():
    connector = DoraHacksConnector()
    items = connector.parse_json(SAMPLE_DORAHACKS_JSON)
    assert len(items) == 1
    item = items[0]
    assert item.raw_title == "Decentralized AI Hackathon"
    assert item.external_id == "dorahacks-web3-grant"
    assert item.raw_prizes["pool"] == "$80,000"
    assert item.raw_organizer == "DoraHacks Foundation"


def test_dorahacks_connector_empty():
    connector = DoraHacksConnector()
    assert connector.parse_json({"data": {"list": []}}) == []


# ─────────────────────────────────────────────────────────────
# 5. Devfolio Connector Tests
# ─────────────────────────────────────────────────────────────

SAMPLE_DEVFOLIO_JSON = {
    "result": [
        {
            "name": "HackThisFall 2026",
            "slug": "hackthisfall2026",
            "uuid": "df-uuid-1234",
            "tagline": "Innovate For Good",
            "starts_at": "2026-10-10T09:00:00Z",
            "ends_at": "2026-10-12T17:00:00Z",
            "submissions_close_at": "2026-10-12T16:00:00Z",
            "is_online": False,
            "location": "New Delhi, India",
            "themes": ["open-innovation", "fintech"],
        }
    ]
}


def test_devfolio_connector_parse_json():
    connector = DevfolioConnector()
    items = connector.parse_json(SAMPLE_DEVFOLIO_JSON)
    assert len(items) == 1
    item = items[0]
    assert item.raw_title == "HackThisFall 2026"
    assert item.external_id == "hackthisfall2026"
    assert item.raw_event_url == "https://hackthisfall2026.devfolio.co"
    assert item.raw_location["mode"] == "offline"
    assert item.raw_location["city"] == "New Delhi, India"


# ─────────────────────────────────────────────────────────────
# 6. Unstop Connector Tests
# ─────────────────────────────────────────────────────────────

SAMPLE_UNSTOP_JSON = {
    "data": {
        "data": [
            {
                "id": 998877,
                "title": "National Tech Challenge 2026",
                "seo_url": "competitions/national-tech-challenge-2026",
                "organisation": {"name": "IIT Bombay"},
                "regnRequirements": {
                    "start_regn_dt": "2026-08-01",
                    "end_regn_dt": "2026-08-25",
                },
                "is_online": True,
                "prizes": "INR 2,00,000",
            }
        ]
    }
}


def test_unstop_connector_parse_json():
    connector = UnstopConnector()
    items = connector.parse_json(SAMPLE_UNSTOP_JSON)
    assert len(items) == 1
    item = items[0]
    assert item.raw_title == "National Tech Challenge 2026"
    assert item.external_id == "998877"
    assert item.raw_event_url == "https://unstop.com/competitions/national-tech-challenge-2026"
    assert item.raw_organizer == "IIT Bombay"
    assert item.raw_location["mode"] == "online"


# ─────────────────────────────────────────────────────────────
# 7. Timezone Preservation & Explicit Unknown Flagging Tests
# ─────────────────────────────────────────────────────────────

def test_timezone_preservation_for_naive_dates():
    """Naive dates without timezone info must be flagged with is_timezone_known=False
    and retain the original raw string in original_dates."""
    normalizer = Normalizer()
    raw = RawHackathon(
        source_name="Manual",
        source_url="https://example.com",
        raw_title="Naive Date Hackathon",
        raw_dates={"start": "2026-11-20 18:00:00", "end": "2026-11-22 20:00:00"},
    )
    extracted = BaseExtractor().extract(raw)
    normalized = normalizer.normalize(extracted)

    assert normalized.is_timezone_known is False
    assert normalized.source_timezone is None
    assert normalized.original_dates["start_date_raw"] == "2026-11-20 18:00:00"
    assert normalized.original_dates["end_date_raw"] == "2026-11-22 20:00:00"
    assert normalized.event_starts_at is None  # Stored as NULL because timezone is unknown!


def test_timezone_preservation_for_aware_dates():
    """Dates with explicit timezone offsets or UTC Z must be flagged with is_timezone_known=True."""
    normalizer = Normalizer()
    raw = RawHackathon(
        source_name="Manual",
        source_url="https://example.com",
        raw_title="Timezone Aware Hackathon",
        raw_dates={"start": "2026-11-20T18:00:00Z", "end": "2026-11-22T20:00:00Z"},
    )
    extracted = BaseExtractor().extract(raw)
    normalized = normalizer.normalize(extracted)

    assert normalized.is_timezone_known is True
    assert normalized.event_starts_at is not None


# ─────────────────────────────────────────────────────────────
# 8. Duplicate Detection Multi-Factor Logic Tests
# ─────────────────────────────────────────────────────────────

def test_deduplicator_prevents_merging_different_editions_by_date(session):
    """Events with identical or near-identical titles differing by > 30 days must NEVER merge."""
    existing = Hackathon(
        title="HackMIT 2025",
        slug="hackmit-2025",
        organizer="MIT Tech Club",
        event_starts_at=datetime(2025, 9, 15, 10, 0, tzinfo=timezone.utc),
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        participation_mode=ParticipationMode.OFFLINE,
    )
    session.add(existing)
    session.commit()

    dedup = Deduplicator()
    incoming = NormalizedHackathon(
        source_name="MLH",
        source_url="https://mlh.io/hackmit-2026",
        title="HackMIT 2026",
        slug="hackmit-2026",
        organizer="MIT Tech Club",
        event_starts_at=datetime(2026, 9, 15, 10, 0, tzinfo=timezone.utc),
    )
    res = dedup.find_duplicate(incoming, session)
    # Must NOT merge because start dates differ by ~365 days (> 30 days)
    assert res.is_duplicate is False


def test_deduplicator_prevents_merging_conflicting_organizers(session):
    """Events with similar titles but totally different organizers must NOT auto-merge."""
    existing = Hackathon(
        title="National FinTech Challenge",
        slug="national-fintech-challenge",
        organizer="Bank of America",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        participation_mode=ParticipationMode.ONLINE,
    )
    session.add(existing)
    session.commit()

    dedup = Deduplicator()
    incoming = NormalizedHackathon(
        source_name="Devpost",
        source_url="https://devpost.com/fintech-challenge",
        title="National FinTech Challenge",
        slug="national-fintech-challenge-barclays",
        organizer="Barclays Capital",
    )
    res = dedup.find_duplicate(incoming, session)
    # Must NOT auto-merge because organizers conflict
    assert res.is_duplicate is False
