"""Protected owner preferences API endpoints.

Allows the owner to inspect and update their personal matching profile and criteria.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from hackathon_tracker.core.security import verify_owner_api_key
from hackathon_tracker.database.session import get_session
from hackathon_tracker.schemas.user import UserPreferenceResponse, UserPreferenceUpdate
from hackathon_tracker.services.preferences_service import PreferencesService

router = APIRouter(
    prefix="/preferences",
    tags=["Owner (Protected)"],
    dependencies=[Depends(verify_owner_api_key)],
)


@router.get(
    "",
    response_model=UserPreferenceResponse,
    summary="Get owner preferences",
    description="Returns the owner's saved matching and eligibility preferences.",
)
def get_preferences(
    db: Session = Depends(get_session),
) -> UserPreferenceResponse:
    """Retrieves owner preferences."""
    service = PreferencesService(db)
    return service.get_owner_preferences()


@router.put(
    "",
    response_model=UserPreferenceResponse,
    summary="Update owner preferences",
    description="Updates the owner's skills, themes, country, education, student/college profile, and team size preferences.",
)
def update_preferences(
    update_data: UserPreferenceUpdate,
    db: Session = Depends(get_session),
) -> UserPreferenceResponse:
    """Updates owner preferences."""
    service = PreferencesService(db)
    try:
        return service.update_owner_preferences(update_data)
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(err),
        ) from err
