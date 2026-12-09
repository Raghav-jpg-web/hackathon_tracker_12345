"""Top-level API router registration."""

from fastapi import APIRouter

from hackathon_tracker.api.v1 import v1_router

api_router = APIRouter(prefix="/api")
api_router.include_router(v1_router)

__all__ = ["api_router"]
