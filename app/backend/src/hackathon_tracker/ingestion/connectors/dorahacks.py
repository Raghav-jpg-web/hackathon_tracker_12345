"""DoraHacks connector.

Fetches public hackathons and grant programs from DoraHacks API.
Extracts title, dates, bounties, and organizers.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
import httpx

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)


class DoraHacksConnector(BaseConnector):
    """Connector for DoraHacks public hackathons API."""

    DEFAULT_API_URL = "https://dorahacks.io/api/hackathons"

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
    ):
        super().__init__(
            name="DoraHacks",
            base_url=base_url or self.DEFAULT_API_URL,
            connector_type=ConnectorType.API,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch hackathons from DoraHacks API."""
        try:
            response = await self.fetch_url_with_retry(self.base_url)
            data = response.json()
        except httpx.HTTPError as err:
            logger.error("Failed to fetch DoraHacks hackathons from %s: %s", self.base_url, err)
            raise

        return self.parse_json(data, limit=limit)

    def parse_json(self, data: Any, limit: Optional[int] = None) -> List[RawHackathon]:
        """Parse JSON response from DoraHacks into RawHackathon objects."""
        items: List[RawHackathon] = []

        hackathons: List[Dict[str, Any]] = []
        if isinstance(data, list):
            hackathons = data
        elif isinstance(data, dict):
            if "data" in data and isinstance(data["data"], dict):
                hackathons = data["data"].get("list") or data["data"].get("items") or []
            elif "data" in data and isinstance(data["data"], list):
                hackathons = data["data"]
            else:
                hackathons = data.get("items") or data.get("hackathons") or []

        for h in hackathons:
            if not isinstance(h, dict):
                continue
            if limit and len(items) >= limit:
                break

            title = h.get("name") or h.get("title")
            if not title:
                continue

            external_id = str(h.get("id") or h.get("slug") or "")
            event_url = h.get("url") or f"https://dorahacks.io/hackathon/{external_id}" if external_id else self.base_url
            description = h.get("description") or h.get("summary") or h.get("tagline")
            organizer = h.get("organizer") or h.get("host") or "DoraHacks"

            # Dates & Multi-Stage Rounds
            reg_start = h.get("registration_start") or h.get("reg_starts_at")
            reg_end = h.get("registration_end") or h.get("reg_ends_at")
            sub_start = h.get("submission_start") or h.get("submissions_open_at")
            sub_end = h.get("submission_end") or h.get("submissions_close_at")
            start_date = h.get("start_time") or h.get("starts_at") or h.get("start_date")
            end_date = h.get("end_time") or h.get("ends_at") or h.get("end_date")
            deadline_val = reg_end or sub_end or end_date

            raw_stages: List[Dict[str, Any]] = []
            if reg_start or reg_end:
                raw_stages.append(
                    {
                        "stage_type": "registration",
                        "name": "Registration",
                        "stage_order": 1,
                        "is_deadline": bool(reg_end),
                        "starts_at": str(reg_start) if reg_start else None,
                        "ends_at": str(reg_end) if reg_end else None,
                        "raw_date_string": str(reg_end or reg_start),
                    }
                )
            if sub_start or sub_end:
                raw_stages.append(
                    {
                        "stage_type": "final_submission",
                        "name": "Project Submission",
                        "stage_order": len(raw_stages) + 1,
                        "is_deadline": bool(sub_end),
                        "starts_at": str(sub_start) if sub_start else None,
                        "ends_at": str(sub_end) if sub_end else None,
                        "raw_date_string": str(sub_end or sub_start),
                    }
                )
            milestones = h.get("milestones") or h.get("stages")
            if isinstance(milestones, list):
                for idx, st in enumerate(milestones):
                    if not isinstance(st, dict):
                        continue
                    st_start = st.get("start_time") or st.get("starts_at") or st.get("start_date")
                    st_end = st.get("end_time") or st.get("ends_at") or st.get("end_date") or st.get("deadline")
                    raw_stages.append(
                        {
                            "stage_type": st.get("stage_type") or st.get("type"),
                            "name": st.get("name") or st.get("title") or f"Milestone {idx + 1}",
                            "stage_order": st.get("stage_order") if isinstance(st.get("stage_order"), int) else (len(raw_stages) + 1),
                            "is_deadline": bool(st.get("is_deadline", bool(st_end and not st_start))),
                            "starts_at": str(st_start) if st_start else None,
                            "ends_at": str(st_end) if st_end else None,
                            "raw_date_string": str(st_end or st_start) if (st_end or st_start) else None,
                        }
                    )
            if start_date or end_date:
                raw_stages.append(
                    {
                        "stage_type": "other",
                        "name": "Hackathon Event",
                        "stage_order": len(raw_stages) + 1,
                        "is_deadline": bool(end_date) and not bool(reg_end or sub_end),
                        "starts_at": str(start_date) if start_date else None,
                        "ends_at": str(end_date) if end_date else None,
                        "raw_date_string": str(start_date or end_date),
                    }
                )

            # Prizes / Reward
            prize = h.get("reward") or h.get("prize_pool") or h.get("bounty")

            raw = RawHackathon(
                source_name=self.name,
                source_url=self.base_url,
                external_id=external_id or None,
                raw_title=title,
                raw_description=description,
                raw_organizer=organizer,
                raw_event_url=event_url,
                raw_registration_url=event_url,
                raw_dates={
                    "start_date": str(start_date) if start_date else None,
                    "end_date": str(end_date) if end_date else None,
                    "deadline": str(deadline_val) if deadline_val else None,
                    "registration_opens_at": str(reg_start) if reg_start else None,
                },
                raw_stages=raw_stages,
                raw_location={"mode": "online"},
                raw_prizes={"pool": str(prize)} if prize else None,
                raw_tags=h.get("tags") or ["dorahacks", "web3", "open-source"],
                metadata={
                    "status": h.get("status"),
                },
                raw_payload=h,
            )
            items.append(raw)

        return items
