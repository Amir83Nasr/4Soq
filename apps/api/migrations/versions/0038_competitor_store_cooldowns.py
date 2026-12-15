"""Share store rate-limit cooldowns across API workers and count blocked links.

A 403/429 used to park the store only in the process that saw it, so the
second uvicorn worker kept hitting the store. The cooldown row makes the park
global, and the blocked counters let the panel say how many links were skipped
because the store was temporarily limited.

Revision ID: 0038_competitor_store_cooldowns
Revises: 0037_competitor_run_outcomes
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038_competitor_store_cooldowns"
down_revision: str | None = "0037_competitor_run_outcomes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "competitor_store_cooldowns",
        sa.Column("store", sa.String(length=30), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("store"),
    )
    op.add_column(
        "competitor_sync_state",
        sa.Column("running_blocked", sa.Integer(), nullable=True),
    )
    op.add_column(
        "competitor_sync_state",
        sa.Column("last_blocked", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("competitor_sync_state", "last_blocked")
    op.drop_column("competitor_sync_state", "running_blocked")
    op.drop_table("competitor_store_cooldowns")
