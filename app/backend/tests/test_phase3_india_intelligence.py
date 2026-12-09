"""Comprehensive test suite for Phase 3: India Geo-Intelligence, INR Normalization & IST Timezone Precision."""

from datetime import datetime, timezone
from decimal import Decimal
import pytest

from hackathon_tracker.ingestion.currency.prize_parser import (
    DEFAULT_INR_PER_USD,
    IndianPrizeParser,
    PrizeParseResult,
)
from hackathon_tracker.ingestion.geo.india_geo import (
    IndiaGeoResult,
    IndianGeoClassifier,
)
from hackathon_tracker.ingestion.models import ExtractedHackathon
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer
from hackathon_tracker.ingestion.timezones.ist_timezone import (
    IANA_KOLKATA,
    ISTTimezoneEngine,
    normalize_deadline_ist,
)


# ===========================================================================
# MODULE 1 TESTS: INDIA GEO-INTELLIGENCE ENGINE
# ===========================================================================

class TestIndiaGeoIntelligence:
    """Tests for Indian city, state, alias recognition, and tiered evidence classification."""

    def test_canonical_city_recognition(self):
        """Recognizes major Indian tech hubs and resolves aliases."""
        test_cases = [
            ("Bengaluru", "Bengaluru"),
            ("Bangalore", "Bengaluru"),
            ("koramangala", "Bengaluru"),
            ("New Delhi", "Delhi NCR"),
            ("Gurugram", "Delhi NCR"),
            ("Gurgaon", "Delhi NCR"),
            ("Noida", "Delhi NCR"),
            ("Mumbai", "Mumbai"),
            ("Bombay", "Mumbai"),
            ("Hyderabad", "Hyderabad"),
            ("Cyberabad", "Hyderabad"),
            ("Pune", "Pune"),
            ("Chennai", "Chennai"),
            ("Madras", "Chennai"),
            ("Jaipur", "Jaipur"),
            ("Ahmedabad", "Ahmedabad"),
            ("Kolkata", "Kolkata"),
            ("Kochi", "Kochi"),
            ("Thiruvananthapuram", "Thiruvananthapuram"),
            ("Bhubaneswar", "Bhubaneswar"),
            ("Visakhapatnam", "Visakhapatnam"),
            ("Vizag", "Visakhapatnam"),
        ]
        for input_text, expected_city in test_cases:
            city, _ = IndianGeoClassifier.extract_entities(input_text)
            assert city == expected_city, f"Failed resolving '{input_text}' to '{expected_city}'"

    def test_state_and_ut_recognition(self):
        """Recognizes Indian states and union territories."""
        states = ["Karnataka", "Maharashtra", "Tamil Nadu", "Telangana", "Kerala", "Uttar Pradesh", "Delhi", "Punjab"]
        for st in states:
            _, detected_states = IndianGeoClassifier.extract_entities(st)
            assert st.lower() in detected_states, f"Failed recognizing state '{st}'"

    def test_strong_evidence_classification(self):
        """Structured country/city fields classify as STRONG confidence."""
        res = IndianGeoClassifier.classify(
            country_str="India",
            city_str="Bengaluru",
        )
        assert res.is_india_based is True
        assert res.confidence == "STRONG"
        assert res.relevance_category == "INDIA_BASED"
        assert res.detected_country == "India"
        assert res.detected_city == "Bengaluru"

    def test_medium_evidence_physical_venue(self):
        """Physical venue in India description/location yields MEDIUM confidence."""
        res = IndianGeoClassifier.classify(
            location_str="Auditorium, IIT Bombay Campus, Powai",
        )
        assert res.is_india_based is True
        assert res.confidence == "MEDIUM"
        assert res.relevance_category == "INDIA_BASED"
        assert res.detected_city == "Mumbai"

    def test_weak_evidence_does_not_override_country(self):
        """Sponsor or organizer mentions from India without local venue classify as WEAK."""
        res = IndianGeoClassifier.classify(
            country_str="United States",
            city_str="San Francisco",
            description="Sponsored by Infosys Bangalore branch for global developers.",
        )
        # Should NOT classify as India-based because structured country is US
        assert res.is_india_based is False
        assert res.confidence in ("WEAK", "NONE")

    def test_india_accessible_distinction(self):
        """Global online events accessible to Indian participants are INDIA_ACCESSIBLE."""
        res = IndianGeoClassifier.classify(
            country_str=None,
            city_str=None,
            description="Global virtual hackathon open to students worldwide including India.",
            eligibility_text="Open to all developers globally, prizes can be remitted to India.",
        )
        assert res.relevance_category == "INDIA_ACCESSIBLE"
        assert res.is_india_based is False  # Accessible, but not strictly India-based physical/exclusive


