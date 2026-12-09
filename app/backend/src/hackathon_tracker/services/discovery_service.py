"""Public hackathon discovery, search, filtering, and aggregation service.

Encapsulates all database querying, search filtering, and pagination logic
for read-only public hackathon discovery.
"""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any, List, Optional, Sequence, Tuple
import uuid

from sqlalchemy import (
    Select,
    String,
    Text,
    and_,
    cast,
    desc,
    distinct,
    func,
    or_,
    select,
)
from sqlalchemy.orm import Session, selectinload

from hackathon_tracker.database.models.enums import (
    EventStatus,
    FreshnessStatus,
    IndiaRelevanceCategory,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.schemas.common import PagedResponse
from hackathon_tracker.schemas.hackathon import (
    FilterOptionsResponse,
    HackathonResponse,
    HackathonSummary,
)


class DiscoveryService:
    """Service providing search, filter, and detail lookup for public hackathons."""

    def __init__(self, db: Session):
        self.db = db

    def search_hackathons(
        self,
        q: Optional[str] = None,
        country: Optional[str] = None,
        location: Optional[str] = None,
        india_relevance: Optional[IndiaRelevanceCategory] = None,
        participation_mode: Optional[ParticipationMode] = None,
        event_status: Optional[EventStatus] = None,
        registration_status: Optional[RegistrationStatus] = None,
        theme: Optional[str] = None,
        technology: Optional[str] = None,
        registration_deadline_from: Optional[datetime] = None,
        registration_deadline_to: Optional[datetime] = None,
        event_starts_from: Optional[datetime] = None,
        event_starts_to: Optional[datetime] = None,
        team_size: Optional[int] = None,
        min_team_size: Optional[int] = None,
        max_team_size: Optional[int] = None,
        verification_status: Optional[VerificationStatus] = None,
        freshness_status: Optional[FreshnessStatus] = None,
        is_timezone_known: Optional[bool] = None,
        sort_by: str = "deadline_asc",
        page: int = 1,
        page_size: int = 20,
    ) -> PagedResponse[HackathonSummary]:
        """Queries hackathons with multiple filters, sorting, and pagination."""
        query = select(Hackathon)
        filters = []

        # 1. Verification & Freshness status
        if verification_status is not None:
            filters.append(Hackathon.verification_status == verification_status)
        if freshness_status is not None:
            filters.append(Hackathon.freshness_status == freshness_status.value)

        # 2. Free-text search across title, description, organizer, themes, technologies
        if q and q.strip():
            term = f"%{q.strip()}%"
            filters.append(
                or_(
                    Hackathon.title.ilike(term),
                    Hackathon.description.ilike(term),
                    Hackathon.organizer.ilike(term),
                    cast(Hackathon.themes, Text).ilike(term),
                    cast(Hackathon.technologies, Text).ilike(term),
                )
            )

        # 3. Location & Country (searches both country and location fields)
        if country and country.strip():
            c_term = f"%{country.strip()}%"
            filters.append(
                or_(
                    Hackathon.country.ilike(c_term),
                    Hackathon.location.ilike(c_term),
                )
            )
        if location and location.strip():
            loc_term = f"%{location.strip()}%"
            filters.append(
                or_(
                    Hackathon.location.ilike(loc_term),
                    Hackathon.city.ilike(loc_term),
                    Hackathon.state_or_province.ilike(loc_term),
                )
            )
        if india_relevance is not None:
            filters.append(Hackathon.india_relevance_category == india_relevance.value)

        # 4. Participation Mode & Status
        if participation_mode is not None:
            filters.append(Hackathon.participation_mode == participation_mode)
        if event_status is not None:
            filters.append(Hackathon.event_status == event_status)
        if registration_status is not None:
            filters.append(Hackathon.registration_status == registration_status)

        # 5. Themes & Technologies
        if theme and theme.strip():
            filters.append(cast(Hackathon.themes, Text).ilike(f"%{theme.strip()}%"))
        if technology and technology.strip():
            filters.append(cast(Hackathon.technologies, Text).ilike(f"%{technology.strip()}%"))

        # 6. Date Ranges
        if registration_deadline_from is not None:
            filters.append(Hackathon.registration_deadline >= registration_deadline_from)
        if registration_deadline_to is not None:
            filters.append(Hackathon.registration_deadline <= registration_deadline_to)
        if event_starts_from is not None:
            filters.append(Hackathon.event_starts_at >= event_starts_from)
        if event_starts_to is not None:
            filters.append(Hackathon.event_starts_at <= event_starts_to)

        # 7. Team Sizes
        if team_size is not None:
            filters.append(
                and_(
                    or_(Hackathon.min_team_size.is_(None), Hackathon.min_team_size <= team_size),
                    or_(Hackathon.max_team_size.is_(None), Hackathon.max_team_size >= team_size),
                )
            )
        if min_team_size is not None:
            filters.append(
                or_(Hackathon.min_team_size.is_(None), Hackathon.min_team_size >= min_team_size)
            )
        if max_team_size is not None:
            filters.append(
                or_(Hackathon.max_team_size.is_(None), Hackathon.max_team_size <= max_team_size)
            )

        # 8. Timezone uncertainty filter
        if is_timezone_known is not None:
            filters.append(Hackathon.is_timezone_known == is_timezone_known)

        # Apply all active filters
        if filters:
            query = query.where(and_(*filters))

        # Count total matching rows
        count_stmt = select(func.count()).select_from(query.subquery())
        total = self.db.scalar(count_stmt) or 0

        # Sorting
        if sort_by == "deadline_asc":
            # Nearest deadline first, nulls last
            query = query.order_by(Hackathon.registration_deadline.asc().nullslast(), Hackathon.created_at.desc())
        elif sort_by == "deadline_desc":
            query = query.order_by(Hackathon.registration_deadline.desc().nullslast())
        elif sort_by == "starts_at_asc":
            query = query.order_by(Hackathon.event_starts_at.asc().nullslast())
        elif sort_by == "created_at_desc":
            query = query.order_by(Hackathon.created_at.desc())
        elif sort_by == "title_asc":
            query = query.order_by(Hackathon.title.asc())
        else:
            query = query.order_by(Hackathon.registration_deadline.asc().nullslast())

        # Pagination
        offset = (page - 1) * page_size
        paged_query = query.offset(offset).limit(page_size)
        records = self.db.scalars(paged_query).all()

        items = [HackathonSummary.model_validate(r) for r in records]
        total_pages = math.ceil(total / page_size) if total > 0 else 0

        return PagedResponse[HackathonSummary](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_hackathon_by_id(self, hackathon_id: uuid.UUID) -> Optional[HackathonResponse]:
        """Retrieves a single hackathon by ID with full details."""
        stmt = (
            select(Hackathon)
            .options(selectinload(Hackathon.sources), selectinload(Hackathon.stages))
            .where(Hackathon.id == hackathon_id)
        )
        record = self.db.scalar(stmt)
        if not record:
            return None
        return HackathonResponse.model_validate(record)

    def get_filter_options(self) -> FilterOptionsResponse:
        """Aggregates distinct available filter choices dynamically from active database records."""
        base_filter = Hackathon.event_status != EventStatus.CANCELLED

        # Distinct countries: Curated strictly for India as a whole (no foreign hubs or regional fragmentation)
        country_stmt = (
            select(Hackathon.country)
            .distinct()
            .where(base_filter, Hackathon.country.isnot(None), Hackathon.country != "")
            .order_by(Hackathon.country)
        )
        db_countries = [c for c in self.db.scalars(country_stmt).all() if c]
        countries = sorted(list(set(db_countries) | {"India"}))

        # Total active hackathons
        active_count_stmt = select(func.count(Hackathon.id)).where(
            base_filter,
            Hackathon.event_status != EventStatus.COMPLETED,
        )
        total_active = self.db.scalar(active_count_stmt) or 0

        # Participation modes from enum
        participation_modes = [m.value for m in ParticipationMode if m != ParticipationMode.UNKNOWN]

        # Event statuses from enum
        event_statuses = [s.value for s in EventStatus if s != EventStatus.UNKNOWN]

        # Registration statuses from enum
        reg_statuses = [s.value for s in RegistrationStatus if s != RegistrationStatus.UNKNOWN]

        # Aggregate unique themes and technologies from records
        tag_records = self.db.execute(
            select(Hackathon.themes, Hackathon.technologies).where(base_filter)
        ).all()

        unique_themes: set[str] = set()
        unique_tech: set[str] = set()
        for t_list, tech_list in tag_records:
            if isinstance(t_list, list):
                for item in t_list:
                    if isinstance(item, str) and item.strip():
                        unique_themes.add(item.strip())
            if isinstance(tech_list, list):
                for item in tech_list:
                    if isinstance(item, str) and item.strip():
                        unique_tech.add(item.strip())

        return FilterOptionsResponse(
            countries=sorted(countries),
            india_relevance_categories=[c.value for c in IndiaRelevanceCategory],
            participation_modes=sorted(participation_modes),
            themes=sorted(unique_themes),
            technologies=sorted(unique_tech),
            event_statuses=sorted(event_statuses),
            registration_statuses=sorted(reg_statuses),
            total_active_hackathons=total_active,
        )
