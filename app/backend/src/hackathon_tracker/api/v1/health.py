"""Health and system status endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

import hackathon_tracker.database.session as db_session
from hackathon_tracker.config import settings

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", summary="General system health check")
def health_check() -> dict:
    """Returns basic service health status, application environment, and timestamp."""
    return {
        "status": "healthy",
        "service": "hackathon-tracker-api",
        "version": "1.0.0",
        "environment": settings.APP_ENV,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/database", summary="Database connectivity check")
def database_health_check() -> JSONResponse:
    """Verifies that a working database connection can be established.

    Fails gracefully if credentials are not configured or the host is unreachable.
    Does NOT invent or fabricate successful connections.
    """
    if not settings.DATABASE_URL and not (
        db_session._engine is not None and db_session._is_dev_fallback
    ):
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unverified",
                "database": "not_configured",
                "message": "DATABASE_URL is not configured. Live Supabase database connection is unverified.",
            },
        )

    try:
        if db_session._engine is None:
            db_session.init_db()

        if db_session.check_database_connection():
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "status": "healthy",
                    "database": "connected",
                    "message": "Database connection verified.",
                },
            )
        else:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "unhealthy",
                    "database": "disconnected",
                    "message": "Database is unreachable.",
                },
            )
    except Exception as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unhealthy",
                "database": "error",
                "message": "Failed to connect to database.",
                "details": str(exc).split("\n")[0],
            },
        )
