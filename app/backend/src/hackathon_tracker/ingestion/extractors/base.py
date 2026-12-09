"""Reusable extraction logic converting RawHackathon into ExtractedHackathon."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup

from hackathon_tracker.ingestion.models import ExtractedHackathon, RawHackathon


class BaseExtractor:
    """Extracts structured text from raw structured and semi-structured payloads."""

    def extract(self, raw: RawHackathon) -> ExtractedHackathon:
        """Extract structured fields from a RawHackathon instance."""
        title = self._clean_text(raw.raw_title)
        description = self._clean_html(raw.raw_description)
        organizer = self._clean_text(raw.raw_organizer)
        reg_url = self._clean_text(raw.raw_registration_url)
        event_url = self._clean_text(raw.raw_event_url)

        # Dates extraction from raw_dates dictionary or string
        reg_opens_str: Optional[str] = None
        deadline_str: Optional[str] = None
        start_str: Optional[str] = None
        end_str: Optional[str] = None

        if isinstance(raw.raw_dates, dict):
            reg_opens_str = str(
                raw.raw_dates.get("registration_opens_at")
                or raw.raw_dates.get("reg_starts_at")
                or ""
            )
            deadline_str = str(raw.raw_dates.get("deadline") or raw.raw_dates.get("registration_deadline") or "")
            start_str = str(raw.raw_dates.get("start") or raw.raw_dates.get("start_date") or "")
            end_str = str(raw.raw_dates.get("end") or raw.raw_dates.get("end_date") or "")
        elif isinstance(raw.raw_dates, str):
            deadline_str = raw.raw_dates

        raw_stages: List[Dict[str, Any]] = list(raw.raw_stages or [])
        if not raw_stages and isinstance(raw.raw_dates, dict) and isinstance(raw.raw_dates.get("stages"), list):
            raw_stages = [s for s in raw.raw_dates["stages"] if isinstance(s, dict)]

        # Location extraction
        city_str: Optional[str] = None
        country_str: Optional[str] = None
        mode_str: Optional[str] = None

        if isinstance(raw.raw_location, dict):
            city_str = self._clean_text(raw.raw_location.get("city"))
            country_str = self._clean_text(raw.raw_location.get("country"))
            mode_str = self._clean_text(raw.raw_location.get("mode"))
        elif isinstance(raw.raw_location, str):
            loc_val = raw.raw_location.lower()
            if loc_val in {"online", "virtual", "remote"}:
                mode_str = "online"
            elif loc_val in {"in-person", "in_person", "offline", "onsite"}:
                mode_str = "offline"
            elif "hybrid" in loc_val:
                mode_str = "hybrid"
            else:
                country_str = raw.raw_location

        # Prize extraction
        prize_pool_str: Optional[str] = None
        prize_desc: Optional[str] = None

        if isinstance(raw.raw_prizes, dict):
            prize_pool_str = str(raw.raw_prizes.get("pool") or raw.raw_prizes.get("total") or "")
            prize_desc = self._clean_text(raw.raw_prizes.get("description"))
        elif isinstance(raw.raw_prizes, str):
            prize_pool_str = raw.raw_prizes

        # Team & Eligibility
        min_team: Optional[int] = None
        max_team: Optional[int] = None
        eligibility_text: Optional[str] = None

        if isinstance(raw.raw_eligibility, dict):
            min_team = self._safe_int(raw.raw_eligibility.get("min_team"))
            max_team = self._safe_int(raw.raw_eligibility.get("max_team"))
            eligibility_text = self._clean_text(raw.raw_eligibility.get("text"))
        elif isinstance(raw.raw_eligibility, str):
            eligibility_text = raw.raw_eligibility

        # Tags / Themes
        tags = [t.strip() for t in (raw.raw_tags or []) if t and t.strip()]

        # Source timezone if provided in raw metadata
        source_tz = raw.metadata.get("timezone") if raw.metadata else None
        if not source_tz and isinstance(raw.raw_dates, dict):
            source_tz = raw.raw_dates.get("timezone")

        return ExtractedHackathon(
            source_name=raw.source_name,
            source_url=raw.source_url,
            external_id=raw.external_id,
            title=title,
            description=description,
            organizer=organizer,
            registration_url=reg_url,
            event_url=event_url,
            registration_opens_at_str=reg_opens_str or None,
            registration_deadline_str=deadline_str or None,
            start_date_str=start_str or None,
            end_date_str=end_str or None,
            source_timezone=str(source_tz) if source_tz else None,
            stages=raw_stages,
            city_str=city_str or None,
            country_str=country_str or None,
            mode_str=mode_str or None,
            prize_pool_str=prize_pool_str or None,
            prize_description=prize_desc or None,
            min_team_size=min_team,
            max_team_size=max_team,
            eligibility_text=eligibility_text or None,
            themes=tags,
            technologies=[],
            raw_data=raw.model_dump(),
        )

    def _clean_text(self, text: Any) -> Optional[str]:
        if text is None:
            return None
        cleaned = re.sub(r"\s+", " ", str(text)).strip()
        return cleaned if cleaned else None

    def _clean_html(self, content: Any) -> Optional[str]:
        if not content:
            return None
        text_str = str(content)
        if "<" in text_str and ">" in text_str:
            soup = BeautifulSoup(text_str, "html.parser")
            return self._clean_text(soup.get_text(separator=" "))
        return self._clean_text(text_str)

    def _safe_int(self, val: Any) -> Optional[int]:
        if val is None:
            return None
        try:
            return int(val)
        except (ValueError, TypeError):
            return None
