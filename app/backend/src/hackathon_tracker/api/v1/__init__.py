"""API v1 router aggregator."""

from fastapi import APIRouter

from hackathon_tracker.api.v1.hackathons import router as hackathons_router
from hackathon_tracker.api.v1.health import router as health_router
from hackathon_tracker.api.v1.notifications import router as notifications_router
from hackathon_tracker.api.v1.owner import router as owner_router
from hackathon_tracker.api.v1.preferences import router as preferences_router
from hackathon_tracker.api.v1.recommendations import router as recommendations_router
from hackathon_tracker.api.v1.sources import router as sources_router

v1_router = APIRouter(prefix="/v1")

v1_router.include_router(health_router)
v1_router.include_router(sources_router)
v1_router.include_router(hackathons_router)
v1_router.include_router(preferences_router)
v1_router.include_router(recommendations_router)
v1_router.include_router(notifications_router)
v1_router.include_router(owner_router)

__all__ = ["v1_router"]
