"""Pydantic schemas for User and their preferences.

The Hackathon Tracker has a single owner (you).
These schemas describe the owner's profile and notification settings.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, model_validator

from hackathon_tracker.database.models.enums import (
    EducationLevel,
    ExperienceLevel,
    InstitutionCategory,
    OnlineOfflinePreference,
    SoloOrTeamPreference,
    StudentStatus,
)
from hackathon_tracker.schemas.common import AppBaseModel, StrictInputModel, UUIDType


def _clean_optional_str(value: Any) -> Any:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    return value


def _clean_string_list(value: Any) -> Any:
    if isinstance(value, list):
        seen: set[str] = set()
        cleaned_items: list[str] = []
        for item in value:
            if isinstance(item, str):
                trimmed = item.strip()
                if trimmed and trimmed.lower() not in seen:
                    seen.add(trimmed.lower())
                    cleaned_items.append(trimmed)
        return cleaned_items
    return value


def _normalize_enum_str(value: Any, alias_map: dict[str, str] | None = None) -> Any:
    if isinstance(value, str):
        cleaned = value.strip().lower().replace("-", "_").replace(" ", "_")
        if not cleaned:
            return None
        if alias_map and cleaned in alias_map:
            return alias_map[cleaned]
        return cleaned
    return value


class UserResponse(AppBaseModel):
    """Public profile data for a user."""

    id: UUIDType
    email: str
    display_name: str | None = None
    is_active: bool
    is_owner: bool
    created_at: datetime
    updated_at: datetime | None = None


class UserPreferenceCreate(StrictInputModel):
    """Fields to set when creating the owner's preferences for the first time."""

    skills: list[str] | None = Field(default_factory=list)
    interests: list[str] | None = Field(default_factory=list)
    preferred_themes: list[str] | None = Field(default_factory=list)
    education_level: EducationLevel | None = None
    experience_level: ExperienceLevel | None = None
    location_preference: OnlineOfflinePreference | None = None
    preferred_countries: list[str] | None = Field(default_factory=list)
    max_team_size_preference: int | None = None
    min_prize_pool_usd: float | None = None


