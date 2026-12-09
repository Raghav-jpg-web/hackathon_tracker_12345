"""Owner-only route placeholders and security structure."""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from hackathon_tracker.core.security import verify_owner_api_key
from hackathon_tracker.database.session import get_session

router = APIRouter(
    prefix="/owner",
    tags=["Owner (Protected)"],
    dependencies=[Depends(verify_owner_api_key)],
)


@router.get("/status", summary="Verify owner authentication status")
def owner_status() -> dict:
    """Security verification placeholder for administrative owner access.

    Confirms that the caller provided valid credentials matching OWNER_API_KEY.
    Future owner operations (preferences, manual triggers) will attach here.
    """
    return {
        "access": "granted",
        "role": "owner",
        "message": "Owner credentials verified successfully.",
    }


@router.post("/ingest", summary="Trigger manual hackathon ingestion across sources")
async def trigger_ingestion(
    db: Session = Depends(get_session),
    limit: Optional[int] = Query(None, description="Max hackathons to fetch per source"),
) -> dict:
    """Triggers live hackathon ingestion across external sources."""
    from hackathon_tracker.ingestion.orchestrator import IngestionOrchestrator

    orchestrator = IngestionOrchestrator()
    summaries = await orchestrator.run_all(db=db, limit=limit)
    return {
        "status": "completed",
        "sources_processed": len(summaries),
        "results": [
            {
                "source": s.source_name,
                "status": s.status,
                "fetched": s.records_fetched,
                "created": s.records_created,
                "updated": s.records_updated,
                "duplicate": s.records_duplicate,
                "rejected": s.records_rejected,
                "errors": s.errors,
            }
            for s in summaries
        ],
    }
