"""Indian & Global Prize Parser with INR / Lakhs / Crores & Fee Separation support.

Uses Python Decimal arithmetic to accurately parse Indian numbering formats
(Lakhs, Crores, Indian comma grouping) and compute estimated USD equivalents
for global sorting while preserving original currency strings and values.

Invariants:
- `amount_inr` is populated ONLY when the source currency is INR (never mixed with USD/EUR/GBP estimates).
- Registration/entry/ticket fees are separated into `registration_fee` and NEVER leak into prizes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Optional

# Conservative documented baseline rate for Indian Rupee to USD conversion
# Benchmark date: November 2026. Rate: 1 USD ~ 85.0 INR.
DEFAULT_INR_PER_USD = Decimal("85.0")
CONVERSION_DATE = "2026-11-30"

LAKH_MULTIPLIER = Decimal("100000")
CRORE_MULTIPLIER = Decimal("10000000")

# Anti-patterns: False prize indicators that must be excluded
FALSE_PRIZE_PATTERNS = [
    r"\bregistration\s*(?:fee|cost|charge)\b",
    r"\bentry\s*fee\b",
    r"\bparticipation\s*(?:fee|cost|charge)\b",
    r"\bticket\s*price\b",
    r"\bparticipants?\b",
    r"\bhackers?\b",
    r"\bteams?\b",
    r"\bdays?\s*(?:left|remaining)\b",
    r"\bhours?\s*(?:left|remaining)\b",
]

_PAID_FEE_CLAUSE_RE = re.compile(
    r"(?:registration|entry|participation|ticket)\s*(?:fee|cost|charge|price)\s*"
    r"(?:of|is|:|-)?\s*(₹|Rs\.?|INR|\$|USD|€|EUR|£|GBP)?\s*(\d[\d,]*(?:\.\d+)?)\s*"
    r"(INR|USD|EUR|GBP|Rs\.?)?(?:\s*(?:per\s+(?:team|person|participant|member)|only))?",
    re.IGNORECASE,
)

_FREE_FEE_CLAUSE_RE = re.compile(
    r"(?:(?:registration|entry|participation)\s*(?:fee|cost|charge|price)?\s*(?:is|:|-)?\s*\bfree\b"
    r"|\bfree\s+(?:entry|registration|participation)\b"
    r"|\bno\s+(?:registration|entry|participation)\s+fee\b)",
    re.IGNORECASE,
)

_FALSE_COUNT_CLAUSE_RE = re.compile(
    r"\b\d[\d,]*\s+(?:participants?|hackers?|teams?|days?\s*(?:left|remaining)|hours?\s*(?:left|remaining))\b",
    re.IGNORECASE,
)

_NO_PRIZE_RE = re.compile(
    r"\b(?:no\s+(?:cash\s+)?prizes?|without\s+(?:any\s+)?prizes?|prizes?\s*:\s*none)\b",
    re.IGNORECASE,
)

PRIZE_AFFIRMATIVE_TERMS = [
    "prize", "prizes", "cash", "pool", "bounty", "bounties", "award", "awards",
    "win", "winner", "rewards", "grants", "funding", "total", "purse",
]

_NON_CASH_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Cloud credits", re.compile(r"\b(?:aws|gcp|azure|cloud|api|openai)\s+credits?\b|\bcredits?\s+worth\b", re.IGNORECASE)),
    ("Swag & merchandise", re.compile(r"\b(?:swag|swags|t-?shirts?|hoodies?|stickers?|goodies|merch(?:andise)?)\b", re.IGNORECASE)),
    ("Certificates", re.compile(r"\bcertificates?\b", re.IGNORECASE)),
    ("Vouchers & gift cards", re.compile(r"\b(?:vouchers?|gift\s*cards?|coupons?)\b", re.IGNORECASE)),
    ("Mentorship & incubation", re.compile(r"\b(?:mentorship|incubation|accelerator)\b", re.IGNORECASE)),
    ("Software licenses & subscriptions", re.compile(r"\b(?:licenses?|subscriptions?|pro\s+access|domains?)\b", re.IGNORECASE)),
]

_SCHOLARSHIP_INTERNSHIP_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Internship", re.compile(r"\binternships?\b", re.IGNORECASE)),
    ("Pre-Placement Offer (PPO)", re.compile(r"\b(?:ppo|pre[\s-]?placement\s+(?:offer|interview)|ppi)\b", re.IGNORECASE)),
    ("Scholarship / Fellowship", re.compile(r"\b(?:scholarships?|fellowships?)\b", re.IGNORECASE)),
    ("Job / Hiring Opportunity", re.compile(r"\b(?:job\s+offers?|hiring\s+opportunities?|full[\s-]?time\s+roles?)\b", re.IGNORECASE)),
]


def _detect_currency_symbol(sym: Optional[str]) -> Optional[str]:
    if not sym:
        return None
    s = sym.strip().upper().rstrip(".")
    if s in {"₹", "RS", "INR"}:
        return "INR"
    if s in {"$", "USD"}:
        return "USD"
    if s in {"€", "EUR"}:
        return "EUR"
    if s in {"£", "GBP"}:
        return "GBP"
    return None


@dataclass
class PrizeParseResult:
    """Structured monetary parse outcome preserving provenance and precision."""

    raw_text: str
    currency: str  # "INR", "USD", "EUR", "GBP", "UNKNOWN"
    original_amount: Optional[Decimal]
    amount_inr: Optional[Decimal]
    estimated_usd: Optional[float]  # Float representation for DB/API sorting compatibility
    exchange_rate_used: Optional[float]
    exchange_rate_date: Optional[str]
    is_estimated: bool
    is_valid_prize: bool
    prize_breakdown: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.original_amount is not None:
            d["original_amount"] = str(self.original_amount)
        if self.amount_inr is not None:
            d["amount_inr"] = str(self.amount_inr)
        return d


class IndianPrizeParser:
    """Parser supporting INR numbering formats (Lakhs, Crores), global currencies, and fee separation."""

    @classmethod
    def _is_false_prize(cls, text: str) -> bool:
        """Checks if text refers to non-prize numbers (fees, participant count, etc.)."""
        lower = text.lower()
        for pat in FALSE_PRIZE_PATTERNS:
            if re.search(pat, lower):
                return True
        return False

    @classmethod
    def _has_prize_context(cls, text: str) -> bool:
        """Determines if the text contains explicit prize indicator words or symbols."""
        lower = text.lower()
        if any(sym in text for sym in ["₹", "$", "€", "£", "Rs", "INR", "USD", "EUR", "GBP"]):
            return True
        return any(term in lower for term in PRIZE_AFFIRMATIVE_TERMS)

    @classmethod
    def extract_registration_fee(cls, text: Optional[str]) -> tuple[Optional[dict[str, Any]], str]:
        """Extracts registration/entry fee details and returns (fee_dict, text_without_fee_clauses)."""
        if not text or not str(text).strip():
            return None, ""

        working = str(text).strip()
        fee_info: Optional[dict[str, Any]] = None

        paid_match = _PAID_FEE_CLAUSE_RE.search(working)
        if paid_match:
            prefix_sym = paid_match.group(1)
            num_raw = paid_match.group(2).replace(",", "")
            suffix_sym = paid_match.group(3)
            currency = _detect_currency_symbol(prefix_sym) or _detect_currency_symbol(suffix_sym)
            try:
                amount = float(Decimal(num_raw))
            except (InvalidOperation, ValueError):
                amount = None
            fee_info = {
                "is_free": amount == 0.0 if amount is not None else None,
                "amount": amount,
                "currency": currency,
                "raw_text": paid_match.group(0).strip(),
            }
            working = _PAID_FEE_CLAUSE_RE.sub(" ", working)
        else:
            free_match = _FREE_FEE_CLAUSE_RE.search(working)
            if free_match:
                fee_info = {
                    "is_free": True,
                    "amount": 0.0,
                    "currency": None,
                    "raw_text": free_match.group(0).strip(),
                }
                working = _FREE_FEE_CLAUSE_RE.sub(" ", working)

        # Strip non-prize numeric anti-patterns like "500 participants", "2 days left"
        working = _FALSE_COUNT_CLAUSE_RE.sub(" ", working)
        # Clean dangling punctuation left after stripping
        working = re.sub(r"^[\s,.;:|\-]+|[\s,.;:|\-]+$", "", re.sub(r"\s+", " ", working)).strip()
        return fee_info, working

    @classmethod
    def _parse_monetary_segment(
        cls,
        clean_text: str,
        raw_text_for_record: str,
        inr_per_usd_rate: Decimal = DEFAULT_INR_PER_USD,
    ) -> Optional[PrizeParseResult]:
        """Parses a fee-stripped text segment into a PrizeParseResult (INR-only amount_inr)."""
        if not clean_text:
            return None

        # 1. Indian Crores (e.g. "₹1.5 Crores", "2 Crore", "10 Cr")
        crore_match = re.search(
            r"(?:₹|Rs\.?|INR)?\s*(\d+(?:\.\d+)?)\s*(?:crores?|cr)\b",
            clean_text,
            re.IGNORECASE,
        )
        if crore_match:
            try:
                num = Decimal(crore_match.group(1))
                if num > 0:
                    inr_amount = num * CRORE_MULTIPLIER
                    usd_est = float(inr_amount / inr_per_usd_rate)
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="INR",
                        original_amount=inr_amount,
                        amount_inr=inr_amount,
                        estimated_usd=usd_est,
                        exchange_rate_used=float(inr_per_usd_rate),
                        exchange_rate_date=CONVERSION_DATE,
                        is_estimated=True,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        # 2. Indian Lakhs (e.g. "₹1.5 Lakhs", "INR 2.5 Lakh", "10 Lacs")
        lakh_match = re.search(
            r"(?:₹|Rs\.?|INR)?\s*(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?)\b",
            clean_text,
            re.IGNORECASE,
        )
        if lakh_match:
            try:
                num = Decimal(lakh_match.group(1))
                if num > 0:
                    inr_amount = num * LAKH_MULTIPLIER
                    usd_est = float(inr_amount / inr_per_usd_rate)
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="INR",
                        original_amount=inr_amount,
                        amount_inr=inr_amount,
                        estimated_usd=usd_est,
                        exchange_rate_used=float(inr_per_usd_rate),
                        exchange_rate_date=CONVERSION_DATE,
                        is_estimated=True,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        # 3. INR with 'k' suffix (e.g. "₹50k", "50k INR", "Rs 25k")
        inr_k_match = re.search(
            r"(?:(?:₹|Rs\.?|INR)\s*(\d+(?:\.\d+)?)\s*[kK]\b|(\d+(?:\.\d+)?)\s*[kK]\s*(?:INR|Rs\.?|₹)\b)",
            clean_text,
            re.IGNORECASE,
        )
        if inr_k_match:
            try:
                val_str = inr_k_match.group(1) or inr_k_match.group(2)
                inr_amount = Decimal(val_str) * Decimal("1000")
                if inr_amount > 0:
                    usd_est = float(inr_amount / inr_per_usd_rate)
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="INR",
                        original_amount=inr_amount,
                        amount_inr=inr_amount,
                        estimated_usd=usd_est,
                        exchange_rate_used=float(inr_per_usd_rate),
                        exchange_rate_date=CONVERSION_DATE,
                        is_estimated=True,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        # 4. Explicit INR prefix or suffix ("₹50,000", "Rs. 1,50,000", "50,000 INR")
        inr_num_match = re.search(
            r"(?:(?:₹|Rs\.?|INR)\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:INR|Rs\.?)\b)",
            clean_text,
            re.IGNORECASE,
        )
        if inr_num_match:
            try:
                raw_num_str = (inr_num_match.group(1) or inr_num_match.group(2)).replace(",", "")
                inr_amount = Decimal(raw_num_str)
                if inr_amount > 0:
                    usd_est = float(inr_amount / inr_per_usd_rate)
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="INR",
                        original_amount=inr_amount,
                        amount_inr=inr_amount,
                        estimated_usd=usd_est,
                        exchange_rate_used=float(inr_per_usd_rate),
                        exchange_rate_date=CONVERSION_DATE,
                        is_estimated=True,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        # 5. USD ($50,000, $50k, 50k USD, 50,000 USD) — amount_inr MUST stay None!
        usd_k_match = re.search(
            r"(?:\$\s*(\d+(?:\.\d+)?)\s*[kK]\b|(\d+(?:\.\d+)?)\s*[kK]\s*USD\b)",
            clean_text,
            re.IGNORECASE,
        )
        if usd_k_match:
            try:
                val_str = usd_k_match.group(1) or usd_k_match.group(2)
                amount = Decimal(val_str) * Decimal("1000")
                if amount > 0:
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="USD",
                        original_amount=amount,
                        amount_inr=None,
                        estimated_usd=float(amount),
                        exchange_rate_used=None,
                        exchange_rate_date=None,
                        is_estimated=False,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        usd_match = re.search(
            r"(?:\$\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*USD\b)",
            clean_text,
            re.IGNORECASE,
        )
        if usd_match:
            try:
                raw_num_str = (usd_match.group(1) or usd_match.group(2)).replace(",", "")
                amount = Decimal(raw_num_str)
                if amount > 0:
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="USD",
                        original_amount=amount,
                        amount_inr=None,
                        estimated_usd=float(amount),
                        exchange_rate_used=None,
                        exchange_rate_date=None,
                        is_estimated=False,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        # 6. Euro (€35,000 / 35,000 EUR) — amount_inr MUST stay None!
        eur_match = re.search(
            r"(?:€\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*EUR\b)",
            clean_text,
            re.IGNORECASE,
        )
        if eur_match:
            try:
                raw_num_str = (eur_match.group(1) or eur_match.group(2)).replace(",", "")
                amount = Decimal(raw_num_str)
                if amount > 0:
                    usd_approx = float(amount * Decimal("1.08"))
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="EUR",
                        original_amount=amount,
                        amount_inr=None,
                        estimated_usd=usd_approx,
                        exchange_rate_used=1.08,
                        exchange_rate_date=CONVERSION_DATE,
                        is_estimated=True,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        # 7. GBP (£25,000 / 25,000 GBP) — amount_inr MUST stay None!
        gbp_match = re.search(
            r"(?:£\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*GBP\b)",
            clean_text,
            re.IGNORECASE,
        )
        if gbp_match:
            try:
                raw_num_str = (gbp_match.group(1) or gbp_match.group(2)).replace(",", "")
                amount = Decimal(raw_num_str)
                if amount > 0:
                    usd_approx = float(amount * Decimal("1.27"))
                    return PrizeParseResult(
                        raw_text=raw_text_for_record,
                        currency="GBP",
                        original_amount=amount,
                        amount_inr=None,
                        estimated_usd=usd_approx,
                        exchange_rate_used=1.27,
                        exchange_rate_date=CONVERSION_DATE,
                        is_estimated=True,
                        is_valid_prize=True,
                    )
            except (InvalidOperation, ValueError):
                pass

        # 8. Fallback: Generic number with affirmative prize context (e.g. "Prize Pool: 50000")
        if cls._has_prize_context(clean_text):
            generic_num_match = re.search(r"(\d{1,3}(?:,\d{2,3})*(?:\.\d+)?|\d+(?:\.\d+)?)", clean_text)
            if generic_num_match:
                try:
                    num_val = Decimal(generic_num_match.group(1).replace(",", ""))
                    if num_val > 0:
                        return PrizeParseResult(
                            raw_text=raw_text_for_record,
                            currency="UNKNOWN",
                            original_amount=num_val,
                            amount_inr=None,
                            estimated_usd=float(num_val),
                            exchange_rate_used=None,
                            exchange_rate_date=None,
                            is_estimated=True,
                            is_valid_prize=True,
                        )
                except (InvalidOperation, ValueError):
                    pass

        return None

    @classmethod
    def parse_breakdown(
        cls,
        prize_text: Optional[str] = None,
        prize_description: Optional[str] = None,
        description: Optional[str] = None,
        inr_per_usd_rate: Decimal = DEFAULT_INR_PER_USD,
    ) -> dict[str, Any]:
        """Builds structured prize & registration fee breakdown without inventing missing values."""
        primary_text = " . ".join(filter(None, [prize_text, prize_description])).strip()
        full_text = " . ".join(filter(None, [prize_text, prize_description, description])).strip()

        fee_info, stripped_primary = cls.extract_registration_fee(primary_text)
        if fee_info is None and description:
            desc_fee, _ = cls.extract_registration_fee(description)
            fee_info = desc_fee

        total_prize_pool: Optional[dict[str, Any]] = None
        per_winner_prize: list[dict[str, Any]] = []
        category_prizes: list[dict[str, Any]] = []
        cash_rewards: list[str] = []
        non_cash_rewards: list[str] = []
        scholarships_or_internships: list[str] = []

        # Analyze clauses from primary prize text first (then explicit prize clauses in description)
        clauses = [c.strip() for c in re.split(r"[;\n|]+|(?<=[.!?])\s+", stripped_primary) if c.strip()]
        if not clauses and description:
            _, stripped_desc = cls.extract_registration_fee(description)
            for seg in re.split(r"[;\n]+|(?<=[.!?])\s+", stripped_desc):
                s = seg.strip()
                if s and re.search(r"\b(?:prize\s*pool|total\s*prizes?|1st\s*prize|winner\s+gets|best\s+\w+\s+prize)\b", s, re.IGNORECASE):
                    clauses.append(s)

        for clause in clauses:
            if _NO_PRIZE_RE.search(clause):
                continue
            parsed_seg = cls._parse_monetary_segment(clause, clause, inr_per_usd_rate=inr_per_usd_rate)

            # Winner / rank prizes
            winner_match = re.search(
                r"\b(1st|first|2nd|second|3rd|third|grand\s+prize|winner|runner[\s-]?up|per\s+winner|each\s+winner)\b",
                clause,
                re.IGNORECASE,
            )
            cat_match = re.search(
                r"\b(best\s+[A-Za-z0-9 &/+_-]{2,40}|track\s+prize|category\s+prize|special\s+prize|bounty)\b",
                clause,
                re.IGNORECASE,
            )
            total_match = re.search(
                r"\b(total\s*(?:prize\s*)?(?:pool|worth)|prize\s*pool|worth\s+up\s+to)\b",
                clause,
                re.IGNORECASE,
            )

            if winner_match and parsed_seg:
                per_winner_prize.append(
                    {
                        "label": winner_match.group(1).strip(),
                        "amount": float(parsed_seg.original_amount) if parsed_seg.original_amount is not None else None,
                        "currency": parsed_seg.currency,
                        "raw_text": clause,
                    }
                )
            elif cat_match and parsed_seg:
                category_prizes.append(
                    {
                        "category": cat_match.group(1).strip(),
                        "amount": float(parsed_seg.original_amount) if parsed_seg.original_amount is not None else None,
                        "currency": parsed_seg.currency,
                        "raw_text": clause,
                    }
                )
            elif parsed_seg and (total_match or total_prize_pool is None):
                total_prize_pool = {
                    "amount": float(parsed_seg.original_amount) if parsed_seg.original_amount is not None else None,
                    "currency": parsed_seg.currency,
                    "amount_inr": float(parsed_seg.amount_inr) if parsed_seg.amount_inr is not None else None,
                    "estimated_usd": parsed_seg.estimated_usd,
                    "raw_text": clause,
                }

            if parsed_seg and re.search(r"\bcash\b|₹|\$|€|£|\bINR\b|\bUSD\b", clause, re.IGNORECASE):
                cash_rewards.append(clause)

        # Scan full_text for non-cash rewards and scholarships/internships
        if full_text:
            for label, pat in _NON_CASH_PATTERNS:
                if pat.search(full_text) and label not in non_cash_rewards:
                    non_cash_rewards.append(label)
            for label, pat in _SCHOLARSHIP_INTERNSHIP_PATTERNS:
                if pat.search(full_text) and label not in scholarships_or_internships:
                    scholarships_or_internships.append(label)

        return {
            "total_prize_pool": total_prize_pool,
            "per_winner_prize": per_winner_prize,
            "category_prizes": category_prizes,
            "cash_rewards": cash_rewards,
            "non_cash_rewards": non_cash_rewards,
            "scholarships_or_internships": scholarships_or_internships,
            "registration_fee": fee_info,
        }

    @classmethod
    def parse(
        cls,
        prize_text: Optional[str] = None,
        prize_str: Optional[str] = None,
        inr_per_usd_rate: Decimal = DEFAULT_INR_PER_USD,
        **kwargs,
    ) -> Optional[PrizeParseResult]:
        """Parses a raw prize string into a structured, Decimal-backed PrizeParseResult.

        Supported examples:
        - "₹50,000", "Rs. 50,000", "INR 50000", "50,000 INR", "₹50k", "50k INR"
        - "1 Lakh", "₹1.5 Lakhs", "INR 2.5 Lakh", "2 Lacs"
        - "₹1 Crore", "1.25 Crores", "10 Cr"
        - "₹1,50,000", "₹10,00,000", "₹1,50,00,000" (Indian comma grouping)
        - "$50,000", "$100k", "50k USD", "50,000 USD", "€35,000", "£25,000"
        """
        raw_input = prize_text if prize_text is not None else prize_str
        if not raw_input or not str(raw_input).strip():
            return None

        clean_text = str(raw_input).strip()
        if _NO_PRIZE_RE.search(clean_text) and not re.search(r"[₹$€£]\s*\d", clean_text):
            return None

        # 1. Strip fee & false-prize count clauses BEFORE scanning prize numbers
        fee_info, prize_only_text = cls.extract_registration_fee(clean_text)
        if not prize_only_text:
            return None
        if cls._is_false_prize(prize_only_text) and not any(
            term in prize_only_text.lower() for term in ["cash prize", "prize pool", "prize", "bounty"]
        ):
            return None

        result = cls._parse_monetary_segment(
            prize_only_text,
            raw_text_for_record=clean_text,
            inr_per_usd_rate=inr_per_usd_rate,
        )
        if result is not None:
            result.prize_breakdown = cls.parse_breakdown(
                prize_text=clean_text,
                prize_description=kwargs.get("prize_description"),
                description=kwargs.get("description"),
                inr_per_usd_rate=inr_per_usd_rate,
            )
            return result

        return None