# ===========================================================================
# MODULE 2 TESTS: INR & INDIAN NUMBERING PRIZE PARSER
# ===========================================================================

class TestIndianPrizeParser:
    """Tests for ₹, INR, Rs., Lakhs, Crores, and false prize rejection."""

    def test_inr_symbol_and_formatting(self):
        """Parses ₹50,000, Rs. 50,000, and INR 50000 correctly."""
        inputs = ["₹50,000", "Rs. 50,000", "INR 50000", "₹ 50,000 cash prize"]
        for prize_str in inputs:
            res = IndianPrizeParser.parse(prize_str)
            assert res is not None, f"Failed parsing '{prize_str}'"
            assert res.currency == "INR"
            assert res.original_amount == Decimal("50000")
            assert res.amount_inr == Decimal("50000")
            expected_usd = float(Decimal("50000") / DEFAULT_INR_PER_USD)
            assert abs(res.estimated_usd - expected_usd) < 0.1

    def test_lakhs_parsing(self):
        """Parses Indian numbering in Lakhs (1 Lakh = 100,000)."""
        test_cases = [
            ("1 Lakh", Decimal("100000")),
            ("₹1.5 Lakhs", Decimal("150000")),
            ("INR 2.5 Lakh", Decimal("250000")),
            ("₹ 5 Lakhs Prize Pool", Decimal("500000")),
        ]
        for prize_str, expected_inr in test_cases:
            res = IndianPrizeParser.parse(prize_str)
            assert res is not None, f"Failed parsing '{prize_str}'"
            assert res.currency == "INR"
            assert res.amount_inr == expected_inr

    def test_crores_parsing(self):
        """Parses Indian numbering in Crores (1 Crore = 10,000,000)."""
        test_cases = [
            ("₹1 Crore", Decimal("10000000")),
            ("1.25 Crores", Decimal("12500000")),
            ("INR 2 Crore Pool", Decimal("20000000")),
        ]
        for prize_str, expected_inr in test_cases:
            res = IndianPrizeParser.parse(prize_str)
            assert res is not None, f"Failed parsing '{prize_str}'"
            assert res.currency == "INR"
            assert res.amount_inr == expected_inr

    def test_indian_comma_grouping(self):
        """Parses Indian comma grouping format (e.g. 1,50,000 and 10,00,000)."""
        res_lakh = IndianPrizeParser.parse("₹1,50,000")
        assert res_lakh is not None
        assert res_lakh.amount_inr == Decimal("150000")

        res_ten_lakh = IndianPrizeParser.parse("INR 10,00,000")
        assert res_ten_lakh is not None
        assert res_ten_lakh.amount_inr == Decimal("1000000")

    def test_usd_and_global_parsing(self):
        """Maintains accurate parsing for global USD and K notation."""
        res_usd = IndianPrizeParser.parse("$50,000")
        assert res_usd is not None
        assert res_usd.currency == "USD"
        assert res_usd.original_amount == Decimal("50000")
        assert res_usd.estimated_usd == 50000.0

        res_k = IndianPrizeParser.parse("$25k")
        assert res_k is not None
        assert res_k.estimated_usd == 25000.0

    def test_false_prize_rejection(self):
        """Rejects registration fees, participant numbers, and countdown days."""
        false_inputs = [
            "Registration fee: ₹500",
            "Entry fee: 1000 INR",
            "500 participants registered",
            "1,000 hackers attending",
            "3 days remaining to register",
            "24 hours left",
        ]
        for false_text in false_inputs:
            res = IndianPrizeParser.parse(false_text)
            assert res is None, f"Expected rejection for '{false_text}', but got {res}"


# ===========================================================================
# MODULE 3 TESTS: IST TIMEZONE PRECISION ENGINE
# ===========================================================================

