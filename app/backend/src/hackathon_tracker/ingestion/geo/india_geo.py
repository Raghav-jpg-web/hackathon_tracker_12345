"""India Geo-Intelligence & Location Evidence Engine.

Provides reusable recognition of Indian cities, states, union territories, and technology hubs.
Classifies evidence strength (STRONG, MEDIUM, WEAK) to prevent false country assignments
and distinguishes INDIA_BASED, INDIA_ACCESSIBLE, and UNKNOWN events.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Dict, List, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Centralized Indian Geo Entities & Aliases
# ---------------------------------------------------------------------------

INDIAN_STATES_AND_UTS: Set[str] = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh",
    "goa", "gujarat", "haryana", "himachal pradesh", "jharkhand", "karnataka",
    "kerala", "madhya pradesh", "maharashtra", "manipur", "meghalaya", "mizoram",
    "nagaland", "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu",
    "telangana", "tripura", "uttar pradesh", "uttarakhand", "west bengal",
    "delhi", "delhi ncr", "chandigarh", "jammu and kashmir", "ladakh",
    "puducherry", "andaman and nicobar", "dadra and nagar haveli", "daman and diu",
    "lakshadweep",
}

# Canonical city name -> set of aliases/variations (lowercase)
INDIAN_CITIES_MAP: Dict[str, Set[str]] = {
    "Bengaluru": {"bengaluru", "bangalore", "whitefield", "koramangala", "electronic city", "indiranagar", "hsr layout"},
    "Delhi NCR": {"delhi", "new delhi", "delhi ncr", "gurugram", "gurgaon", "noida", "greater noida", "ghaziabad", "faridabad"},
    "Mumbai": {"mumbai", "bombay", "navi mumbai", "thane", "powai", "andheri", "bandra"},
    "Hyderabad": {"hyderabad", "secunderabad", "cyberabad", "gachibowli", "hitec city", "madhapur"},
    "Pune": {"pune", "poona", "hinjawadi", "pimpri-chinchwad", "pimpri", "chinchwad"},
    "Chennai": {"chennai", "madras", "tambaram", "velachery", "guindy"},
    "Jaipur": {"jaipur"},
    "Ahmedabad": {"ahmedabad", "gandhinagar"},
    "Kolkata": {"kolkata", "calcutta", "salt lake", "new town"},
    "Kochi": {"kochi", "cochin", "ernakulam"},
    "Thiruvananthapuram": {"thiruvananthapuram", "trivandrum"},
    "Coimbatore": {"coimbatore"},
    "Indore": {"indore"},
    "Chandigarh": {"chandigarh", "mohali", "panchkula"},
    "Lucknow": {"lucknow"},
    "Bhubaneswar": {"bhubaneswar", "bhubaneshwar"},
    "Visakhapatnam": {"visakhapatnam", "vizag"},
    "Mangaluru": {"mangaluru", "mangalore"},
    "Mysuru": {"mysuru", "mysore"},
    "Bhopal": {"bhopal"},
    "Nagpur": {"nagpur"},
    "Patna": {"patna"},
    "Vadodara": {"vadodara", "baroda"},
    "Surat": {"surat"},
    "Varanasi": {"varanasi", "banaras", "kashi"},
    "Ranchi": {"ranchi"},
    "Guwahati": {"guwahati"},
    "Dehradun": {"dehradun"},
    "Pilani": {"pilani"},
    "Roorkee": {"roorkee"},
    "Kharagpur": {"kharagpur"},
}

CITY_TO_STATE: Dict[str, str] = {
    "Bengaluru": "Karnataka",
    "Mumbai": "Maharashtra",
    "Hyderabad": "Telangana",
    "Pune": "Maharashtra",
    "Chennai": "Tamil Nadu",
    "Jaipur": "Rajasthan",
    "Ahmedabad": "Gujarat",
    "Kolkata": "West Bengal",
    "Kochi": "Kerala",
    "Thiruvananthapuram": "Kerala",
    "Coimbatore": "Tamil Nadu",
    "Indore": "Madhya Pradesh",
    "Chandigarh": "Chandigarh",
    "Lucknow": "Uttar Pradesh",
    "Bhubaneswar": "Odisha",
    "Visakhapatnam": "Andhra Pradesh",
    "Mangaluru": "Karnataka",
    "Mysuru": "Karnataka",
    "Bhopal": "Madhya Pradesh",
    "Nagpur": "Maharashtra",
    "Patna": "Bihar",
    "Vadodara": "Gujarat",
    "Surat": "Gujarat",
    "Varanasi": "Uttar Pradesh",
    "Ranchi": "Jharkhand",
    "Guwahati": "Assam",
    "Dehradun": "Uttarakhand",
    "Pilani": "Rajasthan",
    "Roorkee": "Uttarakhand",
    "Kharagpur": "West Bengal",
}

# Reverse lookup for fast matching: alias -> canonical city
ALIAS_TO_CITY: Dict[str, str] = {}
for canonical, aliases in INDIAN_CITIES_MAP.items():
    for alias in aliases:
        ALIAS_TO_CITY[alias] = canonical

_CAMPUS_LOCATIONS = (
    r"(?:Bombay|Delhi|Madras|Kanpur|Kharagpur|Roorkee|Guwahati|Hyderabad|BHU|Varanasi|"
    r"Indore|Ropar|Patna|Mandi|Gandhinagar|Dhanbad|Tirupati|Jodhpur|Bhubaneswar|"
    r"Palakkad|Bhilai|Goa|Jammu|Dharwad|Trichy|Tiruchirappalli|Surathkal|Karnataka|"
    r"Warangal|Rourkela|Calicut|Allahabad|Jaipur|Nagpur|Kurukshetra|Durgapur|Silchar|"
    r"Hamirpur|Jalandhar|Raipur|Patiala|Bangalore|Bengaluru|Lucknow|Gwalior|Jabalpur|"
    r"Kottayam|Pune|Vadodara|Surat|Kota|Sri\s+City)"
)

# Prominent Indian university & venue indicators (hardened against "IIT alumni", "NIT students", etc.)
INDIAN_VENUE_PATTERNS = [
    rf"\bIIT\s+{_CAMPUS_LOCATIONS}\b(?!\s+(?:alumni|students?|graduates?|network|chapter|community)\b)",
    rf"\bNIT\s+{_CAMPUS_LOCATIONS}\b(?!\s+(?:alumni|students?|graduates?|network|chapter|community)\b)",
    rf"\bIIIT\s+{_CAMPUS_LOCATIONS}\b(?!\s+(?:alumni|students?|graduates?|network|chapter|community)\b)",
    r"\bBITS\s+Pilani\b(?!\s+(?:alumni|students?|graduates?|network)\b)",
    r"\bBITS\s+Goa\b(?!\s+(?:alumni|students?|graduates?|network)\b)",
    r"\bBITS\s+Hyderabad\b(?!\s+(?:alumni|students?|graduates?|network)\b)",
    r"\bIISc\s+(?:Bangalore|Bengaluru)\b(?!\s+(?:alumni|students?|graduates?)\b)",
    r"\bDTU\s+(?:Delhi|campus)\b",
    r"\bNSUT\s+(?:Delhi|campus)\b",
    r"\bVIT\s+Vellore\b",
    r"\bSRM\s+University\b",
    r"\bManipal\s+Institute\s+of\s+Technology\b",
    r"\bAmity\s+University\s+Noida\b",
]

_GLOBAL_COUNTRY_TOKENS = {
    "online", "virtual", "remote", "global", "worldwide", "anywhere",
    "international", "all", "n/a", "na", "unknown",
}

_NON_VENUE_CONTEXT_RE = re.compile(
    r"(?:\b(?:organized|organised|hosted|sponsored|presented|powered|conducted|led|curated|partnered)\s+"
    r"(?:by|with|in\s+association\s+with)\s+[^.;\n]+|"
    r"\b(?:mentors?|judges?|speakers?|panelists?|alumni|students?|participants?|graduates?|volunteers?)\s+"
    r"(?:from|of|at)\s+[^.;,\n]+|"
    r"\bopen\s+to\s+[^.;\n]+)",
    re.IGNORECASE,
)

_FOREIGN_ONLY_RESIDENCY_RE = re.compile(
    r"(?:\b(?:u\.?s\.?|united\s+states|american|u\.?k\.?|british|e\.?u\.?|european|"
    r"canadian|australian|singapore(?:an)?|german|japanese)\s+"
    r"(?:residents?|citizens?|students?|nationals?)\s+only\b"
    r"|\bonly\s+(?:open\s+to\s+)?(?:u\.?s\.?|united\s+states|e\.?u\.?|european|u\.?k\.?|"
    r"canadian|australian|singapore)\s+(?:residents?|citizens?|students?|nationals?)\b"
    r"|\b(?:not\s+open\s+to|excludes?|excluding)\s+(?:india|indian)\b)",
    re.IGNORECASE,
)


@dataclass
class IndiaGeoResult:
    """Structured evaluation of India relevance and geographical evidence."""

    is_india_based: bool
    is_india_accessible: bool
    relevance_category: str  # "INDIA_BASED", "INDIA_ACCESSIBLE", "UNKNOWN"
    detected_country: Optional[str] = None
    detected_city: Optional[str] = None
    detected_state: Optional[str] = None
    confidence: str = "NONE"  # "STRONG", "MEDIUM", "WEAK", "NONE"
    confidence_score: float = 0.0  # 0.0 to 1.0
    evidence_strength: str = "NONE"  # "STRONG", "MEDIUM", "WEAK", "NONE"
    evidence_text: Optional[str] = None
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class IndiaGeoClassifier:
    """Classifies geographic relevance using evidence-strength tiers."""

    @classmethod
    def _find_city(cls, text: str) -> Optional[Tuple[str, str]]:
        """Finds recognized Indian city alias. Returns (canonical_city, matched_text)."""
        if not text:
            return None
        lower = f" {text.lower()} "
        for alias in sorted(ALIAS_TO_CITY.keys(), key=lambda a: len(a), reverse=True):
            pattern = rf"\b{re.escape(alias)}\b"
            match = re.search(pattern, lower)
            if match:
                return ALIAS_TO_CITY[alias], match.group(0).strip()
        return None

    @classmethod
    def _find_state(cls, text: str) -> Optional[str]:
        """Finds recognized Indian state/UT. Returns canonical state name."""
        if not text:
            return None
        lower = f" {text.lower()} "
        for state in sorted(INDIAN_STATES_AND_UTS, key=lambda s: len(s), reverse=True):
            pattern = rf"\b{re.escape(state)}\b"
            if re.search(pattern, lower):
                return state.title()
        return None

    @classmethod
    def _strip_non_venue_mentions(cls, text: str) -> str:
        """Removes organizer/sponsor/mentor/alumni/open-to clauses before venue detection."""
        if not text:
            return ""
        cleaned = _NON_VENUE_CONTEXT_RE.sub(" ", text)
        return re.sub(r"\s+", " ", cleaned).strip()

    @classmethod
    def _is_strictly_online(cls, mode_str: Optional[str]) -> bool:
        if not mode_str:
            return False
        m = mode_str.strip().lower()
        if any(tok in m for tok in ("hybrid", "offline", "in-person", "in person", "onsite")):
            return False
        return any(tok in m for tok in ("online", "virtual", "remote"))

    @classmethod
    def extract_entities(cls, text: str) -> Tuple[Optional[str], Set[str]]:
        """Extracts canonical city and set of detected Indian states from freeform text."""
        if not text:
            return None, set()
        city_res = cls._find_city(text)
        canonical_city = city_res[0] if city_res else None

        detected_states = set()
        lower = f" {text.lower()} "
        for state in INDIAN_STATES_AND_UTS:
            if re.search(rf"\b{re.escape(state)}\b", lower):
                detected_states.add(state)

        return canonical_city, detected_states

    @classmethod
    def classify(
        cls,
        country_str: Optional[str] = None,
        city_str: Optional[str] = None,
        location_str: Optional[str] = None,
        description: Optional[str] = None,
        organizer: Optional[str] = None,
        eligibility_text: Optional[str] = None,
        themes: Optional[List[str]] = None,
        mode_str: Optional[str] = None,
        **kwargs,
    ) -> IndiaGeoResult:
        """Evaluates geographical evidence and returns a structured IndiaGeoResult.

        Evidence rules:
        - Explicit non-India country in structured metadata blocks false INDIA_BASED promotion.
        - STRONG: Structured location explicitly contains India / IN, or city + supporting location info.
        - MEDIUM: Event location field has recognized Indian city/state, or physical venue in title/desc.
        - WEAK: Indian city mentioned only in organizer, sponsor, alumni, mentor, or participant copy.
        """
        structured_country = country_str or kwargs.get("structured_country")
        structured_city = city_str or kwargs.get("structured_city")
        structured_location = location_str or kwargs.get("structured_location")
        event_title = kwargs.get("title") or kwargs.get("event_title")
        event_description = description or kwargs.get("event_description")
        participation_mode = mode_str or kwargs.get("participation_mode")

        strictly_online = cls._is_strictly_online(participation_mode)
        explicit_non_india_country = False

        # 0 & 1. Evaluate Structured Country (STRONG Evidence + Non-India Guard)
        if structured_country and structured_country.strip():
            c_norm = structured_country.strip().lower()
            if c_norm in {"india", "in", "ind", "bharat"}:
                city_match = cls._find_city(structured_city or structured_location or "")
                detected_city = city_match[0] if city_match else (structured_city or None)
                state_match = cls._find_state(structured_location or "") or (
                    CITY_TO_STATE.get(detected_city) if detected_city else None
                )
                return IndiaGeoResult(
                    is_india_based=True,
                    is_india_accessible=True,
                    relevance_category="INDIA_BASED",
                    detected_country="India",
                    detected_city=detected_city,
                    detected_state=state_match,
                    confidence="STRONG",
                    confidence_score=1.0,
                    evidence_strength="STRONG",
                    evidence_text=f"Structured country: '{structured_country}'",
                    reason="Event explicitly provides India in structured location metadata.",
                )

            state_in_country = cls._find_state(structured_country)
            city_in_country = cls._find_city(structured_country)
            if state_in_country or city_in_country:
                city_match = cls._find_city(structured_city or structured_location or "") or city_in_country
                detected_city = city_match[0] if city_match else None
                detected_state = state_in_country or (
                    CITY_TO_STATE.get(detected_city) if detected_city else None
                )
                return IndiaGeoResult(
                    is_india_based=True,
                    is_india_accessible=True,
                    relevance_category="INDIA_BASED",
                    detected_country="India",
                    detected_city=detected_city,
                    detected_state=detected_state,
                    confidence="STRONG",
                    confidence_score=1.0,
                    evidence_strength="STRONG",
                    evidence_text=f"Structured country specifies Indian entity: '{structured_country}'",
                    reason="Event country field specifies an Indian state or city.",
                )

            if c_norm not in _GLOBAL_COUNTRY_TOKENS:
                explicit_non_india_country = True

        # 2. Evaluate Structured Location String (only if not explicitly non-India country)
        raw_loc_str = " ".join(filter(None, [structured_location, structured_city]))
        loc_str = cls._strip_non_venue_mentions(raw_loc_str)
        if loc_str and not explicit_non_india_country and not cls._is_strictly_online(loc_str):
            city_match = cls._find_city(loc_str)
            state_match = cls._find_state(loc_str)
            has_india_word = bool(re.search(r"\bindia\b", loc_str.lower()))

            if city_match and (has_india_word or state_match):
                detected_city = city_match[0]
                detected_state = state_match or CITY_TO_STATE.get(detected_city)
                return IndiaGeoResult(
                    is_india_based=True,
                    is_india_accessible=True,
                    relevance_category="INDIA_BASED",
                    detected_country="India",
                    detected_city=detected_city,
                    detected_state=detected_state,
                    confidence="STRONG",
                    confidence_score=0.95,
                    evidence_strength="STRONG",
                    evidence_text=f"Structured location: '{raw_loc_str}'",
                    reason="Event location contains recognized Indian city with supporting state/country evidence.",
                )
            elif city_match or state_match:
                detected_city = city_match[0] if city_match else None
                detected_state = state_match or (
                    CITY_TO_STATE.get(detected_city) if detected_city else None
                )
                return IndiaGeoResult(
                    is_india_based=True,
                    is_india_accessible=True,
                    relevance_category="INDIA_BASED",
                    detected_country="India",
                    detected_city=detected_city,
                    detected_state=detected_state,
                    confidence="MEDIUM",
                    confidence_score=0.85,
                    evidence_strength="MEDIUM",
                    evidence_text=f"Structured location: '{raw_loc_str}'",
                    reason="Event location specifies recognized Indian technology hub or state.",
                )

        # 3. Evaluate Physical Venue Mentions in Title or Description
        # Strictly online/virtual/remote events and explicit non-India countries MUST NOT become INDIA_BASED from prose
        if not explicit_non_india_country and not strictly_online:
            raw_sample = f"{event_title or ''} {(event_description or '')[:500]}"
            sanitized_sample = cls._strip_non_venue_mentions(raw_sample)

            for v_pat in INDIAN_VENUE_PATTERNS:
                v_match = re.search(v_pat, sanitized_sample, re.IGNORECASE)
                if v_match:
                    venue_text = v_match.group(0)
                    city_match = cls._find_city(venue_text) or cls._find_city(sanitized_sample)
                    detected_city = city_match[0] if city_match else None
                    detected_state = cls._find_state(sanitized_sample) or (
                        CITY_TO_STATE.get(detected_city) if detected_city else None
                    )
                    return IndiaGeoResult(
                        is_india_based=True,
                        is_india_accessible=True,
                        relevance_category="INDIA_BASED",
                        detected_country="India",
                        detected_city=detected_city,
                        detected_state=detected_state,
                        confidence="MEDIUM",
                        confidence_score=0.80,
                        evidence_strength="MEDIUM",
                        evidence_text=f"Venue mention: '{venue_text}'",
                        reason="Event title/description explicitly identifies an Indian institutional venue.",
                    )

            venue_line_match = re.search(
                r"(?:venue|location|place)\s*:\s*([^\n\.,]+)",
                sanitized_sample,
                re.IGNORECASE,
            )
            if venue_line_match:
                candidate_venue = venue_line_match.group(1).strip()
                if not cls._is_strictly_online(candidate_venue):
                    city_match = cls._find_city(candidate_venue)
                    state_match = cls._find_state(candidate_venue)
                    if city_match or state_match:
                        detected_city = city_match[0] if city_match else None
                        detected_state = state_match or (
                            CITY_TO_STATE.get(detected_city) if detected_city else None
                        )
                        return IndiaGeoResult(
                            is_india_based=True,
                            is_india_accessible=True,
                            relevance_category="INDIA_BASED",
                            detected_country="India",
                            detected_city=detected_city,
                            detected_state=detected_state,
                            confidence="MEDIUM",
                            confidence_score=0.75,
                            evidence_strength="MEDIUM",
                            evidence_text=f"Venue context: '{candidate_venue}'",
                            reason="Event explicitly identifies recognized Indian city or state as venue.",
                        )

        # 4. Evaluate Accessibility & Weak Evidence (Never assign country = India here!)
        is_accessible = False
        relevance_category = "UNKNOWN"
        reason = "No authoritative evidence of Indian physical hosting."

        elig_corpus = f"{eligibility_text or ''} {(event_description or '')[:500]}"
        foreign_only = bool(_FOREIGN_ONLY_RESIDENCY_RE.search(elig_corpus))

        mode_lower = (participation_mode or "").lower()
        loc_lower = (raw_loc_str or "").lower()
        is_online_like = (
            "online" in mode_lower
            or "virtual" in mode_lower
            or "remote" in mode_lower
            or loc_lower in _GLOBAL_COUNTRY_TOKENS
        )

        if foreign_only:
            is_accessible = False
            relevance_category = "UNKNOWN"
            reason = "Eligibility restricts participation to non-India residents/citizens."
        elif is_online_like:
            is_accessible = True
            relevance_category = "INDIA_ACCESSIBLE"
            reason = "Online / remote participation accessible to Indian developers."
        elif eligibility_text and re.search(r"\b(?:india|worldwide|global|open to all)\b", eligibility_text.lower()):
            is_accessible = True
            relevance_category = "INDIA_ACCESSIBLE"
            reason = "Eligibility explicitly includes Indian / global participants."

        weak_city = cls._find_city(organizer or "") or cls._find_city(event_description or "")
        evidence_strength = "WEAK" if weak_city else "NONE"
        evidence_text = f"Mention in organizer/content: '{weak_city[1]}'" if weak_city else None

        return IndiaGeoResult(
            is_india_based=False,
            is_india_accessible=is_accessible,
            relevance_category=relevance_category,
            detected_country=None,
            detected_city=None,
            detected_state=None,
            confidence=evidence_strength,
            confidence_score=0.2 if is_accessible else 0.0,
            evidence_strength=evidence_strength,
            evidence_text=evidence_text,
            reason=reason,
        )


# Export alias for compatibility
IndianGeoClassifier = IndiaGeoClassifier

__all__ = [
    "CITY_TO_STATE",
    "INDIAN_CITIES_MAP",
    "INDIAN_STATES_AND_UTS",
    "IndiaGeoClassifier",
    "IndiaGeoResult",
    "IndianGeoClassifier",
]
