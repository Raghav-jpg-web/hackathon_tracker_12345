"""
Database session management.

What is a database engine?
----------------------------
The engine is the connection between our Python code and the PostgreSQL database.
Think of it as the telephone line between our app and the database server.

What is a session?
-------------------
A session is a single conversation between our app and the database.
During a session you can read, write, and update records. When you are done,
you commit (save) or roll back (undo) the changes, then close the session.

What is session pooling?
------------------------
Instead of opening and closing a database connection for every request
(which is expensive), a pool keeps a set of connections ready to reuse.
SQLAlchemy manages this pool automatically.

Supabase connection advice:
- Use the DIRECT connection URL for Alembic migrations.
  Direct connection → postgresql+psycopg://postgres:[password]@db.[ref].supabase.co:5432/postgres
- Use the SESSION POOLER URL for the main application.
  Session pooler → postgresql+psycopg://postgres.[ref]:[password]@aws-0-[region].pooler.supabase.com:6543/postgres
- Do NOT use the TRANSACTION POOLER URL with SQLAlchemy — it is incompatible
  with features that SQLAlchemy's connection pool relies on.
"""
import threading
from collections.abc import Generator
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from hackathon_tracker.config import settings

# ---------------------------------------------------------------------------
# Engine — the connection to PostgreSQL
# ---------------------------------------------------------------------------
_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker] = None
_is_dev_fallback: bool = False
_init_lock = threading.Lock()


class DatabaseNotInitializedError(RuntimeError):
    """Raised when a DB session is requested before database configuration/init."""


def _sqlite_constant_literal(value) -> str | None:
    """Return a SQLite literal, or None when the value is not a constant."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return None


def _sqlite_default_literal(column, dialect) -> str | None:
    """Pick a constant DEFAULT that SQLite accepts in ADD COLUMN.

    ``CURRENT_TIMESTAMP`` and other expressions are rejected by
    ``ALTER TABLE ... ADD COLUMN`` even though they are valid on CREATE TABLE.
    """
    if column.server_default is not None:
        arg = column.server_default.arg
        compiled = str(arg.compile(dialect=dialect)) if hasattr(arg, "compile") else str(arg)
        stripped = compiled.strip()
        if "(" not in stripped and stripped.upper() not in {
            "CURRENT_TIMESTAMP",
            "CURRENT_DATE",
            "CURRENT_TIME",
        }:
            return stripped

    default_arg = getattr(column.default, "arg", None) if column.default is not None else None
    if callable(default_arg):
        default_arg = None
    literal = _sqlite_constant_literal(default_arg)
    if literal is not None:
        return literal

    if column.nullable:
        return None

    type_name = column.type.compile(dialect=dialect).upper()
    if "DATE" in type_name or "TIME" in type_name:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        return f"'{stamp}'"
    if any(token in type_name for token in ("INT", "BOOL", "FLOAT", "REAL", "NUMERIC")):
        return "0"
    return "''"


def _sqlite_add_column_ddl(column, dialect) -> str:
    """Build an ALTER TABLE fragment SQLite will accept for an existing table."""
    type_sql = column.type.compile(dialect=dialect)
    parts = [f'"{column.name}"', type_sql]
    literal = _sqlite_default_literal(column, dialect)
    if literal is not None:
        parts.append(f"DEFAULT {literal}")
    if not column.nullable:
        parts.append("NOT NULL")
    return " ".join(parts)


def sync_sqlite_schema(engine: Engine) -> list[str]:
    """Add model columns that are missing from an existing SQLite database.

    ``create_all()`` creates tables that do not exist. It does not change a
    table that was created by an older version of the models, which is how a
    local ``test.db`` ends up missing columns such as ``source_updated_at``.
    Returns the ``table.column`` names that were added.
    """
    from hackathon_tracker.database.base import Base

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    added: list[str] = []

    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            present = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                ddl = _sqlite_add_column_ddl(column, engine.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN {ddl}'))
                added.append(f"{table.name}.{column.name}")

            existing_indexes = {idx["name"] for idx in inspector.get_indexes(table.name)}
            for index in table.indexes:
                if index.name and index.name not in existing_indexes:
                    index.create(bind=conn)

    return added


def init_db(database_url: Optional[str] = None) -> Engine:
    """
    Initialize the database engine and session factory.

    Call this once during application startup. The database_url parameter
    is used in tests to inject a SQLite URL without changing the environment.
    """
    global _engine, _SessionLocal, _is_dev_fallback

    url = settings.DATABASE_URL if database_url is None else database_url
    if not url:
        raise ValueError(
            "DATABASE_URL is not configured. "
            "Copy .env.example to .env and set your Supabase connection string."
        )

    # SQLite (used in tests) does not support connection pool settings like
    # pool_size or max_overflow. We only apply those for PostgreSQL.
    is_sqlite = url.startswith("sqlite")
    engine_kwargs: dict = {
        "pool_pre_ping": not is_sqlite,  # Only PostgreSQL needs pre-ping health checks
        "echo": settings.is_development,  # Log SQL queries in development
    }
    if not is_sqlite:
        engine_kwargs["pool_size"] = 5
        engine_kwargs["max_overflow"] = 10

    _engine = create_engine(url, **engine_kwargs)

    # Auto-create tables for local SQLite development, then fill columns that
    # create_all() will not add to tables created by an older model.
    if is_sqlite:
        from hackathon_tracker.database.base import Base
        import hackathon_tracker.database.models  # noqa: F401
        Base.metadata.create_all(_engine)
        added = sync_sqlite_schema(_engine)
        if added:
            import logging

            logging.getLogger(__name__).info(
                "SQLite schema updated with missing columns: %s",
                ", ".join(added),
            )

    _SessionLocal = sessionmaker(
        bind=_engine,
        autocommit=False,  # We control when to save changes
        autoflush=False,   # We control when to sync to DB within a session
        expire_on_commit=False,  # Keep accessing objects after committing
    )
    _is_dev_fallback = False

    return _engine


def get_engine() -> Engine:
    """Return the initialized engine. Raises if init_db() was not called."""
    if _engine is None:
        raise RuntimeError("Database engine is not initialized. Call init_db() first.")
    return _engine


def get_session() -> Generator[Session, None, None]:
    """
    FastAPI dependency that provides a database session per request.

    Usage in a route handler:
        @router.get("/hackathons")
        def list_hackathons(db: Session = Depends(get_session)):
            ...

    The session is automatically closed when the request finishes,
    even if an error occurred.
    """
    global _SessionLocal
    if _SessionLocal is None:
        with _init_lock:
            if _SessionLocal is None:
                if settings.DATABASE_URL:
                    init_db()
                else:
                    raise DatabaseNotInitializedError(
                        "Database session factory is not initialized. Call init_db() first."
                    )

    session_factory = _SessionLocal
    if session_factory is None:
        raise DatabaseNotInitializedError(
            "Database session factory is not initialized. Call init_db() first."
        )
    db = session_factory()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_database_connection() -> bool:
    """
    Test that the database is reachable. Used in health check endpoints.
    Returns True if connected, False otherwise.
    """
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
