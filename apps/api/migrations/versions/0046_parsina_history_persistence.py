"""Persist Parsina invoices, warehouse docs/returns, and daily stock snapshots.

Revision ID: 0046_parsina_history_persistence
Revises: 0045_purchase_report_prompt
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0046_parsina_history_persistence"
down_revision: str | None = "0045_purchase_report_prompt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "product_stock_snapshots",
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("stock", sa.Numeric(18, 3), nullable=False, server_default="0"),
        sa.Column("ware_remain", sa.Numeric(18, 3), nullable=True),
        sa.Column("price", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("buy_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("snapshot_date", "product_id"),
    )
    op.create_index(
        "ix_product_stock_snapshots_product_date",
        "product_stock_snapshots",
        ["product_id", "snapshot_date"],
    )

    op.create_table(
        "parsina_invoices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("external_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("sale_type_id", sa.Integer(), nullable=True),
        sa.Column("ware_id", sa.Integer(), nullable=True),
        sa.Column("is_cancel", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_confirmed", sa.Boolean(), nullable=True),
        sa.Column("is_checked_out", sa.Boolean(), nullable=True),
        sa.Column("counterparty_code", sa.Integer(), nullable=True),
        sa.Column("counterparty_name", sa.String(length=255), nullable=True),
        sa.Column("payment_terms", sa.String(length=255), nullable=True),
        sa.Column("net_total", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("linear_discounts", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("linear_additions", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("footer_discounts", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("footer_additions", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "external_id", name="uq_parsina_invoices_kind_ext"),
    )
    op.create_index("ix_parsina_invoices_kind_date", "parsina_invoices", ["kind", "invoice_date"])
    op.create_index("ix_parsina_invoices_date", "parsina_invoices", ["invoice_date"])

    op.create_table(
        "parsina_invoice_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("good_id", sa.Integer(), nullable=True),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 3), nullable=False, server_default="0"),
        sa.Column("unit_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("total_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("linear_off_price", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("linear_add_price", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("net_amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("brand", sa.String(length=120), nullable=True),
        sa.Column("supplier", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(["invoice_id"], ["parsina_invoices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_parsina_invoice_lines_invoice_id", "parsina_invoice_lines", ["invoice_id"])
    op.create_index("ix_parsina_invoice_lines_good_id", "parsina_invoice_lines", ["good_id"])
    op.create_index("ix_parsina_invoice_lines_sku", "parsina_invoice_lines", ["sku"])

    op.create_table(
        "parsina_warehouse_docs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("external_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("doc_date", sa.Date(), nullable=True),
        sa.Column("ware_id", sa.Integer(), nullable=True),
        sa.Column("ware_name", sa.String(length=120), nullable=True),
        sa.Column("doc_type", sa.String(length=120), nullable=True),
        sa.Column("return_sale_factor_id", sa.Integer(), nullable=True),
        sa.Column("return_buy_factor_id", sa.Integer(), nullable=True),
        sa.Column("sale_id", sa.Integer(), nullable=True),
        sa.Column("buy_id", sa.Integer(), nullable=True),
        sa.Column("counterparty_name", sa.String(length=255), nullable=True),
        sa.Column("total_qty", sa.Numeric(18, 3), nullable=False, server_default="0"),
        sa.Column("total_value", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "external_id", name="uq_parsina_warehouse_docs_kind_ext"),
    )
    op.create_index("ix_parsina_wh_docs_kind_date", "parsina_warehouse_docs", ["kind", "doc_date"])
    op.create_index(
        "ix_parsina_wh_docs_return_sale", "parsina_warehouse_docs", ["return_sale_factor_id"]
    )
    op.create_index(
        "ix_parsina_wh_docs_return_buy", "parsina_warehouse_docs", ["return_buy_factor_id"]
    )

    op.create_table(
        "parsina_warehouse_doc_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("doc_id", sa.Integer(), nullable=False),
        sa.Column("good_id", sa.Integer(), nullable=True),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 3), nullable=False, server_default="0"),
        sa.Column("total_value", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["doc_id"], ["parsina_warehouse_docs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_parsina_wh_doc_lines_doc_id", "parsina_warehouse_doc_lines", ["doc_id"])
    op.create_index("ix_parsina_wh_doc_lines_good_id", "parsina_warehouse_doc_lines", ["good_id"])

    op.create_table(
        "parsina_history_sync_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lock_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("running_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("last_sale_invoices", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_purchase_invoices", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_warehouse_docs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_snapshots", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("synced_from_date", sa.Date(), nullable=True),
        sa.Column("synced_to_date", sa.Date(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("parsina_history_sync_state")
    op.drop_index("ix_parsina_wh_doc_lines_good_id", table_name="parsina_warehouse_doc_lines")
    op.drop_index("ix_parsina_wh_doc_lines_doc_id", table_name="parsina_warehouse_doc_lines")
    op.drop_table("parsina_warehouse_doc_lines")
    op.drop_index("ix_parsina_wh_docs_return_buy", table_name="parsina_warehouse_docs")
    op.drop_index("ix_parsina_wh_docs_return_sale", table_name="parsina_warehouse_docs")
    op.drop_index("ix_parsina_wh_docs_kind_date", table_name="parsina_warehouse_docs")
    op.drop_table("parsina_warehouse_docs")
    op.drop_index("ix_parsina_invoice_lines_sku", table_name="parsina_invoice_lines")
    op.drop_index("ix_parsina_invoice_lines_good_id", table_name="parsina_invoice_lines")
    op.drop_index("ix_parsina_invoice_lines_invoice_id", table_name="parsina_invoice_lines")
    op.drop_table("parsina_invoice_lines")
    op.drop_index("ix_parsina_invoices_date", table_name="parsina_invoices")
    op.drop_index("ix_parsina_invoices_kind_date", table_name="parsina_invoices")
    op.drop_table("parsina_invoices")
    op.drop_index("ix_product_stock_snapshots_product_date", table_name="product_stock_snapshots")
    op.drop_table("product_stock_snapshots")
