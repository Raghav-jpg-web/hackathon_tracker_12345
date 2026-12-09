"""Deterministic 4-state eligibility rules evaluator for hackathons.

Evaluates owner preferences and extended student/college profile criteria against a
hackathon's structured fields and eligibility text.

Outcomes:
- ELIGIBLE: Available verified information confirms no requirements are violated.
- INELIGIBLE: Available information confirms at least one requirement is not met.
- UNKNOWN: Hackathon states an explicit restriction on a dimension where the user's
  profile lacks data, or an unverified deadline timezone blocks safe date evaluation.
- REQUIRES_MANUAL_VERIFICATION: Subjective, ambiguous, or human-verified rules
  (e.g. selected colleges, resume shortlisting, CGPA, women-only, invite-only,
  same-college requirement when user is open to cross-college teams).

Invariants:
- Missing hackathon information (e.g. missing min/max team size, UNKNOWN mode,
  missing eligibility_text) is NEVER treated as a restriction or forced UNKNOWN.
- UserPreference defaults are NEVER fabricated during evaluation.
- AI explanations NEVER override deterministic eligibility outcomes.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from hackathon_tracker.database.models.enums import (
    EducationLevel,
    EligibilityConfidenceLevel,
    EligibilityStatus,
    EventStatus,
    InstitutionCategory,
    OnlineOfflinePreference,
    ParticipationMode,
    RegistrationStatus,
    SoloOrTeamPreference,
    StudentStatus,
)
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.user import UserPreference


# ---------------------------------------------------------------------------
# Canonical Indian College Alias Registry & Category Mapping
# ---------------------------------------------------------------------------

INDIAN_COLLEGE_ALIASES: dict[str, tuple[str, ...]] = {
    "iit_bombay": (
        "iit bombay",
        "iitb",
        "iit-b",
        "indian institute of technology bombay",
        "indian institute of technology, bombay",
    ),
    "iit_delhi": (
        "iit delhi",
        "iitd",
        "iit-d",
        "indian institute of technology delhi",
        "indian institute of technology, delhi",
    ),
    "iit_madras": (
        "iit madras",
        "iitm",
        "iit-m",
        "indian institute of technology madras",
        "indian institute of technology, madras",
    ),
    "iit_kanpur": (
        "iit kanpur",
        "iitk",
        "iit-k",
        "indian institute of technology kanpur",
        "indian institute of technology, kanpur",
    ),
    "iit_kharagpur": (
        "iit kharagpur",
        "iitkgp",
        "iit-kgp",
        "indian institute of technology kharagpur",
        "indian institute of technology, kharagpur",
    ),
    "iit_roorkee": (
        "iit roorkee",
        "iitr",
        "iit-r",
        "indian institute of technology roorkee",
        "indian institute of technology, roorkee",
    ),
    "iit_guwahati": (
        "iit guwahati",
        "iitg",
        "iit-g",
        "indian institute of technology guwahati",
        "indian institute of technology, guwahati",
    ),
    "iit_hyderabad": (
        "iit hyderabad",
        "iith",
        "iit-h",
        "indian institute of technology hyderabad",
        "indian institute of technology, hyderabad",
    ),
    "iit_bhu": (
        "iit bhu",
        "iit-bhu",
        "iit (bhu)",
        "iit varanasi",
        "indian institute of technology (bhu) varanasi",
    ),
    "iit_indore": ("iit indore", "iiti", "indian institute of technology indore"),
    "iit_ropar": ("iit ropar", "iitrpr", "indian institute of technology ropar"),
    "iit_patna": ("iit patna", "iitp", "indian institute of technology patna"),
    "iit_mandi": ("iit mandi", "indian institute of technology mandi"),
    "iit_gandhinagar": ("iit gandhinagar", "iitgn", "indian institute of technology gandhinagar"),
    "iit_ism_dhanbad": ("iit ism dhanbad", "iit dhanbad", "ism dhanbad"),
    "nit_trichy": (
        "nit trichy",
        "nitt",
        "nit tiruchirappalli",
        "national institute of technology tiruchirappalli",
        "national institute of technology trichy",
    ),
    "nit_surathkal": (
        "nit surathkal",
        "nitk",
        "nit karnataka",
        "national institute of technology karnataka",
        "national institute of technology surathkal",
    ),
    "nit_warangal": (
        "nit warangal",
        "nitw",
        "national institute of technology warangal",
    ),
    "nit_rourkela": ("nit rourkela", "nitr", "nitrkl", "national institute of technology rourkela"),
    "nit_calicut": ("nit calicut", "nitc", "national institute of technology calicut"),
    "mnnit_allahabad": ("mnnit", "mnnit allahabad", "nit allahabad", "motilal nehru national institute of technology"),
    "mnit_jaipur": ("mnit", "mnit jaipur", "nit jaipur", "malaviya national institute of technology"),
    "vnit_nagpur": ("vnit", "vnit nagpur", "nit nagpur", "visvesvaraya national institute of technology"),
    "iiit_hyderabad": (
        "iiit hyderabad",
        "iiit-h",
        "iiith",
        "international institute of information technology hyderabad",
        "international institute of information technology, hyderabad",
    ),
    "iiit_delhi": (
        "iiit delhi",
        "iiit-d",
        "iiitd",
        "indraprastha institute of information technology delhi",
        "indraprastha institute of information technology, delhi",
    ),
    "iiit_bangalore": (
        "iiit bangalore",
        "iiit-b",
        "iiitb",
        "international institute of information technology bangalore",
        "international institute of information technology, bangalore",
    ),
    "iiit_allahabad": ("iiit allahabad", "iiit-a", "iiita"),
    "bits_pilani": (
        "bits pilani",
        "birla institute of technology and science pilani",
        "birla institute of technology and science, pilani",
    ),
    "bits_goa": ("bits goa", "bits pilani goa", "bits kk birla goa"),
    "bits_hyderabad": ("bits hyderabad", "bits pilani hyderabad"),
    "iisc_bangalore": (
        "iisc",
        "iisc bangalore",
        "iisc bengaluru",
        "indian institute of science",
        "indian institute of science bangalore",
    ),
    "dtu": ("dtu", "delhi technological university", "dce", "delhi college of engineering"),
    "nsut": ("nsut", "nsit", "netaji subhas university of technology", "netaji subhas institute of technology"),
    "vit_vellore": ("vit vellore", "vit", "vellore institute of technology"),
    "srm": ("srmist", "srm university", "srm institute of science and technology", "srm"),
    "manipal": (
        "mit manipal",
        "manipal institute of technology",
        "manipal academy of higher education",
        "mahe",
        "manipal",
    ),
    "coep": ("coep", "coep pune", "coep technological university", "college of engineering pune"),
    "vjti": ("vjti", "vjti mumbai", "veermata jijabai technological institute"),
    "jadavpur": ("jadavpur university", "jadavpur"),
    "rvce": ("rvce", "rv college of engineering", "r.v. college of engineering"),
    "bmsce": ("bmsce", "bms college of engineering"),
    "msrit": ("msrit", "ramaiah institute of technology", "m s ramaiah institute of technology"),
    "pesu": ("pes university", "pesu", "pesit"),
    "daiict": ("daiict", "da-iict", "dhirubhai ambani institute"),
    "thapar": ("thapar", "thapar university", "tiet", "thapar institute of engineering and technology"),
    "ict_mumbai": ("ict mumbai", "institute of chemical technology"),
    "anna_university": ("anna university", "college of engineering guindy", "ceg"),
}

COLLEGE_DISPLAY_NAMES: dict[str, str] = {
    "iit_bombay": "IIT Bombay",
    "iit_delhi": "IIT Delhi",
    "iit_madras": "IIT Madras",
    "iit_kanpur": "IIT Kanpur",
    "iit_kharagpur": "IIT Kharagpur",
    "iit_roorkee": "IIT Roorkee",
    "iit_guwahati": "IIT Guwahati",
    "iit_hyderabad": "IIT Hyderabad",
    "iit_bhu": "IIT (BHU) Varanasi",
    "iit_indore": "IIT Indore",
    "iit_ropar": "IIT Ropar",
    "iit_patna": "IIT Patna",
    "iit_mandi": "IIT Mandi",
    "iit_gandhinagar": "IIT Gandhinagar",
    "iit_ism_dhanbad": "IIT (ISM) Dhanbad",
    "nit_trichy": "NIT Trichy",
    "nit_surathkal": "NIT Surathkal",
    "nit_warangal": "NIT Warangal",
    "nit_rourkela": "NIT Rourkela",
    "nit_calicut": "NIT Calicut",
    "mnnit_allahabad": "MNNIT Allahabad",
    "mnit_jaipur": "MNIT Jaipur",
    "vnit_nagpur": "VNIT Nagpur",
    "iiit_hyderabad": "IIIT Hyderabad",
    "iiit_delhi": "IIIT Delhi",
    "iiit_bangalore": "IIIT Bangalore",
    "iiit_allahabad": "IIIT Allahabad",
    "bits_pilani": "BITS Pilani",
    "bits_goa": "BITS Goa",
    "bits_hyderabad": "BITS Hyderabad",
    "iisc_bangalore": "IISc Bangalore",
    "dtu": "DTU",
    "nsut": "NSUT",
    "vit_vellore": "VIT Vellore",
    "srm": "SRMIST",
    "manipal": "Manipal (MAHE)",
    "coep": "COEP",
    "vjti": "VJTI",
    "jadavpur": "Jadavpur University",
    "rvce": "RVCE",
    "bmsce": "BMSCE",
    "msrit": "MSRIT",
    "pesu": "PES University",
    "daiict": "DAIICT",
    "thapar": "Thapar (TIET)",
    "ict_mumbai": "ICT Mumbai",
    "anna_university": "Anna University",
}

COLLEGE_TO_CATEGORY: dict[str, InstitutionCategory] = {
    "iit_bombay": InstitutionCategory.IIT,
    "iit_delhi": InstitutionCategory.IIT,
    "iit_madras": InstitutionCategory.IIT,
    "iit_kanpur": InstitutionCategory.IIT,
    "iit_kharagpur": InstitutionCategory.IIT,
    "iit_roorkee": InstitutionCategory.IIT,
    "iit_guwahati": InstitutionCategory.IIT,
    "iit_hyderabad": InstitutionCategory.IIT,
    "iit_bhu": InstitutionCategory.IIT,
    "iit_indore": InstitutionCategory.IIT,
    "iit_ropar": InstitutionCategory.IIT,
    "iit_patna": InstitutionCategory.IIT,
    "iit_mandi": InstitutionCategory.IIT,
    "iit_gandhinagar": InstitutionCategory.IIT,
    "iit_ism_dhanbad": InstitutionCategory.IIT,
    "nit_trichy": InstitutionCategory.NIT,
    "nit_surathkal": InstitutionCategory.NIT,
    "nit_warangal": InstitutionCategory.NIT,
    "nit_rourkela": InstitutionCategory.NIT,
    "nit_calicut": InstitutionCategory.NIT,
    "mnnit_allahabad": InstitutionCategory.NIT,
    "mnit_jaipur": InstitutionCategory.NIT,
    "vnit_nagpur": InstitutionCategory.NIT,
    "iiit_hyderabad": InstitutionCategory.IIIT,
    "iiit_delhi": InstitutionCategory.IIIT,
    "iiit_bangalore": InstitutionCategory.IIIT,
    "iiit_allahabad": InstitutionCategory.IIIT,
    "bits_pilani": InstitutionCategory.BITS,
    "bits_goa": InstitutionCategory.BITS,
    "bits_hyderabad": InstitutionCategory.BITS,
    "iisc_bangalore": InstitutionCategory.IISC,
    "dtu": InstitutionCategory.STATE_UNIVERSITY,
    "nsut": InstitutionCategory.STATE_UNIVERSITY,
    "vit_vellore": InstitutionCategory.PRIVATE_UNIVERSITY,
    "srm": InstitutionCategory.PRIVATE_UNIVERSITY,
    "manipal": InstitutionCategory.PRIVATE_UNIVERSITY,
    "coep": InstitutionCategory.AUTONOMOUS_COLLEGE,
    "vjti": InstitutionCategory.AUTONOMOUS_COLLEGE,
    "jadavpur": InstitutionCategory.STATE_UNIVERSITY,
    "rvce": InstitutionCategory.AUTONOMOUS_COLLEGE,
    "bmsce": InstitutionCategory.AUTONOMOUS_COLLEGE,
    "msrit": InstitutionCategory.AUTONOMOUS_COLLEGE,
    "pesu": InstitutionCategory.PRIVATE_UNIVERSITY,
    "daiict": InstitutionCategory.PRIVATE_UNIVERSITY,
    "thapar": InstitutionCategory.PRIVATE_UNIVERSITY,
    "ict_mumbai": InstitutionCategory.STATE_UNIVERSITY,
    "anna_university": InstitutionCategory.STATE_UNIVERSITY,
}

# Sorted longest-alias-first so "iit bombay" matches before "iitb" or "iit"
_SORTED_COLLEGE_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = sorted(
    [
        (
            canonical_id,
            alias,
            re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", re.IGNORECASE),
        )
        for canonical_id, aliases in INDIAN_COLLEGE_ALIASES.items()
        for alias in aliases
    ],
    key=lambda item: len(item[1]),
    reverse=True,
)

# Phrases indicating a sentence in description is a restriction (vs sponsor/venue copy)
_RESTRICTION_TRIGGER_RE = re.compile(
    r"\b("
    r"open\s+(?:only\s+)?to|only\s+open\s+to|only\s+for|exclusively\s+for|exclusively\s+open|"
    r"strictly\s+(?:for|open\s+to)|"
    r"restricted\s+to|limited\s+to|eligibility|eligible|who\s+can\s+participate|must\s+be|"
    r"participants\s+must|students\s+of|students\s+from|residents\s+of|citizens\s+of|"
    r"(?:students?|participants?|iitians?|nitians?|iiitians?|bitsians?)\s+only|"
    r"for\b[^,.;\n]*\b(?:students?|participants?)\s+only|"
    r"team\s+size|teams\s+of|solo\s+only|individual\s+only|team\s+only|"
    r"intra[\s-]?college|inter[\s-]?college|cross[\s-]?college|same\s+college|"
    r"graduating\s+in|class\s+of|batch|1st\s+year|2nd\s+year|3rd\s+year|4th\s+year|"
    r"final\s+year|pre[\s-]?final\s+year|minimum\s+age|at\s+least\s+\d+\s+years|"
    r"under\s+\d+|below\s+\d+|between\s+\d+\s+and\s+\d+|selected\s+colleges|"
    r"invite[\s-]?only|invitation\s+only|resume|cgpa|women[\s-]?only|female\s+only"
    r")\b",
    re.IGNORECASE,
)

_NON_RESTRICTION_VENUE_RE = re.compile(
    r"\b(?:organized\s+by|organised\s+by|hosted\s+by|hosted\s+at|sponsored\s+by|"
    r"in\s+association\s+with|mentors\s+from|judges\s+from|speakers\s+from|venue\s*:)\b",
    re.IGNORECASE,
)

_OPEN_TO_ALL_COLLEGES_RE = re.compile(
    r"\b(?:all\s+colleges|any\s+college|all\s+universities|any\s+university|open\s+to\s+all\s+colleges)\b",
    re.IGNORECASE,
)


# Non-restriction venue/organizer phrases that may precede or follow an eligibility clause
_VENUE_PHRASE_STRIP_RE = re.compile(
    r"\b(?:organized\s+by|organised\s+by|hosted\s+by|hosted\s+at|sponsored\s+by|"
    r"in\s+association\s+with|mentors\s+from|judges\s+from|speakers\s+from|venue\s*:)\s+"
    r"[^.;\n]+?(?=(?:"
    r",\s*(?:open|only|exclusively|restricted|limited|eligible|eligibility|"
    r"students|participants|for|and\s+open|team|solo|intra|inter|cross|all)"
    r"|\s+(?:exclusively\s+(?:for|open)|strictly\s+(?:for|open\s+to)|"
    r"restricted\s+to|limited\s+to|open\s+(?:only\s+)?to|only\s+(?:open\s+to|for)|"
    r"and\s+open\s+to)\b"
    r"|\s+for\b(?=(?:[^,.;\n]|,(?!\s*(?:open|only|exclusively|restricted|limited|"
    r"eligible|eligibility|students|participants|for|and\s+open|team|solo|intra|inter|cross|all)\b))*"
    r"\b(?:students?|participants?|only)\b)"
    r"|[:.;\n]|$))",
    re.IGNORECASE,
)


def _strip_venue_phrases(value: str) -> str:
    return _VENUE_PHRASE_STRIP_RE.sub(" ", value)


def _normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value).strip().lower()


def _normalize_college_token(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()
    return cleaned


def _resolve_college_ids(names: list[str]) -> tuple[set[str], set[str]]:
    """Resolves user college names/aliases into canonical college IDs and normalized raw names."""
    canonical_ids: set[str] = set()
    normalized_raw: set[str] = set()
    for raw in names:
        if not raw or not raw.strip():
            continue
        norm = _normalize_college_token(raw)
        if norm:
            normalized_raw.add(norm)
        for canonical_id, _, pattern in _SORTED_COLLEGE_PATTERNS:
            if pattern.search(raw):
                canonical_ids.add(canonical_id)
                break
        # Also handle parenthetical/comma normalized strings like "IIT-Bombay"
        for canonical_id, aliases in INDIAN_COLLEGE_ALIASES.items():
            if norm in {_normalize_college_token(a) for a in aliases}:
                canonical_ids.add(canonical_id)
    return canonical_ids, normalized_raw


def _infer_category_from_college(
    canonical_ids: set[str],
    raw_names: set[str],
) -> InstitutionCategory | None:
    for cid in canonical_ids:
        cat = COLLEGE_TO_CATEGORY.get(cid)
        if cat is not None:
            return cat
    for raw in raw_names:
        if raw.startswith("iit ") or raw == "iit" or "indian institute of technology" in raw:
            return InstitutionCategory.IIT
        if raw.startswith("nit ") or raw == "nit" or "national institute of technology" in raw:
            return InstitutionCategory.NIT
        if raw.startswith("iiit ") or raw == "iiit" or "institute of information technology" in raw:
            return InstitutionCategory.IIIT
        if raw.startswith("bits ") or raw == "bits" or "birla institute of technology and science" in raw:
            return InstitutionCategory.BITS
        if "iisc" in raw or "indian institute of science" in raw:
            return InstitutionCategory.IISC
    return None


class EligibilityService:
    """Deterministic 4-state eligibility rule engine."""

    def evaluate(
        self,
        hackathon: Hackathon,
        preference: UserPreference | None,
        now: datetime | None = None,
    ) -> tuple[EligibilityStatus, dict[str, Any]]:
        """Evaluates eligibility of an owner's preferences against a hackathon.

        Returns:
            Tuple[EligibilityStatus, Dict[str, Any]]:
                (status, reasons_dict)
        """
        if now is None:
            current_time = datetime.now(UTC)
        elif now.tzinfo is None:
            current_time = now.replace(tzinfo=UTC)
        else:
            current_time = now.astimezone(UTC)

        passed: list[str] = []
        failed: list[str] = []
        unknown: list[str] = []
        manual_verification: list[str] = []
        evidence: list[dict[str, str | None]] = []

        def record(
            criterion: str,
            outcome: str,
            reason: str,
            matched_text: str | None = None,
            profile_field: str | None = None,
        ) -> None:
            evidence.append(
                {
                    "criterion": criterion,
                    "outcome": outcome,
                    "reason": reason,
                    "matched_text": matched_text,
                    "profile_field": profile_field,
                }
            )
            if outcome == "passed":
                passed.append(reason)
            elif outcome == "failed":
                failed.append(reason)
            elif outcome == "unknown":
                unknown.append(reason)
            elif outcome == "requires_manual_verification":
                manual_verification.append(reason)

        # Build scoped text corpora (keep original casing copy for case-sensitive tokens like "IT")
        raw_elig = (hackathon.eligibility_text or "").strip()
        raw_desc = (hackathon.description or "").strip()
        edu_rest = (
            hackathon.education_restrictions
            if isinstance(hackathon.education_restrictions, dict)
            else {}
        )

        # Extract restriction sentences from eligibility_text + qualifying description sentences
        elig_clauses: list[str] = []
        if raw_elig:
            for seg in re.split(r"[;\n]+|(?<=[.!?])\s+", raw_elig):
                seg_clean = seg.strip()
                if seg_clean:
                    elig_clauses.append(seg_clean)

        desc_restriction_clauses: list[str] = []
        if raw_desc:
            for seg in re.split(r"[;\n]+|(?<=[.!?])\s+", raw_desc):
                seg_clean = seg.strip()
                if not seg_clean:
                    continue
                if _RESTRICTION_TRIGGER_RE.search(seg_clean):
                    desc_restriction_clauses.append(seg_clean)

        combined_raw_clauses = elig_clauses + desc_restriction_clauses
        combined_raw = " . ".join(combined_raw_clauses)
        combined_lower = combined_raw.lower()

        # Clauses that may name specific colleges (filter out pure "organized by X" sentences)
        college_clauses = [
            c
            for c in combined_raw_clauses
            if not (
                _NON_RESTRICTION_VENUE_RE.search(c)
                and not _RESTRICTION_TRIGGER_RE.search(c)
            )
            and not _OPEN_TO_ALL_COLLEGES_RE.search(c)
        ]

        # -----------------------------------------------------------------
        # 0. Event Status, Registration Status, Deadline & Participation Mode
        # -----------------------------------------------------------------
        if hackathon.event_status == EventStatus.CANCELLED:
            record("event_status", "failed", "Hackathon has been cancelled.")
        elif hackathon.event_status == EventStatus.COMPLETED:
            record("event_status", "failed", "Hackathon has already ended.")

        if hackathon.registration_status == RegistrationStatus.CLOSED:
            record("registration_deadline", "failed", "Registration is closed.")
        elif hackathon.registration_deadline is not None:
            if hackathon.is_timezone_known:
                deadline_utc = hackathon.registration_deadline
                if deadline_utc.tzinfo is None:
                    deadline_utc = deadline_utc.replace(tzinfo=UTC)
                else:
                    deadline_utc = deadline_utc.astimezone(UTC)
                if deadline_utc < current_time:
                    record(
                        "registration_deadline",
                        "failed",
                        f"Registration deadline passed on {deadline_utc.strftime('%Y-%m-%d %H:%M UTC')}.",
                    )
                else:
                    record(
                        "registration_deadline",
                        "passed",
                        f"Registration is open until {deadline_utc.strftime('%Y-%m-%d %H:%M UTC')}.",
                    )
            else:
                record(
                    "registration_deadline",
                    "unknown",
                    "Registration deadline timezone is unknown; exact deadline instant cannot be determined safely.",
                )
        elif hackathon.registration_status in (RegistrationStatus.OPEN, RegistrationStatus.UPCOMING):
            record(
                "registration_deadline",
                "passed",
                f"Registration is {hackathon.registration_status.value}.",
            )
        else:
            record(
                "registration_deadline",
                "not_restricted",
                "Registration deadline and status are not specified; no deadline exclusion detected.",
            )

        if preference is not None and preference.online_offline_preference != OnlineOfflinePreference.ANY:
            pref_mode = preference.online_offline_preference
            h_mode = hackathon.participation_mode
            if h_mode is None or h_mode == ParticipationMode.UNKNOWN:
                record(
                    "participation_mode",
                    "not_restricted",
                    "Participation mode is not specified by hackathon.",
                    profile_field="online_offline_preference",
                )
            elif pref_mode == OnlineOfflinePreference.ONLINE and h_mode == ParticipationMode.OFFLINE:
                record(
                    "participation_mode",
                    "failed",
                    "Hackathon is strictly in-person/offline, but user prefers online only.",
                    matched_text=h_mode.value,
                    profile_field="online_offline_preference",
                )
            elif pref_mode == OnlineOfflinePreference.OFFLINE and h_mode == ParticipationMode.ONLINE:
                record(
                    "participation_mode",
                    "passed",
                    "Hackathon is online (accessible despite offline preference).",
                    matched_text=h_mode.value,
                    profile_field="online_offline_preference",
                )
            else:
                record(
                    "participation_mode",
                    "passed",
                    f"Participation mode ({h_mode.value}) matches preference ({pref_mode.value}).",
                    matched_text=h_mode.value,
                    profile_field="online_offline_preference",
                )

        # -----------------------------------------------------------------
        # 1. College / University Restriction + Indian College Aliases
        # -----------------------------------------------------------------
        allowed_college_ids: set[str] = set()
        allowed_custom_colleges: set[str] = set()
        matched_college_snippets: list[str] = []

        # Structured education_restrictions support
        structured_colleges = edu_rest.get("allowed_colleges") or edu_rest.get("colleges") or []
        if isinstance(structured_colleges, list):
            for c_item in structured_colleges:
                if isinstance(c_item, str) and c_item.strip():
                    c_ids, c_raw = _resolve_college_ids([c_item])
                    if c_ids:
                        allowed_college_ids.update(c_ids)
                    else:
                        allowed_custom_colleges.update(c_raw)
                    matched_college_snippets.append(c_item.strip())

        # Scan college clauses only if there is restriction phrasing or it's in eligibility_text
        # Ensure description mentions like "Open to all students including IIT Bombay" or
        # venue prefixes like "Hosted by IIT Bombay, open to college students." do not leak.
        for clause in college_clauses:
            clause_is_from_elig = clause in elig_clauses
            clause_sanitized = _strip_venue_phrases(clause)
            has_excl_phrase = bool(
                re.search(
                    r"\b(?:only|exclusively|restricted\s+to|limited\s+to|students\s+of|students\s+from|open\s+to)\b",
                    clause_sanitized,
                    re.IGNORECASE,
                )
            )
            has_inclusive_all = bool(
                re.search(r"\b(?:all\s+colleges|any\s+college|everyone|open\s+to\s+all|including)\b", clause_sanitized, re.IGNORECASE)
            )
            if has_inclusive_all:
                continue
            if clause_is_from_elig or has_excl_phrase:
                # Mask matched spans on a working copy so "BITS Pilani Goa" does not also match "BITS Pilani"
                clause_work = clause_sanitized
                for cid, _alias, pattern in _SORTED_COLLEGE_PATTERNS:
                    m = pattern.search(clause_work)
                    if m:
                        allowed_college_ids.add(cid)
                        matched_college_snippets.append(m.group(0))
                        clause_work = pattern.sub(" __MATCHED_COLLEGE__ ", clause_work)

        # -----------------------------------------------------------------
        # 2. Institution Category Restriction (IIT/NIT/IIIT/BITS/IISc/etc.)
        # -----------------------------------------------------------------
        allowed_categories: set[InstitutionCategory] = set()
        matched_cat_snippets: list[str] = []

        structured_cats = edu_rest.get("institution_categories") or []
        if isinstance(structured_cats, list):
            for cat_item in structured_cats:
                if isinstance(cat_item, str):
                    try:
                        allowed_categories.add(InstitutionCategory(cat_item.strip().lower()))
                        matched_cat_snippets.append(cat_item.strip())
                    except ValueError:
                        pass

        # Inspect masked text (with specific college names replaced) for category-level rules
        category_patterns: list[tuple[InstitutionCategory, re.Pattern[str]]] = [
            (InstitutionCategory.IIT, re.compile(r"\b(?:iits?|iitians?)\b", re.IGNORECASE)),
            (InstitutionCategory.NIT, re.compile(r"\b(?:nits?|nitians?)\b", re.IGNORECASE)),
            (InstitutionCategory.IIIT, re.compile(r"\b(?:iiits?|iiitians?)\b", re.IGNORECASE)),
            (InstitutionCategory.BITS, re.compile(r"\b(?:bits|bitsians?)\b", re.IGNORECASE)),
            (InstitutionCategory.IISC, re.compile(r"\biisc\b", re.IGNORECASE)),
            (
                InstitutionCategory.CENTRAL_UNIVERSITY,
                re.compile(r"\bcentral\s+universit(?:y|ies)\b", re.IGNORECASE),
            ),
            (
                InstitutionCategory.STATE_UNIVERSITY,
                re.compile(r"\bstate\s+universit(?:y|ies)\b", re.IGNORECASE),
            ),
            (
                InstitutionCategory.PRIVATE_UNIVERSITY,
                re.compile(r"\bprivate\s+universit(?:y|ies)\b", re.IGNORECASE),
            ),
            (
                InstitutionCategory.AUTONOMOUS_COLLEGE,
                re.compile(r"\bautonomous\s+colleges?\b", re.IGNORECASE),
            ),
        ]
        # Avoid false-positive category detection on inclusive phrases ("any college", "all institutions")
        for clause in college_clauses:
            clause_sanitized = _strip_venue_phrases(clause)
            if re.search(r"\b(?:all\s+colleges|any\s+college|open\s+to\s+all|including)\b", clause_sanitized, re.IGNORECASE):
                continue
            clause_masked = clause_sanitized
            for _, _, pattern in _SORTED_COLLEGE_PATTERNS:
                clause_masked = pattern.sub(" __MATCHED_COLLEGE__ ", clause_masked)
            if re.search(r"\b(?:cftis?|centrally\s+funded)\b", clause_masked, re.IGNORECASE):
                allowed_categories.update(
                    {
                        InstitutionCategory.IIT,
                        InstitutionCategory.NIT,
                        InstitutionCategory.IIIT,
                        InstitutionCategory.IISC,
                        InstitutionCategory.CENTRAL_UNIVERSITY,
                    }
                )
                matched_cat_snippets.append("CFTI")
            for cat_enum, cat_re in category_patterns:
                m = cat_re.search(clause_masked)
                if m:
                    allowed_categories.add(cat_enum)
                    matched_cat_snippets.append(m.group(0))

        # Evaluate Rules 1 & 2 together (union if text says e.g. "IIT Bombay or any NIT")
        user_college_inputs: list[str] = []
        if preference is not None:
            if preference.college_name:
                user_college_inputs.append(preference.college_name)
            if preference.college_aliases:
                user_college_inputs.extend(
                    a for a in preference.college_aliases if isinstance(a, str) and a.strip()
                )
        user_college_ids, user_college_raw = _resolve_college_ids(user_college_inputs)

        user_inst_cat: InstitutionCategory | None = None
        if preference is not None:
            raw_cat = getattr(preference, "institution_category", None)
            if isinstance(raw_cat, InstitutionCategory):
                user_inst_cat = raw_cat
            elif isinstance(raw_cat, str) and raw_cat.strip():
                try:
                    user_inst_cat = InstitutionCategory(raw_cat.strip().lower())
                except ValueError:
                    user_inst_cat = None
            if user_inst_cat is None:
                user_inst_cat = _infer_category_from_college(user_college_ids, user_college_raw)

        has_college_rule = bool(allowed_college_ids or allowed_custom_colleges)
        has_category_rule = bool(allowed_categories)

        if has_college_rule and has_category_rule:
            # Union: user satisfies if college matches OR category matches
            if not user_college_ids and not user_college_raw and user_inst_cat is None:
                record(
                    "college",
                    "unknown",
                    "Hackathon restricts participation to specific colleges/categories, but user college and institution category are not set.",
                    matched_text=", ".join(matched_college_snippets + matched_cat_snippets),
                    profile_field="college_name",
                )
            elif (
                (user_college_ids & allowed_college_ids)
                or (user_college_raw & allowed_custom_colleges)
                or (user_inst_cat is not None and user_inst_cat in allowed_categories)
            ):
                record(
                    "college",
                    "passed",
                    "User college/institution category matches hackathon restriction.",
                    matched_text=", ".join(matched_college_snippets + matched_cat_snippets),
                    profile_field="college_name",
                )
            else:
                record(
                    "college",
                    "failed",
                    "Hackathon is restricted to specific colleges/institution categories that do not match user's profile.",
                    matched_text=", ".join(matched_college_snippets + matched_cat_snippets),
                    profile_field="college_name",
                )
        elif has_college_rule:
            allowed_labels = [COLLEGE_DISPLAY_NAMES.get(c, c) for c in sorted(allowed_college_ids)] + sorted(
                allowed_custom_colleges
            )
            if not user_college_ids and not user_college_raw:
                record(
                    "college",
                    "unknown",
                    f"Hackathon is restricted to {', '.join(allowed_labels)}, but user college is not set.",
                    matched_text=", ".join(matched_college_snippets),
                    profile_field="college_name",
                )
            elif (user_college_ids & allowed_college_ids) or (user_college_raw & allowed_custom_colleges):
                record(
                    "college",
                    "passed",
                    f"College requirement met ({', '.join(allowed_labels)}).",
                    matched_text=", ".join(matched_college_snippets),
                    profile_field="college_name",
                )
            else:
                record(
                    "college",
                    "failed",
                    f"Hackathon is restricted to {', '.join(allowed_labels)}, which does not match user's college.",
                    matched_text=", ".join(matched_college_snippets),
                    profile_field="college_name",
                )
        elif has_category_rule:
            cat_labels = ", ".join(sorted(c.value.upper() for c in allowed_categories))
            if user_inst_cat is None:
                record(
                    "institution_category",
                    "unknown",
                    f"Hackathon requires institution category ({cat_labels}), but user institution category is not set.",
                    matched_text=", ".join(matched_cat_snippets),
                    profile_field="institution_category",
                )
            elif user_inst_cat in allowed_categories:
                record(
                    "institution_category",
                    "passed",
                    f"Institution category ({user_inst_cat.value.upper()}) matches requirement ({cat_labels}).",
                    matched_text=", ".join(matched_cat_snippets),
                    profile_field="institution_category",
                )
            else:
                record(
                    "institution_category",
                    "failed",
                    f"Hackathon is restricted to {cat_labels} institutions; user is {user_inst_cat.value.upper()}.",
                    matched_text=", ".join(matched_cat_snippets),
                    profile_field="institution_category",
                )
        else:
            record(
                "college",
                "not_restricted",
                "No college or institution category restrictions specified.",
            )

        # -----------------------------------------------------------------
        # 3. Degree Restriction (with multi-option union matching)
        # -----------------------------------------------------------------
        allowed_specific_degrees: set[str] = set()
        allowed_broad_levels: set[str] = set()
        matched_degree_snippets: list[str] = []

        degree_patterns: list[tuple[str, re.Pattern[str]]] = [
            ("btech", re.compile(r"\b(?:b\.?\s*tech|btech|bachelor\s+of\s+technology|bachelor\s+of\s+engineering)\b", re.IGNORECASE)),
            ("btech", re.compile(r"(?-i:(?<![a-zA-Z])B\.?E\.?(?![a-zA-Z]))|(?<![a-zA-Z])b\.e\.?(?![a-zA-Z])|(?<=/)\s*(?i:be)\b|\b(?i:be)\s*/\s*(?i:b\.?\s*tech)\b")),
            ("mtech", re.compile(r"\b(?:m\.?\s*tech|mtech|master\s+of\s+technology|master\s+of\s+engineering)\b", re.IGNORECASE)),
            ("mtech", re.compile(r"(?-i:(?<![a-zA-Z])M\.?E\.?(?![a-zA-Z]))|(?<![a-zA-Z])m\.e\.?(?![a-zA-Z])|(?<=/)\s*(?i:me)\b|\b(?i:me)\s*/\s*(?i:m\.?\s*tech)\b")),
            ("bca", re.compile(r"\b(?:bca|bachelor\s+of\s+computer\s+applications?)\b", re.IGNORECASE)),
            ("mca", re.compile(r"\b(?:mca|master\s+of\s+computer\s+applications?)\b", re.IGNORECASE)),
            ("bsc", re.compile(r"\b(?:b\.?\s*sc|bsc|bachelor\s+of\s+science)\b", re.IGNORECASE)),
            ("msc", re.compile(r"\b(?:m\.?\s*sc|msc|master\s+of\s+science)\b", re.IGNORECASE)),
            ("mba", re.compile(r"\b(?:mba|pgdm|master\s+of\s+business\s+administration)\b", re.IGNORECASE)),
            ("phd", re.compile(r"\b(?:ph\.?\s*d|phd|doctorate|doctoral)\b", re.IGNORECASE)),
            ("diploma", re.compile(r"\b(?:diploma|polytechnic)\b", re.IGNORECASE)),
        ]
        broad_patterns: list[tuple[str, re.Pattern[str]]] = [
            ("undergraduate", re.compile(r"\b(?:undergraduates?|ug\s+students?|ug\s+only|bachelor'?s\s+students?)\b", re.IGNORECASE)),
            ("postgraduate", re.compile(r"\b(?:postgraduates?|pg\s+students?|pg\s+only|master'?s\s+students?)\b|(?<!under)\bgraduates?\s+students?\b", re.IGNORECASE)),
            ("high_school", re.compile(r"\b(?:high\s+school\s+only|high\s+school\s+students\s+only|k-12\s+only|school\s+students\s+only)\b", re.IGNORECASE)),
        ]

        all_degrees_open = bool(
            re.search(r"\b(?:all\s+degrees|any\s+degree|all\s+streams\s+and\s+degrees)\b", combined_lower)
        )
        has_professionals_mention = bool(re.search(r"\bprofessionals?\b", combined_lower))
        _non_student_roles = (
            r"(?:working\s+)?professionals?|developers?|designers?|creators?|makers?|"
            r"builders?|innovators?|entrepreneurs?|freelancers?|enthusiasts?|"
            r"founders?|engineers?|hackers?|researchers?|coders?|programmers?"
        )
        _open_all_student_tail = (
            rf"\s+(?:(?!{_non_student_roles}\b)[a-z0-9./&'-]+(?:,\s*|\s+)){{0,8}}students?\b"
            rf"(?!\s*(?:,\s*(?:(?:and|&|or)\s+)?|\s+(?:and|&|or)\s+)(?:{_non_student_roles})\b)"
        )
        open_to_students_and_pros = bool(
            re.search(
                rf"\b(?:(?:(?:college|university)\s+)?(?:students|undergraduates?|graduates?)(?:\s*,\s*(?:undergraduates?|graduates?|students))*\s*,?\s*(?:and|&|or)\s*(?:working\s+)?professionals?|"
                rf"(?:working\s+)?professionals?(?:\s*,\s*(?:{_non_student_roles}))*\s*,?\s*(?:and|&|or)\s*(?:(?:college|university)\s+)?(?:students?|undergraduates?|graduates?)|"
                rf"open\s+to\s+all(?!{_open_all_student_tail})(?!\s+colleges?\b)|"
                rf"everyone\s+can\s+participate|anyone\s+can\s+participate)\b",
                combined_lower,
            )
        )
        prof_only_m = re.search(
            r"\b(?:working\s+professionals\s+only|only\s+for\s+working\s+professionals|industry\s+professionals\s+only|professionals\s+only)\b",
            combined_lower,
        )
        high_school_only_m = re.search(
            r"\b(?:high\s+school\s+only|high\s+school\s+students\s+only|k-12\s+only|school\s+students\s+only)\b",
            combined_lower,
        )
        college_students_only_m = re.search(
            r"\b(?:(?:only\s+open\s+to|open\s+only\s+to|exclusively\s+for|only\s+for|open\s+to(?:\s+all)?)\s+(?:college|university|enrolled)\s+students|"
            r"(?:college|university|currently\s+enrolled)\s+students\s+only|"
            r"must\s+be\s+(?:a\s+)?(?:currently\s+)?enrolled\s+(?:college|university)?\s*student)\b",
            combined_lower,
        )
        generic_students_only_m = re.search(
            rf"(?:^|[.;:!?,(\[]\s*|\b(?:for|to|of|is|are|be|strictly|exclusively|all|only)\s+)students\s+only\b"
            rf"|\b(?:only\s+for\s+students|only\s+open\s+to\s+students)\b"
            rf"|\bopen\s+to\s+all{_open_all_student_tail}",
            combined_lower,
        )
        has_broad_level_match = any(lvl_re.search(combined_raw) for _, lvl_re in broad_patterns)
        if (
            open_to_students_and_pros
            and not has_professionals_mention
            and (
                college_students_only_m
                or generic_students_only_m
                or high_school_only_m
                or has_broad_level_match
            )
        ):
            open_to_students_and_pros = False

        if not all_degrees_open:
            structured_degrees = edu_rest.get("degrees") or edu_rest.get("allowed_degrees") or []
            if isinstance(structured_degrees, list):
                for d_item in structured_degrees:
                    if isinstance(d_item, str):
                        for deg_key, deg_re in degree_patterns:
                            if deg_re.search(d_item):
                                allowed_specific_degrees.add(deg_key)
                                matched_degree_snippets.append(d_item.strip())

            for deg_key, deg_re in degree_patterns:
                m = deg_re.search(combined_raw)
                if m:
                    allowed_specific_degrees.add(deg_key)
                    matched_degree_snippets.append(m.group(0))

            # Broad level only counts as a restriction if NOT part of "open to UG, PG, and working professionals"
            if not open_to_students_and_pros:
                for lvl_key, lvl_re in broad_patterns:
                    m = lvl_re.search(combined_raw)
                    if m:
                        allowed_broad_levels.add(lvl_key)
                        matched_degree_snippets.append(m.group(0))
                if edu_rest.get("high_school_only"):
                    allowed_broad_levels.add("high_school")
                    matched_degree_snippets.append("high_school_only")
                if isinstance(edu_rest.get("level"), str):
                    lvl_raw = edu_rest["level"].strip().lower()
                    if lvl_raw in {"undergraduate", "postgraduate", "high_school"}:
                        allowed_broad_levels.add(lvl_raw)
                        matched_degree_snippets.append(lvl_raw)

        # Resolve user's degree and broad level
        user_specific_degrees: set[str] = set()
        user_broad_level: str | None = None
        if preference is not None:
            deg_str = getattr(preference, "degree_field", None) or ""
            for deg_key, deg_re in degree_patterns:
                if deg_re.search(deg_str):
                    user_specific_degrees.add(deg_key)
            if user_specific_degrees & {"btech", "bca", "bsc"}:
                user_broad_level = "undergraduate"
            elif user_specific_degrees & {"mtech", "mca", "msc", "mba", "phd"}:
                user_broad_level = "postgraduate"
            if user_broad_level is None:
                if preference.education_level == EducationLevel.UNDERGRADUATE:
                    user_broad_level = "undergraduate"
                elif preference.education_level in (EducationLevel.GRADUATE, EducationLevel.POSTGRADUATE):
                    user_broad_level = "postgraduate"
                elif preference.education_level == EducationLevel.HIGH_SCHOOL:
                    user_broad_level = "high_school"
            raw_ss = getattr(preference, "student_status", None)
            if user_broad_level is None and raw_ss == StudentStatus.HIGH_SCHOOL.value:
                user_broad_level = "high_school"

        ug_degrees = {"btech", "bca", "bsc", "diploma"}
        pg_degrees = {"mtech", "mca", "msc", "mba", "phd"}

        if allowed_specific_degrees or allowed_broad_levels:
            # Map broad levels implied by allowed_specific_degrees
            implied_broad = set(allowed_broad_levels)
            if allowed_specific_degrees & ug_degrees:
                implied_broad.add("undergraduate")
            if allowed_specific_degrees & pg_degrees:
                implied_broad.add("postgraduate")

            if user_specific_degrees:
                deg_match = bool(user_specific_degrees & allowed_specific_degrees)
                broad_match = (
                    ("undergraduate" in allowed_broad_levels and bool(user_specific_degrees & ug_degrees))
                    or ("postgraduate" in allowed_broad_levels and bool(user_specific_degrees & pg_degrees))
                )
                if deg_match or broad_match:
                    record(
                        "degree",
                        "passed",
                        f"Degree requirement met ({', '.join(sorted(user_specific_degrees))}).",
                        matched_text=", ".join(dict.fromkeys(matched_degree_snippets)),
                        profile_field="degree_field",
                    )
                else:
                    record(
                        "degree",
                        "failed",
                        f"Hackathon requires {', '.join(sorted(allowed_specific_degrees or allowed_broad_levels))}; user degree is {', '.join(sorted(user_specific_degrees))}.",
                        matched_text=", ".join(dict.fromkeys(matched_degree_snippets)),
                        profile_field="degree_field",
                    )
            elif user_broad_level is not None:
                if allowed_broad_levels and user_broad_level in allowed_broad_levels:
                    record(
                        "degree",
                        "passed",
                        f"Education level ({user_broad_level}) matches requirement.",
                        matched_text=", ".join(dict.fromkeys(matched_degree_snippets)),
                        profile_field="education_level",
                    )
                elif user_broad_level not in implied_broad:
                    record(
                        "degree",
                        "failed",
                        f"Hackathon degree requirement does not include {user_broad_level}.",
                        matched_text=", ".join(dict.fromkeys(matched_degree_snippets)),
                        profile_field="education_level",
                    )
                else:
                    # Hackathon specified exact degrees (e.g. B.Tech only) and user only gave broad UG
                    record(
                        "degree",
                        "unknown",
                        f"Hackathon specifies degree(s) ({', '.join(sorted(allowed_specific_degrees))}); specify exact degree in profile.",
                        matched_text=", ".join(dict.fromkeys(matched_degree_snippets)),
                        profile_field="degree_field",
                    )
            else:
                record(
                    "degree",
                    "unknown",
                    "Hackathon specifies degree/education requirements, but user degree and education level are unspecified.",
                    matched_text=", ".join(dict.fromkeys(matched_degree_snippets)),
                    profile_field="degree_field",
                )
        else:
            record("degree", "not_restricted", "No specific degree restrictions specified.")

        # -----------------------------------------------------------------
        # 4. Branch / Specialization Restriction
        # -----------------------------------------------------------------
        branch_patterns: list[tuple[str, re.Pattern[str]]] = [
            ("cse", re.compile(r"\b(?:cse|cs|computer\s+science(?:\s+and\s+engineering)?|comp\s*sci|computer\s+engineering|software\s+engineering)\b", re.IGNORECASE)),
            ("it", re.compile(r"(?i:\b(?:information\s+technology|information\s+science|ise)\b)|\bIT\b|(?<=/)\s*(?i:it)\b|(?i:\bit)\s*(?=/|\s+branch|\s+students)")),
            ("ece", re.compile(r"\b(?:ece|electronics\s*(?:and|&)\s*communication|electronics\s+engineering)\b", re.IGNORECASE)),
            ("eee", re.compile(r"\b(?:eee|electrical\s*(?:and|&)\s*electronics|electrical\s+engineering)\b", re.IGNORECASE)),
            ("aiml", re.compile(r"\b(?:ai\s*/\s*ml|ai\s*&\s*ml|aiml|ai\s+and\s+ml|artificial\s+intelligence|machine\s+learning)\b", re.IGNORECASE)),
            ("ds", re.compile(r"\b(?:data\s+science|ai\s*&\s*ds|aids)\b", re.IGNORECASE)),
            ("me", re.compile(r"(?i:\b(?:mechanical\s+engineering|mechanical|mech)\b)|(?<=/)\s*ME\b|\bME(?=\s*/)")),
            ("ce", re.compile(r"(?i:\b(?:civil\s+engineering|civil(?!\s+(?:society|rights|war|liberties|unrest|services?|aviation|disobedience)))\b)|(?<=/)\s*CE\b|\bCE(?=\s*/)")),
            ("biotech", re.compile(r"\b(?:biotechnology|biotech|bioengineering)\b", re.IGNORECASE)),
        ]
        # Avoid false-positive "IT" lowercase pronoun in "it": enforce uppercase IT for standalone "\bIT\b"
        _branch_it_strict_re = re.compile(
            r"(?i:\b(?:information\s+technology|information\s+science|ise)\b)|\bIT\b|(?<=/)\s*(?i:it)\b|(?i:\bit)\s*(?=/|\s+branch|\s+students)",
        )
        _branch_cs_strict_re = re.compile(
            r"\b(?:cse|computer\s+science(?:\s+and\s+engineering)?|comp\s*sci|computer\s+engineering|software\s+engineering)\b|\bCS\b|(?<=/)\s*cs\b|\bcs\s*/",
            re.IGNORECASE,
        )

        def _extract_branches(text_val: str, include_circuit: bool = True) -> tuple[set[str], list[str]]:
            found: set[str] = set()
            snips: list[str] = []
            if include_circuit and re.search(r"\bcircuit(?:al)?\s+branches?\b", text_val, re.IGNORECASE):
                found.update({"cse", "it", "ece", "eee", "aiml", "ds"})
                snips.append("circuit branches")
            m_cs = _branch_cs_strict_re.search(text_val)
            if m_cs:
                found.add("cse")
                snips.append(m_cs.group(0))
            m_it = _branch_it_strict_re.search(text_val)
            if m_it:
                found.add("it")
                snips.append(m_it.group(0))
            for b_key, b_re in branch_patterns:
                if b_key in ("cse", "it"):
                    continue
                m = b_re.search(text_val)
                if m:
                    found.add(b_key)
                    snips.append(m.group(0))
            return found, snips

        all_branches_open = bool(
            re.search(r"\b(?:all\s+branches|any\s+branch|all\s+streams|any\s+stream|all\s+disciplines|any\s+discipline)\b", combined_lower)
        )
        allowed_branches: set[str] = set()
        matched_branch_snippets: list[str] = []
        if not all_branches_open:
            structured_branches = edu_rest.get("branches") or edu_rest.get("allowed_branches") or []
            if isinstance(structured_branches, list):
                for br in structured_branches:
                    if isinstance(br, str):
                        b_found, b_snips = _extract_branches(br, include_circuit=True)
                        allowed_branches.update(b_found)
                        matched_branch_snippets.extend(b_snips)
            # Only treat branch mentions in text as a restriction when paired with restriction context
            for clause in combined_raw_clauses:
                if re.search(
                    r"\b(?:only|exclusively|restricted\s+to|open\s+to|students\s+(?:of|from|in)|branch(?:es)?|stream(?:s)?|pursuing)\b",
                    clause,
                    re.IGNORECASE,
                ):
                    b_found, b_snips = _extract_branches(clause, include_circuit=True)
                    if b_found:
                        allowed_branches.update(b_found)
                        matched_branch_snippets.extend(b_snips)

        if allowed_branches:
            user_branch_text = ""
            if preference is not None:
                user_branch_text = (preference.branch or "").strip()
                if not user_branch_text and preference.degree_field:
                    user_branch_text = preference.degree_field.strip()
            user_branches, _ = _extract_branches(user_branch_text, include_circuit=False)
            # Also match explicit shorthand tokens if typed directly in profile branch
            user_branch_lower = user_branch_text.lower()
            if user_branch_lower in {"it", "information technology"}:
                user_branches.add("it")
            if user_branch_lower in {"cs", "cse"}:
                user_branches.add("cse")
            if user_branch_lower in {"me", "mech", "mechanical", "mechanical engineering"}:
                user_branches.add("me")
            if user_branch_lower in {"ce", "civil", "civil engineering"}:
                user_branches.add("ce")

            if not user_branch_text or not user_branches:
                record(
                    "branch",
                    "unknown",
                    f"Hackathon restricts branches to {', '.join(sorted(b.upper() for b in allowed_branches))}, but user branch is not specified.",
                    matched_text=", ".join(dict.fromkeys(matched_branch_snippets)),
                    profile_field="branch",
                )
            elif user_branches & allowed_branches:
                record(
                    "branch",
                    "passed",
                    f"Branch requirement met ({', '.join(sorted(b.upper() for b in user_branches))}).",
                    matched_text=", ".join(dict.fromkeys(matched_branch_snippets)),
                    profile_field="branch",
                )
            else:
                record(
                    "branch",
                    "failed",
                    f"Hackathon is restricted to {', '.join(sorted(b.upper() for b in allowed_branches))} branch(es); user branch is {user_branch_text}.",
                    matched_text=", ".join(dict.fromkeys(matched_branch_snippets)),
                    profile_field="branch",
                )
        else:
            record("branch", "not_restricted", "No branch or specialization restrictions specified.")

        # -----------------------------------------------------------------
        # 5. Academic Year & Graduation Year
        # -----------------------------------------------------------------
        allowed_grad_years: set[int] = set()
        grad_snippets: list[str] = []

        # Graduation year range e.g. "2026-2028 batch" or "2026 to 2028 graduates"
        for m in re.finditer(
            r"\b(202[0-9]|203[0-5])\s*(?:-|to)\s*(202[0-9]|203[0-5])\s*(?:batch|graduates?|passouts?|class)\b",
            combined_lower,
        ):
            y1, y2 = int(m.group(1)), int(m.group(2))
            if y1 <= y2:
                allowed_grad_years.update(range(y1, y2 + 1))
                grad_snippets.append(m.group(0))

        # Graduation year list/single e.g. "2026/2027 batch", "2026, 2027, and 2028 batch", "class of 2027"
        for m in re.finditer(
            r"\b(?:class\s+of|batch\s+(?:of)?|graduating\s+(?:in|year)|pass[\s-]?outs?\s+(?:of)?)\s*((?:202[0-9]|203[0-5])(?:\s*(?:,\s*(?:and|or)?|/|or|and)\s*(?:202[0-9]|203[0-5]))*)\b",
            combined_lower,
        ):
            for yr in re.findall(r"20[23]\d", m.group(1)):
                allowed_grad_years.add(int(yr))
            grad_snippets.append(m.group(0))

        for m in re.finditer(
            r"\b((?:202[0-9]|203[0-5])(?:\s*(?:,\s*(?:and|or)?|/|or|and)\s*(?:202[0-9]|203[0-5]))*)\s+(?:batch|graduates?|pass[\s-]?outs?)\b",
            combined_lower,
        ):
            for yr in re.findall(r"20[23]\d", m.group(1)):
                allowed_grad_years.add(int(yr))
            grad_snippets.append(m.group(0))

        if isinstance(edu_rest.get("graduation_years"), list):
            for yr in edu_rest["graduation_years"]:
                if isinstance(yr, int):
                    allowed_grad_years.add(yr)
                    grad_snippets.append(str(yr))

        if allowed_grad_years:
            user_grad_yr = getattr(preference, "graduation_year", None) if preference else None
            if user_grad_yr is None:
                record(
                    "graduation_year",
                    "unknown",
                    f"Hackathon targets graduation batch {', '.join(str(y) for y in sorted(allowed_grad_years))}, but user graduation_year is not set.",
                    matched_text=", ".join(dict.fromkeys(grad_snippets)),
                    profile_field="graduation_year",
                )
            elif user_grad_yr in allowed_grad_years:
                record(
                    "graduation_year",
                    "passed",
                    f"Graduation year ({user_grad_yr}) matches eligible batch.",
                    matched_text=", ".join(dict.fromkeys(grad_snippets)),
                    profile_field="graduation_year",
                )
            else:
                record(
                    "graduation_year",
                    "failed",
                    f"Hackathon is restricted to graduation year(s) {', '.join(str(y) for y in sorted(allowed_grad_years))}; user graduation year is {user_grad_yr}.",
                    matched_text=", ".join(dict.fromkeys(grad_snippets)),
                    profile_field="graduation_year",
                )

        # Academic year checks
        allowed_acad_years: set[int] = set()
        acad_snippets: list[str] = []

        # "2nd year and above", "2nd year onwards", "3rd year+"
        for m in re.finditer(
            r"\b(?:(1)(?:st)?|(2)(?:nd)?|(3)(?:rd)?|(4)(?:th)?|first|second|third|fourth)\s+year\s*(?:and\s+above|onwards|\+)\b",
            combined_lower,
        ):
            word_map = {"first": 1, "second": 2, "third": 3, "fourth": 4}
            txt = m.group(0)
            yr_num = next((int(g) for g in m.groups() if g is not None), None)
            if yr_num is None:
                for w, v in word_map.items():
                    if w in txt:
                        yr_num = v
                        break
            if yr_num is not None:
                allowed_acad_years.update(range(yr_num, 7))
                acad_snippets.append(m.group(0))

        # Ranges like "1st - 3rd year", "2nd to 4th year"
        for m in re.finditer(
            r"\b([1-4])(?:st|nd|rd|th)?\s*(?:-|to)\s*([1-4])(?:st|nd|rd|th)?\s+years?\b",
            combined_lower,
        ):
            y1, y2 = int(m.group(1)), int(m.group(2))
            if y1 <= y2:
                allowed_acad_years.update(range(y1, y2 + 1))
                acad_snippets.append(m.group(0))

        # Explicit lists/mentions like "2nd/3rd/4th year", "1st, 2nd, 3rd, and 4th year", "pre-final and final year"
        if not allowed_acad_years:
            for m in re.finditer(
                r"\b((?:1st|2nd|3rd|4th|first|second|third|fourth|pre[\s-]?final|final)(?:\s*(?:,\s*(?:and|or)?|/|or|and)\s*(?:1st|2nd|3rd|4th|first|second|third|fourth|pre[\s-]?final|final))*)\s+years?\b",
                combined_lower,
            ):
                phrase = m.group(1)
                if re.search(r"\b(?:1st|first)\b", phrase):
                    allowed_acad_years.add(1)
                if re.search(r"\b(?:2nd|second)\b", phrase):
                    allowed_acad_years.add(2)
                if re.search(r"\b(?:3rd|third|pre[\s-]?final)\b", phrase):
                    allowed_acad_years.add(3)
                if re.search(r"(?<!pre-)(?<!pre )\b(?:4th|fourth|final)\b", phrase):
                    allowed_acad_years.add(4)
                acad_snippets.append(m.group(0))

        if allowed_acad_years:
            user_acad_yr = getattr(preference, "academic_year", None) if preference else None
            if user_acad_yr is None:
                record(
                    "academic_year",
                    "unknown",
                    f"Hackathon specifies academic year restriction ({', '.join(str(y) for y in sorted(allowed_acad_years))}), but user academic_year is not set.",
                    matched_text=", ".join(dict.fromkeys(acad_snippets)),
                    profile_field="academic_year",
                )
            elif user_acad_yr in allowed_acad_years:
                record(
                    "academic_year",
                    "passed",
                    f"Academic year ({user_acad_yr}) meets requirement.",
                    matched_text=", ".join(dict.fromkeys(acad_snippets)),
                    profile_field="academic_year",
                )
            else:
                record(
                    "academic_year",
                    "failed",
                    f"Hackathon requires academic year(s) {', '.join(str(y) for y in sorted(allowed_acad_years))}; user is in year {user_acad_yr}.",
                    matched_text=", ".join(dict.fromkeys(acad_snippets)),
                    profile_field="academic_year",
                )
        elif not allowed_grad_years:
            record("academic_year", "not_restricted", "No academic or graduation year restrictions specified.")

        # -----------------------------------------------------------------
        # 6. Student-Only vs Working Professional vs Open-to-All
        # -----------------------------------------------------------------
        user_student_status: str | None = None
        if preference is not None:
            raw_ss = getattr(preference, "student_status", None)
            if isinstance(raw_ss, StudentStatus):
                user_student_status = raw_ss.value
            elif isinstance(raw_ss, str) and raw_ss.strip():
                user_student_status = raw_ss.strip().lower()
            else:
                # Safe fallback from education_level (ANY remains None; OTHER denotes non-student)
                if preference.education_level in (
                    EducationLevel.UNDERGRADUATE,
                    EducationLevel.GRADUATE,
                    EducationLevel.POSTGRADUATE,
                ):
                    user_student_status = StudentStatus.STUDENT.value
                elif preference.education_level == EducationLevel.HIGH_SCHOOL:
                    user_student_status = StudentStatus.HIGH_SCHOOL.value
                elif preference.education_level == EducationLevel.OTHER:
                    user_student_status = StudentStatus.OTHER.value

        if open_to_students_and_pros:
            record(
                "student_status",
                "passed",
                "Hackathon is open to both students and working professionals.",
                matched_text="open to students and professionals",
                profile_field="student_status",
            )
        elif prof_only_m:
            if user_student_status is None:
                record(
                    "student_status",
                    "unknown",
                    "Hackathon is for working professionals only, and user student_status is not set.",
                    matched_text=prof_only_m.group(0),
                    profile_field="student_status",
                )
            elif user_student_status == StudentStatus.WORKING_PROFESSIONAL.value:
                record(
                    "student_status",
                    "passed",
                    "Working professional requirement met.",
                    matched_text=prof_only_m.group(0),
                    profile_field="student_status",
                )
            else:
                record(
                    "student_status",
                    "failed",
                    f"Hackathon is for working professionals only; user status is {user_student_status}.",
                    matched_text=prof_only_m.group(0),
                    profile_field="student_status",
                )
        elif high_school_only_m or edu_rest.get("high_school_only"):
            snippet = high_school_only_m.group(0) if high_school_only_m else "high_school_only"
            if user_student_status is None:
                record(
                    "student_status",
                    "unknown",
                    "Hackathon is for high school students only, and user status is not set.",
                    matched_text=snippet,
                    profile_field="student_status",
                )
            elif user_student_status == StudentStatus.HIGH_SCHOOL.value:
                record(
                    "student_status",
                    "passed",
                    "High school student requirement met.",
                    matched_text=snippet,
                    profile_field="student_status",
                )
            else:
                record(
                    "student_status",
                    "failed",
                    f"Hackathon is for high school students only; user status is {user_student_status}.",
                    matched_text=snippet,
                    profile_field="student_status",
                )
        elif college_students_only_m or generic_students_only_m or edu_rest.get("students_only"):
            snippet = (
                college_students_only_m.group(0)
                if college_students_only_m
                else (generic_students_only_m.group(0) if generic_students_only_m else "students_only")
            )
            if user_student_status is None:
                record(
                    "student_status",
                    "unknown",
                    "Hackathon is restricted to students, and user student_status is not set.",
                    matched_text=snippet,
                    profile_field="student_status",
                )
            elif user_student_status == StudentStatus.STUDENT.value:
                record(
                    "student_status",
                    "passed",
                    "Student-only participation requirement met.",
                    matched_text=snippet,
                    profile_field="student_status",
                )
            elif user_student_status == StudentStatus.HIGH_SCHOOL.value and not college_students_only_m and not edu_rest.get("students_only"):
                record(
                    "student_status",
                    "requires_manual_verification",
                    "Hackathon specifies 'students only'; verify whether high school students are eligible.",
                    matched_text=snippet,
                    profile_field="student_status",
                )
            else:
                record(
                    "student_status",
                    "failed",
                    f"Hackathon is restricted to university/college students only (enrolled students); user status is {user_student_status}.",
                    matched_text=snippet,
                    profile_field="student_status",
                )
        else:
            record("student_status", "not_restricted", "No student vs professional restriction specified.")

        # -----------------------------------------------------------------
        # 7. Indian-Resident / Country Restrictions (Bug 3A Fix)
        # -----------------------------------------------------------------
        india_only_re = re.compile(
            r"\b(?:"
            r"indian\s+(?:residents|citizens|nationals)(?:\s+only)?|"
            r"(?:residents|citizens|nationals)\s+of\s+india(?:\s+only)?|"
            r"(?:only\s+open\s+to|open\s+only\s+to|restricted\s+to|exclusively\s+for)\s+(?:residents\s+of\s+|citizens\s+of\s+)?india\b|"
            r"india\s+only|pan[\s-]india|must\s+be\s+(?:a\s+)?(?:resident|citizen)\s+of\s+india|based\s+in\s+india\s+only"
            r")\b",
            re.IGNORECASE,
        )
        foreign_country_re = re.compile(
            r"\b(?:"
            r"(?:(?:only\s+open\s+to|open\s+only\s+to|restricted\s+to|exclusively\s+for)\s+(?:(?:residents|citizens|nationals)\s+of\s+(?:the\s+)?)?)"
            r"(usa|u\.s\.a\.|u\.s\.|us|united\s+states|uk|u\.k\.|united\s+kingdom|canada|australia|singapore|germany|europe|european\s+union|uae|japan)\b|"
            r"\b(us|usa|u\.s\.|uk|canadian|australian|singapore|eu)\s+(?:residents|citizens|nationals)\s+only\b|"
            r"\b(?:residents|citizens|nationals)\s+of\s+(?:the\s+)?(usa|u\.s\.a\.|u\.s\.|us|united\s+states|uk|u\.k\.|united\s+kingdom|canada|australia|singapore|germany|europe|european\s+union|uae|japan)(?:\s+only)?\b"
            r")",
            re.IGNORECASE,
        )

        india_match = india_only_re.search(combined_raw)
        foreign_match = foreign_country_re.search(combined_raw)
        structured_country = (edu_rest.get("country") or "").strip().lower() if isinstance(edu_rest.get("country"), str) else ""
        if edu_rest.get("indian_residents_only") or structured_country == "india":
            india_restricted = True
            india_snip = "indian_residents_only"
        elif india_match:
            india_restricted = True
            india_snip = india_match.group(0)
        else:
            india_restricted = False
            india_snip = None

        user_indian_resident: bool | None = None
        user_country_norm: str | None = None
        user_country_display: str | None = None
        if preference is not None:
            if preference.country and preference.country.strip():
                user_country_display = preference.country.strip()
                user_country_norm = user_country_display.lower()
            raw_res = getattr(preference, "indian_resident", None)
            if isinstance(raw_res, bool):
                user_indian_resident = raw_res
            elif user_country_norm in {"india", "in", "ind"}:
                user_indian_resident = True
            elif user_country_norm is not None:
                user_indian_resident = False

        if india_restricted and not foreign_match:
            if user_indian_resident is True:
                record(
                    "indian_resident",
                    "passed",
                    "Indian residency requirement met.",
                    matched_text=india_snip,
                    profile_field="indian_resident",
                )
            elif user_indian_resident is False:
                record(
                    "indian_resident",
                    "failed",
                    "Hackathon is restricted to Indian residents/citizens.",
                    matched_text=india_snip,
                    profile_field="indian_resident",
                )
            else:
                record(
                    "indian_resident",
                    "unknown",
                    "Hackathon is restricted to Indian residents, and residency/country is not set in profile.",
                    matched_text=india_snip,
                    profile_field="indian_resident",
                )
        elif foreign_match and not india_restricted:
            target_country = next((g for g in foreign_match.groups() if g), "").strip().lower()
            foreign_aliases = {
                "us": {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"},
                "usa": {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"},
                "u.s.": {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"},
                "u.s.a.": {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"},
                "united states": {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"},
                "uk": {"uk", "u.k.", "united kingdom"},
                "u.k.": {"uk", "u.k.", "united kingdom"},
                "united kingdom": {"uk", "u.k.", "united kingdom"},
                "canadian": {"canada"},
                "canada": {"canada"},
                "australian": {"australia"},
                "australia": {"australia"},
                "singapore": {"singapore"},
                "germany": {"germany"},
                "eu": {"europe", "european union", "eu"},
                "europe": {"europe", "european union", "eu"},
                "european union": {"europe", "european union", "eu"},
                "uae": {"uae", "united arab emirates"},
                "japan": {"japan"},
            }
            accepted_set = foreign_aliases.get(target_country, {target_country})
            if user_country_norm and user_country_norm in accepted_set:
                record(
                    "country",
                    "passed",
                    f"Country residency requirement met ({user_country_display}).",
                    matched_text=foreign_match.group(0),
                    profile_field="country",
                )
            elif user_indian_resident is True or user_country_norm is not None:
                record(
                    "country",
                    "failed",
                    f"Hackathon appears restricted to {target_country.upper()} residents/citizens.",
                    matched_text=foreign_match.group(0),
                    profile_field="country",
                )
            else:
                record(
                    "country",
                    "unknown",
                    "Hackathon specifies foreign residency requirements, and user country/residency is not set.",
                    matched_text=foreign_match.group(0),
                    profile_field="country",
                )
        elif hackathon.participation_mode == ParticipationMode.OFFLINE and hackathon.country:
            h_country_norm = hackathon.country.strip().lower()
            india_names = {"india", "in", "ind"}
            us_names = {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"}
            uk_names = {"uk", "u.k.", "united kingdom"}

            def _same_country(a: str, b: str) -> bool:
                if a == b:
                    return True
                return any(a in group and b in group for group in (india_names, us_names, uk_names))

            if h_country_norm in india_names and user_indian_resident is True:
                record(
                    "country",
                    "passed",
                    f"In-person location matches user country ({hackathon.country}).",
                    matched_text=hackathon.country,
                    profile_field="country" if user_country_norm else "indian_resident",
                )
            elif user_country_norm and _same_country(user_country_norm, h_country_norm):
                record(
                    "country",
                    "passed",
                    f"In-person location matches user country ({hackathon.country}).",
                    matched_text=hackathon.country,
                    profile_field="country",
                )
            elif user_country_norm:
                record(
                    "country",
                    "unknown",
                    f"In-person hackathon takes place in {hackathon.country}, while user country is {user_country_display}.",
                    matched_text=hackathon.country,
                    profile_field="country",
                )
            elif h_country_norm in india_names and user_indian_resident is False:
                record(
                    "country",
                    "unknown",
                    f"In-person hackathon takes place in {hackathon.country}, while user is not an Indian resident.",
                    matched_text=hackathon.country,
                    profile_field="indian_resident",
                )
            else:
                record("country", "not_restricted", "No residency restrictions detected for in-person event.")
        else:
            record("indian_resident", "not_restricted", "No country or residency restrictions detected.")

        # -----------------------------------------------------------------
        # 8. Age Restrictions
        # -----------------------------------------------------------------
        min_age: int | None = None
        max_age_inclusive: int | None = None
        max_age_exclusive: int | None = None
        age_snippets: list[str] = []

        if isinstance(edu_rest.get("min_age"), int):
            min_age = edu_rest["min_age"]
            age_snippets.append(f"min_age={min_age}")
        if isinstance(edu_rest.get("max_age"), int):
            max_age_inclusive = edu_rest["max_age"]
            age_snippets.append(f"max_age={max_age_inclusive}")

        _non_age_unit_neg_lookahead = (
            r"(?![\s-]*(?:hours?|hrs?|hr|mins?|minutes?|secs?|seconds?|days?|weeks?|months?|"
            r"%|percent|k\b|m\b|mb|gb|tb|kb|members?|teammates?|teams?|participants?|"
            r"lines?|words?|pages?|slides?|usd|inr|rs\.?|dollars?|rupees?))"
        )

        # Range: "16-24", "ages 18 to 25", "between 18 and 25"
        for m in re.finditer(
            r"\b(?:ages?\s*(?:between\s+)?|between\s+)(\d{2})\s*(?:-|to|and)\s*(\d{2})(?:\s*years?(?:\s+old)?)?\b",
            combined_lower,
        ):
            a1, a2 = int(m.group(1)), int(m.group(2))
            if 10 <= a1 <= a2 <= 65:
                min_age = max(min_age, a1) if min_age is not None else a1
                max_age_inclusive = min(max_age_inclusive, a2) if max_age_inclusive is not None else a2
                age_snippets.append(m.group(0))

        # Min age: "18+", "at least 18", "minimum age 18", "18 years or older"
        min_age_res = (
            r"\b(?:minimum\s+age(?:\s+of)?|min\.?\s*age(?:\s+of)?)\s*(\d{2})\s*(?:years?(?:\s+old|\s+of\s+age)?)?(?:\s*(?:or\s+older|and\s+above|\+|onwards))?",
            rf"\b(?:at\s+least|must\s+be(?:\s+at\s+least)?)\s*(\d{{2}})(?:\s*years?(?:\s+old|\s+of\s+age)?\b|{_non_age_unit_neg_lookahead}\b)(?:\s*(?:or\s+older|and\s+above|\+|onwards))?",
            r"\b(\d{2})\s*(?:years?(?:\s+old|\s+of\s+age)?)\s*(?:or\s+older|and\s+above|onwards)\b",
            r"\b(?:ages?\s*)?(\d{2})\s*\+(?=\s*(?:years?|old|age|only|participants|\b))",
        )
        for pat in min_age_res:
            for m in re.finditer(pat, combined_lower):
                val = int(m.group(1))
                if 12 <= val <= 65:
                    min_age = max(min_age, val) if min_age is not None else val
                    age_snippets.append(m.group(0))

        # Max age exclusive: "under 25", "below 24", "younger than 26" (exclude non-age units like "under 24 hours")
        for m in re.finditer(
            rf"\b(?:under|below|younger\s+than|less\s+than)\s+(\d{{2}})(?:\s*years?(?:\s+old|\s+of\s+age)?\b|{_non_age_unit_neg_lookahead}\b)",
            combined_lower,
        ):
            val = int(m.group(1))
            if 12 <= val <= 65:
                max_age_exclusive = min(max_age_exclusive, val) if max_age_exclusive is not None else val
                age_snippets.append(m.group(0))

        # Max age inclusive: "up to 25 years", "maximum age 25"
        for m in re.finditer(
            r"\b(?:max(?:imum)?\s+age(?:\s+of)?|up\s+to\s+age(?:\s+of)?|not\s+older\s+than)\s*(\d{2})(?:\s*years?(?:\s+old|\s+of\s+age)?)?\b",
            combined_lower,
        ):
            val = int(m.group(1))
            if 12 <= val <= 65:
                max_age_inclusive = min(max_age_inclusive, val) if max_age_inclusive is not None else val
                age_snippets.append(m.group(0))

        if min_age is not None or max_age_inclusive is not None or max_age_exclusive is not None:
            user_age = getattr(preference, "age", None) if preference else None
            if user_age is None:
                record(
                    "age",
                    "unknown",
                    "Hackathon specifies age restrictions, but user age is not set in profile.",
                    matched_text=", ".join(dict.fromkeys(age_snippets)),
                    profile_field="age",
                )
            elif min_age is not None and user_age < min_age:
                record(
                    "age",
                    "failed",
                    f"Hackathon requires minimum age {min_age}, but user age is {user_age}.",
                    matched_text=", ".join(dict.fromkeys(age_snippets)),
                    profile_field="age",
                )
            elif max_age_exclusive is not None and user_age >= max_age_exclusive:
                record(
                    "age",
                    "failed",
                    f"Hackathon requires age under {max_age_exclusive}, but user age is {user_age}.",
                    matched_text=", ".join(dict.fromkeys(age_snippets)),
                    profile_field="age",
                )
            elif max_age_inclusive is not None and user_age > max_age_inclusive:
                record(
                    "age",
                    "failed",
                    f"Hackathon maximum age is {max_age_inclusive}, but user age is {user_age}.",
                    matched_text=", ".join(dict.fromkeys(age_snippets)),
                    profile_field="age",
                )
            else:
                record(
                    "age",
                    "passed",
                    f"Age requirement met (user age {user_age}).",
                    matched_text=", ".join(dict.fromkeys(age_snippets)),
                    profile_field="age",
                )
        else:
            record("age", "not_restricted", "No age restrictions specified.")

        # -----------------------------------------------------------------
        # 9. Team Size (Bug 5 & Bug 5B Fix)
        # -----------------------------------------------------------------
        h_min = hackathon.min_team_size
        h_max = hackathon.max_team_size
        team_size_snippet: str | None = None

        if h_min is None and h_max is None and combined_lower:
            m_range = re.search(
                r"\bteam(?:s)?\s+(?:size|of)\s*(?::|\s)\s*(\d{1,2})\s*(?:-|to)\s*(\d{1,2})\b"
                r"|\b(\d{1,2})\s*(?:-|to)\s*(\d{1,2})\s*(?:members|teammates|participants)\b",
                combined_lower,
            )
            if m_range:
                nums = [int(g) for g in m_range.groups() if g is not None]
                if len(nums) == 2 and 1 <= nums[0] <= nums[1] <= 20:
                    h_min, h_max = nums[0], nums[1]
                    team_size_snippet = m_range.group(0)
            else:
                m_min = re.search(
                    r"\b(?:min(?:imum)?\s+(?:team\s+size(?:\s+of)?|of)|at\s+least)\s*(\d{1,2})\s*(?:members|teammates|participants)\b",
                    combined_lower,
                )
                m_max = re.search(
                    r"\b(?:max(?:imum)?\s+(?:team\s+size(?:\s+of)?|of)|up\s+to)\s*(\d{1,2})\s*(?:members|teammates|participants)\b",
                    combined_lower,
                )
                if m_min:
                    val = int(m_min.group(1))
                    if 1 <= val <= 20:
                        h_min = val
                        team_size_snippet = m_min.group(0)
                if m_max:
                    val = int(m_max.group(1))
                    if 1 <= val <= 20:
                        h_max = val
                        team_size_snippet = m_max.group(0)

        if h_min is None and h_max is None:
            # Bug 5 Fix: Missing hackathon team size is NOT a restriction or UNKNOWN
            record(
                "team_size",
                "not_restricted",
                "Team size requirements are not specified by hackathon.",
            )
        else:
            # Bug 5B Fix: Never fabricate user defaults (e.g. 1..4) when user fields are None
            user_min = preference.team_size_min if preference is not None else None
            user_max = preference.team_size_max if preference is not None else None

            if h_min is not None and user_max is not None and user_max < h_min:
                record(
                    "team_size",
                    "failed",
                    f"Requires minimum team size of {h_min}, but user preferred max is {user_max}.",
                    matched_text=team_size_snippet or f"min_team_size={h_min}",
                    profile_field="team_size_max",
                )
            elif h_max is not None and user_min is not None and user_min > h_max:
                record(
                    "team_size",
                    "failed",
                    f"Maximum team size is {h_max}, but user preferred min is {user_min}.",
                    matched_text=team_size_snippet or f"max_team_size={h_max}",
                    profile_field="team_size_min",
                )
            else:
                record(
                    "team_size",
                    "passed",
                    f"Team size limits compatible (min {h_min if h_min is not None else 1}, max {h_max if h_max is not None else 'unlimited'}).",
                    matched_text=team_size_snippet,
                    profile_field="team_size_min" if (user_min is not None or user_max is not None) else None,
                )

        # -----------------------------------------------------------------
        # 10. Cross-College vs Same-College Rules
        # -----------------------------------------------------------------
        same_college_m = re.search(
            r"\b(?:"
            r"same\s+college\s+only|intra[\s-]?college|intracollege|"
            r"(?:members|teammates|participants)\s+(?:must\s+be\s+)?from\s+the\s+same\s+(?:college|institution|university)|"
            r"(?:cross[\s-]?college|inter[\s-]?college)\s+(?:teams\s+)?(?:are\s+)?not\s+allowed|"
            r"no\s+(?:cross[\s-]?college|inter[\s-]?college)"
            r")\b",
            combined_lower,
        )
        cross_college_m = re.search(
            r"\b(?:inter[\s-]?college|intercollege|cross[\s-]?college|cross\s+college|different\s+colleges\s+allowed)\b",
            combined_lower,
        )

        if same_college_m or edu_rest.get("same_college_only"):
            snip = same_college_m.group(0) if same_college_m else "same_college_only"
            user_cross = getattr(preference, "cross_college_open", None) if preference else None
            if user_cross is None:
                record(
                    "cross_college",
                    "unknown",
                    "Hackathon requires teammates from the same college, and cross_college_open is not set.",
                    matched_text=snip,
                    profile_field="cross_college_open",
                )
            elif user_cross is False:
                record(
                    "cross_college",
                    "passed",
                    "Same-college team requirement matches user preference.",
                    matched_text=snip,
                    profile_field="cross_college_open",
                )
            else:
                record(
                    "cross_college",
                    "requires_manual_verification",
                    "Hackathon restricts teams to the same college; verify you can form a same-college team.",
                    matched_text=snip,
                    profile_field="cross_college_open",
                )
        elif cross_college_m:
            record(
                "cross_college",
                "passed",
                "Cross-college/inter-college teams are permitted.",
                matched_text=cross_college_m.group(0),
                profile_field="cross_college_open",
            )
        else:
            record("cross_college", "not_restricted", "No cross-college team restriction specified.")

        # -----------------------------------------------------------------
        # 11. Individual vs Team Rules
        # -----------------------------------------------------------------
        no_solo_m = re.search(
            r"\b(?:team(?:s)?\s+only|only\s+teams|no\s+solo|solo\s+(?:participation\s+)?not\s+allowed|individual\s+(?:participation\s+)?not\s+allowed)\b",
            combined_lower,
        )
        solo_only_m = re.search(
            r"\b(?:solo\s+only|individual(?:s)?\s+only|individual\s+participation\s+only|no\s+teams\s+allowed)\b",
            combined_lower,
        )
        both_solo_team_m = re.search(
            r"\b(?:individual\s+or\s+team|solo\s+or\s+team|individuals\s+and\s+teams|solo\s+and\s+team)\b",
            combined_lower,
        )

        is_solo_only = bool(solo_only_m or (h_max == 1))
        is_team_only = bool(no_solo_m or (h_min is not None and h_min >= 2))

        user_solo_pref: str | None = None
        if preference is not None:
            raw_stp = getattr(preference, "solo_or_team_preference", None)
            if isinstance(raw_stp, SoloOrTeamPreference):
                user_solo_pref = raw_stp.value
            elif isinstance(raw_stp, str) and raw_stp.strip():
                user_solo_pref = raw_stp.strip().lower()

        if both_solo_team_m and not (is_solo_only or is_team_only):
            record(
                "solo_or_team",
                "passed",
                "Both individual and team participation are permitted.",
                matched_text=both_solo_team_m.group(0),
                profile_field="solo_or_team_preference",
            )
        elif is_solo_only and not is_team_only:
            snip = solo_only_m.group(0) if solo_only_m else "max_team_size=1"
            if user_solo_pref == SoloOrTeamPreference.TEAM.value:
                record(
                    "solo_or_team",
                    "failed",
                    "Hackathon allows solo/individual participation only, but user prefers team participation.",
                    matched_text=snip,
                    profile_field="solo_or_team_preference",
                )
            elif user_solo_pref in (SoloOrTeamPreference.SOLO.value, SoloOrTeamPreference.EITHER.value) or (
                preference is not None and preference.team_size_max == 1
            ):
                record(
                    "solo_or_team",
                    "passed",
                    "Solo participation requirement matches user preference.",
                    matched_text=snip,
                    profile_field="solo_or_team_preference",
                )
            else:
                record(
                    "solo_or_team",
                    "unknown",
                    "Hackathon is solo-only, and solo_or_team_preference is not specified.",
                    matched_text=snip,
                    profile_field="solo_or_team_preference",
                )
        elif is_team_only and not is_solo_only:
            snip = no_solo_m.group(0) if no_solo_m else f"min_team_size={h_min}"
            if user_solo_pref == SoloOrTeamPreference.SOLO.value:
                record(
                    "solo_or_team",
                    "failed",
                    "Hackathon requires team participation (no solo), but user prefers solo participation.",
                    matched_text=snip,
                    profile_field="solo_or_team_preference",
                )
            elif user_solo_pref in (SoloOrTeamPreference.TEAM.value, SoloOrTeamPreference.EITHER.value) or (
                preference is not None and preference.team_size_min is not None and preference.team_size_min >= 2
            ):
                record(
                    "solo_or_team",
                    "passed",
                    "Team participation requirement matches user preference.",
                    matched_text=snip,
                    profile_field="solo_or_team_preference",
                )
            else:
                record(
                    "solo_or_team",
                    "unknown",
                    "Hackathon requires team participation, and solo_or_team_preference is not specified.",
                    matched_text=snip,
                    profile_field="solo_or_team_preference",
                )
        else:
            record("solo_or_team", "not_restricted", "No solo-only or team-only participation restriction specified.")

        # -----------------------------------------------------------------
        # 12. Subjective / Ambiguous / Unverifiable Rules -> Manual Verification
        # -----------------------------------------------------------------
        manual_rules: list[tuple[str, str, re.Pattern[str]]] = [
            (
                "selected_colleges",
                "Hackathon restricts participation to 'selected/partner colleges' without an explicit verifiable list.",
                re.compile(r"\b(?:selected\s+colleges?|select\s+colleges?|partner\s+colleges?|shortlisted\s+colleges?|invited\s+colleges?|participating\s+colleges\s+only)\b", re.IGNORECASE),
            ),
            (
                "resume_shortlisting",
                "Hackathon requires resume/profile shortlisting; eligibility depends on organizer review.",
                re.compile(r"\b(?:shortlisted\s+based\s+on\s+resume|resume\s+screening|resume\s+shortlisting|shortlisted\s+candidates|selection\s+based\s+on\s+resume)\b", re.IGNORECASE),
            ),
            (
                "invitation_only",
                "Hackathon is invitation-only or requires an invite.",
                re.compile(r"\b(?:invitation[\s-]+only|invite[\s-]+only|by\s+invitation)\b", re.IGNORECASE),
            ),
            (
                "referral_or_approval",
                "Hackathon requires referral or institutional/organizer approval.",
                re.compile(r"\b(?:referral\s+required|faculty\s+approval|dean\s+approval|hod\s+approval|nomination\s+required|subject\s+to\s+(?:organizer\s+)?approval|approval\s+required)\b", re.IGNORECASE),
            ),
            (
                "academic_standing",
                "Hackathon specifies CGPA/GPA or academic standing criteria not tracked in profile.",
                re.compile(r"\b(?:cgpa|minimum\s+gpa|gpa\s+requirement|good\s+academic\s+standing|minimum\s+percentage)\b", re.IGNORECASE),
            ),
            (
                "portfolio_review",
                "Hackathon requires portfolio or prior experience verification.",
                re.compile(r"\b(?:portfolio\s+review|github\s+review|prior\s+experience\s+required)\b", re.IGNORECASE),
            ),
            (
                "demographic_or_diversity",
                "Hackathon specifies demographic/diversity criteria (e.g. women-only) not stored in private profile.",
                re.compile(r"\b(?:women[\s-]+only|female\s+only|female\s+participants\s+only|diversity\s+track\s+only|underrepresented\s+groups\s+only)\b", re.IGNORECASE),
            ),
        ]

        _neg_before_re = re.compile(
            r"(?:^|\b)(?:no|without|zero|not\s+requiring|doesn't\s+require|don't\s+require|"
            r"do\s+not\s+require|does\s+not\s+require)\s+"
            r"(?:(?:any|strict|formal|specific)\s+)?$"
        )
        _neg_before_or_re = re.compile(
            r"(?:^|\b)(?:no|without|zero|not\s+requiring|doesn't\s+require|don't\s+require|"
            r"do\s+not\s+require|does\s+not\s+require)\s+"
            r"(?:(?:any|strict|formal|specific)\s+)?(?:[a-z]+\s+){1,2}or\s+$"
        )
        _neg_after_re = re.compile(
            r"^\s*(?:cutoff\s+)?(?:is\s+|are\s+)?(?:not\s+required|not\s+needed|not\s+mandatory|"
            r"not\s+checked|optional|waived|exempt(?:ed)?)\b"
        )

        for crit_name, msg, pat in manual_rules:
            for m in pat.finditer(combined_raw):
                before_raw = combined_raw[max(0, m.start() - 45) : m.start()].lower()
                after_raw = combined_raw[m.end() : min(len(combined_raw), m.end() + 45)].lower()
                before_clause = re.split(r"[.!?;,\n]", before_raw)[-1]
                after_clause = re.split(r"[.!?;,\n]", after_raw)[0]
                if _neg_before_re.search(before_clause) or _neg_after_re.search(after_clause):
                    continue
                if _neg_before_or_re.search(before_clause) and not re.search(
                    r"(?:>=?|<=?|\b\d+(?:\.\d+)?\b|\brequired\b)",
                    after_clause,
                ):
                    continue
                record(
                    crit_name,
                    "requires_manual_verification",
                    msg,
                    matched_text=m.group(0),
                )
                break

        # -----------------------------------------------------------------
        # Final 4-State Determination & Confidence Scoring
        # -----------------------------------------------------------------
        if failed:
            final_status = EligibilityStatus.INELIGIBLE
            summary = (
                f"Ineligible: {failed[0]}"
                if len(failed) == 1
                else f"Ineligible: {len(failed)} requirements are not met."
            )
            confidence_level = EligibilityConfidenceLevel.HIGH.value
            confidence_score = 0.95
        elif manual_verification:
            final_status = EligibilityStatus.REQUIRES_MANUAL_VERIFICATION
            summary = (
                f"Requires manual verification: {manual_verification[0]}"
                if len(manual_verification) == 1
                else f"Requires manual verification: {len(manual_verification)} criteria need manual review."
            )
            confidence_level = EligibilityConfidenceLevel.LOW.value
            confidence_score = 0.35
        elif unknown:
            final_status = EligibilityStatus.UNKNOWN
            summary = (
                f"Unknown eligibility: {unknown[0]}"
                if len(unknown) == 1
                else f"Unknown eligibility: {len(unknown)} requirements need profile or event clarification."
            )
            if preference is None:
                confidence_level = EligibilityConfidenceLevel.NONE.value
                confidence_score = 0.0
            else:
                confidence_level = EligibilityConfidenceLevel.LOW.value
                confidence_score = 0.25
        else:
            final_status = EligibilityStatus.ELIGIBLE
            if passed:
                summary = "Eligible: Meets all known hackathon requirements."
                confidence_level = EligibilityConfidenceLevel.HIGH.value
                confidence_score = 0.95 if len(passed) >= 3 else 0.85
            else:
                summary = "Eligible: No disqualifying restrictions specified by the hackathon."
                confidence_level = EligibilityConfidenceLevel.MEDIUM.value
                confidence_score = 0.70

        reasons: dict[str, Any] = {
            "status": final_status.value,
            "summary": summary,
            "confidence_level": confidence_level,
            "confidence_score": confidence_score,
            "evidence": evidence,
            "passed_checks": passed,
            "failed_checks": failed,
            "unknown_checks": unknown,
            "manual_verification_checks": manual_verification,
        }
        return final_status, reasons
