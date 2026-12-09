"""Database persistence service for the ingestion pipeline."""

from __future__ import annotations

from datetime import datetime, timezone
import enum
import logging
from typing import Any, List, Optional, Tuple
import uuid

from sqlalchemy.orm import Session

from hackathon_tracker.database.models.enums import (
    ConnectorType,
    EventStatus,
    FreshnessStatus,
    StageType,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon, HackathonStage
from hackathon_tracker.database.models.source import HackathonSource, Source
from hackathon_tracker.ingestion.models import (
    DeduplicationResult,
    NormalizedHackathon,
    NormalizedStage,
)

logger = logging.getLogger(__name__)

_DATETIME_FIELDS = (
    "registration_opens_at",
    "registration_deadline",
    "event_starts_at",
    "event_ends_at",
)
_ENUM_FIELDS = ("participation_mode", "registration_status", "event_status")
_FLOAT_FIELDS = ("prize_value_usd", "prize_amount_inr")
_INT_FIELDS = ("min_team_size", "max_team_size")
_STR_FIELDS = (
    "title",
    "description",
    "organizer",
    "registration_url",
    "event_url",
    "country",
    "location",
    "city",
    "state_or_province",
    "geo_confidence",
    "geo_evidence",
    "prize_pool_raw",
    "prize_description",
    "prize_currency",
    "eligibility_text",
)


def _normalize_dt(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalizes aware or naive datetimes to UTC-aware for safe SQLite/PG comparison."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _serialize_change_value(val: Any) -> Any:
    """Converts field values to JSON-safe primitives for change_history entries."""
    if isinstance(val, datetime):
        norm = _normalize_dt(val)
        return norm.isoformat() if norm else None
    if isinstance(val, enum.Enum):
        return val.value
    return val


class IngestionPersister:
    """Safely saves or merges validated hackathons and links source provenance."""

    def get_or_create_source(
        self,
        db: Session,
        name: str,
        base_url: str = "https://source.local",
        connector_type: ConnectorType = ConnectorType.API,
    ) -> Source:
        """Find existing Source by name/slug or create a new registered source row."""
        slug = name.lower().replace(" ", "-")
        source = db.query(Source).filter((Source.slug == slug) | (Source.name == name)).first()
        if not source:
            source = Source(
                name=name,
                slug=slug,
                base_url=base_url,
                connector_type=connector_type.value if hasattr(connector_type, "value") else str(connector_type),
                is_active=True,
            )
            db.add(source)
            db.commit()
            db.refresh(source)
        return source

    def persist(
        self,
        db: Session,
        item: NormalizedHackathon,
        dedup_result: DeduplicationResult,
        source: Source,
    ) -> Tuple[Hackathon, bool]:
        """Persist a normalized hackathon.

        Returns:
            Tuple[Hackathon, bool]: (The saved/updated hackathon, is_new boolean flag).
        """
        now = datetime.now(timezone.utc)

        if dedup_result.is_duplicate and dedup_result.existing_hackathon_id:
            # 1. Update Existing Hackathon with change detection & non-destructive null handling
            hackathon = db.query(Hackathon).filter_by(id=dedup_result.existing_hackathon_id).first()
            if not hackathon:
                # Fallback to create if ID was somehow not found
                return self._create_new_hackathon(db, item, source, now), True

            changes: List[dict[str, Any]] = []

            def _record_change(field: str, old_val: Any, new_val: Any) -> None:
                changes.append(
                    {
                        "changed_at": now.isoformat(),
                        "field": field,
                        "old_value": _serialize_change_value(old_val),
                        "new_value": _serialize_change_value(new_val),
                        "source": source.slug,
                    }
                )

            # String fields
            for field in _STR_FIELDS:
                incoming = getattr(item, field, None)
                if incoming is None or (isinstance(incoming, str) and not incoming.strip()):
                    continue
                existing = getattr(hackathon, field, None)
                if existing is None or (isinstance(existing, str) and not existing.strip()):
                    setattr(hackathon, field, incoming)
                elif str(existing).strip() != str(incoming).strip():
                    _record_change(field, existing, incoming)
                    setattr(hackathon, field, incoming)

            # Datetime fields (normalize naive/aware UTC before comparing)
            for field in _DATETIME_FIELDS:
                incoming = getattr(item, field, None)
                if incoming is None:
                    continue
                existing = getattr(hackathon, field, None)
                if existing is None:
                    setattr(hackathon, field, incoming)
                elif _normalize_dt(existing) != _normalize_dt(incoming):
                    _record_change(field, existing, incoming)
                    setattr(hackathon, field, incoming)

            # Float fields
            for field in _FLOAT_FIELDS:
                incoming = getattr(item, field, None)
                if incoming is None:
                    continue
                existing = getattr(hackathon, field, None)
                if existing is None:
                    setattr(hackathon, field, incoming)
                elif abs(float(existing) - float(incoming)) > 1e-6:
                    _record_change(field, existing, incoming)
                    setattr(hackathon, field, incoming)

            # Integer fields
            for field in _INT_FIELDS:
                incoming = getattr(item, field, None)
                if incoming is None:
                    continue
                existing = getattr(hackathon, field, None)
                if existing is None:
                    setattr(hackathon, field, incoming)
                elif int(existing) != int(incoming):
                    _record_change(field, existing, incoming)
                    setattr(hackathon, field, incoming)

            # Enum fields (never overwrite known status with 'unknown' or dateless default UPCOMING)
            for field in _ENUM_FIELDS:
                incoming = getattr(item, field, None)
                if incoming is None:
                    continue
                incoming_str = incoming.value if isinstance(incoming, enum.Enum) else str(incoming)
                if incoming_str == "unknown":
                    continue
                existing = getattr(hackathon, field, None)
                existing_str = existing.value if isinstance(existing, enum.Enum) else (str(existing) if existing is not None else None)

                if (
                    field == "event_status"
                    and incoming_str == EventStatus.UPCOMING.value
                    and item.event_starts_at is None
                    and item.event_ends_at is None
                    and existing_str in {EventStatus.ONGOING.value, EventStatus.COMPLETED.value}
                ):
                    continue

                if existing is None or existing_str == "unknown":
                    setattr(hackathon, field, incoming)
                elif existing_str != incoming_str:
                    _record_change(field, existing, incoming)
                    setattr(hackathon, field, incoming)

            # Supporting enrichment fields
            if item.is_timezone_known:
                hackathon.is_timezone_known = True
            if item.source_timezone and not hackathon.timezone:
                hackathon.timezone = item.source_timezone
            if item.original_dates:
                non_null_dates = {
                    k: v for k, v in item.original_dates.items() if v is not None
                }
                if non_null_dates:
                    hackathon.raw_dates = {**(hackathon.raw_dates or {}), **non_null_dates}
            if item.has_prizes is not None and hackathon.has_prizes is None:
                hackathon.has_prizes = item.has_prizes
            if item.prize_usd_is_estimated and not hackathon.prize_usd_is_estimated:
                hackathon.prize_usd_is_estimated = True
            if item.prize_breakdown:
                if not hackathon.prize_breakdown:
                    hackathon.prize_breakdown = dict(item.prize_breakdown)
                else:
                    merged_bd = dict(hackathon.prize_breakdown)
                    for k, v in item.prize_breakdown.items():
                        if v is not None and merged_bd.get(k) is None:
                            merged_bd[k] = v
                    if merged_bd != hackathon.prize_breakdown:
                        hackathon.prize_breakdown = merged_bd
            if item.india_relevance_category and item.india_relevance_category != "UNKNOWN":
                if hackathon.india_relevance_category in (None, "", "UNKNOWN"):
                    hackathon.india_relevance_category = item.india_relevance_category
                elif hackathon.india_relevance_category != item.india_relevance_category:
                    _record_change(
                        "india_relevance_category",
                        hackathon.india_relevance_category,
                        item.india_relevance_category,
                    )
                    hackathon.india_relevance_category = item.india_relevance_category
            if item.is_india_based:
                hackathon.is_india_based = True
            if item.is_india_accessible:
                hackathon.is_india_accessible = True
            if item.themes and not hackathon.themes:
                hackathon.themes = list(item.themes)
            if item.technologies and not hackathon.technologies:
                hackathon.technologies = list(item.technologies)

            if not hackathon.original_source_url:
                hackathon.original_source_url = (
                    item.event_url or item.registration_url or item.source_url
                )

            hackathon.last_verified_at = now
            hackathon.unavailable_since = None
            hackathon.stale_reason = None
            hackathon.updated_at = now

            stage_changes = self._sync_stages(
                db, hackathon, item.stages, source, now, record_changes=True
            )
            changes.extend(stage_changes)

            if changes:
                history = list(hackathon.change_history or [])
                history.extend(changes)
                hackathon.change_history = history[-50:]
                hackathon.source_updated_at = getattr(item, "source_updated_at", None) or now
                hackathon.freshness_status = FreshnessStatus.CHANGED.value
            else:
                if hackathon.freshness_status != FreshnessStatus.EXPIRED.value:
                    hackathon.freshness_status = FreshnessStatus.VERIFIED.value

            # Ensure HackathonSource provenance link exists
            self._upsert_hackathon_source(db, hackathon.id, source.id, item, now)
            db.commit()
            return hackathon, False
        else:
            # 2. Insert Brand New Hackathon
            hackathon = self._create_new_hackathon(db, item, source, now)
            db.commit()
            return hackathon, True

    def _create_new_hackathon(
        self,
        db: Session,
        item: NormalizedHackathon,
        source: Source,
        now: datetime,
    ) -> Hackathon:
        # Guarantee unique slug
        base_slug = item.slug
        candidate_slug = base_slug
        counter = 1
        while db.query(Hackathon).filter_by(slug=candidate_slug).first():
            candidate_slug = f"{base_slug}-{counter}"
            counter += 1

        hackathon = Hackathon(
            title=item.title,
            slug=candidate_slug,
            description=item.description,
            organizer=item.organizer,
            registration_url=item.registration_url,
            event_url=item.event_url,
            registration_opens_at=item.registration_opens_at,
            registration_deadline=item.registration_deadline,
            event_starts_at=item.event_starts_at,
            event_ends_at=item.event_ends_at,
            is_timezone_known=item.is_timezone_known,
            timezone=item.source_timezone,
            raw_dates=item.original_dates,
            country=item.country,
            location=item.location,
            city=item.city,
            state_or_province=item.state_or_province,
            india_relevance_category=item.india_relevance_category or "UNKNOWN",
            is_india_based=bool(item.is_india_based),
            is_india_accessible=bool(item.is_india_accessible),
            geo_confidence=item.geo_confidence,
            geo_evidence=item.geo_evidence,
            participation_mode=item.participation_mode,
            prize_pool_raw=item.prize_pool_raw,
            prize_description=item.prize_description,
            prize_currency=item.prize_currency,
            prize_amount_inr=item.prize_amount_inr,
            prize_value_usd=item.prize_value_usd,
            prize_usd_is_estimated=bool(item.prize_usd_is_estimated),
            prize_breakdown=item.prize_breakdown,
            has_prizes=item.has_prizes,
            min_team_size=item.min_team_size,
            max_team_size=item.max_team_size,
            eligibility_text=item.eligibility_text,
            registration_status=item.registration_status,
            event_status=item.event_status,
            verification_status=VerificationStatus.UNVERIFIED,
            last_verified_at=now,
            source_updated_at=getattr(item, "source_updated_at", None) or now,
            freshness_status=FreshnessStatus.VERIFIED.value,
            original_source_url=item.event_url or item.registration_url or item.source_url,
            change_history=[],
            themes=item.themes,
            technologies=item.technologies,
            created_at=now,
            updated_at=now,
        )
        db.add(hackathon)
        db.flush()  # Generate hackathon.id

        self._sync_stages(db, hackathon, item.stages, source, now, record_changes=False)
        self._upsert_hackathon_source(db, hackathon.id, source.id, item, now)
        return hackathon

    def _sync_stages(
        self,
        db: Session,
        hackathon: Hackathon,
        incoming_stages: List[NormalizedStage],
        source: Source,
        now: datetime,
        record_changes: bool = True,
    ) -> List[dict[str, Any]]:
        """Creates or updates HackathonStage rows and tracks deadline extensions."""
        if not incoming_stages:
            return []

        existing_stages = (
            db.query(HackathonStage)
            .filter_by(hackathon_id=hackathon.id)
            .order_by(HackathonStage.stage_order.asc())
            .all()
        )
        matched_ids: set[uuid.UUID] = set()
        stage_changes: List[dict[str, Any]] = []

        for inc in incoming_stages:
            inc_type = (
                inc.stage_type.value
                if isinstance(inc.stage_type, enum.Enum)
                else str(inc.stage_type)
            )
            inc_name_norm = inc.name.strip().lower()

            # Pass 1: Match by (stage_type, normalized_name)
            matched_stage: Optional[HackathonStage] = None
            for candidate in existing_stages:
                if candidate.id in matched_ids:
                    continue
                if (
                    candidate.stage_type == inc_type
                    and candidate.name.strip().lower() == inc_name_norm
                ):
                    matched_stage = candidate
                    break

            # Pass 2: Fallback match by (stage_type, stage_order) excluding generic OTHER
            if matched_stage is None and inc_type != StageType.OTHER.value:
                for candidate in existing_stages:
                    if candidate.id in matched_ids:
                        continue
                    if (
                        candidate.stage_type == inc_type
                        and candidate.stage_order == inc.stage_order
                    ):
                        matched_stage = candidate
                        break

            if matched_stage is not None:
                matched_ids.add(matched_stage.id)
                old_end = _normalize_dt(matched_stage.ends_at_utc)
                new_end = _normalize_dt(inc.ends_at_utc)
                dt_changed = old_end is not None and new_end is not None and old_end != new_end
                raw_changed = (
                    old_end is None
                    and new_end is None
                    and bool(matched_stage.raw_date_string)
                    and bool(inc.raw_date_string)
                    and matched_stage.raw_date_string.strip() != inc.raw_date_string.strip()
                )

                if record_changes and (dt_changed or raw_changed):
                    old_end_serialized = _serialize_change_value(matched_stage.ends_at_utc)
                    new_end_serialized = _serialize_change_value(inc.ends_at_utc)
                    ext_entry = {
                        "old_ends_at_utc": old_end_serialized,
                        "new_ends_at_utc": new_end_serialized,
                        "old_raw": matched_stage.raw_date_string,
                        "new_raw": inc.raw_date_string,
                        "changed_at": now.isoformat(),
                        "source_name": source.name,
                    }
                    ext_hist = list(matched_stage.extension_history or [])
                    ext_hist.append(ext_entry)
                    matched_stage.extension_history = ext_hist

                    stage_changes.append(
                        {
                            "changed_at": now.isoformat(),
                            "field": f"stage:{matched_stage.name}.ends_at_utc",
                            "old_value": old_end_serialized if dt_changed else matched_stage.raw_date_string,
                            "new_value": new_end_serialized if dt_changed else inc.raw_date_string,
                            "source": source.slug,
                        }
                    )

                # Non-destructive merge
                if inc.is_timezone_known:
                    if inc.starts_at_utc is not None:
                        matched_stage.starts_at_utc = inc.starts_at_utc
                    if inc.ends_at_utc is not None:
                        matched_stage.ends_at_utc = inc.ends_at_utc
                    matched_stage.is_timezone_known = True
                    if inc.confidence is not None:
                        matched_stage.confidence = inc.confidence
                elif matched_stage.confidence is None and inc.confidence is not None:
                    matched_stage.confidence = inc.confidence

                if inc.raw_date_string and (
                    not matched_stage.raw_date_string or inc.is_timezone_known or raw_changed
                ):
                    matched_stage.raw_date_string = inc.raw_date_string
                if inc.original_timezone and (
                    not matched_stage.original_timezone or inc.is_timezone_known
                ):
                    matched_stage.original_timezone = inc.original_timezone
                if inc.is_deadline:
                    matched_stage.is_deadline = True
                matched_stage.source_name = inc.source_name or source.name
                matched_stage.updated_at = now
            else:
                new_stage = HackathonStage(
                    hackathon_id=hackathon.id,
                    stage_type=inc_type,
                    name=inc.name,
                    stage_order=inc.stage_order,
                    is_deadline=inc.is_deadline,
                    raw_date_string=inc.raw_date_string,
                    starts_at_utc=inc.starts_at_utc,
                    ends_at_utc=inc.ends_at_utc,
                    original_timezone=inc.original_timezone,
                    display_timezone=inc.display_timezone or "Asia/Kolkata",
                    is_timezone_known=inc.is_timezone_known,
                    confidence=inc.confidence,
                    source_name=inc.source_name or source.name,
                    extension_history=[],
                    created_at=now,
                    updated_at=now,
                )
                db.add(new_stage)

        return stage_changes

    def _upsert_hackathon_source(
        self,
        db: Session,
        hackathon_id: uuid.UUID,
        source_id: uuid.UUID,
        item: NormalizedHackathon,
        now: datetime,
    ) -> HackathonSource:
        hs = (
            db.query(HackathonSource)
            .filter_by(hackathon_id=hackathon_id, source_id=source_id)
            .first()
        )
        if hs:
            hs.last_seen_at = now
            if item.external_id:
                hs.external_id = item.external_id
            if item.source_url:
                hs.source_url = item.source_url
            if item.raw_data:
                hs.raw_data = item.raw_data
        else:
            hs = HackathonSource(
                hackathon_id=hackathon_id,
                source_id=source_id,
                external_id=item.external_id,
                source_url=item.source_url,
                raw_data=item.raw_data,
                last_seen_at=now,
                created_at=now,
            )
            db.add(hs)
        return hs
