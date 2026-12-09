"""Mock connector implementation for testing and pipeline verification."""

from __future__ import annotations

from typing import List, Optional

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon


class MockConnector(BaseConnector):
    """Test connector providing canned or programmatic raw hackathon events."""

    def __init__(
        self,
        name: str = "MockPlatform",
        base_url: str = "https://mock.hackathons.local",
        preset_events: Optional[List[RawHackathon]] = None,
    ):
        super().__init__(
            name=name,
            base_url=base_url,
            connector_type=ConnectorType.API,
        )
        self.preset_events = preset_events if preset_events is not None else self._default_sample_events()

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Return preset events up to the optional limit."""
        if limit is not None:
            return self.preset_events[:limit]
        return list(self.preset_events)

    def _default_sample_events(self) -> List[RawHackathon]:
        """Generate a variety of realistic test cases (complete, partial, duplicate candidate)."""
        return [
            # 1. Full, high-quality event
            RawHackathon(
                source_name=self.name,
                source_url=f"{self.base_url}/events/global-ai-summit-2026",
                external_id="mock-101",
                raw_title="Global AI Hackathon 2026",
                raw_description="Build production-ready LLM agents and multi-agent workflows.",
                raw_organizer="OpenAI & Anthropic",
                raw_registration_url=f"{self.base_url}/events/global-ai-summit-2026/register",
                raw_event_url=f"{self.base_url}/events/global-ai-summit-2026",
                raw_dates={
                    "start": "2026-10-15T09:00:00Z",
                    "end": "2026-10-17T18:00:00Z",
                    "deadline": "2026-10-10T23:59:00Z",
                },
                raw_location={"city": "San Francisco", "country": "USA", "mode": "hybrid"},
                raw_eligibility={"min_team": 2, "max_team": 4, "text": "Open to all software developers"},
                raw_prizes={"pool": "$50,000", "description": "Cash and cloud credits"},
                raw_tags=["AI", "Agents", "Python"],
                raw_payload={"internal_score": 98},
            ),
            # 2. Partially complete event (missing prize and organizer, but valid)
            RawHackathon(
                source_name=self.name,
                source_url=f"{self.base_url}/events/climate-code-jam",
                external_id="mock-102",
                raw_title="Climate Tech Hack 2026",
                raw_description="Hacking on renewable energy and climate solutions.",
                raw_dates={"deadline": "2026-11-01"},
                raw_location="online",
                raw_tags=["Climate", "GreenTech"],
            ),
            # 3. Candidate duplicate of #1 with slightly different title
            RawHackathon(
                source_name="SecondaryMockSource",
                source_url="https://secondary.local/global-ai-hackathon",
                external_id="sec-555",
                raw_title="Global AI Hackathon 2026 (Official)",
                raw_registration_url=f"{self.base_url}/events/global-ai-summit-2026/register",
                raw_organizer="OpenAI & Anthropic",
            ),
            # 4. Invalid event (missing title)
            RawHackathon(
                source_name=self.name,
                source_url=f"{self.base_url}/events/broken",
                raw_title="",
            ),
        ]
