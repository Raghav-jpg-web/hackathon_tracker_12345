"""Common shared types and base classes for all Pydantic schemas.

What is Pydantic? It's a library that validates data.
Think of it like a bouncer at a club — it checks that the data coming in
(from an API request, a database, etc.) has the right shape and types.

What is a schema? It's a blueprint that describes what fields an object has,
what types those fields are, and what rules they must follow.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict

# A type alias — 'UUIDType' is just a shortcut for 'uuid.UUID'
UUIDType = uuid.UUID

# T is a placeholder for any type (used in generic/templated schemas)
T = TypeVar("T")


class AppBaseModel(BaseModel):
    """Base class for all our schemas.

    model_config controls Pydantic's behaviour:
    - from_attributes=True  : allows reading data from SQLAlchemy model objects
    - populate_by_name=True : allows using field aliases OR field names
    - extra="ignore"        : silently ignores unknown extra fields (don't crash)
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        extra="ignore",
    )


class StrictInputModel(BaseModel):
    """Base for schemas that accept user input — rejects extra fields."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        extra="forbid",  # <-- crash if unknown fields are sent
    )


class PageParams(AppBaseModel):
    """Pagination parameters — which page and how many results per page."""

    page: int = 1
    page_size: int = 20


class PagedResponse(AppBaseModel, Generic[T]):
    """A paginated list of items.

    Generic[T] means you can plug in any type:
    - PagedResponse[HackathonSummary]  → a paginated list of hackathon cards
    - PagedResponse[NotificationResponse] → a paginated list of notifications
    """

    items: list[T]
    total: int
    page: int
    page_size: int
    total_pages: int


class TimestampMixin(AppBaseModel):
    """Adds created_at and updated_at fields to any response schema."""

    created_at: datetime
    updated_at: Optional[datetime] = None
