"""Product sync service — one path for manual button and the scheduler.

Rules:
  * identity = Parsina goodId; re-runs update instead of duplicating;
  * nothing is written until the whole payload validates;
  * a short/invalid listing is rejected (previous data untouched);
  * every active row missing from a complete listing is deactivated
    (soft-delete, never hard-deleted) so the mirror stays exact —
    this includes manual rows (`external_id IS NULL`);
  * the source (CSV in development, Parsina in production) is
    authoritative and always wins, including on SKU collisions;
  * products are never hard-deleted by sync, so dependent rows such as
    competitor links keep their product ids and survive every run;
  * failures never overwrite `last_success_at`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from app.core.config import ParsinaSettings, get_parsina_settings, get_settings
from app.integrations.dev_db import DevDbSourceError
from app.integrations.parsina import (
    CommodityRow,
    ParsinaAuthError,
    ParsinaConfigError,
    ParsinaError,
    ParsinaNetworkError,
    ParsinaResponseError,
    SaleTypeRow,
    parse_commodity,
)
from app.integrations.parsina_csv import CsvSourceError
from app.integrations.sources import (
    CommoditySource,
    ParsinaCommoditySource,
    SourceLabel,
    build_commodity_source,
)
from app.models import ParsinaSyncState, Product, SaleType
from app.repositories import ProductRepository, SaleTypeRepository, SyncStateRepository
from app.services.parsina_connection import resolve_parsina_settings

if TYPE_CHECKING:
    from httpx import BaseTransport

log = logging.getLogger("charsooq.sync")

LOCK_SECONDS = 30 * 60
SYNC_INTERVAL_MINUTES = 15


class SyncBusyError(Exception):
    """Another sync run holds the lock."""


class SyncNotConfiguredError(Exception):
    """Missing Parsina credentials/org/year."""


@dataclass(frozen=True)
class SyncResult:
    processed: int
    created: int
    updated: int
    deactivated: int
    skipped: int


RIALS_PER_TOMAN = 10
"""Parsina reports monetary values in rials; the database stores toman (ADR 003)."""


def _money(value: Decimal | None) -> Decimal:
    return value if value is not None else Decimal("0")


def _toman(value: Decimal | None) -> Decimal | None:
    """Convert a Parsina rial amount to toman; `None` stays `None`."""
    if value is None:
        return None
    return value / RIALS_PER_TOMAN


def _vat_multiplier(percent: Decimal | None) -> Decimal:
    """Multiplier for a value-added percentage; missing/zero means no tax.

    Parsina's `extra` column carries the value-added percentage (the only
    percentage the live catalog populates, 0 or 10). A missing or non-positive
    value must leave prices unchanged rather than produce a negative price.
    """
    if percent is None or percent <= 0:
        return Decimal("1")
    return Decimal("1") + percent / Decimal("100")


def _retail_price_toman(row: CommodityRow) -> Decimal | None:
    """VAT-inclusive retail price: `salePrice × (1 + extra/100)` in toman.

    Parsina sends the price in rials, so the whole amount is scaled by the VAT
    multiplier first and converted to toman once — the single rial → toman
    boundary for catalog prices.
    """
    if row.sale_price is None:
        return None
    return row.sale_price * _vat_multiplier(row.extra) / RIALS_PER_TOMAN


def _stock(row: CommodityRow) -> Decimal:
    return row.remain if row.remain is not None else (row.ware_remain or Decimal("0"))


class ProductSyncService:
    def __init__(
        self,
        session: Session,
        *,
        settings: ParsinaSettings | None = None,
        transport: BaseTransport | None = None,
        source: CommoditySource | None = None,
    ) -> None:
        self._session = session
        self._source = source or self._default_source(settings, transport)
        self._sync_state = SyncStateRepository(session)
        self._products = ProductRepository(session)
        self._sale_types = SaleTypeRepository(session)

    def _default_source(
        self,
        settings: ParsinaSettings | None,
        transport: BaseTransport | None,
    ) -> CommoditySource:
        # Explicit settings/transport pin the live client (tests, production).
        if settings is not None or transport is not None:
            return ParsinaCommoditySource(settings or get_parsina_settings(), transport=transport)
        effective = resolve_parsina_settings(self._session).settings
        return build_commodity_source(
            app_settings=get_settings(),
            parsina_settings=effective,
        )

    # ── PUBLIC ───────────────────────────────────────────────

    @property
    def source_label(self) -> SourceLabel:
        return self._source.label

    @property
    def configured(self) -> bool:
        return self._source.is_configured

    def acquire(self) -> None:
        """Take the cross-worker lock; only one manual/scheduled run may hold it."""
        # Busy wins over unconfigured: telling the user about the run in
        # progress is more useful than a config error while it finishes.
        if not self._sync_state.try_acquire(now=datetime.now(UTC), lock_seconds=LOCK_SECONDS):
            raise SyncBusyError("همگام‌سازی دیگری در حال اجراست")
        if not self._source.is_configured:
            # Release quietly: a missing config must not clobber the last real error.
            self._sync_state.release(success=True)
            raise SyncNotConfiguredError(self._not_configured_message())

    def run(self) -> SyncResult:
        self.acquire()
        return self.run_acquired()

    def run_acquired(self) -> SyncResult:
        """Fetch + validate + apply. Caller already holds the sync lock.

        Existing product rows are updated in place and missing ones are
        soft-deactivated; no product row is ever deleted, so dependent rows
        (competitor links, categories, ids) are preserved.
        """
        now = datetime.now(UTC)
        try:
            rows, units, sale_types = self._fetch()
            result = self._apply(rows, units, sale_types, now)
        except Exception as exc:  # noqa: BLE001 — record, then let the caller classify
            self._fail(now, exc)
            raise
        try:
            self._sync_state.record_result(
                attempted_at=now,
                processed=result.processed,
                created=result.created,
                updated=result.updated,
                deactivated=result.deactivated,
                skipped=result.skipped,
            )
        finally:
            # The products are already committed. A failing status write must
            # not leave the 30-minute lock behind and block every later run.
            self._sync_state.release(success=True)
        log.info(
            "parsina sync ok: processed=%d created=%d updated=%d deactivated=%d skipped=%d",
            result.processed,
            result.created,
            result.updated,
            result.deactivated,
            result.skipped,
        )
        return result

    def state(self) -> ParsinaSyncState:
        return self._sync_state.get()

    def _not_configured_message(self) -> str:
        if self._source.label == "csv":
            return "فایل داده آزمایشی محصولات یافت نشد"
        if self._source.label == "dev":
            return "اتصال دیتابیس dev تنظیم نشده است"
        return "تنظیمات اتصال پارسینا کامل نیست"

    # ── FETCH / VALIDATE ─────────────────────────────────────

    def _fetch(self) -> tuple[list[CommodityRow], dict[int, str], list[SaleTypeRow]]:
        raw_rows, reported_total, units = self._source.fetch()
        if reported_total is not None and reported_total != len(raw_rows):
            raise ParsinaResponseError(
                f"فهرست دریافتی ناقص است ({len(raw_rows)} از {reported_total} ردیف)"
            )
        if not raw_rows:
            raise ParsinaResponseError("منبع داده فهرست کالایی خالی برگرداند")
        return self._normalize(raw_rows), units, self._source.sale_types()

    def _normalize(self, raw_rows: list[object]) -> list[CommodityRow]:
        rows: list[CommodityRow] = []
        for raw in raw_rows:
            row = parse_commodity(raw)
            if row is not None:
                rows.append(row)
        if not rows:
            raise ParsinaResponseError("هیچ کالای معتبری در داده دریافتی یافت نشد")
        if len(rows) * 2 < len(raw_rows):
            raise ParsinaResponseError("بیشتر ردیف‌های داده دریافتی فاقد شناسه معتبر بودند")
        return rows

    # ── APPLY ────────────────────────────────────────────────

    def _apply(
        self,
        rows: list[CommodityRow],
        units: dict[int, str],
        sale_types: list[SaleTypeRow],
        now: datetime,
    ) -> SyncResult:
        if sale_types:
            self._sale_types.upsert(
                [
                    SaleType(id=row.id, code=row.code, title=row.title, synced_at=now)
                    for row in sale_types
                ]
            )
        ids = {row.good_id for row in rows}
        existing = self._products.by_external_ids(ids)
        created = updated = 0
        for row in rows:
            product = existing.get(row.good_id)
            if product is None:
                product = Product(external_id=row.good_id, sku=row.good_code, name=row.good_name)
                self._products.stage(product)
                created += 1
            else:
                updated += 1
            self._assign(product, row, units)
            product.synced_at = now
            product.is_active = True
        self._session.flush()
        # Flush first so newly-created rows carry their external_id, then prune.
        # Deactivate missing rows only when the fetched listing is the complete
        # catalog for the same sync scope; scoped/filtered listings must not mark
        # out-of-scope products as missing.
        deactivated = 0
        if self._source.is_full_catalog:
            deactivated = self._products.deactivate_missing(ids)
        self._session.flush()
        try:
            from app.services.parsina_history import record_daily_stock_snapshot

            record_daily_stock_snapshot(self._session)
        except Exception:  # noqa: BLE001 — snapshot must never break catalog sync
            log.warning("daily stock snapshot failed", exc_info=True)
        self._session.commit()
        return SyncResult(
            processed=len(rows),
            created=created,
            updated=updated,
            deactivated=deactivated,
            skipped=0,
        )

    def _assign(self, product: Product, row: CommodityRow, units: dict[int, str]) -> None:
        # Parsina price fields are rials; every stored price field is toman.
        product.name = row.good_name
        product.sku = row.good_code
        # The stored price is what customers pay: Parsina's salePrice plus the
        # value-added percentage (0 when unset), already in toman.
        product.price = _money(_retail_price_toman(row))
        product.stock = _stock(row)
        product.main_group_id = row.main_group
        product.sub_group_id = row.sub_group
        product.main_group_name = row.main_group_name
        product.sub_group_name = row.sub_group_name
        product.unit_id = row.count_unit
        # A count_unit id with no resolved title must not keep a stale name from
        # a previous sync (e.g. the unit changed but the lookup failed).
        if row.count_unit is None:
            product.unit_name = None
        else:
            product.unit_name = units.get(row.count_unit)
        product.weight = row.weight
        product.is_special = row.is_special
        product.buy_price = _toman(row.buy_price)
        product.sale_pack_price = _toman(row.sale_pack_price)
        product.sale_box_price = _toman(row.sale_box_price)
        product.use_price = _toman(row.use_price)
        product.discount = row.discount
        product.extra = row.extra
        product.number_in_box = row.number_in_box
        product.number_in_pack = row.number_in_pack
        product.ware_remain = row.ware_remain
        product.sale_type_id = row.sale_type_id

    # ── FAILURE ──────────────────────────────────────────────

    def _fail(self, now: datetime, exc: Exception) -> None:
        self._session.rollback()
        message = self._describe(exc)
        self._sync_state.record_failure(attempted_at=now, error=message)
        self._sync_state.release(success=False, error=message)
        log.warning("product sync failed: %s", message)

    def _describe(self, exc: Exception) -> str:
        if isinstance(exc, CsvSourceError):
            return f"خطای داده آزمایشی: {exc}"
        if isinstance(exc, DevDbSourceError):
            return f"خطای دیتابیس dev: {exc}"
        if isinstance(exc, ParsinaConfigError):
            return f"خطای تنظیمات پارسینا: {exc}"
        if isinstance(exc, ParsinaAuthError):
            return f"خطای احراز هویت پارسینا: {exc}"
        if isinstance(exc, ParsinaNetworkError):
            return f"خطای ارتباط با پارسینا: {exc}"
        if isinstance(exc, ParsinaResponseError):
            if self._source.label == "csv":
                return f"داده آزمایشی نامعتبر است: {exc}"
            if self._source.label == "dev":
                return f"داده دیتابیس dev نامعتبر است: {exc}"
            return f"پاسخ نامعتبر پارسینا: {exc}"
        return f"خطای همگام‌سازی: {exc}"


def _due(session: Session, *, interval_minutes: int) -> bool:
    """True unless a previous attempt ran more recently than the interval."""
    last_attempt = SyncStateRepository(session).get().last_attempt_at
    if last_attempt is not None:
        if last_attempt.tzinfo is None:
            last_attempt = last_attempt.replace(tzinfo=UTC)
        if datetime.now(UTC) < last_attempt + timedelta(minutes=interval_minutes):
            return False
    return True


def run_scheduled_sync(
    *,
    session_factory: Callable[[], Session],
    interval_minutes: int,
    transport: BaseTransport | None = None,
) -> SyncResult | None:
    """One scheduler tick: no-op unless configured, enabled, and due.

    Development ticks from the CSV fixture so dev mirrors the production
    timing. Production ticks from the dev mirror when `DEV_DATABASE_URL` is
    set (simulation); otherwise it requires Parsina credentials, same as the
    manual button.
    """
    app_settings = get_settings()
    mode = app_settings.source_mode
    if mode == "off":
        return None
    with session_factory() as session:
        if mode == "parsina":
            effective = resolve_parsina_settings(session).settings
            if not effective.is_configured or not effective.parsina_sync_enabled:
                return None
        if not _due(session, interval_minutes=interval_minutes):
            return None
        try:
            service = ProductSyncService(session, transport=transport)
            return service.run()
        except (SyncBusyError, SyncNotConfiguredError):
            return None


__all__ = [
    "LOCK_SECONDS",
    "SYNC_INTERVAL_MINUTES",
    "ProductSyncService",
    "SyncBusyError",
    "SyncNotConfiguredError",
    "SyncResult",
    "ParsinaAuthError",
    "ParsinaConfigError",
    "ParsinaError",
    "ParsinaNetworkError",
    "ParsinaResponseError",
    "run_scheduled_sync",
]
