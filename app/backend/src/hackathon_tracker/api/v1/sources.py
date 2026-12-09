"""Public sources endpoints."""

from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from hackathon_tracker.database.models.source import Source
from hackathon_tracker.database.session import get_session
from hackathon_tracker.schemas.source import SourceResponse

router = APIRouter(prefix="/sources", tags=["Sources"])


@router.get("", response_model=List[SourceResponse], summary="List active hackathon sources")
def list_sources(
    db: Session = Depends(get_session),
) -> List[Source]:
    """Retrieve all active hackathon scraping platforms (e.g. Devpost, Devfolio, MLH)."""
    return db.query(Source).filter(Source.is_active == True).all()  # noqa: E712
