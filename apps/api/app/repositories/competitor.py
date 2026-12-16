"""SQL access for manually managed competitor listings."""

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql import Select

from app.models import CompetitorListing, CompetitorPriceObservation, Product
from app.models.competitor import CompetitorStoreCooldown
from app.repositories.products import ProductFilters, product_base_criteria

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult


class DailyPriceChange(NamedTuple):
    """Latest observation and the one before the trailing daily window."""

    latest_observed_at: datetime
    previous_price: Decimal | None
    previous_currency: str | None
    previous_observed_at: datetime | None
    price_change_percent: float | None


def _to_toman(price: Decimal, currency: str | None) -> Decimal:
    return price / 10 if currency == "IRR" else price


class CompetitorRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def product(self, product_id: int) -> Product | None:
        return self._session.get(Product, product_id)

    def daily_price_changes(self, listing_ids: set[int]) -> dict[int, DailyPriceChange]:
        """Latest and previous daily observation per listing.

        Observations are upserted once per UTC day, so the previous-day row is
        the last observation recorded on an earlier calendar date. The query
        reads only the newest row plus one indexed lookup per listing instead
        of ranking the entire observation history.
        """
        if not listing_ids:
            return {}
        obs = CompetitorPriceObservation
        newer = aliased(CompetitorPriceObservation)
        latest = (
            select(
                obs.id.label("latest_id"),
                obs.listing_id.label("listing_id"),
                obs.price.label("latest_price"),
                obs.currency.label("latest_currency"),
                obs.observed_at.label("latest_at"),
            )
            .where(
                obs.listing_id.in_(listing_ids),
                obs.price.is_not(None),
                ~exists(
                    select(1)
                    .where(
                        newer.listing_id == obs.listing_id,
                        newer.price.is_not(None),
                        or_(
                            newer.observed_at > obs.observed_at,
                            and_(
                                newer.observed_at == obs.observed_at,
                                newer.id > obs.id,
                            ),
                        ),
                    )
                    .correlate(obs)
                ),
            )
            .subquery()
        )
        candidate = aliased(CompetitorPriceObservation)
        previous_id = (
            select(candidate.id)
            .where(
                candidate.listing_id == latest.c.listing_id,
                candidate.price.is_not(None),
                candidate.observed_at < latest.c.latest_at,
                func.date(candidate.observed_at) < func.date(latest.c.latest_at),
            )
            .order_by(candidate.observed_at.desc(), candidate.id.desc())
            .limit(1)
            .correlate(latest)
            .scalar_subquery()
        )
        previous = aliased(CompetitorPriceObservation)
        rows = self._session.execute(
            select(
                latest.c.latest_id,
                latest.c.listing_id,
                latest.c.latest_price,
                latest.c.latest_currency,
                latest.c.latest_at,
                previous.id.label("previous_id"),
                previous.price.label("previous_price"),
                previous.currency.label("previous_currency"),
                previous.observed_at.label("previous_at"),
            )
            .select_from(latest)
            .outerjoin(previous, previous.id == previous_id)
        ).all()

        changes: dict[int, DailyPriceChange] = {}
        for row in rows:
            listing_id = int(row.listing_id)
            latest_id = int(row.latest_id)
            latest_price: Decimal = row.latest_price
            latest_currency: str = row.latest_currency
            latest_at: datetime = row.latest_at
            if row.previous_id is None or row.previous_price is None:
                changes[listing_id] = DailyPriceChange(
                    latest_observed_at=latest_at,
                    previous_price=None,
                    previous_currency=None,
                    previous_observed_at=None,
                    price_change_percent=None,
                )
                continue
            change: float | None = None
            if int(row.previous_id) != latest_id:
                latest_toman = _to_toman(latest_price, latest_currency)
                previous_toman = _to_toman(row.previous_price, row.previous_currency)
                if previous_toman > 0:
                    change = round(
                        float((latest_toman - previous_toman) / previous_toman * 100),
                        4,
                    )
            changes[listing_id] = DailyPriceChange(
                latest_observed_at=latest_at,
                previous_price=row.previous_price,
                previous_currency=row.previous_currency,
                previous_observed_at=row.previous_at,
                price_change_percent=change,
            )
        return changes

    def clear_observations(self, listing_id: int) -> None:
        """Delete one listing's observations without loading them into memory."""
        self._session.execute(
            delete(CompetitorPriceObservation).where(
                CompetitorPriceObservation.listing_id == listing_id
            )
        )

    def list_for_product(self, product_id: int) -> list[CompetitorListing]:
        return list(
            self._session.execute(
                select(CompetitorListing)
                .where(CompetitorListing.product_id == product_id)
                .order_by(CompetitorListing.created_at)
            ).scalars()
        )

    def list_for_products(self, product_ids: set[int]) -> list[CompetitorListing]:
        if not product_ids:
            return []
        return list(
            self._session.execute(
                select(CompetitorListing)
                .where(
                    CompetitorListing.product_id.in_(product_ids),
                    CompetitorListing.is_active.is_(True),
                )
                .order_by(CompetitorListing.created_at)
            ).scalars()
        )

    def list_active(self) -> list[CompetitorListing]:
        return list(
            self._session.execute(
                select(CompetitorListing)
                .where(CompetitorListing.is_active.is_(True))
                .order_by(CompetitorListing.created_at)
            ).scalars()
        )

    def list_all(self) -> list[CompetitorListing]:
        return list(
            self._session.execute(
                select(CompetitorListing).order_by(CompetitorListing.created_at)
            ).scalars()
        )

    def next_stale(self, store: str, *, before: datetime) -> CompetitorListing | None:
        """Least-recently-checked active link of one store without a fresh price."""
        return self._session.scalars(
            select(CompetitorListing)
            .where(
                CompetitorListing.store == store,
                CompetitorListing.is_active.is_(True),
                or_(
                    CompetitorListing.last_success_at.is_(None),
                    CompetitorListing.last_success_at < before,
                ),
            )
            .order_by(
                CompetitorListing.last_checked_at.is_(None).desc(),
                CompetitorListing.last_checked_at.asc(),
                CompetitorListing.id.asc(),
            )
            .limit(1)
        ).first()

    def _export_criteria(
        self,
        *,
        filters: ProductFilters,
        store: str | None,
        status: str | None,
        is_active: bool | None,
    ) -> list[ColumnElement[bool]]:
        criteria = product_base_criteria(filters)
        if store:
            criteria.append(CompetitorListing.store == store)
        if status:
            criteria.append(CompetitorListing.status == status)
        if is_active is not None:
            criteria.append(CompetitorListing.is_active.is_(is_active))
        return criteria

    def _export_select(
        self,
        *,
        filters: ProductFilters,
        store: str | None,
        status: str | None,
        is_active: bool | None,
    ) -> Select[CompetitorListing, Product]:
        return (
            select(CompetitorListing, Product)
            .join(Product, Product.id == CompetitorListing.product_id)
            .where(
                *self._export_criteria(
                    filters=filters,
                    store=store,
                    status=status,
                    is_active=is_active,
                )
            )
        )

    def count_export(
        self,
        *,
        filters: ProductFilters,
        store: str | None,
        status: str | None,
        is_active: bool | None,
    ) -> int:
        stmt = (
            select(func.count())
            .select_from(CompetitorListing)
            .join(Product, Product.id == CompetitorListing.product_id)
            .where(
                *self._export_criteria(
                    filters=filters,
                    store=store,
                    status=status,
                    is_active=is_active,
                )
            )
        )
        return int(self._session.execute(stmt).scalar_one())

    def iter_export_batches(
        self,
        *,
        filters: ProductFilters,
        store: str | None,
        status: str | None,
        is_active: bool | None,
        batch_size: int = 500,
    ) -> Iterator[list[tuple[CompetitorListing, Product]]]:
        """Stream listing + product pairs for Excel export, no row cap here."""
        stmt = (
            self._export_select(
                filters=filters,
                store=store,
                status=status,
                is_active=is_active,
            )
            .order_by(Product.id.desc(), CompetitorListing.id)
            .execution_options(yield_per=batch_size)
        )
        batch: list[tuple[CompetitorListing, Product]] = []
        for row in self._session.execute(stmt):
            batch.append((row[0], row[1]))
            if len(batch) >= batch_size:
                yield batch
                batch = []
        if batch:
            yield batch

    def get(self, listing_id: int) -> CompetitorListing | None:
        return self._session.get(CompetitorListing, listing_id)

    def store_cooldown(self, store: str) -> datetime | None:
        """Return the store's cooldown deadline, forcing a fresh DB read."""
        row = self._session.get(CompetitorStoreCooldown, store, populate_existing=True)
        return row.blocked_until if row is not None else None

    def set_store_cooldown(self, store: str, until: datetime) -> None:
        """Upsert a store's cooldown deadline (shared across API workers)."""
        result = cast(
            "CursorResult[Any]",
            self._session.execute(
                update(CompetitorStoreCooldown)
                .where(CompetitorStoreCooldown.store == store)
                .values(blocked_until=until)
            ),
        )
        if result.rowcount and result.rowcount > 0:
            return
        try:
            with self._session.begin_nested():
                self._session.add(CompetitorStoreCooldown(store=store, blocked_until=until))
        except IntegrityError:
            # Another worker inserted the same store row concurrently.
            self._session.execute(
                update(CompetitorStoreCooldown)
                .where(CompetitorStoreCooldown.store == store)
                .values(blocked_until=until)
            )

    def get_by_product_store(
        self, product_id: int, store: str, exclude_id: int | None = None
    ) -> CompetitorListing | None:
        query = select(CompetitorListing).where(
            CompetitorListing.product_id == product_id,
            CompetitorListing.store == store,
        )
        if exclude_id is not None:
            query = query.where(CompetitorListing.id != exclude_id)
        return self._session.execute(query).scalars().first()

    def add(self, listing: CompetitorListing) -> CompetitorListing:
        self._session.add(listing)
        self._session.flush()
        return listing

    def delete(self, listing: CompetitorListing) -> None:
        self._session.delete(listing)
        self._session.flush()

    def flush(self) -> None:
        self._session.flush()
