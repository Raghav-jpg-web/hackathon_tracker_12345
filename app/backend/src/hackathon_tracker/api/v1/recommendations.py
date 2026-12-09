"""Protected owner recommendation and matching API endpoints.

Provides personalized hackathon scoring, eligibility breakdown, and explanations
tailored to the owner's profile and skills.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from hackathon_tracker.core.security import verify_owner_api_key
from hackathon_tracker.database.models.enums import EligibilityStatus
from hackathon_tracker.database.session import get_session
from hackathon_tracker.schemas.common import PagedResponse
from hackathon_tracker.schemas.match import (
    RecommendationRefreshResponse,
    RecommendationResponse,
)
from hackathon_tracker.services.matching_service import MatchingService

router = APIRouter(
    prefix="/recommendations",
    tags=["Owner (Protected)"],
    dependencies=[Depends(verify_owner_api_key)],
)


@router.get(
    "",
    response_model=PagedResponse[RecommendationResponse],
    summary="List personalized hackathon recommendations",
    description="Returns ranked hackathons evaluated against the owner's preferences with match scores and eligibility.",
)
def list_recommendations(
    eligibility_status: EligibilityStatus | None = Query(
        None,
        description="Filter by eligible, ineligible, unknown, or requires_manual_verification",
    ),
    min_score: float = Query(0.0, ge=0.0, le=1.0, description="Minimum relevance score threshold"),
    sort_by: str = Query("score_desc", pattern="^(score_desc|deadline_asc|created_at_desc)$"),
    page: int = Query(1, ge=1, description="Page number (starting at 1)"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    db: Session = Depends(get_session),
) -> PagedResponse[RecommendationResponse]:
    """Retrieves paginated recommendations for the authenticated owner."""
    service = MatchingService(db)
    return service.get_recommendations(
        eligibility_status=eligibility_status,
        min_score=min_score,
        sort_by=sort_by,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/refresh",
    response_model=RecommendationRefreshResponse,
    summary="Recalculate all hackathon matches",
    description="Re-evaluates every active hackathon against the owner's current preferences.",
)
def refresh_recommendations(
    db: Session = Depends(get_session),
) -> RecommendationRefreshResponse:
    """Triggers batch re-calculation of eligibility, relevance scoring, and explanations."""
    service = MatchingService(db)
    return service.refresh_recommendations()


@router.get(
    "/{recommendation_id}",
    response_model=RecommendationResponse,
    summary="Get recommendation detail",
    description="Returns the full scoring breakdown, eligibility reasons, and AI explanation for a recommendation.",
)
def get_recommendation_detail(
    recommendation_id: uuid.UUID,
    db: Session = Depends(get_session),
) -> RecommendationResponse:
    """Retrieves a single recommendation item by its UUID."""
    service = MatchingService(db)
    res = service.get_recommendation_by_id(recommendation_id)
    if not res:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Recommendation with ID '{recommendation_id}' was not found.",
        )
    return res
