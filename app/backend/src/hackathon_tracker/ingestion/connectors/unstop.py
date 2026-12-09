"""Unstop connector.

Interacts with Unstop's opportunity search API (https://unstop.com/api/public/opportunity/search-result?opportunity=hackathons).
Defensively handles anti-bot mechanisms and extracts hackathon opportunities.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
import httpx

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)


class UnstopConnector(BaseConnector):
    """Connector for Unstop hackathon opportunities.
    
    Note: Unstop endpoints frequently employ Cloudflare challenge pages or aggressive rate limits.
    This connector parses response payloads when accessible and logs diagnostics on bot challenges.
    """

    DEFAULT_API_URL = "https://unstop.com/api/public/opportunity/search-result"

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
    ):
        super().__init__(
            name="Unstop",
            base_url=base_url or self.DEFAULT_API_URL,
            connector_type=ConnectorType.API,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch hackathons from Unstop API."""
        params = {
            "opportunity": "hackathons",
            "per_page": min(limit or 25, 50),
            "oppstatus": "open",
        }
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://unstop.com",
            "Referer": "https://unstop.com/hackathons",
        }
        try:
            response = await self.fetch_url_with_retry(self.base_url, headers=headers, params=params)
            data = response.json()
        except httpx.HTTPStatusError as err:
            if err.response.status_code == 403:
                logger.warning(
                    "[Unstop] HTTP 403 Forbidden: Endpoint is guarded by Cloudflare challenge / WAF. "
                    "Automated collection is restricted by platform policy. Halting collection gracefully."
                )
                raise PermissionError("Unstop endpoint restricted by Cloudflare WAF / platform policy.") from err
            if err.response.status_code == 429:
                logger.warning("[Unstop] HTTP 429 Rate limited. Halting collection.")
                raise
            logger.error("HTTP error fetching Unstop: %s", err)
            raise
        except httpx.HTTPError as err:
            logger.error("Network error fetching Unstop: %s", err)
            raise

        return self.parse_json(data, limit=limit)

    def parse_json(self, data: Any, limit: Optional[int] = None) -> List[RawHackathon]:
        """Parse JSON response from Unstop into RawHackathon objects."""
        items: List[RawHackathon] = []

        opportunities: List[Dict[str, Any]] = []
        if isinstance(data, list):
            opportunities = data
        elif isinstance(data, dict):
            # Unstop response structure: {"data": {"data": [...]}}
            data_field = data.get("data")
            if isinstance(data_field, dict):
                opportunities = data_field.get("data") or data_field.get("opportunities") or []
            elif isinstance(data_field, list):
                opportunities = data_field
            else:
                opportunities = data.get("opportunities") or []

        for opp in opportunities:
            if not isinstance(opp, dict):
                continue
            if limit and len(items) >= limit:
                break

            title = opp.get("title")
            if not title:
                continue

            external_id = str(opp.get("id") or "")
            public_url = opp.get("seo_url") or opp.get("public_url")
            if public_url and not public_url.startswith("http"):
                public_url = f"https://unstop.com/{public_url.lstrip('/')}"
            event_url = public_url or f"https://unstop.com/hackathons/{external_id}" if external_id else self.base_url

            # Organizer
            org_info = opp.get("organisation") or {}
            organizer = org_info.get("name") if isinstance(org_info, dict) else str(org_info)
            if not organizer:
                organizer = "Unstop Community"

            # Dates & Timezone (never assume IST unless explicitly provided in payload)
            reg_req = opp.get("regnRequirements") or {}
            reg_start = reg_req.get("start_regn_dt") if isinstance(reg_req, dict) else None
            reg_end = reg_req.get("end_regn_dt") if isinstance(reg_req, dict) else None
            opp_start = opp.get("start_date")
            opp_end = opp.get("end_date")

            start_date = opp_start or reg_start
            end_date = opp_end or reg_end
            deadline_date = reg_end or opp_end
            explicit_tz = opp.get("timezone") or opp.get("time_zone")

            # Location / Mode
            job_loc = opp.get("jobLocation") or opp.get("region")
            is_online = opp.get("is_online", True)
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
                        "source_timezone": str(explicit_tz) if explicit_tz else None,
                    }
                )
            opp_stages = opp.get("stages")
            if isinstance(opp_stages, list):
                for idx, st in enumerate(opp_stages):
                    if not isinstance(st, dict):
                        continue
                    st_name = st.get("stage_name") or st.get("name") or st.get("title") or f"Stage {idx + 1}"
                    st_start = st.get("start_date") or st.get("start_dt") or st.get("starts_at")
                    st_end = st.get("end_date") or st.get("end_dt") or st.get("ends_at") or st.get("deadline")
                    st_tz = st.get("timezone") or st.get("time_zone") or explicit_tz
                    st_name_lower = str(st_name).lower()
                    inferred_deadline = any(
                        kw in st_name_lower for kw in ("submission", "deadline", "ppt", "idea", "registration", "prototype")
                    )
                    is_dl = st.get("is_deadline") if isinstance(st.get("is_deadline"), bool) else bool(st_end and inferred_deadline)
                    raw_stages.append(
                        {
                            "stage_type": st.get("stage_type") or st.get("type"),
                            "name": str(st_name),
                            "stage_order": st.get("stage_order") if isinstance(st.get("stage_order"), int) else (len(raw_stages) + 1),
                            "is_deadline": is_dl,
                            "starts_at": str(st_start) if st_start else None,
                            "ends_at": str(st_end) if st_end else None,
                            "raw_date_string": str(st_end or st_start) if (st_end or st_start) else None,
                            "source_timezone": str(st_tz) if st_tz else None,
                        }
                    )
            if opp_start or opp_end:
                raw_stages.append(
                    {
                        "stage_type": "other" if is_online else "physical_finale",
                        "name": "Hackathon Event",
                        "stage_order": len(raw_stages) + 1,
                        "is_deadline": False,
                        "starts_at": str(opp_start) if opp_start else None,
                        "ends_at": str(opp_end) if opp_end else None,
                        "raw_date_string": str(opp_start or opp_end),
                        "source_timezone": str(explicit_tz) if explicit_tz else None,
                    }
                )

            # Prizes
            prizes_str = None
            if opp.get("prizes"):
                prizes_str = str(opp.get("prizes"))

            raw_dates_dict: Dict[str, Any] = {
                "start_date": str(start_date) if start_date else None,
                "end_date": str(end_date) if end_date else None,
                "deadline": str(deadline_date) if deadline_date else None,
                "registration_opens_at": str(reg_start) if reg_start else None,
            }
            if explicit_tz:
                raw_dates_dict["timezone"] = str(explicit_tz)

            raw = RawHackathon(
                source_name=self.name,
                source_url=self.base_url,
                external_id=external_id or None,
                raw_title=title,
                raw_description=f"Unstop Opportunity: {title}",
                raw_organizer=organizer,
                raw_event_url=event_url,
                raw_registration_url=event_url,
                raw_dates=raw_dates_dict,
                raw_stages=raw_stages,
                raw_location={
                    "mode": mode,
                    "country": str(job_loc) if job_loc and not is_online else None,
                },
                raw_prizes={"pool": prizes_str} if prizes_str else None,
                raw_tags=["unstop", "hackathon"],
                metadata={
                    "oppstatus": opp.get("oppstatus"),
                    **({"timezone": str(explicit_tz)} if explicit_tz else {}),
                },
                raw_payload=opp,
            )
            items.append(raw)

        return items
