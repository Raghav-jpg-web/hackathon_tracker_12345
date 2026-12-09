"""Central Ingestion Orchestrator coordinating all pipeline stages."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Optional
import uuid

from sqlalchemy.orm import Session

from hackathon_tracker.database.models.enums import IngestionRunStatus, IngestionRunType
from hackathon_tracker.database.models.ingestion import IngestionRun
from hackathon_tracker.ingestion.connectors.base import BaseConnector
from hackathon_tracker.ingestion.deduplication.deduplicator import Deduplicator
from hackathon_tracker.ingestion.extractors.base import BaseExtractor
from hackathon_tracker.ingestion.models import IngestionSummary
from hackathon_tracker.ingestion.normalization.normalizer import Normalizer
from hackathon_tracker.ingestion.persistence import IngestionPersister
from hackathon_tracker.ingestion.validation.validator import Validator
from hackathon_tracker.services.freshness_service import FreshnessVerificationService

logger = logging.getLogger(__name__)


class IngestionOrchestrator:
    """Coordinates FETCH -> EXTRACT -> NORMALIZE -> VALIDATE -> DEDUPLICATE -> PERSIST."""

    def __init__(
        self,
        extractor: Optional[BaseExtractor] = None,
        normalizer: Optional[Normalizer] = None,
        validator: Optional[Validator] = None,
        deduplicator: Optional[Deduplicator] = None,
        persister: Optional[IngestionPersister] = None,
    ):
        self.extractor = extractor or BaseExtractor()
        self.normalizer = normalizer or Normalizer()
        self.validator = validator or Validator()
        self.deduplicator = deduplicator or Deduplicator()
        self.persister = persister or IngestionPersister()

    def get_default_connectors(self) -> list[BaseConnector]:
        """Returns the default set of active external hackathon connectors."""
        from hackathon_tracker.ingestion.connectors.devfolio import DevfolioConnector
        from hackathon_tracker.ingestion.connectors.devpost import DevpostConnector
        from hackathon_tracker.ingestion.connectors.dorahacks import DoraHacksConnector
        from hackathon_tracker.ingestion.connectors.hackerearth import HackerEarthConnector
        from hackathon_tracker.ingestion.connectors.mlh import MLHConnector
        from hackathon_tracker.ingestion.connectors.rss import DevpostRSSConnector
        from hackathon_tracker.ingestion.connectors.unstop import UnstopConnector

        return [
            DevpostRSSConnector(),
            DevpostConnector(),
            MLHConnector(),
            HackerEarthConnector(),
            DoraHacksConnector(),
            DevfolioConnector(),
            UnstopConnector(),
        ]

    async def run_all(
        self,
        db: Session,
        connectors: Optional[list[BaseConnector]] = None,
        limit: Optional[int] = None,
        run_type: IngestionRunType = IngestionRunType.MANUAL,
    ) -> list[IngestionSummary]:
        """Runs the ingestion pipeline sequentially across all provided connectors."""
        active_connectors = connectors or self.get_default_connectors()
        summaries: list[IngestionSummary] = []

        for conn in active_connectors:
            try:
                logger.info("Executing ingestion pipeline for connector: %s", conn.name)
                summary = await self.run(connector=conn, db=db, limit=limit, run_type=run_type)
                summaries.append(summary)
            except Exception as exc:
                logger.exception("Connector %s failed completely during ingestion: %s", conn.name, exc)
                fail_summary = IngestionSummary(source_name=conn.name, status="failed")
                fail_summary.errors.append(str(exc))
                summaries.append(fail_summary)

        return summaries

    def run_pipeline(
        self,
        db: Session,
        connectors: Optional[list[BaseConnector]] = None,
        limit: Optional[int] = None,
        run_type: IngestionRunType = IngestionRunType.SCHEDULED,
    ) -> list[IngestionSummary]:
        """Synchronous runner for background workers and CLI scripts."""
        import asyncio
        return asyncio.run(self.run_all(db=db, connectors=connectors, limit=limit, run_type=run_type))

    async def run(
        self,
        connector: BaseConnector,
        db: Session,
        limit: Optional[int] = None,
        run_type: IngestionRunType = IngestionRunType.MANUAL,
    ) -> IngestionSummary:
        """Run the complete ingestion pipeline for a given connector."""
        summary = IngestionSummary(source_name=connector.name)
        now = datetime.now(timezone.utc)

        # 1. Register Source in Database
        source = self.persister.get_or_create_source(
            db=db,
            name=connector.name,
            base_url=connector.base_url,
            connector_type=connector.connector_type,
        )

        # 2. Record Ingestion Run Start
        ingestion_run = IngestionRun(
            source_id=source.id,
            run_type=run_type.value if hasattr(run_type, "value") else str(run_type),
            status=IngestionRunStatus.RUNNING.value,
            started_at=now,
        )
        db.add(ingestion_run)
        db.commit()
        db.refresh(ingestion_run)
        summary.run_id = ingestion_run.id

        freshness_service = FreshnessVerificationService(db)
        seen_hackathon_ids: set[uuid.UUID] = set()
        skipped_non_india = 0
        processing_errors = 0

        try:
            # 3. FETCH
            raw_records = await connector.fetch(limit=limit)
            summary.records_fetched = len(raw_records)

            for raw in raw_records:
                try:
                    # 4. EXTRACT
                    extracted = self.extractor.extract(raw)
                    summary.records_extracted += 1

                    # 5. NORMALIZE
                    normalized = self.normalizer.normalize(extracted)

                    # 6. VALIDATE
                    val_result = self.validator.validate(normalized)
                    if not val_result.is_acceptable:
                        summary.records_rejected += 1
                        summary.errors.append(
                            f"Record '{raw.raw_title}' rejected: {'; '.join(val_result.errors)}"
                        )
                        continue

                    summary.records_validated += 1

                    # 7. DEDUPLICATE
                    dedup_result = self.deduplicator.find_duplicate(
                        item=normalized,
                        db=db,
                        source_id=source.id,
                    )
                    if dedup_result.is_duplicate:
                        summary.records_duplicate += 1

                    # India-Relevance Policy: retain INDIA_BASED and INDIA_ACCESSIBLE (plus existing duplicate updates)
                    india_geo = (normalized.raw_data or {}).get("india_geo") or {}
                    relevance_category = india_geo.get("relevance_category")
                    is_india_relevant = (
                        normalized.country == "India"
                        or relevance_category in {"INDIA_BASED", "INDIA_ACCESSIBLE"}
                    )
                    if not dedup_result.is_duplicate and not is_india_relevant:
                        skipped_non_india += 1
                        logger.debug(
                            "Skipping non-India-relevant hackathon '%s' (country: %s, category: %s)",
                            normalized.title,
                            normalized.country,
                            relevance_category,
                        )
                        continue

                    # 8. PERSIST
                    persisted_hackathon, is_new = self.persister.persist(
                        db=db,
                        item=normalized,
                        dedup_result=dedup_result,
                        source=source,
                    )
                    seen_hackathon_ids.add(persisted_hackathon.id)
                    if is_new:
                        summary.records_created += 1
                    else:
                        summary.records_updated += 1

                except Exception as rec_err:
                    db.rollback()
                    processing_errors += 1
                    summary.errors.append(f"Error processing record '{raw.raw_title}': {rec_err}")
                    logger.exception("Error processing record in %s", connector.name)

            # 9. Complete Ingestion Run Record & Update Source Health
            if summary.records_fetched == 0:
                summary.status = "empty"
                ingestion_run.status = IngestionRunStatus.PARTIAL.value
                ingestion_run.error_message = "Zero events discovered from source."
                freshness_service.record_source_success(
                    source=source,
                    http_status=200,
                    fetched_count=0,
                )
            else:
                summary.status = "completed"
                ingestion_run.status = (
                    IngestionRunStatus.PARTIAL.value
                    if processing_errors > 0
                    else IngestionRunStatus.COMPLETED.value
                )
                freshness_service.record_source_success(
                    source=source,
                    http_status=200,
                    fetched_count=summary.records_fetched,
                )
                if limit is None and seen_hackathon_ids:
                    freshness_service.mark_missing_listings_unavailable(
                        source_id=source.id,
                        seen_hackathon_ids=seen_hackathon_ids,
                    )

            ingestion_run.completed_at = datetime.now(timezone.utc)
            ingestion_run.events_fetched = summary.records_fetched
            ingestion_run.events_created = summary.records_created
            ingestion_run.events_updated = summary.records_updated
            ingestion_run.events_duplicate = summary.records_duplicate
            ingestion_run.events_failed = summary.records_rejected
            ingestion_run.run_metadata = {
                "source_name": connector.name,
                "attempted_at": now.isoformat(),
                "records_discovered": summary.records_fetched,
                "records_extracted": summary.records_extracted,
                "records_validated": summary.records_validated,
                "records_duplicate": summary.records_duplicate,
                "records_created": summary.records_created,
                "records_updated": summary.records_updated,
                "records_rejected": summary.records_rejected,
                "records_skipped_non_india": skipped_non_india,
                "errors": summary.errors[:10],
            }
            db.commit()

        except Exception as run_err:
            db.rollback()
            summary.status = "failed"
            summary.errors.append(f"Ingestion run failed: {run_err}")
            freshness_service.record_source_failure(source=source, error=run_err)
            ingestion_run.status = IngestionRunStatus.FAILED.value
            ingestion_run.error_message = str(run_err)
            ingestion_run.completed_at = datetime.now(timezone.utc)
            ingestion_run.run_metadata = {
                "source_name": connector.name,
                "attempted_at": now.isoformat(),
                "failure_reason": str(run_err),
                "error_type": type(run_err).__name__,
                "http_status": source.last_http_status,
            }
            db.commit()
            logger.exception("Ingestion run failed for %s", connector.name)

        return summary
