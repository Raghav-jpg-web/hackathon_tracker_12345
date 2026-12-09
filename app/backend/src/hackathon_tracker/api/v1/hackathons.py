"""Public hackathon discovery API endpoints.

Provides read-only access for anyone to browse, search, filter, and inspect
collected hackathons without requiring authentication.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from hackathon_tracker.core.security import verify_owner_api_key
from hackathon_tracker.database.models.enums import (
    EventStatus,
    FreshnessStatus,
    IndiaRelevanceCategory,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.user import UserPreference
from hackathon_tracker.database.session import get_session
from hackathon_tracker.schemas.common import PagedResponse
from hackathon_tracker.schemas.follow import FollowRequest, FollowResponse
from hackathon_tracker.schemas.hackathon import (
    FilterOptionsResponse,
    HackathonResponse,
    HackathonSummary,
)
from hackathon_tracker.schemas.match import EligibilityEvaluationResponse
from hackathon_tracker.services.calendar_service import (
    CalendarService,
    NoVerifiedCalendarDatesError,
)
from hackathon_tracker.services.discovery_service import DiscoveryService
from hackathon_tracker.services.eligibility_service import EligibilityService
from hackathon_tracker.services.follow_service import FollowService
from hackathon_tracker.services.preferences_service import PreferencesService

router = APIRouter(
    prefix="/hackathons",
    tags=["Public Discovery"],
)


@router.get(
    "",
    response_model=PagedResponse[HackathonSummary],
    summary="Browse and search hackathons",
    description="Public read-only search and filtering with pagination and deadline sorting.",
)
def list_hackathons(
    q: str | None = Query(None, description="Keyword search in title, description, organizer, themes"),
    country: str | None = Query(None, description="Filter by country name or code"),
    location: str | None = Query(None, description="Filter by city, state, or location"),
    india_relevance: IndiaRelevanceCategory | None = Query(
        None,
        description="Filter by India relevance: INDIA_BASED, INDIA_ACCESSIBLE, or UNKNOWN",
    ),
    participation_mode: ParticipationMode | None = Query(None, description="online, offline, or hybrid"),
    event_status: EventStatus | None = Query(None, description="upcoming, ongoing, or ended"),
    registration_status: RegistrationStatus | None = Query(None, description="open, closed, or upcoming"),
    theme: str | None = Query(None, description="Filter by theme tag (e.g. AI, Climate)"),
    technology: str | None = Query(None, description="Filter by tech stack tag (e.g. Python, React)"),
    registration_deadline_from: datetime | None = Query(None, description="Registration deadline start"),
    registration_deadline_to: datetime | None = Query(None, description="Registration deadline end"),
    event_starts_from: datetime | None = Query(None, description="Event start date minimum"),
    event_starts_to: datetime | None = Query(None, description="Event start date maximum"),
    team_size: int | None = Query(None, ge=1, description="Ensure hackathon allows this specific team size"),
    min_team_size: int | None = Query(None, ge=1, description="Minimum team size requirement"),
    max_team_size: int | None = Query(None, ge=1, description="Maximum team size limit"),
    verification_status: VerificationStatus | None = Query(None, description="Filter by verification confidence"),
    freshness_status: FreshnessStatus | None = Query(None, description="Filter by data freshness status"),
    is_timezone_known: bool | None = Query(None, description="Filter by verified vs unverified timezone"),
    sort_by: str = Query("deadline_asc", pattern="^(deadline_asc|deadline_desc|starts_at_asc|created_at_desc|title_asc)$"),
    page: int = Query(1, ge=1, description="Page number (starting at 1)"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    db: Session = Depends(get_session),
) -> PagedResponse[HackathonSummary]:
    """Retrieves paginated hackathon summaries matching applied search and filter criteria."""
    service = DiscoveryService(db)
    return service.search_hackathons(
        q=q,
        country=country,
        location=location,
        india_relevance=india_relevance,
        participation_mode=participation_mode,
        event_status=event_status,
        registration_status=registration_status,
        theme=theme,
        technology=technology,
        registration_deadline_from=registration_deadline_from,
        registration_deadline_to=registration_deadline_to,
        event_starts_from=event_starts_from,
        event_starts_to=event_starts_to,
        team_size=team_size,
        min_team_size=min_team_size,
        max_team_size=max_team_size,
        verification_status=verification_status,
        freshness_status=freshness_status,
        is_timezone_known=is_timezone_known,
        sort_by=sort_by,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/filters",
    response_model=FilterOptionsResponse,
    summary="Get available filter options",
    description="Aggregates distinct categories, countries, modes, and tags currently in the database.",
)
def get_filters(
    db: Session = Depends(get_session),
) -> FilterOptionsResponse:
    """Returns dynamic available filter options for frontend dropdowns and filter bars."""
    service = DiscoveryService(db)
    return service.get_filter_options()


@router.get(
    "/following",
    response_model=PagedResponse[FollowResponse],
    summary="List followed hackathons",
    description="Returns all hackathons currently followed/bookmarked by the owner.",
    dependencies=[Depends(verify_owner_api_key)],
)
def list_followed_hackathons(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    db: Session = Depends(get_session),
) -> PagedResponse[FollowResponse]:
    """Lists followed hackathons for the authenticated owner."""
    service = FollowService(db)
    return service.get_followed_hackathons(page=page, page_size=page_size)


@router.get(
    "/following/calendar.ics",
    summary="Export followed hackathons calendar (.ics)",
    description="Exports deduplicated RFC 5545 VEVENTs for all followed hackathons with verified timezones.",
    dependencies=[Depends(verify_owner_api_key)],
)
def export_followed_hackathons_calendar(
    db: Session = Depends(get_session),
) -> Response:
    """Exports followed hackathons calendar for the authenticated owner."""
    ics_body = CalendarService(db).export_followed_hackathons_ics()
    return Response(
        content=ics_body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="followed-hackathons.ics"',
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/{hackathon_id}/follow",
    response_model=FollowResponse,
    summary="Follow a hackathon",
    description="Bookmarks a hackathon and automatically schedules deadline reminders if registration deadline is verified.",
    dependencies=[Depends(verify_owner_api_key)],
)
def follow_hackathon(
    hackathon_id: uuid.UUID,
    payload: FollowRequest | None = None,
    db: Session = Depends(get_session),
) -> FollowResponse:
    """Follows a hackathon for the authenticated owner."""
    service = FollowService(db)
    try:
        notes = payload.notes if payload else None
        return service.follow_hackathon(hackathon_id, notes=notes)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err


@router.post(
    "/{hackathon_id}/unfollow",
    response_model=FollowResponse,
    summary="Unfollow a hackathon",
    description="Removes a bookmark and cancels any pending reminder notifications.",
    dependencies=[Depends(verify_owner_api_key)],
)
def unfollow_hackathon(
    hackathon_id: uuid.UUID,
    db: Session = Depends(get_session),
) -> FollowResponse:
    """Unfollows a hackathon for the authenticated owner."""
    service = FollowService(db)
    try:
        return service.unfollow_hackathon(hackathon_id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err


@router.get(
    "/{hackathon_id}/eligibility",
    response_model=EligibilityEvaluationResponse,
    summary="Evaluate owner eligibility for a hackathon",
    description="Deterministically evaluates the authenticated owner's eligibility for a hackathon without exposing private profile fields.",
    dependencies=[Depends(verify_owner_api_key)],
)
def evaluate_hackathon_eligibility(
    hackathon_id: uuid.UUID,
    db: Session = Depends(get_session),
) -> EligibilityEvaluationResponse:
    """Evaluates deterministic owner eligibility for a single hackathon."""
    stmt = (
        select(Hackathon)
        .options(selectinload(Hackathon.stages))
        .where(Hackathon.id == hackathon_id)
    )
    hackathon = db.scalar(stmt)
    if not hackathon:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hackathon with ID '{hackathon_id}' was not found.",
        )

    pref_service = PreferencesService(db)
    owner = pref_service.get_or_create_owner()
    preference = db.scalar(select(UserPreference).where(UserPreference.user_id == owner.id))

    elig_status, reasons = EligibilityService().evaluate(hackathon, preference)
    return EligibilityEvaluationResponse(
        hackathon_id=hackathon.id,
        eligibility_status=elig_status,
        eligibility_confidence=reasons.get("confidence_score"),
        eligibility_confidence_level=reasons.get("confidence_level"),
        summary=reasons.get("summary", ""),
        evidence=reasons.get("evidence", []),
        eligibility_reasons=reasons,
        evaluated_at=datetime.now(UTC),
    )


@router.get(
    "/{hackathon_id}/calendar.ics",
    summary="Export hackathon calendar (.ics)",
    description="Public RFC 5545 calendar export for verified-timezone dates and stages of a hackathon.",
)
def export_hackathon_calendar(
    hackathon_id: uuid.UUID,
    db: Session = Depends(get_session),
) -> Response:
    """Exports verified-timezone stages and deadlines for a single hackathon as `.ics`."""
    try:
        ics_body, safe_name = CalendarService(db).export_hackathon_ics(hackathon_id)
    except LookupError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(err),
        ) from err
    except NoVerifiedCalendarDatesError as err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(err),
        ) from err
    return Response(
        content=ics_body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}.ics"',
        },
    )


@router.get(
    "/{hackathon_id}",
    response_model=HackathonResponse,
    summary="Get hackathon details",
    description="Returns full information, URLs, prizes, rules, and verification provenance for a hackathon.",
)
def get_hackathon_detail(
    hackathon_id: uuid.UUID,
    db: Session = Depends(get_session),
) -> HackathonResponse:
    """Retrieves a single hackathon by its unique UUID."""
    service = DiscoveryService(db)
    result = service.get_hackathon_by_id(hackathon_id)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hackathon with ID '{hackathon_id}' was not found.",
        )
    return result
