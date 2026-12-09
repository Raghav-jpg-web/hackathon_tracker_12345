"""Add timezone provenance and raw_dates columns to hackathons table.

Revision ID: a7b8c9d0e1f2
Revises: 5dcaaf3cddc6
Create Date: 2026-11-29 13:20:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import hackathon_tracker.database.base

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "5dcaaf3cddc6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add is_timezone_known, timezone, and raw_dates columns to hackathons."""
    op.add_column(
        "hackathons",
        sa.Column(
            "is_timezone_known",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "hackathons",
        sa.Column(
            "timezone",
            sa.String(length=50),
            nullable=True,
        ),
    )
    op.add_column(
        "hackathons",
        sa.Column(
            "raw_dates",
            hackathon_tracker.database.base.JsonbColumn(),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Remove is_timezone_known, timezone, and raw_dates columns from hackathons."""
    op.drop_column("hackathons", "raw_dates")
    op.drop_column("hackathons", "timezone")
    op.drop_column("hackathons", "is_timezone_known")
