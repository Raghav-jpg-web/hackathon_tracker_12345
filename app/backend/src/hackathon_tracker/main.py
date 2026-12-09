"""FastAPI application entry point.

Centralizes lifecycle management, CORS configuration, security middleware,
exception handling, and API router registration. Business logic is kept
strictly in domain modules and routers.
"""

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import hackathon_tracker.database.session as db_session
from hackathon_tracker.api import api_router
from hackathon_tracker.config import settings
from hackathon_tracker.core.errors import register_exception_handlers
from hackathon_tracker.core.logging import setup_logging
from hackathon_tracker.core.middleware import SecurityHeadersMiddleware

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle event handler for application startup and shutdown."""
    setup_logging()
    logger.info("Initializing Hackathon Tracker API (environment: %s)", settings.APP_ENV)

    # Initialize database connection pool if DATABASE_URL is configured
    if settings.DATABASE_URL:
        try:
            db_session.init_db()
            logger.info("Database connection pool initialized.")
        except Exception as exc:
            logger.warning("Database initialization skipped or failed: %s", exc)
    elif settings.is_development and "pytest" not in sys.modules:
        try:
            db_session.init_db(database_url="sqlite:///./test.db")
            db_session._is_dev_fallback = True
            logger.info(
                "DATABASE_URL not set in development mode. "
                "Initialized local SQLite fallback (sqlite:///./test.db)."
            )
        except Exception as exc:
            logger.warning("Local SQLite fallback initialization failed: %s", exc)
    else:
        logger.info("DATABASE_URL not set. Running in decoupled mode without database.")

    yield

    # Clean shutdown
    if db_session._engine is not None:
        logger.info("Disposing database connection pool.")
        db_session._engine.dispose()
        db_session._engine = None
        db_session._SessionLocal = None
        db_session._is_dev_fallback = False
    logger.info("Hackathon Tracker API stopped.")


def create_app() -> FastAPI:
    """Application factory that configures and returns the FastAPI application."""
    app = FastAPI(
        title="Hackathon Tracker API",
        description="Public discovery and AI-assisted personalized hackathon tracking API.",
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    # 1. Security Headers Middleware
    app.add_middleware(SecurityHeadersMiddleware)

    # 2. CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 3. Global Exception Handlers
    register_exception_handlers(app)

    # 4. Mount Central API Router (/api/v1/...)
    app.include_router(api_router)

    # 5. Root status endpoint
    @app.get("/", tags=["Root"])
    def root() -> dict:
        return {
            "name": "Hackathon Tracker API",
            "version": "1.0.0",
            "status": "operational",
            "documentation": {
                "swagger": "/docs",
                "redoc": "/redoc",
            },
        }

    return app


app = create_app()
