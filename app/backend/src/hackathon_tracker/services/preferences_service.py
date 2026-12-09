"""Owner preferences management service.

Handles retrieving and updating owner preferences used for eligibility and matching.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from hackathon_tracker.database.models.enums import (
    EducationLevel,
    ExperienceLevel,
    OnlineOfflinePreference,
)
from hackathon_tracker.database.models.user import User, UserPreference
from hackathon_tracker.schemas.user import UserPreferenceResponse, UserPreferenceUpdate


class PreferencesService:
    """Service for owner preferences persistence."""

    def __init__(self, db: Session):
        self.db = db

    def get_or_create_owner(self) -> User:
        """Finds the existing application owner or creates the initial owner record."""
        stmt = select(User).where(User.is_owner.is_(True))
        owner = self.db.scalar(stmt)
        if not owner:
            owner = User(
                id=uuid.uuid4(),
                email="owner@hackathontracker.local",
                display_name="Project Owner",
                is_owner=True,
                is_active=True,
            )
            self.db.add(owner)
            self.db.commit()
            self.db.refresh(owner)
        return owner

    def get_owner_preferences(self) -> UserPreferenceResponse:
        """Retrieves the owner's preferences, creating a default profile if none exists."""
        owner = self.get_or_create_owner()
        stmt = select(UserPreference).where(UserPreference.user_id == owner.id)
        pref = self.db.scalar(stmt)

        if not pref:
            default_tech = ["Python", "FastAPI", "React", "TypeScript", "PostgreSQL"]
            pref = UserPreference(
                id=uuid.uuid4(),
                user_id=owner.id,
                country="India",
                preferred_location="Bangalore",
                online_offline_preference=OnlineOfflinePreference.ANY,
                education_level=EducationLevel.UNDERGRADUATE,
                degree_field="Computer Science",
                interests=["AI", "Machine Learning", "Web3", "Open Source"],
                technologies=list(default_tech),
                skills=list(default_tech),
                themes=["AI", "Healthcare", "Education", "Developer Tools"],
                team_size_min=1,
                team_size_max=4,
                experience_level=ExperienceLevel.INTERMEDIATE,
            )
            self.db.add(pref)
            self.db.commit()
            self.db.refresh(pref)

        return UserPreferenceResponse.model_validate(pref)

    def update_owner_preferences(self, update_data: UserPreferenceUpdate) -> UserPreferenceResponse:
        """Updates owner preferences with the provided fields (preserving untouched fields)."""
        owner = self.get_or_create_owner()
        stmt = select(UserPreference).where(UserPreference.user_id == owner.id)
        pref = self.db.scalar(stmt)

        if not pref:
            pref = UserPreference(id=uuid.uuid4(), user_id=owner.id)
            self.db.add(pref)

        fields_set = update_data.model_fields_set

        # Validate merged team size bounds before mutating or committing
        next_min = update_data.team_size_min if "team_size_min" in fields_set else pref.team_size_min
        if "team_size_max" in fields_set or "max_team_size_preference" in fields_set:
            next_max = (
                update_data.team_size_max
                if update_data.team_size_max is not None
                else update_data.max_team_size_preference
            )
        else:
            next_max = pref.team_size_max

        if next_min is not None and next_max is not None and next_min > next_max:
            raise ValueError("team_size_min cannot be greater than team_size_max.")

        # Reject contradictory non-null skills and technologies in the same request
        if (
            "skills" in fields_set
            and "technologies" in fields_set
            and update_data.skills is not None
            and update_data.technologies is not None
            and {s.strip().lower() for s in update_data.skills}
            != {t.strip().lower() for t in update_data.technologies}
        ):
            raise ValueError(
                "Conflicting 'skills' and 'technologies' values provided; provide matching lists or only one of the two."
            )

        # Location & country
        if "country" in fields_set:
            pref.country = update_data.country
        elif "preferred_countries" in fields_set:
            pref.country = update_data.preferred_countries[0] if update_data.preferred_countries else None

        if "preferred_location" in fields_set:
            pref.preferred_location = update_data.preferred_location

        # Non-nullable enum fields (ignore explicit None to avoid IntegrityError)
        if update_data.education_level is not None:
            pref.education_level = update_data.education_level

        if "degree_field" in fields_set:
            pref.degree_field = update_data.degree_field

        # Extended private student/college profile fields (all nullable)
        if "college_name" in fields_set:
            pref.college_name = update_data.college_name

        if "college_aliases" in fields_set:
            pref.college_aliases = update_data.college_aliases

        if "institution_category" in fields_set:
            pref.institution_category = (
                update_data.institution_category.value
                if update_data.institution_category is not None
                else None
            )

        if "branch" in fields_set:
            pref.branch = update_data.branch

        if "academic_year" in fields_set:
            pref.academic_year = update_data.academic_year

        if "graduation_year" in fields_set:
            pref.graduation_year = update_data.graduation_year

        if "student_status" in fields_set:
            pref.student_status = (
                update_data.student_status.value
                if update_data.student_status is not None
                else None
            )

        if "indian_resident" in fields_set:
            pref.indian_resident = update_data.indian_resident

        if "age" in fields_set:
            pref.age = update_data.age

        if "interests" in fields_set:
            pref.interests = update_data.interests

        # Bidirectional sync for skills and technologies
        if "skills" in fields_set or "technologies" in fields_set:
            synced_skills = (
                update_data.skills
                if update_data.skills is not None
                else update_data.technologies
            )
            pref.skills = list(synced_skills) if synced_skills is not None else None
            pref.technologies = list(synced_skills) if synced_skills is not None else None

        # Themes
        if "themes" in fields_set or "preferred_themes" in fields_set:
            pref.themes = (
                update_data.themes
                if update_data.themes is not None
                else update_data.preferred_themes
            )

        if "preferred_categories" in fields_set:
            pref.preferred_categories = update_data.preferred_categories

        # Online/offline mode (non-nullable enum)
        if update_data.online_offline_preference is not None:
            pref.online_offline_preference = update_data.online_offline_preference
        elif update_data.location_preference is not None:
            pref.online_offline_preference = update_data.location_preference

        # Team sizes & participation preferences
        if "team_size_min" in fields_set:
            pref.team_size_min = next_min
        if "team_size_max" in fields_set or "max_team_size_preference" in fields_set:
            pref.team_size_max = next_max

        if "cross_college_open" in fields_set:
            pref.cross_college_open = update_data.cross_college_open

        if "solo_or_team_preference" in fields_set:
            pref.solo_or_team_preference = (
                update_data.solo_or_team_preference.value
                if update_data.solo_or_team_preference is not None
                else None
            )

        if update_data.experience_level is not None:
            pref.experience_level = update_data.experience_level

        self.db.commit()
        self.db.refresh(pref)

        return UserPreferenceResponse.model_validate(pref)
