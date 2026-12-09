"""Major League Hacking (MLH) connector.

Scrapes public event listings from MLH season pages (e.g. https://mlh.io/seasons/2026/events).
Extracts event cards containing title, dates, location, URL, and mode.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup
import httpx

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)


def get_mlh_season_candidates() -> List[str]:
    """Dynamically computes MLH season URL candidates rather than hardcoding a single year.
    
    MLH schedules events by academic season (e.g. season 2026 runs roughly Aug 2025 - June 2026).
    We test the active academic season first, then the previous/calendar season as fallback.
    """
    now = datetime.now(timezone.utc)
    active_season = now.year + 1 if now.month >= 7 else now.year
    prev_season = active_season - 1

    return [
        f"https://mlh.io/seasons/{active_season}/events",
        f"https://mlh.io/seasons/{active_season}/events?region=apac",
        f"https://mlh.io/seasons/{prev_season}/events",
        "https://mlh.io/events",
    ]


class MLHConnector(BaseConnector):
    """Connector for Major League Hacking (MLH) seasonal event listings.
    
    Dynamically resolves active season URLs and supports APAC regional event parsing.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
        include_apac: bool = True,
    ):
        super().__init__(
            name="MLH",
            base_url=base_url or get_mlh_season_candidates()[0],
            connector_type=ConnectorType.HTML,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        self.include_apac = include_apac

    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch and parse event cards dynamically across active MLH season candidates."""
        all_items: List[RawHackathon] = []
        seen_urls: set[str] = set()
        succeeded_any = False
        last_http_err: Optional[httpx.HTTPError] = None

        candidates = [self.base_url] if self.base_url != get_mlh_season_candidates()[0] else get_mlh_season_candidates()

        for candidate_url in candidates:
            if limit and len(all_items) >= limit:
                break
            try:
                response = await self.fetch_url_with_retry(candidate_url)
                if response.status_code == 200:
                    succeeded_any = True
                if response.status_code == 200 and response.text:
                    items = self.parse_html(response.text, limit=limit, seen_urls=seen_urls)
                    if items:
                        all_items.extend(items)
                        logger.info("Fetched %d events from MLH candidate: %s", len(items), candidate_url)
                        # If primary candidate succeeded, no need to query older fallback years
                        if len(all_items) >= (limit or 10):
                            break
            except httpx.HTTPError as err:
                last_http_err = err
                logger.debug("MLH candidate %s unavailable: %s", candidate_url, err)
                continue

        if not succeeded_any and last_http_err is not None:
            raise last_http_err

        logger.info("MLH connector resolved total %d unique events", len(all_items))
        return all_items

    def parse_html(
        self,
        html_text: str,
        limit: Optional[int] = None,
        seen_urls: Optional[set[str]] = None,
    ) -> List[RawHackathon]:
        """Parse raw HTML string into RawHackathon objects."""
        soup = BeautifulSoup(html_text, "html.parser")
        items: List[RawHackathon] = []
        seen = seen_urls if seen_urls is not None else set()

        # MLH uses div.event-wrapper or div.event for hackathon cards
        cards = soup.select(".event-wrapper") or soup.select(".event") or soup.select("[itemtype*='Event']")

        for card in cards:
            if limit and len(items) >= limit:
                break

            # Title
            title_elem = (
                card.select_one(".event-name")
                or card.select_one("h4")
                or card.select_one("h3")
                or card.select_one(".title")
            )
            title = title_elem.get_text(strip=True) if title_elem else None
            if not title:
                continue

            # Link / URL
            link_elem = card.select_one("[itemprop='url']") or card.select_one("a.event-link") or (card if card.name == "a" else card.select_one("a[href]"))
            if link_elem and link_elem.has_attr("content"):
                event_url = link_elem["content"].strip()
            elif link_elem and link_elem.has_attr("href"):
                event_url = link_elem["href"].strip()
            else:
                event_url = self.base_url

            base_domain = "https://www.mlh.com" if "mlh.com" in self.base_url else "https://mlh.io"
            if event_url.startswith("/"):
                event_url = f"{base_domain}{event_url}"

            # Deduplication across season pages
            if event_url in seen:
                continue
            seen.add(event_url)

            # Dates
            date_elem = card.select_one("[itemprop='startDate']") or card.select_one(".event-date")
            start_date_str = date_elem.get("content") if date_elem and date_elem.has_attr("content") else (date_elem.get_text(strip=True) if date_elem else None)

            end_elem = card.select_one("[itemprop='endDate']")
            end_date_str = end_elem.get("content") if end_elem and end_elem.has_attr("content") else None

            # Location / Mode
            mode_elem = card.select_one("[itemprop='eventAttendanceMode']")
            mode_content = mode_elem.get("content", "").lower() if mode_elem else ""

            loc_elem = card.select_one(".event-location") or card.select_one("[itemprop='location']")
            loc_str = loc_elem.get_text(strip=True) if loc_elem else ""

            hybrid_note = card.select_one(".event-hybrid-notes")
            hybrid_text = hybrid_note.get_text(strip=True) if hybrid_note else ""

            mode = "offline"
            if "online" in mode_content or "digital" in loc_str.lower() or "online" in loc_str.lower():
                mode = "online"
            elif "hybrid" in hybrid_text.lower() or "hybrid" in loc_str.lower():
                mode = "hybrid"

            city_elem = card.select_one("[itemprop='addressLocality']")
            country_elem = card.select_one("[itemprop='addressCountry']")
            city = city_elem.get_text(strip=True) if city_elem else None
            country = country_elem.get_text(strip=True) if country_elem else None

            if not city and mode != "online" and loc_str:
                parts = [p.strip() for p in loc_str.split(",") if p.strip()]
                if len(parts) >= 2:
                    city = parts[0]
                    country = parts[-1]
                else:
                    city = loc_str

            # External ID: Slug from event URL or sanitized title
            slug_match = re.search(r"events/([a-zA-Z0-9_-]+)", event_url)
            external_id = slug_match.group(1) if slug_match else re.sub(r"[^a-zA-Z0-9_-]", "-", title.lower()).strip("-")

            raw_stages: List[Dict[str, Any]] = []
            if start_date_str or end_date_str:
                raw_date_str = (
                    f"{start_date_str} - {end_date_str}"
                    if (start_date_str and end_date_str)
                    else (start_date_str or end_date_str)
                )
                raw_stages.append(
                    {
                        "stage_type": "other" if mode == "online" else "physical_finale",
                        "name": "Hackathon Event",
                        "stage_order": 1,
                        "is_deadline": False,
                        "starts_at": start_date_str,
                        "ends_at": end_date_str,
                        "raw_date_string": raw_date_str,
                    }
                )

            raw = RawHackathon(
                source_name=self.name,
                source_url=self.base_url,
                external_id=external_id,
                raw_title=title,
                raw_description=f"MLH Member Hackathon: {title}",
                raw_organizer="Major League Hacking (MLH)",
                raw_event_url=event_url,
                raw_registration_url=event_url,
                raw_dates={
                    "start_date": start_date_str,
                    "end_date": end_date_str,
                    "deadline": end_date_str or start_date_str,
                } if (start_date_str or end_date_str) else None,
                raw_stages=raw_stages,
                raw_location={
                    "city": city,
                    "country": country,
                    "mode": mode,
                },
                raw_tags=["mlh", "student-hackathon", mode],
                metadata={
                    "hybrid_notes": hybrid_text,
                    "raw_location": loc_str,
                },
            )
            items.append(raw)

        return items
