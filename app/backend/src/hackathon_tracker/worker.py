"""Standalone background worker service using APScheduler.

Strict architectural isolation:
- Never starts inside the FastAPI web server processes.
- Runs as a dedicated background worker process.
- Executes:
  1. Source Ingestion Cycle (scheduled via connectors)
  2. Document & Poster Extraction Cycle (OCR / Docling)
  3. Recommendations Refresh Cycle (Relevance scoring)
  4. Notification Scheduling & Dispatch Cycle (Resend / Email)
- Records job execution states and errors in PostgreSQL.
- Provides comprehensive retry and error isolation so worker failures never crash the API.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import signal
import sys
import time
from typing import Optional
import uuid

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.orm import Session

from hackathon_tracker.config import settings
from hackathon_tracker.core.logging import setup_logging
from hackathon_tracker.database.models.enums import (
    AssetProcessingStatus,
    IngestionRunStatus,
    IngestionRunType,
)
from hackathon_tracker.database.models.ingestion import IngestionRun
from hackathon_tracker.database.models.source import HackathonAsset, Source
from hackathon_tracker.database.session import _engine, init_db

logger = logging.getLogger("hackathon_tracker.worker")


class HackathonWorker:
    """Orchestrates scheduled background tasks with database session isolation."""

    def __init__(self, scheduler: Optional[BlockingScheduler] = None):
        self.scheduler = scheduler or BlockingScheduler()
        self._is_running = False

    def _get_db_session(self) -> Session:
        """Creates a standalone database session for a single job execution."""
        from hackathon_tracker.database.session import _SessionLocal
        if _SessionLocal is None:
            init_db()
            from hackathon_tracker.database.session import _SessionLocal
        return _SessionLocal()

    # ─────────────────────────────────────────────────────────────
    # Job 1: Source Ingestion
    # ─────────────────────────────────────────────────────────────
    def run_ingestion_cycle(self, session: Optional[Session] = None) -> dict:
        """Executes ingestion pipeline across configured real-source connectors."""
        logger.info("[Worker] Starting scheduled hackathon ingestion cycle...")
        db = session or self._get_db_session()
        close_session = session is None

        start_time = datetime.now(timezone.utc)
        result_summary = {
            "status": "completed",
            "total_collected": 0,
            "errors": 0,
        }

        try:
            from hackathon_tracker.ingestion.orchestrator import IngestionOrchestrator
            orchestrator = IngestionOrchestrator()
            summaries = orchestrator.run_pipeline(db=db)
            total_created = sum(s.records_created for s in summaries)
            total_fetched = sum(s.records_fetched for s in summaries)
            result_summary["total_collected"] = total_created
            result_summary["total_fetched"] = total_fetched
            logger.info("[Worker] Ingestion cycle completed. Fetched: %d, New created: %d", total_fetched, total_created)
        except Exception as exc:
            logger.exception("[Worker] Ingestion cycle encountered an error: %s", exc)
            result_summary["status"] = "failed"
            result_summary["errors"] = 1
        finally:
            if close_session:
                db.close()

        return result_summary

    # ─────────────────────────────────────────────────────────────
    # Job 2: Document & Poster Extraction
    # ─────────────────────────────────────────────────────────────
    def run_document_extraction_cycle(self, session: Optional[Session] = None) -> dict:
        """Extracts text from pending hackathon image/PDF assets."""
        logger.info("[Worker] Checking for pending document/poster extraction jobs...")
        db = session or self._get_db_session()
        close_session = session is None

        summary = {"processed": 0, "failed": 0}

        try:
            # Query pending assets
            stmt = (
                select(HackathonAsset)
                .where(HackathonAsset.processing_status == AssetProcessingStatus.PENDING.value)
                .limit(10)
            )
            pending_assets = db.scalars(stmt).all()

            if not pending_assets:
                logger.info("[Worker] No pending document assets found.")
                return summary

            from hackathon_tracker.ingestion.documents.service import (
                DocumentProcessingService,
            )
            extraction_service = DocumentProcessingService()

            for asset in pending_assets:
                try:
                    extraction_service.process_asset(db, asset.id)
                    summary["processed"] += 1
                except Exception as asset_err:
                    logger.warning("[Worker] Failed to process asset %s: %s", asset.id, asset_err)
                    asset.processing_status = AssetProcessingStatus.FAILED.value
                    summary["failed"] += 1
                    db.commit()

        except Exception as exc:
            logger.exception("[Worker] Document extraction cycle failed: %s", exc)
        finally:
            if close_session:
                db.close()

        return summary

    # ─────────────────────────────────────────────────────────────
    # Job 3: Recommendations Refresh
    # ─────────────────────────────────────────────────────────────
    def run_recommendations_cycle(self, session: Optional[Session] = None) -> dict:
        """Re-evaluates hackathons against owner preferences and updates match scores."""
        logger.info("[Worker] Refreshing personalized owner recommendations...")
        db = session or self._get_db_session()
        close_session = session is None

        summary = {"evaluated": 0, "updated": 0}

        try:
            from hackathon_tracker.services.matching_service import MatchingService
            matching_service = MatchingService(db)
            refresh_res = matching_service.refresh_recommendations()
            summary["evaluated"] = refresh_res.total_evaluated
            summary["updated"] = refresh_res.matches_created_or_updated
            logger.info(
                "[Worker] Recommendations refreshed: evaluated=%d, updated=%d",
                refresh_res.total_evaluated,
                refresh_res.matches_created_or_updated,
            )
        except Exception as exc:
            logger.exception("[Worker] Recommendation refresh encountered an error: %s", exc)
        finally:
            if close_session:
                db.close()

        return summary

    # ─────────────────────────────────────────────────────────────
    # Job 4: Notifications (Schedule & Dispatch)
    # ─────────────────────────────────────────────────────────────
    def run_notifications_cycle(self, session: Optional[Session] = None) -> dict:
        """Schedules 7d/3d/1d reminders and dispatches all due pending alerts."""
        logger.info("[Worker] Running notification scheduling and dispatch cycle...")
        db = session or self._get_db_session()
        close_session = session is None

        summary = {"scheduled": 0, "dispatched": 0}

        try:
            from hackathon_tracker.services.notification_service import NotificationService
            notification_service = NotificationService(db)

            # 1. Schedule deadline reminders for followed hackathons
            scheduled_count = notification_service.schedule_deadline_reminders()
            summary["scheduled"] = scheduled_count

            # 2. Dispatch pending due reminders
            dispatched_count = notification_service.dispatch_pending_notifications(max_batch=50)
            summary["dispatched"] = dispatched_count

            logger.info(
                "[Worker] Notifications cycle finished: scheduled=%d, dispatched=%d",
                scheduled_count,
                dispatched_count,
            )
        except Exception as exc:
            logger.exception("[Worker] Notifications cycle encountered an error: %s", exc)
        finally:
            if close_session:
                db.close()

        return summary

    # ─────────────────────────────────────────────────────────────
    # Job 5: Freshness & Staleness Verification
    # ─────────────────────────────────────────────────────────────
    def run_verification_cycle(self, session: Optional[Session] = None) -> dict:
        """Evaluates freshness, staleness, registration-closed, and expired states."""
        logger.info("[Worker] Starting scheduled freshness verification cycle...")
        db = session or self._get_db_session()
        close_session = session is None

        summary: dict = {
            "checked": 0,
            "marked_expired": 0,
            "marked_reg_closed": 0,
            "marked_stale": 0,
        }

        try:
            from hackathon_tracker.services.freshness_service import (
                FreshnessVerificationService,
            )

            freshness_service = FreshnessVerificationService(db)
            summary = freshness_service.refresh_freshness_states()
            logger.info("[Worker] Freshness verification cycle finished: %s", summary)
        except Exception as exc:
            logger.exception("[Worker] Freshness verification cycle encountered an error: %s", exc)
            summary["error"] = str(exc)
        finally:
            if close_session:
                db.close()

        return summary

    # ─────────────────────────────────────────────────────────────
    # Scheduler Setup & Lifecycle
    # ─────────────────────────────────────────────────────────────
    def register_jobs(self) -> None:
        """Registers all recurring background jobs on the scheduler."""
        # Ingestion: every N hours (default 6)
        collection_hours = max(settings.COLLECTION_INTERVAL_HOURS, 1)
        self.scheduler.add_job(
            self.run_ingestion_cycle,
            trigger=IntervalTrigger(hours=collection_hours),
            id="job_ingestion",
            name="Hackathon Data Ingestion",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        # Document Extraction: every 30 minutes
        self.scheduler.add_job(
            self.run_document_extraction_cycle,
            trigger=IntervalTrigger(minutes=30),
            id="job_document_extraction",
            name="Document & Poster Extraction",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        # Recommendations: every 2 hours
        self.scheduler.add_job(
            self.run_recommendations_cycle,
            trigger=IntervalTrigger(hours=2),
            id="job_recommendations",
            name="AI Recommendations Refresh",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        # Notifications: every N minutes (default 5)
        notif_minutes = max(settings.NOTIFICATION_DISPATCH_INTERVAL_MINUTES, 1)
        self.scheduler.add_job(
            self.run_notifications_cycle,
            trigger=IntervalTrigger(minutes=notif_minutes),
            id="job_notifications",
            name="Notification Schedule & Dispatch",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        # Freshness Verification: every N hours (default 6)
        verification_hours = max(settings.VERIFICATION_INTERVAL_HOURS, 1)
        self.scheduler.add_job(
            self.run_verification_cycle,
            trigger=IntervalTrigger(hours=verification_hours),
            id="job_freshness_verification",
            name="Freshness & Staleness Verification",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        logger.info(
            "[Worker] Scheduled 5 background jobs (Ingestion: %dh, Docling: 30m, Recs: 2h, Notifications: %dm, Verification: %dh)",
            collection_hours,
            notif_minutes,
            verification_hours,
        )

    def start(self) -> None:
        """Starts the blocking scheduler loop."""
        setup_logging()
        logger.info("[Worker] Initializing Hackathon Tracker Standalone Worker process...")

        if settings.DATABASE_URL:
            init_db()

        self.register_jobs()
        self._is_running = True

        # Handle termination signals cleanly
        def handle_shutdown(signum, frame):
            logger.info("[Worker] Received shutdown signal (%s). Shutting down...", signum)
            self.stop()
            sys.exit(0)

        signal.signal(signal.SIGINT, handle_shutdown)
        signal.signal(signal.SIGTERM, handle_shutdown)

        try:
            self.scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            logger.info("[Worker] Worker loop stopped.")
        finally:
            self.stop()

    def stop(self) -> None:
        """Shuts down the scheduler gracefully."""
        if self._is_running and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            self._is_running = False
            logger.info("[Worker] Scheduler shutdown complete.")


def start_worker() -> None:
    """CLI entrypoint to run the background worker."""
    worker = HackathonWorker()
    worker.start()


if __name__ == "__main__":
    start_worker()
