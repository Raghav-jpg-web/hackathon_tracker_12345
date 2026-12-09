"""Tests for Alembic migration configuration."""

import os
import sys


def test_alembic_ini_exists():
    """alembic.ini must exist at app/backend/alembic.ini."""
    ini_path = os.path.join(
        os.path.dirname(__file__), "..", "alembic.ini"
    )
    assert os.path.isfile(ini_path), "alembic.ini not found"


def test_alembic_env_py_exists():
    """migrations/env.py must exist."""
    env_path = os.path.join(
        os.path.dirname(__file__), "..", "migrations", "env.py"
    )
    assert os.path.isfile(env_path), "migrations/env.py not found"


def test_alembic_versions_dir_exists():
    """migrations/versions/ must exist."""
    versions_dir = os.path.join(
        os.path.dirname(__file__), "..", "migrations", "versions"
    )
    assert os.path.isdir(versions_dir), "migrations/versions/ not found"


def test_alembic_initial_migration_exists():
    """An initial migration .py file must exist in migrations/versions/."""
    versions_dir = os.path.join(
        os.path.dirname(__file__), "..", "migrations", "versions"
    )
    migration_files = [
        f for f in os.listdir(versions_dir)
        if f.endswith(".py") and f != "__init__.py"
    ]
    assert len(migration_files) >= 1, (
        "No migration files found in migrations/versions/. "
        "Run: uv run alembic revision --autogenerate -m 'initial_schema'"
    )


def test_alembic_migration_has_correct_content():
    """The migration file must reference the upgrade() function and all 12 tables."""
    versions_dir = os.path.join(
        os.path.dirname(__file__), "..", "migrations", "versions"
    )
    migration_files = [
        f for f in os.listdir(versions_dir)
        if f.endswith(".py") and f != "__init__.py"
    ]
    assert migration_files, "No migration files to check"

    migration_path = os.path.join(versions_dir, migration_files[0])
    content = open(migration_path, encoding="utf-8").read()

    assert "def upgrade()" in content, "Migration missing upgrade() function"
    assert "def downgrade()" in content, "Migration missing downgrade() function"

    # Check all 12 table names appear in the migration file
    expected_tables = [
        "hackathons",
        "users",
        "user_preferences",
        "notification_preferences",
        "sources",
        "hackathon_sources",
        "hackathon_assets",
        "extraction_records",
        "user_hackathons",
        "match_results",
        "notifications",
        "ingestion_runs",
    ]
    for table in expected_tables:
        assert table in content, f"Table '{table}' not found in migration"
