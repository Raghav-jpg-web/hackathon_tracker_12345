"""Data freshness, source verification, and source health tracking service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Optional
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from hackathon_tracker.config import settings
from hackathon_tracker.database.models.enums import (
    EventStatus,
    FreshnessStatus,
    RegistrationStatus,
    SourceHealthStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.source import HackathonSource, Source

logger = logging.getLogger(__name__)


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensures aware UTC datetime for safe SQLite/PostgreSQL comparisons."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_http_status(error: str | Exception) -> Optional[int]:
    """Extracts an HTTP status code from an exception or its __cause__ if present."""
    if isinstance(error, httpx.HTTPStatusError) and error.response is not None:
        return error.response.status_code
    cause = getattr(error, "__cause__", None)
    if isinstance(cause, httpx.HTTPStatusError) and cause.response is not None:
        return cause.response.status_code
    if isinstance(error, PermissionError):
        return 403
    return None


class FreshnessVerificationService:
    """Manages source collection health, missing-listing unavailability, and staleness/expiry states."""

    def __init__(self, db: Session):
        self.db = db

    def record_source_success(
        self,
        source: Source,
        http_status: int = 200,
        fetched_count: int = 0,
        now: Optional[datetime] = None,
    ) -> Source:
        """Records a successful source collection, distinguishing healthy vs empty-degraded."""
        now_utc = _ensure_utc(now) or datetime.now(timezone.utc)
        source.last_success_at = now_utc
        source.consecutive_failures = 0
        source.last_http_status = http_status
        source.last_error = None
        source.health_status = (
            SourceHealthStatus.HEALTHY.value
            if fetched_count > 0
            else SourceHealthStatus.DEGRADED.value
        )
        source.is_active = True
        source.updated_at = now_utc
        self.db.commit()
        return source

    def record_source_failure(
        self,
        source: Source,
        error: str | Exception,
        http_status: Optional[int] = None,
        now: Optional[datetime] = None,
    ) -> Source:
        """Records a source fetch failure without disabling the source or deleting hackathons."""
        now_utc = _ensure_utc(now) or datetime.now(timezone.utc)
        resolved_status = http_status if http_status is not None else _extract_http_status(error)

        source.consecutive_failures = (source.consecutive_failures or 0) + 1
        source.last_failure_at = now_utc
        if resolved_status is not None:
            source.last_http_status = resolved_status
        source.last_error = str(error)[:2000]

        if resolved_status == 403 or isinstance(error, PermissionError):
            source.health_status = SourceHealthStatus.BLOCKED.value
        elif source.consecutive_failures >= 3 or (resolved_status is not None and resolved_status >= 500):
            source.health_status = SourceHealthStatus.FAILING.value
        else:
            source.health_status = SourceHealthStatus.DEGRADED.value

        # Preserve source visibility and existing hackathon records on transient outages
        source.is_active = True
        source.updated_at = now_utc
        self.db.commit()
        return source

    def mark_missing_listings_unavailable(
        self,
        source_id: uuid.UUID,
        seen_hackathon_ids: set[uuid.UUID],
        now: Optional[datetime] = None,
    ) -> int:
        """Marks active events omitted from a non-empty full source run as UNAVAILABLE without deleting them."""
        if not seen_hackathon_ids:
            return 0

        now_utc = _ensure_utc(now) or datetime.now(timezone.utc)
        candidate_hackathons = (
            self.db.scalars(
                select(Hackathon)
                .join(HackathonSource, HackathonSource.hackathon_id == Hackathon.id)
                .where(
                    HackathonSource.source_id == source_id,
                    Hackathon.id.notin_(seen_hackathon_ids),
                    Hackathon.freshness_status.notin_(
                        [FreshnessStatus.EXPIRED.value, FreshnessStatus.UNAVAILABLE.value]
                    ),
                    Hackathon.event_status.notin_([EventStatus.CANCELLED, EventStatus.COMPLETED]),
                )
            )
            .unique()
            .all()
        )

        marked_count = 0
        for hackathon in candidate_hackathons:
            links = (
                self.db.query(HackathonSource)
                .filter_by(hackathon_id=hackathon.id)
                .order_by(HackathonSource.created_at.asc())
                .all()
            )
            if not links:
                continue

            is_sole_or_primary = len(links) == 1 or links[0].source_id == source_id
            if not is_sole_or_primary:
                continue

            hackathon.freshness_status = FreshnessStatus.UNAVAILABLE.value
            hackathon.unavailable_since = hackathon.unavailable_since or now_utc
            hackathon.stale_reason = (
                f"Listing omitted from primary source during full collection at {now_utc.isoformat()}."
            )
            hackathon.updated_at = now_utc
            marked_count += 1

        if marked_count > 0:
            self.db.commit()

        return marked_count

    def refresh_freshness_states(
        self,
        now: Optional[datetime] = None,
        verification_interval_hours: Optional[int] = None,
    ) -> dict[str, int]:
        """Updates registration_status=CLOSED, EXPIRED, and POSSIBLY_OUTDATED across active hackathons."""
        now_utc = _ensure_utc(now) or datetime.now(timezone.utc)
        interval_hours = (
            verification_interval_hours
            if verification_interval_hours is not None
            else settings.VERIFICATION_INTERVAL_HOURS
        )
        stale_cutoff = now_utc - timedelta(hours=max(interval_hours, 1))

        hackathons = self.db.scalars(
            select(Hackathon).where(Hackathon.event_status != EventStatus.CANCELLED)
        ).all()

        stats = {
            "checked": 0,
            "marked_expired": 0,
            "marked_reg_closed": 0,
            "marked_stale": 0,
        }

        for hackathon in hackathons:
            stats["checked"] += 1
            reg_deadline = _ensure_utc(hackathon.registration_deadline)
            ends_at = _ensure_utc(hackathon.event_ends_at)
            last_verified = _ensure_utc(hackathon.last_verified_at)

            # 1. Registration closed (do NOT expire event unless event_ends_at has passed)
            if (
                reg_deadline is not None
                and reg_deadline < now_utc
                and hackathon.registration_status != RegistrationStatus.CLOSED
            ):
                hackathon.registration_status = RegistrationStatus.CLOSED
                stats["marked_reg_closed"] += 1

            # 2. Event ended / expired
            if (ends_at is not None and ends_at < now_utc) or (
                hackathon.event_status == EventStatus.COMPLETED
            ):
                if hackathon.event_status != EventStatus.COMPLETED:
                    hackathon.event_status = EventStatus.COMPLETED
                if hackathon.freshness_status != FreshnessStatus.EXPIRED.value:
                    hackathon.freshness_status = FreshnessStatus.EXPIRED.value
                    hackathon.stale_reason = "Event has ended."
                    stats["marked_expired"] += 1
                continue

            # 3. Stale listing detection beyond verification interval
            if hackathon.freshness_status not in (
                FreshnessStatus.EXPIRED.value,
                FreshnessStatus.UNAVAILABLE.value,
            ):
                if last_verified is None or last_verified < stale_cutoff:
                    if hackathon.freshness_status != FreshnessStatus.POSSIBLY_OUTDATED.value:
                        hackathon.freshness_status = FreshnessStatus.POSSIBLY_OUTDATED.value
                        hackathon.stale_reason = (
                            f"Not re-verified within {interval_hours}h verification interval."
                        )
                        stats["marked_stale"] += 1
                    if hackathon.verification_status == VerificationStatus.VERIFIED:
                        hackathon.verification_status = VerificationStatus.STALE

        self.db.commit()
        return stats
