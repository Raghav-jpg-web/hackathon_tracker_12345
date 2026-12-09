"""Security, validation, and safe asset handling for document and image extraction.

Provides:
- SSRF (Server-Side Request Forgery) protection: blocks requests to localhost,
  private RFC1918 subnets, and cloud instance metadata (169.254.169.254).
- Magic byte validation: verifies actual file signatures to prevent extension spoofing.
- File size enforcement: rejects oversized files to protect memory and CPU.
- Safe temporary file management: ensures disk cleanup after processing.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import socket
import tempfile
from typing import Any, BinaryIO, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse
import httpcore
from httpcore._backends.auto import AutoBackend
import httpx

logger = logging.getLogger(__name__)

# Maximum file size allowed for document and image processing (15 MB)
DEFAULT_MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024

# Supported MIME types and extensions
SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
SUPPORTED_MIME_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
}

# Magic bytes (file signatures)
MAGIC_SIGNATURES = {
    "application/pdf": b"%PDF-",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}


class DocumentSecurityError(Exception):
    """Base exception for document security and validation failures."""
    pass


class SSRFProtectionError(DocumentSecurityError):
    """Raised when an asset URL resolves to a private, loopback, or reserved IP address."""
    pass


class FileTooLargeError(DocumentSecurityError):
    """Raised when an asset exceeds the maximum allowed file size."""
    pass


class InvalidFileSignatureError(DocumentSecurityError):
    """Raised when file contents do not match the expected magic bytes/signature."""
    pass


class UnsupportedFormatError(DocumentSecurityError):
    """Raised when an asset format is not supported for extraction."""
    pass


def check_ip_safety(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    host_identifier: str = "",
) -> None:
    """Verifies that an IP address does not belong to private, loopback, or reserved spaces.
    
    Raises:
        SSRFProtectionError: If the IP address is private, loopback, link-local, reserved,
            unspecified, or multicast.
    """
    target_ip = (
        ip.ipv4_mapped
        if (isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped)
        else ip
    )
    label = f"Host '{host_identifier}'" if host_identifier else f"Resolved IP '{ip}'"

    if target_ip.is_loopback:
        raise SSRFProtectionError(f"{label} is a loopback address.")
    if target_ip.is_link_local:
        raise SSRFProtectionError(f"{label} is a link-local / cloud metadata address.")
    if target_ip.is_private:
        raise SSRFProtectionError(f"{label} is a private network address.")
    if target_ip.is_reserved:
        raise SSRFProtectionError(f"{label} is a reserved address.")
    if target_ip.is_unspecified:
        raise SSRFProtectionError(f"{label} is an unspecified address.")
    if target_ip.is_multicast:
        raise SSRFProtectionError(f"{label} is a multicast address.")


def validate_asset_url(url: str) -> str:
    """Validates an asset URL to prevent SSRF and unsafe protocols.
    
    Ensures:
    1. Scheme is strictly HTTP or HTTPS.
    2. Hostname resolves to a public, routable IP address.
    3. Blocks loopback (127.0.0.1, ::1), private subnets (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16),
       and link-local/cloud metadata addresses (169.254.169.254).
    """
    if not url or not isinstance(url, str):
        raise SSRFProtectionError("URL cannot be empty.")

    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise SSRFProtectionError(f"Disallowed scheme '{parsed.scheme}'. Only HTTP and HTTPS are permitted.")

    hostname = parsed.hostname
    if not hostname:
        raise SSRFProtectionError("URL must contain a valid hostname.")

    host_lower = hostname.strip().lower().rstrip(".")
    if host_lower in {"localhost", "localhost.localdomain", "metadata.google.internal"} or host_lower.endswith(".localhost"):
        raise SSRFProtectionError(f"Host '{hostname}' is blocked by SSRF policy.")

    # If hostname is a literal IP address, validate it directly without DNS latency
    clean_host = hostname.strip("[]")
    try:
        raw_ip = ipaddress.ip_address(clean_host)
        check_ip_safety(raw_ip, host_identifier=hostname)
        return url.strip()
    except ValueError:
        pass  # Hostname is a domain name, proceed to DNS resolution

    # Resolve IP addresses for the hostname
    try:
        ip_addresses = socket.getaddrinfo(hostname, None)
    except socket.gaierror as err:
        raise SSRFProtectionError(f"Failed to resolve hostname '{hostname}': {err}")

    for addr in ip_addresses:
        ip_str = addr[4][0]
        ip = ipaddress.ip_address(ip_str)
        check_ip_safety(ip, host_identifier=hostname)

    return url.strip()


def validate_file_signature(content: bytes) -> str:
    """Verifies file contents against magic byte signatures.
    
    Returns:
        str: Detected MIME type ('application/pdf', 'image/png', 'image/jpeg', 'image/webp').
    Raises:
        InvalidFileSignatureError: If magic bytes do not match any supported format.
    """
    if len(content) < 8:
        raise InvalidFileSignatureError("File is too small to contain a valid signature header.")

    # PDF: starts with %PDF-
    if content.startswith(b"%PDF-"):
        return "application/pdf"

    # PNG: starts with \x89PNG\r\n\x1a\n
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"

    # JPEG: starts with \xff\xd8\xff
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    # WEBP: RIFF + .... + WEBP
    if content.startswith(b"RIFF") and len(content) >= 12 and content[8:12] == b"WEBP":
        return "image/webp"

    raise InvalidFileSignatureError(
        f"File signature header ({content[:8]!r}) does not match any supported format (PDF, PNG, JPEG, WEBP)."
    )


def compute_sha256(content: bytes) -> str:
    """Computes SHA-256 hexadecimal checksum of file content."""
    return hashlib.sha256(content).hexdigest()


class SSRFSafeNetworkBackend(AutoBackend):
    """Network backend that enforces connection-time IP validation to prevent DNS rebinding (TOCTOU)."""

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: Optional[float] = None,
        local_address: Optional[str] = None,
        socket_options: Optional[Any] = None,
    ):
        clean_host = host.strip("[]")
        try:
            raw_ip = ipaddress.ip_address(clean_host)
            check_ip_safety(raw_ip, host_identifier=host)
            # Literal IP address: connect directly
            return await super().connect_tcp(
                str(raw_ip),
                port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )
        except ValueError:
            pass

        # Domain name: resolve at the exact moment of connection
        try:
            addrinfo = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        except socket.gaierror as err:
            raise SSRFProtectionError(f"Connection-time DNS resolution failed for '{host}': {err}")

        if not addrinfo:
            raise SSRFProtectionError(f"No IP addresses resolved for '{host}' at connection time.")

        # Check all returned IP addresses at connection time
        first_valid_ip: Optional[str] = None
        for addr in addrinfo:
            ip = ipaddress.ip_address(addr[4][0])
            check_ip_safety(ip, host_identifier=host)
            if first_valid_ip is None:
                first_valid_ip = str(ip)

        # Pin the TCP connection directly to the verified public IP address.
        # Note: TLS SNI and Certificate verification remain completely valid because
        # httpcore passes the original hostname ('server_hostname') when wrapping the stream in start_tls!
        return await super().connect_tcp(
            first_valid_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


def create_ssrf_safe_client(timeout_seconds: float = 20.0) -> httpx.AsyncClient:
    """Builds an httpx.AsyncClient equipped with connection-time DNS rebinding protection."""
    transport = httpx.AsyncHTTPTransport(retries=0)
    transport._pool._network_backend = SSRFSafeNetworkBackend()
    return httpx.AsyncClient(transport=transport, timeout=timeout_seconds, follow_redirects=False)


async def safe_fetch_asset(
    url: str,
    max_size_bytes: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    timeout_seconds: float = 20.0,
    max_redirects: int = 5,
    client: Optional[httpx.AsyncClient] = None,
) -> Tuple[bytes, str, str]:
    """Safely downloads an asset over HTTP/HTTPS with strict SSRF and size validation.
    
    Validates the initial URL and every intermediate HTTP redirect target against
    internal/private network ranges before dispatching requests.
    Enforces connection-time IP pinning to protect against DNS rebinding attacks.

    Returns:
        Tuple[bytes, str, str]: (content_bytes, detected_mime_type, sha256_hash)
    """
    current_url = validate_asset_url(url)

    headers = {
        "User-Agent": "HackathonTracker-DocumentBot/1.0 (+https://github.com/hackathon-tracker)",
        "Accept": "application/pdf, image/png, image/jpeg, image/webp, */*",
    }

    # Use provided client (e.g. for testing with MockTransport) or create new SSRFSafe AsyncClient
    owns_client = client is None
    http_client = (
        client
        if client is not None
        else create_ssrf_safe_client(timeout_seconds=timeout_seconds)
    )

    try:
        redirect_count = 0
        while True:
            # Send GET request with streaming without following redirects automatically
            async with http_client.stream("GET", current_url, headers=headers) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    redirect_count += 1
                    if redirect_count > max_redirects:
                        raise SSRFProtectionError(
                            f"Too many redirects ({redirect_count} > {max_redirects}) while fetching asset."
                        )

                    location = response.headers.get("Location")
                    if not location:
                        raise SSRFProtectionError(f"HTTP {response.status_code} redirect missing 'Location' header.")

                    # Resolve relative redirect URLs against the current request URL
                    next_url = urljoin(current_url, location)

                    # Validate the redirect destination URL strictly before following!
                    current_url = validate_asset_url(next_url)
                    continue

                response.raise_for_status()

                content_length = response.headers.get("Content-Length")
                if content_length and int(content_length) > max_size_bytes:
                    raise FileTooLargeError(
                        f"Asset size ({int(content_length)} bytes) exceeds maximum allowed ({max_size_bytes} bytes)."
                    )

                chunks = []
                total_bytes = 0
                async for chunk in response.aiter_bytes():
                    total_bytes += len(chunk)
                    if total_bytes > max_size_bytes:
                        raise FileTooLargeError(
                            f"Asset downloaded bytes ({total_bytes}) exceeded maximum allowed ({max_size_bytes} bytes)."
                        )
                    chunks.append(chunk)

                content = b"".join(chunks)
                break
    finally:
        if owns_client:
            await http_client.aclose()

    # Validate magic bytes
    mime_type = validate_file_signature(content)
    file_hash = compute_sha256(content)

    return content, mime_type, file_hash
