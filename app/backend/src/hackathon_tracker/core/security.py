"""Security dependencies and authentication utilities.

The application has a single owner. Owner-protected routes verify
the secret `OWNER_API_KEY` passed via `X-Owner-Key` header or
`Authorization: Bearer <key>`.
"""

import hmac
from typing import Optional

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from hackathon_tracker.config import settings

api_key_header = APIKeyHeader(name="X-Owner-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)


def verify_owner_api_key(
    header_key: Optional[str] = Security(api_key_header),
    bearer_creds: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
) -> bool:
    """Dependency that ensures the caller provides the valid owner secret.

    Supports either:
    1. Header: `X-Owner-Key: <secret>`
    2. Header: `Authorization: Bearer <secret>`
    """
    configured_key = settings.OWNER_API_KEY
    if not configured_key:
        # If owner API key is not configured, owner endpoints are strictly locked
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Owner access is not configured on this server.",
        )

    provided_key: Optional[str] = header_key or (
        bearer_creds.credentials if bearer_creds else None
    )

    if not provided_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing owner credentials. Provide X-Owner-Key header or Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Constant-time comparison to protect against timing attacks
    if not hmac.compare_digest(provided_key, configured_key):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid owner credentials.",
        )

    return True
