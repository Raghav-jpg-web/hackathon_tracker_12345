"""Notification service managing reminder scheduling, dispatch, and preferences.

Enforces:
- Strict timezone verification rule: unverified timezone deadlines are NEVER scheduled.
- Idempotency and deduplication via UniqueConstraint(user_id, hackathon_id, notification_type).
- Safe retry handling with failure isolation.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import math
from typing import List, Optional, Tuple
import uuid

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from hackathon_tracker.database.models.enums import (
    NotificationChannel,
    NotificationStatus,
    NotificationType,
)
from hackathon_tracker.database.models.hackathon import Hackathon, HackathonStage
from hackathon_tracker.database.models.notification import Notification
from hackathon_tracker.database.models.social import UserHackathon
from hackathon_tracker.database.models.user import NotificationPreference, User
from hackathon_tracker.schemas.common import PagedResponse
from hackathon_tracker.schemas.notification import (
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
    NotificationResponse,
)
from hackathon_tracker.services.email_provider import BaseEmailProvider, get_email_provider
from hackathon_tracker.services.preferences_service import PreferencesService

logger = logging.getLogger(__name__)


class NotificationService:
    """Service handling deadline reminders, notification preferences, and email dispatching."""

    def __init__(self, db: Session, email_provider: Optional[BaseEmailProvider] = None):
        self.db = db
        self.email_provider = email_provider or get_email_provider()
        self.preferences_service = PreferencesService(db)

    @staticmethod
    def is_hackathon_deadline_safe(hackathon: Optional[Hackathon]) -> bool:
        """Returns True iff hackathon has a verified timezone and non-null registration deadline."""
        return bool(
            hackathon is not None
            and hackathon.is_timezone_known
            and hackathon.registration_deadline is not None
        )

    @staticmethod
    def resolve_stage_deadline_utc(stage: Optional[HackathonStage]) -> Optional[datetime]:
        """Returns the UTC deadline datetime for a stage only if timezone-verified and marked as deadline."""
        if stage is None or not stage.is_timezone_known or not stage.is_deadline:
            return None
        dt = stage.ends_at_utc or stage.starts_at_utc
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    @classmethod
    def is_stage_deadline_safe(cls, stage: Optional[HackathonStage]) -> bool:
        """Returns True iff the stage represents a deadline with a verified UTC timestamp."""
        return cls.resolve_stage_deadline_utc(stage) is not None

    @classmethod
    def get_schedulable_stage_deadlines(
        cls, hackathon: Hackathon
    ) -> List[Tuple[HackathonStage, datetime]]:
        """Evaluates hackathon stages and returns only stages safe for reminder scheduling."""
        schedulable: List[Tuple[HackathonStage, datetime]] = []
        for stage in list(getattr(hackathon, "stages", None) or []):
            deadline_utc = cls.resolve_stage_deadline_utc(stage)
            if deadline_utc is not None:
                schedulable.append((stage, deadline_utc))
            elif stage.is_deadline:
                logger.info(
                    "Blocking unsafe stage reminder for hackathon '%s' stage '%s': is_timezone_known=%s, ends_at_utc=%s.",
                    hackathon.title,
                    stage.name,
                    stage.is_timezone_known,
                    stage.ends_at_utc,
                )
        return schedulable

    def get_or_create_preferences(self) -> NotificationPreference:
        """Finds or creates default notification preferences for the owner."""
        owner = self.preferences_service.get_or_create_owner()
        stmt = select(NotificationPreference).where(NotificationPreference.user_id == owner.id)
        pref = self.db.scalar(stmt)
        if not pref:
            pref = NotificationPreference(
                id=uuid.uuid4(),
                user_id=owner.id,
                email_enabled=True,
                reminder_7_days=True,
                reminder_3_days=True,
                reminder_1_day=True,
            )
            self.db.add(pref)
            self.db.commit()
            self.db.refresh(pref)
        return pref

    def get_preferences(self) -> NotificationPreferenceResponse:
        """Retrieves owner notification preferences."""
        pref = self.get_or_create_preferences()
        return NotificationPreferenceResponse.model_validate(pref)

    def update_preferences(self, update_data: NotificationPreferenceUpdate) -> NotificationPreferenceResponse:
        """Updates owner notification settings."""
        pref = self.get_or_create_preferences()

        if update_data.email_enabled is not None:
            pref.email_enabled = update_data.email_enabled
        if update_data.reminder_7_days is not None:
            pref.reminder_7_days = update_data.reminder_7_days
        if update_data.reminder_3_days is not None:
            pref.reminder_3_days = update_data.reminder_3_days
        if update_data.reminder_1_day is not None:
            pref.reminder_1_day = update_data.reminder_1_day

        self.db.commit()
        self.db.refresh(pref)
        return NotificationPreferenceResponse.model_validate(pref)

    def schedule_deadline_reminders(self, hackathon_id: Optional[uuid.UUID] = None) -> int:
        """
        Schedules 7d, 3d, and 1d reminders for followed hackathons.
        
        Strict Rule: Never schedules reminders if hackathon deadline timezone is unverified.
        """
        owner = self.preferences_service.get_or_create_owner()
        pref = self.get_or_create_preferences()

        if not pref.email_enabled:
            logger.info("Owner email notifications are disabled. Skipping reminder scheduling.")
            return 0

        # Query followed hackathons
        query = (
            select(Hackathon)
            .join(UserHackathon, UserHackathon.hackathon_id == Hackathon.id)
            .where(
                UserHackathon.user_id == owner.id,
                UserHackathon.is_following.is_(True),
            )
        )
        if hackathon_id:
            query = query.where(Hackathon.id == hackathon_id)

        followed_hackathons = self.db.scalars(query).all()
        now_utc = datetime.now(timezone.utc)
        created_count = 0

        for h in followed_hackathons:
            # 1. STRICT TIMEZONE & DEADLINE SAFETY CHECK
            if not self.is_hackathon_deadline_safe(h):
                logger.info(
                    "Skipping deadline reminder for '%s': unsafe deadline (is_timezone_known=%s, registration_deadline=%s).",
                    h.title,
                    h.is_timezone_known,
                    h.registration_deadline,
                )
                continue

            deadline = h.registration_deadline
            # Ensure deadline is timezone-aware
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)

            # Windows configuration: (type, days_delta, pref_enabled)
            reminders_config: List[Tuple[str, int, bool]] = [
                (NotificationType.DEADLINE_7D.value, 7, pref.reminder_7_days),
                (NotificationType.DEADLINE_3D.value, 3, pref.reminder_3_days),
                (NotificationType.DEADLINE_1D.value, 1, pref.reminder_1_day),
            ]

            for notif_type, days_before, is_enabled in reminders_config:
                if not is_enabled:
                    continue

                scheduled_time = deadline - timedelta(days=days_before)

                # Skip if deadline has already completely passed
                if now_utc > deadline:
                    continue

                # Check if notification already exists (idempotency)
                existing = self.db.scalar(
                    select(Notification).where(
                        Notification.user_id == owner.id,
                        Notification.hackathon_id == h.id,
                        Notification.notification_type == notif_type,
                    )
                )

                if not existing:
                    notif = Notification(
                        id=uuid.uuid4(),
                        user_id=owner.id,
                        hackathon_id=h.id,
                        notification_type=notif_type,
                        channel=NotificationChannel.EMAIL.value,
                        scheduled_at=scheduled_time,
                        status=NotificationStatus.PENDING.value,
                        attempt_count=0,
                        payload={
                            "hackathon_title": h.title,
                            "registration_deadline": deadline.isoformat(),
                            "days_remaining": days_before,
                            "event_url": h.event_url or h.registration_url,
                        },
                        created_at=now_utc,
                        updated_at=now_utc,
                    )
                    self.db.add(notif)
                    created_count += 1

        if created_count > 0:
            self.db.commit()
            logger.info("Scheduled %d new deadline notifications.", created_count)

        return created_count

    def dispatch_pending_notifications(self, max_batch: int = 50) -> int:
        """Finds all due PENDING notifications and attempts sending them via the email provider."""
        now_utc = datetime.now(timezone.utc)

        stmt = (
            select(Notification)
            .where(
                Notification.status == NotificationStatus.PENDING.value,
                Notification.scheduled_at <= now_utc,
            )
            .order_by(Notification.scheduled_at.asc())
            .limit(max_batch)
        )
        pending_list = self.db.scalars(stmt).all()
        sent_count = 0

        for notif in pending_list:
            owner = self.db.scalar(select(User).where(User.id == notif.user_id))
            hackathon = self.db.scalar(select(Hackathon).where(Hackathon.id == notif.hackathon_id))

            if not owner or not hackathon:
                notif.status = NotificationStatus.FAILED.value
                notif.last_error = "User or Hackathon record not found."
                self.db.commit()
                continue

            # Check if still following
            is_followed = self.db.scalar(
                select(UserHackathon.is_following).where(
                    UserHackathon.user_id == owner.id,
                    UserHackathon.hackathon_id == hackathon.id,
                )
            )
            if not is_followed:
                notif.status = NotificationStatus.CANCELLED.value
                notif.last_error = "User unfollowed this hackathon before delivery."
                self.db.commit()
                continue

            # Dispatch-time safety gate: never send reminders if timezone became unverified or deadline is missing
            if not self.is_hackathon_deadline_safe(hackathon):
                notif.status = NotificationStatus.CANCELLED.value
                notif.last_error = "Cancelled: deadline timestamp missing or timezone unverified."
                self.db.commit()
                logger.warning(
                    "Cancelled notification %s for hackathon '%s': unsafe deadline at dispatch time.",
                    notif.id,
                    hackathon.title,
                )
                continue

            # Build email content
            payload = notif.payload or {}
            days = payload.get("days_remaining", "few")
            subject = f"[Deadline Reminder] {days} days left to register for {hackathon.title}"
            event_url = payload.get("event_url") or hackathon.registration_url or hackathon.event_url or ""

            html_body = f"""
            <h2>Hackathon Registration Reminder</h2>
            <p>Hello {owner.display_name or 'Owner'},</p>
            <p>Registration for <strong>{hackathon.title}</strong> will close in approximately <strong>{days} days</strong>.</p>
            <p><strong>Registration Deadline:</strong> {hackathon.registration_deadline}</p>
            <p><a href="{event_url}">View Event Registration</a></p>
            <p>Best regards,<br>Your Hackathon Tracker</p>
            """
            text_body = (
                f"Reminder: Registration for {hackathon.title} closes in {days} days.\n"
                f"Deadline: {hackathon.registration_deadline}\n"
                f"URL: {event_url}"
            )

            try:
                self.email_provider.send_email(
                    to_email=owner.email,
                    subject=subject,
                    html_content=html_body,
                    text_content=text_body,
                )
                notif.status = NotificationStatus.SENT.value
                notif.sent_at = datetime.now(timezone.utc)
                notif.attempt_count += 1
                notif.last_error = None
                sent_count += 1
                logger.info("Successfully dispatched notification %s to %s.", notif.id, owner.email)
            except Exception as exc:
                notif.attempt_count += 1
                notif.last_error = str(exc)[:1000]
                if notif.attempt_count >= 3:
                    notif.status = NotificationStatus.FAILED.value
                logger.warning("Failed to dispatch notification %s (attempt %d): %s", notif.id, notif.attempt_count, exc)

            self.db.commit()

        return sent_count

    def get_notification_history(self, page: int = 1, page_size: int = 20) -> PagedResponse[NotificationResponse]:
        """Lists notification history for the owner."""
        owner = self.preferences_service.get_or_create_owner()

        query = (
            select(Notification)
            .where(Notification.user_id == owner.id)
            .order_by(desc(Notification.created_at))
        )

        count_stmt = select(func.count()).select_from(query.subquery())
        total = self.db.scalar(count_stmt) or 0

        offset = (page - 1) * page_size
        results = self.db.scalars(query.offset(offset).limit(page_size)).all()

        items = [NotificationResponse.model_validate(n) for n in results]
        total_pages = math.ceil(total / page_size) if total > 0 else 0

        return PagedResponse[NotificationResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )
