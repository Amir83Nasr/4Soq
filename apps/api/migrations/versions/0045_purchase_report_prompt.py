"""Store the owner/admin-editable purchase-report system prompt.

Sales and purchase reports each keep their own built-in default prompt; an
empty stored value falls back to it.

Revision ID: 0045_purchase_report_prompt
Revises: 0044_assistant_system_prompt
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0045_purchase_report_prompt"
down_revision: str | None = "0044_assistant_system_prompt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_config",
        sa.Column(
            "purchase_report_system_prompt",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    op.drop_column("ai_config", "purchase_report_system_prompt")
