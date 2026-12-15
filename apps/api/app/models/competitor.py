"""Manually managed competitor product links and price observations."""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from sqlalchemy import (
    Boolean,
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

if TYPE_CHECKING:
    from app.models.catalog import Product

CompetitorStore = Literal["digikala", "technolife", "sofa", "digifresh"]
CompetitorStatus = Literal[
    "pending", "success", "not_found", "unavailable", "blocked", "failed", "manual"
]

COMPETITOR_SYNC_STATE_ID = 1


class CompetitorListing(Base):
    """A product's link on one competitor; manual values survive later checks."""

    __tablename__ = "competitor_listings"
    __table_args__ = (
        Index("ix_competitor_listings_product_id", "product_id"),
        Index("ix_competitor_listings_store", "store"),
        # Matches 0010_query_indexes: a real constraint, not just a unique
        # index, so concurrent inserts cannot create duplicates.
        UniqueConstraint(
            "product_id",
            "store",
            name="uq_competitor_listings_product_store",
        ),
        Index("ix_competitor_listings_last_success", "last_success_at"),
        Index(
            "ix_competitor_listings_product_active",
            "product_id",
            "is_active",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # RESTRICT is deliberate: a stray product delete must fail instead of
    # silently cascading into manually curated competitor links.
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    store: Mapped[str] = mapped_column(String(30), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    # DigiFresh only: the size this catalog product tracks, plus the size
    # options seen on the last successful check (JSON array of
    # {label, price, selected}) so the panel can offer a selector.
    size_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    size_options: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    fetched_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    fetched_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    fetched_in_stock: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    manual_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    manual_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    manual_in_stock: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    manual_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    product: Mapped["Product"] = relationship(back_populates="competitor_listings")
    price_observations: Mapped[list["CompetitorPriceObservation"]] = relationship(
        back_populates="listing",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="CompetitorPriceObservation.observed_at",
    )


class CompetitorPriceObservation(Base):
    """One successful fetched price — the daily-change baseline lives here.

    Listings keep the *latest* price for display; this keep every observation
    so the UI can compare today's price with the last one recorded before the
    daily window. Observations are deleted with their listing.
    """

    __tablename__ = "competitor_price_observations"
    __table_args__ = (
        Index(
            "ix_competitor_price_observations_listing_time",
            "listing_id",
            "observed_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("competitor_listings.id", ondelete="CASCADE"), nullable=False
    )
    price: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    in_stock: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    listing: Mapped["CompetitorListing"] = relationship(back_populates="price_observations")


class CompetitorSyncState(Base):
    """Single row. Lock + last bulk-refresh bookkeeping for all listings."""

    __tablename__ = "competitor_sync_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lock_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    running_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Live progress of the run holding the lock; null when idle so the status
    # endpoint can tell "no run" apart from "a run that checked zero links".
    running_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    running_done: Mapped[int | None] = mapped_column(Integer, nullable=True)
    running_updated: Mapped[int | None] = mapped_column(Integer, nullable=True)
    running_failed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    running_blocked: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_blocked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # True when a manual run stopped at its time budget with links left; the
    # next press continues from the oldest links.
    last_partial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CompetitorStoreCooldown(Base):
    """Rate-limit park per store, shared by every API worker.

    The in-process cooldown dict still fails fast inside one worker; this row
    carries the same window to the other workers so a 403/429 parks the store
    everywhere instead of only in the process that saw it.
    """

    __tablename__ = "competitor_store_cooldowns"

    store: Mapped[str] = mapped_column(String(30), primary_key=True)
    blocked_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