class TestISTTimezonePrecision:
    """Tests for IANA Asia/Kolkata normalization and notification safety fallbacks."""

    def test_explicit_ist_normalization(self):
        """Converts explicit IST strings to verified UTC instants (+05:30 -> UTC)."""
        date_str = "2026-12-15 17:30 IST"
        res = normalize_deadline_ist(date_str)
        assert res.is_timezone_known is True
        assert res.source_timezone == IANA_KOLKATA
        assert res.normalization_method == "EXPLICIT_IST"
        # 17:30 IST is 12:00 UTC
        assert res.utc_datetime == datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    def test_explicit_offset_normalization(self):
        """Converts explicit +05:30 ISO strings to UTC."""
        date_str = "2026-12-15T17:30:00+05:30"
        res = normalize_deadline_ist(date_str)
        assert res.is_timezone_known is True
        assert res.normalization_method == "EXPLICIT_IST"
        assert res.utc_datetime == datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    def test_platform_guaranteed_ist(self):
        """Applies Asia/Kolkata when platform contract guarantees IST."""
        date_str = "2026-12-15 17:30"
        res = normalize_deadline_ist(
            date_str,
            is_india_verified=True,
            source_platform_guarantees_ist=True,
        )
        assert res.is_timezone_known is True
        assert res.source_timezone == IANA_KOLKATA
        assert res.normalization_method == "IANA_CONVERSION"
        assert res.utc_datetime == datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    def test_unknown_timezone_notification_safety(self):
        """Ensures Indian events with unstated timezones do NOT fabricate UTC instants."""
        date_str = "2026-12-15 17:30"
        # India verified, but platform DOES NOT guarantee timezone
        res = normalize_deadline_ist(
            date_str,
            default_tz=None,
            is_india_verified=True,
            source_platform_guarantees_ist=False,
        )
        # MUST return is_timezone_known=False and utc_datetime=None for reminder safety
        assert res.is_timezone_known is False
        assert res.utc_datetime is None
        assert res.normalization_method == "UNKNOWN_FALLBACK"
        assert res.original_date_str == "2026-12-15 17:30"


# ===========================================================================
# MODULE 4 & 5 TESTS: END-TO-END NORMALIZATION & CONTRACT INTEGRITY
# ===========================================================================

class TestNormalizerIntegration:
    """Verifies that Normalizer unifies geo, currency, and timezone metadata."""

    def test_end_to_end_indian_hackathon(self):
        """Normalizes an Indian hackathon with INR prize, IST deadline, and canonical city."""
        raw_item = ExtractedHackathon(
            source_name="devfolio",
            source_url="https://devfolio.co/hackathons/bengaluru-ai-2026",
            external_id="bengaluru-ai-2026",
            title="Bengaluru AI Summit Hackathon",
            description="Join us at the KTPO convention center in Whitefield for India's biggest AI hackathon.",
            organizer="AI India Collective",
            city_str="Bangalore",
            country_str="IN",
            mode_str="in-person",
            prize_pool_str="₹5 Lakhs",
            prize_description="Top team wins cash and incubation support.",
            registration_deadline_str="2026-12-01 23:59:00+05:30",
            start_date_str="2026-12-05 09:00:00+05:30",
            end_date_str="2026-12-06 18:00:00+05:30",
            source_timezone="Asia/Kolkata",
            themes=["AI", "Open Source"],
            technologies=["Python", "PyTorch"],
        )

        normalizer = Normalizer()
        normalized = normalizer.normalize(raw_item)

        # 1. Geo canonicalization
        assert normalized.country == "India"
        assert normalized.location == "Bengaluru, India"

        # 2. INR prize normalization with USD conversion
        assert normalized.prize_description == "Top team wins cash and incubation support."
        expected_usd = float(Decimal("500000") / DEFAULT_INR_PER_USD)
        assert abs(normalized.prize_value_usd - expected_usd) < 0.1

        # 3. IST Timezone precision
        assert normalized.is_timezone_known is True
        assert normalized.registration_deadline == datetime(2026, 12, 1, 18, 29, 0, tzinfo=timezone.utc)

        # 4. Provenance retention in raw_data
        assert "india_geo" in normalized.raw_data
        assert normalized.raw_data["india_geo"]["is_india_based"] is True
        assert normalized.raw_data["india_geo"]["confidence"] == "STRONG"

        assert "prize_metadata" in normalized.raw_data
        assert normalized.raw_data["prize_metadata"]["currency"] == "INR"
        assert normalized.raw_data["prize_metadata"]["amount_inr"] == "500000"

        assert "original_dates" in normalized.raw_data
        assert normalized.raw_data["original_dates"]["registration_deadline_method"] == "EXPLICIT_IST"

    def test_backward_compatibility_global_hackathon(self):
        """Preserves legacy behavior for global USD hackathons."""
        raw_item = ExtractedHackathon(
            source_name="devpost",
            source_url="https://devpost.com/hackathons/global-cloud-hack",
            external_id="global-cloud-hack",
            title="Global Cloud Hackathon",
            description="Worldwide online event for building scalable cloud applications.",
            organizer="Cloud Foundation",
            city_str=None,
            country_str=None,
            mode_str="online",
            prize_pool_str="$25,000",
            registration_deadline_str="2026-12-20T23:59:00Z",
            start_date_str="2026-12-21T00:00:00Z",
            end_date_str="2026-12-23T23:59:00Z",
            source_timezone="UTC",
        )

        normalizer = Normalizer()
        normalized = normalizer.normalize(raw_item)

        assert normalized.country is None
        assert normalized.prize_value_usd == 25000.0
        assert normalized.is_timezone_known is True
        assert normalized.registration_deadline == datetime(2026, 12, 20, 23, 59, 0, tzinfo=timezone.utc)
