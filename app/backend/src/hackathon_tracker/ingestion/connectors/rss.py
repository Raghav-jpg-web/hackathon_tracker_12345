"""RSS / Atom feed connectors utilizing feedparser for structured hackathon discovery."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup
import feedparser
import httpx

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)


class DevpostRSSConnector(BaseConnector):
    """Fetches real-time hackathons from Devpost's public Atom/RSS feed."""

    DEFAULT_FEED_URL = "https://devpost.com/hackathons.atom"

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
    ):
        super().__init__(
            name="Devpost (RSS)",
            base_url=base_url or self.DEFAULT_FEED_URL,
            connector_type=ConnectorType.API,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch and parse hackathons from the Devpost Atom feed using feedparser."""
        try:
            response = await self.fetch_url_with_retry(self.base_url)
            feed_content = response.text
        except httpx.HTTPError as err:
            logger.error("Failed to fetch Devpost RSS feed from %s: %s", self.base_url, err)
            raise

        parsed = feedparser.parse(feed_content)
        items: List[RawHackathon] = []
        seen_ids: set[str] = set()

        if getattr(parsed, "bozo", 0) and not parsed.entries:
            logger.warning("Feedparser reported XML warning on %s: %s", self.base_url, getattr(parsed, "bozo_exception", "Unknown"))

        for entry in parsed.entries:
            if limit and len(items) >= limit:
                break

            title = entry.get("title", "").strip()
            if not title:
                continue

            event_url = (entry.get("link") or "").strip()
            if not event_url or not event_url.startswith(("http://", "https://")):
                continue

            external_id = str(entry.get("id") or event_url).strip()
            if external_id in seen_ids:
                continue
            seen_ids.add(external_id)

            summary_html = entry.get("summary", "") or entry.get("description", "")
            soup = BeautifulSoup(summary_html, "html.parser")
            clean_description = soup.get_text(separator=" ", strip=True)

            # Extract prize, dates, and mode from summary HTML if present
            prize_str: Optional[str] = None
            prize_match = re.search(r"(\$[\d,]+|€[\d,]+|£[\d,]+)\s*(?:in prizes|prizes)?", summary_html, re.IGNORECASE)
            if prize_match:
                prize_str = prize_match.group(1).strip()

            # Date extraction
            published = entry.get("published") or entry.get("updated")
            deadline_str = published
            deadline_match = re.search(r"(?:deadline|submissions close|ends?)\s*:?\s*([A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})", summary_html, re.IGNORECASE)
            if deadline_match:
                deadline_str = deadline_match.group(1)

            # Tags / Categories
            tags: List[str] = []
            if "tags" in entry and isinstance(entry["tags"], list):
                tags = [str(t.get("term")).strip() for t in entry["tags"] if t.get("term")]

            mode = "online" if "online" in clean_description.lower() or "virtual" in clean_description.lower() else "hybrid"

            raw_stages: List[Dict[str, Any]] = []
            if deadline_str:
                raw_stages.append(
                    {
                        "stage_type": "final_submission",
                        "name": "Submission Deadline",
                        "stage_order": 1,
                        "is_deadline": True,
                        "ends_at": deadline_str,
                        "raw_date_string": deadline_str,
                    }
                )

            raw = RawHackathon(
                source_name=self.name,
                source_url=self.base_url,
                external_id=external_id,
                raw_title=title,
                raw_description=clean_description or f"Devpost Hackathon: {title}",
                raw_organizer="Devpost Community",
                raw_event_url=event_url,
                raw_registration_url=event_url,
                raw_dates={
                    "start": published,
                    "deadline": deadline_str,
                    "published": published,
                } if (published or deadline_str) else None,
                raw_stages=raw_stages,
                raw_location={"mode": mode},
                raw_prizes={"pool": prize_str} if prize_str else None,
                raw_tags=tags or ["hackathon", "devpost"],
            )
            items.append(raw)

        return items
