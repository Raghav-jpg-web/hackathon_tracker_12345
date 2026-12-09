"""Devfolio connector.

Interacts with Devfolio hackathon listing endpoint (https://api.devfolio.co/api/hackathons).
Defensively handles Cloudflare bot protection and rate limits.
Extracts title, dates, mode, organizer, and slug.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
import httpx

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)


class DevfolioConnector(BaseConnector):
    """Connector for Devfolio hackathons.
    
    Note: Devfolio endpoints may enforce Cloudflare bot protection or TLS fingerprinting.
    This connector defensively handles 403/Forbidden without failing unhandled.
    """

    DEFAULT_API_URL = "https://api.devfolio.co/api/hackathons"

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
    ):
        super().__init__(
            name="Devfolio",
            base_url=base_url or self.DEFAULT_API_URL,
            connector_type=ConnectorType.API,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch hackathons from Devfolio.
        
        Honors platform terms and access restrictions:
        If Cloudflare bot protection returns 403, logs structured failure and halts
        without evasion or infinite retries.
        """
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://devfolio.co",
            "Referer": "https://devfolio.co/hackathons",
        }
        try:
            response = await self.fetch_url_with_retry(self.base_url, headers=headers)
            data = response.json()
        except httpx.HTTPStatusError as err:
            if err.response.status_code == 403:
                logger.warning(
                    "[Devfolio] HTTP 403 Forbidden: Endpoint is guarded by Cloudflare WAF. "
                    "Automated collection is restricted by platform policy. Halting collection gracefully."
                )
                raise PermissionError("Devfolio endpoint restricted by Cloudflare WAF / platform policy.") from err
            if err.response.status_code == 429:
                logger.warning("[Devfolio] HTTP 429 Rate limited. Halting collection.")
                raise
            logger.error("HTTP error fetching Devfolio: %s", err)
            raise
        except httpx.HTTPError as err:
            logger.error("Network error fetching Devfolio: %s", err)
            raise

        return self.parse_json(data, limit=limit)

    def parse_json(self, data: Any, limit: Optional[int] = None) -> List[RawHackathon]:
        """Parse JSON response from Devfolio into RawHackathon objects."""
        items: List[RawHackathon] = []

        hackathons: List[Dict[str, Any]] = []
        if isinstance(data, list):
            hackathons = data
        elif isinstance(data, dict):
            hackathons = (
                data.get("result")
                or data.get("hackathons")
                or data.get("data")
                or []
            )

        for h in hackathons:
            if not isinstance(h, dict):
                continue
            if limit and len(items) >= limit:
                break

            title = h.get("name") or h.get("title")
            if not title:
                continue

            slug = h.get("slug")
            external_id = str(slug or h.get("uuid") or h.get("id") or "")
            event_url = f"https://{slug}.devfolio.co" if slug else self.base_url
            description = h.get("tagline") or h.get("description")
            organizer = "Devfolio Community"

            # Dates & Multi-Stage Rounds
            reg_starts_at = h.get("reg_starts_at") or h.get("registration_starts_at")
            reg_ends_at = h.get("reg_ends_at") or h.get("registration_ends_at")
            submissions_open_at = h.get("submissions_open_at") or h.get("submission_starts_at")
            submissions_close_at = h.get("submissions_close_at") or h.get("submission_ends_at")
            starts_at = h.get("starts_at") or h.get("start_date")
            ends_at = h.get("ends_at") or h.get("end_date")
            reg_closes = reg_ends_at or submissions_close_at or ends_at

            # Location / Mode
            is_online = h.get("is_online", False)
            location_desc = h.get("location")
            mode = "online" if is_online else "offline"

            raw_stages: List[Dict[str, Any]] = []
            if reg_starts_at or reg_ends_at:
                raw_stages.append(
                    {
                        "stage_type": "registration",
                        "name": "Registration",
                        "stage_order": 1,
                        "is_deadline": bool(reg_ends_at),
                        "starts_at": str(reg_starts_at) if reg_starts_at else None,
                        "ends_at": str(reg_ends_at) if reg_ends_at else None,
                        "raw_date_string": str(reg_ends_at or reg_starts_at),
                    }
                )
            if submissions_open_at or submissions_close_at:
                raw_stages.append(
                    {
                        "stage_type": "final_submission",
                        "name": "Project Submission",
                        "stage_order": 2,
                        "is_deadline": bool(submissions_close_at),
                        "starts_at": str(submissions_open_at) if submissions_open_at else None,
                        "ends_at": str(submissions_close_at) if submissions_close_at else None,
                        "raw_date_string": str(submissions_close_at or submissions_open_at),
                    }
                )
            if starts_at or ends_at:
                raw_stages.append(
                    {
                        "stage_type": "other" if is_online else "physical_finale",
                        "name": "Hackathon Event",
                        "stage_order": 3,
                        "is_deadline": False,
                        "starts_at": str(starts_at) if starts_at else None,
                        "ends_at": str(ends_at) if ends_at else None,
                        "raw_date_string": str(starts_at or ends_at),
                    }
                )
            extra_stages = h.get("stages") or h.get("schedule")
            if isinstance(extra_stages, list):
                for idx, st in enumerate(extra_stages):
                    if not isinstance(st, dict):
                        continue
                    st_start = st.get("starts_at") or st.get("start_date") or st.get("start_time")
                    st_end = st.get("ends_at") or st.get("end_date") or st.get("end_time") or st.get("deadline")
                    raw_stages.append(
                        {
                            "stage_type": st.get("stage_type") or st.get("type"),
                            "name": st.get("name") or st.get("title") or f"Stage {idx + 1}",
                            "stage_order": st.get("stage_order") if isinstance(st.get("stage_order"), int) else (len(raw_stages) + 1),
                            "is_deadline": bool(st.get("is_deadline", bool(st_end and not st_start))),
                            "starts_at": str(st_start) if st_start else None,
                            "ends_at": str(st_end) if st_end else None,
                            "raw_date_string": str(st_end or st_start) if (st_end or st_start) else None,
                            "source_timezone": st.get("timezone") or st.get("time_zone"),
                        }
                    )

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
                    "start_date": str(starts_at) if starts_at else None,
                    "end_date": str(ends_at) if ends_at else None,
                    "deadline": str(reg_closes) if reg_closes else None,
                    "registration_opens_at": str(reg_starts_at) if reg_starts_at else None,
                },
                raw_stages=raw_stages,
                raw_location={
                    "mode": mode,
                    "city": str(location_desc) if location_desc and not is_online else None,
                },
                raw_tags=h.get("themes") or ["devfolio", "hackathon"],
                metadata={
                    "slug": slug,
                    "is_online": is_online,
                },
                raw_payload=h,
            )
            items.append(raw)

        return items
