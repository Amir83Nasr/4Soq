"""Trigram index for product sub-group search (PostgreSQL only).

Revision ID: 0043_sub_group_search_index
Revises: 0042_editable_analysis_prompts
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0043_sub_group_search_index"
down_revision: str | None = "0042_editable_analysis_prompts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    dialect = conn.dialect.name if conn is not None else ""
    if dialect == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_products_sub_group_trgm "
            "ON products USING gin (sub_group_name gin_trgm_ops)"
        )


def downgrade() -> None:
    conn = op.get_bind()
    dialect = conn.dialect.name if conn is not None else ""
    if dialect == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_products_sub_group_trgm")
