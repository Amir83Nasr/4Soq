"""Repositories for persisted Parsina history (snapshots, invoices, warehouse docs)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.models.base import utcnow
from app.models.parsina_history import (
    HISTORY_SYNC_STATE_ID,
    ParsinaHistorySyncState,
    ParsinaInvoice,
    ParsinaInvoiceLine,
    ParsinaWarehouseDoc,
    ParsinaWarehouseDocLine,
    ProductStockSnapshot,
)

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult


class InvoiceLineInput(NamedTuple):
    good_id: int | None
    sku: str | None
    name: str
    quantity: Decimal
    unit_price: Decimal | None
    total_price: Decimal | None
    linear_off_price: Decimal
    linear_add_price: Decimal
    net_amount: Decimal
    brand: str | None
    supplier: str | None


class InvoiceHeaderInput(NamedTuple):
    kind: str
    external_id: int
    number: int | None
    invoice_date: date | None
    sale_type_id: int | None
    ware_id: int | None
    is_cancel: bool
    is_confirmed: bool | None
    is_checked_out: bool | None
    counterparty_code: int | None
    counterparty_name: str | None
    payment_terms: str | None
    net_total: Decimal
    linear_discounts: Decimal
    linear_additions: Decimal
    footer_discounts: Decimal
    footer_additions: Decimal
    description: str | None


class WarehouseDocLineInput(NamedTuple):
    good_id: int | None
    sku: str | None
    name: str
    quantity: Decimal
    total_value: Decimal


class WarehouseDocHeaderInput(NamedTuple):
    kind: str
    external_id: int
    number: int | None
    doc_date: date | None
    ware_id: int | None
    ware_name: str | None
    doc_type: str | None
    return_sale_factor_id: int | None
    return_buy_factor_id: int | None
    sale_id: int | None
    buy_id: int | None
    counterparty_name: str | None
    total_qty: Decimal
    total_value: Decimal
    description: str | None


class StockSnapshotInput(NamedTuple):
    product_id: int
    stock: Decimal
    ware_remain: Decimal | None
    price: Decimal
    buy_price: Decimal | None


def _acquired_by_us(state: ParsinaHistorySyncState | None, now: datetime) -> bool:
    if state is None or state.running_since is None:
        return False
    acquired_at = state.running_since
    if acquired_at.tzinfo is None:
        acquired_at = acquired_at.replace(tzinfo=UTC)
    return acquired_at == now


class ParsinaHistorySyncStateRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def ensure_state(self) -> ParsinaHistorySyncState:
        state = self._session.get(ParsinaHistorySyncState, HISTORY_SYNC_STATE_ID)
        if state is None:
            state = ParsinaHistorySyncState(id=HISTORY_SYNC_STATE_ID)
            self._session.add(state)
            self._session.flush()
        return state

    def get(self) -> ParsinaHistorySyncState:
        return self.ensure_state()

    def try_acquire(self, *, now: datetime, lock_seconds: int) -> bool:
        self.ensure_state()
        self._session.commit()
        result = self._session.execute(
            update(ParsinaHistorySyncState)
            .where(
                ParsinaHistorySyncState.id == HISTORY_SYNC_STATE_ID,
                or_(
                    ParsinaHistorySyncState.lock_until.is_(None),
                    ParsinaHistorySyncState.lock_until < now,
                ),
            )
            .values(lock_until=now + timedelta(seconds=lock_seconds), running_since=now)
            .execution_options(synchronize_session="fetch")
        )
        self._session.commit()
        rowcount = cast("CursorResult[Any]", result).rowcount
        if rowcount >= 0:
            return rowcount == 1
        return _acquired_by_us(
            self._session.get(ParsinaHistorySyncState, HISTORY_SYNC_STATE_ID), now
        )

    def release(self, *, success: bool, error: str | None = None) -> None:
        state = self.ensure_state()
        state.lock_until = None
        state.running_since = None
        if not success:
            state.last_error = (error or "خطای نامشخص")[:500]
        self._session.commit()

    def record_result(
        self,
        *,
        attempted_at: datetime,
        sale_invoices: int,
        purchase_invoices: int,
        warehouse_docs: int,
        snapshots: int,
        synced_from_date: date | None,
        synced_to_date: date | None,
    ) -> None:
        state = self.ensure_state()
        state.last_attempt_at = attempted_at
        state.last_success_at = attempted_at
        state.last_error = None
        state.last_sale_invoices = sale_invoices
        state.last_purchase_invoices = purchase_invoices
        state.last_warehouse_docs = warehouse_docs
        state.last_snapshots = snapshots
        state.synced_from_date = synced_from_date
        state.synced_to_date = synced_to_date
        self._session.commit()

    def record_failure(self, *, attempted_at: datetime, error: str) -> None:
        state = self.ensure_state()
        state.last_attempt_at = attempted_at
        state.last_error = error[:500]
        self._session.commit()


class ParsinaHistoryRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ── Daily stock snapshots ─────────────────────────────────────────

    def upsert_stock_snapshots(
        self,
        snapshot_date: date,
        rows: Sequence[StockSnapshotInput],
    ) -> int:
        if not rows:
            return 0
        now = utcnow()
        product_ids = [row.product_id for row in rows]
        existing = {
            snap.product_id: snap
            for snap in self._session.execute(
                select(ProductStockSnapshot).where(
                    ProductStockSnapshot.snapshot_date == snapshot_date,
                    ProductStockSnapshot.product_id.in_(product_ids),
                )
            ).scalars()
        }
        for row in rows:
            snap = existing.get(row.product_id)
            if snap is None:
                self._session.add(
                    ProductStockSnapshot(
                        snapshot_date=snapshot_date,
                        product_id=row.product_id,
                        stock=row.stock,
                        ware_remain=row.ware_remain,
                        price=row.price,
                        buy_price=row.buy_price,
                        recorded_at=now,
                    )
                )
            else:
                snap.stock = row.stock
                snap.ware_remain = row.ware_remain
                snap.price = row.price
                snap.buy_price = row.buy_price
                snap.recorded_at = now
        self._session.flush()
        return len(rows)

    def stock_snapshot_days(self) -> int:
        return int(
            self._session.execute(
                select(func.count(func.distinct(ProductStockSnapshot.snapshot_date)))
            ).scalar_one()
        )

    def stock_history_for_products(
        self, product_ids: Sequence[int], *, since_date: date
    ) -> dict[int, dict[str, Any]]:
        if not product_ids:
            return {}
        rows = self._session.execute(
            select(
                ProductStockSnapshot.product_id,
                ProductStockSnapshot.snapshot_date,
                ProductStockSnapshot.stock,
            )
            .where(
                ProductStockSnapshot.product_id.in_(product_ids),
                ProductStockSnapshot.snapshot_date >= since_date,
            )
            .order_by(ProductStockSnapshot.product_id, ProductStockSnapshot.snapshot_date)
        ).all()
        grouped: dict[int, list[tuple[date, float]]] = {}
        for product_id, snap_date, stock in rows:
            grouped.setdefault(int(product_id), []).append((snap_date, float(stock)))
        out: dict[int, dict[str, Any]] = {}
        for product_id, series in grouped.items():
            values = [v for _d, v in series]
            out[product_id] = {
                "days": len(series),
                "first_date": series[0][0].isoformat(),
                "first_stock": round(values[0], 3),
                "last_date": series[-1][0].isoformat(),
                "last_stock": round(values[-1], 3),
                "min_stock": round(min(values), 3),
                "max_stock": round(max(values), 3),
            }
        return out

    # ── Invoices ──────────────────────────────────────────────────────

    def existing_invoice_ids_with_lines(self, kind: str, external_ids: Sequence[int]) -> set[int]:
        if not external_ids:
            return set()
        rows = self._session.execute(
            select(ParsinaInvoice.external_id)
            .join(ParsinaInvoiceLine, ParsinaInvoiceLine.invoice_id == ParsinaInvoice.id)
            .where(ParsinaInvoice.kind == kind, ParsinaInvoice.external_id.in_(external_ids))
            .distinct()
        ).scalars()
        return {int(ext_id) for ext_id in rows}

    def upsert_invoice(
        self,
        header: InvoiceHeaderInput,
        lines: Sequence[InvoiceLineInput] | None = None,
    ) -> ParsinaInvoice:
        now = utcnow()
        row = (
            self._session.execute(
                select(ParsinaInvoice)
                .options(selectinload(ParsinaInvoice.lines))
                .where(
                    ParsinaInvoice.kind == header.kind,
                    ParsinaInvoice.external_id == header.external_id,
                )
            )
            .scalars()
            .one_or_none()
        )
        if row is None:
            row = ParsinaInvoice(kind=header.kind, external_id=header.external_id)
            self._session.add(row)
        row.number = header.number
        row.invoice_date = header.invoice_date
        row.sale_type_id = header.sale_type_id
        row.ware_id = header.ware_id
        row.is_cancel = header.is_cancel
        row.is_confirmed = header.is_confirmed
        row.is_checked_out = header.is_checked_out
        row.counterparty_code = header.counterparty_code
        row.counterparty_name = header.counterparty_name
        row.payment_terms = header.payment_terms
        row.net_total = header.net_total
        row.linear_discounts = header.linear_discounts
        row.linear_additions = header.linear_additions
        row.footer_discounts = header.footer_discounts
        row.footer_additions = header.footer_additions
        row.description = header.description
        row.synced_at = now
        self._session.flush()
        if lines is not None:
            row.lines.clear()
            self._session.flush()
            for line in lines:
                row.lines.append(
                    ParsinaInvoiceLine(
                        good_id=line.good_id,
                        sku=line.sku,
                        name=line.name[:255],
                        quantity=line.quantity,
                        unit_price=line.unit_price,
                        total_price=line.total_price,
                        linear_off_price=line.linear_off_price,
                        linear_add_price=line.linear_add_price,
                        net_amount=line.net_amount,
                        brand=line.brand[:120] if line.brand else None,
                        supplier=line.supplier[:255] if line.supplier else None,
                    )
                )
            self._session.flush()
        return row

    def list_invoices(
        self,
        kind: str,
        *,
        from_date: date,
        to_date: date,
        include_cancelled: bool = False,
    ) -> list[ParsinaInvoice]:
        stmt = (
            select(ParsinaInvoice)
            .options(selectinload(ParsinaInvoice.lines))
            .where(
                ParsinaInvoice.kind == kind,
                ParsinaInvoice.invoice_date >= from_date,
                ParsinaInvoice.invoice_date <= to_date,
            )
            .order_by(ParsinaInvoice.invoice_date.desc(), ParsinaInvoice.external_id.desc())
        )
        if not include_cancelled:
            stmt = stmt.where(ParsinaInvoice.is_cancel.is_(False))
        return list(self._session.execute(stmt).unique().scalars().all())

    def invoice_coverage(self) -> dict[str, Any]:
        rows = self._session.execute(
            select(
                ParsinaInvoice.kind,
                func.count(ParsinaInvoice.id),
                func.min(ParsinaInvoice.invoice_date),
                func.max(ParsinaInvoice.invoice_date),
            ).group_by(ParsinaInvoice.kind)
        ).all()
        by_kind: dict[str, dict[str, Any]] = {}
        for kind, count, min_d, max_d in rows:
            by_kind[str(kind)] = {
                "count": int(count),
                "min_date": min_d,
                "max_date": max_d,
            }
        return by_kind

    def top_suppliers(
        self, *, from_date: date, to_date: date, limit: int = 10
    ) -> list[dict[str, Any]]:
        rows = self._session.execute(
            select(
                ParsinaInvoice.counterparty_name,
                func.count(ParsinaInvoice.id).label("invoice_count"),
                func.coalesce(func.sum(ParsinaInvoice.net_total), 0).label("total_amount"),
            )
            .where(
                ParsinaInvoice.kind == "purchase",
                ParsinaInvoice.is_cancel.is_(False),
                ParsinaInvoice.invoice_date >= from_date,
                ParsinaInvoice.invoice_date <= to_date,
                ParsinaInvoice.counterparty_name.is_not(None),
            )
            .group_by(ParsinaInvoice.counterparty_name)
            .order_by(func.sum(ParsinaInvoice.net_total).desc())
            .limit(max(limit, 1))
        ).all()
        return [
            {
                "supplier": str(name),
                "invoice_count": int(count),
                "amount_toman": int(round(float(total))),
            }
            for name, count, total in rows
            if name
        ]

    # ── Warehouse docs & returns ──────────────────────────────────────

    def upsert_warehouse_doc(
        self,
        header: WarehouseDocHeaderInput,
        lines: Sequence[WarehouseDocLineInput],
    ) -> ParsinaWarehouseDoc:
        now = utcnow()
        row = (
            self._session.execute(
                select(ParsinaWarehouseDoc)
                .options(selectinload(ParsinaWarehouseDoc.lines))
                .where(
                    ParsinaWarehouseDoc.kind == header.kind,
                    ParsinaWarehouseDoc.external_id == header.external_id,
                )
            )
            .scalars()
            .one_or_none()
        )
        if row is None:
            row = ParsinaWarehouseDoc(kind=header.kind, external_id=header.external_id)
            self._session.add(row)
        row.number = header.number
        row.doc_date = header.doc_date
        row.ware_id = header.ware_id
        row.ware_name = header.ware_name[:120] if header.ware_name else None
        row.doc_type = header.doc_type[:120] if header.doc_type else None
        row.return_sale_factor_id = header.return_sale_factor_id
        row.return_buy_factor_id = header.return_buy_factor_id
        row.sale_id = header.sale_id
        row.buy_id = header.buy_id
        row.counterparty_name = header.counterparty_name[:255] if header.counterparty_name else None
        row.total_qty = header.total_qty
        row.total_value = header.total_value
        row.description = header.description
        row.synced_at = now
        self._session.flush()
        row.lines.clear()
        self._session.flush()
        for line in lines:
            row.lines.append(
                ParsinaWarehouseDocLine(
                    good_id=line.good_id,
                    sku=line.sku[:64] if line.sku else None,
                    name=line.name[:255],
                    quantity=line.quantity,
                    total_value=line.total_value,
                )
            )
        self._session.flush()
        return row

    def returns_summary(self, *, from_date: date, to_date: date, limit: int = 10) -> dict[str, Any]:
        docs = list(
            self._session.execute(
                select(ParsinaWarehouseDoc)
                .options(selectinload(ParsinaWarehouseDoc.lines))
                .where(
                    ParsinaWarehouseDoc.doc_date >= from_date,
                    ParsinaWarehouseDoc.doc_date <= to_date,
                    or_(
                        ParsinaWarehouseDoc.return_sale_factor_id.is_not(None),
                        ParsinaWarehouseDoc.return_buy_factor_id.is_not(None),
                    ),
                )
            )
            .unique()
            .scalars()
            .all()
        )
        sale_docs = [d for d in docs if d.return_sale_factor_id is not None]
        buy_docs = [d for d in docs if d.return_buy_factor_id is not None]

        def top_items(items: Sequence[ParsinaWarehouseDoc]) -> list[dict[str, Any]]:
            grouped: dict[tuple[int | None, str | None, str], dict[str, Any]] = {}
            for doc in items:
                for line in doc.lines:
                    key = (line.good_id, line.sku, line.name)
                    bucket = grouped.setdefault(
                        key, {"sku": line.sku, "name": line.name, "quantity": 0.0, "value_toman": 0}
                    )
                    bucket["quantity"] = round(bucket["quantity"] + float(line.quantity), 3)
                    bucket["value_toman"] += int(round(float(line.total_value)))
            return sorted(
                grouped.values(),
                key=lambda b: (-b["quantity"], -b["value_toman"], b["name"]),
            )[: max(limit, 1)]

        return {
            "sale_returns": {
                "doc_count": len(sale_docs),
                "total_qty": round(sum(float(d.total_qty) for d in sale_docs), 3),
                "total_value_toman": int(round(sum(float(d.total_value) for d in sale_docs))),
                "top_products": top_items(sale_docs),
            },
            "purchase_returns": {
                "doc_count": len(buy_docs),
                "total_qty": round(sum(float(d.total_qty) for d in buy_docs), 3),
                "total_value_toman": int(round(sum(float(d.total_value) for d in buy_docs))),
                "top_products": top_items(buy_docs),
            },
        }
