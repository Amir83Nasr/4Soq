"""Store owner/admin-editable analysis system prompts on the AI config row.

Each analysis keeps a built-in default; an empty stored value falls back to it.

Revision ID: 0042_editable_analysis_prompts
Revises: 0041_drop_ai_system_prompt
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042_editable_analysis_prompts"
down_revision: str | None = "0041_drop_ai_system_prompt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROMPT_COLUMNS = (
    "product_system_prompt",
    "dashboard_system_prompt",
    "report_system_prompt",
)


def upgrade() -> None:
    for column in _PROMPT_COLUMNS:
        op.add_column(
            "ai_config",
            sa.Column(column, sa.Text(), nullable=False, server_default=""),
        )


def downgrade() -> None:
    for column in reversed(_PROMPT_COLUMNS):
        op.drop_column("ai_config", column)
