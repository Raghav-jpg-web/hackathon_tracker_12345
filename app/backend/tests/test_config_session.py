"""Tests for database configuration and session management."""

import os
import pytest

from hackathon_tracker.config import settings


def test_settings_loads_without_error():
    """Settings can be loaded without raising an error (all fields have defaults)."""
    from hackathon_tracker.config import Settings
    s = Settings()
    assert s is not None
    assert s.APP_ENV in {"development", "testing", "production"}


def test_settings_database_url_default_is_empty():
    """DATABASE_URL defaults to empty string — not accidentally hardcoded."""
    # Only test this if no real env variable is set
    if not os.environ.get("DATABASE_URL"):
        assert settings.DATABASE_URL == ""


def test_settings_database_direct_url_field_exists():
    """DATABASE_DIRECT_URL field must exist for Alembic to work."""
    assert hasattr(settings, "DATABASE_DIRECT_URL"), \
        "DATABASE_DIRECT_URL missing from Settings. Required by Alembic env.py."


def test_settings_no_hardcoded_credentials():
    """Secret fields must default to empty string — never a real credential."""
    assert settings.OPENAI_API_KEY == "" or settings.OPENAI_API_KEY.startswith("sk-") is False or \
        os.environ.get("OPENAI_API_KEY") is not None, \
        "OPENAI_API_KEY appears hardcoded"
    assert settings.RESEND_API_KEY == "" or os.environ.get("RESEND_API_KEY") is not None, \
        "RESEND_API_KEY appears hardcoded"


def test_settings_is_development_property():
    """is_development should be True when APP_ENV=development."""
    from hackathon_tracker.config import Settings
    s = Settings(APP_ENV="development")
    assert s.is_development is True
    assert s.is_production is False


def test_settings_is_production_property():
    """is_production should be True when APP_ENV=production."""
    from hackathon_tracker.config import Settings
    s = Settings(APP_ENV="production")
    assert s.is_production is True
    assert s.is_development is False


def test_settings_invalid_log_level_raises():
    """Invalid LOG_LEVEL should raise ValidationError."""
    from pydantic import ValidationError
    from hackathon_tracker.config import Settings
    with pytest.raises(ValidationError):
        Settings(LOG_LEVEL="VERBOSE")


def test_settings_invalid_app_env_raises():
    """Invalid APP_ENV should raise ValidationError."""
    from pydantic import ValidationError
    from hackathon_tracker.config import Settings
    with pytest.raises(ValidationError):
        Settings(APP_ENV="staging")


def test_init_db_raises_without_database_url(monkeypatch):
    """init_db() should raise ValueError if DATABASE_URL is not set or explicit empty."""
    import hackathon_tracker.database.session as sess_mod

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(sess_mod, "_engine", None)
    monkeypatch.setattr(sess_mod, "_SessionLocal", None)
    monkeypatch.setattr(sess_mod, "_is_dev_fallback", False)

    with pytest.raises(ValueError, match="DATABASE_URL is not configured"):
        sess_mod.init_db()

    # Explicit empty string must also raise even when settings.DATABASE_URL is populated
    monkeypatch.setattr(settings, "DATABASE_URL", "sqlite:///:memory:")
    with pytest.raises(ValueError, match="DATABASE_URL is not configured"):
        sess_mod.init_db(database_url="")


def test_sync_sqlite_schema_adds_columns_missing_from_older_databases(tmp_path):
    """Older SQLite files must gain columns added to the models after creation."""
    from sqlalchemy import create_engine, text

    import hackathon_tracker.database.models  # noqa: F401
    import hackathon_tracker.database.session as sess_mod

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE hackathons (id TEXT PRIMARY KEY, title TEXT NOT NULL)"))
        conn.execute(text("INSERT INTO hackathons (id, title) VALUES ('1', 'Demo')"))

    added = sess_mod.sync_sqlite_schema(engine)
    assert "hackathons.source_updated_at" in added
    assert "hackathons.freshness_status" in added

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT source_updated_at, freshness_status FROM hackathons")
        ).one()
    assert row.source_updated_at is None
    assert row.freshness_status == "possibly_outdated"
    assert sess_mod.sync_sqlite_schema(engine) == []
    engine.dispose()


def test_init_db_with_sqlite_url(monkeypatch):
    """init_db() should succeed with a SQLite URL without leaking module state."""
    import hackathon_tracker.database.session as sess_mod

    monkeypatch.setattr(sess_mod, "_engine", sess_mod._engine)
    monkeypatch.setattr(sess_mod, "_SessionLocal", sess_mod._SessionLocal)
    monkeypatch.setattr(sess_mod, "_is_dev_fallback", sess_mod._is_dev_fallback)

    engine = sess_mod.init_db(database_url="sqlite:///:memory:")
    try:
        assert engine is not None
    finally:
        engine.dispose()
