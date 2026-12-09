"""
SQLAlchemy Declarative Base and shared column types.

What is a Declarative Base?
----------------------------
Think of the Base as a registration desk for all our database tables.
Every table we create inherits from Base, which lets SQLAlchemy know:
"This class represents a real database table."

What is MetaData?
-----------------
MetaData is a container that knows about all the tables and their columns.
Alembic uses this information to generate database migration scripts.

What is a naming convention?
-----------------------------
PostgreSQL requires that every constraint (like a unique rule or foreign key)
has a name. The naming_convention below ensures these names are consistent and
auto-generated so we never have to think about them manually.

What are the custom column types?
-----------------------------------
PostgreSQL has two special types that SQLite (used in tests) does not support:
  - JSONB:  A special JSON column that PostgreSQL can search and index efficiently.
  - ARRAY:  A list column (e.g., a list of technology tags).

The JsonbColumn and StringArrayColumn classes automatically use the right type
depending on whether we are connected to PostgreSQL or SQLite.
This means our tests work correctly without a live PostgreSQL server.
"""
from sqlalchemy import JSON, String
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import MetaData
from sqlalchemy.types import TypeDecorator


# ---------------------------------------------------------------------------
# Naming Convention
# Ensures consistent, auto-generated names for database constraints.
# ---------------------------------------------------------------------------
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# ---------------------------------------------------------------------------
# Declarative Base — the parent class for all database models
# ---------------------------------------------------------------------------
class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# ---------------------------------------------------------------------------
# Custom Cross-Database Types
# These adapt to the connected database: JSONB in PostgreSQL, JSON in SQLite.
# ---------------------------------------------------------------------------
class JsonbColumn(TypeDecorator):
    """
    A JSONB column in PostgreSQL; falls back to plain JSON in other databases.

    JSONB in PostgreSQL: stores JSON data in a binary format that is faster to
    query and can be indexed. Perfect for storing variable metadata like
    raw scraped data or AI-generated tag lists.
    """
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())


class StringArrayColumn(TypeDecorator):
    """
    A PostgreSQL ARRAY(String) column; falls back to JSON list in other databases.

    Used for storing lists of values like themes, technologies, or tags.
    Example: ["Python", "Machine Learning", "NLP"]
    """
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(ARRAY(String))
        return dialect.type_descriptor(JSON())
