"""Protected notification preferences and history API endpoints.

Allows the owner to configure reminder schedules, inspect delivery logs,
and manually trigger dispatch routines.
"""

from __future__ import annotations

from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from hackathon_tracker.core.security import verify_owner_api_key
from hackathon_tracker.database.session import get_session
from hackathon_tracker.schemas.common import PagedResponse
from hackathon_tracker.schemas.notification import (
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
    NotificationResponse,
)
from hackathon_tracker.services.notification_service import NotificationService

router = APIRouter(
    prefix="/notifications",
    tags=["Notifications (Protected)"],
    dependencies=[Depends(verify_owner_api_key)],
)


@router.get(
    "/preferences",
    response_model=NotificationPreferenceResponse,
    summary="Get notification preferences",
    description="Returns owner notification settings including email toggle and reminder intervals.",
)
def get_notification_preferences(
    db: Session = Depends(get_session),
) -> NotificationPreferenceResponse:
    """Retrieves owner notification preferences."""
    service = NotificationService(db)
    return service.get_preferences()


@router.put(
    "/preferences",
    response_model=NotificationPreferenceResponse,
    summary="Update notification preferences",
    description="Updates reminder toggles (7-day, 3-day, 1-day) and email enablement.",
)
def update_notification_preferences(
    update_data: NotificationPreferenceUpdate,
    db: Session = Depends(get_session),
) -> NotificationPreferenceResponse:
    """Updates owner notification preferences."""
    service = NotificationService(db)
    return service.update_preferences(update_data)


@router.get(
    "/history",
    response_model=PagedResponse[NotificationResponse],
    summary="List notification history",
    description="Returns paginated log of all scheduled, sent, and failed notifications.",
)
def get_notification_history(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    db: Session = Depends(get_session),
) -> PagedResponse[NotificationResponse]:
    """Lists notification records."""
    service = NotificationService(db)
    return service.get_notification_history(page=page, page_size=page_size)


@router.post(
    "/dispatch",
    summary="Trigger immediate notification dispatch",
    description="Finds all due pending reminders and dispatches them via the configured email provider.",
)
def dispatch_notifications(
    max_batch: int = Query(50, ge=1, le=200, description="Maximum notifications to dispatch"),
    db: Session = Depends(get_session),
) -> dict[str, int]:
    """Manually triggers batch dispatch of pending reminders."""
    service = NotificationService(db)
    sent = service.dispatch_pending_notifications(max_batch=max_batch)
    return {"dispatched_count": sent}


@router.post(
    "/schedule",
    summary="Trigger deadline reminder scheduling",
    description="Evaluates followed hackathons and schedules reminders for verified deadlines.",
)
def schedule_reminders(
    hackathon_id: Optional[uuid.UUID] = Query(None, description="Optional specific hackathon to schedule"),
    db: Session = Depends(get_session),
) -> dict[str, int]:
    """Manually triggers scheduling scan for followed hackathons."""
    service = NotificationService(db)
    scheduled = service.schedule_deadline_reminders(hackathon_id=hackathon_id)
    return {"scheduled_count": scheduled}
