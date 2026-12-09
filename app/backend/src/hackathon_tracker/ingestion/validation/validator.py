"""Validation layer for normalized hackathon records."""

from __future__ import annotations

from typing import List

from hackathon_tracker.ingestion.models import (
    NormalizedHackathon,
    ValidationResult,
    ValidationStatus,
)


class Validator:
    """Validates normalized hackathon records, distinguishing complete, partial, and invalid."""

    def validate(self, item: NormalizedHackathon) -> ValidationResult:
        errors: List[str] = []
        warnings: List[str] = []

        # 1. Essential Hard Requirements
        if not item.title or not item.title.strip() or item.title == "Untitled Hackathon":
            errors.append("Title is missing or empty.")

        if not item.source_url or not item.source_url.startswith(("http://", "https://")):
            errors.append("Valid source URL is required.")

        # 2. Contradictory Data Checks (Hard Errors)
        if item.event_starts_at and item.event_ends_at:
            if item.event_ends_at < item.event_starts_at:
                errors.append(
                    f"event_ends_at ({item.event_ends_at}) is before event_starts_at ({item.event_starts_at})."
                )

        if item.min_team_size and item.max_team_size:
            if item.min_team_size > item.max_team_size:
                errors.append(
                    f"min_team_size ({item.min_team_size}) exceeds max_team_size ({item.max_team_size})."
                )

        if item.prize_value_usd is not None and item.prize_value_usd < 0:
            errors.append("prize_value_usd cannot be negative.")

        if item.prize_amount_inr is not None and item.prize_amount_inr < 0:
            errors.append("prize_amount_inr cannot be negative.")

        if errors:
            return ValidationResult(
                status=ValidationStatus.INVALID,
                data=item,
                errors=errors,
                warnings=warnings,
            )

        # 3. Soft Quality Checks (Warnings -> Partially Complete)
        for stage in item.stages:
            if stage.starts_at_utc and stage.ends_at_utc and stage.ends_at_utc < stage.starts_at_utc:
                warnings.append(
                    f"Stage '{stage.name}' ends_at_utc ({stage.ends_at_utc}) is before starts_at_utc ({stage.starts_at_utc})."
                )
            if stage.is_deadline and not stage.is_timezone_known and stage.raw_date_string:
                warnings.append(
                    f"Stage '{stage.name}' deadline has unverified timezone; reminders are gated."
                )

        if not item.registration_deadline:
            warnings.append("Registration deadline is not specified.")

        if not item.event_starts_at:
            warnings.append("Event start date is not specified.")

        if not item.description or len(item.description) < 20:
            warnings.append("Description is missing or very short.")

        if warnings:
            return ValidationResult(
                status=ValidationStatus.PARTIALLY_COMPLETE,
                data=item,
                errors=[],
                warnings=warnings,
            )

        return ValidationResult(
            status=ValidationStatus.VALID,
            data=item,
            errors=[],
            warnings=[],
        )
