"""Standardized error responses and exception handlers."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from hackathon_tracker.database.session import DatabaseNotInitializedError

logger = logging.getLogger(__name__)


def create_error_response(
    status_code: int,
    message: str,
    details: Any = None,
) -> JSONResponse:
    """Build a uniform error payload without exposing secrets or tracebacks."""
    content = {
        "success": False,
        "error": {
            "code": status_code,
            "message": message,
        },
    }
    if details is not None:
        content["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=content)


def register_exception_handlers(app: FastAPI) -> None:
    """Register custom exception handlers for consistent API error contracts."""

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        return create_error_response(
            status_code=exc.status_code,
            message=str(exc.detail),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        # Format Pydantic validation errors cleanly
        clean_errors = []
        for err in exc.errors():
            clean_errors.append({
                "field": ".".join(str(loc) for loc in err.get("loc", [])),
                "issue": err.get("msg", "Invalid value"),
            })
        return create_error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            message="Request validation failed.",
            details=clean_errors,
        )

    @app.exception_handler(DatabaseNotInitializedError)
    async def database_not_initialized_handler(
        request: Request, exc: DatabaseNotInitializedError
    ):
        return create_error_response(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            message=(
                "Database is not configured or initialized. "
                "Set DATABASE_URL in .env or environment."
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled server exception on %s %s", request.method, request.url.path)
        # Never leak internal tracebacks to clients
        return create_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            message="An unexpected internal server error occurred.",
        )
