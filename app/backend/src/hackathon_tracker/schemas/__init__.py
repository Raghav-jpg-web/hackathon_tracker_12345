"""Pydantic schemas package."""

from hackathon_tracker.schemas.common import AppBaseModel, PageParams, PagedResponse, StrictInputModel
from hackathon_tracker.schemas.hackathon import (
    FilterOptionsResponse,
    HackathonCreate,
    HackathonResponse,
    HackathonStageResponse,
    HackathonSummary,
    HackathonUpdate,
)
from hackathon_tracker.schemas.user import (
    UserPreferenceCreate,
    UserPreferenceResponse,
    UserPreferenceUpdate,
    UserResponse,
)
from hackathon_tracker.schemas.source import (
    HackathonAssetResponse,
    HackathonSourceResponse,
    SourceCreate,
    SourceResponse,
)
from hackathon_tracker.schemas.extraction import ExtractionRecordResponse
from hackathon_tracker.schemas.notification import (
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
    NotificationResponse,
)
from hackathon_tracker.schemas.match import (
    MatchResultResponse,
    RecommendationRefreshResponse,
    RecommendationResponse,
    UserHackathonResponse,
)

__all__ = [
    "AppBaseModel",
    "StrictInputModel",
    "PageParams",
    "PagedResponse",
    "HackathonCreate",
    "HackathonUpdate",
    "HackathonSummary",
    "HackathonStageResponse",
    "HackathonResponse",
    "FilterOptionsResponse",
    "UserResponse",
    "UserPreferenceCreate",
    "UserPreferenceUpdate",
    "UserPreferenceResponse",
    "SourceCreate",
    "SourceResponse",
    "HackathonSourceResponse",
    "HackathonAssetResponse",
    "ExtractionRecordResponse",
    "NotificationResponse",
    "NotificationPreferenceUpdate",
    "NotificationPreferenceResponse",
    "MatchResultResponse",
    "UserHackathonResponse",
]
