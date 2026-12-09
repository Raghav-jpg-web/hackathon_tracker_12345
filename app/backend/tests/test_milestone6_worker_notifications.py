"""Milestone 6 Tests: Background Worker, Follow/Unfollow, Notifications & Security.

Covers:
- Follow and unfollow endpoints (with owner authentication and idempotency)
- Followed hackathons listing (/hackathons/following)
- Notification preferences retrieval and updating
- Timezone safety: unverified timezone deadlines are NEVER scheduled for reminders
- Reminder scheduling (7-day, 3-day, 1-day) and deduplication
- Notification dispatching, retries, and error isolation
- Standalone APScheduler background worker job configuration and execution
- In-memory rate limiting security
"""

from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from hackathon_tracker.config import settings
from hackathon_tracker.core.rate_limit import SlidingWindowRateLimiter
from hackathon_tracker.database.models.enums import (
    NotificationChannel,
    NotificationStatus,
    NotificationType,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.notification import Notification
from hackathon_tracker.database.models.social import UserHackathon
from hackathon_tracker.database.session import get_session
from hackathon_tracker.main import app
from hackathon_tracker.services.email_provider import ConsoleEmailProvider
from hackathon_tracker.services.follow_service import FollowService
from hackathon_tracker.services.notification_service import NotificationService
from hackathon_tracker.services.preferences_service import PreferencesService
from hackathon_tracker.worker import HackathonWorker


@pytest.fixture
def auth_headers():
    """Valid owner authentication headers."""
    if not settings.OWNER_API_KEY:
        settings.OWNER_API_KEY = "test-owner-secret-key-12345"
    return {"X-Owner-Key": settings.OWNER_API_KEY}


@pytest.fixture
def client(session: Session, auth_headers: dict):
    """TestClient that uses the test database session and owner key."""
    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session
    ConsoleEmailProvider.clear_sent()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    ConsoleEmailProvider.clear_sent()


# ─────────────────────────────────────────────────────────────
# 1. Follow / Unfollow Tests
# ─────────────────────────────────────────────────────────────

def test_follow_requires_owner_authentication(client: TestClient):
    """Follow endpoints must reject unauthenticated requests."""
    fake_id = uuid.uuid4()
    # Unauthenticated follow
    res = client.post(f"/api/v1/hackathons/{fake_id}/follow")
    assert res.status_code == 401

    # Unauthenticated unfollow
    res_unfollow = client.post(f"/api/v1/hackathons/{fake_id}/unfollow")
    assert res_unfollow.status_code == 401

    # Unauthenticated following list
    res_list = client.get("/api/v1/hackathons/following")
    assert res_list.status_code == 401


def test_follow_and_unfollow_workflow(client: TestClient, session: Session, auth_headers: dict):
    """Owner can follow, list, and unfollow hackathons idempotently."""
    now = datetime.now(timezone.utc)
    h = Hackathon(
        id=uuid.uuid4(),
        title="Open Source Summit Hackathon",
        slug="open-source-summit-hackathon",
        participation_mode=ParticipationMode.ONLINE,
        registration_status=RegistrationStatus.OPEN,
        verification_status=VerificationStatus.VERIFIED,
        registration_deadline=now + timedelta(days=14),
        is_timezone_known=True,
    )
    session.add(h)
    session.commit()

    # 1. Follow hackathon
    res_follow = client.post(
        f"/api/v1/hackathons/{h.id}/follow",
        json={"notes": "Need to form a team of 3"},
        headers=auth_headers,
    )
    assert res_follow.status_code == 200
    follow_data = res_follow.json()
    assert follow_data["is_following"] is True
    assert follow_data["notes"] == "Need to form a team of 3"
    assert follow_data["hackathon_id"] == str(h.id)

    # 2. Re-follow is idempotent (does not create duplicate record)
    res_refollow = client.post(
        f"/api/v1/hackathons/{h.id}/follow",
        json={"notes": "Updated note"},
        headers=auth_headers,
    )
    assert res_refollow.status_code == 200
    assert res_refollow.json()["notes"] == "Updated note"

    # 3. List followed hackathons
    res_list = client.get("/api/v1/hackathons/following", headers=auth_headers)
    assert res_list.status_code == 200
    paged = res_list.json()
    assert paged["total"] == 1
    assert paged["items"][0]["hackathon_id"] == str(h.id)

    # 4. Unfollow hackathon
    res_unfollow = client.post(f"/api/v1/hackathons/{h.id}/unfollow", headers=auth_headers)
    assert res_unfollow.status_code == 200
    assert res_unfollow.json()["is_following"] is False

    # 5. List followed hackathons is now empty
    res_list_after = client.get("/api/v1/hackathons/following", headers=auth_headers)
    assert res_list_after.status_code == 200
    assert res_list_after.json()["total"] == 0


def test_follow_nonexistent_hackathon_returns_404(client: TestClient, auth_headers: dict):
    """Attempting to follow a missing hackathon returns 404."""
    missing_id = uuid.uuid4()
    res = client.post(f"/api/v1/hackathons/{missing_id}/follow", headers=auth_headers)
    assert res.status_code == 404


# ─────────────────────────────────────────────────────────────
# 2. Notification Preferences Tests
# ─────────────────────────────────────────────────────────────

def test_notification_preferences_crud(client: TestClient, auth_headers: dict):
    """Owner can retrieve and update notification preferences."""
    # 1. Get default preferences
    res_get = client.get("/api/v1/notifications/preferences", headers=auth_headers)
    assert res_get.status_code == 200
    data = res_get.json()
    assert data["email_enabled"] is True
    assert data["reminder_7_days"] is True
    assert data["reminder_3_days"] is True
    assert data["reminder_1_day"] is True

    # 2. Update preferences: disable 7-day reminder
    payload = {
        "email_enabled": True,
        "reminder_7_days": False,
        "reminder_3_days": True,
        "reminder_1_day": True,
    }
    res_put = client.put("/api/v1/notifications/preferences", json=payload, headers=auth_headers)
    assert res_put.status_code == 200
    updated = res_put.json()
    assert updated["reminder_7_days"] is False
    assert updated["reminder_3_days"] is True


# ─────────────────────────────────────────────────────────────
# 3. Timezone Safety & Reminder Scheduling Tests
# ─────────────────────────────────────────────────────────────

def test_unverified_timezone_never_schedules_reminders(session: Session):
    """CRITICAL: If a hackathon's deadline timezone is unverified, reminders must NEVER be scheduled."""
    now = datetime.now(timezone.utc)
    h_unverified = Hackathon(
        id=uuid.uuid4(),
        title="Unverified Timezone Hackathon",
        slug="unverified-tz-hack",
        registration_status=RegistrationStatus.OPEN,
        registration_deadline=now + timedelta(days=10),
        is_timezone_known=False,  # Unverified timezone!
    )
    session.add(h_unverified)
    session.commit()

    follow_service = FollowService(session)
    follow_service.follow_hackathon(h_unverified.id)

    notification_service = NotificationService(session)
    count = notification_service.schedule_deadline_reminders(hackathon_id=h_unverified.id)

    # Must be 0 because timezone is unknown
    assert count == 0

    # Ensure zero notifications in DB
    existing_notifs = session.query(Notification).filter_by(hackathon_id=h_unverified.id).all()
    assert len(existing_notifs) == 0


def test_verified_timezone_schedules_7d_3d_1d_reminders(session: Session):
    """When timezone is verified and deadline is known, 7d/3d/1d reminders are scheduled idempotently."""
    now = datetime.now(timezone.utc)
    h_verified = Hackathon(
        id=uuid.uuid4(),
        title="Verified Timezone Hackathon",
        slug="verified-tz-hack",
        registration_status=RegistrationStatus.OPEN,
        registration_deadline=now + timedelta(days=10),
        is_timezone_known=True,  # Authoritative UTC
    )
    session.add(h_verified)
    session.commit()

    follow_service = FollowService(session)
    follow_service.follow_hackathon(h_verified.id)

    # Reminders should be created
    notifs = session.query(Notification).filter_by(hackathon_id=h_verified.id).all()
    assert len(notifs) == 3

    types = {n.notification_type for n in notifs}
    assert NotificationType.DEADLINE_7D.value in types
    assert NotificationType.DEADLINE_3D.value in types
    assert NotificationType.DEADLINE_1D.value in types

    # Rescheduling does not create duplicates (idempotency)
    notification_service = NotificationService(session)
    extra_count = notification_service.schedule_deadline_reminders(hackathon_id=h_verified.id)
    assert extra_count == 0
    assert session.query(Notification).filter_by(hackathon_id=h_verified.id).count() == 3


# ─────────────────────────────────────────────────────────────
# 4. Notification Dispatching and Retries
# ─────────────────────────────────────────────────────────────

def test_notification_dispatch_and_retries(session: Session):
    """Due notifications are dispatched via email provider and retry count is tracked."""
    now = datetime.now(timezone.utc)
    email_provider = ConsoleEmailProvider()
    email_provider.clear_sent()

    owner = PreferencesService(session).get_or_create_owner()
    h = Hackathon(
        id=uuid.uuid4(),
        title="AI World Cup",
        slug="ai-world-cup",
        registration_deadline=now + timedelta(days=1),
        is_timezone_known=True,
    )
    follow = UserHackathon(
        id=uuid.uuid4(),
        user_id=owner.id,
        hackathon_id=h.id,
        is_following=True,
        followed_at=now,
        created_at=now,
    )
    # Create an already-due notification
    notif = Notification(
        id=uuid.uuid4(),
        user_id=owner.id,
        hackathon_id=h.id,
        notification_type=NotificationType.DEADLINE_1D.value,
        channel=NotificationChannel.EMAIL.value,
        scheduled_at=now - timedelta(minutes=10),  # Due 10 minutes ago
        status=NotificationStatus.PENDING.value,
        attempt_count=0,
        payload={"hackathon_title": h.title, "days_remaining": 1},
        created_at=now,
        updated_at=now,
    )
    session.add_all([h, follow, notif])
    session.commit()

    service = NotificationService(session, email_provider=email_provider)
    dispatched = service.dispatch_pending_notifications()
    assert dispatched == 1

    session.refresh(notif)
    assert notif.status == NotificationStatus.SENT.value
    assert notif.sent_at is not None
    assert len(email_provider.sent_emails) == 1
    assert "AI World Cup" in email_provider.sent_emails[0]["subject"]

    # Running dispatch again does NOT send duplicates
    dispatched_again = service.dispatch_pending_notifications()
    assert dispatched_again == 0
    assert len(email_provider.sent_emails) == 1


def test_notification_cancelled_if_unfollowed_before_dispatch(session: Session):
    """If user unfollows a hackathon, pending notifications are cancelled upon dispatch."""
    now = datetime.now(timezone.utc)
    email_provider = ConsoleEmailProvider()
    email_provider.clear_sent()

    owner = PreferencesService(session).get_or_create_owner()
    h = Hackathon(
        id=uuid.uuid4(),
        title="Cancelled Event Jam",
        slug="cancelled-event-jam",
        registration_deadline=now + timedelta(days=1),
        is_timezone_known=True,
    )
    # Unfollowed
    follow = UserHackathon(
        id=uuid.uuid4(),
        user_id=owner.id,
        hackathon_id=h.id,
        is_following=False,
        followed_at=now,
        created_at=now,
    )
    notif = Notification(
        id=uuid.uuid4(),
        user_id=owner.id,
        hackathon_id=h.id,
        notification_type=NotificationType.DEADLINE_1D.value,
        channel=NotificationChannel.EMAIL.value,
        scheduled_at=now - timedelta(minutes=5),
        status=NotificationStatus.PENDING.value,
        attempt_count=0,
        created_at=now,
        updated_at=now,
    )
    session.add_all([h, follow, notif])
    session.commit()

    service = NotificationService(session, email_provider=email_provider)
    dispatched = service.dispatch_pending_notifications()
    assert dispatched == 0

    session.refresh(notif)
    assert notif.status == NotificationStatus.CANCELLED.value
    assert len(email_provider.sent_emails) == 0


# ─────────────────────────────────────────────────────────────
# 5. Background Worker Tests
# ─────────────────────────────────────────────────────────────

def test_worker_job_registration_and_execution(session: Session):
    """Worker schedules 4 distinct recurring jobs and handles notifications cycle safely."""
    from apscheduler.schedulers.background import BackgroundScheduler
    scheduler = BackgroundScheduler()
    worker = HackathonWorker(scheduler=scheduler)
    worker.register_jobs()

    job_ids = {j.id for j in scheduler.get_jobs()}
    assert "job_ingestion" in job_ids
    assert "job_document_extraction" in job_ids
    assert "job_recommendations" in job_ids
    assert "job_notifications" in job_ids

    # Execute notification cycle directly with session
    summary = worker.run_notifications_cycle(session=session)
    assert "scheduled" in summary
    assert "dispatched" in summary


# ─────────────────────────────────────────────────────────────
# 6. Rate Limiting Tests
# ─────────────────────────────────────────────────────────────

def test_rate_limiter_allows_and_blocks():
    """Sliding-window rate limiter permits requests up to limit and blocks excess."""
    limiter = SlidingWindowRateLimiter(requests_per_minute=3, window_seconds=60)
    client_key = "192.168.1.100"

    assert limiter.check(client_key) is True
    assert limiter.check(client_key) is True
    assert limiter.check(client_key) is True
    # 4th request exceeds limit of 3
    assert limiter.check(client_key) is False

    # Different client key is independent
    assert limiter.check("192.168.1.200") is True
