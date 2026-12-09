"""Tests for Docling and OCR document/image extraction, security, and asset handling.

Covers:
- PDF extraction
- Image extraction / OCR
- Pydantic validation of extracted results
- Missing or unreadable files handling
- Unsupported file types rejection
- Oversized file rejection
- Duplicate unchanged asset skipping via SHA-256 hashing
- Conflicting extracted information handling
- Safe handling of asset references and anti-SSRF protections
"""

from datetime import datetime, timezone
import os
from pathlib import Path
import pytest
import tempfile
import uuid

from hackathon_tracker.database.models.enums import (
    AssetProcessingStatus,
    AssetType,
    EventStatus,
    ExtractionMethod,
    ParticipationMode,
    RegistrationStatus,
    VerificationStatus,
)
from hackathon_tracker.database.models.extraction import ExtractionRecord
from hackathon_tracker.database.models.hackathon import Hackathon
from hackathon_tracker.database.models.source import HackathonAsset
from hackathon_tracker.ingestion.documents.security import (
    compute_sha256,
    safe_fetch_asset,
    validate_asset_url,
    validate_file_signature,
    FileTooLargeError,
    InvalidFileSignatureError,
    SSRFProtectionError,
)
from hackathon_tracker.ingestion.documents.service import DocumentProcessingService
from hackathon_tracker.ingestion.extractors.docling_extractor import DoclingDocumentExtractor


# ─────────────────────────────────────────────────────────────
# 1. Anti-SSRF & Asset URL Validation Tests
# ─────────────────────────────────────────────────────────────

def test_validate_asset_url_accepts_valid_public_https():
    """Valid public HTTPS URLs must be accepted."""
    url = "https://93.184.215.14/assets/poster.pdf"
    assert validate_asset_url(url) == url


def test_validate_asset_url_blocks_localhost():
    """Localhost and loopback IPs must be blocked to prevent internal probing."""
    with pytest.raises(SSRFProtectionError):
        validate_asset_url("http://localhost:8000/poster.pdf")

    with pytest.raises(SSRFProtectionError):
        validate_asset_url("http://127.0.0.1:8000/secret.pdf")

    with pytest.raises(SSRFProtectionError):
        validate_asset_url("http://[::1]:8000/secret.pdf")


def test_validate_asset_url_blocks_cloud_metadata():
    """Cloud instance metadata (169.254.169.254) must be blocked."""
    with pytest.raises(SSRFProtectionError):
        validate_asset_url("http://169.254.169.254/latest/meta-data/")


def test_validate_asset_url_blocks_non_http_schemes():
    """Dangerous schemes (file://, ftp://, gopher://) must be rejected."""
    with pytest.raises(SSRFProtectionError):
        validate_asset_url("file:///etc/passwd")

    with pytest.raises(SSRFProtectionError):
        validate_asset_url("ftp://ftp.example.com/poster.pdf")


def test_validate_asset_url_blocks_ipv4_mapped_ipv6():
    """IPv4-mapped IPv6 loopback and private ranges must be blocked."""
    with pytest.raises(SSRFProtectionError):
        validate_asset_url("http://[::ffff:127.0.0.1]/secret.pdf")

    with pytest.raises(SSRFProtectionError):
        validate_asset_url("http://[::ffff:169.254.169.254]/meta-data")


@pytest.mark.asyncio
async def test_safe_fetch_asset_blocks_malicious_redirect():
    """If an asset download redirects to an internal/loopback IP, it must be intercepted and rejected."""
    import httpx

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    with pytest.raises(SSRFProtectionError, match="link-local / cloud metadata"):
        await safe_fetch_asset("https://93.184.215.14/poster.pdf", client=client)


@pytest.mark.asyncio
async def test_safe_fetch_asset_blocks_dns_rebinding_attack(monkeypatch):
    """A hostname that passes initial validation but rebinds to a private IP at connection time must be blocked."""
    import socket

    # Simulate DNS rebinding:
    # Call 1 (pre-validation): returns public IP (93.184.215.14)
    # Subsequent calls (connect_tcp): rebinds to internal cloud metadata IP (169.254.169.254)
    dns_call_count = 0

    def rebinding_getaddrinfo(host, port, *args, **kwargs):
        nonlocal dns_call_count
        dns_call_count += 1
        if dns_call_count == 1:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", port or 80))]
        else:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port or 80))]

    monkeypatch.setattr(socket, "getaddrinfo", rebinding_getaddrinfo)

    with pytest.raises(SSRFProtectionError, match="link-local / cloud metadata"):
        await safe_fetch_asset("http://rebind.attacker.com/poster.pdf")

    assert dns_call_count >= 2, f"Expected at least 2 DNS queries (validation + connection), got {dns_call_count}"


# ─────────────────────────────────────────────────────────────
# 2. Magic Byte & File Signature Validation Tests
# ─────────────────────────────────────────────────────────────

def test_validate_file_signature_pdf():
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    assert validate_file_signature(pdf_bytes) == "application/pdf"


def test_validate_file_signature_png():
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    assert validate_file_signature(png_bytes) == "image/png"


def test_validate_file_signature_jpeg():
    jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF"
    assert validate_file_signature(jpeg_bytes) == "image/jpeg"


def test_validate_file_signature_webp():
    webp_bytes = b"RIFF\x20\x00\x00\x00WEBPVP8 "
    assert validate_file_signature(webp_bytes) == "image/webp"


def test_validate_file_signature_rejects_unsupported_format():
    """Executable or text files masked with .pdf extension must be rejected."""
    fake_exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00"
    with pytest.raises(InvalidFileSignatureError):
        validate_file_signature(fake_exe)


# ─────────────────────────────────────────────────────────────
# 3. Document Extraction & Field Parsing Tests
# ─────────────────────────────────────────────────────────────

SAMPLE_DOCUMENT_TEXT = """
# Global AI Hackathon 2026
Join the ultimate artificial intelligence competition.
Registration Deadline: October 10, 2026
Event Dates: October 15, 2026 - October 17, 2026
Venue: San Francisco, USA (In-Person)
Team Size: 2 to 4 members
Total Prizes: $50,000 in prizes
Eligibility: Open to all university students and developers
Register at: https://globalai2026.example.com/register
"""


def test_docling_extractor_parses_sample_text():
    extractor = DoclingDocumentExtractor(use_ocr=False)
    extracted, confidence = extractor._parse_document_text(
        SAMPLE_DOCUMENT_TEXT, source_url="https://example.com/poster.pdf"
    )

    assert extracted.title == "Global AI Hackathon 2026"
    assert extracted.registration_deadline_str == "October 10, 2026"
    assert extracted.start_date_str == "October 15, 2026"
    assert extracted.end_date_str == "October 17, 2026"
    assert extracted.mode_str == "offline"
    assert extracted.city_str == "San Francisco"
    assert extracted.country_str == "USA"
    assert extracted.min_team_size == 2
    assert extracted.max_team_size == 4
    assert extracted.prize_pool_str == "$50,000 in prizes"
    assert extracted.registration_url == "https://globalai2026.example.com/register"
    assert extracted.eligibility_text == "Open to all university students and developers"
    assert confidence >= 0.85


def test_docling_extractor_preserves_null_for_missing_fields():
    """Missing fields in sparse documents must remain None rather than invented."""
    extractor = DoclingDocumentExtractor(use_ocr=False)
    sparse_text = "Climate Hackathon\nComing soon in 2027"
    extracted, confidence = extractor._parse_document_text(sparse_text, source_url="https://example.com")

    assert extracted.title == "Climate Hackathon"
    assert extracted.registration_deadline_str is None
    assert extracted.prize_pool_str is None
    assert extracted.min_team_size is None
    assert extracted.registration_url is None


