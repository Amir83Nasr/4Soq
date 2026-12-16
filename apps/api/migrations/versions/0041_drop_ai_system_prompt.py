"""Drop the admin-managed shared AI system prompt.

Each analysis now supplies its own server-built system prompt, so the stored
shared prompt is no longer read or editable.

Revision ID: 0041_drop_ai_system_prompt
Revises: 0040_analysis_history
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041_drop_ai_system_prompt"
down_revision: str | None = "0040_analysis_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("ai_config", "system_prompt")


def downgrade() -> None:
    op.add_column(
        "ai_config",
        sa.Column("system_prompt", sa.Text(), nullable=False, server_default=""),
    )
