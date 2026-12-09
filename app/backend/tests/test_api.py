"""Tests for FastAPI backend foundation, routing, security, and error handling."""

import os
import pytest
from fastapi.testclient import TestClient

from hackathon_tracker.config import settings
from hackathon_tracker.database.models.source import Source
from hackathon_tracker.database.models.enums import ConnectorType
from hackathon_tracker.database.session import get_session
from hackathon_tracker.main import app


@pytest.fixture(scope="function")
def client(engine):
    """Test client for FastAPI app with initialized SQLite tables."""
    with TestClient(app) as c:
        yield c


# ─────────────────────────────────────────────────────────────
# 1. Root & Documentation Endpoints
# ─────────────────────────────────────────────────────────────

def test_root_endpoint(client):
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Hackathon Tracker API"
    assert data["status"] == "operational"


def test_openapi_json_available(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert "paths" in schema
    assert "/api/v1/health" in schema["paths"]
    assert "/api/v1/sources" in schema["paths"]


def test_docs_swagger_ui_available(client):
    response = client.get("/docs")
    assert response.status_code == 200
    assert "swagger-ui" in response.text.lower()


def test_redoc_available(client):
    response = client.get("/redoc")
    assert response.status_code == 200
    assert "redoc" in response.text.lower()


# ─────────────────────────────────────────────────────────────
# 2. Health Endpoints
# ─────────────────────────────────────────────────────────────

def test_health_endpoint(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "hackathon-tracker-api"
    assert "timestamp" in data


def test_database_health_endpoint_unconfigured(client, monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    response = client.get("/api/v1/health/database")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "unverified"
    assert data["database"] == "not_configured"


def test_database_health_endpoint_connected(client, monkeypatch, engine):
    # Point DATABASE_URL to our SQLite test fixture engine url
    monkeypatch.setattr(settings, "DATABASE_URL", str(engine.url))
    from hackathon_tracker.database import session as sess_module
    monkeypatch.setattr(sess_module, "_engine", engine)

    response = client.get("/api/v1/health/database")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "connected"


# ─────────────────────────────────────────────────────────────
# 3. Sources Endpoint & Session Dependency
# ─────────────────────────────────────────────────────────────

def test_sources_endpoint_empty(client, session):
    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session
    try:
        response = client.get("/api/v1/sources")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_sources_endpoint_returns_active_sources(client, session):
    source1 = Source(
        name="Devpost",
        slug="devpost",
        base_url="https://devpost.com",
        connector_type=ConnectorType.HTML.value,
        is_active=True,
    )
    source2 = Source(
        name="Inactive Source",
        slug="inactive-source",
        base_url="https://inactive.com",
        connector_type=ConnectorType.API.value,
        is_active=False,
    )
    session.add_all([source1, source2])
    session.commit()

    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session
    try:
        response = client.get("/api/v1/sources")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["slug"] == "devpost"
    finally:
        app.dependency_overrides.pop(get_session, None)


# ─────────────────────────────────────────────────────────────
# 4. Security & Owner Protection
# ─────────────────────────────────────────────────────────────

def test_owner_route_missing_credentials(client, monkeypatch):
    monkeypatch.setattr(settings, "OWNER_API_KEY", "test-secret-key-1234")
    response = client.get("/api/v1/owner/status")
    assert response.status_code == 401
    assert "Missing owner credentials" in response.json()["error"]["message"]


def test_owner_route_invalid_key(client, monkeypatch):
    monkeypatch.setattr(settings, "OWNER_API_KEY", "test-secret-key-1234")
    response = client.get(
        "/api/v1/owner/status",
        headers={"X-Owner-Key": "wrong-secret"},
    )
    assert response.status_code == 403
    assert "Invalid owner credentials" in response.json()["error"]["message"]


def test_owner_route_valid_header_key(client, monkeypatch):
    monkeypatch.setattr(settings, "OWNER_API_KEY", "test-secret-key-1234")
    response = client.get(
        "/api/v1/owner/status",
        headers={"X-Owner-Key": "test-secret-key-1234"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["access"] == "granted"
    assert data["role"] == "owner"


def test_owner_route_valid_bearer_token(client, monkeypatch):
    monkeypatch.setattr(settings, "OWNER_API_KEY", "test-secret-key-1234")
    response = client.get(
        "/api/v1/owner/status",
        headers={"Authorization": "Bearer test-secret-key-1234"},
    )
    assert response.status_code == 200
    assert response.json()["access"] == "granted"


def test_owner_route_unconfigured_lock(client, monkeypatch):
    monkeypatch.setattr(settings, "OWNER_API_KEY", "")
    response = client.get(
        "/api/v1/owner/status",
        headers={"X-Owner-Key": "any-key"},
    )
    assert response.status_code == 503
    assert "Owner access is not configured" in response.json()["error"]["message"]


# ─────────────────────────────────────────────────────────────
# 5. Security Headers & CORS
# ─────────────────────────────────────────────────────────────

def test_security_headers_present(client):
    response = client.get("/api/v1/health")
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("X-Frame-Options") == "DENY"
    assert response.headers.get("X-XSS-Protection") == "1; mode=block"


def test_cors_preflight(client):
    response = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"


# ─────────────────────────────────────────────────────────────
# 6. Error Formatting
# ─────────────────────────────────────────────────────────────

def test_404_formatted_consistently(client):
    response = client.get("/api/v1/nonexistent-route")
    assert response.status_code == 404
    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == 404
    assert "Not Found" in data["error"]["message"]
