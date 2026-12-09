"""Service for following and unfollowing hackathons.

Handles owner hackathon bookmarks and synchronizes deadline reminders.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Optional
import uuid

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from hackathon_tracker.database.models.enums import NotificationStatus
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.notification import Notification
from hackathon_tracker.database.models.social import UserHackathon
from hackathon_tracker.schemas.common import PagedResponse
from hackathon_tracker.schemas.follow import FollowResponse
from hackathon_tracker.services.preferences_service import PreferencesService


class FollowService:
    """Manages bookmarking/following hackathons and associated reminders."""

    def __init__(self, db: Session):
        self.db = db
        self.preferences_service = PreferencesService(db)

    def follow_hackathon(self, hackathon_id: uuid.UUID, notes: Optional[str] = None) -> FollowResponse:
        """Marks a hackathon as followed by the owner (idempotent)."""
        # 1. Verify hackathon exists
        hackathon = self.db.scalar(select(Hackathon).where(Hackathon.id == hackathon_id))
        if not hackathon:
            raise ValueError(f"Hackathon with ID '{hackathon_id}' not found.")

        owner = self.preferences_service.get_or_create_owner()
        now_utc = datetime.now(timezone.utc)

        # 2. Check for existing follow record
        stmt = select(UserHackathon).where(
            UserHackathon.user_id == owner.id,
            UserHackathon.hackathon_id == hackathon_id,
        )
        follow = self.db.scalar(stmt)

        if follow:
            follow.is_following = True
            follow.followed_at = now_utc
            if notes is not None:
                follow.notes = notes
        else:
            follow = UserHackathon(
                id=uuid.uuid4(),
                user_id=owner.id,
                hackathon_id=hackathon_id,
                is_following=True,
                notes=notes,
                followed_at=now_utc,
                created_at=now_utc,
            )
            self.db.add(follow)

        self.db.commit()
        self.db.refresh(follow)

        # 3. Schedule reminders if timezone and deadline are known
        from hackathon_tracker.services.notification_service import NotificationService
        notification_service = NotificationService(self.db)
        notification_service.schedule_deadline_reminders(hackathon_id=hackathon.id)

        return FollowResponse.model_validate(follow)

    def unfollow_hackathon(self, hackathon_id: uuid.UUID) -> FollowResponse:
        """Marks a hackathon as unfollowed and cancels pending reminders."""
        hackathon = self.db.scalar(select(Hackathon).where(Hackathon.id == hackathon_id))
        if not hackathon:
            raise ValueError(f"Hackathon with ID '{hackathon_id}' not found.")

        owner = self.preferences_service.get_or_create_owner()

        stmt = select(UserHackathon).where(
            UserHackathon.user_id == owner.id,
            UserHackathon.hackathon_id == hackathon_id,
        )
        follow = self.db.scalar(stmt)

        if not follow:
            # Create an unfollowed record so response is uniform
            follow = UserHackathon(
                id=uuid.uuid4(),
                user_id=owner.id,
                hackathon_id=hackathon_id,
                is_following=False,
                followed_at=datetime.now(timezone.utc),
                created_at=datetime.now(timezone.utc),
            )
            self.db.add(follow)
        else:
            follow.is_following = False

        # Cancel any pending reminders for this hackathon
        pending_stmt = select(Notification).where(
            Notification.user_id == owner.id,
            Notification.hackathon_id == hackathon_id,
            Notification.status == NotificationStatus.PENDING.value,
        )
        pending_notifications = self.db.scalars(pending_stmt).all()
        for notif in pending_notifications:
            notif.status = NotificationStatus.CANCELLED.value

        self.db.commit()
        self.db.refresh(follow)
        return FollowResponse.model_validate(follow)

    def get_followed_hackathons(self, page: int = 1, page_size: int = 20) -> PagedResponse[FollowResponse]:
        """Lists all hackathons currently followed by the owner."""
        owner = self.preferences_service.get_or_create_owner()

        query = (
            select(UserHackathon)
            .join(Hackathon, UserHackathon.hackathon_id == Hackathon.id)
            .where(
                UserHackathon.user_id == owner.id,
                UserHackathon.is_following.is_(True),
            )
            .order_by(desc(UserHackathon.followed_at))
        )

        count_stmt = select(func.count()).select_from(query.subquery())
        total = self.db.scalar(count_stmt) or 0

        offset = (page - 1) * page_size
        results = self.db.scalars(query.offset(offset).limit(page_size)).all()

        items = [FollowResponse.model_validate(f) for f in results]
        total_pages = math.ceil(total / page_size) if total > 0 else 0

        return PagedResponse[FollowResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )
