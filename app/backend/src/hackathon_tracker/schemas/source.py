"""Pydantic schemas for Source, HackathonSource, and HackathonAsset."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import AliasChoices, Field

from hackathon_tracker.database.models.enums import (
    AssetProcessingStatus,
    AssetType,
    ConnectorType,
    SourceHealthStatus,
)
from hackathon_tracker.schemas.common import AppBaseModel, StrictInputModel, UUIDType


class SourceCreate(StrictInputModel):
    name: str = Field(..., min_length=1, max_length=200)
    slug: str = Field(..., min_length=1, max_length=100)
    base_url: str
    description: Optional[str] = None
    connector_type: ConnectorType
    is_active: bool = True
    metadata: Optional[dict] = None


class SourceResponse(AppBaseModel):
    id: UUIDType
    name: str
    slug: str
    base_url: str
    description: Optional[str] = None
    connector_type: ConnectorType
    is_active: bool
    health_status: SourceHealthStatus = SourceHealthStatus.UNKNOWN
    last_success_at: Optional[datetime] = None
    last_failure_at: Optional[datetime] = None
    consecutive_failures: int = 0
    last_http_status: Optional[int] = None
    last_error: Optional[str] = None
    metadata: Optional[dict] = Field(
        default=None, validation_alias=AliasChoices("source_metadata", "metadata")
    )
    created_at: datetime
    updated_at: datetime


class HackathonSourceResponse(AppBaseModel):
    id: UUIDType
    hackathon_id: UUIDType
    source_id: UUIDType
    external_id: Optional[str] = None
    source_url: Optional[str] = None
    last_seen_at: datetime
    created_at: datetime


class HackathonAssetResponse(AppBaseModel):
    id: UUIDType
    hackathon_id: UUIDType
    asset_type: AssetType
    source_url: str
    storage_path: Optional[str] = None
    file_size_bytes: Optional[int] = None
    mime_type: Optional[str] = None
    is_processed: bool
    processing_status: AssetProcessingStatus
    created_at: datetime
    updated_at: datetime
