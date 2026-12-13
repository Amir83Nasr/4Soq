"""Track per-link outcomes and partial runs in the competitor refresh state.

The panel shows live success/failure counts next to the progress bar, and a
manual run that stops at its time budget is marked partial so the UI can ask
for another press.

Revision ID: 0037_competitor_run_outcomes
Revises: 0036_competitor_run_progress
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037_competitor_run_outcomes"
down_revision: str | None = "0036_competitor_run_progress"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "competitor_sync_state",
        sa.Column("running_updated", sa.Integer(), nullable=True),
    )
    op.add_column(
        "competitor_sync_state",
        sa.Column("running_failed", sa.Integer(), nullable=True),
    )
    op.add_column(
        "competitor_sync_state",
        sa.Column(
            "last_partial",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("competitor_sync_state", "last_partial")
    op.drop_column("competitor_sync_state", "running_failed")
    op.drop_column("competitor_sync_state", "running_updated")
