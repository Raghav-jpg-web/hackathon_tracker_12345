"""In-memory rate limiter dependency for API endpoint abuse protection.

Uses a thread-safe sliding window algorithm without requiring Redis or Celery.
"""

from __future__ import annotations

from collections import defaultdict
import threading
import time
from typing import Dict, List

from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter per client identifier."""

    def __init__(self, requests_per_minute: int = 120, window_seconds: int = 60):
        self.requests_per_minute = requests_per_minute
        self.window_seconds = window_seconds
        self._requests: Dict[str, List[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def check(self, key: str) -> bool:
        """Returns True if request is allowed, False if rate limit exceeded."""
        now = time.time()
        window_start = now - self.window_seconds

        with self._lock:
            # Filter timestamps inside window
            timestamps = [ts for ts in self._requests[key] if ts > window_start]
            if len(timestamps) >= self.requests_per_minute:
                self._requests[key] = timestamps
                return False

            timestamps.append(now)
            self._requests[key] = timestamps
            return True

    def reset(self) -> None:
        """Resets all tracked requests (for testing)."""
        with self._lock:
            self._requests.clear()


# Default limiter instances
default_api_rate_limiter = SlidingWindowRateLimiter(requests_per_minute=120, window_seconds=60)


def rate_limit_dependency(request: Request) -> None:
    """FastAPI dependency enforcing rate limits per client IP or key."""
    # Identify client by forward header or direct client IP
    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else "127.0.0.1")
    )
    if not default_api_rate_limiter.check(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending more requests.",
        )
