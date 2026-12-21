"""Parsina history sync — daily stock snapshots, invoices, and warehouse docs.

Mirrors Parsina sales/purchase invoices and warehouse receipts/drafts (the
documented source of return references) into PostgreSQL in Toman so reports
and the AI assistant never hit the 200-invoice live-scan ceiling and can track
multi-month trends, seasonal comparisons, suppliers, returns, and stock history.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy.orm import Session

from app.core.config import ParsinaSettings, get_settings
from app.integrations.parsina import (
    ParsinaClient,
    ParsinaError,
    field,
    integer,
    invoice_details_many,
    parsina_client,
)
from app.repositories import (
    InvoiceHeaderInput,
    InvoiceLineInput,
    ParsinaHistoryRepository,
    ParsinaHistorySyncStateRepository,
    ProductRepository,
    SaleTypeRepository,
    StockSnapshotInput,
    WarehouseDocHeaderInput,
    WarehouseDocLineInput,
)
from app.schemas import (
    ReportInvoiceOut,
    ReportKind,
    ReportLineOut,
    ReportOut,
    ReportTotalsOut,
)
from app.services.cardex import TEHRAN_OFFSET, available_periods, invoice_date, jalali_date
from app.services.invoice_amounts import (
    VatLookup,
    allocate_invoice_line_amounts,
    invoice_net_total_rial,
    line_net_rial,
    vat_lookup_keys,
    vat_rates_for_lines,
)
from app.services.parsina_connection import resolve_parsina_settings
from app.services.reports import aggregate_products

if TYPE_CHECKING:
    from httpx import BaseTransport

log = logging.getLogger("charsooq.parsina_history")

RIALS_PER_TOMAN = Decimal("10")
HISTORY_LOCK_SECONDS = 45 * 60
HISTORY_SYNC_INTERVAL_MINUTES = 360
DEFAULT_LOOKBACK_DAYS = 120
MAX_LOOKBACK_DAYS = 365
CHUNK_DAYS = 90
RECENT_REFRESH_DAYS = 14


class HistorySyncBusyError(Exception):
    """Another history sync holds the lock."""


class HistorySyncNotConfiguredError(Exception):
    """Missing Parsina credentials/org/year."""


@dataclass(frozen=True)
class HistorySyncResult:
    sale_invoices: int
    purchase_invoices: int
    warehouse_docs: int
    snapshots: int
    from_date: date
    to_date: date


def _decimal(raw: Any) -> Decimal:
    if raw is None or raw == "":
        return Decimal("0")
    try:
        return Decimal(str(raw))
    except Exception:
        return Decimal("0")


def _toman(raw: Any) -> Decimal:
    return (_decimal(raw) / RIALS_PER_TOMAN).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _opt_toman(raw: Any) -> Decimal | None:
    if raw is None or raw == "":
        return None
    return _toman(raw)


def _str(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def _as_bool(raw: Any) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    return None


def _jalali_query(day: date) -> str:
    return jalali_date(day)


def _iter_chunks(
    from_date: date, to_date: date, *, chunk_days: int = CHUNK_DAYS
) -> list[tuple[date, date]]:
    chunks: list[tuple[date, date]] = []
    cursor = from_date
    while cursor <= to_date:
        end = min(cursor + timedelta(days=chunk_days - 1), to_date)
        chunks.append((cursor, end))
        cursor = end + timedelta(days=1)
    return chunks


def _extract_details(raw_doc: dict[str, Any]) -> list[dict[str, Any]]:
    details = field(raw_doc, "Details")
    if not isinstance(details, list):
        return []
    typed_list = cast("list[Any]", details)
    return [cast("dict[str, Any]", item) for item in typed_list if isinstance(item, dict)]


def _invoice_header_input(kind: str, raw: dict[str, Any], ext_id: int) -> InvoiceHeaderInput:
    counterparty_name = (
        _str(field(raw, "BuyerName"))
        if kind == "sale"
        else _str(field(raw, "SellerName", "BuyerName"))
    )
    counterparty_code = (
        integer(field(raw, "BuyerCode"))
        if kind == "sale"
        else integer(field(raw, "SellerCode", "BuyerCode"))
    )
    return InvoiceHeaderInput(
        kind=kind,
        external_id=ext_id,
        number=integer(field(raw, "Number")),
        invoice_date=invoice_date(field(raw, "Date")),
        sale_type_id=integer(field(raw, "SaleTypeId")),
        ware_id=integer(field(raw, "WareId")),
        is_cancel=bool(_as_bool(field(raw, "IsCancel"))),
        is_confirmed=_as_bool(field(raw, "isConfirm", "IsConfirm")),
        is_checked_out=_as_bool(field(raw, "IsCheckedout", "IsCheckedOut")),
        counterparty_code=counterparty_code,
        counterparty_name=counterparty_name[:255] if counterparty_name else None,
        payment_terms=(_str(field(raw, "SaleTerms", "PaymentTerms")) or None),
        net_total=_toman(invoice_net_total_rial(raw)),
        linear_discounts=_toman(field(raw, "Totallineardiscounts", "TotalLinearDiscounts")),
        linear_additions=_toman(field(raw, "TotalLinearAdditions")),
        footer_discounts=_toman(field(raw, "Kosoorat")),
        footer_additions=_toman(field(raw, "Ezafat")),
        description=_str(field(raw, "Description")),
    )


def _invoice_line_inputs(
    header_raw: dict[str, Any],
    details: list[dict[str, Any]],
    vat_lookup: VatLookup,
) -> list[InvoiceLineInput]:
    if not details:
        return []
    vat_rates = vat_rates_for_lines(details, lookup=vat_lookup)
    raw_amounts = [line_net_rial(line) for line in details]
    allocated_toman = allocate_invoice_line_amounts(
        raw_amounts,
        net_total_rial=invoice_net_total_rial(header_raw),
        vat_rates=vat_rates,
    )
    out: list[InvoiceLineInput] = []
    for line, net_toman in zip(details, allocated_toman, strict=True):
        qty = _decimal(field(line, "TotalCount", "Count"))
        good_id = integer(field(line, "goodid", "goodId"))
        sku = _str(field(line, "goodcode", "goodCode"))
        name = _str(field(line, "goodname", "goodName")) or sku or "کالای بدون نام"
        out.append(
            InvoiceLineInput(
                good_id=good_id,
                sku=sku[:64] if sku else None,
                name=name[:255],
                quantity=qty if qty > 0 else Decimal("0"),
                unit_price=_opt_toman(field(line, "UnitPrice")),
                total_price=_opt_toman(field(line, "TotalPrice")),
                linear_off_price=_toman(field(line, "LinearOffPrice")),
                linear_add_price=_toman(field(line, "AdditionPrice")),
                net_amount=Decimal(net_toman),
                brand=_str(field(line, "Brand")),
                supplier=_str(field(line, "Supplier")),
            )
        )
    return out


def _warehouse_doc_inputs(
    kind: str, raw: dict[str, Any]
) -> tuple[WarehouseDocHeaderInput, list[WarehouseDocLineInput]] | None:
    ext_id = integer(field(raw, "id"))
    if ext_id is None:
        return None
    raw_lines = _extract_details(raw)
    lines: list[WarehouseDocLineInput] = []
    total_qty = Decimal("0")
    total_value = Decimal("0")
    for line in raw_lines:
        qty = _decimal(field(line, "TotalCount", "Count"))
        val = _toman(field(line, "TotalValue", "TotalPrice"))
        good_id = integer(field(line, "goodid", "goodId"))
        sku = _str(field(line, "goodcode", "goodCode"))
        name = _str(field(line, "goodname", "goodName")) or sku or "کالای بدون نام"
        lines.append(
            WarehouseDocLineInput(
                good_id=good_id,
                sku=sku[:64] if sku else None,
                name=name[:255],
                quantity=qty if qty > 0 else Decimal("0"),
                total_value=val if val > 0 else Decimal("0"),
            )
        )
        if qty > 0:
            total_qty += qty
        if val > 0:
            total_value += val
    counterparty = (
        _str(field(raw, "SupplierName")) if kind == "receipt" else _str(field(raw, "ReceiverName"))
    )
    doc_type = (
        _str(field(raw, "receiptType", "rtype"))
        if kind == "receipt"
        else _str(field(raw, "DraftType", "dtype"))
    )
    header = WarehouseDocHeaderInput(
        kind=kind,
        external_id=ext_id,
        number=integer(field(raw, "Number")),
        doc_date=invoice_date(field(raw, "Date")),
        ware_id=integer(field(raw, "WareId")),
        ware_name=_str(field(raw, "wareName")),
        doc_type=doc_type,
        return_sale_factor_id=integer(field(raw, "ReturnSaleFactorId")),
        return_buy_factor_id=integer(field(raw, "ReturnBuyFactorId")),
        sale_id=integer(field(raw, "SaleId")),
        buy_id=integer(field(raw, "BuyId")),
        counterparty_name=counterparty,
        total_qty=total_qty,
        total_value=total_value,
        description=_str(field(raw, "Description")),
    )
    return header, lines


def record_daily_stock_snapshot(session: Session, *, snapshot_date: date | None = None) -> int:
    """Capture today's stock and prices for every active product (idempotent)."""
    day = snapshot_date or (datetime.now(UTC) + TEHRAN_OFFSET).date()
    products = ProductRepository(session).purchase_catalog()
    # Read ware_remain safely via active ORM products for accurate per-warehouse stock.
    rows = [
        StockSnapshotInput(
            product_id=row.id,
            stock=Decimal(str(row.stock)),
            ware_remain=None,
            price=Decimal(str(row.price)),
            buy_price=Decimal(str(row.buy_price)) if row.buy_price is not None else None,
        )
        for row in products
    ]
    return ParsinaHistoryRepository(session).upsert_stock_snapshots(day, rows)


