"""Pydantic schemas for MatchResult and UserHackathon."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, model_validator

from hackathon_tracker.database.models.enums import EligibilityStatus
from hackathon_tracker.schemas.common import AppBaseModel, UUIDType
from hackathon_tracker.schemas.hackathon import HackathonSummary


class EligibilityEvidenceItem(AppBaseModel):
    """Structured deterministic evidence item for one evaluated eligibility criterion."""

    criterion: str
    outcome: str
    reason: str
    matched_text: str | None = None
    profile_field: str | None = None


class EligibilityEvaluationResponse(AppBaseModel):
    """Deterministic eligibility evaluation result for a hackathon against owner profile."""

    hackathon_id: UUIDType
    eligibility_status: EligibilityStatus
    eligibility_confidence: float | None = None
    eligibility_confidence_level: str | None = None
    summary: str
    evidence: list[EligibilityEvidenceItem] = Field(default_factory=list)
    eligibility_reasons: dict = Field(default_factory=dict)
    evaluated_at: datetime


class MatchResultResponse(AppBaseModel):
    id: UUIDType
    user_id: UUIDType
    hackathon_id: UUIDType
    eligibility_status: EligibilityStatus
    eligibility_confidence: float | None = None
    eligibility_confidence_level: str | None = None
    eligibility_evidence: list[EligibilityEvidenceItem] = Field(default_factory=list)
    eligibility_reasons: dict
    relevance_score: float
    score_breakdown: dict
    ai_explanation: str | None = None
    ai_themes: dict | None = None
    scoring_version: str
    computed_at: datetime
    created_at: datetime

    @model_validator(mode="before")
    @classmethod
    def populate_eligibility_fallbacks(cls, data: Any) -> Any:
        if isinstance(data, dict):
            mapped = dict(data)
            reasons = mapped.get("eligibility_reasons") or {}
            if mapped.get("eligibility_confidence") is None and isinstance(reasons, dict):
                mapped["eligibility_confidence"] = reasons.get("confidence_score")
            if mapped.get("eligibility_confidence_level") is None and isinstance(reasons, dict):
                mapped["eligibility_confidence_level"] = reasons.get("confidence_level")
            if not mapped.get("eligibility_evidence"):
                evidence = reasons.get("evidence") if isinstance(reasons, dict) else None
                mapped["eligibility_evidence"] = evidence if isinstance(evidence, list) else []
            return mapped

        res: dict[str, Any] = {}
        for k in cls.model_fields:
            if hasattr(data, k):
                res[k] = getattr(data, k)
        reasons = res.get("eligibility_reasons") or {}
        if res.get("eligibility_confidence") is None and isinstance(reasons, dict):
            res["eligibility_confidence"] = reasons.get("confidence_score")
        if res.get("eligibility_confidence_level") is None and isinstance(reasons, dict):
            res["eligibility_confidence_level"] = reasons.get("confidence_level")
        if not res.get("eligibility_evidence"):
            evidence = reasons.get("evidence") if isinstance(reasons, dict) else None
            res["eligibility_evidence"] = evidence if isinstance(evidence, list) else []
        return res


class RecommendationResponse(MatchResultResponse):
    """Recommendation item with embedded hackathon summary."""

    hackathon: HackathonSummary | None = None


class RecommendationRefreshResponse(AppBaseModel):
    """Summary of batch recommendation and eligibility calculation."""

    total_evaluated: int
    matches_created_or_updated: int
    eligible_count: int
    ineligible_count: int
    unknown_count: int
    requires_manual_verification_count: int = 0


class UserHackathonResponse(AppBaseModel):
    id: UUIDType
    user_id: UUIDType
    hackathon_id: UUIDType
    is_following: bool
    notes: str | None = None
    followed_at: datetime
    created_at: datetime
