"""Track live progress of a bulk competitor refresh.

The status endpoint polled by the products page shows how many links the
running refresh has finished, so a long run over many links reads as progress
instead of a stuck button.

Revision ID: 0036_competitor_run_progress
Revises: 0035_sales_plan_description
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036_competitor_run_progress"
down_revision: str | None = "0035_sales_plan_description"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "competitor_sync_state",
        sa.Column("running_total", sa.Integer(), nullable=True),
    )
    op.add_column(
        "competitor_sync_state",
        sa.Column("running_done", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("competitor_sync_state", "running_done")
    op.drop_column("competitor_sync_state", "running_total")
