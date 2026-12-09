"""IST Timezone Precision Engine.

Provides accurate normalization of Indian Standard Time (IST) and global timezones
to UTC using standard IANA identifiers (Asia/Kolkata).
Enforces notification safety by ensuring events with unknown or ambiguous timezones
never fabricate UTC instants, preserving raw date strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil import parser as date_parser
from dateutil import tz

# Standard IANA identifier for Indian Standard Time
IANA_KOLKATA = "Asia/Kolkata"

# Standard fixed IST offset and ZoneInfo (India does not observe Daylight Saving Time)
IST_OFFSET = timezone(timedelta(hours=5, minutes=30), name="IST")
try:
    IST_ZONE: ZoneInfo | timezone = ZoneInfo(IANA_KOLKATA)
except (ZoneInfoNotFoundError, Exception):
    IST_ZONE = IST_OFFSET

# Mapping of common Indian timezone labels/abbreviations
IST_LABELS = {
    "ist",
    "indian standard time",
    "asia/kolkata",
    "asia/calcutta",
    "utc+05:30",
    "+05:30",
    "+0530",
    "gmt+05:30",
    "utc+5:30",
}

# Regex to detect explicit IST indicators in raw date strings
IST_STRING_PATTERN = re.compile(
    r"(?:\bIST\b|\bIndian\s+Standard\s+Time\b|\bAsia/(?:Kolkata|Calcutta)\b|\+(?:05:?30|5:30))",
    re.IGNORECASE,
)

# Regex to detect an explicit time-of-day component (guards against date-only midnight fabrication)
_TIME_COMPONENT_PATTERN = re.compile(
    r"(?:\d{1,2}:\d{2}|T\d{2}\b|\b\d{1,2}\s*(?:am|pm)\b)",
    re.IGNORECASE,
)

# Common fixed-offset abbreviations for global hackathon platforms
_COMMON_TZINFOS: Dict[str, Any] = {
    "IST": IST_OFFSET,
    "UTC": timezone.utc,
    "GMT": timezone.utc,
    "Z": timezone.utc,
    "Asia/Kolkata": IST_OFFSET,
    "Asia/Calcutta": IST_OFFSET,
    "EST": timezone(timedelta(hours=-5), name="EST"),
    "EDT": timezone(timedelta(hours=-4), name="EDT"),
    "CST": timezone(timedelta(hours=-6), name="CST"),
    "CDT": timezone(timedelta(hours=-5), name="CDT"),
    "MST": timezone(timedelta(hours=-7), name="MST"),
    "MDT": timezone(timedelta(hours=-6), name="MDT"),
    "PST": timezone(timedelta(hours=-8), name="PST"),
    "PDT": timezone(timedelta(hours=-7), name="PDT"),
    "BST": timezone(timedelta(hours=1), name="BST"),
    "CET": timezone(timedelta(hours=1), name="CET"),
    "CEST": timezone(timedelta(hours=2), name="CEST"),
    "JST": timezone(timedelta(hours=9), name="JST"),
    "SGT": timezone(timedelta(hours=8), name="SGT"),
}


def to_ist(dt: Optional[datetime], is_timezone_known: bool = True) -> Optional[datetime]:
    """Converts a UTC (or naive-UTC from SQLite) datetime to Asia/Kolkata (+05:30).

    Returns None when dt is None or is_timezone_known is False.
    """
    if dt is None or not is_timezone_known:
        return None
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    return aware.astimezone(IST_ZONE)


def format_ist_iso(dt: Optional[datetime], is_timezone_known: bool = True) -> Optional[str]:
    """Formats a verified datetime as an Asia/Kolkata ISO-8601 string (+05:30).

    Returns None when dt is None or is_timezone_known is False.
    """
    ist_dt = to_ist(dt, is_timezone_known=is_timezone_known)
    return ist_dt.isoformat() if ist_dt is not None else None


@dataclass
class NormalizedDateResult:
    """Standardized normalized date output schema with provenance."""

    utc_datetime: Optional[datetime]
    is_timezone_known: bool
    source_timezone: Optional[str]
    original_date_str: Optional[str]
    normalization_method: str  # "EXPLICIT_IST" | "EXPLICIT_OFFSET" | "IANA_CONVERSION" | "UNKNOWN_FALLBACK"
    confidence: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        """Serializes result for JSON storage in raw_data."""
        return {
            "utc_datetime": self.utc_datetime.isoformat() if self.utc_datetime else None,
            "is_timezone_known": self.is_timezone_known,
            "source_timezone": self.source_timezone,
            "original_date_str": self.original_date_str,
            "normalization_method": self.normalization_method,
            "confidence": self.confidence,
        }


class ISTTimezoneEngine:
    """Engine for timezone normalization with Indian Standard Time precision."""

    @classmethod
    def is_ist_label(cls, label: Optional[str]) -> bool:
        """Determines if a timezone identifier or string represents IST."""
        if not label:
            return False
        cleaned = label.strip().lower()
        if cleaned in IST_LABELS:
            return True
        return bool(IST_STRING_PATTERN.search(cleaned))

    @classmethod
    def get_iana_timezone(cls, tz_str: Optional[str]) -> Optional[str]:
        """Converts common timezone labels to canonical IANA timezone names."""
        if not tz_str:
            return None
        if cls.is_ist_label(tz_str):
            return IANA_KOLKATA
        cleaned = tz_str.strip().upper()
        if cleaned in {"UTC", "GMT", "Z"}:
            return "UTC"
        return tz_str.strip()

    @classmethod
    def _has_time_component(cls, raw: str) -> bool:
        """Returns True if the raw date string includes an explicit time-of-day."""
        return bool(_TIME_COMPONENT_PATTERN.search(raw))

    @classmethod
    def _format_parsed_tz(cls, parsed: datetime) -> str:
        """Formats parsed.tzinfo into a clean timezone string (no 'tzutc()' or 'tzoffset(...)')."""
        offset = parsed.utcoffset()
        if offset == timedelta(hours=5, minutes=30):
            return IANA_KOLKATA
        if offset == timedelta(0):
            return "UTC"
        tzname = parsed.tzname()
        if tzname and tzname.isalnum() and len(tzname) <= 10 and not tzname.startswith("UTC"):
            return tzname
        if offset is not None:
            total_minutes = int(offset.total_seconds() // 60)
            sign = "+" if total_minutes >= 0 else "-"
            abs_minutes = abs(total_minutes)
            hours, minutes = divmod(abs_minutes, 60)
            return f"{sign}{hours:02d}:{minutes:02d}"
        return "UTC"

    @classmethod
    def normalize(
        cls,
        date_str: Optional[str],
        default_tz: Optional[str] = None,
        is_india_verified: bool = False,
        source_platform_guarantees_ist: bool = False,
    ) -> NormalizedDateResult:
        """Normalizes a raw date string into UTC while tracking timezone provenance.

        Rules:
        1. If date_str is empty/None -> returns None, is_timezone_known=False.
        2. If date_str is a Unix epoch (10s or 13ms) -> converts to UTC, confidence=1.0.
        3. If date_str has explicit IST -> converts to UTC, source_timezone="Asia/Kolkata", method="EXPLICIT_IST", confidence=1.0.
        4. If date_str has other explicit tz/offset -> converts to UTC, method="EXPLICIT_OFFSET", confidence=1.0.
        5. If date_str has NO explicit tz AND is date-only (no time component) -> DO NOT fabricate midnight UTC;
           returns None, is_timezone_known=False, method="UNKNOWN_FALLBACK", confidence=0.0.
        6. If date_str has time component and NO tz, and source_platform_guarantees_ist=True or default_tz is IST:
           applies Asia/Kolkata (+05:30), converts to UTC, method="IANA_CONVERSION", confidence=0.85.
        7. If date_str has time component and NO tz, and default_tz is specified (non-IST):
           applies default_tz, converts to UTC, method="IANA_CONVERSION", confidence=0.85.
        8. If date_str has NO tz, even if is_india_verified=True:
           DO NOT guess IST! Returns None, is_timezone_known=False, method="UNKNOWN_FALLBACK", confidence=0.0.
        """
        if not date_str or not str(date_str).strip():
            return NormalizedDateResult(
                utc_datetime=None,
                is_timezone_known=False,
                source_timezone=None,
                original_date_str=date_str,
                normalization_method="UNKNOWN_FALLBACK",
                confidence=0.0,
            )

        raw = str(date_str).strip()

        # Optional Unix epoch seconds (10 digits) or milliseconds (13 digits)
        if re.fullmatch(r"\d{10}(?:\.\d+)?", raw) or re.fullmatch(r"\d{13}", raw):
            try:
                ts = int(raw) / 1000.0 if re.fullmatch(r"\d{13}", raw) else float(raw)
                utc_dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                if 2000 <= utc_dt.year <= 2100:
                    return NormalizedDateResult(
                        utc_datetime=utc_dt,
                        is_timezone_known=True,
                        source_timezone="UTC",
                        original_date_str=raw,
                        normalization_method="EXPLICIT_OFFSET",
                        confidence=1.0,
                    )
            except (ValueError, OSError, OverflowError):
                pass

        # Check if the string itself mentions IST
        has_ist_in_text = bool(IST_STRING_PATTERN.search(raw))

        try:
            # Parse with dateutil using common global + IST tzinfos
            parsed = date_parser.parse(raw, tzinfos=_COMMON_TZINFOS)

            if parsed.tzinfo is not None:
                # Explicit timezone found in string
                utc_dt = parsed.astimezone(timezone.utc)
                if has_ist_in_text or cls.is_ist_label(str(parsed.tzinfo)) or parsed.utcoffset() == timedelta(hours=5, minutes=30):
                    return NormalizedDateResult(
                        utc_datetime=utc_dt,
                        is_timezone_known=True,
                        source_timezone=IANA_KOLKATA,
                        original_date_str=raw,
                        normalization_method="EXPLICIT_IST",
                        confidence=1.0,
                    )
                return NormalizedDateResult(
                    utc_datetime=utc_dt,
                    is_timezone_known=True,
                    source_timezone=cls._format_parsed_tz(parsed),
                    original_date_str=raw,
                    normalization_method="EXPLICIT_OFFSET",
                    confidence=1.0,
                )

            # Date-only guard: never fabricate 00:00:00 UTC/IST when no time component is present
            if not cls._has_time_component(raw):
                return NormalizedDateResult(
                    utc_datetime=None,
                    is_timezone_known=False,
                    source_timezone=None,
                    original_date_str=raw,
                    normalization_method="UNKNOWN_FALLBACK",
                    confidence=0.0,
                )

            # String had time component but NO timezone. Can we safely apply a known timezone?
            if source_platform_guarantees_ist or (default_tz and cls.is_ist_label(default_tz)):
                localized = parsed.replace(tzinfo=IST_OFFSET)
                return NormalizedDateResult(
                    utc_datetime=localized.astimezone(timezone.utc),
                    is_timezone_known=True,
                    source_timezone=IANA_KOLKATA,
                    original_date_str=raw,
                    normalization_method="IANA_CONVERSION",
                    confidence=0.85,
                )

            if default_tz:
                zone = tz.gettz(default_tz)
                if zone is None:
                    try:
                        zone = ZoneInfo(default_tz)
                    except Exception:
                        zone = None
                if zone is not None:
                    localized = parsed.replace(tzinfo=zone)
                    canonical_tz = cls.get_iana_timezone(default_tz) or default_tz
                    return NormalizedDateResult(
                        utc_datetime=localized.astimezone(timezone.utc),
                        is_timezone_known=True,
                        source_timezone=canonical_tz[:50],
                        original_date_str=raw,
                        normalization_method="IANA_CONVERSION",
                        confidence=0.85,
                    )

            # No timezone info available.
            # Even if is_india_verified is True, DO NOT guess IST without platform contract!
            return NormalizedDateResult(
                utc_datetime=None,
                is_timezone_known=False,
                source_timezone=None,
                original_date_str=raw,
                normalization_method="UNKNOWN_FALLBACK",
                confidence=0.0,
            )

        except (ValueError, TypeError, OverflowError):
            return NormalizedDateResult(
                utc_datetime=None,
                is_timezone_known=False,
                source_timezone=None,
                original_date_str=raw,
                normalization_method="UNKNOWN_FALLBACK",
                confidence=0.0,
            )


def normalize_deadline_ist(
    date_str: Optional[str],
    default_tz: Optional[str] = None,
    is_india_verified: bool = False,
    source_platform_guarantees_ist: bool = False,
) -> NormalizedDateResult:
    """Convenience functional wrapper for ISTTimezoneEngine.normalize."""
    return ISTTimezoneEngine.normalize(
        date_str=date_str,
        default_tz=default_tz,
        is_india_verified=is_india_verified,
        source_platform_guarantees_ist=source_platform_guarantees_ist,
    )