class UserPreferenceUpdate(AppBaseModel):
    """Update any subset of the owner's preferences (all fields optional)."""

    country: str | None = Field(default=None, max_length=100)
    preferred_location: str | None = Field(default=None, max_length=255)
    education_level: EducationLevel | None = None
    degree_field: str | None = Field(default=None, max_length=255)
    college_name: str | None = Field(default=None, max_length=255)
    college_aliases: list[str] | None = None
    institution_category: InstitutionCategory | None = None
    branch: str | None = Field(default=None, max_length=255)
    academic_year: int | None = Field(default=None, ge=1, le=6)
    graduation_year: int | None = Field(default=None, ge=2020, le=2035)
    student_status: StudentStatus | None = None
    indian_resident: bool | None = None
    age: int | None = Field(default=None, ge=10, le=100)
    interests: list[str] | None = None
    technologies: list[str] | None = None
    skills: list[str] | None = None
    themes: list[str] | None = None
    preferred_themes: list[str] | None = None
    preferred_categories: list[str] | None = None
    online_offline_preference: OnlineOfflinePreference | None = None
    location_preference: OnlineOfflinePreference | None = None
    preferred_countries: list[str] | None = None
    team_size_min: int | None = Field(default=None, ge=1, le=50)
    team_size_max: int | None = Field(default=None, ge=1, le=50)
    max_team_size_preference: int | None = Field(default=None, ge=1, le=50)
    cross_college_open: bool | None = None
    solo_or_team_preference: SoloOrTeamPreference | None = None
    experience_level: ExperienceLevel | None = None
    min_prize_pool_usd: float | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_preference_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            normalized = dict(data)

            for str_field in ("country", "preferred_location", "degree_field", "college_name", "branch"):
                if str_field in normalized:
                    normalized[str_field] = _clean_optional_str(normalized[str_field])

            for list_field in (
                "interests",
                "technologies",
                "skills",
                "themes",
                "preferred_themes",
                "preferred_countries",
                "college_aliases",
                "preferred_categories",
            ):
                if list_field in normalized:
                    normalized[list_field] = _clean_string_list(normalized[list_field])

            if "institution_category" in normalized:
                normalized["institution_category"] = _normalize_enum_str(
                    normalized["institution_category"],
                    {"iits": "iit", "nits": "nit", "iiits": "iiit"},
                )
            if "student_status" in normalized:
                normalized["student_status"] = _normalize_enum_str(normalized["student_status"])
            if "solo_or_team_preference" in normalized:
                normalized["solo_or_team_preference"] = _normalize_enum_str(
                    normalized["solo_or_team_preference"],
                    {"any": "either", "both": "either"},
                )
            for enum_field in (
                "education_level",
                "online_offline_preference",
                "location_preference",
                "experience_level",
            ):
                if enum_field in normalized:
                    normalized[enum_field] = _normalize_enum_str(normalized[enum_field])

            if "skills" in normalized and (
                "technologies" not in normalized
                or (normalized["technologies"] is None and normalized["skills"] is not None)
            ):
                normalized["technologies"] = normalized["skills"]
            if "technologies" in normalized and (
                "skills" not in normalized
                or (normalized["skills"] is None and normalized["technologies"] is not None)
            ):
                normalized["skills"] = normalized["technologies"]

            if "preferred_themes" in normalized and (
                "themes" not in normalized
                or (normalized["themes"] is None and normalized["preferred_themes"] is not None)
            ):
                normalized["themes"] = normalized["preferred_themes"]
            if "themes" in normalized and (
                "preferred_themes" not in normalized
                or (normalized["preferred_themes"] is None and normalized["themes"] is not None)
            ):
                normalized["preferred_themes"] = normalized["themes"]

            if "location_preference" in normalized and (
                "online_offline_preference" not in normalized
                or (
                    normalized["online_offline_preference"] is None
                    and normalized["location_preference"] is not None
                )
            ):
                normalized["online_offline_preference"] = normalized["location_preference"]
            if "online_offline_preference" in normalized and (
                "location_preference" not in normalized
                or (
                    normalized["location_preference"] is None
                    and normalized["online_offline_preference"] is not None
                )
            ):
                normalized["location_preference"] = normalized["online_offline_preference"]

            if "max_team_size_preference" in normalized and (
                "team_size_max" not in normalized
                or (
                    normalized["team_size_max"] is None
                    and normalized["max_team_size_preference"] is not None
                )
            ):
                normalized["team_size_max"] = normalized["max_team_size_preference"]
            if "team_size_max" in normalized and (
                "max_team_size_preference" not in normalized
                or (
                    normalized["max_team_size_preference"] is None
                    and normalized["team_size_max"] is not None
                )
            ):
                normalized["max_team_size_preference"] = normalized["team_size_max"]

            if (
                "country" in normalized
                and "preferred_countries" not in normalized
                and normalized["country"]
            ):
                normalized["preferred_countries"] = [normalized["country"]]

            return normalized
        return data

    @model_validator(mode="after")
    def validate_team_size_range(self) -> UserPreferenceUpdate:
        if (
            self.team_size_min is not None
            and self.team_size_max is not None
            and self.team_size_min > self.team_size_max
        ):
            raise ValueError("team_size_min must be less than or equal to team_size_max.")
        return self


