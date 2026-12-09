"""Abstract Base Connector and HTTP fetcher contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import httpx
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.ingestion.documents.security import (
    SSRFProtectionError,
    SSRFSafeNetworkBackend,
    validate_asset_url,
)
from hackathon_tracker.ingestion.models import RawHackathon

logger = logging.getLogger(__name__)

_ORIGINAL_ASYNC_CLIENT = httpx.AsyncClient
RETRYABLE_HTTP_STATUS_CODES = {429, 500, 502, 503, 504}
REDIRECT_HTTP_STATUS_CODES = {301, 302, 303, 307, 308}


def _should_retry_connector_error(exc: BaseException) -> bool:
    """Retry transient network failures and polite 429/5xx HTTP errors; never retry 403 or SSRF."""
    if isinstance(exc, SSRFProtectionError):
        return False
    if isinstance(exc, (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        return exc.response.status_code in RETRYABLE_HTTP_STATUS_CODES
    return False


def _wait_with_retry_after(retry_state: RetryCallState) -> float:
    """Respect numeric Retry-After headers (capped at 15s), otherwise exponential backoff."""
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        retry_after = exc.response.headers.get("Retry-After")
        if retry_after:
            try:
                seconds = float(retry_after.strip())
                if seconds >= 0:
                    return min(seconds, 15.0)
            except ValueError:
                pass
    return wait_exponential(multiplier=1, min=1, max=10)(retry_state)


class BaseConnector(ABC):
    """Contract that all future platform connectors (Devpost, Devfolio, MLH, etc.) implement."""

    def __init__(
        self,
        name: str,
        base_url: str,
        connector_type: ConnectorType = ConnectorType.API,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
        max_redirects: int = 5,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.name = name
        self.base_url = base_url
        self.connector_type = connector_type
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.max_redirects = max_redirects
        self._transport = transport

    @abstractmethod
    async def fetch(self, limit: Optional[int] = None) -> List[RawHackathon]:
        """Fetch raw hackathons from the target platform."""
        pass

    async def fetch_url_with_retry(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> httpx.Response:
        """Fetch an HTTP/HTTPS endpoint with SSRF validation, bounded redirects, and polite retries."""
        validated_initial_url = validate_asset_url(url)

        default_headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        if headers:
            default_headers.update(headers)

        @retry(
            reraise=True,
            stop=stop_after_attempt(self.max_retries),
            wait=_wait_with_retry_after,
            retry=retry_if_exception(_should_retry_connector_error),
        )
        async def _execute_request() -> httpx.Response:
            client_kwargs: Dict[str, Any] = {
                "timeout": self.timeout_seconds,
                "follow_redirects": False,
            }
            if self._transport is not None:
                client_kwargs["transport"] = self._transport
            elif httpx.AsyncClient is _ORIGINAL_ASYNC_CLIENT:
                transport = httpx.AsyncHTTPTransport(retries=0)
                transport._pool._network_backend = SSRFSafeNetworkBackend()
                client_kwargs["transport"] = transport

            current_url = validated_initial_url
            redirect_count = 0

            async with httpx.AsyncClient(**client_kwargs) as client:
                while True:
                    req_params = params if redirect_count == 0 else None
                    response = await client.get(
                        current_url,
                        headers=default_headers,
                        params=req_params,
                    )
                    if response.status_code in REDIRECT_HTTP_STATUS_CODES:
                        redirect_count += 1
                        if redirect_count > self.max_redirects:
                            raise SSRFProtectionError(
                                f"Too many redirects ({redirect_count} > {self.max_redirects}) for '{current_url}'."
                            )
                        location = response.headers.get("Location")
                        if not location:
                            raise SSRFProtectionError(
                                f"HTTP {response.status_code} redirect missing 'Location' header."
                            )
                        next_url = urljoin(current_url, location)
                        current_url = validate_asset_url(next_url)
                        continue

                    if response.status_code == 429:
                        logger.warning("Rate limit hit on %s. Backing off.", current_url)
                    response.raise_for_status()
                    return response

        return await _execute_request()
