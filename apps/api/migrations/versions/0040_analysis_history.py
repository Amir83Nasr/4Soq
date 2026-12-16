"""Named AI analysis history snapshots for the dashboard and report dialogs.

Revision ID: 0040_analysis_history
Revises: 0039_analysis_reports
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040_analysis_history"
down_revision: str | None = "0039_analysis_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model_id", sa.String(length=255), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_analysis_history_scope", "analysis_history", ["scope"])


def downgrade() -> None:
    op.drop_index("ix_analysis_history_scope", table_name="analysis_history")
    op.drop_table("analysis_history")
