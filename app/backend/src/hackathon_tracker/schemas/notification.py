"""Pydantic schemas for Notification and NotificationPreference."""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional
import uuid

from pydantic import Field, model_validator

from hackathon_tracker.database.models.enums import (
    NotificationChannel,
    NotificationStatus,
    NotificationType,
)
from hackathon_tracker.schemas.common import AppBaseModel, UUIDType


class NotificationResponse(AppBaseModel):
    id: UUIDType
    user_id: UUIDType
    hackathon_id: UUIDType
    notification_type: str
    channel: str
    scheduled_at: datetime
    sent_at: Optional[datetime] = None
    status: str
    attempt_count: int
    last_error: Optional[str] = None
    payload: Optional[dict] = None
    created_at: datetime
    updated_at: datetime


class NotificationPreferenceUpdate(AppBaseModel):
    email_enabled: Optional[bool] = None
    reminder_7_days: Optional[bool] = None
    reminder_3_days: Optional[bool] = None
    reminder_1_day: Optional[bool] = None
    reminder_days_before: Optional[List[int]] = None
    notify_on_new_match: Optional[bool] = None
    notify_on_deadline_approach: Optional[bool] = None
    minimum_score_threshold: Optional[float] = None

    @model_validator(mode="before")
    @classmethod
    def map_days_before(cls, data: Any) -> Any:
        if isinstance(data, dict):
            days = data.get("reminder_days_before")
            if days is not None and isinstance(days, list):
                if "reminder_7_days" not in data:
                    data["reminder_7_days"] = 7 in days
                if "reminder_3_days" not in data:
                    data["reminder_3_days"] = 3 in days
                if "reminder_1_day" not in data:
                    data["reminder_1_day"] = 1 in days
            return data
        return data


class NotificationPreferenceResponse(AppBaseModel):
    id: UUIDType
    user_id: UUIDType
    email_enabled: bool = True
    reminder_7_days: bool = True
    reminder_3_days: bool = True
    reminder_1_day: bool = True
    reminder_days_before: List[int] = Field(default_factory=lambda: [7, 3, 1])
    notify_on_new_match: bool = True
    notify_on_deadline_approach: bool = True
    minimum_score_threshold: float = 0.5
    created_at: datetime
    updated_at: Optional[datetime] = None

    @model_validator(mode="before")
    @classmethod
    def map_orm_preferences(cls, data: Any) -> Any:
        if isinstance(data, dict):
            days = []
            if data.get("reminder_7_days", True):
                days.append(7)
            if data.get("reminder_3_days", True):
                days.append(3)
            if data.get("reminder_1_day", True):
                days.append(1)
            data["reminder_days_before"] = days
            return data
        res: dict[str, Any] = {}
        for k in ("id", "user_id", "email_enabled", "reminder_7_days", "reminder_3_days", "reminder_1_day", "created_at", "updated_at"):
            if hasattr(data, k):
                res[k] = getattr(data, k)
        days = []
        if getattr(data, "reminder_7_days", True):
            days.append(7)
        if getattr(data, "reminder_3_days", True):
            days.append(3)
        if getattr(data, "reminder_1_day", True):
            days.append(1)
        res["reminder_days_before"] = days
        res["notify_on_new_match"] = True
        res["notify_on_deadline_approach"] = True
        res["minimum_score_threshold"] = 0.5
        return res
