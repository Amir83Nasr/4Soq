"""Store the owner/admin-editable assistant chat system prompt.

The assistant keeps a built-in default; an empty stored value falls back to it.
The server still appends the live panel data block after the prompt.

Revision ID: 0044_assistant_system_prompt
Revises: 0043_sub_group_search_index
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044_assistant_system_prompt"
down_revision: str | None = "0043_sub_group_search_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_config",
        sa.Column("assistant_system_prompt", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("ai_config", "assistant_system_prompt")
