"""RFC 5545 Calendar (.ics) export service for Hackathon Tracker.

Strict rules:
- Pure Python RFC 5545 formatting using CRLF (`\\r\\n`) line endings and UTF-8
  75-octet safe line folding (never splits multi-byte characters).
- Unknown-deadline safety: dates/stages with `is_timezone_known=False` are NEVER
  emitted as VEVENTs (omitted raw strings are noted in `DESCRIPTION`).
- Single-hackathon export raises `NoVerifiedCalendarDatesError` (-> HTTP 422)
  if zero verified-timezone dates/stages exist.
- Followed-hackathons export deduplicates hackathons and VEVENT UIDs.
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from hackathon_tracker.database.models.enums import ParticipationMode, StageType
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.social import UserHackathon
from hackathon_tracker.services.preferences_service import PreferencesService


class NoVerifiedCalendarDatesError(ValueError):
    """Raised when a hackathon has zero verified-timezone dates or stages to export."""


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalizes naive (SQLite) or aware datetimes to UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_ics_utc(dt: datetime) -> str:
    """Formats a datetime as RFC 5545 UTC timestamp `YYYYMMDDTHHMMSSZ`."""
    utc_dt = _to_utc(dt)
    assert utc_dt is not None
    return utc_dt.strftime("%Y%m%dT%H%M%SZ")


def _escape_ics_text(value: str) -> str:
    """Escapes RFC 5545 TEXT property values."""
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\\", "\\\\")
    normalized = normalized.replace(";", "\\;")
    normalized = normalized.replace(",", "\\,")
    normalized = normalized.replace("\n", "\\n")
    return normalized


def _fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Folds a content line at <= 75 UTF-8 octets without splitting multi-byte chars."""
    if len(line.encode("utf-8")) <= max_octets:
        return line
    chunks: list[str] = []
    current_chars: list[str] = []
    current_bytes = 0
    limit = max_octets
    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if current_bytes + ch_bytes > limit and current_chars:
            chunks.append("".join(current_chars))
            current_chars = [ch]
            current_bytes = ch_bytes
            limit = max_octets - 1  # account for leading space on folded lines
        else:
            current_chars.append(ch)
            current_bytes += ch_bytes
    if current_chars:
        chunks.append("".join(current_chars))
    return "\r\n ".join(chunks)


def _sanitize_ics_url(url: Optional[str]) -> Optional[str]:
    """Returns a safe single-line HTTP/HTTPS URL or None."""
    if not url:
        return None
    cleaned = url.replace("\r", "").replace("\n", "").strip()
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    return None


def _sanitize_filename(slug: Optional[str], fallback: str = "hackathon") -> str:
    """Sanitizes a hackathon slug for Content-Disposition filenames."""
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", (slug or fallback)).strip("-")
    return cleaned or fallback


