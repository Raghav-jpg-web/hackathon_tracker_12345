"""Hackathon personalization and matching engine.

Calculates transparent, deterministic relevance scores between owner preferences
and hackathons, evaluates eligibility, and generates explanations.

Separation Principle:
- Core scoring measures topic, technology, format, and constraint similarity.
- Eligibility measures whether the owner is allowed to participate.
- A high score NEVER overrides an INELIGIBLE decision or turns UNKNOWN into ELIGIBLE.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from hackathon_tracker.database.models.enums import (
    EligibilityStatus,
    EventStatus,
    OnlineOfflinePreference,
    ParticipationMode,
    RegistrationStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.social import MatchResult
from hackathon_tracker.database.models.user import UserPreference
from hackathon_tracker.schemas.common import PagedResponse
from hackathon_tracker.schemas.hackathon import HackathonSummary
from hackathon_tracker.schemas.match import (
    EligibilityEvidenceItem,
    RecommendationRefreshResponse,
    RecommendationResponse,
)
from hackathon_tracker.services.ai_provider import (
    BaseAIProvider,
    FallbackAIProvider,
    get_ai_provider,
    validate_explanation_preserves_eligibility,
)
from hackathon_tracker.services.eligibility_service import EligibilityService
from hackathon_tracker.services.preferences_service import PreferencesService


class MatchingService:
    """Service that computes match scores and manages recommendation results."""

    SCORING_VERSION = "v1"

    def __init__(
        self,
        db: Session,
        ai_provider: BaseAIProvider | None = None,
        eligibility_service: EligibilityService | None = None,
    ):
        self.db = db
        self.ai_provider = ai_provider or get_ai_provider()
        self.eligibility_service = eligibility_service or EligibilityService()
        self.preferences_service = PreferencesService(db)

    def calculate_score(
        self,
        hackathon: Hackathon,
        preference: UserPreference | None,
    ) -> tuple[float, dict[str, float], dict[str, list[str]]]:
        """Calculates deterministic relevance score (0.0 to 1.0) and breakdown."""
        if not preference:
            return 0.5, {"baseline": 0.5}, {"matched_themes": [], "matched_technologies": []}

        # 1. Theme and Interest Similarity (Weight: 30%)
        user_themes: set[str] = {
            t.strip().lower() for t in (preference.themes or []) if isinstance(t, str) and t.strip()
        } | {
            i.strip().lower() for i in (preference.interests or []) if isinstance(i, str) and i.strip()
        }
        h_themes: set[str] = {
            t.strip().lower() for t in (hackathon.themes or []) if isinstance(t, str) and t.strip()
        }

        matched_themes: list[str] = []
        if user_themes and h_themes:
            matched_themes = [t for t in h_themes if any(ut in t or t in ut for ut in user_themes)]
            theme_score = len(matched_themes) / max(len(h_themes), 1)
            theme_score = min(theme_score, 1.0)
        elif not h_themes:
            # Neutral if hackathon has no themes listed
            theme_score = 0.5
        else:
            theme_score = 0.2

        # 2. Technology Stack Similarity (Weight: 30%)
        raw_user_tech = list(preference.technologies or []) + list(getattr(preference, "skills", None) or [])
        user_tech: set[str] = {
            t.strip().lower() for t in raw_user_tech if isinstance(t, str) and t.strip()
        }
        h_tech: set[str] = {
            t.strip().lower() for t in (hackathon.technologies or []) if isinstance(t, str) and t.strip()
        }

        matched_tech: list[str] = []
        if user_tech and h_tech:
            matched_tech = [t for t in h_tech if any(ut in t or t in ut for ut in user_tech)]
            tech_score = len(matched_tech) / max(len(h_tech), 1)
            tech_score = min(tech_score, 1.0)
        elif not h_tech:
            tech_score = 0.5
        else:
            tech_score = 0.2

        # 3. Location and Participation Mode (Weight: 15%)
        mode_score = 0.5
        pref_mode = preference.online_offline_preference
        h_mode = hackathon.participation_mode

        if pref_mode == OnlineOfflinePreference.ANY or h_mode == ParticipationMode.HYBRID:
            mode_score = 1.0
        elif pref_mode == OnlineOfflinePreference.ONLINE and h_mode == ParticipationMode.ONLINE:
            mode_score = 1.0
        elif pref_mode == OnlineOfflinePreference.OFFLINE and h_mode == ParticipationMode.OFFLINE:
            # Check country match
            if preference.country and hackathon.country:
                if preference.country.strip().lower() == hackathon.country.strip().lower():
                    mode_score = 1.0
                else:
                    mode_score = 0.4
            else:
                mode_score = 0.8
        elif pref_mode == OnlineOfflinePreference.OFFLINE and h_mode == ParticipationMode.ONLINE:
            mode_score = 0.6
        elif pref_mode == OnlineOfflinePreference.ONLINE and h_mode == ParticipationMode.OFFLINE:
            mode_score = 0.1
        else:
            mode_score = 0.5

        # 4. Education and Team Size Compatibility (Weight: 15%)
        edu_team_score = 0.8
        if hackathon.min_team_size and preference.team_size_max:
            if preference.team_size_max < hackathon.min_team_size:
                edu_team_score -= 0.4
        if hackathon.max_team_size and preference.team_size_min:
            if preference.team_size_min > hackathon.max_team_size:
                edu_team_score -= 0.4
        edu_team_score = max(0.0, min(1.0, edu_team_score))

        # 5. Deadline and Status Freshness (Weight: 10%)
        freshness_score = 0.5
        if hackathon.registration_status == RegistrationStatus.OPEN:
            freshness_score = 1.0
        elif hackathon.registration_status == RegistrationStatus.UPCOMING:
            freshness_score = 0.8
        elif hackathon.registration_status == RegistrationStatus.CLOSED:
            freshness_score = 0.1

        # Composite weighted score
        final_score = (
            0.30 * theme_score
            + 0.30 * tech_score
            + 0.15 * mode_score
            + 0.15 * edu_team_score
            + 0.10 * freshness_score
        )
        final_score = round(max(0.0, min(1.0, final_score)), 2)

        breakdown = {
            "theme_similarity": round(theme_score, 2),
            "tech_similarity": round(tech_score, 2),
            "mode_location": round(mode_score, 2),
            "education_team": round(edu_team_score, 2),
            "deadline_freshness": round(freshness_score, 2),
        }

        matched = {
            "matched_themes": matched_themes,
            "matched_technologies": matched_tech,
        }

        return final_score, breakdown, matched

    def refresh_recommendations(self) -> RecommendationRefreshResponse:
        """Evaluates all active hackathons against owner preferences and updates MatchResult records."""
        owner = self.preferences_service.get_or_create_owner()
        pref_stmt = select(UserPreference).where(UserPreference.user_id == owner.id)
        preference = self.db.scalar(pref_stmt)

        # Query all active hackathons
        hackathons_stmt = select(Hackathon).where(
            Hackathon.event_status != EventStatus.CANCELLED
        )
        hackathons = self.db.scalars(hackathons_stmt).all()

        total_evaluated = len(hackathons)
        eligible_count = 0
        ineligible_count = 0
        unknown_count = 0
        requires_manual_verification_count = 0
        upserted_count = 0

        now_utc = datetime.now(UTC)
        fallback_provider = FallbackAIProvider()

        for h in hackathons:
            # 1. Deterministic eligibility check
            status, reasons = self.eligibility_service.evaluate(h, preference, now=now_utc)
            if status == EligibilityStatus.ELIGIBLE:
                eligible_count += 1
            elif status == EligibilityStatus.INELIGIBLE:
                ineligible_count += 1
            elif status == EligibilityStatus.REQUIRES_MANUAL_VERIFICATION:
                requires_manual_verification_count += 1
            else:
                unknown_count += 1

            # 2. Match scoring
            score, breakdown, matched = self.calculate_score(h, preference)

            # 3. Explanation generation (AI with deterministic non-override guard & fallback)
            explanation = self.ai_provider.generate_explanation(
                hackathon_title=h.title,
                description=h.description,
                matched_themes=matched["matched_themes"],
                matched_technologies=matched["matched_technologies"],
                eligibility_status=status.value,
                eligibility_summary=reasons.get("summary", ""),
                score=score,
                score_breakdown=breakdown,
            )
            if not validate_explanation_preserves_eligibility(explanation, status.value):
                explanation = fallback_provider.generate_explanation(
                    hackathon_title=h.title,
                    description=h.description,
                    matched_themes=matched["matched_themes"],
                    matched_technologies=matched["matched_technologies"],
                    eligibility_status=status.value,
                    eligibility_summary=reasons.get("summary", ""),
                    score=score,
                    score_breakdown=breakdown,
                )

            confidence_score = reasons.get("confidence_score")
            confidence_level = reasons.get("confidence_level")
            evidence = reasons.get("evidence", [])

            # 4. Upsert MatchResult
            existing_stmt = select(MatchResult).where(
                MatchResult.user_id == owner.id,
                MatchResult.hackathon_id == h.id,
            )
            match_res = self.db.scalar(existing_stmt)

            if not match_res:
                match_res = MatchResult(
                    id=uuid.uuid4(),
                    user_id=owner.id,
                    hackathon_id=h.id,
                    eligibility_status=status.value,
                    eligibility_confidence=confidence_score,
                    eligibility_confidence_level=confidence_level,
                    eligibility_evidence=evidence,
                    eligibility_reasons=reasons,
                    relevance_score=score,
                    score_breakdown=breakdown,
                    ai_explanation=explanation,
                    ai_themes={"matched_themes": matched["matched_themes"], "matched_tech": matched["matched_technologies"]},
                    scoring_version=self.SCORING_VERSION,
                    computed_at=now_utc,
                )
                self.db.add(match_res)
            else:
                match_res.eligibility_status = status.value
                match_res.eligibility_confidence = confidence_score
                match_res.eligibility_confidence_level = confidence_level
                match_res.eligibility_evidence = evidence
                match_res.eligibility_reasons = reasons
                match_res.relevance_score = score
                match_res.score_breakdown = breakdown
                match_res.ai_explanation = explanation
                match_res.ai_themes = {"matched_themes": matched["matched_themes"], "matched_tech": matched["matched_technologies"]}
                match_res.scoring_version = self.SCORING_VERSION
                match_res.computed_at = now_utc

            upserted_count += 1

        self.db.commit()

        return RecommendationRefreshResponse(
            total_evaluated=total_evaluated,
            matches_created_or_updated=upserted_count,
            eligible_count=eligible_count,
            ineligible_count=ineligible_count,
            unknown_count=unknown_count,
            requires_manual_verification_count=requires_manual_verification_count,
        )

    def get_recommendations(
        self,
        eligibility_status: EligibilityStatus | None = None,
        min_score: float = 0.0,
        sort_by: str = "score_desc",
        page: int = 1,
        page_size: int = 20,
    ) -> PagedResponse[RecommendationResponse]:
        """Retrieves paginated recommendations for the owner."""
        owner = self.preferences_service.get_or_create_owner()

        query = (
            select(MatchResult, Hackathon)
            .join(Hackathon, MatchResult.hackathon_id == Hackathon.id)
            .where(
                MatchResult.user_id == owner.id,
                Hackathon.event_status != EventStatus.CANCELLED,
                MatchResult.relevance_score >= min_score,
            )
        )

        if eligibility_status is not None:
            query = query.where(MatchResult.eligibility_status == eligibility_status.value)

        # Count total
        count_stmt = select(func.count()).select_from(query.subquery())
        total = self.db.scalar(count_stmt) or 0

        # Sorting
        if sort_by == "score_desc":
            query = query.order_by(desc(MatchResult.relevance_score), desc(MatchResult.computed_at))
        elif sort_by == "deadline_asc":
            query = query.order_by(Hackathon.registration_deadline.asc().nullslast())
        elif sort_by == "created_at_desc":
            query = query.order_by(desc(MatchResult.created_at))
        else:
            query = query.order_by(desc(MatchResult.relevance_score))

        # Pagination
        offset = (page - 1) * page_size
        results = self.db.execute(query.offset(offset).limit(page_size)).all()

        items: list[RecommendationResponse] = []
        for match_record, hackathon_record in results:
            reasons_dict = match_record.eligibility_reasons or {}
            raw_evidence = (
                match_record.eligibility_evidence
                if match_record.eligibility_evidence is not None
                else reasons_dict.get("evidence", [])
            )
            evidence_items = [
                EligibilityEvidenceItem.model_validate(ev)
                for ev in (raw_evidence if isinstance(raw_evidence, list) else [])
            ]
            item = RecommendationResponse(
                id=match_record.id,
                user_id=match_record.user_id,
                hackathon_id=match_record.hackathon_id,
                eligibility_status=EligibilityStatus(match_record.eligibility_status),
                eligibility_confidence=(
                    match_record.eligibility_confidence
                    if match_record.eligibility_confidence is not None
                    else reasons_dict.get("confidence_score")
                ),
                eligibility_confidence_level=(
                    match_record.eligibility_confidence_level
                    if match_record.eligibility_confidence_level is not None
                    else reasons_dict.get("confidence_level")
                ),
                eligibility_evidence=evidence_items,
                eligibility_reasons=reasons_dict,
                relevance_score=match_record.relevance_score,
                score_breakdown=match_record.score_breakdown or {},
                ai_explanation=match_record.ai_explanation,
                ai_themes=match_record.ai_themes or {},
                scoring_version=match_record.scoring_version,
                computed_at=match_record.computed_at,
                created_at=match_record.created_at,
                hackathon=HackathonSummary.model_validate(hackathon_record),
            )
            items.append(item)

        total_pages = math.ceil(total / page_size) if total > 0 else 0

        return PagedResponse[RecommendationResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_recommendation_by_id(self, recommendation_id: uuid.UUID) -> RecommendationResponse | None:
        """Retrieves a single recommendation item by its MatchResult ID."""
        owner = self.preferences_service.get_or_create_owner()
        query = (
            select(MatchResult, Hackathon)
            .join(Hackathon, MatchResult.hackathon_id == Hackathon.id)
            .where(
                MatchResult.id == recommendation_id,
                MatchResult.user_id == owner.id,
                Hackathon.event_status != EventStatus.CANCELLED,
            )
        )
        row = self.db.execute(query).first()
        if not row:
            return None

        match_record, hackathon_record = row
        reasons_dict = match_record.eligibility_reasons or {}
        raw_evidence = (
            match_record.eligibility_evidence
            if match_record.eligibility_evidence is not None
            else reasons_dict.get("evidence", [])
        )
        evidence_items = [
            EligibilityEvidenceItem.model_validate(ev)
            for ev in (raw_evidence if isinstance(raw_evidence, list) else [])
        ]
        return RecommendationResponse(
            id=match_record.id,
            user_id=match_record.user_id,
            hackathon_id=match_record.hackathon_id,
            eligibility_status=EligibilityStatus(match_record.eligibility_status),
            eligibility_confidence=(
                match_record.eligibility_confidence
                if match_record.eligibility_confidence is not None
                else reasons_dict.get("confidence_score")
            ),
            eligibility_confidence_level=(
                match_record.eligibility_confidence_level
                if match_record.eligibility_confidence_level is not None
                else reasons_dict.get("confidence_level")
            ),
            eligibility_evidence=evidence_items,
            eligibility_reasons=reasons_dict,
            relevance_score=match_record.relevance_score,
            score_breakdown=match_record.score_breakdown or {},
            ai_explanation=match_record.ai_explanation,
            ai_themes=match_record.ai_themes or {},
            scoring_version=match_record.scoring_version,
            computed_at=match_record.computed_at,
            created_at=match_record.created_at,
            hackathon=HackathonSummary.model_validate(hackathon_record),
        )
