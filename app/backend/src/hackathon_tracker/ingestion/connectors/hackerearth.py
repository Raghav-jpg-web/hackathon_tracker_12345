"""HackerEarth connector.

Fetches public hackathons and coding challenges from HackerEarth API.
Extracts title, dates, registration deadlines, company, and prizes.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
import httpx

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)


class HackerEarthConnector(BaseConnector):
    """Connector for HackerEarth public challenges API with multi-page pagination."""

    DEFAULT_API_URL = "https://www.hackerearth.com/challenges/api/v1/challenges/"

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
        max_pages: int = 5,
    ):
        super().__init__(
            name="HackerEarth",
            base_url=base_url or self.DEFAULT_API_URL,
            connector_type=ConnectorType.API,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        self.max_pages = max_pages

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch challenges from HackerEarth API with pagination and deduplication across pages."""
        all_items: List[RawHackathon] = []
        seen_ids: set[str] = set()
        page = 1
        target_limit = limit or 50

        while len(all_items) < target_limit and page <= self.max_pages:
            params = {"page": page}
            try:
                response = await self.fetch_url_with_retry(self.base_url, params=params)
                data = response.json()
            except httpx.HTTPError as err:
                if page == 1:
                    logger.error("Failed to fetch HackerEarth initial page: %s", err)
                    raise
                if (
                    isinstance(err, httpx.HTTPStatusError)
                    and err.response is not None
                    and err.response.status_code == 404
                ):
                    # HTTP 404 on page 2+ indicates end of pagination
                    logger.info("Reached end of HackerEarth pagination at page %d: %s", page, err)
                    break
                logger.warning("HackerEarth pagination failed at page %d: %s", page, err)
                raise

            page_items = self.parse_json(data, limit=target_limit - len(all_items), seen_ids=seen_ids)
            if not page_items:
                # No more items returned on this page
                break

            all_items.extend(page_items)
            page += 1

        logger.info("HackerEarth collected %d challenges across %d page(s)", len(all_items), page - 1)
        return all_items

    def parse_json(
        self,
        data: Any,
        limit: Optional[int] = None,
        seen_ids: Optional[set[str]] = None,
    ) -> List[RawHackathon]:
        """Parse JSON response from HackerEarth into RawHackathon objects."""
        items: List[RawHackathon] = []
        seen = seen_ids if seen_ids is not None else set()

        challenges: List[Dict[str, Any]] = []
        if isinstance(data, list):
            challenges = data
        elif isinstance(data, dict):
            challenges = data.get("response") or data.get("challenges") or data.get("data") or []

        for ch in challenges:
            if not isinstance(ch, dict):
                continue
            if limit and len(items) >= limit:
                break

            title = ch.get("title") or ch.get("name")
            if not title:
                continue

            external_id = str(ch.get("id") or ch.get("challenge_id") or ch.get("slug") or "").strip()
            if not external_id:
                external_id = title.strip().lower()

            # Prevent duplicate collection across paginated requests
            if external_id in seen:
                continue
            seen.add(external_id)

            event_url = ch.get("url") or ch.get("challenge_url") or ch.get("subscribe_url") or self.base_url
            if event_url.startswith("/"):
                event_url = f"https://www.hackerearth.com{event_url}"

            organizer = ch.get("company") or ch.get("company_name") or "HackerEarth"
            description = ch.get("description") or ch.get("tagline") or f"Coding challenge: {title}"

            # Dates & Timezones
            start_date = ch.get("start_utc_tz") or ch.get("start_date") or ch.get("start_timestamp")
            end_date = ch.get("end_utc_tz") or ch.get("end_date") or ch.get("end_timestamp")
            reg_start = ch.get("registration_start_time") or ch.get("reg_start_date")
            reg_end = ch.get("registration_end_time") or ch.get("reg_end_date")
            tz = ch.get("time_zone") or ch.get("timezone") or (
                "UTC" if (ch.get("start_utc_tz") or ch.get("end_utc_tz")) else None
            )

            # Location / Mode
            is_online = ch.get("is_online", True)
            mode = "online" if is_online else "offline"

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
                        "source_timezone": tz,
                    }
                )
            if start_date or end_date:
                raw_stages.append(
                    {
                        "stage_type": "other" if is_online else "physical_finale",
                        "name": "Challenge Window",
                        "stage_order": len(raw_stages) + 1,
                        "is_deadline": bool(end_date) and not bool(reg_end),
                        "starts_at": str(start_date) if start_date else None,
                        "ends_at": str(end_date) if end_date else None,
                        "raw_date_string": str(end_date or start_date),
                        "source_timezone": tz,
                    }
                )

            # Prizes extraction
            prize_pool_str: Optional[str] = None
            raw_prizes_field = ch.get("prizes") or ch.get("prize_money") or ch.get("prize")
            if raw_prizes_field:
                prize_pool_str = str(raw_prizes_field).strip()

            # Tags / Skills
            skills = ch.get("skills") or []
            tags = ch.get("tags") or []
            all_tags = [str(t).strip() for t in (skills + tags) if str(t).strip()]
            if "hackerearth" not in all_tags:
                all_tags.append("hackerearth")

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
                    "deadline": str(reg_end or end_date) if (reg_end or end_date) else None,
                    "registration_opens_at": str(reg_start) if reg_start else None,
                    "timezone": tz,
                },
                raw_stages=raw_stages,
                raw_location={"mode": mode},
                raw_prizes={"pool": prize_pool_str} if prize_pool_str else None,
                raw_tags=all_tags,
                metadata={
                    "status": ch.get("status"),
                    "challenge_type": ch.get("challenge_type"),
                    "timezone": tz,
                },
                raw_payload=ch,
            )
            items.append(raw)

        return items