class CalendarService:
    """Generates RFC 5545 `.ics` calendars for single or followed hackathons."""

    PRODID = "-//Hackathon Tracker//Deadline Calendar//EN"

    def __init__(self, db: Session):
        self.db = db

    def _collect_hackathon_events(
        self,
        hackathon: Hackathon,
        now_utc: datetime,
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        unknown_notes: list[str] = []

        source_url = _sanitize_ics_url(
            hackathon.original_source_url
            or hackathon.event_url
            or hackathon.registration_url
        )
        dtstamp = _to_utc(hackathon.updated_at) or now_utc
        mode_val = (
            hackathon.participation_mode.value
            if hasattr(hackathon.participation_mode, "value")
            else str(hackathon.participation_mode or "unknown")
        )
        location_str = (
            hackathon.location
            or hackathon.country
            or ("Online" if hackathon.participation_mode == ParticipationMode.ONLINE else None)
        )

        # 1. Explicit verified stages
        stages = sorted(list(hackathon.stages or []), key=lambda s: s.stage_order)
        has_registration_stage = any(
            s.stage_type == StageType.REGISTRATION.value for s in stages
        )
        verified_stage_starts: set[datetime] = set()

        for stage in stages:
            if not stage.is_timezone_known or (
                stage.starts_at_utc is None and stage.ends_at_utc is None
            ):
                if stage.raw_date_string:
                    unknown_notes.append(
                        f"{stage.name}: {stage.raw_date_string} (timezone unverified)"
                    )
                continue

            if stage.starts_at_utc is not None and stage.ends_at_utc is not None:
                dt_start = _to_utc(stage.starts_at_utc)
                dt_end = _to_utc(stage.ends_at_utc)
                assert dt_start is not None and dt_end is not None
                if dt_end < dt_start:
                    dt_end = dt_start
            else:
                only_dt = _to_utc(stage.ends_at_utc or stage.starts_at_utc)
                assert only_dt is not None
                dt_start = only_dt
                dt_end = only_dt

            verified_stage_starts.add(dt_start)
            events.append(
                {
                    "uid": f"hackathon-{hackathon.id}-stage-{stage.id}@hackathon-tracker.local",
                    "summary": f"{hackathon.title} — {stage.name}",
                    "dtstart": dt_start,
                    "dtend": dt_end,
                    "dtstamp": dtstamp,
                    "url": source_url,
                    "location": location_str,
                    "mode": mode_val,
                    "original_timezone": stage.original_timezone,
                    "raw_date_string": stage.raw_date_string,
                }
            )

        # 2. Hackathon-level fallback dates (ONLY when is_timezone_known is True)
        if not hackathon.is_timezone_known:
            raw_dates = hackathon.raw_dates or {}
            if isinstance(raw_dates, dict):
                for key in (
                    "registration_deadline_raw",
                    "deadline_raw",
                    "start_date_raw",
                    "end_date_raw",
                ):
                    raw_val = raw_dates.get(key)
                    if isinstance(raw_val, str) and raw_val.strip():
                        note = f"{key}: {raw_val.strip()} (timezone unverified)"
                        if note not in unknown_notes:
                            unknown_notes.append(note)
        else:
            if not has_registration_stage and hackathon.registration_deadline is not None:
                dl_utc = _to_utc(hackathon.registration_deadline)
                assert dl_utc is not None
                events.append(
                    {
                        "uid": f"hackathon-{hackathon.id}-registration-deadline@hackathon-tracker.local",
                        "summary": f"{hackathon.title} — Registration Deadline",
                        "dtstart": dl_utc,
                        "dtend": dl_utc,
                        "dtstamp": dtstamp,
                        "url": source_url,
                        "location": location_str,
                        "mode": mode_val,
                        "original_timezone": hackathon.timezone,
                        "raw_date_string": (hackathon.raw_dates or {}).get("registration_deadline_raw")
                        if isinstance(hackathon.raw_dates, dict)
                        else None,
                    }
                )

            if hackathon.event_starts_at is not None:
                ev_start = _to_utc(hackathon.event_starts_at)
                assert ev_start is not None
                if ev_start not in verified_stage_starts:
                    ev_end = (
                        _to_utc(hackathon.event_ends_at)
                        if hackathon.event_ends_at is not None
                        else ev_start
                    )
                    assert ev_end is not None
                    if ev_end < ev_start:
                        ev_end = ev_start
                    events.append(
                        {
                            "uid": f"hackathon-{hackathon.id}-event@hackathon-tracker.local",
                            "summary": f"{hackathon.title} — Event",
                            "dtstart": ev_start,
                            "dtend": ev_end,
                            "dtstamp": dtstamp,
                            "url": source_url,
                            "location": location_str,
                            "mode": mode_val,
                            "original_timezone": hackathon.timezone,
                            "raw_date_string": (hackathon.raw_dates or {}).get("start_date_raw")
                            if isinstance(hackathon.raw_dates, dict)
                            else None,
                        }
                    )

        # 3. Build grounded DESCRIPTION for each emitted VEVENT
        for ev in events:
            desc_parts: list[str] = []
            if ev.get("url"):
                desc_parts.append(f"Source: {ev['url']}")
            if ev.get("mode"):
                desc_parts.append(f"Mode: {ev['mode']}")
            if ev.get("original_timezone"):
                desc_parts.append(f"Source timezone: {ev['original_timezone']}")
            if ev.get("raw_date_string"):
                desc_parts.append(f"Original date: {ev['raw_date_string']}")
            if unknown_notes:
                desc_parts.append(
                    "Omitted unverified-timezone dates: " + "; ".join(unknown_notes)
                )
            ev["description"] = "\n".join(desc_parts)

        return events

    def _render_vcalendar(
        self,
        events: list[dict[str, Any]],
        cal_name: str,
    ) -> str:
        lines: list[str] = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            f"PRODID:{self.PRODID}",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:{_escape_ics_text(cal_name)}",
        ]

        for ev in events:
            lines.append("BEGIN:VEVENT")
            lines.append(f"UID:{ev['uid']}")
            lines.append(f"DTSTAMP:{_format_ics_utc(ev['dtstamp'])}")
            lines.append(f"DTSTART:{_format_ics_utc(ev['dtstart'])}")
            lines.append(f"DTEND:{_format_ics_utc(ev['dtend'])}")
            lines.append(f"SUMMARY:{_escape_ics_text(ev['summary'])}")
            if ev.get("description"):
                lines.append(f"DESCRIPTION:{_escape_ics_text(ev['description'])}")
            if ev.get("location"):
                lines.append(f"LOCATION:{_escape_ics_text(ev['location'])}")
            if ev.get("url"):
                lines.append(f"URL:{ev['url']}")
            lines.append("END:VEVENT")

        lines.append("END:VCALENDAR")
        folded = [_fold_ics_line(line) for line in lines]
        return "\r\n".join(folded) + "\r\n"

    def export_hackathon_ics(self, hackathon_id: uuid.UUID) -> tuple[str, str]:
        """Exports a single hackathon's verified dates/stages as RFC 5545 `.ics`."""
        stmt = (
            select(Hackathon)
            .options(selectinload(Hackathon.stages))
            .where(Hackathon.id == hackathon_id)
        )
        hackathon = self.db.scalar(stmt)
        if not hackathon:
            raise LookupError(f"Hackathon with ID '{hackathon_id}' was not found.")

        now_utc = datetime.now(timezone.utc)
        events = self._collect_hackathon_events(hackathon, now_utc)
        if not events:
            raise NoVerifiedCalendarDatesError(
                "Cannot export calendar: this hackathon has no dates or stages with a verified timezone."
            )

        ics_body = self._render_vcalendar(events, cal_name=hackathon.title)
        safe_name = _sanitize_filename(hackathon.slug, str(hackathon.id))
        return ics_body, safe_name

    def export_followed_hackathons_ics(self) -> str:
        """Exports deduplicated verified VEVENTs for all followed hackathons."""
        owner = PreferencesService(self.db).get_or_create_owner()
        stmt = (
            select(Hackathon)
            .join(UserHackathon, UserHackathon.hackathon_id == Hackathon.id)
            .options(selectinload(Hackathon.stages))
            .where(
                UserHackathon.user_id == owner.id,
                UserHackathon.is_following.is_(True),
            )
            .order_by(Hackathon.registration_deadline.asc().nullslast(), Hackathon.created_at.desc())
        )
        followed = self.db.scalars(stmt).unique().all()

        now_utc = datetime.now(timezone.utc)
        seen_hackathons: set[uuid.UUID] = set()
        seen_uids: set[str] = set()
        deduped_events: list[dict[str, Any]] = []

        for h in followed:
            if h.id in seen_hackathons:
                continue
            seen_hackathons.add(h.id)
            for ev in self._collect_hackathon_events(h, now_utc):
                if ev["uid"] not in seen_uids:
                    seen_uids.add(ev["uid"])
                    deduped_events.append(ev)

        return self._render_vcalendar(
            deduped_events,
            cal_name="Hackathon Tracker — Followed Deadlines",
        )
