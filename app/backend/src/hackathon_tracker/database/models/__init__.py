"""Database models package — imports all models so SQLAlchemy relationships resolve."""
from hackathon_tracker.database.models.user import User, UserPreference, NotificationPreference
from hackathon_tracker.database.models.hackathon import Hackathon, HackathonStage
from hackathon_tracker.database.models.source import Source, HackathonSource, HackathonAsset
from hackathon_tracker.database.models.extraction import ExtractionRecord
from hackathon_tracker.database.models.social import UserHackathon, MatchResult
from hackathon_tracker.database.models.notification import Notification
from hackathon_tracker.database.models.ingestion import IngestionRun

__all__ = [
    "User",
    "UserPreference",
    "NotificationPreference",
    "Hackathon",
    "HackathonStage",
    "Source",
    "HackathonSource",
    "HackathonAsset",
    "ExtractionRecord",
    "UserHackathon",
    "MatchResult",
    "Notification",
    "IngestionRun",
]
