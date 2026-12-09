"""Data normalization service for Hackathon Tracker."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from dateutil import parser as date_parser

from hackathon_tracker.database.models.enums import (
    EventStatus,
    ParticipationMode,
    RegistrationStatus,
    StageType,
    VerificationStatus,
)
from hackathon_tracker.ingestion.currency.prize_parser import (
    IndianPrizeParser,
    _NO_PRIZE_RE,
)
from hackathon_tracker.ingestion.geo.india_geo import IndianGeoClassifier
from hackathon_tracker.ingestion.models import (
    ExtractedHackathon,
    NormalizedHackathon,
    NormalizedStage,
)
from hackathon_tracker.ingestion.timezones.ist_timezone import (
    ISTTimezoneEngine,
    NormalizedDateResult,
    normalize_deadline_ist,
)


class Normalizer:
    """Normalizes extracted text, dates, locations, and prize values into a unified representation."""

    def normalize(self, item: ExtractedHackathon) -> NormalizedHackathon:
        title = self.normalize_text(item.title) or "Untitled Hackathon"
        slug = self.generate_slug(title, item.external_id)

        description = self.normalize_text(item.description)
        organizer = self.normalize_text(item.organizer)

        registration_url = self.normalize_url(item.registration_url or item.source_url)
        event_url = self.normalize_url(item.event_url or item.source_url)

        # -----------------------------------------------------------------------
        # 1. India Geo-Intelligence Classification
        # -----------------------------------------------------------------------
        raw_loc_str = f"{item.city_str or ''} {item.country_str or ''}".strip()
        geo_result = IndianGeoClassifier.classify(
            country_str=item.country_str,
            city_str=item.city_str,
            location_str=raw_loc_str,
            description=description,
            organizer=organizer,
            eligibility_text=item.eligibility_text,
            themes=item.themes,
            mode_str=item.mode_str,
            title=title,
        )

        country = self.normalize_text(item.country_str)
        city = self.normalize_text(item.city_str)
        state_or_province: Optional[str] = geo_result.detected_state

        # If confirmed India-based with STRONG or MEDIUM confidence, canonicalize country to "India"
        if geo_result.is_india_based and geo_result.confidence in ("STRONG", "MEDIUM"):
            country = "India"
            if geo_result.detected_city:
                city = geo_result.detected_city

        location = f"{city}, {country}" if city and country else (city or country or self.normalize_text(item.country_str))

        # -----------------------------------------------------------------------
        # 2. Indian & Global Prize Parsing (INR / Lakhs / Crores / USD / Fees)
        # -----------------------------------------------------------------------
        prize_pool_raw = self.normalize_text(item.prize_pool_str)
        prize_result = IndianPrizeParser.parse(
            prize_str=item.prize_pool_str,
            prize_description=item.prize_description,
            description=description,
            title=title,
        )
        raw_breakdown = (
            prize_result.prize_breakdown
            if prize_result and prize_result.prize_breakdown
            else IndianPrizeParser.parse_breakdown(
                prize_text=item.prize_pool_str,
                prize_description=item.prize_description,
                description=description,
            )
        )
        has_breakdown_content = bool(
            raw_breakdown
            and (
                raw_breakdown.get("total_prize_pool") is not None
                or raw_breakdown.get("per_winner_prize")
                or raw_breakdown.get("category_prizes")
                or raw_breakdown.get("cash_rewards")
                or raw_breakdown.get("non_cash_rewards")
                or raw_breakdown.get("scholarships_or_internships")
                or raw_breakdown.get("registration_fee") is not None
            )
        )
        prize_breakdown = raw_breakdown if has_breakdown_content else None

        if prize_result and prize_result.estimated_usd is not None:
            prize_usd = prize_result.estimated_usd
        else:
            prize_usd = self.parse_prize_amount(item.prize_pool_str)

        prize_currency = prize_result.currency if prize_result else None
        prize_amount_inr = (
            float(prize_result.amount_inr)
            if (prize_result and prize_result.currency == "INR" and prize_result.amount_inr is not None)
            else None
        )
        prize_usd_is_estimated = bool(prize_result.is_estimated) if prize_result else False

        prize_desc = item.prize_description
        if not prize_desc and prize_result and prize_result.raw_text:
            prize_desc = prize_result.raw_text

        has_non_cash_or_career = bool(
            prize_breakdown
            and (
                prize_breakdown.get("non_cash_rewards")
                or prize_breakdown.get("scholarships_or_internships")
            )
        )
        explicit_no_prizes = bool(
            (prize_pool_raw and _NO_PRIZE_RE.search(prize_pool_raw))
            or (prize_desc and _NO_PRIZE_RE.search(prize_desc))
        )
        if explicit_no_prizes and not (prize_usd and prize_usd > 0) and not has_non_cash_or_career:
            has_prizes = False
        elif (prize_usd and prize_usd > 0) or has_non_cash_or_career:
            has_prizes = True
        elif prize_desc and not IndianPrizeParser._is_false_prize(prize_desc) and not (
            prize_breakdown
            and prize_breakdown.get("registration_fee") is not None
            and not prize_breakdown.get("total_prize_pool")
            and not prize_breakdown.get("cash_rewards")
        ):
            has_prizes = True
        else:
            has_prizes = None

        # -----------------------------------------------------------------------
        # 3. IST & Global Timezone Precision Normalization + Multi-Stage Sync
        # -----------------------------------------------------------------------
        platform_guarantees_ist = bool(
            item.source_name.lower() in {"devfolio", "hack2skill"}
            or (item.source_timezone and ISTTimezoneEngine.is_ist_label(item.source_timezone))
        )

        reg_opens_res = normalize_deadline_ist(
            item.registration_opens_at_str,
            default_tz=item.source_timezone,
            is_india_verified=geo_result.is_india_based,
            source_platform_guarantees_ist=platform_guarantees_ist,
        )
        reg_deadline_res = normalize_deadline_ist(
            item.registration_deadline_str,
            default_tz=item.source_timezone,
            is_india_verified=geo_result.is_india_based,
            source_platform_guarantees_ist=platform_guarantees_ist,
        )
        start_date_res = normalize_deadline_ist(
            item.start_date_str,
            default_tz=item.source_timezone,
            is_india_verified=geo_result.is_india_based,
            source_platform_guarantees_ist=platform_guarantees_ist,
        )
        end_date_res = normalize_deadline_ist(
            item.end_date_str,
            default_tz=item.source_timezone,
            is_india_verified=geo_result.is_india_based,
            source_platform_guarantees_ist=platform_guarantees_ist,
        )

        # Participation mode
        mode = self.normalize_participation_mode(item.mode_str)

        normalized_stages = self.normalize_stages(
            item=item,
            geo_result=geo_result,
            mode=mode,
            platform_guarantees_ist=platform_guarantees_ist,
            precomputed={
                "reg_opens": reg_opens_res,
                "reg_deadline": reg_deadline_res,
                "start_date": start_date_res,
                "end_date": end_date_res,
            },
        )

        reg_opens = reg_opens_res.utc_datetime
        reg_deadline = reg_deadline_res.utc_datetime
        start_date = start_date_res.utc_datetime
        end_date = end_date_res.utc_datetime

        # Synchronize primary single-deadline fields cleanly with verified stages
        if reg_opens is None:
            for st in normalized_stages:
                if st.is_timezone_known and st.stage_type == StageType.REGISTRATION and st.starts_at_utc is not None:
                    reg_opens = st.starts_at_utc
                    break
        if reg_deadline is None:
            for st in normalized_stages:
                if st.is_timezone_known and st.stage_type == StageType.REGISTRATION and st.ends_at_utc is not None:
                    reg_deadline = st.ends_at_utc
                    break
            if reg_deadline is None:
                deadline_candidates = [
                    st.ends_at_utc
                    for st in normalized_stages
                    if st.is_timezone_known and st.is_deadline and st.ends_at_utc is not None
                ]
                if deadline_candidates:
                    reg_deadline = min(deadline_candidates)
        if start_date is None:
            for st in normalized_stages:
                if st.is_timezone_known and st.stage_type != StageType.REGISTRATION and st.starts_at_utc is not None:
                    start_date = st.starts_at_utc
                    break
        if end_date is None:
            for st in reversed(normalized_stages):
                if st.is_timezone_known and st.stage_type != StageType.REGISTRATION and st.ends_at_utc is not None:
                    end_date = st.ends_at_utc
                    break

        has_any_utc = any(dt is not None for dt in (reg_opens, reg_deadline, start_date, end_date))
        is_tz_known = has_any_utc and any(
            [
                reg_opens_res.is_timezone_known,
                reg_deadline_res.is_timezone_known,
                start_date_res.is_timezone_known,
                end_date_res.is_timezone_known,
                any(st.is_timezone_known for st in normalized_stages),
            ]
        )

        stage_tz = next((st.original_timezone for st in normalized_stages if st.original_timezone), None)
        source_tz = (
            reg_deadline_res.source_timezone
            or start_date_res.source_timezone
            or reg_opens_res.source_timezone
            or stage_tz
            or item.source_timezone
        )

        original_dates = {
            "registration_opens_at_raw": item.registration_opens_at_str,
            "registration_deadline_raw": item.registration_deadline_str,
            "start_date_raw": item.start_date_str,
            "end_date_raw": item.end_date_str,
            "source_timezone": source_tz,
            "registration_opens_at_method": reg_opens_res.normalization_method,
            "registration_deadline_method": reg_deadline_res.normalization_method,
            "start_date_method": start_date_res.normalization_method,
            "end_date_method": end_date_res.normalization_method,
        }

        # Registration & Event Status
        now_utc = datetime.now(timezone.utc)
        reg_status = RegistrationStatus.UNKNOWN
        if reg_deadline:
            reg_status = RegistrationStatus.CLOSED if reg_deadline < now_utc else RegistrationStatus.OPEN

        event_status = EventStatus.UPCOMING
        if end_date and now_utc > end_date:
            event_status = EventStatus.COMPLETED
        elif start_date and end_date and start_date <= now_utc <= end_date:
            event_status = EventStatus.ONGOING

        return NormalizedHackathon(
            source_name=item.source_name,
            source_url=item.source_url,
            external_id=item.external_id,
            title=title,
            slug=slug,
            description=description,
            organizer=organizer,
            registration_url=registration_url,
            event_url=event_url,
            registration_opens_at=reg_opens,
            registration_deadline=reg_deadline,
            event_starts_at=start_date,
            event_ends_at=end_date,
            is_timezone_known=is_tz_known,
            source_timezone=source_tz,
            original_dates=original_dates,
            stages=normalized_stages,
            country=country,
            location=location,
            city=city,
            state_or_province=state_or_province,
            india_relevance_category=geo_result.relevance_category,
            is_india_based=geo_result.is_india_based,
            is_india_accessible=geo_result.is_india_accessible,
            geo_confidence=geo_result.confidence,
            geo_evidence=geo_result.evidence_text,
            participation_mode=mode,
            prize_pool_raw=prize_pool_raw,
            prize_currency=prize_currency,
            prize_amount_inr=prize_amount_inr,
            prize_value_usd=prize_usd,
            prize_usd_is_estimated=prize_usd_is_estimated,
            prize_breakdown=prize_breakdown,
            prize_description=prize_desc,
            has_prizes=has_prizes,
            min_team_size=item.min_team_size,
            max_team_size=item.max_team_size,
            eligibility_text=item.eligibility_text,
            registration_status=reg_status,
            event_status=event_status,
            verification_status=VerificationStatus.UNVERIFIED,
            themes=list(set(item.themes)),
            technologies=list(set(item.technologies)),
            raw_data={
                **(item.raw_data or {}),
                "original_dates": original_dates,
                "is_timezone_known": is_tz_known,
                "source_timezone": source_tz,
                "india_geo": geo_result.to_dict(),
                "prize_metadata": prize_result.to_dict() if prize_result else None,
            },
        )

    def classify_stage_type(self, raw_type: Any, name: Any) -> StageType:
        """Deterministically maps raw stage type or name into a canonical StageType enum."""
        raw_type_str = str(raw_type).strip() if raw_type is not None else ""
        name_str = str(name).strip() if name is not None else ""
        if raw_type_str:
            cleaned = raw_type_str.lower().replace("-", "_").replace(" ", "_")
            for member in StageType:
                if member.value == cleaned:
                    return member

        combined = f"{raw_type_str} {name_str}".strip().lower()
        if any(kw in combined for kw in ("registration", "regn", "enroll", "apply")):
            return StageType.REGISTRATION
        if any(kw in combined for kw in ("idea", "abstract", "proposal")):
            return StageType.IDEA_SUBMISSION
        if any(kw in combined for kw in ("ppt", "pitch", "deck", "presentation", "slide")):
            return StageType.PPT_SUBMISSION
        if any(kw in combined for kw in ("prototype", "mvp", "poc")):
            return StageType.PROTOTYPE_SUBMISSION
        if any(kw in combined for kw in ("prelim", "round 1", "round-1", "qualifier", "quiz", "mcq", "assessment")):
            return StageType.PRELIMINARY_ROUND
        if any(kw in combined for kw in ("screen", "shortlist", "review", "evaluation")):
            return StageType.SCREENING_ROUND
        if any(kw in combined for kw in ("final submission", "project submission", "submission", "code submission", "submit")):
            return StageType.FINAL_SUBMISSION
        if any(kw in combined for kw in ("physical", "offline", "finale", "onsite", "in-person", "grand finale")):
            return StageType.PHYSICAL_FINALE
        if any(kw in combined for kw in ("demo", "showcase")):
            return StageType.DEMO_DAY
        return StageType.OTHER

    def normalize_stages(
        self,
        item: ExtractedHackathon,
        geo_result: Any,
        mode: ParticipationMode,
        platform_guarantees_ist: bool,
        precomputed: Optional[Dict[str, NormalizedDateResult]] = None,
    ) -> List[NormalizedStage]:
        """Normalizes raw connector stages or synthesizes baseline stages when none are provided."""
        stages_out: List[NormalizedStage] = []

        if item.stages:
            for idx, st in enumerate(item.stages):
                if not isinstance(st, dict):
                    continue
                raw_stage_type = st.get("stage_type") if st.get("stage_type") is not None else st.get("type")
                stage_type = self.classify_stage_type(raw_stage_type, st.get("name"))
                raw_name = st.get("name") or stage_type.value.replace("_", " ").title()
                name = self.normalize_text(str(raw_name)) or "Stage"
                stage_order = st["stage_order"] if isinstance(st.get("stage_order"), int) else (idx + 1)
                is_deadline = bool(st.get("is_deadline", False))

                raw_start = st.get("starts_at") or st.get("start_date")
                raw_end = st.get("ends_at") or st.get("end_date") or st.get("deadline")
                raw_date_str = st.get("raw_date_string")
                if not raw_date_str:
                    if raw_start and raw_end:
                        raw_date_str = f"{raw_start} - {raw_end}"
                    else:
                        raw_date_str = str(raw_end or raw_start) if (raw_end or raw_start) else None

                stage_tz = st.get("source_timezone") or item.source_timezone
                stage_guarantees_ist = bool(
                    item.source_name.lower() in {"devfolio", "hack2skill"}
                    or (stage_tz and ISTTimezoneEngine.is_ist_label(str(stage_tz)))
                )

                start_res = (
                    normalize_deadline_ist(
                        str(raw_start),
                        default_tz=str(stage_tz) if stage_tz else None,
                        is_india_verified=geo_result.is_india_based,
                        source_platform_guarantees_ist=stage_guarantees_ist,
                    )
                    if raw_start
                    else None
                )
                end_res = (
                    normalize_deadline_ist(
                        str(raw_end),
                        default_tz=str(stage_tz) if stage_tz else None,
                        is_india_verified=geo_result.is_india_based,
                        source_platform_guarantees_ist=stage_guarantees_ist,
                    )
                    if raw_end
                    else None
                )
                if is_deadline and not raw_end and not raw_start and raw_date_str:
                    end_res = normalize_deadline_ist(
                        str(raw_date_str),
                        default_tz=str(stage_tz) if stage_tz else None,
                        is_india_verified=geo_result.is_india_based,
                        source_platform_guarantees_ist=stage_guarantees_ist,
                    )

                present_results = [r for r in (start_res, end_res) if r is not None]
                stage_tz_known = (
                    bool(present_results)
                    and all(r.is_timezone_known for r in present_results)
                    and any(r.utc_datetime is not None for r in present_results)
                )
                orig_tz = (
                    (end_res.source_timezone if end_res and end_res.source_timezone else None)
                    or (start_res.source_timezone if start_res and start_res.source_timezone else None)
                    or (str(stage_tz) if stage_tz else None)
                )
                conf_values = [r.confidence for r in present_results if r.is_timezone_known]
                stage_conf = min(conf_values) if (conf_values and stage_tz_known) else 0.0

                stages_out.append(
                    NormalizedStage(
                        stage_type=stage_type,
                        name=name[:255],
                        stage_order=stage_order,
                        is_deadline=is_deadline,
                        raw_date_string=str(raw_date_str) if raw_date_str is not None else None,
                        starts_at_utc=start_res.utc_datetime if (start_res and stage_tz_known) else None,
                        ends_at_utc=end_res.utc_datetime if (end_res and stage_tz_known) else None,
                        original_timezone=orig_tz[:64] if orig_tz else None,
                        display_timezone="Asia/Kolkata",
                        is_timezone_known=stage_tz_known,
                        confidence=stage_conf,
                        source_name=item.source_name,
                    )
                )
            return sorted(stages_out, key=lambda s: s.stage_order)

        # Baseline stage synthesis when connector does not emit raw_stages
        pre = precomputed or {}
        reg_opens_res = pre.get("reg_opens")
        reg_deadline_res = pre.get("reg_deadline")
        start_date_res = pre.get("start_date")
        end_date_res = pre.get("end_date")

        if item.registration_opens_at_str or item.registration_deadline_str:
            reg_results = [
                r for r in (reg_opens_res, reg_deadline_res)
                if r is not None and r.original_date_str
            ]
            reg_known = (
                bool(reg_results)
                and all(r.is_timezone_known for r in reg_results)
                and any(r.utc_datetime is not None for r in reg_results)
            )
            reg_raw = item.registration_deadline_str or item.registration_opens_at_str
            reg_tz = (
                (reg_deadline_res.source_timezone if reg_deadline_res else None)
                or (reg_opens_res.source_timezone if reg_opens_res else None)
                or item.source_timezone
            )
            reg_confs = [r.confidence for r in reg_results if r.is_timezone_known]
            stages_out.append(
                NormalizedStage(
                    stage_type=StageType.REGISTRATION,
                    name="Registration",
                    stage_order=1,
                    is_deadline=bool(item.registration_deadline_str),
                    raw_date_string=reg_raw,
                    starts_at_utc=reg_opens_res.utc_datetime if (reg_opens_res and reg_known) else None,
                    ends_at_utc=reg_deadline_res.utc_datetime if (reg_deadline_res and reg_known) else None,
                    original_timezone=reg_tz[:64] if reg_tz else None,
                    display_timezone="Asia/Kolkata",
                    is_timezone_known=reg_known,
                    confidence=min(reg_confs) if (reg_confs and reg_known) else 0.0,
                    source_name=item.source_name,
                )
            )

        if item.start_date_str or item.end_date_str:
            ev_results = [
                r for r in (start_date_res, end_date_res)
                if r is not None and r.original_date_str
            ]
            ev_known = (
                bool(ev_results)
                and all(r.is_timezone_known for r in ev_results)
                and any(r.utc_datetime is not None for r in ev_results)
            )
            ev_raw = (
                f"{item.start_date_str} - {item.end_date_str}"
                if (item.start_date_str and item.end_date_str)
                else (item.start_date_str or item.end_date_str)
            )
            ev_tz = (
                (start_date_res.source_timezone if start_date_res else None)
                or (end_date_res.source_timezone if end_date_res else None)
                or item.source_timezone
            )
            ev_confs = [r.confidence for r in ev_results if r.is_timezone_known]
            stages_out.append(
                NormalizedStage(
                    stage_type=StageType.PHYSICAL_FINALE if mode == ParticipationMode.OFFLINE else StageType.OTHER,
                    name="Hackathon Event",
                    stage_order=len(stages_out) + 1,
                    is_deadline=False,
                    raw_date_string=ev_raw,
                    starts_at_utc=start_date_res.utc_datetime if (start_date_res and ev_known) else None,
                    ends_at_utc=end_date_res.utc_datetime if (end_date_res and ev_known) else None,
                    original_timezone=ev_tz[:64] if ev_tz else None,
                    display_timezone="Asia/Kolkata",
                    is_timezone_known=ev_known,
                    confidence=min(ev_confs) if (ev_confs and ev_known) else 0.0,
                    source_name=item.source_name,
                )
            )

        return stages_out

    def normalize_text(self, text: Optional[str]) -> Optional[str]:
        if not text:
            return None
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned if cleaned else None

    def generate_slug(self, title: str, external_id: Optional[str] = None) -> str:
        slug = title.lower()
        slug = re.sub(r"[^\w\s-]", "", slug)
        slug = re.sub(r"[\s_-]+", "-", slug).strip("-")
        if not slug:
            slug = "hackathon"
        if external_id:
            cleaned_ext = re.sub(r"[^\w-]", "", str(external_id).lower())
            slug = f"{slug}-{cleaned_ext}"
        return slug[:500]

    def normalize_url(self, url_str: Optional[str]) -> Optional[str]:
        if not url_str:
            return None
        url_str = url_str.strip()
        if not url_str.startswith(("http://", "https://")):
            url_str = f"https://{url_str}"
        try:
            parsed = urlparse(url_str)
            # Strip standard analytics tracking query parameters
            query_dict = parse_qs(parsed.query)
            filtered_query = {
                k: v for k, v in query_dict.items()
                if not k.startswith("utm_") and k not in {"ref", "source", "fbclid"}
            }
            clean_query = urlencode(filtered_query, doseq=True)
            path = parsed.path.rstrip("/") if parsed.path != "/" else "/"
            normalized = urlunparse((
                parsed.scheme.lower(),
                parsed.netloc.lower(),
                path,
                parsed.params,
                clean_query,
                "",  # remove fragments
            ))
            return normalized
        except Exception:
            return url_str

    def parse_datetime_with_tz(
        self, date_str: Optional[str], default_tz: Optional[str] = None
    ) -> tuple[Optional[datetime], bool]:
        """Parses a date string preserving timezone provenance.

        Returns:
            tuple[Optional[datetime], bool]: (parsed_datetime_utc, is_timezone_known)
            - If date_str has explicit timezone (offset or Z), converts to UTC and returns (dt, True).
            - If date_str has no timezone but default_tz is known, applies default_tz, converts to UTC and returns (dt, True).
            - If date_str has no timezone and default_tz is None/unknown:
              DOES NOT attach a fabricated UTC timezone.
              DOES NOT treat the value as an authoritative UTC instant.
              Returns (None, False) to ensure UTC timestamp is stored as NULL,
              while the raw string is preserved separately in original_dates.
        """
        if not date_str or not date_str.strip():
            return None, False
        try:
            parsed = date_parser.parse(date_str)
            if parsed.tzinfo is not None:
                # Timezone explicitly provided in string (e.g. 2026-11-20T18:00:00Z or +05:30)
                return parsed.astimezone(timezone.utc), True

            if default_tz:
                # Apply known source timezone (e.g. "UTC", "Asia/Kolkata", "EST")
                from dateutil import tz
                zone = tz.gettz(default_tz)
                if zone:
                    localized = parsed.replace(tzinfo=zone)
                    return localized.astimezone(timezone.utc), True

            # Timezone completely unknown — do NOT fabricate a UTC instant!
            return None, False
        except (ValueError, TypeError, OverflowError):
            return None, False

    def parse_utc_datetime(self, date_str: Optional[str]) -> Optional[datetime]:
        """Backward-compatible helper returning parsed datetime."""
        dt, _ = self.parse_datetime_with_tz(date_str)
        return dt

    def normalize_participation_mode(self, mode_str: Optional[str]) -> ParticipationMode:
        if not mode_str:
            return ParticipationMode.UNKNOWN
        m = mode_str.lower().strip()
        if any(term in m for term in ["online", "virtual", "remote"]):
            return ParticipationMode.ONLINE
        if any(term in m for term in ["in-person", "offline", "onsite", "in person"]):
            return ParticipationMode.OFFLINE
        if "hybrid" in m:
            return ParticipationMode.HYBRID
        return ParticipationMode.UNKNOWN

    def parse_prize_amount(self, prize_str: Optional[str]) -> Optional[float]:
        if not prize_str:
            return None
        _, stripped = IndianPrizeParser.extract_registration_fee(prize_str)
        if not stripped:
            return None
        if IndianPrizeParser._is_false_prize(stripped) and not any(
            term in stripped.lower() for term in ["cash prize", "prize pool", "prize", "bounty"]
        ):
            return None
        parsed = IndianPrizeParser.parse(prize_text=stripped)
        if parsed and parsed.estimated_usd is not None:
            return parsed.estimated_usd
        text = stripped.replace(",", "").strip()
        # Look for dollar / currency amounts e.g. "$50,000", "50k", "10000 USD"
        match_k = re.search(r"(\d+(?:\.\d+)?)\s*[kK]", text)
        if match_k:
            try:
                val = float(match_k.group(1)) * 1000.0
                return val if val > 0 else None
            except ValueError:
                pass

        match_num = re.search(r"\$?\s*(\d+(?:\.\d+)?)", text)
        if match_num:
            try:
                val = float(match_num.group(1))
                return val if val > 0 else None
            except ValueError:
                pass
        return None
