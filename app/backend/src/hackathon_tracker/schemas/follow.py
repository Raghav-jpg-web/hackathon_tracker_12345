"""Pydantic schemas for hackathon follow/unfollow operations."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
import uuid

from pydantic import Field, model_validator

from hackathon_tracker.schemas.common import AppBaseModel, UUIDType
from hackathon_tracker.schemas.hackathon import HackathonSummary


class FollowRequest(AppBaseModel):
    """Optional payload when following a hackathon."""
    notes: Optional[str] = Field(None, max_length=1000, description="Personal notes or reminders for this hackathon.")


class FollowResponse(AppBaseModel):
    """Details of a followed hackathon relationship."""
    id: UUIDType
    user_id: UUIDType
    hackathon_id: UUIDType
    is_following: bool
    notes: Optional[str] = None
    followed_at: datetime
    created_at: datetime
    hackathon: Optional[HackathonSummary] = None

    @model_validator(mode="before")
    @classmethod
    def map_orm(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return data
        res: dict[str, Any] = {}
        for k in ("id", "user_id", "hackathon_id", "is_following", "notes", "followed_at", "created_at"):
            if hasattr(data, k):
                res[k] = getattr(data, k)
        if hasattr(data, "hackathon") and data.hackathon:
            res["hackathon"] = HackathonSummary.model_validate(data.hackathon)
        return res
