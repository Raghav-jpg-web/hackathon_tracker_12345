"""Interchangeable AI provider abstraction for recommendation explanations.

Generates concise, plain-English explanations for why a hackathon matches
an owner's profile.

Rules:
- Core scoring and eligibility are strictly deterministic Python logic.
- AI is used only for augmenting explanations and theme summaries.
- If AI keys are not configured or external calls fail, FallbackAIProvider
  transparently generates structured, deterministic explanations with zero downtime.
"""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod

import httpx

from hackathon_tracker.config import settings

logger = logging.getLogger(__name__)

_INELIGIBLE_CLAIM_RE = re.compile(
    r"\b(?:you\s+are\s+not\s+eligible|you\s+are\s+ineligible|not\s+eligible|ineligible|"
    r"you\s+do\s+not\s+qualify|you\s+don't\s+qualify|disqualified|does\s+not\s+meet\s+eligibility)\b",
    re.IGNORECASE,
)
_POSITIVE_ELIGIBLE_CLAIM_RE = re.compile(
    r"\b(?:you\s+are\s+eligible|you're\s+eligible|fully\s+eligible|confirmed\s+eligible|"
    r"you\s+qualify\s+for|meets\s+all\s+eligibility|you\s+meet\s+all\s+eligibility(?:\s+requirements)?|"
    r"meet\s+all\s+eligibility\s+requirements|marked\s+as\s+eligible|"
    r"eligibility\s*(?::|status(?:\s+is)?)\s*eligible)\b",
    re.IGNORECASE,
)
_MANUAL_OR_UNKNOWN_CLAIM_RE = re.compile(
    r"\b(?:requires\s+manual\s+verification|eligibility\s+is\s+(?:marked\s+as\s+)?unknown)\b",
    re.IGNORECASE,
)


def validate_explanation_preserves_eligibility(explanation: str, eligibility_status: str) -> bool:
    """Ensures AI-generated explanation text never contradicts deterministic EligibilityStatus."""
    text = (explanation or "").strip()
    if not text:
        return False
    status_norm = (eligibility_status or "").strip().lower()

    if status_norm == "eligible":
        if _INELIGIBLE_CLAIM_RE.search(text):
            return False
        if _MANUAL_OR_UNKNOWN_CLAIM_RE.search(text):
            return False
        return True
    if status_norm == "ineligible":
        if _POSITIVE_ELIGIBLE_CLAIM_RE.search(text):
            return False
        if _MANUAL_OR_UNKNOWN_CLAIM_RE.search(text):
            return False
        return True
    if status_norm in {"unknown", "requires_manual_verification"}:
        if _POSITIVE_ELIGIBLE_CLAIM_RE.search(text):
            return False
        if _INELIGIBLE_CLAIM_RE.search(text):
            return False
        return True
    return True


class BaseAIProvider(ABC):
    """Abstract interface for AI explanation providers."""

    @abstractmethod
    def generate_explanation(
        self,
        hackathon_title: str,
        description: str | None,
        matched_themes: list[str],
        matched_technologies: list[str],
        eligibility_status: str,
        eligibility_summary: str,
        score: float,
        score_breakdown: dict,
    ) -> str:
        """Generates a concise explanation of why the hackathon matches."""
        pass


class FallbackAIProvider(BaseAIProvider):
    """Deterministic non-AI explanation generator used when no AI key is set or on failure."""

    def generate_explanation(
        self,
        hackathon_title: str,
        description: str | None,
        matched_themes: list[str],
        matched_technologies: list[str],
        eligibility_status: str,
        eligibility_summary: str,
        score: float,
        score_breakdown: dict,
    ) -> str:
        score_pct = int(round(score * 100))
        reasons: list[str] = []

        if matched_themes:
            reasons.append(f"themes matching your interests ({', '.join(matched_themes[:3])})")
        if matched_technologies:
            reasons.append(f"technologies in your stack ({', '.join(matched_technologies[:3])})")

        why_matched = (
            f"Matches your profile on {', and '.join(reasons)}."
            if reasons
            else "General match based on location and eligibility."
        )

        status_norm = (eligibility_status or "").strip().lower()
        if status_norm == "requires_manual_verification":
            elig_str = f"Eligibility requires manual verification: {eligibility_summary}"
        else:
            elig_str = f"Eligibility is marked as {status_norm.upper()}: {eligibility_summary}"

        return f"{hackathon_title} scored {score_pct}%. {why_matched} {elig_str}"


class OpenAIProvider(BaseAIProvider):
    """OpenAI implementation using lightweight HTTP completions with fallback safety."""

    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        self.api_key = api_key
        self.model = model
        self._fallback = FallbackAIProvider()

    def generate_explanation(
        self,
        hackathon_title: str,
        description: str | None,
        matched_themes: list[str],
        matched_technologies: list[str],
        eligibility_status: str,
        eligibility_summary: str,
        score: float,
        score_breakdown: dict,
    ) -> str:
        if not self.api_key:
            return self._fallback.generate_explanation(
                hackathon_title, description, matched_themes, matched_technologies,
                eligibility_status, eligibility_summary, score, score_breakdown
            )

        prompt = (
            f"Generate a concise 2-sentence recommendation for the developer:\n"
            f"Event: {hackathon_title}\n"
            f"Match Score: {int(score * 100)}%\n"
            f"Matched Themes: {', '.join(matched_themes) if matched_themes else 'None'}\n"
            f"Matched Tech: {', '.join(matched_technologies) if matched_technologies else 'None'}\n"
            f"Eligibility: {eligibility_status.upper()} ({eligibility_summary})\n"
            f"Explain why this matches their preferences and highlight any eligibility notice."
        )

        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": "You are a concise tech hackathon recommendation assistant."},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 120,
                "temperature": 0.3,
            }
            with httpx.Client(timeout=4.0) as client:
                res = client.post("https://api.openai.com/v1/chat/completions", headers=headers, json=payload)
                if res.status_code == 200:
                    data = res.json()
                    content = data["choices"][0]["message"]["content"].strip()
                    if content:
                        if validate_explanation_preserves_eligibility(content, eligibility_status):
                            return content
                        logger.warning(
                            "OpenAI explanation contradicted deterministic eligibility (%s). Falling back to deterministic generator.",
                            eligibility_status,
                        )
        except Exception as err:
            logger.warning("OpenAI explanation call failed: %s. Falling back to deterministic generator.", err)

        return self._fallback.generate_explanation(
            hackathon_title, description, matched_themes, matched_technologies,
            eligibility_status, eligibility_summary, score, score_breakdown
        )


def get_ai_provider() -> BaseAIProvider:
    """Factory returning the active AI provider based on environment settings."""
    provider_name = (settings.AI_PROVIDER or "").lower().strip()

    if provider_name == "openai" and settings.OPENAI_API_KEY:
        return OpenAIProvider(api_key=settings.OPENAI_API_KEY, model=settings.AI_MODEL)

    return FallbackAIProvider()
