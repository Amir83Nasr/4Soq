"""Persisted Parsina history — stock snapshots, invoices, and warehouse docs.

All monetary values are stored in **Toman** (converted once from Parsina Rials
at ingestion time, ADR 003). Dates are Gregorian machine values (`Date`).
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import utcnow

HISTORY_SYNC_STATE_ID = 1


class ProductStockSnapshot(Base):
    """One daily snapshot of a product's stock and prices (Toman)."""

    __tablename__ = "product_stock_snapshots"
    __table_args__ = (
        Index("ix_product_stock_snapshots_product_date", "product_id", "snapshot_date"),
    )

    snapshot_date: Mapped[date] = mapped_column(Date, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    stock: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False, default=0)
    ware_remain: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    buy_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ParsinaInvoice(Base):
    """Mirrored Parsina sale or purchase invoice header (money in Toman)."""

    __tablename__ = "parsina_invoices"
    __table_args__ = (
        UniqueConstraint("kind", "external_id", name="uq_parsina_invoices_kind_ext"),
        Index("ix_parsina_invoices_kind_date", "kind", "invoice_date"),
        Index("ix_parsina_invoices_date", "invoice_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    external_id: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sale_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ware_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_cancel: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_confirmed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_checked_out: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    counterparty_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(255), nullable=True)
    net_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    linear_discounts: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    linear_additions: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    footer_discounts: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    footer_additions: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    lines: Mapped[list["ParsinaInvoiceLine"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ParsinaInvoiceLine(Base):
    """One product line belonging to a mirrored Parsina invoice (money in Toman)."""

    __tablename__ = "parsina_invoice_lines"
    __table_args__ = (
        Index("ix_parsina_invoice_lines_invoice_id", "invoice_id"),
        Index("ix_parsina_invoice_lines_good_id", "good_id"),
        Index("ix_parsina_invoice_lines_sku", "sku"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("parsina_invoices.id", ondelete="CASCADE"), nullable=False
    )
    good_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sku: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False, default=0)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    total_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    linear_off_price: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    linear_add_price: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    net_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)

    invoice: Mapped["ParsinaInvoice"] = relationship(back_populates="lines")


class ParsinaWarehouseDoc(Base):
    """Mirrored Parsina warehouse receipt (`receipt`) or draft (`draft`).

    Captures returns indirectly via `return_sale_factor_id` (on receipts) and
    `return_buy_factor_id` (on drafts), since Parsina v1.0.0 exposes no GET
    list for return invoices.
    """

    __tablename__ = "parsina_warehouse_docs"
    __table_args__ = (
        UniqueConstraint("kind", "external_id", name="uq_parsina_warehouse_docs_kind_ext"),
        Index("ix_parsina_wh_docs_kind_date", "kind", "doc_date"),
        Index("ix_parsina_wh_docs_return_sale", "return_sale_factor_id"),
        Index("ix_parsina_wh_docs_return_buy", "return_buy_factor_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    external_id: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    doc_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ware_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ware_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    doc_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    return_sale_factor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    return_buy_factor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sale_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    buy_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_qty: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False, default=0)
    total_value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    lines: Mapped[list["ParsinaWarehouseDocLine"]] = relationship(
        back_populates="doc",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ParsinaWarehouseDocLine(Base):
    """One item line inside a warehouse receipt or draft (money in Toman)."""

    __tablename__ = "parsina_warehouse_doc_lines"
    __table_args__ = (
        Index("ix_parsina_wh_doc_lines_doc_id", "doc_id"),
        Index("ix_parsina_wh_doc_lines_good_id", "good_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_id: Mapped[int] = mapped_column(
        ForeignKey("parsina_warehouse_docs.id", ondelete="CASCADE"), nullable=False
    )
    good_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sku: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False, default=0)
    total_value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)

    doc: Mapped["ParsinaWarehouseDoc"] = relationship(back_populates="lines")


class ParsinaHistorySyncState(Base):
    """Single-row lock + bookkeeping for invoice, warehouse, and snapshot sync."""

    __tablename__ = "parsina_history_sync_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lock_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    running_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_sale_invoices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_purchase_invoices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_warehouse_docs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_snapshots: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    synced_from_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    synced_to_date: Mapped[date | None] = mapped_column(Date, nullable=True)