def test_docling_extractor_missing_file_raises_error():
    extractor = DoclingDocumentExtractor(use_ocr=False)
    with pytest.raises(FileNotFoundError):
        extractor.extract_from_file("non_existent_file_path.pdf")


# ─────────────────────────────────────────────────────────────
# 4. Service Processing, Conflict Handling & Duplicate Detection
# ─────────────────────────────────────────────────────────────

class MockDoclingExtractor(DoclingDocumentExtractor):
    """Test extractor providing deterministic document text without requiring live OCR model downloads."""
    def __init__(self, sample_text: str):
        super().__init__(use_ocr=False)
        self.sample_text = sample_text

    def _convert_to_markdown_or_text(self, file_path: Path) -> str:
        return self.sample_text


def test_service_processes_pdf_asset(session):
    """End-to-end processing of a local PDF asset via DocumentProcessingService."""
    hackathon = Hackathon(
        title="AI Summit 2026",
        slug="ai-summit-2026",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
        participation_mode=ParticipationMode.OFFLINE,
    )
    session.add(hackathon)
    session.commit()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4\n" + SAMPLE_DOCUMENT_TEXT.encode("utf-8"))
        tmp_path = f.name

    try:
        asset = HackathonAsset(
            hackathon_id=hackathon.id,
            asset_type=AssetType.PDF.value,
            source_url="https://example.com/assets/ai-summit.pdf",
            storage_path=tmp_path,
            is_processed=False,
            processing_status=AssetProcessingStatus.PENDING.value,
        )
        session.add(asset)
        session.commit()

        service = DocumentProcessingService(extractor=MockDoclingExtractor(SAMPLE_DOCUMENT_TEXT))
        record = service.process_asset(session, asset.id)

        assert record is not None
        assert record.hackathon_id == hackathon.id
        assert record.had_conflicts is False
        assert record.processing_time_ms is not None

        updated_asset = session.query(HackathonAsset).filter_by(id=asset.id).first()
        assert updated_asset.is_processed is True
        assert updated_asset.processing_status == AssetProcessingStatus.COMPLETED.value
        assert updated_asset.mime_type == "application/pdf"
        assert updated_asset.asset_metadata["sha256_hash"] == compute_sha256(Path(tmp_path).read_bytes())

    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_service_detects_duplicate_unchanged_asset(session):
    """If an asset with the exact same content hash already exists, duplicate processing is skipped."""
    hackathon = Hackathon(
        title="Dedup Hackathon",
        slug="dedup-hackathon",
        registration_status=RegistrationStatus.OPEN,
        event_status=EventStatus.UPCOMING,
    )
    session.add(hackathon)
    session.commit()

    content = b"%PDF-1.4\nSome sample hackathon content\n"
    file_hash = compute_sha256(content)

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(content)
        tmp_path = f.name

    try:
        asset1 = HackathonAsset(
            hackathon_id=hackathon.id,
            asset_type=AssetType.PDF.value,
            source_url="https://example.com/doc1.pdf",
            storage_path=tmp_path,
            is_processed=True,
            processing_status=AssetProcessingStatus.COMPLETED.value,
            asset_metadata={"sha256_hash": file_hash},
        )
        asset2 = HackathonAsset(
            hackathon_id=hackathon.id,
            asset_type=AssetType.PDF.value,
            source_url="https://example.com/doc2.pdf",
            storage_path=tmp_path,
            is_processed=False,
            processing_status=AssetProcessingStatus.PENDING.value,
        )
        session.add_all([asset1, asset2])
        session.commit()

        service = DocumentProcessingService()
        record = service.process_asset(session, asset2.id)

        assert record.extracted_data.get("status") == "skipped"
        updated_asset2 = session.query(HackathonAsset).filter_by(id=asset2.id).first()
        assert updated_asset2.processing_status == AssetProcessingStatus.SKIPPED.value

    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_service_flags_conflicting_extracted_information(session):
    """When document data conflicts with verified hackathon data, it must NOT overwrite silently
    and must flag the conflict in ExtractionRecord and Hackathon.verification_status."""
    hackathon = Hackathon(
        title="Conflict Test Hackathon",
        slug="conflict-test-hackathon",
        registration_deadline=datetime(2026, 10, 1, 23, 59, 59, tzinfo=timezone.utc),
        is_timezone_known=True,
        participation_mode=ParticipationMode.ONLINE,
        verification_status=VerificationStatus.VERIFIED,
    )
    session.add(hackathon)
    session.commit()

    conflicting_text = (
        "%PDF-1.4\n# Conflict Test Hackathon\n"
        "Registration Deadline: 2026-11-15T23:59:59Z\n"
        "Venue: In-Person Offline Conference Center\n"
    )

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(conflicting_text.encode("utf-8"))
        tmp_path = f.name

    try:
        asset = HackathonAsset(
            hackathon_id=hackathon.id,
            asset_type=AssetType.PDF.value,
            source_url="https://example.com/conflicting.pdf",
            storage_path=tmp_path,
            is_processed=False,
            processing_status=AssetProcessingStatus.PENDING.value,
        )
        session.add(asset)
        session.commit()

        service = DocumentProcessingService(extractor=MockDoclingExtractor(conflicting_text))
        record = service.process_asset(session, asset.id)

        assert record.had_conflicts is True
        assert "registration_deadline" in record.conflict_details
        assert "participation_mode" in record.conflict_details

        updated_hackathon = session.query(Hackathon).filter_by(id=hackathon.id).first()
        assert updated_hackathon.registration_deadline.month == 10
        assert updated_hackathon.registration_deadline.day == 1
        assert updated_hackathon.verification_status == VerificationStatus.CONFLICTED

    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_service_rejects_oversized_file(session):
    """Files exceeding max_file_size_bytes must raise FileTooLargeError."""
    hackathon = Hackathon(
        title="Large File Hackathon",
        slug="large-file-hackathon",
    )
    session.add(hackathon)
    session.commit()

    service = DocumentProcessingService(max_file_size_bytes=100)

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4\n" + b"X" * 500)
        tmp_path = f.name

    try:
        asset = HackathonAsset(
            hackathon_id=hackathon.id,
            asset_type=AssetType.PDF.value,
            source_url="https://example.com/large.pdf",
            storage_path=tmp_path,
            is_processed=False,
            processing_status=AssetProcessingStatus.PENDING.value,
        )
        session.add(asset)
        session.commit()

        with pytest.raises(FileTooLargeError):
            service.process_asset(session, asset.id)

        updated_asset = session.query(HackathonAsset).filter_by(id=asset.id).first()
        assert updated_asset.processing_status == AssetProcessingStatus.FAILED.value

    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_service_processes_image_asset(session):
    """Verify that an image asset (PNG poster) is processed safely and updates metadata."""
    hackathon = Hackathon(
        title="Poster Hackathon",
        slug="poster-hackathon",
    )
    session.add(hackathon)
    session.commit()

    png_content = b"\x89PNG\r\n\x1a\n" + SAMPLE_DOCUMENT_TEXT.encode("utf-8")
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(png_content)
        tmp_path = f.name

    try:
        asset = HackathonAsset(
            hackathon_id=hackathon.id,
            asset_type=AssetType.POSTER.value,
            source_url="https://example.com/poster.png",
            storage_path=tmp_path,
            is_processed=False,
            processing_status=AssetProcessingStatus.PENDING.value,
        )
        session.add(asset)
        session.commit()

        service = DocumentProcessingService(extractor=MockDoclingExtractor(SAMPLE_DOCUMENT_TEXT))
        record = service.process_asset(session, asset.id)

        assert record is not None
        assert record.had_conflicts is False

        updated_asset = session.query(HackathonAsset).filter_by(id=asset.id).first()
        assert updated_asset.is_processed is True
        assert updated_asset.mime_type == "image/png"
        assert updated_asset.processing_status == AssetProcessingStatus.COMPLETED.value
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
