"""Documents package for safe asset handling and Docling extraction."""

from hackathon_tracker.ingestion.documents.security import (
    compute_sha256,
    safe_fetch_asset,
    validate_asset_url,
    validate_file_signature,
    DEFAULT_MAX_FILE_SIZE_BYTES,
    DocumentSecurityError,
    FileTooLargeError,
    InvalidFileSignatureError,
    SSRFProtectionError,
    UnsupportedFormatError,
)
from hackathon_tracker.ingestion.documents.service import DocumentProcessingService

__all__ = [
    "compute_sha256",
    "safe_fetch_asset",
    "validate_asset_url",
    "validate_file_signature",
    "DEFAULT_MAX_FILE_SIZE_BYTES",
    "DocumentSecurityError",
    "FileTooLargeError",
    "InvalidFileSignatureError",
    "SSRFProtectionError",
    "UnsupportedFormatError",
    "DocumentProcessingService",
]
