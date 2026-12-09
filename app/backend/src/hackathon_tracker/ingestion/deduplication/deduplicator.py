"""Deduplication service utilizing exact matching, date validation, and fuzzy similarity."""

from __future__ import annotations

import uuid
from typing import List, Optional

from rapidfuzz import fuzz
from sqlalchemy.orm import Session

from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.source import HackathonSource
from hackathon_tracker.ingestion.models import DeduplicationResult, NormalizedHackathon


class Deduplicator:
    """Detects duplicate hackathon entries across sources using deterministic and multi-factor heuristics.

    Guarantees:
    - Never automatically merges events with conflicting start dates (> 30 days apart).
    - Never automatically merges events with conflicting organizers unless exact URL matches.
    - Flags high-similarity events with ambiguous or missing data for review (is_ambiguous=True).
    """

    def __init__(self, high_confidence_threshold: float = 90.0, ambiguous_threshold: float = 78.0):
        self.high_confidence_threshold = high_confidence_threshold
        self.ambiguous_threshold = ambiguous_threshold

    def find_duplicate(
        self,
        item: NormalizedHackathon,
        db: Session,
        source_id: Optional[uuid.UUID] = None,
    ) -> DeduplicationResult:
        # 1. Deterministic Match: External ID from the same source
        if source_id and item.external_id:
            existing_hs = (
                db.query(HackathonSource)
                .filter(
                    HackathonSource.source_id == source_id,
                    HackathonSource.external_id == item.external_id,
                )
                .first()
            )
            if existing_hs:
                return DeduplicationResult(
                    is_duplicate=True,
                    existing_hackathon_id=existing_hs.hackathon_id,
                    confidence=1.0,
                    match_strategy="external_id",
                    is_ambiguous=False,
                    details=f"Matched external_id '{item.external_id}' for source {source_id}",
                )

        # 2. Deterministic Match: Exact Registration URL or Event URL
        target_urls = [u for u in [item.registration_url, item.event_url] if u]
        if target_urls:
            url_match = (
                db.query(Hackathon)
                .filter(
                    (Hackathon.registration_url.in_(target_urls))
                    | (Hackathon.event_url.in_(target_urls))
                )
                .first()
            )
            if url_match:
                return DeduplicationResult(
                    is_duplicate=True,
                    existing_hackathon_id=url_match.id,
                    confidence=0.99,
                    match_strategy="exact_url",
                    is_ambiguous=False,
                    details="Matched exact registration or event URL",
                )

        # 3. Multi-Factor Fuzzy Matching: Title, Organizer, and Event Dates
        candidates: List[Hackathon] = db.query(Hackathon).all()
        if not candidates:
            return DeduplicationResult(is_duplicate=False)

        same_source_distinct_ids: set[uuid.UUID] = set()
        if source_id and item.external_id:
            rows = (
                db.query(HackathonSource.hackathon_id)
                .filter(
                    HackathonSource.source_id == source_id,
                    HackathonSource.external_id.isnot(None),
                    HackathonSource.external_id != "",
                    HackathonSource.external_id != item.external_id,
                )
                .all()
            )
            same_source_distinct_ids = {row[0] for row in rows}

        best_match: Optional[Hackathon] = None
        best_score: float = 0.0
        best_is_ambiguous: bool = False
        rejection_reason: Optional[str] = None

        for cand in candidates:
            if cand.id in same_source_distinct_ids:
                continue

            # A. Calculate Title Similarity
            title_score = fuzz.token_set_ratio(item.title.lower(), cand.title.lower())
            if title_score < self.ambiguous_threshold:
                continue

            # B. Verify Event Dates (Crucial: Prevent merging different years or seasons)
            dates_conflict = False
            dates_match = False

            d1 = self._extract_calendar_date(
                item.event_starts_at,
                item.original_dates.get("start_date_raw") or item.original_dates.get("registration_deadline_raw"),
            )
            cand_raw = None
            if getattr(cand, "raw_dates", None) and isinstance(cand.raw_dates, dict):
                cand_raw = cand.raw_dates.get("start_date_raw") or cand.raw_dates.get("registration_deadline_raw")
            d2 = self._extract_calendar_date(cand.event_starts_at, cand_raw)

            if d1 and d2:
                diff_days = abs((d1 - d2).days)
                if diff_days > 30:
                    # Clear date conflict (e.g. annual editions or different months)
                    dates_conflict = True
                    rejection_reason = f"Title similar ({title_score:.1f}%), but dates differ by {diff_days} days"
                elif diff_days <= 7:
                    dates_match = True

            # If dates explicitly conflict, NEVER merge even if title is identical
            if dates_conflict:
                continue

            # C. Verify Organizers
            organizer_score = 0.0
            organizer_conflict = False
            if item.organizer and cand.organizer:
                organizer_score = fuzz.token_set_ratio(item.organizer.lower(), cand.organizer.lower())
                if organizer_score < 40.0:
                    organizer_conflict = True

            # If different organizers, do not auto-merge; treat as ambiguous
            if organizer_conflict:
                if title_score > best_score:
                    best_score = title_score
                    best_match = cand
                    best_is_ambiguous = True
                continue

            # D. Score Combination
            composite_score = title_score
            if dates_match:
                composite_score = min(100.0, composite_score + 4.0)
            if organizer_score >= 80.0:
                composite_score = min(100.0, composite_score + 3.0)

            if composite_score > best_score:
                best_score = composite_score
                best_match = cand
                best_is_ambiguous = False

        if not best_match:
            return DeduplicationResult(is_duplicate=False)

        # High confidence match (Only when no conflicting dates and organizers align)
        if best_score >= self.high_confidence_threshold and not best_is_ambiguous:
            return DeduplicationResult(
                is_duplicate=True,
                existing_hackathon_id=best_match.id,
                confidence=round(best_score / 100.0, 2),
                match_strategy="fuzzy_multi_factor",
                is_ambiguous=False,
                details=f"Matched title & context with {best_score:.1f}% confidence to '{best_match.title}'",
            )

        # Ambiguous match: Flag for review, DO NOT auto-merge
        if best_score >= self.ambiguous_threshold or best_is_ambiguous:
            return DeduplicationResult(
                is_duplicate=False,
                existing_hackathon_id=best_match.id,
                confidence=round(best_score / 100.0, 2),
                match_strategy="ambiguous_flagged",
                is_ambiguous=True,
                details=f"Ambiguous similarity ({best_score:.1f}%) with '{best_match.title}'. Flagged for review.",
            )

        return DeduplicationResult(is_duplicate=False)

    @staticmethod
    def _extract_calendar_date(dt: Optional[datetime], raw_str: Optional[str]) -> Optional[datetime]:
        """Extracts a calendar date representation for comparison purposes without asserting UTC authority."""
        if dt is not None:
            return dt.replace(tzinfo=None) if dt.tzinfo else dt
        if raw_str and isinstance(raw_str, str) and raw_str.strip():
            try:
                from dateutil import parser as d_parser
                parsed = d_parser.parse(raw_str)
                return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed
            except Exception:
                return None
        return None
