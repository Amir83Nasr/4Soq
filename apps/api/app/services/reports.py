"""Report services — sales and purchase invoice reports.

Parsina's invoice list carries the header fields (date, counterparty, sale
type, net total); the product lines live in each invoice's detail endpoint.
A report scans details for at most `MAX_DETAIL_INVOICES` invoices and marks
the payload partial beyond that, mirroring the dashboard activity chart.

Development and the Staging simulation read deterministic demo invoices
(`app.integrations.report_demo`) so the pages work without Parsina credentials;
every other environment reads the live API.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from app.core.config import ParsinaSettings, get_parsina_settings, get_settings
from app.core.top_groups import TOP_GROUPS, TopGroup, top_group_of
from app.integrations.parsina import (
    ParsinaError,
    field,
    integer,
    invoice_details_many,
    parsina_client,
)
from app.integrations.report_demo import demo_report_invoices
from app.repositories import ProductRepository, PurchaseCatalogRow, SaleTypeRepository
from app.schemas import (
    CardexPeriod,
    ReportBreakdownOut,
    ReportInvoiceOut,
    ReportKind,
    ReportLineOut,
    ReportOut,
    ReportProductOut,
    ReportSaleTypeOut,
    ReportTotalsOut,
    ReportView,
)
from app.services.cardex import (
    TEHRAN_OFFSET,
    available_periods,
    invoice_date,
    jalali_date,
    select_window,
    toman_from_rial,
)
from app.services.invoice_amounts import (
    VatLookup,
    allocate_invoice_line_amounts,
    invoice_net_total_rial,
    line_net_rial,
    vat_lookup_keys,
    vat_rates_for_lines,
)
from app.services.parsina_connection import resolve_parsina_settings

if TYPE_CHECKING:
    from httpx import BaseTransport
    from sqlalchemy.orm import Session

log = logging.getLogger("charsooq.reports")

# One detail request per invoice; cap the scan so one report stays bounded.
# shortcut: product rows cover the first 200 invoices of the window, widen by
# storing aggregated invoice lines during sync if larger windows need exact rows.
MAX_DETAIL_INVOICES = 200
OTHER_CATEGORY = "سایر"
UNKNOWN_MODEL = "نامشخص"


def _quantity(raw: Any) -> float:
    try:
        return max(float(raw), 0.0)
    except (TypeError, ValueError):
        return 0.0


def _details(invoice: dict[str, Any]) -> list[dict[str, Any]]:
    rows = invoice.get("Details")
    if not isinstance(rows, list):
        return []
    typed = cast("list[Any]", rows)
    return [row for row in typed if isinstance(row, dict)]


def _title(raw: Any) -> str | None:
    text = str(raw).strip() if raw is not None else ""
    return text or None


def aggregate_products(invoices: list[ReportInvoiceOut]) -> list[ReportProductOut]:
    """Aggregate scanned invoice lines per product, highest amount first."""
    grouped: dict[tuple[int | None, str | None, str], dict[str, Any]] = {}
    for invoice in invoices:
        for line in invoice.lines:
            # Name is part of the key so two unidentified lines never merge.
            key = (line.good_id, line.sku, line.name)
            row = grouped.setdefault(
                key,
                {
                    "name": line.name,
                    "quantity": 0.0,
                    "amount": 0,
                    "invoices": set(),
                },
            )
            row["quantity"] += line.quantity
            row["amount"] += line.amount
            row["invoices"].add(invoice.id)
    total = sum(row["amount"] for row in grouped.values())
    return [
        ReportProductOut(
            good_id=good_id,
            sku=sku,
            name=row["name"],
            quantity=row["quantity"],
            amount=row["amount"],
            invoice_count=len(row["invoices"]),
            share_percent=round(row["amount"] / total * 100, 1) if total else 0.0,
        )
        for (good_id, sku, _name), row in sorted(
            grouped.items(), key=lambda item: item[1]["amount"], reverse=True
        )
    ]


def aggregate_breakdown(
    invoices: list[ReportInvoiceOut],
    *,
    external_categories: dict[int, str],
    sku_categories: dict[str, str],
) -> list[ReportBreakdownOut]:
    """Split scanned line amounts by catalog category and sale/purchase model.

    Categories and models are ordered by their report amount, highest first, so
    the chart's legend and axis stay stable for the same filtered report.
    """
    grouped: dict[tuple[str, str], int] = {}
    category_totals: dict[str, int] = {}
    model_totals: dict[str, int] = {}
    for invoice in invoices:
        model = invoice.sale_type_title or UNKNOWN_MODEL
        for line in invoice.lines:
            category = (
                (external_categories.get(line.good_id) if line.good_id is not None else None)
                or (sku_categories.get(line.sku) if line.sku else None)
                or OTHER_CATEGORY
            )
            amount = line.amount
            if amount <= 0:
                continue
            grouped[(category, model)] = grouped.get((category, model), 0) + amount
            category_totals[category] = category_totals.get(category, 0) + amount
            model_totals[model] = model_totals.get(model, 0) + amount
    categories = sorted(category_totals, key=lambda item: (-category_totals[item], item))
    models = sorted(model_totals, key=lambda item: (-model_totals[item], item))
    rows: list[ReportBreakdownOut] = []
    for category in categories:
        for model in models:
            amount = grouped.get((category, model), 0)
            if amount > 0:
                rows.append(ReportBreakdownOut(category=category, model=model, amount=amount))
    return rows


def _product_identity(product: ReportProductOut) -> tuple[str, object]:
    """Stable match key for a product across the current and previous periods."""
    if product.good_id is not None:
        return ("id", int(product.good_id))
    sku = (product.sku or "").strip()
    if sku:
        return ("sku", sku)
    return ("name", product.name.strip())


def _zero_product(product: ReportProductOut) -> ReportProductOut:
    """The same product with no activity in one of the compared periods."""
    return ReportProductOut(
        good_id=product.good_id,
        sku=product.sku,
        name=product.name,
        quantity=0.0,
        amount=0,
        invoice_count=0,
        share_percent=0.0,
    )


def _product_stock(
    product: ReportProductOut,
    *,
    by_id: dict[int, float],
    by_sku: dict[str, float],
) -> float | None:
    if product.good_id is not None and product.good_id in by_id:
        return by_id[product.good_id]
    sku = (product.sku or "").strip()
    return by_sku.get(sku) if sku else None


def _product_entry(
    product: ReportProductOut,
    previous: ReportProductOut | None,
    *,
    comparison_available: bool,
    stock: float | None,
    rank: int | None = None,
) -> dict[str, object]:
    previous_product = previous or _zero_product(product)
    entry: dict[str, object] = {
        "name": product.name,
        "sku": product.sku,
        "quantity": round(product.quantity, 3),
        "amount": product.amount,
        "invoice_count": product.invoice_count,
        "share_percent": product.share_percent,
        "previous_quantity": (
            round(previous_product.quantity, 3) if comparison_available else None
        ),
        "previous_amount": previous_product.amount if comparison_available else None,
        "quantity_change_percent": (
            _percent_change(product.quantity, previous_product.quantity)
            if comparison_available
            else None
        ),
        "amount_change_percent": (
            _percent_change(product.amount, previous_product.amount)
            if comparison_available
            else None
        ),
        "stock": stock,
    }
    if rank is not None:
        entry["rank"] = rank
    return entry


def _category_metrics(
    invoices: list[ReportInvoiceOut],
    *,
    external_categories: dict[int, str],
    sku_categories: dict[str, str],
) -> tuple[dict[str, float], dict[str, int]]:
    """Per-category quantity and amount using the report category lookup."""
    quantities: dict[str, float] = {}
    amounts: dict[str, int] = {}
    for invoice in invoices:
        for line in invoice.lines:
            if line.amount <= 0:
                continue
            category = (
                (external_categories.get(line.good_id) if line.good_id is not None else None)
                or (sku_categories.get(line.sku) if line.sku else None)
                or OTHER_CATEGORY
            )
            quantities[category] = quantities.get(category, 0.0) + line.quantity
            amounts[category] = amounts.get(category, 0) + line.amount
    return quantities, amounts


class ReportService:
    def __init__(
        self,
        session: Session,
        *,
        settings: ParsinaSettings | None = None,
        transport: BaseTransport | None = None,
    ) -> None:
        self._session = session
        self._products = ProductRepository(session)
        self._sale_types = SaleTypeRepository(session)
        self._settings = settings
        self._transport = transport

    def get(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
        sale_type_id: int | None = None,
        top_group: TopGroup | None = None,
        q: str = "",
        view: ReportView = "invoice",
    ) -> ReportOut:
        today = (datetime.now(UTC) + TEHRAN_OFFSET).date()
        periods = available_periods(today=today)
        window = select_window(
            period,
            periods=periods,
            from_date=from_date,
            to_date=to_date,
        )

        # Sale types also label purchase invoices (their SaleTypeId), so both
        # reports break down by the same model titles.
        sale_type_rows = self._sale_types.list()
        titles = {row.id: row.title for row in sale_type_rows}
        configured, invoices, partial = self._invoices(
            kind=kind,
            window=window,
            titles=titles,
            sale_type_id=sale_type_id if kind == "sale" else None,
        )

        category_lookup: tuple[dict[int, str], dict[str, str]] | None = None
        if top_group is not None:
            category_lookup = self.category_lookup()
            invoices = self._filter_top_group(invoices, top_group, lookup=category_lookup)

        needle = q.strip()
        filtered = [invoice for invoice in invoices if self._matches(invoice, needle)]
        products = aggregate_products(filtered)
        breakdown: list[ReportBreakdownOut] = []
        if any(invoice.lines for invoice in filtered):
            if category_lookup is None:
                category_lookup = self.category_lookup()
            external_categories, sku_categories = category_lookup
            breakdown = aggregate_breakdown(
                filtered,
                external_categories=external_categories,
                sku_categories=sku_categories,
            )
        options = self._sale_type_options(kind, titles, invoices)
        totals = ReportTotalsOut(
            amount=sum(invoice.amount for invoice in filtered),
            quantity=sum(invoice.quantity for invoice in filtered),
            invoice_count=len(filtered),
            product_count=len(products),
        )
        return ReportOut(
            kind=kind,
            view=view,
            period=window.key,
            from_date=window.from_date,
            to_date=window.to_date,
            periods=periods,
            configured=configured,
            partial=partial,
            sale_types=options,
            totals=totals,
            invoices=filtered if view == "invoice" else [],
            products=products if view == "product" else [],
            breakdown=breakdown,
        )

    # ── SOURCES ──────────────────────────────────────────────

    def _effective_settings(self) -> ParsinaSettings:
        if self._settings is not None or self._transport is not None:
            return self._settings or get_parsina_settings()
        return resolve_parsina_settings(self._session).settings

    def header_totals(
        self,
        *,
        kind: ReportKind,
        from_date: date,
        to_date: date,
        sale_type_id: int | None = None,
    ) -> tuple[bool, int | None, int | None]:
        """Header-only totals for one window: (configured, amount, invoice count).

        Used for the AI previous-period comparison: one invoice-list request,
        no detail scan. `None` totals mean the list was unavailable.
        """
        app_settings = get_settings()
        if app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None:
            window = CardexPeriod(
                key="custom",
                label="بازه مقایسه",
                from_date=from_date,
                to_date=to_date,
            )
            _, invoices, _ = self._invoices(
                kind=kind,
                window=window,
                titles={},
                sale_type_id=sale_type_id,
            )
            return True, sum(invoice.amount for invoice in invoices), len(invoices)

        settings = self._effective_settings()
        if not settings.is_configured:
            return False, None, None
        try:
            with parsina_client(settings, transport=self._transport) as client:
                headers = client.invoices(
                    kind=kind,
                    from_date=jalali_date(from_date),
                    to_date=jalali_date(to_date),
                )
        except ParsinaError:
            log.warning("report %s comparison invoice list unavailable", kind)
            return True, None, None
        active = [header for header in headers if field(header, "IsCancel") is not True]
        if sale_type_id is not None:
            active = [
                header for header in active if integer(field(header, "SaleTypeId")) == sale_type_id
            ]
        amount = sum(toman_from_rial(field(header, "NetTotal")) for header in active)
        return True, amount, len(active)

    def _invoices(
        self,
        *,
        kind: str,
        window: CardexPeriod,
        titles: dict[int, str],
        sale_type_id: int | None,
    ) -> tuple[bool, list[ReportInvoiceOut], bool]:
        app_settings = get_settings()
        if app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None:
            raw = demo_report_invoices(
                kind=kind,
                from_date=window.from_date,
                to_date=window.to_date,
                products=self._products.report_catalog(),
                sale_types=self._sale_types.list(),
            )
            details_list = [_details(invoice) for invoice in raw]
            vat_lookup = self._vat_lookup(details_list)
            invoices = [
                self._invoice(
                    invoice,
                    details,
                    kind=kind,
                    titles=titles,
                    vat_lookup=vat_lookup,
                )
                for invoice, details in zip(raw, details_list, strict=True)
            ]
            if sale_type_id is not None:
                invoices = [row for row in invoices if row.sale_type_id == sale_type_id]
            return True, invoices, False

        settings = self._effective_settings()
        if not settings.is_configured:
            return False, [], False

        headers: list[dict[str, Any]] = []
        with parsina_client(settings, transport=self._transport) as client:
            try:
                headers = client.invoices(
                    kind=kind,
                    from_date=jalali_date(window.from_date),
                    to_date=jalali_date(window.to_date),
                )
            except ParsinaError:
                log.warning("report %s invoice list unavailable", kind)

            active = [header for header in headers if field(header, "IsCancel") is not True]
            if sale_type_id is not None:
                active = [
                    header
                    for header in active
                    if integer(field(header, "SaleTypeId")) == sale_type_id
                ]
            scanned = active[:MAX_DETAIL_INVOICES]
            invoice_ids = [integer(field(header, "id")) for header in scanned]
            details_list = invoice_details_many(client, kind=kind, invoice_ids=invoice_ids)
            resolved_details = [details or [] for details in details_list]
            vat_lookup = self._vat_lookup(resolved_details)
            invoices = [
                self._invoice(
                    header,
                    details,
                    kind=kind,
                    titles=titles,
                    vat_lookup=vat_lookup,
                )
                for header, details in zip(scanned, resolved_details, strict=True)
            ]
        return True, invoices, len(active) > len(scanned)

    def _vat_lookup(self, details_list: list[list[dict[str, Any]]]) -> VatLookup:
        lines = [line for details in details_list for line in details]
        external_ids, skus = vat_lookup_keys(lines)
        return self._products.vat_rates(external_ids=external_ids, skus=skus)

    def _invoice(
        self,
        invoice: dict[str, Any],
        details: list[dict[str, Any]],
        *,
        kind: str,
        titles: dict[int, str],
        vat_lookup: VatLookup | None = None,
    ) -> ReportInvoiceOut:
        net_total = invoice_net_total_rial(invoice)
        line_amounts = allocate_invoice_line_amounts(
            [line_net_rial(line) for line in details],
            net_total_rial=net_total,
            vat_rates=vat_rates_for_lines(details, lookup=vat_lookup),
        )
        lines = [
            self._line(line, amount=amount)
            for line, amount in zip(details, line_amounts, strict=True)
        ]
        sale_type_id = integer(field(invoice, "SaleTypeId"))
        sale_type_title = titles.get(sale_type_id) if sale_type_id is not None else None
        counterparty = (
            field(invoice, "BuyerName") if kind == "sale" else field(invoice, "SellerName")
        )
        amount = toman_from_rial(field(invoice, "NetTotal"))
        return ReportInvoiceOut(
            id=integer(field(invoice, "id")) or 0,
            number=integer(field(invoice, "Number")),
            date=invoice_date(field(invoice, "Date")),
            counterparty=_title(counterparty),
            sale_type_id=sale_type_id,
            sale_type_title=sale_type_title or _title(field(invoice, "SaleTerms")),
            quantity=sum(line.quantity for line in lines),
            amount=amount or sum(line.amount for line in lines),
            lines=lines,
        )

    @staticmethod
    def _line(line: dict[str, Any], *, amount: int) -> ReportLineOut:
        sku = _title(field(line, "goodcode", "goodCode"))
        return ReportLineOut(
            good_id=integer(field(line, "goodid", "goodId")),
            sku=sku,
            name=_title(field(line, "goodname", "goodName")) or sku or "—",
            quantity=_quantity(field(line, "TotalCount", "Count")),
            amount=amount,
        )

    # ── HELPERS ──────────────────────────────────────────────

    def category_lookup(self) -> tuple[dict[int, str], dict[str, str]]:
        """Product external id and SKU → catalog category (دسته‌بندی)."""
        external: dict[int, str] = {}
        sku: dict[str, str] = {}
        for row in self._products.activity_catalog():
            section = top_group_of(row.main_group_name, row.main_group_id)
            if section is None:
                continue
            if row.external_id is not None:
                external[row.external_id] = section
            if row.sku:
                sku[row.sku] = section
        return external, sku

    def _filter_top_group(
        self,
        invoices: list[ReportInvoiceOut],
        top_group: TopGroup,
        *,
        lookup: tuple[dict[int, str], dict[str, str]] | None = None,
    ) -> list[ReportInvoiceOut]:
        """Keep only lines whose catalog section matches; drop empty invoices."""
        external_sections, sku_sections = lookup if lookup is not None else self.category_lookup()

        filtered: list[ReportInvoiceOut] = []
        for invoice in invoices:
            lines = [
                line
                for line in invoice.lines
                if self._line_section(line, external_sections, sku_sections) == top_group
            ]
            if not lines:
                continue
            filtered.append(
                invoice.model_copy(
                    update={
                        "lines": lines,
                        "quantity": sum(line.quantity for line in lines),
                        "amount": sum(line.amount for line in lines),
                    }
                )
            )
        return filtered

    @staticmethod
    def _line_section(
        line: ReportLineOut,
        external_sections: dict[int, str],
        sku_sections: dict[str, str],
    ) -> str | None:
        if line.good_id is not None:
            section = external_sections.get(line.good_id)
            if section is not None:
                return section
        if line.sku:
            return sku_sections.get(line.sku.strip())
        return None

    @staticmethod
    def _matches(invoice: ReportInvoiceOut, needle: str) -> bool:
        if not needle:
            return True
        lowered = needle.casefold()
        if invoice.number is not None and lowered in str(invoice.number):
            return True
        if invoice.counterparty and lowered in invoice.counterparty.casefold():
            return True
        if invoice.sale_type_title and lowered in invoice.sale_type_title.casefold():
            return True
        return any(
            lowered in line.name.casefold() or bool(line.sku and lowered in line.sku.casefold())
            for line in invoice.lines
        )

    @staticmethod
    def _sale_type_options(
        kind: str,
        titles: dict[int, str],
        invoices: list[ReportInvoiceOut],
    ) -> list[ReportSaleTypeOut]:
        if kind != "sale":
            return []
        merged = dict(titles)
        for invoice in invoices:
            if invoice.sale_type_id is not None and invoice.sale_type_title:
                merged.setdefault(invoice.sale_type_id, invoice.sale_type_title)
        return [
            ReportSaleTypeOut(id=sale_type_id, title=title)
            for sale_type_id, title in sorted(merged.items())
        ]


def _percent_change(current: float, previous: float) -> float | None:
    if previous <= 0:
        return None
    return round((current - previous) / previous * 100, 1)


def _share_percent(amount: int, total: int) -> float:
    return round(amount / total * 100, 1) if total > 0 else 0.0


def _report_trend(
    invoices: list[ReportInvoiceOut], *, from_date: date, to_date: date
) -> dict[str, object]:
    """Bounded trend: zero-filled days for short windows, weeks for long ones."""
    days = (to_date - from_date).days + 1
    if days <= 31:
        by_day: dict[date, list[int]] = {}
        for invoice in invoices:
            if invoice.date is None or invoice.date < from_date or invoice.date > to_date:
                continue
            bucket = by_day.setdefault(invoice.date, [0, 0])
            bucket[0] += invoice.amount
            bucket[1] += 1
        points: list[dict[str, object]] = []
        day = from_date
        while day <= to_date:
            amount, count = by_day.get(day, [0, 0])
            points.append(
                {
                    "date": jalali_date(day),
                    "amount": amount,
                    "invoice_count": count,
                }
            )
            day += timedelta(days=1)
        return {"granularity": "day", "points": points}

    weekly: list[dict[str, object]] = []
    start = from_date
    while start <= to_date:
        end = min(start + timedelta(days=6), to_date)
        amount = 0
        count = 0
        for invoice in invoices:
            if invoice.date is None or invoice.date < start or invoice.date > end:
                continue
            amount += invoice.amount
            count += 1
        weekly.append(
            {
                "from": jalali_date(start),
                "to": jalali_date(end),
                "amount": amount,
                "invoice_count": count,
            }
        )
        start = end + timedelta(days=1)
    return {"granularity": "week", "points": weekly}


MAX_ANALYSIS_PRODUCTS = 10
PURCHASE_PLAN_PRODUCTS_LIMIT = 45
PURCHASE_BUCKET_CAPS = (15, 10, 10, 5, 5)
PURCHASE_TARGET_COVER_DAYS = 20
PURCHASE_LOW_COVER_DAYS = 7
PURCHASE_EXCESS_COVER_DAYS = 45
PURCHASE_DECLINE_PERCENT = 30.0


def _empty_metric() -> dict[str, Any]:
    return {"quantity": 0.0, "amount": 0, "invoice_ids": set(), "last_date": None}


def _line_identity(line: ReportLineOut) -> tuple[str, object]:
    if line.good_id is not None:
        return ("id", int(line.good_id))
    sku = (line.sku or "").strip()
    if sku:
        return ("sku", sku)
    return ("name", line.name.strip())


def _invoice_line_metrics(
    invoices: Sequence[ReportInvoiceOut],
) -> dict[tuple[str, object], dict[str, Any]]:
    metrics: dict[tuple[str, object], dict[str, Any]] = {}
    for invoice in invoices:
        for line in invoice.lines:
            key = _line_identity(line)
            row = metrics.setdefault(
                key,
                {
                    **_empty_metric(),
                    "name": line.name,
                    "sku": line.sku,
                },
            )
            row["quantity"] += line.quantity
            row["amount"] += line.amount
            row["invoice_ids"].add(invoice.id)
            last = row["last_date"]
            if invoice.date is not None and (last is None or invoice.date > last):
                row["last_date"] = invoice.date
    return metrics


def _merge_metric(target: dict[str, Any], source: dict[str, Any]) -> None:
    target["quantity"] += source["quantity"]
    target["amount"] += source["amount"]
    target["invoice_ids"].update(source["invoice_ids"])
    last = source["last_date"]
    if last is not None and (target["last_date"] is None or last > target["last_date"]):
        target["last_date"] = last


def _purchase_policy() -> dict[str, Any]:
    return {
        "target_cover_days": PURCHASE_TARGET_COVER_DAYS,
        "target_cover_assumption": (
            "پوشش هدف تحلیلی ۲۰ روز فروش است؛ سیاست رسمی موجودی و زمان تأمین در داده ثبت نشده است."
        ),
        "low_cover_days": PURCHASE_LOW_COVER_DAYS,
        "excess_cover_days": PURCHASE_EXCESS_COVER_DAYS,
        "declining_sales_percent": PURCHASE_DECLINE_PERCENT,
        "unavailable_inputs": [
            "زمان تأمین کالا",
            "سفارش‌های خرید باز و در راه",
            "مرجوعی‌ها",
            "تاریخچه موجودی",
            "قیمت رقبا",
            "طرح‌های فروش و کمپین‌ها",
        ],
    }


def _empty_purchase_plan() -> dict[str, Any]:
    return {
        "policy": _purchase_policy(),
        "summary": {
            "products_analyzed": 0,
            "products_included": 0,
            "products_omitted": 0,
            "with_sales": None,
            "without_sales": None,
            "zero_stock_with_sales": None,
            "low_cover": None,
            "needing_purchase": None,
            "urgent_purchase": None,
            "planned_purchase": None,
            "excess_stock": None,
            "sales_declining": None,
            "unknown_stock": 0,
        },
        "sections": [],
        "products": [],
    }


def _select_purchase_products(
    entries: list[dict[str, Any]], *, limit: int = PURCHASE_PLAN_PRODUCTS_LIMIT
) -> list[dict[str, Any]]:
    urgent = sorted(
        [entry for entry in entries if entry["purchase_priority"] == "urgent"],
        key=lambda entry: (
            -(entry["suggested_purchase_quantity"] or 0),
            -(entry["sales_quantity"] or 0),
            entry["name"],
        ),
    )
    planned = sorted(
        [entry for entry in entries if entry["purchase_priority"] == "planned"],
        key=lambda entry: (
            -(entry["suggested_purchase_quantity"] or 0),
            -(entry["sales_quantity"] or 0),
            entry["name"],
        ),
    )
    excess = sorted(
        [
            entry
            for entry in entries
            if entry["excess_stock"] is True or entry["sales_declining"] is True
        ],
        key=lambda entry: (
            -(entry["stock_value_toman"] or 0),
            -(entry["stock"] or 0),
            entry["name"],
        ),
    )
    earlier = {id(entry) for entry in (*urgent, *planned, *excess)}
    purchased = sorted(
        [
            entry
            for entry in entries
            if id(entry) not in earlier
            and (entry["purchase_quantity"] is not None and entry["purchase_quantity"] > 0)
        ],
        key=lambda entry: (
            -(entry["purchase_amount_toman"] or 0),
            -(entry["purchase_quantity"] or 0),
            entry["name"],
        ),
    )
    purchased_ids = earlier | {id(entry) for entry in purchased}
    no_need = sorted(
        [
            entry
            for entry in entries
            if id(entry) not in purchased_ids
            and entry["purchase_priority"] == "none"
            and entry["excess_stock"] is False
            and entry["sales_quantity"] is not None
            and entry["sales_quantity"] > 0
        ],
        key=lambda entry: (-(entry["sales_quantity"] or 0), entry["name"]),
    )
    buckets: list[tuple[list[dict[str, Any]], int]] = list(
        zip(
            [urgent, planned, excess, purchased, no_need],
            PURCHASE_BUCKET_CAPS,
            strict=True,
        )
    )
    selected: list[dict[str, Any]] = []
    seen: set[int] = set()
    for bucket, cap in buckets:
        taken = 0
        for entry in bucket:
            if taken >= cap or len(selected) >= limit:
                break
            if id(entry) in seen:
                continue
            selected.append(entry)
            seen.add(id(entry))
            taken += 1
    if len(selected) < limit:
        for bucket, _cap in buckets:
            for entry in bucket:
                if len(selected) >= limit:
                    break
                if id(entry) in seen:
                    continue
                selected.append(entry)
                seen.add(id(entry))
    return selected


def _purchase_summary(
    entries: list[dict[str, Any]], *, selected_count: int, sales_available: bool
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "products_analyzed": len(entries),
        "products_included": selected_count,
        "products_omitted": max(0, len(entries) - selected_count),
        "with_sales": None,
        "without_sales": None,
        "zero_stock_with_sales": None,
        "low_cover": None,
        "needing_purchase": None,
        "urgent_purchase": None,
        "planned_purchase": None,
        "excess_stock": None,
        "sales_declining": None,
        "unknown_stock": sum(1 for entry in entries if entry["stock"] is None),
    }
    if not sales_available:
        return summary
    with_sales = 0
    without_sales = 0
    zero_stock_with_sales = 0
    low_cover = 0
    needing_purchase = 0
    urgent = 0
    planned = 0
    excess = 0
    declining = 0
    for entry in entries:
        quantity = float(entry["sales_quantity"] or 0)
        stock = entry["stock"]
        if quantity > 0:
            with_sales += 1
        else:
            without_sales += 1
        if stock is not None and stock <= 0 and quantity > 0:
            zero_stock_with_sales += 1
        cover = entry["stock_cover_days"]
        if (
            stock is not None
            and stock > 0
            and cover is not None
            and cover < PURCHASE_LOW_COVER_DAYS
        ):
            low_cover += 1
        if entry["purchase_priority"] in ("urgent", "planned"):
            needing_purchase += 1
        if entry["purchase_priority"] == "urgent":
            urgent += 1
        elif entry["purchase_priority"] == "planned":
            planned += 1
        if entry["excess_stock"] is True:
            excess += 1
        if entry["sales_declining"] is True:
            declining += 1
    summary.update(
        {
            "with_sales": with_sales,
            "without_sales": without_sales,
            "zero_stock_with_sales": zero_stock_with_sales,
            "low_cover": low_cover,
            "needing_purchase": needing_purchase,
            "urgent_purchase": urgent,
            "planned_purchase": planned,
            "excess_stock": excess,
            "sales_declining": declining,
        }
    )
    return summary


def _purchase_sections(
    entries: list[dict[str, Any]], *, sales_available: bool
) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, int]] = {}
    for entry in entries:
        section = entry["category"]
        if section not in TOP_GROUPS:
            continue
        stat = stats.setdefault(
            str(section),
            {
                "products_analyzed": 0,
                "with_sales": 0,
                "needing_purchase": 0,
                "urgent_purchase": 0,
                "excess_stock": 0,
                "sales_declining": 0,
                "stock_value_toman": 0,
            },
        )
        stat["products_analyzed"] += 1
        stat["stock_value_toman"] += int(entry["stock_value_toman"] or 0)
        if not sales_available:
            continue
        if float(entry["sales_quantity"] or 0) > 0:
            stat["with_sales"] += 1
        if entry["purchase_priority"] in ("urgent", "planned"):
            stat["needing_purchase"] += 1
        if entry["purchase_priority"] == "urgent":
            stat["urgent_purchase"] += 1
        if entry["excess_stock"] is True:
            stat["excess_stock"] += 1
        if entry["sales_declining"] is True:
            stat["sales_declining"] += 1
    sections: list[dict[str, Any]] = []
    for section in TOP_GROUPS:
        stat = stats.get(section)
        if stat is None:
            continue
        row: dict[str, Any] = {"section": section, **stat}
        if not sales_available:
            row["with_sales"] = None
            row["needing_purchase"] = None
            row["urgent_purchase"] = None
            row["excess_stock"] = None
            row["sales_declining"] = None
        sections.append(row)
    return sections


class ReportAnalysisService:
    """Bounded, privacy-safe context for the report AI analysis."""

    def __init__(self, session: Session, *, reports: ReportService | None = None) -> None:
        self._reports = reports if reports is not None else ReportService(session)
        self._products = ProductRepository(session)

    def _purchase_plan(
        self,
        *,
        report: ReportOut,
        previous_from: date,
        previous_to: date,
        top_group: TopGroup | None,
        q: str,
    ) -> tuple[dict[str, Any], list[str], dict[str, bool]]:
        """Deterministic purchase, inventory, and sales metrics for purchase analysis."""
        if not report.configured:
            return (
                _empty_purchase_plan(),
                ["داده فروش و خرید در دسترس نیست؛ تحلیل تأمین و موجودی ممکن نیست."],
                {
                    "purchase_sales_available": False,
                    "purchase_sales_scan_partial": False,
                    "purchase_previous_sales_available": False,
                },
            )
        days = (report.to_date - report.from_date).days + 1
        notes: list[str] = []
        sales_report = self._reports.get(
            kind="sale",
            period="custom",
            from_date=report.from_date,
            to_date=report.to_date,
            top_group=top_group,
            q="",
            view="invoice",
        )
        sales_available = sales_report.configured
        previous_sales_report: ReportOut | None = None
        if sales_available:
            previous_sales_report = self._reports.get(
                kind="sale",
                period="custom",
                from_date=previous_from,
                to_date=previous_to,
                top_group=top_group,
                q="",
                view="invoice",
            )
        previous_sales_available = bool(
            previous_sales_report is not None and previous_sales_report.configured
        )

        catalog_rows = self._products.purchase_catalog()
        if top_group is not None:
            catalog_rows = [
                row
                for row in catalog_rows
                if top_group_of(row.main_group_name, row.main_group_id) == top_group
            ]
        by_external_id: dict[int, PurchaseCatalogRow] = {}
        by_sku: dict[str, PurchaseCatalogRow] = {}
        by_name: dict[str, PurchaseCatalogRow] = {}
        by_id: dict[int, PurchaseCatalogRow] = {}
        for row in catalog_rows:
            by_id[row.id] = row
            if row.external_id is not None:
                by_external_id.setdefault(row.external_id, row)
            sku = row.sku.strip()
            if sku:
                by_sku.setdefault(sku, row)
            name = row.name.strip()
            if name:
                by_name.setdefault(name, row)

        def resolve(key: tuple[str, object]) -> PurchaseCatalogRow | None:
            kind, value = key
            if kind == "id" and isinstance(value, int):
                return by_external_id.get(value)
            if kind == "sku" and isinstance(value, str):
                return by_sku.get(value)
            if kind == "name" and isinstance(value, str):
                return by_name.get(value)
            return None

        def merge(
            metrics: dict[tuple[str, object], dict[str, Any]],
        ) -> tuple[dict[int, dict[str, Any]], dict[tuple[str, object], dict[str, Any]]]:
            by_product: dict[int, dict[str, Any]] = {}
            unresolved: dict[tuple[str, object], dict[str, Any]] = {}
            for key, value in metrics.items():
                row = resolve(key)
                if row is None:
                    unresolved[key] = value
                    continue
                _merge_metric(by_product.setdefault(row.id, _empty_metric()), value)
            return by_product, unresolved

        purchase_by_product, purchase_unresolved = merge(_invoice_line_metrics(report.invoices))
        sales_by_product: dict[int, dict[str, Any]] = {}
        sales_unresolved: dict[tuple[str, object], dict[str, Any]] = {}
        if sales_available:
            sales_by_product, sales_unresolved = merge(_invoice_line_metrics(sales_report.invoices))
        previous_sales_by_product: dict[int, dict[str, Any]] = {}
        previous_sales_unresolved: dict[tuple[str, object], dict[str, Any]] = {}
        if previous_sales_report is not None and previous_sales_available:
            previous_sales_by_product, previous_sales_unresolved = merge(
                _invoice_line_metrics(previous_sales_report.invoices)
            )

        if q.strip():
            selected_catalog = [
                by_id[product_id]
                for product_id in sorted(purchase_by_product)
                if product_id in by_id
            ]
        else:
            selected_catalog = catalog_rows

        def make_entry(
            row: PurchaseCatalogRow | None,
            *,
            purchase_metric: dict[str, Any] | None,
            sales_metric: dict[str, Any] | None,
            previous_sales_metric: dict[str, Any] | None,
            fallback_name: str | None = None,
            fallback_sku: str | None = None,
        ) -> dict[str, Any]:
            stock = round(row.stock, 3) if row is not None else None
            price_toman = int(round(row.price)) if row is not None and row.price > 0 else None
            buy_price_toman = (
                int(round(row.buy_price))
                if row is not None and row.buy_price is not None and row.buy_price > 0
                else None
            )
            stock_value_toman = (
                int(round(row.stock * row.price)) if row is not None and row.price > 0 else None
            )
            sales_quantity: float | None = None
            sales_invoice_count: int | None = None
            sales_amount_toman: int | None = None
            avg_daily: float | None = None
            raw_sales_qty = 0.0
            if sales_available:
                raw_sales = sales_metric if sales_metric is not None else _empty_metric()
                raw_sales_qty = float(raw_sales["quantity"])
                sales_quantity = round(raw_sales_qty, 3)
                sales_invoice_count = len(raw_sales["invoice_ids"])
                sales_amount_toman = int(raw_sales["amount"])
                avg_daily = round(raw_sales_qty / days, 3) if days > 0 else 0.0
            previous_sales_quantity: float | None = None
            sales_change_percent: float | None = None
            if sales_available and previous_sales_available:
                raw_previous = (
                    previous_sales_metric if previous_sales_metric is not None else _empty_metric()
                )
                previous_sales_quantity = round(float(raw_previous["quantity"]), 3)
                if previous_sales_quantity > 0:
                    sales_change_percent = _percent_change(raw_sales_qty, previous_sales_quantity)
            if purchase_metric is not None:
                purchase_quantity: float | None = round(float(purchase_metric["quantity"]), 3)
                purchase_amount_toman: int | None = int(purchase_metric["amount"])
                purchase_invoice_count: int | None = len(purchase_metric["invoice_ids"])
                last = purchase_metric["last_date"]
                last_purchase_date: str | None = (
                    jalali_date(last) if isinstance(last, date) else None
                )
            else:
                purchase_quantity = 0.0
                purchase_amount_toman = 0
                purchase_invoice_count = 0
                last_purchase_date = None
            stock_cover_days: float | None = None
            suggested: int | None = None
            if sales_available and stock is not None and avg_daily is not None:
                if avg_daily > 0:
                    stock_cover_days = round(stock / avg_daily, 1)
                    gap = avg_daily * PURCHASE_TARGET_COVER_DAYS - stock
                    suggested = math.ceil(round(gap, 6)) if gap > 1e-9 else 0
                else:
                    suggested = 0
            if suggested is None:
                purchase_priority = "unknown"
            elif suggested <= 0:
                purchase_priority = "none"
            elif stock is not None and (
                stock <= 0
                or (stock_cover_days is not None and stock_cover_days < PURCHASE_LOW_COVER_DAYS)
            ):
                purchase_priority = "urgent"
            else:
                purchase_priority = "planned"
            excess_stock: bool | None = None
            if sales_available and stock is not None:
                if stock <= 0:
                    excess_stock = False
                elif sales_quantity is None or sales_quantity <= 0:
                    excess_stock = True
                elif (
                    stock_cover_days is not None and stock_cover_days >= PURCHASE_EXCESS_COVER_DAYS
                ):
                    excess_stock = True
                else:
                    excess_stock = False
            sales_declining: bool | None
            if (
                not sales_available
                or not previous_sales_available
                or previous_sales_quantity is None
                or previous_sales_quantity <= 0
            ):
                sales_declining = None
            else:
                sales_declining = bool(
                    raw_sales_qty < previous_sales_quantity
                    and sales_change_percent is not None
                    and sales_change_percent <= -PURCHASE_DECLINE_PERCENT
                    and stock is not None
                    and stock > 0
                    and (stock_cover_days is None or stock_cover_days >= PURCHASE_TARGET_COVER_DAYS)
                )
            if row is not None:
                name = row.name
                sku: str | None = row.sku or None
                category: TopGroup | None = top_group_of(row.main_group_name, row.main_group_id)
                group = row.main_group_name
                unit = row.unit_name
                product_id: int | None = row.id
            else:
                name = fallback_name or fallback_sku or "—"
                sku = fallback_sku
                category = None
                group = None
                unit = None
                product_id = None
            return {
                "product_id": product_id,
                "sku": sku,
                "name": name,
                "category": category,
                "group": group,
                "unit": unit,
                "in_catalog": row is not None,
                "price_toman": price_toman,
                "buy_price_toman": buy_price_toman,
                "stock": stock,
                "stock_value_toman": stock_value_toman,
                "sales_quantity": sales_quantity,
                "sales_invoice_count": sales_invoice_count,
                "sales_amount_toman": sales_amount_toman,
                "sales_avg_daily": avg_daily,
                "previous_sales_quantity": previous_sales_quantity,
                "sales_change_percent": sales_change_percent,
                "sales_declining": sales_declining,
                "purchase_quantity": purchase_quantity,
                "purchase_amount_toman": purchase_amount_toman,
                "purchase_invoice_count": purchase_invoice_count,
                "last_purchase_date": last_purchase_date,
                "stock_cover_days": stock_cover_days,
                "suggested_purchase_quantity": suggested,
                "purchase_priority": purchase_priority,
                "excess_stock": excess_stock,
            }

        entries: list[dict[str, Any]] = [
            make_entry(
                row,
                purchase_metric=purchase_by_product.get(row.id),
                sales_metric=sales_by_product.get(row.id),
                previous_sales_metric=previous_sales_by_product.get(row.id),
            )
            for row in selected_catalog
        ]
        for key, metric in purchase_unresolved.items():
            raw_sku = metric.get("sku")
            entries.append(
                make_entry(
                    None,
                    purchase_metric=metric,
                    sales_metric=sales_unresolved.get(key),
                    previous_sales_metric=previous_sales_unresolved.get(key),
                    fallback_name=str(metric.get("name") or "—"),
                    fallback_sku=str(raw_sku) if raw_sku not in (None, "") else None,
                )
            )

        selected = _select_purchase_products(entries)
        plan = {
            "policy": _purchase_policy(),
            "summary": _purchase_summary(
                entries, selected_count=len(selected), sales_available=sales_available
            ),
            "sections": _purchase_sections(entries, sales_available=sales_available),
            "products": selected,
        }
        if not sales_available:
            notes.append(
                "داده فروش کالاها در دسترس نیست؛ میانگین فروش، پوشش موجودی و پیشنهاد "
                "خرید محاسبه نشده است."
            )
        if sales_report.partial:
            notes.append(
                "اسکن جزئیات فاکتورهای فروش به سقف ۲۰۰ فاکتور رسید؛ فروش برخی کالاها "
                "ممکن است ناقص باشد."
            )
        if previous_sales_report is not None and previous_sales_report.partial:
            notes.append(
                "اسکن جزئیات فاکتورهای فروش دوره قبل به سقف ۲۰۰ فاکتور رسید؛ مقایسه "
                "فروش کالاها ممکن است ناقص باشد."
            )
        if sales_available and not previous_sales_available:
            notes.append(
                "مقایسه فروش کالاها با دوره قبل ممکن نیست؛ درصد تغییر فروش محاسبه نشده است."
            )
        elif previous_sales_report is not None and previous_sales_report.totals.quantity <= 0:
            notes.append("در دوره قبل فروشی ثبت نشده است؛ درصد تغییر فروش قابل محاسبه نیست.")
        if len(entries) > len(selected):
            notes.append(
                f"فهرست کالاهای purchase_plan.products به {len(selected)} کالای "
                f"اولویت‌دار محدود شده است؛ شمارش‌های summary و sections همه "
                f"{len(entries)} کالای بررسی‌شده را پوشش می‌دهند."
            )
        if q.strip():
            notes.append(
                "کالاهای تحلیل‌شده به کالاهای گزارش خرید فیلترشده با جست‌وجو محدود شده‌اند؛ "
                "فروش آن‌ها از کل فاکتورهای فروش همان بازه خوانده شده است."
            )
        notes.append(
            "زمان تأمین، سفارش‌های خرید در راه، مرجوعی‌ها، تاریخچه موجودی، قیمت رقبا و "
            "طرح‌های فروش در داده نیستند؛ مقدار پیشنهادی خرید بر اساس پوشش هدف ۲۰ روزه "
            "و بدون سفارش در راه محاسبه شده است."
        )
        quality = {
            "purchase_sales_available": sales_available,
            "purchase_sales_scan_partial": sales_report.partial,
            "purchase_previous_sales_available": previous_sales_available,
        }
        return plan, notes, quality

    def build(
        self,
        *,
        kind: ReportKind,
        period: str = "30_days",
        from_date: date | None = None,
        to_date: date | None = None,
        sale_type_id: int | None = None,
        top_group: TopGroup | None = None,
        q: str = "",
    ) -> dict[str, Any]:
        # The analysis needs the product lines, which only the invoice view
        # returns; the requested page view does not change the context.
        report = self._reports.get(
            kind=kind,
            period=period,
            from_date=from_date,
            to_date=to_date,
            sale_type_id=sale_type_id,
            top_group=top_group,
            q=q,
            view="invoice",
        )
        products = aggregate_products(report.invoices)
        totals = report.totals
        days = (report.to_date - report.from_date).days + 1

        model_totals: dict[str, int] = {}
        model_invoices: dict[str, int] = {}
        for invoice in report.invoices:
            title = invoice.sale_type_title or UNKNOWN_MODEL
            model_totals[title] = model_totals.get(title, 0) + invoice.amount
            model_invoices[title] = model_invoices.get(title, 0) + 1
        models = [
            {
                "title": title,
                "amount": amount,
                "invoice_count": model_invoices[title],
                "share_percent": _share_percent(amount, totals.amount),
            }
            for title, amount in sorted(model_totals.items(), key=lambda item: (-item[1], item[0]))
        ]

        previous_to = report.from_date - timedelta(days=1)
        previous_from = previous_to - timedelta(days=days - 1)
        comparison: dict[str, Any] = {
            "available": False,
            "previous_period": {
                "from": jalali_date(previous_from),
                "to": jalali_date(previous_to),
            },
            "previous_amount": None,
            "previous_invoice_count": None,
            "previous_quantity": None,
            "amount_change_percent": None,
            "invoice_count_change_percent": None,
            "quantity_change_percent": None,
            "reason": None,
        }
        previous_report: ReportOut | None = None
        if not report.configured:
            comparison["reason"] = "اتصال پارسینا تنظیم نشده است؛ مقایسه با دوره قبل ممکن نیست."
        else:
            configured_previous, previous_amount, previous_count = self._reports.header_totals(
                kind=kind,
                from_date=previous_from,
                to_date=previous_to,
                sale_type_id=sale_type_id,
            )
            if not configured_previous or previous_amount is None or previous_count is None:
                comparison["reason"] = "داده دوره قبل در دسترس نیست؛ مقایسه ممکن نیست."
            else:
                # Sales intelligence needs product/category changes, so the
                # equal-length previous window is scanned with the same filters
                # and caps as the current one (bounded by MAX_DETAIL_INVOICES).
                previous_report = self._reports.get(
                    kind=kind,
                    period="custom",
                    from_date=previous_from,
                    to_date=previous_to,
                    sale_type_id=sale_type_id,
                    top_group=top_group,
                    q=q,
                    view="invoice",
                )
                if not previous_report.configured:
                    comparison["reason"] = "داده دوره قبل در دسترس نیست؛ مقایسه ممکن نیست."
                else:
                    previous_totals = previous_report.totals
                    comparison.update(
                        {
                            "available": True,
                            "previous_amount": previous_totals.amount,
                            "previous_invoice_count": previous_totals.invoice_count,
                            "previous_quantity": round(previous_totals.quantity, 3),
                            "amount_change_percent": _percent_change(
                                totals.amount, previous_totals.amount
                            ),
                            "invoice_count_change_percent": _percent_change(
                                totals.invoice_count, previous_totals.invoice_count
                            ),
                            "quantity_change_percent": _percent_change(
                                totals.quantity, previous_totals.quantity
                            ),
                        }
                    )

        comparison_available = bool(comparison["available"])
        previous_invoices = (
            previous_report.invoices if previous_report is not None and comparison_available else []
        )
        previous_products = aggregate_products(previous_invoices)
        previous_by_key = {_product_identity(product): product for product in previous_products}
        current_by_key = {_product_identity(product): product for product in products}

        categories: list[dict[str, object]] = []
        previous_quantities: dict[str, float] = {}
        previous_amounts: dict[str, int] = {}
        if any(invoice.lines for invoice in report.invoices) or any(
            invoice.lines for invoice in previous_invoices
        ):
            external_categories, sku_categories = self._reports.category_lookup()
            quantities, amounts = _category_metrics(
                report.invoices,
                external_categories=external_categories,
                sku_categories=sku_categories,
            )
            if comparison_available:
                previous_quantities, previous_amounts = _category_metrics(
                    previous_invoices,
                    external_categories=external_categories,
                    sku_categories=sku_categories,
                )
            breakdown_total = sum(amounts.values())
            for category in sorted(
                set(amounts) | set(previous_amounts),
                key=lambda name: (-amounts.get(name, 0), name),
            ):
                amount = amounts.get(category, 0)
                quantity = quantities.get(category, 0.0)
                previous_amount = previous_amounts.get(category, 0)
                previous_quantity = previous_quantities.get(category, 0.0)
                categories.append(
                    {
                        "category": category,
                        "quantity": round(quantity, 3),
                        "amount": amount,
                        "share_percent": _share_percent(amount, breakdown_total),
                        "previous_quantity": (
                            round(previous_quantity, 3) if comparison_available else None
                        ),
                        "previous_amount": previous_amount if comparison_available else None,
                        "quantity_change_percent": (
                            _percent_change(quantity, previous_quantity)
                            if comparison_available
                            else None
                        ),
                        "amount_change_percent": (
                            _percent_change(amount, previous_amount)
                            if comparison_available
                            else None
                        ),
                    }
                )

        breakdown_total = sum(row.amount for row in report.breakdown)
        breakdown_cells = [
            {
                "category": row.category,
                "model": row.model,
                "amount": row.amount,
                "share_percent": _share_percent(row.amount, breakdown_total),
            }
            for row in sorted(report.breakdown, key=lambda item: -item.amount)[:15]
        ]

        all_product_keys = set(current_by_key) | set(previous_by_key)
        all_products = [
            current_by_key.get(key) or previous_by_key[key] for key in sorted(all_product_keys)
        ]
        stock_by_id, stock_by_sku = self._products.stock_lookup(
            external_ids={p.good_id for p in all_products if p.good_id is not None},
            skus={p.sku.strip() for p in all_products if p.sku and p.sku.strip()},
        )

        def entry(
            product: ReportProductOut,
            *,
            rank: int | None = None,
        ) -> dict[str, object]:
            return _product_entry(
                product,
                previous_by_key.get(_product_identity(product)),
                comparison_available=comparison_available,
                stock=_product_stock(product, by_id=stock_by_id, by_sku=stock_by_sku),
                rank=rank,
            )

        top_products = products[:MAX_ANALYSIS_PRODUCTS]
        top_quantity_products = sorted(
            products,
            key=lambda product: (-product.quantity, -product.amount, product.name),
        )[:MAX_ANALYSIS_PRODUCTS]

        declines: list[tuple[ReportProductOut, ReportProductOut]] = []
        growths: list[tuple[ReportProductOut, ReportProductOut]] = []
        if comparison_available:
            for key in all_product_keys:
                previous = previous_by_key.get(key)
                if previous is None:
                    continue
                current = current_by_key.get(key) or _zero_product(previous)
                if (previous.quantity > 0 and current.quantity < previous.quantity) or (
                    previous.amount > 0 and current.amount < previous.amount
                ):
                    declines.append((current, previous))
                if (previous.quantity > 0 or previous.amount > 0) and (
                    (current.quantity > previous.quantity and current.quantity > 0)
                    or (current.amount > previous.amount and current.amount > 0)
                ):
                    growths.append((current, previous))
            declines.sort(
                key=lambda item: (
                    -(item[1].quantity - item[0].quantity),
                    -(item[1].amount - item[0].amount),
                    item[0].name,
                )
            )
            growths.sort(
                key=lambda item: (
                    -(item[0].quantity - item[1].quantity),
                    -(item[0].amount - item[1].amount),
                    item[0].name,
                )
            )

        purchase_plan: dict[str, Any] | None = None
        purchase_notes: list[str] = []
        purchase_quality: dict[str, bool] = {}
        if kind == "purchase":
            purchase_plan, purchase_notes, purchase_quality = self._purchase_plan(
                report=report,
                previous_from=previous_from,
                previous_to=previous_to,
                top_group=top_group,
                q=q,
            )

        notes: list[str] = []
        if not report.configured:
            notes.append("اتصال پارسینا تنظیم نشده است؛ داده‌ای برای تحلیل در دسترس نیست.")
        if report.partial:
            notes.append(
                "اسکن جزئیات فاکتورها به سقف ۲۰۰ فاکتور رسید؛ محصولات، دسته‌بندی‌ها و "
                "مدل‌ها ممکن است کامل نباشند."
            )
        if previous_report is not None and previous_report.partial:
            notes.append(
                "اسکن جزئیات فاکتورهای دوره قبل به سقف ۲۰۰ فاکتور رسید؛ مقایسه کالاها و "
                "دسته‌بندی‌ها ممکن است کامل نباشد."
            )
        if report.configured and report.invoices and not report.breakdown:
            notes.append("جزئیات اقلام فاکتورها در دسترس نیست؛ تفکیک دسته‌بندی و مدل ممکن نیست.")
        if comparison["reason"]:
            notes.append(str(comparison["reason"]))
        elif comparison_available and comparison["previous_amount"] == 0:
            notes.append("در دوره قبل مبلغی ثبت نشده است؛ درصد تغییر مبلغ قابل محاسبه نیست.")
        notes.extend(purchase_notes)
        app_settings = get_settings()
        if app_settings.app_env == "development" or app_settings.resolved_fixture_dir is not None:
            notes.append("داده گزارش شبیه‌سازی‌شده است و ممکن است نمایشی باشد.")

        sale_type_title = next(
            (option.title for option in report.sale_types if option.id == sale_type_id),
            None,
        )
        top_product_share = sum(product.share_percent for product in top_products)
        return {
            "context_version": 3,
            "generated_at": jalali_date((datetime.now(UTC) + TEHRAN_OFFSET).date()),
            "report": {
                "kind": kind,
                "label": "گزارش فروش" if kind == "sale" else "گزارش خرید",
                "period": {
                    "from": jalali_date(report.from_date),
                    "to": jalali_date(report.to_date),
                    "days": days,
                    "label": next(
                        (item.label for item in report.periods if item.key == report.period),
                        report.period,
                    ),
                },
                "configured": report.configured,
                "partial": report.partial,
            },
            "filters": {
                "sale_type": sale_type_title,
                "top_group": top_group,
                "query": q.strip() or None,
            },
            "totals": {
                "amount": totals.amount,
                "quantity": round(totals.quantity, 3),
                "invoice_count": totals.invoice_count,
                "product_count": totals.product_count,
                "average_invoice": (
                    round(totals.amount / totals.invoice_count)
                    if totals.invoice_count > 0
                    else None
                ),
                "average_per_day": round(totals.amount / days) if days > 0 else None,
            },
            "comparison": comparison,
            **({"purchase_plan": purchase_plan} if purchase_plan is not None else {}),
            "models": models,
            "categories": categories,
            "breakdown_cells": breakdown_cells,
            "top_products": [
                entry(product, rank=index) for index, product in enumerate(top_products, start=1)
            ],
            "top_quantity_products": [
                entry(product, rank=index)
                for index, product in enumerate(top_quantity_products, start=1)
            ],
            "declining_products": [
                entry(product) for product, _previous in declines[:MAX_ANALYSIS_PRODUCTS]
            ],
            "growing_products": [
                entry(product) for product, _previous in growths[:MAX_ANALYSIS_PRODUCTS]
            ],
            "product_concentration": {
                "product_count": totals.product_count,
                "top_1_share_percent": round(products[0].share_percent if products else 0.0, 1),
                "top_5_share_percent": round(
                    sum(product.share_percent for product in products[:5]), 1
                ),
                "top_10_share_percent": round(top_product_share, 1),
            },
            "trend": _report_trend(
                report.invoices, from_date=report.from_date, to_date=report.to_date
            ),
            "data_quality": {
                "currency": "Toman",
                "detail_scan_partial": report.partial,
                "previous_detail_scan_partial": (
                    previous_report.partial if previous_report is not None else False
                ),
                "comparison_available": comparison_available,
                **(purchase_quality if kind == "purchase" else {}),
                "notes": notes,
            },
        }