class ParsinaHistorySyncService:
    def __init__(
        self,
        session: Session,
        *,
        settings: ParsinaSettings | None = None,
        transport: BaseTransport | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._transport = transport
        self._repo = ParsinaHistoryRepository(session)
        self._state_repo = ParsinaHistorySyncStateRepository(session)
        self._products = ProductRepository(session)
        self._sale_types = SaleTypeRepository(session)

    def _effective_settings(self) -> ParsinaSettings:
        if self._settings is not None:
            return self._settings
        return resolve_parsina_settings(self._session).settings

    @property
    def configured(self) -> bool:
        return self._effective_settings().is_configured

    def state(self) -> Any:
        return self._state_repo.get()

    def acquire(self) -> datetime:
        if not self.configured:
            raise HistorySyncNotConfiguredError("اتصال پارسینا تنظیم نشده است")
        now = datetime.now(UTC)
        if not self._state_repo.try_acquire(now=now, lock_seconds=HISTORY_LOCK_SECONDS):
            raise HistorySyncBusyError("همگام‌سازی سوابق پارسینا در حال اجرا است")
        return now

    def run(
        self,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        force_details: bool = False,
    ) -> HistorySyncResult:
        self.acquire()
        return self.run_acquired(lookback_days=lookback_days, force_details=force_details)

    def run_acquired(
        self,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        force_details: bool = False,
    ) -> HistorySyncResult:
        now = datetime.now(UTC)
        bounded_days = max(1, min(lookback_days, MAX_LOOKBACK_DAYS))
        today = (now + TEHRAN_OFFSET).date()
        from_date = today - timedelta(days=bounded_days - 1)
        try:
            settings = self._effective_settings()
            if not settings.is_configured:
                raise HistorySyncNotConfiguredError("اتصال پارسینا تنظیم نشده است")
            snapshots = record_daily_stock_snapshot(self._session, snapshot_date=today)
            with parsina_client(settings, transport=self._transport) as client:
                sale_count = self._sync_invoices(
                    client,
                    kind="sale",
                    from_date=from_date,
                    to_date=today,
                    force_details=force_details,
                )
                purchase_count = self._sync_invoices(
                    client,
                    kind="purchase",
                    from_date=from_date,
                    to_date=today,
                    force_details=force_details,
                )
                wh_count = self._sync_warehouse_docs(client, from_date=from_date, to_date=today)
            self._state_repo.record_result(
                attempted_at=now,
                sale_invoices=sale_count,
                purchase_invoices=purchase_count,
                warehouse_docs=wh_count,
                snapshots=snapshots,
                synced_from_date=from_date,
                synced_to_date=today,
            )
            self._state_repo.release(success=True)
            return HistorySyncResult(
                sale_invoices=sale_count,
                purchase_invoices=purchase_count,
                warehouse_docs=wh_count,
                snapshots=snapshots,
                from_date=from_date,
                to_date=today,
            )
        except Exception as exc:  # noqa: BLE001 — persisted into sync state
            self._session.rollback()
            message = f"خطای همگام‌سازی سوابق پارسینا: {exc}"
            self._state_repo.record_failure(attempted_at=now, error=message)
            self._state_repo.release(success=False, error=message)
            log.warning("parsina history sync failed: %s", exc)
            raise

    def _vat_lookup(self, details_lists: list[list[dict[str, Any]]]) -> VatLookup:
        flat = [line for group in details_lists for line in group]
        external_ids, skus = vat_lookup_keys(flat)
        return self._products.vat_rates(external_ids=external_ids, skus=skus)

    def _sync_invoices(
        self,
        client: ParsinaClient,
        *,
        kind: str,
        from_date: date,
        to_date: date,
        force_details: bool,
    ) -> int:
        recent_cutoff = to_date - timedelta(days=RECENT_REFRESH_DAYS)
        total = 0
        for chunk_start, chunk_end in _iter_chunks(from_date, to_date):
            raw_headers = client.invoices(
                kind=kind,
                from_date=_jalali_query(chunk_start),
                to_date=_jalali_query(chunk_end),
            )
            keyed: list[tuple[int, dict[str, Any], date | None]] = []
            for raw in raw_headers:
                ext_id = integer(field(raw, "id"))
                if ext_id is None:
                    continue
                keyed.append((ext_id, raw, invoice_date(field(raw, "Date"))))
            if not keyed:
                continue
            existing_with_lines = self._repo.existing_invoice_ids_with_lines(
                kind, [ext_id for ext_id, _raw, _d in keyed]
            )
            need_details: list[int] = []
            for ext_id, _raw, inv_date in keyed:
                if (
                    force_details
                    or ext_id not in existing_with_lines
                    or (inv_date is not None and inv_date >= recent_cutoff)
                ):
                    need_details.append(ext_id)
            fetched_details: dict[int, list[dict[str, Any]]] = {}
            if need_details:
                results = invoice_details_many(
                    client,
                    kind=kind,
                    invoice_ids=cast("list[int | None]", need_details),
                )
                for ext_id, rows in zip(need_details, results, strict=True):
                    if rows is not None:
                        fetched_details[ext_id] = rows
            vat_lookup = self._vat_lookup(list(fetched_details.values()))
            for ext_id, raw, _inv_date in keyed:
                header = _invoice_header_input(kind, raw, ext_id)
                lines: list[InvoiceLineInput] | None = None
                if ext_id in fetched_details:
                    lines = _invoice_line_inputs(raw, fetched_details[ext_id], vat_lookup)
                self._repo.upsert_invoice(header, lines)
                total += 1
            self._session.commit()
        return total

    def _sync_warehouse_docs(
        self,
        client: ParsinaClient,
        *,
        from_date: date,
        to_date: date,
    ) -> int:
        total = 0
        for chunk_start, chunk_end in _iter_chunks(from_date, to_date):
            start_s = _jalali_query(chunk_start)
            end_s = _jalali_query(chunk_end)
            for kind, fetcher in (
                ("receipt", client.warehouse_receipts),
                ("draft", client.warehouse_drafts),
            ):
                try:
                    raw_docs = fetcher(from_date=start_s, to_date=end_s)
                except ParsinaError as exc:
                    # Warehouse endpoints are optional on older Parsina builds.
                    log.warning("parsina %s docs unavailable: %s", kind, exc)
                    continue
                for raw in raw_docs:
                    parsed = _warehouse_doc_inputs(kind, raw)
                    if parsed is None:
                        continue
                    header, lines = parsed
                    self._repo.upsert_warehouse_doc(header, lines)
                    total += 1
                self._session.commit()
        return total

    def load_report_out(
        self,
        *,
        kind: ReportKind,
        period: str,
        from_date: date,
        to_date: date,
    ) -> ReportOut | None:
        """Build a full, uncapped `ReportOut` from persisted invoices when covered.

        Coverage is checked against `ParsinaHistorySyncState.synced_from_date` /
        `synced_to_date` first (so quiet days at the edges of a synced window
        still count as covered), falling back to observed invoice date bounds
        when rows were populated directly.
        """
        state = self._state_repo.get()
        covered = bool(
            state.synced_from_date is not None
            and state.synced_to_date is not None
            and state.synced_from_date <= from_date
            and state.synced_to_date >= to_date
        )
        if not covered:
            coverage = self._repo.invoice_coverage()
            info = coverage.get(kind)
            if info is None or info["count"] <= 0:
                return None
            min_date: date | None = info["min_date"]
            max_date: date | None = info["max_date"]
            if min_date is None or max_date is None or min_date > from_date or max_date < to_date:
                return None
        sale_types = {row.id: row.title for row in self._sale_types.list()}
        rows = self._repo.list_invoices(kind, from_date=from_date, to_date=to_date)
        invoices: list[ReportInvoiceOut] = []
        total_amount = 0
        total_qty = 0.0
        for row in rows:
            lines = [
                ReportLineOut(
                    good_id=line.good_id,
                    sku=line.sku,
                    name=line.name,
                    quantity=float(line.quantity),
                    amount=int(round(float(line.net_amount))),
                )
                for line in row.lines
            ]
            qty_sum = sum(line.quantity for line in lines)
            amt = int(round(float(row.net_total)))
            total_amount += amt
            total_qty += qty_sum
            invoices.append(
                ReportInvoiceOut(
                    id=row.external_id,
                    number=row.number,
                    date=row.invoice_date,
                    counterparty=row.counterparty_name,
                    sale_type_id=row.sale_type_id,
                    sale_type_title=sale_types.get(row.sale_type_id)
                    if row.sale_type_id is not None
                    else None,
                    amount=amt,
                    quantity=round(qty_sum, 3),
                    lines=lines,
                )
            )
        products = aggregate_products(invoices)
        today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        return ReportOut(
            kind=kind,
            view="product",
            period=period,
            from_date=from_date,
            to_date=to_date,
            periods=available_periods(today=today),
            sale_types=[],
            totals=ReportTotalsOut(
                amount=total_amount,
                invoice_count=len(invoices),
                quantity=round(total_qty, 3),
                product_count=len(products),
            ),
            invoices=invoices,
            products=products,
            breakdown=[],
            configured=True,
            partial=False,
        )


def _history_due(session: Session, *, interval_minutes: int) -> bool:
    last_attempt = ParsinaHistorySyncStateRepository(session).get().last_attempt_at
    if last_attempt is not None:
        if last_attempt.tzinfo is None:
            last_attempt = last_attempt.replace(tzinfo=UTC)
        if datetime.now(UTC) < last_attempt + timedelta(minutes=interval_minutes):
            return False
    return True


def run_scheduled_history_sync(
    *,
    session_factory: Callable[[], Session],
    interval_minutes: int = HISTORY_SYNC_INTERVAL_MINUTES,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    transport: BaseTransport | None = None,
) -> HistorySyncResult | None:
    """Periodic background mirror for invoices, warehouse docs, and snapshots."""
    app_settings = get_settings()
    if app_settings.source_mode != "parsina":
        return None
    with session_factory() as session:
        effective = resolve_parsina_settings(session).settings
        if not effective.is_configured or not effective.parsina_sync_enabled:
            return None
        if not _history_due(session, interval_minutes=interval_minutes):
            return None
        try:
            return ParsinaHistorySyncService(session, transport=transport).run(
                lookback_days=lookback_days
            )
        except (HistorySyncBusyError, HistorySyncNotConfiguredError):
            return None
