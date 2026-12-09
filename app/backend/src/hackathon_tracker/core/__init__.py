"""Core package for application-wide utilities, logging, and security."""

from hackathon_tracker.core.logging import setup_logging
from hackathon_tracker.core.security import verify_owner_api_key

__all__ = ["setup_logging", "verify_owner_api_key"]
