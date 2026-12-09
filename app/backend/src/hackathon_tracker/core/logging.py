"""Structured logging configuration for Hackathon Tracker."""

import logging
import sys

from hackathon_tracker.config import settings


def setup_logging() -> None:
    """Configure root logger with consistent formatting and level from settings."""
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)

    log_format = (
        "%(asctime)s | %(levelname)-7s | %(name)s:%(funcName)s:%(lineno)d - %(message)s"
    )

    logging.basicConfig(
        level=log_level,
        format=log_format,
        handlers=[
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )

    # Silence overly verbose third-party loggers in dev
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a logger initialized for the given module name."""
    return logging.getLogger(name)