class UserPreferenceResponse(AppBaseModel):
    """Full preference object returned from the API."""

    id: UUIDType
    user_id: UUIDType
    country: str | None = None
    preferred_location: str | None = None
    education_level: EducationLevel | None = None
    degree_field: str | None = None
    college_name: str | None = None
    college_aliases: list[str] | None = None
    institution_category: InstitutionCategory | None = None
    branch: str | None = None
    academic_year: int | None = None
    graduation_year: int | None = None
    student_status: StudentStatus | None = None
    indian_resident: bool | None = None
    age: int | None = None
    interests: list[str] | None = None
    technologies: list[str] | None = None
    skills: list[str] | None = None
    themes: list[str] | None = None
    preferred_themes: list[str] | None = None
    preferred_categories: list[str] | None = None
    online_offline_preference: OnlineOfflinePreference | None = None
    location_preference: OnlineOfflinePreference | None = None
    preferred_countries: list[str] | None = None
    team_size_min: int | None = None
    team_size_max: int | None = None
    max_team_size_preference: int | None = None
    cross_college_open: bool | None = None
    solo_or_team_preference: SoloOrTeamPreference | None = None
    experience_level: ExperienceLevel | None = None
    min_prize_pool_usd: float | None = None
    created_at: datetime
    updated_at: datetime | None = None

    @model_validator(mode="before")
    @classmethod
    def map_orm_preferences(cls, data: Any) -> Any:
        if isinstance(data, dict):
            mapped = dict(data)
            if "skills" in mapped and (
                "technologies" not in mapped
                or (mapped["technologies"] is None and mapped["skills"] is not None)
            ):
                mapped["technologies"] = mapped["skills"]
            if "technologies" in mapped and (
                "skills" not in mapped
                or (mapped["skills"] is None and mapped["technologies"] is not None)
            ):
                mapped["skills"] = mapped["technologies"]
            if "preferred_themes" in mapped and (
                "themes" not in mapped
                or (mapped["themes"] is None and mapped["preferred_themes"] is not None)
            ):
                mapped["themes"] = mapped["preferred_themes"]
            if "themes" in mapped and (
                "preferred_themes" not in mapped
                or (mapped["preferred_themes"] is None and mapped["themes"] is not None)
            ):
                mapped["preferred_themes"] = mapped["themes"]
            if "location_preference" in mapped and "online_offline_preference" not in mapped:
                mapped["online_offline_preference"] = mapped["location_preference"]
            if "online_offline_preference" in mapped and "location_preference" not in mapped:
                mapped["location_preference"] = mapped["online_offline_preference"]
            if "max_team_size_preference" in mapped and "team_size_max" not in mapped:
                mapped["team_size_max"] = mapped["max_team_size_preference"]
            if "team_size_max" in mapped and "max_team_size_preference" not in mapped:
                mapped["max_team_size_preference"] = mapped["team_size_max"]
            if "country" in mapped and "preferred_countries" not in mapped and mapped["country"]:
                mapped["preferred_countries"] = [mapped["country"]]
            for enum_field in ("institution_category", "student_status", "solo_or_team_preference"):
                if enum_field in mapped and mapped[enum_field] is not None:
                    alias_map = {"any": "either", "both": "either"} if enum_field == "solo_or_team_preference" else None
                    mapped[enum_field] = _normalize_enum_str(mapped[enum_field], alias_map)
            return mapped

        res: dict[str, Any] = {}
        for k in cls.model_fields.keys():
            if hasattr(data, k):
                res[k] = getattr(data, k)

        # Normalize optional string-backed enums safely
        for enum_field in ("institution_category", "student_status", "solo_or_team_preference"):
            val = res.get(enum_field)
            if isinstance(val, str):
                alias_map = {"any": "either", "both": "either"} if enum_field == "solo_or_team_preference" else None
                res[enum_field] = _normalize_enum_str(val, alias_map)

        # Populate aliases from ORM attributes (supporting legacy rows where skills is None)
        skills_val = getattr(data, "skills", None)
        tech_val = getattr(data, "technologies", None)
        if skills_val is not None:
            res["skills"] = skills_val
            res["technologies"] = tech_val if tech_val is not None else skills_val
        elif tech_val is not None:
            res["skills"] = tech_val
            res["technologies"] = tech_val

        if getattr(data, "themes", None) is not None:
            res["preferred_themes"] = data.themes
            res["themes"] = data.themes
        if getattr(data, "online_offline_preference", None) is not None:
            res["location_preference"] = data.online_offline_preference
            res["online_offline_preference"] = data.online_offline_preference
        if getattr(data, "team_size_max", None) is not None:
            res["max_team_size_preference"] = data.team_size_max
            res["team_size_max"] = data.team_size_max
        if getattr(data, "country", None) is not None and data.country:
            res["preferred_countries"] = [data.country]
            res["country"] = data.country
        return res
