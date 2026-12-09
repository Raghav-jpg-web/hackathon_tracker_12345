"""Devpost connector.

Scrapes public hackathon listings from Devpost (https://devpost.com/hackathons).
Extracts hackathon cards containing title, URL, submission period, prizes, mode, and tags.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup
import httpx

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)


class DevpostConnector(BaseConnector):
    """Connector for Devpost public hackathon listings."""

    DEFAULT_LISTING_URL = "https://devpost.com/hackathons"

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
    ):
        super().__init__(
            name="Devpost",
            base_url=base_url or self.DEFAULT_LISTING_URL,
            connector_type=ConnectorType.HTML,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch and parse event listings from Devpost."""
        try:
            response = await self.fetch_url_with_retry(self.base_url)
            html_text = response.text
        except httpx.HTTPError as err:
            logger.error("Failed to fetch Devpost listings from %s: %s", self.base_url, err)
            raise

        return self.parse_html(html_text, limit=limit)

    def parse_html(self, html_text: str, limit: Optional[int] = None) -> List[RawHackathon]:
        """Parse raw HTML string into RawHackathon objects."""
        soup = BeautifulSoup(html_text, "html.parser")
        items: List[RawHackathon] = []

        # Devpost tiles are inside .hackathon-tile, .main-content article, or article[data-item]
        tiles = soup.select(".hackathon-tile") or soup.select("article.hackathon-tile") or soup.select(".challenge-listing")
        if not tiles:
            # Fallback search for tile wrappers
            tiles = soup.select("a.clearfix[href*='devpost.com']")

        for tile in tiles:
            if limit and len(items) >= limit:
                break

            # Title
            title_elem = (
                tile.select_one("h3")
                or tile.select_one(".title")
                or tile.select_one("h5")
                or tile.select_one(".main-content h3")
            )
            title = title_elem.get_text(strip=True) if title_elem else None
            if not title:
                continue

            # Link / URL
            link_elem = (
                tile if tile.name == "a" and tile.has_attr("href")
                else (tile.select_one("a.clearfix") or tile.select_one("a[href*='devpost.com']") or tile.select_one("a[href]"))
            )
            event_url = link_elem["href"].strip() if link_elem and link_elem.has_attr("href") else self.base_url
            if event_url.startswith("/"):
                event_url = f"https://devpost.com{event_url}"

            # Deadline / Submission period
            deadline_elem = (
                tile.select_one(".submission-period")
                or tile.select_one(".time-left")
                or tile.select_one(".value.date-range")
            )
            deadline_str = deadline_elem.get_text(strip=True) if deadline_elem else None

            # Prize pool
            prize_elem = (
                tile.select_one(".prize-amount")
                or tile.select_one(".value.prize")
                or tile.select_one(".prize")
            )
            prize_str = prize_elem.get_text(strip=True) if prize_elem else None

            # Location / Mode
            mode_elem = (
                tile.select_one(".info-with-icon")
                or tile.select_one(".info span")
                or tile.select_one(".location")
            )
            loc_str = mode_elem.get_text(strip=True) if mode_elem else ""

            mode = "offline"
            if "online" in loc_str.lower() or "virtual" in loc_str.lower():
                mode = "online"
            elif "hybrid" in loc_str.lower():
                mode = "hybrid"

            # Tags / Themes
            tag_elems = tile.select(".theme-label") or tile.select(".tag") or tile.select(".theme-tag")
            tags = [t.get_text(strip=True) for t in tag_elems if t.get_text(strip=True)]

            # External ID from event URL subdomain or path (e.g., https://hackmit2026.devpost.com/)
            slug_match = re.search(r"https?://([a-zA-Z0-9_-]+)\.devpost\.com", event_url)
            if slug_match:
                external_id = slug_match.group(1)
            else:
                external_id = re.sub(r"[^a-zA-Z0-9_-]", "-", title.lower()).strip("-")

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
                raw_description=f"Devpost Hackathon: {title}",
                raw_organizer="Devpost Community",
                raw_event_url=event_url,
                raw_registration_url=event_url,
                raw_dates={"deadline": deadline_str} if deadline_str else None,
                raw_stages=raw_stages,
                raw_location={"mode": mode, "country": loc_str if mode != "online" else None},
                raw_prizes={"pool": prize_str} if prize_str else None,
                raw_tags=tags or ["devpost"],
                metadata={
                    "scraped_from": self.base_url,
                },
            )
            items.append(raw)

        return items
