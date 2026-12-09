"""
Shared enum definitions for database models and Pydantic schemas.

Enums define the allowed values for fields that have a fixed set of options.
Example: a hackathon can only have one participation mode — online, offline, or hybrid.
Using enums prevents invalid data from being stored.
"""
import enum


class ParticipationMode(str, enum.Enum):
    """How a hackathon is conducted — in person, remotely, or a mix."""
    ONLINE = "online"
    OFFLINE = "offline"
    HYBRID = "hybrid"
    UNKNOWN = "unknown"


class RegistrationStatus(str, enum.Enum):
    """Current state of hackathon registration."""
    OPEN = "open"
    CLOSED = "closed"
    UPCOMING = "upcoming"
    UNKNOWN = "unknown"


class EventStatus(str, enum.Enum):
    """Current state of the hackathon event itself."""
    UPCOMING = "upcoming"
    ONGOING = "ongoing"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class VerificationStatus(str, enum.Enum):
    """
    How confident we are in the data quality for this hackathon.
    - verified:   We checked the data recently and it looks correct.
    - unverified: Data was collected but not cross-checked.
    - conflicted: Different sources disagree (e.g., different deadlines).
    - stale:      The data was verified before but it has not been rechecked recently.
    """
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    CONFLICTED = "conflicted"
    STALE = "stale"


class EligibilityStatus(str, enum.Enum):
    """
    Whether the owner is eligible to participate.
    UNKNOWN means we do not have enough information to decide — never assume eligible.
    REQUIRES_MANUAL_VERIFICATION means ambiguous/subjective rules require human review.
    """
    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    UNKNOWN = "unknown"
    REQUIRES_MANUAL_VERIFICATION = "requires_manual_verification"


class EligibilityConfidenceLevel(str, enum.Enum):
    """Confidence tier for a deterministic eligibility evaluation."""
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


class InstitutionCategory(str, enum.Enum):
    """Category of the owner's educational institution."""
    IIT = "iit"
    NIT = "nit"
    IIIT = "iiit"
    BITS = "bits"
    IISC = "iisc"
    CENTRAL_UNIVERSITY = "central_university"
    STATE_UNIVERSITY = "state_university"
    PRIVATE_UNIVERSITY = "private_university"
    AUTONOMOUS_COLLEGE = "autonomous_college"
    OTHER = "other"


class StudentStatus(str, enum.Enum):
    """Current academic or professional status of the owner."""
    STUDENT = "student"
    WORKING_PROFESSIONAL = "working_professional"
    RECENT_GRADUATE = "recent_graduate"
    HIGH_SCHOOL = "high_school"
    OTHER = "other"


class SoloOrTeamPreference(str, enum.Enum):
    """Owner's preference for solo vs team participation."""
    SOLO = "solo"
    TEAM = "team"
    EITHER = "either"


class AssetType(str, enum.Enum):
    """Type of visual or document asset associated with a hackathon."""
    IMAGE = "image"
    PDF = "pdf"
    POSTER = "poster"
    SCREENSHOT = "screenshot"
    OTHER = "other"


class AssetProcessingStatus(str, enum.Enum):
    """State of Docling/OCR processing for a downloaded asset."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ExtractionMethod(str, enum.Enum):
    """How a piece of information was extracted from a source."""
    DOCLING = "docling"
    OCR = "ocr"
    HTML = "html"
    RSS = "rss"
    API = "api"
    PLAYWRIGHT = "playwright"


class ConnectorType(str, enum.Enum):
    """What technology is used to collect data from a source platform."""
    RSS = "rss"
    API = "api"
    HTML = "html"
    PLAYWRIGHT = "playwright"


class NotificationType(str, enum.Enum):
    """What kind of reminder this notification represents."""
    DEADLINE_7D = "deadline_7d"
    DEADLINE_3D = "deadline_3d"
    DEADLINE_1D = "deadline_1d"
    CUSTOM = "custom"


class IndiaRelevanceCategory(str, enum.Enum):
    """Geographic relevance of a hackathon to Indian developers."""
    INDIA_BASED = "INDIA_BASED"
    INDIA_ACCESSIBLE = "INDIA_ACCESSIBLE"
    UNKNOWN = "UNKNOWN"


class NotificationChannel(str, enum.Enum):
    """Delivery channel for notifications."""
    EMAIL = "email"
    TELEGRAM = "telegram"


class NotificationStatus(str, enum.Enum):
    """Delivery state of a notification."""
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    CANCELLED = "cancelled"


class IngestionRunType(str, enum.Enum):
    """What triggered this data collection run."""
    SCHEDULED = "scheduled"
    MANUAL = "manual"
    STARTUP = "startup"


class IngestionRunStatus(str, enum.Enum):
    """Outcome of a data collection run."""
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"


class EducationLevel(str, enum.Enum):
    """Owner's current or most recent education level."""
    HIGH_SCHOOL = "high_school"
    UNDERGRADUATE = "undergraduate"
    GRADUATE = "graduate"
    POSTGRADUATE = "postgraduate"
    OTHER = "other"
    ANY = "any"


class OnlineOfflinePreference(str, enum.Enum):
    """Owner's preferred hackathon format."""
    ONLINE = "online"
    OFFLINE = "offline"
    HYBRID = "hybrid"
    ANY = "any"


class ExperienceLevel(str, enum.Enum):
    """Owner's self-assessed experience level for hackathons."""
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    ANY = "any"


class FreshnessStatus(str, enum.Enum):
    """Data freshness state for a collected hackathon record."""
    VERIFIED = "verified"
    POSSIBLY_OUTDATED = "possibly_outdated"
    CHANGED = "changed"
    UNAVAILABLE = "unavailable"
    EXPIRED = "expired"


class SourceHealthStatus(str, enum.Enum):
    """Collection health status for an external hackathon source."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    BLOCKED = "blocked"
    FAILING = "failing"
    UNKNOWN = "unknown"


class StageType(str, enum.Enum):
    """Type of stage or deadline within a multi-stage hackathon event."""
    REGISTRATION = "registration"
    IDEA_SUBMISSION = "idea_submission"
    PPT_SUBMISSION = "ppt_submission"
    PROTOTYPE_SUBMISSION = "prototype_submission"
    PRELIMINARY_ROUND = "preliminary_round"
    SCREENING_ROUND = "screening_round"
    FINAL_SUBMISSION = "final_submission"
    PHYSICAL_FINALE = "physical_finale"
    DEMO_DAY = "demo_day"
    OTHER = "other"
