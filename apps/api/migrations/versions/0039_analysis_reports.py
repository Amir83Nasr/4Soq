"""Persist the latest dashboard and filtered-report AI analyses.

Each dashboard or report-filter context keeps one replaceable row with the last
complete report. The context is named by ``scope`` plus a digest of the
normalized filters, so switching report view reuses the same report.

Revision ID: 0039_analysis_reports
Revises: 0038_competitor_store_cooldowns
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039_analysis_reports"
down_revision: str | None = "0038_competitor_store_cooldowns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_reports",
        sa.Column("scope", sa.String(length=64), nullable=False),
        sa.Column("context_key", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model_id", sa.String(length=255), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("scope", "context_key"),
    )


def downgrade() -> None:
    op.drop_table("analysis_reports")
